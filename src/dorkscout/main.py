"""Main entrypoint for Dork Scout.

- Typer CLI with `list`, `wizard`, `bulk`, `serve`
- FastAPI app factory that wires routers, store and scheduler
- Default run starts the web server.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, List, Optional

import typer
import uvicorn
from fastapi import FastAPI

from .api import router as api_router
from .config import get_db_path
from .dorks import (
    build_query,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    list_all_techs,
    load_dorks,
)
from .models import DiscoveryResult
from .scheduler import AlertScheduler
from .search import SearchClient, bulk_process, interactive_discover
from .store import DiscoveryStore
from .web import router as web_router

app = typer.Typer(
    help="Dork Scout - discover sites by tech, gateway or niche using dorks",
    rich_markup_mode="rich",
)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application.

    Initializes the persistent store and background scheduler.
    """
    fast_app = FastAPI(
        title="Dork Scout",
        version="0.1.0",
        description="Curated search dorks for OSINT and market research",
    )
    fast_app.include_router(api_router)
    fast_app.include_router(web_router)

    store = DiscoveryStore(db_path=str(get_db_path()))
    fast_app.state.store = store

    scheduler = AlertScheduler(store=store)
    fast_app.state.scheduler = scheduler
    scheduler.start()

    return fast_app


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Start web server if no subcommand given."""
    if ctx.invoked_subcommand is None:
        serve()


@app.command()
def list(
    json_output: bool = typer.Option(
        False, "--json", "-j", help="Output as JSON instead of formatted text"
    ),
) -> None:
    """Show available categories, technologies and dork counts.

    Example:
        dork-scout list
        dork-scout list --json
    """
    summary = get_dork_summary()
    if json_output:
        typer.echo(json.dumps(summary, indent=2, ensure_ascii=False))
        return

    typer.secho("Dork Scout Catalog", fg=typer.colors.BRIGHT_GREEN, bold=True)
    typer.echo("=" * 60)
    typer.echo(
        f"Total: {summary['total_categories']} categories, "
        f"{summary['total_technologies']} technologies, "
        f"{summary['total_dorks']} dorks\n"
    )

    for cat in summary["categories"]:
        icon = cat.get("icon", "📌")
        typer.secho(f"{icon} {cat['name']}", fg=typer.colors.BRIGHT_YELLOW, bold=True)
        tech_list = ", ".join(cat["technologies"]) if cat["technologies"] else "—"
        typer.echo(f"   Technologies ({cat['tech_count']}): {tech_list}")
        typer.echo(f"   Dorks: {cat['dork_count']}")
        typer.echo("")

    typer.echo("Use `dork-scout list --json` for machine-readable output.")


@app.command()
def wizard() -> None:
    """Interactive wizard for selecting category/tech/term and running discovery."""
    try:
        import questionary

        category_choices = get_category_choices()
        choice_names = [c["name"] for c in category_choices]
        selected_name = questionary.select(
            "Select category:", choices=choice_names
        ).ask()
        cat_id = next(
            (c["value"] for c in category_choices if c["name"] == selected_name),
            "platforms",
        )

        tech_choices = get_tech_choices_for_category(cat_id)
        if not tech_choices:
            tech_choices = list_all_techs()
        tech = questionary.select(
            "Select technology:", choices=tech_choices
        ).ask()

        term = questionary.text("Enter search term or niche:").ask() or "example"

        typer.echo(f"\nRunning discovery for {tech} + '{term}' ...\n")
        results: List[DiscoveryResult] = asyncio.run(
            interactive_discover(tech=tech, term=term, limit=10)
        )

        for r in results[:5]:
            score = getattr(r, "relevance_score", 0)
            typer.echo(f" • {r.domain} (score: {score})")

        if questionary.confirm("Export results to CSV?").ask():
            from .search import write_csv

            write_csv(results, "discovery_results.csv")
            typer.secho("Saved to discovery_results.csv", fg=typer.colors.GREEN)
    except Exception as exc:  # pylint: disable=broad-except
        typer.secho(f"Wizard error: {exc}", fg=typer.colors.RED)
        raise typer.Exit(1) from exc


@app.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Technology to use"),
    category: Optional[str] = typer.Option(None, "--category", help="Category to use"),
    terms: Optional[List[str]] = typer.Option(None, "--term", help="Search terms"),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", help="File with one term per line"
    ),
    output: Path = typer.Option("output.csv", "--output", "-o", help="Output CSV"),
    limit: int = typer.Option(30, "--limit", "-l", help="Results per query"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview queries only"),
) -> None:
    """Process multiple terms in bulk and export results to CSV.

    Supports --dry-run for validation and --verbose for progress.
    """
    if not tech and not category:
        typer.secho("Error: --tech or --category is required", fg=typer.colors.RED)
        raise typer.Exit(1)

    all_terms: List[str] = list(terms) if terms else []
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    all_terms.append(cleaned)

    if not all_terms:
        all_terms = ["test"]

    typer.echo(f"Processing {len(all_terms)} terms for {tech or category}...")

    if dry_run:
        dpatterns = get_dorks(tech=tech, category=category)
        for t in all_terms[:3]:
            for dp in dpatterns[:2]:
                q = build_query(dp, t)
                typer.echo(f"  Query would be: {q}")
        typer.echo("\nDry-run completed — no network or file I/O performed.")
        return

    results: List[DiscoveryResult] = asyncio.run(
        bulk_process(
            tech=tech,
            category=category,
            terms=all_terms,
            limit_per_query=limit,
            verbose=verbose,
        )
    )

    from .search import write_csv

    write_csv(results, str(output))
    typer.secho(
        f"Done — wrote {len(results)} deduplicated results to {output}",
        fg=typer.colors.GREEN,
    )


def run() -> None:
    """Entry point for the console script."""
    app()


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", help="Listen port"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload"),
) -> None:
    """Start the web UI and API server."""
    uvicorn.run(
        "dorkscout.main:create_app",
        host=host,
        port=port,
        reload=reload,
        factory=True,
    )


if __name__ == "__main__":
    run()
