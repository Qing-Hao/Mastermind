"""Schema for our Phase 1 data (decision 012, docs/design/data-model-2026-12-03.md).

Kept out of `db.py` so taking QH's later changes by hand stays small. `db.migrate`
calls `migrate_msop` once, at its end. Every step is idempotent. New "required"
columns are nullable or defaulted here; the server enforces "required".
"""

from app import db

ADDED_COLUMNS = [
    ("person", "password_hash", "TEXT NOT NULL DEFAULT ''"),
    ("person", "is_manager", "INTEGER NOT NULL DEFAULT 0 CHECK (is_manager IN (0, 1))"),
    ("person", "is_admin", "INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))"),
    ("person", "disabled", "INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1))"),
    # Bumped on sign-out, password change and disable; a cookie carrying an older
    # number is refused (audit I1).
    ("person", "session_version", "INTEGER NOT NULL DEFAULT 0"),
    ("project", "end_goal", "TEXT NOT NULL DEFAULT ''"),
    ("project", "problem_statement", "TEXT NOT NULL DEFAULT ''"),
    ("project", "account_id", "INTEGER REFERENCES account(id)"),
    ("project", "first_expected_end", "TEXT"),
    ("project", "expected_end", "TEXT"),
    ("project", "actual_end", "TEXT"),
    ("project", "blocked_reason", "TEXT NOT NULL DEFAULT ''"),
    ("project", "cancelled_on", "TEXT"),
    ("project", "cancel_reason", "TEXT NOT NULL DEFAULT ''"),
    ("project", "last_activity_on", "TEXT"),
    ("phase", "end_date", "TEXT"),
]

TABLES = """
CREATE TABLE IF NOT EXISTS account (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS project_assignment (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    person_id  INTEGER NOT NULL REFERENCES person(id),
    role       TEXT NOT NULL,
    UNIQUE (project_id, person_id)
);

-- Exactly one Lead per project; the server keeps "at least one".
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_lead_per_project
    ON project_assignment(project_id) WHERE role = 'lead';

CREATE TABLE IF NOT EXISTS project_stakeholder (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    UNIQUE (project_id, name COLLATE NOCASE)
);

CREATE TABLE IF NOT EXISTS expectation (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'not_assessed'
                CHECK (state IN ('met', 'not_met', 'not_assessed')),
    kx_comment  TEXT NOT NULL DEFAULT '',
    assessed_on TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS end_date_change (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    changed_by INTEGER NOT NULL REFERENCES person(id),
    changed_at TEXT NOT NULL,
    from_date  TEXT NOT NULL,
    to_date    TEXT NOT NULL,
    reason     TEXT NOT NULL CHECK (length(trim(reason)) > 0)
);

CREATE TABLE IF NOT EXISTS comment (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    author_id  INTEGER NOT NULL REFERENCES person(id),
    created_at TEXT NOT NULL,
    body       TEXT NOT NULL CHECK (length(trim(body)) > 0)
);

CREATE TABLE IF NOT EXISTS alert (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    kind               TEXT NOT NULL
                       CHECK (kind IN ('delayed', 'milestone_late',
                                       'no_activity', 'end_moved')),
    project_id         INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    milestone_id       INTEGER REFERENCES milestone(id) ON DELETE CASCADE,
    end_date_change_id INTEGER REFERENCES end_date_change(id) ON DELETE CASCADE,
    dedupe_key         TEXT NOT NULL UNIQUE,
    raised_on          TEXT NOT NULL,
    resolved_on        TEXT
);

CREATE TABLE IF NOT EXISTS alert_read (
    alert_id  INTEGER NOT NULL REFERENCES alert(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES person(id),
    read_on   TEXT NOT NULL,
    PRIMARY KEY (alert_id, person_id)
);
"""


def migrate_msop(connection):
    # Tables first: project.account_id references account.
    connection.executescript(TABLES)
    for table, column, definition in ADDED_COLUMNS:
        if column not in db.columns_of(connection, table):
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
