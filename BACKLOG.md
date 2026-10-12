# Backlog

Known follow-ups, not yet scheduled. Newest first within each section.

## Sales and customers

- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd", or names that differ only by capitals or spaces after the invoice-linking migration), moving their invoices and orders to one record, with an audit entry.
- **Move generic file reading out of Finance.** The Sales importer reuses `read_table`, `parse_date` and `parse_amount` from `forqen/modules/finance`. Move these to a shared import helper so modules do not depend on each other's files.

## Privacy

- **Redact names in the user's typed question.** Today only tool results are redacted. When name sharing is off, replace customer and supplier names in the user's question (and earlier conversation turns) with labels before sending to the AI, then map the labels back to the real names in the answer shown to the user.
- **Known limits of the AI payload leak check** (`forqen/assistant/core/registry.py`, `leaking_tools`):
  - names shorter than 3 characters are not scanned (they would match ordinary words);
  - a supplier or customer whose name is identical to a category or transaction-type word is not scanned (Finance treats it as business vocabulary);
  - each result's fixed `calculation` text (formulas written in code) is not scanned.

## UI

- **KPI numbers touch the card edge at around 800px width.** On the Home dashboard, large values such as ₹65,64,940 in the Total revenue and Net profit cards reach the card's edge when the window is about 800px wide. Scale the value font with the card width or let it wrap.

## Finance

- **Return Decimal natively from the calculations.** `profit_margin_pct` (and other percentages) are floats today; the Finance assistant plugin converts them with `Decimal(str(value))` at the boundary (`_decimal()` in `forqen/modules/finance/assistant_plugin.py`, marked TODO). Change the calculations to return `Decimal`, then remove that conversion.

## Tooling

- **Reset tool leaves uploaded document files on disk.** `tools/reset_demo_data.py` deletes the demo businesses' document records (`finance_documents`) but not the stored files under the documents folder. Delete those files too (only for the reset businesses, after the backup), or report them in the dry run.
- **Intermittent pytest collection error in `tests/assistant/test_gemini_provider.py`.** Seen once (2026-10-12) on the first run after the machine was idle; reruns pass. Suspected Windows Smart App Control scanning compiled packages on first import (unconfirmed). If it recurs, save the full output to `logs/` and investigate (see README → Known issues).
