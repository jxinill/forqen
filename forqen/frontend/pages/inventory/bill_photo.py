"""Add from photo, on the Purchases page and Bills to pay: the notice before each upload, then the photo beside an editable form. Nothing
is saved until the owner confirms. If AI is off or unavailable the page says so and points to entering the bill by hand."""

from __future__ import annotations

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
COLUMNS = ("Description on the bill", "Product", "HSN", "Quantity", "Unit", "Rate", "Taxable value", "GST %", "CGST", "SGST", "IGST", "Batch", "Expiry")


def _money_text(paise: int | None) -> str:
    return "" if paise is None else f"{paise // 100}.{paise % 100:02d}"


def _signed_text(paise: int | None) -> str:
    return "" if paise is None else ("-" if paise < 0 else "") + _money_text(abs(paise))


def _number_text(value) -> str:
    return "" if value is None else format(value.normalize(), "f")


def _rows(fields: BillFields) -> pd.DataFrame:
    return pd.DataFrame([{"Description on the bill": x.description, "Product": x.product, "HSN": x.hsn, "Quantity": _number_text(x.quantity), "Unit": x.unit,
                          "Rate": _money_text(x.rate_paise), "Taxable value": _money_text(x.taxable_paise), "GST %": _number_text(x.gst_rate), "CGST": _money_text(x.cgst_paise),
                          "SGST": _money_text(x.sgst_paise), "IGST": _money_text(x.igst_paise), "Batch": x.batch, "Expiry": x.expiry} for x in fields.lines], columns=COLUMNS).astype(str)  # fmt: skip


class _Form:
    """What the owner typed, read with the same rules as the provider's reply. What cannot be read stays empty and is reported."""

    def __init__(self) -> None:
        self.unreadable: list[str] = []

    def paise(self, label: str, text) -> int | None:
        try:
            return paise_of(_cell(text))
        except ValueError:
            self.unreadable.append(f"{label}: “{_cell(text)}” is not an amount")
            return None

    def signed(self, label: str, text) -> int | None:
        try:
            return signed_paise_of(_cell(text))
        except ValueError:
            self.unreadable.append(f"{label}: “{_cell(text)}” is not an amount")
            return None

    def number(self, label: str, text):
        try:
            return number_of(_cell(text))
        except ValueError:
            self.unreadable.append(f"{label}: “{_cell(text)}” is not a number")
            return None


def _cell(value) -> str:
    return "" if value is None or pd.isna(value) else str(value).strip()


def _lines(form: _Form, table: pd.DataFrame) -> tuple[BillLine, ...]:
    out = []
    for n, r in enumerate(table.to_dict("records"), 1):
        if not any(_cell(v) for v in r.values()):
            continue
        out.append(BillLine(_cell(r["Description on the bill"]), _cell(r["HSN"]), form.number(f"Line {n} quantity", r["Quantity"]), _cell(r["Unit"]), form.paise(f"Line {n} rate", r["Rate"]),
                            form.paise(f"Line {n} taxable value", r["Taxable value"]), form.number(f"Line {n} GST %", r["GST %"]), form.paise(f"Line {n} CGST", r["CGST"]),
                            form.paise(f"Line {n} SGST", r["SGST"]), form.paise(f"Line {n} IGST", r["IGST"]), _cell(r["Product"]), _cell(r["Batch"]), _cell(r["Expiry"])))  # fmt: skip
    return tuple(out)


def _status_rows(review: BillReview, fields: BillFields) -> pd.DataFrame:
    new = set(review.new_products)
    flagged = {i.field: i.reason for i in review.issues}
    return pd.DataFrame([{"Line": n, "Product": x.product or x.description, "In stock list": "new, will be added" if x.product in new else "existing product",
                          "Check": flagged.get(f"line {n}", "ok")} for n, x in enumerate(fields.lines, 1)])  # fmt: skip


