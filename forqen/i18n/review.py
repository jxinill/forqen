"""The review spreadsheet: key, English, Hindi, Gujarati, where it appears, status. A reviewer corrects it; corrections come back into the catalogs."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from . import CATALOGS, TO_REVIEW, reload_catalogs

COLUMNS = ("key", "English", "Hindi", "Gujarati", "where it appears", "status")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)[^{}]*\}")
_NAMES = ("Hindi", "Gujarati")
_CODES = {"Hindi": "hi", "Gujarati": "gu"}


def read_catalog(language: str) -> dict:
    path = CATALOGS / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_catalog(language: str, data: dict) -> None:
    (CATALOGS / f"{language}.json").write_text(json.dumps(data, ensure_ascii=False, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    reload_catalogs()


def text_of(entry: object) -> str:
    return entry["text"] if isinstance(entry, dict) else str(entry or "")


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text))


def missing_keys(language: str) -> list[str]:
    """Every key in English with no text in this language."""
    catalog = read_catalog(language)
    return sorted(k for k in read_catalog("en") if not text_of(catalog.get(k)))


def broken_placeholders(language: str) -> list[str]:
    english = read_catalog("en")
    return sorted(k for k, v in read_catalog(language).items() if k in english and placeholders(text_of(v)) != placeholders(english[k]))


def where_used(source: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)
    for path in sorted(source.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for key in re.findall(r"(?:tr|lt)\(\s*f?\"([^\"]+)\"", line):
                found[key].append(f"{path.relative_to(source).as_posix()}:{number}")
    return found


def export_review(path: Path, source: Path) -> int:
    english, hindi, gujarati = read_catalog("en"), read_catalog("hi"), read_catalog("gu")
    used = where_used(source)
    book = Workbook()
    sheet = book.active
    sheet.title = "Translations"
    sheet.append(COLUMNS)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for key in sorted(english):
        status = hindi.get(key, {}).get("status") or gujarati.get(key, {}).get("status") or "missing"
        sheet.append((key, english[key], text_of(hindi.get(key)), text_of(gujarati.get(key)), ", ".join(used.get(key, ["(built from its key)"])[:3]), status))
    for column, width in zip("ABCDEF", (42, 60, 60, 60, 36, 12), strict=True):
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row[1:4]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return len(english)


def apply_review(path: Path) -> dict[str, int]:
    """Corrections from the spreadsheet into the catalogs. A corrected entry takes the status in the sheet; one whose placeholders do not match the English is refused and reported."""
    sheet = load_workbook(path, read_only=True).active
    rows = list(sheet.iter_rows(values_only=True))
    header = {name: rows[0].index(name) for name in COLUMNS}
    english = read_catalog("en")
    catalogs = {name: read_catalog(_CODES[name]) for name in _NAMES}
    report = {"changed": 0, "refused": 0, "unknown": 0}
    for row in rows[1:]:
        key = row[header["key"]]
        if key not in english:
            report["unknown"] += 1
            continue
        status = row[header["status"]] or TO_REVIEW
        for name in _NAMES:
            text = row[header[name]] or ""
            old = catalogs[name].get(key, {})
            if not text or (text == text_of(old) and status == old.get("status")):
                continue
            if placeholders(text) != placeholders(english[key]):
                report["refused"] += 1
                continue
            catalogs[name][key] = {"text": text, "status": status}
            report["changed"] += 1
    for name in _NAMES:
        write_catalog(_CODES[name], catalogs[name])
    return report


__all__ = ["apply_review", "broken_placeholders", "export_review", "missing_keys", "placeholders", "read_catalog", "text_of", "where_used", "write_catalog"]
