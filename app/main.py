"""FastAPI app: JSON API plus the static single-page frontend.

Routes stay thin -- storage lives in `app.db`, rules live in `app.validation`.
The only rule enforced at write time is V3 (dependency cycles), which returns
409 instead of a warning. Everything else is reported, never corrected.
"""

import asyncio
import base64
import binascii
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from app import ai, auth, config, db, issues
from app.markdown import (
    SpliceRefused,
    add_label,
    answer_label,
    column_total,
    diff_lines,
    diff_tally,
    document_blocks,
    find_table,
    is_number,
    label_groups,
    same_cell,
    serialise_table,
    splice_blocks,
    split_blocks,
    total_row,
    write_cells,
)
from app.validation import (
    WIN_IMAGE_BYTES,
    WIN_IMAGES_MAX,
    FORTNIGHT_DAYS,
    RULE_SUMMARY,
    STAGE_DONE,
    STAGE_IDEA,
    UNSCHEDULED,
    as_date,
    as_optional_date,
    check_phase_overdue,
    completion_fraction,
    deliverable_progress,
    find_dependency_cycle,
    blank_row,
    came_up,
    TASK_DONE,
    put_back,
    table_changes,
    is_capacity,
    SPRINT_GOAL_LABEL,
    sprint_labels,
    detail_positions,
    is_live,
    live_note_problem,
    win_problem,
    fortnight_milestones,
    fortnight_slice,
    fortnight_window,
    image_type,
    is_quarter_period,
    is_scheduled,
    is_track_segment,
    next_phase_boundary,
    overdue_items,
    phase_challenges,
    phase_end_date,
    phases_late,
    phases_ready_to_close,
    project_effort_points,
    project_progress,
    project_span,
    last_weekday_before,
    project_stage,
    quarter_bounds,
    quarter_of,
    quarters_spanned,
    relative_layout,
    roadmap_quarters,
    retrack,
    sequential_layout,
    reorder_by_date,
    shift_date,
    shift_offer,
    stage_next_steps,
    phases_left_open,
    stale_expectations,
    task_state,
    task_tally,
    REVIEW_INTERRUPT,
    checkpoint_deliveries,
    days_moved,
    delivery_tally,
    owned_by,
    phase_deliveries,
    pic_split,
    project_in_year,
    quarter_goal_tally,
    review_project,
    column_name,
    heading_chain,
    is_followed_reason,
    reversed_changes,
    review_kind,
    review_work,
    sprint_year,
    track_path,
    track_value,
    validate_plan,
    validate_portfolio,
    actual_on_close,
    baseline_fill,
    baseline_of,
    crosses_commitment,
    has_baseline,
    is_committed,
    milestone_variance,
    phase_variance,
    reason_needed_for,
    same_stored_value,
    strip_followed_mark,
    FOLLOWED_MARK,
    uncommit_needs_reason,
    DATED_FIELDS,
    END_CLOSED,
    end_problem,
    end_on_write,
    end_writes,
    carry_row,
    carry_table,
    cell_lines,
    deliverable_choices,
    deliverable_groups,
    due_soon,
    link_split,
    next_row,
    phase_due,
    planning_accuracy,
    promised_items,
    rows_into_table,
    sprint_capacity,
    sprint_day,
    sprint_goal,
    sprint_mode,
    sprint_rows,
    sprint_sections,
    subtasks,
    time_positions,
    total_label_row,
    touched_phases,
    SPRINT_PIC_COLUMNS,
    SPRINT_POINTS_COLUMNS,
    SPRINT_PRIORITY_COLUMNS,
    SPRINT_TASK_COLUMNS,
    SPRINT_TIME_COLUMNS,
)

# At import rather than in `lifespan`, so anything reading the environment during
# module setup sees the file too. It never overwrites a variable already set, and
# it does nothing under pytest -- see `app/config.py`.
config.load_env()

# Projects that occupy real time. An idea has not been committed to, so it is
# kept off the portfolio timeline.
#
# This is every **stored** stage except 'idea', which is the point: committed is
# committed, whether the ladder then derives it as planned, dated, active,
# overdue or done. Work with no dates draws no bar and reaches the staging tray
# instead; work with dates draws one. Neither needs a stage of its own here.
SCHEDULABLE_STAGES = ("planned", "active", "done")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# Sprints are files on disk, not rows: no table, no export version, nothing for
# `migrate` to do. Deliberately, and only until there is enough history to know
# what the columns would hold -- see "Sprint planning lives on paper" in
# CLAUDE.md. These two are module level so a test can point them somewhere
# else, the same way `db.set_db_path` does.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPRINT_TEMPLATE = os.path.join(REPO_ROOT, "templates", "sprint.md")
SPRINTS_DIR = os.path.join(REPO_ROOT, "sprints")


@asynccontextmanager
async def lifespan(_app):
    global live_loop
    db.init_db()
    # Captured here because the routes that announce a write are sync `def`, so
    # they run in a threadpool with no running loop of their own. `announce`
    # hands work back to this one.
    live_loop = asyncio.get_running_loop()
    try:
        yield
    finally:
        live_loop = None


app = FastAPI(title="Mastermind", lifespan=lifespan)


# --- live invalidation -------------------------------------------------------

# Every open page holds one socket, and a landed write is announced down all of
# them so the other windows re-read themselves. The registry is process memory,
# which is what pins the app to **one uvicorn worker** -- a second worker would
# hold a second registry and announce to half the room.
#
# The database is the record; a socket is a hint. Nothing here may fail a write:
# every path swallows, and a page that misses a message reloads whole when its
# socket comes back.

# Enough for a burst of edits while a page is mid-render. A page slower than
# this is not one more message behind, it is broken, and its reconnect is what
# repairs it.
LIVE_QUEUE_LIMIT = 64

# **How long a still caret keeps a field before somebody else may take it.**
# The hold stops two people typing into one box; this is what stops it becoming a
# lunch break somebody else waits out. Short enough that a colleague is not stuck,
# long enough that a hold is never taken out from under someone mid-sentence.
# Enforced here rather than in the browser: the button appearing is a courtesy,
# the refusal is the rule.
HOLD_IDLE_SECONDS = 30

class LiveClient:
    """One open page: its queue, who is at it, and where they are looking.

    `place` is the whole of presence -- a view, the project or sprint file inside
    it, and the field the caret is in. It is held here and nowhere else: no row,
    no column, no file. Closing the tab forgets it.

    `holding` is the one field this page has claimed, and `active_at` is when it
    last typed into it. Both live beside the socket for the same reason `place`
    does: a hold that outlived the tab holding it would be a lease, and this is
    not one.

    `resume` is told to this page alone. A page whose network dropped reconnects
    before the server has noticed the old socket is dead, and shows it to be told
    that apart from a stranger -- see `resume_page`.
    """

    def __init__(self, name):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=LIVE_QUEUE_LIMIT)
        self.name = name
        self.resume = secrets.token_urlsafe(16)
        self.place = {"view": "", "key": None, "field": ""}
        self.holding = ""
        self.active_at = time.monotonic()

    def idle_ms(self):
        return int((time.monotonic() - self.active_at) * 1000)

    def presence(self, connection_id):
        return {"id": connection_id, "name": self.name, **self.place,
                "holding": self.holding, "idle_ms": self.idle_ms()}


live_clients: dict[int, LiveClient] = {}
live_loop: asyncio.AbstractEventLoop | None = None
# Connection ids, not people. Two tabs of one browser are two of these, which is
# what lets presence say "you, in the other window" rather than merging them.
next_connection_id = 0
# What a page is called before Keycloak has an opinion -- with the gate off there
# is no name to be had, and a typed one would be a self-asserted label, which
# PLAN-multi-user.md B1 rejected.
guest_count = 0
# RFC 6455's "policy violation", and the only close code this app chooses. It
# means the gate is armed and this socket carries no session; `app.js` reads it as
# "go to the sign-in page" instead of reconnecting.
WS_SIGN_IN_REQUIRED = 1008


def _fan_out(message):
    """Put one message on every open socket's queue. Runs on the loop thread."""
    for client in list(live_clients.values()):
        queue = client.queue
        try:
            queue.put_nowait(message)
        except asyncio.QueueFull:
            # Lose the oldest hint rather than the newest: the newest is the one
            # that describes the data as it now is.
            try:
                queue.get_nowait()
                queue.put_nowait(message)
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass


def announce(message):
    """Tell every open page a write landed. Never raises, never blocks."""
    loop = live_loop
    if loop is None or not live_clients:
        return
    try:
        loop.call_soon_threadsafe(_fan_out, message)
    except RuntimeError:
        # The loop closed between the write and the announcement. The write is
        # already on disk, which is the part that matters.
        pass


def announce_roadmap():
    """A row changed. Every tab re-reads; no tab is told which row."""
    announce({"type": "changed", "scope": "roadmap"})


def announce_sprint(key, mtime=None, splice=None):
    """A sprint file changed. `key` is a number or the string `template`.

    The `mtime` is what solves self-echo for nothing: your own save comes back to
    you as a broadcast, and a tab already holding that mtime ignores it instead of
    reloading over what you are typing. No client ids, no sender bookkeeping.

    `splice` says *what* changed, when the write was one: `{at, expect, blocks}`,
    the same three fields the write itself named, with the replaced run's new
    blocks carrying their html. A page holding the same text can apply it to the
    blocks it is not typing in instead of re-reading the file. A whole-file write
    has no splice to name and sends none, so those pages re-read as they always
    have.
    """
    message = {"type": "changed", "scope": "sprint", "key": key, "mtime": mtime}
    if splice:
        message["splice"] = splice
    announce(message)


def presence_roll():
    """Everyone currently connected, and where each of them is looking."""
    return [client.presence(connection_id)
            for connection_id, client in live_clients.items()]


def announce_presence():
    """Redraw everybody's badges. Sent whenever the roll or anyone's place moves."""
    announce({"type": "presence", "users": presence_roll()})


def field_holder(field):
    """The connection holding `field`, or None.

    Scanned rather than indexed. A dict of field to connection would be faster and
    would be a second structure to fall out of step with the roll -- a hold left
    behind by a socket that has gone is exactly the stuck lock this design is
    trying not to have. The hold lives on the client that owns it, so it cannot
    outlive it.
    """
    if not field:
        return None
    for connection_id, client in live_clients.items():
        if client.holding == field:
            return connection_id
    return None


def resume_page(client, token):
    """Take over from this page's own earlier socket, if `token` names one.

    A dead socket is only noticed when a ping goes unanswered, up to forty
    seconds later. Until then it would go on holding the field its page is still
    typing in, against that very page. The place and the hold move across and the
    old entry goes, so nobody is drawn twice either.
    """
    for old_id, old in list(live_clients.items()):
        if token and old is not client and secrets.compare_digest(old.resume.encode(), token.encode()):
            client.place, client.holding, client.active_at = old.place, old.holding, old.active_at
            del live_clients[old_id]


def move_hold(client, field):
    """Give up whatever this page held and take `field` if nobody else has it.

    **Never takes a field from somebody else** -- that is what `take` is for, and
    it has the idle rule on it. Returns whether anything moved.
    """
    if client.holding == field:
        return False
    client.holding = ""
    if field and field_holder(field) is None:
        client.holding = field
    return True


def take_hold(connection_id, client, field):
    """Take a held field off an idle holder. Returns whether it moved.

    The one place a hold changes hands, and the whole of the rule: a holder who
    has typed within `HOLD_IDLE_SECONDS` keeps it. This refuses a *take*, never a
    write -- whoever asked can still type and can still save, and the 409 on the
    row is unchanged. See the non-negotiables in CLAUDE.md.
    """
    if not field:
        return False
    holder = field_holder(field)
    if holder == connection_id:
        return False
    if holder is not None:
        other = live_clients[holder]
        if other.idle_ms() < HOLD_IDLE_SECONDS * 1000:
            return False
        other.holding = ""
    client.holding = field
    client.active_at = time.monotonic()
    return True


def live_name(socket):
    """Who this socket belongs to: the Keycloak claim, a guest number, or nobody.

    Nothing is stored about any of the three. With the gate off there is no name
    to be had, and a typed one would be exactly the self-asserted label B1
    rejected -- so the badge is honest about being anonymous instead of pretending
    otherwise.

    **None means the gate is armed and this page has no session**, which is a page
    left open past its cookie rather than a stranger: the socket is the only
    gated surface that outlives a page load, so it is where an expired session is
    noticed. Returning a guest number there would draw somebody who *was* signed
    in as an anonymous stranger on everybody else's badges.
    """
    global guest_count
    settings = db.get_settings()
    _, armed, _ = gate_state(settings)
    if armed:
        session = auth.unseal(socket.cookies.get(auth.SESSION_COOKIE, ""),
                              auth.session_key(settings))
        if not session or not session.get("name"):
            return None
        return session["name"]
    guest_count += 1
    return f"guest-{guest_count}"


async def _listen(socket, client, connection_id):
    """Take `here`, `active` and `take` until the page goes away.

    Everything a page says upward. `here` carries where the caret is, which is
    what the other pages draw -- see `drawPresence` in `app.js`. `active` says
    the caret is still typing, so a hold does not go stale under it. `take` asks
    for a field somebody else has stopped typing in.
    """
    while True:
        event = await socket.receive()
        if event["type"] == "websocket.disconnect":
            return
        text = event.get("text")
        if not text:
            continue
        try:
            message = json.loads(text)
        except ValueError:
            continue
        kind = message.get("type")

        if kind == "active":
            # A keystroke in the held field. Only worth telling anybody about
            # while this page holds something -- otherwise nobody is counting.
            client.active_at = time.monotonic()
            if client.holding:
                announce_presence()
            continue

        if kind == "take":
            if take_hold(connection_id, client,
                         str(message.get("field", ""))[:80]):
                announce_presence()
            continue

        if kind != "here":
            continue
        place = {
            "view": str(message.get("view", ""))[:40],
            # A project id or a sprint file key. Left as it arrives, because a
            # sprint key is the string `template` as often as it is a number.
            "key": message.get("key"),
            # The cell the caret is in, e.g. `phase:12:duration_weeks`. Bounded
            # because it is echoed to every other page.
            "field": str(message.get("field", ""))[:80],
        }
        moved = place != client.place
        client.place = place
        client.active_at = time.monotonic()
        # The caret arriving is what claims a field, and the caret leaving is
        # what gives it up. A field somebody else already holds stays theirs --
        # this page draws it as held and offers `take` once they go quiet.
        if move_hold(client, place["field"]) or moved:
            announce_presence()


@app.websocket("/ws")
async def live_updates(socket: WebSocket):
    """One socket per open page: writes are announced down it, presence both ways.

    **A hold is a caret, not a lease.** A field belongs to the caret that reached
    it first, and the other pages draw it read-only -- but nothing on the write
    path consults it. `PUT /api/projects` does not know a hold exists, so a second
    client, a script or a curl still writes, and the stale-expectation 409 is
    still the only refusal on a row. What the hold buys is that two people do not
    type into one box unaware; what it deliberately does not buy is a lock.

    It cannot strand anybody either: it dies with the socket, and `take` moves it
    off a holder who has stopped typing for `HOLD_IDLE_SECONDS`.
    """
    global next_connection_id
    name = live_name(socket)
    await socket.accept()
    if name is None:
        # The gate is armed and this page's session has run out while it sat open.
        # Accepted first and then closed, because a handshake refused before the
        # accept reaches the browser as 1006 with no code to read: `app.js` reads
        # 1008 as "go and sign in" and does not reconnect into it.
        await socket.close(code=WS_SIGN_IN_REQUIRED)
        return
    next_connection_id += 1
    connection_id = next_connection_id
    client = LiveClient(name)
    live_clients[connection_id] = client
    # Before the first roll goes out, or that roll would say somebody else has it.
    resume_page(client, socket.query_params.get("was", ""))
    # Tell this page who it is, so a badge can say "you" rather than drawing you
    # as a stranger in your own other window.
    await socket.send_json({"type": "welcome", "id": connection_id, "name": client.name,
                            "resume": client.resume})
    announce_presence()

    async def pump():
        while True:
            await socket.send_json(await client.queue.get())

    tasks = {asyncio.create_task(pump()),
             asyncio.create_task(_listen(socket, client, connection_id))}
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            task.exception()  # a send to a gone socket is not an error worth raising
    except Exception:
        pass
    finally:
        live_clients.pop(connection_id, None)
        # A close is an event, which is the reason this is a socket and not a
        # poll: the badge goes when the tab does, not when a window expires.
        announce_presence()


# --- the sign-in gate --------------------------------------------------------

# Keycloak answers "is this you"; nothing about a person is stored. The flow and
# every pure predicate live in `app.auth`; what is here is assembly and HTTP.
#
# **This is a middleware where PLAN-sso-keycloak.md Step B specified a router
# dependency**, and the exempt set is a named constant so that plan's reason for
# preferring one -- the exemptions being readable in the code rather than hidden
# in a prefix match -- still holds. Two things decided it: a dependency runs for
# `/ws` too and cannot be handed a `Request` there, and only a middleware can
# turn an unauthenticated page load into a redirect while leaving an API call as
# a 401.
EXEMPT_PREFIXES = (
    # The flow itself, and the page that explains it.
    "/auth/",
    # The shell's assets. They carry no data; the API behind them is gated.
    "/static/",
)

EXEMPT_PATHS = (
    # Live invalidation. Exempt from *this* check and not from the gate: a
    # middleware cannot answer a handshake with a redirect or a 401, so the socket
    # makes the same decision itself and closes with `WS_SIGN_IN_REQUIRED`. See
    # `live_name`.
    "/ws",
)

# The Sign-in settings surface, exempt so a misconfigured gate can always be
# repaired from the page that configured it.
#
# **This exemption is only sound while the app binds loopback**, where anyone who
# can reach the port can read `data/roadmap.db` off the disk anyway, so gating
# the page buys nothing against them. The container sets `MASTERMIND_PUBLIC=1`
# when it binds `0.0.0.0`, and then these gate like everything else and
# `MASTERMIND_SSO=off` is the way back in.
SSO_CONFIG_PATHS = ("/api/sso", "/api/sso/test")


class SsoConfigIn(BaseModel):
    # `enabled` is absent on purpose: arming is a completed sign-in, never a
    # field somebody can PUT.
    issuer: str | None = None
    client_id: str | None = None
    identity_claim: str | None = None
    allowlist: str | None = None
    mode: str | None = None
    # The secrets and the two deployment overrides. `exclude_unset` is what makes
    # them safe to send from a page that only ever shows a mask: a field left out
    # keeps what is stored, and a field sent empty is the deliberate clear. A
    # save that echoed the mask back would otherwise store the dots.
    client_secret: str | None = None
    session_key: str | None = None
    redirect_uri: str | None = None
    allow_http: bool | None = None


def gate_state(settings=None):
    """Whether the gate is armed, and why not when it is not."""
    settings = db.get_settings() if settings is None else settings
    config = auth.config_from_settings(settings)
    if auth.sso_env_off():
        return config, False, f"{auth.ENV_SSO}=off"
    if not config["enabled"]:
        return config, False, "not armed"
    if not auth.is_configured(config, settings):
        # Armed but unusable -- a secret rotated out of the environment, say.
        # Failing open here would be a silent hole; failing closed would lock
        # everyone out of the page that fixes it. The Sign-in page is exempt
        # under loopback, which is what makes closed the safe answer.
        return config, True, "armed"
    return config, True, "armed"


def session_of(request, settings=None):
    """The sealed session this request carries, or None. Expiry is `auth.unseal`'s."""
    settings = db.get_settings() if settings is None else settings
    return auth.unseal(request.cookies.get(auth.SESSION_COOKIE, ""),
                       auth.session_key(settings))


def signed_in_name(request):
    """The `preferred_username` of whoever holds a valid cookie, else empty."""
    return (session_of(request) or {}).get("name", "")


def is_exempt(path):
    if path in EXEMPT_PATHS or path.startswith(EXEMPT_PREFIXES):
        return True
    return path in SSO_CONFIG_PATHS and not auth.is_public_binding()


def set_session_cookie(response, request, payload, key, now=None):
    """Seal a session into the cookie. One place, so a refresh cannot drift from a sign-in.

    `max_age` follows the payload's own expiry rather than a constant: a slid
    session and a fresh one then agree, and the browser stops holding a cookie the
    server would refuse anyway.
    """
    now = time.time() if now is None else now
    response.set_cookie(
        auth.SESSION_COOKIE,
        auth.seal(payload, key),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=max(1, int(payload["exp"] - now)),
        path="/",
    )
    return response


def refuse_sign_in(path):
    """What an ungated caller gets: a 401 for the API, the sign-in page for a browser.

    The page carries where it was heading, so signing in lands there rather than
    at the roadmap. `signin.html` puts it back on `/auth/login`, and `local_path`
    is what keeps it a path on this app.
    """
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Sign in required."}, status_code=401)
    destination = "/auth/signin"
    if path not in ("", "/"):
        destination += "?next=" + quote(path)
    return RedirectResponse(destination, status_code=303)


@app.middleware("http")
async def require_sign_in(request, call_next):
    """The gate, and the one place a session is carried forward.

    A cookie is honoured for `auth.SESSION_DAYS` and slid every time it is used,
    so nobody signs in again on a rhythm. Because nothing is stored server-side,
    that would also be the revocation lag -- so a slide is a re-decision: the
    allowlist answers again, and a name that has left it is signed out here rather
    than at the end of the thirty days. See `auth.SESSION_RECHECK_HOURS`.
    """
    path = request.url.path
    settings = db.get_settings()
    config, armed, _ = gate_state(settings)
    if not armed or is_exempt(path):
        return await call_next(request)

    session = session_of(request, settings)
    if not session or not session.get("name"):
        return refuse_sign_in(path)

    if not auth.is_recheck_due(session):
        return await call_next(request)

    if not auth.name_allowed(session["name"], config["mode"], config["allowlist"]):
        # Taken off the list since they signed in. The cookie goes with the
        # refusal, so the next request is a clean sign-in rather than this again.
        response = refuse_sign_in(path)
        response.delete_cookie(auth.SESSION_COOKIE, path="/")
        return response

    response = await call_next(request)
    return set_session_cookie(response, request, auth.slide_session(session),
                              auth.session_key(settings))


def redirect_uri(request):
    """Where Keycloak sends the browser back. Must match the realm character for character."""
    override = auth.redirect_uri_override(db.get_settings())
    return override or str(request.url_for("sign_in_callback"))


def signin_page(error=""):
    """The sign-in page, with an optional refusal to explain."""
    destination = "/auth/signin"
    if error:
        destination += "?error=" + quote(error)
    return RedirectResponse(destination, status_code=303)


@app.get("/auth/signin")
def signin():
    return FileResponse(os.path.join(STATIC_DIR, "signin.html"))


@app.get("/auth/settings")
def sign_in_settings():
    """The Sign-in configuration page. Its own document -- see `sso.html`."""
    return FileResponse(os.path.join(STATIC_DIR, "sso.html"))


@app.get("/auth/status")
def sign_in_status(request: Request):
    """Who you are and whether the gate is on. Read by the frontend on boot."""
    settings = db.get_settings()
    config, armed, reason = gate_state()
    return {
        "armed": armed,
        "reason": reason,
        "name": signed_in_name(request),
        "issuer": config["issuer"],
        "configured": auth.is_configured(config, settings),
        "env": auth.env_report(settings),
    }


@app.get("/auth/login")
def sign_in_start(request: Request, arm: int = 0, next: str = "/"):
    """Send the browser to Keycloak. `arm=1` is the verify-then-arm round trip."""
    settings = db.get_settings()
    config = auth.config_from_settings(settings)
    if not auth.is_configured(config, settings):
        return signin_page("Sign-in is not configured yet: an issuer, a client id "
                           "and a client secret are all needed.")
    try:
        metadata = auth.fetch_metadata(config["issuer"])
        auth.check_transport(metadata, settings)
        state, nonce = auth.random_token(), auth.random_token()
        destination = auth.authorize_url(
            metadata, config["client_id"], redirect_uri(request), state, nonce
        )
    except auth.AuthError as error:
        return signin_page(str(error))

    response = RedirectResponse(destination, status_code=303)
    # `next` is a path on this app and never a full URL: an open redirect is one
    # careless concatenation away otherwise.
    transaction = auth.new_transaction(state, nonce, local_path(next), bool(arm))
    response.set_cookie(
        auth.TRANSACTION_COOKIE,
        auth.seal(transaction, auth.session_key(settings)),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        max_age=auth.TRANSACTION_MINUTES * 60,
        path="/",
    )
    return response


def local_path(destination):
    """Keep a redirect target on this app. Anything else becomes the root."""
    if destination.startswith("/") and not destination.startswith("//"):
        return destination
    return "/"


@app.get("/auth/callback", name="sign_in_callback")
def sign_in_callback(request: Request, code: str = "", state: str = "",
                     error: str = "", error_description: str = ""):
    """Finish the flow: check the round trip, decide, then set the cookie."""
    if error:
        return signin_page(f"Keycloak refused the sign-in: {error} {error_description}".strip())

    settings = db.get_settings()
    transaction = auth.unseal(request.cookies.get(auth.TRANSACTION_COOKIE, ""),
                              auth.session_key(settings))
    if not transaction:
        return signin_page("That sign-in took too long, or the app restarted. Try again.")
    if not state or state != transaction["state"]:
        return signin_page("The sign-in came back with the wrong state and was refused.")

    config = auth.config_from_settings(settings)
    try:
        metadata = auth.fetch_metadata(config["issuer"])
        tokens = auth.exchange_code(metadata, config["client_id"],
                                    auth.client_secret(settings), code,
                                    redirect_uri(request), settings=settings)
        claims = auth.claims_from_id_token(tokens["id_token"])
        auth.check_claims(claims, metadata["issuer"], config["client_id"],
                          transaction["nonce"])
    except auth.AuthError as failure:
        return signin_page(str(failure))

    if not auth.is_allowed(claims, config["mode"], config["allowlist"],
                           config["identity_claim"]):
        # Name what was seen. A bare 403 is indistinguishable from a broken realm,
        # and the usual cause is one character in the allowlist.
        seen = auth.identity_of(claims, config["identity_claim"]) or "(no value)"
        return signin_page(
            f"Signed in to Keycloak as {seen}, which is not on Mastermind's list. "
            f"The claim being read is `{config['identity_claim']}`."
        )

    if transaction["arm"]:
        # Verify-then-arm: the flag flips here, after a real round trip returned
        # claims that satisfy `is_allowed`, and nowhere else. A misconfiguration
        # therefore cannot arm itself.
        db.update_settings({"sso_enabled": 1})

    # The one write this flow makes about a person, and it is a directory entry:
    # `sub`, the handle, and whatever the realm calls them. No timestamp, so
    # nothing here records that you signed in -- only that you can be named. It
    # claims the row `db.seed_people` left for this handle rather than adding a
    # second one. See PROMPT.md amendment 6.
    #
    # Failing to record it must not fail the sign-in: the gate works without a
    # directory, and the worst case is a name the picker cannot offer yet.
    try:
        db.upsert_person(
            claims.get("sub", ""),
            auth.identity_of(claims, config["identity_claim"]),
            str(claims.get("name") or "").strip(),
        )
    except sqlite3.Error:
        pass

    response = RedirectResponse(local_path(transaction["next"]), status_code=303)
    set_session_cookie(response, request,
                       auth.new_session(claims, config["identity_claim"]),
                       auth.session_key(settings))
    response.delete_cookie(auth.TRANSACTION_COOKIE, path="/")
    return response


@app.get("/auth/logout")
def sign_out(request: Request):
    """Drop the cookie, then let Keycloak end its own session."""
    config = auth.config_from_settings(db.get_settings())
    destination = "/auth/signin"
    if auth.is_configured(config):
        try:
            metadata = auth.fetch_metadata(config["issuer"])
            destination = auth.logout_url(
                metadata, str(request.base_url), config["client_id"]
            ) or destination
        except auth.AuthError:
            # Keycloak being unreachable must not trap somebody in a session.
            pass
    response = RedirectResponse(destination, status_code=303)
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return response


