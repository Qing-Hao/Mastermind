"""SQLite access for our own tables. People now; later tasks add to it.

Every function here returns people **without** `password_hash`. The only code
that sees the hash is `check_login` and `set_password`, and neither returns it.
"""

import base64
import contextvars
import json
import logging
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone

from app import db, msop_auth, msop_permissions, msop_rules


class DbPathError(ValueError):
    """MSOP_DB_PATH names something the app will not serve."""


def apply_env_db_path(environ=None):
    """Point storage at MSOP_DB_PATH when it is set (T-058). Returns the path, or None.

    Unset or blank leaves the default file alone. A relative path is refused (T-062
    N1): it would mean a different file for each working directory. The file served
    is logged. Run before `db.init_db`.
    """
    value = (environ if environ is not None else os.environ).get("MSOP_DB_PATH", "").strip()
    if not value:
        return None
    if not os.path.isabs(value):
        raise DbPathError(
            f"MSOP_DB_PATH must be an absolute path, got {value!r}. "
            "Use the full path of the database file.")
    db.set_db_path(value)
    logging.getLogger("uvicorn.error").info("Serving the database file %s", value)
    return value


def apply_db_argument(value):
    """`--db PATH` of the admin and seed commands: the same rule and wording as
    MSOP_DB_PATH (T-069 N6). Returns the path."""
    if not os.path.isabs(value):
        raise DbPathError(
            f"--db must be an absolute path, got {value!r}. "
            "Use the full path of the database file.")
    db.set_db_path(value)
    return value


PUBLIC_COLUMNS = ("id, handle, display_name, is_manager, is_admin, disabled,"
                  " password_hash != '' AS has_password")
# Decision 027: the admin's People page also sees the Keycloak username and whether it is
# linked yet. The `sub` itself is never returned by anything.
ADMIN_COLUMNS = PUBLIC_COLUMNS + ", sso_username, sso_subject IS NOT NULL AS sso_linked"
MAX_SSO_USERNAME = 200
SSO_USERNAME_INDEX = "idx_person_sso_username"


class PersonError(ValueError):
    """A person change that is refused. `field` names what to fix."""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


class DuplicateHandle(PersonError):
    pass


class DuplicateSsoUsername(PersonError):
    pass


def clean_sso_username(value):
    """The Keycloak username as stored: trimmed, at most MAX_SSO_USERNAME, no control characters."""
    value = (value or "").strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise PersonError("sso_username", "sso_username must not contain control characters")
    if len(value) > MAX_SSO_USERNAME:
        raise PersonError("sso_username",
                          f"sso_username must be at most {MAX_SSO_USERNAME} characters")
    return value


def _username_taken(connection, username, except_id=None):
    if not username:
        return False
    row = connection.execute(
        "SELECT id FROM person WHERE sso_username = ? COLLATE NOCASE AND id IS NOT ?",
        (username, except_id)).fetchone()
    return row is not None


def _public(row):
    if row is None:
        return None
    person = dict(row)
    for key in ("is_manager", "is_admin", "disabled", "has_password", "sso_linked"):
        if key in person:
            person[key] = bool(person[key])
    return person


def _check_password(password):
    if len(password) < msop_auth.MIN_PASSWORD_LENGTH:
        raise PersonError(
            "password",
            f"password must be at least {msop_auth.MIN_PASSWORD_LENGTH} characters")


def create_person(handle, display_name, password, is_manager=False, is_admin=False,
                  sso_username="", author=""):
    handle = (handle or "").strip()
    sso_username = clean_sso_username(sso_username)
    if not handle or any(ch.isspace() for ch in handle):
        raise PersonError("handle", "handle is required and has no spaces")
    _check_password(password)
    try:
        with db.connect() as connection:
            if _username_taken(connection, sso_username):
                raise DuplicateSsoUsername(
                    "sso_username", f"sso_username '{sso_username}' is already used")
            cursor = connection.execute(
                "INSERT INTO person (handle, display_name, password_hash, "
                "is_manager, is_admin, sso_username) VALUES (?, ?, ?, ?, ?, ?)",
                (handle, (display_name or "").strip(),
                 msop_auth.hash_password(password), int(is_manager), int(is_admin),
                 sso_username))
            person_id = cursor.lastrowid
            db.record_version(connection, "person", person_id,
                              [("sso_username", "", sso_username)] if sso_username else [],
                              author)
    except sqlite3.IntegrityError as error:
        if SSO_USERNAME_INDEX in str(error):     # a race past the check above (T-092 N3)
            raise DuplicateSsoUsername(
                "sso_username", f"sso_username '{sso_username}' is already used")
        raise DuplicateHandle("handle", f"handle '{handle}' is already taken")
    return get_person(person_id, with_sso=True)


def get_person(person_id, with_sso=False):
    with db.connect() as connection:
        row = connection.execute(
            f"SELECT {ADMIN_COLUMNS if with_sso else PUBLIC_COLUMNS} FROM person WHERE id = ?",
            (person_id,)).fetchone()
    return _public(row)


def find_by_handle(handle):
    with db.connect() as connection:
        row = connection.execute(
            f"SELECT {PUBLIC_COLUMNS} FROM person WHERE handle = ?",
            ((handle or "").strip(),)).fetchone()
    return _public(row)


# Verified against when the handle is unknown, so a miss takes as long as a hit.
_DUMMY_HASH = msop_auth.hash_password("not-a-real-password")


def check_login_state(handle, password):
    """("ok", person), ("disabled", None) or ("wrong", None). "disabled" only when the
    handle and password are both right (decision 022), so nobody can learn that a
    handle exists without knowing its password."""
    with db.connect() as connection:
        row = connection.execute(
            f"SELECT {PUBLIC_COLUMNS}, password_hash FROM person WHERE handle = ?",
            ((handle or "").strip(),)).fetchone()
    # A missing row or an empty stored hash still costs a full check, so timing
    # does not tell "no such handle" from "row without a password".
    stored = row["password_hash"] if row and row["password_hash"] else _DUMMY_HASH
    matches = msop_auth.verify_password(password or "", stored)
    if row is None or not row["password_hash"] or not matches:
        return "wrong", None
    if row["disabled"]:
        return "disabled", None
    return "ok", _public({key: row[key] for key in row.keys()
                          if key not in ("password_hash", "session_version")})


def check_login(handle, password):
    """The person when handle and password match and they may sign in, else None."""
    return check_login_state(handle, password)[1]


def session_version(person_id):
    with db.connect() as connection:
        row = connection.execute(
            "SELECT session_version FROM person WHERE id = ?", (person_id,)).fetchone()
    return row[0] if row else None


def end_sessions(person_id):
    """Every cookie issued so far for this person stops working."""
    with db.connect() as connection:
        connection.execute(
            "UPDATE person SET session_version = session_version + 1 WHERE id = ?",
            (person_id,))


