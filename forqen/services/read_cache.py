"""A read cache that lives only for one unit of work: one page run, one assistant answer or one tool run.

One page may show the same records in several places (the Finance overview reads every transaction for its filters and
for its figures), one tool run may build its output twice (money display rule) and one answer runs several tools, each
loading the same records; inside `read_cache()` the first load is reused. Any database write empties the cache at once
(forqen/data/database.py calls back after every transaction that changed something), so a page that saves and then
reads sees the new records. Outside a block nothing is cached: every page run and every answer reads the database again.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

from forqen.data.database import on_write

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


def forget_reads() -> None:
    """Empty the current block's cache (called after every database write)."""
    cache = _CACHE.get()
    if cache:
        cache.clear()


on_write(forget_reads)

__all__ = ["cached", "forget_reads", "read_cache"]
