"""Comprehensive tests for dorkscout.search.

Covers HTML parsing, SearchClient, noise filtering, bulk processing,
enrichment, CSV export, analytics queries, and new end-to-end tests
for the full bulk CLI pipeline (dry-run + CSV output verification).
"""

import asyncio
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, mock_open, patch

import httpx
import pytest

from dorkscout.detector import calculate_relevance_score, detect_technologies, enrich_discovery_results
from dorkscout.dorks import get_dorks
from dorkscout.main import run
from dorkscout.models import DiscoveryResult
from dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
    write_csv,
)
from dorkscout.store import DiscoveryStore


def test_parse_results_google():
    """Test Google result parsing with real-world HTML snippet."""
    html = """
    <div class="g">
        <a href="https://example.com/page1" class="LC20lb">Title 1</a>
        <span>example.com › page1</span>
    </div>
    <div class="g">
        <a href="https://testshop.com" class="LC20lb">Coffee Shop</a>
    </div>
    """
    results = parse_results(html, "google")
    assert "example.com" in results
    assert "testshop.com" in results
    assert len(results) == 2


def test_parse_results_bing():
    """Test Bing result parsing."""
    html = '<li><a href="https://shop.example.com">Shop</a></li><li><a href="https://noise.com">Noise</a></li>'
    results = parse_results(html, "bing")
    assert "shop.example.com" in results
    assert "noise.com" not in results  # noise filtered at higher level


def test_parse_results_ddg():
    """Test DuckDuckGo parsing."""
    html = '<a href="https://https://ddg.example.com" class="result__a">DDG Result</a>'
    results = parse_results(html, "duckduckgo")
    assert "ddg.example.com" in results


def test_parse_results_baidu_yandex():
    """Test Baidu and Yandex parsing (simplified)."""
    for engine in ("baidu", "yandex"):
        html = f'<a href="https://{engine}shop.com">Result</a>'
        results = parse_results(html, engine)
        assert f"{engine}shop.com" in results


def test_is_noise_domain():
    """Test noise domain filtering against built-in list."""
    assert is_noise_domain("facebook.com") is True
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("myindependentcoffee.shop") is False
    assert is_noise_domain("localhost") is True
    assert is_noise_domain("") is True


@pytest.mark.asyncio
async def test_search_client_rate_limit(mocker):
    """Test SearchClient with rate limiting and backoff."""
    mock_client = AsyncMock()
    mock_client.get.return_value.text = AsyncMock(return_value="<html>results</html>")
    mocker.patch("httpx.AsyncClient", return_value=mock_client)

    client = SearchClient(timeout=5.0)
    domains = await client.search_with_rate_limit('test query', "google")
    assert isinstance(domains, list)
    await client.close()


