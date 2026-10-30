"""Create invoices and quotations: drafts with line items, GST when the business has a GSTIN, issuing with the next
number, cancelling, quotations and their conversion, the PDF, and sharing on WhatsApp. Calculations and rules:
forqen/modules/finance/billing.py and billing_service.py."""

from __future__ import annotations

import base64
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.models.money import money_view
from forqen.models.payments import whatsapp_link
from forqen.modules.finance.billing import (
    GST_RATES,
    TAX_NOTE,
    BillingDoc,
    DocDraft,
    DocKind,
    DocStatus,
    GstMode,
    LineDraft,
    financial_year_label,
    parse_decimal,
)
from forqen.modules.finance.money import parse_amount
from forqen.modules.finance.pdf import render_pdf
from forqen.modules.finance.reminders import Language, invoice_message
from forqen.services.auth import BusinessContext

from ...design.components import empty_state, notice, page_header, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, finance_eyebrow, money

KEY = "fin_billing"
COLUMNS = ["Description", "HSN/SAC", "Qty", "Unit", "Rate (rupees)", "Discount (rupees)", "GST %"]


def _blank_lines() -> pd.DataFrame:
    return pd.DataFrame([{"Description": "", "HSN/SAC": "", "Qty": 1.0, "Unit": "", "Rate (rupees)": 0.0, "Discount (rupees)": 0.0,
                          "GST %": "0"}])  # fmt: skip


def _lines_from(frame: pd.DataFrame, gst: bool) -> list[LineDraft]:
    lines = []
    for r in frame.to_dict("records"):
        desc = str(r.get("Description") or "").strip()
        if not desc or desc == "nan":
            continue
        lines.append(LineDraft(desc, parse_decimal(r.get("Qty") or 0, "Quantity"), parse_amount(str(r.get("Rate (rupees)") or 0)),
                               parse_amount(str(r.get("Discount (rupees)") or 0)),
                               parse_decimal(r.get("GST %") or 0, "GST rate") if gst else Decimal(0),
                               str(r.get("HSN/SAC") or "").replace("nan", ""), str(r.get("Unit") or "").replace("nan", "")))  # fmt: skip
    return lines


