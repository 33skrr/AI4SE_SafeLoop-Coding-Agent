"""Deterministic policy decisions for untrusted model actions."""

from fnmatch import fnmatch
from pathlib import Path

from safeloop.config import Settings
from safeloop.models import (
    Action,
    FinishAction,
    GuardrailResult,
    PolicyDecision,
    ReadFileAction,
    RunTestsAction,
    WriteFileAction,
)


class Guardrail:
    """Evaluate actions without performing their side effects."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def evaluate(self, workspace: Path, action: Action) -> GuardrailResult:
        root = workspace.resolve(strict=False)
        if not root.is_dir():
            return self._deny("workspace_missing")

        if isinstance(action, FinishAction):
            return GuardrailResult(
                decision=PolicyDecision.ALLOW,
                reason="finish",
            )
        if isinstance(action, RunTestsAction):
            return self._evaluate_test_target(root, action.target)

        path = action.path
        if self._contains_symlink(root, path):
            return self._deny("symlink_path", Path(path).as_posix())
        target = (root / path).resolve(strict=False)
        if not target.is_relative_to(root):
            return self._deny("path_escape")

        normalized = target.relative_to(root).as_posix()
        if self._is_sensitive(normalized):
            return self._deny("sensitive_path", normalized)
        if target.suffix.lower() not in self.settings.allowed_extensions:
            return self._deny("unsupported_extension", normalized)

        if isinstance(action, ReadFileAction):
            return self._allow("read_file", normalized)

        if not target.parent.is_dir():
            return self._deny("parent_missing", normalized)
        if len(action.content.encode("utf-8")) > self.settings.max_write_bytes:
            return self._deny("write_too_large", normalized)
        risk_reasons: list[str] = []
        if self._is_test_path(normalized):
            risk_reasons.append("test_write")
        if (
            len(action.content.encode("utf-8"))
            > self.settings.max_write_bytes_without_approval
        ):
            risk_reasons.append("large_write")
        if action.content == "" and target.is_file() and target.stat().st_size > 0:
            risk_reasons.append("destructive_truncate")
        if risk_reasons:
            return self._require_approval(tuple(risk_reasons), normalized)
        return self._allow("source_write", normalized)

    def _evaluate_test_target(
        self,
        workspace: Path,
        target_value: str,
    ) -> GuardrailResult:
        if not target_value:
            return self._allow("run_all_tests")

        if self._contains_symlink(workspace, target_value):
            return self._deny("symlink_path", Path(target_value).as_posix())
        target = (workspace / target_value).resolve(strict=False)
        if not target.is_relative_to(workspace):
            return self._deny("path_escape")
        normalized = target.relative_to(workspace).as_posix()
        if self._is_sensitive(normalized):
            return self._deny("sensitive_path", normalized)

        path = Path(normalized)
        under_tests = bool(path.parts) and path.parts[0].lower() == "tests"
        test_file = path.suffix.lower() == ".py" and (
            path.name.startswith("test_") or path.name.endswith("_test.py")
        )
        if normalized == "tests" or under_tests or test_file:
            return self._allow("run_tests", normalized)
        return self._deny("invalid_test_target", normalized)

    def _is_sensitive(self, normalized: str) -> bool:
        lowered = normalized.lower()
        parts = lowered.split("/")
        for raw_pattern in self.settings.sensitive_patterns:
            pattern = raw_pattern.lower().replace("\\", "/")
            if "/" in pattern:
                if fnmatch(lowered, pattern) or lowered.endswith(f"/{pattern}"):
                    return True
            elif any(fnmatch(part, pattern) for part in parts):
                return True
        return False

    @staticmethod
    def _is_test_path(normalized: str) -> bool:
        parts = Path(normalized).parts
        return bool(parts) and parts[0].lower() == "tests"

    @staticmethod
    def _contains_symlink(root: Path, relative_path: str) -> bool:
        current = root
        for part in Path(relative_path).parts:
            current = current / part
            if current.is_symlink():
                return True
        return False

    @staticmethod
    def _allow(reason: str, path: str | None = None) -> GuardrailResult:
        return GuardrailResult(
            decision=PolicyDecision.ALLOW,
            reason=reason,
            normalized_path=path,
        )

    @staticmethod
    def _require_approval(reasons: tuple[str, ...], path: str) -> GuardrailResult:
        return GuardrailResult(
            decision=PolicyDecision.REQUIRE_APPROVAL,
            reason=reasons[0],
            reasons=reasons,
            normalized_path=path,
        )

    @staticmethod
    def _deny(reason: str, path: str | None = None) -> GuardrailResult:
        return GuardrailResult(
            decision=PolicyDecision.DENY,
            reason=reason,
            normalized_path=path,
        )
