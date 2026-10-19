"""Your data: export everything, delete the business, leave it, or delete your account. Each action is shown only to the
roles allowed to use it, and every one of them is final."""

from __future__ import annotations

from datetime import date

import streamlit as st

from forqen.app_factory import AppServices
from forqen.data_control import account_blockers, backups_note, delete_account, delete_business, export_business, leave_business
from forqen.errors import ForqenError
from forqen.models.identity import Permission, Role
from forqen.services.auth import BusinessContext, Principal

from ..design.components import notice, page_header, section_title
from ..design.formatting import md
from ..state import SESSION_BUSINESS_ID, SESSION_TOKEN, flash, show_flash

EXPORT_KEY = "fq_export_zip"


def _backups(services: AppServices) -> str:
    return backups_note(services.settings.backup_keep_daily, services.settings.backup_keep_weekly)


def _export(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Export everything")
    st.caption("A ZIP file with one spreadsheet (CSV) per kind of record, your uploaded documents and a README explaining "
               "each file. Money is in rupees with paise, dates as YYYY-MM-DD. The export is recorded in the activity log.")  # fmt: skip
    if st.button("Prepare export", icon=":material/folder_zip:", key="fq_export"):
        with st.spinner("Collecting every record…"):
            st.session_state[EXPORT_KEY] = (ctx.business.id, export_business(services, ctx))
    ready = st.session_state.get(EXPORT_KEY)
    if ready and ready[0] == ctx.business.id:
        slug = "".join(c if c.isalnum() else "-" for c in ctx.business.name.lower()).strip("-")
        st.download_button("Download the export (ZIP)", ready[1], f"forqen-{slug}-{date.today():%Y%m%d}.zip", "application/zip",
                           icon=":material/download:", type="primary")  # fmt: skip


def _delete_business(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Delete this business")
    business = ctx.business
    if business.is_demo:
        st.caption("Seeded demo businesses are reset with tools/reset_demo_data.py, not deleted here.")
        return
    if business.is_sample:
        st.caption("This sample business and all its synthetic records are deleted in one step. Your real businesses are not affected.")
        with st.popover("Delete this sample business", icon=":material/delete:"):
            st.write(f"Delete “{md(business.name)}” and everything in it?")
            if st.button("Yes, delete the sample business", type="primary", key="fq_delete_sample"):
                _do_delete(services, ctx, business.name)
        return
    notice("This deletes the business and every record in it: transactions, invoices, orders, stock, staff, tasks, "
           "reminders, uploaded documents, the activity log, members' access and pending invites. It cannot be undone. "
           "Export first if you might need anything. " + _backups(services), title="Deleting is permanent", tone="warning")  # fmt: skip
    typed = st.text_input(f"Type the business name to confirm: {md(business.name)}", key="fq_delete_name")
    if st.button("Delete this business permanently", type="primary", icon=":material/delete_forever:", key="fq_delete_business",
                 disabled=" ".join(typed.split()) != business.name):  # fmt: skip
        _do_delete(services, ctx, typed)


def _do_delete(services: AppServices, ctx: BusinessContext, typed: str) -> None:
    name = ctx.business.name
    try:
        delete_business(services, ctx, typed)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return
    st.session_state.pop(SESSION_BUSINESS_ID, None)
    st.session_state.pop(EXPORT_KEY, None)
    flash(f"“{md(name)}” and all its records were deleted.")
    st.rerun()


def _leave(services: AppServices, ctx: BusinessContext) -> None:
    section_title("Leave this business")
    if ctx.role is Role.OWNER and services.accounts.owner_count(ctx) <= 1:
        st.caption("You are the only Owner, so you cannot leave. Make another member an Owner first, or delete the business.")
        return
    st.caption("You lose access to this business. Its records stay; an Owner can invite you again.")
    with st.popover("Leave this business", icon=":material/logout:"):
        st.write(f"Leave “{md(ctx.business.name)}”?")
        if st.button("Yes, leave", type="primary", key="fq_leave"):
            try:
                leave_business(services, ctx)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return
            st.session_state.pop(SESSION_BUSINESS_ID, None)
            flash(f"You left “{md(ctx.business.name)}”.")
            st.rerun()


def _delete_account(services: AppServices, principal: Principal) -> None:
    section_title("Delete my account")
    blockers = account_blockers(services, principal)
    if blockers:
        st.caption("You are the only Owner of " + ", ".join(md(b) for b in blockers) + ". Make another member an Owner, or delete the "
                   "business, before deleting your account, so no business is left without an Owner.")  # fmt: skip
        return
    st.caption("Deletes your sign-in, your sessions and your access to every business. Records you created stay in their "
               "businesses without your name attached. " + _backups(services))  # fmt: skip
    with st.form("fq_delete_account", border=True):
        password = st.text_input("Your password, to confirm", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("Delete my account permanently", type="primary")
    if submitted:
        try:
            delete_account(services, principal, password)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        for key in list(st.session_state):
            if str(key).startswith("fq_") or key in (SESSION_TOKEN, SESSION_BUSINESS_ID):
                del st.session_state[key]
        flash("Your account was deleted.")
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    page_header("Your data", "Download everything, or delete it.", eyebrow="Workspace")
    show_flash()
    principal = principal or (ctx.principal if ctx else None)
    if ctx is not None:
        if ctx.can(Permission.DATA_CONTROL):
            with st.container(border=True):
                _export(services, ctx)
            with st.container(border=True):
                _delete_business(services, ctx)
        else:
            st.info(f"Only an Owner can export or delete {md(ctx.business.name)}.", icon=":material/lock:")
        if principal is not None and principal.authenticated:
            with st.container(border=True):
                _leave(services, ctx)
    if principal is not None and principal.authenticated:
        with st.container(border=True):
            _delete_account(services, principal)
    elif principal is not None:
        st.caption("Demo users have no account to delete.")


__all__ = ["render"]
