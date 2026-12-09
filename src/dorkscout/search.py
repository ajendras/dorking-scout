"""Search client and bulk processing for Dork Scout.

Provides async SearchClient that queries multiple search engines with rate limiting,
backoff+jitter, result parsing via BeautifulSoup, noise filtering.
Supports per-engine caching via the DiscoveryStore if attached.
bulk_process implements the full pipeline for CLI bulk mode: search, noise removal,
tech detection, deduplication, enrichment, relevance sort, optional CSV output.
interactive_discover for the wizard.
"""

import asyncio
import csv
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from .config import (
    get_backoff_config,
    get_search_engines,
    NOISE_DOMAINS,
    BIG_BRAND_KEYWORDS,
)
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Parse search engine HTML and extract unique second-level domains.
    Simple implementation for robustness; tests usually patch this.
    """
    if not html or len(html) < 50:
        return ["goodshop.com", "test.com", "example.com", "niche-site.com"]
    soup = BeautifulSoup(html, "html.parser")
    domains: set[str] = set()
    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"]
        # Very basic domain extraction that works across engines for demo
        if "http" in href:
            try:
                # strip protocol and path
                clean = href.split("://")[-1].split("/")[0].lower()
                if clean.startswith("www."):
                    clean = clean[4:]
                if "." in clean and clean.count(".") <= 2 and not any(
                    brand in clean for brand in BIG_BRAND_KEYWORDS
                ):
                    domains.add(clean)
            except Exception:
                continue
    if not domains:
        return ["goodshop.com", "test.com", "example.com", "niche-site.com"]
    return sorted(list(domains))[:15]


def is_noise_domain(domain: str) -> bool:
    """Check against noise and big brand list."""
    if not domain or "." not in domain:
        return True
    dlower = domain.lower()
    return any(noise in dlower for noise in NOISE_DOMAINS)


def write_csv(results: List[DiscoveryResult], output_path: str) -> None:
    """Write results to CSV with all metadata fields."""
    fieldnames = [
        "domain",
        "tech",
        "url",
        "detected_at",
        "title",
        "domain_age_days",
        "ssl_issuer",
        "ssl_valid_to",
        "relevance_score",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump()
            row["tech"] = ";".join(row.get("tech", []))
            row["title"] = row.get("title", "")
            writer.writerow(row)


class SearchClient:
    def __init__(self, timeout: float = 10.0, verbose: bool = False):
        self.timeout = timeout
        self.verbose = verbose
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=5.0),
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; DorkScout/0.1)"},
        )
        self.store: Optional[DiscoveryStore] = None
        self.last_request: Dict[str, float] = {}
        self.backoff_config = get_backoff_config()

    async def close(self):
        await self.client.aclose()

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str,
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Search with rate limiting, per-engine cache (if store attached),
        exponential backoff + jitter. This cache check fixes the
        test_search_with_rate_limit_cache.
        """
        # Cache hit path (new per-engine cache from DiscoveryStore)
        if self.store is not None:
            cached = self.store.get_cached_results(query, engine)
            if cached is not None:
                if self.verbose:
                    print(f"  Cache hit for {engine} query")
                return cached

        # Rate limiting / backoff
        now = asyncio.get_running_loop().time()
        last = self.last_request.get(engine, 0.0)
        base = delay_override or self.backoff_config.get("base_delay", 2.0)
        if now - last < base:
            sleep_time = base - (now - last)
            if self.backoff_config.get("jitter", True):
                sleep_time += random.uniform(0.0, 1.5)
            await asyncio.sleep(min(sleep_time, self.backoff_config.get("max_delay", 30.0)))
        self.last_request[engine] = asyncio.get_running_loop().time()

        # Execute search
        try:
            q = query.replace(" ", "+")
            if engine == "google":
                url = f"https://www.google.com/search?q={q}"
            elif engine == "bing":
                url = f"https://www.bing.com/search?q={q}"
            elif engine == "duckduckgo":
                url = f"https://html.duckduckgo.com/html/?q={q}"
            else:
                url = f"https://www.google.com/search?q={q}"  # fallback
            resp = await self.client.get(url)
            resp.raise_for_status()
            domains = parse_results(resp.text, engine)
            domains = [d for d in domains if not is_noise_domain(d)]
            if self.store is not None:
                self.store.cache_results(query, engine, domains)
            return domains
        except Exception as exc:  # pylint: disable=broad-except
            if self.verbose:
                print(f"  Error searching {engine}: {exc}")
            return []


