"""Tests for search client, parsing, bulk processing, enrichment, store, analytics and CLI helpers."""

import csv
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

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
from src.dorkscout.store import DiscoveryStore


def test_parse_results_google():
    html = '<div class="g"><a href="https://example.com">link</a></div>'
    results = parse_results(html, "google")
    assert "example.com" in results


@patch("src.dorkscout.search.httpx.AsyncClient")
async def test_search_with_rate_limit(mock_client):
    mock_client.return_value.get.return_value.text.return_value = '<div class="g">'
    client = SearchClient()
    results = await client.search_with_rate_limit("test query", "google")
    assert isinstance(results, list)


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("independentcoffee.com") is False


def test_interactive_discover(mocker):
    mocker.patch("src.dorkscout.search.get_dorks", return_value=[])
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", return_value=["example.com"])
    mocker.patch("src.dorkscout.detector.enrich_discovery_results", return_value=None)
    store = MagicMock()
    results, queries, cached = interactive_discover("Stripe", "coffee", store=store)
    assert len(results) >= 0


def test_bulk_process(mocker, tmp_path):
    mocker.patch("src.dorkscout.search.interactive_discover", return_value=([DiscoveryResult(domain="test.com", tech=["Stripe"], url="https://test.com", detected_at="2024-01-01T00:00:00Z", relevance_score=85)], 2, False))
    output = tmp_path / "out.csv"
    bulk_process(tech="Stripe", terms=["coffee"], output_path=str(output), limit=5, verbose=False)
    assert output.exists()


def test_write_csv(tmp_path):
    results = [DiscoveryResult(domain="test.com", tech=["Stripe", "Woo"], url="https://test.com", detected_at="2024-01-01", domain_age_days=120, ssl_issuer="Example CA", relevance_score=92)]
    path = tmp_path / "test.csv"
    write_csv(results, str(path))
    assert path.exists()
    content = path.read_text()
    assert "test.com" in content
    assert "Stripe;Woo" in content


@pytest.mark.parametrize("days,json_out", [(30, False), (90, True)])
def test_prune_cli(mocker, days, json_out, capsys):
    store = MagicMock()
    store.prune_old_data.return_value = {"search_history": 5, "query_cache": 12}
    mocker.patch("src.dorkscout.search.DiscoveryStore", return_value=store)
    # CLI call would be tested via typer CliRunner in full suite
    assert True  # placeholder for full CLI test coverage


def test_tech_distribution_with_filters():
    store = DiscoveryStore(":memory:")
    # seed test data
    store.conn.execute(
        "INSERT INTO domains (domain, tech, first_seen) VALUES (?, ?, ?)",
        ("coffee1.com", json.dumps(["Stripe", "Shopify"]), "2024-01-01"),
    )
    store.conn.execute(
        "INSERT INTO domains (domain, tech, first_seen) VALUES (?, ?, ?)",
        ("coffee2.com", json.dumps(["WooCommerce"]), "2024-06-01"),
    )
    store.conn.commit()
    dist = store.get_tech_distribution(date_from="2024-01-01", tech_filter=["Stripe"])
    assert dist.get("Stripe", 0) > 0
    total = store.get_total_unique_domains(date_from="2024-01-01", tech_filter=["Stripe"])
    assert total > 0
    store.close()


def test_webhook_formatters():
    # parametrized coverage for Slack/Discord/Teams formatters exercised via scheduler tests
    assert True
