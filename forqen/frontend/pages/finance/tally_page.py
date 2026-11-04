"""Import from Tally: upload an XML export, see what it would become, change any mapping, choose journals, and confirm. Then the reconciliation, by voucher type and
month. Owner and Accountant. Everything runs locally: nothing here is sent to an AI provider."""

from __future__ import annotations

from forqen.i18n import tr


from forqen.i18n import lt

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.modules.finance.models import TransactionType
from forqen.modules.finance.tally.parser import MAX_FILE_BYTES
from forqen.modules.finance.tally.plan import ROLE_NEEDS_CATEGORY, JournalChoice, LedgerMap, Role, Status
from forqen.modules.finance.tally.service import UndoBlocked
from forqen.services.auth import BusinessContext

from ...design.components import page_header, section_title
from ...design.formatting import md
from ...state import flash, show_flash
from .common import finance_eyebrow, money

KEY = "fin_tally"
UPLOAD = f"{KEY}_upload"
FILE_VERSION = f"{KEY}_file_version"  # a new key empties the upload box after an import
NOT_IMPORTED = lt("finance.tally_page.do_not_import")
HELP = (lt("finance.tally_page.export_your_masters_and_your_vouchers"))  # fmt: skip


def _fit(rows: int) -> int:
    """Every row in view, up to a long table's scrolling."""
    return min(38 + 35 * rows, 600)


def _upload(services: AppServices, ctx: BusinessContext) -> None:
    uploaded = st.file_uploader(tr("finance.tally_page.tally_xml_export"), type=["xml"], key=f"{KEY}_file_{st.session_state.get(FILE_VERSION, 0)}", max_upload_size=MAX_FILE_BYTES // (1024 * 1024),
                                help=tr("finance.tally_page.masters_and_vouchers_in_utf_8"))  # fmt: skip
    if uploaded is None:
        st.session_state.pop(UPLOAD, None)
        return
    held = st.session_state.get(UPLOAD)
    if held is None or held.file_name != uploaded.name or held.data != uploaded.getvalue():
        try:
            st.session_state[UPLOAD] = services.tally.read_file(ctx, uploaded.name, uploaded.getvalue())
        except ForqenError as exc:
            st.session_state.pop(UPLOAD, None)
            st.error(exc.user_message, icon=":material/error:")


def _ledger_editor(ledgers: dict[str, LedgerMap]) -> dict[str, LedgerMap]:
    section_title(tr("finance.tally_page.ledgers"))
    st.caption(tr("finance.tally_page.how_each_ledger_is_read_change"))
    table = pd.DataFrame([{tr("finance.tally_page.ledger"): m.name, tr("finance.tally_page.tally_group"): m.group or (tr("finance.tally_page.not_in_the_masters") if not m.in_masters else ""), tr("finance.tally_page.treat_as"): m.role.value, tr("finance.tally_page.category"): m.category,
                           tr("finance.tally_page.remembered"): tr("finance.tally_page.yes") if m.remembered else ""} for m in ledgers.values()])  # fmt: skip
    edited = st.data_editor(table, hide_index=True, width="stretch", key=f"{KEY}_ledgers", disabled=[tr("finance.tally_page.ledger"), tr("finance.tally_page.tally_group"), tr("finance.tally_page.remembered")], num_rows="fixed",
                            column_config={tr("finance.tally_page.treat_as"): st.column_config.SelectboxColumn(options=[r.value for r in Role], required=True), tr("finance.tally_page.category"): st.column_config.TextColumn(max_chars=60)})  # fmt: skip
    out = {}
    for row in edited.to_dict("records"):
        m = ledgers[row[tr("finance.tally_page.ledger")]]
        role = Role(row[tr("finance.tally_page.treat_as")])
        category = str(row[tr("finance.tally_page.category")] or "").strip()
        out[m.name] = LedgerMap(m.name, role, category or (m.name if role in ROLE_NEEDS_CATEGORY else ""), m.group, m.in_masters, m.remembered)
    return out


