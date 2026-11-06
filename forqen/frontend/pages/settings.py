"""Settings: the signed-in person's account, the business, its AI and privacy choices, and links to the team, the
business's data and the Privacy page. Each section shows only what the person's role may use. Nothing technical
(environment, database, AI service, timeouts) is shown here: that belongs in the server's configuration and logs."""

from __future__ import annotations

from forqen.i18n.tool_words import localize
from forqen.i18n import LANGUAGES, lt, set_language, tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BUSINESS_TYPE_CHOICES, MONTH_NAMES, BusinessProfileInput, InvoiceProfile
from forqen.models.gst import STATE_NAMES
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext, Principal

from ..design.components import key_value_list, page_header, section_title
from ..state import SESSION_TOKEN, flash, page_link, show_flash, switch_business
from .account import _change_password_form
from .alerts import settings_section as alerts_settings

AI_SENTENCE = (lt("settings.when_on_forqen_asks_an_ai"))  # fmt: skip
NAMES_SENTENCE = (lt("settings.when_off_customer_supplier_and_staff"))  # fmt: skip


def _saved(message: str) -> None:
    flash(message)
    st.rerun()


BUSINESS_LANGUAGE = "fq_business_language"  # kept by the app shell


def _account(services: AppServices, principal: Principal) -> None:
    section_title(tr("settings.account"))
    with st.container(border=True):
        with st.form("fq_settings_name", border=False):
            name = st.text_input(tr("settings.your_name"), value=principal.user.display_name, max_chars=80)
            st.text_input(tr("settings.email"), value=principal.user.email, disabled=True, help=tr("settings.your_email_is_your_sign_in"))
            if st.form_submit_button(tr("settings.save_name"), type="primary"):
                try:
                    services.accounts.rename(principal, name)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved(tr("settings.your_name_was_saved"))
    _language(services, principal)
    from . import appearance

    appearance.setting(services, principal)
    for provider, email in services.accounts.linked_providers(principal):
        if provider == "google":
            st.caption(tr("google.linked_as", email=email))
    with st.expander(tr("settings.change_password"), icon=":material/key:"):
        st.caption(tr("settings.changing_your_password_signs_you_out"))
        _change_password_form(services, principal)
    with st.expander(tr("settings.join_another_business"), icon=":material/group_add:"):
        st.caption(tr("settings.enter_the_invite_code_a_business"))
        with st.form("fq_join", border=False, clear_on_submit=True):
            code = st.text_input(tr("settings.invite_code"), placeholder=tr("settings.fq_xxxx_xxxx_xxxx"))
            joined = st.form_submit_button(tr("settings.join"))
        if joined:
            try:
                business_id = services.accounts.join_with_invite(principal, code)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                switch_business(business_id)
                _saved(tr("settings.you_joined_the_business_it_is"))
    if st.button(tr("settings.sign_out"), icon=":material/logout:", key="fq_settings_sign_out"):
        services.accounts.sign_out(st.session_state.get(SESSION_TOKEN))
        for key in list(st.session_state):
            if str(key).startswith("fq_"):
                del st.session_state[key]
        st.rerun()


def _language(services: AppServices, principal: Principal) -> None:
    """A member who has not chosen follows the business's default."""
    options = ["", *LANGUAGES]
    chosen = st.selectbox(tr("settings.language"), options, index=options.index(principal.user.language if principal.user.language in options else ""), key="fq_settings_language", help=tr("settings.language_help"),
                          format_func=lambda code: str(LANGUAGES.get(code) or tr("settings.language_business_default", name=LANGUAGES.get(st.session_state.get(BUSINESS_LANGUAGE, "en"), "English"))))  # fmt: skip
    if chosen != principal.user.language:
        services.accounts.set_language(principal, chosen)
        set_language(chosen or st.session_state.get(BUSINESS_LANGUAGE, "en"))
        _saved(tr("settings.language_saved"))


