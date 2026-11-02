"""Customers, products and suppliers: shared, business-owned records used by Sales, Finance and Inventory.

They live in the core data layer rather than inside one module. Amounts are integer paise; quantities are Decimal.
A product's stock settings (kind, tracks stock, reorder level) belong to the product so every module sees the same
answer to "does selling this reduce stock?": only products that are both sold and tracked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from forqen.errors import ValidationError

MAX_NAME = 120


def name_key(name: str) -> str:
    """How names are compared: case-insensitive, ignoring leading, trailing and repeated spaces. No fuzzy matching."""
    return " ".join((name or "").split()).casefold()


def clean_name(name: str) -> str:
    return " ".join((name or "").split())


class CustomerType(StrEnum):
    BUSINESS = "business"
    INDIVIDUAL = "individual"
    NOT_SET = "not_set"  # e.g. customers created from existing invoice names

    @property
    def label(self) -> str:
        return {"business": "Business", "individual": "Individual", "not_set": "Not set"}[self.value]

    @classmethod
    def parse(cls, value: object) -> CustomerType:
        text = str(value or "").strip().lower()
        for member in cls:
            if text in (member.value, member.label.lower()):
                return member
        return cls.NOT_SET


class Unit(StrEnum):
    PIECE = "piece"
    KG = "kg"
    GRAM = "g"
    LITRE = "litre"
    ML = "ml"
    METRE = "metre"
    BOX = "box"
    PACK = "pack"
    DOZEN = "dozen"
    PLATE = "plate"
    SET = "set"
    ROLL = "roll"
    BAG = "bag"

    @property
    def label(self) -> str:
        return {"g": "gram", "ml": "ml"}.get(self.value, self.value)

    @classmethod
    def parse(cls, value: object) -> Unit | None:
        text = str(value or "").strip().lower().rstrip("s")
        aliases = {"pc": "piece", "pcs": "piece", "nos": "piece", "no": "piece", "unit": "piece", "kgs": "kg", "kilo": "kg",
                   "gram": "g", "gm": "g", "ltr": "litre", "liter": "litre", "l": "litre", "meter": "metre", "mtr": "metre",
                   "m": "metre", "packet": "pack", "pkt": "pack", "doz": "dozen", "plates": "plate"}  # fmt: skip
        text = aliases.get(text, aliases.get(str(value or "").strip().lower(), text))
        for member in cls:
            if text == member.value:
                return member
        return None


@dataclass(frozen=True)
class Customer:
    id: int
    name: str
    phone: str
    city: str
    customer_type: CustomerType
    created_at: str
    is_demo: bool
    whatsapp: str = ""  # "+91XXXXXXXXXX" or "" (forqen/models/payments.py)
    billing_address: str = ""  # for invoices and quotations
    state: str = ""  # Indian state (forqen/models/gst.py), decides CGST + SGST or IGST
    gstin: str = ""


@dataclass(frozen=True)
class CustomerDraft:
    name: str
    phone: str = ""
    city: str = ""
    customer_type: CustomerType = CustomerType.NOT_SET

    def validated(self) -> CustomerDraft:
        errors = []
        name = clean_name(self.name)
        phone = " ".join((self.phone or "").split())
        if not name:
            errors.append("Customer name is required.")
        elif len(name) > MAX_NAME:
            errors.append(f"Customer name must be at most {MAX_NAME} characters.")
        if phone and not re.fullmatch(r"\+?[0-9][0-9 \-]{5,18}", phone):
            errors.append("Phone number may contain only digits, spaces, dashes and a leading +.")
        if len(clean_name(self.city)) > 60:
            errors.append("City must be at most 60 characters.")
        if errors:
            raise ValidationError(" ".join(errors))
        return replace(self, name=name, phone=phone, city=clean_name(self.city), customer_type=CustomerType(self.customer_type))


class ProductKind(StrEnum):
    STOCK = "stock"  # bought and used, never sold as such (e.g. a kitchen's ingredients)
    SOLD = "sold"  # sold, stock not followed (e.g. a menu item; the default for every product)
    BOTH = "both"  # bought and sold as it is (e.g. a trader's goods)

    @property
    def label(self) -> str:
        return {"stock": "Stock item", "sold": "Sold item", "both": "Stock and sold item"}[self.value]

    @property
    def is_sold(self) -> bool:
        return self is not ProductKind.STOCK


MAX_REORDER_LEVEL = Decimal("1000000")


def parse_reorder_level(value: object) -> Decimal | None:
    """An optional reorder level: blank means none (never an invented threshold); otherwise zero or more."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, float):
        raise ValidationError("Reorder level must be given as text or Decimal, not a float.")
    try:
        level = Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(f"Reorder level “{value}” is not a number.") from exc
    if not level.is_finite() or level < 0 or level > MAX_REORDER_LEVEL:
        raise ValidationError("Reorder level must be zero or more.")
    return level


