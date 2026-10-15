"""A read cache that lives only for one unit of read-only work (one assistant tool run, or one answer).

The assistant's tools only read. One tool run may build its output twice (money display rule) and one answer runs
several tools, each loading the same records; inside `read_cache()` the first load is reused. Outside it nothing is
cached, so the app never shows stale data: every new tool run or answer reads the database again.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

T = TypeVar("T")
_CACHE: ContextVar[dict[Hashable, Any] | None] = ContextVar("forqen_read_cache", default=None)


@contextmanager
def read_cache() -> Iterator[None]:
    """Reuse loads inside this block. Nested blocks share the outermost cache."""
    if _CACHE.get() is not None:
        yield
        return
    token = _CACHE.set({})
    try:
        yield
    finally:
        _CACHE.reset(token)


def cached(key: Hashable, load: Callable[[], T]) -> T:
    """load() once per read_cache block for this key; outside a block, always load()."""
    cache = _CACHE.get()
    if cache is None:
        return load()
    if key not in cache:
        cache[key] = load()
    return cache[key]


__all__ = ["cached", "read_cache"]
