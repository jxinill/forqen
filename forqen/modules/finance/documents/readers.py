"""Safe reading of uploaded files. Files are only ever parsed as data — never opened by another
program or executed. Type is checked by extension AND by content signature."""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Protocol

from forqen.errors import ValidationError

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 60
EXTENSIONS = (".csv", ".xlsx", ".pdf")


def validate_upload(file_name: str, data: bytes) -> str:
    """Return the lower-case extension, or raise ValidationError explaining the problem."""
    extension = Path(file_name).suffix.lower()
    if extension not in EXTENSIONS:
        raise ValidationError("Upload a CSV, Excel (.xlsx) or PDF file.")
    if not data:
        raise ValidationError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ValidationError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    head = data[:8]
    if extension == ".pdf" and not head.startswith(b"%PDF-"):
        raise ValidationError("This file is named .pdf but is not a PDF document.")
    if extension == ".xlsx" and not head.startswith(b"PK\x03\x04"):
        raise ValidationError("This file is named .xlsx but is not an Excel workbook.")
    if extension == ".csv" and (b"\x00" in data[:4096] or head.startswith((b"%PDF", b"PK\x03\x04", b"MZ"))):
        raise ValidationError("This file is named .csv but does not contain plain text.")
    return extension


class OcrEngine(Protocol):
    """Extension point for scanned PDFs (not implemented yet): returns text per page."""

    def extract_text(self, pdf_bytes: bytes) -> list[str]: ...


def read_pdf_text(data: bytes, ocr: OcrEngine | None = None) -> list[str]:
    """Text per page, keeping the visual layout of columns where possible."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:  # pragma: no cover
        raise ValidationError("PDF support is not installed. Run: pip install -r requirements.txt") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValidationError("This PDF is password-protected. Remove the password and upload it again.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValidationError(f"This PDF has more than {MAX_PDF_PAGES} pages. Upload one statement period at a time.")
        pages = []
        for page in reader.pages:
            try:
                text = page.extract_text(extraction_mode="layout") or ""
            except Exception:  # some PDFs fail in layout mode; plain mode still works
                text = page.extract_text() or ""
            pages.append(text)
    except ValidationError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        logger.warning("Unreadable PDF: %s", type(exc).__name__)
        raise ValidationError("This PDF could not be read. It may be damaged.") from None

    if not "".join(pages).strip():
        if ocr is not None:
            return ocr.extract_text(data)
        raise ValidationError(
            "This PDF has no text layer (it looks scanned or photographed). Scanned documents need OCR, which "
            "Forqen does not support yet. Download a digital statement from your bank, or upload a CSV/Excel export."
        )
    return pages
