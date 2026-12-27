from __future__ import annotations

import json
import sqlite3

import pytest

from bookflow.core import request_runtime
from bookflow.core.release_candidates import (
    ReleaseCandidate,
    ReleaseProfile,
    candidate_fingerprint,
    evaluate_candidate,
    source_reference_fingerprint,
)
from bookflow.core.request_runtime import RequestRuntime, encode_source_reference
from bookflow.core.search_service import SearchService
from bookflow.release_sources import BrowseRecord, direct_download

from .test_search_service import _seed_request_process


def _record(file_id: str, *, size: str | None = "1 MB", mirror: str = "") -> BrowseRecord:
    return BrowseRecord(
        id=file_id,
        title="Dune",
        author="Frank Herbert",
        source="direct_download",
        format="epub",
        language="nl",
        size=size,
        download_urls=[f"https://{mirror}.test/book?token=secret"] if mirror else [],
    )


def _reference(file_id: str) -> str:
    return encode_source_reference("direct_download", file_id)


@pytest.fixture
def direct_search(tmp_path, monkeypatch):
    db_path = tmp_path / "users.db"
    process_id = _seed_request_process(db_path)
    library = tmp_path / "library"
    library.mkdir()
    runtime = RequestRuntime(
        str(db_path), queue_release=lambda *_args, **_kwargs: (True, None), library_root=library
    )
    monkeypatch.setattr(
        request_runtime,
        "list_available_sources",
        lambda: [
            {"name": "direct_download", "enabled": True, "supported_content_types": ["ebook"]}
        ],
    )
    monkeypatch.setattr(
        request_runtime, "get_source", lambda _name: direct_download.DirectDownloadSource()
    )
    monkeypatch.setattr(direct_download, "_ensure_direct_download_available", lambda: None)
    monkeypatch.setattr(direct_download.network, "get_aa_base_url", lambda: "https://example.test")
    with sqlite3.connect(db_path) as db:
        db.execute(
            "UPDATE books SET isbn_13='978-90-261-7522-0', language='nl', author='Frank Herbert'"
        )
        db.commit()
        yield runtime, db, process_id


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1 MB", 1024**2),
        ("1,5\u00a0MiB", 1572864),
        ("10.5 kb", 10752),
        (" 2GiB ", 2 * 1024**3),
        ("320 bytes", 320),
        ("300", 300),
        ("-1 MB", None),
        ("0 MB", None),
        ("NaN", None),
        ("99999999999 TB", None),
        ("Unknown", None),
        (None, None),
    ],
)
def test_direct_size_parses_display_units_or_remains_unknown(monkeypatch, text, expected):
    monkeypatch.setattr(direct_download.network, "get_aa_base_url", lambda: "https://example.test")
    release = direct_download._browse_record_to_release(_record("abc", size=text))
    assert release.size_bytes == expected
    assert release.size == text


def test_three_same_title_releases_and_changed_mirrors_survive_wrong_file_block(
    direct_search, monkeypatch
):
    runtime, db, pid = direct_search
    results = [_record("bad"), _record("first"), _record("second")]
    monkeypatch.setattr(direct_download, "search_books", lambda *_args: results)
    assert runtime.search_request(pid)["accepted_count"] == 3
    bad_identity = source_reference_fingerprint(_reference("bad"))
    db.execute(
        """INSERT INTO blocked_releases (fingerprint, scope, request_process_id, reason)
           VALUES (?, 'request_process', ?, 'incorrect_library_file')""",
        (bad_identity, pid),
    )
    db.commit()

    results[:] = [
        _record("bad", mirror="one"),
        _record("first", mirror="one", size="2 MB"),
        _record("first", mirror="two", size="2 MB"),
        _record("second", mirror="two"),
    ]
    for _ in range(2):
        result = runtime.search_request(pid)
        assert result["candidate_count"] == 3
        assert result["accepted_count"] == 2
        rows = db.execute(
            "SELECT payload_reference, fingerprint, accepted, size_bytes FROM release_candidates"
        ).fetchall()
        assert len(rows) == 3
        assert set(rows) == {
            (_reference(file_id), source_reference_fingerprint(_reference(file_id)), accepted, size)
            for file_id, accepted, size in [
                ("bad", 0, 1024**2),
                ("first", 1, 2 * 1024**2),
                ("second", 1, 1024**2),
            ]
        }
        results.reverse()


@pytest.mark.parametrize("old_attempt", [False, True])
def test_only_old_matching_file_is_blocked_after_upgrade(direct_search, monkeypatch, old_attempt):
    runtime, db, pid = direct_search
    results = [_record("bad")]
    monkeypatch.setattr(direct_download, "search_books", lambda *_args: results)
    assert runtime.search_request(pid)["accepted_count"] == 1
    old_key = "direct_download:release:dune:0"
    db.execute("UPDATE release_candidates SET fingerprint=?, size_bytes=NULL", (old_key,))
    original_id = db.execute("SELECT id FROM release_candidates").fetchone()[0]
    if old_attempt:
        db.execute(
            """INSERT INTO request_attempts
                   (request_process_id,candidate_id,client_type,external_job_id,status,attempt_number)
               VALUES (?,?,'legacy_queue','direct_download:bad','failed',1)""",
            (pid, original_id),
        )
        # A later 1.6.4 result with the same title overwrote the file reference.
        db.execute("UPDATE release_candidates SET payload_reference=?", (_reference("valid"),))
    db.execute(
        """INSERT INTO blocked_releases (fingerprint, scope, request_process_id, reason)
           VALUES (?, 'request_process', ?, 'admin_block')""",
        (old_key, pid),
    )
    db.commit()
    results.extend([_record("valid"), _record("also-valid")])

    for _ in range(2):
        assert runtime.search_request(pid)["accepted_count"] == 2
        assert db.execute("SELECT COUNT(*) FROM release_candidates").fetchone() == (3,)
        assert db.execute(
            """SELECT c.id, c.accepted FROM release_candidates c
               JOIN blocked_releases b ON b.fingerprint=c.fingerprint WHERE c.payload_reference=?""",
            (_reference("bad"),),
        ).fetchall() == [(original_id, 0)]


