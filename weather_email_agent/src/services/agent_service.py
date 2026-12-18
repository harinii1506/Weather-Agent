from __future__ import annotations

from typing import Any

from weather_email_agent.src.database.db_manager import Database, db
from weather_email_agent.src.services.ai_service import AIService
from weather_email_agent.src.services.air_quality_service import AirQualityService
from weather_email_agent.src.services.email_service import EmailService
from weather_email_agent.src.services.report_service import ReportService
from weather_email_agent.src.services.weather_service import WeatherService
from weather_email_agent.src.utils.logger import get_logger
from weather_email_agent.src.utils.security import get_gmail_password, redact_secrets

logger = get_logger()


class WeatherAgent:
    def __init__(self, database: Database | None = None, weather_service: Any = None, air_service: Any = None, report_service: Any = None, email_service: Any = None):
        self.database = database or db
        self.weather_service = weather_service or WeatherService()
        self.air_service = air_service or AirQualityService()
        self.report_service = report_service or ReportService(AIService())
        self.email_service = email_service or EmailService()

    def collect(self, location: dict[str, Any]) -> dict[str, Any]:
        weather = self.weather_service.fetch(location)
        try:
            air = self.air_service.fetch(location)
        except Exception as exc:
            # Air quality is independent and explicitly unavailable if its endpoint fails.
            logger.warning("Air-quality request failed: %s", type(exc).__name__)
            air = {"available": False, "current": {}, "hourly": []}
        weather["air_quality"] = air
        return weather

    def send_report(self, location: dict[str, Any], sender: str, recipient: str, job_id: str | None = None, password: str | None = None) -> dict[str, str]:
        try:
            weather = self.collect(location)
            report = self.report_service.create(weather)
            credential = password if password is not None else get_gmail_password(sender)
            if not credential:
                raise RuntimeError("No Gmail App Password is saved in Windows Credential Manager for the configured sender.")
            self.email_service.send(sender, recipient, credential, report["subject"], report["text"], report["html"])
            self.database.record_delivery(recipient, location["name"], "accepted", "SMTP accepted the message.", job_id)
            logger.info("SMTP accepted delivery to %s for %s", recipient, location["name"])
            return report
        except Exception as exc:
            safe_message = redact_secrets(str(exc), password or "", get_gmail_password(sender) or "")
            self.database.record_delivery(recipient, location.get("name", "Unknown"), "failed", f"{type(exc).__name__}: {safe_message}", job_id)
            self.database.record_error("delivery", f"{type(exc).__name__}: {safe_message}", job_id)
            logger.error("Delivery failed (%s): %s", type(exc).__name__, safe_message)
            raise
