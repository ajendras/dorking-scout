import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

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
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_dork_database():
    test_db = {
        "categories": {
            "payment_gateways": {
                "name": "Payment Gateways",
                "icon": "💳",
                "Stripe": [{"pattern": '"stripe" OR "checkout"'}],
                "PayPal": ["paypal"],
            },
            "platforms": {
                "name": "Platforms",
                "icon": "🛠",
                "Shopify": ["shopify"],
            },
        },
        "tech_to_category": {
            "Stripe": "payment_gateways",
            "PayPal": "payment_gateways",
            "Shopify": "platforms",
        },
    }
    validate_dork_database(test_db)  # must not raise


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    patterns = await generate_dorks_for_tech("NewCMS", category="platforms", num_dorks=3)
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "NewCMS" for p in patterns)
    assert all(p.category == "platforms" for p in patterns)


def test_generate_dorks_for_tech_mocked(mocker):
    mock_client = AsyncMock()
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()  # synchronous mock prevents coroutine warning
    mock_response.json.return_value = {
        "response": '[{"pattern": "inurl:newcms admin", "engine": "google"}]',
    }
    mock_client.post.return_value = mock_response

    with patch("httpx.AsyncClient") as patched_client:
        patched_client.return_value.__aenter__.return_value = mock_client
        patterns = asyncio.run(generate_dorks_for_tech("NewCMS", "platforms", 1))
        assert len(patterns) == 1
        assert patterns[0].tech == "NewCMS"
        assert "newcms" in patterns[0].pattern.lower()


def test_get_dorks_by_tech():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "payment_gateways": {
                    "name": "Payment Gateways",
                    "Stripe": [{"pattern": '"stripe" OR "payment gateway"'}],
                }
            },
            "tech_to_category": {"Stripe": "payment_gateways"},
        }
        dorks = get_dorks(tech="Stripe")
        assert len(dorks) == 1
        assert dorks[0].tech == "Stripe"
        assert dorks[0].category == "payment_gateways"


def test_get_dorks_by_category():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "platforms": {
                    "name": "Platforms",
                    "Shopify": ["shopify"],
                    "WordPress": ["wordpress"],
                }
            },
            "tech_to_category": {"Shopify": "platforms", "WordPress": "platforms"},
        }
        dorks = get_dorks(category="platforms")
        assert len(dorks) >= 2
        techs = {d.tech for d in dorks}
        assert "Shopify" in techs
        assert "WordPress" in techs


def test_get_dorks_for_documents():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "documents": {
                    "name": "Documents",
                    "Reports": ['filetype:pdf intitle:"annual report"'],
                }
            },
            "tech_to_category": {"Reports": "documents"},
        }
        dorks = get_dorks(category="documents")
        assert len(dorks) == 1
        assert "filetype:pdf" in dorks[0].pattern


def test_list_all_techs():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "payment_gateways": {"Stripe": [], "PayPal": []},
                "niches": {"Coffee": []},
                "platforms": {"Shopify": []},
            }
        }
        techs = list_all_techs()
        assert "Stripe" in techs
        assert "PayPal" in techs
        assert "Coffee" in techs
        assert "Shopify" in techs


def test_get_tech_choices_for_category():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "payment_gateways": {
                    "name": "Payment Gateways",
                    "Stripe": ["..."],
                    "PayPal": ["..."],
                }
            }
        }
        choices = get_tech_choices_for_category("payment_gateways")
        assert "Stripe" in choices
        assert "PayPal" in choices


def test_get_dork_summary():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "payment_gateways": {
                    "name": "Payment Gateways",
                    "icon": "💳",
                    "Stripe": ["a", "b", "c"],
                    "PayPal": ["d"],
                },
                "platforms": {
                    "name": "Platforms",
                    "icon": "📦",
                    "Shopify": ["e"],
                },
                "documents": {
                    "name": "Documents",
                    "icon": "📄",
                    "Reports": ["f"],
                },
            }
        }
        summary = get_dork_summary()
        assert "payment_gateways" in summary
        assert summary["payment_gateways"]["tech_count"] == 2
        assert summary["payment_gateways"]["dork_count"] == 4
        assert summary["payment_gateways"]["name"] == "Payment Gateways"
        assert "categories" not in summary  # updated structure


def test_build_query():
    dork = DorkPattern(
        tech="Stripe",
        pattern='"stripe" OR "powered by stripe"',
        category="payment_gateways",
        engine="google",
    )
    query = build_query(dork, "coffee shop")
    assert '"coffee shop"' in query
    assert '"stripe" OR "powered by stripe"' in query


def test_build_query_with_advanced_operators():
    dork = DorkPattern(
        tech="Reports",
        pattern='filetype:pdf intitle:"financial report"',
        category="documents",
        engine="google",
    )
    query = build_query(dork, "Q4 2024")
    assert "filetype:pdf" in query
    assert "intitle:" in query
    assert '"Q4 2024"' in query


def test_get_category_choices():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "categories": {
                "payment_gateways": {"name": "Payment Gateways", "icon": "💳"},
                "documents": {"name": "Documents", "icon": "📄"},
            }
        }
        choices = get_category_choices()
        ids = {c["id"] for c in choices}
        assert "payment_gateways" in ids
        assert "documents" in ids


def test_get_tech_to_category():
    with patch("src.dorkscout.dorks.load_dorks") as mock_load:
        mock_load.return_value = {
            "tech_to_category": {"Stripe": "payment_gateways", "Shopify": "platforms"}
        }
        mapping = get_tech_to_category()
        assert mapping.get("stripe") == "payment_gateways"
        assert mapping.get("shopify") == "platforms"
