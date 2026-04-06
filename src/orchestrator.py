"""
Main orchestrator — drives the full job search → rank → review → apply workflow.

Steps:
  1. Discover jobs (JSearch / Adzuna / demo)
  2. Rank and filter listings
  3. Present ranked list to user for selection (PAUSE)
  4. Generate cover letters for selected jobs
  5. Email cover letters for approval (PAUSE)
  6. Submit approved applications
  7. Log everything to the tracker
"""
from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box

from src.config_loader import load_search_config, load_user_profile
from src.cover_letter import generate_cover_letter
from src.email_manager import (
    is_email_configured,
    send_approval_request,
    send_application_confirmation,
)
from src.follow_up import check_and_send_follow_ups, print_follow_up_report
from src.google_docs import (
    get_tracker_url,
    is_google_configured,
    save_cover_letter_as_doc,
    upsert_sheet_record,
)
from src.job_ranker import rank_jobs
from src.job_search import collect_jobs
from src.models import ApplicationMethod, JobListing, UserProfile, SearchConfig
from src.tracker import (
    add_application,
    get_record,
    load_all_records,
    mark_approved,
    mark_skipped,
    mark_submitted,
    print_tracker_summary,
    upsert_record,
)

console = Console()


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def _display_ranked_jobs(jobs: list[JobListing]) -> None:
    """Render the top-ranked job listings as a Rich table."""
    table = Table(
        title="🏆 Top Ranked Job Opportunities",
        box=box.ROUNDED,
        show_lines=True,
        header_style="bold cyan",
    )

    table.add_column("#", style="bold", width=3, justify="right")
    table.add_column("Job Title", style="bold white", min_width=20)
    table.add_column("Company", style="green", min_width=15)
    table.add_column("Location", style="blue", min_width=15)
    table.add_column("Salary", style="yellow", min_width=12)
    table.add_column("Score", style="magenta", justify="center", width=7)
    table.add_column("Deadline", width=10)

    for i, job in enumerate(jobs, 1):
        # Salary
        if job.salary_min and job.salary_max:
            salary = f"${job.salary_min/1000:.0f}k–${job.salary_max/1000:.0f}k"
        elif job.salary_max:
            salary = f"Up to ${job.salary_max/1000:.0f}k"
        elif job.salary_min:
            salary = f"${job.salary_min/1000:.0f}k+"
        else:
            salary = "N/A"

        # Score color
        score = job.score
        score_str = f"{score:.0f}/100"

        # Deadline
        deadline = job.application_deadline.strftime("%b %d") if job.application_deadline else "Open"

        # Location type badge
        loc_badge = {"remote": "🌐 ", "hybrid": "🏢 ", "on_site": "📍 "}.get(
            job.location_type.value, ""
        )

        table.add_row(
            str(i),
            job.title[:30],
            job.company[:20],
            f"{loc_badge}{job.location[:18]}",
            salary,
            score_str,
            deadline,
        )

    console.print(table)


def _display_score_breakdown(job: JobListing) -> None:
    """Show the score breakdown for a single job."""
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    table.add_column("Category", style="dim")
    table.add_column("Score", style="cyan")
    for k, v in job.score_breakdown.items():
        table.add_row(k.replace("_", " ").title(), f"{v:.1f}pts")
    table.add_row("TOTAL", f"[bold]{job.score:.1f}/100[/bold]")
    console.print(table)


def _prompt_job_selection(jobs: list[JobListing]) -> list[JobListing]:
    """
    Interactive prompt: ask user which jobs to apply for.
    Returns the selected JobListings.
    """
    console.print(Panel(
        "[bold]Here are your top ranked job opportunities.[/bold]\n\n"
        "Please review them and enter your selections:\n"
        "  • Enter job numbers (e.g. [cyan]1,3,5[/cyan]) to apply for specific ones\n"
        "  • Enter [cyan]all[/cyan] to apply for all listed jobs\n"
        "  • Enter [cyan]none[/cyan] to skip this session\n"
        "  • Enter [cyan]q[/cyan] followed by a number to inspect a job's details (e.g. q2)",
        title="[bold yellow]Step 3: Select Jobs to Apply For[/bold yellow]",
        border_style="yellow",
    ))

    selected: list[JobListing] = []

    while True:
        raw = console.input("\n[bold]Your choice:[/bold] ").strip().lower()

        if raw == "none":
            console.print("[dim]Skipping all jobs this session.[/dim]")
            return []

        if raw == "all":
            return jobs

        if raw.startswith("q"):
            try:
                idx = int(raw[1:]) - 1
                if 0 <= idx < len(jobs):
                    job = jobs[idx]
                    console.print(f"\n[bold]{job.title}[/bold] @ {job.company}")
                    console.print(f"URL: {job.apply_url}")
                    console.print(f"\n[dim]{job.description[:500]}...[/dim]\n")
                    _display_score_breakdown(job)
                else:
                    console.print("[red]Invalid job number.[/red]")
            except ValueError:
                console.print("[red]Use format: q<number>, e.g. q2[/red]")
            continue

        try:
            indices = [int(x.strip()) - 1 for x in raw.split(",") if x.strip()]
            invalid = [i for i in indices if not (0 <= i < len(jobs))]
            if invalid:
                console.print(f"[red]Invalid numbers: {[i+1 for i in invalid]}[/red]")
                continue
            selected = [jobs[i] for i in indices]
            break
        except ValueError:
            console.print("[red]Enter numbers separated by commas, 'all', or 'none'.[/red]")

    return selected