@app.get("/api/sso")
def read_sso_config(request: Request):
    """The sign-in configuration. Secrets come back masked and never whole."""
    settings = db.get_settings()
    config, armed, reason = gate_state()
    return {
        "issuer": config["issuer"],
        "client_id": config["client_id"],
        "identity_claim": config["identity_claim"],
        "allowlist": config["allowlist"],
        "mode": config["mode"],
        "enabled": config["enabled"],
        "armed": armed,
        "reason": reason,
        "name": signed_in_name(request),
        "env": auth.env_report(settings),
        "redirect_uri": redirect_uri(request),
    }


@app.put("/api/sso")
def write_sso_config(body: SsoConfigIn):
    """Save configuration. Deliberately cannot arm the gate -- only a sign-in does."""
    # `exclude_unset` is the whole safety of writing a secret from a page that
    # shows a mask: what the caller did not send is not written. `exclude_none`
    # is not used, so an explicit "" still reaches the column and clears it.
    fields = body.model_dump(exclude_unset=True)
    fields = {key: value for key, value in fields.items() if value is not None}
    if fields.get("mode") and fields["mode"] not in auth.MODES:
        raise HTTPException(status_code=400, detail=f"Mode must be one of {auth.MODES}.")
    db.update_settings({f"sso_{key}": value for key, value in fields.items()})
    return read_sso_config_body()


def read_sso_config_body():
    settings = db.get_settings()
    config, armed, reason = gate_state()
    return {**config, "armed": armed, "reason": reason,
            "env": auth.env_report(settings)}


@app.post("/api/sso/test")
def test_sso_connection():
    """Fetch the realm's discovery document and report what it says."""
    settings = db.get_settings()
    config = auth.config_from_settings(settings)
    try:
        metadata = auth.fetch_metadata(config["issuer"])
        auth.check_transport(metadata, settings)
    except auth.AuthError as error:
        return {"ok": False, "detail": str(error)}
    secret = auth.secret_report(settings, "sso_client_secret", auth.ENV_CLIENT_SECRET)
    return {
        "ok": True,
        "issuer": metadata["issuer"],
        "authorization_endpoint": metadata["authorization_endpoint"],
        "token_endpoint": metadata["token_endpoint"],
        "end_session_endpoint": metadata.get("end_session_endpoint", ""),
        "client_secret_set": secret["set"],
        # The only place any part of a secret leaves the process, and it is the
        # last four characters of one the operator already holds in the realm
        # console. `source` is the other half of the answer: a value typed on the
        # page and a stale variable in the environment look identical without it.
        "client_secret_masked": secret["masked"],
        "client_secret_length": secret["length"],
        "client_secret_source": secret["source"],
    }


@app.post("/api/sso/disarm")
def disarm_sso():
    """Turn the gate off from inside. `MASTERMIND_SSO=off` is the way in from outside."""
    db.update_settings({"sso_enabled": 0})
    return read_sso_config_body()


# --- request bodies ---------------------------------------------------------

# What a writer believed was stored, field by field, on the four row edits. The
# guard against two people saving the same thing and one of them silently
# winning: anything that moved since is a 409 naming it, never a merge.
#
# Optional on purpose, and the one place this differs from the sprint editor's
# `mtime` -- which has no default, because a sprint save is always a whole file
# read moments earlier. A row edit is not: a drag supplies a date, a tick
# supplies a flag, and a reorder renumbers a line nothing validates. Those
# writes state no expectation and are guarded by nothing, deliberately. What
# carries an `expect` is what could overwrite something typed.
Expectation = dict[str, object] | None


class SettingsIn(BaseModel):
    default_velocity_points_per_sprint: int | None = None
    sprint_length_days: int | None = None
    v1_tolerance_pct: float | None = None
    department_name: str | None = None
    # The Goal's headings, as markdown. Shapes the page only -- amendment 13.
    project_template: str | None = None
    # What the page believed was stored, as on a project. The template is the
    # one settings field two people are likely to edit at once, so its editor
    # sends one; the other fields do not, and are unguarded as before.
    expect: Expectation = None
    # The year review's two yardsticks (amendment 16). Bounded so a typo cannot
    # make every project big or a review worth a sprint.
    review_big_points: int | None = Field(default=None, ge=1, le=10000)
    review_credit: float | None = Field(default=None, ge=0, le=100)


class IssueRepoIn(BaseModel):
    provider: str
    owner: str
    repo: str
    base_url: str = ""
    label: str = ""
    enabled: bool = True
    # Absent means "leave the stored token alone" -- the page shows a mask, and a
    # save that echoed the mask back would store the dots. Present and empty is
    # the deliberate clear. Exactly the arrangement `sso_client_secret` uses, for
    # exactly the same reason.
    token: str | None = None


class IssueReposIn(BaseModel):
    repos: list[IssueRepoIn] = []


class ProjectIn(BaseModel):
    # Empty means unscheduled: estimate first, commit dates once the shape settles.
    name: str
    start_date: str = ""
    description: str = ""
    goal: str = ""
    velocity_override: int | None = None
    # 'idea' captures a future direction before anyone commits to it.
    stage: str = "active"
    track: str = ""
    # 0 is untiered: a new project is unranked until someone ranks it.
    tier: int = 0
    # '' is unclassified, and stays the default for the same reason: what sort of
    # work this is is the caller's to say, not ours to assume.
    kind: str = ""
    # '' is nobody named yet. A name to call, never an assignee -- amendment 10.
    owner: str = ""
    # What to keep in mind about the project. Free text -- amendment 13.
    notes: str = ""
    # In use already: a system that was never planned here (amendment 24).
    live_on: str = ""
    # The project it is an enhancement of. A connection, never a dependency.
    enhances: int | None = None


class ProjectPatch(BaseModel):
    name: str | None = None
    start_date: str | None = None
    description: str | None = None
    goal: str | None = None
    velocity_override: int | None = None
    stage: str | None = None
    track: str | None = None
    tier: int | None = None
    kind: str | None = None
    owner: str | None = None
    notes: str | None = None
    # How the project ended, amendment 18. Sent with `stage: 'done'`: 'finished'
    # with `end_note` (what was delivered), or 'closed' with `end_cause` and
    # `end_note`. Missing words are a 422 `needs_end_note`; leaving `done`
    # clears all three.
    end_kind: str | None = None
    end_note: str | None = None
    end_cause: str | None = None
    # The day people began using it and the day they stopped, '' for neither; and
    # the project it enhances, null for none. Amendment 24.
    live_on: str | None = None
    retired_on: str | None = None
    enhances: int | None = None
    expect: Expectation = None
    # Why, when this write moves a committed date or takes the project back to
    # an idea. Required then, ignored by nothing: amendment 15.
    reason: str | None = None
    cause: str | None = None


class TrackInsert(BaseModel):
    # The level being pointed at, as its segments -- "Source Expansion",
    # "Platform Engineering". A list rather than one slashed string so the
    # request cannot be ambiguous about where a segment ends.
    path: list[str]
    name: str


class TrackRemove(BaseModel):
    path: list[str]
    # A remove rewrites rows nobody is looking at and can leave a project with
    # no track at all, so the caller has to say it meant it. The page asks
    # first; this is the same guard for anything that is not the page.
    confirm: bool = False


class PhaseIn(BaseModel):
    name: str
    start_date: str = ""
    duration_weeks: float = 1
    effort_points: int = 0
    description: str = ""
    status: str = "planned"
    challenge: str = ""


class PhasePatch(BaseModel):
    name: str | None = None
    start_date: str | None = None
    duration_weeks: float | None = None
    effort_points: int | None = None
    description: str | None = None
    status: str | None = None
    sort_order: int | None = None
    challenge: str | None = None
    # The day it was actually finished. Set to today by the status write that
    # closes the phase; sent explicitly only to correct it. Amendment 15.
    delivered_on: str | None = None
    expect: Expectation = None
    reason: str | None = None
    cause: str | None = None


class ShiftItem(BaseModel):
    kind: Literal["phase", "milestone"]
    id: int
    # The date the banner showed. The write is refused if the row holds anything
    # else by now -- see `db.shift_dates`.
    expect: str


class ShiftOrder(BaseModel):
    kind: Literal["phase", "milestone"]
    id: int
    sort_order: int


class ShiftIn(BaseModel):
    days: int
    items: list[ShiftItem]
    # The banner's "re-place by date" tickbox. The server works out the order
    # itself (`validation.reorder_by_date`); the page only says yes.
    replace: bool = False
    # An explicit order to put back -- what Undo sends, from the `reordered`
    # this call returned. Mutually useful with `replace` only in theory; Undo
    # never sends both.
    order: list[ShiftOrder] = []
    # On a committed project the shift moves promised dates, so it carries a
    # reason. The banner sends `follows`, the phase whose edit it follows: when
    # that edit was itself saved with a reason, the server writes the followers'
    # reason (`followed_reason`) and nobody is asked twice. Otherwise -- and for
    # Undo, which sends no `follows` -- `reason` is required (amendment 15).
    follows: int | None = None
    reason: str | None = None
    cause: str | None = None


class Rebaseline(BaseModel):
    reason: str = ""
    cause: str = ""


class DeliverableIn(BaseModel):
    # No estimate: a deliverable names what a phase produces, and the phase
    # holds the weeks and points for all of it. `done` is a tick, not a status:
    # finished, or still ongoing.
    name: str
    description: str = ""
    done: bool = False


class DeliverablePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    done: bool | None = None
    sort_order: int | None = None
    expect: Expectation = None


class MilestoneIn(BaseModel):
    # A checkpoint the plan is aiming at. `target_date` is optional the way every
    # date here is: name it now, date it when you commit.
    name: str
    description: str = ""
    target_date: str = ""
    achieved: bool = False


class MilestonePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    target_date: str | None = None
    achieved: bool | None = None
    sort_order: int | None = None
    # The day it was reached; set to today by the tick, sent only to correct it.
    achieved_on: str | None = None
    expect: Expectation = None
    reason: str | None = None
    cause: str | None = None


class QuarterGoalPatch(BaseModel):
    # What a quarter is for, and how anyone will know it happened. Both free
    # text: the quarter already is the date, and an enum here would be the
    # tracker the brief forbids. `achieved` travels on its own from the header's
    # tick, which is why every field is optional.
    goal: str | None = None
    target: str | None = None
    achieved: bool | None = None
    expect: Expectation = None


class WinImageIn(BaseModel):
    name: str = ""
    data: str   # base64; what it is gets read from the bytes


class WinIn(BaseModel):
    # A win -- PROMPT.md amendment 22. `said_by` is who recognised the work, free
    # text and never a teammate credited; empty is the team's own. No project is
    # the team as a whole.
    project_id: int | None = None
    summary: str
    said_by: str = ""
    won_on: str = ""
    link: str = ""
    images: list[WinImageIn] = []


class WinPatch(BaseModel):
    project_id: int | None = None
    summary: str | None = None
    said_by: str | None = None
    won_on: str | None = None
    link: str | None = None
    images: list[WinImageIn] = []
    drop_images: list[int] = []
    expect: Expectation = None


class LiveNoteIn(BaseModel):
    # A line in a live project's log -- PROMPT.md amendment 24. No day is today.
    text: str
    noted_on: str = ""
    link: str = ""


class LiveNotePatch(BaseModel):
    text: str | None = None
    noted_on: str | None = None
    link: str | None = None
    expect: Expectation = None


class DependencyIn(BaseModel):
    # Project to project: which piece of work has to land before another starts.
    predecessor_project_id: int
    successor_project_id: int


class CarryIn(BaseModel):
    # One unfinished row of the sprint being carried from, by where it sits and
    # the task it believes is there -- a position alone would copy whatever row
    # moved into that place since the dialog was drawn.
    block: int
    row: int
    task: str = ""


class SprintIn(BaseModel):
    # The fortnight the file is for. Its number is **not** here: the server
    # derives it from what is already on disk, so nothing a request says can
    # name a path. Empty means the fortnight containing today.
    start: str = ""
    # PROMPT.md amendment 19: rows of an earlier sprint to copy into the new
    # file. Both empty is the old behaviour exactly. The earlier file is read,
    # never written.
    carry_from: int | None = None
    carry: list[CarryIn] = []


class SprintSave(BaseModel):
    # `mtime` has no default on purpose: it is the guard against overwriting a
    # file that changed on disk, so a caller must not be able to skip it.
    text: str
    mtime: float


class LabelWrite(BaseModel):
    # One answer in the file: the label, the heading it stands under, which one of
    # that name, and the answer this write believes it is replacing. `add` is a
    # goal in a file that never asked for one.
    heading: str = ""
    label: str
    nth: int = 0
    expect: str = ""
    text: str = ""
    add: bool = False


class SprintText(BaseModel):
    text: str


class SprintRestore(BaseModel):
    # The name of one of this file's own kept copies. Checked against the listing
    # rather than joined onto a directory -- see `found_snapshot`.
    name: str
    # The file this page was looking at, when it says so: one that moved on since
    # is a 409 rather than somebody's work put aside unseen.
    mtime: float | None = None


class RowRestore(BaseModel):
    # One task as an older copy has it: which table and row *of that copy*, the
    # columns to put back, and what its row says now (None: it is not there).
    table: int
    row: int
    columns: list[int] = []
    expect: list[str] | None = None


class SprintMarks(BaseModel):
    # One deliverable's or checkpoint's tick, pushed out to the files that plan
    # it -- exactly one of the two ids. `skip` names the files the caller is
    # holding unsaved edits for -- the editor's own copy is newer than the disk's,
    # so writing under it would throw typing away.
    deliverable_id: int | None = None
    milestone_id: int | None = None
    done: bool
    skip: list[int] = []

    @model_validator(mode="after")
    def names_one(self):
        if (self.deliverable_id is None) == (self.milestone_id is None):
            raise ValueError("Name exactly one of deliverable_id and milestone_id.")
        return self

    def key(self):
        """The `(kind, id)` this tick is for."""
        if self.deliverable_id is not None:
            return "D", self.deliverable_id
        return "M", self.milestone_id


class SprintTable(BaseModel):
    # A table block's grid, as the editor holds it. Serialising it back to
    # markdown is the server's job so the column alignment lives in one place.
    head: list[str] = []
    align: list[str] = []
    rows: list[list[str]] = []


class BlockIn(BaseModel):
    # One replacement block. `gap` stays None when the caller names nothing, and
    # the server supplies the separator -- see `splice_blocks`.
    raw: str
    gap: str | None = None


class BlockSplice(BaseModel):
    # Replace a contiguous run of blocks with another. `expect` is the raw text
    # of the run as the caller believes it stands: empty inserts at `at`, and an
    # empty `blocks` deletes the run.
    at: int
    expect: list[str] = []
    blocks: list[BlockIn] = []


class CellIn(BaseModel):
    # One cell of a grid. `r` of -1 is the header row, the way the editor
    # numbers it, and `expect` is the text this write believes it is replacing.
    r: int
    c: int
    expect: str = ""
    text: str = ""


class CellWrite(BaseModel):
    # Cells of one table, written by name rather than by rewriting the block.
    # `head` identifies the table the way `expect` identifies a run of blocks --
    # the cells being written cannot also be what names them.
    at: int
    head: list[str] = []
    cells: list[CellIn] = []


# --- helpers ----------------------------------------------------------------


def with_end_date(phase):
    """Attach the derived end date the timeline needs. Never persisted.

    Both dates come back as "" while the phase is unscheduled, which is what an
    empty <input type="date"> produces and accepts.
    """
    end = phase_end_date(phase)
    last = last_weekday_before(end)
    return {
        **phase,
        "start_date": phase.get("start_date") or UNSCHEDULED,
        "end_date": end.isoformat() if end else UNSCHEDULED,
        # The end is exclusive; this is the last weekday of work, for labels a
        # customer reads (`validation.last_weekday_before`). Display only.
        "last_weekday": last.isoformat() if last else UNSCHEDULED,
        "scheduled": end is not None,
        # Against the promise: `slip` how far the due day has moved, `late` how
        # far the delivery landed from it. Display only -- amendment 15.
        "variance": phase_variance(phase),
    }


def with_variance(milestone):
    """A checkpoint with its distance from the promise attached. Never stored."""
    return {**milestone, "variance": milestone_variance(milestone)}


def clean_date(value):
    """Normalise a submitted date to an ISO string or the unscheduled marker.

    Reads are lenient so one bad value cannot break a whole project view; writes
    are strict here so bad values never get stored in the first place.
    """
    if value is None or str(value).strip() == "":
        return UNSCHEDULED
    parsed = as_optional_date(value)
    if parsed is None:
        raise HTTPException(
            status_code=422,
            detail=f"'{value}' is not a valid date. Use YYYY-MM-DD, or leave it "
                   f"empty to keep the item unscheduled.",
        )
    return parsed.isoformat()


def clean_stage(value):
    """Reject an unknown stage at the boundary rather than at the CHECK.

    The column has the same constraint, but SQLite would surface it as a 500
    with an opaque message; this names the valid values instead.
    """
    if value not in db.STAGES:
        raise HTTPException(
            status_code=422,
            detail=f"'{value}' is not a valid stage. Use one of: "
                   f"{', '.join(db.STAGES)}.",
        )
    return value


def clean_tier(value):
    """Same boundary check as `clean_stage`, for priority.

    Tier ranks a project against the others so the map can be thinned down to
    what matters. It is a label and nothing else: no rule reads it, no date
    moves because of it, and 0 means nobody has ranked this yet.
    """
    if value not in db.TIERS:
        raise HTTPException(
            status_code=422,
            detail=f"'{value}' is not a valid tier. Use 1-3, or 0 for untiered.",
        )
    return value


def clean_kind(value):
    """Tidy what sort of work a project is into the one spelling it is grouped by.

    **Open since 2026-12-08** (PROMPT.md amendment 14). It used to refuse
    anything outside `db.KINDS`; the team now names its own kinds the way it
    names tracks, and `db.KINDS` is the baseline the picker always offers rather
    than the whole vocabulary. So this tidies instead of refusing: whitespace
    collapsed and the word lower-cased, because the grouping key is the raw
    string and "Ops" beside "ops" would be two kinds of one thing. A slash is
    dropped -- that is the track's nesting mark, and a kind does not nest.

    Still only a label: no rule reads it, no date moves because of it, nothing
    is summed against it, and '' means nobody has said yet. Too long is the one
    refusal, for `clean_owner`'s reason -- a paragraph is not a kind.
    """
    tidy = " ".join(str(value or "").replace("/", " ").split()).lower()
    if len(tidy) > KIND_MAX_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"A kind is a word or two -- keep it under "
                   f"{KIND_MAX_LENGTH} characters.",
        )
    return tidy


# A word or two, the way the six baseline kinds are. Long enough for
# "platform work", short enough that a pasted sentence is refused.
KIND_MAX_LENGTH = 32


# Long enough for any name and a role after it; short enough that a paste of a
# paragraph is refused rather than drawn under a map node.
OWNER_MAX = 120


def clean_owner(value):
    """Trim who answers for a project, and refuse a paste that is no name."""
    owner = (value or "").strip()
    if len(owner) > OWNER_MAX:
        raise HTTPException(
            status_code=422,
            detail=f"An owner is a name to call — keep it under {OWNER_MAX} characters.",
        )
    return owner


def clean_challenge(value):
    """Trim a phase's challenge; whitespace alone is no challenge at all."""
    return (value or "").strip()


# --- reasons for moving a promise (PROMPT.md amendment 15) -------------------

# A sentence or a short paragraph. Long enough to say what happened and who
# agreed; short enough that it reads on a hover tip.
REASON_MAX_LENGTH = 500


def clean_reason(value):
    """A reason as stored: trimmed, inner whitespace kept, length-checked."""
    # The follow mark is the server's to write (see `followed_reason`); typed,
    # it would pass a reason off as a follow, so it is taken off.
    text = strip_followed_mark(value)
    if len(text) > REASON_MAX_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Keep the reason under {REASON_MAX_LENGTH} characters -- it is "
                   f"read on a hover tip.",
        )
    return text


CAUSE_MAX_LENGTH = 60


def clean_cause(value):
    """The cause picked beside a reason: a word or two, spelled as the list spells it.

    Amendment 17. Kept when it is given. A missing one is not refused yet: the
    classic page does not ask for it, and it reads "no cause recorded".
    """
    text = " ".join(str(value or "").split())
    if len(text) > CAUSE_MAX_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Keep the cause under {CAUSE_MAX_LENGTH} characters -- the sentence says the rest.")
    return next((one for one in db.list_causes() if one.lower() == text.lower()), text) if text else ""


def require_reason(fields, reason):
    """Refuse a write that moves a committed date without saying why.

    **Non-negotiable 2's third refusal**, added deliberately by amendment 15:
    the requester chose a required reason over an optional one. It refuses a
    write that is missing a sentence, never one whose dates are inconvenient --
    any date at all is accepted once the reason is there. `needs_reason` is what
    the page keys on to ask and resend; `fields` names what moved.
    """
    if fields and not reason:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "This project is committed, so changing its dates needs "
                         "a reason. Nothing was saved.",
                "needs_reason": True,
                "fields": fields,
            },
        )


def require_end_words(project, fields):
    """Refuse a project ended without its words; then settle the end fields.

    **Non-negotiable 2's fourth refusal**, added by amendment 18. It refuses a
    write that is missing a sentence, never one whose ending is a judgement --
    any summary at all is accepted. `needs_end_note` is the code a page keys on.
    The check itself is `validation.end_problem`; this only carries it to HTTP
    and folds `validation.end_writes` back into `fields`, which trims the note,
    clears a cause a finish does not carry, and clears all three when the write
    takes the project out of `done`.
    """
    problem = end_problem(project, fields)
    if problem:
        raise HTTPException(
            status_code=422,
            detail={"code": "needs_end_note", "message": problem},
        )
    writes = end_writes(project, fields)
    for field in ("end_kind", "end_note", "end_cause"):
        fields.pop(field, None)
    fields.update(writes)
    fields.update(end_on_write(project, fields, date.today()))


def moves_a_date(entity, before, fields):
    """Does this write change any of the entity's date-bearing fields?"""
    return any(field in fields and not same_stored_value(before.get(field), fields[field])
               for field in DATED_FIELDS.get(entity, ()))


def fill_empty_baselines(project_id, author="", reason="", cause=""):
    """Record the promise for every dated row of a project that has none yet.

    Run when a project crosses the commit line in either direction -- see
    `validation.crosses_commitment` for why both. Rows that already have a
    baseline keep it: this is never a reset.
    """
    rows = [("phase", one) for one in db.list_phases(project_id)]
    rows += [("milestone", one) for one in db.list_milestones(project_id)]
    baselines = [(kind, row["id"], baseline_of(kind, row)) for kind, row in rows
                 if not has_baseline(kind, row) and any(baseline_of(kind, row).values())]
    return db.set_baselines(project_id, baselines, author=author, reason=reason, cause=cause)


def followed_reason(project_id, phase_id):
    """The reason for items moved after `phase_id`'s edit, or '' if it gave none.

    Only when the phase is this project's and the newest change to its dates
    was saved with a reason: then that edit explains the move, and the
    followers say which edit they followed, under `FOLLOWED_MARK`. Anything
    else -- no phase, a first dating that needed no reason -- returns '' and
    the caller asks for one.
    """
    if not phase_id:
        return ""
    phase = db.get_phase(phase_id)
    if not phase or phase["project_id"] != project_id:
        return ""
    newest = max((row for field, row in db.blame("phase", [phase_id]).get(phase_id, {}).items()
                  if field in ("start_date", "duration_weeks")),
                 key=lambda row: row["at"], default=None)
    if not newest or not str(newest.get("reason") or "").strip():
        return ""
    return f"{FOLLOWED_MARK}Moved with \u201c{phase['name']}\u201d"


def require_project(project_id):
    project = db.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def require_phase(phase_id):
    phase = db.get_phase(phase_id)
    if not phase:
        raise HTTPException(status_code=404, detail="Phase not found")
    return phase


# Field labels for the refusal, so a message reads "Effort points" rather than
# the column name. Only the fields a writer can state an expectation about.
FIELD_LABELS = {
    "achieved": "Achieved",
    "description": "Description",
    "done": "Done",
    "duration_weeks": "Duration",
    "effort_points": "Effort points",
    "goal": "Goal",
    "name": "Name",
    "notes": "Notes",
    "project_id": "Project",
    "project_template": "Project template",
    "said_by": "Who said it",
    "won_on": "Day",
    "summary": "Summary",
    "link": "Link",
    "sort_order": "Order",
    "stage": "Stage",
    "start_date": "Start date",
    "status": "Status",
    "target": "Target",
    "target_date": "Target date",
    "kind": "Kind",
    "owner": "Owner",
    "challenge": "Challenge",
    "tier": "Tier",
    "track": "Track",
    "velocity_override": "Velocity",
}


def require_unchanged(row, expected, thing):
    """Refuse a write whose expectation of the row has been overtaken.

    The third write-time refusal in the app, and the same shape as the other
    two: it declines to write something bad rather than repairing something
    good. Nothing is merged and nothing is corrected -- the current row goes
    back and whoever is holding the stale value decides what to do about it.

    A write that states no expectation is not guarded. See `Expectation`.
    """
    if not expected:
        return
    stale = stale_expectations(row, expected)
    if not stale:
        return

    named = ", ".join(FIELD_LABELS.get(field) or field for field in stale)
    raise HTTPException(
        status_code=409,
        detail={
            "error": f"{named} changed since you loaded this {thing}. "
                     "Nothing was saved.",
            "fields": stale,
            "current": row,
        },
    )


def portfolio_warnings():
    """Every V2 warning in the dataset.

    V2 compares two projects, so it cannot be answered from one project's rows --
    it always reads the whole set. Cheap enough at this scale to recompute per
    request rather than cache.
    """
    return validate_portfolio(
        db.list_projects(), db.phases_by_project(), db.list_all_dependencies()
    )


def warnings_touching(project_id, cross_project):
    """The subset of `cross_project` warnings with this project at either end."""
    return [warning for warning in cross_project
            if project_id in (warning.project_id, warning.related_project_id)]


def drawable_milestones(by_project, committed):
    """Every checkpoint the portfolio chart can draw: dated, on a committed project.

    Undated ones are left out for the reason unscheduled phases are -- there is
    nowhere honest to put them on a calendar -- but unlike phases they are not
    handed back in a tray: a checkpoint has no work to place, and the project
    view is where one with no date gets chased up. Ideas are absent because
    `committed` is the schedulable set.
    """
    drawn = []
    for project_id, milestones in by_project.items():
        if project_id not in committed:
            continue
        drawn += [item for item in milestones if item.get("target_date")]
    return drawn


def unplaced_work(projects, phases):
    """Per project, the phases still waiting for a date -- the staging tray.

    The portfolio chart can only draw dated work, so estimated-but-undated
    phases used to be a count and nothing more. They travel in full here instead
    so the view can offer them as something to place onto the grid.

    Only projects that actually have undated phases appear: the tray is for
    placing work, and a project with nothing in it has no work to place. Ideas
    are already absent because `projects` is the schedulable set -- committing
    to a direction is a decision for the project view, not a side effect of a
    drag.
    """
    pending = {}
    for phase in phases:
        if not is_scheduled(phase):
            pending.setdefault(phase["project_id"], []).append(phase)

    tray = []
    for project in projects:
        waiting = pending.get(project["id"])
        if not waiting:
            continue
        tray.append({
            "project_id": project["id"],
            "project_name": project["name"],
            # The project's own date, which placing overwrites. A project can be
            # half placed: dated phases keep their dates and push the rest later.
            "start_date": project["start_date"],
            "phases": [{
                "id": phase["id"],
                "name": phase["name"],
                "duration_weeks": phase["duration_weeks"],
                "effort_points": phase["effort_points"],
                "status": phase["status"],
            } for phase in waiting],
            "total_weeks": sum(float(phase["duration_weeks"] or 0) for phase in waiting),
            "total_points": sum(int(phase["effort_points"] or 0) for phase in waiting),
            "scheduled_count": sum(
                1 for phase in phases
                if phase["project_id"] == project["id"] and is_scheduled(phase)),
        })
    return tray


