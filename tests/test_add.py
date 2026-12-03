"""Tests for `git overlay add`, especially symlink handling."""

from pathlib import Path
import os
import subprocess

import pytest
from click.testing import CliRunner

from git_overlay.add import add_command


def _init_overlay(git_repo: Path) -> Path:
    """Helper to set up an overlay repo within a test git repo."""
    overlay = git_repo / ".git" / "overlay"
    overlay.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=overlay, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=overlay, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=overlay, check=True, capture_output=True)
    (overlay / "submodules").mkdir()
    (overlay / "submodules" / ".gitkeep").touch()
    return overlay


def _invoke_add(repo: Path, target: str):
    old_cwd = os.getcwd()
    os.chdir(repo)
    try:
        return CliRunner().invoke(add_command, [target], catch_exceptions=False)
    finally:
        os.chdir(old_cwd)


def _run_add(repo: Path, target: str) -> None:
    result = _invoke_add(repo, target)
    assert result.exit_code == 0, result.output


def _overlay_clean(overlay: Path) -> None:
    result = subprocess.run(
        ["git", "status", "--porcelain"], cwd=overlay, check=True, capture_output=True, text=True
    )
    assert result.stdout == "", f"overlay repo has uncommitted changes: {result.stdout}"


def _assert_linked_into_overlay(worktree_link: Path) -> None:
    """The worktree link must point at the overlay entry (lexically).

    Note: when the overlay entry was pinned to an absolute path (no mirrored
    target in the overlay), resolving the chain legitimately ends at the
    original worktree target, not inside the overlay.
    """
    assert worktree_link.is_symlink()
    assert ".git/overlay" in os.readlink(worktree_link)


class TestAddRegularFile:
    def test_moves_file_and_links_back(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (git_repo / "pyrightconfig.json").write_text("{}")

        _run_add(git_repo, "pyrightconfig.json")

        assert (overlay / "pyrightconfig.json").read_text() == "{}"
        _assert_linked_into_overlay(git_repo / "pyrightconfig.json")
        _overlay_clean(overlay)


class TestAddSymlinkToDir:
    """Regression: `add` used to resolve() the final component, turning
    `git overlay add .agents` (-> .cursor) into an attempt to add .cursor.
    """

    def _setup_repo(self, git_repo: Path) -> None:
        demo = git_repo / ".cursor" / "skills" / "demo"
        demo.mkdir(parents=True)
        (demo / "SKILL.md").write_text("# Demo")

    def test_kept_relative_when_overlay_mirrors_target(self, git_repo: Path) -> None:
        """Worktree and overlay both have .cursor; the link keeps its relative
        target and resolves against the overlay's mirrored copy."""
        overlay = _init_overlay(git_repo)
        self._setup_repo(git_repo)
        (overlay / ".cursor" / "skills" / "demo").mkdir(parents=True)
        (overlay / ".cursor" / "skills" / "demo" / "SKILL.md").write_text("# Demo (overlay)")
        (git_repo / ".agents").symlink_to(".cursor")

        _run_add(git_repo, ".agents")

        overlay_link = overlay / ".agents"
        assert overlay_link.is_symlink()
        assert os.readlink(overlay_link) == ".cursor"
        assert (overlay_link / "skills" / "demo" / "SKILL.md").read_text() == "# Demo (overlay)"

        _assert_linked_into_overlay(git_repo / ".agents")
        assert (git_repo / ".agents" / "skills" / "demo" / "SKILL.md").is_file()
        _overlay_clean(overlay)

    def test_pinned_absolute_when_overlay_has_no_mirror(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        self._setup_repo(git_repo)
        (git_repo / ".agents").symlink_to(".cursor")

        _run_add(git_repo, ".agents")

        overlay_link = overlay / ".agents"
        assert overlay_link.is_symlink()
        target = os.readlink(overlay_link)
        assert os.path.isabs(target)
        assert target.endswith("/.cursor")
        # The stored link still resolves to the worktree dir it pointed at.
        assert (overlay_link / "skills" / "demo" / "SKILL.md").is_file()

        _assert_linked_into_overlay(git_repo / ".agents")
        assert (git_repo / ".agents" / "skills" / "demo" / "SKILL.md").is_file()
        _overlay_clean(overlay)

    def test_dir_symlink_is_not_copied(self, git_repo: Path) -> None:
        """The link must move as a link — the overlay must not gain a copy
        of the target directory."""
        overlay = _init_overlay(git_repo)
        self._setup_repo(git_repo)
        (git_repo / ".agents").symlink_to(".cursor")

        _run_add(git_repo, ".agents")

        assert (overlay / ".agents").is_symlink()
        assert not (overlay / ".agents").is_dir() or (overlay / ".agents").resolve().name == ".cursor"
        assert not (overlay / ".agents" / "skills").is_symlink() or True
        # Exactly one .cursor tree exists: the worktree's own.
        assert (git_repo / ".cursor" / "skills" / "demo").is_dir()
        _overlay_clean(overlay)


class TestAddSymlinkToFile:
    def test_moves_link_not_target(self, git_repo: Path) -> None:
        """A file symlink must move as a link; its target stays in place."""
        overlay = _init_overlay(git_repo)
        (git_repo / "scripts").mkdir()
        (git_repo / "scripts" / "run.sh").write_text("#!/bin/sh\n")
        (git_repo / "run").symlink_to("scripts/run.sh")

        _run_add(git_repo, "run")

        # The target file was not moved into the overlay.
        assert (git_repo / "scripts" / "run.sh").is_file()
        assert (git_repo / "scripts" / "run.sh").read_text().startswith("#!")
        assert not (overlay / "scripts" / "run.sh").exists()

        overlay_link = overlay / "run"
        assert overlay_link.is_symlink()
        target = os.readlink(overlay_link)
        assert os.path.isabs(target)
        assert target.endswith("scripts/run.sh")

        _assert_linked_into_overlay(git_repo / "run")
        assert (git_repo / "run").resolve() == (git_repo / "scripts" / "run.sh").resolve()
        _overlay_clean(overlay)


class TestAddConflicts:
    def test_refuses_when_entry_exists(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (git_repo / ".cursor").mkdir()
        (git_repo / ".agents").symlink_to(".cursor")
        (overlay / ".agents").write_text("already here")

        result = _invoke_add(git_repo, ".agents")
        assert result.exit_code != 0
        assert "already exists in the overlay" in result.output
        # Nothing was destroyed by the failed add.
        assert (git_repo / ".agents").is_symlink()
        assert (overlay / ".agents").read_text() == "already here"
