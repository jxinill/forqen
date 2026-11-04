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

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PermissionDeniedError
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


def guarded(services: AppServices, render: Callable[[], None]) -> None:
    """Render a page, turning errors into friendly messages instead of a crash screen. Records are read once per page
    run (forqen/services/read_cache.py); any write during the run empties that cache."""
    try:
        with read_cache():
            render()
    except PermissionDeniedError as exc:
        st.warning(exc.user_message, icon=":material/lock:")
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    except Exception as exc:  # Last-resort handler; st.rerun/st.stop use BaseException and pass through.
        logger.exception("Unhandled error while rendering a page")
        st.error(tr("nav.something_unexpected_went_wrong_on_this"), icon=":material/error:")
        if services.settings.shows_error_details:  # development only: never a traceback or a file path for users
            with st.expander(tr("nav.developer_details")):
                st.exception(exc)


def build_navigation(services: AppServices, ctx: BusinessContext | None,
                     principal: Principal | None = None) -> dict[str, list[st.Page]]:  # fmt: skip
    def page(render: PageRenderer, title: str, icon: str, url_path: str, *, default: bool = False) -> st.Page:
        def run_page() -> None:
            guarded(services, lambda: render(services, ctx))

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
