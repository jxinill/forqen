"""Inventory use cases. Every method takes a BusinessContext and checks permissions first; every change is audited.

Quantities sold come only through the shared read-only port (`forqen.services.sold_quantities`), which the Sales
module implements and `app_factory` supplies. Inventory never reads Sales' tables or code.
"""

from __future__ import annotations

from forqen.i18n import lt, tr

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from forqen.models.money import format_inr
from forqen.data.alerts import AlertRepository
from forqen.data.parties import ProductRepository, SupplierRepository
from forqen.errors import ForqenError, NotFoundError, PossibleDuplicate, ValidationError
from forqen.models.identity import Permission
from forqen.models.parties import Product, ProductKind, Unit, stock_settings_errors
from forqen.services.auth import BusinessContext
from forqen.services.sold_quantities import NoSalesSource, SoldQuantitiesReader
from forqen.services.supplier_bills import BillAmounts, ExpenseLine, NoSupplierBills, SupplierBills

from . import calculations as calc
from . import prices
from .expiry import ProductBatches, product_batches
from .importer import (CountValidationReport, InventoryParseOptions, PurchaseValidationReport, RecordStatus,
                       validate_purchase_rows)
from .models import (
    Adjustment,
    AdjustmentDraft,
    AdjustmentReason,
    CountSource,
    InventoryDataState,
    InventoryImportBatch,
    Purchase,
    StockCount,
    parse_quantity,
)
from .repository import CountInsertResult, InventoryRepository, PlannedCount, PlannedPurchase, PurchaseInsertResult

