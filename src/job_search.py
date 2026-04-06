"""
Job search module — uses Apify actors to scrape Indeed and LinkedIn.

Apify actors used:
  - Indeed:   bebity/indeed-scraper
  - LinkedIn: misceres/linkedin-jobs-scraper

Falls back to demo listings if APIFY_API_TOKEN is not set.
"""
from __future__ import annotations

import hashlib
import time
from datetime import date, datetime
from typing import Optional

from src.config_loader import get_env
from src.models import JobListing, LocationType, SearchConfig, UserProfile


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _detect_location_type(text: str) -> LocationType:
    lower = text.lower()
    if any(w in lower for w in ["remote", "work from home", "wfh", "anywhere"]):
        return LocationType.REMOTE
    if any(w in lower for w in ["hybrid", "flexible", "partially remote"]):
        return LocationType.HYBRID
    if any(w in lower for w in ["on-site", "onsite", "in office", "in-office"]):
        return LocationType.ON_SITE
    return LocationType.UNKNOWN


def _extract_skills(description: str, known_skills: list[str]) -> list[str]:
    lower = description.lower()
    return [s for s in known_skills if s.lower() in lower]


def _make_job_id(platform: str, raw_id: str) -> str:
    key = f"{platform}:{raw_id}"
    return hashlib.md5(key.encode()).hexdigest()[:16]


def _deduplicate(jobs: list[JobListing]) -> list[JobListing]:
    seen: set[str] = set()
    unique: list[JobListing] = []
    for job in jobs:
        if job.job_id not in seen:
            seen.add(job.job_id)
            unique.append(job)
    return unique


# ---------------------------------------------------------------------------
# Apify — Indeed scraper  (actor: bebity/indeed-scraper)
# ---------------------------------------------------------------------------

INDEED_ACTOR_ID = "bebity/indeed-scraper"
LINKEDIN_ACTOR_ID = "misceres/linkedin-jobs-scraper"


def _run_apify_actor(actor_id: str, run_input: dict, api_token: str) -> list[dict]:
    """
    Run an Apify actor synchronously and return the dataset items.
    Uses apify-client for clean API interaction.
    """
    try:
        from apify_client import ApifyClient
    except ImportError:
        raise ImportError(
            "apify-client is not installed. Run: pip install apify-client"
        )

    client = ApifyClient(api_token)
    run = client.actor(actor_id).call(run_input=run_input)
    items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
    return items


def search_indeed_apify(
    profile: UserProfile,
    config: SearchConfig,
    api_token: str,
) -> list[JobListing]:
    """Scrape Indeed via Apify's bebity/indeed-scraper actor."""
    jobs: list[JobListing] = []
    queries = [t for t in profile.target_titles if t] or [profile.field]

    for query in queries[:2]:
        for location in ["remote", profile.current_location or "United States"]:
            try:
                run_input = {
                    "position": query,
                    "country": "US",
                    "location": location,
                    "maxItems": config.jsearch_results_per_query,
                    "parseCompanyDetails": False,
                    "saveOnlyUniqueItems": True,
                }
                items = _run_apify_actor(INDEED_ACTOR_ID, run_input, api_token)
                for item in items:
                    job = _parse_indeed_item(item, profile)
                    if job:
                        jobs.append(job)
            except Exception as exc:
                print(f"[Indeed/Apify] Warning: {exc}")

    return _deduplicate(jobs)


def _parse_indeed_item(item: dict, profile: UserProfile) -> Optional[JobListing]:
    job_id_raw = item.get("id") or item.get("externalApplyLink") or ""
    if not job_id_raw:
        return None

    title = item.get("positionName") or item.get("title", "")
    company = item.get("company", "Unknown")
    location = item.get("location", "")
    description = item.get("description") or item.get("jobDescription", "")
    apply_url = item.get("externalApplyLink") or item.get("url", "")

    # Salary
    sal_min = item.get("salaryMin") or item.get("salary", {}).get("min") if isinstance(item.get("salary"), dict) else None
    sal_max = item.get("salaryMax") or item.get("salary", {}).get("max") if isinstance(item.get("salary"), dict) else None

    # Convert to float safely
    def _to_float(v):
        try:
            return float(str(v).replace(",", "").replace("$", "").replace("k", "000"))
        except (TypeError, ValueError):
            return None

    # Date
    posted_str = item.get("postedAt") or item.get("datePosted", "")
    try:
        posted_date = datetime.fromisoformat(posted_str.replace("Z", "+00:00")).date()
    except (ValueError, AttributeError):
        posted_date = None

    loc_type = _detect_location_type(f"{title} {location} {description}")
    all_skills = profile.required_skills + profile.preferred_skills
    skills = _extract_skills(description, all_skills)

    return JobListing(
        job_id=_make_job_id("indeed", str(job_id_raw)),
        source_platform="indeed",
        apply_url=apply_url,
        title=title,
        company=company,
        location=location,
        location_type=loc_type,
        salary_min=_to_float(sal_min),
        salary_max=_to_float(sal_max),
        description=description[:2000],
        required_skills=skills,
        posted_date=posted_date,
        job_type="full-time",
    )


