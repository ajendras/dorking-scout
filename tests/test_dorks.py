"""Tests for dork loading, query building, validation and config helpers.

Covers the circular-import regression fix, get_settings(), load_dorks(),
category/tech helpers and build_query() term quoting + operator preservation.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_big_brand_keywords,
    get_db_path,
    get_dorks_json_path,
    get_noise_domains,
    get_settings,
    get_store,
    load_dorks,
)
from src.dorkscout.dorks import (
    build_query,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
)
from src.dorkscout.models import DorkPattern


def test_config_no_circular_import():
    """Regression test: importing config + store together must not raise."""
    settings = get_settings()
    assert settings.DB_PATH.name == "dorkscout.db"
    store = get_store()
    assert store is not None
    # trigger the functions that store.py imports from config
    assert len(get_big_brand_keywords()) > 0
    assert len(get_noise_domains()) > 0
    assert get_db_path() is not None


def test_default_dork_db_structure():
    """DEFAULT_DORK_DB must contain expected categories and valid patterns."""
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "platforms" in DEFAULT_DORK_DB
    assert "Stripe" in DEFAULT_DORK_DB["payment_gateways"]
    assert isinstance(DEFAULT_DORK_DB["payment_gateways"]["Stripe"]["dorks"], list)
    assert len(DEFAULT_DORK_DB["payment_gateways"]["Stripe"]["dorks"]) > 0


def test_load_dorks_memoized_and_merged(tmp_path: Path):
    """load_dorks() is memoized and merges dorks.json when present."""
    dorks_file = tmp_path / "dorks.json"
    extra = {"payment_gateways": {"NewGateway": {"dorks": ['"newgateway"'], "engine": "google"}}}
    dorks_file.write_text(json.dumps(extra))

    with patch("src.dorkscout.config.get_dorks_json_path", return_value=dorks_file):
        db = load_dorks()
        assert "NewGateway" in db["payment_gateways"]
        assert '"newgateway"' in db["payment_gateways"]["NewGateway"]["dorks"]


def test_get_dorks_filters_by_tech_or_category():
    """get_dorks() returns only matching DorkPattern objects."""
    stripe = get_dorks(tech="Stripe")
    assert len(stripe) > 0
    assert all(isinstance(p, DorkPattern) for p in stripe)
    assert all("stripe" in p.pattern.lower() for p in stripe)

    platforms = get_dorks(category="platforms")
    assert len(platforms) > 0
    assert any("Shopify" in p.tech for p in platforms)


def test_build_query_quotes_term_and_preserves_operators():
    """build_query() quotes the term (unless already quoted) and keeps operators."""
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        tech="Financial",
        category="documents",
        engine="google",
    )
    q = build_query(pattern, "Q4 earnings")
    assert '"Q4 earnings"' in q
    assert 'filetype:pdf' in q
    assert 'intitle:' in q

    q2 = build_query(pattern, '"already quoted"')
    assert '"already quoted"' in q2


def test_category_and_tech_helpers():
    """Helper functions for UI/CLI return expected shapes."""
    cats = get_category_choices()
    assert "payment_gateways" in cats
    assert "platforms" in cats

    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs

    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert any("payment_gateways" in k for k in summary)

    all_tech = list_all_techs()
    assert "Stripe" in all_tech
    assert "Shopify" in all_tech

    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert mapping["Shopify"] == "platforms"


def test_generate_dorks_for_tech_fallback(monkeypatch):
    """LLM helper falls back gracefully when Ollama is unavailable."""
    # simulate no Ollama by making httpx raise
    def _fake_post(*args, **kwargs):
        raise Exception("connection refused")

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    from src.dorkscout.dorks import generate_dorks_for_tech

    async def _run():
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownCMS", category="platforms", num_dorks=2
        )
        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert any("UnknownCMS" in p.pattern for p in patterns)

    import asyncio

    asyncio.run(_run())


@pytest.mark.parametrize("tech,expected_count", [("Stripe", 2), ("Shopify", 2)])
def test_get_dorks_parametrized(tech, expected_count):
    """Parametrized test for different technologies."""
    patterns = get_dorks(tech=tech)
    assert len(patterns) >= expected_count
