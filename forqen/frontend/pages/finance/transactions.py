"""Saved transactions (exactly as imported) and import history."""

from __future__ import annotations

from forqen.i18n import tr

import pandas as pd
import streamlit as st

from forqen.models.money import rupees_text
from forqen.app_factory import AppServices
from forqen.modules.finance.calculations import compute_totals, filter_transactions
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.modules.finance.money import parse_amount
from forqen.modules.finance.models import DEFAULT_CATEGORY, Transaction, TransactionType, normalise_key
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, page_header, plain_page, section_title
from ...design.formatting import md, timestamp
from ...state import flash, page_link, show_flash
from .common import finance_eyebrow, EFFECT_SHORT, can_edit, demo_banner, filter_bar, money
from ..shell import wants_create


TABLE_ROWS = 1_000  # rows in the on-screen table; the totals and the download cover every matching record


def _table(txns: list[Transaction]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                tr("finance.transactions.date"): t.date,
                tr("finance.transactions.description"): t.description,
                tr("finance.transactions.category"): t.category,
                tr("finance.transactions.type"): t.txn_type.label,
                tr("finance.transactions.effect_on_profit"): str(EFFECT_SHORT[t.txn_type.effect]),
                tr("finance.transactions.amount"): money(t.amount_paise, 2),
                tr("finance.transactions.customer_or_supplier"): t.counterparty,
                tr("finance.transactions.payment_status"): t.payment_status.label,
                tr("finance.transactions.invoice"): t.invoice_number,
                tr("finance.transactions.source"): t.document_name or t.source.label,
                tr("finance.transactions.where_in_source"): t.source_ref,
            }
            for t in txns
        ]
    )


def _csv(txns: list[Transaction]) -> str:
    frame = pd.DataFrame(
        [
            {
                tr("finance.transactions.date"): t.date.strftime("%d/%m/%Y"), tr("finance.transactions.description"): t.description, tr("finance.transactions.category"): t.category,
                tr("finance.transactions.transaction_type"): t.txn_type.label, tr("finance.transactions.amount"): rupees_text(t.amount_paise),
                tr("finance.transactions.customer_or_supplier"): t.counterparty, tr("finance.transactions.payment_status"): t.payment_status.label,
                tr("finance.transactions.invoice_number"): t.invoice_number, tr("finance.transactions.demo_data"): tr("common.yes") if t.is_demo else tr("common.no"),
            }
            for t in txns
        ]
    )  # fmt: skip
    return frame.to_csv(index=False)


