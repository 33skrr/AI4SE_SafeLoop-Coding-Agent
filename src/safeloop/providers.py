"""Injectable model-provider boundary and bounded decision context."""

from collections import deque
from copy import deepcopy
import json
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from safeloop.models import Action, TestFeedback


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
        scripted = self._actions.popleft()
        if callable(scripted):
            return deepcopy(scripted(context))
        return deepcopy(scripted)


class OpenAIProvider:
    def __init__(self, *, client: Any, model: str) -> None:
        normalized_model = model.strip()
        if not normalized_model:
            raise ValueError("OpenAI model must be configured")
        self.client = client
        self.model = normalized_model
        self._schema = TypeAdapter(Action).json_schema()

    def next_action(self, context: AgentContext) -> object:
        request_context = json.dumps(
            context.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        try:
            response = self.client.responses.create(
                model=self.model,
                input=[
                    {
                        "role": "system",
                        "content": (
                            "Return exactly one SafeLoop action. Allowed types are "
                            "read_file, write_file, run_tests, and finish. Never return "
                            "shell commands or prose."
                        ),
                    },
                    {"role": "user", "content": request_context},
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "safeloop_action",
                        "strict": True,
                        "schema": self._schema,
                    }
                },
                max_output_tokens=1_000,
            )
        except Exception as exc:
            raise ProviderError("OpenAI request failed") from exc

        output_text = getattr(response, "output_text", None)
        if not isinstance(output_text, str) or not output_text.strip():
            raise ProviderError("OpenAI response did not contain JSON output")
        try:
            payload = json.loads(output_text)
        except json.JSONDecodeError as exc:
            raise ProviderError("OpenAI response was not valid JSON") from exc
        if not isinstance(payload, dict):
            raise ProviderError("OpenAI response must be a JSON object")
        return payload
