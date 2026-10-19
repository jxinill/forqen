"""Home dashboard: the AI assistant card beside verified KPI cards and charts.

Layout follows the Forqen dashboard reference: AI Assistant card (left) beside two KPI cards and a
trend chart (right), then a summary card, expense breakdown and monthly profit. Every figure comes
from the existing finance calculations for the selected period; nothing is invented. The AI
conversation is visually separate from the verified figures.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

import pandas as pd
import streamlit as st
from decimal import Decimal

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.assistant.core import AnswerMode, AssistantAnswer
from forqen.assistant.core.periods import Period, PeriodName, resolve_period
from forqen.errors import ForqenError
from forqen.models.business import BusinessType
from forqen.models.identity import Permission
from forqen.onboarding import show_checklist, steps
from forqen.models.money import format_percent, money_view
from forqen.modules.finance.calculations import TransactionFilter
from forqen.modules.finance.metrics.sources import previous_period
from forqen.services.auth import BusinessContext

from ..design.brand import logo_img
from ..design.components import badge, empty_state
from ..design.formatting import md, safe_markdown
from ..state import page_link, switch_to
from .finance.charts import expense_donut, profit_bars, trend_area_chart
from .finance.common import money

SUGGESTED_PROMPTS = (
    "Analyse my financial performance.",
    "Explain my revenue and expenses.",
    "Review my outstanding invoices.",
    "Identify unusual transactions.",
)
# Shown only when the business has sales orders and the user may view Sales.
SALES_PROMPTS = (
    "Which products sold best last month?",
    "Which customers stopped buying?",
    "Which days are busiest?",
    "Why are my sales higher than revenue received?",
)
# Shown only when the business has inventory records and the user may view Inventory; the loss question also needs
# Finance (it uses the Finance and Inventory bridge).
INVENTORY_PROMPTS = (
    "What is running low?",
    "Do I have dead stock?",
    "What is my stock worth?",
)
STOCK_LOSS_PROMPT = "Why did I make a loss last month?"
# Shown only when the business has staff, tasks or reminders and the user may view Admin.
ADMIN_PROMPTS = (
    "What is due today?",
    "What tasks are overdue?",
    "Which reminders are coming up?",
)
DUE_TODAY_ROWS = 4  # per group in the Home panel; the Tasks and Reminders pages list everything
# Which module's suggestions come first after Finance's, by business type (every group still appears).
PROMPT_ORDER = {
    BusinessType.FOOD_AND_HOSPITALITY: ("inventory", "admin", "sales"),
    BusinessType.MANUFACTURING: ("inventory", "sales", "admin"),
    BusinessType.SERVICES: ("admin", "sales", "inventory"),
}
PERIOD_CHOICES = (
    PeriodName.ALL, PeriodName.THIS_MONTH, PeriodName.LAST_MONTH, PeriodName.LAST_3_MONTHS,
    PeriodName.LAST_6_MONTHS, PeriodName.THIS_FINANCIAL_YEAR, PeriodName.LAST_FINANCIAL_YEAR,
)  # fmt: skip
INBOX = "fq_doc_inbox"
PENDING = "fq_pending_prompt"


def _icon(name: str) -> str:
    return f'<span class="msr">{name}</span>'


def _chat_key(ctx: BusinessContext) -> str:
    return f"fq_chat_{ctx.business.id}"


def _greeting() -> str:
    hour = datetime.now().hour
    return "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"


# ------------------------------------------------------------------ assistant answers (unchanged behaviour)


def _mode_badges(answer: AssistantAnswer) -> str:
    labels = {
        AnswerMode.AI: badge(f"AI-written · {answer.provider_label}", "primary", dot=True),
        AnswerMode.AI_GENERAL: badge("General explanation · no business data used", "neutral"),
        AnswerMode.OFFLINE: badge("Verified figures · no AI", "neutral"),
        AnswerMode.AI_ERROR: badge("AI unavailable · verified figures shown", "warning"),
        AnswerMode.AI_REJECTED: badge("AI answer could not be verified · verified figures shown", "danger"),
        AnswerMode.TEMPLATE: badge("Verified answer · written by Forqen from your records", "success", dot=True),
    }
    html = labels[answer.mode]
    if answer.mode is AnswerMode.AI and answer.results:
        html += badge("Figures checked against your records", "success")  # an AI answer is shown only when every figure is
    return f'<div class="fq-label-row">{html}</div>'


def _render_answer(answer: AssistantAnswer, services: AppServices, shared_names: bool) -> None:
    st.html(_mode_badges(answer))
    st.markdown(safe_markdown(answer.text))  # for a rejected AI answer this is the verified figures, never the AI's text
    if answer.results:
        with st.expander(f"Verified data used ({len(answer.results)})", icon=":material/fact_check:"):
            for result in answer.results:
                st.markdown(f"**{md(result.title)}**" + (f" · {md(result.period)}" if result.period else ""))
                if result.source:
                    st.caption(f"Source: {md(result.source)}")
                if result.calculation:
                    st.caption(f"Calculation: {result.calculation}")
                if result.error:
                    st.error(md(result.error), icon=":material/error:")
                if result.facts:
                    st.dataframe(pd.DataFrame([{"Figure": f.label, "Value": f.value,
                                                "Basis": {"verified": "From your records", "provided": "Stated by you",
                                                          "estimate": "Estimate"}[f.kind]} for f in result.facts]),
                                 hide_index=True, width="stretch")  # fmt: skip
                if result.rows:
                    st.dataframe(pd.DataFrame(list(result.rows)), hide_index=True, width="stretch")
                for item in result.missing:
                    st.caption(f"Missing: {md(item)}")
    if answer.mode is AnswerMode.AI_REJECTED and answer.rejected_text:
        with st.expander("Rejected AI answer (not verified, not used)", icon=":material/block:"):
            st.caption(f"Rejected because these figures could not be matched to your records: {md(', '.join(answer.unverified))}. "
                       "Shown here only so the problem can be checked; do not rely on it.")  # fmt: skip
            st.code(answer.rejected_text, language=None, wrap_lines=True)
    if answer.mode is AnswerMode.AI_ERROR and answer.error_detail:
        st.caption(f"Answer details: the AI provider reported {md(answer.error_detail)}")
    if answer.by_fallback_model:
        st.caption(f"Answer details: written by the fallback model {answer.model}, because the main model "
                   f"{answer.main_model} did not answer. The same checks against your records were applied.")  # fmt: skip
    if (answer.is_ai_written or answer.mode is AnswerMode.AI_REJECTED) and services.ai.external:
        sent_to = services.ai.name.label + " · " + " and ".join(answer.models_contacted or (answer.model,))
        st.caption(
            f"Sent to {sent_to}: your question and the summarised figures above"
            + ("" if shared_names else " (customer and supplier names hidden)") + ". Individual transactions were not sent."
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
    # A question with no period of its own covers the reporting period selected above (as the cards do).
    selected = st.session_state.get("fq_home_period")
    default_period = getattr(selected, "value", selected) or None
    with st.status("Reading your verified records…", expanded=False) as status:
        answer = services.assistant.answer(ctx, question, history, share_names=share_names, default_period=default_period)
        status.update(label="Done", state="complete")
    chat.append({"role": "assistant", "answer": answer, "shared_names": share_names})
    st.rerun()


# ------------------------------------------------------------------ top of page


def _go_to_search() -> None:
    query = str(st.session_state.get("fq_search_q", "")).strip()
    if query:
        st.session_state["fin_txn_search"] = query
        st.session_state["fq_search_q"] = ""
        st.session_state["fq_go_search"] = True


def _top_bar(ctx: BusinessContext) -> None:
    left, _, right = st.columns([5, 3, 3], vertical_alignment="center")
    with left, st.container(key="fq-search"):
        st.text_input("Search", key="fq_search_q", placeholder="Search transactions…", label_visibility="collapsed",
                      on_change=_go_to_search, help="Searches descriptions and customer/supplier names on the Transactions page.")  # fmt: skip
    user = ctx.principal.user
    initials = "".join(part[0] for part in user.display_name.split()[:2]).upper() or "U"
    right.html(f'<div class="fq-avatar"><span class="name">{escape(user.display_name)} · {escape(ctx.role.label)}</span>'
               f'<span class="pic">{escape(initials)}</span></div>')  # fmt: skip
    if st.session_state.pop("fq_go_search", False):
        switch_to("finance-transactions")


_SHORT_NAMES = {
    PeriodName.ALL: "All dates", PeriodName.THIS_MONTH: "This month", PeriodName.LAST_MONTH: "Last month",
    PeriodName.LAST_3_MONTHS: "Last 3 months", PeriodName.LAST_6_MONTHS: "Last 6 months",
    PeriodName.THIS_FINANCIAL_YEAR: "This FY", PeriodName.LAST_FINANCIAL_YEAR: "Last FY",
}  # fmt: skip


def _period_label(period: Period, bounds, name: PeriodName | None = None) -> str:
    start, end = period.start, period.end
    if start is None and bounds:
        start, end = bounds
    short = _SHORT_NAMES.get(name, period.label.split(",")[0]) if name else period.label.split(",")[0]
    if start and end:
        return f"{short} · {start:%d %b} – {end:%d %b %Y}"
    return short


def _greeting_row(services: AppServices, ctx: BusinessContext, bounds) -> Period:
    left, right = st.columns([2.5, 1.5], vertical_alignment="bottom")
    left.html(f'<div class="fq-hello"><h1>Hello, {escape(ctx.principal.user.first_name)}</h1>'
              f'<p>{_greeting()}! Here\'s what\'s happening with {escape(ctx.business.name.rstrip("."))}.</p></div>')  # fmt: skip
    today = services.finance.today()
    periods = {name: resolve_period(name.value, today) for name in PERIOD_CHOICES}
    choice = right.selectbox("Reporting period", list(periods), key="fq_home_period", label_visibility="collapsed",
                             format_func=lambda n: _period_label(periods[n], bounds, n))  # fmt: skip
    return periods[choice]


# ------------------------------------------------------------------ AI assistant card


def _sales_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.SALES_VIEW) or services.sales.data_state(ctx).is_empty:
        return ()
    return SALES_PROMPTS


def _inventory_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.INVENTORY_VIEW) or services.inventory.data_state(ctx).is_empty:
        return ()
    return INVENTORY_PROMPTS + ((STOCK_LOSS_PROMPT,) if ctx.can(Permission.FINANCE_VIEW) else ())


def _admin_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.ADMIN_VIEW) or services.admin.data_state(ctx).is_empty:
        return ()
    return ADMIN_PROMPTS


def _due_today_card(services: AppServices, ctx: BusinessContext) -> None:
    """Overdue and today's tasks and reminders, with their titles (shown here only, never sent anywhere)."""
    due = services.admin.due_today(ctx)
    today = services.admin.today()
    with st.container(border=True, key="fq-card-due"):
        st.html(_card_head("Due today", "task_alt", f"{today:%d %b}"))
        if due.is_empty:
            _no_data("Nothing is due today or overdue.")
        else:
            groups = (("Overdue tasks", "warning", [(t.title, f"due {t.due_date:%d %b}") for t in due.overdue_tasks]),
                      ("Tasks due today", "task_alt", [(t.title, "high priority" if t.priority.value == "high" else "") for t in due.tasks_today]),
                      ("Overdue reminders", "event_busy", [(r.title, f"due {r.due_date:%d %b}") for r in due.overdue_reminders]),
                      ("Reminders today", "event", [(r.title, r.repeat.label.lower() if r.repeat.value != "none" else "") for r in due.reminders_today]))  # fmt: skip
            html = ""
            for title, icon, items in groups:
                if not items:
                    continue
                more = f" · {len(items) - DUE_TODAY_ROWS} more" if len(items) > DUE_TODAY_ROWS else ""
                html += (f'<div class="line"><span class="k"><span class="ic">{_icon(icon)}</span><span>{escape(title)}'
                         f'<small>{len(items)} in all{escape(more)}</small></span></span></div>')  # fmt: skip
                html += "".join(f'<div class="line"><span class="k"><span>{escape(name)}<small>{escape(sub)}</small></span></span></div>'
                                for name, sub in items[:DUE_TODAY_ROWS])  # fmt: skip
            st.html(f'<div class="fq-acc">{html}</div>')
        left, right = st.columns(2)
        with left:
            page_link("admin-tasks", "Tasks", ":material/arrow_forward:")
        with right:
            page_link("admin-reminders", "Reminders", ":material/arrow_forward:")


