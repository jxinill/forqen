"""A provider that needs no network, for tests: it replays scripted replies and records every request, images included. It cannot be
chosen by configuration, so it never runs in a real copy of ForQen."""

from __future__ import annotations

from forqen.config import AIProviderName
from forqen.errors import AIProviderError

from .providers import AIProvider, AIReply


class FakeProvider(AIProvider):
    name = AIProviderName.GEMINI
    model = "fake-model"
    external = True

    def __init__(self, replies=()) -> None:
        self.replies = list(replies)  # text, an AIReply, or an exception to raise
        self.requests: list[dict] = []
        self.images: list[tuple[bytes, str]] = []

    def chat(self, messages, *, system="", tools=(), json_mode=False) -> AIReply:
        self.requests.append({"messages": list(messages), "system": system, "tools": list(tools), "json_mode": json_mode})
        self.images += [(i.data, i.mime) for m in messages for i in m.images]
        if not self.replies:
            raise AIProviderError("The fake provider has no reply left.")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply if isinstance(reply, AIReply) else AIReply(str(reply))


__all__ = ["FakeProvider"]
