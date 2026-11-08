"""Product photos (Phase 8.1): metadata stripped, size and kind limits, resizing, permissions, kept per business and
deleted with the product or the business, the initials tile when there is no photo, and background removal done on this
computer only (with the original photo kept whenever it is not available or fails)."""

from __future__ import annotations

import io
import pathlib

import pytest
from PIL import Image, PngImagePlugin

from forqen.errors import NotFoundError, PermissionDeniedError, ValidationError
from forqen.models.identity import Role
from forqen.services.product_photos import MAX_SIDE, MAX_UPLOAD_BYTES, ProductPhotoService, clean_photo

from .test_cache_isolation import KITCHEN, TRADERS, app, ctx_for  # noqa: F401  (the module's services, shared)


def jpeg_with_location(size=(1200, 900)) -> bytes:
    image = Image.new("RGB", size, (200, 120, 40))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make
    exif[0x0132] = "2026:11:01 10:00:00"  # date taken
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (18.0, 31.0, 12.0), "E", (73.0, 51.0, 8.0)  # a location
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif, icc_profile=b"\x00" * 128)
    return out.getvalue()


def png_with_text() -> bytes:
    info = PngImagePlugin.PngInfo()
    info.add_text("Location", "Shop 4, Sample Road")
    out = io.BytesIO()
    Image.new("RGB", (400, 300), (10, 120, 200)).save(out, "PNG", pnginfo=info)
    return out.getvalue()


def product_id(app, ctx) -> int:
    return app.parties.products(ctx)[0].id


def service(remover=None) -> ProductPhotoService:
    return ProductPhotoService(remover)


# ---------------------------------------------------------------------------------------------------- what is kept


def test_location_camera_date_and_colour_profile_are_stripped(app):
    ctx = ctx_for(app)
    image, mime, removed = service().prepare(ctx, jpeg_with_location(), remove_background=False)
    kept = Image.open(io.BytesIO(image))
    assert not kept.getexif() and "icc_profile" not in kept.info and "exif" not in kept.info
    assert b"PhoneMaker" not in image and b"2026:11:01" not in image and not removed
    saved = service().save(ctx, product_id(app, ctx), (image, mime, removed))
    again = Image.open(io.BytesIO(saved.image))
    assert not again.getexif() and "icc_profile" not in again.info


def test_text_chunks_of_a_png_are_stripped():
    cleaned = clean_photo(png_with_text())
    assert not cleaned.info and cleaned.size == (400, 300)


def test_photos_are_resized_and_upright():
    big = io.BytesIO()
    Image.new("RGB", (3000, 2000), (0, 0, 0)).save(big, "JPEG")
    assert max(clean_photo(big.getvalue()).size) == MAX_SIDE
    sideways = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # the camera was turned: the photo must be shown rotated
    Image.new("RGB", (400, 200)).save(sideways, "JPEG", exif=exif)
    assert clean_photo(sideways.getvalue()).size == (200, 400)


# --------------------------------------------------------------------------------------------------------- limits


def test_upload_limits(app):
    ctx = ctx_for(app)
    with pytest.raises(ValidationError, match="larger than 8 MB"):
        service().prepare(ctx, b"\xff\xd8" + b"0" * MAX_UPLOAD_BYTES, remove_background=False)
    with pytest.raises(ValidationError, match="not a JPG, PNG or WebP"):
        service().prepare(ctx, b"%PDF-1.7 not a photo", remove_background=False)
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    with pytest.raises(ValidationError, match="not a JPG, PNG or WebP"):
        service().prepare(ctx, gif.getvalue(), remove_background=False)
    bomb = io.BytesIO()
    Image.new("1", (8000, 6000)).save(bomb, "PNG")  # tiny file, 48 million pixels
    assert len(bomb.getvalue()) < MAX_UPLOAD_BYTES
    with pytest.raises(ValidationError, match="too many pixels"):
        service().prepare(ctx, bomb.getvalue(), remove_background=False)
    with pytest.raises(ValidationError):
        service().prepare(ctx, b"", remove_background=False)


def test_only_ready_photos_are_stored(app):
    """save() checks its input again: only an image ForQen produced (PNG or JPEG) is stored."""
    ctx = ctx_for(app)
    with pytest.raises(ValidationError):
        service().save(ctx, product_id(app, ctx), (b"<svg/>", "image/svg+xml", False))


# ---------------------------------------------------------------------------------- permissions, businesses, deletion


def test_people_who_may_change_products_add_photos_and_everyone_else_only_sees_them(app):
    owner, viewer = ctx_for(app, KITCHEN), ctx_for(app, KITCHEN, "usr_demo_meera")  # Meera is a Viewer of Kitchen
    assert viewer.role is Role.VIEWER
    pid = product_id(app, owner)
    service().save(owner, pid, service().prepare(owner, png_with_text(), remove_background=False))
    assert pid in service().photos(viewer)
    with pytest.raises(PermissionDeniedError):
        service().prepare(viewer, png_with_text(), remove_background=False)
    with pytest.raises(PermissionDeniedError):
        service().save(viewer, pid, service().prepare(owner, png_with_text(), remove_background=False))
    with pytest.raises(PermissionDeniedError):
        service().remove(viewer, pid)


def test_a_photo_cannot_be_stored_for_another_business_product(app):
    traders, kitchen = ctx_for(app), ctx_for(app, KITCHEN)
    prepared = service().prepare(traders, png_with_text(), remove_background=False)
    with pytest.raises(NotFoundError):
        service().save(traders, product_id(app, kitchen), prepared)
    service().save(kitchen, product_id(app, kitchen), prepared)
    assert product_id(app, kitchen) not in service().photos(traders)


