"""Sign-in, people and the admin's people routes. Thin: rules live in msop_auth / msop_store."""

import csv
import io
import hashlib
import hmac
import logging
import re
import time
from urllib.parse import urlsplit, urlunsplit
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from app import auth, db, msop_auth, msop_locks, msop_permissions, msop_rules, msop_store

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
    msop_store.ACTOR.set(person["id"])   # "Last updated by", for whatever write follows
    return person


def _start_session(response, request, person_id, sso=False):
    payload = msop_auth.new_session(person_id, _now(),
                                    msop_store.session_version(person_id), sso=sso)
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


def lock_refusal(request):
    """423 when the section this write belongs to is held by somebody else (decision 025)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    found = msop_locks.section_for(request.method, request.url.path)
    person = person_from_request(request)
    if found is None or person is None:
        return None
    entity, entity_id, section = found
    if entity and entity_id is None:
        # T-112: on a locked route any segment that is not plain digits ("1.0", "+1", "1_0",
        # words too) is a 404, never a way past the lock. One rule for locked routes only;
        # unlocked writes are unchanged.
        return JSONResponse({"detail": "Not found."}, status_code=404)
    project_id = entity_id
    if entity not in (None, "project"):
        if entity_id >= 2**62:
            return None
        project_id = msop_store.project_id_of(entity, entity_id)
        if project_id is None:
            return None
    elif entity == "project" and entity_id >= 2**62:
        return None
    detail = msop_locks.LOCKS.refusal(project_id, section, person["id"])
    if detail:
        return JSONResponse({"detail": detail}, status_code=423)
    return None


def require_admin(request):
    person = current_person(request)
    if not person["is_admin"]:
        raise HTTPException(status_code=403, detail="Only the admin can do this.")
    return person


def _refuse(error):
    status = 409 if isinstance(
        error, (msop_store.DuplicateHandle, msop_store.DuplicateSsoUsername)) else 422
    raise HTTPException(status_code=status,
                        detail=f"{error.field}: {error}")


class SignInIn(BaseModel):
    handle: str = ""
    password: str = ""


class PasswordChangeIn(BaseModel):
    current: str = ""
    new: str = ""


class PersonIn(BaseModel):
    sso_username: str = ""
    handle: str = ""
    display_name: str = ""
    password: str = ""
    is_manager: bool = False
    is_admin: bool = False


class PersonEditIn(BaseModel):
    sso_username: str | None = None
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
    was_sso = False
    if person is not None:
        session = auth.unseal(request.cookies.get(msop_auth.SESSION_COOKIE, ""),
                              auth.session_key(db.get_settings()))
        was_sso = bool(session and session.get("sso"))
        msop_store.end_sessions(person["id"])
    response.delete_cookie(msop_auth.SESSION_COOKIE, path="/")
    answer = {"ok": True}
    if was_sso and msop_auth.sso_enabled():
        url = _sso_logout_url(request)
        if url:
            answer["logout_url"] = url   # the browser goes on to end the Keycloak session too
    return answer


# --- Keycloak sign-in (decision 027) -----------------------------------------
# A second way to get the same `msop_session`. QH's gate stays hidden; only its helper
# functions in `auth` are reused. Settings come from the environment, never the database.

SSO_MESSAGES = {
    "unknown": "No account matches this company sign-in. Ask the admin to add you.",
    "disabled": DISABLED_MESSAGE,
    "linked": "This username is already linked to a different company account. "
              "Ask the admin.",
    "state": "That sign-in did not start here or took too long. Please try again.",
    "token": "The company sign-in could not be checked. Try again, or use your password.",
    "cancelled": "The company sign-in was cancelled.",
    "unavailable": "The company sign-in service could not be reached. "
                   "Use your password for now.",
    "config": "Company sign-in is not set up yet. Use your password for now.",
}


def _sso_redirect_uri(request, config):
    return config["redirect_uri"] or (str(request.base_url).rstrip("/")
                                      + msop_auth.SSO_CALLBACK_PATH)


def _check_realm(metadata, config):
    """The realm's discovery document must name the configured issuer (a trailing slash
    aside) and every endpoint we use must be https. Raises `auth.AuthError` otherwise. This
    never consults QH's allow-http switch: an http realm needs a separate decision (decision 027)."""
    if str(metadata["issuer"]).rstrip("/") != config["issuer"].rstrip("/"):
        raise auth.AuthError("The discovery document names another issuer.")
    for field in ("authorization_endpoint", "token_endpoint", "end_session_endpoint"):
        value = metadata.get(field)
        if field == "end_session_endpoint" and not value:
            continue
        if not isinstance(value, str) or urlsplit(value).scheme != "https":
            raise auth.AuthError(f"The discovery document's {field} is not https.")
    return metadata


