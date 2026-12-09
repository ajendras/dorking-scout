from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field


class Category(BaseModel):
    id: str
    name: str
    icon: str
    description: str


class DorkPattern(BaseModel):
    pattern: str
    engine: str = "google"
    category: str


class DiscoveryResult(BaseModel):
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
    relevance_score: int = 50  # default prevents NoneType errors in sort/dedup
    model_config = {"extra": "allow"}


class SearchHistory(BaseModel):
    query: str
    results_count: int
    timestamp: datetime
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None


class StoredDomain(BaseModel):
    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    relevance_score: Optional[int] = None


class AlertConfig(BaseModel):
    alert_type: str = "webhook"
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
    status: str = "active"


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]] = Field(default_factory=list)
    last_updated: str
    applied_filters: Dict[str, Any]


__all__ = [
    "Category",
    "DorkPattern",
    "DiscoveryResult",
    "SearchHistory",
    "StoredDomain",
    "ScheduledJob",
    "AlertConfig",
    "AnalyticsSummary",
]
