"""Sign-in, people and the admin's people routes. Thin: rules live in msop_auth / msop_store."""

import csv
import io
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import auth, db, msop_auth, msop_permissions, msop_rules, msop_store

SQLITE_MAX_ID = 2 ** 63 - 1
MAX_WINDOW_YEARS = 10  # decision 020
MIN_YEAR, MAX_YEAR = 2000, 2100


def id_out_of_range(value):
    """True for text that reads as a whole number SQLite cannot hold (`-1e20` as
    digits, `100000000000000000000.0`, 4301 digits). Never calls int() on a long
    string, which Python refuses past 4300 digits (T-072 N1)."""
    match = re.fullmatch(r"[+-]?(\d+)(?:\.0*)?", value.strip()) if isinstance(value, str) else None
    if not match:
        return False
    digits = match.group(1).lstrip("0")
    return len(digits) > 19 or (digits != "" and int(digits) > SQLITE_MAX_ID)


def _ids_in_range(request: Request):
    """An id past SQLite's integer range matches nothing: answer 404, never the
    OverflowError's 500 (T-069 N2). Reads the raw path and query values; an id in
    a body is caught by `overflow_refusal` below."""
    values = list(request.path_params.values()) + [
        v for k, v in request.query_params.items() if k.endswith("id")]
    if any(id_out_of_range(value) for value in values):
        raise HTTPException(status_code=404, detail="Not found.")


def overflow_refusal(request, error):
    """An id SQLite cannot hold that got as far as a route. In the path it matches
    no row: 404. In a body (T-072 N1) it is a bad value: 422 (T-077 N6)."""
    if any(id_out_of_range(part) for part in request.url.path.split("/")):
        return JSONResponse({"detail": "Not found."}, status_code=404)
    return JSONResponse({"detail": "An id is out of range."}, status_code=422)


router = APIRouter(dependencies=[Depends(_ids_in_range)])


def _now():
    """UTC, for session expiry only. Activity dates use `date.today()` (local)."""
    return datetime.now(timezone.utc)


def person_from_request(request):
    """The signed-in person, or None. Reloaded from the database on every request."""
    key = auth.session_key(db.get_settings())
    session = auth.unseal(request.cookies.get(msop_auth.SESSION_COOKIE, ""), key)
    if not msop_auth.session_valid(session, _now()):
        return None
    person = msop_store.get_person(session["pid"])
    if person is None or not msop_store.has_account(person):
        return None
    if session["ver"] != msop_store.session_version(person["id"]):
        return None  # signed out, or the password changed, since this cookie was issued
    return person


def _start_session(response, request, person_id):
    payload = msop_auth.new_session(person_id, _now(),
                                    msop_store.session_version(person_id))
    response.set_cookie(
        msop_auth.SESSION_COOKIE,
        auth.seal(payload, auth.session_key(db.get_settings())),
        httponly=True, samesite="lax", secure=request.url.scheme == "https",
        max_age=msop_auth.SESSION_HOURS * 3600, path="/")


def current_person(request):
    person = person_from_request(request)
    if person is None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    return person


OUT_OF_RANGE = object()


async def _successor_id(request):
    """The successor project id in a dependency body, or None when it is not
    plainly a whole number. Strict on purpose: anything QH's own validation might
    read differently from us (`"5.0"`, `true`, `1.5`) is refused, never let by."""
    try:
        value = (await request.json())["successor_project_id"]
    except (ValueError, KeyError, TypeError):
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return OUT_OF_RANGE if abs(value) > SQLITE_MAX_ID else value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return OUT_OF_RANGE if id_out_of_range(value) else int(value)
    return None


async def write_refusal(request):
    """The 403 for a write the signed-in person may not make, or None to let it by.

    Runs in the middleware, after the session check. An id that matches no row is
    let through so QH answers its usual 404.
    """
    path = request.url.path
    if (request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/")
            and not path.startswith("/api/msop/")
            and any(id_out_of_range(part) for part in path.split("/"))):
        # The middleware looks the project up before any route runs, and exception
        # handlers cannot catch what it raises (T-077 I1): refuse here, as QH would.
        return JSONResponse({"detail": "Not found."}, status_code=404)
    rule = msop_permissions.write_rule(request.method, path)
    if rule is None:
        return None
    person = person_from_request(request)
    if person is None:
        return None
    entity, entity_id = rule
    if entity == "manager":
        allowed, detail = bool(person["is_manager"]), msop_permissions.REFUSED_MANAGER
    else:
        if entity == "dependency_body":
            project_id = await _successor_id(request)
            if project_id is None:
                return JSONResponse(
                    {"detail": "successor_project_id must be a project id"},
                    status_code=422)
            if project_id is OUT_OF_RANGE:
                return JSONResponse(
                    {"detail": "An id is out of range."}, status_code=422)
        else:
            project_id = msop_store.project_id_of(entity, entity_id)
        if project_id is None:
            return None
        allowed = msop_permissions.can_edit_project(
            person, msop_store.assignee_ids(project_id))
        detail = msop_permissions.REFUSED_EDIT
    if not allowed:
        return JSONResponse({"detail": detail}, status_code=403)
    return None