def _getting_started(services: AppServices, ctx: BusinessContext) -> None:
    """Each item ticks itself from real records; the Owner can dismiss the list."""
    if not show_checklist(services, ctx):
        return
    items = steps(services, ctx)
    done = sum(s.done for s in items)
    with st.container(border=True, key="fq-card-start"):
        st.html(_card_head("Getting started", "checklist", f"{done} of {len(items)} done"))
        for step in items:
            mark, colour = ("check_circle", "var(--fq-success, #22c55e)") if step.done else ("radio_button_unchecked", "var(--fq-muted)")
            left, right = st.columns([5, 2], vertical_alignment="center")
            left.html(f'<div class="fq-start-step"><span class="msr" style="color:{colour}">{mark}</span> '
                      f'<b>{escape(step.title)}</b><br><small>{escape(step.hint)}</small></div>')  # fmt: skip
            if not step.done:
                with right:
                    page_link(step.page, "Open", ":material/arrow_forward:")
        bottom_left, bottom_right = st.columns([3, 1], vertical_alignment="center")
        with bottom_left:
            if services.finance.data_state(ctx).is_empty and services.sales.data_state(ctx).is_empty:
                from .sample_ui import explore_sample_button

                st.caption("Not ready to import yet? Look around a separate sample business with synthetic records.")
                explore_sample_button(services, ctx, key="fq_home_sample")
        if bottom_right.button("Dismiss", key="fq_dismiss_start", help="Hide this list for everyone in this business."):
            services.businesses.dismiss_checklist(ctx)
            st.rerun()


