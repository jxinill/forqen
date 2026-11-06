# Inventory

Phase 4.1: purchases, stock counts and adjustments on the shared products, with expected stock, stock value, low and
slow-moving stock worked out from them. No AI tools yet (Phase 4.2).

## Products: what they are and whether they track stock

Products are shared by Sales, Finance and Inventory (`forqen/models/parties.py`). Each has stock settings:

| Kind | Example | Tracks stock | Sales reduce expected stock |
|---|---|---|---|
| **Stock item** | rice, cooking gas, packaging | always | never (it is not sold as it is) |
| **Sold item** | a menu dish, a service | never | no |
| **Stock and sold item** | an LED panel at a trader | optional | only when it tracks stock |

Existing products stay sold items that do not track stock, so nothing changes for them until you say so. A product's
**reorder level** is optional; without one it is never marked low (ForQen never invents a threshold). Settings are
changed on the **Product stock** page by an Owner or Accountant, and every change is in the activity log.

## How the figures are worked out

All quantities are Decimal (2.5 kg), all money integer paise; nothing is a float.

- **Expected stock** = the latest count + purchases − sales of products that are sold and tracked ± adjustments, each
  dated after that count. A count describes stock at the **end of its day**: purchases, sales and adjustments on the
  same day are treated as already included.
