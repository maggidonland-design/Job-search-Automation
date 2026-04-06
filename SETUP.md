# Job Search & Application Automation — Setup Guide

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure API Keys

```bash
cp .env.example .env
# Edit .env with your API keys
```

**Required:**
- `ANTHROPIC_API_KEY` — Get yours at https://console.anthropic.com (required for cover letter generation)

**For real job listings (choose at least one):**
- `RAPIDAPI_KEY` — Sign up at https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch (free tier: 200 req/month) — searches Indeed, LinkedIn, Glassdoor
- `ADZUNA_APP_ID` + `ADZUNA_API_KEY` — Register at https://developer.adzuna.com (free, generous limits)

**For email approval flow (recommended):**
- `SMTP_USER` + `SMTP_PASSWORD` — Gmail with App Password recommended
  - Enable 2FA on Gmail → Google Account → Security → App Passwords → Create "Mail" password

### 3. Fill in Your Profile

Edit `config/user_profile.yaml` with your details:

```yaml
personal:
  full_name: "Jane Smith"
  email: "jane@example.com"
  phone: "+1-555-0100"
  linkedin_url: "https://linkedin.com/in/janesmith"
  current_location: "Austin, TX"

career:
  field: "Software Engineering"
  target_titles:
    - "Senior Software Engineer"
    - "Staff Engineer"
  years_of_experience: 6
  experience_level: "senior"

skills:
  required:
    - "Python"
    - "AWS"
    - "PostgreSQL"
  preferred:
    - "Kubernetes"
    - "React"

salary:
  preferred_usd: 160000
  minimum_usd: 130000
```

### 4. Validate Setup

```bash
python main.py check
```

### 5. Run the Search

```bash
python main.py search
```

---

## Commands

| Command | Description |
|---------|-------------|
| `python main.py search` | Full workflow: search → rank → select → generate → approve → apply |
| `python main.py follow-up` | Check & send follow-up reminders for pending applications |
| `python main.py tracker` | View all tracked applications |
| `python main.py check` | Validate config and API connectivity |
| `python main.py follow-up --dry-run` | Preview follow-ups without sending emails |

---

## Workflow Overview

```
 STEP 1: Job Discovery
   └─ Searches JSearch (Indeed + LinkedIn) and Adzuna simultaneously
   └─ Falls back to demo listings if no API keys are set

 STEP 2: Ranking & Filtering
   └─ Scores each job 0-100 using weighted criteria
   └─ Filters out below-minimum salary, closed applications, >60% skill mismatch

 STEP 3: User Review ⏸ (YOU DECIDE)
   └─ Displays top 10 ranked jobs in a table
   └─ Ask which ones to apply for (by number, "all", or "none")

 STEP 4: Cover Letter Generation
   └─ Claude generates a personalized, tailored cover letter per job
   └─ Uses adaptive thinking to deeply analyze the job description

 STEP 5: Approval Gate ⏸ (YOU APPROVE)
   └─ Emails each cover letter to you with a [ACTION REQUIRED] subject
   └─ Or prints to terminal if email not configured
   └─ Nothing is sent until you explicitly approve

 STEP 6: Application Submission
   └─ Submits approved applications via the appropriate method
   └─ Logs every application to data/applications.csv

 STEP 7: Follow-Up Reminders (run separately)
   └─ 7 days after applying: sends you a draft follow-up for approval
   └─ 14 days after applying: flags application for archiving decision
```

---

## Automating Follow-Ups (Optional)

Add a daily cron job to check for follow-ups:

```bash
# Run daily at 9 AM
0 9 * * * cd /path/to/Job-search-Automation && python main.py follow-up
```

---

## Guardrails

- ❌ **Never applies without your explicit approval** — every application requires "Approve [Job Title]"
- ❌ **Never uses a generic cover letter** — every letter is tailored to the specific job + company
- ❌ **Never shares your data** outside of configured email/application channels
- ✅ **Always CC's you** on every email sent on your behalf
- ✅ **Always verifies** the job is still active before processing

---

## Application Tracker

All applications are logged to `data/applications.csv` with:

| Column | Description |
|--------|-------------|
| job_id | Unique identifier |
| job_title | Role title |
| company | Company name |
| apply_url | Application URL |
| status | Current status |
| method | How it was applied (email/portal/LinkedIn) |
| date_applied | Date submitted |
| follow_up_date | Next follow-up date |
| notes | Any notes |

Status values: `pending_review`, `approved`, `skipped`, `submitted`, `follow_up_sent`, `response_received`, `archived`
