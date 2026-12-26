"""Tests for dork loading, validation, query building and helpers."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, get_settings
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_default_database():
    """The default DB must pass validation (this was failing in CI)."""
    validate_dork_database(DEFAULT_DORK_DB)


def test_dorkpattern_fields_are_populated():
    """DorkPattern instances must contain category and tech (root cause fix)."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    p = patterns[0]
    assert isinstance(p, DorkPattern)
    assert p.category == "payment_gateways"
    assert p.tech == "Stripe"
    assert p.pattern
    assert p.engine in ("google", "bing", "duckduckgo", "baidu", "yandex")


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 2
    techs = {p.tech for p in patterns}
    assert "Shopify" in techs
    assert "WooCommerce" in techs


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Coffee")
    assert len(patterns) == 1
    assert patterns[0].category == "niches"


def test_build_query_quotes_term():
    patterns = get_dorks(tech="Shopify")
    query = build_query(patterns[0], "coffee shop")
    assert '"coffee shop"' in query
    assert patterns[0].pattern in query


def test_build_query_preserves_operators():
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        category="documents",
        tech="Reports",
    )
    query = build_query(pattern, "financial")
    assert 'filetype:pdf intitle:"report"' in query
    assert '"financial"' in query


def test_get_category_choices():
    choices = get_category_choices()
    assert set(choices) == {"payment_gateways", "platforms", "niches", "documents"}


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices
    assert "PayPal" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert len(summary) >= 4
    stripe_entry = next((s for s in summary if s["technology"] == "Stripe"), None)
    assert stripe_entry is not None
    assert stripe_entry["dorks"] >= 1


def test_list_all_techs():
    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs
    assert "Coffee" in techs


def test_load_dorks_caching():
    db1 = load_dorks()
    db2 = load_dorks()
    assert db1 is db2  # same cached object


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """Test fallback when Ollama is unavailable."""
    with patch("httpx.AsyncClient.post", side_effect=Exception("Ollama down")):
        patterns = await generate_dorks_for_tech(
            tech_name="AcmePay", category="payment_gateways", num_dorks=2
        )
    assert len(patterns) == 2
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "AcmePay" for p in patterns)
    assert all(p.category == "payment_gateways" for p in patterns)


def test_tech_to_category_mapping():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert mapping["Shopify"] == "platforms"
    assert mapping.get("Reports") == "documents"


def test_custom_dorks_merge(tmp_path: Path):
    """Custom JSON is deep-merged and validated."""
    custom_file = tmp_path / "custom.json"
    custom_file.write_text(
        json.dumps(
            {
                "payment_gateways": {
                    "Stripe": [
                        {"pattern": 'inurl:stripe checkout', "engine": "google"}
                    ]
                }
            }
        )
    )
    # override via settings for this test
    settings = get_settings()
    original_path = settings.DORKS_JSON_PATH
    settings.DORKS_JSON_PATH = custom_file
    try:
        db = load_dorks()
        assert any(
            "checkout" in p.pattern
            for p in get_dorks(tech="Stripe")
        )
        validate_dork_database(db)
    finally:
        settings.DORKS_JSON_PATH = original_path
