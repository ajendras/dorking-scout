"""Web UI routes and FastAPI app factory for Dork Scout.

Serves the earthy HTMX-powered UI (index with tabs for search/analytics, dedicated schedules CRUD page).
The create_web_app() factory assembles the app, includes the API router, mounts Jinja2 templates,
initializes DiscoveryStore + AlertScheduler on startup (restoring persisted jobs), registers
shutdown cleanup, and exposes HTMX-compatible endpoints/partials for live table updates, add/delete
actions. Consistent with the warm organic Tailwind design and all features described in README.
"""

import asyncio
from typing import Annotated, Any, Optional

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .api import router as api_router
from .config import DB_PATH
from .models import AlertConfig, ScheduledJob
from .scheduler import AlertScheduler
from .store import DiscoveryStore

templates = Jinja2Templates(directory="templates")


def get_store(request: Request) -> DiscoveryStore:
    if not hasattr(request.app.state, "store"):
        raise HTTPException(status_code=500, detail="Store not initialized")
    return request.app.state.store


def get_scheduler(request: Request) -> AlertScheduler:
    if not hasattr(request.app.state, "scheduler"):
        raise HTTPException(status_code=500, detail="Scheduler not initialized")
    return request.app.state.scheduler


def create_web_app() -> FastAPI:
    """Factory that returns a fully-configured FastAPI app for the UI + API.

    Wires routers, templates, persistent store, background scheduler (with job restoration),
    startup/shutdown events, and all HTML/HTMX routes (including partials for live schedules table).
    """
    app = FastAPI(
        title="Dork Scout",
        description="Discover unique websites by tech stack, payment gateway or product niche using curated search dorks",
        version="0.1.0",
    )

    app.include_router(api_router)

    @app.on_event("startup")
    def on_startup() -> None:
        store = DiscoveryStore()
        app.state.store = store

        scheduler = AlertScheduler(store=store)
        app.state.scheduler = scheduler
        scheduler.start()

        # Restore any persisted monitoring jobs from SQLite
        for job in store.get_scheduled_jobs():
            scheduler.add_monitoring_job(job)

    @app.on_event("shutdown")
    def on_shutdown() -> None:
        if hasattr(app.state, "scheduler") and app.state.scheduler is not None:
            app.state.scheduler.shutdown()
        if hasattr(app.state, "store") and app.state.store is not None:
            app.state.store.close()

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index(request: Request) -> HTMLResponse:
        """Main landing page with category browser, search form and tabs."""
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "title": "Dork Scout",
                "active_tab": "search",
            },
        )

    @app.get("/analytics", response_class=HTMLResponse, include_in_schema=False)
    def analytics(request: Request) -> HTMLResponse:
        """Analytics dashboard (reuses index.html with JS-driven tab + Chart.js)."""
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "title": "Analytics - Dork Scout",
                "active_tab": "analytics",
            },
        )

    @app.get("/schedules", response_class=HTMLResponse, include_in_schema=False)
    def schedules(
        request: Request, store: Annotated[DiscoveryStore, Depends(get_store)]
    ) -> HTMLResponse:
        """Schedules management UI with live-updating table (HTMX polling)."""
        jobs = store.get_scheduled_jobs()
        return templates.TemplateResponse(
            "schedules.html",
            {
                "request": request,
                "jobs": jobs,
                "title": "Schedules - Dork Scout",
                "partial": False,
            },
        )

    @app.get("/partials/schedules-table", response_class=HTMLResponse, include_in_schema=False)
    def schedules_table_partial(
        request: Request, store: Annotated[DiscoveryStore, Depends(get_store)]
    ) -> HTMLResponse:
        """HTMX partial response containing only the jobs table (for polling/refresh)."""
        jobs = store.get_scheduled_jobs()
        return templates.TemplateResponse(
            "schedules.html",
            {
                "request": request,
                "jobs": jobs,
                "partial": True,
            },
        )

    @app.post("/schedules", response_class=HTMLResponse, include_in_schema=False)
    def create_schedule_form(
        request: Request,
        name: Annotated[str, Form()],
        tech: Annotated[str, Form()],
        term: Annotated[str, Form()],
        interval_hours: Annotated[int, Form()] = 24,
        alert_type: Annotated[str, Form()] = "webhook",
        target: Annotated[str, Form()] = "",
        store: Annotated[DiscoveryStore, Depends(get_store)] = None,
        scheduler: Annotated[AlertScheduler, Depends(get_scheduler)] = None,
    ) -> HTMLResponse:
        """HTMX form handler to add a new scheduled job; returns refreshed table partial."""
        if store is None:
            store = request.app.state.store
        if scheduler is None:
            scheduler = request.app.state.scheduler

        alert = AlertConfig(alert_type=alert_type, target=target)
        job = ScheduledJob(
            name=name,
            tech=tech,
            term=term,
            interval_hours=interval_hours,
            alert=alert,
        )
        store.add_scheduled_job(job)
        scheduler.add_monitoring_job(job)

        jobs = store.get_scheduled_jobs()
        return templates.TemplateResponse(
            "schedules.html",
            {
                "request": request,
                "jobs": jobs,
                "partial": True,
                "message": "Schedule created successfully",
            },
        )

    @app.post("/schedules/delete/{job_id}", response_class=HTMLResponse, include_in_schema=False)
    def delete_schedule_form(
        request: Request,
        job_id: str,
        store: Annotated[DiscoveryStore, Depends(get_store)],
        scheduler: Annotated[AlertScheduler, Depends(get_scheduler)],
    ) -> HTMLResponse:
        """HTMX handler to delete a job; returns refreshed table partial."""
        store.delete_scheduled_job(job_id)
        scheduler.remove_job(job_id)
        jobs = store.get_scheduled_jobs()
        return templates.TemplateResponse(
            "schedules.html",
            {
                "request": request,
                "jobs": jobs,
                "partial": True,
                "message": "Schedule deleted",
            },
        )

    @app.post("/schedules/run/{job_id}", response_class=HTMLResponse, include_in_schema=False)
    def run_now(
        request: Request,
        job_id: str,
        store: Annotated[DiscoveryStore, Depends(get_store)],
        scheduler: Annotated[AlertScheduler, Depends(get_scheduler)],
    ) -> HTMLResponse:
        """HTMX one-click 'Run Now' that triggers an immediate job execution."""
        scheduler.run_job_now(job_id)
        jobs = store.get_scheduled_jobs()
        return templates.TemplateResponse(
            "schedules.html",
            {
                "request": request,
                "jobs": jobs,
                "partial": True,
                "message": "Job executed manually",
            },
        )

    return app
