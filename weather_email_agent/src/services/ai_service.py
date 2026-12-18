from __future__ import annotations

import json
import time
from typing import Any

from groq import Groq
from groq import BadRequestError
from pydantic import BaseModel, ConfigDict, ValidationError

from weather_email_agent.src.config import settings
from weather_email_agent.src.services.recommendation_service import build_data_guidance


class OutdoorSuitability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: str
    explanation: str


class TravelGuidance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    umbrella: str
    car: str
    bike: str
    recommended_mode: str
    clothing: str
    health: str
    best_time_to_go_out: str


class WeatherAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weather_summary: str
    outdoor_suitability: OutdoorSuitability
    travel_guidance: TravelGuidance
    precautions: list[str]
    additional_notes: list[str]


SYSTEM_PROMPT = """You are an evidence-bound weather interpreter. Interpret only the JSON weather and air-quality readings supplied. Never add, alter, calculate, estimate, or infer numerical weather readings, pollutant readings, AQI values, or weather alerts. The application renders all numeric tables; keep interpretive prose qualitative. Clearly distinguish current observations from forecasts and say when fields are unavailable. Do not make medical claims or guarantee travel safety. Respect the provided deterministic outdoor windows. The field travel_guidance.best_time_to_go_out MUST be one string, never a list or object; summarize the supplied candidate windows in that string and do not invent windows. If none exist, say no suitable window was identified in the retrieved forecast. Return only JSON matching the required structure."""


class GroqAnalysisError(RuntimeError):
    """Groq response was unavailable, malformed, or did not match the output contract."""


class AIService:
    def __init__(self, api_key: str | None = None, model: str | None = None, client: Any = None, retries: int = 2):
        self.api_key = api_key if api_key is not None else settings.groq_api_key
        self.model = model or settings.groq_model
        self.client = client or (Groq(api_key=self.api_key) if self.api_key else None)
        self.retries = retries

    @staticmethod
    def _structured_schema() -> dict[str, Any]:
        schema = WeatherAnalysis.model_json_schema()

        def make_strict(node: Any) -> None:
            if not isinstance(node, dict):
                return
            if node.get("type") == "object" or "properties" in node:
                properties = node.get("properties", {})
                node["additionalProperties"] = False
                node["required"] = list(properties)
            for value in node.values():
                if isinstance(value, dict):
                    make_strict(value)
                elif isinstance(value, list):
                    for child in value:
                        make_strict(child)

        make_strict(schema)
        return schema

    def _completion(self, messages: list[dict[str, str]]) -> Any:
        """Prefer Groq strict schema output, falling back to JSON mode if unsupported."""
        try:
            return self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.2,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "weather_analysis", "strict": True, "schema": self._structured_schema()
                }},
            )
        except BadRequestError:
            # Some Groq models/accounts support JSON mode but not JSON-schema mode.
            return self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0.2,
                response_format={"type": "json_object"},
            )

    @staticmethod
    def _validation_feedback(error: ValidationError) -> str:
        issues = [{"field": ".".join(str(part) for part in item["loc"]), "type": item["type"], "message": item["msg"]} for item in error.errors(include_input=False)]
        return "The previous JSON did not satisfy the required schema. Correct only these schema issues and return the complete JSON object. Do not add weather facts or numerical values. Validation issues: " + json.dumps(issues, ensure_ascii=True)

    def analyze(self, weather: dict[str, Any]) -> dict[str, Any]:
        if not self.client:
            raise RuntimeError("GROQ_API_KEY is not configured. Set it in .env.")
        screened = build_data_guidance(weather)
        context = {"readings": weather, "deterministic_screening": screened}
        user_prompt = "Interpret this retrieved dataset and return precisely the required JSON keys and types: weather_summary:string, outdoor_suitability:{rating:string,explanation:string}, travel_guidance:{summary:string,umbrella:string,car:string,bike:string,recommended_mode:string,clothing:string,health:string,best_time_to_go_out:string}, precautions:array of strings, additional_notes:array of strings. best_time_to_go_out MUST be a string, not an array of candidate-window objects. Activity-specific candidate windows are provided for general outdoor activity, walking, cycling, bike travel, car travel, and exercise; summarize the appropriate existing windows in prose. The deterministic windows are authoritative. Do not duplicate numeric observations in prose; the application renders those values directly from the source. Dataset:\n" + json.dumps(context, ensure_ascii=True, default=str)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]
        last_error: Exception | None = None
        validation_feedback: str | None = None
        invalid_response: str | None = None
        for attempt in range(max(self.retries, 0) + 1):
            raw: str | None = None
            try:
                request_messages = list(messages)
                if validation_feedback:
                    if invalid_response:
                        request_messages.append({"role": "assistant", "content": invalid_response})
                    request_messages.append({"role": "user", "content": validation_feedback})
                result = self._completion(request_messages)
                if not result.choices:
                    raise ValueError("Groq returned no completion choices.")
                choice = result.choices[0]
                finish_reason = getattr(choice, "finish_reason", None)
                if finish_reason == "length":
                    raise ValueError("Groq response was truncated (finish_reason=length).")
                if finish_reason == "content_filter":
                    raise ValueError("Groq response was blocked by the model content filter.")
                raw = choice.message.content
                if not raw:
                    raise ValueError("Groq returned an empty response.")
                analysis = WeatherAnalysis.model_validate_json(raw).model_dump()
                return analysis
            except ValidationError as exc:
                last_error = exc
                invalid_response = raw
                validation_feedback = self._validation_feedback(exc)
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                invalid_response = raw
                validation_feedback = f"The previous response was not a complete valid JSON object ({type(exc).__name__}). Return a complete object matching the exact schema."
            except Exception as exc:
                last_error = exc
                # Authentication and request-configuration errors are not recoverable by repetition.
                if type(exc).__name__ in {"AuthenticationError", "PermissionDeniedError", "NotFoundError"}:
                    break
            if attempt < max(self.retries, 0):
                time.sleep(min(2 ** attempt, 4))
        if isinstance(last_error, ValidationError):
            details = json.dumps([{ "field": ".".join(str(part) for part in issue["loc"]), "type": issue["type"], "message": issue["msg"] } for issue in last_error.errors(include_input=False)], ensure_ascii=True)
            raise GroqAnalysisError(f"Groq response failed schema validation after {max(self.retries, 0) + 1} attempt(s): {details}") from last_error
        raise GroqAnalysisError(f"Groq analysis failed after {max(self.retries, 0) + 1} attempt(s): {type(last_error).__name__ if last_error else 'UnknownError'}") from last_error

    def test_connection(self) -> str:
        if not self.client:
            raise RuntimeError("GROQ_API_KEY is not configured.")
        response = self.client.chat.completions.create(model=self.model, messages=[{"role": "user", "content": "Reply with the single word OK."}], max_tokens=8)
        return response.choices[0].message.content or "Connected"