"""Documents & imports: upload a statement or report → identify → extract → review → confirm import.

Nothing is added to your records until you tick the confirmation and press Import. Optional AI
help is only used after you agree, because it sends document content to the AI provider.
"""

from __future__ import annotations

from forqen.i18n import tr

from forqen.i18n import lt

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
from ...state import page_link, scoped_key, show_flash
from . import import_page
from .common import can_edit, demo_block_notice, finance_eyebrow, read_only_notice

INBOX = "fq_doc_inbox"
EDITOR_COLUMNS = {
    "include": lt("finance.documents.import"), "ref": lt("finance.documents.where"), "date": lt("finance.documents.date"), "description": lt("finance.documents.description_as_in_document"),
    "direction": lt("finance.documents.money_in_out"), "amount": lt("finance.documents.amount"), "type": lt("finance.documents.type"), "category": lt("finance.documents.category"),
    "counterparty": lt("finance.documents.customer_or_supplier"), "reference": lt("finance.documents.reference"), "proposal": lt("finance.documents.suggested_because"),
}  # fmt: skip
NOT_MAPPED = lt("finance.documents.none")


def _state(ctx: BusinessContext) -> dict[str, Any]:
    return st.session_state.setdefault(scoped_key("fq_docs", ctx), {"nonce": 0})


def _reset(state: dict[str, Any]) -> None:
    nonce = state.get("nonce", 0) + 1
    state.clear()
    state["nonce"] = nonce


def _analyse(services: AppServices, ctx: BusinessContext, state: dict[str, Any], **options: Any) -> None:
    with st.spinner(tr("finance.documents.reading_the_document")):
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
        st.markdown(tr("finance.documents.1_choose_a_document"))
        uploaded = st.file_uploader(
            tr("finance.documents.bank_statement_transaction_export_expense_or"),
            type=["csv", "xlsx", "pdf"], key=f"fq_doc_upload_{state['nonce']}",
        )  # fmt: skip
        st.caption(tr("finance.documents.csv_excel_xlsx_or_text_based"))  # fmt: skip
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
        st.info(tr("finance.documents.this_exact_file_was_uploaded_before", created_at=timestamp(previous.created_at), records_imported=previous.records_imported), icon=":material/history:")  # fmt: skip

    with st.container(border=True):
        st.markdown(tr("finance.documents.2_what_forqen_found_in", file_name=md(doc.file_name)))
        types = [t for t in DocumentType if t not in (DocumentType.SUPPLIER_BILL, DocumentType.TALLY_EXPORT)]
        chosen = st.selectbox(tr("finance.documents.document_type"), types, index=types.index(doc.doc_type), format_func=lambda t: str(t.label),
                              key=f"fq_doc_type_{state['nonce']}",
                              help=tr("finance.documents.detected_automatically_change_it_if_forqen"))  # fmt: skip
        if chosen is not doc.doc_type:
            _analyse(services, ctx, state, doc_type=chosen, mapping=doc.column_mapping or None)
            st.rerun()
        tone = {"high": "success", "medium": "primary", "low": "warning"}.get(doc.type_confidence, "neutral")
        st.html(badge(tr("finance.documents.confidence", value=doc.type_confidence), tone) + " " + " ".join(badge(r, "neutral") for r in doc.type_reasons[:4]))

        cells = st.container(horizontal=True, wrap=True, gap="small", key="fq-metrics-doc")
        period = (f"{doc.period_start:%d %b %Y} – {doc.period_end:%d %b %Y}" if doc.period_start and doc.period_end else tr("finance.documents.not_found"))
        cells.metric(tr("finance.documents.reporting_period"), period, help=tr("finance.documents.source", value=doc.period_source or tr("finance.documents.not_found_lower")), border=True)
        cells.metric(tr("finance.documents.currency"), doc.currency or tr("finance.documents.not_stated"), help=tr("finance.documents.source_2", currency_source=doc.currency_source), border=True)
        cells.metric(tr("finance.documents.records_found"), len(doc.transaction_records), border=True)
        if doc.doc_type.has_transactions:
            cells.metric(tr("finance.documents.money_in_credits"), describe(doc.total_in), border=True)
            cells.metric(tr("finance.documents.money_out_debits"), describe(doc.total_out), border=True)
        if doc.opening_balance is not None or doc.closing_balance is not None:
            cells.metric(tr("finance.documents.opening_closing"), f"{describe(doc.opening_balance)} → {describe(doc.closing_balance)}", border=True)
        for warning in doc.warnings:
            st.warning(md(warning), icon=":material/warning:")

        if doc.method == "table" and doc.doc_type.has_transactions:
            with st.expander(tr("finance.documents.columns_used"), icon=":material/view_column:"):
                options = [str(NOT_MAPPED), *doc.columns]
                grid, mapping = st.columns(3), {}
                for i, field in enumerate(FIELDS):
                    current = doc.column_mapping.get(field)
                    choice = grid[i % 3].selectbox(field.replace("_", " ").capitalize(), options,
                                                   index=options.index(current) if current in options else 0,
                                                   key=f"fq_doc_map_{state['nonce']}_{field}")  # fmt: skip
                    mapping[field] = None if choice == str(NOT_MAPPED) else choice
                if st.button(tr("finance.documents.read_again_with_these_columns"), icon=":material/refresh:"):
                    _analyse(services, ctx, state, mapping=mapping, doc_type=doc.doc_type)
                    st.rerun()

        c1, c2 = st.columns(2)
        date_format = c1.selectbox(tr("finance.documents.date_format"), list(DateFormat), format_func=lambda d: str(d.label),
                                   index=list(DateFormat).index(state.get("date_format", DateFormat.DAY_FIRST)),
                                   key=f"fq_doc_datefmt_{state['nonce']}")  # fmt: skip
        if date_format is not state.get("date_format", DateFormat.DAY_FIRST):
            state["date_format"] = date_format
            st.rerun()
        swap = c2.checkbox(tr("finance.documents.swap_money_in_and_money_out"), value=state.get("swap", False), key=f"fq_doc_swap_{state['nonce']}",
                           help=tr("finance.documents.use_this_if_the_debit_and"))  # fmt: skip
        if swap != state.get("swap", False):
            state["swap"] = swap
            state["rows"] = initial_rows(doc, swap=swap)
            state["version"] = state.get("version", 0) + 1
            st.rerun()


