"""Financial insights: rule-based observations and unusual transactions (no AI needed)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from forqen.app_factory import AppServices
from forqen.modules.finance.anomalies import find_unusual_transactions
from forqen.modules.finance.calculations import filter_transactions
from forqen.services.auth import BusinessContext

from ...design.components import badge, empty_state, insight_card, notice, page_header, section_title
from ...state import page_link, show_flash, switch_to
from .common import demo_banner, filter_bar, finance_eyebrow, money, period_label


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    page_header(
        "Financial insights",
        "Observations calculated from your records with transparent rules, plus transactions worth a second look.",
        eyebrow=finance_eyebrow(ctx),
    )
    if ctx is None:
        empty_state("No business selected", "You are not a member of any business yet.")
        return
    show_flash()
    state = services.finance.data_state(ctx)
    demo_banner(services, ctx, state, key="fin_insights")
    if state.is_empty:
        empty_state("No financial records yet", "Upload a statement or import transactions to see insights.", glyph="◎")
        page_link("finance-import", "Upload documents", ":material/upload_file:")
        return

    bounds, categories = services.finance.filter_options(ctx)
    flt = filter_bar(bounds, categories, key="fin_insights")
    overview = services.finance.overview(ctx, flt)

    section_title("Observations", badge_html=badge("Rule-based · verified data", "success"))
    st.caption(f"{period_label(flt)}. Each observation shows the comparison behind it.")
    for insight in overview.insights:
        insight_card(insight.kind.value, insight.title, insight.explanation)

    section_title("Unusual transactions", badge_html=badge("Rule-based", "neutral"))
    found = find_unusual_transactions(filter_transactions(services.finance.transactions(ctx), flt))
    if not found:
        st.caption("Nothing unusual found with the current rules: unusually large for its category (≥ 5 to compare), "
                   "one expense over 25% of spending, or the same payment recorded twice.")  # fmt: skip
    else:
        st.dataframe(
            pd.DataFrame([{"Date": a.transaction.date, "Description": a.transaction.description, "Category": a.transaction.category,
                           "Type": a.transaction.txn_type.label, "Amount": money(a.transaction.amount_paise, 2), "Why": a.reason}
                          for a in found]),
            hide_index=True, width="stretch",
            column_config={"Date": st.column_config.DateColumn(format="DD MMM YYYY")},
        )  # fmt: skip
        st.caption("Unusual does not mean wrong. Check each one against your bills or bank statement.")

    uncategorised = [t for t in services.finance.transactions(ctx) if t.txn_type.value.startswith("uncategorised")]
    if uncategorised:
        notice(f"{len(uncategorised)} bank movement(s) totalling {money(sum(t.amount_paise for t in uncategorised))} are not "
               "classified yet, so they are not in revenue or expenses. Classify them on the Transactions page.",
               title="Unclassified money", tone="warning")  # fmt: skip

    st.divider()
    if st.button("Discuss these insights with Forqen AI", icon=":material/auto_awesome:", type="primary"):
        st.session_state["fq_pending_prompt"] = (f"Explain my financial insights and any unusual transactions for "
                                                 f"{period_label(flt).lower()}, and suggest what to check first.")  # fmt: skip
        switch_to("assistant")