def _prompt_preference_refinement() -> dict:
    """Ask user if they want to refine search preferences."""
    console.print("\n[dim]Would you like to refine any search preferences before proceeding?[/dim]")
    raw = console.input("[dim]Press Enter to continue, or type 'edit' to open config: [/dim]").strip()
    if raw.lower() == "edit":
        import subprocess, os
        config_path = str((Path(__file__).parent.parent / "config" / "user_profile.yaml").resolve())
        editor = os.environ.get("EDITOR", "nano")
        subprocess.run([editor, config_path])
    return {}


# ---------------------------------------------------------------------------
# Main workflow
# ---------------------------------------------------------------------------

def run_search_and_apply_workflow() -> None:
    """Execute the full job search and application workflow."""
    from pathlib import Path

    console.print(Panel(
        "[bold cyan]Job Search & Application Automation[/bold cyan]\n"
        "[dim]Powered by Claude AI[/dim]",
        border_style="cyan",
    ))

    # Load configuration
    try:
        profile = load_user_profile()
        config = load_search_config()
    except FileNotFoundError as e:
        console.print(f"[red]✗ Config error: {e}[/red]")
        return

    if not profile.full_name or not profile.email:
        console.print(
            "[red]✗ User profile is incomplete.[/red]\n"
            "Please fill in [bold]config/user_profile.yaml[/bold] before running."
        )
        return

    console.print(f"\n👤 Profile loaded: [bold]{profile.full_name}[/bold] | {profile.email}")
    console.print(f"🎯 Targeting: {', '.join(profile.target_titles[:3])}")
    console.print(f"💰 Salary range: ${profile.minimum_salary_usd:,.0f} – ${profile.preferred_salary_usd:,.0f}")

    # ── STEP 1: Discover jobs ────────────────────────────────────────────────
    console.print("\n[bold]Step 1:[/bold] Searching job platforms...")
    with console.status("Collecting listings from Indeed, LinkedIn, and more..."):
        jobs = collect_jobs(profile, config)

    console.print(f"✅ Collected [bold]{len(jobs)}[/bold] unique listings")

    if not jobs:
        console.print("[yellow]No listings found. Try broadening your search terms in user_profile.yaml[/yellow]")
        return

    # ── STEP 2: Rank and filter ──────────────────────────────────────────────
    console.print("\n[bold]Step 2:[/bold] Ranking and filtering jobs...")
    with console.status("Scoring listings..."):
        ranked = rank_jobs(jobs, profile, config)

    console.print(f"✅ Ranked [bold]{len(ranked)}[/bold] jobs (after filtering)\n")

    # ── STEP 3: User preference check (PAUSE) ───────────────────────────────
    _display_ranked_jobs(ranked)
    selected_jobs = _prompt_job_selection(ranked)

    if not selected_jobs:
        return

    console.print(f"\n✅ Selected [bold]{len(selected_jobs)}[/bold] job(s) to apply for")

    # ── STEP 4–5: Cover letter generation + approval ─────────────────────────
    email_ready = is_email_configured()
    google_ready = is_google_configured()

    if not email_ready:
        console.print(
            "\n[yellow]⚠ Gmail not configured — cover letters will be printed to the terminal.[/yellow]\n"
            "Run [bold]python main.py auth[/bold] to connect Gmail."
        )
    if google_ready:
        tracker_url = get_tracker_url()
        if tracker_url:
            console.print(f"📊 Tracker: [link={tracker_url}]{tracker_url}[/link]")

    for i, job in enumerate(selected_jobs, 1):
        console.print(f"\n[bold]Step 4:[/bold] Generating cover letter {i}/{len(selected_jobs)}: "
                      f"[cyan]{job.title}[/cyan] @ {job.company}...")

        # Add to CSV tracker
        record = get_record(job.job_id)
        if not record:
            record = add_application(job)

        try:
            with console.status("Claude is crafting your personalized cover letter..."):
                cover_letter = generate_cover_letter(job, profile, config)
        except Exception as exc:
            console.print(f"[red]✗ Cover letter generation failed: {exc}[/red]")
            continue

        console.print(f"✅ Cover letter written ({cover_letter.word_count} words)")

        # Save to Google Docs
        doc_url = ""
        if google_ready:
            with console.status("Saving cover letter to Google Docs..."):
                doc_url = save_cover_letter_as_doc(cover_letter, job) or ""
            if doc_url:
                console.print(f"📄 Saved to Docs: [link={doc_url}]{doc_url}[/link]")

        # Sync to Google Sheets tracker
        if google_ready:
            upsert_sheet_record(record, job, doc_url)

        # STEP 5: Approval gate — Gmail
        if email_ready:
            console.print(f"[bold]Step 5:[/bold] Sending approval request to {profile.email}...")
            sent = send_approval_request(job, cover_letter, profile, i)
            if sent:
                console.print(
                    f"✉️  Approval email sent. Reply [green]'Approve {job.title}'[/green] to submit."
                )
            else:
                console.print("[yellow]Email not sent — printing cover letter below:[/yellow]")
                _print_cover_letter_inline(job, cover_letter, i)
                _interactive_approval(job, cover_letter, profile, record, job, doc_url)
        else:
            _print_cover_letter_inline(job, cover_letter, i)
            _interactive_approval(job, cover_letter, profile, record, job, doc_url)


