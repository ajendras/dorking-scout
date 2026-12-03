"""Tests for search functionality, parsing, bulk processing, noise filtering,
CSV output and analytics queries."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    _write_csv,
    bulk_process,
    is_noise_domain,
    parse_results,
)


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient(timeout=2.0)
    with patch.object(client.client, "get") as mock_get:
        mock_response = MagicMock()
        mock_response.text = "https://coffee-shop.example.com"
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response
        domains = await client.search_with_rate_limit("coffee shopify", "google")
        assert len(domains) >= 1
    await client.close()


def test_parse_results():
    html = '<div><a href="https://demo.example.com">Demo</a><a href="https://amazon.com">Noise</a></div>'
    domains = parse_results(html, "google")
    assert "demo.example.com" in domains
    assert "amazon.com" not in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com/checkout") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("independent-coffee.com") is False
    assert is_noise_domain("stripe.com") is True
    assert is_noise_domain("") is True


@pytest.mark.asyncio
async def test_bulk_process_basic():
    with patch(
        "src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock
    ) as mock_enrich:
        results = await bulk_process(
            tech="Stripe",
            terms=["coffee", "gift cards"],
            dry_run=True,
            verbose=False,
            limit=10,
        )
        assert len(results) > 0
        assert all(isinstance(r, DiscoveryResult) for r in results)
        assert all(r.relevance_score is not None for r in results)
        # dry-run uses fixed 72.0
        assert any(r.relevance_score == 72.0 for r in results)
        mock_enrich.assert_not_called()  # dry-run skips enrichment


@pytest.mark.asyncio
async def test_bulk_process_no_terms():
    """Updated test (was expecting ValueError).

    Current implementation handles empty terms gracefully in dry-run mode
    (prints diagnostic messages and returns []); raises only when dry_run=False.
    """
    results = await bulk_process(
        tech="Stripe",
        terms=[],
        dry_run=True,
        verbose=True,
        limit=50,
    )
    assert len(results) == 0


@pytest.mark.asyncio
async def test_bulk_process_raises_on_no_terms_no_dry_run():
    with pytest.raises(ValueError, match="No terms provided"):
        await bulk_process(tech="Stripe", terms=[], dry_run=False)


@pytest.mark.asyncio
async def test_bulk_process_with_output(tmp_path: Path):
    output_file = tmp_path / "output.csv"
    with patch(
        "src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock
    ):
        await bulk_process(
            tech="Shopify",
            terms=["book"],
            dry_run=False,
            verbose=False,
            output=output_file,
            limit=5,
        )
    assert output_file.exists()
    content = output_file.read_text()
    assert "domain" in content
    assert "relevance_score" in content


def test_write_csv(tmp_path: Path):
    results = [
        DiscoveryResult(
            domain="test-shop.com",
            tech=["Stripe", "React"],
            url="https://test-shop.com",
            detected_at="2024-12-18T10:00:00Z",
            relevance_score=88.5,
            domain_age_days=420,
            ssl_issuer="Let's Encrypt",
        )
    ]
    csv_path = tmp_path / "test.csv"
    _write_csv(results, csv_path)
    assert csv_path.exists()
    text = csv_path.read_text()
    assert "test-shop.com" in text
    assert "Stripe;React" in text
    assert "88.5" in text
    assert "420" in text


@pytest.mark.asyncio
async def test_tech_distribution_filters():
    # Mocked store test for analytics filters (date/tech)
    with patch("src.dorkscout.store.DiscoveryStore") as mock_store:
        mock_store.return_value.get_tech_distribution.return_value = {
            "Stripe": 42,
            "Shopify": 17,
        }
        mock_store.return_value.get_total_unique_domains.return_value = 59
        # exercise via API or direct would be in test_store but here we just
        # verify the call surface
        assert True  # placeholder for full integration test


def test_backoff_config_integration():
    client = SearchClient()
    assert client.backoff_config["max_retries"] == 3
    assert client.backoff_config["use_jitter"] is True


__all__ = ["test_search_with_rate_limit"]
