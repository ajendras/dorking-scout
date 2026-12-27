import json
from pathlib import Path
from typing import Any, Dict

import pytest
from pytest_mock import MockerFixture

from src.dorkscout.config import DEFAULT_DORK_DB, get_dorks_json_path
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_dork_database_accepts_strings():
    """Test that legacy string patterns are accepted.

    This is the root cause fix for the CI failure (ValueError during import
    of test_dorks.py and test_search.py on Python 3.10).
    """
    db: Dict[str, Any] = {
        "payment_gateways": {
            "Stripe": {
                "dorks": [
                    '"powered by stripe" OR "checkout.stripe.com"',
                    'inurl:stripe.com "donate" OR "cart"',
                ],
                "engine": "google",
            },
            "PayPal": {
                "dorks": [
                    '"powered by paypal" OR "paypal.com/checkout"',
                    'inurl:paypal "shop" OR "buy"',
                ],
                "engine": "google",
            },
        }
    }
    validate_dork_database(db)  # should not raise


def test_validate_dork_database_accepts_dict_patterns():
    db: Dict[str, Any] = {
        "platforms": {
            "Shopify": {
                "dorks": [
                    {"pattern": '"powered by shopify"', "engine": "google"},
                    {"pattern": 'site:myshopify.com inurl:cart', "engine": "bing"},
                ]
            }
        }
    }
    validate_dork_database(db)


def test_validate_dork_database_rejects_invalid():
    with pytest.raises(ValueError, match="Pattern must be a dict or a string"):
        validate_dork_database({"test": {"Bad": {"dorks": [123]}}})  # invalid type

    with pytest.raises(
        ValueError, match="must contain a non-empty 'pattern' string"
    ):
        validate_dork_database(
            {"test": {"Bad": {"dorks": [{"engine": "google"}]}}}
        )


def test_load_dorks_caches_and_validates():
    """Ensure load_dorks runs validation and caches the merged DB."""
    load_dorks.cache_clear()
    db = load_dorks()
    assert isinstance(db, dict)
    assert "payment_gateways" in db
    # cache hit on second call
    assert load_dorks() is db


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)
    for p in patterns:
        assert p.tech == "Stripe"
        assert p.category == "payment_gateways"


def test_get_dorks_by_category():
    patterns = get_dorks(category="payment_gateways")
    assert len(patterns) > 0
    assert all(p.category == "payment_gateways" for p in patterns)


def test_build_query_quotes_term():
    pattern = DorkPattern(
        pattern='"powered by shopify"', engine="google", tech="Shopify"
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query.lower()


def test_build_query_preserves_advanced_operators():
    """Test preservation of filetype:, intitle:, inurl: etc. (new document hunting support)."""
    pattern = DorkPattern(
        pattern='intitle:"contact us" filetype:pdf', engine="google", tech="Test"
    )
    query = build_query(pattern, "financial report")
    assert 'intitle:"contact us"' in query
    assert "filetype:pdf" in query
    assert '"financial report"' in query


@pytest.mark.asyncio
async def test_generate_dorks_for_tech(mocker: MockerFixture):
    """Test LLM helper with mocked Ollama response and fallback."""
    mock_response = mocker.Mock()
    mock_response.raise_for_status = mocker.Mock()
    mock_response.json.return_value = {
        "response": '[{"pattern": "inurl:admin powered by testtech", "engine": "google"}]'
    }

    mock_client = mocker.AsyncMock()
    mock_client.post.return_value = mock_response
    mocker.patch("httpx.AsyncClient", return_value=mock_client)

    patterns = await generate_dorks_for_tech("TestTech", num_dorks=1)
    assert len(patterns) == 1
    assert isinstance(patterns[0], DorkPattern)
    assert "testtech" in patterns[0].pattern.lower()


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert "technologies" in summary["payment_gateways"]
    assert "dork_count" in summary["payment_gateways"]
    assert summary["payment_gateways"]["dork_count"] > 0


def test_category_and_tech_choices():
    cats = get_category_choices()
    assert len(cats) > 0
    assert any(c["name"] == "payment_gateways" for c in cats)

    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs or "PayPal" in techs


def test_dorks_json_merge(tmp_path: Path, mocker: MockerFixture):
    """Test deep merge of custom dorks.json (used by community extensions)."""
    custom_json = tmp_path / "dorks.json"
    custom_json.write_text(
        json.dumps(
            {
                "payment_gateways": {
                    "NewGateway": {
                        "dorks": ['"newgateway" inurl:checkout'],
                        "engine": "google",
                    }
                },
                "tech_to_category": {"NewGateway": "payment_gateways"},
            }
        )
    )

    mocker.patch(
        "src.dorkscout.dorks.get_dorks_json_path", return_value=custom_json
    )
    load_dorks.cache_clear()

    db = load_dorks()
    assert "NewGateway" in db.get("payment_gateways", {})
    patterns = get_dorks(tech="NewGateway")
    assert len(patterns) > 0
    assert any("newgateway" in p.pattern for p in patterns)
