"""Tests for search parsing, client and bulk operations."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from pathlib import Path

from dorkscout.search import (
    parse_results,
    SearchClient,
    bulk_process,
    is_noise_domain,
)
from dorkscout.models import DiscoveryResult


def test_parse_results_google():
    html = '<div><a href="https://example.com/foo">Example</a></div>'
    domains = parse_results(html, "google")
    assert "example.com" in domains


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://test.com">test</a></li>'
    domains = parse_results(html, "bing")
    assert "test.com" in domains


def test_parse_results_other_engines():
    html = '<a href="https://ddgexample.com">link</a>'
    domains = parse_results(html, "duckduckgo")
    assert "ddgexample.com" in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com")
    assert is_noise_domain("facebook.com")
    assert not is_noise_domain("indiecoffee.shop")


@pytest.mark.asyncio
async def test_bulk_process_basic(mocker):
    """Basic bulk processing without output file."""
    mocker.patch.object(
        SearchClient,
        "search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["goodshop.com", "test.com"],
    )
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.detect_technologies", return_value=["Stripe"])

    results = await bulk_process("Stripe", ["coffee"], limit=5)
    assert len(results) > 0
    assert any("goodshop.com" in r.domain for r in results)


@pytest.mark.asyncio
async def test_bulk_process_with_output(mocker, tmp_path):
    """Bulk with CSV output."""
    mocker.patch.object(
        SearchClient,
        "search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["example.com"],
    )
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.detect_technologies", return_value=["Stripe"])

    output = tmp_path / "results.csv"
    results = await bulk_process(
        "Stripe",
        ["test"],
        output=str(output),
        limit=3,
    )
    assert len(results) > 0
    assert output.exists()


@pytest.mark.asyncio
async def test_search_client_manual_close(mocker):
    """Manual close still works (backward compatibility)."""
    client = SearchClient(timeout=1.0)
    mocker.patch.object(client.client, "aclose", new_callable=AsyncMock)
    await client.close()
    client.client.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_with_rate_limit_cache(mocker):
    """Test cache hit path."""
    store = mocker.Mock()
    store.get_cached_results.return_value = ["cached.com"]
    client = SearchClient(timeout=5.0)
    client.store = store
    domains = await client.search_with_rate_limit("test query", "google")
    assert domains == ["cached.com"]
    store.get_cached_results.assert_called_once()
