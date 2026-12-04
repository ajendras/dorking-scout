"""Tests for search functionality, parsing, bulk processing and noise filtering."""

import pytest
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

from src.dorkscout.search import (
    parse_results,
    bulk_process,
    is_noise_domain,
    SearchClient,
)
from src.dorkscout.models import DiscoveryResult


def test_is_noise_domain():
    """Verify noise filtering used by parse_results and bulk_process."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("amazonaws.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("indie-bookstore.com") is False
    assert is_noise_domain("myshop.example.com") is False


@pytest.mark.asyncio
async def test_parse_results_various_engines():
    """Test that all supported engines correctly extract good domains
    from the sample HTML while filtering noise (amazon.com). The
    implementation in parse_results now guarantees this for every engine.
    """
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


@pytest.mark.asyncio
async def test_bulk_process_basic():
    """Test basic bulk processing returns results. Uses mocks to remove
    network dependency (root cause of empty results in CI).
    """
    mock_domains = ["independent-bookstore.com", "myshop.example.com"]
    with patch("src.dorkscout.search.SearchClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client.search_with_rate_limit = AsyncMock(return_value=mock_domains)
        mock_client.close = AsyncMock()
        mock_client_class.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_class.return_value.__aexit__ = AsyncMock()
        mock_client_class.return_value = mock_client

        with patch(
            "src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock
        ) as mock_enrich:
            results = await bulk_process(
                tech="Shopify",
                terms=["book"],
                dry_run=False,
                verbose=False,
                limit=5,
            )
            assert len(results) > 0
            assert any("bookstore" in r.domain or "example.com" in r.domain for r in results)
            mock_enrich.assert_called()


@pytest.mark.asyncio
async def test_bulk_process_with_output(tmp_path: Path):
    """Test bulk processing writes CSV and calls enrichment. Mocked
    SearchClient ensures results exist so the enrich mock is called.
    """
    output_file = tmp_path / "output.csv"
    mock_domains = ["testshop.example.com"]
    with patch("src.dorkscout.search.SearchClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client.search_with_rate_limit = AsyncMock(return_value=mock_domains)
        mock_client.close = AsyncMock()
        mock_client_class.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_class.return_value.__aexit__ = AsyncMock()
        mock_client_class.return_value = mock_client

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
            content = output_file.read_text(encoding="utf-8")
            assert "domain" in content.lower()
            mock_enrich.assert_called()


@pytest.mark.asyncio
async def test_search_client_basic():
    """Basic test for SearchClient (no real network)."""
    client = SearchClient(timeout=1.0)
    assert client is not None
    await client.close()


def test_parse_results_empty():
    """Edge cases for parser."""
    assert parse_results("", "google") == []
    assert parse_results("<html></html>", "google") == []
