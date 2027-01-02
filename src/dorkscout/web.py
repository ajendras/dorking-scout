"""Web routes and HTMX handlers for the UI (index, analytics, schedules CRUD)."""

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .config import get_scheduler, get_store
from .models import ScheduleCreate

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Main landing page with dork browser, results pane and tabs."""
    return templates.TemplateResponse(
        "index.html", {"request": request, "tab": "search"}
    )


@router.get("/analytics", response_class=HTMLResponse)
def analytics_page(request: Request):
    """Analytics dashboard with live-updating Chart.js graphs."""
    return templates.TemplateResponse(
        "index.html", {"request": request, "tab": "analytics"}
    )


@router.get("/schedules", response_class=HTMLResponse)
def schedules_page(request: Request):
    """Schedules CRUD page with live table, forms and HTMX partials."""
    store = get_store()
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
        },
    )


@router.post("/schedules/add", response_class=HTMLResponse)
def add_schedule_htmx(
    request: Request,
    name: str = Form(...),
    tech: str = Form(...),
    term: str = Form(...),
    interval_hours: int = Form(24),
    alert_type: str = Form("webhook"),
    target: str = Form(...),
):
    """HTMX endpoint to create schedule and return refreshed table fragment."""
    store = get_store()
    scheduler = get_scheduler()
    alert = {"alert_type": alert_type, "target": target}
    create = ScheduleCreate(
        name=name,
        tech=tech,
        term=term,
        interval_hours=interval_hours,
        alert=alert,
    )
    job = ScheduledJob(  # type: ignore[name-defined]  # model handles id
        id=None,
        name=create.name,
        tech=create.tech,
        term=create.term,
        interval_hours=create.interval_hours,
        alert=create.alert,
        is_active=True,
    )
    store.add_scheduled_job(job)
    scheduler.add_job(job)
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "partials/schedule_table.html",
        {"request": request, "jobs": jobs},
    )


@router.post("/schedules/{job_id}/run", response_class=HTMLResponse)
def run_now_htmx(request: Request, job_id: str):
    """HTMX endpoint to trigger a scheduled job immediately."""
    scheduler = get_scheduler()
    scheduler.run_job_now(job_id)
    store = get_store()
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "partials/schedule_table.html",
        {"request": request, "jobs": jobs},
    )


@router.delete("/schedules/{job_id}", response_class=HTMLResponse)
def delete_schedule_htmx(request: Request, job_id: str):
    """HTMX endpoint to delete a job and return updated table."""
    store = get_store()
    scheduler = get_scheduler()
    store.delete_scheduled_job(job_id)
    scheduler.remove_job(job_id)
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "partials/schedule_table.html",
        {"request": request, "jobs": jobs},
    )
