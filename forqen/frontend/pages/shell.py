"""The signed-in app's frame (Phase 8.1): the sidebar, a section's heading and tabs, the "+ New" menu, the phone's
bottom bar, and the pages behind old addresses.

The sidebar is drawn here rather than by Streamlit (st.navigation runs hidden): it lists the sections in a fixed order
with Settings at the bottom, marks the section of the page that is open (also on a tab or an item's own page), and
leaves out a section with no tab the reader may see. The bell beside the logo opens the alerts panel (alerts_panel.py).
"""

from __future__ import annotations

from forqen.i18n import Lazy, lt, tr

from collections.abc import Callable
from dataclasses import dataclass
from html import escape

import streamlit as st

from forqen.app_factory import AppServices
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext

from ..design.components import headline, plain_page
from ..state import SESSION_PAGES, register_pages
from .sections import ADD_DATA, ALL_SECTIONS, SECTIONS, SETTINGS, SETTINGS_GROUPS, Section, Tab, old_addresses, section_visible

SESSION_CREATE = "fq_create"  # the "+ New" choice a page opens its form for, once
SESSION_OPEN_ALERTS = "fq_open_alerts"  # open the alerts panel on the next page (the old Alerts address)


@dataclass(frozen=True)
class Create:
    """One item of the "+ New" menu: the page whose form it opens, and the permission it needs."""

    key: str
    label: Lazy
    icon: str
    url_path: str
    permission: Permission


CREATE_MENU: tuple[Create, ...] = (
    Create("invoice", lt("shell.new_invoice"), "receipt_long", "payments-documents", Permission.FINANCE_EDIT),
    Create("quotation", lt("shell.new_quotation"), "request_quote", "payments-documents", Permission.FINANCE_EDIT),
    Create("bill", lt("shell.new_bill"), "description", "payments-pay", Permission.FINANCE_EDIT),
    Create("expense", lt("shell.new_expense"), "shopping_bag", "money-bank", Permission.FINANCE_EDIT),
    Create("customer", lt("shell.new_customer"), "person_add", "sales-customers", Permission.SALES_EDIT),
    Create("product", lt("shell.new_product"), "add_box", "stock", Permission.SALES_EDIT),
    Create("purchase", lt("shell.new_purchase"), "local_shipping", "stock-purchases", Permission.INVENTORY_EDIT),
    Create("payment", lt("shell.new_payment_received"), "payments", "payments", Permission.FINANCE_EDIT),
)


def create_items(ctx: BusinessContext | None) -> list[Create]:
    return [c for c in CREATE_MENU if ctx is not None and ctx.can(c.permission)]


def wants_create(kind: str) -> bool:
    """True once, on the page the "+ New" menu opened for `kind`: that page shows its form opened, scrolled into view."""
    if st.session_state.get(SESSION_CREATE) == kind:
        del st.session_state[SESSION_CREATE]
        import streamlit.components.v1 as components

        with st.container(key="fq-scroll-to-form"):
            components.html(_SCROLL_TO_FORM.replace("{kind}", kind), height=0)
        return True
    return False


# Inside a function: a script-level "const top" is refused by the browser, because window.top already exists.
_SCROLL_TO_FORM = """<script>
(function () { // form: {kind}
  setTimeout(() => { const open = window.parent.document.querySelector('[data-testid="stExpander"] details[open]');
    if (open) open.scrollIntoView({behavior: "smooth", block: "start"}); }, 700);
})();
</script>"""


# --------------------------------------------------------------------------------------------------- pages and redirects


@dataclass
class Navigation:
    pages: dict[str, st.Page]  # address → page (tabs, hidden pages and old addresses)
    entries: list[tuple[str, str, str, str]]  # sidebar: (key, label, icon, address), in order; Settings last
    owner: dict[str, str]  # address → the sidebar entry it belongs to


def build(page: Callable[..., st.Page], services: AppServices, ctx: BusinessContext | None,
          home: st.Page, assistant: st.Page, extra: list[st.Page]) -> Navigation:  # fmt: skip
    """Every page of the signed-in app. `page(render, title, icon, url_path)` wraps a renderer in the app's error handling."""
    pages: dict[str, st.Page] = {"home": home, "assistant": assistant}
    entries = [("home", tr("nav.home"), "home", "home"), ("assistant", tr("nav.assistant"), "forum", "assistant")]
    owner = {"home": "home", "assistant": "assistant"}
    landing: dict[str, str] = {}  # section key → its first tab the reader may see
    for section in ALL_SECTIONS:
        shown = section.visible(ctx)
        if not section_visible(section, ctx):
            continue
        landing[section.key] = (shown[0] if shown else section.tabs[0]).url_path
        for tab in (*section.tabs, *section.hidden):
            if not tab.allowed(ctx):
                continue
            pages[tab.url_path] = page(_tab_page(services, ctx, section, tab), tab.title, section.icon, tab.url_path)
            owner[tab.url_path] = section.key
        if section is not SETTINGS:
            entries.append((section.key, str(section.title), section.icon, landing[section.key]))
    if section_visible(SETTINGS, ctx):
        entries.append((SETTINGS.key, str(SETTINGS.title), SETTINGS.icon, landing[SETTINGS.key]))
    for p in extra:
        pages.setdefault(p.url_path, p)
    # An address the reader's role does not open (a tab they may not see) and every old address go to the right place.
    for section in ALL_SECTIONS:
        for tab in (*section.tabs, *section.hidden):
            if tab.url_path not in pages:
                pages[tab.url_path] = _redirect(tab.url_path, landing.get(section.key, "home"), pages)
    for old, new in old_addresses().items():
        if old not in pages:
            target = new if new in pages else landing.get(next((s.key for s in ALL_SECTIONS for t in (*s.tabs, *s.hidden)
                                                                 if t.url_path == new), ""), "home")  # fmt: skip
            pages[old] = _redirect(old, target, pages, open_alerts=old == "alerts")
    register_pages({**pages, "": home})  # Home is also the app's root address
    return Navigation(pages, entries, owner)


