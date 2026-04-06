"""
Job ranking and scoring engine.

Scores each job listing out of 100 using weighted criteria:
  - Location match       30%
  - Salary match         20%
  - Qualification match  25%
  - Company reputation   10%
  - Seniority match      10%
  - Deadline urgency      5%

Filters out listings that don't meet minimum thresholds.
"""
from __future__ import annotations

from datetime import date, timedelta

from src.models import JobListing, LocationType, SearchConfig, UserProfile

# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------

EXPERIENCE_LEVEL_MAP = {
    "entry": 0,
    "junior": 1,
    "mid": 2,
    "senior": 3,
    "lead": 4,
    "principal": 5,
    "executive": 6,
    "director": 7,
    "vp": 8,
}

SENIORITY_KEYWORDS = {
    "entry": ["entry", "junior", "associate", "graduate", "intern"],
    "mid": ["mid", "intermediate", "experienced"],
    "senior": ["senior", "sr.", "sr "],
    "lead": ["lead", "staff", "principal"],
    "executive": ["director", "vp", "vice president", "cto", "ceo", "head of"],
}


def _score_location(job: JobListing, profile: UserProfile, weights: dict) -> float:
    """Score location match: remote=30, preferred city=20, hybrid=10, else 0."""
    max_pts = 30.0
    loc_type = job.location_type

    if loc_type == LocationType.REMOTE:
        raw = 30.0
    elif loc_type == LocationType.HYBRID:
        raw = 10.0
    elif loc_type == LocationType.ON_SITE:
        # Check if it matches the preferred city
        pref_city = ""
        for pref in profile.__dict__.get("location_preferences", []):
            if isinstance(pref, dict) and pref.get("type") == "preferred_city":
                pref_city = pref.get("value", "").lower()
        if pref_city and pref_city in job.location.lower():
            raw = 20.0
        else:
            raw = 0.0
    else:  # UNKNOWN — check text hints
        lower = job.location.lower() + " " + job.title.lower()
        if "remote" in lower:
            raw = 30.0
        elif "hybrid" in lower:
            raw = 10.0
        else:
            raw = 5.0

    return (raw / max_pts) * weights.get("location_match", 0.30) * 100


def _score_salary(job: JobListing, profile: UserProfile, weights: dict) -> float:
    """Score salary match: preferred=20pts, meets minimum=10pts, below minimum=0."""
    if not profile.minimum_salary_usd:
        return weights.get("salary_match", 0.20) * 100 * 0.5  # neutral

    job_max = job.salary_max or job.salary_min or 0
    job_min = job.salary_min or job.salary_max or 0

    if not job_max and not job_min:
        # No salary info — give partial credit
        return weights.get("salary_match", 0.20) * 100 * 0.4

    meets_preferred = job_max >= profile.preferred_salary_usd if profile.preferred_salary_usd else False
    meets_minimum = job_max >= profile.minimum_salary_usd

    if meets_preferred:
        raw = 20.0
    elif meets_minimum:
        raw = 10.0
    else:
        raw = 0.0

    return (raw / 20.0) * weights.get("salary_match", 0.20) * 100


def _score_qualifications(job: JobListing, profile: UserProfile, weights: dict) -> float:
    """Score based on how many required/preferred skills match the job description."""
    all_profile_skills = set(s.lower() for s in profile.required_skills + profile.preferred_skills)
    if not all_profile_skills:
        return weights.get("qualification_match", 0.25) * 100 * 0.5  # neutral

    description_lower = (job.description + " " + job.title).lower()

    # Weight required skills more heavily
    required = set(s.lower() for s in profile.required_skills)
    preferred = set(s.lower() for s in profile.preferred_skills)

    req_matches = sum(1 for s in required if s in description_lower)
    pref_matches = sum(1 for s in preferred if s in description_lower)

    req_score = (req_matches / len(required)) if required else 1.0
    pref_score = (pref_matches / len(preferred)) if preferred else 1.0

    # Required skills weighted 70%, preferred 30%
    overlap = req_score * 0.70 + pref_score * 0.30

    return overlap * weights.get("qualification_match", 0.25) * 100


