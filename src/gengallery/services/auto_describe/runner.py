"""Orchestrate auto-describe: discover images, call LLM, write sidecars."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from PIL import ExifTags, Image
from rich.console import Console

from gengallery.constants import (
    AUTO_DESCRIBE_JPEG_QUALITY,
    AUTO_DESCRIBE_MAX_EDGE_PX,
    ENV_OPENROUTER_API_KEY,
    FACE_ANONYMOUS_IDENTITY_PREFIX,
    FACE_DEFAULT_AUTO_TAG_PREFIX,
    FACES_DETECTIONS_DIR,
    GALLERIES_METADATA_DIR,
    PROGRESS_STAGE_AUTO_DESCRIBE,
)
from gengallery.errors import CliUserError
from gengallery.services.auto_describe.config import parse_auto_describe_config
from gengallery.services.auto_describe.merge import (
    merge_describe_into_sidecar,
    needs_describe,
)
from gengallery.services.auto_describe.prompt import format_extra_guidance, load_describe_prompt
from gengallery.services.auto_describe.providers import (
    VisionDescribeProvider,
    build_provider,
)
from gengallery.services.face_labeling import IdentityStore, load_identities
from gengallery.services.gallery_paths import is_source_gallery_dirname
from gengallery.services.image_processor import SUPPORTED_FORMATS, resolve_image_id
from gengallery.services.progress_display import create_file_progress, set_file_task_description

logger = logging.getLogger(__name__)

_CONSOLE = Console()

_EXIF_CONTEXT_KEYS = ("DateTimeOriginal", "Make", "Model", "LensModel")


@dataclass
class AutoDescribeResult:
    """Summary of a describe run."""

    total: int = 0
    written: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def prepare_image_for_describe(
    image_path: Path,
    *,
    max_edge_px: int = AUTO_DESCRIBE_MAX_EDGE_PX,
    jpeg_quality: int = AUTO_DESCRIBE_JPEG_QUALITY,
) -> tuple[str, str]:
    """Open once; return (jpeg_base64, exif_summary)."""
    with Image.open(image_path) as img:
        exif_summary = _exif_summary_from_image(img)
        rgb = img.convert("RGB")
        w, h = rgb.size
        longest = max(w, h)
        if longest > max_edge_px:
            scale = max_edge_px / float(longest)
            new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=jpeg_quality)
    return base64.b64encode(buf.getvalue()).decode("ascii"), exif_summary


def encode_image_jpeg_b64(
    image_path: Path,
    *,
    max_edge_px: int = AUTO_DESCRIBE_MAX_EDGE_PX,
    jpeg_quality: int = AUTO_DESCRIBE_JPEG_QUALITY,
) -> str:
    """Resize image and return JPEG base64 (no data-URL prefix)."""
    jpeg_b64, _ = prepare_image_for_describe(
        image_path, max_edge_px=max_edge_px, jpeg_quality=jpeg_quality
    )
    return jpeg_b64


def _exif_summary_from_image(img: Image.Image) -> str:
    exif = img.getexif()
    if not exif:
        return ""
    mapped = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
    parts: list[str] = []
    for key in _EXIF_CONTEXT_KEYS:
        if key in mapped and mapped[key] is not None:
            parts.append(f"{key}: {mapped[key]}")
    return "; ".join(parts)


def _format_gallery_context(gallery_cfg: dict) -> str:
    lines = [
        f"title: {gallery_cfg.get('title') or ''}",
        f"description: {gallery_cfg.get('description') or ''}",
        f"location: {gallery_cfg.get('location') or ''}",
        f"date: {gallery_cfg.get('date') or ''}",
        f"display_date: {gallery_cfg.get('display_date') or ''}",
    ]
    tags = gallery_cfg.get("tags") or []
    if isinstance(tags, list):
        lines.append(f"tags: {', '.join(str(t) for t in tags)}")
    else:
        lines.append(f"tags: {tags}")
    content = gallery_cfg.get("content") or ""
    lines.append(f"content:\n{content}")
    return "\n".join(lines)


def _detection_path(source_path: Path, gallery_id: str, image_id: str) -> Path:
    return (
        source_path
        / GALLERIES_METADATA_DIR
        / FACES_DETECTIONS_DIR
        / gallery_id
        / f"{image_id}.json"
    )


def _known_people_names(
    source_path: Path,
    gallery_id: str,
    image_id: str,
    store: IdentityStore,
) -> list[str]:
    path = _detection_path(source_path, gallery_id, image_id)
    if not path.is_file():
        return []
    try:
        with path.open() as fh:
            det = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for face in det.get("faces") or []:
        if not isinstance(face, dict):
            continue
        slug = face.get("identity_id")
        if not slug or not isinstance(slug, str):
            continue
        if slug.startswith(FACE_ANONYMOUS_IDENTITY_PREFIX):
            continue
        entry = store.identities.get(slug)
        label = entry.display_name if entry else slug
        if label not in seen:
            seen.add(label)
            names.append(label)
    return names


def _format_image_context(
    *,
    filename: str,
    exif_summary: str,
    people: list[str],
) -> str:
    stem = Path(filename).stem
    lines = [
        f"filename: {filename}",
        f"stem: {stem}",
    ]
    if exif_summary:
        lines.append(f"exif: {exif_summary}")
    if people:
        lines.append(f"known_people: {', '.join(people)}")
    else:
        lines.append("known_people: (none)")
    return "\n".join(lines)


def _sidecar_path(image_path: Path) -> Path:
    return image_path.with_suffix(".yaml")


def _load_sidecar(path: Path) -> dict:
    if not path.is_file():
        return {"tags": []}
    with path.open() as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        return {"tags": []}
    if "tags" in data and not isinstance(data["tags"], list):
        data["tags"] = [data["tags"]]
    elif "tags" not in data:
        data["tags"] = []
    return data


def _write_sidecar(path: Path, sidecar: dict) -> None:
    with path.open("w") as fh:
        yaml.dump(sidecar, fh, default_flow_style=False, allow_unicode=True, sort_keys=False)


def _export_metadata_path(output_path: Path, gallery_id: str, image_id: str) -> Path:
    return output_path / "metadata" / gallery_id / f"{image_id}.json"


def _sync_export_metadata(export_path: Path, sidecar: dict) -> None:
    if not export_path.is_file():
        return
    with export_path.open() as fh:
        meta = json.load(fh)
    changed = False
    if "title" in sidecar and meta.get("title") != sidecar["title"]:
        meta["title"] = sidecar["title"]
        changed = True
    if "caption" in sidecar and meta.get("caption") != sidecar.get("caption", ""):
        meta["caption"] = sidecar.get("caption", "")
        changed = True
    tags = sidecar.get("tags") or []
    if meta.get("tags") != tags:
        meta["tags"] = tags
        changed = True
    if not changed:
        return
    with export_path.open("w") as fh:
        json.dump(meta, fh, indent=2)


def _load_gallery_yaml(source_path: Path, gallery_id: str) -> dict:
    gy_path = source_path / gallery_id / "gallery.yaml"
    if not gy_path.is_file():
        return {}
    with gy_path.open() as fh:
        data = yaml.safe_load(fh) or {}
    return data if isinstance(data, dict) else {}


def discover_images(
    source_path: Path,
    *,
    gallery_filter: str | None = None,
) -> list[tuple[str, str, Path]]:
    """Return (gallery_id, filename, image_path) for all images to describe."""
    results: list[tuple[str, str, Path]] = []
    if not source_path.is_dir():
        return results
    for gallery in sorted(os.listdir(source_path)):
        if not is_source_gallery_dirname(gallery):
            continue
        if gallery_filter is not None and gallery != gallery_filter:
            continue
        gallery_dir = source_path / gallery
        if not gallery_dir.is_dir():
            continue
        for name in sorted(os.listdir(gallery_dir)):
            if not name.lower().endswith(SUPPORTED_FORMATS):
                continue
            results.append((gallery, name, gallery_dir / name))
    return results


def _resolve_project_path(project_root: Path, raw: str) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path
    return (project_root / path).resolve()


def _describe_one_image(
    *,
    gallery_id: str,
    filename: str,
    image_path: Path,
    gallery_cfg: dict,
    source_path: Path,
    output_path: Path,
    store: IdentityStore,
    prompt_system: str,
    prompt_user_template: str,
    extra_guidance: str,
    llm: VisionDescribeProvider,
    force: bool,
    auto_tag_prefix: str,
) -> str:
    """Describe one image and write sidecar. Returns 'written' or 'skipped'."""
    is_encrypted = bool(gallery_cfg.get("encrypted", False))
    image_id = resolve_image_id(gallery_id, filename, is_encrypted)
    sidecar_path = _sidecar_path(image_path)
    sidecar = _load_sidecar(sidecar_path)
    if not needs_describe(sidecar, force=force):
        return "skipped"

    jpeg_b64, exif_summary = prepare_image_for_describe(image_path)
    people = _known_people_names(source_path, gallery_id, image_id, store)
    user_msg = prompt_user_template.format(
        gallery_context=_format_gallery_context(gallery_cfg),
        image_context=_format_image_context(
            filename=filename,
            exif_summary=exif_summary,
            people=people,
        ),
        extra_guidance=extra_guidance,
    )
    llm_result = llm.describe(
        system=prompt_system,
        user=user_msg,
        image_jpeg_b64=jpeg_b64,
    )
    merged = merge_describe_into_sidecar(
        sidecar,
        llm_result,
        force=force,
        auto_tag_prefix=auto_tag_prefix,
    )
    _write_sidecar(sidecar_path, merged)
    _sync_export_metadata(_export_metadata_path(output_path, gallery_id, image_id), merged)
    return "written"


def run_describe(
    project_root: Path,
    config: dict,
    *,
    force: bool = False,
    gallery_filter: str | None = None,
    extra_prompt: str | None = None,
    provider: VisionDescribeProvider | None = None,
    console: Console | None = None,
) -> AutoDescribeResult:
    """Describe images and write sidecars."""
    console = console or _CONSOLE
    desc_cfg = parse_auto_describe_config(config)
    llm = provider or build_provider(
        provider=desc_cfg.provider,
        model=desc_cfg.model,
        ollama_base_url=desc_cfg.ollama_base_url,
        openrouter_api_key=os.environ.get(ENV_OPENROUTER_API_KEY),
    )
    prompt = load_describe_prompt()
    extra_guidance = format_extra_guidance(extra_prompt)
    auto_tag_prefix = config.get("faces", {}).get(
        "auto_tag_prefix", FACE_DEFAULT_AUTO_TAG_PREFIX
    )

    source_path = _resolve_project_path(project_root, config["source_path"])
    output_path = _resolve_project_path(project_root, config["output_path"])
    store = load_identities(project_root)

    images = discover_images(source_path, gallery_filter=gallery_filter)
    gallery_cfg_cache: dict[str, dict] = {}
    result = AutoDescribeResult(total=len(images))

    with create_file_progress(console) as progress:
        task_id = progress.add_task("", total=len(images) or 1)

        for gallery_id, filename, image_path in images:
            set_file_task_description(
                progress,
                task_id,
                PROGRESS_STAGE_AUTO_DESCRIBE,
                gallery_id,
                filename,
            )
            try:
                if gallery_id not in gallery_cfg_cache:
                    gallery_cfg_cache[gallery_id] = _load_gallery_yaml(source_path, gallery_id)
                outcome = _describe_one_image(
                    gallery_id=gallery_id,
                    filename=filename,
                    image_path=image_path,
                    gallery_cfg=gallery_cfg_cache[gallery_id],
                    source_path=source_path,
                    output_path=output_path,
                    store=store,
                    prompt_system=prompt.system,
                    prompt_user_template=prompt.user,
                    extra_guidance=extra_guidance,
                    llm=llm,
                    force=force,
                    auto_tag_prefix=auto_tag_prefix,
                )
                if outcome == "skipped":
                    result.skipped += 1
                else:
                    result.written += 1
            except CliUserError as exc:
                result.failed += 1
                result.errors.append((f"{gallery_id}/{filename}", exc.message))
                logger.warning("describe failed for %s/%s: %s", gallery_id, filename, exc.message)
            except Exception as exc:
                result.failed += 1
                result.errors.append((f"{gallery_id}/{filename}", str(exc)))
                logger.warning("describe failed for %s/%s: %s", gallery_id, filename, exc)
            progress.advance(task_id)

    return result