def _editor(services: AppServices, ctx: BusinessContext, kind: DocKind, *, doc: BillingDoc | None = None, order=None) -> None:
    """The draft form: customer, dates, lines, notes. Inside a form, so typing in the lines grid (Tab from cell to cell) does
    not rerun the page between cells, which loses or merges what was typed; totals update on Update totals or Save draft.
    Nothing is numbered until issued."""
    today = services.billing.today()
    gst = bool(ctx.business.gstin)
    base = f"{KEY}_{kind}_{doc.id if doc else ('order' + str(order.id) if order else 'new')}"
    # A version in every widget key: after a save the form is new widgets, so the grid in the browser starts empty too
    # (clearing session state alone leaves the browser's grid showing the old edits).
    key = f"{base}_v{st.session_state.get(base + '_version', 0)}"
    customers = sorted({c.name for c in services.parties.customers(ctx)}, key=str.lower)
    default_customer = doc.customer_name if doc else (order.customer_name if order else None)
    if doc:
        initial = pd.DataFrame([{"Description": ln.description, "HSN/SAC": ln.hsn_sac, "Qty": float(ln.quantity), "Unit": ln.unit,
                                 "Rate (rupees)": ln.rate_paise / 100, "Discount (rupees)": ln.discount_paise / 100,
                                 "GST %": format(ln.gst_rate.normalize(), "f")} for ln in doc.lines])  # fmt: skip
    elif order is not None and order.lines:
        initial = pd.DataFrame([{"Description": ln.product_name, "HSN/SAC": "", "Qty": float(ln.quantity), "Unit": ln.unit.label,
                                 "Rate (rupees)": ln.unit_price_paise / 100, "Discount (rupees)": 0.0, "GST %": "0"} for ln in order.lines])  # fmt: skip
    else:
        initial = _blank_lines()
    columns = COLUMNS if gst else [c for c in COLUMNS if c not in ("HSN/SAC", "GST %")]
    with st.form(f"{key}_form", border=False, enter_to_submit=False):
        left, right = st.columns(2)
        customer = left.selectbox("Customer", customers, index=customers.index(default_customer) if default_customer in customers else None,
                                  accept_new_options=True, placeholder="Choose or type a new customer", key=f"{key}_customer")  # fmt: skip
        doc_date = right.date_input("Invoice date" if kind is DocKind.INVOICE else "Quotation date", value=doc.doc_date if doc else today,
                                    max_value=today, format="DD/MM/YYYY", key=f"{key}_date")  # fmt: skip
        default_due = doc.due_date if doc else (services.billing.due_date(ctx, today) if kind is DocKind.INVOICE else today + timedelta(days=15))
        due = left.date_input("Due date" if kind is DocKind.INVOICE else "Valid until", value=default_due, format="DD/MM/YYYY", key=f"{key}_due",
                              help=f"From your payment terms ({ctx.business.payment_terms_days} days)" if kind is DocKind.INVOICE else None)  # fmt: skip
        frame = st.data_editor(initial[columns], num_rows="dynamic", hide_index=True, width="stretch", key=f"{key}_lines",
                               column_config={"GST %": st.column_config.SelectboxColumn("GST %", options=[format(r.normalize(), "f") for r in GST_RATES]),
                                              "Qty": st.column_config.NumberColumn("Qty", min_value=0.0, step=1.0),
                                              "Rate (rupees)": st.column_config.NumberColumn("Rate (rupees)", min_value=0.0, format="%.2f"),
                                              "Discount (rupees)": st.column_config.NumberColumn("Discount (rupees)", min_value=0.0, format="%.2f")})  # fmt: skip
        notes = st.text_area("Notes on this " + kind.label.lower() + " (optional)", value=doc.notes if doc else "", max_chars=500, height=68,
                             key=f"{key}_notes")  # fmt: skip
        terms = st.text_input("Terms (optional)", value=doc.terms if doc else "", max_chars=300, key=f"{key}_terms")
        a, b = st.columns([1, 4])
        save = a.form_submit_button("Save draft", type="primary")
        b.form_submit_button("Update totals")
    try:
        lines = _lines_from(frame, gst)
        draft = DocDraft(kind, customer or "", doc_date, due, tuple(lines), notes=notes, terms=terms, order_id=order.id if order else None)
        totals = services.billing.preview(ctx, draft) if lines else None
    except (ForqenError, ValueError) as exc:
        st.warning(getattr(exc, "user_message", str(exc)), icon=":material/warning:")
        return
    if totals is not None:
        with money_view((totals.subtotal_paise, totals.total_paise, totals.cgst_paise, totals.igst_paise)):
            parts = [f"Subtotal {money(totals.subtotal_paise)}"]
            if totals.discount_paise:
                parts.append(f"discount {money(totals.discount_paise)}")
            if totals.mode is GstMode.INTRA:
                parts.append(f"CGST {money(totals.cgst_paise)} + SGST {money(totals.sgst_paise)}")
            elif totals.mode is GstMode.INTER:
                parts.append(f"IGST {money(totals.igst_paise)}")
            st.markdown(f"**Total {money(totals.total_paise)}** · " + " · ".join(parts) + f" · {totals.mode.label}")
    else:
        st.caption("Totals show here when you click Update totals or Save draft.")
    if save:
        try:
            saved = services.billing.save_draft(ctx, draft, doc.id if doc else None)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            st.session_state[f"{KEY}_{kind}_selected"] = saved
            if doc is None:  # a new form starts empty again
                st.session_state[base + "_version"] = st.session_state.get(base + "_version", 0) + 1
            flash(f"Draft {kind.label.lower()} saved. Check its lines below, then {'issue it' if kind is DocKind.INVOICE else 'mark it as sent'}: "
                  "it gets its number then.")  # fmt: skip
            st.rerun()


