"""Tests for dork loading, query building, validation and LLM helper."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    NOISE_DOMAINS,
    get_noise_domains,
    load_dorks,
    settings,
)
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    get_tech_to_category,
)
from src.dorkscout.models import DorkPattern


@pytest.fixture
def temp_dorks_json(tmp_path: Path):
    custom = {
        "categories": {
            "payment_gateways": {
                "techs": {
                    "TestPay": {
                        "dorks": ['"testpay checkout"'],
                        "engine": "google",
                    }
                }
            }
        },
        "tech_to_category": {"TestPay": "payment_gateways"},
    }
    p = tmp_path / "custom_dorks.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(custom, f)
    return p


def test_settings_loaded():
    """Test the new Pydantic Settings object."""
    assert isinstance(settings.dorks_json_path, Path)
    assert settings.db_path.name == "dorkscout.db"
    assert "google" in settings.search_engines
    assert "amazon" in settings.big_brand_keywords
    assert isinstance(settings.engine_timeout, int)


def test_dorks_json_path_constant():
    assert DORKS_JSON_PATH.name == "dorks.json"


def test_load_dorks():
    db = load_dorks(merge_custom=False)
    assert "categories" in db
    assert "payment_gateways" in db["categories"]
    assert "tech_to_category" in db
    assert "Stripe" in db["tech_to_category"]


def test_load_dorks_merges_custom(temp_dorks_json, monkeypatch):
    monkeypatch.setattr("src.dorkscout.config.DORKS_JSON_PATH", temp_dorks_json)
    db = load_dorks(merge_custom=True)
    assert "TestPay" in db["categories"]["payment_gateways"]["techs"]
    assert db["tech_to_category"]["TestPay"] == "payment_gateways"


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(isinstance(d, DorkPattern) for d in dorks)
    assert any("stripe" in d.pattern.lower() for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="documents")
    assert len(dorks) > 0
    assert all(d.category == "documents" for d in dorks)


def test_get_dorks_raises_on_invalid():
    with pytest.raises(ValueError):
        get_dorks(tech="NonExistentTech123")


def test_build_query():
    pattern = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        category="platforms",
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query


def test_build_query_advanced_operators():
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        category="documents",
    )
    query = build_query(pattern, "financial")
    assert 'filetype:pdf' in query
    assert 'intitle:"report"' in query
    assert '"financial"' in query


def test_get_category_choices():
    choices = get_category_choices()
    assert isinstance(choices, dict)
    assert "payment_gateways" in choices
    assert "platforms" in choices
    assert "niches" in choices
    assert "documents" in choices


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices
    assert "PayPal" in choices


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert mapping["Shopify"] == "platforms"


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["tech_count"] > 0
    assert summary["payment_gateways"]["dork_count"] > 0


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    mock_response = AsyncMock()
    mock_response.text = json.dumps(
        {
            "dorks": [
                '"inurl:acmepay admin"',
                '"powered by acmepay"',
            ]
        }
    )
    with patch("httpx.AsyncClient.post", return_value=mock_response):
        patterns = await generate_dorks_for_tech(
            tech_name="AcmePay",
            category="payment_gateways",
            num_dorks=2,
        )
    assert len(patterns) == 2
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert patterns[0].category == "payment_gateways"


@pytest.mark.asyncio
async def test_generate_dorks_fallback_on_error():
    with patch("httpx.AsyncClient.post", side_effect=Exception("Ollama unavailable")):
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownCMS", category="platforms", num_dorks=1
        )
    assert len(patterns) == 1
    assert "unknowncms" in patterns[0].pattern.lower()


def test_noise_domains():
    assert isinstance(NOISE_DOMAINS, set)
    assert "amazon.com" in NOISE_DOMAINS
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert "amazon.com" in noise
