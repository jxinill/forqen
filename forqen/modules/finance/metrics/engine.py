"""Metric engine: parse inputs, validate them, and evaluate a metric safely.

Every evaluation returns a `MetricResult` with an explicit status, so an unavailable value is
never shown as zero:

* OK              calculated
* MISSING         required inputs not entered
* INVALID         an input is impossible (negative count, clicks > impressions, …)
* UNDEFINED       the maths has no meaningful answer (division by zero, growth from zero, …)
* NOT_APPLICABLE  the question does not apply (e.g. cash runway when cash is not falling)
* INCOMPATIBLE    the inputs must be confirmed comparable first (e.g. LTV and CAC definitions)
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from forqen.models.money import as_one_view

from .formatting import Formatter, Unit


class Category(StrEnum):
    MARKETING = "marketing"
    PROFITABILITY = "profitability"
    SALES = "sales"
    CUSTOMERS = "customers"
    CASH = "cash"
    INVENTORY = "inventory"

    @property
    def label(self) -> str:
        return _CATEGORY_TEXT[self][0]

    @property
    def description(self) -> str:
        return _CATEGORY_TEXT[self][1]


_CATEGORY_TEXT = {
    Category.MARKETING: (lt("finance.metrics.engine.advertising_marketing"), lt("finance.metrics.engine.how_efficiently_your_ad_spend_turns")),
    Category.PROFITABILITY: (lt("finance.metrics.engine.finance_profitability"), lt("finance.metrics.engine.how_much_of_your_revenue_you")),
    Category.SALES: (lt("finance.metrics.engine.sales_growth"), lt("finance.metrics.engine.order_size_revenue_per_customer_prices")),
    Category.CUSTOMERS: (lt("finance.metrics.engine.customer_acquisition_retention"), lt("finance.metrics.engine.what_it_costs_to_win_customers")),
    Category.CASH: (lt("finance.metrics.engine.cash_flow_liquidity"), lt("finance.metrics.engine.cash_coming_in_and_going_out")),
    Category.INVENTORY: (lt("finance.metrics.engine.inventory_operations"), lt("finance.metrics.engine.how_quickly_stock_sells_and_how")),
}


class InputKind(StrEnum):
    MONEY = "money"
    COUNT = "count"  # whole numbers
    NUMBER = "number"
    PERCENT = "percent"
    DAYS = "days"
    MONTHS = "months"
    YEARS = "years"

    @property
    def suffix(self) -> str:
        return {"money": "", "count": "", "number": "", "percent": " (%)", "days": " (days)",
                "months": " (months)", "years": " (years)"}[self.value]  # fmt: skip


@dataclass(frozen=True)
class InputSpec:
    key: str
    label: str
    kind: InputKind
    help: str = ""
    required: bool = True
    allow_negative: bool = False
    default: Decimal | None = None  # used only for optional inputs left blank


@dataclass(frozen=True)
class Confirmation:
    key: str
    label: str


class Status(StrEnum):
    OK = "ok"
    MISSING = "missing"
    INVALID = "invalid"
    UNDEFINED = "undefined"
    NOT_APPLICABLE = "not_applicable"
    INCOMPATIBLE = "incompatible"

    @property
    def label(self) -> str:
        return {
            "ok": tr("finance.metrics.engine.calculated"), "missing": tr("finance.metrics.engine.missing_information"), "invalid": tr("finance.metrics.engine.invalid_input"),
            "undefined": tr("finance.metrics.engine.cannot_be_calculated"), "not_applicable": tr("finance.metrics.engine.not_applicable"), "incompatible": tr("finance.metrics.engine.not_comparable"),
        }[self.value]  # fmt: skip


@dataclass(frozen=True)
class Outcome:
    value: Decimal
    interpretation: str
    notes: tuple[str, ...] = ()


class MetricError(Exception):
    status: Status


class Undefined(MetricError):
    status = Status.UNDEFINED


class Invalid(MetricError):
    status = Status.INVALID


class NotApplicable(MetricError):
    status = Status.NOT_APPLICABLE


Compute = Callable[[dict[str, Decimal], Formatter], Outcome]


@dataclass(frozen=True)
class Metric:
    key: str
    name: str
    category: Category
    unit: Unit
    explanation: str
    formula: str
    inputs: tuple[InputSpec, ...]
    compute: Compute = field(repr=False, compare=False)
    caveats: tuple[str, ...] = ()
    confirmations: tuple[Confirmation, ...] = ()
    always_estimate: bool = False


@dataclass(frozen=True)
class MetricResult:
    metric_key: str
    status: Status
    unit: Unit
    value: Decimal | None = None
    display: str = "—"
    message: str = ""
    interpretation: str = ""
    notes: tuple[str, ...] = ()

    @property
    def is_available(self) -> bool:
        return self.status is Status.OK


_BLANK = {"", "none", "nan", "null"}


def parse_number(raw: Any) -> Decimal | None:
    """None/blank -> None (missing). Numbers and numeric text -> Decimal. Otherwise ValueError."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("not a number")
    if isinstance(raw, float):
        if math.isnan(raw):
            return None
        if math.isinf(raw):
            raise ValueError("not a finite number")
        return Decimal(str(raw))
    if isinstance(raw, (int, Decimal)):
        value = Decimal(raw)
    else:
        text = str(raw).strip().replace(",", "")
        if text.lower() in _BLANK:
            return None
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise ValueError("not a number") from None
    if not value.is_finite():
        raise ValueError("not a finite number")
    return value