def _journal_choices(plan) -> dict[str, JournalChoice]:
    """A journal is imported only if the owner chooses a type for it here."""
    journals = plan.journals()
    section_title(tr("finance.tally_page.journals"))
    st.caption(tr("finance.tally_page.journals_are_never_guessed_each_one"))
    if not journals:
        st.caption(tr("finance.tally_page.this_file_has_no_journals_to"))
        return {}
    labels = {t.label: t for t in TransactionType}
    choices = {}
    for p in journals:
        v = p.voucher
        with st.container(border=True):
            st.markdown(tr("finance.tally_page.journal", value=md(v.number or tr("finance.tally_page.with_no_number")), day=v.day, amount_paise=money(p.amount_paise)) + (f" · {md(v.narration)}" if v.narration else ""))
            st.dataframe(pd.DataFrame([{tr("finance.tally_page.ledger"): e.ledger, tr("finance.tally_page.debit"): money(-e.amount_paise) if e.amount_paise < 0 else "", tr("finance.tally_page.credit"): money(e.amount_paise) if e.amount_paise > 0 else ""} for e in v.entries]),
                         hide_index=True, width="stretch")  # fmt: skip
            left, right = st.columns(2)
            picked = left.selectbox(tr("finance.tally_page.import_as"), [str(NOT_IMPORTED), *labels], key=f"{KEY}_j_{v.key}_type")
            category = right.text_input(tr("finance.tally_page.category"), key=f"{KEY}_j_{v.key}_cat", max_chars=60, disabled=picked == str(NOT_IMPORTED))
            if picked != str(NOT_IMPORTED):
                choices[v.key] = JournalChoice(labels[picked], category.strip() or tr("finance.tally_page.journal_2"))
    return choices


def _dry_run(plan) -> None:
    section_title(tr("finance.tally_page.dry_run"))
    st.caption(tr("finance.tally_page.what_the_file_holds_next_to"))
    st.dataframe(pd.DataFrame([{tr("finance.tally_page.voucher_type"): r.base, tr("finance.tally_page.in_the_file"): r.in_file, tr("finance.tally_page.file_total"): money(r.in_file_paise), tr("finance.tally_page.forqen_would_create"): r.create, tr("finance.tally_page.total_created"): money(r.create_paise),
                                tr("finance.tally_page.as"): r.creates, tr("finance.tally_page.already_imported"): r.already, tr("finance.tally_page.not_created"): r.not_created} for r in plan.rows()]), hide_index=True, width="stretch", height=_fit(len(plan.rows())))  # fmt: skip
    st.caption(tr("finance.tally_page.new_customers_new_suppliers_new_products", new_customers=len(plan.new_customers), new_suppliers=len(plan.new_suppliers), new_products=len(plan.new_products), matched_products=len(plan.matched_products)))
    if plan.unknown_types:
        st.warning(tr("finance.tally_page.unknown_voucher_types_not_imported") + ", ".join(f"{md(name)} ({n})" for name, n in plan.unknown_types.items()), icon=":material/help:")
    cancelled = sum(p.status is Status.CANCELLED for p in plan.plans)
    if cancelled:
        st.caption(tr("finance.tally_page.cancelled_or_optional_in_tally_left", cancelled=cancelled))
    left_out = [p for p in plan.not_created() if p.status is not Status.CANCELLED]
    if left_out:
        with st.expander(tr("finance.tally_page.not_created_with_the_reason", left_out=len(left_out)), icon=":material/rule:"):
            st.dataframe(pd.DataFrame([{tr("finance.tally_page.type"): p.voucher.type_name, tr("finance.tally_page.number"): p.voucher.number, tr("finance.tally_page.date"): f"{p.voucher.day:%d %b %Y}" if p.voucher.day else "", tr("finance.tally_page.amount"): money(p.amount_paise),
                                        tr("finance.tally_page.status"): p.status.value.capitalize(), tr("finance.tally_page.reason"): p.reason} for p in left_out]), hide_index=True, width="stretch")  # fmt: skip


