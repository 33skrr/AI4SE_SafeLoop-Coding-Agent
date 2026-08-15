import pytest

from safeloop.models import TestFeedback as Feedback
from safeloop.providers import AgentContext, MockLLM, ProviderError


def test_mock_llm_replays_actions_and_records_context() -> None:
    provider = MockLLM([{"type": "read_file", "path": "src/app.py"}])
    context = AgentContext(
        goal="inspect",
        memories=[],
        recent_actions=[],
        latest_test=None,
        remaining_steps=8,
    )
    assert provider.next_action(context) == {
        "type": "read_file",
        "path": "src/app.py",
    }
    assert provider.contexts == [context]


def test_context_enforces_memory_and_action_caps() -> None:
    context = AgentContext(
        goal="fix",
        memories=[str(index) for index in range(8)],
        recent_actions=[{"step": index} for index in range(9)],
        latest_test=None,
        remaining_steps=3,
    )
    assert context.memories == ("0", "1", "2", "3", "4")
    assert [item["step"] for item in context.recent_actions] == [3, 4, 5, 6, 7, 8]


def test_context_carries_authoritative_test_feedback() -> None:
    feedback = Feedback(
        passed=False,
        exit_code=1,
        failed_count=1,
        failure_summary="test_add failed",
    )
    context = AgentContext(
        goal="fix",
        memories=[],
        recent_actions=[],
        latest_test=feedback,
        remaining_steps=2,
    )
    assert context.latest_test is feedback


def test_mock_payloads_are_isolated_from_caller_mutation() -> None:
    payload = {"type": "read_file", "path": "src/app.py"}
    provider = MockLLM([payload])
    payload["path"] = "changed.py"
    result = provider.next_action(
        AgentContext(
            goal="inspect",
            memories=[],
            recent_actions=[],
            latest_test=None,
            remaining_steps=1,
        )
    )
    assert result["path"] == "src/app.py"


def test_mock_queue_exhaustion_is_a_provider_error() -> None:
    provider = MockLLM([])
    with pytest.raises(ProviderError, match="queue exhausted"):
        provider.next_action(
            AgentContext(
                goal="inspect",
                memories=[],
                recent_actions=[],
                latest_test=None,
                remaining_steps=1,
            )
        )
