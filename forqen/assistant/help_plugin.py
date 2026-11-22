"""The assistant's help answers (Phase 8.2): questions a brand-new business asks before it has any records, such as "How
do I import my bank statement?" and "What can ForQen do for my shop?". They are fixed guides about the app itself, so
they need no data, no AI and no figures: one read-only tool returns the guide's steps and two template answers write
them out. They belong to no business module. Hindi and Gujarati wordings reach them through the phrasing table
(core/phrasings.py).
"""

from __future__ import annotations

from typing import Any

from forqen.i18n import tr
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from .core import ModuleManifest, ModuleStatus, Redactor, ToolResult, ToolSpec
from .core.contracts import Intent, PeriodUse, TemplateInput

TOOL = "help.app_guide"
IMPORT_STEPS = ("assistant.help.import_step_open", "assistant.help.import_step_upload", "assistant.help.import_step_check",
                "assistant.help.import_step_save")  # fmt: skip
CAN_DO = ("assistant.help.can_money", "assistant.help.can_owed", "assistant.help.can_stock", "assistant.help.can_sales",
          "assistant.help.can_team", "assistant.help.can_ask")  # fmt: skip


def help_manifest() -> ModuleManifest:
    def guide(ctx: BusinessContext, args: dict[str, Any], names: Redactor) -> ToolResult:
        rows = tuple({"guide": "import", "step": tr(k)} for k in IMPORT_STEPS) + tuple({"guide": "features", "step": tr(k)} for k in CAN_DO)
        return ToolResult(TOOL, tr("assistant.help.title"), source=tr("assistant.help.source"),
                          calculation=tr("assistant.help.calculation"), rows=rows)  # fmt: skip

    def steps(inp: TemplateInput, guide_name: str) -> list[str]:
        return [r["step"] for r in inp.result(TOOL).rows if r["guide"] == guide_name]

    def import_statement(inp: TemplateInput) -> str:
        return "\n".join([tr("assistant.help.import_intro"), *(f"- {s}" for s in steps(inp, "import")), tr("assistant.help.import_outro")])

    def what_can_it_do(inp: TemplateInput) -> str:
        return "\n".join([tr("assistant.help.can_intro"), *(f"- {s}" for s in steps(inp, "features")), tr("assistant.help.can_outro")])

    spec = ToolSpec(TOOL, "A fixed guide to using ForQen itself: how to import a bank statement, and what ForQen can do for a business. "
                          "It holds no business records.", guide, Permission.BUSINESS_VIEW, read_only=True, takes_period=False)  # fmt: skip
    return ModuleManifest(
        "help", "Help", "How to use ForQen itself: importing records and what the app can do. No business records.",
        ModuleStatus.AVAILABLE, (spec,),
        intents=(
            Intent("help.import_bank_statement",
                   (r"how (?:do|can) i (?:import|upload|add) (?:my |a )?bank statements?\??",
                    r"how to (?:import|upload|add) (?:my |a )?bank statements?\??"),
                   (TOOL,), import_statement, period=PeriodUse.NONE),
            Intent("help.what_can_forqen_do",
                   (r"what can (?i:ForQen) do(?: for (?:my|our) (?:shop|business|store))?\??",
                    r"how can (?i:ForQen) help(?: (?:my|our) (?:shop|business|store))?\??"),
                   (TOOL,), what_can_it_do, period=PeriodUse.NONE),
        ),
        templates_only=True,  # a fixed guide: never offered to the AI planner or the router
        topics=((r"\b(?i:ForQen)\b|\bbank statements?\b|\bwhat can you do\b", 3),),  # about the app itself, never about the records
    )  # fmt: skip


__all__ = ["help_manifest"]
