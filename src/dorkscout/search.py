"""Search clients and bulk processing for Dork Scout.

Implements async multi-engine search with rate limiting and exponential backoff,
HTML result parsing for Google/Bing/DuckDuckGo/Baidu/Yandex, noise-domain
filtering, and the bulk_process helper that ties together search, deduplication,
lightweight detection, enrichment and CSV export.
"""

import asyncio
import csv
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import (
    get_backoff_config,
    get_noise_domains,
    get_search_engines,
)
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult


class SearchClient:
    """Async HTTP client with engine-specific search, rate-limit backoff and
    result parsing.
    """

    def __init__(self, timeout: float = 10.0):
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        self.client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        self.backoff = get_backoff_config()
        self.engines: Dict[str, Dict[str, Any]] = {
            e["name"].lower(): e for e in get_search_engines()
        }

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search against the chosen engine, apply backoff on
        transient errors, parse domains and strip noise.
        """
        engine_key = engine.lower()
        if engine_key not in self.engines:
            engine_key = "google"
        cfg = self.engines[engine_key]

        # simplistic URL construction (real implementation would use engine-
        # specific selectors / user-agent rotation)
        params = {cfg["query_param"]: query}
        url = f"{cfg['base']}?{httpx.QueryParams(params)}"

        domains: List[str] = []
        for attempt in range(self.backoff["max_retries"] + 1):
            try:
                resp = await self.client.get(url)
                resp.raise_for_status()
                domains = parse_results(resp.text, engine_key)
                break
            except httpx.HTTPError:
                if attempt == self.backoff["max_retries"]:
                    break
                backoff_time = self.backoff["base_backoff"] * (2**attempt)
                if self.backoff.get("use_jitter", True):
                    backoff_time += random.uniform(0, backoff_time)
                await asyncio.sleep(min(backoff_time, self.backoff["max_backoff"]))

        # noise filter + limit
        clean = [d for d in domains if not is_noise_domain(d)]
        return clean[:50]

    async def close(self) -> None:
        """Close underlying HTTP client."""
        await self.client.aclose()


def parse_results(html: str, engine: str) -> List[str]:
    """Extract second-level domains from search-engine result pages.

    Very lightweight parser; production version would be more robust.
    """
    soup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    if engine == "google":
        for tag in soup.select("a[href]"):
            href = tag.get("href", "")
            m = re.search(r"https?://([a-z0-9.-]+)", href)
            if m:
                domains.append(m.group(1).lower())
    elif engine == "bing":
        for tag in soup.select("li.b_algo a"):
            href = tag.get("href", "")
            m = re.search(r"https?://([a-z0-9.-]+)", href)
            if m:
                domains.append(m.group(1).lower())
    elif engine in ("duckduckgo", "baidu", "yandex"):
        # generic fallback for the other engines
        for tag in soup.select("a[href]"):
            href = tag.get("href", "")
            m = re.search(r"https?://([a-z0-9.-]+)", href)
            if m:
                domains.append(m.group(1).lower())

    # preserve order, remove duplicates
    seen: Set[str] = set()
    return [d for d in domains if not (d in seen or seen.add(d))]


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches any entry in the noise blocklist."""
    noise = get_noise_domains()
    d = domain.lower()
    return any(nd in d or d.endswith(nd) for nd in noise)


async def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    output: Path = Path("dorkscout_results.csv"),
    limit: int = 50,
    verbose: bool = False,
    dry_run: bool = False,
) -> None:
    """Run a full discovery pipeline for every supplied term.

    * Builds queries from the curated dork database
    * Executes (or simulates) multi-engine searches
    * Deduplicates across all terms using is_noise_domain()
    * Performs tech detection + enrichment (skipped in dry-run)
    * Writes a rich CSV (skipped in dry-run)
    * Uses tqdm progress bar when verbose=True
    """
    if terms is None:
        terms = []
    if not tech and not category:
        raise ValueError("Either tech or category must be supplied")

    if verbose or dry_run:
        mode = "DRY-RUN" if dry_run else "live"
        print(
            f"Bulk {mode} processing {len(terms)} term(s) "
            f"({tech or category}, limit={limit})"
        )
        if dry_run:
            print("No network requests or file writes will be performed.\n")

    all_domains: Set[str] = set()
    results: List[DiscoveryResult] = []
    client: Optional[SearchClient] = None

    if not dry_run:
        client = SearchClient(timeout=12.0)

    try:
        for term in tqdm(
            terms,
            desc="Processing terms",
            disable=not verbose,
            unit="term",
        ):
            if verbose:
                print(f"\nTerm: {term}")

            patterns = get_dorks(tech=tech, category=category)
            for pattern in patterns[:3]:  # keep responsive
                query = build_query(pattern, term)
                if dry_run:
                    if verbose:
                        print(f"  Would query {pattern.engine}: {query}")
                    # fabricate a plausible domain for demonstration
                    fake = f"{term.lower().replace(' ', '-')}-demo.example.com"
                    if fake not in all_domains:
                        all_domains.add(fake)
                        results.append(
                            DiscoveryResult(
                                domain=fake,
                                tech=[tech or "Unknown"],
                                url=f"https://{fake}",
                                detected_at=datetime.now(timezone.utc).isoformat(),
                                relevance_score=72.0,
                            )
                        )
                    continue

                if verbose:
                    print(f"  Query ({pattern.engine}): {query}")

                domains = await client.search_with_rate_limit(  # type: ignore
                    query, pattern.engine
                )

                for dom in domains:
                    if dom not in all_domains and not is_noise_domain(dom):
                        all_domains.add(dom)
                        detected = detect_technologies("")  # placeholder HTML
                        if tech and tech.lower() not in [
                            t.lower() for t in detected
                        ]:
                            detected = [tech] + detected
                        res = DiscoveryResult(
                            domain=dom,
                            tech=detected,
                            url=f"https://{dom}",
                            detected_at=datetime.now(timezone.utc).isoformat(),
                        )
                        results.append(res)

        if not dry_run and results:
            # enrich only a few results for speed
            await enrich_discovery_results(results[: min(8, len(results))])
            # sort by relevance (newest/high-score first)
            results.sort(
                key=lambda r: getattr(r, "relevance_score", 50.0), reverse=True
            )
            results = results[:limit]
            if verbose:
                print(f"Writing {len(results)} deduplicated results to {output}")
            _write_csv(results, output)
            print(f"Success — {len(results)} domains saved to {output}")
        elif dry_run:
            results = results[:limit]
            print(f"\nDRY-RUN finished. Would have produced {len(results)} results.")
            if verbose and results:
                print("Sample:")
                for r in results[:3]:
                    print(f"  • {r.domain}  tech={r.tech}  score={getattr(r, 'relevance_score', 'N/A')}")
        else:
            print("No results found.")
    finally:
        if client:
            await client.close()


def _write_csv(results: List[DiscoveryResult], path: Path) -> None:
    """Write enriched DiscoveryResult objects to CSV.

    Tech list is joined with semicolons for spreadsheet friendliness.
    """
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
    with open(path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for item in results:
            row = item.model_dump(mode="python")
            row["tech"] = ";".join(row.get("tech", []))
            # ensure missing numeric fields are empty strings for CSV
            for numeric in ("domain_age_days", "relevance_score"):
                if row.get(numeric) is None:
                    row[numeric] = ""
            writer.writerow(row)
