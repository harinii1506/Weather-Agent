from __future__ import annotations

from typing import Any

import requests

from weather_email_agent.src.config import settings

AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
AIR_VARS = ["us_aqi", "european_aqi", "pm2_5", "pm10", "carbon_monoxide", "nitrogen_dioxide", "ozone", "sulphur_dioxide"]


def aqi_category(value: float | int | None) -> str:
    if value is None: return "Unavailable"
    if value <= 50: return "Good"
    if value <= 100: return "Moderate"
    if value <= 150: return "Unhealthy for sensitive groups"
    if value <= 200: return "Unhealthy"
    if value <= 300: return "Very unhealthy"
    if value <= 500: return "Hazardous"
    return "Beyond US AQI scale"


class AirQualityService:
    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def fetch(self, location: dict[str, Any]) -> dict[str, Any]:
        response = self.session.get(AIR_QUALITY_URL, params={"latitude": location["latitude"], "longitude": location["longitude"], "current": ",".join(AIR_VARS), "hourly": ",".join(AIR_VARS), "forecast_hours": 24, "timezone": location["timezone"]}, timeout=settings.request_timeout)
        response.raise_for_status()
        return self.parse(response.json())

    @staticmethod
    def parse(payload: dict[str, Any] | None) -> dict[str, Any]:
        if not payload:
            return {"available": False, "current": {key: None for key in AIR_VARS}, "hourly": []}
        current_block = payload.get("current") or {}
        current = {key: current_block.get(key) for key in AIR_VARS}
        hourly_block = payload.get("hourly") or {}
        hourly = []
        for idx, time in enumerate(hourly_block.get("time", [])):
            hourly.append({"time": time, **{key: (hourly_block.get(key) or [])[idx] if len(hourly_block.get(key) or []) > idx else None for key in AIR_VARS}})
        return {"available": any(value is not None for value in current.values()), "current": current, "hourly": hourly}