def deliverables_by_phase_id(by_project):
    """Regroup the project-keyed deliverable read by phase instead. No query.

    `completion_fraction` needs to know which deliverables sit under which phase,
    and both routes already hold `db.deliverables_by_project()` for the ladder.
    Its rows are `deliverable.*` off a join, so each one carries its `phase_id`
    and the regroup is free -- a second `db` call would be a second query for
    rows already in memory.
    """
    grouped = {}
    for rows in by_project.values():
        for row in rows:
            grouped.setdefault(row["phase_id"], []).append(row)
    return grouped


def deliverable_index():
    """Every deliverable by id, each row carrying the project it belongs to.

    The twin of `deliverables_by_phase_id`, keyed for lookup rather than grouped:
    a sprint file names deliverables one id at a time and across projects, so
    `db.get_deliverable` per reference would be a query per row of the file.
    """
    index = {}
    for rows in db.deliverables_by_project().values():
        for row in rows:
            index[row["id"]] = row
    return index


def with_project_span(projects, phases_by_project, deliverables_by_project):
    """Attach each project's own dates, counts, points and progress. Never stored.

    The span comes from `validation.project_span` over **every** phase the
    project has, not the ones a chart happens to be drawing. A swimlane that
    reported the visible slice would claim different dates for the same project
    depending on where the window sits, which is worse than saying nothing.

    Both dates come back as "" while that half is unscheduled, the same
    convention `with_end_date` follows, so a half-dated project still reports
    the half it has.

    `completion` is how far through the work a project is, for the swimlane's
    collapsed summary bar -- phases as the frame, each one's share filled by the
    deliverables named under it (`validation.completion_fraction`). `None` for a
    project with no phases, which draws no bar rather than an empty one. The two
    tallies travel beside it because the bar prints them: the fraction says how
    far, the tallies say what it was read off.

    All of it is a **read for display** and rule 4 is intact -- nothing here
    derives a stage, fires a rule or writes anything back.
    """
    by_phase = deliverables_by_phase_id(deliverables_by_project)
    for project in projects:
        own = phases_by_project.get(project["id"], [])
        start, end = project_span(project, own)
        project["span_start"] = start.isoformat() if start else UNSCHEDULED
        project["span_end"] = end.isoformat() if end else UNSCHEDULED
        # What the timeline's End pin names beside `span_end`, for a reader who
        # takes "ends Monday" to mean working on Monday. Display only.
        last = last_weekday_before(end)
        project["span_last_weekday"] = last.isoformat() if last else UNSCHEDULED
        project["phase_count"] = len(own)
        project["total_points"] = project_effort_points(own)
        project["phases_done"] = project_progress(own)["done"]
        progress = deliverable_progress(
            deliverables_by_project.get(project["id"], []))
        project["deliverables_done"] = progress["done"]
        project["deliverables_total"] = progress["total"]
        project["completion"] = completion_fraction(own, by_phase)
    return projects


# --- settings ---------------------------------------------------------------


@app.put("/api/settings")
def write_settings(body: SettingsIn):
    fields = body.model_dump(exclude_unset=True, exclude_none=True)
    expected = fields.pop("expect", None)
    if expected:
        # Only this page's own fields can be expected, and only they go back in
        # the 409: the settings row also holds the sign-in secrets, and a refusal
        # carrying the whole row would hand them to anyone who asked.
        own = set(SettingsIn.model_fields) - {"expect"}
        current = {key: value for key, value in db.get_settings().items() if key in own}
        require_unchanged(current, {key: value for key, value in expected.items()
                                    if key in own}, "page")
    settings = db.update_settings(fields)
    # Velocity and the V1 tolerance are read by every warning on every tab.
    announce_roadmap()
    # The page's own fields only. The row also holds the sign-in secret, the
    # session key and the Issues tokens, and this answer goes to whoever pressed
    # Save -- the Sign-in page reads its own masked copy from `/api/sso`.
    return db.settings_for_export(settings)


# --- projects ---------------------------------------------------------------


def milestone_tally(milestones, project_id):
    """How many of a project's checkpoints are reached, and how many there are.

    The pair the delivered/closed split reads. `done` is reached two ways -- every
    checkpoint achieved, or the manual close -- and only the first is work
    *delivered*; the second is as often cancelled or descoped as finished. The
    ladder derives `done` from checkpoints, so checkpoints are what the split has
    to count.

    Sits here rather than in `validation` because it is a tally of rows for a
    payload and no rule reads it: `milestones_all_achieved` is the ladder's own
    answer to the same question and stays the one the stage is derived from.
    """
    own = milestones.get(project_id, [])
    return sum(1 for m in own if m["achieved"]), len(own)


def with_milestone_tally(projects, milestones):
    """Attach `milestones_reached` and `milestones_total`. Never stored.

    On the project list as well as the graph since 2026-08-21: the sidebar dot
    and the top bar badge drew a delivered project the same grey as a cancelled
    one, because only `/api/graph` carried the tally to tell them apart. The
    list already reads the milestones for the ladder, so this is two fields off
    a dict it is holding anyway.
    """
    for project in projects:
        reached, total = milestone_tally(milestones, project["id"])
        project["milestones_reached"] = reached
        project["milestones_total"] = total
        # The latest day a checkpoint was reached: the day a project done before
        # amendment 18, with no `end_on`, is read as ended, for the list's Archive.
        project["last_reached_on"] = max(
            (m.get("achieved_on") or "" for m in milestones.get(project["id"], [])
             if m["achieved"]), default="")
    return projects


def with_derived_stage(projects, phases, deliverables, milestones, today):
    """Tag each project with `derived_stage`, leaving the stored one alone.

    Both travel: `stage` stays the commitment the user recorded, which is what
    the portfolio filters on and what any write echoes back, while
    `derived_stage` is where the project actually stands. Overwriting `stage`
    here would have been tidier and quietly wrong -- a round trip through the
    project form would then write a derived value back into the column.
    """
    for project in projects:
        project["derived_stage"] = project_stage(
            project,
            phases.get(project["id"], []),
            deliverables.get(project["id"], []),
            milestones.get(project["id"], []),
            today,
        )
        # Beside the rung, never in it: see `phases_late`.
        project["phases_late"] = phases_late(phases.get(project["id"], []), today)
    return projects


@app.get("/api/projects")
def read_projects():
    """Every project, each carrying its `derived_stage`.

    It rides on the list rather than the single-project payload because the
    point of it is comparing projects before opening one.

    Finished work is re-sorted to the bottom here rather than in `db`, which
    sorts on the stored stage too. Since amendment 18 only the stored stage reads
    `done`, so the two agree; a project reading `ready` -- every checkpoint
    reached, nobody has finished it yet -- stays among the work in flight,
    because finishing it is still a thing somebody has to do.
    """
    phases = db.phases_by_project()
    deliverables = db.deliverables_by_project()
    milestones = db.milestones_by_project()
    today = date.today()
    projects = with_derived_stage(
        db.list_projects(), phases, deliverables, milestones, today)
    # What tells a project that reached every checkpoint from one that was closed
    # by hand. Both read `done`, and only the first is work delivered.
    with_milestone_tally(projects, milestones)
    # A live system that was never planned here has no plan to judge, and the new
    # view keeps it out of the Plan (amendment 24).
    for project in projects:
        project["has_plan"] = bool(phases.get(project["id"]) or milestones.get(project["id"]))
    # Stable, so the db ordering survives inside each of the three groups.
    rank = {STAGE_DONE: 2, STAGE_IDEA: 1}
    projects.sort(key=lambda project: rank.get(project["derived_stage"], 0))
    return projects


@app.post("/api/projects", status_code=201)
def add_project(request: Request, body: ProjectIn):
    # Done is reached by a write that says how (amendment 18), and this one has no
    # words to carry: made first, then finished or closed.
    require_end_words({}, {"stage": body.stage})
    project = db.create_project(
        author=signed_in_name(request),
        name=body.name,
        start_date=clean_date(body.start_date),
        description=body.description,
        goal=body.goal,
        velocity_override=body.velocity_override,
        stage=clean_stage(body.stage),
        track=body.track,
        tier=clean_tier(body.tier),
        kind=clean_kind(body.kind),
        owner=clean_owner(body.owner),
        notes=body.notes,
        live_on=clean_date(body.live_on),
        enhances=clean_enhances(body.enhances),
    )
    announce_roadmap()
    return project


@app.get("/api/projects/{project_id}")
def read_project_plan(project_id: int):
    """Project, phases with derived dates and deliverables, dependencies, warnings.

    `dependencies` are the project-to-project links this project sits at either
    end of, so the view can show both what blocks it and what it blocks. The
    warning list merges its own V1/V4/V6/V7/V8 findings with the V2 findings that
    name it. V8 rides here as well as on `/api/late` deliberately: a bell saying
    a checkpoint is late, over a project view that says nothing about it, would
    be two answers to one question.

    Each phase also carries `offset_weeks`, its place in the plan measured in
    weeks from the start rather than on a calendar. That is what lets the
    timeline draw a project nobody has dated yet; it is derived here and never
    stored, the same as `end_date`.

    The project also carries its own derived facts -- `span_start`, `span_end`,
    `phase_count`, `total_points`, the two deliverable tallies and `completion` --
    from the same `with_project_span` the portfolio route uses, so the two cannot
    disagree about one project. The top bar prints the span, and it is on the
    payload rather than derived in the frontend for the reason `laneSummary`'s
    comment gives: `validation.project_span` owns that arithmetic, and a second
    copy of it in JS would be free to drift.
    """
    project = require_project(project_id)
    phases = db.list_phases(project_id)
    dependencies = db.list_dependencies(project_id)
    grouped = db.deliverables_by_phase(project_id)
    milestones = db.list_milestones(project_id)
    settings = db.get_settings()
    today = date.today()
    warnings = validate_plan(project, phases, settings, grouped, today,
                             milestones)
    warnings += warnings_touching(project_id, portfolio_warnings())
    offsets = relative_layout(phases)
    # Read once and used twice, the shape the portfolio route already has. The
    # rows are `deliverable.*` off a join, so they carry `phase_id` and
    # `with_project_span` can regroup them for `completion_fraction`.
    flat_deliverables = [item for items in grouped.values() for item in items]
    # The ladder does ride on this payload, unlike the readiness it replaced:
    # the milestone list lives in this view, and a checkpoint whose effect on
    # the stage you cannot see is a checkpoint you have to guess at.
    project["derived_stage"] = project_stage(
        project, phases, flat_deliverables, milestones, today,
    )
    # Beside the rung, never in it: see `phases_late`.
    project["phases_late"] = phases_late(phases, today)
    project["next_steps"] = stage_next_steps(
        project, phases, flat_deliverables, milestones)
    # Read by the tick that reaches the last checkpoint, which offers to close
    # these. Derived here so the frontend holds no second copy of the rule.
    project["phases_left_open"] = phases_left_open(phases, milestones, grouped)
    with_project_span(
        [project], {project_id: phases}, {project_id: flat_deliverables})

    enriched = []
    for phase in phases:
        enriched.append({
            **with_end_date(phase),
            "offset_weeks": offsets[phase["id"]],
            "deliverables": grouped.get(phase["id"], []),
        })

    return {
        "project": project,
        "phases": enriched,
        "milestones": [with_variance(one) for one in milestones],
        "dependencies": dependencies,
        "live": live_side(project),
        "warnings": [warning.as_dict() for warning in warnings],
        # Stripped for `write_settings`'s reason: every open page reads this.
        # The rules above were given the whole row; the browser is not.
        "settings": db.settings_for_export(settings),
    }


@app.get("/api/portfolio")
def read_portfolio():
    """Every scheduled phase on one timeline, for the cross-project Gantt.

    Unscheduled phases are omitted from `phases`: there is nowhere honest to
    draw them on a calendar. They come back grouped by project in `unscheduled`,
    which is what the view stages them from, with `unscheduled_count` still
    giving the flat total.

    Future directions are omitted too -- an idea nobody has committed to does
    not belong on a delivery timeline. It shows on the map view instead.

    Dependencies and their V2 warnings come along in full, ideas included: a
    project waiting on something uncommitted is worth seeing here even though the
    idea itself has no bar to draw.

    Each project also carries its derived span, counts, progress and stage. The
    chart draws phases, so the project's own dates -- the question this tab
    exists to answer -- were the one thing on it that could not be read anywhere.

    Each scheduled phase carries `overdue`: whether V6 fires for it today. The
    folded lane draws it red; nothing else reads it, and nothing is stored.

    `milestones` is every dated checkpoint on a committed project, flat and
    carrying `project_id`, so the chart can draw the same diamonds the project
    timeline does. Same rule as `phases`: dated only.
    """
    projects = db.list_projects(stages=SCHEDULABLE_STAGES)
    committed = {project["id"] for project in projects}
    phases = [phase for phase in db.list_all_phases()
              if phase["project_id"] in committed]
    today = date.today()
    scheduled = [with_end_date(phase) for phase in phases if is_scheduled(phase)]
    # V6, read per phase so the folded lane can draw an overdue block red. The
    # rule's own function decides it -- the chart repeats a warning the Project
    # tab already gives, it does not hold a second copy of when one fires.
    for phase in scheduled:
        phase["overdue"] = check_phase_overdue(phase, today) is not None

    owned = {}
    for phase in phases:
        owned.setdefault(phase["project_id"], []).append(phase)
    # Both of these are read once and used twice. The ladder needs every
    # checkpoint to derive a stage and the chart needs the dated ones to draw
    # diamonds; the ladder needs deliverable *presence* and the collapsed
    # swimlane needs the ticks. Two reads of either would be two queries for one
    # answer.
    milestones = db.milestones_by_project()
    deliverables = db.deliverables_by_project()
    with_project_span(projects, owned, deliverables)
    # The ladder reads checkpoints since the milestone work, so the swimlane
    # stage has to be derived from them as well -- a lane claiming `planning`
    # while the picker says `done` would be two answers to one question.
    with_derived_stage(projects, owned, deliverables, milestones, today)
    # So a swimlane's dot can tell a delivered project from a cancelled one, the
    # same as the picker and the top bar.
    with_milestone_tally(projects, milestones)
    # Read off every phase, dated or not: a collapsed lane counts what its
    # project has raised, and an undated phase has no bar to carry its own tag.
    for project in projects:
        project["challenges"] = phase_challenges(owned.get(project["id"], []))

    return {
        "projects": projects,
        "phases": scheduled,
        "milestones": drawable_milestones(milestones, committed),
        "unscheduled": unplaced_work(projects, phases),
        "unscheduled_count": len(phases) - len(scheduled),
        "dependencies": db.list_all_dependencies(with_names=True),
        "warnings": [warning.as_dict() for warning in portfolio_warnings()],
    }


@app.get("/api/rules")
def read_rules():
    """What each rule number means, one sentence each.

    A `.rule` chip is bare text on screen and a V-number explains nothing on its
    own. The sentences live in `validation.py` beside the rules they describe,
    and this hands them to the frontend rather than letting a second copy sit in
    `app.js` and drift. Constant: it reads nothing and takes no arguments.
    """
    return RULE_SUMMARY


@app.get("/api/late")
def read_late():
    """What wants attention today, grouped by project. The alert's whole payload.

    Two lists, not one, and they are different questions: `groups` is everything
    past its date, `ready` is every phase whose deliverables are all ticked that
    nobody has marked done. They travel together because they fill one panel and
    one panel should be one request -- but they are counted separately, and the
    bell draws two marks, because a slipped date and a finished phase are not
    the same news and one red number for both would say they were.

    Reads only, derives everything, and stores nothing -- there is no read state,
    no dismissal and nothing keyed by a person here, which is what keeps this a
    readout rather than the notification system non-negotiable 7 rules out. Every
    open page gets the same answer. `ready` joins under exactly that test: it is
    recomputed from the rows every time and forgets that you saw it.

    **`/api/mine` is the other bell and is deliberately not folded into this
    one.** It answers the same shape of question from the sprint files rather
    than the rows, which means it cannot be cached against `roadmapRevision` --
    a sprint save does not touch the roadmap. Joining them would make this cheap
    request pay that scan's price on every roadmap write.

    Nothing here closes a phase. `ready` reports the disagreement between the
    ticks and the status; the write is still a button someone presses, which is
    what rule 4 and non-negotiable 5 between them require.

    Ideas are excluded by `SCHEDULABLE_STAGES`, as they are from the portfolio:
    an uncommitted idea has no date to be late against.

    `as_of` is the date the answer was computed for. A page left open overnight
    is the one case nothing re-reads by itself -- no write lands at midnight --
    so the frontend compares this against its own clock rather than trusting a
    count of unknown age. It dates both lists, though only the overdue one can
    go stale by sitting still.
    """
    today = date.today()
    projects = db.list_projects(stages=SCHEDULABLE_STAGES)
    phases = db.phases_by_project()
    milestones = db.milestones_by_project()
    # Read once and used twice: the stage ladder wants them by project, and
    # `phases_ready_to_close` wants the same rows by phase. Regrouping beats a
    # second query for every deliverable in the database.
    deliverables = db.deliverables_by_project()
    by_phase = {}
    for rows in deliverables.values():
        for row in rows:
            by_phase.setdefault(row["phase_id"], []).append(row)
    with_derived_stage(projects, phases, deliverables, milestones, today)
    with_milestone_tally(projects, milestones)
    groups = overdue_items(projects, phases, milestones, today)
    ready = phases_ready_to_close(projects, phases, by_phase)
    return {
        "groups": groups,
        "count": sum(len(group["items"]) for group in groups),
        "ready": ready,
        "ready_count": sum(len(group["items"]) for group in ready),
        "as_of": today.isoformat(),
    }


@app.get("/api/fortnight")
def read_fortnight(start: str | None = None):
    """One fortnight of the roadmap, as a lane per phase. Reads only.

    The window is whatever Monday `start` falls in, defaulting to this week's.
    `validation.fortnight_window` does the snapping and reports both dates, so
    the view can say that it moved what you clicked.

    Assembly only, like every other route here: the bands, the clipping and the
    ordering are all in `validation`, and the clock is read here and passed in
    rather than reached for down there.

    Nothing on this route writes, and nothing it returns is stored -- the slice
    is rebuilt per request. A sprint that overran is recorded in the sprint
    file; it never pushes a date back onto the plan.
    """
    today = date.today()
    anchor = clean_date(start) if start else UNSCHEDULED
    window = fortnight_window(anchor or today, today=today)

    projects = db.list_projects(stages=SCHEDULABLE_STAGES)
    committed = {project["id"] for project in projects}
    phases = {}
    for phase in db.list_all_phases():
        if phase["project_id"] in committed:
            phases.setdefault(phase["project_id"], []).append(with_end_date(phase))

    # `deliverables_by_project` is the one query that reaches every deliverable;
    # the slice wants them by phase, which is the same rows regrouped.
    deliverables = {}
    for rows in db.deliverables_by_project().values():
        for row in rows:
            deliverables.setdefault(row["phase_id"], []).append(row)

    # Checkpoints ride alongside the lanes rather than inside one: a milestone
    # belongs to a project and has a date of its own, so there is no phase to
    # hang it under -- see `fortnight_milestones`.
    return {
        "window": window,
        "lanes": fortnight_slice(projects, phases, deliverables, window),
        "milestones": fortnight_milestones(
            projects, db.milestones_by_project(), window),
    }


# --- sprint files -----------------------------------------------------------

# The one thing in this feature that writes, and it writes a file rather than a
# row. It copies the template and fills in the heading; it parses nothing, reads
# nothing back, and knows no more about a sprint than its number and its dates.
# Everything an actual sprint holds -- capacity, planned work, what happened --
# stays in markdown you edit by hand until there is history to design against.


def sprint_files(directory):
    """Every numbered sprint file on disk as `(number, name)`, lowest first.

    Same reading as `sprint_review.sprint_sort_key`, so the script, the button
    and the editor agree about which file is sprint 4: leading digits after any
    non-digits, and a name with no digits at all is not a sprint file. If two
    names claim one number, the alphabetically first wins and the other is only
    reachable on disk.
    """
    found = []
    if os.path.isdir(directory):
        for name in sorted(os.listdir(directory)):
            if not name.endswith(".md"):
                continue
            match = re.match(r"\D*(\d+)", os.path.splitext(name)[0])
            if match:
                found.append((int(match.group(1)), name))
    return sorted(found)


def next_sprint_number(directory):
    """One past the highest number on disk. The first sprint is 1.

    Deliberately not "lowest unused". A gap in the numbering is a sprint that
    was skipped or a file that was deleted, and neither is an invitation to
    reuse the number.
    """
    return max((number for number, _ in sprint_files(directory)), default=0) + 1


def sprint_path(number):
    """The path of sprint `number`, or None. Never built from a request string."""
    for found, name in sprint_files(SPRINTS_DIR):
        if found == number:
            return os.path.join(SPRINTS_DIR, name)
    return None


def found_sprint(number):
    """The path of sprint `number`, or a 404. PUT never creates a file."""
    path = sprint_path(number)
    if not path:
        # Named by number rather than by path: the message goes on screen, and
        # the absolute directory is both long and none of the page's business.
        raise HTTPException(status_code=404, detail=f"No sprint {number} on disk.")
    return path


def read_sprint_file(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def read_with_mtime(path):
    """A file's text and the mtime a save of it quotes back, the mtime asked **first**.

    Somebody can save between the two. Asked last, their mtime went out with the
    text from before it: a page took the message announcing their change for its
    own echo and never showed it, and a whole-file save passed the stale check
    and wrote over it. This way round the pair can only be too careful: one read
    more, or a refusal that names the file.
    """
    mtime = os.path.getmtime(path)
    return read_sprint_file(path), mtime


# --- a sprint file's older selves --------------------------------------------
#
# Markdown, never rows: no sprint content enters the database, which is the whole
# of the sprint design. PROMPT.md amendment 9 carries the argument, and the
# `sprint_edit` table comment carries the other half.

HISTORY_DIR_NAME = ".history"

# How many older copies of each file to keep. A count rather than days, because a
# document is bulkier than a field diff and a count is predictable.
ENV_SPRINT_KEEP = "MASTERMIND_SPRINT_KEEP"
SPRINT_KEEP = 50

# **The editor autosaves.** One snapshot per write would give forty copies of one
# afternoon, which FR-25 named as the bad version before any of this was built.
# Inside this window the same author's saves fold into the copy already taken.
SPRINT_COALESCE_SECONDS = 600


def sprint_keep():
    """How many snapshots to keep per file. 0 means unlimited. Never raises."""
    raw = os.environ.get(ENV_SPRINT_KEEP, "").strip()
    if not raw:
        return SPRINT_KEEP
    try:
        return max(0, int(raw))
    except ValueError:
        return SPRINT_KEEP


def history_dir(directory):
    return os.path.join(directory, HISTORY_DIR_NAME)


def snapshot_name(folder, path, when=None):
    """`03.md` becomes `03-20260917-163845-001.md`. Name order is age order.

    **Two saves can share a second**, so the name has to be made unique against
    what is already there. A restore is the case that found it: it snapshots the
    file it is about to replace, and a colliding name overwrote the very copy
    being restored from -- destroying it in the act of using it.

    **The counter is always present and zero-padded**, which is the part that is
    not decoration. A bare `03-...-163845.md` beside a suffixed
    `03-...-163845-2.md` sorts the *older* one last, because `-` is 0x2D and `.`
    is 0x2E -- and everything here reads name order as age order, so the prune
    would drop the newest copies and keep the oldest. One shape for every name
    is what makes that impossible rather than merely unlikely.

    **And it counts past the highest rather than into the first free slot.** The
    cap deletes from the front, so probing for a gap hands the next copy a name
    the prune just freed -- which then sorts as the oldest thing in the folder
    and is the first to be deleted again, while genuinely old copies survive. A
    name here is a position in a sequence, so a retired one never comes back.
    """
    base, extension = os.path.splitext(os.path.basename(path))
    extension = extension or ".md"
    stamp = (when or datetime.now()).strftime("%Y%m%d-%H%M%S")
    prefix = f"{base}-{stamp}-"
    highest = 0
    try:
        for name in os.listdir(folder):
            if not name.startswith(prefix) or not name.endswith(extension):
                continue
            try:
                highest = max(highest, int(name[len(prefix):-len(extension)]))
            except ValueError:
                continue
    except OSError:
        pass
    return f"{prefix}{highest + 1:03d}{extension}"


def snapshots_of(directory, path):
    """Every kept copy of one file, oldest first. Named by stamp, so name order."""
    base = os.path.splitext(os.path.basename(path))[0]
    folder = history_dir(directory)
    if not os.path.isdir(folder):
        return []
    return sorted(name for name in os.listdir(folder)
                  if name.startswith(f"{base}-") and name.endswith(".md"))


def prune_snapshots(directory, path):
    """Keep the newest `sprint_keep()` copies of one file; delete the rest.

    The rows that pointed at a deleted copy keep saying who saved and when, and
    stop claiming the document can be read back -- see `db.forget_sprint_snapshots`.
    """
    keep = sprint_keep()
    if not keep:
        return []
    existing = snapshots_of(directory, path)
    dropped = []
    for name in existing[:-keep]:
        try:
            os.remove(os.path.join(history_dir(directory), name))
            dropped.append(name)
        except OSError:
            pass
    if dropped:
        db.forget_sprint_snapshots(dropped)
    return dropped


def snapshot_sprint_file(path, author="", force=False):
    """Copy a sprint file aside before it is overwritten. Returns the name, or ''.

    Never raises and never blocks the save: a history that cannot be written is
    not a reason to refuse somebody's work. An absent file has no older self to
    keep, which is the case on create.

    Coalesced -- a save inside `SPRINT_COALESCE_SECONDS` of the last copy folds
    into it, so the editor's autosaves do not each become a version. `force` is
    for a restore, which is a deliberate act and must never fold into the
    autosave that happened to precede it.

    **By file, whoever is saving** (changed 2026-12-11). The window used to be
    per author, and two people typing in one file alternate their autosaves --
    so nearly every save opened a new copy, and a minute of editing together
    filled the cap and pushed out the whole older history. One copy per file per
    window bounds it at six an hour whoever is typing; the version then lists
    everybody who saved into it, which is all the app can honestly say about
    whose line was whose inside ten minutes. `author` stays in the signature:
    the log row beside this copy is what records it.
    """
    if not os.path.exists(path):
        return ""
    directory = os.path.dirname(path)
    recent = None if force else db.last_sprint_edit(os.path.basename(path))
    if recent and recent.get("snapshot"):
        # **Aged from the copy, not from the last save.** Measuring the window
        # from the previous row meant every save reset the clock, so somebody
        # editing steadily for an hour never got a second version -- which reads,
        # correctly, as the feature not working. The copy's own mtime is when it
        # was taken and is the only thing the window is about. A copy the cap has
        # since dropped is no copy, so that falls through and a new one is taken.
        existing = os.path.join(history_dir(directory), recent["snapshot"])
        try:
            if time.time() - os.path.getmtime(existing) < SPRINT_COALESCE_SECONDS:
                return recent["snapshot"]
        except OSError:
            pass
    folder = history_dir(directory)
    try:
        os.makedirs(folder, exist_ok=True)
        name = snapshot_name(folder, path)
        shutil.copyfile(path, os.path.join(folder, name))
    except OSError:
        return ""
    prune_snapshots(directory, path)
    return name


def write_sprint_file(path, text):
    """Write beside the target and rename over it, so a crash cannot truncate it.

    `newline=""` is load-bearing on Windows: translating "\\n" to "\\r\\n" here
    would rewrite every line ending in the file the editor promised not to touch.
    """
    directory = os.path.dirname(path)
    scratch = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="", dir=directory, prefix=".", suffix=".tmp", delete=False
    )
    try:
        with scratch as handle:
            handle.write(text)
        os.replace(scratch.name, path)
    except BaseException:
        if os.path.exists(scratch.name):
            os.unlink(scratch.name)
        raise