def _ai_card(services: AppServices, ctx: BusinessContext) -> Any:
    submitted: Any = None
    with st.container(key="fq-ai-card"):
        if services.ai.available and not ctx.business.ai_enabled:
            status = '<span class="fq-live off"><span class="msr" style="font-size:13px">power_off</span>AI off for this business</span>'
        elif services.ai.available:
            status = f'<span class="fq-live"><span class="msr" style="font-size:13px">bolt</span>{escape(services.ai.name.label.split()[-1])} · Ready</span>'
        else:
            status = '<span class="fq-live off"><span class="msr" style="font-size:13px">power_off</span>AI not configured</span>'
        st.html(
            f'<div class="fq-ai-head"><div class="fq-ai-title"><span class="ic">{_icon("auto_awesome")}</span>AI Assistant</div>{status}</div>'
            "<h2>What would you like to understand about your business?</h2>"
            '<p class="lead">Ask about revenue, expenses, invoices or cash, or attach a bank statement. Answers are built '
            "from your verified records.</p>"
        )
        prompts = st.container(horizontal=True, wrap=True, gap="small", key="fq-ai-prompts")
        groups = {"sales": _sales_prompts(services, ctx), "inventory": _inventory_prompts(services, ctx),
                  "admin": _admin_prompts(services, ctx)}  # fmt: skip
        order = PROMPT_ORDER.get(ctx.business.business_type, ("sales", "inventory", "admin"))
        for prompt in SUGGESTED_PROMPTS + tuple(p for g in order for p in groups[g]):
            if prompts.button(prompt, key=f"fq_prompt_{prompt}"):
                submitted = prompt
        value = st.chat_input("Ask anything…", accept_file=True, file_type=["csv", "xlsx", "pdf"], max_chars=2000,
                              key="fq_home_chat")  # fmt: skip
        if services.ai.available and not ctx.business.ai_enabled:
            note = "AI is off · answers come from your verified records only, and nothing is sent to an AI service"
        elif services.ai.available:
            note = "Summarised figures only are sent to the AI · names hidden" if not ctx.business.share_names else (
                "Summarised figures are sent to the AI")  # fmt: skip
        else:
            note = getattr(services.ai, "reason", "") and "Add GEMINI_API_KEY in .env for AI answers · verified figures still work"
        st.html(f'<div class="fq-ai-note">{escape(note or "Verified figures still work without AI")}</div>')
    return submitted or value


