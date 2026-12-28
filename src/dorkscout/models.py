"""Pydantic models for Dork Scout.

Defines request/response shapes for the API, CLI and internal objects.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class DorkPattern(BaseModel):
    """A single curated or generated dork pattern."""

    pattern: str
    engine: str = "google"
    category: str = "platforms"
    tech: str = ""

    @field_validator("engine")
    @classmethod
    def validate_engine(cls, v: str) -> str:
        if v not in ("google", "bing", "duckduckgo", "baidu", "yandex"):
            raise ValueError("Unsupported engine")
        return v


class Category(BaseModel):
    """Metadata for a dork category."""

    name: str
    tech_count: int
    dork_count: int


class DiscoveryResult(BaseModel):
    """Enriched search result with metadata."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: Optional[str] = None
    domain_age_days: Optional[int] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: int = 50
    title: Optional[str] = None


class SearchRequest(BaseModel):
    """Request payload for /api/search."""

    term: str
    category: Optional[str] = None
    tech: Optional[str] = None
    limit: int = Field(20, ge=1, le=100)
    engines: List[str] = Field(default_factory=lambda: ["google", "bing"])
    min_relevance: int = Field(30, ge=0, le=100)


class SearchResponse(BaseModel):
    """Response from a search operation."""

    results: List[DiscoveryResult]
    total: int
    queries_used: int
    message: str = "Success"


class ScheduleCreate(BaseModel):
    """Payload for creating a scheduled job."""

    name: str
    tech: str
    term: str
    interval_hours: int = Field(24, ge=1)
    alert: Dict[str, Any]


class ScheduleUpdate(BaseModel):
    """Payload for updating a scheduled job."""

    name: Optional[str] = None
    interval_hours: Optional[int] = None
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


class AnalyticsSummary(BaseModel):
    """Analytics aggregates for dashboard."""

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: List[Dict[str, Any]]
    applied_filters: Dict[str, Any]
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str
    version: str
    db_size_mb: float
    scheduler_running: bool
    cache_hits: int
    cache_misses: int


class GenerateDorksRequest(BaseModel):
    """Request for LLM-powered dork generation."""

    tech: str = Field(..., min_length=2, description="Technology name")
    category: str = Field("platforms", description="Category to place the tech under")
    num_dorks: int = Field(5, ge=1, le=10, description="Number of patterns to generate")


class GenerateDorksResponse(BaseModel):
    """Response from dork generation endpoint."""

    tech: str
    patterns: List[DorkPattern]
    generated_by: str  # "ollama" or "fallback"
    message: str


__all__ = [
    "DorkPattern",
    "Category",
    "DiscoveryResult",
    "SearchRequest",
    "SearchResponse",
    "ScheduleCreate",
    "ScheduleUpdate",
    "ScheduledJob",
    "AnalyticsSummary",
    "HealthResponse",
    "GenerateDorksRequest",
    "GenerateDorksResponse",
]
