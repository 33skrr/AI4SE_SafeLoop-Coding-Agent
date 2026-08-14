from safeloop.feedback import parse_pytest_feedback


def test_parse_failed_pytest_summary() -> None:
    output = (
        "================ short test summary info ================\n"
        "FAILED tests/test_math.py::test_zero - ZeroDivisionError\n"
        "================ 1 failed, 3 passed in 0.12s ================\n"
    )
    feedback = parse_pytest_feedback(1, output)
    assert feedback.passed is False
    assert feedback.passed_count == 3
    assert feedback.failed_count == 1
    assert "test_zero" in feedback.failure_summary


def test_exit_code_is_authoritative_when_summary_is_missing() -> None:
    feedback = parse_pytest_feedback(2, "pytest collection interrupted")
    assert feedback.passed is False
    assert feedback.exit_code == 2
    assert feedback.failure_summary == "pytest collection interrupted"


def test_passing_feedback_uses_exit_code_zero() -> None:
    feedback = parse_pytest_feedback(0, "2 passed in 0.03s")
    assert feedback.passed is True
    assert feedback.passed_count == 2
    assert feedback.failed_count == 0

