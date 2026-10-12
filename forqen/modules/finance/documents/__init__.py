"""Financial document ingestion: identify → extract → validate → review → import.

    models.py      document types, extracted records, reported figures
    readers.py     safe file validation; CSV/XLSX tables; PDF text (pypdf). OCR hook for scanned PDFs.
    classify.py    deterministic document-type detection with reasons
    extract.py     deterministic extraction (tables and PDF text lines, balances, period, currency)
    review.py      validation, classification proposals, duplicate checks, balance reconciliation
    storage.py     private on-disk storage of uploaded files (named by content hash)
    repository.py  document records + atomic import of approved transactions
    service.py     use cases, including optional AI interpretation and categorisation (with consent)
"""
