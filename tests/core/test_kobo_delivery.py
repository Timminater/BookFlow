"""Kobo regression tests spanning the account, device and patcher HTTP contracts."""

import sqlite3
from urllib.parse import urlsplit

import pytest
from flask import Flask

from bookflow.core.catalog_monitor_service import CatalogMonitorService
from bookflow.core.kepub_converter import KepubConversionError
from bookflow.core.kobo_pairing import KoboPairingService, PairingError
from bookflow.core.kobo_pairing_routes import register_kobo_pairing_routes
from bookflow.core.kobo_protocol import book_uuid
from bookflow.core.kobo_services import KoboAuthenticationError
from bookflow.core.kobo_settings_routes import register_kobo_settings_routes
from bookflow.core.v1_api import V1Actor

from .test_auth_api import main_module as main_module
from .test_kobo_device_protocol import _reader
from .test_kobo_positions import write_epub
from .test_kobo_services import kobo_fixture as kobo_fixture


def _next(response):
    return {"X-Kobo-Synctoken": response.headers["X-Kobo-Synctoken"]}


def _account(fixture, owner="user"):
    app = Flask(__name__)
    register_kobo_settings_routes(
        app,
        db_path=str(fixture["db_path"]),
        resolve_actor=lambda: V1Actor(fixture[owner]["id"]),
        token_service=fixture["tokens"],
        sync_service=fixture["sync"],
    )
    return app.test_client()


def test_delivery_is_specific_to_user_device_and_selection(kobo_fixture):
    f = kobo_fixture
    me = _account(f)
    other = _account(f, "other_user")
    endpoint = "/api/v1/users/me/kobo-delivery"
    retry = f"/api/v1/users/me/kobo-books/{f['book_id']}/retry"
    assert not me.get(endpoint).json["paired"]

    unavailable = True

    def export(_, row):
        if unavailable:
            raise KepubConversionError("conversion failed")
        return row

    client, base = _reader(f, file_exporter=export)

    def state():
        return me.get(endpoint).json["books"][0]

    assert state()["status"] == "selected"
    assert other.get(endpoint).json["books"] == []
    assert other.post(retry).status_code == 404
    first = client.get(base + "/v1/library/sync")
    assert first.json == []
    assert (state()["status"], state()["reason"]) == ("skipped", "invalid_epub")
    assert me.post(retry).status_code == 202
    assert me.post(retry).status_code == 429
    assert state()["status"] == "selected"
    unavailable = False
    offered = client.get(base + "/v1/library/sync", headers=_next(first))
    assert state()["status"] == "offered"
    url = offered.json[0]["ChangedEntitlement"]["BookMetadata"]["DownloadUrls"][0]["Url"]
    assert client.head(urlsplit(url).path).status_code == 200
    assert state()["status"] == "offered"
    assert client.get(urlsplit(url).path).data
    assert state()["status"] == "requested"
    assert client.get(base + "/v1/library/sync", headers=_next(first)).json == offered.json
    assert state()["status"] == "requested"
    f["tokens"].issue_token(user_id=f["user"]["id"], device_label="Replacement")
    assert state()["status"] == "selected"
    assert me.get(endpoint).json["device_label"] == "Replacement"


