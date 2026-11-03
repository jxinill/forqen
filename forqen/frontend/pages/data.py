"""Your data: export everything, delete the business, leave it, or delete your account. Each action is shown only to the
roles allowed to use it, and every one of them is final."""

from __future__ import annotations

from forqen.i18n import tr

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
    section_title(tr("data.export_everything"))
    st.caption(tr("data.a_zip_file_with_one_spreadsheet"))  # fmt: skip
    if st.button(tr("data.prepare_export"), icon=":material/folder_zip:", key="fq_export"):
        with st.spinner(tr("data.collecting_every_record")):
            st.session_state[EXPORT_KEY] = (ctx.business.id, export_business(services, ctx))
    ready = st.session_state.get(EXPORT_KEY)
    if ready and ready[0] == ctx.business.id:
        slug = "".join(c if c.isalnum() else "-" for c in ctx.business.name.lower()).strip("-")
        st.download_button(tr("data.download_the_export_zip"), ready[1], f"forqen-{slug}-{date.today():%Y%m%d}.zip", "application/zip",
                           icon=":material/download:", type="primary")  # fmt: skip


def _delete_business(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("data.delete_this_business"))
    business = ctx.business
    if business.is_demo:
        st.caption(tr("data.seeded_demo_businesses_are_reset_with"))
        return
    if business.is_sample:
        st.caption(tr("data.this_sample_business_and_all_its"))
        with st.popover(tr("data.delete_this_sample_business"), icon=":material/delete:"):
            st.write(tr("data.delete_and_everything_in_it", name=md(business.name)))
            if st.button(tr("data.yes_delete_the_sample_business"), type="primary", key="fq_delete_sample"):
                _do_delete(services, ctx, business.name)
        return
    notice(tr("data.this_deletes_the_business_and_every") + _backups(services), title=tr("data.deleting_is_permanent"), tone="warning")  # fmt: skip
    typed = st.text_input(tr("data.type_the_business_name_to_confirm", name=md(business.name)), key="fq_delete_name")
    if st.button(tr("data.delete_this_business_permanently"), type="primary", icon=":material/delete_forever:", key="fq_delete_business",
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
    flash(tr("data.and_all_its_records_were_deleted", name=md(name)))
    st.rerun()


def _leave(services: AppServices, ctx: BusinessContext) -> None:
    section_title(tr("data.leave_this_business"))
    if ctx.role is Role.OWNER and services.accounts.owner_count(ctx) <= 1:
        st.caption(tr("data.you_are_the_only_owner_so"))
        return
    st.caption(tr("data.you_lose_access_to_this_business"))
    with st.popover(tr("data.leave_this_business"), icon=":material/logout:"):
        st.write(tr("data.leave", name=md(ctx.business.name)))
        if st.button(tr("data.yes_leave"), type="primary", key="fq_leave"):
            try:
                leave_business(services, ctx)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return
            st.session_state.pop(SESSION_BUSINESS_ID, None)
            flash(tr("data.you_left", name=md(ctx.business.name)))
            st.rerun()


def _delete_account(services: AppServices, principal: Principal) -> None:
    section_title(tr("data.delete_my_account"))
    blockers = account_blockers(services, principal)
    if blockers:
        st.caption(tr("data.you_are_the_only_owner_of") + ", ".join(md(b) for b in blockers) + ". Make another member an Owner, or delete the "
                   "business, before deleting your account, so no business is left without an Owner.")  # fmt: skip
        return
    st.caption(tr("data.deletes_your_sign_in_your_sessions") + _backups(services))  # fmt: skip
    with st.form("fq_delete_account", border=True):
        password = st.text_input(tr("data.your_password_to_confirm"), type="password", autocomplete="current-password")
        submitted = st.form_submit_button(tr("data.delete_my_account_permanently"), type="primary")
    if submitted:
        try:
            delete_account(services, principal, password)
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        for key in list(st.session_state):
            if str(key).startswith("fq_") or key in (SESSION_TOKEN, SESSION_BUSINESS_ID):
                del st.session_state[key]
        flash(tr("data.your_account_was_deleted"))
        st.rerun()


def render(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    page_header(tr("data.your_data"), tr("data.download_everything_or_delete_it"), eyebrow=tr("data.workspace"))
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
        st.caption(tr("data.demo_users_have_no_account_to"))


__all__ = ["render"]
