"""Prowlarr identity across ranking, rescan, and release-cache refresh."""

from __future__ import annotations

import sqlite3

import pytest

from bookflow.core.models import DownloadTask
from bookflow.core.release_candidates import (
    ReleaseProfile,
    candidate_fingerprint,
    evaluate_candidate,
)
from bookflow.core.request_runtime import RequestRuntime
from bookflow.core.search_service import SearchService
from bookflow.release_sources.prowlarr.cache import remove_release
from bookflow.release_sources.prowlarr.handler import ProwlarrHandler
from bookflow.release_sources.prowlarr.source import ProwlarrSource, _prowlarr_result_to_release

from .test_search_service import _seed_request_process


def _release(guid, indexer="one"):
    return _prowlarr_result_to_release(
        {
            "guid": guid,
            "title": "Dune [NL] [EPUB]",
            "indexer": indexer,
            "protocol": "torrent",
            "size": 500000,
            "downloadUrl": f"https://{indexer}.test/download",
        }
    )


def test_different_prowlarr_guids_survive_legacy_block_and_rescan(tmp_path):
    path = tmp_path / "users.db"
    process_id = _seed_request_process(path)
    service = SearchService(path)
    profile = ReleaseProfile(title="Dune", language="nl")
    first = RequestRuntime._candidate_from_release(_release("https://example.test/secret"))
    other = RequestRuntime._candidate_from_release(_release("another", "two"))
    candidates = [first]
    sources = {"prowlarr": lambda: candidates}
    assert service.run_search(process_id, profile=profile, sources=sources)["accepted_count"] == 1
    old_key = "prowlarr:release:dune nl epub:500000"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE release_candidates SET fingerprint=?", (old_key,))
        db.execute(
            """INSERT INTO blocked_releases (fingerprint, scope, request_process_id, reason)
               VALUES (?, 'request_process', ?, 'not_found')""",
            (old_key, process_id),
        )
    candidates.extend([first, other])
    for _ in range(2):
        result = service.run_search(process_id, profile=profile, sources=sources)
        assert result["candidate_count"] == 2
        assert result["accepted_count"] == 1
        with sqlite3.connect(path) as db:
            rows = db.execute("SELECT fingerprint, accepted FROM release_candidates").fetchall()
        assert "secret" not in repr(rows)
        assert dict(rows) == {candidate_fingerprint(first): 0, candidate_fingerprint(other): 1}
        candidates.reverse()

    # With no persisted provenance an existing global block must stay in force.
    for candidate in (first, other):
        result = evaluate_candidate(candidate, profile, blocked_fingerprints=frozenset({old_key}))
        assert result.reject_reasons == ("blocked_release",)


@pytest.mark.parametrize("guid", [None, "https://example.test/" + "x" * 250])
def test_generated_prowlarr_ids_are_bounded_and_refreshable(monkeypatch, guid):
    release = _release(guid)
    task_id = release.source_id
    assert len(RequestRuntime._candidate_from_release(release).metadata["payload_reference"]) <= 256
    assert task_id != _release(None, "two").source_id
    remove_release(task_id)
    monkeypatch.setattr(ProwlarrSource, "search", lambda *_args, **_kwargs: [_release(guid)])
    task = DownloadTask(task_id=task_id, source="prowlarr", title=release.title)
    refreshed = ProwlarrHandler()._refresh_release(task)
    assert refreshed and refreshed["downloadUrl"] == "https://one.test/download"
    remove_release(task_id)
