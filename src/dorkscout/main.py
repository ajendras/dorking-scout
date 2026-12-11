"""Main module for Dork Scout.

Defines the FastAPI application factory, lifecycle hooks that wire the
DiscoveryStore and AlertScheduler, and a Typer-based CLI with list,
bulk, wizard and serve subcommands. The import of get_dork_summary
(and related helpers) has been corrected to pull from dorks.py.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import typer
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import router as api_router
from .config import ALERT_CONFIG, DB_PATH
from .dorks import (
    get_category_choices,
    get_dork_summary,
    get_tech_choices_for_category,
)
from .models import DiscoveryResult
from .scheduler import AlertScheduler
from .search import bulk_process, interactive_discover
from .store import DiscoveryStore
from .web import router as web_router

app = FastAPI(
    title="Dork Scout",
    description=(
        "Discover unique websites by tech stack, payment gateway "
        "or product niche using curated search dorks"
    ),
    version="0.1.0",
)

app.include_router(api_router)
app.include_router(web_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    """Initialize persistent store and background scheduler."""
    store = DiscoveryStore(db_path=DB_PATH)
    app.state.store = store
    scheduler = AlertScheduler(store=store, alert_config=ALERT_CONFIG)
    app.state.scheduler = scheduler
    scheduler.start()


@app.on_event("shutdown")
def on_shutdown() -> None:
    """Clean shutdown of the scheduler."""
    scheduler: Optional[AlertScheduler] = getattr(
        app.state, "scheduler", None
    )
    if scheduler:
        scheduler.shutdown()


# CLI
cli = typer.Typer(
    name="dork-scout",
    help="Scout the web with precision using curated dorks.",
    add_completion=False,
)


@cli.command("list")
def list_cmd(
    json_output: bool = typer.Option(
        False, "--json", "-j", help="Output as JSON for scripting"
    ),
) -> None:
    """List all categories with their technologies and dork counts."""
    summary: Dict[str, Any] = get_dork_summary()
    if json_output:
        print(json.dumps(summary, indent=2))
        return
    print("\nDork Scout Catalog\n" + "=" * 50)
    for cat_id, info in summary.items():
        print(f"• {info.get('name', cat_id.title())}")
        print(f"  Technologies : {info.get('tech_count', 0)}")
        print(f"  Dork patterns: {info.get('dork_count', 0)}")
        print()


@cli.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Technology filter"),
    category: Optional[str] = typer.Option(
        None, "--category", help="Category filter (niches, platforms...)"
    ),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", "-f", help="File containing terms (one per line)"
    ),
    term: List[str] = typer.Option(
        [], "--term", "-t", help="Term to search for (repeatable)"
    ),
    output: Path = typer.Option(
        "dorkscout_results.csv", "--output", "-o", help="Output CSV path"
    ),
    limit: int = typer.Option(30, "--limit", "-l", help="Max results per query"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simulate only"),
) -> None:
    """Process multiple terms in bulk (with optional dry-run) and export results."""
    if not tech and not category:
        typer.secho(
            "Error: You must provide either --tech or --category",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1)

    terms: List[str] = list(term)
    if terms_file and terms_file.is_file():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    terms.append(cleaned)

    if not terms:
        terms = ["test"]

    asyncio.run(
        bulk_process(
            tech=tech,
            category=category,
            terms=terms,
            output_path=output,
            limit=limit,
            verbose=verbose,
            dry_run=dry_run,
        )
    )
    if not dry_run:
        typer.secho(
            f"✅ Bulk processing complete. Results saved to {output}",
            fg=typer.colors.GREEN,
        )


@cli.command()
def wizard() -> None:
    """Guided interactive prompt for discovery (uses questionary)."""
    try:
        import questionary
    except ImportError:
        typer.secho(
            "questionary is required for the wizard. Install with: pip install questionary",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1) from None

    category_choices = get_category_choices()
    category = questionary.select(
        "Choose a category:", choices=category_choices
    ).ask()

    tech_choices = get_tech_choices_for_category(category)
    tech = questionary.select(
        "Choose technology:", choices=tech_choices or ["Any"]
    ).ask()

    term = (
        questionary.text(
            "What term or niche are you looking for? (e.g. coffee, vintage leather)"
        ).ask()
        or "example"
    )

    typer.secho(
        f"\n🔎 Running discovery for '{tech}' + '{term}'...",
        fg=typer.colors.BRIGHT_GREEN,
    )

    results: List[DiscoveryResult] = asyncio.run(
        interactive_discover(
            tech=tech, category=category, term=term, limit=10
        )
    )

    typer.echo("\nTop relevant results:")
    for result in sorted(
        results,
        key=lambda r: getattr(r, "relevance_score", 0),
        reverse=True,
    )[:5]:
        score = getattr(result, "relevance_score", 50)
        tech_list = ", ".join(result.tech[:2])
        typer.echo(f"  • {result.domain} (score: {score}) - {tech_list}")

    if questionary.confirm("Export results to CSV?").ask():
        from .search import write_csv

        csv_path = Path("wizard_export.csv")
        write_csv(results, csv_path)
        typer.secho(f"Exported to {csv_path}", fg=typer.colors.GREEN)


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", help="Port to listen on"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload"),
) -> None:
    """Start the FastAPI web server (UI + API + scheduler)."""
    uvicorn.run(
        "dorkscout.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


def run() -> None:
    """Console script entrypoint (points to dork-scout = 'dorkscout.main:run')."""
    cli()


if __name__ == "__main__":
    run()
