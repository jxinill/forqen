"""Shared Finance AI UI pieces: notices, demo-data controls, filters and table formatting."""

from __future__ import annotations

import base64
import json
from datetime import date

import streamlit as st
import streamlit.components.v1 as components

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
    "A management overview calculated from the records you import. It is not a formal accounting "
    "statement, and Forqen does not check GST or other tax compliance. Confirm figures with your accountant."
)


def finance_eyebrow(ctx: BusinessContext | None) -> str:
    """Page eyebrow naming the active business, so it is always clear whose records are shown."""
    return f"Finance AI · {ctx.business.name}" if ctx else "Finance AI"


def can_edit(ctx: BusinessContext) -> bool:
    return ctx.can(Permission.FINANCE_EDIT)


def read_only_notice(ctx: BusinessContext) -> None:
    st.info(
        f"You have view-only access to finance as **{ctx.role.label}**. "
        "Owners and Accountants can import records and manage invoices.",
        icon=":material/lock:",
    )


def demo_banner(services: AppServices, ctx: BusinessContext, state: FinanceDataState, *, key: str) -> None:
    if not state.has_demo:
        return
    notice(
        "The finance records here are synthetic DEMO DATA for a fictional business, not real figures. "
        "Remove them before adding your own records.",
        title="DEMO DATA",
        tone="warning",
    )
    if ctx.business.is_sample:  # a sample is emptied only by deleting it
        from ..sample_ui import SAMPLE_KEEPS

        st.caption(SAMPLE_KEEPS)
    elif can_edit(ctx):
        remove_demo_button(services, ctx, key=key)


def remove_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    with st.popover("Remove demo data", icon=":material/delete:"):
        st.write("This deletes every DEMO DATA record for this business: transactions, invoices, sales orders and the demo "
                 "customers and products. Your own records are not affected.")
        if st.button("Yes, remove demo data", key=f"{key}_confirm_remove_demo", type="primary"):
            with st.spinner("Removing demo data…"):
                remove_demo(services, ctx)
            flash("Demo data removed.")
            st.rerun()


def load_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    """Demo mode: load DEMO DATA here. Normal mode: offer a separate sample business instead."""
    from ..sample_ui import demo_or_sample

    demo_or_sample(services, ctx, key=key, demo_button=lambda: _load_demo_button(services, ctx, key=key))


def _load_demo_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if st.button(
        "Load DEMO DATA",
        key=key,
        icon=":material/science:",
        help="Adds 12 months of synthetic finance and sales records suited to this type of business, all labelled DEMO DATA. "
        "You can remove them at any time.",
    ):
        with st.spinner("Loading demo data…"):
            result = load_demo(services, ctx)
        flash(f"Loaded DEMO DATA: {result.transactions} transactions, {result.invoices} invoices and {result.orders} sales orders.")
        st.rerun()


def demo_block_notice(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    if ctx.business.is_sample:
        from ..sample_ui import sample_notice

        sample_notice("import your own records")
        return
    notice(DEMO_BLOCK_MESSAGE, title="DEMO DATA loaded", tone="warning")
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
        "Date range",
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
    chosen = columns[1].multiselect("Categories", categories, key=cat_key, placeholder="All categories")

    types: list[TransactionType] = []
    if with_types:
        type_key = f"{key}_types"
        _clean_multiselect(type_key, list(TransactionType))
        types = columns[2].multiselect(
            "Transaction types", list(TransactionType), key=type_key, format_func=lambda t: t.label, placeholder="All types"
        )
    return TransactionFilter(start, end, frozenset(chosen), frozenset(types))


def period_label(flt: TransactionFilter) -> str:
    if flt.start and flt.end:
        return f"{flt.start:%d %b %Y} – {flt.end:%d %b %Y}"
    return "All dates"


def money(paise: int, decimals: int | None = None) -> str:
    """At the current money view's precision (wrap figures shown together in forqen.models.money.money_view), or at
    a fixed number of decimals when given (exact amounts such as an invoice's own total)."""
    return format_money(paise) if decimals is None else format_inr(paise, decimals=decimals)


EFFECT_SHORT = {
    ProfitEffect.REVENUE: "+ Revenue",
    ProfitEffect.REVENUE_REDUCTION: "− Revenue",
    ProfitEffect.EXPENSE: "+ Expenses",
    ProfitEffect.EXPENSE_REDUCTION: "− Expenses",
    ProfitEffect.EXCLUDED: "Not in profit",
}


def share_file_button(data: bytes, file_name: str, mime: str, label: str = "Share") -> None:
    """A button that opens the phone's share sheet with the file (Web Share API). Where the browser cannot share files
    (most desktop browsers), it says so and the user downloads instead."""
    encoded = base64.b64encode(data).decode()
    name, kind = json.dumps(file_name), json.dumps(mime)
    components.html(f"""
<button id="share" style="font:14px sans-serif;padding:8px 14px;border-radius:8px;border:1px solid #4338CA;background:#1B1D3F;color:#E0E7FF;cursor:pointer">
{label}</button><span id="msg" style="font:12px sans-serif;color:#9CA3AF;margin-left:8px"></span>
<script>
document.getElementById("share").onclick = async () => {{
  const bytes = Uint8Array.from(atob("{encoded}"), c => c.charCodeAt(0));
  const file = new File([bytes], {name}, {{type: {kind}}});
  if (navigator.canShare && navigator.canShare({{files: [file]}})) {{
    try {{ await navigator.share({{files: [file], title: {name}}}); return; }} catch (e) {{ if (e.name === "AbortError") return; }}
  }}
  document.getElementById("msg").textContent = "Sharing files is not supported here: use the download button.";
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
        st.markdown(f"**Suggested payment links ({len(suggestions)})**")
        st.caption(f"These transactions name one of your {what}s, for no more than is still due. Forqen never links them on its own.")
        editable = can_edit(ctx)
        for s in suggestions[:10]:
            text, link, skip = st.columns([6, 1, 1.4], vertical_alignment="center")
            text.markdown(f"{s.transaction.date:%d %b %Y} · {md(s.transaction.description)} · **{format_inr(s.amount_paise, decimals=2)}**  \n"
                          f"May pay {what} **{md(s.number)}** ({md(s.party)}), "
                          f"{format_inr(s.outstanding_paise, decimals=2)} still due")  # fmt: skip
            if not editable:
                continue
            if link.button("Link", key=f"fq_link_{s.key}", type="primary"):
                try:
                    services.finance.accept_link(ctx, s.kind, s.transaction.id, s.target_id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"Linked {format_inr(s.amount_paise, decimals=2)} to {what} {s.number}.")
                    st.rerun()
            if skip.button("Not this one", key=f"fq_skip_{s.key}"):
                services.finance.dismiss_link(ctx, s.kind, s.transaction.id, s.target_id)
                flash("Suggestion hidden. It will not be shown again.")
                st.rerun()
        if len(suggestions) > 10:
            st.caption(f"{len(suggestions) - 10} more after these.")
