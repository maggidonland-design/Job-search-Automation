"""
Email manager — sends approval requests, application confirmations, and follow-ups
via the Gmail API (OAuth2).

Authentication:
  1. Download credentials.json from Google Cloud Console (Gmail API enabled)
  2. Run `python main.py auth` once to authorize → creates token.json
  3. All subsequent sends use the cached token (auto-refreshed)

All emails sent on the user's behalf are CC'd to the user.
No application is submitted without explicit user approval.
"""
from __future__ import annotations

import base64
import os
from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from src.config_loader import get_env
from src.models import ApplicationRecord, CoverLetter, JobListing, UserProfile

CREDENTIALS_PATH = Path(get_env("GOOGLE_CREDENTIALS_PATH") or "credentials.json")
TOKEN_PATH = Path(get_env("GOOGLE_TOKEN_PATH") or "token.json")

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
]


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def _get_gmail_service():
    """Build and return an authenticated Gmail API service object."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError(
            "Google API packages not installed.\n"
            "Run: pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        )

    creds = None

    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), GMAIL_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Google credentials not found at '{CREDENTIALS_PATH}'.\n"
                    "Download credentials.json from Google Cloud Console "
                    "(APIs & Services → Credentials → OAuth 2.0 Client IDs).\n"
                    "Then run: python main.py auth"
                )
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_PATH), GMAIL_SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)


def run_auth_flow() -> None:
    """
    Run the one-time OAuth2 authorization flow.
    Call via: python main.py auth
    """
    print("Starting Gmail OAuth2 authorization...")
    _get_gmail_service()
    print(f"✅ Authorization complete. Token saved to '{TOKEN_PATH}'.")


def is_email_configured() -> bool:
    """Return True if Gmail credentials are in place."""
    return TOKEN_PATH.exists() or CREDENTIALS_PATH.exists()


# ---------------------------------------------------------------------------
# Core send helper
# ---------------------------------------------------------------------------

def _build_message(
    sender: str,
    to: str,
    subject: str,
    body: str,
    cc: list[str] | None = None,
) -> dict:
    """Build a base64-encoded Gmail API message."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg.attach(MIMEText(body, "plain", "utf-8"))
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return {"raw": raw}


def _send_via_gmail_api(
    to: str,
    subject: str,
    body: str,
    sender_email: str,
    cc: list[str] | None = None,
) -> bool:
    """Send an email using the Gmail API. Returns True on success."""
    try:
        service = _get_gmail_service()
        message = _build_message(sender_email, to, subject, body, cc)
        service.users().messages().send(userId="me", body=message).execute()
        return True
    except FileNotFoundError as exc:
        print(f"⚠ Gmail not configured: {exc}")
        return False
    except Exception as exc:
        print(f"✗ Gmail send failed: {exc}")
        return False


def _send_email(
    to: str,
    subject: str,
    body: str,
    sender_email: str,
    cc: list[str] | None = None,
) -> bool:
    """
    Route email through Gmail API. Prints to terminal as fallback.
    """
    if not is_email_configured():
        print(
            f"\n⚠ Gmail not configured — printing email to terminal instead.\n"
            f"Run 'python main.py auth' to set up Gmail.\n"
            f"Subject: {subject}\nTo: {to}\n"
            f"{'─'*60}\n{body}\n{'─'*60}"
        )
        return False

    return _send_via_gmail_api(to, subject, body, sender_email, cc)


# ---------------------------------------------------------------------------
# Approval request emails (Step 5)
# ---------------------------------------------------------------------------

def send_approval_request(
    job: JobListing,
    cover_letter: CoverLetter,
    profile: UserProfile,
    rank: int,
) -> bool:
    """Email the cover letter draft to the user for approval."""
    subject = (
        f"[ACTION REQUIRED] Cover Letter for {job.title} at {job.company} — Please Approve"
    )
    salary_str = _format_salary(job)
    score_lines = "\n".join(
        f"  • {k.replace('_', ' ').title()}: {v:.0f}pts"
        for k, v in job.score_breakdown.items()
    )

    first_name = profile.full_name.split()[0] if profile.full_name else "there"
    body = f"""Hi {first_name},

Your job search automation has found a strong match and drafted a cover letter for your review.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
JOB #{rank}: {job.title}
Company:  {job.company}
Location: {job.location}
Salary:   {salary_str}
Source:   {job.source_platform.upper()}
Apply:    {job.apply_url}
Score:    {job.score}/100
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

WHY THIS SCORED WELL:
{score_lines}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
COVER LETTER DRAFT ({cover_letter.word_count} words)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{cover_letter.content}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

ACTIONS:
✅ APPROVE — Reply: "Approve {job.title}"
✏️  EDIT   — Reply with your specific changes
❌ SKIP   — Reply: "Skip {job.title}"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

No application has been submitted yet — your approval is required.

Best,
Job Search Automation
"""

    return _send_email(
        to=profile.email,
        subject=subject,
        body=body,
        sender_email=profile.email,
    )


