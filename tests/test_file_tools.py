from hashlib import sha256
from pathlib import Path

from safeloop.config import Settings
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