# ---------------------------------------------------------------------------
# Apify — LinkedIn scraper  (actor: misceres/linkedin-jobs-scraper)
# ---------------------------------------------------------------------------

def search_linkedin_apify(
    profile: UserProfile,
    config: SearchConfig,
    api_token: str,
) -> list[JobListing]:
    """Scrape LinkedIn Jobs via Apify's misceres/linkedin-jobs-scraper actor."""
    jobs: list[JobListing] = []
    queries = [t for t in profile.target_titles if t] or [profile.field]

    for query in queries[:2]:
        try:
            run_input = {
                "title": query,
                "location": "United States",
                "workType": "remote",          # prefer remote first
                "count": config.adzuna_results_per_query,
                "publishedAt": "r604800",       # last 7 days
            }
            items = _run_apify_actor(LINKEDIN_ACTOR_ID, run_input, api_token)
            for item in items:
                job = _parse_linkedin_item(item, profile)
                if job:
                    jobs.append(job)
        except Exception as exc:
            print(f"[LinkedIn/Apify] Warning: {exc}")

    return _deduplicate(jobs)


def _parse_linkedin_item(item: dict, profile: UserProfile) -> Optional[JobListing]:
    job_id_raw = item.get("id") or item.get("jobUrl", "")
    if not job_id_raw:
        return None

    title = item.get("title", "")
    company = item.get("companyName") or item.get("company", "Unknown")
    location = item.get("location", "")
    description = item.get("description", "")
    apply_url = item.get("jobUrl") or item.get("applyUrl", "")

    # Salary (LinkedIn often doesn't include it)
    sal_range = item.get("salaryRange") or {}
    sal_min = sal_range.get("min") if isinstance(sal_range, dict) else None
    sal_max = sal_range.get("max") if isinstance(sal_range, dict) else None

    # Work type
    work_type = (item.get("workType") or "").lower()
    if "remote" in work_type:
        loc_type = LocationType.REMOTE
    elif "hybrid" in work_type:
        loc_type = LocationType.HYBRID
    else:
        loc_type = _detect_location_type(f"{title} {location} {description}")

    # Date
    posted_str = item.get("postedAt") or ""
    try:
        posted_date = datetime.fromisoformat(posted_str.replace("Z", "+00:00")).date()
    except (ValueError, AttributeError):
        posted_date = None

    all_skills = profile.required_skills + profile.preferred_skills
    skills = _extract_skills(description, all_skills)

    return JobListing(
        job_id=_make_job_id("linkedin", str(job_id_raw)),
        source_platform="linkedin",
        apply_url=apply_url,
        title=title,
        company=company,
        location=location,
        location_type=loc_type,
        salary_min=float(sal_min) if sal_min else None,
        salary_max=float(sal_max) if sal_max else None,
        description=description[:2000],
        required_skills=skills,
        posted_date=posted_date,
        job_type=item.get("employmentType", "full-time").lower(),
    )


# ---------------------------------------------------------------------------
# Demo / mock data for testing without API keys
# ---------------------------------------------------------------------------

