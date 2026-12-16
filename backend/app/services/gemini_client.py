from __future__ import annotations

import os
from typing import Protocol

import httpx2
from fastapi import Depends
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services.exceptions import (
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiServiceError,
    GeminiTimeoutError,
)


class GeminiClientProtocol(Protocol):
    """Abstraction over the Google Gemini SDK for structured JSON generation."""

    def generate_structured_interpretation(
        self,
        *,
        system_instruction: str,
        user_payload: str,
        response_schema: type[BaseModel],
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        """Return raw JSON text matching response_schema or raise a controlled Gemini error."""


class GoogleGeminiClient:
    """Backend-only Google Gemini SDK adapter with timeout and error normalization."""

    def __init__(self, *, api_key: str | None) -> None:
        cleaned = (api_key or "").strip()
        self._api_key = cleaned or None

    def generate_structured_interpretation(
        self,
        *,
        system_instruction: str,
        user_payload: str,
        response_schema: type[BaseModel],
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        if not self._api_key:
            raise GeminiConfigurationError(
                "GEMINI_API_KEY is not configured on the backend."
            )
        if not model_name.strip():
            raise GeminiConfigurationError(
                "GEMINI_MODEL is not configured on the backend."
            )

        timeout_ms = max(1000, int(timeout_seconds * 1000))
        try:
            client = genai.Client(
                api_key=self._api_key,
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            )
            response = client.models.generate_content(
                model=model_name,
                contents=user_payload,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=0.1,
                ),
            )
        except (TimeoutError, httpx2.TimeoutException) as exc:
            raise GeminiTimeoutError() from exc
        except genai_errors.APIError as exc:
            status_code = getattr(exc, "code", None)
            status_text = str(getattr(exc, "status", "")).upper()
            if status_code in (408, 504) or "DEADLINE_EXCEEDED" in status_text:
                raise GeminiTimeoutError() from exc
            if status_code == 429 or "RESOURCE_EXHAUSTED" in status_text:
                raise GeminiRateLimitError() from exc
            raise GeminiServiceError() from exc
        except Exception as exc:
            raise GeminiServiceError() from exc

        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise GeminiServiceError()
        return text


def get_gemini_client(
    app_settings: Settings = Depends(get_settings),
) -> GeminiClientProtocol:
    """FastAPI dependency constructing a backend-only Gemini client from settings/environment."""
    raw_key: str | None = None
    if app_settings.gemini_api_key is not None:
        raw_key = app_settings.gemini_api_key.get_secret_value()
    elif os.getenv("GEMINI_API_KEY"):
        raw_key = os.getenv("GEMINI_API_KEY")
    return GoogleGeminiClient(api_key=raw_key)
