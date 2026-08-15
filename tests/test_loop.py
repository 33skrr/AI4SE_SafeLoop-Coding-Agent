import json
from pathlib import Path
from typing import Any

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.models import PolicyDecision, TaskStatus
from safeloop.providers import MockLLM
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


def build_loop(
    tmp_path: Path,
    actions: list[object],
    *,
    max_steps: int = 8,
) -> tuple[AgentLoop, Repository, MockLLM, str]:
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "tests" / "test_math.py").write_text(
        "from src.math import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    settings = Settings(max_steps=max_steps, pytest_timeout_seconds=10)
    repo = Repository(tmp_path / "audit.db")
    task = repo.create_task("make add pass", str(tmp_path), "mock", max_steps)
    provider = MockLLM(actions)
    loop = AgentLoop(
        repo,
        provider,
        Guardrail(settings),
        ToolDispatcher(tmp_path, settings),
        settings,
    )
    return loop, repo, provider, task.id


def test_failure_feedback_changes_next_turn_and_finish_requires_pass(
    tmp_path: Path,
) -> None:
    def correct_after_failure(context: Any) -> dict[str, object]:
        assert context.latest_test is not None
        assert context.latest_test.passed is False
        return {
            "type": "write_file",
            "path": "src/math.py",
            "content": "def add(a, b):\n    return a + b\n",
        }

    loop, repo, provider, task_id = build_loop(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "src/math.py",
                "content": "def add(a, b):\n    return 0\n",
            },
            {"type": "run_tests", "target": "tests/test_math.py"},
            {"type": "finish", "summary": "premature"},
            correct_after_failure,
            {"type": "run_tests", "target": "tests/test_math.py"},
            {"type": "finish", "summary": "fixed"},
        ],
    )
    loop.run(task_id)
    task = repo.get_task(task_id)
    assert task.status is TaskStatus.SUCCEEDED
    assert task.summary == "fixed"
    assert provider.contexts[2].latest_test.passed is False
    assert provider.contexts[3].recent_actions[-1]["error_code"] == "tests_not_passing"
    assert len(repo.list_actions(task_id)) == 6


def test_successful_write_invalidates_older_passing_test(tmp_path: Path) -> None:
    loop, repo, provider, task_id = build_loop(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "src/math.py",
                "content": "def add(a, b):\n    return a + b\n",
            },
            {"type": "run_tests", "target": "tests/test_math.py"},
            {
                "type": "write_file",
                "path": "src/math.py",
                "content": "def add(a, b):\n    return a + b\n",
            },
            {"type": "finish", "summary": "stale pass"},
            {"type": "run_tests", "target": "tests/test_math.py"},
            {"type": "finish", "summary": "fresh pass"},
        ],
    )

    loop.run(task_id)

    task = repo.get_task(task_id)
    assert task.status is TaskStatus.SUCCEEDED
    assert task.summary == "fresh pass"
    assert task.workspace_revision == 2
    assert provider.contexts[3].latest_test is None
    actions = repo.list_actions(task_id)
    feedback_revisions = [
        json.loads(action.tool_result_json)["data"]["feedback"][
            "workspace_revision"
        ]
        for action in actions
        if action.action_type == "run_tests" and action.tool_result_json
    ]
    assert feedback_revisions == [1, 2]
    stale_finish = actions[3]
    assert stale_finish.tool_result_json is not None
    assert "tests_not_passing" in stale_finish.tool_result_json


def test_oversized_raw_action_is_bounded_before_audit_persistence(
    tmp_path: Path,
) -> None:
    loop, repo, _, task_id = build_loop(
        tmp_path,
        [
            {
                "type": "read_file",
                "path": "src/math.py",
                "unexpected": "x" * 1_100_000,
            },
            {"type": "shell"},
        ],
    )

    loop.run(task_id)

    first = repo.list_actions(task_id)[0]
    assert len(first.payload_json.encode("utf-8")) < 1_000
    assert json.loads(first.payload_json)["error"] == "action_too_large"


def test_two_invalid_actions_fail_task(tmp_path: Path) -> None:
    loop, repo, _, task_id = build_loop(
        tmp_path,
        [{"type": "shell"}, {"type": "shell"}],
    )
    loop.run(task_id)
    task = repo.get_task(task_id)
    assert task.status is TaskStatus.FAILED
    assert task.error == "consecutive_invalid_actions"


def test_step_limit_fails_without_finish(tmp_path: Path) -> None:
    loop, repo, _, task_id = build_loop(
        tmp_path,
        [{"type": "read_file", "path": "tests/test_math.py"}] * 3,
        max_steps=3,
    )
    loop.run(task_id)
    task = repo.get_task(task_id)
    assert task.status is TaskStatus.FAILED
    assert task.error == "max_steps_exceeded"
    assert task.step_count == 3


def test_denied_path_has_no_side_effect_and_is_audited(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.py"
    outside.write_text("original\n", encoding="utf-8")
    loop, repo, provider, task_id = build_loop(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "../outside.py",
                "content": "changed\n",
            },
            {"type": "run_tests", "target": "tests/test_math.py"},
            {"type": "finish", "summary": "tests fail"},
            {"type": "finish", "summary": "still invalid"},
        ],
        max_steps=4,
    )
    loop.run(task_id)
    assert outside.read_text(encoding="utf-8") == "original\n"
    first = repo.list_actions(task_id)[0]
    assert first.guardrail_decision is PolicyDecision.DENY
    assert first.guardrail_reason == "path_escape"
    assert provider.contexts[1].recent_actions[-1]["error_code"] == "guardrail_denied"


def test_provider_error_fails_without_mock_fallback(tmp_path: Path) -> None:
    loop, repo, _, task_id = build_loop(tmp_path, [])
    loop.run(task_id)
    task = repo.get_task(task_id)
    assert task.status is TaskStatus.FAILED
    assert task.error == "provider_error"


def test_recent_file_content_is_bounded_in_provider_context(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("x" * 5_000, encoding="utf-8")
    loop, _, provider, task_id = build_loop(
        tmp_path,
        [
            {"type": "read_file", "path": "notes.txt"},
            {"type": "finish", "summary": "not tested"},
            {"type": "finish", "summary": "still not tested"},
        ],
    )
    loop.run(task_id)
    content = provider.contexts[1].recent_actions[-1]["data"]["content"]
    assert len(content) <= 4_000
    assert content.endswith("...[truncated]")
