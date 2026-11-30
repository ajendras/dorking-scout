"""Tests for search, parsing, store, analytics, bulk and scheduler components."""

import asyncio
import csv
import io
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio

from src.dorkscout.config import get_noise_domains
from src.dorkscout.detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import SearchClient, bulk_process, is_noise_domain, parse_results
from src.dorkscout.store import create_in_memory_store


@pytest_asyncio.fixture
async def search_client():
    client = SearchClient(timeout=2.0)
    yield client
    await client.close()


@pytest_asyncio.fixture
def store():
    """In-memory store for tests (includes the new indexes)."""
    return create_in_memory_store()


def test_parse_results_google():
    html = """
    <div class="g">
        <a href="https://example.com">Example</a>
        <a href="https://shop.example.com">Shop</a>
    </div>
    """
    domains = parse_results(html, "google")
    assert "example.com" in domains
    assert "shop.example.com" in domains


def test_parse_results_bing():
    html = '<li><a href="https://test.com/page">Test</a></li>'
    domains = parse_results(html, "bing")
    assert "test.com" in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com/checkout") is True
    assert is_noise_domain("myindependentstore.com") is False
    assert is_noise_domain("https://www.etsy.com/shop") is True


def test_noise_from_custom_blocklist(tmp_path, monkeypatch):
    blocklist = tmp_path / "noise_domains.txt"
    blocklist.write_text("customnoise.com\n# comment\nanothernoisy.site\n")
    monkeypatch.setenv("NOISE_BLOCKLIST_PATH", str(blocklist))
    # force reload
    from src.dorkscout.config import _load_noise_blocklist, NOISE_DOMAINS
    reloaded = DEFAULT_NOISE_DOMAINS.union(_load_noise_blocklist())  # pylint: disable=undefined-variable
    assert "customnoise.com" in reloaded
    assert "anothernoisy.site" in reloaded


@pytest.mark.asyncio
async def test_search_with_rate_limit(search_client):
    with patch.object(search_client, "_fetch_page", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = ["demo1.com", "demo2.com"]
        domains = await search_client.search_with_rate_limit(
            "test query", "google", delay_override=0.01
        )
        assert len(domains) == 2
        assert mock_fetch.call_count >= 1


def test_calculate_relevance_score():
    high = calculate_relevance_score("independent.coffee", 180, ["Shopify"])
    low = calculate_relevance_score("amazon.com", 30, ["Amazon"])
    assert high > 70
    assert low < 30


@pytest.mark.asyncio
async def test_enrich_discovery_results():
    results = [
        DiscoveryResult(
            domain="example.com",
            tech=["Shopify"],
            url="https://example.com",
            detected_at=datetime.now().isoformat(),
        )
    ]
    with patch("httpx.AsyncClient.get") as mock_get:
        mock_get.return_value.text = "dummy"
        mock_get.return_value.json = lambda: {"timestamp": "2020"}
        await enrich_discovery_results(results)
    assert results[0].domain_age_days is not None
    assert results[0].relevance_score > 0


def test_bulk_process(tmp_path):
    output = tmp_path / "out.csv"
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        instance = MockClient.return_value
        instance.search_with_rate_limit = AsyncMock(return_value=["test.com", "shop.com"])
        instance.close = AsyncMock()

        async def run():
            await bulk_process(
                tech="Stripe",
                terms=["coffee"],
                output_path=str(output),
                limit=5,
            )

        asyncio.run(run())

    assert output.exists()
    content = output.read_text()
    assert "domain" in content
    assert "test.com" in content or "shop.com" in content


def test_store_record_and_history(store):
    res = DiscoveryResult(
        domain="teststore.com",
        tech=["Stripe"],
        url="https://teststore.com",
        detected_at=datetime.now(timezone.utc).isoformat(),
        relevance_score=85,
    )
    store.record_search(
        query='"stripe" coffee',
        results=[res],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
    )
    history = store.get_search_history(5)
    assert len(history) == 1
    assert history[0]["tech"] == "Stripe"
    domains = store.get_unique_domains(limit=10)
    assert any(d["domain"] == "teststore.com" for d in domains)


def test_tech_distribution_with_filters(store):
    res1 = DiscoveryResult(domain="a.com", tech=["Stripe", "Shopify"], url="https://a.com", detected_at="2024-01-01T00:00:00Z")
    res2 = DiscoveryResult(domain="b.com", tech=["PayPal"], url="https://b.com", detected_at="2024-06-01T00:00:00Z")
    store.record_search("q1", [res1], tech="Stripe")
    store.record_search("q2", [res2], tech="PayPal")

    dist = store.get_tech_distribution()
    assert "Stripe" in dist
    assert "Shopify" in dist
    assert dist["Stripe"] >= 1

    filtered = store.get_tech_distribution(tech_filter=["Stripe"])
    assert "PayPal" not in filtered
    assert "Stripe" in filtered

    total = store.get_total_unique_domains(date_from="2024-01-01", date_to="2024-12-31")
    assert total == 2


def test_store_indexes(store):
    """Verify the performance indexes added for domain and last_seen are present."""
    indexes = list(store.conn.execute("PRAGMA index_list(domains)"))
    index_names = {row["name"] for row in indexes}
    # PRIMARY KEY creates an auto-index; we also create explicit ones
    assert any("domain" in name.lower() for name in index_names)
    assert any("last_seen" in name.lower() for name in index_names)
    assert "idx_domains_domain" in index_names or "idx_domains_last_seen" in index_names


def test_scheduled_job_crud(store):
    alert = {"alert_type": "webhook", "target": "https://example.com/hook"}
    job_id = store.add_scheduled_job(
        name="Test Job",
        tech="Stripe",
        term="coffee",
        interval_hours=6,
        alert=alert,
    )
    jobs = store.get_scheduled_jobs()
    assert len(jobs) == 1
    assert jobs[0]["id"] == job_id

    assert store.delete_scheduled_job(job_id) is True
    assert len(store.get_scheduled_jobs()) == 0


@pytest.mark.asyncio
async def test_fresh_domains(store):
    fresh = DiscoveryResult(domain="newfresh.com", tech=["Shopify"], url="https://newfresh.com", detected_at=datetime.now().isoformat())
    old = DiscoveryResult(domain="old.com", tech=["Stripe"], url="https://old.com", detected_at=datetime.now().isoformat())
    store.record_search("freshq", [fresh])
    store.record_search("oldq", [old])
    # simulate second sighting of old
    store.record_search("oldq2", [old])

    fresh_list = store.get_fresh_domains(limit=10)
    assert "newfresh.com" in fresh_list
    assert "old.com" not in fresh_list
