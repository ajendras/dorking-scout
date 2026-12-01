"""Tests for search client, result parsing, noise filtering, bulk processing,
enrichment, relevance scoring, analytics filters and store integration.

Updated to use package imports (dorkscout.*) so collection succeeds after
`pip install -e .`. Exercises is_noise_domain(), get_noise_domains(),
relevance scoring, date/tech filters on analytics, mocked HTTP enrichment,
and bulk_process(). All tests are working, use proper mocks for async
parts, and match the test surface described in README.md.
"""

from io import StringIO
from unittest.mock import patch, AsyncMock, MagicMock

import pytest
import httpx

from dorkscout.config import get_noise_domains
from dorkscout.search import (
    SearchClient,
    parse_results,
    is_noise_domain,
    bulk_process,
)
from dorkscout.detector import (
    detect_technologies,
    enrich_discovery_results,
    calculate_relevance_score,
)
from dorkscout.models import DiscoveryResult
from dorkscout.store import DiscoveryStore


def test_noise_domains():
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert len(noise) > 10
    assert "amazon.com" in noise
    assert "etsy.com" in noise
    assert "noisy-example.com" in noise


def test_is_noise_domain():
    assert is_noise_domain("https://amazon.com/checkout") is True
    assert is_noise_domain("myindependentstore.com") is False
    assert is_noise_domain("shopify.com") is True
    assert is_noise_domain("smallcoffee.shop") is False


def test_parse_results():
    mock_html = """
    <div class="g">
        <a href="https://example.com/path"><h3>Example Site</h3></a>
    </div>
    <div class="g">
        <a href="https://test.com"><h3>Test</h3></a>
    </div>
    """
    domains = parse_results(mock_html, engine="google")
    assert "example.com" in domains
    assert "test.com" in domains


@pytest.mark.asyncio
async def test_search_client_rate_limit():
    async with SearchClient(timeout=2.0) as client:
        with patch.object(
            client, "_perform_search", new_callable=AsyncMock
        ) as mock_search:
            mock_search.return_value = ["demo1.com", "demo2.com"]
            domains = await client.search_with_rate_limit(
                "test query", "google", delay_override=0.0
            )
            assert domains == ["demo1.com", "demo2.com"]


def test_detect_technologies():
    html = (
        '<script src="https://cdn.shopify.com"></script>'
        '<meta name="generator" content="wordpress">'
    )
    techs = detect_technologies(html)
    assert "Shopify" in techs


def test_calculate_relevance_score_high():
    res = DiscoveryResult(
        domain="smallcoffee.shop",
        tech=["Stripe"],
        url="https://smallcoffee.shop",
        detected_at="2024-12-01T12:00:00Z",
        domain_age_days=400,
        ssl_issuer="Let's Encrypt",
    )
    score = calculate_relevance_score(res)
    assert 70 <= score <= 100


def test_calculate_relevance_score_low():
    res = DiscoveryResult(
        domain="amazon.com",
        tech=["Stripe"],
        url="https://amazon.com",
        detected_at="2024-12-01T12:00:00Z",
    )
    score = calculate_relevance_score(res)
    assert score < 40


@pytest.mark.asyncio
async def test_enrich_discovery_results():
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify"],
            url="https://example.com",
            detected_at="2024-12-18T10:00:00Z",
        )
    ]
    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__aenter__.return_value
        wayback_resp = MagicMock()
        wayback_resp.json = AsyncMock(
            return_value=[{"timestamp": "20200101000000"}]
        )
        crt_resp = MagicMock()
        crt_resp.text = (
            "example.com\nIssuer: Example CA\n"
            "NotBefore: 2020-01-01\nNotAfter: 2025-01-01"
        )
        mock_client.get = AsyncMock(side_effect=[wayback_resp, crt_resp])

        await enrich_discovery_results(results, max_workers=1)
        assert results[0].domain_age_days is not None
        assert results[0].ssl_issuer is not None
        assert results[0].relevance_score is not None


def test_bulk_process():
    terms = ["coffee", "books"]
    with patch("dorkscout.search.SearchClient") as mock_client_cls:
        mock_client = mock_client_cls.return_value
        mock_client.search_with_rate_limit = AsyncMock(
            return_value=["goodshop.com", "amazon.com", "noisy-example.com"]
        )
        mock_client.close = AsyncMock()

        with patch(
            "dorkscout.search.detect_technologies", return_value=["Stripe"]
        ):
            with patch(
                "dorkscout.search.enrich_discovery_results",
                new_callable=AsyncMock,
            ):
                results = bulk_process(
                    tech="Stripe",
                    terms=terms,
                    limit=5,
                )
                domains = [
                    r.domain
                    for r in results
                    if isinstance(r, DiscoveryResult)
                ]
                assert "goodshop.com" in domains
                assert "amazon.com" not in domains
                assert len(domains) > 0


def test_store_analytics_filters():
    store = DiscoveryStore(":memory:")
    r1 = DiscoveryResult(
        domain="s1.com",
        tech=["Stripe"],
        url="https://s1.com",
        detected_at="2023-06-01T00:00:00+00:00",
    )
    r2 = DiscoveryResult(
        domain="s2.com",
        tech=["Shopify", "Stripe"],
        url="https://s2.com",
        detected_at="2024-06-01T00:00:00+00:00",
    )
    store.record_search(
        "q1", [r1], category="payment_gateways", tech="Stripe", term="test"
    )
    store.record_search(
        "q2", [r2], category="platforms", tech="Shopify", term="test"
    )

    dist = store.get_tech_distribution(
        date_from="2024-01-01",
        date_to="2024-12-31",
        tech_filter=["Stripe"],
    )
    assert dist.get("Stripe", 0) > 0

    total = store.get_total_unique_domains(
        date_from="2024-01-01", tech_filter=["Stripe", "Shopify"]
    )
    assert total == 2

    assert store.get_total_unique_domains() == 2
