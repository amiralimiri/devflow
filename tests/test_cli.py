from __future__ import annotations

from pathlib import Path

from helpers import SIMPLE_WORKFLOW, FakeOpencode, run_devflow, write_workflow


def test_unknown_workflow_exits_2_without_artifacts(
    repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(repo, "run", "missing", env=fake_opencode.env())

    assert result.returncode == 2
    assert "missing" in result.stderr
    assert "unknown" in result.stderr.lower()
    assert not (repo / ".devflow").exists()


def test_invalid_workflow_configuration_exits_2_without_artifacts(
    repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(
        repo,
        "code-review",
        "event: post-commit\nprompt: /review\nunknown_key: true\n",
    )

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 2
    assert "code-review.yaml" in result.stderr
    assert "unknown_key" in result.stderr
    assert not (repo / ".devflow").exists()


def test_invalid_sibling_workflow_blocks_run(repo: Path, fake_opencode: FakeOpencode) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    write_workflow(repo, "broken", "event: post-commit\nprompt: 'Review {nope}'\n")

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 2
    assert "broken.yaml" in result.stderr
    assert not (repo / ".devflow").exists()


def test_non_utf8_workflow_exits_2_without_artifacts(
    repo: Path, fake_opencode: FakeOpencode
) -> None:
    workflows = repo / "workflows"
    workflows.mkdir()
    (workflows / "broken.yaml").write_bytes(b"event: post-commit\nprompt: \xff\xfe\n")

    result = run_devflow(repo, "run", "broken", env=fake_opencode.env())

    assert result.returncode == 2
    assert "broken.yaml" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (repo / ".devflow").exists()


def test_usage_errors_exit_2(repo: Path, fake_opencode: FakeOpencode) -> None:
    env = fake_opencode.env()

    no_command = run_devflow(repo, env=env)
    missing_workflow = run_devflow(repo, "run", env=env)
    unknown_command = run_devflow(repo, "bogus", env=env)

    assert no_command.returncode == 2
    assert missing_workflow.returncode == 2
    assert unknown_command.returncode == 2
    assert not (repo / ".devflow").exists()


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
