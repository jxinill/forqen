"""Home (Shell.dc.html), the same layout for every business, real or sample, new or busy: the greeting with a two tone
count of what needs you, an ask bar that opens the Assistant, four number cards (Cash in hand, Customers owe you, You owe
suppliers, Sales this month), then Needs attention on the left (the top four, "See all N") and Money in and out with Due
today on the right. A card with nothing to show yet says so in one short line; it is never left empty.

Every figure comes from the existing calculations, and every card keeps its permission: the money cards need Finance
access, Sales this month needs Sales (or Finance), Due today needs Admin, alerts show only modules the person can view.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from datetime import date, datetime, timedelta
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BusinessType
from forqen.models.identity import Permission
from forqen.models.money import format_percent, money_view
from forqen.modules.finance.calculations import compute_totals
from forqen.onboarding import show_checklist, steps
from forqen.services.alerts import Severity
from forqen.services.auth import BusinessContext

from ..design.components import empty_state
from ..design.formatting import md
from ..state import page_link, switch_to
from .finance.common import money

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
# A new business: questions about ForQen itself, answered without data (forqen/assistant/help_plugin.py).
HELP_PROMPTS = (lt("home.help_import_question"), lt("home.help_can_do_question"))
ATTENTION_ROWS = 4  # the top four; the rest are in the bell's panel
WEEKS = 6  # Money in and out: the last six weeks
DUE_TODAY_ROWS = 5
# Which module's suggestions come first after Finance's, by business type (every group still appears).
PROMPT_ORDER = {
    BusinessType.FOOD_AND_HOSPITALITY: ("inventory", "admin", "sales"),
    BusinessType.MANUFACTURING: ("inventory", "sales", "admin"),
    BusinessType.SERVICES: ("admin", "sales", "inventory"),
}
_SEVERITY = {Severity.URGENT: "danger", Severity.IMPORTANT: "warning", Severity.INFO: "info"}


def _greeting() -> str:
    hour = datetime.now().hour
    return tr("home.good_morning") if hour < 12 else tr("home.good_afternoon") if hour < 17 else tr("home.good_evening")


# ------------------------------------------------------------------ the prompts each person may ask


def _sales_prompts(services: AppServices, ctx: BusinessContext) -> list[str]:
    if not ctx.can(Permission.SALES_VIEW) or services.sales.data_state(ctx).is_empty:
        return []
    return [str(x) for x in SALES_PROMPTS]


def _inventory_prompts(services: AppServices, ctx: BusinessContext) -> list[str]:
    if not ctx.can(Permission.INVENTORY_VIEW) or services.inventory.data_state(ctx).is_empty:
        return []
    return [str(x) for x in INVENTORY_PROMPTS] + ([str(STOCK_LOSS_PROMPT)] if ctx.can(Permission.FINANCE_VIEW) else [])


def _admin_prompts(services: AppServices, ctx: BusinessContext) -> list[str]:
    if not ctx.can(Permission.ADMIN_VIEW) or services.admin.data_state(ctx).is_empty:
        return []
    return [str(x) for x in ADMIN_PROMPTS]


def _finance_prompts(ctx: BusinessContext) -> list[str]:
    return [str(x) for x in SUGGESTED_PROMPTS] if ctx.can(Permission.FINANCE_VIEW) else []


def prompts_by_topic(services: AppServices, ctx: BusinessContext) -> dict[str, list[str]]:
    """The questions this person may ask, by topic (Money, Sales, Stock, Staff and tasks)."""
    return {"money": _finance_prompts(ctx), "sales": _sales_prompts(services, ctx), "stock": _inventory_prompts(services, ctx),
            "team": _admin_prompts(services, ctx)}  # fmt: skip


def ordered_prompts(services: AppServices, ctx: BusinessContext) -> list[str]:
    topics = prompts_by_topic(services, ctx)
    order = PROMPT_ORDER.get(ctx.business.business_type, ("sales", "inventory", "admin"))
    names = {"sales": "sales", "inventory": "stock", "admin": "team"}
    return topics["money"] + [p for g in order for p in topics[names[g]]]


# ------------------------------------------------------------------ greeting row


def _attention_count(services: AppServices, ctx: BusinessContext) -> int:
    try:
        return len(services.alerts.view(ctx).active)  # the same number as "See all N"
    except ForqenError:
        return 0


def _follow_up(count: int) -> str:
    if count == 0:
        return tr("home.nothing_needs_you_today")
    if count == 1:
        return tr("home.one_thing_needs_you_today")
    return tr("home.things_need_you_today", count=count)


def is_new_business(services: AppServices, ctx: BusinessContext) -> bool:
    """No records in any module yet: Home shows the new-business layout instead of empty figures."""
    modules = ((services.finance, Permission.FINANCE_VIEW), (services.sales, Permission.SALES_VIEW),
               (services.inventory, Permission.INVENTORY_VIEW), (services.admin, Permission.ADMIN_VIEW))
    seen = [m.data_state(ctx).is_empty for m, permission in modules if ctx.can(permission)]
    return bool(seen) and all(seen)  # every module this person can see is still empty


def _greeting_row(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    first = tr("home.greeting_name", greeting=_greeting(), name=ctx.principal.user.first_name)
    second = _follow_up(_attention_count(services, ctx))
    head = st.container(horizontal=True, vertical_alignment="bottom", gap="medium", key="fq-home-head")
    head.html(f'<h1 class="fq-home-title">{escape(first)} <span class="two">{escape(second)}</span></h1>', width="stretch")
    with head, st.container(horizontal=True, vertical_alignment="center", gap="small", width="content", key="fq-home-tools"):
        st.html(f'<span class="fq-home-date">{escape(tr(f"dates.weekday_{today.weekday()}"))}, {today.day} '
                f'{escape(tr(f"dates.month_{today.month}"))}</span>', width="content")  # fmt: skip
        from .alerts_panel import bell

        bell(services, ctx, key="fq-bell-head")  # phones: the sidebar's bell is hidden there (shown by the stylesheet only on phones)


def _ask_bar() -> None:
    """The ask bar: it opens the Assistant (one place to ask, Shell.dc.html)."""
    with st.container(key="fq-home-ask"):
        if st.button(tr("home.ask_anything_about_your_business"), key="fq_home_ask", width="stretch"):
            switch_to("assistant")


# ------------------------------------------------------------------ the four number cards


def _figure(label: str, value: str | None, note: str, tone: str = "", *, negative: bool = False) -> str:
    shown = value if value is not None else tr("home.not_yet")
    muted = " none" if value is None else ""
    return (f'<div class="fq-kpi"><span class="label">{escape(label)}</span><span class="v{" neg" if negative else ""}{muted}">'
            f'{escape(shown)}</span><span class="note {tone}">{escape(note)}</span></div>')  # fmt: skip


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _sales_this_month(services: AppServices, ctx: BusinessContext, today: date) -> str | None:
    if ctx.can(Permission.SALES_VIEW) and not services.sales.data_state(ctx).is_empty:
        view = services.sales.overview(ctx, _month_start(today), today, top=1)
        change = view.booked_change_pct
        note = (tr("home.vs_last_month", pct=format_percent(change, signed=True)) if change is not None else
                tr("home.orders_count", count=view.totals.orders))  # fmt: skip
        return _figure(tr("home.sales_this_month"), money(view.totals.booked_paise), note, "good" if change and change > 0 else "")
    if ctx.can(Permission.FINANCE_VIEW):
        txns = [t for t in services.finance.transactions(ctx) if _month_start(today) <= t.date <= today]
        if not txns:
            return _figure(tr("home.sales_this_month"), None, tr("home.no_sales_this_month_yet"))
        return _figure(tr("home.sales_this_month"), money(compute_totals(txns).revenue_paise), tr("home.money_received_this_month"))
    return None


def _figures(services: AppServices, ctx: BusinessContext) -> None:
    today = services.finance.today()
    cards: list[str] = []
    if ctx.can(Permission.FINANCE_VIEW):
        try:
            forecast = services.forecast.forecast(ctx)
        except ForqenError:
            forecast = None
        receivables = services.finance.overview(ctx).receivables
        payables = services.finance.payables(ctx)
        amounts = [receivables.outstanding_paise, payables.owed_paise] + ([forecast.days[0].opening_paise] if forecast else [])
        with money_view(amounts):  # one card group, one precision
            if forecast:
                cash = forecast.days[0].opening_paise
                cards.append(_figure(tr("home.cash_in_hand"), money(cash), tr("home.lowest_in_30_days", amount=money(forecast.lowest.closing_paise)),
                                     "bad" if forecast.lowest.closing_paise < 0 else "", negative=cash < 0))  # fmt: skip
            else:
                cards.append(_figure(tr("home.cash_in_hand"), None, tr("home.add_your_bank_balance")))
            cards.append(_figure(tr("home.customers_owe_you"), money(receivables.outstanding_paise) if receivables.has_invoices else None,
                                 tr("home.overdue_amount", amount=money(receivables.overdue_paise)) if receivables.overdue_paise else
                                 (tr("home.none_overdue") if receivables.has_invoices else tr("home.no_invoices")),
                                 "warn" if receivables.overdue_paise else ""))  # fmt: skip
            cards.append(_figure(tr("home.you_owe_suppliers"), money(payables.owed_paise) if payables.open_bills else None,
                                 tr("home.due_this_week", amount=money(payables.due_this_week_paise)) if payables.due_this_week_paise else
                                 (tr("home.none_due_this_week") if payables.open_bills else tr("home.no_bills")),
                                 "bad" if payables.overdue_paise else ""))  # fmt: skip
    if (sales := _sales_this_month(services, ctx, today)) is not None:
        cards.append(sales)
    if not cards:
        return
    grid = st.container(horizontal=True, wrap=True, gap="medium", key="fq-figures")
    for card in cards:
        grid.html(card)


# ------------------------------------------------------------------ Needs attention, Money in and out, Due today


def _needs_attention(services: AppServices, ctx: BusinessContext) -> None:
    view = services.alerts.view(ctx)
    with st.container(key="fq-needs-attention"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-attention-head")
        head.html(f'<h2 class="fq-panel-title">{escape(tr("home.needs_attention"))}</h2>', width="stretch")
        if view.active:
            with head, st.container(width="content", key="fq-attention-all"):  # the bell's panel (Phase 8.1) holds every alert
                if st.button(tr("home.see_all", count=len(view.active)), key="fq_attention_all", type="tertiary"):
                    from .alerts_panel import open_panel

                    open_panel(services, ctx)
        if not view.active:
            st.html(f'<p class="fq-panel-empty">{escape(tr("home.all_clear"))}</p>')
            return
        for n, alert in enumerate(view.active[:ATTENTION_ROWS]):
            tone = _SEVERITY.get(alert.severity, "info")
            row = st.container(horizontal=True, vertical_alignment="top", gap="small", key=f"fq-attention-row-{n}")
            row.html(f'<div class="fq-attn"><span class="fq-dot {tone}" aria-label="{escape(str(alert.severity.label))}" role="img"></span>'
                     f'<span class="t"><b>{escape(alert.title)}</b><small>{escape(alert.detail)}</small></span></div>', width="stretch")  # fmt: skip
            if alert.link and alert.link[0]:
                with row.container(width="content", key=f"fq-attention-go-{n}"):
                    page_link(alert.link[0], alert.link[1])


def _weeks(services: AppServices, ctx: BusinessContext, today: date) -> list[tuple[date, int, int]]:
    """Money in and out for each of the last six weeks (Monday to Sunday), from the same totals as Money."""
    first = today - timedelta(days=today.weekday()) - timedelta(weeks=WEEKS - 1)
    txns = [t for t in services.finance.transactions(ctx) if first <= t.date <= today]
    out = []
    for n in range(WEEKS):
        start = first + timedelta(weeks=n)
        totals = compute_totals([t for t in txns if start <= t.date < start + timedelta(days=7)])
        out.append((start, totals.revenue_paise, totals.expenses_paise))
    return out


def _money_card(services: AppServices, ctx: BusinessContext) -> None:
    weeks = _weeks(services, ctx, services.finance.today())
    top = max([max(i, o) for _, i, o in weeks] + [0])
    with st.container(key="fq-card-money"):
        st.html(f'<h2 class="fq-panel-title">{escape(tr("home.money_in_and_out"))}</h2>'
                f'<p class="fq-panel-sub">{escape(tr("home.last_6_weeks"))}</p>')  # fmt: skip
        if not top:
            st.html(f'<p class="fq-panel-empty">{escape(tr("home.money_empty"))}</p>')
            page_link("add-data", tr("home.add_transactions"), ":material/upload_file:")
            return
        bars, said = [], []
        for start, money_in, money_out in weeks:
            label = tr("home.week_of", day=f"{start.day} {tr(f'dates.month_{start.month}')}")
            said.append(tr("home.week_in_out", week=label, money_in=money(money_in), money_out=money(money_out)))
            bars.append(f'<div class="wk" title="{escape(said[-1])}"><span class="in" style="height:{max(2, 100 * money_in // top)}%"></span>'
                        f'<span class="out" style="height:{max(2, 100 * money_out // top)}%"></span></div>')  # fmt: skip
        st.html(f'<div class="fq-bars" role="img" aria-label="{escape(" ".join(said))}">{"".join(bars)}</div>'
                f'<div class="fq-bars-key"><span><i class="in"></i>{escape(tr("home.money_in"))}</span>'
                f'<span><i class="out"></i>{escape(tr("home.money_out"))}</span></div>')  # fmt: skip


def _due_today(services: AppServices, ctx: BusinessContext) -> None:
    """Overdue and today's tasks and reminders (their titles are shown here only, never sent anywhere)."""
    due = services.admin.due_today(ctx)
    can_edit = ctx.can(Permission.ADMIN_EDIT)
    with st.container(key="fq-card-due"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-due-head")
        head.html(f'<h2 class="fq-panel-title">{escape(tr("home.due_today"))}</h2>', width="stretch")
        with head, st.container(width="content", key="fq-due-all"):
            page_link("todo", tr("home.tasks"))
        if due.is_empty:
            st.html(f'<p class="fq-panel-empty">{escape(tr("home.nothing_is_due_today_or_overdue"))}</p>')
            return
        rows = [("task", t) for t in (*due.overdue_tasks, *due.tasks_today)] + [("reminder", r) for r in (*due.overdue_reminders, *due.reminders_today)]
        for kind, item in rows[:DUE_TODAY_ROWS]:
            line = st.container(horizontal=True, vertical_alignment="center", gap="small", wrap=False, key=f"fq-due-{kind}-{item.id}")
            pill = tr("home.task") if kind == "task" else tr("home.reminder")
            if kind == "task" and can_edit:
                if line.checkbox(md(item.title), key=f"fq_due_done_{item.id}", width="stretch"):  # plain text, never markdown
                    services.admin.complete_task(ctx, item.id)
                    st.rerun()
            else:
                line.html(f'<span class="fq-due-title">{escape(item.title)}</span>', width="stretch")
            line.html(f'<span class="fq-pill">{escape(pill)}</span>', width="content")
        if len(rows) > DUE_TODAY_ROWS:
            st.html(f'<p class="fq-panel-more">{escape(tr("home.more_on_the_pages", count=len(rows) - DUE_TODAY_ROWS))}</p>')


def progress_ring(done: int, total: int) -> str:
    """A small ring that fills as steps are done (the words "1 of 5" sit beside it)."""
    share = 100 * done // total if total else 0
    return f'<span class="fq-ring" style="--fq-ring-share:{share}%" aria-hidden="true"><span></span></span>'


def _getting_started(services: AppServices, ctx: BusinessContext) -> None:
    """A new business: each step ticks itself from real records, one row each with a single arrow to the page that does
    it; the Owner can dismiss the list. A sample business to explore sits at its foot."""
    items = steps(services, ctx)
    done = sum(s.done for s in items)
    with st.container(key="fq-card-start"):
        st.html(f'<div class="fq-cardhead fq-start-head"><h2>{escape(tr("home.getting_started"))}</h2>'
                f'<span class="r">{progress_ring(done, len(items))}{escape(tr("home.done_of", done=done, all=len(items)))}</span></div>')  # fmt: skip
        for step in items:
            mark, cls = ("check_circle", "done") if step.done else ("radio_button_unchecked", "todo")
            row = st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"fq-start-row-{step.key}")
            row.html(f'<div class="fq-start-step {cls}"><span class="msr {cls}" aria-hidden="true">{mark}</span>'
                     f'<span class="t"><b>{escape(step.title)}</b><small>{escape(step.hint)}</small></span></div>', width="stretch")  # fmt: skip
            if not step.done:
                with row.container(width="content", key=f"fq-start-go-{step.key}"):
                    page_link(step.page, step.title, ":material/arrow_forward:")
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="fq-start-foot"):
            with st.container(width="stretch"):
                if not ctx.business.is_sample and not services.settings.demo_mode:
                    from .sample_ui import explore_sample_button

                    explore_sample_button(services, ctx, key="fq_home_sample")
            if st.button(tr("home.dismiss"), key="fq_dismiss_start", type="tertiary", help=tr("home.hide_this_list_for_everyone_in")):
                services.businesses.dismiss_checklist(ctx)
                st.rerun()


# ------------------------------------------------------------------ page


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("home.no_business_yet"), tr("home.you_are_not_a_member_of"))
        return
    with st.container(key="fq-home"):
        _greeting_row(services, ctx)
        _ask_bar()
        _figures(services, ctx)
        money_card, due_card = ctx.can(Permission.FINANCE_VIEW), ctx.can(Permission.ADMIN_VIEW)
        if money_card or due_card:
            left, right = st.columns([3, 2], gap="medium")
        else:  # nothing for the right column: Needs attention takes the whole width
            left, right = st.container(), None
        with left:
            _needs_attention(services, ctx)
            if show_checklist(services, ctx):
                _getting_started(services, ctx)
        if right is not None:
            with right:
                if money_card:
                    _money_card(services, ctx)
                if due_card:
                    _due_today(services, ctx)


__all__ = ["ADMIN_PROMPTS", "HELP_PROMPTS", "is_new_business", "progress_ring", "INVENTORY_PROMPTS", "PROMPT_ORDER", "SALES_PROMPTS", "STOCK_LOSS_PROMPT", "SUGGESTED_PROMPTS", "ordered_prompts",
           "prompts_by_topic", "render"]
