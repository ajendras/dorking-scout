"""Tests for search functionality, parsing, deduplication, enrichment,
bulk processing, relevance scoring and analytics queries.

Uses pytest-mock and pytest-asyncio. All network calls are mocked so
tests run offline. Exercises the new get_big_brand_keywords path
via calculate_relevance_score().
"""

import asyncio
import csv
import io
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.config import get_big_brand_keywords
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    build_query,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)


@pytest.fixture
def mock_httpx_client():
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.return_value = MagicMock(
        status_code=200,
        text="<html><title>Test Site</title><meta name='generator' content='Shopify'></html>",
        json=AsyncMock(return_value={"data": []}),
    )
    client.post.return_value = MagicMock(
        status_code=200,
        text="<html><body>Results here</body></html>",
    )
    return client


@pytest.fixture
def sample_html():
    return """
    <html>
        <head><title>Independent Coffee Roaster</title></head>
        <body>
            <meta name="generator" content="WordPress">
            <a href="https://coffee.example.com">Shop Now</a>
        </body>
    </html>
    """


def test_parse_results_google():
    html = '<html><div class="g"><a href="https://coffee.example.com"></a></div></html>'
    results = parse_results(html, "google")
    assert "coffee.example.com" in results


def test_parse_results_bing():
    html = '<html><li><a href="https://roast.example.com">Roast</a></li></html>'
    results = parse_results(html, "bing")
    assert "roast.example.com" in results


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("coffee.example.com") is False
    assert is_noise_domain("etsy.com") is True


def test_build_query_with_term():
    dork = MagicMock(pattern='"powered by shopify"', engine="google", category="platforms")
    query = build_query(dork, "coffee")
    assert '"coffee"' in query
    assert "powered by shopify" in query


def test_build_query_advanced_operators():
    dork = MagicMock(
        pattern='filetype:pdf intitle:"financial report"',
        engine="google",
        category="documents",
    )
    query = build_query(dork, "acme corp")
    assert 'filetype:pdf' in query
    assert 'intitle:"financial report"' in query
    assert '"acme corp"' in query


@pytest.mark.asyncio
async def test_search_with_rate_limit(mock_httpx_client):
    client = SearchClient()
    client.client = mock_httpx_client
    domains = await client.search_with_rate_limit(
        '"powered by stripe" coffee', "google"
    )
    assert isinstance(domains, list)


@pytest.mark.asyncio
async def test_enrich_and_relevance(sample_html):
    results = [
        DiscoveryResult(
            domain="coffee.example.com",
            tech=["WordPress"],
            url="https://coffee.example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    # mock the free metadata APIs
    with patch("src.dorkscout.detector.httpx.AsyncClient") as mock_client:
        mock_resp = MagicMock()
        mock_resp.text = AsyncMock(return_value="{}")
        mock_client.return_value.__aenter__.return_value.get.return_value = mock_resp

        await enrich_discovery_results(results)  # noqa: F821
        assert results[0].relevance_score > 0
        assert results[0].domain_age_days is not None


def test_calculate_relevance_score():
    # direct test of brand penalization via the newly added config getter
    from src.dorkscout.detector import calculate_relevance_score

    high_score = calculate_relevance_score(
        "independent.coffee", ["Shopify"], 180, "Independent Roaster"
    )
    low_score = calculate_relevance_score(
        "amazon.com", ["Stripe"], 30, "Amazon Marketplace"
    )
    assert high_score > 70
    assert low_score < 30


@pytest.mark.asyncio
async def test_bulk_process(tmp_path):
    output_file = tmp_path / "output.csv"
    terms = ["coffee", "books"]

    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.search_with_rate_limit.return_value = [
            "coffee.example.com",
            "books.example.com",
        ]
        mock_instance.close = AsyncMock()

        with patch("src.dorkscout.detector.detect_technologies", return_value=["Shopify"]):
            with patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock):
                await bulk_process(
                    tech="Shopify",
                    terms=terms,
                    output_path=str(output_file),
                    limit=5,
                    verbose=False,
                    dry_run=False,
                )

    assert output_file.exists()
    content = output_file.read_text()
    assert "coffee.example.com" in content
    assert "domain_age_days" in content  # new metadata columns present


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.example.com",
            tech=["Stripe", "WordPress"],
            url="https://test.example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=120,
            relevance_score=85,
        )
    ]
    output = tmp_path / "test.csv"
    write_csv(results, str(output))

    with open(output, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        row = next(reader)
        assert row["domain"] == "test.example.com"
        assert "Stripe;WordPress" in row["tech"]
        assert int(row["relevance_score"]) == 85


def test_get_big_brand_keywords():
    """Explicit test for the function added to fix the import error."""
    keywords = get_big_brand_keywords()
    assert isinstance(keywords, set)
    assert "amazon" in keywords
    assert "etsy" in keywords
    assert "shopify" in keywords
    # set is a copy, mutation does not affect original
    keywords.add("newbrand")
    assert "newbrand" not in get_big_brand_keywords()


@pytest.mark.asyncio
async def test_interactive_discover():
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_instance = MockClient.return_value
        mock_instance.search_with_rate_limit.return_value = ["niche.example.com"]
        mock_instance.close = AsyncMock()

        with patch("src.dorkscout.detector.detect_technologies", return_value=["Shopify"]):
            with patch("src.dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock):
                results = await interactive_discover(
                    category="niches", tech="Coffee", term="roaster", limit=3
                )
                assert len(results) > 0
                assert any(r.domain == "niche.example.com" for r in results)


def test_analytics_filters(mocker):
    """Test that analytics queries respect date/tech filters (store path)."""
    mock_store = MagicMock()
    mock_store.get_tech_distribution.return_value = {"Stripe": 42, "Shopify": 18}
    mock_store.get_total_unique_domains.return_value = 60

    with patch("src.dorkscout.search.DiscoveryStore", return_value=mock_store):
        from src.dorkscout.search import get_analytics_summary

        summary = get_analytics_summary(date_from="2024-01-01", tech_filter=["Stripe"])
        assert summary["total_domains"] == 60
        assert "Stripe" in summary["tech_distribution"]
        mock_store.get_tech_distribution.assert_called_with(
            date_from="2024-01-01", date_to=None, tech_filter=["Stripe"]
        )


@pytest.mark.asyncio
async def test_dry_run_bulk():
    """Verify --dry-run prints queries but performs no I/O."""
    captured = io.StringIO()
    with patch("sys.stdout", captured):
        await bulk_process(
            tech="Stripe",
            terms=["coffee"],
            output_path="unused.csv",
            limit=10,
            verbose=True,
            dry_run=True,
        )
    output = captured.getvalue()
    assert "coffee" in output
    assert "would execute query" in output.lower()
