from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SUPPORTED_EVENTS = frozenset({"post-commit"})
PLACEHOLDERS = frozenset(
    {
        "workflow",
        "run_id",
        "event",
        "branch",
        "commit",
        "short_commit",
        "base_branch",
    }
)
DEFAULT_BASE_BRANCH = "auto"
DEFAULT_OUTPUT_DIR = ".devflow/runs"
DEFAULT_TIMEOUT_SECONDS = 1800
WORKFLOW_SUFFIXES = frozenset({".yaml", ".yml"})

_TOP_LEVEL_KEYS = frozenset(
    {
        "name",
        "event",
        "branches",
        "base_branch",
        "prompt",
        "model",
        "timeout_seconds",
        "output_dir",
    }
)
_BRANCH_KEYS = frozenset({"include", "ignore"})
_PLACEHOLDER_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class WorkflowError(ValueError):
    """Raised when a Workflow definition cannot be loaded or rendered."""


@dataclass(frozen=True)
class BranchFilter:
    include: tuple[str, ...] = ()
    ignore: tuple[str, ...] = ()

    def matches(self, branch: str) -> bool:
        if any(fnmatch.fnmatchcase(branch, pattern) for pattern in self.ignore):
            return False
        if not self.include:
            return True
        return any(fnmatch.fnmatchcase(branch, pattern) for pattern in self.include)


@dataclass(frozen=True)
class Workflow:
    id: str
    event: str
    prompt: str
    branches: BranchFilter = field(default_factory=BranchFilter)
    base_branch: str = DEFAULT_BASE_BRANCH
    model: str | None = None
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    output_dir: str = DEFAULT_OUTPUT_DIR


def load_workflows(repository_root: Path) -> dict[str, Workflow]:
    """Load and validate every Workflow definition under ``workflows/``."""

    directory = Path(repository_root) / "workflows"
    if not directory.is_dir():
        return {}

    discovered: dict[str, Path] = {}
    for path in sorted(directory.iterdir(), key=lambda item: (item.stem, item.suffix)):
        if not path.is_file() or path.suffix not in WORKFLOW_SUFFIXES:
            continue
        if path.stem in discovered:
            raise WorkflowError(
                f"duplicate Workflow ID '{path.stem}' in "
                f"{discovered[path.stem].name} and {path.name}"
            )
        discovered[path.stem] = path

    return {
        workflow_id: _load_workflow(path, workflow_id)
        for workflow_id, path in sorted(discovered.items())
    }


def render_prompt(prompt: str, context: dict[str, str]) -> str:
    """Render an already validated prompt template with Run context."""

    _validate_placeholders(prompt, source=None)
    rendered: list[str] = []
    index = 0
    while index < len(prompt):
        char = prompt[index]
        if char == "{" and prompt.startswith("{{", index):
            rendered.append("{")
            index += 2
        elif char == "}" and prompt.startswith("}}", index):
            rendered.append("}")
            index += 2
        elif char == "{":
            end = prompt.find("}", index + 1)
            name = prompt[index + 1 : end]
            try:
                rendered.append(context[name])
            except KeyError as exc:
                raise WorkflowError(f"missing prompt context for '{{{name}}}'") from exc
            index = end + 1
        else:
            rendered.append(char)
            index += 1
    return "".join(rendered)


