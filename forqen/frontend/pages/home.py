"""Home dashboard: the AI assistant card beside verified KPI cards and charts.

Layout follows the ForQen dashboard reference: AI Assistant card (left) beside two KPI cards and a
trend chart (right), then a summary card, expense breakdown and monthly profit. Every figure comes
from the existing finance calculations for the selected period; nothing is invented. The AI
conversation is visually separate from the verified figures.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from datetime import datetime
from html import escape
from typing import Any

import streamlit as st
from decimal import Decimal

from forqen.app_factory import AppServices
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
from ..design.components import empty_state
from ..state import page_link, switch_to
from .alerts import needs_attention_panel
from .assistant import ask, attach
from .finance.charts import expense_donut, profit_bars, trend_area_chart
from .finance.common import money
from ..design.charts import show_chart

SUGGESTED_PROMPTS = (
    lt("home.analyse_my_financial_performance"),
    lt("home.explain_my_revenue_and_expenses"),
    lt("home.review_my_outstanding_invoices"),
    lt("home.identify_unusual_transactions"),
)
# Shown only when the business has sales orders and the user may view Sales.
SALES_PROMPTS = (
    lt("home.which_products_sold_best_last_month"),
    lt("home.which_customers_stopped_buying"),
    lt("home.which_days_are_busiest"),
    lt("home.why_are_my_sales_higher_than"),
)
# Shown only when the business has inventory records and the user may view Inventory; the loss question also needs
# Finance (it uses the Finance and Inventory bridge).
INVENTORY_PROMPTS = (
    lt("home.what_is_running_low"),
    lt("home.do_i_have_dead_stock"),
    lt("home.what_is_my_stock_worth"),
)
STOCK_LOSS_PROMPT = lt("home.why_did_i_make_a_loss")
# Shown only when the business has staff, tasks or reminders and the user may view Admin.
ADMIN_PROMPTS = (
    lt("home.what_is_due_today"),
    lt("home.what_tasks_are_overdue"),
    lt("home.which_reminders_are_coming_up"),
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


def _icon(name: str) -> str:
    return f'<span class="msr">{name}</span>'


def _greeting() -> str:
    hour = datetime.now().hour
    return tr("home.good_morning") if hour < 12 else tr("home.good_afternoon") if hour < 17 else tr("home.good_evening")


# ------------------------------------------------------------------ assistant answers (unchanged behaviour)


def _send_to_assistant(submitted: Any) -> None:
    """A question asked on the Home card (typed or a suggested prompt) is answered on the Assistant page; an attached
    document goes to document review."""
    if submitted is None:
        return
    files = list(getattr(submitted, "files", None) or [])
    if files:
        attach(files)
    text = str(getattr(submitted, "text", submitted) or "").strip()
    if text:
        ask(text)


def _go_to_search() -> None:
    query = str(st.session_state.get("fq_search_q", "")).strip()
    if query:
        st.session_state["fin_txn_search"] = query
        st.session_state["fq_search_q"] = ""
        st.session_state["fq_go_search"] = True


def _top_bar(ctx: BusinessContext) -> None:
    left, _, right = st.columns([5, 3, 3], vertical_alignment="center")
    with left, st.container(key="fq-search"):
        st.text_input(tr("home.search"), key="fq_search_q", placeholder=tr("home.search_transactions"), label_visibility="collapsed",
                      on_change=_go_to_search, help=tr("home.searches_descriptions_and_customer_supplier_"))  # fmt: skip
    user = ctx.principal.user
    initials = "".join(part[0] for part in user.display_name.split()[:2]).upper() or "U"
    right.html(f'<div class="fq-avatar"><span class="name">{escape(user.display_name)} · {escape(ctx.role.label)}</span>'
               f'<span class="pic">{escape(initials)}</span></div>')  # fmt: skip
    if st.session_state.pop("fq_go_search", False):
        switch_to("finance-transactions")


_SHORT_NAMES = {
    PeriodName.ALL: lt("home.all_dates"), PeriodName.THIS_MONTH: lt("home.this_month"), PeriodName.LAST_MONTH: lt("home.last_month"),
    PeriodName.LAST_3_MONTHS: lt("home.last_3_months"), PeriodName.LAST_6_MONTHS: lt("home.last_6_months"),
    PeriodName.THIS_FINANCIAL_YEAR: lt("home.this_fy"), PeriodName.LAST_FINANCIAL_YEAR: lt("home.last_fy"),
}  # fmt: skip


def _period_label(period: Period, bounds, name: PeriodName | None = None) -> str:
    start, end = period.start, period.end
    if start is None and bounds:
        start, end = bounds
    short = str(_SHORT_NAMES.get(name, period.label.split(",")[0])) if name else period.label.split(",")[0]
    if start and end:
        return f"{short} · {start:%d %b} – {end:%d %b %Y}"
    return short


def _greeting_row(services: AppServices, ctx: BusinessContext, bounds) -> Period:
    left, right = st.columns([2.5, 1.5], vertical_alignment="bottom")
    left.html(f'<div class="fq-hello"><h1>{escape(tr("home.hello", name=ctx.principal.user.first_name))}</h1>'
              f'<p>{escape(tr("home.whats_happening", greeting=_greeting(), business=ctx.business.name.rstrip(".")))}</p></div>')  # fmt: skip
    today = services.finance.today()
    periods = {name: resolve_period(name.value, today) for name in PERIOD_CHOICES}
    choice = right.selectbox(tr("home.reporting_period"), list(periods), key="fq_home_period", label_visibility="collapsed",
                             format_func=lambda n: str(_period_label(periods[n], bounds, n)))  # fmt: skip
    return periods[choice]


# ------------------------------------------------------------------ AI assistant card


def _sales_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.SALES_VIEW) or services.sales.data_state(ctx).is_empty:
        return ()
    return [str(x) for x in SALES_PROMPTS]


def _inventory_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.INVENTORY_VIEW) or services.inventory.data_state(ctx).is_empty:
        return ()
    return [str(x) for x in INVENTORY_PROMPTS] + ([str(STOCK_LOSS_PROMPT)] if ctx.can(Permission.FINANCE_VIEW) else [])


def _admin_prompts(services: AppServices, ctx: BusinessContext) -> tuple[str, ...]:
    if not ctx.can(Permission.ADMIN_VIEW) or services.admin.data_state(ctx).is_empty:
        return ()
    return [str(x) for x in ADMIN_PROMPTS]


def _due_today_card(services: AppServices, ctx: BusinessContext) -> None:
    """Overdue and today's tasks and reminders, with their titles (shown here only, never sent anywhere)."""
    due = services.admin.due_today(ctx)
    today = services.admin.today()
    with st.container(border=True, key="fq-card-due"):
        st.html(_card_head(tr("home.due_today"), "task_alt", f"{today:%d %b}"))
        if due.is_empty:
            _no_data(tr("home.nothing_is_due_today_or_overdue"))
        else:
            groups = ((tr("home.overdue_tasks"), "warning", [(t.title, tr("home.due_on", day=f"{t.due_date:%d %b}")) for t in due.overdue_tasks]),
                      (tr("home.tasks_due_today"), "task_alt", [(t.title, tr("home.high_priority") if t.priority.value == "high" else "") for t in due.tasks_today]),
                      (tr("home.overdue_reminders"), "event_busy", [(r.title, tr("home.due_on", day=f"{r.due_date:%d %b}")) for r in due.overdue_reminders]),
                      (tr("home.reminders_today"), "event", [(r.title, r.repeat.label.lower() if r.repeat.value != "none" else "") for r in due.reminders_today]))  # fmt: skip
            html = ""
            for title, icon, items in groups:
                if not items:
                    continue
                more = tr("home.more", value=len(items) - DUE_TODAY_ROWS) if len(items) > DUE_TODAY_ROWS else ""
                html += (f'<div class="line"><span class="k"><span class="ic">{_icon(icon)}</span><span>{escape(title)}'
                         f'<small>{escape(tr("home.in_all", count=len(items)))}{escape(more)}</small></span></span></div>')  # fmt: skip
                html += "".join(f'<div class="line"><span class="k"><span>{escape(name)}<small>{escape(sub)}</small></span></span></div>'
                                for name, sub in items[:DUE_TODAY_ROWS])  # fmt: skip
            st.html(f'<div class="fq-acc">{html}</div>')
        left, right = st.columns(2)
        with left:
            page_link("admin-tasks", tr("home.tasks"), ":material/arrow_forward:")
        with right:
            page_link("admin-reminders", tr("home.reminders"), ":material/arrow_forward:")


