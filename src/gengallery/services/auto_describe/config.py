"""Parsed auto_describe section from config.yaml."""

from __future__ import annotations

from dataclasses import dataclass

from gengallery.constants import (
    AUTO_DESCRIBE_DEFAULT_OLLAMA_BASE_URL,
    AUTO_DESCRIBE_DEFAULT_OLLAMA_MODEL,
    AUTO_DESCRIBE_DEFAULT_OPENROUTER_MODEL,
    AUTO_DESCRIBE_PROVIDER_OLLAMA,
    AUTO_DESCRIBE_PROVIDER_OPENROUTER,
    CONFIG_AUTO_DESCRIBE_MODEL,
    CONFIG_AUTO_DESCRIBE_OLLAMA,
    CONFIG_AUTO_DESCRIBE_OLLAMA_BASE_URL,
    CONFIG_AUTO_DESCRIBE_PROVIDER,
    CONFIG_AUTO_DESCRIBE_SECTION,
    CONFIG_FILENAME,
)
from gengallery.errors import CliUserError

_VALID_PROVIDERS = frozenset(
    {AUTO_DESCRIBE_PROVIDER_OLLAMA, AUTO_DESCRIBE_PROVIDER_OPENROUTER}
)


@dataclass(frozen=True)
class AutoDescribeConfig:
    """Parsed auto_describe section from config.yaml."""

    provider: str
    model: str
    ollama_base_url: str


def parse_auto_describe_config(config: dict) -> AutoDescribeConfig:
    """Parse and validate auto_describe config; raise CliUserError on problems."""
    section = config.get(CONFIG_AUTO_DESCRIBE_SECTION)
    if section is None:
        raise CliUserError(
            f"Missing {CONFIG_AUTO_DESCRIBE_SECTION!r} section in {CONFIG_FILENAME}. "
            f"Add provider settings before running gengallery describe."
        )
    if not isinstance(section, dict):
        raise CliUserError(
            f"{CONFIG_AUTO_DESCRIBE_SECTION!r} in {CONFIG_FILENAME} must be a mapping."
        )

    provider_raw = section.get(CONFIG_AUTO_DESCRIBE_PROVIDER)
    if not isinstance(provider_raw, str) or not provider_raw.strip():
        raise CliUserError(
            f"{CONFIG_AUTO_DESCRIBE_SECTION}.{CONFIG_AUTO_DESCRIBE_PROVIDER} "
            f"must be a non-empty string."
        )
    provider = provider_raw.strip().lower()
    if provider not in _VALID_PROVIDERS:
        raise CliUserError(
            f"Unsupported {CONFIG_AUTO_DESCRIBE_SECTION}.{CONFIG_AUTO_DESCRIBE_PROVIDER}: "
            f"{provider_raw!r}. Use "
            f"{AUTO_DESCRIBE_PROVIDER_OLLAMA!r} or {AUTO_DESCRIBE_PROVIDER_OPENROUTER!r}."
        )

    model_raw = section.get(CONFIG_AUTO_DESCRIBE_MODEL)
    if model_raw is None or (isinstance(model_raw, str) and not model_raw.strip()):
        if provider == AUTO_DESCRIBE_PROVIDER_OLLAMA:
            model = AUTO_DESCRIBE_DEFAULT_OLLAMA_MODEL
        else:
            model = AUTO_DESCRIBE_DEFAULT_OPENROUTER_MODEL
    elif isinstance(model_raw, str):
        model = model_raw.strip()
    else:
        raise CliUserError(
            f"{CONFIG_AUTO_DESCRIBE_SECTION}.{CONFIG_AUTO_DESCRIBE_MODEL} must be a string."
        )

    ollama_section = section.get(CONFIG_AUTO_DESCRIBE_OLLAMA) or {}
    if not isinstance(ollama_section, dict):
        raise CliUserError(
            f"{CONFIG_AUTO_DESCRIBE_SECTION}.{CONFIG_AUTO_DESCRIBE_OLLAMA} must be a mapping."
        )
    base_raw = ollama_section.get(CONFIG_AUTO_DESCRIBE_OLLAMA_BASE_URL)
    if base_raw is None or (isinstance(base_raw, str) and not base_raw.strip()):
        ollama_base_url = AUTO_DESCRIBE_DEFAULT_OLLAMA_BASE_URL
    elif isinstance(base_raw, str):
        ollama_base_url = base_raw.strip()
    else:
        raise CliUserError(
            f"{CONFIG_AUTO_DESCRIBE_SECTION}.{CONFIG_AUTO_DESCRIBE_OLLAMA}."
            f"{CONFIG_AUTO_DESCRIBE_OLLAMA_BASE_URL} must be a string."
        )

    return AutoDescribeConfig(
        provider=provider,
        model=model,
        ollama_base_url=ollama_base_url,
    )