def has_account(person):
    """Signed-in-able: not disabled, and a password is set."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT password_hash, disabled FROM person WHERE id = ?",
            (person["id"],)).fetchone()
    return bool(row and row["password_hash"] != "" and not row["disabled"])


def verify_current(person_id, password):
    with db.connect() as connection:
        row = connection.execute(
            "SELECT password_hash FROM person WHERE id = ?", (person_id,)).fetchone()
    return bool(row) and msop_auth.verify_password(password or "", row["password_hash"])


def set_password(person_id, password):
    _check_password(password)
    with db.connect() as connection:
        connection.execute(
            "UPDATE person SET password_hash = ?, session_version = session_version + 1"
            " WHERE id = ?", (msop_auth.hash_password(password), person_id))


def set_disabled(person_id, disabled):
    with db.connect() as connection:
        connection.execute(
            "UPDATE person SET disabled = ?, session_version = session_version + 1"
            " WHERE id = ?", (int(disabled), person_id))


class LastAdmin(PersonError):
    pass


def change_person(person_id, display_name=None, is_manager=None, is_admin=None,
                  disabled=None, password=None, sso_username=None, author=""):
    """Every change to one person in one `BEGIN IMMEDIATE` transaction, so two admins
    cannot disable each other at the same moment (T-076 N10). The last enabled admin
    cannot lose admin: raises LastAdmin. Returns False when there is no such person."""
    if password is not None:
        _check_password(password)
        new_hash = msop_auth.hash_password(password)
    if sso_username is not None:
        sso_username = clean_sso_username(sso_username)
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT is_admin, disabled, password_hash, sso_username FROM person WHERE id = ?",
            (person_id,)).fetchone()
        if row is None:
            return False
        losing = row["is_admin"] and not row["disabled"] and row["password_hash"] != "" and (
            is_admin is False or disabled is True)
        if losing and connection.execute(
                "SELECT COUNT(*) FROM person WHERE is_admin = 1 AND disabled = 0 "
                "AND password_hash != ''").fetchone()[0] <= 1:
            raise LastAdmin("is_admin", "There must be at least one enabled admin.")
        sets, values = [], []
        for column, value in (("display_name", None if display_name is None
                               else display_name.strip()),
                              ("is_manager", None if is_manager is None else int(is_manager)),
                              ("is_admin", None if is_admin is None else int(is_admin)),
                              ("disabled", None if disabled is None else int(disabled))):
            if value is not None:
                sets.append(f"{column} = ?")
                values.append(value)
        if password is not None:
            sets.append("password_hash = ?")
            values.append(new_hash)
        if sso_username is not None and sso_username != row["sso_username"]:
            if _username_taken(connection, sso_username, except_id=person_id):
                raise DuplicateSsoUsername(
                    "sso_username", f"sso_username '{sso_username}' is already used")
            sets.append("sso_username = ?")
            values.append(sso_username)
            # A new name means a different Keycloak account may be meant: link again. A change
            # of letter case alone is the same name (matching ignores case): keep the link.
            if sso_username.lower() != row["sso_username"].lower():
                sets.append("sso_subject = NULL")
            db.record_version(connection, "person", person_id,
                              [("sso_username", row["sso_username"], sso_username)], author)
        if password is not None or disabled is not None:
            sets.append("session_version = session_version + 1")
        if sets:
            try:
                connection.execute(f"UPDATE person SET {', '.join(sets)} WHERE id = ?",
                                   (*values, person_id))
            except sqlite3.IntegrityError as error:
                if SSO_USERNAME_INDEX not in str(error):
                    raise
                raise DuplicateSsoUsername(
                    "sso_username", f"sso_username '{sso_username}' is already used")
    return True


def match_sso_person(subject, username):
    """Who a Keycloak sign-in is (decision 027): ("ok", person), or (reason, None) with
    reason "unknown", "disabled" or "linked". One `BEGIN IMMEDIATE` transaction, so two
    sign-ins cannot both claim one row.

    The `sub` comes first. Failing that, `username` against `sso_username` (case-insensitive)
    on a row with no `sub` yet, which then stores it. A row already holding another `sub`,
    a disabled person and a row with no password (it cannot hold a session) are refused.
    """
    username = (username or "").strip()
    if not subject:
        return "unknown", None
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT id, disabled, password_hash, sso_subject FROM person WHERE sso_subject = ?",
            (subject,)).fetchone()
        if row is None and username:
            rows = connection.execute(
                "SELECT id, disabled, password_hash, sso_subject FROM person "
                "WHERE sso_username = ? COLLATE NOCASE", (username,)).fetchall()
            if len(rows) != 1:
                return "unknown", None
            row = rows[0]
            if not row["disabled"] and row["password_hash"] != "":
                if row["sso_subject"] is not None:
                    return "linked", None
                connection.execute("UPDATE person SET sso_subject = ? WHERE id = ?",
                                   (subject, row["id"]))
        if row is None or row["password_hash"] == "":
            return "unknown", None
        if row["disabled"]:
            return "disabled", None
        person_id = row["id"]
    return "ok", get_person(person_id)


def list_people(include_disabled=False, with_sso=False):
    """People with an account (a password and not disabled), or everyone."""
    where = "" if include_disabled else "WHERE password_hash != '' AND disabled = 0"
    with db.connect() as connection:
        rows = connection.execute(
            f"SELECT {ADMIN_COLUMNS if with_sso else PUBLIC_COLUMNS} FROM person {where} "
            "ORDER BY display_name COLLATE NOCASE, handle COLLATE NOCASE").fetchall()
    return [_public(row) for row in rows]


# --- who may edit what (Task 3) ---------------------------------------------

# entity -> SQL giving the owning project's id for one row id.
_PROJECT_OF = {
    "project": "SELECT id FROM project WHERE id = ?",
    "phase": "SELECT project_id FROM phase WHERE id = ?",
    "milestone": "SELECT project_id FROM milestone WHERE id = ?",
    "deliverable": ("SELECT phase.project_id FROM deliverable"
                    " JOIN phase ON phase.id = deliverable.phase_id"
                    " WHERE deliverable.id = ?"),
    "expectation": "SELECT project_id FROM expectation WHERE id = ?",
    "comment": "SELECT project_id FROM comment WHERE id = ?",
    "state_row": "SELECT project_id FROM project_state_row WHERE id = ?",
    "dependency": ("SELECT successor_project_id FROM project_dependency"
                   " WHERE id = ?"),
}


def project_id_of(entity, entity_id):
    """The project a row belongs to, or None when the row does not exist."""
    with db.connect() as connection:
        row = connection.execute(_PROJECT_OF[entity], (entity_id,)).fetchone()
    return row[0] if row else None


def project_exists(project_id):
    with db.connect() as connection:
        return connection.execute(
            "SELECT 1 FROM project WHERE id = ?", (project_id,)).fetchone() is not None


def assignee_ids(project_id):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT person_id FROM project_assignment WHERE project_id = ?",
            (project_id,)).fetchall()
    return {row[0] for row in rows}


def lead_id(project_id):
    with db.connect() as connection:
        row = connection.execute(
            "SELECT person_id FROM project_assignment"
            " WHERE project_id = ? AND role = 'lead'", (project_id,)).fetchone()
    return row[0] if row else None


# --- projects, assignments, accounts, stakeholders (Task 4) ------------------

class ProjectError(ValueError):
    """A project change that is refused. `field` names what to fix; `status`
    is the HTTP status the route answers with."""

    def __init__(self, field, message, status=422):
        super().__init__(message)
        self.field = field
        self.status = status


STALE_MESSAGE = ("Someone else changed this while you had it open. "
                 "The page has been refreshed; check it and try again.")


def account_names(prefix):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT name FROM account WHERE name LIKE ? ESCAPE '\\' "
            "ORDER BY name COLLATE NOCASE",
            (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
             + "%",)).fetchall()
    return [row["name"] for row in rows]


# Who is making the request in progress, set where the signed-in person is read. A write
# made with nobody set (a test calling the store, a script) leaves "last updated by" as it was.
ACTOR = contextvars.ContextVar("msop_actor", default=None)


def touch_activity(project_id, at, connection=None):
    """`at` is the server's local date (`date.today()`), never a UTC time.
    Pass `connection` to make the stamp part of the caller's transaction. The signed-in
    person, when there is one, is stored too: "Last updated <date> by <name>"."""
    if connection is not None:
        connection.execute(
            "UPDATE project SET last_activity_on = ?,"
            " last_activity_by = COALESCE(?, last_activity_by) WHERE id = ?",
            (at.isoformat(), ACTOR.get(), project_id))
        return
    with db.connect() as own:
        touch_activity(project_id, at, own)


def _check_assignable(connection, person_id, field="person_id"):
    row = connection.execute(
        "SELECT password_hash, disabled FROM person WHERE id = ?",
        (person_id,)).fetchone()
    if row is None or row["password_hash"] == "" or row["disabled"]:
        raise ProjectError(
            field, f"{field}: person {person_id} has no active account")


def _account_id(connection, name):
    name = (name or "").strip()
    if not name:
        return None
    row = connection.execute(
        "SELECT id FROM account WHERE name = ?", (name,)).fetchone()
    if row:
        return row["id"]
    return connection.execute(
        "INSERT INTO account (name) VALUES (?)", (name,)).lastrowid


def _check_dates(start_date, expected_end):
    if expected_end < start_date:  # ISO dates compare as text
        raise ProjectError("expected_end",
                           "expected_end: must be on or after start_date")


def create_project(name, lead_id, start_date, expected_end, account_name="",
                   goal="", end_goal="", problem_statement="", at=None, author=""):
    _check_dates(start_date, expected_end)
    timestamp = db.now_iso()
    # One transaction: a failure part way leaves no project, account or Lead.
    with db.connect() as connection:
        _check_assignable(connection, lead_id, "lead_id")
        account_id = _account_id(connection, account_name)
        project_id = connection.execute(
            "INSERT INTO project (name, goal, start_date, stage, end_goal,"
            " problem_statement, account_id, first_expected_end, expected_end,"
            " created_at, updated_at)"
            " VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)",
            (name, goal, start_date, end_goal, problem_statement, account_id,
             expected_end, expected_end, timestamp, timestamp)).lastrowid
        connection.execute(
            "INSERT INTO project_assignment (project_id, person_id, role)"
            " VALUES (?, ?, 'lead')", (project_id, lead_id))
        db.record_version(connection, "project", project_id,
                          [(db.CREATED_FIELD, "", name or "")], author)
    touch_activity(project_id, at)
    return db.get_project(project_id)


def update_project(project_id, fields, at, author="", base=None, stakeholders=None,
                   stakeholders_base=None):
    """Details only. The expected end is not here: it changes with a reason (Task 7).
    One transaction: the columns, the trace and the activity stamp land together or
    not at all."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = dict(connection.execute(
            "SELECT * FROM project WHERE id = ?", (project_id,)).fetchone())
        if base:
            # What the form was loaded with (T-077 I2): a field that has moved since
            # is another person's newer edit, and is never overwritten silently.
            account = connection.execute(
                "SELECT name FROM account WHERE id = ?",
                (current["account_id"],)).fetchone()
            now = {**current, "account_name": account["name"] if account else ""}
            for key, loaded in base.items():
                if key in fields and (now.get(key) or "") != (loaded or ""):
                    raise ProjectError("base", STALE_MESSAGE, 409)
        if stakeholders is not None and stakeholders_base is not None:
            now_names = [r["name"] for r in connection.execute(
                "SELECT name FROM project_stakeholder WHERE project_id = ? ORDER BY id",
                (project_id,))]
            if now_names != stakeholders_base:   # checked before anything is written
                raise ProjectError("base", STALE_MESSAGE, 409)
        start_date = fields.get("start_date", current["start_date"])
        if current["expected_end"] and current["expected_end"] < start_date:
            raise ProjectError("start_date",
                               "start_date: must be on or before expected_end")
        if start_date > (current["start_date"] or ""):
            # Decision 019: moving the start later may not leave a phase before it.
            # A phase that was already early, with the start unchanged, is not our concern.
            early = connection.execute(
                "SELECT name FROM phase WHERE project_id = ? AND start_date != ''"
                " AND start_date < ? ORDER BY start_date, id LIMIT 1",
                (project_id, start_date)).fetchone()
            if early:
                raise ProjectError(
                    "start_date", f"start_date: the phase \"{early['name']}\" starts"
                    f" before {start_date}; change that phase first")
        updates = {k: fields[k] for k in ("name", "goal", "start_date", "end_goal",
                                          "problem_statement", "blocked_reason", "delay_reason")
                   if k in fields}
        if "account_name" in fields:
            updates["account_id"] = _account_id(connection, fields["account_name"])
        if updates:
            changes = db.changed_fields(current, updates, list(updates))
            # updated_at is bumped as db.update_project does (T-045 N6).
            connection.execute(
                f"UPDATE project SET {', '.join(f'{k} = ?' for k in updates)},"
                " updated_at = ? WHERE id = ?",
                (*updates.values(), db.now_iso(), project_id))
            db.record_version(connection, "project", project_id, changes, author)
        if stakeholders is not None:
            connection.execute(
                "DELETE FROM project_stakeholder WHERE project_id = ?", (project_id,))
            connection.executemany(
                "INSERT INTO project_stakeholder (project_id, name) VALUES (?, ?)",
                [(project_id, name) for name in _clean_names(stakeholders)])
        touch_activity(project_id, at, connection)
    return db.get_project(project_id)