def require_admin(request):
    person = current_person(request)
    if not person["is_admin"]:
        raise HTTPException(status_code=403, detail="Only the admin can do this.")
    return person


def _refuse(error):
    status = 409 if isinstance(error, msop_store.DuplicateHandle) else 422
    raise HTTPException(status_code=status,
                        detail=f"{error.field}: {error}")


class SignInIn(BaseModel):
    handle: str = ""
    password: str = ""


class PasswordChangeIn(BaseModel):
    current: str = ""
    new: str = ""


class PersonIn(BaseModel):
    handle: str = ""
    display_name: str = ""
    password: str = ""
    is_manager: bool = False
    is_admin: bool = False


class PersonEditIn(BaseModel):
    display_name: str | None = None
    is_manager: bool | None = None
    is_admin: bool | None = None
    disabled: bool | None = None
    password: str | None = None


DISABLED_MESSAGE = "This account is disabled. Ask the admin to enable it."


@router.post("/api/msop/session")
def sign_in(body: SignInIn, request: Request, response: Response):
    client = request.client.host if request.client else ""
    wait, ticket = msop_auth.THROTTLE.begin(body.handle, client)
    if wait:
        raise HTTPException(
            status_code=429, headers={"Retry-After": str(wait)},
            detail="Too many failed sign-ins. Wait a minute and try again.")
    state, person = msop_store.check_login_state(body.handle, body.password)
    if state == "disabled":
        # The password was right, so this is not a guess (decision 022): not counted.
        msop_auth.THROTTLE.succeeded(ticket)
        raise HTTPException(status_code=401, detail=DISABLED_MESSAGE)
    if person is None:
        # One message for an unknown handle and a wrong password.
        raise HTTPException(status_code=401, detail="Wrong handle or password.")
    msop_auth.THROTTLE.succeeded(ticket)
    _start_session(response, request, person["id"])
    return {"ok": True}


@router.delete("/api/msop/session")
def sign_out(request: Request, response: Response):
    # Ends every cookie issued for this person, so a copy of this one dies too.
    person = person_from_request(request)
    if person is not None:
        msop_store.end_sessions(person["id"])
    response.delete_cookie(msop_auth.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/api/msop/me")
def read_me(request: Request):
    person = current_person(request)
    return {key: person[key] for key in
            ("id", "handle", "display_name", "is_manager", "is_admin")}


@router.put("/api/msop/me/password")
def change_password(body: PasswordChangeIn, request: Request, response: Response):
    person = current_person(request)
    if not msop_store.verify_current(person["id"], body.current):
        raise HTTPException(status_code=403, detail="current: password is wrong")
    try:
        msop_store.set_password(person["id"], body.new)
    except msop_store.PersonError as error:
        _refuse(error)
    # Every older cookie is dead now; this browser gets a fresh one and stays in.
    _start_session(response, request, person["id"])
    return {"ok": True}


@router.get("/api/msop/people")
def read_people(request: Request, include_disabled: bool = False):
    person = current_person(request)
    return msop_store.list_people(
        include_disabled=include_disabled and person["is_admin"])


@router.post("/api/msop/people", status_code=201)
def add_person(body: PersonIn, request: Request):
    require_admin(request)
    try:
        return msop_store.create_person(
            body.handle, body.display_name, body.password,
            is_manager=body.is_manager, is_admin=body.is_admin)
    except msop_store.PersonError as error:
        _refuse(error)


@router.put("/api/msop/people/{person_id}")
def edit_person(person_id: int, body: PersonEditIn, request: Request, response: Response):
    me = require_admin(request)
    try:
        found = msop_store.change_person(
            person_id, display_name=body.display_name, is_manager=body.is_manager,
            is_admin=body.is_admin, disabled=body.disabled, password=body.password)
    except msop_store.LastAdmin as error:
        raise HTTPException(status_code=409, detail=str(error))
    except msop_store.PersonError as error:
        _refuse(error)
    if not found:
        raise HTTPException(status_code=404, detail="No such person.")
    if body.password is not None and person_id == me["id"]:
        _start_session(response, request, person_id)  # the reset ended every older cookie
    return msop_store.get_person(person_id)


# --- projects (Task 4). /api/msop/ writes skip the middleware guard, so each
# route checks its own rights: `_require_edit` (assignees and KX), except the
# people list (the Lead and KX, decision 015) and expectations (KX only). ------

def _project_or_404(project_id):
    project = db.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="No such project.")
    return project


