from pathlib import Path
from types import SimpleNamespace

import pytest

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.providers import MockLLM
from safeloop.service import TaskService
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


@pytest.fixture
def service_factory():
    def create(
        workspace: Path,
        actions: list[dict[str, object]],
        *,
        public_demo: bool = False,
        max_steps: int = 8,
    ) -> tuple[TaskService, str]:
        workspace.mkdir(exist_ok=True)
        (workspace / "tests").mkdir(exist_ok=True)
        settings = Settings(
            public_demo=public_demo,
            max_steps=max_steps,
            pytest_timeout_seconds=10,
        )
        repository = Repository(workspace / "audit.db")
        provider = MockLLM(actions)

        def loop_factory(path: Path, provider_name: str) -> AgentLoop:
            assert provider_name == "mock"
            return AgentLoop(
                repository,
                provider,
                Guardrail(settings),
                ToolDispatcher(path, settings),
                settings,
            )

        service = TaskService(
            repository,
            loop_factory,
            settings,
            public_workspace=workspace if public_demo else None,
        )
        task = service.create_task(
            "complete the requested change",
            None if public_demo else workspace,
            "mock",
            max_steps,
        )
        return service, task.id

    return create


class FakeKeyring:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.values.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.values[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.values.pop((service, username), None)


@pytest.fixture
def fake_keyring() -> FakeKeyring:
    return FakeKeyring()


@pytest.fixture
def fake_openai_client():
    class FakeResponses:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                output_text='{"type":"read_file","path":"src/app.py"}'
            )

    return SimpleNamespace(responses=FakeResponses())
