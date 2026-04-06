"""
Job search module — queries JSearch (RapidAPI) and Adzuna to collect listings
from Indeed, LinkedIn, and other major job boards.
"""
from __future__ import annotations

import hashlib
import time
from datetime import date, datetime
from typing import Optional

import requests

from src.config_loader import get_env
from src.models import JobListing, LocationType, SearchConfig, UserProfile


def _detect_location_type(text: str) -> LocationType:
    """Infer whether a job is remote, hybrid, or on-site from its description/title."""
    lower = text.lower()
    if any(w in lower for w in ["remote", "work from home", "wfh", "anywhere"]):
        return LocationType.REMOTE
    if any(w in lower for w in ["hybrid", "flexible", "partially remote"]):
        return LocationType.HYBRID
    if any(w in lower for w in ["on-site", "onsite", "in office", "in-office"]):
        return LocationType.ON_SITE
    return LocationType.UNKNOWN


def _extract_skills(description: str, known_skills: list[str]) -> list[str]:
    """Extract skills from a job description by matching known skill terms."""
    lower = description.lower()
    return [skill for skill in known_skills if skill.lower() in lower]


def _make_job_id(platform: str, raw_id: str) -> str:
    """Create a stable job ID from platform + raw identifier."""
    key = f"{platform}:{raw_id}"
    return hashlib.md5(key.encode()).hexdigest()[:16]


# ---------------------------------------------------------------------------
# JSearch (RapidAPI) — aggregates Indeed, LinkedIn, Glassdoor, etc.
# ---------------------------------------------------------------------------

JSEARCH_URL = "https://jsearch.p.rapidapi.com/search"
JSEARCH_HOST = "jsearch.p.rapidapi.com"


def search_jsearch(
    profile: UserProfile,
    config: SearchConfig,
    api_key: str,
) -> list[JobListing]:
    """Query JSearch API for jobs matching the user profile."""
    jobs: list[JobListing] = []

    # Build query strings for each target title
    queries = profile.target_titles if profile.target_titles else [profile.field]
    queries = [q for q in queries if q]

    # Add location context
    location = "remote" if True else profile.current_location  # prioritise remote

    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": JSEARCH_HOST,
    }

    for query in queries[:3]:  # cap at 3 queries to stay within free tier
        try:
            # First search remote
            for location_filter in ["remote", profile.current_location]:
                if not location_filter:
                    continue
                params = {
                    "query": f"{query} {location_filter}",
                    "page": "1",
                    "num_pages": "1",
                    "date_posted": "month",
                    "employment_types": "FULLTIME",
                }

                response = requests.get(
                    JSEARCH_URL, headers=headers, params=params, timeout=15
                )
                response.raise_for_status()
                data = response.json()

                for item in data.get("data", []):
                    job = _parse_jsearch_item(item, profile)
                    if job:
                        jobs.append(job)

                time.sleep(0.5)  # polite rate limiting

        except requests.RequestException as exc:
            # Non-fatal — fall through to other sources
            print(f"[JSearch] Warning: {exc}")

    return _deduplicate(jobs)


def _parse_jsearch_item(item: dict, profile: UserProfile) -> Optional[JobListing]:
    """Parse a single JSearch API result into a JobListing."""
    job_id_raw = item.get("job_id", "")
    if not job_id_raw:
        return None

    title = item.get("job_title", "")
    company = item.get("employer_name", "")
    description = item.get("job_description", "")
    apply_url = item.get("job_apply_link", "") or item.get("job_google_link", "")

    # Location
    city = item.get("job_city", "")
    state = item.get("job_state", "")
    country = item.get("job_country", "US")
    is_remote = item.get("job_is_remote", False)
    location_str = "Remote" if is_remote else f"{city}, {state}".strip(", ")

    # Location type
    loc_type = LocationType.REMOTE if is_remote else _detect_location_type(
        f"{title} {description}"
    )

    # Salary
    sal_min = item.get("job_min_salary")
    sal_max = item.get("job_max_salary")

    # Dates
    posted_ts = item.get("job_posted_at_timestamp")
    posted_date = (
        datetime.fromtimestamp(posted_ts).date() if posted_ts else None
    )

    # Skills inference
    all_skills = profile.required_skills + profile.preferred_skills
    detected_skills = _extract_skills(description, all_skills)

    return JobListing(
        job_id=_make_job_id("jsearch", job_id_raw),
        source_platform="jsearch",
        apply_url=apply_url,
        title=title,
        company=company,
        location=location_str,
        location_type=loc_type,
        salary_min=float(sal_min) if sal_min else None,
        salary_max=float(sal_max) if sal_max else None,
        description=description[:2000],  # truncate for storage
        required_skills=detected_skills,
        posted_date=posted_date,
        job_type=item.get("job_employment_type", "").lower() or "full-time",
    )