def _default_language(services: AppServices, ctx: BusinessContext) -> None:
    codes = list(LANGUAGES)
    chosen = st.selectbox(tr("settings.default_language"), codes, index=codes.index(ctx.business.default_language if ctx.business.default_language in codes else "en"), format_func=LANGUAGES.get,
                          key="fq_settings_default_language", help=tr("settings.default_language_help"))  # fmt: skip
    if chosen != ctx.business.default_language:
        services.businesses.set_default_language(ctx, chosen)
        _saved(tr("settings.default_language_saved"))


def _business(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    section_title(tr("settings.business"))
    owner, editor = ctx.can(Permission.DATA_CONTROL), ctx.can(Permission.BUSINESS_EDIT)
    with st.container(border=True):
        if not editor:
            key_value_list([(tr("settings.name"), business.name), (tr("settings.type"), business.business_type.label), (tr("settings.city"), business.city or "—"),
                            (tr("settings.financial_year_starts_in"), MONTH_NAMES[business.fy_start_month - 1])])  # fmt: skip
            st.caption(tr("settings.only_an_owner_or_admin_can"))
            return
        types = list(BUSINESS_TYPE_CHOICES)
        with st.form("fq_settings_business", border=False):
            name = st.text_input(tr("settings.business_name"), value=business.name, max_chars=120)
            kind = st.selectbox(tr("settings.business_type"), types, index=types.index(business.business_type) if business.business_type in types
                                else len(types) - 1, format_func=lambda t: str(t.label))  # fmt: skip
            city = st.text_input(tr("settings.city_optional"), value=business.city, max_chars=80)
            month = st.selectbox(tr("settings.financial_year_starts_in"), list(range(1, 13)), index=business.fy_start_month - 1,
                                 format_func=lambda m: str(MONTH_NAMES[m - 1]), disabled=not owner,
                                 help=None if owner else tr("settings.only_an_owner_can_change_the"))  # fmt: skip
            if st.form_submit_button(tr("settings.save_business_details"), type="primary"):
                try:
                    services.businesses.update_profile(ctx, BusinessProfileInput(name, business.country_code, business.currency_code,
                                                                                 kind, business.state, city))  # fmt: skip
                    if owner and month != business.fy_start_month:
                        services.businesses.set_choices(ctx, ai_enabled=business.ai_enabled, share_names=business.share_names,
                                                        fy_start_month=month)  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved(tr("settings.business_details_saved_the_change_is"))


def _payments(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: the UPI ID and name used in WhatsApp payment reminders."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    business = ctx.business
    section_title(tr("settings.payments"))
    with st.container(border=True):
        with st.form("fq_settings_payments", border=False):
            upi = st.text_input(tr("settings.upi_id_optional"), value=business.upi_id, max_chars=120, placeholder="yourshop@okbank",
                                help=tr("settings.shown_in_full_in_payment_reminders"))
            payee = st.text_input(tr("settings.name_shown_for_payments_optional"), value=business.payee_name, max_chars=60,
                                  placeholder=business.name, help=tr("settings.used_in_reminders_and_the_upi"))
            if st.form_submit_button(tr("settings.save_payment_details"), type="primary"):
                try:
                    services.businesses.set_payment_details(ctx, upi_id=upi, payee_name=payee)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved(tr("settings.payment_details_saved_the_change_is"))


def _invoice_details(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: what is printed on invoices and quotations."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    b = ctx.business
    section_title(tr("settings.invoice_details"))
    with st.container(border=True):
        st.caption(tr("settings.printed_on_your_invoices_and_quotations"))
        with st.form("fq_settings_invoice", border=False):
            left, right = st.columns(2)
            legal = left.text_input(tr("settings.legal_name_optional"), value=b.legal_name, max_chars=120, placeholder=b.name)
            states = ["", *STATE_NAMES]
            state = right.selectbox(tr("settings.state"), states, index=states.index(b.state) if b.state in states else 0,
                                    format_func=lambda s: str(s or tr("settings.choose_a_state")))  # fmt: skip
            address = st.text_area(tr("settings.address"), value=b.address, max_chars=300, height=80)
            gstin = left.text_input(tr("settings.gstin_optional"), value=b.gstin, max_chars=15, help=tr("settings.checked_for_its_format_check_character"))
            terms = right.number_input(tr("settings.payment_terms_days"), min_value=0, max_value=365, value=int(b.payment_terms_days), step=1)
            account_name = left.text_input(tr("settings.bank_account_name"), value=b.bank_account_name, max_chars=120)
            account = right.text_input(tr("settings.bank_account_number"), value=b.bank_account_number, max_chars=20)
            ifsc = left.text_input("IFSC", value=b.bank_ifsc, max_chars=11)
            bank = right.text_input(tr("settings.bank_name"), value=b.bank_name, max_chars=80)
            inv_prefix = left.text_input(tr("settings.invoice_number_prefix"), value=b.invoice_prefix, max_chars=12, help=tr("settings.for_example_je_gives_je_2026"))
            qt_prefix = right.text_input(tr("settings.quotation_number_prefix"), value=b.quotation_prefix, max_chars=12)
            notes = st.text_area(tr("settings.notes_printed_on_invoices_optional"), value=b.invoice_notes, max_chars=500, height=70)
            if st.form_submit_button(tr("settings.save_invoice_details"), type="primary"):
                try:
                    services.businesses.set_invoice_profile(ctx, InvoiceProfile(legal, address, state, gstin, account_name, account, ifsc, bank,
                                                                                int(terms), notes, inv_prefix, qt_prefix))  # fmt: skip
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    _saved(tr("settings.invoice_details_saved_the_change_is"))
        logo = services.businesses.logo(ctx)
        if logo:
            st.image(logo, width=160, caption=tr("settings.current_logo"))
        upload = st.file_uploader(tr("settings.logo_png_or_jpeg_up_to"), type=["png", "jpg", "jpeg"], key="fq_settings_logo")
        a, b2 = st.columns(2)
        if upload is not None and a.button(tr("settings.save_logo"), key="fq_settings_logo_save"):
            try:
                services.businesses.set_logo(ctx, upload.getvalue())
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                _saved(tr("settings.logo_saved"))
        if logo and b2.button(tr("settings.remove_logo"), key="fq_settings_logo_remove"):
            services.businesses.set_logo(ctx, None)
            _saved(tr("settings.logo_removed"))


def _ai_and_privacy(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    section_title(tr("settings.ai_and_privacy"))
    with st.container(border=True):
        if not ctx.can(Permission.DATA_CONTROL):
            key_value_list([(tr("settings.ai_explanations"), tr("settings.on") if business.ai_enabled else tr("settings.off")),
                            (tr("settings.names_shared_with_the_ai"), tr("settings.yes") if business.share_names else tr("settings.no"))])  # fmt: skip
            st.caption(tr("settings.only_an_owner_can_change_these"))
        else:
            with st.form("fq_choices", border=False):
                ai = st.toggle(tr("settings.use_ai_to_write_explanations"), value=business.ai_enabled)
                st.caption(str(AI_SENTENCE))
                names = st.toggle(tr("settings.share_customer_supplier_and_staff_names"), value=business.share_names)
                st.caption(str(NAMES_SENTENCE))
                if st.form_submit_button(tr("settings.save_ai_choices"), type="primary"):
                    try:
                        services.businesses.set_choices(ctx, ai_enabled=ai, share_names=names, fy_start_month=business.fy_start_month)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        _saved(tr("settings.ai_choices_saved_the_change_is"))
        page_link("privacy", tr("settings.what_is_sent_and_when_privacy"), ":material/shield:")


PATH_LABELS = {"template": lt("settings.verified_answer"), "verified_figures": lt("settings.verified_figures_ai_off"), "ai": lt("settings.ai_written_checked"),
               "ai_rejected": lt("settings.ai_answer_rejected_verified_figures_shown"), "ai_error": lt("settings.ai_unavailable_verified_figures_shown"),
               "ai_general": lt("settings.general_explanation_no_business_data")}  # fmt: skip


def tool_name(tool: str) -> str:
    """A tool's plain name; a tool removed since the question was asked keeps readable words."""
    try:
        return tr(f"tool.{tool}")
    except KeyError:
        return tool.rsplit(".", 1)[-1].removeprefix("get_").replace("_", " ").capitalize()


def _tools_and_dates(entry) -> str:
    parts = []
    for t in entry.tools:
        dates = tr("settings.dates_span", start=t.start, end=t.end) if t.start and t.end else tr("settings.no_dates")
        parts.append(f"{tool_name(t.tool)}: {dates}" + (f" ({localize(t.period)})" if t.period else ""))
    return "; ".join(parts) or tr("settings.no_tools")


def _assistant_activity(services: AppServices, ctx: BusinessContext) -> None:
    """Owner only: how the assistant's answers went, and the questions people marked as not helpful."""
    if not ctx.can(Permission.DATA_CONTROL):
        return
    section_title(tr("settings.assistant_activity"))
    with st.container(border=True):
        summary = services.questions.summary(ctx)
        days = services.questions.retention_days
        st.caption(tr("settings.questions_asked_in_this_business_with", days=days))  # fmt: skip
        if not summary.questions:
            st.caption(tr("settings.no_questions_yet"))
            return
        key_value_list([(tr("settings.questions"), f"{summary.questions:,}"),
                        *((str(PATH_LABELS.get(p, p)), f"{n:,}") for p, n in sorted(summary.by_path.items(), key=lambda x: -x[1])),
                        (tr("settings.ai_answers_rejected_by_the_figure"), f"{summary.rejected:,}"),
                        (tr("settings.thumbs_up"), f"{summary.thumbs_up:,}"), (tr("settings.thumbs_down"), f"{summary.thumbs_down:,}")])  # fmt: skip
        if summary.down_by_reason:
            st.markdown(tr("settings.thumbs_down_by_reason"))
            key_value_list([(reason, f"{n:,}") for reason, n in sorted(summary.down_by_reason.items(), key=lambda x: -x[1])])
        down = services.questions.thumbs_down(ctx)
        if down:
            st.markdown(tr("settings.questions_marked_not_helpful"))
            st.dataframe(pd.DataFrame([{tr("settings.asked"): q.created_at[:10], tr("settings.question"): q.entry.question, tr("settings.reason"): q.feedback_reason or "—",
                                        tr("settings.answered_by"): str(PATH_LABELS.get(q.entry.answer_path, q.entry.answer_path)),
                                        tr("settings.tools_and_exact_dates"): _tools_and_dates(q.entry)} for q in down]),
                         hide_index=True, width="stretch")  # fmt: skip


def _links(ctx: BusinessContext | None) -> None:
    section_title(tr("settings.team_and_your_data"))
    with st.container(border=True):
        if ctx is not None and ctx.can(Permission.MEMBERS_MANAGE):
            page_link("members", tr("settings.team_invite_people_and_manage_their"), ":material/group:")
        page_link("data", tr("settings.your_data_export_leave_the_business"), ":material/folder_zip:")


def render(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None) -> None:
    page_header(tr("settings.settings"), tr("settings.your_account_your_business_and_how"), eyebrow=tr("settings.workspace"))
    show_flash()
    principal = principal or (ctx.principal if ctx else None)
    if principal is not None and principal.authenticated:
        _account(services, principal)
    if ctx is not None:
        _business(services, ctx)
        _payments(services, ctx)
        _invoice_details(services, ctx)
        alerts_settings(services, ctx)
        _ai_and_privacy(services, ctx)
        _assistant_activity(services, ctx)
    _links(ctx)


__all__ = ["AI_SENTENCE", "NAMES_SENTENCE", "render"]
