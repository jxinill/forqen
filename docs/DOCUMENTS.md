# Uploading financial documents

**Finance AI → Documents & imports**, or the attach (+) button in the Home chat.

## Supported files

| File | How it is read |
|---|---|
| CSV, Excel (.xlsx) | Built-in parser. Finds the header row even below account details, and maps columns automatically; you can change the mapping |
| Text-based PDF | Built-in parser using `pypdf`. Reads the layout line by line and joins multi-line narrations |
| Scanned PDF | **Not supported yet.** There's a hook for OCR (`OcrEngine` in `documents/readers.py`); for now, download a digital statement or a CSV export |

Files are checked by extension **and** content, so a renamed executable or fake PDF is rejected. The limit is 10 MB, and 60 pages for PDFs. Password-protected PDFs are refused with an explanation.

## 1. Identifying the document

Detected types: **bank statement, transaction export, profit and loss statement, expense report, sales report, or other**. The reasons are shown (for example "has opening/closing balances", "has a running balance column"), and you can change the type. A document isn't treated as a bank statement just because it contains dates and amounts. With weak evidence it's classed as *Other*, with low confidence.

## 2. Extracting the data

Fields extracted where present: date, description (kept exactly as written), debit, credit, amount, currency, category, counterparty, reference, balance, and source location ("Row 12", "Page 1, line 7").

Money **in or out** is decided only from evidence:
- separate debit and credit columns;
- a Dr/Cr column;
- a minus sign, when the file uses a sign convention;
- for PDFs, the change in the running balance.

If none of these exist, the row is marked "Unclear" for you to decide. Missing values stay blank, never zero.

**Profit and loss statements** report totals, not transactions. Their figures are shown and can be saved for reference, and the AI can quote them as reported. They are **not** added to transactions, which would double-count.

## 3. Validation

- Dates and amounts are checked: invalid, future and zero values are caught.
- Rows with both a debit and a credit are flagged.
- **Balance reconciliation:** opening balance + money in − money out = closing balance, with any difference shown.
- **Swapped columns:** if the running balance moves the opposite way on most rows, you're warned, and "Swap money in and money out" fixes it.
- **Currency** is detected from a column, codes or symbols. Non-INR or mixed-currency documents are blocked, because ForQen does not convert. If no currency is stated, you must confirm it is INR.
- **Period:** a stated period is preferred; rows outside it are flagged.
- **Classification proposals:**
  - loans, transfers, owner money, tax and refunds are never proposed as revenue or expenses;
  - keyword guesses (salary, rent, bank charges, utilities, ads) are marked **Check classification**;
  - anything unclear becomes **Uncategorised money in/out**, which is kept out of profit until you classify it.
- **Duplicates:**
  - rows already imported: matched by a fingerprint of date, amount, direction, original description, reference and occurrence. This doesn't depend on the type you choose, so re-classifying never breaks it;
  - identical rows within the file;
  - the **same money from another source**: same date, amount and direction as an existing transaction, for example a PDF and a CSV of the same account.

Invalid rows are never dropped: every row stays in the table with its problem explained.

## 4. Review and confirm

The review screen shows:
- the document type, reporting period, currency and record count;
- total money in and out, and opening/closing balances with the reconciliation result;
- counts for each status, plus every warning;
- an editable table where you can correct cells, change types or untick rows.

Nothing is saved until you tick **"I have reviewed these records…"** and press **Import**.

## 5. Import

Approved records are saved in one database transaction, with:
- `source = document`;
- a link to the document record (`finance_documents`);
- the original description and source location.

The original file is stored privately at `data/documents/<business>/<sha256>.<ext>`. That folder is git-ignored and local, and the file is named by its hash. The Finance overview, charts, Transactions, Metrics Center (imported-records mode) and the AI assistant all read the same table, so they update straight away.

Unclassified movements appear under **Transactions → Classify bank movements**. The direction of money can't be flipped, and every change is in the activity log.

## Optional AI help (consent required)

- **Interpret the PDF layout with AI** sends up to 12,000 characters of document text. Every amount and date the AI returns is checked against the text; anything not found is flagged and **left unticked**.
- **Suggest categories with AI** sends descriptions and money in/out only, with no amounts or balances. Only types valid for the row's direction are accepted, and suggestions are marked for checking.
