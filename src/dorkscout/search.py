"""Search module for Dork Scout.

Provides the async SearchClient for multi-engine dork queries with rate limiting,
HTML parsing for different search engines (Google, Bing, DuckDuckGo, Baidu,
Yandex), per-engine caching via DiscoveryStore, noise-domain filtering,
and high-level functions for bulk processing, interactive discovery and CSV export.
Consistent with all features described in README (including dry-run, verbose,
relevance scoring, enrichment, and document-hunting operator support via build_query).
"""

import asyncio
import csv
import random
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import httpx
import questionary
from bs4 import BeautifulSoup
from tqdm import tqdm

from .config import (
    BIG_BRAND_KEYWORDS,
    NOISE_BLOCKLIST_PATH,
    get_search_engines,
)
from .detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from .dorks import build_query, get_category_choices, get_dorks, get_tech_choices_for_category
from .models import DiscoveryResult
from .store import DiscoveryStore

NOISE_DOMAINS: Set[str] = set()


def _load_noise_domains() -> Set[str]:
    """Load noise domains from optional user blocklist or embedded defaults."""
    noise = {
        "google.com", "facebook.com", "youtube.com", "twitter.com", "linkedin.com",
        "amazon.com", "etsy.com", "shopify.com", "wordpress.com", "wikipedia.org",
        "microsoft.com", "apple.com", "adobe.com", "salesforce.com", "stripe.com",
        "paypal.com", "squareup.com", "braintreepayments.com", "github.com",
        "bitbucket.org", "heroku.com", "vercel.com", "netlify.com",
    }
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        noise.add(line.lower().strip())
        except Exception:
            pass
    return noise


NOISE_DOMAINS = _load_noise_domains()


def is_noise_domain(domain: str) -> bool:
    """Return True if domain is noise (blocklist or contains big-brand keyword)."""
    if not domain:
        return True
    d = domain.lower().strip()
    if d in NOISE_DOMAINS:
        return True
    for brand in BIG_BRAND_KEYWORDS:
        if brand in d:
            return True
    return False


