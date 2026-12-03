"""Tests for core sync logic."""

from pathlib import Path
import os
import subprocess

import pytest

from git_overlay.core import (
    collect_overlay_entries,
    compute_relative_symlink,
    create_symlink,
    update_exclude_file,
    update_search_ignore_files,
    build_unignore_patterns,
    sync,
    read_managed_exclude_entries,
    symlink_points_to_overlay,
    discover_stale_overlay_symlink_paths,
    EXCLUDE_BEGIN,
    EXCLUDE_END,
    UNIGNORE_BEGIN,
    UNIGNORE_END,
)
from git_overlay.git_utils import find_common_dir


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


class TestCollectOverlayEntries:
    def test_empty_overlay(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        entries = collect_overlay_entries(overlay)
        assert entries == []

    def test_single_file(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / ".rgignore").write_text("target/")
        entries = collect_overlay_entries(overlay)
        assert Path(".rgignore") in entries

    def test_nested_file(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / ".cursor" / "rules").mkdir(parents=True)
        (overlay / ".cursor" / "rules" / "my-rule.md").write_text("# Rule")
        entries = collect_overlay_entries(overlay)
        assert Path(".cursor/rules/my-rule.md") in entries

    def test_shim_symlink_treated_as_leaf(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        # Create a fake submodule dir
        skill_dir = overlay / "submodules" / "my-skills" / ".cursor" / "skills"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# Skill")

        # Create shim
        shim_parent = overlay / ".cursor" / "skills"
        shim_parent.mkdir(parents=True)
        shim = shim_parent / "my-skills"
        shim.symlink_to(Path("../../submodules/my-skills/.cursor/skills"))

        entries = collect_overlay_entries(overlay)
        assert Path(".cursor/skills/my-skills") in entries

    def test_ignores_dot_git(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / ".rgignore").write_text("x")
        entries = collect_overlay_entries(overlay)
        # .git dir contents should not appear
        assert not any(str(e).startswith(".git") for e in entries)

    def test_ignores_submodules_dir(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / "submodules" / "foo").mkdir(parents=True)
        (overlay / "submodules" / "foo" / "file.txt").write_text("x")
        (overlay / ".rgignore").write_text("x")
        entries = collect_overlay_entries(overlay)
        assert not any(str(e).startswith("submodules") for e in entries)


class TestComputeRelativeSymlink:
    def test_same_level(self, tmp_path: Path) -> None:
        source = tmp_path / "overlay" / "file.txt"
        target = tmp_path / "worktree" / "file.txt"
        rel = compute_relative_symlink(source, target)
        assert rel == Path("../overlay/file.txt")

    def test_nested(self, tmp_path: Path) -> None:
        source = tmp_path / ".git" / "overlay" / ".cursor" / "rules" / "r.md"
        target = tmp_path / ".cursor" / "rules" / "r.md"
        rel = compute_relative_symlink(source, target)
        assert rel == Path("../../.git/overlay/.cursor/rules/r.md")


class TestCreateSymlink:
    def test_creates_new_symlink(self, tmp_path: Path) -> None:
        source = tmp_path / "source.txt"
        source.write_text("content")
        target = tmp_path / "subdir" / "link.txt"

        created = create_symlink(source, target, "safe")
        assert created
        assert target.is_symlink()
        assert target.read_text() == "content"

    def test_skips_correct_existing_symlink(self, tmp_path: Path) -> None:
        source = tmp_path / "source.txt"
        source.write_text("content")
        target = tmp_path / "link.txt"
        rel = compute_relative_symlink(source, target)
        target.symlink_to(rel)

        created = create_symlink(source, target, "safe")
        assert not created

    def test_safe_aborts_on_conflict(self, tmp_path: Path) -> None:
        import click
        source = tmp_path / "source.txt"
        source.write_text("content")
        target = tmp_path / "link.txt"
        target.write_text("existing")

        with pytest.raises(click.Abort):
            create_symlink(source, target, "safe")

    def test_force_backs_up_and_replaces(self, tmp_path: Path) -> None:
        source = tmp_path / "source.txt"
        source.write_text("content")
        target = tmp_path / "link.txt"
        target.write_text("existing")

        created = create_symlink(source, target, "force")
        assert created
        assert target.is_symlink()
        assert target.read_text() == "content"
        assert (tmp_path / "link.txt.bak").read_text() == "existing"


class TestBuildUnignorePatterns:
    def test_cursor_shim_gets_prefix_chain(self) -> None:
        patterns = build_unignore_patterns([Path(".cursor/skills/triage-master")])
        assert "!.cursor/" in patterns
        assert "!.cursor/skills/" in patterns
        assert "!.cursor/skills/triage-master/" in patterns
        assert "!.cursor/skills/triage-master/**" in patterns

    def test_root_file(self) -> None:
        patterns = build_unignore_patterns([Path("pyrightconfig.json")])
        assert "!pyrightconfig.json" in patterns


class TestUpdateSearchIgnoreFiles:
    def test_writes_managed_section(self, tmp_path: Path) -> None:
        overlay = tmp_path / "overlay"
        overlay.mkdir()
        (overlay / ".rgignore").write_text("!.gitlab-ci.yml\n")
        update_search_ignore_files(overlay, [Path(".cursor/skills/triage-master")])

        content = (overlay / ".rgignore").read_text()
        assert "!.gitlab-ci.yml" in content
        assert UNIGNORE_BEGIN in content
        assert UNIGNORE_END in content
        assert "!.cursor/skills/triage-master/**" in content


class TestUpdateExcludeFile:
    def test_creates_exclude_file(self, tmp_path: Path) -> None:
        info_dir = tmp_path / "info"
        info_dir.mkdir()
        update_exclude_file(tmp_path, [".rgignore", "pyrightconfig.json"])

        content = (info_dir / "exclude").read_text()
        assert EXCLUDE_BEGIN in content
        assert EXCLUDE_END in content
        assert ".rgignore" in content
        assert "pyrightconfig.json" in content

    def test_preserves_existing_entries(self, tmp_path: Path) -> None:
        info_dir = tmp_path / "info"
        info_dir.mkdir()
        exclude = info_dir / "exclude"
        exclude.write_text("# my custom excludes\n*.pyc\n")

        update_exclude_file(tmp_path, [".rgignore"])

        content = exclude.read_text()
        assert "*.pyc" in content
        assert ".rgignore" in content

    def test_idempotent_update(self, tmp_path: Path) -> None:
        info_dir = tmp_path / "info"
        info_dir.mkdir()

        update_exclude_file(tmp_path, [".rgignore"])
        update_exclude_file(tmp_path, [".rgignore", "new-file"])

        content = (info_dir / "exclude").read_text()
        assert content.count(EXCLUDE_BEGIN) == 1
        assert content.count(EXCLUDE_END) == 1
        assert "new-file" in content


class TestSync:
    def test_full_sync(self, git_repo_with_worktree: tuple[Path, Path]) -> None:
        main, worktree = git_repo_with_worktree
        overlay = _init_overlay(main)
        (overlay / ".rgignore").write_text("target/\n")
        subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "add rgignore"], cwd=overlay, check=True, capture_output=True)

        os.chdir(main)
        sync(conflict_mode="safe")

        # Both worktrees should have the symlink
        assert (main / ".rgignore").is_symlink()
        assert (worktree / ".rgignore").is_symlink()
        assert "target/" in (main / ".rgignore").read_text()
        assert UNIGNORE_BEGIN in (main / ".rgignore").read_text()

        # Exclude file should be updated
        exclude = main / ".git" / "info" / "exclude"
        assert ".rgignore" in exclude.read_text()

    def test_sync_idempotent(self, git_repo_with_worktree: tuple[Path, Path]) -> None:
        main, worktree = git_repo_with_worktree
        overlay = _init_overlay(main)
        (overlay / ".rgignore").write_text("target/\n")
        subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "add rgignore"], cwd=overlay, check=True, capture_output=True)

        os.chdir(main)
        sync(conflict_mode="safe")
        # Second sync should not fail
        sync(conflict_mode="safe")

        assert (main / ".rgignore").is_symlink()
        assert (worktree / ".rgignore").is_symlink()

    def test_sync_with_shim(self, git_repo_with_worktree: tuple[Path, Path]) -> None:
        main, worktree = git_repo_with_worktree
        overlay = _init_overlay(main)

        # Simulate submodule content
        skill_dir = overlay / "submodules" / "my-skills" / ".cursor" / "skills" / "my-skills"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("# A skill")

        # Create shim
        shim_parent = overlay / ".cursor" / "skills"
        shim_parent.mkdir(parents=True)
        (shim_parent / "my-skills").symlink_to(
            Path("../../submodules/my-skills/.cursor/skills/my-skills")
        )

        subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "add shim"], cwd=overlay, check=True, capture_output=True)

        os.chdir(main)
        sync(conflict_mode="safe")

        # The worktree should have a symlink to the shim (which resolves through to submodule content)
        link = main / ".cursor" / "skills" / "my-skills"
        assert link.is_symlink()
        assert (link / "SKILL.md").read_text() == "# A skill"

    def test_sync_removes_deleted_overlay_file(
        self, git_repo_with_worktree: tuple[Path, Path]
    ) -> None:
        main, worktree = git_repo_with_worktree
        overlay = _init_overlay(main)
        (overlay / ".ripgreprc").write_text("--no-config\n")
        (overlay / ".rgignore").write_text("target/\n")
        subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "add configs"],
            cwd=overlay,
            check=True,
            capture_output=True,
        )

        os.chdir(main)
        sync(conflict_mode="safe")
        assert (main / ".ripgreprc").is_symlink()
        assert (worktree / ".ripgreprc").is_symlink()

        (overlay / ".ripgreprc").unlink()
        subprocess.run(["git", "add", "."], cwd=overlay, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "remove ripgreprc"],
            cwd=overlay,
            check=True,
            capture_output=True,
        )

        # Simulate prior sync that updated exclude but left symlinks (old behavior).
        common = find_common_dir()
        update_exclude_file(common, [".rgignore"])

        sync(conflict_mode="safe")

        assert not (main / ".ripgreprc").exists()
        assert not (worktree / ".ripgreprc").exists()
        assert (main / ".rgignore").is_symlink()
        assert ".ripgreprc" not in read_managed_exclude_entries(common)


