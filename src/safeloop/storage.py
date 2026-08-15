"""SQLite persistence for task state, audit records, approvals, and memory."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Literal
from uuid import uuid4

from safeloop.models import (
    ActionExecutionState,
    ActionRecord,
    ApprovalRecord,
    ApprovalStatus,
    MemoryEntry,
    MemoryKind,
    PolicyDecision,
    TaskRecord,
    TaskStatus,
)


_UNSET = object()


class Repository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    step_count INTEGER NOT NULL,
                    max_steps INTEGER NOT NULL,
                    workspace_revision INTEGER NOT NULL DEFAULT 0,
                    summary TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS actions (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(id),
                    step_no INTEGER NOT NULL,
                    action_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    guardrail_decision TEXT,
                    guardrail_reason TEXT,
                    guardrail_reasons_json TEXT,
                    tool_result_json TEXT,
                    created_at TEXT NOT NULL,
                    decided_at TEXT,
                    execution_state TEXT NOT NULL DEFAULT 'PENDING',
                    executed_at TEXT,
                    feedback_at TEXT,
                    UNIQUE(task_id, step_no)
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES tasks(id),
                    action_id TEXT NOT NULL REFERENCES actions(id),
                    status TEXT NOT NULL,
                    reason TEXT,
                    created_at TEXT NOT NULL,
                    decided_at TEXT
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    workspace_key TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            _ensure_column(connection, "approvals", "risk_reasons_json", "TEXT")
            _ensure_column(connection, "approvals", "normalized_path", "TEXT")
            _ensure_column(connection, "approvals", "preimage_exists", "INTEGER")
            _ensure_column(connection, "approvals", "preimage_sha256", "TEXT")
            _ensure_column(connection, "approvals", "human_reason", "TEXT")
            _ensure_column(connection, "actions", "decided_at", "TEXT")
            _ensure_column(
                connection,
                "actions",
                "execution_state",
                "TEXT NOT NULL DEFAULT 'PENDING'",
            )
            _ensure_column(connection, "actions", "executed_at", "TEXT")
            _ensure_column(connection, "actions", "feedback_at", "TEXT")
            _ensure_column(
                connection,
                "tasks",
                "workspace_revision",
                "INTEGER NOT NULL DEFAULT 0",
            )
            _ensure_column(connection, "actions", "guardrail_reasons_json", "TEXT")
            connection.execute(
                """
                UPDATE actions
                SET execution_state = CASE
                    WHEN tool_result_json IS NULL THEN execution_state
                    WHEN json_extract(tool_result_json, '$.ok') = 1 THEN 'EXECUTED'
                    ELSE 'FAILED'
                END
                """
            )

    def create_task(
        self,
        goal: str,
        workspace: str,
        provider: Literal["mock", "openai"],
        max_steps: int,
    ) -> TaskRecord:
        task_id = str(uuid4())
        timestamp = _now_text()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO tasks (
                    id, goal, workspace, provider, status, step_count,
                    max_steps, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    task_id,
                    goal,
                    workspace,
                    provider,
                    TaskStatus.PENDING.value,
                    max_steps,
                    timestamp,
                    timestamp,
                ),
            )
        return self.get_task(task_id)

    def create_task_if_idle(
        self,
        goal: str,
        workspace: str,
        provider: Literal["mock", "openai"],
        max_steps: int,
    ) -> TaskRecord:
        task_id = str(uuid4())
        timestamp = _now_text()
        active = (
            TaskStatus.PENDING.value,
            TaskStatus.RUNNING.value,
            TaskStatus.WAITING_APPROVAL.value,
        )
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id FROM tasks WHERE status IN (?, ?, ?) LIMIT 1",
                active,
            ).fetchone()
            if row is not None:
                raise RuntimeError("an active task already exists")
            connection.execute(
                """
                INSERT INTO tasks (
                    id, goal, workspace, provider, status, step_count,
                    max_steps, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    task_id,
                    goal,
                    workspace,
                    provider,
                    TaskStatus.PENDING.value,
                    max_steps,
                    timestamp,
                    timestamp,
                ),
            )
        return self.get_task(task_id)

    def get_task(self, task_id: str) -> TaskRecord:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            raise KeyError(task_id)
        return _task_from_row(row)

    def update_task(
        self,
        task_id: str,
        *,
        status: TaskStatus | None = None,
        step_count: int | None = None,
        summary: str | None | object = _UNSET,
        error: str | None | object = _UNSET,
    ) -> TaskRecord:
        assignments = ["updated_at = ?"]
        values: list[Any] = [_now_text()]
        if status is not None:
            assignments.append("status = ?")
            values.append(status.value)
        if step_count is not None:
            assignments.append("step_count = ?")
            values.append(step_count)
        if summary is not _UNSET:
            assignments.append("summary = ?")
            values.append(summary)
        if error is not _UNSET:
            assignments.append("error = ?")
            values.append(error)
        values.append(task_id)
        with self._connect() as connection:
            cursor = connection.execute(
                f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            if cursor.rowcount != 1:
                raise KeyError(task_id)
        return self.get_task(task_id)

    def active_task(self) -> TaskRecord | None:
        active = (
            TaskStatus.PENDING.value,
            TaskStatus.RUNNING.value,
            TaskStatus.WAITING_APPROVAL.value,
        )
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM tasks
                WHERE status IN (?, ?, ?)
                ORDER BY created_at, rowid
                LIMIT 1
                """,
                active,
            ).fetchone()
        return _task_from_row(row) if row is not None else None

    def interrupt_unfinished_tasks(self) -> int:
        timestamp = _now_text()
        with self._connect() as connection:
            inflight = connection.execute(
                """
                SELECT actions.id, actions.action_type, actions.payload_json,
                       actions.task_id, tasks.workspace
                FROM actions
                JOIN tasks ON tasks.id = actions.task_id
                WHERE actions.execution_state = ?
                """,
                (ActionExecutionState.EXECUTING.value,),
            ).fetchall()
            for row in inflight:
                state, result, advance_revision = _reconcile_inflight_action(row)
                connection.execute(
                    """
                    UPDATE actions
                    SET execution_state = ?, tool_result_json = ?, executed_at = ?
                    WHERE id = ?
                    """,
                    (state.value, _json(result), timestamp, row["id"]),
                )
                if advance_revision:
                    connection.execute(
                        """
                        UPDATE tasks
                        SET workspace_revision = workspace_revision + 1,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (timestamp, row["task_id"]),
                    )
            connection.execute(
                """
                UPDATE approvals
                SET status = ?, reason = ?, human_reason = ?, decided_at = ?
                WHERE status = ? AND task_id IN (
                    SELECT id FROM tasks WHERE status IN (?, ?)
                )
                """,
                (
                    ApprovalStatus.STALE.value,
                    "service_restarted",
                    "service_restarted",
                    timestamp,
                    ApprovalStatus.PENDING.value,
                    TaskStatus.RUNNING.value,
                    TaskStatus.WAITING_APPROVAL.value,
                ),
            )
            task_cursor = connection.execute(
                """
                UPDATE tasks
                SET status = ?, error = ?, updated_at = ?
                WHERE status IN (?, ?)
                """,
                (
                    TaskStatus.INTERRUPTED.value,
                    "service_restarted",
                    timestamp,
                    TaskStatus.RUNNING.value,
                    TaskStatus.WAITING_APPROVAL.value,
                ),
            )
            return task_cursor.rowcount

    def record_action(
        self,
        task_id: str,
        step_no: int,
        payload: dict[str, Any],
    ) -> ActionRecord:
        action_id = str(uuid4())
        action_type = payload.get("type")
        if not isinstance(action_type, str):
            action_type = "invalid"
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO actions (
                    id, task_id, step_no, action_type, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    task_id,
                    step_no,
                    action_type,
                    _json(payload),
                    _now_text(),
                ),
            )
        return self.get_action(action_id)

    def get_action(self, action_id: str) -> ActionRecord:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE id = ?",
                (action_id,),
            ).fetchone()
        if row is None:
            raise KeyError(action_id)
        return _action_from_row(row)

    def list_actions(self, task_id: str) -> list[ActionRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM actions WHERE task_id = ? ORDER BY step_no",
                (task_id,),
            ).fetchall()
        return [_action_from_row(row) for row in rows]

    def recent_actions(self, task_id: str, limit: int = 6) -> list[ActionRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM actions
                WHERE task_id = ?
                ORDER BY step_no DESC
                LIMIT ?
                """,
                (task_id, limit),
            ).fetchall()
        return [_action_from_row(row) for row in reversed(rows)]

    def update_action_decision(
        self,
        action_id: str,
        decision: PolicyDecision,
        reason: str,
        *,
        reasons: tuple[str, ...] | None = None,
    ) -> ActionRecord:
        all_reasons = reasons or (reason,)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE actions
                SET guardrail_decision = ?, guardrail_reason = ?,
                    guardrail_reasons_json = ?, decided_at = ?
                WHERE id = ?
                """,
                (
                    decision.value,
                    reason,
                    _json(list(all_reasons)),
                    _now_text(),
                    action_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(action_id)
        return self.get_action(action_id)

    def mark_action_executing(self, action_id: str) -> ActionRecord:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE actions
                SET execution_state = ?
                WHERE id = ? AND execution_state = ?
                """,
                (
                    ActionExecutionState.EXECUTING.value,
                    action_id,
                    ActionExecutionState.PENDING.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("action is missing or not pending execution")
        return self.get_action(action_id)

    def set_action_result(
        self,
        action_id: str,
        result: dict[str, Any],
    ) -> ActionRecord:
        timestamp = _now_text()
        state = (
            ActionExecutionState.EXECUTED
            if result.get("ok") is True
            else ActionExecutionState.FAILED
        )
        data = result.get("data")
        feedback_at = (
            timestamp
            if isinstance(data, dict) and isinstance(data.get("feedback"), dict)
            else None
        )
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE actions
                SET tool_result_json = ?, execution_state = ?, executed_at = ?,
                    feedback_at = COALESCE(?, feedback_at)
                WHERE id = ?
                """,
                (_json(result), state.value, timestamp, feedback_at, action_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(action_id)
        return self.get_action(action_id)

    def complete_write_action(
        self,
        action_id: str,
        result: dict[str, Any],
    ) -> ActionRecord:
        timestamp = _now_text()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT task_id FROM actions WHERE id = ?",
                (action_id,),
            ).fetchone()
            if row is None:
                raise KeyError(action_id)
            cursor = connection.execute(
                """
                UPDATE actions
                SET tool_result_json = ?, execution_state = ?, executed_at = ?
                WHERE id = ? AND execution_state = ?
                """,
                (
                    _json(result),
                    ActionExecutionState.EXECUTED.value,
                    timestamp,
                    action_id,
                    ActionExecutionState.EXECUTING.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("write action is not executing")
            connection.execute(
                """
                UPDATE tasks
                SET workspace_revision = workspace_revision + 1, updated_at = ?
                WHERE id = ?
                """,
                (timestamp, row["task_id"]),
            )
        return self.get_action(action_id)

    def create_approval(
        self,
        task_id: str,
        action_id: str,
        reason: str,
        *,
        risk_reasons: tuple[str, ...] | None = None,
        normalized_path: str | None = None,
        preimage_exists: bool | None = None,
        preimage_sha256: str | None = None,
    ) -> ApprovalRecord:
        approval_id = str(uuid4())
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO approvals (
                    id, task_id, action_id, status, reason, created_at,
                    risk_reasons_json, normalized_path, preimage_exists,
                    preimage_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    task_id,
                    action_id,
                    ApprovalStatus.PENDING.value,
                    reason,
                    _now_text(),
                    _json(list(risk_reasons or (reason,))),
                    normalized_path,
                    None if preimage_exists is None else int(preimage_exists),
                    preimage_sha256,
                ),
            )
        return self.get_approval(approval_id)

    def get_approval(self, approval_id: str) -> ApprovalRecord:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM approvals WHERE id = ?",
                (approval_id,),
            ).fetchone()
        if row is None:
            raise KeyError(approval_id)
        return _approval_from_row(row)

    def pending_approval(self, task_id: str) -> ApprovalRecord | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM approvals
                WHERE task_id = ? AND status = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (task_id, ApprovalStatus.PENDING.value),
            ).fetchone()
        return _approval_from_row(row) if row is not None else None

    def decide_approval(
        self,
        approval_id: str,
        status: ApprovalStatus,
        reason: str,
    ) -> ApprovalRecord:
        if status is ApprovalStatus.PENDING:
            raise ValueError("approval decision must be terminal")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE approvals
                SET status = ?, reason = ?, human_reason = ?, decided_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    status.value,
                    reason,
                    reason,
                    _now_text(),
                    approval_id,
                    ApprovalStatus.PENDING.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("approval is missing or already decided")
        return self.get_approval(approval_id)

    def claim_approval_for_execution(
        self,
        approval_id: str,
        action_id: str,
        reason: str,
    ) -> ApprovalRecord:
        timestamp = _now_text()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT approvals.task_id
                FROM approvals
                JOIN tasks ON tasks.id = approvals.task_id
                WHERE approvals.id = ?
                  AND approvals.action_id = ?
                  AND approvals.status = ?
                  AND tasks.status = ?
                """,
                (
                    approval_id,
                    action_id,
                    ApprovalStatus.PENDING.value,
                    TaskStatus.WAITING_APPROVAL.value,
                ),
            ).fetchone()
            if row is None:
                raise ValueError(
                    "approval is missing, already decided, or task is not waiting"
                )
            action_cursor = connection.execute(
                """
                UPDATE actions
                SET execution_state = ?
                WHERE id = ? AND task_id = ? AND execution_state = ?
                """,
                (
                    ActionExecutionState.EXECUTING.value,
                    action_id,
                    row["task_id"],
                    ActionExecutionState.PENDING.value,
                ),
            )
            if action_cursor.rowcount != 1:
                raise ValueError("approval action is not pending execution")
            connection.execute(
                """
                UPDATE approvals
                SET status = ?, reason = ?, human_reason = ?, decided_at = ?
                WHERE id = ?
                """,
                (
                    ApprovalStatus.APPROVED.value,
                    reason,
                    reason,
                    timestamp,
                    approval_id,
                ),
            )
            task_cursor = connection.execute(
                """
                UPDATE tasks
                SET status = ?, error = NULL, updated_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    TaskStatus.RUNNING.value,
                    timestamp,
                    row["task_id"],
                    TaskStatus.WAITING_APPROVAL.value,
                ),
            )
            if task_cursor.rowcount != 1:
                raise ValueError("task is not waiting for approval")
        return self.get_approval(approval_id)

    def add_memory(
        self,
        workspace_key: str,
        kind: MemoryKind,
        content: str,
        tags: list[str],
    ) -> MemoryEntry:
        memory_id = str(uuid4())
        normalized_tags = sorted({tag.strip().lower() for tag in tags if tag.strip()})
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO memories (
                    id, workspace_key, kind, content, tags_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    workspace_key,
                    kind.value,
                    content,
                    _json(normalized_tags),
                    _now_text(),
                ),
            )
        return self.get_memory(memory_id)

    def get_memory(self, memory_id: str) -> MemoryEntry:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
        if row is None:
            raise KeyError(memory_id)
        return _memory_from_row(row)

    def search_memories(
        self,
        workspace_key: str,
        query: str,
        limit: int = 5,
    ) -> list[MemoryEntry]:
        if limit <= 0:
            return []
        tokens = _tokens(query)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT rowid AS sequence, * FROM memories
                WHERE workspace_key = ?
                """,
                (workspace_key,),
            ).fetchall()

        ranked: list[tuple[int, int, sqlite3.Row]] = []
        for row in rows:
            tags = json.loads(row["tags_json"])
            haystack = _tokens(row["content"]) | set(tags)
            score = len(tokens & haystack)
            if score:
                ranked.append((score, row["sequence"], row))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [_memory_from_row(item[2]) for item in ranked[:limit]]


def _task_from_row(row: sqlite3.Row) -> TaskRecord:
    return TaskRecord(**dict(row))


def _action_from_row(row: sqlite3.Row) -> ActionRecord:
    data = dict(row)
    reasons_json = data.pop("guardrail_reasons_json", None)
    data["guardrail_reasons"] = (
        tuple(json.loads(reasons_json))
        if reasons_json
        else (data["guardrail_reason"],) if data.get("guardrail_reason") else ()
    )
    return ActionRecord(**data)


def _approval_from_row(row: sqlite3.Row) -> ApprovalRecord:
    data = dict(row)
    data.pop("created_at", None)
    risk_reasons_json = data.pop("risk_reasons_json", None)
    data["risk_reasons"] = (
        tuple(json.loads(risk_reasons_json))
        if risk_reasons_json
        else (data["reason"],) if data.get("reason") else ()
    )
    if data.get("preimage_exists") is not None:
        data["preimage_exists"] = bool(data["preimage_exists"])
    return ApprovalRecord(**data)


def _memory_from_row(row: sqlite3.Row) -> MemoryEntry:
    data = dict(row)
    data.pop("tags_json", None)
    data.pop("sequence", None)
    data["tags"] = json.loads(row["tags_json"])
    return MemoryEntry(**data)


def _tokens(value: str) -> set[str]:
    return {token.lower() for token in re.findall(r"[\w-]+", value)}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _now_text() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reconcile_inflight_action(
    row: sqlite3.Row,
) -> tuple[ActionExecutionState, dict[str, Any], bool]:
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, json.JSONDecodeError):
        payload = None
    if row["action_type"] != "write_file" or not isinstance(payload, dict):
        return _recovery_mismatch(None, None, "action cannot be reconciled")

    path = payload.get("path")
    content = payload.get("content")
    if not isinstance(path, str) or not isinstance(content, str):
        return _recovery_mismatch(None, None, "write intent is invalid")

    workspace = Path(row["workspace"]).resolve(strict=False)
    supplied = Path(path)
    target = (workspace / supplied).resolve(strict=False)
    if supplied.is_absolute() or not target.is_relative_to(workspace):
        return _recovery_mismatch(None, None, "write target is outside workspace")
    current = workspace
    for component in supplied.parts:
        current = current / component
        if current.is_symlink():
            return _recovery_mismatch(None, None, "write target contains a symlink")

    intended = sha256(content.encode("utf-8")).hexdigest()
    try:
        observed = sha256(target.read_bytes()).hexdigest()
    except OSError:
        observed = None
    if observed != intended:
        return _recovery_mismatch(intended, observed, "observed file differs")
    return (
        ActionExecutionState.EXECUTED,
        {
            "ok": True,
            "data": {
                "bytes_written": len(content.encode("utf-8")),
                "sha256": intended,
                "recovered_after_restart": True,
            },
        },
        True,
    )


def _recovery_mismatch(
    intended: str | None,
    observed: str | None,
    message: str,
) -> tuple[ActionExecutionState, dict[str, Any], bool]:
    return (
        ActionExecutionState.FAILED,
        {
            "ok": False,
            "data": {
                "intended_sha256": intended,
                "observed_sha256": observed,
            },
            "error_code": "execution_recovery_mismatch",
            "message": message,
        },
        False,
    )


def _ensure_column(
    connection: sqlite3.Connection,
    table: str,
    column: str,
    declaration: str,
) -> None:
    columns = {
        row["name"]
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if column not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