def sprint_first_line(path):
    """The first line of a file, which is where a sprint says what it covers."""
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.readline()


# Two ISO dates in the heading. Deliberately not the whole `sprint_heading` format:
# a heading you retitled by hand still says which fortnight it is about.
SPRINT_HEADING_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def sprint_window_from_heading(first_line):
    """The days a sprint covers, read back from its first line. None if unreadable.

    The inverse of `sprint_heading`, and the only thing in the app that reads a
    sprint file for meaning rather than for display. It lives here because this
    module is what *writes* that line -- `markdown.py` and the editor still know
    nothing about sprints, which is the condition the sprint-4 gate rests on.

    Reading is lenient, the way `as_optional_date` is: a heading with one date, no
    dates, or a pair in the wrong order simply has no window. Nothing may guess it
    -- a sprint whose days cannot be read is left out of the overlap check rather
    than compared against invented ones.
    """
    found = []
    for text in SPRINT_HEADING_DATE.findall(first_line or ""):
        try:
            found.append(date.fromisoformat(text))
        except ValueError:
            continue
        if len(found) == 2:
            break
    if len(found) != 2 or found[1] < found[0]:
        return None
    return {"start": found[0].isoformat(), "end": found[1].isoformat()}


def windows_overlap(one, other):
    """True when two inclusive windows share more than a boundary day.

    **The handover day is allowed to be shared**: a sprint may end on the day the
    next one starts. That is how the sprints are written down -- `17 Jun → 01 Jul`
    followed by `01 Jul → 15 Jul` -- and the day is a planning and a retro, not two
    sprints running at once. Sharing any second day is still an overlap.

    Hence `<` rather than `<=` on both sides: an inclusive end compared strictly
    is the same test as a half-open interval, so a single touching endpoint falls
    through. ISO strings sort as dates.
    """
    return one["start"] < other["end"] and other["start"] < one["end"]


def overlapping_sprints(window):
    """The sprints on disk sharing a day with `window`, as `(number, window)`.

    **One team runs one sprint at a time**, so an overlap is a mistake rather than
    a plan. Two of them are back to back either when one ends the day before the
    next begins or when they meet on a shared handover day; a second shared day
    means two sprints are live at once.
    """
    clashes = []
    for number, name in sprint_files(SPRINTS_DIR):
        found = sprint_window_from_heading(
            sprint_first_line(os.path.join(SPRINTS_DIR, name)))
        if found and windows_overlap(window, found):
            clashes.append((number, found))
    return clashes


def sprint_summary(number, name):
    """One row of the sprint picker: its number, its file, first line and window."""
    path = os.path.join(SPRINTS_DIR, name)
    first = sprint_first_line(path)
    return {
        "number": number,
        "name": name,
        "mtime": os.path.getmtime(path),
        "heading": first.strip().lstrip("#").strip(),
        "window": sprint_window_from_heading(first),
    }


def sprint_window(start):
    """The days a new sprint covers: the date you gave, ending on the handover day.

    **Nothing is snapped.** The cadence is the team's own -- planning happens on
    whatever weekday the sync is -- so the start is the date asked for.
    `validation.fortnight_window` still snaps to a Monday, and must: that one
    frames the drawer's strip, which is drawn on Monday-based week columns. A
    chart window and a file heading are different things.

    `end` is `FORTNIGHT_DAYS` past the start rather than one day short of it, so
    it lands on the day the next sprint begins. That is the convention the sprints
    are written in -- `17 Jun → 01 Jul` followed by `01 Jul → 15 Jul` -- and the
    shared day is a planning and a retro, not two sprints at once. So every
    window this route generates now ends on a boundary day, and the single
    touching endpoint `windows_overlap` allows is what keeps consecutive sprints
    creatable.

    Reading is strict, like `fortnight_window`: a window is what the overlap
    check measures against, and one that quietly failed to parse would refuse a
    real sprint on the strength of an invented fortnight.
    """
    first = as_date(start)
    return {
        "start": first.isoformat(),
        "end": (first + timedelta(days=FORTNIGHT_DAYS)).isoformat(),
    }


def sprint_heading(number, window):
    return f"# Sprint {number} · {window['start']} → {window['end']}"


def fill_sprint_heading(template, number, window):
    """The template with its first line replaced, and nothing else touched.

    Everything below the heading is carried across exactly as written --
    comments, prompts, blank sections and all. The template is the sprint
    format; this only saves you typing the number and the dates at the top.
    """
    heading = sprint_heading(number, window)
    first, separator, rest = template.partition("\n")
    if not first.startswith("# "):
        return f"{heading}\n\n{template}"
    # Keep whatever line ending the file already uses rather than imposing one.
    return heading + ("\r\n" if first.endswith("\r") else separator) + rest


@app.post("/api/sprints", status_code=201)
def add_sprint(body: SprintIn):
    """Copy `templates/sprint.md` to the next `sprints/NN.md`. Nothing else.

    This is the drawer's one exception to reading only, and it is bounded on
    purpose: it creates a file and reports where. There is no editor, no
    parsing, and nothing here reads a sprint file back -- the point is to start
    running sprints on paper, not to move them into the app ahead of the
    evidence that would tell us what the schema should be.

    The number never comes from the request, so no path can be named from
    outside, and the file is created exclusively: a sprint someone has already
    filled in is a 409, never an overwrite.

    **A fortnight that overlaps a sprint already on disk is also a 409**, and
    nothing is written. This is the second blocking rule in the app, and it is here
    for the same reason V3 is: one team cannot run two sprints at once, so an
    overlap is malformed rather than a scheduling opinion. Refusing to write a bad
    file is not the same as repairing a good one -- rule 1 still holds, and the
    dates in a file that exists are never touched.

    Meeting on a single handover day is **not** an overlap -- see
    `windows_overlap`. Every window this route generates now lands exactly there,
    because `sprint_window` ends a sprint on the day the next one starts: the
    shared-day allowance is what makes consecutive sprints creatable at all, not
    a concession to headings edited by hand.

    **The start is the date asked for, unsnapped** -- see `sprint_window`.
    """
    window = sprint_window(clean_date(body.start) or date.today())

    clashes = overlapping_sprints(window)
    if clashes:
        named = ", ".join(
            f"sprint {number} ({found['start']} → {found['end']})"
            for number, found in clashes)
        raise HTTPException(
            status_code=409,
            detail=(f"{window['start']} → {window['end']} overlaps {named}. "
                    "One team runs one sprint at a time, so nothing was created."),
        )

    number = next_sprint_number(SPRINTS_DIR)
    name = f"{number:02d}.md"
    path = os.path.join(SPRINTS_DIR, name)

    try:
        with open(SPRINT_TEMPLATE, encoding="utf-8", newline="") as handle:
            template = handle.read()
    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail=f"No sprint template at {SPRINT_TEMPLATE}.",
        )

    text = fill_sprint_heading(template, number, window)
    carried = 0
    if body.carry_from is not None and body.carry:
        text, carried = carried_into(text, body.carry_from, body.carry)

    os.makedirs(SPRINTS_DIR, exist_ok=True)
    try:
        # "x" rather than a prior existence check: the guard and the write are
        # then the same operation, so nothing can slip in between them.
        with open(path, "x", encoding="utf-8", newline="") as handle:
            handle.write(text)
    except FileExistsError:
        raise HTTPException(
            status_code=409,
            detail=f"{name} already exists. Sprint files are never overwritten.",
        )

    # A new file changes every open picker's list. No mtime: nobody is holding
    # this file yet, so there is no self-echo to solve.
    announce_sprint(number)
    return {
        "number": number,
        "name": name,
        "path": f"{os.path.basename(SPRINTS_DIR)}/{name}",
        "window": window,
        "carried": carried,
    }


# --- deliverable links ------------------------------------------------------

# **`[#D-42]` in a sprint file means deliverable 42.** The reference lives in the
# markdown, as text you can type, and nothing else stores it: no link table, no
# sidecar, nothing for `migrate` to do and no export version to bump.
#
# The split it rests on: the file records what the sprint *is*, the deliverable
# records whether it is *done*. A linked row's Status cell is never read here and
# never written here -- it stays your five-state note -- and the tick drawn beside
# a reference is the deliverable's own, so clearing it on the Project tab shows
# through immediately.
#
# Nothing below knows what a sprint section is: any pipe table is a table, any
# bulleted line is a line, and either may carry a reference. That is the same
# ignorance `split_blocks` has, and the reason `markdown.py` needs no change for
# this feature.

# **Two spellings read, one written.** `[#D-42]` is what the picker writes and
# what a reference is from now on: the brackets make it a thing on the page
# rather than something that might be a word, and they give the reference an end
# a reader can see. `D-42` is what every sprint file on disk already says, and
# rewriting those to catch up would be the app editing documents it does not own.
# The editor makes the same bargain with `- [ ]` and `☐`.
#
# `[#M-3]` is checkpoint 3, linked the same way. Bracketed only: no file predates
# it, and a bare `M-3` is a part number as often as it is a reference.
DELIVERABLE_REF = re.compile(r"\[#([DM])-(\d+)\]|\bD-(\d+)\b")

# A bulleted, numbered or task line, and the body after its marker. Quoted lines
# are lines too -- `> - [ ] Ship` is a task inside a quote, which is what the
# editor draws it as.
_LIST_LINE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:[-*+]|\d+[.)])[ \t]+(.*)$")
_TASK_MARK = re.compile(r"^\[[ xX]\][ \t]+")


# `[#P-12]` is live project 12, named by the row its work was for (PROMPT.md
# amendment 24). Bracketed only, for `M`'s reason. Apart from `DELIVERABLE_REF`
# on purpose: it links nothing to the plan, has no tick, and a row holding only
# this is still extra.
PROJECT_REF = re.compile(r"\[#P-(\d+)\]")


def without_refs(text):
    """One line of a cell as words: every reference taken out, spaces closed up."""
    return " ".join(PROJECT_REF.sub("", DELIVERABLE_REF.sub("", text)).split())


def _ref_key(found):
    """The `(kind, id)` a reference names: `("D", 42)` or `("M", 3)`."""
    if found.group(1):
        return found.group(1), int(found.group(2))
    return "D", int(found.group(3))


# A cell keeps its line breaks as `CELL_BREAK` in the file, and a line inside one
# may carry a marker of its own: the editor draws `- [ ] Ship` and `☐ Ship` in a
# cell as a checkbox and a label. Read leniently, the way `cellText` does in
# `editor.js` -- `<br/>`, `<br />` and any case are the same break.
_CELL_BREAK = re.compile(r"<br\s*/?>", re.I)
_CELL_ITEM = re.compile(r"^[ \t]*(?:[☐☑][ \t]*|(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?)")


def row_references(cells):
    """Every reference a table row makes, as `((kind, id), label)` in reading order.

    **The line is the unit, not the row.** A cell holding a checklist plans one
    thing per line, and the editor puts a sync press on each of them -- so a row
    may name several deliverables and each is its own link. At most one per line,
    first spelling wins, which is the rule a list line has already.

    Read from anywhere in the row rather than from a named column: `Auth API
    [#D-42]` and a reference parked in Remarks are both things people write, and
    a fixed column would silently ignore one of them.

    The label is the line the reference sits on, marker and reference taken out --
    what you would call that task if asked. A reference on a line with no marker
    of its own has nothing to be called, so it falls back to the row's first
    non-empty cell, which is the task name in every table in the template.
    """
    row_label = next((one.strip() for one in cells if one.strip()), "")
    found = []
    for cell in cells:
        for line in _CELL_BREAK.split(cell):
            match = DELIVERABLE_REF.search(line)
            if not match:
                continue
            item = _CELL_ITEM.match(line)
            body = DELIVERABLE_REF.sub("", line[item.end():]) if item else ""
            found.append((_ref_key(match), " ".join(body.split()) or row_label))
    return found


def line_reference(line):
    """The reference a list line makes as `((kind, id), label)`, or None.

    A line rather than a row, and the two are the same unit to everything
    downstream: one link, at most, from the first reference on it. The label is
    the line with its marker and its reference taken out -- what you would call
    the task if asked.
    """
    item = _LIST_LINE.match(line)
    if not item:
        return None
    body = _TASK_MARK.sub("", item.group(1))
    found = DELIVERABLE_REF.search(body)
    if not found:
        return None
    return _ref_key(found), " ".join(DELIVERABLE_REF.sub("", body).split())


# A task line's own marker, with the box as its own group so only the box is
# rewritten. Everything else on the line -- indent, quote, bullet, spacing -- is
# left exactly as the file has it.
_TASK_MARKER = re.compile(r"^([ \t]*(?:>[ \t]*)*(?:[-*+]|\d{1,9}[.)])[ \t]+)\[([ xX])\]")


# A checkbox line **inside a table cell**, whose marker is either a glyph or a
# task box. The cell's own line, not the file's: a row is one file line, and its
# cells hold their line breaks as `CELL_BREAK`.
_CELL_MARKER = re.compile(r"^([ \t]*)(☐|☑|(?:[-*+]|\d{1,9}[.)])[ \t]+\[[ xX]\])")

# A fenced block's opener or closer. A pipe inside a fence is code, not a table.
_FENCE = re.compile(r"^[ \t]*(?:```|~~~)")

# A pipe that is not escaped. Splitting a row on these and joining with `|` again
# is lossless -- every cell keeps its padding, and `\|` stays inside its cell.
_ROW_PIPE = re.compile(r"(?<!\\)\|")

# `CELL_BREAK` in whatever spelling the file has it, kept as a captured group so a
# split can be rejoined exactly as it was read.
_KEPT_BREAK = re.compile(r"(<br\s*/?>)", re.I)


def _tick_cell_marker(marker, done):
    """One cell-line marker set to `done`, in the spelling the file already uses."""
    if marker in ("☐", "☑"):
        return "☑" if done else "☐"
    return re.sub(r"\[[ xX]\]", "[x]" if done else "[ ]", marker)


def _marked_cell_line(line, key, done):
    """One line of a cell ticked for this `(kind, id)`, as `(line, changed)`."""
    found = _CELL_MARKER.match(line)
    if not found:
        return line, False
    body = line[found.end():]
    reference = DELIVERABLE_REF.search(body)
    if not reference or _ref_key(reference) != key:
        return line, False
    marked = _tick_cell_marker(found.group(2), done)
    if marked == found.group(2):
        return line, False
    return f"{found.group(1)}{marked}{body}", True


def _marked_row(line, key, done):
    """One table row with this reference's cell lines ticked, as `(line, count)`.

    **Every flip is the same length as what it replaces** -- `☐`/`☑` are one
    character each and `[ ]`/`[x]` are three -- so the row's padding still lines
    up and `serialise_table` has nothing to redo. That is what makes writing
    inside a table affordable at all: the alternative is realigning a table the
    user last aligned, in a file the app does not own.
    """
    parts = _ROW_PIPE.split(line)
    changed = 0
    for position, cell in enumerate(parts):
        pieces = _KEPT_BREAK.split(cell)
        for step in range(0, len(pieces), 2):
            pieces[step], flipped = _marked_cell_line(pieces[step], key, done)
            changed += flipped
        parts[position] = "".join(pieces)
    return "|".join(parts), changed


def marked_for(text, key, done):
    """The document with the boxes of one `(kind, id)` ticked, as `(text, lines)`.

    **Lines with a box, wherever they are**: a task line of a list, and a checkbox
    line inside a table cell. Both draw the deliverable's own tick on screen, so
    leaving either marker behind would make the file disagree with what it is
    drawn as. A plain bullet has no box and a row's Status column is a five-state
    note this app never writes, so a document can name a deliverable and still
    have nothing here to change -- which is why the count comes back rather than a
    flag.

    Everything else is preserved byte for byte: the box is the only thing
    rewritten, on the only lines that carry one.
    """
    lines = []
    changed = 0
    fenced = False
    for line in text.splitlines(keepends=True):
        if _FENCE.match(line):
            fenced = not fenced
            lines.append(line)
            continue

        found = _TASK_MARKER.match(line)
        reference = line_reference(line) if found else None
        if found and reference and reference[0] == key:
            if (found.group(2).lower() == "x") != done:
                lines.append(f"{found.group(1)}[{'x' if done else ' '}]{line[found.end():]}")
                changed += 1
                continue
        # A pipe inside a fence is code. Everywhere else a line starting with one
        # is a table row, and the delimiter row carries no marker to flip.
        if not fenced and not found and line.lstrip().startswith("|"):
            marked, count = _marked_row(line, key, done)
            lines.append(marked)
            changed += count
            continue
        lines.append(line)
    return "".join(lines), changed


def sprint_task_refs(text):
    """Every deliverable and checkpoint a document names, in file order, repeats kept.

    One entry per reference-carrying *line*, inside a table cell or out of one.
    A deliverable named twice -- carried over within one file, or planned in one
    table and reported in another -- is two entries, and what that means is the
    caller's to decide rather than something to collapse here.

    A list line counts because a fortnight is as often planned as a checklist as
    it is as a table, and a reference that draws a chip but reaches no reader is
    a link only on screen.
    """
    found = []
    for block in split_blocks(text):
        table = block.get("table")
        if table:
            for row in table["rows"]:
                for (kind, one_id), label in row_references(row):
                    found.append({"kind": kind, "id": one_id, "label": label})
            continue
        if block["type"] not in ("list", "quote"):
            continue
        for line in block["raw"].splitlines():
            reference = line_reference(line)
            if reference:
                (kind, one_id), label = reference
                found.append({"kind": kind, "id": one_id, "label": label})
    return found


def resolved_links(text):
    """A document's references joined to the deliverables and checkpoints they name.

    A reference to nothing is reported as `missing` rather than dropped: a dead
    reference is a typo worth seeing, not a row that quietly stops being linked.
    `rows` counts how many places named it -- a row, a list line, or one line of a
    cell's checklist -- so the page can say a deliverable is in the file twice
    instead of drawing one chip and losing the other. The name predates the line
    being the unit and is kept: it is the shape the frontend reads.

    `done` is the tick the line draws: a deliverable's `done`, a checkpoint's
    `achieved`. A deliverable link also keeps `deliverable_id` for older readers.
    """
    index = {
        "D": deliverable_index(),
        "M": {row["id"]: row
              for rows in db.milestones_by_project().values() for row in rows},
    }
    names = {project["id"]: project["name"] for project in db.list_projects()}

    links = {}
    order = []
    for reference in sprint_task_refs(text):
        key = (reference["kind"], reference["id"])
        if key in links:
            links[key]["rows"] += 1
            continue
        found = index[key[0]].get(key[1])
        link = {
            "kind": key[0],
            "id": key[1],
            "label": reference["label"],
            "rows": 1,
            "missing": found is None,
            "name": found["name"] if found else "",
            "phase_id": found.get("phase_id") if found else None,
            "project_id": found["project_id"] if found else None,
            "project_name": names.get(found["project_id"], "") if found else "",
        }
        if key[0] == "D":
            link["deliverable_id"] = key[1]
            link["done"] = bool(found["done"]) if found else False
        else:
            link["done"] = bool(found["achieved"]) if found else False
        links[key] = link
        order.append(key)
    return [links[one] for one in order]


# --- who a sprint file names -------------------------------------------------
#
# The team writes `@QingHao` into a PIC or Reviewer cell, and did so before any
# of this existed. That convention is the data: **nothing here is stored**, and
# `deliverable` gains no assignee. This reads the files the same way
# `sprint_task_refs` does and derives its answer every time, which is what keeps
# the task bell a readout rather than the notification system non-negotiable 7
# rules out -- see PROMPT.md amendment 6.
#
# Deliberately in `main.py` beside `sprint_task_refs` rather than in
# `markdown.py`: `PIC`, `Reviewer` and `Status` are sprint vocabulary, and
# `markdown.py` must stay ignorant of sprints.

# A column whose header is one of these names a person. **`Person` is not on the
# list, and that is the whole reason the capacity table is not read as work**:
# `templates/sprint.md` heads it `Person | Available Days | Leave | Notes`, and
# every row of it names somebody who is emphatically not thereby assigned
# anything.
PERSON_COLUMNS = ("pic", "reviewer", "owner", "assignee")
STATUS_COLUMN = "status"
# Shown on the task card as written. Never summed: that is non-negotiable 8.
POINTS_COLUMNS = ("sp", "points", "story points")
PRIORITY_COLUMNS = ("priority", "commitment")

# One cell may hand a row to two people: `@QingHao, @Bernard` and `QingHao / Bernard`
# are both written.
_MENTION_SPLIT = re.compile(r"[,;/]|<br\s*/?>", re.I)
_HEADING_HASHES = re.compile(r"^[ \t]*#+[ \t]*")
_CHECKBOX = re.compile(r"\[([ xX])\]")


def mentioned_handles(text, handles):
    """Handles named with an `@` in `text`, in reading order, no repeats.

    Matched against the directory rather than by a word-character pattern,
    because a handle may contain spaces -- `templates/sprint.md` ships
    `@Song Le`, which a `\\w+` pattern would read as `@Song`. Longest spelling
    first, and a match is blanked out so a shorter handle sitting inside it
    cannot match the same characters again.
    """
    lowered = (text or "").lower()
    if "@" not in lowered:
        return []
    found = []
    for handle in sorted(handles, key=len, reverse=True):
        needle = "@" + handle.lower()
        start = 0
        while True:
            at = lowered.find(needle, start)
            if at < 0:
                break
            after = at + len(needle)
            # `@Bern` must not match inside `@Bernard`. Only a following word
            # character rules it out; punctuation and space end a handle.
            if after < len(lowered) and (lowered[after].isalnum() or lowered[after] in "_-"):
                start = after
                continue
            found.append((at, handle))
            lowered = lowered[:at] + " " * len(needle) + lowered[after:]
            start = after
    return [handle for _, handle in sorted(found)]


def named_handles(cell, handles):
    """Who a PIC-style cell names, with or without the `@`.

    Inside a column that exists to name a person, a bare `QingHao` means the same
    thing as `@QingHao` -- and people write both. The whole piece has to match a
    handle, so a Remarks-style sentence that happens to contain a name is not read
    as an assignment; outside these columns an `@` is required for exactly that
    reason.
    """
    found = list(mentioned_handles(cell, handles))
    index = {handle.lower(): handle for handle in handles}
    for piece in _MENTION_SPLIT.split(cell or ""):
        name = " ".join(piece.split()).lstrip("@").strip()
        match = index.get(name.lower())
        if match and match not in found:
            found.append(match)
    return found


def heading_text(raw):
    """A heading block's words, hashes and numbering left off."""
    line = (raw or "").splitlines()[0] if raw else ""
    return " ".join(_HEADING_HASHES.sub("", line).split())


def row_people(row, head, person_columns, status_at, section, handles):
    """Everyone one table row hands work to, one entry each.

    The row's own first non-empty cell is the task, the same label rule
    `row_references` uses. A name found outside a person column -- parked in
    Remarks, say -- carries an empty `role` rather than being dropped: it is
    still somebody's name on somebody's work.
    """
    # The column that says it is the task, where there is one: unplanned work starts
    # with its date, and a date is nobody's name for what they are doing.
    named = next((index for index, name in enumerate(head)
                  if name in SPRINT_TASK_COLUMNS and index < len(row) and row[index].strip()), -1)
    task_col = named if named >= 0 else next(
        (index for index, cell in enumerate(row) if cell.strip()), -1)
    task = row[task_col].strip() if task_col >= 0 else ""
    status = row[status_at].strip() if 0 <= status_at < len(row) else ""
    state = task_state(status)
    # Work written down with the time it took is over. Its table has no Status to
    # say so, and it would stay on somebody's plate for good.
    if status_at < 0 and row_cell(row, head, SPRINT_TIME_COLUMNS):
        state = TASK_DONE

    points = row_cell(row, head, POINTS_COLUMNS)
    priority = row_cell(row, head, PRIORITY_COLUMNS)

    seen = {}
    for index, cell in enumerate(row):
        if index in person_columns:
            for handle in named_handles(cell, handles):
                seen.setdefault(handle, head[index] if index < len(head) else "")
        else:
            for handle in mentioned_handles(cell, handles):
                seen.setdefault(handle, "")
    return [
        {"handle": handle, "role": role, "task": task, "section": section,
         "status": status, "state": state, "points": points, "priority": priority,
         "task_col": task_col, "status_col": status_at,
         # Every deliverable the row names, in whichever cell: what "works on" reads.
         "refs": sorted({one_id for (kind, one_id), _ in row_references(row) if kind == "D"}),
         "others": [{"handle": other, "role": other_role}
                    for other, other_role in seen.items()
                    if other != handle and other_role]}
        for handle, role in seen.items()
    ]


def row_cell(row, head, names):
    """The row's cell under the first header in `names`, stripped, or ''."""
    at = next((index for index, name in enumerate(head) if name in names), -1)
    return row[at].strip() if 0 <= at < len(row) else ""


def sprint_task_people(text, handles):
    """Every row of a document that names somebody, in file order.

    Two shapes are read, and both are things the team already writes.

    A **table row**, but only in a table that has a PIC-style column at all. That
    condition is what keeps the capacity table and the carry-over table out: they
    name people, and neither is a list of assigned work. Inside a work table a
    name anywhere in the row counts, which is the rule `row_references` already
    applies to deliverable references.

    A **list line** carrying an `@`, because a fortnight is as often planned as a
    checklist as it is as a table. Its checkbox is its status -- there is no
    Status column on a list line to read.

    Repeats are kept. One person on two rows is two entries, and what that means
    is the caller's to decide.

    A table row also carries `head`, `task_col` and `status_col`: the address a
    task card needs to tick a subtask or set Status through the ordinary cell
    write (`PATCH /api/sprints/{number}/cells`), quoting the cell it read. A list
    line carries -1 and None, and its card stays read-only.

    `block` and `row` point a task card at its row in the editor. Both are
    positions, so they are only as fresh as the scan: a block inserted above
    moves them, and the card then lands on the file with nothing flashed.
    """
    if not handles:
        return []
    found = []
    section = ""
    for at, block in enumerate(split_blocks(text)):
        if block["type"] == "heading":
            section = heading_text(block["raw"])
            continue

        table = block.get("table")
        if table:
            head = [" ".join(cell.split()).lower() for cell in table["head"]]
            person_columns = {index for index, name in enumerate(head)
                              if name in PERSON_COLUMNS}
            if not person_columns:
                continue
            status_at = head.index(STATUS_COLUMN) if STATUS_COLUMN in head else -1
            for number, row in enumerate(table["rows"]):
                found.extend({**entry, "block": at, "row": number,
                              "head": list(table["head"])}
                             for entry in row_people(row, head, person_columns,
                                                     status_at, section, handles))
            continue

        if block["type"] not in ("list", "quote"):
            continue
        for line in block["raw"].splitlines():
            item = _LIST_LINE.match(line)
            if not item:
                continue
            body = item.group(1)
            named = mentioned_handles(body, handles)
            if not named:
                continue
            box = _CHECKBOX.search(body)
            status = "Done" if box and box.group(1).lower() == "x" else ""
            label = " ".join(_TASK_MARK.sub("", body).split())
            for handle in named:
                found.append({"handle": handle, "role": "", "task": label,
                              "section": section, "status": status,
                              "state": task_state(status), "points": "",
                              "priority": "", "others": [],
                              "task_col": -1, "status_col": -1, "head": None,
                              "refs": sorted({number for kind, number in
                                              (_ref_key(ref) for ref in DELIVERABLE_REF.finditer(body))
                                              if kind == "D"}),
                              "block": at, "row": None})
    return found


