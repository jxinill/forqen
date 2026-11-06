"""Every chart is shown through the shared chart theme (forqen/frontend/design/charts.py)."""

from __future__ import annotations

import datetime as dt

from forqen.config import PROJECT_ROOT
import pytest
import streamlit as st

from forqen.frontend.design.charts import themed
from forqen.frontend.design.tokens import CHART
from forqen.frontend.pages.finance.charts import expense_category_chart, revenue_expense_chart
from forqen.modules.finance.calculations import CategoryRow, MonthlyRow


def test_pages_show_charts_only_through_the_shared_theme():
    for path in (PROJECT_ROOT / "forqen" / "frontend").rglob("*.py"):
        if path.name != "charts.py" or "design" not in path.parts:
            assert ".altair_chart(" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_theme_follows_the_mode_shown(mode, monkeypatch):
    """Navy first series in light mode, cream in dark mode, periwinkle second; labels and gridlines from the tokens."""
    import inspect

    monkeypatch.setattr(st, "session_state", {"fq_shown_mode": mode})
    fields = inspect.signature(MonthlyRow).parameters
    month = MonthlyRow(**{n: (dt.date(2026, 4, 1) if n == "month" else 100_000) for n in fields})
    for chart in (revenue_expense_chart([month]), expense_category_chart([CategoryRow("Rent", 50_000, 100)])):
        spec = themed(chart).to_dict()
        assert spec["config"]["axis"]["labelColor"] == CHART[mode]["label"]
        assert spec["config"]["axis"]["gridColor"] == CHART[mode]["grid"]
        assert spec["config"]["legend"]["labelColor"] == CHART[mode]["label"]
        assert spec["config"]["range"]["category"] == list(CHART[mode]["series"])
    assert CHART[mode]["series"][:2] == (("#14213D", "#8FA8E8") if mode == "light" else ("#F4EDE0", "#8FA8E8"))


def test_the_donut_total_fits_inside_the_hole():
    chart, _ = __import__("forqen.frontend.pages.finance.charts", fromlist=["x"]).expense_donut(
        [CategoryRow("Stock purchases", 10_38_90_071_00, 100)], size=150)
    text = next(layer for layer in chart.to_dict()["layer"] if layer["mark"]["type"] == "text")
    font, digits = text["mark"]["fontSize"], len(text["data"]["values"][0]["t"]) if "values" in text.get("data", {}) else 13
    assert 0.62 * font * digits <= 150 * 0.72


def test_bar_value_labels_are_light_not_the_bar_colour():
    from forqen.frontend.pages.sales.charts import channel_chart
    from forqen.modules.sales.calculations import ChannelSales
    from forqen.modules.sales.models import Channel

    fields = __import__("inspect").signature(ChannelSales).parameters
    row = ChannelSales(**{n: {"channel": Channel.B2B, "share_pct": 60}.get(n, 1) for n in fields})
    text = next(layer for layer in channel_chart([row]).to_dict()["layer"] if layer["mark"]["type"] == "text")
    assert text["encoding"]["color"] == {"value": __import__("forqen.frontend.design.charts", fromlist=["x"]).value_colour()}
