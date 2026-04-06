"""
Google Docs + Google Sheets integration.

- Cover letters → saved as individual Google Docs in a designated Drive folder
- Application tracker → maintained as a Google Sheet (replaces / mirrors CSV)

Authentication uses the same OAuth2 credentials as Gmail (credentials.json / token.json).
Scopes required (add these when creating your OAuth2 client):
  https://www.googleapis.com/auth/documents
  https://www.googleapis.com/auth/spreadsheets
  https://www.googleapis.com/auth/drive.file
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.config_loader import get_env
from src.models import ApplicationRecord, CoverLetter, JobListing

CREDENTIALS_PATH = Path(get_env("GOOGLE_CREDENTIALS_PATH") or "credentials.json")
TOKEN_PATH = Path(get_env("GOOGLE_TOKEN_PATH") or "token.json")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

# Google Drive folder name for all job search documents
DRIVE_FOLDER_NAME = "Job Search Automation"
TRACKER_SHEET_NAME = "Application Tracker"

# Module-level cache for service objects and IDs
_services: dict = {}
_folder_id: str | None = None
_sheet_id: str | None = None


# ---------------------------------------------------------------------------
# Auth / service builders
# ---------------------------------------------------------------------------

def _get_creds():
    """Return valid OAuth2 credentials, refreshing if needed."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        raise ImportError(
            "Google API packages not installed.\n"
            "Run: pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        )

    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Google credentials not found at '{CREDENTIALS_PATH}'.\n"
                    "Download from Google Cloud Console → APIs & Services → Credentials.\n"
                    "Then run: python main.py auth"
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())

    return creds


def _build_service(api: str, version: str):
    key = f"{api}_{version}"
    if key not in _services:
        from googleapiclient.discovery import build
        _services[key] = build(api, version, credentials=_get_creds())
    return _services[key]


def is_google_configured() -> bool:
    return TOKEN_PATH.exists() or CREDENTIALS_PATH.exists()


# ---------------------------------------------------------------------------
# Drive folder management
# ---------------------------------------------------------------------------

def _get_or_create_folder(name: str) -> str:
    """Get the ID of a Drive folder by name, creating it if it doesn't exist."""
    global _folder_id
    if _folder_id:
        return _folder_id

    drive = _build_service("drive", "v3")

    # Search for existing folder
    query = (
        f"name='{name}' and mimeType='application/vnd.google-apps.folder' "
        f"and trashed=false"
    )
    results = drive.files().list(q=query, fields="files(id, name)").execute()
    files = results.get("files", [])

    if files:
        _folder_id = files[0]["id"]
    else:
        # Create the folder
        metadata = {
            "name": name,
            "mimeType": "application/vnd.google-apps.folder",
        }
        folder = drive.files().create(body=metadata, fields="id").execute()
        _folder_id = folder["id"]
        print(f"📁 Created Google Drive folder: '{name}'")

    return _folder_id


# ---------------------------------------------------------------------------
# Cover letter → Google Doc
# ---------------------------------------------------------------------------

def save_cover_letter_as_doc(
    cover_letter: CoverLetter,
    job: JobListing,
) -> str | None:
    """
    Create a Google Doc for a cover letter and return its URL.
    Returns None if Google Docs is not configured.
    """
    if not is_google_configured():
        return None

    try:
        folder_id = _get_or_create_folder(DRIVE_FOLDER_NAME)
        docs = _build_service("docs", "v1")
        drive = _build_service("drive", "v3")

        doc_title = f"Cover Letter — {job.title} at {job.company}"

        # Create the document
        doc = docs.documents().create(body={"title": doc_title}).execute()
        doc_id = doc["documentId"]

        # Move it into the job search folder
        drive.files().update(
            fileId=doc_id,
            addParents=folder_id,
            removeParents="root",
            fields="id, parents",
        ).execute()

        # Build the document content with formatting
        generated_at = cover_letter.generated_at.strftime("%B %d, %Y at %I:%M %p")
        full_text = (
            f"{doc_title}\n"
            f"Generated: {generated_at}\n"
            f"Match Score: {job.score}/100\n"
            f"Apply URL: {job.apply_url}\n"
            f"\n{'─' * 60}\n\n"
            f"{cover_letter.content}\n"
            f"\n{'─' * 60}\n"
            f"Word count: {cover_letter.word_count}\n"
            f"Source: {job.source_platform.upper()}\n"
        )

        # Insert content into the document
        docs.documents().batchUpdate(
            documentId=doc_id,
            body={
                "requests": [
                    {
                        "insertText": {
                            "location": {"index": 1},
                            "text": full_text,
                        }
                    },
                    # Bold the title
                    {
                        "updateTextStyle": {
                            "range": {"startIndex": 1, "endIndex": len(doc_title) + 1},
                            "textStyle": {"bold": True, "fontSize": {"magnitude": 14, "unit": "PT"}},
                            "fields": "bold,fontSize",
                        }
                    },
                ]
            },
        ).execute()

        doc_url = f"https://docs.google.com/document/d/{doc_id}/edit"
        print(f"📄 Cover letter saved to Google Docs: {doc_url}")
        return doc_url

    except Exception as exc:
        print(f"⚠ Google Docs save failed: {exc}")
        return None