def _require_edit(request, project_id):
    person = current_person(request)
    _project_or_404(project_id)
    if not msop_permissions.can_edit_project(
            person, msop_store.assignee_ids(project_id)):
        raise HTTPException(status_code=403, detail=msop_permissions.REFUSED_EDIT)
    return person


def _project_error(error):
    raise HTTPException(status_code=error.status, detail=error.args[0])


def _iso_date(field, value):
    try:
        parsed = date.fromisoformat(value or "")
    except (ValueError, TypeError):
        raise HTTPException(status_code=422,
                            detail=f"{field}: a date like 2026-01-31 is required")
    if not MIN_YEAR <= parsed.year <= MAX_YEAR:  # the Gantt's own bounds (T-077 N5)
        raise HTTPException(status_code=422,
                            detail=f"{field}: the year must be between {MIN_YEAR} and {MAX_YEAR}")
    return parsed.isoformat()


class ProjectIn(BaseModel):
    name: str = ""
    lead_id: int | None = None
    start_date: str = ""
    expected_end: str = ""
    account_name: str = ""
    goal: str = ""
    end_goal: str = ""
    problem_statement: str = ""


class ProjectEditIn(BaseModel):
    name: str | None = None
    goal: str | None = None
    end_goal: str | None = None
    problem_statement: str | None = None
    account_name: str | None = None
    start_date: str | None = None
    blocked_reason: str | None = None
    # What the form was loaded with, per field: a field that has moved since is
    # refused with 409 (T-077 I2). Left out, nothing is compared.
    base: dict[str, str | None] | None = None
    # The Objective form saves the stakeholder chips with the text, in one transaction
    # (T-079 N5): all or nothing. `stakeholders_base` is the list the form was loaded with.
    stakeholders: list[str] | None = None
    stakeholders_base: list[str] | None = None


class AssignmentIn(BaseModel):
    person_id: int
    role: str


class AssignmentsIn(BaseModel):
    assignments: list[AssignmentIn]
    base: list[AssignmentIn] | None = None


class StakeholdersIn(BaseModel):
    names: list[str]
    base: list[str] | None = None


@router.post("/api/msop/projects", status_code=201)
def create_project(body: ProjectIn, request: Request):
    person = current_person(request)
    if not body.name.strip():
        raise HTTPException(status_code=422, detail="name: is required")
    if body.lead_id is None:
        raise HTTPException(status_code=422, detail="lead_id: is required")
    start = _iso_date("start_date", body.start_date)
    end = _iso_date("expected_end", body.expected_end)
    if not person["is_manager"] and body.lead_id != person["id"]:
        raise HTTPException(status_code=403,
                            detail="You can only start a project with yourself as Lead.")
    try:
        return msop_store.create_project(
            body.name.strip(), body.lead_id, start, end, body.account_name,
            body.goal, body.end_goal, body.problem_statement, at=date.today(),
            author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)


@router.put("/api/msop/projects/{project_id}")
def edit_project(project_id: int, body: ProjectEditIn, request: Request):
    person = _require_edit(request, project_id)
    fields = body.model_dump(
        exclude_none=True,
        exclude={"base", "stakeholders", "stakeholders_base"})
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(status_code=422, detail="name: is required")
    if "blocked_reason" in fields:
        fields["blocked_reason"] = fields["blocked_reason"].strip()
    if "start_date" in body.model_fields_set:  # null is refused, not skipped
        fields["start_date"] = _iso_date("start_date", body.start_date)
    try:
        return msop_store.update_project(project_id, fields, at=date.today(),
                                         author=person["handle"], base=body.base,
                                         stakeholders=body.stakeholders,
                                         stakeholders_base=body.stakeholders_base)
    except msop_store.ProjectError as error:
        _project_error(error)


@router.put("/api/msop/projects/{project_id}/assignments")
def replace_assignments(project_id: int, body: AssignmentsIn, request: Request):
    person = current_person(request)
    _project_or_404(project_id)
    if not msop_permissions.can_edit_people_list(
            person, msop_store.lead_id(project_id)):
        raise HTTPException(status_code=403,
                            detail=msop_permissions.REFUSED_PEOPLE)
    try:
        msop_store.replace_assignments(
            project_id, [row.model_dump() for row in body.assignments], at=date.today(),
            may_edit=lambda lead: msop_permissions.can_edit_people_list(person, lead),
            base=([row.model_dump() for row in body.base]
                  if body.base is not None else None))
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"assignments": [row.model_dump() for row in body.assignments]}


