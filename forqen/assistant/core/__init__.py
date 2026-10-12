"""Module-agnostic assistant core. Never imports from forqen.modules — modules plug in through manifests."""

from .assistant import AnswerMode, Assistant, AssistantAnswer, offline_text, results_payload
from .contracts import Fact, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from .registry import RegistryError, ToolRegistry, wire_name

__all__ = [
    "AnswerMode", "Assistant", "AssistantAnswer", "Fact", "ModuleManifest", "ModuleStatus", "Redactor", "RegistryError",
    "RouteRule", "ToolRegistry", "ToolResult", "ToolSpec", "offline_text", "results_payload", "wire_name",
]  # fmt: skip
