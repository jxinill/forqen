"""The plugin contract between the assistant core and ForQen's modules.

A module plugs into the assistant by describing itself in a `ModuleManifest` with its read-only
`ToolSpec`s. The core (planner, deterministic router, summariser, grounding check, privacy checks)
reads everything from the registered manifests and never names a module.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from forqen.models.identity import Permission

if TYPE_CHECKING:
    from forqen.services.auth import BusinessContext

TOOL_NAME = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*\.[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


UNITS = ("", "paise", "count", "percent")  # "" = not a comparable figure (text, dates, ratios shown as text)


class ModuleKind(StrEnum):
    MODULE = "module"  # owns data and calculations (one business area)
    BRIDGE = "bridge"  # combines other modules' tool results through the core's invoker; owns no data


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
    unit: str = ""  # paise | count | percent, for figures the core may compare; "" otherwise
    headline: bool = False  # the tool's main figure (compared automatically in cross-module questions)

    def __post_init__(self) -> None:
        if self.amount is not None and (isinstance(self.amount, bool) or not isinstance(self.amount, int | Decimal)):
            raise TypeError(f"Fact {self.label!r}: amount must be int (paise or count) or Decimal, not {type(self.amount).__name__}")
        if self.unit not in UNITS:
            raise ValueError(f"Fact {self.label!r}: unit must be one of {UNITS}")
        if self.unit and self.amount is None:
            raise ValueError(f"Fact {self.label!r}: a figure with a unit needs its typed amount")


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
    # Not sent to the model; used by the core to decide which figures may be compared.
    period_start: date | None = None
    period_end: date | None = None
    business_id: str = ""  # stamped by the registry with the business the tool ran for
    money_decimals: int = 0  # stamped by the registry: 2 when this output's amounts are shown with paise (one view)
    # stamped by the registry: the arguments the tool ran with (for the question log; never sent anywhere)
    arguments: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)
    # Stamped by the registry: the exact value behind every percentage and number this output shows rounded
    # (("percent" | "number", Decimal, shown text)), so the grounding check never compares with the rounded text.
    exact: tuple[tuple[str, Decimal, str], ...] = ()
    # Rows only for template answers, which run locally: free text the user wrote (task and reminder titles) that is
    # never sent to an AI provider. Not part of payload() or as_text().
    local_rows: tuple[dict[str, Any], ...] = ()
    # A page the answer can link to, as (page url path, link label, ((query parameter, value), ...)). Shown under the
    # answer as a link that keeps the session; not part of payload() or as_text(), so never sent to an AI provider.
    link: tuple[str, str, tuple[tuple[str, str], ...]] | tuple[()] = ()

    def fact(self, label: str) -> Fact | None:
        return next((f for f in self.facts if f.label == label), None)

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
        self._real: dict[str, str] = {}  # label -> the name it replaced, to put names back in what the user sees

    def __call__(self, name: str, prefix: str = "Party") -> str:
        name = (name or "").strip()
        if not name:
            return "(no name recorded)"
        if self.__share:
            return name
        key = name.lower()
        if key not in self._labels:
            self._labels[key] = f"{prefix} {chr(65 + len(self._labels) % 26)}{'' if len(self._labels) < 26 else len(self._labels) // 26}"
            self._real[self._labels[key]] = name
        return self._labels[key]

    def restore(self, text: str) -> str:
        """`text` with this request's labels replaced by the real names again: for the answer the user sees, and for
        names the AI wrote as labels in a tool's arguments (it only ever saw the labels)."""
        if self.__share or not self._real or not text:
            return text
        pattern = re.compile("|".join(rf"(?<!\w){re.escape(label)}(?!\w)" for label in sorted(self._real, key=len, reverse=True)))
        return pattern.sub(lambda m: self._real[m.group(0)], text)

    def when_redacted(self, note: str) -> str:
        """`note` if names are being replaced (to tell the reader), otherwise an empty string."""
        return "" if self.__share else note


Handler = Callable[["BusinessContext", dict[str, Any], Redactor], ToolResult]
# A bridge tool also receives `invoke(tool_name, arguments) -> ToolResult`, provided by the core.
Invoke = Callable[[str, dict[str, Any]], ToolResult]
BridgeHandler = Callable[["BusinessContext", dict[str, Any], Redactor, Invoke], ToolResult]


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
    extra_permissions: tuple[Permission, ...] = ()  # also required (e.g. a bridge needs both modules' view rights)

    @property
    def permissions(self) -> tuple[Permission, ...]:
        return (self.required_permission, *self.extra_permissions)

    @property
    def namespace(self) -> str:
        return self.name.split(".", 1)[0]


@dataclass(frozen=True)
class RouteRule:
    """Deterministic routing: if `pattern` matches the question, these tools (by name) are run."""

    pattern: str
    tools: tuple[str, ...]



class PeriodUse(StrEnum):
    """How a template intent uses a reporting period."""

    DEFAULT = "default"  # the period in the question, else the default period (Home's reporting period)
    SPECIFIC = "specific"  # as DEFAULT, but all dates cannot be used (e.g. comparisons): last complete month instead
    NONE = "none"  # as of today; a question that names a period does not match


