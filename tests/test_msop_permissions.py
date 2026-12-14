"""Server-side edit rights by role (decision 011) and /ws behind our sign-in."""

import re

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import db, msop_permissions, msop_store
from app.main import app
from msop_helpers import make_person, sign_in


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    """Two projects. `ann` is assigned to `mine`, `bob` to neither, `kx` manages."""
    kx = make_person("kx", is_manager=True)
    ann = make_person("ann")
    bob = make_person("bob")
    mine = db.create_project("Mine", "2026-01-05")
    other = db.create_project("Other", "2026-01-05")
    with db.connect() as connection:
        for project, person in ((mine, ann), (other, bob)):
            connection.execute(
                "INSERT INTO project_assignment (project_id, person_id, role)"
                " VALUES (?, ?, 'lead')", (project["id"], person["id"]))
    phase = db.create_phase(mine["id"], "Build", "2026-01-05", 2, 0)
    deliverable = db.create_deliverable(phase["id"], "Task one")
    milestone = db.create_milestone(mine["id"], "Go live")
    dependency = db.create_dependency(other["id"], mine["id"])
    third = db.create_project("Third", "2026-01-05")
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO project_assignment (project_id, person_id, role)"
            " VALUES (?, ?, 'lead')", (third["id"], bob["id"]))
    return {"third": third["id"], "mine": mine["id"], "other": other["id"], "phase": phase["id"],
            "deliverable": deliverable["id"], "milestone": milestone["id"],
            "dependency": dependency["id"]}


# --- pure predicates ------------------------------------------------------

def test_predicates():
    manager = {"id": 1, "is_manager": 1, "is_admin": 0}
    member = {"id": 2, "is_manager": 0, "is_admin": 0}
    admin = {"id": 3, "is_manager": 0, "is_admin": 1}
    assert msop_permissions.can_edit_project(manager, set())
    assert msop_permissions.can_edit_project(member, {2, 9})
    assert not msop_permissions.can_edit_project(member, {9})
    assert msop_permissions.can_write_expectations(manager)
    assert not msop_permissions.can_write_expectations(member)


# --- every write route ----------------------------------------------------

ROUTES = {
    # QH's project edit and phase add, edit, layout and shift are hidden (T-061,
    # decision 016): test_msop_project_page.py checks they answer 404.
    # Decision 026: QH's milestone writes and phase delete are hidden (404); ours take over.
    "delete phase": lambda w: ("DELETE", f"/api/msop/phases/{w['phase']}", None),
    "post task": lambda w: ("POST", f"/api/phases/{w['phase']}/deliverables",
                            {"name": "New task"}),
    "put task": lambda w: ("PUT", f"/api/deliverables/{w['deliverable']}", {"done": True}),
    "delete task": lambda w: ("DELETE", f"/api/deliverables/{w['deliverable']}", None),
    "post milestone": lambda w: ("POST", f"/api/msop/projects/{w['mine']}/milestones",
                                 {"name": "Beta", "phase_id": w["phase"]}),
    "put milestone": lambda w: ("PUT", f"/api/msop/milestones/{w['milestone']}",
                                {"achieved": True}),
    "delete milestone": lambda w: ("DELETE", f"/api/msop/milestones/{w['milestone']}", None),
    # Rights on the successor (the project that waits) decide a dependency.
    "post dependency": lambda w: ("POST", "/api/dependencies", {
        "predecessor_project_id": w["mine"], "successor_project_id": w["third"]}),
    "delete dependency": lambda w: ("DELETE", f"/api/dependencies/{w['dependency']}", None),
}

# post dependency: successor is `third`, so for that one `bob` is the assignee.
ASSIGNEE = {"post dependency": "bob"}


def send(client, method, path, body):
    return client.request(method, path, json=body) if body is not None \
        else client.request(method, path)


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_every_write_route_checks_edit_rights(client, world, route):
    method, path, body = ROUTES[route](world)
    assignee = ASSIGNEE.get(route, "ann")
    outsider = "ann" if assignee == "bob" else "bob"

    # A non-assignee is refused, and nothing is changed.
    assert sign_in(client, outsider).status_code == 200
    refused = send(client, method, path, body)
    assert refused.status_code == 403, refused.text
    assert refused.json() == {
        "detail": "Only this project's assignees and supervisors can edit it"}
    client.delete("/api/msop/session")

    # The assignee gets through the guard, and the write really lands (2xx).
    sign_in(client, assignee)
    allowed = send(client, method, path, body)
    assert 200 <= allowed.status_code < 300, (allowed.status_code, allowed.text)
    client.delete("/api/msop/session")


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_manager_passes_every_write_route(client, world, route):
    method, path, body = ROUTES[route](world)
    sign_in(client, "kx")
    allowed = send(client, method, path, body)
    assert 200 <= allowed.status_code < 300, (allowed.status_code, allowed.text)


def test_refused_write_changes_nothing(client, world):
    sign_in(client, "bob")
    client.delete(f"/api/projects/{world['mine']}")
    client.put(f"/api/deliverables/{world['deliverable']}", json={"done": True})
    assert db.get_project(world["mine"]) is not None
    assert not db.get_deliverable(world["deliverable"])["done"]


def test_unknown_id_is_left_to_qh_to_404(client, world):
    sign_in(client, "bob")
    assert client.delete("/api/phases/9999").status_code == 404


