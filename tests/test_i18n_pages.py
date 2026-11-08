"""Every page rendered in Hindi and Gujarati over demo data: no exception, and no text from the catalog still in English."""

from __future__ import annotations

import re

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from forqen.config import PROJECT_ROOT
from forqen.i18n import review

PAGES = PROJECT_ROOT / "forqen" / "frontend" / "pages"
TAGS = re.compile(r"<style.*?</style>|<script.*?</script>|<[^>]+>", re.S)
# Names in the catalog that read the same as demo data or a code word: not a sign of a page in the wrong language.
NOT_SIGNS = {"Sales", "Finance", "Inventory", "Admin", "Owner", "Accountant", "Manager", "Viewer", "Stock purchases", "Demo data", "Staff payroll"}
SKIPPED_FIELDS = {"id", "key", "css_class", "icon", "form_id", "element_id", "spec", "vega_lite_json"}
OVERVIEW = "forqen.frontend.pages.module_overview"  # the placeholder page: it also takes the module it stands for


def _all_pages() -> list[str]:
    found = []
    for path in sorted(PAGES.rglob("*.py")):
        if re.search(r"^def render\(services[^,]*, ctx[^,)]*\)", path.read_text(encoding="utf-8"), re.M):
            found.append(".".join(path.relative_to(PROJECT_ROOT).with_suffix("").parts))
    return [*found, OVERVIEW]


def _page(path: str, language: str) -> None:
    import importlib

    import forqen
    from forqen.app_factory import seed_demo_finance
    from forqen.frontend.design.theme import apply_theme
    from forqen.frontend.state import get_services
    from forqen.i18n import set_language

    apply_theme()
    services = get_services()
    if not getattr(forqen, "_pages_seeded", False):
        seed_demo_finance(services)
        forqen._pages_seeded = True
    ctx = services.access.open_business(services.auth.sign_in("usr_demo_asha"), "biz_demo_traders")
    set_language(language)
    if path.endswith("module_overview"):
        from forqen.modules.registry import ModuleStatus, list_modules

        spec = next((s for s in list_modules() if s.status is ModuleStatus.PLANNED), list_modules()[0])
        importlib.import_module(path).render(services, ctx, spec)
        return
    importlib.import_module(path).render(services, ctx)


def _strings(message, out: list[str]) -> None:
    for field, value in message.ListFields():
        if field.name in SKIPPED_FIELDS:
            continue
        if field.type == field.TYPE_MESSAGE:
            for item in value if not hasattr(value, "ListFields") else [value]:
                _strings(item, out)
        elif field.type == field.TYPE_STRING:
            out.extend([value] if isinstance(value, str) else value)


def _walk(block, out: list[str]) -> None:
    for child in getattr(block, "children", {}).values():
        proto = getattr(child, "proto", None)
        if hasattr(proto, "ListFields"):
            _strings(proto, out)
        _walk(child, out)


@pytest.fixture(scope="module")
def signs():
    """Catalog English that differs in the language, whole sentence or label (short words can be data)."""
    english = review.read_catalog("en")
    catalogs = {language: review.read_catalog(language) for language in ("hi", "gu")}
    plain = {k: v.strip() for k, v in english.items() if "{" not in v and not k.startswith(("whatsapp.", "tool_text.", "tool_note.", "tool."))}
    return {language: {v for k, v in plain.items() if len(v) >= 8 and " " in v and v not in NOT_SIGNS and catalogs[language][k]["text"].strip() != v} for language in catalogs}


@pytest.fixture(autouse=True)
def isolated_app(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DEMO_MODE", "true")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path_factory.getbasetemp() / "pages.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    import forqen

    forqen._pages_seeded = False
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


@pytest.mark.slow
@pytest.mark.parametrize("language", ["hi", "gu"])
@pytest.mark.parametrize("page", _all_pages(), ids=lambda p: p.removeprefix("forqen.frontend.pages."))
def test_a_page_in_the_language_shows_no_catalog_text_in_english(page, language, signs):
    at = AppTest.from_function(_page, args=(page, language), default_timeout=180)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    out: list[str] = []
    _walk(at._tree, out)
    for frame in at.dataframe:
        out += [str(c) for c in frame.value.columns]
        out += [v for v in frame.value.astype(object).to_numpy().ravel().tolist() if isinstance(v, str)]
    shown = {TAGS.sub(" ", s).strip().strip("*").strip() for s in out}
    assert sorted(shown & signs[language]) == []


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_the_menu_is_in_the_language(demo_services, monkeypatch, language):
    """A menu title goes straight to Streamlit: it must be plain text already in the language."""
    from types import SimpleNamespace

    from forqen import frontend  # noqa: F401
    from forqen.frontend import pages
    from forqen.i18n import in_language

    from forqen.frontend.pages import shell

    monkeypatch.setattr(pages.st, "Page", lambda run, title, icon="", url_path="", default=False: SimpleNamespace(title=title, url_path=url_path))
    monkeypatch.setattr(shell.st, "Page", lambda run, title, icon="", url_path="", default=False: SimpleNamespace(title=title, url_path=url_path))
    monkeypatch.setattr(shell, "register_pages", lambda found: None)
    principal = demo_services.auth.sign_in("usr_demo_asha")
    ctx = demo_services.access.open_business(principal, "biz_demo_traders")
    with in_language(language):
        nav = pages.build_navigation(demo_services, ctx, principal)
    titles = {p.url_path: p.title for p in nav.pages.values()}
    assert all(type(t) is str for t in titles.values()) and all(type(label) is str for _, label, _, _ in nav.entries)
    english = review.read_catalog("en")
    assert titles["money"] != english["sections.overview"]
    assert titles["home"] != english["nav.home"]
    assert dict((k, label) for k, label, _, _ in nav.entries)["money"] != english["sections.money"]  # the sidebar
