"""The Assistant page (Assistant.dc.html): a chat with ForQen about the business's own records.

Empty: a centred two tone heading, the big question box (Attach a file, the apricot send button), quick question chips
and topic tabs (Money, Sales, Stock, Staff and tasks) showing only questions the person may ask. Conversation: the
question, the answer card, and the follow up box pinned to the bottom. Each answer shows a small label saying how it was written, the answer
itself, the supporting figures behind "Show the numbers", and thumbs up or down. Questions asked from the Home card or
another page arrive here through PENDING and are answered on this page. The assistant's logic is unchanged: this module
only displays it. Each question is recorded in the question log (names hidden; forqen/assistant/question_log.py), and a
one-time notice tells each user so.
"""

from __future__ import annotations

from forqen.i18n.tool_words import column_name, localize
from forqen.i18n import tr

from forqen.i18n import lt

import logging
import time
from html import escape
from typing import Any

import pandas as pd
import streamlit as st

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.assistant.core import AnswerMode, AssistantAnswer
from forqen.assistant.question_log import build_entry
from forqen.errors import ForqenError
from forqen.services.question_log import FEEDBACK_REASONS
from forqen.services.auth import BusinessContext

from ..design.components import empty_state, page_header
from ..design.formatting import md, neutral_answer_text, safe_markdown
from ..state import page_link, scoped_key, switch_to

PENDING = "fq_pending_prompt"  # a question asked elsewhere (Home, Financial insights), answered on this page
INBOX = "fq_doc_inbox"  # an attached document, reviewed on Documents & Imports
CHIPS = {
    AnswerMode.TEMPLATE: (lt("assistant.verified_answer"), "success"),
    AnswerMode.OFFLINE: (lt("assistant.verified_figures"), "neutral"),
    AnswerMode.AI: (lt("assistant.ai_written_checked_against_your_records"), "primary"),
    AnswerMode.AI_GENERAL: (lt("assistant.general_explanation_no_business_data_used"), "neutral"),
    AnswerMode.AI_ERROR: (lt("assistant.verified_figures_ai_unavailable"), "warning"),
    AnswerMode.AI_REJECTED: (lt("assistant.verified_figures_the_ai_answer_could"), "danger"),
}
BASIS = {"verified": lt("assistant.from_your_records"), "provided": lt("assistant.stated_by_you"), "estimate": lt("assistant.estimate")}

logger = logging.getLogger(__name__)


def notice_text(days: int) -> str:
    return (tr("assistant.your_questions_are_saved_so_the", days=days))  # fmt: skip


def chat_key(ctx: BusinessContext) -> str:
    return scoped_key("fq_chat", ctx)  # per business, person and role: a chat never follows a switch of demo user


def ask(question: str) -> None:
    """Open the Assistant page and answer `question` there."""
    st.session_state[PENDING] = question
    switch_to("assistant")


def attach(files: list[Any]) -> None:
    """An attached file goes to document review, as before."""
    st.session_state[INBOX] = [(f.name, f.getvalue()) for f in files[:1]]
    if len(files) > 1:
        st.toast(tr("assistant.forqen_reviews_one_document_at_a"))
    switch_to("finance-import")


def chip(answer: AssistantAnswer) -> str:
    label, tone = str(CHIPS[answer.mode][0]), CHIPS[answer.mode][1]
    return f'<span class="fq-chip {tone}">{escape(label)}</span>'


