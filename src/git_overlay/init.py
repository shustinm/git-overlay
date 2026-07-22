"""Implementation of `git overlay init`."""

from pathlib import Path
import subprocess
import stat

import click

from git_overlay.git_utils import find_common_dir, OverlayError
from git_overlay.core import sync


POST_CHECKOUT_HOOK = """\
#!/bin/sh
# git-overlay: sync only when a new worktree is created (post-checkout $1 is all-zero)
[ "$3" = "1" ] && [ "$1" = "0000000000000000000000000000000000000000" ] || exit 0
git overlay sync --safe 2>/dev/null || true
"""

POST_CHECKOUT_SNIPPET = """\
# git-overlay: sync only when a new worktree is created (post-checkout $1 is all-zero)
[ "$3" = "1" ] && [ "$1" = "0000000000000000000000000000000000000000" ] || exit 0
git overlay sync --safe 2>/dev/null || true
"""

POST_COMMIT_HOOK = """\
#!/bin/sh
# auto-sync after overlay changes
git overlay sync --safe 2>/dev/null || true
"""


def _make_executable(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _init_overlay_repo(overlay: Path, remote: str | None) -> None:
    """Initialize the overlay as a git repo."""
    overlay.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=overlay, check=True, capture_output=True)

    # Create submodules directory
    (overlay / "submodules").mkdir(exist_ok=True)
    (overlay / "submodules" / ".gitkeep").touch()

    # Install post-commit hook on the overlay repo
    hooks_dir = overlay / ".git" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    post_commit = hooks_dir / "post-commit"
    post_commit.write_text(POST_COMMIT_HOOK)
    _make_executable(post_commit)

    # Initial commit
    subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial overlay structure"],
        cwd=overlay,
        check=True,
        capture_output=True,
    )

    if remote:
        subprocess.run(
            ["git", "remote", "add", "origin", remote],
            cwd=overlay,
            check=True,
            capture_output=True,
        )
        click.echo(f"Remote set to: {remote}")
        click.echo("Push with: git -C .git/overlay push -u origin main")


def _install_primary_hook(common_dir: Path) -> None:
    """Install post-checkout hook in the primary repo."""
    hooks_dir = common_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    post_checkout = hooks_dir / "post-checkout"

    if post_checkout.exists():
        existing = post_checkout.read_text()
        if "git overlay sync" in existing and "0000000000000000000000000000000000000000" in existing:
            click.echo("Primary repo post-checkout hook already contains overlay sync.")
            return

        click.echo("A post-checkout hook already exists in the primary repo.")
        choice = click.prompt(
            "How to proceed?",
            type=click.Choice(["append", "snippet"]),
            default="snippet",
        )
        if choice == "append":
            with post_checkout.open("a") as f:
                f.write("\n")
                f.write(POST_CHECKOUT_SNIPPET)
            _make_executable(post_checkout)
            click.echo("Appended overlay sync to existing post-checkout hook.")
        else:
            click.echo("\nAdd this to your hook management system:")
            for line in POST_CHECKOUT_SNIPPET.strip().splitlines():
                click.echo(f"  {line}")
    else:
        post_checkout.write_text(POST_CHECKOUT_HOOK)
        _make_executable(post_checkout)
        click.echo("Installed post-checkout hook in primary repo.")


@click.command("init")
@click.option("--remote", default=None, help="Remote URL for the overlay repo.")
def init_command(remote: str | None) -> None:
    """Initialize the overlay repo inside .git/overlay/."""
    try:
        common_dir = find_common_dir()
    except OverlayError as e:
        raise click.ClickException(str(e))

    overlay = common_dir / "overlay"

    if (overlay / ".git").exists():
        raise click.ClickException(
            f"Overlay already initialized at {overlay}\n"
            "Use 'git overlay sync' to update symlinks."
        )

    click.echo(f"Initializing overlay repo at: {overlay}")
    _init_overlay_repo(overlay, remote)
    _install_primary_hook(common_dir)

    click.echo("Running initial sync...")
    sync(conflict_mode="safe")

    click.echo("\nOverlay initialized successfully!")
    click.echo("Next steps:")
    click.echo("  git overlay add <file>       — add a personal file to the overlay")
    click.echo("  git overlay add-module <url>  — add a skills/config submodule")
    click.echo("  git overlay map-module <name> — add mappings to an existing submodule")