def _score_company(job: JobListing, weights: dict) -> float:
    """Score company reputation from available data."""
    if job.company_rating:
        normalized = (job.company_rating - 1) / 4.0  # 1-5 scale → 0-1
        return normalized * weights.get("company_reputation", 0.10) * 100

    # No rating data — check company size as proxy
    size_lower = (job.company_size or "").lower()
    if any(w in size_lower for w in ["large", "enterprise", "public"]):
        return 0.7 * weights.get("company_reputation", 0.10) * 100
    elif any(w in size_lower for w in ["mid", "medium", "scale"]):
        return 0.5 * weights.get("company_reputation", 0.10) * 100
    elif any(w in size_lower for w in ["startup", "small", "seed"]):
        return 0.4 * weights.get("company_reputation", 0.10) * 100

    # Unknown — neutral
    return 0.5 * weights.get("company_reputation", 0.10) * 100


def _score_seniority(job: JobListing, profile: UserProfile, weights: dict) -> float:
    """Score seniority alignment between job and user."""
    user_level = EXPERIENCE_LEVEL_MAP.get(profile.experience_level.lower(), 2)
    title_lower = job.title.lower()
    desc_lower = job.description.lower()[:500]
    combined = title_lower + " " + desc_lower

    # Detect job seniority
    detected_level = 2  # default: mid
    for level_name, keywords in SENIORITY_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            detected_level = EXPERIENCE_LEVEL_MAP.get(level_name, 2)
            break

    # Perfect match = 10pts; ±1 level = 7pts; ±2 = 4pts; else = 0
    diff = abs(user_level - detected_level)
    if diff == 0:
        raw = 10.0
    elif diff == 1:
        raw = 7.0
    elif diff == 2:
        raw = 4.0
    else:
        raw = 0.0

    return (raw / 10.0) * weights.get("seniority_match", 0.10) * 100


def _score_deadline(job: JobListing, weights: dict) -> float:
    """Score deadline urgency: closing soon = higher score."""
    if not job.application_deadline:
        return weights.get("deadline_urgency", 0.05) * 100 * 0.5  # neutral

    days_left = (job.application_deadline - date.today()).days
    if days_left < 0:
        return 0.0  # already closed
    elif days_left <= 3:
        raw = 5.0
    elif days_left <= 7:
        raw = 4.0
    elif days_left <= 14:
        raw = 3.0
    else:
        raw = 2.0

    return (raw / 5.0) * weights.get("deadline_urgency", 0.05) * 100


# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def _is_salary_acceptable(job: JobListing, profile: UserProfile) -> bool:
    """Return False if we can definitively say the salary is below minimum."""
    if not profile.minimum_salary_usd:
        return True
    job_max = job.salary_max or job.salary_min
    if job_max is None:
        return True  # no salary info — don't filter out
    return job_max >= profile.minimum_salary_usd


def _is_deadline_open(job: JobListing) -> bool:
    """Return False if the application deadline has passed."""
    if not job.application_deadline:
        return True
    return job.application_deadline >= date.today()


def _qualification_mismatch_ratio(job: JobListing, profile: UserProfile) -> float:
    """Return the fraction of required profile skills NOT found in the job."""
    required = set(s.lower() for s in profile.required_skills)
    if not required:
        return 0.0
    desc_lower = (job.description + " " + job.title).lower()
    missing = sum(1 for s in required if s not in desc_lower)
    return missing / len(required)


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def rank_jobs(
    jobs: list[JobListing],
    profile: UserProfile,
    config: SearchConfig,
) -> list[JobListing]:
    """
    Score, filter, and rank job listings. Returns the top N results
    in descending score order.
    """
    weights = config.scoring_weights
    scored: list[JobListing] = []

    for job in jobs:
        # --- Hard filters ---
        if not _is_deadline_open(job):
            continue
        if not _is_salary_acceptable(job, profile):
            continue
        mismatch = _qualification_mismatch_ratio(job, profile)
        if mismatch > config.max_qualification_mismatch:
            continue

        # --- Scoring ---
        breakdown: dict[str, float] = {}
        breakdown["location_match"] = _score_location(job, profile, weights)
        breakdown["salary_match"] = _score_salary(job, profile, weights)
        breakdown["qualification_match"] = _score_qualifications(job, profile, weights)
        breakdown["company_reputation"] = _score_company(job, weights)
        breakdown["seniority_match"] = _score_seniority(job, profile, weights)
        breakdown["deadline_urgency"] = _score_deadline(job, weights)

        total = sum(breakdown.values())
        job.score = round(min(total, 100.0), 1)
        job.score_breakdown = {k: round(v, 1) for k, v in breakdown.items()}
        scored.append(job)

    # Sort by score descending
    scored.sort(key=lambda j: j.score, reverse=True)

    return scored[: config.results_to_show]
