"""Import from Tally: upload an XML export, see what it would become, change any mapping, choose journals, and confirm. Then the reconciliation, by voucher type and
month. Owner and Accountant. Everything runs locally: nothing here is sent to an AI provider."""

from __future__ import annotations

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
NOT_IMPORTED = "Do not import"
HELP = ("Export your masters and your vouchers from Tally as XML, for the date range you want, and upload the file here. You can upload a later export whenever you like: "
        "what is already imported is recognised and only new vouchers are added.")  # fmt: skip


def _fit(rows: int) -> int:
    """Every row in view, up to a long table's scrolling."""
    return min(38 + 35 * rows, 600)


def _upload(services: AppServices, ctx: BusinessContext) -> None:
    uploaded = st.file_uploader("Tally XML export", type=["xml"], key=f"{KEY}_file_{st.session_state.get(FILE_VERSION, 0)}", max_upload_size=MAX_FILE_BYTES // (1024 * 1024),
                                help="Masters and vouchers, in UTF-8 or UTF-16. Read here only: nothing is saved until you confirm.")  # fmt: skip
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
    section_title("Ledgers")
    st.caption("How each ledger is read. Change any of them; your choices are remembered for next time.")
    table = pd.DataFrame([{"Ledger": m.name, "Tally group": m.group or ("Not in the masters" if not m.in_masters else ""), "Treat as": m.role.value, "Category": m.category,
                           "Remembered": "Yes" if m.remembered else ""} for m in ledgers.values()])  # fmt: skip
    edited = st.data_editor(table, hide_index=True, width="stretch", key=f"{KEY}_ledgers", disabled=["Ledger", "Tally group", "Remembered"], num_rows="fixed",
                            column_config={"Treat as": st.column_config.SelectboxColumn(options=[r.value for r in Role], required=True), "Category": st.column_config.TextColumn(max_chars=60)})  # fmt: skip
    out = {}
    for row in edited.to_dict("records"):
        m = ledgers[row["Ledger"]]
        role = Role(row["Treat as"])
        category = str(row["Category"] or "").strip()
        out[m.name] = LedgerMap(m.name, role, category or (m.name if role in ROLE_NEEDS_CATEGORY else ""), m.group, m.in_masters, m.remembered)
    return out


def _journal_choices(plan) -> dict[str, JournalChoice]:
    """A journal is imported only if the owner chooses a type for it here."""
    journals = plan.journals()
    section_title("Journals")
    st.caption("Journals are never guessed. Each one stays out unless you choose what it is.")
    if not journals:
        st.caption("This file has no journals to map.")
        return {}
    labels = {t.label: t for t in TransactionType}
    choices = {}
    for p in journals:
        v = p.voucher
        with st.container(border=True):
            st.markdown(f"**Journal {md(v.number or 'with no number')}** · {v.day:%d %b %Y} · {money(p.amount_paise)}" + (f" · {md(v.narration)}" if v.narration else ""))
            st.dataframe(pd.DataFrame([{"Ledger": e.ledger, "Debit": money(-e.amount_paise) if e.amount_paise < 0 else "", "Credit": money(e.amount_paise) if e.amount_paise > 0 else ""} for e in v.entries]),
                         hide_index=True, width="stretch")  # fmt: skip
            left, right = st.columns(2)
            picked = left.selectbox("Import as", [NOT_IMPORTED, *labels], key=f"{KEY}_j_{v.key}_type")
            category = right.text_input("Category", key=f"{KEY}_j_{v.key}_cat", max_chars=60, disabled=picked == NOT_IMPORTED)
            if picked != NOT_IMPORTED:
                choices[v.key] = JournalChoice(labels[picked], category.strip() or "Journal")
    return choices


def _dry_run(plan) -> None:
    section_title("Dry run")
    st.caption("What the file holds next to what Forqen would create. Nothing has been saved.")
    st.dataframe(pd.DataFrame([{"Voucher type": r.base, "In the file": r.in_file, "File total": money(r.in_file_paise), "Forqen would create": r.create, "Total created": money(r.create_paise),
                                "As": r.creates, "Already imported": r.already, "Not created": r.not_created} for r in plan.rows()]), hide_index=True, width="stretch", height=_fit(len(plan.rows())))  # fmt: skip
    st.caption(f"New customers {len(plan.new_customers)} · new suppliers {len(plan.new_suppliers)} · new products {len(plan.new_products)} · products matched by exact name {len(plan.matched_products)}")
    if plan.unknown_types:
        st.warning("Unknown voucher types, not imported: " + ", ".join(f"{md(name)} ({n})" for name, n in plan.unknown_types.items()), icon=":material/help:")
    cancelled = sum(p.status is Status.CANCELLED for p in plan.plans)
    if cancelled:
        st.caption(f"{cancelled} cancelled or optional in Tally: left out of every total.")
    left_out = [p for p in plan.not_created() if p.status is not Status.CANCELLED]
    if left_out:
        with st.expander(f"Not created ({len(left_out)}), with the reason", icon=":material/rule:"):
            st.dataframe(pd.DataFrame([{"Type": p.voucher.type_name, "Number": p.voucher.number, "Date": f"{p.voucher.day:%d %b %Y}" if p.voucher.day else "", "Amount": money(p.amount_paise),
                                        "Status": p.status.value.capitalize(), "Reason": p.reason} for p in left_out]), hide_index=True, width="stretch")  # fmt: skip


