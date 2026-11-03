"""What still points at a record, found from the database's own foreign keys, so nothing that uses it can be missed."""

from __future__ import annotations

import sqlite3


def references(conn: sqlite3.Connection, table: str, record_id: int) -> dict[str, list[int]]:
    """Each table holding rows that point at this record -> those rows' ids."""
    out: dict[str, list[int]] = {}
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    for other in tables:
        for fk in conn.execute(f"PRAGMA foreign_key_list({other})").fetchall():  # noqa: S608
            if fk["table"] == table:
                rows = conn.execute(f"SELECT rowid FROM {other} WHERE {fk['from']} = ?", (record_id,)).fetchall()  # noqa: S608
                if rows:
                    out.setdefault(other, []).extend(r[0] for r in rows)
    return out


__all__ = ["references"]
