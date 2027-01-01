"""Tests for search, store, analytics, scheduler, prune and the enhanced health endpoint."""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.dorkscout.main import create_app
from src.dorkscout.models import (
    DiscoveryResult,
    HealthResponse,
    SearchHistory,
    SearchRequest,
)
from src.dorkscout.store import DiscoveryStore


@pytest.fixture
def store():
    s = DiscoveryStore(":memory:")
    yield s
    s.close()


@pytest.fixture
def test_client():
    app = create_app()
    return TestClient(app)


def test_store_cache_stats(store):
    store.record_cache_access("google", True)
    store.record_cache_access("google", True)
    store.record_cache_access("bing", False)
    stats = store.get_cache_stats()
    assert stats["google"]["hits"] == 2
    assert stats["google"]["misses"] == 0
    assert stats["google"]["hit_rate"] == 100.0
    assert stats["bing"]["hit_rate"] == 0.0
    assert stats["overall"]["hits"] == 2
    assert "hit_rate" in stats["overall"]


def test_store_db_stats_and_prune(store):
    # add some data
    store.save_domain("example.com", ["Stripe"])
    store.record_search(
        SearchHistory(
            id="1",
            query="test",
            category=None,
            tech="Stripe",
            term="coffee",
            result_count=5,
            timestamp=datetime.now(timezone.utc),
        )
    )
    stats = store.get_db_stats()
    assert stats["total_queries"] > 5
    assert stats["tables"]["domains"] == 1
    assert stats["tables"]["search_history"] == 1
    assert "size_mb" in stats

    deleted = store.prune_old_data(days=0)  # prune everything possible
    assert deleted["search_history"] >= 0
    assert store.get_last_prune() is not None


def test_get_cached_results_updates_stats(store):
    store.cache_results("test query", "google", ["example.com"], ttl_hours=1)
    res = store.get_cached_results("test query", "google")
    assert res == ["example.com"]
    stats = store.get_cache_stats()
    assert stats["google"]["hits"] == 1


def test_health_endpoint_enhanced(test_client, store):
    # override store in app with our test instance that has stats
    with patch("src.dorkscout.config.get_store", return_value=store):
        resp = test_client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"
        assert "version" in data
        assert "cache" in data
        assert "google" in data["cache"]
        assert isinstance(data["cache"]["overall"]["hit_rate"], float)
        assert "db_stats" in data
        assert "total_queries" in data["db_stats"]
        assert "tables" in data["db_stats"]
        assert data["db_stats"]["tables"]["domains"] >= 0
        assert "last_prune" in data
        # last_prune may be null on fresh test DB
        assert isinstance(data["timestamp"], str)


@pytest.mark.parametrize(
    "engine,hit",
    [("google", True), ("bing", False), ("duckduckgo", True)],
)
def test_record_cache_access_parametrized(store, engine, hit):
    before_hits = store.cache_hits[engine]
    before_misses = store.cache_misses[engine]
    store.record_cache_access(engine, hit)
    if hit:
        assert store.cache_hits[engine] == before_hits + 1
    else:
        assert store.cache_misses[engine] == before_misses + 1


def test_prune_records_timestamp(store):
    assert store.get_last_prune() is None
    store.prune_old_data(days=90)
    assert store.get_last_prune() is not None


@patch("src.dorkscout.search.interactive_discover")
def test_search_endpoint(mock_discover, test_client):
    mock_discover.return_value = (
        [DiscoveryResult(domain="test.com", tech=["Stripe"])],
        2,
        False,
    )
    resp = test_client.post(
        "/api/search",
        json={"tech": "Stripe", "term": "coffee"},
    )
    assert resp.status_code == 200
    assert "results" in resp.json()
