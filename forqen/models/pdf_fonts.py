"""The fonts Forqen's PDFs use: Noto Sans (static/fonts) for Latin and the rupee sign, Noto Sans Devanagari and Gujarati for
Hindi and Gujarati, shaped by HarfBuzz (uharfbuzz) so that vowel signs and joined letters come out right.

A shaped word no longer holds its letters in reading order, so a PDF's usual per-glyph text map cannot give them back. Each
shaped run therefore also carries the original words as /ActualText, the PDF standard's answer: that is what copying and
searching use, and `pdf_text` reads it."""

from __future__ import annotations

import io
import logging
import re
from xml.sax.saxutils import escape

from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase import ttfonts as _ttfonts_module
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, uharfbuzz
from reportlab.pdfgen.textobject import PDFTextObject
from reportlab.platypus import Paragraph
from reportlab.platypus import paragraph as _paragraph_module

from forqen.config import PROJECT_ROOT
from forqen.i18n import DEFAULT_LANGUAGE, LANGUAGES

logger = logging.getLogger(__name__)
FONT, BOLD = "NotoSans", "NotoSans-Bold"
DEVANAGARI, DEVANAGARI_BOLD = "NotoDevanagari", "NotoDevanagari-Bold"
GUJARATI, GUJARATI_BOLD = "NotoGujarati", "NotoGujarati-Bold"
_INDIAN = re.compile("[ऀ-ॿ઀-૿]")
_ACTUAL = re.compile(rb"/ActualText <FEFF([0-9A-F]+)>")
_MAX_REMEMBERED = 20_000
_registered = False
_originals: dict[tuple[str, str], str] = {}  # (font, shaped word) -> the word as written


def shaping_available() -> bool:
    """False when uharfbuzz could not load on this machine: documents then stay in English."""
    return uharfbuzz is not None


def pdf_language(language: str | None) -> str:
    """The language a document can actually be written in."""
    if language not in LANGUAGES or language == DEFAULT_LANGUAGE:
        return DEFAULT_LANGUAGE
    if shaping_available():
        return language
    logger.warning("uharfbuzz is not available, so this document stays in English.")
    return DEFAULT_LANGUAGE


def _keep_original_words() -> None:
    """ReportLab's two steps around shaping: remember each word as written, and write it beside the shaped glyphs."""
    shape_word = _paragraph_module.shapeFragWord
    format_text = PDFTextObject._formatText

    def shaping(word, *args, **kwargs):
        shaped = shape_word(word, *args, **kwargs)
        if len(_originals) > _MAX_REMEMBERED:
            _originals.clear()
        for (_, written), (frag, result) in zip(word[1:], shaped[1:], strict=False):
            if isinstance(result, ShapedStr) and not isinstance(written, ShapedStr):  # a table lays a paragraph out twice
                _originals[(frag.fontName, str(result))] = written
        return shaped

    def formatting(self, text):
        code = format_text(self, text)
        font = getattr(self, "_fontname", "")
        words = str(text).split(" ")
        if not any((font, w) in _originals for w in words):
            return code
        actual = " ".join(_originals.get((font, w), w) for w in words)
        return f"/Span <</ActualText <FEFF{actual.encode('utf-16-be').hex().upper()}>>> BDC {code} EMC"

    _paragraph_module.shapeFragWord = shaping
    _ttfonts_module.shapeFragWord = shaping  # shapeStr, for a paragraph in one font, calls it from there
    PDFTextObject._formatText = formatting


def register_fonts() -> None:
    global _registered
    if not _registered:
        folder = PROJECT_ROOT / "static" / "fonts"
        pdfmetrics.registerFont(TTFont(FONT, str(folder / "NotoSans-Regular.ttf")))
        pdfmetrics.registerFont(TTFont(BOLD, str(folder / "NotoSans-Bold.ttf")))
        if shaping_available():
            for name, file in ((DEVANAGARI, "NotoSansDevanagari.ttf"), (DEVANAGARI_BOLD, "NotoSansDevanagari-Bold.ttf"),
                               (GUJARATI, "NotoSansGujarati.ttf"), (GUJARATI_BOLD, "NotoSansGujarati-Bold.ttf")):  # fmt: skip
                pdfmetrics.registerFont(TTFont(name, str(folder / file), shapable=True))
            _keep_original_words()
        _registered = True


def _font_of(ch: str, bold: bool) -> str:
    if "ऀ" <= ch <= "ॿ":
        return DEVANAGARI_BOLD if bold else DEVANAGARI
    if "઀" <= ch <= "૿":
        return GUJARATI_BOLD if bold else GUJARATI
    return BOLD if bold else FONT


def _markup(text: str, bold: bool) -> str:
    """Text as Paragraph markup, one font per word: a word split across fonts shapes wrongly ("तारीख:" or "CAને"), and the Indian
    fonts have Latin letters, digits, punctuation and the rupee sign too. A word with no letters of its own (":", "—") stays with
    what came before it."""
    runs: list[list[str]] = []
    for word in re.split(r"(\s+)", text):
        if not word:
            continue
        indian = _INDIAN.search(word)
        if indian:
            font = _font_of(indian[0], bold)
        elif runs and not re.search(r"[^\W_]", word):
            font = runs[-1][0]
        else:
            font = BOLD if bold else FONT
        if runs and runs[-1][0] == font:
            runs[-1][1] += word
        else:
            runs.append([font, word])
    return "".join(f'<font name="{font}">{escape(run)}</font>' for font, run in runs)


def pdf_paragraph(text: str, *, size: float = 9, bold: bool = False, color=None, align: int = 0, leading: float | None = None) -> Paragraph:
    """A paragraph of any mix of Latin, Hindi and Gujarati. English comes out exactly as a plain Paragraph."""
    indian = bool(_INDIAN.search(text)) and shaping_available()
    extra = {"textColor": color} if color is not None else {}
    style = ParagraphStyle("s", fontName=BOLD if bold else FONT, fontSize=size, leading=leading or size * (1.55 if indian else 1.35), alignment=align,
                           shaping=1 if indian else 0, **extra)  # fmt: skip
    if not indian:
        return Paragraph(escape(text).replace("\n", "<br/>"), style)
    return Paragraph("<br/>".join(_markup(line, bold) for line in text.split("\n")), style)


def pdf_text(pdf: bytes) -> str:
    """A PDF's text as a reader gets it: plain text, then the /ActualText of its shaped runs. For checks and tests."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(pdf))
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
        contents = page["/Contents"].get_object()  # as written: pypdf's parsed form rewrites the hex strings
        for stream in contents if isinstance(contents, list) else [contents]:
            parts += [bytes.fromhex(found.decode()).decode("utf-16-be") for found in _ACTUAL.findall(stream.get_object().get_data())]
    return "\n".join(parts)


__all__ = ["BOLD", "DEVANAGARI", "FONT", "GUJARATI", "pdf_language", "pdf_paragraph", "pdf_text", "register_fonts", "shaping_available"]