@as_one_view  # the result and its notes are shown together: one money precision
def evaluate(
    metric: Metric,
    raw: Mapping[str, Any],
    *,
    currency: str = lt("finance.metrics.engine.inr"),
    confirmations: Mapping[str, bool] | None = None,
) -> MetricResult:
    fmt = Formatter(currency)
    values: dict[str, Decimal] = {}
    missing: list[str] = []
    problems: list[str] = []
    notes: list[str] = []

    for spec in metric.inputs:
        try:
            value = parse_number(raw.get(spec.key))
        except ValueError:
            problems.append(tr("finance.metrics.engine.is_not_a_valid_number", label=spec.label))
            continue
        if value is None:
            if spec.required:
                missing.append(spec.label)
                continue
            value = spec.default if spec.default is not None else Decimal(0)
            shown = fmt.money(value) if spec.kind is InputKind.MONEY else fmt.number(value)
            notes.append(tr("finance.metrics.engine.was_left_blank_and_is_treated", label=spec.label, shown=shown))
        if value < 0 and not spec.allow_negative:
            problems.append(tr("finance.metrics.engine.cannot_be_negative", label=spec.label))
        if spec.kind is InputKind.COUNT and value != value.to_integral_value():
            problems.append(tr("finance.metrics.engine.must_be_a_whole_number", label=spec.label))
        values[spec.key] = value

    def result(status: Status, message: str = "", **kw: Any) -> MetricResult:
        return MetricResult(metric.key, status, metric.unit, message=message, notes=tuple(notes), **kw)

    if problems:
        return result(Status.INVALID, " ".join(problems))
    if missing:
        return result(Status.MISSING, tr("finance.metrics.engine.enter") + ", ".join(missing) + tr("finance.metrics.engine.to_calculate_this"))
    unconfirmed = [c.label for c in metric.confirmations if not (confirmations or {}).get(c.key)]
    if unconfirmed:
        return result(
            Status.INCOMPATIBLE,
            tr("finance.metrics.engine.these_values_can_only_be_compared") + " · ".join(unconfirmed),
        )

    try:
        outcome = metric.compute(values, fmt)
    except MetricError as exc:
        return result(exc.status, str(exc))
    except (InvalidOperation, ZeroDivisionError):
        return result(Status.UNDEFINED, tr("finance.metrics.engine.this_cannot_be_calculated_with_these"))

    notes.extend(outcome.notes)
    return MetricResult(
        metric.key, Status.OK, metric.unit, value=outcome.value, display=fmt.value(outcome.value, metric.unit),
        interpretation=outcome.interpretation, notes=tuple(notes),
    )  # fmt: skip
