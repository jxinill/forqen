# Backlog

Known follow-ups, not yet scheduled. Newest first within each section.

## Hosting

- **Priority: high. Switch Gemini to the paid tier before hosting.** On the free tier Google may use what is sent to improve its products; the Privacy page says so and says Forqen will switch before hosting. Update the Privacy page when it does.
- **Backups and deletion.** Deleting a business or an account does not touch backup copies in `data/backups`: migration backups rotate (newest 10), demo-reset backups are never removed. Hosting needs a stated retention period and automatic expiry for every backup, so deleted data is really gone within it.

- **Priority: high. Replace tab-scoped sessions with a secure cookie.** Since Phase 4.0 the sign-in token lives only in the browser tab's Streamlit session (Streamlit can read cookies but not set them), so a reload or a new tab asks the user to sign in again. Mobile browsers reload tabs often, so Owners would be logged out constantly. When Forqen is hosted, have the reverse proxy or web server in front of Streamlit set the session token as an `HttpOnly`, `Secure`, `SameSite` cookie and pass it to the app, which keeps validating it server-side (idle timeout, absolute expiry, logout) exactly as today.

## AI assistant

- **Tool descriptions still say the financial year starts on 1 April.** Since Phase 4.4 each business chooses its financial year start and periods follow it, but the assistant's tool and period descriptions sent to the AI still say "1 April" (changing them changes the recorded baselines). Make the wording follow the business's start month and re-record the baselines.

- **Cash position template (intent 17).** "What is my cash position?" has no template because no read-only assistant tool returns the Home cash card's figures (net cash flow from the Metrics Center's imported figures, bank balance from uploaded statements). Add a read-only Finance tool for them, then a template.
- **The planner prompt still lists Finance and Sales when their tools are not offered.** Since Phase 4.2 a module is described in the prompts only when its tools are offered (`in_every_prompt=False`, the default, used by Inventory and its bridge); Finance, Sales and their bridge keep `in_every_prompt=True` so their recorded prompts stay byte identical. Switch them to the default once the eval shows no effect on routing, and re-record the baselines then.

## Inventory

- **Template matcher and "this week" for other intents.** Weeks and named months are opt-in per intent (Phase 4.2: Inventory usage and the stock-loss question). Other intents (Sales "best products this week", Finance "expenses in August") could opt in once their wording is checked.
- **Link Finance's "Customer or supplier" text to the shared suppliers.** Purchases point at supplier records; Finance stock payments still carry the supplier as free text, like before. Link them by exact name (as migration 8 did for customers), report variants, never merge automatically.
- **Purchases on credit.** Every demo purchase is paid on its date (cash basis). Supplier bills with due dates belong with Finance payables.
- **Recipes.** Selling a dish does not reduce ingredient stock, because Forqen does not know recipes; the difference at each count is shown as "Used between counts". Recipes (ingredients per dish) would let Forqen estimate expected usage and show real wastage.

## Sales and customers

- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd", or names that differ only by capitals or spaces after the invoice-linking migration), moving their invoices and orders to one record, with an audit entry.

## Privacy

- **Restore from an export.** The Phase 4.4 export is for the owner's records and other tools; Forqen cannot import it back. A restore path would make it a real backup.
- **Hand over ownership in one step.** Today an Owner makes another member an Owner (Members page) and then leaves or deletes their account; a guided "hand over this business" flow would be clearer.

- **Redact names in the user's typed question.** Tool results and earlier conversation turns are redacted (earlier turns since Phase 3.2, with the same labels as the tool results, and the leak check scans them). The question being asked is still sent as typed: when name sharing is off, replace customer and supplier names in it with labels before sending, then map the labels back to the real names in the answer shown to the user.
- **Known limits of the AI payload leak check** (`forqen/assistant/core/registry.py`, `leaking_tools`):
  - names shorter than 3 characters are not scanned (they would match ordinary words);
  - a supplier or customer whose name is identical to a category or transaction-type word is not scanned (Finance treats it as business vocabulary);
  - each result's fixed `calculation` text (formulas written in code) is not scanned.

## Design polish

- **Streamlit's own "Page not found" notice on deep links while signed out.** Opening a page address such as `/finance` or `/members` without a session correctly shows Sign in, but Streamlit also shows its own "Page not found … Running the app's main page" notice, because signed out only Sign in and Create account exist. Suppress or replace it with a Forqen message such as "Sign in to open that page" (for example by registering the protected url paths as hidden pages that show Sign in).
- **KPI numbers touch the card edge at around 800px width.** On the Home dashboard, large values such as ₹65,64,940 in the Total revenue and Net profit cards reach the card's edge when the window is about 800px wide. Scale the value font with the card width or let it wrap.

## Tooling

- **Reset tool leaves uploaded document files on disk.** `tools/reset_demo_data.py` deletes the demo businesses' document records (`finance_documents`) but not the stored files under the documents folder. Delete those files too (only for the reset businesses, after the backup), or report them in the dry run.
- **Smart App Control occasionally blocks `pydantic_core` (Gemini SDK).** Cause confirmed 2026-10-13 (`DLL load failed … An Application Control policy has blocked this file`); it cleared by itself after a few minutes. Consider making the Gemini provider's message say the library was blocked rather than "not installed", and keep watching whether it recurs after `google-genai` / `pydantic` upgrades.
