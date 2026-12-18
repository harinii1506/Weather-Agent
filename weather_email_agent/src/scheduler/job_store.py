from __future__ import annotations

from typing import Any

from weather_email_agent.src.database.db_manager import Database, db, utc_now


class JobStore:
    def __init__(self, database: Database | None = None):
        self.database = database or db

    def create(self, job: dict[str, Any]) -> None:
        with self.database.connect() as conn:
            conn.execute("INSERT INTO scheduled_jobs(job_id,location_id,sender,recipient,schedule_type,scheduled_time,timezone,created_at,next_execution,active) VALUES(?,?,?,?,?,?,?,?,?,1)",
                (job["job_id"], job["location_id"], job["sender"], job["recipient"], job["schedule_type"], job["scheduled_time"], job["timezone"], utc_now(), job.get("next_execution")))

    def update_next(self, job_id: str, next_execution: str | None) -> None:
        with self.database.connect() as conn:
            conn.execute("UPDATE scheduled_jobs SET next_execution=? WHERE job_id=?", (next_execution, job_id))

    def deactivate(self, job_id: str) -> None:
        with self.database.connect() as conn:
            conn.execute("UPDATE scheduled_jobs SET active=0,next_execution=NULL WHERE job_id=?", (job_id,))

    def list_active(self) -> list[dict[str, Any]]:
        with self.database.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM scheduled_jobs WHERE active=1 ORDER BY created_at DESC")]

    def get(self, job_id: str) -> dict[str, Any]:
        with self.database.connect() as conn:
            row = conn.execute("SELECT * FROM scheduled_jobs WHERE job_id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError(f"Scheduled job {job_id} not found")
        return dict(row)