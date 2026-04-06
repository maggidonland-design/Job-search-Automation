"""
Cover letter generator powered by Claude (claude-opus-4-6).

Uses adaptive thinking to deeply analyze each job description and craft
a personalized, tailored cover letter that mirrors the job's language,
highlights quantifiable achievements, and reads in the user's voice.
"""
from __future__ import annotations

import anthropic

from src.config_loader import get_env
from src.models import CoverLetter, JobListing, SearchConfig, UserProfile


def _build_system_prompt(profile: UserProfile, config: SearchConfig) -> str:
    """Build the system prompt that defines the cover letter writing persona."""
    tone_desc = {
        "formal": "professional and formal — polished language, no contractions, structured paragraphs",
        "conversational": "conversational yet professional — warm, natural, and easy to read",
        "confident": "confident and assertive — showcasing expertise without arrogance",
        "warm": "warm and personable — genuine enthusiasm and human connection",
    }.get(profile.cover_letter_tone.lower(), "confident and professional")

    achievements_text = ""
    if profile.achievements:
        items = [
            f"- {a.get('description', '')} ({a.get('metric', '')})"
            for a in profile.achievements
            if a.get("description")
        ]
        if items:
            achievements_text = "\n".join(items)
    else:
        achievements_text = "- [No specific achievements configured — generate plausible ones from context]"

    return f"""You are an expert cover letter writer with 15+ years of experience helping professionals land jobs at top companies.

CANDIDATE PROFILE:
- Name: {profile.full_name or "[Candidate Name]"}
- Field: {profile.field}
- Years of experience: {profile.years_of_experience}
- Level: {profile.experience_level}
- Highest qualification: {profile.highest_qualification}
- Key skills: {", ".join((profile.required_skills + profile.preferred_skills)[:10]) or "see job requirements"}
- Notable achievements:
{achievements_text}

WRITING STYLE REQUIREMENTS:
- Tone: {tone_desc}
- Write in first person throughout
- Length: {config.cover_letter_min_words}–{config.cover_letter_max_words} words (approximately one page)
- NEVER open with "I am writing to express my interest..."
- Mirror keywords from the job description naturally (no keyword stuffing)
- Include at least 2 specific, quantifiable achievements
- Avoid clichés like "team player", "hard worker", "passionate about"
- End with a clear, confident call to action

OUTPUT FORMAT:
Return ONLY the cover letter body text (no "Dear [Name]" salutation needed — the user will add that).
No subject line. No sign-off. Pure letter body only.
"""


def _build_user_prompt(job: JobListing, profile: UserProfile) -> str:
    """Build the per-job prompt for cover letter generation."""
    salary_note = ""
    if job.salary_min and job.salary_max:
        salary_note = f"Salary range: ${job.salary_min:,.0f}–${job.salary_max:,.0f}"
    elif job.salary_max:
        salary_note = f"Salary up to ${job.salary_max:,.0f}"

    skills_found = ", ".join(job.required_skills) if job.required_skills else "see description"

    return f"""Write a highly personalized cover letter for this specific job:

JOB DETAILS:
- Title: {job.title}
- Company: {job.company}
- Location: {job.location}
- Platform: {job.source_platform.upper()}
{salary_note}

JOB DESCRIPTION:
{job.description[:3000]}

SKILLS DETECTED IN THIS JOB: {skills_found}

INSTRUCTIONS:
1. Open with a compelling hook that references {job.company} specifically and why this role is exciting
2. Highlight the candidate's most relevant experience and skills matched directly to this job description
3. Include at least 2 specific achievements with quantifiable results from the candidate profile
4. Address what {job.company} likely cares about based on their description
5. Confirm the candidate meets or exceeds at least 65% of the stated qualifications
6. Close with a confident, specific call to action (not generic "I look forward to hearing from you")
7. Stay within {profile.cover_letter_tone} tone throughout

The letter should feel like it was written specifically for {job.company}'s {job.title} role, not a generic template.
"""


def generate_cover_letter(
    job: JobListing,
    profile: UserProfile,
    config: SearchConfig,
) -> CoverLetter:
    """
    Generate a personalized cover letter for a job using Claude with adaptive thinking.

    Uses claude-opus-4-6 with adaptive thinking for deep analysis of the job
    description to create a genuinely tailored letter.
    """
    api_key = get_env("ANTHROPIC_API_KEY", required=True)
    client = anthropic.Anthropic(api_key=api_key)

    system_prompt = _build_system_prompt(profile, config)
    user_prompt = _build_user_prompt(job, profile)

    # Stream the response with adaptive thinking
    full_text = ""
    with client.messages.stream(
        model=config.cover_letter_model,
        max_tokens=2048,
        thinking={"type": "adaptive"},
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    ) as stream:
        for event in stream:
            if event.type == "content_block_delta":
                if event.delta.type == "text_delta":
                    full_text += event.delta.text

        final_message = stream.get_final_message()

    # Extract only text blocks (skip thinking blocks)
    letter_text = ""
    for block in final_message.content:
        if block.type == "text":
            letter_text += block.text

    letter_text = letter_text.strip()
    word_count = len(letter_text.split())

    return CoverLetter(
        job_id=job.job_id,
        job_title=job.title,
        company=job.company,
        content=letter_text,
        word_count=word_count,
    )


def format_cover_letter_for_review(
    cover_letter: CoverLetter,
    job: JobListing,
    rank: int,
) -> str:
    """Format a cover letter + job summary for email review."""
    salary_str = "Not specified"
    if job.salary_min and job.salary_max:
        salary_str = f"${job.salary_min:,.0f} – ${job.salary_max:,.0f}"
    elif job.salary_max:
        salary_str = f"Up to ${job.salary_max:,.0f}"
    elif job.salary_min:
        salary_str = f"From ${job.salary_min:,.0f}"

    score_breakdown = "\n".join(
        f"  • {k.replace('_', ' ').title()}: {v}/100"
        for k, v in job.score_breakdown.items()
    )

    return f"""
═══════════════════════════════════════════════════════════════
JOB #{rank}: {job.title} at {job.company}
═══════════════════════════════════════════════════════════════

📋 JOB DETAILS
  Role:      {job.title}
  Company:   {job.company}
  Location:  {job.location} ({job.location_type.value})
  Salary:    {salary_str}
  Apply at:  {job.apply_url}
  Score:     {job.score}/100

📊 WHY THIS ROLE SCORED HIGHLY
{score_breakdown}

📝 COVER LETTER DRAFT ({cover_letter.word_count} words)
───────────────────────────────────────────────────────────────

{cover_letter.content}

───────────────────────────────────────────────────────────────

✅ Reply "Approve {job.title}" to send this application
✏️  Reply with specific edits needed
❌ Reply "Skip {job.title}" to remove from queue

═══════════════════════════════════════════════════════════════
"""
