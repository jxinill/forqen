"""The words tools write, in the language of the answer. Tools always run in English, because templates find figures by their
English labels; what they wrote is put into Hindi or Gujarati just before it is shown. Only whole known phrases change, and the
figures inside a phrase are carried across exactly as they are, so a translated answer has the same figures as the English one.

Entries live in the catalogs under `tool_text.`: `{n}`, `{n2}` hold a figure, any other name a piece of text up to the next
punctuation. Text from the assistant's own plugin keys counts too, as do month and weekday names."""

from __future__ import annotations

import json
import re
from functools import cache

from . import CATALOGS, DEFAULT_LANGUAGE, current_language

_FIGURE = r"[−\-+]?₹?\d[\d,]*(?:\.\d+)?%?"
_DAY = r"\d{1,2} [A-Z][a-z]{2}(?: \d{4})?"
_TEXT = r"[^\n;:()]+?"
_REST = r"[^\n.]+"
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)[^{}]*\}")
_PREFIXES = ("tool_text.", "tool_note.", "dates.month_", "dates.weekday_")
_PLUGIN_KEY = re.compile(r"assistant_plugin\.|alerts_plugin\.|\.bridges\.|\.alert_rules\.|\.assistant_templates\.|^finance\.anomalies\.|^finance\.forecast\.|^models\.parties\.|^finance\.models\.")
_SENTENCE_KEY = re.compile(r"\.alert_rules\.|^finance\.anomalies\.")  # long sentences with values of their own
_LETTER = r"[A-Za-z]"


def _read(language: str) -> dict:
    return json.loads((CATALOGS / f"{language}.json").read_text(encoding="utf-8"))


def _text_of(entry) -> str:
    return entry["text"] if isinstance(entry, dict) else str(entry)


def _pattern(english: str) -> str:
    out, last = [], 0
    for m in _PLACEHOLDER.finditer(english):
        out.append(re.escape(english[last:m.start()]))
        name = m[1]
        out.append(f"(?P<{name}>{_FIGURE if re.fullmatch(r'n[0-9]*', name) else _DAY if name.startswith('day') else _REST if name == 'rest' else _TEXT})")
        last = m.end()
    out.append(re.escape(english[last:]))
    return "".join(out)


@cache
def _tables(language: str) -> tuple[list[tuple[re.Pattern, str]], re.Pattern | None, dict[str, str]]:
    english, local = _read(DEFAULT_LANGUAGE), _read(language)
    patterns: list[tuple[re.Pattern, str]] = []
    phrases: dict[str, str] = {}
    for key, text in english.items():
        if key not in local:
            continue
        ours = key.startswith(_PREFIXES)
        if not ours and not _PLUGIN_KEY.search(key):
            continue
        text = text.strip()
        translated = _text_of(local[key]).strip()
        if _PLACEHOLDER.search(text):
            if (ours and re.search(_LETTER, text)) or (_SENTENCE_KEY.search(key) and len(_PLACEHOLDER.sub("", text)) >= 12):
                patterns.append((re.compile(rf"(?<![\w])(?:{_pattern(text)})(?![\w])"), translated))
        elif translated != text and len(text) > 1 and re.search(_LETTER, text):
            phrases[text] = translated
    patterns.sort(key=lambda p: -len(p[0].pattern))
    joined = "|".join(re.escape(p) for p in sorted(phrases, key=len, reverse=True))
    return patterns, re.compile(rf"(?<![\w])(?:{joined})(?![\w])") if joined else None, phrases


def _filled(match: re.Match, template: str) -> str:
    values = match.groupdict()
    return _PLACEHOLDER.sub(lambda m: values.get(m[1], ""), template)


def localize(text: object) -> str:
    """Tool text in the current language; anything it does not know, such as a customer's name, stays as written."""
    plain = str(text)
    language = current_language()
    if language == DEFAULT_LANGUAGE or not plain:
        return plain
    patterns, known, phrases = _tables(language)
    for pattern, template in patterns:
        plain = pattern.sub(lambda m, t=template: _filled(m, t), plain)
    return known.sub(lambda m: phrases[m[0]], plain) if known else plain


def column_name(key: str) -> str:
    """A row's key ("expected_stock") as a table heading, in the current language."""
    words = str(key).replace("_", " ")
    return localize(words[:1].upper() + words[1:])


__all__ = ["column_name", "localize"]
