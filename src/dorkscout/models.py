"""Pydantic models for Dork Scout.

Includes all request/response shapes used by the API, CLI and scheduler.
DorkPattern was added as part of completing the config migration.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DorkPattern(BaseModel):
    """Single curated dork with metadata."""

    pattern: str
    engine: str = "google"
    tech: Optional[str] = None
    category: Optional[str] = None


class DiscoveryResult(BaseModel):
    """Enriched discovery result with relevance and metadata."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: Optional[datetime] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[datetime] = None
    relevance_score: float = 50.0
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None


class SearchRequest(BaseModel):
    """Validated payload for /api/search."""

    term: str
    category: Optional[str] = None
    tech: Optional[str] = None
    limit: int = Field(default=20, ge=1, le=100)
    engines: List[str] = Field(default_factory=lambda: ["google", "bing"])
    min_relevance: float = 0.0


class SearchResponse(BaseModel):
    """Response shape for search endpoint."""

    results: List[DiscoveryResult]
    total: int
    queries_used: int = 0
    message: str = "Search completed successfully"


class ScheduleCreate(BaseModel):
    """Validated input for creating a scheduled job."""

    name: str
    tech: str
    term: str
    interval_hours: int = Field(default=24, ge=1)
    alert: Dict[str, Any]


class ScheduleUpdate(BaseModel):
    """Partial update for an existing schedule."""

    name: Optional[str] = None
    interval_hours: Optional[int] = Field(None, ge=1)
    alert: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class ScheduledJob(BaseModel):
    """Persistent representation of a monitoring job."""

    id: str
    name: str
    tech: str
    term: str
    interval_hours: int
    alert: Dict[str, Any]
    is_active: bool = True
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None


class AlertConfig(BaseModel):
    """Alert destination configuration."""

    alert_type: str = Field(..., pattern="^(email|webhook|telegram)$")
    target: str
    config: Optional[Dict[str, Any]] = None


class AnalyticsSummary(BaseModel):
    """Analytics aggregates for dashboard and /api/analytics."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]] = Field(default_factory=list)
    applied_filters: Dict[str, Any] = Field(default_factory=dict)
    timestamp: Optional[str] = None


class GenerateDorksRequest(BaseModel):
    """Input for LLM dork generation endpoint."""

    tech: str
    category: str = "platforms"
    num_dorks: int = Field(default=3, ge=1, le=10)


class GenerateDorksResponse(BaseModel):
    """Response from /api/generate_dorks."""

    tech: str
    patterns: List[DorkPattern]
    generated_by: str = "ollama"
    message: str


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str = "healthy"
    version: str = "0.1.0"
    db_size_mb: float = 0.0
    scheduler_running: bool = False
    cache_hits: int = 0
    cache_misses: int = 0


class SearchHistory(BaseModel):
    """Record of a past search."""

    query: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: str
    result_count: int
    timestamp: datetime


class StoredDomain(BaseModel):
    """Persisted unique domain with stats."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    relevance_score: Optional[float] = None


__all__ = [
    "DorkPattern",
    "DiscoveryResult",
    "SearchRequest",
    "SearchResponse",
    "ScheduleCreate",
    "ScheduleUpdate",
    "ScheduledJob",
    "AlertConfig",
    "AnalyticsSummary",
    "GenerateDorksRequest",
    "GenerateDorksResponse",
    "HealthResponse",
    "SearchHistory",
    "StoredDomain",
]
