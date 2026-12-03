"""Core sync logic: walk overlay, create symlinks, manage .git/info/exclude."""

from pathlib import Path
import os

import click

from git_overlay.git_utils import find_common_dir, find_overlay_repo, list_worktrees


EXCLUDE_BEGIN = "# --- git-overlay managed (do not edit) ---"
EXCLUDE_END = "# --- end git-overlay ---"

UNIGNORE_BEGIN = "# --- git-overlay search un-ignore (do not edit) ---"
UNIGNORE_END = "# --- end git-overlay search ---"
UNIGNORE_NOTE = (
    "# Symlinked overlay entries need fd -L / rg --follow when searching from repo root."
)

SEARCH_IGNORE_FILES = (".rgignore", ".ignore", ".fdignore")

IGNORED_PATHS = {".git", "submodules"}

SYNC_MANIFEST = "git-overlay-sync-paths"


type ConflictMode = str  # "safe" | "prompt" | "force"


def collect_overlay_entries(overlay: Path) -> list[Path]:
    """Walk the overlay tree and collect entries to symlink.

    Returns relative paths within the overlay. For directories that are symlinks
    (shims), we treat them as leaf entries (directory-level symlink). For regular
    directories, we recurse. For regular files, they are leaf entries.
    """
    entries: list[Path] = []
    _walk(overlay, overlay, entries)
    return entries


def _walk(root: Path, current: Path, entries: list[Path]) -> None:
    for item in sorted(current.iterdir()):
        rel = item.relative_to(root)
        if rel.parts[0] in IGNORED_PATHS:
            continue
        if item.is_symlink():
            # Shim symlink (directory or file) — treat as leaf
            entries.append(rel)
        elif item.is_dir():
            _walk(root, item, entries)
        elif item.is_file():
            entries.append(rel)


def compute_relative_symlink(source: Path, target: Path) -> Path:
    """Compute the relative path from target's parent to source.

    source: the actual file/dir in the overlay
    target: where the symlink will be created in the worktree
    """
    return Path(os.path.relpath(source, target.parent))


def create_symlink(
    source: Path,
    target: Path,
    conflict_mode: ConflictMode,
) -> bool:
    """Create a symlink at target pointing to source (via relative path).

    Returns True if a symlink was created/updated, False if skipped.
    """
    rel = compute_relative_symlink(source, target)

    if target.is_symlink():
        existing = Path(os.readlink(target))
        if existing == rel:
            return False
        # Stale or wrong symlink
        if conflict_mode == "safe":
            click.echo(
                f"  CONFLICT (stale symlink): {target} -> {existing} (expected {rel})",
                err=True,
            )
            raise click.Abort()
        elif conflict_mode == "prompt":
            if not click.confirm(f"  Replace stale symlink {target}?"):
                return False
        target.unlink()
    elif target.exists():
        if conflict_mode == "safe":
            click.echo(f"  CONFLICT: {target} already exists (not a symlink)", err=True)
            raise click.Abort()
        elif conflict_mode == "prompt":
            if not click.confirm(f"  {target} exists. Back up and replace?"):
                return False
            backup = target.with_suffix(target.suffix + ".bak")
            click.echo(f"  Backing up {target} -> {backup}")
            target.rename(backup)
        else:
            backup = target.with_suffix(target.suffix + ".bak")
            click.echo(f"  Backing up {target} -> {backup}")
            target.rename(backup)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(rel)
    return True


def read_managed_exclude_entries(common_dir: Path) -> list[str]:
    """Return paths from the git-overlay managed section of .git/info/exclude."""
    exclude_path = common_dir / "info" / "exclude"
    if not exclude_path.exists():
        return []
    content = exclude_path.read_text()
    if EXCLUDE_BEGIN not in content or EXCLUDE_END not in content:
        return []
    section = content[
        content.index(EXCLUDE_BEGIN) + len(EXCLUDE_BEGIN) : content.index(EXCLUDE_END)
    ]
    return [line.strip() for line in section.splitlines() if line.strip()]


