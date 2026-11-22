"""Home (Home.dc.html): the two tone greeting with the date, the period and the light or dark switch; the Assistant and
Needs attention side by side with a strong glow (Getting started instead of Needs attention until a new business is set
up); four headline figures; Money in and out, and Due today.

A brand-new business (no records in any module yet) sees no empty figures (Phase 8.2): the Assistant offers questions
that work before data exists, Getting started shows its progress ring, and "What you'll see here" previews the three
things Home will show, each with the button that unlocks it, plus a sample business to explore. The normal Home returns
by itself as soon as real records exist.

Every figure comes from the existing finance calculations for the chosen period, and every panel keeps its permission:
Finance figures need Finance access, Due today needs Admin access, alerts show only modules the person can view. A
question asked here is answered on the Assistant page.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from datetime import datetime
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.assistant.core.periods import Period, PeriodName, resolve_period
from forqen.errors import ForqenError
from forqen.models.business import BusinessType
from forqen.models.dates import long_date
from forqen.models.identity import Permission
from forqen.models.money import format_percent, money_view
from forqen.modules.finance.calculations import TransactionFilter
from forqen.onboarding import show_checklist, steps
from forqen.services.alerts import Severity
from forqen.services.auth import BusinessContext

from ..design.charts import show_chart
from ..design.components import empty_state
from ..design.formatting import md
from ..state import page_link
from . import appearance
from .assistant import ask
from .finance.charts import revenue_expense_chart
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
HERO_PROMPTS = 3  # question chips on the Home Assistant card (the Assistant page offers every question)
ATTENTION_ROWS = 3
DUE_TODAY_ROWS = 5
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
_SHORT_NAMES = {
    PeriodName.ALL: lt("home.all_dates"), PeriodName.THIS_MONTH: lt("home.this_month"), PeriodName.LAST_MONTH: lt("home.last_month"),
    PeriodName.LAST_3_MONTHS: lt("home.last_3_months"), PeriodName.LAST_6_MONTHS: lt("home.last_6_months"),
    PeriodName.THIS_FINANCIAL_YEAR: lt("home.this_fy"), PeriodName.LAST_FINANCIAL_YEAR: lt("home.last_fy"),
}  # fmt: skip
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


def _period_label(period: Period, bounds, name: PeriodName | None = None) -> str:
    start, end = period.start, period.end
    if start is None and bounds:
        start, end = bounds
    short = str(_SHORT_NAMES.get(name, period.label.split(",")[0])) if name else period.label.split(",")[0]
    if start and end:
        return f"{short} · {start:%d %b} – {end:%d %b %Y}"
    return short


def _attention_count(services: AppServices, ctx: BusinessContext) -> int:
    try:
        return sum(1 for a in services.alerts.view(ctx).active if a.severity is not Severity.INFO)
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


def _greeting_row(services: AppServices, ctx: BusinessContext, bounds, *, new: bool = False) -> Period:
    left, right = st.columns([3, 2], vertical_alignment="bottom", gap="medium")
    today = services.finance.today()
    weekday = tr(f"dates.weekday_{today.weekday()}")
    first = tr("home.greeting_name", greeting=_greeting(), name=ctx.principal.user.first_name)
    second = tr("home.new_follow_up", business=ctx.business.name) if new else _follow_up(_attention_count(services, ctx))
    left.html(f'<div class="fq-home-date">{escape(weekday)}, {escape(long_date(today))}</div>'
              f'<h1 class="fq-headline">{escape(first)}<br><span class="two">{escape(second)}</span></h1>')  # fmt: skip
    periods = {name: resolve_period(name.value, today) for name in PERIOD_CHOICES}
    with right, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center", gap="small", wrap=False, key="fq-home-tools"):
        choice = PeriodName.ALL if new else st.selectbox(  # a new business has no dates to choose from yet
            tr("home.period"), list(periods), key="fq_home_period", label_visibility="collapsed", width=260,
            format_func=lambda n: str(_period_label(periods[n], bounds, n)))  # fmt: skip
        appearance.switch_button(services, ctx.principal, key="fq_home_theme")
        from .alerts_panel import bell

        bell(services, ctx, key="fq-bell-head")  # phones: the sidebar's bell is hidden there (shown by the stylesheet only on phones)
    return periods[choice]


# ------------------------------------------------------------------ the Assistant card and Needs attention


def _ai_note(services: AppServices, ctx: BusinessContext) -> str:
    if services.ai.available and not ctx.business.ai_enabled:
        return tr("home.ai_is_off_answers_come_from")
    if services.ai.available:
        return tr("home.summarised_figures_only_are_sent_to") if not ctx.business.share_names else tr("home.summarised_figures_are_sent_to_the")
    return tr("home.ai_is_off_answers_come_from_2")


def _assistant_card(services: AppServices, ctx: BusinessContext, *, new: bool = False) -> str | None:
    asked: str | None = None
    with st.container(key="fq-hero"):
        st.html(f'<div class="fq-hero-eyebrow">{escape(tr("home.assistant"))}</div>'
                f'<div class="fq-hero-title">{escape(tr("home.ask_anything_about_your_business"))}</div>')  # fmt: skip
        with st.form("fq_home_ask", border=False, clear_on_submit=True):
            row = st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="fq-hero-ask")
            question = row.text_input(tr("home.your_question"), placeholder=tr("home.for_example_who_owes_me_money"), max_chars=2000,
                                      label_visibility="collapsed", key="fq_home_question")  # fmt: skip
            if row.form_submit_button(tr("home.ask"), type="primary") and question.strip():
                asked = question.strip()
        chips = st.container(horizontal=True, wrap=True, gap="small", key="fq-hero-chips")
        for prompt in [str(p) for p in HELP_PROMPTS] if new else ordered_prompts(services, ctx)[:HERO_PROMPTS]:
            if chips.button(prompt, key=f"fq_prompt_{prompt}"):
                asked = prompt
        st.html(f'<div class="fq-hero-note">{escape(_ai_note(services, ctx))}</div>')
    return asked


def _needs_attention(services: AppServices, ctx: BusinessContext) -> None:
    view = services.alerts.view(ctx)
    with st.container(key="fq-needs-attention"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-attention-head")
        head.html(f'<h2 class="fq-panel-title">{escape(tr("home.needs_attention"))}</h2>', width="content")
        head.space("stretch")
        with head:  # the bell's panel (Phase 8.1) holds every alert
            if st.button(tr("home.see_all", count=len(view.active)) if view.active else tr("home.alerts"), key="fq_attention_all", type="tertiary"):
                from .alerts_panel import open_panel

                open_panel(services, ctx)
        if not view.active:
            st.html(f'<p class="fq-panel-empty">{escape(tr("alerts.nothing_needs_your_attention_right_now"))}</p>')
            return
        for n, alert in enumerate(view.active[:ATTENTION_ROWS]):
            tone = _SEVERITY.get(alert.severity, "info")
            glow = " fq-urgent-glow" if alert.severity is Severity.URGENT else ""
            with st.container(key=f"fq-attention-row-{n}"):
                st.html(f'<div class="fq-attn{glow}"><span class="fq-dot {tone}" aria-hidden="true"></span>'
                        f'<span class="t"><b>{escape(alert.title)}</b><small>{escape(alert.detail)}</small></span>'
                        f'<span class="lvl {tone}">{escape(alert.severity.label)}</span></div>')  # fmt: skip
                if alert.link and alert.link[0]:
                    page_link(alert.link[0], alert.link[1])


def progress_ring(done: int, total: int) -> str:
    """A small ring that fills as steps are done (the words "1 of 5" sit beside it)."""
    share = 100 * done // total if total else 0
    return f'<span class="fq-ring" style="--fq-ring-share:{share}%" aria-hidden="true"><span></span></span>'


def _getting_started(services: AppServices, ctx: BusinessContext) -> None:
    """A new business: each step ticks itself from real records, one row each with a single arrow to the page that does
    it; the Owner can dismiss the list."""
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
        with st.container(horizontal=True, horizontal_alignment="right", key="fq-start-foot"):
            if st.button(tr("home.dismiss"), key="fq_dismiss_start", type="tertiary", help=tr("home.hide_this_list_for_everyone_in")):
                services.businesses.dismiss_checklist(ctx)
                st.rerun()


# Home for a new business: what each part of Home will show, and the page that fills it in.
PREVIEWS = (
    ("payments", lt("home.preview_money"), lt("home.preview_money_hint"), "add-data", lt("home.preview_money_button"), "upload_file"),
    ("request_quote", lt("home.preview_owed"), lt("home.preview_owed_hint"), "payments-documents", lt("home.preview_owed_button"), "receipt_long"),
    ("inventory_2", lt("home.preview_stock"), lt("home.preview_stock_hint"), "stock", lt("home.preview_stock_button"), "add_box"),
)


def _preview() -> None:
    """What you'll see here: three calm rows in place of empty figures, each with the button that fills it in."""
    st.html(f'<div class="fq-section-head"><h2 class="fq-section-title">{escape(tr("home.preview_title"))}</h2>'
            f'<p class="fq-section-sub">{escape(tr("home.preview_sub"))}</p></div>')  # fmt: skip
    with st.container(key="fq-preview"):
        for n, (icon, title, hint, page, button, button_icon) in enumerate(PREVIEWS):
            row = st.container(horizontal=True, vertical_alignment="center", gap="medium", key=f"fq-preview-card-{n}")
            row.html(f'<div class="fq-preview"><span class="msr" aria-hidden="true">{icon}</span>'
                     f'<span class="t"><b>{escape(str(title))}</b><small>{escape(str(hint))}</small></span></div>', width="stretch")  # fmt: skip
            with row.container(width="content", key=f"fq-preview-go-{n}"):
                page_link(page, str(button), f":material/{button_icon}:")


