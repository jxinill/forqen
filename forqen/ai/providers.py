"""AI provider connectors.

* `none` (default) — `DisabledProvider`. No network calls, no key needed.
* `ollama` — a free model running locally via Ollama (https://ollama.com).
* `openai_compatible` — any server exposing `/chat/completions` (LM Studio, vLLM, hosted
  APIs, ...). A hosted API may charge per use; that is the operator's choice.

Uses only the standard library (urllib), so there are no extra dependencies.
Modules call `AIProvider.complete()` and never depend on a specific vendor.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from forqen.config import AIProviderName, AISettings
from forqen.errors import AIProviderError

logger = logging.getLogger(__name__)

# (url, payload, headers, timeout) -> parsed JSON response
Transport = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (URL comes from operator config)
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not include the response body or request headers: they may echo credentials.
        raise AIProviderError(f"The AI provider returned HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise AIProviderError(f"Could not reach the AI provider ({reason}).") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise AIProviderError("The AI provider returned an unreadable response.") from None


class AIProvider(ABC):
    name: AIProviderName

    @property
    def available(self) -> bool:
        return True

    @abstractmethod
    def complete(self, messages: Sequence[ChatMessage]) -> str:
        """Return the assistant's reply to `messages`."""


class DisabledProvider(AIProvider):
    name = AIProviderName.NONE

    @property
    def available(self) -> bool:
        return False

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        raise AIProviderError(
            "No AI provider is configured. Set FORQEN_AI_PROVIDER in your .env file to enable AI features."
        )


class _HTTPProvider(AIProvider):
    def __init__(self, settings: AISettings, transport: Transport = http_post_json) -> None:
        self._settings = settings
        self._transport = transport

    def _post(self, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self._settings.base_url}{path}"
        logger.info("AI request to %s (model=%s)", self.name.value, self._settings.model)
        return self._transport(url, payload, headers or {}, self._settings.timeout_seconds)

    @staticmethod
    def _messages(messages: Sequence[ChatMessage]) -> list[dict[str, str]]:
        if not messages:
            raise AIProviderError("At least one message is required.")
        return [{"role": m.role, "content": m.content} for m in messages]


class OllamaProvider(_HTTPProvider):
    name = AIProviderName.OLLAMA

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        data = self._post(
            "/api/chat",
            {"model": self._settings.model, "messages": self._messages(messages), "stream": False},
        )
        try:
            return str(data["message"]["content"])
        except (KeyError, TypeError):
            raise AIProviderError("Unexpected response format from Ollama.") from None


class OpenAICompatibleProvider(_HTTPProvider):
    name = AIProviderName.OPENAI_COMPATIBLE

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        headers = {"Authorization": f"Bearer {self._settings.api_key}"} if self._settings.api_key else {}
        data = self._post(
            "/chat/completions",
            {"model": self._settings.model, "messages": self._messages(messages)},
            headers,
        )
        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError):
            raise AIProviderError("Unexpected response format from the AI provider.") from None


def create_ai_provider(settings: AISettings, transport: Transport = http_post_json) -> AIProvider:
    if settings.provider is AIProviderName.OLLAMA:
        return OllamaProvider(settings, transport)
    if settings.provider is AIProviderName.OPENAI_COMPATIBLE:
        return OpenAICompatibleProvider(settings, transport)
    return DisabledProvider()
