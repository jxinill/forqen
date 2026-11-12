"""A product's photo (Phase 8.1): taken with the camera or uploaded, shown in lists in place of the initials tile.

With background removal installed on this computer, a preview offers Keep, Try again and Use the original photo;
without it, the original photo is kept, cropped square on a soft tile. Photos never go to an AI provider."""

from __future__ import annotations

from forqen.i18n import tr

import hashlib
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext
from forqen.services.product_photos import MAX_UPLOAD_BYTES, ProductPhoto

from ..design.components import section_title
from ..state import flash, scoped_key

KEY = "fq_photo"


def initials(name: str) -> str:
    """Two letters for the tile: the first letters of the first two words, or the first two letters of one word."""
    words = [w for w in name.replace("-", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].capitalize()
    return (words[0][0] + words[1][0]).upper()


def tile(photo: ProductPhoto | None, name: str, *, size: int = 44) -> str:
    """The product's photo on a soft tile, or its initials when it has none."""
    if photo is not None:
        return (f'<span class="fq-photo-tile" style="width:{size}px;height:{size}px">'
                f'<img src="{photo.data_uri()}" alt="{escape(name)}"></span>')  # fmt: skip
    return f'<span class="fq-initials-tile" style="width:{size}px;height:{size}px" aria-hidden="true">{escape(initials(name))}</span>'


def photos(services: AppServices, ctx: BusinessContext) -> dict[int, ProductPhoto]:
    try:
        return services.photos.photos(ctx) if services.photos else {}
    except ForqenError:
        return {}


def photo_section(services: AppServices, ctx: BusinessContext, product) -> None:
    """The photo on a product's own page, and (for people who may change products) taking or uploading a new one."""
    section_title(tr("product_photo.photo"))
    current = photos(services, ctx).get(product.id)
    left, right = st.columns([1, 3], gap="medium")
    left.html(tile(current, product.name, size=150))
    may_edit = services.photos is not None and (ctx.can(Permission.INVENTORY_EDIT) or ctx.can(Permission.SALES_EDIT))
    if not may_edit:
        if current is None:
            right.caption(tr("product_photo.no_photo_yet"))
        return
    state_key = scoped_key(f"{KEY}_{product.id}", ctx)
    state = st.session_state.setdefault(state_key, {"nonce": 0})
    with right:
        how = st.segmented_control(tr("product_photo.how"), ["camera", "upload"], default="upload", key=f"{state_key}_how",
                                   format_func=lambda h: str(tr("product_photo.take_a_photo") if h == "camera" else tr("product_photo.upload_a_photo")))  # fmt: skip
        if how == "camera":
            shot = st.camera_input(tr("product_photo.take_a_photo"), key=f"{state_key}_cam_{state['nonce']}")
        else:
            shot = st.file_uploader(tr("product_photo.choose_a_photo"), type=["jpg", "jpeg", "png", "webp"], key=f"{state_key}_file_{state['nonce']}",
                                    help=tr("product_photo.limits", mb=MAX_UPLOAD_BYTES // (1024 * 1024)))  # fmt: skip
        can_cut = services.photos.can_remove_background
        if not can_cut:
            st.caption(tr("product_photo.no_background_removal"))
        else:
            st.caption(tr("product_photo.background_on_this_computer"))
        if shot is not None:
            data = shot.getvalue()
            digest = hashlib.sha256(data).hexdigest()
            if state.get("digest") != digest:
                try:
                    state.update(digest=digest, prepared=services.photos.prepare(ctx, data, remove_background=can_cut), data=data)
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                    state.pop("prepared", None)
            prepared = state.get("prepared")
            if prepared:
                _preview(services, ctx, product, state, prepared)
        if current is not None and st.button(tr("product_photo.remove_photo"), key=f"{state_key}_remove", icon=":material/delete:"):
            services.photos.remove(ctx, product.id)
            flash(tr("product_photo.photo_removed"))
            st.rerun()


def _preview(services: AppServices, ctx: BusinessContext, product, state: dict, prepared: tuple[bytes, str, bool]) -> None:
    image, _, removed = prepared
    st.image(image, caption=tr("product_photo.preview_cut") if removed else tr("product_photo.preview_original"), width=220)
    row = st.container(horizontal=True, wrap=True, gap="small", key=f"fq-photo-actions-{product.id}")
    with row:
        if st.button(tr("product_photo.keep"), type="primary", key=f"{KEY}_keep_{product.id}", icon=":material/check:"):
            _save(services, ctx, product, state, prepared)
        if st.button(tr("product_photo.try_again"), key=f"{KEY}_again_{product.id}", icon=":material/refresh:"):
            state.clear()
            state["nonce"] = state.get("nonce", 0) + 1
            st.rerun()
        if removed and st.button(tr("product_photo.use_original"), key=f"{KEY}_original_{product.id}", icon=":material/image:"):
            try:
                original = services.photos.prepare(ctx, state["data"], remove_background=False)
            except ForqenError as exc:
                st.error(exc.user_message, icon=":material/error:")
            else:
                _save(services, ctx, product, state, original)


def _save(services: AppServices, ctx: BusinessContext, product, state: dict, prepared) -> None:
    try:
        services.photos.save(ctx, product.id, prepared)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
        return
    nonce = state.get("nonce", 0) + 1
    state.clear()
    state["nonce"] = nonce
    flash(tr("product_photo.photo_saved"))
    st.rerun()


__all__ = ["initials", "photo_section", "photos", "tile"]