# ------------------------------------------------------------------ KPI cards and charts


def _change(current: int, previous: int | None) -> str:
    if previous is None or previous == 0:
        return ""
    pct = Decimal(current - previous) * 100 / abs(Decimal(previous))
    return f'<span class="fq-delta {"up" if pct >= 0 else "down"}">{format_percent(pct, signed=True)}</span>'


def _kpi(title: str, icon: str, value: int | None, delta_html: str, sub: str) -> str:
    shown = money(value) if value is not None else "—"
    negative = " neg" if value is not None and value < 0 else ""
    return (f'<div class="fq-kpi"><div class="head"><span class="l"><span class="ic">{_icon(icon)}</span>{escape(title)}</span>'
            f'</div><div class="row"><span class="v{negative}">{shown}</span>{delta_html}</div><div class="sub">{escape(sub)}</div></div>')  # fmt: skip


def _card_head(title: str, icon: str, right: str = "") -> str:
    return (f'<div class="fq-cardhead"><span class="l"><span class="ic">{_icon(icon)}</span>{escape(title)}</span>'
            f'<span class="r">{escape(right)}</span></div>')  # fmt: skip


def _no_data(text: str) -> None:
    st.html(f'<div class="fq-empty" style="padding:22px 16px"><p>{escape(text)}</p></div>')


