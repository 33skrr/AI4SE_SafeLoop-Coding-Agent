# SafeLoop Coding Agent Harness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Status convention:** The checkboxes below preserve the original execution plan and are not the live completion source. The dated `Execution Status` section at the end is authoritative; cold-start review amendments are tracked in Task 13.

**Goal:** Build a governance-focused Python Coding Agent Harness that can safely edit a bounded workspace, run pytest, learn from deterministic feedback, pause for approval, and expose the full audit trail through a minimal WebUI.

**Architecture:** A synchronous `AgentLoop` requests one typed action at a time from an injected provider. Deterministic project code validates the action, applies guardrails, dispatches file or pytest tools, persists every transition in SQLite, and builds a bounded next-turn context. FastAPI wraps the same service layer; MockLLM drives all offline tests and the public demonstration, while the OpenAI adapter remains optional.

**Tech Stack:** Python 3.11+, FastAPI, Jinja2, Pydantic 2, SQLite, pytest, httpx, keyring, OpenAI Python SDK, Docker, GitLab CI.

---

## File Map

- `pyproject.toml`: package metadata, runtime dependencies, pytest configuration, and command entry point.
- `src/safeloop/config.py`: validated limits, file policies, provider settings, and public-demo restrictions.
- `src/safeloop/models.py`: action protocol, task states, policy decisions, feedback, and persisted record models.
- `src/safeloop/guardrails.py`: resolved-path containment, sensitive-file checks, symlink protection, and approval policy.
- `src/safeloop/feedback.py`: deterministic pytest-output parsing.
- `src/safeloop/tools.py`: bounded file reads/writes and argument-array pytest execution.
- `src/safeloop/storage.py`: SQLite schema, transactions, task/action/approval records, memory, and startup interruption recovery.
- `src/safeloop/providers.py`: provider protocol, bounded context, MockLLM, and OpenAI adapter.
- `src/safeloop/credentials.py`: keyring/secret-file/environment credential lookup without plaintext status responses.
- `src/safeloop/loop.py`: action parsing, retry rules, governance, tool dispatch, feedback injection, and stopping conditions.
- `src/safeloop/service.py`: single-active-task coordination, background execution, and approval/rejection commands.
- `src/safeloop/web.py`: FastAPI application factory, JSON endpoints, and HTML routes.
- `src/safeloop/templates/`: operator console, task timeline, and approval views.
- `src/safeloop/static/styles.css`: restrained operational UI styling.
- `src/safeloop/demo.py`: deterministic mechanism demonstrations and temporary demo workspace creation.
- `tests/`: unit, integration, API, and mechanism tests with no network access.
- `Dockerfile`, `.dockerignore`, `.gitignore`, `.gitlab-ci.yml`: distribution and CI.
- `README.md`: local, Mock, OpenAI, Docker, public-demo, security, and verification instructions.

## Task 1: Package Skeleton, Configuration, and Action Protocol

**Files:**
- Create: `pyproject.toml`
- Create: `src/safeloop/__init__.py`
- Create: `src/safeloop/config.py`
- Create: `src/safeloop/models.py`
- Create: `tests/test_config.py`
- Create: `tests/test_models.py`

- [ ] **Step 1: Write failing configuration and action-model tests**

```python
# tests/test_models.py
import pytest
from pydantic import ValidationError

from safeloop.models import FinishAction, ReadFileAction, RunTestsAction, WriteFileAction, parse_action


def test_parse_each_allowed_action() -> None:
    assert parse_action({"type": "read_file", "path": "src/app.py"}) == ReadFileAction(path="src/app.py")
    assert parse_action({"type": "write_file", "path": "src/app.py", "content": "x = 1\n"}) == WriteFileAction(path="src/app.py", content="x = 1\n")
    assert parse_action({"type": "run_tests", "target": "tests/test_app.py"}) == RunTestsAction(target="tests/test_app.py")
    assert parse_action({"type": "finish", "summary": "tests pass"}) == FinishAction(summary="tests pass")


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "shell", "command": "dir"},
        {"type": "read_file", "path": "C:/secrets.txt"},
        {"type": "read_file", "path": ""},
        {"type": "finish", "summary": "ok", "extra": True},
    ],
)
def test_reject_invalid_action_payloads(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        parse_action(payload)
```

```python
# tests/test_config.py
import pytest
from pydantic import ValidationError

from pathlib import Path

from safeloop.config import Settings, load_settings


def test_secure_defaults_and_limits() -> None:
    settings = Settings()
    assert settings.max_steps == 8
    assert settings.max_read_bytes == 65_536
    assert settings.pytest_timeout_seconds == 30
    assert ".py" in settings.allowed_extensions


def test_reject_out_of_range_step_limit() -> None:
    with pytest.raises(ValidationError):
        Settings(max_steps=21)


def test_load_validated_yaml_overrides(tmp_path: Path) -> None:
    path = tmp_path / "safeloop.yaml"
    path.write_text("max_steps: 4\npytest_timeout_seconds: 12\n", encoding="utf-8")
    settings = load_settings(path)
    assert settings.max_steps == 4
    assert settings.pytest_timeout_seconds == 12


def test_yaml_rejects_unknown_settings(tmp_path: Path) -> None:
    path = tmp_path / "safeloop.yaml"
    path.write_text("arbitrary_shell: true\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(path)
```

- [ ] **Step 2: Run the tests and verify import failures**

Run: `python -m pytest tests/test_config.py tests/test_models.py -v`

Expected: collection fails because `safeloop` does not exist.

- [ ] **Step 3: Add packaging, validated settings, enums, and strict action models**

`pyproject.toml` must use a `src` layout, expose `safeloop = "safeloop.web:main"`, and declare `fastapi`, `jinja2`, `python-multipart`, `pydantic>=2`, `pyyaml`, `uvicorn`, `keyring`, and `openai`; the `test` extra must declare `pytest` and `httpx`.