def _review(services: AppServices, ctx: BusinessContext, upload) -> None:
    file = upload.file
    st.caption(f"{md(upload.file_name)}: {len(file.vouchers)} vouchers, {len(file.ledgers)} ledgers, {len(file.stock_items)} stock items."
               + (f" {file.characters_removed} invalid control characters were removed." if file.characters_removed else ""))  # fmt: skip
    ledgers = _ledger_editor(services.tally.ledgers(ctx, upload))
    plan = services.tally.plan(ctx, upload, ledgers)
    choices = _journal_choices(plan)
    if choices:
        plan = services.tally.plan(ctx, upload, ledgers, choices)
    _dry_run(plan)
    made = sum(p.status is Status.CREATE for p in plan.plans)
    if not plan.has_work:
        st.caption("Everything in this file is already imported or listed above, so there is nothing new to import.")
    if st.button(f"Import {made} vouchers", type="primary", icon=":material/download_done:", key=f"{KEY}_confirm", disabled=not plan.has_work):
        bar = st.progress(0.0, text="Importing. If this is interrupted, it is safe to import the file again.")

        def progress(done: int, total: int) -> None:
            if done == total or done % max(1, total // 100) == 0:  # about a hundred steps, however long the file
                bar.progress(done / total, text=f"Importing: {done} of {total} vouchers. If this is interrupted, it is safe to import the file again.")

        try:
            result = services.tally.confirm(ctx, upload, ledgers, choices, on_progress=progress)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        st.session_state.pop(UPLOAD, None)
        st.session_state[FILE_VERSION] = st.session_state.get(FILE_VERSION, 0) + 1
        st.session_state[f"{KEY}_warnings"] = result.warnings
        flash(f"Imported {result.created} new vouchers. {result.already} were already imported and {result.not_created} were not imported.")
        st.rerun()


def _reconciliation(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Reconciliation")
    st.caption("Tally's totals from the files, next to what Forqen holds now, by voucher type and month. Differences are always shown.")
    rows = services.tally.reconciliation(ctx)
    if not rows:
        st.caption("Nothing imported from Tally yet. After an import, this shows Tally's totals next to Forqen's.")
        return
    different = [r for r in rows if r.difference_paise]
    if different:
        st.warning(f"{len(different)} of {len(rows)} lines differ. The last column says why. Map the journals or check the vouchers listed, then import the file again.", icon=":material/difference:")
    else:
        st.success("Tally's totals and Forqen's are the same on every line.", icon=":material/check_circle:")
    st.dataframe(pd.DataFrame([{"Month": r.month, "Voucher type": r.base, "Vouchers": r.vouchers, "Tally": money(r.tally_paise), "Forqen": money(r.forqen_paise),
                                "Difference": money(r.difference_paise), "Why": r.why} for r in rows]), hide_index=True, width="stretch", height=_fit(len(rows)))  # fmt: skip
    history = services.tally.imports(ctx)
    if history:
        with st.expander(f"Files imported ({len(history)})", icon=":material/history:"):
            st.dataframe(pd.DataFrame([{"File": h.file_name, "When": h.created_at[:16].replace("T", " "), "Created": h.created, "Already imported": h.already, "Not created": h.not_created} for h in history]),
                         hide_index=True, width="stretch")  # fmt: skip
            _undo(services, ctx, history)


def _undo(services: AppServices, ctx: BusinessContext, history) -> None:
    """Newest first. Refused, with every reason, if anything else has come to depend on what the import created."""
    pick = st.selectbox("Import to undo", history, format_func=lambda h: f"{h.file_name}, {h.created_at[:16].replace('T', ' ')}", key=f"{KEY}_undo_pick")
    sure = st.checkbox("Remove everything this import created", key=f"{KEY}_undo_sure")
    if st.button("Undo this import", icon=":material/undo:", key=f"{KEY}_undo", disabled=not sure):
        try:
            removed = services.tally.undo(ctx, pick.id)
        except UndoBlocked as exc:
            st.error("This import cannot be undone, because other records now depend on it:", icon=":material/block:")
            for blocker in exc.blockers:
                st.markdown(f"- {md(blocker)}")
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(f"Import undone: {removed} records removed.")
            st.rerun()


def render(services: AppServices, ctx: BusinessContext) -> None:
    page_header("Import from Tally", "Bring in masters and vouchers from a Tally XML export. You see everything before it is saved.", eyebrow=finance_eyebrow(ctx))
    show_flash()
    for warning in st.session_state.pop(f"{KEY}_warnings", ()):
        st.warning(warning, icon=":material/warning:")
    st.info(f"**Steps to be checked against your Tally version.** {HELP}", icon=":material/info:")
    st.caption("Everything runs inside Forqen. The file is kept with this business's documents once you import it, and deleted with the business. Nothing is sent to an AI provider.")
    if ctx.business.is_sample:
        st.info("This is a sample business. Open your own business to import from Tally.", icon=":material/info:")
    else:
        _upload(services, ctx)
        upload = st.session_state.get(UPLOAD)
        if upload is not None:
            _review(services, ctx, upload)
    _reconciliation(services, ctx)


__all__ = ["render"]