def _session_is_sso(request):
    session = auth.unseal(request.cookies.get(msop_auth.SESSION_COOKIE, ""),
                          auth.session_key(db.get_settings()))
    return bool(session and session.get("sso"))


def _sso_logout_url(request):
    """Keycloak's end-session URL returning to our sign-in page, or None."""
    config = msop_auth.sso_config()
    if not config["complete"]:
        return None
    try:
        metadata = auth.fetch_metadata(config["issuer"])
        _check_realm(metadata, config)
    except auth.AuthError:
        return None
    parts = urlsplit(_sso_redirect_uri(request, config))
    back = urlunsplit((parts.scheme, parts.netloc, "/msop/signin", "", ""))
    return auth.logout_url(metadata, back, config["client_id"])


SSO_LOG = logging.getLogger("uvicorn.error")
SSO_LOG_CLOCK = time.monotonic
SSO_LOG_STATE = {}          # code -> [time last logged, refusals held back since]
SSO_LOG_SECONDS = 60


def _sso_refusal(request, code):
    # One line: the refusal code and the realm's host. Never the secret, the code, a token,
    # the `sub` or the error text (they can quote the realm's answer).
    # Anyone can reach the callback, so a code is written at most once a minute, with the
    # number held back in between (T-094 N3).
    now = SSO_LOG_CLOCK()
    last, held = SSO_LOG_STATE.get(code, (None, 0))
    if last is None or now - last >= SSO_LOG_SECONDS:
        host = msop_auth.issuer_host(msop_auth.sso_config()["issuer"]) or "none"
        extra = f"; {held} similar since the last line" if held else ""
        SSO_LOG.warning("SSO sign-in refused: %s (issuer host %s)%s", code, host, extra)
        SSO_LOG_STATE[code] = (now, 0)
    else:
        SSO_LOG_STATE[code] = (last, held + 1)
    response = RedirectResponse(f"/msop/signin?sso_error={code}", status_code=303)
    response.delete_cookie(msop_auth.SSO_TRANSACTION_COOKIE, path="/msop/sso")
    return response


def _sso_or_404():
    if not msop_auth.sso_enabled():
        raise HTTPException(status_code=404, detail="Not found.")


@router.get("/msop/sso/login")
def sso_login(request: Request, next: str = "/"):
    _sso_or_404()
    config = msop_auth.sso_config()
    if not config["complete"]:
        return _sso_refusal(request, "config")
    try:
        metadata = auth.fetch_metadata(config["issuer"])
    except auth.AuthError:
        return _sso_refusal(request, "unavailable")
    try:
        _check_realm(metadata, config)
    except auth.AuthError:
        return _sso_refusal(request, "token")
    state, nonce = auth.random_token(), auth.random_token()
    transaction = auth.new_transaction(state, nonce, msop_auth.safe_destination(next), False)
    target = auth.authorize_url(metadata, config["client_id"],
                                _sso_redirect_uri(request, config), state, nonce)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        msop_auth.SSO_TRANSACTION_COOKIE,
        auth.seal(transaction, auth.session_key(db.get_settings())),
        httponly=True, samesite="lax", secure=request.url.scheme == "https",
        max_age=auth.TRANSACTION_MINUTES * 60, path="/msop/sso")
    return response


