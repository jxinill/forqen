"""Altair charts for Finance AI. Data comes from forqen.modules.finance.calculations."""

from __future__ import annotations

from forqen.i18n import tr


from collections.abc import Sequence

import altair as alt
import pandas as pd

from forqen.modules.finance.calculations import CategoryRow, MonthlyRow
from forqen.models.money import as_one_view, format_money, format_percent

from ...design.charts import axis, label_colour, loss_colour, palette, profit_colour, series, value_colour, warning_colour


def _axis() -> dict:
    """The shared axis style, with dashed gridlines."""
    return {**axis(), "gridDash": [3, 3]}


def money_unit(max_abs_paise: int) -> tuple[int, str]:
    """Pick a readable unit for an axis: ₹ lakh, ₹ thousand or ₹."""
    if max_abs_paise >= 1_00_000 * 100:
        return 1_00_000 * 100, tr("finance.charts.lakh")
    if max_abs_paise >= 1_000 * 100:
        return 1_000 * 100, tr("finance.charts.thousand")
    return 100, "₹"


def _series_colours() -> dict[str, str]:
    """The two money series under their names in the current language, so the colours follow the rows."""
    return {tr("finance.charts.revenue"): series(0), tr("finance.charts.expenses"): series(1)}


@as_one_view
def revenue_expense_chart(monthly: Sequence[MonthlyRow], *, height: int = 280) -> alt.Chart:
    divisor, unit = money_unit(max((max(m.revenue_paise, m.expenses_paise) for m in monthly), default=0))
    order = [m.label for m in monthly]
    rows = [
        {"Month": m.label, "Series": series, "Value": paise / divisor, "Amount": format_money(paise)}
        for m in monthly
        for series, paise in ((tr("finance.charts.revenue"), m.revenue_paise), (tr("finance.charts.expenses"), m.expenses_paise))
    ]
    return (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("Month:N", sort=order, axis=alt.Axis(labelAngle=0, title=None, **_axis())),
            xOffset=alt.XOffset("Series:N", sort=list(_series_colours())),
            y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=5, **_axis())),
            color=alt.Color(
                "Series:N",
                scale=alt.Scale(domain=list(_series_colours()), range=list(_series_colours().values())),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[alt.Tooltip("Month:N", title=tr("chart.month")), alt.Tooltip("Series:N", title=tr("chart.series")), alt.Tooltip("Amount:N", title=tr("chart.amount"))],
        )
        .properties(height=height)
    )


@as_one_view
def net_profit_chart(monthly: Sequence[MonthlyRow], *, height: int = 280) -> alt.Chart:
    divisor, unit = money_unit(max((abs(m.net_profit_paise) for m in monthly), default=0))
    order = [m.label for m in monthly]
    rows = [
        {
            "Month": m.label,
            "Value": m.net_profit_paise / divisor,
            "Result": tr("finance.charts.profit") if m.net_profit_paise >= 0 else tr("finance.charts.loss"),
            "Amount": format_money(m.net_profit_paise),
        }
        for m in monthly
    ]
    bars = (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadius=3)
        .encode(
            x=alt.X("Month:N", sort=order, axis=alt.Axis(labelAngle=0, title=None, **_axis())),
            y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=5, **_axis())),
            color=alt.Color(
                "Result:N",
                scale=alt.Scale(domain=[tr("finance.charts.profit"), tr("finance.charts.loss")], range=[profit_colour(), loss_colour()]),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[alt.Tooltip("Month:N", title=tr("chart.month")), alt.Tooltip("Result:N", title=tr("chart.result")), alt.Tooltip("Amount:N", title=tr("finance.charts.net"))],
        )
    )
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=label_colour(), strokeWidth=1).encode(y="y:Q")
    return (bars + zero).properties(height=height)


@as_one_view
def expense_category_chart(categories: Sequence[CategoryRow], *, limit: int = 8) -> alt.Chart:
    shown = list(categories[:limit])
    rest = categories[limit:]
    if rest:
        other = sum(c.amount_paise for c in rest)
        shown.append(CategoryRow(tr("finance.charts.other_categories", rest=len(rest)), other, sum(c.share_pct for c in rest)))
    divisor, unit = money_unit(max((c.amount_paise for c in shown), default=0))
    rows = [
        {
            "Category": c.category,
            "Value": c.amount_paise / divisor,
            "Amount": format_money(c.amount_paise),
            "Share": format_percent(c.share_pct),
        }
        for c in shown
    ]
    bars = (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, color=profit_colour())
        .encode(
            y=alt.Y("Category:N", sort=[r["Category"] for r in rows], axis=alt.Axis(title=None, **_axis())),
            x=alt.X("Value:Q", title=unit, axis=alt.Axis(tickCount=4, **_axis()), scale=alt.Scale(domain=[0, max((r["Value"] for r in rows), default=0) * 1.3 or 1])),
            tooltip=[alt.Tooltip("Category:N", title=tr("chart.category")), alt.Tooltip("Amount:N", title=tr("chart.amount")), alt.Tooltip("Share:N", title=tr("finance.charts.share_of_expenses"))],
        )
    )
    labels = bars.mark_text(align="left", dx=4, color=value_colour(), fontSize=11).encode(text="Share:N")
    return (bars + labels).properties(height=max(120, 34 * len(rows)))


