"""Non-destructive checks, reader feedback and a bounded administrator inbox."""

from __future__ import annotations

import hashlib
import posixpath
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from bookflow.core.kepub_converter import KepubConversionError, validate_epub_container
from bookflow.core.path_security import (
    PathSecurityError,
    resolve_allowed_directory,
    resolve_library_file,
)

if TYPE_CHECKING:
    import sqlite3


def _document(archive: ZipFile, name: str) -> bytes:
    if archive.getinfo(name).file_size > 4 * 1024 * 1024:
        raise ValueError("Oversized document")
    return archive.read(name)


def inspect_epub(path: Path) -> dict[str, str]:
    """Never rewrite or unpack the original. Package issues are advisory."""
    try:
        validate_epub_container(path)
    except OSError, KepubConversionError, RuntimeError, ValueError, NotImplementedError:
        return {"result": "invalid", "detail": "container"}
    info = {"result": "ok", "detail": "package"}
    try:
        with ZipFile(path) as archive:
            root = fromstring(_document(archive, "META-INF/container.xml")).find(".//{*}rootfile")
            if root is None:
                return {"result": "warning", "detail": "metadata"}
            name = root.attrib["full-path"]
            package = fromstring(_document(archive, name))
            for key, tag in (("title", "title"), ("author", "creator"), ("language", "language")):
                value = package.findtext("{*}metadata/{*}" + tag)
                if value:
                    info[key] = value.strip()[:300]
            manifest = {
                item.attrib["id"]: item.attrib["href"]
                for item in package.findall("{*}manifest/{*}item")
            }
            spine = package.findall("{*}spine/{*}itemref")
            if not spine:
                return {**info, "result": "warning", "detail": "spine"}
            members = set(archive.namelist())
            for item in spine:
                href = unquote(manifest[item.attrib["idref"]].split("#", 1)[0])
                member = posixpath.normpath(posixpath.join(posixpath.dirname(name), href))
                if member not in members:
                    return {**info, "result": "warning", "detail": "chapter"}
    except (
        BadZipFile,
        KeyError,
        OSError,
        ParseError,
        ValueError,
        RuntimeError,
        DefusedXmlException,
        LookupError,
    ):
        return {**info, "result": "warning", "detail": "metadata"}
    return info


def record_inspection(conn: sqlite3.Connection, file_id: int, info: dict[str, str]) -> None:
    conn.execute(
        """INSERT INTO epub_inspections(file_id,result,detail) VALUES(?,?,?)
        ON CONFLICT(file_id) DO UPDATE SET result=excluded.result,detail=excluded.detail,checked_at=CURRENT_TIMESTAMP""",
        (file_id, info["result"], info["detail"]),
    )


def inbox_file(root: Path, name: str) -> Path:
    if (
        Path(name).name != name
        or Path(name).suffix.lower() != ".epub"
        or "/" in name
        or "\\" in name
    ):
        raise ValueError("Invalid inbox entry")
    inbox = resolve_allowed_directory(root / "inbox")
    source = resolve_library_file(inbox / name, allowed_roots=(inbox,))
    if source.stat().st_size > 100 * 1024 * 1024:
        raise ValueError("Too large")
    return source


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inbox_entries(
    conn: sqlite3.Connection, root: Path | None, offset: int = 0
) -> list[dict[str, Any]]:
    if root is None or not (root / "inbox").is_dir():
        return []
    try:
        folder = resolve_allowed_directory(root / "inbox")
        names = sorted(p.name for p in folder.iterdir() if p.suffix.lower() == ".epub")
    except PathSecurityError, OSError:
        return []
    items = []
    for name in names[offset : offset + 20]:
        item: dict[str, Any] = {"name": name, "matches": []}
        try:
            path = inbox_file(root, name)
            info = inspect_epub(path)
            item.update(info)
            digest = file_digest(path)
            item["digest"] = digest
            duplicate = conn.execute(
                "SELECT book_id FROM book_files WHERE sha256=?", (digest,)
            ).fetchone()
            if duplicate:
                item["duplicate"] = duplicate[0]
            title = info.get("title") or path.stem
            item["matches"] = [
                dict(row)
                for row in conn.execute(
                    """SELECT b.id,b.title,b.author,b.language,
                (SELECT COUNT(*) FROM requests r WHERE r.book_id=b.id AND r.status IN ('approved','pending_approval')) AS requests,
                EXISTS(SELECT 1 FROM book_files f WHERE f.book_id=b.id AND f.import_status='imported') AS has_file
                FROM books b WHERE trim(b.title)=trim(?) COLLATE NOCASE ORDER BY requests DESC,b.id LIMIT 15""",
                    (title,),
                )
            ]
        except OSError, ValueError, PathSecurityError:
            item.update(result="invalid", detail="unavailable")
        items.append(item)
    return items


def report_problem(
    conn: sqlite3.Connection, user_id: int, book_id: int, file_id: int, reason: str
) -> bool:
    cursor = conn.execute(
        """INSERT INTO book_file_feedback(user_id,file_id,reason)
        SELECT ul.user_id,f.id,? FROM book_files f JOIN user_library ul ON ul.book_id=f.book_id
        JOIN user_file_entitlements e ON e.user_id=ul.user_id AND e.file_id=f.id
        WHERE ul.user_id=? AND f.book_id=? AND f.id=? AND f.import_status='imported'
        ON CONFLICT(user_id,file_id,reason) DO UPDATE SET reported_at=CURRENT_TIMESTAMP,resolved_at=NULL""",
        (reason, user_id, book_id, file_id),
    )
    return cursor.rowcount > 0


def operations(conn: sqlite3.Connection, query: str) -> dict[str, Any]:
    files = [
        dict(row)
        for row in conn.execute(
            """SELECT f.id,b.id AS book_id,b.title,b.author,f.file_format,i.checked_at,i.result,i.detail,
        (SELECT group_concat(DISTINCT reason) FROM book_file_feedback r WHERE r.file_id=f.id AND r.resolved_at IS NULL) AS feedback
        FROM book_files f JOIN books b ON f.book_id=b.id LEFT JOIN epub_inspections i ON i.file_id=f.id
        WHERE f.import_status='imported' AND (instr(lower(b.title),lower(?)) OR cast(b.id as text)=?)
        ORDER BY feedback IS NULL, i.result='invalid' DESC, f.id DESC LIMIT 50""",
            (query, query),
        )
    ]
    attempts = [
        dict(row)
        for row in conn.execute("""SELECT a.id,p.id AS process_id,b.title,a.status,a.updated_at,a.client_type,
        a.external_job_id IS NOT NULL AS client_reference,
        (SELECT COUNT(*) FROM requests r WHERE r.request_process_id=p.id AND r.status='approved') AS recipients,
        EXISTS(SELECT 1 FROM book_files f WHERE f.book_id=p.book_id AND f.import_status='imported') AS imported
        FROM request_attempts a JOIN request_processes p ON p.active_request_attempt_id=a.id JOIN books b ON b.id=p.book_id
        WHERE a.status IN ('queued','submitted','downloading','importing') AND datetime(a.updated_at)<datetime('now','-24 hours')
        ORDER BY datetime(a.updated_at) LIMIT 50""")
    ]
    return {"files": files, "attempts": attempts}
