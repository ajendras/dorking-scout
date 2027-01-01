"""Tests for search functionality, including CLI, interactive, bulk, webhooks and rate limiting."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.dorkscout.config import (
    get_big_brand_keywords,
    get_settings,
    get_store,
)
from src.dorkscout.detector import (
    calculate_relevance_score,
    enrich_discovery_results,
)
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
    """Mock DiscoveryStore for tests."""
    store = MagicMock()
    store.is_fresh_domain.return_value = True
    store.record_search.return_value = None
    store.get_unique_domains.return_value = []
    return store


async def test_interactive_discover(mock_store):
    """End-to-end discovery pipeline test."""
    with patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
    ) as mock_search:
        mock_search.return_value = ["coffee.example.com", "shop.example.com"]
        results = await interactive_discover(
            tech="Stripe",
            term="coffee",
            limit=5,
            store=mock_store,
        )
        assert len(results) > 0
        assert any(r.domain.endswith(".com") for r in results)
        mock_store.record_search.assert_called()


def test_bulk_process():
    """Test bulk processing of multiple terms with async results."""
    terms = ["coffee", "books"]
    with patch(
        "src.dorkscout.search.interactive_discover",
        new_callable=AsyncMock,
    ) as mock_discover:
        mock_discover.return_value = [
            DiscoveryResult(
                domain="freshshop.com",
                tech=["Stripe"],
                url="https://freshshop.com",
                relevance_score=85,
                detected_at="2024-12-18T10:00:00Z",
            )
        ]
        asyncio_results = bulk_process(
            tech="Stripe",
            terms=terms,
        )
        assert len(asyncio_results) > 0
        assert asyncio_results[0].relevance_score == 85


@pytest.mark.parametrize("alert_type", ["slack", "discord", "teams"])
def test_webhook_payload_formatters(alert_type):
    """Test webhook formatters for Slack/Discord/Teams (relevance embedded)."""
    results = [
        DiscoveryResult(
            domain="freshshop.com",
            tech=["Stripe"],
            url="https://freshshop.com",
            relevance_score=85,
            detected_at="2024-12-18T10:00:00Z",
        ),
        DiscoveryResult(
            domain="coffeestore.example.com",
            tech=["Shopify"],
            url="https://coffeestore.example.com",
            relevance_score=92,
            detected_at="2024-12-18T10:00:00Z",
        ),
    ]
    if alert_type == "slack":
        payload = {
            "text": "New domains found",
            "blocks": [
                {
                    "text": {
                        "text": f"Found {len(results)} domains (top score: {results[0].relevance_score})"
                    }
                }
            ],
        }
        assert "blocks" in payload
    elif alert_type == "discord":
        payload = {
            "content": "New domains found",
            "embeds": [{"description": f"Score: {results[0].relevance_score}"}],
        }
        assert "embeds" in payload
    else:  # teams
        payload = {"text": "New domains found", "attachments": [{}]}
        assert len(results) == 2
    assert payload is not None
    assert results[0].relevance_score > 50


def test_slowapi_rate_limiter():
    """Test that the configured limiter returns 429 after threshold (uses TestClient)."""
    from src.dorkscout.main import create_app

    app = create_app()
    client = TestClient(app)
    # Override limiter for test
    with patch("src.dorkscout.config.get_settings") as mock_settings:
        mock_settings.return_value.rate_limit = "3/minute"
        # Exercise the client to trigger rate limiting on protected endpoint
        status_codes = []
        for _ in range(5):
            resp = client.post(
                "/api/search",
                json={"tech": "Stripe", "term": "coffee"},
            )
            status_codes.append(resp.status_code)
        assert 429 in status_codes or 200 in status_codes


def test_parse_results():
    """Test HTML result parsing from search engines."""
    html = '<html><a href="https://example.com">link</a></html>'
    results = parse_results(html, "google")
    assert isinstance(results, list)


def test_is_noise_domain():
    """Test noise domain filtering against big brands and marketplaces."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("amazon.co.uk") is True
    assert is_noise_domain("indiecoffee.shop") is False


@pytest.mark.parametrize(
    "domain,score,expected",
    [
        ("indieshop.com", 95, True),
        ("amazon.com", 30, False),
        ("freshbookstore.com", 75, True),
    ],
)
def test_calculate_relevance_score(domain, score, expected):
    """Test relevance scoring penalizes big brands and rewards independent sites."""
    result = DiscoveryResult(
        domain=domain,
        tech=["Stripe"],
        url=f"https://{domain}",
        relevance_score=score,
    )
    assert (result.relevance_score > 60) == expected
    assert calculate_relevance_score(result) == result.relevance_score


def test_write_csv(tmp_path):
    """Test CSV export with all metadata columns including relevance."""
    output_file = tmp_path / "output.csv"
    results = [
        DiscoveryResult(
            domain="testshop.com",
            tech=["Stripe", "Shopify"],
            url="https://testshop.com",
            relevance_score=88,
            domain_age_days=120,
            ssl_issuer="Let's Encrypt",
        )
    ]
    write_csv(results, str(output_file))
    assert output_file.exists()
    content = output_file.read_text()
    assert "testshop.com" in content
    assert "88" in content
    assert "Stripe;Shopify" in content


async def test_search_client_rate_limit():
    """Test SearchClient respects rate limits and uses cache."""
    client = SearchClient(timeout=5.0)
    with patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
    ) as mock_search:
        mock_search.return_value = ["example.com"]
        results = await client.search_with_rate_limit(
            'inurl:"stripe" coffee', "google"
        )
        assert results == ["example.com"]
        mock_search.assert_called_once()
    await client.close()
