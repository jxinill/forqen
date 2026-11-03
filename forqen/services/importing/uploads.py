"""Safe reading of uploaded files. Files are only ever parsed as data — never opened by another
program or executed. Type is checked by extension AND by content signature.

Limits, each with a plain message: file size (MAX_BYTES), Excel workbooks' unpacked size and number of parts (an .xlsx
is a zip archive, so a small file can unpack to gigabytes: a "zip bomb"), PDF pages and PDF reading time. The row
limit for tables is in tables.py (MAX_ROWS) and applies to every import."""

from __future__ import annotations

from forqen.i18n import tr

import io
import logging
import queue
import threading
import zipfile
from pathlib import Path
from typing import Protocol

from forqen.errors import ValidationError

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 60
MAX_PDF_SECONDS = 20.0  # reading a PDF's text stops after this long
MAX_XLSX_UNPACKED_BYTES = 60 * 1024 * 1024  # an Excel file of 10 MB unpacks to at most this
MAX_XLSX_PARTS = 2_000  # files inside the workbook archive
MAX_XLSX_RATIO = 200  # how much any one part may expand (real workbooks stay far below; zip bombs go into the thousands)
EXTENSIONS = (".csv", ".xlsx", ".pdf")
BILL_TYPES = ("jpg", "jpeg", "png", "pdf")  # what the Add from photo box offers; HEIC needs a library this copy does not have
MAX_IMAGE_PIXELS = 50_000_000  # a real photo is well under this; a decompression bomb is not
MAX_BILL_IMAGE_SIDE = 2400  # plenty to read a bill, and a much smaller upload


