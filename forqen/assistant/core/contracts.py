"""The plugin contract between the assistant core and Forqen's modules.

A module plugs into the assistant by describing itself in a `ModuleManifest` with its read-only
`ToolSpec`s. The core (planner, deterministic router, summariser, grounding check, privacy checks)
reads everything from the registered manifests and never names a module.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from forqen.models.identity import Permission

if TYPE_CHECKING:
    from forqen.services.auth import BusinessContext

TOOL_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*\.[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


class ModuleStatus(StrEnum):
    AVAILABLE = "available"
    COMING_SOON = "coming_soon"  # registered but never offered to the planner or the router


@dataclass(frozen=True)
class Fact:
    """One figure in a tool result.

    `value` is the display text the user and the model see. `amount` is the same figure as a typed
    number (integer paise for money, Decimal for percentages and ratios, int for counts) — never a
    float. Where the figure came from is the result's `source` and `calculation`, unless `source`
    names something more specific.
    """

    label: str
    value: str
    kind: str = "verified"  # verified | provided (typed by the user) | estimate
    amount: int | Decimal | None = None
    source: str = ""

    def __post_init__(self) -> None:
        if self.amount is not None and (isinstance(self.amount, bool) or not isinstance(self.amount, int | Decimal)):
            raise TypeError(f"Fact {self.label!r}: amount must be int (paise or count) or Decimal, not {type(self.amount).__name__}")


@dataclass(frozen=True)
class ToolResult:
    tool: str
    title: str
    period: str = ""
    source: str = ""
    calculation: str = ""
    facts: tuple[Fact, ...] = ()
    rows: tuple[dict[str, Any], ...] = ()
    missing: tuple[str, ...] = ()
    error: str = ""

    def payload(self) -> dict[str, Any]:
        """Compact form sent to the model."""
        data: dict[str, Any] = {"tool": self.tool, "title": self.title}
        for key in ("period", "source", "calculation", "error"):
            if getattr(self, key):
                data[key] = getattr(self, key)
        if self.facts:
            data["facts"] = [{"label": f.label, "value": f.value, "kind": f.kind} for f in self.facts]
        if self.rows:
            data["rows"] = list(self.rows)
        if self.missing:
            data["missing"] = list(self.missing)
        return data

    def as_text(self) -> str:
        return json.dumps(self.payload(), ensure_ascii=False)


class Redactor:
    """Replaces customer and supplier names with stable neutral labels unless the user shares names.

    The core creates one per tool run; plugins call it for every name they put in a result and never
    see the user's sharing setting itself.
    """

    LABEL = re.compile(r"^[A-Z][a-z]+ [A-Z]\d*$")  # what a replacement label looks like, e.g. "Customer B"

    def __init__(self, share: bool) -> None:
        self.__share = share
        self._labels: dict[str, str] = {}

    def __call__(self, name: str, prefix: str = "Party") -> str:
        name = (name or "").strip()
        if not name:
            return "(no name recorded)"
        if self.__share:
            return name
        key = name.lower()
        if key not in self._labels:
            self._labels[key] = f"{prefix} {chr(65 + len(self._labels) % 26)}{'' if len(self._labels) < 26 else len(self._labels) // 26}"
        return self._labels[key]

    def when_redacted(self, note: str) -> str:
        """`note` if names are being replaced (to tell the reader), otherwise an empty string."""
        return "" if self.__share else note


Handler = Callable[["BusinessContext", dict[str, Any], Redactor], ToolResult]


@dataclass(frozen=True)
class ToolSpec:
    """A read-only tool a module offers to the assistant.

    `name` is namespaced by module ("sales.get_pipeline"). `parameters` is a JSON Schema object
    describing the typed arguments. The core checks `required_permission` against the business
    context before the tool is offered or run.
    """

    name: str
    description: str
    handler: Handler
    required_permission: Permission
    read_only: bool = False  # must be set to True explicitly; the registry rejects anything else
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    takes_period: bool = True  # whether the deterministic router passes the detected period

    @property
    def namespace(self) -> str:
        return self.name.split(".", 1)[0]


@dataclass(frozen=True)
class RouteRule:
    """Deterministic routing: if `pattern` matches the question, these tools (by name) are run."""

    pattern: str
    tools: tuple[str, ...]


@dataclass(frozen=True)
class ModuleManifest:
    id: str
    name: str
    description: str  # what the module covers, shown to the planner when several modules are available
    status: ModuleStatus
    tools: tuple[ToolSpec, ...]
    # Wording the core assembles into its prompts and rules.
    assistant_role: str = ""  # e.g. "sales assistant"; used when it is the only available module
    general_example: str = ""  # an example general-knowledge question for the planner prompt
    planner_rules: tuple[str, ...] = ()
    answer_rules: tuple[str, ...] = ()
    data_keywords: tuple[str, ...] = ()  # words that mean a question needs this module's data
    routes: tuple[RouteRule, ...] = ()
    default_tools: tuple[str, ...] = ()  # run when no route matches
    # Raw customer / supplier names in the business's records, for the core's fail-closed leak check.
    party_names: Callable[[BusinessContext], Iterable[str]] | None = None
    # Product or platform names in the module's own fixed wording (e.g. "Meta Ads") that the leak check
    # ignores, so a supplier called "Meta" does not block every answer that mentions the platform.
    fixed_phrases: tuple[str, ...] = ()


__all__ = ["Fact", "Handler", "ModuleManifest", "ModuleStatus", "Redactor", "RouteRule", "ToolResult", "ToolSpec"]
