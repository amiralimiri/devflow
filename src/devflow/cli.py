from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from devflow import git
from devflow.runner import RunnerError, execute_run
from devflow.workflows import WorkflowError, load_workflows


class _UsageError(Exception):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _UsageError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="devflow", description="Event-driven agent workflows")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run", help="Run a Workflow synchronously")
    run_parser.add_argument("workflow", metavar="WORKFLOW", help="Workflow ID")
    run_parser.add_argument(
        "--commit",
        default="HEAD",
        metavar="SHA",
        help="Commit to review (default: HEAD)",
    )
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
    print(f"devflow: error: unsupported command '{args.command}'", file=sys.stderr)
    return 2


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
