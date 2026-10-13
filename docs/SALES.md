# Sales

Sales holds **orders**: what was sold, to whom, when and through which channel. Customers and products are shared records that Finance (invoices) and, later, Inventory use too.

## Sales booked is not money received

Every Sales figure is **Sales booked**: the totals of completed orders placed in the period, on their order date. Finance counts **money received**. The two can differ:

- an order sold on credit is booked when it is placed and paid later (or only partly);
- unpaid invoices are booked in Sales but are not revenue in Finance;
- cancelled orders are not booked at all.

Both are correct; they answer different questions.

## Orders and items

- An order has a date, a channel (Counter, Phone, WhatsApp, Delivery platform, B2B, Other), a status (Completed or Cancelled), an optional reference and an optional customer. Walk-in and counter sales often have no customer.
- Items (order lines) have a product, a quantity (decimals allowed, e.g. 2.5 kg), a unit price and a line total. **An order's total must equal the sum of its items, and each line total must equal quantity × unit price.** Forqen checks both before saving.
- Amounts are stored in whole paise, quantities as exact decimals.

## Importing sales (CSV or Excel)

Two kinds of file are supported:

| File | Each row | Saved as |
|---|---|---|
| Items | one item sold: order reference, date, customer, product, quantity, unit price (optional line total, unit, channel, status) | orders with items; rows with the same reference form one order |
| Totals | one order or one day: reference, date, total (optional customer, channel, status) | orders **without items**, labelled "Totals only". Forqen never invents items |

Steps: upload → match columns → review → confirm.

- **Duplicates** are detected by fingerprint (same date, reference, customer, total, channel, status and items) and skipped, both against what is already saved and within the file.
- **New customers and products** are listed in the review. They are created only when you confirm. Names are compared ignoring capital letters and extra spaces; there is no fuzzy matching.
- The import is all or nothing, and it is recorded in the activity log. You can delete an import later.
- Owners and Accountants can import. Admins and Viewers can see Sales but not change it.

## Customers shared with Finance

When an invoice is created, Forqen links it to the customer with the same name (ignoring capitals and extra spaces), creating the customer if needed. Existing invoices were linked when the database was upgraded, by exact name only; names that differ only by capitals or spaces are kept separate and shown on the Customers page as possible duplicates. A tool to merge duplicate customers is planned.
