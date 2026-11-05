"""Amounts in words in the Indian numbering system (thousand, lakh, crore), as printed on invoices."""

from __future__ import annotations

from forqen.i18n import current_language, lt, tr

_ONES = ("", lt("models.words.one"), lt("models.words.two"), lt("models.words.three"), lt("models.words.four"), lt("models.words.five"), lt("models.words.six"), lt("models.words.seven"), lt("models.words.eight"), lt("models.words.nine"), lt("models.words.ten"), lt("models.words.eleven"), lt("models.words.twelve"), lt("models.words.thirteen"), lt("models.words.fourteen"),
         lt("models.words.fifteen"), lt("models.words.sixteen"), lt("models.words.seventeen"), lt("models.words.eighteen"), lt("models.words.nineteen"))  # fmt: skip
_TENS = ("", "", lt("models.words.twenty"), lt("models.words.thirty"), lt("models.words.forty"), lt("models.words.fifty"), lt("models.words.sixty"), lt("models.words.seventy"), lt("models.words.eighty"), lt("models.words.ninety"))


# Hindi and Gujarati have their own word for each number below a hundred.
_NUMBERS = {
    "hi": ("शून्य एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस "
           "इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास "
           "इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर "
           "इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे "
           "इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे").split(),
    "gu": ("શૂન્ય એક બે ત્રણ ચાર પાંચ છ સાત આઠ નવ દસ અગિયાર બાર તેર ચૌદ પંદર સોળ સત્તર અઢાર ઓગણીસ વીસ એકવીસ બાવીસ તેવીસ ચોવીસ પચ્ચીસ છવ્વીસ સત્તાવીસ અઠ્ઠાવીસ ઓગણત્રીસ ત્રીસ "
           "એકત્રીસ બત્રીસ તેત્રીસ ચોત્રીસ પાંત્રીસ છત્રીસ સાડત્રીસ આડત્રીસ ઓગણચાલીસ ચાલીસ એકતાલીસ બેતાલીસ તેતાલીસ ચુંમાલીસ પિસ્તાલીસ છેતાલીસ સુડતાલીસ અડતાલીસ ઓગણપચાસ પચાસ "
           "એકાવન બાવન ત્રેપન ચોપન પંચાવન છપ્પન સત્તાવન અઠ્ઠાવન ઓગણસાઠ સાઠ એકસઠ બાસઠ ત્રેસઠ ચોસઠ પાંસઠ છાસઠ સડસઠ અડસઠ ઓગણસિત્તેર સિત્તેર "
           "એકોતેર બોતેર તોતેર ચુંમોતેર પંચોતેર છોતેર સિત્યોતેર ઇઠ્યોતેર ઓગણએંસી એંસી એક્યાસી બ્યાસી ત્યાસી ચોર્યાસી પંચાસી છ્યાસી સિત્યાસી ઇઠ્યાસી નેવ્યાસી નેવું "
           "એકાણું બાણું ત્રાણું ચોરાણું પંચાણું છન્નું સત્તાણું અઠ્ઠાણું નવ્વાણું").split(),
}


def _below_hundred(n: int) -> str:
    if (words := _NUMBERS.get(current_language())) is not None:
        return words[n]
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [tr("models.words.hundred", ONES=_below_hundred(hundreds))] if hundreds else []
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def number_in_words(n: int) -> str:
    """'One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight' for 1,23,45,678; 'Zero' for 0."""
    if n == 0:
        return tr("models.words.zero")
    if n < 0:
        return tr("models.words.minus") + number_in_words(-n)
    crore, n = divmod(n, 1_00_00_000)
    lakh, n = divmod(n, 1_00_000)
    thousand, rest = divmod(n, 1_000)
    parts = []
    if crore:
        parts.append(tr("models.words.crore", crore=number_in_words(crore)))
    if lakh:
        parts.append(tr("models.words.lakh", lakh=_below_hundred(lakh)))
    if thousand:
        parts.append(tr("models.words.thousand", thousand=_below_hundred(thousand)))
    if rest:
        parts.append(_below_thousand(rest))
    return " ".join(parts)


def rupees_in_words(paise: int) -> str:
    """'Rupees One Lakh Twenty Thousand and Fifty Paise Only'."""
    rupees, p = divmod(abs(int(paise)), 100)
    text = tr("models.words.rupees", rupees=number_in_words(rupees)) + (tr("models.words.and_paise", p=number_in_words(p)) if p else "") + tr("models.words.only")
    return (tr("models.words.minus") + text) if paise < 0 else text


__all__ = ["number_in_words", "rupees_in_words"]
