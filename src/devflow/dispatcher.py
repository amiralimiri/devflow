from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from devflow import git
from devflow.detach import DetachError, launch_detached
from devflow.runner import generate_run_id, resolve_output_dir
from devflow.workflows import Workflow, WorkflowError, load_workflows


def dispatch_event(
    event: str,
    *,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> None:
    """Handle a hook Event, launching one detached worker per matching Workflow."""

    environ = os.environ if env is None else env
    if environ.get("AGENT_RUN") == "1":
        return

    start = Path.cwd() if cwd is None else Path(cwd)
    try:
        root = git.repository_root(start, env=environ)
    except (git.GitError, OSError) as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return

    try:
        branch = git.current_branch(start, env=environ)
    except (git.GitError, OSError) as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return
    if branch is None:
        return

    try:
        commit = git.resolve_commit(start, "HEAD", env=environ)
    except (git.GitError, OSError) as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return

    try:
        workflows = load_workflows(root)
    except WorkflowError as exc:
        print(f"devflow: invalid Workflow configuration: {exc}", file=sys.stderr)
        return

    for workflow_id in sorted(workflows):
        workflow = workflows[workflow_id]
        if workflow.event != event:
            continue
        if not workflow.branches.matches(branch):
            continue
        _dispatch(workflow, event=event, branch=branch, commit=commit, root=root, env=environ)


def _dispatch(
    workflow: Workflow,
    *,
    event: str,
    branch: str,
    commit: str,
    root: Path,
    env: Mapping[str, str],
) -> None:
    run_id = generate_run_id(workflow.id, commit)
    output_dir = resolve_output_dir(root, workflow.output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(
            f"devflow: error: could not create output directory '{output_dir}': {exc}",
            file=sys.stderr,
        )
        return

    log_path = output_dir / f"{run_id}.log"
    command = [
        sys.executable,
        "-m",
        "devflow",
        "_execute",
        "--workflow",
        workflow.id,
        "--event",
        event,
        "--commit",
        commit,
        "--branch",
        branch,
        "--run-id",
        run_id,
    ]
    try:
        launch_detached(command, cwd=root, log_path=log_path, env=env)
    except DetachError as exc:
        print(
            f"devflow: failed to dispatch Workflow '{workflow.id}': {exc}",
            file=sys.stderr,
        )
