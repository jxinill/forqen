"""WhatsApp numbers, UPI IDs and the links built from them (wa.me and upi://pay). Pure functions, no I/O.

* A WhatsApp number is an Indian mobile number: 10 digits starting with 6, 7, 8 or 9, optionally written with +91, 91
  or 0 in front and spaces or dashes. It is stored normalised as "+91XXXXXXXXXX".
* A UPI ID looks like "name@bank" (NPCI's virtual payment address format).
* Forqen never sends anything: a wa.me link opens WhatsApp on the user's device with the text filled in, and the user
  decides whether to send it.
"""

from __future__ import annotations

from forqen.i18n import tr

import re
from urllib.parse import quote, urlencode

from forqen.errors import ValidationError

from .money import rupees_text

_MOBILE = re.compile(r"[6-9]\d{9}")
_UPI = re.compile(r"[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9.\-]{1,64}")
PAYEE_MAX = 60


def normalise_whatsapp(text: str | None) -> str:
    """'' for an empty value; otherwise "+91XXXXXXXXXX", or ValidationError for anything that is not an Indian mobile."""
    raw = (text or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"[\s\-().]", "", raw)
    if digits.startswith("+"):
        digits = digits[1:]
        if not digits.startswith("91"):
            raise ValidationError(tr("models.payments.enter_an_indian_mobile_number_10"))
    if not digits.isdigit():
        raise ValidationError(tr("models.payments.a_whatsapp_number_can_only_contain"))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not _MOBILE.fullmatch(digits):
        raise ValidationError(tr("models.payments.enter_an_indian_mobile_number_10"))
    return "+91" + digits


def normalise_upi(text: str | None) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    if not _UPI.fullmatch(raw):
        raise ValidationError(tr("models.payments.enter_a_upi_id_like_yourname"))
    return raw.lower()


def clean_payee(text: str | None) -> str:
    name = " ".join((text or "").split())
    if len(name) > PAYEE_MAX:
        raise ValidationError(tr("models.payments.the_payment_display_name_can_be", PAYEE_MAX=PAYEE_MAX))
    return name


def whatsapp_link(number: str, text: str) -> str:
    """A wa.me link with the text filled in. Without a number WhatsApp opens and the user chooses the contact."""
    digits = number.lstrip("+") if number else ""
    return f"https://wa.me/{digits}?text={quote(text, safe='')}"


def upi_link(upi_id: str, payee: str, amount_paise: int, note: str) -> str:
    """A UPI payment link (NPCI deep link): payee address, name, amount in rupees with paise, INR, and a note."""
    query = urlencode({"pa": upi_id, "pn": payee, "am": rupees_text(amount_paise), "cu": tr("models.payments.inr"), "tn": note[:80]}, quote_via=quote)
    return f"upi://pay?{query}"


__all__ = ["PAYEE_MAX", "clean_payee", "normalise_upi", "normalise_whatsapp", "upi_link", "whatsapp_link"]
