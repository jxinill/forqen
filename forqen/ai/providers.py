"""AI provider connectors behind one interface.

* `none` (default)      `DisabledProvider`. No network calls, no key needed.
* `gemini`              Google Gemini through Google's official Gen AI SDK (`google-genai`).
                        Needs GEMINI_API_KEY. Usage is billed or rate-limited by Google per your plan.
* `ollama`              A model running locally via Ollama (https://ollama.com). Data stays on this computer.
* `openai_compatible`   Any server exposing `/chat/completions` (LM Studio, vLLM, hosted APIs).

Business code calls `AIProvider.chat()` / `complete()` and never depends on a specific vendor.
Tool (function) calling is supported so the model can request *read-only* Forqen tools; the
model never runs SQL or code. Errors never include API keys or raw response bodies.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class ToolSpec:
    """A function the model may ask Forqen to run. `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AIReply:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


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
        if exc.code == 429:
            raise AIProviderError("The AI provider's rate limit was reached. Wait a minute and try again.") from None
        raise AIProviderError(f"The AI provider returned HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise AIProviderError(f"Could not reach the AI provider ({reason}).") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise AIProviderError("The AI provider returned an unreadable response.") from None


class AIProvider(ABC):
    name: AIProviderName
    model: str = ""
    external: bool = True  # whether data leaves this computer

    @property
    def available(self) -> bool:
        return True

    @property
    def label(self) -> str:
        return f"{self.name.label} · {self.model}" if self.model else self.name.label

    def complete(self, messages: Sequence[ChatMessage]) -> str:
        """Return the assistant's plain-text reply to `messages`."""
        return self.chat(messages).text

    @abstractmethod
    def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        system: str = "",
        tools: Sequence[ToolSpec] = (),
        json_mode: bool = False,
    ) -> AIReply:
        """Reply with text, or with tool calls when `tools` are offered and the model wants data."""


class DisabledProvider(AIProvider):
    name = AIProviderName.NONE
    external = False

    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason or (
            "No AI provider is configured. Set FORQEN_AI_PROVIDER (or GEMINI_API_KEY) in your .env file to enable AI features."
        )

    @property
    def available(self) -> bool:
        return False

    def chat(self, messages, *, system="", tools=(), json_mode=False) -> AIReply:
        raise AIProviderError(self.reason)


def _messages(messages: Sequence[ChatMessage]) -> list[dict[str, str]]:
    if not messages:
        raise AIProviderError("At least one message is required.")
    return [{"role": m.role, "content": m.content} for m in messages]


def _openai_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
            for t in tools]  # fmt: skip


class _HTTPProvider(AIProvider):
    def __init__(self, settings: AISettings, transport: Transport = http_post_json) -> None:
        self._settings = settings
        self._transport = transport
        self.model = settings.model

    def _post(self, path: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        url = f"{self._settings.base_url}{path}"
        logger.info("AI request to %s (model=%s, tools=%d)", self.name.value, self._settings.model, len(payload.get("tools", [])))
        return self._transport(url, payload, headers or {}, self._settings.timeout_seconds)

    @staticmethod
    def _with_system(messages: Sequence[ChatMessage], system: str) -> list[dict[str, str]]:
        msgs = _messages(messages)
        return [{"role": "system", "content": system}, *msgs] if system else msgs


class OllamaProvider(_HTTPProvider):
    name = AIProviderName.OLLAMA
    external = False

    def chat(self, messages, *, system="", tools=(), json_mode=False) -> AIReply:
        payload: dict[str, Any] = {"model": self._settings.model, "messages": self._with_system(messages, system), "stream": False}
        if tools:
            payload["tools"] = _openai_tools(tools)
        if json_mode:
            payload["format"] = "json"
        data = self._post("/api/chat", payload)
        try:
            message = data["message"]
            calls = tuple(
                ToolCall(c["function"]["name"], dict(c["function"].get("arguments") or {})) for c in message.get("tool_calls") or []
            )
            return AIReply(str(message.get("content") or ""), calls)
        except (KeyError, TypeError, AttributeError):
            raise AIProviderError("Unexpected response format from Ollama.") from None


class OpenAICompatibleProvider(_HTTPProvider):
    name = AIProviderName.OPENAI_COMPATIBLE

    @property
    def external(self) -> bool:  # type: ignore[override]
        return not self._settings.base_url.startswith(("http://localhost", "http://127.0.0.1"))

    def chat(self, messages, *, system="", tools=(), json_mode=False) -> AIReply:
        headers = {"Authorization": f"Bearer {self._settings.api_key}"} if self._settings.api_key else {}
        payload: dict[str, Any] = {"model": self._settings.model, "messages": self._with_system(messages, system)}
        if tools:
            payload["tools"] = _openai_tools(tools)
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = self._post("/chat/completions", payload, headers)
        try:
            message = data["choices"][0]["message"]
            calls = []
            for call in message.get("tool_calls") or []:
                raw = call["function"].get("arguments") or "{}"
                calls.append(ToolCall(call["function"]["name"], json.loads(raw) if isinstance(raw, str) else dict(raw)))
            return AIReply(str(message.get("content") or ""), tuple(calls))
        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
            raise AIProviderError("Unexpected response format from the AI provider.") from None


class GeminiProvider(AIProvider):
    """Google Gemini via the official `google-genai` SDK. Automatic function calling is disabled:
    Forqen decides whether and how to run each requested tool."""

    name = AIProviderName.GEMINI
    external = True

    def __init__(self, settings: AISettings, client: Any = None) -> None:
        self._settings = settings
        self._client = client
        self.model = settings.model

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                from google import genai
                from google.genai import types
            except ImportError:
                raise AIProviderError("The Google Gen AI SDK is not installed. Run: pip install -r requirements.txt") from None
            self._client = genai.Client(
                api_key=self._settings.api_key,
                http_options=types.HttpOptions(timeout=int(self._settings.timeout_seconds * 1000)),
            )
        return self._client

    def _error(self, exc: Exception) -> AIProviderError:
        code = getattr(exc, "code", None)
        if code == 429:
            return AIProviderError("Gemini's rate limit or quota was reached. Wait a minute and try again, or check your Google AI plan.")
        if code in (401, 403):
            return AIProviderError("Gemini rejected the request. Check that GEMINI_API_KEY is correct and allowed to use this model.")
        if code == 404:
            return AIProviderError(f"Gemini model “{self.model}” was not found. Set FORQEN_AI_MODEL to a model your key can use.")
        if code == 400:
            return AIProviderError("Gemini could not process this request (HTTP 400).")
        if isinstance(code, int) and code >= 500:
            return AIProviderError(f"Gemini is temporarily unavailable (HTTP {code}). Try again shortly.")
        if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
            return AIProviderError(f"Gemini did not answer within {self._settings.timeout_seconds:g} seconds. Try again.")
        return AIProviderError("Could not reach Gemini. Check your internet connection and try again.")

    def chat(self, messages, *, system="", tools=(), json_mode=False) -> AIReply:
        if not messages:
            raise AIProviderError("At least one message is required.")
        client = self._get_client()
        from google.genai import types

        system_text = "\n\n".join([system, *(m.content for m in messages if m.role == "system")]).strip()
        contents = [
            types.Content(role="model" if m.role == "assistant" else "user", parts=[types.Part.from_text(text=m.content)])
            for m in messages
            if m.role != "system"
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_text or None,
            temperature=0.2,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.parameters)
                for t in tools])] if tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True) if tools else None,
            response_mime_type="application/json" if json_mode else None,
        )  # fmt: skip
        logger.info("AI request to gemini (model=%s, tools=%d)", self.model, len(tools))
        try:
            response = client.models.generate_content(model=self.model, contents=contents, config=config)
        except AIProviderError:
            raise
        except Exception as exc:  # SDK raises errors.APIError subclasses, httpx timeouts, network errors
            logger.warning("Gemini request failed: %s", type(exc).__name__)
            raise self._error(exc) from None

        calls = tuple(ToolCall(str(fc.name), dict(fc.args or {})) for fc in (getattr(response, "function_calls", None) or []))
        text = ""
        if not calls:
            try:
                text = response.text or ""
            except Exception:  # .text raises if the candidate has no text parts
                text = ""
            if not text.strip():
                raise AIProviderError(
                    "Gemini returned an empty answer (it may have been blocked by a safety filter). Try rephrasing the question."
                )
        return AIReply(text.strip(), calls)


def create_ai_provider(settings: AISettings, transport: Transport = http_post_json) -> AIProvider:
    if settings.missing_requirement:
        provider = DisabledProvider(settings.missing_requirement)
        provider.name = settings.provider
        provider.model = settings.model
        return provider
    if settings.provider is AIProviderName.GEMINI:
        return GeminiProvider(settings)
    if settings.provider is AIProviderName.OLLAMA:
        return OllamaProvider(settings, transport)
    if settings.provider is AIProviderName.OPENAI_COMPATIBLE:
        return OpenAICompatibleProvider(settings, transport)
    return DisabledProvider()
