# Changelog

## v2.3.1 (2026-11-25) Layout fixes

- Sidebar from Shell.dc.html: 264px, a little darker than the page. The business is a real button (initials, name, "city · role") that opens a menu with every business, a tick on the current one and "Join a business with a code"; Escape closes it. "New" sits under it. Two groups, Today (Home, Assistant, To do) and Business (Money, Payments, Sales, Products and stock, Team, Add data), with 36px rows and one icon set. Settings and the person stay at the bottom; the list scrolls on short screens. Log out is in Settings → Account (and in the sidebar while a new business is being set up).
- The Assistant works like Claude: a new chat is a greeting with the mark, one composer, four suggestions (only those the person may ask) and "You can write in English, Hindi or Gujarati." In a conversation the question sits in a light bubble on the right, the answer beside the small mark with copy, thumbs, retry and Show the numbers; "New chat" at the top; the composer stays at the bottom with "Every figure is calculated from your records. The AI only explains." under it. Every composer has one 1px border, radius 22 and the focus ring; send stays grey until there is text.
- Home is the same for every business, real, sample or new: the greeting with what needs you (the same number as "See all N"), an ask bar that opens the Assistant, four cards (Cash in hand, Customers owe you, You owe suppliers, Sales this month) from the existing calculations, then Needs attention (the top four) beside Money in and out (last six weeks) and Due today. A card with nothing yet says so in one short line. The dark Assistant card and the new-business preview are gone.
- Clean pages: explanations moved from captions into a small (i) beside the title (Payroll, Create invoices, Bills to pay, Cash forecast, Expiry). Payroll hides columns that are all zero, shows "Not set" (muted) in empty cells, and shows Payroll settings as a summary with Edit, which opens Settings → Payroll. Account no longer cuts off below 1180px; Join with a code has no dropdown arrow and Change is plain text.
- English only interface: no language picker on Welcome, Log in or in Settings; Settings → Preferences says "ForQen is in English. Write to the assistant in English, Hindi or Gujarati and it replies in the same language." The Assistant answers in the language a question is written in. Invoices and WhatsApp reminders keep their own language choice; the business setting is now "Language for payslips". Hindi and Gujarati keep only the words answers and documents use (`review.translated_keys()`); the review spreadsheet lists only those.
- Fixed: from 25 November a sample business could not be created (the trader sample's November Diwali bonus made November look like a payroll month).
- No database change.

## v2.3.0 (2026-11-22) Final pages

- Colours: the sixteen named tokens of Theme.dc.html (`--bg`, `--surface`, `--text`, `--accent`, ...) are the only source of colour; dark mode swaps only their values. The theme is chosen only in Settings → Preferences → Theme (Light, Dark, Follow my device), saved per person; the quick switches on Home and the Assistant are gone. Pages before sign-in follow the device. Token table in docs/design/DESIGN.md.
- Sidebar: the bell and the fold button use the sidebar's own icons in soft round buttons; the fold button moved down beside the person.
- Assistant works like a chat: plain answers, a lighter question bubble, and a quiet row under each answer (copy, thumbs up and down, ask again, Show the numbers, and an (i) that says how the answer was written and what was sent). One gentle line only when the AI's answer failed the number check. The question box has one border and the focus ring; the last answer no longer hides behind the follow up box.
- Settings is its own screen (Settings.dc.html): Back to ForQen and a grouped list (Your account, Business, Assistant, Data and privacy, ForQen), one row per setting. Account: profile photo, name, masked email, your businesses, how you sign in, and where you are signed in, with sign out for any other session.
- Passwords: change it in Settings with a live checklist (signs out other sessions); Forgot your password with single-use, 30 minute links stored only as a hash, limited per email and per address, never revealing whether an account exists. No email service is chosen yet: until one is set up the page says to ask the business owner, who can reset a member's password from Members and roles.
- New public pages, open with or without signing in: About, Legal (terms, privacy, acceptable use, AI and numbers, questions and complaints, open source notices), Contact (copy the email, open it in your email app, LinkedIn) and Help. docs/LEGAL_REVIEW.md: the legal wording needs a qualified review before launch.
- Clean up: docs/LINK_MAP.md and a test that every link goes to a real page; a test that no page scrolls sideways; the app's version number was still 0.1.0; old unused pages and imports removed.
- Database schema 34 (session device names, profile photos, password reset links): a backup is made before the update.

## v2.2.0 (2026-11-22) Cleanup

- The original ForQen starburst logo everywhere: sidebar, browser tab, welcome, log in, sign up, error pages and a small footer on every PDF.
- A calm sidebar: compact business row, thin icons, 40px rows, a soft pill for the open section, Settings and the person at the bottom, and a fold to an icon rail.
- One look for every field and button: one border, 48px fields, labels above, button labels never wrap; a browser test checks it at desktop and phone width.
- Home for a new business: questions that work before data exists, Getting started with a progress ring, and a preview of what Home will show. Empty pages show honest empty states instead of figures of "—".
- One type scale and spacing rhythm across the app.

## v2.1.0 (2026-11-08) Sections

- New navigation: Home, Assistant, To do, Money, Payments, Sales, Products and stock, Team, Add data, and Settings at the bottom. Each section shows only the tabs a role may see, and a section with none is not listed. Every tab has its own address; every address from before (finance-forecast, admin-tasks, members, ...) opens its new place, keeping a link's choices. Phones get a bottom bar (Home, To do, Assistant, More).
- "+ New" on every section page: Invoice, Quotation, Bill to pay, Expense, Customer, Product, Purchase, Payment received, each only with the right permission, opening its form.
- Alerts moved into a panel from the bell beside the logo, with the unread count: All and Unread, grouped by date, severity, since when, the main action, Snooze and Mark as read; Alert settings and Resolved in the last 30 days are under Settings. Read state is per person; reading never hides an alert.
- Section pages redesigned from the mockups: Money (figures with sparklines, the lowest cash card, the next 30 days of cash with money in and bills marked, the activity feed; Cash forecast leads with its answer), Payments (Who to call today with the four-language WhatsApp reminder and Record payment; To pay; Invoices and quotations), Sales (a date range picker, orders grouped by day, how each customer pays), Products and stock (all items in one list, quick count, supplier price rises, the Expiry empty state), Team (cards with today's status and the month's attendance, one tap attendance), Add data (every import in one place, Recent imports with Undo).
- Product photos: taken or uploaded, metadata removed, resized, kept with the business, shown in place of the initials tile. The background can be removed on this computer with the small U2-Net model (optional: onnxruntime and data/models/u2netp.onnx); never by an AI provider.
- Every cache is kept per business, person and role (the alerts' kept results, the assistant conversation, imports and the metrics calculator were not).
- Phones: Welcome's header on one line; Home's period and theme switch side by side.
- Database schema 33 (alert read state, product photos): a backup is made before the update.

## v2.0.0 (2026-11-06) Navy sunset

- The ForQen name everywhere people can see it (code names unchanged); a test keeps the spelling.
- The Navy sunset design system (docs/design/DESIGN.md): every colour, glow, radius, spacing and type value in one token module for light and dark, a guard test against colours anywhere else, WCAG AA contrast for every text and background pair, coral only in glows, apricot the only accent button, ochre warnings, neon only in dark mode, reduced motion respected.
- Light is the default; Settings → Account has Appearance (Light, Dark, Follow my device), saved per person and applied on every page, Streamlit's own tables and menus included. Before sign-in the page follows the device.
- New pages from the approved designs: Welcome at the app's root, Log in, Sign up and join in the same night style, Page not found and Something went wrong, the new Home and Assistant. Every other page uses the new colours, type and cards.
- Sign in with Google (optional, set up in .env; docs/GOOGLE_SIGN_IN.md): OpenID Connect with PKCE, state, nonce and a browser binding; name and email only; no Google tokens kept; an existing account is linked only after its ForQen password; unverified emails refused.
- Fixes found while redesigning: alerts are kept per language; a database failure shows Something went wrong; Due today task titles are plain text.
- Database schema 32 (appearance per person, linked sign-in identities): a backup is made before the update.

## v1.13.0 (2026-11-05) Polish 1

- Hindi and Gujarati PDFs: payslips follow a new optional language on the staff member (the business language by default), invoices and quotations have an optional document language (English by default), and the CA pack stays English. Vowel signs and joined letters are shaped by uharfbuzz 0.57.0, bold is real bold, amounts in words follow the language, and text copied or extracted from the PDF reads in the original letters.
- Sign in, sign up and join pages: a language picker (English, हिन्दी, ગુજરાતી) kept for the browser session, starting from the browser's language when it is Hindi or Gujarati. Signing up keeps the choice.
- Assistant: tool notes, row labels, period names and "Show the numbers" in the answer's language, with exactly the same figures; grounding unchanged.
- Sidebar headings, the overdue invoices insight title and metric day and month words were English inside Hindi and Gujarati screens; now translated.
- Each page opens at the top when you move between pages.
- Deep links while signed out show Sign in, without Streamlit's "Page not found" notice.
- Both sample businesses are offered, whatever the business type.
- Alerts: Snooze and Dismiss stay on one line; on phones the Home panel shows one line per alert; a resolved alert reaches the history as soon as the records change, on whatever page that happens.
- Settings → Assistant activity shows plain tool names.
- "New conversation" stays on one line. Share PDF lines up with Download PDF. The document picker shows amounts the same way as the table. Units have plural forms ("160 pieces"). A long "Days not marked" list groups people and date ranges and shows the first few.
- KPI figures scale with their card, so they clear the edge at around 800px; metric cards have padding.
- CA pack: a new Activity sheet lists changes to figures since the period began, from the audit log.
- Database schema 31 (language on staff and on billing documents): a backup is made before the update.

## v1.12.0 (2026-11-04) Languages

- Hindi and Gujarati across every page, button, label, empty state, error, alert, notice and answer, written in everyday business words and marked "to review". English is the fallback. Each person chooses in Settings → Account; the business has a default for those who chose none.
- Numbers stay Latin digits with Indian grouping and ₹ in every language. Compact amounts use लाख/करोड़ and લાખ/કરોડ. Noto Sans Devanagari and Noto Sans Gujarati are bundled with their licences.
- Assistant: template answers in all three languages with exactly the same figures; phrasings in Hindi, Gujarati, Hinglish and Gujarati in Latin letters for the existing intents and periods, staying conservative: anything else goes to the AI path. A question written in Devanagari or Gujarati script is answered in that script whatever the setting.
- Grounding reads lakh and crore in Hindi and Gujarati, Latin digits inside those scripts, and rejects invented figures in them. Name redaction and the leak check work across scripts and Unicode forms.
- Review spreadsheet: tools/export_translations.py writes logs/translations-review.xlsx, tools/apply_translations.py brings corrections back; `--gujarati` limits it to one language. A correction whose placeholders do not fit is refused.
- The Privacy page in Hindi and Gujarati says the English version is the reference.
- PDFs, the CA pack contents, file templates and the audit log stay in English. WhatsApp messages keep their own language, chosen when sending, unchanged byte for byte.
- Tally: ledger opening balances and bill-wise outstanding become opening invoices and bills, labelled "Opening balance from Tally"; they appear in Collections, Bills to pay, ageing and the forecast, never as revenue or expense in the period. Bank and cash opening balances start the forecast only with no bank statement balance, labelled with their source.
- Tally: "Undo this import" removes what a batch created through each module's own repository, audit logged; it refuses and lists blockers if anything was later linked, paid, edited or used.
- Tally upload page: the file clears after an import, the button is disabled with nothing new to import, and a progress bar counts vouchers.
- Database schema 30: a backup is made before the update.

## v1.11.0 (2026-11-02) Tally import

- Import from Tally, under Finance after Documents & Imports, for Owner and Accountant. It takes an XML export of masters and vouchers: Sales, Purchase, Receipt, Payment, Contra, Journal, Credit Note and Debit Note. The help is marked "Steps to be checked against your Tally version". It has been tested on synthetic files only, not yet on an export from Tally itself.
- Safe reading, with the standard library: any DTD or entity is refused, nothing external is fetched, and there are limits on size (50 MB), elements, depth and value length. UTF-8 and UTF-16 are both read, and the invalid control characters Tally exports often contain are removed.
- Mapping, shown before anything is saved: debtors and creditors become shared customers and suppliers, bank and cash ledgers are identified, income and expense ledgers become categories. The owner can change any of them, and the choices are remembered. Stock items become products with units and HSN, matched by exact name.
- Sales become invoices with tax and stock lines (an order through the port), purchases become bills with tax and round off (stock through the port), and receipts and payments become transactions, linked through Tally's bill wise allocations where present. Contra vouchers are transfers, never income or expense. Credit and debit notes reduce the invoice or bill they name, otherwise they are listed for review. Journals are never guessed: each is imported only when the owner chooses what it is.
- Dry run first, by voucher type: counts and totals in the file, what ForQen would create, what is skipped and why, unknown voucher types. Nothing is saved until the owner confirms. Vouchers keep Tally's identifiers, so a file imported again creates nothing and a later export adds only what is new. A voucher changed in Tally is listed and never overwritten.
- Reconciliation after import: Tally's totals next to ForQen's by voucher type and month, with differences and their reasons always shown, including a record deleted later.
- The file is kept with the business's documents on confirming, and deleted with the business. Nothing is sent to an AI provider.
- Round off: supplier bills gain an optional round off between −₹1 and +₹1 in manual entry, import and photo review. Taxable value plus tax plus round off must equal the total, so a rounded bill keeps its tax. A photo's printed round off line is read. The CA pack's purchase register shows it.
- Stock cost: a business with a GSTIN values stock before GST, one without values it including GST. The rule is stated on the purchase review and the Inventory Overview. Purchases already saved keep their cost.
- Purchases paid now say "paid in cash" or "paid by bank". Cash can record its expense in Finance, then or later. Bank creates nothing, and is offered as a match when the bank line arrives. A purchase is never counted twice.
- A failed check on a bill photo needs "I have checked the highlighted fields" ticked before saving.
- tools/eval_assistant.py runs outside the tests again.
- Database schema 28: a backup is made before the update.

## v1.10.0 (2026-11-02) Bill photos

- Add from photo, on Purchases and Bills to pay: upload a photo (JPG, PNG) or a scanned PDF of a supplier bill. AI reads it into a structured result; every field may be empty and the prompt forbids guessing. A notice before each upload says who will see it, and on the free tier (FORQEN_AI_FREE_TIER, on by default) not to use real bills yet. With AI off or unavailable the page says so and points to entering the bill by hand; no image is sent.
- ForQen's own checks, never the AI: line totals, taxable value plus tax against the bill total, CGST against SGST, GST at the printed rate, GSTIN format, dates and units. Whatever fails is highlighted with the reason and nothing is corrected.
- Review: the photo beside an editable form, products and the supplier matched by exact name or offered as new, duplicates found by supplier, bill number and amount. Nothing is saved until the owner confirms. Saving goes through the purchase rules, with a Finance bill for the bill total if bought on credit, and the photo is kept with the business's documents. Activity records counts of fields only, never a value from a bill.
- A photo's metadata, such as where it was taken, is removed before it is sent or kept. HEIC photos are not supported in this copy: share them as JPG.
- The AI provider abstraction gains image input, under the same retries and circuit breaker, with its own time limit (FORQEN_AI_IMAGE_BUDGET_SECONDS, 60 seconds) because reading a photo takes longer than answering a question.
- Staff can be marked "Not paid through payroll (for example a family member)": they stay in attendance and tasks, and leave payroll and its alerts.
- Advances: recording one offers "Record the cash paid in Finance", a Salaries expense with no name in it, or links a matching transaction you accept. Advance plus net pay equals gross pay, and the CA pack's salary register shows gross, advances recovered, net paid and advances given.
- "Days not marked" counts only days up to today. A month finalised before it ends states that the later days count as paid.
- Members page: each role says what it can see, including that Finance access includes all payments, including salary payments.
- Payroll month: Net sits beside Gross, so no money column is cut off. The WhatsApp message updates after a payment.
- Trader sample: five people paid at rates realistic for a city like Vadodara (₹72,000 a month, was ₹42,000), one family member not on payroll, overheads brought down to match. Its trailing 12 month net margin stays between 5% and 10% for every end date, and September is still a loss. An advance's cash is now its own Finance transaction in both samples.
- Database schema 26: a backup is made before the update.

## v1.9.0 (2026-11-01) Payroll

- Admin → Attendance: every active staff member for a chosen date, one tap per status, built for a phone. A day nobody marked stays "not marked", never "present". No amounts, so anyone who may view Admin sees it.
- Admin → Payroll (Owner and Accountant only, with new payroll permissions): pay setup with history (monthly salary or daily wage, weekly offs, optional bank or UPI details), advances with a recovery plan, and a monthly run: paid days, gross, manual additions and deductions, advance recovery and net, in whole paise. Monthly salary is prorated by calendar days (the default), a fixed 30 or a fixed 26 day month, chosen by the Owner and stated on every payslip.
- Days not marked block finalising until marked, or until the Owner accepts them as a stated assumption. Finalising locks the figures; reopening is explicit and logged. "Record payment" adds a Salaries expense in Finance whose description never names the person, or links a matching transaction when you accept the suggestion. A salary is never counted twice.
- Payslip PDF, by download or the phone's share sheet, with a WhatsApp message in English, Hindi, Hinglish and Gujarati.
- ForQen does not calculate PF, ESI, professional tax or TDS, or check minimum wages; the page and every payslip say so.
- Cash forecast: with payroll set up, salaries come from it (finalised, or projected from pay setup) and replace a planned salaries payment; the source is shown. CA pack: a Salary register sheet for those who may see pay, reconciled to Finance salary expenses with any difference shown. Alerts: Salaries due in 3 days, Attendance not marked for yesterday, Advance balance unrecovered for 3 months.
- Assistant: "What is the salary bill this month?", "Who has advances outstanding?" and "Who was absent this week?" answered locally. The AI path gets totals only, held back when a total would be one person's figure, and the leak check blocks individual pay, advances, reasons and bank details.
- Supplier price alerts: each product can compare with the last purchase or the 90 day average (by default the average for products that track expiry), set its own threshold or mute the alert, on its stock page or from the alert. Writing off more than the expected stock needs a tick. The Expiry page says "5 pieces".
- Sample businesses: payroll for the last three months that comes to exactly their salary transactions, linked to them, with two advances being recovered. Sample staff no longer have phone numbers. No headline figure changes.
- Database schema 24: a backup is made before the update.

## v1.8.0 (2026-11-01) Prices and expiry

- Inventory → Supplier prices: recent price rises (5% or more against the previous purchase from that supplier or that
  supplier's average over the 90 days before it; the 5% is a default, editable in Settings → Alerts), a product's cost
  history chart, and the latest price and date from each supplier for products bought from more than one in the last 180
  days. Costs are compared only for the same product and unit: a line in another unit is listed separately. "Cheapest" is
  said only in the same unit, always with the dates. The gross margin at the old and new cost is shown when the product
  has a selling price, and says it assumes the selling price stays the same.
- Expiry, optional per product and off by default. Purchases (form and import) take an optional batch and expiry date, and
  a stock count can be recorded per batch. Inventory → Expiry shows expired and expiring stock by batch, quantity and value
  at cost, within a window per product (the default is 30 days). Quantities are "estimated, first expiry first out", a
  count of a batch replaces the estimate from that date, and any difference from expected stock is shown. "Write off
  expired" makes a stock adjustment with reason "expired" for the quantity the owner confirms.
- The product stock page shows its cost history and batches. Inventory Overview shows "Expiring in 30 days" only when the
  business has products tracking expiry.
- Alerts: Supplier price up (important), Stock expired (urgent from ₹1,000 at cost, otherwise important) and Stock expiring
  soon (important), one per product.
- Assistant: "Which supplier prices went up?", "Who is cheapest for <product>?" (only for an exact product name, otherwise
  the normal path), "What is expiring soon?" and "Do I have expired stock?". Three read only Inventory tools, with supplier
  names through the shared redactor.
- Sample businesses: the trader shows copper cable and LED panel price rises and products from two suppliers; the
  restaurant tracks expiry on paneer, milk, curd, spices, sauce and oil, with one expired sauce batch, items expiring
  within 30 days and a cooking oil price rise. No headline figure changes.
- Database schema 22: a backup is made before the update.

## v1.7.0 (2026-10-31) Alerts

- Proactive alerts, in the app only (nothing is sent by email, SMS, WhatsApp or notification). Each module declares its
  rules through a shared core; every alert states its rule, shows the figures it is based on and links to where to act.
  Finance: cash forecast below zero (urgent) or below the safety buffer within 30 days, a customer's oldest invoice 30, 60
  or 90 days overdue, a promised payment date passed (urgent), supplier bills overdue (urgent) or due within 3 days,
  payment links to review, a category's expenses this month at least 50% and ₹10,000 above its 3-month average, unusual
  transactions. Sales: customers who stopped buying. Inventory: at or below a set reorder level; under 7 days of stock
  left (estimate). Admin: overdue tasks and reminders due today (titles never sent to AI).
- Home: a Needs attention panel with the top three alerts. A new Alerts page: by severity, filter by module, snooze for
  a day or a week, dismiss until the alert changes materially, and alerts resolved in the last 30 days. Settings → Alerts:
  each rule on or off and its thresholds, defaults shown. A user sees only alerts of modules they may view. Alerts are
  kept until the records change, so pages do not slow down.
- Suggested payment links: a transaction naming an open invoice or bill, for no more than is still due, can be linked
  with one tap on the Invoices or Bills to pay page, or rejected. Never linked automatically.
- CA pack: everyday sales (counter, dine-in, cash, UPI, card, delivery platform payouts) are summed in one line per month
  instead of listed one by one, with daily totals beside the Transactions sheet; suggestions waiting are counted.
- Sample businesses: receipts that name an invoice are linked to it (no figure changes).
- Assistant: "What needs my attention?" and "Anything urgent?".
- Cash forecast: a "Chase overdue: ₹X not counted" link to Collections.

## v1.6.0 (2026-10-31) CA pack

- Finance → CA pack (Owner and Accountant only): choose a month, quarter or financial year and download a ZIP with an XLSX
  workbook and a one-page PDF cover for the business's accountant. Sheets: Summary, Sales register, Purchase register,
  GST summary, Transactions, Receivables ageing, Payables ageing, Stock summary (weighted average cost), Things to check
  and Reconciliation, where every headline total sits next to the app's own Finance figure with a difference of zero.
- Tax is shown only where it was recorded (invoices made in ForQen, supplier bills with GST entered); everything else
  says "tax not recorded", and the GST summary counts what it leaves out. The pack never works out GST payable. Every
  sheet and the cover say it is prepared for a CA to review and is not a GST return or audited accounts.
- Money as real numbers in the Indian number format (negative amounts too), real dates, frozen headers, set column
  widths, text cells protected against formula injection. Each download is in the activity log; Share opens the phone's
  share sheet.
- Supplier bills gain optional supplier GSTIN, taxable value and CGST, SGST or IGST (migration 20), checked so taxable
  value plus tax equals the bill; the Add bill form and bill import support them. Existing bills keep them empty.
- Assistant: "Prepare my CA pack for last month" answers with a link to the CA pack page for that period.
- New permission `finance:pack` (Owner and Accountant) and a read-only stock valuation port implemented by Inventory.

## v1.5.0 (2026-10-30) Invoicing

- Finance → Create invoices: invoices and quotations made in ForQen, from scratch or from a sales order. Line items with
  Decimal quantities, rates in paise, discounts, HSN or SAC codes and GST rates; totals in integer paise, rounded half
  up. GST only when the business has a GSTIN: CGST and SGST in the same state, IGST otherwise, with a tax breakdown and a
  note to confirm with a CA (ForQen never claims compliance).
- The lines grid sits in a form, so Tab moves from cell to cell without the page reloading between cells (which had lost
  or merged typed values); totals update on Update totals or Save draft. Before a number is given, every line is shown
  column by column and the owner ticks that they checked it; a line without a quantity or rate is refused.
- Numbers PREFIX/2026-27/0001, in order per financial year with no gaps; drafts get a number only when issued. Invoices
  are never deleted: cancelling needs a reason and keeps the number. An issued invoice joins receivables, Collections and
  the cash forecast like any invoice; it is not revenue until paid.
- Quotations: draft, sent, accepted, declined, expired; an accepted quotation becomes an issued invoice or a sales order
  in one step (a new port, implemented by Sales), keeping a link.
- PDFs (ReportLab, Noto Sans for the rupee sign): business details and logo, customer, lines, tax breakdown, totals in
  words (lakh and crore), bank details, terms and notes, and a UPI QR code for the exact amount due. Download, share on a
  phone where the browser allows sharing files, and a WhatsApp message in English, Hindi, Hinglish or Gujarati.
- Settings → Invoice details (Owner only): legal name, address, state, GSTIN (checked), bank details, payment terms,
  notes, prefixes, logo. Customers get billing address, state and GSTIN. Samples get fictional addresses only.
- Assistant: invoices issued in a period and open quotations; "Which quotations are pending?", "How much did I invoice
  last month?".

## v1.4.0 (2026-10-30) Cash forecast

- Finance → Cash forecast: a projected daily bank-and-cash balance for 30, 60 or 90 days, always labelled as an
  estimate. Starts from the latest reconciled bank statement or a balance the owner enters (never assumed to be
  zero; an old balance is flagged). Money in: unpaid invoices on their due dates, moved by the average days late for
  customers with 3+ paid invoices (setting); overdue invoices only on a promised date, otherwise shown as "Overdue,
  not counted". Money out: supplier bills (overdue ones on day one) and confirmed planned payments. Estimated
  everyday sales and spending from the last 8 weeks of transactions not linked to invoices, bills or planned
  payments, as a separate switchable line.
- Lowest point, days below zero and below the safety buffer, what drives each dip, money in and out by week, biggest
  payments, every item with its source; chart in the shared chart theme.
- Planned payments with suggestions from history that count only once confirmed; settings for the safety buffer.
- Finance Overview: Cash outlook card. Demo businesses have a balance, planned payments and a buffer.
- Assistant: cash forecast and projected balance tools; "Will I run short of cash?", "What's my lowest balance next
  month?", "How much cash will I have in 30 days?".

## v1.3.0 (2026-10-28) Payables

- Supplier bills in Finance (bill number, dates, amount, category, notes that are never sent to an AI provider). A
  bill is paid only by real payments: recorded by hand, or a link to a money-out transaction, never for more than the
  transaction's own amount across all bills. Statuses: unpaid, part paid, paid, overdue. Suppliers can have default
  credit days, used to suggest due dates.
- Finance → Bills to pay: owed, overdue, due this week and in 30 days, by supplier, oldest due first; add, pay and link
  bills; import bills from CSV or Excel with review and duplicate checks. Finance Overview shows "You owe suppliers".
- Inventory purchases are paid now or on credit; a purchase on credit creates its Finance bill through a new port
  (forqen/services/supplier_bills.py). Existing purchases are paid now; no existing figure changes.
- Demo businesses have supplier bills linked to their existing expenses (some unpaid, a few overdue).
- Assistant: payables and bills-due tools; "What do I owe?", "Which bills are due this week?", "Which supplier bills
  are overdue?".
- Reminders: one plain UPI line (ID and amount) instead of a raw link; conversational Hindi; Hinglish added.

## v1.2.0 (2026-10-28) Payment follow-ups

- Finance → Collections: customers with overdue invoices ranked by how long the oldest is overdue (over 60, 31 to 60,
  1 to 30 days), then by amount; last payment, last follow-up and promised date (passed promises highlighted).
- How customers have paid: average days late and share paid on time, only with at least 3 fully paid invoices.
- WhatsApp reminders in English, Hindi or Gujarati, gentle, firm or final, editable before opening WhatsApp; a UPI
  payment link when the business has a UPI ID (Settings → Payments, Owner). Opening the link is recorded as
  "Reminder opened in WhatsApp"; the owner marks it as sent and can add a promised date. Calls, visits and other
  follow-ups can be recorded; their notes are never sent to an AI provider.
- Customers can have a WhatsApp number (Indian mobile, stored as +91XXXXXXXXXX). Sample and demo customers never
  have phone numbers (the demo generator's invented numbers were removed).
- "Create follow-up task" adds a task in Admin through a new port (forqen/services/followup_tasks.py).
- Assistant: two read-only Finance tools and templates for "Who should I call today?", "Who owes me the most?",
  "Who pays late?" and "Did anyone promise to pay this week?".

## v1.1.0 (2026-10-28) Question logging

- Every assistant question is logged for the business: how it was answered (verified answer, verified figures, AI),
  the template intent, the modules offered to the AI, every tool with its arguments, the named period and the exact
  dates, the grounding and leak-check results, latency, model and fallback, and the provider's error kind. Customer,
  supplier and staff names are replaced by labels before saving; task and reminder text and the answer text are never
  saved. Saving never contacts an AI provider.
- Thumbs up and down under every answer, with quick reasons for thumbs down.
- Settings → Assistant activity (Owners only): answers by path, rejected AI answers, feedback by reason, and the
  questions marked not helpful with their tools and exact dates.
- A one-time notice on the Assistant page, and a new Privacy section. Entries are deleted after 180 days
  (`FORQEN_QUESTION_LOG_DAYS`), exported and deleted with the business, and unlinked when an account is deleted.
- BACKLOG.md: the Version 1.1 roadmap (5.1 to 5.5) and the Later list.

## v1.0.2 (2026-10-28) Visual fixes

From a check of the trader and restaurant samples at desktop and phone width:
- Month axes show month names, with the year only on the first month and each January, so labels never run together.
- The donut total is sized to fit inside the ring; the legend moves below the donut when there is no room beside it.
- Bar charts start at zero and leave room for their value labels; channel labels are light instead of the bar colour.
- The Sales booked by month axis title is just the unit, so it is not cut off on a phone.
- Filter button rows (for example on Tasks) wrap on a phone instead of hiding options off the edge.

## v1.0.1 (2026-10-20) Charts and manual entry

- One shared chart theme (`forqen/frontend/design/charts.py`) for every chart: light axis labels, titles and legends,
  subtle gridlines, a high-contrast palette, value labels on bar charts, charts that fit phone width.
- Manual entry, using the same validation, duplicate checks, permissions and activity log as the imports:
  Add transaction (Transactions), Add order (Orders: product lines or a single total), Add purchase and Add supplier
  (Purchases), Add customer (Customers), Add product (Products). Each form is shown only to roles that may edit.
  A possible duplicate transaction or order is saved only after the person ticks "Save it anyway"; an identical
  purchase is refused, as in the import, with advice to add its bill number.

## v1.0.0 (2026-10-20) ForQen platform v1

- No demo mode in the app: real sign-in always; demo users exist only inside the test suite. "Explore a sample
  business" shows synthetic data in a separate business.
- A dedicated Assistant page (reading column, pinned question box, suggested questions, answer label chips, "Show the
  numbers"); Home is a compact entry point.
- Owner-facing Settings (account, business, AI and privacy, team and data); no technical details in the interface.
- The AI provider is named only once, on the Privacy page; no model names anywhere.
- Layout: nothing overflows at desktop or phone width; a collapsed sidebar gives the content the full width.
- Handover docs: README, ARCHITECTURE, HOW_TO_CONTINUE, this changelog.

## v0.11.0 (2026-10-19) Hardening

Escaping of all user text, upload limits (zip bombs, PDF time), writes re-check the role, rate limits, friendly errors,
backups with rotation and restore, bundled font (no outside requests), name redaction in typed questions, financial-year
wording, cash position answer, faster pages on large data, parallel tests.

## v0.10.0 (2026-10-18) Onboarding and data control

First-run setup with AI off by default, Getting started checklist, example import files, sample businesses, export to
CSV, deleting a business or an account, leaving a business, Privacy page.

## v0.9.0 (2026-10-17) Admin AI

Staff, tasks and reminders, Due today on Home, Admin assistant answers; task and reminder text never sent to the AI.
A guard stops tests from opening the real database.

## v0.8.0 (2026-10-17) Inventory AI

Inventory assistant tools and templates, the stock-loss bridge, a hard time budget for AI calls.

## v0.7.0 (2026-10-16) Inventory data

Purchases, stock counts and adjustments, expected stock and stock value, low, slow and dead stock, usage between counts.

## v0.6.0 (2026-10-15) Real authentication

Email and password accounts, server-side sessions, lockout, invite codes, Owner-managed members.

## v0.5.0 (2026-10-15) Smart router

Template answers written by ForQen without AI, module scoring so only relevant tools are offered.

## v0.4.0 (2026-10-15) Sales AI

Sales assistant tools, cross-module derived figures, the booked versus received bridge, the evaluation harness.

## v0.3.0 (2026-10-13) Sales data foundation

Orders, customers and products shared with Finance, sales imports, automatic backups before database updates.

## v0.2.1 (2026-10-12) Distinct demo data

Different generated data per demo business, tenant isolation tests, the demo reset tool.

## v0.2.0 (2026-10-12) Assistant plugin core

The module-agnostic assistant core with Finance as the first plugin; name-leak check; behaviour baselines.

## v0.1.0 (2026-10-12) Finance AI, Metrics Center, AI platform, UI redesign

Finance imports, overview, invoices and insights; 49 business metrics; document upload; the AI-first Home page.
