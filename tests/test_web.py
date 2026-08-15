import inspect
from pathlib import Path

from fastapi.testclient import TestClient

from safeloop.config import Settings
from safeloop.credentials import CredentialStore
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.models import TaskStatus
from safeloop.providers import MockLLM
from safeloop.service import TaskService
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher
from safeloop.web import create_app


class MemoryKeyring:
    def __init__(self) -> None:
        self.values = {}

    def get_password(self, service, username):
        return self.values.get((service, username))

    def set_password(self, service, username, password):
        self.values[(service, username)] = password

    def delete_password(self, service, username):
        self.values.pop((service, username), None)


def build_web_stack(
    tmp_path: Path,
    actions: list[dict[str, object]],
    *,
    public_demo: bool = False,
    max_write_bytes_without_approval: int = 65_536,
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "tests").mkdir()
    (workspace / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    settings = Settings(
        public_demo=public_demo,
        pytest_timeout_seconds=10,
        max_write_bytes_without_approval=max_write_bytes_without_approval,
    )
    repository = Repository(tmp_path / "web.db")

    def loop_factory(path: Path, provider_name: str) -> AgentLoop:
        assert provider_name == "mock"
        return AgentLoop(
            repository,
            MockLLM(actions),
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
    credentials = CredentialStore(
        keyring_backend=MemoryKeyring(),
        environ={},
        public_demo=public_demo,
    )
    return create_app(settings, service, credentials), service, workspace


def local_client(app) -> TestClient:
    return TestClient(
        app,
        base_url="http://localhost",
        client=("127.0.0.1", 50000),
    )


def test_create_and_inspect_mock_task(tmp_path: Path) -> None:
    app, _, workspace = build_web_stack(
        tmp_path,
        [
            {"type": "run_tests", "target": "tests/test_ok.py"},
            {"type": "finish", "summary": "done"},
        ],
    )
    client = local_client(app)
    response = client.post(
        "/api/tasks",
        json={
            "goal": "run tests",
            "workspace": str(workspace),
            "provider": "mock",
            "max_steps": 8,
        },
    )
    assert response.status_code == 201
    task_id = response.json()["id"]
    detail = client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    assert "actions" in detail.json()
    assert detail.json()["task"]["goal"] == "run tests"


def test_task_page_shows_timeline_and_approval_controls(tmp_path: Path) -> None:
    app, service, workspace = build_web_stack(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            }
        ],
        max_write_bytes_without_approval=4,
    )
    task = service.create_task("add test", workspace, "mock", 8)
    service.run_now(task.id)
    client = local_client(app)
    response = client.get(f"/tasks/{task.id}")
    assert response.status_code == 200
    assert "Approval required" in response.text
    assert "Approve" in response.text
    assert "Reject" in response.text
    assert "test_write" in response.text
    assert "large_write" in response.text


