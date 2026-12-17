"""Schema for our Phase 1 data (decision 012, docs/design/data-model-2026-12-03.md).

Kept out of `db.py` so taking QH's later changes by hand stays small. `db.migrate`
calls `migrate_msop` once, at its end. Every step is idempotent. New "required"
columns are nullable or defaulted here; the server enforces "required".
"""

import logging
import sqlite3

from app import db

ADDED_COLUMNS = [
    ("person", "password_hash", "TEXT NOT NULL DEFAULT ''"),
    ("person", "is_manager", "INTEGER NOT NULL DEFAULT 0 CHECK (is_manager IN (0, 1))"),
    ("person", "is_admin", "INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))"),
    ("person", "disabled", "INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1))"),
    # Bumped on sign-out, password change and disable; a cookie carrying an older
    # number is refused (audit I1).
    ("person", "session_version", "INTEGER NOT NULL DEFAULT 0"),
    # Decision 027: the Keycloak username the admin types, and Keycloak's stable `sub`,
    # stored on first SSO sign-in. Never exported, never shown (the sub).
    ("person", "sso_username", "TEXT NOT NULL DEFAULT ''"),
    ("person", "sso_subject", "TEXT"),
    ("project", "end_goal", "TEXT NOT NULL DEFAULT ''"),
    ("project", "problem_statement", "TEXT NOT NULL DEFAULT ''"),
    ("project", "account_id", "INTEGER REFERENCES account(id)"),
    ("project", "first_expected_end", "TEXT"),
    ("project", "expected_end", "TEXT"),
    ("project", "actual_end", "TEXT"),
    ("project", "blocked_reason", "TEXT NOT NULL DEFAULT ''"),
    # Why a Delayed project is late; shown only while it is Delayed (decision 026).
    ("project", "delay_reason", "TEXT NOT NULL DEFAULT ''"),
    ("project", "cancelled_on", "TEXT"),
    ("project", "cancel_reason", "TEXT NOT NULL DEFAULT ''"),
    ("project", "last_activity_on", "TEXT"),
    ("phase", "end_date", "TEXT"),
    # Every milestone belongs to a phase (decision 026). NULL = from before; shown under
    # "Not in a phase". A phase removed behind our back leaves its milestones loose.
    ("milestone", "phase_id", "INTEGER REFERENCES phase(id) ON DELETE SET NULL"),
]

TABLES = """
CREATE TABLE IF NOT EXISTS account (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

-- One logo per account (decision 029). Kept when the account is renamed or retired.
CREATE TABLE IF NOT EXISTS account_logo (
    account_id INTEGER PRIMARY KEY REFERENCES account(id) ON DELETE CASCADE,
    mime       TEXT NOT NULL CHECK (mime IN ('image/png','image/jpeg','image/webp')),
    data       BLOB NOT NULL,
    updated_at TEXT NOT NULL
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


# Decision 023 (KX's 9 Dec feedback). Kept apart from TABLES so a test can build the
# database as it was before and prove the migration.
TABLES_V2 = """
-- One row per issue: four boxes and an "achieved" tick (decision 023).
CREATE TABLE IF NOT EXISTS project_state_row (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id       INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    position         INTEGER NOT NULL DEFAULT 0,
    current_state    TEXT NOT NULL DEFAULT '',
    negative_effects TEXT NOT NULL DEFAULT '',
    desired_state    TEXT NOT NULL DEFAULT '',
    business_outcomes TEXT NOT NULL DEFAULT '',
    achieved         INTEGER NOT NULL DEFAULT 0 CHECK (achieved IN (0, 1)),
    achieved_on      TEXT
);

-- Small named texts. One key so far: update_standard.
-- Wordings a supervisor can add to a project as a target in one step. A target copies the
-- wording and keeps no link to its template.
CREATE TABLE IF NOT EXISTS target_template (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT ''
);

-- Wordings a supervisor can add to a project as a new Current and desired state row, in one
-- step (decision 024). A row copies the four boxes and keeps no link to its template.
CREATE TABLE IF NOT EXISTS state_row_template (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    current_state     TEXT NOT NULL DEFAULT '',
    negative_effects  TEXT NOT NULL DEFAULT '',
    desired_state     TEXT NOT NULL DEFAULT '',
    business_outcomes TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL DEFAULT ''
);

