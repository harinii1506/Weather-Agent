from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape

from weather_email_agent.src.config import settings
from weather_email_agent.src.services.air_quality_service import aqi_category
from weather_email_agent.src.services.ai_service import AIService, GroqAnalysisError
from weather_email_agent.src.services.recommendation_service import build_data_guidance, build_fallback_analysis
from weather_email_agent.src.utils.logger import get_logger
from weather_email_agent.src.utils.security import redact_secrets
from weather_email_agent.src.utils.weather_codes import compass_direction, describe_weather_code

TEMPLATE_DIR = settings.database_path.parent.parent / "weather_email_agent" / "src" / "templates"
logger = get_logger(__name__)


def _fmt(value: Any, unit: str = "", digits: int = 1) -> str:
    if value is None: return "Unavailable"
    if isinstance(value, (int, float)): return f"{value:.{digits}f}{unit}"
    return f"{value}{unit}"


def _local(value: str | None, timezone: str, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if not value: return "Unavailable"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None: dt = dt.replace(tzinfo=ZoneInfo(timezone))
    return dt.astimezone(ZoneInfo(timezone)).strftime(fmt)


class ReportService:
    def __init__(self, ai_service: AIService | None = None):
        self.ai = ai_service or AIService()
        self.environment = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "xml"]))

    def create(self, weather: dict[str, Any]) -> dict[str, str]:
        weather["air_quality"] = weather.get("air_quality") or {"available": False, "current": {}, "hourly": []}
        deterministic = build_data_guidance(weather)
        try:
            analysis = self.ai.analyze(weather)
            analysis_source = "AI-generated"
            model_label = self.ai.model
            fallback_notice = ""
        except Exception as exc:
            analysis = build_fallback_analysis(weather)
            analysis_source = "NON-AI FALLBACK"
            model_label = f"Not used; fallback after {type(exc).__name__}"
            fallback_notice = "Groq analysis was unavailable or failed schema validation. Guidance uses deterministic rules and verified Open-Meteo data; this is a non-AI fallback."
            detail = redact_secrets(str(exc), settings.groq_api_key) if isinstance(exc, GroqAnalysisError) else type(exc).__name__
            logger.warning("Groq analysis failed; generated non-AI fallback (%s): %s", type(exc).__name__, detail)
        # The deterministic engine remains the authority for candidate hours.
        if not deterministic["best_time_to_go_out"]:
            analysis["travel_guidance"]["best_time_to_go_out"] = "No suitable time window was identified in the retrieved forecast hours."
        location, current, daily = weather["location"], weather["current"], weather["daily"]
        air = weather["air_quality"].get("current", {})
        aqi = air.get("us_aqi")
        direction = compass_direction(current.get("wind_direction_10m"))
        pressure_key = "Surface pressure"
        if current.get("surface_pressure") is None: pressure_key = "Surface pressure (hPa)"
        current_rows = [
            ("Condition", current.get("weather_description") or describe_weather_code(current.get("weather_code"))),
            ("Temperature", f"{_fmt(current.get('temperature_2m'), ' °C')} (feels like {_fmt(current.get('apparent_temperature'), ' °C')})"),
            ("Humidity", _fmt(current.get("relative_humidity_2m"), "%", 0)),
            ("Rain now", _fmt(current.get("precipitation"), " mm")),
            ("Cloud cover", _fmt(current.get("cloud_cover"), "%", 0)),
            ("Wind", f"{_fmt(current.get('wind_speed_10m'), ' km/h')} {direction}, gusts {_fmt(current.get('wind_gusts_10m'), ' km/h')}"),
            (pressure_key, _fmt(current.get("surface_pressure"), " hPa")),
            ("Air quality", f"US AQI {_fmt(aqi, '', 0)} ({aqi_category(aqi)}), PM2.5 {_fmt(air.get('pm2_5'))} µg/m³, PM10 {_fmt(air.get('pm10'))} µg/m³" if weather["air_quality"].get("available") else "Unavailable"),
        ]
        daily_rows = [("Outlook", daily.get("weather_description") or describe_weather_code(daily.get("weather_code"))),
            ("High / Low", f"{_fmt(daily.get('temperature_2m_max'), ' °C')} / {_fmt(daily.get('temperature_2m_min'), ' °C')}"),
            ("Rain chance (maximum) / total", f"{_fmt(daily.get('precipitation_probability_max'), '%', 0)} / {_fmt(daily.get('precipitation_sum'), ' mm')}"),
            ("UV index (maximum)", _fmt(daily.get("uv_index_max"))),
            ("Maximum wind", f"{_fmt(daily.get('wind_speed_10m_max'), ' km/h')}, gusts {_fmt(daily.get('wind_gusts_10m_max'), ' km/h')}"),
            ("Sunrise / Sunset", f"{_local(daily.get('sunrise'), weather['timezone'], '%H:%M')} / {_local(daily.get('sunset'), weather['timezone'], '%H:%M')}"),
        ]
        hourly_rows = []
        for row in weather.get("hourly", [])[:12]:
            visibility = row.get("visibility")
            hourly_rows.append({"time": _local(row.get("time"), weather["timezone"], "%H:%M"), "condition": row.get("weather_description") or describe_weather_code(row.get("weather_code")), "temp": _fmt(row.get("temperature_2m"), " °C"), "rain_chance": _fmt(row.get("precipitation_probability"), "%", 0), "rain": _fmt(row.get("precipitation"), " mm"), "wind": f"{_fmt(row.get('wind_speed_10m'), ' km/h')} {compass_direction(row.get('wind_direction_10m'))}", "visibility": _fmt(float(visibility) / 1000, " km") if visibility is not None else "Unavailable"})
        guidance = analysis["travel_guidance"]
        candidates = deterministic["best_time_to_go_out"]
        if candidates:
            best = "; ".join(f"{_local(w['start'], weather['timezone'], '%H:%M')}–{_local(w['end'], weather['timezone'], '%H:%M')}" for w in candidates)
            guidance["best_time_to_go_out"] = f"{best} (automated forecast recommendation; not an official safety assessment)."
        context = {"location_label": ", ".join(part for part in [location.get("name"), location.get("admin1"), location.get("country")] if part), "latitude": location["latitude"], "longitude": location["longitude"], "timezone": weather["timezone"], "observed": _local(weather.get("observed_at"), weather["timezone"]), "generated": _local(datetime.now(ZoneInfo(weather["timezone"])).isoformat(), weather["timezone"], "%Y-%m-%d %H:%M:%S %Z"), "current_rows": current_rows, "daily_rows": daily_rows, "hourly_rows": hourly_rows, "summary": analysis["weather_summary"], "outdoor": analysis["outdoor_suitability"], "guidance": guidance, "precautions": analysis.get("precautions", []), "additional_notes": analysis.get("additional_notes", []), "analysis_source": analysis_source, "fallback_notice": fallback_notice, "model": model_label}
        return {"html": self.environment.get_template("weather_email.html").render(**context), "text": self.environment.get_template("weather_email.txt").render(**context), "subject": f"Weather Briefing — {context['location_label']}"}