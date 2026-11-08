"""Product photos (Phase 8.1): one photo per product, taken with the camera or uploaded, shown in lists in place of the
initials tile.

* A photo is checked (size, kind, pixel count) before it is opened, then decoded and drawn again from its pixels only:
  where it was taken, the camera, the date, its colour profile and any other metadata never survive, and it is resized
  to at most 800 pixels on its longest side.
* It is stored in the database with its business (product_photos, migration 33) and deleted with the product or the
  business. Only people who may change products add or remove photos; anyone who may see products sees them.
* The background can be removed on this computer (forqen/services/background.py), never by an AI provider. When the
  remover is not installed or fails, the photo is kept as it is, cropped square on a soft tile.
"""

from __future__ import annotations

from forqen.i18n import tr

import base64
import io
from dataclasses import dataclass

from forqen.data.database import utc_now
from forqen.data.repositories import TenantScopedRepository
from forqen.errors import NotFoundError, ValidationError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # a phone photo is well under this
MAX_PIXELS = 40_000_000  # a real photo is well under this; a decompression bomb is not
MAX_SIDE = 800  # stored photos: at most this many pixels on the longest side
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")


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


def _open(data: bytes):
    """The uploaded image, checked before it is decoded: size, kind and pixel count."""
    from PIL import Image, UnidentifiedImageError

    if not data:
        raise ValidationError(tr("services.product_photos.choose_a_photo"))
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationError(tr("services.product_photos.too_big", mb=MAX_UPLOAD_BYTES // (1024 * 1024)))
    try:
        image = Image.open(io.BytesIO(data))
        if image.format not in ALLOWED_FORMATS:
            raise ValidationError(tr("services.product_photos.not_a_photo"))
        if image.width * image.height > MAX_PIXELS:
            raise ValidationError(tr("services.product_photos.too_many_pixels"))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValidationError(tr("services.product_photos.not_a_photo")) from exc
    return image


def clean_photo(data: bytes):
    """The photo upright, at most MAX_SIDE pixels on its longest side, rebuilt from its pixels only (no metadata)."""
    from PIL import Image, ImageOps

    image = _open(data)
    upright = ImageOps.exif_transpose(image)
    mode = "RGBA" if upright.mode in ("RGBA", "LA", "P") and "transparency" in upright.info or upright.mode in ("RGBA", "LA") else "RGB"
    upright = upright.convert(mode)
    upright.thumbnail((MAX_SIDE, MAX_SIDE))
    return Image.frombytes(mode, upright.size, upright.tobytes())  # only the pixels: no EXIF, GPS, ICC or text chunks


def encode(image) -> tuple[bytes, str]:
    """A photo with a see-through background as PNG, any other as JPEG. Nothing but the pixels is written."""
    out = io.BytesIO()
    if image.mode == "RGBA":
        image.save(out, "PNG", optimize=True)
        return out.getvalue(), "image/png"
    image.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue(), "image/jpeg"


def square_on_tile(image):
    """The original photo, cropped square around its middle (shown on a soft tile in lists)."""
    from PIL import ImageOps

    side = min(image.size)
    return ImageOps.fit(image, (side, side), centering=(0.5, 0.5))


class ProductPhotoService:
    def __init__(self, remover=None) -> None:
        self._remover = remover  # forqen.services.background.BackgroundRemover, or None when not installed

    @property
    def can_remove_background(self) -> bool:
        return self._remover is not None and self._remover.available()

    def photos(self, ctx: BusinessContext) -> dict[int, ProductPhoto]:
        ctx.require_any(Permission.INVENTORY_VIEW, Permission.SALES_VIEW)
        return ctx.repository(ProductPhotoRepository).get_all()

    def prepare(self, ctx: BusinessContext, data: bytes, *, remove_background: bool) -> tuple[bytes, str, bool]:
        """A preview to show before saving: (image bytes, media type, background removed). Nothing is stored yet.
        Removing the background happens on this computer; if it cannot, the original photo is cropped square instead."""
        ctx.require_any(Permission.INVENTORY_EDIT, Permission.SALES_EDIT)
        image = clean_photo(data)
        if remove_background and self.can_remove_background:
            try:
                cut = self._remover.remove(image)
            except Exception:  # noqa: BLE001  (the remover is optional: any failure keeps the original photo)
                cut = None
            if cut is not None:
                image_bytes, mime = encode(cut)
                return image_bytes, mime, True
        image_bytes, mime = encode(square_on_tile(image))
        return image_bytes, mime, False

    def save(self, ctx: BusinessContext, product_id: int, prepared: tuple[bytes, str, bool]) -> ProductPhoto:
        """Store a prepared photo for a product of this business (replacing any earlier one)."""
        ctx.require_any(Permission.INVENTORY_EDIT, Permission.SALES_EDIT)
        repo = ctx.repository(ProductPhotoRepository)
        if not repo.product_exists(product_id):
            raise NotFoundError(tr("services.product_photos.no_such_product"))
        image_bytes, mime, removed = prepared
        if mime not in ("image/png", "image/jpeg") or len(image_bytes) > MAX_UPLOAD_BYTES:
            raise ValidationError(tr("services.product_photos.not_a_photo"))
        checked = clean_photo(image_bytes)  # a prepared photo is checked again: only ForQen's own output is stored
        image_bytes, mime = encode(checked)
        photo = ProductPhoto(product_id, image_bytes, mime, checked.width, checked.height, removed)
        repo.save(photo, ctx.principal.user.id)
        ctx.audit_log().record("product.photo_saved", user_id=ctx.principal.user.id,
                               details=f"Saved a photo for product {product_id}" + (" (background removed on this computer)." if removed else "."))  # fmt: skip
        return photo

    def remove(self, ctx: BusinessContext, product_id: int) -> None:
        ctx.require_any(Permission.INVENTORY_EDIT, Permission.SALES_EDIT)
        if ctx.repository(ProductPhotoRepository).delete(product_id):
            ctx.audit_log().record("product.photo_removed", user_id=ctx.principal.user.id, details=f"Removed the photo of product {product_id}.")


__all__ = ["ALLOWED_FORMATS", "MAX_PIXELS", "MAX_SIDE", "MAX_UPLOAD_BYTES", "ProductPhoto", "ProductPhotoRepository", "ProductPhotoService",
           "clean_photo", "encode", "square_on_tile"]  # fmt: skip