def _lines_table(doc: BillingDoc) -> None:
    """Every line as it will be printed, so the owner can check each column before the document gets a number."""
    gst = doc.gst_mode is not GstMode.NONE
    with money_view(ln.amount_paise for ln in doc.lines):
        rows = [{"#": ln.line_no, "Description": ln.description, **({"HSN/SAC": ln.hsn_sac} if gst else {}),
                 "Qty": f"{format(ln.quantity.normalize(), 'f')} {ln.unit}".strip(), "Rate": money(ln.rate_paise, 2),
                 "Discount": money(ln.discount_paise, 2) if ln.discount_paise else "",
                 **({"GST %": format(ln.gst_rate.normalize(), "f")} if gst else {}), "Amount": money(ln.taxable_paise, 2)}
                for ln in doc.lines]  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _share(services: AppServices, ctx: BusinessContext, doc: BillingDoc, pdf: bytes) -> None:
    file_name = f"{doc.kind.label}-{(doc.number or 'draft').replace('/', '-')}.pdf"
    a, b = st.columns(2)
    a.download_button("Download PDF", pdf, file_name=file_name, mime="application/pdf", icon=":material/download:", key=f"{KEY}_dl_{doc.id}")
    with b:
        encoded = base64.b64encode(pdf).decode()
        components.html(f"""
<button id="share" style="font:14px sans-serif;padding:8px 14px;border-radius:8px;border:1px solid #4338CA;background:#1B1D3F;color:#E0E7FF;cursor:pointer">
Share PDF</button><span id="msg" style="font:12px sans-serif;color:#9CA3AF;margin-left:8px"></span>
<script>
document.getElementById("share").onclick = async () => {{
  const bytes = Uint8Array.from(atob("{encoded}"), c => c.charCodeAt(0));
  const file = new File([bytes], "{file_name}", {{type: "application/pdf"}});
  if (navigator.canShare && navigator.canShare({{files: [file]}})) {{
    try {{ await navigator.share({{files: [file], title: "{file_name}"}}); return; }} catch (e) {{ if (e.name === "AbortError") return; }}
  }}
  document.getElementById("msg").textContent = "Sharing files is not supported here: use Download PDF.";
}};
</script>""", height=48)
    if doc.kind is not DocKind.INVOICE or doc.status is not DocStatus.ISSUED:
        return
    customer = next((c for c in services.parties.customers(ctx) if c.id == doc.customer_id), None)
    number = customer.whatsapp if customer else ""
    language = st.radio("Message language", list(Language), format_func=lambda x: x.label, horizontal=True, key=f"{KEY}_lang_{doc.id}")
    text = invoice_message(language, customer=doc.customer_name, business=ctx.business.payment_name, number=doc.number,
                           amount_paise=doc.total_paise, due=doc.due_date, upi_id=ctx.business.upi_id)  # fmt: skip
    edited = st.text_area("WhatsApp message (attach the PDF in WhatsApp)", value=text, height=170, key=f"{KEY}_msg_{doc.id}_{language}")
    st.link_button("Open in WhatsApp", whatsapp_link(number, edited), icon=":material/chat:", key=f"{KEY}_wa_{doc.id}")
    st.caption(f"Opens WhatsApp with this message to {number}." if number else "No WhatsApp number for this customer: you choose the contact.")


