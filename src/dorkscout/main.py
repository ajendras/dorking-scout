"""CLI entrypoint and FastAPI app factory for Dork Scout.

Supports `serve` (default) for the web UI + API (with automatic scheduler start)
and `bulk` for headless batch processing of terms with CSV export.
"""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import List

import uvicorn
from fastapi import FastAPI

from .api import router as api_router
from .config import get_db_path
from .search import bulk_process
from .scheduler import AlertScheduler
from .store import DiscoveryStore
from .web import router as web_router


def create_app() -> FastAPI:
    """FastAPI app factory. Wires routers, initialises the persistent store
    and starts the background AlertScheduler on startup.
    """
    app = FastAPI(
        title="Dork Scout",
        description="Discover unique websites by tech stack, payment gateway or product niche",
        version="0.1.0",
    )

    app.include_router(api_router)
    app.include_router(web_router)

    store = DiscoveryStore(db_path=get_db_path())
    app.state.store = store

    scheduler = AlertScheduler(store)
    app.state.scheduler = scheduler

    @app.on_event("startup")
    async def on_startup() -> None:
        scheduler.start()

    @app.on_event("shutdown")
    async def on_shutdown() -> None:
        scheduler.shutdown()

    return app


def _load_terms(path: Path) -> List[str]:
    """Load terms from a text file, ignoring blank lines and # comments."""
    if not path.exists():
        print(f"Error: terms file '{path}' not found.")
        sys.exit(1)
    terms: List[str] = []
    with open(path, encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if line and not line.startswith("#"):
                terms.append(line)
    return terms


def run() -> None:
    """CLI entry point. Dispatches to web server or bulk processor."""
    parser = argparse.ArgumentParser(
        description="Dork Scout — discover sites via curated dorks"
    )
    subparsers = parser.add_subparsers(dest="subcommand", help="Available commands")

    # serve subcommand
    serve_p = subparsers.add_parser(
        "serve", help="Start the web UI and API server (default)"
    )
    serve_p.add_argument("--host", default="127.0.0.1", help="Bind address")
    serve_p.add_argument("--port", type=int, default=8000, help="Port to listen on")

    # bulk subcommand
    bulk_p = subparsers.add_parser(
        "bulk",
        help="Batch process terms from file or CLI, run searches, enrich and export CSV",
    )
    bulk_p.add_argument(
        "--tech",
        help="Specific technology (e.g. Stripe, Shopify)",
    )
    bulk_p.add_argument(
        "--category",
        help="Broad category (e.g. niches, documents, platforms)",
    )
    bulk_p.add_argument(
        "--term",
        action="append",
        dest="terms",
        help="One or more search terms (repeatable)",
    )
    bulk_p.add_argument(
        "--terms-file",
        type=Path,
        help="Text file with one term per line (# comments supported)",
    )
    bulk_p.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("dorkscout_results.csv"),
        help="Path for output CSV",
    )
    bulk_p.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum total results to return",
    )
    bulk_p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose logging and tqdm progress bars",
    )
    bulk_p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned queries and summary without network I/O or file writes",
    )

    args = parser.parse_args()

    if not args.subcommand:
        # default to serve when no subcommand given
        args.subcommand = "serve"

    if args.subcommand == "serve":
        app = create_app()
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level="info",
            access_log=True,
        )
    elif args.subcommand == "bulk":
        if not args.tech and not args.category:
            parser.error("bulk requires --tech or --category")
        terms: List[str] = args.terms or []
        if args.terms_file:
            terms.extend(_load_terms(args.terms_file))
        if not terms:
            parser.error("No terms supplied — use --term or --terms-file")

        asyncio.run(
            bulk_process(
                tech=args.tech,
                category=args.category,
                terms=terms,
                output=args.output,
                limit=args.limit,
                verbose=args.verbose,
                dry_run=args.dry_run,
            )
        )


if __name__ == "__main__":
    run()