def render_answer(answer: AssistantAnswer, services: AppServices, shared_names: bool) -> None:
    st.html(chip(answer))
    st.markdown(safe_markdown(neutral_answer_text(answer.text, answer.error)))  # a rejected AI answer: the verified figures
    links = [r.link for r in answer.results if r.link]
    if links:
        with st.container(horizontal=True, wrap=True, gap="small", key=f"fq-strong-btn-links-{id(answer)}"):
            for url_path, label, params in links:
                page_link(url_path, label, ":material/arrow_forward:", dict(params))
    if answer.results:
        with st.expander(tr("assistant.show_the_numbers"), icon=":material/table_chart:"):
            for result in answer.results:
                st.markdown(f"**{md(localize(result.title))}**" + (f" · {md(localize(result.period))}" if result.period else ""))
                if result.error:
                    st.error(md(result.error), icon=":material/error:")
                if result.facts:
                    st.dataframe(pd.DataFrame([{tr("assistant.figure"): localize(f.label), tr("assistant.value"): localize(f.value), tr("assistant.basis"): str(BASIS[f.kind])} for f in result.facts]),
                                 hide_index=True, width="stretch")  # fmt: skip
                if result.rows:
                    st.dataframe(pd.DataFrame([{column_name(k): localize(v) if isinstance(v, str) else v for k, v in row.items()} for row in result.rows]), hide_index=True, width="stretch")
                for item in result.missing:
                    st.caption(tr("assistant.missing", item=md(localize(item))))
                notes = [tr("assistant.source", source=md(localize(result.source))) if result.source else "", tr("assistant.how_it_is_worked_out", calculation=localize(result.calculation))
                         if result.calculation else ""]  # fmt: skip
                if any(notes):
                    st.caption("  \n".join(n for n in notes if n))
    if answer.mode is AnswerMode.AI_REJECTED and answer.rejected_text:
        with st.expander(tr("assistant.rejected_ai_answer_not_verified_not"), icon=":material/block:"):
            st.caption(tr("assistant.rejected_because_these_figures_could_not", unverified=md(', '.join(answer.unverified))))  # fmt: skip
            st.code(answer.rejected_text, language=None, wrap_lines=True)
    if (answer.is_ai_written or answer.mode is AnswerMode.AI_REJECTED) and services.ai.external:
        st.caption(tr("assistant.sent_to_our_ai_provider_your")
                   + ("" if shared_names else tr("assistant.names_hidden")) + tr("assistant.individual_transactions_were_not_sent"))
    elif answer.mode in (AnswerMode.TEMPLATE, AnswerMode.OFFLINE):
        st.caption(tr("assistant.written_from_your_records_nothing_sent"))


def _answer(services: AppServices, ctx: BusinessContext, chat: list[dict[str, Any]], question: str) -> None:
    question = question.strip()[:2000]
    share_names = ctx.business.share_names
    history = [ChatMessage(m["role"], m["text"] if m["role"] == "user" else m["answer"].text) for m in chat]
    chat.append({"role": "user", "text": question})
    selected = st.session_state.get("fq_home_period")  # Home's reporting period, when the question names none
    default_period = getattr(selected, "value", selected) or None
    started = time.monotonic()
    with st.spinner(tr("assistant.reading_your_verified_records")):  # disappears with the answer (a status box would stay)
        answer = services.assistant.answer(ctx, question, history, share_names=share_names, default_period=default_period)
    log_id = None
    try:  # the log never stands in the way of an answer
        log_id = services.questions.record(ctx, build_entry(services.assistant, ctx, answer, int((time.monotonic() - started) * 1000)))
    except Exception:  # noqa: BLE001
        logger.warning("Could not record the question in the question log.", exc_info=True)
    chat.append({"role": "assistant", "answer": answer, "shared_names": share_names, "log_id": log_id})


def _save_feedback(services: AppServices, ctx: BusinessContext, message: dict[str, Any], value: str, reason: str = "") -> None:
    try:
        services.questions.feedback(ctx, message["log_id"], value, reason)
    except ForqenError as exc:
        st.toast(exc.user_message, icon=":material/error:")
        return
    message["feedback"], message["reason"] = value, reason
    st.toast(tr("assistant.thanks_your_feedback_was_saved"), icon=":material/check_circle:")


