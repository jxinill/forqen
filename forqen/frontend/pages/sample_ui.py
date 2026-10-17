"""The sample business offer, shown where an empty real business used to offer "Load DEMO DATA".

In normal mode synthetic data never goes into a real business: the button creates (or opens) a separate sample business
instead and switches to it. Demo mode (development) keeps its own "Load DEMO DATA" button.
"""

from __future__ import annotations

from collections.abc import Callable

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.samples import SAMPLES, create_sample, sample_for
from forqen.services.auth import BusinessContext

from ..state import SESSION_BUSINESS_ID, flash

SAMPLE_BANNER = ("SAMPLE BUSINESS · synthetic data for exploring Forqen, kept apart from your real businesses. Delete it "
                 "any time from Settings → Your data.")  # fmt: skip


def explore_sample_button(services: AppServices, ctx: BusinessContext, *, key: str, kind: str | None = None) -> None:
    kind = kind or sample_for(ctx.business.business_type)
    name, _, about = SAMPLES[kind]
    if st.button(f"Explore a sample business ({name.removeprefix('Sample: ')})", key=f"{key}_sample", icon=":material/science:",
                 help=f"Opens “{name}”: {about.lower()}, filled with 12 months of synthetic records. It is a separate business; "
                      "nothing is added to this one."):  # fmt: skip
        with st.spinner("Creating the sample business…"):
            try:
                business_id = create_sample(services, ctx.principal, kind)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return
        st.session_state[SESSION_BUSINESS_ID] = business_id
        flash(f"Opened {name}. Switch back to your business in the sidebar any time.")
        st.rerun()


def demo_or_sample(services: AppServices, ctx: BusinessContext, *, key: str, demo_button: Callable[[], None]) -> None:
    """Demo mode: the existing "Load DEMO DATA" button. Normal mode: the sample business offer (never for a sample)."""
    if services.settings.demo_mode:
        demo_button()
    elif not ctx.business.is_sample:
        explore_sample_button(services, ctx, key=key)


__all__ = ["SAMPLE_BANNER", "demo_or_sample", "explore_sample_button"]
