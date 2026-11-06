"""Page registry and navigation.

Navigation is generated from the module registry. A built module registers its pages in
`MODULE_PAGES` (module key -> sub-pages) and gets its own sidebar section. Modules without
pages yet use the generic module overview.
"""

from __future__ import annotations

from forqen.i18n import tr

import logging
from collections.abc import Callable

import streamlit as st
import streamlit.components.v1 as components

from forqen.app_factory import AppServices
from forqen.errors import DatabaseError, ForqenError, PermissionDeniedError
from forqen.modules.registry import ModuleSpec, ModuleStatus, list_modules
from forqen.models.identity import Permission
from forqen.services.auth import BusinessContext, Principal
from forqen.services.read_cache import read_cache

from ..state import register_pages
from . import alerts, assistant, data, home, members, module_overview, privacy, settings
from .admin import ADMIN_PAGES
from .finance import FINANCE_PAGES, SubPage
from .inventory import INVENTORY_PAGES
from .sales import SALES_PAGES

logger = logging.getLogger("forqen.frontend")

PageRenderer = Callable[[AppServices, BusinessContext | None], None]

# Built modules register their pages here.
MODULE_PAGES: dict[str, tuple[SubPage, ...]] = {"finance": FINANCE_PAGES, "sales": SALES_PAGES, "inventory": INVENTORY_PAGES,
                                                "admin": ADMIN_PAGES}  # fmt: skip


# Inside a function: a script-level "const top" is refused by the browser, because window.top already exists.
_OPEN_AT_TOP = """<script>
(function () { // page: {page}
  const toTop = () => { for (const id of ["stMain", "stAppScrollToBottomContainer"]) {
    const box = window.parent.document.querySelector('[data-testid="' + id + '"]'); if (box) box.scrollTop = 0; } };
  toTop(); setTimeout(toTop, 300);
})();
</script>"""


def open_at_top(url_path: str) -> bool:
    """A phone keeps the previous page's scroll position: moving to another page goes back to the top. True when it did."""
    previous = st.session_state.get("fq_last_page")
    st.session_state["fq_last_page"] = url_path
    if previous is None or previous == url_path:
        return False
    with st.container(key="fq-open-at-top"):
        # The page's name makes each frame different: an identical frame is kept, and its script would not run again.
        components.html(_OPEN_AT_TOP.replace("{page}", url_path), height=0)
    return True


def keep_alert_history(services: AppServices, ctx: BusinessContext | None) -> None:
    """A cleared alert is written to the history as soon as the records change, on whatever page that happened."""
    if ctx is None:
        return
    key = f"fq_alert_stamp_{ctx.business.id}"
    stamp = services.db.change_stamp()
    known = st.session_state.get(key)
    st.session_state[key] = stamp
    if known is None or known == stamp:
        return
    try:
        services.alerts.view(ctx)
    except ForqenError:
        logger.info("The alert history was not updated after a change.", exc_info=True)


def guarded(services: AppServices, render: Callable[[], None]) -> None:
    """Render a page, turning errors into friendly messages instead of a crash screen. Records are read once per page
    run (forqen/services/read_cache.py); any write during the run empties that cache."""
    try:
        with read_cache():
            render()
    except PermissionDeniedError as exc:
        st.warning(exc.user_message, icon=":material/lock:")
    except DatabaseError:  # not something the person can fix: "Something went wrong", the details only in the log
        logger.exception("The database failed while rendering a page")
        from ..state import switch_to
        from .error_page import render as error_page

        error_page("error", on_home=lambda: switch_to("home"), on_retry=st.rerun)
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    except Exception as exc:  # Last-resort handler; st.rerun/st.stop use BaseException and pass through.
        logger.exception("Unhandled error while rendering a page")
        from ..state import switch_to
        from .error_page import render as error_page

        error_page("error", on_home=lambda: switch_to("home"), on_retry=st.rerun)  # "Something went wrong", no details
        if services.settings.shows_error_details:  # development only: never a traceback or a file path for users
            with st.expander(tr("nav.developer_details")):
                st.exception(exc)


