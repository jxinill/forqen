"""Settings (Settings.dc.html, Phase 8.3): its own screen, with "Back to ForQen" and a grouped list on the left (Your
account, Business, Assistant, Data and privacy, ForQen) and one row per setting: the title, a plain description, and the
control on the right.

Every row is wired to a setting that exists; a row with nothing behind it is left out (no billing, no two step sign in,
no email notifications). Role rules are the services' own: a row someone may only read shows its value, and the service
refuses a change from anyone not allowed to make it.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.i18n import LANGUAGES, tr
from forqen.models.business import BUSINESS_TYPE_CHOICES, MONTH_NAMES, BusinessProfileInput, InvoiceProfile
from forqen.models.dates import long_date
from forqen.models.gst import STATE_NAMES
from forqen.models.identity import APPEARANCES, ROLE_DESCRIPTIONS, Permission, Role
from forqen.services.accounts import mask_email
from forqen.services.auth import BusinessContext, Principal
from forqen.services.security.devices import is_phone

from ..state import CURRENT_PRINCIPAL, SESSION_TOKEN, flash, page_link, show_flash, switch_business


def S(key: str, **values: object) -> str:  # noqa: N802  (the page's own strings)
    return tr(f"settings_screen.{key}", **values)


def _saved(message: str) -> None:
    flash(message)
    st.rerun()


def _principal(ctx: BusinessContext | None) -> Principal | None:
    return CURRENT_PRINCIPAL.get() or (ctx.principal if ctx else None)


def _error(exc: ForqenError) -> None:
    st.error(exc.user_message, icon=":material/error:")


# ------------------------------------------------------------------------------------------------------- building blocks


@contextmanager
def card(title: str, key: str, *, danger: bool = False) -> Iterator[None]:
    """A titled group of setting rows."""
    if title:
        st.html(f'<h2 class="fq-set-h2">{escape(title)}</h2>')
    with st.container(key=f"fq-set-card-{'danger-' if danger else ''}{key}"):
        yield


def row(key: str, title: str, desc: str = "", *, danger: bool = False):
    """One setting: the title and a plain description on the left; returns the container for its control (right)."""
    line = st.container(horizontal=True, vertical_alignment="center", gap="medium", key=f"fq-set-row-{key}")
    line.html(f'<div class="fq-set-text{" danger" if danger else ""}"><div class="t">{escape(title)}</div>'
              + (f'<div class="d">{escape(desc)}</div>' if desc else "") + "</div>", width="stretch")  # fmt: skip
    return line.container(width="content", key=f"fq-set-ctl-{key}")


def value(text: str) -> None:
    st.html(f'<span class="fq-set-value">{escape(text)}</span>', width="content")


def avatar_html(name: str, photo: bytes | None, *, size: int = 104) -> str:
    """The profile photo, or the person's initials on a soft tile when there is none."""
    if photo:
        data = base64.b64encode(photo).decode("ascii")
        return f'<img class="fq-avatar-big" src="data:image/png;base64,{data}" alt="{escape(name)}" width="{size}" height="{size}">'
    from ..main import initials

    return f'<div class="fq-avatar-big" role="img" aria-label="{escape(name)}">{escape(initials(name))}</div>'


