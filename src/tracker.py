"""
Application tracker — persists all application records to a CSV file.

Columns match the spec:
  Job Title | Company | Date Applied | Method | Status | Follow-up Date | Notes
"""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from src.models import ApplicationMethod, ApplicationRecord, ApplicationStatus, JobListing

DATA_DIR = Path(__file__).parent.parent / "data"
TRACKER_FILE = DATA_DIR / "applications.csv"

FIELDNAMES = [
    "job_id",
    "job_title",
    "company",
    "apply_url",
    "status",
    "method",
    "date_applied",
    "follow_up_date",
    "cover_letter_approved",
    "email_sent",
    "response_received",
    "notes",
    "created_at",
    "updated_at",
]


def _ensure_tracker_exists() -> None:
    """Create the tracker CSV with headers if it doesn't exist."""
    DATA_DIR.mkdir(exist_ok=True)
    if not TRACKER_FILE.exists():
        with open(TRACKER_FILE, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
            writer.writeheader()


def _load_all() -> list[dict]:
    """Load all records from the CSV as raw dicts."""
    _ensure_tracker_exists()
    with open(TRACKER_FILE, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _save_all(records: list[dict]) -> None:
    """Overwrite the CSV with the given records."""
    _ensure_tracker_exists()
    with open(TRACKER_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(records)


def _record_to_dict(record: ApplicationRecord) -> dict:
    return {
        "job_id": record.job_id,
        "job_title": record.job_title,
        "company": record.company,
        "apply_url": record.apply_url,
        "status": record.status.value,
        "method": record.method.value,
        "date_applied": record.date_applied.isoformat() if record.date_applied else "",
        "follow_up_date": record.follow_up_date.isoformat() if record.follow_up_date else "",
        "cover_letter_approved": str(record.cover_letter_approved),
        "email_sent": str(record.email_sent),
        "response_received": str(record.response_received),
        "notes": record.notes,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
    }


def _dict_to_record(row: dict) -> ApplicationRecord:
    def parse_date(s: str):
        return date.fromisoformat(s) if s else None

    def parse_dt(s: str):
        return datetime.fromisoformat(s) if s else datetime.now()

    return ApplicationRecord(
        job_id=row["job_id"],
        job_title=row["job_title"],
        company=row["company"],
        apply_url=row["apply_url"],
        status=ApplicationStatus(row.get("status", ApplicationStatus.PENDING_REVIEW.value)),
        method=ApplicationMethod(row.get("method", ApplicationMethod.UNKNOWN.value)),
        date_applied=parse_date(row.get("date_applied", "")),
        follow_up_date=parse_date(row.get("follow_up_date", "")),
        cover_letter_approved=row.get("cover_letter_approved", "").lower() == "true",
        email_sent=row.get("email_sent", "").lower() == "true",
        response_received=row.get("response_received", "").lower() == "true",
        notes=row.get("notes", ""),
        created_at=parse_dt(row.get("created_at", "")),
        updated_at=parse_dt(row.get("updated_at", "")),
    )


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def load_all_records() -> list[ApplicationRecord]:
    """Load all application records."""
    rows = _load_all()
    return [_dict_to_record(r) for r in rows]


def get_record(job_id: str) -> ApplicationRecord | None:
    """Fetch a single record by job_id."""
    for row in _load_all():
        if row["job_id"] == job_id:
            return _dict_to_record(row)
    return None


def upsert_record(record: ApplicationRecord) -> None:
    """Insert or update a record (matched by job_id)."""
    record.updated_at = datetime.now()
    rows = _load_all()
    new_row = _record_to_dict(record)

    for i, row in enumerate(rows):
        if row["job_id"] == record.job_id:
            rows[i] = new_row
            _save_all(rows)
            return

    rows.append(new_row)
    _save_all(rows)


def add_application(
    job: JobListing,
    method: ApplicationMethod = ApplicationMethod.UNKNOWN,
) -> ApplicationRecord:
    """Create a new application record for a job."""
    from datetime import timedelta

    today = date.today()
    record = ApplicationRecord(
        job_id=job.job_id,
        job_title=job.title,
        company=job.company,
        apply_url=job.apply_url,
        status=ApplicationStatus.PENDING_REVIEW,
        method=method,
        date_applied=today,
        follow_up_date=today + timedelta(days=7),
    )
    upsert_record(record)
    return record


def mark_submitted(job_id: str, method: ApplicationMethod) -> ApplicationRecord | None:
    """Mark an application as submitted."""
    record = get_record(job_id)
    if not record:
        return None
    record.status = ApplicationStatus.SUBMITTED
    record.method = method
    record.date_applied = date.today()
    upsert_record(record)
    return record


def mark_approved(job_id: str) -> ApplicationRecord | None:
    """Mark cover letter as approved."""
    record = get_record(job_id)
    if not record:
        return None
    record.status = ApplicationStatus.APPROVED
    record.cover_letter_approved = True
    upsert_record(record)
    return record


def mark_skipped(job_id: str) -> ApplicationRecord | None:
    """Mark an application as skipped."""
    record = get_record(job_id)
    if not record:
        return None
    record.status = ApplicationStatus.SKIPPED
    upsert_record(record)
    return record


def get_pending_follow_ups() -> list[ApplicationRecord]:
    """Return submitted applications that are due for follow-up."""
    today = date.today()
    records = load_all_records()
    due = []
    for r in records:
        if r.status == ApplicationStatus.SUBMITTED and r.follow_up_date:
            if r.follow_up_date <= today:
                due.append(r)
    return due


def get_stats() -> dict[str, int]:
    """Return a summary of application counts by status."""
    records = load_all_records()
    stats: dict[str, int] = {}
    for r in records:
        key = r.status.value
        stats[key] = stats.get(key, 0) + 1
    return stats


def print_tracker_summary() -> None:
    """Print a formatted summary of the application tracker."""
    stats = get_stats()
    records = load_all_records()

    print("\n📊 Application Tracker Summary")
    print("─" * 40)
    for status, count in stats.items():
        print(f"  {status.replace('_', ' ').title():25} {count}")
    print(f"  {'Total':25} {len(records)}")
    print("─" * 40)

    recent = sorted(records, key=lambda r: r.updated_at, reverse=True)[:5]
    if recent:
        print("\n📋 Recent Applications:")
        for r in recent:
            date_str = r.date_applied.strftime("%b %d") if r.date_applied else "pending"
            print(f"  • {r.job_title} @ {r.company} ({date_str}) — {r.status.value}")
