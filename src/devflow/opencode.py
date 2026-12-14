from __future__ import annotations

import contextlib
import shutil
import subprocess
from dataclasses import dataclass

from devflow.environment import without_git_repository_env

TIMEOUT_KILL_GRACE_SECONDS = 5.0


@dataclass(frozen=True)
class OpencodeResult:
    status: str
    returncode: int | None
    stdout: str
    stderr: str
    error: str | None
    command: tuple[str, ...] = ()


def resolve_executable() -> str | None:
    """Resolve ``opencode`` on PATH without a shell."""

    return shutil.which("opencode")


def build_command(executable: str, prompt: str, model: str | None = None) -> list[str]:
    command = [executable, "run", "--auto", "--archived"]
    if model is not None:
        command.extend(["--model", model])
    command.append(prompt)
    return command


def run_opencode(
    *,
    prompt: str,
    cwd: str,
    timeout_seconds: int,
    model: str | None = None,
    env: dict[str, str] | None = None,
) -> OpencodeResult:
    """Invoke headless ``opencode`` in ``cwd`` with ``AGENT_RUN=1``."""

    executable = resolve_executable()
    if executable is None:
        return OpencodeResult(
            status="failed",
            returncode=None,
            stdout="",
            stderr="",
            error="opencode executable not found on PATH",
        )

    command = build_command(executable, prompt, model)
    child_env = without_git_repository_env(env)
    child_env["AGENT_RUN"] = "1"
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=child_env,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        return OpencodeResult(
            status="failed",
            returncode=None,
            stdout="",
            stderr="",
            error=f"failed to start opencode: {exc}",
            command=tuple(command),
        )

    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        with contextlib.suppress(OSError):
            process.kill()
        # Do not call communicate()/close() here: a surviving child process can
        # keep the pipes open and block cleanup past the kill grace period.
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=TIMEOUT_KILL_GRACE_SECONDS)
        return OpencodeResult(
            status="timeout",
            returncode=process.returncode,
            stdout=_partial_output(exc.stdout),
            stderr=_partial_output(exc.stderr),
            error=f"opencode timed out after {timeout_seconds} seconds",
            command=tuple(command),
        )

    if process.returncode == 0:
        return OpencodeResult(
            status="success",
            returncode=0,
            stdout=stdout or "",
            stderr=stderr or "",
            error=None,
            command=tuple(command),
        )
    return OpencodeResult(
        status="failed",
        returncode=process.returncode,
        stdout=stdout or "",
        stderr=stderr or "",
        error=f"opencode exited with code {process.returncode}",
        command=tuple(command),
    )


def _partial_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
