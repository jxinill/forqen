"""Sales — orders and order lines, imported or entered, with customers and products from the shared records.

Layout:
    models.py       orders and lines (Decimal quantities, integer paise, total = sum of lines checked in code)
    calculations.py pure functions: Sales booked, trend, channels, top products and customers
    importer.py     CSV/Excel import in two shapes (one row per line, or one row per order total), with review
    repository.py   SQL for sales tables, always scoped to one business
    service.py      use cases with permission checks and audit entries

"Sales booked" counts orders placed. Finance counts money received. The two can differ.
"""
