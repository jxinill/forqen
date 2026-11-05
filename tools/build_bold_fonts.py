"""Writes static bold Noto Sans Devanagari and Gujarati from the variable fonts already in static/fonts (no download).

ReportLab embeds a variable font at its default weight, so bold text in a Hindi or Gujarati PDF needs a static instance.
The output is committed; run this only if the variable fonts change.

    .\\.venv\\Scripts\\python.exe tools\\build_bold_fonts.py
"""

from __future__ import annotations

from pathlib import Path

import uharfbuzz as hb

FONTS = Path(__file__).resolve().parent.parent / "static" / "fonts"


def bold_instance(path: Path) -> bytes:
    face = hb.Face(hb.Blob.from_file_path(str(path)))
    settings = hb.SubsetInput()
    settings.keep_everything()  # every glyph and every layout rule: joined letters and vowel signs depend on them
    settings.pin_axis_location(face, "wght", 700)
    settings.pin_axis_location(face, "wdth", 100)
    data = bytes(hb.subset(face, settings).blob.data)
    # Its own PostScript name, the same length: ReportLab keeps one face per name, so "-Regular" would draw as the regular font.
    return data.replace("-Regular".encode("utf-16-be"), "-Bold700".encode("utf-16-be")).replace(b"-Regular", b"-Bold700")


def main() -> None:
    for name in ("NotoSansDevanagari", "NotoSansGujarati"):
        data = bold_instance(FONTS / f"{name}.ttf")
        (FONTS / f"{name}-Bold.ttf").write_bytes(data)
        print(f"{name}-Bold.ttf: {len(data):,} bytes")


if __name__ == "__main__":
    main()
