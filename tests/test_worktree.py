from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import init_repo, run_git

from devflow import worktree as worktree_module
from devflow.worktree import WorktreeError, temporary_worktree


def test_wraps_mkdtemp_oserror_as_worktree_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail_mkdtemp(*args: object, **kwargs: object) -> str:
        raise PermissionError("temp directory unavailable")

    monkeypatch.setattr(worktree_module.tempfile, "mkdtemp", fail_mkdtemp)

    with (
        pytest.raises(WorktreeError, match="could not create temporary worktree") as exc_info,
        temporary_worktree(tmp_path, "HEAD"),
    ):
        pass

    assert "temp directory unavailable" in str(exc_info.value)


def test_wraps_subprocess_oserror_as_worktree_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail_run_git(root: Path, *args: str) -> str:
        raise FileNotFoundError("git executable missing")

    monkeypatch.setattr(worktree_module, "run_git", fail_run_git)

    with (
        pytest.raises(WorktreeError, match="could not create temporary worktree") as exc_info,
        temporary_worktree(tmp_path, "HEAD"),
    ):
        pass

    assert "git executable missing" in str(exc_info.value)


def failing_worktree_remove(real_run_git: Callable[..., str]) -> Callable[..., str]:
    def flaky_run_git(root: Path, *args: str) -> str:
        if args[:2] == ("worktree", "remove"):
            raise OSError("simulated remove failure")
        return real_run_git(root, *args)

    return flaky_run_git


def test_cleanup_oserror_is_recorded_and_does_not_escape(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    monkeypatch.setattr(
        worktree_module, "run_git", failing_worktree_remove(worktree_module.run_git)
    )
    head = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    diagnostics: list[str] = []

    with temporary_worktree(repo, head, diagnostics) as path:
        assert path.exists()

    assert any(
        "git worktree remove failed" in message and "simulated remove failure" in message
        for message in diagnostics
    )
    assert not path.exists()
    assert not path.parent.exists()
    worktrees = run_git(repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_cleanup_oserror_does_not_mask_body_failure(
    monkeypatch: pytest.MonkeyPatch, repo: Path
) -> None:
    monkeypatch.setattr(
        worktree_module, "run_git", failing_worktree_remove(worktree_module.run_git)
    )
    head = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    diagnostics: list[str] = []

    with (
        pytest.raises(RuntimeError, match="primary failure"),
        temporary_worktree(repo, head, diagnostics),
    ):
        raise RuntimeError("primary failure")

    assert any("simulated remove failure" in message for message in diagnostics)
    worktrees = run_git(repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_worktree_failure_without_git_leaves_no_temp_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    temp_root = tmp_path / "temp-root"
    temp_root.mkdir()
    monkeypatch.setenv("TEMP", str(temp_root))
    monkeypatch.setenv("TMP", str(temp_root))
    monkeypatch.setenv("TMPDIR", str(temp_root))
    real_repo = init_repo(tmp_path / "repo")

    def fail_run_git(root: Path, *args: str) -> str:
        raise OSError("git executable missing")

    monkeypatch.setattr(worktree_module, "run_git", fail_run_git)
    diagnostics: list[str] = []

    with pytest.raises(WorktreeError), temporary_worktree(real_repo, "HEAD", diagnostics):
        pass

    assert list(temp_root.iterdir()) == []
