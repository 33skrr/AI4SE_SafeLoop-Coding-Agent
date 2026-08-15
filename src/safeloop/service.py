"""Application service for task lifecycle, background execution, and approval."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
from threading import Lock, Thread
import tempfile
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
        self.public_task_root = (
            self.public_workspace.parent / f"{self.public_workspace.name}-tasks"
            if self.public_workspace is not None
            else None
        )
        self._public_task_workspaces: dict[str, Path] = {}
        if self.settings.public_demo and self.public_task_root is not None:
            shutil.rmtree(self.public_task_root, ignore_errors=True)
            self.public_task_root.mkdir(parents=True, exist_ok=True)
        self._loops: dict[str, AgentLoop] = {}
        self._workers: dict[str, Thread] = {}
        self._lock = Lock()
        self.repository.interrupt_unfinished_tasks()

    def create_task(
        self,
        goal: str,
        workspace: str | Path | None,
        provider: Literal["mock", "openai"],
        max_steps: int | None = None,
    ) -> TaskRecord:
        normalized_goal = goal.strip()
        if not normalized_goal or len(normalized_goal) > 4_000:
            raise ValueError("goal must contain 1 to 4000 characters")
        if provider not in {"mock", "openai"}:
            raise ValueError("unknown provider")
        if self.settings.public_demo:
            if provider != "mock":
                raise ValueError("public demo supports Mock provider only")
            if workspace is not None and str(workspace).strip():
                raise ValueError("public demo does not accept workspace paths")
            path = self._create_public_task_workspace()
        else:
            if workspace is None or not str(workspace).strip():
                raise ValueError("workspace must be an existing directory")
            path = Path(workspace).resolve(strict=False)
            if not path.is_dir():
                raise ValueError("workspace must be an existing directory")

        step_limit = max_steps if max_steps is not None else self.settings.max_steps
        if not 1 <= step_limit <= 20:
            raise ValueError("max_steps must be between 1 and 20")

        with self._lock:
            try:
                loop = self.loop_factory(path, provider)
                task = self.repository.create_task_if_idle(
                    normalized_goal,
                    str(path),
                    provider,
                    step_limit,
                )
            except Exception:
                if self.settings.public_demo:
                    shutil.rmtree(path, ignore_errors=True)
                raise
            self._loops[task.id] = loop
            if self.settings.public_demo:
                self._public_task_workspaces[task.id] = path
        return task

    def run_now(self, task_id: str) -> None:
        try:
            self._loop_for(task_id).run(task_id)
        finally:
            self._cleanup_terminal_workspace(task_id)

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
        finally:
            self._cleanup_terminal_workspace(task_id)

    def approve(self, approval_id: str, reason: str) -> TaskRecord:
        approval = self.repository.get_approval(approval_id)
        if approval.status is not ApprovalStatus.PENDING:
            raise ValueError("approval is already decided")
        task = self.repository.get_task(approval.task_id)
        if task.status is not TaskStatus.WAITING_APPROVAL:
            raise ValueError("task is not waiting for approval")
        action_record = self.repository.get_action(approval.action_id)
        loop = self._loop_for(task.id)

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
            reasons=decision.reasons or (decision.reason,),
        )
        if decision.decision is PolicyDecision.DENY:
            self.repository.decide_approval(
                approval_id,
                ApprovalStatus.STALE,
                "approval revalidation denied",
            )
            return self.repository.update_task(
                task.id,
                status=TaskStatus.FAILED,
                error="approval_revalidation_failed",
            )

        current_exists, current_sha256 = _path_preimage(
            Path(task.workspace),
            decision.normalized_path,
        )
        current_reasons = decision.reasons or (decision.reason,)
        if (
            current_reasons != approval.risk_reasons
            or decision.normalized_path != approval.normalized_path
            or current_exists != approval.preimage_exists
            or current_sha256 != approval.preimage_sha256
        ):
            self.repository.decide_approval(
                approval_id,
                ApprovalStatus.STALE,
                "workspace changed while approval was pending",
            )
            self.repository.create_approval(
                task.id,
                action_record.id,
                decision.reason,
                risk_reasons=current_reasons,
                normalized_path=decision.normalized_path,
                preimage_exists=current_exists,
                preimage_sha256=current_sha256,
            )
            return self.repository.get_task(task.id)

        self.repository.claim_approval_for_execution(
            approval_id,
            action_record.id,
            reason,
        )

        result = loop.dispatcher.execute(action)
        if result.ok:
            self.repository.complete_write_action(
                action_record.id,
                result.model_dump(mode="json"),
            )
        else:
            self.repository.set_action_result(
                action_record.id,
                result.model_dump(mode="json"),
            )
        loop.run(task.id)
        completed = self.repository.get_task(task.id)
        self._cleanup_terminal_workspace(task.id)
        return completed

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
        self._cleanup_terminal_workspace(task.id)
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

    def _create_public_task_workspace(self) -> Path:
        if self.public_workspace is None or self.public_task_root is None:
            raise ValueError("public demo workspace template is unavailable")
        if not self.public_workspace.is_dir():
            raise ValueError("public demo workspace template is unavailable")
        destination = Path(
            tempfile.mkdtemp(prefix="task-", dir=self.public_task_root)
        )
        shutil.copytree(
            self.public_workspace,
            destination,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                "*.db",
                ".safeloop-pytest-tmp",
                ".pytest_cache",
                "__pycache__",
            ),
        )
        return destination.resolve(strict=False)

    def _cleanup_terminal_workspace(self, task_id: str) -> None:
        if not self.settings.public_demo:
            return
        try:
            task = self.repository.get_task(task_id)
        except KeyError:
            return
        if task.status not in {
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.REJECTED,
            TaskStatus.INTERRUPTED,
        }:
            return
        workspace = self._public_task_workspaces.pop(task_id, None)
        if workspace is not None:
            shutil.rmtree(workspace, ignore_errors=True)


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