def validate_upload(file_name: str, data: bytes) -> str:
    """Return the lower-case extension, or raise ValidationError explaining the problem."""
    extension = Path(file_name).suffix.lower()
    if extension not in EXTENSIONS:
        raise ValidationError(tr("services.importing.uploads.upload_a_csv_excel_xlsx_or"))
    if not data:
        raise ValidationError(tr("services.importing.uploads.the_file_is_empty"))
    if len(data) > MAX_BYTES:
        raise ValidationError(tr("services.importing.uploads.the_file_is_larger_than_mb", value=MAX_BYTES // (1024 * 1024)))
    head = data[:8]
    if extension == ".pdf" and not head.startswith(b"%PDF-"):
        raise ValidationError(tr("services.importing.uploads.this_file_is_named_pdf_but"))
    if extension == ".xlsx" and not head.startswith(b"PK\x03\x04"):
        raise ValidationError(tr("services.importing.uploads.this_file_is_named_xlsx_but"))
    if extension == ".csv" and (b"\x00" in data[:4096] or head.startswith((b"%PDF", b"PK\x03\x04", b"MZ"))):
        raise ValidationError(tr("services.importing.uploads.this_file_is_named_csv_but"))
    if extension == ".xlsx":
        check_workbook_archive(data)
    return extension


def validate_bill_upload(file_name: str, data: bytes) -> str:
    """A photo or scanned PDF of a supplier bill: the same size and page limits as other uploads. Returns the lower-case extension."""
    extension = Path(file_name).suffix.lower()
    if extension in (".heic", ".heif"):
        raise ValidationError(tr("services.importing.uploads.heic_photos_cannot_be_read_in"))
    if extension not in (".jpg", ".jpeg", ".png", ".pdf"):
        raise ValidationError(tr("services.importing.uploads.upload_a_photo_jpg_or_png"))
    if not data:
        raise ValidationError(tr("services.importing.uploads.the_file_is_empty"))
    if len(data) > MAX_BYTES:
        raise ValidationError(tr("services.importing.uploads.the_file_is_larger_than_mb", value=MAX_BYTES // (1024 * 1024)))
    if extension == ".pdf":
        if not data[:8].startswith(b"%PDF-"):
            raise ValidationError(tr("services.importing.uploads.this_file_is_named_pdf_but"))
        _check_pdf_pages(data)
    elif extension == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError(tr("services.importing.uploads.this_file_is_named_png_but"))
    elif extension in (".jpg", ".jpeg") and not data.startswith(b"\xff\xd8\xff"):
        raise ValidationError(tr("services.importing.uploads.this_file_is_named_but_is", extension=extension))
    return extension


def _check_pdf_pages(data: bytes) -> None:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        pages = len(PdfReader(io.BytesIO(data)).pages)
    except (PyPdfError, ValueError, OSError, KeyError) as exc:
        raise ValidationError(tr("services.importing.uploads.this_pdf_could_not_be_opened")) from exc
    if pages > MAX_PDF_PAGES:
        raise ValidationError(tr("services.importing.uploads.the_pdf_has_pages_the_limit", pages=pages, MAX_PDF_PAGES=MAX_PDF_PAGES))


def clean_bill_image(data: bytes, extension: str) -> tuple[bytes, str, str]:
    """(bytes, extension, media type) to send and keep. A photo is decoded and written again as a JPG: its metadata, such as where it was
    taken, never leaves this computer. A PDF stays as it is."""
    if extension == ".pdf":
        return data, ".pdf", "application/pdf"
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValidationError(tr("services.importing.uploads.this_photo_is_too_large_in"))
            upright = ImageOps.exif_transpose(image).convert(tr("services.importing.uploads.rgb"))
            upright.thumbnail((MAX_BILL_IMAGE_SIDE, MAX_BILL_IMAGE_SIDE))
            out = io.BytesIO()
            upright.save(out, tr("services.importing.uploads.jpeg"), quality=90)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValidationError(tr("services.importing.uploads.this_photo_could_not_be_opened")) from exc
    return out.getvalue(), ".jpg", "image/jpeg"


def check_workbook_archive(data: bytes) -> None:
    """Refuse an .xlsx whose archive would unpack to far more than a real workbook (a zip bomb), before it is opened."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ValidationError(tr("services.importing.uploads.this_excel_file_is_damaged_and")) from None
    unpacked = sum(p.file_size for p in parts)
    too_dense = any(p.compress_size and p.file_size / p.compress_size > MAX_XLSX_RATIO for p in parts if p.file_size > 1_000_000)
    if len(parts) > MAX_XLSX_PARTS or unpacked > MAX_XLSX_UNPACKED_BYTES or too_dense:
        logger.warning("Refused an Excel file: %d parts, %d bytes unpacked", len(parts), unpacked)
        raise ValidationError(tr("services.importing.uploads.this_excel_file_unpacks_to_far"))  # fmt: skip


class OcrEngine(Protocol):
    """Extension point for scanned PDFs (not implemented yet): returns text per page."""

    def extract_text(self, pdf_bytes: bytes) -> list[str]: ...


def read_pdf_text(data: bytes, ocr: OcrEngine | None = None, *, max_seconds: float = MAX_PDF_SECONDS) -> list[str]:
    """Text per page, keeping the visual layout of columns where possible. Reading stops after `max_seconds`: a
    malformed or hostile PDF can make the reader loop for a very long time."""
    results: queue.Queue = queue.Queue(maxsize=1)

    def work() -> None:
        try:
            results.put(("ok", _read_pdf_pages(data)))
        except BaseException as exc:  # handed back to the caller's thread
            results.put(("error", exc))

    worker = threading.Thread(target=work, name="forqen-pdf-reader", daemon=True)  # abandoned (not killed) on timeout
    worker.start()
    try:
        status, value = results.get(timeout=max_seconds)
    except queue.Empty:
        logger.warning("Stopped reading a PDF after %s s", max_seconds)
        raise ValidationError(tr("services.importing.uploads.this_pdf_took_too_long_to", max_seconds=int(max_seconds))) from None  # fmt: skip
    if status == "error":
        raise value
    pages = value
    if not "".join(pages).strip():
        if ocr is not None:
            return ocr.extract_text(data)
        raise ValidationError(
            tr("services.importing.uploads.this_pdf_has_no_text_layer")
        )
    return pages


def _read_pdf_pages(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:  # pragma: no cover
        raise ValidationError(tr("services.importing.uploads.pdf_support_is_not_installed_run")) from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValidationError(tr("services.importing.uploads.this_pdf_is_password_protected_remove"))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValidationError(tr("services.importing.uploads.this_pdf_has_more_than_pages", MAX_PDF_PAGES=MAX_PDF_PAGES))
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
        raise ValidationError(tr("services.importing.uploads.this_pdf_could_not_be_read")) from None
    return pages
