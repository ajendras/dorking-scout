import json
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    DORKS_JSON_PATH,
    DEFAULT_DORK_DB,
    get_noise_domains,
    load_dorks,
    validate_dork_database,
    settings,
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


def test_config_compat_layer():
    """Test that backward-compatibility names exist after Pydantic migration."""
    assert isinstance(DORKS_JSON_PATH, Path)
    assert DORKS_JSON_PATH.name == "dorks.json"
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert len(noise) > 0
    assert "amazon.com" in noise
    assert isinstance(settings, type(settings))  # settings instance exists
    assert hasattr(settings, "ollama")
    assert settings.search_engines == ["google", "bing", "duckduckgo", "baidu", "yandex"]


def test_default_dork_db_structure():
    db = DEFAULT_DORK_DB
    assert "categories" in db
    assert "tech_to_category" in db
    assert "payment_gateways" in db
    assert "Stripe" in db["payment_gateways"]


def test_load_dorks():
    db = load_dorks()
    assert isinstance(db, dict)
    assert "categories" in db
    assert len(db["categories"]) >= 4


def test_validate_dork_database_valid():
    validate_dork_database(DEFAULT_DORK_DB)


def test_validate_dork_database_invalid():
    invalid = {"categories": {}}
    with pytest.raises(ValueError):
        validate_dork_database(invalid)


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(hasattr(d, "pattern") for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="payment_gateways")
    assert len(dorks) > 0


def test_get_dorks_invalid():
    with pytest.raises(ValueError):
        get_dorks(tech="UnknownTech123")


def test_build_query():
    from src.dorkscout.models import DorkPattern
    pattern = DorkPattern(pattern='"powered by shopify"', engine="google")
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query


def test_build_query_advanced_operators():
    from src.dorkscout.models import DorkPattern
    pattern = DorkPattern(pattern='filetype:pdf intitle:"report"', engine="google")
    query = build_query(pattern, "financial")
    assert 'filetype:pdf' in query
    assert 'intitle:"report"' in query
    assert '"financial"' in query


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) >= 4
    assert any("Payment" in name for name in choices.values())


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"


def test_list_all_techs():
    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_response = AsyncMock()
        mock_response.json.return_value = {
            "response": json.dumps([
                {"pattern": '"inurl:acme admin" OR "powered by acme"', "engine": "google"},
                {"pattern": 'intitle:"acme dashboard"', "engine": "google"}
            ])
        }
        mock_client.return_value.__aenter__.return_value.post.return_value = mock_response

        patterns = await generate_dorks_for_tech(
            tech_name="AcmeCMS",
            category="platforms",
            num_dorks=2
        )
        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)  # type: ignore[name-defined]


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    with patch("src.dorkscout.dorks.httpx.AsyncClient", side_effect=Exception("Ollama unavailable")):
        patterns = await generate_dorks_for_tech("NewTech", "platforms", 3)
        assert len(patterns) >= 1
        assert any("newtech" in p.pattern.lower() for p in patterns)


def test_custom_dorks_json_merge(tmp_path: Path):
    custom = tmp_path / "dorks.json"
    custom.write_text(json.dumps({
        "categories": {"custom": {"name": "Custom", "icon": "⭐"}},
        "tech_to_category": {"CustomTech": "custom"},
        "platforms": {
            "CustomTech": {
                "dorks": ['"custom tech signature"'],
                "engine": "google"
            }
        }
    }), encoding="utf-8")

    with patch("src.dorkscout.config.DORKS_JSON_PATH", custom):
        db = load_dorks()
        assert "custom" in db["categories"]
        assert "CustomTech" in db["tech_to_category"]
