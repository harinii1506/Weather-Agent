from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from weather_email_agent.src.services.ai_service import AIService, GroqAnalysisError, WeatherAnalysis
from weather_email_agent.src.services.air_quality_service import AIR_VARS, AirQualityService, aqi_category
from weather_email_agent.src.services.location_service import LocationService
from weather_email_agent.src.services.recommendation_service import best_time_windows, build_fallback_analysis, evaluate_hour
from weather_email_agent.src.services.report_service import ReportService
from weather_email_agent.src.services.weather_service import CURRENT_VARS, DAILY_VARS, HOURLY_VARS, WeatherService
from weather_email_agent.src.utils.validators import validate_coordinates
from weather_email_agent.src.utils.weather_codes import compass_direction, describe_weather_code


class FakeResponse:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data


def test_location_geocoding_multiple_matches_and_manual_precision(monkeypatch):
    session = Mock()
    session.get.return_value = FakeResponse({"results": [{"name": "Alpha", "country": "A", "admin1": "R", "latitude": 1.123456789, "longitude": 2.987654321, "timezone": "UTC"}, {"name": "Alpha", "latitude": 3, "longitude": 4, "timezone": "UTC"}]})
    service = LocationService(session)
    results = service.search("Alpha")
    assert len(results) == 2 and results[0]["admin1"] == "R"
    manual = service.manual_coordinates(1.123456789, 2.987654321)
    assert manual["latitude"] == 1.123456789 and manual["longitude"] == 2.987654321


@pytest.mark.parametrize("lat,lon", [(91, 0), (0, 181)])
def test_coordinate_validation(lat, lon):
    with pytest.raises(ValueError): validate_coordinates(lat, lon)


def test_weather_parser_current_daily_and_next_12_from_now(location):
    times = [f"2026-01-01T{hour:02d}:00" for hour in range(24)]
    payload = {"current": {"time": "2026-01-01T10:30", "temperature_2m": 12, "weather_code": 0}, "daily": {key: [1] for key in DAILY_VARS}, "hourly": {"time": times, **{key: list(range(24)) for key in HOURLY_VARS}}}
    result = WeatherService.parse(payload, location, datetime.fromisoformat("2026-01-01T10:30+00:00"))
    assert result["current"]["temperature_2m"] == 12
    assert result["daily"]["temperature_2m_max"] == 1
    assert len(result["hourly"]) == 12
    assert result["hourly"][0]["time"].startswith("2026-01-01T11:00")
    assert result["hourly"][0]["weather_description"]


def test_weather_missing_fields_and_code_mapping(location):
    result = WeatherService.parse({"current": {}, "daily": {}, "hourly": {"time": [f"2026-01-01T{h:02d}:00" for h in range(24)]}}, location, datetime.fromisoformat("2026-01-01T00:00+00:00"))
    assert result["current"]["temperature_2m"] is None
    assert describe_weather_code(95) == "Thunderstorm"
    assert describe_weather_code(999).startswith("Unknown")
    assert compass_direction(90) == "E"


def test_air_quality_parse_categories_and_missing():
    parsed = AirQualityService.parse({"current": {"us_aqi": 68, "pm2_5": 15.5, "pm10": 17.7}, "hourly": {"time": ["t"], "us_aqi": [68]}})
    assert parsed["current"]["pm2_5"] == 15.5 and parsed["hourly"][0]["us_aqi"] == 68
    assert aqi_category(68) == "Moderate" and aqi_category(450) == "Hazardous"
    assert not AirQualityService.parse(None)["available"]
    assert all(key in AIR_VARS for key in parsed["current"])


