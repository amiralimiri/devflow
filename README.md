# devflow

Event-driven automation for agentic software development workflows, powered by [`opencode`](https://opencode.ai), [Matt Pocock's AI Skills](https://www.aihero.dev/skills), and GitHub.

`devflow` connects everyday development events—local Git hooks and GitHub Issues—to declarative YAML workflows so coding agents can review code, diagnose bugs, implement specs, and continuously improve repository guidelines without interfering with your active working tree.

## Architecture

`devflow` separates **event sources** from the **execution engine** and **workflow definitions**, making it easy to start locally and later move triggers to CI/CD without rewriting the core:

```text
Event Sources                 Core Engine (Python / uv)             Declarative Workflows
┌──────────────────┐          ┌──────────────────────────┐          ┌──────────────────────┐
│ Local Git Hooks  │────────▶│        Dispatcher        │─────────▶│ workflows/           │
│ (commit, merge)  │          └────────────┬─────────────┘          │  ├─ review.yaml      │
└──────────────────┘                       │                        │  ├─ implement.yaml   │
                                           ▼                        │  ├─ diagnose.yaml    │
┌──────────────────┐          ┌──────────────────────────┐          │  └─ retro.yaml       │
│ GitHub Issues    │────────▶│  Isolated Runner         │           └──────────────────────┘
│ (gh poller / CI) │          │  • git worktree          │
└──────────────────┘          │  • headless opencode     │
                              │  • loop guardrails       │
                              │  • run logs & artifacts  │
                              └──────────────────────────┘
```

### Core Design Principles

- **Thin Orchestrator, Declarative Workflows:** Shared mechanics (event routing, isolated `git worktree` lifecycle, headless `opencode` invocation, logging, and loop prevention) live in a minimal Python core. Each trigger is defined independently as a small YAML file.
- **Isolated Execution:** Every automated run executes inside a temporary `git worktree` so background agents never modify uncommitted local work or switch your active branch.
- **Safety Guardrails by Default:**
  - Agents never push directly to `main` or force-push.
  - Infinite loop protection via `AGENT_RUN=1` and ignored branch prefixes (`agent/`).
  - Code-modifying workflows always output to dedicated `agent/*` branches or Draft PRs for human review.
- **Dogfooding First:** `devflow` is built and maintained using its own workflows and Matt Pocock's skill chain (`/grill-with-docs` → `/to-spec` → `/to-tickets` → `/implement-spec` → `/code-review` → `/retro`).

## Roadmap

| Phase                       | Event Source & Trigger                    | Automated Workflow                                          | Output                                           |
| --------------------------- | ----------------------------------------- | ----------------------------------------------------------- | ------------------------------------------------ |
| **1. Code Review**          | Local `post-commit` (non-`main` branches) | `/code-review` against `main` diff                          | Markdown report in `.devflow/runs/`              |
| **2. Issue Implementation** | GitHub Issue labeled `ready-to-agent`     | `/to-tickets` → `/implement-spec` (`/tdd`) → `/code-review` | New `agent/issue-<id>` branch / Draft PR         |
| **3. Bug Diagnosis**        | GitHub Issue labeled `bug`                | `/diagnosing-bugs` → failing repro test → `/tdd` fix        | New `agent/fix-<id>` branch / Draft PR           |
| **4. Post-Merge Retro**     | Local `post-merge` on `main`              | `/retro` + `/writing-for-agents`                            | Suggested updates to `AGENTS.md` / `GLOSSARY.md` |

## Project Structure

```text
devflow/
├── src/
│   └── devflow/          # Core CLI, event adapters, dispatcher, worktree & opencode runner
├── tests/                # Pytest test suite
├── workflows/            # Declarative YAML workflow definitions per trigger
├── .githooks/            # Version-controlled local Git hooks
├── pyproject.toml        # Project config and dependencies (managed by uv)
└── README.md
```

## Prerequisites

- **Python 3.12+**
- **[`uv`](https://docs.astral.sh/uv/)** for environment and package management
- **Git** (on Windows, Git for Windows with Git Bash)
- **[GitHub CLI (`gh`)](https://cli.github.com/)** authenticated with `gh auth login`
- **[`opencode`](https://opencode.ai)** available in your `PATH`
- **Node.js / `npx`** for installing and updating `mattpocock/skills`

## Setup

```bash
# 1. Install dependencies
uv sync

# 2. Install Matt Pocock's agent skills (if not already installed)
npx skills@latest add mattpocock/skills

# 3. Verify GitHub CLI authentication
gh auth status

# 4. Point Git to the repository's hooks directory
git config core.hooksPath .githooks
```

## Development Commands

```bash
# Run test suite
uv run pytest

# Lint code
uv run ruff check .

# Format code
uv run ruff format .
```

## License

MIT