# ---------------------------------------------------------------------------
# Adzuna API — free job search, no strict rate limits
# ---------------------------------------------------------------------------

ADZUNA_BASE_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"


def search_adzuna(
    profile: UserProfile,
    config: SearchConfig,
    app_id: str,
    api_key: str,
    country: str = "us",
) -> list[JobListing]:
    """Query Adzuna API for jobs matching the user profile."""
    jobs: list[JobListing] = []
    queries = profile.target_titles if profile.target_titles else [profile.field]
    queries = [q for q in queries if q]

    for query in queries[:3]:
        for location_query in ["remote", profile.current_location]:
            if not location_query:
                continue
            try:
                url = ADZUNA_BASE_URL.format(country=country, page=1)
                params = {
                    "app_id": app_id,
                    "app_key": api_key,
                    "results_per_page": config.adzuna_results_per_query,
                    "what": query,
                    "where": location_query,
                    "sort_by": "date",
                    "full_time": 1,
                    "content-type": "application/json",
                }

                response = requests.get(url, params=params, timeout=15)
                response.raise_for_status()
                data = response.json()

                for item in data.get("results", []):
                    job = _parse_adzuna_item(item, profile, country)
                    if job:
                        jobs.append(job)

                time.sleep(0.3)

            except requests.RequestException as exc:
                print(f"[Adzuna] Warning: {exc}")

    return _deduplicate(jobs)


def _parse_adzuna_item(
    item: dict, profile: UserProfile, country: str
) -> Optional[JobListing]:
    """Parse a single Adzuna API result into a JobListing."""
    job_id_raw = item.get("id", "")
    if not job_id_raw:
        return None

    title = item.get("title", "")
    description = item.get("description", "")
    apply_url = item.get("redirect_url", "")
    company = item.get("company", {}).get("display_name", "Unknown")
    location = item.get("location", {}).get("display_name", "")
    loc_type = _detect_location_type(f"{title} {location} {description}")

    sal_min = item.get("salary_min")
    sal_max = item.get("salary_max")

    posted_str = item.get("created", "")
    try:
        posted_date = datetime.fromisoformat(posted_str.replace("Z", "+00:00")).date()
    except (ValueError, AttributeError):
        posted_date = None

    all_skills = profile.required_skills + profile.preferred_skills
    detected_skills = _extract_skills(description, all_skills)

    return JobListing(
        job_id=_make_job_id("adzuna", str(job_id_raw)),
        source_platform="adzuna",
        apply_url=apply_url,
        title=title,
        company=company,
        location=location,
        location_type=loc_type,
        salary_min=float(sal_min) if sal_min else None,
        salary_max=float(sal_max) if sal_max else None,
        description=description[:2000],
        required_skills=detected_skills,
        posted_date=posted_date,
        job_type="full-time",
    )


# ---------------------------------------------------------------------------
# Demo / mock data for testing without API keys
# ---------------------------------------------------------------------------

