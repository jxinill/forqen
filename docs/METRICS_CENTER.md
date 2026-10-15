# Metrics Center

**Finance AI → Metrics Center** has 49 business calculators in 6 categories. Each one shows:

- a plain-English explanation and its formula
- labelled inputs, with tooltips explaining each term
- a result with units, and what the result means
- things to keep in mind

Results update as you type. No AI service or API key is involved: every number comes from the formula shown.

> Calculator results are only as good as the values used. They are kept separate from the verified figures on the Finance overview, and they are not formal accounts, a cash flow statement or tax advice.

## Results are never silently zero

| Status | Meaning | Example |
|---|---|---|
| Calculated | A result is shown, including legitimate negatives (losses, falling sales) | Net profit −₹15,000.00 |
| Missing information | A required value is blank. Blank is different from 0 | ROAS with no ad spend entered |
| Invalid input | The values are impossible or inconsistent | Clicks more than impressions; a negative ad spend; 10.5 orders |
| Cannot be calculated | Division by zero, or a result that would be misleading | CPC with 0 clicks; growth from a previous period of ₹0; break-even when price ≤ variable cost |
| Not applicable | The question does not apply | Cash runway when cash is not falling |
| Not comparable | You must confirm the inputs use matching definitions | LTV : CAC needs same customers/period and margin-based LTV |

Optional inputs (such as interest expense in Net profit) are treated as 0 only when left blank, and the result says so.

**Precision:** money to 2 decimals (Indian digit grouping for INR) · percentages to 2 decimals · multiples and ratios to 2 decimals · days and months to 1 decimal.

## Where the numbers come from

- **Enter values manually.** Every value is labelled *Manual input*. You can choose INR, USD, EUR, GBP, AED or SGD. Forqen only labels values in that currency; it never converts between currencies.
- **Use my imported records.** You pick a period and say which categories are *cost of goods sold* and which are *advertising*. Inputs that can be derived honestly are filled in and labelled *From your records*; **Review the data from your records** shows each value, its definition and its period. You can change any value. The result is then labelled *Imported + manual*, with a warning to check the typed values cover the same period.
- **Currency:** imported records are INR. Choosing another currency switches imported values off, and a calculation using imported values can't be saved in another currency.
- **Growth:** the previous period is always the same length, immediately before the selected one. If it has no records, the value is left blank, not set to 0.
- **Cash figures** count transactions not marked *Pending* and leave out transfers between your own accounts.
- **Orders and customers** are approximations: the number of Income transactions and the number of distinct customer names. They're labelled as such.
- **Attributed ad revenue, clicks, impressions, leads and conversions** never come from records. They come from your ad platform.

## Metrics by how much imported data can fill them

**Fully from imported records (14):** Ad spend % of revenue · Gross profit · Gross margin · Operating profit · Net profit after interest and tax · Net profit margin · Revenue growth · Expense growth · Average sale per transaction · Revenue per customer · Sales revenue growth · Net cash flow · Operating cash flow (simplified) · Average monthly net cash burn

**Partly from imported records, the rest typed in (16):**

| Metric | From records | Type in |
|---|---|---|
| ROAS, ACOS, CPA, CPC, CPM, Cost per lead | Ad spend | Attributed revenue, conversions, clicks, impressions, leads |
| Expense ratio | Revenue | Selected expenses |
| ROE, ROA | Net profit | Average equity / total assets |
| Units sold & average selling price | Revenue | Units sold |
| Cash runway | Monthly net burn | Available cash |
| DSO, DPO | Days in period | Average receivables and credit sales / average payables and purchases |
| Inventory turnover, Inventory days | COGS (and days) | Opening and closing inventory |
| Stock-out indicator | Days in period | Days out of stock |

**Manual input only (19):** CTR · Conversion rate · Lead-to-customer rate · Break-even units · Break-even revenue · ROI · CAC · Repeat purchase rate · Retention rate · Churn rate · LTV · LTV : CAC · CAC payback · Current ratio · Quick ratio · Working capital · Sell-through rate · GMROI · Slow-moving stock indicator

The **Cash Flow & Liquidity** tab also shows an *accounts receivable summary*, aged by days overdue, from your invoices. It also shows a *payables summary* made up of expenses imported as Pending; Forqen doesn't track supplier bills yet.

## Categories and formulas

| Category | Metrics |
|---|---|
| Advertising & Marketing | ROAS = attributed revenue ÷ ad spend · ACOS = ad spend ÷ attributed revenue × 100 · CPA = ad spend ÷ conversions · CPC = ad spend ÷ clicks · CPM = ad spend ÷ impressions × 1,000 · CTR = clicks ÷ impressions × 100 · Conversion rate = conversions ÷ clicks × 100 · Ad spend % = ad spend ÷ total revenue × 100 · CPL = ad spend ÷ leads · Lead-to-customer = customers ÷ leads × 100 |
| Finance & Profitability | Gross profit · Gross margin · Operating profit · Net profit (COGS + operating + interest + tax + other expenses) · Net margin · Expense ratio · Revenue growth · Expense growth · Break-even units = fixed costs ÷ (price − variable cost) · Break-even revenue = fixed costs ÷ contribution margin ratio · ROI · ROE · ROA |
| Sales & Growth | Average sale per transaction · Revenue per customer · Sales revenue growth · Units sold & average selling price |
| Customer Acquisition & Retention | CAC · Repeat purchase rate · Retention rate · Churn rate · LTV (gross-margin based, always an estimate) · LTV : CAC (requires confirmation) · CAC payback |
| Cash Flow & Liquidity | Net cash flow · Operating cash flow (simplified direct method) · Average monthly net burn · Cash runway · Current ratio · Quick ratio = (cash + marketable securities + receivables) ÷ current liabilities · Working capital · DSO · DPO |
| Inventory & Operations | Inventory turnover = COGS ÷ average inventory · Inventory days · Sell-through = units sold ÷ (opening units + units received) × 100 · GMROI · Stock-out indicator · Slow-moving stock indicator |

Guardrails written into the explanations:

- ROAS is not ROI.
- Attributed revenue is not incremental revenue, and it isn't profit.
- Revenue is not cash received, and profit is not cash flow.
- CAC and LTV state which costs and customers they include.

## Saving and exporting

- **Save calculation** stores the name, inputs (with each input's source), result, currency, period, ad channel, data source and estimate flag. Saved calculations are kept in SQLite (`finance_saved_metrics`) and survive restarts.
- The result is **recalculated on save** from the stored inputs.
- **Names are unique per business** (ignoring case and spacing). Saving with an existing name is refused, never overwritten.
- **Saved calculations** tab: view the inputs, *Recalculate with different inputs*, delete, or download all as CSV.
- **Results summary** (bottom of the page): every result calculated in this session, downloadable as CSV.
- Viewers can calculate and read saved calculations. Saving and deleting needs the Owner or Accountant role.

## Inventory data in future

These calculators use typed-in figures today. `forqen/modules/finance/metrics/sources.py` defines an `InventoryDataSource` interface that the planned Inventory AI module can implement. Stock-out and slow-moving alerts could then come from item-level stock records without changing the calculators.
