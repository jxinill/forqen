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
    Category.MARKETING: ("Advertising & Marketing", "How efficiently your ad spend turns into clicks, leads, customers and revenue."),
    Category.PROFITABILITY: ("Finance & Profitability", "How much of your revenue you keep as profit, and how fast revenue and costs are changing."),
    Category.SALES: ("Sales & Growth", "Order size, revenue per customer, prices and growth."),
    Category.CUSTOMERS: ("Customer Acquisition & Retention", "What it costs to win customers, how long they stay and what they are worth."),
    Category.CASH: ("Cash Flow & Liquidity", "Cash coming in and going out, and whether you can pay short-term bills."),
    Category.INVENTORY: ("Inventory & Operations", "How quickly stock sells and how much money is tied up in it."),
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
            "ok": "Calculated", "missing": "Missing information", "invalid": "Invalid input",
            "undefined": "Cannot be calculated", "not_applicable": "Not applicable", "incompatible": "Not comparable",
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
    currency: str = "INR",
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
            problems.append(f"{spec.label} is not a valid number.")
            continue
        if value is None:
            if spec.required:
                missing.append(spec.label)
                continue
            value = spec.default if spec.default is not None else Decimal(0)
            shown = fmt.money(value) if spec.kind is InputKind.MONEY else fmt.number(value)
            notes.append(f"{spec.label} was left blank and is treated as {shown}.")
        if value < 0 and not spec.allow_negative:
            problems.append(f"{spec.label} cannot be negative.")
        if spec.kind is InputKind.COUNT and value != value.to_integral_value():
            problems.append(f"{spec.label} must be a whole number.")
        values[spec.key] = value

    def result(status: Status, message: str = "", **kw: Any) -> MetricResult:
        return MetricResult(metric.key, status, metric.unit, message=message, notes=tuple(notes), **kw)

    if problems:
        return result(Status.INVALID, " ".join(problems))
    if missing:
        return result(Status.MISSING, "Enter " + ", ".join(missing) + " to calculate this.")
    unconfirmed = [c.label for c in metric.confirmations if not (confirmations or {}).get(c.key)]
    if unconfirmed:
        return result(
            Status.INCOMPATIBLE,
            "These values can only be compared when you confirm: " + " · ".join(unconfirmed),
        )

    try:
        outcome = metric.compute(values, fmt)
    except MetricError as exc:
        return result(exc.status, str(exc))
    except (InvalidOperation, ZeroDivisionError):
        return result(Status.UNDEFINED, "This cannot be calculated with these values (division by zero).")

    notes.extend(outcome.notes)
    return MetricResult(
        metric.key, Status.OK, metric.unit, value=outcome.value, display=fmt.value(outcome.value, metric.unit),
        interpretation=outcome.interpretation, notes=tuple(notes),
    )  # fmt: skip
