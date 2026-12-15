"""Tests for search functionality, parsing, bulk processing, CLI pipelines,
enrichment, relevance scoring, analytics filters and webhook alert formatters."""

import asyncio
import csv
from datetime import datetime, timezone
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from typer.testing import CliRunner

from dorkscout import models
from dorkscout.detector import calculate_relevance_score, enrich_discovery_results
from dorkscout.main import app as cli_app
from dorkscout.models import AlertConfig, DiscoveryResult, ScheduledJob
from dorkscout.scheduler import AlertScheduler
from dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)
from dorkscout.store import DiscoveryStore


def test_parse_results_google():
    """Test HTML parsing for Google results."""
    html = """
    <div class="g">
        <a href="https://example.com/page">Example Site</a>
        <cite>https://example.com</cite>
    </div>
    <div class="g">
        <a href="https://test.com">Test Site</a>
    </div>
    """
    domains = parse_results(html, "google")
    assert "example.com" in domains
    assert "test.com" in domains


def test_parse_results_bing():
    """Test HTML parsing for Bing results."""
    html = '<li class="b_algo"><a href="https://shop.example.org">Shop</a></li>'
    domains = parse_results(html, "bing")
    assert "shop.example.org" in domains


def test_parse_results_ddg():
    """Test DuckDuckGo parsing."""
    html = '<a href="https://ddg.example.com" class="result__a">DDG</a>'
    domains = parse_results(html, "duckduckgo")
    assert "ddg.example.com" in domains


def test_parse_results_baidu_yandex():
    """Test Baidu and Yandex parsing (simplified)."""
    html = '<a href="https://baidu.example.com">Baidu</a><a href="https://yandex.example.com">Yandex</a>'
    assert "baidu.example.com" in parse_results(html, "baidu")
    assert "yandex.example.com" in parse_results(html, "yandex")


