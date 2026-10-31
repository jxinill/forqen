"""The Assistant page: a chat with Forqen about the business's own records.

The conversation sits in a comfortable reading column with the question box pinned to the bottom. With an empty
conversation the page offers suggested questions. Each answer shows a small label saying how it was written, the answer
itself, the supporting figures behind "Show the numbers", and thumbs up or down. Questions asked from the Home card or
another page arrive here through PENDING and are answered on this page. The assistant's logic is unchanged: this module
only displays it. Each question is recorded in the question log (names hidden; forqen/assistant/question_log.py), and a
one-time notice tells each user so.
"""

from __future__ import annotations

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
from ..state import page_link, switch_to

PENDING = "fq_pending_prompt"  # a question asked elsewhere (Home, Financial insights), answered on this page
INBOX = "fq_doc_inbox"  # an attached document, reviewed on Documents & Imports
CHIPS = {
    AnswerMode.TEMPLATE: ("Verified answer", "success"),
    AnswerMode.OFFLINE: ("Verified figures", "neutral"),
    AnswerMode.AI: ("AI written · checked against your records", "primary"),
    AnswerMode.AI_GENERAL: ("General explanation · no business data used", "neutral"),
    AnswerMode.AI_ERROR: ("Verified figures, AI unavailable", "warning"),
    AnswerMode.AI_REJECTED: ("Verified figures, the AI answer could not be checked", "danger"),
}
BASIS = {"verified": "From your records", "provided": "Stated by you", "estimate": "Estimate"}

logger = logging.getLogger(__name__)


def notice_text(days: int) -> str:
    return (f"Your questions are saved so the business can see which ones the assistant answers well. Customer, supplier "
            f"and staff names are hidden before saving, and task and reminder text and the answers themselves are not "
            f"saved. Only the business Owner can see the saved questions, and they are deleted after {days} days.")  # fmt: skip


def chat_key(ctx: BusinessContext) -> str:
    return f"fq_chat_{ctx.business.id}"


def ask(question: str) -> None:
    """Open the Assistant page and answer `question` there."""
    st.session_state[PENDING] = question
    switch_to("assistant")


def attach(files: list[Any]) -> None:
    """An attached file goes to document review, as before."""
    st.session_state[INBOX] = [(f.name, f.getvalue()) for f in files[:1]]
    if len(files) > 1:
        st.toast("Forqen reviews one document at a time. The first file was opened.")
    switch_to("finance-import")


def chip(answer: AssistantAnswer) -> str:
    label, tone = CHIPS[answer.mode]
    return f'<span class="fq-chip {tone}">{escape(label)}</span>'


def render_answer(answer: AssistantAnswer, services: AppServices, shared_names: bool) -> None:
    st.html(chip(answer))
    st.markdown(safe_markdown(neutral_answer_text(answer.text, answer.error)))  # a rejected AI answer: the verified figures
    for result in answer.results:
        if result.link:
            url_path, label, params = result.link
            page_link(url_path, label, ":material/arrow_forward:", dict(params))
    if answer.results:
        with st.expander("Show the numbers", icon=":material/table_chart:"):
            for result in answer.results:
                st.markdown(f"**{md(result.title)}**" + (f" · {md(result.period)}" if result.period else ""))
                if result.error:
                    st.error(md(result.error), icon=":material/error:")
                if result.facts:
                    st.dataframe(pd.DataFrame([{"Figure": f.label, "Value": f.value, "Basis": BASIS[f.kind]} for f in result.facts]),
                                 hide_index=True, width="stretch")  # fmt: skip
                if result.rows:
                    st.dataframe(pd.DataFrame(list(result.rows)), hide_index=True, width="stretch")
                for item in result.missing:
                    st.caption(f"Missing: {md(item)}")
                notes = [f"Source: {md(result.source)}" if result.source else "", f"How it is worked out: {result.calculation}"
                         if result.calculation else ""]  # fmt: skip
                if any(notes):
                    st.caption("  \n".join(n for n in notes if n))
    if answer.mode is AnswerMode.AI_REJECTED and answer.rejected_text:
        with st.expander("Rejected AI answer (not verified, not used)", icon=":material/block:"):
            st.caption(f"Rejected because these figures could not be matched to your records: {md(', '.join(answer.unverified))}. "
                       "Shown here only so the problem can be checked; do not rely on it.")  # fmt: skip
            st.code(answer.rejected_text, language=None, wrap_lines=True)
    if (answer.is_ai_written or answer.mode is AnswerMode.AI_REJECTED) and services.ai.external:
        st.caption("Sent to our AI provider: your question and summarised figures"
                   + ("" if shared_names else " (names hidden)") + ". Individual transactions were not sent.")