def feedback_row(services: AppServices, ctx: BusinessContext, message: dict[str, Any]) -> None:
    """Thumbs up or down under an answer; thumbs down offers quick reasons. Saved with the question log entry."""
    log_id = message.get("log_id")
    if log_id is None:
        return
    chosen = message.get("feedback")
    row = st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"fq-feedback-{log_id}")
    row.space("stretch")
    row.html(f'<span class="fq-helpful">{escape(tr("assistant.was_this_helpful"))}</span>', width="content")
    if row.button("", icon=":material/thumb_up:", key=f"fq_fb_up_{log_id}", help=tr("assistant.helpful"),
                  type="primary" if chosen == "up" else "secondary"):  # fmt: skip
        _save_feedback(services, ctx, message, "up")
        st.rerun()
    if row.button("", icon=":material/thumb_down:", key=f"fq_fb_down_{log_id}", help=tr("assistant.not_helpful"),
                  type="primary" if chosen == "down" else "secondary"):  # fmt: skip
        _save_feedback(services, ctx, message, "down")
        st.rerun()
    if chosen == "down":
        st.caption(tr("assistant.what_went_wrong") if not message.get("reason") else tr("assistant.saved_you_can_choose_another_reason", message=message['reason']))
        reasons = st.container(horizontal=True, wrap=True, gap="small", key=f"fq-feedback-reasons-{log_id}")
        for reason in FEEDBACK_REASONS:
            if reasons.button(reason, key=f"fq_fb_reason_{log_id}_{reason}",
                              type="primary" if message.get("reason") == reason else "secondary"):  # fmt: skip
                _save_feedback(services, ctx, message, "down", reason)
                st.rerun()


def log_notice(services: AppServices, ctx: BusinessContext) -> None:
    """Shown once per user, the first time they use the Assistant page, until they dismiss it."""
    principal = ctx.principal
    if services.questions.notice_seen(principal):
        return
    with st.container(border=True, key="fq-log-notice"):
        st.markdown(tr("assistant.questions_are_saved_with_names_hidden"))
        st.caption(notice_text(services.questions.retention_days))
        if st.button(tr("assistant.got_it"), key="fq_log_notice_ok"):
            services.questions.dismiss_notice(principal)
            st.rerun()


def suggested_prompts(services: AppServices, ctx: BusinessContext) -> list[str]:
    from .home import ordered_prompts

    return ordered_prompts(services, ctx)


TOPICS = {"money": lt("assistant.topic_money"), "sales": lt("assistant.topic_sales"), "stock": lt("assistant.topic_stock"),
          "team": lt("assistant.topic_team")}  # fmt: skip
QUICK_CHIPS = 5


def _hint(prompt: str) -> str:
    """A short line under a topic card's question (blank for a question without one)."""
    for key, hint in HINTS.items():
        if tr(key) == prompt:
            return tr(hint)
    return ""


HINTS = {
    "home.analyse_my_financial_performance": "assistant.hint_performance", "home.explain_my_revenue_and_expenses": "assistant.hint_revenue_expenses",
    "home.review_my_outstanding_invoices": "assistant.hint_outstanding", "home.identify_unusual_transactions": "assistant.hint_unusual",
    "home.which_products_sold_best_last_month": "assistant.hint_best_products", "home.which_customers_stopped_buying": "assistant.hint_stopped_buying",
    "home.which_days_are_busiest": "assistant.hint_busiest_days", "home.why_are_my_sales_higher_than": "assistant.hint_sales_vs_revenue",
    "home.what_is_running_low": "assistant.hint_running_low", "home.do_i_have_dead_stock": "assistant.hint_dead_stock",
    "home.what_is_my_stock_worth": "assistant.hint_stock_worth", "home.why_did_i_make_a_loss": "assistant.hint_loss",
    "home.what_is_due_today": "assistant.hint_due_today", "home.what_tasks_are_overdue": "assistant.hint_tasks_overdue",
    "home.which_reminders_are_coming_up": "assistant.hint_reminders",
}  # fmt: skip


def _question_box(key: str, placeholder: str) -> Any:
    """The question box with Attach a file and the apricot send button."""
    return st.chat_input(placeholder, accept_file=True, file_type=["csv", "xlsx", "pdf"], max_chars=2000, key=key)


def _take(services: AppServices, ctx: BusinessContext, chat: list[dict[str, Any]], submitted: Any) -> None:
    if submitted is None:
        return
    files = list(getattr(submitted, "files", None) or [])
    if files:
        attach(files)
    text = str(getattr(submitted, "text", submitted) or "").strip()
    if text:
        _answer(services, ctx, chat, text)
        st.rerun()


