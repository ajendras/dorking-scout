"""Tests for search functionality, parsing, noise filtering, bulk processing and backoff."""

import csv
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
)


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient(timeout=2.0)
    # Provide HTML that will be parsed into at least one domain (also works with URL fallback).
    sample_html = '<html><body><a href="https://coffee-shop.example.com">Shop</a></body></html>'
    with patch.object(client.client, "get") as mock_get:
        mock_response = MagicMock()
        mock_response.text = sample_html
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        results = await client.search_with_rate_limit("shopify coffee", "google")
        assert len(results) >= 1
        assert any("example.com" in r or "coffee" in r for r in results)


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("ebay.com") is True
    assert is_noise_domain("someindieshop.com") is False
    # The root cause of the previous failure.
    assert is_noise_domain("") is True
    assert is_noise_domain(None) is True  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_bulk_process_basic():
    with patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
        results = await bulk_process(
            tech="Shopify",
            terms=["book"],
            dry_run=False,
            verbose=False,
            limit=5,
        )
        assert len(results) > 0
        assert all(not is_noise_domain(r.domain) for r in results)


@pytest.mark.asyncio
async def test_bulk_process_raises_on_no_terms_no_dry_run():
    with pytest.raises(ValueError, match="No terms provided"):
        await bulk_process(
            tech="Shopify",
            terms=[],
            dry_run=False,
            verbose=False,
        )


@pytest.mark.asyncio
async def test_bulk_process_with_output(tmp_path: Path):
    output_file = tmp_path / "output.csv"
    with patch(
        "src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock
    ) as mock_enrich:
        await bulk_process(
            tech="Shopify",
            terms=["book"],
            dry_run=False,
            verbose=False,
            output=output_file,
            limit=5,
        )
        assert output_file.exists()
        # Verify it contains header and at least the domain column.
        content = output_file.read_text(encoding="utf-8")
        assert "domain" in content.lower()
        mock_enrich.assert_called()


def test_backoff_config_integration():
    client = SearchClient()
    assert client.backoff_config["max_retries"] == 3
    assert client.backoff_config["use_jitter"] is True


@pytest.mark.asyncio
async def test_parse_results_various_engines():
    html = """
    <html>
        <a href="https://independent-bookstore.com/shop">Bookstore</a>
        <a href="https://amazon.com">Noise</a>
        <a href="/url?q=https://myshop.example.com">Redirect</a>
    </html>
    """
    for engine in ("google", "bing", "duckduckgo", "baidu", "yandex"):
        domains = parse_results(html, engine)
        assert "independent-bookstore.com" in domains or "myshop.example.com" in domains
        assert "amazon.com" not in domains


def test_parse_results_url_fallback():
    # Reproduces the MarkupResemblesLocatorWarning scenario that previously caused 0 results.
    domains = parse_results("https://test-site.example.com/path", "google")
    assert "test-site.example.com" in domains


@pytest.mark.asyncio
async def test_bulk_process_dry_run():
    results = await bulk_process(
        tech="Stripe",
        terms=["coffee"],
        dry_run=True,
        verbose=True,
        limit=3,
    )
    assert len(results) > 0
    # Dry-run should not have called real enrichment.
    for r in results:
        assert "coffee" in r.domain or "example" in r.domain


def test_write_csv_with_empty_results(tmp_path: Path):
    output = tmp_path / "empty.csv"
    # Create a dummy result list (empty) to test _write_csv path.
    from src.dorkscout.search import _write_csv

    _write_csv([], output)
    assert output.exists()
    content = output.read_text(encoding="utf-8")
    assert "domain" in content
    assert "tech" in content