def _getting_started(services: AppServices, ctx: BusinessContext) -> None:
    """Each item ticks itself from real records; the Owner can dismiss the list."""
    if not show_checklist(services, ctx):
        return
    items = steps(services, ctx)
    done = sum(s.done for s in items)
    with st.container(border=True, key="fq-card-start"):
        st.html(_card_head(tr("home.getting_started"), "checklist", tr("home.done_of", done=done, all=len(items))))
        for step in items:
            mark, colour = ("check_circle", "var(--fq-success, #22c55e)") if step.done else ("radio_button_unchecked", "var(--fq-muted)")
            left, right = st.columns([5, 2], vertical_alignment="center")
            left.html(f'<div class="fq-start-step"><span class="msr" style="color:{colour}">{mark}</span> '
                      f'<b>{escape(step.title)}</b><br><small>{escape(step.hint)}</small></div>')  # fmt: skip
            if not step.done:
                with right:
                    page_link(step.page, tr("home.open"), ":material/arrow_forward:")
        bottom_left, bottom_right = st.columns([3, 1], vertical_alignment="center")
        with bottom_left:
            if services.finance.data_state(ctx).is_empty and services.sales.data_state(ctx).is_empty:
                from .sample_ui import explore_sample_button

                st.caption(tr("home.not_ready_to_import_yet_look"))
                explore_sample_button(services, ctx, key="fq_home_sample")
        if bottom_right.button(tr("home.dismiss"), key="fq_dismiss_start", help=tr("home.hide_this_list_for_everyone_in")):
            services.businesses.dismiss_checklist(ctx)
            st.rerun()


