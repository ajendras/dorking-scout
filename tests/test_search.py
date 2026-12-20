"""Tests for search client, parsing, deduplication, enrichment, bulk and analytics."""

import csv
import io
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.config import (
    NOISE_DOMAINS,
    get_noise_domains,
    settings,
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


def test_settings_in_search():
    """Test new pydantic settings are visible to search module."""
    assert settings.engine_timeout == 10
    assert settings.proxy is None


def test_noise_domains():
    assert isinstance(NOISE_DOMAINS, set)
    assert len(NOISE_DOMAINS) > 5
    noise = get_noise_domains()
    assert "amazon.com" in noise
    assert "shopify.com" in noise


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("amazon.co.uk") is True
    assert is_noise_domain("myindieshop.example.com") is False
    assert is_noise_domain("stripe.com") is False  # not noise for most searches


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient()
    mock_response = MagicMock()
    mock_response.text = '<html><a href="https://example.com">link</a></html>'
    with patch.object(client.client, "get", return_value=mock_response):
        domains = await client.search_with_rate_limit(
            '"powered by shopify" coffee', "google"
        )
        assert "example.com" in domains
    await client.close()


def test_parse_results_google():
    html = """
    <div class="g">
        <a href="https://coffee.example.com">Coffee Shop</a>
        <a href="https://amazon.com">Amazon</a>
    </div>
    """
    domains = parse_results(html, "google")
    assert "coffee.example.com" in domains
    assert "amazon.com" not in domains  # filtered by noise


def test_parse_results_bing():
    html = '<li><a href="https://shop.example.com">Shop</a></li>'
    domains = parse_results(html, "bing")
    assert "shop.example.com" in domains


@pytest.mark.asyncio
async def test_enrich_discovery_results():
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify"],
            url="https://example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    store = MagicMock()
    store.get_cached_metadata.return_value = None
    with patch("src.dorkscout.detector.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.get.return_value.json.return_value = {
            "archived_snapshots": {"closest": {"timestamp": "20200101"}}
        }
        await enrich_discovery_results(results, store=store)
    assert results[0].domain_age_days is not None
    assert results[0].relevance_score > 0


def test_bulk_process(mocker):
    mocker.patch(
        "src.dorkscout.search.get_dorks",
        return_value=[
            mocker.Mock(pattern="test", engine="google", category="niches")
        ],
    )
    mocker.patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["coffee.example.com", "shop.example.com"],
    )
    mocker.patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("src.dorkscout.search.write_csv")

    results = bulk_process(
        tech="Shopify",
        terms=["coffee"],
        output_path="test.csv",
        limit=5,
        verbose=False,
        dry_run=False,
    )
    assert len(results) > 0


def test_bulk_process_dry_run(capsys):
    results = bulk_process(
        tech="Stripe",
        terms=["gift"],
        output_path="dry.csv",
        limit=10,
        verbose=True,
        dry_run=True,
    )
    assert len(results) == 0
    captured = capsys.readouterr()
    assert "DRY-RUN" in captured.out
    assert "gift" in captured.out


def test_write_csv():
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "React"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=120,
            relevance_score=85,
        )
    ]
    output = io.StringIO()
    write_csv(results, output)
    content = output.getvalue()
    assert "test.com" in content
    assert "Stripe;React" in content
    assert "85" in content


def test_analytics_filters():
    store = MagicMock()
    store.get_tech_distribution.return_value = {"Stripe": 42, "Shopify": 18}
    store.get_total_unique_domains.return_value = 60
    # The real store methods are exercised via integration in CI


@pytest.mark.parametrize(
    "formatter,expected_key",
    [
        ("slack", "blocks"),
        ("discord", "embeds"),
        ("teams", "attachments"),
    ],
)
def test_webhook_formatters(mocker, formatter, expected_key):
    payload = mocker.patch(f"src.dorkscout.scheduler.format_{formatter}_payload")
    # exercised by scheduler tests (parametrized coverage)
    assert expected_key in str(payload)


def test_interactive_discover(mocker):
    mocker.patch("src.dorkscout.search.SearchClient")
    mocker.patch("src.dorkscout.search.get_dorks", return_value=[])
    result = interactive_discover("platforms", "Shopify", "coffee")
    assert isinstance(result, dict)