@router.put("/api/msop/projects/{project_id}/stakeholders")
def replace_stakeholders(project_id: int, body: StakeholdersIn, request: Request):
    _require_edit(request, project_id)
    try:
        msop_store.replace_stakeholders(project_id, body.names, at=date.today(),
                                        base=body.base)
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"names": msop_store.get_stakeholders(project_id)}


@router.get("/api/msop/accounts")
def read_accounts(request: Request, q: str = ""):
    current_person(request)
    return msop_store.account_names(q)


@router.get("/api/msop/stakeholders")
def read_stakeholder_suggestions(request: Request, project_id: int):
    current_person(request)
    _project_or_404(project_id)
    return msop_store.stakeholder_suggestions(project_id)


# --- phases and the project detail (Task 5) ----------------------------------

class PhaseIn(BaseModel):
    name: str = ""
    start_date: str = ""
    end_date: str = ""
    # What the row was loaded with: a changed field is a 409 (T-079 N6). Left out, no check.
    base: dict[str, str | None] | None = None


def _phase_fields(body):
    if not body.name.strip():
        raise HTTPException(status_code=422, detail="name: is required")
    return (body.name.strip(), _iso_date("start_date", body.start_date),
            _iso_date("end_date", body.end_date))


@router.get("/api/msop/projects/{project_id}")
def read_project(project_id: int, request: Request):
    current_person(request)
    _project_or_404(project_id)
    return msop_store.project_detail(project_id)


@router.post("/api/msop/projects/{project_id}/phases", status_code=201)
def add_phase(project_id: int, body: PhaseIn, request: Request):
    person = _require_edit(request, project_id)
    name, start, end = _phase_fields(body)
    try:
        return msop_store.create_phase(project_id, name, start, end, at=date.today(),
                                       author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)


@router.put("/api/msop/phases/{phase_id}")
def edit_phase(phase_id: int, body: PhaseIn, request: Request):
    project_id = msop_store.project_id_of("phase", phase_id)
    if project_id is None:
        current_person(request)
        raise HTTPException(status_code=404, detail="No such phase.")
    person = _require_edit(request, project_id)
    name, start, end = _phase_fields(body)
    try:
        return msop_store.update_phase(phase_id, name, start, end, at=date.today(),
                                       author=person["handle"], base=body.base)
    except msop_store.ProjectError as error:
        _project_error(error)


# --- expectations (Task 6): KX only. Reading is open through the project detail. ---

# Length limits (T-047 N5). Pydantic's own 422 would name the field in a list, so
# these are checked by hand to give the "field: reason" detail every route uses.
MAX_COMMENT, MAX_EXPECTATION_TEXT, MAX_KX_COMMENT = 4000, 500, 2000


def _limit(field, value, maximum):
    if value is not None and len(value) > maximum:
        raise HTTPException(status_code=422,
                            detail=f"{field}: at most {maximum} characters")


class ExpectationIn(BaseModel):
    text: str = ""


class ExpectationEditIn(BaseModel):
    text: str | None = None
    state: Literal["met", "not_met", "not_assessed"] | None = None
    kx_comment: str | None = None


def _require_expectation_rights(request):
    person = current_person(request)
    if not msop_permissions.can_write_expectations(person):
        raise HTTPException(status_code=403, detail=msop_permissions.REFUSED_MANAGER)
    return person


def _expectation_or_404(expectation_id):
    if msop_store.get_expectation(expectation_id) is None:
        raise HTTPException(status_code=404, detail="No such expectation.")


@router.post("/api/msop/projects/{project_id}/expectations", status_code=201)
def add_expectation(project_id: int, body: ExpectationIn, request: Request):
    person = _require_expectation_rights(request)
    _project_or_404(project_id)
    if not body.text.strip():
        raise HTTPException(status_code=422, detail="text: is required")
    _limit("text", body.text.strip(), MAX_EXPECTATION_TEXT)
    return msop_store.create_expectation(
        project_id, body.text.strip(), person["handle"], at=date.today())


@router.put("/api/msop/expectations/{expectation_id}")
def edit_expectation(expectation_id: int, body: ExpectationEditIn, request: Request):
    person = _require_expectation_rights(request)
    _expectation_or_404(expectation_id)
    fields = body.model_dump(exclude_none=True)
    if "text" in fields:
        fields["text"] = fields["text"].strip()
        if not fields["text"]:
            raise HTTPException(status_code=422, detail="text: is required")
        _limit("text", fields["text"], MAX_EXPECTATION_TEXT)
    _limit("kx_comment", fields.get("kx_comment"), MAX_KX_COMMENT)
    try:
        return msop_store.update_expectation(
            expectation_id, fields, date.today(), person["handle"], at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)


