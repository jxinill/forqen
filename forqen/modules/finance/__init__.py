"""Finance AI — the first functional ForQen module.

Layout:
    money.py        amount parsing and INR formatting (integer paise, never floats)
    models.py       transaction types and their profit rules, invoices, payments
    calculations.py pure functions: totals, monthly trends, categories, receivables
    insights.py     rule-based insights behind an `InsightEngine` interface
    importer.py     CSV/Excel reading, column mapping, row validation, duplicate checks
    repository.py   SQL for finance tables, always scoped to one business
    service.py      use cases with permission checks
    sample_data.py  synthetic DEMO DATA and the sample CSV
"""
