"""Financial insights: rule-based observations and unusual transactions (no AI needed)."""

from __future__ import annotations

from forqen.i18n import tr

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.calculations import filter_transactions
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_actions, empty_state, insight_card, notice, page_header, section_title
from ...state import page_link, show_flash, switch_to
from .common import demo_banner, filter_bar, finance_eyebrow, money, period_label


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        tr("finance.insights.financial_insights"),
        tr("finance.insights.observations_calculated_from_your_records_wi"),
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state(tr("finance.insights.no_business_selected"), tr("finance.insights.you_are_not_a_member_of"))
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_insights")
    if state.is_empty:
        empty_state(tr("finance.insights.no_financial_records_yet"), tr("finance.insights.upload_a_statement_or_import_transactions"), glyph="◎")
        with empty_actions("insights"):
            page_link("add-data", tr("finance.insights.upload_documents"), ":material/upload_file:")
        return

    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_insights")
    overview = services.finance.overview(ctx, flt)

    section_title(tr("finance.insights.observations"), badge_html=badge(tr("finance.insights.rule_based_verified_data"), "success"))
    st.caption(tr("finance.insights.each_observation_shows_the_comparison_behind", flt=period_label(flt)))
    for insight in overview.insights:
        insight_card(insight.kind.value, insight.title, insight.explanation)

    section_title(tr("finance.insights.unusual_transactions"), badge_html=badge(tr("finance.insights.rule_based"), "neutral"))
    found = find_unusual_transactions(filter_transactions(services.finance.transactions(ctx), flt))
    if not found:
        st.caption(tr("finance.insights.nothing_unusual_found_with_the_current"))  # fmt: skip
    else:
        st.dataframe(
            pd.DataFrame([{tr("finance.insights.date"): a.transaction.date, tr("finance.insights.description"): a.transaction.description, tr("finance.insights.category"): a.transaction.category,
                           tr("finance.insights.type"): a.transaction.txn_type.label, tr("finance.insights.amount"): money(a.transaction.amount_paise, 2), tr("finance.insights.why"): a.reason}
                          for a in found]),
            hide_index=True, width="stretch",
            column_config={tr("finance.insights.date"): st.column_config.DateColumn(format="DD MMM YYYY")},
        )  # fmt: skip
        st.caption(tr("finance.insights.unusual_does_not_mean_wrong_check"))

    uncategorised = [t for t in services.finance.transactions(ctx) if t.txn_type.value.startswith("uncategorised")]
    if uncategorised:
        notice(tr("finance.insights.bank_movement_s_totalling_are_not", uncategorised=len(uncategorised), value=money(sum(t.amount_paise for t in uncategorised))),
               title=tr("finance.insights.unclassified_money"), tone="warning")  # fmt: skip

    st.divider()
    if st.button(tr("finance.insights.discuss_these_insights_with_forqen_ai"), icon=":material/auto_awesome:", type="primary"):
        st.session_state["fq_pending_prompt"] = (tr("finance.insights.explain_my_financial_insights_and_any", lower=period_label(flt).lower()))  # fmt: skip
        switch_to("assistant")
