"""Home: the AI-first entry point.

The conversation (AI-written explanations) is visually separate from verified figures: every
assistant answer is labelled, shows a grounding check, and lists the verified data it used.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.assistant.assistant import AnswerMode, AssistantAnswer
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..design.brand import logo_img, mark_img
from ..design.components import badge, empty_state
from ..state import page_link, switch_to
from .finance.common import money

SUGGESTED_PROMPTS = (
    "Analyse my financial performance.",
    "Explain my revenue and expenses.",
    "Identify unusual transactions.",
    "Review my outstanding invoices.",
    "Calculate my advertising performance.",
    "Generate a monthly financial report.",
)
TOOLS = (
    ("finance", "Finance overview", ":material/monitoring:", "Profit, trends and money owed"),
    ("finance-transactions", "Transactions", ":material/receipt:", "Every record and its source"),
    ("finance-invoices", "Invoices", ":material/receipt_long:", "What customers owe you"),
    ("finance-metrics", "Metrics Center", ":material/calculate:", "49 business calculators"),
    ("finance-insights", "Financial insights", ":material/lightbulb:", "Rule-based observations"),
    ("finance-import", "Upload documents", ":material/upload_file:", "Statements, CSV, Excel, PDF"),
)
INBOX = "fq_doc_inbox"
PENDING = "fq_pending_prompt"


def _chat_key(ctx: BusinessContext) -> str:
    return f"fq_chat_{ctx.business.id}"


def _greeting(name: str) -> str:
    hour = datetime.now().hour
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return f"Good {part}, {name}"


def _ai_status(services: AppServices) -> str:
    ai = services.ai
    if ai.available:
        where = "sends summaries to an external service" if ai.external else "runs on this computer"
        return badge(f"AI: {ai.label}", "success", dot=True) + badge(where, "neutral")
    reason = getattr(ai, "reason", "")
    short = "AI not configured — add GEMINI_API_KEY in .env" if "GEMINI_API_KEY" in reason or not ai.model else "AI not available"
    return badge(short, "warning", dot=True) + badge("Verified figures still work", "neutral")


# ------------------------------------------------------------------ answers


def _mode_badges(answer: AssistantAnswer) -> str:
    labels = {
        AnswerMode.AI: badge(f"AI-written · {answer.provider_label}", "primary", dot=True),
        AnswerMode.AI_GENERAL: badge("General explanation · no business data used", "neutral"),
        AnswerMode.OFFLINE: badge("Verified figures · no AI", "neutral"),
        AnswerMode.AI_ERROR: badge("AI unavailable · verified figures shown", "warning"),
    }
    html = labels[answer.mode]
    if answer.mode is AnswerMode.AI and answer.results:
        html += badge("Figures checked against your records", "success") if not answer.unverified else badge(
            "Some figures could not be verified", "danger")  # fmt: skip
    return f'<div class="fq-label-row">{html}</div>'


def _render_answer(answer: AssistantAnswer, services: AppServices, shared_names: bool) -> None:
    st.html(_mode_badges(answer))
    if answer.unverified:
        st.warning(
            "These figures in the answer could not be matched to your verified data, so treat them with caution: "
            + ", ".join(answer.unverified),
            icon=":material/report:",
        )
    st.markdown(answer.text)
    if answer.results:
        with st.expander(f"Verified data used ({len(answer.results)})", icon=":material/fact_check:"):
            for result in answer.results:
                st.markdown(f"**{result.title}**" + (f" · {result.period}" if result.period else ""))
                if result.source:
                    st.caption(f"Source: {result.source}")
                if result.calculation:
                    st.caption(f"Calculation: {result.calculation}")
                if result.error:
                    st.error(result.error, icon=":material/error:")
                if result.facts:
                    st.dataframe(pd.DataFrame([{"Figure": f.label, "Value": f.value,
                                                "Basis": {"verified": "From your records", "provided": "Stated by you",
                                                          "estimate": "Estimate"}[f.kind]} for f in result.facts]),
                                 hide_index=True, width="stretch")  # fmt: skip
                if result.rows:
                    st.dataframe(pd.DataFrame(list(result.rows)), hide_index=True, width="stretch")
                for item in result.missing:
                    st.caption(f"Missing: {item}")
    if answer.is_ai_written and services.ai.external:
        st.caption(
            f"Sent to {answer.provider_label}: your question and the summarised figures above"
            + ("" if shared_names else " (customer and supplier names hidden)") + ". Individual transactions were not sent."
        )


# ------------------------------------------------------------------ page sections


def _glance(services: AppServices, ctx: BusinessContext) -> None:
    if not ctx.can(Permission.FINANCE_VIEW):
        return
    state = services.finance.data_state(ctx)
    st.html('<div class="fq-section">Your business at a glance' + badge("Verified · from your records", "success") + "</div>")
    if state.is_empty:
        empty_state("No financial records yet", "Upload a bank statement or import a transactions file to get started.", glyph="₹")
        return
    overview = services.finance.overview(ctx)
    t, r = overview.totals, overview.receivables
    period = (f"{overview.date_bounds[0]:%d %b %Y} – {overview.date_bounds[1]:%d %b %Y}" if overview.date_bounds else "")
    cells = [("Revenue", t.revenue_paise), ("Expenses", t.expenses_paise),
             ("Net loss" if t.net_profit_paise < 0 else "Net profit", t.net_profit_paise),
             ("Owed by customers", r.outstanding_paise)]  # fmt: skip
    html = "".join(f'<div class="cell"><div class="k">{k}</div><div class="v{" neg" if v < 0 else ""}">{money(v)}</div></div>'
                   for k, v in cells)  # fmt: skip
    st.html(f'<div class="fq-glance">{html}</div>')
    st.caption(f"All records · {period}" + (" · includes DEMO DATA" if state.has_demo else "") +
               " · same calculations as the Finance overview")  # fmt: skip


def _tools() -> None:
    st.html('<div class="fq-section">Financial tools</div>')
    columns = st.columns(3, gap="small")
    for i, (url, title, icon, description) in enumerate(TOOLS):
        with columns[i % 3], st.container(border=True):
            page_link(url, title, icon)
            st.caption(description)


def _hero(services: AppServices, ctx: BusinessContext) -> None:
    st.html(
        f'<div class="fq-hero">{logo_img(52)}'
        f'<div class="greeting">{_greeting(ctx.principal.user.first_name)} · {ctx.business.name}</div>'
        "<h1>What would you like to understand about your business?</h1>"
        "<p>Forqen helps you understand and manage your finances. Ask a question in plain English and get answers "
        "built from your own verified records — or attach a bank statement to add it.</p>"
        f'<div class="fq-ai-status">{_ai_status(services)}</div></div>'
    )


def _handle(services: AppServices, ctx: BusinessContext, submitted: Any, share_names: bool) -> None:
    files = list(getattr(submitted, "files", None) or [])
    text = getattr(submitted, "text", submitted) if submitted is not None else None
    if files:
        st.session_state[INBOX] = [(f.name, f.getvalue()) for f in files[:1]]
        if len(files) > 1:
            st.toast("Forqen reviews one document at a time. The first file was opened.")
        switch_to("finance-import")
    if not text or not str(text).strip():
        return
    question = str(text).strip()[:2000]
    chat: list[dict[str, Any]] = st.session_state.setdefault(_chat_key(ctx), [])
    history = [ChatMessage(m["role"], m["text"] if m["role"] == "user" else m["answer"].text) for m in chat]
    chat.append({"role": "user", "text": question})
    with st.status("Reading your verified records…", expanded=False) as status:
        if services.ai.available:
            status.update(label=f"Asking {services.ai.label} to explain your verified figures…")
        answer = services.assistant.answer(ctx, question, history, share_names=share_names)
        status.update(label="Done", state="complete")
    chat.append({"role": "assistant", "answer": answer, "shared_names": share_names})
    st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        st.html(f'<div class="fq-hero">{logo_img(52)}<h1>Welcome to Forqen</h1></div>')
        empty_state("No business yet", "You are not a member of any business. Ask an owner to invite you.")
        return

    chat: list[dict[str, Any]] = st.session_state.setdefault(_chat_key(ctx), [])
    share_default = services.settings.ai.share_names
    share_names = bool(st.session_state.get("fq_share_names", share_default))
    pending = st.session_state.pop(PENDING, None)
    submitted: Any = pending

    if not chat:
        _hero(services, ctx)
        with st.container(key="fq-chat-box"):
            value = st.chat_input(
                "Ask about revenue, expenses, invoices, cash… or attach a statement",
                accept_file=True, file_type=["csv", "xlsx", "pdf"], max_chars=2000, key="fq_home_chat",
            )  # fmt: skip
        submitted = submitted or value
        prompts = st.container(horizontal=True, wrap=True, gap="small", key="fq-prompts", horizontal_alignment="center")
        for prompt in SUGGESTED_PROMPTS:
            if prompts.button(prompt, key=f"fq_prompt_{prompt}"):
                submitted = prompt
        _handle(services, ctx, submitted, share_names)
        _glance(services, ctx)
        _tools()
        return

    top = st.columns([6, 2, 2], vertical_alignment="center")
    top[0].html(f'<div style="display:flex;gap:10px;align-items:center">{mark_img(26)}'
                f'<span style="font-weight:700;font-size:1.15rem">Forqen AI</span>'
                f'<span style="color:var(--fq-muted);font-size:.85rem">· {ctx.business.name}</span></div>')  # fmt: skip
    with top[1].popover("AI settings", icon=":material/tune:"):
        st.html(_ai_status(services))
        st.toggle("Share customer and supplier names with the AI provider", value=share_names, key="fq_share_names",
                  help="Off by default: names are replaced with labels like “Customer A” before anything is sent.")  # fmt: skip
        st.caption("The assistant can read your records and suggest actions. It cannot change records or make payments.")
    if top[2].button("New conversation", icon=":material/add_comment:", width="stretch"):
        chat.clear()
        st.rerun()

    for message in chat:
        if message["role"] == "user":
            with st.chat_message("user"):
                st.markdown(message["text"])
        else:
            with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                _render_answer(message["answer"], services, message.get("shared_names", False))

    value = st.chat_input("Ask a follow-up question or attach a statement", accept_file=True,
                          file_type=["csv", "xlsx", "pdf"], max_chars=2000, key="fq_home_chat_follow")  # fmt: skip
    _handle(services, ctx, submitted or value, share_names)
