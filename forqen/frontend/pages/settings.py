"""Platform settings: environment, security status, database and AI provider."""

from __future__ import annotations

from decimal import Decimal

import streamlit as st

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.config import AuthMode
from forqen.errors import AIProviderError, ForqenError
from forqen.models.business import MONTH_NAMES
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..design.components import badge, key_value_list, notice, page_header
from ..design.formatting import md
from ..state import flash, page_link, show_flash



def _plain(value: float) -> str:
    """120.0 -> '120', 1.5 -> '1.5' (a setting written out in full)."""
    return format(Decimal(str(value)).normalize(), "f")


def _business_choices(services: AppServices, ctx: BusinessContext) -> None:
    business = ctx.business
    with st.container(border=True, key="fq-business-choices"):
        st.markdown(f"**{md(business.name)}**")
        owner = ctx.can(Permission.DATA_CONTROL)
        if owner:
            with st.form("fq_choices", border=False):
                ai = st.toggle("Use AI to write explanations", value=business.ai_enabled,
                               help="Off: no request is ever made to an AI service; verified answers and every figure still work.")  # fmt: skip
                names = st.toggle("Share customer, supplier and staff names with the AI", value=business.share_names,
                                  help="Off (recommended): names are replaced with labels like “Customer A”. Task and reminder "
                                       "text is never sent either way.")  # fmt: skip
                month = st.selectbox("Financial year starts in", list(range(1, 13)), index=business.fy_start_month - 1,
                                     format_func=lambda m: MONTH_NAMES[m - 1])  # fmt: skip
                if st.form_submit_button("Save", type="primary"):
                    try:
                        services.businesses.set_choices(ctx, ai_enabled=ai, share_names=names, fy_start_month=month)
                    except ForqenError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        flash("Saved. It is recorded in the activity log.")
                        st.rerun()
        else:
            key_value_list([("AI explanations", "On" if business.ai_enabled else "Off: nothing is sent to an AI service"),
                            ("Names shared with the AI", "Yes" if business.share_names else "No (replaced with labels)"),
                            ("Financial year starts in", MONTH_NAMES[business.fy_start_month - 1])])  # fmt: skip
            st.caption("Only an Owner can change these.")
        left, right = st.columns(2)
        with left:
            page_link("data", "Your data: export, leave, delete", ":material/folder_zip:")
        with right:
            page_link("privacy", "Privacy", ":material/shield:")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    settings = services.settings
    page_header(
        "Settings",
        "This business's choices, and how this copy of Forqen is set up (change those in the .env file and restart).",
        eyebrow="Workspace",
    )
    show_flash()
    if ctx is not None:
        _business_choices(services, ctx)

    if settings.auth_mode is AuthMode.DEMO:
        notice(
            "There is no login. Anyone who can open this app can switch between demo users and see their "
            "businesses. Run it on your own computer only: do not expose it to the internet or enter real "
            "customer data.",
            title="Demo mode is not secure",
            tone="warning",
        )

    left, right = st.columns(2, gap="medium")
    with left:
        with st.container(border=True):
            st.markdown("**Environment & security**")
            key_value_list(
                [
                    ("Environment", settings.env.value),
                    ("Authentication", "None (demo identity picker)" if settings.auth_mode is AuthMode.DEMO
                     else f"Email and password · sessions end after {_plain(settings.session_idle_minutes)} min idle, "
                          f"{_plain(settings.session_max_days)} days at most"),
                    ("Demo data seeding", "On" if settings.seed_demo_data else "Off"),
                    ("Log level", settings.log_level),
                ]
            )  # fmt: skip
        with st.container(border=True):
            st.markdown("**Database**")
            key_value_list([("Engine", "SQLite (local file)"), ("Location", str(settings.database_path))])

    with right, st.container(border=True):
        st.markdown("**AI provider**")
        if services.ai.available:
            st.html(badge(f"Configured · {services.ai.label}", "success", dot=True))
        else:
            st.html(badge("Not configured · optional", "neutral"))
            reason = getattr(services.ai, "reason", "")
            if reason:
                st.warning(reason, icon=":material/key:")
        summary = settings.ai.safe_summary()
        summary["Provider"] = settings.ai.provider.label
        key_value_list(summary.items())

        if services.ai.available:
            if st.button("Test connection", icon=":material/bolt:"):
                with st.spinner("Contacting the AI provider…"):
                    try:
                        reply = services.ai.complete([ChatMessage("user", "Reply with the single word OK.")])
                    except AIProviderError as exc:
                        st.error(exc.user_message, icon=":material/error:")
                    else:
                        st.success("Connected. The model replied:", icon=":material/check_circle:")
                        st.code(reply[:500], language=None)
        with st.expander("How to turn on Google Gemini", icon=":material/help:", expanded=not services.ai.available):
            st.markdown(
                "1. Create an API key in Google AI Studio (https://aistudio.google.com/apikey).\n"
                "2. In the Forqen folder, copy `.env.example` to `.env` and set `GEMINI_API_KEY=` to your key.\n"
                "3. Optional: `FORQEN_AI_MODEL=` to choose a model (default `gemini-3.8-flash`).\n"
                "4. Restart Forqen, then use **Test connection**.\n\n"
                "Never share or commit your `.env` file. Gemini usage is billed or rate-limited by Google according to "
                "your plan, so check your Google AI pricing and limits."
            )
        st.caption(
            "What is sent: your question and summarised, verified figures (no individual transactions; customer and "
            "supplier names hidden unless you turn sharing on). Document text is only sent if you ask for AI help on a "
            "document and agree first. Without AI, every dashboard and calculation still works."
        )

    with st.container(border=True):
        st.markdown("**Privacy & production readiness**")
        st.markdown(
            "- Uploaded documents are stored privately in Forqen's local data folder, named by content hash, and never executed.\n"
            "- Database queries are parameterised. API keys are read from the environment and are never shown or logged.\n"
            "- Each business's records are separated and checked on every request."
        )
        st.error(
            "Not production-ready yet: there is no encryption of the local database or files, no off-machine backups, "
            "and no HTTPS hosting, and sign-in lasts only for one browser tab. Do not use real customer data until "
            "these are in place. "
            "See docs/AUTH_PLAN.md.",
            icon=":material/gpp_maybe:",
        )
