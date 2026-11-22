"""Derive transparent, dark-theme versions of the provided ForQen brand files.

Only recolours the supplied artwork (no new artwork is drawn):
    assets/brand/original/forqen-mark-black-on-white.png  -> forqen-mark-white.png (white mark, transparent)
    assets/brand/original/forqen-logo-black-on-white.png  -> forqen-logo-white.png (white logo, transparent)
    assets/brand/original/forqen-mark-white-on-black.png  -> forqen-icon.png (favicon / app icon, 256px)

Since v2.2.0, the logo as the original wordmark shows it (the starburst cut out of a solid circle), in the app's colours:
    forqen-starburst.png        the starburst alone as an alpha mask (the page colours it, light or dark)
    forqen-logo-mark-light.png  navy circle, cream starburst (light pages, the browser tab, PDFs)
    forqen-logo-mark-dark.png   cream circle, navy starburst (dark pages)

Run: .\\.venv\\Scripts\\python.exe tools\\make_brand_assets.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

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


STAR_SHARE = 0.64  # the starburst's width inside the circle, as in the original wordmark


def starburst(size: int) -> Image.Image:
    """The starburst from the original black-on-white mark: an alpha mask, square, `size` pixels."""
    mark = ink_to_colour(ORIGINAL / "forqen-mark-black-on-white.png", (255, 255, 255), padding=0)
    side = max(mark.size)
    square = Image.new("RGBA", (side, side), (255, 255, 255, 0))
    square.paste(mark, ((side - mark.width) // 2, (side - mark.height) // 2), mark)
    return square.resize((size, size), Image.LANCZOS)


def circle_mark(circle: tuple[int, int, int], star: tuple[int, int, int], size: int = 256) -> Image.Image:
    """The mark as in the original wordmark: a solid circle with the starburst inside, on transparency."""
    big = size * 4  # drawn large, then reduced, for smooth edges
    image = Image.new("RGBA", (big, big), (*circle, 0))
    ImageDraw.Draw(image).ellipse((0, 0, big - 1, big - 1), fill=(*circle, 255))
    inner = int(big * STAR_SHARE)
    shape = starburst(inner)
    coloured = Image.new("RGBA", shape.size, (*star, 255))
    coloured.putalpha(shape.getchannel("A"))
    image.alpha_composite(coloured, ((big - inner) // 2, (big - inner) // 2))
    return image.resize((size, size), Image.LANCZOS)


def hex_rgb(value: str) -> tuple[int, int, int]:
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def main() -> None:
    import sys

    sys.path.insert(0, str(BRAND.parent.parent))
    from forqen.frontend.design.tokens import CREAM, NAVY

    starburst(128).save(BRAND / "forqen-starburst.png", optimize=True)
    circle_mark(hex_rgb(NAVY), hex_rgb(CREAM)).save(BRAND / "forqen-logo-mark-light.png", optimize=True)
    circle_mark(hex_rgb(CREAM), hex_rgb(NAVY)).save(BRAND / "forqen-logo-mark-dark.png", optimize=True)
    ink_to_colour(ORIGINAL / "forqen-mark-black-on-white.png", (255, 255, 255)).save(BRAND / "forqen-mark-white.png")
    ink_to_colour(ORIGINAL / "forqen-logo-black-on-white.png", (255, 255, 255)).save(BRAND / "forqen-logo-white.png")
    Image.open(ORIGINAL / "forqen-mark-white-on-black.png").convert("RGB").resize((256, 256), Image.LANCZOS).save(BRAND / "forqen-icon.png")
    for name in ("forqen-mark-white.png", "forqen-logo-white.png", "forqen-icon.png", "forqen-starburst.png", "forqen-logo-mark-light.png",
                 "forqen-logo-mark-dark.png"):
        with Image.open(BRAND / name) as image:
            print(name, image.size, image.mode)


if __name__ == "__main__":
    main()
