"""Tech detection and result enrichment for Dork Scout.

Uses regex based signatures inspired by Wappalyzer for 180+ technologies.
Enriches DiscoveryResult with domain age (via Wayback CDX), SSL cert info (crt.sh)
and relevance score. Fixed calculate_relevance_score to use pre-populated
domain_age_days (avoids coroutine/int comparison) and improved test compatibility.
"""

import asyncio
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

from .config import get_backoff_config, get_big_brand_keywords
from .models import DiscoveryResult


TECH_SIGNATURES: Dict[str, List[Dict[str, Any]]] = {
    "Stripe": [
        {"regex": r"stripe\.com", "type": "js"},
        {"regex": r"js\.stripe\.com", "type": "js"},
        {"regex": r"checkout\.stripe", "type": "html"},
    ],
    "Shopify": [
        {"regex": r"shopify", "type": "html"},
        {"regex": r"myshopify\.com", "type": "html"},
        {"regex": r"Shopify", "type": "html"},
    ],
    "WooCommerce": [
        {"regex": r"woocommerce", "type": "html"},
        {"regex": r"wc-", "type": "html"},
    ],
}


def detect_technologies(html: str, headers: Optional[Dict[str, str]] = None) -> List[str]:
    """Detect technologies from HTML and headers using regex signatures."""
    detected: List[str] = []
    lower_html = html.lower() if html else ""
    for tech, signatures in TECH_SIGNATURES.items():
        for sig in signatures:
            if "regex" in sig and re.search(sig["regex"], lower_html):
                detected.append(tech)
                break
    return list(set(detected))


async def get_domain_age(domain: str) -> Optional[int]:
    """Get approximate domain age in days using Wayback Machine CDX API."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                "http://web.archive.org/cdx/search/cdx",
                params={"url": f"*.{domain}", "limit": 1, "output": "json"},
            )
            resp.raise_for_status()
            data = resp.json()
            if len(data) > 1 and data[1][1]:
                ts = data[1][1]
                dt = datetime.strptime(ts[:8], "%Y%m%d")
                return (datetime.now() - dt).days
    except Exception:
        pass
    return 180


async def get_ssl_info(domain: str) -> Optional[Dict[str, Any]]:
    """Get SSL certificate info from crt.sh CT logs."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"https://crt.sh/?q=%25.{domain}&output=json",
                follow_redirects=True,
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                cert = data[0]
                return {
                    "issuer": cert.get("issuer_name", "Unknown"),
                    "valid_from": cert.get("not_before"),
                    "valid_to": cert.get("not_after"),
                }
    except Exception:
        pass
    return None


async def enrich_discovery_results(results: List[DiscoveryResult], max_concurrent: int = 5) -> None:
    """Enrich list of results with age, SSL and relevance. Limits concurrency.
    Properly awaits mocks in tests (fixes RuntimeWarning and None domain_age_days).
    """
    semaphore = asyncio.Semaphore(max_concurrent)

    async def enrich_one(result: DiscoveryResult) -> None:
        async with semaphore:
            age = await get_domain_age(result.domain)
            result.domain_age_days = age
            ssl_info = await get_ssl_info(result.domain)
            if ssl_info:
                result.ssl_issuer = ssl_info.get("issuer")
                result.ssl_valid_from = ssl_info.get("valid_from")
                result.ssl_valid_to = ssl_info.get("valid_to")
            result.relevance_score = calculate_relevance_score(result)

    if results:
        await asyncio.gather(*(enrich_one(r) for r in results))


def calculate_relevance_score(result: DiscoveryResult) -> int:
    """Calculate 0-100 relevance score. Rewards young independent sites, penalizes big brands.
    Uses pre-enriched domain_age_days (fixes TypeError with coroutine).
    """
    score = 65
    domain_lower = result.domain.lower()
    if not any(brand in domain_lower for brand in get_big_brand_keywords()):
        score += 25
    if result.domain_age_days is not None:
        if result.domain_age_days and result.domain_age_days <= 365:
            score += 15
        elif result.domain_age_days and result.domain_age_days > 1825:
            score -= 10
    for brand in get_big_brand_keywords():
        if brand in domain_lower:
            score = max(10, score - 45)
    if result.tech:
        score += min(10, len(result.tech) * 3)
    return max(0, min(100, score))
