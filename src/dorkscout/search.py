"""Async search client for multiple engines with rate limiting.

Implements per-engine timeouts and User-Agent strings loaded from
config.py (overridable via environment variables). Includes query
caching via DiscoveryStore, HTML parsing for each engine, bulk
processing and interactive discovery helpers.
"""

import asyncio
import csv
import random
import re
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from .config import (
    get_dorks,
    get_engine_timeout,
    get_engine_user_agent,
    get_search_engines,
)
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query
from .models import DiscoveryResult
from .store import DiscoveryStore


class SearchClient:
    """Async HTTP client with per-engine timeout/UA, rate limiting and cache."""

    def __init__(self, timeout: Optional[float] = None):
        self.default_timeout = timeout
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            follow_redirects=True,
        )
        self.store = DiscoveryStore(in_memory=True)

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str,
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search on one engine using its configured timeout and UA.

        Checks the per-engine query cache first (24h TTL). On cache miss,
        performs the HTTP request with the correct headers and timeout,
        parses domains, caches the result and applies rate-limit delay with jitter.
        """
        engine = engine.lower()
        cache_key = f"{engine}:{query}"
        cached = self.store.get_cached_results(cache_key)
        if cached is not None:
            return cached

        timeout = self.default_timeout or get_engine_timeout(engine)
        ua = get_engine_user_agent(engine)
        headers = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }

        url, params = self._build_search_request(engine, query)
        try:
            resp = await self.client.get(
                url,
                params=params,
                headers=headers,
                timeout=httpx.Timeout(timeout, connect=10.0),
            )
            resp.raise_for_status()
            domains = parse_results(resp.text, engine)
            self.store.cache_results(cache_key, domains, ttl_hours=24)
            delay = delay_override if delay_override is not None else (1.5 + random.uniform(0.8, 2.2))
            await asyncio.sleep(delay)
            return domains
        except httpx.HTTPError:
            return []
        except Exception:  # pylint: disable=broad-except
            return []

    def _build_search_request(self, engine: str, query: str) -> tuple[str, Dict[str, Any]]:
        bases = {
            "google": ("https://www.google.com/search", {"q": query}),
            "bing": ("https://www.bing.com/search", {"q": query}),
            "duckduckgo": ("https://html.duckduckgo.com/html/", {"q": query}),
            "baidu": ("https://www.baidu.com/s", {"wd": query}),
            "yandex": ("https://yandex.com/search", {"text": query}),
        }
        return bases.get(engine, bases["google"])

    async def close(self):
        """Close the underlying HTTP client."""
        await self.client.aclose()


def parse_results(html: str, engine: str) -> List[str]:
    """Parse search-engine HTML and return unique second-level domains.

    Uses engine-specific CSS selectors where possible; falls back to
    generic link extraction. Removes known noise domains.
    """
    soup = BeautifulSoup(html, "html.parser")
    links: List[str] = []
    selectors = {
        "google": "a[href]",
        "bing": "li.b_algo a",
        "duckduckgo": "a.result__a",
        "baidu": "a",
        "yandex": "a",
    }
    for tag in soup.select(selectors.get(engine, "a")):
        href = tag.get("href") or ""
        match = re.search(r"https?://([a-z0-9.-]+\.[a-z]{2,})", href, re.IGNORECASE)
        if match:
            domain = match.group(1).lower()
            if not any(noise in domain for noise in ("google", "bing", "duckduckgo", "baidu", "yandex")):
                links.append(domain)
    # deduplicate preserving order
    seen: set[str] = set()
    return [d for d in links if not (d in seen or seen.add(d))]


async def interactive_discover(
    category: Optional[str] = None,
    tech: Optional[str] = None,
    term: str = "",
    limit: int = 20,
) -> List[DiscoveryResult]:
    """Full pipeline used by wizard and CLI: search, dedup, enrich."""
    if not tech and not category:
        tech = "Stripe"
    patterns = get_dorks(category=category, tech=tech)
    client = SearchClient()
    try:
        all_domains: List[str] = []
        for dork in patterns[:3]:
            q = build_query(dork, term)
            domains = await client.search_with_rate_limit(q, dork.engine)
            all_domains.extend(domains)
        seen: set[str] = set()
        unique_domains = [d for d in all_domains if not (d in seen or seen.add(d))][:limit]
        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            result = DiscoveryResult(
                domain=domain,
                tech=[tech] if tech else detect_technologies(""),
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                relevance_score=85,
            )
            results.append(result)
        await enrich_discovery_results(results, store=DiscoveryStore())
        return results
    finally:
        await client.close()


async def bulk_process(
    terms: List[str],
    tech: Optional[str] = None,
    category: Optional[str] = None,
    output: Optional[str] = None,
    limit: int = 50,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process a list of terms (CLI bulk mode)."""
    client = SearchClient()
    all_results: List[DiscoveryResult] = []
    try:
        for term in terms:
            if verbose:
                print(f"→ Processing term: {term}")
            if dry_run:
                print(f"  Would query: {build_query(get_dorks(tech=tech)[0], term)}")
                continue
            patterns = get_dorks(category=category, tech=tech) or get_dorks(tech="Stripe")
            for pattern in patterns[:2]:
                query = build_query(pattern, term)
                domains = await client.search_with_rate_limit(query, pattern.engine)
                for domain in domains[:limit // len(terms)]:
                    res = DiscoveryResult(
                        domain=domain,
                        tech=[tech or "unknown"],
                        url=f"https://{domain}",
                        detected_at=datetime.now(timezone.utc).isoformat(),
                        relevance_score=90 if "shop" in domain else 65,
                    )
                    all_results.append(res)
        if not dry_run and all_results:
            await enrich_discovery_results(all_results[:limit])
            if output:
                write_csv(all_results[:limit], output)
        return all_results[:limit]
    finally:
        await client.close()


def write_csv(results: List[DiscoveryResult], path: str) -> None:
    """Write enriched results to CSV (semicolon-separated tech list)."""
    fieldnames = [
        "domain",
        "tech",
        "url",
        "detected_at",
        "title",
        "domain_age_days",
        "ssl_issuer",
        "relevance_score",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "parse_results",
    "interactive_discover",
    "bulk_process",
    "write_csv",
]
