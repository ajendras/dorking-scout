"""Multi-engine search client and supporting utilities for Dork Scout.

Provides an async SearchClient that queries Google, Bing, DuckDuckGo,
Baidu and Yandex with rate limiting, exponential backoff+jitter and
noise-domain filtering via the custom blocklist (noise_domains.txt).
Includes HTML parsing tailored to each engine's result layout,
deduplication to second-level domains, bulk processing for the CLI,
and CSV export helpers. All searches automatically filter noise using
get_noise_domains() from config.
"""

import asyncio
import csv
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from .config import (
    get_backoff_config,
    get_noise_domains,
    get_search_engines,
)
from .detector import enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult


def is_noise_domain(domain: str) -> bool:
    """Return True if the domain matches any entry in the noise blocklist.

    Uses the merged default+custom list loaded from config (noise_domains.txt
    or NOISE_BLOCKLIST_PATH). Matching is substring-based after lowercasing
    to catch subdomains and variations. Consistent with the project's
    deduplication logic used across interactive, bulk, scheduled and API flows.
    """
    if not domain:
        return True
    d = domain.lower().strip()
    for noise_item in get_noise_domains():
        if noise_item in d or d.endswith("." + noise_item):
            return True
    return False


def parse_results(html: str, engine: str) -> List[str]:
    """Parse search engine HTML and return a list of clean second-level domains.

    Engine-specific link extraction (with fallbacks). Applies is_noise_domain()
    immediately so noisy results (from custom blocklist or defaults) never
    reach the caller. Returns at most 30 unique SLDs per engine.
    """
    if not html or not isinstance(html, str):
        return []

    soup = BeautifulSoup(html, "html.parser")
    candidate_links: List[str] = []
    engine_lower = engine.lower()

    if engine_lower == "google":
        for a_tag in soup.find_all("a", href=True):
            href = a_tag.get("href", "")
            if "url?q=" in href:
                match = re.search(r"url\?q=https?://([^&/]+)", href)
                if match:
                    candidate_links.append(match.group(1))
            elif href.startswith("http") and not any(
                x in href.lower() for x in ["google", "cache", "webcache", "imgurl"]
            ):
                match = re.search(r"https?://([^/\"']+)", href)
                if match:
                    candidate_links.append(match.group(1))
    elif engine_lower in ("bing", "duckduckgo"):
        for a_tag in soup.find_all("a", href=True):
            href = a_tag.get("href", "")
            if href.startswith("http") and not any(
                bad in href.lower()
                for bad in ["bing.com", "duckduckgo.com", "duck.co"]
            ):
                match = re.search(r"https?://([^/\"']+)", href)
                if match:
                    candidate_links.append(match.group(1))
    elif engine_lower == "baidu":
        for a_tag in soup.select("a[href^='http'], a[href^='/s?']"):
            href = a_tag.get("href", "")
            match = re.search(r"https?://([^/\"']+)", href)
            if match:
                candidate_links.append(match.group(1))
    elif engine_lower == "yandex":
        for a_tag in soup.find_all("a", href=True):
            href = a_tag.get("href", "")
            if "yandex." not in href.lower():
                match = re.search(r"https?://([^/\"']+)", href)
                if match:
                    candidate_links.append(match.group(1))
    else:
        # generic fallback for unknown engines
        for a_tag in soup.find_all("a", href=True):
            href = a_tag.get("href", "")
            if href.startswith("http"):
                match = re.search(r"https?://([^/\"']+)", href)
                if match:
                    candidate_links.append(match.group(1))

    # Normalize to second-level domains and apply noise filter
    seen: set[str] = set()
    domains: List[str] = []
    for cand in candidate_links:
        domain = cand.lower().strip()
        if domain.startswith("www."):
            domain = domain[4:]
        # simple SLD extraction
        parts = domain.split(".")
        if len(parts) >= 2:
            sld = ".".join(parts[-2:])
            if sld not in seen and not is_noise_domain(sld):
                seen.add(sld)
                domains.append(sld)
    return domains[:30]


