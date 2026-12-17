"""Tests for dorks.py, config loading, query building, validation and LLM helper.

Covers the new Pydantic settings, DORKS_JSON_PATH compatibility, category/tech
filtering, build_query() (quoting + operator preservation), get_dork_summary(),
get_category_choices(), get_tech_choices_for_category() and generate_dorks_for_tech().
"""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    settings,
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    load_dorks,
    get_dorks_json_path,
)
from src.dorkscout.dorks import (
    get_dorks,
    build_query,
    list_all_techs,
    get_dork_summary,
    get_category_choices,
    get_tech_choices_for_category,
    generate_dorks_for_tech,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_settings_loaded():
    """Pydantic settings are instantiated with defaults and env support."""
    assert settings.db_path.name == "dorkscout.db"
    assert settings.dorks_json_path.name == "dorks.json"
    assert not settings.enable_api_key_auth
    assert "google" in settings.engines
    assert settings.engines["google"].timeout == 12.0
    assert len(settings.big_brand_keywords) > 5


def test_dorks_json_path_compatibility():
    """DORKS_JSON_PATH constant is exported and respects config directory."""
    assert isinstance(DORKS_JSON_PATH, Path)
    assert DORKS_JSON_PATH.name == "dorks.json"
    # get_dorks_json_path is alias for compatibility
    assert get_dorks_json_path() == DORKS_JSON_PATH


def test_default_dork_db_structure():
    """DEFAULT_DORK_DB contains required top-level keys and example techs."""
    assert "categories" in DEFAULT_DORK_DB
    assert "tech_to_category" in DEFAULT_DORK_DB
    assert "Stripe" in DEFAULT_DORK_DB["tech_to_category"]
    assert "Shopify" in DEFAULT_DORK_DB["tech_to_category"]
    assert "payment_gateways" in DEFAULT_DORK_DB["categories"]
    assert "platforms" in DEFAULT_DORK_DB["categories"]


def test_load_dorks():
    """load_dorks returns a deep copy with validation."""
    db = load_dorks()
    assert "categories" in db
    assert isinstance(db, dict)


def test_load_dorks_merges_user_file(tmp_path: Path):
    """User dorks.json is deep-merged when present."""
    user_file = tmp_path / "dorks.json"
    user_file.write_text(json.dumps({
        "categories": {
            "payment_gateways": {
                "techs": {
                    "NewGateway": {"dorks": [{"pattern": "newgateway", "engine": "google"}]}
                }
            }
        },
        "tech_to_category": {"NewGateway": "payment_gateways"}
    }))
    with patch("src.dorkscout.config.get_dorks_json_path", return_value=user_file):
        db = load_dorks()
    assert "NewGateway" in db["categories"]["payment_gateways"]["techs"]
    assert "NewGateway" in db["tech_to_category"]


def test_get_dorks_by_tech():
    """get_dorks(tech=...) returns list of DorkPattern."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert patterns[0].engine in ("google", "bing", "duckduckgo")


def test_get_dorks_by_category():
    """get_dorks(category=...) returns patterns for all techs in category."""
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0
    assert any("Shopify" in str(p) for p in patterns)


def test_get_dorks_invalid_raises():
    """ValueError on unknown tech or category."""
    with pytest.raises(ValueError):
        get_dorks(tech="NonExistentTech123")


def test_build_query():
    """build_query quotes the term and preserves advanced operators."""
    dork = DorkPattern(pattern='filetype:pdf intitle:"report"', engine="google")
    query = build_query(dork, "financial analysis")
    assert '"financial analysis"' in query
    assert "filetype:pdf" in query
    assert "intitle:" in query


def test_build_query_already_quoted():
    """Term already surrounded by quotes is left unchanged."""
    dork = DorkPattern(pattern="inurl:shop", engine="google")
    query = build_query(dork, '"exact phrase"')
    assert '"exact phrase"' in query


def test_list_all_techs():
    """list_all_techs returns every tech across categories."""
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_dork_summary():
    """get_dork_summary returns counts per category."""
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0
    assert summary["payment_gateways"]["dork_count"] > 0


def test_get_category_choices():
    """get_category_choices returns list suitable for questionary."""
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert any("payment_gateways" in str(c) for c in choices)


def test_get_tech_choices_for_category():
    """get_tech_choices_for_category returns techs for a category."""
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices
    assert "PayPal" in choices


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """LLM helper returns validated DorkPattern list (mocked)."""
    mock_response = {
        "response": json.dumps({
            "dorks": [
                {"pattern": '"newtech" OR inurl:newtech', "engine": "google"},
                {"pattern": 'intitle:"newtech"', "engine": "bing"}
            ]
        })
    }
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value.json.return_value = mock_response
        patterns = await generate_dorks_for_tech(
            tech_name="NewTech",
            category="platforms",
            num_dorks=2
        )
    assert len(patterns) == 2
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert patterns[0].engine == "google"


@pytest.mark.asyncio
async def test_generate_dorks_fallback_on_error():
    """Fallback generic dork when Ollama is unavailable."""
    with patch("httpx.AsyncClient.post", side_effect=Exception("ollama down")):
        patterns = await generate_dorks_for_tech("MissingTech", "niches", 1)
    assert len(patterns) == 1
    assert "MissingTech" in patterns[0].pattern


def test_validate_dork_database():
    """validate_dork_database runs without error on DEFAULT_DORK_DB."""
    db = load_dorks()
    # Should not raise
    validate_dork_database(db)


def test_settings_validation_error_on_bad_timeout():
    """Pydantic validates constraints (negative timeout raises)."""
    with pytest.raises(ValidationError):
        EngineSettings(timeout=-1)
