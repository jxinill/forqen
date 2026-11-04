"""First-run "Set up your business": shown once to the Owner after signing up, before anything else."""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BUSINESS_TYPE_CHOICES, MONTH_NAMES, BusinessProfileInput
from forqen.services.auth import BusinessContext

from ..design.components import page_header
from ..state import flash

AI_EXPLAINED = (
    lt("setup.what_ai_explanations_do_when_you")
)


def render(services: AppServices, ctx: BusinessContext) -> None:
    page_header(tr("setup.set_up_your_business"), tr("setup.a_few_details_so_forqen_fits"), eyebrow=tr("setup.welcome"))
    business = ctx.business
    types = list(BUSINESS_TYPE_CHOICES)
    with st.form("fq_setup", border=True):
        name = st.text_input(tr("setup.business_name"), value=business.name, max_chars=120)
        left, right = st.columns(2)
        business_type = left.selectbox(tr("setup.business_type"), types, index=types.index(business.business_type) if business.business_type in types else 0,
                                       format_func=lambda t: str(t.label),
                                       help=tr("setup.only_changes_which_suggestions_and_getting"))  # fmt: skip
        city = right.text_input(tr("setup.city_optional"), value=business.city, max_chars=80)
        month = left.selectbox(tr("setup.financial_year_starts_in"), list(range(1, 13)), index=business.fy_start_month - 1,
                               format_func=lambda m: str(MONTH_NAMES[m - 1]), help=tr("setup.april_for_most_indian_businesses"))  # fmt: skip
        st.divider()
        st.markdown(tr("setup.use_ai_to_write_explanations"))
        provider = "" if services.ai.available else tr("setup.no_ai_service_is_set_up")
        st.markdown(str(AI_EXPLAINED).format(provider=provider))
        ai = st.toggle(tr("setup.use_ai_to_write_explanations_2"), value=False, key="fq_setup_ai")
        submitted = st.form_submit_button(tr("setup.save_and_start"), type="primary")
    if submitted:
        try:
            services.businesses.complete_setup(ctx, BusinessProfileInput(name, business.country_code, business.currency_code,
                                                                         business_type, business.state, city),
                                               ai_enabled=ai, fy_start_month=month)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash(tr("setup.your_business_is_set_up") + (tr("setup.ai_explanations_are_on") if ai else tr("setup.ai_explanations_are_off_nothing_is")))
        st.rerun()


__all__ = ["AI_EXPLAINED", "render"]