def replace_assignments(project_id, rows, at, may_edit=None, base=None):
    """Swap the whole list in one transaction. Exactly one Lead, else 409."""
    seen = set()
    for row in rows:
        if row["person_id"] in seen:
            raise ProjectError("assignments",
                               "assignments: a person is listed twice", 422)
        seen.add(row["person_id"])
        if not (row["role"] or "").strip():
            raise ProjectError("assignments", "assignments: role is required", 422)
        if row["role"] != "lead" and row["role"].strip().lower() == "lead":
            raise ProjectError(
                "assignments", 'assignments: "lead" is reserved for the Lead', 422)
    leads = [row for row in rows if row["role"] == "lead"]
    if len(leads) != 1:
        raise ProjectError("assignments",
                           "assignments: a project needs exactly one Lead", 409)
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        # The Lead and the members are read here, inside the write, so a handover
        # that commits first is seen (decision 015: the right ends when it saves).
        found = connection.execute(
            "SELECT person_id, role FROM project_assignment WHERE project_id = ?",
            (project_id,)).fetchall()
        if base is not None and ({(r["person_id"], r["role"]) for r in found}
                                 != {(r["person_id"], r["role"]) for r in base}):
            raise ProjectError("base", STALE_MESSAGE, 409)
        on_project = {r["person_id"] for r in found}
        current_lead = next((r["person_id"] for r in found if r["role"] == "lead"), None)
        if may_edit is not None and not may_edit(current_lead):
            raise ProjectError("assignments", msop_permissions.REFUSED_PEOPLE, 403)
        # Decision 016: people already on the project are kept as they are (a
        # leaver stays). Only a newcomer, or a new Lead, needs an enabled account.
        for row in rows:
            newcomer = row["person_id"] not in on_project
            new_lead = row["role"] == "lead" and row["person_id"] != current_lead
            if newcomer or new_lead:
                _check_assignable(connection, row["person_id"])
        # The unique Lead index is checked row by row, so clear first; the
        # connection context makes the clear and the inserts one transaction.
        connection.execute(
            "DELETE FROM project_assignment WHERE project_id = ?", (project_id,))
        for row in rows:
            connection.execute(
                "INSERT INTO project_assignment (project_id, person_id, role)"
                " VALUES (?, ?, ?)", (project_id, row["person_id"], row["role"]))
    touch_activity(project_id, at)


def get_stakeholders(project_id):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT name FROM project_stakeholder WHERE project_id = ? ORDER BY id",
            (project_id,)).fetchall()
    return [row["name"] for row in rows]


def _clean_names(names):
    clean, seen = [], set()
    for name in names:
        name = (name or "").strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            clean.append(name)
    return clean


def replace_stakeholders(project_id, names, at, base=None):
    clean = _clean_names(names)
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if base is not None:
            now = [r["name"] for r in connection.execute(
                "SELECT name FROM project_stakeholder WHERE project_id = ? ORDER BY id",
                (project_id,))]
            if now != base:
                raise ProjectError("base", STALE_MESSAGE, 409)
        connection.execute(
            "DELETE FROM project_stakeholder WHERE project_id = ?", (project_id,))
        connection.executemany(
            "INSERT INTO project_stakeholder (project_id, name) VALUES (?, ?)",
            [(project_id, name) for name in clean])
    touch_activity(project_id, at)


def stakeholder_suggestions(project_id):
    """Distinct names used on other projects of the same account (or, with no
    account, on other projects with no account)."""
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT s.name FROM project_stakeholder s"
            " JOIN project p ON p.id = s.project_id"
            " WHERE s.project_id != ?1"
            " AND p.account_id IS (SELECT account_id FROM project WHERE id = ?1)"
            " GROUP BY s.name COLLATE NOCASE ORDER BY MIN(s.id)",
            (project_id,)).fetchall()
    return [row["name"] for row in rows]


# --- phases with end dates, and the project detail (Task 5) ------------------

def _phase_span(start_date, end_date):
    """`(start, end, weeks)` for a phase. Weeks are the days from start to end,
    both included, over 7, so QH's views still draw it (DM-3)."""
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ProjectError("end_date", "end_date: must be on or after start_date")
    return start_date, end_date, ((end - start).days + 1) / 7


def _check_phase_start(connection, project_id, start_date):
    """Decision 019: a phase may not start before its project. It may still end
    after the expected end (a delay the Gantt shows, not one we refuse). Called
    inside the write's own `BEGIN IMMEDIATE`, so a project start that moves at the
    same moment is seen (T-069 N4)."""
    row = connection.execute(
        "SELECT start_date FROM project WHERE id = ?", (project_id,)).fetchone()
    project_start = (row["start_date"] if row else "") or ""
    if project_start and start_date < project_start:
        raise ProjectError(
            "start_date", "start_date: a phase cannot start before the project "
            f"starts ({project_start})")


def create_phase(project_id, name, start_date, end_date, at, author=""):
    start_date, end_date, weeks = _phase_span(start_date, end_date)
    # One transaction, so a phase never exists without its end date.
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _check_phase_start(connection, project_id, start_date)
        order = db.next_plan_sort_order(connection, project_id)
        phase_id = connection.execute(
            "INSERT INTO phase (project_id, name, start_date, duration_weeks,"
            " effort_points, end_date, sort_order) VALUES (?, ?, ?, ?, 0, ?, ?)",
            (project_id, name, start_date, weeks, end_date, order)).lastrowid
        db.record_version(connection, "phase", phase_id,
                          [(db.CREATED_FIELD, "", name or "")], author)
    touch_activity(project_id, at)
    return db.get_phase(phase_id)


