"""Integration tests for people gallery site generation."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml

from gengallery.services.face_labeling import FaceRef, IdentityEntry, IdentityStore, save_identities
from gengallery.services.generator import (
    create_jinja_environment,
    generate_gallery_listing_pages,
    generate_gallery_pages,
    generate_people_site,
    generate_tag_hash,
)
from gengallery.services.people_galleries import (
    build_people_context,
    parse_people_galleries_config,
    person_page_hash,
    resolve_published_identities,
)


def _setup_project(tmp_path: Path, *, enabled: bool = True, password: str | None = None) -> Path:
    templates_src = Path(__file__).resolve().parents[2] / "templates"
    shutil.copytree(templates_src, tmp_path / "templates")

    galleries = tmp_path / "galleries"
    galleries.mkdir()
    (galleries / "20240715").mkdir()
    (galleries / "20240715" / "gallery.yaml").write_text(
        yaml.dump({"title": "Summer", "date": "20240715", "tags": ["vacation"]})
    )

    store = IdentityStore()
    store.identities["alice"] = IdentityEntry(
        display_name="Alice",
        positives=[FaceRef(gallery="20240715", image="portrait.jpg", face=0)],
    )
    save_identities(tmp_path, store)

    export = tmp_path / "export"
    metadata = export / "metadata"
    metadata.mkdir(parents=True)
    galleries_data = {
        "last_updated": "2024:07:15 12:00:00",
        "galleries": [
            {
                "id": "20240715",
                "title": "Summer",
                "display_date": "July 15, 2024",
                "date": "20240715",
                "encrypted": False,
                "unlisted": False,
                "tags": ["vacation", "person:alice"],
                "cover": {
                    "path": "/galleries/20240715/cover/img001.jpg",
                    "thumbnail_path": "/galleries/20240715/thumbnail/img001.jpg",
                },
                "images": [
                    {
                        "id": "img001",
                        "title": "Portrait",
                        "filename": "portrait.jpg",
                        "thumbnail_path": "/galleries/20240715/thumbnail/img001.jpg",
                        "url": "/galleries/20240715/img001.html",
                        "exif": {"DateTimeOriginal": "2024:07:15 10:00:00"},
                        "faces": [{"identity_id": "alice", "provenance": "positive"}],
                        "tags": ["person:alice"],
                    }
                ],
            }
        ],
    }
    (metadata / "galleries.json").write_text(json.dumps(galleries_data))

    config = {
        "site_name": "Test Gallery",
        "author": "Tester",
        "output_path": str(export),
        "source_path": str(galleries),
        "people_galleries": {
            "enabled": enabled,
            "password": password,
            "whitelist": [],
            "blacklist": [],
        },
    }
    (tmp_path / "config.yaml").write_text(yaml.dump(config))
    return tmp_path


def test_generate_people_site_creates_person_page(tmp_path: Path, monkeypatch) -> None:
    project = _setup_project(tmp_path, enabled=True)
    monkeypatch.chdir(project)

    config = yaml.safe_load((project / "config.yaml").read_text())
    galleries_data = json.loads((project / "export" / "metadata" / "galleries.json").read_text())
    from gengallery.services.face_labeling import load_identities

    store = load_identities(project)
    people_cfg = parse_people_galleries_config(config)
    published, omitted = resolve_published_identities(
        people_cfg, galleries_data, store, config["source_path"]
    )
    people_context = build_people_context(people_cfg, published)
    env = create_jinja_environment(config, people_context)

    generate_people_site(
        config,
        galleries_data,
        store,
        config["output_path"],
        env,
        published,
        omitted,
        people_cfg,
        config["source_path"],
    )

    person_html = project / "export" / "public_html" / f"{person_page_hash('alice')}.html"
    assert person_html.is_file()
    content = person_html.read_text()
    assert "Alice" in content
    assert "Portrait" not in content or "photo" in content.lower()


def test_skips_person_tag_listing_when_enabled(tmp_path: Path, monkeypatch) -> None:
    project = _setup_project(tmp_path, enabled=True)
    monkeypatch.chdir(project)

    config = yaml.safe_load((project / "config.yaml").read_text())
    galleries_data = json.loads((project / "export" / "metadata" / "galleries.json").read_text())
    people_cfg = parse_people_galleries_config(config)
    people_context = build_people_context(people_cfg, [])
    env = create_jinja_environment(config, people_context)

    generate_gallery_listing_pages(
        config, galleries_data, config["output_path"], env, people_cfg
    )

    person_tag_hash = generate_tag_hash("person:alice")
    assert not (project / "export" / "public_html" / f"{person_tag_hash}.html").exists()
    vacation_hash = generate_tag_hash("vacation")
    assert (project / "export" / "public_html" / f"{vacation_hash}.html").exists()


def test_disabled_cleans_people_artifacts(tmp_path: Path, monkeypatch) -> None:
    project = _setup_project(tmp_path, enabled=True)
    monkeypatch.chdir(project)

    config = yaml.safe_load((project / "config.yaml").read_text())
    galleries_data = json.loads((project / "export" / "metadata" / "galleries.json").read_text())
    from gengallery.services.face_labeling import load_identities

    store = load_identities(project)
    people_cfg = parse_people_galleries_config(config)
    published, omitted = resolve_published_identities(
        people_cfg, galleries_data, store, config["source_path"]
    )
    env = create_jinja_environment(config, build_people_context(people_cfg, published))
    generate_people_site(
        config, galleries_data, store, config["output_path"], env,
        published, omitted, people_cfg, config["source_path"],
    )
    assert (project / "export" / "public_html" / f"{person_page_hash('alice')}.html").exists()

    config["people_galleries"]["enabled"] = False
    (project / "config.yaml").write_text(yaml.dump(config))
    people_cfg = parse_people_galleries_config(config)
    generate_people_site(
        config, galleries_data, store, config["output_path"], env,
        [], [], people_cfg, config["source_path"],
    )
    assert not (project / "export" / "public_html" / f"{person_page_hash('alice')}.html").exists()


def test_gallery_page_hides_filtered_person_pill(tmp_path: Path, monkeypatch) -> None:
    project = _setup_project(tmp_path, enabled=True)
    config = yaml.safe_load((project / "config.yaml").read_text())
    config["people_galleries"]["blacklist"] = ["alice"]
    (project / "config.yaml").write_text(yaml.dump(config))
    monkeypatch.chdir(project)

    config = yaml.safe_load((project / "config.yaml").read_text())
    galleries_data = json.loads((project / "export" / "metadata" / "galleries.json").read_text())
    from gengallery.services.face_labeling import load_identities

    store = load_identities(project)
    people_cfg = parse_people_galleries_config(config)
    published, omitted = resolve_published_identities(
        people_cfg, galleries_data, store, config["source_path"]
    )
    people_context = build_people_context(people_cfg, published)
    generate_gallery_pages(config, galleries_data, config["output_path"], people_context)

    gallery_html = (
        project / "export" / "public_html" / "galleries" / "20240715" / "index.html"
    ).read_text()
    assert "person-pill" not in gallery_html
