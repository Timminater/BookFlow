"""Personal library filters and the union of manual and shelf Kobo selections."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import sqlite3


def library_filter(user_id: int, filters: dict[str, Any]) -> tuple[str, list[Any]]:
    """One predicate for browsing, previews and sync. Never filter on Kobo membership."""
    clauses = ["EXISTS (SELECT 1 FROM user_library ul WHERE ul.book_id=books.id AND ul.user_id=?)"]
    params: list[Any] = [user_id]
    query = filters.get("q", "")
    terms = [token.replace('"', '""') for token in query.split() if token]
    if terms:
        clauses.append("books.id IN (SELECT rowid FROM books_fts WHERE books_fts MATCH ?)")
        params.append(" AND ".join(f'"{term}"*' for term in terms))
    state = filters.get("file_state", "all")
    fmt = filters.get("format", "")
    if state != "all" or fmt:
        entitled = """EXISTS (SELECT 1 FROM book_files bf JOIN user_file_entitlements e ON e.file_id=bf.id
            WHERE bf.book_id=books.id AND e.user_id=? AND bf.import_status='imported'"""
        params.append(user_id)
        if fmt:
            entitled += " AND lower(bf.file_format)=lower(?)"
            params.append(fmt)
        clauses.append(("NOT " if state == "needs-files" else "") + entitled + ")")
    reading = filters.get("reading", "")
    if reading:
        if reading not in ("unread", "reading", "finished"):
            raise ValueError("Invalid reading filter")
        clauses.append("""COALESCE((SELECT CASE WHEN progress>=100 THEN 'finished'
            WHEN progress>0 THEN 'reading' ELSE 'unread' END FROM user_reading_progress p
            WHERE p.book_id=books.id AND p.user_id=?),'unread')=?""")
        params.extend([user_id, reading])
    return " AND ".join(clauses), params


def _filters(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
        raise ValueError("Invalid filters")
    options = {
        "reading": ("", "unread", "reading", "finished"),
        "format": ("", "epub", "kepub", "pdf", "mobi"),
        "file_state": ("all", "with-files", "needs-files"),
        "sort": ("recent", "title", "author", "year"),
    }
    if (
        set(raw) - {*options, "q"}
        or len(raw.get("q", "")) > 300
        or any(raw.get(k, v[0]) not in v for k, v in options.items())
    ):
        raise ValueError("Invalid filters")
    return {"q": raw.get("q", "").strip(), **{k: raw.get(k, v[0]) for k, v in options.items()}}


def list_shelves(conn: sqlite3.Connection, user_id: int) -> list[dict[str, Any]]:
    return [
        {**dict(row), "filters": json.loads(row["filters"]), "kobo": bool(row["kobo"])}
        for row in conn.execute(
            "SELECT id,name,filters,kobo,version FROM smart_shelves WHERE user_id=? ORDER BY name,id",
            (user_id,),
        )
    ]


def _selections(
    conn: sqlite3.Connection, user_id: int
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    wanted: dict[int, int] = {}
    collections: list[dict[str, Any]] = []
    for shelf in conn.execute(
        "SELECT id,name,filters FROM smart_shelves WHERE user_id=? AND kobo=1 ORDER BY id",
        (user_id,),
    ):
        filters = json.loads(shelf["filters"])
        where, params = library_filter(user_id, filters)
        rows = conn.execute(
            f"""SELECT books.id, COALESCE(MAX(CASE WHEN lower(bf.file_format)=? THEN bf.id END),MAX(bf.id))
            FROM books JOIN book_files bf ON bf.book_id=books.id
            JOIN user_file_entitlements e ON e.file_id=bf.id
            WHERE e.user_id=? AND bf.import_status='imported' AND lower(bf.file_format) IN ('epub','kepub')
            AND {where} GROUP BY books.id ORDER BY books.id""",  # noqa: S608
            [filters.get("format") or "epub", user_id, *params],
        ).fetchall()
        for book_id, file_id in rows:
            wanted.setdefault(book_id, file_id)
        collections.append(
            {"id": shelf["id"], "name": shelf["name"], "book_ids": [r[0] for r in rows]}
        )
    return collections, wanted


def is_shelf_selected(conn: sqlite3.Connection, user_id: int, book_id: int) -> int | None:
    return _selections(conn, user_id)[1].get(book_id)


def reconcile_kobo_shelves(conn: sqlite3.Connection, user_id: int) -> list[dict[str, Any]]:
    """Run in the caller's write transaction, before recording collection revisions."""
    settings = conn.execute(
        "SELECT enabled,current_revision FROM user_kobo_settings WHERE user_id=?", (user_id,)
    ).fetchone()
    if not settings or not settings[0]:
        return []
    collections, wanted = _selections(conn, user_id)
    active = {
        row[0]: (row[1], row[2])
        for row in conn.execute(
            "SELECT book_id,file_id,source FROM user_kobo_books WHERE user_id=? AND desired_state='active'",
            (user_id,),
        )
    }
    revision = int(settings[1])
    for book_id in sorted(active.keys() | wanted.keys()):
        previous, source = active.get(book_id, (None, None))
        file_id = wanted.get(book_id)
        if source not in {None, "smart_shelf"} or (previous == file_id and file_id is not None):
            continue
        revision += 1
        state = "active" if file_id is not None else "deleted"
        conn.execute(
            """INSERT INTO user_kobo_books(user_id,book_id,file_id,desired_state,source,revision)
            VALUES(?,?,?,?,'smart_shelf',?)
            ON CONFLICT(user_id,book_id) DO UPDATE SET file_id=excluded.file_id,
            desired_state=excluded.desired_state,source='smart_shelf',revision=excluded.revision,
            preferred_format=NULL,request_id=NULL,updated_at=CURRENT_TIMESTAMP""",
            (user_id, book_id, file_id, state, revision),
        )
        conn.execute(
            """INSERT INTO user_kobo_changes(user_id,revision,change_type,book_id,file_id,payload_json)
            VALUES(?,?,?,?,?,?)""",
            (
                user_id,
                revision,
                "upsert" if file_id is not None else "delete",
                book_id,
                file_id,
                json.dumps(
                    {"desired_state": state, "source": "smart_shelf", "preferred_format": None}
                ),
            ),
        )
    if revision != settings[1]:
        conn.execute(
            "UPDATE user_kobo_settings SET current_revision=?,updated_at=CURRENT_TIMESTAMP WHERE user_id=?",
            (revision, user_id),
        )
    return collections


def _selected_titles(conn: sqlite3.Connection, user_id: int) -> dict[int, str]:
    return dict(
        conn.execute(
            """SELECT b.id,b.title FROM user_kobo_books k JOIN books b ON b.id=k.book_id
        WHERE k.user_id=? AND k.desired_state='active' ORDER BY b.id""",
            (user_id,),
        )
    )


def change_shelf(conn: sqlite3.Connection, user_id: int, data: dict[str, Any]) -> dict[str, Any]:
    """Preview using the real mutation and roll back unless the user confirmed this exact delta."""
    conn.execute("BEGIN IMMEDIATE")
    before = _selected_titles(conn, user_id)
    shelf_id = data.get("id")
    if shelf_id is not None and (type(shelf_id) is not int or type(data.get("version")) is not int):
        raise ValueError("Invalid shelf")
    if data.get("delete") is True:
        cursor = conn.execute(
            "DELETE FROM smart_shelves WHERE id=? AND user_id=? AND version=?",
            (shelf_id, user_id, data.get("version")),
        )
    else:
        name = data.get("name")
        kobo = data.get("kobo", False)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or type(kobo) is not bool:
            raise ValueError("Invalid shelf")
        if (
            kobo
            and not conn.execute(
                "SELECT 1 FROM user_kobo_settings WHERE user_id=? AND enabled=1", (user_id,)
            ).fetchone()
        ):
            raise ValueError("Kobo is disabled")
        filters = json.dumps(_filters(data.get("filters")))
        if shelf_id is None:
            if (
                conn.execute(
                    "SELECT COUNT(*) FROM smart_shelves WHERE user_id=?", (user_id,)
                ).fetchone()[0]
                >= 50
            ):
                raise ValueError("Too many shelves")
            cursor = conn.execute(
                "INSERT INTO smart_shelves(name,filters,kobo,user_id) VALUES(?,?,?,?)",
                (name.strip(), filters, kobo, user_id),
            )
            shelf_id = cursor.lastrowid
        else:
            cursor = conn.execute(
                """UPDATE smart_shelves SET name=?,filters=?,kobo=?,version=version+1
                WHERE user_id=? AND id=? AND version=?""",
                (name.strip(), filters, kobo, user_id, shelf_id, data["version"]),
            )
    if not cursor.rowcount:
        raise ValueError("Shelf unavailable or already changed")
    collections = reconcile_kobo_shelves(conn, user_id)
    after = _selected_titles(conn, user_id)
    members = next((x["book_ids"] for x in collections if x["id"] == shelf_id), [])
    preview = {
        "add": [{"id": i, "title": after[i]} for i in after if i not in before],
        "remove": [{"id": i, "title": before[i]} for i in before if i not in after],
        "members": [{"id": i, "title": after[i]} for i in members],
    }
    confirmed = data.get("confirm") == preview
    if not confirmed:
        conn.rollback()
    return {"preview": preview, "saved": confirmed, "items": list_shelves(conn, user_id)}