@router.delete("/api/msop/expectations/{expectation_id}")
def remove_expectation(expectation_id: int, request: Request):
    person = _require_expectation_rights(request)
    _expectation_or_404(expectation_id)
    try:
        msop_store.delete_expectation(expectation_id, person["handle"], at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"ok": True}


# --- deadline moves, actual end, cancel, reopen (Task 7). Assignees and KX. ---

class DeadlineIn(BaseModel):
    to_date: str = ""
    reason: str = ""


class ActualEndIn(BaseModel):
    actual_end: str | None = None


class CancelIn(BaseModel):
    cancelled_on: str = ""
    reason: str = ""


@router.post("/api/msop/projects/{project_id}/deadline")
def move_deadline(project_id: int, body: DeadlineIn, request: Request):
    person = _require_edit(request, project_id)
    to_date = _iso_date("to_date", body.to_date)
    if not body.reason.strip():
        raise HTTPException(status_code=422, detail="reason: is required")
    try:
        msop_store.move_deadline(project_id, to_date, body.reason.strip(),
                                 person, at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return msop_store.project_detail(project_id)


@router.put("/api/msop/projects/{project_id}/actual-end")
def set_actual_end(project_id: int, body: ActualEndIn, request: Request):
    person = _require_edit(request, project_id)
    actual_end = (None if body.actual_end is None
                  else _iso_date("actual_end", body.actual_end))
    try:
        msop_store.set_actual_end(project_id, actual_end, person["handle"],
                                  at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return msop_store.project_detail(project_id)


@router.post("/api/msop/projects/{project_id}/cancel")
def cancel_project(project_id: int, body: CancelIn, request: Request):
    person = _require_edit(request, project_id)
    cancelled_on = _iso_date("cancelled_on", body.cancelled_on)
    if not body.reason.strip():
        raise HTTPException(status_code=422, detail="reason: is required")
    try:
        msop_store.cancel_project(project_id, cancelled_on, body.reason.strip(),
                                  person["handle"], at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return msop_store.project_detail(project_id)


@router.post("/api/msop/projects/{project_id}/reopen")
def reopen_project(project_id: int, request: Request):
    person = _require_edit(request, project_id)
    msop_store.reopen_project(project_id, person["handle"], at=date.today())
    return msop_store.project_detail(project_id)


async def activity_project_id(request):
    """The project a guarded QH write belongs to, found before the write runs
    (a delete would take the row with it). None for anything else."""
    rule = msop_permissions.write_rule(request.method, request.url.path)
    if rule is None or rule[0] in ("manager", "dependency_body", "dependency"):
        return None
    return msop_store.project_id_of(*rule)


# --- comments (Task 8, decision 010): everyone signed in reads; assignees and KX write. ---

class CommentIn(BaseModel):
    body: str = ""


@router.get("/api/msop/projects/{project_id}/comments")
def read_comments(project_id: int, request: Request):
    current_person(request)
    _project_or_404(project_id)
    return msop_store.list_comments(project_id)


@router.post("/api/msop/projects/{project_id}/comments", status_code=201)
def add_comment(project_id: int, body: CommentIn, request: Request):
    person = _require_edit(request, project_id)
    if not body.body.strip():
        raise HTTPException(status_code=422, detail="body: is required")
    _limit("body", body.body.strip(), MAX_COMMENT)
    return msop_store.add_comment(project_id, person, body.body.strip(), at=date.today())


# --- the bell (Task 9, decision 010): everyone signed in; read state per person. ---

@router.get("/api/msop/alerts")
def read_alerts(request: Request):
    person = current_person(request)
    today = date.today()
    msop_store.refresh_alerts(today)
    return msop_store.alerts_for(person, today)


@router.post("/api/msop/alerts/{alert_id}/read")
def mark_alert_read(alert_id: int, request: Request):
    person = current_person(request)
    if not msop_store.mark_alert_read(person, alert_id, date.today()):
        raise HTTPException(status_code=404, detail="No such alert.")
    return {"id": alert_id, "read": True}


# --- the read screens and the CSVs (Task 10, decisions 005, 006, 010) ----------

STATUS_LABEL = {"delayed": "Delayed", "active": "Active", "not_started": "Not started",
                "completed": "Completed", "cancelled": "Cancelled"}
ASSESSMENT_LABEL = {"met": "Met", "not_met": "Not met", "not_assessed": "Not assessed"}


def _filters(assignees, statuses, accounts, show_old_completed, today):
    unknown = [s for s in statuses if s not in msop_rules.STATUS_ORDER]
    if unknown:
        raise HTTPException(status_code=422, detail=f"statuses: unknown {unknown[0]}")
    return {"assignees": assignees, "statuses": statuses, "accounts": accounts,
            "show_old_completed": show_old_completed, "today": today}


def _shown(person, assignees, statuses, accounts, show_old_completed):
    """(today, all projects, projects passing the filters)."""
    current_person(person)
    today = date.today()
    f = _filters(assignees, statuses, accounts, show_old_completed, today)
    everything = msop_store.project_rows(today)
    return today, everything, [p for p in everything
                               if msop_rules.matches_filters(p, p["assignee_ids"], f)]


def _grouped_by_status(projects):
    """Row order Delayed, Active, Not started, Completed, Cancelled; inside a row the
    earliest expected end first, finished ones latest first (spec, D45)."""
    groups = []
    for status in msop_rules.STATUS_ORDER:
        mine = [p for p in projects if p["status"] == status]
        if status == "completed":
            mine.sort(key=lambda p: (p["actual_end"] or ""), reverse=True)
        elif status == "cancelled":
            mine.sort(key=lambda p: (p["cancelled_on"] or ""), reverse=True)
        else:
            mine.sort(key=lambda p: (not p["expected_end"], p["expected_end"] or "",
                                     p["name"].lower()))
        if mine:
            groups.append({"status": status, "projects": mine})
    return groups


def _cell(value):
    """A CSV cell. A leading = + - @ (or a tab or carriage return) would run as a
    formula in a spreadsheet."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _csv(filename, header, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    return Response(
        content=b"\xef\xbb\xbf" + out.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/api/msop/overview")
def read_overview(request: Request, assignees: list[int] = Query([]),
                  statuses: list[str] = Query([]), accounts: list[str] = Query([]),
                  show_old_completed: bool = False):
    today, everything, shown = _shown(request, assignees, statuses, accounts,
                                      show_old_completed)
    # Projects the filters keep, with the old-completed toggle ignored: what is
    # missing from `shown` but present here is hidden by the toggle alone.
    kept = _filters(assignees, statuses, accounts, True, today)
    passing = [p for p in everything
               if msop_rules.matches_filters(p, p["assignee_ids"], kept)]
    return {"today": today.isoformat(), "stats": msop_rules.stats(everything, today),
            "groups": _grouped_by_status(shown), "shown": len(shown),
            "hidden": len(everything) - len(shown),
            "hidden_by_filters": len(everything) - len(passing),
            "hidden_old_completed": len(passing) - len(shown)}


OVERVIEW_HEADER = [
    "Project", "Status", "Account", "Owner", "Other assignees", "Expectations met",
    "Expectations total", "Expectations met %", "Expected end", "First expected end",
    "Times moved", "Actual end", "Cancelled on", "Cancel reason", "Blockers"]


@router.get("/api/msop/overview.csv")
def read_overview_csv(request: Request, assignees: list[int] = Query([]),
                      statuses: list[str] = Query([]), accounts: list[str] = Query([]),
                      show_old_completed: bool = False):
    _, _, shown = _shown(request, assignees, statuses, accounts, show_old_completed)
    rows = []
    for group in _grouped_by_status(shown):
        for p in group["projects"]:
            others = "; ".join(a["name"] for a in p["assignees"] if a["role"] != "lead")
            rows.append([
                p["name"], STATUS_LABEL[p["status"]], p["account"], p["owner"], others,
                p["expectations_met"], p["expectations_total"], p["pct_met"],
                p["expected_end"], p["first_expected_end"], p["deadline_moves"]["count"],
                p["actual_end"], p["cancelled_on"], p["cancel_reason"],
                p["blocked_reason"]])
    return _csv("project-status.csv", OVERVIEW_HEADER, rows)


def _window_date(field, value, fallback):
    if value is None:
        return fallback
    try:
        found = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{field}: must be yyyy-mm-dd")
    if not 2000 <= found.year <= 2100:
        raise HTTPException(status_code=422, detail=f"{field}: year must be 2000 to 2100")
    return found


def _bar_end(project, today):
    """Where the bar stops: the actual end, the cancelled date, today for a late
    one, else the expected end."""
    if project["status"] == "cancelled":
        return project["cancelled_on"]
    if project["status"] == "completed":
        return project["actual_end"]
    if project["status"] == "delayed":
        return today.isoformat()
    return project["expected_end"]


def _local_iso(stamp, tz=None):
    day = msop_rules.local_day(stamp, tz)
    return day.isoformat() if day else ""


def _segments(project, tz=None):
    """Segment 1 runs from the start to the first expected end; each move adds one
    to its new date, with the reason and who moved it."""
    first = project["first_expected_end"] or project["expected_end"]
    if not (project["start_date"] and first):
        return []
    found = [{"from": project["start_date"], "to": first, "reason": None,
              "moved_by": None, "moved_on": None}]
    for change in project["deadline_log"]:
        found.append({"from": change["from_date"], "to": change["to_date"],
                      "reason": change["reason"], "moved_by": change["moved_by"],
                      "moved_on": _local_iso(change["changed_at"], tz)})
    return found


@router.get("/api/msop/gantt")
def read_gantt(request: Request, assignees: list[int] = Query([]),
               statuses: list[str] = Query([]), accounts: list[str] = Query([]),
               show_old_completed: bool = False,
               from_: str | None = Query(None, alias="from"), to: str | None = None):
    today, everything, shown = _shown(request, assignees, statuses, accounts,
                                      show_old_completed)
    default = msop_rules.today_window(today)
    window_from = _window_date("from", from_, date.fromisoformat(default["from"]))
    window_to = _window_date("to", to, date.fromisoformat(default["to"]))
    if window_from > window_to:
        raise HTTPException(status_code=422, detail="to: must be on or after from")
    if window_to > msop_rules.years_after(window_from, MAX_WINDOW_YEARS):
        raise HTTPException(status_code=422,
                            detail=f"to: at most {MAX_WINDOW_YEARS} years after from")
    # What the completed toggle alone hides, as on the overview (same count rule).
    kept = _filters(assignees, statuses, accounts, True, today)
    shown_ids = {p["id"] for p in shown}

    def in_window(p):
        end = _bar_end(p, today)
        return bool(p["start_date"] and end
                    and p["start_date"] <= window_to.isoformat()
                    and end >= window_from.isoformat())

    # Only archived projects that would then give a lane (T-074 N2).
    hidden_old = sum(1 for p in everything
                     if p["id"] not in shown_ids and in_window(p)
                     and msop_rules.matches_filters(p, p["assignee_ids"], kept))
    lanes = []
    for p in shown:
        end = _bar_end(p, today)
        if not in_window(p):
            continue  # no start or end to draw, or outside the window
        lanes.append({
            "id": p["id"], "name": p["name"], "status": p["status"],
            "account": p["account"], "owner": p["owner"],
            "start_date": p["start_date"], "expected_end": p["expected_end"],
            "actual_end": p["actual_end"], "cancelled_on": p["cancelled_on"],
            "bar_end": end, "ended": p["ended"], "segments": _segments(p),
            "days_to_deadline": p["days_to_deadline"],
            "deadline_moves": p["deadline_moves"], "blocked_reason": p["blocked_reason"],
            "assignees": p["assignees"], "milestones": p["milestones"],
            "pct_met": p["pct_met"], "expectations_total": p["expectations_total"],
            "expectations": [{"text": e["text"], "state": e["state"]}
                             for e in p["expectations"]],
            "phases": [{"id": ph["id"], "name": ph["name"],
                        "start_date": ph["start_date"], "end_date": ph["end_date"]}
                       for ph in p["phases"]]})
    lanes.sort(key=lambda lane: (lane["start_date"], lane["expected_end"] or "9999",
                                 lane["name"].lower()))
    return {"from": window_from.isoformat(), "to": window_to.isoformat(),
            "today": today.isoformat(), "stats": msop_rules.stats(everything, today),
            "hidden_old_completed": hidden_old, "lanes": lanes}


def _expectation_groups(shown, assignees, projects=(), states=()):
    """Person, then project. An expectation appears once under each person on the
    project; with an assignee filter only the ticked people are listed. The Project
    filter keeps the ticked projects. The Assessment filter keeps the matching items
    and drops projects with none; `summary` still counts the whole project, so the
    percentages do not change with the filter. Projects go by urgency, then name."""
    unknown = [s for s in states if s not in ASSESSMENT_LABEL]
    if unknown:
        raise HTTPException(status_code=422, detail=f"states: unknown {unknown[0]}")
    people = {}
    for p in shown:
        if projects and p["id"] not in projects:
            continue
        items = [e for e in p["expectations"] if not states or e["state"] in states]
        if states and not items:
            continue
        summary = {"met": sum(e["state"] == "met" for e in p["expectations"]),
                   "total": len(p["expectations"])}
        for a in p["assignees"]:
            if assignees and a["person_id"] not in assignees:
                continue
            entry = people.setdefault(a["person_id"], {
                "person": {"id": a["person_id"], "display_name": a["name"]},
                "projects": []})
            entry["projects"].append({
                "id": p["id"], "name": p["name"], "account": p["account"],
                "status": p["status"], "role": a["role"],
                "expectations": items, "summary": summary})
    groups = sorted(people.values(), key=lambda g: g["person"]["display_name"].lower())
    for group in groups:
        group["projects"].sort(key=lambda p: (msop_rules.STATUS_ORDER.index(p["status"]),
                                              p["name"].lower()))
    return groups


@router.get("/api/msop/expectations")
def read_expectations(request: Request, assignees: list[int] = Query([]),
                      statuses: list[str] = Query([]), accounts: list[str] = Query([]),
                      show_old_completed: bool = False, projects: list[int] = Query([]),
                      states: list[str] = Query([])):
    today, _, shown = _shown(request, assignees, statuses, accounts, show_old_completed)
    # The Project dropdown lists the projects the other filters keep, so a ticked
    # project never makes the others vanish from the list. A project with nobody on it
    # can never appear in a group, so it is not offered (T-074 N1).
    choices = sorted(({"id": p["id"], "name": p["name"]} for p in shown if p["assignees"]),
                     key=lambda c: c["name"].lower())
    return {"today": today.isoformat(), "choices": choices,
            "groups": _expectation_groups(shown, assignees, projects, states)}


@router.get("/api/msop/expectations.csv")
def read_expectations_csv(request: Request, assignees: list[int] = Query([]),
                          statuses: list[str] = Query([]), accounts: list[str] = Query([]),
                          show_old_completed: bool = False, projects: list[int] = Query([]),
                          states: list[str] = Query([])):
    _, _, shown = _shown(request, assignees, statuses, accounts, show_old_completed)
    rows = [[g["person"]["display_name"], p["name"], p["account"],
             STATUS_LABEL[p["status"]], ("Lead" if p["role"] == "lead" else p["role"]), e["text"],
             ASSESSMENT_LABEL[e["state"]], e["kx_comment"], e["assessed_on"]]
            for g in _expectation_groups(shown, assignees, projects, states)
            for p in g["projects"] for e in p["expectations"]]
    return _csv("project-expectations.csv",
                ["Person", "Project", "Account", "Project status", "Role on project",
                 "Expectation", "Assessment", "KX comment", "Assessed on"], rows)


def _performance(request, year, statuses, accounts):
    """Managers only, decision 005. Checked before any number is built."""
    person = current_person(request)
    if not person["is_manager"]:
        raise HTTPException(status_code=403, detail=msop_permissions.REFUSED_MANAGER)
    today = date.today()
    year = today.year if year is None else year
    f = _filters([], statuses, accounts, True, today)
    projects = msop_store.project_rows(today)
    # Decisions 018 (QS3) and 019: a row for everyone assigned to a project that
    # runs in the year, or that has an item judged in it, leavers included, and
    # for nobody else.
    entries = []
    for p in msop_store.list_people(include_disabled=True):
        theirs = [x for x in projects if p["id"] in x["assignee_ids"]]
        if any(msop_rules.project_status(x, today) != "cancelled"
               and msop_rules.counts_in_year(x, year, today) for x in theirs):
            entries.append({"person": {"id": p["id"], "display_name": p["display_name"]},
                            "projects": theirs})
    rows = msop_rules.performance(entries, year, f, today)
    # M: every project that is not Cancelled, any year, no filters (decision 020).
    total = sum(1 for p in projects if msop_rules.project_status(p, today) != "cancelled")
    counts = (_distinct_projects(rows), total)
    return year, rows, counts, msop_rules.performance_years(projects, today)


def _distinct_projects(rows):
    return len({p["id"] for r in rows for p in r["projects"]})


@router.get("/api/msop/performance")
def read_performance(request: Request, year: int | None = Query(None, ge=2000, le=2100),
                     statuses: list[str] = Query([]), accounts: list[str] = Query([])):
    year, rows, (count, total), years = _performance(request, year, statuses, accounts)
    return {"year": year, "rows": rows, "years": years,
            "project_count": count, "project_total": total}


@router.get("/api/msop/performance.csv")
def read_performance_csv(request: Request, year: int | None = Query(None, ge=2000, le=2100),
                         statuses: list[str] = Query([]), accounts: list[str] = Query([])):
    year, rows, (count, _), _ = _performance(request, year, statuses, accounts)
    if not count:
        rows = []  # as the screen: nothing matches, so no rows (T-076 N9)
    return _csv(f"performance-tracking-{year}.csv",
                ["Person", "Year", "Projects", "Accounts", "Projects completed",
                 "Completed on time", "% projects completed on time",
                 "Expectations assessed", "Expectations met", "% expectations met"],
                [[r["person"]["display_name"], year, len(r["projects"]),
                  "; ".join(r["accounts"]), r["completed"], r["on_time"],
                  r["pct_on_time"], r["assessed"], r["met"], r["pct_met"]]
                 for r in rows])
