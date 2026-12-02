"""Tests for search.py — parsing, noise filtering, bulk processing,
enrichment and the new --verbose / --dry-run CLI flags.
"""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
)


def test_parse_results_google():
    html = '<a href="https://example.com/page">link</a><a href="/url?q=https://shop.test">shop</a>'
    domains = parse_results(html, "google")
    assert "example.com" in domains
    assert "shop.test" in domains


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://stripe.test/checkout">pay</a></li>'
    domains = parse_results(html, "bing")
    assert "stripe.test" in domains


def test_is_noise_domain():
    assert is_noise_domain("amazon.com")
    assert is_noise_domain("shopify.com/cart")
    assert not is_noise_domain("independentcoffee.shop")


@pytest.mark.asyncio
async def test_search_with_rate_limit():
    client = SearchClient(timeout=1.0)
    with patch.object(client.client, "get", new_callable=AsyncMock) as mock_get:
        mock_get.return_value.text = '<a href="https://demo.site">demo</a>'
        mock_get.return_value.raise_for_status = MagicMock()
        domains = await client.search_with_rate_limit("test query", "google")
        assert "demo.site" in domains
    await client.close()


@pytest.mark.asyncio
async def test_bulk_process_basic(tmp_path: Path):
    output = tmp_path / "output.csv"
    terms = ["coffee", "books"]

    with patch("src.dorkscout.search.get_dorks") as mock_dorks, patch(
        "src.dorkscout.search.SearchClient"
    ) as mock_client_cls, patch(
        "src.dorkscout.search.detect_technologies", return_value=["Stripe"]
    ), patch(
        "src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock
    ) as mock_enrich:
        mock_dorks.return_value = [
            MagicMock(engine="google", signature="test signature")
        ]
        mock_client = mock_client_cls.return_value
        mock_client.search_with_rate_limit = AsyncMock(
            return_value=["coffee-demo.com", "bookstore.example"]
        )
        mock_client.close = AsyncMock()

        await bulk_process(
            tech="Stripe",
            terms=terms,
            output=output,
            limit=10,
            verbose=False,
            dry_run=False,
        )

        assert output.exists()
        content = output.read_text()
        assert "coffee-demo.com" in content
        assert "bookstore.example" in content
        mock_enrich.assert_called_once()
        mock_client.close.assert_awaited()


@pytest.mark.asyncio
async def test_bulk_process_dry_run(capsys: pytest.CaptureFixture[str]):
    terms = ["gift cards"]
    output = Path("/tmp/should-not-exist.csv")

    with patch("src.dorkscout.search.get_dorks") as mock_dorks:
        mock_dorks.return_value = [MagicMock(engine="google", signature="sig")]

        await bulk_process(
            tech="PayPal",
            terms=terms,
            output=output,
            verbose=True,
            dry_run=True,
        )

    captured = capsys.readouterr()
    assert "DRY-RUN" in captured.out
    assert "Would query" in captured.out
    assert "gift-cards-demo.example.com" in captured.out
    assert not output.exists()


@pytest.mark.asyncio
async def test_bulk_process_verbose_progress(capsys: pytest.CaptureFixture[str]):
    # tqdm progress bar is disabled in tests by default; we just verify extra logs
    terms = ["shoes"]

    with patch("src.dorkscout.search.get_dorks") as mock_dorks, patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["indie-shoes.store"],
    ), patch("src.dorkscout.search.enrich_discovery_results", AsyncMock()):
        mock_dorks.return_value = [MagicMock(engine="bing", signature="sig")]

        await bulk_process(
            category="niches",
            terms=terms,
            output=Path("/tmp/test.csv"),
            verbose=True,
            dry_run=False,
        )

    captured = capsys.readouterr()
    assert "Term: shoes" in captured.out
    assert "Query (bing)" in captured.out


def test_bulk_process_no_terms_raises():
    with pytest.raises(ValueError):
        asyncio.run(
            bulk_process(tech="Stripe", terms=[], dry_run=True)  # type: ignore[arg-type]
        )
