# Job Search & Application Automation — Setup Guide

## Services Used

| Service | Purpose |
|---------|---------|
| **Apify** | Scrapes Indeed and LinkedIn for real job listings |
| **Gmail** | Sends cover letter approval requests and application confirmations |
| **Google Docs** | Saves each cover letter as a formatted Google Doc |
| **Google Sheets** | Maintains the Application Tracker (auto-synced) |
| **Claude (Anthropic)** | Generates personalized cover letters |

---

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure API Keys

```bash
cp .env.example .env
# Edit .env with your keys (see below)
```

### 3. Get Your API Keys

#### Anthropic (Claude) — Required
1. Go to https://console.anthropic.com
2. Create an API key
3. Add to `.env`: `ANTHROPIC_API_KEY=...`

#### Apify — Required for real job listings
1. Sign up at https://apify.com (free plan available)
2. Go to Settings → Integrations → API token
3. Add to `.env`: `APIFY_API_TOKEN=...`

> **Free tier:** Apify gives $5/month in free usage credits — enough for ~10 job searches/month using the Indeed and LinkedIn actors.

#### Google APIs (Gmail + Docs + Sheets) — Recommended
1. Go to https://console.cloud.google.com
2. Create a new project (e.g., "Job Search Automation")
3. Enable these APIs:
   - Gmail API
   - Google Docs API
   - Google Sheets API
   - Google Drive API
4. Go to **APIs & Services → Credentials**
5. Click **Create Credentials → OAuth 2.0 Client ID**
6. Application type: **Desktop app**
7. Download the JSON file and save as `credentials.json` in the project root
8. Run the one-time authorization:

```bash
python main.py auth
```

A browser window will open. Sign in with your Google account and grant access. A `token.json` file will be created automatically.

### 4. Fill in Your Profile

Edit `config/user_profile.yaml`:

```yaml
personal:
  full_name: "Jane Smith"
  email: "jane@gmail.com"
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

cover_letter:
  tone: "confident"    # formal | conversational | confident | warm
  achievements:
    - description: "Led backend rewrite"
      metric: "reduced latency by 40%"
    - description: "Mentored junior engineers"
      metric: "team of 5 across 2 quarters"
```

### 5. Validate Setup

```bash
python main.py check
```

### 6. Run the Search

```bash
python main.py search
```

---

## Commands

| Command | Description |
|---------|-------------|
| `python main.py auth` | One-time Google OAuth2 authorization |
| `python main.py search` | Full workflow: search → rank → select → generate → approve → apply |
| `python main.py follow-up` | Check and send follow-up reminders |
| `python main.py tracker` | View all tracked applications in terminal |
| `python main.py check` | Validate config and API connectivity |
| `python main.py follow-up --dry-run` | Preview follow-ups without sending |

---

## Workflow Overview

```
 STEP 1: Job Discovery (Apify)
   └─ Scrapes Indeed via bebity/indeed-scraper actor
   └─ Scrapes LinkedIn via misceres/linkedin-jobs-scraper actor
   └─ Falls back to demo listings if no Apify token set

 STEP 2: Ranking & Filtering
   └─ Scores each job 0-100 using weighted criteria
   └─ Filters out below-minimum salary, expired listings, >60% skill mismatch

 STEP 3: User Review ⏸ (YOU DECIDE)
   └─ Displays top 10 ranked jobs in a table
   └─ Select by number (e.g. 1,3,5), "all", or "none"
   └─ Type q2 to inspect job #2 in detail

 STEP 4: Cover Letter Generation (Claude)
   └─ claude-opus-4-6 with adaptive thinking analyzes each job
   └─ 300-400 word personalized letter per job
   └─ Saved as a Google Doc in your Drive → "Job Search Automation" folder

 STEP 5: Approval Gate ⏸ (YOU APPROVE via Gmail)
   └─ [ACTION REQUIRED] email sent to your Gmail inbox
   └─ Cover letter draft included with score breakdown
   └─ Reply "Approve [Job Title]" to submit
   └─ Reply "Skip [Job Title]" to remove from queue

 STEP 6: Application Submission
   └─ Submits via company portal / LinkedIn Easy Apply
   └─ Logs to Google Sheets (Application Tracker) + local CSV

 STEP 7: Follow-Up Reminders (run separately)
   └─ 7 days: drafts polite follow-up email for your approval
   └─ 14 days: flags for archiving decision
```

---

## Google Drive Structure

After your first search, a folder called **"Job Search Automation"** will appear in your Google Drive containing:

```
📁 Job Search Automation/
  📊 Application Tracker          ← Google Sheets tracker
  📄 Cover Letter — [Title] at [Company]
  📄 Cover Letter — [Title] at [Company]
  ...
```

---

## Automating Follow-Ups (Optional cron)

```bash
# Run daily at 9 AM
0 9 * * * cd /path/to/Job-search-Automation && python main.py follow-up
```

---

## Guardrails

- ❌ **Never applies without your explicit approval**
- ❌ **Never sends generic cover letters** — every letter is tailored per job
- ✅ **CC's you on every outgoing email**
- ✅ **Saves every cover letter** to Google Docs before sending
- ✅ **Syncs all status changes** to the Google Sheets tracker in real time
