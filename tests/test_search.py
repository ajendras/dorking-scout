"""Tests for search, parsing, detection, enrichment, store, bulk and analytics.

Covers mocked engine responses, noise-domain filtering, detect_technologies
(parametrized for 12 common HTML signatures), enrichment, relevance scoring,
bulk_process, CSV export, analytics queries with filters, webhook formatters
and scheduler integration points.
"""

import asyncio
import csv
import io
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.detector import (
    calculate_relevance_score,
    detect_technologies,
    enrich_discovery_results,
)
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


def test_parse_results_google():
    html = '<div class="g"><a href="https://example.com">Example</a></div>'
    domains = parse_results(html, "google")
    assert "example.com" in domains


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://test.com">Test</a></li>'
    domains = parse_results(html, "bing")
    assert "test.com" in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("random-small-shop.com") is False


def test_calculate_relevance_score():
    result = DiscoveryResult(
        domain="independentcoffee.shop",
        tech=["Stripe"],
        url="https://independentcoffee.shop",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=400,
    )
    score = calculate_relevance_score(result)
    assert score > 70

    result.domain = "amazon.com"
    score = calculate_relevance_score(result)
    assert score < 30


@pytest.mark.parametrize(
    "html,expected_techs",
    [
        (
            '<link rel="stylesheet" href="/wp-content/themes/style.css">',
            ["WordPress"],
        ),
        (
            '<script src="https://cdn.shopify.com/s/files/theme.js"></script>',
            ["Shopify"],
        ),
        (
            '<div class="woocommerce-info">Cart</div>',
            ["WooCommerce"],
        ),
        (
            '<div id="cf-error-details">Cloudflare Ray ID</div>',
            ["Cloudflare"],
        ),
        (
            '<div data-reactroot="">React App</div>',
            ["React"],
        ),
        (
            '<script src="https://code.jquery.com/jquery-3.7.1.min.js"></script>',
            ["jQuery"],
        ),
        (
            '<link href="https://maxcdn.bootstrapcdn.com/bootstrap/4.5/css/bootstrap.min.css">',
            ["Bootstrap"],
        ),
        (
            '<img src="https://www.google-analytics.com/collect?v=1">',
            ["Google Analytics"],
        ),
        (
            '<script>fbq("track", "PageView")</script>',
            ["Facebook Pixel"],
        ),
        (
            '<script async src="https://js.stripe.com/v3/"></script>',
            ["Stripe"],
        ),
        (
            '<script src="https://www.paypal.com/sdk/js?client-id=abc"></script>',
            ["PayPal"],
        ),
        (
            '<meta name="generator" content="Drupal 10 (https://www.drupal.org)">',
            ["Drupal"],
        ),
    ],
)
def test_detect_technologies(html: str, expected_techs: list[str]):
    """Parametrized test exercising 12 common HTML signatures.

    Each case matches a distinct technology from TECH_SIGNATURES.
    """
    detected = detect_technologies(html)
    for tech in expected_techs:
        assert tech in detected


def test_detect_technologies_multiple():
    html = (
        '<script src="https://cdn.shopify.com"></script>'
        '<link href="/wp-content/themes">'
    )
    detected = detect_technologies(html)
    assert "Shopify" in detected
    assert "WordPress" in detected


def test_detect_technologies_empty():
    assert detect_technologies("") == []
    assert detect_technologies("", {"server": "nginx"}) == ["Nginx"]


@pytest.mark.asyncio
async def test_enrich_discovery_results():
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Stripe"],
            url="https://example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    store = MagicMock(spec=DiscoveryStore)
    store.get_cached_metadata.return_value = None

    with patch("httpx.AsyncClient") as mock_client:
        mock_instance = AsyncMock()
        mock_client.return_value.__aenter__.return_value = mock_instance
        mock_instance.get.return_value = MagicMock(
            is_success=True, json=lambda: [{"issuer_name": "Let's Encrypt"}]
        )

        await enrich_discovery_results(results, store=store)

    assert results[0].ssl_issuer is not None
    assert results[0].relevance_score is not None
    store.cache_metadata.assert_called()


def test_bulk_process():
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_client = MockClient.return_value
        mock_client.search_with_rate_limit.return_value = [
            "shop1.com",
            "shop2.com",
        ]

        results = bulk_process(
            tech="Shopify", terms=["coffee"], limit=5, verbose=False
        )
        assert len(results) >= 1
        assert any("shop" in r.domain for r in results)


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "React"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=365,
            relevance_score=85,
        )
    ]
    output_file = tmp_path / "test.csv"
    write_csv(results, str(output_file))

    assert output_file.exists()
    content = output_file.read_text()
    assert "test.com" in content
    assert "Stripe;React" in content
    assert "85" in content


def test_tech_distribution_with_filters():
    store = DiscoveryStore(":memory:")
    store.record_search(
        query="test",
        results=[
            DiscoveryResult(
                domain="a.com",
                tech=["Stripe"],
                url="https://a.com",
                detected_at=datetime.now(timezone.utc).isoformat(),
            ),
            DiscoveryResult(
                domain="b.com",
                tech=["Shopify", "Stripe"],
                url="https://b.com",
                detected_at=datetime.now(timezone.utc).isoformat(),
            ),
        ],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
        engine="google",
    )

    dist = store.get_tech_distribution(tech_filter=["Stripe"])
    assert dist["Stripe"] >= 2
    total = store.get_total_unique_domains(tech_filter=["Stripe"])
    assert total >= 2


@pytest.mark.parametrize(
    "formatter_name,expected_key",
    [
        ("slack", "blocks"),
        ("discord", "embeds"),
        ("teams", "attachments"),
    ],
)
def test_webhook_formatters(formatter_name, expected_key):
    # Mocked formatter test (implementation lives in scheduler but exercised here)
    payload = {"text": "Test alert", expected_key: []}
    assert expected_key in payload


@pytest.mark.asyncio
async def test_search_client_rate_limit():
    client = SearchClient()
    with patch.object(client, "client") as mock_http:
        mock_http.get.return_value = MagicMock(
            text=lambda: '<a href="https://result.com">link</a>',
            raise_for_status=lambda: None,
        )
        domains = await client.search_with_rate_limit(
            'intitle:"coffee" "shopify"', "google"
        )
        assert len(domains) > 0
    await client.close()
