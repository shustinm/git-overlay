"""Shared test fixtures for git-overlay tests."""

from pathlib import Path
import subprocess

import pytest


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """Create a bare-bones git repo with an initial commit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("# Test Repo")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    return repo


@pytest.fixture
def git_repo_with_worktree(git_repo: Path) -> tuple[Path, Path]:
    """Create a git repo with one additional worktree."""
    worktree = git_repo.parent / "worktree-1"
    subprocess.run(
        ["git", "worktree", "add", str(worktree), "-b", "feature"],
        cwd=git_repo,
        check=True,
        capture_output=True,
    )
    return git_repo, worktree
