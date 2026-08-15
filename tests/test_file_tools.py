from hashlib import sha256
from pathlib import Path

import pytest

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.models import PolicyDecision, WriteFileAction
from safeloop.tools import FileTools


def test_write_then_read_utf8_file(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    tools = FileTools(tmp_path, Settings())
    written = tools.write("src/app.py", "value = 42\n")
    read = tools.read("src/app.py")
    assert written.ok is True
    assert written.data["bytes_written"] == 11
    assert written.data["sha256"] == sha256(b"value = 42\n").hexdigest()
    assert read.data["content"] == "value = 42\n"
    assert read.data["bytes_read"] == 11


def test_read_reports_non_utf8_without_raising(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_bytes(b"\xff")
    result = FileTools(tmp_path, Settings()).read("bad.py")
    assert result.ok is False
    assert result.error_code == "not_utf8"


def test_read_rejects_file_over_limit(tmp_path: Path) -> None:
    (tmp_path / "large.py").write_text("12345", encoding="utf-8")
    result = FileTools(tmp_path, Settings(max_read_bytes=4)).read("large.py")
    assert result.ok is False
    assert result.error_code == "file_too_large"


def test_missing_file_and_parent_are_structured_errors(tmp_path: Path) -> None:
    tools = FileTools(tmp_path, Settings())
    missing = tools.read("missing.py")
    write = tools.write("missing/app.py", "x = 1\n")
    assert missing.error_code == "file_not_found"
    assert write.error_code == "parent_missing"


def test_tools_reject_relative_escape_even_after_guardrail_boundary(
    tmp_path: Path,
) -> None:
    outside = tmp_path.parent / "outside.py"
    outside.write_text("secret\n", encoding="utf-8")

    result = FileTools(tmp_path, Settings()).read("../outside.py")

    assert result.ok is False
    assert result.error_code == "path_escape"


def test_tool_rejects_symlink_swapped_after_guardrail(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    action = WriteFileAction(path="src/app.py", content="changed\n")
    decision = Guardrail(Settings()).evaluate(tmp_path, action)
    assert decision.decision is PolicyDecision.ALLOW

    source.rmdir()
    outside = tmp_path_factory.mktemp("tool-race-outside")
    try:
        source.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    result = FileTools(tmp_path, Settings()).write(action.path, action.content)

    assert result.ok is False
    assert result.error_code in {"path_escape", "symlink_path"}
    assert not (outside / "app.py").exists()


def test_atomic_replace_failure_preserves_original(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "app.py"
    target.write_text("original\n", encoding="utf-8")

    def fail_replace(self: Path, target: Path) -> Path:
        raise OSError("replace blocked")

    monkeypatch.setattr(Path, "replace", fail_replace)
    result = FileTools(tmp_path, Settings()).write("app.py", "changed\n")

    assert result.ok is False
    assert result.error_code == "write_failed"
    assert target.read_text(encoding="utf-8") == "original\n"
    assert list(tmp_path.glob(".safeloop-write-*")) == []
