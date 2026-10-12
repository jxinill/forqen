"""Synthetic financial documents for tests and demos. Every name and number is fictional.

Includes a tiny dependency-free PDF writer (Courier text, so columns line up like a real
statement) so PDF extraction can be tested without shipping real bank statements.
"""

from __future__ import annotations

import io

import pandas as pd

BANK_PREAMBLE = [
    ["SAMPLE BANK LTD (synthetic)"],
    ["Statement of Account"],
    ["Account No: XXXXXXXX1234", "IFSC: SMPL0000001"],
    ["Statement period: 01/09/2026 to 30/09/2026"],
    ["Currency: INR"],
    [],
]
BANK_HEADER = ["Txn Date", "Narration", "Chq/Ref No", "Withdrawal Amt", "Deposit Amt", "Closing Balance"]
BANK_ROWS = [
    ["01/09/2026", "Opening Balance", "", "", "", "50,000.00"],
    ["02/09/2026", "UPI/ALPHA RETAIL/sale payment", "UPI001", "", "25,000.00", "75,000.00"],
    ["03/09/2026", "NEFT/SAMPLE LANDLORD/rent sep", "NEFT01", "18,000.00", "", "57,000.00"],
    ["05/09/2026", "SALARY SEP STAFF", "", "40,000.00", "", "17,000.00"],
    ["08/09/2026", "LOAN DISBURSAL SAMPLE BANK", "LN001", "", "1,00,000.00", "1,17,000.00"],
    ["10/09/2026", "SELF TRANSFER TO SAVINGS A/C", "", "20,000.00", "", "97,000.00"],
    ["12/09/2026", "GST PAYMENT CHALLAN", "GST01", "9,000.00", "", "88,000.00"],
    ["15/09/2026", "UPI/BETA TRADERS/order 12", "UPI002", "", "32,500.50", "1,20,500.50"],
    ["18/09/2026", "BANK CHARGES", "", "236.00", "", "1,20,264.50"],
    ["20/09/2026", "REFUND REVERSAL ALPHA RETAIL", "UPI003", "2,000.00", "", "1,18,264.50"],
    ["30/09/2026", "Closing Balance", "", "", "", "1,18,264.50"],
]


def bank_statement_csv(rows: list[list[str]] | None = None) -> bytes:
    buffer = io.StringIO()
    for row in [*BANK_PREAMBLE, BANK_HEADER, *(rows or BANK_ROWS)]:
        buffer.write(",".join(f'"{c}"' if "," in c else c for c in row) + "\n")
    return buffer.getvalue().encode("utf-8")


def bank_statement_xlsx() -> bytes:
    buffer = io.BytesIO()
    grid = [*(r + [""] * (6 - len(r)) for r in BANK_PREAMBLE), BANK_HEADER, *BANK_ROWS]
    pd.DataFrame(grid).to_excel(buffer, header=False, index=False, engine="openpyxl")
    return buffer.getvalue()


def signed_amount_csv() -> bytes:
    """A transaction export with one signed amount column and a currency column."""
    return (
        "Date,Description,Amount,Currency,Category\n"
        "2026-09-02,Card payment office supplies,-1250.00,INR,Office\n"
        "2026-09-04,Client payment ALPHA,15000.00,INR,Sales\n"
        "2026-09-04,Client payment ALPHA,15000.00,INR,Sales\n"
        "2026-09-06,Hosting renewal,-3999.00,USD,Software\n"
        "2026-09-07,Unknown,abc,INR,\n"
    ).encode()


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_pdf(lines: list[str], *, pages: int = 1) -> bytes:
    """A minimal valid PDF with Courier text lines (no images, no scripts)."""
    per_page = max(1, -(-len(lines) // pages))
    chunks = [lines[i : i + per_page] for i in range(0, len(lines), per_page)] or [[]]
    objects: list[bytes] = []
    page_ids = [3 + 2 * i for i in range(len(chunks))]
    font_id = 3 + 2 * len(chunks)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {len(chunks)} >>".encode())
    for index, chunk in enumerate(chunks):
        content_id = page_ids[index] + 1
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Contents {content_id} 0 R "
                       f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode())  # fmt: skip
        body = "BT /F1 8 Tf 10 TL 30 570 Td " + " ".join(f"({_pdf_escape(line)}) Tj T*" for line in chunk) + " ET"
        stream = body.encode("latin-1", "replace")
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


BANK_PDF_LINES = [
    "SAMPLE BANK LTD (synthetic)                 STATEMENT OF ACCOUNT",
    "Account No: XXXXXXXX1234      IFSC: SMPL0000001",
    "Statement Period: 01/09/2026 to 30/09/2026        Currency: INR",
    "Opening Balance: 50,000.00",
    "Date        Narration                              Withdrawal      Deposit      Balance",
    "02/09/2026  UPI/ALPHA RETAIL/sale payment                          25,000.00    75,000.00",
    "03/09/2026  NEFT/SAMPLE LANDLORD/rent                18,000.00                  57,000.00",
    "05/09/2026  SALARY SEP STAFF                         40,000.00                  17,000.00",
    "            (monthly payroll batch 9)",
    "15/09/2026  UPI/BETA TRADERS/order 12                              32,500.50    49,500.50",
    "18/09/2026  BANK CHARGES                                236.00                  49,264.50",
    "Closing Balance: 49,264.50",
    "Page 1 of 1",
]

PNL_PDF_LINES = [
    "SAMPLE TRADERS (synthetic)",
    "Statement of Profit and Loss for the period 01/04/2026 to 30/09/2026",
    "Particulars                                   Amount (INR)",
    "Revenue from operations                       12,40,000.00",
    "Cost of goods sold                             7,10,000.00",
    "Gross profit                                   5,30,000.00",
    "Total expenses                                 3,95,000.00",
    "Net profit                                     1,35,000.00",
]


def bank_statement_pdf(lines: list[str] | None = None) -> bytes:
    return text_pdf(lines or BANK_PDF_LINES)


def empty_pdf() -> bytes:
    """Like a scanned statement: valid PDF, no text layer."""
    return text_pdf([])
