import json
from pathlib import Path

from safeloop.models import ApprovalStatus, PolicyDecision, TaskStatus
from safeloop.storage import Repository


def test_task_action_and_approval_round_trip(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix math", str(tmp_path), "mock", 8)
    action = repo.record_action(
        task.id,
        1,
        {"type": "write_file", "path": "tests/test_math.py", "content": "x"},
    )
    assert action.guardrail_decision is None
    repo.update_action_decision(
        action.id,
        PolicyDecision.REQUIRE_APPROVAL,
        "test_write",
    )
    approval = repo.create_approval(task.id, action.id, "test_write")
    assert repo.get_task(task.id).status is TaskStatus.PENDING
    assert repo.get_approval(approval.id).status is ApprovalStatus.PENDING
    stored_action = repo.list_actions(task.id)[0]
    assert stored_action.guardrail_decision is PolicyDecision.REQUIRE_APPROVAL
    assert json.loads(stored_action.payload_json)["path"] == "tests/test_math.py"


def test_tool_result_and_approval_decision_are_persisted(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    action = repo.record_action(task.id, 1, {"type": "read_file", "path": "app.py"})
    repo.set_action_result(action.id, {"ok": True, "data": {"content": "x"}})
    approval = repo.create_approval(task.id, action.id, "review")
    decided = repo.decide_approval(approval.id, ApprovalStatus.APPROVED, "reviewed")
    assert json.loads(repo.get_action(action.id).tool_result_json)["ok"] is True
    assert decided.status is ApprovalStatus.APPROVED
    assert decided.decided_at is not None


def test_startup_marks_unfinished_tasks_interrupted(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    running = repo.create_task("fix", str(tmp_path), "mock", 8)
    waiting = repo.create_task("review", str(tmp_path), "mock", 8)
    repo.update_task(running.id, status=TaskStatus.RUNNING)
    repo.update_task(waiting.id, status=TaskStatus.WAITING_APPROVAL)
    assert repo.interrupt_unfinished_tasks() == 2
    assert repo.get_task(running.id).status is TaskStatus.INTERRUPTED
    assert repo.get_task(waiting.id).status is TaskStatus.INTERRUPTED


def test_active_task_ignores_terminal_states(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    assert repo.active_task().id == task.id
    repo.update_task(task.id, status=TaskStatus.SUCCEEDED, summary="done")
    assert repo.active_task() is None

