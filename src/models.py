"""
Data models for the Job Search Automation system.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ApplicationStatus(str, Enum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    SKIPPED = "skipped"
    SUBMITTED = "submitted"
    FOLLOW_UP_SENT = "follow_up_sent"
    RESPONSE_RECEIVED = "response_received"
    ARCHIVED = "archived"


class ApplicationMethod(str, Enum):
    EMAIL = "email"
    COMPANY_PORTAL = "company_portal"
    LINKEDIN_EASY_APPLY = "linkedin_easy_apply"
    UNKNOWN = "unknown"


class LocationType(str, Enum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ON_SITE = "on_site"
    UNKNOWN = "unknown"


class JobListing(BaseModel):
    """Represents a single job listing from any platform."""

    # Identifiers
    job_id: str
    source_platform: str  # "jsearch", "adzuna", "linkedin", "indeed"
    apply_url: str

    # Core details
    title: str
    company: str
    location: str
    location_type: LocationType = LocationType.UNKNOWN

    # Compensation
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = "USD"

    # Job content
    description: str = ""
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    experience_level: Optional[str] = None
    job_type: Optional[str] = None  # full-time, part-time, contract

    # Metadata
    posted_date: Optional[date] = None
    application_deadline: Optional[date] = None
    company_size: Optional[str] = None
    company_rating: Optional[float] = None  # Glassdoor-style 1-5

    # Scoring
    score: float = 0.0
    score_breakdown: dict[str, float] = Field(default_factory=dict)


class CoverLetter(BaseModel):
    """A generated cover letter for a specific job."""

    job_id: str
    job_title: str
    company: str
    content: str
    word_count: int
    generated_at: datetime = Field(default_factory=datetime.now)
    approved: bool = False
    edits_requested: Optional[str] = None


class ApplicationRecord(BaseModel):
    """Tracks a single job application through its lifecycle."""

    # References
    job_id: str
    job_title: str
    company: str
    apply_url: str

    # Application details
    status: ApplicationStatus = ApplicationStatus.PENDING_REVIEW
    method: ApplicationMethod = ApplicationMethod.UNKNOWN
    date_applied: Optional[date] = None
    follow_up_date: Optional[date] = None

    # Tracking
    cover_letter_approved: bool = False
    email_sent: bool = False
    response_received: bool = False
    notes: str = ""
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)


class UserProfile(BaseModel):
    """Parsed user profile from YAML config."""

    # Personal
    full_name: str = ""
    email: str = ""
    phone: str = ""
    linkedin_url: str = ""
    portfolio_url: str = ""
    current_location: str = ""
    open_to_relocation: bool = False

    # Career
    field: str = ""
    target_titles: list[str] = Field(default_factory=list)
    years_of_experience: int = 0
    experience_level: str = "mid"
    highest_qualification: str = ""

    # Skills
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)

    # Salary
    preferred_salary_usd: float = 0
    minimum_salary_usd: float = 0

    # Cover letter prefs
    cover_letter_tone: str = "confident"
    achievements: list[dict] = Field(default_factory=list)
    resume_path: str = ""

    # Job type
    job_types: list[str] = Field(default_factory=list)


class SearchConfig(BaseModel):
    """Parsed search configuration."""

    min_listings_per_session: int = 20
    results_to_show: int = 10
    max_qualification_mismatch: float = 0.60

    scoring_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "location_match": 0.30,
            "salary_match": 0.20,
            "qualification_match": 0.25,
            "company_reputation": 0.10,
            "seniority_match": 0.10,
            "deadline_urgency": 0.05,
        }
    )

    first_follow_up_days: int = 7
    archive_after_days: int = 14
    max_follow_ups: int = 2

    jsearch_enabled: bool = True
    jsearch_results_per_query: int = 10
    adzuna_enabled: bool = True
    adzuna_results_per_query: int = 20

    cover_letter_min_words: int = 300
    cover_letter_max_words: int = 400
    cover_letter_model: str = "claude-opus-4-6"
