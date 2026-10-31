"""CA pack: choose a month, quarter or financial year and download the workbook and PDF cover for the business's
accountant. Owner and Accountant only. What the pack holds and its rules: forqen/modules/finance/ca_pack.py."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.models.money import money_view
from forqen.modules.finance.ca_pack import CHECK_SECTIONS, DISCLAIMER, NOT_RECORDED, PackPeriod, PeriodKind, period_from
from forqen.modules.finance.ca_pack_files import SHEETS
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ...state import show_flash
from .common import finance_eyebrow, money, share_file_button

KEY = "fin_capack"


def _choose_period(services: AppServices, ctx: BusinessContext) -> PackPeriod:
    """Month, quarter or financial year; a link from the assistant (?kind=month&start=2026-09-01) preselects one."""
    linked = period_from(st.query_params.get("kind"), st.query_params.get("start"), ctx.business.fy_start_month)
    kinds = list(PeriodKind)
    kind = st.radio("Period", kinds, index=kinds.index(linked.kind) if linked else 0, format_func=lambda k: k.label, horizontal=True,
                    key=f"{KEY}_kind")  # fmt: skip
    options = services.ca_pack.periods(ctx, kind)
    if linked and linked.kind is kind and linked not in options and linked.start <= services.ca_pack.today():
        options = sorted([*options, linked], key=lambda p: p.start, reverse=True)
    default = options.index(linked) if linked in options else (1 if kind is PeriodKind.MONTH and len(options) > 1 else 0)
    return options[st.selectbox(f"Which {kind.label.lower()}", range(len(options)), index=default, format_func=lambda n: options[n].label,
                                key=f"{KEY}_{kind}_period")]  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("CA pack", "Every finance record of a month, quarter or financial year, in one workbook for your accountant.",
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    if not ctx.can(Permission.FINANCE_PACK):
        notice(f"Only the Owner and Accountants can download the CA pack. Your role here is {ctx.role.label}.", title="Not available",
               tone="neutral")  # fmt: skip
        return
    notice(DISCLAIMER, title="For your CA", tone="neutral")
    period = _choose_period(services, ctx)
    try:
        pack = services.ca_pack.build(ctx, period)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return

    if pack.is_partial:
        st.caption(f"This {period.kind.label.lower()} is not over: figures at period end are as of today, {pack.as_of:%d %b %Y}.")
    tiles = [("Revenue received", pack.revenue_paise), ("Expenses", pack.expenses_paise), ("Net profit", pack.net_profit_paise),
             ("Receivables at period end", pack.receivables_paise), ("Payables at period end", pack.payables_paise),
             ("Stock value at cost", pack.stock.total_value_paise if pack.stock else None)]  # fmt: skip
    with money_view(v for _, v in tiles if v is not None):
        for row in (tiles[:3], tiles[3:]):  # two rows of three: lakh and crore amounts need the width
            for col, (label, value) in zip(st.columns(3), row, strict=True):
                col.metric(label, "Not tracked" if value is None else money(value), border=True)
    st.caption(f"{len(pack.transactions)} transactions · {len(pack.sales)} invoices · {len(pack.purchases)} supplier bills in the period. "
               f"Tax is shown only where it was recorded; the rest says “{NOT_RECORDED}”.")  # fmt: skip

    section_title("Things to check")
    st.dataframe(pd.DataFrame([{"Check": section, "Items": len(pack.checks.get(section, ()))} for section in CHECK_SECTIONS]),
                 hide_index=True, width="stretch")  # fmt: skip
    if any(r.difference for r in pack.reconciliation):  # never expected: shown so it cannot go unnoticed
        st.error("Some totals in the pack do not match the app's own figures: see the Reconciliation sheet.", icon=":material/error:")
    else:
        st.caption(f"Reconciliation: all {len(pack.reconciliation)} headline totals match the app's own Finance figures.")

    section_title("Download")
    st.caption("A ZIP with the workbook (" + ", ".join(SHEETS) + ") and a one-page PDF cover. Each download is recorded in the "
               "activity log.")  # fmt: skip
    ready_key = f"{KEY}_ready"
    ready = st.session_state.get(ready_key)
    if ready and ready[0] != (ctx.business.id, period):
        ready = None
    if ready is None:
        if st.button("Prepare the CA pack", type="primary", icon=":material/folder_zip:", key=f"{KEY}_prepare"):
            try:
                name, data = services.ca_pack.download(ctx, period)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return
            st.session_state[ready_key] = ((ctx.business.id, period), name, data)
            st.rerun()  # show the download in place of the Prepare button
    if ready is not None:
        _, name, data = ready
        a, b = st.columns(2)
        a.download_button(f"Download {name}", data, file_name=name, mime="application/zip", icon=":material/download:", type="primary",
                          key=f"{KEY}_download")  # fmt: skip
        with b:
            share_file_button(data, name, "application/zip", "Share")
        st.caption(f"Prepared for {md(period.label)}. On a phone, Share opens the share sheet; elsewhere use Download.")


__all__ = ["render"]
