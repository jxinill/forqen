"""Documents & imports: upload a statement or report → identify → extract → review → confirm import.

Nothing is added to your records until you tick the confirmation and press Import. Optional AI
help is only used after you agree, because it sends document content to the AI provider.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.finance.documents.extract import FIELDS
from forqen.modules.finance.documents.models import Direction, DocumentType, Reconciliation
from forqen.modules.finance.documents.review import RowState, initial_rows
from forqen.modules.finance.importer import DateFormat
from forqen.modules.finance.models import TransactionType
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, notice, page_header, section_title
from ...design.formatting import md, neutral_ai_text, timestamp
from ...state import page_link, show_flash
from . import import_page
from .common import can_edit, demo_block_notice, finance_eyebrow, read_only_notice

INBOX = "fq_doc_inbox"
EDITOR_COLUMNS = {
    "include": "Import", "ref": "Where", "date": "Date", "description": "Description (as in document)",
    "direction": "Money in/out", "amount": "Amount (₹)", "type": "Type", "category": "Category",
    "counterparty": "Customer or supplier", "reference": "Reference", "proposal": "Suggested because",
}  # fmt: skip
NOT_MAPPED = "— none —"


def _state(ctx: BusinessContext) -> dict[str, Any]:
    return st.session_state.setdefault(f"fq_docs_{ctx.business.id}", {"nonce": 0})


def _reset(state: dict[str, Any]) -> None:
    nonce = state.get("nonce", 0) + 1
    state.clear()
    state["nonce"] = nonce


def _analyse(services: AppServices, ctx: BusinessContext, state: dict[str, Any], **options: Any) -> None:
    with st.spinner("Reading the document…"):
        doc = services.documents.analyse(ctx, state["name"], state["data"], date_format=state.get("date_format", DateFormat.DAY_FIRST),
                                         **options)  # fmt: skip
    state.update(doc=doc, rows=initial_rows(doc, swap=state.get("swap", False)), version=state.get("version", 0) + 1)


def _upload(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> bool:
    inbox = st.session_state.pop(INBOX, None)
    if inbox:
        name, data = inbox[0]
        _reset(state)
        state.update(name=name, data=data)
    with st.container(border=True):
        st.markdown("**1 · Choose a document**")
        uploaded = st.file_uploader(
            "Bank statement, transaction export, expense or sales report, or profit and loss statement",
            type=["csv", "xlsx", "pdf"], key=f"fq_doc_upload_{state['nonce']}",
        )  # fmt: skip
        st.caption("CSV, Excel (.xlsx) or text-based PDF, up to 10 MB. Scanned PDFs need OCR, which is not supported yet. "
                   "The file is read on this computer and only stored (privately, in Forqen's local data folder) if you import it.")  # fmt: skip
        if uploaded is not None:
            data = uploaded.getvalue()
            if hashlib.sha256(data).hexdigest() != state.get("sha"):
                _reset(state)
                state.update(name=uploaded.name, data=data)
    if "data" not in state:
        return False
    state["sha"] = hashlib.sha256(state["data"]).hexdigest()
    if "doc" not in state:
        try:
            _analyse(services, ctx, state)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            _reset(state)
            return False
    return True


def _summary(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> None:
    doc = state["doc"]
    describe = services.documents.describe_amount
    previous = services.documents.previously_uploaded(ctx, doc.sha256)
    if previous:
        st.info(f"This exact file was uploaded before ({timestamp(previous.created_at)}, {previous.records_imported} records "
                "imported). Records already imported will be recognised and skipped.", icon=":material/history:")  # fmt: skip

    with st.container(border=True):
        st.markdown(f"**2 · What Forqen found in {md(doc.file_name)}**")
        types = [t for t in DocumentType if t not in (DocumentType.SUPPLIER_BILL, DocumentType.TALLY_EXPORT)]
        chosen = st.selectbox("Document type", types, index=types.index(doc.doc_type), format_func=lambda t: t.label,
                              key=f"fq_doc_type_{state['nonce']}",
                              help="Detected automatically. Change it if Forqen got it wrong.")  # fmt: skip
        if chosen is not doc.doc_type:
            _analyse(services, ctx, state, doc_type=chosen, mapping=doc.column_mapping or None)
            st.rerun()
        tone = {"high": "success", "medium": "primary", "low": "warning"}.get(doc.type_confidence, "neutral")
        st.html(badge(f"Confidence: {doc.type_confidence}", tone) + " " + " ".join(badge(r, "neutral") for r in doc.type_reasons[:4]))

        cells = st.container(horizontal=True, wrap=True, gap="small", key="fq-metrics-doc")
        period = (f"{doc.period_start:%d %b %Y} – {doc.period_end:%d %b %Y}" if doc.period_start and doc.period_end else "Not found")
        cells.metric("Reporting period", period, help=f"Source: {doc.period_source or 'not found'}", border=True)
        cells.metric("Currency", doc.currency or "Not stated", help=f"Source: {doc.currency_source}", border=True)
        cells.metric("Records found", len(doc.transaction_records), border=True)
        if doc.doc_type.has_transactions:
            cells.metric("Money in (credits)", describe(doc.total_in), border=True)
            cells.metric("Money out (debits)", describe(doc.total_out), border=True)
        if doc.opening_balance is not None or doc.closing_balance is not None:
            cells.metric("Opening → closing", f"{describe(doc.opening_balance)} → {describe(doc.closing_balance)}", border=True)
        for warning in doc.warnings:
            st.warning(md(warning), icon=":material/warning:")

        if doc.method == "table" and doc.doc_type.has_transactions:
            with st.expander("Columns used", icon=":material/view_column:"):
                options = [NOT_MAPPED, *doc.columns]
                grid, mapping = st.columns(3), {}
                for i, field in enumerate(FIELDS):
                    current = doc.column_mapping.get(field)
                    choice = grid[i % 3].selectbox(field.replace("_", " ").capitalize(), options,
                                                   index=options.index(current) if current in options else 0,
                                                   key=f"fq_doc_map_{state['nonce']}_{field}")  # fmt: skip
                    mapping[field] = None if choice == NOT_MAPPED else choice
                if st.button("Read again with these columns", icon=":material/refresh:"):
                    _analyse(services, ctx, state, mapping=mapping, doc_type=doc.doc_type)
                    st.rerun()

        c1, c2 = st.columns(2)
        date_format = c1.selectbox("Date format", list(DateFormat), format_func=lambda d: d.label,
                                   index=list(DateFormat).index(state.get("date_format", DateFormat.DAY_FIRST)),
                                   key=f"fq_doc_datefmt_{state['nonce']}")  # fmt: skip
        if date_format is not state.get("date_format", DateFormat.DAY_FIRST):
            state["date_format"] = date_format
            st.rerun()
        swap = c2.checkbox("Swap money in and money out", value=state.get("swap", False), key=f"fq_doc_swap_{state['nonce']}",
                           help="Use this if the debit and credit columns were read the wrong way round.")  # fmt: skip
        if swap != state.get("swap", False):
            state["swap"] = swap
            state["rows"] = initial_rows(doc, swap=swap)
            state["version"] = state.get("version", 0) + 1
            st.rerun()


def _ai_tools(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> None:
    doc = state["doc"]
    with st.expander("Optional AI help", icon=":material/auto_awesome:"):
        if not services.documents.ai_available:
            st.caption("AI help is not available in this copy of Forqen, so Forqen's built-in reader is used.")
            return
        if not ctx.business.ai_enabled:
            st.caption("AI is switched off for this business, so documents are never sent to an AI service; Forqen's built-in "
                       "parser is used. The Owner can switch AI on in Settings.")  # fmt: skip
            return
        where = "our AI provider" if services.documents.ai_is_external else "the AI model on this computer"
        consent = st.checkbox(f"I agree to send this document's content to {where}.",
                              key=f"fq_doc_ai_consent_{state['nonce']}")  # fmt: skip
        st.caption("AI only suggests: every AI value is checked against the document, and you review everything before import.")
        c1, c2 = st.columns(2)
        if doc.extension == ".pdf" and c1.button("Interpret the PDF layout with AI", disabled=not consent,
                                                  help="Sends the document text (first 12,000 characters)."):  # fmt: skip
            try:
                with st.spinner("Asking the AI to read the document…"):
                    state["doc"] = services.documents.ai_extract(ctx, doc)
                state["rows"] = initial_rows(state["doc"])
                state["version"] = state.get("version", 0) + 1
                st.rerun()
            except ForqenError as exc:
                st.error(neutral_ai_text(exc.user_message), icon=":material/error:")
        if c2.button("Suggest categories with AI", disabled=not consent,
                     help="Sends descriptions and money in/out only for unclassified rows: no amounts or balances."):  # fmt: skip
            try:
                with st.spinner("Asking the AI for suggestions…"):
                    state["rows"] = services.documents.ai_categorise(ctx, doc, state["rows"])
                state["version"] = state.get("version", 0) + 1
                st.rerun()
            except ForqenError as exc:
                st.error(neutral_ai_text(exc.user_message), icon=":material/error:")


def _review_and_import(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> None:
    doc = state["doc"]
    if not doc.doc_type.has_transactions:
        with st.container(border=True):
            st.markdown("**3 · Reported figures**")
            if doc.reported:
                st.dataframe(pd.DataFrame([{"Line": f.label, "Amount": services.documents.describe_amount(f.amount),
                                            "From the document": f.line} for f in doc.reported]),
                             hide_index=True, width="stretch")  # fmt: skip
                st.caption("Shown as reported in the document. They are not added to your transactions (that would "
                           "double-count) and are not checked against them. The AI assistant can refer to them, labelled as reported.")  # fmt: skip
                if st.button("Save this document for reference", type="primary", icon=":material/bookmark_add:"):
                    services.documents.save_reference(ctx, doc, state["data"])
                    _reset(state)
                    st.session_state["fq_docs_result"] = "Document saved for reference."
                    st.rerun()
            else:
                st.caption("No totals could be read from this document.")
        return
    if not state.get("rows"):
        return

    with st.container(border=True):
        st.markdown("**3 · Review and approve**")
        st.caption("Correct any cell, change the type, or untick rows to leave them out. Nothing is saved yet.")
        frame = pd.DataFrame([{EDITOR_COLUMNS[k]: row.get(k, "") for k in EDITOR_COLUMNS} for row in state["rows"]])
        directions = [d.label for d in Direction]
        types = [t.label for t in TransactionType]
        edited = st.data_editor(
            frame, key=f"fq_doc_editor_{state['nonce']}_{state.get('version', 0)}", hide_index=True, width="stretch",
            num_rows="fixed", disabled=[EDITOR_COLUMNS["ref"], EDITOR_COLUMNS["proposal"]],
            column_config={
                EDITOR_COLUMNS["include"]: st.column_config.CheckboxColumn(width="small"),
                EDITOR_COLUMNS["direction"]: st.column_config.SelectboxColumn(options=directions, required=True),
                EDITOR_COLUMNS["type"]: st.column_config.SelectboxColumn(options=types),
                EDITOR_COLUMNS["amount"]: st.column_config.TextColumn(),
            },
        )  # fmt: skip
        reverse = {v: k for k, v in EDITOR_COLUMNS.items()}
        rows = []
        for original, record in zip(state["rows"], edited.to_dict("records"), strict=True):
            row = dict(original)
            row.update({reverse[k]: ("" if v is None or (isinstance(v, float) and pd.isna(v)) else v) for k, v in record.items()})
            row["include"] = bool(record[EDITOR_COLUMNS["include"]])
            rows.append(row)

        confirm_currency = False
        review = services.documents.review(ctx, doc, rows, date_format=state.get("date_format", DateFormat.DAY_FIRST),
                                           currency_confirmed=state.get("currency_ok", False))  # fmt: skip
        if review.needs_currency_confirmation or state.get("currency_ok"):
            confirm_currency = st.checkbox("The amounts in this document are in Indian rupees (INR)", key=f"fq_doc_inr_{state['nonce']}")
            if confirm_currency != state.get("currency_ok", False):
                state["currency_ok"] = confirm_currency
                st.rerun()

        counts = st.container(horizontal=True, wrap=True, gap="small")
        for row_state in (RowState.READY, RowState.REVIEW, RowState.FIX, RowState.DUPLICATE, RowState.IMPORTED):
            counts.metric(row_state.label, review.count(row_state), border=True)
        counts.metric("Approved to import", len(review.approved), border=True)

        tone = {Reconciliation.MATCHED: "success", Reconciliation.MISMATCH: "warning"}.get(review.reconciliation, "neutral")
        st.html(badge(review.reconciliation.label, tone))
        st.caption(md(review.reconciliation_detail))
        for warning in review.warnings:
            if warning not in doc.warnings:
                st.warning(md(warning), icon=":material/warning:")
        for blocker in review.blockers:
            st.error(md(blocker), icon=":material/block:")

        attention = [{"Where": r.ref, "Status": r.state.label, "Details": " · ".join(r.notes)}
                     for r in review.rows if r.state is not RowState.READY or r.notes]  # fmt: skip
        if attention:
            with st.expander(f"Rows to check ({len(attention)})", expanded=review.count(RowState.FIX) > 0, icon=":material/rule:"):
                st.dataframe(pd.DataFrame(attention), hide_index=True, width="stretch")

        approved = len(review.approved)
        confirmed = st.checkbox(f"I have reviewed these records and want to add {approved} of them to my financial records.",
                                key=f"fq_doc_confirm_{state['nonce']}_{approved}", disabled=not approved or bool(review.blockers))  # fmt: skip
        if st.button(f"Import {approved} record{'s' if approved != 1 else ''}", type="primary", icon=":material/check:",
                     disabled=not (confirmed and approved) or bool(review.blockers)):  # fmt: skip
            try:
                with st.spinner("Saving approved records…"):
                    result = services.documents.import_approved(
                        ctx, doc, state["data"], rows, confirmed=True,
                        date_format=state.get("date_format", DateFormat.DAY_FIRST), currency_confirmed=confirm_currency,
                    )  # fmt: skip
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                message = f"Imported {result.imported} records from {doc.file_name}."
                if result.skipped_already_imported:
                    message += f" {result.skipped_already_imported} were already imported and skipped."
                _reset(state)
                st.session_state["fq_docs_result"] = message
                st.rerun()


def _history(services: AppServices, ctx: BusinessContext) -> None:
    documents = services.documents.documents(ctx)
    if not documents:
        st.caption("No documents uploaded yet.")
        return
    st.dataframe(
        pd.DataFrame([{"Document": d.file_name, "Type": d.doc_type.label, "Period": (f"{d.period_start:%d %b %Y} – {d.period_end:%d %b %Y}"
                       if d.period_start and d.period_end else ""), "Currency": d.currency or "Not stated",
                       "Records imported": d.records_imported, "Balances": d.reconciliation or "—",
                       "Uploaded": timestamp(d.created_at), "By": d.created_by or ""} for d in documents]),
        hide_index=True, width="stretch",
    )  # fmt: skip
    st.caption("Original files are kept privately in Forqen's local data folder on this computer, named by their content hash.")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        "Documents & imports",
        "Upload bank statements and financial reports. Forqen identifies the document, extracts the records and checks "
        "them — you approve what is added.",
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    if not can_edit(ctx):
        read_only_notice(ctx)
        section_title("Uploaded documents")
        _history(services, ctx)
        return
    if services.finance.data_state(ctx).has_demo:
        demo_block_notice(services, ctx, key="fin_docs")
        return

    result = st.session_state.pop("fq_docs_result", None)
    if result:
        st.success(md(result), icon=":material/check_circle:")
        page_link("finance-transactions", "See the imported transactions", ":material/receipt:")

    tab_doc, tab_csv, tab_history = st.tabs(["Statement or report", "Transactions file (column mapping)", "Uploaded documents"])
    with tab_doc:
        notice("Bank money in and out is not assumed to be revenue or expenses. Unclear movements are imported as "
               "“Uncategorised” and kept out of profit until you classify them on the Transactions page.",
               title="How classification works", tone="info")  # fmt: skip
        state = _state(ctx)
        if _upload(services, ctx, state):
            _summary(services, ctx, state)
            _ai_tools(services, ctx, state)
            _review_and_import(services, ctx, state)
            if st.button("Start over with another document", icon=":material/restart_alt:"):
                _reset(state)
                st.rerun()
    with tab_csv:
        import_page.render_body(services, ctx)
    with tab_history:
        _history(services, ctx)