@dataclass(frozen=True)
class TemplateInput:
    """What a template's `render` receives: the tool results (by tool name) and the opening words naming the period
    ("In September 2026", "So far this month (1 to 15 October 2026)", "As of 15 October 2026")."""

    results: dict[str, ToolResult]
    when: str
    when_english: str = ""  # the same opening in English, for a template that decides by which period it covers

    def result(self, tool: str) -> ToolResult:
        return self.results[tool]

    def value(self, tool: str, label: str) -> str | None:
        """A fact's value exactly as displayed (None when the tool did not return it)."""
        fact = self.results[tool].fact(label)
        return fact.value if fact is not None else None

    def amount(self, tool: str, label: str):
        fact = self.results[tool].fact(label)
        return fact.amount if fact is not None else None


Render = Callable[[TemplateInput], "str | None"]  # None: the template declines and the question takes the normal path


@dataclass(frozen=True)
class Intent:
    """A common question a module answers itself, without AI, from fixed tool calls ("template answer").

    `phrasings` are regular expressions that must match the WHOLE question once it is lower-cased, polite fillers
    ("please", "show me") and a period ("last month") are taken out, so any extra condition stops the match and the
    question goes to the AI instead. `render` writes plain sentences from the results, inserting only figures exactly
    as they are displayed; the core still runs the grounding check on what it writes."""

    id: str
    phrasings: tuple[str, ...]
    tools: tuple[str, ...]
    render: Render
    period: PeriodUse = PeriodUse.DEFAULT
    tool_args: dict[str, dict[str, Any]] = field(default_factory=dict)  # fixed extra arguments per tool
    explains_causes: bool = False  # its phrasings may ask "why" (it says what changed, never claims a reason)
    comparison: bool = False  # its phrasings may use comparison words ("higher than")
    # Extra period phrases this intent accepts (forqen/assistant/core/periods.py): "week" ("this week", "last week",
    # Monday to Sunday) and "month" ("in September": the most recent September that has started). Passed to the tools
    # as fixed custom dates.
    extra_periods: tuple[str, ...] = ()  # also "today"
    # Only with one of its extra periods: "what is due" alone is not "what is due today" (the phrasings leave the period out).
    extra_period_required: bool = False
    # The whole question, lower-cased, with a (?P<subject>...) group naming one thing ("who is cheapest for <product>").
    # The subject keeps its digits and dots ("1.5 sq mm"), so its tools must accept only an exact name and its render
    # must decline otherwise; the question then takes the normal path.
    subject_phrasings: tuple[str, ...] = ()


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
    # Template answers for common questions (forqen/assistant/core/templates.py).
    intents: tuple[Intent, ...] = ()
    # Phrases (regular expressions) that show a question is about this module, with a weight: 3 = clearly this
    # module ("invoice"), 1 = shared with other modules ("customers"). Used to offer the planner only the relevant
    # modules' tools, and to keep no-AI routing to the relevant modules (forqen/assistant/core/scoring.py).
    topics: tuple[tuple[str, int], ...] = ()
    # Raw customer / supplier names in the business's records, for the core's fail-closed leak check.
    party_names: Callable[[BusinessContext], Iterable[str]] | None = None
    # Free text the user wrote in this module's records (task and reminder titles and notes) that must never reach an
    # AI provider: removed from conversation history, and any request that would still contain it is withheld.
    private_texts: Callable[[BusinessContext], Iterable[str]] | None = None
    # Individual amounts as written in answers (pay, advance balances): a template answer may show them on screen, so they
    # are removed from conversation history before an AI provider sees it.
    private_amounts: Callable[[BusinessContext], Iterable[str]] | None = None
    # Tools whose results may carry only totals for the AI path: any row, or any of `private_amounts`, withholds the result.
    totals_only_tools: frozenset[str] = frozenset()
    # Product or platform names in the module's own fixed wording (e.g. "Meta Ads") that the leak check
    # ignores, so a supplier called "Meta" does not block every answer that mentions the platform.
    fixed_phrases: tuple[str, ...] = ()
    kind: ModuleKind = ModuleKind.MODULE
    # Whether the module's description and rules are in every planner and answer prompt. False (the default): only
    # when its tools are offered to the planner, and its answer rules only when its tools' results are in the answer,
    # so adding a module leaves the prompts of questions about other modules unchanged. Modules registered before this
    # rule existed keep True, so their prompts stay exactly as they were.
    in_every_prompt: bool = False
    # Answers only its own fixed questions (template intents); never offered to the AI planner or the router.
    templates_only: bool = False
    # Bridge only: the module tools its tools may invoke (through the core). Never other bridge tools.
    depends_on: tuple[str, ...] = ()


__all__ = [
    "UNITS", "BridgeHandler", "Fact", "Handler", "Intent", "Invoke", "ModuleKind", "ModuleManifest", "ModuleStatus",
    "PeriodUse", "Redactor", "Render", "RouteRule", "TemplateInput", "ToolResult", "ToolSpec",
]  # fmt: skip