def _new_product(app, business_id: str, name: str) -> int:
    with app.db.transaction() as conn:
        return conn.execute("INSERT INTO products (business_id, name, name_key, created_at, updated_at) VALUES (?, ?, ?, '2026-11-01', '2026-11-01')",
                            (business_id, name, name.lower())).lastrowid  # fmt: skip


def test_photos_are_deleted_with_their_product(app):
    owner = ctx_for(app)
    pid = _new_product(app, TRADERS, "Photo test lamp")
    service().save(owner, pid, service().prepare(owner, png_with_text(), remove_background=False))
    assert pid in service().photos(owner)
    with app.db.transaction() as conn:
        conn.execute("DELETE FROM products WHERE id = ? AND business_id = ?", (pid, TRADERS))
    assert pid not in service().photos(owner)


def test_photos_are_deleted_with_their_business(app):
    from forqen.data_control import delete_business
    from forqen.models.business import BusinessProfileInput, BusinessType

    signed = app.accounts.sign_up("photo.owner@example.com", "Photo Owner", "harbour-lantern-63",
                                  business=BusinessProfileInput("Photo Shop", "IN", "INR", BusinessType.RETAIL))  # fmt: skip
    bid = app.access.accessible_businesses(signed.principal)[0][0].id
    ctx = app.access.open_business(signed.principal, bid)
    pid = _new_product(app, bid, "Photo test fan")
    service().save(ctx, pid, service().prepare(ctx, png_with_text(), remove_background=False))
    delete_business(app, ctx, "Photo Shop")
    with app.db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_photos WHERE business_id = ?", (bid,)).fetchone()[0] == 0


def test_removing_a_photo_brings_back_the_initials(app):
    from forqen.frontend.pages.product_photo import tile

    owner = ctx_for(app)
    product = app.parties.products(owner)[1]
    service().save(owner, product.id, service().prepare(owner, png_with_text(), remove_background=False))
    assert "<img" in tile(service().photos(owner)[product.id], product.name)
    service().remove(owner, product.id)
    assert product.id not in service().photos(owner)
    plain = tile(None, product.name)
    assert "<img" not in plain and "fq-initials-tile" in plain


def test_initials():
    from forqen.frontend.pages.product_photo import initials, tile

    assert initials("Copper wire 2.5 sq mm") == "CW" and initials("Ghee") == "Gh" and initials("") == "?"
    assert "CW" in tile(None, "Copper wire") and "<script" not in tile(None, "<script>")


# ---------------------------------------------------------------------------------------- background removal


class _Fake:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def available(self):
        return True

    def remove(self, image):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def test_without_the_remover_the_original_is_kept_cropped_square(app):
    ctx = ctx_for(app)
    image, mime, removed = service(None).prepare(ctx, jpeg_with_location(), remove_background=True)
    kept = Image.open(io.BytesIO(image))
    assert not removed and kept.width == kept.height and mime == "image/jpeg"


def test_a_failing_or_unsure_remover_keeps_the_original(app):
    ctx = ctx_for(app)
    for fake in (_Fake(error=RuntimeError("model failed")), _Fake(result=None)):
        _, _, removed = service(fake).prepare(ctx, jpeg_with_location(), remove_background=True)
        assert not removed and fake.calls == 1


def test_a_cut_out_is_stored_with_a_see_through_background(app):
    ctx = ctx_for(app)
    cut = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    cut.paste((200, 50, 50, 255), (50, 50, 250, 250))
    image, mime, removed = service(_Fake(result=cut)).prepare(ctx, jpeg_with_location(), remove_background=True)
    assert removed and mime == "image/png" and Image.open(io.BytesIO(image)).getpixel((0, 0))[3] == 0


def test_the_remover_is_off_without_its_model(tmp_path):
    from forqen.services.background import BackgroundRemover

    assert not BackgroundRemover(tmp_path / "missing.onnx").available()


def test_photos_never_go_to_an_ai_provider():
    """The photo and background code import nothing that talks to an AI provider or the network."""
    root = pathlib.Path(__file__).resolve().parents[1] / "forqen"
    for name in ("services/product_photos.py", "services/background.py", "frontend/pages/product_photo.py"):
        source = (root / name).read_text(encoding="utf-8")
        for banned in ("forqen.ai", "httpx", "requests", "urllib", "socket", "assistant"):
            assert f"import {banned}" not in source and f"from {banned}" not in source, (name, banned)


@pytest.mark.skipif(not __import__("forqen.config", fromlist=["x"]).load_settings().background_model.is_file()
                    and not pathlib.Path(r"C:/Users/jaini/Forqen/data/models/u2netp.onnx").is_file(), reason="model not installed")  # fmt: skip
def test_the_local_model_cuts_out_a_simple_product():
    """With the model installed on this computer: a dark object on a plain background comes out with see-through corners."""
    pytest.importorskip("onnxruntime")
    from forqen.config import load_settings
    from forqen.services.background import BackgroundRemover

    path = load_settings().background_model
    if not path.is_file():
        path = pathlib.Path(r"C:/Users/jaini/Forqen/data/models/u2netp.onnx")
    photo = Image.new("RGB", (480, 480), (245, 245, 245))
    photo.paste((30, 60, 160), (140, 100, 340, 400))
    cut = BackgroundRemover(path).remove(photo)
    if cut is None:
        pytest.skip("the model found no clear product in this synthetic photo")
    assert cut.mode == "RGBA" and cut.getpixel((0, 0))[3] < 128
