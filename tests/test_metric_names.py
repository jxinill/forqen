"""No two metrics shown anywhere in the app share a name while using different formulas.

Collects every named definition ("Name = formula") the app shows: the Metrics Center calculators, the Finance overview
cards and calculation rules, the Sales overview cards, and the calculation text of every assistant tool on the demo
data. Names are compared without their abbreviation or qualifier in brackets ("Average order value (AOV)" and
"Average order value (Sales booked)" are the same name), so a shared name must mean one formula."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

import pytest

from forqen.modules.finance.metrics.catalog import METRICS

TODAY = date(2026, 10, 9)
OPERATORS = ("÷", "−", "×", "+", "/")


def name_key(name: str) -> str:
    """'Average order value (AOV)' -> 'average order value'."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", "", name)).strip().lower().strip("*: ")


def formula_key(formula: str) -> str:
    text = formula.lower().replace("-", "−").replace("*", "×").rstrip(". ")
    return re.sub(r"\s+", " ", text).strip()


def definitions(text: str) -> list[tuple[str, str]]:
    """'Revenue = Income − Refunds; Net profit = Revenue − Expenses.' -> [(name, formula), ...] (the last right-hand
    side when a definition is chained: 'A = B − C = D − E' -> D − E)."""
    found = []
    for part in re.split(r";\s+|\.\s+(?=[A-Z*])|\n", text):
        pieces = [p.strip() for p in part.split(" = ")]
        if len(pieces) >= 2 and any(op in pieces[-1] for op in OPERATORS) and "₹" not in part:
            name = re.sub(r"^[-•\s]*", "", pieces[0]).replace("**", "")
            if 0 < len(name) <= 60:
                found.append((name, pieces[-1]))
    return found


@pytest.fixture(scope="module")
def shown(demo_services):
    """(where, name, formula) for every definition shown in the app."""
    from forqen.frontend.pages.finance.overview import pnl_cards
    from forqen.frontend.pages.sales import overview as sales_overview
    from forqen.modules.finance.calculations import TransactionFilter

    rows: list[tuple[str, str, str]] = []
    for metric in METRICS:  # Metrics Center: the calculator's own name and its formula
        rows.append((f"Metrics Center · {metric.key}", metric.name, metric.formula.split(" = ")[-1]))
    for where, text in (("Finance overview rules", _finance_rules_text()), ("Sales overview", sales_overview.CARD_HELP)):
        rows += [(where, n, f) for n, f in definitions(text)]
    ctx = demo_services.access.open_business(demo_services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    totals = demo_services.finance.overview(ctx, TransactionFilter()).totals
    for label, _, help_text in pnl_cards(totals):  # card label with a formula as its help text
        if any(op in help_text for op in OPERATORS) and "₹" not in help_text:
            rows.append(("Finance overview cards", label, help_text))
    for tool in demo_services.assistant.registry.tools_for(ctx):
        declared = tool.parameters.get("properties", {})
        args = {"period": "last_3_months"} if "period" in declared else {}
        if tool.name.endswith("get_product_performance"):
            args["product"] = "LED panel 12W"
        result = demo_services.assistant.registry.run(ctx, tool.name, args, share_names=False)
        rows += [(f"assistant · {tool.name}", n, f) for n, f in definitions(result.calculation)]
    return rows


def _finance_rules_text() -> str:
    import inspect

    from forqen.frontend.pages.finance import overview

    source = inspect.getsource(overview.render_calculation_rules)
    return "\n".join(re.findall(r'"- (\*\*[^"]+)', source)).replace("\\n", "\n")


def test_no_two_metrics_share_a_name_with_different_formulas(shown):
    by_name: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for where, name, formula in shown:
        by_name[name_key(name)][formula_key(formula)].append(f"{where}: {name} = {formula}")
    clashes = {name: dict(formulas) for name, formulas in by_name.items() if len(formulas) > 1}
    assert not clashes, "\n".join(f"“{n}”:\n  " + "\n  ".join(w for ws in f.values() for w in ws) for n, f in clashes.items())


def test_the_collector_sees_the_main_definitions(shown):
    names = {name_key(n) for _, n, _ in shown}
    assert {"revenue", "expenses", "net profit", "average order value", "gross profit", "average sale per transaction"} <= names
    assert len(shown) > 60


def test_metrics_center_names_are_unique():
    names = [name_key(m.name) for m in METRICS]
    assert len(names) == len(set(names))
