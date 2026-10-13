"""Customers and products: shared, business-owned records used by Sales, Finance and (later) Inventory.

They live in the core data layer rather than inside one module. Amounts are integer paise.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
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


@dataclass(frozen=True)
class ProductDraft:
    name: str
    unit: Unit = Unit.PIECE
    sku: str = ""
    category: str = ""
    default_price_paise: int | None = None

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
        if errors:
            raise ValidationError(" ".join(errors))
        return replace(self, name=name, sku=clean_name(self.sku), category=clean_name(self.category), unit=Unit(self.unit))


__all__ = ["Customer", "CustomerDraft", "CustomerType", "Product", "ProductDraft", "Unit", "clean_name", "name_key"]
