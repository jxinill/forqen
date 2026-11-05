"""The sample business offer, shown where an empty real business used to offer "Load DEMO DATA".

In normal mode synthetic data never goes into a real business: the button creates (or opens) a separate sample business
instead and switches to it. Demo mode (development) keeps its own "Load DEMO DATA" button.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Callable

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.samples import SAMPLES, create_sample, sample_for
from forqen.services.auth import BusinessContext

from ..state import flash, switch_business

SAMPLE_BANNER = (lt("sample_ui.sample_business_synthetic_data_for_exploring"))  # fmt: skip


SAMPLE_WORDS = {"traders": lt("samples.traders"), "restaurant": lt("samples.restaurant")}
SAMPLE_KEEPS = (lt("sample_ui.this_is_a_sample_business_its"))  # fmt: skip


def sample_notice(action: str) -> None:
    """In a sample business, instead of "remove the demo data first": the sample is emptied only by deleting it."""
    from ..design.components import notice

    notice(tr("sample_ui.to_switch_to_your_own_business", SAMPLE_KEEPS=str(SAMPLE_KEEPS), action=action), title=tr("sample_ui.sample_business"), tone="info")


def explore_sample_button(services: AppServices, ctx: BusinessContext, *, key: str) -> None:
    """Both samples, whatever the business type; the one closest to this business comes first."""
    first = sample_for(ctx.business.business_type)
    row = st.container(horizontal=True, wrap=True, gap="small")
    for kind in (first, *(k for k in SAMPLES if k != first)):
        with row:
            _one_sample_button(services, ctx, kind, key=f"{key}_sample" if kind == first else f"{key}_sample_{kind}")


def _one_sample_button(services: AppServices, ctx: BusinessContext, kind: str, *, key: str) -> None:
    name, _, about = SAMPLES[kind]
    if st.button(tr("sample_ui.explore_a_sample_business", value=str(SAMPLE_WORDS[kind])), key=key, icon=":material/science:",
                 help=tr("sample_ui.opens_filled_with_12_months_of", name=name, lower=about.lower())):  # fmt: skip
        with st.spinner(tr("sample_ui.creating_the_sample_business")):
            try:
                business_id = create_sample(services, ctx.principal, kind)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
                return
        switch_business(business_id)
        flash(tr("sample_ui.opened_switch_back_to_your_business", name=name))
        st.rerun()


def demo_or_sample(services: AppServices, ctx: BusinessContext, *, key: str, demo_button: Callable[[], None]) -> None:
    """Demo mode: the existing "Load DEMO DATA" button. Normal mode: the sample business offer (never for a sample)."""
    if services.settings.demo_mode:
        demo_button()
    elif not ctx.business.is_sample:
        explore_sample_button(services, ctx, key=key)


__all__ = ["SAMPLE_BANNER", "SAMPLE_KEEPS", "demo_or_sample", "explore_sample_button", "sample_notice"]
