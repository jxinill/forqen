"""Create invoices and quotations: drafts with line items, GST when the business has a GSTIN, issuing with the next
number, cancelling, quotations and their conversion, the PDF, and sharing on WhatsApp. Calculations and rules:
forqen/modules/finance/billing.py and billing_service.py."""

from __future__ import annotations

from forqen.models.wording import quantity_noun

from forqen.i18n import LANGUAGES, lt, tr

from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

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

from ...design.components import empty_state, notice, page_header
from ...design.formatting import md
from ...state import flash, show_flash
from .common import can_edit, finance_eyebrow, money, share_file_button
from ..shell import wants_create

KEY = "fin_billing"
COLUMNS = [lt("finance.billing_page.description"), lt("finance.billing_page.hsn_sac"), lt("finance.billing_page.qty"), lt("finance.billing_page.unit"), lt("finance.billing_page.rate_rupees"), lt("finance.billing_page.discount_rupees"), lt("finance.billing_page.gst")]


def _blank_lines() -> pd.DataFrame:
    return pd.DataFrame([{tr("finance.billing_page.description"): "", tr("finance.billing_page.hsn_sac"): "", tr("finance.billing_page.qty"): 1.0, tr("finance.billing_page.unit"): "", tr("finance.billing_page.rate_rupees"): 0.0, tr("finance.billing_page.discount_rupees"): 0.0,
                          tr("finance.billing_page.gst"): "0"}])  # fmt: skip


