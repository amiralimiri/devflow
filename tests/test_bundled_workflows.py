from __future__ import annotations

from pathlib import Path

from devflow.workflows import load_workflows, render_prompt

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_bundled_code_review_workflow_is_valid() -> None:
    workflows = load_workflows(REPO_ROOT)
    assert "code-review" in workflows

    workflow = workflows["code-review"]
    assert workflow.event == "post-commit"
    assert workflow.base_branch == "auto"
    assert workflow.branches.ignore == ("main", "master", "agent/*")
    assert workflow.model is None
    assert workflow.timeout_seconds == 1800
    assert workflow.output_dir == ".devflow/runs"
    assert "/code-review" in workflow.prompt
    assert "{base_branch}...{commit}" in workflow.prompt


def test_bundled_code_review_prompt_renders_run_context() -> None:
    workflow = load_workflows(REPO_ROOT)["code-review"]
    commit = "abcdef1234567890abcdef1234567890abcdef12"

    rendered = render_prompt(
        workflow.prompt,
        {
            "workflow": "code-review",
            "run_id": "code-review-20250101T000000Z-abcdef1-00ff",
            "event": "post-commit",
            "branch": "feature/example",
            "commit": commit,
            "short_commit": commit[:7],
            "base_branch": "main",
        },
    )

    assert rendered.startswith("/code-review")
    assert commit in rendered
    assert "feature/example" in rendered
    assert f"main...{commit}" in rendered
