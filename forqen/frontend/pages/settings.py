"""Platform settings: environment, security status, database and AI provider."""

from __future__ import annotations

import streamlit as st

from forqen.ai.providers import ChatMessage
from forqen.app_factory import AppServices
from forqen.config import AuthMode
from forqen.errors import AIProviderError
from forqen.services.auth import BusinessContext

from ..design.components import badge, key_value_list, notice, page_header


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
                    ("Authentication", "None (demo identity picker)" if settings.auth_mode is AuthMode.DEMO else settings.auth_mode.value),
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
            st.html(badge("Configured", "success", dot=True))
        else:
            st.html(badge("Not configured · optional", "neutral"))
        key_value_list(settings.ai.safe_summary().items())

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
        else:
            st.caption(
                "AI is optional and the demo needs no API key. To try a free local model, install Ollama, "
                "then add FORQEN_AI_PROVIDER=ollama and FORQEN_AI_MODEL=llama3.2 to .env and restart. "
                "AI features arrive with Finance AI in Phase 1."
            )
