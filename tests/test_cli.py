from __future__ import annotations

from pathlib import Path

from helpers import (
    SIMPLE_WORKFLOW,
    FakeOpencode,
    isolated_env,
    run_devflow,
    run_git,
    write_workflow,
)


def assert_no_run_artifacts(repo: Path, fake_opencode: FakeOpencode, temp_root: Path) -> None:
    assert not (repo / ".devflow").exists()
    assert not fake_opencode.record_path.exists()
    assert list(temp_root.iterdir()) == []
    worktrees = run_git(repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_unknown_workflow_exits_2_without_artifacts(
    repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(repo, "run", "missing", env=env)

    assert result.returncode == 2
    assert "missing" in result.stderr
    assert "unknown" in result.stderr.lower()
    assert_no_run_artifacts(repo, fake_opencode, temp_root)


def test_invalid_workflow_configuration_exits_2_without_artifacts(
    repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(
        repo,
        "code-review",
        "event: post-commit\nprompt: /review\nunknown_key: true\n",
    )
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(repo, "run", "code-review", env=env)

    assert result.returncode == 2
    assert "code-review.yaml" in result.stderr
    assert "unknown_key" in result.stderr
    assert_no_run_artifacts(repo, fake_opencode, temp_root)


def test_invalid_sibling_workflow_blocks_run(
    repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    write_workflow(repo, "broken", "event: post-commit\nprompt: 'Review {nope}'\n")
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(repo, "run", "code-review", env=env)

    assert result.returncode == 2
    assert "broken.yaml" in result.stderr
    assert_no_run_artifacts(repo, fake_opencode, temp_root)


def test_non_utf8_workflow_exits_2_without_artifacts(
    repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    workflows = repo / "workflows"
    workflows.mkdir()
    (workflows / "broken.yaml").write_bytes(b"event: post-commit\nprompt: \xff\xfe\n")
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    result = run_devflow(repo, "run", "broken", env=env)

    assert result.returncode == 2
    assert "broken.yaml" in result.stderr
    assert "Traceback" not in result.stderr
    assert_no_run_artifacts(repo, fake_opencode, temp_root)


def test_usage_errors_exit_2(repo: Path, tmp_path: Path, fake_opencode: FakeOpencode) -> None:
    env, temp_root = isolated_env(fake_opencode, tmp_path)

    no_command = run_devflow(repo, env=env)
    missing_workflow = run_devflow(repo, "run", env=env)
    unknown_command = run_devflow(repo, "bogus", env=env)

    assert no_command.returncode == 2
    assert missing_workflow.returncode == 2
    assert unknown_command.returncode == 2
    assert_no_run_artifacts(repo, fake_opencode, temp_root)


def test_run_outside_a_git_repository_exits_1(tmp_path: Path, fake_opencode: FakeOpencode) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()

    result = run_devflow(outside, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 1
    assert result.stderr.strip()


def test_unwritable_output_dir_exits_1_with_diagnostics(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    (feature_repo / "blocked").write_text("not a directory\n", encoding="utf-8")
    write_workflow(
        feature_repo,
        "code-review",
        SIMPLE_WORKFLOW + "output_dir: blocked/runs\n",
    )

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 1
    assert "output directory" in result.stderr.lower()
    assert not fake_opencode.record_path.exists()
