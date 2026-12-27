"""Verify the request scheduler against real persisted search runs."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from bookflow.core.release_candidates import ReleaseCandidate, ReleaseProfile
from bookflow.core.search_service import SearchService
from bookflow.core.v1_api import V1Actor

from .test_request_runtime import _runtime, _seed
from .test_v1_current_user_requests import _client


def _broken():
    raise ConnectionError("sensitive provider message")


def test_partial_empty_search_is_not_a_complete_outage_and_recovers(tmp_path):
    database = tmp_path / "users.db"
    process, _ = _seed(database)
    service = SearchService(database)
    profile = ReleaseProfile(title="Dune")
    result = service.run_search(
        process, profile=profile, sources={"broken": _broken, "empty": list}
    )
    assert result["status"] == "partial"
    assert result["errors"] == {"broken": "ConnectionError"}
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,error_code FROM request_processes").fetchone() == (
            "waiting_for_release",
            "partial_source_failure",
        )
    result = service.run_search(process, profile=profile, sources={"recovered": list})
    assert result["status"] == "completed"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,error_code FROM request_processes").fetchone() == (
            "waiting_for_release",
            None,
        )


def test_cancel_during_search_cannot_resurrect_request_or_create_candidates(tmp_path):
    database = tmp_path / "users.db"
    process, _ = _seed(database)

    def cancel():
        with sqlite3.connect(database) as db:
            db.execute("UPDATE request_processes SET status='cancelled' WHERE id=?", (process,))
        return [ReleaseCandidate(title="Dune", source="test", format="epub")]

    result = SearchService(database).run_search(
        process, profile=ReleaseProfile(title="Dune"), sources={"test": cancel}
    )
    assert result["accepted_count"] == 0 and result["status"] == "superseded"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status FROM request_processes").fetchone() == ("cancelled",)
        assert not db.execute("SELECT id FROM release_candidates").fetchall()
        assert db.execute("SELECT status FROM request_search_runs").fetchone() == ("failed",)


def test_reserved_run_without_sources_finishes_and_is_retried_on_schedule(tmp_path, monkeypatch):
    database = tmp_path / "users.db"
    process, readers = _seed(database)
    runtime = _runtime(database, tmp_path / "lib", [])
    now = datetime(2031, 1, 1, tzinfo=UTC)
    admin = _client(database, V1Actor(1, is_admin=True))
    result = admin.post(f"/api/v1/admin/request-processes/{process}/interactive-search")
    assert result.status_code == 202
    run = result.json["search_run"]
    monkeypatch.setattr("bookflow.core.request_runtime.list_available_sources", list)
    assert runtime._scheduler.run_once(now=now).completed_jobs == 1
    with sqlite3.connect(database) as db:
        row = db.execute(
            "SELECT status,source_count,errors_json,completed_at FROM request_search_runs WHERE id=?",
            (run["id"],),
        ).fetchone()
        assert row[:2] == ("failed", 0) and row[3]
        assert json.loads(row[2]) == {"configuration": "no_enabled_sources"}
        state = db.execute(
            "SELECT status,error_code,next_search_at FROM request_processes"
        ).fetchone()
        assert state[:2] == ("needs_attention", "no_enabled_sources")
        assert datetime.fromisoformat(state[2]) == now + timedelta(hours=6)
    admin_status = admin.get("/api/v1/admin/request-processes").json["items"][0]
    assert json.loads(admin_status["search_errors_json"]) == {"configuration": "no_enabled_sources"}
    reader_status = (
        _client(database, V1Actor(readers[0])).get("/api/v1/users/me/requests").json["items"][0]
    )
    assert reader_status["search_error"] == "no_enabled_sources"
    assert "search_errors_json" not in reader_status
    assert runtime._scheduler.run_once(now=now + timedelta(minutes=1)).completed_jobs == 0
    monkeypatch.setattr(
        "bookflow.core.request_runtime.list_available_sources",
        lambda: [{"name": "mock", "enabled": True, "supported_content_types": ["ebook"]}],
    )
    monkeypatch.setattr(runtime, "_source_callable", lambda *_args: _broken)
    assert runtime._scheduler.run_once(now=now + timedelta(hours=6)).completed_jobs == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,error_code FROM request_processes").fetchone() == (
            "needs_attention",
            "sources_unavailable",
        )
    monkeypatch.setattr(runtime, "_source_callable", lambda *_args: list)
    assert runtime._scheduler.run_once(now=now + timedelta(hours=12)).completed_jobs == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT status,error_code FROM request_processes").fetchone() == (
            "waiting_for_release",
            None,
        )
        assert not db.execute("SELECT id FROM request_attempts").fetchall()


def test_search_now_is_not_queued_again_by_monitor_and_does_not_replace_download(
    tmp_path, monkeypatch
):
    database = tmp_path / "users.db"
    process, _ = _seed(database)
    runtime = _runtime(database, tmp_path / "lib", [])
    admin = _client(database, V1Actor(1, is_admin=True))
    endpoint = f"/api/v1/admin/request-processes/{process}"
    monkeypatch.setattr("bookflow.core.request_runtime.list_available_sources", list)
    assert admin.post(endpoint + "/search-now").status_code == 202
    assert runtime._scheduler.run_once(now=datetime(2031, 1, 1, tzinfo=UTC)).completed_jobs == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT COUNT(*) FROM request_search_runs").fetchone() == (1,)
        db.execute("UPDATE request_processes SET status='downloading'")
    assert admin.post(endpoint + "/search-now").status_code == 409
    assert admin.post(endpoint + "/interactive-search").status_code == 409
