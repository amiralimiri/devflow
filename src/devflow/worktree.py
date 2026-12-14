from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from devflow.git import GitError, run_git


class WorktreeError(RuntimeError):
    """Raised when a temporary Git worktree cannot be created."""


@contextmanager
def temporary_worktree(
    repository_root: Path,
    commit: str,
    diagnostics: list[str] | None = None,
) -> Iterator[Path]:
    """Create a detached temporary worktree at ``commit`` and always clean it up."""

    try:
        parent = Path(tempfile.mkdtemp(prefix="devflow-"))
    except OSError as exc:
        raise WorktreeError(f"could not create temporary worktree: {exc}") from exc

    path = parent / "repo"
    try:
        try:
            run_git(repository_root, "worktree", "add", "--detach", str(path), commit)
        except (GitError, OSError) as exc:
            raise WorktreeError(f"could not create temporary worktree: {exc}") from exc
        yield path
    finally:
        for message in _cleanup(repository_root, path, parent):
            if diagnostics is not None:
                diagnostics.append(message)


def _cleanup(repository_root: Path, path: Path, parent: Path) -> list[str]:
    errors: list[str] = []
    try:
        try:
            run_git(repository_root, "worktree", "remove", "--force", str(path))
        except (GitError, OSError) as exc:
            errors.append(f"git worktree remove failed: {exc}")
            try:
                if path.exists():
                    shutil.rmtree(path, ignore_errors=True)
            except OSError as remove_exc:
                errors.append(f"could not remove temporary worktree directory: {remove_exc}")
            try:
                run_git(repository_root, "worktree", "prune")
            except (GitError, OSError) as prune_exc:
                errors.append(f"git worktree prune failed: {prune_exc}")

        if parent.exists():
            shutil.rmtree(parent, ignore_errors=True)
        if path.exists():
            errors.append(f"temporary worktree still exists after cleanup: {path}")
        if parent.exists():
            errors.append(f"temporary worktree parent still exists after cleanup: {parent}")
    except OSError as exc:
        errors.append(f"temporary worktree cleanup failed: {exc}")
    return errors