- **Never counted:** expected stock starts from zero on the first purchase and anything earlier is ignored ("before
  stock records began"). The product is marked **Not counted yet**. With neither a count nor a purchase it has no
  expected stock (not zero).
- **Count variance** (products that are sold and tracked) = counted − expected at the moment of the count. It is stored
  with the count; every count is kept, and a recount adds a new one.
- **Used between counts** (stock items that are not sold, such as ingredients) = expected − counted at the count. ForQen
  does not know recipes, so selling a dish never reduces ingredient stock; the difference at each count is mostly what
  was used, not lost. It is shown on the product page and the overview, and never in "largest recent count variances".
- **Stock value** uses the **weighted average cost** of all purchases (total cost ÷ total quantity), rounded to the
  paisa per product. Stock below zero is worth nothing. Products with stock but no purchase cost show **Cost unknown**
  and are left out of the totals; the overview says how many.
- **Days of stock left** = expected stock ÷ average daily sales over the last 30 days. Shown only when there were sales
  in that window, always as an estimate.
- **Low stock** = expected stock at or below the product's own reorder level.
- **Slow moving** = sold and tracked products with stock on hand, no sales in the last 60 days
  (`FORQEN_INVENTORY_SLOW_MOVING_DAYS`) and stock held at least that long. **Dead stock value** is their stock value.

## Where quantities sold come from

Inventory never reads Sales' tables or code. The shared core defines a read-only port
(`forqen/services/sold_quantities.py`: quantity per product per day, nothing else); Sales implements it from completed
order lines (`forqen/modules/sales/sold_quantities.py`), and `forqen/app_factory.py` gives that implementation to
Inventory. Cancelled orders never count, and orders imported as totals only have no lines, so they carry no
quantities. `tests/test_architecture.py` guards this. Without a sales source, products that are sold and tracked
show "Sales not available" rather than assuming nothing was sold.

## Imports and entry

- **Purchases** (CSV or Excel): one row per line with purchase reference, date, supplier, product, quantity and unit
  cost (optional line total and unit). Rows with the same reference form one purchase; its total is the sum of its
  lines and each line total must equal quantity × unit cost. Re-importing the same file adds nothing (fingerprints).
  New products (created as stock items), new suppliers, and existing products that will start tracking stock are
  listed for review; nothing is created or changed until you confirm.
- **Stock counts**: a count sheet (product, counted quantity, optional date and unit), or the quick count form for a
  few items.
- **Adjustments**: damaged, expired, lost or stolen, returned to supplier (these only reduce stock), correction or
  other (a note is required). Every adjustment is in the activity log.

Owners and Accountants may change inventory; Admins and Viewers see it. Imports are refused while the business has
DEMO DATA.

## Suppliers

Suppliers are a shared record (`suppliers` table), created from purchase imports after review. Finance's
"Customer or supplier" field stays free text and is not linked to them yet (see BACKLOG.md). The assistant's privacy
check covers both: supplier names and Finance's free-text names are never sent to an AI provider while name sharing
is off.

## In the assistant

The assistant reads Inventory through read-only tools and template answers, and explains losses caused by a stock
build-up through the Finance and Inventory bridge: see `docs/AI_ASSISTANT.md` (Inventory tools; How much of a loss is
still held as stock). Stock value at a past date is worked out the same way as today's: from movements and average
purchase costs up to that date only.

## Demo data

Generated in `forqen/demo/stock.py`, consistent with the demo Finance and Sales records:

- **Demo Traders**: every catalogue product is a tracked stock and sold item. Purchases are simulated from the Sales
  orders: each supplier delivers on its own days (the switchgear supplier weekly, the others fortnightly) and buys
  for the expected sales until its next delivery plus a reserve; September adds a festive reserve, so stock builds up
  before Diwali and is drawn down in October. Each purchase is exactly one Finance "Stock purchases" transaction, at
  unit costs giving a gross margin of about 15–22% by product type. Opening counts, quarterly counts with small
  shrinkage, three dead-stock items (one never bought, so its cost is unknown), reorder levels on most products.
- **Demo Spice Kitchen**: ingredients are stock items; menu items stay sold items that do not track stock. Each
  Finance "Ingredients", "Gas" and "Packaging" payment becomes a purchase whose lines add up to exactly that amount (a
  bill paid twice is one delivery). Weekly counts on Sundays, occasional wastage of perishables. Kitchen's Finance
  figures are unchanged.
- **Demo New Shop** stays empty.

`tools/reset_demo_data.py` replaces inventory together with Finance and Sales, for demo businesses only.

## Supplier prices and expiry (Phase 6.3)

`prices.py` and `expiry.py` are pure functions over purchase lines and stock movements.

- **Units.** Each purchase line stores the unit it states (NULL: the product's unit). Costs are compared only for the same
  product, supplier and unit, and are never converted.
- **Price rise.** A purchase in the last 90 days at least the threshold above the previous purchase from that supplier or
  that supplier's weighted average over the 90 days before it, with the latest cost still that far above the old one. When
  several qualify the earliest is shown: the rise since it began.
- **Batches.** What is left of a batch is an estimate: sales, usage at a count and write-offs come from the earliest
  expiring batch, after stock with no expiry date. An adjustment naming a batch comes from that batch first. A count of a
  batch replaces the estimate from that date without changing expected stock, so the two can differ; the difference is shown.
- **Expiry day.** A batch can be used through its expiry date and is expired from the next day. Value is at the batch's own
  purchase cost.
- **Samples.** `forqen/demo/story.py` runs only for `Sample:` businesses, after generation: lines are split between two
  suppliers on the same date with the same total quantity and cost, so every headline figure stays exact. A second supplier
  appears in Inventory only: Finance's bills still name the usual supplier.

## Bill photos (Phase 6.5)

`bill_photo.py` is pure: the prompt, reading the provider's reply and the checks. `bill_photo_service.py` is the use case. The page is `frontend/pages/inventory/bill_photo.py`, on Purchases and Bills to pay.

- **The AI only reads.** Every field may be empty and nothing is filled in. A value that cannot be read stays empty and is reported. Code does every sum; a failed check is shown with its reason and corrects nothing.
- **Tolerances.** A line 50 paise (lines printed in whole rupees), CGST against SGST 1 paisa. The bill total is exact with a round off entered; a difference of up to ₹1 without one asks for it, so the tax is kept. Any failed check needs a tick before saving.
- **Stock cost and the bill.** With a GSTIN, stock is valued before GST, as the tax can be claimed. Without one, it is valued including GST: each line's own tax, or its share of a tax printed only at the foot, to the paisa. The rule is `InventoryService.stock_cost_rule`, stated on the purchase review and the Overview. Purchases already saved keep their cost. A bill on credit in Finance holds the bill total with its tax and round off; if they do not come to exactly its total, the tax is left as not recorded rather than altering a figure.
- **Privacy.** Nothing is sent with AI off. A photo is decoded and written again, so its metadata never leaves. It is kept, through a port, with the business's documents only when the purchase is saved. `inventory_photo_log` holds counts, never values.
- **Time.** `read_image` goes through `chat`, so retries and the circuit breaker apply. It runs with its own budget through `question(budget_seconds)`: 60 seconds, against 20 for a question, because the configured model took 18 to 28 seconds on a bill.

## How a purchase was paid (Phase 6.6)

A purchase paid now says `cash` or `bank` (`inventory_purchases.payment_method`), and may point at one Finance transaction (`txn_id`, unique per business). `created_txn` says ForQen made that transaction.

- **Cash** can record its expense, through the supplier bills port, once. Deleting the purchase removes an expense it created. Deleting the expense in Finance offers it again.
- **Bank** creates nothing. A money-out line of the same amount, from 3 days before to 15 days after, not paying a bill, an invoice, a salary or another purchase, is offered. Nothing links by itself, and a refusal is remembered.
- **On credit** has no method: Finance holds its bill and the bill's payments.