def directory_handles():
    """The directory's handles, seeded from the allowlist first. See `db.seed_people`.

    Seeding happens on read rather than on a settings save, so editing the
    allowlist on the Sign-in page is enough and there is no second place to
    remember. It is `INSERT OR IGNORE` over a handful of rows.
    """
    settings = db.get_settings()
    db.seed_people(auth.parse_allowlist(settings.get("sso_allowlist", "")))
    return db.list_people()


def scan_sprint_people(handles):
    """Every assignment in every sprint file on disk, newest sprint last.

    A scan rather than an index, for the reason `list_sprint_links` gives: the
    references live in markdown that is edited outside the app, so anything
    stored beside them goes stale the moment somebody opens a text editor.
    """
    found = []
    for number, name in sprint_files(SPRINTS_DIR):
        path = os.path.join(SPRINTS_DIR, name)
        for entry in sprint_task_people(read_sprint_file(path), handles):
            found.append({**entry, "sprint": number, "file": name})
    return without_carried(found)


def without_carried(rows):
    """`rows` without the open ones a later sprint has taken over.

    Carrying copies a row and leaves the ended sprint as it was recorded
    (amendment 19), so the same work would stand on somebody's plate twice, and
    the old copy for good. One nobody carried stays: it is still open, and only
    its own file says so.
    """
    def words(row):
        # As somebody reads it: bold in one sprint and plain in the next is one name.
        return " ".join(re.sub(r"[*_`]", "", without_refs(cell_lines(row["task"])[0])).lower().split())

    def key(row):
        # Whoever reviewed it and does it now has one task, not two.
        return row["handle"].lower(), words(row)

    def linked(row):
        # Handed to somebody else: the same name *and* the same deliverable. A name
        # alone is not enough across people -- two of them each have a "Support".
        return (words(row), *row["refs"]) if row.get("refs") else None

    latest = {}
    for row in rows:
        for one in filter(None, (key(row), linked(row))):
            latest[one] = max(latest.get(one, 0), row["sprint"])
    return [row for row in rows if row["state"] == TASK_DONE or not words(row)
            or row["sprint"] == max(latest[key(row)], latest.get(linked(row), 0))]


# The sprint editor reads and writes these files as blocks of markdown. The file
# on disk stays the one record: no table, no column, nothing for `migrate` to do,
# and no export version to bump. Nothing below knows what a sprint section is --
# any pipe table is just a table -- which is what keeps the storage question open
# for sprint 4 to answer.


@app.get("/api/sprints/links")
def list_sprint_links():
    """Which sprint files name each deliverable, for the Project tab's jump.

    Declared above `/api/sprints/{number}` deliberately: `links` is not a number,
    and the route declared first is the one that answers -- the same ordering
    `split` and `table` already rely on.

    A scan of every file rather than a stored index, because there is no index
    that could be kept honest. The references live in markdown edited outside the
    app, so anything stored beside them goes stale the moment you type in a text
    editor. Re-reading a handful of small files per request is the cheaper
    mistake, and it is why nothing caches this by `roadmapRevision`: a sprint save
    does not touch the roadmap, so the roadmap's edition cannot say when this
    changed.
    """
    found = {}
    for number, name in sprint_files(SPRINTS_DIR):
        path = os.path.join(SPRINTS_DIR, name)
        for reference in sprint_task_refs(read_sprint_file(path)):
            if reference["kind"] != "D":
                continue
            entry = found.setdefault(reference["id"], [])
            if not any(one["number"] == number for one in entry):
                entry.append({"number": number, "name": name})
    return [
        {"deliverable_id": deliverable_id, "sprints": sprints}
        for deliverable_id, sprints in sorted(found.items())
    ]


@app.get("/api/sprints/statuses")
def list_sprint_statuses():
    """Every value written in a Status cell of any sprint file, most used first.

    The Status column's picker (PROMPT.md amendment 16): a memory of what the
    team has typed, never a vocabulary -- anything else typed is still a status.
    Spellings that differ only in case or spacing are one value, shown the way it
    was written most often. `state` is `task_state`'s reading, so the picker can
    say which words count as done. Declared above `/api/sprints/{number}`.
    """
    counts = {}
    for _, name in sprint_files(SPRINTS_DIR):
        try:
            text = read_sprint_file(os.path.join(SPRINTS_DIR, name))
        except (OSError, UnicodeDecodeError):
            continue
        for one in review_tables(text):
            at = one["status_at"]
            if at < 0:
                continue
            for number, row in enumerate(one["table"]["rows"]):
                value = " ".join(row[at].split()) if at < len(row) and number != one["total"] else ""
                if not value:
                    continue
                spellings = counts.setdefault(value.lower(), {})
                spellings[value] = spellings.get(value, 0) + 1
    found = [{"value": max(spellings, key=lambda one: spellings[one]),
              "count": sum(spellings.values())} for spellings in counts.values()]
    for one in found:
        one["state"] = task_state(one["value"])
    return sorted(found, key=lambda one: (-one["count"], one["value"].lower()))


@app.get("/api/people")
def list_people():
    """Everyone who can be named, for the `@` picker. A directory, nothing more.

    Declared above `/api/sprints/{number}` is not a concern here -- this is its
    own path -- but it belongs beside `links` for a different reason: both answer
    "what do the sprint files refer to", and this one supplies the vocabulary the
    other half of that question is asked in.
    """
    return directory_handles()


@app.get("/api/mine")
def read_mine(request: Request, handle: str = ""):
    """What the sprint files hand to one person. The task bell's whole payload.

    `handle` defaults to whoever holds the cookie, which is the only thing this
    reads about the caller -- and it reads it from the request, never from a
    stored row. Passing a handle explicitly is allowed and answers identically
    for anybody: there is nothing private here, and a gate that hid one person's
    row from another would be the per-user view non-negotiable 7 rules out.

    Derives everything and stores nothing. `ringing` counts what is not done, so
    the bell stops when the last row's Status cell says so and starts again when
    somebody types something else -- there is no read state, no dismissal and no
    "new since you last looked". Same genus as `/api/late`, different source: that
    one reads rows and today, this one reads the files on disk.
    """
    people = directory_handles()
    handles = [person["handle"] for person in people]
    who = (handle or "").strip() or signed_in_name(request)
    matched = next((one for one in handles if one.lower() == who.lower()), "")

    rows = [entry for entry in scan_sprint_people(handles)
            if entry["handle"].lower() == matched.lower()] if matched else []
    return {
        "handle": matched,
        "asked_for": who,
        # An empty `handle` with a name in `asked_for` is a real state worth
        # drawing rather than an error: signed in as somebody the directory has
        # never seen, which is what `sso_mode = any` and an empty allowlist look
        # like before that person's first sign-in lands.
        "known": bool(matched),
        "rows": rows,
        "tally": task_tally(rows),
    }


# --- Ctrl+K search -------------------------------------------------------------

SEARCH_MIN_CHARS = 2
SEARCH_PER_KIND = 6
SEARCH_SNIPPET = 120
# `D-5`, `d5`, `#D-5` and `[#D-5]` all name deliverable 5.
_DELIVERABLE_REF = re.compile(r"^\[?#?d-?(\d+)\]?$", re.IGNORECASE)


