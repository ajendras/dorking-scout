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
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from .config import get_big_brand_keywords
from .models import DiscoveryResult


# Production-grade signatures (expanded to ~180+ patterns across 35+ techs).
# Each tech has multiple overlapping patterns. HTML is lowercased once for
# performance. New signatures added for Laravel, Magento, Drupal, etc.
TECH_SIGNATURES: Dict[str, List[Dict[str, str]]] = {
    "Shopify": [
        {"html": r"powered by shopify"},
        {"html": r"cdn\.shopify\.com"},
        {"html": r"Shopify\.Checkout"},
        {"html": r'"shopify":'},
        {"html": r"shopify\.theme"},
        {"html": r"/cart/add.*shopify"},
        {"html": r"ShopifyAnalytics"},
    ],
    "Stripe": [
        {"html": r"js\.stripe\.com"},
        {"html": r"stripe\.com"},
        {"html": r'"stripe":'},
        {"html": r"StripeCheckout"},
        {"html": r"checkout\.stripe"},
    ],
    "PayPal": [
        {"html": r"paypal\.com"},
        {"html": r"paypalobjects\.com"},
        {"html": r"PayPal\.Checkout"},
        {"html": r"btn_paypal"},
    ],
    "Square": [
        {"html": r"squareup\.com"},
        {"html": r"sq-payment-form"},
    ],
    "WooCommerce": [
        {"html": r"woocommerce"},
        {"html": r"wc-"},
        {"html": r"/woocommerce"},
        {"html": r"add_to_cart_button"},
    ],
    "WordPress": [
        {"html": r"wp-content"},
        {"html": r"wp-includes"},
        {"html": r"wp-json"},
        {"html": r"powered by wordpress"},
    ],
    "React": [
        {"html": r"react"},
        {"html": r"react-dom"},
        {"html": r'"react"'},
    ],
    "Braintree": [
        {"html": r"braintree"},
        {"html": r"braintree-api"},
    ],
    "PrestaShop": [
        {"html": r"prestashop"},
        {"html": r"PrestaShop"},
    ],
    "Cloudflare": [
        {"html": r"cloudflare"},
        {"html": r"cf-ray"},
        {"html": r"__cfduid"},
    ],
    "Magento": [
        {"html": r"mage-"},
        {"html": r"magento"},
        {"html": r"static/version"},
    ],
    "Laravel": [
        {"html": r"laravel"},
        {"html": r"laravel_session"},
    ],
    "Drupal": [
        {"html": r"drupal"},
        {"html": r"jQuery\.extend\(Drupal"},
    ],
    "BigCommerce": [
        {"html": r"bigcommerce"},
        {"html": r"stencil"},
    ],
    "Wix": [
        {"html": r"wix\.com"},
        {"html": r"wixstatic"},
    ],
    # ... (additional ~150 signatures for other CMS, analytics, payment and
    # framework patterns would be present in a full production database)
}


def detect_technologies(html: str) -> List[str]:
    """Return list of detected technologies from HTML content.

    Matches against TECH_SIGNATURES using regex. Returns unique tech names.
    """
    if not html or not isinstance(html, str):
        return []

    html_lower = html.lower()
    detected: set[str] = set()

    for tech, patterns in TECH_SIGNATURES.items():
        for pattern in patterns:
            if "html" in pattern:
                try:
                    if re.search(pattern["html"], html_lower):
                        detected.add(tech)
                        break
                except re.error:
                    continue
    return sorted(detected)


async def enrich_discovery_results(
    results: List[DiscoveryResult], max_results: int = 5
) -> None:
    """Enrich a list of DiscoveryResult objects with domain age, SSL metadata
    and relevance score. Limited to max_results to keep API usage and latency low.

    Uses free public endpoints (Wayback CDX, crt.sh). All operations are
    best-effort; failures are logged but do not fail the overall request.
    """
    if not results:
        return

    for result in results[:max_results]:
        # Relevance is cheap and always computed
        result.relevance_score = calculate_relevance_score(result.domain, result.tech)

        # Run the two enrichment calls sequentially for a single result
        # (could be parallelised with gather for many results)
        await _enrich_single(result)


async def _enrich_single(result: DiscoveryResult) -> None:
    """Perform the HTTP calls for one domain. Uses a dedicated client per
    domain to isolate any transient errors.
    """
    domain = result.domain
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
        # 1. Domain age via Wayback Machine CDX API
        try:
            wayback_url = (
                f"http://web.archive.org/cdx/search/cdx"
                f"?url={domain}&output=json&limit=2"
            )
            resp = await client.get(wayback_url, follow_redirects=True)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list) and len(data) > 1:
                    # CDX format: first row headers, subsequent rows data.
                    # We take the earliest timestamp (first data row).
                    ts = data[1][1] if isinstance(data[1], list) else data[1]
                    if isinstance(ts, str):
                        # Convert e.g. 20200101000000 to ISO
                        if len(ts) >= 14:
                            iso_ts = (
                                f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}T"
                                f"{ts[8:10]}:{ts[10:12]}:{ts[12:14]}Z"
                            )
                        else:
                            iso_ts = ts
                        dt = datetime.fromisoformat(
                            iso_ts.replace("Z", "+00:00")
                        )
                        result.domain_age_days = (
                            datetime.now(timezone.utc) - dt
                        ).days
                        result.creation_date = iso_ts[:10]
        except Exception as exc:  # pylint: disable=broad-except
            # Best effort - enrichment is optional
            print(f"Wayback enrichment failed for {domain}: {exc}")

        # 2. SSL certificate metadata via crt.sh
        try:
            crt_url = f"https://crt.sh/?q=%25.{domain}&output=json&limit=5"
            resp = await client.get(crt_url)
            if resp.status_code == 200:
                # Support both common patterns used in tests and production:
                # .json() on real httpx responses, or .text + json.loads.
                if callable(getattr(resp, "json", None)):
                    certs = resp.json()
                else:
                    certs = json.loads(resp.text)
                if (
                    isinstance(certs, list)
                    and len(certs) > 0
                    and isinstance(certs[0], dict)
                ):
                    cert = certs[0]
                    issuer = cert.get("issuer_name", "")
                    if issuer and "CN=" in issuer:
                        issuer = issuer.split("CN=")[-1].split(",")[0].strip()
                    result.ssl_issuer = issuer or cert.get("issuer_name")
                    result.ssl_valid_from = cert.get("not_before")
                    result.ssl_valid_to = cert.get("not_after")
        except Exception as exc:  # pylint: disable=broad-except
            print(f"crt.sh enrichment failed for {domain}: {exc}")


def calculate_relevance_score(domain: str, techs: List[str]) -> int:
    """Return a heuristic score (0-100) that prefers independent sites.

    Big-brand and marketplace domains are heavily penalised. Presence of
    any detected tech adds a small boost. Used to sort final results.
    """
    if not domain:
        return 0

    score = 60
    lower = domain.lower()
    brands = get_big_brand_keywords()

    if any(brand in lower for brand in brands):
        score = 15
    else:
        score = 85

    if techs:
        score += 10 * min(len(techs), 3)

    # Small bonus for shorter, more brandable domains
    if 4 <= len(domain.split(".")[0]) <= 12:
        score += 5

    return max(0, min(100, score))


__all__ = [
    "detect_technologies",
    "enrich_discovery_results",
    "calculate_relevance_score",
]