def _print_cover_letter_inline(job: JobListing, cover_letter, rank: int) -> None:
    """Print the cover letter to the terminal for in-session review."""
    from src.cover_letter import format_cover_letter_for_review
    console.print(format_cover_letter_for_review(cover_letter, job, rank))


def _interactive_approval(
    job: JobListing,
    cover_letter,
    profile: UserProfile,
    record,
    job_listing: JobListing | None = None,
    doc_url: str = "",
) -> None:
    """Handle interactive approval when email isn't configured."""
    console.print(
        "\n[bold yellow]ACTION REQUIRED[/bold yellow]\n"
        f"  [green]a[/green] = Approve and submit this application\n"
        f"  [red]s[/red] = Skip this job\n"
        f"  [blue]Enter[/blue] = Mark for later review"
    )

    choice = console.input("[bold]Your choice (a/s/Enter): [/bold]").strip().lower()

    if choice == "a":
        mark_approved(job.job_id)
        console.print(
            f"\n✅ Approved! Open this URL to complete the application:\n"
            f"   [link={job.apply_url}]{job.apply_url}[/link]\n"
        )
        updated = mark_submitted(job.job_id, ApplicationMethod.COMPANY_PORTAL)
        send_application_confirmation(job, profile, "Company Portal")
        # Sync updated status to Google Sheets
        if updated and is_google_configured():
            upsert_sheet_record(updated, job_listing or job, doc_url)
        console.print("📊 Application logged to tracker.")
    elif choice == "s":
        updated = mark_skipped(job.job_id)
        if updated and is_google_configured():
            upsert_sheet_record(updated, job_listing or job, doc_url)
        console.print("[dim]Skipped.[/dim]")
    else:
        console.print("[dim]Marked for later review.[/dim]")


def run_follow_up_check(dry_run: bool = False) -> None:
    """Check for applications due follow-up and send reminders."""
    try:
        profile = load_user_profile()
        config = load_search_config()
    except FileNotFoundError as e:
        console.print(f"[red]Config error: {e}[/red]")
        return

    console.print("\n🔔 Checking for follow-up reminders...\n")
    print_follow_up_report(config.archive_after_days)

    triggered = check_and_send_follow_ups(profile, dry_run=dry_run)

    if triggered:
        console.print(f"\n✉️  Sent {len(triggered)} follow-up reminder(s)")
    else:
        console.print("\n[dim]No follow-up actions taken.[/dim]")


def run_tracker_view() -> None:
    """Display the current application tracker summary."""
    print_tracker_summary()

    records = load_all_records()
    if not records:
        console.print("[dim]No applications tracked yet.[/dim]")
        return

    table = Table(
        title="📋 All Applications",
        box=box.SIMPLE,
        header_style="bold cyan",
    )
    table.add_column("Job Title", min_width=20)
    table.add_column("Company", min_width=15)
    table.add_column("Date Applied", width=12)
    table.add_column("Method", width=15)
    table.add_column("Status", width=18)
    table.add_column("Follow-Up", width=12)

    for r in sorted(records, key=lambda x: x.updated_at, reverse=True):
        date_str = r.date_applied.strftime("%Y-%m-%d") if r.date_applied else "—"
        fu_str = r.follow_up_date.strftime("%Y-%m-%d") if r.follow_up_date else "—"

        status_color = {
            "submitted": "green",
            "approved": "cyan",
            "pending_review": "yellow",
            "skipped": "dim",
            "follow_up_sent": "blue",
            "archived": "dim",
        }.get(r.status.value, "white")

        table.add_row(
            r.job_title[:28],
            r.company[:18],
            date_str,
            r.method.value.replace("_", " "),
            f"[{status_color}]{r.status.value.replace('_', ' ').title()}[/{status_color}]",
            fu_str,
        )

    console.print(table)