def read_previous_sync_paths(common_dir: Path) -> set[str]:
    """Paths last synced; manifest preferred, exclude managed section as fallback."""
    manifest = common_dir / SYNC_MANIFEST
    if manifest.exists():
        return {
            line.strip()
            for line in manifest.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        }
    return set(read_managed_exclude_entries(common_dir))


def write_sync_manifest(common_dir: Path, paths: set[str]) -> None:
    manifest = common_dir / SYNC_MANIFEST
    manifest.write_text("\n".join(sorted(paths)) + ("\n" if paths else ""))


def symlink_points_to_overlay(target: Path, overlay: Path) -> bool:
    if not target.is_symlink():
        return False
    link = Path(os.readlink(target))
    dest = link if link.is_absolute() else (target.parent / link)
    try:
        dest.resolve(strict=False).relative_to(overlay.resolve())
        return True
    except ValueError:
        return False


def _overlay_entry_for_symlink(path: Path, overlay: Path) -> str | None:
    if not path.is_symlink():
        return None
    link = Path(os.readlink(path))
    dest = link if link.is_absolute() else (path.parent / link)
    # Resolve only up to the final component. The final component may itself
    # be a shim symlink into submodules/; resolving it would report the shim's
    # source as the overlay entry and make every sync treat the shim as stale.
    dest = dest.parent.resolve() / dest.name
    try:
        return str(dest.relative_to(overlay))
    except ValueError:
        return None


def _nested_worktree_skip_dirs(wt: Path, worktrees: list[Path]) -> set[str]:
    """Directory names under wt that hold other registered worktrees."""
    skip = {".git"}
    wt_resolved = wt.resolve()
    for other in worktrees:
        if other.resolve() == wt_resolved:
            continue
        try:
            rel = other.resolve().relative_to(wt_resolved)
            if rel.parts:
                skip.add(rel.parts[0])
        except ValueError:
            pass
    return skip


def discover_stale_overlay_symlink_paths(
    worktrees: list[Path],
    overlay: Path,
    active_paths: set[str],
) -> set[str]:
    """Find symlinks whose overlay target is no longer a managed entry."""
    stale: set[str] = set()
    for wt in worktrees:
        skip_dirs = _nested_worktree_skip_dirs(wt, worktrees)
        for root, dirs, files in os.walk(wt, topdown=True):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for name in files + dirs:
                path = Path(root) / name
                overlay_entry = _overlay_entry_for_symlink(path, overlay)
                if overlay_entry is None:
                    continue
                if overlay_entry in active_paths:
                    continue
                stale.add(str(path.relative_to(wt)))
    return stale


def remove_orphan_symlinks(
    worktrees: list[Path],
    overlay: Path,
    removed_paths: set[str],
    conflict_mode: ConflictMode,
) -> int:
    """Remove worktree symlinks for overlay paths that were deleted."""
    removed_count = 0
    for wt in worktrees:
        for rel_str in sorted(removed_paths):
            target = wt / rel_str
            if not symlink_points_to_overlay(target, overlay):
                continue
            if conflict_mode == "prompt":
                if not click.confirm(f"  Remove orphan symlink {target}?"):
                    continue
            click.echo(f"  - {rel_str}")
            target.unlink()
            removed_count += 1
    return removed_count


def update_exclude_file(common_dir: Path, entries: list[str]) -> None:
    """Update .git/info/exclude with overlay-managed entries."""
    exclude_path = common_dir / "info" / "exclude"
    exclude_path.parent.mkdir(parents=True, exist_ok=True)

    if exclude_path.exists():
        content = exclude_path.read_text()
    else:
        content = ""

    # Remove existing managed section
    if EXCLUDE_BEGIN in content:
        before = content[: content.index(EXCLUDE_BEGIN)]
        after_marker = content[content.index(EXCLUDE_END) + len(EXCLUDE_END) :]
        content = before.rstrip("\n") + after_marker.lstrip("\n")

    # Build new managed section
    managed = "\n".join([EXCLUDE_BEGIN, *sorted(entries), EXCLUDE_END])

    # Append managed section
    if content and not content.endswith("\n"):
        content += "\n"
    content += managed + "\n"

    exclude_path.write_text(content)


