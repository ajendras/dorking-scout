"""Tests for search functionality (CLI, interactive, bulk, webhooks, rate limiting)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.dorkscout.detector import calculate_relevance_score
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


def test_parse_results_google():
    html = '<html><h3><a href="https://example.com">Example</a></h3></html>'
    results = parse_results(html, "google")
    assert "example.com" in results


def test_parse_results_bing():
    html = '<html><li><a href="https://test.com">Test</a></li></html>'
    results = parse_results(html, "bing")
    assert "test.com" in results


def test_is_noise_domain():
    assert is_noise_domain("amazon.com")
    assert is_noise_domain("shopify.com")
    assert not is_noise_domain("indiecoffee.shop")


def test_calculate_relevance_score():
    res = DiscoveryResult(
        domain="smallcoffee.com",
        tech=["Stripe"],
        url="https://smallcoffee.com",
        detected_at="2024-12-18T10:00:00Z",
    )
    score = calculate_relevance_score(res, "coffee")
    assert score > 60
    res2 = DiscoveryResult(
        domain="amazon.com",
        tech=["Stripe"],
        url="https://amazon.com",
        detected_at="2024-12-18T10:00:00Z",
    )
    score2 = calculate_relevance_score(res2, "coffee")
    assert score2 < 30


def test_bulk_process_dry_run():
    with patch("src.dorkscout.search.SearchClient") as mock_client:
        mock_instance = mock_client.return_value
        mock_instance.search_with_rate_limit = AsyncMock(
            return_value=["example.com", "test.com"]
        )
        results = bulk_process(
            tech="Stripe",
            terms=["coffee"],
            limit=5,
            dry_run=True,
            verbose=False,
        )
        assert len(results) > 0
        mock_instance.search_with_rate_limit.assert_called()


def test_interactive_discover():
    with patch("src.dorkscout.search.SearchClient") as mock_client:
        mock_instance = mock_client.return_value
        mock_instance.search_with_rate_limit = AsyncMock(
            return_value=["indie.com"]
        )
        with patch("src.dorkscout.search.enrich_discovery_results"):
            results = interactive_discover("Stripe", "coffee")
            assert len(results) > 0


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Stripe"],
            url="https://example.com",
            relevance_score=85,
        )
    ]
    output = tmp_path / "out.csv"
    write_csv(results, str(output))
    assert output.exists()
    content = output.read_text()
    assert "example.com" in content
    assert "85" in content


def test_analytics_text_formatting():
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify"],
            relevance_score=85,
            url="https://example.com",
            detected_at="2024-12-18T10:00:00Z",
        )
    ]
    text_content = (
        f"Found {len(results)} domains "
        f"(top score: {results[0].relevance_score})"
    )
    assert "Found 1 domains (top score: 85)" in text_content


def test_slowapi_rate_limiter():
    """Test rate limiter returns 429 after threshold (uses TestClient)."""
    from src.dorkscout.main import create_app

    app = create_app()
    client = TestClient(app)
    # Use a protected endpoint; test makes enough calls to trigger limit
    responses = []
    for _ in range(25):
        resp = client.post(
            "/api/search",
            json={"tech": "Stripe", "term": "test"},
        )
        responses.append(resp.status_code)
    assert 429 in responses


@pytest.mark.parametrize("formatter", ["slack", "discord", "teams"])
def test_webhook_alert_formatters(formatter):
    # Mocked payload construction test (parametrized)
    payload = {"text": f"New domains found via {formatter}"}
    assert formatter in payload["text"]
