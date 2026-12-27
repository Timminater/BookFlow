"""Suggest one explicit next action, without creating requests or changing progress."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import sqlite3


def next_in_series(conn: sqlite3.Connection, user_id: int) -> list[dict[str, Any]]:
    # Pair a series with its author, not just its often-reused display name.
    finished = conn.execute(
        """SELECT b.id,b.author,b.series_name,b.series_position,b.language,
        EXISTS(SELECT 1 FROM dismissed_series d WHERE d.user_id=p.user_id AND d.book_id=b.id) AS hidden,
        EXISTS(SELECT 1 FROM monitors m WHERE m.user_id=p.user_id AND m.monitor_type='series'
            AND m.status='active' AND m.query=b.series_name COLLATE NOCASE) AS following
        FROM user_reading_progress p JOIN books b ON p.book_id=b.id
        JOIN user_library ul ON ul.book_id=b.id AND ul.user_id=p.user_id
        WHERE p.user_id=? AND p.progress=100 AND b.series_position IS NOT NULL
            AND trim(b.series_name)<>'' AND trim(b.author)<>''
        ORDER BY p.updated_at DESC, b.id DESC""",
        (user_id,),
    ).fetchall()
    latest: dict[tuple[str, str], sqlite3.Row] = {}
    for row in finished:
        key = (row["series_name"].strip().casefold(), row["author"].strip().casefold())
        if key not in latest or row["series_position"] > latest[key]["series_position"]:
            latest[key] = row

    result = []
    for row in latest.values():
        if row["hidden"]:
            continue
        position = row["series_position"]
        # Never jump over an unknown volume. Fractional volumes are valid.
        candidates = conn.execute(
            """SELECT b.id,b.title,b.author,b.series_position,b.cover_url,b.language,
            EXISTS(SELECT 1 FROM book_files f WHERE f.book_id=b.id AND f.import_status='imported') AS available,
            (SELECT f.id FROM book_files f JOIN user_file_entitlements e ON e.file_id=f.id
                JOIN user_library ul ON ul.user_id=e.user_id AND ul.book_id=f.book_id
                WHERE f.book_id=b.id AND e.user_id=? AND f.import_status='imported'
                    AND lower(f.file_format) IN ('epub','kepub','pdf','mobi','azw3','fb2')
                ORDER BY CASE lower(f.file_format) WHEN 'epub' THEN 0 ELSE 1 END,f.id DESC LIMIT 1) AS file_id,
            EXISTS(SELECT 1 FROM requests r WHERE r.user_id=? AND r.book_id=b.id AND r.status IN ('pending_approval','approved')) AS requested
            FROM books b JOIN book_catalog_series bs ON bs.book_id=b.id
            JOIN catalog_series s ON s.id=bs.series_id
            WHERE s.normalized_name=lower(trim(?)) AND trim(b.author)=trim(?) COLLATE NOCASE
            AND b.series_position>? AND b.series_position<=?
            ORDER BY b.series_position, file_id IS NULL, available DESC,b.id""",
            (user_id, user_id, row["series_name"], row["author"], position, int(position) + 1),
        ).fetchall()
        entry: dict[str, Any] = {
            "finished_id": row["id"],
            "series": row["series_name"],
            "author": row["author"],
            "position": position,
            "following": bool(row["following"]),
            "book": None,
        }
        if candidates:
            first = candidates[0]["series_position"]
            editions = [c for c in candidates if c["series_position"] == first]
            matching = [c for c in editions if row["language"] and c["language"] == row["language"]]
            editions = matching or editions
            if len({c["title"].strip().casefold() for c in editions}) == 1:
                entry["book"] = dict(editions[0])
        result.append(entry)
        if len(result) == 12:
            break
    return result
