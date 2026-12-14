"""Audit explicit BookFlow file downloads across web and Kobo routes."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from flask import current_app, request, session

if TYPE_CHECKING:
    from flask import Response

    from bookflow.core.user_db import UserDB


def audit_file_download(
    user_db: UserDB | None,
    response: Response,
    *,
    user_id: int,
    book_id: int,
    file_name: str,
    file_format: str | None,
    history_id: int | None = None,
) -> None:
    if user_db is None or user_id <= 0 or request.method != "GET":
        return
    # GETs that resume a transfer and cache revalidations do not start a new one.
    starts_transfer = response.status_code == 200 or (
        response.status_code == 206
        and response.headers.get("Content-Range", "").startswith("bytes 0-")
    )
    if not starts_transfer:
        return

    kobo_token_id = request.environ.get("bookflow.kobo_token_id")
    session_key = session.get("audit_session_key") if kobo_token_id is None else None
    try:
        user_db.record_file_download(
            user_id=user_id,
            book_id=book_id,
            history_id=history_id,
            source_ip=request.remote_addr or "unknown",
            user_agent=request.headers.get("User-Agent"),
            file_name=file_name,
            file_format=file_format,
            web_session_key=session_key if isinstance(session_key, str) else None,
            kobo_registration_id=request.environ.get("bookflow.kobo_registration"),
            kobo_token_id=kobo_token_id,
        )
    except OSError, RuntimeError, TypeError, ValueError, sqlite3.Error:
        # Audit failures should not interrupt an authorized download.
        current_app.logger.exception(
            "Failed to record file download audit for user=%s book=%s", user_id, book_id
        )
