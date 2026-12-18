from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import requests

from weather_email_agent.src.config import settings
from weather_email_agent.src.utils.weather_codes import describe_weather_code

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CURRENT_VARS = ["temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation", "rain", "showers", "weather_code", "cloud_cover", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "surface_pressure", "visibility"]
DAILY_VARS = ["temperature_2m_max", "temperature_2m_min", "sunrise", "sunset", "precipitation_sum", "precipitation_probability_max", "wind_speed_10m_max", "wind_gusts_10m_max", "uv_index_max", "weather_code"]
HOURLY_VARS = ["temperature_2m", "apparent_temperature", "precipitation_probability", "precipitation", "rain", "showers", "weather_code", "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "visibility", "relative_humidity_2m", "uv_index"]


def _at(block: dict[str, Any], key: str, index: int = 0) -> Any:
    values = block.get(key)
    return values[index] if isinstance(values, list) and len(values) > index else None


class WeatherService:
    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def fetch(self, location: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        response = self.session.get(FORECAST_URL, params={"latitude": location["latitude"], "longitude": location["longitude"], "current": ",".join(CURRENT_VARS), "daily": ",".join(DAILY_VARS), "hourly": ",".join(HOURLY_VARS), "forecast_days": 2, "past_days": 0, "timezone": location["timezone"], "temperature_unit": "celsius", "wind_speed_unit": "kmh", "precipitation_unit": "mm"}, timeout=settings.request_timeout)
        response.raise_for_status()
        return self.parse(response.json(), location, now=now)

    @staticmethod
    def parse(payload: dict[str, Any], location: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
        tz = ZoneInfo(location["timezone"])
        current_src = payload.get("current", {})
        current_time = current_src.get("time")
        observed = datetime.fromisoformat(current_time).replace(tzinfo=tz) if current_time else (now or datetime.now(tz)).astimezone(tz)
        current = {key: current_src.get(key) for key in CURRENT_VARS}
        current["weather_description"] = describe_weather_code(current.get("weather_code"))
        daily_src = payload.get("daily", {})
        daily = {key: _at(daily_src, key) for key in DAILY_VARS}
        daily["weather_description"] = describe_weather_code(daily.get("weather_code"))
        hourly_src = payload.get("hourly", {})
        hourly = []
        now_local = (now or datetime.now(tz)).astimezone(tz)
        for index, value in enumerate(hourly_src.get("time", [])):
            hour_time = datetime.fromisoformat(value).replace(tzinfo=tz)
            if hour_time < now_local:
                continue
            row = {key: _at(hourly_src, key, index) for key in HOURLY_VARS}
            row["time"] = hour_time.isoformat()
            row["weather_description"] = describe_weather_code(row.get("weather_code"))
            hourly.append(row)
            if len(hourly) == 12:
                break
        if not hourly:
            raise ValueError("Open-Meteo returned no applicable hourly forecast intervals.")
        return {"location": location, "observed_at": observed.isoformat(), "timezone": location["timezone"], "current": current, "daily": daily, "hourly": hourly, "units": payload.get("current_units", {})}