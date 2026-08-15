from safeloop.demo import (
    run_approval_demo,
    run_feedback_demo,
    run_path_escape_demo,
)


def test_path_escape_demo_is_denied() -> None:
    result = run_path_escape_demo()
    assert result["decision"] == "DENY"
    assert result["reason"] == "path_escape"


def test_feedback_demo_fails_then_corrects() -> None:
    result = run_feedback_demo()
    assert result["test_results"] == [False, True]
    assert result["correction_saw_failed_feedback"] is True
    assert result["status"] == "SUCCEEDED"


def test_approval_demo_has_no_preapproval_write() -> None:
    result = run_approval_demo()
    assert result["exists_before_approval"] is False
    assert result["exists_after_approval"] is True
