"""Help Center: Forqen's own guides (the docs/ folder), readable inside the app."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.config import PROJECT_ROOT
from forqen.services.auth import BusinessContext

from ..design.components import page_header

GUIDES = (
    ("AI assistant", "AI_ASSISTANT.md"),
    ("Uploading documents", "DOCUMENTS.md"),
    ("Finance AI & calculations", "FINANCE_AI.md"),
    ("Metrics Center", "METRICS_CENTER.md"),
    ("Sales", "SALES.md"),
    ("Security & login plan", "AUTH_PLAN.md"),
)


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header("Help Center", "How Forqen works: calculations, document uploads, the AI assistant and privacy.", eyebrow="Help")
    tabs = st.tabs([title for title, _ in GUIDES])
    for tab, (_, file_name) in zip(tabs, GUIDES, strict=True):
        with tab:
            path = PROJECT_ROOT / "docs" / file_name
            if path.is_file():
                st.markdown(path.read_text(encoding="utf-8"))
            else:
                st.info("This guide is not available in this installation.", icon=":material/help:")
