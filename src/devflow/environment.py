from __future__ import annotations

import os
from collections.abc import Mapping

GIT_REPOSITORY_ENV_VARS: tuple[str, ...] = (
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_PREFIX",
    "GIT_SUPER_PREFIX",
)


def without_git_repository_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a copy of ``base`` without Git repository-context variables."""

    environment = dict(os.environ if base is None else base)
    for name in GIT_REPOSITORY_ENV_VARS:
        environment.pop(name, None)
    return environment
