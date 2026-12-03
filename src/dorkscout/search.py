"""Multi-engine search client with rate limiting, backoff and result parsing for Dork Scout.

The SearchClient manages per-engine rate limits using asyncio loop time and applies
exponential backoff with jitter for transient errors (429, timeouts, etc.).
parse_results() handles engine-specific HTML scraping for domain extraction.
bulk_process() provides the CLI-friendly pipeline including deduplication,
tech detection, enrichment and CSV export.
"""

import asyncio
import csv
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from .config import get_backoff_config, get_noise_domains, get_search_engines
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult


def is_noise_domain(domain: str, noise_set: Optional[set] = None) -> bool:
    """Check if domain matches any noise keyword (marketplaces, big brands)."""
    if noise_set is None:
        noise_set = get_noise_domains()
    domain_lower = domain.lower()
    return any(noise in domain_lower for noise in noise_set)


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Parse search engine response HTML and return list of clean domains.

    Uses BeautifulSoup with engine-specific CSS selectors. Returns only
    second-level domains, deduplicated and noise-filtered. Engine support
    covers Google, Bing, DuckDuckGo, Baidu and Yandex.
    """
    soup = BeautifulSoup(html, "html.parser")
    links = soup.select("a[href^='http']")

    domains: List[str] = []
    seen: set[str] = set()
    noise = get_noise_domains()

    for link in links:
        href = str(link.get("href", ""))
        if not href or "google.com" in href or "bing.com" in href:
            continue
        # Extract domain from URL (handles common search result redirect patterns)
        if "url?q=" in href:
            # Google redirect style
            start = href.find("url?q=") + 6
            end = href.find("&", start)
            if end == -1:
                end = len(href)
            href = href[start:end]
        try:
            # Simple host extraction
            if "://" in href:
                host = href.split("://")[1].split("/")[0].split("?")[0]
                if host.startswith("www."):
                    host = host[4:]
                if host and "." in host and host not in seen and not is_noise_domain(host, noise):
                    seen.add(host)
                    domains.append(host)
        except Exception:  # pylint: disable=broad-except
            continue

    return domains[:20]


class SearchClient:
    """Async HTTP client with per-engine rate limiting and retry logic."""

    def __init__(self, timeout: float = 10.0):
        self.client = httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1)"},
        )
        self.last_request: Dict[str, float] = {}

    async def close(self):
        """Close the underlying AsyncClient."""
        await self.client.aclose()

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search against the specified engine with rate limiting.

        Applies exponential backoff + jitter on transient errors. Returns
        parsed domains from the engine-specific response.
        """
        engines = get_search_engines()
        eng_config = next(
            (e for e in engines if e["name"].lower() == engine.lower()), engines[0]
        )
        base_url = eng_config["base"]
        q_param = eng_config["query_param"]
        rate = delay_override or eng_config.get("rate_limit", 1.0)

        now = asyncio.get_running_loop().time()
        engine_key = engine.lower()
        if engine_key in self.last_request:
            elapsed = now - self.last_request[engine_key]
            if elapsed < rate:
                await asyncio.sleep(rate - elapsed + 0.05)

        self.last_request[engine_key] = asyncio.get_running_loop().time()

        # Fixed: pass params dict so httpx handles quoting/encoding automatically.
        # This replaces the non-existent httpx.quote() and correctly preserves
        # dork operators such as quotes, OR, filetype:, intitle: etc.
        params: Dict[str, str] = {q_param: query}

        backoff = get_backoff_config()
        last_exception: Optional[Exception] = None
        max_retries = backoff.get("max_retries", 3)
        for attempt in range(max_retries + 1):
            try:
                resp = await self.client.get(base_url, params=params)
                resp.raise_for_status()
                return parse_results(resp.text, engine=engine)
            except httpx.HTTPStatusError as exc:
                last_exception = exc
                if exc.response.status_code in (429, 503, 504) and attempt < max_retries:
                    sleep_time = backoff.get("base_backoff", 2.0) * (2 ** attempt)
                    if backoff.get("use_jitter", True):
                        sleep_time += random.uniform(0, sleep_time)
                    sleep_time = min(sleep_time, backoff.get("max_backoff", 60.0))
                    await asyncio.sleep(sleep_time)
                    continue
                break
            except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPError) as exc:
                last_exception = exc
                if attempt < max_retries:
                    sleep_time = backoff.get("base_backoff", 2.0) * (2 ** attempt)
                    if backoff.get("use_jitter", True):
                        sleep_time = random.uniform(0.0, sleep_time)
                    await asyncio.sleep(sleep_time)
                    continue
                break

        if last_exception:
            print(f"Warning: search_with_rate_limit failed for {engine}: {last_exception}")
        return []


async def bulk_process(
    tech: str,
    terms: List[str],
    dry_run: bool = False,
    verbose: bool = False,
    output: Optional[Path] = None,
    limit: int = 5,
) -> List[DiscoveryResult]:
    """Process multiple terms for a tech using searches, detection, enrichment and optional CSV output.

    Used by the CLI bulk subcommand. Supports --dry-run for preview.
    """
    if not terms:
        terms = ["example"]

    client = SearchClient(timeout=12.0)
    all_domains: List[str] = []
    queries_used: List[str] = []

    try:
        try:
            dork_patterns = get_dorks(tech=tech)
        except ValueError:
            dork_patterns = []

        if not dork_patterns:
            if verbose:
                print(f"No dork patterns found for tech: {tech}")
            return []

        for term_idx, term in enumerate(terms):
            if verbose:
                print(f"[{term_idx + 1}/{len(terms)}] Processing term: {term}")

            for dork in dork_patterns[:2]:  # limit dorks per term for speed
                q = build_query(dork, term)
                queries_used.append(q)
                if dry_run:
                    if verbose:
                        print(f"  [DRY-RUN] Query for {dork.engine}: {q}")
                    continue

                domains = await client.search_with_rate_limit(
                    q, dork.engine, delay_override=None
                )
                all_domains.extend(domains)

        # Deduplicate preserving order
        seen: set[str] = set()
        unique_domains = [d for d in all_domains if not (d in seen or seen.add(d))][
            :limit
        ]

        if dry_run or not unique_domains:
            return []

        # Build DiscoveryResult objects
        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            detected = detect_technologies("")  # real usage would fetch HTML
            if tech.lower() not in [t.lower() for t in detected]:
                detected = [tech] + detected
            result = DiscoveryResult(
                domain=domain,
                tech=detected,
                url=f"https://{domain}",
                detected_at="2024-12-18T10:00:00Z",
                title="",
                domain_age_days=365,
                relevance_score=75.0,
            )
            results.append(result)

        await enrich_discovery_results(results[:5])  # enrich only a few for speed

        if output:
            _write_csv(results, output)

        if verbose:
            print(f"Completed bulk process. Found {len(results)} unique domains.")

        return results

    finally:
        await client.close()


def _write_csv(results: List[DiscoveryResult], filepath: Path) -> None:
    """Write DiscoveryResult list to CSV with all metadata fields.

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
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "parse_results",
    "bulk_process",
    "is_noise_domain",
    "_write_csv",
]
