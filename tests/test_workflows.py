from __future__ import annotations

from pathlib import Path

import pytest
from helpers import write_workflow

from devflow.workflows import WorkflowError, load_workflows, render_prompt

DEFAULTS_WORKFLOW = """\
event: post-commit
prompt: "/code-review"
"""

FULL_WORKFLOW = """\
name: review
event: post-commit
branches:
  include:
    - "feature/*"
  ignore:
    - "feature/skip/*"
base_branch: trunk
prompt: "Review {commit} on {branch} against {base_branch}"
model: test/model
timeout_seconds: 90
output_dir: artifacts/reviews
"""


def load_one(tmp_path: Path, body: str, workflow_id: str = "review") -> object:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_workflow(repo, workflow_id, body)
    return load_workflows(repo)[workflow_id]


def test_loads_valid_workflow_with_all_fields(tmp_path: Path) -> None:
    workflow = load_one(tmp_path, FULL_WORKFLOW)

    assert workflow.id == "review"
    assert workflow.event == "post-commit"
    assert workflow.branches.include == ("feature/*",)
    assert workflow.branches.ignore == ("feature/skip/*",)
    assert workflow.base_branch == "trunk"
    assert workflow.model == "test/model"
    assert workflow.timeout_seconds == 90
    assert workflow.output_dir == "artifacts/reviews"


def test_applies_documented_defaults(tmp_path: Path) -> None:
    workflow = load_one(tmp_path, DEFAULTS_WORKFLOW)

    assert workflow.id == "review"
    assert workflow.branches.include == ()
    assert workflow.branches.ignore == ()
    assert workflow.base_branch == "auto"
    assert workflow.model is None
    assert workflow.timeout_seconds == 1800
    assert workflow.output_dir == ".devflow/runs"


def test_accepts_explicit_null_model(tmp_path: Path) -> None:
    workflow = load_one(tmp_path, "event: post-commit\nprompt: /review\nmodel: null\n")

    assert workflow.model is None


