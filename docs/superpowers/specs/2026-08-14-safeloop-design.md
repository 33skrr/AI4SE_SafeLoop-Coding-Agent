# SafeLoop Design

## Summary

SafeLoop is a small, governance-focused Coding Agent Harness for Python/pytest projects. A real or mock LLM proposes one structured action at a time. Project-owned code validates, governs, executes, records, feeds back, and stops the loop. No existing agent runner is used.

## Scope

- Read and write allowed text files inside one Python workspace.
- Run controlled pytest targets without an arbitrary shell.
- Parse test results and feed them into the next model decision.
- Deny dangerous actions and pause selected writes for human approval.
- Persist tasks, actions, approvals, summaries, and audit records in SQLite.
- Provide a minimal FastAPI/Jinja2 operator console.
- Support deterministic MockLLM tests and an optional OpenAI provider.

Out of scope: multi-language projects, arbitrary shell, Git push, publishing, database operations, multi-user collaboration, distributed workers, and full IDE features.

## Architecture

```text
Browser
  -> FastAPI WebUI
  -> TaskService
  -> AgentLoop <-> LLMProvider
  -> Guardrail
  -> ToolDispatcher -> FileTools / PytestRunner -> FeedbackParser
  -> Repository -> SQLite
  -> CredentialStore -> OS keyring
```

Each component has a narrow interface and can be tested with deterministic inputs. The loop receives an action from `LLMProvider`, parses it into a Pydantic model, passes it through `Guardrail`, dispatches allowed actions, stores results, and constructs the next bounded context.

## Action Protocol

Allowed actions are `read_file`, `write_file`, `run_tests`, and `finish`. LLMs cannot provide arbitrary commands. The Harness converts `run_tests` to an argument-array invocation of `python -m pytest` with a fixed working directory, timeout, and output cap.

`finish` succeeds only when the latest authoritative test feedback is passing. Invalid model output is retried once, then fails deterministically.

## Governance Contribution

Governance is the primary contribution:

- Strict action schema.
- Resolved-path workspace boundary.
- Sensitive-file patterns.
- Symbolic-link escape prevention.
- Three-way policy result: allow, require approval, deny.
- Approval state machine with no pre-approval side effects.
- Guardrail re-evaluation after approval.
- Structured audit trail.

Normal source edits are allowed automatically. Writes under `tests/` and writes over 64 KiB require approval. Path escape, sensitive files, unknown actions, deletion, and arbitrary shell are denied.

## Feedback Loop

Pytest exit status is authoritative. A deterministic parser produces pass/fail counts and a concise failure summary. That result is stored and included in the next model context. The MockLLM demonstration first produces a failing implementation, observes the feedback, produces a corrected implementation, and then finishes after tests pass.

## Memory

SQLite stores project rules and task summaries with tags. Retrieval uses deterministic tag/keyword matching and hard result limits. Each model call receives at most five memories and six recent action results, not the full history.

## Security and Credentials

Local API keys are stored through Python keyring in Windows Credential Manager. The application supports hidden setup, status without plaintext, update, and clear. Keys never enter SQLite, logs, prompts, source, or Git. Containers prefer mounted secret files or platform secrets; environment variables are a documented compatibility fallback.

The public deployment is Mock-only and operates on a temporary bundled demo workspace. It disables arbitrary server paths, real-provider selection, and credential-management endpoints.

## UI and Error Handling

The operator console creates a task, shows status and action history, presents approval decisions, and shows final test feedback. Only one task runs at a time. LLM errors, missing files, pytest timeout, and tool failures become recorded task events rather than server crashes. Interrupted tasks are marked on startup and are not resumed automatically.

## Testing

Core tests use injected MockLLM instances and no network. Coverage focuses on the loop, action parsing, tool dispatch, path policy, approval side effects, feedback injection, stopping conditions, bounded memory, and Web API behavior. A deterministic mechanism demo covers a denied path escape, failure-driven correction, and approval-before-write.

## Distribution

The project ships with Docker, a documented local Python path, and GitLab CI containing a `unit-test` job. A public Mock-only WebUI demonstrates the mechanisms safely. Full local mode can operate on a user-selected workspace and optionally use the configured OpenAI model.

