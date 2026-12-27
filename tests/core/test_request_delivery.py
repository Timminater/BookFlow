"""Cross-service regression checks for the canonical download callback."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from bookflow.core.download_history_service import DownloadHistoryService
from bookflow.core.incorrect_file_service import replace_incorrect_file
from bookflow.core.library_service import LibraryService
from bookflow.core.models import DownloadTask, QueueStatus
from bookflow.core.queue import BookQueue
from bookflow.core.release_candidates import ReleaseCandidate
from bookflow.core.request_runtime import RequestRuntime, encode_source_reference
from bookflow.core.request_workflow_service import RequestWorkflowService
from bookflow.core.v1_api import V1Actor, register_v1_api

from .test_request_runtime import _epub, _runtime, _search, _seed


def _candidate(source_id):
    return ReleaseCandidate(
        source="direct_download",
        title="Dune",
        format="epub",
        protocol="direct",
        download_url=f"https://example.test/{source_id}",
        metadata={"payload_reference": encode_source_reference("direct_download", source_id)},
    )


@pytest.fixture
def delivery(tmp_path):
    db = tmp_path / "users.db"
    pid, users = _seed(db)
    library = tmp_path / "books"
    queued = []
    rt = _runtime(db, library, queued)
    _search(rt, pid, [_candidate(key) for key in ("first", "second", "third")])
    conn = sqlite3.connect(db)
    try:
        yield rt, conn, pid, users, library, queued
    finally:
        conn.close()


def _task(queued, *paths):
    return SimpleNamespace(
        source="direct_download",
        task_id=queued[-1]["source_id"],
        library_paths=[str(path) for path in paths],
        last_error_message="404 not found",
    )


def _client(rt, user_id=1):
    app = Flask(__name__)
    register_v1_api(
        app,
        database_path=rt._database_path,
        resolve_actor=lambda: V1Actor(user_id, is_admin=user_id == 1),
    )
    return app.test_client()


def _status(c):
    return c.execute("SELECT status FROM request_processes ORDER BY id DESC LIMIT 1").fetchone()[0]


@pytest.mark.parametrize("final_success", [True, False])
def test_each_failed_candidate_has_one_distinct_follow_up(delivery, final_success):
    rt, c, pid, _, library, q = delivery
    rt.start_attempt(pid)
    for count in (1, 2):
        bad = _task(q)
        rt.handle_terminal(bad, status="error")
        rt.handle_terminal(bad, status="error")
        rt._scheduler.run_once()
        assert len(q) == count + 1
    assert {job["source_id"] for job in q} == {"first", "second", "third"}
    if final_success:
        rt.handle_terminal(_task(q, _epub(library / "Dune.epub")), status="complete")
        assert _status(c) == "completed"
    else:
        rt.handle_terminal(_task(q), status="error")
        rt._scheduler.run_once()
        assert _status(c) == "needs_attention"
        assert c.execute("SELECT error_code FROM request_processes").fetchone() == (
            "no_candidates_remaining",
        )
    assert len(q) == 3


def test_cancel_before_scheduled_start_never_submits(delivery):
    rt, c, pid, _, _, q = delivery
    rt._scheduler.enqueue_attempt(pid)
    assert _client(rt).post(f"/api/v1/admin/request-processes/{pid}/cancel").status_code == 202
    rt._scheduler.run_once()
    assert _status(c) == "cancelled"
    assert not q


def _request_same_source_again(rt, c, users, q):
    with c:
        book_id = c.execute(
            """INSERT INTO books (metadata_provider,provider_book_id,title)
               VALUES ('test','different-record','Dune')"""
        ).lastrowid
    assert book_id is not None
    workflow = RequestWorkflowService(rt._database_path)
    request = workflow.create_request(
        user_id=users[0],
        book_id=book_id,
        profile={"formats": ["epub"]},
        content_type="ebook",
    )
    _, process, _ = workflow.approve_request(request["id"], reviewer_user_id=1)
    assert process is not None
    _search(rt, process["id"], [_candidate(q[0]["source_id"])])
    return rt.start_attempt(process["id"])


@pytest.mark.parametrize("prior", ["cancelled", "failed", "completed"])
def test_terminal_source_can_be_requested_again_and_late_message_is_ignored(delivery, prior):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    old = _task(q, _epub(library / "First.epub"))
    old.request_id = q[0]["_request_id"]
    if prior == "cancelled":
        assert _client(rt).post(f"/api/v1/admin/request-processes/{pid}/cancel").status_code == 202
    else:
        rt.handle_terminal(old, status="complete" if prior == "completed" else "error")
    assert c.execute("SELECT status FROM request_attempts").fetchone() == (prior,)
    assert _request_same_source_again(rt, c, users, q)["status"] == "submitted"
    assert len(q) == 2 and q[0]["source_id"] == q[1]["source_id"]
    history = _history(rt, q[1], users[0])
    rt.handle_terminal(old, status="error")
    history.finalize_download_files(
        task_id=old.task_id, expected_request_id=old.request_id, final_status="error"
    )
    assert c.execute("SELECT final_status FROM download_history").fetchone() == ("active",)
    assert _status(c) == "downloading"
    new = _task(q, _epub(library / "Dune.epub"))
    new.request_id = q[1]["_request_id"]
    rt.handle_terminal(new, status="complete")
    assert _status(c) == "completed"


@pytest.mark.parametrize("only_queue_active", [False, True])
def test_still_active_source_cannot_be_submitted_twice(delivery, only_queue_active):
    rt, c, pid, users, _, q = delivery
    rt.start_attempt(pid)
    if only_queue_active:
        _history(rt, q[0], users[0])
        assert _client(rt).post(f"/api/v1/admin/request-processes/{pid}/cancel").status_code == 202
    assert _request_same_source_again(rt, c, users, q) is None
    assert len(q) == 1
    assert c.execute("SELECT count(*) FROM request_attempts").fetchone() == (1,)
    assert c.execute(
        "SELECT status, error_code FROM request_processes ORDER BY id DESC LIMIT 1"
    ).fetchone() == ("needs_attention", "source_already_active")


def test_completed_queue_task_is_reusable_only_by_a_distinct_request():
    queue = BookQueue()

    def task(request_id):
        return DownloadTask(
            task_id="source-id", source="direct_download", title="Dune", request_id=request_id
        )

    assert queue.add(task(1))
    assert queue.get_next()
    assert not queue.add(task(2))
    queue.update_status("source-id", QueueStatus.COMPLETE)
    assert not queue.add(task(None))
    assert not queue.add(task(1))
    assert queue.add(task(2))


@pytest.mark.parametrize("valid", [False, True])
def test_terminal_callback_can_finish_before_submission_returns(delivery, monkeypatch, valid):
    rt, c, pid, users, library, q = delivery
    path = _epub(library / "Dune.epub")
    if not valid:
        path.write_bytes(b"bad")

    def immediate(payload, *_args, **_kwargs):
        q.append(payload)
        task = _task(q, path)
        task.request_id = payload["_request_id"]
        history = _history(rt, payload, users[0])
        rt.handle_terminal(task, status="complete")
        history.finalize_download_files(
            task_id=task.task_id,
            expected_request_id=task.request_id,
            final_status="complete",
            file_rows=[{"download_path": str(path)}],
        )
        return True, None

    monkeypatch.setattr(rt._adapter, "_queue_release", immediate)
    result = rt.start_attempt(pid)
    assert result["status"] == ("completed" if valid else "failed")
    assert c.execute("SELECT final_status FROM download_history").fetchone() == (
        "complete" if valid else "error",
    )
    assert c.execute("SELECT count(*) FROM user_file_entitlements").fetchone() == (
        2 if valid else 0,
    )
    assert c.execute("SELECT count(*) FROM user_downloads").fetchone() == (1 if valid else 0,)


def _history(rt, job, trigger):
    history = DownloadHistoryService(rt._database_path)
    history.record_download(
        task_id=job["source_id"],
        user_id=trigger,
        username="alice",
        request_id=job["_request_id"],
        book_id=job["library_book_id"],
        source=job["source"],
        source_display_name="Direct",
        title="Dune",
        author=None,
        file_format="epub",
        size=None,
        preview=None,
        content_type="ebook",
        origin="requested",
    )
    return history


@pytest.mark.parametrize("all_readers", [True, False])
def test_late_callback_respects_cancelled_recipients_in_both_stores(delivery, all_readers):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    history = _history(rt, q[0], users[0])
    if all_readers:
        result = _client(rt).post(f"/api/v1/admin/request-processes/{pid}/cancel")
    else:
        result = _client(rt, users[0]).post(f"/api/v1/requests/{q[0]['_request_id']}/cancel")
    assert result.status_code == 202
    book = _epub(library / "Dune.epub")
    task = _task(q, book)
    rt.handle_terminal(task, status="complete")
    history.finalize_download_files(
        task_id=task.task_id,
        final_status="complete",
        status_message=None,
        file_rows=[{"download_path": str(book), "format": "epub"}],
    )
    assert c.execute("SELECT user_id FROM user_file_entitlements").fetchall() == (
        [] if all_readers else [(users[1],)]
    )
    assert not c.execute("SELECT 1 FROM user_downloads WHERE user_id=?", (users[0],)).fetchone()
    assert _status(c) == ("cancelled" if all_readers else "completed")
    assert c.execute("SELECT final_status FROM download_history").fetchone() == (
        "cancelled" if all_readers else "complete",
    )
    if all_readers:
        assert not c.execute("SELECT 1 FROM book_files").fetchone()
        assert c.execute("SELECT status FROM request_attempts").fetchone() == ("cancelled",)


def test_cancel_during_publish_rolls_back_catalog_registration(delivery, monkeypatch):
    rt, c, pid, _, library, q = delivery
    rt.start_attempt(pid)
    register = rt._catalog.register_imported_file

    def cancel_first(**kwargs):
        assert _client(rt).post(f"/api/v1/admin/request-processes/{pid}/cancel").status_code == 202
        return register(**kwargs)

    monkeypatch.setattr(rt._catalog, "register_imported_file", cancel_first)
    rt.handle_terminal(_task(q, _epub(library / "Dune.epub")), status="complete")
    assert _status(c) == "cancelled"
    assert not c.execute("SELECT 1 FROM book_files").fetchone()
    assert not c.execute("SELECT 1 FROM user_file_entitlements").fetchone()
    assert not c.execute("SELECT 1 FROM blocked_releases").fetchone()


def test_delivery_effects_retry_independently_across_restart(delivery, monkeypatch):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    with c:
        c.execute(
            "UPDATE request_process_recipients SET add_to_kobo_when_available=1 WHERE user_id=?",
            (users[0],),
        )
    rt.handle_terminal(_task(q, _epub(library / "Dune.epub")), status="complete")
    # Restart between import and delivery. The first message fails, the second
    # succeeds. A separate transient Kobo failure must only retry that user.
    kobo = Mock(side_effect=[RuntimeError("busy"), None])
    notify = Mock(side_effect=[sqlite3.OperationalError("locked"), None, None])
    monkeypatch.setattr("bookflow.core.request_runtime.enqueue_web_push", notify)
    restarted = RequestRuntime(
        rt._database_path, queue_release=Mock(), library_root=library, kobo_fulfilment=kobo
    )
    first = restarted._scheduler.run_once()
    assert first.failed_jobs == 2
    assert _status(c) == "completed"
    assert c.execute("SELECT count(*) FROM user_file_entitlements").fetchone() == (2,)
    assert not c.execute("SELECT 1 FROM blocked_releases").fetchone()
    assert not c.execute("SELECT 1 FROM background_jobs WHERE job_type='start_attempt'").fetchone()
    second = restarted._scheduler.run_once(now=datetime.now(UTC) + timedelta(minutes=6))
    assert second.completed_jobs == 2
    assert notify.call_count == 3
    assert kobo.call_count == 2
    assert kobo.call_args_list[0] == kobo.call_args_list[1]


@pytest.mark.parametrize("reverse", [False, True])
def test_matching_epub_wins_in_any_order_and_history_uses_the_imported_file(delivery, reverse):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    history = _history(rt, q[0], users[0])
    pdf = library / "Dune.pdf"
    pdf.write_bytes(b"%PDF")
    book = _epub(library / "Dune.epub")
    paths = [pdf, _epub(library / "Dune Messiah.epub"), book]
    if reverse:
        paths.reverse()
    task = _task(q, *paths)
    rt.handle_terminal(task, status="complete")
    history.finalize_download_files(
        task_id=task.task_id,
        final_status="complete",
        status_message=None,
        file_rows=[{"download_path": str(p)} for p in paths],
    )
    assert _status(c) == "completed"
    files = c.execute("SELECT storage_path,file_format FROM book_files").fetchall()
    assert len(files) == 1
    assert files[0][1] == "epub"
    assert c.execute("SELECT download_path,format FROM download_history").fetchall() == files
    assert all(p.exists() for p in paths)


@pytest.mark.parametrize("case", ["invalid", "too_large", "ambiguous", "storage"])
def test_failed_import_is_classified_before_fulfilment(delivery, case, monkeypatch):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    history = _history(rt, q[0], users[0])
    paths = [_epub(library / "edition.epub")]
    if case == "invalid":
        paths[0].write_bytes(b"not an epub")
    elif case == "too_large":
        with c:
            c.execute(
                """UPDATE request_processes SET profile_snapshot_json='{"max_size_bytes":16}'"""
            )
    elif case == "ambiguous":
        paths.append(_epub(library / "another.epub"))
    else:
        monkeypatch.setattr(rt._files, "publish", Mock(side_effect=OSError("disk full")))
    task = _task(q, *paths)
    rt.handle_terminal(task, status="complete")
    history.finalize_download_files(
        task_id=task.task_id,
        final_status="complete",
        status_message=None,
        file_rows=[{"download_path": str(p)} for p in paths],
    )
    assert c.execute("SELECT final_status FROM download_history").fetchone() == ("error",)
    assert not c.execute("SELECT 1 FROM book_files").fetchone()
    assert not c.execute("SELECT 1 FROM user_file_entitlements").fetchone()
    assert not c.execute("SELECT 1 FROM user_downloads").fetchone()
    assert all(p.exists() for p in paths)
    expected = {
        "invalid": "corrupt",
        "too_large": "wrong_content",
        "ambiguous": "ambiguous_content",
        "storage": "storage",
    }
    assert c.execute("SELECT failure_code FROM request_attempts").fetchone() == (expected[case],)
    assert bool(c.execute("SELECT 1 FROM blocked_releases").fetchone()) == (
        case in ("invalid", "too_large")
    )
    if case in ("ambiguous", "storage"):
        assert _status(c) == "needs_attention"


@pytest.mark.parametrize(
    "withdraw_at", ["before_report", "before_import", "older_installation", "before_notification"]
)
def test_replacement_does_not_restore_deliberately_removed_books(delivery, withdraw_at):
    rt, c, pid, users, library, q = delivery
    rt.start_attempt(pid)
    rt.handle_terminal(_task(q, _epub(library / "Wrong.epub")), status="complete")
    book_id, file_id = c.execute("SELECT book_id,id FROM book_files").fetchone()
    shelves = LibraryService(rt._database_path)

    def withdraw():
        assert shelves.remove_from_library(user_id=users[1], book_id=book_id)

    if withdraw_at == "before_report":
        withdraw()
    replacement = replace_incorrect_file(
        rt._database_path, user_id=users[0], book_id=book_id, file_id=file_id
    )["request_process_id"]
    _search(rt, replacement, [_candidate("replacement")])
    rt.start_attempt(replacement)
    if withdraw_at == "before_import":
        withdraw()
    if withdraw_at == "older_installation":
        # 1.6.4 removed membership without withdrawing a queued replacement.
        with c:
            c.execute("DELETE FROM user_library WHERE user_id=? AND book_id=?", (users[1], book_id))
    with c:
        c.execute(
            "UPDATE request_process_recipients SET add_to_kobo_when_available=1 WHERE user_id=? AND request_process_id=?",
            (users[1], replacement),
        )
    kobo = Mock()
    rt.set_kobo_fulfilment(kobo)
    rt.handle_terminal(_task(q, _epub(library / "Right.epub")), status="complete")
    if withdraw_at == "before_notification":
        withdraw()
    rt._scheduler.run_once()
    assert _status(c) == "completed"
    assert shelves.is_in_library(user_id=users[0], book_id=book_id)
    assert not shelves.is_in_library(user_id=users[1], book_id=book_id)
    kobo.assert_not_called()