PRICE_RULE = "inventory.price_up"  # the alert rule whose threshold says what counts as a price rise
PAYMENT_DAYS_BEFORE, PAYMENT_DAYS_AFTER = 3, 15  # how far a bank line and its purchase may be apart
SELLING_PRICE_DAYS = 90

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
                    calc.Movement(calc.MovementKind.SALE, sale.sale_date, sale.quantity, 0, tr("inventory.service.sold_completed_orders")))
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
            raise ValidationError(tr("inventory.service.stock_can_only_be_shown_up"))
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
            raise NotFoundError(tr("inventory.service.product_not_found"))
        as_of = self.today()
        movements = self._movements(ctx, [product], as_of).get(product.id, [])
        stock = calc.product_stock(product, movements, as_of, slow_moving_days=self.slow_moving_days,
                                   sales_available=self._sales.available)  # fmt: skip
        repo = self._repo(ctx)
        return ProductDetail(stock, tuple(calc.timeline(movements, as_of)), tuple(repo.counts(product.id)), tuple(repo.adjustments(product.id)))

    def purchases(self, ctx: BusinessContext, start: date | None = None, end: date | None = None) -> list[Purchase]:
        ctx.require(Permission.INVENTORY_VIEW)
        return self._repo(ctx).purchases(start, end)

    # ------------------------------------------------------------------ supplier prices (read only)

    def rise_threshold(self, ctx: BusinessContext) -> int:
        """The percentage that counts as a price rise: the alert rule's setting (Settings → Alerts), default 5."""
        stored = ctx.repository(AlertRepository).settings().get(PRICE_RULE)
        return stored.thresholds.get("percent", prices.DEFAULT_RISE_PERCENT) if stored else prices.DEFAULT_RISE_PERCENT

    def cost_history(self, ctx: BusinessContext, product_id: int | None = None) -> list[prices.CostPoint]:
        ctx.require(Permission.INVENTORY_VIEW)
        return prices.cost_history(self._repo(ctx).purchases(), product_id)

    def price_rises(self, ctx: BusinessContext, threshold_percent: int | None = None) -> list[prices.PriceRise]:
        """Recent supplier price rises still in force, largest first."""
        threshold = self.rise_threshold(ctx) if threshold_percent is None else threshold_percent
        rules = {p.id: prices.RiseRule(p.price_compare or prices.default_compare(p.tracks_expiry), p.price_threshold)
                 for p in ctx.repository(ProductRepository).list()}  # fmt: skip
        return prices.price_rises(self.cost_history(ctx), self.today(), threshold, rules)

    def supplier_comparison(self, ctx: BusinessContext) -> list[prices.SupplierComparison]:
        return prices.supplier_comparison(self.cost_history(ctx), self.today())

    def margin_effect(self, ctx: BusinessContext, rise: prices.PriceRise) -> prices.MarginEffect | None:
        """Gross margin at the old and new cost, the selling price unchanged: from recent sales, else the default price.
        Only when the cost is in the product's own unit, the one it is sold in."""
        return self.margin_effects(ctx, [rise]).get((rise.product_id, rise.supplier))

    def margin_effects(self, ctx: BusinessContext, rises: Sequence[prices.PriceRise]) -> dict[tuple[int, str], prices.MarginEffect]:
        ctx.require(Permission.INVENTORY_VIEW)
        products = {p.id: p for p in ctx.repository(ProductRepository).list()}
        today = self.today()
        sold = self._sales.average_selling_prices(ctx, {r.product_id for r in rises}, start=today - timedelta(days=SELLING_PRICE_DAYS), end=today)
        out = {}
        for r in rises:
            product = products.get(r.product_id)
            if product is None or r.unit is not product.unit:
                continue
            price, source = sold.get(r.product_id), tr("inventory.service.average_selling_price_last_days", SELLING_PRICE_DAYS=SELLING_PRICE_DAYS)
            if price is None:
                price, source = product.default_price_paise, "default selling price"
            effect = prices.margin_effect(price, source, r.old_cost_paise, r.new_cost_paise)
            if effect is not None:
                out[(r.product_id, r.supplier)] = effect
        return out

    # ------------------------------------------------------------------ expiry (estimates, read only)

    def expiry_overview(self, ctx: BusinessContext, as_of: date | None = None) -> list[ProductBatches]:
        """Stock by batch for the products that track expiry: estimated, first expiry first out. Others are never here."""
        ctx.require(Permission.INVENTORY_VIEW)
        as_of = as_of or self.today()
        products = [p for p in ctx.repository(ProductRepository).list() if p.tracks_expiry and p.tracks_stock]
        if not products:
            return []
        repo = self._repo(ctx)
        movements = self._movements(ctx, products, as_of)
        lots = repo.purchase_lots([p.id for p in products])
        counts: dict[int, list[tuple[str, date, Decimal]]] = {}
        for c in repo.batch_counts():
            counts.setdefault(c.product_id, []).append((c.batch_ref, c.count_date, c.counted_quantity))
        return [product_batches(p, lots.get(p.id, []), movements.get(p.id, []), counts.get(p.id, []), as_of,
                                calc.average_cost(movements.get(p.id, []), as_of)) for p in products]  # fmt: skip

    def product_batches(self, ctx: BusinessContext, product_id: int) -> ProductBatches | None:
        return next((b for b in self.expiry_overview(ctx) if b.product_id == product_id), None)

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

    def _refuse_over_demo(self, ctx: BusinessContext) -> None:  # also used by bill photos
        if self._repo(ctx).data_state().has_demo:
            raise ValidationError(tr("inventory.service.this_business_has_demo_data_remove"))

    def import_purchases(self, ctx: BusinessContext, report: PurchaseValidationReport, *, source_name: str, file_sha256: str = "",
                         confirmed: bool = False) -> PurchaseInsertResult:  # fmt: skip
        """Saves the reviewed purchases. New products and suppliers are created, and existing products start tracking
        stock, only with `confirmed` (after the review step has shown them)."""
        ctx.require(Permission.INVENTORY_EDIT)
        planned = [PlannedPurchase(c.draft, c.fingerprint, c.rows[0]) for c in report.ready]
        if not planned:
            raise ValidationError(tr("inventory.service.there_are_no_purchases_to_import"))
        if report.needs_confirmation and not confirmed:
            raise ValidationError(tr("inventory.service.review_the_new_products_suppliers_and"))
        self._refuse_over_demo(ctx)
        if max(p.draft.purchase_date for p in planned) > self.today():
            raise ValidationError(tr("inventory.service.purchase_dates_cannot_be_in_the"))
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

    def add_purchase(self, ctx: BusinessContext, rows: Sequence[dict], *, on_credit: bool = False, due_date: date | None = None,
                     source_name: str = lt("inventory.service.added_by_hand"), bill_amounts: BillAmounts | None = None, payment_method: str = "", record_expense: bool = False) -> PurchaseInsertResult:  # fmt: skip
        """Save one purchase typed in by hand, through the purchase import's own checks, duplicate check, permission
        check and activity log. `rows` use the import's field keys, one per product line (date, supplier, reference,
        product, quantity, unit_cost). New products and suppliers typed here are added and start tracking stock.

        `on_credit`: bought on credit, so Finance gets a matching supplier bill (through the supplier bill port) due on
        `due_date` (the supplier's credit days suggest one). Paid now otherwise, as every purchase was before.
        `bill_amounts`: what a printed bill says, tax included, for that bill; the purchase itself is the stock's cost.
        `payment_method`, paid now only: "cash" (`record_expense` also adds the Finance expense) or "bank" (the bank line becomes a suggestion when it arrives)."""
        ctx.require(Permission.INVENTORY_EDIT)
        if not rows:
            raise ValidationError(tr("inventory.service.add_at_least_one_product_line"))
        if on_credit and payment_method:
            raise ValidationError(tr("inventory.service.a_purchase_on_credit_is_not"))
        if record_expense and payment_method != "cash":
            raise ValidationError(tr("inventory.service.only_a_purchase_paid_in_cash"))
        if on_credit:
            ctx.require_any(Permission.FINANCE_EDIT, message=tr("inventory.service.your_role_cannot_add_the_supplier"))  # fmt: skip
            if not (rows[0].get("supplier") or "").strip():
                raise ValidationError(tr("inventory.service.a_purchase_on_credit_needs_a"))
        grouped = [{**r, "row": i + 2, "reference": rows[0].get("reference") or "manual"} for i, r in enumerate(rows)]  # one purchase
        report = validate_purchase_rows(grouped, InventoryParseOptions(today=self.today()), known_products=self.known_products(ctx),
                                        known_suppliers=self.supplier_names(ctx))  # fmt: skip
        [check] = report.purchases
        if check.draft is None:
            raise ValidationError(" ".join(check.messages))
        draft = replace(check.draft, reference=rows[0].get("reference") or "", payment_method=payment_method or check.draft.payment_method)
        if draft.fingerprint() in self.purchase_fingerprints(ctx):
            raise PossibleDuplicate(tr("inventory.service.an_identical_purchase_is_already_saved"))  # fmt: skip
        report = replace(report, purchases=(replace(check, status=RecordStatus.READY, draft=draft, fingerprint=draft.fingerprint()),))
        result = self.import_purchases(ctx, report, source_name=source_name, confirmed=True)
        if on_credit:
            [purchase_id] = result.purchase_ids
            due = due_date or self.supplier_bills.suggested_due_date(ctx, draft.supplier_name, draft.purchase_date)
            try:
                self.supplier_bills.create_purchase_bill(ctx, supplier_name=draft.supplier_name,
                                                         bill_number=draft.reference or tr("inventory.service.pur", purchase_id=purchase_id),
                                                         bill_date=draft.purchase_date, due_date=due,
                                                         amount_paise=draft.total_paise, purchase_id=purchase_id, amounts=bill_amounts)  # fmt: skip
            except ForqenError:
                self._repo(ctx).delete_batch(result.batch_id)  # no purchase on credit without its bill
                raise
            self._repo(ctx).mark_on_credit(purchase_id)
            self._audit(ctx, "inventory.purchase_on_credit", f"Purchase from {draft.supplier_name} recorded on credit, due "
                        f"{due:%d %b %Y}; Finance holds the bill.")  # fmt: skip
        if record_expense:
            [purchase_id] = result.purchase_ids
            if bill_amounts is not None:  # what was paid is the bill's total, with its tax, not the stock's cost
                self._repo(ctx).set_bill_details(purchase_id, bill_total_paise=bill_amounts.total_paise, document_id=None)
            self.record_cash_expense(ctx, purchase_id)
        return result

    # ------------------------------------------------------------------ stock cost and how a purchase was paid

    @staticmethod
    def tax_claimable(ctx: BusinessContext) -> bool:
        return bool(ctx.business.gstin)

    def stock_cost_rule(self, ctx: BusinessContext) -> str:
        if self.tax_claimable(ctx):
            return tr("inventory.service.your_business_has_a_gstin_so")
        return tr("inventory.service.your_business_has_no_gstin_so")

    def _purchase(self, ctx: BusinessContext, purchase_id: int) -> Purchase:
        found = next((p for p in self._repo(ctx).purchases() if p.id == purchase_id), None)
        if found is None:
            raise NotFoundError(tr("inventory.service.purchase_not_found"))
        return found

    def record_cash_expense(self, ctx: BusinessContext, purchase_id: int) -> int:
        """A Finance expense for a purchase paid in cash, through the port. Never a second one."""
        ctx.require(Permission.INVENTORY_EDIT)
        p = self._purchase(ctx, purchase_id)
        if p.on_credit:
            raise ValidationError(tr("inventory.service.this_purchase_is_on_credit_its"))
        if p.payment_method != "cash":
            raise ValidationError(tr("inventory.service.only_a_purchase_paid_in_cash"))
        if p.txn_id is not None:
            raise ValidationError(tr("inventory.service.this_purchase_already_has_its_transaction"))
        txn = self.supplier_bills.record_purchase_expense(ctx, day=p.purchase_date, amount_paise=p.amount_paid_paise, supplier_name=p.supplier_name, reference=p.reference)
        self._repo(ctx).set_purchase_payment(purchase_id, txn, created=True)
        self._audit(ctx, "inventory.cash_expense", f"Recorded the cash paid for a purchase from {p.supplier_name or 'no supplier named'} in Finance.")
        return txn

    def cash_without_expense(self, ctx: BusinessContext) -> list[Purchase]:
        ctx.require(Permission.INVENTORY_VIEW)
        return [p for p in self._repo(ctx).purchases() if p.payment_method == "cash" and p.txn_id is None and not p.is_demo]

    def payment_suggestions(self, ctx: BusinessContext) -> list[tuple[Purchase, ExpenseLine]]:
        """Bank lines already in Finance that may be a purchase paid by bank: the same amount, within the window. Never linked by itself."""
        ctx.require(Permission.INVENTORY_VIEW)
        repo = self._repo(ctx)
        taken, rejected = repo.linked_payment_transactions(), repo.dismissed_payments()
        out = []
        for p in repo.purchases():
            if p.payment_method == "bank" and p.txn_id is None and not p.on_credit:
                out += [(p, t) for t in self.supplier_bills.payment_candidates(ctx, p.purchase_date - timedelta(days=PAYMENT_DAYS_BEFORE), p.purchase_date + timedelta(days=PAYMENT_DAYS_AFTER))
                        if t.amount_paise == p.amount_paid_paise and t.id not in taken and (p.id, t.id) not in rejected]  # fmt: skip
        return out

    def link_payment(self, ctx: BusinessContext, purchase_id: int, transaction_id: int) -> None:
        ctx.require(Permission.INVENTORY_EDIT)
        p, repo = self._purchase(ctx, purchase_id), self._repo(ctx)
        if p.txn_id is not None or p.on_credit:
            raise ValidationError(tr("inventory.service.this_purchase_already_has_its_payment"))
        if transaction_id in repo.linked_payment_transactions():
            raise ValidationError(tr("inventory.service.that_transaction_already_pays_another_purcha"))
        found = next((t for t in self.supplier_bills.payment_candidates(ctx, date.min, self.today()) if t.id == transaction_id), None)
        if found is None:
            raise NotFoundError(tr("inventory.service.that_transaction_was_not_found_or"))
        if found.amount_paise != p.amount_paid_paise:
            raise ValidationError(tr("inventory.service.that_transaction_s_amount_is_not"))
        repo.set_purchase_payment(purchase_id, transaction_id, created=False)
        self._audit(ctx, "inventory.payment_linked", f"Linked a Finance transaction to a purchase from {p.supplier_name or 'no supplier named'}.")

    def reject_payment(self, ctx: BusinessContext, purchase_id: int, transaction_id: int) -> None:
        ctx.require(Permission.INVENTORY_EDIT)
        self._purchase(ctx, purchase_id)
        self._repo(ctx).dismiss_payment(purchase_id, transaction_id)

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
            raise ValidationError(tr("inventory.service.enter_at_least_one_counted_quantity"))
        when = count_date or self.today()
        if when > self.today():
            raise ValidationError(tr("inventory.service.a_count_cannot_be_dated_in"))
        self._refuse_over_demo(ctx)
        products = {p.id: p for p in ctx.repository(ProductRepository).list()}
        rows = []
        for entry in entries:
            product = products.get(entry.product_id)
            if product is None:
                raise NotFoundError(tr("inventory.service.product_not_found"))
            if not product.tracks_stock:
                raise ValidationError(tr("inventory.service.does_not_track_stock_turn_on", name=product.name))
            if any(r.product is product for r in rows):
                raise ValidationError(tr("inventory.service.is_entered_twice_enter_each_product", name=product.name))
            rows.append(_NewCount(product.name, product, product.unit, parse_quantity(entry.counted, allow_zero=True,
                                                                                      label=tr("inventory.service.counted_quantity")), when))  # fmt: skip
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
            raise ValidationError(tr("inventory.service.there_are_no_counts_to_import"))
        if report.new_products and not confirmed:
            raise ValidationError(tr("inventory.service.review_the_new_products_then_confirm"))
        self._refuse_over_demo(ctx)
        repo = ctx.repository(ProductRepository)
        rows = []
        for check in ready:
            d = check.draft
            rows.append(_NewCount(d.product_name, repo.find(d.product_name), d.unit, d.counted_quantity, d.count_date, check.fingerprint))
        if max(r.when for r in rows) > self.today():
            raise ValidationError(tr("inventory.service.a_count_cannot_be_dated_in"))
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
            raise NotFoundError(tr("inventory.service.product_not_found"))
        if not product.tracks_stock:
            raise ValidationError(tr("inventory.service.does_not_track_stock_so_it", name=product.name))
        if clean.adjustment_date > self.today():
            raise ValidationError(tr("inventory.service.an_adjustment_cannot_be_dated_in"))
        self._refuse_over_demo(ctx)
        adjustment_id = self._repo(ctx).insert_adjustment(clean, user_id=ctx.principal.user.id, user_name=ctx.principal.user.display_name)
        self._audit(ctx, "inventory.adjusted", f"Adjusted {product.name} by {clean.quantity_change:+} {product.unit.label} on "
                    f"{clean.adjustment_date:%d %b %Y}: {clean.reason.label}" + (f" ({clean.note})" if clean.note else "") + ".")  # fmt: skip
        return adjustment_id

    def write_off_excess(self, ctx: BusinessContext, product_id: int, quantity: Decimal | str) -> tuple[Decimal, Decimal] | None:
        """(the quantity entered, total expected stock) when the quantity is more than the product's expected stock, else None."""
        ctx.require(Permission.INVENTORY_VIEW)
        amount = parse_quantity(quantity, label=tr("inventory.service.quantity_to_write_off"))
        batches = self.product_batches(ctx, product_id)
        expected = (batches.expected if batches is not None else None) or Decimal(0)
        return (amount, expected) if amount > expected else None

    def write_off_expired(self, ctx: BusinessContext, product_id: int, batch_ref: str, quantity: Decimal | str, *, when: date | None = None,
                          over_expected_confirmed: bool = False) -> int:  # fmt: skip
        """Take a quantity the owner confirmed out of stock as expired: a stock adjustment with reason "expired", through the
        adjustment rules and activity log. It comes from the named batch first. More than the product's total expected stock
        needs `over_expected_confirmed`: the owner has seen both quantities."""
        ctx.require(Permission.INVENTORY_EDIT)
        amount = parse_quantity(quantity, label=tr("inventory.service.quantity_to_write_off"))
        if not over_expected_confirmed and (excess := self.write_off_excess(ctx, product_id, amount)):
            raise ValidationError(tr("inventory.service.is_more_than_the_total_expected", normalize=format(excess[0].normalize(), 'f'), normalize2=format(excess[1].normalize(), 'f')))  # fmt: skip
        note = tr("inventory.service.batch", batch_ref=batch_ref) if batch_ref else tr("inventory.service.no_batch_recorded")
        return self.adjust(ctx, AdjustmentDraft(product_id, when or self.today(), -amount, AdjustmentReason.EXPIRED, note, batch_ref))

    def record_batch_count(self, ctx: BusinessContext, product_id: int, counts: Sequence[tuple[str, Decimal | str]], count_date: date | None = None) -> None:
        """Counts of individual batches. Each replaces the estimate for that batch from that date; expected stock is
        unchanged, and any difference between the two is shown. Every count is kept."""
        ctx.require(Permission.INVENTORY_EDIT)
        when = count_date or self.today()
        if when > self.today():
            raise ValidationError(tr("inventory.service.a_count_cannot_be_dated_in"))
        self._refuse_over_demo(ctx)
        product = ctx.repository(ProductRepository).get(product_id)
        if product is None:
            raise NotFoundError(tr("inventory.service.product_not_found"))
        if not product.tracks_expiry:
            raise ValidationError(tr("inventory.service.does_not_track_expiry_so_it", name=product.name))
        clean = [(" ".join(ref.split()), parse_quantity(q, allow_zero=True, label=tr("inventory.service.counted_quantity"))) for ref, q in counts]
        if not clean or any(not ref for ref, _ in clean):
            raise ValidationError(tr("inventory.service.enter_a_batch_reference_and_a"))
        self._repo(ctx).insert_batch_counts(product_id, clean, when, user_id=ctx.principal.user.id, user_name=ctx.principal.user.display_name)
        self._audit(ctx, "inventory.batch_counted", f"Counted {product.name} by batch on {when:%d %b %Y}: "
                    + ", ".join(f"{ref} {q}" for ref, q in clean) + ".")  # fmt: skip

    def update_expiry_settings(self, ctx: BusinessContext, product_id: int, tracks_expiry: bool, window_days: int | None) -> None:
        """Turn expiry tracking on or off for a product. `window_days`: "expiring soon" for it (None: the default, 30)."""
        ctx.require(Permission.INVENTORY_EDIT)
        repo = ctx.repository(ProductRepository)
        product = repo.get(product_id)
        if product is None:
            raise NotFoundError(tr("inventory.service.product_not_found"))
        if window_days is not None and not 1 <= window_days <= 365:
            raise ValidationError(tr("inventory.service.the_expiry_window_must_be_between"))
        repo.set_expiry_settings(product_id, tracks_expiry, window_days)
        self._audit(ctx, "product.expiry_settings", f"{product.name}: {'tracks expiry' if tracks_expiry else 'does not track expiry'}"
                    + (f", expiring soon within {window_days} days." if tracks_expiry and window_days else "."))  # fmt: skip

    def update_price_alert_settings(self, ctx: BusinessContext, product_id: int, *, compare: str | None, threshold: int | None, muted: bool) -> None:
        """A product's supplier price alert: what to compare with (None: the default), its threshold (None: the rule's) and mute."""
        ctx.require(Permission.INVENTORY_EDIT)
        repo = ctx.repository(ProductRepository)
        product = repo.get(product_id)
        if product is None:
            raise NotFoundError(tr("inventory.service.product_not_found"))
        if compare is not None and compare not in prices.COMPARE_LABELS:
            raise ValidationError(tr("inventory.service.compare_with_the_last_purchase_or"))
        if threshold is not None and not 1 <= threshold <= 100:
            raise ValidationError(tr("inventory.service.the_price_alert_threshold_must_be"))
        repo.set_price_alert_settings(product_id, compare, threshold, muted)
        self._audit(ctx, "product.price_alert_settings", f"{product.name}: price alerts {'muted' if muted else 'on'}, compared with "
                    f"{prices.COMPARE_LABELS[compare or prices.default_compare(product.tracks_expiry)]}"
                    f"{' (the default)' if compare is None else ''}, threshold {f'{threshold}%' if threshold else 'from the alert rule'}.")  # fmt: skip

    def update_stock_settings(self, ctx: BusinessContext, product_id: int, kind: ProductKind, tracks_stock: bool,
                              reorder_level: Decimal | None) -> None:  # fmt: skip
        ctx.require(Permission.INVENTORY_EDIT)
        repo = ctx.repository(ProductRepository)
        product = repo.get(product_id)
        if product is None:
            raise NotFoundError(tr("inventory.service.product_not_found"))
        errors = stock_settings_errors(ProductKind(kind), tracks_stock, reorder_level)
        if errors:
            raise ValidationError(" ".join(errors))
        repo.set_stock_settings(product_id, ProductKind(kind), tracks_stock, reorder_level)
        level = "no reorder level" if reorder_level is None else tr("inventory.service.reorder_level", reorder_level=reorder_level, label=product.unit.label)
        self._audit(ctx, "product.stock_settings", f"{product.name}: {ProductKind(kind).label}, "
                    f"{'tracks stock' if tracks_stock else 'does not track stock'}, {level}.")  # fmt: skip

    def insert_demo(self, ctx: BusinessContext, purchases: Sequence[PlannedPurchase], counts: Sequence[tuple[str, date, Decimal]],
                    adjustments: Sequence[tuple[str, AdjustmentDraft]]) -> int:  # fmt: skip
        """Used by the demo data loader only (labelled DEMO DATA). Products must already exist with their stock
        settings. Counts are recorded in date order with the expected stock and variance at the time of each."""
        ctx.require(Permission.INVENTORY_EDIT)
        repo = self._repo(ctx)
        if not repo.data_state().is_empty:
            raise ValidationError(tr("inventory.service.demo_inventory_can_only_be_loaded"))
        products = ctx.repository(ProductRepository)
        if purchases:
            repo.insert_purchases(purchases, source_name="DEMO DATA (synthetic)", rows_in_file=len(purchases),
                                  user_id=ctx.principal.user.id, is_demo=True, create_missing=True)  # fmt: skip
        for name, draft in adjustments:
            product = products.find(name)
            if product is None:
                raise NotFoundError(tr("inventory.service.demo_product_is_missing", name=name))
            repo.insert_adjustment(replace(draft, product_id=product.id).validated(), user_id=None, user_name=tr("inventory.service.demo_data"), is_demo=True)
        rows = [_NewCount(name, products.find(name), Unit.PIECE, quantity, when) for name, when, quantity in counts]
        if any(r.product is None for r in rows):
            raise NotFoundError(tr("inventory.service.a_demo_product_for_a_stock"))
        if rows:
            repo.insert_counts(self._plan_counts(ctx, rows), source=CountSource.DEMO, user_id=None, user_name=tr("inventory.service.demo_data"),
                               source_name="DEMO DATA (synthetic)", rows_in_file=len(rows), is_demo=True)  # fmt: skip
        total = len(purchases) + len(counts) + len(adjustments)
        self._audit(ctx, "inventory.demo_loaded", f"Loaded DEMO DATA: {len(purchases)} purchases, {len(counts)} stock counts and "
                                                  f"{len(adjustments)} adjustments.")  # fmt: skip
        return total

    def delete_import(self, ctx: BusinessContext, batch_id: int) -> int:
        ctx.require(Permission.INVENTORY_EDIT)
        for txn in self._repo(ctx).created_payment_transactions(batch_id):  # the expense it created goes with it: nothing is left counted
            self.supplier_bills.remove_expense(ctx, txn)
        kind, removed = self._repo(ctx).delete_batch(batch_id)
        self._audit(ctx, "inventory.import_deleted", f"Deleted an inventory import ({removed} {kind}).")
        return removed


__all__ = ["CountEntry", "InventoryOverview", "InventoryService", "ProductDetail"]