def test_two_old_mirrors_do_not_offer_an_extra_download(direct_search, monkeypatch):
    runtime, db, pid = direct_search
    results = [_record("same"), _record("other")]
    monkeypatch.setattr(direct_download, "search_books", lambda *_args: results)
    assert runtime.search_request(pid)["accepted_count"] == 2
    db.execute(
        """UPDATE release_candidates SET fingerprint='direct_download:url-sha256:' || id,
            payload_reference=?""",
        (_reference("same"),),
    )
    db.commit()
    results.pop()
    for _ in range(2):
        assert runtime.search_request(pid)["accepted_count"] == 1
        assert db.execute("SELECT COUNT(*), SUM(accepted) FROM release_candidates").fetchone() == (
            2,
            1,
        )


def test_unlinked_legacy_blocks_are_still_respected():
    legacy = ReleaseCandidate(
        source="direct_download", title="Dune", download_url="https://example.test/book"
    )
    candidate = ReleaseCandidate(
        source="direct_download",
        title="Dune",
        download_url=legacy.download_url,
        size_bytes=1024**2,
        format="epub",
        protocol="direct",
        metadata={"payload_reference": _reference("bad")},
    )
    for block in ("direct_download:release:dune:0", candidate_fingerprint(legacy)):
        result = evaluate_candidate(
            candidate, ReleaseProfile(title="Dune"), blocked_fingerprints=frozenset({block})
        )
        assert result.reject_reasons == ("blocked_release",)


@pytest.mark.parametrize("reason", ["size_limit_exceeded", "blocked_release"])
def test_unusable_isbn_result_expands_to_title_and_author(direct_search, monkeypatch, reason):
    runtime, db, pid = direct_search
    calls = []

    def search(query, filters):
        calls.append((query, filters.isbn))
        if filters.isbn:
            return [_record("first", size="12 MB")]
        return [_record("second")]

    monkeypatch.setattr(direct_download, "search_books", search)
    if reason == "blocked_release":
        db.execute(
            """INSERT INTO blocked_releases (fingerprint, scope, request_process_id, reason)
               VALUES (?, 'request_process', ?, 'incorrect_library_file')""",
            (source_reference_fingerprint(_reference("first")), pid),
        )
    else:
        db.execute(
            """UPDATE request_processes SET profile_snapshot_json=
               json_set(profile_snapshot_json, '$.max_size_bytes', ?)""",
            (10 * 1024**2,),
        )
    db.commit()

    result = runtime.search_request(pid)
    assert result["accepted_count"] == 1
    assert calls[0] == ("9789026175220", ["9789026175220"])
    assert len(calls) == 2
    assert calls[1][0] == "Dune Frank Herbert"
    assert not calls[1][1]
    row = db.execute(
        """SELECT size_bytes, reject_reasons_json FROM release_candidates WHERE accepted=0"""
    ).fetchone()
    assert row[0] == 12 * 1024**2
    assert json.loads(row[1]) == [reason]


def test_catalog_isbn_must_pass_checksum_or_fall_back_to_attached_identifier(
    direct_search, monkeypatch
):
    runtime, db, pid = direct_search
    db.execute("UPDATE books SET isbn_13='9789026175221'")
    db.commit()
    calls = []

    def search(query, filters):
        calls.append((query, filters.isbn))
        return [_record("file")]

    monkeypatch.setattr(direct_download, "search_books", search)
    assert runtime.search_request(pid)["accepted_count"] == 1
    assert len(calls) == 1
    assert calls[0][0] == "Dune Frank Herbert"
    assert not calls[0][1]
    db.execute(
        """INSERT INTO book_identifiers (book_id, identifier_type, identifier, source)
           SELECT id, 'isbn10', '0306406152', 'test' FROM books"""
    )
    db.commit()
    assert runtime.search_request(pid)["accepted_count"] == 1
    assert calls[1:] == [("9780306406157", ["9780306406157"])]


def test_eligible_metadata_wins_when_the_same_file_is_listed_twice(tmp_path):
    db_path = tmp_path / "users.db"
    process_id = _seed_request_process(db_path)
    candidates = [
        ReleaseCandidate(
            source="direct_download",
            title="Dune",
            format="epub",
            protocol="direct",
            language=lang,
            metadata={"payload_reference": _reference("same")},
        )
        for lang in (None, "nl")
    ]
    service = SearchService(db_path)
    profile = ReleaseProfile(title="Dune", allowed_languages=("nl",))
    for _ in range(2):
        result = service.run_search(
            process_id, profile=profile, sources={"direct_download": lambda: candidates}
        )
        assert result["candidate_count"] == result["accepted_count"] == 1
        candidates.reverse()
