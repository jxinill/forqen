"""Page registry and navigation.

Navigation is generated from the module registry. When a module gets a real page, add it
to `MODULE_PAGES` (key -> render function); until then the generic module overview is used.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import streamlit as st

from forqen.app_factory import AppServices
from forqen.errors import ForqenError, PermissionDeniedError
from forqen.modules.registry import ModuleSpec, ModuleStatus, list_modules
from forqen.services.auth import BusinessContext

from . import business_profile, dashboard, module_overview, settings

logger = logging.getLogger("forqen.frontend")

PageRenderer = Callable[[AppServices, BusinessContext | None], None]

# Built modules register their pages here, e.g. {"finance": finance.render}.
MODULE_PAGES: dict[str, PageRenderer] = {}


def guarded(services: AppServices, render: Callable[[], None]) -> None:
    """Render a page, turning errors into friendly messages instead of a crash screen."""
    try:
        render()
    except PermissionDeniedError as exc:
        st.warning(exc.user_message, icon=":material/lock:")
    except ForqenError as exc:
        st.error(exc.user_message, icon=":material/error:")
    except Exception as exc:  # Last-resort handler; st.rerun/st.stop use BaseException and pass through.
        logger.exception("Unhandled error while rendering a page")
        st.error("Something unexpected went wrong on this page. The details have been logged.", icon=":material/error:")
        if not services.settings.is_production:
            with st.expander("Developer details"):
                st.exception(exc)


def _module_renderer(spec: ModuleSpec) -> PageRenderer:
    custom = MODULE_PAGES.get(spec.key)
    if custom:
        return custom
    return lambda services, ctx: module_overview.render(services, ctx, spec)


def build_navigation(services: AppServices, ctx: BusinessContext | None) -> dict[str, list[st.Page]]:
    def page(render: PageRenderer, title: str, icon: str, url_path: str, *, default: bool = False) -> st.Page:
        def run_page() -> None:
            guarded(services, lambda: render(services, ctx))

        return st.Page(run_page, title=title, icon=f":material/{icon}:", url_path=url_path, default=default)

    modules = list_modules()
    building = [m for m in modules if m.status is not ModuleStatus.PLANNED]
    planned = [m for m in modules if m.status is ModuleStatus.PLANNED]

    def module_pages(specs: list[ModuleSpec]) -> list[st.Page]:
        return [page(_module_renderer(m), m.name, m.nav_icon, m.key) for m in specs]

    return {
        "Overview": [page(dashboard.render, "Dashboard", "space_dashboard", "dashboard", default=True)],
        "Building now": module_pages(building),
        "Planned modules": module_pages(planned),
        "Workspace": [
            page(business_profile.render, "Business profile", "storefront", "business-profile"),
            page(settings.render, "Platform settings", "tune", "settings"),
        ],
    }
