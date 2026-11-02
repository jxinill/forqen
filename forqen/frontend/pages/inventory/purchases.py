"""Purchases: what was bought, from whom and at what cost, and the purchase import (upload → map → review → save)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.models.money import money_view
from forqen.models.parties import SupplierDraft
from forqen.modules.inventory.importer import ImportKind, InventoryParseOptions, RecordStatus, validate_purchase_rows
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ..sample_ui import sample_notice
from ...design.formatting import md
from ...state import flash, show_flash
from .bill_photo import add_from_photo, paid_now_choice
from .common import can_edit, demo_banner, inventory_eyebrow, money, qty
from .upload import upload_and_map

KEY = "inv_purchases"


def _purchases(services: AppServices, ctx: BusinessContext) -> None:
    purchases = services.inventory.purchases(ctx)
    section_title(f"Purchases ({len(purchases):,})")
    if not purchases:
        empty_state("No purchases yet", "Import a purchase file to record what you bought, from whom and at what cost.", glyph="▦")
        return
    with money_view(p.total_paise for p in purchases):
        st.dataframe(pd.DataFrame([{"Date": p.purchase_date, "Supplier": p.supplier_name or "—", "Reference": p.reference or "—",
                                    "Lines": len(p.lines), "Total": money(p.total_paise),
                                    "Payment": "On credit" if p.on_credit else "Paid now"} for p in purchases[:1000]]),
                     hide_index=True, width="stretch")  # fmt: skip
    with st.expander("Purchase lines", icon=":material/list_alt:"):
        rows = [{"Date": p.purchase_date, "Reference": p.reference or "—", "Product": line.product_name,
                 "Quantity": qty(line.quantity) + f" {line.unit.label}", "Unit cost": money(line.unit_cost_paise),
                 "Line total": money(line.line_total_paise), "Batch": line.batch_ref or "—",
                 "Expiry": f"{line.expiry_date:%d %b %Y}" if line.expiry_date else "—"} for p in purchases[:300] for line in p.lines]  # fmt: skip
        with money_view(r for p in purchases[:300] for line in p.lines for r in (line.unit_cost_paise, line.line_total_paise)):
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _previous_imports(services: AppServices, ctx: BusinessContext) -> None:
    batches = [b for b in services.inventory.import_batches(ctx) if not b.is_demo and b.kind == "purchases"]
    if not batches:
        return
    section_title("Previous purchase imports")
    for batch in batches:
        cols = st.columns([4, 1])
        cols[0].markdown(f"**{md(batch.source_name)}** · {batch.records_imported:,} purchases · {batch.created_at[:10]}")
        if can_edit(ctx) and cols[1].button("Delete", key=f"{KEY}_del_{batch.id}", icon=":material/delete:"):
            removed = services.inventory.delete_import(ctx, batch.id)
            flash(f"Deleted {removed} purchases from {md(batch.source_name)}.")
            st.rerun()


def _import(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Import purchases")
    st.markdown("One row per purchase line: **purchase reference**, **date**, **supplier**, **product**, **quantity** and "
                "**unit cost** (optional line total, unit, batch reference and expiry date). Rows with the same reference form one "
                "purchase, whose total is the sum of its lines.")  # fmt: skip
    staged = upload_and_map(ImportKind.PURCHASES, key=KEY)
    if staged is None:
        return
    uploaded, table, rows, date_format = staged
    report = validate_purchase_rows(rows, InventoryParseOptions(date_format, services.inventory.today()),
                                    existing_fingerprints=services.inventory.purchase_fingerprints(ctx),
                                    known_products=services.inventory.known_products(ctx),
                                    known_suppliers=services.inventory.supplier_names(ctx))  # fmt: skip
    section_title("Review")
    m = st.container(horizontal=True, wrap=True, gap="medium")
    m.metric("Purchases ready", f"{report.count(RecordStatus.READY):,}", border=True)
    m.metric("Duplicates skipped", f"{report.count(RecordStatus.DUPLICATE):,}", border=True)
    m.metric("Errors skipped", f"{report.count(RecordStatus.ERROR):,}", border=True)
    m.metric("Total to add", money(sum(c.draft.total_paise for c in report.ready)), border=True)
    problems = [c for c in report.purchases if c.status is not RecordStatus.READY]
    if problems:
        with st.expander(f"Skipped purchases ({len(problems)})", icon=":material/report:"):
            st.dataframe(pd.DataFrame([{"File rows": ", ".join(map(str, c.rows)), "Status": c.status.label, "Why": " ".join(c.messages)}
                                       for c in problems]), hide_index=True, width="stretch")  # fmt: skip
    confirm_new = True
    if report.needs_confirmation:
        section_title("New products and suppliers")
        st.caption("Names are compared ignoring capital letters and extra spaces; no fuzzy matching. Nothing is created or "
                   "changed unless you confirm below.")  # fmt: skip
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(f"**New products ({len(report.new_products)})** · created as stock items")
            if report.new_products:
                st.dataframe(pd.DataFrame([{"Product": p.name, "Unit": p.unit.label} for p in report.new_products]), hide_index=True)
        with c2:
            st.markdown(f"**New suppliers ({len(report.new_suppliers)})**")
            if report.new_suppliers:
                st.dataframe(pd.DataFrame({"Supplier": report.new_suppliers}), hide_index=True)
        with c3:
            st.markdown(f"**Start tracking stock ({len(report.start_tracking)})**")
            if report.start_tracking:
                st.caption("Existing products you sell that do not track stock yet. They become stock and sold items, so "
                           "sales will reduce their expected stock.")  # fmt: skip
                st.dataframe(pd.DataFrame({"Product": report.start_tracking}), hide_index=True)
        confirm_new = st.checkbox("I have reviewed these. Create the new products and suppliers and start tracking stock for "
                                  "the products listed.", key=f"{KEY}_confirm_new_{table.file_sha256[:8]}")  # fmt: skip
    if not report.ready:
        st.info("Nothing to import: every purchase is a duplicate or has an error.", icon=":material/info:")
        return
    confirmed = st.checkbox(f"I have reviewed these {len(report.ready):,} purchases.", key=f"{KEY}_confirm_{table.file_sha256[:8]}")
    if st.button(f"Import {len(report.ready):,} purchases", type="primary", disabled=not (confirmed and confirm_new),
                 key=f"{KEY}_go", icon=":material/upload:"):  # fmt: skip
        try:
            result = services.inventory.import_purchases(ctx, report, source_name=uploaded.name, file_sha256=table.file_sha256,
                                                         confirmed=confirm_new and report.needs_confirmation)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(f"Imported {result.purchases:,} purchases from {md(uploaded.name)}.")
        st.session_state.pop(f"{KEY}_file", None)
        st.rerun()


def _cell(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _payments_panel(services: AppServices, ctx: BusinessContext) -> None:
    """Purchases paid now whose money is not in Finance yet. Each offer is the owner's to accept: a purchase is never counted twice."""
    waiting, matches = services.inventory.cash_without_expense(ctx), services.inventory.payment_suggestions(ctx)
    if not waiting and not matches:
        return
    with st.expander(f"Payments to settle ({len(waiting) + len(matches)})", icon=":material/payments:"):
        for p in waiting:
            left, right = st.columns([3, 1], vertical_alignment="center")
            left.markdown(f"{p.purchase_date:%d %b %Y} · {md(p.supplier_name or 'No supplier')} · {money(p.amount_paid_paise)}, paid in cash")
            if right.button("Record the expense in Finance", key=f"inv_cash_{p.id}"):
                _settle(lambda x=p.id: services.inventory.record_cash_expense(ctx, x), "The expense is in Finance.")
        for p, t in matches:
            st.markdown(f"{p.purchase_date:%d %b %Y} · {md(p.supplier_name or 'No supplier')} · {money(p.amount_paid_paise)}, paid by bank, may be this bank line: {t.day:%d %b %Y}, {md(t.description)}")
            left, right = st.columns(2)
            if left.button("Link it", key=f"inv_paylink_{p.id}_{t.id}", type="primary"):
                _settle(lambda x=p.id, y=t.id: services.inventory.link_payment(ctx, x, y), "Linked. The purchase is counted once.")
            if right.button("Not this", key=f"inv_payno_{p.id}_{t.id}"):
                _settle(lambda x=p.id, y=t.id: services.inventory.reject_payment(ctx, x, y), "Noted.")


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
    with st.expander("Add purchase", icon=":material/add:"):
        st.caption(f"{services.inventory.stock_cost_rule(ctx)} Enter the unit cost on that basis.")
        credit = st.radio("Payment", ["Paid now", "On credit"], horizontal=True, key="inv_add_payment",
                          help="On credit: Finance gets a supplier bill for this purchase (Finance → Bills to pay).") == "On credit"  # fmt: skip
        method, expense = ("", False) if credit else paid_now_choice("inv_add_method")
        with st.form("inv_add_purchase", border=False):
            left, right = st.columns(2)
            when = left.date_input("Date", value=services.inventory.today(), max_value=services.inventory.today(), format="DD/MM/YYYY")
            supplier = right.text_input("Supplier" if credit else "Supplier (optional)", max_chars=120)
            reference = left.text_input("Bill number (optional)", max_chars=60)
            due = right.date_input("Due date (optional)", value=None, format="DD/MM/YYYY",
                                   help="Empty: suggested from the supplier's credit days (30 days when none are set).") if credit else None  # fmt: skip
            lines = st.data_editor(pd.DataFrame({"Product": [""], "Quantity": [1.0], "Unit cost in rupees": [0.0], "Batch (optional)": [""],
                                                 "Expiry date, DD/MM/YYYY (optional)": [""]}), num_rows="dynamic",
                                   hide_index=True, width="stretch", key="inv_add_lines")  # fmt: skip
            st.caption("Batch and expiry date are for products that track expiry (turn it on in the product's stock settings).")
            saved = st.form_submit_button("Save purchase", type="primary")
        if saved:
            rows = [{"date": when, "supplier": supplier, "reference": reference, "product": _cell(r["Product"]),
                     "quantity": _cell(r["Quantity"]), "unit_cost": _cell(r["Unit cost in rupees"]),
                     "batch": _cell(r["Batch (optional)"]), "expiry": _cell(r["Expiry date, DD/MM/YYYY (optional)"])}
                    for r in lines.to_dict("records") if _cell(r["Product"])]  # fmt: skip
            try:
                result = services.inventory.add_purchase(ctx, rows, on_credit=credit, due_date=due, payment_method=method, record_expense=expense)
            except PossibleDuplicate as exc:
                st.warning(exc.user_message, icon=":material/content_copy:")
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                added = [*result.new_products, *result.new_suppliers]
                flash(f"Purchase saved for {when:%d %b %Y}" + (", on credit: the bill is in Finance → Bills to pay." if credit else ".")
                      + (f" Added to your lists: {', '.join(added)}." if added else ""))  # fmt: skip
                st.rerun()


