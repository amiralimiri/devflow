from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from devflow import git
from devflow.dispatcher import dispatch_event
from devflow.runner import RunnerError, execute_run
from devflow.workflows import SUPPORTED_EVENTS, WorkflowError, load_workflows


class _UsageError(Exception):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="devflow", description="Event-driven agent workflows")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="{run,hook}")
    run_parser = subparsers.add_parser("run", help="Run a Workflow synchronously")
    run_parser.add_argument("workflow", metavar="WORKFLOW", help="Workflow ID")
    run_parser.add_argument(
        "--commit",
        default="HEAD",
        metavar="SHA",
        help="Commit to review (default: HEAD)",
    )
    hook_parser = subparsers.add_parser("hook", help="Handle a Git hook Event")
    hook_parser.add_argument("event", metavar="EVENT", help="Event name (e.g. post-commit)")
    execute_parser = subparsers.add_parser("_execute")
    execute_parser.add_argument("--workflow", required=True, metavar="ID")
    execute_parser.add_argument("--event", required=True, metavar="EVENT")
    execute_parser.add_argument("--commit", required=True, metavar="SHA")
    execute_parser.add_argument("--branch", required=True, metavar="BRANCH")
    execute_parser.add_argument("--run-id", dest="run_id", required=True, metavar="ID")
    subparsers._choices_actions = [
        action for action in subparsers._choices_actions if action.dest != "_execute"
    ]
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 2
    except SystemExit as exc:
        return int(exc.code or 0)

    if args.command == "run":
        return _run_workflow(args.workflow, args.commit)
    if args.command == "hook":
        return _hook_event(args.event)
    if args.command == "_execute":
        return _execute_worker(
            workflow_id=args.workflow,
            event=args.event,
            commit=args.commit,
            branch=args.branch,
            run_id=args.run_id,
        )
    print(f"devflow: error: unsupported command '{args.command}'", file=sys.stderr)
    return 2


def _hook_event(event: str) -> int:
    if event not in SUPPORTED_EVENTS:
        print(f"devflow: error: unsupported Event '{event}'", file=sys.stderr)
        return 2
    dispatch_event(event, cwd=Path.cwd(), env=os.environ)
    return 0


def _run_workflow(workflow_id: str, revision: str) -> int:
    try:
        root = git.repository_root(Path.cwd())
    except git.GitError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 1

    try:
        workflows = load_workflows(root)
    except WorkflowError as exc:
        print(f"devflow: invalid Workflow configuration: {exc}", file=sys.stderr)
        return 2

    workflow = workflows.get(workflow_id)
    if workflow is None:
        print(f"devflow: unknown Workflow '{workflow_id}'", file=sys.stderr)
        return 2

    try:
        commit = git.resolve_commit(root, revision)
    except git.GitError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 1

    branch = git.current_branch(root) or "HEAD"
    try:
        result = execute_run(
            repository_root=root,
            workflow=workflow,
            event=workflow.event,
            branch=branch,
            commit=commit,
            env=os.environ,
        )
    except RunnerError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 1

    if result.status == "success":
        print(f"devflow: wrote Report {result.report_path}")
        return 0
    print(
        f"devflow: Run {result.run_id} ended with status {result.status}; see {result.report_path}",
        file=sys.stderr,
    )
    return 1


def _execute_worker(
    *,
    workflow_id: str,
    event: str,
    commit: str,
    branch: str,
    run_id: str,
) -> int:
    for name, value in (
        ("--workflow", workflow_id),
        ("--event", event),
        ("--commit", commit),
        ("--branch", branch),
        ("--run-id", run_id),
    ):
        if not value.strip():
            print(f"devflow: error: {name} must not be empty", file=sys.stderr)
            return 2
    if event not in SUPPORTED_EVENTS:
        print(f"devflow: error: unsupported Event '{event}'", file=sys.stderr)
        return 2

    try:
        root = git.repository_root(Path.cwd())
    except git.GitError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 1

    try:
        workflows = load_workflows(root)
    except WorkflowError as exc:
        print(f"devflow: invalid Workflow configuration: {exc}", file=sys.stderr)
        return 2

    workflow = workflows.get(workflow_id)
    if workflow is None:
        print(f"devflow: unknown Workflow '{workflow_id}'", file=sys.stderr)
        return 2

    try:
        result = execute_run(
            repository_root=root,
            workflow=workflow,
            event=event,
            branch=branch,
            commit=commit,
            run_id=run_id,
            env=os.environ,
        )
    except RunnerError as exc:
        print(f"devflow: error: {exc}", file=sys.stderr)
        return 1

    return 0 if result.status == "success" else 1