def _lines_from(frame: pd.DataFrame, gst: bool) -> list[LineDraft]:
    lines = []
    for r in frame.to_dict("records"):
        desc = str(r.get(tr("finance.billing_page.description")) or "").strip()
        if not desc or desc == "nan":
            continue
        lines.append(LineDraft(desc, parse_decimal(r.get(tr("finance.billing_page.qty")) or 0, tr("finance.billing_page.quantity")), parse_amount(str(r.get(tr("finance.billing_page.rate_rupees")) or 0)),
                               parse_amount(str(r.get(tr("finance.billing_page.discount_rupees")) or 0)),
                               parse_decimal(r.get(tr("finance.billing_page.gst")) or 0, tr("finance.billing_page.gst_rate")) if gst else Decimal(0),
                               str(r.get(tr("finance.billing_page.hsn_sac")) or "").replace("nan", ""), str(r.get(tr("finance.billing_page.unit")) or "").replace("nan", "")))  # fmt: skip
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
        initial = pd.DataFrame([{tr("finance.billing_page.description"): ln.description, tr("finance.billing_page.hsn_sac"): ln.hsn_sac, tr("finance.billing_page.qty"): float(ln.quantity), tr("finance.billing_page.unit"): ln.unit,
                                 tr("finance.billing_page.rate_rupees"): ln.rate_paise / 100, tr("finance.billing_page.discount_rupees"): ln.discount_paise / 100,
                                 tr("finance.billing_page.gst"): format(ln.gst_rate.normalize(), "f")} for ln in doc.lines])  # fmt: skip
    elif order is not None and order.lines:
        initial = pd.DataFrame([{tr("finance.billing_page.description"): ln.product_name, tr("finance.billing_page.hsn_sac"): "", tr("finance.billing_page.qty"): float(ln.quantity), tr("finance.billing_page.unit"): ln.unit.label,
                                 tr("finance.billing_page.rate_rupees"): ln.unit_price_paise / 100, tr("finance.billing_page.discount_rupees"): 0.0, tr("finance.billing_page.gst"): "0"} for ln in order.lines])  # fmt: skip
    else:
        initial = _blank_lines()
    columns = [str(x) for x in COLUMNS] if gst else [c for c in map(str, COLUMNS) if c not in (tr("finance.billing_page.hsn_sac"), tr("finance.billing_page.gst"))]
    with st.form(f"{key}_form", border=False, enter_to_submit=False):
        left, right = st.columns(2)
        customer = left.selectbox(tr("finance.billing_page.customer"), customers, index=customers.index(default_customer) if default_customer in customers else None,
                                  accept_new_options=True, placeholder=tr("finance.billing_page.choose_or_type_a_new_customer"), key=f"{key}_customer")  # fmt: skip
        doc_date = right.date_input(tr("finance.billing_page.invoice_date") if kind is DocKind.INVOICE else tr("finance.billing_page.quotation_date"), value=doc.doc_date if doc else today,
                                    max_value=today, format="DD/MM/YYYY", key=f"{key}_date")  # fmt: skip
        default_due = doc.due_date if doc else (services.billing.due_date(ctx, today) if kind is DocKind.INVOICE else today + timedelta(days=15))
        due = left.date_input(tr("finance.billing_page.due_date") if kind is DocKind.INVOICE else tr("finance.billing_page.valid_until"), value=default_due, format="DD/MM/YYYY", key=f"{key}_due",
                              help=tr("finance.billing_page.from_your_payment_terms_days", payment_terms_days=ctx.business.payment_terms_days) if kind is DocKind.INVOICE else None)  # fmt: skip
        frame = st.data_editor(initial[columns], num_rows="dynamic", hide_index=True, width="stretch", key=f"{key}_lines",
                               column_config={tr("finance.billing_page.gst"): st.column_config.SelectboxColumn(tr("finance.billing_page.gst"), options=[format(r.normalize(), "f") for r in GST_RATES]),
                                              tr("finance.billing_page.qty"): st.column_config.NumberColumn(tr("finance.billing_page.qty"), min_value=0.0, step=1.0),
                                              tr("finance.billing_page.rate_rupees"): st.column_config.NumberColumn(tr("finance.billing_page.rate_rupees"), min_value=0.0, format="%.2f"),
                                              tr("finance.billing_page.discount_rupees"): st.column_config.NumberColumn(tr("finance.billing_page.discount_rupees"), min_value=0.0, format="%.2f")})  # fmt: skip
        notes = st.text_area(tr("finance.billing_page.notes_on_this") + kind.label.lower() + tr("common.optional_suffix"), value=doc.notes if doc else "", max_chars=500, height=68,
                             key=f"{key}_notes")  # fmt: skip
        terms = st.text_input(tr("finance.billing_page.terms_optional"), value=doc.terms if doc else "", max_chars=300, key=f"{key}_terms")
        codes = list(LANGUAGES)
        language = st.selectbox(tr("finance.billing_page.document_language"), codes, index=codes.index(doc.language) if doc and doc.language in codes else 0,
                                format_func=lambda code: str(LANGUAGES[code]), key=f"{key}_language")  # fmt: skip
        a, b = st.columns([1, 4])
        save = a.form_submit_button(tr("finance.billing_page.save_draft"), type="primary")
        b.form_submit_button(tr("finance.billing_page.update_totals"))
    try:
        lines = _lines_from(frame, gst)
        draft = DocDraft(kind, customer or "", doc_date, due, tuple(lines), notes=notes, terms=terms, order_id=order.id if order else None, language=language)
        totals = services.billing.preview(ctx, draft) if lines else None
    except (ForqenError, ValueError) as exc:
        st.warning(getattr(exc, "user_message", str(exc)), icon=":material/warning:")
        return
    if totals is not None:
        with money_view((totals.subtotal_paise, totals.total_paise, totals.cgst_paise, totals.igst_paise)):
            parts = [tr("finance.billing_page.subtotal", subtotal_paise=money(totals.subtotal_paise))]
            if totals.discount_paise:
                parts.append(f"discount {money(totals.discount_paise)}")
            if totals.mode is GstMode.INTRA:
                parts.append(tr("finance.billing_page.cgst_sgst", cgst_paise=money(totals.cgst_paise), sgst_paise=money(totals.sgst_paise)))
            elif totals.mode is GstMode.INTER:
                parts.append(tr("finance.billing_page.igst", igst_paise=money(totals.igst_paise)))
            st.markdown(tr("finance.billing_page.total", total_paise=money(totals.total_paise)) + " · ".join(parts) + f" · {totals.mode.label}")
    else:
        st.caption(tr("finance.billing_page.totals_show_here_when_you_click"))
    if save:
        try:
            saved = services.billing.save_draft(ctx, draft, doc.id if doc else None)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            st.session_state[f"{KEY}_{kind}_selected"] = saved
            if doc is None:  # a new form starts empty again
                st.session_state[base + "_version"] = st.session_state.get(base + "_version", 0) + 1
            flash(tr("finance.billing_page.draft_saved_check_its_lines_below", lower=kind.label.lower(), value=tr("finance.billing_page.issue_it") if kind is DocKind.INVOICE else tr("finance.billing_page.mark_it_as_sent")))  # fmt: skip
            st.rerun()


