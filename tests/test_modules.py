"""Tests for submodule mapping helpers."""

from pathlib import Path
import os
import subprocess

import pytest
import click

from git_overlay.modules import (
    parse_mapping,
    resolve_submodule_dir,
    create_module_shims,
)


def _init_overlay(git_repo: Path) -> Path:
    overlay = git_repo / ".git" / "overlay"
    overlay.mkdir(parents=True)
    subprocess.run(["git", "init"], cwd=overlay, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@test.com"],
        cwd=overlay,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=overlay,
        check=True,
        capture_output=True,
    )
    (overlay / "submodules").mkdir()
    return overlay


class TestParseMapping:
    def test_valid(self) -> None:
        assert parse_mapping("orion/skills:.cursor/skills/private") == (
            "orion/skills",
            ".cursor/skills/private",
        )

    def test_no_colon(self) -> None:
        with pytest.raises(click.ClickException, match="Invalid mapping"):
            parse_mapping("bad")

    def test_empty_dst(self) -> None:
        with pytest.raises(click.ClickException, match="non-empty"):
            parse_mapping("src:")


class TestResolveSubmoduleDir:
    def test_by_name(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / "submodules" / "cursor-files").mkdir(parents=True)
        assert resolve_submodule_dir(overlay, "cursor-files") == (
            overlay / "submodules" / "cursor-files"
        )

    def test_with_prefix(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        (overlay / "submodules" / "cursor-files").mkdir(parents=True)
        assert resolve_submodule_dir(overlay, "submodules/cursor-files") == (
            overlay / "submodules" / "cursor-files"
        )

    def test_missing(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        with pytest.raises(click.ClickException, match="not found"):
            resolve_submodule_dir(overlay, "nope")


class TestCreateModuleShims:
    def test_creates_shim(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        sub = overlay / "submodules" / "cursor-files"
        cmd = sub / "orion" / "commands"
        cmd.mkdir(parents=True)
        (cmd / "foo.md").write_text("cmd")

        applied = create_module_shims(
            overlay,
            sub,
            ("orion/commands:.cursor/commands/private",),
        )
        assert applied == ["orion/commands:.cursor/commands/private"]
        shim = overlay / ".cursor" / "commands" / "private"
        assert shim.is_symlink()
        assert os.readlink(shim) == "../../submodules/cursor-files/orion/commands"
        assert (shim / "foo.md").read_text() == "cmd"

    def test_skips_unchanged(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        sub = overlay / "submodules" / "cursor-files"
        (sub / "orion" / "skills").mkdir(parents=True)

        mapping = ("orion/skills:.cursor/skills/private",)
        assert create_module_shims(overlay, sub, mapping) == list(mapping)
        assert create_module_shims(overlay, sub, mapping) == []

    def test_existing_without_force_raises(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        sub = overlay / "submodules" / "cursor-files"
        (sub / "a").mkdir(parents=True)
        (sub / "b").mkdir(parents=True)
        shim = overlay / ".cursor" / "x"
        shim.parent.mkdir(parents=True)
        shim.symlink_to(Path("../../submodules/cursor-files/a"))

        with pytest.raises(click.ClickException, match="already exists"):
            create_module_shims(
                overlay, sub, ("b:.cursor/x",), replace=False,
            )

    def test_replace_with_force(self, git_repo: Path) -> None:
        overlay = _init_overlay(git_repo)
        sub = overlay / "submodules" / "cursor-files"
        (sub / "a").mkdir(parents=True)
        (sub / "b").mkdir(parents=True)
        shim = overlay / ".cursor" / "x"
        shim.parent.mkdir(parents=True)
        shim.symlink_to(Path("../../submodules/cursor-files/a"))

        applied = create_module_shims(
            overlay, sub, ("b:.cursor/x",), replace=True,
        )
        assert applied == ["b:.cursor/x"]
        assert os.readlink(shim) == "../submodules/cursor-files/b"
