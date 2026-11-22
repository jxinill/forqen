"""Phase 8.3: every link and button that names a page goes to a page the app has (docs/LINK_MAP.md), no link points to
"#", and the error pages lead home."""

from __future__ import annotations

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "forqen" / "frontend"
CALLS = re.compile(r"""\b(?:page_link|switch_to|_auth_page_link|link|_redirect)\(\s*["']([a-z][a-z0-9-]*)["']""")


def targets() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in FRONTEND.rglob("*.py"):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for name in CALLS.findall(line):
                found.setdefault(name, []).append(f"{path.name}:{n}")
    return found


def test_every_named_page_exists():
    from forqen.frontend.pages import PUBLIC_PATHS, known_page_paths

    known = {"home", "assistant", "welcome", "login", "signup", *PUBLIC_PATHS, *known_page_paths()}
    missing = {name: where for name, where in targets().items() if name not in known}
    assert targets() and missing == {}, missing


def test_no_link_points_nowhere():
    dead = [f"{p.name}:{n}" for p in FRONTEND.rglob("*.py") for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if 'href="#"' in line or "href='#'" in line or 'href=""' in line]  # fmt: skip
    assert dead == []


def test_the_link_map_lists_every_page():
    from forqen.frontend.pages import PUBLIC_PATHS
    from forqen.frontend.pages.sections import ALL_SECTIONS

    text = (FRONTEND.parent.parent / "docs" / "LINK_MAP.md").read_text(encoding="utf-8")
    pages = {t.url_path for s in ALL_SECTIONS for t in s.tabs} | set(PUBLIC_PATHS) | {"home", "assistant", "welcome", "login", "signup"}
    assert [p for p in sorted(pages) if f"`{p}`" not in text] == []


def test_the_error_pages_lead_home():
    source = (FRONTEND / "main.py").read_text(encoding="utf-8") + (FRONTEND / "pages" / "__init__.py").read_text(encoding="utf-8")
    assert source.count('error_page("not_found", on_home=') >= 2 and 'error_page("error", on_home=' in source
