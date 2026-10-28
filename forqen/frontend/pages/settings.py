"""Settings: the signed-in person's account, the business, its AI and privacy choices, and links to the team, the
business's data and the Privacy page. Each section shows only what the person's role may use. Nothing technical
(environment, database, AI service, timeouts) is shown here: that belongs in the server's configuration and logs."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BUSINESS_TYPE_CHOICES, MONTH_NAMES, BusinessProfileInput
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext, Principal

from ..design.components import key_value_list, page_header, section_title
from ..state import SESSION_TOKEN, flash, page_link, show_flash, switch_business
from .account import _change_password_form

AI_SENTENCE = ("When on, Forqen asks an AI service to write explanations from summarised, verified figures. When off, "
               "nothing is ever sent to an AI service, and every page, figure and verified answer still works.")  # fmt: skip
NAMES_SENTENCE = ("When off, customer, supplier and staff names are replaced with labels like “Customer A” before anything "
                  "is sent to the AI. Task and reminder text is never sent either way.")  # fmt: skip


def _saved(message: str) -> None:
    flash(message)
    st.rerun()


def _account(services: AppServices, principal: Principal) -> None:
    section_title("Account")
    with st.container(border=True):
        with st.form("fq_settings_name", border=False):
            name = st.text_input("Your name", value=principal.user.display_name, max_chars=80)
            st.text_input("Email", value=principal.user.email, disabled=True, help="Your email is your sign-in and cannot be changed.")
            if st.form_submit_button("Save name", type="primary"):
                try:
                    services.accounts.rename(principal, name)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved("Your name was saved.")
    with st.expander("Change password", icon=":material/key:"):
        st.caption("Changing your password signs you out on every other device and browser tab.")
        _change_password_form(services, principal)
    with st.expander("Join another business", icon=":material/group_add:"):
        st.caption("Enter the invite code a business Owner shared with you.")
        with st.form("fq_join", border=False, clear_on_submit=True):
            code = st.text_input("Invite code", placeholder="FQ-XXXX-XXXX-XXXX")
            joined = st.form_submit_button("Join")
        if joined:
            try:
                business_id = services.accounts.join_with_invite(principal, code)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                switch_business(business_id)
                _saved("You joined the business. It is now selected in the sidebar.")
    if st.button("Sign out", icon=":material/logout:", key="fq_settings_sign_out"):
        services.accounts.sign_out(st.session_state.get(SESSION_TOKEN))
        for key in list(st.session_state):
            if str(key).startswith("fq_"):
                del st.session_state[key]
        st.rerun()


def _business(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    section_title("Business")
    owner, editor = ctx.can(Permission.DATA_CONTROL), ctx.can(Permission.BUSINESS_EDIT)
    with st.container(border=True):
        if not editor:
            key_value_list([("Name", business.name), ("Type", business.business_type.label), ("City", business.city or "—"),
                            ("Financial year starts in", MONTH_NAMES[business.fy_start_month - 1])])  # fmt: skip
            st.caption("Only an Owner or Admin can change these.")
            return
        types = list(BUSINESS_TYPE_CHOICES)
        with st.form("fq_settings_business", border=False):
            name = st.text_input("Business name", value=business.name, max_chars=120)
            kind = st.selectbox("Business type", types, index=types.index(business.business_type) if business.business_type in types
                                else len(types) - 1, format_func=lambda t: t.label)  # fmt: skip
            city = st.text_input("City (optional)", value=business.city, max_chars=80)
            month = st.selectbox("Financial year starts in", list(range(1, 13)), index=business.fy_start_month - 1,
                                 format_func=lambda m: MONTH_NAMES[m - 1], disabled=not owner,
                                 help=None if owner else "Only an Owner can change the financial year.")  # fmt: skip
            if st.form_submit_button("Save business details", type="primary"):
                try:
                    services.businesses.update_profile(ctx, BusinessProfileInput(name, business.country_code, business.currency_code,
                                                                                 kind, business.state, city))  # fmt: skip
                    if owner and month != business.fy_start_month:
                        services.businesses.set_choices(ctx, ai_enabled=business.ai_enabled, share_names=business.share_names,
                                                        fy_start_month=month)  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved("Business details saved. The change is recorded in the activity log.")


def _payments(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: the UPI ID and name used in WhatsApp payment reminders."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    business = ctx.business
    section_title("Payments")
    with st.container(border=True):
        with st.form("fq_settings_payments", border=False):
            upi = st.text_input("UPI ID (optional)", value=business.upi_id, max_chars=120, placeholder="yourshop@okbank",
                                help="Added as a UPI payment link to payment reminders, with the amount and invoice numbers.")
            payee = st.text_input("Name shown for payments (optional)", value=business.payee_name, max_chars=60,
                                  placeholder=business.name, help="Used in reminders and the UPI link. Your business name if empty.")
            if st.form_submit_button("Save payment details", type="primary"):
                try:
                    services.businesses.set_payment_details(ctx, upi_id=upi, payee_name=payee)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved("Payment details saved. The change is recorded in the activity log.")


def _ai_and_privacy(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    section_title("AI and privacy")
    with st.container(border=True):
        if not ctx.can(Permission.DATA_CONTROL):
            key_value_list([("AI explanations", "On" if business.ai_enabled else "Off"),
                            ("Names shared with the AI", "Yes" if business.share_names else "No")])  # fmt: skip
            st.caption("Only an Owner can change these.")
        else:
            with st.form("fq_choices", border=False):
                ai = st.toggle("Use AI to write explanations", value=business.ai_enabled)
                st.caption(AI_SENTENCE)
                names = st.toggle("Share customer, supplier and staff names with the AI", value=business.share_names)
                st.caption(NAMES_SENTENCE)
                if st.form_submit_button("Save AI choices", type="primary"):
                    try:
                        services.businesses.set_choices(ctx, ai_enabled=ai, share_names=names, fy_start_month=business.fy_start_month)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        _saved("AI choices saved. The change is recorded in the activity log.")
        page_link("privacy", "What is sent, and when: Privacy", ":material/shield:")


PATH_LABELS = {"template": "Verified answer", "verified_figures": "Verified figures (AI off)", "ai": "AI written, checked",
               "ai_rejected": "AI answer rejected, verified figures shown", "ai_error": "AI unavailable, verified figures shown",
               "ai_general": "General explanation, no business data"}  # fmt: skip


def _tools_and_dates(entry) -> str:
    parts = []
    for t in entry.tools:
        dates = f"{t.start} to {t.end}" if t.start and t.end else "no dates"
        parts.append(f"{t.tool}: {dates}" + (f" ({t.period})" if t.period else ""))
    return "; ".join(parts) or "No tools"


def _assistant_activity(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: how the assistant's answers went, and the questions people marked as not helpful."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    section_title("Assistant activity")
    with st.container(border=True):
        summary = services.questions.summary(ctx)
        days = services.questions.retention_days
        st.caption(f"Questions asked in this business, with customer, supplier and staff names hidden. Only Owners see this. "
                   f"Entries are deleted after {days} days.")  # fmt: skip
        if not summary.questions:
            st.caption("No questions yet.")
            return
        key_value_list([("Questions", f"{summary.questions:,}"),
                        *((PATH_LABELS.get(p, p), f"{n:,}") for p, n in sorted(summary.by_path.items(), key=lambda x: -x[1])),
                        ("AI answers rejected by the figure check", f"{summary.rejected:,}"),
                        ("Thumbs up", f"{summary.thumbs_up:,}"), ("Thumbs down", f"{summary.thumbs_down:,}")])  # fmt: skip
        if summary.down_by_reason:
            st.markdown("**Thumbs down by reason**")
            key_value_list([(reason, f"{n:,}") for reason, n in sorted(summary.down_by_reason.items(), key=lambda x: -x[1])])
        down = services.questions.thumbs_down(ctx)
        if down:
            st.markdown("**Questions marked not helpful**")
            st.dataframe(pd.DataFrame([{"Asked": q.created_at[:10], "Question": q.entry.question, "Reason": q.feedback_reason or "—",
                                        "Answered by": PATH_LABELS.get(q.entry.answer_path, q.entry.answer_path),
                                        "Tools and exact dates": _tools_and_dates(q.entry)} for q in down]),
                         hide_index=True, width="stretch")  # fmt: skip


def _links(ctx: BusinessContext | None) -> None:
    section_title("Team and your data")
    with st.container(border=True):
        if ctx is not None and ctx.can(Permission.MEMBERS_MANAGE):
            page_link("members", "Team: invite people and manage their roles", ":material/group:")
        page_link("data", "Your data: export, leave the business, delete the business or your account", ":material/folder_zip:")


def render(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    page_header("Settings", "Your account, your business and how Forqen uses AI.", eyebrow="Workspace")
    show_flash()
    principal = principal or (ctx.principal if ctx else None)
    if principal is not None and principal.authenticated:
        _account(services, principal)
    if ctx is not None:
        _business(services, ctx)
        _payments(services, ctx)
        _ai_and_privacy(services, ctx)
        _assistant_activity(services, ctx)
    _links(ctx)


__all__ = ["AI_SENTENCE", "NAMES_SENTENCE", "render"]