def _sample_offer(services: AppServices, ctx: BusinessContext) -> None:
    """The secondary choice: look around a sample business with synthetic records first."""
    if ctx.business.is_sample or services.settings.demo_mode:
        return
    from .sample_ui import explore_sample_button

    with st.container(horizontal=True, vertical_alignment="center", gap="medium", wrap=True, key="fq-preview-sample"):
        st.html(f'<p class="fq-section-sub">{escape(tr("home.not_ready_to_import_yet_look"))}</p>', width="content")
        explore_sample_button(services, ctx, key="fq_home_sample")


# ------------------------------------------------------------------ headline figures, Money in and out, Due today


def _figure(label: str, value: str, note: str, tone: str = "", *, negative: bool = False) -> str:
    return (f'<div class="fq-kpi"><span class="label">{escape(label)}</span><span class="v{" neg" if negative else ""}">{escape(value)}</span>'
            f'<span class="note {tone}">{escape(note)}</span></div>')  # fmt: skip


def _figures(services: AppServices, ctx: BusinessContext, overview, period: Period, bounds) -> None:
    totals, receivables = overview.totals, overview.receivables
    has = totals.transaction_count > 0
    try:
        forecast = services.forecast.forecast(ctx)
    except ForqenError:
        forecast = None
    amounts = [totals.revenue_paise, totals.net_profit_paise, receivables.outstanding_paise] + ([forecast.lowest.closing_paise] if forecast else [])
    with money_view(amounts if has else [receivables.outstanding_paise]):  # one card group, one precision
        cards = [
            _figure(tr("home.revenue_received"), money(totals.revenue_paise) if has else "—",
                    _period_label(period, bounds, st.session_state.get("fq_home_period")).split(" · ")[0] if has else tr("home.no_transactions_in_period")),
            _figure(tr("home.net_loss") if has and totals.net_profit_paise < 0 else tr("home.net_profit"),
                    money(totals.net_profit_paise) if has else "—",
                    tr("home.margin_note", pct=format_percent(totals.profit_margin_pct)) if has and totals.profit_margin_pct is not None else "",
                    "good" if has and totals.net_profit_paise >= 0 else "bad", negative=has and totals.net_profit_paise < 0),
            _figure(tr("home.customers_owe_you"), money(receivables.outstanding_paise) if receivables.has_invoices else "—",
                    tr("home.overdue_amount", amount=money(receivables.overdue_paise)) if receivables.overdue_paise else
                    (tr("home.none_overdue") if receivables.has_invoices else tr("home.no_invoices")),
                    "warn" if receivables.overdue_paise else ""),
            _figure(tr("home.lowest_cash_next_30_days"), money(forecast.lowest.closing_paise) if forecast else "—",
                    tr("home.lowest_on", day=f"{forecast.lowest.day:%d %b}") if forecast else tr("home.needs_a_bank_balance"),
                    "bad" if forecast and forecast.lowest.closing_paise < 0 else "", negative=bool(forecast and forecast.lowest.closing_paise < 0)),
        ]  # fmt: skip
    grid = st.container(horizontal=True, wrap=True, gap="medium", key="fq-figures")
    for card in cards:
        grid.html(card)


