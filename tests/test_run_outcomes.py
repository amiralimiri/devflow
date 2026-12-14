from __future__ import annotations

import time
from pathlib import Path

from helpers import (
    SIMPLE_WORKFLOW,
    FakeOpencode,
    env_without_opencode,
    init_repo,
    run_devflow,
    run_git,
    write_workflow,
)


def only_report(repo: Path) -> Path:
    reports = list((repo / ".devflow" / "runs").glob("*.md"))
    assert len(reports) == 1, reports
    return reports[0]


def test_failed_opencode_writes_failed_report_with_stderr_tail(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    stderr = "HEAD-MARKER" + "x" * 4992 + "TAIL"
    fake_opencode.configure(exit_code=3, stderr=stderr, stdout="partial stdout\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "## Error" in text
    assert "exited with code 3" in text
    assert "## Standard error" in text
    assert stderr[-4000:] in text
    assert "HEAD-MARKER" not in text
    assert "## Standard output" in text
    assert "partial stdout" in text
    assert "- **Duration:** " in text
    log_text = report.with_suffix(".log").read_text(encoding="utf-8")
    assert "TAIL" in log_text
    assert "exit code: 3" in log_text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    worktrees = run_git(feature_repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_timeout_writes_timeout_report_and_cleans_worktree(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(sleep=2.5)
    workflow = SIMPLE_WORKFLOW + "timeout_seconds: 1\n"
    write_workflow(feature_repo, "code-review", workflow)

    started = time.monotonic()
    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())
    elapsed = time.monotonic() - started

    assert result.returncode == 1
    assert elapsed < 25
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** timeout" in text
    assert "## Error" in text
    assert "timed out after 1 seconds" in text
    assert "## Standard error" not in text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    worktrees = run_git(feature_repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_missing_opencode_writes_failed_report(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env = env_without_opencode(fake_opencode.env())

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "## Error" in text
    assert "opencode" in text
    assert "PATH" in text
    assert "opencode" in report.with_suffix(".log").read_text(encoding="utf-8")
    worktrees = run_git(feature_repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_unresolvable_base_branch_writes_failed_report(
    tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    repo = init_repo(tmp_path / "work-repo", branch="work")
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 1
    report = only_report(repo)
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "- **Base branch:** auto" in text
    assert "## Error" in text
    assert "Base branch" in text
    assert not fake_opencode.record_path.exists()
    worktrees = run_git(repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_custom_relative_output_dir_is_resolved_against_repository_root(
    repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW + "output_dir: artifacts/reviews\n")
    nested = repo / "nested" / "deeper"
    nested.mkdir(parents=True)

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env(), cwd=nested)

    assert result.returncode == 0, result.stderr
    reports = list((repo / "artifacts" / "reviews").glob("*.md"))
    logs = list((repo / "artifacts" / "reviews").glob("*.log"))
    assert len(reports) == 1
    assert len(logs) == 1
    assert not (repo / ".devflow").exists()
    assert not (nested / "artifacts").exists()


def test_absolute_output_dir_is_used_as_given(
    repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    absolute = tmp_path / "absolute-runs"
    write_workflow(
        repo,
        "code-review",
        SIMPLE_WORKFLOW + f"output_dir: '{absolute.as_posix()}'\n",
    )

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    assert len(list(absolute.glob("*.md"))) == 1
    assert len(list(absolute.glob("*.log"))) == 1
    assert not (repo / ".devflow").exists()


def test_rapid_runs_get_unique_report_names(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    for _ in range(3):
        result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())
        assert result.returncode == 0, result.stderr

    runs = feature_repo / ".devflow" / "runs"
    stems = [path.stem for path in runs.glob("*.md")]
    assert len(stems) == 3
    assert len(set(stems)) == 3
    assert len(list(runs.glob("*.log"))) == 3


def test_explicit_run_bypasses_loop_guard_and_branch_filter(
    repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    env = fake_opencode.env()
    env["AGENT_RUN"] = "1"

    result = run_devflow(repo, "run", "code-review", env=env)

    assert result.returncode == 0, result.stderr
    assert only_report(repo).exists()
    assert fake_opencode.record()["agent_run"] == "1"


def test_success_report_contains_raw_stdout_verbatim(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    stdout = "  # Raw review\nno trailing newline  "
    fake_opencode.configure(stdout=stdout)
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    text = only_report(feature_repo).read_text(encoding="utf-8")
    assert text.endswith(stdout)
    assert not text.endswith("\n")