@router.get("/msop/sso/callback")
def sso_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    _sso_or_404()
    key = auth.session_key(db.get_settings())
    transaction = auth.unseal(request.cookies.get(msop_auth.SSO_TRANSACTION_COOKIE, ""), key)
    if (transaction is None or not state
            or not hmac.compare_digest(str(transaction.get("state", "")), state)):
        return _sso_refusal(request, "state")
    if error or not code:
        return _sso_refusal(request, "cancelled")
    config = msop_auth.sso_config()
    if not config["complete"]:
        return _sso_refusal(request, "config")
    try:
        metadata = auth.fetch_metadata(config["issuer"])
    except auth.AuthError:
        return _sso_refusal(request, "unavailable")
    try:
        _check_realm(metadata, config)
        tokens = auth.exchange_code(metadata, config["client_id"], config["secret"], code,
                                    _sso_redirect_uri(request, config))
        claims = auth.claims_from_id_token(tokens["id_token"])
        auth.check_claims(claims, config["issuer"], config["client_id"],
                          transaction.get("nonce", ""))
        if claims.get("azp") not in (None, config["client_id"]):
            raise auth.AuthError("The token's authorized party is another client.")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise auth.AuthError("The token carries no subject.")
    except auth.AuthError:
        return _sso_refusal(request, "token")
    username = claims.get("preferred_username")
    outcome, person = msop_store.match_sso_person(
        subject.strip(), username if isinstance(username, str) else "")
    if person is None:
        return _sso_refusal(request, outcome)
    response = RedirectResponse(msop_auth.safe_destination(transaction.get("next")),
                                status_code=303)
    response.delete_cookie(msop_auth.SSO_TRANSACTION_COOKIE, path="/msop/sso")
    _start_session(response, request, person["id"], sso=True)
    return response


@router.get("/api/msop/me")
def read_me(request: Request):
    person = current_person(request)
    me = {key: person[key] for key in ("id", "handle", "display_name", "is_manager", "is_admin")}
    sent = request.headers.get("x-msop-client", "")
    me["echo"] = echo_tag(sent) if re.fullmatch(r"[A-Za-z0-9-]{1,40}", sent) else ""
    return me


@router.put("/api/msop/me/password")
def change_password(body: PasswordChangeIn, request: Request, response: Response):
    person = current_person(request)
    if not msop_store.verify_current(person["id"], body.current):
        raise HTTPException(status_code=403, detail="current: password is wrong")
    try:
        msop_store.set_password(person["id"], body.new)
    except msop_store.PersonError as error:
        _refuse(error)
    # Every older cookie is dead now; this browser gets a fresh one and stays in. It keeps its
    # company-account marker, so sign-out still ends the Keycloak session (T-092 N1).
    _start_session(response, request, person["id"], sso=_session_is_sso(request))
    return {"ok": True}


@router.get("/api/msop/people")
def read_people(request: Request, include_disabled: bool = False):
    person = current_person(request)
    return msop_store.list_people(
        include_disabled=include_disabled and person["is_admin"],
        with_sso=bool(person["is_admin"]))


@router.post("/api/msop/people", status_code=201)
def add_person(body: PersonIn, request: Request):
    admin = require_admin(request)
    try:
        return msop_store.create_person(
            body.handle, body.display_name, body.password,
            is_manager=body.is_manager, is_admin=body.is_admin,
            sso_username=body.sso_username, author=admin["handle"])
    except msop_store.PersonError as error:
        _refuse(error)


@router.put("/api/msop/people/{person_id}")
def edit_person(person_id: int, body: PersonEditIn, request: Request, response: Response):
    me = require_admin(request)
    try:
        found = msop_store.change_person(
            person_id, display_name=body.display_name, is_manager=body.is_manager,
            is_admin=body.is_admin, disabled=body.disabled, password=body.password,
            sso_username=body.sso_username, author=me["handle"])
    except msop_store.LastAdmin as error:
        raise HTTPException(status_code=409, detail=str(error))
    except msop_store.PersonError as error:
        _refuse(error)
    if not found:
        raise HTTPException(status_code=404, detail="No such person.")
    if body.password is not None and person_id == me["id"]:
        _start_session(response, request, person_id,
                       sso=_session_is_sso(request))  # the reset ended every older cookie
    return msop_store.get_person(person_id, with_sso=True)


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
    delay_reason: str | None = None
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


MOVED_FIELDS = ("Problem statement and End goal now live in Current and desired state. "
                "Reload the page.")


