"""Dork Scout package.

Provides library functions for dork loading, multi-engine searching,
lightweight tech detection, persistent storage and the FastAPI app
factory for the web UI and API.
"""

from .dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
    load_dorks,
)
from .models import (
    AlertConfig,
    AnalyticsSummary,
    DiscoveryResult,
    HealthResponse,
    ScheduleCreate,
    ScheduleUpdate,
    ScheduledJob,
    SearchRequest,
    SearchResponse,
)

__version__ = "0.1.0"

__all__ = [
    "build_query",
    "generate_dorks_for_tech",
    "get_category_choices",
    "get_dorks",
    "get_dork_summary",
    "get_tech_choices_for_category",
    "get_tech_to_category",
    "list_all_techs",
    "load_dorks",
    "DiscoveryResult",
    "HealthResponse",
    "SearchRequest",
    "SearchResponse",
    "ScheduleCreate",
    "ScheduleUpdate",
    "ScheduledJob",
    "AlertConfig",
    "AnalyticsSummary",
    "__version__",
]