def _review_screen(services: AppServices, ctx: BusinessContext, photo: BillPhoto, *, credit_default: bool) -> None:
    section_title("Check this bill against the photo")
    st.caption("Everything below was read by AI and can be wrong. Forqen's own checks flag what does not add up, and change nothing. Nothing is saved until you confirm.")
    fields = photo.fields
    left, right = st.columns([2, 3], gap="medium")
    with left:
        if photo.mime.startswith("image/"):
            st.image(photo.data, caption=photo.file_name, width="stretch")
        else:
            st.download_button("Open the PDF", photo.data, file_name=photo.file_name, mime=photo.mime, icon=":material/description:", key=f"{KEY}_pdf")
            st.caption("A PDF cannot be shown beside the form here: open it to compare.")
    with right:
        a, b = st.columns(2)
        supplier = a.text_input("Supplier", value=fields.supplier_name, key=f"{KEY}_supplier", max_chars=120)
        gstin = b.text_input("Supplier GSTIN", value=fields.supplier_gstin, key=f"{KEY}_gstin", max_chars=20)
        number = a.text_input("Bill number", value=fields.bill_number, key=f"{KEY}_number", max_chars=60)
        bill_date = b.date_input("Bill date", value=fields.bill_date, format="DD/MM/YYYY", key=f"{KEY}_date")
        due = a.date_input("Due date, if printed", value=fields.due_date, format="DD/MM/YYYY", key=f"{KEY}_due")
        total_text = b.text_input("Bill total (₹)", value=_money_text(fields.bill_total_paise), key=f"{KEY}_total")
        c, d, e, f, g = st.columns(5)
        taxable_text = c.text_input("Taxable total", value=_money_text(fields.taxable_total_paise), key=f"{KEY}_taxable")
        cgst_text = d.text_input("CGST total", value=_money_text(fields.cgst_total_paise), key=f"{KEY}_cgst")
        sgst_text = e.text_input("SGST total", value=_money_text(fields.sgst_total_paise), key=f"{KEY}_sgst")
        igst_text = f.text_input("IGST total", value=_money_text(fields.igst_total_paise), key=f"{KEY}_igst")
        round_text = g.text_input("Round off", value=_signed_text(fields.round_off_paise), key=f"{KEY}_round", help="As printed, between −1 and +1.")
    table = st.data_editor(_rows(fields), num_rows="dynamic", hide_index=True, width="stretch", key=f"{KEY}_lines",
                           column_config={c: st.column_config.TextColumn(c) for c in COLUMNS})  # fmt: skip
    form = _Form()
    edited = BillFields(" ".join(supplier.split()), "".join(gstin.split()).upper(), " ".join(number.split()), bill_date, due, _lines(form, table), form.paise("Taxable total", taxable_text),
                        form.paise("CGST total", cgst_text), form.paise("SGST total", sgst_text), form.paise("IGST total", igst_text), form.paise("Bill total", total_text), form.signed("Round off", round_text), tuple(form.unreadable))  # fmt: skip
    review = services.bill_photos.review(ctx, edited)
    if review.issues:
        st.markdown(f"**{len(review.issues)} {'check needs' if len(review.issues) == 1 else 'checks need'} a look**")
        for issue in review.issues:
            where = "Check this" if issue.field == "read" else issue.field.replace("_", " ").capitalize()
            st.warning(f"**{md(where)}:** {md(issue.reason)}", icon=":material/rule:")
    else:
        st.success("Forqen's checks found nothing wrong: line totals, bill total, CGST and SGST, GSTIN and dates.", icon=":material/check_circle:")
    if edited.lines:
        st.dataframe(_status_rows(review, edited), hide_index=True, width="stretch")
    if review.supplier_is_new:
        st.info(f"{md(edited.supplier_name)} is a new supplier: it will be added.", icon=":material/person_add:")
    st.caption(services.inventory.stock_cost_rule(ctx))
    credit = st.radio("Payment", ["Paid now", "On credit"], index=1 if credit_default else 0, horizontal=True, key=f"{KEY}_credit",
                      help="On credit: Finance gets a supplier bill for the bill total (Finance → Bills to pay).") == "On credit"  # fmt: skip
    method, expense = "", False
    if not credit:
        method, expense = paid_now_choice(f"{KEY}_method")
    duplicate_ok = True
    if review.duplicate:
        st.warning(md(review.duplicate), icon=":material/content_copy:")
        duplicate_ok = st.checkbox("This is a separate bill", key=f"{KEY}_dup")
    checks_ok = True
    if review.issues:
        checks_ok = st.checkbox("I have checked the highlighted fields", key=f"{KEY}_checks")
    reviewed = st.checkbox("I have checked this against the photo", key=f"{KEY}_reviewed")
    save, drop = st.columns(2)
    if save.button("Save purchase", type="primary", disabled=not (reviewed and duplicate_ok and checks_ok), icon=":material/save:", key=f"{KEY}_save"):
        try:
            services.bill_photos.save(ctx, photo, edited, reviewed=reviewed, on_credit=credit, due_date=due, duplicate_confirmed=bool(review.duplicate and duplicate_ok),
                                     checks_confirmed=bool(review.issues and checks_ok), payment_method=method, record_expense=expense)  # fmt: skip
        except PossibleDuplicate as exc:
            st.warning(exc.user_message, icon=":material/content_copy:")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            _forget()
            flash(f"Purchase saved from the photo, {format_inr(edited.bill_total_paise or 0, decimals=2)}" + (": the bill is in Finance → Bills to pay." if credit else "."))
            st.rerun()
    if drop.button("Discard this photo", icon=":material/delete:", key=f"{KEY}_drop"):
        services.bill_photos.discard(ctx, photo, edited)
        _forget()
        flash("Discarded. Nothing was saved and the photo was not kept.")
        st.rerun()


def paid_now_choice(key: str) -> tuple[str, bool]:
    """(the method, whether to record the expense). Cash can add its Finance expense; a bank payment waits for its bank line."""
    method = st.radio("Paid", ["Paid in cash", "Paid by bank"], horizontal=True, key=key)
    if method == "Paid in cash":
        return "cash", st.checkbox("Record the expense in Finance", value=True, key=f"{key}_expense")
    st.caption("Nothing is added now. When the bank line arrives in Finance, it is offered here as a match, so this purchase is counted once.")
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
    with st.expander("Add from photo", icon=":material/photo_camera:"):
        status = services.bill_photos.status(ctx)
        if not status.available:
            st.info(md(status.reason), icon=":material/edit_note:")
            return
        for text in status.notices:
            st.warning(md(text), icon=":material/visibility:")
        uploaded = st.file_uploader("Photo of a supplier bill, or a scanned PDF", type=list(BILL_TYPES), key=f"{KEY}_file")
        st.caption("An iPhone photo in HEIC format: share it as a JPG, or set the camera to Most Compatible.")
        if st.button("Read this bill", type="primary", disabled=uploaded is None, icon=":material/document_scanner:", key=f"{KEY}_read"):
            try:
                with st.spinner("Reading the bill…"):
                    photo = services.bill_photos.read(ctx, uploaded.name, uploaded.getvalue())
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                st.session_state[PENDING] = (ctx.business.id, photo)
                st.rerun()


__all__ = ["add_from_photo", "paid_now_choice"]