def _classify_section(services: AppServices, ctx: BusinessContext, txns: list[Transaction]) -> None:
    pending = [t for t in txns if t.txn_type in (TransactionType.UNCATEGORISED_IN, TransactionType.UNCATEGORISED_OUT)]
    if not pending:
        return
    section_title(tr("finance.transactions.classify_bank_movements"), badge_html=badge(tr("finance.transactions.not_in_profit_yet", pending=len(pending)), "warning"))
    st.caption(tr("finance.transactions.these_came_from_uploaded_statements_without"))  # fmt: skip
    if not can_edit(ctx):
        st.caption(tr("finance.transactions.only_owners_and_accountants_can_classify"))
        return
    in_types = [t.label for t in TransactionType if t.cash_direction == "in"]
    out_types = [t.label for t in TransactionType if t.cash_direction == "out"]
    frame = pd.DataFrame([{"id": t.id, tr("finance.transactions.date"): t.date, tr("finance.transactions.description"): t.description, tr("finance.transactions.money"): tr("finance.transactions.in") if t.txn_type.cash_direction == "in" else tr("finance.transactions.out"),
                           tr("finance.transactions.amount"): money(t.amount_paise, 2), tr("finance.transactions.type"): t.txn_type.label, tr("finance.transactions.category"): t.category} for t in pending])  # fmt: skip
    edited = st.data_editor(
        frame, hide_index=True, width="stretch", key="fq_classify_editor", disabled=["id", tr("finance.transactions.date"), tr("finance.transactions.description"), tr("finance.transactions.money"), tr("finance.transactions.amount")],
        column_config={"id": None, tr("finance.transactions.date"): st.column_config.DateColumn(format="DD MMM YYYY"),
                       tr("finance.transactions.type"): st.column_config.SelectboxColumn(options=sorted(set(in_types + out_types)), required=True)},
    )  # fmt: skip
    changes = [(row, original) for row, original in zip(edited.to_dict("records"), pending, strict=True)
               if row[tr("finance.transactions.type")] != original.txn_type.label or row[tr("finance.transactions.category")] != original.category]  # fmt: skip
    if st.button(tr("finance.transactions.save_classification_s", changes=len(changes)), disabled=not changes, type="primary", icon=":material/save:"):
        saved, problems = 0, []
        for row, original in changes:
            allowed = in_types if original.txn_type.cash_direction == "in" else out_types
            if row[tr("finance.transactions.type")] not in allowed:
                problems.append(tr("finance.transactions.is_the_wrong_direction_for_money", description=original.description[:40], row=row[tr("finance.transactions.type")], lower=row[tr("finance.transactions.money")].lower()))
                continue
            new_type = next(t for t in TransactionType if t.label == row[tr("finance.transactions.type")])
            try:
                services.finance.reclassify_transaction(ctx, original.id, new_type, str(row[tr("finance.transactions.category")] or ""))
                saved += 1
            except ForqenError as exc:
                problems.append(f"{md(original.description[:40])}: {exc.user_message}")
        for problem in problems:
            st.error(problem, icon=":material/error:")
        if saved:
            flash(tr("finance.transactions.classified_transaction_s_the_finance_overvie", saved=saved))
            st.rerun()


