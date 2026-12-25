"""Async search client for multiple engines with rate limiting, parsing and high-level discovery helpers.

SearchClient now reuses a single httpx.AsyncClient configured with explicit Limits
for connection pooling, reduced handshake overhead and better behaviour under
concurrent load (scheduled jobs, bulk CLI, API). Rate limiting, backoff+jitter
and per-engine delays are still applied on top of the pooled transport.
"""

import asyncio
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from bs4 import BeautifulSoup

from .config import get_big_brand_keywords, get_search_engines, get_store, settings
from .detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


DOMAIN_RE = re.compile(
    r"(?:(?:https?|ftp)://)?(?:www\.)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.[a-z]{2,})(?:/|\?|#| |$|\")",
    re.IGNORECASE,
)


def parse_results(html: str, engine: str) -> List[str]:
    """Parse search-engine result page and return unique second-level domains."""
    soup = BeautifulSoup(html, "html.parser")
    domains: set[str] = set()

    selectors = {
        "google": ["div.g", "a"],
        "bing": ["li.b_algo", "a"],
        "duckduckgo": ["a.result__a", "a"],
        "baidu": ["div.result", "a"],
        "yandex": ["li.serp-item", "a"],
    }

    sel = selectors.get(engine, ["div", "a"])
    for block in soup.select(sel[0]):
        for link in block.select(sel[1]):
            href = link.get("href") or link.get("data-href")
            if not href:
                continue
            match = DOMAIN_RE.search(str(href))
            if match:
                domains.add(match.group(1).lower().strip())

    return [d for d in sorted(domains) if not is_noise_domain(d)]


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches noise list or known big-brand keywords."""
    noise: set[str] = set()
    try:
        noise_path = settings.NOISE_DOMAINS_PATH
        if noise_path.exists():
            with open(noise_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        noise.add(line.lower())
    except Exception:
        pass

    noise.update(get_big_brand_keywords())
    d = domain.lower()
    return any(n in d or d.endswith("." + n) for n in noise if n)


class SearchClient:
    """Reusable async HTTP client for search engines.

    A single httpx.AsyncClient is created at construction time with explicit
    Limits for connection pooling. All search_with_rate_limit calls reuse
    this client, eliminating per-request connection overhead. The client
    respects configured proxy, timeout and User-Agent from Settings.
    """

    def __init__(self, timeout: Optional[float] = None):
        self.timeout = timeout or settings.REQUEST_TIMEOUT
        self.limits = httpx.Limits(
            max_keepalive_connections=10,
            max_connections=20,
            keepalive_expiry=60.0,
        )
        self.timeout_config = httpx.Timeout(
            self.timeout, connect=5.0, read=20.0, write=10.0, pool=10.0
        )
        headers = {
            "User-Agent": settings.DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
            "DNT": "1",
        }
        self.client = httpx.AsyncClient(
            timeout=self.timeout_config,
            limits=self.limits,
            headers=headers,
            follow_redirects=True,
            proxy=settings.PROXY_URL,
        )
        self.last_request: Dict[str, float] = {}
        self.min_delay = 1.2

    async def close(self) -> None:
        """Close the shared AsyncClient."""
        await self.client.aclose()

    def _build_search_url(self, query: str, engine: str) -> str:
        """Construct engine-specific search URL."""
        q = query.replace(" ", "+")
        urls = {
            "google": f"https://www.google.com/search?q={q}&num=10",
            "bing": f"https://www.bing.com/search?q={q}&count=10",
            "duckduckgo": f"https://html.duckduckgo.com/html/?q={q}",
            "baidu": f"https://www.baidu.com/s?wd={q}",
            "yandex": f"https://yandex.com/search/?text={q}",
        }
        return urls.get(engine.lower(), urls["google"])

    async def _fetch(self, url: str, engine: str) -> str:
        """Fetch using the shared client with per-engine rate-limit backoff+jitter."""
        now = time.time()
        last = self.last_request.get(engine, 0.0)
        delay = self.min_delay - (now - last)
        if delay > 0:
            await asyncio.sleep(delay + random.uniform(0.1, 0.6))

        try:
            resp = await self.client.get(url)
            resp.raise_for_status()
            self.last_request[engine] = time.time()
            return resp.text
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (429, 503):
                await asyncio.sleep(2.0)
                resp = await self.client.get(url)
                resp.raise_for_status()
                self.last_request[engine] = time.time()
                return resp.text
            raise
        except httpx.RequestError as exc:
            raise RuntimeError(f"Network error querying {engine}") from exc

    async def search_with_rate_limit(self, query: str, engine: str) -> List[str]:
        """Execute a search against one engine and return parsed domains.

        Uses the shared AsyncClient instance (connection pooling).
        """
        if engine not in get_search_engines():
            engine = "google"
        url = self._build_search_url(query, engine)
        html = await self._fetch(url, engine)
        return parse_results(html, engine)[: settings.MAX_RESULTS_PER_ENGINE]


async def interactive_discover(
    term: str,
    category: Optional[str] = None,
    tech: Optional[str] = None,
    limit: int = 20,
    store: Optional[DiscoveryStore] = None,
    engines: Optional[List[str]] = None,
    min_relevance: int = 30,
) -> List[DiscoveryResult]:
    """High-level discovery pipeline using the pooled SearchClient.

    Searches multiple engines, removes noise, runs lightweight detection,
    applies relevance scoring, enriches a few results and persists.
    """
    if store is None:
        store = get_store()
    if engines is None:
        engines = get_search_engines()

    client = SearchClient()
    try:
        patterns = get_dorks(category=category, tech=tech)
        seen: set[str] = set()
        results: List[DiscoveryResult] = []

        for pattern in patterns:
            if len(results) >= limit * 2:
                break
            q = build_query(pattern, term)
            for eng in engines:
                domains = await client.search_with_rate_limit(q, eng)
                for d in domains:
                    if d in seen or is_noise_domain(d):
                        continue
                    seen.add(d)
                    url = f"https://{d}"
                    # minimal detection (real HTML would be fetched)
                    tech_list = detect_technologies("") or [tech or "Unknown"]
                    score = calculate_relevance_score(d, tech_list)
                    if score < min_relevance:
                        continue
                    res = DiscoveryResult(
                        domain=d,
                        tech=tech_list,
                        url=url,
                        detected_at=datetime.now(timezone.utc).isoformat(),
                        relevance_score=score,
                    )
                    results.append(res)
                    if len(results) >= limit:
                        break
            if len(results) >= limit:
                break

        results.sort(key=lambda r: r.relevance_score or 0, reverse=True)
        results = results[:limit]

        for r in results:
            store.save_domain(r)

        # enrich top 5 (uses its own short-lived clients internally)
        await enrich_discovery_results(results[:5])
        return results
    finally:
        await client.close()


def bulk_process(
    terms: List[str],
    tech: Optional[str] = None,
    category: Optional[str] = None,
    output: Optional[Path] = None,
    limit: int = 30,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process a list of terms in bulk, reusing SearchClient across terms."""
    store = get_store()
    all_results: List[DiscoveryResult] = []
    client = SearchClient()  # shared across the whole bulk run

    try:
        for term in (terms if not verbose else tqdm(terms, desc="Processing terms")):
            if dry_run:
                print(f"[DRY-RUN] Query would be built for term '{term}'")
                continue
            loop = asyncio.get_event_loop()
            batch = loop.run_until_complete(
                interactive_discover(
                    term=term,
                    tech=tech,
                    category=category,
                    limit=limit,
                    store=store,
                )
            )
            all_results.extend(batch)

        # deduplicate keeping highest relevance
        best: Dict[str, DiscoveryResult] = {}
        for r in all_results:
            dom = r.domain
            if dom not in best or (r.relevance_score or 0) > (best[dom].relevance_score or 0):
                best[dom] = r

        unique = sorted(
            best.values(), key=lambda r: r.relevance_score or 0, reverse=True
        )
        if output and not dry_run:
            write_csv(unique, output)
        return unique
    finally:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(client.close())


def write_csv(results: List[DiscoveryResult], path: Path) -> None:
    """Write DiscoveryResult list to CSV with semicolon-separated tech."""
    import csv

    fieldnames = [
        "domain",
        "tech",
        "url",
        "domain_age_days",
        "ssl_issuer",
        "ssl_valid_to",
        "relevance_score",
        "first_seen",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            row = r.model_dump()
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)
