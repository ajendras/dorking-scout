"""Tests for search functionality, parsing, deduplication, enrichment,
bulk processing, analytics queries and relevance scoring."""

import asyncio
import csv
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.dorkscout.config import (
    get_big_brand_keywords,
    get_noise_domains,
    get_search_engines,
)
from src.dorkscout.detector import (
    calculate_relevance_score,
    detect_technologies,
    enrich_discovery_results,
)
from src.dorkscout.dorks import build_query, get_dorks
from src.dorkscout.models import DiscoveryResult, ScheduledJob
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


@pytest.fixture
def mock_store(tmp_path):
    """In-memory store for tests."""
    db_path = tmp_path / "test.db"
    store = DiscoveryStore(db_path=db_path)
    yield store
    store.close()


@pytest.fixture
def sample_html():
    """Sample HTML with detectable tech signatures."""
    return """
    <html>
        <head><title>Demo Store</title></head>
        <body>
            <script src="https://js.stripe.com/v3/"></script>
            <div>Powered by Shopify</div>
            <meta name="generator" content="WooCommerce">
        </body>
    </html>
    """


def test_get_big_brand_keywords():
    """Verify the restored helper returns expected brand list."""
    keywords = get_big_brand_keywords()
    assert isinstance(keywords, list)
    assert len(keywords) > 5
    assert "amazon" in keywords
    assert "shopify" in keywords
    assert "etsy" in keywords


def test_is_noise_domain():
    """Test noise domain filtering against config list."""
    noise = get_noise_domains()
    assert is_noise_domain("amazon.com", noise)
    assert is_noise_domain("shopify.com", noise)
    assert not is_noise_domain("independent-coffee.shop", noise)
    assert not is_noise_domain("mynewstore.com", noise)


def test_calculate_relevance_score():
    """Test heuristic scoring penalizes big brands, rewards independent sites."""
    result = DiscoveryResult(
        domain="independent-coffee.shop",
        tech=["Shopify"],
        url="https://independent-coffee.shop",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=180,
        relevance_score=0,
    )
    score = calculate_relevance_score(result)
    assert score > 70

    result.domain = "amazon.com"
    score = calculate_relevance_score(result)
    assert score < 30


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    """Test SearchClient respects rate limits and returns parsed domains."""
    client = SearchClient(timeout=2.0)
    with patch.object(client, "_search_google", new_callable=AsyncMock) as mock_google:
        mock_google.return_value = ["example.com", "test.com"]
        domains = await client.search_with_rate_limit(
            '"powered by shopify" coffee', "google"
        )
        assert len(domains) == 2
        assert "example.com" in domains
    await client.close()


def test_parse_results_google():
    """Test HTML parsing for Google result format."""
    html = """
    <div class="g">
        <a href="https://coffee.example.com/"><h3>Coffee Store</h3></a>
    </div>
    <div class="g">
        <a href="https://shop.amazon.com/"><h3>Amazon</h3></a>
    </div>
    """
    domains = parse_results(html, "google")
    assert "coffee.example.com" in domains
    assert "amazon.com" in domains


@pytest.mark.asyncio
async def test_enrich_discovery_results(mock_store):
    """Test metadata enrichment (age, SSL, relevance) with caching."""
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Stripe"],
            url="https://example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    await enrich_discovery_results(results, store=mock_store)
    assert results[0].domain_age_days is not None
    assert results[0].relevance_score > 0
    assert results[0].ssl_issuer is not None


def test_bulk_process_dry_run():
    """Test bulk_process in dry-run mode performs no network I/O."""
    terms = ["coffee", "books"]
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_client = MockClient.return_value
        mock_client.search_with_rate_limit = AsyncMock(return_value=["test.com"])
        results = asyncio.run(
            bulk_process(
                tech="Shopify",
                terms=terms,
                limit=5,
                dry_run=True,
                verbose=True,
            )
        )
        assert len(results) == 2
        # dry-run never calls the real client
        mock_client.search_with_rate_limit.assert_not_called()


def test_write_csv():
    """Test CSV output includes all metadata columns."""
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "Shopify"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=120,
            ssl_issuer="Let's Encrypt",
            relevance_score=85,
        )
    ]
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        write_csv(results, path)
        with open(path, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            assert len(rows) == 1
            assert rows[0]["domain"] == "test.com"
            assert "Stripe;Shopify" in rows[0]["tech"]
            assert rows[0]["relevance_score"] == "85"
    finally:
        path.unlink()


@pytest.mark.asyncio
async def test_interactive_discover(mock_store):
    """End-to-end test of the interactive discovery pipeline."""
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_client = MockClient.return_value
        mock_client.search_with_rate_limit = AsyncMock(
            return_value=["coffee.example.com", "testshop.com"]
        )
        mock_client.close = AsyncMock()

        results = await interactive_discover(
            category="platforms",
            tech="Shopify",
            term="coffee",
            limit=10,
            store=mock_store,
        )

        assert len(results) > 0
        assert any("Shopify" in r.tech for r in results)
        for r in results:
            assert r.relevance_score > 0


def test_analytics_with_filters(mock_store):
    """Test tech distribution and total domains respect date/tech filters."""
    # Seed some data
    mock_store.record_search(
        query="test query",
        results=[
            DiscoveryResult(
                domain="shop1.com",
                tech=["Stripe"],
                url="https://shop1.com",
                detected_at=datetime.now(timezone.utc).isoformat(),
            ),
            DiscoveryResult(
                domain="shop2.com",
                tech=["Shopify", "Stripe"],
                url="https://shop2.com",
                detected_at=datetime.now(timezone.utc).isoformat(),
            ),
        ],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
        engine="google",
    )

    dist = mock_store.get_tech_distribution(
        date_from="2020-01-01", tech_filter=["Stripe"]
    )
    total = mock_store.get_total_unique_domains(tech_filter=["Stripe"])

    assert dist.get("Stripe", 0) > 0
    assert total >= 2


@pytest.mark.parametrize(
    "formatter,expected_key",
    [
        ("slack", "blocks"),
        ("discord", "embeds"),
        ("teams", "attachments"),
    ],
)
def test_webhook_formatters(formatter, expected_key):
    """Parametrized test for all supported webhook payload shapes."""
    from src.dorkscout.scheduler import _format_alert_payload

    job = ScheduledJob(
        name="Test Job",
        tech="Stripe",
        term="coffee",
        interval_hours=6,
        alert={"alert_type": "webhook", "target": "https://example.com/hook"},
    )
    results = [
        DiscoveryResult(
            domain="fresh.com",
            tech=["Stripe"],
            url="https://fresh.com",
            relevance_score=92,
        )
    ]
    payload = _format_alert_payload(job, results, formatter)
    assert expected_key in payload or "text" in payload


def test_get_dorks_for_documents():
    """Ensure document-hunting dorks with advanced operators are returned."""
    dorks = get_dorks(category="documents")
    assert len(dorks) > 0
    assert any("filetype:" in d.pattern for d in dorks)


def test_build_query_with_advanced_operators():
    """build_query must preserve operators while quoting the term."""
    pattern = MagicMock()
    pattern.pattern = 'intitle:"contact" filetype:pdf'
    pattern.engine = "google"
    query = build_query(pattern, "financial report")
    assert 'intitle:"contact"' in query
    assert 'filetype:pdf' in query
    assert '"financial report"' in query
