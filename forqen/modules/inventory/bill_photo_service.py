"""Add from photo: read a supplier bill with the AI provider, review it, save it through the existing purchase rules.

Nothing extracted is saved without the review step, and an image is never sent while AI is off for the business. If AI is off or
unavailable the service says so and the owner enters the bill by hand: there is no silent fallback. The image goes to the business's
documents only when the purchase is saved. The activity recorded is counts only, never a value from the bill.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

from forqen.ai.providers import AIProvider
from forqen.data.parties import ProductRepository, SupplierRepository
from forqen.errors import AIProviderError, ForqenError, ValidationError
from forqen.models.identity import Permission
from forqen.models.money import format_inr
from forqen.models.parties import name_key
from forqen.services.auth import BusinessContext
from forqen.services.document_archive import DocumentArchive, NoDocumentArchive
from forqen.services.importing.uploads import clean_bill_image, validate_bill_upload
from forqen.services.supplier_bills import BillAmounts

from .bill_photo import READ_PROMPT, READ_SYSTEM, BillFields, BillIssue, check_bill, count_edits, count_fields, parse_extraction, stock_line_totals, with_products
from .repository import InventoryRepository
from .service import InventoryService

log = logging.getLogger(__name__)

SEND_NOTICE = "This photo will be sent to our AI provider to read the bill. Customer and supplier names on the bill will be visible to it."
FREE_TIER_NOTICE = "Don't use real bills yet; this version is for trying with sample bills."
AI_OFF = "AI is turned off for this business, so a photo cannot be read. Enter the bill by hand, or turn AI on in Settings."
SOURCE = "Added from photo"


@dataclass(frozen=True)
class PhotoStatus:
    available: bool
    reason: str = ""  # why not, when not available
    notices: tuple[str, ...] = ()  # shown before each upload


@dataclass(frozen=True)
class BillPhoto:
    """A bill the AI has read, waiting for the owner's review. Nothing of it is saved yet."""

    file_name: str
    extension: str
    mime: str
    data: bytes
    sha256: str
    fields: BillFields
    model: str = ""


@dataclass(frozen=True)
class BillReview:
    issues: tuple[BillIssue, ...]
    supplier_is_new: bool
    new_products: tuple[str, ...]
    duplicate: str  # why this looks like a bill already recorded; "" when it does not


