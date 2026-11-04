"""Generic page for a module that is not built yet. PLACEHOLDER — no working features."""

from __future__ import annotations

from forqen.i18n import lt, tr

import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.registry import ModuleSpec, ModuleStatus
from forqen.services.auth import BusinessContext

from ..design.components import checklist, key_value_list, module_status_badge, notice, page_header

_FOUNDATION_READY = (
    lt("module_overview.business_profiles_with_country_and_currency"),
    lt("module_overview.strict_data_separation_between_businesses"),
    lt("module_overview.roles_including_accountant_with_finance_perm"),
    lt("module_overview.activity_log_for_every_change"),
    lt("module_overview.optional_ai_provider_configuration"),
)


def render(services: AppServices, ctx: BusinessContext | None, spec: ModuleSpec) -> None:
    page_header(spec.name, spec.summary, eyebrow=tr("module_overview.module_phase", phase=spec.phase), badge_html=module_status_badge(spec))
    if ctx is not None and spec.required_permission is not None:
        ctx.require(spec.required_permission)

    if spec.status is ModuleStatus.IN_DEVELOPMENT:
        notice(
            tr("module_overview.is_the_first_module_being_built", name=spec.name),
            title=tr("module_overview.in_development"),
            tone="info",
        )
    else:
        notice(
            tr("module_overview.is_planned_for_phase_and_is", name=spec.name, phase=spec.phase),
            title=tr("module_overview.planned"),
            tone="neutral",
        )

    left, right = st.columns([3, 2], gap="medium")
    with left, st.container(border=True):
        st.markdown(tr("module_overview.planned_capabilities"))
        checklist(spec.planned_capabilities)

    with right:
        with st.container(border=True):
            st.markdown(tr("module_overview.delivery_plan"))
            key_value_list(
                [
                    (tr("module_overview.status"), spec.status.label),
                    (tr("module_overview.phase"), tr("module_overview.phase_2", phase=spec.phase)),
                    (tr("module_overview.builds_on"), tr("module_overview.phase_0_platform_foundation")),
                ]
            )
        if spec.status is ModuleStatus.IN_DEVELOPMENT:
            with st.container(border=True):
                st.markdown(tr("module_overview.foundation_ready_for_this_module"))
                checklist([str(x) for x in _FOUNDATION_READY], done=True)
