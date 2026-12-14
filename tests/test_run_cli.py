from __future__ import annotations

import re
from pathlib import Path

from helpers import (
    SIMPLE_WORKFLOW,
    FakeOpencode,
    checkout_new_branch,
    commit_file,
    init_repo,
    run_devflow,
    run_git,
    write_workflow,
)


def test_run_produces_success_report_and_process_log(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(stdout="# Review\n\nLooks good.\n", stderr="opencode warning\n")
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    runs = feature_repo / ".devflow" / "runs"
    reports = list(runs.glob("*.md"))
    logs = list(runs.glob("*.log"))
    assert len(reports) == 1
    assert len(logs) == 1

    report = reports[0]
    run_id = report.stem
    assert re.fullmatch(r"code-review-\d{8}T\d{6}Z-[0-9a-f]{7}-[0-9a-f]{4}", run_id), run_id
    assert logs[0].name == f"{run_id}.log"

    text = report.read_text(encoding="utf-8")
    assert text.startswith("# devflow run: code-review\n")
    assert "- **Status:** success" in text
    assert "- **Event:** post-commit" in text
    assert "- **Branch:** feature/one" in text
    assert f"- **Commit:** {head}" in text
    assert "- **Base branch:** main" in text
    assert f"- **Run ID:** {run_id}" in text
    assert "- **Started:** " in text
    assert "- **Finished:** " in text
    assert "- **Duration:** " in text
    assert "\n---\n" in text
    assert text.endswith("# Review\n\nLooks good.\n")
    assert "opencode warning" not in text
    log_text = logs[0].read_text(encoding="utf-8")
    assert run_id in log_text
    assert "opencode invocation:" in log_text
    assert "opencode warning" in log_text


def test_run_uses_a_clean_detached_worktree_outside_the_repository(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    (feature_repo / "README.md").write_text("# uncommitted change\n", encoding="utf-8")
    before_branch = run_git(feature_repo, "branch", "--show-current").stdout.strip()
    before_head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    before_status = run_git(feature_repo, "status", "--porcelain", "--untracked-files=no").stdout

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    record = fake_opencode.record()
    worktree = Path(str(record["cwd"]))
    assert worktree.name == "repo"
    assert worktree.parent.name.startswith("devflow-")
    assert not worktree.parent.exists()
    assert worktree != feature_repo.resolve()
    assert feature_repo not in worktree.parents
    assert not worktree.exists()
    assert record["head"] == before_head
    assert run_git(feature_repo, "branch", "--show-current").stdout.strip() == before_branch
    assert run_git(feature_repo, "rev-parse", "HEAD").stdout.strip() == before_head
    assert (
        run_git(feature_repo, "status", "--porcelain", "--untracked-files=no").stdout
        == before_status
    )
    assert (feature_repo / "README.md").read_text(encoding="utf-8") == "# uncommitted change\n"
    worktrees = run_git(feature_repo, "worktree", "list", "--porcelain").stdout
    assert worktrees.count("worktree ") == 1


def test_run_strips_git_repository_env_from_worktree_and_opencode(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    fake_opencode.configure(stdout="# Review\n\nLooks good.\n")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    env = fake_opencode.env()
    env["GIT_DIR"] = ".git"
    env["GIT_INDEX_FILE"] = ".git/index"

    result = run_devflow(feature_repo, "run", "code-review", env=env)

    assert result.returncode == 0, result.stderr
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    assert "- **Status:** success" in report.read_text(encoding="utf-8")
    record = fake_opencode.record()
    git_env = record["git_env"]
    assert isinstance(git_env, dict)
    assert "GIT_DIR" not in git_env
    assert "GIT_INDEX_FILE" not in git_env
    worktree = Path(str(record["cwd"]))
    assert not worktree.exists()
    assert not worktree.parent.exists()


def test_run_passes_rendered_prompt_and_agent_run_to_opencode(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    argv = fake_opencode.record()["argv"]
    assert isinstance(argv, list)
    assert argv[1:4] == ["run", "--auto", "--archived"]
    assert argv[4] == (f"/code-review commit {head} on feature/one against main ({head[:7]})")
    assert fake_opencode.record()["agent_run"] == "1"


def test_run_detaches_worktree_at_requested_commit(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    first = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    second = commit_file(feature_repo, "second.txt", "second\n", "second commit")

    result = run_devflow(
        feature_repo, "run", "code-review", "--commit", first, env=fake_opencode.env()
    )

    assert result.returncode == 0, result.stderr
    assert fake_opencode.record()["head"] == first
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    assert f"- **Commit:** {first}" in report.read_text(encoding="utf-8")
    assert second != first


def test_module_and_installed_entrypoint_share_cli_behavior(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    module_result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())
    entrypoint_result = run_devflow(
        feature_repo, "run", "code-review", env=fake_opencode.env(), use_entrypoint=True
    )

    assert module_result.returncode == 0, module_result.stderr
    assert entrypoint_result.returncode == 0, entrypoint_result.stderr
    assert len(list((feature_repo / ".devflow" / "runs").glob("*.md"))) == 2
    current = run_git(feature_repo, "branch", "--show-current").stdout.strip()
    assert current == "feature/one"


def test_run_passes_model_to_opencode_when_configured(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(
        feature_repo,
        "code-review",
        SIMPLE_WORKFLOW + "model: test/model\n",
    )
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    argv = fake_opencode.record()["argv"]
    assert isinstance(argv, list)
    assert argv[1:4] == ["run", "--auto", "--archived"]
    assert argv[4:6] == ["--model", "test/model"]
    assert argv[6] == (f"/code-review commit {head} on feature/one against main ({head[:7]})")


def test_run_resolves_auto_base_branch_from_origin_head(
    feature_repo: Path, tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "init", "--bare", str(remote))
    run_git(feature_repo, "remote", "add", "origin", str(remote))
    run_git(feature_repo, "push", "-u", "origin", "main")
    run_git(feature_repo, "checkout", "-b", "develop")
    run_git(feature_repo, "push", "-u", "origin", "develop")
    run_git(feature_repo, "remote", "set-head", "origin", "develop")
    run_git(feature_repo, "checkout", "feature/one")
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    assert "- **Base branch:** develop" in report.read_text(encoding="utf-8")
    argv = fake_opencode.record()["argv"]
    assert argv[4] == (f"/code-review commit {head} on feature/one against develop ({head[:7]})")


def test_run_uses_local_main_as_auto_base_branch(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    assert "- **Base branch:** main" in report.read_text(encoding="utf-8")


def test_run_uses_local_master_as_auto_base_branch(
    tmp_path: Path, fake_opencode: FakeOpencode
) -> None:
    repo = init_repo(tmp_path / "master-repo", branch="master")
    checkout_new_branch(repo, "feature/master-fallback")
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)

    result = run_devflow(repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    report = next((repo / ".devflow" / "runs").glob("*.md"))
    assert "- **Base branch:** master" in report.read_text(encoding="utf-8")


def test_explicit_base_branch_overrides_auto(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    run_git(feature_repo, "branch", "trunk")
    write_workflow(
        feature_repo,
        "code-review",
        SIMPLE_WORKFLOW.replace("base_branch: auto", "base_branch: trunk"),
    )

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    text = report.read_text(encoding="utf-8")
    assert "- **Base branch:** trunk" in text
    argv = fake_opencode.record()["argv"]
    assert "against trunk" in str(argv[4])


def test_report_run_id_matches_documented_format(
    feature_repo: Path, fake_opencode: FakeOpencode
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()

    result = run_devflow(feature_repo, "run", "code-review", env=fake_opencode.env())

    assert result.returncode == 0, result.stderr
    report = next((feature_repo / ".devflow" / "runs").glob("*.md"))
    pattern = rf"code-review-\d{{8}}T\d{{6}}Z-{head[:7]}-[0-9a-f]{{4}}"
    assert re.fullmatch(pattern, report.stem), report.stem
