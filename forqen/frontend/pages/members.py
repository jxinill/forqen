"""Members (Workspace, Owners only): the team, their roles, pending invites and new invites.

Invite codes are shown once, right after they are created, with a message ready to copy into WhatsApp. Forqen only
stores a hash of each code, so a lost code cannot be shown again: revoke it and create a new one.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission, Role
from forqen.services.auth import BusinessContext

from ..design.components import empty_state, notice, page_header, section_title
from ..design.formatting import md
from ..state import flash, show_flash

NEW_INVITE = "fq_new_invite"  # (code, message) of the invite just created: shown once, then forgotten
NEW_PASSWORD = "fq_new_temporary_password"  # (name, password) just issued: shown once, then forgotten


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Members", "Who can use this business, and what they can do.", eyebrow="Workspace")
    if ctx is None:
        empty_state("No business selected", "Join or create a business first.")
        return
    if not ctx.can(Permission.MEMBERS_MANAGE):
        notice("Only an Owner of this business can manage its members.", tone="neutral")
        return
    show_flash()
    _show_once()
    accounts = services.accounts

    section_title("Team")
    team = accounts.members(ctx)
    owner_count = sum(1 for _, role in team if role is Role.OWNER)
    for user, role in team:
        with st.container(border=True):
            left, middle, right = st.columns([3, 2, 2], vertical_alignment="center")
            left.markdown(f"**{md(user.display_name)}**  \n{md(user.email)}" + ("  \n*(you)*" if user.id == ctx.principal.user.id else ""))
            new_role = middle.selectbox("Role", list(Role), index=list(Role).index(role), format_func=lambda r: r.label,
                                        key=f"fq_role_{user.id}", label_visibility="collapsed")  # fmt: skip
            if new_role is not role:
                try:
                    accounts.change_role(ctx, user.id, new_role)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(f"{md(user.display_name)} is now {new_role.label}.")
                    st.rerun()
            with right:
                if role is not Role.OWNER and st.button("Reset password", key=f"fq_reset_{user.id}"):
                    try:
                        temporary = accounts.reset_member_password(ctx, user.id)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        st.session_state[NEW_PASSWORD] = (user.display_name, temporary)
                        st.rerun()
                if role is Role.OWNER and owner_count == 1:
                    st.caption("The only Owner")  # cannot be removed; the service refuses it too
                elif st.button("Remove", key=f"fq_remove_{user.id}"):
                    try:
                        accounts.remove_member(ctx, user.id)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash(f"{md(user.display_name)} was removed from {md(ctx.business.name)}.")
                        st.rerun()

    section_title("Pending invites")
    pending = accounts.pending_invites(ctx)
    if not pending:
        st.caption("No pending invites.")
    for invite in pending:
        left, right = st.columns([5, 1], vertical_alignment="center")
        left.markdown(f"{invite.role.label} · created by {md(invite.created_by)} on {invite.created_at:%d %b %Y} · "
                      f"expires {invite.expires_at:%d %b %Y}")  # fmt: skip
        if right.button("Revoke", key=f"fq_revoke_{invite.id}"):
            try:
                accounts.revoke_invite(ctx, invite.id)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash("Invite revoked. Its code no longer works.")
                st.rerun()

    section_title("Invite someone")
    with st.form("fq_create_invite", border=True):
        role = st.selectbox("Role", list(Role), index=list(Role).index(Role.VIEWER), format_func=lambda r: r.label)
        st.caption("Viewer: sees figures. Accountant: also imports and edits records. Admin: also edits the business "
                   "profile. Owner: everything, including members.")  # fmt: skip
        created = st.form_submit_button("Create invite code", type="primary")
    if created:
        invite, code = accounts.create_invite(ctx, role)
        st.session_state[NEW_INVITE] = (code, accounts.share_message(ctx.business.name, code, invite.role, invite.expires_at))
        st.rerun()

    with st.expander("Recent activity in this business"):
        entries = services.businesses.recent_activity(ctx, limit=20) if ctx.can(Permission.AUDIT_VIEW) else []
        if entries:
            st.dataframe(pd.DataFrame([{"When": e.created_at, "Who": e.actor_name or "—", "What": e.details or e.action}
                                       for e in entries]), hide_index=True, width="stretch")  # fmt: skip


def _show_once() -> None:
    if invite := st.session_state.pop(NEW_INVITE, None):
        code, message = invite
        with st.container(border=True):
            st.success("Invite created. Copy it now: Forqen stores only a scrambled form and cannot show this code again.",
                       icon=":material/key:")  # fmt: skip
            st.markdown("**Invite code**")
            st.code(code, language=None)
            st.markdown("**Message to share on WhatsApp**")
            st.code(message, language=None, wrap_lines=True)
    if reset := st.session_state.pop(NEW_PASSWORD, None):
        name, temporary = reset
        with st.container(border=True):
            st.success(f"Temporary password for {md(name)}. Give it to them in person or by phone; it is shown only once. "
                       "They must choose a new password when they sign in.", icon=":material/key:")  # fmt: skip
            st.code(temporary, language=None)


__all__ = ["render"]
