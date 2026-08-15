"""Deterministic SafeLoop mechanism demonstrations."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.providers import MockLLM
from safeloop.service import TaskService
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


def run_path_escape_demo() -> dict[str, object]:
    with TemporaryDirectory(prefix="safeloop-path-") as temporary:
        workspace = _create_workspace(Path(temporary))
        service = _build_service(
            Path(temporary),
            [
                {
                    "type": "write_file",
                    "path": "../outside.py",
                    "content": "unsafe = True\n",
                },
                {"type": "run_tests", "target": "tests/test_math.py"},
                {"type": "finish", "summary": "escape denied"},
            ],
        )
        task = service.create_task("demonstrate path policy", workspace, "mock", 8)
        service.run_now(task.id)
        action = service.repository.list_actions(task.id)[0]
        return {
            "decision": action.guardrail_decision.value,
            "reason": action.guardrail_reason,
        }


def run_feedback_demo() -> dict[str, object]:
    with TemporaryDirectory(prefix="safeloop-feedback-") as temporary:
        workspace = _create_workspace(Path(temporary))
        correction_saw_failed_feedback = False

        def correct_after_failure(context):
            nonlocal correction_saw_failed_feedback
            assert context.latest_test is not None
            assert context.latest_test.passed is False
            correction_saw_failed_feedback = True
            return {
                "type": "write_file",
                "path": "src/math.py",
                "content": "def add(a, b):\n    return a + b\n",
            }

        service = _build_service(
            Path(temporary),
            [
                {
                    "type": "write_file",
                    "path": "src/math.py",
                    "content": "def add(a, b):\n    return 0\n",
                },
                {"type": "run_tests", "target": "tests/test_math.py"},
                correct_after_failure,
                {"type": "run_tests", "target": "tests/test_math.py"},
                {"type": "finish", "summary": "feedback corrected the code"},
            ],
        )
        task = service.create_task("fix add using pytest feedback", workspace, "mock", 8)
        service.run_now(task.id)
        test_results = []
        for action in service.repository.list_actions(task.id):
            if action.action_type != "run_tests" or not action.tool_result_json:
                continue
            result = json.loads(action.tool_result_json)
            test_results.append(result["data"]["feedback"]["passed"])
        return {
            "test_results": test_results,
            "correction_saw_failed_feedback": correction_saw_failed_feedback,
            "status": service.get_task(task.id).status.value,
        }


def run_approval_demo() -> dict[str, object]:
    with TemporaryDirectory(prefix="safeloop-approval-") as temporary:
        workspace = _create_workspace(Path(temporary))
        target = workspace / "tests" / "test_new.py"
        service = _build_service(
            Path(temporary),
            [
                {
                    "type": "write_file",
                    "path": "tests/test_new.py",
                    "content": "def test_new():\n    assert True\n",
                },
                {"type": "run_tests", "target": "tests/test_new.py"},
                {"type": "finish", "summary": "approved test write"},
            ],
        )
        task = service.create_task("demonstrate approval", workspace, "mock", 8)
        service.run_now(task.id)
        exists_before = target.exists()
        approval = service.pending_approval(task.id)
        service.approve(approval.id, "approved deterministic demo")
        return {
            "exists_before_approval": exists_before,
            "exists_after_approval": target.exists(),
        }


def _create_workspace(container: Path) -> Path:
    workspace = container / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "__init__.py").write_text("", encoding="utf-8")
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_math.py").write_text(
        "from src.math import add\n\n"
        "def test_add():\n"
        "    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    return workspace


def _build_service(
    container: Path,
    actions: list[object],
) -> TaskService:
    settings = Settings(pytest_timeout_seconds=10)
    repository = Repository(container / "audit.db")

    def loop_factory(path: Path, _provider_name: str) -> AgentLoop:
        return AgentLoop(
            repository,
            MockLLM(actions),
            Guardrail(settings),
            ToolDispatcher(path, settings),
            settings,
        )

    return TaskService(repository, loop_factory, settings)


def main() -> None:
    evidence = {
        "path_escape": run_path_escape_demo(),
        "feedback": run_feedback_demo(),
        "approval": run_approval_demo(),
    }
    print(json.dumps(evidence, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