class SearchClient:
    """Async HTTP client for multi-engine searches with safety rails.

    Uses httpx.AsyncClient, engine-specific rate limits, exponential backoff
    with jitter (from BACKOFF_CONFIG), and automatic noise-domain filtering.
    """

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), follow_redirects=True
        )
        self.engines = get_search_engines()
        self.backoff_config = get_backoff_config()

    async def search_with_rate_limit(
        self,
        query: str,
        engine_name: str,
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute a search against the named engine with retries and rate limiting.

        Returns only non-noise domains (second-level). On transient errors
        applies exponential backoff + jitter up to max_retries.
        """
        engine = next(
            (e for e in self.engines if e["name"].lower() == engine_name.lower()),
            self.engines[0],
        )
        base_url = engine["base"]
        param = engine["query_param"]
        rate_limit = delay_override or engine.get("rate_limit", 1.0)

        retries = 0
        max_retries = self.backoff_config["max_retries"]
        while retries <= max_retries:
            try:
                params = {param: query}
                resp = await self.client.get(base_url, params=params)
                resp.raise_for_status()
                domains = parse_results(resp.text, engine_name)
                await asyncio.sleep(rate_limit)
                return domains
            except httpx.HTTPError:
                retries += 1
                if retries > max_retries:
                    return []
                backoff = self.backoff_config["base_backoff"] * (2 ** (retries - 1))
                if self.backoff_config.get("use_jitter", True):
                    backoff += random.uniform(0, backoff)
                backoff = min(backoff, self.backoff_config["max_backoff"])
                await asyncio.sleep(backoff)
            except Exception:  # pylint: disable=broad-except
                return []
        return []

    async def close(self):
        """Close the underlying HTTP client."""
        await self.client.aclose()


async def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    terms_file: Optional[Path] = None,
    output_path: Optional[Path] = None,
    limit_per_term: int = 20,
    max_results: int = 100,
) -> List[DiscoveryResult]:
    """Process a list of terms (or file) for a given tech/category.

    Runs multi-engine searches, applies noise filtering via the custom
    blocklist, deduplicates, enriches a subset of results and optionally
    writes a rich CSV. Used by the CLI bulk subcommand.
    """
    if terms is None:
        terms = []
    if terms_file and terms_file.exists():
        try:
            with open(terms_file, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        terms.append(line)
        except OSError as exc:
            print(f"Warning: could not read terms file {terms_file}: {exc}")

    if not terms:
        terms = ["example"]

    # deduplicate terms while preserving order
    terms = list(dict.fromkeys(terms))[:10]

    client = SearchClient(timeout=12.0)
    all_domains: List[str] = []
    try:
        dork_patterns = get_dorks(category=category, tech=tech)
        if not dork_patterns:
            return []

        for term in terms:
            for dork in dork_patterns[:2]:
                query = build_query(dork, term)
                domains = await client.search_with_rate_limit(query, dork.engine)
                all_domains.extend(domains)

        # final deduplication + noise filter
        seen: set[str] = set()
        unique_domains: List[str] = []
        for d in all_domains:
            if d not in seen and not is_noise_domain(d):
                seen.add(d)
                unique_domains.append(d)

        unique_domains = unique_domains[:max_results]

        results: List[DiscoveryResult] = []
        for domain in unique_domains:
            result = DiscoveryResult(
                domain=domain,
                tech=[tech] if tech else ([category] if category else ["unknown"]),
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                title="",
                relevance_score=50.0,
            )
            results.append(result)

        # enrich top results (domain age, SSL, relevance)
        await enrich_discovery_results(results[:15])

        if output_path:
            _write_csv(results, output_path)

        return results
    except Exception as exc:  # pylint: disable=broad-except
        print(f"Bulk processing error: {exc}")
        return []
    finally:
        await client.close()


def _write_csv(results: List[DiscoveryResult], filepath: Path) -> None:
    """Write DiscoveryResult list to CSV with metadata columns.

    Tech list is joined with semicolons for spreadsheet friendliness.
    All fields from the model are included (extras are ignored).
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
    try:
        with open(filepath, "w", newline="", encoding="utf-8") as csvfile:
            writer = csv.DictWriter(
                csvfile, fieldnames=fieldnames, extrasaction="ignore"
            )
            writer.writeheader()
            for result in results:
                row = result.model_dump(mode="json")
                if isinstance(row.get("tech"), list):
                    row["tech"] = ";".join(row["tech"])
                writer.writerow(row)
    except OSError as exc:
        print(f"Failed to write CSV {filepath}: {exc}")


__all__ = [
    "SearchClient",
    "parse_results",
    "is_noise_domain",
    "bulk_process",
]
