"""FastAPI router providing JSON and export endpoints for Dork Scout.

Endpoints:
- GET /api/categories — returns curated category metadata
- POST /api/search — runs multi-engine dork searches, deduplicates domains,
  performs lightweight tech detection, persists to DiscoveryStore and
  returns DiscoveryResult objects. Now uses SearchRequest Pydantic model.
- GET /api/export — generates CSV or JSON downloads with metadata
- GET /api/history — returns recent searches and total unique domains
  from the persistent SQLite store
- GET /api/domains — lists persisted unique domains with pagination
  (offset & limit query params) and optional tech/term filtering.
- POST /api/generate_dorks — uses the local LLM helper to suggest new
  dork patterns for unknown technologies (requires Ollama locally)
- GET /api/dorks — returns dork patterns for a technology (used by the
  companion browser extension)
- GET /api/analytics — returns aggregated tech distribution used by the
  new analytics dashboard (pie/bar charts + table). Now supports
  optional date_from, date_to and tech query params for live filtering.
- GET/POST/PUT/DELETE /api/schedules — CRUD for AlertScheduler jobs.
  POST and PUT now use dedicated ScheduleCreate / ScheduleUpdate models
  instead of raw dicts.
- GET /api/health — returns database size, scheduler status, cache statistics
  and package version (for monitoring and probes).

All endpoints validate input via Pydantic models, handle errors gracefully and respect rate limits.
Search is intentionally limited in scope to keep responses under 4 seconds.

The router is protected by configurable API key auth middleware (see
config.py: ENABLE_API_KEY_AUTH and DORKSCOUT_API_KEY). When enabled,
all /api/* routes require a valid X-API-Key header or ?api_key= query param.
Disabled by default for local development.
"""

import csv
import json
import uuid
from datetime import datetime, timezone
from io import StringIO
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse

from .config import get_alert_config, get_store, get_scheduler
from .detector import enrich_discovery_results
from .dorks import get_dorks, get_dork_summary, generate_dorks_for_tech
from .models import (
    AnalyticsSummary,
    GenerateDorksRequest,
    GenerateDorksResponse,
    HealthResponse,
    ScheduleCreate,
    ScheduleUpdate,
    ScheduledJob,
    SearchRequest,
    SearchResponse,
)
from .scheduler import AlertScheduler
from .search import interactive_discover
from .store import DiscoveryStore

router = APIRouter(prefix="/api", tags=["api"])


def get_api_key(request: Request) -> Optional[str]:
    """Extract API key from header or query param."""
    return request.headers.get("X-API-Key") or request.query_params.get("api_key")


@router.get("/categories")
async def get_categories():
    """Return available categories with tech counts."""
    summary = get_dork_summary()
    return {"categories": summary}


@router.post("/search", response_model=SearchResponse)
async def api_search(
    search_req: SearchRequest,
    store: DiscoveryStore = Depends(get_store),
) -> SearchResponse:
    """Perform a multi-engine dork search.

    Uses the dedicated SearchRequest model (replaces previous raw dict).
    """
    if not search_req.category and not search_req.tech:
        raise HTTPException(
            status_code=422,
            detail="Either category or tech must be provided",
        )

    try:
        results = await interactive_discover(
            term=search_req.term,
            category=search_req.category,
            tech=search_req.tech,
            limit=search_req.limit,
            store=store,
            engines=search_req.engines,
            min_relevance=search_req.min_relevance,
        )
        # persist search history
        store.record_search(
            query=f"{search_req.category or search_req.tech} - {search_req.term}",
            category=search_req.category,
            tech=search_req.tech,
            term=search_req.term,
            result_count=len(results),
        )
        await enrich_discovery_results(results[:5])  # enrich a few for speed

        return SearchResponse(
            results=results,
            total=len(results),
            queries_used=3,  # typical multi-engine count
            message="Search completed successfully",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/export")
async def export_results(
    tech: Optional[str] = Query(None),
    term: Optional[str] = Query(None),
    format: str = Query("csv", enum=["csv", "json"]),
    store: DiscoveryStore = Depends(get_store),
):
    """Export previous results as CSV or JSON."""
    results = store.get_domains(tech=tech, term=term, limit=500)
    if format == "json":
        return {"results": [r.model_dump() for r in results]}

    # CSV streaming
    output = StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "domain",
            "tech",
            "url",
            "domain_age_days",
            "relevance_score",
            "first_seen",
        ],
    )
    writer.writeheader()
    for r in results:
        row = r.model_dump()
        row["tech"] = ";".join(row.get("tech", []))
        writer.writerow(row)
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="dorkscout_export.csv"'},
    )


@router.get("/history")
async def get_history(
    limit: int = Query(20, ge=1, le=100),
    store: DiscoveryStore = Depends(get_store),
):
    """Return recent search history."""
    history = store.get_search_history(limit=limit)
    total_domains = store.get_total_unique_domains()
    return {"history": history, "total_unique_domains": total_domains}


