"""Import from Tally: read the file, show what it would become, and save only when the owner confirms. Runs entirely here: nothing goes to an AI provider.

The dry run and the import carry out one plan (plan.py). Each voucher is saved with Tally's identifier as it goes, so a file imported again creates
nothing, an interrupted import can simply be repeated, and a later export adds only what is new.
"""

from __future__ import annotations

from forqen.i18n import lt, tr


import hashlib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from forqen.data.parties import CustomerRepository, ProductRepository, SupplierRepository
from forqen.data.usage import references
from forqen.errors import ForqenError, NotFoundError, ValidationError
from forqen.models.gst import normalise_gstin
from forqen.models.identity import Permission
from forqen.models.money import round_half_up
from forqen.models.parties import ProductDraft, ProductKind, Unit, name_key
from forqen.services.auth import BusinessContext
from forqen.services.order_entry import NoOrderEntry, OrderEntry
from forqen.services.stock_import import NoStockImport, StockImport, StockLine

from ..documents.models import DocumentType
from ..documents.repository import DocumentMeta, DocumentRepository
from ..documents.storage import DocumentStore
from ..models import TransactionSource, normalise_key
from ..service import DEMO_BLOCK_MESSAGE, FinanceService
from .parser import TallyFile, parse_tally
from .plan import Base, Due, Existing, JournalChoice, LedgerMap, Plan, Status, TallyPlan, build_plan, ledger_maps
from .repository import IMPORTED, RECORD_TABLES, RecordRef, SeenVoucher, TallyImport, TallyRepository

SOURCE = "tally"
_INSIDE_A_RECORD = {"sales_order_lines", "inventory_purchase_lines", "finance_link_dismissals", "inventory_purchase_dismissed"}  # lines go with their record; a refused suggestion means nothing without it
_TABLE_WORDS = {"finance_invoice_payments": lt("finance.tally.service.payment_on_the_invoice"), "finance_bill_payments": lt("finance.tally.service.payment_on_the_bill"), "finance_transactions": "transaction", "finance_followups": lt("finance.tally.service.follow_up"),
                "finance_billing_docs": lt("finance.tally.service.invoice_made_in_forqen"), "inventory_purchases": "purchase", "sales_orders": "order", "finance_bills": "bill", "finance_invoices": "invoice"}  # fmt: skip


@dataclass(frozen=True)
class TallyUpload:
    file_name: str
    sha256: str
    data: bytes
    file: TallyFile


@dataclass(frozen=True)
class TallyResult:
    created: int
    already: int
    not_created: int
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReconRow:
    base: str
    month: str
    vouchers: int
    tally_paise: int
    forqen_paise: int
    why: str = ""

    @property
    def difference_paise(self) -> int:
        return self.tally_paise - self.forqen_paise


@dataclass
class _Run:
    upload: TallyUpload
    user_id: str
    import_id: int
    invoice_ids: dict[str, int] = field(default_factory=dict)
    bill_ids: dict[str, int] = field(default_factory=dict)
    batch_id: int | None = None
    transactions: int = 0
    warnings: list[str] = field(default_factory=list)