def _money_chart(overview) -> None:
    with st.container(key="fq-card-money"):
        st.html(f'<div class="fq-cardhead"><h2>{escape(tr("home.money_in_and_out"))}</h2></div>')
        if overview.monthly and overview.totals.transaction_count:
            show_chart(st, revenue_expense_chart(overview.monthly, height=220))
        else:
            st.html(f'<p class="fq-panel-empty">{escape(tr("home.import_transactions_or_upload_a_bank"))}</p>')


def _due_today(services: AppServices, ctx: BusinessContext) -> None:
    """Overdue and today's tasks and reminders (their titles are shown here only, never sent anywhere)."""
    due = services.admin.due_today(ctx)
    can_edit = ctx.can(Permission.ADMIN_EDIT)
    with st.container(key="fq-card-due"):
        head = st.container(horizontal=True, vertical_alignment="center", key="fq-due-head")
        head.html(f'<h2 class="fq-panel-title">{escape(tr("home.due_today"))}</h2>', width="content")
        head.space("stretch")
        with head:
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
            st.caption(tr("home.more_on_the_pages", count=len(rows) - DUE_TODAY_ROWS))


# ------------------------------------------------------------------ page


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("home.no_business_yet"), tr("home.you_are_not_a_member_of"))
        return

    can_view = ctx.can(Permission.FINANCE_VIEW)
    new = is_new_business(services, ctx)
    bounds = services.finance.filter_options(ctx)[0] if can_view and not new else None
    period = _greeting_row(services, ctx, bounds, new=new)

    left, right = st.columns([3, 2], gap="medium")
    with left:
        asked = _assistant_card(services, ctx, new=new)
        if new:  # no empty figures: what Home will show, and how to fill it in
            _preview()
    with right:
        if show_checklist(services, ctx):
            _getting_started(services, ctx)  # a new business: the checklist instead of Needs attention until setup is done
        else:
            _needs_attention(services, ctx)

    if new:
        _sample_offer(services, ctx)
        if asked:
            ask(asked)
        return

    overview = services.finance.overview(ctx, TransactionFilter(period.start, period.end)) if can_view else None
    if overview is not None:
        _figures(services, ctx, overview, period, bounds)

    lower_left, lower_right = st.columns([3, 2], gap="medium")
    with lower_left:
        if overview is not None:
            _money_chart(overview)
        else:
            empty_state(tr("home.finance_access_needed"), tr("home.your_role_cannot_view_finance_figures"))
    with lower_right:
        if ctx.can(Permission.ADMIN_VIEW):
            _due_today(services, ctx)

    if overview is not None:
        if overview.state.is_empty:
            empty_state(tr("home.no_financial_records_yet"), tr("home.upload_a_bank_statement_or_import"), glyph="₹")  # fmt: skip
            page_link("add-data", tr("home.upload_documents"), ":material/upload_file:")
        if overview.state.has_demo:
            st.caption(tr("home.figures_include_demo_data"))
        st.caption(tr("home.all_figures_same_calculations_as_the", period=_period_label(period, bounds)))
    if asked:
        ask(asked)


__all__ = ["ADMIN_PROMPTS", "HELP_PROMPTS", "PREVIEWS", "is_new_business", "progress_ring", "INVENTORY_PROMPTS", "PROMPT_ORDER", "SALES_PROMPTS", "STOCK_LOSS_PROMPT", "SUGGESTED_PROMPTS", "ordered_prompts",
           "prompts_by_topic", "render"]
