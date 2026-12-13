"""Main entrypoint for Dork Scout.

Provides the Typer CLI with subcommands (serve, bulk, list, wizard, stats)
and the FastAPI app factory that wires the store, scheduler and routers.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import typer
import uvicorn
from fastapi import FastAPI

from .api import router as api_router
from .config import DB_PATH
from .dorks import (
    get_category_choices,
    get_dork_summary,
    get_tech_choices_for_category,
)
from .scheduler import AlertScheduler
from .search import bulk_process, interactive_discover, write_csv
from .store import DiscoveryStore
from .web import create_web_app

app = typer.Typer(
    name="dork-scout",
    help="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks.",
    add_completion=False,
)


def create_app() -> FastAPI:
    """Factory to create configured FastAPI application with store and scheduler."""
    fastapi_app = FastAPI(
        title="Dork Scout",
        description="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks",
        version="0.1.0",
    )
    fastapi_app.include_router(api_router)

    from .web import router as web_router

    fastapi_app.include_router(web_router)

    store = DiscoveryStore(db_path=DB_PATH)
    fastapi_app.state.store = store

    scheduler = AlertScheduler(store=store)
    fastapi_app.state.scheduler = scheduler

    @fastapi_app.on_event("startup")
    async def startup_event():
        scheduler.start()

    @fastapi_app.on_event("shutdown")
    async def shutdown_event():
        scheduler.shutdown()
        store.close()

    return fastapi_app


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Host to bind to"),
    port: int = typer.Option(8000, "--port", help="Port to listen on"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload"),
):
    """Start the FastAPI web server with UI, API and background scheduler."""
    uvicorn.run(
        "dorkscout.main:create_app",
        host=host,
        port=port,
        reload=reload,
        factory=True,
    )


@app.command()
def list(
    json_output: bool = typer.Option(
        False, "--json", "-j", help="Output as JSON"
    ),
):
    """List all categories with their technologies and associated dork counts."""
    summary = get_dork_summary()
    if json_output:
        print(json.dumps(summary, indent=2))
        return
    for entry in summary:
        print(
            f"{entry.get('icon', '•')} {entry['name']} — "
            f"{entry.get('tech_count', 0)} techs, "
            f"{entry.get('dork_count', 0)} dorks"
        )
        for tech, count in entry.get("technologies", {}).items():
            print(f"   • {tech} ({count} dorks)")
        print()


@app.command()
def stats(
    json_output: bool = typer.Option(
        False, "--json", "-j", help="Output as JSON"
    ),
    db_path: Optional[Path] = typer.Option(
        None, "--db", help="Path to SQLite database"
    ),
):
    """Print analytics summary (tech distribution, total domains) from the SQLite store.

    Uses the same aggregation methods as the /api/analytics endpoint.
    """
    store = DiscoveryStore(db_path=db_path or DB_PATH)
    try:
        total_domains = store.get_total_unique_domains()
        tech_distribution = store.get_tech_distribution()

        top_techs = sorted(
            [
                {"tech": tech, "count": count}
                for tech, count in tech_distribution.items()
            ],
            key=lambda x: x["count"],
            reverse=True,
        )[:10]

        stats_data = {
            "total_domains": total_domains,
            "tech_distribution": tech_distribution,
            "top_techs": top_techs,
            "generated_at": datetime.now().isoformat(),
        }

        if json_output:
            print(json.dumps(stats_data, indent=2, default=str))
            return

        typer.echo("🚀 Dork Scout Analytics Summary")
        typer.echo("=" * 40)
        typer.echo(f"Total unique domains : {total_domains:,}")
        typer.echo("\nTop 10 Technologies:")
        typer.echo("-" * 30)
        for item in top_techs:
            tech = item["tech"]
            count = item["count"]
            percentage = (
                (count / total_domains * 100) if total_domains > 0 else 0
            )
            typer.echo(f"{tech:20} {count:6,}  ({percentage:5.1f}%)")
        if len(tech_distribution) > 10:
            typer.echo(
                f"\n... and {len(tech_distribution) - 10} more technologies"
            )
        typer.echo("\nUse --json for full distribution and scripting.")
    finally:
        store.close()


@app.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Technology filter"),
    category: Optional[str] = typer.Option(
        None, "--category", help="Category filter"
    ),
    term: Optional[List[str]] = typer.Option(
        None, "--term", "-t", help="Search term(s)"
    ),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", help="File containing one term per line"
    ),
    output: Path = typer.Option(
        Path("results.csv"), "--output", "-o", help="Output CSV file"
    ),
    limit: int = typer.Option(20, "--limit", "-l", help="Results per query"),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Verbose output"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview queries only"
    ),
):
    """Process multiple terms from a file or flags and export enriched results."""
    if not tech and not category:
        typer.echo("Error: Either --tech or --category is required", err=True)
        raise typer.Exit(1)

    terms: List[str] = list(term) if term else []
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    terms.append(cleaned)

    if not terms:
        terms = [""]

    if verbose:
        typer.echo(f"Processing {len(terms)} term(s) ...")

    all_results = []
    for t in terms:
        if verbose:
            typer.echo(f"→ Running discovery for term: {t}")
        results = asyncio.run(
            bulk_process(
                tech=tech,
                category=category,
                term=t,
                limit=limit,
                dry_run=dry_run,
                verbose=verbose,
            )
        )
        all_results.extend(results)

    # Simple deduplication by domain while preserving order
    seen = {}
    unique_results: List[DiscoveryResult] = []
    for r in all_results:
        if r.domain not in seen:
            seen[r.domain] = True
            unique_results.append(r)

    write_csv(unique_results, output)
    typer.echo(f"✓ Wrote {len(unique_results)} unique results to {output}")


@app.command()
def wizard():
    """Interactive wizard for guided discovery using questionary prompts."""
    import questionary

    categories = get_category_choices()
    category = questionary.select(
        "Select a category:", choices=categories
    ).ask()

    tech_choices = get_tech_choices_for_category(category)
    tech = questionary.select(
        "Select technology:", choices=tech_choices
    ).ask()

    term = questionary.text("Enter search term/niche:").ask().strip()

    typer.echo(f"Running full discovery for {tech} + '{term}' ...")
    results = asyncio.run(
        interactive_discover(tech=tech, term=term, category=category)
    )

    for r in results[:8]:
        score = getattr(r, "relevance_score", 0)
        typer.echo(
            f"  {r.domain} — tech: {', '.join(r.tech)} — score: {score}"
        )

    if questionary.confirm("Export results to CSV?").ask():
        default_name = f"{tech.lower()}_{term.replace(' ', '_')}.csv"
        out_path = questionary.text("Filename:", default=default_name).ask()
        write_csv(results, Path(out_path))
        typer.echo(f"Exported to {out_path}")


def run():
    """Console script entrypoint (pyproject.toml)."""
    app()


if __name__ == "__main__":
    run()
