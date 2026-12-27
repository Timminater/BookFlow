"""Parallel provider search with persisted, explainable candidate results."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Never

from bookflow.core.release_candidates import (
    CandidateEvaluation,
    ReleaseCandidate,
    ReleaseProfile,
    candidate_fingerprint,
    decode_source_reference,
    encode_source_reference,
    evaluate_candidate,
    file_reference_fingerprint,
    source_reference_fingerprint,
)

if TYPE_CHECKING:
    from os import PathLike

    from bookflow.core.durable_jobs import DurableJobService

SearchSource = Callable[[], list[ReleaseCandidate]]
_OPAQUE_REFERENCE = re.compile(r"^[A-Za-z0-9:_-]{1,256}$")
# Browser-challenge fallbacks regularly need just over 30 seconds to start a
# browser and solve the challenge. Keep the aggregate search window long enough
# for those sources while still bounding interactive and scheduled searches.
DEFAULT_SEARCH_TIMEOUT_SECONDS = 60.0

_DETECTION_CONFIDENCE = {
    "field": "high",
    "mam": "high",
    "title": "medium",
    "unknown": "none",
    "conflict": "none",
}


def safe_detection_metadata(source: str, metadata: object) -> dict[str, str]:
    """Keep only recognized provenance labels, never raw indexer attributes."""
    labels: dict[str, str] = {}
    if source == "prowlarr" and isinstance(metadata, dict):
        for field in ("format", "language"):
            origin = metadata.get(f"{field}_source")
            if isinstance(origin, str) and origin in _DETECTION_CONFIDENCE:
                labels[f"{field}_source"] = origin
                labels[f"{field}_confidence"] = _DETECTION_CONFIDENCE[origin]
    return labels


class SearchServiceError(RuntimeError):
    """Raised when a persisted search cannot be started safely."""


def _raise_search(message: str) -> Never:
    raise SearchServiceError(message)


def _required_search_run_id(cursor: sqlite3.Cursor) -> int:
    if cursor.lastrowid is None:
        raise SearchServiceError("Search run insert returned no id")
    return cursor.lastrowid


def _upgrade_file_identities(conn: sqlite3.Connection, request_process_id: int) -> None:
    """Keep 1.6.4 candidate IDs and their local blocks when switching to file IDs.

    A later search in 1.6.4 could overwrite the payload of an attempted
    title/size key. Prefer the actual job ID in that case. Unlinked and
    global blocks stay untouched.
    """
    rows = conn.execute(
        """SELECT c.id, c.source, c.indexer, c.fingerprint, c.payload_reference,
                  (SELECT a.external_job_id FROM request_attempts a
                   WHERE a.request_process_id=c.request_process_id AND a.candidate_id=c.id
                     AND a.client_type='legacy_queue' AND a.external_job_id GLOB c.source || ':?*'
                   ORDER BY a.id DESC LIMIT 1) AS job
           FROM release_candidates c
           WHERE c.request_process_id=? AND c.source IN ('direct_download','prowlarr')
             AND (c.fingerprint GLOB c.source || ':release:*'
                  OR c.fingerprint GLOB c.source || ':url-sha256:*')
           ORDER BY job IS NULL, c.id""",
        (request_process_id,),
    ).fetchall()
    for row in rows:
        reference = row["payload_reference"]
        if row["job"]:
            reference = encode_source_reference(row["source"], row["job"].split(":", 1)[1])
        identity = file_reference_fingerprint(row["source"], reference)
        if not identity:
            continue
        if row["source"] == "prowlarr":
            # The old no-GUID fallback used Python's process-randomized
            # hash(title). It cannot safely narrow a title/size block.
            try:
                guid = decode_source_reference(reference, expected_source="prowlarr")
            except ValueError:
                continue
            if re.fullmatch(rf"{re.escape(str(row['indexer']))}:-?\d+", guid):
                continue
        conn.execute(
            """UPDATE OR IGNORE blocked_releases SET fingerprint=?
               WHERE request_process_id=? AND fingerprint=? AND unblocked_at IS NULL""",
            (identity, request_process_id, row["fingerprint"]),
        )
        updated = conn.execute(
            """UPDATE OR IGNORE release_candidates
               SET fingerprint=?, payload_reference=?,
                   normalized_json=json_set(normalized_json, '$.source_reference_fingerprint', ?)
               WHERE id=?""",
            (identity, reference, identity, row["id"]),
        ).rowcount
        if not updated:
            # Two old mirror URLs can share a file ID. Retain the historical
            # row for attempt references without offering a second download.
            conn.execute(
                """UPDATE release_candidates SET accepted=0,
                       reject_reasons_json='["duplicate_release"]' WHERE id=?""",
                (row["id"],),
            )


def blocked_fingerprints(conn: sqlite3.Connection, request_process_id: int) -> frozenset[str]:
    """Use the same scoped exclusions for ISBN fallback and final ranking."""
    return frozenset(
        row["fingerprint"]
        for row in conn.execute(
            """
            SELECT fingerprint FROM blocked_releases
            WHERE unblocked_at IS NULL AND (
                scope = 'global' OR request_process_id = ?
                OR (
                    reason = 'incorrect_library_file' AND EXISTS (
                        SELECT 1 FROM request_processes original
                        JOIN request_processes current ON current.id=? AND current.book_id=original.book_id
                        WHERE original.id=blocked_releases.request_process_id
                    )
                )
            )
            """,
            (request_process_id, request_process_id),
        )
    )


class SearchService:
    """Run independent sources concurrently and persist normalized results."""

    def __init__(self, db_path: str | PathLike[str]) -> None:
        self._db_path = str(Path(db_path))

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    def create_queued_run(
        self, request_process_id: int, *, jobs: DurableJobService | None = None
    ) -> dict[str, Any]:
        """Reserve an interactive run before its durable worker starts.

        Returning this durable identifier lets callers poll one immutable
        search operation instead of accidentally rendering stale candidates.
        """
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            process = conn.execute(
                "SELECT status FROM request_processes WHERE id = ?", (request_process_id,)
            ).fetchone()
            if process is None or process["status"] in {
                "completed",
                "cancelled",
                "failed",
                "downloading",
                "importing",
            }:
                _raise_search("Request process is not searchable")
            cursor = conn.execute(
                "INSERT INTO request_search_runs(request_process_id, status, source_count) VALUES (?, 'running', 0)",
                (request_process_id,),
            )
            run_id = _required_search_run_id(cursor)
            if jobs is not None:
                # Publish the polling ID and its work atomically. A due monitor
                # must not start a second, automatic download during this review.
                conn.execute(
                    "UPDATE request_processes SET next_search_at=NULL WHERE id=?",
                    (request_process_id,),
                )
                jobs.enqueue(
                    job_key=f"search-request:{request_process_id}:interactive:{run_id}",
                    job_type="search_request",
                    payload={
                        "request_process_id": request_process_id,
                        "search_run_id": run_id,
                        "interactive": True,
                    },
                    transaction=conn,
                )
            row = conn.execute(
                "SELECT * FROM request_search_runs WHERE id = ?", (run_id,)
            ).fetchone()
            conn.commit()
            if row is None:
                _raise_search("Search run disappeared")
            return dict(row)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _safe_payload_reference(candidate: ReleaseCandidate) -> str | None:
        value = candidate.metadata.get("payload_reference")
        if not isinstance(value, str) or not _OPAQUE_REFERENCE.fullmatch(value):
            return None
        return value

    @staticmethod
    def _normalized_candidate(candidate: ReleaseCandidate) -> str:
        """Serialize only non-secret fields; URLs and arbitrary metadata are excluded."""
        return json.dumps(
            {
                "author": candidate.author,
                "files": list(candidate.files),
                "format": candidate.format,
                "indexer": candidate.indexer,
                "isbn": candidate.isbn,
                "is_archive": candidate.is_archive,
                "is_bundle": candidate.is_bundle,
                "language": candidate.language,
                "protocol": candidate.protocol,
                "publish_year": candidate.publish_year,
                "seeders": candidate.seeders,
                "size_bytes": candidate.size_bytes,
                "source": candidate.source,
                "source_reference_fingerprint": source_reference_fingerprint(
                    SearchService._safe_payload_reference(candidate)
                ),
                "title": candidate.title,
                **safe_detection_metadata(candidate.source, candidate.metadata),
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def run_search(
        self,
        request_process_id: int,
        *,
        profile: ReleaseProfile,
        sources: Mapping[str, SearchSource],
        timeout_seconds: float = DEFAULT_SEARCH_TIMEOUT_SECONDS,
        search_run_id: int | None = None,
    ) -> dict[str, Any]:
        """Run a search now; one broken source cannot discard other results."""
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

        started_at = datetime.now(UTC).isoformat(timespec="seconds")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            request_process = conn.execute(
                "SELECT id, status FROM request_processes WHERE id = ?",
                (request_process_id,),
            ).fetchone()
            if request_process is None:
                _raise_search("Request not found")
            if request_process["status"] in {
                "completed",
                "cancelled",
                "failed",
                "downloading",
                "importing",
            }:
                _raise_search("Request process is no longer searchable")
            if (
                search_run_id is not None
                and conn.execute(
                    """SELECT 1 FROM request_search_runs WHERE request_process_id=? AND id>?
                   AND (source_count>0 OR status IN ('completed','partial'))""",
                    (request_process_id, search_run_id),
                ).fetchone()
            ):
                _raise_search("A newer search has already started")
            conn.execute(
                """
                UPDATE request_processes
                SET status = 'searching', last_search_at = ?, updated_at = ?, error_code=NULL
                WHERE id = ?
                """,
                (started_at, started_at, request_process_id),
            )
            if search_run_id is None:
                cursor = conn.execute(
                    """INSERT INTO request_search_runs(request_process_id, status, source_count, started_at)
                       VALUES (?, 'running', ?, ?)""",
                    (request_process_id, len(sources), started_at),
                )
                search_run_id = _required_search_run_id(cursor)
            else:
                claimed = conn.execute(
                    """UPDATE request_search_runs SET status='running', source_count=?, started_at=?
                       WHERE id=? AND request_process_id=? AND status='running'""",
                    (len(sources), started_at, search_run_id, request_process_id),
                ).rowcount
                if claimed != 1:
                    _raise_search("Search run is no longer active")
            _upgrade_file_identities(conn, request_process_id)
            blocked = blocked_fingerprints(conn, request_process_id)
            conn.commit()
        except Exception:
            conn.rollback()
            conn.close()
            raise

        # A reserved interactive run must also finish if configuration changed
        # between enqueue and execution. An empty executor starts no threads.
        executor = ThreadPoolExecutor(max_workers=max(1, min(len(sources), 8)))
        futures: dict[Future[list[ReleaseCandidate]], str] = {
            executor.submit(source): name for name, source in sources.items()
        }
        done, not_done = wait(futures, timeout=timeout_seconds)
        errors: dict[str, str] = {} if sources else {"configuration": "no_enabled_sources"}
        candidates: list[ReleaseCandidate] = []
        for future in done:
            source_name = futures[future]
            try:
                results = future.result()
            except Exception as exc:  # noqa: BLE001 - provider failures are isolated
                errors[source_name] = type(exc).__name__
            else:
                candidates.extend(results)
        for future in not_done:
            errors[futures[future]] = "Timeout"
            future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)

        evaluated_by_fingerprint: dict[str, tuple[ReleaseCandidate, CandidateEvaluation]] = {}
        for candidate in candidates:
            candidate_blocks = blocked
            if source_reference_fingerprint(self._safe_payload_reference(candidate)) in blocked:
                candidate_blocks = blocked | {candidate_fingerprint(candidate)}
            evaluation = evaluate_candidate(
                candidate,
                profile,
                blocked_fingerprints=candidate_blocks,
            )
            existing = evaluated_by_fingerprint.get(evaluation.fingerprint)
            if existing is None or (
                evaluation.accepted,
                evaluation.total_score,
                candidate.seeders or 0,
                candidate.source,
            ) > (
                existing[1].accepted,
                existing[1].total_score,
                existing[0].seeders or 0,
                existing[0].source,
            ):
                evaluated_by_fingerprint[evaluation.fingerprint] = (candidate, evaluation)
        evaluated_candidates = list(evaluated_by_fingerprint.values())

        completed_at = datetime.now(UTC).isoformat(timespec="seconds")
        accepted_count = sum(evaluation.accepted for _, evaluation in evaluated_candidates)
        try:
            conn.execute("BEGIN IMMEDIATE")
            # Do not undo a cancellation, a manual selection or a newer search
            # that took place while the external providers were running.
            current = conn.execute(
                """SELECT 1 FROM request_processes p WHERE p.id=? AND p.status='searching'
                   AND NOT EXISTS (SELECT 1 FROM request_search_runs r
                                   WHERE r.request_process_id=p.id AND r.id>? AND r.source_count>0)""",
                (request_process_id, search_run_id),
            ).fetchone()
            if not current:
                errors = {"scheduler": "search_superseded"}
                conn.execute(
                    """UPDATE request_search_runs SET status='failed', completed_at=?, errors_json=?
                       WHERE id=? AND status='running'""",
                    (completed_at, json.dumps(errors), search_run_id),
                )
                conn.commit()
                return {
                    "search_run_id": search_run_id,
                    "status": "superseded",
                    "accepted_count": 0,
                    "candidate_count": 0,
                    "errors": errors,
                }
            for candidate, evaluation in evaluated_candidates:
                conn.execute(
                    """
                    INSERT INTO release_candidates (
                        request_process_id, search_run_id, fingerprint, source, indexer, title,
                        author, isbn, language, file_format, protocol, size_bytes, seeders,
                        publish_year, accepted, total_score, score_components_json,
                        reject_reasons_json, normalized_json, payload_reference
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(request_process_id, fingerprint) DO UPDATE SET
                        search_run_id = excluded.search_run_id,
                        title = excluded.title,
                        indexer = excluded.indexer,
                        author = excluded.author,
                        isbn = excluded.isbn,
                        language = excluded.language,
                        file_format = excluded.file_format,
                        protocol = excluded.protocol,
                        size_bytes = excluded.size_bytes,
                        seeders = excluded.seeders,
                        publish_year = excluded.publish_year,
                        accepted = excluded.accepted,
                        total_score = excluded.total_score,
                        score_components_json = excluded.score_components_json,
                        reject_reasons_json = excluded.reject_reasons_json,
                        normalized_json = excluded.normalized_json,
                        payload_reference = excluded.payload_reference
                    """,
                    (
                        request_process_id,
                        search_run_id,
                        evaluation.fingerprint,
                        candidate.source,
                        candidate.indexer,
                        candidate.title,
                        candidate.author,
                        candidate.isbn,
                        candidate.language,
                        candidate.format,
                        candidate.protocol,
                        candidate.size_bytes,
                        candidate.seeders,
                        candidate.publish_year,
                        int(evaluation.accepted),
                        evaluation.total_score,
                        json.dumps(evaluation.components, sort_keys=True),
                        json.dumps(evaluation.reject_reasons),
                        self._normalized_candidate(candidate),
                        self._safe_payload_reference(candidate),
                    ),
                )

            # A responding provider with zero hits still completed its search.
            error_code = None
            if not sources or len(errors) == len(sources):
                run_status = "failed"
                request_process_status = "needs_attention"
                error_code = "sources_unavailable" if sources else "no_enabled_sources"
            elif errors:
                run_status = "partial"
                request_process_status = "searching" if accepted_count else "waiting_for_release"
                error_code = "partial_source_failure"
            else:
                run_status = "completed"
                request_process_status = "searching" if accepted_count else "waiting_for_release"
            conn.execute(
                """
                UPDATE request_search_runs
                SET status = ?, candidate_count = ?, errors_json = ?, completed_at = ?
                WHERE id = ?
                """,
                (
                    run_status,
                    len(evaluated_candidates),
                    json.dumps(errors, sort_keys=True),
                    completed_at,
                    search_run_id,
                ),
            )
            conn.execute(
                """
                UPDATE request_processes
                SET status = ?, error_code = ?, updated_at = ?
                WHERE id = ?
                """,
                (request_process_status, error_code, completed_at, request_process_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        return {
            "search_run_id": search_run_id,
            "status": run_status,
            "candidate_count": len(evaluated_candidates),
            "accepted_count": accepted_count,
            "errors": errors,
        }