def _ai_tools(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> None:
    doc = state["doc"]
    with st.expander(tr("finance.documents.optional_ai_help"), icon=":material/auto_awesome:"):
        if not services.documents.ai_available:
            st.caption(tr("finance.documents.ai_help_is_not_available_in"))
            return
        if not ctx.business.ai_enabled:
            st.caption(tr("finance.documents.ai_is_switched_off_for_this"))  # fmt: skip
            return
        where = tr("finance.documents.our_ai_provider") if services.documents.ai_is_external else tr("finance.documents.the_ai_model_on_this_computer")
        consent = st.checkbox(tr("finance.documents.i_agree_to_send_this_document", where=where),
                              key=f"fq_doc_ai_consent_{state['nonce']}")  # fmt: skip
        st.caption(tr("finance.documents.ai_only_suggests_every_ai_value"))
        c1, c2 = st.columns(2)
        if doc.extension == ".pdf" and c1.button(tr("finance.documents.interpret_the_pdf_layout_with_ai"), disabled=not consent,
                                                  help=tr("finance.documents.sends_the_document_text_first_12")):  # fmt: skip
            try:
                with st.spinner(tr("finance.documents.asking_the_ai_to_read_the")):
                    state["doc"] = services.documents.ai_extract(ctx, doc)
                state["rows"] = initial_rows(state["doc"])
                state["version"] = state.get("version", 0) + 1
                st.rerun()
            except ForqenError as exc:
                st.error(neutral_ai_text(exc.user_message), icon=":material/error:")
        if c2.button(tr("finance.documents.suggest_categories_with_ai"), disabled=not consent,
                     help=tr("finance.documents.sends_descriptions_and_money_in_out")):  # fmt: skip
            try:
                with st.spinner(tr("finance.documents.asking_the_ai_for_suggestions")):
                    state["rows"] = services.documents.ai_categorise(ctx, doc, state["rows"])
                state["version"] = state.get("version", 0) + 1
                st.rerun()
            except ForqenError as exc:
                st.error(neutral_ai_text(exc.user_message), icon=":material/error:")


def _review_and_import(services: AppServices, ctx: BusinessContext, state: dict[str, Any]) -> None:
    doc = state["doc"]
    if not doc.doc_type.has_transactions:
        with st.container(border=True):
            st.markdown(tr("finance.documents.3_reported_figures"))
            if doc.reported:
                st.dataframe(pd.DataFrame([{tr("finance.documents.line"): f.label, tr("finance.documents.amount_2"): services.documents.describe_amount(f.amount),
                                            tr("finance.documents.from_the_document"): f.line} for f in doc.reported]),
                             hide_index=True, width="stretch")  # fmt: skip
                st.caption(tr("finance.documents.shown_as_reported_in_the_document"))  # fmt: skip
                if st.button(tr("finance.documents.save_this_document_for_reference"), type="primary", icon=":material/bookmark_add:"):
                    services.documents.save_reference(ctx, doc, state["data"])
                    _reset(state)
                    st.session_state["fq_docs_result"] = tr("finance.documents.document_saved_for_reference")
                    st.rerun()
            else:
                st.caption(tr("finance.documents.no_totals_could_be_read_from"))
        return
    if not state.get("rows"):
        return

    with st.container(border=True):
        st.markdown(tr("finance.documents.3_review_and_approve"))
        st.caption(tr("finance.documents.correct_any_cell_change_the_type"))
        frame = pd.DataFrame([{str(EDITOR_COLUMNS[k]): row.get(k, "") for k in EDITOR_COLUMNS} for row in state["rows"]])
        directions = [d.label for d in Direction]
        types = [t.label for t in TransactionType]
        edited = st.data_editor(
            frame, key=f"fq_doc_editor_{state['nonce']}_{state.get('version', 0)}", hide_index=True, width="stretch",
            num_rows="fixed", disabled=[str(EDITOR_COLUMNS["ref"]), str(EDITOR_COLUMNS["proposal"])],
            column_config={
                str(EDITOR_COLUMNS["include"]): st.column_config.CheckboxColumn(width="small"),
                str(EDITOR_COLUMNS["direction"]): st.column_config.SelectboxColumn(options=directions, required=True),
                str(EDITOR_COLUMNS["type"]): st.column_config.SelectboxColumn(options=types),
                str(EDITOR_COLUMNS["amount"]): st.column_config.TextColumn(),
            },
        )  # fmt: skip
        reverse = {str(v): k for k, v in EDITOR_COLUMNS.items()}
        rows = []
        for original, record in zip(state["rows"], edited.to_dict("records"), strict=True):
            row = dict(original)
            row.update({reverse[k]: ("" if v is None or (isinstance(v, float) and pd.isna(v)) else v) for k, v in record.items()})
            row["include"] = bool(record[str(EDITOR_COLUMNS["include"])])
            rows.append(row)

        confirm_currency = False
        review = services.documents.review(ctx, doc, rows, date_format=state.get("date_format", DateFormat.DAY_FIRST),
                                           currency_confirmed=state.get("currency_ok", False))  # fmt: skip
        if review.needs_currency_confirmation or state.get("currency_ok"):
            confirm_currency = st.checkbox(tr("finance.documents.the_amounts_in_this_document_are"), key=f"fq_doc_inr_{state['nonce']}")
            if confirm_currency != state.get("currency_ok", False):
                state["currency_ok"] = confirm_currency
                st.rerun()

        counts = st.container(horizontal=True, wrap=True, gap="small")
        for row_state in (RowState.READY, RowState.REVIEW, RowState.FIX, RowState.DUPLICATE, RowState.IMPORTED):
            counts.metric(row_state.label, review.count(row_state), border=True)
        counts.metric(tr("finance.documents.approved_to_import"), len(review.approved), border=True)

        tone = {Reconciliation.MATCHED: "success", Reconciliation.MISMATCH: "warning"}.get(review.reconciliation, "neutral")
        st.html(badge(review.reconciliation.label, tone))
        st.caption(md(review.reconciliation_detail))
        for warning in review.warnings:
            if warning not in doc.warnings:
                st.warning(md(warning), icon=":material/warning:")
        for blocker in review.blockers:
            st.error(md(blocker), icon=":material/block:")

        attention = [{tr("finance.documents.where"): r.ref, tr("finance.documents.status"): r.state.label, tr("finance.documents.details"): " · ".join(r.notes)}
                     for r in review.rows if r.state is not RowState.READY or r.notes]  # fmt: skip
        if attention:
            with st.expander(tr("finance.documents.rows_to_check", attention=len(attention)), expanded=review.count(RowState.FIX) > 0, icon=":material/rule:"):
                st.dataframe(pd.DataFrame(attention), hide_index=True, width="stretch")

        approved = len(review.approved)
        confirmed = st.checkbox(tr("finance.documents.i_have_reviewed_these_records_and", approved=approved),
                                key=f"fq_doc_confirm_{state['nonce']}_{approved}", disabled=not approved or bool(review.blockers))  # fmt: skip
        if st.button(tr("finance.documents.import_record", approved=approved, value='s' if approved != 1 else ''), type="primary", icon=":material/check:",
                     disabled=not (confirmed and approved) or bool(review.blockers)):  # fmt: skip
            try:
                with st.spinner(tr("finance.documents.saving_approved_records")):
                    result = services.documents.import_approved(
                        ctx, doc, state["data"], rows, confirmed=True,
                        date_format=state.get("date_format", DateFormat.DAY_FIRST), currency_confirmed=confirm_currency,
                    )  # fmt: skip
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                message = tr("finance.documents.imported_records_from", imported=result.imported, file_name=doc.file_name)
                if result.skipped_already_imported:
                    message += tr("finance.documents.were_already_imported_and_skipped", skipped_already_imported=result.skipped_already_imported)
                _reset(state)
                st.session_state["fq_docs_result"] = message
                st.rerun()


def _history(services: AppServices, ctx: BusinessContext) -> None:
    documents = services.documents.documents(ctx)
    if not documents:
        st.caption(tr("finance.documents.no_documents_uploaded_yet"))
        return
    st.dataframe(
        pd.DataFrame([{tr("finance.documents.document"): d.file_name, tr("finance.documents.type"): d.doc_type.label, tr("finance.documents.period"): (f"{d.period_start:%d %b %Y} – {d.period_end:%d %b %Y}"
                       if d.period_start and d.period_end else ""), tr("finance.documents.currency"): d.currency or tr("finance.documents.not_stated"),
                       tr("finance.documents.records_imported"): d.records_imported, tr("finance.documents.balances"): d.reconciliation or "—",
                       tr("finance.documents.uploaded"): timestamp(d.created_at), tr("finance.documents.by"): d.created_by or ""} for d in documents]),
        hide_index=True, width="stretch",
    )  # fmt: skip
    st.caption(tr("finance.documents.original_files_are_kept_privately_in"))


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        tr("finance.documents.documents_imports"),
        tr("finance.documents.upload_bank_statements_and_financial_reports"),
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state(tr("finance.documents.no_business_selected"), tr("finance.documents.you_are_not_a_member_of"))
        return
    show_flash()
    if not can_edit(ctx):
        read_only_notice(ctx)
        section_title(tr("finance.documents.uploaded_documents"))
        _history(services, ctx)
        return
    if services.finance.data_state(ctx).has_demo:
        demo_block_notice(services, ctx, key="fin_docs")
        return

    result = st.session_state.pop("fq_docs_result", None)
    if result:
        st.success(md(result), icon=":material/check_circle:")
        page_link("finance-transactions", tr("finance.documents.see_the_imported_transactions"), ":material/receipt:")

    tab_doc, tab_csv, tab_history = st.tabs([tr("finance.documents.statement_or_report"), tr("finance.documents.transactions_file_column_mapping"), tr("finance.documents.uploaded_documents")])
    with tab_doc:
        notice(tr("finance.documents.bank_money_in_and_out_is"),
               title=tr("finance.documents.how_classification_works"), tone="info")  # fmt: skip
        state = _state(ctx)
        if _upload(services, ctx, state):
            _summary(services, ctx, state)
            _ai_tools(services, ctx, state)
            _review_and_import(services, ctx, state)
            if st.button(tr("finance.documents.start_over_with_another_document"), icon=":material/restart_alt:"):
                _reset(state)
                st.rerun()
    with tab_csv:
        import_page.render_body(services, ctx)
    with tab_history:
        _history(services, ctx)
