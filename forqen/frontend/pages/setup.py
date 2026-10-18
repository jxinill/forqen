"""First-run "Set up your business": shown once to the Owner after signing up, before anything else."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.business import BUSINESS_TYPE_CHOICES, MONTH_NAMES, BusinessProfileInput
from forqen.services.auth import BusinessContext

from ..design.components import page_header
from ..state import flash

AI_EXPLAINED = (
    "**What AI explanations do.** When you ask a question, Forqen works out the answer from your records itself. With AI "
    "on, it also asks an AI service ({provider}) to write the explanation in plain words.\n\n"
    "**What is sent, only when AI is on:** your question and the summarised, verified figures the answer needs (totals, "
    "counts, dates). Customer, supplier and staff names are replaced with labels like “Customer A” unless you choose to "
    "share them. Task and reminder text is never sent. Individual transactions and uploaded files are not sent.\n\n"
    "**Without AI** everything still works: every page, every figure, and verified answers to common questions written by "
    "Forqen itself. Nothing is ever sent to an AI service. You can change this later in Settings."
)


def render(services: AppServices, ctx: BusinessContext) -> None:
    page_header("Set up your business", "A few details so Forqen fits your business. Amounts are always in ₹.", eyebrow="Welcome")
    business = ctx.business
    types = list(BUSINESS_TYPE_CHOICES)
    with st.form("fq_setup", border=True):
        name = st.text_input("Business name", value=business.name, max_chars=120)
        left, right = st.columns(2)
        business_type = left.selectbox("Business type", types, index=types.index(business.business_type) if business.business_type in types else 0,
                                       format_func=lambda t: t.label,
                                       help="Only changes which suggestions and getting-started steps appear first. Every "
                                            "part of Forqen stays available.")  # fmt: skip
        city = right.text_input("City (optional)", value=business.city, max_chars=80)
        month = left.selectbox("Financial year starts in", list(range(1, 13)), index=business.fy_start_month - 1,
                               format_func=lambda m: MONTH_NAMES[m - 1], help="April for most Indian businesses.")  # fmt: skip
        st.divider()
        st.markdown("**Use AI to write explanations?**")
        provider = (f"currently {services.settings.ai.provider.label}" if services.ai.available
                    else "none is set up in this copy of Forqen yet, so nothing can be sent")  # fmt: skip
        st.markdown(AI_EXPLAINED.format(provider=provider))
        ai = st.toggle("Use AI to write explanations", value=False, key="fq_setup_ai")
        submitted = st.form_submit_button("Save and start", type="primary")
    if submitted:
        try:
            services.businesses.complete_setup(ctx, BusinessProfileInput(name, business.country_code, business.currency_code,
                                                                         business_type, business.state, city),
                                               ai_enabled=ai, fy_start_month=month)  # fmt: skip
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
            return
        flash("Your business is set up. " + ("AI explanations are on." if ai else "AI explanations are off: nothing is sent to an AI service."))
        st.rerun()


__all__ = ["AI_EXPLAINED", "render"]
