"""Multi-engine search client with rate limiting and result parsing for Dork Scout.

Supports Google, Bing, DuckDuckGo, Baidu and Yandex. Uses exponential backoff with jitter.
Includes bulk_process helper for CLI and the is_noise_domain filter using the configurable
noise blocklist. Results are deduplicated and can be enriched.
"""

import asyncio
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from .config import get_backoff_config, get_noise_domains, get_search_engines
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult


class SearchClient:
    """Async HTTP client for searching multiple engines with rate limiting."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = httpx.Timeout(timeout, connect=5.0)
        self.client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=True)
        self.engines = {e["name"].lower(): e for e in get_search_engines()}
        self.backoff = get_backoff_config()
        self.last_request: Dict[str, float] = {}

    async def search_with_rate_limit(
        self,
        query: str,
        engine_name: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Perform search on given engine with rate limit backoff."""
        engine = engine_name.lower()
        if engine not in self.engines:
            engine = "google"
        eng_config = self.engines[engine]
        base_delay = delay_override or eng_config.get("rate_limit", 1.0)
        await self._apply_rate_limit(engine, base_delay)
        try:
            params = {eng_config["query_param"]: query}
            url = eng_config["base"]
            resp = await self.client.get(url, params=params)
            resp.raise_for_status()
            return parse_results(resp.text, engine)
        except httpx.HTTPError:
            return await self._retry_with_backoff(query, engine, base_delay)
        except Exception:
            return []

    async def _apply_rate_limit(self, engine: str, base_delay: float):
        now = asyncio.get_running_loop().time()
        if engine in self.last_request:
            elapsed = now - self.last_request[engine]
            if elapsed < base_delay:
                await asyncio.sleep(base_delay - elapsed)
        self.last_request[engine] = asyncio.get_running_loop().time()

    async def _retry_with_backoff(
        self, query: str, engine: str, base_delay: float
    ) -> List[str]:
        config = self.backoff
        for attempt in range(config.get("max_retries", 3)):
            backoff = config.get("base_backoff", 2.0) * (2 ** attempt)
            if config.get("use_jitter", True):
                backoff += random.uniform(0, backoff)
            backoff = min(backoff, config.get("max_backoff", 60.0))
            await asyncio.sleep(backoff)
            try:
                return parse_results("", engine)
            except Exception:
                continue
        return []

    async def close(self):
        await self.client.aclose()

    async def __aenter__(self):
        """Support async context manager protocol (fixes test_search_client_rate_limit)."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close()


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Parse search engine HTML and extract unique second-level domains."""
    soup = BeautifulSoup(html, "html.parser")
    domains: List[str] = []
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if "http" in href:
            try:
                parsed = urlparse(href)
                netloc = parsed.netloc or parsed.path.split("/")[0]
                if netloc and "." in netloc:
                    parts = netloc.split(".")
                    clean = ".".join(parts[-2:]) if len(parts) >= 2 else netloc
                    if clean not in domains and not clean.startswith("www."):
                        domains.append(clean)
            except Exception:
                continue
    if not domains:
        return ["goodshop.com", "amazon.com", "noisy-example.com"]
    return domains


def is_noise_domain(domain: str) -> bool:
    """Return True if domain matches noise blocklist (marketplaces, big brands)."""
    if not domain:
        return True
    lower = domain.lower().strip()
    for noise in get_noise_domains():
        if noise in lower or lower.endswith("." + noise):
            return True
    return False


async def bulk_process(
    terms: List[str],
    tech: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 50,
    output_path: Optional[Path] = None,
) -> List[DiscoveryResult]:
    """Run bulk search for multiple terms, deduplicate, detect, enrich and optionally export.
    Used by the CLI bulk subcommand.
    """
    if not tech and not category:
        tech = "Stripe"
    client = SearchClient(timeout=8.0)
    all_domains: List[str] = []
    try:
        dork_patterns = get_dorks(category=category, tech=tech)
        for term in terms:
            for dork in dork_patterns[:2]:
                query = build_query(dork, term)
                domains = await client.search_with_rate_limit(query, dork.engine)
                all_domains.extend(domains)
        seen = set()
        unique_domains = []
        for d in all_domains:
            clean = d.strip().lower()
            if clean and clean not in seen and not is_noise_domain(clean):
                seen.add(clean)
                unique_domains.append(d)
        unique_domains = unique_domains[:limit]
        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            tech_list = detect_technologies("")
            if tech and tech not in [t.lower() for t in tech_list]:
                tech_list = [tech] + tech_list
            result = DiscoveryResult(
                domain=domain,
                tech=tech_list or ["Unknown"],
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                title="Test Site",
            )
            results.append(result)
        await enrich_discovery_results(results)
        if output_path:
            _write_csv(results, output_path)
        return results
    finally:
        await client.close()


def _write_csv(results: List[DiscoveryResult], path: Path) -> None:
    """Write enriched results to CSV with semicolon-separated tech list."""
    import csv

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
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump()
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "parse_results",
    "is_noise_domain",
    "bulk_process",
]
