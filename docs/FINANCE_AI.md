# Finance AI (Phase 1)

Finance AI turns your transaction records into a management overview: revenue, expenses, profit, money owed to you, monthly trends and plain-language insights.

> **Management overview only.** Figures are calculated from the records you import. This is not a formal accounting statement (P&L, balance sheet) and Forqen does **not** check GST or other tax compliance. Confirm important figures with your accountant.

## Pages

| Page | What it does |
|---|---|
| **Finance overview** | Calculated metrics, date and category filters, 3 charts, rule-based insights, calculation rules |
| **Import records** | Upload CSV/XLSX → match columns → review and fix → import |
| **Transactions** | Every saved record exactly as imported; filters, search, CSV export, import history with undo |
| **Metrics Center** | 49 calculators (marketing, profitability, sales, customers, cash, inventory). See [METRICS_CENTER.md](METRICS_CENTER.md) |
| **Invoices & payments** | Add invoices, record payments (full or partial), edit, delete, payment history with undo |

Permissions: **Owner** and **Accountant** can import and manage invoices. **Admin** and **Viewer** can see everything but not change it.

## Calculation rules

Every transaction has exactly one **transaction type**, and the type alone decides how it affects profit. Money coming in is not automatically revenue, and money going out is not automatically an expense.

| Transaction type | Effect on profit |
|---|---|
| Income | Adds to revenue |
| Refund to customer | Reduces revenue |
| Expense | Adds to expenses (includes loan **interest**) |
| Refund from supplier | Reduces expenses |
| Owner investment, Owner withdrawal | Not counted (owner's capital) |
| Loan received, Loan repayment (principal) | Not counted (borrowing) |
| Asset purchase | Not counted (long-term asset, not a monthly expense) |
| Tax payment | Not counted; shown separately. Ask your accountant |
| Transfer | Not counted (between your own accounts) |

- **Revenue** = Income − Refunds to customers
- **Expenses** = Expense − Refunds from suppliers
- **Net profit (loss)** = Revenue − Expenses
- **Profit margin** = Net profit ÷ Revenue × 100, shown only when revenue > 0
- Transactions count on their **date**, whatever their payment status (Paid / Pending / Not specified).
- **Monthly trend** uses calendar months, including empty months between the first and last record.
- **Expenses by category** = Expense − Refunds from suppliers, per category.
- Amounts are stored as whole **paise** (integers), so totals are exact.

### Invoices and revenue: nothing is counted twice

- An invoice is a record of what a customer owes. **Invoice amounts are never revenue.**
- **Outstanding** = Invoice amount − payments recorded, never below zero.
- **Overdue** = outstanding on invoices whose due date is before today. An invoice due today is not overdue.
- **Status** is calculated, never typed: Paid, Partially paid, Unpaid, Overdue (or "Overdue · part paid").
- Recording a payment reduces the balance only. To count it as revenue as well, tick *"Also add this payment to revenue"*. This creates one income transaction linked to the invoice. Leave it unticked if the receipt will come in through an imported bank file.
- An imported **Income** row with an **Invoice number** column is treated as a payment on that invoice: it is counted once as revenue and reduces the invoice balance. It cannot exceed the amount still due.
- Undoing a payment also removes its linked income transaction.

## Importing

1. **Choose a file.** CSV or Excel `.xlsx`, up to 10 MB / 10,000 rows. Files are read in memory and never stored. Only the rows you import are saved, in the local database (`data/forqen.db`, git-ignored).
2. **Match columns.** Forqen guesses common names (e.g. *Narration* → Description, *Txn Date* → Date). Required: Date, Transaction type, Amount. Then say what each value in your type column means. Words like *Credit/Debit* are never guessed, because they don't say whether something is revenue.
3. **Review and fix.** Edit any cell or untick rows. Each problem is explained (invalid or future date, text in amount, negative amount, unknown type or status, invoice over-payment…). Missing optional values get safe defaults (category "Uncategorised", status "Not specified").
4. **Import.** Only rows that are valid and ticked are saved, all in one database transaction.

### Duplicates

- Every row gets a **fingerprint**: date + amount + type + description + customer/supplier, plus its occurrence number within the file. The category is left out, so re-categorising a row doesn't make it look new. The database refuses the same fingerprint twice per business.
- **Re-importing the same file adds nothing.** Every row shows as *Already imported*.
- **Identical rows within one file** are flagged *Possible duplicate* and left out by default. If they are genuinely separate (two ₹250 tea purchases), tick both. Both are kept, and a later re-import still matches them.
- An **income row with the same date and amount as a recorded invoice payment** is flagged *Possible duplicate*.
- **Import history** on the Transactions page lets you delete a whole import if something went wrong.

## Insights (rule-based, no AI service)

Shown only when the data supports them, each with the comparison behind it:

| Rule | Shown when |
|---|---|
| Expenses rose / fell | Latest complete month vs the one before changes by ≥ 10% |
| Revenue declined / grew | Same, for revenue |
| Revenue has fallen two months in a row | 3 complete months, each lower than the last |
| Net loss in N of M months | Any complete month with expenses > revenue |
| Category is X% of expenses | Largest named category ≥ 35% of expenses |
| X% of expenses have no category | Uncategorised ≥ 10% |
| Invoices overdue | Any invoice past its due date with a balance |
| Not enough history | Fewer than 2 complete months (the current month is excluded as it is in progress) |

The engine sits behind `InsightEngine` in `forqen/modules/finance/insights.py`. An AI provider can later implement the same interface (for example, to phrase insights in Hindi), while these rules stay the source of the numbers.

## DEMO DATA

"Load DEMO DATA" (only offered when a business has no finance records) adds 6 months of synthetic transactions and 5 invoices. These are stored with a demo flag and labelled **DEMO DATA** on every page. Imports and new invoices are blocked until the demo data is removed, so demo and real figures never mix.

## Sample files (`samples/`)

| File | Use |
|---|---|
| `forqen_sample_transactions_SYNTHETIC.csv` | 91 clean rows, June–September 2026, template column names |
| `sample_with_errors_SYNTHETIC.csv` | 13 rows with different column names (*Txn Date, Narration, Dr/Cr, Value (Rs)…*). Includes a duplicate, an impossible date, text in an amount, a negative amount, an unknown status, a future date, a missing type and an ambiguous "Debit" |

Every name and number in them is fictional.

## Document language and the CA pack Activity sheet (Phase 7.0)

Invoices and quotations have an optional document language, English by default, used for the PDF's labels and amount in words. The CA pack stays English. Its Activity sheet lists audit log entries that moved figures since the period began (additions, edits, deletions, payments); staff pay and reminders are left out.

## Known limitations

- Single currency (INR). No GST/TDS calculation, no chart of accounts or double-entry ledger.
- No manual "add a single transaction" form yet. Use an import or record an invoice payment.
- Saved transactions can't be edited in place. Delete the import and re-import a corrected file.
- Older `.xls` files aren't supported. Save them as `.xlsx` or CSV.
- Invoices are entered one at a time (no invoice import yet). No overpayments or credit notes.
- Pending transactions count in profit on their date (accrual-style). There is no separate cash-flow view yet.
- Demo authentication only (see AUTH_PLAN.md). Don't load real customer data until real login is in place.

## Import from Tally (Phase 6.6)

`forqen/modules/finance/tally/`: `parser.py` reads the file, `plan.py` works out what it would become without writing, `service.py` carries out that plan, `repository.py` holds the SQL. No AI is involved, and the package does not import the AI layer.

- **Safe parsing.** Standard library expat, with handlers that refuse any DOCTYPE, entity or notation, so defusedxml is not needed. Bytes are decoded first (BOM, or UTF-16 told by its NUL pattern), control characters and references to them are removed, and text is fed in chunks. One record is held at a time. Limits: 50 MB, 5 million elements, depth 40.
- **One plan.** The dry run and the import run `build_plan`, so they cannot disagree. `confirm` works it out again from what is saved then.
- **Identity.** A voucher's key is GUID, else REMOTEID, else type, number and date. `finance_tally_vouchers` keeps every voucher seen, imported or not; `finance_tally_records` says which records it became. Each voucher commits by itself, so an interrupted import can simply be repeated. 10,000 synthetic vouchers took about 2.5 minutes the first time and under a second again.
- **Amounts.** Tally's sign: negative is a debit. A voucher's total is its party's amount (Sales, Purchase, notes), its bank and cash side (Receipt, Payment), or its debits (Contra, Journal).
- **What each becomes.** Revenue still comes from money received: a credit sale adds an invoice and no revenue until its receipt. A sale or purchase with a bank or cash party also gets its transaction and is settled at once. A receipt makes one transaction per ledger and per bill settled, as a transaction pays one invoice. Credit and debit notes are non-cash payments on what they name, so they lower what is outstanding and leave transactions alone.
- **Never guessed.** Journals need the owner's type and category. A payment with entries running both ways, such as a deduction, is listed for review. An allocation naming an unknown bill, or more than is due, leaves its transaction unlinked with a warning.
- **Reconciliation.** Tally's latest figure per voucher, against the live amounts of its counted records. A record deleted or changed later shows as a difference. A settled sale's own transaction and a voucher's order or purchase are not counted, as the invoice or bill already stands for it.
- **Opening balances (6.7).** Bill-wise outstanding at the start of the export becomes opening invoices and bills with their numbers and dates, and a ledger's balance without bills becomes one opening record; each is labelled "Opening balance from Tally", appears in Collections, Bills to pay, ageing and the forecast, and is never revenue or expense in the period, nor in the CA pack's sales and purchase registers. Other ledgers stay in Tally; customer advances are listed. Bank and cash opening balances start the forecast only with no bank statement balance.
- **Undo (6.7).** "Undo this import" removes a batch's records through each module's repository, in one database transaction, audit logged. Anything later linked, paid, edited or used blocks it and is listed. Stock from the batch's purchases that has since been sold is not a blocker.
- **Not imported.** Vouchers of other types, which are listed. Tested on synthetic files, not yet on a real Tally export.

