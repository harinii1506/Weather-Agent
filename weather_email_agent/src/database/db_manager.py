from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from weather_email_agent.src.config import settings


class Database:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or settings.database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS locations (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, country TEXT DEFAULT '', admin1 TEXT DEFAULT '',
                    latitude REAL NOT NULL, longitude REAL NOT NULL, timezone TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'geocoding', created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS email_config (
                    id INTEGER PRIMARY KEY CHECK(id=1), sender TEXT NOT NULL, recipient TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scheduled_jobs (
                    job_id TEXT PRIMARY KEY, location_id INTEGER NOT NULL REFERENCES locations(id),
                    sender TEXT NOT NULL, recipient TEXT NOT NULL, schedule_type TEXT NOT NULL,
                    scheduled_time TEXT NOT NULL, timezone TEXT NOT NULL, created_at TEXT NOT NULL,
                    last_execution TEXT, next_execution TEXT, last_status TEXT, active INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS delivery_history (
                    id INTEGER PRIMARY KEY, job_id TEXT, recipient TEXT NOT NULL, location TEXT NOT NULL,
                    attempted_at TEXT NOT NULL, status TEXT NOT NULL, details TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS error_records (
                    id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, component TEXT NOT NULL,
                    message TEXT NOT NULL, job_id TEXT
                );
            """)

    def set_config(self, key: str, value: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO app_config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def get_config(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as db:
            row = db.execute("SELECT value FROM app_config WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def save_location(self, location: dict[str, Any]) -> int:
        with self.connect() as db:
            cursor = db.execute("INSERT INTO locations(name,country,admin1,latitude,longitude,timezone,source,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (location["name"], location.get("country", ""), location.get("admin1", ""), location["latitude"], location["longitude"], location["timezone"], location.get("source", "geocoding"), utc_now()))
            return int(cursor.lastrowid)

    def get_location(self, location_id: int) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM locations WHERE id=?", (location_id,)).fetchone()
        if not row:
            raise KeyError(f"Location {location_id} not found")
        return dict(row)

    def save_email_config(self, sender: str, recipient: str) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO email_config(id,sender,recipient,updated_at) VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET sender=excluded.sender,recipient=excluded.recipient,updated_at=excluded.updated_at", (sender, recipient, utc_now()))

    def get_email_config(self) -> dict[str, str] | None:
        with self.connect() as db:
            row = db.execute("SELECT sender,recipient FROM email_config WHERE id=1").fetchone()
        return dict(row) if row else None

    def record_delivery(self, recipient: str, location: str, status: str, details: str = "", job_id: str | None = None) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO delivery_history(job_id,recipient,location,attempted_at,status,details) VALUES(?,?,?,?,?,?)", (job_id, recipient, location, utc_now(), status, details[:1000]))
            if job_id:
                db.execute("UPDATE scheduled_jobs SET last_execution=?,last_status=? WHERE job_id=?", (utc_now(), status, job_id))

    def deliveries(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM delivery_history ORDER BY id DESC LIMIT ?", (limit,))]

    def record_error(self, component: str, message: str, job_id: str | None = None) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO error_records(occurred_at,component,message,job_id) VALUES(?,?,?,?)", (utc_now(), component, message[:1000], job_id))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


db = Database()