def test_api_approval_resumes_waiting_task(tmp_path: Path) -> None:
    app, service, workspace = build_web_stack(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            },
            {"type": "run_tests", "target": "tests/test_new.py"},
            {"type": "finish", "summary": "done"},
        ],
    )
    task = service.create_task("add test", workspace, "mock", 8)
    service.run_now(task.id)
    approval = service.pending_approval(task.id)
    client = local_client(app)
    response = client.post(
        f"/api/approvals/{approval.id}/approve",
        json={"reason": "reviewed"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == TaskStatus.SUCCEEDED.value


def test_approval_routes_do_not_run_blocking_loop_on_event_loop(
    tmp_path: Path,
) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    endpoints = {
        route.path: route.endpoint
        for route in app.routes
        if hasattr(route, "endpoint")
    }

    assert inspect.iscoroutinefunction(
        endpoints["/approvals/{approval_id}/approve"]
    ) is False
    assert inspect.iscoroutinefunction(
        endpoints["/api/approvals/{approval_id}/approve"]
    ) is False


def test_local_credential_endpoints_never_return_plaintext(tmp_path: Path) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    client = local_client(app)
    assert client.put(
        "/api/credentials",
        json={"value": "placeholder-secret"},
    ).status_code == 204
    status = client.get("/api/credentials/status")
    assert status.json() == {
        "configured": True,
        "source": "keyring",
        "read_only": False,
    }
    assert "placeholder-secret" not in status.text
    assert client.delete("/api/credentials").status_code == 204


def test_local_state_changes_reject_non_loopback_host(tmp_path: Path) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    client = TestClient(app, base_url="http://attacker.example")

    response = client.put(
        "/api/credentials",
        headers={"origin": "http://attacker.example"},
        json={"value": "placeholder-must-not-be-stored"},
    )

    assert response.status_code == 403


def test_local_credentials_reject_remote_peer_even_with_localhost_host(
    tmp_path: Path,
) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    client = TestClient(
        app,
        base_url="http://localhost",
        client=("203.0.113.10", 50000),
    )

    assert client.get("/api/credentials/status").status_code == 403
    assert client.put(
        "/api/credentials",
        json={"value": "placeholder-must-not-be-stored"},
    ).status_code == 403


def test_local_state_changes_reject_dns_rebinding_host(tmp_path: Path) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    client = TestClient(
        app,
        base_url="http://attacker.example",
        client=("127.0.0.1", 50000),
    )

    response = client.put(
        "/api/credentials",
        headers={"origin": "http://attacker.example"},
        json={"value": "placeholder-must-not-be-stored"},
    )

    assert response.status_code == 403


def test_state_change_rejects_cross_site_referer_without_origin(
    tmp_path: Path,
) -> None:
    app, _, workspace = build_web_stack(tmp_path, [], public_demo=True)
    client = TestClient(app)

    response = client.post(
        "/api/tasks",
        headers={"referer": "https://attacker.example/form"},
        json={
            "goal": "inspect",
            "workspace": str(workspace),
            "provider": "mock",
            "max_steps": 8,
        },
    )

    assert response.status_code == 403


def test_public_demo_blocks_credentials_openai_and_arbitrary_path(
    tmp_path: Path,
) -> None:
    app, _, workspace = build_web_stack(tmp_path, [], public_demo=True)
    client = TestClient(app)
    assert client.get("/api/credentials/status").status_code == 404
    response = client.post(
        "/api/tasks",
        json={
            "goal": "inspect",
            "provider": "openai",
            "max_steps": 8,
        },
    )
    assert response.status_code == 422
    other = tmp_path / "other"
    other.mkdir()
    response = client.post(
        "/api/tasks",
        json={
            "goal": "inspect",
            "workspace": str(other),
            "provider": "mock",
            "max_steps": 8,
        },
    )
    assert response.status_code == 422


def test_public_demo_creates_server_workspace_without_exposing_path(
    tmp_path: Path,
) -> None:
    app, service, template = build_web_stack(
        tmp_path,
        [
            {"type": "run_tests", "target": "tests/test_ok.py"},
            {"type": "finish", "summary": "done"},
        ],
        public_demo=True,
    )
    client = TestClient(app)

    response = client.post(
        "/api/tasks",
        json={"goal": "inspect", "provider": "mock", "max_steps": 8},
    )

    assert response.status_code == 201
    assert response.json()["workspace"] == "isolated-demo"
    stored = service.get_task(response.json()["id"])
    assert Path(stored.workspace) != template


def test_public_index_does_not_reveal_another_active_task(tmp_path: Path) -> None:
    app, service, _ = build_web_stack(tmp_path, [], public_demo=True)
    task = service.create_task("private timeline", None, "mock", 8)

    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert task.id not in response.text
    assert "Open active task" not in response.text


def test_public_approval_response_redacts_server_workspace(tmp_path: Path) -> None:
    app, service, _ = build_web_stack(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            }
        ],
        public_demo=True,
    )
    task = service.create_task("approval demo", None, "mock", 8)
    service.run_now(task.id)
    approval = service.pending_approval(task.id)

    response = TestClient(app).post(
        f"/api/approvals/{approval.id}/approve",
        json={"reason": "reviewed"},
    )

    assert response.status_code == 200
    assert response.json()["workspace"] == "isolated-demo"


def test_task_detail_hides_test_evidence_from_an_older_workspace_revision(
    tmp_path: Path,
) -> None:
    app, service, workspace = build_web_stack(
        tmp_path,
        [
            {"type": "write_file", "path": "app.py", "content": "value = 1\n"},
            {"type": "run_tests", "target": "tests/test_ok.py"},
            {"type": "write_file", "path": "app.py", "content": "value = 2\n"},
        ],
    )
    task = service.create_task("change app", workspace, "mock", 8)
    service.run_now(task.id)

    response = local_client(app).get(f"/api/tasks/{task.id}")

    assert response.status_code == 200
    assert response.json()["task"]["workspace_revision"] == 2
    assert response.json()["latest_test"] is None


def test_index_is_the_operator_console_not_a_marketing_page(tmp_path: Path) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "New task" in response.text
    assert "SafeLoop" in response.text
    assert "workspace" in response.text.lower()


def test_timeline_css_preserves_columns_for_mobile_scrolling(tmp_path: Path) -> None:
    app, _, _ = build_web_stack(tmp_path, [])
    response = TestClient(app).get("/static/styles.css")

    assert response.status_code == 200
    assert ".timeline-table-wrap { overflow-x: auto;" in response.text
    assert ".timeline-table { width: 100%; min-width: 820px;" in response.text
