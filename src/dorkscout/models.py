"""Pydantic models for Dork Scout.

Defines the data structures used across search, storage, scheduling and analytics.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, Field


class Category(BaseModel):
    id: str
    name: str
    icon: str
    description: str


class DorkPattern(BaseModel):
    pattern: str
    engine: str
    category: str


class DiscoveryResult(BaseModel):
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
    relevance_score: Optional[int] = Field(default=50, ge=0, le=100)


class SearchHistory(BaseModel):
    query: str
    timestamp: datetime
    results_count: int
    category: Optional[str] = None
    tech: Optional[str] = None
    term: Optional[str] = None


class StoredDomain(BaseModel):
    domain: str
    first_seen: datetime
    last_seen: datetime
    seen_count: int = 1
    tech: List[str] = Field(default_factory=list)
    relevance_scores: List[int] = Field(default_factory=list)


class AlertConfig(BaseModel):
    alert_type: Literal[
        "email", "webhook", "slack", "discord", "telegram"
    ] = "webhook"
    target: str = Field(..., description="Email, webhook URL or Telegram chat_id")


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    tech: str
    term: str = ""
    interval_hours: int = 24
    alert: AlertConfig
    last_run: Optional[datetime] = None
    last_alerted: Optional[datetime] = None
    status: str = "active"


class AnalyticsSummary(BaseModel):
    total_domains: int
    tech_distribution: Dict[str, int]
    top_techs: List[Dict[str, Any]]
    age_distribution: Optional[List[Dict[str, Any]]] = None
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
