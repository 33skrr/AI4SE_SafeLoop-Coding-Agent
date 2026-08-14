from pathlib import Path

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
            workspace,
            "mock",
            max_steps,
        )
        return service, task.id

    return create

