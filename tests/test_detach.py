from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from devflow import detach

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008


class DummyProcess:
    pid = 424242

    def __init__(self) -> None:
        self.wait_calls = 0

    def wait(self, *args: object, **kwargs: object) -> int:
        self.wait_calls += 1
        raise AssertionError("detached launcher must not wait for the worker")

    def poll(self) -> None:
        raise AssertionError("detached launcher must not poll the worker")


def install_popen_spy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    error: OSError | None = None,
) -> tuple[list[dict[str, Any]], list[DummyProcess]]:
    calls: list[dict[str, Any]] = []
    processes: list[DummyProcess] = []

    def spy(command: list[str], **kwargs: Any) -> DummyProcess:
        handle = kwargs.get("stdout")
        calls.append(
            {
                "command": list(command),
                "kwargs": dict(kwargs),
                "stdout_name": Path(handle.name) if handle is not None else None,
                "stderr_name": (
                    Path(kwargs["stderr"].name) if kwargs.get("stderr") is not None else None
                ),
                "stdout_handle": handle,
            }
        )
        if error is not None:
            raise error
        process = DummyProcess()
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", spy)
    return calls, processes


def test_launch_detached_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_path = tmp_path / "run.log"
    base_env = {"CUSTOM_MARKER": "kept"}
    calls, processes = install_popen_spy(monkeypatch)

    detach.launch_detached(
        ["python", "-m", "devflow", "_execute", "--run-id", "run-1"],
        cwd=tmp_path,
        log_path=log_path,
        env=base_env,
        platform="posix",
    )

    assert len(calls) == 1
    call = calls[0]
    kwargs = call["kwargs"]
    assert call["command"] == [
        "python",
        "-m",
        "devflow",
        "_execute",
        "--run-id",
        "run-1",
    ]
    assert kwargs["cwd"] == str(tmp_path)
    assert kwargs["env"]["CUSTOM_MARKER"] == "kept"
    assert kwargs["env"]["AGENT_RUN"] == "1"
    assert base_env == {"CUSTOM_MARKER": "kept"}
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert call["stdout_name"] == log_path
    assert call["stderr_name"] == log_path
    handle = call["stdout_handle"]
    assert handle.closed
    assert kwargs.get("shell") is not True
    assert "nohup" not in call["command"]
    assert processes[0].wait_calls == 0
    assert log_path.exists()


def test_detached_environment_strips_git_repository_env_vars() -> None:
    git_env = {
        "GIT_DIR": ".git",
        "GIT_INDEX_FILE": ".git/index",
        "GIT_WORK_TREE": ".",
        "GIT_COMMON_DIR": ".git",
        "GIT_OBJECT_DIRECTORY": ".git/objects",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": ".git/objects",
        "GIT_PREFIX": "src/",
        "GIT_SUPER_PREFIX": "outer/",
    }
    base_env = {**git_env, "CUSTOM_MARKER": "kept"}

    environment = detach.detached_environment(base_env)

    for name in git_env:
        assert name not in environment
    assert environment["CUSTOM_MARKER"] == "kept"
    assert environment["AGENT_RUN"] == "1"
    assert base_env == {**git_env, "CUSTOM_MARKER": "kept"}


@pytest.mark.parametrize("platform", ["nt", "win32", "windows"])
def test_windows_detached_flags_avoid_detached_process(platform: str) -> None:
    options = detach.platform_spawn_options(platform)

    expected = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    assert options["creationflags"] == expected
    assert not options["creationflags"] & DETACHED_PROCESS
    assert not options.get("start_new_session")


def test_posix_detached_flags_use_new_session() -> None:
    options = detach.platform_spawn_options("posix")

    assert options == {"start_new_session": True}
    assert "creationflags" not in options


def test_launch_detached_uses_windows_flags_without_detached_process_or_new_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_path = tmp_path / "windows.log"
    calls, _ = install_popen_spy(monkeypatch)

    detach.launch_detached(
        ["python", "-m", "devflow", "_execute"],
        cwd=tmp_path,
        log_path=log_path,
        platform="nt",
    )

    kwargs = calls[0]["kwargs"]
    expected = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    assert kwargs["creationflags"] == expected
    assert not kwargs["creationflags"] & DETACHED_PROCESS
    assert kwargs.get("start_new_session") is not True
    assert kwargs.get("shell") is not True


def test_launch_detached_uses_posix_new_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_path = tmp_path / "posix.log"
    calls, _ = install_popen_spy(monkeypatch)

    detach.launch_detached(
        ["python", "-m", "devflow", "_execute"],
        cwd=tmp_path,
        log_path=log_path,
        platform="posix",
    )

    kwargs = calls[0]["kwargs"]
    assert kwargs["start_new_session"] is True
    assert "creationflags" not in kwargs
    assert kwargs.get("shell") is not True


def test_default_detached_flags_match_current_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_path = tmp_path / "current.log"
    calls, _ = install_popen_spy(monkeypatch)

    detach.launch_detached(
        ["python", "-m", "devflow", "_execute"],
        cwd=tmp_path,
        log_path=log_path,
    )

    kwargs = calls[0]["kwargs"]
    if os.name == "nt":
        expected = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        assert kwargs["creationflags"] == expected
        assert not kwargs["creationflags"] & DETACHED_PROCESS
        assert kwargs.get("start_new_session") is not True
    else:
        assert kwargs["start_new_session"] is True
        assert "creationflags" not in kwargs


def test_spawn_failure_writes_process_log_and_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log_path = tmp_path / "failed.log"
    calls, _ = install_popen_spy(monkeypatch, error=OSError("simulated spawn failure"))

    with pytest.raises(detach.DetachError, match="simulated spawn failure"):
        detach.launch_detached(
            ["python", "-m", "devflow", "_execute"],
            cwd=tmp_path,
            log_path=log_path,
            platform="posix",
        )

    assert len(calls) == 1
    handle = calls[0]["stdout_handle"]
    assert handle.closed
    text = log_path.read_text(encoding="utf-8")
    assert "failed to spawn detached worker" in text
    assert "simulated spawn failure" in text