def _ago(moment: datetime, now: datetime) -> str:
    seconds = max(0, int((now - moment).total_seconds()))
    if seconds < 120:
        return S("active_now")
    if seconds < 3600:
        return S("last_active_minutes", n=seconds // 60)
    if seconds < 86400:
        return S("last_active_hours", n=seconds // 3600)
    return S("last_active_days", n=seconds // 86400)


# --------------------------------------------------------------------------------------------------------------- Account


def account(services: AppServices, ctx: BusinessContext | None) -> None:
    """Account: photo, name, email; change password, sign out everywhere, log out; your businesses; how you sign in; where
    you are signed in."""
    show_flash()
    principal = _principal(ctx)
    if principal is None or not principal.authenticated:
        st.caption(S("demo_no_account"))
        return
    token = st.session_state.get(SESSION_TOKEN)
    left, right = st.columns([1, 2], gap="large")
    with left:
        _profile_card(services, principal)
        with st.container(key="fq-set-links"):
            page_link("settings-security", S("change_password"))
            if st.button(S("sign_out_all_devices"), key="fq_set_out_all", type="tertiary"):
                services.accounts.sign_out_everywhere(principal)
                _forget_session()
            if st.button(S("log_out"), key="fq_set_log_out", type="tertiary"):
                services.accounts.sign_out(token)
                _forget_session()
    with right:
        _businesses(services, principal, ctx)
        _how_you_sign_in(services, principal)
        _where_signed_in(services, principal, token)


def _forget_session() -> None:
    for key in list(st.session_state):
        if str(key).startswith("fq_"):
            del st.session_state[key]
    st.rerun()


def _profile_card(services: AppServices, principal: Principal) -> None:
    name = principal.user.display_name
    with st.container(key="fq-set-profile"):
        with st.container(horizontal=True, horizontal_alignment="center", key="fq-set-photo"):
            st.html(avatar_html(name, services.accounts.photo(principal)), width="content")
            with st.container(width="content", key="fq-set-photo-btn"), st.popover("", icon=":material/photo_camera:", help=S("change_photo")):
                st.caption(S("photo_rules"))
                upload = st.file_uploader(S("choose_a_photo"), type=["png", "jpg", "jpeg", "webp"], key="fq_set_photo_file")
                if upload is not None and st.button(S("save_photo"), key="fq_set_photo_save", type="primary"):
                    try:
                        services.accounts.set_photo(principal, upload.getvalue())
                    except ForqenError as exc:
                        _error(exc)
                    else:
                        _saved(S("photo_saved"))
                if services.accounts.photo(principal) and st.button(S("remove_photo"), key="fq_set_photo_remove"):
                    services.accounts.remove_photo(principal)
                    _saved(S("photo_removed"))
        version = st.session_state.setdefault("fq_set_name_v", 0)
        with st.form(f"fq_set_name_{version}", border=False):
            new_name = st.text_input(S("your_name"), value=name, max_chars=80)
            st.html(f'<div class="fq-set-email"><span>{escape(S("email"))}</span><b>{escape(mask_email(principal.user.email))}</b></div>')
            cancel_col, save_col = st.columns(2)
            cancelled = cancel_col.form_submit_button(S("cancel"), width="stretch")
            saved = save_col.form_submit_button(S("save"), type="primary", width="stretch")
        if cancelled:
            st.session_state["fq_set_name_v"] = version + 1  # a fresh form: the typed name is dropped
            st.rerun()
        if saved and new_name.strip() != name:
            try:
                services.accounts.rename(principal, new_name)
            except ForqenError as exc:
                _error(exc)
            else:
                _saved(S("name_saved"))


def _businesses(services: AppServices, principal: Principal, ctx: BusinessContext | None) -> None:
    options = services.access.accessible_businesses(principal)
    head = st.container(horizontal=True, vertical_alignment="center", key="fq-set-biz-head")
    head.html(f'<h2 class="fq-set-h2 inline">{escape(S("your_businesses", n=len(options)))}</h2>', width="stretch")
    with head.container(width="content", key="fq-set-join"), st.popover(S("join_with_a_code")):
        st.caption(tr("settings.enter_the_invite_code_a_business"))
        with st.form("fq_set_join", border=False, clear_on_submit=True):
            code = st.text_input(tr("settings.invite_code"), placeholder=tr("settings.fq_xxxx_xxxx_xxxx"))
            joined = st.form_submit_button(tr("settings.join"), type="primary")
        if joined:
            try:
                business_id = services.accounts.join_with_invite(principal, code)
            except ForqenError as exc:
                _error(exc)
            else:
                switch_business(business_id)
                _saved(tr("settings.you_joined_the_business_it_is"))
    with st.container(key="fq-set-list-biz"):
        for business, role in options:
            from ..main import initials

            detail = S("sample_business") if business.is_sample else business.location
            if ctx is not None and business.id == ctx.business.id:
                detail = f"{detail} · {S('current')}" if detail else S("current")
            st.html(f'<div class="fq-set-item"><span class="tile">{escape(initials(business.name))}</span>'
                    f'<span class="txt"><b>{escape(business.name)}</b><small>{escape(detail)}</small></span>'
                    f'<span class="role">{escape(str(role.label))}</span></div>')  # fmt: skip


def _how_you_sign_in(services: AppServices, principal: Principal) -> None:
    st.html(f'<h2 class="fq-set-h2">{escape(S("how_you_sign_in"))}</h2>')
    with st.container(key="fq-set-list-signin"):
        changed = services.accounts.password_changed_at(principal)
        line = st.container(horizontal=True, vertical_alignment="center", key="fq-set-signin-password")
        line.html(f'<div class="fq-set-item"><span class="tile msr">lock</span><span class="txt"><b>{escape(S("email_and_password"))}</b>'
                  f'<small>{escape(S("last_changed", day=long_date(changed.date())) if changed else S("never_changed"))}</small></span></div>', width="stretch")  # fmt: skip
        with line.container(width="content", key="fq-set-change-link"):  # plain text, no page icon
            page_link("settings-security", S("change"))
        linked = [email for provider, email in services.accounts.linked_providers(principal) if provider == "google"]
        if linked or getattr(services, "google", None) is not None:
            detail = S("google_connected", email=linked[0]) if linked else S("google_not_connected")
            st.html(f'<div class="fq-set-item"><span class="tile g">G</span><span class="txt"><b>Google</b><small>{escape(detail)}</small></span></div>')


def _where_signed_in(services: AppServices, principal: Principal, token: str | None) -> None:
    st.html(f'<h2 class="fq-set-h2">{escape(S("where_signed_in"))}</h2>')
    now = datetime.now(UTC)
    with st.container(key="fq-set-list-sessions"):
        for session in services.accounts.sessions(principal, token):
            device = session.device or S("a_browser")
            icon = "smartphone" if is_phone(session.device) else "computer"
            when = S("active_now") if session.current else _ago(session.last_active_at, now)
            line = st.container(horizontal=True, vertical_alignment="center", key=f"fq-set-session-{session.ref}")
            line.html(f'<div class="fq-set-item"><span class="tile msr">{icon}</span><span class="txt"><b>{escape(device)}</b>'
                      f'<small>{escape(when)}</small></span></div>', width="stretch")  # fmt: skip
            with line.container(width="content"):
                if session.current:
                    st.html(f'<span class="fq-pill good">{escape(S("this_device"))}</span>')
                elif st.button(S("sign_out"), key=f"fq_set_end_{session.ref}"):
                    services.accounts.end_session(principal, token, session.ref)
                    _saved(S("signed_out_there", device=device))


# -------------------------------------------------------------------------------------------------- Password and security


def security(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    principal = _principal(ctx)
    if principal is None or not principal.authenticated:
        st.caption(S("demo_no_account"))
        return
    token = st.session_state.get(SESSION_TOKEN)
    with card(S("password"), "password"):
        with row("change-password", S("change_password"), S("change_password_desc")):
            if st.button(S("change"), key="fq_set_pw_open"):
                st.session_state["fq_set_pw_form"] = not st.session_state.get("fq_set_pw_form", False)
                st.rerun()
        if st.session_state.get("fq_set_pw_form"):
            from .password import change_password_form

            change_password_form(services, principal, token)
        with row("forgot", S("forgot_your_password"), S("forgot_desc_email") if services.accounts.email_available else S("forgot_desc_owner")):
            page_link("forgot-password", S("open"))
    with card(S("sign_in"), "sign-in"):
        linked = [email for provider, email in services.accounts.linked_providers(principal) if provider == "google"]
        if linked or getattr(services, "google", None) is not None:
            with row("google", "Google", S("google_connected", email=linked[0]) if linked else S("google_how_to_connect")):
                value(S("connected") if linked else S("not_connected"))
        with row("others", S("sign_out_others"), S("sign_out_others_desc")):
            if st.button(S("sign_out_others_button"), key="fq_set_out_others"):
                ended = services.accounts.sign_out_others(principal, token)
                _saved(S("signed_out_others", n=ended))
    with card(S("account_activity"), "activity"):
        with row("recent", S("recent_sign_ins"), S("recent_sign_ins_desc")):
            if st.button(S("hide") if st.session_state.get("fq_set_events") else S("view"), key="fq_set_events_btn"):
                st.session_state["fq_set_events"] = not st.session_state.get("fq_set_events", False)
                st.rerun()
        if st.session_state.get("fq_set_events"):
            events = services.accounts.recent_sign_ins(principal)
            if not events:
                st.caption(S("no_sign_ins"))
            words = {"login_success": S("event_success"), "login_failure": S("event_failure"), "lockout": S("event_lockout")}
            for e in events:
                st.html(f'<div class="fq-set-event"><span>{escape(words.get(e.event, e.event))}</span><small>{escape(e.created_at[:16].replace("T", " "))} UTC</small></div>')


# ------------------------------------------------------------------------------------------------------------ Preferences


THEMES = (("light", "appearance.light"), ("dark", "appearance.dark"), ("system", "appearance.system"))


def preferences(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    principal = _principal(ctx)
    with card(S("appearance"), "appearance"):
        with st.container(key="fq-set-row-theme"):
            st.html(f'<div class="fq-set-text"><div class="t">{escape(S("theme"))}</div><div class="d">{escape(S("theme_desc"))}</div></div>')
            current = principal.user.appearance if principal and principal.user.appearance in APPEARANCES else "light"
            cards = st.container(horizontal=True, wrap=True, gap="small", key="fq-set-themes")
            for code, label in THEMES:
                with cards.container(key=f"fq-theme-{'on' if code == current else 'off'}-{code}"):
                    st.html(f'<div class="fq-theme-preview {code}" aria-hidden="true"><i></i><b></b></div>')
                    if st.button(tr(label), key=f"fq_set_theme_{code}", width="stretch",
                                 disabled=principal is None or not principal.authenticated) and code != current:  # fmt: skip
                        from . import appearance

                        appearance.save(services, principal, code)
    with card(S("language_and_region"), "language"):
        with row("language", tr("settings.language"), S("language_desc")):
            if principal is not None and principal.authenticated:
                _language_select(services, principal)


def _language_select(services: AppServices, principal: Principal) -> None:
    """This person's language; "" follows the business's default."""
    from forqen.i18n import set_language

    from .settings import BUSINESS_LANGUAGE

    options = ["", *LANGUAGES]
    current = principal.user.language if principal.user.language in options else ""
    default = LANGUAGES.get(st.session_state.get(BUSINESS_LANGUAGE, "en"), "English")
    chosen = st.selectbox(tr("settings.language"), options, index=options.index(current), key="fq_set_language", label_visibility="collapsed", width=240,
                          format_func=lambda code: str(LANGUAGES.get(code) or tr("settings.language_business_default", name=default)))  # fmt: skip
    if chosen != current:
        services.accounts.set_language(principal, chosen)
        set_language(chosen or st.session_state.get(BUSINESS_LANGUAGE, "en"))
        _saved(tr("settings.language_saved"))


# ------------------------------------------------------------------------------------------------------ Business profile


def _profile_input(ctx: BusinessContext, **changes) -> BusinessProfileInput:
    b = ctx.business
    base = BusinessProfileInput(b.name, b.country_code, b.currency_code, b.business_type, b.state, b.city)
    return replace(base, **changes)


def _invoice_profile(ctx: BusinessContext, **changes) -> InvoiceProfile:
    b = ctx.business
    base = InvoiceProfile(b.legal_name, b.address, b.state, b.gstin, b.bank_account_name, b.bank_account_number, b.bank_ifsc, b.bank_name,
                          int(b.payment_terms_days), b.invoice_notes, b.invoice_prefix, b.quotation_prefix)  # fmt: skip
    return replace(base, **changes)


def _edit(key: str, label: str):
    """The small "Edit" button on the right of a row that opens its form."""
    return st.popover(label, key=f"fq_set_edit_{key}")


def business(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    if ctx is None:
        st.caption(tr("members.join_or_create_a_business_first"))
        return
    b = ctx.business
    owner, editor = ctx.can(Permission.DATA_CONTROL), ctx.can(Permission.BUSINESS_EDIT)
    with card(S("business"), "business"):
        with row("name", S("business_name"), b.name):
            if editor:
                with _edit("name", S("edit")), st.form("fq_set_biz_name", border=False):
                    name = st.text_input(tr("settings.business_name"), value=b.name, max_chars=120)
                    if st.form_submit_button(S("save"), type="primary"):
                        _try(lambda: services.businesses.update_profile(ctx, _profile_input(ctx, name=name)), tr("settings.business_details_saved_the_change_is"))
        with row("type", tr("settings.business_type"), S("business_type_desc")):
            types = list(BUSINESS_TYPE_CHOICES)
            if editor:
                kind = st.selectbox(tr("settings.business_type"), types, index=types.index(b.business_type) if b.business_type in types else len(types) - 1,
                                    format_func=lambda t: str(t.label), label_visibility="collapsed", key="fq_set_biz_type", width=240)  # fmt: skip
                if kind != b.business_type:
                    _try(lambda: services.businesses.update_profile(ctx, _profile_input(ctx, business_type=kind)), tr("settings.business_details_saved_the_change_is"))
            else:
                value(str(b.business_type.label))
        with row("city", S("city_and_state"), S("city_desc")):
            value(", ".join(x for x in (b.city, b.state) if x) or "—")
            if editor:
                with _edit("city", S("edit")), st.form("fq_set_biz_city", border=False):
                    city = st.text_input(tr("settings.city_optional"), value=b.city, max_chars=80)
                    if st.form_submit_button(S("save"), type="primary"):
                        _try(lambda: services.businesses.update_profile(ctx, _profile_input(ctx, city=city)), tr("settings.business_details_saved_the_change_is"))
        with row("fy", tr("settings.financial_year_starts_in"), S("fy_desc")):
            if owner:
                month = st.selectbox(tr("settings.financial_year_starts_in"), list(range(1, 13)), index=b.fy_start_month - 1, label_visibility="collapsed",
                                     format_func=lambda m: str(MONTH_NAMES[m - 1]), key="fq_set_fy", width=180)  # fmt: skip
                if month != b.fy_start_month:
                    _try(lambda: services.businesses.set_choices(ctx, ai_enabled=b.ai_enabled, share_names=b.share_names, fy_start_month=month),
                         tr("settings.business_details_saved_the_change_is"))  # fmt: skip
            else:
                value(str(MONTH_NAMES[b.fy_start_month - 1]))
        with row("default-language", tr("settings.default_language"), tr("settings.default_language_help")):
            if owner:
                codes = list(LANGUAGES)
                chosen = st.selectbox(tr("settings.default_language"), codes, index=codes.index(b.default_language if b.default_language in codes else "en"),
                                      format_func=LANGUAGES.get, label_visibility="collapsed", key="fq_set_default_language", width=180)  # fmt: skip
                if chosen != b.default_language:
                    _try(lambda: services.businesses.set_default_language(ctx, chosen), tr("settings.default_language_saved"))
            else:
                value(LANGUAGES.get(b.default_language, "English"))
    if not owner:
        st.caption(tr("settings.only_an_owner_or_admin_can") if not editor else S("owner_only_tax"))
        return
    with card(S("logo_and_address"), "logo"):
        with row("logo", S("logo"), S("logo_desc")):
            with _edit("logo", S("edit") if services.businesses.logo(ctx) else S("add")):
                logo = services.businesses.logo(ctx)
                if logo:
                    st.image(logo, width=140)
                upload = st.file_uploader(tr("settings.logo_png_or_jpeg_up_to"), type=["png", "jpg", "jpeg"], key="fq_set_logo")
                if upload is not None and st.button(tr("settings.save_logo"), key="fq_set_logo_save", type="primary"):
                    _try(lambda: services.businesses.set_logo(ctx, upload.getvalue()), tr("settings.logo_saved"))
                if logo and st.button(tr("settings.remove_logo"), key="fq_set_logo_remove"):
                    _try(lambda: services.businesses.set_logo(ctx, None), tr("settings.logo_removed"))
        with row("legal", S("legal_name_and_address"), b.legal_name or S("not_set")):
            with _edit("legal", S("edit")), st.form("fq_set_legal", border=False):
                legal = st.text_input(tr("settings.legal_name_optional"), value=b.legal_name, max_chars=120, placeholder=b.name)
                address = st.text_area(tr("settings.address"), value=b.address, max_chars=300, height=80)
                states = ["", *STATE_NAMES]
                state = st.selectbox(tr("settings.state"), states, index=states.index(b.state) if b.state in states else 0,
                                     format_func=lambda s: str(s or tr("settings.choose_a_state")))  # fmt: skip
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, legal_name=legal, address=address, state=state)),
                         tr("settings.invoice_details_saved_the_change_is"))  # fmt: skip
    with card(S("tax_and_bank"), "tax"):
        with row("gstin", "GSTIN", b.gstin or S("gstin_desc")):
            with _edit("gstin", S("edit") if b.gstin else S("add")), st.form("fq_set_gstin", border=False):
                gstin = st.text_input(tr("settings.gstin_optional"), value=b.gstin, max_chars=15, help=tr("settings.checked_for_its_format_check_character"))
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, gstin=gstin)), tr("settings.invoice_details_saved_the_change_is"))
        bank_line = " · ".join(x for x in (b.bank_name, b.bank_account_number and f"••••{b.bank_account_number[-4:]}") if x)
        with row("bank", S("bank_account"), bank_line or S("bank_desc")):
            with _edit("bank", S("edit") if b.bank_account_number else S("add")), st.form("fq_set_bank", border=False):
                holder = st.text_input(tr("settings.bank_account_name"), value=b.bank_account_name, max_chars=120)
                number = st.text_input(tr("settings.bank_account_number"), value=b.bank_account_number, max_chars=20)
                ifsc = st.text_input("IFSC", value=b.bank_ifsc, max_chars=11)
                bank = st.text_input(tr("settings.bank_name"), value=b.bank_name, max_chars=80)
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, bank_account_name=holder, bank_account_number=number,
                                                                                               bank_ifsc=ifsc, bank_name=bank)),
                         tr("settings.invoice_details_saved_the_change_is"))  # fmt: skip
        with row("upi", S("upi_id"), b.upi_id or S("upi_desc")):
            with _edit("upi", S("edit") if b.upi_id else S("add")), st.form("fq_set_upi", border=False):
                upi = st.text_input(tr("settings.upi_id_optional"), value=b.upi_id, max_chars=120, placeholder="yourshop@okbank")
                payee = st.text_input(tr("settings.name_shown_for_payments_optional"), value=b.payee_name, max_chars=60, placeholder=b.name)
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_payment_details(ctx, upi_id=upi, payee_name=payee), tr("settings.payment_details_saved_the_change_is"))