def _refuse_moved_fields(body):
    """A tab left open from before decision 023 still sends the old Objective fields; they
    are no longer read anywhere, so saving them would lose the text without a word (T-083 N8)."""
    if {"end_goal", "problem_statement"} & body.model_fields_set:
        raise HTTPException(status_code=422, detail=MOVED_FIELDS)


@router.post("/api/msop/projects", status_code=201)
def create_project(body: ProjectIn, request: Request):
    person = current_person(request)
    _refuse_moved_fields(body)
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
        account_name = msop_store.pick_account(body.account_name)
        return msop_store.create_project(
            body.name.strip(), body.lead_id, start, end, account_name,
            body.goal, body.end_goal, body.problem_statement, at=date.today(),
            author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)


@router.put("/api/msop/projects/{project_id}")
def edit_project(project_id: int, body: ProjectEditIn, request: Request):
    person = _require_edit(request, project_id)
    _refuse_moved_fields(body)
    fields = body.model_dump(
        exclude_none=True,
        exclude={"base", "stakeholders", "stakeholders_base"})
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(status_code=422, detail="name: is required")
    if "blocked_reason" in fields:
        fields["blocked_reason"] = fields["blocked_reason"].strip()
    if "delay_reason" in fields:
        fields["delay_reason"] = fields["delay_reason"].strip()
        _limit("delay_reason", fields["delay_reason"], MAX_DELAY_REASON)
    if "start_date" in body.model_fields_set:  # null is refused, not skipped
        fields["start_date"] = _iso_date("start_date", body.start_date)
    try:
        if "account_name" in fields:     # a pick from the list; the project's own account stays valid
            current = msop_store.project_detail(project_id)["account"] or ""
            fields["account_name"] = msop_store.pick_account(fields["account_name"], current)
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


# --- Settings lists (decision 023): read by everyone signed in, written by supervisors and
# the admin. The rights are checked before anything else, so a refusal never hints at what exists. ---

def _require_settings(request):
    person = current_person(request)
    if not msop_permissions.can_edit_settings(person):
        raise HTTPException(status_code=403, detail=msop_permissions.REFUSED_SETTINGS)
    return person


def _settings_call(work):
    try:
        return work()
    except msop_store.ProjectError as error:
        _project_error(error)


class AccountIn(BaseModel):
    name: str = ""


class AccountEditIn(BaseModel):
    name: str | None = None
    retired: bool | None = None
    # What the row was loaded with: a changed field is a 409 (T-083 I4). Left out, no check.
    base: dict[str, str | bool | None] | None = None


@router.get("/api/msop/account-list")
def read_account_list(request: Request):
    current_person(request)
    return msop_store.list_accounts()


@router.post("/api/msop/accounts", status_code=201)
def add_account(body: AccountIn, request: Request):
    _require_settings(request)
    return _settings_call(lambda: msop_store.create_account(body.name))


@router.put("/api/msop/accounts/{account_id}")
def edit_account(account_id: int, body: AccountEditIn, request: Request):
    _require_settings(request)
    return _settings_call(lambda: msop_store.update_account(account_id, body.name, body.retired, body.base))


class LogoIn(BaseModel):
    mime: str = ""
    data: str = ""            # the file, base64 (decision 029: no multipart, no new package)
    base: dict[str, str | None] | None = None    # {"logo_version": ...} the page loaded


@router.put("/api/msop/accounts/{account_id}/logo")
def put_account_logo(account_id: int, body: LogoIn, request: Request):
    _require_settings(request)
    base = (body.base["logo_version"] if body.base and "logo_version" in body.base
            else msop_store.LOGO_UNCHECKED)
    return _settings_call(lambda: msop_store.set_account_logo(account_id, body.mime, body.data, base))


@router.delete("/api/msop/accounts/{account_id}/logo", status_code=204)
def delete_account_logo(account_id: int, request: Request, base: str | None = None):
    _require_settings(request)
    # `?base=` is the logo_version the page loaded; left out, no check (as for PUT).
    checked = msop_store.LOGO_UNCHECKED if base is None else base
    _settings_call(lambda: msop_store.clear_account_logo(account_id, checked))
    return Response(status_code=204)


