"""Cleaning text that comes from uploaded files."""

from __future__ import annotations

import re


def clean_text(value: object) -> str:
    text = "" if value is None else str(value)
    if text.strip().lower() in {"nan", "none", "null", "nat"}:
        return ""
    return re.sub(r"\s+", " ", text).strip()

