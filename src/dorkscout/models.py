"""Pydantic models for Dork Scout.

Defines the core data structures used across search, detection,
persistence and the API: DorkPattern, DiscoveryResult, analytics
models, scheduler models and the new MetadataCache model.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class DorkPattern(BaseModel):
    pattern: str
    engine: str = "google"
    category: Optional[str] = None

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        if v not in ("google", "bing", "duckduckgo", "baidu", "yandex"):
            raise ValueError("Unsupported engine")
        return v


class Category(BaseModel):
    id: str
    name: str
    icon: str
    description: str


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
    relevance_score: Optional[float] = Field(default=None, ge=0, le=100)


class SearchHistory(BaseModel):
    query: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None
    result_count: int
    timestamp: str
    engine: str = "multi"


class StoredDomain(BaseModel):
    domain: str
    first_seen: str
    last_seen: str
    seen_count: int = 1
    tech: List[str] = Field(default_factory=list)
    title: Optional[str] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    relevance_score: Optional[float] = None


class ScheduledJob(BaseModel):
    job_id: str = Field(default_factory=lambda: str(__import__("uuid").uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int = 24
    alert: "AlertConfig"
    last_run: Optional[str] = None
    last_alerted: Optional[str] = None
    is_active: bool = True


class AlertConfig(BaseModel):
    alert_type: str = Field(default="webhook", pattern="^(email|webhook|telegram)$")
    target: str


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: Optional[List[Dict[str, Any]]] = None
    last_updated: str
    applied_filters: Dict[str, Any]


class MetadataCache(BaseModel):
    """Cached enriched metadata with explicit TTL tracking."""

    domain: str
    domain_age_days: Optional[int] = None
    creation_date: Optional[str] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_from: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: Optional[float] = None
    cached_at: datetime


# Forward reference fix
ScheduledJob.model_rebuild()


__all__ = [
    "DorkPattern",
    "Category",
    "DiscoveryResult",
    "SearchHistory",
    "StoredDomain",
    "ScheduledJob",
    "AlertConfig",
    "AnalyticsSummary",
    "MetadataCache",
]