def build_unignore_patterns(entries: list[Path]) -> list[str]:
    """Build gitignore-style negation rules so fd/rg can see overlay paths."""
    patterns: set[str] = set()
    for entry in entries:
        posix = entry.as_posix()
        patterns.add(f"!{posix}")
        parts = entry.parts
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            patterns.add(f"!{prefix}/")
            patterns.add(f"!{prefix}/**")
    return sorted(patterns)


def _update_managed_section(path: Path, begin: str, end: str, lines: list[str]) -> None:
    if path.exists():
        content = path.read_text()
    else:
        content = ""

    if begin in content:
        before = content[: content.index(begin)]
        after_marker = content[content.index(end) + len(end) :]
        content = before.rstrip("\n") + after_marker.lstrip("\n")

    managed = "\n".join([begin, UNIGNORE_NOTE, *lines, end])
    if content and not content.endswith("\n"):
        content += "\n"
    if content and not content.endswith("\n\n"):
        content += "\n"
    path.write_text(content + managed + "\n")


def update_search_ignore_files(overlay: Path, entries: list[Path]) -> None:
    """Refresh un-ignore rules in overlay search ignore files."""
    patterns = build_unignore_patterns(entries)
    for name in SEARCH_IGNORE_FILES:
        path = overlay / name
        if path.exists() or any(e.name == name for e in entries):
            _update_managed_section(path, UNIGNORE_BEGIN, UNIGNORE_END, patterns)


def sync(conflict_mode: ConflictMode = "safe") -> None:
    """Main sync: create symlinks in all worktrees, update exclude file."""
    common_dir = find_common_dir()
    overlay = find_overlay_repo()
    worktrees = list_worktrees()

    entries = collect_overlay_entries(overlay)
    current_paths = {str(e) for e in entries}
    previous_paths = read_previous_sync_paths(common_dir)
    removed_paths = (previous_paths - current_paths) | discover_stale_overlay_symlink_paths(
        worktrees, overlay, current_paths
    )

    if not entries and not removed_paths:
        click.echo("No overlay entries to sync.")
        return

    removed_count = 0
    if removed_paths:
        click.echo("Removing orphan overlay symlinks...")
        removed_count = remove_orphan_symlinks(
            worktrees, overlay, removed_paths, conflict_mode
        )

    created_count = 0
    if entries:
        for wt in worktrees:
            click.echo(f"Syncing worktree: {wt}")
            for entry in entries:
                source = overlay / entry
                target = wt / entry

                try:
                    if create_symlink(source, target, conflict_mode):
                        click.echo(f"  + {entry}")
                        created_count += 1
                except click.Abort:
                    click.echo(f"  Sync aborted. Use --force to override.", err=True)
                    raise SystemExit(1)
    elif removed_paths:
        click.echo("No overlay entries to sync.")

    update_exclude_file(common_dir, sorted(current_paths))
    update_search_ignore_files(overlay, entries)
    write_sync_manifest(common_dir, current_paths)

    parts: list[str] = []
    if created_count:
        parts.append(f"{created_count} symlinks created/updated")
    if removed_count:
        parts.append(f"{removed_count} removed")
    click.echo(f"Sync complete: {', '.join(parts) or 'no changes'}.")


@click.command("sync")
@click.option("--safe", "conflict_mode", flag_value="safe", default=True, help="Fail on conflicts (default).")
@click.option("--prompt", "conflict_mode", flag_value="prompt", help="Prompt on conflicts.")
@click.option("--force", "conflict_mode", flag_value="force", help="Back up and replace on conflicts.")
def sync_command(conflict_mode: str) -> None:
    """Create/update symlinks in all worktrees and update .git/info/exclude."""
    sync(conflict_mode)
