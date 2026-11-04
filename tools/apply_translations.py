"""Applies corrections from the review spreadsheet back into the catalogs. Usage: python tools/apply_translations.py [--gujarati] [--hindi] [path to the spreadsheet]
Set a row's status to "reviewed" to mark it done. A correction whose {placeholders} differ from the English is refused and counted, never saved."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forqen.i18n.review import apply_review  # noqa: E402


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = Path(args[0]) if args else ROOT / "logs" / "translations-review.xlsx"
    languages = tuple(code for flag, code in (("--hindi", "hi"), ("--gujarati", "gu")) if flag in sys.argv) or ("hi", "gu")
    report = apply_review(path, languages=languages)
    print(f"{report['changed']} saved, {report['refused']} refused because their placeholders differ from the English, {report['unknown']} rows with an unknown key.")


if __name__ == "__main__":
    main()
