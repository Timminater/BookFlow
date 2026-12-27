"""Shared conflict resolution and edition-bound reading checkpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import sqlite3

READING_POSITIONS_SCHEMA = """
CREATE TABLE reader_checkpoints (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES book_files(id) ON DELETE CASCADE,
    locator TEXT NOT NULL,
    progression REAL NOT NULL,
    source TEXT NOT NULL,
    read_at TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY (user_id,book_id,file_id,locator)
);
"""


def outdated_action(old: sqlite3.Row, action: datetime, now: datetime) -> bool:
    """Compare actual actions, never sync time, page number or reading direction.

    An invalid future timestamp from an earlier client must not lock a reader
    out of saving progress. Accept the first real action to repair the clock.
    """
    previous = datetime.fromisoformat(old["reader_updated_at"] or old["updated_at"])
    if previous.tzinfo is None:
        previous = previous.replace(tzinfo=UTC)
    return action <= previous <= now


def remember_position(conn: sqlite3.Connection, old: sqlite3.Row | None) -> None:
    """Preserve at most five distinct precise positions per reader and edition."""
    if old is None or old["file_id"] is None or not old["locator_json"]:
        return
    locator = conn.execute("SELECT json_extract(?, '$.value')", (old["locator_json"],)).fetchone()[
        0
    ]
    if not isinstance(locator, str) or not locator.startswith(("epubcfi(", "page:")):
        return
    scope = (old["user_id"], old["book_id"], old["file_id"])
    conn.execute(
        """INSERT OR REPLACE INTO reader_checkpoints
        (user_id,book_id,file_id,locator,progression,source,read_at,revision)
        VALUES (?,?,?,?,?,?,?,?)""",
        (
            *scope,
            locator,
            old["progress"] / 100,
            old["source"],
            old["reader_updated_at"] or old["updated_at"],
            old["revision"],
        ),
    )
    conn.execute(
        """DELETE FROM reader_checkpoints WHERE rowid IN (
        SELECT rowid FROM reader_checkpoints WHERE user_id=? AND book_id=? AND file_id=?
        ORDER BY revision DESC LIMIT -1 OFFSET 5)""",
        scope,
    )


def previous_positions(
    conn: sqlite3.Connection, user_id: int, book_id: int
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT c.file_id, c.locator, c.progression, c.source, c.read_at
        FROM reader_checkpoints c
        JOIN book_files f ON f.id=c.file_id AND f.book_id=c.book_id
        JOIN user_file_entitlements e ON e.file_id=f.id AND e.user_id=c.user_id
        WHERE c.user_id=? AND c.book_id=? AND f.import_status='imported'
        ORDER BY c.revision DESC""",
        (user_id, book_id),
    )
    return [dict(row) for row in rows]