def _lines_table(doc: BillingDoc) -> None:
    """Every line as it will be printed, so the owner can check each column before the document gets a number."""
    gst = doc.gst_mode is not GstMode.NONE
    with money_view(ln.amount_paise for ln in doc.lines):
        rows = [{"#": ln.line_no, tr("finance.billing_page.description"): ln.description, **({tr("finance.billing_page.hsn_sac"): ln.hsn_sac} if gst else {}),
                 tr("finance.billing_page.qty"): quantity_noun(format(ln.quantity.normalize(), 'f'), ln.unit), tr("finance.billing_page.rate"): money(ln.rate_paise, 2),
                 tr("finance.billing_page.discount"): money(ln.discount_paise, 2) if ln.discount_paise else "",
                 **({tr("finance.billing_page.gst"): format(ln.gst_rate.normalize(), "f")} if gst else {}), tr("finance.billing_page.amount"): money(ln.taxable_paise, 2)}
                for ln in doc.lines]  # fmt: skip
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _share(services: AppServices, ctx: BusinessContext, doc: BillingDoc, pdf: bytes) -> None:
    file_name = f"{doc.kind.label}-{(doc.number or 'draft').replace('/', '-')}.pdf"
    a, b = st.columns(2)
    a.download_button(tr("finance.billing_page.download_pdf"), pdf, file_name=file_name, mime="application/pdf", icon=":material/download:", key=f"{KEY}_dl_{doc.id}")
    with b:
        share_file_button(pdf, file_name, "application/pdf", tr("finance.billing_page.share_pdf"))
    if doc.kind is not DocKind.INVOICE or doc.status is not DocStatus.ISSUED:
        return
    customer = next((c for c in services.parties.customers(ctx) if c.id == doc.customer_id), None)
    number = customer.whatsapp if customer else ""
    language = st.radio(tr("finance.billing_page.message_language"), list(Language), format_func=lambda x: str(x.label), horizontal=True, key=f"{KEY}_lang_{doc.id}")
    text = invoice_message(language, customer=doc.customer_name, business=ctx.business.payment_name, number=doc.number,
                           amount_paise=doc.total_paise, due=doc.due_date, upi_id=ctx.business.upi_id)  # fmt: skip
    edited = st.text_area(tr("finance.billing_page.whatsapp_message_attach_the_pdf_in"), value=text, height=170, key=f"{KEY}_msg_{doc.id}_{language}")
    st.link_button(tr("finance.billing_page.open_in_whatsapp"), whatsapp_link(number, edited), icon=":material/chat:", key=f"{KEY}_wa_{doc.id}")
    st.caption(tr("finance.billing_page.opens_whatsapp_with_this_message_to", number=number) if number else tr("finance.billing_page.no_whatsapp_number_for_this_customer"))


