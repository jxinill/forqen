# Backlog

Known follow-ups, sorted by when they are needed. Newest first within each section.

## Before hosting

Forqen must not hold real customers' data on a server until each of these is done.

- **Replace tab-scoped sessions with a secure cookie.** The sign-in token lives only in the browser tab's Streamlit session (Streamlit can read cookies but not set them), so a reload or a new tab asks the user to sign in again; mobile browsers reload tabs often. Have the reverse proxy or web server in front of Streamlit set the session token as an `HttpOnly`, `Secure`, `SameSite` cookie and pass it to the app, which keeps validating it server-side (idle timeout, absolute expiry, logout) exactly as today.
- **HTTPS, and the rate limits at the proxy as well.** The sign-in and sign-up limits (Phase 4.5) live in the app's memory: they cover one app process and start again when the app restarts. A hosted Forqen needs HTTPS and the same limits per client address at the reverse proxy.
- **Switch Gemini to the paid tier.** On the free tier Google may use what is sent to improve its products and people may read it; the Privacy page says Forqen will switch before real customers' data is used. Update the Privacy page when it does.
- **Encrypt the database and stored documents, and keep backups off the machine.** Backups are rotated (7 days and 4 weeks, Phase 4.5) but they sit next to the database. Copy them to separate, encrypted storage on a schedule, and state their retention on the Privacy page.
- **Run the backup tool on a schedule.** `tools/backup_db.py` exists; nothing runs it automatically yet (Windows Task Scheduler locally, a cron job or the host's scheduler when hosted).
- **A data-processing agreement and privacy review** for the AI provider, and a check of the Privacy page's wording by someone qualified.
- **Memory for the records kept between page runs.** `forqen/data/recent.py` keeps the six most recently used loads (a busy business's three years of transactions is about 100 MB in memory). With many businesses on one server, lower `MAX_KEPT` or move the figures to SQL aggregates (see Version 1.1).

## Roadmap

In this order. Each phase is its own branch and release.

Done:

- **5.1 Question logging and feedback** (v1.1.0). Every assistant question logged (names replaced by labels, no task or reminder text, no AI answer text), thumbs up and down with reasons, an Owner-only "Assistant activity" view in Settings, 180-day retention.
- **5.2 Payment follow-ups with WhatsApp reminders** (v1.2.0). Overdue invoices turned into follow-up lists, with a ready-to-send WhatsApp message per customer (opened in WhatsApp by the user; Forqen sends nothing itself).
- **5.3 Supplier bills and payables** (v1.3.0). Supplier bills with due dates (and purchases on credit), paid only by real payments or linked expense transactions; reminder fixes (plain UPI line, conversational Hindi, Hinglish).
- **5.4 Cash forecast** (v1.4.0). A projected daily balance for 30, 60 or 90 days; overdue invoices without a promise shown as not counted.
- **6.0 Invoices and quotations with UPI QR** (v1.5.0). Invoices and quotations made in Forqen with GST when the business has a GSTIN, gap-free numbering per financial year, cancellation that keeps the number, quotation conversion, PDFs with a UPI QR code, WhatsApp sharing.
- **6.1 CA monthly pack** (v1.6.0). A workbook and PDF cover for a month, quarter or financial year: summary, sales and purchase registers, GST as recorded (never GST payable), transactions, ageing, stock, things to check and a reconciliation against the app's figures; optional GST on supplier bills.
- **6.2 Proactive alerts** (v1.7.0). Fixed alert rules declared by each module (cash shortfall, overdue customers, broken promises, bills overdue or due soon, payment links to review, expense jumps, unusual transactions, lapsed customers, low stock, running out, overdue tasks, reminders today), a Needs attention panel on Home, an Alerts page with snooze, dismiss and history, settings per rule; payment link suggestions; CA pack everyday sales summed per month.
- **6.3 Supplier price changes and expiry tracking** (v1.8.0). Cost history by supplier and unit, price rises with the margin effect, supplier comparison; optional expiry per product with batches, first expiry first out estimates, write off and alerts.
- **6.4 Payroll, attendance, advances, price alert fixes** (v1.9.0). Pay setup with history, one-tap attendance, advances, a monthly run that finalises and locks, payments through a port to Finance, payslips with a WhatsApp message in four languages, the cash forecast, a CA pack salary register, alerts, and totals only for the AI path. Statutory deductions are not calculated.
- **6.5 Bill photo to purchase, payroll follow ups** (v1.10.0). A supplier bill read from a photo by AI, checked by code, reviewed by the owner and saved through the purchase rules; staff not on payroll, advances in Finance, days not marked up to today only, and the trader sample's pay reset.
- **6.6 Tally import, bill photo follow ups** (v1.11.0). Tally XML masters and vouchers: safe parsing, mapping, dry run, re-import that creates nothing, and reconciliation; round off on bills, stock cost by GSTIN, purchases paid in cash or by bank, and a tick for failed photo checks.
- **6.7 Hindi and Gujarati, Tally opening balances and undo** (v1.12.0). Message catalogs for every user facing string with a per-person language and a business default, guard tests, a review spreadsheet, bundled fonts, template answers and phrasings in Hindi, Gujarati and mixed language, grounding and redaction across scripts; Tally opening balances, undo and progress.

Next:

1. **7.0 Page-by-page polish.** Go through every page at desktop and phone width. Known items:
   - On a phone, switching pages keeps the previous page's scroll position; each page should open at the top.
   - Offer both sample businesses (trader and restaurant) whatever the business type; today only the one matching the type is offered.
   - KPI numbers touch the card edge at around 800px width (see Version 1.1 below).
   - CA pack: the activity behind changed figures (edits and deletions after a period was sent to the CA) is not in the pack yet; consider an "Activity" sheet from the audit log.
   - CA pack: for businesses whose sales are mostly cash (restaurants), "Money in not linked to an invoice" lists every day's takings; consider leaving out counter sales.
   - Alerts page: the Snooze buttons wrap onto two lines at desktop width; the Home panel could show one line per alert on phones.
   - Alerts: a resolved alert's history entry is written the next time Home or the Alerts page loads, not at the moment the condition clears.
   - Settings → Assistant activity shows internal tool names (for example `finance.get_financial_summary`); show plain names.
   - On the Assistant page, "New conversation" wraps onto two lines.
   - The cash forecast cannot include supplier bills not yet received; learn regular supplier spending from bill history.
   - Create invoices: the Share PDF button sits lower than Download PDF; the document picker shows ₹5,310.00 while the table shows ₹5,310.
   - Create invoices: line totals update only on Update totals or Save draft (the grid is in a form so Tab works); consider live totals that keep keyboard focus.
   - Languages: a few tool notes that carry figures, and the row labels and period names from tools, still show in English inside Hindi and Gujarati answers, because tools run in English so templates can find figures by label.
   - Languages: the sign-in and sign-up pages are in English until someone is signed in; consider a language choice there.
   - Languages: chart month labels and dates stay Latin English abbreviations (Sep, Oct).
   - Translations are "to review"; apply the owner's Gujarati corrections with tools/apply_translations.py.
   - **PDFs in Hindi and Gujarati (investigated in 6.7, not built).** Without a text shaping engine, ReportLab 4.4.10 breaks Devanagari and Gujarati: vowel signs and joined letters come out wrong. With `uharfbuzz` (Apache 2.0, a 1.59 MB wheel), `TTFont(..., shapable=True)` and a Paragraph style with `shaping=1`, both render correctly, including with the variable Noto fonts. `canvas.drawString(shaping=True)` did not shape in the test, so canvas text would have to move to Paragraphs. Adding the library needs the owner's approval.
2. **7.1 Hosting.** Everything under "Before hosting" above, then a first hosted deployment.

## Version 1.1

- **Figures from SQL for very large businesses.** With 200,000 transactions the first view of a Finance or Sales page after a change takes several seconds, because figures are calculated in Python from every record (the same calculations as the assistant). Pages reuse the loaded records afterwards. Moving totals, months and categories to SQL aggregates (with tests that they equal the Python calculations) would make the first view fast too.
- **Restore from an export.** The export is for the owner's records and other tools; Forqen cannot import it back. A restore path would make it a real backup.
- **Hand over ownership in one step.** Today an Owner makes another member an Owner (Members page) and then leaves or deletes their account; a guided "hand over this business" flow would be clearer.
- **Merge duplicate customers.** Let users merge customer records that are the same business under different names (for example "Sharma Traders" and "Sharma Traders Pvt Ltd"), moving their invoices and orders to one record, with an audit entry.
- **Link Finance's "Customer or supplier" text to the shared suppliers.** Purchases point at supplier records; Finance stock payments still carry the supplier as free text. Link them by exact name (as migration 8 did for customers), report variants, never merge automatically.
- **Template matcher and "this week" for other intents.** Weeks and named months are opt-in per intent (Inventory usage, the stock-loss question). Other intents (Sales "best products this week", Finance "expenses in August") could opt in once their wording is checked.
- **Streamlit's own "Page not found" notice on deep links while signed out.** Opening `/finance` without a session correctly shows Sign in, but Streamlit also shows its own notice. Replace it with a Forqen message such as "Sign in to open that page".
- **KPI numbers touch the card edge at around 800px width** on the Home dashboard (for example ₹65,64,940). Scale the value font with the card width or let it wrap.

## Later

- Possibly bad debt label for invoices overdue more than a year, with the owner deciding whether to write off
- **Purchases on credit.** Every demo purchase is paid on its date (cash basis). Supplier bills with due dates belong with Finance payables.
- **Recipes.** Selling a dish does not reduce ingredient stock, because Forqen does not know recipes; the difference at each count is shown as "Used between counts". Recipes would let Forqen estimate expected usage and show real wastage.
- **Known limits of the AI payload leak check** (`forqen/assistant/core/registry.py`): names shorter than 3 characters are not scanned (they would match ordinary words); a name identical to a category or transaction-type word is not scanned; each result's fixed `calculation` text is not scanned.
- **Reset tool leaves uploaded document files on disk.** `tools/reset_demo_data.py` deletes the demo businesses' document records but not the stored files. Delete those files too (only for the reset businesses, after the backup), or report them in the dry run.
- **Smart App Control occasionally blocks `pydantic_core` (Gemini SDK).** Seen 2026-10-13; it cleared by itself. Make the Gemini provider's message say the library was blocked rather than "not installed", and keep watching after upgrades.
- **Web addresses in user text become clickable links.** Names, titles and notes are escaped (no HTML, images or markdown run), but Streamlit still turns a bare address such as `http://example.com` into a link. Nothing loads unless someone clicks it; consider showing addresses in user text as plain text.
- **OCR for scanned statements, and more currencies.**
