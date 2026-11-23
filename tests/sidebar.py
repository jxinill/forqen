"""Helpers for the sidebar (Phase 8.4, Shell.dc.html): the business switcher menu, the person row and Log out."""

from __future__ import annotations

import re
from html import unescape

from streamlit.testing.v1 import AppTest

BACKSLASH = chr(92)


def plain(label: str) -> str:
    """A label as shown: business names are markdown-escaped (md) so they never render as markup."""
    out, chars = [], iter(label)
    for c in chars:
        out.append(next(chars, "") if c == BACKSLASH else c)
    return "".join(out)


def switcher_names(at: AppTest) -> list[str]:
    """The businesses in the switcher menu, in order."""
    return [plain(b.label) for b in at.sidebar.button if str(b.key or "").startswith("fq_biz_pick_")]


def current_business(at: AppTest) -> str:
    """The business the switcher marks as current (its menu row carries the "current" tick)."""
    return next(plain(b.label) for b in at.sidebar.button if str(b.key or "").startswith("fq_biz_pick_") and b.help)


def pick_business(at: AppTest, name: str) -> AppTest:
    next(b for b in at.sidebar.button if str(b.key or "").startswith("fq_biz_pick_") and plain(b.label) == name).click()
    return at.run()


def person(at: AppTest) -> tuple[str, str]:
    """(name, role) from the person row at the bottom of the sidebar."""
    for h in at.get("html"):
        body = getattr(h.proto, "body", "")
        if "fq-side-who" in body:
            name = re.search(r'class="fq-side-name">(.*?)</b>', body)
            role = re.search(r"<small>(.*?)</small>", body.split("fq-side-who", 1)[1])
            return unescape(name.group(1) if name else ""), unescape(role.group(1) if role else "")
    return "", ""


def log_out(at: AppTest) -> AppTest:
    """Log out the way a person does: Settings → Account → Log out (or the sidebar's Log out while setting up)."""
    if setup := [b for b in at.sidebar.button if b.key == "fq_log_out"]:
        setup[0].click()
        return at.run()
    at._page_hash = next(h for h, info in at._registered_pages.items() if info.get("url_pathname") == "settings")
    at.run()
    next(b for b in at.button if b.key == "fq_set_log_out").click()
    return at.run()
