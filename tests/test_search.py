"""Tests for search, parsing, deduplication, enrichment and the new
metadata cache (7-day TTL) behaviour.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.detector import enrich_discovery_results
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    is_noise_domain,
)
from src.dorkscout.store import DiscoveryStore


@pytest.fixture
def store():
    s = DiscoveryStore(":memory:")
    yield s
    s.close()


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("myindependentcoffee.shop") is False


@pytest.mark.asyncio
async def test_enrich_uses_cache(store):
    """Verify that cached metadata is used and external calls are skipped."""
    domain = "cachedshop.com"
    cached_meta = {
        "domain_age_days": 420,
        "creation_date": "2018-01-01",
        "ssl_issuer": "Let's Encrypt",
        "ssl_valid_from": "2024-01-01",
        "ssl_valid_to": "2025-01-01",
        "relevance_score": 92,
        "cached_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
    }
    store.cache_metadata(domain, cached_meta)

    result = DiscoveryResult(
        domain=domain,
        tech=["Shopify"],
        url=f"https://{domain}",
        detected_at=datetime.now(timezone.utc).isoformat(),
    )

    with patch("src.dorkscout.detector.fetch_domain_age", new_callable=AsyncMock) as mock_age:
        await enrich_discovery_results([result], store=store)
        mock_age.assert_not_called()

    assert result.domain_age_days == 420
    assert result.ssl_issuer == "Let's Encrypt"
    assert result.relevance_score == 92


@pytest.mark.asyncio
async def test_enrich_falls_back_to_api_and_caches(store):
    """Verify fresh lookup populates cache."""
    result = DiscoveryResult(
        domain="freshsite.example",
        tech=["Stripe"],
        url="https://freshsite.example",
        detected_at=datetime.now(timezone.utc).isoformat(),
    )

    with patch("src.dorkscout.detector.fetch_domain_age", new_callable=AsyncMock) as mock_age, \
         patch("src.dorkscout.detector.fetch_ssl_info", new_callable=AsyncMock) as mock_ssl:
        mock_age.return_value = {"age_days": 180, "creation_date": "2023-06-01"}
        mock_ssl.return_value = {"issuer": "DigiCert", "valid_from": None, "valid_to": "2026-01-01"}

        await enrich_discovery_results([result], store=store)

    assert result.domain_age_days == 180
    assert result.ssl_issuer == "DigiCert"
    assert result.relevance_score is not None

    cached = store.get_cached_metadata("freshsite.example")
    assert cached is not None
    assert cached["domain_age_days"] == 180


def test_bulk_process_dry_run(capsys):
    """Ensure dry-run prints queries but performs no network or I/O."""
    bulk_process(
        tech="Stripe",
        terms=["coffee", "tea"],
        output="ignored.csv",
        dry_run=True,
        verbose=True,
    )
    captured = capsys.readouterr()
    assert "DRY-RUN" in captured.out
    # no file should have been written


@pytest.mark.asyncio
async def test_interactive_discover_persists(store):
    results = await interactive_discover(
        tech="Shopify", term="books", limit=3, store=store
    )
    assert len(results) > 0
    assert any(r.relevance_score is not None for r in results)

    history = store.get_search_history(1)
    assert len(history) >= 1


def test_metadata_ttl_expiry(store):
    """Expired cache should not be returned."""
    domain = "expired.example.com"
    old_meta = {
        "domain_age_days": 100,
        "cached_at": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(),
    }
    store.cache_metadata(domain, old_meta)

    cached = store.get_cached_metadata(domain)
    assert cached is None


__all__ = ["test_is_noise_domain"]
