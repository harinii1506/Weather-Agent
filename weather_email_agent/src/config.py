from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _project_path(name: str, default: Path) -> Path:
    configured = Path(os.getenv(name, str(default)))
    return configured if configured.is_absolute() else ROOT / configured


@dataclass(frozen=True)
class Settings:
    database_path: Path = _project_path("DATABASE_PATH", ROOT / "data" / "weather_agent.sqlite3")
    log_path: Path = _project_path("LOG_PATH", ROOT / "logs" / "weather_agent.log")
    request_timeout: float = float(os.getenv("REQUEST_TIMEOUT", "15"))
    smtp_timeout: float = float(os.getenv("SMTP_TIMEOUT", "20"))
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


settings = Settings()