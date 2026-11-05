"""Finds words written for a person outside the catalogs: text given to a page element or raised as an error. Used by tests/test_i18n.py."""

from __future__ import annotations

import ast
import re
from pathlib import Path

_UI_CALLS = {"_p", "badge", "_card_head", "_kpi", "sample_notice", "view_only", "html", "markdown", "button", "caption", "checkbox", "code_", "columns_", "dataframe_", "date_input", "download_button", "error", "expander", "file_uploader", "flash", "form_submit_button", "header", "info", "markdown", "metric", "multiselect",
             "notice", "number_input", "page_header", "page_link", "popover", "progress", "radio", "section_title", "select_slider", "selectbox", "slider", "spinner", "subheader", "success", "tabs", "text_area", "text_input", "time_input",
             "title", "toast", "toggle", "warning", "write", "empty_state"}  # fmt: skip
_ERRORS = re.compile(r"(Error|PossibleDuplicate|Blocked)$")
_TEXT_KEYWORDS = {"help", "placeholder", "label", "text", "title", "delta"}
_WORDS = re.compile(r"[A-Za-z]{2,}(?:\s+[A-Za-z]{2,})|^[A-Z][a-z]{2,}")
_TAGS = re.compile(r"<(style|script)\b.*?</\1>|<[^>]*>|^[^<]*>|<[^>]*$", re.S)
_NOT_WORDS = re.compile(r"^(:material/|https?:|app/)|^[a-z0-9_.\-/]+$")


def _is_words(text: str) -> bool:
    """Html counts by the words between its tags; a style or script holds none."""
    text = _TAGS.sub(" ", text).strip()
    return bool(_WORDS.search(text)) and not _NOT_WORDS.search(text)


def _literal_words(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _is_words(node.value):
        return node.value
    if isinstance(node, ast.JoinedStr):
        text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
        if _is_words(text):
            return text
    if isinstance(node, ast.BinOp):
        return _literal_words(node.left) or _literal_words(node.right)
    if isinstance(node, ast.IfExp):
        return _literal_words(node.body) or _literal_words(node.orelse)
    return None


def stray_strings(source: str, *, errors_only: bool = False) -> list[tuple[int, str]]:
    """(line, text) of each literal that a person would read, in this source."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in ("logger", "logging"):
            continue  # for whoever reads the log, not for the person at the screen
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        is_error = bool(_ERRORS.search(name)) and name[:1].isupper()
        if is_error or (name in _UI_CALLS and not errors_only):
            for arg in [*node.args[:2], *(k.value for k in node.keywords if k.arg in _TEXT_KEYWORDS)]:
                found = _literal_words(arg)
                if found:
                    out.append((node.lineno, found))
    return out


def scan(root: Path, *, errors_only_under: tuple[str, ...], skip: tuple[str, ...]) -> list[str]:
    problems = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if any(rel.startswith(s) or rel.endswith(s) for s in skip):
            continue
        errors_only = rel.startswith(errors_only_under)
        problems += [f"{rel}:{line}: {text[:70]}" for line, text in stray_strings(path.read_text(encoding="utf-8"), errors_only=errors_only)]
    return problems


__all__ = ["scan", "stray_strings"]
