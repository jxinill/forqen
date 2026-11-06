"""Shared Finance AI UI pieces: notices, demo-data controls, filters and table formatting."""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

import base64
import json
from datetime import date

from html import escape

import streamlit as st
import streamlit.components.v1 as components

from ...design.charts import mode
from ...design.tokens import FONTS, MODES

from forqen.demo.loader import load_demo, remove_demo

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.modules.finance.calculations import TransactionFilter
from forqen.modules.finance.models import FinanceDataState, ProfitEffect, TransactionType
from forqen.models.money import format_money
from forqen.modules.finance.money import format_inr
from forqen.modules.finance.service import DEMO_BLOCK_MESSAGE
from forqen.services.auth import BusinessContext

from ...design.components import notice
from ...design.formatting import md
from ...state import flash

DISCLAIMER = (
    lt("finance.common.a_management_overview_calculated_from_the")
)


def finance_eyebrow(ctx: BusinessContext | None) -> str:
    """Page eyebrow naming the active business, so it is always clear whose records are shown."""
    return tr("finance.common.finance_ai", name=ctx.business.name) if ctx else tr("finance.common.finance_ai_2")


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.FINANCE_EDIT)


def read_only_notice(ctx: BusinessContext) -> None:
    st.info(
        tr("finance.common.you_have_view_only_access_to", label=ctx.role.label),
        icon=":material/lock:",
    )


def demo_banner(services: AppServices, ctx: BusinessContext, state: FinanceDataState, *, key: str) -> None:
    if not state.has_demo:
        return
    notice(
        tr("finance.common.the_finance_records_here_are_synthetic"),
        title=tr("finance.common.demo_data"),
        tone="warning",
    )
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        from ..sample_ui import SAMPLE_KEEPS

        st.caption(str(SAMPLE_KEEPS))
    elif can_edit(ctx):
        remove_demo_button(services, ctx, key=key)


def remove_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    with st.popover(tr("finance.common.remove_demo_data"), icon=":material/delete:"):
        st.write(tr("finance.common.this_deletes_every_demo_data_record"))
        if st.button(tr("finance.common.yes_remove_demo_data"), key=f"{key}_confirm_remove_demo", type="primary"):
            with st.spinner(tr("finance.common.removing_demo_data")):
                remove_demo(services, ctx)
            flash(tr("finance.common.demo_data_removed"))
            st.rerun()


def load_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    """Demo mode: load DEMO DATA here. Normal mode: offer a separate sample business instead."""
    from ..sample_ui import demo_or_sample

    demo_or_sample(services, ctx, key=key, demo_button=lambda: _load_demo_button(services, ctx, key=key))


def _load_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if st.button(
        tr("finance.common.load_demo_data"),
        key=key,
        icon=":material/science:",
        help=tr("finance.common.adds_12_months_of_synthetic_finance"),
    ):
        with st.spinner(tr("finance.common.loading_demo_data")):
            result = load_demo(services, ctx)
        flash(tr("finance.common.loaded_demo_data_transactions_invoices_and", transactions=result.transactions, invoices=result.invoices, orders=result.orders))
        st.rerun()


