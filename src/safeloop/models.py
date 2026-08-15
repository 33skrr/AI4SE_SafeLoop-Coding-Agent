"""Strict domain and action protocol models."""

from datetime import datetime
from enum import Enum
import json
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
)


MAX_ACTION_JSON_BYTES = 1_100_000


class StrictModel(BaseModel):
    """Immutable model that rejects fields outside its declared schema."""

    model_config = ConfigDict(extra="forbid", frozen=True)


def _relative_path(value: str) -> str:
    posix_path = PurePosixPath(value)
    windows_path = PureWindowsPath(value)
    if (
        posix_path.root
        or windows_path.root
        or windows_path.drive
        or posix_path.is_absolute()
        or windows_path.is_absolute()
    ):
        raise ValueError("path must be relative")
    if len(value.encode("utf-8")) > 1_024:
        raise ValueError("path exceeds 1024 UTF-8 bytes")
    return value


RelativePath = Annotated[
    str,
    StringConstraints(min_length=1, max_length=1_024),
    AfterValidator(_relative_path),
]


class ReadFileAction(StrictModel):
    type: Literal["read_file"] = "read_file"
    path: RelativePath


class WriteFileAction(StrictModel):
    type: Literal["write_file"] = "write_file"
    path: RelativePath
    content: str

    @field_validator("content")
    @classmethod
    def _validate_content_size(cls, content: str) -> str:
        if len(content.encode("utf-8")) > 1_048_576:
            raise ValueError("content exceeds 1 MiB")
        return content


class RunTestsAction(StrictModel):
    type: Literal["run_tests"] = "run_tests"
    target: str = ""

    @field_validator("target")
    @classmethod
    def _validate_target(cls, target: str) -> str:
        return _relative_path(target) if target else target


class FinishAction(StrictModel):
    type: Literal["finish"] = "finish"
    summary: str = Field(min_length=1, max_length=4_000)


def _bounded_action_payload(payload: Any) -> Any:
    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError):
        return payload
    if len(encoded) > MAX_ACTION_JSON_BYTES:
        raise ValueError("action JSON exceeds 1100000 UTF-8 bytes")
    return payload


Action = Annotated[
    ReadFileAction | WriteFileAction | RunTestsAction | FinishAction,
    BeforeValidator(_bounded_action_payload),
    Field(discriminator="type"),
]

_ACTION_ADAPTER = TypeAdapter(Action)


def parse_action(payload: Any) -> Action:
    """Validate an untrusted payload against the action whitelist."""

    return _ACTION_ADAPTER.validate_python(payload)


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    INTERRUPTED = "INTERRUPTED"


class PolicyDecision(str, Enum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    STALE = "STALE"


class ActionExecutionState(str, Enum):
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"


class MemoryKind(str, Enum):
    PROJECT_RULE = "project_rule"
    TASK_SUMMARY = "task_summary"


class GuardrailResult(StrictModel):
    decision: PolicyDecision
    reason: str
    reasons: tuple[str, ...] = ()
    normalized_path: str | None = None


class ToolResult(StrictModel):
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    message: str | None = None


class TestFeedback(StrictModel):
    passed: bool
    exit_code: int
    passed_count: int = 0
    failed_count: int = 0
    failure_summary: str = ""
    raw_output: str = ""
    workspace_revision: int = Field(default=0, ge=0)


class TaskRecord(StrictModel):
    id: str
    goal: str
    workspace: str
    provider: Literal["mock", "openai"]
    status: TaskStatus
    step_count: int
    max_steps: int
    workspace_revision: int = Field(default=0, ge=0)
    summary: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class ActionRecord(StrictModel):
    id: str
    task_id: str
    step_no: int
    action_type: str
    payload_json: str
    guardrail_decision: PolicyDecision | None = None
    guardrail_reason: str | None = None
    guardrail_reasons: tuple[str, ...] = ()
    tool_result_json: str | None = None
    created_at: datetime
    decided_at: datetime | None = None
    execution_state: ActionExecutionState = ActionExecutionState.PENDING
    executed_at: datetime | None = None
    feedback_at: datetime | None = None


class ApprovalRecord(StrictModel):
    id: str
    task_id: str
    action_id: str
    status: ApprovalStatus
    reason: str | None = None
    risk_reasons: tuple[str, ...] = ()
    normalized_path: str | None = None
    preimage_exists: bool | None = None
    preimage_sha256: str | None = None
    human_reason: str | None = None
    decided_at: datetime | None = None


class MemoryEntry(StrictModel):
    id: str
    workspace_key: str
    kind: MemoryKind
    content: str
    tags: list[str]
    created_at: datetime
