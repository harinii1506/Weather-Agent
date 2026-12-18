from __future__ import annotations

from typing import Any

import requests
from timezonefinder import TimezoneFinder

from weather_email_agent.src.config import settings
from weather_email_agent.src.utils.validators import validate_coordinates

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


class LocationService:
    def __init__(self, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def search(self, query: str, count: int = 10) -> list[dict[str, Any]]:
        response = self.session.get(GEOCODING_URL, params={"name": query.strip(), "count": count, "language": "en", "format": "json"}, timeout=settings.request_timeout)
        response.raise_for_status()
        results = []
        for item in response.json().get("results", []):
            if item.get("latitude") is None or item.get("longitude") is None:
                continue
            lat, lon = float(item["latitude"]), float(item["longitude"])
            results.append({"name": item.get("name", "Unknown"), "country": item.get("country", ""), "admin1": item.get("admin1", ""), "latitude": lat, "longitude": lon, "timezone": item.get("timezone") or self.timezone_for(lat, lon), "source": "geocoding"})
        return results

    @staticmethod
    def timezone_for(latitude: float, longitude: float) -> str:
        validate_coordinates(latitude, longitude)
        timezone = TimezoneFinder().timezone_at(lat=latitude, lng=longitude)
        if not timezone:
            raise ValueError("Could not determine a timezone for those coordinates.")
        return timezone

    def manual_coordinates(self, latitude: float, longitude: float) -> dict[str, Any]:
        latitude, longitude = validate_coordinates(latitude, longitude)
        return {"name": f"Coordinates ({latitude:.6f}, {longitude:.6f})", "country": "", "admin1": "", "latitude": latitude, "longitude": longitude, "timezone": self.timezone_for(latitude, longitude), "source": "manual"}