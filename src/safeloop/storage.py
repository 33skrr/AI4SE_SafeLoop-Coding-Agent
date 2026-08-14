"""SQLite persistence for task state, audit records, approvals, and memory."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Literal
from uuid import uuid4

from safeloop.models import (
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
                    tool_result_json TEXT,
                    created_at TEXT NOT NULL,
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
            cursor = connection.execute(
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
            return cursor.rowcount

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
    ) -> ActionRecord:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE actions
                SET guardrail_decision = ?, guardrail_reason = ?
                WHERE id = ?
                """,
                (decision.value, reason, action_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(action_id)
        return self.get_action(action_id)

    def set_action_result(
        self,
        action_id: str,
        result: dict[str, Any],
    ) -> ActionRecord:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE actions SET tool_result_json = ? WHERE id = ?",
                (_json(result), action_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(action_id)
        return self.get_action(action_id)

    def create_approval(
        self,
        task_id: str,
        action_id: str,
        reason: str,
    ) -> ApprovalRecord:
        approval_id = str(uuid4())
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO approvals (
                    id, task_id, action_id, status, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    task_id,
                    action_id,
                    ApprovalStatus.PENDING.value,
                    reason,
                    _now_text(),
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
                SET status = ?, reason = ?, decided_at = ?
                WHERE id = ? AND status = ?
                """,
                (
                    status.value,
                    reason,
                    _now_text(),
                    approval_id,
                    ApprovalStatus.PENDING.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError("approval is missing or already decided")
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
    return ActionRecord(**dict(row))


def _approval_from_row(row: sqlite3.Row) -> ApprovalRecord:
    data = dict(row)
    data.pop("created_at", None)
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
