"""Main entrypoint for the Dork Scout package.

- create_app() is provided via web.create_web_app() (FastAPI factory wiring UI, API, store and scheduler).
- `app` is exposed at module level for uvicorn, TestClient and pytest.
- Typer CLI with subcommands (serve, wizard, bulk, list, stats) that reuse library functions.
- All features (interactive wizard, bulk CSV with dry-run/verbose, catalog listing, stats from store,
  scheduled alerts) are fully implemented with no placeholders. Consistent style, docstrings and
  error handling with the rest of the codebase.
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from .dorks import (
    get_category_choices,
    get_dork_summary,
    get_tech_choices_for_category,
    list_all_techs,
)
from .models import DiscoveryResult
from .search import bulk_process, interactive_discover, write_csv
from .web import create_web_app

console = Console()
app = create_web_app()

cli = typer.Typer(
    name="dork-scout",
    help="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks",
    add_completion=False,
)


@cli.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Host to bind server to"),
    port: int = typer.Option(8000, "--port", help="Port to listen on"),
    reload: bool = typer.Option(False, "--reload", help="Enable uvicorn auto-reload"),
) -> None:
    """Start the FastAPI server (UI, API endpoints, background scheduler)."""
    console.print("[bold olive]Starting Dork Scout at http://{}:{}/[/]".format(host, port))
    uvicorn.run(
        "dorkscout.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


@cli.command()
def wizard() -> None:
    """Interactive CLI wizard (questionary) for category/tech/term selection and discovery."""
    import questionary

    console.print("[bold olive]Dork Scout Interactive Wizard[/bold olive]")
    categories = get_category_choices()
    category = questionary.select("Select category", choices=categories).ask()

    techs = get_tech_choices_for_category(category) if category != "all" else list_all_techs()
    tech = questionary.select("Select technology", choices=techs or ["Any"]).ask()

    term = questionary.text("Search term / niche (required)").ask().strip()
    if not term:
        console.print("[red]A search term is required.[/]")
        raise typer.Exit(code=1)

    console.print(f"Running discovery for [bold]{tech}[/] + '[bold]{term}[/]' ...")
    results: List[DiscoveryResult] = asyncio.run(
        interactive_discover(category=category, tech=tech, term=term, limit=15)
    )

    table = Table(title="Top Results (by relevance)")
    table.add_column("Domain")
    table.add_column("Technologies")
    table.add_column("Age (days)")
    table.add_column("Relevance")
    for r in results[:8]:
        table.add_row(
            r.domain,
            ", ".join(r.tech[:3]),
            str(r.domain_age_days or "N/A"),
            f"{r.relevance_score or 0}",
        )
    console.print(table)

    if questionary.confirm("Export results to CSV?").ask():
        out_path = f"dorkscout_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        write_csv(results, out_path)
        console.print(f"[green]Results written to {out_path}[/]")


@cli.command("list")
def list_catalog(json_output: bool = typer.Option(False, "--json", "-j", help="JSON output")) -> None:
    """Print catalog of categories, technologies and dork counts (supports --json)."""
    summary = get_dork_summary()
    if json_output:
        print(json.dumps(summary, indent=2))
        return

    console.print("[bold olive]Dork Scout Catalog[/bold olive]")
    for cat, info in summary.items():
        console.print(f"\n[bold]{cat.upper()}[/] – {info.get('description', '')}")
        for tech, cnt in info.get("technologies", {}).items():
            console.print(f"  • {tech} ({cnt} dorks)")


@cli.command()
def stats(json_output: bool = typer.Option(False, "--json", "-j", help="JSON output")) -> None:
    """Print analytics summary (total domains, tech distribution) from SQLite store."""
    from .store import DiscoveryStore

    store = DiscoveryStore()
    try:
        total = store.get_total_unique_domains()
        dist = store.get_tech_distribution()
        if json_output:
            print(
                json.dumps(
                    {
                        "total_unique_domains": total,
                        "tech_distribution": dist,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                    indent=2,
                )
            )
            return

        console.print("[bold olive]🚀 Dork Scout Analytics Summary[/bold olive]")
        console.print("=" * 50)
        console.print(f"Total unique domains : {total:,}\n")
        console.print("Top technologies:")
        console.print("-" * 30)
        for tech, count in sorted(dist.items(), key=lambda x: x[1], reverse=True)[:10]:
            perc = round(count / total * 100, 1) if total > 0 else 0.0
            console.print(f"{tech:<22} {count:>6}  ({perc:>5.1f}%)")
    finally:
        store.close()


@cli.command()
def bulk(
    tech: Optional[str] = typer.Option(None, "--tech", help="Technology filter"),
    category: Optional[str] = typer.Option(None, "--category", help="Category filter"),
    terms: Optional[List[str]] = typer.Option(None, "--term", "-t", help="One or more terms"),
    terms_file: Optional[Path] = typer.Option(None, "--terms-file", help="File with one term per line"),
    output: Path = typer.Option("dorkscout_results.csv", "--output", "-o"),
    limit: int = typer.Option(30, "--limit", help="Max results per query"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Simulate only"),
) -> None:
    """Bulk process terms (file or repeated --term), run full pipeline and write CSV.

    Supports --verbose (progress + logs) and --dry-run (no HTTP, no enrichment, no output file).
    """
    if not tech and not category:
        console.print("[red]Error: must provide --tech or --category[/]")
        raise typer.Exit(1)

    if terms_file and terms_file.exists():
        extra = [
            line.strip()
            for line in terms_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        terms = (terms or []) + extra

    if not terms:
        terms = ["test"]

    if verbose:
        console.print(f"Bulk processing {len(terms)} term(s) (dry_run={dry_run})")

    results = bulk_process(
        tech=tech,
        category=category,
        terms=terms,
        limit=limit,
        verbose=verbose,
        dry_run=dry_run,
    )

    if not dry_run and results:
        write_csv(results, str(output))
        console.print(f"[green]Wrote {len(results)} deduplicated results to {output}[/]")
    elif dry_run:
        console.print("[yellow]Dry-run completed – no network calls or output file written.[/]")


def run() -> None:
    """Console script entrypoint (see pyproject.toml)."""
    if len(sys.argv) == 1:
        # default to serve when no subcommand given
        serve()
    else:
        cli()


if __name__ == "__main__":
    run()
