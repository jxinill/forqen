"""Purchases: what was bought, from whom and at what cost, and the purchase import (upload → map → review → save)."""

from __future__ import annotations

from forqen.models.wording import quantity_noun

from forqen.i18n import tr



import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.models.money import money_view
from forqen.models.parties import SupplierDraft
from forqen.modules.inventory.importer import ImportKind, InventoryParseOptions, RecordStatus, validate_purchase_rows
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, plain_page, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .bill_photo import add_from_photo, paid_now_choice
from .common import can_edit, demo_banner, inventory_eyebrow, money, qty
from .upload import upload_and_map
from ..shell import wants_create

KEY = "inv_purchases"


def _purchases(services: AppServices, ctx: BusinessContext) -> None:
    purchases = services.inventory.purchases(ctx)
    section_title(tr("inventory.purchases.purchases", purchases=len(purchases)))
    if not purchases:
        empty_state(tr("inventory.purchases.no_purchases_yet"), tr("inventory.purchases.import_a_purchase_file_to_record"), glyph="▦")
        return
    with money_view(p.total_paise for p in purchases):
        st.dataframe(pd.DataFrame([{tr("inventory.purchases.date"): p.purchase_date, tr("inventory.purchases.supplier"): p.supplier_name or "—", tr("inventory.purchases.reference"): p.reference or "—",
                                    tr("inventory.purchases.lines"): len(p.lines), tr("inventory.purchases.total"): money(p.total_paise),
                                    tr("inventory.purchases.payment"): tr("inventory.purchases.on_credit") if p.on_credit else tr("inventory.purchases.paid_now")} for p in purchases[:1000]]),
                     hide_index=True, width="stretch")  # fmt: skip
    with st.expander(tr("inventory.purchases.purchase_lines"), icon=":material/list_alt:"):
        rows = [{tr("inventory.purchases.date"): p.purchase_date, tr("inventory.purchases.reference"): p.reference or "—", tr("inventory.purchases.product"): line.product_name,
                 tr("inventory.purchases.quantity"): quantity_noun(qty(line.quantity), line.unit.label), tr("inventory.purchases.unit_cost"): money(line.unit_cost_paise),
                 tr("inventory.purchases.line_total"): money(line.line_total_paise), tr("inventory.purchases.batch"): line.batch_ref or "—",
                 tr("inventory.purchases.expiry"): f"{line.expiry_date:%d %b %Y}" if line.expiry_date else "—"} for p in purchases[:300] for line in p.lines]  # fmt: skip
        with money_view(r for p in purchases[:300] for line in p.lines for r in (line.unit_cost_paise, line.line_total_paise)):
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _previous_imports(services: AppServices, ctx: BusinessContext) -> None:
    batches = [b for b in services.inventory.import_batches(ctx) if not b.is_demo and b.kind == "purchases"]
    if not batches:
        return
    section_title(tr("inventory.purchases.previous_purchase_imports"))
    for batch in batches:
        cols = st.columns([4, 1])
        cols[0].markdown(tr("inventory.purchases.purchases_2", source_name=md(batch.source_name), records_imported=batch.records_imported, created_at=batch.created_at[:10]))
        if can_edit(ctx) and cols[1].button(tr("inventory.purchases.delete"), key=f"{KEY}_del_{batch.id}", icon=":material/delete:"):
            removed = services.inventory.delete_import(ctx, batch.id)
            flash(tr("inventory.purchases.deleted_purchases_from", removed=removed, source_name=md(batch.source_name)))
            st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("inventory.purchases.import_purchases"))
    st.markdown(tr("inventory.purchases.one_row_per_purchase_line_purchase"))  # fmt: skip
    staged = upload_and_map(ImportKind.PURCHASES, key=KEY)
    if staged is None:
        return
    uploaded, table, rows, date_format = staged
    report = validate_purchase_rows(rows, InventoryParseOptions(date_format, services.inventory.today()),
                                    existing_fingerprints=services.inventory.purchase_fingerprints(ctx),
                                    known_products=services.inventory.known_products(ctx),
                                    known_suppliers=services.inventory.supplier_names(ctx))  # fmt: skip
    section_title(tr("inventory.purchases.review"))
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric(tr("inventory.purchases.purchases_ready"), f"{report.count(RecordStatus.READY):,}", border=True)
    m.metric(tr("inventory.purchases.duplicates_skipped"), f"{report.count(RecordStatus.DUPLICATE):,}", border=True)
    m.metric(tr("inventory.purchases.errors_skipped"), f"{report.count(RecordStatus.ERROR):,}", border=True)
    m.metric(tr("inventory.purchases.total_to_add"), money(sum(c.draft.total_paise for c in report.ready)), border=True)
    problems = [c for c in report.purchases if c.status is not RecordStatus.READY]
    if problems:
        with st.expander(tr("inventory.purchases.skipped_purchases", problems=len(problems)), icon=":material/report:"):
            st.dataframe(pd.DataFrame([{tr("inventory.purchases.file_rows"): ", ".join(map(str, c.rows)), tr("inventory.purchases.status"): c.status.label, tr("inventory.purchases.why"): " ".join(c.messages)}
                                       for c in problems]), hide_index=True, width="stretch")  # fmt: skip
    confirm_new = True
    if report.needs_confirmation:
        section_title(tr("inventory.purchases.new_products_and_suppliers"))
        st.caption(tr("inventory.purchases.names_are_compared_ignoring_capital_letters"))  # fmt: skip
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(tr("inventory.purchases.new_products_created_as_stock_items", new_products=len(report.new_products)))
            if report.new_products:
                st.dataframe(pd.DataFrame([{tr("inventory.purchases.product"): p.name, tr("inventory.purchases.unit"): p.unit.label} for p in report.new_products]), hide_index=True)
        with c2:
            st.markdown(tr("inventory.purchases.new_suppliers", new_suppliers=len(report.new_suppliers)))
            if report.new_suppliers:
                st.dataframe(pd.DataFrame({tr("inventory.purchases.supplier"): report.new_suppliers}), hide_index=True)
        with c3:
            st.markdown(tr("inventory.purchases.start_tracking_stock", start_tracking=len(report.start_tracking)))
            if report.start_tracking:
                st.caption(tr("inventory.purchases.existing_products_you_sell_that_do"))  # fmt: skip
                st.dataframe(pd.DataFrame({tr("inventory.purchases.product"): report.start_tracking}), hide_index=True)
        confirm_new = st.checkbox(tr("inventory.purchases.i_have_reviewed_these_create_the"), key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip
    if not report.ready:
        st.info(tr("inventory.purchases.nothing_to_import_every_purchase_is"), icon=":material/info:")
        return
    confirmed = st.checkbox(tr("inventory.purchases.i_have_reviewed_these_purchases", ready=len(report.ready)), key=f"{KEY}_confirm_{table.file_sha256[:8]}")
    if st.button(tr("inventory.purchases.import_purchases_2", ready=len(report.ready)), type="primary", disabled=not (confirmed and confirm_new),
                 key=f"{KEY}_go", icon=":material/upload:"):  # fmt: skip
        try:
            result = services.inventory.import_purchases(ctx, report, source_name=uploaded.name, file_sha256=table.file_sha256,
                                                         confirmed=confirm_new and report.needs_confirmation)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("inventory.purchases.imported_purchases_from", purchases=result.purchases, name=md(uploaded.name)))
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()