def _try(action, message: str) -> None:
    try:
        action()
    except ForqenError as exc:
        _error(exc)
    else:
        _saved(message)


# ---------------------------------------------------------------------------------------------- Invoices and payments


def invoices(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    if ctx is None:
        return
    b = ctx.business
    with card(S("numbering"), "numbering"):
        with row("inv-prefix", tr("settings.invoice_number_prefix"), S("prefix_desc")):
            value(b.invoice_prefix or "—")
            with _edit("inv-prefix", S("edit")), st.form("fq_set_inv_prefix", border=False):
                prefix = st.text_input(tr("settings.invoice_number_prefix"), value=b.invoice_prefix, max_chars=12, help=tr("settings.for_example_je_gives_je_2026"))
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, invoice_prefix=prefix)), tr("settings.invoice_details_saved_the_change_is"))
        with row("qt-prefix", tr("settings.quotation_number_prefix")):
            value(b.quotation_prefix or "—")
            with _edit("qt-prefix", S("edit")), st.form("fq_set_qt_prefix", border=False):
                prefix = st.text_input(tr("settings.quotation_number_prefix"), value=b.quotation_prefix, max_chars=12)
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, quotation_prefix=prefix)), tr("settings.invoice_details_saved_the_change_is"))
        with row("terms", S("payment_terms"), S("payment_terms_desc")):
            choices = sorted({0, 7, 15, 30, 45, 60, 90, int(b.payment_terms_days)})
            days = st.selectbox(S("payment_terms"), choices, index=choices.index(int(b.payment_terms_days)), label_visibility="collapsed", key="fq_set_terms",
                                format_func=lambda d: str(S("days", n=d) if d else S("due_now")), width=160)  # fmt: skip
            if days != int(b.payment_terms_days):
                _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, payment_terms_days=int(days))), tr("settings.invoice_details_saved_the_change_is"))
    with card(S("documents"), "documents"):
        with row("notes", S("invoice_notes"), S("invoice_notes_desc")):
            with _edit("notes", S("edit")), st.form("fq_set_notes", border=False):
                notes = st.text_area(tr("settings.notes_printed_on_invoices_optional"), value=b.invoice_notes, max_chars=500, height=90)
                if st.form_submit_button(S("save"), type="primary"):
                    _try(lambda: services.businesses.set_invoice_profile(ctx, _invoice_profile(ctx, invoice_notes=notes)), tr("settings.invoice_details_saved_the_change_is"))