@router.get("/api/msop/accounts/{account_id}/logo")
def get_account_logo(account_id: int, request: Request):
    current_person(request)
    found = msop_store.get_account_logo(account_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Not found.")
    mime, data = found
    # No Cache-Control here: the app-wide no-store for /api/msop/ applies.
    return Response(content=data, media_type=mime,
                    headers={"X-Content-Type-Options": "nosniff"})


class TemplateIn(BaseModel):
    text: str = ""
    base: str | None = None      # the wording the edit started from (T-083 I4)


@router.get("/api/msop/target-templates")
def read_templates(request: Request):
    current_person(request)
    return msop_store.list_templates()


@router.post("/api/msop/target-templates", status_code=201)
def add_template(body: TemplateIn, request: Request):
    _require_settings(request)
    return _settings_call(lambda: msop_store.create_template(body.text))


@router.put("/api/msop/target-templates/{template_id}")
def edit_template(template_id: int, body: TemplateIn, request: Request):
    _require_settings(request)
    return _settings_call(lambda: msop_store.update_template(template_id, body.text, body.base))


@router.delete("/api/msop/target-templates/{template_id}")
def remove_template(template_id: int, request: Request):
    _require_settings(request)
    _settings_call(lambda: msop_store.delete_template(template_id))
    return {"ok": True}


class StateRowTemplateIn(BaseModel):
    current_state: str = ""
    negative_effects: str = ""
    desired_state: str = ""
    business_outcomes: str = ""
    base: dict[str, str | None] | None = None     # the boxes the edit started from


def _template_boxes(body):
    boxes = {k: (getattr(body, k) or "").strip() for k in msop_store.STATE_BOXES}
    for key, value in boxes.items():
        _limit(key, value, MAX_STATE_BOX)
    if not any(boxes.values()):
        raise HTTPException(status_code=422, detail="current_state: write something in at least one box")
    return boxes


@router.get("/api/msop/state-row-templates")
def read_state_row_templates(request: Request):
    current_person(request)
    return msop_store.list_state_row_templates()


@router.post("/api/msop/state-row-templates", status_code=201)
def add_state_row_template(body: StateRowTemplateIn, request: Request):
    _require_settings(request)
    return msop_store.create_state_row_template(_template_boxes(body))


@router.put("/api/msop/state-row-templates/{template_id}")
def edit_state_row_template(template_id: int, body: StateRowTemplateIn, request: Request):
    _require_settings(request)
    boxes = _template_boxes(body)
    return _settings_call(lambda: msop_store.update_state_row_template(template_id, boxes, body.base))


@router.delete("/api/msop/state-row-templates/{template_id}")
def remove_state_row_template(template_id: int, request: Request):
    _require_settings(request)
    _settings_call(lambda: msop_store.delete_state_row_template(template_id))
    return {"ok": True}


class GovernanceIn(BaseModel):
    text: str = ""
    base: str | None = None      # the text the edit started from (T-083 I4)


MAX_STANDARD = 200


@router.get("/api/msop/governance")
def read_governance(request: Request):
    current_person(request)
    found = msop_store.get_setting("update_standard")
    return {"text": found["value"], "updated_by": found["updated_by"],
            "updated_at": found["updated_at"]}


@router.put("/api/msop/governance")
def save_governance(body: GovernanceIn, request: Request):
    person = _require_settings(request)
    text = body.text.strip()
    if len(text) > MAX_STANDARD:
        raise HTTPException(status_code=422, detail=f"Use {MAX_STANDARD} characters or fewer.")
    if body.base is not None and body.base.strip() != msop_store.get_setting("update_standard")["value"]:
        raise HTTPException(status_code=409, detail=msop_store.STALE_MESSAGE)
    msop_store.set_setting("update_standard", text, person["id"])
    return read_governance(request)


class LabelsIn(BaseModel):
    statuses: dict[str, str] | None = None
    assessments: dict[str, str] | None = None
    # {"statuses": {key: shown}, "assessments": {...}} as loaded: a key whose name has changed
    # since is a 409 (T-083 I4). Left out, no check.
    base: dict[str, dict[str, str]] | None = None


@router.get("/api/msop/labels")
def read_labels(request: Request):
    current_person(request)
    return msop_store.get_labels()


@router.put("/api/msop/labels")
def save_labels(body: LabelsIn, request: Request):
    _require_settings(request)
    _settings_call(lambda: msop_store.set_labels(body.statuses, body.assessments, body.base))
    return msop_store.get_labels()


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


# --- milestones under phases (decision 026) ---

class MilestoneIn(BaseModel):
    name: str = ""
    target_date: str = ""
    phase_id: int | None = None


class MilestoneEditIn(BaseModel):
    name: str | None = None
    target_date: str | None = None
    phase_id: int | None = None
    achieved: bool | None = None
    base: dict[str, str | None] | None = None


def _milestone_date(value):
    return _iso_date("target_date", value) if (value or "").strip() else ""


@router.post("/api/msop/projects/{project_id}/milestones", status_code=201)
def add_milestone(project_id: int, body: MilestoneIn, request: Request):
    person = _require_edit(request, project_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="name: is required")
    target = _milestone_date(body.target_date)
    try:
        return msop_store.create_milestone(project_id, body.phase_id, name, target,
                                           at=date.today(), author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)


def _milestone_project(request, milestone_id):
    project_id = msop_store.project_id_of("milestone", milestone_id) \
        if not id_out_of_range(str(milestone_id)) else None
    if project_id is None:
        current_person(request)
        raise HTTPException(status_code=404, detail="No such milestone.")
    return _require_edit(request, project_id)


@router.put("/api/msop/milestones/{milestone_id}")
def edit_milestone(milestone_id: int, body: MilestoneEditIn, request: Request):
    person = _milestone_project(request, milestone_id)
    fields = {}
    if "name" in body.model_fields_set:
        fields["name"] = (body.name or "").strip()
        if not fields["name"]:
            raise HTTPException(status_code=422, detail="name: is required")
    if "target_date" in body.model_fields_set:
        fields["target_date"] = _milestone_date(body.target_date)
    if "phase_id" in body.model_fields_set:      # null is refused: a milestone is never moved out
        if body.phase_id is None:
            raise HTTPException(status_code=422, detail="phase_id: choose a phase of this project")
        fields["phase_id"] = body.phase_id
    if body.achieved is not None:
        fields["achieved"] = body.achieved
    try:
        return msop_store.update_milestone(milestone_id, fields, body.base, at=date.today(),
                                           author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)


@router.delete("/api/msop/milestones/{milestone_id}")
def remove_milestone(milestone_id: int, request: Request):
    person = _milestone_project(request, milestone_id)
    try:
        msop_store.delete_milestone(milestone_id, at=date.today(), author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"ok": True}


@router.delete("/api/msop/phases/{phase_id}")
def remove_phase(phase_id: int, request: Request):
    project_id = msop_store.project_id_of("phase", phase_id) \
        if not id_out_of_range(str(phase_id)) else None
    if project_id is None:
        current_person(request)
        raise HTTPException(status_code=404, detail="No such phase.")
    person = _require_edit(request, project_id)
    try:
        removed = msop_store.delete_phase(phase_id, at=date.today(), author=person["handle"])
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"ok": True, "milestones_removed": removed}


