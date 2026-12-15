"""Pydantic models for Dork Scout.

All models use Pydantic v2 style. DorkPattern now explicitly requires
the 'tech' field; callers have been updated to always supply it.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class DorkPattern(BaseModel):
    """A single validated search dork."""

    tech: str = Field(..., description="Technology this dork targets")
    pattern: str = Field(..., description="The raw dork string (may contain operators)")
    category: str = Field(..., description="Category the tech belongs to")
    engine: Literal["google", "bing", "duckduckgo", "baidu", "yandex"] = "google"


class Category(BaseModel):
    """Metadata for one category (used by UI and list command)."""

    id: str
    name: str
    icon: str
    description: Optional[str] = None


class DiscoveryResult(BaseModel):
    """Enriched discovery result with optional metadata and relevance."""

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
    relevance_score: Optional[int] = Field(None, ge=0, le=100)

    def model_dump(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        data = super().model_dump(*args, **kwargs)
        if isinstance(data.get("tech"), list):
            data["tech"] = ";".join(data["tech"]) if "csv" in str(kwargs.get("mode")) else data["tech"]
        return data


class SearchHistory(BaseModel):
    """Record of a performed search."""

    query: str
    results_count: int
    timestamp: datetime
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None


class StoredDomain(BaseModel):
    """Persisted unique domain with history."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    relevance_score: Optional[int] = None


class AlertConfig(BaseModel):
    """Configuration for an alert channel."""

    alert_type: Literal["email", "webhook", "telegram"] = "webhook"
    target: str


class ScheduledJob(BaseModel):
    """Persistent monitoring job."""

    id: str = Field(default_factory=lambda: datetime.now().strftime("job-%Y%m%d%H%M%S%f"))
    name: str
    tech: str
    term: str
    interval_hours: int = 24
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None


class AnalyticsSummary(BaseModel):
    """Analytics payload for dashboard (supports filters)."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    last_updated: str
    applied_filters: Dict[str, Any]


# Resolve forward reference
ScheduledJob.model_rebuild()
