# Backlog

Known follow-ups, not yet scheduled. Newest first within each section.

## Hosting

- **Priority: high. Replace tab-scoped sessions with a secure cookie.** Since Phase 4.0 the sign-in token lives only in the browser tab's Streamlit session (Streamlit can read cookies but not set them), so a reload or a new tab asks the user to sign in again. Mobile browsers reload tabs often, so Owners would be logged out constantly. When Forqen is hosted, have the reverse proxy or web server in front of Streamlit set the session token as an `HttpOnly`, `Secure`, `SameSite` cookie and pass it to the app, which keeps validating it server-side (idle timeout, absolute expiry, logout) exactly as today.

## AI assistant

- **Cash position template (intent 17).** "What is my cash position?" has no template because no read-only assistant tool returns the Home cash card's figures (net cash flow from the Metrics Center's imported figures, bank balance from uploaded statements). Add a read-only Finance tool for them, then a template.
- **The planner prompt still lists every module when its tools are preselected.** Phase 3.2 offers the planner only the relevant modules' tools but keeps the prompt's "Areas you can look into" list unchanged, so existing AI answers stayed identical apart from the tool list. Consider listing only the selected modules once the eval shows no effect on routing.

## Inventory

- **Inventory tools for the AI assistant (Phase 4.2).** Phase 4.1 has no assistant tools: questions about stock are not answered yet.
- **Link Finance's "Customer or supplier" text to the shared suppliers.** Purchases point at supplier records; Finance stock payments still carry the supplier as free text, like before. Link them by exact name (as migration 8 did for customers), report variants, never merge automatically.
- **Purchases on credit.** Every demo purchase is paid on its date (cash basis). Supplier bills with due dates belong with Finance payables.
- **Recipes.** Selling a dish does not reduce ingredient stock, because Forqen does not know recipes; the difference at each count is shown as "Used between counts". Recipes (ingredients per dish) would let Forqen estimate expected usage and show real wastage.
- **Sales still writes a Finance table.** `SalesRepository.delete_batch` clears `finance_invoices.order_id` directly (Phase 3.0). Move it behind a port like `services/sold_quantities.py`, then add a general guard that no module's SQL names another module's tables.

## Sales and customers

- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd", or names that differ only by capitals or spaces after the invoice-linking migration), moving their invoices and orders to one record, with an audit entry.

## Privacy

- **Redact names in the user's typed question.** Tool results and earlier conversation turns are redacted (earlier turns since Phase 3.2, with the same labels as the tool results, and the leak check scans them). The question being asked is still sent as typed: when name sharing is off, replace customer and supplier names in it with labels before sending, then map the labels back to the real names in the answer shown to the user.
- **Known limits of the AI payload leak check** (`forqen/assistant/core/registry.py`, `leaking_tools`):
  - names shorter than 3 characters are not scanned (they would match ordinary words);
  - a supplier or customer whose name is identical to a category or transaction-type word is not scanned (Finance treats it as business vocabulary);
  - each result's fixed `calculation` text (formulas written in code) is not scanned.

## Design polish

- **Streamlit's own "Page not found" notice on deep links while signed out.** Opening a page address such as `/finance` or `/members` without a session correctly shows Sign in, but Streamlit also shows its own "Page not found … Running the app's main page" notice, because signed out only Sign in and Create account exist. Suppress or replace it with a Forqen message such as "Sign in to open that page" (for example by registering the protected url paths as hidden pages that show Sign in).
- **KPI numbers touch the card edge at around 800px width.** On the Home dashboard, large values such as ₹65,64,940 in the Total revenue and Net profit cards reach the card's edge when the window is about 800px wide. Scale the value font with the card width or let it wrap.

## Finance

- **Return Decimal natively from the calculations.** `profit_margin_pct` (and other percentages) are floats today; the Finance assistant plugin converts them with `Decimal(str(value))` at the boundary (`_decimal()` in `forqen/modules/finance/assistant_plugin.py`, marked TODO). Change the calculations to return `Decimal`, then remove that conversion.

## Tooling

- **Reset tool leaves uploaded document files on disk.** `tools/reset_demo_data.py` deletes the demo businesses' document records (`finance_documents`) but not the stored files under the documents folder. Delete those files too (only for the reset businesses, after the backup), or report them in the dry run.
- **Smart App Control occasionally blocks `pydantic_core` (Gemini SDK).** Cause confirmed 2026-10-13 (`DLL load failed … An Application Control policy has blocked this file`); it cleared by itself after a few minutes. Consider making the Gemini provider's message say the library was blocked rather than "not installed", and keep watching whether it recurs after `google-genai` / `pydantic` upgrades.
