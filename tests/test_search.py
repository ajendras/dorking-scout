"""Tests for search functionality, parsing, noise filtering, enrichment, store and CLI bulk."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import sqlite3

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "test.db"
    s = DiscoveryStore(db_path)
    yield s
    s.close()


def test_is_noise_domain():
    """Test noise domain detection (built-in + custom logic)."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("example.com") is True
    assert is_noise_domain("myindependentbookstore.com") is False


@pytest.mark.asyncio
async def test_interactive_discover_persists(store):
    results = await interactive_discover(
        tech="Shopify", term="books", limit=3, store=store
    )
    assert len(results) > 0
    assert any(r.relevance_score is not None for r in results)

    history = store.get_search_history(1)
    assert len(history) >= 1
    assert history[0]["tech"] == "Shopify"


def test_metadata_ttl_expiry(store):
    """Expired cache should not be returned."""
    domain = "expired.example.com"
    old_meta = {
        "domain_age_days": 100,
        "cached_at": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),
    }
    store.cache_metadata(domain, old_meta)

    cached = store.get_cached_metadata(domain)
    assert cached is None


@patch("src.dorkscout.search.SearchClient")
@pytest.mark.asyncio
async def test_bulk_process_dry_run(mock_client):
    mock_client.return_value.search_with_rate_limit = AsyncMock(return_value=["test.com"])
    results = bulk_process(
        tech="Shopify",
        terms=["coffee"],
        output=None,
        verbose=False,
        dry_run=True,
    )
    assert len(results) > 0
    assert any("sim-" in r.domain for r in results)


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Shopify"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            relevance_score=85,
        )
    ]
    out = tmp_path / "out.csv"
    write_csv(results, out)
    assert out.exists()
    content = out.read_text()
    assert "test.com" in content
    assert "Shopify" in content
    assert "85" in content


def test_parse_results():
    html = '<a href="https://books.com/page">link</a><a href="https://amazon.com">noise</a>'
    domains = parse_results(html)
    assert "books.com" in domains
    assert "amazon.com" not in domains


@pytest.mark.asyncio
async def test_interactive_discover_no_store():
    """Test that interactive_discover creates its own store when none provided (and closes it)."""
    with patch("src.dorkscout.search.DiscoveryStore") as mock_store_class:
        mock_store = MagicMock()
        mock_store_class.return_value = mock_store
        with patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
            await interactive_discover(tech="Stripe", term="gift", limit=2)
        mock_store.record_search.assert_called_once()
        mock_store.close.assert_called_once()


def test_store_closed_guard(store):
    """Ensure operations raise after close."""
    store.close()
    with pytest.raises(sqlite3.ProgrammingError):
        store.get_search_history(5)
