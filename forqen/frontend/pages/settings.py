"""Platform settings: environment, security status, database and AI provider."""

from __future__ import annotations

from decimal import Decimal

import streamlit as st

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.config import AuthMode
from forqen.errors import AIProviderError
from forqen.services.auth import BusinessContext

from ..design.components import badge, key_value_list, notice, page_header



def _plain(value: float) -> str:
    """120.0 -> '120', 1.5 -> '1.5' (a setting written out in full)."""
    return format(Decimal(str(value)).normalize(), "f")


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    settings = services.settings
    page_header(
        "Platform settings",
        "Read-only view of how this Forqen instance is configured. Change settings in the .env file and restart.",
        eyebrow="Workspace",
    )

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
        summary["Names shared with AI"] = "yes" if settings.ai.share_names else "no (replaced with labels)"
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
