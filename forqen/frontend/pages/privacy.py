"""Privacy: what Forqen does with your data today, in plain words for a small business owner.

Every statement that depends on how this copy of Forqen is set up (the AI provider, whether AI is on for this business,
whether names are shared, where data is stored) comes from `privacy_facts`, so the page cannot drift from the
configuration (tests/test_privacy_and_settings.py checks it).
"""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from forqen.app_factory import AppServices
from forqen.config import PROJECT_ROOT
from forqen.data_control import backups_note
from forqen.services.auth import BusinessContext

from ..design.components import notice, page_header


@dataclass(frozen=True)
class PrivacyFacts:
    provider: str  # the AI service configured for this copy of Forqen, or "none"
    provider_configured: bool
    ai_on: bool  # AI explanations switched on for this business
    names_shared: bool
    database: str
    documents: str
    usage_stats_off: bool
    backups: str = ""  # what happens to deleted data in backups, with the configured rotation
    question_log_days: int = 180  # assistant questions are deleted after this many days


def _usage_stats_off() -> bool:
    config = PROJECT_ROOT / ".streamlit" / "config.toml"
    return config.is_file() and "gatherUsageStats = false" in config.read_text(encoding="utf-8")


def privacy_facts(services: AppServices, ctx: BusinessContext | None) -> PrivacyFacts:
    settings = services.settings
    return PrivacyFacts(
        provider=settings.ai.provider.label, provider_configured=services.ai.available,
        ai_on=bool(ctx and ctx.business.ai_enabled), names_shared=bool(ctx and ctx.business.share_names),
        database=str(settings.database_path), documents=str(settings.database_path.parent / "documents"),
        usage_stats_off=_usage_stats_off(), backups=backups_note(settings.backup_keep_daily, settings.backup_keep_weekly),
        question_log_days=settings.question_log_days,
    )  # fmt: skip


def provider_sentence(facts: PrivacyFacts) -> str:
    """The one sentence on the page that names the AI provider (the only place in the app that does)."""
    if not facts.provider_configured:
        return ""
    if facts.provider == "Google Gemini":
        return ("Forqen's AI provider is Google (the Gemini API), a third-party processor: on Google's free tier Google may "
                "use what is sent to improve its products and people at Google may read it, on the paid tier it does not, "
                "and Forqen will use the paid tier before it is used with real customers' data.")  # fmt: skip
    return f"Forqen's AI provider is {facts.provider}, a third-party processor."


def sections(facts: PrivacyFacts, business_name: str) -> list[tuple[str, str]]:
    """The page's text, section by section (title, markdown)."""
    if not facts.provider_configured:
        ai_now = "No AI service is set up in this copy of Forqen, so nothing is ever sent to one."
    elif facts.ai_on:
        ai_now = f"AI explanations are **on** for {business_name}."
    else:
        ai_now = f"AI explanations are **off** for {business_name}: no request is ever made to an AI service."
    names = ("Customer, supplier and staff names **are shared** with the AI service, because the Owner chose to share them."
             if facts.names_shared else
             "Customer, supplier and staff names are **hidden**: they are replaced with labels like “Customer A” before "
             "anything is sent, and Forqen checks every request for a real name before sending it.")  # fmt: skip
    processor = provider_sentence(facts)
    return [
        ("What Forqen stores, and where",
         "Everything you import or type (transactions, invoices, orders, stock, staff, tasks and reminders) is kept in one "
         "database on the computer or server running Forqen, and files you upload are kept next to it. The database is "
         "not encrypted yet. Each business's records are kept apart and only its members can see them, according to their "
         "role. Passwords are stored only as secure hashes."),
        ("Tally files", "Import from Tally runs entirely inside Forqen, and nothing in the file is sent to an AI service. The file is kept with your documents only if you confirm the import, "
         "and it is deleted with the business."),
        ("Bill photos", "If you use Add from photo while AI is on, the photo you choose is sent to the AI service to read the bill, with any customer and supplier names printed "
         "on it; Forqen tells you this before each upload. A photo's metadata, such as where it was taken, is removed first. Nothing read from it is saved until you have checked "
         "it, and the photo is kept with your documents only if you save the purchase. With AI off, no photo is ever sent."),
        ("When anything is sent to the AI", ai_now + "\n\n"
         "When AI is on, Forqen first works out the answer from your records itself. It then sends the AI service your "
         "question and the summarised, verified figures the answer needs (totals, counts, dates), never individual "
         "transactions. " + names + " **Task and reminder text is never sent**, even when names are shared. A document's "
         "content is sent only if you ask for AI help on that document and agree first, and only while AI is on.\n\n"
         "The AI cannot change anything: it can only read your records. It cannot add, edit or delete records or make "
         "payments. Every figure in its answer is checked against your records, and an answer that does not match is not "
         "shown."),
        ("Questions you ask the assistant",
         "Each question is saved in this business's records so the Owner can see which questions the assistant answers "
         "well and which it gets wrong, together with how it was answered, which records and exact dates it used, and any "
         "thumbs up or down you give. **Customer, supplier and staff names are replaced with labels like “Customer A” "
         "before a question is saved**, and if Forqen cannot check a question for names it saves a placeholder instead. "
         "Task and reminder text is never saved, and the answers themselves are not saved. **Only the business's Owner can "
         f"see the saved questions.** They are deleted automatically after {facts.question_log_days} days, they are included "
         "when the Owner exports the business's data, and they are deleted with the business. If you delete your account, "
         "your saved questions stay with the business but are no longer linked to you. Saving a question never sends "
         "anything to an AI service."),
        *([("Who processes your data", processor)] if processor else []),
        ("What else leaves this computer",
         "Nothing else. The pages, fonts and icons all come from the computer running Forqen; your browser contacts no "
         "other website while you use Forqen. " + ("Usage statistics are switched off. " if facts.usage_stats_off else "")
         + "Forqen sends no email and has no advertising or tracking."),
        ("Your control over your data",
         "The Owner can download everything (Your data → Export) as spreadsheet files, and can delete the business with all "
         "its records. Any member can leave a business, and anyone can delete their own account once no business would be "
         "left without an Owner. " + facts.backups),
        ("What Forqen is not",
         "Forqen gives you a management view of your business. It is not accounting software, it does not file or check "
         "GST, and its figures are not a substitute for your accountant's books."),
    ]


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Privacy", "What Forqen does with your data today, in plain words.", eyebrow="Workspace")
    facts = privacy_facts(services, ctx)
    notice("This describes this copy of Forqen as it is set up now. It is not a legal agreement.", tone="neutral")
    for title, text in sections(facts, ctx.business.name if ctx else "this business"):
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.markdown(text)


__all__ = ["PrivacyFacts", "privacy_facts", "provider_sentence", "render", "sections"]