# ---------------------------------------------------------------------------
# Application tracker → Google Sheets
# ---------------------------------------------------------------------------

SHEET_HEADERS = [
    "Job ID", "Job Title", "Company", "Apply URL", "Status", "Method",
    "Date Applied", "Follow-Up Date", "Score", "Cover Letter Doc URL",
    "Email Sent", "Response Received", "Notes", "Last Updated",
]


def _get_or_create_tracker_sheet() -> str:
    """Get or create the Application Tracker Google Sheet. Returns spreadsheet ID."""
    global _sheet_id
    if _sheet_id:
        return _sheet_id

    drive = _build_service("drive", "v3")
    sheets = _build_service("sheets", "v4")
    folder_id = _get_or_create_folder(DRIVE_FOLDER_NAME)

    # Search for existing sheet
    query = (
        f"name='{TRACKER_SHEET_NAME}' "
        f"and mimeType='application/vnd.google-apps.spreadsheet' "
        f"and '{folder_id}' in parents and trashed=false"
    )
    results = drive.files().list(q=query, fields="files(id, name)").execute()
    files = results.get("files", [])

    if files:
        _sheet_id = files[0]["id"]
        return _sheet_id

    # Create new spreadsheet
    spreadsheet = sheets.spreadsheets().create(
        body={
            "properties": {"title": TRACKER_SHEET_NAME},
            "sheets": [{"properties": {"title": "Applications"}}],
        }
    ).execute()
    _sheet_id = spreadsheet["spreadsheetId"]

    # Move into folder
    drive.files().update(
        fileId=_sheet_id,
        addParents=folder_id,
        removeParents="root",
        fields="id, parents",
    ).execute()

    # Write headers
    sheets.spreadsheets().values().update(
        spreadsheetId=_sheet_id,
        range="Applications!A1",
        valueInputOption="RAW",
        body={"values": [SHEET_HEADERS]},
    ).execute()

    # Format header row (bold + frozen)
    sheets.spreadsheets().batchUpdate(
        spreadsheetId=_sheet_id,
        body={
            "requests": [
                {
                    "repeatCell": {
                        "range": {
                            "sheetId": 0,
                            "startRowIndex": 0,
                            "endRowIndex": 1,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "textFormat": {"bold": True},
                                "backgroundColor": {"red": 0.2, "green": 0.4, "blue": 0.8},
                            }
                        },
                        "fields": "userEnteredFormat(textFormat,backgroundColor)",
                    }
                },
                {
                    "updateSheetProperties": {
                        "properties": {
                            "sheetId": 0,
                            "gridProperties": {"frozenRowCount": 1},
                        },
                        "fields": "gridProperties.frozenRowCount",
                    }
                },
            ]
        },
    ).execute()

    sheet_url = f"https://docs.google.com/spreadsheets/d/{_sheet_id}/edit"
    print(f"📊 Created Application Tracker: {sheet_url}")
    return _sheet_id


def upsert_sheet_record(
    record: ApplicationRecord,
    job: JobListing | None = None,
    doc_url: str = "",
) -> bool:
    """
    Add or update a row in the Application Tracker Google Sheet.
    Matches by Job ID in column A.
    """
    if not is_google_configured():
        return False

    try:
        sheets = _build_service("sheets", "v4")
        sheet_id = _get_or_create_tracker_sheet()

        score = job.score if job else 0.0
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        date_applied = record.date_applied.strftime("%Y-%m-%d") if record.date_applied else ""
        follow_up = record.follow_up_date.strftime("%Y-%m-%d") if record.follow_up_date else ""

        new_row = [
            record.job_id,
            record.job_title,
            record.company,
            record.apply_url,
            record.status.value,
            record.method.value,
            date_applied,
            follow_up,
            f"{score:.1f}/100",
            doc_url,
            str(record.email_sent),
            str(record.response_received),
            record.notes,
            now,
        ]

        # Read existing data to check if job_id exists
        result = sheets.spreadsheets().values().get(
            spreadsheetId=sheet_id,
            range="Applications!A:A",
        ).execute()
        existing = result.get("values", [])

        # Find row index (1-based, skipping header)
        row_index = None
        for i, row in enumerate(existing[1:], start=2):
            if row and row[0] == record.job_id:
                row_index = i
                break

        if row_index:
            # Update existing row
            sheets.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"Applications!A{row_index}",
                valueInputOption="RAW",
                body={"values": [new_row]},
            ).execute()
        else:
            # Append new row
            sheets.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range="Applications!A1",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": [new_row]},
            ).execute()

        return True

    except Exception as exc:
        print(f"⚠ Google Sheets update failed: {exc}")
        return False


def get_tracker_url() -> str | None:
    """Return the URL of the Application Tracker spreadsheet if it exists."""
    if not is_google_configured():
        return None
    try:
        sheet_id = _get_or_create_tracker_sheet()
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"
    except Exception:
        return None
