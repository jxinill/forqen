"""The assistant's view of alerts (forqen/services/alerts.py): one read-only tool for the active alerts and two template
answers ("What needs my attention?", "Anything urgent?"). It belongs to no business module: alerts come from every
module the user may view, filtered by the AlertCenter.

Names in an alert (customers, suppliers, counterparties) go through the shared redactor. Admin alerts are private
(task and reminder titles are the user's own words): only their counts reach a result, never their titles.
"""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, in_language, tr

from typing import Any

from forqen.models.identity import Permission
from forqen.services.alerts import Alert, AlertCenter, Severity
from forqen.services.auth import BusinessContext

from .core import Fact, ModuleManifest, ModuleStatus, Redactor, ToolResult, ToolSpec
from .core.contracts import Intent, PeriodUse, TemplateInput

TOOL = "alerts.get_active_alerts"


def _fact(severity: Severity) -> str:
    """A severity's name as the tool wrote it: tools work in English, whatever language the answer is in."""
    with in_language(DEFAULT_LANGUAGE):
        return severity.label

MAX_ROWS = 20
LIST = 5


def _redact(text: str, alert: Alert, names: Redactor) -> str:
    for name, prefix in sorted(alert.parties, key=lambda p: -len(p[0])):
        if name.strip():
            text = text.replace(name, names(name, prefix))
    return text


def alerts_manifest(alerts: AlertCenter) -> ModuleManifest:
    def active(ctx: BusinessContext, args: dict[str, Any], names: Redactor) -> ToolResult:
        view = alerts.view(ctx)
        counts = {s: sum(a.severity is s for a in view.active) for s in Severity}
        rows = tuple({"severity": a.severity.label, "area": a.module, "alert": _redact(a.title, a, names),
                      "figures": "" if a.private else _redact("; ".join(f"{k}: {v}" for k, v in a.figures), a, names),
                      "where_to_act": a.link[1]} for a in view.active[:MAX_ROWS])  # fmt: skip
        facts = (Fact("Active alerts", str(len(view.active)), amount=len(view.active), unit="count"),
                 *(Fact(s.label, str(counts[s]), amount=counts[s], unit="count") for s in Severity),
                 Fact(tr("assistant.alerts_plugin.snoozed_or_dismissed"), str(view.snoozed + view.dismissed), amount=view.snoozed + view.dismissed, unit="count"))  # fmt: skip
        return ToolResult(TOOL, tr("assistant.alerts_plugin.what_needs_attention"), tr("assistant.alerts_plugin.as_of", today=alerts.today()),
                          tr("assistant.alerts_plugin.forqen_s_alert_rules_checked_against") + names.when_redacted(tr("assistant.alerts_plugin.names_replaced_with_labels")),
                          tr("assistant.alerts_plugin.fixed_rules_listed_on_the_alerts"), facts, rows)  # fmt: skip

    def needs_attention(inp: TemplateInput) -> str:
        result = inp.result(TOOL)
        total = inp.amount(TOOL, "Active alerts")
        if not total:
            return tr("assistant.alerts_plugin.nothing_needs_your_attention_none_of", when=inp.when)
        parts = [f"{inp.value(TOOL, _fact(s))} {s.label.lower()}" for s in Severity if inp.amount(TOOL, _fact(s))]
        lines = [tr("assistant.alerts_plugin.thing_your_attention_the_most_pressing", when=inp.when, TOOL=inp.value(TOOL, "Active alerts"), value='s need' if total != 1 else ' needs', parts=', '.join(parts))]  # fmt: skip
        shown = {_fact(s): s.label for s in Severity}
        lines += [f"- {shown[r['severity']]}: {r['alert']}" + (f" ({r['figures']})" if r["figures"] else "") for r in result.rows[:LIST]]
        if total > LIST:
            lines.append(tr("assistant.alerts_plugin.the_alerts_page_lists_the_rest"))
        return "\n".join(lines)

    def urgent(inp: TemplateInput) -> str:
        rows = [r for r in inp.result(TOOL).rows if r["severity"] == _fact(Severity.URGENT)]
        if not inp.amount(TOOL, _fact(Severity.URGENT)):
            others = inp.amount(TOOL, "Active alerts")
            return (tr("assistant.alerts_plugin.nothing_is_urgent", when=inp.when) + (tr("assistant.alerts_plugin.other_alert_on_the_alerts_page", TOOL=inp.value(TOOL, "Active alerts"), value='s are' if others != 1 else ' is') if others else ""))  # fmt: skip
        count = inp.amount(TOOL, _fact(Severity.URGENT))
        lines = [tr("assistant.alerts_plugin.thing_urgent", when=inp.when, TOOL=inp.value(TOOL, _fact(Severity.URGENT)), value='s are' if count != 1 else ' is')]
        lines += [f"- {r['alert']}" + (f" ({r['figures']})" if r["figures"] else "") for r in rows[:LIST]]
        return "\n".join(lines)

    spec = ToolSpec(TOOL, "The active alerts: what needs attention now (cash shortfall, overdue customers and bills, low stock, lapsed customers, overdue tasks), by severity, with the figures behind each. Snoozed and dismissed alerts are left out.", active, Permission.BUSINESS_VIEW, read_only=True, takes_period=False)  # fmt: skip
    return ModuleManifest(
        "alerts", "Alerts", "What needs attention now, found by ForQen's fixed alert rules across the modules the user can view.",
        ModuleStatus.AVAILABLE, (spec,),
        answer_rules=("Alerts come from fixed rules; say what each one is based on and where to act, and do not add advice beyond the alert.",),
        intents=(
            Intent("alerts.needs_attention", (r"what needs (?:my|our) attention", r"what should i (?:look at|check)",
                                              r"(?:show me |any )?(?:my )?alerts", r"what needs attention"),
                   (TOOL,), needs_attention, period=PeriodUse.NONE),
            Intent("alerts.urgent", (r"(?:is there )?anything urgent", r"what is urgent", r"any urgent (?:alerts|issues|problems)"),
                   (TOOL,), urgent, period=PeriodUse.NONE),
        ),
        topics=((r"\battention\b|\burgent\b|\balerts?\b", 3),),
    )  # fmt: skip


__all__ = ["alerts_manifest"]
