"""Web routes and HTMX handlers for the UI (index, analytics, schedules CRUD)."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from src.dorkscout.config import get_scheduler, get_store
from src.dorkscout.models import ScheduleCreate, ScheduledJob

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Render the main search UI."""
    store = get_store()
    total_domains = store.get_total_unique_domains()
    return templates.TemplateResponse(
        "index.html",
        {"request": request, "total_domains": total_domains},
    )


@router.get("/analytics", response_class=HTMLResponse)
def analytics(request: Request):
    """Render the analytics dashboard with Chart.js."""
    return templates.TemplateResponse(
        "index.html", {"request": request, "tab": "analytics"}
    )


@router.get("/schedules", response_class=HTMLResponse)
def schedules(request: Request):
    """Render the schedules management page (live table via HTMX)."""
    store = get_store()
    scheduler = get_scheduler()
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "schedules.html",
        {
            "request": request,
            "jobs": jobs,
            "scheduler_status": scheduler.running,
        },
    )


@router.post("/schedules", response_class=HTMLResponse)
def create_schedule_form(
    request: Request,
    name: str = Form(...),
    tech: str = Form(...),
    term: str = Form(...),
    interval_hours: int = Form(...),
    alert_type: str = Form(...),
    target: str = Form(...),
):
    """HTMX form handler to create a new scheduled alert job."""
    store = get_store()
    scheduler = get_scheduler()
    alert = {"alert_type": alert_type, "target": target}
    job_data = ScheduleCreate(
        name=name,
        tech=tech,
        term=term,
        interval_hours=interval_hours,
        alert=alert,
    )
    job = store.add_scheduled_job(job_data)
    scheduler.add_job(job)
    return RedirectResponse("/schedules", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/schedules/delete/{job_id}", response_class=HTMLResponse)
def delete_schedule_form(
    request: Request,
    job_id: str,
):
    """HTMX form handler to delete a scheduled job."""
    store = get_store()
    scheduler = get_scheduler()
    scheduler.remove_job(job_id)
    store.delete_scheduled_job(job_id)
    return RedirectResponse("/schedules", status_code=status.HTTP_303_SEE_OTHER)


@router.post(
    "/schedules/run/{job_id}",
    response_class=HTMLResponse,
    include_in_schema=False,
)
def run_now(
    request: Request,
    job_id: str,
):
    """Run a scheduled job immediately (background)."""
    scheduler = get_scheduler()
    scheduler.run_job_now(job_id)
    return RedirectResponse("/schedules", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/schedules/table", response_class=HTMLResponse)
def schedules_table(request: Request):
    """HTMX partial: refresh the jobs table."""
    store = get_store()
    jobs = store.get_scheduled_jobs()
    return templates.TemplateResponse(
        "schedules.html",
        {"request": request, "jobs": jobs, "partial": True},
    )


@router.post("/schedules/edit/{job_id}", response_class=HTMLResponse)
def edit_schedule_form(
    request: Request,
    job_id: str,
    name: str = Form(...),
    interval_hours: int = Form(...),
):
    """HTMX handler for inline schedule edits."""
    store = get_store()
    scheduler = get_scheduler()
    scheduler.update_job(job_id, name, interval_hours)
    store.update_scheduled_job(job_id, name, interval_hours)
    return RedirectResponse("/schedules", status_code=status.HTTP_303_SEE_OTHER)
