"""Settings helpers shared by the Settings screen (settings_screen.py, Phase 8.3): the person's language, the AI and
names sentences, and the Owner's view of the assistant's activity. Nothing technical (environment, database, AI service,
timeouts) is shown in Settings: that belongs in the server's configuration and logs."""

from __future__ import annotations

from forqen.i18n.tool_words import localize
from forqen.i18n import LANGUAGES, lt, set_language, tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext, Principal

from ..design.components import key_value_list, section_title
from ..state import flash

AI_SENTENCE = (lt("settings.when_on_forqen_asks_an_ai"))  # fmt: skip
NAMES_SENTENCE = (lt("settings.when_off_customer_supplier_and_staff"))  # fmt: skip


def _saved(message: str) -> None:
    flash(message)
    st.rerun()


BUSINESS_LANGUAGE = "fq_business_language"  # kept by the app shell


def _language(services: AppServices, principal: Principal) -> None:
    """A member who has not chosen follows the business's default."""
    options = ["", *LANGUAGES]
    chosen = st.selectbox(tr("settings.language"), options, index=options.index(principal.user.language if principal.user.language in options else ""), key="fq_settings_language", help=tr("settings.language_help"),
                          format_func=lambda code: str(LANGUAGES.get(code) or tr("settings.language_business_default", name=LANGUAGES.get(st.session_state.get(BUSINESS_LANGUAGE, "en"), "English"))))  # fmt: skip
    if chosen != principal.user.language:
        services.accounts.set_language(principal, chosen)
        set_language(chosen or st.session_state.get(BUSINESS_LANGUAGE, "en"))
        _saved(tr("settings.language_saved"))


PATH_LABELS = {"template": lt("settings.verified_answer"), "verified_figures": lt("settings.verified_figures_ai_off"), "ai": lt("settings.ai_written_checked"),
               "ai_rejected": lt("settings.ai_answer_rejected_verified_figures_shown"), "ai_error": lt("settings.ai_unavailable_verified_figures_shown"),
               "ai_general": lt("settings.general_explanation_no_business_data")}  # fmt: skip


def tool_name(tool: str) -> str:
    """A tool's plain name; a tool removed since the question was asked keeps readable words."""
    try:
        return tr(f"tool.{tool}")
    except KeyError:
        return tool.rsplit(".", 1)[-1].removeprefix("get_").replace("_", " ").capitalize()


def _tools_and_dates(entry) -> str:
    parts = []
    for t in entry.tools:
        dates = tr("settings.dates_span", start=t.start, end=t.end) if t.start and t.end else tr("settings.no_dates")
        parts.append(f"{tool_name(t.tool)}: {dates}" + (f" ({localize(t.period)})" if t.period else ""))
    return "; ".join(parts) or tr("settings.no_tools")


def _assistant_activity(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: how the assistant's answers went, and the questions people marked as not helpful."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    section_title(tr("settings.assistant_activity"))
    with st.container(border=True):
        summary = services.questions.summary(ctx)
        days = services.questions.retention_days
        st.caption(tr("settings.questions_asked_in_this_business_with", days=days))  # fmt: skip
        if not summary.questions:
            st.caption(tr("settings.no_questions_yet"))
            return
        key_value_list([(tr("settings.questions"), f"{summary.questions:,}"),
                        *((str(PATH_LABELS.get(p, p)), f"{n:,}") for p, n in sorted(summary.by_path.items(), key=lambda x: -x[1])),
                        (tr("settings.ai_answers_rejected_by_the_figure"), f"{summary.rejected:,}"),
                        (tr("settings.thumbs_up"), f"{summary.thumbs_up:,}"), (tr("settings.thumbs_down"), f"{summary.thumbs_down:,}")])  # fmt: skip
        if summary.down_by_reason:
            st.markdown(tr("settings.thumbs_down_by_reason"))
            key_value_list([(reason, f"{n:,}") for reason, n in sorted(summary.down_by_reason.items(), key=lambda x: -x[1])])
        down = services.questions.thumbs_down(ctx)
        if down:
            st.markdown(tr("settings.questions_marked_not_helpful"))
            st.dataframe(pd.DataFrame([{tr("settings.asked"): q.created_at[:10], tr("settings.question"): q.entry.question, tr("settings.reason"): q.feedback_reason or "—",
                                        tr("settings.answered_by"): str(PATH_LABELS.get(q.entry.answer_path, q.entry.answer_path)),
                                        tr("settings.tools_and_exact_dates"): _tools_and_dates(q.entry)} for q in down]),
                         hide_index=True, width="stretch")  # fmt: skip


__all__ = ["AI_SENTENCE", "NAMES_SENTENCE", "PATH_LABELS", "tool_name"]
