"""Private storage for uploaded documents.

Files are stored under the app's data folder (git-ignored, local to this computer), in one
folder per business, named only by their SHA-256 hash: user-supplied file names never become
paths, so path traversal is impossible. Files are written as data and never opened or executed.
"""

from __future__ import annotations

from forqen.i18n import tr

import re
from pathlib import Path

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_EXTENSIONS = {".csv", ".xlsx", ".pdf", ".jpg", ".png", ".xml"}


class DocumentStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def path_for(self, business_id: str, sha256: str, extension: str) -> Path:
        if not _SAFE_ID.match(business_id) or not _SHA.match(sha256) or extension not in _EXTENSIONS:
            raise ValueError(tr("finance.documents.storage.unsafe_document_storage_key"))
        path = (self.root / business_id / f"{sha256}{extension}").resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError(tr("finance.documents.storage.unsafe_document_storage_path"))
        return path

    def save(self, business_id: str, sha256: str, extension: str, data: bytes) -> str:
        """Store the file (once) and return its path relative to the store root."""
        path = self.path_for(business_id, sha256, extension)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            temporary = path.with_suffix(path.suffix + ".part")
            temporary.write_bytes(data)
            temporary.replace(path)
        return str(path.relative_to(self.root.resolve())).replace("\\", "/")

    def remove(self, business_id: str, sha256: str, extension: str) -> None:
        self.path_for(business_id, sha256, extension).unlink(missing_ok=True)

    def exists(self, business_id: str, sha256: str, extension: str) -> bool:
        return self.path_for(business_id, sha256, extension).exists()