def test_discovers_yaml_and_yml_sorted_by_id(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_workflow(repo, "zeta", DEFAULTS_WORKFLOW, suffix=".yml")
    write_workflow(repo, "alpha", DEFAULTS_WORKFLOW, suffix=".yaml")
    (repo / "workflows" / "notes.txt").write_text("ignore me", encoding="utf-8")

    assert list(load_workflows(repo)) == ["alpha", "zeta"]


def test_missing_workflows_directory_is_valid(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    assert load_workflows(repo) == {}


def test_rejects_duplicate_workflow_ids(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_workflow(repo, "review", DEFAULTS_WORKFLOW, suffix=".yaml")
    write_workflow(repo, "review", DEFAULTS_WORKFLOW, suffix=".yml")

    with pytest.raises(WorkflowError) as exc_info:
        load_workflows(repo)

    assert "duplicate Workflow ID 'review'" in str(exc_info.value)


def test_rejects_malformed_yaml(tmp_path: Path) -> None:
    with pytest.raises(WorkflowError) as exc_info:
        load_one(tmp_path, "event: [unclosed")

    assert "review.yaml" in str(exc_info.value)


@pytest.mark.parametrize(
    ("body", "fragments"),
    [
        (
            "event: post-commit\nprompt: /review\nbranchs: {}\n",
            ["unknown key", "branchs"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  allow: []\n",
            ["unknown key", "branches.allow"],
        ),
        ("prompt: /review\n", ["missing required", "event"]),
        ("event: post-commit\n", ["missing required", "prompt"]),
        ("event: post-commit\nprompt: '   '\n", ["prompt", "empty"]),
        (
            "name: other\nevent: post-commit\nprompt: /review\n",
            ["name", "review"],
        ),
        (
            "event: post-merge\nprompt: /review\n",
            ["post-merge", "not supported"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: 0\n",
            ["timeout_seconds", "positive integer"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: true\n",
            ["timeout_seconds", "positive integer"],
        ),
        (
            "event: post-commit\nprompt: /review\nmodel: ''\n",
            ["model"],
        ),
        (
            "event: post-commit\nprompt: /review\noutput_dir: ''\n",
            ["output_dir"],
        ),
        (
            "event: post-commit\nprompt: /review\nbase_branch: ''\n",
            ["base_branch"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  include: feature/*\n",
            ["branches.include", "list"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  include:\n    - ''\n",
            ["branches.include", "non-empty strings"],
        ),
        (
            "name: null\nevent: post-commit\nprompt: /review\n",
            ["name", "string"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches: null\n",
            ["branches", "mapping"],
        ),
        (
            "event: post-commit\nprompt: /review\nbase_branch: null\n",
            ["base_branch"],
        ),
        (
            "event: post-commit\nprompt: /review\noutput_dir: null\n",
            ["output_dir"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: null\n",
            ["timeout_seconds", "positive integer"],
        ),
        (
            "- event: post-commit\n  prompt: /review\n",
            ["mapping"],
        ),
        (
            "just-a-string\n",
            ["mapping"],
        ),
        (
            "event: ''\nprompt: /review\n",
            ["Event", "not supported"],
        ),
        (
            "event: 123\nprompt: /review\n",
            ["event", "string"],
        ),
        (
            "event: post-commit\nprompt: 123\n",
            ["prompt", "string"],
        ),
        (
            "name: 123\nevent: post-commit\nprompt: /review\n",
            ["name", "string"],
        ),
        (
            "event: post-commit\nprompt: /review\nbase_branch: 123\n",
            ["base_branch", "string"],
        ),
        (
            "event: post-commit\nprompt: /review\noutput_dir: 123\n",
            ["output_dir", "string"],
        ),
        (
            "event: post-commit\nprompt: /review\nmodel: 123\n",
            ["model", "string"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches: []\n",
            ["branches", "mapping"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  ignore: agent/*\n",
            ["branches.ignore", "list"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  ignore:\n    - 123\n",
            ["branches.ignore", "non-empty strings"],
        ),
        (
            "event: post-commit\nprompt: /review\nbranches:\n  ignore:\n    - '   '\n",
            ["branches.ignore", "non-empty strings"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: -1\n",
            ["timeout_seconds", "positive integer"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: 1.5\n",
            ["timeout_seconds", "positive integer"],
        ),
        (
            "event: post-commit\nprompt: /review\ntimeout_seconds: '90'\n",
            ["timeout_seconds", "positive integer"],
        ),
    ],
)
def test_rejects_invalid_configuration(tmp_path: Path, body: str, fragments: list[str]) -> None:
    with pytest.raises(WorkflowError) as exc_info:
        load_one(tmp_path, body)

    message = str(exc_info.value)
    assert "review.yaml" in message
    for fragment in fragments:
        assert fragment in message


def test_rejects_non_utf8_workflow_file(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    workflows = repo / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "review.yaml").write_bytes(b"event: post-commit\nprompt: \xff\xfe\n")

    with pytest.raises(WorkflowError) as exc_info:
        load_workflows(repo)

    assert "review.yaml" in str(exc_info.value)


@pytest.mark.parametrize(
    "prompt",
    [
        "Review {unknown}",
        "Review {0}",
        "Review {commit:7}",
        "Review {commit!r}",
        "Review {commit",
        "Review commit}",
        "Review {}",
    ],
)
def test_rejects_invalid_placeholders(tmp_path: Path, prompt: str) -> None:
    body = f"event: post-commit\nprompt: '{prompt}'\n"

    with pytest.raises(WorkflowError) as exc_info:
        load_one(tmp_path, body)

    assert "placeholder" in str(exc_info.value)


def test_render_prompt_substitutes_all_supported_placeholders() -> None:
    template = (
        "{workflow}|{run_id}|{event}|{branch}|{commit}|{short_commit}|{base_branch}|"
        "{{literal}}|{{unknown}}"
    )
    rendered = render_prompt(
        template,
        {
            "workflow": "code-review",
            "run_id": "code-review-20250101T000000Z-abcdef1-00ff",
            "event": "post-commit",
            "branch": "feature/x",
            "commit": "abcdef1234567890abcdef1234567890abcdef12",
            "short_commit": "abcdef1",
            "base_branch": "main",
        },
    )

    assert rendered == (
        "code-review|code-review-20250101T000000Z-abcdef1-00ff|post-commit|feature/x|"
        "abcdef1234567890abcdef1234567890abcdef12|abcdef1|main|{literal}|{unknown}"
    )


def test_branch_filter_treats_absent_include_as_everything(tmp_path: Path) -> None:
    workflow = load_one(tmp_path, "event: post-commit\nprompt: /review\n")

    assert workflow.branches.matches("main")
    assert workflow.branches.matches("feature/deep/nested")


def test_branch_filter_ignore_wins_over_include(tmp_path: Path) -> None:
    workflow = load_one(tmp_path, FULL_WORKFLOW)

    assert workflow.branches.matches("feature/one")
    assert workflow.branches.matches("feature/one/nested")
    assert not workflow.branches.matches("feature/skip/one")
    assert not workflow.branches.matches("main")
