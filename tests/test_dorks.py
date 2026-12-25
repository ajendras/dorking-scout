"""Tests for dork loading, query building, validation and LLM helper.

Updated to cover the restored load_dorks() implementation (caching,
deep-merge from custom dorks.json, validation) after the Pydantic
migration that caused the CI ImportError.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_dorks_json_path,
    load_dorks,
    settings,
    validate_dork_database,
)
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
)
from src.dorkscout.models import DorkPattern


def test_settings_loaded():
    assert isinstance(settings.DB_PATH, Path)
    assert len(settings.SEARCH_ENGINES) >= 3
    assert settings.REQUEST_TIMEOUT == 12.0


def test_default_dork_db_structure():
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "platforms" in DEFAULT_DORK_DB
    assert "tech_to_category" in DEFAULT_DORK_DB
    assert "Stripe" in DEFAULT_DORK_DB["tech_to_category"]


def test_get_dorks_json_path():
    path = get_dorks_json_path()
    assert isinstance(path, Path)


def test_load_dorks():
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert "tech_to_category" in dorks
    assert "Stripe" in dorks.get("payment_gateways", {})
    assert len(dorks["payment_gateways"]["Stripe"]) > 0


def test_load_dorks_is_cached():
    d1 = load_dorks()
    d2 = load_dorks()
    assert d1 is d2, "load_dorks must be cached (lru_cache maxsize=1)"


def test_validate_dork_database_valid():
    validate_dork_database(DEFAULT_DORK_DB)  # should not raise


def test_validate_dork_database_invalid():
    bad_db = {"tech_to_category": {"Foo": "bar"}}
    with pytest.raises(ValueError, match="tech_to_category"):
        validate_dork_database(bad_db)


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0
    assert any(p.tech == "Shopify" for p in patterns)


def test_build_query():
    pattern = DorkPattern(
        tech="Stripe",
        category="payment_gateways",
        pattern='"powered by stripe"',
        engine="google",
    )
    query = build_query(pattern, "coffee shop")
    assert '"powered by stripe"' in query
    assert "coffee shop" in query or '"coffee shop"' in query


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert mapping["Shopify"] == "platforms"


def test_list_all_techs():
    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert any(c["value"] == "payment_gateways" for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert any(c["value"] == "Stripe" for c in choices)


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, list)
    assert len(summary) > 0
    assert any("payment_gateways" in str(s) for s in summary)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post.side_effect = Exception(
            "Ollama unavailable"
        )
        patterns = await generate_dorks_for_tech("TestTech", num_dorks=2)
        assert len(patterns) >= 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert all(p.tech == "TestTech" for p in patterns)


def test_custom_dork_merge(tmp_path: Path):
    custom_dorks = {
        "platforms": {
            "CustomCMS": ['"powered by customcms"', "inurl:customcms"]
        },
        "tech_to_category": {"CustomCMS": "platforms"},
    }
    dorks_file = tmp_path / "dorks.json"
    dorks_file.write_text(json.dumps(custom_dorks))
    with patch("src.dorkscout.config.get_dorks_json_path", return_value=dorks_file):
        merged = load_dorks()
        assert "CustomCMS" in merged.get("platforms", {})
        assert merged["tech_to_category"].get("CustomCMS") == "platforms"
