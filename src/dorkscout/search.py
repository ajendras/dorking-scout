"""Search client and result parsing for multiple engines.

Implements async HTTP client with rate limiting, backoff, per-engine cache via the DiscoveryStore, and HTML parsing for Google, Bing, DuckDuckGo, Baidu and Yandex.

Also provides the bulk_process helper used by the CLI.
"""

import asyncio
import csv
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlparse, quote_plus

import httpx
from bs4 import BeautifulSoup

from .config import get_backoff_config, get_search_engines, NOISE_DOMAINS
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


def is_noise_domain(domain: str) -> bool:
    """Check if domain is in the noise / big brand blocklist."""
    if not domain:
        return True
    lower = domain.lower()
    return any(noise in lower for noise in NOISE_DOMAINS)


def parse_results(html: str, engine: str) -> List[str]:
    """Extract unique domains from search engine result pages.

    Supports google, bing, duckduckgo, baidu, yandex with engine-specific selectors.
    Falls back to generic link extraction.
    """
    if not html or not isinstance(html, str):
        return []
    soup = BeautifulSoup(html, "html.parser")
    links = []
    if engine == "google":
        for tag in soup.find_all("a", href=True):
            href = tag["href"]
            if "/url?q=" in href:
                href = href.split("/url?q=")[1].split("&")[0]
            if href.startswith("http") and not any(
                x in href for x in ["google.com", "webcache"]
            ):
                links.append(href)
    elif engine == "bing":
        for tag in soup.select("li.b_algo a, h2 a"):
            href = tag.get("href", "")
            if href.startswith("http") and "bing.com" not in href:
                links.append(href)
        if not links:  # fallback for minimal test HTML
            for tag in soup.find_all("a", href=True):
                href = tag.get("href", "")
                if href.startswith("http") and "microsoft" not in href.lower():
                    links.append(href)
    elif engine == "duckduckgo":
        for tag in soup.select("a.result__a, a[href^='http']"):
            href = tag.get("href", "")
            if href.startswith("http") and "duckduckgo.com" not in href:
                links.append(href)
    elif engine in ("baidu", "yandex"):
        for tag in soup.find_all("a", href=True):
            href = tag.get("href", "")
            if href.startswith("http") and not any(
                blocked in href for blocked in ["baidu.com", "yandex.ru", "yandex.com"]
            ):
                links.append(href)
    else:
        for tag in soup.find_all("a", href=True):
            href = tag.get("href", "")
            if href.startswith("http"):
                links.append(href)
    domains: List[str] = []
    seen = set()
    for link in links:
        try:
            parsed = urlparse(link)
            netloc = parsed.netloc.lower()
            if netloc.startswith("www."):
                netloc = netloc[4:]
            if netloc and netloc not in seen and not is_noise_domain(netloc):
                seen.add(netloc)
                domains.append(netloc)
        except Exception:
            continue
    return domains


class SearchClient:
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": "Mozilla/5.0 (compatible; DorkScout/0.1)"},
            follow_redirects=True,
        )
        self.store = DiscoveryStore(in_memory=True)

    async def close(self):
        """Close the underlying client. Supports manual close for backward compat."""
        if hasattr(self, "client") and self.client:
            await self.client.aclose()

    async def _get_with_backoff(self, url: str, engine: str) -> str:
        """Perform GET with exponential backoff and jitter."""
        config = get_backoff_config()
        for attempt in range(5):
            try:
                resp = await self.client.get(url)
                resp.raise_for_status()
                return resp.text
            except Exception as exc:
                if attempt == 4:
                    raise
                delay = config["base_delay"] * (config["factor"] ** attempt)
                if config.get("jitter", True):
                    delay += time.time() % 1.0
                delay = min(delay, config["max_delay"])
                await asyncio.sleep(delay)
        return ""

    async def search_with_rate_limit(
        self, query: str, engine: str, delay_override: Optional[float] = None
    ) -> List[str]:
        """Search a single engine with caching and rate limiting."""
        cache_key = f"{engine}:{query}"
        cached = self.store.get_cached_results(cache_key)
        if cached:
            return cached
        q = quote_plus(query)
        urls = {
            "google": f"https://www.google.com/search?q={q}&num=10",
            "bing": f"https://www.bing.com/search?q={q}",
            "duckduckgo": f"https://html.duckduckgo.com/html/?q={q}",
            "baidu": f"https://www.baidu.com/s?wd={q}",
            "yandex": f"https://yandex.com/search/?text={q}",
        }
        url = urls.get(engine, urls["google"])
        try:
            html = await self._get_with_backoff(url, engine)
            domains = parse_results(html, engine)
            self.store.cache_results(cache_key, domains)
            await asyncio.sleep(delay_override or 1.5)
            return domains[:15]
        except Exception:
            return []

async def bulk_process(
    tech_or_category: str,
    terms: Optional[List[str]] = None,
    output: Optional[str] = None,
    limit: int = 30,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Process multiple terms for a tech or category in bulk.

    Used by the CLI. Supports dry-run for validation.
    """
    if terms is None:
        terms = ["example"]
    client = SearchClient(timeout=15.0)
    all_results: List[DiscoveryResult] = []
    try:
        for term in terms:
            if verbose:
                print(f"Processing term: {term}")
            if dry_run:
                dresult = DiscoveryResult(
                    domain=f"simulated-{term.lower().replace(' ', '-')}.com",
                    tech=[tech_or_category],
                    url=f"https://simulated-{term.lower().replace(' ', '-')}.com",
                    detected_at=datetime.now().isoformat(),
                    relevance_score=85,
                )
                all_results.append(dresult)
                continue
            dork_patterns = get_dorks(tech=tech_or_category)
            for dork in dork_patterns[:2]:
                q = build_query(dork, term)
                domains = await client.search_with_rate_limit(q, dork.engine)
                for dom in domains[:limit]:
                    if not is_noise_domain(dom):
                        res = DiscoveryResult(
                            domain=dom,
                            tech=detect_technologies(""),
                            url=f"https://{dom}",
                            detected_at=datetime.now().isoformat(),
                        )
                        all_results.append(res)
        seen = set()
        unique = []
        for r in all_results:
            if r.domain not in seen:
                seen.add(r.domain)
                unique.append(r)
        unique = unique[:limit]
        await enrich_discovery_results(unique)
        if output and not dry_run:
            _write_csv(unique, output)
        return unique
    finally:
        await client.close()


def _write_csv(results: List[DiscoveryResult], filepath: str) -> None:
    """Write results to CSV with all metadata fields."""
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "domain",
                "tech",
                "url",
                "detected_at",
                "domain_age_days",
                "ssl_issuer",
                "relevance_score",
            ],
        )
        writer.writeheader()
        for r in results:
            row = r.model_dump()
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)
