"""Privacy: what ForQen does with your data today, in plain words for a small business owner.

Every statement that depends on how this copy of ForQen is set up (the AI provider, whether AI is on for this business,
whether names are shared, where data is stored) comes from `privacy_facts`, so the page cannot drift from the
configuration (tests/test_privacy_and_settings.py checks it).
"""

from __future__ import annotations

from forqen.i18n import DEFAULT_LANGUAGE, current_language, tr

from dataclasses import dataclass

import streamlit as st

from forqen.app_factory import AppServices
from forqen.config import PROJECT_ROOT
from forqen.data_control import backups_note
from forqen.services.auth import BusinessContext

from ..design.components import notice, page_header


@dataclass(frozen=True)
class PrivacyFacts:
    provider: str  # the AI service configured for this copy of ForQen, or "none"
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
    if facts.provider == tr("privacy.google_gemini"):
        return (tr("privacy.forqen_s_ai_provider_is_google"))  # fmt: skip
    return tr("privacy.forqen_s_ai_provider_is_a", provider=facts.provider)


def google_section() -> tuple[str, str]:
    """What ForQen receives from Google when someone chooses Continue with Google (the only other place Google is named)."""
    return tr("privacy.google_title"), tr("privacy.google_body")


def sections(facts: PrivacyFacts, business_name: str) -> list[tuple[str, str]]:
    """The page's text, section by section (title, markdown)."""
    if not facts.provider_configured:
        ai_now = tr("privacy.no_ai_service_is_set_up")
    elif facts.ai_on:
        ai_now = tr("privacy.ai_explanations_are_on_for", business_name=business_name)
    else:
        ai_now = tr("privacy.ai_explanations_are_off_for_no", business_name=business_name)
    names = (tr("privacy.customer_supplier_and_staff_names_are")
             if facts.names_shared else
             tr("privacy.customer_supplier_and_staff_names_are_2"))  # fmt: skip
    processor = provider_sentence(facts)
    return [
        (tr("privacy.what_forqen_stores_and_where"),
         tr("privacy.everything_you_import_or_type_transactions")),
        (tr("privacy.tally_files"), tr("privacy.import_from_tally_runs_entirely_inside")),
        (tr("privacy.bill_photos"), tr("privacy.if_you_use_add_from_photo")),
        (tr("privacy.when_anything_is_sent_to_the"), ai_now + tr("privacy.when_ai_is_on_forqen_first") + names + tr("privacy.task_and_reminder_text_is_never")),
        (tr("privacy.questions_you_ask_the_assistant"),
         tr("privacy.each_question_is_saved_in_this", question_log_days=facts.question_log_days)),
        *([(tr("privacy.who_processes_your_data"), processor)] if processor else []),
        (tr("privacy.what_else_leaves_this_computer"),
         tr("privacy.nothing_else_the_pages_fonts_and") + (tr("privacy.usage_statistics_are_switched_off") if facts.usage_stats_off else "")
         + tr("privacy.forqen_sends_no_email_and_has")),
        google_section(),
        (tr("privacy.your_control_over_your_data"),
         tr("privacy.the_owner_can_download_everything_your") + facts.backups),
        (tr("privacy.what_forqen_is_not"),
         tr("privacy.forqen_gives_you_a_management_view")),
    ]


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if current_language() != DEFAULT_LANGUAGE:
        st.info(tr("privacy.english_is_the_reference"), icon=":material/translate:")
    page_header(tr("privacy.privacy"), tr("privacy.what_forqen_does_with_your_data"), eyebrow=tr("privacy.workspace"))
    facts = privacy_facts(services, ctx)
    notice(tr("privacy.this_describes_this_copy_of_forqen"), tone="neutral")
    for title, text in sections(facts, ctx.business.name if ctx else tr("privacy.this_business")):
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.markdown(text)


__all__ = ["PrivacyFacts", "google_section", "privacy_facts", "provider_sentence", "render", "sections"]