def update_phase(phase_id, name, start_date, end_date, at, author="", base=None):
    start_date, end_date, weeks = _phase_span(start_date, end_date)
    updates = {"name": name, "start_date": start_date, "duration_weeks": weeks,
               "end_date": end_date}
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        before = dict(connection.execute(
            "SELECT * FROM phase WHERE id = ?", (phase_id,)).fetchone())
        if base:
            # What the row was loaded with (T-079 N6): a moved field is someone's newer edit.
            for key, loaded in base.items():
                if key in ("name", "start_date", "end_date") \
                        and (before.get(key) or "") != (loaded or ""):
                    raise ProjectError("base", STALE_MESSAGE, 409)
        # An old phase that starts too early stays until it is edited; the edit must fix it.
        _check_phase_start(connection, before["project_id"], start_date)
        changes = db.changed_fields(before, updates, list(updates))
        connection.execute(
            f"UPDATE phase SET {', '.join(f'{k} = ?' for k in updates)} WHERE id = ?",
            (*updates.values(), phase_id))
        db.record_version(connection, "phase", phase_id, changes, author)
    touch_activity(project_id_of("phase", phase_id), at)
    return db.get_phase(phase_id)


# --- milestones under phases (decision 026) -----------------------------------------
# History for a milestone is written under the project, as `milestone:<id>:<what>`, so a
# delete does not wipe it (db.forget_many drops a milestone's own log). The phase name is
# written with it: "added" and "deleted" carry one `phase` line, a move carries old and new.

def _phase_of_project(connection, project_id, phase_id):
    """The phase row when it belongs to this project, else a 422."""
    row = None
    if isinstance(phase_id, int) and not isinstance(phase_id, bool) and 0 < phase_id < 2**62:
        row = connection.execute("SELECT id, name FROM phase WHERE id = ? AND project_id = ?",
                                 (phase_id, project_id)).fetchone()
    if row is None:
        raise ProjectError("phase_id", "phase_id: choose a phase of this project")
    return row


def _phase_name(connection, phase_id):
    row = connection.execute("SELECT name FROM phase WHERE id = ?", (phase_id,)).fetchone() \
        if phase_id else None
    return row["name"] if row else ""


def create_milestone(project_id, phase_id, name, target_date, at, author=""):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        phase = _phase_of_project(connection, project_id, phase_id)
        order = db.next_plan_sort_order(connection, project_id)
        milestone_id = connection.execute(
            "INSERT INTO milestone (project_id, phase_id, name, target_date, sort_order)"
            " VALUES (?, ?, ?, ?, ?)", (project_id, phase["id"], name, target_date, order)).lastrowid
        db.record_version(connection, "project", project_id,
                          [(f"milestone:{milestone_id}:added", "", name),
                           (f"milestone:{milestone_id}:phase", "", phase["name"])], author)
        touch_activity(project_id, at, connection)
    return db.get_milestone(milestone_id)


def update_milestone(milestone_id, fields, base, at, author=""):
    """name, target_date, phase_id, achieved. `base` is what the form was loaded with
    (text, as for the phase): a moved field is someone's newer edit, 409."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        before = connection.execute("SELECT * FROM milestone WHERE id = ?",
                                    (milestone_id,)).fetchone()
        if before is None:
            raise ProjectError("milestone", "No such milestone.", 404)
        before = dict(before)
        for key, loaded in (base or {}).items():
            if key in ("name", "target_date", "phase_id") \
                    and str(before.get(key) if before.get(key) is not None else "") != (loaded or ""):
                raise ProjectError("base", STALE_MESSAGE, 409)
        updates = dict(fields)
        if "phase_id" in updates:
            _phase_of_project(connection, before["project_id"], updates["phase_id"])
        if "achieved" in updates:
            updates["achieved"] = 1 if updates["achieved"] else 0
        project_id = before["project_id"]
        log = []
        for column, old, new in db.changed_fields(before, updates, list(updates)):
            if column == "phase_id":
                log.append((f"milestone:{milestone_id}:phase",
                            _phase_name(connection, before["phase_id"]),
                            _phase_name(connection, updates["phase_id"])))
            else:
                log.append((f"milestone:{milestone_id}:{column}", old, new))
        if updates:
            connection.execute(
                f"UPDATE milestone SET {', '.join(f'{k} = ?' for k in updates)} WHERE id = ?",
                (*updates.values(), milestone_id))
        db.record_version(connection, "project", project_id, log, author)
        touch_activity(project_id, at, connection)
    return db.get_milestone(milestone_id)


def _drop_milestone(connection, row, author):
    """Delete one milestone row on the caller's connection; the note keeps the phase name."""
    mid = row["id"]
    db.record_version(connection, "project", row["project_id"],
                      [(f"milestone:{mid}:deleted", row["name"], ""),
                       (f"milestone:{mid}:phase", _phase_name(connection, row["phase_id"]), "")],
                      author)
    db.forget_many(connection, "milestone", [mid])
    connection.execute("DELETE FROM milestone WHERE id = ?", (mid,))


def delete_milestone(milestone_id, at, author=""):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM milestone WHERE id = ?",
                                 (milestone_id,)).fetchone()
        if row is None:
            raise ProjectError("milestone", "No such milestone.", 404)
        _drop_milestone(connection, row, author)
        touch_activity(row["project_id"], at, connection)


def delete_phase(phase_id, at, author=""):
    """The phase goes with its tasks and its milestones, in one transaction. Returns how
    many milestones went with it (the dialog said so first)."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        phase = connection.execute("SELECT * FROM phase WHERE id = ?", (phase_id,)).fetchone()
        if phase is None:
            raise ProjectError("phase", "No such phase.", 404)
        gone = connection.execute("SELECT * FROM milestone WHERE phase_id = ? ORDER BY id",
                                  (phase_id,)).fetchall()
        for row in gone:
            _drop_milestone(connection, row, author)
        db.record_version(connection, "project", phase["project_id"],
                          [(f"phase:{phase_id}:deleted", phase["name"], "")], author)
        task_ids = [r["id"] for r in connection.execute(
            "SELECT id FROM deliverable WHERE phase_id = ?", (phase_id,))]
        db.forget_many(connection, "deliverable", task_ids)
        db.forget_many(connection, "phase", [phase_id])
        connection.execute("DELETE FROM phase WHERE id = ?", (phase_id,))
        touch_activity(phase["project_id"], at, connection)
    return len(gone)


def get_assignees(project_id):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT pa.person_id, pa.role, p.handle, p.display_name"
            " FROM project_assignment pa JOIN person p ON p.id = pa.person_id"
            " WHERE pa.project_id = ? ORDER BY pa.id", (project_id,)).fetchall()
    return [dict(row) for row in rows]


# --- the Current and desired state table (decision 023) ------------------------------

STATE_BOXES = ("current_state", "negative_effects", "desired_state", "business_outcomes")


def get_state_row(row_id):
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM project_state_row WHERE id = ?",
                                 (row_id,)).fetchone()
    return dict(row) if row else None


def list_state_rows(project_id):
    with db.connect() as connection:
        return [dict(r) for r in connection.execute(
            "SELECT * FROM project_state_row WHERE project_id = ? ORDER BY position, id",
            (project_id,))]


def create_state_row(project_id, boxes, author, at):
    with db.connect() as connection:
        position = connection.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM project_state_row"
            " WHERE project_id = ?", (project_id,)).fetchone()[0]
        row_id = connection.execute(
            "INSERT INTO project_state_row (project_id, position, current_state,"
            " negative_effects, desired_state, business_outcomes) VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, position, *(boxes.get(k, "") for k in STATE_BOXES))).lastrowid
        db.record_version(connection, "project", project_id,
                          [(f"state_row:{row_id}:created", "", boxes.get("current_state", ""))],
                          author)
        touch_activity(project_id, at, connection)
    return get_state_row(row_id)


def update_state_row(row_id, fields, base, author, at):
    """Text boxes and the achieved tick. `base` is what the form was loaded with: a box
    that has moved since is someone's newer edit (409, as for the other forms)."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        before = connection.execute("SELECT * FROM project_state_row WHERE id = ?",
                                    (row_id,)).fetchone()
        if before is None:
            raise ProjectError("state_row", "No such row.", 404)
        for key, loaded in (base or {}).items():
            if key in STATE_BOXES and (before[key] or "") != (loaded or ""):
                raise ProjectError("base", STALE_MESSAGE, 409)
        updates = {k: v for k, v in fields.items() if k in STATE_BOXES}
        if "achieved" in fields:
            updates["achieved"] = 1 if fields["achieved"] else 0
            if updates["achieved"] and not before["achieved"]:
                updates["achieved_on"] = at.isoformat()
            elif not updates["achieved"]:
                updates["achieved_on"] = None
        changes = db.changed_fields(dict(before), updates, list(updates))
        if updates:
            connection.execute(
                f"UPDATE project_state_row SET {', '.join(f'{k} = ?' for k in updates)}"
                " WHERE id = ?", (*updates.values(), row_id))
            db.record_version(connection, "project", before["project_id"],
                              [(f"state_row:{row_id}:{f}", old, new) for f, old, new in changes],
                              author)
            touch_activity(before["project_id"], at, connection)
    return get_state_row(row_id)