class BillPhotoService:
    def __init__(self, inventory: InventoryService, provider: AIProvider, *, free_tier: bool = True, archive: DocumentArchive | None = None,
                 budget_seconds: float = 60.0) -> None:  # fmt: skip
        self.budget_seconds = budget_seconds
        self._inventory = inventory
        self._provider = provider
        self.free_tier = free_tier
        self.archive: DocumentArchive = archive or NoDocumentArchive()

    def today(self) -> date:
        return self._inventory.today()

    def status(self, ctx: BusinessContext) -> PhotoStatus:
        ctx.require(Permission.INVENTORY_VIEW)
        notices = (SEND_NOTICE, *((FREE_TIER_NOTICE,) if self.free_tier else ()))
        if not ctx.business.ai_enabled:
            return PhotoStatus(False, AI_OFF, notices)
        if not self._provider.available:
            reason = getattr(self._provider, "reason", "") or "The AI provider is not available."
            return PhotoStatus(False, f"{reason} A photo cannot be read right now, so enter the bill by hand.", notices)
        return PhotoStatus(True, "", notices)

    def read(self, ctx: BusinessContext, file_name: str, data: bytes) -> BillPhoto:
        """Sends the image to the AI provider and returns what it read, for review. Saves nothing but a count of the fields."""
        ctx.require(Permission.INVENTORY_EDIT)
        self._inventory._refuse_over_demo(ctx)
        status = self.status(ctx)
        if not status.available:  # the image never leaves this computer
            raise ValidationError(status.reason)
        extension = validate_bill_upload(file_name, data)
        data, extension, mime = clean_bill_image(data, extension)
        repo = ctx.repository(InventoryRepository)
        started = time.monotonic()
        model = self._provider.model
        try:
            with self._provider.question(self.budget_seconds):
                reply = self._provider.read_image(READ_PROMPT, data, mime, system=READ_SYSTEM)
            fields = parse_extraction(reply.text)
        except (AIProviderError, ValidationError) as exc:
            repo.log_photo("read_failed", user_id=ctx.principal.user.id, model=model, latency_ms=self._since(started), provider_error=getattr(exc, "kind", "unreadable") or "")
            why = exc.user_message if isinstance(exc, ValidationError) else "The AI could not read this bill just now" + (": it took too long." if exc.timeout or exc.kind == "abandoned" else ".")
            raise ValidationError(f"{why} Try again in a moment, or enter the bill by hand.") from None
        known = {name_key(p.name): p.name for p in ctx.repository(ProductRepository).list()}
        fields = with_products(fields, known)
        read, empty = count_fields(fields)
        repo.log_photo("read", user_id=ctx.principal.user.id, model=reply.model or model, latency_ms=self._since(started), fields_read=read, fields_empty=empty,
                       lines=len(fields.lines), checks_failed=len(check_bill(fields, self.today())))  # fmt: skip
        return BillPhoto(file_name, extension, mime, data, hashlib.sha256(data).hexdigest(), fields, reply.model or model)

    @staticmethod
    def _since(started: float) -> int:
        return int((time.monotonic() - started) * 1000)

    def review(self, ctx: BusinessContext, fields: BillFields) -> BillReview:
        """The code's checks, the matches and the duplicate check on the fields as they now stand."""
        ctx.require(Permission.INVENTORY_EDIT)
        known_products = {name_key(p.name) for p in ctx.repository(ProductRepository).list()}
        suppliers = {name_key(s.name) for s in ctx.repository(SupplierRepository).list()}
        new_products = tuple(dict.fromkeys(x.product for x in fields.lines if x.product and name_key(x.product) not in known_products))
        return BillReview(check_bill(fields, self.today()), bool(fields.supplier_name) and name_key(fields.supplier_name) not in suppliers, new_products,
                          self._duplicate(ctx, fields))  # fmt: skip

    def _duplicate(self, ctx: BusinessContext, fields: BillFields) -> str:
        """A bill with the same supplier, number and amount, already in Inventory or Finance."""
        if not (fields.supplier_name and fields.bill_number and fields.bill_total_paise is not None):
            return ""
        supplier, number = name_key(fields.supplier_name), name_key(fields.bill_number)
        for p in ctx.repository(InventoryRepository).purchases():
            if name_key(p.supplier_name) == supplier and name_key(p.reference) == number and fields.bill_total_paise in (p.total_paise, p.bill_total_paise):
                return f"A purchase from {p.supplier_name}, bill {p.reference}, for {format_inr(fields.bill_total_paise, decimals=2)} is already saved ({p.purchase_date:%d %b %Y})."
        if self._inventory.supplier_bills.has_bill(ctx, supplier_name=fields.supplier_name, bill_number=fields.bill_number, amount_paise=fields.bill_total_paise):
            return f"Finance already has bill {fields.bill_number} from {fields.supplier_name} for {format_inr(fields.bill_total_paise, decimals=2)}."
        return ""

    def save(self, ctx: BusinessContext, photo: BillPhoto, fields: BillFields, *, reviewed: bool, on_credit: bool = False, due_date: date | None = None,
             duplicate_confirmed: bool = False, checks_confirmed: bool = False, payment_method: str = "", record_expense: bool = False) -> int:  # fmt: skip
        """Saves the purchase the owner reviewed, through the purchase rules, with a Finance bill if bought on credit. Returns its id."""
        ctx.require(Permission.INVENTORY_EDIT)
        if not reviewed:
            raise ValidationError("Check the bill against the photo and confirm it before saving.")
        review = self.review(ctx, fields)
        if review.duplicate and not duplicate_confirmed:
            raise ValidationError(f"{review.duplicate} Confirm that this is a separate bill to save it.")
        if review.issues and not checks_confirmed:
            raise ValidationError("Some checks failed. Tick that you have checked the highlighted fields before saving.")
        if fields.bill_date is None:
            raise ValidationError("Enter the bill date.")
        costs = stock_line_totals(fields, tax_claimable=self._inventory.tax_claimable(ctx))
        rows = [{"date": fields.bill_date, "supplier": fields.supplier_name, "reference": fields.bill_number, "product": x.product or x.description,
                 "quantity": "" if x.quantity is None else format(x.quantity, "f"), "unit_cost": "" if x.rate_paise is None else f"{x.rate_paise // 100}.{x.rate_paise % 100:02d}",
                 "unit": x.unit, "batch": x.batch, "expiry": x.expiry, "cost_total": cost} for x, cost in zip(fields.lines, costs, strict=True)]  # fmt: skip
        amounts = BillAmounts(fields.bill_total_paise, fields.supplier_gstin, *_tax_of(fields)) if fields.bill_total_paise is not None else None
        result = self._inventory.add_purchase(ctx, rows, on_credit=on_credit, due_date=due_date or fields.due_date, source_name=SOURCE, bill_amounts=amounts,
                                              payment_method=payment_method, record_expense=record_expense)  # fmt: skip
        [purchase_id] = result.purchase_ids
        repo = ctx.repository(InventoryRepository)
        document_id = None
        try:
            document_id = self.archive.keep(ctx, photo.file_name, photo.data, photo.extension, photo.sha256)
        except (ForqenError, OSError, ValueError):  # the purchase stands; say so in the log, and the owner still has the photo
            log.exception("A bill photo could not be kept with the business's documents")
        repo.set_bill_details(purchase_id, bill_total_paise=fields.bill_total_paise, document_id=document_id)
        ctx.audit_log().record("inventory.purchase_from_photo", user_id=ctx.principal.user.id,
                               details=f"Purchase from {fields.supplier_name or 'no supplier named'} added from photo, after review"
                                       f"{', on credit' if on_credit else ''}.")  # fmt: skip
        read, empty = count_fields(fields)
        repo.log_photo("saved", user_id=ctx.principal.user.id, model=photo.model, fields_read=read, fields_empty=empty, fields_edited=count_edits(photo.fields, _without_owner_only(fields)),
                       lines=len(fields.lines), checks_failed=len(review.issues))  # fmt: skip
        return purchase_id

    def discard(self, ctx: BusinessContext, photo: BillPhoto, fields: BillFields) -> None:
        """The owner walked away: nothing is saved, and the image is not kept."""
        ctx.require(Permission.INVENTORY_EDIT)
        ctx.repository(InventoryRepository).log_photo("discarded", user_id=ctx.principal.user.id, model=photo.model, fields_edited=count_edits(photo.fields, _without_owner_only(fields)),
                                                      lines=len(fields.lines))  # fmt: skip

    def activity(self, ctx: BusinessContext) -> list[dict]:
        """What was recorded: counts only, for measuring extraction quality."""
        ctx.require(Permission.DATA_CONTROL)
        return ctx.repository(InventoryRepository).photo_log()


