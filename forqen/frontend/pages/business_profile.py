"""Business profile: view and edit (Owner/Admin only)."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ValidationError
from forqen.models.business import (
    INDIAN_STATES_AND_UTS,
    NAME_MAX_LENGTH,
    SUPPORTED_COUNTRIES,
    SUPPORTED_CURRENCIES,
    BusinessProfileInput,
    BusinessType,
)
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..design.components import activity_list, badge, empty_state, key_value_list, page_header, section_title
from ..design.formatting import timestamp
from ..state import flash, show_flash


def _index(options: list, value) -> int:
    return options.index(value) if value in options else 0


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Business profile", "Core details shared by every Forqen module.", eyebrow="Workspace")
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return

    show_flash()
    profile = services.businesses.get_profile(ctx)
    can_edit = ctx.can(Permission.BUSINESS_EDIT)
    if not can_edit:
        st.info(
            f"You have read-only access as **{ctx.role.label}**. Only an Owner or Admin can edit the business profile.",
            icon=":material/lock:",
        )

    form_col, meta_col = st.columns([3, 2], gap="medium")
    with form_col, st.container(border=True):
        key = profile.id  # keep widget state separate per business
        countries = list(SUPPORTED_COUNTRIES)
        currencies = list(SUPPORTED_CURRENCIES)
        types = list(BusinessType)
        states = ["", *INDIAN_STATES_AND_UTS]

        with st.form(f"profile_form_{key}", border=False):
            name = st.text_input("Business name", profile.name, max_chars=NAME_MAX_LENGTH, disabled=not can_edit)
            c1, c2 = st.columns(2)
            business_type = c1.selectbox(
                "Business type", types, _index(types, profile.business_type),
                format_func=lambda t: t.label, disabled=not can_edit,
            )  # fmt: skip
            country = c2.selectbox(
                "Country", countries, _index(countries, profile.country_code),
                format_func=lambda c: SUPPORTED_COUNTRIES[c].name, disabled=not can_edit,
            )  # fmt: skip
            state = c1.selectbox(
                "State / union territory", states, _index(states, profile.state),
                format_func=lambda s: s or "Not set", disabled=not can_edit,
            )  # fmt: skip
            city = c2.text_input("City", profile.city, disabled=not can_edit)
            currency = c1.selectbox(
                "Base currency", currencies, _index(currencies, profile.currency_code),
                format_func=lambda c: f"{c} — {SUPPORTED_CURRENCIES[c].name} ({SUPPORTED_CURRENCIES[c].symbol})",
                disabled=not can_edit,
                help="India and INR only for now. More markets can be added later.",
            )  # fmt: skip
            submitted = st.form_submit_button("Save changes", type="primary", disabled=not can_edit)

        if submitted:
            data = BusinessProfileInput(name, country, currency, business_type, state, city)
            try:
                services.businesses.update_profile(ctx, data)
            except ValidationError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                flash("Business profile saved.")
                st.rerun()

    with meta_col, st.container(border=True):
        st.markdown("**Record details**")
        if profile.is_demo:
            st.html(badge("Synthetic demo business", "warning"))
        key_value_list(
            [
                ("Business ID", profile.id),
                ("Your role", ctx.role.label),
                ("Created", timestamp(profile.created_at)),
                ("Last updated", timestamp(profile.updated_at)),
            ]
        )

    if ctx.can(Permission.AUDIT_VIEW):
        section_title("Recent activity")
        with st.container(border=True):
            activity_list(services.businesses.recent_activity(ctx, limit=10))
