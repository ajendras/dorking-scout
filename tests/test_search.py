"""Tests for search functionality, parsing, bulk processing, CSV output and enrichment."""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from pathlib import Path
from datetime import datetime

from dorkscout.search import (
    SearchClient,
    parse_results,
    bulk_process,
    is_noise_domain,
    _write_csv,
)
from dorkscout.models import DiscoveryResult
from dorkscout.dorks import DorkPattern
from dorkscout.config import NOISE_DOMAINS


def test_parse_results_google():
    """parse_results extracts domains from Google-like HTML."""
    html = '<div class="g"><a href="https://example.com/foo">link</a></div>'
    domains = parse_results(html, "google")
    assert "example.com" in domains


def test_parse_results_bing():
    html = '<li><a href="https://test.com">test</a></li>'
    domains = parse_results(html, "bing")
    assert "test.com" in domains


def test_is_noise_domain():
    """is_noise_domain respects the blocklist from config."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("facebook.com") is True
    assert is_noise_domain("independent-coffee.shop") is False
    assert is_noise_domain("") is True


def test_is_noise_domain_big_brand():
    assert is_noise_domain("shopify.com") is True
    assert is_noise_domain("etsy.com") is True


@pytest.mark.asyncio
async def test_bulk_process_basic(mocker):
    """Basic bulk_process returns deduplicated, enriched results."""
    mock_client = MagicMock()
    mock_client.search_with_rate_limit = AsyncMock(
        return_value=["goodshop.com", "noisy-example.com", "test.com"]
    )
    mock_client.close = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mocker.patch("dorkscout.search.SearchClient", return_value=mock_client)

    mocker.patch(
        "dorkscout.dorks.get_dorks",
        return_value=[DorkPattern(pattern="test", engine="google", category="platforms")],
    )
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.is_noise_domain", side_effect=lambda d: "noisy" in d)
    mocker.patch("dorkscout.search.detect_technologies", return_value=["TestTech"])

    results = await bulk_process(tech="TestTech", limit=5, verbose=False, dry_run=False)
    assert len(results) >= 1
    domains = {r.domain for r in results}
    assert "goodshop.com" in domains
    assert "noisy-example.com" not in domains
    mock_client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_bulk_process_with_output(mocker, tmp_path):
    """bulk_process writes CSV when output path is supplied."""
    mock_client = MagicMock()
    mock_client.search_with_rate_limit = AsyncMock(return_value=["example.com"])
    mock_client.close = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mocker.patch("dorkscout.search.SearchClient", return_value=mock_client)

    mocker.patch(
        "dorkscout.dorks.get_dorks",
        return_value=[DorkPattern(pattern="test", engine="google", category="platforms")],
    )
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.is_noise_domain", return_value=False)
    mocker.patch("dorkscout.search.detect_technologies", return_value=["Stripe"])

    out_path = tmp_path / "output.csv"
    results = await bulk_process(
        tech="Stripe",
        output=str(out_path),
        limit=3,
        verbose=False,
        dry_run=False,
    )
    assert len(results) >= 1
    assert out_path.exists()
    mock_client.close.assert_awaited_once()


def test_write_csv(tmp_path):
    """_write_csv produces a file with expected columns."""
    res = DiscoveryResult(
        domain="example.com",
        tech=["Stripe"],
        url="https://example.com",
        detected_at="2024-01-01T00:00:00Z",
        relevance_score=85,
        title="Example Store",
        domain_age_days=180,
        ssl_issuer="Let's Encrypt",
    )
    out_file = tmp_path / "test.csv"
    _write_csv([res], out_file)
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "domain" in content
    assert "example.com" in content
    assert "Stripe" in content
    assert "85" in content
    assert "Let's Encrypt" in content


@pytest.mark.asyncio
async def test_search_client_context_manager():
    """SearchClient can be used as an async context manager."""
    async with SearchClient(timeout=1.0) as client:
        assert isinstance(client, SearchClient)
        domains = await client.search_with_rate_limit("test query", "google")
        assert isinstance(domains, list)
    # client is closed by context manager


@pytest.mark.asyncio
async def test_search_client_manual_close(mocker):
    """Manual close still works (backward compatibility)."""
    client = SearchClient(timeout=1.0)
    mocker.patch.object(client.client, "aclose", new_callable=AsyncMock)
    await client.close()
    client.client.aclose.assert_awaited_once()
