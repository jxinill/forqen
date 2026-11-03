"""Indian states for GST and GSTIN validation. Pure functions.

A GSTIN is 15 characters: a 2-digit state code, the 10-character PAN, an entity number, the letter Z and a check
character (base-36 checksum). Forqen checks the format, the checksum and that the state code matches the chosen state;
it cannot check that the GSTIN is registered (only the GST portal can).
"""

from __future__ import annotations

from forqen.i18n import lt, tr

import re

from forqen.errors import ValidationError

# State or union territory -> GST state code.
STATES: dict[str, str] = {
    "Jammu and Kashmir": "01", "Himachal Pradesh": "02", "Punjab": "03", "Chandigarh": "04", "Uttarakhand": "05", "Haryana": "06",
    "Delhi": "07", "Rajasthan": "08", "Uttar Pradesh": "09", "Bihar": "10", "Sikkim": "11", "Arunachal Pradesh": "12", "Nagaland": "13",
    "Manipur": "14", "Mizoram": "15", "Tripura": "16", "Meghalaya": "17", "Assam": "18", "West Bengal": "19", "Jharkhand": "20",
    "Odisha": "21", "Chhattisgarh": "22", "Madhya Pradesh": "23", "Gujarat": "24", "Dadra and Nagar Haveli and Daman and Diu": "26",
    "Maharashtra": "27", "Karnataka": "29", "Goa": "30", "Lakshadweep": "31", "Kerala": "32", "Tamil Nadu": "33", "Puducherry": "34",
    "Andaman and Nicobar Islands": "35", "Telangana": "36", "Andhra Pradesh": "37", "Ladakh": "38",
}  # fmt: skip
STATE_NAMES = tuple(sorted(STATES))
_GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_CHARS = lt("models.gst.0123456789abcdefghijklmnopqrstuvwxyz")


def state_name(text: str | None) -> str:
    """The canonical state name for `text` (case and spaces ignored), '' for empty, or ValidationError."""
    raw = " ".join((text or "").split())
    if not raw:
        return ""
    found = next((name for name in STATES if name.lower() == raw.lower()), None)
    if found is None:
        raise ValidationError(tr("models.gst.is_not_an_indian_state_or", raw=raw))
    return found


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def normalise_gstin(text: str | None, state: str = "") -> str:
    """'' for empty; otherwise the upper-case GSTIN, or ValidationError for a wrong format, checksum or state code."""
    raw = "".join((text or "").split()).upper()
    if not raw:
        return ""
    if not _GSTIN.fullmatch(raw):
        raise ValidationError(tr("models.gst.a_gstin_has_15_characters_state"))  # fmt: skip
    if gstin_check_char(raw[:14]) != raw[14]:
        raise ValidationError(tr("models.gst.that_gstin_s_check_character_does"))
    if raw[:2] not in STATES.values():
        raise ValidationError(tr("models.gst.is_not_a_gst_state_code", raw=raw[:2]))
    if state and STATES.get(state) != raw[:2]:
        raise ValidationError(tr("models.gst.that_gstin_belongs_to_state_code", raw=raw[:2], state=state, state2=STATES.get(state, '?')))
    return raw


__all__ = ["STATES", "STATE_NAMES", "gstin_check_char", "normalise_gstin", "state_name"]
