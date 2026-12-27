"""Contract tests for the shared catalog, monitors and reading progress."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from flask import Flask

from bookflow.core.catalog_monitor_service import CatalogMonitorService
from bookflow.core.library_service import LibraryService
from bookflow.core.user_db import UserDB
from bookflow.core.v1_api import V1Actor, register_v1_api


def _database(tmp_path: Path) -> tuple[Path, int, int]:
    path = tmp_path / "users.db"
    db = UserDB(str(path))
    db.initialize()
    user = db.create_user(username="reader")
    other = db.create_user(username="other")
    with sqlite3.connect(path) as conn:
        book_id = conn.execute(
            "INSERT INTO books(metadata_provider, provider_book_id, title, author, series_name, metadata_json) VALUES ('test', 'one', 'The Dune', 'Frank Herbert', 'Dune', '{\"description\":\"desert planet\"}')"
        ).lastrowid
        conn.execute(
            "INSERT INTO user_library(user_id, book_id) VALUES (?, ?)", (user["id"], book_id)
        )
        conn.execute(
            "INSERT INTO user_library(user_id, book_id) VALUES (?, ?)", (other["id"], book_id)
        )
        file_id = conn.execute(
            """INSERT INTO book_files(book_id, storage_path, file_format, size_bytes, sha256, import_status)
               VALUES (?, ?, 'epub', 1, ?, 'imported')""",
            (book_id, str(tmp_path / "reader.epub"), "a" * 64),
        ).lastrowid
        conn.execute(
            "INSERT INTO user_file_entitlements(user_id, file_id) VALUES (?, ?)",
            (user["id"], file_id),
        )
    return path, int(user["id"]), int(book_id)


def test_catalog_recent_is_deduplicated_and_fts_searches(tmp_path: Path) -> None:
    path, _user_id, book_id = _database(tmp_path)
    service = CatalogMonitorService(str(path))

    recent = service.recent(offset=0, limit=50)
    searched = service.catalog_books(
        query="desert", author_id=None, series_id=None, offset=0, limit=50
    )
    assert recent["total"] == 1
    assert recent["items"][0]["id"] == book_id
    assert searched["items"][0]["id"] == book_id
    assert (
        service.catalog_entities(entity="authors", query="Herbert", offset=0, limit=10)["items"][0][
            "book_count"
        ]
        == 1
    )


def test_catalog_recent_uses_file_import_time_without_library_membership(tmp_path: Path) -> None:
    path = tmp_path / "recent-import.db"
    db = UserDB(str(path))
    db.initialize()
    with sqlite3.connect(path) as conn:
        book_id = conn.execute(
            """
            INSERT INTO books(metadata_provider, provider_book_id, title, metadata_json)
            VALUES ('test', 'recent-import', 'Recently imported', '{}')
            """
        ).lastrowid
        conn.execute(
            """
            INSERT INTO book_files(
                book_id, storage_path, file_format, size_bytes, sha256,
                import_status, imported_at
            ) VALUES (?, ?, 'epub', 1, ?, 'imported', '2026-07-28T10:00:00+00:00')
            """,
            (book_id, str(tmp_path / "recent.epub"), "b" * 64),
        )

    recent = CatalogMonitorService(str(path)).recent(offset=0, limit=10)

    assert recent["total"] == 1
    assert recent["items"][0]["id"] == book_id
    assert recent["items"][0]["added_at"] == "2026-07-28T10:00:00+00:00"


def test_catalog_hides_library_metadata_without_an_imported_file(tmp_path: Path) -> None:
    path, user_id, _book_id = _database(tmp_path)
    with sqlite3.connect(path) as conn:
        hidden_id = conn.execute(
            """INSERT INTO books(metadata_provider, provider_book_id, title, author, metadata_json)
               VALUES ('test', 'pending', 'Pending import', 'No Files', '{}')"""
        ).lastrowid
        conn.execute(
            "INSERT INTO user_library(user_id, book_id) VALUES (?, ?)", (user_id, hidden_id)
        )
    service = CatalogMonitorService(str(path))

    assert (
        service.catalog_books(query=None, author_id=None, series_id=None, offset=0, limit=50)[
            "total"
        ]
        == 1
    )
    assert service.recent(offset=0, limit=50)["total"] == 1
    assert all(
        item["name"] != "No Files"
        for item in service.catalog_entities(entity="authors", query=None, offset=0, limit=50)[
            "items"
        ]
    )


def test_catalog_groups_legacy_rows_with_the_same_isbn(tmp_path: Path) -> None:
    path, user_id, first_book_id = _database(tmp_path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE books SET isbn_13 = '9789026175220' WHERE id = ?",
            (first_book_id,),
        )
        duplicate_id = int(
            conn.execute(
                """
                INSERT INTO books (
                    metadata_provider, provider_book_id, title, author, isbn_13, metadata_json
                ) VALUES ('other', 'duplicate-edition', 'The Dune duplicate',
                          'Frank Herbert', '9789026175220', '{}')
                """
            ).lastrowid
        )
        conn.execute(
            "INSERT INTO user_library(user_id, book_id) VALUES (?, ?)",
            (user_id, duplicate_id),
        )
        conn.execute(
            """
            INSERT INTO book_files (
                book_id, storage_path, file_format, size_bytes, sha256, import_status
            ) VALUES (?, ?, 'pdf', 2, ?, 'imported')
            """,
            (duplicate_id, str(tmp_path / "duplicate.pdf"), "b" * 64),
        )

    service = CatalogMonitorService(str(path))
    catalog = service.catalog_books(query=None, author_id=None, series_id=None, offset=0, limit=50)
    recent = service.recent(offset=0, limit=50)

    assert catalog["total"] == 1
    assert [item["id"] for item in catalog["items"]] == [first_book_id]
    assert recent["total"] == 1


def test_provider_author_order_is_materialized_in_catalog_relations(tmp_path: Path) -> None:
    path, _user_id, _book_id = _database(tmp_path)
    created = LibraryService(str(path)).upsert_book_from_metadata(
        metadata_provider="test",
        provider_book_id="multi-author",
        title="Shared Work",
        author="First Writer",
        subtitle=None,
        publish_year=2026,
        isbn_13=None,
        cover_url=None,
        series_name="Shared Series",
        series_position=2.0,
        language="en",
        metadata_json={"authors": ["First Writer", "Second Writer"]},
    )
    with sqlite3.connect(path) as conn:
        authors = conn.execute(
            """
            SELECT ca.name
            FROM book_catalog_authors bca
            JOIN catalog_authors ca ON ca.id = bca.author_id
            WHERE bca.book_id = ?
            ORDER BY bca.position
            """,
            (created["id"],),
        ).fetchall()
    assert authors == [("First Writer",), ("Second Writer",)]


def test_monitor_is_owned_and_progress_is_monotone(tmp_path: Path) -> None:
    path, user_id, book_id = _database(tmp_path)
    service = CatalogMonitorService(str(path))
    monitor = service.create_monitor(
        user_id=user_id,
        payload={
            "type": "author",
            "provider": "openlibrary",
            "provider_id": "/authors/OL123A",
            "query": "Frank Herbert",
            "search_profile": {
                "language": "en",
                "limit": 25,
                "request_process_profile": {"formats": ["epub"]},
            },
        },
        is_admin=False,
        library_capability="download-capable",
    )
    assert monitor["provider_id"] == "/authors/OL123A"
    assert monitor["search_profile"]["limit"] == 25
    assert service.list_monitors(user_id=user_id, offset=0, limit=10)["total"] == 1
    updated_monitor = service.update_monitor(
        user_id=user_id,
        monitor_id=monitor["id"],
        payload={"scan_interval_seconds": 7200, "search_profile": {"limit": 10}},
        is_admin=False,
        library_capability="download-capable",
    )
    assert updated_monitor is not None
    assert updated_monitor["scan_interval_seconds"] == 7200
    assert updated_monitor["search_profile"] == {"limit": 10}
    assert service.schedule_scan(user_id=user_id, monitor_id=monitor["id"])
    assert (
        service.set_progress(user_id=user_id, book_id=book_id, progress=37, source="web")["active"]
        == 1
    )
    try:
        service.set_progress(user_id=user_id, book_id=book_id, progress=2, source="web")
    except ValueError as exc:
        assert "decrease" in str(exc)
    else:
        raise AssertionError("a non-reset decrease must be rejected")
    completed = service.set_progress(user_id=user_id, book_id=book_id, progress=100, source="web")
    assert completed["active"] == 0
    assert service.list_active_progress(user_id=user_id, offset=0, limit=10)["total"] == 0


def test_request_only_user_cannot_escalate_monitor_action(tmp_path: Path) -> None:
    path, user_id, _book_id = _database(tmp_path)
    service = CatalogMonitorService(str(path))
    monitor = service.create_monitor(
        user_id=user_id,
        payload={"type": "author", "provider": "openlibrary", "query": "Frank Herbert"},
        is_admin=False,
        library_capability="request-only",
    )
    try:
        service.update_monitor(
            user_id=user_id,
            monitor_id=monitor["id"],
            payload={"action": "auto_acquire"},
            is_admin=False,
            library_capability="request-only",
        )
    except PermissionError:
        pass
    else:
        raise AssertionError("request-only users must not enable auto request_process")


def test_monitor_owner_can_ignore_and_restore_discovery(tmp_path: Path) -> None:
    path, user_id, _book_id = _database(tmp_path)
    service = CatalogMonitorService(str(path))
    monitor = service.create_monitor(
        user_id=user_id,
        payload={"type": "author", "provider": "openlibrary", "query": "Frank Herbert"},
        is_admin=False,
        library_capability="request-only",
    )
    with sqlite3.connect(path) as conn:
        discovery_id = conn.execute(
            """INSERT INTO monitor_discoveries(monitor_id, provider, provider_book_id)
               VALUES (?, 'openlibrary', 'OL123')""",
            (monitor["id"],),
        ).lastrowid
    assert discovery_id is not None

    ignored = service.set_discovery_state(
        user_id=user_id, monitor_id=monitor["id"], discovery_id=discovery_id, state="ignored"
    )
    restored = service.set_discovery_state(
        user_id=user_id, monitor_id=monitor["id"], discovery_id=discovery_id, state="discovered"
    )

    assert ignored is not None and ignored["state"] == "ignored"
    assert restored is not None and restored["state"] == "discovered"


def test_v1_progress_is_user_scoped(tmp_path: Path) -> None:
    path, user_id, book_id = _database(tmp_path)
    app = Flask(__name__)
    app.config["TESTING"] = True
    register_v1_api(app, database_path=path, resolve_actor=lambda: V1Actor(user_id))
    client = app.test_client()

    updated = client.patch(f"/api/v1/users/me/reading-progress/{book_id}", json={"progress": 42})
    non_boolean_reset = client.patch(
        f"/api/v1/users/me/reading-progress/{book_id}",
        json={"progress": 10, "reset": "false"},
    )
    active = client.get("/api/v1/users/me/reading-progress?active=true")
    recent = client.get("/api/v1/catalog/recent")

    assert updated.status_code == 200
    assert updated.json["progress"]["progress"] == 42
    assert non_boolean_reset.status_code == 400
    assert non_boolean_reset.json["error"]["code"] == "invalid_progress"
    assert active.status_code == 200
    assert active.json["total"] == 1
    assert active.json["items"][0]["book_id"] == book_id
    assert active.json["items"][0]["progress"] == 42.0
    assert active.json["items"][0]["active"] == 1
    assert active.json["items"][0]["title"] == "The Dune"
    assert recent.status_code == 200
    assert recent.json["total"] == 1


def test_reader_content_and_file_locator_progress_are_entitlement_scoped(tmp_path: Path) -> None:
    path, user_id, book_id = _database(tmp_path)
    reader_path = tmp_path / "reader.epub"
    reader_path.write_bytes(b"0123456789")
    with sqlite3.connect(path) as conn:
        file_id = int(
            conn.execute("SELECT id FROM book_files WHERE book_id = ?", (book_id,)).fetchone()[0]
        )
        other_user_id = int(
            conn.execute("SELECT id FROM users WHERE username = 'other'").fetchone()[0]
        )

    app = Flask(__name__)
    app.config["TESTING"] = True
    register_v1_api(
        app,
        database_path=path,
        resolve_actor=lambda: V1Actor(user_id),
        resolve_file_path=Path,
    )
    client = app.test_client()

    detail = client.get(f"/api/v1/library/books/{book_id}")
    assert detail.status_code == 200
    assert detail.json["files"] == [
        {
            "id": file_id,
            "file_format": "epub",
            "size_bytes": 1,
            "mime_type": None,
            "imported_at": detail.json["files"][0]["imported_at"],
            "granted_at": detail.json["files"][0]["granted_at"],
            "browser_reader": "reflowable",
            "content_url": f"/api/v1/library/books/{book_id}/files/{file_id}/content",
            "download_url": f"/api/v1/library/books/{book_id}/files/{file_id}/download",
        }
    ]

    content = client.get(
        f"/api/v1/library/books/{book_id}/files/{file_id}/content",
        headers={"Range": "bytes=2-5"},
    )
    assert content.status_code == 206
    assert content.data == b"2345"
    assert content.headers["Content-Range"] == "bytes 2-5/10"
    assert content.headers["Accept-Ranges"] == "bytes"
    assert content.headers["Content-Type"].startswith("application/epub+zip")
    assert content.headers["Content-Disposition"].startswith("inline;")

    head = client.head(f"/api/v1/library/books/{book_id}/files/{file_id}/content")
    assert head.status_code == 200
    assert head.data == b""
    assert head.headers["Accept-Ranges"] == "bytes"

    download = client.get(f"/api/v1/library/books/{book_id}/files/{file_id}/download")
    assert download.status_code == 200
    assert download.data == b"0123456789"
    assert download.headers["Content-Disposition"].startswith("attachment;")

    saved = client.patch(
        f"/api/v1/users/me/reading-progress/{book_id}",
        json={
            "progression": 0.42,
            "file_id": file_id,
            "locator": {"value": "epubcfi(/6/4)", "type": "epubcfi"},
            "client_updated_at": "2026-07-28T12:00:00+02:00",
        },
    )
    assert saved.status_code == 200
    assert saved.json["progress"]["progress"] == 42
    assert saved.json["progress"]["file_id"] == file_id
    assert saved.json["progress"]["locator"] == {
        "value": "epubcfi(/6/4)",
        "type": "epubcfi",
    }

    stale = client.patch(
        f"/api/v1/users/me/reading-progress/{book_id}",
        json={
            "progression": 0.1,
            "reset": True,
            "file_id": file_id,
            "locator": {"value": "epubcfi(/6/2)", "type": "epubcfi"},
            "client_updated_at": "2026-07-28T11:59:59+02:00",
        },
    )
    assert stale.status_code == 200
    assert stale.json["progress"]["progress"] == 42
    assert stale.json["progress"]["locator"]["value"] == "epubcfi(/6/4)"

    moved_back = client.patch(
        f"/api/v1/users/me/reading-progress/{book_id}",
        json={
            "progression": 0.2,
            "file_id": file_id,
            "locator": {"value": "epubcfi(/6/3)", "type": "epubcfi"},
            "client_updated_at": "2026-07-28T12:01:00+02:00",
        },
    )
    assert moved_back.status_code == 200
    assert moved_back.json["progress"]["progress"] == 20
    assert moved_back.json["progress"]["locator"]["value"] == "epubcfi(/6/3)"

    other_app = Flask(__name__)
    other_app.config["TESTING"] = True
    register_v1_api(
        other_app,
        database_path=path,
        resolve_actor=lambda: V1Actor(other_user_id),
        resolve_file_path=Path,
    )
    denied = other_app.test_client().get(f"/api/v1/library/books/{book_id}/files/{file_id}/content")
    assert denied.status_code == 404


def test_web_download_audit_counts_one_transfer_with_web_session(tmp_path: Path) -> None:
    db_path, user_id, book_id = _database(tmp_path)
    (tmp_path / "reader.epub").write_bytes(b"0123456789")
    db = UserDB(str(db_path))
    with sqlite3.connect(db_path) as conn:
        file_id = conn.execute(
            "SELECT id FROM book_files WHERE book_id = ?", (book_id,)
        ).fetchone()[0]
    session_key = db.create_web_session(
        user_id=user_id,
        auth_source="builtin",
        source_ip="192.0.2.3",
        user_agent=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    web_session_id = db.get_admin_user_audit(user_id)["authentication"]["sessions"][0]["id"]

    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="test-download-audit")
    register_v1_api(
        app,
        database_path=db_path,
        resolve_actor=lambda: V1Actor(user_id),
        resolve_file_path=Path,
        user_db=db,
    )
    client = app.test_client()
    with client.session_transaction() as browser_session:
        browser_session["audit_session_key"] = session_key

    url = f"/api/v1/library/books/{book_id}/files/{file_id}/download"
    assert client.head(url).status_code == 200
    assert client.get(url.replace("/download", "/content")).status_code == 200
    assert client.get(f"{url}0").status_code == 404
    assert db.get_admin_user_audit(user_id)["downloads"]["recent_downloads"] == []

    user_agent = "Mozilla/5.0 Gecko/20100101 Firefox/154.0"
    first_part = client.get(
        url,
        headers={"User-Agent": user_agent, "Range": "bytes=0-4", "X-Forwarded-For": "192.0.2.99"},
        environ_overrides={"REMOTE_ADDR": "198.51.100.5"},
    )
    assert first_part.status_code == 206
    assert first_part.data == b"01234"
    remainder = client.get(url, headers={"Range": "bytes=5-"})
    assert remainder.status_code == 206
    assert remainder.data == b"56789"
    assert client.get(url, headers={"If-None-Match": first_part.headers["ETag"]}).status_code == 304

    downloads = db.get_admin_user_audit(user_id)["downloads"]
    assert downloads["download_count"] == 1
    (event,) = downloads["recent_downloads"]
    assert event["channel"] == "web"
    assert event["source_ip"] == "198.51.100.5"
    assert event["web_session_id"] == web_session_id
    assert event["kobo_registration_id"] is None
    assert event["user_agent"] == user_agent


def test_personal_library_search_filters_sort_and_total_are_server_side(tmp_path: Path) -> None:
    path, user_id, book_id = _database(tmp_path)
    app = Flask(__name__)
    app.config["TESTING"] = True
    register_v1_api(app, database_path=path, resolve_actor=lambda: V1Actor(user_id))
    client = app.test_client()

    result = client.get(
        "/api/v1/library/books?q=desert&file_state=with-files&format=epub&sort=title&limit=1"
    )
    invalid = client.get("/api/v1/library/books?sort=unknown")

    assert result.status_code == 200
    assert result.json["total"] == 1
    assert result.json["items"][0]["id"] == book_id
    assert result.json["offset"] == 0
    assert result.json["limit"] == 1
    assert invalid.status_code == 400
    assert invalid.json["error"]["code"] == "invalid_library_query"


def test_precise_progress_history_is_bounded_and_replays_are_idempotent(tmp_path: Path) -> None:
    path, user_id, book_id = _database(tmp_path)
    with sqlite3.connect(path) as conn:
        file_id = conn.execute("SELECT id FROM book_files WHERE book_id=?", (book_id,)).fetchone()[
            0
        ]
    app = Flask(__name__)
    register_v1_api(app, database_path=path, resolve_actor=lambda: V1Actor(user_id))
    client = app.test_client()
    url = f"/api/v1/users/me/reading-progress/{book_id}"
    for i in range(1, 8):
        payload = {
            "file_id": file_id,
            "reader_account": f"user:{user_id}",
            "locator": {"value": f"page:{i}"},
            "progression": i / 10,
            "client_updated_at": f"2026-01-0{i}T00:00:00Z",
        }
        assert client.patch(url, json=payload).status_code == 200
        assert client.patch(url, json=payload).json["progress"]["revision"] == i
    assert client.patch(url, json={**payload, "reader_account": "user:9999"}).status_code == 409
    positions = client.get(url).json["progress"]["previous_positions"]
    assert [item["locator"] for item in positions] == [f"page:{i}" for i in range(6, 1, -1)]
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE user_reading_progress SET reader_updated_at='2099-01-01T00:00:00Z'")
    repaired = client.patch(
        url, json={**payload, "progression": 0.43, "client_updated_at": "2026-01-08T00:00:00Z"}
    )
    assert repaired.json["progress"]["progress"] == 43
    future = client.patch(url, json={**payload, "client_updated_at": "2099-01-01T00:00:00Z"})
    assert datetime.fromisoformat(future.json["progress"]["reader_updated_at"]) <= datetime.now(UTC)
    assert client.delete(url).status_code == 200
    assert client.get(url).json["progress"]["previous_positions"] == []
