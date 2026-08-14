"""Controlled file and pytest tools used after governance approval."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from safeloop.config import Settings
from safeloop.feedback import parse_pytest_feedback
from safeloop.models import (
    Action,
    ReadFileAction,
    RunTestsAction,
    ToolResult,
    WriteFileAction,
)


class FileTools:
    def __init__(self, workspace: Path, settings: Settings) -> None:
        self.workspace = workspace.resolve(strict=False)
        self.settings = settings

    def read(self, path: str) -> ToolResult:
        target = self.workspace / path
        try:
            size = target.stat().st_size
            if size > self.settings.max_read_bytes:
                return _error(
                    "file_too_large",
                    f"file exceeds {self.settings.max_read_bytes} bytes",
                )
            content = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _error("file_not_found", "file does not exist")
        except IsADirectoryError:
            return _error("not_a_file", "path is not a file")
        except UnicodeDecodeError:
            return _error("not_utf8", "file is not valid UTF-8")
        except PermissionError:
            return _error("permission_denied", "file cannot be read")
        except OSError as exc:
            return _error("read_failed", str(exc))
        return ToolResult(
            ok=True,
            data={"content": content, "bytes_read": size},
        )

    def write(self, path: str, content: str) -> ToolResult:
        target = self.workspace / path
        if not target.parent.is_dir():
            return _error("parent_missing", "parent directory does not exist")
        encoded = content.encode("utf-8")
        try:
            target.write_bytes(encoded)
        except PermissionError:
            return _error("permission_denied", "file cannot be written")
        except IsADirectoryError:
            return _error("not_a_file", "path is not a file")
        except OSError as exc:
            return _error("write_failed", str(exc))
        return ToolResult(
            ok=True,
            data={
                "bytes_written": len(encoded),
                "sha256": sha256(encoded).hexdigest(),
            },
        )


class PytestRunner:
    def __init__(self, workspace: Path, settings: Settings) -> None:
        self.workspace = workspace.resolve(strict=False)
        self.settings = settings

    def run(self, target: str = "") -> ToolResult:
        args = [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(self.workspace / ".safeloop-pytest-tmp"),
        ]
        if target:
            args.append(target)
        try:
            completed = subprocess.run(
                args,
                cwd=self.workspace,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.settings.pytest_timeout_seconds,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            partial = _combine_output(exc.stdout or "", exc.stderr or "")
            return ToolResult(
                ok=False,
                data={"output": _cap(partial, self.settings.max_tool_output_chars)},
                error_code="pytest_timeout",
                message=f"pytest exceeded {self.settings.pytest_timeout_seconds} seconds",
            )
        except OSError as exc:
            return _error("pytest_start_failed", str(exc))

        stdout = _cap(completed.stdout, self.settings.max_tool_output_chars)
        stderr = _cap(completed.stderr, self.settings.max_tool_output_chars)
        output = _cap(
            _combine_output(completed.stdout, completed.stderr),
            self.settings.max_tool_output_chars,
        )
        feedback = parse_pytest_feedback(completed.returncode, output)
        return ToolResult(
            ok=True,
            data={
                "args": args,
                "exit_code": completed.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "output": output,
                "feedback": feedback.model_dump(mode="json"),
            },
        )


class ToolDispatcher:
    """Route only the executable actions in the SafeLoop protocol."""

    def __init__(self, workspace: Path, settings: Settings) -> None:
        self.file_tools = FileTools(workspace, settings)
        self.pytest_runner = PytestRunner(workspace, settings)

    def execute(self, action: Action) -> ToolResult:
        if isinstance(action, ReadFileAction):
            return self.file_tools.read(action.path)
        if isinstance(action, WriteFileAction):
            return self.file_tools.write(action.path, action.content)
        if isinstance(action, RunTestsAction):
            return self.pytest_runner.run(action.target)
        return _error("unsupported_action", "action has no executable tool")


def _combine_output(stdout: str | bytes, stderr: str | bytes) -> str:
    parts = (_as_text(stdout).strip(), _as_text(stderr).strip())
    return "\n".join(part for part in parts if part)


def _as_text(value: str | bytes) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _cap(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    marker = "\n...[truncated]...\n"
    if limit <= len(marker):
        return value[:limit]
    remaining = limit - len(marker)
    head = remaining // 2
    tail = remaining - head
    return f"{value[:head]}{marker}{value[-tail:]}"


def _error(code: str, message: str) -> ToolResult:
    return ToolResult(ok=False, error_code=code, message=message)