-- Display names for the fixed statuses and assessments. A row exists only for a name
-- that differs from its default (decision 023: lists, not rules).
CREATE TABLE IF NOT EXISTS label (
    kind TEXT NOT NULL CHECK (kind IN ('status', 'assessment')),
    key  TEXT NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);

CREATE TABLE IF NOT EXISTS setting (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_by INTEGER REFERENCES person(id),
    updated_at TEXT
);
"""

ADDED_COLUMNS_V2 = [
    ("project", "last_activity_by", "INTEGER REFERENCES person(id)"),
    # Retire instead of delete: an old project keeps its account (decision 023).
    ("account", "retired", "INTEGER NOT NULL DEFAULT 0 CHECK (retired IN (0, 1))"),
    ("account", "created_at", "TEXT"),
    # Set when the author edits a comment; the list shows "(edited)" (decision 024).
    ("comment", "edited_at", "TEXT"),
]


STATE_ROWS_MARKER = "state_rows_filled"


def _state_rows_from_old_fields(connection):
    """Problem statement becomes Current state, End goal becomes Desired state, of the
    project's first row. The old columns stay, unread, until after deploy."""
    connection.execute(
        "INSERT INTO project_state_row (project_id, position, current_state, desired_state)"
        " SELECT id, 1, TRIM(problem_statement), TRIM(end_goal) FROM project"
        " WHERE TRIM(problem_statement) <> '' OR TRIM(end_goal) <> ''")


def _merge_duplicate_accounts(connection):
    """Accounts that differ only by case or surrounding spaces become one. The spelling with
    the most projects stays (a tie: the first created), trimmed, and the others' projects
    move to it. Spaces inside a name still count. Safe to run again."""
    groups = {}
    for row in connection.execute(
            "SELECT account.id, account.name, account.retired,"
            " (SELECT COUNT(*) FROM project WHERE project.account_id = account.id) AS n"
            " FROM account ORDER BY account.id"):
        groups.setdefault(row["name"].strip().lower(), []).append(row)
    for rows in groups.values():
        if len(rows) < 2:
            continue
        keeper = max(rows, key=lambda r: (r["n"], -r["id"]))
        for other in rows:
            if other["id"] == keeper["id"]:
                continue
            connection.execute("UPDATE project SET account_id = ? WHERE account_id = ?",
                               (keeper["id"], other["id"]))
            connection.execute("DELETE FROM account WHERE id = ?", (other["id"],))
        connection.execute(
            "UPDATE account SET name = ?, retired = ? WHERE id = ?",
            (keeper["name"].strip(), min(r["retired"] for r in rows), keeper["id"]))


def _sso_username_index(connection):
    """One person per Keycloak username, ignoring case (T-092 N3). If rows already share a name
    the index cannot be built: log that (no names) and carry on, so the app still starts. The
    sign-in refuses such names as "unknown" until the admin fixes the duplicates."""
    try:
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_person_sso_username "
                           "ON person(lower(sso_username)) WHERE sso_username != ''")
    except sqlite3.IntegrityError:
        logging.getLogger("uvicorn.error").warning(
            "Could not create idx_person_sso_username: two people share a Keycloak username. "
            "Fix the duplicates on the People page; the index is added on the next start.")


def migrate_msop(connection):
    # Tables first: project.account_id references account.
    connection.executescript(TABLES)
    for table, column, definition in ADDED_COLUMNS:
        if column not in db.columns_of(connection, table):
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_person_sso_subject "
                       "ON person(sso_subject) WHERE sso_subject IS NOT NULL")
    _sso_username_index(connection)
    connection.executescript(TABLES_V2)
    for table, column, definition in ADDED_COLUMNS_V2:
        if column not in db.columns_of(connection, table):
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    # The fill happens once. The marker is written in the same transaction as the INSERT, so
    # a stop in between leaves no marker and the next start fills (T-083 N7), and a row someone
    # deletes later never comes back. A database that already has rows only gets the marker.
    if connection.execute("SELECT 1 FROM setting WHERE key = ?", (STATE_ROWS_MARKER,)).fetchone() is None:
        if connection.execute("SELECT 1 FROM project_state_row LIMIT 1").fetchone() is None:
            _state_rows_from_old_fields(connection)
        connection.execute("INSERT INTO setting (key, value) VALUES (?, '1')", (STATE_ROWS_MARKER,))
    _merge_duplicate_accounts(connection)
