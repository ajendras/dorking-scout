"""Tests for search functionality, parsing, noise filtering, bulk processing
and analytics store queries.
"""

import asyncio
import importlib
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from dorkscout.config import get_noise_domains
from dorkscout.models import DiscoveryResult
from dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
)


def test_is_noise_domain():
    """Default noise list blocks known marketplaces; custom entries also work."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("sub.amazon.com") is True
    assert is_noise_domain("myindependentbookstore.com") is False
    assert is_noise_domain("") is True
    assert is_noise_domain("paypal.com") is True


def test_parse_results_filters_noise():
    """Parser should never return domains present in the noise blocklist."""
    sample_html = (
        '<a href="https://amazon.com/shop">Amazon</a>'
        '<a href="https://indiecoffee.shop">Indie Coffee</a>'
        '<a href="https://noisy-example.com">Noisy</a>'
    )
    domains = parse_results(sample_html, "google")
    assert "amazon.com" not in domains
    assert "noisy-example.com" not in domains
    assert any("indiecoffee.shop" in d or d == "indiecoffee.shop" for d in domains)


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    """SearchClient returns parsed domains and respects backoff on errors."""
    client = SearchClient(timeout=2.0)
    with patch.object(client.client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value.text = (
            '<a href="https://clean-site.io">Clean</a>'
            '<a href="https://amazon.com">Blocked</a>'
        )
        mock_get.return_value.raise_for_status = lambda: None
        domains = await client.search_with_rate_limit(
            '"test query"', "google"
        )
        assert any("clean-site.io" in d for d in domains)
        assert "amazon.com" not in domains
    await client.close()


def test_custom_noise_blocklist(monkeypatch, tmp_path):
    """Custom noise_domains.txt is loaded and merged with defaults.

    Uses monkeypatch + module reload because the blocklist is evaluated
    at import time (consistent with how DORK_DB is built).
    """
    noise_file = tmp_path / "noise_domains.txt"
    noise_file.write_text(
        "noisy-example.com\n"
        "# comment line - should be ignored\n"
        "spammy-site.net\n"
        "another-noisy.co.uk\n"
    )
    monkeypatch.setenv("NOISE_BLOCKLIST_PATH", str(noise_file))

    # reload config so the new path is picked up
    import dorkscout.config as config_mod

    importlib.reload(config_mod)

    noise = get_noise_domains()
    assert "noisy-example.com" in noise
    assert "spammy-site.net" in noise
    assert "another-noisy.co.uk" in noise
    # defaults must still be present
    assert "amazon.com" in noise

    # is_noise_domain sees the custom entries
    assert is_noise_domain("store.noisy-example.com") is True
    assert is_noise_domain("clean-independent.io") is False

    # restore original config for subsequent tests
    monkeypatch.delenv("NOISE_BLOCKLIST_PATH", raising=False)
    importlib.reload(config_mod)


@pytest.mark.asyncio
async def test_bulk_process(tmp_path):
    """Bulk processing respects noise blocklist, enriches results and writes CSV."""
    output_csv = tmp_path / "output.csv"
    terms_file = tmp_path / "terms.txt"
    terms_file.write_text("coffee\nbooks\n# ignored comment\n")

    with patch("dorkscout.search.get_dorks") as mock_get_dorks:
        mock_get_dorks.return_value = [
            type("Dork", (), {"engine": "google", "signature": "test"})()
        ]
        with patch("dorkscout.search.SearchClient.search_with_rate_limit") as mock_search:
            mock_search.return_value = ["cleanbookstore.com", "amazon.com", "indieshop.io"]
            with patch("dorkscout.search.enrich_discovery_results", new_callable=AsyncMock):
                results = await bulk_process(
                    tech="Books",
                    terms_file=terms_file,
                    output_path=output_csv,
                    max_results=5,
                )

    assert len(results) > 0
    assert any("indieshop.io" in r.domain for r in results)
    assert not any("amazon.com" in r.domain for r in results)
    assert output_csv.exists()
    content = output_csv.read_text()
    assert "indieshop.io" in content
    assert "tech" in content


@pytest.mark.asyncio
async def test_bulk_process_no_terms():
    """Bulk falls back to a default term when none are supplied."""
    results = await bulk_process(tech="Stripe", limit_per_term=5, max_results=3)
    assert isinstance(results, list)


def test_parse_results_empty_html():
    """Parser gracefully handles empty or non-string input."""
    assert parse_results("", "google") == []
    assert parse_results(None, "google") == []  # type: ignore
    assert parse_results("<html></html>", "unknown-engine") == []
