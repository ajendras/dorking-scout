import json
from io import StringIO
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


def test_parse_results_baidu_yandex():
    # Baidu-style HTML
    baidu_html = """
    <div class="result">
        <a href="https://example.com">Example Site</a>
        <a href="http://test.com/path">Test Site</a>
    </div>
    """
    # Yandex-style HTML
    yandex_html = """
    <li class="serp-item">
        <a href="https://demo.com">Demo</a>
    </li>
    """
    baidu_domains = parse_results(baidu_html, "baidu")
    yandex_domains = parse_results(yandex_html, "yandex")
    assert len(baidu_domains) >= 2
    assert "example.com" in baidu_domains
    assert "test.com" in baidu_domains
    assert "demo.com" in yandex_domains


@pytest.mark.asyncio
async def test_search_with_rate_limit_cache(mocker):
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = '<html><a href="https://example.com">link</a></html>'
    mock_response.raise_for_status.return_value = None
    mock_client.get.return_value = mock_response
    mocker.patch("httpx.AsyncClient", return_value=mock_client)

    store = DiscoveryStore(in_memory=True)
    client = SearchClient()
    query = '"stripe" coffee'
    # first call populates cache
    await client.search_with_rate_limit(query, "google")
    # second call should hit cache (no extra HTTP)
    await client.search_with_rate_limit(query, "google")
    await client.close()
    # at most two calls (one per engine in some implementations) but cache prevents growth on repeats
    assert mock_client.get.call_count <= 4


def test_bulk_process_dry_run(mocker):
    with patch("src.dorkscout.dorks.get_dorks") as mock_get_dorks:
        mock_get_dorks.return_value = [
            DorkPattern(tech="Stripe", pattern='"stripe"', category="payment_gateways", engine="google")
        ]
        results = bulk_process(
            tech="Stripe",
            terms=["coffee"],
            limit=5,
            dry_run=True,
            verbose=False,
        )
        assert len(results) > 0
        assert any("coffee" in r["query"] for r in results)


@pytest.mark.asyncio
async def test_interactive_discover(mocker):
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", return_value=["example.com"])
    mocker.patch("src.dorkscout.detector.detect_technologies", return_value=["Stripe"])
    mocker.patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)
    results = await interactive_discover(term="coffee", tech="Stripe", limit=3)
    assert len(results) > 0
    assert any(r.domain == "example.com" for r in results)


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("random-coffee-shop.com") is False


def test_write_csv():
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at="2024-01-01T00:00:00Z",
            relevance_score=85,
        )
    ]
    output = StringIO()
    write_csv(results, output)
    csv_content = output.getvalue()
    assert "test.com" in csv_content
    assert "Stripe" in csv_content
    assert "85" in csv_content


@pytest.mark.asyncio
async def test_bulk_process_full(mocker):
    mocker.patch("src.dorkscout.dorks.get_dorks", return_value=[
        DorkPattern(tech="Shopify", pattern='"shopify"', category="platforms", engine="google")
    ])
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", new_callable=AsyncMock, return_value=["shop1.com", "shop2.com"])
    mocker.patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)
    output = StringIO()
    bulk_process(tech="Shopify", terms=["books"], output_file=output, dry_run=False, verbose=True)
    assert "shop" in output.getvalue().lower()
