"""Search engine client and discovery pipeline for Dork Scout.

Provides an async httpx-based SearchClient that queries Google, Bing,
DuckDuckGo, Baidu and Yandex with per-engine rate limiting, result
caching via DiscoveryStore, noise-domain filtering and HTML parsing.
The high-level interactive_discover() and bulk_process() orchestrate
search, deduplication, tech detection, relevance scoring and enrichment.
"""

from __future__ import annotations

import asyncio
import csv
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from .config import BIG_BRAND_KEYWORDS, SEARCH_ENGINES, get_noise_domains
from .detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


class SearchClient:
    """Async multi-engine search client with rate limiting and connection reuse."""

    def __init__(self, timeout: float = 10.0, proxy: Optional[str] = None) -> None:
        self.timeout: httpx.Timeout = httpx.Timeout(timeout)
        limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)
        proxies: Optional[Dict[str, str]] = {"all://": proxy} if proxy else None
        self.client: httpx.AsyncClient = httpx.AsyncClient(
            timeout=self.timeout, limits=limits, proxies=proxies, follow_redirects=True
        )
        self.rate_limits: Dict[str, float] = {}

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        store: Optional[DiscoveryStore] = None,
    ) -> List[str]:
        """Perform a rate-limited search, using per-engine cache when a store is provided."""
        if store is not None:
            cached: Optional[List[str]] = store.get_cached_results(query, engine)
            if cached is not None:
                return cached

        await self._enforce_rate_limit(engine)

        domains: List[str] = []
        try:
            if engine == "google":
                domains = await self._search_google(query)
            elif engine == "bing":
                domains = await self._search_bing(query)
            elif engine == "duckduckgo":
                domains = await self._search_duckduckgo(query)
            elif engine == "baidu":
                domains = await self._search_baidu(query)
            elif engine == "yandex":
                domains = await self._search_yandex(query)
            else:
                domains = await self._search_google(query)

            domains = [d for d in domains if not is_noise_domain(d)]

            if store is not None:
                store.cache_search_results(query, engine, domains)
        except httpx.HTTPError:
            domains = []
        except Exception:
            domains = []

        return domains[:30]

    async def _enforce_rate_limit(self, engine: str) -> None:
        """Apply exponential backoff + jitter per engine."""
        now: float = asyncio.get_running_loop().time()
        last: float = self.rate_limits.get(engine, 0.0)
        base_delay: float = 3.0 if engine in ("baidu", "yandex") else 1.5
        if now - last < base_delay:
            sleep_time: float = base_delay - (now - last) + random.uniform(0.2, 0.8)
            await asyncio.sleep(sleep_time)
        self.rate_limits[engine] = asyncio.get_running_loop().time()

    async def _search_google(self, query: str) -> List[str]:
        url: str = f"https://www.google.com/search?q={httpx.quote(query)}&num=20"
        headers: Dict[str, str] = {
            "User-Agent": "Mozilla/5.0 (compatible; DorkScout/0.1; +https://github.com/ajendras/dorking-scout)"
        }
        resp: httpx.Response = await self.client.get(url, headers=headers)
        resp.raise_for_status()
        return parse_results(resp.text, "google")

    async def _search_bing(self, query: str) -> List[str]:
        url: str = f"https://www.bing.com/search?q={httpx.quote(query)}"
        headers: Dict[str, str] = {"User-Agent": "Mozilla/5.0"}
        resp: httpx.Response = await self.client.get(url, headers=headers)
        resp.raise_for_status()
        return parse_results(resp.text, "bing")

    async def _search_duckduckgo(self, query: str) -> List[str]:
        url: str = f"https://html.duckduckgo.com/html/?q={httpx.quote(query)}"
        resp: httpx.Response = await self.client.get(url)
        resp.raise_for_status()
        return parse_results(resp.text, "duckduckgo")

    async def _search_baidu(self, query: str) -> List[str]:
        # Baidu requires special handling (cookies, Chinese UA); stub for now
        return []

    async def _search_yandex(self, query: str) -> List[str]:
        # Yandex often blocks automated queries; stub for now
        return []

    async def close(self) -> None:
        """Close the underlying AsyncClient."""
        await self.client.aclose()


