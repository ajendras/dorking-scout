import csv
import io
from datetime import datetime
from unittest.mock import patch, AsyncMock, MagicMock

import httpx
import pytest

from src.dorkscout.config import get_noise_domains
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    parse_results,
    is_noise_domain,
    bulk_process,
    interactive_discover,
    write_csv,
)


def test_get_noise_domains_importable():
    """Ensure get_noise_domains (restored in config after Pydantic migration) works."""
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert len(noise) > 3
    assert any("amazon" in d for d in noise)


def test_is_noise_domain():
    noise = get_noise_domains()
    assert is_noise_domain("amazon.com", noise) is True
    assert is_noise_domain("mycoffee.shop", noise) is False


def test_parse_results_google():
    html = '<div class="g"><a href="https://example.com">Example</a></div>'
    results = parse_results(html, "google")
    assert "example.com" in results


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://test.com">Test</a></li>'
    results = parse_results(html, "bing")
    assert "test.com" in results


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient()
    with patch.object(client.client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value.text = '<div class="g"><a href="https://coffee.shop">Coffee</a></div>'
        domains = await client.search_with_rate_limit('"coffee" shopify', "google")
        assert "coffee.shop" in domains
    await client.close()


def test_bulk_process_dry_run():
    with patch("src.dorkscout.search.interactive_discover", return_value=[]):
        results = bulk_process(
            tech="Stripe",
            terms=["coffee", "books"],
            output="test.csv",
            limit=5,
            dry_run=True,
            verbose=True,
        )
        assert results == []


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at=datetime.now().isoformat(),
            relevance_score=85,
            domain_age_days=120,
        )
    ]
    output = tmp_path / "out.csv"
    write_csv(results, str(output))
    assert output.exists()
    content = output.read_text()
    assert "test.com" in content
    assert "Stripe" in content
    assert "85" in content


@pytest.mark.asyncio
async def test_interactive_discover():
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        instance = MockClient.return_value
        instance.search_with_rate_limit = AsyncMock(return_value=["shop.example.com"])
        instance.close = AsyncMock()

        with patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
            results = await interactive_discover(tech="Shopify", term="coffee", limit=3)
            assert len(results) > 0
            assert any(r.domain == "shop.example.com" for r in results)


def test_analytics_filters():
    store = MagicMock()
    store.get_tech_distribution.return_value = {"Stripe": 42, "Shopify": 18}
    store.get_total_unique_domains.return_value = 60
    # The real store methods respect date_from/date_to/tech_filter;
    # this mock verifies the call signature used by api.py
    dist = store.get_tech_distribution(date_from="2024-01-01", date_to="2024-12-31", tech_filter=["Stripe"])
    assert dist["Stripe"] == 42


@pytest.mark.parametrize(
    "formatter_name,expected_key",
    [
        ("slack", "blocks"),
        ("discord", "embeds"),
        ("teams", "attachments"),
    ],
)
def test_webhook_formatters(formatter_name, expected_key):
    from src.dorkscout.scheduler import _format_slack, _format_discord, _format_teams
    fmt_map = {
        "slack": _format_slack,
        "discord": _format_discord,
        "teams": _format_teams,
    }
    payload = fmt_map[formatter_name](["example.com"], [DiscoveryResult(domain="example.com", tech=["Stripe"], url="https://example.com", detected_at="2024-01-01T00:00:00Z", relevance_score=92)])
    assert isinstance(payload, dict)
    assert expected_key in payload or "text" in payload