def _without_owner_only(fields: BillFields) -> BillFields:
    return replace(fields, lines=tuple(replace(x, batch="", expiry="") for x in fields.lines))


def _tax_of(fields: BillFields) -> tuple[int | None, int | None, int | None, int | None, int]:
    """(taxable, CGST, SGST, IGST, round off) for Finance's bill, only when with the round off printed they come to exactly the bill total:
    Finance's rule. Otherwise the bill keeps its total, with the tax left as not recorded, rather than altering a figure."""
    lines: Sequence = fields.lines
    taxable = fields.taxable_total_paise
    if taxable is None and lines and all(x.taxable_paise is not None for x in lines):
        taxable = sum(x.taxable_paise for x in lines)
    def foot(total, attr):
        return total if total is not None else sum(getattr(x, attr) or 0 for x in lines)
    cgst, sgst, igst = foot(fields.cgst_total_paise, "cgst_paise"), foot(fields.sgst_total_paise, "sgst_paise"), foot(fields.igst_total_paise, "igst_paise")
    rounded = fields.round_off_paise or 0
    if taxable is None or abs(rounded) > 100 or taxable + cgst + sgst + igst + rounded != fields.bill_total_paise:
        return None, None, None, None, 0
    return taxable, cgst, sgst, igst, rounded


__all__ = ["AI_OFF", "FREE_TIER_NOTICE", "SEND_NOTICE", "SOURCE", "BillPhoto", "BillPhotoService", "BillReview", "PhotoStatus"]
