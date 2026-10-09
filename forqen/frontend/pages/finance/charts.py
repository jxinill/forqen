"""Altair charts for Finance AI. Data comes from forqen.modules.finance.calculations."""

from __future__ import annotations

from collections.abc import Sequence

import altair as alt
import pandas as pd

from forqen.modules.finance.calculations import CategoryRow, MonthlyRow
from forqen.modules.finance.money import format_inr

from ...design.theme import CHART_LOSS, CHART_PROFIT, CHART_SERIES, TOKENS

_AXIS = {"labelColor": TOKENS["muted"], "titleColor": TOKENS["muted"], "gridColor": TOKENS["border"], "domain": False}


def money_unit(max_abs_paise: int) -> tuple[int, str]:
    """Pick a readable unit for an axis: ₹ lakh, ₹ thousand or ₹."""
    if max_abs_paise >= 1_00_000 * 100:
        return 1_00_000 * 100, "₹ lakh"
    if max_abs_paise >= 1_000 * 100:
        return 1_000 * 100, "₹ thousand"
    return 100, "₹"


def revenue_expense_chart(monthly: Sequence[MonthlyRow], *, height: int = 280) -> alt.Chart:
    divisor, unit = money_unit(max((max(m.revenue_paise, m.expenses_paise) for m in monthly), default=0))
    order = [m.label for m in monthly]
    rows = [
        {"Month": m.label, "Series": series, "Value": paise / divisor, "Amount": format_inr(paise)}
        for m in monthly
        for series, paise in (("Revenue", m.revenue_paise), ("Expenses", m.expenses_paise))
    ]
    return (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("Month:N", sort=order, axis=alt.Axis(labelAngle=0, title=None, **_AXIS)),
            xOffset=alt.XOffset("Series:N", sort=list(CHART_SERIES)),
            y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=5, **_AXIS)),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(domain=list(CHART_SERIES), range=list(CHART_SERIES.values())),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[alt.Tooltip("Month:N"), alt.Tooltip("Series:N"), alt.Tooltip("Amount:N")],
        )
        .properties(height=height)
    )


def net_profit_chart(monthly: Sequence[MonthlyRow], *, height: int = 280) -> alt.Chart:
    divisor, unit = money_unit(max((abs(m.net_profit_paise) for m in monthly), default=0))
    order = [m.label for m in monthly]
    rows = [
        {
            "Month": m.label,
            "Value": m.net_profit_paise / divisor,
            "Result": "Profit" if m.net_profit_paise >= 0 else "Loss",
            "Amount": format_inr(m.net_profit_paise),
        }
        for m in monthly
    ]
    bars = (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadius=3)
        .encode(
            x=alt.X("Month:N", sort=order, axis=alt.Axis(labelAngle=0, title=None, **_AXIS)),
            y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=5, **_AXIS)),
            color=alt.Color(
                "Result:N",
                scale=alt.Scale(domain=["Profit", "Loss"], range=[CHART_PROFIT, CHART_LOSS]),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[alt.Tooltip("Month:N"), alt.Tooltip("Result:N"), alt.Tooltip("Amount:N", title="Net")],
        )
    )
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=TOKENS["muted"], strokeWidth=1).encode(y="y:Q")
    return (bars + zero).properties(height=height)


def expense_category_chart(categories: Sequence[CategoryRow], *, limit: int = 8) -> alt.Chart:
    shown = list(categories[:limit])
    rest = categories[limit:]
    if rest:
        other = sum(c.amount_paise for c in rest)
        shown.append(CategoryRow(f"Other ({len(rest)} categories)", other, sum(c.share_pct for c in rest)))
    divisor, unit = money_unit(max((c.amount_paise for c in shown), default=0))
    rows = [
        {
            "Category": c.category,
            "Value": c.amount_paise / divisor,
            "Amount": format_inr(c.amount_paise),
            "Share": f"{c.share_pct:.1f}%",
        }
        for c in shown
    ]
    return (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, color=TOKENS["primary"])
        .encode(
            y=alt.Y("Category:N", sort=[r["Category"] for r in rows], axis=alt.Axis(title=None, labelLimit=180, **_AXIS)),
            x=alt.X("Value:Q", title=unit, axis=alt.Axis(tickCount=4, **_AXIS)),
            tooltip=[alt.Tooltip("Category:N"), alt.Tooltip("Amount:N"), alt.Tooltip("Share:N", title="Share of expenses")],
        )
        .properties(height=max(120, 34 * len(rows)))
    )
