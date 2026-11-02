"""Finance's implementation of the document archive port (forqen/services/document_archive.py)."""

from __future__ import annotations

from forqen.services.auth import BusinessContext

from .documents.models import DocumentType
from .documents.repository import DocumentMeta, DocumentRepository
from .documents.storage import DocumentStore


class FinanceDocumentArchive:
    def __init__(self, store: DocumentStore) -> None:
        self._store = store

    def keep(self, ctx: BusinessContext, file_name: str, data: bytes, extension: str, sha256: str) -> int:
        stored_path = self._store.save(ctx.business.id, sha256, extension, data)
        meta = DocumentMeta(file_name, sha256, len(data), stored_path, DocumentType.SUPPLIER_BILL, None, None, None, None, None, "", {"method": "photo"})
        return ctx.repository(DocumentRepository).save_reference_document(meta, user_id=ctx.principal.user.id)


__all__ = ["FinanceDocumentArchive"]
