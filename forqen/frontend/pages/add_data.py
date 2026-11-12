"""Add data (AddData.dc.html): every import in one place, and the recent imports with Undo.

Each source opens a short dialog (the four steps: choose the file, check the details, review, done), whose "Next" opens
that source's own import page, where the file is chosen and checked; nothing is saved before the review. Each source is
shown only to people who may add those records. Recent imports come from the finance, sales, inventory and Tally import
records; Undo removes an import with everything it added, as each import page always could."""

from __future__ import annotations

from forqen.i18n import tr

from dataclasses import dataclass
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..design.components import empty_state
from ..state import SESSION_PAGES, flash, show_flash
from .finance import bills as bills_page
from .finance import documents, import_page
from .inventory import bill_photo
from .inventory import counts as counts_page
from .inventory import purchases as purchases_page
from .money import when

KEY = "fq_add"
STEPS = ("choose", "check", "review", "done")


@dataclass(frozen=True)
class Source:
    key: str
    icon: str  # Material icon name
    tone: str  # the tile's tint: info, warning, danger, success, neutral
    url_path: str
    permission: Permission
    group: str  # "quick" or "sheet"


SOURCES = (
    Source("bank", "account_balance", "info", "add-data-bank", Permission.FINANCE_EDIT, "quick"),
    Source("tally", "description", "warning", "add-data-tally", Permission.FINANCE_EDIT, "quick"),
    Source("photo", "photo_camera", "danger", "add-data-photo", Permission.INVENTORY_EDIT, "quick"),
    Source("sales", "table_view", "success", "add-data-sales", Permission.SALES_EDIT, "sheet"),
    Source("transactions", "table_view", "info", "add-data-transactions", Permission.FINANCE_EDIT, "sheet"),
    Source("purchases", "inventory_2", "neutral", "add-data-purchases", Permission.INVENTORY_EDIT, "sheet"),
    Source("bills", "request_quote", "danger", "add-data-bills", Permission.FINANCE_EDIT, "sheet"),
    Source("counts", "fact_check", "success", "add-data-counts", Permission.INVENTORY_EDIT, "sheet"),
)


def sources_for(ctx: BusinessContext | None) -> list[Source]:
    return [s for s in SOURCES if ctx is not None and ctx.can(s.permission)]


def render(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        empty_state(tr("add_data.no_business"), tr("add_data.no_business_body"))
        return
    show_flash()
    shown = sources_for(ctx)
    if not shown:
        st.info(tr("add_data.view_only", label=ctx.role.label), icon=":material/lock:")
        return
    left, right = st.columns([3, 2], gap="large")
    with left, st.container(key="fq-card-sources"):
        for group in ("quick", "sheet"):
            items = [s for s in shown if s.group == group]
            if not items:
                continue
            st.html(f'<p class="fq-group-label">{escape(tr(f"add_data.group_{group}"))}</p>')
            for s in items:
                with st.container(horizontal=True, wrap=True, vertical_alignment="center", gap="medium", key=f"fq-source-{s.key}"):
                    st.html(f'<div class="fq-source"><span class="fq-source-tile {s.tone}"><span class="msr" aria-hidden="true">{s.icon}</span></span>'
                            f'<span><b>{escape(tr(f"add_data.{s.key}_title"))}</b><small>{escape(tr(f"add_data.{s.key}_detail"))}</small></span></div>',
                            width="stretch")  # fmt: skip
                    with st.container(width="content", key=f"fq-strong-btn-source-{s.key}"):
                        if st.button(tr(f"add_data.{s.key}_button"), key=f"{KEY}_{s.key}"):
                            _dialog(s)
        st.html(f'<p class="fq-card-note">{escape(tr("add_data.prefer_typing"))}</p>')
    with right, st.container(key="fq-card-imports"):
        _recent(services, ctx)


def _dialog(source: Source) -> None:
    st.dialog(tr(f"add_data.{source.key}_title"), width="medium")(_steps)(source)


def _steps(source: Source) -> None:
    """The four steps, the first one here: what to bring and what happens to it; the source's page takes the file."""
    bars = "".join(f'<li class="{"on" if i == 0 else ""}"><span></span>{escape(tr(f"add_data.step_{step}"))}</li>' for i, step in enumerate(STEPS))
    st.html(f'<ol class="fq-steps">{bars}</ol>'
            f'<div class="fq-drop"><span class="msr" aria-hidden="true">upload</span><b>{escape(tr(f"add_data.{source.key}_drop"))}</b>'
            f'<small>{escape(tr(f"add_data.{source.key}_formats"))}</small></div>'
            f'<p class="fq-card-note">{escape(tr(f"add_data.{source.key}_note"))}</p>')  # fmt: skip
    with st.container(horizontal=True, gap="small", key="fq-steps-actions"):
        if st.button(tr("add_data.cancel"), key=f"{KEY}_cancel_{source.key}"):
            st.rerun()
        st.space("stretch")
        with st.container(width="content", key=f"fq-accent-btn-next-{source.key}"):
            if st.button(tr("add_data.next_choose_file"), key=f"{KEY}_next_{source.key}", icon=":material/arrow_forward:"):
                page = st.session_state.get(SESSION_PAGES, {}).get(source.url_path)
                if page is not None:
                    st.switch_page(page)


# ----------------------------------------------------------------------------------------------------- recent imports


@dataclass(frozen=True)
class Imported:
    what: str
    file: str
    created_at: str
    added: str
    undo: object | None  # a callable that removes the import, when this person may


def recent_imports(services: AppServices, ctx: BusinessContext) -> list[Imported]:
    """Imports of this business that people made (demo data left out), newest first, each with Undo where allowed."""
    out: list[Imported] = []
    tally_files: set[str] = set()
    if ctx.can(Permission.FINANCE_VIEW):
        for t in services.tally.imports(ctx):
            tally_files.add(t.file_name)
            undo = (lambda i=t.id: services.tally.undo(ctx, i)) if ctx.can(Permission.FINANCE_EDIT) else None
            out.append(Imported(tr("add_data.tally_title"), t.file_name, t.created_at, tr("add_data.n_records", count=t.created), undo))
        for b in services.finance.import_batches(ctx):
            if b.is_demo or b.source_name in tally_files:
                continue
            undo = (lambda i=b.id: services.finance.delete_import(ctx, i)) if ctx.can(Permission.FINANCE_EDIT) else None
            out.append(Imported(tr("add_data.transactions_title"), b.source_name, b.created_at, tr("add_data.n_rows", count=b.rows_imported), undo))
    if ctx.can(Permission.SALES_VIEW):
        for b in services.sales.import_batches(ctx):
            if not b.is_demo:
                undo = (lambda i=b.id: services.sales.delete_import(ctx, i)) if ctx.can(Permission.SALES_EDIT) else None
                out.append(Imported(tr("add_data.sales_title"), b.source_name, b.created_at, tr("add_data.n_orders", count=b.orders_imported), undo))
    if ctx.can(Permission.INVENTORY_VIEW):
        for b in services.inventory.import_batches(ctx):
            if not b.is_demo:
                what = tr("add_data.counts_title") if "count" in b.kind else tr("add_data.purchases_title")
                undo = (lambda i=b.id: services.inventory.delete_import(ctx, i)) if ctx.can(Permission.INVENTORY_EDIT) else None
                out.append(Imported(what, b.source_name, b.created_at, tr("add_data.n_records", count=b.records_imported), undo))
    return sorted(out, key=lambda i: i.created_at, reverse=True)


def _recent(services: AppServices, ctx: BusinessContext) -> None:
    st.html(f'<div class="fq-cardhead"><h2>{escape(tr("add_data.recent_imports"))}</h2></div>')
    found = recent_imports(services, ctx)
    if not found:
        st.html(f'<p class="fq-panel-empty">{escape(tr("add_data.no_imports"))}</p>')
    for n, item in enumerate(found[:8]):
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"fq-import-row-{n}"):
            st.html(f'<div class="fq-import"><b>{escape(item.what)}</b><small>{escape(item.file)} · {escape(when(item.created_at))}</small></div>',
                    width="stretch")  # fmt: skip
            st.html(f'<span class="fq-import-added">{escape(item.added)}</span>', width="content")
            if item.undo is not None and st.button(tr("add_data.undo"), key=f"{KEY}_undo_{n}", type="tertiary"):
                try:
                    item.undo()
                except ForqenError as exc:
                    st.error(exc.user_message, icon=":material/error:")
                else:
                    flash(tr("add_data.undone", what=item.what, file=item.file))
                    st.rerun()
    st.html(f'<p class="fq-card-note">{escape(tr("add_data.no_duplicates"))}</p>')


# ------------------------------------------------------------------------------------------- each source's import page


def bank(services: AppServices, ctx: BusinessContext | None) -> None:
    documents.render(services, ctx)


def photo(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        bill_photo.add_from_photo(services, ctx)


def transactions(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        import_page.render_body(services, ctx)


def purchases(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        purchases_page._import(services, ctx)


def bills(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        bills_page._import(services, ctx)


def counts(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None:
        counts_page._import(services, ctx)


__all__ = ["SOURCES", "bank", "bills", "counts", "photo", "purchases", "recent_imports", "render", "sources_for", "transactions"]
