"""Add from photo, on the Purchases page and Bills to pay: the notice before each upload, then the photo beside an editable form. Nothing
is saved until the owner confirms. If AI is off or unavailable the page says so and points to entering the bill by hand."""

from __future__ import annotations

from forqen.i18n import lt, tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PossibleDuplicate
from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.modules.inventory.bill_photo import BillFields, BillLine, number_of, paise_of, signed_paise_of
from forqen.modules.inventory.bill_photo_service import BillPhoto, BillReview
from forqen.services.auth import BusinessContext
from forqen.services.importing.uploads import BILL_TYPES

from ...design.components import section_title
from ...design.formatting import md
from ...state import flash

KEY = "inv_photo"
PENDING = f"{KEY}_pending"
COLUMNS = (lt("inventory.bill_photo.description_on_the_bill"), lt("inventory.bill_photo.product"), lt("inventory.bill_photo.hsn"), lt("inventory.bill_photo.quantity"), lt("inventory.bill_photo.unit"), lt("inventory.bill_photo.rate"), lt("inventory.bill_photo.taxable_value"), lt("inventory.bill_photo.gst"), lt("inventory.bill_photo.cgst"), lt("inventory.bill_photo.sgst"), lt("inventory.bill_photo.igst"), lt("inventory.bill_photo.batch"), lt("inventory.bill_photo.expiry"))


def _money_text(paise: int | None) -> str:
    return "" if paise is None else f"{paise // 100}.{paise % 100:02d}"


def _signed_text(paise: int | None) -> str:
    return "" if paise is None else ("-" if paise < 0 else "") + _money_text(abs(paise))


def _number_text(value) -> str:
    return "" if value is None else format(value.normalize(), "f")


def _rows(fields: BillFields) -> pd.DataFrame:
    return pd.DataFrame([{tr("inventory.bill_photo.description_on_the_bill"): x.description, tr("inventory.bill_photo.product"): x.product, tr("inventory.bill_photo.hsn"): x.hsn, tr("inventory.bill_photo.quantity"): _number_text(x.quantity), tr("inventory.bill_photo.unit"): x.unit,
                          tr("inventory.bill_photo.rate"): _money_text(x.rate_paise), tr("inventory.bill_photo.taxable_value"): _money_text(x.taxable_paise), tr("inventory.bill_photo.gst"): _number_text(x.gst_rate), tr("inventory.bill_photo.cgst"): _money_text(x.cgst_paise),
                          tr("inventory.bill_photo.sgst"): _money_text(x.sgst_paise), tr("inventory.bill_photo.igst"): _money_text(x.igst_paise), tr("inventory.bill_photo.batch"): x.batch, tr("inventory.bill_photo.expiry"): x.expiry} for x in fields.lines], columns=COLUMNS).astype(str)  # fmt: skip


class _Form:
    """What the owner typed, read with the same rules as the provider's reply. What cannot be read stays empty and is reported."""

    def __init__(self) -> None:
        self.unreadable: list[str] = []

    def paise(self, label: str, text) -> int | None:
        try:
            return paise_of(_cell(text))
        except ValueError:
            self.unreadable.append(tr("inventory.bill_photo.is_not_an_amount", label=label, text=_cell(text)))
            return None

    def signed(self, label: str, text) -> int | None:
        try:
            return signed_paise_of(_cell(text))
        except ValueError:
            self.unreadable.append(tr("inventory.bill_photo.is_not_an_amount", label=label, text=_cell(text)))
            return None

    def number(self, label: str, text):
        try:
            return number_of(_cell(text))
        except ValueError:
            self.unreadable.append(tr("inventory.bill_photo.is_not_a_number", label=label, text=_cell(text)))
            return None