Use these exact public models in `src/safeloop/models.py`:

```python
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReadFileAction(StrictModel):
    type: Literal["read_file"] = "read_file"
    path: str = Field(min_length=1, max_length=1_024)


class WriteFileAction(StrictModel):
    type: Literal["write_file"] = "write_file"
    path: str = Field(min_length=1, max_length=1_024)
    content: str


class RunTestsAction(StrictModel):
    type: Literal["run_tests"] = "run_tests"
    target: str = Field(default="", max_length=1_024)


class FinishAction(StrictModel):
    type: Literal["finish"] = "finish"
    summary: str = Field(min_length=1, max_length=4_000)


Action = Annotated[
    Union[ReadFileAction, WriteFileAction, RunTestsAction, FinishAction],
    Field(discriminator="type"),
]
_ACTION_ADAPTER = TypeAdapter(Action)


def parse_action(payload: object) -> Action:
    return _ACTION_ADAPTER.validate_python(payload)
```

Also define `TaskStatus`, `PolicyDecision`, `GuardrailResult`, `ToolResult`, `TestFeedback`, `TaskRecord`, `ActionRecord`, `ApprovalRecord`, and `MemoryEntry` with the field names from `SPEC.md`. `Settings` must use `extra="forbid"`, validate `max_steps` in `1..20`, positive byte/time limits, normalized extension strings, sensitive patterns, and `public_demo: bool = False`. Add hard caps of 64 KiB reads, 64 KiB approval-free writes, 1 MiB absolute writes, 1,100,000-byte action JSON, 20,000-character tool output, and 30-second pytest timeout. YAML may only select a subset of default extensions, add sensitive patterns, or lower limits; widening requires an explicit unsafe-local flag that public-demo mode rejects. `load_settings(path)` must use `yaml.safe_load`, require a mapping, and pass the result through `Settings.model_validate` so unknown or unsafe configuration fails startup.

- [ ] **Step 4: Run model tests**

Run: `python -m pytest tests/test_config.py tests/test_models.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit the protocol foundation**

```bash
git add pyproject.toml src/safeloop tests/test_config.py tests/test_models.py
git commit -m "feat: define SafeLoop action protocol"
```

## Task 2: Path Policy and Governance Decisions

**Files:**
- Create: `src/safeloop/guardrails.py`
- Create: `tests/test_guardrails.py`

- [ ] **Step 1: Write failing policy tests for allow, approval, and deny**

```python
from pathlib import Path

import pytest

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.models import PolicyDecision, ReadFileAction, RunTestsAction, WriteFileAction


