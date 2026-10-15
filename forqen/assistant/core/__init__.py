"""Module-agnostic assistant core. Never imports from forqen.modules — modules plug in through manifests."""

from .assistant import AnswerMode, Assistant, AssistantAnswer, offline_text, results_payload
from .contracts import Fact, Invoke, ModuleKind, ModuleManifest, ModuleStatus, Redactor, RouteRule, ToolResult, ToolSpec
from .derived import COMPARE_TOOL, DERIVED_TOOL, FigureRef, derive
from .registry import DependencyUnavailable, RegistryError, ToolRegistry, wire_name

__all__ = [
    "COMPARE_TOOL", "DERIVED_TOOL", "AnswerMode", "Assistant", "AssistantAnswer", "DependencyUnavailable", "Fact", "FigureRef",
    "Invoke", "ModuleKind", "ModuleManifest", "ModuleStatus", "Redactor", "RegistryError", "RouteRule", "ToolRegistry",
    "ToolResult", "ToolSpec", "derive", "offline_text", "results_payload", "wire_name",
]  # fmt: skip
