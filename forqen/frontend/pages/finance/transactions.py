"""Saved transactions (exactly as imported) and import history."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.models.money import rupees_text
from forqen.app_factory import AppServices
from forqen.modules.finance.calculations import compute_totals, filter_transactions
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.modules.finance.money import parse_amount
from forqen.modules.finance.models import DEFAULT_CATEGORY, Transaction, TransactionType, normalise_key
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, section_title
from ...design.formatting import md, timestamp
from ...state import flash, page_link, show_flash
from .common import finance_eyebrow, EFFECT_SHORT, can_edit, demo_banner, filter_bar, money


TABLE_ROWS = 1_000  # rows in the on-screen table; the totals and the download cover every matching record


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
                "Source": t.document_name or t.source.label,
                "Where in source": t.source_ref,
            }
            for t in txns
        ]
    )


def _csv(txns: list[Transaction]) -> str:
    frame = pd.DataFrame(
        [
            {
                "Date": t.date.strftime("%d/%m/%Y"), "Description": t.description, "Category": t.category,
                "Transaction type": t.txn_type.label, "Amount": rupees_text(t.amount_paise),
                "Customer or supplier": t.counterparty, "Payment status": t.payment_status.label,
                "Invoice number": t.invoice_number, "Demo data": "yes" if t.is_demo else "no",
            }
            for t in txns
        ]
    )  # fmt: skip
    return frame.to_csv(index=False)


def _classify_section(services: AppServices, ctx: BusinessContext, txns: list[Transaction]) -> None:
    pending = [t for t in txns if t.txn_type in (TransactionType.UNCATEGORISED_IN, TransactionType.UNCATEGORISED_OUT)]
    if not pending:
        return
    section_title("Classify bank movements", badge_html=badge(f"{len(pending)} not in profit yet", "warning"))
    st.caption("These came from uploaded statements without a reliable classification, so they are not counted as revenue "
               "or expenses. Choose a type for each one you recognise. Money in can only become a money-in type, and money out "
               "a money-out type.")  # fmt: skip
    if not can_edit(ctx):
        st.caption("Only Owners and Accountants can classify transactions.")
        return
    in_types = [t.label for t in TransactionType if t.cash_direction == "in"]
    out_types = [t.label for t in TransactionType if t.cash_direction == "out"]
    frame = pd.DataFrame([{"id": t.id, "Date": t.date, "Description": t.description, "Money": "In" if t.txn_type.cash_direction == "in" else "Out",
                           "Amount": money(t.amount_paise, 2), "Type": t.txn_type.label, "Category": t.category} for t in pending])  # fmt: skip
    edited = st.data_editor(
        frame, hide_index=True, width="stretch", key="fq_classify_editor", disabled=["id", "Date", "Description", "Money", "Amount"],
        column_config={"id": None, "Date": st.column_config.DateColumn(format="DD MMM YYYY"),
                       "Type": st.column_config.SelectboxColumn(options=sorted(set(in_types + out_types)), required=True)},
    )  # fmt: skip
    changes = [(row, original) for row, original in zip(edited.to_dict("records"), pending, strict=True)
               if row["Type"] != original.txn_type.label or row["Category"] != original.category]  # fmt: skip
    if st.button(f"Save {len(changes)} classification(s)", disabled=not changes, type="primary", icon=":material/save:"):
        saved, problems = 0, []
        for row, original in changes:
            allowed = in_types if original.txn_type.cash_direction == "in" else out_types
            if row["Type"] not in allowed:
                problems.append(f"{original.description[:40]}: “{row['Type']}” is the wrong direction for money {row['Money'].lower()}.")
                continue
            new_type = next(t for t in TransactionType if t.label == row["Type"])
            try:
                services.finance.reclassify_transaction(ctx, original.id, new_type, str(row["Category"] or ""))
                saved += 1
            except ForqenError as exc:
                problems.append(f"{md(original.description[:40])}: {exc.user_message}")
        for problem in problems:
            st.error(problem, icon=":material/error:")
        if saved:
            flash(f"Classified {saved} transaction(s). The Finance overview and Metrics Center now include them.")
            st.rerun()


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
            label = f"**{md(batch.source_name)}**" + ("  ·  DEMO DATA" if batch.is_demo else "")
            left.markdown(label)
            left.caption(
                f"{batch.rows_imported:,} of {batch.rows_in_file:,} rows imported · {timestamp(batch.created_at)}"
                + (f" · by {md(batch.created_by)}" if batch.created_by else "")
            )
            if editable and not batch.is_demo:
                with right.popover("Delete", icon=":material/delete:"):
                    st.write(f"Delete the {batch.rows_imported:,} transactions from this import? Linked invoice payments are removed too.")
                    if st.button("Yes, delete this import", key=f"fin_del_batch_{batch.id}", type="primary"):
                        removed = services.finance.delete_import(ctx, batch.id)
                        flash(f"Deleted {removed:,} transactions from {md(batch.source_name)}.")
                        st.rerun()


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    """Add one transaction by hand. The import's checks, duplicate check and activity log apply."""
    types = [TransactionType.INCOME, TransactionType.EXPENSE, *(t for t in TransactionType
                                                               if t not in (TransactionType.INCOME, TransactionType.EXPENSE))]  # fmt: skip
    _, categories = services.finance.filter_options(ctx)
    with st.expander("Add transaction", icon=":material/add:"):
        with st.form("fin_add_txn", border=False):
            left, right = st.columns(2)
            when = left.date_input("Date", value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
            kind = right.selectbox("Type", types, format_func=lambda t: t.label)
            amount = left.number_input("Amount (₹)", min_value=0.0, step=1.0, format="%.2f")
            category = right.selectbox("Category", sorted(set(categories) - {DEFAULT_CATEGORY}), index=None, accept_new_options=True,
                                       placeholder="Choose or type a new category")  # fmt: skip
            description = st.text_input("Description", max_chars=200, placeholder="e.g. Shop rent for October")
            counterparty = st.text_input("Customer or supplier (optional)", max_chars=120)
            anyway = st.checkbox("Save it anyway if it looks like a duplicate")
            saved = st.form_submit_button("Save transaction", type="primary")
        if saved:
            row = {"date": when, "type": kind.label, "amount": f"{amount:.2f}", "category": category or "",
                   "description": description, "counterparty": counterparty}  # fmt: skip
            try:
                services.finance.add_transaction(ctx, row, save_anyway=anyway)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Transaction saved: {kind.label}, {money(parse_amount(f"{amount:.2f}"), 2)} on {when:%d %b %Y}.")
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Transactions", "Your records exactly as imported. These are the values every calculation uses.", eyebrow=finance_eyebrow(ctx))
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_txns")
    if can_edit(ctx):
        _add_form(services, ctx)

    txns = services.finance.transactions(ctx)
    if not txns:
        empty_state("No transactions yet", "Add a transaction above, or import a CSV or Excel file.", glyph="≡")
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
        newest = shown[-TABLE_ROWS:][::-1]  # the totals above cover every matching record; the table lists the newest
        if len(shown) > TABLE_ROWS:
            st.caption(f"Showing the newest {TABLE_ROWS:,} of {len(shown):,} matching transactions. Narrow the dates or "
                       "search, or download them all.")  # fmt: skip
        st.dataframe(
            _table(newest),
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(newest), 520),
            column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY")},
        )
        st.download_button(
            f"Download all {len(shown):,} records (CSV)", lambda: _csv(shown), file_name="forqen_transactions.csv",
            mime="text/csv", icon=":material/download:",
        )  # fmt: skip  (the file is made only when the button is clicked)
    else:
        empty_state("No transactions match", "Change the filters or search text.", glyph="⌕")

    _classify_section(services, ctx, txns)
    _import_history(services, ctx)
