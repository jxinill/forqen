"""Derive transparent, dark-theme versions of the provided ForQen brand files.

Only recolours the supplied artwork (no new artwork is drawn):
    assets/brand/original/forqen-mark-black-on-white.png  -> forqen-mark-white.png (white mark, transparent)
    assets/brand/original/forqen-logo-black-on-white.png  -> forqen-logo-white.png (white logo, transparent)
    assets/brand/original/forqen-mark-white-on-black.png  -> forqen-icon.png (favicon / app icon, 256px)

Run: .\\.venv\\Scripts\\python.exe tools\\make_brand_assets.py
"""

from pathlib import Path

from PIL import Image, ImageOps

BRAND = Path(__file__).resolve().parent.parent / "assets" / "brand"
ORIGINAL = BRAND / "original"


def ink_to_colour(source: Path, colour: tuple[int, int, int], padding: int = 8) -> Image.Image:
    """Dark ink on a light background -> `colour` ink on transparency, cropped to the artwork."""
    grey = Image.open(source).convert("L")
    alpha = ImageOps.invert(grey)  # dark ink -> opaque, white paper -> transparent
    out = Image.new("RGBA", grey.size, (*colour, 0))
    out.putalpha(alpha)
    box = alpha.point(lambda v: 255 if v > 24 else 0).getbbox()
    left, top, right, bottom = box
    return out.crop((max(left - padding, 0), max(top - padding, 0),
                     min(right + padding, grey.width), min(bottom + padding, grey.height)))  # fmt: skip


def main() -> None:
    ink_to_colour(ORIGINAL / "forqen-mark-black-on-white.png", (255, 255, 255)).save(BRAND / "forqen-mark-white.png")
    ink_to_colour(ORIGINAL / "forqen-logo-black-on-white.png", (255, 255, 255)).save(BRAND / "forqen-logo-white.png")
    Image.open(ORIGINAL / "forqen-mark-white-on-black.png").convert("RGB").resize((256, 256), Image.LANCZOS).save(BRAND / "forqen-icon.png")
    for name in ("forqen-mark-white.png", "forqen-logo-white.png", "forqen-icon.png"):
        with Image.open(BRAND / name) as image:
            print(name, image.size, image.mode)


if __name__ == "__main__":
    main()
