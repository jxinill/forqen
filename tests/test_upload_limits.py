"""Upload limits: file size, rows, an Excel file's unpacked size (zip bombs), PDF pages and PDF reading time. Each is
refused with a plain message before the file can use much memory or time."""

from __future__ import annotations

import io
import time
import zipfile

import pytest

from forqen.errors import ValidationError
from forqen.services.importing import uploads
from forqen.services.importing.tables import MAX_FILE_BYTES, MAX_ROWS, read_table
from forqen.services.importing.uploads import MAX_PDF_PAGES, read_pdf_text, validate_upload


def workbook(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def pdf(pages: int) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_file_over_the_size_limit_is_refused():
    with pytest.raises(ValidationError, match="larger than 10 MB"):
        read_table(b"Date,Amount\n" + b"01/09/2026,1\n" * (MAX_FILE_BYTES // 12 + 1), "big.csv")
    with pytest.raises(ValidationError, match="larger than 10 MB"):
        validate_upload("big.pdf", b"%PDF-" + b"0" * MAX_FILE_BYTES)


def test_a_file_with_too_many_rows_is_refused():
    rows = "".join(f"01/09/2026,Row {i},{i}\n" for i in range(MAX_ROWS + 1))
    with pytest.raises(ValidationError, match="The limit is 10,000 rows"):
        read_table(("Date,Description,Amount\n" + rows).encode(), "many.csv")


def test_an_excel_zip_bomb_is_refused_before_it_is_opened(monkeypatch):
    opened = []
    monkeypatch.setattr("pandas.ExcelFile", lambda *a, **k: opened.append(1))
    bomb = workbook({"[Content_Types].xml": b"<Types/>", "xl/worksheets/sheet1.xml": b"\0" * (70 * 1024 * 1024)})
    assert len(bomb) < 1024 * 1024  # small on disk, 70 MB unpacked
    for reader in (lambda: read_table(bomb, "bomb.xlsx"), lambda: validate_upload("bomb.xlsx", bomb)):
        with pytest.raises(ValidationError, match="unpacks to far more data than a normal workbook"):
            reader()
    assert opened == []  # refused before pandas or openpyxl saw it


def test_an_excel_file_with_a_dense_part_or_too_many_parts_is_refused():
    dense = workbook({"xl/worksheets/sheet1.xml": b"\0" * (5 * 1024 * 1024)})  # 5 MB of zeros: ~1000x, no real sheet does that
    many = workbook({f"xl/media/{i}.xml": b"x" for i in range(uploads.MAX_XLSX_PARTS + 1)})
    for data in (dense, many):
        with pytest.raises(ValidationError, match="unpacks to far more data"):
            validate_upload("x.xlsx", data)


def test_a_damaged_or_disguised_excel_file_gets_a_plain_message():
    with pytest.raises(ValidationError, match="damaged"):
        validate_upload("x.xlsx", b"PK\x03\x04" + b"not a zip at all")
    with pytest.raises(ValidationError, match="not an Excel workbook"):
        read_table(b"Date,Amount\n01/09/2026,1\n", "renamed.xlsx")
    with pytest.raises(ValidationError, match="not contain plain text"):
        read_table(b"PK\x03\x04 a workbook renamed to csv", "renamed.csv")


def test_a_real_excel_file_still_imports():
    import pandas as pd

    out = io.BytesIO()
    pd.DataFrame({"Date": ["01/09/2026"], "Amount": ["1000"]}).to_excel(out, index=False)
    assert read_table(out.getvalue(), "fine.xlsx").columns == ["Date", "Amount"]


def test_a_pdf_with_too_many_pages_is_refused():
    with pytest.raises(ValidationError, match=f"more than {MAX_PDF_PAGES} pages"):
        read_pdf_text(pdf(MAX_PDF_PAGES + 1))


def test_reading_a_pdf_stops_after_the_time_limit(monkeypatch):
    monkeypatch.setattr(uploads, "_read_pdf_pages", lambda data: time.sleep(3) or ["text"])
    started = time.monotonic()
    with pytest.raises(ValidationError, match="took too long to read"):
        read_pdf_text(b"%PDF-1.4", max_seconds=0.3)
    assert time.monotonic() - started < 2


def test_a_damaged_pdf_gets_a_plain_message():
    with pytest.raises(ValidationError, match="could not be read"):
        read_pdf_text(b"%PDF-1.4 this is not really a pdf")
