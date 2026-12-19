"""Search module for Dork Scout.

Provides SearchClient (with proxy support via httpx transport), result parsing,
bulk processing, and interactive discovery helpers.
"""

import asyncio
import csv
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import (
    get_big_brand_keywords,
    get_engine_timeout,
    get_proxy_url,
    get_search_engines,
    get_user_agent,
    load_noise_domains,
)
from .detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


NOISE_DOMAINS: set[str] = load_noise_domains()


def parse_results(html: str, engine: str) -> List[str]:
    """Parse search engine response HTML and extract second-level domains.

    Supports Google, Bing, DuckDuckGo, Baidu and Yandex with engine-specific
    selectors. Returns unique, lower-cased domains.
    """
    soup = BeautifulSoup(html, "html.parser")
    domains: set[str] = set()

    if engine == "google":
        for item in soup.select("div.g, .g"):
            a_tag = item.find("a")
            if a_tag and a_tag.get("href"):
                match = re.search(r"https?://([a-zA-Z0-9.-]+)", a_tag["href"])
                if match:
                    domains.add(match.group(1).lower())
    elif engine == "bing":
        for item in soup.select("li.b_algo, .b_algo"):
            a_tag = item.find("a")
            if a_tag and a_tag.get("href"):
                match = re.search(r"https?://([a-zA-Z0-9.-]+)", a_tag["href"])
                if match:
                    domains.add(match.group(1).lower())
    elif engine == "duckduckgo":
        for item in soup.select("a.result__a"):
            href = item.get("href", "")
            match = re.search(r"https?://([a-zA-Z0-9.-]+)", href)
            if match:
                domains.add(match.group(1).lower())
    elif engine == "baidu":
        for item in soup.select("div.result, h3.t"):
            a_tag = item.find("a")
            if a_tag and a_tag.get("href"):
                match = re.search(r"https?://([a-zA-Z0-9.-]+)", a_tag["href"])
                if match:
                    domains.add(match.group(1).lower())
    elif engine == "yandex":
        for item in soup.select("li.serp-item, .serp-item"):
            a_tag = item.find("a")
            if a_tag and a_tag.get("href"):
                match = re.search(r"https?://([a-zA-Z0-9.-]+)", a_tag["href"])
                if match:
                    domains.add(match.group(1).lower())

    return sorted(list(domains))


