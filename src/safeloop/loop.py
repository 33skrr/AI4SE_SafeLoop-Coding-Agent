"""Governed, feedback-driven coding-agent loop."""

from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.models import (
    FinishAction,
    MAX_ACTION_JSON_BYTES,
    MemoryKind,
    PolicyDecision,
    RunTestsAction,
    TaskStatus,
    TestFeedback,
    ToolResult,
    WriteFileAction,
    parse_action,
)
from safeloop.providers import AgentContext, LLMProvider, ProviderError
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


class AgentLoop:
    def __init__(
        self,
        repository: Repository,
        provider: LLMProvider,
        guardrail: Guardrail,
        dispatcher: ToolDispatcher,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.provider = provider
        self.guardrail = guardrail
        self.dispatcher = dispatcher
        self.settings = settings

    def run(self, task_id: str) -> None:
        task = self.repository.get_task(task_id)
        if task.status in {
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.REJECTED,
            TaskStatus.INTERRUPTED,
        }:
            return
        self.repository.update_task(task_id, status=TaskStatus.RUNNING, error=None)

        invalid_count = 0
        latest_test = self._latest_test_feedback(task_id)
        while True:
            task = self.repository.get_task(task_id)
            if task.step_count >= task.max_steps:
                self._fail(task_id, "max_steps_exceeded")
                return

            context = self._build_context(task_id, latest_test)
            try:
                raw_action = self.provider.next_action(context)
            except ProviderError:
                self._fail(task_id, "provider_error")
                return
            except Exception:
                self._fail(task_id, "provider_error")
                return

            step_no = task.step_count + 1
            self.repository.update_task(task_id, step_count=step_no)
            audit_payload = _audit_payload(raw_action)
            action_record = self.repository.record_action(
                task_id,
                step_no,
                audit_payload,
            )

            try:
                action = parse_action(raw_action)
            except ValidationError as exc:
                invalid_count += 1
                self.repository.update_action_decision(
                    action_record.id,
                    PolicyDecision.DENY,
                    "invalid_action",
                )
                self.repository.set_action_result(
                    action_record.id,
                    ToolResult(
                        ok=False,
                        error_code="invalid_action",
                        message=_validation_message(exc),
                    ).model_dump(mode="json"),
                )
                if invalid_count >= 2:
                    self._fail(task_id, "consecutive_invalid_actions")
                    return
                continue

            decision = self.guardrail.evaluate(Path(task.workspace), action)
            self.repository.update_action_decision(
                action_record.id,
                decision.decision,
                decision.reason,
                reasons=decision.reasons or (decision.reason,),
            )

            if decision.decision is PolicyDecision.DENY:
                invalid_count = 0
                self.repository.set_action_result(
                    action_record.id,
                    ToolResult(
                        ok=False,
                        error_code="guardrail_denied",
                        message=decision.reason,
                    ).model_dump(mode="json"),
                )
                continue

            if decision.decision is PolicyDecision.REQUIRE_APPROVAL:
                preimage_exists, preimage_sha256 = _path_preimage(
                    Path(task.workspace),
                    decision.normalized_path,
                )
                self.repository.create_approval(
                    task_id,
                    action_record.id,
                    decision.reason,
                    risk_reasons=decision.reasons or (decision.reason,),
                    normalized_path=decision.normalized_path,
                    preimage_exists=preimage_exists,
                    preimage_sha256=preimage_sha256,
                )
                self.repository.update_task(
                    task_id,
                    status=TaskStatus.WAITING_APPROVAL,
                )
                return

            if isinstance(action, FinishAction):
                self.repository.mark_action_executing(action_record.id)
                current_revision = self.repository.get_task(
                    task_id
                ).workspace_revision
                if (
                    latest_test is not None
                    and latest_test.passed
                    and latest_test.workspace_revision == current_revision
                ):
                    self.repository.set_action_result(
                        action_record.id,
                        ToolResult(
                            ok=True,
                            data={"summary": action.summary},
                        ).model_dump(mode="json"),
                    )
                    self._succeed(task_id, action.summary)
                    return
                invalid_count += 1
                self.repository.set_action_result(
                    action_record.id,
                    ToolResult(
                        ok=False,
                        error_code="tests_not_passing",
                        message="finish requires the latest pytest result to pass",
                    ).model_dump(mode="json"),
                )
                if invalid_count >= 2:
                    self._fail(task_id, "consecutive_invalid_actions")
                    return
                continue

            invalid_count = 0
            self.repository.mark_action_executing(action_record.id)
            result = self.dispatcher.execute(action)
            if isinstance(action, RunTestsAction) and result.ok:
                feedback_payload = result.data.get("feedback")
                if isinstance(feedback_payload, dict):
                    revision = self.repository.get_task(
                        task_id
                    ).workspace_revision
                    feedback_payload = {
                        **feedback_payload,
                        "workspace_revision": revision,
                    }
                    result = result.model_copy(
                        update={
                            "data": {
                                **result.data,
                                "feedback": feedback_payload,
                            }
                        }
                    )
                    latest_test = TestFeedback.model_validate(feedback_payload)
            if isinstance(action, WriteFileAction) and result.ok:
                self.repository.complete_write_action(
                    action_record.id,
                    result.model_dump(mode="json"),
                )
                latest_test = None
            else:
                self.repository.set_action_result(
                    action_record.id,
                    result.model_dump(mode="json"),
                )

    def _build_context(
        self,
        task_id: str,
        latest_test: TestFeedback | None,
    ) -> AgentContext:
        task = self.repository.get_task(task_id)
        memories = self.repository.search_memories(
            task.workspace,
            task.goal,
            limit=5,
        )
        recent = [
            _context_action(record)
            for record in self.repository.recent_actions(task_id, limit=6)
        ]
        return AgentContext(
            goal=task.goal,
            memories=[_bounded_text(memory.content) for memory in memories],
            recent_actions=recent,
            latest_test=_bounded_feedback(latest_test),
            remaining_steps=task.max_steps - task.step_count,
        )

    def _latest_test_feedback(self, task_id: str) -> TestFeedback | None:
        current_revision = self.repository.get_task(task_id).workspace_revision
        for record in reversed(self.repository.list_actions(task_id)):
            if record.action_type == "write_file" and record.tool_result_json:
                result = json.loads(record.tool_result_json)
                if result.get("ok") is True:
                    return None
            if record.action_type != "run_tests" or not record.tool_result_json:
                continue
            result = json.loads(record.tool_result_json)
            feedback = result.get("data", {}).get("feedback")
            if isinstance(feedback, dict):
                parsed = TestFeedback.model_validate(feedback)
                if parsed.workspace_revision == current_revision:
                    return parsed
                return None
        return None

    def _succeed(self, task_id: str, summary: str) -> None:
        task = self.repository.update_task(
            task_id,
            status=TaskStatus.SUCCEEDED,
            summary=summary,
            error=None,
        )
        self.repository.add_memory(
            task.workspace,
            MemoryKind.TASK_SUMMARY,
            summary,
            ["task", "succeeded"],
        )

    def _fail(self, task_id: str, error: str) -> None:
        task = self.repository.update_task(
            task_id,
            status=TaskStatus.FAILED,
            error=error,
        )
        self.repository.add_memory(
            task.workspace,
            MemoryKind.TASK_SUMMARY,
            f"Task failed: {error}",
            ["task", "failed"],
        )


def _context_action(record: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "step": record.step_no,
        "type": record.action_type,
        "decision": (
            record.guardrail_decision.value
            if record.guardrail_decision is not None
            else None
        ),
        "reason": record.guardrail_reason,
    }
    if record.tool_result_json:
        result = json.loads(record.tool_result_json)
        item["ok"] = result.get("ok")
        item["error_code"] = result.get("error_code")
        item["message"] = _context_value(result.get("message"))
        item["data"] = _context_value(result.get("data", {}))
    return item


def _audit_payload(raw_action: object) -> dict[str, Any]:
    if isinstance(raw_action, dict):
        try:
            encoded = json.dumps(
                raw_action,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError):
            return {"type": "invalid", "raw_type": type(raw_action).__name__}
        if len(encoded) > MAX_ACTION_JSON_BYTES:
            return {"type": "invalid", "error": "action_too_large"}
        return raw_action
    return {"type": "invalid", "raw_type": type(raw_action).__name__}


def _validation_message(error: ValidationError) -> str:
    first = error.errors(include_url=False)[0]
    return str(first.get("msg", "invalid action"))[:500]


def _context_value(value: Any) -> Any:
    if isinstance(value, str):
        return _bounded_text(value)
    if isinstance(value, dict):
        return {str(key): _context_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_context_value(item) for item in value[:20]]
    return value


def _bounded_text(value: str, limit: int = 4_000) -> str:
    marker = "...[truncated]"
    if len(value) <= limit:
        return value
    return f"{value[: limit - len(marker)]}{marker}"


def _bounded_feedback(feedback: TestFeedback | None) -> TestFeedback | None:
    if feedback is None:
        return None
    return feedback.model_copy(
        update={
            "failure_summary": _bounded_text(feedback.failure_summary),
            "raw_output": _bounded_text(feedback.raw_output),
        }
    )


def _path_preimage(
    workspace: Path,
    normalized_path: str | None,
) -> tuple[bool | None, str | None]:
    if normalized_path is None:
        return None, None
    target = workspace / normalized_path
    if not target.is_file():
        return False, None
    try:
        content = target.read_bytes()
    except OSError:
        return True, None
    return True, sha256(content).hexdigest()
