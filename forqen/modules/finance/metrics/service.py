"""Metrics Center use cases."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import date
from typing import Any

from forqen.errors import ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..models import clean_text
from ..service import FinanceService
from .catalog import get_metric
from .engine import MetricResult, evaluate
from .formatting import CURRENCIES
from .repository import DataSource, SavedCalculation, SavedCalculationDraft, SavedMetricsRepository
from .sources import ImportedFigures, build_imported_figures

NAME_MAX_LENGTH = 80


def combined_source(sources: Iterable[DataSource]) -> DataSource:
    """Overall label for a calculation from the source of each entered input."""
    used = set(sources)
    if not used or used == {DataSource.MANUAL}:
        return DataSource.MANUAL
    if used == {DataSource.IMPORTED}:
        return DataSource.IMPORTED
    return DataSource.MIXED


class MetricsService:
    def __init__(self, finance: FinanceService) -> None:
        self._finance = finance

    @staticmethod
    def calculate(
        metric_key: str,
        raw: Mapping[str, Any],
        *,
        currency: str = "INR",
        confirmations: Mapping[str, bool] | None = None,
    ) -> MetricResult:
        if currency not in CURRENCIES:
            raise ValidationError(f"Unsupported currency {currency}.")
        return evaluate(get_metric(metric_key), raw, currency=currency, confirmations=confirmations)

    def imported_figures(
        self,
        ctx: BusinessContext,
        start: date,
        end: date,
        *,
        cogs_categories: Iterable[str] = (),
        ad_categories: Iterable[str] = (),
        currency: str = "INR",
    ) -> ImportedFigures:
        ctx.require(Permission.FINANCE_VIEW)
        return build_imported_figures(
            self._finance.transactions(ctx),
            self._finance.invoices(ctx),
            start,
            end,
            cogs_categories=cogs_categories,
            ad_categories=ad_categories,
            currency=currency,
        )

    @staticmethod
    def _repo(ctx: BusinessContext) -> SavedMetricsRepository:
        return ctx.repository(SavedMetricsRepository)

    def saved(self, ctx: BusinessContext) -> list[SavedCalculation]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).list()

    def name_taken(self, ctx: BusinessContext, name: str) -> bool:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).name_exists(clean_text(name))

    def save(self, ctx: BusinessContext, draft: SavedCalculationDraft) -> int:
        ctx.require(Permission.FINANCE_EDIT)
        name = clean_text(draft.name)
        if not name:
            raise ValidationError("Give the calculation a name.")
        if len(name) > NAME_MAX_LENGTH:
            raise ValidationError(f"The name must be at most {NAME_MAX_LENGTH} characters.")
        if draft.currency not in CURRENCIES:
            raise ValidationError(f"Unsupported currency {draft.currency}.")
        metric = get_metric(draft.metric_key)
        if draft.data_source is not DataSource.MANUAL and draft.currency != "INR":
            raise ValidationError("Calculations using imported records (INR) cannot be saved in another currency.")

        # Never trust a client-side result: recalculate from the saved inputs.
        result = self.calculate(
            metric.key,
            {k: v.value for k, v in draft.inputs.items()},
            currency=draft.currency,
            confirmations=draft.confirmations,
        )
        if not result.is_available:
            raise ValidationError(f"Only calculated results can be saved. {result.message}")
        clean = replace(
            draft,
            name=name,
            result_status=result.status.value,
            result_value=str(result.value),
            result_display=result.display,
            result_text=result.interpretation,
            is_estimate=draft.is_estimate or metric.always_estimate,
        )
        saved_id = self._repo(ctx).create(clean, user_id=ctx.principal.user.id)
        ctx.audit_log().record("finance.metric_saved", user_id=ctx.principal.user.id,
                               details=f"Saved “{name}” ({metric.name}: {result.display}).")  # fmt: skip
        return saved_id

    def delete_saved(self, ctx: BusinessContext, saved_id: int) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        self._repo(ctx).delete(saved_id)
        ctx.audit_log().record("finance.metric_deleted", user_id=ctx.principal.user.id, details="Deleted a saved calculation.")
