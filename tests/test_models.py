import pytest
from pydantic import ValidationError

from safeloop.models import (
    FinishAction,
    ReadFileAction,
    RunTestsAction,
    WriteFileAction,
    parse_action,
)


def test_parse_each_allowed_action():
    assert parse_action({"type": "read_file", "path": "src/app.py"}) == ReadFileAction(
        path="src/app.py"
    )
    assert parse_action(
        {"type": "write_file", "path": "src/app.py", "content": "x = 1\n"}
    ) == WriteFileAction(path="src/app.py", content="x = 1\n")
    assert parse_action(
        {"type": "run_tests", "target": "tests/test_app.py"}
    ) == RunTestsAction(target="tests/test_app.py")
    assert parse_action({"type": "finish", "summary": "tests pass"}) == FinishAction(
        summary="tests pass"
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "shell", "command": "dir"},
        {"type": "read_file", "path": "C:/secrets.txt"},
        {"type": "read_file", "path": ""},
        {"type": "finish", "summary": "ok", "extra": True},
    ],
)
def test_reject_invalid_action_payloads(payload):
    with pytest.raises(ValidationError):
        parse_action(payload)


def test_reject_absolute_test_target():
    with pytest.raises(ValidationError):
        parse_action({"type": "run_tests", "target": "C:/workspace/tests"})


@pytest.mark.parametrize("path", [r"\Windows\system32", "C:relative.py"])
def test_reject_windows_rooted_or_drive_relative_paths(path):
    with pytest.raises(ValidationError):
        parse_action({"type": "read_file", "path": path})


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "read_file", "path": "a" * 1_025},
        {"type": "read_file", "path": "界" * 342},
        {
            "type": "write_file",
            "path": "src/app.py",
            "content": "x" * 1_048_577,
        },
        {"type": "run_tests", "target": "t" * 1_025},
    ],
)
def test_rejects_actions_above_hard_input_limits(payload):
    with pytest.raises(ValidationError):
        parse_action(payload)
