"""Brand assets for HTML components (the provided Forqen logo, embedded as data URIs)."""

from __future__ import annotations

import base64
from functools import cache

from forqen.config import PROJECT_ROOT

BRAND = PROJECT_ROOT / "assets" / "brand"


@cache
def _data_uri(name: str) -> str:
    return "data:image/png;base64," + base64.b64encode((BRAND / name).read_bytes()).decode("ascii")


def logo_img(height: int = 48) -> str:
    return f'<img src="{_data_uri("forqen-logo-white.png")}" alt="Forqen" style="height:{height}px;width:auto">'


def mark_img(height: int = 28) -> str:
    return f'<img src="{_data_uri("forqen-mark-white.png")}" alt="" style="height:{height}px;width:auto">'