@pytest.mark.parametrize("fill", [0, 98, 99])
def test_replacement_and_progress_survive_page_boundaries(kobo_fixture, fill):
    f = kobo_fixture
    client, base = _reader(f)
    owner, book = f["user"]["id"], f["book_id"]
    sync = f["sync"]
    url = base + "/v1/library/sync"
    first = client.get(url)
    write_epub(f["storage_root"] / "other.epub", "<p>New edition.</p>")
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("INSERT INTO user_library(user_id,book_id) VALUES(?,?)", (owner, book))
        replacement = conn.execute(
            """INSERT INTO book_files(book_id,storage_path,file_format,size_bytes,sha256,import_status)
               VALUES(?,?,'epub',32,?,'imported')""",
            (book, str(f["storage_root"] / "other.epub"), "b" * 64),
        ).lastrowid
        conn.execute(
            "INSERT INTO user_file_entitlements(user_id,file_id) VALUES(?,?)", (owner, replacement)
        )
        conn.executemany(
            """INSERT INTO user_kobo_progress_changes(user_id,revision,book_id,progress,active,source,created_at)
               VALUES(?,?,?,10,1,'web',CURRENT_TIMESTAMP)""",
            [(owner, idx + 2, book) for idx in range(fill)],
        )
        conn.execute(
            "UPDATE user_kobo_settings SET current_revision=current_revision+? WHERE user_id=?",
            (fill, owner),
        )
    sync.set_book(user_id=owner, book_id=book, file_id=replacement)
    CatalogMonitorService(str(f["db_path"])).set_progress(
        user_id=owner,
        book_id=book,
        progress=51,
        file_id=replacement,
        source="web",
        locator={"value": "epubcfi(/6/2!/4/2/1:1)", "progression": 0.51},
        client_updated_at="2025-01-02T00:00:00Z",
    )
    changed = client.get(url, headers=_next(first))
    payload = changed.json[0]["ChangedEntitlement"]
    assert payload["BookMetadata"]["DownloadUrls"][0]["Url"].endswith(
        f"/files/{replacement}/download"
    )
    assert payload["ReadingState"]["CurrentBookmark"]["ProgressPercent"] == 51
    assert client.get(url, headers=_next(first)).json == changed.json
    if fill == 99:
        assert changed.headers["X-Kobo-Sync"] == "continue"
        changed = client.get(url, headers=_next(changed))
        assert changed.json[0]["ChangedReadingState"]
    assert client.get(url, headers=_next(changed)).json == []
    sync.delete_book(user_id=owner, book_id=book)
    sync.set_book(user_id=owner, book_id=book, file_id=f["file_id"])
    restored = client.get(url, headers=_next(changed)).json[0]["ChangedEntitlement"]
    assert not restored["BookEntitlement"]["IsRemoved"]
    assert restored["ReadingState"]["CurrentBookmark"]["ProgressPercent"] == 0
    sync.delete_book(user_id=owner, book_id=book)
    assert client.get(url, headers=_next(changed)).json[0]["ChangedEntitlement"]["BookEntitlement"][
        "IsRemoved"
    ]


def test_retry_keeps_shelf_selection_until_last_shelf_removed(kobo_fixture):
    f = kobo_fixture
    owner, book = f["user"]["id"], f["book_id"]
    reader, base = _reader(f)
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("INSERT INTO user_library(user_id,book_id) VALUES(?,?)", (owner, book))
        conn.executemany(
            "INSERT INTO smart_shelves(user_id,name,filters,kobo) VALUES(?,?,'{}',1)",
            [(owner, "One"), (owner, "Two")],
        )
    url = base + "/v1/library/sync"
    first = reader.get(url)
    assert len(first.json) == 3
    f["sync"].delete_book(user_id=owner, book_id=book)
    f["sync"].retry_book(user_id=owner, book_id=book)
    with sqlite3.connect(f["db_path"]) as conn:
        assert conn.execute("SELECT source FROM user_kobo_books").fetchone() == ("smart_shelf",)
        conn.execute("DELETE FROM smart_shelves WHERE name='One'")
    second = reader.get(url, headers=_next(first))
    assert not second.json[0]["ChangedEntitlement"]["BookEntitlement"]["IsRemoved"]
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("DELETE FROM smart_shelves")
    third = reader.get(url, headers=_next(second))
    assert third.json[0]["ChangedEntitlement"]["BookEntitlement"]["IsRemoved"]
    assert third.json[1]["DeletedTag"]
    assert reader.get(url, headers=_next(third)).json == []


def test_collection_changes_keep_manual_books_and_are_private(kobo_fixture):
    f = kobo_fixture
    client, base = _reader(f)
    owner, book = f["user"]["id"], f["book_id"]
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("INSERT INTO user_library(user_id,book_id) VALUES(?,?)", (owner, book))
        conn.execute(
            "INSERT INTO smart_shelves(user_id,name,filters,kobo) VALUES(?,'One','{}',1)", (owner,)
        )
    url = base + "/v1/library/sync"
    first = client.get(url)
    assert first.json[0]["NewEntitlement"]
    tag = first.json[1]["NewTag"]["Tag"]
    assert tag["Name"] == "One"
    assert tag["Items"] == [{"Type": "ProductRevisionTagItem", "RevisionId": book_uuid(book)}]
    assert client.get(base + "/v1/library/tags").json == [tag]
    other = f["tokens"].issue_token(user_id=f["other_user"]["id"])
    assert client.get(f"/api/kobo/{other.token}/v1/library/tags").json == []
    assert client.get(url, headers=_next(first)).json == []
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("UPDATE smart_shelves SET name='Two'")
    second = client.get(url, headers=_next(first))
    renamed = second.json[0]["ChangedTag"]["Tag"]
    assert (renamed["Name"], renamed["Id"]) == ("Two", tag["Id"])
    assert client.get(url, headers=_next(first)).json == second.json
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("DELETE FROM smart_shelves")
    third = client.get(url, headers=_next(second))
    assert len(third.json) == 1 and third.json[0]["DeletedTag"]["Tag"]["Id"] == tag["Id"]
    assert client.get(url, headers=_next(third)).json == []
    assert f["sync"].get_book_metadata(user_id=owner, book_id=book)["file_id"] == f["file_id"]


