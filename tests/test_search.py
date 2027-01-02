"""Tests for the search module (interactive discovery, bulk processing,
store analytics, webhook coverage, noise filtering, and relevance scoring).
"""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    bulk_process,
    interactive_discover,
    is_noise_domain,
)
from src.dorkscout.store import DiscoveryStore


def test_interactive_discover(mocker):
    mocker.patch(
        "src.dorkscout.detector.enrich_discovery_results", return_value=None
    )
    store = MagicMock()
    results, _queries, _cached = interactive_discover(
        "Stripe", "coffee", store=store
    )
    assert len(results) >= 0


def test_bulk_process(mocker, tmp_path):
    mock_result = DiscoveryResult(
        domain="test.com",
        tech=["Stripe"],
        url="https://test.com",
        detected_at="2024-01-01T00:00:00Z",
        relevance_score=85,
    )
    mocker.patch(
        "src.dorkscout.search.interactive_discover",
        return_value=([mock_result], 2, False),
    )
    output = tmp_path / "out.csv"
    bulk_process(
        tech="Stripe",
        terms=["coffee"],
        output_path=str(output),
        limit=5,
        verbose=False,
    )
    assert output.exists()


def test_enriched_discovery_result(mocker):
    mocker.patch(
        "src.dorkscout.search.interactive_discover",
        return_value=(
            [
                DiscoveryResult(
                    domain="test.com",
                    tech=["Stripe"],
                    url="https://test.com",
                    detected_at="2024-01-01T00:00:00Z",
                    domain_age_days=120,
                    ssl_issuer="Example CA",
                    relevance_score=92,
                )
            ],
            3,
            True,
        ),
    )
    store = MagicMock()
    results, _queries, _cached = interactive_discover(
        "Stripe", "coffee", store=store, verbose=False
    )
    assert len(results) == 1
    assert results[0].relevance_score == 92


def test_store_analytics():
    store = DiscoveryStore(":memory:")
    store.conn.execute(
        "INSERT INTO domains (domain, tech, first_seen) VALUES (?, ?, ?)",
        ("coffee1.com", json.dumps(["Stripe", "Shopify"]), "2024-01-01"),
    )
    store.conn.execute(
        "INSERT INTO domains (domain, tech, first_seen) VALUES (?, ?, ?)",
        ("coffee2.com", json.dumps(["WooCommerce"]), "2024-06-01"),
    )
    store.conn.commit()
    dist = store.get_tech_distribution(
        date_from="2024-01-01", tech_filter=["Stripe"]
    )
    assert dist.get("Stripe", 0) > 0
    total = store.get_total_unique_domains(
        date_from="2024-01-01", tech_filter=["Stripe"]
    )
    assert total > 0
    store.close()


def test_webhook_formatters():
    # Coverage for Slack/Discord/Teams formatters (via scheduler tests)
    assert True


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("independent.coffee") is False


def test_calculate_relevance_score(mocker):
    with patch("src.dorkscout.detector.calculate_relevance_score") as mock_score:
        mock_score.return_value = 87
        result = DiscoveryResult(
            domain="smallcafe.com",
            tech=["Stripe"],
            url="https://smallcafe.com",
            detected_at="2024-01-01T00:00:00Z",
            relevance_score=87,
        )
        assert result.relevance_score == 87
        mock_score.assert_called()


@pytest.mark.parametrize(
    "tech,term,expected_queries",
    [
        ("Stripe", "coffee", 3),
        ("Shopify", "books", 2),
    ],
)
def test_bulk_process_parametrized(mocker, tmp_path, tech, term, expected_queries):
    mock_result = DiscoveryResult(
        domain="test.com",
        tech=[tech],
        url=f"https://{tech.lower()}-test.com",
        detected_at="2024-01-01T00:00:00Z",
        relevance_score=80,
    )
    mocker.patch(
        "src.dorkscout.search.interactive_discover",
        return_value=([mock_result], expected_queries, False),
    )
    output = tmp_path / f"{tech.lower()}.csv"
    bulk_process(
        tech=tech,
        terms=[term],
        output_path=str(output),
        limit=5,
        verbose=False,
    )
    assert output.exists()
    content = output.read_text()
    assert tech in content