def test_ai_validates_schema_and_retries_invalid_json(weather_data):
    valid = '{"weather_summary":"Clear","outdoor_suitability":{"rating":"Good","explanation":"Fair conditions"},"travel_guidance":{"summary":"Good","umbrella":"No","car":"Care","bike":"Care","recommended_mode":"Walk","clothing":"Light","health":"Water","best_time_to_go_out":"Noon"},"precautions":[],"additional_notes":[]}'
    invalid = '{"weather_summary":"Clear","outdoor_suitability":{"rating":"Good","explanation":"Fair conditions"},"travel_guidance":{"summary":"Good","umbrella":"No","car":"Care","bike":"Care","recommended_mode":"Walk","clothing":"Light","health":"Water","best_time_to_go_out":[{"start":"noon"}]},"precautions":[],"additional_notes":[]}'
    message = SimpleNamespace(content=valid)
    choice = SimpleNamespace(message=message)
    completion = SimpleNamespace(choices=[choice])
    client = Mock()
    client.chat.completions.create.side_effect = [SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=invalid))]), completion]
    service = AIService(api_key="x", model="mock-model", client=client, retries=1)
    parsed = service.analyze(weather_data)
    assert parsed["weather_summary"] == "Clear"
    assert client.chat.completions.create.call_count == 2
    assert client.chat.completions.create.call_args_list[0].kwargs["response_format"]["type"] == "json_schema"
    retry_messages = client.chat.completions.create.call_args_list[1].kwargs["messages"]
    assert retry_messages[-2]["role"] == "assistant"
    assert "best_time_to_go_out" in retry_messages[-2]["content"]
    assert "travel_guidance.best_time_to_go_out" in retry_messages[-1]["content"]


def test_strict_groq_schema_disallows_extra_fields_and_requires_all_fields():
    schema = AIService._structured_schema()
    assert set(schema["required"]) == set(schema["properties"])
    assert schema["additionalProperties"] is False
    for model in schema["$defs"].values():
        assert model["additionalProperties"] is False
        assert set(model["required"]) == set(model["properties"])
    assert "precautions" in WeatherAnalysis.model_fields


def test_ai_invalid_output_fails(weather_data):
    client = Mock()
    client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])
    with pytest.raises(GroqAnalysisError, match="failed schema validation") as error:
        AIService(client=client, retries=0).analyze(weather_data)
    assert "weather_summary" in str(error.value)
    assert "Field required" in str(error.value)


def test_recommendations_rain_uv_air_and_best_time(weather_data):
    row = dict(weather_data["hourly"][0], precipitation_probability=90, precipitation=2, uv_index=9)
    okay, reasons = evaluate_hour(row, "walking")
    assert not okay and "rain likely" in reasons and "high UV exposure" in reasons
    weather_data["hourly"][4]["weather_code"] = 95
    weather_data["air_quality"]["current"]["us_aqi"] = 160
    windows = best_time_windows(weather_data)
    assert all("start" in window and "end" in window for window in windows)
    assert windows == []  # Elevated current AQI suppresses all automated outdoor windows.
    weather_data["air_quality"]["current"]["us_aqi"] = 35
    windows = best_time_windows(weather_data)
    assert len(windows) == 2 and windows[0]["start"].startswith("2026-01-01T00")


def test_report_html_plain_text_and_escaping(weather_data):
    weather_data["location"]["name"] = "<Place> & Test"
    analysis = {"weather_summary": "Clear","outdoor_suitability":{"rating":"Good","explanation":"Fair"},"travel_guidance":{"summary":"Fine","umbrella":"No","car":"Care","bike":"Care","recommended_mode":"Walk","clothing":"Light","health":"Water","best_time_to_go_out":"Noon"},"precautions":["Take care"],"additional_notes":[]}
    fake_ai = Mock(model="mock", analyze=Mock(return_value=analysis))
    report = ReportService(fake_ai).create(weather_data)
    assert "&lt;Place&gt; &amp; Test" in report["html"]
    assert "CURRENT CONDITIONS" in report["text"] and "Next 12 Hours" in report["html"]
    assert "Unavailable" in report["html"] or "US AQI" in report["html"]


def test_report_uses_explicit_non_ai_fallback_on_groq_failure(weather_data):
    ai = Mock(model="mock-model", analyze=Mock(side_effect=GroqAnalysisError("validation issue")))
    report = ReportService(ai).create(weather_data)
    assert "NON-AI FALLBACK" in report["html"]
    assert "non-AI fallback" in report["text"]
    assert "Mainly clear" in report["text"]
    assert "Guidance source: NON-AI FALLBACK" in report["text"]


def test_fallback_does_not_invent_missing_air_quality(weather_data):
    weather_data["air_quality"] = {"available": False, "current": {}, "hourly": []}
    fallback = build_fallback_analysis(weather_data)
    assert "unavailable" in fallback["travel_guidance"]["health"].lower()
    assert any("no pollutant values" in note.lower() for note in fallback["additional_notes"])
    assert isinstance(fallback["travel_guidance"]["best_time_to_go_out"], str)