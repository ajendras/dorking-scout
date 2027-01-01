"""Pydantic models for Dork Scout API and internal use."""

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field


class DorkPattern(BaseModel):
    pattern: str
    engine: str


class Category(BaseModel):
    name: str
    techs: List[str]


class SearchRequest(BaseModel):
    category: Optional[str] = None
    tech: Optional[str] = None
    term: str
    engines: Optional[List[str]] = None
    limit: int = Field(default=20, ge=1, le=100)


class DiscoveryResult(BaseModel):
    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[datetime] = None
    relevance_score: float = 50.0


class SearchResponse(BaseModel):
    results: List[DiscoveryResult]
    total: int
    queries_used: int
    from_cache: bool = False


class SearchHistory(BaseModel):
    id: str
    query: str
    category: Optional[str]
    tech: Optional[str]
    term: str
    result_count: int
    timestamp: datetime


class StoredDomain(BaseModel):
    domain: str
    first_seen: datetime
    last_seen: datetime
    seen_count: int
    tech: List[str]


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int
    alert: Dict[str, Any]
    is_active: bool = True
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None


class ScheduleCreate(BaseModel):
    name: str
    tech: str
    term: str
    interval_hours: int = 24
    alert: Dict[str, Any]


class ScheduleUpdate(BaseModel):
    name: Optional[str] = None
    interval_hours: Optional[int] = None
    is_active: Optional[bool] = None
    alert: Optional[Dict[str, Any]] = None


class AlertConfig(BaseModel):
    alert_type: str
    target: str
    config: Optional[Dict[str, Any]] = None


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]]
    applied_filters: Dict[str, Any]
    timestamp: datetime


class HealthResponse(BaseModel):
    """Enhanced health check response with per-engine cache statistics,
    DB query stats and last-prune timestamp.
    """
    status: str = "healthy"
    version: str
    db_size_mb: float
    scheduler_running: bool
    cache: Dict[str, Dict[str, Any]]
    db_stats: Dict[str, Any]
    last_prune: Optional[datetime] = None
    timestamp: datetime


__all__ = [
    "DorkPattern",
    "Category",
    "SearchRequest",
    "DiscoveryResult",
    "SearchResponse",
    "SearchHistory",
    "StoredDomain",
    "ScheduledJob",
    "ScheduleCreate",
    "ScheduleUpdate",
    "AlertConfig",
    "AnalyticsSummary",
    "HealthResponse",
]