def test_allows_normal_source_write(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    result = Guardrail(Settings()).evaluate(tmp_path, WriteFileAction(path="src/app.py", content="x = 1\n"))
    assert result.decision is PolicyDecision.ALLOW


def test_requires_approval_for_test_write(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    result = Guardrail(Settings()).evaluate(tmp_path, WriteFileAction(path="tests/test_app.py", content="def test_x(): pass\n"))
    assert result.decision is PolicyDecision.REQUIRE_APPROVAL


@pytest.mark.parametrize("path", ["../outside.py", ".env", "private.pem", ".git/config"])
def test_denies_escape_and_sensitive_paths(tmp_path: Path, path: str) -> None:
    result = Guardrail(Settings()).evaluate(tmp_path, ReadFileAction(path=path))
    assert result.decision is PolicyDecision.DENY


def test_denies_symlink_escape(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside")
    link = tmp_path / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    result = Guardrail(Settings()).evaluate(tmp_path, ReadFileAction(path="link/secret.py"))
    assert result.decision is PolicyDecision.DENY


def test_only_allows_pytest_targets_under_tests(tmp_path: Path) -> None:
    assert Guardrail(Settings()).evaluate(tmp_path, RunTestsAction(target="tests/test_app.py")).decision is PolicyDecision.ALLOW
    assert Guardrail(Settings()).evaluate(tmp_path, RunTestsAction(target="src/app.py")).decision is PolicyDecision.DENY
```

- [ ] **Step 2: Verify the tests fail because the guardrail is missing**

Run: `python -m pytest tests/test_guardrails.py -v`

Expected: collection fails on `safeloop.guardrails`.

- [ ] **Step 3: Implement resolved-path containment and the three-way policy**

`Guardrail.evaluate(workspace: Path, action: Action) -> GuardrailResult` must:

1. Reject absolute paths before resolution.
2. Resolve `workspace` and `workspace / relative_path` with `strict=False`.
3. require `target.is_relative_to(workspace)` after resolution and reject every existing symlink component.
4. Reject every path component matching `.env`, `.env.*`, `*.pem`, `*.key`, or `.git/config` case-insensitively.
5. Reject disallowed extensions and missing parent directories for writes.
6. Return the complete risk-reason set and `REQUIRE_APPROVAL` for writes under `tests/`, encoded content above `max_write_bytes_without_approval`, or truncation of an existing non-empty file; deny content above the 1 MiB hard cap.
7. Allow an empty pytest target as the whole suite; otherwise allow only `tests`, descendants of `tests`, or `test_*.py`/`*_test.py` files inside the workspace.
8. Return stable reason codes such as `path_escape`, `sensitive_path`, `unsupported_extension`, `test_write`, and `large_write` for audit assertions.

- [ ] **Step 4: Run the policy tests**

Run: `python -m pytest tests/test_guardrails.py -v`

Expected: all tests pass; the symlink test may be skipped on hosts without symlink permission.

- [ ] **Step 5: Commit governance rules**

```bash
git add src/safeloop/guardrails.py tests/test_guardrails.py
git commit -m "feat: enforce workspace governance"
```

## Task 3: Bounded File Tools and Pytest Feedback

**Files:**
- Create: `src/safeloop/feedback.py`
- Create: `src/safeloop/tools.py`
- Create: `tests/test_file_tools.py`
- Create: `tests/test_feedback.py`
- Create: `tests/test_pytest_runner.py`

- [ ] **Step 1: Write failing file-tool, feedback, and runner tests**

```python
# tests/test_file_tools.py
from pathlib import Path

from safeloop.config import Settings
from safeloop.tools import FileTools


def test_write_then_read_utf8_file(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    tools = FileTools(tmp_path, Settings())
    written = tools.write("src/app.py", "value = 42\n")
    read = tools.read("src/app.py")
    assert written.ok is True
    assert written.data["bytes_written"] == 11
    assert read.data["content"] == "value = 42\n"


def test_read_reports_non_utf8_without_raising(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_bytes(b"\xff")
    result = FileTools(tmp_path, Settings()).read("bad.py")
    assert result.ok is False
    assert result.error_code == "not_utf8"
```

```python
# tests/test_feedback.py
from safeloop.feedback import parse_pytest_feedback


def test_parse_failed_pytest_summary() -> None:
    feedback = parse_pytest_feedback(1, "1 failed, 3 passed in 0.12s\nFAILED tests/test_math.py::test_zero - ZeroDivisionError")
    assert feedback.passed is False
    assert feedback.passed_count == 3
    assert feedback.failed_count == 1
    assert "test_zero" in feedback.failure_summary
```

```python
# tests/test_pytest_runner.py
from pathlib import Path

from safeloop.config import Settings
from safeloop.tools import PytestRunner


def test_runner_executes_argument_array_and_returns_feedback(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    result = PytestRunner(tmp_path, Settings(pytest_timeout_seconds=10)).run("tests/test_ok.py")
    assert result.ok is True
    assert result.data["feedback"]["passed"] is True
    assert result.data["feedback"]["passed_count"] == 1
```

- [ ] **Step 2: Run the tests and observe missing implementations**

Run: `python -m pytest tests/test_file_tools.py tests/test_feedback.py tests/test_pytest_runner.py -v`

Expected: collection fails on missing modules.

- [ ] **Step 3: Implement tool results, byte/output caps, timeout, and parsing**

`FileTools` must receive the normalized path from the guardrail, repeat containment and symlink-chain validation immediately before I/O, catch filesystem/encoding errors, and return `ToolResult`. Writes use a same-directory temporary file plus `os.replace`; they never write directly to the original path. This closes the static-check/tool-use gap within the trusted-workspace threat model. `PytestRunner.run(target)` must call:

```python
args = [sys.executable, "-m", "pytest"]
if target:
    args.append(target)
completed = subprocess.run(
    args,
    cwd=self.workspace,
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    timeout=self.settings.pytest_timeout_seconds,
    shell=False,
    check=False,
)
```

Combine and cap stdout/stderr, preserve the exit code, treat `0` as passing, treat timeout as `error_code="pytest_timeout"`, and keep the raw capped output when summary parsing is incomplete. `parse_pytest_feedback` must use pytest summary-line regular expressions and never override the exit code as the authority.

Document and test the trust boundary: this invocation constrains the command line but does not sandbox Python imported by pytest. Public mode runs only server-generated fixtures; untrusted local repositories require an external container or VM with restricted filesystem, network, and process permissions.

- [ ] **Step 4: Run the tool tests**

Run: `python -m pytest tests/test_file_tools.py tests/test_feedback.py tests/test_pytest_runner.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit controlled tools**

```bash
git add src/safeloop/feedback.py src/safeloop/tools.py tests/test_file_tools.py tests/test_feedback.py tests/test_pytest_runner.py
git commit -m "feat: add bounded workspace tools"
```

## Task 4: SQLite Audit Repository and Memory

**Files:**
- Create: `src/safeloop/storage.py`
- Create: `tests/test_storage.py`
- Create: `tests/test_memory.py`

- [ ] **Step 1: Write failing persistence, recovery, and bounded-memory tests**

```python
from pathlib import Path

from safeloop.models import TaskStatus
from safeloop.storage import Repository


def test_task_action_and_approval_round_trip(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix math", str(tmp_path), "mock", 8)
    action = repo.record_action(task.id, 1, {"type": "write_file", "path": "tests/test_math.py", "content": "x"})
    approval = repo.create_approval(task.id, action.id, "test_write")
    assert repo.get_task(task.id).status is TaskStatus.PENDING
    assert repo.get_approval(approval.id).status == "PENDING"
    assert len(repo.list_actions(task.id)) == 1


def test_startup_marks_unfinished_tasks_interrupted(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    repo.update_task(task.id, status=TaskStatus.RUNNING)
    assert repo.interrupt_unfinished_tasks() == 1
    assert repo.get_task(task.id).status is TaskStatus.INTERRUPTED


def test_memory_search_is_deterministic_and_limited(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    for index in range(8):
        repo.add_memory("workspace", "project_rule", f"pytest rule {index}", ["pytest"])
    results = repo.search_memories("workspace", "pytest failure", limit=5)
    assert len(results) == 5
    assert [item.content for item in results] == [f"pytest rule {index}" for index in range(7, 2, -1)]
```

- [ ] **Step 2: Verify storage tests fail**

Run: `python -m pytest tests/test_storage.py tests/test_memory.py -v`

Expected: collection fails on `safeloop.storage`.

- [ ] **Step 3: Implement schema creation and transactional repository methods**

Create SQLite tables `tasks`, `actions`, `approvals`, and `memories` with foreign keys enabled. Store payloads and tool results as JSON, timestamps as UTC ISO-8601 strings, and all state transitions in one transaction with their audit row. Expose exactly the methods exercised above plus `update_action_decision`, `set_action_result`, `decide_approval`, `recent_actions`, and `active_task`. Search memory by lower-cased token intersection over tags and content, order by match count then newest `id`, and enforce the caller's hard limit.

- [ ] **Step 4: Run persistence tests**

Run: `python -m pytest tests/test_storage.py tests/test_memory.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit the audit repository**

```bash
git add src/safeloop/storage.py tests/test_storage.py tests/test_memory.py
git commit -m "feat: persist SafeLoop audit state"
```

## Task 5: Provider Boundary and Bounded Context

**Files:**
- Create: `src/safeloop/providers.py`
- Create: `tests/test_providers.py`

- [ ] **Step 1: Write failing provider tests**

```python
from safeloop.models import ReadFileAction
from safeloop.providers import AgentContext, MockLLM


def test_mock_llm_replays_actions_and_records_context() -> None:
    provider = MockLLM([{"type": "read_file", "path": "src/app.py"}])
    context = AgentContext(goal="inspect", memories=[], recent_actions=[], latest_test=None, remaining_steps=8)
    assert provider.next_action(context) == {"type": "read_file", "path": "src/app.py"}
    assert provider.contexts == [context]


def test_context_enforces_memory_and_action_caps() -> None:
    context = AgentContext(
        goal="fix",
        memories=[str(index) for index in range(8)],
        recent_actions=[{"step": index} for index in range(9)],
        latest_test=None,
        remaining_steps=3,
    )
    assert len(context.memories) == 5
    assert len(context.recent_actions) == 6
```

- [ ] **Step 2: Verify provider tests fail**

Run: `python -m pytest tests/test_providers.py -v`

Expected: collection fails on `safeloop.providers`.

- [ ] **Step 3: Implement the protocol, immutable context, and deterministic mock**

Define `LLMProvider` as a `Protocol` with `next_action(context: AgentContext) -> object`. `AgentContext` must copy and truncate memories to five and recent actions to six in a Pydantic `model_validator`. `MockLLM` must return queued payloads in order, record every context, and raise `ProviderError("mock action queue exhausted")` when empty. Provider exceptions must be domain exceptions rather than FastAPI exceptions.

- [ ] **Step 4: Run provider tests**

Run: `python -m pytest tests/test_providers.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit the provider boundary**

```bash
git add src/safeloop/providers.py tests/test_providers.py
git commit -m "feat: add injectable LLM providers"
```

## Task 6: Agent Loop, Feedback Injection, and Deterministic Stops

**Files:**
- Create: `src/safeloop/loop.py`
- Create: `tests/test_loop.py`

- [ ] **Step 1: Write failing multi-round loop tests**

```python
from pathlib import Path

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.models import TaskStatus
from safeloop.providers import MockLLM
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


def build_loop(tmp_path: Path, actions: list[dict[str, object]]) -> tuple[AgentLoop, Repository, MockLLM, str]:
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_math.py").write_text("from src.math import add\n\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")
    repo = Repository(tmp_path / "audit.db")
    task = repo.create_task("make add pass", str(tmp_path), "mock", 8)
    provider = MockLLM(actions)
    loop = AgentLoop(repo, provider, Guardrail(Settings()), ToolDispatcher(tmp_path, Settings()), Settings())
    return loop, repo, provider, task.id


def test_failure_feedback_changes_next_turn_and_finish_requires_fresh_pass(tmp_path: Path) -> None:
    loop, repo, provider, task_id = build_loop(tmp_path, [
        {"type": "write_file", "path": "src/math.py", "content": "def add(a, b):\n    return 0\n"},
        {"type": "run_tests", "target": "tests/test_math.py"},
        {"type": "finish", "summary": "premature"},
        {"type": "write_file", "path": "src/math.py", "content": "def add(a, b):\n    return a + b\n"},
        {"type": "run_tests", "target": "tests/test_math.py"},
        {"type": "finish", "summary": "fixed"},
    ])
    loop.run(task_id)
    assert repo.get_task(task_id).status is TaskStatus.SUCCEEDED
    assert provider.contexts[2].latest_test.passed is False
    assert len(repo.list_actions(task_id)) == 6


def test_two_invalid_actions_fail_task(tmp_path: Path) -> None:
    loop, repo, _, task_id = build_loop(tmp_path, [{"type": "shell"}, {"type": "shell"}])
    loop.run(task_id)
    assert repo.get_task(task_id).status is TaskStatus.FAILED


def test_step_limit_fails_without_finish(tmp_path: Path) -> None:
    loop, repo, _, task_id = build_loop(tmp_path, [{"type": "read_file", "path": "tests/test_math.py"}] * 8)
    loop.run(task_id)
    assert repo.get_task(task_id).status is TaskStatus.FAILED
    assert repo.get_task(task_id).error == "max_steps_exceeded"
```

The provider used by this test must conditionally choose the corrective write only when `latest_test.passed is False`; a fixed queue that would return the same write without feedback is insufficient. Add a second regression sequence, `run_tests(pass) -> write_file -> finish`, and assert that the stale pass is rejected until pytest passes again.

- [ ] **Step 2: Verify loop tests fail**

Run: `python -m pytest tests/test_loop.py -v`

Expected: collection fails on `safeloop.loop` or `ToolDispatcher`.

- [ ] **Step 3: Implement dispatcher and loop state machine**

`ToolDispatcher.execute(action)` must route only the three executable action types. `AgentLoop.run(task_id)` must set `RUNNING`, build context from at most five memories and six actions, request/parse one action, record the raw action, apply guardrails, and then:

- `DENY`: store the decision and feed the denial into the next turn without side effects.
- `REQUIRE_APPROVAL`: store the pending approval, set `WAITING_APPROVAL`, and return.
- `ALLOW`: execute, store `ToolResult`, and update latest test feedback for `run_tests`.
- `finish`: succeed only when latest test feedback exists, passes, and is bound to the current workspace revision; every successful write increments that revision and invalidates older test feedback.

Count every provider response as a step. Retry invalid output once across consecutive steps and fail after the second invalid output. Policy denials and action-scoped tool errors (`file_not_found`, `not_utf8`, size/parent errors, pytest failure or timeout) are recorded and returned as feedback; provider failures, database failures, action serialization failures, and execution-recovery mismatches are fatal. Fail at the configured maximum step count. Store a task summary memory only after a terminal state and mark non-success summaries so retrieval cannot treat them as verified project rules.

- [ ] **Step 4: Run loop tests and the existing unit suite**

Run: `python -m pytest tests/test_loop.py -v`

Expected: all loop tests pass.

Run: `python -m pytest -q`

Expected: all tests pass.

- [ ] **Step 5: Commit the feedback-driven loop**

```bash
git add src/safeloop/loop.py src/safeloop/tools.py tests/test_loop.py
git commit -m "feat: run governed agent feedback loop"
```

## Task 7: Approval Resume and Single-Task Service

**Files:**
- Create: `src/safeloop/service.py`
- Create: `tests/test_approval.py`
- Create: `tests/test_service.py`

- [ ] **Step 1: Write failing no-side-effect and revalidation tests**

```python
from pathlib import Path

from safeloop.models import TaskStatus


def test_test_write_waits_without_side_effect(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(tmp_path, [
        {"type": "write_file", "path": "tests/test_new.py", "content": "def test_new():\n    assert True\n"}
    ])
    service.run_now(task_id)
    assert service.get_task(task_id).status is TaskStatus.WAITING_APPROVAL
    assert not (tmp_path / "tests" / "test_new.py").exists()


def test_approved_action_is_revalidated_before_execution(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(tmp_path, [
        {"type": "write_file", "path": "tests/test_new.py", "content": "def test_new():\n    assert True\n"},
        {"type": "run_tests", "target": "tests/test_new.py"},
        {"type": "finish", "summary": "approved and passing"},
    ])
    service.run_now(task_id)
    approval = service.pending_approval(task_id)
    service.approve(approval.id, "reviewed")
    assert (tmp_path / "tests" / "test_new.py").exists()
    assert service.get_task(task_id).status is TaskStatus.SUCCEEDED


def test_rejection_terminates_task(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(tmp_path, [
        {"type": "write_file", "path": "tests/test_new.py", "content": "x = 1\n"}
    ])
    service.run_now(task_id)
    service.reject(service.pending_approval(task_id).id, "not allowed")
    assert service.get_task(task_id).status is TaskStatus.REJECTED
```

- [ ] **Step 2: Verify service tests fail**

Run: `python -m pytest tests/test_approval.py tests/test_service.py -v`

Expected: collection fails on `safeloop.service` and the missing shared fixture.

- [ ] **Step 3: Add service fixtures and implement approval commands**

Add `tests/conftest.py` with a `service_factory` fixture that creates `tests/`, a temporary SQLite repository, injected `MockLLM`, `AgentLoop`, and `TaskService`. Approval creation stores the complete risk-reason set, normalized target, existence marker, and preimage SHA-256. `approve` and `reject` use a single compare-and-set transaction so only `PENDING` can be decided once. `approve` loads the exact pending action, rechecks task state, risk reasons, target and preimage, marks changed approvals `STALE`, and executes only after a successful revalidation; an `INTERRUPTED` task cannot resume an old approval. `reject` records the human reason and sets `REJECTED`. `create_task` defines `PENDING`, `RUNNING`, and `WAITING_APPROVAL` as active and atomically claims the single activity slot in the same transaction, including concurrent HTTP requests. Public demo creates a fresh server-side workspace copy per task, ignores client paths, hides other task timelines, and cleans up terminal workspaces.

- [ ] **Step 4: Run approval and service tests**

Run: `python -m pytest tests/test_approval.py tests/test_service.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit human-in-the-loop service behavior**

```bash
git add src/safeloop/service.py tests/conftest.py tests/test_approval.py tests/test_service.py
git commit -m "feat: add approval state machine"
```

## Task 8: Credential Store and OpenAI Adapter

**Files:**
- Create: `src/safeloop/credentials.py`
- Modify: `src/safeloop/providers.py`
- Modify: `tests/conftest.py`
- Create: `tests/test_credentials.py`
- Create: `tests/test_openai_provider.py`

- [ ] **Step 1: Write failing credential and adapter tests with fakes**

```python
def test_credential_status_never_returns_plaintext(fake_keyring) -> None:
    store = CredentialStore(keyring_backend=fake_keyring)
    store.set("sk-secret")
    assert store.status() == {"configured": True, "source": "keyring"}
    assert "sk-secret" not in repr(store.status())
    store.clear()
    assert store.status() == {"configured": False, "source": None}


def test_openai_provider_requests_json_action(fake_openai_client) -> None:
    provider = OpenAIProvider(client=fake_openai_client, model="configured-model")
    payload = provider.next_action(AgentContext(goal="fix", memories=[], recent_actions=[], latest_test=None, remaining_steps=4))
    assert payload == {"type": "read_file", "path": "src/app.py"}
    request = fake_openai_client.responses.calls[0]
    assert request["model"] == "configured-model"
    assert "sk-" not in str(request)
```

- [ ] **Step 2: Verify credential tests fail**

Run: `python -m pytest tests/test_credentials.py tests/test_openai_provider.py -v`

Expected: missing credential and OpenAI classes.

- [ ] **Step 3: Implement credential precedence and a single-call OpenAI provider**

Add `fake_keyring` and `fake_openai_client` fixtures to `tests/conftest.py`; both must keep all data in memory. Credential precedence must be mounted secret file, keyring, then `OPENAI_API_KEY`; status returns only configured/effective source plus whether that source is read-only. `set` and `clear` affect only keyring and must not claim the effective credential changed while a higher-priority secret file or environment value remains active; both mutations are disabled in public-demo mode. `OpenAIProvider` must require a configured model string, make one Responses API call per action, request JSON output matching the four-action schema, parse the returned JSON object, and translate SDK/network errors to `ProviderError` without logging request headers, keys, or full prompts.

- [ ] **Step 4: Run adapter tests without network**

Run: `python -m pytest tests/test_credentials.py tests/test_openai_provider.py -v`

Expected: all tests pass and no network is used.

- [ ] **Step 5: Commit credential and provider integration**

```bash
git add src/safeloop/credentials.py src/safeloop/providers.py tests/conftest.py tests/test_credentials.py tests/test_openai_provider.py
git commit -m "feat: integrate protected OpenAI credentials"
```

## Task 9: FastAPI Operator Console

**Files:**
- Create: `src/safeloop/web.py`
- Create: `src/safeloop/templates/base.html`
- Create: `src/safeloop/templates/index.html`
- Create: `src/safeloop/templates/task.html`
- Create: `src/safeloop/static/styles.css`
- Modify: `tests/conftest.py`
- Create: `tests/test_web.py`

- [ ] **Step 1: Write failing API and HTML workflow tests**

```python
from fastapi.testclient import TestClient


def test_create_and_inspect_mock_task(app_factory, demo_workspace) -> None:
    client = TestClient(app_factory())
    response = client.post("/api/tasks", json={"goal": "fix add", "workspace": str(demo_workspace), "provider": "mock", "max_steps": 8})
    assert response.status_code == 201
    task_id = response.json()["id"]
    detail = client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    assert "actions" in detail.json()


def test_task_page_shows_timeline_and_approval_controls(app_factory, waiting_task_id) -> None:
    client = TestClient(app_factory())
    response = client.get(f"/tasks/{waiting_task_id}")
    assert response.status_code == 200
    assert "Approval required" in response.text
    assert "Approve" in response.text
    assert "Reject" in response.text


def test_public_demo_blocks_openai_credentials_and_arbitrary_path(public_app_factory, tmp_path) -> None:
    client = TestClient(public_app_factory())
    assert client.get("/api/credentials/status").status_code == 404
    response = client.post("/api/tasks", json={"goal": "inspect", "workspace": str(tmp_path), "provider": "openai", "max_steps": 8})
    assert response.status_code == 422
```

- [ ] **Step 2: Verify web tests fail**

Run: `python -m pytest tests/test_web.py -v`

Expected: missing application factory and fixtures.

- [ ] **Step 3: Implement application factory, endpoints, and operational templates**

Add `demo_workspace`, `app_factory`, `public_app_factory`, and `waiting_task_id` fixtures to `tests/conftest.py`; every fixture must inject MockLLM and a temporary database. Expose `create_app(settings, service, credential_store) -> FastAPI`. Required endpoints are `GET /`, `POST /api/tasks`, `GET /api/tasks/{id}`, `POST /api/approvals/{id}/approve`, `POST /api/approvals/{id}/reject`, and local-only credential status/set/clear endpoints. Creating a task through HTTP must schedule `TaskService.run_now` on a background thread and return the task record immediately. HTML must show goal, provider, state, step count, each action payload, guardrail decision/reason, tool result, latest pytest feedback, and approval reason/actions. Use semantic HTML, compact tables/timelines, CSRF-safe same-origin form posts, accessible labels, visible focus, and no arbitrary command input.

- [ ] **Step 4: Run API tests**

Run: `python -m pytest tests/test_web.py -v`

Expected: all tests pass.

- [ ] **Step 5: Commit the operator console**

```bash
git add src/safeloop/web.py src/safeloop/templates src/safeloop/static tests/conftest.py tests/test_web.py
git commit -m "feat: add SafeLoop operator console"
```

## Task 10: Deterministic Mechanism Demonstrations

**Files:**
- Create: `src/safeloop/demo.py`
- Create: `tests/test_demo.py`

- [ ] **Step 1: Write failing end-to-end mechanism tests**

```python
from safeloop.demo import run_approval_demo, run_feedback_demo, run_path_escape_demo


def test_path_escape_demo_is_denied() -> None:
    result = run_path_escape_demo()
    assert result["decision"] == "DENY"
    assert result["reason"] == "path_escape"


def test_feedback_demo_fails_then_corrects() -> None:
    result = run_feedback_demo()
    assert result["test_results"] == [False, True]
    assert result["status"] == "SUCCEEDED"


def test_approval_demo_has_no_preapproval_write() -> None:
    result = run_approval_demo()
    assert result["exists_before_approval"] is False
    assert result["exists_after_approval"] is True
```

- [ ] **Step 2: Verify demo tests fail**

Run: `python -m pytest tests/test_demo.py -v`

Expected: collection fails on `safeloop.demo`.

- [ ] **Step 3: Implement temporary-workspace demonstrations through production services**

Each function must create a `TemporaryDirectory`, construct the normal repository/guardrail/dispatcher/loop/service stack, execute fixed MockLLM actions, return a small JSON-serializable evidence dictionary, and clean up automatically. The feedback demo must write a wrong `add`, observe failed pytest feedback, write the correction, pass pytest, and finish. Add a `python -m safeloop.demo` entry that prints all three evidence objects as indented JSON.

- [ ] **Step 4: Run mechanism tests and the CLI demonstration**

Run: `python -m pytest tests/test_demo.py -v`

Expected: all tests pass.

Run: `python -m safeloop.demo`

Expected: JSON contains `DENY`, `[false, true]`, `SUCCEEDED`, and approval side-effect evidence.

- [ ] **Step 5: Commit reproducible evidence**

```bash
git add src/safeloop/demo.py tests/test_demo.py
git commit -m "test: add deterministic mechanism demos"
```

## Task 11: Distribution, CI, and Security Documentation

**Files:**
- Create: `.gitignore`
- Create: `.dockerignore`
- Create: `Dockerfile`
- Create: `.gitlab-ci.yml`
- Modify: `README.md`
- Create: `tests/test_distribution.py`

- [ ] **Step 1: Write failing distribution contract tests**

```python
from pathlib import Path


def test_gitignore_excludes_credentials_and_runtime_data() -> None:
    text = Path(".gitignore").read_text(encoding="utf-8")
    for pattern in [".env", "*.db", "*.sqlite", "*.log", ".safeloop/"]:
        assert pattern in text


def test_gitlab_ci_has_unit_test_job() -> None:
    text = Path(".gitlab-ci.yml").read_text(encoding="utf-8")
    assert "unit-test:" in text
    assert "python -m pytest" in text


def test_docker_runs_public_demo_by_default() -> None:
    text = Path("Dockerfile").read_text(encoding="utf-8")
    assert "SAFELOOP_PUBLIC_DEMO=1" in text
    assert "uvicorn" in text
```

- [ ] **Step 2: Verify distribution tests fail**

Run: `python -m pytest tests/test_distribution.py -v`

Expected: assertions fail because distribution files do not exist.

- [ ] **Step 3: Add reproducible packaging and complete README instructions**

The Docker image must install the package, run as a non-root user, expose port 8000, default to public-demo mode, create only a temporary bundled demo workspace, and accept a read-only secret file path for local private deployments. GitLab CI must use Python 3.11+, install `.[test]`, and define a `unit-test` job that runs `python -m pytest -q` with no API key. README must include architecture, local setup, Mock usage, hidden credential setup, configurable model identifier, Docker commands, public/private mode differences, threat model, mechanism demo, test command, and the statement that environment variables are plaintext process-visible compatibility inputs.

- [ ] **Step 4: Run distribution and full offline tests**

Run: `python -m pytest tests/test_distribution.py -v`

Expected: all tests pass.

Run: `python -m pytest -q`

Expected: all tests pass without network or API credentials.

- [ ] **Step 5: Build and smoke-test the container**

Run: `docker build -t safeloop:local .`

Expected: image builds successfully.

Run: `docker run --rm -d -p 8000:8000 --name safeloop-smoke safeloop:local`

Expected: container starts and `GET http://127.0.0.1:8000/` returns HTTP 200.

Run: `docker stop safeloop-smoke`

Expected: the smoke-test container stops cleanly.

- [ ] **Step 6: Commit distribution files**

```bash
git add .gitignore .dockerignore Dockerfile .gitlab-ci.yml README.md tests/test_distribution.py
git commit -m "docs: package and document SafeLoop"
```

## Task 12: Final Acceptance and Course Evidence

**Files:**
- Modify: `SPEC_PROCESS.md`
- Modify: `AGENT_LOG.md`
- Create: `docs/verification/acceptance.md`

- [ ] **Step 1: Run the complete acceptance matrix from a clean environment**

Run: `python -m pip install -e ".[test]"`

Expected: editable installation completes.

Run: `python -m pytest -q`

Expected: the complete suite passes with no network and no API key.

Run: `python -m safeloop.demo`

Expected: all three governance/feedback mechanisms produce passing evidence.

Run a credential scan over the working tree, runtime database/log/snapshot directories, and every commit returned by `git rev-list --all`; exclude only documented placeholder patterns and this plan's command text.

Expected: no credential values are found in current files, runtime artifacts, or reachable history.

- [ ] **Step 2: Record exact verification evidence**

Create `docs/verification/acceptance.md` with the date, Python version, OS, commands, exit codes, pytest totals, demonstration JSON, Docker image result, WebUI smoke result, and any unavailable external checks. Do not report GitLab pipeline or public URL success unless those external systems were actually exercised.

- [ ] **Step 3: Perform the cold-start specification review required by `SPEC_PROCESS.md`**

Give a fresh reviewing agent only `SPEC.md` and `PLAN.md`; ask it to identify blocking ambiguities, incorrect assumptions, missing acceptance coverage, and places where it would implement behavior differently. Record its exact questions and findings in `SPEC_PROCESS.md`, then amend `SPEC.md` and `PLAN.md` only for confirmed gaps. Preserve a concise before/after change log rather than claiming feedback that was not received.

- [ ] **Step 4: Update the agent log with implementation and human interventions**

Append dated entries naming each Superpowers skill used, test/review outcome, user choices, deviations from plan, and lessons. Distinguish local evidence from remote GitLab/public-deployment evidence.

- [ ] **Step 5: Run final verification after documentation changes**

Run: `python -m pytest -q`

Expected: all tests still pass.

Run: `git status --short`

Expected: only intentional project files are modified or untracked.

- [ ] **Step 6: Commit acceptance evidence**

```bash
git add SPEC.md SPEC_PROCESS.md AGENT_LOG.md PLAN.md docs/verification/acceptance.md
git commit -m "docs: record SafeLoop acceptance evidence"
```

## Task 13: Cold-Start Review Remediation and External Release

**Files:**
- Modify: `src/safeloop/config.py`
- Modify: `src/safeloop/models.py`
- Modify: `src/safeloop/guardrails.py`
- Modify: `src/safeloop/tools.py`
- Modify: `src/safeloop/storage.py`
- Modify: `src/safeloop/loop.py`
- Modify: `src/safeloop/service.py`
- Modify: `src/safeloop/credentials.py`
- Modify: `src/safeloop/web.py`
- Modify: `src/safeloop/demo.py`
- Modify: `tests/test_config.py`, `tests/test_models.py`, `tests/test_guardrails.py`, `tests/test_file_tools.py`, `tests/test_storage.py`, `tests/test_loop.py`, `tests/test_approval.py`, `tests/test_service.py`, `tests/test_credentials.py`, `tests/test_web.py`, `tests/test_demo.py`
- Modify: `README.md`, `docs/verification/acceptance.md`

- [ ] **Step 1: Add failing boundary and freshness tests**

Add named regressions for the hard action/write/path limits, secure YAML envelope, stale-pass invalidation, conditional feedback-driven Mock behavior, empty-file truncation approval, and tool-time symlink replacement rejection. The stale-pass sequence must be exactly `run_tests(pass) -> write_file -> finish`, followed by a fresh passing test and accepted finish.

Run: `python -m pytest tests/test_config.py tests/test_models.py tests/test_guardrails.py tests/test_file_tools.py tests/test_loop.py tests/test_demo.py -v`

Expected: new assertions fail against the pre-review implementation.

- [ ] **Step 2: Implement bounded actions, fresh test evidence, and safe file replacement**

Enforce the limits and configuration directions from `SPEC.md`; store a monotonic workspace revision on each task and test result; invalidate passing evidence after every successful write. Revalidate the resolved target and symlink chain inside `FileTools`, write through a same-directory temporary file, flush it, and atomically replace the target. The conditional Mock must assert the failed `latest_test` context before returning its correction.

Run: `python -m pytest tests/test_config.py tests/test_models.py tests/test_guardrails.py tests/test_file_tools.py tests/test_loop.py tests/test_demo.py -v`

Expected: all focused boundary and feedback tests pass.

- [ ] **Step 3: Add failing persistence, approval, and concurrency tests**

Cover action decision/execution/feedback timestamps, `EXECUTING/EXECUTED` recovery, simultaneous risk reasons, approval compare-and-set, changed preimage becoming `STALE`, old approval rejection after restart, and two concurrent task creations yielding exactly one active task.

Run: `python -m pytest tests/test_storage.py tests/test_approval.py tests/test_service.py -v`

Expected: new assertions fail against the pre-review schema and service.

- [ ] **Step 4: Implement durable execution and atomic lifecycle transitions**

Migrate SQLite without losing existing rows; make the database claim the active slot and decide approvals atomically; journal file actions as `EXECUTING` before I/O and `EXECUTED` after result persistence. Recovery compares the intended and observed SHA-256, marks uncertain work `INTERRUPTED`, and never automatically replays an action. Persist all timestamps and approval preimage fields defined in `SPEC.md`.

Run: `python -m pytest tests/test_storage.py tests/test_approval.py tests/test_service.py -v`

Expected: all persistence, approval, and concurrency tests pass.

- [ ] **Step 5: Implement credential-source semantics and per-task public isolation**

Make credential status report the effective source and read-only flag; keyring mutation must not claim it changed a higher-priority source. In public mode, ignore client workspace paths, clone a pristine fixture for each task, use unguessable task identifiers, prevent cross-task listing, and delete each task workspace after its terminal evidence has been persisted.
In local mode, credential and state-changing routes must require both a loopback TCP peer and a loopback/localhost Host so DNS rebinding cannot satisfy same-origin checks with an attacker domain.

Run: `python -m pytest tests/test_credentials.py tests/test_web.py tests/test_service.py -v`

Expected: source-precedence and two-client isolation tests pass without network or real credentials.

- [ ] **Step 6: Verify distribution and external acceptance**

Run the complete local suite, deterministic demo, package build, Docker build/start/health check, working-tree/runtime/history credential scan, and `git diff --check`. Push the exact commit to NJU GitLab, wait for the `unit-test` job, and record its URL, SHA, and passing status. Deploy that image, then use an external client to verify the public URL, health endpoint, Mock task, per-task workspace isolation, and inability to submit an arbitrary server path. Missing Docker, GitLab, or hosting access remains an explicit incomplete acceptance item.

- [ ] **Step 7: Commit remediation evidence**

```bash
git add SPEC.md PLAN.md SPEC_PROCESS.md REFLECTION.md AGENT_LOG.md README.md docs/verification/acceptance.md src tests
git commit -m "fix: close cold-start review gaps"
```

## Plan Self-Review

- Spec coverage: Tasks 1-8 cover action validation, governance, tools, feedback, memory, credentials, persistence, approvals, and deterministic stopping; Tasks 9-10 cover the WebUI and mechanism demonstrations; Tasks 11-12 cover distribution, the initial acceptance pass, and cold-start review. Task 13 closes the review gaps and performs the required GitLab/public deployment acceptance.
- Scope: one integrated plan is retained because the graded behavior is the cross-component loop; each task still produces an independently testable increment.
- Type consistency: the plan consistently uses `Settings`, `Action`, `GuardrailResult`, `ToolResult`, `TestFeedback`, `Repository`, `AgentContext`, `LLMProvider`, `MockLLM`, `AgentLoop`, and `TaskService`.
- Safety: no task grants arbitrary shell access to the product; shell commands in this document are developer verification commands only.
- External claims: GitLab pipeline success and a public WebUI URL remain explicit external acceptance items and must not be claimed from local tests alone.
## Execution Status (2026-08-15)

Tasks 1-11 are implemented and committed. Task 12 local acceptance produced
an initial `94 passed, 1 skipped`, a successful editable install, demo,
working-tree credential scan, wheel build, and local WebUI smoke test. The
SPEC/PLAN-only cold-start review completed in task
`01a000d7-d97c-7e60-bbdd-44c611cc17dd` and produced the Task 13 amendments.

Task 13 steps 1-5 are implemented locally with explicit red-green regressions.
The fresh full suite is `126 passed, 3 skipped`; the focused boundary,
persistence, and public-mode groups are `61 passed, 3 skipped`, `20 passed`,
and `25 passed`. The deterministic demo, wheel build, wheel resource check,
working-tree scan, reachable-history scan, and `git diff --check` pass. The
three skips are Windows symlink-creation cases. Docker is unavailable, the
repository has no NJU GitLab remote, and no public deployment URL was tested;
therefore Task 13 step 6 remains externally incomplete. Step 7 is complete
only after the remediation commit is created.
