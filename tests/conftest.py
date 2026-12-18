from __future__ import annotations

import pytest


@pytest.fixture
def location():
    return {"name": "Testville", "country": "Example", "admin1": "Region", "latitude": 10.1, "longitude": 20.2, "timezone": "UTC", "source": "manual"}


@pytest.fixture
def weather_data(location):
    hours = []
    for hour in range(12):
        hours.append({"time": f"2026-01-01T{hour:02d}:00:00+00:00", "temperature_2m": 22.0, "apparent_temperature": 23.0, "precipitation_probability": 10, "precipitation": 0.0, "rain": 0.0, "showers": 0.0, "weather_code": 1, "wind_speed_10m": 10.0, "wind_direction_10m": 45, "wind_gusts_10m": 15.0, "visibility": 10000, "relative_humidity_2m": 50, "uv_index": 3, "weather_description": "Mainly clear"})
    return {"location": location, "observed_at": "2026-01-01T00:00:00+00:00", "timezone": "UTC", "current": {"temperature_2m": 22, "apparent_temperature": 23, "relative_humidity_2m": 50, "precipitation": 0, "rain": 0, "showers": 0, "weather_code": 1, "weather_description": "Mainly clear", "cloud_cover": 20, "wind_speed_10m": 10, "wind_direction_10m": 45, "wind_gusts_10m": 15, "surface_pressure": 1000, "visibility": 10000}, "daily": {"temperature_2m_max": 25, "temperature_2m_min": 18, "sunrise": "2026-01-01T06:00", "sunset": "2026-01-01T18:00", "precipitation_sum": 0, "precipitation_probability_max": 10, "wind_speed_10m_max": 15, "wind_gusts_10m_max": 20, "uv_index_max": 4, "weather_code": 1, "weather_description": "Mainly clear"}, "hourly": hours, "air_quality": {"available": True, "current": {"us_aqi": 35, "european_aqi": 20, "pm2_5": 5.2, "pm10": 10.0, "carbon_monoxide": None, "nitrogen_dioxide": None, "ozone": None, "sulphur_dioxide": None}, "hourly": []}}