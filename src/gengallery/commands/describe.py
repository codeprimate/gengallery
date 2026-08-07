"""gengallery describe — fill image sidecar YAML via vision LLM."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from rich.console import Console

from gengallery.constants import ENV_OPENROUTER_API_KEY, EXIT_SUCCESS, EXIT_USER_ERROR
from gengallery.pathing import load_project_config
from gengallery.services.auto_describe import (
    build_provider,
    parse_auto_describe_config,
    run_describe,
)

_CONSOLE = Console()


def run(project_root: Path, args: argparse.Namespace) -> int:
    """Describe images and write sidecar YAML; intended before ``gengallery update``."""
    config = load_project_config(project_root)
    desc_cfg = parse_auto_describe_config(config)
    provider = build_provider(
        provider=desc_cfg.provider,
        model=desc_cfg.model,
        ollama_base_url=desc_cfg.ollama_base_url,
        openrouter_api_key=os.environ.get(ENV_OPENROUTER_API_KEY),
    )

    force = bool(getattr(args, "force", False))
    gallery = getattr(args, "gallery", None)
    extra_prompt = getattr(args, "prompt", None)

    _CONSOLE.print()
    _CONSOLE.print(
        f"[bold cyan]Auto-describe[/]  provider={desc_cfg.provider}  model={desc_cfg.model}"
        + ("  [yellow]--force[/]" if force else "")
        + ("  [yellow]--prompt[/]" if extra_prompt and str(extra_prompt).strip() else "")
    )

    os.chdir(project_root)
    result = run_describe(
        project_root,
        config,
        force=force,
        gallery_filter=gallery,
        extra_prompt=extra_prompt,
        provider=provider,
        console=_CONSOLE,
    )

    _CONSOLE.print()
    _CONSOLE.print(
        f"  [green]{result.written}[/green] written"
        f"  [dim]·[/dim]  [yellow]{result.skipped}[/yellow] skipped"
        f"  [dim]·[/dim]  [red]{result.failed}[/red] failed"
        f"  [dim]·[/dim]  {result.total} total"
    )
    if result.errors:
        for path, err in result.errors:
            _CONSOLE.print(f"  [red]✗[/red] {path}: {err}")
        return EXIT_USER_ERROR
    return EXIT_SUCCESS
