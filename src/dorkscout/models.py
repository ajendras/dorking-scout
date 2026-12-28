"""Data models for Dork Scout using Pydantic v2.

These models are used for API requests/responses, internal data passing,
SQLite persistence, dork validation and scheduled alerts. All models
follow Pydantic v2 conventions, include appropriate Field constraints
and are consistent with usage across api.py, dorks.py, search.py,
scheduler.py and the test suite.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class DorkPattern(BaseModel):
    """Represents a single curated dork pattern with engine and metadata."""

    pattern: str = Field(..., description="The dork query string (supports advanced operators)")
    engine: Literal["google", "bing", "duckduckgo", "baidu", "yandex"] = "google"
    category: Optional[Literal["payment_gateways", "platforms", "niches", "documents"]] = None
    tech: Optional[str] = None


class DiscoveryResult(BaseModel):
    """Enriched discovery result with tech detection, metadata and scoring."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: Optional[str] = None
    domain_age_days: Optional[int] = Field(None, ge=0)
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: float = Field(50.0, ge=0.0, le=100.0)
    title: Optional[str] = None
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    seen_count: int = Field(1, ge=1)


class SearchHistory(BaseModel):
    """Record of a performed search (persisted in SQLite)."""

    query: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: str
    result_count: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class StoredDomain(BaseModel):
    """Unique domain accumulated in the persistent store."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = Field(1, ge=1)
    relevance_score: Optional[float] = None


class AlertConfig(BaseModel):
    """Configuration for alerts sent by scheduled jobs.

    Supports email, webhook (Slack/Discord/Teams) and Telegram.
    Used in ScheduleCreate, ScheduledJob and send_alert().
    """

    alert_type: Literal["email", "webhook", "telegram"] = Field(
        ..., description="Delivery method for the alert"
    )
    target: str = Field(
        ..., description="Email address, webhook URL or Telegram chat ID"
    )
    config: Optional[Dict[str, Any]] = Field(
        default=None, description="Extra settings (e.g. SMTP details or parse mode)"
    )


class ScheduledJob(BaseModel):
    """Persistent scheduled monitoring job (stored in scheduled_jobs table)."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int = Field(24, gt=0)
    alert: AlertConfig
    is_active: bool = True
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None


class SearchRequest(BaseModel):
    """Pydantic model for /api/search request payload."""

    term: str = Field(..., min_length=1)
    category: Optional[str] = None
    tech: Optional[str] = None
    limit: int = Field(20, ge=1, le=100)
    engines: Optional[List[str]] = None
    min_relevance: float = Field(0.0, ge=0.0, le=100.0)


class SearchResponse(BaseModel):
    """Pydantic model for /api/search response."""

    results: List[DiscoveryResult]
    total: int
    queries_used: int
    message: str = "Search completed successfully"


class ScheduleCreate(BaseModel):
    """Pydantic model for POST /api/schedules."""

    name: str = Field(..., min_length=3)
    tech: str
    term: str
    interval_hours: int = Field(24, gt=0)
    alert: AlertConfig


class ScheduleUpdate(BaseModel):
    """Pydantic model for PUT /api/schedules/{job_id} (partial updates)."""

    name: Optional[str] = None
    interval_hours: Optional[int] = Field(None, gt=0)
    alert: Optional[AlertConfig] = None
    is_active: Optional[bool] = None


class AnalyticsSummary(BaseModel):
    """Response model for /api/analytics (powers dashboard charts)."""

    total_domains: int = 0
    tech_distribution: Dict[str, int] = Field(default_factory=dict)
    top_techs: List[Dict[str, Any]] = Field(default_factory=list)
    age_distribution: List[Dict[str, Any]] = Field(default_factory=list)
    applied_filters: Dict[str, Optional[str]] = Field(default_factory=dict)
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class HealthResponse(BaseModel):
    """Response model for /api/health endpoint."""

    status: str = "healthy"
    version: str = "0.1.0"
    db_size_mb: float = 0.0
    scheduler_running: bool = False
    cache_hits: int = 0
    cache_misses: int = 0


class GenerateDorksRequest(BaseModel):
    """Request model for POST /api/generate_dorks."""

    tech: str = Field(..., min_length=2)
    category: str = "platforms"
    num_dorks: int = Field(5, ge=1, le=10)


class GenerateDorksResponse(BaseModel):
    """Response model for POST /api/generate_dorks."""

    tech: str
    patterns: List[DorkPattern]
    generated_by: str = "ollama"
    message: str


__all__ = [
    "AlertConfig",
    "AnalyticsSummary",
    "CategorySummary",
    "DiscoveryResult",
    "DorkPattern",
    "GenerateDorksRequest",
    "GenerateDorksResponse",
    "HealthResponse",
    "ScheduleCreate",
    "ScheduleUpdate",
    "ScheduledJob",
    "SearchHistory",
    "SearchRequest",
    "SearchResponse",
    "StoredDomain",
]