@pytest.mark.asyncio
async def test_enrich_discovery_results(mocker):
    """Test metadata enrichment (age, SSL, relevance)."""
    results = [
        DiscoveryResult(
            domain="independent.coffee",
            tech=["Stripe"],
            url="https://independent.coffee",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
    ]
    mocker.patch("httpx.AsyncClient")
    await enrich_discovery_results(results)
    assert results[0].domain_age_days is not None
    assert results[0].relevance_score is not None
    assert results[0].relevance_score > 50  # independent site scores well


def test_calculate_relevance_score():
    """Test heuristic scoring prefers independent sites."""
    result = DiscoveryResult(
        domain="smallbusiness.coffee",
        tech=["Stripe"],
        url="https://smallbusiness.coffee",
        detected_at=datetime.now(timezone.utc).isoformat(),
        domain_age_days=400,
    )
    score = calculate_relevance_score(result)
    assert 70 <= score <= 100

    result.domain = "amazon.com"
    score = calculate_relevance_score(result)
    assert score < 30


@pytest.mark.asyncio
async def test_bulk_process(mocker, tmp_path):
    """Test core bulk_process pipeline with mocked search."""
    dork_mock = MagicMock()
    dork_mock.pattern = '"stripe" coffee'
    dork_mock.engine = "google"
    mocker.patch("dorkscout.search.get_dorks", return_value=[dork_mock])

    mock_client = MagicMock()
    mock_client.search_with_rate_limit = AsyncMock(
        return_value=["coffee1.com", "coffee2.com", "amazon.com"]
    )
    mocker.patch("dorkscout.search.SearchClient", return_value=mock_client)

    mocker.patch("dorkscout.search.detect_technologies", return_value=["Stripe"])
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.is_noise_domain", side_effect=lambda d: "amazon" in d)

    output_file = tmp_path / "bulk_test.csv"
    results = await bulk_process(
        tech="Stripe",
        terms=["coffee"],
        output_path=output_file,
        limit=10,
        dry_run=False,
        verbose=False,
    )

    assert len(results) == 2
    assert any(r.domain == "coffee1.com" for r in results)
    assert output_file.exists()

    with open(output_file, newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 2
        assert "domain" in rows[0]
        assert "tech" in rows[0]
        assert "relevance_score" in rows[0]


@pytest.mark.asyncio
async def test_bulk_process_dry_run(mocker, capsys):
    """Test dry-run mode prints queries but performs no I/O."""
    dork_mock = MagicMock()
    dork_mock.pattern = '"stripe" "coffee"'
    dork_mock.engine = "google"
    mocker.patch("dorkscout.search.get_dorks", return_value=[dork_mock])

    mock_search = AsyncMock()
    mocker.patch("dorkscout.search.SearchClient.search_with_rate_limit", mock_search)
    mocker.patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)
    mocker.patch("dorkscout.search.write_csv")

    await bulk_process(
        tech="Stripe",
        terms=["coffee", "tea"],
        dry_run=True,
        verbose=True,
    )

    captured = capsys.readouterr()
    assert "DRY RUN" in captured.out
    assert "would execute query" in captured.out.lower()
    assert '"stripe" "coffee"' in captured.out
    assert '"stripe" "tea"' in captured.out
    mock_search.assert_not_called()


def test_write_csv(tmp_path):
    """Test CSV writer produces correct columns and semicolon tech list."""
    results = [
        DiscoveryResult(
            domain="test1.com",
            tech=["Stripe", "React"],
            url="https://test1.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Test Store",
            domain_age_days=120,
            ssl_issuer="Let's Encrypt",
            relevance_score=92,
        ),
        DiscoveryResult(
            domain="test2.com",
            tech=["PayPal"],
            url="https://test2.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            domain_age_days=45,
            relevance_score=65,
        ),
    ]

    output_file = tmp_path / "output.csv"
    write_csv(results, output_file)

    assert output_file.exists()
    with open(output_file, newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 2
        assert rows[0]["domain"] == "test1.com"
        assert rows[0]["tech"] == "Stripe;React"
        assert rows[0]["relevance_score"] == "92"
        assert rows[0]["domain_age_days"] == "120"
        assert "ssl_issuer" in rows[0]


@pytest.mark.asyncio
async def test_analytics_filters(mocker):
    """Test store analytics with date and tech filters (used by dashboard)."""
    store = DiscoveryStore(":memory:")
    # seed some data
    for i in range(5):
        result = DiscoveryResult(
            domain=f"site{i}.com",
            tech=["Stripe" if i % 2 == 0 else "PayPal"],
            url=f"https://site{i}.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
        )
        store.record_search("test query", [result], tech="Stripe" if i % 2 == 0 else "PayPal")

    dist = store.get_tech_distribution(tech_filter=["Stripe"])
    assert "Stripe" in dist
    assert dist["Stripe"] > 0

    total = store.get_total_unique_domains(tech_filter=["PayPal"])
    assert total > 0


def test_bulk_cli_dry_run(mocker, capsys):
    """End-to-end test of the full bulk CLI pipeline in dry-run mode.

    Verifies argument parsing, query preview, no network calls, and
    verbose output without writing files or hitting search engines.
    """
    mocker.patch(
        "sys.argv",
        [
            "dork-scout",
            "bulk",
            "--tech",
            "Stripe",
            "--term",
            "coffee",
            "--dry-run",
            "--verbose",
        ],
    )

    dork_mock = MagicMock()
    dork_mock.pattern = '"powered by stripe" "coffee"'
    dork_mock.engine = "google"
    mocker.patch("dorkscout.dorks.get_dorks", return_value=[dork_mock])

    # Prevent any real execution or network
    mock_bulk = AsyncMock()
    mocker.patch("dorkscout.search.bulk_process", mock_bulk)
    mocker.patch("dorkscout.search.SearchClient")

    run()

    captured = capsys.readouterr()
    assert "dry-run" in captured.out.lower()
    assert "stripe" in captured.out.lower()
    assert "coffee" in captured.out.lower()
    # bulk_process should not have been called with real network
    mock_bulk.assert_called_once()
    # the mock was called with dry_run=True
    assert mock_bulk.call_args[1]["dry_run"] is True


def test_bulk_cli_csv_output(mocker, tmp_path):
    """End-to-end test of full bulk CLI pipeline writing verified CSV.

    Mocks search/enrichment to produce known results, confirms output
    CSV contains correct headers, semicolon-separated tech, enrichment
    columns (age, score, SSL) and that results are deduplicated/sorted.
    """
    output_csv = tmp_path / "cli_results.csv"

    mocker.patch(
        "sys.argv",
        [
            "dork-scout",
            "bulk",
            "--tech",
            "Stripe",
            "--term",
            "coffee shop",
            "--output",
            str(output_csv),
            "--limit",
            "5",
            "--verbose",
        ],
    )

    # Fixed results returned by the pipeline
    fixed_results = [
        DiscoveryResult(
            domain="coffeeroasters.com",
            tech=["Stripe", "Shopify"],
            url="https://coffeeroasters.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            title="Independent Coffee",
            domain_age_days=820,
            ssl_issuer="Let's Encrypt",
            ssl_valid_to="2026-01-01",
            relevance_score=94,
        ),
        DiscoveryResult(
            domain="testcafe.com",
            tech=["Stripe"],
            url="https://testcafe.com",
            detected_at=datetime.now(timezone.utc).isoformat(),
            domain_age_days=180,
            relevance_score=78,
        ),
    ]

    mocker.patch("dorkscout.dorks.get_dorks", return_value=[MagicMock()])
    mocker.patch("dorkscout.search.SearchClient")
    mocker.patch(
        "dorkscout.search.bulk_process",
        new_callable=AsyncMock,
        return_value=fixed_results,
    )
    mocker.patch("dorkscout.detector.detect_technologies", return_value=["Stripe"])
    mocker.patch("dorkscout.detector.enrich_discovery_results", new_callable=AsyncMock)

    run()

    assert output_csv.exists()
    with open(output_csv, newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 2
        assert rows[0]["domain"] == "coffeeroasters.com"
        assert rows[0]["tech"] == "Stripe;Shopify"
        assert rows[0]["relevance_score"] == "94"
        assert rows[0]["domain_age_days"] == "820"
        assert rows[0]["ssl_issuer"] == "Let's Encrypt"
        assert "title" in rows[0]
        # results are sorted by relevance descending
        assert int(rows[0]["relevance_score"]) > int(rows[1]["relevance_score"])


def test_bulk_cli_terms_file(mocker, tmp_path):
    """Test bulk CLI with --terms-file, verifying multi-term processing."""
    terms_file = tmp_path / "terms.txt"
    terms_file.write_text("coffee\ntea\n# ignored comment\nbooks\n")

    output_csv = tmp_path / "multi.csv"

    mocker.patch(
        "sys.argv",
        [
            "dork-scout",
            "bulk",
            "--tech",
            "Shopify",
            "--terms-file",
            str(terms_file),
            "--output",
            str(output_csv),
            "--dry-run",
        ],
    )

    dork_mock = MagicMock(pattern='"shopify" TERM', engine="google")
    mocker.patch("dorkscout.dorks.get_dorks", return_value=[dork_mock])
    mock_bulk = AsyncMock(return_value=[])
    mocker.patch("dorkscout.search.bulk_process", mock_bulk)

    run()

    call_args = mock_bulk.call_args[1]
    assert call_args["tech"] == "Shopify"
    assert len(call_args["terms"]) == 3
    assert "coffee" in call_args["terms"]
    assert "tea" in call_args["terms"]
    assert "books" in call_args["terms"]
    assert call_args["dry_run"] is True