def _redirect(address: str, target: str, pages: dict[str, st.Page], *, open_alerts: bool = False) -> st.Page:
    """A page at an old address that opens its new place, keeping the link's query (an assistant link's choices)."""

    def go() -> None:
        if open_alerts:
            st.session_state[SESSION_OPEN_ALERTS] = True
        st.switch_page(pages[target], query_params=dict(st.query_params) or None)

    return st.Page(go, title=address, url_path=address)


def _tab_page(services: AppServices, ctx: BusinessContext | None, section: Section, tab: Tab) -> Callable:
    def render(s: AppServices, c: BusinessContext | None) -> None:
        if tab in section.hidden and section is not ADD_DATA:  # an item's own page: it draws its own heading
            if tab.plain:
                plain_page()
            tab.render(s, c)
            return
        if section is SETTINGS:  # its own screen: a plain heading, the grouped list in the sidebar (Settings.dc.html)
            settings_heading(services, ctx, tab)
            with inner_page():
                tab.render(s, c)
            if tab.key == "members":
                from .settings_screen import role_table

                role_table()
            return
        section_heading(services, ctx, section, tab, tabs=tab not in section.hidden)
        if tab.plain:
            plain_page()
        with inner_page():
            tab.render(s, c)

    return render


class inner_page:  # noqa: N801  (used as a context manager)
    """Inside a section, a page's own heading is left out: the section's heading and tabs stand in for it."""

    def __enter__(self) -> None:
        from ..design import components

        self._token = components.SECTION_HEADING.set(True)

    def __exit__(self, *exc: object) -> None:
        from ..design import components

        components.SECTION_HEADING.reset(self._token)


# ------------------------------------------------------------------------------------------------- a section's heading


def _subtitle(services: AppServices, ctx: BusinessContext | None, tab: Tab) -> str:
    if tab.subtitle is None or ctx is None:
        return ""
    if isinstance(tab.subtitle, str):
        return str(tab.subtitle)
    try:
        return str(tab.subtitle(services, ctx) or "")
    except Exception:  # noqa: BLE001  (a heading's second line must never break the page; the page shows the details)
        return ""


def section_heading(services: AppServices, ctx: BusinessContext | None, section: Section, tab: Tab, *, tabs: bool = True) -> None:
    """The two tone heading (the section, and a line about the open tab), the bell and "+ New" on the right, then the
    section's tabs as pills (only those the reader may see)."""
    from .alerts_panel import bell

    if tab is section.tabs[0]:
        title = str(section.heading or section.title)
    else:
        title = str(tab.title if section.tab_headings or tab in section.hidden else section.title)
    head = st.container(horizontal=True, vertical_alignment="bottom", gap="medium", key="fq-section-head")
    with head:
        st.html(headline(title, _subtitle(services, ctx, tab)), width="stretch")
        actions = st.container(horizontal=True, vertical_alignment="center", gap="small", width="content", key="fq-section-actions")
        with actions:
            if ctx is not None:
                bell(services, ctx, key="fq-bell-head")
                new_menu(ctx)
    if tabs and len(section.visible(ctx)) > 1:
        row = st.container(horizontal=True, wrap=True, gap="small", key="fq-tabs")
        pages = st.session_state.get(SESSION_PAGES, {})
        for t in section.visible(ctx):
            on = t is tab
            with row.container(width="content", key=f"fq-tab-{'on' if on else 'off'}-{section.key}-{t.key}"):
                if t.url_path in pages:
                    st.page_link(pages[t.url_path], label=str(t.title))


def settings_heading(services: AppServices, ctx: BusinessContext | None, tab: Tab) -> None:
    """A Settings page's heading: its name and a plain line about it."""
    sub = _subtitle(services, ctx, tab)
    st.html(f'<div class="fq-set-head"><h1>{escape(str(tab.title))}</h1>' + (f"<p>{escape(sub)}</p>" if sub else "") + "</div>")


