"""Tests for search functionality, parsing, bulk processing and advanced operators."""

import pytest
from unittest.mock import patch, AsyncMock, MagicMock
import tempfile
import csv
from pathlib import Path

from dorkscout.dorks import build_query, get_dorks
from dorkscout.models import DorkPattern, DiscoveryResult
from dorkscout.search import (
    SearchClient,
    parse_results,
    bulk_process,
    is_noise_domain,
)
from dorkscout.store import DiscoveryStore


@pytest.fixture
def mock_store():
    store = MagicMock(spec=DiscoveryStore)
    store.record_search = MagicMock()
    return store


@pytest.fixture
def mock_client():
    client = MagicMock(spec=SearchClient)
    client.search_with_rate_limit = AsyncMock(return_value=["example.com", "testshop.com"])
    client.close = AsyncMock()
    client.client = MagicMock()
    return client


def test_is_noise_domain():
    """Test noise domain filtering."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("facebook.com") is True
    assert is_noise_domain("indieshop.example.com") is False


def test_parse_results_google():
    """Test HTML parsing for Google results."""
    html = """
    <div class="g">
        <a href="https://testshop.com/page">Test Shop</a>
        <a href="https://noise.com">Noise</a>
    </div>
    """
    results = parse_results(html, "google")
    assert "testshop.com" in results
    assert "noise.com" not in results


def test_parse_results_bing():
    """Test HTML parsing for Bing results."""
    html = '<li><a href="https://goodshop.com">Good Shop</a></li>'
    results = parse_results(html, "bing")
    assert "goodshop.com" in results


@pytest.mark.asyncio
async def test_bulk_process_basic(mock_client, mock_store):
    """Test basic bulk processing with mocked search."""
    with patch("dorkscout.search.SearchClient", return_value=mock_client):
        with patch("dorkscout.search.DiscoveryStore", return_value=mock_store):
            with patch("dorkscout.search.detect_technologies", return_value=["Shopify"]):
                with patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
                    results = await bulk_process(
                        tech="Shopify",
                        terms=["coffee"],
                        limit=5,
                        verbose=False,
                        dry_run=False,
                    )
                    assert len(results) > 0
                    assert any(r.domain == "testshop.com" for r in results)


@pytest.mark.asyncio
async def test_bulk_process_with_output(tmp_path, mock_client, mock_store):
    """Test bulk with output file."""
    output_file = tmp_path / "results.csv"
    with patch("dorkscout.search.SearchClient", return_value=mock_client):
        with patch("dorkscout.search.DiscoveryStore", return_value=mock_store):
            with patch("dorkscout.search.detect_technologies", return_value=["Stripe"]):
                with patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
                    await bulk_process(
                        tech="Stripe",
                        terms=["gift"],
                        output=str(output_file),
                        limit=5,
                        verbose=False,
                        dry_run=False,
                    )
                    assert output_file.exists()
                    content = output_file.read_text()
                    assert "domain" in content
                    assert "testshop.com" in content or "example.com" in content


@pytest.mark.asyncio
async def test_parse_results_advanced_operators():
    """Additional test for advanced operators (new behaviour)."""
    dork = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        category="documents"
    )
    query = build_query(dork, "quarterly financial")
    assert 'filetype:pdf' in query
    assert 'intitle:"report"' in query
    assert '"quarterly financial"' in query

    html = """
    <html>
        <a href="https://goodcompany.com/report.pdf">Financial Report</a>
        <a href="https://marketplace.com/contract.pdf">Noise</a>
    </html>
    """
    results = parse_results(html, engine="google")
    assert len(results) >= 1
    assert "goodcompany.com" in [r for r in results if not is_noise_domain(r)]
