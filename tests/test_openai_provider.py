from types import SimpleNamespace

import pytest

from safeloop.providers import (
    AgentContext,
    OpenAIProvider,
    ProviderError,
)


def context() -> AgentContext:
    return AgentContext(
        goal="fix",
        memories=[],
        recent_actions=[],
        latest_test=None,
        remaining_steps=4,
    )


def test_openai_provider_requests_one_json_action(fake_openai_client) -> None:
    provider = OpenAIProvider(
        client=fake_openai_client,
        model="configured-model",
    )
    payload = provider.next_action(context())
    assert payload == {"type": "read_file", "path": "src/app.py"}
    request = fake_openai_client.responses.calls[0]
    assert request["model"] == "configured-model"
    assert request["text"]["format"]["type"] == "json_schema"
    assert "sk-" not in str(request)


def test_openai_provider_rejects_non_object_json() -> None:
    client = SimpleNamespace(
        responses=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(output_text='["not", "an", "action"]')
        )
    )
    provider = OpenAIProvider(client=client, model="configured-model")
    with pytest.raises(ProviderError, match="JSON object"):
        provider.next_action(context())


def test_openai_provider_translates_sdk_errors() -> None:
    def fail(**kwargs):
        raise RuntimeError("network unavailable")

    client = SimpleNamespace(responses=SimpleNamespace(create=fail))
    provider = OpenAIProvider(client=client, model="configured-model")
    with pytest.raises(ProviderError, match="OpenAI request failed"):
        provider.next_action(context())


def test_openai_provider_requires_configured_model(fake_openai_client) -> None:
    with pytest.raises(ValueError, match="model"):
        OpenAIProvider(client=fake_openai_client, model="")
