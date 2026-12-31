"""Tests for dork loading, query building, validation and LLM helper.

Updated to cover the completed Pydantic Settings migration, restored
DEFAULT_DORK_DB and new helper functions.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_noise_domains,
    get_settings,
)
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


def test_default_dork_db_structure():
    """DEFAULT_DORK_DB must contain expected categories after migration."""
    assert isinstance(DEFAULT_DORK_DB, dict)
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "platforms" in DEFAULT_DORK_DB
    assert "niches" in DEFAULT_DORK_DB
    assert "documents" in DEFAULT_DORK_DB
    assert "Stripe" in DEFAULT_DORK_DB["payment_gateways"]
    assert len(DEFAULT_DORK_DB["payment_gateways"]["Stripe"]) >= 1


def test_get_settings_pydantic():
    """Settings are properly instantiated and validated."""
    settings = get_settings()
    assert isinstance(settings.db_path, str)
    assert settings.rate_limit == "20/minute"
    assert "google" in settings.search_engines
    assert settings.ollama_model == "llama3.2"


def test_get_noise_domains():
    """Noise set is always returned and contains defaults."""
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert len(noise) >= 5
    assert "amazon.com" in noise


def test_load_dorks_caching_and_merge():
    """load_dorks is cached and returns a dict with the same keys as DEFAULT."""
    db1 = load_dorks()
    db2 = load_dorks()
    assert db1 is db2
    assert set(db1.keys()) == set(DEFAULT_DORK_DB.keys())


def test_get_dorks_by_tech():
    """get_dorks returns typed patterns for a known technology."""
    patterns = get_dorks(tech="Stripe", limit=2)
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="documents", limit=5)
    assert len(patterns) > 0
    assert all(p.category == "documents" for p in patterns)


def test_get_dorks_all():
    patterns = get_dorks(limit=5)
    assert len(patterns) > 0


def test_build_query_quoting():
    """build_query always quotes a plain term and preserves operators."""
    pattern = DorkPattern(pattern='"powered by shopify"')
    q = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in q
    assert '"powered by shopify"' in q

    # already quoted term is left alone
    q2 = build_query(pattern, '"already quoted"')
    assert '"already quoted"' in q2

    # operator-containing term is appended verbatim
    q3 = build_query(pattern, "filetype:pdf")
    assert "filetype:pdf" in q3


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """LLM path falls back gracefully when Ollama is unavailable."""
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post = AsyncMock(
            side_effect=Exception("Ollama unavailable")
        )
        patterns = await generate_dorks_for_tech("AcmeCMS", num_dorks=2)
        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert any("AcmeCMS" in p.pattern for p in patterns)


def test_tech_to_category_and_helpers():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert "Shopify" in list_all_techs()

    choices = get_category_choices()
    assert any(c["name"] == "payment_gateways" for c in choices)

    techs = get_tech_choices_for_category("platforms")
    assert "Shopify" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert len(summary) > 0
    assert all("category" in item and "tech" in item for item in summary)
    assert any(item["tech"] == "Stripe" for item in summary)


def test_validate_dork_database():
    """Validation should pass on the shipped database."""
    validate_dork_database()  # does not raise


def test_custom_dorks_merge(tmp_path):
    """Custom dorks.json is merged on top of defaults."""
    custom = {
        "platforms": {
            "AcmePlatform": [
                {"pattern": '"acmeplatform"', "engine": "google"}
            ]
        }
    }
    path = tmp_path / "custom.json"
    path.write_text(json.dumps(custom))

    with patch("src.dorkscout.config.get_settings") as mock_settings:
        mock_settings.return_value.dorks_json_path = str(path)
        # force reload by clearing cache
        load_dorks.cache_clear()
        db = load_dorks()
        assert "AcmePlatform" in db["platforms"]
        assert any("acmeplatform" in p["pattern"] for p in db["platforms"]["AcmePlatform"])
    load_dorks.cache_clear()  # restore original cache for other tests
