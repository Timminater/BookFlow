"""Additive data for personal selections, feedback and delivery receipts."""

READING_FEATURES_SQL = """
CREATE TABLE smart_shelves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    filters TEXT NOT NULL,
    kobo INTEGER NOT NULL CHECK(kobo IN (0,1)),
    version INTEGER NOT NULL DEFAULT 1,
    UNIQUE(user_id, name)
);
CREATE TABLE dismissed_series (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id,book_id)
);
CREATE TABLE book_file_feedback (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_id INTEGER NOT NULL REFERENCES book_files(id) ON DELETE CASCADE,
    reason TEXT NOT NULL CHECK(reason IN ('open','metadata','kobo')),
    reported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT,
    PRIMARY KEY(user_id,file_id,reason)
);
CREATE TABLE push_receipts (
    subscription_id INTEGER NOT NULL REFERENCES push_subscriptions(id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(subscription_id,event_id)
);
CREATE TABLE epub_inspections (
    file_id INTEGER PRIMARY KEY REFERENCES book_files(id) ON DELETE CASCADE,
    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    result TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""
