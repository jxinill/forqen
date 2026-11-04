"""Saved Metrics Center calculations, scoped to one business."""

from __future__ import annotations

from forqen.i18n import tr

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from forqen.data.database import utc_now
from forqen.data.repositories import TenantScopedRepository
from forqen.errors import NotFoundError, ValidationError

from ..models import normalise_key


class DataSource(StrEnum):
    MANUAL = "manual"
    IMPORTED = "imported"
    MIXED = "mixed"

    @property
    def label(self) -> str:
        return {"manual": tr("finance.metrics.repository.manual_input"), "imported": tr("finance.metrics.repository.imported_records"), "mixed": tr("finance.metrics.repository.imported_manual")}[self.value]


@dataclass(frozen=True)
class SavedInput:
    value: str | None  # Decimal as text, None = left blank
    source: DataSource  # MANUAL or IMPORTED for a single input


@dataclass(frozen=True)
class SavedCalculationDraft:
    name: str
    metric_key: str
    inputs: dict[str, SavedInput]
    confirmations: dict[str, bool]
    result_status: str
    result_value: str | None
    result_display: str
    result_text: str
    currency: str
    period_start: date | None
    period_end: date | None
    channel: str
    data_source: DataSource
    is_estimate: bool


@dataclass(frozen=True)
class SavedCalculation(SavedCalculationDraft):
    id: int = 0
    created_at: str = ""
    created_by: str | None = None


def _to_saved(row: sqlite3.Row) -> SavedCalculation:
    inputs = {k: SavedInput(v["value"], DataSource(v["source"])) for k, v in json.loads(row["inputs_json"]).items()}
    return SavedCalculation(
        name=row["name"],
        metric_key=row["metric_key"],
        inputs=inputs,
        confirmations=json.loads(row["confirmations_json"]),
        result_status=row["result_status"],
        result_value=row["result_value"],
        result_display=row["result_display"],
        result_text=row["result_text"],
        currency=row["currency"],
        period_start=date.fromisoformat(row["period_start"]) if row["period_start"] else None,
        period_end=date.fromisoformat(row["period_end"]) if row["period_end"] else None,
        channel=row["channel"],
        data_source=DataSource(row["data_source"]),
        is_estimate=bool(row["is_estimate"]),
        id=row["id"],
        created_at=row["created_at"],
        created_by=row["created_by_name"],
    )


class SavedMetricsRepository(TenantScopedRepository):
    def name_exists(self, name: str) -> bool:
        with self._db.transaction() as conn:
            return conn.execute(
                "SELECT 1 FROM finance_saved_metrics WHERE business_id = ? AND name_key = ?",
                (self.business_id, normalise_key(name)),
            ).fetchone() is not None

    def create(self, draft: SavedCalculationDraft, *, user_id: str | None) -> int:
        inputs = {k: {"value": v.value, "source": v.source.value} for k, v in draft.inputs.items()}
        with self._db.transaction() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute(
                "SELECT 1 FROM finance_saved_metrics WHERE business_id = ? AND name_key = ?",
                (self.business_id, normalise_key(draft.name)),
            ).fetchone():
                raise ValidationError(tr("finance.metrics.repository.a_saved_calculation_called_already_exists", name=draft.name))
            cursor = conn.execute(
                """
                INSERT INTO finance_saved_metrics (business_id, name, name_key, metric_key, inputs_json,
                    confirmations_json, result_status, result_value, result_display, result_text, currency,
                    period_start, period_end, channel, data_source, is_estimate, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.business_id, draft.name, normalise_key(draft.name), draft.metric_key, json.dumps(inputs),
                    json.dumps(draft.confirmations), draft.result_status, draft.result_value, draft.result_display,
                    draft.result_text, draft.currency,
                    draft.period_start.isoformat() if draft.period_start else None,
                    draft.period_end.isoformat() if draft.period_end else None,
                    draft.channel, draft.data_source.value, int(draft.is_estimate), user_id, utc_now(),
                ),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def list(self) -> list[SavedCalculation]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT s.*, u.display_name AS created_by_name
                FROM finance_saved_metrics s LEFT JOIN users u ON u.id = s.created_by
                WHERE s.business_id = ? ORDER BY s.id DESC
                """,
                (self.business_id,),
            ).fetchall()
        return [_to_saved(r) for r in rows]

    def delete(self, saved_id: int) -> None:
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM finance_saved_metrics WHERE business_id = ? AND id = ?", (self.business_id, saved_id)
            )
            if cursor.rowcount == 0:
                raise NotFoundError(tr("finance.metrics.repository.saved_calculation_not_found"))