def _dashboard(services: AppServices, ctx: BusinessContext, period: Period, bounds) -> dict[str, Any]:
    flt = TransactionFilter(period.start, period.end)
    overview = services.finance.overview(ctx, flt)
    previous = None
    start, end = period.start, period.end
    if start and end:
        prev_start, prev_end = previous_period(start, end)
        prev = services.finance.overview(ctx, TransactionFilter(prev_start, prev_end)).totals
        previous = prev if prev.transaction_count else None
    elif bounds:
        start, end = bounds
    return {"overview": overview, "previous": previous, "start": start, "end": end}


def _kpi_cards(data: dict[str, Any], period: Period) -> None:
    totals, previous = data["overview"].totals, data["previous"]
    has = totals.transaction_count > 0
    compare = "vs previous period of equal length" if previous else (
        "no records in the previous period to compare" if period.start else "all recorded dates")  # fmt: skip
    k1, k2 = st.columns(2, gap="small")
    with money_view((totals.revenue_paise, totals.net_profit_paise) if has else ()):  # one card group, one precision
        k1.html(_kpi("Total revenue", "payments", totals.revenue_paise if has else None,
                     _change(totals.revenue_paise, previous.revenue_paise if previous else None) if has else "",
                     compare if has else "No transactions in this period"))  # fmt: skip
        label = "Net loss" if has and totals.net_profit_paise < 0 else "Net profit"
        k2.html(_kpi(label, "account_balance_wallet", totals.net_profit_paise if has else None,
                     _change(totals.net_profit_paise, previous.net_profit_paise if previous else None) if has else "",
                     (f"margin {format_percent(totals.profit_margin_pct)} · " if totals.profit_margin_pct is not None else "") + compare
                     if has else "No transactions in this period"))  # fmt: skip