def _actions(services: AppServices, ctx: BusinessContext, doc: BillingDoc) -> None:
    edit = can_edit(ctx)
    if doc.status is DocStatus.DRAFT and edit:
        checked = st.checkbox(tr("finance.billing_page.i_have_checked_every_line_above") + (tr("finance.billing_page.and_gst") if doc.gst_mode is not GstMode.NONE else ""),
                              key=f"{KEY}_checked_{doc.id}")  # fmt: skip
        a, b = st.columns(2)
        if a.button(tr("finance.billing_page.issue_invoice") if doc.kind is DocKind.INVOICE else tr("finance.billing_page.mark_as_sent"), type="primary", key=f"{KEY}_issue_{doc.id}",
                    disabled=not checked, help=tr("finance.billing_page.gives_it_the_next_number_of")):  # fmt: skip
            try:
                number = services.billing.issue_invoice(ctx, doc.id) if doc.kind is DocKind.INVOICE else services.billing.send_quotation(ctx, doc.id)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(f"{doc.kind.label} {number} " + (tr("finance.billing_page.issued_it_is_now_in_your") if doc.kind is DocKind.INVOICE else tr("finance.billing_page.marked_as_sent")))
                st.rerun()
        with st.expander(tr("finance.billing_page.edit_draft"), icon=":material/edit:"):
            _editor(services, ctx, doc.kind, doc=doc)
    if doc.kind is DocKind.QUOTATION and edit:
        if doc.status is DocStatus.SENT:
            a, b = st.columns(2)
            for col, status in ((a, DocStatus.ACCEPTED), (b, DocStatus.DECLINED)):
                if col.button(tr("finance.billing_page.mark", lower=status.label.lower()), key=f"{KEY}_{status}_{doc.id}"):
                    try:
                        services.billing.set_quotation_status(ctx, doc.id, status)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(tr("finance.billing_page.quotation_marked", number=doc.number, lower=status.label.lower()))
                        st.rerun()
        if doc.status is DocStatus.ACCEPTED and doc.converted_id is None:
            a, b = st.columns(2)
            if a.button(tr("finance.billing_page.convert_to_invoice"), type="primary", key=f"{KEY}_to_invoice_{doc.id}", help=tr("finance.billing_page.issues_the_invoice_today_linked_to")):
                try:
                    invoice_id = services.billing.convert_to_invoice(ctx, doc.id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    st.session_state[f"{KEY}_{DocKind.INVOICE}_selected"] = invoice_id
                    flash(tr("finance.billing_page.quotation_converted_invoice_issued", number=doc.number, number2=services.billing.doc(ctx, invoice_id).number))
                    st.rerun()
            if b.button(tr("finance.billing_page.convert_to_sales_order"), key=f"{KEY}_to_order_{doc.id}"):
                try:
                    services.billing.convert_to_order(ctx, doc.id)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("finance.billing_page.quotation_converted_into_a_sales_order", number=doc.number))
                    st.rerun()
    if doc.kind is DocKind.INVOICE and doc.status is DocStatus.ISSUED and edit:
        with st.expander(tr("finance.billing_page.cancel_this_invoice"), icon=":material/block:"):
            st.caption(tr("finance.billing_page.the_invoice_keeps_its_number_and"))
            with st.form(f"{KEY}_cancel_{doc.id}", border=False):
                reason = st.text_input(tr("finance.billing_page.reason_required"), max_chars=300)
                if st.form_submit_button(tr("finance.billing_page.cancel_invoice")):
                    try:
                        services.billing.cancel_invoice(ctx, doc.id, reason)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(tr("finance.billing_page.invoice_cancelled", number=doc.number))
                        st.rerun()


def _detail(services: AppServices, ctx: BusinessContext, doc: BillingDoc) -> None:
    today = services.billing.today()
    converted = ""
    if doc.converted_id is not None:
        converted = (tr("finance.billing_page.converted_into_invoice", value=md(services.billing.doc(ctx, doc.converted_id).number or ''))
                     if doc.converted_kind == "invoice" else tr("finance.billing_page.converted_into_a_sales_order"))  # fmt: skip
    st.markdown(f"**{md(doc.title)}** · {md(doc.customer_name)} · {doc.display_status(today)}{converted}")
    if doc.status is DocStatus.CANCELLED:
        st.caption(tr("finance.billing_page.cancelled", cancel_reason=md(doc.cancel_reason)))
    due = doc.total_paise
    if doc.finance_invoice_id is not None:
        view = next((v for v in services.finance.invoices(ctx) if v.invoice.id == doc.finance_invoice_id), None)
        due = view.outstanding_paise if view else due
    pdf = render_pdf(doc, ctx.business, logo=services.businesses.logo(ctx), amount_due_paise=due)
    _lines_table(doc)
    _actions(services, ctx, doc)
    _share(services, ctx, doc, pdf)


