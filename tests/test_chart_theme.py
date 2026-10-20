"""Every chart is shown through the shared chart theme (forqen/frontend/design/charts.py)."""

from __future__ import annotations

import datetime as dt

from forqen.config import PROJECT_ROOT
from forqen.frontend.design.charts import LABEL, PALETTE, themed
from forqen.frontend.pages.finance.charts import expense_category_chart, revenue_expense_chart
from forqen.modules.finance.calculations import CategoryRow, MonthlyRow


def test_pages_show_charts_only_through_the_shared_theme():
    for path in (PROJECT_ROOT / "forqen" / "frontend").rglob("*.py"):
        if path.name != "charts.py" or "design" not in path.parts:
            assert ".altair_chart(" not in path.read_text(encoding="utf-8"), path


def test_the_theme_uses_light_labels_and_the_high_contrast_palette():
    import inspect

    fields = inspect.signature(MonthlyRow).parameters
    month = MonthlyRow(**{n: (dt.date(2026, 4, 1) if n == "month" else 100_000) for n in fields})
    for chart in (revenue_expense_chart([month]), expense_category_chart([CategoryRow("Rent", 50_000, 100)])):
        spec = themed(chart).to_dict()
        assert spec["config"]["axis"]["labelColor"] == LABEL
        assert spec["config"]["legend"]["labelColor"] == LABEL
        assert spec["config"]["range"]["category"] == list(PALETTE)