def generate_demo_listings(profile: UserProfile) -> list[JobListing]:
    """
    Generate realistic demo job listings for testing when API keys aren't set.
    These are fictional examples seeded from the user's target titles and skills.
    """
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
                f"You'll work with {', '.join(skills[:3])} and collaborate with a remote-first team. "
                "Competitive salary, equity, and full benefits. "
                "Strong problem-solving skills required. Experience with cloud platforms preferred."
            ),
            "apply_url": "https://techcorp.example.com/jobs/123",
            "posted_date": today,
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
                "We offer hybrid work, generous PTO, and equity. Excellent growth opportunities."
            ),
            "apply_url": "https://startupxyz.example.com/careers/456",
            "posted_date": today,
        },
        {
            "title": f"Lead {titles[0]}",
            "company": "Enterprise Solutions LLC",
            "location": profile.current_location or "San Francisco, CA",
            "location_type": LocationType.ON_SITE,
            "salary_min": (profile.preferred_salary_usd or 120000),
            "salary_max": (profile.preferred_salary_usd or 120000) + 40000,
            "description": (
                f"Enterprise Solutions is hiring a Lead {titles[0]} to drive our product roadmap. "
                f"Must have 5+ years experience and strong skills in {', '.join(skills[:3])}. "
                "Leadership experience required. Healthcare, 401k, and RSUs."
            ),
            "apply_url": "https://enterprise.example.com/jobs/789",
            "posted_date": today,
        },
        {
            "title": f"Remote {titles[0]}",
            "company": "Global Tech Partners",
            "location": "Remote — Worldwide",
            "location_type": LocationType.REMOTE,
            "salary_min": (profile.minimum_salary_usd or 80000),
            "salary_max": (profile.preferred_salary_usd or 110000),
            "description": (
                f"Fully remote opportunity for an experienced {titles[0]}. "
                f"Work with a distributed team across timezones. "
                f"Core skills: {', '.join(skills[:4])}. Async-friendly culture."
            ),
            "apply_url": "https://globaltech.example.com/openings/321",
            "posted_date": today,
        },
        {
            "title": f"Mid-Level {titles[0]}",
            "company": "InnovateCo",
            "location": "Austin, TX (Hybrid)",
            "location_type": LocationType.HYBRID,
            "salary_min": (profile.minimum_salary_usd or 80000) - 5000,
            "salary_max": (profile.minimum_salary_usd or 80000) + 25000,
            "description": (
                f"InnovateCo is seeking a motivated {titles[0]} to join our engineering team. "
                f"2-4 years of experience preferred. Proficiency in {', '.join(skills[:2])} required. "
                "Great learning environment, mentorship program, and flexible hours."
            ),
            "apply_url": "https://innovateco.example.com/jobs/654",
            "posted_date": today,
        },
    ]

    listings = []
    for i, d in enumerate(demos):
        listing = JobListing(
            job_id=f"demo_{i:04d}",
            source_platform="demo",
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
            posted_date=d.get("posted_date"),
        )
        listings.append(listing)
    return listings


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def collect_jobs(
    profile: UserProfile,
    config: SearchConfig,
) -> list[JobListing]:
    """
    Collect job listings from all enabled platforms.
    Falls back to demo data if no API keys are configured.
    """
    all_jobs: list[JobListing] = []

    rapidapi_key = get_env("RAPIDAPI_KEY")
    adzuna_app_id = get_env("ADZUNA_APP_ID")
    adzuna_api_key = get_env("ADZUNA_API_KEY")
    adzuna_country = get_env("ADZUNA_COUNTRY") or "us"

    use_demo = not rapidapi_key and not adzuna_api_key

    if use_demo:
        print(
            "[yellow]No API keys found — using demo listings for preview.[/yellow]\n"
            "Set RAPIDAPI_KEY and/or ADZUNA credentials in your .env file for real results."
        )
        return generate_demo_listings(profile)

    if config.jsearch_enabled and rapidapi_key:
        print("Searching JSearch (Indeed + LinkedIn)...")
        jobs = search_jsearch(profile, config, rapidapi_key)
        print(f"  → Found {len(jobs)} listings from JSearch")
        all_jobs.extend(jobs)

    if config.adzuna_enabled and adzuna_app_id and adzuna_api_key:
        print("Searching Adzuna...")
        jobs = search_adzuna(profile, config, adzuna_app_id, adzuna_api_key, adzuna_country)
        print(f"  → Found {len(jobs)} listings from Adzuna")
        all_jobs.extend(jobs)

    all_jobs = _deduplicate(all_jobs)

    if len(all_jobs) < config.min_listings_per_session:
        shortfall = config.min_listings_per_session - len(all_jobs)
        print(
            f"[dim]Only {len(all_jobs)} listings found (target: "
            f"{config.min_listings_per_session}). Consider broadening search terms.[/dim]"
        )

    return all_jobs


def _deduplicate(jobs: list[JobListing]) -> list[JobListing]:
    """Remove duplicate job listings by job_id."""
    seen: set[str] = set()
    unique: list[JobListing] = []
    for job in jobs:
        if job.job_id not in seen:
            seen.add(job.job_id)
            unique.append(job)
    return unique