def test_everyone_can_read_any_project(client, world):
    sign_in(client, "bob")
    # Our own routes (QH's reads are hidden, decision 021).
    assert client.get(f"/api/msop/projects/{world['mine']}").status_code == 200
    assert client.get("/api/msop/overview").status_code == 200


# --- whole-dataset and settings routes ------------------------------------

def test_export_manager_only_and_import_hidden(client, world):
    sign_in(client, "ann")
    assert client.get("/api/export").status_code == 403
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    assert client.get("/api/export").status_code == 200
    # Decision 014 Q3: import is hidden for everyone, managers included.
    assert client.post("/api/import", json={}).status_code == 404


# --- delete project: managers only (decision 014 Q1) ----------------------

def test_assignee_cannot_delete_a_project(client, world):
    sign_in(client, "ann")
    refused = client.delete(f"/api/projects/{world['mine']}")
    assert refused.status_code == 403
    assert refused.json() == {"detail": "Only a supervisor can do this"}
    assert db.get_project(world["mine"]) is not None


def test_manager_deletes_a_project(client, world):
    sign_in(client, "kx")
    assert client.delete(f"/api/projects/{world['mine']}").status_code == 204
    assert db.get_project(world["mine"]) is None


def _dependency_count():
    with db.connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM project_dependency").fetchone()[0]


# --- dependency body that cannot be read (audit I3) -----------------------

@pytest.mark.parametrize("successor", ["{other}.0", "abc", "", None, [1], {"a": 1}, True, 1.5])
def test_dependency_with_unreadable_successor_is_refused(client, world, successor):
    sign_in(client, "ann")
    before = _dependency_count()
    if isinstance(successor, str):
        successor = successor.format(other=world["other"])
    body = {"predecessor_project_id": world["mine"], "successor_project_id": successor}
    assert client.post("/api/dependencies", json=body).status_code in (403, 422)
    assert _dependency_count() == before


def test_dependency_with_missing_or_non_object_body_is_refused(client, world):
    sign_in(client, "ann")
    assert client.post("/api/dependencies",
                       json={"predecessor_project_id": world["mine"]}).status_code in (403, 422)
    assert client.post("/api/dependencies", json=[1, 2]).status_code in (403, 422)
    assert client.post("/api/dependencies", content=b"not json",
                       headers={"Content-Type": "application/json"}).status_code in (403, 422)


def test_dependency_to_an_unknown_successor_is_refused_for_non_managers(client, world):
    sign_in(client, "ann")
    body = {"predecessor_project_id": world["mine"], "successor_project_id": 9999}
    assert client.post("/api/dependencies", json=body).status_code in (403, 422)


# --- every route is covered (audit N2) ------------------------------------

# The two Keycloak routes (decision 027) are open by design and answer 404 while MSOP_SSO is off.
EXEMPT_FROM_SESSION = {"/static", "/favicon.svg", "/msop/signin", "/api/msop/session",
                       "/msop/sso/login", "/msop/sso/callback"}


def _concrete(path):
    return re.sub(r"\{[^}]+\}", "1", path)


def test_every_route_needs_a_session_and_every_write_has_a_rule(client):
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not path or not methods or path in EXEMPT_FROM_SESSION or path.startswith("/static"):
            continue
        for method in methods - {"HEAD", "OPTIONS"}:
            url = _concrete(path)
            if url.startswith(app_hidden_prefixes()):
                continue
            if msop_route_is_hidden(method, url):
                continue
            assert client.request(method, url, follow_redirects=False).status_code in (401, 303), (method, path)
            if method != "GET" and url.startswith("/api/") and not url.startswith("/api/msop/"):
                assert msop_permissions.write_rule(method, url) is not None, (method, path)


def app_hidden_prefixes():
    from app.main import MSOP_HIDDEN_PREFIXES
    return MSOP_HIDDEN_PREFIXES


def msop_route_is_hidden(method, url):
    from app.main import msop_route_is_hidden as hidden
    return hidden(method, url)


def test_settings_are_manager_only_and_qh_create_is_hidden(client, world):
    sign_in(client, "ann")
    assert client.post("/api/projects", json={"name": "Sneaky"}).status_code == 404
    assert client.put("/api/settings", json={}).status_code == 403
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    assert client.post("/api/projects", json={"name": "Fine"}).status_code == 404


def test_unlisted_write_routes_default_to_manager_only(client, world):
    sign_in(client, "ann")
    assert msop_permissions.write_rule("POST", "/api/something-new") == ("manager", None)
    assert client.post("/api/something-new", json={}).status_code == 403


# --- /ws ------------------------------------------------------------------

def test_ws_needs_session(client, world):
    # Accepted, then closed 1008: the browser reads 1008 as "go and sign in".
    with client.websocket_connect("/ws") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 1008


def test_ws_refuses_a_disabled_person(client, world):
    sign_in(client, "ann")
    msop_store.set_disabled(msop_store.find_by_handle("ann")["id"], True)
    with client.websocket_connect("/ws") as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 1008


def test_ws_accepts_a_signed_in_person(client, world):
    sign_in(client, "ann")
    with client.websocket_connect("/ws") as socket:
        assert socket.receive_json()["type"] == "welcome"
