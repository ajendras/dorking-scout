"""Search client for multi-engine dork queries with rate limiting,
result parsing, noise filtering and the new per-engine cache support
from DiscoveryStore."""

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import BIG_BRAND_KEYWORDS, get_search_engines, NOISE_DOMAINS
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches noise or big-brand lists."""
    if not domain or "." not in domain or len(domain) < 4:
        return True
    lower = domain.lower()
    return any(n in lower for n in NOISE_DOMAINS) or any(
        b in lower for b in BIG_BRAND_KEYWORDS
    )


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Extract second-level domains from search engine result pages."""
    if not html or len(html) < 100:
        return []
    soup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    selectors = {
        "google": ["a[href]"],
        "bing": ["li.b_algo a", "h2 a"],
        "duckduckgo": ["a.result__a", "a.result__url"],
        "baidu": ["a[href^='http']", "h3 a"],
        "yandex": ["a[href^='http']", ".serp-item__title a"],
    }
    for tag in soup.select(",".join(selectors.get(engine, ["a[href]"]))):
        href = tag.get("href", "") or ""
        if not href or any(
            skip in href.lower() for skip in ["google", "bing", "duckduckgo", "baidu", "yandex", "cache"]
        ):
            continue
        match = re.search(r"https?://([a-z0-9.-]+\.[a-z]{2,}(?:\.[a-z]{2,})?)", href)
        if match:
            d = match.group(1).lower()
            if d.startswith("www."):
                d = d[4:]
            if d and d not in domains and not is_noise_domain(d):
                domains.append(d)
    return domains


class SearchClient:
    """Async HTTP client with per-engine rate limiting, caching and parsing."""

    def __init__(self, timeout: float = 10.0, store: Optional[DiscoveryStore] = None):
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        self.client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        self.store = store
        self.engines: Dict[str, Any] = get_search_engines()
        self.last_query_time: Dict[str, float] = {}
        self.backoff: Dict[str, float] = {e: 1.0 for e in self.engines}

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute search with cache check, rate limiting, backoff and jitter."""
        query = query.strip()
        if not query:
            return []

        # Per-engine cache lookup (24h TTL)
        if self.store:
            cached = self.store.get_cached_result(query, engine)
            if cached is not None:
                return cached[:30]

        # Rate limiting with exponential backoff + jitter
        min_delay = delay_override or self.engines.get(engine, {}).get("delay", 2.0)
        now = asyncio.get_running_loop().time()
        if engine in self.last_query_time:
            elapsed = now - self.last_query_time[engine]
            if elapsed < min_delay:
                sleep_time = min_delay - elapsed + (self.backoff[engine] * 0.1)
                await asyncio.sleep(sleep_time)
        self.last_query_time[engine] = asyncio.get_running_loop().time()

        domains = await self._perform_search(query, engine)

        # Cache successful results
        if self.store and domains:
            self.store.cache_search_result(query, engine, domains)

        if not domains:
            self.backoff[engine] = min(self.backoff[engine] * 2, 30.0)
        else:
            self.backoff[engine] = max(self.backoff[engine] * 0.8, 1.0)

        return domains[:30]

    async def _perform_search(self, query: str, engine: str) -> List[str]:
        """Fetch results from the selected engine and parse them."""
        cfg = self.engines.get(engine, self.engines.get("google", {}))
        base_url = cfg.get("url", "https://www.google.com/search")
        headers = cfg.get(
            "headers",
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0 Safari/537.36"
                )
            },
        )
        param = "wd" if engine == "baidu" else "q"
        try:
            resp = await self.client.get(
                base_url,
                params={param: query},
                headers=headers,
            )
            resp.raise_for_status()
            return parse_results(resp.text, engine)
        except httpx.HTTPError:
            return []
        except Exception:  # pylint: disable=broad-except
            return []

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self.client.aclose()


async def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    terms_file: Optional[str] = None,
    output: str = "results.csv",
    limit: int = 50,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process multiple terms or a file; supports --dry-run and --verbose."""
    if terms is None:
        terms = []
    if terms_file:
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    terms.append(line)
    if not terms:
        terms = ["example"]

    store = DiscoveryStore()
    client = SearchClient(timeout=12.0, store=store)
    all_results: List[DiscoveryResult] = []

    progress = tqdm(terms, disable=not verbose, desc="Processing terms")
    for term in progress:
        if verbose:
            print(f"\nTerm: {term}")
        dork_patterns = get_dorks(tech=tech, category=category)
        for dork in dork_patterns[:3]:
            q = build_query(dork, term)
            if dry_run:
                print(f"  DRY-RUN {dork.engine}: {q}")
                continue
            domains = await client.search_with_rate_limit(q, dork.engine)
            for domain in domains[: limit // len(terms or [1])]:
                res = DiscoveryResult(
                    domain=domain,
                    tech=[tech] if tech else detect_technologies(""),
                    url=f"https://{domain}",
                    detected_at=datetime.now(timezone.utc).isoformat(),
                    relevance_score=75.0,
                )
                all_results.append(res)

    # Deduplicate preserving order
    seen = {}
    unique: List[DiscoveryResult] = []
    for r in all_results:
        if r.domain not in seen:
            seen[r.domain] = True
            unique.append(r)

    if not dry_run and unique:
        await enrich_discovery_results(unique)
        _write_csv(unique, output, verbose=verbose)

    await client.close()
    return unique


def _write_csv(
    results: List[DiscoveryResult], filepath: str, verbose: bool = False
) -> None:
    """Write enriched results to CSV with semicolon-separated tech."""
    import csv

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
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)
    if verbose:
        print(f"Wrote {len(results)} unique results to {filepath}")
