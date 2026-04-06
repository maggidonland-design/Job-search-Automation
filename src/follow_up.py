"""
Follow-up reminder system.

Checks for submitted applications that are due for follow-up and
sends draft follow-up emails to the user for approval before sending.
"""
from __future__ import annotations

from datetime import date, timedelta

from src.email_manager import send_follow_up_request
from src.models import ApplicationRecord, ApplicationStatus, UserProfile
from src.tracker import get_pending_follow_ups, load_all_records, upsert_record


def check_and_send_follow_ups(profile: UserProfile, dry_run: bool = False) -> list[str]:
    """
    Check for applications due for follow-up and send reminder emails.

    Returns a list of job titles that triggered follow-ups.
    """
    today = date.today()
    due = get_pending_follow_ups()
    triggered = []

    for record in due:
        if not record.date_applied:
            continue

        days_since = (today - record.date_applied).days

        if days_since >= 7 and record.status == ApplicationStatus.SUBMITTED:
            if dry_run:
                print(
                    f"[DRY RUN] Would send follow-up for: {record.job_title} @ {record.company} "
                    f"({days_since} days since applying)"
                )
            else:
                sent = send_follow_up_request(record, profile, days_since)
                if sent:
                    # Move follow-up date forward to avoid repeated nagging
                    record.follow_up_date = today + timedelta(days=7)
                    record.status = ApplicationStatus.FOLLOW_UP_SENT
                    upsert_record(record)
                    triggered.append(record.job_title)
                    print(f"✉️  Follow-up reminder sent for: {record.job_title} @ {record.company}")

    return triggered


def get_overdue_applications(archive_after_days: int = 14) -> list[ApplicationRecord]:
    """
    Return applications that have been in 'submitted' or 'follow_up_sent'
    status for more than archive_after_days with no response.
    """
    today = date.today()
    records = load_all_records()
    overdue = []

    for r in records:
        if r.status not in (ApplicationStatus.SUBMITTED, ApplicationStatus.FOLLOW_UP_SENT):
            continue
        if not r.date_applied:
            continue
        days_since = (today - r.date_applied).days
        if days_since >= archive_after_days:
            overdue.append(r)

    return overdue


def print_follow_up_report(archive_after_days: int = 14) -> None:
    """Print a report of applications needing attention."""
    due = get_pending_follow_ups()
    overdue = get_overdue_applications(archive_after_days)

    today = date.today()

    if due:
        print(f"\n⏰ Follow-Ups Due ({len(due)}):")
        print("─" * 50)
        for r in due:
            days = (today - r.date_applied).days if r.date_applied else 0
            print(f"  • {r.job_title} @ {r.company} ({days} days ago) — {r.apply_url}")
    else:
        print("\n✅ No follow-ups due today.")

    if overdue:
        print(f"\n⚠️  Applications to Consider Archiving ({len(overdue)}):")
        print("─" * 50)
        for r in overdue:
            days = (today - r.date_applied).days if r.date_applied else 0
            print(
                f"  • {r.job_title} @ {r.company} ({days} days ago) — "
                f"consider archiving or pursuing further."
            )
