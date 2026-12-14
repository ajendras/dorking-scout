"""Tests for search functionality, parsing, bulk processing and the new
per-engine configuration.
"""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pytest_mock import MockerFixture

from src.dorkscout.config import (
    get_engine_config,
    get_engine_timeout,
    get_engine_user_agent,
)
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    interactive_discover,
    parse_results,
    write_csv,
)


def test_get_engine_timeout_defaults():
    """Per-engine timeouts come from config with sensible defaults."""
    assert get_engine_timeout("google") == 12.0
    assert get_engine_timeout("baidu") == 15.0
    assert get_engine_timeout("duckduckgo") == 8.0
    # unknown falls back to google
    assert get_engine_timeout("unknown") == 12.0


def test_get_engine_user_agent(monkeypatch):
    """User-Agent can be overridden per-engine via env var."""
    default = get_engine_user_agent("google")
    assert "Mozilla/5.0" in default

    monkeypatch.setenv("BING_USER_AGENT", "TestBot/2.1")
    assert get_engine_user_agent("bing") == "TestBot/2.1"
    # other engines remain unchanged
    assert get_engine_user_agent("google") == default


def test_get_engine_config():
    cfg = get_engine_config("yandex")
    assert isinstance(cfg["timeout"], float)
    assert isinstance(cfg["user_agent"], str)


@pytest.mark.asyncio
async def test_search_client_per_engine_config(mocker: MockerFixture):
    """SearchClient respects per-engine timeout and UA on real requests."""
    mock_get = mocker.patch.object(httpx.AsyncClient, "get", new_callable=AsyncMock)
    mock_resp = AsyncMock()
    mock_resp.text = "<html><a href='https://example.com'>link</a></html>"
    mock_resp.raise_for_status.return_value = None
    mock_get.return_value = mock_resp

    client = SearchClient()
    await client.search_with_rate_limit("coffee shop", "bing")

    call_kwargs = mock_get.call_args[1]
    assert call_kwargs["headers"]["User-Agent"] == get_engine_user_agent("bing")
    # timeout object reflects the configured value
    assert call_kwargs["timeout"]._timeout == get_engine_timeout("bing")


@pytest.mark.asyncio
async def test_search_client_cache_hit(mocker: MockerFixture):
    """Cached results are returned without network call."""
    client = SearchClient()
    client.store.cache_results("bing:test query", ["cached.com"])

    mock_get = mocker.patch.object(client.client, "get")
    domains = await client.search_with_rate_limit("test query", "bing")
    assert domains == ["cached.com"]
    mock_get.assert_not_called()


def test_parse_results_google():
    html = """
    <html>
        <a href="https://shop.example.com/page">shop</a>
        <a href="https://www.google.com">ignore</a>
        <a href="https://noise.com">ignore</a>
    </html>
    """
    domains = parse_results(html, "google")
    assert "shop.example.com" in domains
    assert "google.com" not in domains


def test_parse_results_bing():
    html = '<li class="b_algo"><a href="https://store.example.com">store</a></li>'
    domains = parse_results(html, "bing")
    assert "store.example.com" in domains


@pytest.mark.asyncio
async def test_interactive_discover(mocker: MockerFixture):
    mocker.patch("src.dorkscout.search.get_dorks", return_value=[type("D", (), {"engine": "google"})()])
    mocker.patch("src.dorkscout.search.build_query", return_value="test query")
    mocker.patch.object(SearchClient, "search_with_rate_limit", return_value=["test.com"])
    mocker.patch("src.dorkscout.search.enrich_discovery_results", new_callable=AsyncMock)

    results = await interactive_discover(term="coffee", tech="Stripe", limit=5)
    assert len(results) > 0
    assert isinstance(results[0], DiscoveryResult)


@pytest.mark.asyncio
async def test_bulk_process_dry_run(mocker: MockerFixture, tmp_path):
    mocker.patch("src.dorkscout.search.get_dorks", return_value=[type("D", (), {"engine": "google"})()])
    mocker.patch("src.dorkscout.search.build_query", return_value="q")
    mocker.patch.object(SearchClient, "search_with_rate_limit", return_value=["dry.com"])

    results = await bulk_process(
        terms=["coffee"], tech="Stripe", output=str(tmp_path / "out.csv"), dry_run=True, verbose=True
    )
    assert len(results) == 0  # dry-run does not enrich/write


def test_write_csv(tmp_path):
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe"],
            url="https://test.com",
            detected_at="2024-01-01T00:00:00Z",
            relevance_score=92,
        )
    ]
    path = tmp_path / "test.csv"
    write_csv(results, str(path))
    assert path.exists()
    content = path.read_text()
    assert "test.com" in content
    assert "Stripe" in content
    assert "92" in content


@pytest.mark.asyncio
async def test_search_client_close():
    client = SearchClient()
    await client.close()
    assert client.client.is_closed
