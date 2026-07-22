"""Submodule shim mapping helpers."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import click


def parse_mapping(mapping: str) -> tuple[str, str]:
    if ":" not in mapping:
        raise click.ClickException(
            f"Invalid mapping '{mapping}'. Use format src:dst "
            "(e.g. orion/skills:.cursor/skills/private)"
        )
    src, dst = mapping.split(":", 1)
    if not src or not dst:
        raise click.ClickException(
            f"Invalid mapping '{mapping}': src and dst must be non-empty"
        )
    return src, dst


def resolve_submodule_dir(overlay: Path, name: str) -> Path:
    name = name.removeprefix("submodules/")
    path = overlay / "submodules" / name
    if not path.is_dir():
        raise click.ClickException(
            f"Submodule '{name}' not found under {overlay / 'submodules'}/"
        )
    return path


def create_module_shims(
    overlay: Path,
    submodule_dir: Path,
    mappings: tuple[str, ...],
    *,
    replace: bool = False,
) -> list[str]:
    """Create overlay shims. Returns mappings that were created or replaced."""
    applied: list[str] = []
    for mapping in mappings:
        src, dst = parse_mapping(mapping)
        src_path = submodule_dir / src
        shim_path = overlay / dst

        if not src_path.exists():
            click.echo(f"  WARNING: {src} does not exist in submodule (yet)", err=True)

        rel_target = Path(os.path.relpath(src_path, shim_path.parent))

        if shim_path.is_symlink() or shim_path.exists():
            if shim_path.is_symlink() and os.readlink(shim_path) == str(rel_target):
                click.echo(f"  Skip (unchanged): {dst}")
                continue
            if not replace:
                raise click.ClickException(
                    f"Shim already exists at {dst}. Use --force to replace."
                )
            shim_path.unlink()

        shim_path.parent.mkdir(parents=True, exist_ok=True)
        shim_path.symlink_to(rel_target)
        click.echo(f"  Shim: {dst} -> {rel_target}")
        applied.append(mapping)
    return applied


def commit_overlay_changes(overlay: Path, message: str) -> None:
    subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
    result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=overlay,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        combined = result.stdout + result.stderr
        if "nothing to commit" in combined.lower():
            click.echo("No changes to commit")
            return
        raise click.ClickException(f"Failed to commit: {result.stderr.strip()}")
