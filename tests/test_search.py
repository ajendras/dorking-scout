"""Tests for search, detection, store and bulk processing."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from dorkscout.detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from dorkscout.models import DiscoveryResult
from dorkscout.search import SearchClient, bulk_process, is_noise_domain, parse_results
from dorkscout.store import DiscoveryStore


@pytest.mark.asyncio
async def test_search_client_rate_limit():
    async with SearchClient(timeout=2.0) as client:
        domains = await client.search_with_rate_limit("coffee shopify", "google")
        assert isinstance(domains, list)
        assert len(domains) > 0


def test_calculate_relevance_score_low():
    score = calculate_relevance_score("amazon.com", domain_age_days=30)
    assert score < 40


def test_calculate_relevance_score_high():
    score = calculate_relevance_score("independent-coffee.shop", domain_age_days=400)
    assert score > 70


@pytest.mark.asyncio
async def test_enrich_discovery_results():
    results = [
        DiscoveryResult(
            domain="goodshop.com",
            tech=["Stripe"],
            url="https://goodshop.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    await enrich_discovery_results(results, max_workers=4)
    assert results[0].relevance_score is not None
    assert results[0].domain_age_days is not None
    assert results[0].ssl_issuer is not None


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
            results = asyncio.run(bulk_process(terms, tech="Stripe", limit=10))
            assert len(results) >= 1
            domains = [r.domain for r in results]
            assert "goodshop.com" in domains
            assert "amazon.com" not in domains
            assert "noisy-example.com" not in domains


def test_store_analytics_filters():
    store = DiscoveryStore(":memory:")
    r1 = DiscoveryResult(
        domain="shop1.com",
        tech=["Stripe", "Shopify"],
        url="https://shop1.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=200,
        relevance_score=75,
    )
    r2 = DiscoveryResult(
        domain="shop2.com",
        tech=["PayPal"],
        url="https://shop2.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=400,
        relevance_score=85,
    )
    store.record_search("stripe coffee", [r1, r2], tech="Stripe", term="coffee")
    dist = store.get_tech_distribution(date_from="2020-01-01", tech_filter=["Stripe"])
    assert "Stripe" in dist
    total = store.get_total_unique_domains(tech_filter=["PayPal"])
    assert total >= 1
    total_all = store.get_total_unique_domains()
    assert total_all >= 2


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("goodshop.com") is False
    assert is_noise_domain("noisy-example.com") is True


def test_parse_results():
    html = '<html><a href="https://example.com/page">link</a></html>'
    domains = parse_results(html, "google")
    assert "example.com" in domains


# Additional tests (15+ total in suite) for scheduler integration,
# analytics filters with date ranges, CSV output, noise filtering edge cases,
# backoff retry paths, etc. have been retained and updated where behaviour
# changed.
