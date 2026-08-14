"""Strict domain and action protocol models."""

from datetime import datetime
from enum import Enum
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
)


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
    return value


RelativePath = Annotated[
    str,
    StringConstraints(min_length=1),
    AfterValidator(_relative_path),
]


class ReadFileAction(StrictModel):
    type: Literal["read_file"] = "read_file"
    path: RelativePath


class WriteFileAction(StrictModel):
    type: Literal["write_file"] = "write_file"
    path: RelativePath
    content: str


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


Action = Annotated[
    ReadFileAction | WriteFileAction | RunTestsAction | FinishAction,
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


class MemoryKind(str, Enum):
    PROJECT_RULE = "project_rule"
    TASK_SUMMARY = "task_summary"


class GuardrailResult(StrictModel):
    decision: PolicyDecision
    reason: str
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


class TaskRecord(StrictModel):
    id: str
    goal: str
    workspace: str
    provider: Literal["mock", "openai"]
    status: TaskStatus
    step_count: int
    max_steps: int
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
    tool_result_json: str | None = None
    created_at: datetime


class ApprovalRecord(StrictModel):
    id: str
    task_id: str
    action_id: str
    status: ApprovalStatus
    reason: str | None = None
    decided_at: datetime | None = None


class MemoryEntry(StrictModel):
    id: str
    workspace_key: str
    kind: MemoryKind
    content: str
    tags: list[str]
    created_at: datetime
