"""Tests for search functionality, including new Pydantic payload models."""

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.dorkscout.api import router
from src.dorkscout.main import create_app
from src.dorkscout.models import (
    AlertConfig,
    ScheduleCreate,
    ScheduleUpdate,
    SearchRequest,
    SearchResponse,
)
from src.dorkscout.search import bulk_process, interactive_discover, is_noise_domain

app = create_app()
client = TestClient(app)


def test_search_request_validation():
    """Test the new dedicated SearchRequest model."""
    # valid
    req = SearchRequest(term="coffee", category="niches", limit=10)
    assert req.term == "coffee"
    assert req.category == "niches"
    assert req.limit == 10

    # invalid - empty term
    with pytest.raises(ValidationError):
        SearchRequest(term="", category="niches")

    # invalid - limit out of range
    with pytest.raises(ValidationError):
        SearchRequest(term="test", limit=500)


def test_schedule_create_validation():
    """Test the new ScheduleCreate model."""
    alert = AlertConfig(alert_type="webhook", target="https://example.com/hook")
    schedule = ScheduleCreate(
        name="Test Schedule",
        tech="Stripe",
        term="coffee",
        interval_hours=6,
        alert=alert,
    )
    assert schedule.name == "Test Schedule"
    assert schedule.interval_hours == 6

    # missing required alert
    with pytest.raises(ValidationError):
        ScheduleCreate(name="Test", interval_hours=24)


def test_schedule_update_partial():
    """Test partial updates via ScheduleUpdate model."""
    update = ScheduleUpdate(name="New Name", is_active=False)
    assert update.name == "New Name"
    assert update.is_active is False
    assert update.interval_hours is None


@pytest.mark.asyncio
async def test_api_search_endpoint_uses_model():
    """Integration test that /api/search now accepts SearchRequest model."""
    payload = {"category": "niches", "term": "vintage leather", "limit": 15}

    with patch("src.dorkscout.api.interactive_discover", new_callable=AsyncMock) as mock_discover:
        mock_discover.return_value = [
            MagicMock(domain="example.com", tech=["Shopify"], relevance_score=85)
        ]
        response = client.post("/api/search", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert "results" in data
        assert data["total"] == 1
        mock_discover.assert_called_once()


def test_api_schedules_crud_uses_models():
    """Test that schedule endpoints use the new Pydantic models."""
    alert = {"alert_type": "webhook", "target": "https://hooks.example.com"}
    payload = {
        "name": "Test Job",
        "tech": "Stripe",
        "term": "books",
        "interval_hours": 12,
        "alert": alert,
    }

    with patch("src.dorkscout.api.get_scheduler") as mock_get_scheduler, patch(
        "src.dorkscout.api.get_store"
    ) as mock_get_store:
        mock_scheduler = MagicMock()
        mock_store = MagicMock()
        mock_get_scheduler.return_value = mock_scheduler
        mock_get_store.return_value = mock_store
        mock_store.get_scheduled_job.return_value = None
        mock_store.save_scheduled_job.return_value = None

        # create
        resp = client.post("/api/schedules", json=payload)
        assert resp.status_code in (200, 201)

        # update (new PUT route added with ScheduleUpdate)
        update_payload = {"name": "Updated Job", "interval_hours": 24}
        resp = client.put("/api/schedules/123e4567-e89b-12d3-a456-426614174000", json=update_payload)
        assert resp.status_code in (200, 404)


@pytest.mark.asyncio
async def test_interactive_discover_with_search_request():
    """Ensure interactive_discover still works with data from new model."""
    req = SearchRequest(term="test-term", tech="Shopify", limit=5)
    store = MagicMock()
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_client = MockClient.return_value
        mock_client.search_with_rate_limit = AsyncMock(return_value=["example.com"])
        results = await interactive_discover(
            term=req.term,
            tech=req.tech,
            limit=req.limit,
            store=store,
        )
        assert len(results) > 0


def test_bulk_process_still_works():
    """Bulk path (used by CLI) is unaffected by API model changes."""
    terms = ["coffee", "books"]
    with patch("src.dorkscout.search.SearchClient") as MockClient:
        mock_client = MockClient.return_value
        mock_client.search_with_rate_limit = AsyncMock(return_value=["test.com"])
        results = bulk_process(tech="Stripe", terms=terms, limit=10, verbose=False)
        assert isinstance(results, list)


def test_is_noise_domain():
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("myindependentstore.com") is False
