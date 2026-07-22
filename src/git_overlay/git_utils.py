"""Git helper utilities for discovering repos, worktrees, and the overlay."""

from pathlib import Path
import subprocess


class OverlayError(Exception):
    """Base exception for git-overlay errors."""


class NotInGitRepo(OverlayError):
    """Raised when not inside a git repository."""


class OverlayNotInitialized(OverlayError):
    """Raised when the overlay repo has not been initialized."""


def _run_git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise OverlayError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def find_common_dir(cwd: Path | None = None) -> Path:
    """Find the shared .git/ directory (GIT_COMMON_DIR) from any worktree."""
    try:
        raw = _run_git("rev-parse", "--git-common-dir", cwd=cwd)
    except OverlayError:
        raise NotInGitRepo("Not inside a git repository")
    path = Path(raw)
    if not path.is_absolute():
        path = (cwd or Path.cwd()) / path
    return path.resolve()


def find_overlay_repo(cwd: Path | None = None) -> Path:
    """Find the overlay repo at .git/overlay/. Raises if not initialized."""
    common = find_common_dir(cwd)
    overlay = common / "overlay"
    if not (overlay / ".git").exists():
        raise OverlayNotInitialized(
            f"Overlay not initialized. Run 'git overlay init' first.\n"
            f"Expected at: {overlay}"
        )
    return overlay


def list_worktrees(cwd: Path | None = None) -> list[Path]:
    """List all worktree paths for the current repo."""
    raw = _run_git("worktree", "list", "--porcelain", cwd=cwd)
    worktrees: list[Path] = []
    for line in raw.splitlines():
        if line.startswith("worktree "):
            worktrees.append(Path(line.removeprefix("worktree ")))
    return worktrees


def get_toplevel(cwd: Path | None = None) -> Path:
    """Get the toplevel directory of the current worktree."""
    raw = _run_git("rev-parse", "--show-toplevel", cwd=cwd)
    return Path(raw)