def _empty_state(services: AppServices, ctx: BusinessContext, chat: list[dict[str, Any]]) -> None:
    from .home import prompts_by_topic

    st.html(f'<h1 class="fq-headline fq-assistant-headline">{escape(tr("assistant.how_can_i_help", name=ctx.principal.user.first_name))}<br>'
            f'<span class="two">{escape(tr("assistant.answers_come_from_your_records"))}</span></h1>')  # fmt: skip
    with st.container(key="fq-strong-card-question"):
        submitted = _question_box("fq_assistant_first", tr("assistant.ask_about_your_money_sales_stock_staff"))
    _take(services, ctx, chat, submitted)
    quick = st.container(horizontal=True, wrap=True, gap="small", horizontal_alignment="center", key="fq-assistant-quick")
    for prompt in suggested_prompts(services, ctx)[:QUICK_CHIPS]:
        if quick.button(prompt, key=f"fq_assistant_prompt_{prompt}"):
            _answer(services, ctx, chat, prompt)
            st.rerun()
    topics = {name: prompts for name, prompts in prompts_by_topic(services, ctx).items() if prompts}  # only what this person may ask
    if topics:
        with st.container(key="fq-assistant-topics"):
            chosen = st.segmented_control(tr("assistant.question_topics"), list(topics), default=next(iter(topics)), label_visibility="collapsed",
                                          format_func=lambda t: str(TOPICS[t]), key="fq_assistant_topic")  # fmt: skip
            cards = st.container(horizontal=True, wrap=True, gap="medium", key="fq-topic-cards")
            for prompt in topics.get(chosen or next(iter(topics)), []):
                hint = _hint(prompt)
                label = f"**{prompt}**" + (f"  \n{hint}" if hint else "")
                if cards.button(label, key=f"fq_topic_card_{prompt}"):
                    _answer(services, ctx, chat, prompt)
                    st.rerun()
    note = (tr("assistant.ai_explanations_are_on_summarised_figures") if services.ai.available and ctx.business.ai_enabled else
            tr("assistant.ai_explanations_are_off_answers_come"))  # fmt: skip
    st.caption(note)
    page_link("settings", tr("assistant.ai_and_privacy_settings"), ":material/tune:")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("assistant.no_business_yet"), tr("assistant.you_are_not_a_member_of"))
        return
    from . import appearance

    chat: list[dict[str, Any]] = st.session_state.setdefault(chat_key(ctx), [])
    with st.container(key="fq-assistant"):
        top = st.container(horizontal=True, vertical_alignment="center", gap="small", key="fq-assistant-top")
        top.html(f'<div class="fq-assistant-title"><span>{escape(tr("assistant.assistant"))}</span></div>', width="content")
        top.space("stretch")
        with top:
            appearance.switch_button(services, ctx.principal, key="fq_assistant_theme")
            if chat and st.button(tr("assistant.new_conversation"), icon=":material/add:", key="fq_new_chat"):
                chat.clear()
                st.rerun()
        log_notice(services, ctx)
        if pending := st.session_state.pop(PENDING, None):
            _answer(services, ctx, chat, str(pending))
        if not chat:
            _empty_state(services, ctx, chat)
            return
        for n, message in enumerate(chat):
            if message["role"] == "user":
                st.html(f'<div class="fq-user-bubble">{escape(message["text"])}</div>')  # the question exactly as typed
            else:
                with st.container(key=f"fq-answer-card-{n}"):
                    render_answer(message["answer"], services, message.get("shared_names", False))
                    feedback_row(services, ctx, message)
    _take(services, ctx, chat, _question_box("fq_assistant_chat", tr("assistant.ask_a_follow_up")))  # pinned to the bottom


__all__ = ["CHIPS", "PENDING", "ask", "attach", "chat_key", "chip", "feedback_row", "log_notice", "notice_text", "render",
           "render_answer", "suggested_prompts"]
