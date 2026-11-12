"""One chart theme for every chart in the app, in the reader's mode: series, gridlines and labels from the design tokens
(first series navy in light mode and cream in dark mode, the second periwinkle), sizes that fit a phone. In dark mode the
bars glow at their edges and lines along their length (a CSS filter in theme.py; light mode stays crisp). Pages show
charts only through `show_chart`."""

from __future__ import annotations

import altair as alt
import streamlit as st

from .tokens import CHART, FONTS, MEANING


def mode() -> str:
    """The mode the page is shown in (set by apply_theme for each run)."""
    try:
        shown = st.session_state.get("fq_shown_mode", "light")
    except Exception:  # noqa: BLE001  (outside a running app)
        shown = "light"
    return shown if shown in CHART else "light"


def palette() -> tuple[str, ...]:
    return CHART[mode()]["series"]


def series(n: int) -> str:
    """The n-th series colour (0 is the first series)."""
    colours = palette()
    return colours[n % len(colours)]


def profit_colour() -> str:
    return CHART[mode()]["profit"]


def loss_colour() -> str:
    return CHART[mode()]["loss"]


def label_colour() -> str:
    return CHART[mode()]["label"]


def value_colour() -> str:
    """Numbers written on bars and inside the donut."""
    return CHART[mode()]["value"]


def grid_colour() -> str:
    return CHART[mode()]["grid"]


def warning_colour() -> str:
    return MEANING[mode()]["warning"]


def success_colour() -> str:
    """Money coming in (the meaning colour for good, as in the mockups' green dots)."""
    return MEANING[mode()]["success"]


def axis() -> dict:
    """Axis settings for alt.Axis(**axis()): an axis's own settings win over the chart config, so chart code uses these too."""
    c = CHART[mode()]
    return {"labelColor": c["label"], "titleColor": c["title"], "gridColor": c["grid"], "domain": False, "tickColor": c["grid"],
            "labelFontSize": 12, "titleFontSize": 12, "titleFontWeight": 600, "labelLimit": 140, "labelOverlap": True}  # fmt: skip


def themed(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    """The chart with the shared theme applied (fills its container's width; text sized for phones and desktops)."""
    c = CHART[mode()]
    return (
        chart.configure(background="transparent", font=FONTS["en"], autosize=alt.AutoSizeParams(type="fit", contains="padding"))
        .configure_axis(**axis())
        .configure_legend(labelColor=c["label"], titleColor=c["title"], labelFontSize=12, titleFontSize=12, orient="top", labelLimit=160,
                          symbolSize=90)
        .configure_title(color=c["title"], fontSize=14, fontWeight=700, anchor="start")
        .configure_range(category=list(c["series"]))
        .configure_text(color=c["value"], fontSize=12)
        .configure_view(strokeWidth=0)
    )  # fmt: skip


def show_chart(where, chart: alt.TopLevelMixin, *, width: str = "stretch") -> None:
    """Show a chart in the shared theme. `where` is `st` or a container."""
    where.altair_chart(themed(chart), width=width, theme=None)


__all__ = ["axis", "grid_colour", "label_colour", "loss_colour", "mode", "palette", "profit_colour", "series", "show_chart", "themed",
           "value_colour", "warning_colour"]