def new_menu(ctx: BusinessContext, *, key: str = "fq-new") -> None:
    """ "+ New": the quick create menu (Money mockup), each item only for a role that may create it."""
    items = create_items(ctx)
    if not items:
        return
    with st.container(width="content", key=key), st.popover(tr("shell.new"), icon=":material/add:"):
        st.html(f'<p class="fq-new-title">{escape(tr("shell.create_something"))}</p>')
        grid = st.container(horizontal=True, wrap=True, gap="small", key=f"{key}-grid")
        for item in items:
            with grid.container(width="content", key=f"{key}-item-{item.key}"):
                if st.button(str(item.label), icon=f":material/{item.icon}:", key=f"{key}_{item.key}"):
                    st.session_state[SESSION_CREATE] = item.key
                    pages = st.session_state.get(SESSION_PAGES, {})
                    if item.url_path in pages:
                        st.switch_page(pages[item.url_path])


# -------------------------------------------------------------------------------------------------------------- sidebar


def draw_sidebar(box, foot, nav: Navigation, current: str, *, rail: bool = False) -> None:
    """The labelled sidebar: one link per section, the open one marked, Settings at the bottom (in `foot`). Folded to a
    rail, each link shows only its icon, with its name as the tooltip."""
    active = nav.owner.get(current, "home" if current in ("", "home") else "")
    if active == SETTINGS.key:
        _settings_sidebar(box, nav, current, rail=rail)
        return
    groups = {"home": "today", "assistant": "today", "todo": "today"}  # the rest are the Business group (Shell.dc.html)
    shown_group = ""
    for key, label, icon, address in nav.entries:
        if address not in nav.pages:
            continue
        if key != SETTINGS.key and (group := groups.get(key, "business")) != shown_group:
            shown_group = group
            box.html(f'<p class="fq-nav-group">{escape(tr(f"shell.group_{group}"))}</p>')
        with (foot if key == SETTINGS.key else box), st.container(key=f"fq-nav-{'on' if key == active else 'off'}-{key}"):
            st.page_link(nav.pages[address], label=label, icon=f":material/{icon}:", help=label if rail else None)


def _settings_sidebar(box, nav: Navigation, current: str, *, rail: bool) -> None:
    """Settings' own list: "Back to ForQen", then the groups (Your account, Business, Assistant, Data and privacy, ForQen),
    each item only for a reader allowed to open it."""
    tabs = {t.key: t for t in SETTINGS.tabs}
    with box, st.container(key="fq-settings-nav"):
        with st.container(key="fq-set-back"):
            st.page_link(nav.pages["home"], label=tr("settings_screen.back_to_forqen"), icon=":material/arrow_back:",
                         help=tr("settings_screen.back_to_forqen") if rail else None)  # fmt: skip
        for label, keys in SETTINGS_GROUPS:
            shown = [tabs[k] for k in keys if nav.owner.get(tabs[k].url_path) == SETTINGS.key]
            if not shown:
                continue
            st.html(f'<p class="fq-set-group">{escape(str(label))}</p>')
            for tab in shown:
                with st.container(key=f"fq-nav-{'on' if tab.url_path == current else 'off'}-set-{tab.key}"):
                    st.page_link(nav.pages[tab.url_path], label=str(tab.title), icon=f":material/{tab.icon or 'settings'}:",
                                 help=str(tab.title) if rail else None)  # fmt: skip


def bottom_bar(nav: Navigation, current: str) -> None:
    """Phones: Home, To do, Assistant and More (the full list) along the bottom of the screen."""
    active = nav.owner.get(current, "")
    bar = st.container(horizontal=True, gap=None, key="fq-bottom-bar")
    with bar:
        for key, label, icon in (("home", tr("nav.home"), "home"), ("todo", tr("sections.todo"), "task_alt"),
                                 ("assistant", tr("nav.assistant"), "forum")):  # fmt: skip
            address = next((a for k, _, _, a in nav.entries if k == key), None)
            if address is None or address not in nav.pages:
                continue
            with st.container(key=f"fq-bottom-{'on' if key == active else 'off'}-{key}"):
                st.page_link(nav.pages[address], label=label, icon=f":material/{icon}:")
        with st.container(key="fq-bottom-more"), st.popover(tr("shell.more"), icon=":material/menu:"):
            for key, label, icon, address in nav.entries:
                if address in nav.pages:
                    st.page_link(nav.pages[address], label=label, icon=f":material/{icon}:")


def known_addresses() -> tuple[str, ...]:
    """Every address of the signed-in app, new and old (without a session they all show Sign in)."""
    paths = ["home", "assistant", *(t.url_path for s in ALL_SECTIONS for t in (*s.tabs, *s.hidden)), *old_addresses()]
    return tuple(dict.fromkeys(paths))


__all__ = ["CREATE_MENU", "SESSION_CREATE", "SESSION_OPEN_ALERTS", "Create", "Navigation", "bottom_bar", "build", "create_items",
           "draw_sidebar", "inner_page", "known_addresses", "new_menu", "section_heading", "wants_create"]  # fmt: skip

_ = SECTIONS  # the sections in sidebar order (sections.py)