def snippet_around(line, at, length=SEARCH_SNIPPET):
    """Up to `length` characters of `line` around position `at`, marked where cut."""
    start = max(0, min(at - length // 3, len(line) - length))
    end = start + length
    return f"{'…' if start else ''}{line[start:end]}{'…' if end < len(line) else ''}"


def find_in_sprint(text, needle):
    """First place `needle` appears in a sprint file: block, table row, snippet."""
    for at, block in enumerate(split_blocks(text)):
        table = block.get("table")
        for number, row in enumerate(table["rows"] if table else []):
            cells = " | ".join(cell.strip() for cell in row)
            found = cells.casefold().find(needle)
            if found >= 0:
                return {"block": at, "row": number, "snippet": snippet_around(cells, found)}
        for line in block["raw"].splitlines():
            line = line.strip()
            found = line.casefold().find(needle)
            if found >= 0:
                return {"block": at, "row": None, "snippet": snippet_around(line, found)}
    return None


@app.get("/api/search")
def search(q: str = ""):
    """Ctrl+K's whole payload: roadmap names first, then lines in sprint files.

    Read through on every keystroke, stores nothing: no recent searches, which
    would be a memory keyed to a person (non-negotiable 7).
    """
    needle = " ".join(q.split()).casefold()
    if len(needle) < SEARCH_MIN_CHARS:
        return []
    ref = _DELIVERABLE_REF.match(needle)
    projects = {project["id"]: project for project in db.list_projects()}
    phases = {phase["id"]: phase for phase in db.list_all_phases()}

    def project_name(project_id):
        return projects[project_id]["name"] if project_id in projects else ""

    def facts(*parts):
        return " · ".join(part for part in parts if part)

    found_projects = [{
        "kind": "idea" if project["stage"] == STAGE_IDEA else "project",
        "id": project["id"], "project_id": project["id"], "title": project["name"],
        "meta": facts(project["stage"], project["track"]),
    } for project in projects.values() if needle in project["name"].casefold()]

    found_phases = []
    for phase in phases.values():
        if needle not in phase["name"].casefold():
            continue
        dated = with_end_date(phase)
        span = (f"{dated['start_date']} → {dated['end_date']}"
                if dated["start_date"] else "unscheduled")
        found_phases.append({
            "kind": "phase", "id": phase["id"], "project_id": phase["project_id"],
            "title": phase["name"],
            "meta": facts(project_name(phase["project_id"]), span,
                          phase["status"].replace("_", " ")),
        })

    found_checkpoints = [{
        "kind": "checkpoint", "id": one["id"], "project_id": one["project_id"],
        "title": one["name"],
        "meta": facts(project_name(one["project_id"]),
                      f"due {one['target_date']}" if one["target_date"] else "no date",
                      "reached" if one["achieved"] else "not reached"),
    } for group in db.milestones_by_project().values() for one in group
        if needle in one["name"].casefold()]

    found_deliverables = []
    for group in db.deliverables_by_project().values():
        for one in group:
            named = (int(ref.group(1)) == one["id"]) if ref else needle in one["name"].casefold()
            if not named:
                continue
            phase = phases.get(one["phase_id"], {})
            found_deliverables.append({
                "kind": "deliverable", "id": one["id"], "project_id": one["project_id"],
                "phase_id": one["phase_id"], "title": one["name"],
                "meta": facts(f"D-{one['id']}", project_name(one["project_id"]),
                              phase.get("name", ""), "done" if one["done"] else ""),
            })

    found_sprints = []
    for number, name in reversed(sprint_files(SPRINTS_DIR)):
        if len(found_sprints) >= SEARCH_PER_KIND:
            break
        try:
            where = find_in_sprint(read_sprint_file(os.path.join(SPRINTS_DIR, name)), needle)
        except (OSError, UnicodeDecodeError):
            continue
        if where:
            found_sprints.append({
                "kind": "sprint", "number": number,
                "title": sprint_summary(number, name)["heading"] or name,
                "meta": where["snippet"], "block": where["block"], "row": where["row"],
            })

    return [hit for group in (found_projects, found_phases, found_checkpoints,
                              found_deliverables, found_sprints)
            for hit in group[:SEARCH_PER_KIND]]


@app.get("/api/workload")
def read_workload():
    """What everybody is carrying, grouped by person. The same scan as `/api/mine`.

    **Ungated on purpose, and there is no root user.** Everyone opens this and
    sees the same answer -- a viewer who saw more than another viewer would be a
    permission, which is the whole of what non-negotiable 7 refuses. It takes no
    handle for the same reason.

    People with nothing against them are included with an empty list: "Bernard has
    nothing this fortnight" is the answer somebody is looking for, and dropping
    the row would make it indistinguishable from Bernard not existing.
    """
    people = directory_handles()
    handles = [person["handle"] for person in people]
    rows = scan_sprint_people(handles)

    by_handle = {person["handle"]: [] for person in people}
    for entry in rows:
        by_handle.setdefault(entry["handle"], []).append(entry)

    groups = []
    for person in people:
        mine = by_handle.get(person["handle"], [])
        groups.append({
            "handle": person["handle"],
            "display_name": person["display_name"],
            "rows": mine,
            "tally": task_tally(mine),
        })
    # Busiest first, then alphabetically -- the page is read to find who is
    # carrying too much, and an empty person at the top buries that.
    groups.sort(key=lambda group: (-group["tally"]["ringing"],
                                   group["handle"].lower()))
    return {"groups": groups, "tally": task_tally(rows)}


# --- the year review -------------------------------------------------------------
#
# PROMPT.md amendment 16. One hidden page (`#review`, in no menu) with a Team /
# person picker. Everything is derived on read from the plan and the sprint files;
# nothing is stored, and the page answers identically for anybody who opens it --
# the same footing as `/api/workload`. The arithmetic is `validation.review_*`;
# this is the reading and the assembly.

# A column naming who did the row. `Reviewer` is read apart: a reviewer is
# credited a review, never the row's SP. Headers are compared through
# `validation.column_name`, so `**PIC**`, `PIC(s)` and `pic` all read; the
# plurals are listed because a team writes `Reviewers` as often as `Reviewer`.
PIC_COLUMNS = ("pic", "pics", "owner", "owners", "assignee", "assignees")
REVIEWER_COLUMNS = ("reviewer", "reviewers")
TASK_COLUMNS = ("task", "work")
TIME_COLUMNS = SPRINT_TIME_COLUMNS
REVIEW_SUBJECT_TEAM = "team"
# Shown on the page; the full lists are in the payload for the AI and the print.
REVIEW_LIST_LIMIT = 200


def heading_level(raw):
    """1-6 for an ATX heading, 1 or 2 for a setext one (`===` / `---` under it)."""
    lines = (raw or "").splitlines()
    first = lines[0].lstrip() if lines else ""
    if first.startswith("#"):
        return len(first) - len(first.lstrip("#"))
    return 1 if len(lines) > 1 and lines[1].strip().startswith("=") else 2


def review_tables(text):
    """Every table in one sprint file, with what the review needs to read it.

    The one walk of a sprint file the review, the Status picker and the dry run
    share, so all three agree on which column is which. Each table comes with
    its block index, its kind of work (`validation.review_kind`, from the whole
    chain of headings above it, so a `### Carry-over` inside the platform
    section stays platform), its innermost heading, its headers as matched
    (`validation.column_name`) and the positions of the columns that matter --
    -1 where a table has none.
    """
    chain = []
    for at, block in enumerate(split_blocks(text)):
        if block["type"] == "heading":
            chain = heading_chain(chain, heading_level(block["raw"]),
                                  heading_text(block["raw"]))
            continue
        table = block.get("table")
        if not table:
            continue
        head = [column_name(cell) for cell in table["head"]]

        def first(names):
            return next((index for index, name in enumerate(head) if name in names), -1)

        yield {
            "block": at, "table": table, "head": head,
            "kind": review_kind(text for _, text in chain),
            "section": chain[-1][1] if chain else "",
            "pic_at": first(PIC_COLUMNS),
            "reviewer_ats": [index for index, name in enumerate(head)
                             if name in REVIEWER_COLUMNS],
            "task_at": first(TASK_COLUMNS),
            "status_at": first((STATUS_COLUMN,)),
            "points_at": first(POINTS_COLUMNS),
            "time_at": first(TIME_COLUMNS),
            "total": total_row(table),
        }


def review_rows(text, handles):
    """Every row of every work table in one sprint file, as the review reads it.

    A work table is one with a PIC column, so the capacity and carry-over tables
    stay out. The Total row and wholly empty rows are skipped. Which kind of
    work a table holds comes from the headings above it (`review_tables`).

    The task is the cell under `Task` or `Work` when the table has one -- the
    interrupt table starts with a Date -- and otherwise the first non-empty cell.
    The row's first deliverable or checkpoint reference is kept as `ref`, for the
    caller to resolve to a project.
    """
    found = []
    for one in review_tables(text):
        if one["pic_at"] < 0:
            continue
        kind = one["kind"]
        for number, row in enumerate(one["table"]["rows"]):
            if number == one["total"] or not any(cell.strip() for cell in row):
                continue

            def cell(index):
                return row[index].strip() if 0 <= index < len(row) else ""

            task = PROJECT_REF.sub("", cell(one["task_at"])).strip() or next(
                (text.strip() for text in row if text.strip()), "")
            pic = cell(one["pic_at"])
            if kind == REVIEW_INTERRUPT and not cell(one["task_at"]) and not pic:
                continue
            refs = row_references(row)
            found.append({
                "kind": kind, "section": one["section"], "task": task,
                "pic": pic, "pic_handles": named_handles(pic, handles),
                "reviewers": [handle for index in one["reviewer_ats"]
                              for handle in named_handles(cell(index), handles)],
                "points": cell(one["points_at"]),
                "status": cell(one["status_at"]),
                "time": cell(one["time_at"]),
                "ref": refs[0][0] if refs else None,
                "block": one["block"], "row": number,
            })
    return found


def review_sprints(handles, project_of):
    """Every sprint file, read for the review. `project_of` maps a ref to a project id."""
    sprints = []
    for number, name in sprint_files(SPRINTS_DIR):
        path = os.path.join(SPRINTS_DIR, name)
        try:
            text = read_sprint_file(path)
        except (OSError, UnicodeDecodeError):
            continue
        rows = review_rows(text, handles)
        for row in rows:
            row["project_id"] = project_of(row.pop("ref"))
        sprints.append({"number": number, "name": name,
                        "window": sprint_window_from_heading(text.split("\n", 1)[0]),
                        "rows": rows})
    return sprints


# The fields a slip can be about: a date, the weeks that move a phase's end, a
# project taken back to an idea, a re-baseline, and an actual delivery day
# corrected after the tick.
SLIP_FIELDS = ("start_date", "duration_weeks", "target_date", "stage", "baseline",
               "delivered_on", "achieved_on")


# What moves a day something was due, and the reset that starts its count again.
ACCURACY_FIELDS = ("start_date", "duration_weeks", "target_date", "baseline")


def review_slips(year, projects, phases, milestones):
    """Dates moved on committed work in `year`, with the reason given at the time.

    One entry per act: a phase whose start and weeks moved in one save is one
    line, and so is a re-baseline. Left out, so one slip reads as one:

    - **items that moved because another did** -- the banner's followers carry
      `validation.FOLLOWED_MARK`, and the edit they followed is listed itself;
    - **a change and its undo** (`validation.reversed_changes`) -- the date is
      back where it was, so nothing slipped.

    An actual delivery day changed after the tick is listed too, with its reason
    -- it moves the comparison with the promise as surely as a planned date.
    """
    names = {"project": {one["id"]: one for one in projects},
             "phase": {one["id"]: one for one in phases},
             "milestone": {one["id"]: one for one in milestones}}
    versions = db.versions_in_year(year, SLIP_FIELDS)
    undone = reversed_changes(versions)
    entries = {}
    for version in versions:
        if (not version["reason"] or version["id"] in undone
                or is_followed_reason(version["reason"])):
            continue
        field = version["field"]
        row = names.get(version["entity"], {}).get(version["entity_id"])
        if row is None:
            continue
        project_id = row["id"] if version["entity"] == "project" else row.get("project_id")
        key = (version["entity"], version["entity_id"], version["at"], version["reason"])
        entry = entries.setdefault(key, {
            "at": version["at"], "author": version["author"], "reason": version["reason"],
            # Drawn on its own line, and never summed by who moved it (amendment 17).
            "cause": version["cause"], "entity": version["entity"], "entity_id": version["entity_id"],
            "project_id": project_id,
            "project": names["project"].get(project_id, {}).get("name", ""),
            "item": row.get("name", "") if version["entity"] != "project" else "",
            "fields": [], "days": None,
        })
        entry["fields"].append(field)
        moved = days_moved(field, version["old_value"], version["new_value"])
        if moved is not None:
            entry["days"] = (entry["days"] or 0) + moved
    return list(entries.values())


def review_accuracy(year, today, projects, phases, milestones):
    """Planning accuracy per quarter (PROMPT.md amendment 17). The team view's only.

    Committed projects, and never one closed without finishing (amendment 18).
    On a project already done, an item nobody marked is left out: it is not
    still running late, and no day says when it landed.
    """
    counted = {one["id"]: one for one in projects
               if is_committed(one.get("stage"))
               and not (one.get("stage") == "done" and one.get("end_kind") == END_CLOSED)}
    items = [one for one in promised_items(phases, milestones)
             if one["project_id"] in counted
             and (one["on"] or counted[one["project_id"]].get("stage") != "done")]
    return planning_accuracy(items, db.versions_of_fields(ACCURACY_FIELDS), year, today)


def review_projects(year, today, big_points):
    """Every project as the review draws it, plus the rows it was built from."""
    projects = db.list_projects()
    phases = db.phases_by_project()
    deliverables = db.deliverables_by_project()
    milestones = db.milestones_by_project()
    reviewed = []
    for project in projects:
        own_phases = phases.get(project["id"], [])
        own_milestones = milestones.get(project["id"], [])
        stage = project_stage(project, own_phases, deliverables.get(project["id"], []),
                              own_milestones, today)
        one = review_project(project, own_phases, own_milestones, stage, big_points)
        one["in_year"] = project_in_year(one, year, today)
        reviewed.append(one)
    return projects, phases, deliverables, milestones, reviewed


def review_years(sprints, reviewed, today):
    """The years the stepper offers: any with a sprint or a delivery, and this one."""
    years = {as_date(today).year}
    years.update(found for found in (sprint_year(one["window"]) for one in sprints) if found)
    years.update(int(one["delivered_on"][:4]) for one in reviewed if one["delivered_on"])
    return sorted(years)


def build_review(year, subject, today=None):
    """The whole review payload for one year and one subject: `team` or a handle."""
    today = as_date(today or date.today())
    settings = db.get_settings()
    big_points = int(settings.get("review_big_points") or 15)
    raw_credit = settings.get("review_credit")
    credit = 1.0 if raw_credit is None else float(raw_credit)

    people = directory_handles()
    handles = [person["handle"] for person in people]
    projects, phases, deliverables, milestones, reviewed = review_projects(year, today, big_points)
    flat_phases = [one for group in phases.values() for one in group]
    flat_milestones = [one for group in milestones.values() for one in group]
    project_of_deliverable = {one["id"]: one["project_id"]
                              for group in deliverables.values() for one in group}
    project_of_milestone = {one["id"]: one["project_id"] for one in flat_milestones}

    def project_of(ref):
        if not ref:
            return None
        kind, number = ref
        return (project_of_deliverable if kind == "D" else project_of_milestone).get(number)

    sprints = review_sprints(handles, project_of)
    work = review_work(sprints, year, credit)
    names = {one["id"]: one["name"] for one in projects}

    def with_names(figures):
        for one in figures["projects"]:
            one["name"] = names.get(one["project_id"], "")
        return figures

    in_year = [one for one in reviewed if one["in_year"]]
    phase_rows = phase_deliveries(flat_phases, year)
    checkpoint_rows = checkpoint_deliveries(flat_milestones, year)
    slips = review_slips(year, projects, flat_phases, flat_milestones)
    for row in phase_rows + checkpoint_rows:
        row["project"] = names.get(row["project_id"], "")

    payload = {
        "year": int(year),
        "years": review_years(sprints, reviewed, today),
        "today": today.isoformat(),
        "settings": {"big_points": big_points, "review_credit": credit},
        "people": [{"handle": one["handle"], "display_name": one["display_name"]}
                   for one in people],
        "sprints": {"counted": len(work["sprints"]),
                    "numbers": [one["number"] for one in work["sprints"]],
                    "undated": work["undated"]},
    }

    def closed_apart(rows):
        # Amendment 18: a project closed without finishing is never delivered
        # (`validation.project_delivery`) and is listed apart with its cause.
        # Planning accuracy leaves it out too (`review_accuracy`).
        return [{"id": one["id"], "name": one["name"], "owner": one["owner"],
                 "end_cause": one["end_cause"], "end_note": one["end_note"]}
                for one in rows if one["closed"]]

    if (subject or REVIEW_SUBJECT_TEAM).lower() == REVIEW_SUBJECT_TEAM:
        delivered = [one for one in in_year if one["delivered"]]
        kinds = {}
        for one in delivered:
            kinds[one["kind"]] = kinds.get(one["kind"], 0) + 1
        glance = []
        for person in people:
            owned = [one for one in in_year
                     if owned_by(one["owner"], person["handle"], person["display_name"])]
            figures = work["people"].get(person["handle"])
            glance.append(review_glance(person["handle"], person["display_name"], owned, figures))
        matched = {one["id"] for one in in_year
                   if any(owned_by(one["owner"], person["handle"], person["display_name"])
                          for person in people)}
        strays = {}
        for one in in_year:
            if one["owner"].strip() and one["id"] not in matched:
                strays.setdefault(one["owner"].strip(), []).append(one)
        for owner, owned in sorted(strays.items()):
            glance.append({**review_glance("", owner, owned, None), "in_directory": False})
        payload.update({
            "subject": REVIEW_SUBJECT_TEAM,
            "work": with_names(work["team"]),
            "projects": in_year,
            "delivered": {"count": len(delivered),
                          "big": sum(1 for one in delivered if one["big"]),
                          "small": sum(1 for one in delivered if not one["big"]),
                          "no_day": sum(1 for one in delivered if not one["delivered_on"]),
                          **delivery_tally([{"late": one["delivered_late"]}
                                            for one in delivered])},
            "closed": closed_apart(in_year),
            "phases": {**delivery_tally(phase_rows), "list": phase_rows},
            "checkpoints": {**delivery_tally(checkpoint_rows), "list": checkpoint_rows},
            "quarter_goals": quarter_goal_tally(list(db.quarter_goals_by_period().values()), year),
            "kinds": sorted(({"kind": kind, "count": count} for kind, count in kinds.items()),
                            key=lambda one: (-one["count"], one["kind"])),
            "slips": slips,
            "accuracy": review_accuracy(year, today, projects, flat_phases, flat_milestones),
            "glance": glance,
            "problems": work["problems"],
        })
        return payload

    wanted = (subject or "").strip().lstrip("@").lower()
    person = next((one for one in people if one["handle"].lower() == wanted), None)
    if person is None:
        raise HTTPException(status_code=404, detail=f"No one called @{subject} in the directory.")
    owned = [one for one in in_year
             if owned_by(one["owner"], person["handle"], person["display_name"])]
    owned_ids = {one["id"] for one in owned}
    own_phases = [row for row in phase_rows if row["project_id"] in owned_ids]
    payload.update({
        "subject": person["handle"],
        "person": {"handle": person["handle"], "display_name": person["display_name"]},
        "work": with_names(work["people"].get(person["handle"]) or review_work([], year)["team"]),
        "projects": owned,
        "owned": {"count": len(owned), "big": sum(1 for one in owned if one["big"]),
                  "small": sum(1 for one in owned if not one["big"]),
                  "delivered": sum(1 for one in owned if one["delivered"])},
        "closed": closed_apart(owned),
        "phases": {**delivery_tally(own_phases), "list": own_phases},
        "slips": [one for one in slips if one["project_id"] in owned_ids],
        "problems": [one for one in work["problems"] if person["handle"] in one["handles"]],
    })
    return payload


def review_glance(handle, display_name, owned, figures):
    """One line of the team view's people table."""
    figures = figures or {}
    return {
        "handle": handle, "display_name": display_name, "in_directory": True,
        "owned": len(owned),
        "big": sum(1 for one in owned if one["big"]),
        "small": sum(1 for one in owned if not one["big"]),
        "delivered": sum(1 for one in owned if one["delivered"]),
        "product_sp": figures.get("product", {}).get("sp", 0),
        "platform_sp": figures.get("platform", {}).get("sp", 0),
        "reviews": figures.get("reviews", {}).get("count", 0),
        "interrupt_hours": figures.get("interrupts", {}).get("hours", 0),
        "interrupts": figures.get("interrupts", {}).get("items", 0),
    }


@app.get("/api/review")
def read_review(year: int = 0, subject: str = REVIEW_SUBJECT_TEAM):
    """The year review: the team's year, or one person's. Derived on every read.

    **Ungated beyond the sign-in gate, and the same for everybody**, like
    `/api/workload`: the page is hidden (in no menu) rather than protected, as the
    requester chose, and there is no viewer for whom it answers differently.
    """
    return build_review(year or date.today().year, subject)


@app.get("/api/review/ai")
def read_review_ai(year: int = 0, subject: str = REVIEW_SUBJECT_TEAM, refresh: bool = False):
    """AI review suggestions over the same figures `/api/review` returns.

    A separate request so the page draws its figures at once and the slower call
    fills its own box afterwards. Off without `OPENAI_API_KEY`, and it says so;
    an error from the provider is a state of this box, never of the page.
    Nothing is stored -- the reply is reused in memory while the figures match.
    """
    review = build_review(year or date.today().year, subject)
    return ai.suggest(ai.review_digest(review), refresh=refresh)


@app.post("/api/sprints/marks")
def write_sprint_marks(request: Request, body: SprintMarks):
    """Push one deliverable's or checkpoint's tick into the task lines that name it.

    **The one place this app writes a document you did not type in**, and it is
    deliberate: a task line's box draws the deliverable's tick, so leaving the
    marker behind would make the file disagree with the screen it is drawn on. A
    deliverable carried over is named in two files, so this is rarely one file.

    Declared above `/api/sprints/{number}` for the reason `links` is: `marks` is
    not a number, and the route declared first is the one that answers.

    Three things it does not do. It never touches a cell without a box in it --
    a row's Status column is a five-state note and stays yours; what it does reach
    inside a table is a checkbox line, which draws the deliverable's tick exactly
    as a task line outside the table does. It never touches the template,
    which is not in `SPRINTS_DIR` at all. And it skips the files the caller names,
    which are the ones the editor is holding unsaved: their disk copy is already
    behind, and writing under an open editor is how typing goes missing.

    The reply names what changed, so the caller can say so and offer it back.
    """
    author = signed_in_name(request)
    key = body.key()
    changed = []
    for number, name in sprint_files(SPRINTS_DIR):
        if number in body.skip:
            continue
        path = os.path.join(SPRINTS_DIR, name)
        text, lines = marked_for(read_sprint_file(path), key, body.done)
        if lines:
            # Snapshotted like any other save, and the most worth having: this is
            # the one place the app writes a document nobody typed in, so "why
            # did this file change when I was not in it" is a real question.
            snapshot = snapshot_sprint_file(path, author)
            write_sprint_file(path, text)
            db.log_sprint_edit(
                name, author,
                f"pushed the tick for {key[0]}-{key[1]} into {lines} line(s)",
                snapshot)
            announce_sprint(number, os.path.getmtime(path))
            changed.append({"number": number, "name": name, "lines": lines})
    return {"files": changed}


@app.get("/api/sprints")
def list_sprints():
    """Every sprint file on disk, for the picker. Lowest number first.

    Each row carries the days it covers and `overlaps`, the other sprints it runs
    alongside -- a shared handover day does not count, see `windows_overlap`.
    Creating an overlap is refused outright, so what this catches is the other way
    in: dates edited by hand afterwards, in a file the app does not own. Reported at
    both ends of the pair, and repaired at neither -- the heading is yours to fix.
    """
    files = [sprint_summary(number, name) for number, name in sprint_files(SPRINTS_DIR)]
    for one in files:
        one["overlaps"] = [
            other["number"] for other in files
            if other["number"] != one["number"]
            and one["window"] and other["window"]
            and windows_overlap(one["window"], other["window"])
        ]
    return files


@app.post("/api/sprints/split")
def split_sprint(body: SprintText):
    """Re-split one edited block, which may have become several or changed type."""
    return {"blocks": document_blocks(body.text)}


@app.post("/api/sprints/table")
def align_sprint_table(body: SprintTable):
    """Write an edited grid back as aligned markdown, and return it as a block.

    The editor never types a pipe: it edits cells and asks for the markdown, so
    padding and alignment happen in `serialise_table` and nowhere else.
    """
    if not body.head and not body.rows:
        raise HTTPException(status_code=422, detail="A table needs at least one row.")
    return {"blocks": document_blocks(serialise_table(body.model_dump()))}


@app.get("/api/sprints/{number}")
def read_sprint(number: int):
    """One sprint file: its whole text, its blocks, and the mtime a save quotes back."""
    path = found_sprint(number)
    text, mtime = read_with_mtime(path)
    return {
        "number": number,
        "name": os.path.basename(path),
        "text": text,
        "mtime": mtime,
        "blocks": document_blocks(text),
    }


@app.get("/api/sprints/{number}/links")
def read_sprint_links(number: int):
    """The deliverables one sprint file names, each with the tick it draws.

    Read again whenever the roadmap changes edition, because the tick belongs to
    the deliverable and can be cleared on another tab. There is deliberately no
    equivalent for `templates/sprint.md`: it is the document a sprint is copied
    *from*, covering no fortnight and planning no work, so a live tick in it would
    be a link to real data from a file about nothing in particular.
    """
    path = found_sprint(number)
    return resolved_links(read_sprint_file(path))


# --- the Sprint page (PROMPT.md amendment 19) ----------------------------------
#
# The calm front end's Sprint page reads one file and the plan, and the rules it
# draws are `validation.py`'s: which rows are linked, what is almost due, what is
# at risk, whose days are free. This is assembly only. Nothing here is stored,
# and the one write it adds -- copying unfinished rows into a new file -- reads
# the earlier file and never writes to it.


def sprint_page_tables(text):
    """Every table of a sprint file, in the shape `validation.sprint_rows` reads.

    Each row's deliverable references (`D` only: a checkpoint reference does not
    make a row linked), the first line of its task cell with references taken
    out, the lines under it, and whether a reference sits in the task cell at
    all -- a copy moves one parked elsewhere into it.
    """
    tables = []
    for one in review_tables(text):
        table = one["table"]
        positions = task_positions(one["head"])
        task_at = max(0, positions["task"])
        refs, labels, in_task, under, project_refs = [], [], [], [], {}
        for at, row in enumerate(table["rows"]):
            named = next((found for found in map(PROJECT_REF.search, row) if found), None)
            if named:
                project_refs[at] = int(named.group(1))
            ids = []
            for (kind, one_id), _ in row_references(row):
                if kind == "D" and one_id not in ids:
                    ids.append(one_id)
            refs.append(ids)
            cell = row[task_at] if task_at < len(row) else ""
            labels.append(without_refs(cell_lines(cell)[0]))
            under.append([{**one, "refs": [f"{kind}-{number}" for kind, number in
                                           (_ref_key(found) for found in DELIVERABLE_REF.finditer(one["text"]))],
                           "text": " ".join(DELIVERABLE_REF.sub("", one["text"]).split())}
                          for one in subtasks(cell)])
            in_task.append(any(_ref_key(found)[0] == "D" for found in DELIVERABLE_REF.finditer(cell)))
        tables.append({"block": one["block"], "head": one["head"], "head_raw": list(table["head"]),
                       "section": one["section"],
                       "table_total": table_total(table, positions),
                       "rows": table["rows"], "total": total_label_row(table["rows"], positions),
                       "refs": refs, "project_refs": project_refs,
                       "labels": labels, "subtasks": under, "ref_in_task": in_task})
    return tables


def page_labels(text, tables):
    """The labels a page draws and answers, each table beside them as a grid."""
    blocks = split_blocks(text)
    found = sprint_labels(label_groups(blocks),
                          [one["block"] for one in tables if task_positions(one["head"])["pic"] >= 0],
                          [one["block"] for one in tables if is_capacity(one["head"])])

    def drawn(group):
        items = []
        for item in group["items"]:
            if item["kind"] == "table":
                table = blocks[item["block"]]["table"]
                items.append({"kind": "table", "block": item["block"],
                              "head": table["head"], "rows": table["rows"]})
            else:
                items.append({key: item[key] for key in ("kind", "title", "label", "value", "nth",
                                                         "list", "block") if key in item})
        return {"heading": group["heading"], "items": items}

    return {"goal_labels": drawn(found["goal"]) if found["goal"] else None,
            "closing": [drawn(group) for group in found["closing"]]}


def table_total(table, positions):
    """A table's Total row for the page: each column after the first, or None.

    Which columns are summed is the file's say (`markdown.total_row`, PROMPT.md
    amendment 11), and so is the sum. `on` is False for a row left labelled plain
    `Total`, which sums nothing until its label is bold again.
    """
    at = total_label_row(table["rows"], positions)
    if at is None:
        return None
    on, row = total_row(table) is not None, table["rows"][at]
    columns = []
    for column in range(1, len(table["head"])):
        text = row[column].strip() if column < len(row) else ""
        total, skipped = column_total(table, column) if on and is_number(text) else (None, 0)
        numbers = sum(1 for one in table["rows"][:at] if column < len(one) and is_number(one[column]))
        columns.append({"c": column, "name": table["head"][column], "text": text,
                        "sum": total, "skipped": skipped, "numbers": numbers})
    return {"row": at, "on": on, "label": row[0], "columns": columns}


def planned_deliverables():
    """Every deliverable some row or line of some sprint file references."""
    found = set()
    for _, name in sprint_files(SPRINTS_DIR):
        try:
            text = read_sprint_file(os.path.join(SPRINTS_DIR, name))
        except (OSError, UnicodeDecodeError):
            continue
        found.update(one["id"] for one in sprint_task_refs(text) if one["kind"] == "D")
    return found


def task_positions(head):
    """Where a task table's columns are, by their matched names. -1 where absent."""
    def at(names):
        return next((index for index, name in enumerate(head) if name in names), -1)
    return {"task": at(SPRINT_TASK_COLUMNS), "pic": at(SPRINT_PIC_COLUMNS),
            "sp": at(SPRINT_POINTS_COLUMNS), "priority": at(SPRINT_PRIORITY_COLUMNS),
            "status": at(("status",)), **time_positions(head), **detail_positions(head)}


def first_task_table(text):
    """The file's first table with a task, PIC, SP and Status column, and its positions.

    Where a carried row and a row added from the Due soon panel land. A column
    is matched by name, never by the heading above the table. None if there is
    no such table.
    """
    for one in review_tables(text):
        positions = task_positions(one["head"])
        if min(positions["task"], positions["pic"], positions["sp"], positions["status"]) >= 0:
            return one, positions
    return None


def carried_into(text, number, picked):
    """`text` with the picked unfinished rows of sprint `number` copied into it.

    A row lands under the heading it had (`validation.carry_table`), or in the
    new file's first task table -- one with a task, PIC, SP and Status column --
    where there is none, filling the template's blank rows first. Each picked row
    must still be where the dialog saw it, with the same task, and not done; any
    that is not refuses the whole create (409) rather than copying the wrong
    row. **The earlier file is only read.**
    """
    source = read_sprint_file(found_sprint(number))
    tables = sprint_page_tables(source)
    rows = sprint_rows(tables)
    by_place = {(row["block"], row["row"]): row for row in rows}
    in_task = {(table["block"], at): flag for table in tables
               for at, flag in enumerate(table["ref_in_task"])}
    shape = {table["block"]: {"heading": table["section"], "positions": task_positions(table["head"])}
             for table in tables}
    copies = []
    for one in picked:
        row = by_place.get((one.block, one.row))
        if row is None or (one.task and row["task"] != one.task.strip()):
            raise HTTPException(status_code=409, detail=(
                f"Sprint {number} changed since its rows were listed. Nothing was created."))
        if row["state"] == "done":
            raise HTTPException(status_code=409, detail=(
                f"“{row['task']}” is done in sprint {number} now. Nothing was created."))
        copies.append((shape[one.block], carry_row(row, in_task.get((one.block, one.row), False))))

    targets = [{"heading": one["section"], "positions": task_positions(one["head"]), "table": one}
               for one in review_tables(text)]
    first = first_task_table(text)
    landing, homeless = {}, []
    for source, copy in copies:
        target = carry_table(source, targets)
        if target is None and first:
            target = {"positions": first[1], "table": first[0]}
        if target is None:
            homeless.append(copy)
            continue
        landing.setdefault(target["table"]["block"], (target, []))[1].append(copy)
    # One block replaced by one block each time, so no other block's place moves.
    for index, (target, rows_for) in landing.items():
        blocks = split_blocks(text)
        table = rows_into_table(target["table"]["table"], target["positions"], rows_for)
        text, _ = splice_blocks(text, index, [blocks[index]["raw"]],
                                [{"raw": serialise_table(table), "gap": blocks[index]["gap"]}])
    if not homeless:
        return text, len(copies)

    # A template with no task table: the rows go in one of their own at the end.
    table = rows_into_table({"head": ["Task", "PIC", "Reviewer", "SP", "Priority", "Status", "Remarks"],
                             "align": [], "rows": []},
                            {"task": 0, "pic": 1, "reviewer": 2, "sp": 3, "priority": 4,
                             "status": 5, "note": 6}, homeless)
    ending = "" if text.endswith("\n") else "\n"
    return f"{text}{ending}\n{serialise_table(table)}\n", len(copies)


@app.get("/api/sprints/{number}/page")
def read_sprint_page(number: int):
    """The Sprint page's whole read: one file's rows, and the plan around them.

    Derived on read and stored nowhere, the `/api/late` genus. `mode` is today
    against the file's own dates. `carry` is this file's unfinished rows, which
    the New sprint dialog offers when this is the latest file.
    """
    path = found_sprint(number)
    text, mtime = read_with_mtime(path)
    today = date.today()
    window = sprint_window_from_heading(text.partition("\n")[0])
    tables = sprint_page_tables(text)
    rows = sprint_rows(tables)
    handles = [person["handle"] for person in directory_handles()]
    for row in rows:
        row["pic_problem"] = pic_split(row["pic"], named_handles(row["pic"], handles))["problem"]
    first = first_task_table(text)

    projects = {one["id"]: one for one in db.list_projects()}
    live = {pid for pid, one in projects.items() if one.get("stage") not in (STAGE_IDEA, STAGE_DONE)}
    phases = {}
    for one in db.list_all_phases():
        phases[one["id"]] = {
            "id": one["id"], "name": one["name"], "project_id": one["project_id"],
            "project_name": projects.get(one["project_id"], {}).get("name", ""),
            "status": one.get("status", ""), "start": as_optional_date(one.get("start_date")),
            "due": phase_due(one), "slip": phase_variance(one)["slip"],
        }
    deliverables = []
    for one in deliverable_index().values():
        phase = phases.get(one["phase_id"], {})
        deliverables.append({**one, "done": bool(one["done"]), "phase_name": phase.get("name", ""),
                             "project_name": phase.get("project_name", "")})
    milestones = [{**one, "achieved": bool(one["achieved"]),
                   "project_name": projects.get(one["project_id"], {}).get("name", "")}
                  for rows_of in db.milestones_by_project().values() for one in rows_of
                  if one["project_id"] in live]
    planned = planned_deliverables()
    by_id = {one["id"]: one for one in deliverables}
    info = {one["id"]: {"name": one["name"], "phase_name": one["phase_name"],
                        "project_id": one["project_id"],
                        "due": phases.get(one["phase_id"], {}).get("due")}
            for one in deliverables}
    groups = deliverable_groups(rows, info, window or {"end": today})
    page = {
        "number": number, "name": os.path.basename(path), "mtime": mtime,
        "window": window, "today": today.isoformat(),
        "goal": sprint_goal([block["raw"] for block in split_blocks(text)]),
        "tables": [{"block": one["block"], "head": one["head_raw"], "heading": one["section"],
                    "work": task_positions(one["head"])["pic"] >= 0,
                    "positions": task_positions(one["head"]), "total": one["table_total"],
                    "next": next_row(one["rows"], task_positions(one["head"]))} for one in tables],
        "task_table": first[0]["block"] if first else None,
        "rows": rows,
        "split": link_split(rows),
        "capacity": sprint_capacity(tables, rows),
        # The table itself, for a first name to be added to an empty one.
        "capacity_table": next(({"block": one["block"], "head": one["head_raw"]}
                                for one in tables if is_capacity(one["head"])), None),
        **page_labels(text, tables),
        "choices": deliverable_choices(
            [one for one in deliverables if one["project_id"] in live],
            {pid: one["due"] for pid, one in phases.items()}, planned, today),
        # What a row that is not plan work can be for, picked under the deliverables.
        "live_projects": [{"id": one["id"], "name": one["name"]} for one in projects.values()
                          if is_live(one)],
        "carry": [row for row in rows if row["state"] != "done"],
        "mode": None, "day": 0, "days": 0,
        "due_soon": {"phases": [], "checkpoints": []}, "touches": [],
        "groups": groups,
        "sections": sprint_sections(
            rows, [{"block": one["block"], "heading": one["section"]} for one in tables
                   if task_positions(one["head"])["pic"] >= 0],
            groups["groups"], {pid: one["name"] for pid, one in projects.items()}),
    }
    for row in rows:
        row["project_name"] = projects.get(row["project_ref"], {}).get("name", "")
    for row in page["carry"]:
        found = info.get(row["ref"]) if row["ref"] is not None else None
        row["due"] = found["due"].isoformat() if found and found["due"] else ""
    if window:
        page["mode"] = sprint_mode(window, today)
        page["day"], page["days"] = sprint_day(window, today)
        live_phases = [one for one in phases.values() if one["project_id"] in live]
        page["due_soon"] = due_soon(window, live_phases,
                                    [one for one in deliverables if one["project_id"] in live],
                                    milestones, planned, today)
        linked_phases = {by_id[row["ref"]]["phase_id"] for row in rows
                         if row["ref"] is not None and row["ref"] in by_id}
        page["touches"] = touched_phases(
            window, [one for one in phases.values()
                     if one["project_id"] in live or one["id"] in linked_phases], linked_phases)
    return page


@app.put("/api/sprints/{number}")
def save_sprint(request: Request, number: int, body: SprintSave):
    """Overwrite a sprint file, unless it changed on disk since it was read.

    A stale `mtime` is a 409 carrying the disk value, never a merge and never an
    overwrite: `sprint_review.py` reads these files and you will edit them by
    hand, so the app is not entitled to decide whose version wins.
    """
    path = found_sprint(number)
    current = os.path.getmtime(path)
    if current != body.mtime:
        raise HTTPException(
            status_code=409,
            detail={"error": f"{os.path.basename(path)} changed on disk.", "mtime": current},
        )

    author = signed_in_name(request)
    snapshot = snapshot_sprint_file(path, author)
    write_sprint_file(path, body.text)
    db.log_sprint_edit(os.path.basename(path), author, "saved the whole file", snapshot)
    mtime = os.path.getmtime(path)
    announce_sprint(number, mtime)
    return {"mtime": mtime}


# --- block-addressed writes --------------------------------------------------
#
# A second, finer door onto the same bytes: a write names one run of blocks
# instead of the whole document. It changes no storage -- the markdown file is
# still the one record -- and it replaces nothing: `PUT` above stays exactly as
# it is, because the raw editor writes whole files and so do you, by hand.
#
# What it buys is that two people editing different parts of one fortnight stop
# being a conflict. The block is the unit of refusal, not the end of refusal:
# two people in the *same* block still ends in a 409.

# One try, one retry. Contention is a visible refusal sooner rather than a loop
# that can churn and refuse anyway -- and a refusal here costs a reload, not work.
SPLICE_ATTEMPTS = 2


def splice_conflict(path, text, message):
    """A 409 carrying what is on disk now. Merges nothing, repairs nothing."""
    return HTTPException(
        status_code=409,
        detail={
            "error": message,
            "current": {
                "text": text,
                "mtime": os.path.getmtime(path),
                "blocks": document_blocks(text),
            },
        },
    )


def apply_splice(path, body):
    """Splice one run of blocks into a file, re-reading if it changed under us.

    The caller never sends the whole document, so the wide half of the
    read-modify-write window is already closed; what is left is this function's
    own read-to-write gap. Guarded by re-reading and comparing the **text**
    rather than the mtime -- two writes inside one clock tick can share an mtime,
    and the file is 4KB. Re-matching after a re-read is safe because a moved
    block is still found, so the other write's insert does not cost this one its
    place. `write_sprint_file` is atomic, which is what makes the compare honest.

    Deliberately not a lock: no `threading.Lock` keyed by path, which would make
    one worker a requirement of writing as well as of `/ws`, and no
    `fcntl`/`msvcrt` platform split.
    """
    for _ in range(SPLICE_ATTEMPTS):
        text = read_sprint_file(path)
        try:
            spliced, at = splice_blocks(
                text, body.at, body.expect, [block.model_dump() for block in body.blocks]
            )
        except SpliceRefused as refused:
            raise splice_conflict(path, text, refused.detail)

        if read_sprint_file(path) != text:
            continue
        write_sprint_file(path, spliced)
        return {"mtime": os.path.getmtime(path), "at": at, "blocks": document_blocks(spliced)}

    return_text = read_sprint_file(path)
    raise splice_conflict(
        path, return_text, f"{os.path.basename(path)} is being written to. Nothing was changed."
    )


def landed_splice(body, result):
    """What the write did, in the shape the other pages need to repeat it.

    The run's **new** blocks, sliced out of the document the write produced, so
    they arrive rendered -- a page applying this draws them without asking for
    anything. `expect` rides along unchanged: it is how the receiver checks that
    what it is holding is the same text this write replaced.
    """
    at = result["at"]
    return {
        "at": at,
        "expect": body.expect,
        "blocks": result["blocks"][at:at + len(body.blocks)],
    }


@app.patch("/api/sprints/{number}/blocks")
def splice_sprint(request: Request, number: int, body: BlockSplice):
    """Replace one run of blocks in a sprint file. The rest of the file is untouched."""
    path = found_sprint(number)
    author = signed_in_name(request)
    # Before the write, because the copy has to be of what is about to be
    # replaced. A refused splice therefore leaves a copy nothing logged -- it is
    # a duplicate of the current file, the cap bounds how many can pile up, and
    # the next successful save prunes. Cheaper than not having the old text.
    snapshot = snapshot_sprint_file(path, author)
    result = apply_splice(path, body)
    db.log_sprint_edit(os.path.basename(path), author,
                       f"replaced {len(body.expect)} block(s) from {body.at}", snapshot)
    announce_sprint(number, result["mtime"], landed_splice(body, result))
    return result


# --- one door finer: cells ----------------------------------------------------
#
# A table is one block, so two people in two of its cells were two writes to one
# block and the second was refused. That is the same shape the roadmap's rows
# had before `expect` shrank the guard to a field, and this is the same answer:
# **the cell is the unit of the guard.** A write names the cells it is changing,
# each with the text it believes it is replacing, and only a cell whose own text
# moved is refused.
#
# Structure is deliberately not writable here -- adding or removing a row or a
# column, or changing the alignment, moves what every other cell is addressed
# by, so it stays a whole-block splice. The frontend picks between the two.


def apply_cells(path, body):
    """Write cells into one table of a file, re-reading if it changed under us.

    `apply_splice`'s loop, and for the same reason: the read-to-write gap is
    this function's own, the file is small, and two writes inside one clock tick
    can share an mtime. The grid is read from the file every attempt, so what is
    written is the other person's table with these cells changed -- never the
    caller's copy of it.
    """
    for _ in range(SPLICE_ATTEMPTS):
        text = read_sprint_file(path)
        blocks = split_blocks(text)
        try:
            index = find_table(blocks, body.at, body.head)
            table = write_cells(blocks[index]["table"],
                                [cell.model_dump() for cell in body.cells])
        except SpliceRefused as refused:
            raise splice_conflict(path, text, refused.detail)

        spliced, at = splice_blocks(
            text, index, [blocks[index]["raw"]],
            [{"raw": serialise_table(table), "gap": blocks[index]["gap"]}],
        )
        if read_sprint_file(path) != text:
            continue
        write_sprint_file(path, spliced)
        return {
            "mtime": os.path.getmtime(path),
            "at": at,
            "blocks": document_blocks(spliced),
            # What this write replaced, so the broadcast can name it the way a
            # block splice names its run. Read from the attempt that landed, not
            # from before the loop -- the table may have moved in between.
            "was": blocks[index]["raw"],
        }

    return_text = read_sprint_file(path)
    raise splice_conflict(
        path, return_text, f"{os.path.basename(path)} is being written to. Nothing was changed."
    )


@app.patch("/api/sprints/{number}/label")
def answer_sprint_label(request: Request, number: int, body: LabelWrite):
    """Answer one label of a sprint file. Nothing else in the file changes."""
    path = found_sprint(number)
    author = signed_in_name(request)
    if body.add and body.label.strip().lower() != SPRINT_GOAL_LABEL:
        raise HTTPException(status_code=422, detail="Only a sprint goal can be added to a file.")
    snapshot = snapshot_sprint_file(path, author)
    for _ in range(SPLICE_ATTEMPTS):
        text = read_sprint_file(path)
        try:
            if body.add and not any(item["kind"] == "label" and item["label"].lower() == SPRINT_GOAL_LABEL
                                    for group in label_groups(split_blocks(text)) for item in group["items"]):
                written = add_label(text, body.label.strip(), body.text)
            else:
                written = answer_label(text, body.heading, body.label, body.nth, body.expect, body.text)
        except SpliceRefused as refused:
            raise splice_conflict(path, text, refused.detail)
        if read_sprint_file(path) != text:
            continue
        write_sprint_file(path, written)
        db.log_sprint_edit(os.path.basename(path), author, f"answered {body.label}", snapshot)
        mtime = os.path.getmtime(path)
        announce_sprint(number, mtime)
        return {"mtime": mtime}
    raise splice_conflict(path, read_sprint_file(path),
                          f"{os.path.basename(path)} is being written to. Nothing was changed.")


def changed_cells(body):
    """The cells a write changes, without the ones it only names to be sure of its row."""
    return [cell for cell in body.cells if not same_cell(cell.expect, cell.text)]


def landed_cells(body, result):
    """What a cell write did, in the shape the other pages need to repeat it.

    A splice, so a page with nothing open in that table applies it exactly as it
    applies any other write. `cells` rides along beside it for the pages that do
    have something open there: knowing *which* cells moved is what lets one of
    them take these without giving up the cell its own caret is in.

    Only the cells that changed. A write may name others with the text they
    already have, to be sure of its row; telling a page about one of those would
    write it over what somebody there is typing in it.
    """
    at = result["at"]
    return {
        "at": at,
        "expect": [result["was"]],
        "blocks": result["blocks"][at:at + 1],
        "cells": [cell.model_dump() for cell in changed_cells(body)],
    }


@app.patch("/api/sprints/{number}/cells")
def write_sprint_cells(request: Request, number: int, body: CellWrite):
    """Write named cells of one table. Every other cell of it is untouched."""
    path = found_sprint(number)
    author = signed_in_name(request)
    snapshot = snapshot_sprint_file(path, author)
    result = apply_cells(path, body)
    db.log_sprint_edit(os.path.basename(path), author,
                       f"wrote {len(changed_cells(body))} cell(s)", snapshot)
    announce_sprint(number, result["mtime"], landed_cells(body, result))
    return result


# The one file the editor can open that is not a sprint: `templates/sprint.md`,
# the thing every new sprint file is a copy of. Editing it changes what the
# *next* `POST /api/sprints` writes and touches no file already on disk. Same two verbs as a sprint file, same
# mtime guard, same atomic write: it is a tracked file you also edit by hand.
#
# Its own pair of routes rather than a number, because it has no number: it is
# not in `sprints/`, `sprint_files` cannot see it, and giving it one would put a
# name into the numbering that `next_sprint_number` would then have to skip.


def found_template():
    """The template's path, or a 500 saying where it should be.

    The same message `add_sprint` gives, for the same reason: a missing template
    is a broken checkout rather than anything a request did wrong.
    """
    if not os.path.isfile(SPRINT_TEMPLATE):
        raise HTTPException(
            status_code=500,
            detail=f"No sprint template at {SPRINT_TEMPLATE}.",
        )
    return SPRINT_TEMPLATE


@app.get("/api/template")
def read_template():
    """The sprint template, in the shape the editor reads a sprint file in."""
    path = found_template()
    text, mtime = read_with_mtime(path)
    return {
        "name": os.path.basename(path),
        "path": f"templates/{os.path.basename(path)}",
        "text": text,
        "mtime": mtime,
        "blocks": document_blocks(text),
    }


@app.put("/api/template")
def save_template(body: SprintSave):
    """Overwrite the template, unless it changed on disk since it was read.

    A stale `mtime` is a 409 carrying the disk value, exactly as a sprint file's
    is: this one is checked into git and edited in an editor as often as in the
    app, so the app is no more entitled to decide whose version wins here.
    """
    path = found_template()
    current = os.path.getmtime(path)
    if current != body.mtime:
        raise HTTPException(
            status_code=409,
            detail={"error": f"{os.path.basename(path)} changed on disk.", "mtime": current},
        )

    write_sprint_file(path, body.text)
    mtime = os.path.getmtime(path)
    announce_sprint("template", mtime)
    return {"mtime": mtime}


@app.patch("/api/template/blocks")
def splice_template(body: BlockSplice):
    """Replace one run of blocks in the template. Same operation as a sprint file's."""
    path = found_template()
    result = apply_splice(path, body)
    announce_sprint("template", result["mtime"], landed_splice(body, result))
    return result


@app.patch("/api/template/cells")
def write_template_cells(body: CellWrite):
    """Write named cells of one of the template's tables. A sprint file's operation."""
    path = found_template()
    result = apply_cells(path, body)
    announce_sprint("template", result["mtime"], landed_cells(body, result))
    return result


@app.get("/api/graph")
def read_graph():
    """The map view: the department at the centre, every project around it.

    One payload so the page renders from a single fetch. Numbers here answer
    "how is this going?" -- progress, size and what lands next -- rather than
    "is this wrong?", which is what the warning list is for.

    Dependencies ride along for the hover highlight. They are not drawn on every
    render -- a dozen projects on a radial layout turns into spaghetti -- so the
    map holds them until you point at one end.

    **The same payload feeds the roadmap mode**, which is why the span and the
    quarters are here rather than on a second route: the two modes draw the same
    projects through the same filters, and two fetches would be two answers to
    "which projects exist". `/api/portfolio` has the dates already but drops
    ideas, and ideas are half of what the map is for.

    Nothing here assigns a project to a quarter. `quarters` is read off the span
    the phases already imply, so a project with no dates carries an empty list
    and lands in the roadmap's undated column -- the honest answer, and the one
    that keeps rule 1 intact.
    """
    settings = db.get_settings()
    grouped = db.phases_by_project()
    deliverables = db.deliverables_by_project()
    by_phase = deliverables_by_phase_id(deliverables)
    milestones = db.milestones_by_project()
    today = date.today()

    nodes = []
    for project in with_derived_stage(
            db.list_projects(), grouped, deliverables, milestones, today):
        phases = grouped.get(project["id"], [])
        progress = project_progress(phases)
        delivered = deliverable_progress(deliverables.get(project["id"], []))
        reached, checkpoints = milestone_tally(milestones, project["id"])
        start, end = project_span(project, phases)
        nodes.append({
            "id": project["id"],
            "name": project["name"],
            "stage": project["stage"],
            # What the node is actually drawn from. The map used to style off
            # the stored stage, which meant a project looked committed-not-
            # started until someone remembered to change it by hand.
            "derived_stage": project["derived_stage"],
            "track": project["track"],
            # The map filters and ranks on this; 0 means untiered.
            "tier": project["tier"],
            # What sort of work it is. The map filters on it and tags the node
            # with it; '' means nobody has said. Nothing here derives from it.
            "kind": project["kind"],
            # Who answers for it, and what its phases have raised: drawn on the
            # node, never derived from. PROMPT.md amendment 10.
            "owner": project["owner"],
            "challenges": phase_challenges(phases),
            "goal": project["goal"],
            "phases_done": progress["done"],
            "phases_total": progress["total"],
            "deliverables_done": delivered["done"],
            "deliverables_total": delivered["total"],
            # How full the node draws and what the percentage in it says. Phases
            # are the 100% and each one's share is filled by the deliverables
            # named under it, so neither tally alone is the answer -- see
            # `validation.completion_fraction` for why the two flatter models
            # were rejected. `None` where there are no phases: no frame, no
            # fraction, and the node draws neither a wedge nor a number.
            # The same field rides on `/api/portfolio`, so the two charts cannot
            # disagree about how far along a project is. Display only, rule 4.
            "completion": completion_fraction(phases, by_phase),
            # The green splits `done` into delivered and merely closed. The phase
            # tally beside it stays on the label: it still says how much of the
            # work is finished. Same pair as `/api/projects`, from the same
            # helper, so the map and the sidebar cannot disagree.
            "milestones_reached": reached,
            "milestones_total": checkpoints,
            "effort_points": project_effort_points(phases),
            "next_date": next_phase_boundary(phases, today),
            # The roadmap mode's three fields. Same span the portfolio's
            # swimlanes report, from the same function, so the two tabs cannot
            # disagree about when a project runs. `quarters` is empty for
            # undated work, which is what puts it in the undated column.
            "span_start": start.isoformat() if start else UNSCHEDULED,
            "span_end": end.isoformat() if end else UNSCHEDULED,
            "quarters": quarters_spanned(start, end),
        })

    columns, beyond = roadmap_quarters(
        [(node["span_start"], node["span_end"]) for node in nodes], today)

    return {
        "department_name": settings["department_name"],
        "projects": nodes,
        "dependencies": db.list_all_dependencies(with_names=True),
        # --- the roadmap mode's own half of the payload ---
        "quarters": [quarter_column(period) for period in columns],
        # How many dated quarters fall past the last column drawn. Named rather
        # than dropped: a grid that silently stops reads as "that is all there
        # is", and one date typed years out would otherwise stretch it to
        # nothing. See `validation.roadmap_quarters`.
        "quarters_beyond": beyond,
        "quarter_goals": db.quarter_goals_by_period(),
        "milestones": drawable_checkpoints(milestones),
    }


def quarter_column(period):
    """One roadmap column: its period and the dates it covers.

    The bounds ride along so the frontend can label a column without
    reimplementing the calendar, which is the copy that would drift.
    """
    first, last = quarter_bounds(period)
    return {"period": period, "start": first.isoformat(), "end": last.isoformat()}


def drawable_checkpoints(by_project):
    """Every dated checkpoint, flat, each tagged with the quarter it falls in.

    The map's twin of `drawable_milestones`, and deliberately not that function:
    the portfolio filters to committed projects because an idea has no bar to
    hang a diamond on, while the map draws ideas and lets the status filter
    decide. Undated ones are left out for the same reason as there -- there is
    no quarter to put them in -- and the roadmap says how many it dropped.
    """
    drawn = []
    for milestones in by_project.values():
        for item in milestones:
            if not item.get("target_date"):
                continue
            drawn.append({**item, "quarter": quarter_of(item["target_date"])})
    return drawn


# --- tracks -----------------------------------------------------------------
#
# A track level is not a row. It exists because projects spell it, so the two
# edits the map offers are both rewrites of `project.track` on whatever sits
# under the level you pointed at -- see `validation.retrack`. Everything drawn
# from those strings (rings, wedge sizes, hues, the legend, the portfolio rail,
# the picker) re-derives on the next read, so there is nothing else to update.
#
# Both are writes, never inferences: the level appears when someone presses the
# button, the same way a promotion works.


def apply_retrack(target, name=None, author=""):
    """Run one retrack and announce it. Returns the payload both routes send."""
    projects = db.list_projects()
    moves = retrack(projects, target, name)
    if not moves:
        raise HTTPException(
            status_code=404,
            detail=f"No project sits under “{track_value(target)}”.",
        )
    db.retrack_projects([(move["id"], move["to"]) for move in moves], author=author)
    # Once for the batch: every listener reloads whole.
    announce_roadmap()
    return {"path": target, "moved": len(moves), "moves": moves}


@app.post("/api/tracks/insert")
def insert_track_level(request: Request, body: TrackInsert):
    """Put a new level above an existing one, taking its subtree with it.

    Insert-*above*, because a level with nothing under it cannot be drawn: the
    map only knows the levels projects name. So the new one arrives holding the
    subtree it was pointed at, and grouping a second branch under it is a second
    insert -- two nodes of the same name under different parents stay two nodes,
    since one project carries one path.
    """
    target = track_path(track_value(body.path))
    if not target:
        raise HTTPException(status_code=400, detail="Name the level to insert above.")
    if not is_track_segment(body.name):
        raise HTTPException(
            status_code=400,
            detail="A level is one name and cannot contain “/”.",
        )
    return apply_retrack(target, body.name.strip(), signed_in_name(request))


@app.post("/api/tracks/remove")
def remove_track_level(request: Request, body: TrackRemove):
    """Take a level out of the tree; whatever was under it rises one level.

    Removes the level, never the projects. A project whose only level this was
    ends up untracked -- which is why the request has to carry `confirm`.
    """
    target = track_path(track_value(body.path))
    if not target:
        raise HTTPException(status_code=400, detail="Name the level to remove.")
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Removing a level rewrites every project under it. "
                   "Send confirm to go ahead.",
        )
    return apply_retrack(target, author=signed_in_name(request))


@app.post("/api/projects/{project_id}/layout")
def layout_project(request: Request, project_id: int):
    """Place every unscheduled phase back to back from the project start date.

    Explicitly user-triggered -- this is not auto-scheduling. Phases that already
    have dates keep them and only push the cursor forward so nothing overlaps.
    """
    project = require_project(project_id)
    if not is_scheduled(project):
        raise HTTPException(
            status_code=400,
            detail="Set the project start date before laying out phases.",
        )

    phases = db.list_phases(project_id)
    placements = sequential_layout(phases, project["start_date"])
    author = signed_in_name(request)
    for phase_id, start_date in placements.items():
        db.update_phase(phase_id, {"start_date": start_date}, author=author)

    # Once for the batch, not once per phase: every listener reloads whole.
    announce_roadmap()
    return {"placed": len(placements), "placements": placements}


@app.get("/api/projects/{project_id}/shift")
def preview_shift(project_id: int, phase: int, after: str, days: int,
                  exclude: str = ""):
    """What the "move the later items too?" offer would do. Reads only.

    Asked after a phase's start or weeks were saved: `phase` is the one edited,
    `after` its end date before the edit, `days` how far that end moved, and
    `exclude` the rows unticked in the table, as `kind:id,kind:id`. The rules
    are `validation.shift_offer` and `reorder_by_date`; nothing is written here.

    `replace` names the rows "re-place by date" would move in the table, for
    the ticked rows only -- so the banner can say how many before anyone ticks.
    """
    require_project(project_id)
    phases = db.list_phases(project_id)
    milestones = db.list_milestones(project_id)
    offer = shift_offer(phases, milestones, phase, after, days)
    left_out = {part.strip() for part in exclude.split(",") if part.strip()}
    new_dates = {(item["kind"], item["id"]): item["to"] for item in offer["move"]
                 if f"{item['kind']}:{item['id']}" not in left_out}
    offer["replace"] = reorder_by_date(phases, milestones, new_dates)["replaced"]
    return offer


@app.post("/api/projects/{project_id}/shift")
def apply_shift(request: Request, project_id: int, body: ShiftIn):
    """Move the items somebody ticked in the banner, by the same number of days.

    **User-triggered, and only ever what was listed** -- the same footing as
    `/layout`, and the reason this is not the auto-rescheduling non-negotiable 1
    refuses. Each item carries the date the banner showed; if any row has moved
    since, nothing is written and the answer is 409. Undo is this same call with
    `days` negated, each item's new date as its `expect`, and `order` built
    from the `reordered` this call returned (each row's `from`).
    """
    project = require_project(project_id)
    if (not body.items or body.days == 0) and not body.order:
        return {"moved": 0, "reordered": []}
    reason = clean_reason(body.reason)
    cause = clean_cause(body.cause)
    # Every item here is dated (an undated one is refused below), so on a
    # committed project every one of them is a promise moving.
    if body.days and body.items and is_committed(project["stage"]):
        followed = followed_reason(project_id, body.follows)
        if followed:
            reason = followed
        require_reason(["shift"], reason)
    moves = []
    for item in body.items if body.days else []:
        expected = clean_date(item.expect)
        if not expected:
            raise HTTPException(status_code=422,
                                detail="An undated item cannot be shifted.")
        moves.append((item.kind, item.id, expected, shift_date(expected, body.days)))

    reordered = []
    if body.replace and moves:
        reordered = reorder_by_date(
            db.list_phases(project_id), db.list_milestones(project_id),
            {(kind, row_id): new for kind, row_id, _, new in moves})["orders"]
    orders = [(row["kind"], row["id"], row["to"]) for row in reordered]
    orders += [(row.kind, row.id, row.sort_order) for row in body.order]

    stale = db.shift_dates(
        project_id, moves, author=signed_in_name(request), orders=orders,
        reason=reason, cause=cause,
        fill=lambda kind, before, after: baseline_fill(
            kind, project["stage"], before, after))
    if stale:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "Some of these dates changed since the offer was shown. "
                         "Nothing was moved.",
                "stale": stale,
            },
        )
    announce_roadmap()
    return {"moved": len(moves), "reordered": reordered}


