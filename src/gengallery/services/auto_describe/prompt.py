"""Packaged prompt.yaml loader for auto-describe."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files

import yaml

from gengallery.constants import (
    AUTO_DESCRIBE_ASSETS_SUBDIR,
    AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING,
    AUTO_DESCRIBE_PROMPT_FILENAME,
)
from gengallery.errors import CliUserError
from gengallery.services.scaffold_assets import ASSETS_PACKAGE


@dataclass(frozen=True)
class DescribePrompt:
    """System and user templates from packaged prompt.yaml."""

    system: str
    user: str


_prompt_cache: DescribePrompt | None = None

_REQUIRED_USER_PLACEHOLDERS = (
    "{gallery_context}",
    "{image_context}",
    "{extra_guidance}",
)


def format_extra_guidance(prompt: str | None) -> str:
    """Build the optional extra-guidance block, or empty string when omitted."""
    if prompt is None or not str(prompt).strip():
        return ""
    text = str(prompt).strip()
    return f"{AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING}:\n{text}\n"


def load_describe_prompt() -> DescribePrompt:
    """Load packaged prompt.yaml once per process."""
    global _prompt_cache
    if _prompt_cache is not None:
        return _prompt_cache

    try:
        resource = (
            files(ASSETS_PACKAGE)
            .joinpath(AUTO_DESCRIBE_ASSETS_SUBDIR)
            .joinpath(AUTO_DESCRIBE_PROMPT_FILENAME)
        )
        raw = resource.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError) as exc:
        raise CliUserError(
            f"Packaged {AUTO_DESCRIBE_PROMPT_FILENAME} is missing or unreadable."
        ) from exc

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise CliUserError(f"Failed to parse {AUTO_DESCRIBE_PROMPT_FILENAME}: {exc}") from exc

    if not isinstance(data, dict):
        raise CliUserError(f"{AUTO_DESCRIBE_PROMPT_FILENAME} root must be a mapping.")
    system = data.get("system")
    user = data.get("user")
    if not isinstance(system, str) or not system.strip():
        raise CliUserError(f"{AUTO_DESCRIBE_PROMPT_FILENAME} requires non-empty 'system'.")
    if not isinstance(user, str) or not user.strip():
        raise CliUserError(f"{AUTO_DESCRIBE_PROMPT_FILENAME} requires non-empty 'user'.")
    for placeholder in _REQUIRED_USER_PLACEHOLDERS:
        if placeholder not in user:
            raise CliUserError(
                f"{AUTO_DESCRIBE_PROMPT_FILENAME} user template missing {placeholder}."
            )

    _prompt_cache = DescribePrompt(system=system, user=user)
    return _prompt_cache


def reset_prompt_cache_for_tests() -> None:
    """Clear cached prompt (tests only)."""
    global _prompt_cache
    _prompt_cache = None