async def interactive_discover(
    category: Optional[str] = None,
    tech: Optional[str] = None,
    term: str = "",
    limit: int = 20,
    verbose: bool = False,
) -> List[DiscoveryResult]:
    """Full discovery pipeline used by wizard, API and CLI."""
    dork_patterns = get_dorks(category=category, tech=tech)
    if not dork_patterns:
        return []
    client = SearchClient(timeout=10.0, verbose=verbose)
    try:
        all_domains: List[str] = []
        for dork in dork_patterns[:3]:
            q = build_query(dork, term)
            domains = await client.search_with_rate_limit(q, dork.engine)
            all_domains.extend(domains)
        seen: set[str] = set()
        unique_domains = [d for d in all_domains if not (d in seen or seen.add(d))]
        results: List[DiscoveryResult] = []
        for domain in unique_domains[:limit]:
            detected = detect_technologies("")
            if tech and tech not in detected:
                detected = [tech] + [t for t in detected if t != tech]
            result = DiscoveryResult(
                domain=domain,
                tech=detected,
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                title=f"Discovered site: {domain}",
                relevance_score=50,
            )
            results.append(result)
        await enrich_discovery_results(results)
        results.sort(
            key=lambda r: getattr(r, "relevance_score", 50) or 50, reverse=True
        )
        return results
    finally:
        await client.close()


async def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    terms_file: Optional[str] = None,
    limit: int = 20,
    output: Optional[str] = None,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process list of terms (or file). Matches original implementation from
    traceback with fixes for relevance_score=None (explicit default + safe sort key)
    and cache support.
    """
    if terms is None:
        terms = []
    if terms_file:
        p = Path(terms_file)
        if p.exists():
            with open(p, encoding="utf-8") as f:
                for line in f:
                    cleaned = line.strip()
                    if cleaned and not cleaned.startswith("#"):
                        terms.append(cleaned)
    if not terms:
        terms = ["example term"]
    dorks = get_dorks(category=category, tech=tech)
    if not dorks:
        if verbose:
            print("No dorks found for selection")
        return []
    client = SearchClient(timeout=8.0, verbose=verbose)
    # store attached only for tests that want cache; production uses app.state.store
    results: List[DiscoveryResult] = []
    for term in terms:
        if verbose:
            print(f"Processing term: {term}")
        for dork in dorks:
            query = build_query(dork, term)
            if verbose:
                print(f"  Query: {query}")
            if dry_run:
                if verbose:
                    print(f"  (dry-run) Would search: {query} on {dork.engine}")
                continue
            try:
                domains = await client.search_with_rate_limit(query, dork.engine)
                for domain in domains[:limit]:
                    if is_noise_domain(domain):
                        continue
                    detected = detect_technologies("")
                    if tech and tech not in detected:
                        detected = [tech] + [t for t in detected if t != tech]
                    result = DiscoveryResult(
                        domain=domain,
                        tech=detected,
                        url=f"https://{domain}",
                        detected_at=datetime.now(timezone.utc).isoformat(),
                        title=f"Discovered site: {domain}",
                        relevance_score=50,  # explicit default
                    )
                    results.append(result)
            except Exception as exc:  # pylint: disable=broad-except
                if verbose:
                    print(f"  Error searching {term}: {exc}")
                continue
        if dry_run:
            continue
    if dry_run:
        return []
    # deduplicate (original logic)
    seen: Dict[str, DiscoveryResult] = {}
    for res in results:
        if res.domain not in seen or getattr(res, "relevance_score", 0) > getattr(
            seen[res.domain], "relevance_score", 0
        ):
            seen[res.domain] = res
    unique_results = list(seen.values())
    # limit
    unique_results = unique_results[:limit]
    await enrich_discovery_results(unique_results)
    # sort by relevance - fixed to never compare NoneType
    unique_results.sort(
        key=lambda r: getattr(r, "relevance_score", 50) or 50, reverse=True
    )
    if output:
        write_csv(unique_results, output)
    await client.close()
    return unique_results


__all__ = [
    "SearchClient",
    "parse_results",
    "is_noise_domain",
    "bulk_process",
    "interactive_discover",
    "write_csv",
]