def _trend_card(data: dict[str, Any]) -> None:
    monthly = data["overview"].monthly
    with st.container(border=True, key="fq-card-trend"):
        st.html(_card_head("Revenue & expenses", "show_chart", "Monthly · verified"))
        if len(monthly) >= 1 and data["overview"].totals.transaction_count:
            st.altair_chart(trend_area_chart(monthly), width="stretch")
        else:
            _no_data("Import transactions or upload a bank statement to see your monthly trend.")


def _summary_card(services: AppServices, ctx: BusinessContext, data: dict[str, Any]) -> None:
    receivables = data["overview"].receivables
    lines = [("receipt_long", "Owed by customers", f"{receivables.open_count} open invoice(s) · as of today",
              receivables.outstanding_paise if receivables.has_invoices else "No invoices", not receivables.has_invoices,
              False)]  # fmt: skip
    if receivables.has_invoices:
        lines.append(("schedule", "Overdue", f"{receivables.overdue_count} invoice(s) past due",
                      receivables.overdue_paise, False, receivables.overdue_paise > 0))  # fmt: skip
    if data["start"] and data["end"] and data["overview"].totals.transaction_count:
        try:
            figures = services.metrics.imported_figures(ctx, data["start"], data["end"])
            cash_in, cash_out = figures.get("cash_inflows"), figures.get("cash_outflows")
            if cash_in and cash_out:
                net = int((cash_in.value - cash_out.value) * 100)
                lines.append(("swap_vert", "Net cash flow", "money in − money out · this period (not Pending)", net, False, net < 0))
        except ForqenError:
            pass
    statement = services.documents.latest_bank_balance(ctx)
    if statement is not None:
        when = f"{statement.period_end:%d %b %Y}" if statement.period_end else "latest statement"
        lines.append(("account_balance", "Bank balance", f"per statement · {when}", statement.closing_balance_paise, False,
                      statement.closing_balance_paise < 0))  # fmt: skip
    with money_view(v for *_, v, _m, _n in lines if isinstance(v, int)):  # one card, one precision
        lines = [(*line[:3], money(line[3]) if isinstance(line[3], int) else line[3], *line[4:]) for line in lines]
    html = "".join(
        f'<div class="line"><span class="k"><span class="ic">{_icon(icon)}</span><span>{escape(title)}<small>{escape(sub)}</small></span></span>'
        f'<span class="v{" muted" if muted else ""}{" neg" if negative else ""}">{escape(value)}</span></div>'
        for icon, title, sub, value, muted, negative in lines
    )  # fmt: skip
    with st.container(border=True, key="fq-card-summary"):
        st.html(_card_head("Cash & receivables", "account_balance_wallet", "Verified"))
        st.html(f'<div class="fq-acc">{html}</div>')
        page_link("finance-invoices", "Open invoices", ":material/arrow_forward:")


def _expense_card(data: dict[str, Any]) -> None:
    categories = data["overview"].categories
    with st.container(border=True, key="fq-card-expenses"):
        st.html(_card_head("Expense breakdown", "donut_large"))
        if not categories:
            _no_data("No expenses in this period.")
            return
        chart, legend = expense_donut(categories, size=128)
        row = st.container(horizontal=True, wrap=True, gap="medium", vertical_alignment="center", key="fq-donut-row")
        row.altair_chart(chart, width="content")
        row.html('<ul class="fq-legend">' + "".join(
            f'<li><span class="n"><span class="dot" style="background:{colour}"></span><span class="t">{escape(name)}</span></span>'
            f"<span>{share}</span></li>" for name, share, colour in legend) + "</ul>")  # fmt: skip


