# Backlog

Known follow-ups, not yet scheduled. Newest first within each section.

## AI assistant

- **Cash position template (intent 17).** "What is my cash position?" has no template because no read-only assistant tool returns the Home cash card's figures (net cash flow from the Metrics Center's imported figures, bank balance from uploaded statements). Add a read-only Finance tool for them, then a template.
- **The planner prompt still lists every module when its tools are preselected.** Phase 3.2 offers the planner only the relevant modules' tools but keeps the prompt's "Areas you can look into" list unchanged, so existing AI answers stayed identical apart from the tool list. Consider listing only the selected modules once the eval shows no effect on routing.

## Sales and customers

- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd", or names that differ only by capitals or spaces after the invoice-linking migration), moving their invoices and orders to one record, with an audit entry.

## Privacy

- **Redact names in the user's typed question.** Tool results and earlier conversation turns are redacted (earlier turns since Phase 3.2, with the same labels as the tool results, and the leak check scans them). The question being asked is still sent as typed: when name sharing is off, replace customer and supplier names in it with labels before sending, then map the labels back to the real names in the answer shown to the user.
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
- **Smart App Control occasionally blocks `pydantic_core` (Gemini SDK).** Cause confirmed 2026-10-13 (`DLL load failed … An Application Control policy has blocked this file`); it cleared by itself after a few minutes. Consider making the Gemini provider's message say the library was blocked rather than "not installed", and keep watching whether it recurs after `google-genai` / `pydantic` upgrades.