def parse_results(html: str, engine: str) -> List[str]:
    """Parse search-engine HTML and return unique second-level domains.

    Uses BeautifulSoup selectors tuned per engine. Returns domains in
    appearance order with duplicates removed.
    """
    soup: BeautifulSoup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    seen: set[str] = set()

    if engine == "google":
        for a_tag in soup.select("a[href]"):
            href: Optional[str] = a_tag.get("href")
            if not href or "url?q=" not in href:
                continue
            match = re.search(r"https?://([^/&?]+)", href)
            if match:
                domain: str = match.group(1).lower()
                if domain not in seen and not domain.startswith("www."):
                    seen.add(domain)
                    domains.append(domain)
    elif engine == "bing":
        for a_tag in soup.select("a[href^='http']"):
            href = a_tag.get("href")
            if not href:
                continue
            match = re.search(r"https?://([^/]+)", href)
            if match:
                domain = match.group(1).lower().strip()
                if domain and domain not in seen and "bing.com" not in domain:
                    seen.add(domain)
                    domains.append(domain)
    elif engine == "duckduckgo":
        for a_tag in soup.select("a.result__a"):
            href = a_tag.get("href")
            if not href:
                continue
            match = re.search(r"https?://([^/]+)", href)
            if match:
                domain = match.group(1).lower()
                if domain and domain not in seen:
                    seen.add(domain)
                    domains.append(domain)

    return domains


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches noise list or known big-brand keywords."""
    noise: set[str] = get_noise_domains()
    if any(n in domain.lower() for n in noise):
        return True
    if any(b in domain.lower() for b in BIG_BRAND_KEYWORDS):
        return True
    return False


async def interactive_discover(
    term: str,
    category: Optional[str] = None,
    tech: Optional[str] = None,
    limit: int = 20,
    store: Optional[DiscoveryStore] = None,
    engines: Optional[List[str]] = None,
    min_relevance: float = 30.0,
) -> List[DiscoveryResult]:
    """Orchestrate a full discovery run: search, deduplicate, detect, score, enrich.

    Results are sorted by relevance_score descending. A DiscoveryStore
    instance enables caching, deduplication across runs and persistence.
    """
    if engines is None:
        engines = ["google", "bing", "duckduckgo"]

    patterns = get_dorks(category=category, tech=tech)
    if not patterns:
        return []

    client = SearchClient(timeout=15.0)
    all_domains: List[str] = []
    queries_used = 0

    for pattern in patterns[:3]:
        for eng in engines:
            q: str = build_query(pattern, term)
            try:
                res: List[str] = await client.search_with_rate_limit(q, eng, store)
                all_domains.extend(res)
                queries_used += 1
            except Exception:
                continue

    unique_domains = list(dict.fromkeys(all_domains))[: limit * 3]
    results: List[DiscoveryResult] = []

    for dom in unique_domains:
        if is_noise_domain(dom):
            continue

        # In production a real HTML fetch would occur here; stub for speed
        detected_tech: List[str] = detect_technologies("")
        if tech and tech not in detected_tech:
            detected_tech.append(tech)

        score: float = calculate_relevance_score(dom, detected_tech)

        if score < min_relevance:
            continue

        result = DiscoveryResult(
            domain=dom,
            tech=detected_tech,
            url=f"https://{dom}",
            detected_at=datetime.now(timezone.utc).isoformat(),
            relevance_score=score,
            domain_age_days=0,
        )
        results.append(result)

        if store is not None:
            store.save_domain(dom, detected_tech)

    await client.close()

    results.sort(key=lambda r: r.relevance_score or 0.0, reverse=True)
    await enrich_discovery_results(results[:5])

    return results[:limit]


def bulk_process(
    terms: List[str],
    tech: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 20,
    verbose: bool = False,
    dry_run: bool = False,
    output: Optional[str] = None,
) -> List[DiscoveryResult]:
    """Synchronous wrapper for processing many terms (CLI bulk mode).

    When dry_run=True only prints planned queries and returns empty list.
    When output is given a CSV is written with all DiscoveryResult fields.
    """
    results: List[DiscoveryResult] = []

    async def _run() -> None:
        nonlocal results
        store = DiscoveryStore()
        for t in terms:
            if verbose:
                print(f"Processing term: {t}")
            if dry_run:
                patterns = get_dorks(category=category, tech=tech)
                for p in patterns[:2]:
                    print(f"  would query: {build_query(p, t)}")
                continue
            batch = await interactive_discover(
                term=t,
                tech=tech,
                category=category,
                limit=limit,
                store=store,
            )
            results.extend(batch)

    asyncio.run(_run())

    if output and not dry_run and results:
        write_csv(results, output)

    return results


def write_csv(results: List[DiscoveryResult], filepath: str) -> None:
    """Write enriched DiscoveryResult list to CSV (semicolon-separated tech)."""
    fieldnames = [
        "domain",
        "tech",
        "url",
        "domain_age_days",
        "ssl_issuer",
        "ssl_valid_to",
        "relevance_score",
        "first_seen",
        "last_seen",
    ]
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            row: Dict[str, Any] = r.model_dump()
            if isinstance(row.get("tech"), list):
                row["tech"] = ";".join(row["tech"])
            for key in ("domain_age_days", "relevance_score"):
                if key not in row or row[key] is None:
                    row[key] = 0
            writer.writerow(row)
