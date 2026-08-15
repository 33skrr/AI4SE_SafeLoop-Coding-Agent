"""FastAPI application and minimal operator console."""

import json
import os
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from safeloop.config import Settings, load_settings
from safeloop.credentials import CredentialStore
from safeloop.guardrails import Guardrail
from safeloop.loop import AgentLoop
from safeloop.providers import MockLLM, OpenAIProvider
from safeloop.service import TaskService
from safeloop.storage import Repository
from safeloop.tools import ToolDispatcher


PACKAGE_DIR = Path(__file__).parent
LOCAL_CREDENTIAL_PATHS = {
    "/api/credentials",
    "/api/credentials/status",
    "/credentials",
    "/credentials/clear",
}


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskCreateRequest(ApiModel):
    goal: str = Field(min_length=1, max_length=4_000)
    workspace: str | None = None
    provider: Literal["mock", "openai"]
    max_steps: int = Field(default=8, ge=1, le=20)


class ReasonRequest(ApiModel):
    reason: str = Field(min_length=1, max_length=1_000)


class CredentialRequest(ApiModel):
    value: str = Field(min_length=1, max_length=10_000)


def create_app(
    settings: Settings,
    service: TaskService,
    credential_store: CredentialStore,
) -> FastAPI:
    app = FastAPI(title="SafeLoop", version="0.1.0")
    templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")
    app.mount(
        "/static",
        StaticFiles(directory=PACKAGE_DIR / "static"),
        name="static",
    )

    @app.middleware("http")
    async def same_origin_posts(request: Request, call_next):
        if (
            not settings.public_demo
            and request.url.path in LOCAL_CREDENTIAL_PATHS
            and (
                not _is_loopback_peer(request)
                or not _is_loopback_host(request)
            )
        ):
            return JSONResponse(
                {"detail": "credential endpoints require a loopback client"},
                status_code=403,
            )
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if not settings.public_demo and (
                not _is_loopback_peer(request)
                or not _is_loopback_host(request)
            ):
                return JSONResponse(
                    {"detail": "local state changes require a loopback client"},
                    status_code=403,
                )
            origin = request.headers.get("origin") or _referer_origin(request)
            host = request.headers.get("host")
            if origin and host:
                expected = f"{request.url.scheme}://{host}"
                if origin.rstrip("/") != expected.rstrip("/"):
                    return JSONResponse(
                        {"detail": "cross-origin state change rejected"},
                        status_code=403,
                    )
        return await call_next(request)

    @app.exception_handler(KeyError)
    async def not_found_handler(request: Request, error: KeyError):
        return JSONResponse({"detail": "resource not found"}, status_code=404)

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, error: ValueError):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(RuntimeError)
    async def conflict_handler(request: Request, error: RuntimeError):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "settings": settings,
                "active_task": (
                    None
                    if settings.public_demo
                    else service.repository.active_task()
                ),
                "public_workspace": "Fresh isolated copy",
                "credential_status": (
                    None if settings.public_demo else credential_store.status()
                ),
            },
        )

    @app.post("/tasks")
    async def create_task_form(
        goal: str = Form(...),
        workspace: str = Form(""),
        provider: Literal["mock", "openai"] = Form(...),
        max_steps: int = Form(8),
    ):
        task = service.create_task(goal, workspace, provider, max_steps)
        service.start(task.id)
        return RedirectResponse(f"/tasks/{task.id}", status_code=303)

    @app.get("/tasks/{task_id}", response_class=HTMLResponse)
    async def task_page(request: Request, task_id: str):
        detail = _task_detail(service, task_id)
        return templates.TemplateResponse(
            request,
            "task.html",
            {
                "settings": settings,
                "display_workspace": (
                    "isolated-demo"
                    if settings.public_demo
                    else detail["task"].workspace
                ),
                **detail,
            },
        )

    @app.post("/approvals/{approval_id}/approve")
    def approve_form(
        approval_id: str,
        reason: str = Form("Approved in operator console"),
    ):
        task = service.approve(approval_id, reason)
        return RedirectResponse(f"/tasks/{task.id}", status_code=303)

    @app.post("/approvals/{approval_id}/reject")
    async def reject_form(
        approval_id: str,
        reason: str = Form("Rejected in operator console"),
    ):
        task = service.reject(approval_id, reason)
        return RedirectResponse(f"/tasks/{task.id}", status_code=303)

    @app.post("/api/tasks", status_code=201)
    async def create_task_api(payload: TaskCreateRequest):
        task = service.create_task(
            payload.goal,
            payload.workspace,
            payload.provider,
            payload.max_steps,
        )
        service.start(task.id)
        return _task_payload(task, settings)

    @app.get("/api/tasks/{task_id}")
    async def task_detail_api(task_id: str):
        detail = _task_detail(service, task_id)
        return {
            "task": _task_payload(detail["task"], settings),
            "actions": [item["record"].model_dump(mode="json") for item in detail["actions"]],
            "approval": (
                detail["approval"].model_dump(mode="json")
                if detail["approval"] is not None
                else None
            ),
            "latest_test": detail["latest_test"],
        }

    @app.post("/api/approvals/{approval_id}/approve")
    def approve_api(approval_id: str, payload: ReasonRequest):
        task = service.approve(approval_id, payload.reason)
        return _task_payload(task, settings)

    @app.post("/api/approvals/{approval_id}/reject")
    async def reject_api(approval_id: str, payload: ReasonRequest):
        task = service.reject(approval_id, payload.reason)
        return _task_payload(task, settings)

    if not settings.public_demo:

        @app.get("/api/credentials/status")
        async def credential_status():
            return credential_store.status()

        @app.put("/api/credentials", status_code=204)
        async def set_credential(payload: CredentialRequest):
            credential_store.set(payload.value)
            return Response(status_code=204)

        @app.delete("/api/credentials", status_code=204)
        async def clear_credential():
            credential_store.clear()
            return Response(status_code=204)

        @app.post("/credentials")
        async def set_credential_form(value: str = Form(...)):
            credential_store.set(value)
            return RedirectResponse("/", status_code=303)

        @app.post("/credentials/clear")
        async def clear_credential_form():
            credential_store.clear()
            return RedirectResponse("/", status_code=303)

    return app


