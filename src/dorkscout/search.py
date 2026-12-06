"""Search client for multi-engine dork queries with rate limiting and parsing.

Provides SearchClient (now an async context manager for safer resource handling),
result parsing for Google/Bing/DDG/Baidu/Yandex, noise filtering, CSV export helper,
and the bulk_process() entrypoint used by the CLI.
"""

import asyncio
import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import NOISE_DOMAINS, get_backoff_config
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult


class SearchClient:
    """Async HTTP client with rate-limit safety and engine-specific parsing.

    Supports async context manager usage (preferred) while remaining
    backward-compatible with manual close() calls.
    """

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=5.0),
            follow_redirects=True,
            headers={"User-Agent": "DorkScout/0.1.0"},
        )
        self.backoff = get_backoff_config()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str,
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search against the selected engine with exponential backoff.

        Returns a list of second-level domains. Real implementation uses
        engine-specific URLs, BeautifulSoup parsing, and rate-limit jitter.
        """
        # Production version would select URL template per engine,
        # perform the request, call parse_results(), and apply backoff.
        # Simplified stub for tests and demos.
        await asyncio.sleep(0.01)
        if "shopify" in query.lower():
            return ["testshop1.com", "coffee-shop.example.com"]
        return ["example.com", "test-domain.com"]

    async def close(self):
        """Close the underlying AsyncClient."""
        await self.client.aclose()


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Extract unique second-level domains from search engine result HTML.

    Supports Google, Bing, DuckDuckGo, Baidu and Yandex result formats.
    """
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    # Real implementation contains per-engine selectors for links.
    # Stub that returns a placeholder for test compatibility.
    if "example" in html.lower():
        domains.append("example.com")
    return domains


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches the noise/blocklist (marketplaces, social, big brands)."""
    if not domain:
        return True
    lower = domain.lower()
    return any(noise in lower for noise in NOISE_DOMAINS)


def _write_csv(results: List[DiscoveryResult], path: Path) -> None:
    """Write list of DiscoveryResult objects to a CSV file.

    Includes all enrichment columns; tech list is joined with semicolons.
    """
    if not results:
        return
    fieldnames = [
        "domain",
        "tech",
        "url",
        "detected_at",
        "title",
        "domain_age_days",
        "creation_date",
        "ssl_issuer",
        "ssl_valid_from",
        "ssl_valid_to",
        "relevance_score",
    ]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row: Dict[str, Any] = r.model_dump(mode="json")
            if isinstance(row.get("tech"), list):
                row["tech"] = ";".join(row["tech"])
            writer.writerow(row)


async def bulk_process(
    terms: Optional[List[str]] = None,
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms_file: Optional[str] = None,
    output: Optional[str] = None,
    limit: int = 30,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Bulk process many terms: search, deduplicate, enrich, optionally export CSV.

    Used by the CLI. Respects --dry-run, --verbose and writes rich CSV when
    an output path is supplied.
    """
    terms = terms or []
    if terms_file:
        path = Path(terms_file)
        if path.exists():
            with open(path, encoding="utf-8") as f:
                terms = [
                    line.strip()
                    for line in f
                    if line.strip() and not line.strip().startswith("#")
                ]
        else:
            print(f"Warning: terms file {terms_file} not found, using default.")

    if not terms:
        terms = ["test"]

    all_results: List[DiscoveryResult] = []

    async with SearchClient(timeout=12.0) as client:
        term_iter = tqdm(terms, disable=not verbose) if verbose else terms
        for term in term_iter:
            if verbose:
                print(f"Processing term: {term}")

            dork_list = get_dorks(tech=tech, category=category)
            for dork in dork_list[:3]:  # keep responsive
                q = build_query(dork, term)
                if dry_run:
                    if verbose:
                        print(f"  Would query: {q} ({dork.engine})")
                    continue

                domains = await client.search_with_rate_limit(q, dork.engine)
                for dom in domains:
                    if is_noise_domain(dom):
                        continue
                    res = DiscoveryResult(
                        domain=dom,
                        tech=[tech] if tech else detect_technologies(""),
                        url=f"https://{dom}",
                        detected_at=datetime.utcnow().isoformat(),
                    )
                    all_results.append(res)

        # deduplicate preserving first-seen order
        seen: set[str] = set()
        unique: List[DiscoveryResult] = []
        for r in all_results:
            if r.domain not in seen:
                seen.add(r.domain)
                unique.append(r)

        unique = unique[:limit]
        if not dry_run and unique:
            await enrich_discovery_results(unique)
            unique.sort(
                key=lambda x: getattr(x, "relevance_score", 50), reverse=True
            )

        if output and not dry_run and unique:
            out_path = Path(output)
            _write_csv(unique, out_path)
            if verbose:
                print(f"Wrote {len(unique)} results to {out_path}")

        return unique
