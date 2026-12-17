import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Category(BaseModel):
    """Category of dorks."""

    name: str
    description: str
    techs: List[str]


class DorkPattern(BaseModel):
    """Individual dork pattern with engine preference."""

    pattern: str
    engine: str = "google"
    category: str = "platforms"


class DiscoveryResult(BaseModel):
    """Enriched discovery result."""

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
    relevance_score: float = 50.0


class AlertConfig(BaseModel):
    """Configuration for sending alerts."""

    alert_type: str = "webhook"
    target: str


class ScheduledJob(BaseModel):
    """A scheduled monitoring job."""

    job_id: str = Field(default_factory=lambda: f"job-{uuid.uuid4().hex[:8]}")
    name: str
    tech: str
    term: str = ""
    interval_hours: int = 24
    alert: AlertConfig
    last_run: Optional[str] = None
    last_alerted: Optional[str] = None


class SearchHistory(BaseModel):
    """Logged search."""

    query: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None
    result_count: int
    timestamp: str


class AnalyticsSummary(BaseModel):
    """Summary for analytics dashboard."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    last_updated: str
    applied_filters: Dict[str, Any]


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str = "healthy"
    version: str
    db_size_bytes: int
    db_size_formatted: str
    scheduler: Dict[str, Any]
    cache_hits: int
    cache_misses: int
    hit_rate: float
    current_cache_entries: int
    timestamp: str


__all__ = [
    "Category",
    "DorkPattern",
    "DiscoveryResult",
    "AlertConfig",
    "ScheduledJob",
    "SearchHistory",
    "AnalyticsSummary",
    "HealthResponse",
]