def demo_block_notice(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if ctx.business.is_sample:
        from ..sample_ui import sample_notice

        sample_notice(tr("finance.common.import_your_own_records"))
        return
    notice(DEMO_BLOCK_MESSAGE, title=tr("finance.common.demo_data_loaded"), tone="warning")
    remove_demo_button(services, ctx, key=key)


def _clean_multiselect(key: str, options: list) -> None:
    """Drop stale selections (e.g. a category that no longer exists after deleting an import)."""
    if key in st.session_state:
        st.session_state[key] = [v for v in st.session_state[key] if v in options]


def filter_bar(
    bounds: tuple[date, date] | None,
    categories: list[str],
    *,
    key: str,
    with_types: bool = False,
) -> TransactionFilter:
    if bounds is None:
        return TransactionFilter()
    low, high = bounds
    columns = st.columns([2, 2, 2] if with_types else [1, 1], gap="small")

    # Keyed by the data range, so the default range follows newly imported data.
    period = columns[0].date_input(
        tr("finance.common.date_range"),
        value=(low, high),
        min_value=low,
        max_value=high,
        format="DD/MM/YYYY",
        key=f"{key}_dates_{low}_{high}",
    )
    if isinstance(period, tuple):
        start = period[0] if period else low
        end = period[1] if len(period) > 1 else high
    else:
        start, end = period, high

    cat_key = f"{key}_categories"
    _clean_multiselect(cat_key, categories)
    chosen = columns[1].multiselect(tr("finance.common.categories"), categories, key=cat_key, placeholder=tr("finance.common.all_categories"))

    types: list[TransactionType] = []
    if with_types:
        type_key = f"{key}_types"
        _clean_multiselect(type_key, list(TransactionType))
        types = columns[2].multiselect(
            tr("finance.common.transaction_types"), list(TransactionType), key=type_key, format_func=lambda t: str(t.label), placeholder=tr("finance.common.all_types")
        )
    return TransactionFilter(start, end, frozenset(chosen), frozenset(types))


def period_label(flt: TransactionFilter) -> str:
    if flt.start and flt.end:
        return f"{flt.start:%d %b %Y} – {flt.end:%d %b %Y}"
    return tr("finance.common.all_dates")


def money(paise: int, decimals: int | None = None) -> str:
    """At the current money view's precision (wrap figures shown together in forqen.models.money.money_view), or at
    a fixed number of decimals when given (exact amounts such as an invoice's own total)."""
    return format_money(paise) if decimals is None else format_inr(paise, decimals=decimals)


EFFECT_SHORT = {
    ProfitEffect.REVENUE: lt("finance.common.revenue"),
    ProfitEffect.REVENUE_REDUCTION: lt("finance.common.revenue_2"),
    ProfitEffect.EXPENSE: lt("finance.common.expenses"),
    ProfitEffect.EXPENSE_REDUCTION: lt("finance.common.expenses_2"),
    ProfitEffect.EXCLUDED: lt("finance.common.not_in_profit"),
}


def share_file_button(data: bytes, file_name: str, mime: str, label: str = lt("finance.common.share")) -> None:
    """A button that opens the phone's share sheet with the file (Web Share API). Where the browser cannot share files
    (most desktop browsers), it says so and the user downloads instead."""
    encoded = base64.b64encode(data).decode()
    t = MODES[mode()]  # the frame is its own page: it gets the token values, not the page's CSS variables
    name, kind = json.dumps(file_name), json.dumps(mime)
    components.html(f"""
<style>html, body {{ margin: 0; padding: 0; background: transparent; }}</style>
<button id="share" style="font:700 14px {FONTS['en']};min-height:44px;padding:0 16px;border-radius:14px;border:1px solid {t['border']};background:{t['surface-solid']};color:{t['ink']};cursor:pointer">
{escape(str(label))}</button><span id="msg" style="font:12px {FONTS['en']};color:{t['muted']};margin-left:8px"></span>
<script>
document.getElementById("share").onclick = async () => {{
  const bytes = Uint8Array.from(atob("{encoded}"), c => c.charCodeAt(0));
  const file = new File([bytes], {name}, {{type: {kind}}});
  if (navigator.canShare && navigator.canShare({{files: [file]}})) {{
    try {{ await navigator.share({{files: [file], title: {name}}}); return; }} catch (e) {{ if (e.name === "AbortError") return; }}
  }}
  document.getElementById("msg").textContent = {json.dumps(tr("finance.common.sharing_not_supported"))};
}};
</script>""", height=48)


def link_suggestions_panel(services: AppServices, ctx: BusinessContext, kind: str) -> None:
    """Suggested payment links for invoices ("invoice") or bills ("bill"): a transaction whose description names one of
    them. Nothing is linked until someone with edit rights taps Link; "Not this one" hides the suggestion for good."""
    suggestions = [s for s in services.finance.link_suggestions(ctx) if s.kind == kind]
    if not suggestions:
        return
    what = "invoice" if kind == "invoice" else "bill"
    with st.container(border=True, key=f"fq-links-{kind}"):
        st.markdown(tr("finance.common.suggested_payment_links", suggestions=len(suggestions)))
        st.caption(tr("finance.common.these_transactions_name_one_of_your", what=what))
        editable = can_edit(ctx)
        for s in suggestions[:10]:
            text, link, skip = st.columns([6, 1, 1.4], vertical_alignment="center")
            text.markdown(tr("finance.common.may_pay_still_due", date=s.transaction.date, description=md(s.transaction.description), amount_paise=format_inr(s.amount_paise, decimals=2), what=what, number=md(s.number), party=md(s.party), outstanding_paise=format_inr(s.outstanding_paise, decimals=2)))  # fmt: skip
            if not editable:
                continue
            if link.button(tr("finance.common.link"), key=f"fq_link_{s.key}", type="primary"):
                try:
                    services.finance.accept_link(ctx, s.kind, s.transaction.id, s.target_id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("finance.common.linked_to", amount_paise=format_inr(s.amount_paise, decimals=2), what=what, number=s.number))
                    st.rerun()
            if skip.button(tr("finance.common.not_this_one"), key=f"fq_skip_{s.key}"):
                services.finance.dismiss_link(ctx, s.kind, s.transaction.id, s.target_id)
                flash(tr("finance.common.suggestion_hidden_it_will_not_be"))
                st.rerun()
        if len(suggestions) > 10:
            st.caption(tr("finance.common.more_after_these", value=len(suggestions) - 10))
