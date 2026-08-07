"""Sidecar merge policy for auto-describe (pure functions)."""

from __future__ import annotations

from typing import Any

from gengallery.services.auto_describe.providers import DescribeLlmResult
from gengallery.services.template_helpers import is_person_auto_tag


def field_is_empty(value: Any) -> bool:
    """True when a sidecar title/caption value is missing or blank."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    return False


def tags_are_empty(tags: Any) -> bool:
    """True when sidecar tags are missing or an empty list."""
    if tags is None:
        return True
    if isinstance(tags, list):
        return len(tags) == 0
    return False


def filter_non_person_tags(tags: list[str], auto_tag_prefix: str) -> list[str]:
    """Drop person auto-tags from a model or sidecar tag list."""
    return [t for t in tags if not is_person_auto_tag(str(t), auto_tag_prefix)]


def person_tags_from(tags: list[Any], auto_tag_prefix: str) -> list[str]:
    """Keep only person auto-tags, preserving order."""
    return [str(t) for t in tags if is_person_auto_tag(str(t), auto_tag_prefix)]


def needs_describe(sidecar: dict, *, force: bool) -> bool:
    """True when at least one target field should be filled or overwritten."""
    if force:
        return True
    if field_is_empty(sidecar.get("title")):
        return True
    if field_is_empty(sidecar.get("caption")):
        return True
    if tags_are_empty(sidecar.get("tags")):
        return True
    return False


def merge_describe_into_sidecar(
    sidecar: dict,
    result: DescribeLlmResult,
    *,
    force: bool,
    auto_tag_prefix: str,
) -> dict:
    """Return a new sidecar dict after applying merge policy."""
    out = dict(sidecar)
    existing_tags = out.get("tags") or []
    if not isinstance(existing_tags, list):
        existing_tags = [existing_tags]
    existing_tags = [str(t) for t in existing_tags]
    person = person_tags_from(existing_tags, auto_tag_prefix)
    model_tags = filter_non_person_tags(result.tags, auto_tag_prefix)

    if force or field_is_empty(out.get("title")):
        if result.title:
            out["title"] = result.title
    if force or field_is_empty(out.get("caption")):
        if result.caption:
            out["caption"] = result.caption
    if force or tags_are_empty(existing_tags):
        out["tags"] = model_tags + person
    else:
        out["tags"] = existing_tags

    return out
