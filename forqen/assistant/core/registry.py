"""The tool registry: the only way the assistant core learns about modules and their tools.

Checks made here, centrally, so no plugin can skip them:
- every tool is namespaced by its module, unique, and explicitly read-only;
- modules that are coming soon are never offered or run;
- a tool is offered to the planner, routed to and run only if the business context's role has the
  tool's permission (and every tool receives that same business context, so data stays tenant-scoped);
- each run gets a fresh name redactor created here; plugins never see the sharing setting.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import Any

from forqen.ai.providers import ToolSpec as ProviderTool
from forqen.errors import ForqenError, PermissionDeniedError
from forqen.models.money import Exact, exact_values, no_view, one_view
from forqen.services.auth import BusinessContext
from forqen.services.read_cache import read_cache

from .contracts import TOOL_NAME, ModuleKind, ModuleManifest, ModuleStatus, Redactor, ToolResult, ToolSpec
from .periods import financial_year_wording, with_financial_year

logger = logging.getLogger(__name__)

WIRE_SEPARATOR = "__"


def wire_name(name: str) -> str:
    """The name sent to AI providers for a namespaced tool: "sales.get_pipeline" → "sales__get_pipeline".

    Providers such as OpenAI-compatible APIs do not accept dots in function names. Tool names never
    contain a double underscore (see TOOL_NAME), so the mapping is reversible; `ToolRegistry.resolve`
    is the reverse.
    """
    return name.replace(".", WIRE_SEPARATOR, 1)


class RegistryError(ValueError):
    """A module manifest breaks the plugin contract."""


class DependencyUnavailable(Exception):
    """A bridge asked for a tool it cannot use here (missing, not declared, another bridge, or not permitted)."""


# Arguments that choose dates. A tool that does not declare one of them would ignore it and report another period
# (all dates, today, the last complete month) as if it were the one asked for, so the call is refused instead.
PERIOD_ARGUMENTS = ("period", "period_a", "period_b", "start_date", "end_date", "compare_start_date", "compare_end_date", "as_of")


def undeclared_period_arguments(tool: ToolSpec, arguments: dict[str, Any] | None) -> str:
    """A clear refusal when the call passes a date argument the tool does not take, else ''."""
    declared = set((tool.parameters or {}).get("properties", {}))
    for key in PERIOD_ARGUMENTS:
        if key in (arguments or {}) and key not in declared:
            takes = [k for k in PERIOD_ARGUMENTS if k in declared]
            how = f"it takes {', '.join(takes)}" if takes else "it does not take a period"
            return (f"{tool.name} cannot use {key}={arguments[key]!r}: {how}. It was not run, so no figures for another "
                    "period are shown in its place.")
    return ""


class ToolRegistry:
    def __init__(self, shared_party_names: Callable[[BusinessContext], Iterable[str]] | None = None) -> None:
        # Names in the business's shared records (customers, suppliers) that no module may own. The leak check
        # always includes them, whatever modules the user can use: more names only ever withholds more.
        self._shared_party_names = shared_party_names
        self._modules: list[ModuleManifest] = []
        self._tools: dict[str, tuple[ModuleManifest, ToolSpec]] = {}
        self._wire: dict[str, str] = {}

    # ------------------------------------------------------------------ registration

    def register(self, manifest: ModuleManifest) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9]*", manifest.id):
            raise RegistryError(f"Module id {manifest.id!r} must be lower-case letters and digits.")
        if manifest.id == "core":
            raise RegistryError("The module id 'core' is reserved for the assistant core's own tools.")
        if any(m.id == manifest.id for m in self._modules):
            raise RegistryError(f"Module {manifest.id!r} is already registered.")
        names = [t.name for t in manifest.tools]
        for tool in manifest.tools:
            if not TOOL_NAME.fullmatch(tool.name) or tool.namespace != manifest.id:
                raise RegistryError(f"Tool {tool.name!r} must be named '{manifest.id}.<snake_case_name>'.")
            if tool.read_only is not True:
                raise RegistryError(f"Tool {tool.name!r} is not marked read-only. Assistant tools may only read data.")
            if tool.name in self._tools or names.count(tool.name) > 1:
                raise RegistryError(f"Tool {tool.name!r} is registered twice.")
            if not callable(tool.handler):
                raise RegistryError(f"Tool {tool.name!r} has no handler.")
        known = set(names)
        for rule in manifest.routes:
            unknown = set(rule.tools) - known
            if unknown:
                raise RegistryError(f"Route {rule.pattern!r} in {manifest.id!r} names tools it does not define: {sorted(unknown)}")
        if set(manifest.default_tools) - known:
            raise RegistryError(f"Default tools of {manifest.id!r} must be its own tools.")
        self._check_bridge_rules(manifest)
        self._modules.append(manifest)
        for tool in manifest.tools:
            self._tools[tool.name] = (manifest, tool)
            self._wire[wire_name(tool.name)] = tool.name

    def _check_bridge_rules(self, manifest: ModuleManifest) -> None:
        """Bridges may depend only on regular module tools (no chains); modules declare no dependencies."""
        if manifest.kind is ModuleKind.MODULE:
            if manifest.depends_on:
                raise RegistryError(f"Module {manifest.id!r} cannot declare depends_on; only bridges invoke other tools.")
            return
        if not manifest.depends_on:
            raise RegistryError(f"Bridge {manifest.id!r} must declare the module tools it depends on.")
        for dep in manifest.depends_on:
            if not TOOL_NAME.fullmatch(dep) or dep.split(".", 1)[0] == manifest.id:
                raise RegistryError(f"Bridge {manifest.id!r}: dependency {dep!r} must be another module's tool.")
            owner = self._tools.get(dep)
            if owner is not None and owner[0].kind is ModuleKind.BRIDGE:
                raise RegistryError(f"Bridge {manifest.id!r} cannot depend on {dep!r}: bridge tools may not call other bridges.")
            if any(m.kind is ModuleKind.BRIDGE and m.id == dep.split(".", 1)[0] for m in self._modules):
                raise RegistryError(f"Bridge {manifest.id!r} cannot depend on {dep!r}: bridge tools may not call other bridges.")
        for other in self._modules:
            if other.kind is ModuleKind.BRIDGE and any(d.split(".", 1)[0] == manifest.id for d in other.depends_on):
                raise RegistryError(f"Bridge {other.id!r} already depends on {manifest.id!r}; bridges may not call other bridges.")

    # ------------------------------------------------------------------ queries

    def modules(self, *, templates_only_too: bool = False) -> list[ModuleManifest]:
        """Available modules, in registration order. Coming-soon modules are skipped, and so are modules that only
        answer their own fixed questions, unless `templates_only_too` (template matching asks for them)."""
        return [m for m in self._modules if m.status is ModuleStatus.AVAILABLE and (templates_only_too or not m.templates_only)]

    def tools_for(self, ctx: BusinessContext) -> list[ToolSpec]:
        """Tools this business context may use: available modules only, filtered by the role's permissions."""
        return [t for m in self.modules() for t in m.tools if all(ctx.can(p) for p in t.permissions)]

    def provider_tools(self, ctx: BusinessContext) -> list[ProviderTool]:
        # Period descriptions follow the business's financial year start (identical text for April).
        return [ProviderTool(wire_name(t.name), financial_year_wording(t.description), with_financial_year(t.parameters))
                for t in self.tools_for(ctx)]  # fmt: skip

    def resolve(self, name: str) -> ToolSpec | None:
        """The available tool for an internal ("module.tool") or wire ("module__tool") name, else None."""
        entry = self._tools.get(self._wire.get(name, name))
        if entry is None or entry[0].status is not ModuleStatus.AVAILABLE:
            return None
        return entry[1]

    def is_permitted(self, ctx: BusinessContext, name: str) -> bool:
        tool = self.resolve(name)
        return tool is not None and all(ctx.can(p) for p in tool.permissions)

    # ------------------------------------------------------------------ running

    def run(self, ctx: BusinessContext, name: str, arguments: dict[str, Any] | None, *, share_names: bool = False,
            redactor: Redactor | None = None, money_minimum: int = 0) -> ToolResult:  # fmt: skip
        """Run one tool for this business. Pass the answer's shared `redactor` so every tool in one answer gives the
        same customer the same label; without one, a fresh redactor is created from `share_names`.

        The output is one money view (forqen.models.money): every amount in it is shown at one precision, with paise
        if any has paise (or if `money_minimum` is 2). Tools are read-only, so the handler may run twice to decide."""
        tool = self.resolve(name)
        if tool is None:
            return ToolResult(name, "Unknown tool", error=f"ForQen has no tool called {name}.")
        names = redactor if redactor is not None else Redactor(share_names)
        manifest = self._tools[tool.name][0]
        if refusal := undeclared_period_arguments(tool, arguments):
            return ToolResult(tool.name, tool.name, error=refusal, business_id=ctx.business.id)
        try:
            for permission in tool.permissions:
                ctx.require(permission)
            if manifest.kind is ModuleKind.BRIDGE:
                build = lambda: tool.handler(ctx, dict(arguments or {}), names, self._invoker(ctx, manifest, names))  # noqa: E731
            else:
                build = lambda: tool.handler(ctx, dict(arguments or {}), names)  # noqa: E731
            with read_cache(), exact_values() as exact:  # both build passes read the records once
                result, decimals = one_view(build, minimum=money_minimum)
        except ForqenError as exc:
            return ToolResult(tool.name, tool.name, error=exc.user_message, business_id=ctx.business.id)
        return replace(result, tool=tool.name, business_id=ctx.business.id, money_decimals=decimals,
                       exact=shown_exact_values(result, exact), arguments=dict(arguments or {}))  # fmt: skip

    def _invoker(self, ctx: BusinessContext, bridge: ModuleManifest, names: Redactor):
        """What a bridge gets instead of direct access: runs a declared module tool for the same business, with the
        same permission checks and the same per-answer redactor. Raises DependencyUnavailable otherwise."""

        def invoke(name: str, arguments: dict[str, Any]) -> ToolResult:
            if name not in bridge.depends_on:
                raise DependencyUnavailable(f"{name} is not a declared dependency of {bridge.id}.")
            entry = self._tools.get(name)
            if entry is None or entry[0].status is not ModuleStatus.AVAILABLE:
                raise DependencyUnavailable(f"{name} is not available.")
            owner, tool = entry
            if owner.kind is ModuleKind.BRIDGE:
                raise DependencyUnavailable(f"{name} belongs to another bridge; bridges may not call bridges.")
            try:
                for permission in tool.permissions:  # the role now, not when the question was asked
                    ctx.require(permission)
            except PermissionDeniedError as exc:
                raise DependencyUnavailable(exc.user_message) from None
            if refusal := undeclared_period_arguments(tool, arguments):
                raise DependencyUnavailable(refusal)
            try:
                with no_view():  # the bridge reads amounts; these outputs are not part of the bridge's view
                    result = tool.handler(ctx, dict(arguments or {}), names)
            except ForqenError as exc:
                raise DependencyUnavailable(f"{name} could not run: {exc.user_message}") from None
            return replace(result, tool=tool.name, business_id=ctx.business.id)

        return invoke

    # ------------------------------------------------------------------ privacy safety net

    def leaking_tools(self, ctx: BusinessContext, results: Sequence[ToolResult]) -> list[str]:
        """Tools whose results contain a raw customer or supplier name from this business's records.

        Called before results go to an AI provider while name sharing is off. Fails closed: if the
        names cannot be read, every result is treated as leaking.
        """
        try:
            names = self._party_names(ctx)
        except Exception:  # noqa: BLE001 - fail closed on any error
            logger.warning("Could not read customer and supplier names for the privacy check; withholding data from the AI.")
            return [r.tool for r in results] or ["(privacy check)"]
        if not names:
            return []
        pattern = re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names, key=len, reverse=True)),
                             re.IGNORECASE)  # fmt: skip
        fixed = [p for m in self.modules() for p in m.fixed_phrases]
        ignore = re.compile("|".join(re.escape(p) for p in fixed), re.IGNORECASE) if fixed else None
        return [r.tool for r in results if pattern.search(_scan_text(r, ignore))]

    def _names_pattern(self, ctx: BusinessContext) -> re.Pattern[str] | None:
        names = self._party_names(ctx)
        if not names:
            return None
        names = {unicodedata.normalize("NFC", n) for n in names}
        return re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names, key=len, reverse=True)), re.IGNORECASE)

    def _fixed_phrases(self) -> re.Pattern[str] | None:
        fixed = [p for m in self.modules() for p in m.fixed_phrases]
        return re.compile("|".join(re.escape(p) for p in fixed), re.IGNORECASE) if fixed else None

    def redact_names(self, ctx: BusinessContext, text: str, names: Redactor) -> str:
        """`text` with every customer and supplier name of this business replaced by the redactor's label (the same
        label the tool results of this request use). Fixed product wording ("Meta Ads") is left alone. Raises if the
        names cannot be read; callers must then withhold the text."""
        pattern = self._names_pattern(ctx)
        if pattern is None or not text:
            return text
        text = unicodedata.normalize("NFC", text)
        fixed = self._fixed_phrases()
        pieces = fixed.split(text) if fixed else [text]
        kept = fixed.findall(text) if fixed else []
        out = []
        for i, piece in enumerate(pieces):
            out.append(pattern.sub(lambda m: names(m.group(0), "Party"), piece))
            if i < len(kept):
                out.append(kept[i])
        return "".join(out)

    def leaking_texts(self, ctx: BusinessContext, texts: Sequence[str]) -> bool:
        """Whether any of `texts` (e.g. conversation history about to be sent to an AI provider) still contains a raw
        customer or supplier name. Fails closed: True if the names cannot be read."""
        try:
            pattern = self._names_pattern(ctx)
        except Exception:  # noqa: BLE001 - fail closed on any error
            logger.warning("Could not read customer and supplier names for the privacy check; withholding data from the AI.")
            return bool(texts)
        if pattern is None:
            return False
        fixed = self._fixed_phrases()
        texts = [unicodedata.normalize("NFC", t) for t in texts]
        return any(pattern.search(fixed.sub(" ", t) if fixed else t) for t in texts)

    # ------------------------------------------------------------------ private free text (never sent to an AI provider)

    PRIVATE_PLACEHOLDER = "[private text not shared]"

    def private_texts(self, ctx: BusinessContext) -> list[str]:
        """Free text from the modules' records that must never be sent (longest first). Raises if it cannot be read;
        callers must then withhold."""
        texts: set[str] = set()
        for module in self.modules():
            if module.private_texts is None or not any(ctx.can(t.required_permission) for t in module.tools):
                continue
            for text in module.private_texts(ctx):
                for piece in [text, *str(text or "").splitlines()]:
                    piece = " ".join(str(piece or "").split())
                    if len(piece) >= 3:
                        texts.add(piece)
        return sorted(texts, key=len, reverse=True)

    def _private_pattern(self, ctx: BusinessContext) -> re.Pattern[str] | None:
        texts = self.private_texts(ctx)
        if not texts:
            return None
        return re.compile("|".join(rf"(?<!\w){re.escape(t)}(?!\w)" for t in texts), re.IGNORECASE)

    def scrub_private(self, ctx: BusinessContext, text: str) -> str:
        """`text` with every private free text replaced by a placeholder. Raises if the texts cannot be read."""
        pattern = self._private_pattern(ctx)
        text = pattern.sub(self.PRIVATE_PLACEHOLDER, text) if pattern and text else text
        amounts = self._amounts_pattern(ctx)
        return amounts.sub(self.PRIVATE_PLACEHOLDER, text) if amounts and text else text

    def _amounts_pattern(self, ctx: BusinessContext) -> re.Pattern[str] | None:
        amounts = {a for m in self.modules() if m.private_amounts is not None for a in m.private_amounts(ctx)}
        if not amounts:
            return None
        return re.compile("|".join(rf"(?<![\w,]){re.escape(a)}(?![\w,])" for a in sorted(amounts, key=len, reverse=True)))

    def private_leaks(self, ctx: BusinessContext, texts: Sequence[str]) -> bool:
        """Whether any of `texts` contains private free text. Fails closed: True if the texts cannot be read."""
        try:
            pattern = self._private_pattern(ctx)
        except Exception:  # noqa: BLE001 - fail closed on any error
            logger.warning("Could not read task and reminder texts for the privacy check; withholding data from the AI.")
            return bool(texts)
        return pattern is not None and any(pattern.search(" ".join(t.split())) for t in texts)

    def private_leaking_tools(self, ctx: BusinessContext, results: Sequence[ToolResult]) -> list[str]:
        """Results of modules that declare private texts whose payload (what the model would receive) contains one."""
        owners = {m.id for m in self.modules() if m.private_texts is not None}
        own = [r for r in results if r.tool.split(".", 1)[0] in owners]
        leaking = [r.tool for r in own if self.private_leaks(ctx, [r.as_text()])]
        return leaking + [t for t in self._totals_only_leaks(ctx, results) if t not in leaking]

    def _totals_only_leaks(self, ctx: BusinessContext, results: Sequence[ToolResult]) -> list[str]:
        """Totals-only tools whose payload has rows or an individual's amount. Fails closed if the amounts cannot be read."""
        wanted = {t for m in self.modules() for t in m.totals_only_tools}
        own = [r for r in results if r.tool in wanted]
        if not own:
            return []
        try:
            amounts = self._amounts_pattern(ctx)
        except Exception:  # noqa: BLE001 - fail closed on any error
            logger.warning("Could not read individual amounts for the privacy check; withholding data from the AI.")
            return [r.tool for r in own]
        return [r.tool for r in own if r.rows or (amounts is not None and amounts.search(_scan_text(r, None)))]

    def _party_names(self, ctx: BusinessContext) -> set[str]:
        names: set[str] = set(_scannable(self._shared_party_names(ctx))) if self._shared_party_names else set()
        for module in self.modules():
            if module.party_names is None or not any(ctx.can(t.required_permission) for t in module.tools):
                continue
            names.update(_scannable(module.party_names(ctx)))
        return names


