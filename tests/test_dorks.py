"""Tests for dork loading, query building, validation, LLM helper,
category helpers and the new API auth configuration.
"""

import json
import os
from importlib import reload
from unittest.mock import patch

import pytest

from src.dorkscout.config import (
    ENABLE_API_KEY_AUTH,
    API_KEY,
    is_api_auth_enabled,
    get_api_key,
    load_dorks,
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
    load_dorks as load_dorks_from_dorks,
)
from src.dorkscout.models import DorkPattern


def test_api_auth_disabled_by_default():
    """API auth is disabled by default for easy local use."""
    assert not ENABLE_API_KEY_AUTH
    assert is_api_auth_enabled() is False
    assert isinstance(get_api_key(), str)
    assert len(get_api_key()) > 15


def test_api_auth_enabled_via_env(monkeypatch):
    """ENABLE_API_KEY_AUTH and DORKSCOUT_API_KEY are respected."""
    monkeypatch.setenv("ENABLE_API_KEY_AUTH", "true")
    monkeypatch.setenv("DORKSCOUT_API_KEY", "test-super-secret-key-12345")
    # Reload to pick up new env values (module-level constants)
    import src.dorkscout.config as config_module
    reload(config_module)
    assert config_module.is_api_auth_enabled() is True
    assert config_module.get_api_key() == "test-super-secret-key-12345"


def test_load_dorks():
    db = load_dorks()
    assert "categories" in db
    assert "payment_gateways" in db["categories"]
    assert "dorks" in db
    assert isinstance(db["tech_to_category"], dict)


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(isinstance(d, DorkPattern) for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="platforms")
    assert len(dorks) > 0


def test_get_dorks_invalid_raises():
    with pytest.raises(ValueError):
        get_dorks(tech="UnknownTech123")


def test_build_query():
    pattern = DorkPattern(pattern='"powered by shopify"', engine="google")
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query


def test_build_query_advanced_operators():
    pattern = DorkPattern(pattern="filetype:pdf intitle:report", engine="google")
    query = build_query(pattern, "financial")
    assert "filetype:pdf" in query
    assert "intitle:report" in query
    assert '"financial"' in query


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs or len(techs) > 0


def test_get_category_choices():
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert any("payment_gateways" in str(c) for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert isinstance(choices, list)


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert "Stripe" in mapping or len(mapping) > 0


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_mocked():
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post.return_value.json.return_value = {
            "response": '[{"pattern": "inurl:testcms", "engine": "google"}]'
        }
        patterns = await generate_dorks_for_tech("TestCMS", "platforms", 1)
        assert len(patterns) == 1
        assert isinstance(patterns[0], DorkPattern)


def test_validate_dork_database():
    db = load_dorks_from_dorks()
    assert "categories" in db
    # Basic validation already performed by Pydantic in models
    for tech, patterns in db.get("dorks", {}).items():
        assert isinstance(patterns, list)
