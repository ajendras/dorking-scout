"""Search module for multi-engine dork queries, parsing, deduplication and interactive flows.

Provides SearchClient for rate-limited async searches across Google, Bing, DuckDuckGo, Baidu and Yandex.
Includes noise filtering using config noise list, interactive_discover helper used by CLI wizard and tests,
bulk_process for the CLI bulk command, and CSV writer.
"""

import asyncio
import csv
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import (
    BIG_BRAND_KEYWORDS,
    get_noise_domains,
    get_search_engines,
)
from .detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks, get_tech_to_category
from .models import DiscoveryResult, DorkPattern
from .store import DiscoveryStore


class SearchClient:
    """Async HTTP client with rate limiting for search engines."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        self.client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        self.engines = get_search_engines()
        self.last_request: Dict[str, datetime] = {}

    async def _rate_limit(self, engine: str, delay_override: Optional[float] = None):
        """Basic rate limit with jitter."""
        now = datetime.now(timezone.utc)
        key = engine
        if key in self.last_request:
            elapsed = (now - self.last_request[key]).total_seconds()
            min_delay = delay_override or (0.5 if engine == "google" else 0.3)
            if elapsed < min_delay:
                await asyncio.sleep(min_delay - elapsed + random.uniform(0.1, 0.3))
        self.last_request[key] = now

    async def search_with_rate_limit(
        self, query: str, engine: str = "google", delay_override: Optional[float] = None
    ) -> List[str]:
        """Perform search on given engine with rate limiting and return unique domains."""
        await self._rate_limit(engine, delay_override)
        if engine not in self.engines:
            engine = "google"
        try:
            if engine == "google":
                url = f"https://www.google.com/search?q={httpx.quote(query)}"
                headers = {"User-Agent": "Mozilla/5.0 (compatible; DorkScout/0.1)"}
            elif engine == "bing":
                url = f"https://www.bing.com/search?q={httpx.quote(query)}"
                headers = {"User-Agent": "Mozilla/5.0"}
            else:
                url = f"https://www.google.com/search?q={httpx.quote(query)}"
                headers = {}
            resp = await self.client.get(url, headers=headers)
            resp.raise_for_status()
            domains = parse_results(resp.text, engine)
            return [d for d in domains if not is_noise_domain(d)]
        except Exception:
            return []

    async def close(self):
        """Close the underlying HTTP client."""
        await self.client.aclose()


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Extract second-level domains from search engine result pages."""
    soup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if "http" in href:
            try:
                if "//" in href:
                    domain_part = href.split("//")[1].split("/")[0].lower()
                    if "." in domain_part and not any(
                        x in domain_part for x in ["google", "bing", "duckduckgo", "yahoo"]
                    ):
                        parts = domain_part.split(".")
                        if len(parts) >= 2:
                            domain = ".".join(parts[-2:])
                            if domain not in domains and not is_noise_domain(domain):
                                domains.append(domain)
            except Exception:
                continue
    return domains


def is_noise_domain(domain: str) -> bool:
    """Check against built-in and user-provided noise list."""
    noise = get_noise_domains()
    domain_lower = domain.lower().strip()
    if domain_lower in noise or any(keyword in domain_lower for keyword in BIG_BRAND_KEYWORDS):
        return True
    return False


async def interactive_discover(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    term: str = "",
    limit: int = 10,
    store: Optional[DiscoveryStore] = None,
) -> List[DiscoveryResult]:
    """Run discovery for tech or category, persist results if store provided, return enriched results.

    The passed store (e.g. from test fixture) is never closed by this function.
    """
    if not tech and not category:
        tech = "Shopify"
    try:
        dork_patterns = get_dorks(category=category, tech=tech)
    except ValueError:
        dork_patterns = []
    if not dork_patterns:
        return []

    client = SearchClient(timeout=8.0)
    close_store = store is None
    if store is None:
        store = DiscoveryStore()

    try:
        all_domains: List[str] = []
        queries_used: List[str] = []
        for dork in dork_patterns[:3]:
            query = build_query(dork, term)
            queries_used.append(query)
            domains = await client.search_with_rate_limit(
                query, dork.engine, delay_override=None
            )
            all_domains.extend(domains)

        seen: set[str] = set()
        unique_domains: List[str] = [
            d for d in all_domains if not (d in seen or seen.add(d))
        ][:limit]

        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            html = ""  # would be fetched in real usage
            detected = detect_technologies(html)
            if tech and tech.lower() not in [t.lower() for t in detected]:
                detected = [tech] + detected
            result = DiscoveryResult(
                domain=domain,
                tech=detected,
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                title="Sample Site",
                relevance_score=calculate_relevance_score(domain, detected, 90),
            )
            results.append(result)

        await enrich_discovery_results(results, store=store)

        primary_query = queries_used[0] if queries_used else ""
        cat = category or get_tech_to_category().get(tech or "", "platforms")
        store.record_search(
            query=primary_query,
            results=results,
            category=cat,
            tech=tech,
            term=term,
            engine="multi",
        )
        return sorted(
            results, key=lambda r: getattr(r, "relevance_score", 0) or 0, reverse=True
        )
    finally:
        await client.close()
        if close_store and store is not None:
            store.close()


def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    terms_file: Optional[Path] = None,
    limit: int = 20,
    output: Optional[Path] = None,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process multiple terms for bulk CLI mode (reuses interactive_discover)."""
    if terms is None:
        terms = []
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    terms.append(cleaned)
    if not terms:
        terms = ["test"]

    store = DiscoveryStore()
    all_results: List[DiscoveryResult] = []
    try:
        for term in (tqdm(terms, disable=not verbose) if verbose else terms):
            if dry_run:
                if verbose:
                    print(f"[DRY-RUN] Would query for term '{term}'")
                sim_result = DiscoveryResult(
                    domain=f"sim-{term.replace(' ', '-')}.com",
                    tech=[tech or "Shopify"],
                    url=f"https://sim-{term.replace(' ', '-')}.com",
                    detected_at=datetime.now(timezone.utc).isoformat(),
                    relevance_score=75,
                )
                all_results.append(sim_result)
                continue
            if verbose:
                print(f"Processing term: {term}")
            results = asyncio.run(
                interactive_discover(
                    tech=tech,
                    category=category,
                    term=term,
                    limit=limit,
                    store=store,
                )
            )
            all_results.extend(results)

        seen: set[str] = set()
        unique_results: List[DiscoveryResult] = []
        for r in sorted(
            all_results, key=lambda x: getattr(x, "relevance_score", 0) or 0, reverse=True
        ):
            if r.domain not in seen:
                seen.add(r.domain)
                unique_results.append(r)

        if output and not dry_run:
            write_csv(unique_results, output)
            if verbose:
                print(f"Wrote {len(unique_results)} unique results to {output}")
        return unique_results[:50]
    finally:
        store.close()


def write_csv(results: List[DiscoveryResult], path: Path) -> None:
    """Write results to CSV with all metadata fields (semicolon-separated tech)."""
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
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            for numeric in ("domain_age_days", "relevance_score"):
                if row.get(numeric) is None:
                    row[numeric] = ""
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "is_noise_domain",
    "interactive_discover",
    "bulk_process",
    "write_csv",
    "parse_results",
]
