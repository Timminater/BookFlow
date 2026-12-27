"""Kobo delivery history, collection deltas and pending USB pairing metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from bookflow.core.kobo_protocol import book_uuid, timestamp

if TYPE_CHECKING:
    import sqlite3

KOBO_DELIVERY_SQL = """
CREATE TABLE IF NOT EXISTS kobo_pair_reservations (
    token_id INTEGER PRIMARY KEY REFERENCES kobo_tokens(id) ON DELETE CASCADE,
    previous_id INTEGER,
    confirmed_at TEXT
);
CREATE TABLE IF NOT EXISTS kobo_delivery (
    token_id INTEGER NOT NULL REFERENCES kobo_tokens(id) ON DELETE CASCADE,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES book_files(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('offered','requested','skipped')),
    reason TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (token_id, book_id)
);
CREATE TABLE IF NOT EXISTS kobo_delivery_retries (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    retry_at TEXT NOT NULL,
    PRIMARY KEY (user_id,book_id)
);
CREATE TABLE IF NOT EXISTS kobo_collections (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    shelf_id INTEGER NOT NULL,
    tag_id TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL,
    first_revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    contents TEXT,
    PRIMARY KEY(user_id,shelf_id),
    UNIQUE(user_id,revision)
);
"""


@dataclass(frozen=True, slots=True)
class Delivery:
    book_id: int
    file_id: int
    status: str
    reason: str | None = None
    revision: int | None = None


def delivery_summary(conn: sqlite3.Connection, user_id: int) -> dict[str, Any]:
    """Only show events for the current pairing and the exact selected edition."""
    settings = conn.execute(
        "SELECT enabled FROM user_kobo_settings WHERE user_id = ?", (user_id,)
    ).fetchone()
    token = conn.execute(
        "SELECT id, device_label FROM kobo_tokens WHERE user_id = ? AND revoked_at IS NULL",
        (user_id,),
    ).fetchone()
    books = conn.execute(
        """SELECT k.book_id, k.file_id, COALESCE(d.status,'selected') AS status,
                  d.reason, COALESCE(d.updated_at,k.updated_at) AS updated_at
           FROM user_kobo_books k
           JOIN user_file_entitlements e ON e.user_id=k.user_id AND e.file_id=k.file_id
           JOIN book_files f ON f.id=k.file_id AND f.import_status='imported'
           LEFT JOIN kobo_delivery d ON d.token_id=? AND d.book_id=k.book_id
                  AND d.file_id=k.file_id AND d.revision=k.revision
           WHERE k.user_id=? AND k.desired_state='active' ORDER BY k.book_id""",
        (token["id"] if token else None, user_id),
    )
    return {
        "enabled": bool(settings and settings["enabled"]),
        "device_label": token["device_label"] if token else None,
        "paired": token is not None,
        "books": [dict(row) for row in books],
    }


def reconcile_collections(
    conn: sqlite3.Connection, user_id: int, shelves: list[dict[str, Any]], now: str
) -> None:
    """Assign revisions after book changes. Retain one row per tag, including tombstones."""
    previous = {
        row["shelf_id"]: row
        for row in conn.execute("SELECT * FROM kobo_collections WHERE user_id=?", (user_id,))
    }
    active = {
        shelf["id"]: json.dumps({"name": shelf["name"], "book_ids": sorted(set(shelf["book_ids"]))})
        for shelf in shelves
    }
    for shelf_id in sorted(active.keys() | previous.keys()):
        old = previous.get(shelf_id)
        contents = active.get(shelf_id)
        if old is not None and old["contents"] == contents:
            continue
        revision = conn.execute(
            """UPDATE user_kobo_settings SET current_revision=current_revision+1, updated_at=?
               WHERE user_id=? RETURNING current_revision""",
            (now, user_id),
        ).fetchone()[0]
        first_revision, created_at = revision, now
        if old is not None and old["contents"] is not None:
            first_revision, created_at = old["first_revision"], old["created_at"]
        conn.execute(
            """INSERT INTO kobo_collections
               (user_id,shelf_id,tag_id,revision,first_revision,created_at,updated_at,contents)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id,shelf_id) DO UPDATE SET
               revision=excluded.revision,first_revision=excluded.first_revision,
               created_at=excluded.created_at,updated_at=excluded.updated_at,contents=excluded.contents""",
            (
                user_id,
                shelf_id,
                old["tag_id"] if old else str(uuid4()),
                revision,
                first_revision,
                created_at,
                now,
                contents,
            ),
        )


def collection_change(change: dict[str, Any], since: int) -> dict[str, Any]:
    """Translate a user-owned collection snapshot into a Nickel tag delta."""
    entry = change["payload"]
    tag: dict[str, Any] = {"Id": entry["id"], "LastModified": timestamp(change["created_at"])}
    if entry["contents"] is None:
        return {"DeletedTag": {"Tag": tag}}
    data = json.loads(entry["contents"])
    tag.update(
        Type="UserTag",
        Created=timestamp(entry["created_at"]),
        Name=data["name"],
        Items=[
            {"Type": "ProductRevisionTagItem", "RevisionId": book_uuid(book_id)}
            for book_id in data["book_ids"]
        ],
    )
    kind = "NewTag" if entry["first_revision"] > since else "ChangedTag"
    return {kind: {"Tag": tag}}
