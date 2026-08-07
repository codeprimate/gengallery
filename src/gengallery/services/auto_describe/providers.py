"""LLM vision providers for auto-describe (Ollama and OpenRouter)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from gengallery.constants import (
    AUTO_DESCRIBE_HTTP_TIMEOUT_SECONDS,
    AUTO_DESCRIBE_OPENROUTER_BASE_URL,
    AUTO_DESCRIBE_PROVIDER_OLLAMA,
    AUTO_DESCRIBE_PROVIDER_OPENROUTER,
    ENV_OPENROUTER_API_KEY,
)
from gengallery.errors import CliUserError

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.MULTILINE)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class DescribeLlmResult:
    """Structured fields returned by a vision model."""

    title: str
    caption: str
    tags: list[str]


class VisionDescribeProvider(Protocol):
    """Send a vision prompt and return structured describe fields."""

    def describe(
        self,
        *,
        system: str,
        user: str,
        image_jpeg_b64: str,
    ) -> DescribeLlmResult:
        """Call the provider; raise CliUserError on transport or parse failure."""


def strip_llm_json_text(raw: str) -> str:
    """Remove thinking blocks and markdown fences before JSON parse."""
    cleaned = _THINK_RE.sub("", raw.strip())
    cleaned = _FENCE_RE.sub("", cleaned).strip()
    return cleaned


def parse_describe_json(raw: str) -> DescribeLlmResult:
    """Parse model text into DescribeLlmResult; raise CliUserError on failure."""
    cleaned = strip_llm_json_text(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise CliUserError(f"Model response was not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise CliUserError("Model JSON root must be an object.")
    title = data.get("title", "")
    caption = data.get("caption", "")
    tags_raw = data.get("tags", [])
    if not isinstance(title, str):
        raise CliUserError("Model JSON field 'title' must be a string.")
    if not isinstance(caption, str):
        raise CliUserError("Model JSON field 'caption' must be a string.")
    if not isinstance(tags_raw, list):
        raise CliUserError("Model JSON field 'tags' must be an array.")
    tags = [str(t).strip() for t in tags_raw if str(t).strip()]
    return DescribeLlmResult(title=title.strip(), caption=caption.strip(), tags=tags)


def create_image_data_url(jpeg_b64: str) -> str:
    """Build a JPEG data URL for OpenRouter multimodal content."""
    return f"data:image/jpeg;base64,{jpeg_b64}"


def _http_post_json(
    *,
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    client: httpx.Client | None,
    error_prefix: str,
) -> dict[str, Any]:
    """POST JSON and return a dict body; map transport errors to CliUserError."""
    try:
        if client is not None:
            response = client.post(url, json=payload, headers=headers)
        else:
            with httpx.Client(timeout=timeout) as owned:
                response = owned.post(url, json=payload, headers=headers)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise CliUserError(f"{error_prefix} request failed: {exc}") from exc
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise CliUserError(f"{error_prefix} returned non-JSON response.") from exc
    if not isinstance(data, dict):
        raise CliUserError(f"{error_prefix} response root must be an object.")
    return data


class OllamaDescribeProvider:
    """Ollama /api/chat vision client with format=json."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        timeout: float = AUTO_DESCRIBE_HTTP_TIMEOUT_SECONDS,
        client: httpx.Client | None = None,
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client

    def describe(
        self,
        *,
        system: str,
        user: str,
        image_jpeg_b64: str,
    ) -> DescribeLlmResult:
        url = f"{self._base_url}/api/chat"
        payload: dict[str, Any] = {
            "model": self._model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": user,
                    "images": [image_jpeg_b64],
                },
            ],
        }
        raw = _http_post_json(
            url=url,
            payload=payload,
            headers={"Content-Type": "application/json"},
            timeout=self._timeout,
            client=self._client,
            error_prefix="Ollama",
        )
        message = raw.get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise CliUserError("Ollama returned an empty message content.")
        return parse_describe_json(content)


class OpenRouterDescribeProvider:
    """OpenRouter chat completions with multimodal image_url parts."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = AUTO_DESCRIBE_OPENROUTER_BASE_URL,
        timeout: float = AUTO_DESCRIBE_HTTP_TIMEOUT_SECONDS,
        client: httpx.Client | None = None,
    ) -> None:
        self._model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client

    def describe(
        self,
        *,
        system: str,
        user: str,
        image_jpeg_b64: str,
    ) -> DescribeLlmResult:
        url = f"{self._base_url}/chat/completions"
        content_parts: list[dict[str, Any]] = [
            {"type": "text", "text": user},
            {
                "type": "image_url",
                "image_url": {"url": create_image_data_url(image_jpeg_b64)},
            },
        ]
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content_parts},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        raw = _http_post_json(
            url=url,
            payload=payload,
            headers=headers,
            timeout=self._timeout,
            client=self._client,
            error_prefix="OpenRouter",
        )
        choices = raw.get("choices")
        if not isinstance(choices, list) or not choices:
            raise CliUserError("OpenRouter returned no choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise CliUserError("OpenRouter choice missing message.")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise CliUserError("OpenRouter returned empty message content.")
        return parse_describe_json(content)


def build_provider(
    *,
    provider: str,
    model: str,
    ollama_base_url: str,
    openrouter_api_key: str | None,
    client: httpx.Client | None = None,
) -> VisionDescribeProvider:
    """Construct the configured vision provider."""
    if provider == AUTO_DESCRIBE_PROVIDER_OLLAMA:
        return OllamaDescribeProvider(
            model=model,
            base_url=ollama_base_url,
            client=client,
        )
    if provider == AUTO_DESCRIBE_PROVIDER_OPENROUTER:
        if not openrouter_api_key:
            raise CliUserError(
                f"Missing {ENV_OPENROUTER_API_KEY} environment variable "
                f"(required when auto_describe.provider is "
                f"{AUTO_DESCRIBE_PROVIDER_OPENROUTER!r})."
            )
        return OpenRouterDescribeProvider(
            model=model,
            api_key=openrouter_api_key,
            client=client,
        )
    raise CliUserError(f"Unsupported auto_describe provider: {provider!r}")