@app.post("/api/projects/{project_id}/baseline")
def rebaseline_project(request: Request, project_id: int, body: Rebaseline):
    """Replace the promise with the plan as it stands. Always needs a reason.

    The deliberate reset for an agreed replan -- scope cut, priorities changed
    by whoever can change them. Every phase and checkpoint takes its current
    dates as its baseline (an undated one is cleared), each row logged with the
    reason, and the project logs one `baseline` row of its own so its history
    says that the promise was reset, when, by whom and why. Amendment 15.
    """
    require_project(project_id)
    reason = clean_reason(body.reason)
    cause = clean_cause(body.cause)
    require_reason(["baseline"], reason)
    author = signed_in_name(request)
    rows = [("phase", one) for one in db.list_phases(project_id)]
    rows += [("milestone", one) for one in db.list_milestones(project_id)]
    reset = db.set_baselines(
        project_id, [(kind, row["id"], baseline_of(kind, row)) for kind, row in rows],
        author=author, reason=reason, cause=cause)
    db.log_project_event(project_id, "baseline", "reset", author=author, reason=reason, cause=cause)
    announce_roadmap()
    return {"reset": reset}


@app.get("/api/causes")
def read_causes():
    """The causes a moved date or a close without finishing can pick (amendments 17 and 18)."""
    return {"causes": db.list_causes()}


@app.put("/api/projects/{project_id}")
def edit_project(request: Request, project_id: int, body: ProjectPatch):
    project = require_project(project_id)
    fields = body.model_dump(exclude_unset=True)
    require_unchanged(project, fields.pop("expect", None), "project")
    reason = clean_reason(fields.pop("reason", None))
    cause = clean_cause(fields.pop("cause", None))
    if "start_date" in fields:
        fields["start_date"] = clean_date(fields["start_date"])
    # Promoting a future direction is this same edit with stage='planned': the
    # row keeps its id, goal and anything else already written against it.
    if "stage" in fields:
        fields["stage"] = clean_stage(fields["stage"])
    # Amendment 15: a committed start date moves only with a reason, and so
    # does the project itself going back to an idea -- that is the door the
    # sticky baseline exists to close, so it is not left unexplained either.
    needed = reason_needed_for("project", project["stage"], project, fields)
    if "stage" in fields and uncommit_needs_reason(project["stage"], fields["stage"]):
        needed.append("stage")
    require_reason(needed, reason)
    require_end_words(project, fields)
    if "tier" in fields:
        fields["tier"] = clean_tier(fields["tier"])
    if "kind" in fields:
        fields["kind"] = clean_kind(fields["kind"])
    if "owner" in fields:
        fields["owner"] = clean_owner(fields["owner"])
    for field in ("live_on", "retired_on"):
        if field in fields:
            fields[field] = clean_date(fields[field])
    if "enhances" in fields:
        fields["enhances"] = clean_enhances(fields["enhances"], project_id)
    author = signed_in_name(request)
    updated = db.update_project(project_id, fields, author=author, reason=reason, cause=cause)
    if "stage" in fields and crosses_commitment(project["stage"], fields["stage"]):
        fill_empty_baselines(project_id, author=author, reason=reason, cause=cause)
    announce_roadmap()
    return updated


def clean_enhances(value, project_id=None):
    """The project an enhancement names, or None. It has to exist and be another one."""
    if value is None:
        return None
    if value == project_id or db.get_project(value) is None:
        raise HTTPException(status_code=422, detail="That project cannot be enhanced: it is not there.")
    return value


@app.post("/api/projects/{project_id}/log", status_code=201)
def add_live_note(request: Request, project_id: int, body: LiveNoteIn):
    """Write a line in a project's log. PROMPT.md amendment 24."""
    require_project(project_id)
    entry = clean_live_note({"text": body.text, "link": body.link,
                             "noted_on": body.noted_on or date.today().isoformat()})
    note = db.create_live_note(project_id, author=signed_in_name(request), **entry)
    announce_roadmap()
    return note


@app.put("/api/log/{note_id}")
def edit_live_note(request: Request, note_id: int, body: LiveNotePatch):
    note = require_live_note(note_id)
    fields = {key: value for key, value in body.model_dump(exclude_unset=True).items()
              if value is not None}
    require_unchanged(note, fields.pop("expect", None), "line")
    entry = clean_live_note({**{key: note[key] for key in ("text", "noted_on", "link")}, **fields})
    note = db.update_live_note(note_id, {key: entry[key] for key in fields},
                               author=signed_in_name(request))
    announce_roadmap()
    return note


@app.delete("/api/log/{note_id}", status_code=204)
def remove_live_note(note_id: int):
    require_live_note(note_id)
    db.delete_live_note(note_id)
    announce_roadmap()


def clean_live_note(entry):
    """A log line tidied, or a 422 saying what is missing."""
    entry = {"text": " ".join(entry["text"].split()), "link": entry["link"].strip(),
             "noted_on": entry["noted_on"].strip()}
    problem = live_note_problem(entry)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    return entry


def require_live_note(note_id):
    note = db.get_live_note(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="That line is not in the log any more.")
    return note


def project_came_up(project_id):
    """Every sprint row naming this project, read from the files each time."""
    found = []
    for number, name in sprint_files(SPRINTS_DIR):
        try:
            text = read_sprint_file(os.path.join(SPRINTS_DIR, name))
        except (OSError, UnicodeDecodeError):
            continue
        # One plain search first: most files name no live project at all.
        if f"[#P-{project_id}]" not in text:
            continue
        window = sprint_window_from_heading(text.partition("\n")[0])
        for row in sprint_rows(sprint_page_tables(text)):
            if row["project_ref"] == project_id:
                found.append({"sprint": number, "start": window["start"] if window else "",
                              **{key: row[key] for key in (
                                  "block", "row", "task", "purpose", "remarks", "pic", "date",
                                  "time", "status", "state")}})
    return came_up(found)


def live_side(project):
    """What a project's page shows beside its plan: amendment 24, derived on read.

    The log and what came up are there for a project that is or was live. An
    enhancement and what it enhances name each other whether or not either is.
    """
    others = {one["id"]: one for one in db.list_projects()}
    known = lambda one: {"id": one["id"], "name": one["name"], "live": is_live(one)}
    used = bool(project.get("live_on"))
    return {
        "log": db.list_live_notes(project["id"]) if used else [],
        "came_up": project_came_up(project["id"]) if used else came_up([]),
        "enhances": known(others[project["enhances"]]) if project.get("enhances") in others else None,
        "enhanced_by": [known(one) for one in others.values() if one.get("enhances") == project["id"]],
    }


@app.delete("/api/projects/{project_id}", status_code=204)
def remove_project(project_id: int):
    require_project(project_id)
    db.delete_project(project_id)
    announce_roadmap()


# --- phases -----------------------------------------------------------------


@app.post("/api/projects/{project_id}/phases", status_code=201)
def add_phase(request: Request, project_id: int, body: PhaseIn):
    project = require_project(project_id)
    author = signed_in_name(request)
    phase = db.create_phase(
        author=author,
        project_id=project_id,
        name=body.name,
        start_date=clean_date(body.start_date),
        duration_weeks=body.duration_weeks,
        effort_points=body.effort_points,
        description=body.description,
        status=body.status,
        challenge=clean_challenge(body.challenge),
    )
    # A phase dated at birth on a committed project is a promise made now; one
    # created already done was finished today, as far as anybody has said.
    first = baseline_fill("phase", project["stage"], {}, phase) if phase else {}
    # One created already done was finished today, as far as anybody has said.
    if phase:
        actual = actual_on_close(False, phase["status"] == "done", "", date.today())
        if actual:
            first["delivered_on"] = actual
    if phase and first:
        phase = db.update_phase(phase["id"], first, author=author)
    announce_roadmap()
    return with_end_date(phase)


@app.put("/api/phases/{phase_id}")
def edit_phase(request: Request, phase_id: int, body: PhasePatch):
    phase = require_phase(phase_id)
    fields = body.model_dump(exclude_unset=True)
    require_unchanged(phase, fields.pop("expect", None), "phase")
    reason = clean_reason(fields.pop("reason", None))
    cause = clean_cause(fields.pop("cause", None))
    if "start_date" in fields:
        fields["start_date"] = clean_date(fields["start_date"])
    if "challenge" in fields:
        fields["challenge"] = clean_challenge(fields["challenge"])
    if "delivered_on" in fields:
        fields["delivered_on"] = clean_date(fields["delivered_on"])
    stage = require_project(phase["project_id"])["stage"]
    require_reason(reason_needed_for("phase", stage, phase, fields, date.today()), reason)
    if moves_a_date("phase", phase, fields):
        fields.update(baseline_fill("phase", stage, phase, {**phase, **fields}))
    # Closing writes the day it closed; reopening clears it. An explicit
    # `delivered_on` in the same write wins -- that is a correction.
    if "status" in fields and "delivered_on" not in fields:
        actual = actual_on_close(phase["status"] == "done", fields["status"] == "done",
                                 phase.get("delivered_on"), date.today())
        if actual is not None:
            fields["delivered_on"] = actual
    updated = with_end_date(
        db.update_phase(phase_id, fields, author=signed_in_name(request),
                        reason=reason, cause=cause))
    announce_roadmap()
    return updated


@app.delete("/api/phases/{phase_id}", status_code=204)
def remove_phase(phase_id: int):
    require_phase(phase_id)
    db.delete_phase(phase_id)
    announce_roadmap()


# --- deliverables -----------------------------------------------------------


def require_deliverable(deliverable_id):
    deliverable = db.get_deliverable(deliverable_id)
    if not deliverable:
        raise HTTPException(status_code=404, detail="Deliverable not found")
    return deliverable


@app.get("/api/deliverables")
def list_all_deliverables():
    """Every deliverable in the roadmap, flat, for the sprint picker.

    Flat and whole rather than one project's plan, because a fortnight is planned
    across projects and the file being edited belongs to none of them. Ordered by
    id so the picker's list does not reshuffle under the cursor when a name is
    edited somewhere else.

    The phase name rides along because the picker groups by project and a project
    with thirty deliverables needs a second heading to be readable. It is the
    phase's name and nothing else about it -- no dates, no stage.
    """
    names = {project["id"]: project["name"] for project in db.list_projects()}
    phases = {
        phase["id"]: phase["name"]
        for rows in db.phases_by_project().values()
        for phase in rows
    }
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "done": bool(row["done"]),
            "phase_id": row["phase_id"],
            "phase_name": phases.get(row["phase_id"], ""),
            "project_id": row["project_id"],
            "project_name": names.get(row["project_id"], ""),
        }
        for row in sorted(deliverable_index().values(), key=lambda one: one["id"])
    ]


@app.post("/api/phases/{phase_id}/deliverables", status_code=201)
def add_deliverable(request: Request, phase_id: int, body: DeliverableIn):
    require_phase(phase_id)
    deliverable = db.create_deliverable(
        author=signed_in_name(request),
        phase_id=phase_id,
        name=body.name,
        description=body.description,
        done=body.done,
    )
    announce_roadmap()
    return deliverable


@app.put("/api/deliverables/{deliverable_id}")
def edit_deliverable(request: Request, deliverable_id: int, body: DeliverablePatch):
    deliverable = require_deliverable(deliverable_id)
    fields = body.model_dump(exclude_unset=True)
    require_unchanged(deliverable, fields.pop("expect", None), "deliverable")
    updated = db.update_deliverable(deliverable_id, fields,
                                    author=signed_in_name(request))
    # A tick also rewrites the sprint files that name it -- that is a second
    # write, through `/api/sprints/marks`, and it announces itself.
    announce_roadmap()
    return updated


@app.delete("/api/deliverables/{deliverable_id}", status_code=204)
def remove_deliverable(deliverable_id: int):
    require_deliverable(deliverable_id)
    db.delete_deliverable(deliverable_id)
    announce_roadmap()


# --- milestones -------------------------------------------------------------


def require_milestone(milestone_id):
    milestone = db.get_milestone(milestone_id)
    if not milestone:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return milestone


@app.get("/api/milestones")
def list_all_milestones():
    """Every checkpoint in the roadmap, flat and by id, for the sprint picker.

    `done` is `achieved` under the name the picker already reads off a deliverable.
    """
    names = {project["id"]: project["name"] for project in db.list_projects()}
    rows = [row for rows in db.milestones_by_project().values() for row in rows]
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "done": bool(row["achieved"]),
            "target_date": row["target_date"],
            "project_id": row["project_id"],
            "project_name": names.get(row["project_id"], ""),
        }
        for row in sorted(rows, key=lambda one: one["id"])
    ]


@app.get("/api/projects/{project_id}/milestones")
def read_milestones(project_id: int):
    require_project(project_id)
    return db.list_milestones(project_id)


@app.post("/api/projects/{project_id}/milestones", status_code=201)
def add_milestone(request: Request, project_id: int, body: MilestoneIn):
    project = require_project(project_id)
    author = signed_in_name(request)
    milestone = db.create_milestone(
        author=author,
        project_id=project_id,
        name=body.name,
        description=body.description,
        target_date=clean_date(body.target_date),
        achieved=body.achieved,
    )
    first = baseline_fill("milestone", project["stage"], {}, milestone) if milestone else {}
    if milestone:
        actual = actual_on_close(False, bool(milestone["achieved"]), "", date.today())
        if actual:
            first["achieved_on"] = actual
    if milestone and first:
        milestone = db.update_milestone(milestone["id"], first, author=author)
    announce_roadmap()
    return with_variance(milestone)


@app.put("/api/milestones/{milestone_id}")
def edit_milestone(request: Request, milestone_id: int, body: MilestonePatch):
    """Rename, re-date, tick or reorder one checkpoint.

    Ticking here is what can finish a project, so this is the one deliverable-
    shaped write in the app that a derived status reads. It still only stores
    what it was told: the ladder does the reading, on the next GET.
    """
    milestone = require_milestone(milestone_id)
    fields = body.model_dump(exclude_unset=True)
    require_unchanged(milestone, fields.pop("expect", None), "checkpoint")
    reason = clean_reason(fields.pop("reason", None))
    cause = clean_cause(fields.pop("cause", None))
    if "target_date" in fields:
        fields["target_date"] = clean_date(fields["target_date"])
    if "achieved_on" in fields:
        fields["achieved_on"] = clean_date(fields["achieved_on"])
    stage = require_project(milestone["project_id"])["stage"]
    require_reason(reason_needed_for("milestone", stage, milestone, fields, date.today()), reason)
    if moves_a_date("milestone", milestone, fields):
        fields.update(baseline_fill("milestone", stage, milestone,
                                    {**milestone, **fields}))
    if "achieved" in fields and "achieved_on" not in fields:
        actual = actual_on_close(bool(milestone["achieved"]), bool(fields["achieved"]),
                                 milestone.get("achieved_on"), date.today())
        if actual is not None:
            fields["achieved_on"] = actual
    updated = db.update_milestone(milestone_id, fields,
                                  author=signed_in_name(request), reason=reason, cause=cause)
    announce_roadmap()
    return with_variance(updated)