# ------------------------------------------------------------------ dashboard charts (Home)


def _month_short(m: MonthlyRow) -> str:
    return m.month.strftime("%b %y")


def _month_label_expr(monthly: Sequence[MonthlyRow]) -> str:
    """Vega label expression: month names only ("Sep"), with the year on the first month and on each January
    ("Nov 25", "Dec", "Jan 26") when the months span more than one year, so the labels never run together."""
    if len({m.month.year for m in monthly}) <= 1:
        return "substring(datum.value, 0, 3)"
    first = _month_short(monthly[0])
    return f"(substring(datum.value, 0, 3) == 'Jan' || datum.value == '{first}') ? datum.value : substring(datum.value, 0, 3)"


@as_one_view
def trend_area_chart(monthly: Sequence[MonthlyRow], *, height: int = 230) -> alt.Chart:
    """Revenue (green) and expenses (indigo) as smooth lines with soft gradient fills."""
    divisor, unit = money_unit(max((max(m.revenue_paise, m.expenses_paise) for m in monthly), default=0))
    order = [_month_short(m) for m in monthly]
    rows = [
        {"Month": _month_short(m), "Series": series, "Value": paise / divisor, "Amount": format_money(paise)}
        for m in monthly
        for series, paise in ((tr("finance.charts.revenue"), m.revenue_paise), (tr("finance.charts.expenses"), m.expenses_paise))
    ]
    x_axis = alt.Axis(labelAngle=0, title=None, grid=False, labelExpr=_month_label_expr(monthly),
                      **{k: v for k, v in _axis().items() if k != "gridDash"})
    base = alt.Chart(pd.DataFrame(rows)).encode(
        x=alt.X("Month:N", sort=order, axis=x_axis),
        y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=4, **_axis())),
        tooltip=[alt.Tooltip("Month:N", title=tr("chart.month")), alt.Tooltip("Series:N", title=tr("chart.series")), alt.Tooltip("Amount:N", title=tr("chart.amount"))],
    )
    areas = [
        base.transform_filter(alt.datum.Series == series).mark_area(
            interpolate="monotone", opacity=0.28,
            color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                               stops=[alt.GradientStop(color="transparent", offset=0), alt.GradientStop(color=colour, offset=1)]),
        )
        for series, colour in _series_colours().items()
    ]  # fmt: skip
    lines = base.mark_line(interpolate="monotone", strokeWidth=2.4, point=alt.OverlayMarkDef(size=26, filled=True)).encode(
        color=alt.Color("Series:N", scale=alt.Scale(domain=list(_series_colours()), range=list(_series_colours().values())),
                        legend=alt.Legend(orient="top", direction="horizontal", title=None,
                                          symbolType="circle", offset=4)),
    )  # fmt: skip
    return alt.layer(*areas, lines).properties(height=height).configure_view(strokeWidth=0)


@as_one_view
def expense_donut(categories: Sequence[CategoryRow], *, limit: int = 4, size: int = 170) -> tuple[alt.Chart, list[tuple[str, str, str]]]:
    """Donut of expense categories (top `limit` + Other) and legend rows (name, share, colour)."""
    shown = list(categories[:limit])
    rest = categories[limit:]
    if rest:
        shown.append(CategoryRow(tr("finance.charts.other"), sum(c.amount_paise for c in rest), sum(c.share_pct for c in rest)))
    colours = list(palette()[: len(shown)])
    total = sum(c.amount_paise for c in shown)
    rows = [{"Category": c.category, "Value": c.amount_paise, "Amount": format_money(c.amount_paise), "Share": format_percent(c.share_pct)}
            for c in shown]  # fmt: skip
    data = pd.DataFrame(rows)
    ring = alt.Chart(data).mark_arc(innerRadius=size * 0.36, outerRadius=size * 0.46, cornerRadius=4, padAngle=0.02).encode(
        theta=alt.Theta("Value:Q", stack=True),
        color=alt.Color("Category:N", scale=alt.Scale(domain=[c.category for c in shown], range=colours), legend=None),
        order=alt.Order("Value:Q", sort="descending"),
        tooltip=[alt.Tooltip("Category:N", title=tr("chart.category")), alt.Tooltip("Amount:N", title=tr("chart.amount")), alt.Tooltip("Share:N", title=tr("chart.share"))],
    )  # fmt: skip
    text = format_money(total)
    hole = size * 0.36 * 2 - 10  # the hole's width, less a margin
    font = max(9, min(15, int(hole / (0.62 * len(text)))))  # bold digits are about 0.62 em wide: the total fits the hole
    label = alt.Chart(pd.DataFrame({"t": [text]})).mark_text(fontSize=font, fontWeight=700, color=value_colour()).encode(text="t:N")
    chart = (ring + label).properties(width=size, height=size).configure_view(strokeWidth=0)
    legend = [(c.category, format_percent(c.share_pct), colour) for c, colour in zip(shown, colours, strict=True)]
    return chart, legend