def _ai_card(services: AppServices, ctx: BusinessContext) -> Any:
    submitted: Any = None
    with st.container(key="fq-ai-card"):
        if services.ai.available and ctx.business.ai_enabled:
            status = '<span class="fq-live"><span class="msr" style="font-size:13px">bolt</span>' + escape(tr("home.ai_on")) + '</span>'
        else:
            status = '<span class="fq-live off"><span class="msr" style="font-size:13px">power_off</span>' + escape(tr("home.ai_off")) + '</span>'
        st.html(
            f'<div class="fq-ai-head"><div class="fq-ai-title"><span class="ic">{_icon("auto_awesome")}</span>{escape(tr("home.ai_assistant"))}</div>{status}</div>'
            f"<h2>{escape(tr('home.what_would_you_like'))}</h2>"
            f'<p class="lead">{escape(tr("home.ask_lead"))}</p>'
        )
        prompts = st.container(horizontal=True, wrap=True, gap="small", key="fq-ai-prompts")
        groups = {"sales": _sales_prompts(services, ctx), "inventory": _inventory_prompts(services, ctx),
                  "admin": _admin_prompts(services, ctx)}  # fmt: skip
        order = PROMPT_ORDER.get(ctx.business.business_type, ("sales", "inventory", "admin"))
        for prompt in [str(x) for x in SUGGESTED_PROMPTS] + [p for g in order for p in groups[g]]:
            if prompts.button(prompt, key=f"fq_prompt_{prompt}"):
                submitted = prompt
        value = st.chat_input(tr("home.ask_anything"), accept_file=True, file_type=["csv", "xlsx", "pdf"], max_chars=2000,
                              key="fq_home_chat")  # fmt: skip
        if services.ai.available and not ctx.business.ai_enabled:
            note = tr("home.ai_is_off_answers_come_from")
        elif services.ai.available:
            note = tr("home.summarised_figures_only_are_sent_to") if not ctx.business.share_names else (
                tr("home.summarised_figures_are_sent_to_the"))  # fmt: skip
        else:
            note = tr("home.ai_is_off_answers_come_from_2")
        st.html(f'<div class="fq-ai-note">{escape(note or tr("home.verified_still_work"))}</div>')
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
    compare = tr("home.vs_previous_period") if previous else (
        tr("home.no_previous_records") if period.start else tr("home.all_recorded_dates"))  # fmt: skip
    k1, k2 = st.columns(2, gap="small")
    with money_view((totals.revenue_paise, totals.net_profit_paise) if has else ()):  # one card group, one precision
        k1.html(_kpi(tr("home.total_revenue"), "payments", totals.revenue_paise if has else None,
                     _change(totals.revenue_paise, previous.revenue_paise if previous else None) if has else "",
                     compare if has else tr("home.no_transactions_in_period")))  # fmt: skip
        label = tr("home.net_loss") if has and totals.net_profit_paise < 0 else tr("home.net_profit")
        k2.html(_kpi(label, "account_balance_wallet", totals.net_profit_paise if has else None,
                     _change(totals.net_profit_paise, previous.net_profit_paise if previous else None) if has else "",
                     (tr("home.margin", pct=format_percent(totals.profit_margin_pct)) if totals.profit_margin_pct is not None else "") + compare
                     if has else tr("home.no_transactions_in_period")))  # fmt: skip


def _trend_card(data: dict[str, Any]) -> None:
    monthly = data["overview"].monthly
    with st.container(border=True, key="fq-card-trend"):
        st.html(_card_head(tr("home.revenue_expenses"), "show_chart", tr("home.monthly_verified")))
        if len(monthly) >= 1 and data["overview"].totals.transaction_count:
            show_chart(st, trend_area_chart(monthly), width="stretch")
        else:
            _no_data(tr("home.import_transactions_or_upload_a_bank"))