def delete_state_row(row_id, author, at):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM project_state_row WHERE id = ?",
                                 (row_id,)).fetchone()
        if row is None:
            raise ProjectError("state_row", "No such row.", 404)
        connection.execute("DELETE FROM project_state_row WHERE id = ?", (row_id,))
        db.record_version(connection, "project", row["project_id"],
                          [(f"state_row:{row_id}:deleted", row["current_state"], "")], author)
        touch_activity(row["project_id"], at, connection)


# --- accounts, target templates, labels (decision 023: lists, not rules) -------------------

ACCOUNT_MAX = 60
TEMPLATE_MAX = 300
LABEL_MAX = 24
LABEL_DEFAULTS = {
    "status": {"not_started": "Not started", "active": "Active", "delayed": "Delayed",
               "completed": "Completed", "cancelled": "Cancelled"},
    "assessment": {"met": "Met", "not_met": "Not met", "not_assessed": "Not assessed"},
}
ASSESSMENT_MEANING = {"met": "A supervisor judged the target met.",
                      "not_met": "A supervisor judged it not met.",
                      "not_assessed": "Not judged yet."}
STATUS_MEANING = {"not_started": "The start date has not been reached.",
                  "active": "Running, and not past its expected end.",
                  "delayed": "Past the expected end and not finished.",
                  "completed": "An actual end is set.",
                  "cancelled": "Cancelled with a date and reason."}


def _squash(text):
    """Account names match exactly after trimming, ignoring case. Spaces inside a name
    count ("Core Bank" and "CoreBank" are two accounts; T-083 I5)."""
    return (text or "").strip().lower()


def _account_row(connection, account_id):
    return connection.execute(
        "SELECT account.id, account.name, account.retired,"
        " (SELECT COUNT(*) FROM project WHERE project.account_id = account.id) AS projects"
        " FROM account WHERE account.id = ?", (account_id,)).fetchone()


def list_accounts():
    with db.connect() as connection:
        rows = [{**dict(r), "retired": bool(r["retired"])} for r in connection.execute(
            "SELECT account.id, account.name, account.retired,"
            " (SELECT COUNT(*) FROM project WHERE project.account_id = account.id) AS projects,"
            " (SELECT updated_at FROM account_logo WHERE account_id = account.id) AS logo_version"
            " FROM account")]
    rows.sort(key=lambda a: (a["retired"], a["name"].lower()))
    return rows


# --- account logos (decision 029) ---------------------------------------------

