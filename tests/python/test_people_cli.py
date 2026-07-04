"""Tests for gengallery people CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from gengallery.commands import people as cmd_people
from gengallery.services.face_labeling import IdentityEntry, IdentityStore, save_identities


def _minimal_project(tmp_path: Path) -> Path:
    galleries = tmp_path / "galleries"
    galleries.mkdir()
    store = IdentityStore()
    store.identities["alice"] = IdentityEntry(display_name="Alice")
    save_identities(tmp_path, store)

    export = tmp_path / "export" / "metadata"
    export.mkdir(parents=True)
    (export / "galleries.json").write_text(
        json.dumps(
            {
                "galleries": [
                    {
                        "id": "20240101",
                        "encrypted": False,
                        "unlisted": False,
                        "images": [
                            {
                                "id": "img1",
                                "faces": [{"identity_id": "alice", "provenance": "positive"}],
                                "tags": ["person:alice"],
                            }
                        ],
                    }
                ]
            }
        )
    )
    (tmp_path / "config.yaml").write_text(
        yaml.dump(
            {
                "site_name": "Test",
                "author": "Author",
                "output_path": str(tmp_path / "export"),
                "source_path": str(galleries),
                "people_galleries": {"enabled": True},
            }
        )
    )
    return tmp_path


def test_people_list_runs(tmp_path: Path) -> None:
    project = _minimal_project(tmp_path)
    import argparse

    code = cmd_people.run_list(project, argparse.Namespace())
    assert code == 0


def test_people_preview_runs(tmp_path: Path) -> None:
    project = _minimal_project(tmp_path)
    import argparse

    code = cmd_people.run_preview(project, argparse.Namespace(slug="alice"))
    assert code == 0
