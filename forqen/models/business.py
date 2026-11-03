"""Business profile model and validation."""

from __future__ import annotations

from forqen.i18n import lt, tr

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
SUPPORTED_COUNTRIES: dict[str, Country] = {"IN": Country(lt("models.business.in"), lt("models.business.india"))}
SUPPORTED_CURRENCIES: dict[str, Currency] = {"INR": Currency(lt("models.business.inr"), lt("models.business.indian_rupee"), "₹")}

INDIAN_STATES_AND_UTS: tuple[str, ...] = (
    lt("models.business.andaman_and_nicobar_islands"), lt("models.business.andhra_pradesh"), lt("models.business.arunachal_pradesh"), lt("models.business.assam"), lt("models.business.bihar"),
    lt("models.business.chandigarh"), lt("models.business.chhattisgarh"), lt("models.business.dadra_and_nagar_haveli_and_daman"), lt("models.business.delhi"), lt("models.business.goa"),
    lt("models.business.gujarat"), lt("models.business.haryana"), lt("models.business.himachal_pradesh"), lt("models.business.jammu_and_kashmir"), lt("models.business.jharkhand"), lt("models.business.karnataka"),
    lt("models.business.kerala"), lt("models.business.ladakh"), lt("models.business.lakshadweep"), lt("models.business.madhya_pradesh"), lt("models.business.maharashtra"), lt("models.business.manipur"), lt("models.business.meghalaya"),
    lt("models.business.mizoram"), lt("models.business.nagaland"), lt("models.business.odisha"), lt("models.business.puducherry"), lt("models.business.punjab"), lt("models.business.rajasthan"), lt("models.business.sikkim"),
    lt("models.business.tamil_nadu"), lt("models.business.telangana"), lt("models.business.tripura"), lt("models.business.uttar_pradesh"), lt("models.business.uttarakhand"), lt("models.business.west_bengal"),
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
    BusinessType.WHOLESALE_TRADING: lt("models.business.trader_or_wholesaler"),
    BusinessType.RETAIL: lt("models.business.shop_or_retail"),
    BusinessType.FOOD_AND_HOSPITALITY: lt("models.business.restaurant_or_food"),
    BusinessType.MANUFACTURING: lt("models.business.manufacturer"),
    BusinessType.SERVICES: lt("models.business.services"),
    BusinessType.OTHER: lt("models.business.other"),
}
# The order setup offers them in.
BUSINESS_TYPE_CHOICES = (BusinessType.WHOLESALE_TRADING, BusinessType.RETAIL, BusinessType.FOOD_AND_HOSPITALITY,
                         BusinessType.MANUFACTURING, BusinessType.SERVICES, BusinessType.OTHER)  # fmt: skip
MONTH_NAMES = (lt("models.business.january"), lt("models.business.february"), lt("models.business.march"), lt("models.business.april"), lt("models.business.may"), lt("models.business.june"), lt("models.business.july"), lt("models.business.august"), lt("models.business.september"), lt("models.business.october"),
               lt("models.business.november"), lt("models.business.december"))  # fmt: skip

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
            errors.append(tr("models.business.business_name_must_be_characters", NAME_MIN_LENGTH=NAME_MIN_LENGTH, NAME_MAX_LENGTH=NAME_MAX_LENGTH))

        country = _clean(self.country_code).upper()
        if country not in SUPPORTED_COUNTRIES:
            errors.append(tr("models.business.country_is_not_supported_yet", value=country or '(blank)'))

        currency = _clean(self.currency_code).upper()
        if currency not in SUPPORTED_CURRENCIES:
            errors.append(tr("models.business.currency_is_not_supported_yet", value=currency or '(blank)'))

        try:
            business_type = BusinessType(self.business_type)
        except ValueError:
            business_type = BusinessType.OTHER
            errors.append(tr("models.business.choose_a_valid_business_type"))

        state = _clean(self.state)
        if state and country == "IN" and state not in INDIAN_STATES_AND_UTS:
            errors.append(tr("models.business.choose_a_valid_indian_state_or"))

        city = _clean(self.city)
        if len(city) > LOCATION_MAX_LENGTH:
            errors.append(tr("models.business.city_must_be_at_most_characters", LOCATION_MAX_LENGTH=LOCATION_MAX_LENGTH))

        if errors:
            raise ValidationError(" ".join(errors))
        return BusinessProfileInput(name, country, currency, business_type, state, city)


_IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
_PREFIX = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-]{0,11}")


@dataclass(frozen=True)
class InvoiceProfile:
    """The details printed on invoices and quotations. Owner only."""

    legal_name: str = ""
    address: str = ""
    state: str = ""
    gstin: str = ""
    bank_account_name: str = ""
    bank_account_number: str = ""
    bank_ifsc: str = ""
    bank_name: str = ""
    payment_terms_days: int = 15
    invoice_notes: str = ""
    invoice_prefix: str = lt("models.business.inv")
    quotation_prefix: str = lt("models.business.qt")

    def validated(self) -> InvoiceProfile:
        from .gst import normalise_gstin, state_name

        def clean(text: str, limit: int, label: str) -> str:
            value = " ".join((text or "").split())
            if len(value) > limit:
                raise ValidationError(tr("models.business.can_be_at_most_characters", label=label, limit=limit))
            return value

        address = "\n".join(" ".join(line.split()) for line in (self.address or "").splitlines() if line.strip())
        if len(address) > 300:
            raise ValidationError(tr("models.business.the_address_can_be_at_most"))
        state = state_name(self.state)
        account = "".join((self.bank_account_number or "").split())
        if account and not (account.isdigit() and 6 <= len(account) <= 20):
            raise ValidationError(tr("models.business.a_bank_account_number_has_6"))
        ifsc = "".join((self.bank_ifsc or "").split()).upper()
        if ifsc and not _IFSC.fullmatch(ifsc):
            raise ValidationError(tr("models.business.an_ifsc_has_11_characters_4"))
        if not 0 <= int(self.payment_terms_days) <= 365:
            raise ValidationError(tr("models.business.payment_terms_must_be_between_0"))
        prefixes = []
        for prefix, label in ((self.invoice_prefix, tr("models.business.invoice_prefix")), (self.quotation_prefix, tr("models.business.quotation_prefix"))):
            prefix = (prefix or "").strip()
            if not _PREFIX.fullmatch(prefix):
                raise ValidationError(tr("models.business.1_to_12_letters_digits_or", label=label))
            prefixes.append(prefix)
        if prefixes[0].lower() == prefixes[1].lower():
            raise ValidationError(tr("models.business.invoices_and_quotations_need_different_prefi"))
        return InvoiceProfile(clean(self.legal_name, 120, tr("models.business.legal_name")), address, state, normalise_gstin(self.gstin, state),
                              clean(self.bank_account_name, 120, tr("models.business.account_name")), account, ifsc, clean(self.bank_name, 80, tr("models.business.bank_name")),
                              int(self.payment_terms_days), (self.invoice_notes or "").strip()[:500], prefixes[0], prefixes[1])  # fmt: skip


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
    legal_name: str = ""  # invoice details (Settings → Invoice details, Owner only)
    address: str = ""
    gstin: str = ""
    bank_account_name: str = ""
    bank_account_number: str = ""
    bank_ifsc: str = ""
    bank_name: str = ""
    payment_terms_days: int = 15
    invoice_notes: str = ""
    invoice_prefix: str = lt("models.business.inv")
    quotation_prefix: str = lt("models.business.qt")

    @property
    def invoice_name(self) -> str:
        return self.legal_name or self.name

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
