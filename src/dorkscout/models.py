"""Pydantic models used throughout Dork Scout."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class Category(BaseModel):
    """Category metadata for UI."""

    id: str
    name: str
    icon: str
    description: Optional[str] = None


class DorkPattern(BaseModel):
    """A single dork pattern/signature with engine and category.

    Field 'signature' is the canonical name (supports advanced operators
    such as filetype:, intitle:). 'pattern' is supported as an alias for
    backward compatibility with tests, dorks.json and existing code.
    """

    signature: str = Field(
        ...,
        alias="pattern",
        description="Dork signature (accepts 'pattern' alias for compat)",
    )
    engine: str = Field(default="google", description="Target search engine")
    category: str = Field(default="platforms", description="Dork category")

    @property
    def pattern(self) -> str:
        """Backward-compatibility property so .pattern still works everywhere."""
        return self.signature

    def __str__(self) -> str:
        return f"{self.engine}:{self.signature[:50]}..."


class DiscoveryResult(BaseModel):
    """Enriched discovery result with tech and metadata."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: str
    title: Optional[str] = None
    detected_at: str
    domain_age_days: Optional[int] = None
    creation_date: Optional[str] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_from: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: float = Field(default=50.0)


class SearchHistory(BaseModel):
    """Record of a search for history."""

    query: str
    results_count: int
    timestamp: datetime = Field(default_factory=datetime.now)
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None


class StoredDomain(BaseModel):
    """Persisted domain with history."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    relevance_score: float = 50.0


class AlertConfig(BaseModel):
    """Configuration for alerts."""

    alert_type: str = "webhook"
    target: str


class ScheduledJob(BaseModel):
    """Scheduled monitoring job."""

    id: Optional[str] = None
    name: str
    tech: str
    term: str = ""
    interval_hours: int = 24
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None
    status: str = "active"


class AnalyticsSummary(BaseModel):
    """Summary for analytics dashboard."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    last_updated: str
    applied_filters: Dict[str, Any] = Field(default_factory=dict)


ScheduledJob.model_rebuild()