class SearchClient:
    """Async HTTP client with rate limiting, engine-specific parsing and caching."""

    def __init__(self, timeout: float = 10.0):
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0 Safari/537.36"
            )
        }
        self.client = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
        )
        self.store = DiscoveryStore()

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Execute search on given engine, respect cache, apply noise filter."""
        cached = self.store.get_cached_results(query, engine)
        if cached is not None:
            return cached

        engines = get_search_engines()
        if engine not in engines:
            engine = "google"

        cfg = engines[engine]
        url = cfg["url"]
        params: Dict[str, Any] = cfg.get("params", {}).copy()
        if "q" in params or engine in ("google", "bing", "duckduckgo"):
            params["q"] = query
            full_url = url
        else:
            full_url = f"{url}{query.replace(' ', '+')}"

        try:
            resp = await self.client.get(full_url, params=params if params else None)
            resp.raise_for_status()
            domains = parse_results(resp.text, engine)
            domains = [d for d in domains if not is_noise_domain(d)]
            self.store.cache_results(query, engine, domains)
            delay = delay_override or random.uniform(1.5, 4.0)
            await asyncio.sleep(delay)
            return domains[:25]
        except Exception:
            return []

    async def close(self) -> None:
        """Close HTTP client and underlying store."""
        await self.client.aclose()
        self.store.close()


def parse_results(html: str, engine: str = "google") -> List[str]:
    """Extract second-level domains from search-engine result HTML.

    Supports Google, Bing, DuckDuckGo, Baidu and Yandex via engine-specific
    selectors. Falls back to generic link extraction. Returns unique SLDs
    in discovery order.
    """
    domains: List[str] = []
    soup = BeautifulSoup(html, "html.parser")

    selectors = {
        "google": ["a[href]", "div.g"],
        "bing": ["a[href]", "li.b_algo"],
        "duckduckgo": ["a[href]", "article"],
        "baidu": ["a[href]", "div.result"],
        "yandex": ["a[href]", "li.serp-item"],
    }

    links = []
    for sel in selectors.get(engine, ["a[href]"]):
        links.extend(soup.select(sel))

    for tag in links:
        href = tag.get("href") or (tag.get("data-href") if isinstance(tag, dict) else "")
        if not href or not isinstance(href, str):
            continue
        match = re.search(r"https?://([a-z0-9.-]+)", href, re.IGNORECASE)
        if not match:
            continue
        raw = match.group(1).lower().strip()
        if any(n in raw for n in ("google", "bing", "duckduckgo", "baidu", "yandex", "cache")):
            continue
        # normalise to second-level domain
        parts = raw.split(".")
        if len(parts) >= 2:
            sld = ".".join(parts[-2:])
            if sld not in domains:
                domains.append(sld)

    return domains


async def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: Optional[List[str]] = None,
    terms_file: Optional[Path] = None,
    output: str = "results.csv",
    limit: int = 50,
    verbose: bool = False,
    dry_run: bool = False,
) -> List[DiscoveryResult]:
    """Run bulk discovery for multiple terms (file or list).

    Supports --dry-run (no network, no enrichment, no CSV), --verbose (tqdm + logs),
    deduplication, relevance scoring, enrichment and CSV export. Reuses the same
    pipeline as the web API and scheduler.
    """
    if terms_file and terms_file.exists():
        if not terms:
            terms = []
        with open(terms_file, encoding="utf-8") as f:
            for line in f:
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    terms.append(cleaned)
    if not terms:
        terms = ["demo"]

    client = SearchClient()
    store = DiscoveryStore()
    all_results: List[DiscoveryResult] = []

    try:
        term_iter = tqdm(terms, disable=not verbose) if verbose else terms
        for term in term_iter:
            if verbose:
                print(f"Processing term: {term}")

            patterns = get_dorks(category=category, tech=tech)
            for dork in patterns[:3]:
                query_str = build_query(dork, term)
                if dry_run:
                    if verbose:
                        print(f"  Would query: {query_str} ({dork.engine})")
                    continue

                domains = await client.search_with_rate_limit(
                    query_str, dork.engine
                )
                for dom in domains:
                    if is_noise_domain(dom):
                        continue
                    score = calculate_relevance_score(dom, tech or "")
                    res = DiscoveryResult(
                        domain=dom,
                        tech=[tech] if tech else detect_technologies(""),
                        url=f"https://{dom}",
                        detected_at=datetime.now(timezone.utc).isoformat(),
                        relevance_score=score,
                    )
                    all_results.append(res)

        # deduplicate keeping highest relevance
        seen: Dict[str, DiscoveryResult] = {}
        for r in all_results:
            if (
                r.domain not in seen
                or (r.relevance_score or 0) > (seen[r.domain].relevance_score or 0)
            ):
                seen[r.domain] = r

        final = sorted(
            list(seen.values()),
            key=lambda x: x.relevance_score or 0,
            reverse=True,
        )[:limit]

        if not dry_run and final:
            await enrich_discovery_results(final, store=store)
            write_csv(final, output)
            store.record_search(
                query=f"bulk-{tech or category or 'unknown'}",
                results=final,
                category=category,
                tech=tech,
                term=",".join(terms[:5]),
                engine="multi",
            )
        return final
    finally:
        await client.close()
        store.close()


async def interactive_discover(
    category: Optional[str] = None,
    tech: Optional[str] = None,
    term: str = "",
    limit: int = 20,
) -> List[DiscoveryResult]:
    """Interactive wizard using questionary when arguments are missing.

    Runs full pipeline (search, deduplication, enrichment, scoring) and
    returns sorted DiscoveryResult list.
    """
    if not category and not tech:
        cat_choices = get_category_choices()
        category = await questionary.select(
            "Select category:", choices=list(cat_choices.keys())
        ).ask_async()
        if category:
            tech_choices = get_tech_choices_for_category(category)
            tech = await questionary.select(
                "Select technology:", choices=tech_choices
            ).ask_async()
        term = await questionary.text("Enter search term/niche:").ask_async() or ""

    if not term:
        term = "example"

    client = SearchClient()
    store = DiscoveryStore()
    try:
        patterns = get_dorks(category=category, tech=tech)
        all_domains: List[str] = []
        queries_used: List[str] = []
        for dork in patterns[:3]:
            q = build_query(dork, term)
            queries_used.append(q)
            domains = await client.search_with_rate_limit(q, dork.engine)
            all_domains.extend(domains)

        seen: Set[str] = set()
        unique_domains = [d for d in all_domains if not (d in seen or seen.add(d))]

        results: List[DiscoveryResult] = []
        for domain in unique_domains[:limit]:
            html = ""  # would be fetched in real interactive UI path
            detected = detect_technologies(html)
            if tech and tech.lower() not in [t.lower() for t in detected]:
                detected = [tech] + detected
            res = DiscoveryResult(
                domain=domain,
                tech=detected,
                url=f"https://{domain}",
                detected_at=datetime.now(timezone.utc).isoformat(),
                relevance_score=calculate_relevance_score(domain, tech or ""),
            )
            results.append(res)

        await enrich_discovery_results(results, store=store)
        return sorted(
            results,
            key=lambda r: r.relevance_score or 0,
            reverse=True,
        )
    finally:
        await client.close()
        store.close()


def write_csv(results: List[DiscoveryResult], filename: str = "output.csv") -> None:
    """Write enriched DiscoveryResult list to CSV with semicolon-separated tech.

    Includes all metadata columns used by the project (age, SSL, relevance, title).
    """
    if not results:
        return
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
    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in results:
            row = r.model_dump(mode="json")
            row["tech"] = ";".join(row.get("tech", []))
            for numeric in ("domain_age_days", "relevance_score"):
                if row.get(numeric) is None:
                    row[numeric] = ""
            writer.writerow(row)


__all__ = [
    "SearchClient",
    "parse_results",
    "bulk_process",
    "interactive_discover",
    "write_csv",
    "is_noise_domain",
]
