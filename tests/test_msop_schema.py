"""Schema for our Phase 1 data (decision 012, data model sections 1-2)."""

import sqlite3

import pytest

from app import db

NEW_COLUMNS = {
    "person": {"password_hash", "is_manager", "is_admin", "disabled",
               "sso_username", "sso_subject"},
    "project": {"end_goal", "problem_statement", "account_id",
                "first_expected_end", "expected_end", "actual_end",
                "blocked_reason", "cancelled_on", "cancel_reason",
                "last_activity_on"},
    "phase": {"end_date"},
}

NEW_TABLES = {
    "account": {"id", "name"},
    "project_assignment": {"id", "project_id", "person_id", "role"},
    "project_stakeholder": {"id", "project_id", "name"},
    "expectation": {"id", "project_id", "text", "state", "kx_comment",
                    "assessed_on", "sort_order"},
    "end_date_change": {"id", "project_id", "changed_by", "changed_at",
                        "from_date", "to_date", "reason"},
    "comment": {"id", "project_id", "author_id", "created_at", "body"},
    "alert": {"id", "kind", "project_id", "milestone_id",
              "end_date_change_id", "dedupe_key", "raised_on", "resolved_on"},
    "alert_read": {"alert_id", "person_id", "read_on"},
}


PROJECT_SQL = ("INSERT INTO project (name, start_date, created_at, updated_at) "
               "VALUES ('P', '2026-09-01', 't', 't')")


@pytest.fixture
def conn(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    db.init_db()
    connection = db.connect()
    yield connection
    connection.close()
    db.set_db_path(db.DEFAULT_DB_PATH)


def snapshot(connection):
    tables = [r["name"] for r in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    return {t: db.columns_of(connection, t) for t in tables}


def test_fresh_db_has_msop_tables(conn):
    for table, columns in NEW_TABLES.items():
        assert columns <= db.columns_of(conn, table), table
    for table, columns in NEW_COLUMNS.items():
        assert columns <= db.columns_of(conn, table), table


def test_migrate_is_idempotent(conn):
    before = snapshot(conn)
    db.migrate(conn)
    db.migrate(conn)
    assert snapshot(conn) == before


def test_upgrades_a_plain_qh_db(tmp_path):
    connection = sqlite3.connect(str(tmp_path / "old.db"))
    connection.row_factory = sqlite3.Row
    connection.executescript(db.SCHEMA)
    connection.execute("INSERT INTO project (name, start_date, created_at, updated_at) "
        "VALUES ('Old project', '2026-09-01', 't', 't')")
    connection.execute("INSERT INTO person (handle) VALUES ('ann')")
    connection.commit()
    db.migrate(connection)
    for table, columns in NEW_COLUMNS.items():
        assert columns <= db.columns_of(connection, table), table
    for table in NEW_TABLES:
        assert db.table_exists(connection, table), table
    assert connection.execute(
        "SELECT name FROM project").fetchone()["name"] == "Old project"
    assert connection.execute(
        "SELECT handle FROM person").fetchone()["handle"] == "ann"
    connection.close()


def seed_project_and_people(conn):
    conn.execute(PROJECT_SQL)
    conn.execute("INSERT INTO person (handle) VALUES ('ann')")
    conn.execute("INSERT INTO person (handle) VALUES ('bob')")
    conn.execute("INSERT INTO person (handle) VALUES ('cy')")


def test_one_lead_per_project(conn):
    seed_project_and_people(conn)
    conn.execute("INSERT INTO project_assignment (project_id, person_id, role) "
                 "VALUES (1, 1, 'lead')")
    conn.execute("INSERT INTO project_assignment (project_id, person_id, role) "
                 "VALUES (1, 3, 'tester')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO project_assignment "
                     "(project_id, person_id, role) VALUES (1, 2, 'lead')")


def test_one_row_per_person_per_project(conn):
    seed_project_and_people(conn)
    conn.execute("INSERT INTO project_assignment (project_id, person_id, role) "
                 "VALUES (1, 1, 'dev')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO project_assignment "
                     "(project_id, person_id, role) VALUES (1, 1, 'qa')")


def test_account_name_unique_ignoring_case(conn):
    conn.execute("INSERT INTO account (name) VALUES ('ABMB')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO account (name) VALUES ('abmb')")


def test_alert_dedupe_key_unique(conn):
    conn.execute(PROJECT_SQL)
    sql = ("INSERT INTO alert (kind, project_id, dedupe_key, raised_on) "
           "VALUES ('delayed', 1, 'delayed:1:2026-11-02', '2026-11-03')")
    conn.execute(sql)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql)


def test_end_date_change_needs_a_reason(conn):
    seed_project_and_people(conn)
    sql = ("INSERT INTO end_date_change (project_id, changed_by, changed_at, "
           "from_date, to_date, reason) VALUES (1, 1, '2026-11-01', "
           "'2026-11-02', '2026-11-09', ?)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, ("   ",))
    conn.execute(sql, ("Vendor delay",))


def test_assignments_deleted_with_project(conn):
    conn.execute("PRAGMA foreign_keys = ON")
    seed_project_and_people(conn)
    conn.execute("INSERT INTO project_assignment (project_id, person_id, role) "
                 "VALUES (1, 1, 'lead')")
    conn.execute("DELETE FROM project WHERE id = 1")
    assert conn.execute(
        "SELECT COUNT(*) FROM project_assignment").fetchone()[0] == 0
