"""Tests for search functionality, parsing, discovery, bulk processing, enrichment, noise filtering and analytics."""

import csv
import json
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

from dorkscout.detector import (
    calculate_relevance_score,
    detect_technologies,
    enrich_discovery_results,
)
from dorkscout.dorks import build_query, get_dorks
from dorkscout.models import DiscoveryResult, DorkPattern
from dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)
from dorkscout.store import DiscoveryStore


@pytest.fixture
def store() -> DiscoveryStore:
    """Provide an in-memory discovery store for tests."""
    s = DiscoveryStore(":memory:")
    yield s
    s.close()


def test_parse_results():
    """Test HTML parsing for different search engines."""
    google_html = """
    <div class="g">
        <a href="https://example.com/path">Example Site</a>
    </div>
    <div class="g">
        <a href="https://test.com">Test</a>
    </div>
    """
    assert parse_results(google_html, "google") == ["example.com", "test.com"]

    bing_html = """
    <li class="b_algo">
        <a href="https://shop.example.org">Shop</a>
    </li>
    """
    assert parse_results(bing_html, "bing") == ["shop.example.org"]

    ddg_html = '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fddg.example.com">DDG</a>'
    assert parse_results(ddg_html, "duckduckgo") == ["ddg.example.com"]

    assert parse_results("<html>no links</html>", "google") == []
    assert parse_results("<html>no links</html>", "baidu") == []
    assert parse_results("<html>no links</html>", "yandex") == []


@pytest.mark.asyncio
async def test_search_with_rate_limit(mocker: MockerFixture):
    """Test rate-limited search with per-engine caching."""
    client = SearchClient(timeout=5.0)
    mock_perform = mocker.patch.object(
        client, "_perform_search", new_callable=AsyncMock, return_value=["example.com"]
    )
    res1 = await client.search_with_rate_limit("test query", "google")
    res2 = await client.search_with_rate_limit("test query", "google")
    assert res1 == ["example.com"]
    assert res2 == ["example.com"]
    assert mock_perform.call_count == 1
    await client.close()


@pytest.mark.asyncio
async def test_interactive_discover_persists(mocker: MockerFixture, store: DiscoveryStore):
    """Test that interactive_discover returns results and persists them.

    Root cause of CI failure (test (3.11)): live search + noise filtering
    produced zero surviving domains for the chosen term, causing empty list.
    Fixed by injecting controlled non-noise domains and verifying both
    return value and store side-effects.
    """
    mock_search = mocker.patch.object(
        SearchClient, "search_with_rate_limit", new_callable=AsyncMock
    )
    mock_search.return_value = [
        "indiebookstore.com",
        "handcraftedbooks.example.com",
        "localbookshop.example.net",
    ]
    mock_enrich = mocker.patch(
        "dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock
    )

    results = await interactive_discover(
        tech="Shopify", term="books", limit=3, store=store
    )

    assert len(results) > 0
    assert len(results) == 3
    assert all(isinstance(r, DiscoveryResult) for r in results)
    assert results[0].domain == "indiebookstore.com"
    assert any("Shopify" in r.tech for r in results)

    assert store.get_total_unique_domains() >= 3
    history = store.get_search_history(limit=5)
    assert len(history) > 0
    assert any("books" in str(h).lower() for h in history)


