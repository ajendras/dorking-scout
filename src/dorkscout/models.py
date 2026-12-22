"""Pydantic models for Dork Scout data structures, API payloads and responses.

All models use Pydantic v2 style. New request models were added to replace
raw dict handling in /api/search and /api/schedules endpoints.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DorkPattern(BaseModel):
    engine: Literal["google", "bing", "duckduckgo", "baidu", "yandex"]
    pattern: str
    category: str
    tech: str


class Category(BaseModel):
    name: str
    display_name: str
    description: str


class DiscoveryResult(BaseModel):
    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: Optional[datetime] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[datetime] = None
    relevance_score: Optional[int] = Field(None, ge=0, le=100)
    title: Optional[str] = None

    @field_validator("tech", mode="before")
    @classmethod
    def ensure_list(cls, v: Any) -> List[str]:
        if isinstance(v, str):
            return [v]
        return v or []


class SearchHistory(BaseModel):
    query: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: str
    engine: str
    result_count: int
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class StoredDomain(BaseModel):
    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AlertConfig(BaseModel):
    alert_type: Literal["email", "webhook", "telegram"]
    target: str


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    tech: Optional[str] = None
    term: Optional[str] = None
    interval_hours: int
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None
    is_active: bool = True


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]]
    applied_filters: Dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class HealthResponse(BaseModel):
    status: str
    version: str
    db_size_mb: float
    scheduler_running: bool
    cache_hits: int
    cache_misses: int


# Dedicated models for API payloads (replacing raw dicts)


class SearchRequest(BaseModel):
    """Request payload for POST /api/search.

    At least one of category or tech must be supplied together with term.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "category": "niches",
                "term": "vintage leather",
                "limit": 30,
            }
        }
    )

    category: Optional[str] = Field(
        None,
        description="Category (payment_gateways, platforms, niches, documents)",
    )
    tech: Optional[str] = Field(None, description="Technology name (e.g. Stripe)")
    term: str = Field(..., min_length=1, description="Search term or niche")
    limit: int = Field(20, ge=1, le=100, description="Maximum results to return")
    engines: Optional[List[str]] = Field(
        None, description="Limit to specific engines"
    )
    min_relevance: Optional[int] = Field(
        None, ge=0, le=100, description="Minimum relevance score"
    )


class ScheduleCreate(BaseModel):
    """Request payload for POST /api/schedules (create)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "New Stripe coffee shops",
                "tech": "Stripe",
                "term": "coffee",
                "interval_hours": 6,
                "alert": {"alert_type": "webhook", "target": "https://hooks.example.com"},
            }
        }
    )

    name: str = Field(..., min_length=3, max_length=120)
    tech: Optional[str] = None
    term: Optional[str] = None
    interval_hours: int = Field(24, gt=0, le=720)
    alert: AlertConfig


class ScheduleUpdate(BaseModel):
    """Request payload for PUT /api/schedules/{job_id} (update)."""

    name: Optional[str] = Field(None, min_length=3, max_length=120)
    interval_hours: Optional[int] = Field(None, gt=0, le=720)
    alert: Optional[AlertConfig] = None
    is_active: Optional[bool] = None


class SearchResponse(BaseModel):
    """Response shape for /api/search."""

    results: List[DiscoveryResult]
    total: int
    queries_used: int
    message: Optional[str] = None
