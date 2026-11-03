"""Sales charts in the shared chart style."""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Sequence

import altair as alt
import pandas as pd

from forqen.models.money import as_one_view, format_money, round_half_up
from forqen.modules.sales.calculations import ChannelSales, MonthlySales

from ...design.charts import VALUE_LABEL
from ...design.theme import CATEGORY_COLOURS, CHART_PROFIT
from ..finance.charts import _AXIS, money_unit


@as_one_view
def sales_trend_chart(monthly: Sequence[MonthlySales], *, height: int = 260) -> alt.Chart:
    divisor, unit = money_unit(max((m.booked_paise for m in monthly), default=0))
    frame = pd.DataFrame([{tr("sales.charts.month"): m.label, tr("sales.charts.sales_booked"): m.booked_paise / divisor, tr("sales.charts.label"): format_money(m.booked_paise),
                           tr("sales.charts.orders"): m.orders} for m in monthly])  # fmt: skip
    return (
        alt.Chart(frame)
        .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5, color=CHART_PROFIT)
        .encode(
            x=alt.X("Month:N", sort=[m.label for m in monthly], title=None, axis=alt.Axis(labelAngle=0, **{**_AXIS, tr("sales.charts.labeloverlap"): "greedy"})),
            y=alt.Y("Sales booked:Q", title=unit, axis=alt.Axis(**_AXIS)),
            tooltip=[alt.Tooltip(tr("sales.charts.month_n")), alt.Tooltip(tr("sales.charts.label_n"), title=tr("sales.charts.sales_booked")), alt.Tooltip(tr("sales.charts.orders_q"))],
        )
        .properties(height=height)
    )


@as_one_view
def channel_chart(channels: Sequence[ChannelSales], *, height: int = 220) -> alt.Chart:
    frame = pd.DataFrame([{tr("sales.charts.channel"): c.channel.label, tr("sales.charts.share"): float(round_half_up(c.share_pct, 1)), tr("sales.charts.label"): format_money(c.booked_paise),
                           tr("sales.charts.orders"): c.orders} for c in channels])  # fmt: skip
    bars = (
        alt.Chart(frame)
        .mark_bar(cornerRadiusTopRight=5, cornerRadiusBottomRight=5)
        .encode(
            y=alt.Y("Channel:N", sort="-x", title=None, axis=alt.Axis(**_AXIS)),
            x=alt.X("Share:Q", title=tr("sales.charts.share_of_sales_booked"), axis=alt.Axis(**_AXIS), scale=alt.Scale(domain=[0, max(frame["Share"], default=0) * 1.3 or 1])),
            color=alt.Color("Channel:N", legend=None, scale=alt.Scale(range=list(CATEGORY_COLOURS))),
            tooltip=[alt.Tooltip(tr("sales.charts.channel_n")), alt.Tooltip(tr("sales.charts.label_n"), title=tr("sales.charts.sales_booked")), alt.Tooltip(tr("sales.charts.share_q"), title=tr("sales.charts.share_2")),
                     alt.Tooltip(tr("sales.charts.orders_q"))],
        )
    )
    labels = bars.mark_text(align="left", dx=4, fontSize=11).encode(text=alt.Text(tr("sales.charts.share_q"), format=".1f"),
                                                                     color=alt.value(VALUE_LABEL))  # not the bar's colour
    return (bars + labels).properties(height=height)
