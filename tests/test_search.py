import asyncio
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_mock import MockerFixture

from src.dorkscout.dorks import DorkPattern
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


def test_write_csv():
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at="2024-01-01T00:00:00Z",
            title=None,
            domain_age_days=None,
            creation_date=None,
            ssl_issuer=None,
            ssl_valid_from=None,
            ssl_valid_to=None,
            relevance_score=85,
        )
    ]
    output = StringIO()
    write_csv(results, output)
    content = output.getvalue()
    assert "test.com" in content
    assert "Stripe" in content
    assert "85" in content


@pytest.mark.asyncio
async def test_search_with_rate_limit_cache(mocker: MockerFixture):
    # Use in_memory=True (now supported) to avoid file I/O in CI
    store = DiscoveryStore(in_memory=True)
    mocker.patch("src.dorkscout.search.DiscoveryStore", return_value=store)
    client = SearchClient()
    domains = await client.search_with_rate_limit('test query', 'google')
    assert len(domains) > 0
    # second call should hit cache
    domains2 = await client.search_with_rate_limit('test query', 'google')
    assert len(domains2) > 0
    store.close()


@pytest.mark.asyncio
async def test_bulk_process_dry_run(mocker: MockerFixture):
    mocker.patch(
        "src.dorkscout.dorks.get_dorks",
        return_value=[
            DorkPattern(
                tech="Shopify",
                pattern='"shopify"',
                category="platforms",
                engine="google",
            )
        ],
    )
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", new_callable=AsyncMock)
    bulk_process(tech="Shopify", terms=["coffee"], dry_run=True, verbose=True, output="dry.csv")
    # dry-run should not write file or call network
    assert not Path("dry.csv").exists()


@pytest.mark.asyncio
async def test_bulk_process_full(mocker: MockerFixture, tmp_path):
    mocker.patch(
        "src.dorkscout.dorks.get_dorks",
        return_value=[
            DorkPattern(
                tech="Shopify",
                pattern='"shopify"',
                category="platforms",
                engine="google",
            )
        ],
    )
    mock_search = AsyncMock(return_value=["shop1.com", "shop2.com"])
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", mock_search)
    output_file = tmp_path / "output.csv"
    bulk_process(
        tech="Shopify",
        terms=["coffee"],
        output=str(output_file),
        limit=5,
        verbose=False,
    )
    assert output_file.exists()
    content = output_file.read_text()
    assert "shop" in content.lower()


@pytest.mark.asyncio
async def test_interactive_discover(mocker: MockerFixture):
    mocker.patch(
        "src.dorkscout.dorks.get_dorks",
        return_value=[
            DorkPattern(
                tech="Stripe",
                pattern='"stripe"',
                category="payment_gateways",
                engine="google",
            )
        ],
    )
    mocker.patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["test.com"],
    )
    mocker.patch("src.dorkscout.detector.detect_technologies", return_value=["Stripe"])
    mocker.patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)
    results = await interactive_discover(tech="Stripe", term="coffee", limit=3)
    assert len(results) > 0
    assert any("Stripe" in r.tech for r in results)


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("indiecoffee.shop") is False