def test_pending_usb_pairing_cannot_revoke_prior_or_confirmed_token(
    kobo_fixture, main_module, monkeypatch
):
    f = kobo_fixture
    owner, tokens = f["user"]["id"], f["tokens"]
    previous = tokens.issue_token(user_id=owner)
    pairing = KoboPairingService(str(f["db_path"]), secret=b"k" * 32, token_service=tokens)
    monkeypatch.setitem(main_module.app.config, "ENFORCE_MUTATION_ORIGIN", True)
    app = Flask(__name__)
    app.before_request(main_module.enforce_browser_mutation_origin)
    register_kobo_pairing_routes(
        app,
        resolve_actor=lambda: None,
        service=pairing,
        patcher_cache=f["storage_root"] / "patches",
    )
    client = app.test_client()

    def submit(action, data):
        return client.post(
            "/api/kobo/pair/" + action, json=data, base_url="https://library.example"
        )

    def reserve():
        code = pairing.create_code(user_id=owner, origin="https://library.example")
        session = submit("claim", {"code": code["code"]}).json["session"]
        details = {"pairing_session": session}
        assert submit("complete", details).status_code == 400
        pending = submit("reserve", details)
        assert pending.status_code == 200 and pending.json["pending"]
        return {"pairing_session": session, "api_endpoint": pending.json["api_endpoint"]}

    def auth(raw):
        return tokens.authenticate(token=raw, source_ip="127.0.0.1").token_id

    cancelled = reserve()
    assert pairing.revoke_session(session=cancelled["pairing_session"])
    assert submit("confirm", cancelled).status_code == 400
    details = reserve()
    stale = reserve()
    pending_token = details["api_endpoint"].rsplit("/", 1)[1]
    with pytest.raises(KoboAuthenticationError):
        auth(pending_token)
    assert (
        submit("confirm", {**details, "api_endpoint": details["api_endpoint"] + "x"}).status_code
        == 400
    )
    assert auth(previous.token) == previous.token_id
    assert submit("confirm", details).json["confirmed"]
    assert submit("confirm", details).json["confirmed"]
    assert not pairing.revoke_session(session=details["pairing_session"])
    assert submit("confirm", stale).status_code == 400
    with pytest.raises(KoboAuthenticationError):
        auth(previous.token)
    assert auth(pending_token) != previous.token_id
    with sqlite3.connect(f["db_path"]) as conn:
        assert (
            conn.execute("SELECT COUNT(*) FROM kobo_tokens WHERE revoked_at IS NULL").fetchone()[0]
            == 1
        )
        assert not conn.execute(
            "SELECT 1 FROM kobo_tokens WHERE token_hash=?", (pending_token,)
        ).fetchone()


def test_expired_reservation_keeps_active_pairing(kobo_fixture):
    f = kobo_fixture
    owner, tokens = f["user"]["id"], f["tokens"]
    old = tokens.issue_token(user_id=owner)
    service = KoboPairingService(str(f["db_path"]), secret=b"k" * 32, token_service=tokens)
    code = service.create_code(user_id=owner, origin="https://books.example")
    session = service.claim(code=code["code"]).session
    pending = service.complete(session=session, device_label="Clara", reserve=True)
    with sqlite3.connect(f["db_path"]) as conn:
        conn.execute("UPDATE kobo_pairing_codes SET session_expires_at='2024-01-01'")
    with pytest.raises(PairingError):
        service.confirm(session=session, endpoint=pending["api_endpoint"])
    assert tokens.authenticate(token=old.token, source_ip="127.0.0.1").token_id == old.token_id
