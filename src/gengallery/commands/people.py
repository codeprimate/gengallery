"""gengallery people — publish eligibility inspection subcommands."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from rich.console import Console
from rich.table import Table

from gengallery.constants import EXIT_SUCCESS
from gengallery.errors import CliUserError
from gengallery.pathing import load_project_config
from gengallery.services.face_labeling import load_identities
from gengallery.services.people_galleries import (
    collect_identity_photos,
    is_named_identity,
    parse_people_galleries_config,
    resolve_cover_crop_path,
    resolve_published_identities,
    slugs_for_image,
    unidentified_display_name,
)

_CONSOLE = Console()


def _load_galleries_data(output_path: str) -> dict:
    path = Path(output_path) / "metadata" / "galleries.json"
    if not path.is_file():
        raise CliUserError(
            f"Missing {path}.\nRun 'gengallery update' first to build gallery metadata."
        )
    with path.open() as fh:
        return json.load(fh)


def _published_slugs(published) -> set[str]:
    return {p.slug for p in published}


def run_list(project_root: Path, args: argparse.Namespace) -> int:
    """Print publish eligibility table for all identities."""
    config = load_project_config(project_root)
    people_cfg = parse_people_galleries_config(config)
    source_path = config.get("source_path", "./galleries")

    os.chdir(project_root)
    try:
        store = load_identities(project_root)
        galleries_data = _load_galleries_data(config["output_path"])
        published, omitted = resolve_published_identities(
            people_cfg, galleries_data, store, source_path
        )
        published_set = _published_slugs(published)
        omit_by_slug = {o.slug: o.reason for o in omitted}

        all_slugs = sorted(set(store.identities.keys()) | set(omit_by_slug.keys()))
        if people_cfg.include_unidentified:
            for gallery in galleries_data.get("galleries") or []:
                for image in gallery.get("images") or []:
                    for slug in slugs_for_image(
                        image,
                        people_cfg.auto_tag_prefix,
                        include_unidentified=True,
                    ):
                        if not is_named_identity(slug):
                            all_slugs.append(slug)
            all_slugs = sorted(set(all_slugs))

        table = Table(title="People gallery publish status")
        table.add_column("Slug")
        table.add_column("Display name")
        table.add_column("Photos", justify="right")
        table.add_column("Galleries", justify="right")
        table.add_column("Published")
        table.add_column("Omit reason")

        for slug in all_slugs:
            if not slug:
                continue
            if not is_named_identity(slug) and not people_cfg.include_unidentified:
                continue
            entry = store.identities.get(slug)
            if entry:
                display_name = entry.display_name
            elif not is_named_identity(slug):
                display_name = unidentified_display_name(slug)
            else:
                display_name = slug.replace("-", " ").title()
            groups = collect_identity_photos(slug, galleries_data, people_cfg)
            photo_count = sum(len(g.images) for g in groups)
            gallery_count = len(groups)
            is_published = slug in published_set
            reason = "" if is_published else omit_by_slug.get(slug, "")
            table.add_row(
                slug,
                display_name,
                str(photo_count),
                str(gallery_count),
                "yes" if is_published else "no",
                reason,
            )

        _CONSOLE.print(table)
        if not people_cfg.enabled:
            _CONSOLE.print(
                "  [dim]people_galleries.enabled is false — "
                "no pages will be generated.[/dim]"
            )
    finally:
        os.chdir(Path.cwd())

    return EXIT_SUCCESS


def run_preview(project_root: Path, args: argparse.Namespace) -> int:
    """Print detailed publish preview for one identity slug."""
    slug: str = args.slug
    config = load_project_config(project_root)
    people_cfg = parse_people_galleries_config(config)
    source_path = config.get("source_path", "./galleries")

    os.chdir(project_root)
    try:
        store = load_identities(project_root)
        if slug not in store.identities:
            raise CliUserError(f"Unknown identity slug: {slug!r}")

        galleries_data = _load_galleries_data(config["output_path"])
        published, omitted = resolve_published_identities(
            people_cfg, galleries_data, store, source_path
        )
        published_set = _published_slugs(published)
        omit_by_slug = {o.slug: o.reason for o in omitted}
        entry = store.identities[slug]
        groups = collect_identity_photos(slug, galleries_data, people_cfg)
        crop = resolve_cover_crop_path(entry, source_path)

        _CONSOLE.print(f"[bold]{entry.display_name}[/] ({slug})")
        _CONSOLE.print(f"  Published: {'yes' if slug in published_set else 'no'}")
        if slug in omit_by_slug:
            _CONSOLE.print(f"  Omit reason: {omit_by_slug[slug]}")
        _CONSOLE.print(f"  Public photos: {sum(len(g.images) for g in groups)}")
        _CONSOLE.print(f"  Galleries: {len(groups)}")
        if crop:
            _CONSOLE.print(f"  Cover crop: {crop}")
        else:
            _CONSOLE.print("  Cover crop: [dim]none available[/dim]")
        if entry.bio:
            _CONSOLE.print(f"  Bio: {entry.bio[:80]}{'…' if len(entry.bio) > 80 else ''}")

        for group in groups:
            _CONSOLE.print(f"    {group.gallery.get('id')}: {len(group.images)} photo(s)")
    finally:
        os.chdir(Path.cwd())

    return EXIT_SUCCESS
