"""People galleries: publish filtering, photo collection, avatar export, manifest I/O."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from gengallery.constants import (
    CONFIG_PEOPLE_GALLERIES_BLACKLIST,
    CONFIG_PEOPLE_GALLERIES_ENABLED,
    CONFIG_PEOPLE_GALLERIES_INCLUDE_UNIDENTIFIED,
    CONFIG_PEOPLE_GALLERIES_NAV_LABEL,
    CONFIG_PEOPLE_GALLERIES_PASSWORD,
    CONFIG_PEOPLE_GALLERIES_SECTION,
    CONFIG_PEOPLE_GALLERIES_WHITELIST,
    FACE_ANONYMOUS_IDENTITY_PREFIX,
    FACE_DEFAULT_AUTO_TAG_PREFIX,
    FACE_PROVENANCE_CLUSTER,
    FACE_PROVENANCE_POSITIVE,
    FACE_PROVENANCE_PROPAGATED,
    FACES_CROPS_DIR,
    FACES_DETECTIONS_DIR,
    GALLERIES_METADATA_DIR,
    OMIT_BLACKLISTED,
    OMIT_FEATURE_DISABLED,
    OMIT_NO_PUBLIC_PHOTOS,
    OMIT_NOT_WHITELISTED,
    OMIT_UNNAMED,
    PEOPLE_AVATAR_MAX_DIMENSION_PX,
    PEOPLE_AVATARS_PUBLIC_DIR,
    PEOPLE_BIO_MAX_LENGTH,
    PEOPLE_GALLERIES_DEFAULT_NAV_LABEL,
    PEOPLE_GALLERIES_MANIFEST_REL_PATH,
    PEOPLE_UNIDENTIFIED_DISPLAY_PREFIX,
    PEOPLE_INDEX_HASH_TAG,
    PEOPLE_INDEX_LOGIN_ID,
    PEOPLE_LOGIN_PUBLIC_DIR,
    PEOPLE_TAG_HASH_LENGTH,
    PUBLIC_HTML_SEGMENT,
)
from gengallery.services.face_labeling import FaceRef, IdentityEntry, IdentityStore
from gengallery.services.gallery_processor import generate_image_id
from gengallery.services.template_helpers import (
    is_named_identity,
    person_auto_tag,
    person_slugs_from_tags,
)

logger = logging.getLogger(__name__)

_FACE_PROVENANCE_ELIGIBLE = frozenset({FACE_PROVENANCE_POSITIVE, FACE_PROVENANCE_PROPAGATED})


@dataclass(frozen=True)
class PeopleGalleriesConfig:
    """Parsed people_galleries section from config.yaml."""

    enabled: bool = False
    password: str | None = None
    whitelist: tuple[str, ...] = ()
    blacklist: tuple[str, ...] = ()
    nav_label: str = PEOPLE_GALLERIES_DEFAULT_NAV_LABEL
    auto_tag_prefix: str = FACE_DEFAULT_AUTO_TAG_PREFIX
    include_unidentified: bool = False


@dataclass
class GalleryPhotoGroup:
    """Photos for one identity within one source gallery."""

    gallery: dict
    images: list[dict]


@dataclass
class IdentityStats:
    """Aggregate stats for a published identity."""

    photo_count: int
    gallery_count: int
    date_range: dict[str, str | None]


@dataclass
class OmittedIdentity:
    """Identity excluded from publication with a reason code."""

    slug: str
    reason: str


@dataclass
class PublishedIdentity:
    """One identity published to the static site."""

    slug: str
    display_name: str
    bio: str | None
    stats: IdentityStats
    photo_groups: list[GalleryPhotoGroup]
    avatar_public_path: str | None
    page_hash: str
    is_unidentified: bool = False


@dataclass
class PeopleContext:
    """Build-time context passed to Jinja template globals."""

    enabled: bool
    published_slugs: frozenset[str]
    nav_label: str
    index_hash: str
    password_set: bool
    auto_tag_prefix: str = FACE_DEFAULT_AUTO_TAG_PREFIX


def generate_tag_hash(tag: str) -> str:
    """Generate a short hash for a tag name (matches generator.generate_tag_hash)."""
    return hashlib.sha256(tag.encode()).hexdigest()[:PEOPLE_TAG_HASH_LENGTH]


def person_page_hash(slug: str, auto_tag_prefix: str = FACE_DEFAULT_AUTO_TAG_PREFIX) -> str:
    """Hashed URL segment for a person gallery page."""
    return generate_tag_hash(person_auto_tag(slug, auto_tag_prefix))


def people_index_page_hash() -> str:
    """Hashed URL segment for the people index page."""
    return generate_tag_hash(PEOPLE_INDEX_HASH_TAG)


def parse_people_galleries_config(config: dict) -> PeopleGalleriesConfig:
    """Parse people_galleries config with documented defaults."""
    section = config.get(CONFIG_PEOPLE_GALLERIES_SECTION) or {}
    if not isinstance(section, dict):
        section = {}

    password_raw = section.get(CONFIG_PEOPLE_GALLERIES_PASSWORD)
    password: str | None = None
    if password_raw is not None:
        password = str(password_raw)

    whitelist_raw = section.get(CONFIG_PEOPLE_GALLERIES_WHITELIST) or []
    blacklist_raw = section.get(CONFIG_PEOPLE_GALLERIES_BLACKLIST) or []

    auto_tag_prefix = config.get("faces", {}).get(
        "auto_tag_prefix", FACE_DEFAULT_AUTO_TAG_PREFIX
    )

    return PeopleGalleriesConfig(
        enabled=bool(section.get(CONFIG_PEOPLE_GALLERIES_ENABLED, False)),
        password=password,
        whitelist=tuple(str(s) for s in whitelist_raw),
        blacklist=tuple(str(s) for s in blacklist_raw),
        nav_label=str(
            section.get(CONFIG_PEOPLE_GALLERIES_NAV_LABEL, PEOPLE_GALLERIES_DEFAULT_NAV_LABEL)
        ),
        auto_tag_prefix=str(auto_tag_prefix),
        include_unidentified=bool(
            section.get(CONFIG_PEOPLE_GALLERIES_INCLUDE_UNIDENTIFIED, False)
        ),
    )


def is_slug_filter_eligible(slug: str, cfg: PeopleGalleriesConfig) -> bool:
    """True when slug passes whitelist/blacklist rules (not photo check)."""
    if not is_named_identity(slug) and not cfg.include_unidentified:
        return False
    if slug in cfg.blacklist:
        return False
    if cfg.whitelist and slug not in cfg.whitelist:
        return False
    return True


def _image_sort_key(item: dict) -> tuple:
    exif = item.get("exif") or {}
    dt = exif.get("DateTimeOriginal") or ""
    return (dt, item.get("id", ""))


def _gallery_section_sort_key(gallery: dict) -> tuple:
    gallery_id = str(gallery.get("id", ""))
    date_val = gallery.get("date") or gallery_id[:8]
    return (date_val, gallery_id)


def slugs_for_image(
    item: dict,
    auto_tag_prefix: str,
    *,
    include_unidentified: bool = False,
) -> set[str]:
    """Identity slugs assigned to an image via faces or person:* tags."""
    slugs: set[str] = set()
    for face in item.get("faces") or []:
        provenance = face.get("provenance")
        identity_id = face.get("identity_id")
        if not identity_id:
            continue
        identity_id = str(identity_id)
        if provenance in _FACE_PROVENANCE_ELIGIBLE and is_named_identity(identity_id):
            slugs.add(identity_id)
        elif (
            include_unidentified
            and provenance == FACE_PROVENANCE_CLUSTER
            and not is_named_identity(identity_id)
        ):
            slugs.add(identity_id)
    slugs.update(person_slugs_from_tags(item.get("tags"), auto_tag_prefix))
    return slugs


def collect_identity_photos(
    slug: str,
    galleries_data: dict,
    cfg: PeopleGalleriesConfig,
) -> list[GalleryPhotoGroup]:
    """Collect public images for one identity, grouped by gallery."""
    buckets: dict[str, GalleryPhotoGroup] = {}

    for gallery in galleries_data.get("galleries") or []:
        if gallery.get("encrypted", False):
            continue
        if gallery.get("unlisted", False):
            continue

        gallery_id = gallery.get("id", "")
        matched_images: list[dict] = []

        for image in gallery.get("images") or []:
            if slug in slugs_for_image(
                image,
                cfg.auto_tag_prefix,
                include_unidentified=cfg.include_unidentified,
            ):
                matched_images.append(image)

        if not matched_images:
            continue

        matched_images.sort(key=_image_sort_key, reverse=True)
        buckets[gallery_id] = GalleryPhotoGroup(gallery=gallery, images=matched_images)

    groups = list(buckets.values())
    groups.sort(key=lambda g: _gallery_section_sort_key(g.gallery), reverse=True)
    return groups


def compute_identity_stats(photo_groups: list[GalleryPhotoGroup]) -> IdentityStats:
    """Compute photo count, gallery count, and EXIF date range."""
    photo_count = sum(len(g.images) for g in photo_groups)
    gallery_count = len(photo_groups)
    dates: list[str] = []

    for group in photo_groups:
        for image in group.images:
            exif = image.get("exif") or {}
            dt = exif.get("DateTimeOriginal")
            if dt:
                dates.append(str(dt))

    earliest: str | None = min(dates) if dates else None
    latest: str | None = max(dates) if dates else None

    return IdentityStats(
        photo_count=photo_count,
        gallery_count=gallery_count,
        date_range={"earliest": earliest, "latest": latest},
    )


def unidentified_display_name(slug: str) -> str:
    """Human-readable label for an anonymous cluster slug."""
    suffix = str(slug).removeprefix(FACE_ANONYMOUS_IDENTITY_PREFIX)
    return f"{PEOPLE_UNIDENTIFIED_DISPLAY_PREFIX} {suffix}"


def _display_name_for_slug(slug: str, entry: IdentityEntry | None) -> str:
    if not is_named_identity(slug):
        return unidentified_display_name(slug)
    if entry and entry.display_name.strip():
        return entry.display_name.strip()
    return slug.replace("-", " ").title()


def truncate_bio(bio: str | None) -> str | None:
    """Truncate bio over max length with a warning."""
    if not bio:
        return None
    if len(bio) <= PEOPLE_BIO_MAX_LENGTH:
        return bio
    logger.warning(
        "Identity bio exceeds %d characters; truncating.",
        PEOPLE_BIO_MAX_LENGTH,
    )
    return bio[:PEOPLE_BIO_MAX_LENGTH]


def _detection_path(source_path: str, gallery_id: str, image_id: str) -> Path:
    return (
        Path(source_path)
        / GALLERIES_METADATA_DIR
        / FACES_DETECTIONS_DIR
        / gallery_id
        / f"{image_id}.json"
    )


def _crop_path(source_path: str, gallery_id: str, image_stem: str, face_index: int) -> Path:
    return (
        Path(source_path)
        / GALLERIES_METADATA_DIR
        / FACES_CROPS_DIR
        / gallery_id
        / f"{image_stem}_{face_index}.jpg"
    )


def _resolve_face_index_for_ref(ref: FaceRef, source_path: str) -> int | None:
    """Resolve face index from FaceRef, using detection JSON when face is omitted."""
    if ref.face is not None:
        return ref.face

    image_id = generate_image_id(ref.image, ref.gallery)
    det_path = _detection_path(source_path, ref.gallery, image_id)
    if not det_path.is_file():
        return None

    with det_path.open() as fh:
        det = json.load(fh)
    faces = det.get("faces") or []
    if len(faces) == 1:
        return int(faces[0]["face_index"])
    return None


def resolve_cover_crop_path(
    entry: IdentityEntry,
    source_path: str,
) -> Path | None:
    """Return first available positive exemplar crop path, or None."""
    for ref in entry.positives:
        face_index = _resolve_face_index_for_ref(ref, source_path)
        if face_index is None:
            continue
        image_stem = Path(ref.image).stem
        crop = _crop_path(source_path, ref.gallery, image_stem, face_index)
        if crop.is_file():
            return crop
    return None


def resolve_unnamed_cover_crop_path(
    slug: str,
    galleries_data: dict,
    source_path: str,
    cfg: PeopleGalleriesConfig,
) -> Path | None:
    """Return first available cluster face crop for an anonymous identity."""
    for gallery in galleries_data.get("galleries") or []:
        if gallery.get("encrypted") or gallery.get("unlisted"):
            continue
        gallery_id = gallery.get("id", "")
        for image in gallery.get("images") or []:
            if slug not in slugs_for_image(
                image,
                cfg.auto_tag_prefix,
                include_unidentified=True,
            ):
                continue
            for face in image.get("faces") or []:
                if face.get("identity_id") != slug:
                    continue
                if face.get("provenance") != FACE_PROVENANCE_CLUSTER:
                    continue
                face_index = face.get("face_index")
                if face_index is None:
                    continue
                filename = image.get("filename") or f"{image.get('id', '')}.jpg"
                image_stem = Path(filename).stem
                crop = _crop_path(source_path, gallery_id, image_stem, int(face_index))
                if crop.is_file():
                    return crop
    return None


def export_avatar(slug: str, crop_path: Path, output_path: str) -> str | None:
    """Copy and optionally resize crop to public_html/people/avatars/{slug}.jpg."""
    dest_dir = Path(output_path) / PUBLIC_HTML_SEGMENT / PEOPLE_AVATARS_PUBLIC_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{slug}.jpg"

    with Image.open(crop_path) as img:
        img = img.convert("RGB")
        img.thumbnail(
            (PEOPLE_AVATAR_MAX_DIMENSION_PX, PEOPLE_AVATAR_MAX_DIMENSION_PX),
            Image.Resampling.LANCZOS,
        )
        img.save(dest, format="JPEG", quality=90)

    return f"{PEOPLE_AVATARS_PUBLIC_DIR}/{slug}.jpg"


def _omit_reason_for_slug(
    slug: str,
    cfg: PeopleGalleriesConfig,
    photo_groups: list[GalleryPhotoGroup],
) -> str | None:
    if not is_named_identity(slug) and not cfg.include_unidentified:
        return OMIT_UNNAMED
    if slug in cfg.blacklist:
        return OMIT_BLACKLISTED
    if cfg.whitelist and slug not in cfg.whitelist:
        return OMIT_NOT_WHITELISTED
    if not photo_groups:
        return OMIT_NO_PUBLIC_PHOTOS
    return None


def resolve_published_identities(
    cfg: PeopleGalleriesConfig,
    galleries_data: dict,
    store: IdentityStore,
    source_path: str,
) -> tuple[list[PublishedIdentity], list[OmittedIdentity]]:
    """Determine published and omitted identities for the current build."""
    if not cfg.enabled:
        omitted = [
            OmittedIdentity(slug=slug, reason=OMIT_FEATURE_DISABLED)
            for slug in sorted(store.identities.keys())
        ]
        return [], omitted

    published: list[PublishedIdentity] = []
    omitted: list[OmittedIdentity] = []

    candidate_slugs = set(store.identities.keys())
    for gallery in galleries_data.get("galleries") or []:
        if gallery.get("encrypted") or gallery.get("unlisted"):
            continue
        for image in gallery.get("images") or []:
            candidate_slugs.update(
                slugs_for_image(
                    image,
                    cfg.auto_tag_prefix,
                    include_unidentified=cfg.include_unidentified,
                )
            )

    for slug in sorted(candidate_slugs):
        if not is_named_identity(slug) and not cfg.include_unidentified:
            continue

        entry = store.identities.get(slug)
        photo_groups = collect_identity_photos(slug, galleries_data, cfg)
        reason = _omit_reason_for_slug(slug, cfg, photo_groups)
        if reason:
            omitted.append(OmittedIdentity(slug=slug, reason=reason))
            continue

        stats = compute_identity_stats(photo_groups)
        display_name = _display_name_for_slug(slug, entry)
        bio = truncate_bio(entry.bio if entry else None)

        avatar_path: str | None = None
        crop: Path | None = None
        if entry:
            crop = resolve_cover_crop_path(entry, source_path)
        elif not is_named_identity(slug):
            crop = resolve_unnamed_cover_crop_path(slug, galleries_data, source_path, cfg)
        if crop is not None:
            avatar_path = f"{PEOPLE_AVATARS_PUBLIC_DIR}/{slug}.jpg"

        published.append(
            PublishedIdentity(
                slug=slug,
                display_name=display_name,
                bio=bio,
                stats=stats,
                photo_groups=photo_groups,
                avatar_public_path=avatar_path,
                page_hash=person_page_hash(slug, cfg.auto_tag_prefix),
                is_unidentified=not is_named_identity(slug),
            )
        )

    return published, omitted


def build_people_context(
    cfg: PeopleGalleriesConfig,
    published: list[PublishedIdentity],
) -> PeopleContext:
    """Build template globals context for people galleries."""
    password_set = bool(cfg.password)
    return PeopleContext(
        enabled=cfg.enabled,
        published_slugs=frozenset(p.slug for p in published),
        nav_label=cfg.nav_label,
        index_hash=people_index_page_hash(),
        password_set=password_set,
        auto_tag_prefix=cfg.auto_tag_prefix,
    )


def _manifest_path(output_path: str) -> Path:
    return Path(output_path) / PEOPLE_GALLERIES_MANIFEST_REL_PATH


def read_prior_manifest(output_path: str) -> dict[str, Any]:
    """Load prior people_galleries.json manifest; empty dict if absent."""
    path = _manifest_path(output_path)
    if not path.is_file():
        return {}
    with path.open() as fh:
        return json.load(fh)


def write_people_galleries_manifest(
    output_path: str,
    cfg: PeopleGalleriesConfig,
    published: list[PublishedIdentity],
    omitted: list[OmittedIdentity],
) -> None:
    """Write export/metadata/people_galleries.json for operator inspection."""
    manifest = {
        "enabled": cfg.enabled,
        "index_hash": people_index_page_hash(),
        "published": [
            {
                "slug": p.slug,
                "display_name": p.display_name,
                "page_hash": p.page_hash,
                "photo_count": p.stats.photo_count,
                "gallery_count": p.stats.gallery_count,
                "date_range": p.stats.date_range,
                "avatar_path": p.avatar_public_path,
            }
            for p in published
        ],
        "omitted": [{"slug": o.slug, "reason": o.reason} for o in omitted],
    }
    path = _manifest_path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        json.dump(manifest, fh, indent=2)


def collect_stale_page_hashes(
    prior_manifest: dict[str, Any],
    current_published: list[PublishedIdentity],
    cfg: PeopleGalleriesConfig,
    store: IdentityStore,
) -> set[str]:
    """Return page hash filenames (without .html) to delete."""
    stale: set[str] = set()
    current_hashes = {p.page_hash for p in current_published}
    index_hash = people_index_page_hash()

    prior_published = prior_manifest.get("published") or []
    for entry in prior_published:
        page_hash = entry.get("page_hash")
        if page_hash and page_hash not in current_hashes:
            stale.add(str(page_hash))

    prior_index = prior_manifest.get("index_hash")
    if prior_index and (not cfg.enabled or not current_published):
        stale.add(str(prior_index))
    elif prior_index and prior_index != index_hash:
        stale.add(str(prior_index))

    if not cfg.enabled:
        for slug in store.identities:
            if is_named_identity(slug):
                stale.add(person_page_hash(slug, cfg.auto_tag_prefix))
        stale.add(index_hash)

    return stale


def _remove_public_html_file(output_path: str, rel_path: str) -> None:
    path = Path(output_path) / PUBLIC_HTML_SEGMENT / rel_path
    if path.is_file():
        path.unlink()


def _remove_public_html_dir(output_path: str, rel_dir: str) -> None:
    path = Path(output_path) / PUBLIC_HTML_SEGMENT / rel_dir
    if path.is_dir():
        shutil.rmtree(path)


def cleanup_stale_people_pages(
    output_path: str,
    stale_hashes: set[str],
) -> None:
    """Remove stale root-level hashed HTML pages."""
    for page_hash in stale_hashes:
        _remove_public_html_file(output_path, f"{page_hash}.html")


def cleanup_people_artifacts(
    output_path: str,
    cfg: PeopleGalleriesConfig,
    store: IdentityStore,
) -> None:
    """Remove people gallery artifacts when feature is disabled."""
    prior = read_prior_manifest(output_path)
    stale = collect_stale_page_hashes(prior, [], cfg, store)
    cleanup_stale_people_pages(output_path, stale)
    _remove_public_html_dir(output_path, PEOPLE_AVATARS_PUBLIC_DIR)
    _remove_public_html_dir(output_path, PEOPLE_LOGIN_PUBLIC_DIR)
    manifest_path = _manifest_path(output_path)
    if manifest_path.is_file():
        manifest_path.unlink()


def derive_people_index_storage_token_hash_hex(password: str) -> str:
    """Derive storage token hash for people index login gate."""
    from gengallery.services.crypto_v1 import (
        derive_storage_token_bytes,
        derive_storage_token_hash_hex,
    )

    token_bytes = derive_storage_token_bytes(password, PEOPLE_INDEX_LOGIN_ID)
    return derive_storage_token_hash_hex(token_bytes)
