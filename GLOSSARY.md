# devflow

devflow is event-driven automation for agentic software development: local Git hooks and GitHub Issues trigger declarative Workflows executed by isolated coding-agent Runs. This glossary fixes the shared vocabulary for that context.

## Language

**Event**:
An occurrence from an event source that triggers automation, such as a `post-commit` Git hook or a GitHub Issue label change.
_Avoid_: Trigger, job event

**Workflow**:
A declarative definition of what should happen for matching Events, including its branch filters, prompt, and output settings.
_Avoid_: Job, task, pipeline

**Branch filter**:
A Workflow rule that decides whether an Event's branch is eligible to start a Run.
_Avoid_: Branch rule, ignore list, branch matcher

**Dispatcher**:
The component that decides whether an Event matches any Workflow and starts the resulting Runs.
_Avoid_: Scheduler, router, job runner

**Run**:
A single execution of a Workflow for one Event, identified by a unique run ID.
_Avoid_: Job, task, invocation, execution

**Runner**:
The component that executes a Run in isolation and produces its Report.
_Avoid_: Executor

**Report**:
The Markdown artifact that records the outcome and output of a Run.
_Avoid_: Log, summary, result artifact

**Base branch**:
The branch against which a review compares a commit's changes.
_Avoid_: Target branch, main branch

**Loop guard**:
The protection that prevents agent-originated Events from starting new Runs.
_Avoid_: Recursion guard, loop prevention