# ---------------------------------------------------------------------------------------------------------------- Payroll


def payroll(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    if ctx is None:
        return
    from forqen.modules.admin.payroll import DEFAULT_PRORATION, Proration

    proration, is_default, pay_day = services.payroll.settings(ctx)
    can_change = ctx.role is Role.OWNER and not ctx.business.is_sample
    with card(S("salary"), "salary"):
        with row("proration", S("proration"), S("proration_desc")):
            if can_change:
                choices = [None, *Proration]
                rule = st.selectbox(S("proration"), choices, index=0 if is_default else choices.index(proration), label_visibility="collapsed", key="fq_set_proration",
                                    format_func=lambda p: str(tr("admin.payroll.the_default_2", label=DEFAULT_PRORATION.label) if p is None else p.label), width=260)  # fmt: skip
                if rule != (None if is_default else proration):
                    _try(lambda: services.payroll.save_settings(ctx, rule, pay_day), tr("admin.payroll.payroll_settings_saved"))
            else:
                value(str(proration.label))
        with row("pay-day", S("salary_day"), S("salary_day_desc")):
            if can_change:
                days = [None, *range(1, 32)]
                day = st.selectbox(S("salary_day"), days, index=days.index(pay_day) if pay_day in days else 0, label_visibility="collapsed", key="fq_set_pay_day",
                                   format_func=lambda d: str(S("last_day") if d is None else d), width=200)  # fmt: skip
                if day != pay_day:
                    _try(lambda: services.payroll.save_settings(ctx, None if is_default else proration, day), tr("admin.payroll.payroll_settings_saved"))
            else:
                value(str(pay_day) if pay_day else S("last_day"))
        with row("statutory", S("statutory"), S("statutory_desc")):
            pass
    if not can_change:
        st.caption(S("payroll_owner_only"))


# --------------------------------------------------------------------------------------------------------- Assistant and AI


def ai(services: AppServices, ctx: BusinessContext | None) -> None:
    show_flash()
    if ctx is None:
        return
    from .settings import AI_SENTENCE, NAMES_SENTENCE, _assistant_activity

    b = ctx.business
    owner = ctx.can(Permission.DATA_CONTROL)
    with card(S("ai"), "ai"):
        with row("ai-on", tr("settings.use_ai_to_write_explanations"), str(AI_SENTENCE)):
            on = st.toggle(tr("settings.use_ai_to_write_explanations"), value=b.ai_enabled, label_visibility="collapsed", key="fq_set_ai", disabled=not owner)
            if owner and on != b.ai_enabled:
                _try(lambda: services.businesses.set_choices(ctx, ai_enabled=on, share_names=b.share_names, fy_start_month=b.fy_start_month),
                     tr("settings.ai_choices_saved_the_change_is"))  # fmt: skip
        with row("names", tr("settings.share_customer_supplier_and_staff_names"), str(NAMES_SENTENCE)):
            names = st.toggle(tr("settings.share_customer_supplier_and_staff_names"), value=b.share_names, label_visibility="collapsed", key="fq_set_names",
                              disabled=not owner)  # fmt: skip
            if owner and names != b.share_names:
                _try(lambda: services.businesses.set_choices(ctx, ai_enabled=b.ai_enabled, share_names=names, fy_start_month=b.fy_start_month),
                     tr("settings.ai_choices_saved_the_change_is"))  # fmt: skip
    if not owner:
        st.caption(tr("settings.only_an_owner_can_change_these"))
        return
    with card(S("history"), "history"):
        with row("activity", tr("settings.assistant_activity"), S("activity_desc")):
            if st.button(S("hide") if st.session_state.get("fq_set_activity") else S("view"), key="fq_set_activity_btn"):
                st.session_state["fq_set_activity"] = not st.session_state.get("fq_set_activity", False)
                st.rerun()
        if st.session_state.get("fq_set_activity"):
            from ..design import components

            token = components.SECTION_HEADING.set(True)
            try:
                _assistant_activity(services, ctx)
            finally:
                components.SECTION_HEADING.reset(token)


# ----------------------------------------------------------------------------------------------------------------- ForQen


def help_page(services: AppServices, ctx: BusinessContext | None) -> None:  # noqa: ARG001
    with card(S("get_help"), "help"):
        with row("help-centre", S("help_centre"), S("help_centre_desc")):
            page_link("help", S("open"))
        with row("contact", S("contact_us"), S("contact_desc")):
            page_link("contact", S("contact"))
    with card(S("learn"), "learn"):
        with row("ask", S("ask_the_assistant"), S("ask_the_assistant_desc")):
            if st.button(S("ask"), key="fq_set_ask"):
                from .assistant import ask

                ask(tr("home.help_can_do_question"))


def about_page(services: AppServices, ctx: BusinessContext | None) -> None:  # noqa: ARG001
    from forqen import __version__

    with card(S("version"), "version"):
        with row("version", "ForQen", S("your_version")):
            value(f"v{__version__}")
        with row("about", S("about_forqen"), S("about_desc")):
            page_link("about", S("open"))


def legal_page(services: AppServices, ctx: BusinessContext | None) -> None:  # noqa: ARG001
    with card(S("documents"), "legal"):
        for key, title, desc in (("terms", S("terms_of_use"), ""), ("privacy", S("privacy_policy"), ""),
                                 ("opensource", S("open_source_notices"), S("open_source_desc"))):  # fmt: skip
            with row(f"legal-{key}", title, desc):
                page_link("legal", S("open"), query_params={"doc": key})


def role_table() -> None:
    """Members and roles: what each role can see (the existing role descriptions)."""
    with card(S("what_each_role_can_see"), "roles"):
        for role in Role:
            with row(f"role-{role.value}", str(role.label), str(ROLE_DESCRIPTIONS[role])):
                pass


__all__ = ["about_page", "account", "ai", "avatar_html", "business", "card", "help_page", "invoices", "legal_page", "payroll", "preferences",
           "role_table", "row", "security"]
