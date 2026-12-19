"""Tests for dork loading, query building, validation and LLM helper."""

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    load_dork_database,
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
    load_dorks,
)
from src.dorkscout.models import DorkPattern


def test_settings_defaults():
    """Test that the Pydantic Settings object has expected defaults after migration."""
    assert str(settings.dorks_json_path) == DORKS_JSON_PATH
    assert "google" in settings.search_engines
    assert settings.default_timeout == 10
    assert isinstance(settings.big_brand_keywords, list)
    assert not settings.enable_api_key_auth


def test_dorks_json_path_exported():
    """Ensure the constant required by dorks.py and tests is present."""
    assert Path(DORKS_JSON_PATH).name == "dorks.json"


def test_default_dork_db_structure():
    """Validate the embedded database has the expected categories/techs."""
    assert "payment_gateways" in DEFAULT_DORK_DB["categories"]
    assert "Stripe" in DEFAULT_DORK_DB["categories"]["payment_gateways"]["techs"]
    assert "Shopify" in DEFAULT_DORK_DB["categories"]["platforms"]["techs"]
    assert "tech_to_category" in DEFAULT_DORK_DB
    assert DEFAULT_DORK_DB["tech_to_category"]["Stripe"] == "payment_gateways"


def test_load_dork_database():
    """Test loading with merge (no custom file)."""
    db = load_dork_database()
    assert "categories" in db
    assert "payment_gateways" in db["categories"]
    validate_dork_database(db)


def test_load_dorks():
    """Public load_dorks returns validated merged db."""
    db = load_dorks()
    assert isinstance(db, dict)
    assert "Stripe" in get_tech_to_category()


def test_get_dorks_by_tech():
    """Filter by tech returns only matching patterns."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(p.tech == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    """Filter by category returns patterns from all techs in that category."""
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0
    assert any(p.tech == "Shopify" for p in patterns)


def test_get_dorks_all():
    """No filter returns everything."""
    patterns = get_dorks()
    assert len(patterns) >= 5


def test_build_query():
    """Term is quoted and combined correctly; operators are preserved."""
    dork = DorkPattern(
        pattern='"powered by shopify"', engine="google", tech="Shopify", category="platforms"
    )
    query = build_query(dork, "coffee")
    assert '"coffee"' in query
    assert "powered by shopify" in query

    # advanced operator test
    dork2 = DorkPattern(
        pattern='filetype:pdf intitle:report', engine="google", tech="Reports", category="documents"
    )
    query2 = build_query(dork2, "financial")
    assert "filetype:pdf" in query2
    assert '"financial"' in query2


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert mapping["Shopify"] == "platforms"


def test_list_all_techs():
    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert any(c["key"] == "payment_gateways" for c in choices)
    for c in choices:
        assert "tech_count" in c
        assert "dork_count" in c


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0


def test_validate_dork_database_invalid():
    """Validation raises on bad structure."""
    bad_db = {"categories": {"bad": {"techs": {"Foo": {}}}}}
    with pytest.raises(ValueError):
        validate_dork_database(bad_db)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """LLM helper returns validated patterns; fallback works."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = httpx.Response(
            200,
            json={"response": '[{"pattern": "\\"newcms admin\\"", "engine": "google"}]'},
        )
        patterns = await generate_dorks_for_tech("NewCMS", category="platforms", num_dorks=1)
        assert len(patterns) == 1
        assert patterns[0].tech == "NewCMS"
        assert isinstance(patterns[0], DorkPattern)

    # fallback path
    with patch("httpx.AsyncClient.post", side_effect=httpx.RequestError("no ollama")):
        patterns = await generate_dorks_for_tech("UnknownTech", num_dorks=1)
        assert len(patterns) == 1
        assert "powered by" in patterns[0].pattern


def test_custom_dorks_merge(tmp_path, monkeypatch):
    """Custom dorks.json is merged on top of defaults."""
    custom_file = tmp_path / "dorks.json"
    custom_file.write_text(
        json.dumps(
            {
                "categories": {
                    "payment_gateways": {
                        "techs": {
                            "Stripe": {
                                "dorks": [{"pattern": "custom stripe dork", "engine": "bing"}]
                            }
                        }
                    }
                },
                "tech_to_category": {"NewTech": "platforms"},
            }
        )
    )
    monkeypatch.setattr("src.dorkscout.config.DORKS_JSON_PATH", str(custom_file))
    db = load_dork_database()
    # custom dork appears
    stripe_dorks = db["categories"]["payment_gateways"]["techs"]["Stripe"]["dorks"]
    assert any(d["pattern"] == "custom stripe dork" for d in stripe_dorks)
    assert "NewTech" in db["tech_to_category"]
