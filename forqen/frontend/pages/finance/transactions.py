"""Saved transactions (exactly as imported) and import history."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.finance.calculations import compute_totals, filter_transactions
from forqen.modules.finance.models import Transaction, normalise_key
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, section_title
from ...design.formatting import timestamp
from ...state import flash, page_link, show_flash
from .common import finance_eyebrow, EFFECT_SHORT, can_edit, demo_banner, filter_bar, money


def _table(txns: list[Transaction]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Date": t.date,
                "Description": t.description,
                "Category": t.category,
                "Type": t.txn_type.label,
                "Effect on profit": EFFECT_SHORT[t.txn_type.effect],
                "Amount": money(t.amount_paise, 2),
                "Customer or supplier": t.counterparty,
                "Payment status": t.payment_status.label,
                "Invoice": t.invoice_number,
                "Source": t.source.label,
            }
            for t in txns
        ]
    )


def _csv(txns: list[Transaction]) -> str:
    frame = pd.DataFrame(
        [
            {
                "Date": t.date.strftime("%d/%m/%Y"), "Description": t.description, "Category": t.category,
                "Transaction type": t.txn_type.label, "Amount": f"{t.amount_paise / 100:.2f}",
                "Customer or supplier": t.counterparty, "Payment status": t.payment_status.label,
                "Invoice number": t.invoice_number, "Demo data": "yes" if t.is_demo else "no",
            }
            for t in txns
        ]
    )  # fmt: skip
    return frame.to_csv(index=False)


def _import_history(services: AppServices, ctx: BusinessContext) -> None:
    batches = services.finance.import_batches(ctx)
    section_title("Import history")
    if not batches:
        st.caption("No imports yet.")
        return
    editable = can_edit(ctx)
    for batch in batches:
        with st.container(border=True):
            left, right = st.columns([5, 1], vertical_alignment="center")
            label = f"**{batch.source_name}**" + ("  ·  DEMO DATA" if batch.is_demo else "")
            left.markdown(label)
            left.caption(
                f"{batch.rows_imported:,} of {batch.rows_in_file:,} rows imported · {timestamp(batch.created_at)}"
                + (f" · by {batch.created_by}" if batch.created_by else "")
            )
            if editable and not batch.is_demo:
                with right.popover("Delete", icon=":material/delete:"):
                    st.write(f"Delete the {batch.rows_imported:,} transactions from this import? Linked invoice payments are removed too.")
                    if st.button("Yes, delete this import", key=f"fin_del_batch_{batch.id}", type="primary"):
                        removed = services.finance.delete_import(ctx, batch.id)
                        flash(f"Deleted {removed:,} transactions from {batch.source_name}.")
                        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Transactions", "Your records exactly as imported. These are the values every calculation uses.", eyebrow=finance_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_txns")

    txns = services.finance.transactions(ctx)
    if not txns:
        empty_state("No transactions yet", "Import a CSV or Excel file to see your records here.", glyph="≡")
        page_link("finance-import", "Import records", ":material/upload_file:")
        _import_history(services, ctx)
        return

    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_txns", with_types=True)
    search = st.text_input("Search description or customer/supplier", key="fin_txn_search", placeholder="e.g. rent, Alpha Retail")
    shown = filter_transactions(txns, flt)
    if search.strip():
        needle = normalise_key(search)
        shown = [t for t in shown if needle in normalise_key(f"{t.description} {t.counterparty}")]

    totals = compute_totals(shown)
    summary = st.container(horizontal=True, wrap=True, gap="small")
    summary.html(badge(f"{len(shown):,} of {len(txns):,} transactions", "neutral"))
    summary.html(badge(f"Revenue {money(totals.revenue_paise)}", "primary"))
    summary.html(badge(f"Expenses {money(totals.expenses_paise)}", "neutral"))
    if shown:
        st.dataframe(
            _table(shown),
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(shown), 520),
            column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")},
        )
        st.download_button(
            "Download these records (CSV)", _csv(shown), file_name="forqen_transactions.csv", mime="text/csv",
            icon=":material/download:",
        )  # fmt: skip
    else:
        empty_state("No transactions match", "Change the filters or search text.", glyph="⌕")

    _import_history(services, ctx)
