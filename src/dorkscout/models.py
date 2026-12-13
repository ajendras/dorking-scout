"""Pydantic models used throughout Dork Scout.

Defines all data structures: dork patterns, discovery results with enrichment,
persistent store models, scheduled jobs, alert payloads and analytics.
Consistent with existing Pydantic v2 style, Field usage and JSON modes.
"""

from datetime import datetime, timezone
import uuid
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Category(BaseModel):
    """Category metadata for UI and dork grouping."""

    id: str
    name: str
    icon: str
    description: str


class DorkPattern(BaseModel):
    """A single search dork with its engine and metadata."""

    pattern: str
    engine: str = "google"
    category: Optional[str] = None
    tech: str


class DiscoveryResult(BaseModel):
    """Enriched discovery result with tech, metadata and relevance."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: str
    detected_at: str
    title: Optional[str] = None
    domain_age_days: Optional[int] = None
    creation_date: Optional[str] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_from: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: Optional[float] = Field(default=50.0, ge=0.0, le=100.0)


class SearchHistory(BaseModel):
    """Record of a performed search."""

    query: str
    results_count: int
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None
    engine: str = "multi"


class StoredDomain(BaseModel):
    """Persisted unique domain with history and enrichment."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    last_seen: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    seen_count: int = 1
    title: Optional[str] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    relevance_score: Optional[float] = None


class AlertConfig(BaseModel):
    """Configuration for how to deliver an alert."""

    alert_type: str = Field(..., pattern="^(email|webhook|telegram)$")
    target: str


class ScheduledJob(BaseModel):
    """A persisted monitoring job with schedule and alert config."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int = Field(..., gt=0)
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None
    is_active: bool = True


class AlertPayload(BaseModel):
    """Structured data passed to alert delivery functions.

    Used by scheduler for email/webhook/Telegram formatting and
    explicitly validated in tests (including all enriched
    DiscoveryResult fields).
    """

    job_id: str
    job_name: str
    tech: str
    term: str
    fresh_domains: List[str]
    results: List[DiscoveryResult]
    timestamp: str
    total_fresh: int
    alert_type: str


class AnalyticsSummary(BaseModel):
    """Response shape for the /api/analytics endpoint."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    last_updated: str
    applied_filters: Dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "Category",
    "DorkPattern",
    "DiscoveryResult",
    "SearchHistory",
    "StoredDomain",
    "AlertConfig",
    "ScheduledJob",
    "AlertPayload",
    "AnalyticsSummary",
]
