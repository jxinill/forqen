"""Payment reminder messages for WhatsApp: English, Hindi, Hinglish (Hindi in English letters) and Gujarati, in a
gentle, firm or final tone.

The wording is what a shop owner would send a customer they want to keep: polite, everyday words (the Hindi uses
"पेमेंट", "बिल" and "ड्यू डेट" the way people write on WhatsApp, not formal terms), specific (invoice numbers, amounts
and due dates) and without threats. When the business has a UPI ID, one plain line gives the UPI ID in full and the
amount; no raw payment link. The owner can edit the text before it opens in WhatsApp; Forqen never sends it.
"""

from __future__ import annotations

from forqen.i18n import tr

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from forqen.models.money import format_inr

from forqen.models.languages import Language

from .followups import OverdueInvoice


class Tone(StrEnum):
    GENTLE = "gentle"
    FIRM = "firm"
    FINAL = "final"

    @property
    def label(self) -> str:
        return {"gentle": tr("finance.reminders.gentle_reminder"), "firm": tr("finance.reminders.firm_reminder"), "final": tr("finance.reminders.final_reminder")}[self.value]


@dataclass(frozen=True)
class _Words:
    opening: dict[Tone, str]  # {name} and {business}
    line: str  # {number}, {amount}, {due}
    total: str  # {amount}
    closing: dict[Tone, str]
    upi: str  # {upi} and {amount}


def _words(language: Language) -> _Words:
    """The message's own language, chosen for the customer: it has nothing to do with the language of the person sending it."""
    lang = Language(language).value
    return _Words({tone: tr(f"whatsapp.reminder.opening_{tone.value}", lang=lang) for tone in Tone}, tr("whatsapp.reminder.line", lang=lang), tr("whatsapp.reminder.total", lang=lang),
                  {tone: tr(f"whatsapp.reminder.closing_{tone.value}", lang=lang) for tone in Tone}, tr("whatsapp.upi", lang=lang))  # fmt: skip


def _amount(paise: int, decimals: int) -> str:
    return format_inr(paise, decimals=decimals)


def reminder_text(language: Language, tone: Tone, *, customer: str, business: str, invoices: Sequence[OverdueInvoice],
                  upi_id: str = "") -> str:  # fmt: skip
    """The message: greeting, each invoice with amount and due date, the total, a closing line, and, when the business
    has a UPI ID, one line with the UPI ID in full and the amount."""
    words = _words(language)
    tone = Tone(tone)
    decimals = 2 if any(i.outstanding_paise % 100 for i in invoices) else 0
    total = sum(i.outstanding_paise for i in invoices)
    lines = [words.opening[tone].format(name=customer, business=business), ""]
    lines += [words.line.format(number=i.invoice_number, amount=_amount(i.outstanding_paise, decimals), due=f"{i.due_date:%d/%m/%Y}")
              for i in invoices]  # fmt: skip
    if len(invoices) > 1:
        lines.append(words.total.format(amount=_amount(total, decimals)))
    lines += ["", words.closing[tone]]
    if upi_id and total > 0:
        lines += ["", words.upi.format(upi=upi_id, amount=_amount(total, decimals))]
    lines += ["", f"- {business}"]
    return "\n".join(lines)


def invoice_message(language: Language, *, customer: str, business: str, number: str, amount_paise: int, due, upi_id: str = "") -> str:
    """The WhatsApp message sent with a new invoice: number, amount, due date and, with a UPI ID, the UPI line."""
    lang = Language(language).value
    opening, closing = tr("whatsapp.invoice.opening", lang=lang), tr("whatsapp.invoice.closing", lang=lang)
    amount = _amount(amount_paise, 2 if amount_paise % 100 else 0)
    lines = [opening.format(name=customer, business=business, number=number, amount=amount, due=f"{due:%d/%m/%Y}")]
    if upi_id and amount_paise > 0:
        lines += ["", tr("whatsapp.upi", lang=lang).format(upi=upi_id, amount=amount)]
    lines += ["", closing, f"- {business}"]
    return "\n".join(lines)


__all__ = ["Language", "Tone", "invoice_message", "reminder_text"]