LOGO_MAX_BYTES = 200 * 1024
LOGO_TYPE_MESSAGE = "Use a PNG, JPEG or WebP image."
LOGO_SIZE_MESSAGE = "Use an image of 200 KB or less."
_LOGO_SIGNATURES = {
    "image/png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda b: b.startswith(b"\xff\xd8\xff"),
    "image/webp": lambda b: b[0:4] == b"RIFF" and b[8:12] == b"WEBP",
}
# The longest base64 text a 200 KB file can have; anything longer is refused undecoded.
_LOGO_MAX_B64 = 4 * -(-LOGO_MAX_BYTES // 3) + 4


def _logo_version(connection, account_id):
    row = connection.execute("SELECT updated_at FROM account_logo WHERE account_id = ?",
                             (account_id,)).fetchone()
    return row["updated_at"] if row else None


def _account_with_logo(connection, account_id):
    row = _account_row(connection, account_id)
    return {**dict(row), "retired": bool(row["retired"]),
            "logo_version": _logo_version(connection, account_id)}


def _check_logo(mime, data_b64):
    """The decoded bytes of a logo, or ProjectError. Length is checked before decoding."""
    data_b64 = data_b64 or ""
    if len(data_b64) > _LOGO_MAX_B64:
        raise ProjectError("logo", LOGO_SIZE_MESSAGE)
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (ValueError, TypeError):
        raise ProjectError("logo", LOGO_TYPE_MESSAGE)
    if len(data) > LOGO_MAX_BYTES:
        raise ProjectError("logo", LOGO_SIZE_MESSAGE)
    check = _LOGO_SIGNATURES.get(mime)
    if check is None or not check(data):
        raise ProjectError("logo", LOGO_TYPE_MESSAGE)
    return data


LOGO_UNCHECKED = object()     # no base given: the stale check is skipped


def _logo_stamp():
    # Microseconds, so two uploads in one second still get different ?v= URLs.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def set_account_logo(account_id, mime, data_b64, base_version=LOGO_UNCHECKED):
    """Store (or replace) an account's logo. `base_version` is the `logo_version` the page
    had loaded; None means "no logo then". Left out, the stale check is skipped."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if _account_row(connection, account_id) is None:
            raise ProjectError("account", "No such account.", 404)
        if (base_version is not LOGO_UNCHECKED
                and base_version != _logo_version(connection, account_id)):
            raise ProjectError("base", STALE_MESSAGE, 409)
        data = _check_logo(mime, data_b64)
        connection.execute(
            "INSERT INTO account_logo (account_id, mime, data, updated_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(account_id) DO UPDATE SET mime = excluded.mime,"
            " data = excluded.data, updated_at = excluded.updated_at",
            (account_id, mime, data, _logo_stamp()))
        return _account_with_logo(connection, account_id)


def clear_account_logo(account_id, base_version=LOGO_UNCHECKED):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if _account_row(connection, account_id) is None:
            raise ProjectError("account", "No such account.", 404)
        if (base_version is not LOGO_UNCHECKED
                and base_version != _logo_version(connection, account_id)):
            raise ProjectError("base", STALE_MESSAGE, 409)
        connection.execute("DELETE FROM account_logo WHERE account_id = ?", (account_id,))


def get_account_logo(account_id):
    with db.connect() as connection:
        row = connection.execute("SELECT mime, data FROM account_logo WHERE account_id = ?",
                                 (account_id,)).fetchone()
    return (row["mime"], bytes(row["data"])) if row else None


def _check_account_name(connection, name, own_id=None):
    name = (name or "").strip()
    if not name:
        raise ProjectError("name", "Enter a name.")
    if len(name) > ACCOUNT_MAX:
        raise ProjectError("name", f"Use {ACCOUNT_MAX} characters or fewer.")
    for row in connection.execute("SELECT id, name FROM account"):
        if row["id"] != own_id and _squash(row["name"]) == _squash(name):
            raise ProjectError("name", f'An account called "{name}" already exists.')
    return name


def create_account(name):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        name = _check_account_name(connection, name)
        account_id = connection.execute(
            "INSERT INTO account (name, created_at) VALUES (?, ?)",
            (name, db.now_iso())).lastrowid
        row = _account_row(connection, account_id)
    return {**dict(row), "retired": bool(row["retired"])}


def update_account(account_id, name=None, retired=None, base=None):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        found = _account_row(connection, account_id)
        if found is None:
            raise ProjectError("account", "No such account.", 404)
        if base is not None:     # what the row looked like when the person opened it
            if "name" in base and base["name"] != found["name"]:
                raise ProjectError("base", STALE_MESSAGE, 409)
            if "retired" in base and bool(base["retired"]) != bool(found["retired"]):
                raise ProjectError("base", STALE_MESSAGE, 409)
        if name is not None:
            connection.execute("UPDATE account SET name = ? WHERE id = ?",
                               (_check_account_name(connection, name, account_id), account_id))
        if retired is not None:
            connection.execute("UPDATE account SET retired = ? WHERE id = ?",
                               (1 if retired else 0, account_id))
        row = _account_row(connection, account_id)
    return {**dict(row), "retired": bool(row["retired"])}


def pick_account(name, current_name=""):
    """The account a project may take, by its name from the list: an active one, or the one
    the project already has (retired or not). Empty is no account. Anything else is refused."""
    name = (name or "").strip()
    if not name:
        return ""
    with db.connect() as connection:
        rows = connection.execute("SELECT name, retired FROM account").fetchall()
    # The spelling typed exactly wins over a case-only match.
    for row in sorted(rows, key=lambda r: r["name"] != name):
        if _squash(row["name"]) == _squash(name):
            if not row["retired"] or _squash(row["name"]) == _squash(current_name):
                return row["name"]
    raise ProjectError("account_name", "account_name: pick an account from the list")


def list_templates():
    with db.connect() as connection:
        return [dict(r) for r in connection.execute(
            "SELECT id, text FROM target_template ORDER BY id")]


def _check_template_text(connection, text, own_id=None):
    text = (text or "").strip()
    if not text:
        raise ProjectError("text", "Enter the wording.")
    if len(text) > TEMPLATE_MAX:
        raise ProjectError("text", f"Use {TEMPLATE_MAX} characters or fewer.")
    for row in connection.execute("SELECT id, text FROM target_template"):
        if row["id"] != own_id and row["text"].lower() == text.lower():
            raise ProjectError("text", "This template already exists.")
    return text


def create_template(text):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        text = _check_template_text(connection, text)
        template_id = connection.execute(
            "INSERT INTO target_template (text, created_at) VALUES (?, ?)",
            (text, db.now_iso())).lastrowid
    return {"id": template_id, "text": text}


def update_template(template_id, text, base=None):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        found = connection.execute("SELECT text FROM target_template WHERE id = ?",
                                   (template_id,)).fetchone()
        if found is None:
            raise ProjectError("template", "No such template.", 404)
        if base is not None and base != found["text"]:
            raise ProjectError("base", STALE_MESSAGE, 409)
        text = _check_template_text(connection, text, template_id)
        connection.execute("UPDATE target_template SET text = ? WHERE id = ?", (text, template_id))
    return {"id": template_id, "text": text}


def delete_template(template_id):
    with db.connect() as connection:
        found = connection.execute("DELETE FROM target_template WHERE id = ?",
                                   (template_id,)).rowcount
    if not found:
        raise ProjectError("template", "No such template.", 404)


def _template_boxes(row):
    return {"id": row["id"], **{k: row[k] for k in STATE_BOXES}}


def list_state_row_templates():
    with db.connect() as connection:
        return [_template_boxes(r) for r in connection.execute(
            "SELECT * FROM state_row_template ORDER BY id")]


def create_state_row_template(boxes):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        template_id = connection.execute(
            "INSERT INTO state_row_template (current_state, negative_effects, desired_state,"
            " business_outcomes, created_at) VALUES (?, ?, ?, ?, ?)",
            (*(boxes.get(k, "") for k in STATE_BOXES), db.now_iso())).lastrowid
        return _template_boxes(connection.execute(
            "SELECT * FROM state_row_template WHERE id = ?", (template_id,)).fetchone())


def update_state_row_template(template_id, boxes, base=None):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        found = connection.execute("SELECT * FROM state_row_template WHERE id = ?",
                                   (template_id,)).fetchone()
        if found is None:
            raise ProjectError("template", "No such template.", 404)
        for key, loaded in (base or {}).items():
            if key in STATE_BOXES and (found[key] or "") != (loaded or ""):
                raise ProjectError("base", STALE_MESSAGE, 409)
        connection.execute(
            "UPDATE state_row_template SET current_state = ?, negative_effects = ?,"
            " desired_state = ?, business_outcomes = ? WHERE id = ?",
            (*(boxes.get(k, "") for k in STATE_BOXES), template_id))
        return _template_boxes(connection.execute(
            "SELECT * FROM state_row_template WHERE id = ?", (template_id,)).fetchone())


def delete_state_row_template(template_id):
    with db.connect() as connection:
        found = connection.execute("DELETE FROM state_row_template WHERE id = ?",
                                   (template_id,)).rowcount
    if not found:
        raise ProjectError("template", "No such template.", 404)


def label_map():
    """{"status": {key: shown}, "assessment": {key: shown}}: the saved names over the defaults."""
    shown = {kind: dict(names) for kind, names in LABEL_DEFAULTS.items()}
    with db.connect() as connection:
        for row in connection.execute("SELECT kind, key, text FROM label"):
            if row["key"] in shown.get(row["kind"], {}):
                shown[row["kind"]][row["key"]] = row["text"]
    return shown


def get_labels():
    shown = label_map()
    return {
        "statuses": [{"key": k, "default": d, "text": shown["status"][k],
                      "meaning": STATUS_MEANING[k]} for k, d in LABEL_DEFAULTS["status"].items()],
        "assessments": [{"key": k, "default": d, "text": shown["assessment"][k],
                         "meaning": ASSESSMENT_MEANING[k]}
                        for k, d in LABEL_DEFAULTS["assessment"].items()]}


def set_labels(statuses, assessments, base=None):
    """Rename some of the fixed statuses and assessments. All or nothing. A name equal to
    its default leaves no row (that is Reset). Names are unique inside their own kind."""
    wanted = {"status": statuses or {}, "assessment": assessments or {}}
    current = label_map()
    for kind, given in wanted.items():
        loaded = ((base or {}).get("statuses" if kind == "status" else "assessments")) or {}
        for key in given:
            if key in loaded and key in current[kind] and loaded[key] != current[kind][key]:
                raise ProjectError("base", STALE_MESSAGE, 409)
    for kind, given in wanted.items():
        for key, text in given.items():
            default = LABEL_DEFAULTS[kind].get(key)
            if default is None:
                raise ProjectError("labels", f"{key} is not a known "
                                   f"{'status' if kind == 'status' else 'assessment'}.")
            text = (text or "").strip()
            if not text:
                raise ProjectError(key, f"Enter a name for {default}.")
            if len(text) > LABEL_MAX:
                raise ProjectError(key, f"Use {LABEL_MAX} characters or fewer.")
            noun = "status" if kind == "status" else "assessment"
            for other, standard in LABEL_DEFAULTS[kind].items():
                if other != key and standard.lower() == text.lower():
                    # No swaps: another one's standard name stays that one's (T-083 QS1).
                    raise ProjectError(key, f"{text} is used twice. Each {noun} needs its own name.")
            current[kind][key] = text
    for kind, names in current.items():
        seen = {}
        for key, text in names.items():
            if text.lower() in seen:
                noun = "status" if kind == "status" else "assessment"
                raise ProjectError(key, f"{text} is used twice. Each {noun} needs its own name.")
            seen[text.lower()] = key
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for kind, names in current.items():
            for key, text in names.items():
                if key not in wanted[kind]:
                    continue
                connection.execute("DELETE FROM label WHERE kind = ? AND key = ?", (kind, key))
                if text != LABEL_DEFAULTS[kind][key]:
                    connection.execute("INSERT INTO label (kind, key, text) VALUES (?, ?, ?)",
                                       (kind, key, text))


# --- settings: small named texts (decision 023) ---------------------------------------

def get_setting(key):
    """{value, updated_by (a name or None), updated_at}; value is "" until saved."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT setting.value, setting.updated_at,"
            " COALESCE(NULLIF(TRIM(person.display_name), ''), person.handle) AS updated_by"
            " FROM setting LEFT JOIN person ON person.id = setting.updated_by"
            " WHERE setting.key = ?", (key,)).fetchone()
    return dict(row) if row else {"value": "", "updated_by": None, "updated_at": None}


def set_setting(key, value, person_id):
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO setting (key, value, updated_by, updated_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_by = excluded.updated_by, updated_at = excluded.updated_at",
            (key, value, person_id, db.now_iso()))


def project_detail(project_id):
    """The whole project for its screens, with the worked-out values (Task 7)."""
    project = db.get_project(project_id)
    assignees = get_assignees(project_id)
    account = None
    if project["account_id"] is not None:
        with db.connect() as connection:
            row = connection.execute("SELECT name FROM account WHERE id = ?",
                                     (project["account_id"],)).fetchone()
        account = row["name"] if row else None
    phases = []
    for phase in db.list_phases(project_id):
        tasks = db.list_deliverables(phase["id"])
        done = sum(1 for task in tasks if task["done"])
        phases.append({**phase, "tasks": tasks, "tally": f"{done}/{len(tasks)}"})
    with db.connect() as connection:
        expectations = [dict(r) for r in connection.execute(
            "SELECT * FROM expectation WHERE project_id = ? ORDER BY sort_order, id",
            (project_id,))]
        deadline_log = [dict(r) for r in connection.execute(
            "SELECT * FROM end_date_change WHERE project_id = ? ORDER BY id",
            (project_id,))]
    milestones = db.list_milestones(project_id)
    today = date.today()
    links = db.list_dependencies(project_id)
    depends_on = [{"dependency_id": d["id"], "project_id": d["predecessor_project_id"],
                   "name": d["predecessor_name"]}
                  for d in links if d["successor_project_id"] == project_id]
    blocks = [{"project_id": d["successor_project_id"], "name": d["successor_name"]}
              for d in links if d["predecessor_project_id"] == project_id]
    linked = {project_id, *(d["project_id"] for d in depends_on),
              *(b["project_id"] for b in blocks)}
    with db.connect() as connection:
        choices = [{"id": r["id"], "name": r["name"]} for r in connection.execute(
            "SELECT id, name FROM project WHERE cancelled_on IS NULL"
            " ORDER BY name COLLATE NOCASE, id")
            if r["id"] not in linked]
    return {
        **project,
        "depends_on": depends_on,
        "blocks": blocks,
        "dependency_choices": choices,
        "status": msop_rules.project_status(project, today),
        "pct_met": msop_rules.pct_met(expectations),
        "days_to_deadline": msop_rules.days_to_deadline(project, today),
        "deadline_moves": msop_rules.deadline_moves(project, deadline_log),
        "archived": msop_rules.is_archived(project, today),
        "ended": msop_rules.ended_early_or_late(project),
        "milestone_bar": msop_rules.milestone_bar(milestones, today),
        "account": account,
        "lead": next((a for a in assignees if a["role"] == "lead"), None),
        "assignees": assignees,
        "stakeholders": get_stakeholders(project_id),
        "phases": phases,
        "milestones": milestones,
        "expectations": expectations,
        "deadline_log": deadline_log,
        "state_rows": list_state_rows(project_id),
        "last_updated_by": (_person_name(project.get("last_activity_by"))
                            or _last_changer(project_id)),
        "update_standard": get_setting("update_standard")["value"],
    }


