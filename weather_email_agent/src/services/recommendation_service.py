from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from weather_email_agent.src.services.air_quality_service import aqi_category
from weather_email_agent.src.utils.weather_codes import describe_weather_code

THRESHOLDS = {
    "rain_probability": 40, "rain_mm": 0.3, "wind_kmh": 30, "gust_kmh": 45,
    "uv": 7, "visibility_km": 1.0, "cold_c": 0, "heat_c": 35,
    "aqi_sensitive": 101, "aqi_high": 151,
}
THUNDER_CODES = {95, 96, 99}


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def evaluate_hour(row: dict[str, Any], activity: str = "outdoor") -> tuple[bool, list[str]]:
    reasons = []
    temp = _number(row.get("apparent_temperature", row.get("temperature_2m")), 20)
    rain_chance = _number(row.get("precipitation_probability"))
    rain = _number(row.get("precipitation"))
    wind = _number(row.get("wind_speed_10m"))
    gust = _number(row.get("wind_gusts_10m"))
    uv = _number(row.get("uv_index"))
    visibility = row.get("visibility")
    visibility_km = _number(visibility) / 1000 if visibility is not None else 10
    code = int(_number(row.get("weather_code"), -1))
    max_wind = 25 if activity in {"cycling", "bike", "exercise"} else 40
    if code in THUNDER_CODES: reasons.append("thunderstorm forecast")
    if rain_chance >= THRESHOLDS["rain_probability"] or rain >= THRESHOLDS["rain_mm"]: reasons.append("rain likely")
    if wind >= max_wind or gust >= THRESHOLDS["gust_kmh"]: reasons.append("strong wind or gusts")
    if visibility_km < THRESHOLDS["visibility_km"]: reasons.append("reduced visibility")
    if temp < THRESHOLDS["cold_c"] or temp >= THRESHOLDS["heat_c"]: reasons.append("temperature extreme")
    if uv >= THRESHOLDS["uv"] and activity in {"exercise", "cycling", "walking"}: reasons.append("high UV exposure")
    return not reasons, reasons


def best_time_windows(weather: dict[str, Any], activity: str = "outdoor") -> list[dict[str, Any]]:
    """Return contiguous suitable forecast windows strictly within retrieved hours."""
    air = weather.get("air_quality", {}).get("current", {})
    aqi = air.get("us_aqi")
    hourly = weather.get("hourly", [])
    windows: list[dict[str, Any]] = []
    start = end = None
    for row in hourly:
        suitable, reasons = evaluate_hour(row, activity)
        if aqi is not None and _number(aqi) >= THRESHOLDS["aqi_high"]:
            suitable, reasons = False, reasons + ["poor current air quality"]
        stamp = datetime.fromisoformat(row["time"])
        if suitable:
            if start is None:
                start = stamp
            end = stamp
        elif start is not None:
            windows.append({"start": start.isoformat(), "end": end.isoformat(), "activity": activity, "basis": "Automated forecast screening; not an official safety assessment."})
            start = end = None
    if start is not None:
        windows.append({"start": start.isoformat(), "end": end.isoformat(), "activity": activity, "basis": "Automated forecast screening; not an official safety assessment."})
    return windows


def outdoor_assessment(weather: dict[str, Any]) -> dict[str, str]:
    current = weather.get("current", {})
    air = weather.get("air_quality", {}).get("current", {})
    aqi = air.get("us_aqi")
    concerns = []
    if _number(current.get("apparent_temperature"), 20) >= 35: concerns.append("feels-like heat is high")
    if _number(current.get("wind_gusts_10m")) >= THRESHOLDS["gust_kmh"]: concerns.append("strong gusts")
    if _number(current.get("visibility"), 10000) < 1000: concerns.append("poor visibility")
    if int(_number(current.get("weather_code"), -1)) in THUNDER_CODES: concerns.append("thunderstorm conditions")
    if aqi is not None and _number(aqi) >= THRESHOLDS["aqi_sensitive"]: concerns.append("elevated AQI")
    if concerns:
        return {"rating": "Use caution", "explanation": "Automated screening noted " + ", ".join(concerns) + ". Conditions can change; this is not an official safety assessment."}
    return {"rating": "Generally favorable", "explanation": "No configured major current-condition screening flags were found. Check the hourly forecast and local conditions before leaving; this is not an official safety assessment."}


def build_data_guidance(weather: dict[str, Any]) -> dict[str, Any]:
    current, daily = weather.get("current", {}), weather.get("daily", {})
    air = weather.get("air_quality", {}).get("current", {})
    activities = ("outdoor", "walking", "cycling", "bike", "car", "exercise")
    activity_windows = {activity: best_time_windows(weather, activity) for activity in activities}
    guidance = {"umbrella": "Carry an umbrella" if _number(daily.get("precipitation_probability_max")) >= 40 or _number(daily.get("precipitation_sum")) >= 1 else "Umbrella may not be needed based on the retrieved forecast.",
        "clothing": "Dress for the reported temperature and apparent temperature; use sun protection if UV is high.",
        "health": "Drink water in warm conditions and limit prolonged exposure during high UV or elevated AQI; follow local public-health guidance.",
        "car": "Allow extra care if rain, poor visibility, or strong gusts are forecast; check current road conditions.",
        "bike": "Bike conditions are less favorable during rain, thunderstorms, low visibility, or strong gusts; use protective gear.",
        "recommended_mode": "No transport mode can be guaranteed safe; compare current road, transit, and forecast conditions.",
        "best_time_to_go_out": activity_windows["outdoor"],
        "activity_windows": activity_windows,
        "outdoor_suitability": outdoor_assessment(weather),
        "precautions": []}
    if _number(daily.get("uv_index_max")) >= 6: guidance["precautions"].append("Use shade, protective clothing, and sunscreen during stronger UV hours.")
    if _number(daily.get("wind_gusts_10m_max")) >= 45: guidance["precautions"].append("Be cautious around exposed areas during strong forecast gusts.")
    if _number(daily.get("precipitation_probability_max")) >= 40: guidance["precautions"].append("Rain is possible; carry rain protection and allow extra travel time.")
    if air.get("us_aqi") is not None and _number(air["us_aqi"]) >= THRESHOLDS["aqi_sensitive"]: guidance["precautions"].append("AQI is elevated; consider reducing prolonged strenuous outdoor activity.")
    if _number(current.get("apparent_temperature"), 20) >= 32: guidance["precautions"].append("Take water breaks in the warm-feeling conditions.")
    return guidance


