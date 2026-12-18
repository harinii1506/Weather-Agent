from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.engine import URL

from weather_email_agent.src.config import settings
from weather_email_agent.src.database.db_manager import Database, db
from weather_email_agent.src.scheduler.job_store import JobStore
from weather_email_agent.src.utils.validators import localize_wall_time, validate_timezone


def execute_scheduled_job(job_id: str) -> None:
    """Stable importable APScheduler callback; arguments contain only a job identifier."""
    from weather_email_agent.src.services.agent_service import WeatherAgent
    from weather_email_agent.src.database.db_manager import db as default_db
    store = JobStore(default_db)
    metadata = store.get(job_id)
    location = default_db.get_location(metadata["location_id"])
    try:
        WeatherAgent(default_db).send_report(location, metadata["sender"], metadata["recipient"], job_id=job_id)
    finally:
        if metadata["schedule_type"] == "once":
            store.deactivate(job_id)


class JobManager:
    def __init__(self, database: Database | None = None, scheduler: BackgroundScheduler | None = None):
        self.database = database or db
        self.store = JobStore(self.database)
        db_path = Path(self.database.path).resolve()
        url = URL.create("sqlite", database=str(db_path))
        self.scheduler = scheduler or BackgroundScheduler(jobstores={"default": SQLAlchemyJobStore(url=url)}, job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 1800}, timezone="UTC")

    def start(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()
        # DB metadata and APScheduler share persistence; exclude metadata-only orphan rows.
        for record in self.store.list_active():
            if self.scheduler.get_job(record["job_id"]) is None:
                self.store.deactivate(record["job_id"])
        self.refresh_next_times()

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=True)

    def schedule_once(self, location_id: int, sender: str, recipient: str, run_at: datetime, timezone: str) -> str:
        validate_timezone(timezone)
        due = run_at if run_at.tzinfo else localize_wall_time(run_at, timezone)
        if due <= datetime.now(due.tzinfo):
            raise ValueError("The scheduled time must be in the future.")
        return self._add("once", location_id, sender, recipient, due, timezone)

    def schedule_daily(self, location_id: int, sender: str, recipient: str, run_time: str, timezone: str) -> str:
        validate_timezone(timezone)
        hour_text, minute_text = run_time.split(":", maxsplit=1)
        hour, minute = int(hour_text), int(minute_text)
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("Daily time must use HH:MM in 24-hour format.")
        now = datetime.now(ZoneInfo(timezone))
        first = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if first <= now:
            from datetime import timedelta
            first += timedelta(days=1)
        return self._add("daily", location_id, sender, recipient, first, timezone, (hour, minute))

    def _add(self, kind: str, location_id: int, sender: str, recipient: str, due: datetime, timezone: str, daily_time: tuple[int, int] | None = None) -> str:
        job_id = f"weather-{uuid.uuid4().hex[:12]}"
        record = {"job_id": job_id, "location_id": location_id, "sender": sender, "recipient": recipient, "schedule_type": kind, "scheduled_time": due.isoformat(), "timezone": timezone, "next_execution": due.isoformat()}
        self.store.create(record)
        try:
            if kind == "once":
                self.scheduler.add_job(execute_scheduled_job, "date", run_date=due, args=[job_id], id=job_id, replace_existing=False, misfire_grace_time=1800)
            else:
                assert daily_time is not None
                self.scheduler.add_job(execute_scheduled_job, "cron", hour=daily_time[0], minute=daily_time[1], timezone=timezone, args=[job_id], id=job_id, replace_existing=False, misfire_grace_time=1800, coalesce=True, max_instances=1)
        except Exception:
            self.store.deactivate(job_id)
            raise
        return job_id

    def list_jobs(self) -> list[dict[str, Any]]:
        self.refresh_next_times()
        return self.store.list_active()

    def cancel(self, job_id: str) -> bool:
        existing = self.scheduler.get_job(job_id)
        if existing is None:
            return False
        self.scheduler.remove_job(job_id)
        self.store.deactivate(job_id)
        return True

    def refresh_next_times(self) -> None:
        for job in self.scheduler.get_jobs():
            self.store.update_next(job.id, job.next_run_time.isoformat() if job.next_run_time else None)