def _load_workflow(path: Path, workflow_id: str) -> Workflow:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkflowError(f"{path.name}: could not read Workflow: {exc}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise WorkflowError(f"{path.name}: could not parse YAML: {exc}") from exc

    if not isinstance(raw, dict):
        raise WorkflowError(f"{path.name}: Workflow must be a YAML mapping")

    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS)
    if unknown:
        raise WorkflowError(f"{path.name}: unknown key '{unknown[0]}'")

    if "name" in raw:
        name = raw["name"]
        if not isinstance(name, str):
            raise WorkflowError(f"{path.name}: 'name' must be a string")
        if name != workflow_id:
            raise WorkflowError(f"{path.name}: 'name' must match filename stem '{workflow_id}'")

    event = raw.get("event")
    if event is None:
        raise WorkflowError(f"{path.name}: missing required key 'event'")
    if not isinstance(event, str):
        raise WorkflowError(f"{path.name}: 'event' must be a string")
    if event not in SUPPORTED_EVENTS:
        raise WorkflowError(f"{path.name}: Event '{event}' is not supported")

    prompt = raw.get("prompt")
    if prompt is None:
        raise WorkflowError(f"{path.name}: missing required key 'prompt'")
    if not isinstance(prompt, str):
        raise WorkflowError(f"{path.name}: 'prompt' must be a string")
    if not prompt.strip():
        raise WorkflowError(f"{path.name}: 'prompt' must not be empty")
    _validate_placeholders(prompt, source=path.name)

    branches = _parse_branch_filter(path, raw["branches"]) if "branches" in raw else BranchFilter()
    base_branch = _optional_non_empty_string(path, raw, "base_branch", DEFAULT_BASE_BRANCH)
    model = _parse_model(path, raw)
    timeout_seconds = _parse_timeout(path, raw)
    output_dir = _optional_non_empty_string(path, raw, "output_dir", DEFAULT_OUTPUT_DIR)

    return Workflow(
        id=workflow_id,
        event=event,
        prompt=prompt,
        branches=branches,
        base_branch=base_branch,
        model=model,
        timeout_seconds=timeout_seconds,
        output_dir=output_dir,
    )


def _parse_branch_filter(path: Path, raw: Any) -> BranchFilter:
    if not isinstance(raw, dict):
        raise WorkflowError(f"{path.name}: 'branches' must be a mapping")

    unknown = sorted(set(raw) - _BRANCH_KEYS)
    if unknown:
        raise WorkflowError(f"{path.name}: unknown key 'branches.{unknown[0]}'")

    return BranchFilter(
        include=_parse_patterns(path, raw, "include"),
        ignore=_parse_patterns(path, raw, "ignore"),
    )


def _parse_patterns(path: Path, raw: dict[str, Any], key: str) -> tuple[str, ...]:
    if key not in raw:
        return ()
    value = raw[key]
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item.strip() for item in value
    ):
        raise WorkflowError(f"{path.name}: 'branches.{key}' must be a list of non-empty strings")
    return tuple(value)


def _parse_model(path: Path, raw: dict[str, Any]) -> str | None:
    if "model" not in raw or raw["model"] is None:
        return None
    value = raw["model"]
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"{path.name}: 'model' must be a non-empty string or null")
    return value


def _parse_timeout(path: Path, raw: dict[str, Any]) -> int:
    if "timeout_seconds" not in raw:
        return DEFAULT_TIMEOUT_SECONDS
    value = raw["timeout_seconds"]
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise WorkflowError(f"{path.name}: 'timeout_seconds' must be a positive integer")
    return value


def _optional_non_empty_string(path: Path, raw: dict[str, Any], key: str, default: str) -> str:
    if key not in raw:
        return default
    value = raw[key]
    if not isinstance(value, str) or not value.strip():
        raise WorkflowError(f"{path.name}: '{key}' must be a non-empty string")
    return value


def _validate_placeholders(prompt: str, source: str | None) -> None:
    prefix = f"{source}: " if source else ""
    index = 0
    while index < len(prompt):
        char = prompt[index]
        if char == "{":
            if prompt.startswith("{{", index):
                index += 2
                continue
            end = prompt.find("}", index + 1)
            if end == -1:
                raise WorkflowError(f"{prefix}invalid placeholder: unmatched '{{'")
            name = prompt[index + 1 : end]
            if not _PLACEHOLDER_NAME.fullmatch(name):
                raise WorkflowError(
                    f"{prefix}invalid placeholder '{{{name}}}': "
                    "only bare named placeholders are supported"
                )
            if name not in PLACEHOLDERS:
                raise WorkflowError(f"{prefix}invalid placeholder '{{{name}}}': unknown name")
            index = end + 1
        elif char == "}":
            if prompt.startswith("}}", index):
                index += 2
                continue
            raise WorkflowError(f"{prefix}invalid placeholder: unmatched '}}'")
        else:
            index += 1
