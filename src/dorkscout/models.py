import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Category(BaseModel):
    id: str
    name: str
    icon: str
    description: str


class DorkPattern(BaseModel):
    pattern: str
    engine: str = "google"
    category: Optional[str] = None


class DiscoveryResult(BaseModel):
    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: str
    title: Optional[str] = None
    snippet: Optional[str] = None
    domain_age_days: Optional[int] = None
    creation_date: Optional[str] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_from: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: Optional[int] = Field(None, ge=0, le=100)


class SearchHistory(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    query: str
    timestamp: datetime = Field(default_factory=datetime.now)
    results_count: int
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None
    engine: str = "multi"


class StoredDomain(BaseModel):
    domain: str
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    tech: List[str] = Field(default_factory=list)
    title: Optional[str] = None
    relevance_score: Optional[int] = None


class AlertConfig(BaseModel):
    alert_type: str
    target: str


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int = 24
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None
    is_active: bool = True


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: Optional[List[Dict[str, Any]]] = None
    last_updated: str
    applied_filters: Dict[str, Any]


class AlertPayload(BaseModel):
    """Structured payload for alerts (email/webhook/Telegram) sent by AlertScheduler.

    Contains fresh domains and fully enriched DiscoveryResult objects (including
    all metadata fields populated by enrich_discovery_results()). Explicitly
    validated in scheduler and search tests.
    """
    job_id: str
    job_name: str
    tech: str
    term: str
    fresh_domains: List[str]
    results: List[DiscoveryResult]
    timestamp: str
    total_fresh: int
    message: Optional[str] = "New domains discovered by scheduled job"


__all__ = [
    "Category",
    "DorkPattern",
    "DiscoveryResult",
    "SearchHistory",
    "StoredDomain",
    "AlertConfig",
    "ScheduledJob",
    "AnalyticsSummary",
    "AlertPayload",
]
