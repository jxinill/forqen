"""The ForQen logo on every PDF the app makes (invoices, quotations, payslips, the CA pack): a small mark and the word at
the foot of each page, in grey so a business's own letterhead stays the main brand. One function for all three makers."""

from __future__ import annotations

from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm

from forqen.config import PROJECT_ROOT

MARK = PROJECT_ROOT / "assets" / "brand" / "forqen-logo-mark-light.png"  # the same file as the browser tab (design/brand.py)
WORD = "ForQen"
GREY = HexColor("#8A8F98")


def brand_footer(canvas, doc) -> None:
    """Page callback for SimpleDocTemplate.build(onFirstPage=..., onLaterPages=...): the mark and "ForQen", bottom right."""
    from .pdf_fonts import FONT

    size, word = 3.6 * mm, 7
    right = doc.pagesize[0] - doc.rightMargin
    y = 6 * mm
    canvas.saveState()
    width = canvas.stringWidth(WORD, FONT, word)
    canvas.setFillColor(GREY)
    canvas.setFont(FONT, word)
    canvas.drawRightString(right, y + 0.9 * mm, WORD)
    if MARK.exists():
        canvas.drawImage(str(MARK), right - width - size - 1.5 * mm, y, size, size, mask="auto")
    canvas.restoreState()


__all__ = ["brand_footer"]
