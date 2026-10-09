"""Generic page for a module that is not built yet. PLACEHOLDER — no working features."""

from __future__ import annotations

import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.registry import ModuleSpec, ModuleStatus
from forqen.services.auth import BusinessContext

from ..design.components import checklist, key_value_list, module_status_badge, notice, page_header

_FOUNDATION_READY = (
    "Business profiles with country and currency",
    "Strict data separation between businesses",
    "Roles, including Accountant with finance permissions",
    "Activity log for every change",
    "Optional AI provider configuration",
)


def render(services: AppServices, ctx: BusinessContext | None, spec: ModuleSpec) -> None:
    page_header(spec.name, spec.summary, eyebrow=f"Module · Phase {spec.phase}", badge_html=module_status_badge(spec))
    if ctx is not None and spec.required_permission is not None:
        ctx.require(spec.required_permission)

    if spec.status is ModuleStatus.IN_DEVELOPMENT:
        notice(
            f"{spec.name} is the first module being built (Phase 1). This page is a placeholder: "
            "none of the capabilities below work yet, and no data is processed.",
            title="In development",
            tone="info",
        )
    else:
        notice(
            f"{spec.name} is planned for Phase {spec.phase} and is not under development yet. "
            "It will build on the shared platform and on Finance AI.",
            title="Planned",
            tone="neutral",
        )

    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(border=True):
        st.markdown("**Planned capabilities**")
        checklist(spec.planned_capabilities)

    with right:
        with st.container(border=True):
            st.markdown("**Delivery plan**")
            key_value_list(
                [
                    ("Status", spec.status.label),
                    ("Phase", f"Phase {spec.phase}"),
                    ("Builds on", "Phase 0 platform foundation"),
                ]
            )
        if spec.status is ModuleStatus.IN_DEVELOPMENT:
            with st.container(border=True):
                st.markdown("**Foundation ready for this module**")
                checklist(_FOUNDATION_READY, done=True)
