"""Page registry and navigation.

The signed-in app's pages are the sections and their tabs in sections.py (Phase 8.1), drawn by shell.py. A module still
being built has an overview page, reachable by its address.
"""

from __future__ import annotations

from forqen.i18n import tr

import logging
from collections.abc import Callable

import streamlit as st
import streamlit.components.v1 as components

from forqen.app_factory import AppServices
from forqen.errors import DatabaseError, ForqenError, PermissionDeniedError
from forqen.modules.registry import ModuleSpec, list_modules
from forqen.services.auth import BusinessContext, Principal
from forqen.services.read_cache import read_cache

from ..state import CURRENT_PRINCIPAL
from . import assistant, home, module_overview

logger = logging.getLogger("forqen.frontend")

PageRenderer = Callable[[AppServices, BusinessContext | None], None]

# Built modules: their pages are tabs of the sections (sections.py); a module still being built has an overview page.
MODULE_KEYS = frozenset({"finance", "sales", "inventory", "admin"})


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


PUBLIC_PATHS = ("about", "help", "contact", "legal", "forgot-password", "reset-password")  # open with or without signing in (Phase 8.3)


def public_pages(make: Callable[[Callable[[], None], str, str, str], st.Page], services: AppServices, *, signed_in: bool) -> list[st.Page]:
    """About, Help, Contact, Legal and the password pages: the same pages before and after signing in."""
    from . import password, public

    def go(name: str) -> Callable[[], None]:
        def draw() -> None:
            public.link(name, tr(f"public.go_{name}"), key=f"fq-pw-go-{name}")
        return draw

    def forgot() -> None:
        password.render_forgot(services, go_login=go("login"), go_signup=go("signup"), signed_in=signed_in)

    def reset() -> None:
        password.render_reset(services, go_login=go("login"), go_signup=go("signup"), go_forgot=go("forgot-password"))

    return [make(public.render_about, tr("public.about"), "info", "about"), make(public.render_help, tr("public.help"), "help", "help"),
            make(public.render_contact, tr("public.contact"), "mail", "contact"), make(public.render_legal, tr("public.legal"), "description", "legal"),
            make(forgot, tr("password.request_title"), "lock_reset", "forgot-password"), make(reset, tr("password.reset_title"), "lock_reset", "reset-password")]  # fmt: skip


def known_page_paths() -> tuple[str, ...]:
    """Every address the signed-in app has, new and from before Phase 8.1: without a session they show Sign in, not
    "Page not found"."""
    from .shell import known_addresses

    paths = [*known_addresses(), *(spec.key for spec in list_modules() if spec.key not in MODULE_KEYS)]
    return tuple(dict.fromkeys(paths))


def build_navigation(services: AppServices, ctx: BusinessContext | None, principal: Principal | None = None):
    """The signed-in app's pages (forqen/frontend/pages/sections.py and shell.py): Home, the Assistant, every section's
    tabs, the pages behind old addresses, and a page per module still being built (reachable by its address only)."""
    from . import shell

    def page(render: PageRenderer, title: str, icon: str, url_path: str, *, default: bool = False) -> st.Page:
        def run_page() -> None:
            open_at_top(url_path)
            guarded(services, lambda: render(services, ctx))
            keep_alert_history(services, ctx)

        return st.Page(run_page, title=str(title), icon=f":material/{icon}:", url_path=url_path, default=default)

    def overview_page(spec: ModuleSpec) -> st.Page:
        return page(lambda s, c: module_overview.render(s, c, spec), spec.name, spec.nav_icon, spec.key)

    home_page = page(home.render, tr("nav.home"), "home", "home", default=True)
    assistant_page = page(assistant.render, tr("nav.assistant"), "forum", "assistant")
    extra = [overview_page(spec) for spec in list_modules() if spec.key not in MODULE_KEYS]
    extra += public_pages(lambda render, title, icon, path: page(lambda s, c: render(), title, icon, path), services, signed_in=True)
    CURRENT_PRINCIPAL.set(principal)  # for Settings and Your data (sections.py), which show the signed-in person's own choices
    return shell.build(page, services, ctx, home_page, assistant_page, extra)
