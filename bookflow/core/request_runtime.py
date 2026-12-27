"""Production composition for durable request_process jobs.

This module is deliberately the only bridge between the new persisted
request_process domain and the pre-existing release/download coordinator.  The
domain services stay synchronous and testable; this wrapper supplies the
release-source and coordinator adapters plus a small, stoppable worker.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bookflow.core.attempt_policy import DEFAULT_RETRY_DELAYS, FailureCode, FailureDisposition
from bookflow.core.attempt_service import AttemptService, DownloadAdapter
from bookflow.core.book_matcher import normalize_isbn
from bookflow.core.catalog_service import CatalogService, RejectedImportError, check_import_size
from bookflow.core.durable_jobs import DurableJobService
from bookflow.core.file_store import FileStore
from bookflow.core.kepub_converter import KepubConversionError, validate_epub_container
from bookflow.core.path_security import PathSecurityError, resolve_library_file
from bookflow.core.release_candidates import (
    ReleaseCandidate,
    ReleaseProfile,
    decode_source_reference,
    encode_source_reference,
    evaluate_candidate,
    normalize_release_text,
)
from bookflow.core.release_profile_service import release_profile_from_snapshot
from bookflow.core.request_scheduler import RequestScheduler
from bookflow.core.request_workflow_service import (
    ADD_TO_KOBO_JOB,
    BOOK_AVAILABLE_JOB,
    RequestWorkflowError,
)
from bookflow.core.search_plan import ReleaseSearchPlan, build_release_search_plan
from bookflow.core.search_service import (
    SearchService,
    blocked_fingerprints,
    safe_detection_metadata,
)
from bookflow.core.web_push_events import enqueue_web_push
from bookflow.metadata_providers import BookMetadata
from bookflow.release_sources import Release, get_source, list_available_sources

QueueRelease = Callable[..., tuple[bool, str | None]]
RetryDownload = Callable[..., tuple[bool, str | None]]
KoboFulfilment = Callable[[int, int, int], None]


class AmbiguousDownloadError(ValueError):
    """Multiple plausible files require an explicit choice."""


def select_downloaded_file(
    paths: list[str],
    *,
    root: Path,
    title: str,
    formats: tuple[str, ...],
    max_size_bytes: int | None,
) -> Path:
    """Prefer a matching title and the selected format. Preserve all originals."""
    expected = normalize_release_text(title)
    ranked: dict[Path, tuple[int, int]] = {}
    problem: Exception | None = None
    for raw_path in paths:
        suffix = Path(raw_path).suffix.lstrip(".").lower()
        if suffix not in formats:
            continue
        try:
            path = resolve_library_file(raw_path, allowed_roots=(root,))
            check_import_size(path.stat().st_size, max_size_bytes)
            if suffix in {"epub", "kepub"}:
                validate_epub_container(path, "Downloaded EPUB")
        except (OSError, PathSecurityError, KepubConversionError, RejectedImportError) as exc:
            problem = exc
            continue
        name = normalize_release_text(path.stem.removesuffix(".kepub"))
        match = 0 if name == expected else 1 if f" {expected} " in f" {name} " else 2
        ranked[path] = (match, formats.index(suffix))
    if not ranked:
        if problem is not None:
            raise problem
        raise RejectedImportError("No matching ebook format in download")
    best = min(ranked.values())
    choices = [path for path, rank in ranked.items() if rank == best]
    if len(choices) != 1:
        raise AmbiguousDownloadError("Multiple matching books in download. Select a single edition")
    return choices[0]


class LegacyQueueAdapter(DownloadAdapter):
    """Submit an accepted persisted candidate through ``backend.queue_release``."""

    def __init__(self, database_path: str, queue_release: QueueRelease) -> None:
        self._database_path = database_path
        self._queue_release = queue_release

    @staticmethod
    def task_id_for(candidate: Mapping[str, Any]) -> str:
        return decode_source_reference(
            candidate.get("payload_reference"), expected_source=str(candidate["source"])
        ).strip()

    def add(self, candidate: Mapping[str, Any], *, idempotency_key: str) -> str:
        source = str(candidate["source"])
        source_id = self.task_id_for(candidate)
        context = self._load_context(int(candidate["request_process_id"]))
        if str(context["content_type"]).casefold() != "ebook":
            raise ValueError("Audiobooks are no longer supported")
        payload: dict[str, Any] = {
            "source": source,
            "source_id": source_id,
            "title": candidate["title"],
            "author": candidate.get("author"),
            "format": candidate.get("file_format"),
            "content_type": context["content_type"],
            "library_book_id": context["book_id"],
            "_request_id": context["request_id"],
            # Kept for audit/idempotency; the legacy coordinator ignores unknown keys.
            "request_process_idempotency_key": idempotency_key,
        }
        success, error = self._queue_release(
            payload,
            0,
            user_id=context["user_id"],
            username=context["username"],
        )
        if not success:
            raise ConnectionError(error or "legacy download coordinator rejected candidate")
        return f"{source}:{source_id}"

    def _load_context(self, request_process_id: int) -> sqlite3.Row:
        connection = sqlite3.connect(self._database_path)
        connection.row_factory = sqlite3.Row
        try:
            row = connection.execute(
                """
                SELECT a.book_id, a.content_type, r.request_id, r.user_id, u.username
                FROM request_processes a
                JOIN request_process_recipients r ON r.request_process_id = a.id
                JOIN requests q ON q.id=r.request_id AND q.status='approved'
                JOIN users u ON u.id = r.user_id
                WHERE a.id = ? AND a.status='downloading'
                ORDER BY r.created_at, r.request_id
                LIMIT 1
                """,
                (request_process_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            raise ValueError("Request not found")
        return row


class RequestRuntime:
    """Run durable request_process work and reconcile coordinator terminal events."""

    def __init__(
        self,
        database_path: str,
        *,
        queue_release: QueueRelease,
        retry_download: RetryDownload | None = None,
        library_root: Path,
        worker_id: str | None = None,
        poll_interval: float = 2.0,
        kobo_fulfilment: KoboFulfilment | None = None,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        self._database_path = database_path
        self._queue_release = queue_release
        self._retry_download = retry_download
        self._jobs = DurableJobService(database_path)
        self._search = SearchService(database_path)
        self._attempts = AttemptService(database_path)
        self._catalog = CatalogService(database_path)
        self._files = FileStore(library_root)
        self._adapter = LegacyQueueAdapter(database_path, queue_release)
        self._scheduler = RequestScheduler(
            database_path,
            jobs=self._jobs,
            worker_id=worker_id or f"request_process-{uuid.uuid4().hex}",
            search_request=self.search_request,
            start_attempt=self.start_attempt,
            job_handlers={
                BOOK_AVAILABLE_JOB: self._enqueue_book_available,
                ADD_TO_KOBO_JOB: self._apply_kobo_intent,
            },
        )
        self._poll_interval = poll_interval
        self._kobo_fulfilment = kobo_fulfilment
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_lock = threading.Lock()

    def set_kobo_fulfilment(self, callback: KoboFulfilment | None) -> None:
        self._kobo_fulfilment = callback

    def set_durable_job_handler(
        self,
        job_type: str,
        callback: Callable[[dict[str, Any]], Any] | None,
    ) -> None:
        self._scheduler.set_job_handler(job_type, callback)

    def set_external_job_scheduler(self, callback: Callable[[datetime], int] | None) -> None:
        self._scheduler.set_external_scheduler(callback)

    def start(self) -> None:
        """Start one worker and immediately repair expired durable-job leases."""
        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._scheduler.recover_and_schedule()
            self._thread = threading.Thread(
                target=self._worker_loop,
                daemon=True,
                name="RequestScheduler",
            )
            self._thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)

    def search_request(
        self, request_process_id: int, *, search_run_id: int | None = None
    ) -> Mapping[str, Any]:
        """Search each currently-enabled release source for one request_process."""
        request_process, book, profile = self._load_search_context(request_process_id)
        if str(request_process["content_type"]).casefold() != "ebook":
            raise ValueError("Audiobooks are no longer supported")
        metadata = BookMetadata(
            provider="catalog",
            provider_id=str(book["book_id"]),
            title=str(book["title"]),
            authors=[str(book["author"])] if book["author"] else [],
            publish_year=book["publish_year"],
            language=book["language"],
            isbn_13=profile.isbn,
        )
        plan = build_release_search_plan(
            metadata, languages=[book["language"]] if book["language"] else None
        )
        sources: dict[str, Callable[[], list[ReleaseCandidate]]] = {}
        for item in list_available_sources():
            name = str(item["name"])
            if not item.get("enabled") or request_process["content_type"] not in item.get(
                "supported_content_types", []
            ):
                continue
            sources[name] = self._source_callable(
                name,
                metadata,
                plan,
                str(request_process["content_type"]),
                request_process_id,
                profile,
            )
        return self._search.run_search(
            request_process_id, profile=profile, sources=sources, search_run_id=search_run_id
        )

    def start_attempt(self, request_process_id: int) -> Any:
        return self._attempts.start_next_candidate(
            request_process_id,
            adapter_name="legacy_queue",
            adapter=self._adapter,
            queue_task_id_for=self._adapter.task_id_for,
        )

    def retry_selected_candidate(self, candidate_id: int) -> dict[str, int]:
        """Reopen and requeue the existing legacy task for a selected failed candidate."""
        if self._retry_download is None:
            raise RuntimeError("Download retry service is unavailable")
        claim = self._attempts.claim_selected_candidate_retry(candidate_id)
        try:
            success, message = self._retry_download(
                claim.task_id,
                allow_request_fresh_retry=True,
            )
        except Exception:
            self._attempts.rollback_selected_candidate_retry(claim)
            raise
        if not success:
            self._attempts.rollback_selected_candidate_retry(claim)
            raise RuntimeError(message or "Failed to requeue download")
        return {
            "candidate_id": claim.candidate_id,
            "request_process_id": claim.request_process_id,
            "request_attempt_id": claim.request_attempt_id,
        }

    def handle_terminal(self, task: Any, *, status: str) -> None:
        """Translate a legacy terminal task into canonical attempt state.

        A task without a matching canonical attempt remains a legacy task and
        is intentionally ignored here.
        """
        attempt = self._find_attempt(task)
        if attempt is None:
            return
        request_attempt_id = int(attempt["id"])
        if status == "complete":
            try:
                self._import_task_file(task, attempt)
            except RequestWorkflowError as exc:
                # Another writer may have cancelled the process during publication.
                if exc.code != "inactive_request":
                    self._record_terminal_failure(
                        request_attempt_id, FailureCode.CONFIGURATION, str(exc)
                    )
            except KepubConversionError as exc:
                self._record_terminal_failure(request_attempt_id, FailureCode.CORRUPT, str(exc))
            except RejectedImportError as exc:
                self._record_terminal_failure(
                    request_attempt_id, FailureCode.WRONG_CONTENT, str(exc)
                )
            except AmbiguousDownloadError as exc:
                self._record_terminal_failure(
                    request_attempt_id, FailureCode.AMBIGUOUS_CONTENT, str(exc)
                )
            except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
                self._record_terminal_failure(request_attempt_id, FailureCode.STORAGE, str(exc))
            return
        message = str(
            getattr(task, "last_error_message", None) or getattr(task, "status_message", None) or ""
        )
        code = classify_terminal_failure(task) if status == "error" else FailureCode.UNKNOWN
        self._record_terminal_failure(request_attempt_id, code, message)

    def _record_terminal_failure(
        self, request_attempt_id: int, code: FailureCode, message: str
    ) -> None:
        disposition = self._attempts.record_failure(request_attempt_id, code, error_message=message)
        if disposition is None:
            return
        with self._connect() as conn:
            row = conn.execute(
                "SELECT request_process_id, retry_count FROM request_attempts WHERE id = ?",
                (request_attempt_id,),
            ).fetchone()
        if row is None:
            return
        request_process_id = int(row["request_process_id"])
        if disposition is FailureDisposition.RETRY_CANDIDATE:
            retry_count = int(row["retry_count"])
            delay = DEFAULT_RETRY_DELAYS[min(retry_count - 1, len(DEFAULT_RETRY_DELAYS) - 1)]
            self._scheduler.enqueue_attempt(
                request_process_id,
                after_attempt_id=request_attempt_id,
                retry=True,
                retry_number=retry_count,
                run_at=datetime.now(UTC) + delay,
            )
        elif disposition is FailureDisposition.BLOCK_CANDIDATE:
            self._scheduler.enqueue_attempt(request_process_id, after_attempt_id=request_attempt_id)
        self._enqueue_request_process_error(
            request_process_id, request_attempt_id=request_attempt_id, code=code
        )

    def _delivery(self, payload: dict[str, Any]) -> sqlite3.Row | None:
        """A queued follow-up can outlive either shelf membership or entitlement."""
        with self._connect() as conn:
            return conn.execute(
                """SELECT q.user_id,q.request_process_id,q.book_id,q.fulfilled_file_id,b.title
                   FROM requests q JOIN books b ON b.id=q.book_id
                   JOIN user_library l ON l.user_id=q.user_id AND l.book_id=q.book_id
                   JOIN user_file_entitlements e ON e.user_id=q.user_id AND e.file_id=q.fulfilled_file_id
                   JOIN book_files f ON f.id=e.file_id AND f.import_status='imported'
                   WHERE q.id=? AND q.status='fulfilled' AND q.fulfilled_file_id=?""",
                (payload["request_id"], payload["file_id"]),
            ).fetchone()

    def _enqueue_book_available(self, payload: dict[str, Any]) -> None:
        row = self._delivery(payload)
        if row is not None:
            enqueue_web_push(
                self._database_path,
                user_id=int(row["user_id"]),
                event_type="book.available",
                payload={
                    "title": str(row["title"]),
                    "book_id": int(row["book_id"]),
                    "url": f"/catalog/{int(row['book_id'])}",
                },
                event_key=f"request_process-complete:{row['request_process_id']}",
                retry_errors=True,
            )

    def _enqueue_request_process_error(
        self, request_process_id: int, *, request_attempt_id: int, code: FailureCode
    ) -> None:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT r.user_id, a.book_id, b.title FROM request_process_recipients r
                    JOIN request_processes a ON a.id = r.request_process_id JOIN books b ON b.id = a.book_id
                    WHERE r.request_process_id = ?""",
                (request_process_id,),
            ).fetchall()
        for row in rows:
            enqueue_web_push(
                self._database_path,
                user_id=int(row["user_id"]),
                event_type="request.error",
                payload={
                    "title": str(row["title"]),
                    "book_id": int(row["book_id"]),
                    "code": code.value,
                    "url": f"/catalog/{int(row['book_id'])}",
                },
                event_key=f"attempt-error:{request_attempt_id}:{code.value}",
            )

    def _source_callable(
        self,
        source_name: str,
        book: BookMetadata,
        plan: ReleaseSearchPlan,
        content_type: str,
        request_process_id: int,
        profile: ReleaseProfile,
    ) -> Callable[[], list[ReleaseCandidate]]:
        def search() -> list[ReleaseCandidate]:
            source = get_source(source_name)
            releases = source.search(book, plan, content_type=content_type)
            candidates = [self._candidate_from_release(release) for release in releases]
            # Direct Download already falls back on zero ISBN hits. Also expand
            # if the only edition found is blocked or outside this profile.
            if (
                source_name == "direct_download"
                and getattr(source, "last_search_type", None) == "isbn"
            ):
                with self._connect() as conn:
                    blocked = blocked_fingerprints(conn, request_process_id)
                if not any(
                    evaluate_candidate(candidate, profile, blocked_fingerprints=blocked).accepted
                    for candidate in candidates
                ):
                    alternatives = source.search(
                        book, plan, expand_search=True, content_type=content_type
                    )
                    candidates.extend(self._candidate_from_release(item) for item in alternatives)
            return candidates

        return search

    @staticmethod
    def _candidate_from_release(release: Release) -> ReleaseCandidate:
        return ReleaseCandidate(
            source=release.source,
            title=release.title,
            download_url=release.download_url,
            indexer=release.indexer,
            author=release.extra.get("author") if isinstance(release.extra, dict) else None,
            language=release.language,
            format=release.format,
            protocol=_candidate_protocol(release.protocol),
            size_bytes=release.size_bytes,
            seeders=release.seeders,
            publish_year=release.extra.get("year") if isinstance(release.extra, dict) else None,
            metadata={
                "payload_reference": encode_source_reference(release.source, release.source_id),
                **safe_detection_metadata(release.source, release.extra),
            },
        )

    def _load_search_context(
        self, request_process_id: int
    ) -> tuple[sqlite3.Row, sqlite3.Row, ReleaseProfile]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT a.*, b.title, b.author, b.language, b.publish_year, b.isbn_13
                FROM request_processes a JOIN books b ON b.id = a.book_id WHERE a.id = ?
                """,
                (request_process_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Request not found")
            isbn = normalize_isbn(row["isbn_13"])
            if isbn is None:
                # Older catalog imports may only carry an attached identifier.
                for identifier in conn.execute(
                    """SELECT identifier FROM book_identifiers WHERE book_id=?
                       AND identifier_type IN ('isbn13', 'isbn10')
                       ORDER BY confidence DESC, identifier_type DESC, id""",
                    (row["book_id"],),
                ):
                    isbn = normalize_isbn(identifier["identifier"])
                    if isbn is not None:
                        break
        snapshot = json.loads(str(row["profile_snapshot_json"]))
        if not isinstance(snapshot, dict):
            snapshot = {}
        return (
            row,
            row,
            release_profile_from_snapshot(
                snapshot,
                title=str(row["title"]),
                author=row["author"],
                language=row["language"],
                publish_year=row["publish_year"],
                isbn=isbn.isbn13 if isbn else None,
            ),
        )

    def _find_attempt(self, task: Any) -> sqlite3.Row | None:
        task_id = getattr(task, "task_id", None)
        request_id = getattr(task, "request_id", None)
        source = getattr(task, "source", None)
        if not isinstance(task_id, str) or not isinstance(source, str):
            return None
        with self._connect() as conn:
            return conn.execute(
                """SELECT a.*,p.book_id,p.content_type,p.profile_snapshot_json,b.title,
                          rc.file_format,rc.selected_at
                   FROM request_attempts a
                   JOIN request_processes p ON p.id=a.request_process_id AND p.active_request_attempt_id=a.id
                   JOIN books b ON b.id=p.book_id
                   JOIN release_candidates rc ON rc.id=a.candidate_id
                   WHERE a.client_type='legacy_queue' AND a.external_job_id=?
                     AND a.status IN ('submitted','downloading','importing')
                     AND (? IS NULL OR EXISTS (SELECT 1 FROM requests q
                          WHERE q.id=? AND q.request_process_id=p.id))
                     AND p.status NOT IN ('cancelled','completed','failed')""",
                (f"{source}:{task_id}", request_id, request_id),
            ).fetchone()

    def _import_task_file(self, task: Any, attempt: sqlite3.Row) -> None:
        paths = list(getattr(task, "library_paths", []) or [])
        if not paths and getattr(task, "download_path", None):
            paths = [task.download_path]
        if not paths:
            raise RejectedImportError("Completed download provided no file")
        profile = json.loads(attempt["profile_snapshot_json"])
        formats = tuple(
            str(fmt).lower()
            for fmt in (profile.get("allowed_formats") or profile.get("formats") or ["epub"])
        )
        chosen = str(attempt["file_format"] or "").lower()
        if chosen in formats or (attempt["selected_at"] and chosen):
            formats = (chosen, *(fmt for fmt in formats if fmt != chosen))
        limit = profile.get("max_size_bytes")
        path = select_downloaded_file(
            paths,
            root=self._files.storage_root,
            title=attempt["title"],
            formats=formats,
            max_size_bytes=limit,
        )
        self._catalog.publish_and_register_imported_file(
            book_id=attempt["book_id"],
            file_store=self._files,
            source_path=path,
            source_roots=(self._files.storage_root,),
            release_source=str(getattr(task, "source", "")),
            content_type=attempt["content_type"],
            request_attempt_id=attempt["id"],
            max_size_bytes=limit,
        )

    def _apply_kobo_intent(self, payload: dict[str, Any]) -> None:
        row = self._delivery(payload)
        if row is None:
            return
        if self._kobo_fulfilment is None:
            raise RuntimeError("Kobo fulfilment unavailable")
        self._kobo_fulfilment(row["user_id"], row["book_id"], row["fulfilled_file_id"])

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            with suppress(OSError, RuntimeError, ValueError, sqlite3.Error):
                self._scheduler.run_once()
            self._stop_event.wait(self._poll_interval)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn


def _candidate_protocol(protocol: object) -> str:
    normalized = str(protocol or "direct").casefold()
    return {
        "http": "direct",
        "https": "direct",
        "dcc": "direct",
        "nzb": "usenet",
    }.get(normalized, normalized)


def classify_terminal_failure(task: Any) -> FailureCode:
    """Classify coordinator errors into durable fallback policy buckets."""
    details = " ".join(
        str(value or "")
        for value in (
            getattr(task, "last_error_type", None),
            getattr(task, "last_error_message", None),
            getattr(task, "status_message", None),
        )
    ).casefold()
    rules: tuple[tuple[tuple[str, ...], FailureCode], ...] = (
        (("password protected", "encrypted archive"), FailureCode.PASSWORD_PROTECTED),
        (("executable payload", "unsafe executable"), FailureCode.EXECUTABLE_CONTENT),
        (("wrong content", "unexpected content"), FailureCode.WRONG_CONTENT),
        (("not found", "404"), FailureCode.NOT_FOUND),
        (("corrupt", "crc", "bad zip", "invalid archive"), FailureCode.CORRUPT),
        (("timeout", "timed out"), FailureCode.TIMEOUT),
        (("unauthorized", "forbidden", "credential", "401", "403"), FailureCode.CREDENTIALS),
        (("no space", "disk full", "permission denied", "storage"), FailureCode.STORAGE),
        (("not configured", "configuration"), FailureCode.CONFIGURATION),
        (("network", "connection", "dns", "socket"), FailureCode.NETWORK),
    )
    for needles, code in rules:
        if any(needle in details for needle in needles):
            return code
    return FailureCode.UNKNOWN
