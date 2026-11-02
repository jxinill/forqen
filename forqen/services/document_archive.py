"""Port: keep a file with the business's documents.

Finance owns the document store and its table. The shared core defines this interface, the Finance module implements it, and
`app_factory` hands that implementation to Inventory, so a bill photo is stored like other uploads, in one folder per business, and
is deleted with the business, without Inventory importing Finance code or writing a Finance table.
"""

from __future__ import annotations

from typing import Protocol

from forqen.errors import ValidationError
from forqen.services.auth import BusinessContext


class DocumentArchive(Protocol):
    """Implemented by the Finance module."""

    def keep(self, ctx: BusinessContext, file_name: str, data: bytes, extension: str, sha256: str) -> int:
        """Stores the file and returns its document id. The same file twice is one document."""
        ...


class NoDocumentArchive:
    """Used when no module keeps documents."""

    def keep(self, ctx: BusinessContext, file_name: str, data: bytes, extension: str, sha256: str) -> int:
        raise ValidationError("Documents are not available in this copy of Forqen.")


__all__ = ["DocumentArchive", "NoDocumentArchive"]
