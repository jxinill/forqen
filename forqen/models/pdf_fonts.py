"""The fonts Forqen's PDFs use: Noto Sans (static/fonts), which has the rupee sign."""

from __future__ import annotations

from forqen.i18n import lt, tr

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from forqen.config import PROJECT_ROOT

FONT, BOLD = "NotoSans", "NotoSans-Bold"
_registered = False


def register_fonts() -> None:
    global _registered
    if not _registered:
        folder = PROJECT_ROOT / "static" / "fonts"
        pdfmetrics.registerFont(TTFont(FONT, str(folder / "NotoSans-Regular.ttf")))
        pdfmetrics.registerFont(TTFont(BOLD, str(folder / "NotoSans-Bold.ttf")))
        _registered = True


__all__ = ["BOLD", "FONT", "register_fonts"]
