"""Writes logs/translations-review.xlsx: key, English, Hindi, Gujarati, where it appears, status."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forqen.i18n.review import export_review  # noqa: E402


def main() -> None:
    target = ROOT / "logs" / "translations-review.xlsx"
    print(f"{export_review(target, ROOT / 'forqen')} strings written to {target}")


if __name__ == "__main__":
    main()