def _summary_card(services: AppServices, ctx: BusinessContext, data: dict[str, Any]) -> None:
    receivables = data["overview"].receivables
    lines = [("receipt_long", tr("home.owed_by_customers"), tr("home.open_invoice_s_as_of_today", open_count=receivables.open_count),
              receivables.outstanding_paise if receivables.has_invoices else tr("home.no_invoices"), not receivables.has_invoices,
              False)]  # fmt: skip
    if receivables.has_invoices:
        lines.append(("schedule", tr("home.overdue"), tr("home.invoice_s_past_due", overdue_count=receivables.overdue_count),
                      receivables.overdue_paise, False, receivables.overdue_paise > 0))  # fmt: skip
    if data["start"] and data["end"] and data["overview"].totals.transaction_count:
        try:
            figures = services.metrics.imported_figures(ctx, data["start"], data["end"])
            cash_in, cash_out = figures.get("cash_inflows"), figures.get("cash_outflows")
            if cash_in and cash_out:
                net = int((cash_in.value - cash_out.value) * 100)
                lines.append(("swap_vert", tr("home.net_cash_flow"), tr("home.money_in_money_out_this_period"), net, False, net < 0))
        except ForqenError:
            pass
    statement = services.documents.latest_bank_balance(ctx)
    if statement is not None:
        when = f"{statement.period_end:%d %b %Y}" if statement.period_end else tr("home.latest_statement")
        lines.append(("account_balance", tr("home.bank_balance"), tr("home.per_statement", when=when), statement.closing_balance_paise, False,
                      statement.closing_balance_paise < 0))  # fmt: skip
    with money_view(v for *_, v, _m, _n in lines if isinstance(v, int)):  # one card, one precision
        lines = [(*line[:3], money(line[3]) if isinstance(line[3], int) else line[3], *line[4:]) for line in lines]
    html = "".join(
        f'<div class="line"><span class="k"><span class="ic">{_icon(icon)}</span><span>{escape(title)}<small>{escape(sub)}</small></span></span>'
        f'<span class="v{" muted" if muted else ""}{" neg" if negative else ""}">{escape(value)}</span></div>'
        for icon, title, sub, value, muted, negative in lines
    )  # fmt: skip
    with st.container(border=True, key="fq-card-summary"):
        st.html(_card_head(tr("home.cash_receivables"), "account_balance_wallet", tr("home.verified")))
        st.html(f'<div class="fq-acc">{html}</div>')
        page_link("finance-invoices", tr("home.open_invoices"), ":material/arrow_forward:")


def _expense_card(data: dict[str, Any]) -> None:
    categories = data["overview"].categories
    with st.container(border=True, key="fq-card-expenses"):
        st.html(_card_head(tr("home.expense_breakdown"), "donut_large"))
        if not categories:
            _no_data(tr("home.no_expenses_in_this_period"))
            return
        chart, legend = expense_donut(categories, size=150)
        row = st.container(horizontal=True, wrap=True, gap="medium", vertical_alignment="center", key="fq-donut-row")
        show_chart(row, chart, width="content")
        row.html('<ul class="fq-legend">' + "".join(
            f'<li><span class="n"><span class="dot" style="background:{colour}"></span><span class="t">{escape(name)}</span></span>'
            f"<span>{share}</span></li>" for name, share, colour in legend) + "</ul>")  # fmt: skip


def _profit_card(data: dict[str, Any]) -> None:
    monthly = data["overview"].monthly
    with st.container(border=True, key="fq-card-profit"):
        st.html(_card_head(tr("home.monthly_profit"), "bar_chart"))
        if not monthly or not data["overview"].totals.transaction_count:
            _no_data(tr("home.no_transactions_in_this_period"))
            return
        show_chart(st, profit_bars(monthly), width="stretch")


# ------------------------------------------------------------------ page


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        st.html(f'<div style="text-align:center;padding:3rem 0 1rem">{logo_img(48)}</div>')
        empty_state(tr("home.no_business_yet"), tr("home.you_are_not_a_member_of"))
        return

    can_view = ctx.can(Permission.FINANCE_VIEW)
    bounds = services.finance.filter_options(ctx)[0] if can_view else None

    _top_bar(ctx)
    period = _greeting_row(services, ctx, bounds)
    _getting_started(services, ctx)
    needs_attention_panel(services, ctx)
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
            empty_state(tr("home.finance_access_needed"), tr("home.your_role_cannot_view_finance_figures"))

    _send_to_assistant(submitted)

    if data:
        if data["overview"].state.is_empty:
            empty_state(tr("home.no_financial_records_yet"), tr("home.upload_a_bank_statement_or_import"), glyph="₹")  # fmt: skip
            page_link("finance-import", tr("home.upload_documents"), ":material/upload_file:")
        c1, c2, c3 = st.columns([1.05, 0.7, 0.65], gap="medium")
        with c1:
            _summary_card(services, ctx, data)
        with c2:
            _expense_card(data)
        with c3:
            _profit_card(data)
        if data["overview"].state.has_demo:
            st.caption(tr("home.figures_include_demo_data"))
        st.caption(tr("home.all_figures_same_calculations_as_the", period=_period_label(period, bounds)))
