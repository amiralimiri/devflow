from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from helpers import (
    SIMPLE_WORKFLOW,
    checkout_new_branch,
    commit_file,
    run_devflow,
    run_git,
    write_workflow,
)

from devflow.cli import main as cli_main

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


class DummyProcess:
    pid = 99999

    def __init__(self) -> None:
        self.wait_calls = 0

    def wait(self, *args: object, **kwargs: object) -> int:
        self.wait_calls += 1
        raise AssertionError("hook dispatch must not wait for detached workers")

    def poll(self) -> None:
        raise AssertionError("hook dispatch must not poll detached workers")


@dataclass
class DispatchCall:
    command: list[str]
    kwargs: dict[str, Any]
    stdout_handle: Any
    process: DummyProcess | None = None

    @property
    def workflow_id(self) -> str:
        return self.command[self.command.index("--workflow") + 1]

    @property
    def run_id(self) -> str:
        return self.command[self.command.index("--run-id") + 1]


def install_dispatch_spy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    fail_workflows: set[str] | None = None,
) -> list[DispatchCall]:
    real_popen = subprocess.Popen
    calls: list[DispatchCall] = []

    def spy(command: Any, *args: Any, **kwargs: Any) -> Any:
        if not (isinstance(command, (list, tuple)) and "_execute" in command):
            return real_popen(command, *args, **kwargs)
        call = DispatchCall(
            command=list(command),
            kwargs=dict(kwargs),
            stdout_handle=kwargs.get("stdout"),
        )
        calls.append(call)
        workflow_id = call.workflow_id
        if fail_workflows and workflow_id in fail_workflows:
            raise OSError(f"simulated spawn failure for {workflow_id}")
        call.process = DummyProcess()
        return call.process

    monkeypatch.setattr(subprocess, "Popen", spy)
    return calls


