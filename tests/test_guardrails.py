from pathlib import Path

import pytest

from safeloop.config import Settings
from safeloop.guardrails import Guardrail
from safeloop.models import (
    FinishAction,
    PolicyDecision,
    ReadFileAction,
    RunTestsAction,
    WriteFileAction,
)


def test_allows_normal_source_write(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    result = Guardrail(Settings()).evaluate(
        tmp_path,
        WriteFileAction(path="src/app.py", content="x = 1\n"),
    )
    assert result.decision is PolicyDecision.ALLOW
    assert result.normalized_path == "src/app.py"


def test_requires_approval_for_test_write(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    result = Guardrail(Settings()).evaluate(
        tmp_path,
        WriteFileAction(
            path="tests/test_app.py",
            content="def test_x():\n    assert True\n",
        ),
    )
    assert result.decision is PolicyDecision.REQUIRE_APPROVAL
    assert result.reason == "test_write"


def test_requires_approval_for_large_write(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    settings = Settings(max_write_bytes_without_approval=4)
    result = Guardrail(settings).evaluate(
        tmp_path,
        WriteFileAction(path="src/app.py", content="12345"),
    )
    assert result.decision is PolicyDecision.REQUIRE_APPROVAL
    assert result.reason == "large_write"


def test_records_all_risk_reasons_for_large_test_write(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    result = Guardrail(Settings(max_write_bytes_without_approval=4)).evaluate(
        tmp_path,
        WriteFileAction(path="tests/test_app.py", content="12345"),
    )

    assert result.decision is PolicyDecision.REQUIRE_APPROVAL
    assert result.reasons == ("test_write", "large_write")


def test_requires_approval_for_truncating_existing_file(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("keep me\n", encoding="utf-8")

    result = Guardrail(Settings()).evaluate(
        tmp_path,
        WriteFileAction(path="app.py", content=""),
    )

    assert result.decision is PolicyDecision.REQUIRE_APPROVAL
    assert result.reason == "destructive_truncate"


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        (ReadFileAction(path="../outside.py"), "path_escape"),
        (ReadFileAction(path=".env"), "sensitive_path"),
        (ReadFileAction(path="private.pem"), "sensitive_path"),
        (ReadFileAction(path=".git/config"), "sensitive_path"),
        (ReadFileAction(path="image.png"), "unsupported_extension"),
    ],
)
def test_denies_unsafe_read_paths(
    tmp_path: Path,
    action: ReadFileAction,
    reason: str,
) -> None:
    result = Guardrail(Settings()).evaluate(tmp_path, action)
    assert result.decision is PolicyDecision.DENY
    assert result.reason == reason


def test_denies_write_when_parent_directory_is_missing(tmp_path: Path) -> None:
    result = Guardrail(Settings()).evaluate(
        tmp_path,
        WriteFileAction(path="missing/app.py", content="x = 1\n"),
    )
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "parent_missing"


def test_denies_symlink_escape(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    link = tmp_path / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    result = Guardrail(Settings()).evaluate(
        tmp_path,
        ReadFileAction(path="link/secret.py"),
    )
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "path_escape"


def test_denies_symlink_even_when_it_points_inside_workspace(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    result = Guardrail(Settings()).evaluate(
        tmp_path,
        ReadFileAction(path="link/app.py"),
    )

    assert result.decision is PolicyDecision.DENY
    assert result.reason == "symlink_path"


@pytest.mark.parametrize("target", ["", "tests", "tests/test_app.py", "test_root.py"])
def test_allows_controlled_pytest_targets(tmp_path: Path, target: str) -> None:
    result = Guardrail(Settings()).evaluate(tmp_path, RunTestsAction(target=target))
    assert result.decision is PolicyDecision.ALLOW


@pytest.mark.parametrize("target", ["src/app.py", "README.md", "tests/../src/app.py"])
def test_denies_non_test_pytest_targets(tmp_path: Path, target: str) -> None:
    result = Guardrail(Settings()).evaluate(tmp_path, RunTestsAction(target=target))
    assert result.decision is PolicyDecision.DENY
    assert result.reason == "invalid_test_target"


def test_finish_is_allowed_for_loop_level_validation(tmp_path: Path) -> None:
    result = Guardrail(Settings()).evaluate(tmp_path, FinishAction(summary="done"))
    assert result.decision is PolicyDecision.ALLOW
    assert result.reason == "finish"