@dataclass(frozen=True)
class Product:
    id: int
    name: str
    sku: str
    unit: Unit
    category: str
    default_price_paise: int | None
    created_at: str
    is_demo: bool
    kind: ProductKind = ProductKind.SOLD
    tracks_stock: bool = False
    reorder_level: Decimal | None = None
    tracks_expiry: bool = False  # off by default: purchases of this product may carry a batch and expiry date
    expiry_window_days: int | None = None  # "expiring soon" within this many days (None: the default, 30)
    price_compare: str | None = None  # supplier price alerts: "last" | "average"; None: the default, by whether it tracks expiry
    price_threshold: int | None = None  # None: the alert rule's threshold
    price_alerts_muted: bool = False
    hsn: str = ""

    @property
    def sales_reduce_stock(self) -> bool:
        """Selling it reduces expected stock only when it is both sold and tracked."""
        return self.tracks_stock and self.kind is ProductKind.BOTH


@dataclass(frozen=True)
class ProductDraft:
    name: str
    unit: Unit = Unit.PIECE
    sku: str = ""
    category: str = ""
    default_price_paise: int | None = None
    kind: ProductKind = ProductKind.SOLD
    tracks_stock: bool = False
    reorder_level: Decimal | None = None
    tracks_expiry: bool = False
    expiry_window_days: int | None = None
    hsn: str = ""

    def validated(self) -> ProductDraft:
        errors = []
        name = clean_name(self.name)
        if not name:
            errors.append("Product name is required.")
        elif len(name) > MAX_NAME:
            errors.append(f"Product name must be at most {MAX_NAME} characters.")
        if len(clean_name(self.sku)) > 40:
            errors.append("SKU must be at most 40 characters.")
        price = self.default_price_paise
        if price is not None and (not isinstance(price, int) or isinstance(price, bool) or price < 0):
            errors.append("Default price must be zero or more, in paise.")
        errors += stock_settings_errors(ProductKind(self.kind), self.tracks_stock, self.reorder_level)
        if errors:
            raise ValidationError(" ".join(errors))
        return replace(self, name=name, sku=clean_name(self.sku), category=clean_name(self.category), unit=Unit(self.unit),
                       kind=ProductKind(self.kind), tracks_stock=bool(self.tracks_stock))  # fmt: skip


def stock_settings_errors(kind: ProductKind, tracks_stock: bool, reorder_level: Decimal | None) -> list[str]:
    errors = []
    if kind is ProductKind.STOCK and not tracks_stock:
        errors.append("A stock item always tracks stock.")
    if kind is ProductKind.SOLD and tracks_stock:
        errors.append("A sold item does not track stock; choose “Stock and sold item” to follow its stock.")
    if reorder_level is not None and not tracks_stock:
        errors.append("A reorder level needs stock tracking turned on.")
    if reorder_level is not None and (not isinstance(reorder_level, Decimal) or reorder_level < 0):
        errors.append("Reorder level must be zero or more.")
    return errors


@dataclass(frozen=True)
class Supplier:
    id: int
    name: str
    created_at: str
    is_demo: bool
    credit_days: int | None = None  # default days of credit, used to suggest a bill's due date


@dataclass(frozen=True)
class SupplierDraft:
    name: str

    def validated(self) -> SupplierDraft:
        name = clean_name(self.name)
        if not name:
            raise ValidationError("Supplier name is required.")
        if len(name) > MAX_NAME:
            raise ValidationError(f"Supplier name must be at most {MAX_NAME} characters.")
        return SupplierDraft(name)


__all__ = ["Customer", "CustomerDraft", "CustomerType", "Product", "ProductDraft", "ProductKind", "Supplier", "SupplierDraft",
           "Unit", "clean_name", "name_key", "parse_reorder_level", "stock_settings_errors"]  # fmt: skip
