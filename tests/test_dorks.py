"""Tests for dork loading, validation, query building and config helpers.

Covers the restored get_dorks_json_path after the Pydantic BaseSettings migration,
DEFAULT_DORK_DB validation, merging logic, filtering, and LLM fallback.
"""

import json
import os
from pathlib import Path
from unittest.mock import mock_open, patch

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    TECH_TO_CATEGORY,
    get_alert_config,
    get_big_brand_keywords,
    get_dorks_json_path,
    get_ollama_config,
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


def test_get_dorks_json_path_env_var():
    """get_dorks_json_path respects DORKS_JSON_PATH environment variable."""
    with patch.dict(os.environ, {"DORKS_JSON_PATH": "/custom/dorks.json"}):
        assert get_dorks_json_path() == "/custom/dorks.json"


def test_get_dorks_json_path_fallback(tmp_path):
    """Falls back to existing dorks.json in common locations."""
    dorks_file = tmp_path / "dorks.json"
    dorks_file.write_text('{"payment_gateways": {}}')
    with patch("src.dorkscout.config.Path.resolve") as mock_resolve:
        mock_resolve.return_value = dorks_file
        with patch("src.dorkscout.config.Path.exists", return_value=True):
            path = get_dorks_json_path()
            assert "dorks.json" in path


def test_settings_defaults():
    """Pydantic settings have expected defaults after migration."""
    assert settings.DB_PATH.name == "dorkscout.db"
    assert "google" in settings.SEARCH_ENGINES
    assert "amazon" in settings.BIG_BRAND_KEYWORDS
    assert isinstance(settings.ALERT_CONFIG, dict)
    assert settings.OLLAMA_MODEL == "llama3.2"


def test_validate_dork_database_valid():
    """Valid DEFAULT_DORK_DB passes validation."""
    validate_dork_database(DEFAULT_DORK_DB)


def test_validate_dork_database_invalid():
    """Invalid structure raises ValueError."""
    with pytest.raises(ValueError, match="must be a dict"):
        validate_dork_database({"bad": "data"})
    with pytest.raises(ValueError, match="must have list of dorks"):
        validate_dork_database({"payment_gateways": {"Stripe": "not-a-list"}})


def test_load_dorks_caching_and_merge(tmp_path):
    """load_dorks is cached, merges custom JSON, and validates it."""
    custom = {
        "payment_gateways": {
            "Stripe": [
                {
                    "pattern": "custom-stripe-dork",
                    "engine": "google",
                }
            ]
        }
    }
    custom_file = tmp_path / "custom_dorks.json"
    custom_file.write_text(json.dumps(custom))

    with patch("src.dorkscout.config.get_dorks_json_path", return_value=str(custom_file)):
        dorks = load_dorks()
        assert "custom-stripe-dork" in [
            p["pattern"] for p in dorks["payment_gateways"]["Stripe"]
        ]
        # cache hit returns same object
        assert load_dorks() is dorks


def test_get_dorks_filtering():
    """get_dorks filters by tech or category."""
    stripe = get_dorks(tech="Stripe")
    assert len(stripe) > 0
    assert all(d["engine"] in settings.SEARCH_ENGINES for d in stripe)

    platforms = get_dorks(category="platforms")
    assert len(platforms) > 0

    all_d = get_dorks()
    assert len(all_d) >= len(stripe)


def test_build_query_quoting_and_operators():
    """build_query quotes the term and preserves advanced operators."""
    patterns = [{"pattern": 'filetype:pdf intitle:"report"', "engine": "google"}]
    q = build_query(patterns[0], "financial analysis")
    assert '"financial analysis"' in q
    assert "filetype:pdf" in q
    assert "intitle:" in q


def test_get_tech_to_category_and_choices():
    """Category/tech helpers return expected data."""
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert TECH_TO_CATEGORY == mapping

    cats = get_category_choices()
    assert "payment_gateways" in cats
    assert "niches" in cats

    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs


def test_list_all_techs_and_summary():
    """Catalog helpers work for CLI and UI."""
    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs

    summary = get_dork_summary()
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0
    assert summary["payment_gateways"]["dork_count"] > 0


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_llm_fallback():
    """LLM helper falls back gracefully when Ollama is unavailable."""
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post.side_effect = Exception(
            "Ollama unavailable"
        )
        patterns = await generate_dorks_for_tech(
            tech_name="AcmePay", category="payment_gateways", num_dorks=2
        )
        assert len(patterns) == 2
        assert all(isinstance(p, dict) for p in patterns)
        assert any("AcmePay" in str(p.get("pattern", "")) for p in patterns)


def test_config_helpers_immutable():
    """get_alert_config and keyword lists return copies (no mutation)."""
    alerts1 = get_alert_config()
    alerts2 = get_alert_config()
    assert alerts1 is not alerts2
    alerts1["smtp"]["host"] = "mutated"
    assert get_alert_config()["smtp"]["host"] != "mutated"

    brands = get_big_brand_keywords()
    brands.append("newbrand")
    assert "newbrand" not in get_big_brand_keywords()

    ollama = get_ollama_config()
    assert ollama["url"] == settings.OLLAMA_URL