def requested_path() -> str:
    """The page address typed or opened in the browser for this run ("" for the app's root, or when the run comes from
    inside the app: a page link, a button, a rerun, which name their page and never land on "Page not found")."""
    from streamlit.runtime.scriptrunner import get_script_run_ctx

    ctx = get_script_run_ctx()
    if ctx is None or ctx.pages_manager.intended_page_script_hash:
        return ""
    return (ctx.pages_manager.intended_page_name or "").strip("/")


def is_unknown_address(known: set[str]) -> bool:
    """True when the browser asked for a page the app does not have (shown as "Page not found")."""
    path = requested_path()
    return bool(path) and path not in known


def not_found_page(known: set[str], render: Callable[[], None]) -> st.Page | None:
    """A hidden page at the unknown address the browser asked for, showing "Page not found". Registering the address
    keeps it in the address bar and stops Streamlit from sending its own notice and jumping to the main page."""
    import re

    path = requested_path()
    if not path or path in known or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", path):
        return None
    return st.Page(render, title=tr("error_page.not_found_title"), icon=":material/explore_off:", url_path=path, visibility="hidden")


def not_found(home: str = "home", assistant: str | None = "assistant") -> None:
    """The "Page not found" page, with Go to Home and (when signed in) Ask the assistant."""
    from ..state import switch_to
    from .error_page import render as error_page

    error_page("not_found", on_home=lambda: switch_to(home), on_assistant=(lambda: switch_to(assistant)) if assistant else None)


def known_page_paths() -> tuple[str, ...]:
    """Every address the signed-in app has: without a session they show Sign in, not Streamlit's "Page not found"."""
    paths = ["home", "assistant", "alerts", "settings", "members", "data", "privacy"]
    paths += [p.url_path for pages in MODULE_PAGES.values() for p in pages]
    paths += [spec.key for spec in list_modules() if spec.key not in MODULE_PAGES]
    return tuple(dict.fromkeys(paths))


def build_navigation(services: AppServices, ctx: BusinessContext | None,
                     principal: Principal | None = None) -> dict[str, list[st.Page]]:  # fmt: skip
    def page(render: PageRenderer, title: str, icon: str, url_path: str, *, default: bool = False) -> st.Page:
        def run_page() -> None:
            open_at_top(url_path)
            guarded(services, lambda: render(services, ctx))
            keep_alert_history(services, ctx)

        return st.Page(run_page, title=str(title), icon=f":material/{icon}:", url_path=url_path, default=default)

    def overview_page(spec: ModuleSpec) -> st.Page:
        return page(lambda s, c: module_overview.render(s, c, spec), spec.name, spec.nav_icon, spec.key)

    # Home on its own, then one section per built module (e.g. "Finance", "Sales"), then the workspace pages.
    sections: dict[str, list[st.Page]] = {"": [page(home.render, tr("nav.home"), "home", "home", default=True),
                                               page(assistant.render, tr("nav.assistant"), "forum", "assistant"),
                                               page(alerts.render, tr("nav.alerts"), "notifications", "alerts")]}  # fmt: skip
    building: list[st.Page] = []
    planned: list[st.Page] = []
    for spec in list_modules():
        if spec.key in MODULE_PAGES:
            sections[str(spec.section_title)] = [page(p.render, p.title, p.icon, p.url_path) for p in MODULE_PAGES[spec.key]
                                            if p.permission is None or ctx is None or ctx.can(p.permission)]  # fmt: skip
        elif spec.status is ModuleStatus.PLANNED:
            planned.append(overview_page(spec))
        else:
            building.append(overview_page(spec))
    # Settings holds the account, the business profile and the AI choices (Phase 4.6); developer guides live in docs/.
    sections[tr("nav.workspace")] = [page(lambda s, c: settings.render(s, c, principal), tr("nav.settings"), "settings", "settings")]
    if ctx is not None and ctx.can(Permission.MEMBERS_MANAGE):
        sections[tr("nav.workspace")].append(page(members.render, tr("nav.members"), "group", "members"))
    sections[tr("nav.workspace")].append(page(lambda s, c: data.render(s, c, principal), tr("nav.your_data"), "folder_zip", "data"))
    sections[tr("nav.workspace")].append(page(privacy.render, tr("nav.privacy"), "shield", "privacy"))
    if building:
        sections[tr("nav.building_now")] = building
    if planned:
        sections[tr("nav.coming_soon")] = planned

    register_pages({p.url_path: p for pages in sections.values() for p in pages})
    return sections
