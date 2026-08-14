from pathlib import Path
import subprocess

from safeloop.config import Settings
from safeloop.tools import PytestRunner


def test_runner_executes_pytest_and_returns_passing_feedback(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    result = PytestRunner(
        tmp_path,
        Settings(pytest_timeout_seconds=10),
    ).run("tests/test_ok.py")
    assert result.ok is True
    assert result.data["feedback"]["passed"] is True
    assert result.data["feedback"]["passed_count"] == 1
    assert result.data["args"][-1] == "tests/test_ok.py"


def test_runner_uses_workspace_temp_and_disables_pytest_cache(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def complete(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "1 passed", "")

    monkeypatch.setattr(subprocess, "run", complete)

    result = PytestRunner(tmp_path, Settings()).run()

    assert result.data["args"] == [
        result.data["args"][0],
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "--basetemp",
        str(tmp_path / ".safeloop-pytest-tmp"),
    ]


def test_runner_treats_test_failure_as_feedback_not_tool_crash(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_fail.py").write_text(
        "def test_fail():\n    assert False\n",
        encoding="utf-8",
    )
    result = PytestRunner(tmp_path, Settings()).run("tests/test_fail.py")
    assert result.ok is True
    assert result.data["exit_code"] == 1
    assert result.data["feedback"]["passed"] is False
    assert result.data["feedback"]["failed_count"] == 1


def test_runner_times_out_with_structured_error(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_slow.py").write_text(
        "import time\n\ndef test_slow():\n    print('started', flush=True)\n    time.sleep(5)\n",
        encoding="utf-8",
    )
    result = PytestRunner(
        tmp_path,
        Settings(pytest_timeout_seconds=1),
    ).run("tests/test_slow.py")
    assert result.ok is False
    assert result.error_code == "pytest_timeout"


def test_runner_decodes_partial_byte_output_on_timeout(
    tmp_path: Path,
    monkeypatch,
) -> None:
    def raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=args[0],
            timeout=1,
            output=b"started",
            stderr=b"warning",
        )

    monkeypatch.setattr(subprocess, "run", raise_timeout)
    result = PytestRunner(tmp_path, Settings()).run()
    assert result.error_code == "pytest_timeout"
    assert "started" in result.data["output"]
    assert "warning" in result.data["output"]


def test_runner_caps_captured_output(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_output.py").write_text(
        "def test_output():\n    print('x' * 200)\n    assert False\n",
        encoding="utf-8",
    )
    result = PytestRunner(
        tmp_path,
        Settings(max_tool_output_chars=80),
    ).run("tests/test_output.py")
    assert len(result.data["output"]) <= 80
