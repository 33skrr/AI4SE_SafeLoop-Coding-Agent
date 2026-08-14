"""Injectable model-provider boundary and bounded decision context."""

from collections import deque
from copy import deepcopy
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from safeloop.models import TestFeedback


class ProviderError(RuntimeError):
    """A provider could not return the next action."""


class AgentContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    goal: str = Field(min_length=1, max_length=4_000)
    memories: tuple[str, ...] = ()
    recent_actions: tuple[dict[str, Any], ...] = ()
    latest_test: TestFeedback | None = None
    remaining_steps: int = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def enforce_context_caps(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        memories = list(data.get("memories") or [])
        recent_actions = list(data.get("recent_actions") or [])
        data["memories"] = tuple(deepcopy(memories[:5]))
        data["recent_actions"] = tuple(deepcopy(recent_actions[-6:]))
        return data


class LLMProvider(Protocol):
    def next_action(self, context: AgentContext) -> object:
        """Return one untrusted structured action payload."""


class MockLLM:
    def __init__(self, actions: list[object]) -> None:
        self._actions = deque(deepcopy(actions))
        self.contexts: list[AgentContext] = []

    def next_action(self, context: AgentContext) -> object:
        self.contexts.append(context)
        if not self._actions:
            raise ProviderError("mock action queue exhausted")
        return deepcopy(self._actions.popleft())
