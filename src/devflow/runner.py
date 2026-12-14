from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from devflow import git, opencode
from devflow.workflows import Workflow, WorkflowError, render_prompt
from devflow.worktree import WorktreeError, temporary_worktree

STDERR_TAIL_CHARS = 4000


class RunnerError(RuntimeError):
    """Raised when a Run cannot start or write its artifacts."""


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: str
    report_path: Path
    log_path: Path


def generate_run_id(
    workflow_id: str,
    commit: str,
    now: datetime | None = None,
) -> str:
    """Generate ``<workflow>-<YYYYMMDDTHHMMSSZ>-<short_sha>-<4 hex>``."""

    timestamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{workflow_id}-{timestamp}-{commit[:7]}-{secrets.token_hex(2)}"


def execute_run(
    *,
    repository_root: Path,
    workflow: Workflow,
    event: str,
    branch: str,
    commit: str,
    run_id: str | None = None,
    env: dict[str, str] | None = None,
) -> RunResult:
    """Execute one Run synchronously and write its Report and process log."""

    root = Path(repository_root)
    try:
        full_commit = git.resolve_commit(root, commit)
    except git.GitError as exc:
        raise RunnerError(f"could not resolve commit '{commit}': {exc}") from exc

    run_id = run_id or generate_run_id(workflow.id, full_commit)
    output_dir = _resolve_output_dir(root, workflow.output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RunnerError(f"could not create output directory '{output_dir}': {exc}") from exc

    report_path = output_dir / f"{run_id}.md"
    log_path = output_dir / f"{run_id}.log"

    started_at = datetime.now(UTC)
    diagnostics: list[str] = []
    log_lines: list[str] = [
        f"[devflow] run {run_id} started at {_format_timestamp(started_at)}",
        f"[devflow] workflow={workflow.id} event={event} branch={branch} commit={full_commit}",
    ]
    status = "failed"
    error: str | None = None
    stdout = ""
    stderr = ""
    base_branch = workflow.base_branch
    context = {
        "workflow": workflow.id,
        "run_id": run_id,
        "event": event,
        "branch": branch,
        "commit": full_commit,
        "short_commit": full_commit[:7],
        "base_branch": base_branch,
    }

    try:
        base_branch = git.resolve_base_branch(root, workflow.base_branch)
        context["base_branch"] = base_branch
        log_lines.append(f"[devflow] Base branch: {base_branch}")
        prompt = render_prompt(workflow.prompt, context)
        with temporary_worktree(root, full_commit, diagnostics) as worktree:
            log_lines.append(f"[devflow] temporary worktree: {worktree}")
            result = opencode.run_opencode(
                prompt=prompt,
                cwd=str(worktree),
                timeout_seconds=workflow.timeout_seconds,
                model=workflow.model,
                env=env,
            )
            status = result.status
            stdout = result.stdout
            stderr = result.stderr
            error = result.error
            if error:
                log_lines.append(f"[devflow] error: {error}")
            if result.command:
                log_lines.append(f"[devflow] opencode invocation: {' '.join(result.command)}")
            if result.returncode is not None:
                log_lines.append(f"[devflow] opencode exit code: {result.returncode}")
            if stderr:
                log_lines.append(f"[devflow] opencode stderr:\n{stderr}")
    except (git.GitError, WorkflowError, WorktreeError) as exc:
        status = "failed"
        error = str(exc)
        log_lines.append(f"[devflow] error: {error}")

    for message in diagnostics:
        log_lines.append(f"[devflow] cleanup: {message}")

    finished_at = datetime.now(UTC)
    duration_seconds = (finished_at - started_at).total_seconds()
    log_lines.append(f"[devflow] run finished with status {status}")
    artifact_errors: list[str] = []
    try:
        _write_log(log_path, log_lines)
    except RunnerError as exc:
        artifact_errors.append(str(exc))
    try:
        _write_report(
            report_path,
            workflow=workflow,
            event=event,
            branch=branch,
            commit=full_commit,
            base_branch=base_branch,
            run_id=run_id,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration_seconds,
            stdout=stdout,
            stderr=stderr,
            error=error,
        )
    except RunnerError as exc:
        artifact_errors.append(str(exc))
    if artifact_errors:
        raise RunnerError("; ".join(artifact_errors))
    return RunResult(
        run_id=run_id,
        status=status,
        report_path=report_path,
        log_path=log_path,
    )


def _resolve_output_dir(repository_root: Path, configured: str) -> Path:
    output_dir = Path(configured)
    if output_dir.is_absolute():
        return output_dir
    return repository_root / output_dir


def _format_timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_log(log_path: Path, log_lines: list[str]) -> None:
    try:
        log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    except OSError as exc:
        raise RunnerError(f"could not write process log '{log_path}': {exc}") from exc


def _write_report(
    report_path: Path,
    *,
    workflow: Workflow,
    event: str,
    branch: str,
    commit: str,
    base_branch: str,
    run_id: str,
    status: str,
    started_at: datetime,
    finished_at: datetime,
    duration_seconds: float,
    stdout: str,
    stderr: str,
    error: str | None,
) -> None:
    header = "\n".join(
        [
            f"# devflow run: {workflow.id}",
            "",
            f"- **Status:** {status}",
            f"- **Event:** {event}",
            f"- **Branch:** {branch}",
            f"- **Commit:** {commit}",
            f"- **Base branch:** {base_branch}",
            f"- **Run ID:** {run_id}",
            f"- **Started:** {_format_timestamp(started_at)}",
            f"- **Finished:** {_format_timestamp(finished_at)}",
            f"- **Duration:** {duration_seconds:.2f}s",
            "",
            "---",
            "",
        ]
    )
    body = stdout if status == "success" else _failure_body(error, stdout, stderr)
    try:
        report_path.write_text(header + body, encoding="utf-8")
    except OSError as exc:
        raise RunnerError(f"could not write Report '{report_path}': {exc}") from exc


def _failure_body(error: str | None, stdout: str, stderr: str) -> str:
    sections = ["## Error", "", error or "Run failed"]
    if stderr:
        sections.extend(["", "## Standard error", "", "```", stderr[-STDERR_TAIL_CHARS:], "```"])
    if stdout:
        sections.extend(["", "## Standard output", "", stdout])
    return "\n".join(sections) + "\n"
