"""One chart theme for every chart in the app: light axis labels, titles and legends on the dark background, subtle
gridlines, a high-contrast palette and sizes that fit a phone. Pages show charts only through `show_chart`."""

from __future__ import annotations

import altair as alt

PALETTE = ("#818CF8", "#34D399", "#FBBF24", "#F472B6", "#38BDF8", "#C4B5FD", "#FB923C", "#94A3B8")
LABEL = "#CBD5E1"   # axis labels and legend text
TITLE = "#E2E8F0"   # axis and chart titles
GRID = "rgba(148, 163, 184, 0.16)"
VALUE_LABEL = "#F1F5F9"  # numbers written on bars and inside the donut

# Axis settings for alt.Axis(**AXIS): an axis's own settings win over the chart config, so chart code uses these too.
AXIS = {"labelColor": LABEL, "titleColor": TITLE, "gridColor": GRID, "domain": False, "tickColor": GRID,
        "labelFontSize": 12, "titleFontSize": 12, "titleFontWeight": 500, "labelLimit": 140, "labelOverlap": True}  # fmt: skip


def themed(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    """The chart with the shared theme applied (fills its container's width; text sized for phones and desktops)."""
    return (
        chart.configure(background="transparent", font="Inter, 'Noto Sans Devanagari', 'Noto Sans Gujarati', sans-serif", autosize=alt.AutoSizeParams(type="fit", contains="padding"))
        .configure_axis(**AXIS)
        .configure_legend(labelColor=LABEL, titleColor=TITLE, labelFontSize=12, titleFontSize=12, orient="top", labelLimit=160,
                          symbolSize=90)
        .configure_title(color=TITLE, fontSize=14, fontWeight=600, anchor="start")
        .configure_range(category=list(PALETTE))
        .configure_text(color=VALUE_LABEL, fontSize=12)
        .configure_view(strokeWidth=0)
    )  # fmt: skip


def show_chart(where, chart: alt.TopLevelMixin, *, width: str = "stretch") -> None:
    """Show a chart in the shared theme. `where` is `st` or a container."""
    where.altair_chart(themed(chart), width=width, theme=None)


__all__ = ["AXIS", "GRID", "LABEL", "PALETTE", "TITLE", "VALUE_LABEL", "show_chart", "themed"]
