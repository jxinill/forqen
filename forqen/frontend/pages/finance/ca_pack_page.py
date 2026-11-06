"""CA pack: choose a month, quarter or financial year and download the workbook and PDF cover for the business's
accountant. Owner and Accountant only. What the pack holds and its rules: forqen/modules/finance/ca_pack.py."""

from __future__ import annotations

from forqen.i18n import tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.models.money import money_view
from forqen.modules.finance.ca_pack import CHECK_SECTIONS, DISCLAIMER, NOT_RECORDED, PackPeriod, PeriodKind, period_from
from forqen.modules.finance.ca_pack_files import SHEETS
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ...design.formatting import md
from ...state import show_flash
from .common import finance_eyebrow, money, share_file_button

KEY = "fin_capack"


def _choose_period(services: AppServices, ctx: BusinessContext) -> PackPeriod:
    """Month, quarter or financial year; a link from the assistant (?kind=month&start=2026-09-01) preselects one."""
    linked = period_from(st.query_params.get("kind"), st.query_params.get("start"), ctx.business.fy_start_month)
    kinds = list(PeriodKind)
    kind = st.radio(tr("finance.ca_pack_page.period"), kinds, index=kinds.index(linked.kind) if linked else 0, format_func=lambda k: str(k.label), horizontal=True,
                    key=f"{KEY}_kind")  # fmt: skip
    options = services.ca_pack.periods(ctx, kind)
    if linked and linked.kind is kind and linked not in options and linked.start <= services.ca_pack.today():
        options = sorted([*options, linked], key=lambda p: p.start, reverse=True)
    default = options.index(linked) if linked in options else (1 if kind is PeriodKind.MONTH and len(options) > 1 else 0)
    return options[st.selectbox(tr("finance.ca_pack_page.which", lower=kind.label.lower()), range(len(options)), index=default, format_func=lambda n: str(options[n].label),
                                key=f"{KEY}_{kind}_period")]  # fmt: skip


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("finance.ca_pack_page.ca_pack"), tr("finance.ca_pack_page.every_finance_record_of_a_month"),
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state(tr("finance.ca_pack_page.no_business_selected"), tr("finance.ca_pack_page.you_are_not_a_member_of"))
        return
    show_flash()
    if not ctx.can(Permission.FINANCE_PACK):
        notice(tr("finance.ca_pack_page.only_the_owner_and_accountants_can", label=ctx.role.label), title=tr("finance.ca_pack_page.not_available"),
               tone="neutral")  # fmt: skip
        return
    notice(str(DISCLAIMER), title=tr("finance.ca_pack_page.for_your_ca"), tone="neutral")
    period = _choose_period(services, ctx)
    try:
        pack = services.ca_pack.build(ctx, period)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return

    if pack.is_partial:
        st.caption(tr("finance.ca_pack_page.this_is_not_over_figures_at", lower=period.kind.label.lower(), as_of=pack.as_of))
    tiles = [(tr("finance.ca_pack_page.revenue_received"), pack.revenue_paise), (tr("finance.ca_pack_page.expenses"), pack.expenses_paise), (tr("finance.ca_pack_page.net_profit"), pack.net_profit_paise),
             (tr("finance.ca_pack_page.receivables_at_period_end"), pack.receivables_paise), (tr("finance.ca_pack_page.payables_at_period_end"), pack.payables_paise),
             (tr("finance.ca_pack_page.stock_value_at_cost"), pack.stock.total_value_paise if pack.stock else None)]  # fmt: skip
    with money_view(v for _, v in tiles if v is not None):
        for row in (tiles[:3], tiles[3:]):  # two rows of three: lakh and crore amounts need the width
            for col, (label, value) in zip(st.columns(3), row, strict=True):
                col.metric(label, tr("finance.ca_pack_page.not_tracked") if value is None else money(value), border=True)
    st.caption(tr("finance.ca_pack_page.transactions_invoices_supplier_bills_in_the", transactions=len(pack.transactions), sales=len(pack.sales), purchases=len(pack.purchases), NOT_RECORDED=NOT_RECORDED))  # fmt: skip

    section_title(tr("finance.ca_pack_page.things_to_check"))
    st.dataframe(pd.DataFrame([{tr("finance.ca_pack_page.check"): str(section), tr("finance.ca_pack_page.items"): len(pack.checks.get(section, ()))} for section in CHECK_SECTIONS]),
                 hide_index=True, width="stretch")  # fmt: skip
    if any(r.difference for r in pack.reconciliation):  # never expected: shown so it cannot go unnoticed
        st.error(tr("finance.ca_pack_page.some_totals_in_the_pack_do"), icon=":material/error:")
    else:
        st.caption(tr("finance.ca_pack_page.reconciliation_all_headline_totals_match_the", reconciliation=len(pack.reconciliation)))

    section_title(tr("finance.ca_pack_page.download"))
    st.caption(tr("finance.ca_pack_page.a_zip_with_the_workbook") + ", ".join(SHEETS) + tr("finance.ca_pack_page.and_a_one_page_pdf_cover"))  # fmt: skip
    ready_key = f"{KEY}_ready"
    ready = st.session_state.get(ready_key)
    if ready and ready[0] != (ctx.business.id, period):
        ready = None
    if ready is None:
        if st.button(tr("finance.ca_pack_page.prepare_the_ca_pack"), type="primary", icon=":material/folder_zip:", key=f"{KEY}_prepare"):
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
        a.download_button(tr("finance.ca_pack_page.download_2", name=name), data, file_name=name, mime="application/zip", icon=":material/download:", type="primary",
                          key=f"{KEY}_download")  # fmt: skip
        with b:
            share_file_button(data, name, "application/zip", tr("finance.ca_pack_page.share"))
        st.caption(tr("finance.ca_pack_page.prepared_for_on_a_phone_share", label=md(period.label)))


__all__ = ["render"]
