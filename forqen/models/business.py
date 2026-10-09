"""Business profile model and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from forqen.errors import ValidationError


@dataclass(frozen=True)
class Country:
    code: str
    name: str


@dataclass(frozen=True)
class Currency:
    code: str
    name: str
    symbol: str


# Forqen launches for India. Add entries here to support more markets.
SUPPORTED_COUNTRIES: dict[str, Country] = {"IN": Country("IN", "India")}
SUPPORTED_CURRENCIES: dict[str, Currency] = {"INR": Currency("INR", "Indian Rupee", "₹")}

INDIAN_STATES_AND_UTS: tuple[str, ...] = (
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
    "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa",
    "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka",
    "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim",
    "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
)  # fmt: skip


class BusinessType(StrEnum):
    RETAIL = "retail"
    WHOLESALE_TRADING = "wholesale_trading"
    MANUFACTURING = "manufacturing"
    SERVICES = "services"
    FOOD_AND_HOSPITALITY = "food_hospitality"
    OTHER = "other"

    @property
    def label(self) -> str:
        return _BUSINESS_TYPE_LABELS[self]


_BUSINESS_TYPE_LABELS = {
    BusinessType.RETAIL: "Retail",
    BusinessType.WHOLESALE_TRADING: "Wholesale & trading",
    BusinessType.MANUFACTURING: "Manufacturing",
    BusinessType.SERVICES: "Services",
    BusinessType.FOOD_AND_HOSPITALITY: "Food & hospitality",
    BusinessType.OTHER: "Other",
}

NAME_MIN_LENGTH = 2
NAME_MAX_LENGTH = 120
LOCATION_MAX_LENGTH = 80


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


@dataclass(frozen=True)
class BusinessProfileInput:
    """Editable business profile fields, as submitted by a user or seed script."""

    name: str
    country_code: str
    currency_code: str
    business_type: BusinessType | str
    state: str = ""
    city: str = ""

    def validated(self) -> BusinessProfileInput:
        """Return a normalised copy, or raise ValidationError listing every problem."""
        errors: list[str] = []

        name = _clean(self.name)
        if not NAME_MIN_LENGTH <= len(name) <= NAME_MAX_LENGTH:
            errors.append(f"Business name must be {NAME_MIN_LENGTH}–{NAME_MAX_LENGTH} characters.")

        country = _clean(self.country_code).upper()
        if country not in SUPPORTED_COUNTRIES:
            errors.append(f"Country {country or '(blank)'} is not supported yet.")

        currency = _clean(self.currency_code).upper()
        if currency not in SUPPORTED_CURRENCIES:
            errors.append(f"Currency {currency or '(blank)'} is not supported yet.")

        try:
            business_type = BusinessType(self.business_type)
        except ValueError:
            business_type = BusinessType.OTHER
            errors.append("Choose a valid business type.")

        state = _clean(self.state)
        if state and country == "IN" and state not in INDIAN_STATES_AND_UTS:
            errors.append("Choose a valid Indian state or union territory.")

        city = _clean(self.city)
        if len(city) > LOCATION_MAX_LENGTH:
            errors.append(f"City must be at most {LOCATION_MAX_LENGTH} characters.")

        if errors:
            raise ValidationError(" ".join(errors))
        return BusinessProfileInput(name, country, currency, business_type, state, city)


@dataclass(frozen=True)
class BusinessProfile:
    id: str
    name: str
    country_code: str
    currency_code: str
    business_type: BusinessType
    state: str
    city: str
    is_demo: bool
    created_at: str
    updated_at: str

    @property
    def country(self) -> Country:
        return SUPPORTED_COUNTRIES.get(self.country_code, Country(self.country_code, self.country_code))

    @property
    def currency(self) -> Currency:
        return SUPPORTED_CURRENCIES.get(
            self.currency_code, Currency(self.currency_code, self.currency_code, self.currency_code)
        )

    @property
    def location(self) -> str:
        return ", ".join(part for part in (self.city, self.state) if part) or self.country.name
