"""Payment reminder messages for WhatsApp: English, Hindi, Hinglish (Hindi in English letters) and Gujarati, in a
gentle, firm or final tone.

The wording is what a shop owner would send a customer they want to keep: polite, everyday words (the Hindi uses
"पेमेंट", "बिल" and "ड्यू डेट" the way people write on WhatsApp, not formal terms), specific (invoice numbers, amounts
and due dates) and without threats. When the business has a UPI ID, one plain line gives the UPI ID in full and the
amount; no raw payment link. The owner can edit the text before it opens in WhatsApp; Forqen never sends it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from forqen.models.money import format_inr

from .followups import OverdueInvoice


class Language(StrEnum):
    ENGLISH = "en"
    HINDI = "hi"
    HINGLISH = "hi_latn"
    GUJARATI = "gu"

    @property
    def label(self) -> str:
        return {"en": "English", "hi": "हिन्दी (Hindi)", "hi_latn": "Hinglish", "gu": "ગુજરાતી (Gujarati)"}[self.value]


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
    upi: str  # {upi} and {amount}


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
        upi="Pay by UPI to {upi}, amount {amount}",
    ),
    Language.HINDI: _Words(
        opening={
            Tone.GENTLE: "नमस्ते {name} जी, {business} से याद दिलाना था कि यह पेमेंट अभी बाकी है:",
            Tone.FIRM: "नमस्ते {name} जी, {business} से। इन बिलों की ड्यू डेट निकल चुकी है और पेमेंट अभी तक नहीं आया:",
            Tone.FINAL: "नमस्ते {name} जी, {business} से आखिरी रिमाइंडर। पहले भी याद दिलाया था, पर यह पेमेंट अभी तक नहीं आया:",
        },
        line="• बिल {number}: {amount} (ड्यू डेट {due})",
        total="कुल: {amount}",
        closing={
            Tone.GENTLE: "जब सुविधा हो, पेमेंट कर दीजिए। धन्यवाद!",
            Tone.FIRM: "प्लीज़ जल्दी पेमेंट करवा दीजिए। धन्यवाद।",
            Tone.FINAL: "प्लीज़ 3 दिन में पेमेंट कर दीजिए। कोई दिक्कत हो तो एक बार फ़ोन कर लीजिए।",
        },
        upi="UPI से पेमेंट: {upi}, अमाउंट {amount}",
    ),
    Language.HINGLISH: _Words(
        opening={
            Tone.GENTLE: "Namaste {name} ji, {business} ki taraf se yaad dilana tha ki yeh payment abhi baaki hai:",
            Tone.FIRM: "Namaste {name} ji, {business} se. In bills ki due date nikal chuki hai aur payment abhi tak nahi aaya:",
            Tone.FINAL: "Namaste {name} ji, {business} se last reminder. Pehle bhi yaad dilaya tha, par yeh payment abhi tak "
                        "nahi aaya:",
        },
        line="• Bill {number}: {amount} (due date {due})",
        total="Total: {amount}",
        closing={
            Tone.GENTLE: "Jab suvidha ho, payment kar dijiye. Dhanyavaad!",
            Tone.FIRM: "Please jaldi payment karwa dijiye. Thank you.",
            Tone.FINAL: "Please 3 din mein payment kar dijiye. Koi problem ho toh ek baar phone kar lijiye.",
        },
        upi="UPI se payment: {upi}, amount {amount}",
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
        upi="UPI થી પેમેન્ટ: {upi}, રકમ {amount}",
    ),
}


def _amount(paise: int, decimals: int) -> str:
    return format_inr(paise, decimals=decimals)


def reminder_text(language: Language, tone: Tone, *, customer: str, business: str, invoices: Sequence[OverdueInvoice],
                  upi_id: str = "") -> str:  # fmt: skip
    """The message: greeting, each invoice with amount and due date, the total, a closing line, and, when the business
    has a UPI ID, one line with the UPI ID in full and the amount."""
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
        lines += ["", words.upi.format(upi=upi_id, amount=_amount(total, decimals))]
    lines += ["", f"- {business}"]
    return "\n".join(lines)


INVOICE_WORDS = {
    Language.ENGLISH: ("Namaste {name}, here is invoice {number} from {business} for {amount}, due on {due}. The PDF is attached.",
                       "Thank you for your business!"),
    Language.HINDI: ("नमस्ते {name} जी, {business} से बिल {number} भेज रहे हैं: {amount}, ड्यू डेट {due}। PDF साथ में है।",
                     "धन्यवाद!"),
    Language.HINGLISH: ("Namaste {name} ji, {business} se bill {number} bhej rahe hain: {amount}, due date {due}. PDF saath mein hai.",
                        "Dhanyavaad!"),
    Language.GUJARATI: ("નમસ્તે {name}, {business} તરફથી બિલ {number} મોકલીએ છીએ: {amount}, છેલ્લી તારીખ {due}. PDF સાથે છે.",
                        "આભાર!"),
}  # fmt: skip


def invoice_message(language: Language, *, customer: str, business: str, number: str, amount_paise: int, due, upi_id: str = "") -> str:
    """The WhatsApp message sent with a new invoice: number, amount, due date and, with a UPI ID, the UPI line."""
    opening, closing = INVOICE_WORDS[Language(language)]
    amount = _amount(amount_paise, 2 if amount_paise % 100 else 0)
    lines = [opening.format(name=customer, business=business, number=number, amount=amount, due=f"{due:%d/%m/%Y}")]
    if upi_id and amount_paise > 0:
        lines += ["", WORDS[Language(language)].upi.format(upi=upi_id, amount=amount)]
    lines += ["", closing, f"- {business}"]
    return "\n".join(lines)


__all__ = ["INVOICE_WORDS", "WORDS", "Language", "Tone", "invoice_message", "reminder_text"]
