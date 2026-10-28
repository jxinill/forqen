"""Payment reminder messages for WhatsApp: English, Hindi and Gujarati, in a gentle, firm or final tone.

The wording is what a shop owner would send a customer they want to keep: polite, specific (invoice numbers, amounts
and due dates) and without threats. The owner can edit the text before it opens in WhatsApp; Forqen never sends it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from forqen.models.money import format_inr
from forqen.models.payments import upi_link

from .followups import OverdueInvoice


class Language(StrEnum):
    ENGLISH = "en"
    HINDI = "hi"
    GUJARATI = "gu"

    @property
    def label(self) -> str:
        return {"en": "English", "hi": "हिन्दी (Hindi)", "gu": "ગુજરાતી (Gujarati)"}[self.value]


class Tone(StrEnum):
    GENTLE = "gentle"
    FIRM = "firm"
    FINAL = "final"

    @property
    def label(self) -> str:
        return {"gentle": "Gentle reminder", "firm": "Firm reminder", "final": "Final reminder"}[self.value]


@dataclass(frozen=True)
class _Words:
    opening: dict[Tone, str]  # {name} and {business}
    line: str  # {number}, {amount}, {due}
    total: str  # {amount}
    closing: dict[Tone, str]
    upi: str  # {link} and {upi}


WORDS = {
    Language.ENGLISH: _Words(
        opening={
            Tone.GENTLE: "Namaste {name}, a friendly reminder from {business}. This payment is still pending:",
            Tone.FIRM: "Namaste {name}, this is {business}. The payment for these invoices is now overdue:",
            Tone.FINAL: "Namaste {name}, this is a final reminder from {business}. Despite our earlier reminders, this payment "
                        "has not been received yet:",
        },
        line="• Invoice {number}: {amount} (due {due})",
        total="Total: {amount}",
        closing={
            Tone.GENTLE: "Please pay when convenient. Thank you!",
            Tone.FIRM: "Kindly arrange the payment at the earliest. Thank you.",
            Tone.FINAL: "Please clear it within the next 3 days, or give us a call if there is any problem.",
        },
        upi="Pay by UPI: {link}\nUPI ID: {upi}",
    ),
    Language.HINDI: _Words(
        opening={
            Tone.GENTLE: "नमस्ते {name} जी, {business} की ओर से एक छोटा सा रिमाइंडर। यह भुगतान अभी बाकी है:",
            Tone.FIRM: "नमस्ते {name} जी, {business} की ओर से। इन बिलों का भुगतान अब बकाया हो गया है:",
            Tone.FINAL: "नमस्ते {name} जी, {business} की ओर से आखिरी रिमाइंडर। पहले याद दिलाने के बाद भी यह भुगतान अभी तक नहीं "
                        "मिला है:",
        },
        line="• बिल {number}: {amount} (देय तिथि {due})",
        total="कुल: {amount}",
        closing={
            Tone.GENTLE: "सुविधा अनुसार भुगतान कर दीजिए। धन्यवाद!",
            Tone.FIRM: "कृपया जल्द से जल्द भुगतान कर दीजिए। धन्यवाद।",
            Tone.FINAL: "कृपया 3 दिन के अंदर भुगतान कर दीजिए, या कोई दिक्कत हो तो हमें फ़ोन कर लीजिए।",
        },
        upi="UPI से भुगतान करें: {link}\nUPI ID: {upi}",
    ),
    Language.GUJARATI: _Words(
        opening={
            Tone.GENTLE: "નમસ્તે {name}, {business} તરફથી એક નાનું રિમાઇન્ડર. આ પેમેન્ટ હજી બાકી છે:",
            Tone.FIRM: "નમસ્તે {name}, {business} તરફથી. આ બિલોનું પેમેન્ટ હવે બાકી નીકળે છે:",
            Tone.FINAL: "નમસ્તે {name}, {business} તરફથી છેલ્લું રિમાઇન્ડર. અગાઉ યાદ અપાવ્યા છતાં આ પેમેન્ટ હજી મળ્યું નથી:",
        },
        line="• બિલ {number}: {amount} (છેલ્લી તારીખ {due})",
        total="કુલ: {amount}",
        closing={
            Tone.GENTLE: "અનુકૂળતાએ પેમેન્ટ કરી દેશો. આભાર!",
            Tone.FIRM: "મહેરબાની કરીને વહેલી તકે પેમેન્ટ કરી દેશો. આભાર.",
            Tone.FINAL: "મહેરબાની કરીને 3 દિવસમાં પેમેન્ટ કરી દેશો, અથવા કોઈ તકલીફ હોય તો અમને ફોન કરશો.",
        },
        upi="UPI થી પેમેન્ટ કરો: {link}\nUPI ID: {upi}",
    ),
}


def _amount(paise: int, decimals: int) -> str:
    return format_inr(paise, decimals=decimals)


def reminder_text(language: Language, tone: Tone, *, customer: str, business: str, invoices: Sequence[OverdueInvoice],
                  upi_id: str = "") -> str:  # fmt: skip
    """The message: greeting, each invoice with amount and due date, the total, a closing line, and a UPI payment link
    for the total when the business has a UPI ID."""
    words = WORDS[Language(language)]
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
        reference = "Invoice " + ", ".join(i.invoice_number for i in invoices)
        lines += ["", words.upi.format(link=upi_link(upi_id, business, total, reference), upi=upi_id)]
    lines += ["", f"- {business}"]
    return "\n".join(lines)


__all__ = ["WORDS", "Language", "Tone", "reminder_text"]
