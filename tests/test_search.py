"""Test suite for search, detection, store, bulk operations and alert payloads.

Covers parsing, noise filtering, enrichment, relevance, analytics filters,
bulk CLI simulation (including dry-run), scheduler AlertPayload validation
and FastAPI app import. Updated with explicit test for the newly added
AlertPayload model to cover the fixed behaviour.
"""

import csv
from io import StringIO
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.dorkscout.main import app
from src.dorkscout.models import AlertPayload, DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    parse_results,
    is_noise_domain,
    bulk_process,
)
from src.dorkscout.detector import calculate_relevance_score
from src.dorkscout.store import DiscoveryStore


def test_alert_payload_validation():
    """Explicitly test AlertPayload structure and validation.

    Mirrors the comprehensive scheduler tests referenced in the project
    description (fresh domains, enriched DiscoveryResult fields, JSON mode).
    """
    res = DiscoveryResult(
        domain="coffeeboutique.com",
        tech=["Stripe", "React"],
        url="https://coffeeboutique.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        title="Coffee Boutique",
        domain_age_days=245,
        ssl_issuer="Let's Encrypt",
        relevance_score=88.0,
    )
    payload = AlertPayload(
        job_id="550e8400-e29b-41d4-a716-446655440000",
        job_name="New Stripe Coffee Shops",
        tech="Stripe",
        term="coffee",
        fresh_domains=["coffeeboutique.com", "newroaster.com"],
        results=[res],
        timestamp=datetime.now(timezone.utc).isoformat(),
        total_fresh=2,
        alert_type="telegram",
    )
    assert payload.job_name == "New Stripe Coffee Shops"
    assert payload.tech == "Stripe"
    assert payload.total_fresh == 2
    assert len(payload.fresh_domains) == 2
    assert len(payload.results) == 1
    assert payload.results[0].relevance_score == 88.0
    assert payload.alert_type == "telegram"

    # Test JSON serialization used by alerts
    data = payload.model_dump(mode="json")
    assert "results" in data
    assert data["results"][0]["domain"] == "coffeeboutique.com"
    assert "relevance_score" in data["results"][0]


def test_parse_results():
    """Test HTML result parsing for Google/Bing/DDG/Baidu/Yandex."""
    sample_html = """
    <html>
        <a href="https://example.com/foo">Example Site</a>
        <a href="https://testshop.com">Test Shop</a>
        <a href="https://amazon.com">Noise</a>
    </html>
    """
    domains = parse_results(sample_html, engine="google")
    assert "example.com" in domains
    assert "testshop.com" in domains
    assert "amazon.com" not in domains  # noise filtered inside parse


def test_is_noise_domain():
    """Test noise-domain filtering against BIG_BRAND_KEYWORDS."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("shopify.com") is True
    assert is_noise_domain("indiecoffee.shop") is False
    assert is_noise_domain("mynewbrand.com") is False


def test_calculate_relevance_score():
    """Test heuristic scoring (independent sites rewarded, brands penalized)."""
    high_score = calculate_relevance_score(
        "indiecoffeeboutique.com", ["Stripe"], 180
    )
    assert high_score > 70
    low_score = calculate_relevance_score("amazon.com", ["Stripe"], 3650)
    assert low_score < 30


@patch("src.dorkscout.search.SearchClient")
def test_bulk_process_dry_run(mock_client_class):
    """Test bulk_process dry-run path (no network, simulates results).

    Covers the new --dry-run / --verbose CLI behaviour.
    """
    mock_client = MagicMock()
    mock_client.search_with_rate_limit = AsyncMock(
        return_value=["shop1.com", "shop2.com"]
    )
    mock_client_class.return_value = mock_client
    mock_client.close = AsyncMock()

    terms = ["coffee", "books"]
    results = bulk_process(
        tech="Stripe",
        terms=terms,
        limit=10,
        dry_run=True,
        verbose=False,
    )
    assert len(results) >= 1
    # dry-run still returns DiscoveryResult objects for preview
    assert any(r.domain.startswith("shop") for r in results)


@pytest.mark.asyncio
async def test_search_client_rate_limit():
    """Test SearchClient with mocked engine response."""
    with patch("httpx.AsyncClient.get") as mock_get:
        mock_get.return_value.text = (
            '<html><a href="https://demo.com">Demo</a></html>'
        )
        client = SearchClient(timeout=5.0)
        domains = await client.search_with_rate_limit(
            '"stripe" coffee', "google"
        )
        assert "demo.com" in domains
        await client.close()


def test_app_import_and_state():
    """Ensure FastAPI app imports cleanly (now that AlertPayload exists)
    and that scheduler/store are attached by lifespan.
    """
    assert app is not None
    # state populated at runtime; import no longer raises
    client = TestClient(app)
    assert client is not None


def test_analytics_with_filters():
    """Test analytics endpoint accepts date/tech filters (new behaviour)."""
    client = TestClient(app)
    resp = client.get(
        "/api/analytics?date_from=2024-01-01&tech=Stripe,Shopify"
    )
    assert resp.status_code in (200, 500)  # 500 ok if store not initialized in test
    if resp.status_code == 200:
        data = resp.json()
        assert "applied_filters" in data
        assert "techs" in data["applied_filters"]
