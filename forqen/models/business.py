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
    BusinessType.WHOLESALE_TRADING: "Trader or wholesaler",
    BusinessType.RETAIL: "Shop or retail",
    BusinessType.FOOD_AND_HOSPITALITY: "Restaurant or food",
    BusinessType.MANUFACTURING: "Manufacturer",
    BusinessType.SERVICES: "Services",
    BusinessType.OTHER: "Other",
}
# The order setup offers them in.
BUSINESS_TYPE_CHOICES = (BusinessType.WHOLESALE_TRADING, BusinessType.RETAIL, BusinessType.FOOD_AND_HOSPITALITY,
                         BusinessType.MANUFACTURING, BusinessType.SERVICES, BusinessType.OTHER)  # fmt: skip
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")  # fmt: skip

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
    is_sample: bool = False  # a sample business: synthetic data only, never mixed with a real business
    ai_enabled: bool = False  # AI explanations; off means no request is ever made to an AI provider
    share_names: bool = False  # customer and supplier names sent to the AI (hidden by default)
    fy_start_month: int = 4  # the month the financial year starts (April in India)
    setup_done: bool = True
    checklist_dismissed: bool = False
    upi_id: str = ""  # shown in payment reminders with the amount (optional)
    payee_name: str = ""  # the name shown for payments; the business name when empty

    @property
    def payment_name(self) -> str:
        return self.payee_name or self.name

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
