from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from devflow.environment import without_git_repository_env


class GitError(RuntimeError):
    """Raised when a Git command fails."""


def run_git(
    root: Path,
    *args: str,
    env: Mapping[str, str] | None = None,
) -> str:
    """Run a Git command without a shell and return its standard output."""

    result = _git_process(root, *args, env=env)
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def _git_process(
    root: Path,
    *args: str,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    child_env = without_git_repository_env() if env is None else dict(env)
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env=child_env,
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
        text=True,
    )


def repository_root(start: Path, *, env: Mapping[str, str] | None = None) -> Path:
    """Return the main repository root for ``start``, resolving linked worktrees."""

    start = Path(start)
    toplevel = run_git(start, "rev-parse", "--show-toplevel", env=env).strip()
    if not toplevel:
        raise GitError(f"{start} is not inside a Git repository")

    common_dir = Path(
        run_git(
            start,
            "rev-parse",
            "--path-format=absolute",
            "--git-common-dir",
            env=env,
        ).strip()
    )
    if common_dir.name == ".git":
        return common_dir.parent.resolve()
    return Path(toplevel).resolve()


def current_branch(root: Path, *, env: Mapping[str, str] | None = None) -> str | None:
    """Return the checked-out branch name, or ``None`` on a detached HEAD."""

    return _symbolic_ref(root, "HEAD", env=env)


def resolve_commit(
    root: Path,
    revision: str,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """Resolve a revision to its full commit SHA."""

    commit = run_git(root, "rev-parse", "--verify", f"{revision}^{{commit}}", env=env).strip()
    if not commit:
        raise GitError(f"could not resolve commit '{revision}'")
    return commit


def resolve_base_branch(root: Path, configured: str) -> str:
    """Resolve the Base branch name for a Workflow's ``base_branch`` setting."""

    if configured != "auto":
        _ensure_commit(root, configured, f"Base branch '{configured}' does not resolve")
        return configured

    candidates: list[str] = []
    origin_head = _symbolic_ref(root, "refs/remotes/origin/HEAD")
    if origin_head:
        for prefix in ("refs/remotes/origin/", "origin/", "refs/remotes/"):
            if origin_head.startswith(prefix):
                origin_head = origin_head[len(prefix) :]
                break
        candidates.append(origin_head)
    candidates.extend(["main", "master"])

    for candidate in dict.fromkeys(candidates):
        if _resolves_to_commit(root, candidate):
            return candidate

    raise GitError(
        "could not resolve Base branch 'auto': no origin/HEAD, local 'main', "
        "or local 'master' exists"
    )


def _symbolic_ref(
    root: Path,
    ref: str,
    *,
    env: Mapping[str, str] | None = None,
) -> str | None:
    result = _git_process(root, "symbolic-ref", "--quiet", "--short", ref, env=env)
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _resolves_to_commit(root: Path, revision: str) -> bool:
    try:
        resolve_commit(root, revision)
    except GitError:
        return False
    return True


def _ensure_commit(root: Path, revision: str, message: str) -> None:
    try:
        resolve_commit(root, revision)
    except GitError as exc:
        raise GitError(f"{message} to a commit") from exc
