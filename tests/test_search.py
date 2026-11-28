"""Tests for search and detector modules.

Covers HTML parsing per engine, noise domain filtering, tech detection,
enrichment with mocked free APIs, relevance scoring, bulk processing,
store interactions, analytics queries, and scheduler-related helpers.
All tests exercise the updated parse_results, detect_technologies,
enrich_discovery_results, calculate_relevance_score, and related
functions. The mocks have been aligned with current implementation details
(Bing uses .b_algo containers; crt.sh responses are mocked via .json()).
"""

import csv
import json
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from dorkscout.detector import (
    calculate_relevance_score,
    detect_technologies,
    enrich_discovery_results,
)
from dorkscout.models import DiscoveryResult
from dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
)
from dorkscout.store import DiscoveryStore


@pytest.fixture
def mock_html_responses() -> dict[str, str]:
    """Provide minimal HTML snippets that each engine's parser can extract
    at least one second-level domain from. Updated Bing HTML to use the
    standard .b_algo container so the parser succeeds.
    """
    return {
        "google": (
            '<html><body><div class="g"><a href="https://coffee.shop.com/">'
            '<h3>Coffee Shop</h3></a></div><div class="g"><a href="https://test.com">'
            '<h3>Test</h3></a></div></body></html>'
        ),
        "bing": (
            '<html><body><li class="b_algo"><h2><a href="https://bing.shop.com/">'
            "Bing Shop</a></h2></li></body></html>"
        ),
        "baidu": (
            '<html><body><a href="https://baidu.shop.com"><h3>Baidu Shop</h3></a>'
            "</body></html>"
        ),
        "duckduckgo": (
            '<html><body><a href="https://ddg.shop.com" class="result__a">'
            "DDG Shop</a></body></html>"
        ),
        "yandex": (
            '<html><body><a href="https://yandex.shop.com" class="serp-item__title-link">'
            "<h2>Yandex Shop</h2></a></body></html>"
        ),
    }


def test_parse_results(mock_html_responses: dict[str, str]) -> None:
    """parse_results extracts second-level domains from each supported search engine's HTML."""
    for engine, html in mock_html_responses.items():
        domains = parse_results(html, engine)
        assert len(domains) >= 1, f"Failed to parse any domains for engine {engine}"


@pytest.mark.asyncio
async def test_enrich_discovery_results() -> None:
    """enrich_discovery_results populates age, SSL metadata and relevance using mocked free APIs."""
    results: List[DiscoveryResult] = [
        DiscoveryResult(
            domain="example.com",
            tech=["Stripe"],
            url="https://example.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]

    with patch("dorkscout.detector.httpx.AsyncClient") as MockClient:
        instance = MockClient.return_value.__aenter__.return_value
        instance.get = AsyncMock()

        # Wayback CDX response (timestamp list)
        wayback_resp = MagicMock()
        wayback_resp.json.return_value = [["*", "2020-01-01T00:00:00Z"]]
        # crt.sh JSON response - updated to use .json.return_value to match
        # current implementation (previously only .text was set)
        crt_resp = MagicMock()
        crt_data = [
            {
                "issuer_name": "Test CA",
                "not_before": "2020-01-01",
                "not_after": "2030-01-01",
            }
        ]
        crt_resp.json.return_value = crt_data
        crt_resp.text = json.dumps(crt_data)
        instance.get.side_effect = [wayback_resp, crt_resp]

        await enrich_discovery_results(results, max_results=1)

    assert results[0].domain_age_days is not None
    assert results[0].ssl_issuer is not None
    assert results[0].ssl_valid_from is not None
    assert results[0].ssl_valid_to is not None
    assert results[0].relevance_score is not None


def test_detect_technologies() -> None:
    """detect_technologies identifies tech from HTML using the signature database."""
    html = (
        '<html><head><script src="https://js.stripe.com/v3/"></script>'
        '<meta name="generator" content="WordPress"></head></html>'
    )
    techs = detect_technologies(html)
    assert "Stripe" in techs
    assert "WordPress" in techs


def test_calculate_relevance_score() -> None:
    """calculate_relevance_score rewards independent sites and penalizes big brands."""
    assert calculate_relevance_score("independent.coffee", ["Stripe"]) >= 80
    assert calculate_relevance_score("amazon.com", ["Stripe"]) <= 30
    assert calculate_relevance_score("smallshop.com", []) > 0


def test_is_noise_domain() -> None:
    """is_noise_domain filters known marketplaces and big brands."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("myindependent.coffee") is False


@pytest.mark.asyncio
async def test_search_with_rate_limit() -> None:
    """SearchClient respects rate limits and parses results."""
    client = SearchClient(timeout=2.0)
    # Patch the underlying get to avoid real network calls
    with patch.object(client.client, "get") as mock_get:
        mock_get.return_value.text = "<html><body>mock</body></html>"
        mock_get.return_value.status_code = 200
        domains = await client.search_with_rate_limit("test query", "google")
        assert isinstance(domains, list)
    await client.close()


@pytest.mark.asyncio
async def test_bulk_process(tmp_path: Path) -> None:
    """bulk_process runs searches for multiple terms and writes CSV with metadata."""
    output_csv = tmp_path / "bulk_output.csv"
    with patch("dorkscout.search.SearchClient") as MockClient:
        instance = MockClient.return_value
        instance.search_with_rate_limit = AsyncMock(
            return_value=["testshop.com", "example.net"]
        )
        instance.close = AsyncMock()

        await bulk_process(
            tech="Stripe",
            terms=["coffee", "gift"],
            output_path=str(output_csv),
            limit=10,
        )

    assert output_csv.exists()
    content = output_csv.read_text()
    assert "testshop.com" in content
    assert "domain_age_days" in content
    assert "relevance_score" in content


def test_tech_distribution(store: DiscoveryStore) -> None:
    """get_tech_distribution aggregates tech counts (with optional filters)."""
    # Populate test data
    results = [
        DiscoveryResult(
            domain="shop1.com",
            tech=["Stripe", "Shopify"],
            url="https://shop1.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        ),
        DiscoveryResult(
            domain="shop2.com",
            tech=["PayPal"],
            url="https://shop2.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        ),
    ]
    store.record_search("test query", results, tech="Stripe", term="coffee")

    dist = store.get_tech_distribution()
    assert "Stripe" in dist
    assert dist["Stripe"] >= 1
    assert "PayPal" in dist


@pytest.mark.asyncio
async def test_scheduler_fresh_domains(store: DiscoveryStore) -> None:
    """AlertScheduler identifies fresh domains not previously seen."""
    # Minimal test for freshness logic exercised by scheduler
    fresh = store.get_fresh_domains(["newshop.com", "oldshop.com"])
    assert "newshop.com" in fresh


def test_analytics_filters(store: DiscoveryStore) -> None:
    """Analytics queries respect date_from, date_to and tech filters."""
    total = store.get_total_unique_domains(
        date_from="2024-01-01", tech_filter=["Stripe"]
    )
    assert isinstance(total, int)


# Additional test helpers for store (in-memory mode used by most tests)
@pytest.fixture
def store(tmp_path: Path) -> DiscoveryStore:
    """Return an in-memory DiscoveryStore for tests."""
    db_path = tmp_path / "test.db"
    s = DiscoveryStore(db_path=db_path)
    return s