def build_fallback_analysis(weather: dict[str, Any]) -> dict[str, Any]:
    """Create validated report sections from source readings and deterministic rules only."""
    current = weather.get("current", {})
    daily = weather.get("daily", {})
    air = weather.get("air_quality", {}).get("current", {})
    screening = build_data_guidance(weather)
    observed = current.get("weather_description") or describe_weather_code(current.get("weather_code"))
    outlook = daily.get("weather_description") or describe_weather_code(daily.get("weather_code"))

    apparent = current.get("apparent_temperature")
    clothing = "Use adjustable layers suited to the reported temperature and apparent temperature."
    if apparent is not None:
        feels_like = _number(apparent)
        if feels_like < 5:
            clothing = "Wear warm layers suitable for the reported cold-feeling conditions."
        elif feels_like < 15:
            clothing = "A light jacket or warm layer may be comfortable for the reported conditions."
        elif feels_like >= 28:
            clothing = "Choose breathable, lightweight clothing suited to the warm-feeling conditions."
    if _number(daily.get("uv_index_max")) >= 6:
        clothing += " Include sun-protective clothing during stronger UV hours."

    health_parts = []
    aqi = air.get("us_aqi")
    if aqi is None:
        health_parts.append("Air-quality-specific advice is unavailable because no current AQI was returned.")
    elif _number(aqi) >= 101:
        health_parts.append(f"Current US AQI category is {aqi_category(aqi)}; consider reducing prolonged strenuous outdoor activity.")
    else:
        health_parts.append(f"Current US AQI category is {aqi_category(aqi)}; use personal judgment and follow local public-health guidance.")
    if _number(daily.get("uv_index_max")) >= 6:
        health_parts.append("Use shade and sun protection during stronger UV hours.")
    if apparent is not None and _number(apparent) >= 28:
        health_parts.append("Take water breaks in warm-feeling conditions.")

    car_concerns = []
    if _number(daily.get("precipitation_probability_max")) >= 40 or _number(daily.get("precipitation_sum")) >= 1:
        car_concerns.append("rain is forecast")
    if current.get("visibility") is not None and _number(current.get("visibility")) < 1000:
        car_concerns.append("current visibility is reduced")
    if _number(daily.get("wind_gusts_10m_max")) >= 45:
        car_concerns.append("strong gusts are forecast")
    car_guidance = ("Allow extra care because " + ", ".join(car_concerns) + "; check road conditions before travel." if car_concerns
                    else "No configured major road-weather flags were identified in the retrieved readings; check live road conditions and drive to conditions.")

    bike_ok = best_time_windows(weather, "bike")
    bike_guidance = ("Avoid assuming bike travel is safe; rain, wind, visibility, heat, UV, and air-quality conditions vary. Use protective equipment and check local conditions."
                     if not bike_ok else "The automated forecast screen found candidate hours, but it is not a safety assessment; check road conditions and use protective equipment.")

    candidates = screening["best_time_to_go_out"]
    if candidates:
        zone = ZoneInfo(weather["timezone"])
        best_time = "; ".join(
            f"{datetime.fromisoformat(item['start']).astimezone(zone).strftime('%H:%M')}–{datetime.fromisoformat(item['end']).astimezone(zone).strftime('%H:%M')}"
            for item in candidates
        ) + " (automated forecast recommendation; not an official safety assessment)."
    else:
        best_time = "No suitable time window was identified in the retrieved forecast hours."

    notes = ["NON-AI FALLBACK: Groq analysis was unavailable or its response did not match the required schema. Guidance below uses deterministic rules and the retrieved Open-Meteo readings."]
    if not weather.get("air_quality", {}).get("available"):
        notes.append("Air-quality readings are unavailable; no pollutant values or AQI have been inferred.")
    return {
        "weather_summary": f"Current observed condition: {observed}. Today's forecast outlook: {outlook}. Quantitative values in this briefing are displayed directly from Open-Meteo.",
        "outdoor_suitability": screening["outdoor_suitability"],
        "travel_guidance": {
            "summary": f"Current observed condition is {observed}; today's forecast outlook is {outlook}. Use the source readings and local conditions when planning travel.",
            "umbrella": screening["umbrella"],
            "car": car_guidance,
            "bike": bike_guidance,
            "recommended_mode": screening["recommended_mode"],
            "clothing": clothing,
            "health": " ".join(health_parts),
            "best_time_to_go_out": best_time,
        },
        "precautions": screening["precautions"],
        "additional_notes": notes,
    }