def _section(services: AppServices, ctx: BusinessContext, kind: DocKind, search: str = "") -> None:
    docs = services.billing.docs(ctx, kind)
    if needle := search.strip().lower():  # Payments → Invoices and quotations: "Search number or customer"
        docs = [d for d in docs if needle in (d.number or "").lower() or needle in d.customer_name.lower()]
    today = services.billing.today()
    if can_edit(ctx):
        with st.expander(tr("finance.billing_page.new", lower=kind.label.lower()), icon=":material/add:", expanded=wants_create(str(kind.value))):
            _editor(services, ctx, kind)
        if kind is DocKind.INVOICE:
            orders = [o for o in services.sales.orders(ctx, None, None)][:200] if ctx.can(Permission.SALES_VIEW) else []
            if orders:
                with st.expander(tr("finance.billing_page.new_invoice_from_a_sales_order"), icon=":material/shopping_cart:"):
                    pick = st.selectbox(tr("finance.billing_page.sales_order"), range(len(orders)), key=f"{KEY}_order_pick",
                                        format_func=lambda n: str(f"{orders[n].order_date:%d %b %Y} · {orders[n].customer_name or tr("finance.billing_page.walk_in")} · "
                                                              f"{orders[n].reference or tr("common.no_reference")} · {money(orders[n].total_paise, 2)}"))  # fmt: skip
                    _editor(services, ctx, kind, order=orders[pick])
    if not docs:
        empty_state(tr("finance.billing_page.no_s_yet", lower=kind.label.lower()), tr("finance.billing_page.create_one_above_it_stays_a", value=tr("finance.billing_page.issue_lower") if kind is DocKind.INVOICE else tr("finance.billing_page.send_lower")), glyph="✎")  # fmt: skip
        return
    due_column = tr("finance.billing_page.due") if kind is DocKind.INVOICE else tr("finance.billing_page.valid_until")
    with money_view(d.total_paise for d in docs):
        st.dataframe(pd.DataFrame([{tr("finance.billing_page.number"): d.number or tr("finance.billing_page.draft"), tr("finance.billing_page.customer"): d.customer_name, tr("finance.billing_page.date"): d.doc_date, due_column: d.due_date,
                                    tr("finance.billing_page.total_2"): money(d.total_paise), tr("finance.billing_page.status"): d.display_status(today)} for d in docs]),
                     hide_index=True, width="stretch",
                     column_config={tr("finance.billing_page.date"): st.column_config.DateColumn(tr("finance.billing_page.date"), format="DD MMM YYYY"),
                                    due_column: st.column_config.DateColumn(due_column, format="DD MMM YYYY")})  # fmt: skip
    ids = [d.id for d in docs]
    selected_key = f"{KEY}_{kind}_selected"
    selected = st.session_state.get(selected_key)
    with money_view(d.total_paise for d in docs):  # the same figures as the table above
        labels = [f"{d.number or tr("finance.billing_page.draft")} · {d.customer_name} · {money(d.total_paise)}" for d in docs]
    # The labels are part of the key so a new number or status shows at once; the choice itself is kept in selected_key.
    pick = st.selectbox(tr("finance.billing_page.open", value=tr("finance.billing_page.an_invoice") if kind is DocKind.INVOICE else tr("finance.billing_page.a_quotation")), range(len(docs)), index=ids.index(selected) if selected in ids else 0,
                        format_func=lambda n: str(labels[n]), key=f"{KEY}_{kind}_pick_{abs(hash(tuple(labels)))}")  # fmt: skip
    st.session_state[selected_key] = ids[pick]
    with st.container(border=True):
        _detail(services, ctx, docs[pick])


def render(services: AppServices, ctx: BusinessContext | None, *, only: DocKind | None = None, search: str = "") -> None:
    """Invoices and quotations; `only` shows one kind (Payments → Invoices and quotations chooses it with a switch)."""
    numbering = "" if ctx is None else tr("finance.billing_page.invoices_are_numbered_0001_and_quotations", invoice_prefix=ctx.business.invoice_prefix,
                                          fy=financial_year_label(services.billing.today(), ctx.business.fy_start_month),
                                          quotation_prefix=ctx.business.quotation_prefix)  # fmt: skip
    page_header(tr("finance.billing_page.create_invoices"), tr("finance.billing_page.invoices_and_quotations_with_your_details"),
                eyebrow=finance_eyebrow(ctx), info=numbering)  # fmt: skip
    if ctx is None:
        empty_state(tr("finance.billing_page.no_business_selected"), tr("finance.billing_page.you_are_not_a_member_of"))
        return
    show_flash()
    notice(TAX_NOTE, title=tr("finance.billing_page.tax"), tone="neutral")
    if not ctx.business.address and ctx.can(Permission.DATA_CONTROL):
        st.caption(tr("finance.billing_page.add_your_address_gstin_bank_details"))
    if only is not None:
        _section(services, ctx, only, search)
    else:
        invoices, quotations = st.tabs([tr("finance.billing_page.invoices"), tr("finance.billing_page.quotations")])
        with invoices:
            _section(services, ctx, DocKind.INVOICE)
        with quotations:
            _section(services, ctx, DocKind.QUOTATION)


__all__ = ["render"]