# --- expectations (Task 6): KX only. Reading is open through the project detail. ---

# Length limits (T-047 N5). Pydantic's own 422 would name the field in a list, so
# these are checked by hand to give the "field: reason" detail every route uses.
MAX_COMMENT, MAX_EXPECTATION_TEXT, MAX_KX_COMMENT = 4000, 500, 2000
MAX_DELAY_REASON = 1000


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


# --- the Current and desired state table (decision 023): assignees and supervisors. ---

MAX_STATE_BOX = 1000


class StateRowIn(BaseModel):
    current_state: str = ""
    negative_effects: str = ""
    desired_state: str = ""
    business_outcomes: str = ""


class StateRowEditIn(BaseModel):
    current_state: str | None = None
    negative_effects: str | None = None
    desired_state: str | None = None
    business_outcomes: str | None = None
    achieved: bool | None = None
    base: dict[str, str | None] | None = None


def _state_row_project(row_id):
    row = msop_store.get_state_row(row_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such row.")
    return row["project_id"]


@router.post("/api/msop/projects/{project_id}/state-rows", status_code=201)
def add_state_row(project_id: int, body: StateRowIn, request: Request):
    person = _require_edit(request, project_id)
    boxes = {k: v.strip() for k, v in body.model_dump().items()}
    for key, value in boxes.items():
        _limit(key, value, MAX_STATE_BOX)
    if not any(boxes.values()):
        raise HTTPException(status_code=422, detail="current_state: write something in at least one box")
    return msop_store.create_state_row(project_id, boxes, person["handle"], at=date.today())


@router.put("/api/msop/state-rows/{row_id}")
def edit_state_row(row_id: int, body: StateRowEditIn, request: Request):
    person = current_person(request)
    project_id = _state_row_project(row_id)
    _require_edit(request, project_id)
    fields = body.model_dump(exclude_none=True, exclude={"base"})
    for key in msop_store.STATE_BOXES:
        if key in fields:
            fields[key] = fields[key].strip()
            _limit(key, fields[key], MAX_STATE_BOX)
    try:
        return msop_store.update_state_row(row_id, fields, body.base, person["handle"],
                                           at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)


@router.delete("/api/msop/state-rows/{row_id}")
def remove_state_row(row_id: int, request: Request):
    person = current_person(request)
    project_id = _state_row_project(row_id)
    _require_edit(request, project_id)
    try:
        msop_store.delete_state_row(row_id, person["handle"], at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"ok": True}


# --- deadline moves, actual end, cancel, reopen (Task 7). Assignees and supervisors. ---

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


_LIVE_SETTINGS = {"accounts": "accounts", "target-templates": "templates",
                  "state-row-templates": "templates",
                  "governance": "governance", "labels": "labels"}


def live_project_id(method, path):
    """The project an /api write is about, found before it runs (a delete would take the
    row with it), or None. Written for the live-editing message only, so it never refuses
    anything: an id SQLite cannot hold is just "no project" here, and the route answers 404."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    path = path.rstrip("/")
    match = re.fullmatch(r"/api/(?:msop/)?projects/(\d+)(?:/.*)?", path)
    if match:
        return None if id_out_of_range(match.group(1)) else int(match.group(1))
    for pattern, entity in ((r"/api/msop/state-rows/(\d+)", "state_row"),
                            (r"/api/msop/comments/(\d+)", "comment"),
                            (r"/api/msop/expectations/(\d+)", "expectation"),
                            (r"/api/msop/phases/(\d+)", "phase"),
                            (r"/api/msop/milestones/(\d+)", "milestone"),
                            (r"/api/phases/(\d+)(?:/.*)?", "phase"),
                            (r"/api/milestones/(\d+)", "milestone"),
                            (r"/api/deliverables/(\d+)", "deliverable")):
        match = re.fullmatch(pattern, path)
        if match:
            if id_out_of_range(match.group(1)):
                return None
            return msop_store.project_id_of(entity, int(match.group(1)))
    return None


def echo_tag(client_id):
    """A one-way tag of a page's id. The page learns its own from /me and skips messages with it."""
    return hashlib.sha256(f"msop-echo:{client_id}".encode()).hexdigest()[:20]


def live_message(method, path, person, project_id, stamp, client=""):
    """What /ws tells every open page after a write: the kind of change, the project, who
    and when. **No project data**: a page asks for what it shows with its own calls, so the
    ordinary rights checks apply (decision 023). None for a read, or a write nobody else
    needs to hear about (sign-in and sign-out, a password, one person's read marks)."""
    if method in ("GET", "HEAD", "OPTIONS"):
        return None
    path = path.rstrip("/")
    if (path.startswith(("/api/msop/session", "/api/msop/me/", "/api/msop/alerts/"))
            or not path.startswith("/api/")):
        return None
    message = {"type": "changed", "scope": "msop", "kind": "project", "project_id": project_id,
               "by": (person["display_name"] or person["handle"]), "by_id": person["id"],
               "at": stamp}
    # Which open page made the write, so that page can tell its own echo from somebody
    # else's change. A random label the page chose; never a person or a cookie.
    # Sent on as a one-way tag (T-083 N9), so nobody can copy another page's id from a message
    # and send writes in its name to have them hidden from it.
    if client and re.fullmatch(r"[A-Za-z0-9-]{1,40}", client):
        message["client"] = echo_tag(client)
    head = path.split("/")[3] if path.startswith("/api/msop/") and len(path.split("/")) > 3 else ""
    if head in _LIVE_SETTINGS:
        message.update(kind="settings", list=_LIVE_SETTINGS[head], project_id=None)
    elif head == "people":
        message.update(kind="people", project_id=None)
    elif method == "DELETE" and re.fullmatch(r"/api/projects/\d+", path):
        message["kind"] = "deleted"
    elif method == "POST" and path == "/api/msop/projects":
        message["kind"] = "created"
    return message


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


class CommentEditIn(BaseModel):
    body: str = ""
    base: str | None = None      # the text the edit started from (decision 021 stale check)


REFUSED_COMMENT_EDIT = "Only the author can edit a comment."
REFUSED_COMMENT_DELETE = "Only the author or a supervisor can delete a comment."


def _comment_or_404(comment_id):
    comment = msop_store.get_comment(comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail="No such comment.")
    return comment


@router.put("/api/msop/comments/{comment_id}")
def edit_comment(comment_id: int, body: CommentEditIn, request: Request):
    person = current_person(request)
    comment = _comment_or_404(comment_id)
    if comment["author_id"] != person["id"]:
        raise HTTPException(status_code=403, detail=REFUSED_COMMENT_EDIT)
    text = body.body.strip()
    if not text:
        raise HTTPException(status_code=422, detail="body: is required")
    _limit("body", text, MAX_COMMENT)
    try:
        return msop_store.edit_comment(comment_id, text, body.base, person["handle"],
                                       at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)


@router.delete("/api/msop/comments/{comment_id}")
def remove_comment(comment_id: int, request: Request):
    person = current_person(request)
    comment = _comment_or_404(comment_id)
    if comment["author_id"] != person["id"] and not person["is_manager"]:
        raise HTTPException(status_code=403, detail=REFUSED_COMMENT_DELETE)
    try:
        msop_store.delete_comment(comment_id, person["handle"], at=date.today())
    except msop_store.ProjectError as error:
        _project_error(error)
    return {"ok": True}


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
    "Project", "Status", "Account", "Owner", "Other assignees", "Targets met",
    "Targets total", "Targets met %", "Expected end", "First expected end",
    "End date changes", "Actual end", "Cancelled on", "Cancel reason", "Blockers", "Reason for delay"]


