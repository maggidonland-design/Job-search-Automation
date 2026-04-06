#!/usr/bin/env python3
"""
Job Search & Application Automation
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

CLI entry point with the following commands:

  search    — Run full job search, rank, and apply workflow (Steps 1–6)
  follow-up — Check for and send follow-up reminders (Step 7)
  tracker   — View the application tracker
  check     — Validate configuration and API connectivity

Usage:
  python main.py search
  python main.py follow-up
  python main.py tracker
  python main.py check
"""
import sys

import click
from rich.console import Console
from rich.panel import Panel

console = Console()


@click.group()
def cli():
    """Job Search & Application Automation — powered by Claude AI."""
    pass


@cli.command()
def search():
    """
    Run the full job search and application workflow.

    Searches Indeed/LinkedIn, ranks results, generates cover letters,
    and sends approval requests. Pauses for user input at key decision points.
    """
    from src.orchestrator import run_search_and_apply_workflow
    run_search_and_apply_workflow()


@cli.command("follow-up")
@click.option("--dry-run", is_flag=True, help="Preview follow-ups without sending emails.")
def follow_up(dry_run: bool):
    """
    Check for applications due follow-up and send reminder emails.

    Run this daily (e.g., via cron) to stay on top of your applications.
    Follow-up emails are drafted and sent to your inbox for approval.
    """
    from src.orchestrator import run_follow_up_check
    run_follow_up_check(dry_run=dry_run)


@cli.command()
def tracker():
    """View the application tracker with all submitted applications."""
    from src.orchestrator import run_tracker_view
    run_tracker_view()


@cli.command()
def check():
    """Validate configuration files and check API connectivity."""
    from src.config_loader import get_env, load_search_config, load_user_profile
    from src.email_manager import is_email_configured

    console.print(Panel(
        "[bold]Configuration Health Check[/bold]",
        border_style="cyan"
    ))

    # User profile
    try:
        profile = load_user_profile()
        name = profile.full_name or "[not set]"
        email = profile.email or "[not set]"
        console.print(f"✅ user_profile.yaml loaded")
        console.print(f"   Name:   {name}")
        console.print(f"   Email:  {email}")
        console.print(f"   Titles: {', '.join(profile.target_titles) or '[none]'}")
        console.print(f"   Skills: {', '.join(profile.required_skills[:5]) or '[none]'}")

        if not profile.full_name:
            console.print("   [yellow]⚠ full_name is not set in user_profile.yaml[/yellow]")
        if not profile.email:
            console.print("   [yellow]⚠ email is not set in user_profile.yaml[/yellow]")
        if not profile.target_titles:
            console.print("   [yellow]⚠ target_titles is empty in user_profile.yaml[/yellow]")

    except FileNotFoundError as e:
        console.print(f"[red]✗ {e}[/red]")

    # Search config
    try:
        config = load_search_config()
        console.print(f"\n✅ search_config.yaml loaded")
        console.print(f"   Results to show: {config.results_to_show}")
        console.print(f"   Cover letter model: {config.cover_letter_model}")
    except FileNotFoundError as e:
        console.print(f"\n[red]✗ {e}[/red]")

    # API keys
    console.print("\n[bold]API Keys:[/bold]")
    anthropic_key = get_env("ANTHROPIC_API_KEY")
    rapidapi_key = get_env("RAPIDAPI_KEY")
    adzuna_id = get_env("ADZUNA_APP_ID")
    adzuna_key = get_env("ADZUNA_API_KEY")

    _check_key("ANTHROPIC_API_KEY (Claude — cover letters)", anthropic_key, required=True)
    _check_key("RAPIDAPI_KEY (JSearch — Indeed/LinkedIn)", rapidapi_key)
    _check_key("ADZUNA_APP_ID (Adzuna — free job board)", adzuna_id)
    _check_key("ADZUNA_API_KEY", adzuna_key)

    if not rapidapi_key and not adzuna_key:
        console.print(
            "\n  [yellow]⚠ No job search API keys set — demo mode will be used.[/yellow]\n"
            "  Set RAPIDAPI_KEY (RapidAPI JSearch) for real job listings from Indeed/LinkedIn."
        )

    # Email
    console.print("\n[bold]Email:[/bold]")
    if is_email_configured():
        smtp_user = get_env("SMTP_USER")
        console.print(f"  ✅ SMTP configured ({smtp_user})")
    else:
        console.print(
            "  [yellow]⚠ SMTP not configured — emails will be printed to terminal.[/yellow]\n"
            "  Set SMTP_USER, SMTP_PASSWORD (and optionally SMTP_HOST, SMTP_PORT) in .env"
        )

    # Claude API test
    if anthropic_key:
        console.print("\n[bold]Claude API test:[/bold]")
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=anthropic_key)
            r = client.messages.create(
                model="claude-opus-4-6",
                max_tokens=16,
                messages=[{"role": "user", "content": "Say 'OK' and nothing else."}],
            )
            console.print(f"  ✅ Claude API connection successful")
        except Exception as exc:
            console.print(f"  [red]✗ Claude API error: {exc}[/red]")

    console.print("\n[dim]Run 'python main.py search' to start job searching.[/dim]")


def _check_key(name: str, value: str, required: bool = False) -> None:
    if value:
        masked = value[:6] + "..." + value[-4:] if len(value) > 12 else "***"
        console.print(f"  ✅ {name}: {masked}")
    elif required:
        console.print(f"  [red]✗ {name}: NOT SET (required)[/red]")
    else:
        console.print(f"  [yellow]—  {name}: not set (optional)[/yellow]")


if __name__ == "__main__":
    cli()
