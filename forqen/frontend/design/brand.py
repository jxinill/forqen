"""The ForQen logo, one component for every place it appears (Phase 8.2).

The mark is the one in the provided wordmark (assets/brand/original): the starburst cut out of a solid circle. On a page
the circle takes the text colour and the starburst the page colour, so it reads in light, dark and the night pages
alike: navy circle with a cream starburst in light mode, cream circle with a navy starburst in dark mode. The word
"ForQen" beside it is set in the app's own type (the original artwork sets it in mixed lettering). Places that need a file
(the browser tab, Streamlit's own header, PDFs) use the PNG versions made by tools/make_brand_assets.py.
"""

from __future__ import annotations

import base64
from functools import cache
from html import escape

from forqen.config import PROJECT_ROOT

BRAND = PROJECT_ROOT / "assets" / "brand"
MARK_LIGHT = BRAND / "forqen-logo-mark-light.png"  # navy circle, cream starburst: light pages, the tab icon, PDFs
MARK_DARK = BRAND / "forqen-logo-mark-dark.png"  # cream circle, navy starburst: dark pages
STARBURST = BRAND / "forqen-starburst.png"  # the starburst alone, an alpha mask the stylesheet colours
WORD = "ForQen"


@cache
def _data_uri(name: str) -> str:
    return "data:image/png;base64," + base64.b64encode((BRAND / name).read_bytes()).decode("ascii")


def logo_html(*, size: int = 28, word: bool = True) -> str:
    """The logo for HTML: the mark (coloured by the page) and, unless `word` is False, the word beside it."""
    mark = f'<span class="fq-logo-mark" style="width:{size}px;height:{size}px" aria-hidden="true"></span>'
    text = f'<span class="fq-logo-word">{escape(WORD)}</span>' if word else ""
    return f'<span class="fq-logo" role="img" aria-label="{escape(WORD)}">{mark}{text}</span>'


def logo_variables(mode: str) -> str:
    """CSS variables the logo needs: the starburst mask, and the mark file for Streamlit's own header in this mode."""
    image = MARK_DARK.name if mode == "dark" else MARK_LIGHT.name
    return f"--fq-starburst: url({_data_uri(STARBURST.name)}); --fq-logo-img: url({_data_uri(image)});"


__all__ = ["MARK_DARK", "MARK_LIGHT", "STARBURST", "WORD", "logo_html", "logo_variables"]
