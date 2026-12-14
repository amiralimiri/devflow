from __future__ import annotations

import time
from pathlib import Path

import pytest
from helpers import (
    SIMPLE_WORKFLOW,
    FakeOpencode,
    env_without_opencode,
    init_repo,
    isolated_env,
    run_devflow,
    run_git,
    write_workflow,
)

from devflow import worktree as worktree_module
from devflow.cli import main as cli_main


def only_report(repo: Path) -> Path:
    reports = list((repo / ".devflow" / "runs").glob("*.md"))
    assert len(reports) == 1, reports
    return reports[0]


def assert_no_stray_worktrees(repo: Path, temp_root: Path) -> None:
    assert list(temp_root.iterdir()) == []
    worktrees = run_git(repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def assert_report_metadata(
    text: str,
    *,
    status: str,
    branch: str,
    commit: str,
    base_branch: str,
    run_id: str,
) -> None:
    assert text.startswith("# devflow run: code-review\n")
    assert f"- **Status:** {status}" in text
    assert "- **Event:** post-commit" in text
    assert f"- **Branch:** {branch}" in text
    assert f"- **Commit:** {commit}" in text
    assert f"- **Base branch:** {base_branch}" in text
    assert f"- **Run ID:** {run_id}" in text
    assert "- **Started:** " in text
    assert "- **Finished:** " in text
    assert "- **Duration:** " in text
    assert "\n---\n" in text


def test_failed_opencode_writes_failed_report_with_stderr_tail(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    stderr = "HEAD-MARKER" + "x" * 4992 + "TAIL"
    fake_opencode.configure(exit_code=3, stderr=stderr, stdout="partial stdout\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "exited with code 3" in text
    assert "## Standard error" in text
    assert stderr[-4000:] in text
    assert "HEAD-MARKER" not in text
    assert "## Standard output" in text
    assert "partial stdout" in text
    log_text = report.with_suffix(".log").read_text(encoding="utf-8")
    assert "TAIL" in log_text
    assert "exit code: 3" in log_text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_timeout_writes_timeout_report_and_cleans_worktree(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(sleep=8)
    workflow = SIMPLE_WORKFLOW + "timeout_seconds: 1\n"
    write_workflow(feature_repo, "code-review", workflow)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    started = time.monotonic()
    result = run_devflow(feature_repo, "run", "code-review", env=env)
    elapsed = time.monotonic() - started

    assert result.returncode == 1
    # The fake sleeps for 8s; returning well before then proves timeout termination.
    assert elapsed < 5.0
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="timeout",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "timed out after 1 seconds" in text
    assert "## Standard error" not in text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_missing_opencode_writes_failed_report(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    env = env_without_opencode(env)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "opencode" in text
    assert "PATH" in text
    assert "opencode" in report.with_suffix(".log").read_text(encoding="utf-8")
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_unresolvable_base_branch_writes_failed_report(
    tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    repo = init_repo(tmp_path / "work-repo", branch="work")
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="work",
        commit=head,
        base_branch="auto",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "Base branch" in text
    assert not fake_opencode.record_path.exists()
    assert_no_stray_worktrees(repo, temp_root)


def test_unresolvable_explicit_base_branch_writes_failed_report(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    workflow = SIMPLE_WORKFLOW.replace("base_branch: auto", "base_branch: missing-branch")
    write_workflow(feature_repo, "code-review", workflow)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="missing-branch",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "missing-branch" in text
    assert not fake_opencode.record_path.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_worktree_setup_failure_writes_failed_report_and_cleans_up(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    blocking_path = feature_repo / ".git" / "worktrees"
    blocking_path.write_text("blocks worktree metadata directory creation\n", encoding="utf-8")
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    try:
        result = run_devflow(feature_repo, "run", "code-review", env=env)
    finally:
        blocking_path.unlink(missing_ok=True)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "## Error" in text
    assert "could not create temporary worktree" in text
    assert "could not create temporary worktree" in report.with_suffix(".log").read_text(
        encoding="utf-8"
    )
    assert not fake_opencode.record_path.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_cleanup_failure_is_logged_without_masking_success(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(delete_in_cwd=[".git"], stdout="# Review\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 0, result.stderr
    report = only_report(feature_repo)
    assert "- **Status:** success" in report.read_text(encoding="utf-8")
    log_text = report.with_suffix(".log").read_text(encoding="utf-8")
    assert "[devflow] cleanup:" in log_text
    assert "git worktree remove failed" in log_text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_cleanup_failure_preserves_failed_primary_status_and_exit(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(exit_code=3, delete_in_cwd=[".git"], stderr="boom\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "exited with code 3" in text
    log_text = report.with_suffix(".log").read_text(encoding="utf-8")
    assert "[devflow] cleanup:" in log_text
    assert "git worktree remove failed" in log_text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_mkdtemp_oserror_writes_failed_report_through_cli(
    feature_repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    temp_root = tmp_path / "isolated-temp"
    temp_root.mkdir()
    for key in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(key, str(temp_root))
    monkeypatch.chdir(feature_repo)

    def fail_mkdtemp(*args: object, **kwargs: object) -> str:
        raise PermissionError("temp directory unavailable")

    monkeypatch.setattr(worktree_module.tempfile, "mkdtemp", fail_mkdtemp)

    exit_code = cli_main(["run", "code-review"])

    assert exit_code == 1
    report = only_report(feature_repo)
    text = report.read_text(encoding="utf-8")
    assert_report_metadata(
        text,
        status="failed",
        branch="feature/one",
        commit=head,
        base_branch="main",
        run_id=report.stem,
    )
    assert "could not create temporary worktree" in text
    assert "temp directory unavailable" in text
    assert "could not create temporary worktree" in report.with_suffix(".log").read_text(
        encoding="utf-8"
    )
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_report_write_failure_exits_1_with_stderr_diagnostic(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    output_dir = feature_repo / ".devflow" / "runs"
    fake_opencode.configure(mkdir_from_run_id=[str(output_dir / "{run_id}.md")])
    write_workflow(
        feature_repo,
        "code-review",
        "event: post-commit\nprompt: '/review {run_id}'\n",
    )
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    assert "could not write Report" in result.stderr
    assert "Traceback" not in result.stderr
    logs = list(output_dir.glob("*.log"))
    assert len(logs) == 1
    run_id = logs[0].stem
    assert (output_dir / f"{run_id}.md").is_dir()
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


def test_process_log_write_failure_is_surfaced(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    output_dir = feature_repo / ".devflow" / "runs"
    fake_opencode.configure(mkdir_from_run_id=[str(output_dir / "{run_id}.log")])
    write_workflow(
        feature_repo,
        "code-review",
        "event: post-commit\nprompt: '/review {run_id}'\n",
    )
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 1
    assert "could not write process log" in result.stderr
    assert "Traceback" not in result.stderr
    reports = list(output_dir.glob("*.md"))
    assert len(reports) == 1
    run_id = reports[0].stem
    assert (output_dir / f"{run_id}.log").is_dir()
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()
    assert_no_stray_worktrees(feature_repo, temp_root)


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