@router.get("/api/msop/overview.csv")
def read_overview_csv(request: Request, assignees: list[int] = Query([]),
                      statuses: list[str] = Query([]), accounts: list[str] = Query([]),
                      show_old_completed: bool = False):
    _, _, shown = _shown(request, assignees, statuses, accounts, show_old_completed)
    names = msop_store.label_map()
    rows = []
    for group in _grouped_by_status(shown):
        for p in group["projects"]:
            others = "; ".join(a["name"] for a in p["assignees"] if a["role"] != "lead")
            rows.append([
                p["name"], names["status"][p["status"]], p["account"], p["owner"], others,
                p["expectations_met"], p["expectations_total"], p["pct_met"],
                p["expected_end"], p["first_expected_end"], p["deadline_moves"]["count"],
                p["actual_end"], p["cancelled_on"], p["cancel_reason"],
                p["blocked_reason"], p["delay_reason"]])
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
            "delay_reason": p["delay_reason"], "assignees": p["assignees"], "milestones": p["milestones"],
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
    names = msop_store.label_map()
    rows = [[g["person"]["display_name"], p["name"], p["account"],
             names["status"][p["status"]], ("Lead" if p["role"] == "lead" else p["role"]), e["text"],
             names["assessment"][e["state"]], e["kx_comment"], e["assessed_on"]]
            for g in _expectation_groups(shown, assignees, projects, states)
            for p in g["projects"] for e in p["expectations"]]
    return _csv("project-targets-and-goals.csv",
                ["Person", "Project", "Account", "Project status", "Role on project",
                 "Target", "Assessment", "Supervisor comment", "Assessed on"], rows)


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
                 "Targets assessed", "Targets met", "% targets met"],
                [[r["person"]["display_name"], year, len(r["projects"]),
                  "; ".join(r["accounts"]), r["completed"], r["on_time"],
                  r["pct_on_time"], r["assessed"], r["met"], r["pct_met"]]
                 for r in rows])
