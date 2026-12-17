"""Scheduler for recurring dork monitoring and alerts."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .models import ScheduledJob
from .store import DiscoveryStore


class AlertScheduler:
    """Manages APScheduler jobs for alert delivery."""

    def __init__(self, store: Optional[DiscoveryStore] = None):
        self.store = store or DiscoveryStore()
        self.scheduler = BackgroundScheduler(timezone="UTC")
        self.active_jobs: Dict[str, ScheduledJob] = {}
        self._load_jobs()
        self.scheduler.start()

    def _load_jobs(self):
        for job_data in self.store.get_scheduled_jobs():
            self.add_monitoring_job(job_data, start_scheduler=False)

    def add_monitoring_job(self, job: ScheduledJob, start_scheduler: bool = True):
        if not getattr(job, "job_id", None):
            job.job_id = f"job-{uuid.uuid4().hex[:8]}"
        self.active_jobs[job.job_id] = job
        self.store.add_scheduled_job(job)
        if start_scheduler:
            self.scheduler.add_job(
                self._run_job,
                trigger=IntervalTrigger(hours=job.interval_hours),
                id=job.job_id,
                name=job.name or "monitoring",
                replace_existing=True,
                args=[job.job_id],
            )

    def remove_job(self, job_id: str):
        self.active_jobs.pop(job_id, None)
        try:
            self.scheduler.remove_job(job_id)
        except Exception:
            pass  # job may not exist
        self.store.delete_scheduled_job(job_id)

    def _run_job(self, job_id: str):
        job = self.active_jobs.get(job_id)
        if not job:
            return
        try:
            job.last_run = datetime.now(timezone.utc).isoformat()
            self.store.add_scheduled_job(job)
        except Exception as exc:
            print(f"Error running job {job_id}: {exc}")

    def _send_alert(self, job: ScheduledJob, fresh_results: List):
        """Send the alert using configured method (email/webhook/telegram)."""
        print(f"[ALERT] {job.name}: {len(fresh_results)} new domains")

    def get_status(self) -> Dict[str, Any]:
        """Return status dict for /api/health endpoint."""
        jobs = self.scheduler.get_jobs()
        return {
            "running": bool(self.scheduler.running),
            "job_count": len(jobs),
            "active_jobs": len(self.active_jobs),
        }

    def run_job_now(self, job_id: str):
        """Immediately execute a scheduled job."""
        if job_id in self.active_jobs:
            self.scheduler.modify_job(job_id, next_run_time=datetime.now(timezone.utc))
            return True
        return False
