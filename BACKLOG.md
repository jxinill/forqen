# Backlog

Known follow-ups, not yet scheduled. Newest first within each section.

## AI assistant

- **No AI routing pulls in unrelated Finance tools (priority: high).** In no AI mode, Sales questions containing words such as "customers" or "why" also match Finance routes (for example `finance.get_revenue_breakdown`, `finance.compare_periods`), so the verified-figures answer is noisy. Replace the per-rule keyword matching in `forqen/assistant/core/router.py` with a proper router that scores each module against the question and calls tools only from the best-matching module (or modules, for a genuinely cross-module question). High priority because no AI mode is what users see whenever the AI provider is down.
- **Provider resilience: retry with backoff and an optional fallback model.** Gemini returned 503/504 repeatedly on 12 and 13 October 2026. Add retry with exponential backoff and jitter for transient errors (503, 504, timeouts; not 400/401/403) in the provider abstraction (`forqen/ai`), within a total time limit, and an optional fallback model setting (for example `FORQEN_AI_FALLBACK_MODEL`) tried after retries run out. Record which model answered; keep the verified-figures fallback as the last step.

## Sales and customers

- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd", or names that differ only by capitals or spaces after the invoice-linking migration), moving their invoices and orders to one record, with an audit entry.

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
- **Smart App Control occasionally blocks `pydantic_core` (Gemini SDK).** Cause confirmed 2026-10-13 (`DLL load failed … An Application Control policy has blocked this file`); it cleared by itself after a few minutes. Consider making the Gemini provider's message say the library was blocked rather than "not installed", and keep watching whether it recurs after `google-genai` / `pydantic` upgrades.