def _add_supplier_form(services: AppServices, ctx: BusinessContext) -> None:
    with st.expander("Add supplier", icon=":material/local_shipping:"):
        with st.form("inv_add_supplier", border=False, clear_on_submit=True):
            name = st.text_input("Supplier name", max_chars=120)
            saved = st.form_submit_button("Save supplier", type="primary")
        if saved:
            try:
                services.parties.create_supplier(ctx, SupplierDraft(name))
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"Supplier {name.strip()} added.")
                st.rerun()


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Purchases", "What you bought, from whom and at what cost.", eyebrow=inventory_eyebrow(ctx))
    if ctx is None:
        st.info("You are not a member of any business yet.", icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key=KEY)
    if not can_edit(ctx):
        st.info(f"You have view-only access to inventory as **{ctx.role.label}**. Owners and Accountants can import purchases.",
                icon=":material/lock:")  # fmt: skip
    elif services.inventory.data_state(ctx).has_demo and ctx.business.is_sample:
        sample_notice("import your own purchases")
    elif services.inventory.data_state(ctx).has_demo:
        notice("This business has DEMO DATA. Remove it before importing your own purchases.", title="DEMO DATA loaded", tone="warning")
    else:
        _payments_panel(services, ctx)
        add_from_photo(services, ctx)
        _add_form(services, ctx)
        _add_supplier_form(services, ctx)
        _import(services, ctx)
        _previous_imports(services, ctx)
    _purchases(services, ctx)