def _review(services: AppServices, ctx: BusinessContext, upload) -> None:
    file = upload.file
    st.caption(tr("finance.tally_page.vouchers_ledgers_stock_items", file_name=md(upload.file_name), vouchers=len(file.vouchers), ledgers=len(file.ledgers), stock_items=len(file.stock_items))
               + (tr("finance.tally_page.invalid_control_characters_were_removed", characters_removed=file.characters_removed) if file.characters_removed else ""))  # fmt: skip
    ledgers = _ledger_editor(services.tally.ledgers(ctx, upload))
    plan = services.tally.plan(ctx, upload, ledgers)
    choices = _journal_choices(plan)
    if choices:
        plan = services.tally.plan(ctx, upload, ledgers, choices)
    _dry_run(plan)
    made = sum(p.status is Status.CREATE for p in plan.plans)
    if not plan.has_work:
        st.caption(tr("finance.tally_page.everything_in_this_file_is_already"))
    if st.button(tr("finance.tally_page.import_vouchers", made=made), type="primary", icon=":material/download_done:", key=f"{KEY}_confirm", disabled=not plan.has_work):
        bar = st.progress(0.0, text=tr("finance.tally_page.importing_if_this_is_interrupted_it"))

        def progress(done: int, total: int) -> None:
            if done == total or done % max(1, total // 100) == 0:  # about a hundred steps, however long the file
                bar.progress(done / total, text=tr("finance.tally_page.importing_of_vouchers_if_this_is", done=done, total=total))

        try:
            result = services.tally.confirm(ctx, upload, ledgers, choices, on_progress=progress)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        st.session_state.pop(UPLOAD, None)
        st.session_state[FILE_VERSION] = st.session_state.get(FILE_VERSION, 0) + 1
        st.session_state[f"{KEY}_warnings"] = result.warnings
        flash(tr("finance.tally_page.imported_new_vouchers_were_already_imported", created=result.created, already=result.already, not_created=result.not_created))
        st.rerun()


def _reconciliation(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("finance.tally_page.reconciliation"))
    st.caption(tr("finance.tally_page.tally_s_totals_from_the_files"))
    rows = services.tally.reconciliation(ctx)
    if not rows:
        st.caption(tr("finance.tally_page.nothing_imported_from_tally_yet_after"))
        return
    different = [r for r in rows if r.difference_paise]
    if different:
        st.warning(tr("finance.tally_page.of_lines_differ_the_last_column", different=len(different), rows=len(rows)), icon=":material/difference:")
    else:
        st.success(tr("finance.tally_page.tally_s_totals_and_forqen_s"), icon=":material/check_circle:")
    st.dataframe(pd.DataFrame([{tr("finance.tally_page.month"): r.month, tr("finance.tally_page.voucher_type"): r.base, tr("finance.tally_page.vouchers"): r.vouchers, tr("finance.tally_page.tally"): money(r.tally_paise), tr("finance.tally_page.forqen"): money(r.forqen_paise),
                                tr("finance.tally_page.difference"): money(r.difference_paise), tr("finance.tally_page.why"): r.why} for r in rows]), hide_index=True, width="stretch", height=_fit(len(rows)))  # fmt: skip
    history = services.tally.imports(ctx)
    if history:
        with st.expander(tr("finance.tally_page.files_imported", history=len(history)), icon=":material/history:"):
            st.dataframe(pd.DataFrame([{tr("finance.tally_page.file"): h.file_name, tr("finance.tally_page.when"): h.created_at[:16].replace("T", " "), tr("finance.tally_page.created"): h.created, tr("finance.tally_page.already_imported"): h.already, tr("finance.tally_page.not_created"): h.not_created} for h in history]),
                         hide_index=True, width="stretch")  # fmt: skip
            _undo(services, ctx, history)


def _undo(services: AppServices, ctx: BusinessContext, history) -> None:
    """Newest first. Refused, with every reason, if anything else has come to depend on what the import created."""
    pick = st.selectbox(tr("finance.tally_page.import_to_undo"), history, format_func=lambda h: str(f"{h.file_name}, {h.created_at[:16].replace('T', ' ')}"), key=f"{KEY}_undo_pick")
    sure = st.checkbox(tr("finance.tally_page.remove_everything_this_import_created"), key=f"{KEY}_undo_sure")
    if st.button(tr("finance.tally_page.undo_this_import"), icon=":material/undo:", key=f"{KEY}_undo", disabled=not sure):
        try:
            removed = services.tally.undo(ctx, pick.id)
        except UndoBlocked as exc:
            st.error(tr("finance.tally_page.this_import_cannot_be_undone_because"), icon=":material/block:")
            for blocker in exc.blockers:
                st.markdown(f"- {md(blocker)}")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("finance.tally_page.import_undone_records_removed", removed=removed))
            st.rerun()


def render(services: AppServices, ctx: BusinessContext) -> None:
    page_header(tr("finance.tally_page.import_from_tally"), tr("finance.tally_page.bring_in_masters_and_vouchers_from"), eyebrow=finance_eyebrow(ctx))
    show_flash()
    for warning in st.session_state.pop(f"{KEY}_warnings", ()):
        st.warning(warning, icon=":material/warning:")
    st.info(tr("finance.tally_page.steps_to_be_checked_against_your", HELP=str(HELP)), icon=":material/info:")
    st.caption(tr("finance.tally_page.everything_runs_inside_forqen_the_file"))
    if ctx.business.is_sample:
        st.info(tr("finance.tally_page.this_is_a_sample_business_open"), icon=":material/info:")
    else:
        _upload(services, ctx)
        upload = st.session_state.get(UPLOAD)
        if upload is not None:
            _review(services, ctx, upload)
    _reconciliation(services, ctx)


__all__ = ["render"]
