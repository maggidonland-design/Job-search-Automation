#!/usr/bin/env python3
"""
Job Search & Application Automation
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

CLI entry point with the following commands:

  auth      — One-time Google OAuth2 authorization (Gmail + Docs + Sheets)
  search    — Run full job search, rank, and apply workflow (Steps 1–6)
  follow-up — Check for and send follow-up reminders (Step 7)
  tracker   — View the application tracker
  check     — Validate configuration and API connectivity

Usage:
  python main.py auth        # Run once to connect Google account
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
def auth():
    """
    One-time Google OAuth2 authorization.

    Opens a browser window to authorize access to Gmail, Google Docs,
    and Google Sheets. Run this once after downloading credentials.json.
    The token is saved locally and auto-refreshed on subsequent runs.
    """
    from src.email_manager import run_auth_flow
    run_auth_flow()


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
    from pathlib import Path
    from src.config_loader import get_env, load_search_config, load_user_profile
    from src.email_manager import is_email_configured
    from src.google_docs import is_google_configured

    console.print(Panel("[bold]Configuration Health Check[/bold]", border_style="cyan"))

    # User profile
    try:
        profile = load_user_profile()
        console.print("✅ user_profile.yaml loaded")
        console.print(f"   Name:   {profile.full_name or '[not set]'}")
        console.print(f"   Email:  {profile.email or '[not set]'}")
        console.print(f"   Titles: {', '.join(profile.target_titles) or '[none]'}")
        console.print(f"   Skills: {', '.join(profile.required_skills[:5]) or '[none]'}")
        if not profile.full_name:
            console.print("   [yellow]⚠ full_name not set[/yellow]")
        if not profile.email:
            console.print("   [yellow]⚠ email not set[/yellow]")
        if not profile.target_titles:
            console.print("   [yellow]⚠ target_titles is empty[/yellow]")
    except FileNotFoundError as e:
        console.print(f"[red]✗ {e}[/red]")

    # Search config
    try:
        config = load_search_config()
        console.print(f"\n✅ search_config.yaml loaded")
        console.print(f"   Results to show:    {config.results_to_show}")
        console.print(f"   Cover letter model: {config.cover_letter_model}")
    except FileNotFoundError as e:
        console.print(f"\n[red]✗ {e}[/red]")

    # API keys
    console.print("\n[bold]API Keys:[/bold]")
    anthropic_key = get_env("ANTHROPIC_API_KEY")
    apify_token = get_env("APIFY_API_TOKEN")
    _check_key("ANTHROPIC_API_KEY  (Claude — cover letters)", anthropic_key, required=True)
    _check_key("APIFY_API_TOKEN    (Indeed + LinkedIn scraping)", apify_token, required=True)

    if not apify_token:
        console.print("  [yellow]  → Demo mode will be used (no real job listings)[/yellow]")

    # Google APIs
    console.print("\n[bold]Google APIs (Gmail + Docs + Sheets):[/bold]")
    creds_path = Path(get_env("GOOGLE_CREDENTIALS_PATH") or "credentials.json")
    token_path = Path(get_env("GOOGLE_TOKEN_PATH") or "token.json")

    if token_path.exists():
        console.print("  ✅ Google authorized (token.json found)")
    elif creds_path.exists():
        console.print(
            f"  [yellow]⚠ credentials.json found but not yet authorized.[/yellow]\n"
            f"  Run: [bold]python main.py auth[/bold]"
        )
    else:
        console.print(
            "  [yellow]⚠ Google not configured.[/yellow]\n"
            "  1. Enable Gmail, Docs, Sheets, Drive APIs in Google Cloud Console\n"
            "  2. Download OAuth2 credentials.json\n"
            "  3. Run: [bold]python main.py auth[/bold]"
        )

    # Claude API connectivity test
    if anthropic_key:
        console.print("\n[bold]Claude API test:[/bold]")
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=anthropic_key)
            client.messages.create(
                model="claude-opus-4-6",
                max_tokens=16,
                messages=[{"role": "user", "content": "Say OK"}],
            )
            console.print("  ✅ Claude API connection successful")
        except Exception as exc:
            console.print(f"  [red]✗ Claude API error: {exc}[/red]")

    console.print(
        "\n[dim]Next steps:[/dim]\n"
        "  1. python main.py auth    ← connect Google account (once)\n"
        "  2. Edit config/user_profile.yaml\n"
        "  3. python main.py search  ← start job searching"
    )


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
