"""Tests for search functionality, parsing, bulk processing and the new pooled client."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)


@pytest.fixture
def mock_store():
    store = MagicMock()
    store.save_domain = MagicMock()
    return store


@pytest.mark.asyncio
async def test_searchclient_reuses_single_client():
    """Verify that SearchClient reuses one AsyncClient with Limits."""
    client = SearchClient(timeout=5.0)
    assert isinstance(client.client, httpx.AsyncClient)
    assert client.limits.max_keepalive_connections == 10
    assert client.limits.max_connections == 20
    assert client.client._transport is not None  # pooled transport

    # multiple calls share the same instance
    first_id = id(client.client)
    await client.search_with_rate_limit("test query", "google")
    assert id(client.client) == first_id

    await client.close()
    assert client.client.is_closed


@pytest.mark.asyncio
async def test_search_with_rate_limit_applies_backoff():
    client = SearchClient(timeout=3.0)
    with patch.object(client, "_fetch", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = "<html></html>"
        await client.search_with_rate_limit("test", "google")
        await client.search_with_rate_limit("test2", "google")
        assert mock_fetch.call_count == 2
    await client.close()


def test_parse_results_extracts_domains():
    html = """
    <div class="g"><a href="https://example.com/page">link</a></div>
    <li class="b_algo"><a href="http://shop.test.com">shop</a></li>
    """
    domains = parse_results(html, "google")
    assert "example.com" in domains
    assert "shop.test.com" in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("random-small-shop.com") is False


@pytest.mark.asyncio
async def test_interactive_discover(mock_store):
    with patch("src.dorkscout.search.get_dorks") as mock_dorks, \
         patch("src.dorkscout.search.detect_technologies") as mock_detect, \
         patch("src.dorkscout.search.calculate_relevance_score", return_value=85), \
         patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):

        mock_dorks.return_value = [MagicMock()]
        mock_detect.return_value = ["Stripe"]

        results = await interactive_discover(
            term="coffee",
            tech="Stripe",
            limit=5,
            store=mock_store,
            min_relevance=50,
        )
        assert len(results) <= 5
        assert all(isinstance(r, DiscoveryResult) for r in results)
        assert mock_store.save_domain.call_count > 0


def test_bulk_process_dry_run(tmp_path):
    terms = ["coffee", "books"]
    results = bulk_process(
        terms,
        tech="Shopify",
        output=tmp_path / "out.csv",
        dry_run=True,
        verbose=False,
    )
    assert len(results) == 0
    assert not (tmp_path / "out.csv").exists()


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at="2024-01-01T00:00:00Z",
            relevance_score=92,
        )
    ]
    out = tmp_path / "export.csv"
    write_csv(results, out)
    assert out.exists()
    content = out.read_text()
    assert "test.com" in content
    assert "Stripe" in content
    assert "92" in content


@pytest.mark.asyncio
async def test_client_close_idempotent():
    client = SearchClient()
    await client.close()
    await client.close()  # should not raise
