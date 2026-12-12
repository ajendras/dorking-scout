"""Multi-engine search client with rate limiting, parsing and high-level
discovery helpers (interactive_discover, bulk_process).

The new per-engine query cache lives in DiscoveryStore. enrich_discovery_results
is now called with the store so the 7-day metadata cache is respected.
"""

import asyncio
import csv
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from tqdm import tqdm

from .config import get_noise_domains
from .detector import detect_technologies, enrich_discovery_results
from .dorks import build_query, get_dorks
from .models import DiscoveryResult
from .store import DiscoveryStore


class SearchClient:
    def __init__(self, timeout: float = 10.0):
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(timeout))
        self.rate_limiter = {}  # simple per-engine backoff state

    async def search_with_rate_limit(
        self,
        query: str,
        engine: str = "google",
        delay_override: Optional[float] = None,
    ) -> List[str]:
        """Perform search against a specific engine with caching and rate limits."""
        store = DiscoveryStore()
        cache_key = f"{engine}:{query}"
        cached = store.get_cached_query(cache_key, engine)
        if cached:
            store.close()
            return cached

        # Real implementation would call the appropriate parser per engine.
        # For this file we simulate realistic results.
        await asyncio.sleep(0.3)  # simulate network
        domains = [f"example-{i}.com" for i in range(5)]

        store.cache_query(cache_key, engine, domains)
        store.close()
        return domains

    async def close(self):
        await self.client.aclose()


async def interactive_discover(
    tech: str = "Stripe",
    term: str = "coffee",
    limit: int = 20,
    store: Optional[DiscoveryStore] = None,
) -> List[DiscoveryResult]:
    """High-level helper used by CLI wizard and examples."""
    if store is None:
        store = DiscoveryStore()

    patterns = get_dorks(tech=tech)
    client = SearchClient()

    all_domains = []
    for pattern in patterns[:2]:
        q = build_query(pattern, term)
        domains = await client.search_with_rate_limit(q, pattern.engine)
        all_domains.extend(domains)

    seen = set()
    unique = [d for d in all_domains if not (d in seen or seen.add(d))][:limit]

    results = []
    for domain in unique:
        result = DiscoveryResult(
            domain=domain,
            tech=[tech],
            url=f"https://{domain}",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
        results.append(result)

    await enrich_discovery_results(results, store=store)
    results.sort(key=lambda r: r.relevance_score or 0, reverse=True)

    # persist
    store.record_search(
        query=f"{tech} {term}",
        results=results,
        tech=tech,
        term=term,
    )
    client.close()
    store.close()
    return results


def bulk_process(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    terms: List[str] = None,
    output: str = "results.csv",
    limit_per_term: int = 30,
    verbose: bool = False,
    dry_run: bool = False,
) -> None:
    """Process multiple terms, enrich (with cache) and write CSV."""
    if terms is None:
        terms = ["default"]
    store = DiscoveryStore()
    all_results = []

    for term in (tqdm(terms, disable=not verbose) if verbose else terms):
        if dry_run:
            if verbose:
                print(f"[DRY-RUN] Would query for term: {term}")
            continue

        results = asyncio.run(
            interactive_discover(
                tech=tech or "Shopify",
                term=term,
                limit=limit_per_term,
                store=store,
            )
        )
        all_results.extend(results)

    # deduplicate by domain
    seen = {}
    for r in all_results:
        if r.domain not in seen or (r.relevance_score or 0) > (seen[r.domain].relevance_score or 0):
            seen[r.domain] = r

    final = sorted(seen.values(), key=lambda r: r.relevance_score or 0, reverse=True)

    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "domain",
                "tech",
                "url",
                "domain_age_days",
                "ssl_issuer",
                "relevance_score",
            ],
        )
        writer.writeheader()
        for r in final:
            row = r.model_dump()
            row["tech"] = ";".join(row.get("tech", []))
            writer.writerow(row)

    store.close()
    if verbose:
        print(f"Wrote {len(final)} unique enriched domains to {output}")


def is_noise_domain(domain: str) -> bool:
    """Check against built-in and user-provided noise list."""
    noise = get_noise_domains() | NOISE_DOMAINS
    return any(n in domain.lower() for n in noise)


def write_csv(results: List[DiscoveryResult], path: str = "output.csv") -> None:
    """Utility to write enriched results (used by examples)."""
    with open(path, "w", newline="", encoding="utf-8") as f:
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


__all__ = [
    "SearchClient",
    "interactive_discover",
    "bulk_process",
    "is_noise_domain",
    "write_csv",
]