@app.delete("/api/milestones/{milestone_id}", status_code=204)
def remove_milestone(milestone_id: int):
    require_milestone(milestone_id)
    db.delete_milestone(milestone_id)
    announce_roadmap()


# --- quarter goals ----------------------------------------------------------
#
# The only write the roadmap mode has. It writes a sentence about a period and
# nothing else: no date moves, no project changes quarter, and `achieved` is a
# tick somebody presses rather than something the work below derives.


def require_period(period):
    """Refuse a malformed period before it reaches the table.

    A write-time refusal for malformed data, which is the only kind there is:
    nobody types a period, the column header supplies it, so a bad one is a bug
    or a hand-rolled request rather than a scheduling opinion.
    """
    if not is_quarter_period(period):
        raise HTTPException(
            status_code=422,
            detail=f"'{period}' is not a quarter. Use YYYY-Qn, as in 2026-Q3.",
        )
    return period


@app.get("/api/quarter-goals")
def read_quarter_goals():
    """Every written quarter goal, keyed by period.

    Rides on `/api/graph` as well, since the roadmap draws both together. This
    route exists for the write path's read-back and for anything that wants the
    goals without the whole map.
    """
    return db.quarter_goals_by_period()


@app.put("/api/quarter-goals/{period}")
def write_quarter_goal(request: Request, period: str, body: QuarterGoalPatch):
    """Write, tick or clear one quarter's goal. Creates the row on first write.

    Keyed by period rather than by id, so a column with no goal yet is not a
    different route from one that has: the header always knows its own period.
    """
    require_period(period)
    fields = body.model_dump(exclude_unset=True)
    expected = fields.pop("expect", None)
    # An absent row expects nothing: there is no stored text for a concurrent
    # edit to have overtaken, and the `INSERT OR IGNORE` below settles the race
    # to create it.
    existing = db.get_quarter_goal(period)
    if existing is not None:
        require_unchanged(existing, expected, "quarter goal")
    written = db.set_quarter_goal(period, fields, author=signed_in_name(request))
    announce_roadmap()
    return written


@app.delete("/api/quarter-goals/{period}", status_code=204)
def remove_quarter_goal(period: str):
    """Clear a quarter back to having no goal written on it."""
    require_period(period)
    db.delete_quarter_goal(period)
    announce_roadmap()


# --- wins --------------------------------------------------------------------
#
# PROMPT.md amendment 22. Kept, listed and read by nothing else: no rule, chart
# or review figure asks for an entry.


def require_win(win_id):
    entry = db.get_win(win_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Win not found")
    return entry


def win_images_from(images, held=0):
    """The uploads as `(name, type, bytes)`, or a 422 saying which one is not."""
    if held + len(images) > WIN_IMAGES_MAX:
        raise HTTPException(status_code=422, detail=f"An entry holds {WIN_IMAGES_MAX} "
                            "images at most. Nothing was saved.")
    ready = []
    for image in images:
        name = image.name.strip()[:120] or "image"
        try:
            data = base64.b64decode(image.data, validate=True)
        except (binascii.Error, ValueError):
            data = b""
        kind = image_type(data)
        if kind is None:
            raise HTTPException(status_code=422, detail=f"{name} is not a PNG, JPEG, GIF or "
                                "WebP image. Nothing was saved.")
        if len(data) > WIN_IMAGE_BYTES:
            raise HTTPException(status_code=422, detail=f"{name} is over "
                                f"{WIN_IMAGE_BYTES // (1024 * 1024)} MB. Nothing was saved.")
        ready.append((name, kind, data))
    return ready


def checked_win(entry):
    """The entry's own fields, trimmed, or a 422."""
    fields = {key: value.strip() if isinstance(value, str) else value
              for key, value in entry.items() if key in db.WIN_COLUMNS}
    problem = win_problem(fields)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if fields["project_id"] is not None:
        require_project(fields["project_id"])
    return fields


@app.get("/api/wins")
def read_wins():
    return db.list_wins()


@app.post("/api/wins", status_code=201)
def add_win(body: WinIn):
    entry = body.model_dump()
    entry["won_on"] = entry["won_on"] or date.today().isoformat()
    made = db.create_win(checked_win(entry), win_images_from(body.images))
    announce_roadmap()
    return made


@app.put("/api/wins/{win_id}")
def edit_win(win_id: int, body: WinPatch):
    existing = require_win(win_id)
    require_unchanged(existing, body.expect, "win")
    fields = body.model_dump(exclude_unset=True)
    # A field sent as null is not a change; for the project it is the answer
    # "about no project in particular".
    fields = {key: value for key, value in fields.items()
              if value is not None or key == "project_id"}
    dropped = [image for image in existing["images"] if image["id"] in body.drop_images]
    images = win_images_from(body.images, len(existing["images"]) - len(dropped))
    saved = db.update_win(win_id, checked_win({**existing, **fields}),
                               images, [image["id"] for image in dropped])
    announce_roadmap()
    return saved


@app.delete("/api/wins/{win_id}", status_code=204)
def remove_win(win_id: int):
    require_win(win_id)
    db.delete_win(win_id)
    announce_roadmap()


@app.get("/api/wins/images/{image_id}")
def read_win_image(image_id: int):
    """One picture, as the type its bytes say it is and nothing a browser may guess."""
    image = db.get_win_image(image_id)
    if image is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return Response(image["data"], media_type=image["type"], headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'",
        # An id is never reused (AUTOINCREMENT) and a picture is never edited --
        # except by an import, which a day's cache outlives at worst.
        "Cache-Control": "private, max-age=86400"})


# --- a sprint file's older selves --------------------------------------------
#
# See PROMPT.md amendment 9. One file at a time, always: a listing across files
# is the activity feed Non-goals refuses.


def grouped_saves(rows):
    """Fold a file's saves into the versions they produced. Newest first.

    **The log records saves; what somebody wants to read is versions.** Saves
    inside one coalescing window share a copy, so listing them raw showed five
    entries that all compared identically -- which reads as the feature being
    broken rather than as five saves against one version.

    One entry per snapshot, carrying how many saves went into it, who made them
    and when the last one landed. Saves whose copy the cap has dropped fold into
    one entry that offers no document, because there is no longer one to offer.
    """
    versions = {}
    for row in rows:
        key = row["snapshot"] or ""
        found = versions.get(key)
        if found is None:
            found = {"snapshot": key, "at": row["at"], "first_at": row["at"],
                     "summary": row["summary"], "authors": [], "saves": 0}
            versions[key] = found
        # Rows arrive newest first, so the first one seen is the latest save and
        # the last one seen is where the version began.
        found["first_at"] = row["at"]
        found["saves"] += 1
        who = row["author"] or ""
        if who not in found["authors"]:
            found["authors"].append(who)
    return list(versions.values())


# What an older copy says, in words (amendment 25). A copy is parsed when somebody
# opens it and for nothing else.


def history_tables(text):
    """Every table of a file as rows `match_rows` can tell apart. Empty rows and the Total stay out."""
    tables = []
    for one in sprint_page_tables(text):
        positions = task_positions(one["head"])
        task = positions["pic"] >= 0
        width = len(one["head"])
        rows = []
        for at, row in enumerate(one["rows"]):
            cells = [cell.strip() for cell in [*row, *[""] * (width - len(row))][:width]]
            if at == one["total"] or (blank_row(row, positions) if task else not any(cells)):
                continue
            name = one["labels"][at] if task else next((cell for cell in cells if cell), "")
            who = (cells[positions["pic"]], cells[positions["sp"]] if positions["sp"] >= 0 else "") if task else None
            rows.append({"at": at, "cells": cells, "name": without_refs(name),
                         "refs": [*one["refs"][at], *filter(None, [one["project_refs"].get(at)])] if task else [],
                         "who": who if who and any(who) else None})
        tables.append({"block": one["block"], "section": one["section"], "head": one["head"],
                       "head_raw": one["head_raw"], "task": task, "rows": rows})
    return tables


def same_table(wanted, tables):
    """The table of `tables` that is `wanted`: its heading and its columns, or its columns alone."""
    alike = [one for one in tables if one["head"] == wanted["head"]]
    under = [one for one in alike if one["section"] == wanted["section"]]
    found = under or alike
    return found[0] if len(found) == 1 else None


def rest_of_file(text):
    """What a file says outside its tables and its answers: enough to say that it changed."""
    blocks = split_blocks(text)
    answered = {at for group in label_groups(blocks) for item in group["items"] if item["kind"] == "label"
                for at in range(item["block"], item["last"] + 1)}
    return [block["raw"] for at, block in enumerate(blocks)
            if block["type"] != "table" and at not in answered]


def changes_between(was, after):
    """What a file's saves changed, as tasks, table rows and answers rather than lines."""
    old, new = history_tables(was), history_tables(after)
    found = []
    for index, table in enumerate(old):
        other = same_table(table, new)
        for change in table_changes(table, other or {"rows": []}):
            found.append({**change, "table": index if change["row"] is not None else None,
                          "section": table["section"], "task": table["task"],
                          "cells": [{"c": c, "column": table["head_raw"][c], "was": a, "now": b}
                                    for c, a, b in change["cells"]]})
    for table in new:
        if same_table(table, old) is None:
            found += [{**change, "table": None, "section": table["section"], "task": table["task"],
                       "cells": [{"c": c, "column": table["head_raw"][c], "was": a, "now": b}
                                 for c, a, b in change["cells"]]}
                      for change in table_changes({"rows": []}, table)]

    def answers(text):
        return {(group["heading"], item["label"], item["nth"]): item["value"]
                for group in label_groups(split_blocks(text)) for item in group["items"]
                if item["kind"] == "label"}

    before, now = answers(was), answers(after)
    said = [{"label": key[1], "was": before.get(key, ""), "now": now.get(key, "")}
            for key in [*before, *[key for key in now if key not in before]]
            if before.get(key, "") != now.get(key, "")]
    return {"rows": found, "answers": said, "other": rest_of_file(was) != rest_of_file(after)}


def change_counts(words):
    """How many tasks came, went and changed, for one line in a list."""
    tasks = [one for one in words["rows"] if one["task"]]
    return {**{kind: sum(1 for one in tasks if one["kind"] == kind) for kind in ("added", "removed", "changed")},
            "other": len(words["answers"]) + sum(1 for one in words["rows"] if not one["task"]) + bool(words["other"])}


@app.get("/api/sprints/{number}/history")
def read_sprint_history(number: int, words: bool = False):
    """This file's earlier versions, newest first, with who made each and when.

    `words` adds how many tasks each one's saves added, removed and changed.
    """
    path = found_sprint(number)
    rows = db.list_sprint_edits(os.path.basename(path))
    versions = grouped_saves(rows)
    if words:
        kept = snapshots_of(os.path.dirname(path), path)
        texts = {name: read_sprint_file(found_snapshot(path, name)) for name in kept}
        after = dict(zip(kept, [*(texts[name] for name in kept[1:]), read_sprint_file(path)]))
        for one in versions:
            name = one["snapshot"]
            one["counts"] = change_counts(changes_between(texts[name], after[name])) if name in texts else None
    return {"number": number, "file": os.path.basename(path), "versions": versions}


def way_back(change, was_tables, now_tables):
    """What putting one task back would do now, or why it is not offered."""
    if not change["task"] or change["table"] is None:
        return None
    table = was_tables[change["table"]]
    now = same_table(table, now_tables)
    if now is None:
        return {"can": False, "why": "Its table is not in the file any more."}
    place, how = put_back(table, now, change["row"])
    if how == "unsure":
        return {"can": False, "why": "It cannot be told for certain which task this is now."}
    columns = [cell["c"] for cell in change["cells"]]
    if place is None:
        return {"can": True, "columns": [], "now": None}
    cells = now["rows"][place]["cells"]
    if all(cells[cell["c"]] == cell["was"] for cell in change["cells"]):
        return {"can": False, "why": "It reads like that now." if change["kind"] == "changed"
                else "It is in the sprint now."}
    return {"can": True, "columns": columns, "now": cells}


def next_snapshot(path, name):
    """The copy taken after `name`, or '' when `name` is the newest.

    Name order is age order -- see `snapshot_name` -- and the cap only ever drops
    the oldest, so a kept copy's successor is always kept too.
    """
    names = snapshots_of(os.path.dirname(path), path)
    if name not in names:
        return ""
    at = names.index(name)
    return names[at + 1] if at + 1 < len(names) else ""


def found_snapshot(path, name):
    """The snapshot file `name` belongs to `path`, or a 404.

    The name is checked against the listing rather than joined onto the directory:
    a caller-supplied path is how `../../etc` gets read, and a name that is not
    one of this file's own copies is not this file's history either.
    """
    if name not in snapshots_of(os.path.dirname(path), path):
        raise HTTPException(status_code=404, detail="No such copy of that file.")
    return os.path.join(history_dir(os.path.dirname(path)), name)


@app.get("/api/sprints/{number}/history/{name}")
def read_sprint_snapshot(number: int, name: str):
    """One older copy of a sprint file, and how it differs from the file now.

    The comparison rides along rather than living behind a route of its own: the
    only reason to ask for an old copy is to see what it would change, and two
    calls to answer one question is two chances for them to disagree about which
    version of the file "now" was.
    """
    path = found_sprint(number)
    was = read_sprint_file(found_snapshot(path, name))
    now = read_sprint_file(path)
    rows = diff_lines(was, now)
    # **What this version's own saves changed** (added 2026-12-11). A copy is
    # the file as it stood *before* the saves listed under it, so their work is
    # the difference between it and the next copy -- or the file now, for the
    # newest. Comparing every copy against now made the newest edits show up in
    # every entry, and put none of a person's own work under their name.
    # `diff` keeps its meaning: what putting this copy back would change.
    after_name = next_snapshot(path, name)
    after = read_sprint_file(found_snapshot(path, after_name)) if after_name else now
    change = diff_lines(was, after)
    return {"number": number, "name": name, "text": was,
            "diff": rows, "tally": diff_tally(rows),
            "change": change, "change_tally": diff_tally(change),
            "words": history_words(was, after, now), "mtime": os.path.getmtime(path),
            "next": after_name}


def history_words(was, after, now):
    """`changes_between` with, on each task, whether it can be put back into the file now."""
    words = changes_between(was, after)
    was_tables, now_tables = history_tables(was), history_tables(now)
    for change in words["rows"]:
        change["back"] = way_back(change, was_tables, now_tables)
    return words


@app.post("/api/sprints/{number}/history/{name}/row")
def restore_sprint_row(request: Request, number: int, name: str, body: RowRestore):
    """Put one task back as an older copy has it. A save like any other (amendment 25).

    Found by its words and its links, and refused if its row no longer reads as
    the page said it did. The file is copied aside first, so this can be undone
    from the same list.
    """
    path = found_sprint(number)
    was_tables = history_tables(read_sprint_file(found_snapshot(path, name)))
    text = read_sprint_file(path)
    if not 0 <= body.table < len(was_tables):
        raise HTTPException(status_code=404, detail="No such task in that copy.")
    table = was_tables[body.table]
    row = next((one for one in table["rows"] if one["at"] == body.row), None)
    now = same_table(table, history_tables(text))
    if row is None or now is None or not table["task"]:
        raise HTTPException(status_code=404, detail="No such task in that copy.")
    place, how = put_back(table, now, body.row)
    reads = now["rows"][place]["cells"] if place is not None else None
    if how == "unsure" or reads != body.expect:
        raise splice_conflict(path, text, "That task changed since this was read. Nothing was put back.")
    blocks = split_blocks(text)
    grid = blocks[now["block"]]["table"]
    rows = [list(one) for one in grid["rows"]]
    width = len(grid["head"])
    if place is not None:
        target = [*rows[now["rows"][place]["at"]], *[""] * width][:width]
        for column in body.columns:
            if 0 <= column < width:
                target[column] = row["cells"][column]
        rows[now["rows"][place]["at"]] = target
    else:
        positions = task_positions(now["head"])
        spot = next_row(rows, positions)
        rows[spot["row"]:spot["row"] + spot["blank"]] = [row["cells"]]
    written, _ = splice_blocks(text, now["block"], [blocks[now["block"]]["raw"]], [
        {"raw": serialise_table({**grid, "rows": rows}), "gap": blocks[now["block"]]["gap"]}])
    author = signed_in_name(request)
    snapshot = snapshot_sprint_file(path, author, force=True)
    if read_sprint_file(path) != text:
        raise splice_conflict(path, read_sprint_file(path), "That file changed just now. Nothing was put back.")
    write_sprint_file(path, written)
    db.log_sprint_edit(os.path.basename(path), author, f"put back “{row['name']}”", snapshot)
    mtime = os.path.getmtime(path)
    announce_sprint(number, mtime)
    return {"mtime": mtime}


@app.post("/api/sprints/{number}/restore")
def restore_sprint(request: Request, number: int, body: SprintRestore):
    """Put an older copy back, as a save like any other.

    **A restore is a write and logs itself**, which is the whole reason it goes
    through the same door: one that left no trace would be a hole in the only
    thing this exists to be. The copy it replaces is snapshotted first, so a
    restore is itself undoable.
    """
    path = found_sprint(number)
    text = read_sprint_file(found_snapshot(path, body.name))
    if body.mtime is not None and body.mtime != os.path.getmtime(path):
        raise splice_conflict(path, read_sprint_file(path),
                              "The file changed since this was read. Nothing was put back.")
    author = signed_in_name(request)
    snapshot = snapshot_sprint_file(path, author, force=True)
    write_sprint_file(path, text)
    db.log_sprint_edit(os.path.basename(path), author,
                       f"restored the copy from {body.name}", snapshot)
    mtime = os.path.getmtime(path)
    announce_sprint(number, mtime)
    return {"mtime": mtime, "text": text}


# --- who changed what -------------------------------------------------------
#
# Two reads over `item_version`. **Ungated and identical for everybody**, for the
# reason the who-has-what dashboard is: a viewer who sees more of the history
# than another viewer is a permission, and a permission is what amendment 4
# refused. See PROMPT.md amendment 8 for why this table names a person at all.


@app.get("/api/blame/{entity}")
def read_blame(entity: str, ids: str = ""):
    """Who last touched each field of these rows. `ids` is comma-separated.

    One call for a whole plan rather than one per box: the project view draws a
    project, its phases and its deliverables, and wants every tip at once.
    """
    if entity not in db.VERSIONED:
        raise HTTPException(status_code=404, detail="Nothing is versioned there.")
    wanted = []
    for part in ids.split(","):
        part = part.strip()
        if part:
            try:
                wanted.append(int(part))
            except ValueError:
                raise HTTPException(status_code=400, detail="Ids must be whole numbers.")
    return {"entity": entity, "blame": db.blame(entity, wanted)}


@app.get("/api/versions/{entity}/{entity_id}")
def read_versions(entity: str, entity_id: int, field: str = ""):
    """One row's history, newest first. `field` narrows it to a single column."""
    if entity not in db.VERSIONED:
        raise HTTPException(status_code=404, detail="Nothing is versioned there.")
    return {
        "entity": entity,
        "entity_id": entity_id,
        "field": field,
        "rows": db.list_versions(entity, entity_id, field),
        # How far back these rows can be trusted to reach. The prune drops
        # everything older bar the newest row per field, so for a row made
        # before the window the oldest change shown may not be the first one --
        # and the panel must not name a starting value it cannot vouch for.
        # 0 means nothing is ever pruned.
        "keep_days": db.version_keep_days(),
    }


# --- dependencies -----------------------------------------------------------


@app.post("/api/dependencies", status_code=201)
def add_dependency(body: DependencyIn):
    """Link two projects finish-to-start.

    V3 is enforced here: a cycle is rejected rather than warned about. A project
    depending on itself is a cycle of length one, so it is rejected by the same
    check rather than needing its own guard.
    """
    require_project(body.predecessor_project_id)
    require_project(body.successor_project_id)

    proposed = db.list_all_dependencies() + [
        {
            "predecessor_project_id": body.predecessor_project_id,
            "successor_project_id": body.successor_project_id,
        }
    ]
    cycle = find_dependency_cycle(proposed)
    if cycle:
        names = {project["id"]: project["name"] for project in db.list_projects()}
        readable = " -> ".join(names.get(project_id, f"#{project_id}")
                               for project_id in cycle)
        raise HTTPException(
            status_code=409,
            detail=f"That dependency would create a cycle: {readable}",
        )

    dependency = db.create_dependency(body.predecessor_project_id,
                                      body.successor_project_id)
    announce_roadmap()
    return dependency


@app.delete("/api/dependencies/{dependency_id}", status_code=204)
def remove_dependency(dependency_id: int):
    db.delete_dependency(dependency_id)
    announce_roadmap()


# --- issues ------------------------------------------------------------------

# A reader, not a tracker: every route below asks the hosts at request time and
# returns what they said. Nothing is stored, nothing is written back, and every
# issue carries its host's own URL because that is where it is answered. The
# client and all its pure parts are `app.issues`; what is here is assembly, HTTP
# and the one write -- the configuration, and its change log.
#
# PROMPT.md amendment 7 carries the argument and the lines this must not cross.

ISSUES_OFF = ("The Issues feature is off on this deployment. "
              "Set MASTERMIND_ISSUES to switch it on.")


def issues_on_or_404():
    """404 every Issues route while the feature is off. `/api/issues/config` excepted.

    Off means absent rather than empty: a deployment that never configured this
    should answer as though the feature were not built, not as though every
    repository were quiet.
    """
    if not issues.is_enabled():
        raise HTTPException(status_code=404, detail=ISSUES_OFF)


def stored_repos():
    """The configured repositories, tokens included. Never handed to the frontend as-is."""
    return issues.repos_from_json(db.get_settings().get("issues_repos", ""))


@app.get("/api/issues/config")
def read_issues_config():
    """Whether the feature is on, and what it is pointed at. The one route that answers when off.

    The shell asks this before drawing, so it has to answer either way -- a 404
    here would be indistinguishable from a deployment running an older build.
    """
    if not issues.is_enabled():
        return {"enabled": False, "repos": []}
    return {"enabled": True, "repos": [issues.without_token(repo) for repo in stored_repos()]}


@app.get("/api/issues")
def read_issues(state: str = "open", limit: int = issues.DEFAULT_LIMIT):
    """Issues across every configured repository, read live and stored nowhere.

    Answers with the per-repository counts and the failures beside the issues,
    so one request serves both readouts: the Issues tab's list and the Sprint
    tab's panel. A count is derived from the one page each repository was asked
    for, so a repository with more open issues than `limit` reports the page.
    """
    issues_on_or_404()
    return issues.fetch_all(stored_repos(), state=state, limit=limit)


@app.get("/api/issues/totals")
def read_issue_totals():
    """How many issues exist per state, which is not how many were fetched.

    Its own route because it is a different cost: one small request per
    repository per state, asked when the tab opens rather than on every filter
    change. `partial` is true when a host would not give a count -- "none closed"
    and "nobody would say" must not read the same.
    """
    issues_on_or_404()
    return issues.fetch_totals(stored_repos())


@app.post("/api/issues/test")
def test_issue_repo(body: IssueRepoIn):
    """Try one repository's URL and token before it is saved. Stores nothing.

    The token in the body is the one just typed on the page; an absent one falls
    back to what is already stored for that repository, which is what makes the
    button work without retyping a secret -- on the host it was stored for and no
    other (`issues.carry_token`). Neither is written anywhere -- not to the
    settings row, and not to the change log.
    """
    issues_on_or_404()
    repo = body.model_dump()
    try:
        return issues.test_repo(issues.carry_token(repo, stored_repos()))
    except issues.IssuesError as error:
        # 200 with `ok: false`, not a 4xx: the request was fine and the answer is
        # what the page is asking for. A failed test is a result, not an error.
        return {"ok": False, "message": str(error), "repo_ref": issues.repo_ref(repo)}


@app.put("/api/issues/repos")
def write_issue_repos(body: IssueReposIn):
    """Replace the configured repositories, and log what moved. The only write here."""
    issues_on_or_404()
    before = stored_repos()
    incoming = []
    for entry in body.repos:
        # An absent token means the page sent the mask back rather than a new
        # secret, and the stored one is carried forward -- unless the address
        # changed, which refuses the save rather than quietly dropping the token.
        try:
            incoming.append(issues.carry_token(entry.model_dump(), before))
        except issues.IssuesError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    refs = [issues.repo_ref(repo) for repo in incoming]
    if len(set(refs)) != len(refs):
        # The change log is keyed by `repo_ref` and so is the token carry-forward,
        # so a duplicate would make both ambiguous.
        raise HTTPException(status_code=400, detail="That repository is listed twice.")

    # Written before the save rather than after: `audit_diff` is where a token
    # becomes the word 'changed', and it needs both lists to say so.
    db.log_issue_changes(issues.audit_diff(before, incoming))
    db.update_settings({"issues_repos": issues.repos_to_json(incoming)})
    return read_issues_config()


@app.get("/api/issues/changes")
def read_issue_changes(limit: int = db.CHANGE_LOG_LIMIT):
    """The configuration change log: when, which repository, which field, both values.

    Never who -- see the `issues_audit` table's comment for why that column does
    not exist.
    """
    issues_on_or_404()
    return {"changes": db.list_issue_changes(limit)}


# --- export / import --------------------------------------------------------


@app.get("/api/export")
def export_dataset():
    return db.export_all()


@app.post("/api/import")
def import_dataset(payload: dict):
    db.import_all(payload)
    # The whole dataset was replaced under everyone. This is the one announcement
    # nobody's page can sensibly ignore.
    announce_roadmap()
    return {"ok": True, "projects": len(payload.get("projects", []))}


# --- frontend ---------------------------------------------------------------


# Two views over one set of data (amendment 25). Both are gated alike: the
# middleware decides for every path it does not exempt, and neither is exempt.


@app.get("/")
def index():
    """The view the team uses."""
    return FileResponse(os.path.join(STATIC_DIR, "calm", "index.html"))


@app.get("/classic")
def classic_index():
    """The view from before it, whole, for as long as somebody wants to fall back on it."""
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/calm")
def calm_index():
    """Where the new view was until it became the front page. A bookmark still opens it."""
    return RedirectResponse("/", status_code=307)


GUIDE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "docs", "guide.md")


@app.get("/guide")
def read_guide():
    """`docs/guide.md`, drawn by the app's own renderer. One text, in the repo and here."""
    if not os.path.isfile(GUIDE):
        raise HTTPException(status_code=404, detail="The guide is not installed.")
    with open(GUIDE, encoding="utf-8") as handle:
        blocks = document_blocks(handle.read())
    with open(os.path.join(STATIC_DIR, "calm", "guide.html"), encoding="utf-8") as handle:
        page = handle.read()
    body = "\n".join(anchored(block) for block in blocks)
    return Response(page.replace("<!-- guide -->", body), media_type="text/html")


def anchored(block):
    """A block's html, a heading with the id its links in the file expect of it."""
    if block["type"] != "heading":
        return block["html"]
    words = block["raw"].lstrip("#").strip().lower()
    anchor = re.sub(r"[^\w\- ]", "", words).replace(" ", "-")
    return re.sub(r"^<h(\d)", rf'<h\1 id="{anchor}"', block["html"], count=1)


@app.get("/guide/{name}")
def read_guide_picture(name: str):
    """One of the guide's own pictures, by a name from the folder and never a path."""
    folder = os.path.join(os.path.dirname(GUIDE), "guide")
    if not name.endswith(".png") or not os.path.isdir(folder) or name not in os.listdir(folder):
        raise HTTPException(status_code=404, detail="No such picture.")
    return FileResponse(os.path.join(folder, name))


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