# ---------------------------------------------------------------------------
# Application submission confirmation (Step 6)
# ---------------------------------------------------------------------------

def send_application_to_recruiter(
    job: JobListing,
    cover_letter: CoverLetter,
    profile: UserProfile,
    recruiter_email: str,
) -> bool:
    """Send application email to a recruiter (CC's the user)."""
    subject = f"Application for {job.title} — {profile.full_name}"
    body = f"""Dear Hiring Team,

{cover_letter.content}

---
{profile.full_name}
{profile.email} | {profile.phone}
{profile.linkedin_url}
{profile.portfolio_url}

Please find my resume attached.
"""
    return _send_email(
        to=recruiter_email,
        subject=subject,
        body=body,
        sender_email=profile.email,
        cc=[profile.email],
    )


def send_application_confirmation(
    job: JobListing,
    profile: UserProfile,
    method: str,
) -> bool:
    """Notify user their application was submitted."""
    subject = f"✅ Application Submitted: {job.title} at {job.company}"
    first_name = profile.full_name.split()[0] if profile.full_name else "there"
    body = f"""Hi {first_name},

Your application has been submitted!

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Job Title:  {job.title}
Company:    {job.company}
Location:   {job.location}
Submitted:  {date.today().strftime('%B %d, %Y')}
Method:     {method}
Apply URL:  {job.apply_url}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

NEXT STEPS:
• A follow-up reminder is scheduled for 7 days from now
• Check your Application Tracker in Google Sheets for status

Good luck! 🍀

Best,
Job Search Automation
"""
    return _send_email(
        to=profile.email,
        subject=subject,
        body=body,
        sender_email=profile.email,
    )


# ---------------------------------------------------------------------------
# Follow-up emails (Step 7)
# ---------------------------------------------------------------------------

def send_follow_up_draft(
    record: ApplicationRecord,
    profile: UserProfile,
    days_since_applying: int,
) -> str:
    """Generate a polite follow-up email draft (does NOT send it)."""
    return f"""Subject: Following Up — {record.job_title} Application

Dear Hiring Team,

I hope this message finds you well. I'm following up on my application for the {record.job_title} position, submitted {days_since_applying} days ago.

I remain very excited about the opportunity to contribute to your team and would love to learn about next steps. Please don't hesitate to reach out if you need any additional information.

Thank you for your time and consideration.

Best regards,
{profile.full_name}
{profile.email} | {profile.phone}
{profile.linkedin_url}
"""


def send_follow_up_request(
    record: ApplicationRecord,
    profile: UserProfile,
    days_since_applying: int,
) -> bool:
    """Email the user asking if they'd like to send a follow-up."""
    subject = (
        f"[Follow-Up Needed] {record.job_title} at {record.company} "
        f"({days_since_applying} days — no response)"
    )
    draft = send_follow_up_draft(record, profile, days_since_applying)
    first_name = profile.full_name.split()[0] if profile.full_name else "there"
    body = f"""Hi {first_name},

It has been {days_since_applying} days since you applied to {record.job_title} at {record.company} with no response.

Here is a draft follow-up for your review:

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{draft}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

ACTIONS:
✅ SEND    — Reply "Send follow-up {record.job_title}"
✏️  EDIT   — Reply with changes
❌ ARCHIVE — Reply "Archive {record.job_title}"

Best,
Job Search Automation
"""
    return _send_email(
        to=profile.email,
        subject=subject,
        body=body,
        sender_email=profile.email,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _format_salary(job: JobListing) -> str:
    if job.salary_min and job.salary_max:
        return f"${job.salary_min:,.0f} – ${job.salary_max:,.0f}"
    elif job.salary_max:
        return f"Up to ${job.salary_max:,.0f}"
    elif job.salary_min:
        return f"From ${job.salary_min:,.0f}"
    return "Not specified"