def _actions(services: AppServices, ctx: BusinessContext, doc: BillingDoc) -> None:
    edit = can_edit(ctx)
    if doc.status is DocStatus.DRAFT and edit:
        checked = st.checkbox("I have checked every line above: description, quantity, rate, discount" + (" and GST" if doc.gst_mode is not GstMode.NONE else ""),
                              key=f"{KEY}_checked_{doc.id}")  # fmt: skip
        a, b = st.columns(2)
        if a.button("Issue invoice" if doc.kind is DocKind.INVOICE else "Mark as sent", type="primary", key=f"{KEY}_issue_{doc.id}",
                    disabled=not checked, help="Gives it the next number of this financial year. Tick the check above first."):  # fmt: skip
            try:
                number = services.billing.issue_invoice(ctx, doc.id) if doc.kind is DocKind.INVOICE else services.billing.send_quotation(ctx, doc.id)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"{doc.kind.label} {number} " + ("issued. It is now in your receivables." if doc.kind is DocKind.INVOICE else "marked as sent."))
                st.rerun()
        with st.expander("Edit draft", icon=":material/edit:"):
            _editor(services, ctx, doc.kind, doc=doc)
    if doc.kind is DocKind.QUOTATION and edit:
        if doc.status is DocStatus.SENT:
            a, b = st.columns(2)
            for col, status in ((a, DocStatus.ACCEPTED), (b, DocStatus.DECLINED)):
                if col.button(f"Mark {status.label.lower()}", key=f"{KEY}_{status}_{doc.id}"):
                    try:
                        services.billing.set_quotation_status(ctx, doc.id, status)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(f"Quotation {doc.number} marked {status.label.lower()}.")
                        st.rerun()
        if doc.status is DocStatus.ACCEPTED and doc.converted_id is None:
            a, b = st.columns(2)
            if a.button("Convert to invoice", type="primary", key=f"{KEY}_to_invoice_{doc.id}", help="Issues the invoice today, linked to this quotation."):
                try:
                    invoice_id = services.billing.convert_to_invoice(ctx, doc.id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    st.session_state[f"{KEY}_{DocKind.INVOICE}_selected"] = invoice_id
                    flash(f"Quotation {doc.number} converted: invoice {services.billing.doc(ctx, invoice_id).number} issued.")
                    st.rerun()
            if b.button("Convert to sales order", key=f"{KEY}_to_order_{doc.id}"):
                try:
                    services.billing.convert_to_order(ctx, doc.id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"Quotation {doc.number} converted into a sales order (Sales → Orders).")
                    st.rerun()
    if doc.kind is DocKind.INVOICE and doc.status is DocStatus.ISSUED and edit:
        with st.expander("Cancel this invoice", icon=":material/block:"):
            st.caption("The invoice keeps its number and shows Cancelled; it leaves your receivables. Invoices are never deleted.")
            with st.form(f"{KEY}_cancel_{doc.id}", border=False):
                reason = st.text_input("Reason (required)", max_chars=300)
                if st.form_submit_button("Cancel invoice"):
                    try:
                        services.billing.cancel_invoice(ctx, doc.id, reason)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(f"Invoice {doc.number} cancelled.")
                        st.rerun()


def _detail(services: AppServices, ctx: BusinessContext, doc: BillingDoc) -> None:
    today = services.billing.today()
    converted = ""
    if doc.converted_id is not None:
        converted = (f" · converted into invoice {md(services.billing.doc(ctx, doc.converted_id).number or '')}"
                     if doc.converted_kind == "invoice" else " · converted into a sales order")  # fmt: skip
    st.markdown(f"**{md(doc.title)}** · {md(doc.customer_name)} · {doc.display_status(today)}{converted}")
    if doc.status is DocStatus.CANCELLED:
        st.caption(f"Cancelled: {md(doc.cancel_reason)}")
    due = doc.total_paise
    if doc.finance_invoice_id is not None:
        view = next((v for v in services.finance.invoices(ctx) if v.invoice.id == doc.finance_invoice_id), None)
        due = view.outstanding_paise if view else due
    pdf = render_pdf(doc, ctx.business, logo=services.businesses.logo(ctx), amount_due_paise=due)
    _lines_table(doc)
    _actions(services, ctx, doc)
    _share(services, ctx, doc, pdf)


def _section(services: AppServices, ctx: BusinessContext, kind: DocKind) -> None:
    docs = services.billing.docs(ctx, kind)
    today = services.billing.today()
    if can_edit(ctx):
        with st.expander(f"New {kind.label.lower()}", icon=":material/add:"):
            _editor(services, ctx, kind)
        if kind is DocKind.INVOICE:
            orders = [o for o in services.sales.orders(ctx, None, None)][:200] if ctx.can(Permission.SALES_VIEW) else []
            if orders:
                with st.expander("New invoice from a sales order", icon=":material/shopping_cart:"):
                    pick = st.selectbox("Sales order", range(len(orders)), key=f"{KEY}_order_pick",
                                        format_func=lambda n: f"{orders[n].order_date:%d %b %Y} · {orders[n].customer_name or 'Walk-in'} · "
                                                              f"{orders[n].reference or 'no reference'} · {money(orders[n].total_paise, 2)}")  # fmt: skip
                    _editor(services, ctx, kind, order=orders[pick])
    if not docs:
        empty_state(f"No {kind.label.lower()}s yet", f"Create one above. It stays a draft, without a number, until you "
                    f"{'issue' if kind is DocKind.INVOICE else 'send'} it.", glyph="✎")  # fmt: skip
        return
    due_column = "Due" if kind is DocKind.INVOICE else "Valid until"
    with money_view(d.total_paise for d in docs):
        st.dataframe(pd.DataFrame([{"Number": d.number or "Draft", "Customer": d.customer_name, "Date": d.doc_date, due_column: d.due_date,
                                    "Total": money(d.total_paise), "Status": d.display_status(today)} for d in docs]),
                     hide_index=True, width="stretch",
                     column_config={"Date": st.column_config.DateColumn("Date", format="DD MMM YYYY"),
                                    due_column: st.column_config.DateColumn(due_column, format="DD MMM YYYY")})  # fmt: skip
    ids = [d.id for d in docs]
    selected_key = f"{KEY}_{kind}_selected"
    selected = st.session_state.get(selected_key)
    labels = [f"{d.number or 'Draft'} · {d.customer_name} · {money(d.total_paise, 2)}" for d in docs]
    # The labels are part of the key so a new number or status shows at once; the choice itself is kept in selected_key.
    pick = st.selectbox(f"Open {'an invoice' if kind is DocKind.INVOICE else 'a quotation'}", range(len(docs)), index=ids.index(selected) if selected in ids else 0,
                        format_func=lambda n: labels[n], key=f"{KEY}_{kind}_pick_{abs(hash(tuple(labels)))}")  # fmt: skip
    st.session_state[selected_key] = ids[pick]
    with st.container(border=True):
        _detail(services, ctx, docs[pick])


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Create invoices", "Invoices and quotations with your details, GST when you have a GSTIN, a PDF and a UPI QR code.",
                eyebrow=finance_eyebrow(ctx))  # fmt: skip
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    notice(TAX_NOTE, title="Tax", tone="neutral")
    if not ctx.business.address and ctx.can(Permission.DATA_CONTROL):
        st.caption("Add your address, GSTIN, bank details and logo in Settings → Invoice details: they are printed on the PDF.")
    invoices, quotations = st.tabs(["Invoices", "Quotations"])
    with invoices:
        _section(services, ctx, DocKind.INVOICE)
    with quotations:
        _section(services, ctx, DocKind.QUOTATION)
    section_title("About numbers")
    fy = financial_year_label(services.billing.today(), ctx.business.fy_start_month)
    st.caption(f"Invoices are numbered {ctx.business.invoice_prefix}/{fy}/0001 and quotations {ctx.business.quotation_prefix}/{fy}/0001, "
               "in order within each financial year with no gaps. A draft gets its number only when issued. Invoices are never "
               "deleted: a cancelled invoice keeps its number.")  # fmt: skip


__all__ = ["render"]
