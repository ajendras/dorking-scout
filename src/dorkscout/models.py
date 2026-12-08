"""Pydantic models for Dork Scout.

Defines the core data structures used across search, detection, persistence,
scheduling and analytics.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field


class Category(BaseModel):
    """Category metadata (payment gateways, platforms, niches, documents)."""

    id: str
    name: str
    icon: str
    description: str


class DorkPattern(BaseModel):
    """A single curated dork with its target engine and category."""

    pattern: str
    engine: str
    category: str


class DiscoveryResult(BaseModel):
    """Rich result combining a discovered domain with detected tech and enrichment."""

    domain: str
    tech: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    detected_at: str
    title: Optional[str] = None
    domain_age_days: Optional[int] = None
    creation_date: Optional[str] = None
    ssl_issuer: Optional[str] = None
    ssl_valid_from: Optional[str] = None
    ssl_valid_to: Optional[str] = None
    relevance_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class SearchHistory(BaseModel):
    """Record of a performed search."""

    query: str
    results_count: int
    timestamp: str
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None


class StoredDomain(BaseModel):
    """Persisted unique domain with history and tech list (stored as JSON)."""

    domain: str
    tech: List[str]
    first_seen: str
    last_seen: str
    seen_count: int = 1


class AlertConfig(BaseModel):
    """Configuration for an alert delivered by a scheduled job."""

    alert_type: str = Field(..., pattern="^(email|webhook)$")
    target: str


class ScheduledJob(BaseModel):
    """A persisted monitoring job that runs on a schedule."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str
    interval_hours: int = Field(..., gt=0)
    alert: AlertConfig
    last_run: Optional[str] = None
    last_alerted: Optional[str] = None


class AnalyticsSummary(BaseModel):
    """Response shape for the /api/analytics endpoint.

    Includes the new age_distribution histogram data.
    """

    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: Dict[str, int] = Field(default_factory=dict)
    last_updated: str
    applied_filters: Dict[str, Any]
