"""Unit tests for people_galleries service."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gengallery.constants import (
    OMIT_BLACKLISTED,
    OMIT_FEATURE_DISABLED,
    OMIT_NO_PUBLIC_PHOTOS,
    OMIT_NOT_WHITELISTED,
    PEOPLE_BIO_MAX_LENGTH,
    PEOPLE_GALLERIES_MANIFEST_REL_PATH,
)
from gengallery.services.face_labeling import FaceRef, IdentityEntry, IdentityStore
from gengallery.services.people_galleries import (
    PeopleGalleriesConfig,
    collect_identity_photos,
    collect_stale_page_hashes,
    export_avatar,
    is_slug_filter_eligible,
    parse_people_galleries_config,
    person_page_hash,
    people_index_page_hash,
    resolve_cover_crop_path,
    resolve_published_identities,
    resolve_unnamed_cover_crop_path,
    slugs_for_image,
    truncate_bio,
    unidentified_display_name,
    write_people_galleries_manifest,
)


def _sample_galleries_data(
    *,
    encrypted: bool = False,
    unlisted: bool = False,
    slug: str = "alice",
) -> dict:
    tag = f"person:{slug}"
    return {
        "galleries": [
            {
                "id": "20240715",
                "title": "Summer",
                "date": "20240715",
                "encrypted": encrypted,
                "unlisted": unlisted,
                "images": [
                    {
                        "id": "img001",
                        "filename": "portrait.jpg",
                        "exif": {"DateTimeOriginal": "2024:07:15 10:00:00"},
                        "faces": [
                            {
                                "identity_id": slug,
                                "provenance": "positive",
                            }
                        ],
                        "tags": [tag],
                    }
                ],
            }
        ]
    }


def _store_with_alice() -> IdentityStore:
    store = IdentityStore()
    store.identities["alice"] = IdentityEntry(
        display_name="Alice",
        positives=[FaceRef(gallery="20240715", image="portrait.jpg", face=0)],
    )
    return store


def test_parse_people_galleries_config_defaults() -> None:
    cfg = parse_people_galleries_config({})
    assert cfg.enabled is False
    assert cfg.password is None
    assert cfg.whitelist == ()
    assert cfg.blacklist == ()
    assert cfg.include_unidentified is False


def test_parse_people_galleries_config_full() -> None:
    cfg = parse_people_galleries_config(
        {
            "people_galleries": {
                "enabled": True,
                "password": "secret",
                "whitelist": ["alice"],
                "blacklist": ["bob"],
                "nav_label": "Friends",
            }
        }
    )
    assert cfg.enabled is True
    assert cfg.password == "secret"
    assert cfg.whitelist == ("alice",)
    assert cfg.blacklist == ("bob",)
    assert cfg.nav_label == "Friends"


def test_is_slug_filter_eligible_blacklist_wins() -> None:
    cfg = PeopleGalleriesConfig(
        enabled=True,
        whitelist=("alice", "bob"),
        blacklist=("bob",),
    )
    assert is_slug_filter_eligible("alice", cfg)
    assert not is_slug_filter_eligible("bob", cfg)


def test_slugs_for_image_provenance_and_tags() -> None:
    item = {
        "faces": [
            {"identity_id": "alice", "provenance": "positive"},
            {"identity_id": "bob", "provenance": "cluster"},
            {"identity_id": "id_unnamed_abcd1234", "provenance": "cluster"},
        ],
        "tags": ["person:carol", "vacation"],
    }
    assert slugs_for_image(item, "person:") == {"alice", "carol"}
    assert slugs_for_image(item, "person:", include_unidentified=True) == {
        "alice",
        "carol",
        "id_unnamed_abcd1234",
    }


def test_unidentified_display_name() -> None:
    assert unidentified_display_name("id_unnamed_abcd1234") == "Unidentified abcd1234"


def test_is_slug_filter_eligible_unidentified() -> None:
    cfg = PeopleGalleriesConfig(enabled=True, include_unidentified=True)
    assert is_slug_filter_eligible("id_unnamed_abcd1234", cfg)
    cfg_off = PeopleGalleriesConfig(enabled=True, include_unidentified=False)
    assert not is_slug_filter_eligible("id_unnamed_abcd1234", cfg_off)


def _sample_unnamed_galleries_data() -> dict:
    return {
        "galleries": [
            {
                "id": "20240715",
                "title": "Summer",
                "date": "20240715",
                "encrypted": False,
                "unlisted": False,
                "images": [
                    {
                        "id": "img001",
                        "filename": "portrait.jpg",
                        "exif": {"DateTimeOriginal": "2024:07:15 10:00:00"},
                        "faces": [
                            {
                                "identity_id": "id_unnamed_abcd1234",
                                "provenance": "cluster",
                                "face_index": 0,
                            }
                        ],
                    }
                ],
            }
        ]
    }


def test_resolve_published_identities_publishes_unnamed_when_enabled() -> None:
    cfg = PeopleGalleriesConfig(enabled=True, include_unidentified=True)
    store = IdentityStore()
    published, omitted = resolve_published_identities(
        cfg, _sample_unnamed_galleries_data(), store, "./galleries"
    )
    assert len(published) == 1
    assert published[0].slug == "id_unnamed_abcd1234"
    assert published[0].is_unidentified is True
    assert published[0].display_name == "Unidentified abcd1234"
    assert omitted == []


def test_resolve_published_identities_skips_unnamed_by_default() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    store = IdentityStore()
    published, omitted = resolve_published_identities(
        cfg, _sample_unnamed_galleries_data(), store, "./galleries"
    )
    assert published == []
    assert omitted == []


def test_resolve_unnamed_cover_crop_path(tmp_path: Path) -> None:
    source = tmp_path / "galleries"
    crop_dir = source / "_metadata" / "crops" / "20240715"
    crop_dir.mkdir(parents=True)
    crop_file = crop_dir / "portrait_0.jpg"
    crop_file.write_bytes(b"\xff\xd8\xff")

    cfg = PeopleGalleriesConfig(enabled=True, include_unidentified=True)
    path = resolve_unnamed_cover_crop_path(
        "id_unnamed_abcd1234",
        _sample_unnamed_galleries_data(),
        str(source),
        cfg,
    )
    assert path == crop_file


def test_collect_identity_photos_skips_encrypted_and_unlisted() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    assert not collect_identity_photos("alice", _sample_galleries_data(encrypted=True), cfg)
    assert not collect_identity_photos("alice", _sample_galleries_data(unlisted=True), cfg)
    groups = collect_identity_photos("alice", _sample_galleries_data(), cfg)
    assert len(groups) == 1
    assert len(groups[0].images) == 1


def test_collect_identity_photos_tag_only_inclusion() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    data = {
        "galleries": [
            {
                "id": "20240101",
                "encrypted": False,
                "unlisted": False,
                "images": [
                    {
                        "id": "x1",
                        "tags": ["person:dave"],
                        "exif": {},
                    }
                ],
            }
        ]
    }
    groups = collect_identity_photos("dave", data, cfg)
    assert len(groups) == 1
    assert groups[0].images[0]["id"] == "x1"


def test_resolve_published_identities_disabled() -> None:
    cfg = PeopleGalleriesConfig(enabled=False)
    published, omitted = resolve_published_identities(
        cfg, _sample_galleries_data(), _store_with_alice(), "./galleries"
    )
    assert published == []
    assert all(o.reason == OMIT_FEATURE_DISABLED for o in omitted)


def test_resolve_published_identities_publishes_alice() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    published, omitted = resolve_published_identities(
        cfg, _sample_galleries_data(), _store_with_alice(), "./galleries"
    )
    assert len(published) == 1
    assert published[0].slug == "alice"
    assert published[0].stats.photo_count == 1
    assert published[0].page_hash == person_page_hash("alice")
    assert omitted == []


def test_resolve_published_identities_blacklisted() -> None:
    cfg = PeopleGalleriesConfig(enabled=True, blacklist=("alice",))
    published, omitted = resolve_published_identities(
        cfg, _sample_galleries_data(), _store_with_alice(), "./galleries"
    )
    assert published == []
    assert omitted[0].reason == OMIT_BLACKLISTED


def test_resolve_published_identities_not_whitelisted() -> None:
    cfg = PeopleGalleriesConfig(enabled=True, whitelist=("bob",))
    published, omitted = resolve_published_identities(
        cfg, _sample_galleries_data(), _store_with_alice(), "./galleries"
    )
    assert published == []
    assert omitted[0].reason == OMIT_NOT_WHITELISTED


def test_resolve_published_identities_no_public_photos() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    store = IdentityStore()
    store.identities["alice"] = IdentityEntry(display_name="Alice")
    published, omitted = resolve_published_identities(
        cfg, {"galleries": []}, store, "./galleries"
    )
    assert published == []
    assert omitted[0].reason == OMIT_NO_PUBLIC_PHOTOS


def test_truncate_bio_warns(caplog: pytest.LogCaptureFixture) -> None:
    long_bio = "x" * (PEOPLE_BIO_MAX_LENGTH + 10)
    result = truncate_bio(long_bio)
    assert result is not None
    assert len(result) == PEOPLE_BIO_MAX_LENGTH
    assert "truncating" in caplog.text.lower()


def test_resolve_cover_crop_path_with_face_index(tmp_path: Path) -> None:
    source = tmp_path / "galleries"
    crop_dir = source / "_metadata" / "crops" / "20240715"
    crop_dir.mkdir(parents=True)
    crop_file = crop_dir / "portrait_0.jpg"
    crop_file.write_bytes(b"\xff\xd8\xff")

    entry = IdentityEntry(
        display_name="Alice",
        positives=[FaceRef(gallery="20240715", image="portrait.jpg", face=0)],
    )
    path = resolve_cover_crop_path(entry, str(source))
    assert path == crop_file


def test_resolve_cover_crop_path_resolves_single_face_from_detection(
    tmp_path: Path,
) -> None:
    source = tmp_path / "galleries"
    det_dir = source / "_metadata" / "detections" / "20240715"
    det_dir.mkdir(parents=True)
    crop_dir = source / "_metadata" / "crops" / "20240715"
    crop_dir.mkdir(parents=True)
    crop_file = crop_dir / "portrait_0.jpg"
    crop_file.write_bytes(b"\xff\xd8\xff")

    from gengallery.services.gallery_processor import generate_image_id

    image_id = generate_image_id("portrait.jpg", "20240715")
    det_path = det_dir / f"{image_id}.json"
    det_path.write_text(json.dumps({"faces": [{"face_index": 0}]}))

    entry = IdentityEntry(
        display_name="Alice",
        positives=[FaceRef(gallery="20240715", image="portrait.jpg", face=None)],
    )
    path = resolve_cover_crop_path(entry, str(source))
    assert path == crop_file


def test_export_avatar(tmp_path: Path) -> None:
    from PIL import Image

    crop = tmp_path / "crop.jpg"
    Image.new("RGB", (512, 512), color="red").save(crop)

    rel = export_avatar("alice", crop, str(tmp_path / "export"))
    assert rel == "people/avatars/alice.jpg"
    dest = tmp_path / "export" / "public_html" / "people" / "avatars" / "alice.jpg"
    assert dest.is_file()


def test_collect_stale_page_hashes_from_manifest() -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    store = IdentityStore()
    prior = {
        "published": [
            {"slug": "alice", "page_hash": person_page_hash("alice")},
            {"slug": "bob", "page_hash": person_page_hash("bob")},
        ],
        "index_hash": people_index_page_hash(),
    }
    from gengallery.services.people_galleries import PublishedIdentity, IdentityStats

    current = [
        PublishedIdentity(
            slug="alice",
            display_name="Alice",
            bio=None,
            stats=IdentityStats(1, 1, {"earliest": None, "latest": None}),
            photo_groups=[],
            avatar_public_path=None,
            page_hash=person_page_hash("alice"),
        )
    ]
    stale = collect_stale_page_hashes(prior, current, cfg, store)
    assert person_page_hash("bob") in stale


def test_write_people_galleries_manifest(tmp_path: Path) -> None:
    cfg = PeopleGalleriesConfig(enabled=True)
    from gengallery.services.people_galleries import PublishedIdentity, IdentityStats

    published = [
        PublishedIdentity(
            slug="alice",
            display_name="Alice",
            bio=None,
            stats=IdentityStats(1, 1, {"earliest": "2024:01:01", "latest": "2024:07:15"}),
            photo_groups=[],
            avatar_public_path="people/avatars/alice.jpg",
            page_hash=person_page_hash("alice"),
        )
    ]
    write_people_galleries_manifest(str(tmp_path / "export"), cfg, published, [])
    manifest_path = tmp_path / "export" / PEOPLE_GALLERIES_MANIFEST_REL_PATH
    assert manifest_path.is_file()
    data = json.loads(manifest_path.read_text())
    assert data["enabled"] is True
    assert len(data["published"]) == 1