def _profit_card(data: dict[str, Any]) -> None:
    monthly = data["overview"].monthly
    with st.container(border=True, key="fq-card-profit"):
        st.html(_card_head("Monthly profit", "bar_chart"))
        if not monthly or not data["overview"].totals.transaction_count:
            _no_data("No transactions in this period.")
            return
        st.altair_chart(profit_bars(monthly), width="stretch")


# ------------------------------------------------------------------ page


def _conversation(services: AppServices, ctx: BusinessContext, chat: list[dict[str, Any]], share_names: bool) -> None:
    with st.container(border=True, key="fq-conv"):
        head, settings_col, new_col = st.columns([6, 2, 2], vertical_alignment="center")
        head.html(_card_head("Conversation with Forqen AI", "forum", "AI answers are labelled; verified data is listed under each"))
        with settings_col.popover("AI settings", icon=":material/tune:"):
            st.markdown(("AI explanations are **on**. " if ctx.business.ai_enabled else "AI explanations are **off**: nothing is "
                         "sent to an AI service. ") + ("Names are shared with the AI." if share_names else
                         "Names are replaced with labels like “Customer A”.") + " Task and reminder text is never sent.")  # fmt: skip
            st.caption("The assistant can read your records and suggest actions. It cannot change records or make payments.")
            page_link("settings", "Change in Settings", ":material/settings:")
        if new_col.button("New conversation", icon=":material/add_comment:", width="stretch"):
            chat.clear()
            st.rerun()
        for message in chat:
            if message["role"] == "user":
                with st.chat_message("user"):
                    st.markdown(md(message["text"]))  # the question exactly as typed
            else:
                with st.chat_message("assistant", avatar=":material/auto_awesome:"):
                    _render_answer(message["answer"], services, message.get("shared_names", False))


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        st.html(f'<div style="text-align:center;padding:3rem 0 1rem">{logo_img(48)}</div>')
        empty_state("No business yet", "You are not a member of any business. Ask an owner to invite you.")
        return

    chat: list[dict[str, Any]] = st.session_state.setdefault(_chat_key(ctx), [])
    share_names = ctx.business.share_names  # the Owner's choice in Settings; off by default
    pending = st.session_state.pop(PENDING, None)
    can_view = ctx.can(Permission.FINANCE_VIEW)
    bounds = services.finance.filter_options(ctx)[0] if can_view else None

    _top_bar(ctx)
    period = _greeting_row(services, ctx, bounds)
    _getting_started(services, ctx)
    data = _dashboard(services, ctx, period, bounds) if can_view else None

    left, right = st.columns([1.05, 1.35], gap="medium")
    with left:
        submitted = _ai_card(services, ctx)
    with right:
        if data:
            _kpi_cards(data, period)
        if ctx.can(Permission.ADMIN_VIEW):
            _due_today_card(services, ctx)
        if data:
            _trend_card(data)
        else:
            empty_state("Finance access needed", "Your role cannot view finance figures.")

    _handle(services, ctx, pending or submitted, share_names)
    if chat:
        _conversation(services, ctx, chat, share_names)

    if data:
        if data["overview"].state.is_empty:
            empty_state("No financial records yet", "Upload a bank statement or import a transactions file to fill this dashboard "
                        "with your own verified figures.", glyph="₹")  # fmt: skip
            page_link("finance-import", "Upload documents", ":material/upload_file:")
        c1, c2, c3 = st.columns([1.05, 0.7, 0.65], gap="medium")
        with c1:
            _summary_card(services, ctx, data)
        with c2:
            _expense_card(data)
        with c3:
            _profit_card(data)
        if data["overview"].state.has_demo:
            st.caption("Figures include DEMO DATA.")
        st.caption(f"All figures: {_period_label(period, bounds)} · same calculations as the Finance overview.")
