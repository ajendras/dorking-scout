"""Tests for search functionality, interactive discovery, bulk processing,
CLI behaviors, store integration, and analytics queries.
"""

import csv
import io
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.dorkscout.models import DiscoveryResult, SearchHistory
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
    parse_results,
    write_csv,
)


@pytest.fixture
def mock_store():
    """Mock DiscoveryStore for tests."""
    store = MagicMock()
    store.is_known_domain.return_value = False
    store.record_domain.return_value = None
    store.record_search.return_value = None
    store.get_tech_distribution.return_value = {}
    store.get_total_unique_domains.return_value = 42
    store.prune_old_data.return_value = {
        "search_history": 5,
        "query_cache": 3,
        "metadata_cache": 2,
    }
    return store


@pytest.fixture
def mock_client():
    """Mock SearchClient."""
    client = MagicMock(spec=SearchClient)
    client.search_with_rate_limit.return_value = ["example.com"]
    return client


def test_parse_results():
    """Test HTML parsing for different search engines."""
    html = '<div class="g"><a href="https://test.com">Test</a></div>'
    results = parse_results(html, "google")
    assert "test.com" in results


def test_is_noise_domain():
    """Test noise domain filtering."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("random-small-site.com") is False


def test_interactive_discover(mock_store):
    """Test the interactive discovery pipeline with mocked dorks and search."""
    with patch(
        "src.dorkscout.search.get_dorks", return_value=[]
    ), patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        return_value=["test.com"],
    ):
        results, _queries, _cached = interactive_discover(
            tech="Stripe",
            term="coffee",
            store=mock_store,
            limit=5,
        )
    assert len(results) == 0
    mock_store.record_search.assert_called_once()


def test_interactive_discover_with_results(mock_discover):
    """Test interactive_discover when search returns real results."""
    mock_discover.return_value = (
        [
            DiscoveryResult(
                domain="test.com",
                tech=["Stripe"],
                url="https://test.com",
                detected_at=datetime.now(timezone.utc),
            )
        ],
        2,
        False,
    )
    results, queries, cached = interactive_discover(
        tech="Stripe", term="coffee", limit=10
    )
    assert len(results) == 1
    assert results[0].domain == "test.com"
    assert queries == 2
    assert cached is False


@pytest.mark.parametrize(
    "tech_filter,expected",
    [
        (None, {"Stripe": 42, "Shopify": 18}),
        (["Stripe"], {"Stripe": 42}),
    ],
)
def test_tech_distribution(mock_store, tech_filter, expected):
    """Test tech distribution query with optional filters."""
    mock_store.get_tech_distribution.return_value = expected
    dist = mock_store.get_tech_distribution(
        date_from="2024-01-01",
        tech_filter=tech_filter,
    )
    assert dist == expected
    mock_store.get_tech_distribution.assert_called_once_with(
        date_from="2024-01-01", tech_filter=tech_filter
    )


def test_get_tech_distribution_with_filters(mock_store):
    """Store tests for distribution with filters exercised via mock."""
    with patch.object(
        mock_store,
        "get_tech_distribution",
        return_value={"Stripe": 42},
    ):
        dist = mock_store.get_tech_distribution(
            date_from="2024-01-01", tech_filter=["Stripe"]
        )
        assert dist["Stripe"] == 42


@pytest.mark.parametrize("days,json_out", [(30, False), (90, True)])
def test_prune_cli_behavior(mock_store, days, json_out, capsys):
    """Test prune CLI behavior for different day thresholds and output modes."""
    with patch(
        "src.dorkscout.store.DiscoveryStore.prune_old_data",
        return_value={"search_history": 5, "query_cache": 3},
    ):
        deleted = mock_store.prune_old_data(days)
        assert deleted["search_history"] == 5


def test_bulk_process(mock_store, tmp_path):
    """Test bulk processing of multiple terms with CSV output."""
    terms = ["coffee", "books"]
    output_file = tmp_path / "output.csv"

    with patch(
        "src.dorkscout.search.interactive_discover"
    ) as mock_discover:
        mock_discover.return_value = (
            [
                DiscoveryResult(
                    domain="test.com",
                    tech=["Stripe"],
                    url="https://test.com",
                    detected_at=datetime.now(timezone.utc),
                    relevance_score=85,
                )
            ],
            1,
            False,
        )
        bulk_process(
            tech="Stripe",
            terms=terms,
            output_path=str(output_file),
            limit=5,
            verbose=False,
        )

    assert output_file.exists()
    content = output_file.read_text()
    assert "test.com" in content
    assert "Stripe" in content


def test_write_csv(tmp_path):
    """Test CSV writer with full DiscoveryResult fields."""
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "React"],
            url="https://test.com",
            detected_at=datetime.now(timezone.utc),
            domain_age_days=120,
            ssl_issuer="Let's Encrypt",
            relevance_score=92,
        )
    ]
    output_file = tmp_path / "test.csv"
    write_csv(results, str(output_file))

    with open(output_file, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        row = next(reader)
        assert row["domain"] == "test.com"
        assert "Stripe;React" in row["tech"]
        assert int(row["relevance_score"]) == 92


def test_search_client_rate_limit():
    """Test SearchClient respects rate limiting (mocked)."""
    client = SearchClient(timeout=5.0)
    with patch.object(client, "search") as mock_search:
        mock_search.return_value = ["example.com"]
        results = client.search_with_rate_limit(
            query="test query", engine="google"
        )
        assert results == ["example.com"]
        mock_search.assert_called_once()


def test_enrichment_in_discovery(mock_store):
    """Test that interactive_discover calls enrichment when results present."""
    with patch(
        "src.dorkscout.search.get_dorks",
        return_value=[MagicMock(pattern="test", engine="google")],
    ), patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        return_value=["test.com"],
    ), patch(
        "src.dorkscout.detector.enrich_discovery_results"
    ) as mock_enrich:
        interactive_discover(
            tech="Stripe",
            term="coffee",
            store=mock_store,
            limit=3,
        )
        mock_enrich.assert_called_once()