def _scan_text(result: ToolResult, ignore: re.Pattern[str] | None) -> str:
    """Everything a result sends to the model except its fixed calculation text (formulas written in code,
    whose ordinary words such as "Owner" or "tax" would otherwise collide with party names) and the
    modules' declared fixed phrases."""
    payload = result.payload()
    payload.pop("calculation", None)
    text = json.dumps(payload, ensure_ascii=False)
    return ignore.sub(" ", text) if ignore else text


def _scannable(names: Iterable[str]) -> set[str]:
    out = set()
    for name in names:
        name = (name or "").strip()
        # Very short names would match ordinary words; names shaped like replacement labels are labels.
        if len(name) >= 3 and not Redactor.LABEL.fullmatch(name):
            out.add(name)
    return out


__all__ = ["DependencyUnavailable", "RegistryError", "ToolRegistry", "wire_name"]


def shown_exact_values(result: ToolResult, recorded: list[Exact]) -> tuple[Exact, ...]:
    """The recorded exact values whose text the output really shows (work done while building, such as a page's
    insights the tool does not show, records values too)."""
    text = result.as_text()
    shown = (e for e in recorded if re.search(r"(?<![\d.,])" + re.escape(e[2]) + r"(?![\d])", text))
    return tuple(dict.fromkeys(shown))
