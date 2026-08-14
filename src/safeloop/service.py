"""Application service for task lifecycle, background execution, and approval."""

import json
from pathlib import Path
from threading import Lock, Thread
from typing import Callable, Literal

from pydantic import ValidationError

from safeloop.config import Settings
from safeloop.loop import AgentLoop
from safeloop.models import (
    ApprovalRecord,
    ApprovalStatus,
    MemoryKind,
    PolicyDecision,
    TaskRecord,
    TaskStatus,
    parse_action,
)
from safeloop.storage import Repository


LoopFactory = Callable[[Path, str], AgentLoop]


class TaskService:
    def __init__(
        self,
        repository: Repository,
        loop_factory: LoopFactory,
        settings: Settings,
        *,
        public_workspace: Path | None = None,
    ) -> None:
        self.repository = repository
        self.loop_factory = loop_factory
        self.settings = settings
        self.public_workspace = (
            public_workspace.resolve(strict=False)
            if public_workspace is not None
            else None
        )
        self._loops: dict[str, AgentLoop] = {}
        self._workers: dict[str, Thread] = {}
        self._lock = Lock()
        self.repository.interrupt_unfinished_tasks()

    def create_task(
        self,
        goal: str,
        workspace: str | Path,
        provider: Literal["mock", "openai"],
        max_steps: int | None = None,
    ) -> TaskRecord:
        normalized_goal = goal.strip()
        if not normalized_goal or len(normalized_goal) > 4_000:
            raise ValueError("goal must contain 1 to 4000 characters")
        path = Path(workspace).resolve(strict=False)
        if not path.is_dir():
            raise ValueError("workspace must be an existing directory")
        if provider not in {"mock", "openai"}:
            raise ValueError("unknown provider")
        if self.settings.public_demo:
            if provider != "mock":
                raise ValueError("public demo supports Mock provider only")
            if self.public_workspace is None or path != self.public_workspace:
                raise ValueError("workspace must match the public demo workspace")

        step_limit = max_steps if max_steps is not None else self.settings.max_steps
        if not 1 <= step_limit <= 20:
            raise ValueError("max_steps must be between 1 and 20")

        with self._lock:
            if self.repository.active_task() is not None:
                raise RuntimeError("an active task already exists")
            loop = self.loop_factory(path, provider)
            task = self.repository.create_task(
                normalized_goal,
                str(path),
                provider,
                step_limit,
            )
            self._loops[task.id] = loop
        return task

    def run_now(self, task_id: str) -> None:
        self._loop_for(task_id).run(task_id)

    def start(self, task_id: str) -> Thread:
        with self._lock:
            current = self._workers.get(task_id)
            if current is not None and current.is_alive():
                return current
            worker = Thread(
                target=self._run_background,
                args=(task_id,),
                name=f"safeloop-{task_id[:8]}",
                daemon=True,
            )
            self._workers[task_id] = worker
            worker.start()
            return worker

    def _run_background(self, task_id: str) -> None:
        try:
            self.run_now(task_id)
        except Exception:
            self.repository.update_task(
                task_id,
                status=TaskStatus.FAILED,
                error="service_error",
            )

    def approve(self, approval_id: str, reason: str) -> TaskRecord:
        approval = self.repository.get_approval(approval_id)
        if approval.status is not ApprovalStatus.PENDING:
            raise ValueError("approval is already decided")
        task = self.repository.get_task(approval.task_id)
        if task.status is not TaskStatus.WAITING_APPROVAL:
            raise ValueError("task is not waiting for approval")
        action_record = self.repository.get_action(approval.action_id)
        loop = self._loop_for(task.id)

        self.repository.decide_approval(
            approval_id,
            ApprovalStatus.APPROVED,
            reason,
        )
        try:
            action = parse_action(json.loads(action_record.payload_json))
        except (ValidationError, json.JSONDecodeError):
            return self.repository.update_task(
                task.id,
                status=TaskStatus.FAILED,
                error="approval_action_invalid",
            )

        decision = loop.guardrail.evaluate(Path(task.workspace), action)
        self.repository.update_action_decision(
            action_record.id,
            decision.decision,
            decision.reason,
        )
        if decision.decision is PolicyDecision.DENY:
            return self.repository.update_task(
                task.id,
                status=TaskStatus.FAILED,
                error="approval_revalidation_failed",
            )

        result = loop.dispatcher.execute(action)
        self.repository.set_action_result(
            action_record.id,
            result.model_dump(mode="json"),
        )
        self.repository.update_task(task.id, status=TaskStatus.RUNNING)
        loop.run(task.id)
        return self.repository.get_task(task.id)

    def reject(self, approval_id: str, reason: str) -> TaskRecord:
        approval = self.repository.get_approval(approval_id)
        if approval.status is not ApprovalStatus.PENDING:
            raise ValueError("approval is already decided")
        self.repository.decide_approval(
            approval_id,
            ApprovalStatus.REJECTED,
            reason,
        )
        task = self.repository.update_task(
            approval.task_id,
            status=TaskStatus.REJECTED,
            error=reason,
        )
        self.repository.add_memory(
            task.workspace,
            MemoryKind.TASK_SUMMARY,
            f"Task rejected: {reason}",
            ["task", "rejected"],
        )
        return task

    def get_task(self, task_id: str) -> TaskRecord:
        return self.repository.get_task(task_id)

    def get_approval(self, approval_id: str) -> ApprovalRecord:
        return self.repository.get_approval(approval_id)

    def pending_approval(self, task_id: str) -> ApprovalRecord:
        approval = self.repository.pending_approval(task_id)
        if approval is None:
            raise KeyError(f"no pending approval for task {task_id}")
        return approval

    def _loop_for(self, task_id: str) -> AgentLoop:
        try:
            return self._loops[task_id]
        except KeyError as exc:
            raise RuntimeError("task loop is unavailable after restart") from exc
