"""Cross-feature checks with a migrated database and disposable EPUBs."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from zipfile import ZipFile

import pytest
from flask import Flask

from bookflow.core.backup_service import BackupService
from bookflow.core.catalog_monitor_service import CatalogMonitorService
from bookflow.core.kobo_discover import KoboDiscoverService
from bookflow.core.monitor_runtime import MonitorRuntime
from bookflow.core.user_db import UserDB
from bookflow.core.v1_api import V1Actor, register_v1_api
from bookflow.core.web_push import WebPushService
from bookflow.core.web_push_events import enqueue_web_push
from bookflow.metadata_providers import BookMetadata


@pytest.fixture
def library(tmp_path):
    db = tmp_path / "users.db"
    users = UserDB(str(db))
    users.initialize()
    a = users.create_user("reader")["id"]
    b = users.create_user("other")["id"]
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO user_kobo_settings(user_id,enabled) VALUES(?,1)", (a,))
        conn.executemany(
            """INSERT INTO books(id,metadata_provider,provider_book_id,title,author,series_name,series_position,language)
            VALUES(?,'test',?,?,?,'Voyage',?,'nl')""",
            [
                (1, "a", "First", "Author", 2),
                (2, "b", "Second", "Author", 3),
                (3, "c", "Unrelated", "Other", 2.3),
                (4, "d", "Intermediate", "Author", 2.5),
            ],
        )
        for i in [1, 2, 4]:
            conn.execute("INSERT INTO user_library(user_id,book_id) VALUES(?,?)", (a, i))
        for i in [1, 2]:
            conn.execute(
                """INSERT INTO book_files(id,book_id,storage_path,file_format,size_bytes,sha256,import_status)
                VALUES(?,?,?,'epub',4,?,'imported')""",
                (i, i, str(tmp_path / f"{i}.epub"), str(i) * 64),
            )
            conn.execute("INSERT INTO user_file_entitlements(user_id,file_id) VALUES(?,?)", (a, i))
        conn.execute(
            "INSERT INTO user_reading_progress(user_id,book_id,progress,source,active) VALUES(?,1,100,'kobo',0)",
            (a,),
        )
    root = tmp_path / "books"
    (root / "inbox").mkdir(parents=True)

    def client(actor, admin=False):
        app = Flask(__name__)
        app.testing = True
        register_v1_api(
            app,
            database_path=db,
            library_root=root,
            resolve_actor=lambda: V1Actor(actor, is_admin=admin),
            resolve_file_path=lambda name: root / name,
        )
        return app.test_client()

    return db, root, a, b, client(a), client(b), client(a, True)


def test_confirm_exact_preview_and_private_versioned_filters(library):
    db, _, a, _, client, other, _admin = library
    url = "/api/v1/library/shelves"
    data = {
        "name": "Unread",
        "filters": {"q": "Voy", "reading": "unread", "format": "epub"},
        "kobo": True,
    }
    result = client.post(url, json=data).json
    assert result["preview"]["add"] == [{"id": 2, "title": "Second"}]
    assert not result["saved"] and not client.get(url).json["items"]
    with sqlite3.connect(db) as conn:
        assert not conn.execute("SELECT 1 FROM user_kobo_books").fetchone()
        conn.execute("UPDATE user_reading_progress SET progress=0 WHERE user_id=?", (a,))
    stale = client.post(url, json={**data, "confirm": result["preview"]}).json
    assert not stale["saved"] and len(stale["preview"]["add"]) == 2
    saved = client.post(url, json={**data, "confirm": stale["preview"]}).json
    assert saved["saved"]
    shelf = saved["items"][0]
    assert client.get("/api/v1/library/books", query_string=shelf["filters"]).json["total"] == 2
    assert other.get(url).json["items"] == []
    assert other.post(url, json={**shelf, "delete": True}).status_code == 409
    delete = {**shelf, "delete": True}
    preview = client.post(url, json=delete).json["preview"]
    assert len(preview["remove"]) == 2
    assert client.post(url, json={**delete, "confirm": preview}).json["saved"]
    assert client.get("/api/v1/library/books").json["total"] == 3
    assert client.post(url, json=delete).status_code == 409
    assert client.post(url, json={**data, "filters": {"reading": "bad"}}).status_code == 409


def test_series_next_fractional_ambiguous_gap_and_dismissal(library):
    db, _, a, _, client, other, _admin = library
    url = "/api/v1/library/next-in-series"
    assert not other.get(url).json["items"]

    def next_book():
        return client.get(url).json["items"][0]["book"]

    assert next_book()["id"] == 4 and not next_book()["available"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE books SET series_position=3 WHERE id=4")
    assert next_book() is None
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE books SET series_position=5 WHERE id=4")
    assert next_book()["file_id"] == 2
    discover = KoboDiscoverService(str(db))
    row = next(r for r in discover.featured_lists(user_id=a) if r.key == "next-series")
    assert discover.page(user_id=a, list_id=row.identifier, limit=1, offset=0).books[0]["id"] == 2
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE books SET series_position=4 WHERE id=2")
    assert next_book() is None
    assert client.delete(url + "/1").status_code == 200
    assert client.get(url).json["items"] == []
    with sqlite3.connect(db) as conn:
        assert not conn.execute("SELECT 1 FROM requests").fetchone()


def test_reader_reports_do_not_replace_shared_file(library):
    db, _, _, _, client, other, admin = library
    report = "/api/v1/library/books/1/files/1/report-incorrect"
    status = "/api/v1/admin/inspections"
    assert other.post(report, json={"reason": "kobo"}).status_code == 404
    assert client.get(status).status_code == 403
    assert client.post(report, json={"reason": "typo"}).status_code == 400
    for reason in ("kobo", "metadata", "open", "kobo"):
        assert not client.post(report, json={"reason": reason}).json["replacement"]
    assert set(admin.get(status).json["files"][0]["feedback"].split(",")) == {
        "metadata",
        "kobo",
        "open",
    }
    assert admin.post(status + "/1", json={"resolve": True}).json["resolved"]
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute("SELECT import_status FROM book_files WHERE id=1").fetchone()[0]
            == "imported"
        )
        assert not conn.execute("SELECT 1 FROM request_processes").fetchone()


def test_review_epub_separately_and_recheck_after_import(library):
    db, root, _, _, client, _, admin = library
    inbox = root / "inbox"
    (inbox / "a.epub").write_bytes(b"Bad file")
    original = inbox / "b.epub"
    with ZipFile(original, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml", '<container><rootfile full-path="main.opf"/></container>'
        )
        archive.writestr(
            "main.opf",
            '<package><metadata><title>Intermediate</title><language>nl</language></metadata><manifest><item id="a" href="start.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>',
        )
        archive.writestr("start.xhtml", "<html/>")
    url = "/api/v1/admin/inbox"
    assert client.get(url).status_code == 403
    bad, entry = admin.get(url).json["items"]
    assert bad["result"] == "invalid" and entry["result"] == "ok"
    assert entry["matches"][0]["id"] == 4 and entry["language"] == "nl"
    approve = "/api/v1/admin/catalog/books/4/files"
    assert (
        admin.post(approve, json={"name": "../b.epub", "digest": entry["digest"]}).status_code
        == 409
    )
    assert admin.post(approve, json={"name": "b.epub", "digest": "old"}).status_code == 409
    response = admin.post(approve, json={"name": "b.epub", "digest": entry["digest"]})
    assert response.status_code == 201, response.json["error"]["message"]
    file_id = response.json["file"]["id"]
    assert original.is_file() and admin.get(url).json["items"][1]["duplicate"] == 4
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT result FROM epub_inspections WHERE file_id=?", (file_id,)
        ).fetchone() == ("ok",)
        path = conn.execute(
            "SELECT storage_path FROM book_files WHERE id=?", (file_id,)
        ).fetchone()[0]
    (root / path).write_bytes(b"Changed")
    assert admin.post(f"/api/v1/admin/inspections/{file_id}").json["detail"] == "changed"


def test_push_retries_only_the_unsent_device(library, monkeypatch):
    db, _, owner, *_ = library
    seen = []

    class Transport:
        def send(self, subscription, payload):
            seen.append(subscription["endpoint"])
            with sqlite3.connect(db, timeout=0.1) as conn:
                conn.execute("BEGIN IMMEDIATE")
            return 503 if len(seen) == 2 else 201

    service = WebPushService(str(db), transport=Transport())
    for name in ("first", "second"):
        service.subscribe(
            user_id=owner,
            endpoint="https://push.example/" + name,
            p256dh="test",
            auth="test",
            device_label=name,
        )
    data = {"user_id": owner, "event_type": "book.available", "payload": {"title": "First"}}
    monkeypatch.setattr("bookflow.core.web_push_events.push_configured", lambda: False)
    enqueue_web_push(str(db), **data, event_key="x")
    with sqlite3.connect(db) as conn:
        assert not conn.execute(
            "SELECT 1 FROM background_jobs WHERE job_type='send_web_push'"
        ).fetchone()
    monkeypatch.setattr("bookflow.core.web_push_events.push_configured", lambda: True)
    enqueue_web_push(str(db), **data, event_key="x")
    with sqlite3.connect(db) as conn:
        first, second = [
            json.loads(row[0])
            for row in conn.execute(
                "SELECT payload_json FROM background_jobs WHERE job_type='send_web_push' ORDER BY id"
            )
        ]
    assert service.deliver(**first) == 1
    with pytest.raises(RuntimeError, match="503"):
        service.deliver(**second)
    assert service.deliver(**first) == 0 and service.deliver(**second) == 1
    assert [s.split("/")[-1] for s in seen] == ["first", "second", "second"]


def test_same_author_notifies_both_readers_after_release(library, monkeypatch):
    db, _, a, b, *_ = library
    notifications = []
    runtime = MonitorRuntime(str(db), notify=lambda owner, payload: notifications.append(owner))
    year = datetime.now(UTC).year

    class Provider:
        def is_available(self):
            return True

        def search(self, options):
            return [
                BookMetadata(
                    provider="openlibrary",
                    provider_id="new-book",
                    title="Coming",
                    authors=["Writer"],
                    publish_year=year,
                )
            ]

    monkeypatch.setattr("bookflow.core.monitor_runtime.get_provider", lambda *a, **k: Provider())
    service = CatalogMonitorService(str(db))
    ids = [
        service.create_monitor(
            user_id=u,
            payload={
                "provider": "openlibrary",
                "type": "author",
                "query": "Writer",
                "action": "notify",
            },
            is_admin=False,
            library_capability="request-only",
        )["id"]
        for u in (a, b)
    ]
    year += 1
    for i in ids:
        runtime.process({"monitor_id": i})
    assert not notifications
    year -= 1
    for i in ids * 2:
        runtime.process({"monitor_id": i})
    assert notifications == [a, b]


def test_removed_backup_does_not_count_as_recovery_point(library):
    db, root, *_ = library
    backups = BackupService(database_path=db, config_dir=db.parent, backup_dir=root / "backups")
    info = backups.create()
    backups.verify(info.id)
    assert backups.storage_overview()["verified_at"]
    backups.download_path(info.id).unlink()
    overview = backups.storage_overview()
    assert overview["present"] == 0 and overview["missing"] == 1 and not overview["verified_at"]
    assert backups.daily_backup_due(datetime.now(UTC).replace(hour=23))
