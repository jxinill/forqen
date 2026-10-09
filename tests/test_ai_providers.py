import urllib.error

import pytest

from forqen.ai import providers
from forqen.ai.providers import (
    ChatMessage,
    DisabledProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    create_ai_provider,
    http_post_json,
)
from forqen.config import AIProviderName, AISettings
from forqen.errors import AIProviderError

HELLO = [ChatMessage("user", "Hello")]


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, payload, headers, timeout):
        self.calls.append((url, payload, headers, timeout))
        return self.response


def test_default_is_disabled_and_explains_how_to_enable():
    provider = create_ai_provider(AISettings())
    assert isinstance(provider, DisabledProvider)
    assert provider.available is False
    with pytest.raises(AIProviderError, match="FORQEN_AI_PROVIDER"):
        provider.complete(HELLO)


def test_ollama_request_and_response():
    transport = FakeTransport({"message": {"role": "assistant", "content": "Namaste"}})
    settings = AISettings(AIProviderName.OLLAMA, "llama3.2", "http://localhost:11434", timeout_seconds=5)
    provider = create_ai_provider(settings, transport)

    assert isinstance(provider, OllamaProvider)
    assert provider.complete(HELLO) == "Namaste"
    url, payload, headers, timeout = transport.calls[0]
    assert url == "http://localhost:11434/api/chat"
    assert payload == {"model": "llama3.2", "messages": [{"role": "user", "content": "Hello"}], "stream": False}
    assert headers == {}
    assert timeout == 5


def test_openai_compatible_sends_bearer_key_only_when_set():
    transport = FakeTransport({"choices": [{"message": {"content": "Hi"}}]})
    with_key = AISettings(AIProviderName.OPENAI_COMPATIBLE, "m", "https://example.invalid/v1", api_key="test-key")
    without_key = AISettings(AIProviderName.OPENAI_COMPATIBLE, "m", "http://localhost:1234/v1")

    assert isinstance(create_ai_provider(with_key, transport), OpenAICompatibleProvider)
    assert create_ai_provider(with_key, transport).complete(HELLO) == "Hi"
    assert transport.calls[0][0] == "https://example.invalid/v1/chat/completions"
    assert transport.calls[0][2] == {"Authorization": "Bearer test-key"}

    create_ai_provider(without_key, transport).complete(HELLO)
    assert transport.calls[1][2] == {}


@pytest.mark.parametrize("response", [{}, {"choices": []}, {"choices": [{"text": "x"}]}])
def test_malformed_responses_raise_friendly_error(response):
    settings = AISettings(AIProviderName.OPENAI_COMPATIBLE, "m", "http://localhost:1234/v1")
    with pytest.raises(AIProviderError, match="Unexpected response"):
        create_ai_provider(settings, FakeTransport(response)).complete(HELLO)


def test_empty_messages_rejected():
    settings = AISettings(AIProviderName.OLLAMA, "m", "http://localhost:11434")
    with pytest.raises(AIProviderError):
        create_ai_provider(settings, FakeTransport({})).complete([])


def test_http_errors_do_not_leak_details(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "secret body", {}, None)

    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(AIProviderError) as excinfo:
        http_post_json("http://localhost:1/x", {}, {"Authorization": "Bearer test-key"}, 1)
    assert excinfo.value.user_message == "The AI provider returned HTTP 401."
    assert "test-key" not in str(excinfo.value)


def test_unreachable_server_raises_friendly_error(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(AIProviderError, match="Could not reach"):
        http_post_json("http://localhost:1/x", {}, {}, 1)
