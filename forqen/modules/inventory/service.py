"""Inventory use cases. Every method takes a BusinessContext and checks permissions first; every change is audited.

Quantities sold come only through the shared read-only port (`forqen.services.sold_quantities`), which the Sales
module implements and `app_factory` supplies. Inventory never reads Sales' tables or code.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from forqen.models.money import format_inr
from forqen.data.parties import ProductRepository, SupplierRepository
from forqen.errors import ForqenError, NotFoundError, PossibleDuplicate, ValidationError
from forqen.models.identity import Permission
from forqen.models.parties import Product, ProductKind, Unit, stock_settings_errors
from forqen.services.auth import BusinessContext
from forqen.services.sold_quantities import NoSalesSource, SoldQuantitiesReader
from forqen.services.supplier_bills import NoSupplierBills, SupplierBills

from . import calculations as calc
from .importer import (CountValidationReport, InventoryParseOptions, PurchaseValidationReport, RecordStatus,
                       validate_purchase_rows)
from .models import (
    Adjustment,
    AdjustmentDraft,
    CountSource,
    InventoryDataState,
    InventoryImportBatch,
    Purchase,
    StockCount,
    parse_quantity,
)
from .repository import CountInsertResult, InventoryRepository, PlannedCount, PlannedPurchase, PurchaseInsertResult


@dataclass(frozen=True)
class InventoryOverview:
    as_of: date
    summary: calc.InventorySummary
    stocks: tuple[calc.ProductStock, ...]  # tracked products only
    state: InventoryDataState
    slow_moving_days: int
    sales_available: bool


@dataclass(frozen=True)
class ProductDetail:
    stock: calc.ProductStock
    timeline: tuple[calc.TimelineRow, ...]  # oldest first, with the running expected balance
    counts: tuple[StockCount, ...]  # newest first, with the variance recorded at the time of each count
    adjustments: tuple[Adjustment, ...]


@dataclass(frozen=True)
class CountEntry:
    product_id: int
    counted: Decimal


@dataclass(frozen=True)
class _NewCount:
    name: str
    product: Product | None  # None: a new product, created when the import is confirmed
    unit: Unit
    counted: Decimal
    when: date
    fingerprint: str = ""


class InventoryService:
    def __init__(self, sales: SoldQuantitiesReader | None = None, *, clock: Callable[[], date] = date.today,
                 slow_moving_days: int = 60, supplier_bills: SupplierBills | None = None) -> None:  # fmt: skip
        self._sales = sales or NoSalesSource()
        self._clock = clock
        self.slow_moving_days = slow_moving_days
        self.supplier_bills: SupplierBills = supplier_bills or NoSupplierBills()  # Finance's, plugged in by the app factory

    def today(self) -> date:
        return self._clock()

    @staticmethod
    def _repo(ctx: BusinessContext) -> InventoryRepository:
        return ctx.repository(InventoryRepository)

    @staticmethod
    def _audit(ctx: BusinessContext, action: str, details: str) -> None:
        ctx.audit_log().record(action, user_id=ctx.principal.user.id, details=details)

    # ------------------------------------------------------------------ reads

    def data_state(self, ctx: BusinessContext) -> InventoryDataState:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).data_state()

    def _movements(self, ctx: BusinessContext, products: Sequence[Product], as_of: date) -> dict[int, list[calc.Movement]]:
        movements = self._repo(ctx).movements()
        sold_ids = [p.id for p in products if p.sales_reduce_stock]
        if sold_ids and self._sales.available:
            for sale in self._sales.sold_quantities(ctx, sold_ids, end=as_of):
                movements.setdefault(sale.product_id, []).append(
                    calc.Movement(calc.MovementKind.SALE, sale.sale_date, sale.quantity, 0, "Sold (completed orders)"))
        return movements

    def _stocks(self, ctx: BusinessContext, as_of: date) -> list[calc.ProductStock]:
        products = ctx.repository(ProductRepository).list()
        movements = self._movements(ctx, products, as_of)
        return [calc.product_stock(p, movements.get(p.id, []), as_of, slow_moving_days=self.slow_moving_days,
                                   sales_available=self._sales.available) for p in products]  # fmt: skip

    def overview(self, ctx: BusinessContext, as_of: date | None = None) -> InventoryOverview:
        """Stock as of today, or as it was at the end of an earlier day: movements and purchase costs up to that day
        only (later counts, purchases and sales are left out)."""
        ctx.require(Permission.INVENTORY_VIEW)
        today = self.today()
        if as_of is not None and as_of > today:
            raise ValidationError("Stock can only be shown up to today, not for a future date.")
        as_of = as_of or today
        stocks = self._stocks(ctx, as_of)
        return InventoryOverview(as_of, calc.summarise(stocks, as_of), tuple(s for s in stocks if s.product.tracks_stock),
                                 self._repo(ctx).data_state(), self.slow_moving_days, self._sales.available)  # fmt: skip

    def products(self, ctx: BusinessContext) -> list[Product]:
        ctx.require(Permission.INVENTORY_VIEW)
        return ctx.repository(ProductRepository).list()

    def product_detail(self, ctx: BusinessContext, product_id: int) -> ProductDetail:
        ctx.require(Permission.INVENTORY_VIEW)
        product = ctx.repository(ProductRepository).get(product_id)
        if product is None:
            raise NotFoundError("Product not found.")
        as_of = self.today()
        movements = self._movements(ctx, [product], as_of).get(product.id, [])
        stock = calc.product_stock(product, movements, as_of, slow_moving_days=self.slow_moving_days,
                                   sales_available=self._sales.available)  # fmt: skip
        repo = self._repo(ctx)
        return ProductDetail(stock, tuple(calc.timeline(movements, as_of)), tuple(repo.counts(product.id)), tuple(repo.adjustments(product.id)))

    def purchases(self, ctx: BusinessContext, start: date | None = None, end: date | None = None) -> list[Purchase]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).purchases(start, end)

    def count_differences(self, ctx: BusinessContext, start: date | None, end: date | None
                          ) -> list[tuple[calc.ProductStock, calc.CountDifference]]:  # fmt: skip
        """Every count in the period that had an expected stock to compare with, for tracked products, valued at the
        product's average cost on the last day of the period. `is_usage` marks stock items that are not sold."""
        ctx.require(Permission.INVENTORY_VIEW)
        last = min(end or self.today(), self.today())
        return [(s, d) for s in self._stocks(ctx, last) if s.product.tracks_stock for d in s.differences
                if (start is None or d.count_date >= start) and d.count_date <= last]  # fmt: skip

    def counts(self, ctx: BusinessContext) -> list[StockCount]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).counts()

    def adjustments(self, ctx: BusinessContext) -> list[Adjustment]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).adjustments()

    def import_batches(self, ctx: BusinessContext) -> list[InventoryImportBatch]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).import_batches()

    def known_products(self, ctx: BusinessContext) -> dict[str, bool]:
        """Product name -> tracks stock?, for the import review."""
        ctx.require(Permission.INVENTORY_VIEW)
        return {p.name: p.tracks_stock for p in ctx.repository(ProductRepository).list()}

    def supplier_names(self, ctx: BusinessContext) -> list[str]:
        ctx.require(Permission.INVENTORY_VIEW)
        return [s.name for s in ctx.repository(SupplierRepository).list()]

    def purchase_fingerprints(self, ctx: BusinessContext) -> set[str]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).purchase_fingerprints()

    def count_fingerprints(self, ctx: BusinessContext) -> set[str]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).count_fingerprints()

    # ------------------------------------------------------------------ writes

    def _refuse_over_demo(self, ctx: BusinessContext) -> None:
        if self._repo(ctx).data_state().has_demo:
            raise ValidationError("This business has DEMO DATA. Remove it before adding real inventory records.")

    def import_purchases(self, ctx: BusinessContext, report: PurchaseValidationReport, *, source_name: str, file_sha256: str = "",
                         confirmed: bool = False) -> PurchaseInsertResult:  # fmt: skip
        """Saves the reviewed purchases. New products and suppliers are created, and existing products start tracking
        stock, only with `confirmed` (after the review step has shown them)."""
        ctx.require(Permission.INVENTORY_EDIT)
        planned = [PlannedPurchase(c.draft, c.fingerprint, c.rows[0]) for c in report.ready]
        if not planned:
            raise ValidationError("There are no purchases to import.")
        if report.needs_confirmation and not confirmed:
            raise ValidationError("Review the new products, suppliers and products to track, then confirm the import.")
        self._refuse_over_demo(ctx)
        if max(p.draft.purchase_date for p in planned) > self.today():
            raise ValidationError("Purchase dates cannot be in the future.")
        result = self._repo(ctx).insert_purchases(planned, source_name=source_name, rows_in_file=report.rows_in_file,
                                                  user_id=ctx.principal.user.id, file_sha256=file_sha256,
                                                  create_missing=confirmed, start_tracking=confirmed)  # fmt: skip
        total = sum(p.draft.total_paise for p in planned)
        self._audit(ctx, "inventory.purchases_imported", f"Imported {result.purchases} purchases ({format_inr(total, decimals=2)}) from {source_name}.")
        for name in result.new_products:
            self._audit(ctx, "product.created", f"Added stock item {name} from purchase import {source_name}.")
        for name in result.new_suppliers:
            self._audit(ctx, "supplier.created", f"Added supplier {name} from purchase import {source_name}.")
        for name in result.started_tracking:
            self._audit(ctx, "product.stock_settings", f"Started tracking stock for {name} (purchase import {source_name}).")
        return result

    def add_purchase(self, ctx: BusinessContext, rows: Sequence[dict], *, on_credit: bool = False,
                     due_date: date | None = None) -> PurchaseInsertResult:  # fmt: skip
        """Save one purchase typed in by hand, through the purchase import's own checks, duplicate check, permission
        check and activity log. `rows` use the import's field keys, one per product line (date, supplier, reference,
        product, quantity, unit_cost). New products and suppliers typed here are added and start tracking stock.

        `on_credit`: bought on credit, so Finance gets a matching supplier bill (through the supplier bill port) due on
        `due_date` (the supplier's credit days suggest one). Paid now otherwise, as every purchase was before."""
        ctx.require(Permission.INVENTORY_EDIT)
        if not rows:
            raise ValidationError("Add at least one product line.")
        if on_credit:
            ctx.require_any(Permission.FINANCE_EDIT, message="Your role ({role}) cannot add the supplier bill that a purchase on "
                        "credit needs. Record it as paid now, or ask an Owner or Accountant.")  # fmt: skip
            if not (rows[0].get("supplier") or "").strip():
                raise ValidationError("A purchase on credit needs a supplier: the bill is owed to them.")
        grouped = [{**r, "row": i + 2, "reference": rows[0].get("reference") or "manual"} for i, r in enumerate(rows)]  # one purchase
        report = validate_purchase_rows(grouped, InventoryParseOptions(today=self.today()), known_products=self.known_products(ctx),
                                        known_suppliers=self.supplier_names(ctx))  # fmt: skip
        [check] = report.purchases
        if check.draft is None:
            raise ValidationError(" ".join(check.messages))
        draft = replace(check.draft, reference=rows[0].get("reference") or "")
        if draft.fingerprint() in self.purchase_fingerprints(ctx):
            raise PossibleDuplicate("An identical purchase is already saved (same date, supplier, reference and lines). "
                                    "If this is a separate purchase, add its bill number as the reference.")  # fmt: skip
        report = replace(report, purchases=(replace(check, status=RecordStatus.READY, draft=draft, fingerprint=draft.fingerprint()),))
        result = self.import_purchases(ctx, report, source_name="Added by hand", confirmed=True)
        if on_credit:
            [purchase_id] = result.purchase_ids
            due = due_date or self.supplier_bills.suggested_due_date(ctx, draft.supplier_name, draft.purchase_date)
            try:
                self.supplier_bills.create_purchase_bill(ctx, supplier_name=draft.supplier_name,
                                                         bill_number=draft.reference or f"PUR-{purchase_id}",
                                                         bill_date=draft.purchase_date, due_date=due,
                                                         amount_paise=draft.total_paise, purchase_id=purchase_id)  # fmt: skip
            except ForqenError:
                self._repo(ctx).delete_batch(result.batch_id)  # no purchase on credit without its bill
                raise
            self._repo(ctx).mark_on_credit(purchase_id)
            self._audit(ctx, "inventory.purchase_on_credit", f"Purchase from {draft.supplier_name} recorded on credit, due "
                        f"{due:%d %b %Y}; Finance holds the bill.")  # fmt: skip
        return result

    def _plan_counts(self, ctx: BusinessContext, rows: Sequence[_NewCount]) -> list[PlannedCount]:
        """Expected stock and variance for each new count, worked out from everything recorded before it (including
        earlier counts in the same batch)."""
        known = [r.product for r in rows if r.product is not None]
        movements = self._movements(ctx, known, max(r.when for r in rows))
        planned = []
        for row in sorted(rows, key=lambda r: r.when):
            if row.product is None:  # a new product has no history to compare with
                planned.append(PlannedCount(row.name, row.unit, row.when, row.counted, None, None, row.fingerprint))
                continue
            history = movements.setdefault(row.product.id, [])
            expected = calc.expected_before_count(history, row.when)
            if row.product.sales_reduce_stock and not self._sales.available:
                expected = None  # never compare against a figure that ignores unknown sales
            variance = None if expected is None else row.counted - expected
            planned.append(PlannedCount(row.product.name, row.product.unit, row.when, row.counted, expected, variance, row.fingerprint))
            history.append(calc.Movement(calc.MovementKind.COUNT, row.when, row.counted, 10**12 + len(planned)))
        return planned

    def record_counts(self, ctx: BusinessContext, entries: Sequence[CountEntry], count_date: date | None = None) -> CountInsertResult:
        """Counts entered in the app (a few items at a time). Each is a new record; history is never overwritten."""
        ctx.require(Permission.INVENTORY_EDIT)
        if not entries:
            raise ValidationError("Enter at least one counted quantity.")
        when = count_date or self.today()
        if when > self.today():
            raise ValidationError("A count cannot be dated in the future.")
        self._refuse_over_demo(ctx)
        products = {p.id: p for p in ctx.repository(ProductRepository).list()}
        rows = []
        for entry in entries:
            product = products.get(entry.product_id)
            if product is None:
                raise NotFoundError("Product not found.")
            if not product.tracks_stock:
                raise ValidationError(f"{product.name} does not track stock. Turn on stock tracking for it first.")
            if any(r.product is product for r in rows):
                raise ValidationError(f"{product.name} is entered twice; enter each product once per count.")
            rows.append(_NewCount(product.name, product, product.unit, parse_quantity(entry.counted, allow_zero=True,
                                                                                      label="Counted quantity"), when))  # fmt: skip
        planned = self._plan_counts(ctx, rows)
        result = self._repo(ctx).insert_counts(planned, source=CountSource.ENTRY, user_id=ctx.principal.user.id,
                                               user_name=ctx.principal.user.display_name)  # fmt: skip
        self._audit(ctx, "inventory.counted", f"Recorded {result.counts} stock count(s) for {when:%d %b %Y}: "
                    + ", ".join(f"{p.product_name} {p.counted}" for p in planned) + ".")  # fmt: skip
        return result

    def import_counts(self, ctx: BusinessContext, report: CountValidationReport, *, source_name: str, file_sha256: str = "",
                      confirmed: bool = False) -> CountInsertResult:  # fmt: skip
        ctx.require(Permission.INVENTORY_EDIT)
        ready = report.ready
        if not ready:
            raise ValidationError("There are no counts to import.")
        if report.new_products and not confirmed:
            raise ValidationError("Review the new products, then confirm the import.")
        self._refuse_over_demo(ctx)
        repo = ctx.repository(ProductRepository)
        rows = []
        for check in ready:
            d = check.draft
            rows.append(_NewCount(d.product_name, repo.find(d.product_name), d.unit, d.counted_quantity, d.count_date, check.fingerprint))
        if max(r.when for r in rows) > self.today():
            raise ValidationError("A count cannot be dated in the future.")
        planned = self._plan_counts(ctx, rows)
        result = self._repo(ctx).insert_counts(planned, source=CountSource.IMPORT, user_id=ctx.principal.user.id,
                                               user_name=ctx.principal.user.display_name, source_name=source_name,
                                               rows_in_file=report.rows_in_file, file_sha256=file_sha256, create_missing=confirmed)  # fmt: skip
        self._audit(ctx, "inventory.counts_imported", f"Imported {result.counts} stock counts from {source_name}.")
        for name in result.new_products:
            self._audit(ctx, "product.created", f"Added stock item {name} from count import {source_name}.")
        return result

    def adjust(self, ctx: BusinessContext, draft: AdjustmentDraft) -> int:
        """A stock adjustment with its required reason. Every adjustment is recorded in the activity log."""
        ctx.require(Permission.INVENTORY_EDIT)
        clean = draft.validated()
        product = ctx.repository(ProductRepository).get(clean.product_id)
        if product is None:
            raise NotFoundError("Product not found.")
        if not product.tracks_stock:
            raise ValidationError(f"{product.name} does not track stock, so it cannot be adjusted.")
        if clean.adjustment_date > self.today():
            raise ValidationError("An adjustment cannot be dated in the future.")
        self._refuse_over_demo(ctx)
        adjustment_id = self._repo(ctx).insert_adjustment(clean, user_id=ctx.principal.user.id, user_name=ctx.principal.user.display_name)
        self._audit(ctx, "inventory.adjusted", f"Adjusted {product.name} by {clean.quantity_change:+} {product.unit.label} on "
                    f"{clean.adjustment_date:%d %b %Y}: {clean.reason.label}" + (f" ({clean.note})" if clean.note else "") + ".")  # fmt: skip
        return adjustment_id

    def update_stock_settings(self, ctx: BusinessContext, product_id: int, kind: ProductKind, tracks_stock: bool,
                              reorder_level: Decimal | None) -> None:  # fmt: skip
        ctx.require(Permission.INVENTORY_EDIT)
        repo = ctx.repository(ProductRepository)
        product = repo.get(product_id)
        if product is None:
            raise NotFoundError("Product not found.")
        errors = stock_settings_errors(ProductKind(kind), tracks_stock, reorder_level)
        if errors:
            raise ValidationError(" ".join(errors))
        repo.set_stock_settings(product_id, ProductKind(kind), tracks_stock, reorder_level)
        level = "no reorder level" if reorder_level is None else f"reorder level {reorder_level} {product.unit.label}"
        self._audit(ctx, "product.stock_settings", f"{product.name}: {ProductKind(kind).label}, "
                    f"{'tracks stock' if tracks_stock else 'does not track stock'}, {level}.")  # fmt: skip

    def insert_demo(self, ctx: BusinessContext, purchases: Sequence[PlannedPurchase], counts: Sequence[tuple[str, date, Decimal]],
                    adjustments: Sequence[tuple[str, AdjustmentDraft]]) -> int:  # fmt: skip
        """Used by the demo data loader only (labelled DEMO DATA). Products must already exist with their stock
        settings. Counts are recorded in date order with the expected stock and variance at the time of each."""
        ctx.require(Permission.INVENTORY_EDIT)
        repo = self._repo(ctx)
        if not repo.data_state().is_empty:
            raise ValidationError("Demo inventory can only be loaded into a business with no inventory records.")
        products = ctx.repository(ProductRepository)
        if purchases:
            repo.insert_purchases(purchases, source_name="DEMO DATA (synthetic)", rows_in_file=len(purchases),
                                  user_id=ctx.principal.user.id, is_demo=True, create_missing=True)  # fmt: skip
        for name, draft in adjustments:
            product = products.find(name)
            if product is None:
                raise NotFoundError(f"Demo product {name} is missing.")
            repo.insert_adjustment(replace(draft, product_id=product.id).validated(), user_id=None, user_name="Demo data", is_demo=True)
        rows = [_NewCount(name, products.find(name), Unit.PIECE, quantity, when) for name, when, quantity in counts]
        if any(r.product is None for r in rows):
            raise NotFoundError("A demo product for a stock count is missing.")
        if rows:
            repo.insert_counts(self._plan_counts(ctx, rows), source=CountSource.DEMO, user_id=None, user_name="Demo data",
                               source_name="DEMO DATA (synthetic)", rows_in_file=len(rows), is_demo=True)  # fmt: skip
        total = len(purchases) + len(counts) + len(adjustments)
        self._audit(ctx, "inventory.demo_loaded", f"Loaded DEMO DATA: {len(purchases)} purchases, {len(counts)} stock counts and "
                                                  f"{len(adjustments)} adjustments.")  # fmt: skip
        return total

    def delete_import(self, ctx: BusinessContext, batch_id: int) -> int:
        ctx.require(Permission.INVENTORY_EDIT)
        kind, removed = self._repo(ctx).delete_batch(batch_id)
        self._audit(ctx, "inventory.import_deleted", f"Deleted an inventory import ({removed} {kind}).")
        return removed


__all__ = ["CountEntry", "InventoryOverview", "InventoryService", "ProductDetail"]
