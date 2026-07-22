"""Tests for git_utils module."""

from pathlib import Path
import subprocess

import pytest

from git_overlay.git_utils import (
    find_common_dir,
    find_overlay_repo,
    list_worktrees,
    get_toplevel,
    NotInGitRepo,
    OverlayNotInitialized,
)


def test_find_common_dir(git_repo: Path) -> None:
    common = find_common_dir(cwd=git_repo)
    assert common == git_repo / ".git"


def test_find_common_dir_from_worktree(git_repo_with_worktree: tuple[Path, Path]) -> None:
    main, worktree = git_repo_with_worktree
    common_from_main = find_common_dir(cwd=main)
    common_from_wt = find_common_dir(cwd=worktree)
    assert common_from_main == common_from_wt
    assert common_from_main == main / ".git"


def test_find_common_dir_not_git(tmp_path: Path) -> None:
    with pytest.raises(NotInGitRepo):
        find_common_dir(cwd=tmp_path)


def test_find_overlay_repo_not_initialized(git_repo: Path) -> None:
    with pytest.raises(OverlayNotInitialized):
        find_overlay_repo(cwd=git_repo)


def test_find_overlay_repo_after_init(git_repo: Path) -> None:
    overlay = git_repo / ".git" / "overlay"
    overlay.mkdir()
    subprocess.run(["git", "init"], cwd=overlay, check=True, capture_output=True)
    result = find_overlay_repo(cwd=git_repo)
    assert result == overlay


def test_list_worktrees_single(git_repo: Path) -> None:
    worktrees = list_worktrees(cwd=git_repo)
    assert worktrees == [git_repo]


def test_list_worktrees_multiple(git_repo_with_worktree: tuple[Path, Path]) -> None:
    main, worktree = git_repo_with_worktree
    worktrees = list_worktrees(cwd=main)
    assert main in worktrees
    assert worktree in worktrees
    assert len(worktrees) == 2


def test_get_toplevel(git_repo: Path) -> None:
    subdir = git_repo / "sub"
    subdir.mkdir()
    assert get_toplevel(cwd=subdir) == git_repo
