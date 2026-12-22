"""Tests for dork loading, validation, query building and related helpers."""

import json
from pathlib import Path
from unittest.mock import patch, mock_open

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    get_tech_to_category,
    get_user_agent,
    load_dorks,
    settings,
    validate_dork_database,
)
from src.dorkscout.dorks import build_query, generate_dorks_for_tech
from src.dorkscout.models import DorkPattern


def test_get_user_agent():
    """Test that get_user_agent returns a valid string from the list."""
    ua = get_user_agent()
    assert isinstance(ua, str)
    assert "Mozilla" in ua
    # ensure it comes from our default list
    assert any(ua.startswith(default.split()[0]) for default in [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    ])


def test_settings_user_agents_override():
    """Test that USER_AGENTS env var is respected by settings."""
    with patch.dict("os.environ", {"USER_AGENTS": "CustomUA/1.0,AnotherUA/2.0"}):
        # reset cached settings
        settings.__init__()
        assert "CustomUA/1.0" in settings.user_agents
        ua = get_user_agent()
        assert ua in settings.user_agents


def test_load_dorks_caching():
    """load_dorks should be cached and return a dict with expected keys."""
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert "tech_to_category" in dorks
    assert "payment_gateways" in dorks
    # cache hit on second call
    assert load_dorks.cache_info().hits > 0


def test_validate_dork_database_valid():
    """Valid database should not raise."""
    validate_dork_database(DEFAULT_DORK_DB)


def test_validate_dork_database_missing_key():
    """Missing required key should raise ValueError."""
    bad_db = {"payment_gateways": {}}
    with pytest.raises(ValueError, match="Missing required key"):
        validate_dork_database(bad_db)


def test_get_dorks_by_tech():
    """get_dorks(tech=...) returns patterns for that tech."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(p["tech"] == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    """get_dorks(category=...) returns patterns for the category."""
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0
    assert any(p["category"] == "platforms" for p in patterns)


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert "Stripe" in mapping
    assert mapping["Stripe"] == "payment_gateways"


def test_get_category_choices():
    choices = get_category_choices()
    assert any(c["id"] == "payment_gateways" for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """Test LLM dork generation (mocked)."""
    mock_response = {
        "response": json.dumps({
            "dorks": [
                {"pattern": '"newtech" OR "powered by newtech"', "engine": "google"}
            ]
        })
    }
    with patch("httpx.AsyncClient.post", return_value=mock_response):
        patterns = await generate_dorks_for_tech(
            tech_name="NewTech", category="platforms", num_dorks=1
        )
        assert len(patterns) == 1
        assert isinstance(patterns[0], DorkPattern)


def test_build_query_with_term():
    """build_query should quote the term and combine with pattern."""
    pattern = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        tech="Shopify",
        category="platforms"
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query.lower()


def test_build_query_preserves_operators():
    """Advanced operators should be preserved when appending term."""
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        tech="documents",
        category="documents"
    )
    query = build_query(pattern, "financial")
    assert "filetype:pdf" in query
    assert "intitle:" in query
    assert '"financial"' in query


def test_custom_dorks_json_merge(tmp_path):
    """Custom dorks.json should be deep-merged into defaults."""
    custom = {
        "payment_gateways": {
            "Stripe": [{"pattern": "custom-stripe-dork", "engine": "google"}]
        },
        "tech_to_category": {"NewTech": "platforms"}
    }
    custom_file = tmp_path / "dorks.json"
    custom_file.write_text(json.dumps(custom))
    with patch.object(settings, "dorks_json_path", custom_file):
        merged = load_dorks()
        assert any(
            p["pattern"] == "custom-stripe-dork"
            for p in merged["payment_gateways"]["Stripe"]
        )
        assert "NewTech" in merged["tech_to_category"]