def _is_loopback_peer(request: Request) -> bool:
    if request.client is None:
        return False
    try:
        return ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def _is_loopback_host(request: Request) -> bool:
    hostname = request.url.hostname
    if hostname is None:
        return False
    lowered = hostname.rstrip(".").lower()
    if lowered == "localhost" or lowered.endswith(".localhost"):
        return True
    try:
        return ip_address(lowered).is_loopback
    except ValueError:
        return False


def _referer_origin(request: Request) -> str | None:
    referer = request.headers.get("referer")
    if not referer:
        return None
    parsed = urlsplit(referer)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _task_detail(service: TaskService, task_id: str) -> dict[str, object]:
    task = service.get_task(task_id)
    records = service.repository.list_actions(task_id)
    action_views = []
    latest_test = None
    for record in records:
        payload = json.loads(record.payload_json)
        result = json.loads(record.tool_result_json) if record.tool_result_json else None
        if record.action_type == "run_tests" and result:
            feedback = result.get("data", {}).get("feedback")
            if (
                isinstance(feedback, dict)
                and feedback.get("workspace_revision", 0)
                == task.workspace_revision
            ):
                latest_test = feedback
        action_views.append(
            {
                "record": record,
                "payload_text": json.dumps(payload, ensure_ascii=False, indent=2),
                "result_text": (
                    json.dumps(result, ensure_ascii=False, indent=2)
                    if result is not None
                    else "Pending"
                ),
            }
        )
    return {
        "task": task,
        "actions": action_views,
        "approval": service.repository.pending_approval(task_id),
        "latest_test": latest_test,
    }


def _task_payload(task, settings: Settings) -> dict[str, object]:
    payload = task.model_dump(mode="json")
    if settings.public_demo:
        payload["workspace"] = "isolated-demo"
    return payload


def build_default_app() -> FastAPI:
    config_path = os.environ.get("SAFELOOP_CONFIG")
    settings = load_settings(config_path) if config_path else Settings()
    if os.environ.get("SAFELOOP_PUBLIC_DEMO") == "1":
        settings = settings.model_copy(update={"public_demo": True})
    if settings.openai_model is None and os.environ.get("OPENAI_MODEL"):
        settings = settings.model_copy(update={"openai_model": os.environ["OPENAI_MODEL"]})

    data_dir = Path(os.environ.get("SAFELOOP_DATA_DIR", ".safeloop")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    public_workspace = None
    if settings.public_demo:
        public_workspace = Path(
            os.environ.get("SAFELOOP_DEMO_WORKSPACE", data_dir / "demo-workspace")
        ).resolve()
        _ensure_demo_workspace(public_workspace)

    repository = Repository(data_dir / "safeloop.db")
    credentials = CredentialStore(public_demo=settings.public_demo)

    def loop_factory(workspace: Path, provider_name: str) -> AgentLoop:
        if provider_name == "mock":
            provider = MockLLM(
                [
                    {"type": "run_tests", "target": ""},
                    {"type": "finish", "summary": "Mock task completed"},
                ]
            )
        else:
            api_key = credentials.get()
            if not api_key:
                raise ValueError("OpenAI credential is not configured")
            provider = OpenAIProvider(
                client=OpenAI(api_key=api_key),
                model=settings.openai_model or "",
            )
        return AgentLoop(
            repository,
            provider,
            Guardrail(settings),
            ToolDispatcher(workspace, settings),
            settings,
        )

    service = TaskService(
        repository,
        loop_factory,
        settings,
        public_workspace=public_workspace,
    )
    return create_app(settings, service, credentials)


def _ensure_demo_workspace(workspace: Path) -> None:
    tests = workspace / "tests"
    tests.mkdir(parents=True, exist_ok=True)
    demo_test = tests / "test_demo.py"
    if not demo_test.exists():
        demo_test.write_text("def test_demo():\n    assert True\n", encoding="utf-8")


def main() -> None:
    import uvicorn

    uvicorn.run(
        build_default_app(),
        host=os.environ.get("SAFELOOP_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )
