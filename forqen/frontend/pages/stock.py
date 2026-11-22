"""Products and stock (Stock.dc.html): All items, Purchases, Counts and adjustments, Supplier prices and Expiry.

All items lists products and stock in one list: the photo (or the initials tile), price, on hand with the reorder level,
last counted, days left (an estimate from the last 30 days of sales), value at cost and status. Counts and adjustments
leads with a quick count of one item. Expiry shows an honest empty state when no item tracks expiry. Every figure comes
from the existing inventory calculations."""

from __future__ import annotations

from forqen.i18n import tr

from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError
from forqen.models.dates import short_date
from forqen.models.identity import Permission
from forqen.models.money import money_view
from forqen.modules.inventory.calculations import StockStatus
from forqen.modules.inventory.service import CountEntry
from forqen.services.auth import BusinessContext

from ..design.components import empty_state
from ..state import flash, page_link, show_flash
from .inventory import adjustments as adjustments_page
from .inventory import counts as counts_page
from .inventory import expiry_page, supplier_prices
from .inventory import overview as inventory_overview
from .inventory.common import can_edit, demo_banner, empty_inventory, money, open_product, qty, status_text
from .money import kpi, kpi_row
from .product_photo import photos, tile
from .sales import products as sales_products
from .shell import SESSION_CREATE

KEY = "fq_stock"
FILTERS = ("all", "low", "slow", "uncounted")


def items_subtitle(services: AppServices, ctx: BusinessContext) -> str:
    summary = services.inventory.overview(ctx).summary
    if not summary.tracked_products:
        return tr("stock.no_stock_yet")
    with money_view((summary.stock_value_paise,)):
        return tr("stock.on_your_shelves", amount=money(summary.stock_value_paise))


def _status(stock) -> tuple[str, str]:
    if stock is None:
        return tr("stock.not_tracked"), "neutral"
    if StockStatus.LOW in stock.statuses or StockStatus.BELOW_ZERO in stock.statuses:
        return status_text(stock), "danger"
    if StockStatus.SLOW_MOVING in stock.statuses:
        return status_text(stock), "warning"
    if stock.statuses:
        return status_text(stock), "neutral"
    return tr("stock.in_stock"), "success"


def _days(stock) -> tuple[str, str]:
    if stock is None or stock.days_left is None:
        return (tr("stock.no_recent_sales") if stock is not None and stock.product.sales_reduce_stock and not stock.sold_last_30 else "—"), ""
    days = int(stock.days_left)
    return tr("stock.days", days=days), "bad" if days < 7 else "warn" if days < 14 else ""


# ----------------------------------------------------------------------------------------------------------- All items


def items(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        st.info(tr("inventory.stock_list.you_are_not_a_member_of"), icon=":material/info:")
        return
    show_flash()
    demo_banner(services, ctx, key="inventory_stock")
    overview = services.inventory.overview(ctx)
    summary = overview.summary
    products = services.inventory.products(ctx)
    if products:  # no products yet: the empty state below instead of four figures of "—"
        with money_view((summary.stock_value_paise, summary.dead_stock_value_paise)):
            kpi_row([
                kpi(tr("stock.stock_value"), money(summary.stock_value_paise) if summary.tracked_products else "—", tr("stock.at_average_cost"), strong=True),
                kpi(tr("stock.running_low"), tr("stock.n_items", count=summary.low_stock_products), tr("stock.at_or_below_reorder"),
                    "bad" if summary.low_stock_products else ""),
                kpi(tr("stock.not_selling"), money(summary.dead_stock_value_paise) if summary.dead_stock_products else "—",
                    tr("stock.no_sales_in", days=overview.slow_moving_days), "warn" if summary.dead_stock_products else ""),
                kpi(tr("stock.not_counted"), tr("stock.n_items", count=summary.not_counted_products), tr("stock.count_to_trust")),
            ], "fq-figures-stock")  # fmt: skip
    stocks = {s.product.id: s for s in overview.stocks}
    if not products:
        empty_inventory(services, ctx, key="inventory_stock", title=tr("inventory.stock_list.no_products_track_stock_yet"))
        return
    with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="center", key="fq-items-bar"):
        show = st.pills(tr("stock.show"), FILTERS, default="all", key=f"{KEY}_filter", label_visibility="collapsed",
                        format_func=lambda f: str(tr(f"stock.filter_{f}"))) or "all"  # fmt: skip
        search = st.text_input(tr("stock.search"), placeholder=tr("stock.search"), key=f"{KEY}_search", label_visibility="collapsed", width=300)
    wanted = {"low": StockStatus.LOW, "slow": StockStatus.SLOW_MOVING, "uncounted": StockStatus.NOT_COUNTED}.get(show)
    shown = [p for p in products if search.strip().lower() in p.name.lower() or search.strip().lower() in (p.sku or "").lower()]
    if wanted is not None:
        shown = [p for p in shown if p.id in stocks and wanted in stocks[p.id].statuses]
    shown.sort(key=lambda p: (p.id not in stocks, p.name.lower()))
    if not shown:
        empty_state(tr("inventory.stock_list.no_products_match"), tr("inventory.stock_list.change_the_search_or_the_filter"), glyph="⌕")
    else:
        _table(shown[:300], stocks, photos(services, ctx))
    st.caption(tr("stock.list_note"))
    names = {p.name: p.id for p in shown}
    with st.container(horizontal=True, wrap=True, gap="small", vertical_alignment="bottom", key="fq-items-open"):
        picked = st.selectbox(tr("stock.open_an_item"), [None, *names], format_func=lambda n: str(tr("inventory.stock_list.choose_a_product") if n is None else n),
                              key=f"{KEY}_open", width=360)  # fmt: skip
        if picked is not None and st.button(tr("stock.open"), key=f"{KEY}_open_go", icon=":material/open_in_new:"):
            open_product(names[picked])
    if ctx.can(Permission.SALES_EDIT):
        sales_products._add_form(services, ctx)  # "+ New" → Product opens it
    with st.expander(tr("stock.overview_detail"), icon=":material/inventory_2:"):
        inventory_overview.render(services, ctx)  # usage between counts, the largest count differences, and how stock is valued


def _table(products, stocks, pictures) -> None:
    with money_view([s.value_paise for s in stocks.values() if s.value_paise is not None]
                    + [p.default_price_paise for p in products if p.default_price_paise]):  # fmt: skip
        rows = []
        for p in products:
            s = stocks.get(p.id)
            status, tone = _status(s)
            days, days_tone = _days(s)
            on_hand = qty(s.expected, p) if s is not None and s.expected is not None else "—"
            reorder = tr("stock.reorder_at", level=qty(p.reorder_level, p)) if p.reorder_level is not None else tr("stock.no_reorder_level")
            counted = (f"{short_date(s.last_count_date)} · {qty(s.last_count_quantity, p)}" if s is not None and s.counted else
                       tr("inventory.stock_list.not_counted_yet") if s is not None else "—")  # fmt: skip
            value = (money(s.value_paise) if s.value_paise is not None else tr("common.cost_unknown")) if s is not None else "—"
            price = money(p.default_price_paise) if p.default_price_paise else "—"
            meta = " · ".join(x for x in (p.sku, p.kind.label if hasattr(p.kind, "label") else "") if x)
            rows.append(f'<tr><td><span class="fq-item">{tile(pictures.get(p.id), p.name)}<span><b>{escape(p.name)}</b><small>{escape(meta)}</small></span></span></td>'
                        f'<td class="r">{escape(price)}</td><td class="r"><b>{escape(on_hand)}</b><small>{escape(reorder)}</small></td>'
                        f'<td>{escape(counted)}</td><td class="r {days_tone}">{escape(days)}</td><td class="r">{escape(value)}</td>'
                        f'<td><span class="fq-badge {tone}">{escape(status)}</span></td></tr>')  # fmt: skip
    head = "".join(f"<th{' class=\"r\"' if right else ''}>{escape(tr(f'stock.col_{name}'))}</th>"
                   for name, right in (("item", False), ("price", True), ("on_hand", True), ("last_counted", False), ("days_left", True),
                                       ("value", True), ("status", False)))  # fmt: skip
    st.html(f'<div class="fq-table-wrap"><table class="fq-table"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


# ------------------------------------------------------------------------------------------------ Counts and adjustments


def counts(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is None:
        counts_page.render(services, ctx)
        return
    show_flash()
    left, right = st.columns([2, 3], gap="medium")
    with left, st.container(key="fq-card-quick-count"):
        _quick_count(services, ctx)
    with right, st.container(key="fq-card-recent-counts"):
        _recent(services, ctx)
    with st.expander(tr("stock.more_counts"), icon=":material/fact_check:", expanded=False):
        counts_page.render(services, ctx)
    with st.expander(tr("stock.adjustments"), icon=":material/tune:", expanded=st.session_state.pop(f"{KEY}_adjust", False)):
        adjustments_page.render(services, ctx)


def _quick_count(services: AppServices, ctx: BusinessContext) -> None:
    st.html(f'<div class="fq-cardhead"><h2>{escape(tr("stock.quick_count"))}</h2></div>')
    tracked = [p for p in services.inventory.products(ctx) if p.tracks_stock]
    if not tracked:
        st.caption(tr("inventory.counts.no_products_track_stock_yet_import"))
        return
    if not can_edit(ctx):
        st.caption(tr("stock.view_only"))
        return
    if services.inventory.data_state(ctx).has_demo:
        st.caption(tr("stock.demo_counts"))
        return
    stocks = {s.product.id: s for s in services.inventory.overview(ctx).stocks}
    by_id = {p.id: p for p in tracked}
    product_id = st.selectbox(tr("stock.item"), list(by_id), format_func=lambda i: str(by_id[i].name), key=f"{KEY}_count_item")
    product, stock = by_id[product_id], stocks.get(product_id)
    if stock is not None and stock.expected is not None:
        st.html(f'<p class="fq-card-note">{escape(tr("stock.expects", quantity=qty(stock.expected, product)))}</p>')
    with st.form(f"{KEY}_count_form", border=False, clear_on_submit=True):
        counted = st.text_input(tr("stock.counted", unit=product.unit.label), placeholder=tr("stock.how_many"), key=f"{KEY}_counted")
        with st.container(key="fq-strong-btn-save-count"):
            saved = st.form_submit_button(tr("stock.save_count"), width="stretch")
    if saved and counted.strip():
        try:
            services.inventory.record_counts(ctx, [CountEntry(product_id, counted.strip())], services.inventory.today())
        except ForqenError as exc:
            st.error(exc.user_message, icon=":material/error:")
        else:
            flash(tr("stock.count_saved", name=product.name))
            st.rerun()
    if st.button(tr("stock.record_damage"), key=f"{KEY}_damage", type="tertiary"):
        st.session_state[f"{KEY}_adjust"] = True
        st.rerun()


def _recent(services: AppServices, ctx: BusinessContext) -> None:
    st.html(f'<div class="fq-cardhead"><h2>{escape(tr("stock.recent_counts"))}</h2></div>')
    products = {p.id: p for p in services.inventory.products(ctx)}
    events = []
    for c in services.inventory.counts(ctx)[:30]:
        p = products.get(c.product_id)
        if p is None:
            continue
        if c.variance is None:
            what, change, tone = tr("stock.first_count", counted=qty(c.counted_quantity, p)), "—", ""
        else:
            what = tr("stock.count_vs", counted=qty(c.counted_quantity, p), expected=qty(c.expected_quantity, p))
            change = tr("stock.matches") if c.variance == 0 else ("+" if c.variance > 0 else "") + qty(c.variance, p)
            tone = "good" if c.variance == 0 else "bad"
        events.append((c.count_date, p.name, what, change, tone, c.counted_by_name or "—"))
    for a in services.inventory.adjustments(ctx)[:30]:
        p = products.get(a.product_id)
        if p is not None:
            events.append((a.adjustment_date, p.name, a.reason.label, ("+" if a.quantity_change > 0 else "") + qty(a.quantity_change, p),
                           "good" if a.quantity_change > 0 else "bad", a.created_by_name or "—"))  # fmt: skip
    events.sort(key=lambda e: e[0], reverse=True)
    if not events:
        st.caption(tr("stock.no_counts_yet"))
        return
    head = "".join(f"<th{' class=\"r\"' if n == 'change' else ''}>{escape(tr(f'stock.col_{n}'))}</th>" for n in ("date", "item", "what", "change", "by"))
    rows = "".join(f'<tr><td>{escape(short_date(d))}</td><td><b>{escape(name)}</b></td><td>{escape(what)}</td><td class="r {tone}"><b>{escape(change)}</b></td>'
                   f'<td>{escape(by)}</td></tr>' for d, name, what, change, tone, by in events[:12])  # fmt: skip
    st.html(f'<div class="fq-table-wrap"><table class="fq-table"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')


# ---------------------------------------------------------------------------------------------------- prices, expiry


def prices(services: AppServices, ctx: BusinessContext | None) -> None:
    supplier_prices.render(services, ctx)


def expiry(services: AppServices, ctx: BusinessContext | None) -> None:
    if ctx is not None and not services.inventory.expiry_overview(ctx):
        with st.container(key="fq-card-expiry-empty"):
            st.html(f'<div class="fq-empty-big"><h2>{escape(tr("stock.no_expiry_title"))}</h2><p>{escape(tr("stock.no_expiry_body"))}</p></div>')
            with st.container(horizontal=True, horizontal_alignment="center"):
                page_link("stock-item", tr("stock.choose_items_to_track"))
        return
    expiry_page.render(services, ctx)


__all__ = ["counts", "expiry", "items", "items_subtitle", "prices"]
_ = SESSION_CREATE
