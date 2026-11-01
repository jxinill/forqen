"""The languages Forqen writes messages in."""

from __future__ import annotations

from enum import StrEnum


class Language(StrEnum):
    ENGLISH = "en"
    HINDI = "hi"
    HINGLISH = "hi_latn"
    GUJARATI = "gu"

    @property
    def label(self) -> str:
        return {"en": "English", "hi": "हिन्दी (Hindi)", "hi_latn": "Hinglish", "gu": "ગુજરાતી (Gujarati)"}[self.value]


__all__ = ["Language"]
