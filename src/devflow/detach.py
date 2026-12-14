from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from devflow.environment import without_git_repository_env


class DetachError(RuntimeError):
    """Raised when a detached worker process cannot be spawned."""


_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000


def platform_spawn_options(platform: str | None = None) -> dict[str, Any]:
    """Return detached-process options for ``platform`` (default: current OS)."""

    target = os.name if platform is None else platform
    if target in {"nt", "win32", "windows"}:
        return {
            "creationflags": _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW,
        }
    return {"start_new_session": True}


def detached_environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Copy ``base`` without Git repository context and mark it agent-originated."""

    environment = without_git_repository_env(base)
    environment["AGENT_RUN"] = "1"
    return environment


def launch_detached(
    command: Sequence[str],
    *,
    cwd: Path | str,
    log_path: Path,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> None:
    """Launch a detached worker, redirecting its output to ``log_path``.

    The parent closes its log handle immediately and never waits for the child.
    Spawn failures are written to the process log and raised as ``DetachError``.
    """

    log_path = Path(log_path)
    try:
        log_handle = log_path.open("a", encoding="utf-8")
    except OSError as exc:
        raise DetachError(f"could not open process log '{log_path}': {exc}") from exc

    try:
        options: dict[str, Any] = {
            "cwd": str(cwd),
            "env": detached_environment(env),
            "stdin": subprocess.DEVNULL,
            "stdout": log_handle,
            "stderr": log_handle,
            **platform_spawn_options(platform),
        }
        try:
            subprocess.Popen(list(command), **options)
        except OSError as exc:
            message = f"[devflow] failed to spawn detached worker: {exc}\n"
            try:
                log_handle.write(message)
                log_handle.flush()
            except OSError:
                pass
            raise DetachError(f"failed to spawn detached worker: {exc}") from exc
    finally:
        log_handle.close()
