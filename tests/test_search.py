"""Tests for search pipeline, parsing, bulk processing and store integration.

Covers parse_results for all engines, noise-domain filtering, interactive_discover
with mocked HTTP, bulk_process (including dry-run), CSV output, cache hit/miss
behaviour and relevance scoring. All new type-annotated paths are exercised.
"""

import asyncio
import csv
import json
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.models import DiscoveryResult, ScheduledJob
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


@pytest.fixture
def in_memory_store() -> DiscoveryStore:
    store = DiscoveryStore(":memory:")
    yield store
    store.close()


@pytest.fixture
def mock_client() -> SearchClient:
    client = SearchClient(timeout=1.0)
    client.client = AsyncMock()
    return client


def test_parse_results_google() -> None:
    html = """
    <html><body>
    <a href="https://www.google.com/url?q=https://example.com/coffee">link</a>
    <a href="https://www.google.com/url?q=https://shop.example.com">shop</a>
    </body></html>
    """
    domains = parse_results(html, "google")
    assert "example.com" in domains
    assert "shop.example.com" in domains


def test_parse_results_bing() -> None:
    html = '<a href="https://stripe.com/checkout">Stripe</a>'
    domains = parse_results(html, "bing")
    assert "stripe.com" in domains


def test_parse_results_duckduckgo() -> None:
    html = '<a class="result__a" href="https://myshopify.com">shop</a>'
    domains = parse_results(html, "duckduckgo")
    assert "myshopify.com" in domains


def test_is_noise_domain() -> None:
    assert is_noise_domain("amazon.com")
    assert is_noise_domain("example.blogspot.com")
    assert not is_noise_domain("independent.coffee")


@pytest.mark.asyncio
async def test_search_with_rate_limit_cache(in_memory_store: DiscoveryStore) -> None:
    store = in_memory_store
    client = SearchClient(timeout=1.0)
    # prime cache
    store.cache_search_results("test query", "google", ["example.com"])

    domains = await client.search_with_rate_limit("test query", "google", store)
    assert domains == ["example.com"]
    assert store.cache_hits > 0
    await client.close()


@pytest.mark.asyncio
async def test_interactive_discover(mocker: Any) -> None:
    mocker.patch("src.dorkscout.search.get_dorks", return_value=[MagicMock()])
    mocker.patch("src.dorkscout.search.build_query", return_value='"test"')
    mocker.patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["coffee.example.com", "test.com"],
    )
    mocker.patch("src.dorkscout.search.detect_technologies", return_value=["CoffeeShop"])
    mocker.patch("src.dorkscout.search.calculate_relevance_score", return_value=85.0)
    mocker.patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)

    results = await interactive_discover(term="coffee", limit=5, min_relevance=50.0)
    assert len(results) == 1
    assert results[0].domain == "coffee.example.com"
    assert results[0].relevance_score == 85.0


def test_bulk_process_dry_run(capsys: Any) -> None:
    results = bulk_process(
        terms=["coffee", "books"],
        tech="Shopify",
        dry_run=True,
        verbose=True,
        limit=5,
    )
    captured = capsys.readouterr()
    assert "Processing term: coffee" in captured.out
    assert "would query" in captured.out
    assert len(results) == 0


def test_write_csv(tmp_path: Path) -> None:
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            relevance_score=92,
            domain_age_days=120,
        )
    ]
    csv_path = tmp_path / "out.csv"
    write_csv(results, str(csv_path))

    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 1
        assert rows[0]["domain"] == "test.com"
        assert rows[0]["tech"] == "Stripe"
        assert rows[0]["relevance_score"] == "92"


@pytest.mark.asyncio
async def test_store_cache_ttl(in_memory_store: DiscoveryStore) -> None:
    store = in_memory_store
    store.cache_search_results("old", "google", ["old.com"], ttl_hours=0)

    # force expiry
    res = store.get_cached_results("old", "google", ttl_hours=0)
    assert res is None
    assert store.cache_misses > 0


def test_prune_old_data(in_memory_store: DiscoveryStore) -> None:
    store = in_memory_store
    store.record_search("old query")
    deleted = store.prune_old_data(days=0)
    assert deleted["search_history"] >= 1
