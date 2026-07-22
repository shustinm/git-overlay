"""Auto-install the man page so `git overlay --help` works via git's man lookup."""

from importlib import resources
from pathlib import Path
import os
import subprocess


def _man_search_paths() -> list[Path]:
    """Return directories where man(1) looks for man1/ pages, in priority order."""
    try:
        out = subprocess.run(
            ["manpath"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        if out:
            return [Path(p) for p in out.split(":")]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    raw = os.environ.get("MANPATH", "")
    if raw:
        return [Path(p) for p in raw.split(":") if p]

    return [
        Path.home() / ".local" / "share" / "man",
        Path("/usr/local/share/man"),
    ]


def _find_install_dir() -> Path | None:
    """Pick the first writable man path (or one we can mkdir)."""
    for base in _man_search_paths():
        man1 = base / "man1"
        if man1.is_dir() and os.access(man1, os.W_OK):
            return man1
        if base.is_dir() and os.access(base, os.W_OK):
            return man1  # we can create man1/ inside it
        if not base.exists():
            try:
                man1.mkdir(parents=True, exist_ok=True)
                return man1
            except OSError:
                continue
    return None


def ensure_manpage() -> None:
    """Install the bundled man page if missing or outdated. No-op on failure."""
    try:
        dest_dir = _find_install_dir()
        if dest_dir is None:
            return

        dest = dest_dir / "git-overlay.1"
        source_ref = resources.files("git_overlay") / "data" / "git-overlay.1"
        source_bytes = source_ref.read_bytes()

        if dest.exists() and dest.read_bytes() == source_bytes:
            return

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(source_bytes)
    except Exception:
        pass
