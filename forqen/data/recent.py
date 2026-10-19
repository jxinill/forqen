"""Records loaded recently, kept between page runs until anything changes.

Finance and Sales figures are calculated in Python from the records (the same calculations for every page and every
assistant answer), so a page first loads them. With three years of a busy business (200,000 transactions) that load
takes a couple of seconds. The loaded records are kept here and reused by the next page run, as long as nothing has
changed since:

* every insert, update or delete of a business record, by this app or by another program (for example the demo reset
  tool), adds one to the database's revision number (triggers, migration 13), and the next read loads again.

Signing in and the activity log do not count, so moving between pages reuses the records. Only the few most recently
used loads are kept, to bound memory. The records are frozen objects and every caller gets its own copy of the list, so
nobody can change what the next caller sees.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, TypeVar

from .database import Database

T = TypeVar("T")
MAX_KEPT = 6  # loads kept at once (each is one business's transactions or orders)

_kept: OrderedDict[Hashable, tuple[Hashable, Any]] = OrderedDict()
_lock = threading.Lock()


def remembered(db: Database, key: Hashable, load: Callable[[], list[T]]) -> list[T]:
    """load(), or the list loaded earlier for `key` if the database has not changed since."""
    stamp = db.change_stamp()
    if stamp is None:  # a database that cannot tell whether it changed: always load
        return list(load())
    full_key = (db.description, key)
    with _lock:
        found = _kept.get(full_key)
        if found is not None and found[0] == stamp:
            _kept.move_to_end(full_key)
            return list(found[1])
    value = load()
    with _lock:
        _kept[full_key] = (stamp, value)
        _kept.move_to_end(full_key)
        while len(_kept) > MAX_KEPT:
            _kept.popitem(last=False)
    return list(value)


def forget_all() -> None:
    with _lock:
        _kept.clear()


__all__ = ["MAX_KEPT", "forget_all", "remembered"]