def _last_changer(project_id):
    """For a project from before "last updated by" was stored: whoever made the newest change
    in its history, by display name, or None when there is none (T-083 QS3)."""
    with db.connect() as connection:
        row = connection.execute(
            "SELECT COALESCE(NULLIF(TRIM(person.display_name), ''), person.handle) AS name"
            " FROM item_version JOIN person ON person.handle = item_version.author"
            " WHERE item_version.entity = 'project' AND item_version.entity_id = ?"
            " AND item_version.author <> '' ORDER BY item_version.id DESC LIMIT 1",
            (project_id,)).fetchone()
    return row["name"] if row else None


def _person_name(person_id):
    if person_id is None:
        return None
    with db.connect() as connection:
        row = connection.execute(
            "SELECT COALESCE(NULLIF(TRIM(display_name), ''), handle) AS name"
            " FROM person WHERE id = ?", (person_id,)).fetchone()
    return row["name"] if row else None


# --- expectations (Task 6). KX's judgement of the project; every change is
# traced in QH's item_version so it can be explained later. -------------------

EXPECTATION_STATES = ("met", "not_met", "not_assessed")


def get_expectation(expectation_id):
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM expectation WHERE id = ?",
                                 (expectation_id,)).fetchone()
    return dict(row) if row else None


def create_expectation(project_id, text, author, at):
    with db.connect() as connection:
        order = connection.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM expectation"
            " WHERE project_id = ?", (project_id,)).fetchone()[0]
        expectation_id = connection.execute(
            "INSERT INTO expectation (project_id, text, sort_order) VALUES (?, ?, ?)",
            (project_id, text, order)).lastrowid
        db.record_version(connection, "project", project_id,
                          [(f"expectation:{expectation_id}:created", "", text)], author)
        touch_activity(project_id, at, connection)
    return get_expectation(expectation_id)


def update_expectation(expectation_id, fields, today, author, at):
    """Apply text / state / kx_comment. `assessed_on` follows the state. The row
    is read inside the writing transaction, and only what the request changes is
    written and traced, so a concurrent edit is never undone."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM expectation WHERE id = ?",
                                 (expectation_id,)).fetchone()
        if row is None:
            raise ProjectError("expectation", "No such expectation.", 404)
        before = dict(row)
        updates = {k: v for k, v in fields.items() if v != before[k]}
        if "state" in updates:
            updates["assessed_on"] = (today.isoformat()
                                      if updates["state"] in ("met", "not_met") else None)
        changes = db.changed_fields(before, updates, ("text", "state", "kx_comment"))
        if updates:
            connection.execute(
                f"UPDATE expectation SET {', '.join(f'{k} = ?' for k in updates)}"
                " WHERE id = ?", (*updates.values(), expectation_id))
        db.record_version(
            connection, "project", before["project_id"],
            [(f"expectation:{expectation_id}:{f}", old, new)
             for f, old, new in changes], author)
        if changes:
            touch_activity(before["project_id"], at, connection)
    return get_expectation(expectation_id)


def delete_expectation(expectation_id, author, at):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM expectation WHERE id = ?",
                                 (expectation_id,)).fetchone()
        if row is None:
            raise ProjectError("expectation", "No such expectation.", 404)
        connection.execute("DELETE FROM expectation WHERE id = ?", (expectation_id,))
        kept = json.dumps({k: row[k] for k in ("text", "state", "kx_comment")},
                          ensure_ascii=False)
        db.record_version(
            connection, "project", row["project_id"],
            [(f"expectation:{expectation_id}:deleted", kept, "")], author)
        touch_activity(row["project_id"], at, connection)


# --- deadline moves, actual end, cancel and reopen (Task 7) ------------------

def _set_project_fields(project_id, updates, author, at, check=None):
    """UPDATE our project columns and trace what moved, in one transaction.
    `check(before)` may raise ProjectError, judged on the row as this
    transaction sees it."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        before = dict(connection.execute(
            "SELECT * FROM project WHERE id = ?", (project_id,)).fetchone())
        if check:
            check(before)
        changes = db.changed_fields(before, updates, list(updates))
        connection.execute(
            f"UPDATE project SET {', '.join(f'{k} = ?' for k in updates)},"
            " updated_at = ? WHERE id = ?",
            (*updates.values(), db.now_iso(), project_id))
        db.record_version(connection, "project", project_id, changes, author)
        touch_activity(project_id, at, connection)


def move_deadline(project_id, to_date, reason, person, at):
    """Log the move (from, to, reason, who, when), then update the expected end.
    The project is read inside the write transaction, so two moves at once chain
    (the second logs the first one's new date as its `from`)."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT start_date, expected_end FROM project WHERE id = ?",
            (project_id,)).fetchone()
        if not project["expected_end"]:
            raise ProjectError(
                "expected_end", "expected_end: this project has none to move", 409)
        if to_date == project["expected_end"]:
            raise ProjectError("to_date", "to_date: is already the expected end")
        if project["start_date"] and to_date < project["start_date"]:
            raise ProjectError("to_date", "to_date: must be on or after start_date")
        connection.execute(
            "INSERT INTO end_date_change (project_id, changed_by, changed_at,"
            " from_date, to_date, reason) VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, person["id"], db.now_iso(), project["expected_end"],
             to_date, reason))
        connection.execute(
            "UPDATE project SET expected_end = ?, updated_at = ? WHERE id = ?",
            (to_date, db.now_iso(), project_id))
        touch_activity(project_id, at, connection)


def set_actual_end(project_id, actual_end, author, at):
    """Decision 017: on or after the project's start, and no later than today."""
    def check(project):
        if actual_end is None:
            return
        if project["start_date"] and actual_end < project["start_date"]:
            raise ProjectError("actual_end",
                               "actual_end: must be on or after start_date")
        if actual_end > at.isoformat():
            raise ProjectError("actual_end", "actual_end: cannot be in the future")
    _set_project_fields(project_id, {"actual_end": actual_end}, author, at, check)


def cancel_project(project_id, cancelled_on, reason, author, at):
    def check(project):
        if project["cancelled_on"]:
            raise ProjectError("cancelled_on",
                               "cancelled_on: the project is already cancelled", 409)
    _set_project_fields(project_id, {"cancelled_on": cancelled_on,
                                     "cancel_reason": reason}, author, at, check)


def reopen_project(project_id, author, at):
    _set_project_fields(project_id, {"cancelled_on": None, "cancel_reason": ""},
                        author, at)


# --- comments (Task 8, decision 010): plain text, newest last. ---------------

def list_comments(project_id):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT comment.id, comment.project_id, comment.author_id,"
            " COALESCE(NULLIF(TRIM(person.display_name), ''), person.handle) AS author,"
            " comment.created_at, comment.edited_at, comment.body"
            " FROM comment JOIN person ON person.id = comment.author_id"
            " WHERE comment.project_id = ? ORDER BY comment.id",
            (project_id,)).fetchall()
    return [dict(row) for row in rows]


def add_comment(project_id, author, body, at):
    with db.connect() as connection:
        comment_id = connection.execute(
            "INSERT INTO comment (project_id, author_id, created_at, body)"
            " VALUES (?, ?, ?, ?)",
            (project_id, author["id"], db.now_iso(), body)).lastrowid
    touch_activity(project_id, at)
    return next(c for c in list_comments(project_id) if c["id"] == comment_id)


def get_comment(comment_id):
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM comment WHERE id = ?", (comment_id,)).fetchone()
    return dict(row) if row else None


