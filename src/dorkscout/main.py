"""Main entrypoint for Dork Scout.

Provides the FastAPI app factory, uvicorn runner, and Typer-based CLI
with subcommands: list, stats, wizard, bulk, and the new schedules group.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import questionary
import typer
import uvicorn
from pydantic import ValidationError

from . import __version__
from .api import router as api_router
from .config import get_settings
from .dorks import (
    get_category_choices,
    get_dork_summary,
    get_tech_choices_for_category,
)
from .models import AlertConfig, ScheduledJob
from .scheduler import (
    create_scheduled_job,
    delete_scheduled_job,
    list_scheduled_jobs,
)
from .search import bulk_process, interactive_discover, write_csv
from .store import DiscoveryStore
from .web import router as web_router

app = typer.Typer(
    name="dork-scout",
    help="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks",
    add_completion=False,
    no_args_is_help=True,
)


def create_app() -> "FastAPI":
    """FastAPI factory used by uvicorn and tests."""
    from fastapi import FastAPI

    settings = get_settings()
    fastapi_app = FastAPI(
        title="Dork Scout",
        version=__version__,
        description="Curated dork discovery engine with analytics and scheduled alerts",
    )

    fastapi_app.include_router(api_router, prefix="/api")
    fastapi_app.include_router(web_router)

    if settings.enable_api_auth:
        from .api import api_key_middleware

        fastapi_app.middleware("http")(api_key_middleware)

    @fastapi_app.on_event("startup")
    def on_startup():
        from .scheduler import get_scheduler

        scheduler = get_scheduler()
        scheduler.start()

    return fastapi_app


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", "-p", help="Port to listen on"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload"),
):
    """Start the web UI + API server (includes AlertScheduler)."""
    uvicorn.run(
        "dorkscout.main:create_app",
        host=host,
        port=port,
        reload=reload,
        factory=True,
        log_level="info",
    )


@app.command()
def list(
    json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON"),
):
    """List catalog of categories, technologies and dork counts."""
    summary = get_dork_summary()
    if json_output:
        print(json.dumps(summary, indent=2, default=str))
        return
    print("Dork Scout Catalog\n")
    for cat, info in summary.get("categories", {}).items():
        print(f"{info.get('icon', '•')} {info.get('name', cat)}")
        print(f"   {info.get('description', '')}")
        for tech in info.get("technologies", []):
            print(f"   • {tech}")
        print()


@app.command()
def stats(
    json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON"),
):
    """Print analytics summary from the SQLite store."""
    store = DiscoveryStore()
    total = store.get_total_unique_domains()
    distribution = store.get_tech_distribution(limit=10)
    data = {
        "total_unique_domains": total,
        "tech_distribution": distribution,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if json_output:
        print(json.dumps(data, indent=2, default=str))
        return
    print("🚀 Dork Scout Analytics Summary")
    print("=" * 40)
    print(f"Total unique domains : {total:,}\n")
    print("Top 10 Technologies:")
    print("-" * 30)
    for tech, count, pct in distribution:
        print(f"{tech:<20} {count:>6}   ({pct:.1f}%)")


@app.command()
def wizard():
    """Interactive guided discovery wizard."""
    category_choices = get_category_choices()
    category = questionary.select(
        "Select a category:", choices=category_choices
    ).ask()
    tech_choices = get_tech_choices_for_category(category)
    tech = questionary.select(
        "Select technology:", choices=tech_choices
    ).ask()
    term = questionary.text("Enter search term/niche:").ask().strip()
    if not term:
        typer.secho("Term is required.", fg=typer.colors.RED)
        raise typer.Exit(1)
    typer.secho(f"\nRunning discovery for {tech} + '{term}'...", fg=typer.colors.GREEN)
    results = interactive_discover(tech=tech, term=term, limit=15)
    if not results:
        typer.secho("No results found.", fg=typer.colors.YELLOW)
        return
    for r in results[:8]:
        score = getattr(r, "relevance_score", 50)
        techs = ", ".join(r.tech[:3])
        typer.echo(f"• {r.domain}  (score: {score})  [{techs}]")
    if questionary.confirm("Export results to CSV?").ask():
        path = "wizard_results.csv"
        write_csv(results, path)
        typer.secho(f"Results saved to {path}", fg=typer.colors.GREEN)


@app.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", "-t", help="Technology filter"),
    category: Optional[str] = typer.Option(
        None, "--category", "-c", help="Category filter"
    ),
    terms: Optional[List[str]] = typer.Option(
        None, "--term", "-T", help="Search term(s)"
    ),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", "-f", help="File with one term per line"
    ),
    output: str = typer.Option("results.csv", "--output", "-o"),
    limit: int = typer.Option(20, "--limit", "-l"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    dry_run: bool = typer.Option(False, "--dry-run"),
):
    """Bulk process multiple terms and export CSV (or dry-run)."""
    if not tech and not category:
        typer.secho("Either --tech or --category required.", fg=typer.colors.RED)
        raise typer.Exit(1)
    final_terms: List[str] = terms or []
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    final_terms.append(stripped)
    if not final_terms:
        typer.secho("No terms provided.", fg=typer.colors.RED)
        raise typer.Exit(1)
    typer.secho(f"Processing {len(final_terms)} term(s)...", fg=typer.colors.BLUE)
    results = bulk_process(
        tech=tech,
        category=category,
        terms=final_terms,
        limit_per_query=limit,
        verbose=verbose,
        dry_run=dry_run,
    )
    if dry_run:
        typer.secho("Dry-run completed. No output written.", fg=typer.colors.YELLOW)
        return
    write_csv(results, output)
    typer.secho(
        f"Exported {len(results)} deduplicated results to {output}",
        fg=typer.colors.GREEN,
    )


schedules_app = typer.Typer(help="Manage scheduled monitoring jobs")


@app.command()
def run():
    """CLI entrypoint (called by console_scripts)."""
    app()


schedules_app = typer.Typer(help="Manage scheduled monitoring jobs")
app.add_typer(schedules_app, name="schedules")


@schedules_app.command("list")
def schedules_list(
    json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON"),
):
    """List all scheduled jobs."""
    jobs = list_scheduled_jobs()
    if json_output:
        print(json.dumps(jobs, indent=2, default=str))
        return
    if not jobs:
        typer.echo("No scheduled jobs found.")
        return
    typer.echo(f"📋 {len(jobs)} scheduled job(s)\n")
    for job in jobs:
        typer.echo(f"ID      : {job.get('id')}")
        typer.echo(f"Name    : {job.get('name')}")
        typer.echo(f"Tech    : {job.get('tech')}   Term: {job.get('term')}")
        typer.echo(f"Interval: every {job.get('interval_hours')} hour(s)")
        last = job.get("last_run") or "Never"
        typer.echo(f"Last run: {last}")
        typer.echo("-" * 70)


@schedules_app.command("create")
def schedules_create(
    name: str = typer.Option(..., "--name", "-n", help="Job name"),
    tech: str = typer.Option(..., "--tech", "-t", help="Technology (e.g. Stripe)"),
    term: str = typer.Option(..., "--term", help="Search term or niche"),
    interval_hours: int = typer.Option(
        6, "--interval-hours", "-i", min=1, help="Run interval in hours"
    ),
    alert_type: str = typer.Option(
        "webhook", "--alert-type", help="email | webhook | telegram"
    ),
    target: str = typer.Option(..., "--target", help="Email, webhook URL or chat ID"),
    json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON"),
):
    """Create a new scheduled job."""
    try:
        job_id = create_scheduled_job(
            name=name,
            tech=tech,
            term=term,
            interval_hours=interval_hours,
            alert_type=alert_type,
            target=target,
        )
        if json_output:
            print(
                json.dumps(
                    {"id": job_id, "name": name, "status": "created"}, indent=2
                )
            )
            return
        typer.secho(f"✅ Created job {job_id}", fg=typer.colors.GREEN)
        typer.echo(f"   Monitors {tech} + '{term}' every {interval_hours}h")
        typer.echo(f"   Alerts via {alert_type} → {target}")
    except ValidationError as e:
        typer.secho(f"Validation error: {e}", fg=typer.colors.RED)
        raise typer.Exit(1) from e
    except Exception as e:
        typer.secho(f"Failed to create job: {e}", fg=typer.colors.RED)
        raise typer.Exit(1) from e


@schedules_app.command("delete")
def schedules_delete(
    job_id: str = typer.Argument(..., help="Job UUID"),
    json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON"),
    force: bool = typer.Option(False, "--force", "-f", help="Skip confirmation"),
):
    """Delete a scheduled job."""
    if not force and not json_output:
        if not typer.confirm(f"Delete job {job_id}?"):
            typer.echo("Cancelled.")
            raise typer.Exit(0)
    success = delete_scheduled_job(job_id)
    if success:
        if json_output:
            print(json.dumps({"id": job_id, "status": "deleted"}, indent=2))
            return
        typer.secho(f"✅ Deleted job {job_id}", fg=typer.colors.GREEN)
    else:
        typer.secho(f"Job {job_id} not found.", fg=typer.colors.RED)
        raise typer.Exit(1)
