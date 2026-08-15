import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from safeloop.models import (
    ActionExecutionState,
    ApprovalStatus,
    PolicyDecision,
    TaskStatus,
)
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
        reasons=("test_write", "large_write"),
    )
    approval = repo.create_approval(task.id, action.id, "test_write")
    assert repo.get_task(task.id).status is TaskStatus.PENDING
    assert repo.get_approval(approval.id).status is ApprovalStatus.PENDING
    stored_action = repo.list_actions(task.id)[0]
    assert stored_action.guardrail_decision is PolicyDecision.REQUIRE_APPROVAL
    assert stored_action.guardrail_reasons == ("test_write", "large_write")
    assert json.loads(stored_action.payload_json)["path"] == "tests/test_math.py"


def test_tool_result_and_approval_decision_are_persisted(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    action = repo.record_action(task.id, 1, {"type": "read_file", "path": "app.py"})
    decided_action = repo.update_action_decision(
        action.id,
        PolicyDecision.ALLOW,
        "read_file",
    )
    assert decided_action.decided_at is not None
    repo.mark_action_executing(action.id)
    repo.set_action_result(action.id, {"ok": True, "data": {"content": "x"}})
    approval = repo.create_approval(task.id, action.id, "review")
    decided = repo.decide_approval(approval.id, ApprovalStatus.APPROVED, "reviewed")
    completed_action = repo.get_action(action.id)
    assert json.loads(completed_action.tool_result_json)["ok"] is True
    assert completed_action.execution_state is ActionExecutionState.EXECUTED
    assert completed_action.executed_at is not None
    assert decided.status is ApprovalStatus.APPROVED
    assert decided.decided_at is not None


def test_startup_marks_unfinished_tasks_interrupted(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    running = repo.create_task("fix", str(tmp_path), "mock", 8)
    waiting = repo.create_task("review", str(tmp_path), "mock", 8)
    repo.update_task(running.id, status=TaskStatus.RUNNING)
    repo.update_task(waiting.id, status=TaskStatus.WAITING_APPROVAL)
    action = repo.record_action(
        waiting.id,
        1,
        {"type": "write_file", "path": "tests/test_app.py", "content": "x"},
    )
    approval = repo.create_approval(waiting.id, action.id, "test_write")
    assert repo.interrupt_unfinished_tasks() == 2
    assert repo.get_task(running.id).status is TaskStatus.INTERRUPTED
    assert repo.get_task(waiting.id).status is TaskStatus.INTERRUPTED
    assert repo.get_approval(approval.id).status is ApprovalStatus.STALE


def test_approval_execution_claim_updates_all_states_atomically(
    tmp_path: Path,
) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    repo.update_task(task.id, status=TaskStatus.WAITING_APPROVAL)
    action = repo.record_action(
        task.id,
        1,
        {"type": "write_file", "path": "tests/test_app.py", "content": "x"},
    )
    approval = repo.create_approval(task.id, action.id, "test_write")

    repo.claim_approval_for_execution(approval.id, action.id, "reviewed")

    assert repo.get_approval(approval.id).status is ApprovalStatus.APPROVED
    assert repo.get_action(action.id).execution_state is ActionExecutionState.EXECUTING
    assert repo.get_task(task.id).status is TaskStatus.RUNNING


def test_startup_marks_inflight_action_failed_without_replay(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    repo.update_task(task.id, status=TaskStatus.RUNNING)
    action = repo.record_action(
        task.id,
        1,
        {"type": "write_file", "path": "app.py", "content": "x"},
    )
    repo.update_action_decision(action.id, PolicyDecision.ALLOW, "source_write")
    repo.mark_action_executing(action.id)

    repo.interrupt_unfinished_tasks()

    recovered = repo.get_action(action.id)
    assert recovered.execution_state is ActionExecutionState.FAILED
    assert recovered.executed_at is not None
    assert json.loads(recovered.tool_result_json)["error_code"] == (
        "execution_recovery_mismatch"
    )
    assert repo.get_task(task.id).workspace_revision == 0
    assert repo.get_task(task.id).status is TaskStatus.INTERRUPTED


def test_startup_reconciles_landed_atomic_write_without_replay(
    tmp_path: Path,
) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    repo.update_task(task.id, status=TaskStatus.RUNNING)
    action = repo.record_action(
        task.id,
        1,
        {"type": "write_file", "path": "app.py", "content": "landed\n"},
    )
    repo.update_action_decision(action.id, PolicyDecision.ALLOW, "source_write")
    repo.mark_action_executing(action.id)
    (tmp_path / "app.py").write_bytes(b"landed\n")

    repo.interrupt_unfinished_tasks()

    recovered = repo.get_action(action.id)
    result = json.loads(recovered.tool_result_json)
    assert recovered.execution_state is ActionExecutionState.EXECUTED
    assert result["ok"] is True
    assert result["data"]["recovered_after_restart"] is True
    assert repo.get_task(task.id).workspace_revision == 1
    assert repo.get_task(task.id).status is TaskStatus.INTERRUPTED


def test_active_task_ignores_terminal_states(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    task = repo.create_task("fix", str(tmp_path), "mock", 8)
    assert repo.active_task().id == task.id
    repo.update_task(task.id, status=TaskStatus.SUCCEEDED, summary="done")
    assert repo.active_task() is None


def test_create_task_if_idle_is_atomic_across_repositories(tmp_path: Path) -> None:
    database = tmp_path / "safeloop.db"
    repositories = [Repository(database), Repository(database)]

    def create(index: int) -> str:
        try:
            repositories[index].create_task_if_idle(
                f"goal-{index}", str(tmp_path), "mock", 8
            )
        except RuntimeError:
            return "blocked"
        return "created"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, [0, 1]))

    assert sorted(results) == ["blocked", "created"]


def test_approval_decision_is_compare_and_set_across_repositories(
    tmp_path: Path,
) -> None:
    database = tmp_path / "safeloop.db"
    repositories = [Repository(database), Repository(database)]
    task = repositories[0].create_task("fix", str(tmp_path), "mock", 8)
    action = repositories[0].record_action(
        task.id,
        1,
        {"type": "write_file", "path": "tests/test_app.py", "content": "x"},
    )
    approval = repositories[0].create_approval(task.id, action.id, "test_write")

    def decide(index: int) -> str:
        try:
            repositories[index].decide_approval(
                approval.id,
                ApprovalStatus.APPROVED,
                f"reviewer-{index}",
            )
        except ValueError:
            return "blocked"
        return "approved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, [0, 1]))

    assert sorted(results) == ["approved", "blocked"]