class TestSymlinkPointsToOverlay:
    def test_detects_overlay_symlink(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        source = overlay / ".ripgreprc"
        source.write_text("x")
        target = git_repo / ".ripgreprc"
        rel = compute_relative_symlink(source, target)
        target.symlink_to(rel)
        assert symlink_points_to_overlay(target, overlay)


class TestDiscoverStaleOverlaySymlinks:
    def test_keeps_symlinks_for_active_overlay_entries(self, tmp_path: Path) -> None:
        overlay = tmp_path / "overlay"
        overlay.mkdir()
        (overlay / ".rgignore").write_text("target/\n")

        main = tmp_path / "main"
        nested = main / ".worktrees" / "feature"
        nested.mkdir(parents=True)
        main.mkdir(exist_ok=True)

        for wt in (main, nested):
            link = wt / ".rgignore"
            link.symlink_to(os.path.relpath(overlay / ".rgignore", wt))

        active = {".rgignore"}
        stale = discover_stale_overlay_symlink_paths(
            [main, nested], overlay, active
        )
        assert stale == set()

    def test_finds_removed_overlay_target(self, tmp_path: Path) -> None:
        overlay = tmp_path / "overlay"
        overlay.mkdir()

        wt = tmp_path / "wt"
        wt.mkdir()
        link = wt / ".ripgreprc"
        # Broken symlink into overlay path that is not managed
        link.symlink_to("../overlay/.ripgreprc")

        stale = discover_stale_overlay_symlink_paths([wt], overlay, set())
        assert stale == {".ripgreprc"}

    def test_shim_chain_not_reported_stale(self, tmp_path: Path) -> None:
        """A worktree link whose overlay entry is itself a shim symlink into
        submodules/ must not be flagged stale.

        Regression: resolving the whole chain reported the submodule source
        path as the overlay entry, so every sync removed and recreated every
        shim symlink in every worktree.
        """
        overlay = tmp_path / "overlay"
        (overlay / "submodules" / "skills-pack").mkdir(parents=True)
        shim = overlay / ".cursor" / "skills"
        shim.mkdir(parents=True)
        (shim / "private").symlink_to("../../submodules/skills-pack")

        wt = tmp_path / "wt"
        wt.mkdir()
        link = wt / ".cursor" / "skills" / "private"
        link.parent.mkdir(parents=True)
        link.symlink_to(os.path.relpath(shim / "private", link.parent))

        active = {".cursor/skills/private"}
        stale = discover_stale_overlay_symlink_paths([wt], overlay, active)
        assert stale == set()
