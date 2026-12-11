"""FastAPI application factory, CLI entrypoint and security middleware for Dork Scout.

The ``create_app()`` factory wires the API and web routers, initialises the
persistent ``DiscoveryStore``, registers the ``AlertScheduler`` and adds
the security-headers middleware (CSP, HSTS, X-Content-Type-Options) together
with configurable CORS. The CLI (powered by Typer) provides ``serve``,
``list``, ``bulk`` and ``wizard`` subcommands that reuse the same core
pipeline.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, List, Optional

import typer
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from .api import router as api_router
from .config import (
    get_alert_config,
    get_cors_config,
    get_db_path,
    get_dork_summary,
    get_security_headers,
)
from .dorks import get_category_choices, get_tech_choices_for_category
from .models import DiscoveryResult
from .scheduler import AlertScheduler
from .search import bulk_process, interactive_discover, write_csv
from .store import DiscoveryStore
from .web import router as web_router

cli = typer.Typer(
    name="dork-scout",
    help="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks",
    add_completion=False,
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """FastAPI/Starlette middleware that injects CSP, HSTS and
    X-Content-Type-Options on every response.

    Values are pulled from ``config.get_security_headers()`` (overridable
    via CSP_HEADER / HSTS_HEADER / X_CONTENT_TYPE_OPTIONS environment
    variables). The default CSP permits the CDNs required by the Tailwind,
    HTMX and Chart.js frontend.
    """

    async def dispatch(
        self, request: Request, call_next: Any
    ) -> Response:
        response = await call_next(request)
        for header_name, value in get_security_headers().items():
            response.headers[header_name] = value
        return response


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind address"),
    port: int = typer.Option(8000, "--port", help="Listen port"),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload for development"),
) -> None:
    """Start the FastAPI server (with security middleware and scheduler)."""
    uvicorn.run(
        "dorkscout.main:create_app",
        host=host,
        port=port,
        reload=reload,
        factory=True,
        log_level="info",
    )


@cli.command()
def list(json_output: bool = typer.Option(False, "--json", "-j", help="Output as JSON")) -> None:
    """List all categories, technologies and associated dork counts."""
    summary = get_dork_summary()
    if json_output:
        print(json.dumps(summary, indent=2))
        return
    for cat_name, data in summary.items():
        print(f"\n{data.get('icon', '•')} {cat_name.title()}")
        for tech, count in data.get("techs", {}).items():
            print(f"  • {tech} ({count} dorks)")


@cli.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Technology filter"),
    category: Optional[str] = typer.Option(None, "--category", help="Category filter"),
    term: List[str] = typer.Option([], "--term", help="One or more search terms"),
    terms_file: Optional[Path] = typer.Option(
        None, "--terms-file", help="File containing one term per line (comments with #)"
    ),
    output: Path = typer.Option("results.csv", "--output", "-o", help="CSV output path"),
    limit: int = typer.Option(30, "--limit", help="Maximum results per term"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview queries without network calls"),
) -> None:
    """Bulk process a list of terms (or file) for a tech/category and export CSV.

    Reuses the full discovery pipeline (search, deduplication, enrichment,
    relevance scoring). The --dry-run flag prints planned queries only.
    """
    if not tech and not category:
        typer.secho("Error: --tech or --category is required", fg=typer.colors.RED)
        raise typer.Exit(1)

    terms_list: List[str] = list(term)
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    terms_list.append(stripped)

    if not terms_list:
        terms_list = ["test"]

    if verbose:
        typer.echo(
            f"Starting bulk scan for {tech or category} "
            f"({len(terms_list)} term(s), limit={limit}, dry_run={dry_run})"
        )

    results: List[DiscoveryResult] = asyncio.run(
        bulk_process(
            tech=tech,
            category=category,
            terms=terms_list,
            limit=limit,
            verbose=verbose,
            dry_run=dry_run,
        )
    )

    if dry_run:
        typer.echo("Dry-run completed – no files written.")
        return

    write_csv(results, output)
    typer.secho(f"Exported {len(results)} unique results to {output}", fg=typer.colors.GREEN)


@cli.command()
def wizard() -> None:
    """Interactive prompt-driven discovery using questionary."""
    category = questionary.select(
        "Choose a category:",
        choices=get_category_choices(),
        instruction="Use arrows and Enter",
    ).ask()

    tech_choices = get_tech_choices_for_category(category)
    tech = questionary.select(
        "Choose technology:",
        choices=tech_choices,
    ).ask()

    term = questionary.text("Search term / niche:").ask().strip()
    if not term:
        typer.echo("No term provided – exiting.")
        return

    typer.echo(f"Running discovery for {tech} + '{term}' …")
    results: List[DiscoveryResult] = asyncio.run(
        interactive_discover(tech=tech, term=term, category=category)
    )

    console = typer.echo
    console("\nTop results (by relevance):")
    for r in results[:8]:
        console(
            f"  • {r.domain}  score={r.relevance_score}  "
            f"tech={','.join(r.tech)}  age={r.domain_age_days}d"
        )

    if questionary.confirm("Export results to CSV?").ask():
        path = f"dorkscout_{tech.lower()}_{term.replace(' ', '_')}.csv"
        write_csv(results, path)
        typer.secho(f"Saved to {path}", fg=typer.colors.GREEN)


def create_app() -> FastAPI:
    """FastAPI factory that registers routers, store, scheduler and security middleware.

    CORS is configurable via CORS_ALLOW_ORIGINS / CORS_ALLOW_CREDENTIALS.
    Security headers (CSP/HSTS/X-Content-Type-Options) are always added.
    The AlertScheduler is started automatically on app startup.
    """
    app = FastAPI(
        title="Dork Scout",
        version="0.1.0",
        description=(
            "Discover unique websites by tech stack, payment gateway "
            "or product niche using curated search dorks"
        ),
        docs_url="/docs",
        redoc_url=None,
    )

    # Security & CORS middleware (CORS must be added first)
    app.add_middleware(CORSMiddleware, **get_cors_config())
    app.add_middleware(SecurityHeadersMiddleware)

    # Persistent store & scheduler
    store = DiscoveryStore(get_db_path())
    app.state.store = store

    scheduler = AlertScheduler(store, alert_config=get_alert_config())
    app.state.scheduler = scheduler

    # Routers (API + HTMX web UI)
    app.include_router(api_router)
    app.include_router(web_router)

    @app.on_event("startup")
    def on_startup() -> None:
        scheduler.start()
        # Warm the dork database
        load_dorks()  # ensure validation passes on boot

    @app.on_event("shutdown")
    def on_shutdown() -> None:
        scheduler.shutdown()

    return app


def run() -> None:
    """Console script entrypoint (registered in pyproject.toml)."""
    cli()


if __name__ == "__main__":
    run()
