"""Implementation of `git overlay add`, `add-module`, and `map-module`."""

from pathlib import Path
import os
import shutil
import subprocess

import click

from git_overlay.git_utils import find_overlay_repo, get_toplevel, OverlayError
from git_overlay.core import sync
from git_overlay.modules import (
    commit_overlay_changes,
    create_module_shims,
    resolve_submodule_dir,
)


@click.command("add")
@click.argument("file", type=click.Path(exists=True))
def add_command(file: str) -> None:
    """Move a file from the worktree into the overlay and replace with a symlink."""
    path = Path(file)
    # Resolve only the parent directories: the final component may be a
    # symlink, which must be moved intact rather than followed.
    file_path = path.parent.resolve() / path.name
    toplevel = get_toplevel()
    overlay = find_overlay_repo()

    try:
        rel = file_path.relative_to(toplevel)
    except ValueError:
        raise click.ClickException(
            f"{file_path} is not inside the current worktree ({toplevel})"
        )

    dest = overlay / rel
    if dest.exists() or dest.is_symlink():
        raise click.ClickException(f"{rel} already exists in the overlay")

    # Move file into overlay
    dest.parent.mkdir(parents=True, exist_ok=True)
    if file_path.is_symlink():
        _move_symlink(file_path, dest, rel)
    elif file_path.is_dir():
        shutil.copytree(file_path, dest)
        shutil.rmtree(file_path)
    else:
        shutil.move(str(file_path), str(dest))

    click.echo(f"Moved {rel} into overlay")

    # Commit to overlay repo
    subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", f"Add {rel}"],
        cwd=overlay,
        check=True,
        capture_output=True,
    )
    click.echo(f"Committed to overlay repo")

    # Sync will create symlinks in all worktrees
    sync(conflict_mode="force")


def _move_symlink(link: Path, dest: Path, rel: Path) -> None:
    """Move a symlink into the overlay, keeping it a symlink (never following it).

    A relative target is interpreted relative to the link's directory. After
    the move it resolves relative to the overlay, where managed worktree
    paths are usually mirrored (e.g. a link to .cursor finds the overlay's
    own .cursor). If the relative target does not resolve from the overlay,
    pin the link to the absolute target it had in the worktree so it does
    not dangle.
    """
    link_target = os.readlink(link)
    if not os.path.isabs(link_target):
        from_overlay = dest.parent / link_target
        if not from_overlay.exists():
            absolute = (link.parent / link_target).resolve()
            click.echo(
                f"Note: target of {rel} does not exist in the overlay; "
                f"pinning to absolute path {absolute}",
                err=True,
            )
            link_target = str(absolute)
    dest.symlink_to(link_target)
    link.unlink()


@click.command("add-module")
@click.argument("url")
@click.option(
    "--map", "mappings",
    multiple=True,
    required=True,
    help="Mapping in the form src:dst (e.g. .cursor/skills:.cursor/skills/triage-master)",
)
def add_module_command(url: str, mappings: tuple[str, ...]) -> None:
    """Add a git submodule to the overlay with symlink mappings."""
    overlay = find_overlay_repo()

    # Derive module name from URL
    name = url.rstrip("/").rsplit("/", 1)[-1]
    if name.endswith(".git"):
        name = name[:-4]

    submodule_path = Path("submodules") / name
    abs_submodule_path = overlay / submodule_path

    if abs_submodule_path.exists():
        raise click.ClickException(f"Submodule '{name}' already exists in overlay")

    # Add as git submodule
    click.echo(f"Adding submodule: {name}")
    result = subprocess.run(
        ["git", "submodule", "add", url, str(submodule_path)],
        cwd=overlay,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise click.ClickException(f"Failed to add submodule: {result.stderr.strip()}")

    create_module_shims(overlay, abs_submodule_path, mappings)

    commit_overlay_changes(
        overlay,
        f"Add submodule: {name}\n\nMappings: {', '.join(mappings)}",
    )
    click.echo("Committed submodule and shims to overlay repo")

    sync(conflict_mode="safe")


@click.command("map-module")
@click.argument("module")
@click.option(
    "--map", "mappings",
    multiple=True,
    required=True,
    help="Mapping in the form src:dst (e.g. orion/commands:.cursor/commands/private)",
)
@click.option(
    "--force",
    is_flag=True,
    help="Replace an existing shim at dst if it points elsewhere",
)
def map_module_command(
    module: str,
    mappings: tuple[str, ...],
    force: bool,
) -> None:
    """Add or update symlink mappings for an existing overlay submodule."""
    overlay = find_overlay_repo()
    submodule_dir = resolve_submodule_dir(overlay, module)
    name = submodule_dir.name

    click.echo(f"Mapping submodule: {name}")
    applied = create_module_shims(
        overlay, submodule_dir, mappings, replace=force,
    )
    if not applied:
        click.echo("No shim changes")
        return

    commit_overlay_changes(
        overlay,
        f"Map submodule: {name}\n\nMappings: {', '.join(applied)}",
    )
    click.echo("Committed shims to overlay repo")

    sync(conflict_mode="safe")