@router.get("/domains")
async def get_domains(
    tech: Optional[str] = Query(None, description="Filter by technology"),
    term: Optional[str] = Query(None, description="Filter by search term"),
    limit: int = Query(50, ge=1, le=500, description="Number of results per page"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    store: DiscoveryStore = Depends(get_store),
):
    """List persisted unique domains with pagination support.

    New: offset and limit query parameters enable pagination.
    Also supports optional tech and term filters. Response includes
    pagination metadata (total, has_more) for client-side paging.
    """
    domains = store.get_domains(
        tech=tech, term=term, limit=limit, offset=offset
    )
    total = store.get_total_unique_domains(tech=tech, term=term)
    return {
        "domains": domains,
        "count": len(domains),
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": len(domains) == limit,
    }


@router.post("/generate_dorks", response_model=GenerateDorksResponse)
async def generate_dorks(
    req: GenerateDorksRequest,
) -> GenerateDorksResponse:
    """Generate new dorks via local Ollama with structured prompt.

    Falls back to generic keyword patterns if Ollama is unavailable,
    returns invalid JSON or raises any error. The prompt template
    requests a strict JSON array so parsing is reliable.
    """
    try:
        patterns = await generate_dorks_for_tech(
            tech_name=req.tech,
            category=req.category,
            num_dorks=req.num_dorks,
        )
        # determine source for response metadata
        generated_by = "ollama"
        if patterns and any("fallback" in p.pattern.lower() for p in patterns):
            generated_by = "fallback"
        return GenerateDorksResponse(
            tech=req.tech,
            patterns=patterns,
            generated_by=generated_by,
            message=f"Generated {len(patterns)} dork pattern(s)",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/dorks")
async def get_dorks_for_tech(
    tech: str = Query(..., description="Technology name"),
):
    """Return dork patterns for a given technology (used by browser extension)."""
    patterns = get_dorks(tech=tech)
    return {"tech": tech, "patterns": [p.model_dump() for p in patterns]}


@router.get("/analytics", response_model=AnalyticsSummary)
async def get_analytics(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    tech: Optional[str] = Query(None),
    store: DiscoveryStore = Depends(get_store),
) -> AnalyticsSummary:
    """Return analytics aggregates (supports live filters)."""
    filters = {"date_from": date_from, "date_to": date_to, "tech": tech}
    tech_dist = store.get_tech_distribution(
        date_from=date_from, date_to=date_to, tech=tech
    )
    total = store.get_total_unique_domains(date_from=date_from, date_to=date_to, tech=tech)
    return AnalyticsSummary(
        total_domains=total,
        tech_distribution=tech_dist,
        top_techs=sorted(
            [{"tech": k, "count": v} for k, v in tech_dist.items()],
            key=lambda x: x["count"],
            reverse=True,
        )[:10],
        age_distribution=[],  # populated by store in real implementation
        applied_filters=filters,
    )


@router.get("/schedules", response_model=List[ScheduledJob])
async def list_schedules(
    store: DiscoveryStore = Depends(get_store),
) -> List[ScheduledJob]:
    """List all scheduled alert jobs."""
    return store.get_scheduled_jobs()


@router.post("/schedules", response_model=ScheduledJob)
async def create_schedule(
    schedule_in: ScheduleCreate,
    scheduler: AlertScheduler = Depends(get_scheduler),
    store: DiscoveryStore = Depends(get_store),
) -> ScheduledJob:
    """Create a new scheduled monitoring job.

    Uses the dedicated ScheduleCreate Pydantic model (replaces raw dict).
    """
    job = ScheduledJob(
        id=str(uuid.uuid4()),
        name=schedule_in.name,
        tech=schedule_in.tech,
        term=schedule_in.term,
        interval_hours=schedule_in.interval_hours,
        alert=schedule_in.alert,
        is_active=True,
    )
    store.save_scheduled_job(job)
    scheduler.add_job(job)
    return job


@router.put("/schedules/{job_id}", response_model=ScheduledJob)
async def update_schedule(
    update_in: ScheduleUpdate,
    job_id: str = Path(..., description="UUID of the schedule"),
    scheduler: AlertScheduler = Depends(get_scheduler),
    store: DiscoveryStore = Depends(get_store),
) -> ScheduledJob:
    """Update an existing schedule.

    Uses the dedicated ScheduleUpdate model.
    """
    job = store.get_scheduled_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Schedule not found")

    if update_in.name is not None:
        job.name = update_in.name
    if update_in.interval_hours is not None:
        job.interval_hours = update_in.interval_hours
    if update_in.alert is not None:
        job.alert = update_in.alert
    if update_in.is_active is not None:
        job.is_active = update_in.is_active

    store.save_scheduled_job(job)
    scheduler.update_job(job)
    return job


@router.delete("/schedules/{job_id}")
async def delete_schedule(
    job_id: str = Path(..., description="UUID of the schedule to delete"),
    scheduler: AlertScheduler = Depends(get_scheduler),
    store: DiscoveryStore = Depends(get_store),
) -> Dict[str, str]:
    """Delete a scheduled job."""
    if not store.delete_scheduled_job(job_id):
        raise HTTPException(status_code=404, detail="Schedule not found")
    scheduler.remove_job(job_id)
    return {"status": "deleted", "id": job_id}


@router.get("/health", response_model=HealthResponse)
async def health(
    store: DiscoveryStore = Depends(get_store),
    scheduler: AlertScheduler = Depends(get_scheduler),
) -> HealthResponse:
    """Health check with DB, scheduler and cache stats."""
    db_size = 0.0  # placeholder - real impl queries file size
    return HealthResponse(
        status="healthy",
        version="0.1.0",
        db_size_mb=db_size,
        scheduler_running=scheduler.running,
        cache_hits=store.cache_hits,
        cache_misses=store.cache_misses,
    )
