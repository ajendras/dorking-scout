"""Pydantic models for Dork Scout.

Defines request/response shapes, discovery results, scheduled jobs,
analytics and the DorkPattern used by the validated dork database.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class DorkPattern(BaseModel):
    """A single validated search dork with contextual metadata."""

    pattern: str
    engine: Literal["google", "bing", "duckduckgo", "baidu", "yandex"] = "google"
    category: str
    tech: str

    model_config = ConfigDict(extra="forbid")


class DiscoveryResult(BaseModel):
    """Enriched discovery result with tech, metadata and relevance."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: Optional[datetime] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: int = Field(50, ge=0, le=100)
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    title: Optional[str] = None


class SearchRequest(BaseModel):
    """Validated payload for /api/search."""

    term: str = Field(..., min_length=1)
    category: Optional[str] = None
    tech: Optional[str] = None
    limit: int = Field(20, ge=1, le=100)
    engines: Optional[List[str]] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo"]
    )
    min_relevance: int = Field(0, ge=0, le=100)


class SearchResponse(BaseModel):
    """Response shape for search endpoints."""

    results: List[DiscoveryResult]
    total: int
    queries_used: int
    message: str = "Search completed successfully"


class AnalyticsSummary(BaseModel):
    """Analytics aggregates (used by dashboard and /api/analytics)."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]] = Field(default_factory=list)
    applied_filters: Dict[str, Any]


class ScheduledJob(BaseModel):
    """Persistent representation of an AlertScheduler job."""

    id: str
    name: str
    tech: str
    term: str
    interval_hours: int = 24
    alert: Dict[str, Any]
    is_active: bool = True
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None


class ScheduleCreate(BaseModel):
    """Input model for creating a schedule."""

    name: str
    tech: str
    term: str
    interval_hours: int = Field(24, ge=1)
    alert: Dict[str, Any]


class ScheduleUpdate(BaseModel):
    """Input model for updating a schedule (partial)."""

    name: Optional[str] = None
    interval_hours: Optional[int] = Field(None, ge=1)
    alert: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class AlertConfig(BaseModel):
    """Alert delivery configuration."""

    alert_type: Literal["email", "webhook", "telegram"]
    target: str
    config: Optional[Dict[str, Any]] = None


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    version: str
    db_size_mb: float
    scheduler_running: bool
    cache_hits: int = 0
    cache_misses: int = 0


class StoredDomain(BaseModel):
    """Domain record persisted in SQLite."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    relevance_score: Optional[int] = None


__all__ = [
    "DorkPattern",
    "DiscoveryResult",
    "SearchRequest",
    "SearchResponse",
    "AnalyticsSummary",
    "ScheduledJob",
    "ScheduleCreate",
    "ScheduleUpdate",
    "AlertConfig",
    "HealthResponse",
    "StoredDomain",
]