def generate_demo_listings(profile: UserProfile) -> list[JobListing]:
    """Generate realistic demo listings when no Apify token is configured."""
    titles = profile.target_titles or [profile.field or "Software Engineer"]
    skills = profile.required_skills or ["Python", "SQL", "APIs"]
    today = date.today()

    demos = [
        {
            "title": f"Senior {titles[0]}",
            "company": "TechCorp Inc.",
            "location": "Remote",
            "location_type": LocationType.REMOTE,
            "salary_min": (profile.minimum_salary_usd or 90000) + 10000,
            "salary_max": (profile.preferred_salary_usd or 120000) + 20000,
            "description": (
                f"We are looking for a talented {titles[0]} to join our growing team. "
                f"Work with {', '.join(skills[:3])} and collaborate with a remote-first team. "
                "Competitive salary, equity, and full benefits. Strong problem-solving skills required."
            ),
            "apply_url": "https://techcorp.example.com/jobs/123",
            "platform": "indeed",
        },
        {
            "title": titles[0],
            "company": "StartupXYZ",
            "location": "New York, NY (Hybrid)",
            "location_type": LocationType.HYBRID,
            "salary_min": profile.minimum_salary_usd or 85000,
            "salary_max": profile.preferred_salary_usd or 115000,
            "description": (
                f"Join our fast-growing startup as a {titles[0]}. "
                f"Ideal candidate has experience with {', '.join(skills[:2])} and thrives in a startup environment. "
                "Hybrid work, generous PTO, and equity."
            ),
            "apply_url": "https://startupxyz.example.com/careers/456",
            "platform": "linkedin",
        },
        {
            "title": f"Lead {titles[0]}",
            "company": "Enterprise Solutions LLC",
            "location": profile.current_location or "San Francisco, CA",
            "location_type": LocationType.ON_SITE,
            "salary_min": profile.preferred_salary_usd or 120000,
            "salary_max": (profile.preferred_salary_usd or 120000) + 40000,
            "description": (
                f"Enterprise Solutions is hiring a Lead {titles[0]} to drive our product roadmap. "
                f"Must have 5+ years experience and strong skills in {', '.join(skills[:3])}. "
                "Healthcare, 401k, and RSUs."
            ),
            "apply_url": "https://enterprise.example.com/jobs/789",
            "platform": "indeed",
        },
        {
            "title": f"Remote {titles[0]}",
            "company": "Global Tech Partners",
            "location": "Remote — Worldwide",
            "location_type": LocationType.REMOTE,
            "salary_min": profile.minimum_salary_usd or 80000,
            "salary_max": profile.preferred_salary_usd or 110000,
            "description": (
                f"Fully remote opportunity for an experienced {titles[0]}. "
                f"Core skills: {', '.join(skills[:4])}. Async-friendly culture."
            ),
            "apply_url": "https://globaltech.example.com/openings/321",
            "platform": "linkedin",
        },
        {
            "title": f"Mid-Level {titles[0]}",
            "company": "InnovateCo",
            "location": "Austin, TX (Hybrid)",
            "location_type": LocationType.HYBRID,
            "salary_min": (profile.minimum_salary_usd or 80000) - 5000,
            "salary_max": (profile.minimum_salary_usd or 80000) + 25000,
            "description": (
                f"InnovateCo is seeking a motivated {titles[0]}. "
                f"Proficiency in {', '.join(skills[:2])} required. "
                "Mentorship program and flexible hours."
            ),
            "apply_url": "https://innovateco.example.com/jobs/654",
            "platform": "indeed",
        },
    ]

    return [
        JobListing(
            job_id=f"demo_{i:04d}",
            source_platform=d["platform"],
            apply_url=d["apply_url"],
            title=d["title"],
            company=d["company"],
            location=d["location"],
            location_type=d["location_type"],
            salary_min=d.get("salary_min"),
            salary_max=d.get("salary_max"),
            description=d["description"],
            required_skills=skills[:2],
            preferred_skills=skills[2:],
            posted_date=today,
        )
        for i, d in enumerate(demos)
    ]


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def collect_jobs(
    profile: UserProfile,
    config: SearchConfig,
) -> list[JobListing]:
    """
    Collect job listings from Indeed and LinkedIn via Apify.
    Falls back to demo data if APIFY_API_TOKEN is not set.
    """
    api_token = get_env("APIFY_API_TOKEN")

    if not api_token:
        print(
            "No APIFY_API_TOKEN found — using demo listings.\n"
            "Set APIFY_API_TOKEN in your .env file for real Indeed + LinkedIn results."
        )
        return generate_demo_listings(profile)

    all_jobs: list[JobListing] = []

    print("Searching Indeed via Apify...")
    indeed_jobs = search_indeed_apify(profile, config, api_token)
    print(f"  → {len(indeed_jobs)} listings from Indeed")
    all_jobs.extend(indeed_jobs)

    print("Searching LinkedIn via Apify...")
    linkedin_jobs = search_linkedin_apify(profile, config, api_token)
    print(f"  → {len(linkedin_jobs)} listings from LinkedIn")
    all_jobs.extend(linkedin_jobs)

    all_jobs = _deduplicate(all_jobs)

    if not all_jobs:
        print("No listings returned — falling back to demo data.")
        return generate_demo_listings(profile)

    if len(all_jobs) < config.min_listings_per_session:
        print(
            f"Only {len(all_jobs)} listings found (target: {config.min_listings_per_session}). "
            "Consider broadening your target titles in user_profile.yaml."
        )

    return all_jobs