def test_hook_loop_guard_skips_silently_before_git_or_repository(
    feature_repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    calls = install_dispatch_spy(monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.chdir(outside)
    monkeypatch.setenv("AGENT_RUN", "1")

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""
    assert calls == []
    assert not (feature_repo / ".devflow").exists()


def test_hook_loop_guard_skips_without_artifacts(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(feature_repo)
    monkeypatch.setenv("AGENT_RUN", "1")

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""
    assert calls == []
    assert not (feature_repo / ".devflow").exists()


def test_hook_detached_head_skips_silently_without_artifacts(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    run_git(feature_repo, "checkout", "--detach", "HEAD")
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(feature_repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""
    assert calls == []
    assert not (feature_repo / ".devflow").exists()


def test_hook_ignored_branch_dispatches_nothing_and_leaves_no_artifacts(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    assert exit_code == 0
    assert calls == []
    assert not (repo / ".devflow").exists()


def test_hook_in_linked_worktree_uses_worktree_branch_and_head(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_workflow(repo, "code-review", SIMPLE_WORKFLOW)
    linked = tmp_path / "linked"
    run_git(repo, "worktree", "add", "-b", "feature/linked", str(linked), "HEAD")
    linked_head = commit_file(linked, "linked.txt", "linked\n", "linked commit")
    main_head = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    assert linked_head != main_head
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(linked)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    assert exit_code == 0
    assert len(calls) == 1
    call = calls[0]
    assert call.command[call.command.index("--commit") + 1] == linked_head
    assert call.command[call.command.index("--branch") + 1] == "feature/linked"
    assert Path(call.kwargs["cwd"]) == repo.resolve()
    expected_log = repo / ".devflow" / "runs" / f"{call.run_id}.log"
    assert Path(call.kwargs["stdout"].name) == expected_log
    assert expected_log.exists()
    assert not (linked / ".devflow").exists()


def test_hook_dispatch_matches_filters_in_sorted_workflow_order(
    feature_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_workflow(feature_repo, "zeta-all", SIMPLE_WORKFLOW)
    write_workflow(
        feature_repo,
        "beta-include",
        SIMPLE_WORKFLOW.replace(
            'branches:\n  ignore:\n    - main\n    - master\n    - "agent/*"\n',
            'branches:\n  include:\n    - "feature/*"\n',
        ),
    )
    write_workflow(
        feature_repo,
        "gamma-ignore-wins",
        SIMPLE_WORKFLOW.replace(
            'branches:\n  ignore:\n    - main\n    - master\n    - "agent/*"\n',
            'branches:\n  include:\n    - "feature/*"\n  ignore:\n    - "feature/one"\n',
        ),
    )
    write_workflow(feature_repo, "alpha-all", SIMPLE_WORKFLOW)
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(feature_repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    assert exit_code == 0
    assert [call.workflow_id for call in calls] == [
        "alpha-all",
        "beta-include",
        "zeta-all",
    ]
    assert len({call.run_id for call in calls}) == 3
    for call in calls:
        assert call.run_id.startswith(f"{call.workflow_id}-")
        assert re.fullmatch(
            rf"{re.escape(call.workflow_id)}-\d{{8}}T\d{{6}}Z-[0-9a-f]{{7}}-[0-9a-f]{{4}}",
            call.run_id,
        )


def test_hook_branch_filter_matches_nested_agent_branch_and_ignore_wins(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout_new_branch(repo, "agent/foo/bar")
    write_workflow(
        repo,
        "ignored-agent",
        SIMPLE_WORKFLOW.replace(
            'branches:\n  ignore:\n    - main\n    - master\n    - "agent/*"\n',
            'branches:\n  include:\n    - "agent/*"\n  ignore:\n    - "agent/*"\n',
        ),
    )
    write_workflow(
        repo,
        "included-agent",
        SIMPLE_WORKFLOW.replace(
            'branches:\n  ignore:\n    - main\n    - master\n    - "agent/*"\n',
            'branches:\n  include:\n    - "agent/*"\n',
        ),
    )
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    assert exit_code == 0
    assert [call.workflow_id for call in calls] == ["included-agent"]


def test_hook_branch_filter_is_case_sensitive(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    checkout_new_branch(repo, "Feature/One")
    write_workflow(
        repo,
        "lowercase-only",
        SIMPLE_WORKFLOW.replace(
            'branches:\n  ignore:\n    - main\n    - master\n    - "agent/*"\n',
            'branches:\n  include:\n    - "feature/*"\n',
        ),
    )
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    assert exit_code == 0
    assert calls == []


def test_hook_launch_contract_uses_main_root_and_process_log(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(
        feature_repo,
        "code-review",
        SIMPLE_WORKFLOW + "output_dir: artifacts/reviews\n",
    )
    nested = feature_repo / "nested" / "deeper"
    nested.mkdir(parents=True)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(nested)
    monkeypatch.delenv("AGENT_RUN", raising=False)
    monkeypatch.setenv("DEVFLOW_TEST_MARKER", "kept")

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert len(calls) == 1
    call = calls[0]
    run_id = call.run_id
    assert call.command == [
        sys.executable,
        "-m",
        "devflow",
        "_execute",
        "--workflow",
        "code-review",
        "--event",
        "post-commit",
        "--commit",
        head,
        "--branch",
        "feature/one",
        "--run-id",
        run_id,
    ]
    assert Path(call.kwargs["cwd"]) == feature_repo.resolve()
    assert call.kwargs["env"]["AGENT_RUN"] == "1"
    assert call.kwargs["env"]["DEVFLOW_TEST_MARKER"] == "kept"
    assert call.kwargs["stdin"] == subprocess.DEVNULL
    expected_log = feature_repo / "artifacts" / "reviews" / f"{run_id}.log"
    assert Path(call.kwargs["stdout"].name) == expected_log
    assert Path(call.kwargs["stderr"].name) == expected_log
    assert expected_log.exists()
    assert call.stdout_handle.closed
    assert call.kwargs.get("shell") is not True
    assert "nohup" not in call.command
    if os.name == "nt":
        expected_flags = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        assert call.kwargs["creationflags"] == expected_flags
        assert not call.kwargs["creationflags"] & DETACHED_PROCESS
        assert call.kwargs.get("start_new_session") is not True
    else:
        assert call.kwargs["start_new_session"] is True
    assert call.process is not None
    assert call.process.wait_calls == 0
    assert not (feature_repo / ".devflow").exists()
    assert not (nested / "artifacts").exists()


def test_hook_strips_git_repository_env_from_detached_worker(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    head = run_git(feature_repo, "rev-parse", "HEAD").stdout.strip()
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(feature_repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)
    monkeypatch.setenv("GIT_DIR", ".git")
    monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
    monkeypatch.setenv("DEVFLOW_TEST_MARKER", "kept")

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    assert len(calls) == 1
    call = calls[0]
    assert call.command[call.command.index("--commit") + 1] == head
    assert call.command[call.command.index("--branch") + 1] == "feature/one"
    worker_env = call.kwargs["env"]
    assert "GIT_DIR" not in worker_env
    assert "GIT_INDEX_FILE" not in worker_env
    assert worker_env["AGENT_RUN"] == "1"
    assert worker_env["DEVFLOW_TEST_MARKER"] == "kept"


def test_hook_spawn_failure_logged_while_other_workflows_dispatch(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "alpha-broken-spawn", SIMPLE_WORKFLOW)
    write_workflow(feature_repo, "beta-good", SIMPLE_WORKFLOW)
    calls = install_dispatch_spy(monkeypatch, fail_workflows={"alpha-broken-spawn"})
    monkeypatch.chdir(feature_repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "Traceback" not in captured.err
    assert "alpha-broken-spawn" in captured.err
    assert [call.workflow_id for call in calls] == ["alpha-broken-spawn", "beta-good"]
    alpha, beta = calls
    alpha_log = feature_repo / ".devflow" / "runs" / f"{alpha.run_id}.log"
    beta_log = feature_repo / ".devflow" / "runs" / f"{beta.run_id}.log"
    assert alpha_log.exists()
    assert beta_log.exists()
    alpha_text = alpha_log.read_text(encoding="utf-8")
    assert "failed to spawn detached worker" in alpha_text
    assert "simulated spawn failure" in alpha_text
    assert alpha.run_id != beta.run_id
    assert beta.process is not None


def test_hook_invalid_workflow_configuration_logs_and_exits_0(
    feature_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_workflow(feature_repo, "code-review", SIMPLE_WORKFLOW)
    write_workflow(
        feature_repo,
        "broken",
        "event: post-commit\nprompt: /review\nunknown_key: true\n",
    )
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(feature_repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "broken.yaml" in captured.err
    assert "unknown_key" in captured.err
    assert "Traceback" not in captured.err
    assert calls == []
    assert not (feature_repo / ".devflow").exists()


def test_hook_outside_git_repository_logs_and_exits_0(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(outside)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-commit"])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.err.strip()
    assert "Traceback" not in captured.err
    assert calls == []


def test_hook_unsupported_event_exits_nonzero(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = install_dispatch_spy(monkeypatch)
    monkeypatch.chdir(repo)
    monkeypatch.delenv("AGENT_RUN", raising=False)

    exit_code = cli_main(["hook", "post-push"])

    captured = capsys.readouterr()
    assert exit_code != 0
    assert "post-push" in captured.err
    assert calls == []
    assert not (repo / ".devflow").exists()


def test_hook_unsupported_event_exits_nonzero_via_cli(repo: Path, fake_opencode: Any) -> None:
    result = run_devflow(repo, "hook", "post-push", env=fake_opencode.env())

    assert result.returncode != 0
    assert result.stderr.strip()
    assert not (repo / ".devflow").exists()
