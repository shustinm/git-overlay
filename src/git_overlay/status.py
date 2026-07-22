"""Implementation of `git overlay status`."""

from pathlib import Path
import os
import subprocess

import click

from git_overlay.git_utils import find_overlay_repo, list_worktrees, find_common_dir
from git_overlay.core import collect_overlay_entries, compute_relative_symlink


@click.command("status")
def status_command() -> None:
    """Show overlay status: linked files, stale links, submodule state."""
    overlay = find_overlay_repo()
    worktrees = list_worktrees()
    entries = collect_overlay_entries(overlay)

    click.echo(f"Overlay: {overlay}")
    click.echo(f"Worktrees: {len(worktrees)}")
    click.echo()

    # Overlay entries
    click.echo(f"Overlay entries ({len(entries)}):")
    for entry in entries:
        source = overlay / entry
        if source.is_symlink():
            target = os.readlink(source)
            click.echo(f"  {entry} (shim -> {target})")
        else:
            click.echo(f"  {entry}")

    # Submodules
    click.echo()
    submodules_dir = overlay / "submodules"
    submodules = [
        d for d in submodules_dir.iterdir()
        if d.is_dir() and d.name != ".gitkeep"
    ] if submodules_dir.exists() else []

    if submodules:
        click.echo(f"Submodules ({len(submodules)}):")
        for sub in sorted(submodules):
            # Get submodule status
            result = subprocess.run(
                ["git", "submodule", "status", str(sub.relative_to(overlay))],
                cwd=overlay,
                capture_output=True,
                text=True,
            )
            status_char = result.stdout[0] if result.stdout else "?"
            status_map = {" ": "up-to-date", "+": "modified", "-": "not initialized", "?": "unknown"}
            click.echo(f"  {sub.name}: {status_map.get(status_char, status_char)}")
    else:
        click.echo("Submodules: none")

    # Symlink health per worktree
    click.echo()
    click.echo("Symlink health:")
    for wt in worktrees:
        ok = 0
        stale = 0
        missing = 0
        for entry in entries:
            target = wt / entry
            source = overlay / entry
            expected_rel = compute_relative_symlink(source, target)

            if target.is_symlink():
                actual = Path(os.readlink(target))
                if actual == expected_rel:
                    ok += 1
                else:
                    stale += 1
            elif target.exists():
                stale += 1
            else:
                missing += 1

        parts = []
        if ok:
            parts.append(f"{ok} ok")
        if stale:
            parts.append(f"{stale} stale")
        if missing:
            parts.append(f"{missing} missing")
        click.echo(f"  {wt.name}: {', '.join(parts) or 'empty'}")
