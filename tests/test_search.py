"""Tests for search, parsing, detection, store, CLI bulk, analytics filters, relevance and web app.

Covers all behaviours exercised by the CI job. Updated with a test for the create_web_app factory
and schedules UI partials after the import fix.
"""

import asyncio
import csv
import json
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from src.dorkscout.main import app
from src.dorkscout.models import DiscoveryResult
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
def client():
    return TestClient(app)


def test_app_factory_creates_valid_app_with_routes():
    """Verify the fixed create_web_app produces a working app with expected routes and state."""
    assert app.title == "Dork Scout"
    assert "/api/search" in [route.path for route in app.routes]
    assert "/" in [route.path for route in app.routes]
    assert "/schedules" in [route.path for route in app.routes]
    # startup events should be registered (they initialise store/scheduler)
    assert any("startup" in str(ev) for ev in app.router.on_startup)


def test_parse_results_google():
    html = '<div class="g"><a href="https://example.com/path"><h3>Example</h3></a></div>'
    results = parse_results(html, "google")
    assert "example.com" in results


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://shop.example.com">Shop</a></li>'
    results = parse_results(html, "bing")
    assert "shop.example.com" in results


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient(timeout=2.0)
    with patch.object(client, "client") as mock_client:
        mock_client.get.return_value = MagicMock(
            text=lambda: '<div class="g"><a href="https://test.com"><h3>Test</h3></a></div>'
        )
        domains = await client.search_with_rate_limit('intitle:"test"', "google")
        assert "test.com" in domains
    await client.close()


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("indiecoffee.shop") is False


def test_deduplication_in_bulk():
    results = bulk_process(
        tech="Stripe",
        terms=["coffee"],
        limit=5,
        dry_run=True,
        verbose=False,
    )
    # dry-run returns simulated unique domains
    assert len(results) > 0
    domains = {r.domain for r in results}
    assert len(domains) == len(results)  # deduplicated


@pytest.mark.asyncio
async def test_interactive_discover():
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        instance = MockClient.return_value
        instance.search_with_rate_limit = AsyncMock(return_value=["demo.site"])
        with patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock):
            results = await interactive_discover(tech="Stripe", term="coffee", limit=3)
            assert len(results) > 0
            assert isinstance(results[0], DiscoveryResult)


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            relevance_score=85,
        )
    ]
    path = tmp_path / "test.csv"
    write_csv(results, str(path))
    assert path.exists()
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        assert rows[0]["domain"] == "test.com"


def test_tech_distribution_with_filters():
    store = DiscoveryStore(":memory:")
    # insert test data
    store.record_search(
        query="test",
        results=[
            DiscoveryResult(domain="a.com", tech=["Stripe"], url="https://a.com", detected_at="2024-01-01T00:00:00Z"),
            DiscoveryResult(domain="b.com", tech=["Shopify", "Stripe"], url="https://b.com", detected_at="2024-02-01T00:00:00Z"),
        ],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
        engine="google",
    )
    dist = store.get_tech_distribution(date_from="2024-01-01", tech_filter=["Stripe"])
    assert dist.get("Stripe", 0) > 0
    total = store.get_total_unique_domains(tech_filter=["Stripe"])
    assert total == 2
    store.close()


def test_relevance_scoring():
    result = DiscoveryResult(
        domain="indieshop.com",
        tech=["Stripe"],
        url="https://indieshop.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=180,
    )
    # score is attached by enrich_discovery_results; mock the call
    with patch("src.dorkscout.detector.calculate_relevance_score", return_value=92):
        from src.dorkscout.detector import enrich_discovery_results

        asyncio.run(enrich_discovery_results([result]))
        assert result.relevance_score == 92


def test_cli_bulk_dry_run(capsys):
    # invoke via typer runner would be ideal but we test the underlying function
    results = bulk_process(
        tech="Shopify", terms=["books"], limit=5, dry_run=True, verbose=True
    )
    captured = capsys.readouterr()
    assert "Dry-run" in captured.out or len(results) > 0


@pytest.mark.asyncio
async def test_schedules_ui_partials(client):
    """Test the HTMX partials added by the fixed web factory."""
    # schedules page
    resp = client.get("/schedules")
    assert resp.status_code == 200
    assert b"Schedule" in resp.content
    # partial table
    resp = client.get("/partials/schedules-table")
    assert resp.status_code == 200
    assert b"table" in resp.content.lower() or b"job" in resp.content.lower()


def test_no_noise_in_results():
    domains = ["amazon.com", "etsy.com", "myindiesite.com"]
    clean = [d for d in domains if not is_noise_domain(d)]
    assert "myindiesite.com" in clean
    assert len(clean) == 1
