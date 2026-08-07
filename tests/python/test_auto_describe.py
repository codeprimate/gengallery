"""Tests for auto-describe config, merge policy, prompt load, and LLM JSON parse."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
import yaml
from PIL import Image
from rich.console import Console

from gengallery.constants import (
    AUTO_DESCRIBE_DEFAULT_OLLAMA_MODEL,
    AUTO_DESCRIBE_DEFAULT_OPENROUTER_MODEL,
    AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING,
    AUTO_DESCRIBE_PROVIDER_OLLAMA,
    AUTO_DESCRIBE_PROVIDER_OPENROUTER,
    CMD_DESCRIBE,
    ENV_OPENROUTER_API_KEY,
    FACE_DEFAULT_AUTO_TAG_PREFIX,
)
from gengallery.errors import CliUserError
from gengallery.services.auto_describe import (
    DescribeLlmResult,
    OllamaDescribeProvider,
    OpenRouterDescribeProvider,
    build_provider,
    encode_image_jpeg_b64,
    field_is_empty,
    filter_non_person_tags,
    format_extra_guidance,
    load_describe_prompt,
    merge_describe_into_sidecar,
    needs_describe,
    parse_auto_describe_config,
    parse_describe_json,
    reset_prompt_cache_for_tests,
    run_describe,
    strip_llm_json_text,
    tags_are_empty,
)


def _quiet_console() -> Console:
    return Console(file=io.StringIO(), force_terminal=False)


def test_parse_config_defaults_ollama_model() -> None:
    cfg = parse_auto_describe_config({"auto_describe": {"provider": "ollama"}})
    assert cfg.provider == AUTO_DESCRIBE_PROVIDER_OLLAMA
    assert cfg.model == AUTO_DESCRIBE_DEFAULT_OLLAMA_MODEL


def test_parse_config_defaults_openrouter_model() -> None:
    cfg = parse_auto_describe_config({"auto_describe": {"provider": "openrouter"}})
    assert cfg.provider == AUTO_DESCRIBE_PROVIDER_OPENROUTER
    assert cfg.model == AUTO_DESCRIBE_DEFAULT_OPENROUTER_MODEL


def test_parse_config_missing_section() -> None:
    with pytest.raises(CliUserError, match="auto_describe"):
        parse_auto_describe_config({})


def test_parse_config_bad_provider() -> None:
    with pytest.raises(CliUserError, match="Unsupported"):
        parse_auto_describe_config({"auto_describe": {"provider": "openai"}})


def test_field_and_tags_empty() -> None:
    assert field_is_empty(None)
    assert field_is_empty("")
    assert field_is_empty("  ")
    assert not field_is_empty("Hello")
    assert tags_are_empty(None)
    assert tags_are_empty([])
    assert not tags_are_empty(["a"])


def test_needs_describe_respects_force() -> None:
    full = {"title": "T", "caption": "C", "tags": ["x"]}
    assert not needs_describe(full, force=False)
    assert needs_describe(full, force=True)
    assert needs_describe({"tags": []}, force=False)


def test_merge_fills_empty_preserves_person_tags() -> None:
    sidecar = {"tags": ["person:alice", "manual"]}
    result = DescribeLlmResult(
        title="Sunset",
        caption="Orange sky",
        tags=["sunset", "person:bob", "sky"],
    )
    merged = merge_describe_into_sidecar(
        sidecar,
        result,
        force=False,
        auto_tag_prefix=FACE_DEFAULT_AUTO_TAG_PREFIX,
    )
    assert merged["title"] == "Sunset"
    assert merged["caption"] == "Orange sky"
    # tags non-empty → left alone without force
    assert merged["tags"] == ["person:alice", "manual"]


def test_merge_force_replaces_non_person_keeps_person() -> None:
    sidecar = {
        "title": "Old",
        "caption": "Old cap",
        "tags": ["person:alice", "old-tag"],
    }
    result = DescribeLlmResult(
        title="New",
        caption="New cap",
        tags=["beach", "person:eve"],
    )
    merged = merge_describe_into_sidecar(
        sidecar,
        result,
        force=True,
        auto_tag_prefix=FACE_DEFAULT_AUTO_TAG_PREFIX,
    )
    assert merged["title"] == "New"
    assert merged["caption"] == "New cap"
    assert "person:alice" in merged["tags"]
    assert "beach" in merged["tags"]
    assert "person:eve" not in merged["tags"]
    assert "old-tag" not in merged["tags"]


def test_filter_strips_person_prefix() -> None:
    tags = filter_non_person_tags(
        ["waves", "person:alice", "ocean"],
        FACE_DEFAULT_AUTO_TAG_PREFIX,
    )
    assert tags == ["waves", "ocean"]


def test_load_describe_prompt_from_package() -> None:
    reset_prompt_cache_for_tests()
    prompt = load_describe_prompt()
    assert "JSON" in prompt.system or "json" in prompt.system.lower()
    assert "{gallery_context}" in prompt.user
    assert "{image_context}" in prompt.user
    assert "{extra_guidance}" in prompt.user


def test_format_extra_guidance_omits_when_empty() -> None:
    assert format_extra_guidance(None) == ""
    assert format_extra_guidance("") == ""
    assert format_extra_guidance("   ") == ""


def test_format_extra_guidance_includes_heading() -> None:
    block = format_extra_guidance("  Focus on architecture.  ")
    assert block.startswith(f"{AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING}:")
    assert "Focus on architecture." in block
    assert "Additional guidance" in block


def test_parse_describe_json_strips_fences() -> None:
    raw = '```json\n{"title": "A", "caption": "B", "tags": ["c"]}\n```'
    result = parse_describe_json(raw)
    assert result.title == "A"
    assert result.caption == "B"
    assert result.tags == ["c"]


def test_strip_thinking_blocks() -> None:
    cleaned = strip_llm_json_text(
        '<think>plan</think>\n{"title": "X", "caption": "Y", "tags": []}'
    )
    assert "<think>" not in cleaned
    data = json.loads(cleaned)
    assert data["title"] == "X"


def test_parse_describe_json_invalid() -> None:
    with pytest.raises(CliUserError, match="valid JSON"):
        parse_describe_json("not json")


def test_build_provider_openrouter_requires_key() -> None:
    with pytest.raises(CliUserError, match=ENV_OPENROUTER_API_KEY):
        build_provider(
            provider=AUTO_DESCRIBE_PROVIDER_OPENROUTER,
            model="m",
            ollama_base_url="http://localhost:11434",
            openrouter_api_key=None,
        )


def test_encode_image_jpeg_b64(tmp_path: Path) -> None:
    img_path = tmp_path / "photo.png"
    Image.new("RGB", (2000, 1000), color=(10, 20, 30)).save(img_path)
    b64 = encode_image_jpeg_b64(img_path, max_edge_px=640)
    assert isinstance(b64, str)
    assert len(b64) > 100


def test_run_describe_writes_sidecar(tmp_path: Path) -> None:
    galleries = tmp_path / "galleries"
    gal = galleries / "demo"
    gal.mkdir(parents=True)
    (gal / "gallery.yaml").write_text(
        "title: Demo\ndescription: D\nlocation: Here\ndate: 2024\n"
        "display_date: 2024\ntags: [trip]\ncontent: |\n  Hello\n",
        encoding="utf-8",
    )
    img_path = gal / "waves.jpg"
    Image.new("RGB", (64, 64), color=(1, 2, 3)).save(img_path, format="JPEG")

    export = tmp_path / "export"
    meta_dir = export / "metadata" / "demo"
    meta_dir.mkdir(parents=True)
    image_id = __import__("hashlib").md5(b"demo:waves.jpg").hexdigest()[:12]
    export_json = meta_dir / f"{image_id}.json"
    export_json.write_text(
        json.dumps({"id": image_id, "title": "", "caption": "", "tags": []}),
        encoding="utf-8",
    )

    config = {
        "source_path": str(galleries),
        "output_path": str(export),
        "auto_describe": {"provider": "ollama", "model": "test-model"},
    }

    class FakeProvider:
        def describe(self, *, system: str, user: str, image_jpeg_b64: str) -> DescribeLlmResult:
            assert "Demo" in user
            assert "Hello" in user
            assert "waves.jpg" in user
            assert AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING not in user
            assert system
            assert image_jpeg_b64
            return DescribeLlmResult(
                title="Waves",
                caption="Ocean view",
                tags=["ocean", "person:should-drop"],
            )

    result = run_describe(
        tmp_path,
        config,
        force=False,
        provider=FakeProvider(),  # type: ignore[arg-type]
        console=_quiet_console(),
    )
    assert result.written == 1
    assert result.failed == 0

    sidecar = yaml.safe_load((gal / "waves.yaml").read_text(encoding="utf-8"))
    assert sidecar["title"] == "Waves"
    assert sidecar["caption"] == "Ocean view"
    assert sidecar["tags"] == ["ocean"]
    assert "person:should-drop" not in sidecar["tags"]

    synced = json.loads(export_json.read_text(encoding="utf-8"))
    assert synced["title"] == "Waves"
    assert synced["caption"] == "Ocean view"
    assert synced["tags"] == ["ocean"]


def test_run_describe_includes_extra_prompt(tmp_path: Path) -> None:
    galleries = tmp_path / "galleries"
    gal = galleries / "demo"
    gal.mkdir(parents=True)
    (gal / "gallery.yaml").write_text("title: Demo\n", encoding="utf-8")
    Image.new("RGB", (32, 32), color=(1, 2, 3)).save(gal / "waves.jpg", format="JPEG")

    class FakeProvider:
        def describe(self, *, system: str, user: str, image_jpeg_b64: str) -> DescribeLlmResult:
            assert AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING in user
            assert "Emphasize architecture" in user
            return DescribeLlmResult(title="T", caption="C", tags=["a"])

    config = {
        "source_path": str(galleries),
        "output_path": str(tmp_path / "export"),
        "auto_describe": {"provider": "ollama"},
    }
    result = run_describe(
        tmp_path,
        config,
        extra_prompt="Emphasize architecture",
        provider=FakeProvider(),  # type: ignore[arg-type]
        console=_quiet_console(),
    )
    assert result.written == 1


def test_run_describe_skips_when_full(tmp_path: Path) -> None:
    galleries = tmp_path / "galleries"
    gal = galleries / "demo"
    gal.mkdir(parents=True)
    (gal / "gallery.yaml").write_text("title: Demo\n", encoding="utf-8")
    img_path = gal / "waves.jpg"
    Image.new("RGB", (32, 32), color=(1, 2, 3)).save(img_path, format="JPEG")
    (gal / "waves.yaml").write_text(
        "title: Existing\ncaption: Cap\ntags:\n  - a\n",
        encoding="utf-8",
    )

    class BoomProvider:
        def describe(self, **_kwargs):
            raise AssertionError("should not call LLM")

    config = {
        "source_path": str(galleries),
        "output_path": str(tmp_path / "export"),
        "auto_describe": {"provider": "ollama"},
    }
    result = run_describe(
        tmp_path,
        config,
        force=False,
        provider=BoomProvider(),  # type: ignore[arg-type]
        console=_quiet_console(),
    )
    assert result.skipped == 1
    assert result.written == 0


def test_cli_describe_parser() -> None:
    from gengallery.cli import parse_args
    from gengallery.commands import describe as cmd_describe

    args = parse_args(
        ["describe", "--force", "--gallery", "trip", "--prompt", "Keep it short"]
    )
    assert args.handler is cmd_describe.run
    assert args.force is True
    assert args.gallery == "trip"
    assert args.prompt == "Keep it short"
    assert args.command == CMD_DESCRIBE


def test_update_module_has_no_auto_describe() -> None:
    import gengallery.services.update as update_mod

    source = Path(update_mod.__file__).read_text(encoding="utf-8")
    assert "auto_describe" not in source
    assert "run_describe" not in source
    assert "llm_providers" not in source
    assert "describe_providers" not in source


def test_ollama_provider_posts_chat_json() -> None:
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "message": {
                    "content": '{"title": "O", "caption": "C", "tags": ["t"]}'
                }
            }

    class FakeClient:
        def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    provider = OllamaDescribeProvider(
        model="gemma4:12b-mlx",
        base_url="http://localhost:11434",
        client=FakeClient(),  # type: ignore[arg-type]
    )
    result = provider.describe(system="sys", user="usr", image_jpeg_b64="img")
    assert result.title == "O"
    assert captured["url"].endswith("/api/chat")
    assert captured["json"]["format"] == "json"
    assert captured["json"]["messages"][1]["images"] == ["img"]


def test_openrouter_provider_posts_multimodal() -> None:
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"title": "T", "caption": "C", "tags": ["x"]}'
                        }
                    }
                ]
            }

    class FakeClient:
        def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            return FakeResponse()

    provider = OpenRouterDescribeProvider(
        model="google/gemma-4-26b-a4b-it",
        api_key="test-key",
        client=FakeClient(),  # type: ignore[arg-type]
    )
    result = provider.describe(
        system="sys",
        user="user text",
        image_jpeg_b64="abc123",
    )
    assert result.title == "T"
    assert "Authorization" in captured["headers"]
    content = captured["json"]["messages"][1]["content"]
    assert content[0]["type"] == "text"
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