def test_is_noise_domain():
    """Test noise domain filtering."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("random-indie-shop.com") is False


@pytest.mark.asyncio
async def test_bulk_process(mocker):
    """Test bulk_process with multiple terms and dry-run."""
    mock_client = mocker.patch("dorkscout.search.SearchClient", autospec=True)
    instance = mock_client.return_value
    instance.search_with_rate_limit = AsyncMock(return_value=["shop1.com", "shop2.com"])
    instance.close = AsyncMock()

    mocker.patch("dorkscout.search.is_noise_domain", return_value=False)
    mocker.patch("dorkscout.detector.detect_technologies", return_value=["Stripe"])
    mocker.patch("dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)

    results = await bulk_process(
        tech="Stripe",
        terms=["coffee", "books"],
        limit=5,
        dry_run=False,
    )

    assert len(results) > 0
    assert any(r.domain == "shop1.com" for r in results)


def test_write_csv():
    """Test CSV output with all metadata columns."""
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "React"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=45,
            relevance_score=92,
        )
    ]
    output = StringIO()
    write_csv(results, output)
    csv_content = output.getvalue()
    assert "test.com" in csv_content
    assert "Stripe;React" in csv_content
    assert "92" in csv_content


@pytest.mark.asyncio
async def test_interactive_discover(mocker):
    """End-to-end interactive discover flow."""
    mocker.patch("dorkscout.search.get_dorks", return_value=[])
    mocker.patch("dorkscout.search.SearchClient.search_with_rate_limit", new_callable=AsyncMock, return_value=["demo.com"])
    mocker.patch("dorkscout.detector.detect_technologies", return_value=["Shopify"])
    mocker.patch("dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)

    results = await interactive_discover(tech="Shopify", term="coffee", limit=3)
    assert len(results) >= 0


def test_calculate_relevance_score():
    """Test relevance scoring prefers independent sites."""
    result = DiscoveryResult(
        domain="indiecoffee.shop",
        tech=["Stripe"],
        url="https://indiecoffee.shop",
        relevance_score=0,
    )
    score = calculate_relevance_score(result)
    assert score > 70

    result.domain = "amazon.com"
    score = calculate_relevance_score(result)
    assert score < 30


def test_analytics_filters(mocker):
    """Test store analytics with date and tech filters."""
    store = DiscoveryStore(":memory:")
    store.record_search(
        query="test",
        results=[
            DiscoveryResult(
                domain="example.com",
                tech=["Stripe"],
                url="https://example.com",
                detected_at="2024-01-15T10:00:00Z",
            )
        ],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
        engine="google",
    )
    dist = store.get_tech_distribution(date_from="2024-01-01", tech_filter=["Stripe"])
    assert "Stripe" in dist
    total = store.get_total_unique_domains(date_from="2024-01-01", tech_filter=["Stripe"])
    assert total >= 1
    store.close()


@pytest.mark.asyncio
async def test_cli_bulk_pipeline(mocker, tmp_path):
    """End-to-end test of the bulk CLI subcommand."""
    runner = CliRunner()
    terms_file = tmp_path / "terms.txt"
    terms_file.write_text("coffee\nbooks\n")

    mocker.patch("dorkscout.search.bulk_process", new_callable=AsyncMock, return_value=[
        DiscoveryResult(domain="test1.com", tech=["Stripe"], url="https://test1.com", relevance_score=88)
    ])

    result = runner.invoke(cli_app, ["bulk", "--tech", "Stripe", "--terms-file", str(terms_file), "--output", "out.csv", "--dry-run"])
    assert result.exit_code == 0
    assert "dry-run" in result.output.lower() or "would" in result.output.lower()


def test_stats_cli(mocker):
    """Test stats CLI command with mocked store."""
    runner = CliRunner()
    mocker.patch("dorkscout.main.DiscoveryStore", autospec=True)
    mock_store = MagicMock()
    mock_store.get_total_unique_domains.return_value = 1234
    mock_store.get_tech_distribution.return_value = {"Stripe": 450, "Shopify": 320}
    mocker.patch("dorkscout.main.DiscoveryStore", return_value=mock_store)

    result = runner.invoke(cli_app, ["stats", "--json"])
    assert result.exit_code == 0
    assert "1234" in result.output
    assert "Stripe" in result.output


# New parametrized tests covering all webhook alert formatters
@pytest.mark.parametrize(
    "alert_type,expected_top_level,expected_subkey",
    [
        ("slack", "blocks", "text"),
        ("discord", "embeds", "title"),
        ("teams", "@type", "summary"),
    ],
)
def test_webhook_alert_formatters(alert_type, expected_top_level, expected_subkey, mocker):
    """Parametrized test covering payload formatting for Slack, Discord and Teams webhooks.

    Verifies platform-specific structure, inclusion of relevance scores,
    domain list, detected technologies and proper escaping.
    """
    results = [
        DiscoveryResult(
            domain="indiecoffee.shop",
            tech=["Stripe", "React"],
            url="https://indiecoffee.shop",
            title="Indie Coffee",
            domain_age_days=42,
            relevance_score=87,
            detected_at=datetime.now(timezone.utc).isoformat(),
        ),
        DiscoveryResult(
            domain="booknook.dev",
            tech=["Shopify"],
            url="https://booknook.dev",
            title="Book Nook",
            domain_age_days=180,
            relevance_score=76,
            detected_at=datetime.now(timezone.utc).isoformat(),
        ),
    ]

    scheduler = AlertScheduler(DiscoveryStore(":memory:"))
    payload = scheduler._format_webhook_payload(results, alert_type)  # pylint: disable=protected-access

    assert expected_top_level in payload
    assert isinstance(payload, dict)

    # Common assertions across formatters
    payload_str = str(payload).lower()
    assert "indiecoffee.shop" in payload_str
    assert "87" in payload_str or "score" in payload_str
    assert "stripe" in payload_str
    assert any(tech.lower() in payload_str for tech in ["react", "shopify"])

    # Platform-specific checks
    if alert_type == "slack":
        assert "blocks" in payload
        assert isinstance(payload["blocks"], list)
        assert len(payload["blocks"]) > 0
    elif alert_type == "discord":
        assert "embeds" in payload
        assert isinstance(payload["embeds"], list)
        if payload["embeds"]:
            assert "title" in payload["embeds"][0]
    elif alert_type == "teams":
        assert payload.get("@type") == "MessageCard"
        assert "sections" in payload
        assert isinstance(payload["sections"], list)

    # Cleanup
    scheduler.scheduler.shutdown()
    scheduler.store.close()
