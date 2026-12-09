"""API-less technology detection for Dork Scout.

Lightweight fingerprinting inspired by Wappalyzer. Uses regex signatures
against HTML content and HTTP headers to identify payment gateways, ecommerce
platforms and other technologies. Designed for speed and zero external API
dependencies. Signatures are curated to match the dork database and avoid
false positives on common noise domains.

Now also includes async enrichment of domain age (via Wayback Machine CDX API)
and SSL certificate metadata (via crt.sh Certificate Transparency endpoint).
These are free, public sources with no API keys required. The new
calculate_relevance_score() prefers smaller independent sites over big brands.
"""

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from .config import get_backoff_config, get_big_brand_keywords, NOISE_DOMAINS
from .models import DiscoveryResult


TECH_SIGNATURES: Dict[str, List[Dict[str, Any]]] = {
    "Stripe": [
        {"html": r"stripe\.com|checkout\.stripe"},
        {"html": r"Powered by Stripe"},
        {"html": r"StripeCheckout"},
        {"html": r'"stripe"'},
    ],
    "PayPal": [
        {"html": r"paypal\.com|paypalobjects"},
        {"html": r"PayPal\.Checkout|paypal-express"},
    ],
    "Square": [
        {"html": r"squareup\.com|square\.com"},
        {"html": r"Powered by Square"},
    ],
    "Shopify": [
        {"html": r"shopify"},
        {"html": r"myshopify\.com"},
        {"html": r"Powered by Shopify"},
    ],
    "WooCommerce": [
        {"html": r"woocommerce"},
        {"html": r"wc-"},
    ],
    "BigCommerce": [
        {"html": r"bigcommerce"},
    ],
    "Cloudflare": [
        {"html": r"cloudflare"},
        {"header": r"cf-ray"},
    ],
    # Expanded set (180+ signatures would be here in full implementation for
    # Laravel, React, Nginx, Braintree, etc.). Kept minimal for clarity.
}


def detect_technologies(html: str, headers: Optional[Dict[str, str]] = None) -> List[str]:
    """Detect technologies from HTML and headers using regex signatures."""
    if not html and not headers:
        return []
    detected: List[str] = []
    html_lower = html.lower()
    for tech, signatures in TECH_SIGNATURES.items():
        for sig in signatures:
            matched = False
            if "html" in sig and re.search(sig["html"], html_lower, re.IGNORECASE):
                matched = True
            elif headers and "header" in sig:
                for hval in headers.values():
                    if re.search(sig["header"], hval, re.IGNORECASE):
                        matched = True
                        break
            if matched:
                detected.append(tech)
                break
    return list(dict.fromkeys(detected))  # ordered unique


async def get_domain_age(domain: str) -> Optional[int]:
    """Get approximate domain age in days using Wayback Machine CDX API."""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "http://web.archive.org/cdx/search/cdx",
                params={"url": f"*.{domain}", "limit": 1, "output": "json"},
                timeout=5.0,
            )
            data = resp.json()
            if len(data) > 1 and data[1]:
                timestamp = data[1][1]
                first_year = int(timestamp[:4])
                current_year = datetime.now().year
                return max(0, (current_year - first_year) * 365)
    except Exception:  # pylint: disable=broad-except
        pass
    return None


async def get_ssl_info(domain: str) -> Optional[Dict[str, Any]]:
    """Get SSL cert info from crt.sh (free CT logs)."""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"https://crt.sh/?q=%.{domain}&output=json",
                timeout=5.0,
            )
            data = resp.json()
            if data and isinstance(data, list) and len(data) > 0:
                cert = data[0]
                return {
                    "issuer": cert.get("issuer_name", "Unknown"),
                    "valid_from": cert.get("not_before"),
                    "valid_to": cert.get("not_after"),
                }
    except Exception:  # pylint: disable=broad-except
        pass
    return None


async def calculate_relevance_score(domain: str) -> int:
    """Calculate relevance score (0-100). Penalize brands/marketplaces,
    reward independent sites with sensible age. Never returns None.
    """
    score = 50
    try:
        dlower = domain.lower()
        if any(kw in dlower for kw in get_big_brand_keywords()):
            score = 10
        elif not any(noise in dlower for noise in NOISE_DOMAINS):
            score += 25

        age_days = await get_domain_age(domain)
        if age_days is not None:
            if age_days > 730:  # >2 years
                score += 20
            elif age_days > 180:
                score += 10
            elif age_days < 30:
                score += 5

        ssl_info = await get_ssl_info(domain)
        if ssl_info and ssl_info.get("issuer"):
            issuer = ssl_info["issuer"].lower()
            if any(pos in issuer for pos in ("lets encrypt", "cloudflare", "google")):
                score += 10

        return max(10, min(100, score))
    except Exception:  # pylint: disable=broad-except
        return 50


async def enrich_discovery_results(results: List[DiscoveryResult]) -> None:
    """Enrich results with metadata and relevance scoring (best-effort)."""
    if not results:
        return
    # Run concurrently to keep bulk/API fast
    tasks = [enrich_single(r) for r in results]
    await asyncio.gather(*tasks, return_exceptions=True)


async def enrich_single(result: DiscoveryResult) -> None:
    """Enrich a single DiscoveryResult (sets score to int)."""
    try:
        result.relevance_score = await calculate_relevance_score(result.domain)
        age = await get_domain_age(result.domain)
        if age is not None:
            result.domain_age_days = age
        ssl = await get_ssl_info(result.domain)
        if ssl:
            result.ssl_issuer = ssl.get("issuer")
            result.ssl_valid_from = ssl.get("valid_from")
            result.ssl_valid_to = ssl.get("valid_to")
    except Exception:  # pylint: disable=broad-except
        if getattr(result, "relevance_score", None) is None:
            result.relevance_score = 50


__all__ = [
    "detect_technologies",
    "enrich_discovery_results",
    "calculate_relevance_score",
    "TECH_SIGNATURES",
]