@as_one_view
def profit_bars(monthly: Sequence[MonthlyRow], *, height: int = 190) -> alt.Chart:
    """Monthly net profit: purple gradient bars, red for loss months."""
    divisor, unit = money_unit(max((abs(m.net_profit_paise) for m in monthly), default=0))
    order = [_month_short(m) for m in monthly]
    rows = [{"Month": _month_short(m), "Value": m.net_profit_paise / divisor, "Result": tr("finance.charts.profit") if m.net_profit_paise >= 0 else tr("finance.charts.loss"),
             "Amount": format_money(m.net_profit_paise)} for m in monthly]  # fmt: skip
    base = alt.Chart(pd.DataFrame(rows)).encode(
        x=alt.X("Month:N", sort=order, axis=alt.Axis(labelAngle=0, title=None, grid=False,
                                                     labelExpr=_month_label_expr(monthly),
                                                     **{k: v for k, v in _axis().items() if k != "gridDash"})),
        y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=4, **_axis())),
        tooltip=[alt.Tooltip("Month:N", title=tr("chart.month")), alt.Tooltip("Result:N", title=tr("chart.result")), alt.Tooltip("Amount:N", title=tr("finance.charts.net"))],
    )
    profit = base.transform_filter(alt.datum.Result == tr("finance.charts.profit")).mark_bar(
        cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=14,
        color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                           stops=[alt.GradientStop(color=profit_colour(), offset=0), alt.GradientStop(color=profit_colour(), offset=1)]),
    )  # fmt: skip
    loss = base.transform_filter(alt.datum.Result == tr("finance.charts.loss")).mark_bar(cornerRadiusBottomLeft=4, cornerRadiusBottomRight=4,
                                                                       size=14, color=loss_colour())  # fmt: skip
    return alt.layer(profit, loss).properties(height=height).configure_view(strokeWidth=0)


# ------------------------------------------------------------------ cash forecast


@as_one_view
def forecast_chart(days, *, safety_buffer_paise: int | None, lowest_day, height: int = 280) -> alt.Chart:
    """Projected daily balance (an estimate) with the zero line, the safety buffer and the lowest point marked."""
    values = [d.closing_paise for d in days] + [0] + ([safety_buffer_paise] if safety_buffer_paise is not None else [])
    divisor, unit = money_unit(max((abs(v) for v in values), default=0))
    frame = pd.DataFrame([{"Date": d.day.isoformat(), "Value": d.closing_paise / divisor, "Balance": format_money(d.closing_paise)}
                          for d in days])  # fmt: skip
    x = alt.X("Date:T", title=None, axis=alt.Axis(format="%d %b", labelAngle=0, **_axis()))
    line = alt.Chart(frame).mark_line(strokeWidth=2.4, color=profit_colour(), interpolate="step-after").encode(
        x=x, y=alt.Y("Value:Q", title=unit, axis=alt.Axis(tickCount=5, **_axis())),
        tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"), alt.Tooltip("Balance:N", title=tr("finance.charts.projected_balance"))],
    )  # fmt: skip
    layers = [line, alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=loss_colour(), strokeWidth=1.5).encode(y="y:Q")]
    if safety_buffer_paise is not None:
        layers.append(alt.Chart(pd.DataFrame({"y": [safety_buffer_paise / divisor], "label": [tr("finance.charts.safety_buffer")]}))
                      .mark_rule(color=warning_colour(), strokeDash=[6, 4], strokeWidth=1.5).encode(y="y:Q", tooltip=["label:N"]))  # fmt: skip
    low = frame[frame["Date"] == lowest_day.isoformat()]
    layers.append(alt.Chart(low).mark_point(size=110, filled=True, color=warning_colour()).encode(
        x=x, y="Value:Q", tooltip=[alt.Tooltip("Date:T", format="%d %b %Y", title=tr("finance.charts.lowest_on")), alt.Tooltip("Balance:N", title=tr("finance.charts.lowest_balance"))]))
    layers.append(alt.Chart(low).mark_text(dy=-14, color=value_colour(), fontSize=11).encode(x=x, y="Value:Q", text="Balance:N"))
    return alt.layer(*layers).properties(height=height)