def _cell(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _lines(form: _Form, table: pd.DataFrame) -> tuple[BillLine, ...]:
    out = []
    for n, r in enumerate(table.to_dict("records"), 1):
        if not any(_cell(v) for v in r.values()):
            continue
        out.append(BillLine(_cell(r[tr("inventory.bill_photo.description_on_the_bill")]), _cell(r[tr("inventory.bill_photo.hsn")]), form.number(tr("inventory.bill_photo.line_quantity", n=n), r[tr("inventory.bill_photo.quantity")]), _cell(r[tr("inventory.bill_photo.unit")]), form.paise(tr("inventory.bill_photo.line_rate", n=n), r[tr("inventory.bill_photo.rate")]),
                            form.paise(tr("inventory.bill_photo.line_taxable_value", n=n), r[tr("inventory.bill_photo.taxable_value")]), form.number(tr("inventory.bill_photo.line_gst", n=n), r[tr("inventory.bill_photo.gst")]), form.paise(tr("inventory.bill_photo.line_cgst", n=n), r[tr("inventory.bill_photo.cgst")]),
                            form.paise(tr("inventory.bill_photo.line_sgst", n=n), r[tr("inventory.bill_photo.sgst")]), form.paise(tr("inventory.bill_photo.line_igst", n=n), r[tr("inventory.bill_photo.igst")]), _cell(r[tr("inventory.bill_photo.product")]), _cell(r[tr("inventory.bill_photo.batch")]), _cell(r[tr("inventory.bill_photo.expiry")])))  # fmt: skip
    return tuple(out)


def _status_rows(review: BillReview, fields: BillFields) -> pd.DataFrame:
    new = set(review.new_products)
    flagged = {i.field: i.reason for i in review.issues}
    return pd.DataFrame([{tr("inventory.bill_photo.line"): n, tr("inventory.bill_photo.product"): x.product or x.description, tr("inventory.bill_photo.in_stock_list"): tr("inventory.bill_photo.new_will_be_added") if x.product in new else "existing product",
                          tr("inventory.bill_photo.check"): flagged.get(f"line {n}", "ok")} for n, x in enumerate(fields.lines, 1)])  # fmt: skip


def _review_screen(services: AppServices, ctx: BusinessContext, photo: BillPhoto, *, credit_default: bool) -> None:
    section_title(tr("inventory.bill_photo.check_this_bill_against_the_photo"))
    st.caption(tr("inventory.bill_photo.everything_below_was_read_by_ai"))
    fields = photo.fields
    left, right = st.columns([2, 3], gap="medium")
    with left:
        if photo.mime.startswith("image/"):
            st.image(photo.data, caption=photo.file_name, width="stretch")
        else:
            st.download_button(tr("inventory.bill_photo.open_the_pdf"), photo.data, file_name=photo.file_name, mime=photo.mime, icon=":material/description:", key=f"{KEY}_pdf")
            st.caption(tr("inventory.bill_photo.a_pdf_cannot_be_shown_beside"))
    with right:
        a, b = st.columns(2)
        supplier = a.text_input(tr("inventory.bill_photo.supplier"), value=fields.supplier_name, key=f"{KEY}_supplier", max_chars=120)
        gstin = b.text_input(tr("inventory.bill_photo.supplier_gstin"), value=fields.supplier_gstin, key=f"{KEY}_gstin", max_chars=20)
        number = a.text_input(tr("inventory.bill_photo.bill_number"), value=fields.bill_number, key=f"{KEY}_number", max_chars=60)
        bill_date = b.date_input(tr("inventory.bill_photo.bill_date"), value=fields.bill_date, format="DD/MM/YYYY", key=f"{KEY}_date")
        due = a.date_input(tr("inventory.bill_photo.due_date_if_printed"), value=fields.due_date, format="DD/MM/YYYY", key=f"{KEY}_due")
        total_text = b.text_input(tr("inventory.bill_photo.bill_total"), value=_money_text(fields.bill_total_paise), key=f"{KEY}_total")
        c, d, e, f, g = st.columns(5)
        taxable_text = c.text_input(tr("inventory.bill_photo.taxable_total"), value=_money_text(fields.taxable_total_paise), key=f"{KEY}_taxable")
        cgst_text = d.text_input(tr("inventory.bill_photo.cgst_total"), value=_money_text(fields.cgst_total_paise), key=f"{KEY}_cgst")
        sgst_text = e.text_input(tr("inventory.bill_photo.sgst_total"), value=_money_text(fields.sgst_total_paise), key=f"{KEY}_sgst")
        igst_text = f.text_input(tr("inventory.bill_photo.igst_total"), value=_money_text(fields.igst_total_paise), key=f"{KEY}_igst")
        round_text = g.text_input(tr("inventory.bill_photo.round_off"), value=_signed_text(fields.round_off_paise), key=f"{KEY}_round", help=tr("inventory.bill_photo.as_printed_between_1_and_1"))
    table = st.data_editor(_rows(fields), num_rows="dynamic", hide_index=True, width="stretch", key=f"{KEY}_lines",
                           column_config={c: st.column_config.TextColumn(c) for c in COLUMNS})  # fmt: skip
    form = _Form()
    edited = BillFields(" ".join(supplier.split()), "".join(gstin.split()).upper(), " ".join(number.split()), bill_date, due, _lines(form, table), form.paise(tr("inventory.bill_photo.taxable_total"), taxable_text),
                        form.paise(tr("inventory.bill_photo.cgst_total"), cgst_text), form.paise(tr("inventory.bill_photo.sgst_total"), sgst_text), form.paise(tr("inventory.bill_photo.igst_total"), igst_text), form.paise(tr("inventory.bill_photo.bill_total_2"), total_text), form.signed(tr("inventory.bill_photo.round_off"), round_text), tuple(form.unreadable))  # fmt: skip
    review = services.bill_photos.review(ctx, edited)
    if review.issues:
        st.markdown(tr("inventory.bill_photo.a_look", issues=len(review.issues), value='check needs' if len(review.issues) == 1 else 'checks need'))
        for issue in review.issues:
            where = tr("inventory.bill_photo.check_this") if issue.field == "read" else issue.field.replace("_", " ").capitalize()
            st.warning(f"**{md(where)}:** {md(issue.reason)}", icon=":material/rule:")
    else:
        st.success(tr("inventory.bill_photo.forqen_s_checks_found_nothing_wrong"), icon=":material/check_circle:")
    if edited.lines:
        st.dataframe(_status_rows(review, edited), hide_index=True, width="stretch")
    if review.supplier_is_new:
        st.info(f"{md(edited.supplier_name)} is a new supplier: it will be added.", icon=":material/person_add:")
    st.caption(services.inventory.stock_cost_rule(ctx))
    credit = st.radio(tr("inventory.bill_photo.payment"), [tr("inventory.bill_photo.paid_now"), tr("inventory.bill_photo.on_credit")], index=1 if credit_default else 0, horizontal=True, key=f"{KEY}_credit",
                      help=tr("inventory.bill_photo.on_credit_finance_gets_a_supplier")) == tr("inventory.bill_photo.on_credit")  # fmt: skip
    method, expense = "", False
    if not credit:
        method, expense = paid_now_choice(f"{KEY}_method")
    duplicate_ok = True
    if review.duplicate:
        st.warning(md(review.duplicate), icon=":material/content_copy:")
        duplicate_ok = st.checkbox(tr("inventory.bill_photo.this_is_a_separate_bill"), key=f"{KEY}_dup")
    checks_ok = True
    if review.issues:
        checks_ok = st.checkbox(tr("inventory.bill_photo.i_have_checked_the_highlighted_fields"), key=f"{KEY}_checks")
    reviewed = st.checkbox(tr("inventory.bill_photo.i_have_checked_this_against_the"), key=f"{KEY}_reviewed")
    save, drop = st.columns(2)
    if save.button(tr("inventory.bill_photo.save_purchase"), type="primary", disabled=not (reviewed and duplicate_ok and checks_ok), icon=":material/save:", key=f"{KEY}_save"):
        try:
            services.bill_photos.save(ctx, photo, edited, reviewed=reviewed, on_credit=credit, due_date=due, duplicate_confirmed=bool(review.duplicate and duplicate_ok),
                                     checks_confirmed=bool(review.issues and checks_ok), payment_method=method, record_expense=expense)  # fmt: skip
        except PossibleDuplicate as exc:
            st.warning(exc.user_message, icon=":material/content_copy:")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            _forget()
            flash(tr("inventory.bill_photo.purchase_saved_from_the_photo", value=format_inr(edited.bill_total_paise or 0, decimals=2)) + (tr("inventory.bill_photo.the_bill_is_in_finance_bills") if credit else "."))
            st.rerun()
    if drop.button(tr("inventory.bill_photo.discard_this_photo"), icon=":material/delete:", key=f"{KEY}_drop"):
        services.bill_photos.discard(ctx, photo, edited)
        _forget()
        flash(tr("inventory.bill_photo.discarded_nothing_was_saved_and_the"))
        st.rerun()


def paid_now_choice(key: str) -> tuple[str, bool]:
    """(the method, whether to record the expense). Cash can add its Finance expense; a bank payment waits for its bank line."""
    method = st.radio(tr("inventory.bill_photo.paid"), [tr("inventory.bill_photo.paid_in_cash"), tr("inventory.bill_photo.paid_by_bank")], horizontal=True, key=key)
    if method == tr("inventory.bill_photo.paid_in_cash"):
        return "cash", st.checkbox(tr("inventory.bill_photo.record_the_expense_in_finance"), value=True, key=f"{key}_expense")
    st.caption(tr("inventory.bill_photo.nothing_is_added_now_when_the"))
    return "bank", False


def _forget() -> None:
    for key in [k for k in st.session_state if str(k).startswith(KEY)]:
        del st.session_state[key]


def add_from_photo(services: AppServices, ctx: BusinessContext, *, credit_default: bool = False) -> None:
    """The upload, or the review once a bill has been read."""
    if not ctx.can(Permission.INVENTORY_EDIT):
        return
    pending = st.session_state.get(PENDING)
    if pending is not None:
        business_id, photo = pending
        if business_id == ctx.business.id:
            _review_screen(services, ctx, photo, credit_default=credit_default)
            return
        del st.session_state[PENDING]  # never carried into another business
    with st.expander(tr("inventory.bill_photo.add_from_photo"), icon=":material/photo_camera:"):
        status = services.bill_photos.status(ctx)
        if not status.available:
            st.info(md(status.reason), icon=":material/edit_note:")
            return
        for text in status.notices:
            st.warning(md(text), icon=":material/visibility:")
        uploaded = st.file_uploader(tr("inventory.bill_photo.photo_of_a_supplier_bill_or"), type=list(BILL_TYPES), key=f"{KEY}_file")
        st.caption(tr("inventory.bill_photo.an_iphone_photo_in_heic_format"))
        if st.button(tr("inventory.bill_photo.read_this_bill"), type="primary", disabled=uploaded is None, icon=":material/document_scanner:", key=f"{KEY}_read"):
            try:
                with st.spinner(tr("inventory.bill_photo.reading_the_bill")):
                    photo = services.bill_photos.read(ctx, uploaded.name, uploaded.getvalue())
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.session_state[PENDING] = (ctx.business.id, photo)
                st.rerun()


__all__ = ["add_from_photo", "paid_now_choice"]
