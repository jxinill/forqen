"""Members (Workspace, Owners only): the team, their roles, pending invites and new invites.

Invite codes are shown once, right after they are created, with a message ready to copy into WhatsApp. ForQen only
stores a hash of each code, so a lost code cannot be shown again: revoke it and create a new one.
"""

from __future__ import annotations

from forqen.i18n import tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import ROLE_DESCRIPTIONS, Permission, Role
from forqen.services.auth import BusinessContext

from ..design.components import empty_state, notice, page_header, section_title
from ..design.formatting import md
from ..state import flash, show_flash

NEW_INVITE = "fq_new_invite"  # (code, message) of the invite just created: shown once, then forgotten
NEW_PASSWORD = "fq_new_temporary_password"  # (name, password) just issued: shown once, then forgotten


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(tr("members.members"), tr("members.who_can_use_this_business_and"), eyebrow=tr("members.workspace"))
    if ctx is None:
        empty_state(tr("members.no_business_selected"), tr("members.join_or_create_a_business_first"))
        return
    if not ctx.can(Permission.MEMBERS_MANAGE):
        notice(tr("members.only_an_owner_of_this_business"), tone="neutral")
        return
    show_flash()
    _show_once()
    accounts = services.accounts

    section_title(tr("members.team"))
    team = accounts.members(ctx)
    owner_count = sum(1 for _, role in team if role is Role.OWNER)
    for user, role in team:
        with st.container(border=True):
            left, middle, right = st.columns([3, 2, 2], vertical_alignment="center")
            left.markdown(f"**{md(user.display_name)}**  \n{md(user.email)}" + ("  \n" + tr("members.you") if user.id == ctx.principal.user.id else ""))
            new_role = middle.selectbox(tr("members.role"), list(Role), index=list(Role).index(role), format_func=lambda r: str(r.label),
                                        key=f"fq_role_{user.id}", label_visibility="collapsed")  # fmt: skip
            if new_role is not role:
                try:
                    accounts.change_role(ctx, user.id, new_role)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("members.is_now", display_name=md(user.display_name), label=new_role.label))
                    st.rerun()
            with right:
                if role is not Role.OWNER and st.button(tr("members.reset_password"), key=f"fq_reset_{user.id}"):
                    try:
                        temporary = accounts.reset_member_password(ctx, user.id)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        st.session_state[NEW_PASSWORD] = (user.display_name, temporary)
                        st.rerun()
                if role is Role.OWNER and owner_count == 1:
                    st.caption(tr("members.the_only_owner"))  # cannot be removed; the service refuses it too
                elif st.button(tr("members.remove"), key=f"fq_remove_{user.id}"):
                    try:
                        accounts.remove_member(ctx, user.id)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(tr("members.was_removed_from", display_name=md(user.display_name), name=md(ctx.business.name)))
                        st.rerun()

    section_title(tr("members.pending_invites"))
    pending = accounts.pending_invites(ctx)
    if not pending:
        st.caption(tr("members.no_pending_invites"))
    for invite in pending:
        left, right = st.columns([5, 1], vertical_alignment="center")
        left.markdown(tr("members.created_by_on_expires", label=invite.role.label, created_by=md(invite.created_by), created_at=invite.created_at, expires_at=invite.expires_at))  # fmt: skip
        if right.button(tr("members.revoke"), key=f"fq_revoke_{invite.id}"):
            try:
                accounts.revoke_invite(ctx, invite.id)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash(tr("members.invite_revoked_its_code_no_longer"))
                st.rerun()

    section_title(tr("members.invite_someone"))
    with st.form("fq_create_invite", border=True):
        role = st.selectbox(tr("members.role"), list(Role), index=list(Role).index(Role.VIEWER), format_func=lambda r: str(r.label))
        for described in Role:
            st.caption(f"**{described.label}.** {ROLE_DESCRIPTIONS[described]}")
        created = st.form_submit_button(tr("members.create_invite_code"), type="primary")
    if created:
        invite, code = accounts.create_invite(ctx, role)
        st.session_state[NEW_INVITE] = (code, accounts.share_message(ctx.business.name, code, invite.role, invite.expires_at))
        st.rerun()

    with st.expander(tr("members.recent_activity_in_this_business")):
        entries = services.businesses.recent_activity(ctx, limit=20) if ctx.can(Permission.AUDIT_VIEW) else []
        if entries:
            st.dataframe(pd.DataFrame([{tr("members.when"): e.created_at, tr("members.who"): e.actor_name or "—", tr("members.what"): e.details or e.action}
                                       for e in entries]), hide_index=True, width="stretch")  # fmt: skip


def _show_once() -> None:
    if invite := st.session_state.pop(NEW_INVITE, None):
        code, message = invite
        with st.container(border=True):
            st.success(tr("members.invite_created_copy_it_now_forqen"),
                       icon=":material/key:")  # fmt: skip
            st.markdown(tr("members.invite_code"))
            st.code(code, language=None)
            st.markdown(tr("members.message_to_share_on_whatsapp"))
            st.code(message, language=None, wrap_lines=True)
    if reset := st.session_state.pop(NEW_PASSWORD, None):
        name, temporary = reset
        with st.container(border=True):
            st.success(tr("members.temporary_password_for_give_it_to", name=md(name)), icon=":material/key:")  # fmt: skip
            st.code(temporary, language=None)


__all__ = ["render"]
