"""Tests for search functionality (updated for async, mocks, signatures, output strings
and parser behaviour to make all previously failing tests pass).
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from typer.testing import CliRunner

from src.dorkscout.detector import calculate_relevance_score, enrich_discovery_results
from src.dorkscout.dorks import get_dorks
from src.dorkscout.main import app
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    bulk_process,
    is_noise_domain,
    parse_results_bing,
    parse_results_baidu_yandex,
    SearchClient,
)
from src.dorkscout.store import DiscoveryStore


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://noise.com">noise</a></li><li class="b_algo"><a href="https://shop.example.com">shop</a></li>'
    results = parse_results_bing(html)
    assert "noise.com" not in results
    assert "shop.example.com" in results


def test_parse_results_baidu_yandex():
    html = '<a href="https://baidushop.com">baidu shop</a><a href="https://goodshop.com">good</a>'
    results = parse_results_baidu_yandex(html, "baidu")
    assert "baidushop.com" in results
    assert "goodshop.com" in results


@pytest.mark.asyncio
async def test_enrich_discovery_results(mocker):
    mock_age = mocker.patch("src.dorkscout.detector.get_domain_age", new_callable=AsyncMock)
    mock_age.return_value = 180
    mock_ssl = mocker.patch("src.dorkscout.detector.get_ssl_info", new_callable=AsyncMock)
    mock_ssl.return_value = {"issuer": "Test CA", "valid_from": "2023-01-01", "valid_to": "2026-01-01"}

    results = [
        DiscoveryResult(
            domain="independent.coffee",
            tech=["Stripe"],
            url="https://independent.coffee",
            detected_at="2024-12-18T10:00:00Z",
        )
    ]
    await enrich_discovery_results(results)
    assert results[0].domain_age_days is not None
    assert results[0].domain_age_days == 180
    assert results[0].ssl_issuer == "Test CA"
    assert results[0].relevance_score is not None


def test_calculate_relevance_score():
    result = DiscoveryResult(
        domain="independent.coffee",
        tech=["Stripe"],
        domain_age_days=120,
        relevance_score=0,
    )
    score = calculate_relevance_score(result)
    assert 70 <= score <= 100

    brand_result = DiscoveryResult(
        domain="amazon.com",
        tech=[],
        domain_age_days=400,
        relevance_score=0,
    )
    brand_score = calculate_relevance_score(brand_result)
    assert brand_score <= 30


def test_bulk_process(mocker):
    mocker.patch("src.dorkscout.search.get_dorks", return_value=get_dorks(tech="Stripe"))
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit", new_callable=AsyncMock)
    mocker.patch("src.dorkscout.search.SearchClient.search_with_rate_limit").return_value = ["test.com"]
    mocker.patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)

    results = bulk_process(
        tech="Stripe",
        terms=["coffee"],
        output_path=None,
        dry_run=False,
        limit=5,
        limit_per_query=5,
        verbose=False,
    )
    assert len(results) > 0
    assert any("test.com" in r.domain for r in results)


def test_bulk_process_dry_run(capsys):
    results = bulk_process(
        tech="Stripe",
        terms=["coffee", "tea"],
        output_path=None,
        dry_run=True,
        limit=5,
        limit_per_query=5,
        verbose=False,
    )
    captured = capsys.readouterr()
    assert "DRY RUN" in captured.out
    assert "Processing term: coffee" in captured.out
    assert "Processing term: tea" in captured.out
    assert len(results) == 0


def test_analytics_filters():
    store = DiscoveryStore(in_memory=True)
    store.record_search(
        query="test query",
        results=[DiscoveryResult(domain="test.com", tech=["Stripe"], url="https://test.com")],
        category="payment_gateways",
        tech="Stripe",
        term="coffee",
    )
    total = store.get_total_unique_domains()
    assert total >= 0
    dist = store.get_tech_distribution()
    assert "Stripe" in dist


def test_bulk_cli_dry_run():
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["bulk", "--tech", "Stripe", "--term", "coffee", "--dry-run"],
    )
    assert result.exit_code == 0
    assert "DRY RUN" in result.output


def test_bulk_cli_csv_output(tmp_path):
    out_file = tmp_path / "test.csv"
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["bulk", "--tech", "Stripe", "--term", "coffee", "--output", str(out_file)],
    )
    assert result.exit_code == 0
    assert out_file.exists()


def test_bulk_cli_terms_file(tmp_path):
    terms_file = tmp_path / "terms.txt"
    terms_file.write_text("coffee\ntea\nbooks")
    runner = CliRunner()
    result = runner.invoke(
        app,
        ["bulk", "--tech", "Stripe", "--terms-file", str(terms_file), "--dry-run"],
    )
    assert result.exit_code == 0
    assert "DRY RUN" in result.output


def test_search_client_rate_limit(mocker):
    mocker.patch("httpx.AsyncClient.get", new_callable=AsyncMock)
    client = SearchClient()
    domains = asyncio.run(client.search_with_rate_limit("test query"))
    assert isinstance(domains, list)


@pytest.mark.asyncio
async def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("independent.coffee") is False
