"""Product photos, stored with their business (table product_photos, migration 33): the shared data layer writes it,
the photo service (forqen/services/product_photos.py) checks and prepares what is stored."""

from __future__ import annotations

import base64
from dataclasses import dataclass

from .database import utc_now
from .repositories import TenantScopedRepository


@dataclass(frozen=True)
class ProductPhoto:
    product_id: int
    image: bytes
    mime: str
    width: int
    height: int
    background_removed: bool

    def data_uri(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.image).decode('ascii')}"


class ProductPhotoRepository(TenantScopedRepository):
    def get_all(self) -> dict[int, ProductPhoto]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT product_id, image, mime, width, height, background_removed FROM product_photos "
                                "WHERE business_id = ?", (self.business_id,)).fetchall()  # fmt: skip
        return {r["product_id"]: ProductPhoto(r["product_id"], bytes(r["image"]), r["mime"], r["width"], r["height"],
                                              bool(r["background_removed"])) for r in rows}  # fmt: skip

    def product_exists(self, product_id: int) -> bool:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT 1 FROM products WHERE business_id = ? AND id = ?", (self.business_id, product_id)).fetchone()
        return row is not None

    def save(self, photo: ProductPhoto, user_id: str | None) -> None:
        with self._db.transaction() as conn:
            conn.execute("INSERT INTO product_photos (business_id, product_id, image, mime, width, height, background_removed, updated_by, "
                         "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (business_id, product_id) DO UPDATE SET "
                         "image = excluded.image, mime = excluded.mime, width = excluded.width, height = excluded.height, "
                         "background_removed = excluded.background_removed, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
                         (self.business_id, photo.product_id, photo.image, photo.mime, photo.width, photo.height,
                          int(photo.background_removed), user_id, utc_now()))  # fmt: skip

    def delete(self, product_id: int) -> bool:
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM product_photos WHERE business_id = ? AND product_id = ?", (self.business_id, product_id))
        return cur.rowcount > 0


__all__ = ["ProductPhoto", "ProductPhotoRepository"]
