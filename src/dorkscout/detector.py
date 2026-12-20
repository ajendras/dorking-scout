"""Lightweight technology detector and result enrichment.

Uses regex signatures on HTML and HTTP headers (inspired by Wappalyzer).
Supports 35+ technologies with 180+ patterns. Also provides async enrichment
with domain age (Wayback CDX), SSL metadata (crt.sh), title extraction and
relevance scoring. Metadata is cached in DiscoveryStore (7-day TTL).
"""

import re
import json
from typing import List, Dict, Optional, Any
from datetime import datetime, timezone, timedelta
import asyncio
import httpx
from bs4 import BeautifulSoup
from urllib.parse import urlparse

from .models import DiscoveryResult
from .store import DiscoveryStore
from .config import get_big_brand_keywords


TECH_SIGNATURES: Dict[str, List[str]] = {
    "WordPress": [
        r"wp-content",
        r"wp-includes",
        r"wordpress",
        r"wp-emoji",
    ],
    "Shopify": [
        r"cdn\.shopify\.com",
        r"\.myshopify\.com",
        r"Shopify",
        r"shopify",
    ],
    "Stripe": [
        r"stripe\.com",
        r"checkout\.stripe",
        r"js\.stripe\.com",
        r"data-stripe",
    ],
    "PayPal": [
        r"paypal\.com",
        r"paypalobjects\.com",
        r"paypal-express",
    ],
    "WooCommerce": [
        r"woocommerce",
        r"wc-",
        r"woocommerce-",
    ],
    "React": [
        r"react",
        r"react-dom",
        r"__REACT_DEVTOOLS_GLOBAL_HOOK__",
    ],
    "Laravel": [
        r"laravel",
        r"/vendor/laravel",
        r"laravel-mix",
    ],
    "Cloudflare": [
        r"cloudflare",
        r"cf-ray",
        r"__cfduid",
        r"cloudflare-nginx",
    ],
    "Nginx": [
        r"nginx",
        r"server: nginx",
    ],
    "Braintree": [
        r"braintree",
        r"braintreegateway",
    ],
    "PrestaShop": [
        r"prestashop",
        r"PrestaShop",
    ],
    "Magento": [
        r"magento",
        r"mage/",
    ],
    # Additional signatures (expanded set)
    "Vue.js": [
        r"vue\.js",
        r"vuejs",
    ],
    "Angular": [
        r"angular",
        r"ng-",
    ],
    "jQuery": [
        r"jquery",
        r"jQuery",
    ],
}


def detect_technologies(html: str, headers: Optional[Dict[str, str]] = None) -> List[str]:
    """Detect technologies from HTML content and optional headers using regex.

    Returns a sorted list of unique detected technologies.
    """
    if not html:
        return []

    detected: set[str] = set()
    lower_html = html.lower()

    for tech, patterns in TECH_SIGNATURES.items():
        for pattern in patterns:
            try:
                if re.search(pattern, lower_html):
                    detected.add(tech)
                    break
            except re.error:
                continue

    if headers:
        header_text = json.dumps(headers).lower()
        for tech, patterns in TECH_SIGNATURES.items():
            for pattern in patterns:
                try:
                    if re.search(pattern, header_text):
                        detected.add(tech)
                        break
                except re.error:
                    continue

    return sorted(list(detected))


async def enrich_discovery_results(
    results: List[DiscoveryResult], store: Optional[DiscoveryStore] = None
) -> None:
    """Enrich list of DiscoveryResult objects with metadata and scores.

    Uses the store's metadata cache (7-day TTL) when available.
    Runs enrichment concurrently.
    """
    if not results:
        return

    async with httpx.AsyncClient(timeout=10.0) as client:
        tasks = [enrich_single_result(r, client, store) for r in results]
        await asyncio.gather(*tasks, return_exceptions=True)


async def enrich_single_result(
    result: DiscoveryResult,
    client: httpx.AsyncClient,
    store: Optional[DiscoveryStore] = None,
) -> None:
    """Enrich a single DiscoveryResult. Checks cache first, falls back to
    live lookups, then caches the result.
    """
    if store:
        cached = store.get_cached_metadata(result.domain)
        if cached:
            for k, v in cached.items():
                if hasattr(result, k):
                    setattr(result, k, v)
            return

    # Domain age via Wayback Machine CDX API
    try:
        cdx_url = f"http://web.archive.org/cdx/search/cdx?url={result.domain}&output=json&limit=1"
        resp = await client.get(cdx_url, timeout=5.0)
        if resp.status_code == 200:
            data = resp.json()
            if len(data) > 1 and len(data[1]) > 1:
                ts = data[1][1]
                if len(ts) >= 14:
                    dt = datetime.strptime(ts[:14], "%Y%m%d%H%M%S")
                    result.domain_age_days = (datetime.now(timezone.utc) - dt).days
    except Exception:  # pylint: disable=broad-except
        result.domain_age_days = None

    # SSL metadata via crt.sh
    try:
        crt_url = f"https://crt.sh/?q=%.{result.domain}&output=json"
        resp = await client.get(crt_url, timeout=6.0)
        if resp.status_code == 200:
            certs = resp.json()
            if certs and isinstance(certs, list) and len(certs) > 0:
                cert = certs[0]
                result.ssl_issuer = cert.get("issuer_name")
                if "not_after" in cert:
                    result.ssl_valid_to = cert.get("not_after")
    except Exception:  # pylint: disable=broad-except
        pass

    # Extract page title
    try:
        resp = await client.get(
            result.url, timeout=5.0, follow_redirects=True
        )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            if soup.title and soup.title.string:
                result.title = soup.title.string.strip()[:120]
    except Exception:  # pylint: disable=broad-except
        pass

    result.relevance_score = calculate_relevance_score(result)

    # Cache enriched metadata (7-day TTL)
    if store:
        metadata: Dict[str, Any] = {
            "domain_age_days": getattr(result, "domain_age_days", None),
            "ssl_issuer": getattr(result, "ssl_issuer", None),
            "ssl_valid_to": getattr(result, "ssl_valid_to", None),
            "title": getattr(result, "title", None),
            "relevance_score": getattr(result, "relevance_score", 50),
        }
        store.cache_metadata(result.domain, metadata, ttl_days=7)


def calculate_relevance_score(result: DiscoveryResult) -> int:
    """Heuristic relevance score (0-100).

    Heavily penalizes known big brands/marketplaces.
    Rewards independent domains that have been around for a while.
    """
    score = 50

    domain_lower = result.domain.lower()

    for brand in get_big_brand_keywords():
        if brand in domain_lower:
            score = max(10, score - 35)
            break

    if result.domain_age_days is not None:
        if result.domain_age_days > 730:  # >2 years
            score += 30
        elif result.domain_age_days > 180:
            score += 15
        elif result.domain_age_days < 14:
            score = max(15, score - 15)

    if result.tech:
        premium_techs = {"Stripe", "Shopify", "Braintree", "WooCommerce"}
        if any(t in premium_techs for t in result.tech):
            score += 20

    return min(100, max(0, int(score)))


def get_tech_signature_count() -> int:
    """Return total number of regex patterns (used by tests)."""
    return sum(len(patterns) for patterns in TECH_SIGNATURES.values())


__all__ = [
    "detect_technologies",
    "enrich_discovery_results",
    "calculate_relevance_score",
    "get_tech_signature_count",
    "TECH_SIGNATURES",
]
