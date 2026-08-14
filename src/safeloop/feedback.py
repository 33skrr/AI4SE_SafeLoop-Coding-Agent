"""Deterministic pytest feedback parsing."""

import re

from safeloop.models import TestFeedback


def _summary_count(output: str, label: str) -> int:
    match = re.search(rf"(?<!\w)(\d+)\s+{label}\b", output, re.IGNORECASE)
    return int(match.group(1)) if match else 0


def parse_pytest_feedback(exit_code: int, output: str) -> TestFeedback:
    """Parse useful counts while treating the process exit code as authoritative."""

    passed_count = _summary_count(output, "passed")
    failed_count = _summary_count(output, "failed") + _summary_count(output, "errors?")
    failure_lines = [
        line.strip()
        for line in output.splitlines()
        if line.lstrip().startswith(("FAILED ", "ERROR "))
    ]
    if failure_lines:
        failure_summary = "\n".join(failure_lines[:5])
    elif exit_code != 0:
        nonempty = [line.strip() for line in output.splitlines() if line.strip()]
        failure_summary = nonempty[-1][:1_000] if nonempty else f"pytest exited {exit_code}"
    else:
        failure_summary = ""

    return TestFeedback(
        passed=exit_code == 0,
        exit_code=exit_code,
        passed_count=passed_count,
        failed_count=failed_count,
        failure_summary=failure_summary,
        raw_output=output,
    )