def _import_history(services: AppServices, ctx: BusinessContext) -> None:
    batches = services.finance.import_batches(ctx)
    section_title(tr("finance.transactions.import_history"))
    if not batches:
        st.caption(tr("finance.transactions.no_imports_yet"))
        return
    editable = can_edit(ctx)
    for batch in batches:
        with st.container(border=True):
            left, right = st.columns([5, 1], vertical_alignment="center")
            label = f"**{md(batch.source_name)}**" + (tr("finance.transactions.demo_data_2") if batch.is_demo else "")
            left.markdown(label)
            left.caption(
                tr("finance.transactions.of_rows_imported", rows_imported=batch.rows_imported, rows_in_file=batch.rows_in_file, created_at=timestamp(batch.created_at))
                + (tr("finance.transactions.by", created_by=md(batch.created_by)) if batch.created_by else "")
            )
            if editable and not batch.is_demo:
                with right.popover(tr("finance.transactions.delete"), icon=":material/delete:"):
                    st.write(tr("finance.transactions.delete_the_transactions_from_this_import", rows_imported=batch.rows_imported))
                    if st.button(tr("finance.transactions.yes_delete_this_import"), key=f"fin_del_batch_{batch.id}", type="primary"):
                        removed = services.finance.delete_import(ctx, batch.id)
                        flash(tr("finance.transactions.deleted_transactions_from", removed=removed, source_name=md(batch.source_name)))
                        st.rerun()


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    """Add one transaction by hand. The import's checks, duplicate check and activity log apply."""
    types = [TransactionType.INCOME, TransactionType.EXPENSE, *(t for t in TransactionType
                                                               if t not in (TransactionType.INCOME, TransactionType.EXPENSE))]  # fmt: skip
    _, categories = services.finance.filter_options(ctx)
    with st.expander(tr("finance.transactions.add_transaction"), icon=":material/add:", expanded=wants_create("expense")):
        with st.form("fin_add_txn", border=False):
            left, right = st.columns(2)
            when = left.date_input(tr("finance.transactions.date"), value=services.finance.today(), max_value=services.finance.today(), format="DD/MM/YYYY")
            kind = right.selectbox(tr("finance.transactions.type"), types, format_func=lambda t: str(t.label))
            amount = left.number_input(tr("finance.transactions.amount_2"), min_value=0.0, step=1.0, format="%.2f")
            category = right.selectbox(tr("finance.transactions.category"), sorted(set(categories) - {DEFAULT_CATEGORY}), index=None, accept_new_options=True,
                                       placeholder=tr("finance.transactions.choose_or_type_a_new_category"))  # fmt: skip
            description = st.text_input(tr("finance.transactions.description"), max_chars=200, placeholder=tr("finance.transactions.e_g_shop_rent_for_october"))
            counterparty = st.text_input(tr("finance.transactions.customer_or_supplier_optional"), max_chars=120)
            anyway = st.checkbox(tr("finance.transactions.save_it_anyway_if_it_looks"))
            saved = st.form_submit_button(tr("finance.transactions.save_transaction"), type="primary")
        if saved:
            row = {"date": when, "type": kind.label, "amount": str(amount), "category": category or "",
                   "description": description, "counterparty": counterparty}  # fmt: skip
            try:
                services.finance.add_transaction(ctx, row, save_anyway=anyway)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("finance.transactions.transaction_saved_on", label=kind.label, amount=money(parse_amount(str(amount)), 2), when=when))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("finance.transactions.transactions"), tr("finance.transactions.your_records_exactly_as_imported_these"), eyebrow=finance_eyebrow(ctx))
    if ctx is None:
        empty_state(tr("finance.transactions.no_business_selected"), tr("finance.transactions.you_are_not_a_member_of"))
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_txns")
    if can_edit(ctx):
        _add_form(services, ctx)

    txns = services.finance.transactions(ctx)
    if not txns:
        empty_state(tr("finance.transactions.no_transactions_yet"), tr("finance.transactions.add_a_transaction_above_or_import"), glyph="≡")
        page_link("add-data", tr("finance.transactions.import_records"), ":material/upload_file:")
        _import_history(services, ctx)
        return

    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_txns", with_types=True)
    search = st.text_input(tr("finance.transactions.search_description_or_customer_supplier"), key="fin_txn_search", placeholder=tr("finance.transactions.e_g_rent_alpha_retail"))
    shown = filter_transactions(txns, flt)
    if search.strip():
        needle = normalise_key(search)
        shown = [t for t in shown if needle in normalise_key(f"{t.description} {t.counterparty}")]

    totals = compute_totals(shown)
    summary = st.container(horizontal=True, wrap=True, gap="small")
    summary.html(badge(tr("finance.transactions.shown_of_all", shown=f"{len(shown):,}", all=f"{len(txns):,}"), "neutral"))
    summary.html(badge(tr("finance.transactions.revenue_total", amount=money(totals.revenue_paise)), "primary"))
    summary.html(badge(tr("finance.transactions.expenses_total", amount=money(totals.expenses_paise)), "neutral"))
    if shown:
        newest = shown[-TABLE_ROWS:][::-1]  # the totals above cover every matching record; the table lists the newest
        if len(shown) > TABLE_ROWS:
            st.caption(tr("finance.transactions.showing_the_newest_of_matching_transactions", TABLE_ROWS=TABLE_ROWS, shown=len(shown)))  # fmt: skip
        st.dataframe(
            _table(newest),
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(newest), 520),
            column_config={tr("finance.transactions.date"): st.column_config.DateColumn(tr("finance.transactions.date"), format="DD MMM YYYY")},
        )
        st.download_button(
            tr("finance.transactions.download_all_records_csv", shown=len(shown)), lambda: _csv(shown), file_name="forqen_transactions.csv",
            mime="text/csv", icon=":material/download:",
        )  # fmt: skip  (the file is made only when the button is clicked)
    else:
        empty_state(tr("finance.transactions.no_transactions_match"), tr("finance.transactions.change_the_filters_or_search_text"), glyph="⌕")

    _classify_section(services, ctx, txns)
    _import_history(services, ctx)
