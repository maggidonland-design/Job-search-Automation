"""
Loads and validates configuration from YAML files and environment variables.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.models import SearchConfig, UserProfile

# Load .env at import time
load_dotenv()

CONFIG_DIR = Path(__file__).parent.parent / "config"


def _load_yaml(filename: str) -> dict[str, Any]:
    path = CONFIG_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with open(path, "r") as f:
        return yaml.safe_load(f) or {}


def load_user_profile() -> UserProfile:
    """Load and parse user_profile.yaml into a UserProfile model."""
    raw = _load_yaml("user_profile.yaml")

    personal = raw.get("personal", {})
    career = raw.get("career", {})
    skills = raw.get("skills", {})
    salary = raw.get("salary", {})
    cl = raw.get("cover_letter", {})
    loc_prefs = raw.get("location_preferences", [])

    return UserProfile(
        full_name=personal.get("full_name", ""),
        email=personal.get("email", ""),
        phone=personal.get("phone", ""),
        linkedin_url=personal.get("linkedin_url", ""),
        portfolio_url=personal.get("portfolio_url", ""),
        current_location=personal.get("current_location", ""),
        open_to_relocation=personal.get("open_to_relocation", False),
        field=career.get("field", ""),
        target_titles=career.get("target_titles") or [],
        years_of_experience=career.get("years_of_experience", 0),
        experience_level=career.get("experience_level", "mid"),
        highest_qualification=career.get("highest_qualification", ""),
        required_skills=skills.get("required") or [],
        preferred_skills=skills.get("preferred") or [],
        certifications=skills.get("certifications") or [],
        preferred_salary_usd=float(salary.get("preferred_usd", 0)),
        minimum_salary_usd=float(salary.get("minimum_usd", 0)),
        cover_letter_tone=cl.get("tone", "confident"),
        achievements=cl.get("achievements") or [],
        resume_path=cl.get("resume_path", ""),
        job_types=raw.get("job_type") or ["full-time"],
    )


def load_search_config() -> SearchConfig:
    """Load and parse search_config.yaml into a SearchConfig model."""
    raw = _load_yaml("search_config.yaml")

    search = raw.get("search", {})
    weights = raw.get("scoring_weights", {})
    follow_up = raw.get("follow_up", {})
    platforms = raw.get("platforms", {})
    cl = raw.get("cover_letter", {})

    return SearchConfig(
        min_listings_per_session=search.get("min_listings_per_session", 20),
        results_to_show=search.get("results_to_show", 10),
        max_qualification_mismatch=search.get("max_qualification_mismatch", 0.60),
        scoring_weights={
            "location_match": weights.get("location_match", 0.30),
            "salary_match": weights.get("salary_match", 0.20),
            "qualification_match": weights.get("qualification_match", 0.25),
            "company_reputation": weights.get("company_reputation", 0.10),
            "seniority_match": weights.get("seniority_match", 0.10),
            "deadline_urgency": weights.get("deadline_urgency", 0.05),
        },
        first_follow_up_days=follow_up.get("first_follow_up_days", 7),
        archive_after_days=follow_up.get("archive_after_days", 14),
        max_follow_ups=follow_up.get("max_follow_ups", 2),
        jsearch_enabled=platforms.get("jsearch", {}).get("enabled", True),
        jsearch_results_per_query=platforms.get("jsearch", {}).get("results_per_query", 10),
        adzuna_enabled=platforms.get("adzuna", {}).get("enabled", True),
        adzuna_results_per_query=platforms.get("adzuna", {}).get("results_per_query", 20),
        cover_letter_min_words=cl.get("min_words", 300),
        cover_letter_max_words=cl.get("max_words", 400),
        cover_letter_model=cl.get("model", "claude-opus-4-6"),
    )


def get_env(key: str, required: bool = False) -> str:
    """Get an environment variable, optionally raising if missing."""
    value = os.environ.get(key, "")
    if required and not value:
        raise EnvironmentError(
            f"Required environment variable '{key}' is not set.\n"
            f"Copy .env.example to .env and fill in your values."
        )
    return value
