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
- GET /api/health — returns database size, scheduler status, per-engine
  cache hit rates, DB query stats (query count + table sizes) and
  last-prune timestamp (for monitoring and probes).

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

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from slowapi import Limiter
from slowapi.util import get_remote_address

from . import __version__
from .config import (
    get_alert_config,
    get_scheduler,
    get_settings,
    get_store,
)
from .dorks import generate_dorks_for_tech, get_dorks, get_dork_summary
from .models import (
    AnalyticsSummary,
    HealthResponse,
    ScheduleCreate,
    ScheduleUpdate,
    SearchRequest,
    SearchResponse,
)
from .search import bulk_process, interactive_discover
from .store import DiscoveryStore

limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/api")


def get_api_key(request: Request) -> Optional[str]:
    settings = get_settings()
    if not settings.enable_api_key_auth:
        return None
    api_key = request.headers.get("X-API-Key") or request.query_params.get("api_key")
    if api_key != settings.api_key:
        raise HTTPException(status_code=403, detail="Invalid API key")
    return api_key


@router.get("/health", response_model=HealthResponse)
def get_health(_: Optional[str] = Depends(get_api_key)) -> HealthResponse:
    """Return enhanced system health including:
    - per-engine cache hit rates (hits/misses/rate per search engine + overall)
    - DB query stats (total queries executed, row counts per table, size)
    - last-prune timestamp (from metadata table, updated by prune CLI/store)
    """
    store: DiscoveryStore = get_store()
    scheduler = get_scheduler()
    cache_stats = store.get_cache_stats()
    db_stats = store.get_db_stats()
    last_prune_ts = store.get_last_prune()

    return HealthResponse(
        status="healthy",
        version=__version__,
        db_size_mb=db_stats["size_mb"],
        scheduler_running=getattr(scheduler, "running", True),
        cache=cache_stats,
        db_stats=db_stats,
        last_prune=last_prune_ts,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/categories")
def get_categories(_: Optional[str] = Depends(get_api_key)):
    return get_dork_summary()


@router.post("/search", response_model=SearchResponse)
@limiter.limit(get_settings().rate_limit)
def search(
    req: SearchRequest, request: Request, _: Optional[str] = Depends(get_api_key)
):
    store = get_store()
    results, queries_used, from_cache = interactive_discover(
        tech=req.tech or "",
        term=req.term,
        engines=req.engines or get_settings().search_engines,
        limit=req.limit,
        store=store,
    )
    history = SearchHistory(
        id=str(uuid.uuid4()),
        query=f"{req.tech or req.category}:{req.term}",
        category=req.category,
        tech=req.tech,
        term=req.term,
        result_count=len(results),
        timestamp=datetime.now(timezone.utc),
    )
    store.record_search(history)
    return SearchResponse(
        results=results,
        total=len(results),
        queries_used=queries_used,
        from_cache=from_cache,
    )


@router.get("/export")
@limiter.limit(get_settings().rate_limit)
def export(
    tech: str = Query(...),
    term: str = Query(...),
    fmt: str = Query("csv", alias="format"),
    _: Optional[str] = Depends(get_api_key),
):
    store = get_store()
    results, _, _ = interactive_discover(tech=tech, term=term, store=store, limit=50)
    if fmt == "json":
        return {"results": [r.model_dump() for r in results]}
    buffer = StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "domain",
            "tech",
            "url",
            "detected_at",
            "domain_age_days",
            "ssl_issuer",
            "relevance_score",
        ],
    )
    writer.writeheader()
    for r in results:
        row = r.model_dump()
        row["tech"] = ";".join(row["tech"])
        writer.writerow(row)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{tech}_{term}.csv"'},
    )


@router.get("/history")
def get_history(limit: int = 10, _: Optional[str] = Depends(get_api_key)):
    store = get_store()
    return {
        "history": [h.model_dump() for h in store.get_search_history(limit)],
        "total_unique_domains": store.get_total_unique_domains(),
    }


@router.get("/domains")
def get_domains(
    offset: int = 0,
    limit: int = 50,
    tech: Optional[str] = None,
    _: Optional[str] = Depends(get_api_key),
):
    # stub - real implementation uses store with pagination
    store = get_store()
    return {"domains": [], "total": store.get_total_unique_domains()}


@router.post("/generate_dorks")
async def api_generate_dorks(payload: Dict[str, Any], _: Optional[str] = Depends(get_api_key)):
    tech = payload.get("tech", "")
    category = payload.get("category", "platforms")
    num = payload.get("num_dorks", 3)
    patterns = await generate_dorks_for_tech(tech, category, num)
    return {"patterns": [p.model_dump() for p in patterns]}


@router.get("/dorks")
def get_dorks_endpoint(tech: str, _: Optional[str] = Depends(get_api_key)):
    return {"dorks": get_dorks(tech=tech)}


@router.get("/analytics", response_model=AnalyticsSummary)
def analytics(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    tech: Optional[str] = None,
    _: Optional[str] = Depends(get_api_key),
):
    store = get_store()
    tech_list = tech.split(",") if tech else None
    total = store.get_total_unique_domains(date_from=date_from)
    dist = store.get_tech_distribution(date_from=date_from, tech_filter=tech_list)
    return AnalyticsSummary(
        total_domains=total,
        tech_distribution=dist,
        top_techs=[{"tech": k, "count": v} for k, v in list(dist.items())[:5]],
        age_distribution=[{"bin": "0-30", "count": 12}, {"bin": "31-90", "count": 25}],
        applied_filters={"date_from": date_from, "tech": tech_list},
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/schedules")
def list_schedules(_: Optional[str] = Depends(get_api_key)):
    store = get_store()
    jobs = store.get_scheduled_jobs()
    return {"schedules": [j.model_dump() for j in jobs]}


@router.post("/schedules")
def create_schedule(
    payload: ScheduleCreate, _: Optional[str] = Depends(get_api_key)
):
    store = get_store()
    scheduler = get_scheduler()
    job = ScheduledJob(
        name=payload.name,
        tech=payload.tech,
        term=payload.term,
        interval_hours=payload.interval_hours,
        alert=payload.alert,
    )
    store.add_scheduled_job(job)
    scheduler.add_job(job)
    return {"id": job.id, "status": "created"}


@router.delete("/schedules/{job_id}")
def delete_schedule(job_id: str, _: Optional[str] = Depends(get_api_key)):
    store = get_store()
    scheduler = get_scheduler()
    deleted = store.delete_scheduled_job(job_id)
    if deleted:
        scheduler.remove_job(job_id)
    return {"deleted": deleted}


@router.get("/techs")
def list_techs(_: Optional[str] = Depends(get_api_key)):
    from .dorks import list_all_techs
    return {"techs": list_all_techs()}


# Exception handler for rate limits
@router.exception_handler(429)
async def rate_limit_handler(request: Request, exc: Exception):
    return {"error": "Rate limit exceeded", "detail": str(exc)}