def _cell(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _payments_panel(services: AppServices, ctx: BusinessContext) -> None:
    """Purchases paid now whose money is not in Finance yet. Each offer is the owner's to accept: a purchase is never counted twice."""
    waiting, matches = services.inventory.cash_without_expense(ctx), services.inventory.payment_suggestions(ctx)
    if not waiting and not matches:
        return
    with st.expander(tr("inventory.purchases.payments_to_settle", value=len(waiting) + len(matches)), icon=":material/payments:"):
        for p in waiting:
            left, right = st.columns([3, 1], vertical_alignment="center")
            left.markdown(tr("inventory.purchases.paid_in_cash", purchase_date=p.purchase_date, value=md(p.supplier_name or tr("inventory.purchases.no_supplier")), amount_paid_paise=money(p.amount_paid_paise)))
            if right.button(tr("inventory.purchases.record_the_expense_in_finance"), key=f"inv_cash_{p.id}"):
                _settle(lambda x=p.id: services.inventory.record_cash_expense(ctx, x), tr("inventory.purchases.the_expense_is_in_finance"))
        for p, t in matches:
            st.markdown(tr("inventory.purchases.paid_by_bank_may_be_this", purchase_date=p.purchase_date, value=md(p.supplier_name or tr("inventory.purchases.no_supplier")), amount_paid_paise=money(p.amount_paid_paise), day=t.day, description=md(t.description)))
            left, right = st.columns(2)
            if left.button(tr("inventory.purchases.link_it"), key=f"inv_paylink_{p.id}_{t.id}", type="primary"):
                _settle(lambda x=p.id, y=t.id: services.inventory.link_payment(ctx, x, y), tr("inventory.purchases.linked_the_purchase_is_counted_once"))
            if right.button(tr("inventory.purchases.not_this"), key=f"inv_payno_{p.id}_{t.id}"):
                _settle(lambda x=p.id, y=t.id: services.inventory.reject_payment(ctx, x, y), tr("inventory.purchases.noted"))


def _settle(action, message: str) -> None:
    try:
        action()
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    else:
        flash(message)
        st.rerun()


def _add_form(services: AppServices, ctx: BusinessContext) -> None:
    """Add one purchase by hand. The purchase import's checks, duplicate check and activity log apply; new products
    and suppliers typed here are added to the lists."""
    with st.expander(tr("inventory.purchases.add_purchase"), icon=":material/add:", expanded=wants_create("purchase")):
        st.caption(tr("inventory.purchases.enter_the_unit_cost_on_that", ctx=services.inventory.stock_cost_rule(ctx)))
        credit = st.radio(tr("inventory.purchases.payment"), [tr("inventory.purchases.paid_now"), tr("inventory.purchases.on_credit")], horizontal=True, key="inv_add_payment",
                          help=tr("inventory.purchases.on_credit_finance_gets_a_supplier")) == tr("inventory.purchases.on_credit")  # fmt: skip
        method, expense = ("", False) if credit else paid_now_choice("inv_add_method")
        with st.form("inv_add_purchase", border=False):
            left, right = st.columns(2)
            when = left.date_input(tr("inventory.purchases.date"), value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
            supplier = right.text_input(tr("inventory.purchases.supplier") if credit else tr("inventory.purchases.supplier_optional"), max_chars=120)
            reference = left.text_input(tr("inventory.purchases.bill_number_optional"), max_chars=60)
            due = right.date_input(tr("inventory.purchases.due_date_optional"), value=None, format="DD/MM/YYYY",
                                   help=tr("inventory.purchases.empty_suggested_from_the_supplier_s")) if credit else None  # fmt: skip
            lines = st.data_editor(pd.DataFrame({tr("inventory.purchases.product"): [""], tr("inventory.purchases.quantity"): [1.0], tr("inventory.purchases.unit_cost_in_rupees"): [0.0], tr("inventory.purchases.batch_optional"): [""],
                                                 tr("inventory.purchases.expiry_date_dd_mm_yyyy_optional"): [""]}), num_rows="dynamic",
                                   hide_index=True, width="stretch", key="inv_add_lines")  # fmt: skip
            st.caption(tr("inventory.purchases.batch_and_expiry_date_are_for"))
            saved = st.form_submit_button(tr("inventory.purchases.save_purchase"), type="primary")
        if saved:
            rows = [{"date": when, "supplier": supplier, "reference": reference, "product": _cell(r[tr("inventory.purchases.product")]),
                     "quantity": _cell(r[tr("inventory.purchases.quantity")]), "unit_cost": _cell(r[tr("inventory.purchases.unit_cost_in_rupees")]),
                     "batch": _cell(r[tr("inventory.purchases.batch_optional")]), "expiry": _cell(r[tr("inventory.purchases.expiry_date_dd_mm_yyyy_optional")])}
                    for r in lines.to_dict("records") if _cell(r[tr("inventory.purchases.product")])]  # fmt: skip
            try:
                result = services.inventory.add_purchase(ctx, rows, on_credit=credit, due_date=due, payment_method=method, record_expense=expense)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                added = [*result.new_products, *result.new_suppliers]
                flash(tr("inventory.purchases.purchase_saved_for", when=when) + (tr("inventory.purchases.on_credit_the_bill_is_in") if credit else ".")
                      + (tr("inventory.purchases.added_to_your_lists", added=', '.join(added)) if added else ""))  # fmt: skip
                st.rerun()


def _add_supplier_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander(tr("inventory.purchases.add_supplier"), icon=":material/local_shipping:"):
        with st.form("inv_add_supplier", border=False, clear_on_submit=True):
            name = st.text_input(tr("inventory.purchases.supplier_name"), max_chars=120)
            saved = st.form_submit_button(tr("inventory.purchases.save_supplier"), type="primary")
        if saved:
            try:
                services.parties.create_supplier(ctx, SupplierDraft(name))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("inventory.purchases.supplier_added", strip=name.strip()))
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    plain_page()  # a table heavy page: calm, plain background
    page_header(tr("inventory.purchases.purchases_3"), tr("inventory.purchases.what_you_bought_from_whom_and"), eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info(tr("inventory.purchases.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    if not can_edit(ctx):
        st.info(tr("inventory.purchases.you_have_view_only_access_to", label=ctx.role.label),
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice(tr("inventory.purchases.import_your_own"))
    elif services.inventory.data_state(ctx).has_demo:
        notice(tr("inventory.purchases.this_business_has_demo_data_remove"), title=tr("inventory.purchases.demo_data_loaded"), tone="warning")
    else:
        _payments_panel(services, ctx)
        add_from_photo(services, ctx)
        _add_form(services, ctx)
        _add_supplier_form(services, ctx)
        _import(services, ctx)
        _previous_imports(services, ctx)
    _purchases(services, ctx)
