"""Web routes for the HTMX-driven UI of Dork Scout.

Serves the main index page (with category browser), the analytics dashboard,
and the new /schedules interface. All pages share the same warm organic
Tailwind design. The schedules page delivers a fully functional CRUD UI
with live table updates (status, last_run) via HTMX partial responses and
polling. Form submissions and action buttons replace only the table fragment
for a responsive experience without full page reloads.
"""

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from typing import Optional

from .models import ScheduledJob, AlertConfig
from .scheduler import AlertScheduler
from .store import DiscoveryStore

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Main landing page with curated category cards and search form."""
    return templates.TemplateResponse(
        "index.html", {"request": request, "active_tab": "home"}
    )


@router.get("/analytics", response_class=HTMLResponse)
def analytics_page(request: Request):
    """Analytics dashboard rendered inside the main template (or dedicated
    view). Data is provided via the /api/analytics endpoint consumed by
    client-side Chart.js.
    """
    return templates.TemplateResponse(
        "index.html", {"request": request, "active_tab": "analytics"}
    )


@router.get("/schedules", response_class=HTMLResponse)
def schedules_page(request: Request):
    """Full HTMX UI for managing AlertScheduler jobs.

    Renders a table of all jobs enriched with live APScheduler status and
    last_run timestamps from the store. Includes an add-job form and
    action buttons that trigger partial table refreshes.
    """
    store: DiscoveryStore = request.app.state.store
    scheduler: AlertScheduler = request.app.state.scheduler
    jobs: list[ScheduledJob] = store.get_scheduled_jobs()

    # Enrich each job with current scheduler state for live display
    for job in jobs:
        aps_job = scheduler.get_job(job.id)
        if aps_job and aps_job.next_run_time:
            job.status = "Active"
            job.next_run = aps_job.next_run_time.isoformat()
        else:
            job.status = "Paused"
            job.next_run = None
        # last_run is already populated by the store

    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "active_tab": "schedules",
            "partial": False,
            "message": None,
        },
    )


@router.get("/schedules/table", response_class=HTMLResponse)
def schedules_table(request: Request):
    """HTMX partial endpoint returning only the jobs table (and optional
    status message). Used for live refresh, post-create, delete and run-now.
    """
    store: DiscoveryStore = request.app.state.store
    scheduler: AlertScheduler = request.app.state.scheduler
    jobs: list[ScheduledJob] = store.get_scheduled_jobs()

    for job in jobs:
        aps_job = scheduler.get_job(job.id)
        if aps_job and aps_job.next_run_time:
            job.status = "Active"
            job.next_run = aps_job.next_run_time.isoformat()
        else:
            job.status = "Paused"
            job.next_run = None

    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "partial": True,
            "message": None,
        },
    )


@router.post("/schedules", response_class=HTMLResponse)
def create_schedule(
    request: Request,
    name: str = Form(...),
    tech: str = Form(...),
    term: Optional[str] = Form(""),
    interval_hours: int = Form(24),
    alert_type: str = Form("webhook"),
    target: str = Form(...),
):
    """HTMX form handler that creates a ScheduledJob, registers it with
    the scheduler and store, then returns an updated table fragment.
    """
    store: DiscoveryStore = request.app.state.store
    scheduler: AlertScheduler = request.app.state.scheduler

    alert = AlertConfig(alert_type=alert_type, target=target)
    job = ScheduledJob(
        name=name.strip(),
        tech=tech.strip(),
        term=term.strip() if term else "",
        interval_hours=interval_hours,
        alert=alert,
    )

    store.add_scheduled_job(job)
    scheduler.add_monitoring_job(job)

    # Return refreshed table
    jobs: list[ScheduledJob] = store.get_scheduled_jobs()
    for j in jobs:
        aps = scheduler.get_job(j.id)
        j.status = "Active" if (aps and aps.next_run_time) else "Paused"

    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "partial": True,
            "message": f"Job '{name}' added successfully.",
        },
    )


@router.delete("/schedules/{job_id}", response_class=HTMLResponse)
def delete_schedule(request: Request, job_id: str):
    """HTMX delete handler. Removes job from store and scheduler, returns
    refreshed table.
    """
    store: DiscoveryStore = request.app.state.store
    scheduler: AlertScheduler = request.app.state.scheduler

    store.delete_scheduled_job(job_id)
    scheduler.remove_job(job_id)

    jobs: list[ScheduledJob] = store.get_scheduled_jobs()
    for j in jobs:
        aps = scheduler.get_job(j.id)
        j.status = "Active" if (aps and aps.next_run_time) else "Paused"

    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "partial": True,
            "message": "Job deleted successfully.",
        },
    )


@router.post("/schedules/{job_id}/run", response_class=HTMLResponse)
def run_job_now(request: Request, job_id: str):
    """HTMX handler to trigger a job immediately. Returns refreshed table
    with updated last_run once the background task completes (best-effort).
    """
    scheduler: AlertScheduler = request.app.state.scheduler
    if not scheduler.run_job_now(job_id):
        raise HTTPException(status_code=404, detail="Job not found")

    # Small sleep not used in production; UI will poll shortly
    store: DiscoveryStore = request.app.state.store
    jobs: list[ScheduledJob] = store.get_scheduled_jobs()
    for j in jobs:
        aps = scheduler.get_job(j.id)
        j.status = "Active" if (aps and aps.next_run_time) else "Paused"

    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "partial": True,
            "message": "Job triggered successfully (running in background).",
        },
    )
