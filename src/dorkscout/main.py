"""Main entrypoint for Dork Scout.

Provides the FastAPI app factory, uvicorn runner, CLI commands including
the new `wizard` interactive mode (powered by questionary) and the `bulk`
subcommand.
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import List, Optional

import typer
import uvicorn
from questionary import Style

from .config import get_db_path
from .dorks import (
    build_query,
    get_category_choices,
    get_dorks,
    get_tech_choices_for_category,
    list_all_techs,
)
from .models import DiscoveryResult
from .scheduler import AlertScheduler
from .search import interactive_discover, write_csv
from .store import DiscoveryStore
from .web import router as web_router
from .api import router as api_router

cli = typer.Typer(
    name="dork-scout",
    help="Discover unique websites using curated search dorks.",
    add_completion=False,
)


def create_app() -> "FastAPI":  # type: ignore[name-defined]
    """Create and configure the FastAPI application.

    Initializes the persistent store and background scheduler.
    """
    from fastapi import FastAPI

    fast_app = FastAPI(
        title="Dork Scout",
        description="Curated dorks for tech, payments and niches",
        version="0.1.0",
    )
    fast_app.include_router(api_router)
    fast_app.include_router(web_router)

    store = DiscoveryStore(db_path=get_db_path())
    fast_app.state.store = store

    scheduler = AlertScheduler(store=store)
    fast_app.state.scheduler = scheduler

    @fast_app.on_event("startup")
    async def on_startup() -> None:
        scheduler.start()

    return fast_app


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host to bind"),
    port: int = typer.Option(8000, help="Port to listen on"),
    reload: bool = typer.Option(False, help="Enable auto-reload"),
) -> None:
    """Start the web server with UI and API."""
    uvicorn.run(
        "dorkscout.main:create_app",
        host=host,
        port=port,
        reload=reload,
        factory=True,
    )


@cli.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Specific technology"),
    category: Optional[str] = typer.Option(
        None, "--category", help="Broad category (niches, documents...)"
    ),
    terms: List[str] = typer.Option(
        [], "--term", "-t", help="One or more search terms"
    ),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", help="File containing one term per line"
    ),
    output: Path = typer.Option(
        "results.csv", "--output", "-o", help="Output CSV filename"
    ),
    limit: int = typer.Option(30, "--limit", help="Max results per term"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only"),
) -> None:
    """Process multiple terms in bulk and export to CSV (headless)."""
    from .search import bulk_process

    if not tech and not category:
        typer.echo("Error: --tech or --category is required.")
        raise typer.Exit(1)

    if terms_file:
        with open(terms_file, encoding="utf-8") as f:
            file_terms = [
                line.strip()
                for line in f
                if line.strip() and not line.strip().startswith("#")
            ]
        terms.extend(file_terms)

    if not terms:
        terms = [""]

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
    typer.echo(f"Done. Results written to {output}")


@cli.command()
def wizard() -> None:
    """Interactive CLI wizard for guided category, tech and term selection.

    Uses questionary for beautiful prompts, runs the full search pipeline
    and offers CSV export.
    """
    try:
        import questionary
    except ImportError:
        typer.echo(
            "questionary is required for the wizard mode.\n"
            "Install with: pip install questionary"
        )
        raise typer.Exit(1) from None

    custom_style = Style(
        [
            ("qmark", "fg:ansigreen bold"),
            ("question", "bold"),
            ("answer", "fg:ansiblue bold"),
            ("pointer", "fg:ansired bold"),
        ]
    )

    typer.echo("\n🚀 Welcome to the Dork Scout Wizard!\n")

    categories = get_category_choices()
    category = questionary.select(
        "Choose a category:",
        choices=categories,
        style=custom_style,
    ).ask()

    if not category:
        typer.echo("No category selected. Goodbye.")
        return

    tech: Optional[str] = None
    term: str = ""
    tech_choices = get_tech_choices_for_category(category)

    if tech_choices and category in ("payment_gateways", "platforms"):
        tech_choice = questionary.select(
            "Select a technology:",
            choices=tech_choices + ["Custom / Other"],
            style=custom_style,
        ).ask()
        if tech_choice == "Custom / Other":
            tech = questionary.text(
                "Enter custom technology name:", style=custom_style
            ).ask()
        else:
            tech = tech_choice
        term = (
            questionary.text(
                "Additional search term or niche (optional):",
                default="",
                style=custom_style,
            ).ask()
            or ""
        )
    else:
        term = questionary.text(
            "Enter the search term or product niche:", style=custom_style
        ).ask()
        if not term:
            typer.echo("Term is required for this category.")
            return
        if questionary.confirm(
            "Filter by a specific technology?", style=custom_style
        ).ask():
            all_techs = list_all_techs()
            selected_tech = questionary.select(
                "Select technology:",
                choices=all_techs + ["None"],
                style=custom_style,
            ).ask()
            if selected_tech != "None":
                tech = selected_tech

    typer.echo(
        f"\n🔎 Searching for category={category} | tech={tech or 'any'} | term='{term}' ...\n"
    )

    results: List[DiscoveryResult] = asyncio.run(
        interactive_discover(
            category=category,
            tech=tech,
            term=term,
            limit=25,
        )
    )

    if not results:
        typer.echo("No results found.")
        return

    typer.echo(f"✅ Found {len(results)} relevant domains (showing top 15):\n")
    for i, r in enumerate(results[:15], 1):
        tech_str = ";".join(getattr(r, "tech", [])) if getattr(r, "tech", []) else "N/A"
        score = getattr(r, "relevance_score", "N/A")
        typer.echo(f"{i:2}. {r.domain:35}  tech: {tech_str:20} score: {score}")

    if questionary.confirm(
        "Would you like to export these results to CSV?", style=custom_style
    ).ask():
        default_name = (
            f"dorkscout_{category or tech or 'results'}_{int(time.time())}.csv"
        )
        filename = questionary.text(
            "Enter filename for CSV:",
            default=default_name,
            style=custom_style,
        ).ask()
        write_csv(results, Path(filename))
        typer.echo(f"Results saved to {filename}")

    typer.echo("\n🎉 Happy scouting! Use --help for other commands.")


def run() -> None:
    """CLI entry point."""
    if len(sys.argv) == 1:
        # default to wizard when no arguments (interactive first experience)
        wizard()
    else:
        cli()


if __name__ == "__main__":
    run()