def _answer(services: AppServices, ctx: BusinessContext, chat: list[dict[str, Any]], question: str) -> None:
    question = question.strip()[:2000]
    share_names = ctx.business.share_names
    history = [ChatMessage(m["role"], m["text"] if m["role"] == "user" else m["answer"].text) for m in chat]
    chat.append({"role": "user", "text": question})
    selected = st.session_state.get("fq_home_period")  # Home's reporting period, when the question names none
    default_period = getattr(selected, "value", selected) or None
    started = time.monotonic()
    with st.spinner("Reading your verified records…"):  # disappears with the answer (a status box would stay)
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
    st.toast("Thanks, your feedback was saved.", icon=":material/check_circle:")


def feedback_row(services: AppServices, ctx: BusinessContext, message: dict[str, Any]) -> None:
    """Thumbs up or down under an answer; thumbs down offers quick reasons. Saved with the question log entry."""
    log_id = message.get("log_id")
    if log_id is None:
        return
    chosen = message.get("feedback")
    row = st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"fq-feedback-{log_id}")
    if row.button("", icon=":material/thumb_up:", key=f"fq_fb_up_{log_id}", help="Helpful",
                  type="primary" if chosen == "up" else "secondary"):  # fmt: skip
        _save_feedback(services, ctx, message, "up")
        st.rerun()
    if row.button("", icon=":material/thumb_down:", key=f"fq_fb_down_{log_id}", help="Not helpful",
                  type="primary" if chosen == "down" else "secondary"):  # fmt: skip
        _save_feedback(services, ctx, message, "down")
        st.rerun()
    if chosen == "down":
        st.caption("What went wrong?" if not message.get("reason") else f"Saved: {message['reason']}. You can choose another reason.")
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
        st.markdown("**Questions are saved, with names hidden**")
        st.caption(notice_text(services.questions.retention_days))
        if st.button("Got it", key="fq_log_notice_ok"):
            services.questions.dismiss_notice(principal)
            st.rerun()


def suggested_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    from .home import PROMPT_ORDER, SUGGESTED_PROMPTS, _admin_prompts, _inventory_prompts, _sales_prompts

    groups = {"sales": _sales_prompts(services, ctx), "inventory": _inventory_prompts(services, ctx), "admin": _admin_prompts(services, ctx)}
    order = PROMPT_ORDER.get(ctx.business.business_type, ("sales", "inventory", "admin"))
    return SUGGESTED_PROMPTS + tuple(p for g in order for p in groups[g])


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state("No business yet", "You are not a member of any business. Ask an owner to invite you.")
        return
    chat: list[dict[str, Any]] = st.session_state.setdefault(chat_key(ctx), [])
    with st.container(key="fq-assistant"):
        head, new = st.columns([4, 1], vertical_alignment="bottom")
        with head:
            page_header("Assistant", "Ask about your business. Answers come from your own verified records.", eyebrow="Forqen")
        log_notice(services, ctx)
        if chat and new.button("New conversation", icon=":material/add_comment:", key="fq_new_chat", width="stretch"):
            chat.clear()
            st.rerun()
        if pending := st.session_state.pop(PENDING, None):
            _answer(services, ctx, chat, str(pending))
        if not chat:
            st.markdown("**Try asking**")
            prompts = st.container(horizontal=True, wrap=True, gap="small", key="fq-assistant-prompts")
            for prompt in suggested_prompts(services, ctx):
                if prompts.button(prompt, key=f"fq_assistant_prompt_{prompt}"):
                    _answer(services, ctx, chat, prompt)
                    st.rerun()
            note = ("AI explanations are on: summarised figures are sent to our AI provider (names hidden unless the Owner "
                    "shares them)." if services.ai.available and ctx.business.ai_enabled else
                    "AI explanations are off: answers come from your verified records only, and nothing is sent to an AI "
                    "service.")  # fmt: skip
            st.caption(note)
            page_link("settings", "AI and privacy settings", ":material/tune:")
        for message in chat:
            if message["role"] == "user":
                with st.chat_message("user"):
                    st.markdown(md(message["text"]))  # the question exactly as typed
            else:
                with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                    render_answer(message["answer"], services, message.get("shared_names", False))
                    feedback_row(services, ctx, message)
    submitted = st.chat_input("Ask about your revenue, expenses, sales, stock or tasks…", accept_file=True,
                              file_type=["csv", "xlsx", "pdf"], max_chars=2000, key="fq_assistant_chat")  # fmt: skip
    if submitted is not None:
        files = list(getattr(submitted, "files", None) or [])
        if files:
            attach(files)
        text = str(getattr(submitted, "text", submitted) or "").strip()
        if text:
            _answer(services, ctx, chat, text)
            st.rerun()


__all__ = ["CHIPS", "PENDING", "ask", "attach", "chat_key", "chip", "feedback_row", "log_notice", "notice_text", "render",
           "render_answer", "suggested_prompts"]
