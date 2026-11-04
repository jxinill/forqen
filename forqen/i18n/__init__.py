"""Every word Forqen shows a person comes from a catalog here, in English, Hindi or Gujarati, with English as the fallback.

`tr("key", name=value)` is the text in the current person's language. `lt("key")` is the same for a constant made when a module loads, before anyone
is signed in: it stays lazy, and turns into the right language whenever it is shown. `set_language` is called at the start of each page run; `in_language`
is for what must stay in one language whoever asks, such as PDFs and files for an accountant. Nothing here imports the rest of Forqen.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache, wraps
from pathlib import Path

CATALOGS = Path(__file__).parent / "catalogs"
LANGUAGES = {"en": "English", "hi": "हिन्दी", "gu": "ગુજરાતી"}
DEFAULT_LANGUAGE = "en"
TO_REVIEW = "to review"

_current: ContextVar[str] = ContextVar("forqen_language", default=DEFAULT_LANGUAGE)
_texts: dict[str, dict[str, str]] = {}


def _load(language: str) -> dict[str, str]:
    if language not in _texts:
        path = CATALOGS / f"{language}.json"
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        _texts[language] = {k: v["text"] if isinstance(v, dict) else v for k, v in raw.items()}
    return _texts[language]


def reload_catalogs() -> None:
    _texts.clear()


def current_language() -> str:
    return _current.get()


def set_language(language: str | None) -> None:
    _current.set(language if language in LANGUAGES else DEFAULT_LANGUAGE)


@contextmanager
def in_language(language: str) -> Iterator[None]:
    token = _current.set(language)
    try:
        yield
    finally:
        _current.reset(token)


def in_english(fn):
    """For what stays in English whoever asks: PDFs, the CA pack, file templates a person fills in and imports back."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        with in_language(DEFAULT_LANGUAGE):
            return fn(*args, **kwargs)

    return wrapper


def reads_any_language(fn):
    """For a parse that compares text with labels: a file says "Income" whoever imports it, and a form may hold the label in the person's own language."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        with in_language(DEFAULT_LANGUAGE):
            found = fn(*args, **kwargs)
        return found if found is not None else fn(*args, **kwargs)

    return wrapper


def tr(key: str, /, *, lang: str | None = None, **params: object) -> str:
    """The text for this key in the current language, or English where it has no translation yet."""
    english = _load(DEFAULT_LANGUAGE)
    language = lang or _current.get()
    text = _load(language).get(key) if language != DEFAULT_LANGUAGE else None
    if text is None:
        text = english.get(key)
        if text is None:
            raise KeyError(f"No such message: {key}")
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError):  # a translation with a broken placeholder: the English is always right
        return english[key].format(**params)


class Lazy(str):
    """A constant in a catalog: reads as text, in whichever language is current when it is used."""

    __slots__ = ("key", "params")

    def __new__(cls, key: str, **params: object) -> Lazy:
        self = super().__new__(cls, tr(key, lang=DEFAULT_LANGUAGE, **params))
        self.key, self.params = key, params
        return self

    def __str__(self) -> str:
        return tr(self.key, **self.params)

    def __format__(self, spec: str) -> str:
        return format(str(self), spec)

    def __eq__(self, other: object) -> bool:
        return str(self) == (str(other) if isinstance(other, str) else other)

    def __ne__(self, other: object) -> bool:
        return not self == other

    __hash__ = str.__hash__  # by its English text, so it stays one key in a dict whatever the language

    def __add__(self, other: str) -> str:
        return str(self) + str(other)

    def __radd__(self, other: str) -> str:
        return str(other) + str(self)

    def __mod__(self, other: object) -> str:
        return str(self) % other

    def __contains__(self, item: object) -> bool:
        return str(item) in str(self)

    def __len__(self) -> int:
        return len(str(self))

    def __iter__(self) -> Iterator[str]:
        return iter(str(self))

    def __getitem__(self, index):
        return str(self)[index]

    def __reduce__(self):
        return (_rebuild, (self.key, self.params))


def _rebuild(key: str, params: dict) -> Lazy:
    return Lazy(key, **params)


def _delegate(name: str):
    def method(self, *args, **kwargs):
        return getattr(str(self), name)(*args, **kwargs)

    method.__name__ = name
    return method


for _name in ("capitalize", "casefold", "center", "count", "encode", "endswith", "find", "format", "index", "isalpha", "isdigit", "join", "ljust", "lower", "lstrip", "partition", "removeprefix",
              "removesuffix", "replace", "rfind", "rjust", "rsplit", "rstrip", "split", "splitlines", "startswith", "strip", "title", "upper", "zfill"):  # fmt: skip
    setattr(Lazy, _name, _delegate(_name))


def from_english(text: str) -> str:
    """This English sentence or label in the current language, when the catalog has it word for word and it takes no values."""
    if current_language() == DEFAULT_LANGUAGE:
        return text
    key = _english_keys().get(text.strip())
    return text if key is None else text.replace(text.strip(), tr(key))


@cache
def _english_keys() -> dict[str, str]:
    english = json.loads((CATALOGS / "en.json").read_text(encoding="utf-8"))
    return {text.strip(): key for key, text in sorted(english.items(), reverse=True) if "{" not in text and not key.startswith("whatsapp.")}


def lt(key: str, /, **params: object) -> Lazy:
    return Lazy(key, **params)


__all__ = ["DEFAULT_LANGUAGE", "LANGUAGES", "TO_REVIEW", "Lazy", "current_language", "from_english", "in_english", "in_language", "reads_any_language", "lt", "reload_catalogs", "set_language", "tr"]