def edit_comment(comment_id, body, base, author, at):
    """The author changes the text (decision 024). `base` is the text the edit started from:
    a comment that has moved since is someone's newer edit (409). The history keeps both."""
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        before = connection.execute("SELECT * FROM comment WHERE id = ?", (comment_id,)).fetchone()
        if before is None:
            raise ProjectError("comment", "No such comment.", 404)
        if base is not None and base != before["body"]:
            raise ProjectError("base", STALE_MESSAGE, 409)
        if body != before["body"]:
            connection.execute("UPDATE comment SET body = ?, edited_at = ? WHERE id = ?",
                               (body, db.now_iso(), comment_id))
            db.record_version(connection, "project", before["project_id"],
                              [(f"comment:{comment_id}:edited", before["body"], body)], author)
            touch_activity(before["project_id"], at, connection)
        project_id = before["project_id"]
    return next(c for c in list_comments(project_id) if c["id"] == comment_id)


def delete_comment(comment_id, author, at):
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM comment WHERE id = ?", (comment_id,)).fetchone()
        if row is None:
            raise ProjectError("comment", "No such comment.", 404)
        connection.execute("DELETE FROM comment WHERE id = ?", (comment_id,))
        db.record_version(connection, "project", row["project_id"],
                          [(f"comment:{comment_id}:deleted", row["body"], "")], author)
        touch_activity(row["project_id"], at, connection)


# --- the bell (Task 9, decision 010) -------------------------------------------

KEEP_RESOLVED_DAYS = 90


def refresh_alerts(today):
    """Raise what is new, resolve what has gone, prune the old (DM-10).
    One transaction. A resolved alert whose condition returns is reopened."""
    stamp = today.isoformat()
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        wanted = {}
        for row in connection.execute("SELECT * FROM project").fetchall():
            project = dict(row)
            milestones = [dict(r) for r in connection.execute(
                "SELECT * FROM milestone WHERE project_id = ?", (project["id"],))]
            changes = [dict(r) for r in connection.execute(
                "SELECT id, changed_at FROM end_date_change WHERE project_id = ?",
                (project["id"],))]
            for found in msop_rules.alert_conditions(project, milestones, changes, today):
                wanted[found["dedupe_key"]] = found
        existing = {r["dedupe_key"]: r for r in connection.execute(
            "SELECT id, dedupe_key, resolved_on FROM alert")}
        for key, found in wanted.items():
            if key not in existing:
                connection.execute(
                    "INSERT INTO alert (kind, project_id, milestone_id,"
                    " end_date_change_id, dedupe_key, raised_on) VALUES (?, ?, ?, ?, ?, ?)",
                    (found["kind"], found["project_id"], found.get("milestone_id"),
                     found.get("end_date_change_id"), key, stamp))
            elif existing[key]["resolved_on"]:
                # The condition came back: a new alert (DM-10). Same row, since the
                # key is unique; its date is today and nobody has read it.
                connection.execute(
                    "UPDATE alert SET resolved_on = NULL, raised_on = ? WHERE id = ?",
                    (stamp, existing[key]["id"]))
                connection.execute("DELETE FROM alert_read WHERE alert_id = ?",
                                   (existing[key]["id"],))
        for key, row in existing.items():
            if key not in wanted and not row["resolved_on"]:
                connection.execute("UPDATE alert SET resolved_on = ? WHERE id = ?",
                                   (stamp, row["id"]))
        connection.execute(
            "DELETE FROM alert WHERE resolved_on IS NOT NULL AND resolved_on < ?",
            ((today - timedelta(days=KEEP_RESOLVED_DAYS)).isoformat(),))


END_MOVED_SHOWN_DAYS = 30

# The bell leaves out cancelled projects (decision 008) and an end_moved alert
# 30 days after it was raised (data model §3, spec D42). The rows stay for reopening
# and for the 90-day pruning.
_ALERT_SELECT = (
    "SELECT alert.id, alert.kind, alert.project_id, project.name AS project_name,"
    " alert.milestone_id, alert.end_date_change_id, alert.raised_on,"
    " change.reason, change.from_date, change.to_date,"
    " COALESCE(NULLIF(TRIM(mover.display_name), ''), mover.handle) AS moved_by,"
    " milestone.name AS milestone_name, milestone.target_date AS milestone_date,"
    " project.expected_end, project.last_activity_on,"
    " EXISTS (SELECT 1 FROM alert_read WHERE alert_read.alert_id = alert.id"
    "         AND alert_read.person_id = :me) AS read"
    " FROM alert JOIN project ON project.id = alert.project_id"
    " LEFT JOIN end_date_change AS change ON change.id = alert.end_date_change_id"
    " LEFT JOIN person AS mover ON mover.id = change.changed_by"
    " LEFT JOIN milestone ON milestone.id = alert.milestone_id"
    " WHERE alert.resolved_on IS NULL AND project.cancelled_on IS NULL"
    " AND (alert.kind != 'end_moved' OR alert.raised_on >= :shown_from)")


def _visible_clause(person):
    if person["is_manager"]:
        return ""
    return (" AND alert.project_id IN (SELECT project_id FROM project_assignment"
            " WHERE person_id = :me)")


def _shown_from(today):
    return (today - timedelta(days=END_MOVED_SHOWN_DAYS)).isoformat()


def alerts_for(person, today):
    """Open alerts the person may see: KX every project, anyone else their own."""
    with db.connect() as connection:
        rows = connection.execute(
            _ALERT_SELECT + _visible_clause(person) + " ORDER BY alert.id DESC",
            {"me": person["id"], "shown_from": _shown_from(today)}).fetchall()
    return [{**dict(row), "read": bool(row["read"])} for row in rows]


def mark_alert_read(person, alert_id, today):
    """True when marked; False when the alert is not one this person can see."""
    with db.connect() as connection:
        visible = connection.execute(
            _ALERT_SELECT + _visible_clause(person) + " AND alert.id = :id",
            {"me": person["id"], "id": alert_id,
             "shown_from": _shown_from(today)}).fetchone()
        if visible is None:
            return False
        connection.execute(
            "INSERT OR IGNORE INTO alert_read (alert_id, person_id, read_on)"
            " VALUES (?, ?, ?)", (alert_id, person["id"], today.isoformat()))
    return True


# --- the read screens (Task 10): every project with its worked-out values, in a
# handful of queries. Read only. --------------------------------------------------

def _grouped(connection, sql):
    found = {}
    for row in connection.execute(sql):
        found.setdefault(row["project_id"], []).append(dict(row))
    return found


def project_rows(today):
    """Every project as a plain dict for the overview, Gantt, expectations and
    performance. Rows with missing dates are kept; the rules read them safely."""
    with db.connect() as connection:
        projects = [dict(r) for r in connection.execute(
            "SELECT project.*, account.name AS account FROM project"
            " LEFT JOIN account ON account.id = project.account_id ORDER BY project.id")]
        people = _grouped(connection,
            "SELECT pa.project_id, pa.person_id, pa.role,"
            " COALESCE(NULLIF(TRIM(p.display_name), ''), p.handle) AS name"
            " FROM project_assignment pa JOIN person p ON p.id = pa.person_id"
            " ORDER BY pa.id")
        expectations = _grouped(connection,
            "SELECT id, project_id, text, state, kx_comment, assessed_on"
            " FROM expectation ORDER BY sort_order, id")
        changes = _grouped(connection,
            "SELECT c.id, c.project_id, c.changed_at, c.from_date, c.to_date, c.reason,"
            " COALESCE(NULLIF(TRIM(p.display_name), ''), p.handle) AS moved_by"
            " FROM end_date_change c JOIN person p ON p.id = c.changed_by"
            " ORDER BY c.id")
        phases = _grouped(connection,
            "SELECT id, project_id, name, start_date, end_date FROM phase"
            " ORDER BY sort_order, start_date, id")
        milestones = _grouped(connection,
            "SELECT id, project_id, name, target_date, achieved FROM milestone"
            " ORDER BY target_date IS NULL OR target_date = '', target_date,"
            " sort_order, id")
    for project in projects:
        pid = project["id"]
        assigned = people.get(pid, [])
        items = expectations.get(pid, [])
        log = changes.get(pid, [])
        lead = next((a for a in assigned if a["role"] == "lead"), None)
        met = sum(1 for e in items if e["state"] == "met")
        project.update({
            "status": msop_rules.project_status(project, today),
            "assignees": assigned, "assignee_ids": [a["person_id"] for a in assigned],
            "owner": lead["name"] if lead else "",
            "expectations": items, "expectations_met": met,
            "expectations_total": len(items),
            "pct_met": msop_rules.pct_met(items),
            "days_to_deadline": msop_rules.days_to_deadline(project, today),
            "deadline_moves": msop_rules.deadline_moves(project, log),
            "deadline_log": log,
            "ended": msop_rules.ended_early_or_late(project),
            "archived": msop_rules.is_archived(project, today),
            "phases": phases.get(pid, []),
            "milestones": milestones.get(pid, []),
            "milestone_bar": msop_rules.milestone_bar(milestones.get(pid, []), today),
            "milestone_progress": msop_rules.milestone_progress(milestones.get(pid, []), today)})
    return projects