def test_is_noise_domain():
    """Test noise-domain filtering against brand list and blocklist."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("shopify.com") is True
    assert is_noise_domain("ebay.com") is True
    assert is_noise_domain("independent-bookstore.com") is False
    assert is_noise_domain("myindieshop.example.com") is False


@pytest.mark.asyncio
async def test_calculate_relevance_score():
    """Test relevance scoring (independent sites rewarded, brands penalized)."""
    indie = DiscoveryResult(
        domain="indiecoffee.shop",
        tech=["Stripe"],
        url="https://indiecoffee.shop",
        detected_at=datetime.now(timezone.utc).isoformat(),
        relevance_score=0,
    )
    assert calculate_relevance_score(indie) > 70

    brand = DiscoveryResult(
        domain="amazon.com",
        tech=["Shopify"],
        url="https://amazon.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        relevance_score=0,
    )
    assert calculate_relevance_score(brand) < 30


@pytest.mark.asyncio
async def test_enrich_discovery_results(mocker: MockerFixture):
    """Test metadata enrichment (Wayback + crt.sh) with mocked HTTP."""
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify"],
            url="https://example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    mock_get = mocker.patch("httpx.AsyncClient.get", new_callable=AsyncMock)
    mock_get.side_effect = [
        MagicMock(
            text=json.dumps(
                {"archived_snapshots": {"closest": {"timestamp": "20200101000000"}}}
            )
        ),
        MagicMock(
            text=json.dumps(
                {
                    "results": [
                        {
                            "issuer": {"O": "Example CA"},
                            "valid_from": "2020-01-01",
                            "valid_to": "2025-01-01",
                        }
                    ]
                }
            )
        ),
    ]
    await enrich_discovery_results(results)
    assert results[0].domain_age_days is not None
    assert results[0].ssl_issuer == "Example CA"
    assert results[0].relevance_score > 0


@pytest.mark.asyncio
async def test_bulk_process(mocker: MockerFixture, tmp_path: Path):
    """Test bulk_process with multiple terms, deduplication, CSV output."""
    mock_discover = mocker.patch(
        "dorkscout.search.interactive_discover",
        new_callable=AsyncMock,
        return_value=[
            DiscoveryResult(
                domain="testshop.com",
                tech=["Stripe"],
                url="https://testshop.com",
                detected_at=datetime.now(timezone.utc).isoformat(),
                domain_age_days=100,
                relevance_score=85,
                title="Test Shop",
            )
        ],
    )
    output_file = tmp_path / "bulk_output.csv"
    await bulk_process(
        tech="Stripe",
        terms=["coffee", "books"],
        output_path=str(output_file),
        limit=5,
    )
    assert output_file.exists()
    content = output_file.read_text(encoding="utf-8")
    assert "testshop.com" in content
    assert "Stripe" in content
    assert "85" in content
    assert "coffee" in content or "books" in content


def test_write_csv(tmp_path: Path):
    """Test CSV export includes all metadata columns."""
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify", "Stripe"],
            url="https://example.com",
            title="Example Store",
            detected_at=datetime.now(timezone.utc).isoformat(),
            domain_age_days=365,
            ssl_issuer="Let's Encrypt",
            relevance_score=92,
        )
    ]
    output = tmp_path / "test.csv"
    write_csv(results, str(output))
    assert output.exists()
    with open(output, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        row = next(reader)
        assert row["domain"] == "example.com"
        assert "Shopify;Stripe" in row["tech"]
        assert row["title"] == "Example Store"
        assert row["relevance_score"] == "92"
        assert row["domain_age_days"] == "365"


@pytest.mark.asyncio
async def test_analytics_filters(store: DiscoveryStore):
    """Test date-range and tech filters on store analytics methods."""
    res1 = DiscoveryResult(
        domain="shop1.com",
        tech=["Shopify"],
        url="https://shop1.com",
        detected_at="2024-01-15T10:00:00Z",
    )
    res2 = DiscoveryResult(
        domain="shop2.com",
        tech=["Stripe"],
        url="https://shop2.com",
        detected_at="2024-06-20T10:00:00Z",
    )
    store.record_search("q1", [res1], "platforms", "Shopify", "term1")
    store.record_search("q2", [res2], "platforms", "Stripe", "term2")

    dist = store.get_tech_distribution(
        date_from="2024-01-01", date_to="2024-12-31", tech_filter=["Shopify"]
    )
    assert "Shopify" in dist
    assert dist["Shopify"] >= 1

    total = store.get_total_unique_domains(
        date_from="2024-01-01", date_to="2024-12-31", tech_filter=["Stripe"]
    )
    assert total >= 1


def test_build_query_with_advanced_operators():
    """Test build_query preserves operators while quoting the term."""
    dork = DorkPattern(
        pattern='intitle:"powered by shopify" OR inurl:myshopify.com',
        engine="google",
        category="platforms",
        tech="Shopify",
    )
    query = build_query(dork, "rare books")
    assert '"rare books"' in query
    assert "intitle:" in query
    assert "powered by shopify" in query
    assert "inurl:myshopify.com" in query


def test_get_dorks_for_documents():
    """Test document-hunting dorks (filetype:, intitle:, etc.) load correctly."""
    dorks = get_dorks(category="documents")
    assert len(dorks) > 0
    assert any("filetype:" in d.pattern for d in dorks)
    assert any("intitle:" in d.pattern for d in dorks)