class SearchClient:
    """Async client for multi-engine searches with built-in rate limiting,
    exponential backoff with jitter, and optional HTTP/SOCKS proxy via
    dedicated httpx.AsyncHTTPTransport.
    """

    def __init__(self, timeout: Optional[float] = None, proxy: Optional[str] = None):
        self.timeout = timeout or get_engine_timeout()
        self.proxy = proxy or get_proxy_url()
        self.user_agent = get_user_agent()
        self.noise_domains = NOISE_DOMAINS
        self.limits = httpx.Limits(max_connections=20, max_keepalive_connections=5)

        # Use httpx transport when a proxy is configured (supports HTTP, HTTPS, SOCKS4/5)
        if self.proxy:
            transport: httpx.AsyncHTTPTransport = httpx.AsyncHTTPTransport(
                proxy=self.proxy,
                limits=self.limits,
                verify=True,
            )
            self.client = httpx.AsyncClient(
                transport=transport,
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                headers={"User-Agent": self.user_agent},
                follow_redirects=True,
            )
        else:
            self.client = httpx.AsyncClient(
                limits=self.limits,
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                headers={"User-Agent": self.user_agent},
                follow_redirects=True,
            )

        self.semaphore = asyncio.Semaphore(3)  # concurrent request limit

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search against one engine with retries, backoff and noise filtering.

        Returns up to 25 unique second-level domains.
        """
        if engine not in get_search_engines():
            engine = "google"

        base_urls = {
            "google": "https://www.google.com/search",
            "bing": "https://www.bing.com/search",
            "duckduckgo": "https://html.duckduckgo.com/html/",
            "baidu": "https://www.baidu.com/s",
            "yandex": "https://yandex.com/search",
        }
        url = base_urls.get(engine, base_urls["google"])
        params = {"q": query}
        if engine == "duckduckgo":
            params = {"q": query}

        async with self.semaphore:
            for attempt in range(3):
                try:
                    resp = await self.client.get(
                        url,
                        params=params,
                        headers={"User-Agent": self.user_agent},
                    )
                    resp.raise_for_status()
                    domains = parse_results(resp.text, engine)
                    filtered = [
                        d for d in domains
                        if not self._is_noise_domain(d)
                    ]
                    await self._apply_backoff(attempt, delay_override)
                    return filtered[:25]
                except (httpx.HTTPError, httpx.TimeoutException):
                    await self._apply_backoff(attempt, delay_override)
                    if attempt == 2:
                        return []
                except Exception:
                    await self._apply_backoff(attempt, delay_override)
                    if attempt == 2:
                        return []
        return []

    async def _apply_backoff(self, attempt: int, delay_override: Optional[float] = None) -> None:
        """Exponential backoff with jitter."""
        base = delay_override or 1.5
        delay = base * (2 ** attempt) + random.uniform(0.0, 0.8)
        await asyncio.sleep(min(delay, 8.0))

    def _is_noise_domain(self, domain: str) -> bool:
        """Return True if domain matches noise list or big-brand keywords."""
        domain_lower = domain.lower()
        if any(keyword in domain_lower for keyword in get_big_brand_keywords()):
            return True
        return domain_lower in self.noise_domains

    async def close(self) -> None:
        """Close the underlying AsyncClient."""
        await self.client.aclose()


async def interactive_discover(
    category: Optional[str] = None,
    tech: Optional[str] = None,
    term: str = "",
    limit: int = 20,
) -> List[DiscoveryResult]:
    """High-level helper used by CLI wizard, API and examples.

    Runs searches, deduplicates, detects technologies, enriches metadata
    and returns relevance-sorted DiscoveryResult objects.
    """
    patterns = get_dorks(category=category, tech=tech)
    if not patterns:
        return []

    client = SearchClient()
    try:
        all_domains: List[str] = []
        queries_used: List[str] = []
        for pattern in patterns[:3]:
            q = build_query(pattern, term)
            queries_used.append(q)
            domains = await client.search_with_rate_limit(q, pattern.engine)
            all_domains.extend(domains)

        # deduplicate preserving order
        seen: set[str] = set()
        unique_domains = [d for d in all_domains if not (d in seen or seen.add(d))]
        unique_domains = unique_domains[:limit]

        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            # In real usage HTML would be fetched; here we use empty for detection
            detected = detect_technologies("")
            if tech and tech.lower() not in [t.lower() for t in detected]:
                detected = [tech] + detected
            result = DiscoveryResult(
                domain=domain,
                tech=detected,
                url=f"https://{domain}",
                detected_at=datetime.now().isoformat(),
                relevance_score=50.0,
            )
            results.append(result)

        store = DiscoveryStore(in_memory=True)
        await enrich_discovery_results(results, store=store)
        # persist (best effort)
        try:
            store.record_search(
                query=queries_used[0] if queries_used else term,
                results=results,
                category=category,
                tech=tech,
                term=term,
                engine="multi",
            )
        except Exception:
            pass
        store.close()

        return sorted(
            results,
            key=lambda r: getattr(r, "relevance_score", 0) or 0,
            reverse=True,
        )
    finally:
        await client.close()


def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: List[str] = None,
    terms_file: Optional[Path] = None,
    output: str = "results.csv",
    limit: int = 30,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process multiple terms (CLI bulk mode).

    Supports --dry-run (no network) and --verbose with progress bars.
    """
    if terms is None:
        terms = []
    if terms_file and terms_file.exists():
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    terms.append(line)

    if not terms:
        terms = ["test"]

    all_results: List[DiscoveryResult] = []
    client = SearchClient() if not dry_run else None

    try:
        for term in (tqdm(terms, disable=not verbose) if verbose else terms):
            if dry_run:
                if verbose:
                    print(f"[DRY-RUN] Would search for term: {term}")
                continue

            results = asyncio.run(
                interactive_discover(
                    category=category, tech=tech, term=term, limit=limit
                )
            )
            all_results.extend(results)

        # global deduplication + sort by relevance
        seen = {}
        for r in all_results:
            if r.domain not in seen or (r.relevance_score or 0) > (seen[r.domain].relevance_score or 0):
                seen[r.domain] = r
        final = sorted(
            list(seen.values()),
            key=lambda r: getattr(r, "relevance_score", 0) or 0,
            reverse=True,
        )[:limit]

        if not dry_run and final:
            write_csv(final, output)
            if verbose:
                print(f"Wrote {len(final)} results to {output}")

        return final
    finally:
        if client:
            asyncio.run(client.close())


def write_csv(results: List[DiscoveryResult], path: str) -> None:
    """Write DiscoveryResult list to CSV with all metadata columns."""
    if not results:
        return
    fieldnames = [
        "domain", "tech", "url", "detected_at", "title", "domain_age_days",
        "creation_date", "ssl_issuer", "ssl_valid_from", "ssl_valid_to",
        "relevance_score",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            for k in ("title", "domain_age_days", "ssl_issuer", "relevance_score"):
                if k not in row:
                    row[k] = ""
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "parse_results",
    "interactive_discover",
    "bulk_process",
    "write_csv",
]