class TallyImportService:
    def __init__(self, finance: FinanceService, store: DocumentStore) -> None:
        self._finance = finance
        self._store = store
        self.stock: StockImport = NoStockImport()
        self.orders: OrderEntry = NoOrderEntry()

    @staticmethod
    def _repo(ctx: BusinessContext) -> TallyRepository:
        return ctx.repository(TallyRepository)

    def _writable(self, ctx: BusinessContext) -> None:
        ctx.require(Permission.FINANCE_EDIT)
        if ctx.business.is_sample:
            raise ValidationError(tr("finance.tally.service.this_is_a_sample_business_so"))
        if self._finance._repo(ctx).data_state().has_demo:
            raise ValidationError(DEMO_BLOCK_MESSAGE)

    # ------------------------------------------------------------------ the dry run

    def read_file(self, ctx: BusinessContext, file_name: str, data: bytes) -> TallyUpload:
        """Reads the file only. Nothing is saved, not even the file."""
        self._writable(ctx)
        return TallyUpload(file_name, hashlib.sha256(data).hexdigest(), data, parse_tally(data))

    def ledgers(self, ctx: BusinessContext, upload: TallyUpload) -> dict[str, LedgerMap]:
        ctx.require(Permission.FINANCE_EDIT)
        return ledger_maps(upload.file, self._repo(ctx).mappings())

    def _existing(self, ctx: BusinessContext) -> Existing:
        repo, fin = self._repo(ctx), self._finance
        out = Existing(vouchers=repo.voucher_state())
        invoices = {}
        for view in fin.invoices(ctx):
            inv = view.invoice
            invoices[inv.id] = Due(inv.id, inv.amount_paise - inv.paid_paise)
            out.invoices[normalise_key(inv.invoice_number)] = invoices[inv.id]
            out.invoice_numbers.add(normalise_key(inv.invoice_number))
        bills = {}
        for view in fin.bills(ctx):
            bills[view.bill.id] = Due(view.bill.id, view.outstanding_paise)
            out.bills[normalise_key(view.bill.bill_number)] = bills[view.bill.id]
        for key, record in repo.reference_names("invoice").items():
            if record in invoices:
                out.invoices[key] = invoices[record]
        for key, record in repo.reference_names("bill").items():
            if record in bills:
                out.bills[key] = bills[record]
        out.bill_keys = fin._repo(ctx).bill_keys()
        return out

    def plan(self, ctx: BusinessContext, upload: TallyUpload, ledgers: dict[str, LedgerMap], journal_choices: dict[str, JournalChoice] | None = None) -> TallyPlan:
        """What the import would do, with these mappings and journal choices. Writes nothing."""
        ctx.require(Permission.FINANCE_EDIT)
        return build_plan(upload.file, ledgers, self._existing(ctx), self._finance.today(), journal_choices,
                          known_customers={name_key(c.name) for c in ctx.repository(CustomerRepository).list()},
                          known_suppliers={name_key(s.name) for s in ctx.repository(SupplierRepository).list()},
                          known_products={p.name for p in ctx.repository(ProductRepository).list()})  # fmt: skip

    # ------------------------------------------------------------------ the import

    def confirm(self, ctx: BusinessContext, upload: TallyUpload, ledgers: dict[str, LedgerMap], journal_choices: dict[str, JournalChoice] | None = None,
                on_progress: Callable[[int, int], None] | None = None) -> TallyResult:  # fmt: skip
        """The owner has seen the dry run. Carries out exactly that plan, worked out again here so it reflects what is saved now. With nothing new in the file, nothing is written and no history is added.
        `on_progress(done, total)` is called as vouchers are saved."""
        self._writable(ctx)
        plan = self.plan(ctx, upload, ledgers, journal_choices)
        already = sum(p.status is Status.ALREADY for p in plan.plans)
        if not plan.has_work:  # no history entry, but the reconciliation still learns what this file says
            for p in plan.plans:
                if p.status is Status.CHANGED:
                    self._repo(ctx).note_change(p.voucher.key, p.amount_paise, p.reason)
                elif p.status not in (Status.ALREADY, Status.CANCELLED) and p.voucher.day is not None:
                    self._repo(ctx).save_voucher(SeenVoucher(p.voucher.key, _base_name(p), p.voucher.number, p.voucher.day, p.amount_paise, p.status.value, p.reason, upload.sha256))
            return TallyResult(0, already, sum(p.status not in (Status.ALREADY, Status.CANCELLED) for p in plan.plans))
        repo = self._repo(ctx)
        user_id = ctx.principal.user.id
        repo.save_mappings((m.name, m.role, m.category) for m in ledgers.values())
        import_id = repo.open_import(upload.file_name, upload.sha256, user_id=user_id)
        self._masters(ctx, upload.file, plan, import_id)
        existing = self._existing(ctx)
        run = _Run(upload, user_id, import_id, {k: d.id for k, d in existing.invoices.items() if d.id is not None}, {k: d.id for k, d in existing.bills.items() if d.id is not None})
        created = 0
        total = len(plan.plans)
        for done, p in enumerate(plan.plans, 1):
            if on_progress:
                on_progress(done, total)
            if p.status is Status.CREATE:
                try:
                    self._save_voucher(ctx, p, run)
                except ForqenError as exc:  # one voucher that cannot be saved is reported and stays out; the rest go in
                    self._note(ctx, run, p, Status.SKIPPED.value, exc.user_message)
                    run.warnings.append(f"{p.voucher.type_name} {p.voucher.number}: {exc.user_message}")
                else:
                    created += 1
            elif p.status is Status.CHANGED:
                repo.note_change(p.voucher.key, p.amount_paise, p.reason)
            elif p.status not in (Status.ALREADY, Status.CANCELLED) and p.voucher.day is not None:
                self._note(ctx, run, p, p.status.value, p.reason)
        if run.batch_id is not None:
            repo.close_batch(run.batch_id, run.transactions)
        not_created = sum(p.status not in (Status.CREATE, Status.ALREADY, Status.CANCELLED) for p in plan.plans) + sum(": " in w and "left unlinked" not in w and "is saved" not in w for w in run.warnings)
        document_id = self._keep_file(ctx, upload)
        repo.close_import(import_id, document_id=document_id, batch_id=run.batch_id, created=created, already=already, not_created=not_created)
        ctx.audit_log().record("finance.tally_import", user_id=user_id, details=f"Imported from Tally: {created} new vouchers, {already} already imported, {not_created} not imported.")
        return TallyResult(created, already, not_created, tuple(run.warnings))

    def _keep_file(self, ctx: BusinessContext, upload: TallyUpload) -> int:
        path = self._store.save(ctx.business.id, upload.sha256, ".xml", upload.data)
        meta = DocumentMeta(upload.file_name, upload.sha256, len(upload.data), path, DocumentType.TALLY_EXPORT, None, None, None, None, None, "", {"method": "tally"})
        return ctx.repository(DocumentRepository).save_reference_document(meta, user_id=ctx.principal.user.id)

    def _masters(self, ctx: BusinessContext, file: TallyFile, plan: TallyPlan, import_id: int) -> None:
        """Customers and suppliers from the ledgers, and products from the stock items, matched by exact name."""
        customers, suppliers, products = ctx.repository(CustomerRepository), ctx.repository(SupplierRepository), ctx.repository(ProductRepository)
        with self._finance._repo(ctx)._db.transaction() as conn:
            new_customers, repo = [], self._repo(ctx)
            for name in plan.new_customers:
                customer_id, created = customers.find_or_create(name, conn)
                if created:
                    repo.note_master(conn, import_id, "customer", customer_id, name)
                    master = file.ledgers.get(name)
                    if master and (master.gstin or master.state):
                        new_customers.append((customer_id, master))
            for name in plan.new_suppliers:
                supplier_id, created = suppliers.find_or_create(name, conn)
                if created:
                    repo.note_master(conn, import_id, "supplier", supplier_id, name)
            known = {p.name for p in products.list()}
            for name in plan.new_products:
                if name not in known:
                    item = file.stock_items.get(name)
                    unit = Unit.parse(item.unit if item else "") or Unit.PIECE
                    product_id = products.create(ProductDraft(name, unit, kind=ProductKind.STOCK, tracks_stock=True, hsn=item.hsn if item else ""), conn=conn)
                    repo.note_master(conn, import_id, "product", product_id, name)
            for name, item in file.stock_items.items():
                if item.hsn and name in known:
                    products.fill_hsn(name, item.hsn, conn)
        for customer_id, master in new_customers:
            customers.set_billing(customer_id, address="", state=master.state, gstin=_gstin(master.gstin))

    def _note(self, ctx: BusinessContext, run: _Run, p: Plan, status: str, reason: str) -> None:
        self._repo(ctx).save_voucher(SeenVoucher(p.voucher.key, _base_name(p), p.voucher.number, p.voucher.day, p.amount_paise, status, reason, run.upload.sha256, import_id=run.import_id))

    def _save_voucher(self, ctx: BusinessContext, p: Plan, run: _Run) -> None:
        v, repo, fin = p.voucher, self._repo(ctx), self._finance._repo(ctx)
        records: list[RecordRef] = []
        lines = [(i.name, "" if i.quantity is None else format(i.quantity, "f"), i.unit, i.rate_paise, i.amount_paise) for i in p.items]
        if p.txns and run.batch_id is None:
            run.batch_id = repo.open_batch(f"Tally: {run.upload.file_name}"[:200], run.upload.sha256, len(run.upload.file.vouchers), run.user_id)
        order_id = self._order(ctx, p, run) if p.invoice and p.items else None
        purchase_id = self._purchase(ctx, p, run) if p.bill and p.items else None
        if order_id is not None:
            records.append(RecordRef("order", order_id, p.amount_paise, False))
        if purchase_id is not None:
            records.append(RecordRef("purchase", purchase_id, p.amount_paise, False))
        if p.bill:
            bill_id = fin.insert_bills([p.bill], user_id=run.user_id, source=SOURCE, purchase_id=purchase_id, opening=p.opening)[0]
            records.append(RecordRef("bill", bill_id, p.amount_paise))
            run.bill_ids.update({normalise_key(name): bill_id for name in p.ref_names})
        bill_links = []
        with fin._db.transaction() as conn:
            if p.invoice:
                invoice_id = fin.insert_invoice(conn, p.invoice, order_id=order_id, opening=p.opening)
                records.append(RecordRef("invoice", invoice_id, p.amount_paise))
                run.invoice_ids.update({normalise_key(name): invoice_id for name in p.ref_names})
            for n, t in enumerate(p.txns, 1):
                target = run.invoice_ids.get(normalise_key(t.link_ref)) if t.link == "invoice" else None
                txn_id = fin._insert_transaction(conn, t.draft, fingerprint=f"tally:{v.key}:{n}", source=TransactionSource.TALLY, is_demo=False, batch_id=run.batch_id, invoice_id=target,
                                                 source_ref=v.key, original_description=v.narration)  # fmt: skip
                run.transactions += 1
                records.append(RecordRef("transaction", txn_id, t.draft.amount_paise, not p.paid_in))
                if target is not None:
                    payment = fin._insert_payment(conn, target, t.draft.date, t.draft.amount_paise, tr("finance.tally.service.from_tally", value=p.base.value, number=v.number)[:200], txn_id)
                    records.append(RecordRef("invoice_payment", payment, t.draft.amount_paise, False))
                elif t.link == "bill":
                    bill_links.append((t, txn_id))
                if t.note:
                    run.warnings.append(f"{p.base.value} {v.number}: {t.note}")
            if p.base is Base.CREDIT_NOTE:
                payment = fin._insert_payment(conn, run.invoice_ids[normalise_key(p.note_ref)], v.day, p.amount_paise, tr("finance.tally.service.credit_note_from_tally", number=v.number)[:200], None)
                records.append(RecordRef("invoice_payment", payment, p.amount_paise))
        for t, txn_id in bill_links:
            payment = fin.add_bill_payment(run.bill_ids[normalise_key(t.link_ref)], amount_paise=t.draft.amount_paise, payment_date=t.draft.date, note=f"From Tally {p.base.value} {v.number}"[:200],
                                           transaction_id=txn_id, user_id=run.user_id)  # fmt: skip
            records.append(RecordRef("bill_payment", payment, t.draft.amount_paise, False))
        if p.base is Base.DEBIT_NOTE:
            payment = fin.add_bill_payment(run.bill_ids[normalise_key(p.note_ref)], amount_paise=p.amount_paise, payment_date=v.day, note=f"Debit note {v.number} from Tally"[:200], transaction_id=None,
                                           user_id=run.user_id)  # fmt: skip
            records.append(RecordRef("bill_payment", payment, p.amount_paise))
        if purchase_id is not None and p.paid_in:
            self.stock.settle(ctx, purchase_id, next(r.record_id for r in records if r.kind == "transaction"))
        repo.save_voucher(SeenVoucher(v.key, _base_name(p), v.number, v.day, p.amount_paise, IMPORTED, "", run.upload.sha256, p.ref_names, p.tax, run.import_id), records, lines)

    def _order(self, ctx: BusinessContext, p: Plan, run: _Run) -> int | None:
        rows = [(i.name, i.quantity, i.rate_paise or _unit_price(i.amount_paise, i.quantity)) for i in p.items if i.name and i.quantity]
        if not rows:
            return None
        try:
            return self.orders.create_order(ctx, customer=p.party, order_date=p.voucher.day, reference=p.voucher.number, lines=rows)
        except ForqenError as exc:
            run.warnings.append(tr("finance.tally.service.sales_the_invoice_is_saved_but", number=p.voucher.number, user_message=exc.user_message))
            return None

    def _purchase(self, ctx: BusinessContext, p: Plan, run: _Run) -> int | None:
        lines = [StockLine(i.name, i.quantity, i.amount_paise) for i in p.items if i.name and i.quantity]
        if not lines:
            return None
        taxes = sum(p.tax[1:4]) if p.tax else 0
        try:
            return self.stock.record_purchase(ctx, day=p.voucher.day, supplier=p.party, reference=p.bill.bill_number, lines=lines, tax_paise=taxes, paid_in=p.paid_in)
        except ForqenError as exc:
            run.warnings.append(tr("finance.tally.service.purchase_the_bill_is_saved_but", number=p.voucher.number, user_message=exc.user_message))
            return None

    # ------------------------------------------------------------------ undoing an import

    def undo_blockers(self, ctx: BusinessContext, import_id: int) -> list[str]:
        """Why this import cannot be undone: each record it created that was later linked, paid, edited or used by something else. Empty when it can."""
        ctx.require(Permission.FINANCE_EDIT)
        repo = self._repo(ctx)
        if repo.import_row(import_id) is None:
            raise NotFoundError(tr("finance.tally.service.that_import_no_longer_exists"))
        records = repo.records_of(import_id)
        own: dict[str, set[int]] = defaultdict(set)
        for r in records:
            own[RECORD_TABLES[r.kind]].add(r.record_id)
        blockers = []
        with self._finance._repo(ctx)._db.transaction() as conn:
            for r in records:
                who = f"{r.base} {r.number}".strip()
                if not repo.still_as_imported(conn, r):
                    blockers.append(tr("finance.tally.service.its_was_edited_or_removed_after", who=who, value=r.kind.replace('_', ' ')))
                for table, ids in references(conn, RECORD_TABLES[r.kind], r.record_id).items():
                    if table in _INSIDE_A_RECORD:
                        continue
                    others = [i for i in ids if i not in own[table]]
                    if others:
                        blockers.append(tr("finance.tally.service.its_is_used_by", who=who, value=r.kind.replace('_', ' '), others=len(others), table=_TABLE_WORDS.get(table, table.replace('_', ' '))))
        return list(dict.fromkeys(blockers))

    def undo(self, ctx: BusinessContext, import_id: int) -> int:
        """Removes everything this import created, through each module's own repository, all together or not at all. Raises UndoBlocked, listing why, if anything else depends on it."""
        self._writable(ctx)
        blockers = self.undo_blockers(ctx, import_id)
        if blockers:
            raise UndoBlocked(blockers)
        repo, fin = self._repo(ctx), self._finance._repo(ctx)
        row = repo.import_row(import_id)
        records = repo.records_of(import_id)
        by_kind = defaultdict(list)
        for r in records:
            by_kind[r.kind].append(r.record_id)
        masters = repo.masters_of(import_id)
        tables = {"customer": ("customers", CustomerRepository), "supplier": ("suppliers", SupplierRepository), "product": ("products", ProductRepository)}
        with fin._db.atomic() as conn:
            for payment in by_kind["invoice_payment"]:
                fin.delete_payment(payment)
            for payment in by_kind["bill_payment"]:
                fin.delete_bill_payment(payment)
            if row["batch_id"] is not None:
                fin.delete_batch(row["batch_id"])
            for bill in by_kind["bill"]:
                fin.delete_bill(bill)
            for invoice in by_kind["invoice"]:
                fin.delete_invoice(invoice)
            for order in by_kind["order"]:
                self.orders.remove_order(ctx, order)
            for purchase in by_kind["purchase"]:
                self.stock.remove_purchase(ctx, purchase)
            used = []
            for kind, record_id, name in masters:
                table, repository = tables[kind]
                if references(conn, table, record_id):
                    used.append(tr("finance.tally.service.is_used_by_other_records", title=kind.title(), name=name))
                else:
                    ctx.repository(repository).delete(record_id, conn)
            if used:
                raise UndoBlocked(used)  # rolls everything back
            keep_file = repo.forget_import(import_id)
            if not keep_file:
                ctx.repository(DocumentRepository).delete_reference_document(row["sha256"])
        if not keep_file:
            self._store.remove(ctx.business.id, row["sha256"], ".xml")
        ctx.audit_log().record("finance.tally_import_undone", user_id=ctx.principal.user.id, details=f"Undid a Tally import: {len(records)} records and {len(masters)} customers, suppliers or products removed.")
        return len(records)

    # ------------------------------------------------------------------ the reconciliation

    def reconciliation(self, ctx: BusinessContext) -> list[ReconRow]:
        """Per voucher type and month: what the files held next to what ForQen holds now. Differences are shown with their reasons, never hidden."""
        ctx.require(Permission.FINANCE_EDIT)
        groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for row in self._repo(ctx).reconciliation_rows():
            groups[(row["base"], row["month"])].append(row)
        order = {b.value: i for i, b in enumerate(Base)}
        out = []
        for (base, month), rows in sorted(groups.items(), key=lambda kv: (kv[0][1], order.get(kv[0][0], 99), kv[0][0])):
            reasons: dict[str, int] = defaultdict(int)
            for r in rows:
                if r["status"] != IMPORTED:
                    reasons[r["status"]] += 1
                elif r["forqen"] != r["tally"]:
                    reasons["changed since it was imported"] += 1
            why = "; ".join(f"{n} {status}" for status, n in reasons.items())
            out.append(ReconRow(base, month, len(rows), sum(r["tally"] for r in rows), sum(r["forqen"] for r in rows), why))
        return out

    def imports(self, ctx: BusinessContext) -> list[TallyImport]:
        ctx.require(Permission.FINANCE_EDIT)
        return self._repo(ctx).imports()

    def opening_invoices(self, ctx: BusinessContext) -> set[int]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).invoice_is_opening()

    def invoice_tax(self, ctx: BusinessContext) -> dict[int, tuple[int, int, int, int]]:
        ctx.require(Permission.FINANCE_VIEW)
        return self._repo(ctx).invoice_tax()


class UndoBlocked(ValidationError):
    """An import cannot be undone, and why, each reason on its own."""

    def __init__(self, blockers: list[str]) -> None:
        super().__init__(tr("finance.tally.service.this_import_cannot_be_undone_yet") + " ".join(blockers))
        self.blockers = tuple(blockers)


def _gstin(text: str) -> str:
    try:
        return normalise_gstin(text)
    except ValidationError:
        return ""


def _base_name(p: Plan) -> str:
    return p.base.value if p.base else (p.voucher.type_name or "(no type)")


def _unit_price(amount_paise: int, quantity: Decimal) -> int:
    return int(round_half_up(Decimal(amount_paise) / quantity))


__all__ = ["ReconRow", "TallyImportService", "TallyResult", "TallyUpload", "UndoBlocked"]
