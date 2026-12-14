from __future__ import annotations

from pathlib import Path

import pytest
from helpers import init_repo, run_git

from devflow.git import (
    GitError,
    current_branch,
    repository_root,
    resolve_base_branch,
    resolve_commit,
)


def test_repository_root_resolves_from_a_subdirectory(repo: Path) -> None:
    nested = repo / "src" / "nested"
    nested.mkdir(parents=True)

    assert repository_root(nested) == repo.resolve()


def test_repository_root_outside_a_repository_raises(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(GitError):
        repository_root(outside)


def test_current_branch_reports_branch_and_detached_head(repo: Path) -> None:
    assert current_branch(repo) == "main"

    run_git(repo, "checkout", "--detach", "HEAD")

    assert current_branch(repo) is None


def test_resolve_commit_returns_full_sha(repo: Path) -> None:
    expected = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    short = expected[:7]

    assert resolve_commit(repo, "HEAD") == expected
    assert resolve_commit(repo, short) == expected


def test_resolve_commit_rejects_unknown_revision(repo: Path) -> None:
    with pytest.raises(GitError):
        resolve_commit(repo, "does-not-exist")


def test_auto_base_branch_prefers_origin_head(repo: Path, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--bare", str(remote))
    run_git(repo, "remote", "add", "origin", str(remote))
    run_git(repo, "push", "-u", "origin", "main")
    run_git(repo, "checkout", "-b", "develop")
    run_git(repo, "push", "-u", "origin", "develop")
    run_git(repo, "remote", "set-head", "origin", "develop")
    run_git(repo, "checkout", "main")

    assert resolve_base_branch(repo, "auto") == "develop"


def test_auto_base_branch_falls_back_to_local_main(repo: Path) -> None:
    assert resolve_base_branch(repo, "auto") == "main"


def test_auto_base_branch_skips_origin_head_that_does_not_resolve(repo: Path) -> None:
    run_git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")

    assert resolve_base_branch(repo, "auto") == "main"


def test_auto_base_branch_falls_back_to_local_master(tmp_path: Path) -> None:
    master_repo = init_repo(tmp_path / "master-repo", branch="master")

    assert resolve_base_branch(master_repo, "auto") == "master"


def test_auto_base_branch_fails_when_no_candidate_exists(tmp_path: Path) -> None:
    work_repo = init_repo(tmp_path / "work-repo", branch="work")

    with pytest.raises(GitError) as exc_info:
        resolve_base_branch(work_repo, "auto")

    assert "Base branch" in str(exc_info.value)


def test_explicit_base_branch_overrides_auto(repo: Path) -> None:
    run_git(repo, "branch", "trunk")

    assert resolve_base_branch(repo, "trunk") == "trunk"


def test_explicit_base_branch_must_exist(repo: Path) -> None:
    with pytest.raises(GitError) as exc_info:
        resolve_base_branch(repo, "missing-branch")

    assert "missing-branch" in str(exc_info.value)
