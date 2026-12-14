from __future__ import annotations

from pathlib import Path

import pytest
from helpers import (
    SIMPLE_WORKFLOW,
    FakeOpencode,
    env_without_opencode,
    isolated_env,
    run_devflow,
    run_git,
    write_workflow,
)


def worker_args(
    workflow: str,
    *,
    event: str = "post-commit",
    commit: str = "HEAD",
    branch: str = "feature/one",
    run_id: str = "code-review-20260102T030405Z-abcdef0-a1b2",
) -> list[str]:
    return [
        "_execute",
        "--workflow",
        workflow,
        "--event",
        event,
        "--commit",
        commit,
        "--branch",
        branch,
        "--run-id",
        run_id,
    ]


def test_execute_worker_runs_synchronously_and_writes_named_run_artifacts(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(stdout="# Worker Review\n\nAll good.\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-a1b2"

    result = run_devflow(
        feature_repo,
        *worker_args(
            "code-review",
            commit=head,
            branch="feature/supplied",
            run_id=run_id,
        ),
        env=fake_opencode.env(),
    )

    assert result.returncode == 0, result.stderr
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    log = feature_repo / ".devflow" / "runs" / f"{run_id}.log"
    assert report.exists()
    assert log.exists()
    assert list((feature_repo / ".devflow" / "runs").glob("*.md")) == [report]
    text = report.read_text(encoding="utf-8")
    assert text.startswith("# devflow run: code-review\n")
    assert "- **Status:** success" in text
    assert "- **Event:** post-commit" in text
    assert "- **Branch:** feature/supplied" in text
    assert f"- **Commit:** {head}" in text
    assert "- **Base branch:** main" in text
    assert f"- **Run ID:** {run_id}" in text
    assert text.endswith("# Worker Review\n\nAll good.\n")
    record = fake_opencode.record()
    assert record["agent_run"] == "1"
    assert record["head"] == head
    argv = record["argv"]
    assert isinstance(argv, list)
    assert argv[4] == (f"/code-review commit {head} on feature/supplied against main ({head[:7]})")
    worktree = Path(str(record["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()


def test_execute_worker_strips_git_repository_env_from_worktree_and_opencode(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(stdout="# Worker Review\n\nAll good.\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-f7a8"
    env = fake_opencode.env()
    env["GIT_DIR"] = ".git"
    env["GIT_INDEX_FILE"] = ".git/index"

    result = run_devflow(
        feature_repo,
        *worker_args("code-review", commit=head, run_id=run_id),
        env=env,
    )

    assert result.returncode == 0, result.stderr
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** success" in text
    record = fake_opencode.record()
    git_env = record["git_env"]
    assert isinstance(git_env, dict)
    assert "GIT_DIR" not in git_env
    assert "GIT_INDEX_FILE" not in git_env
    worktree = Path(str(record["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()


def test_execute_worker_failure_exits_1_with_failed_report(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(exit_code=3, stderr="worker boom\n", stdout="partial\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-c3d4"

    result = run_devflow(
        feature_repo,
        *worker_args("code-review", commit=head, run_id=run_id),
        env=fake_opencode.env(),
    )

    assert result.returncode == 1
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "exited with code 3" in text
    assert "## Standard error" in text
    assert "worker boom" in text
    assert "partial" in text
    log_text = report.with_suffix(".log").read_text(encoding="utf-8")
    assert "worker boom" in log_text
    assert "exit code: 3" in log_text


def test_execute_worker_timeout_exits_1_with_timeout_report(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(sleep=8)
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW + "timeout_seconds: 1\n")
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-e5f6"

    result = run_devflow(
        feature_repo,
        *worker_args("code-review", commit=head, run_id=run_id),
        env=fake_opencode.env(),
    )

    assert result.returncode == 1
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** timeout" in text
    assert "timed out after 1 seconds" in text
    worktree = Path(str(fake_opencode.record()["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()


def test_execute_worker_missing_opencode_exits_1_with_failed_report(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-0a1b"
    env, temp_root = isolated_env(fake_opencode, tmp_path)
    env = env_without_opencode(env)

    result = run_devflow(
        feature_repo,
        *worker_args("code-review", commit=head, run_id=run_id),
        env=env,
    )

    assert result.returncode == 1
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "opencode" in text
    assert "PATH" in text
    assert list(temp_root.iterdir()) == []


def test_execute_worker_worktree_setup_failure_exits_1_with_failed_report(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    run_id = f"code-review-20260102T030405Z-{head[:7]}-2c3d"
    blocking_path = feature_repo / ".git" / "worktrees"
    blocking_path.write_text("blocks worktree creation\n", encoding="utf-8")

    try:
        result = run_devflow(
            feature_repo,
            *worker_args("code-review", commit=head, run_id=run_id),
            env=fake_opencode.env(),
        )
    finally:
        blocking_path.unlink(missing_ok=True)

    assert result.returncode == 1
    report = feature_repo / ".devflow" / "runs" / f"{run_id}.md"
    text = report.read_text(encoding="utf-8")
    assert "- **Status:** failed" in text
    assert "could not create temporary worktree" in text
    assert not fake_opencode.record_path.exists()


def test_execute_worker_invalid_configuration_exits_2_without_artifacts(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    write_workflow(feature_repo, "broken", "event: post-commit\nprompt: /review\nnope: 1\n")

    result = run_devflow(
        feature_repo,
        *worker_args("code-review"),
        env=fake_opencode.env(),
    )

    assert result.returncode == 2
    assert "broken.yaml" in result.stderr
    assert "nope" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (feature_repo / ".devflow").exists()


def test_execute_worker_unknown_workflow_exits_2_without_artifacts(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(
        feature_repo,
        *worker_args("missing"),
        env=fake_opencode.env(),
    )

    assert result.returncode == 2
    assert "missing" in result.stderr
    assert "unknown" in result.stderr.lower()
    assert not (feature_repo / ".devflow").exists()


def test_execute_worker_invalid_arguments_exit_2_without_artifacts(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env = fake_opencode.env()

    missing_argument = run_devflow(
        feature_repo,
        "_execute",
        "--workflow",
        "code-review",
        env=env,
    )
    unsupported_event = run_devflow(
        feature_repo,
        *worker_args("code-review", event="post-push"),
        env=env,
    )
    empty_run_id = run_devflow(
        feature_repo,
        *worker_args("code-review", run_id=""),
        env=env,
    )

    assert missing_argument.returncode == 2
    assert unsupported_event.returncode == 2
    assert empty_run_id.returncode == 2
    assert not (feature_repo / ".devflow").exists()


@pytest.mark.parametrize("commit", ["does-not-exist"])
def test_execute_worker_unresolvable_commit_exits_1(
    feature_repo: Path, fake_opencode: FakeOpencode, commit: str
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(
        feature_repo,
        *worker_args("code-review", commit=commit),
        env=fake_opencode.env(),
    )

    assert result.returncode == 1
    assert result.stderr.strip()
    assert "Traceback" not in result.stderr
    assert not (feature_repo / ".devflow").exists()
