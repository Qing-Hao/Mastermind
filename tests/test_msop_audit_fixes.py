"""T-042: the T-041 audit findings and decision 016. Fake people only."""

import datetime as real_datetime

import pytest
from fastapi.testclient import TestClient

from app import db, msop_permissions, msop_routes, msop_store
from app import main as main_module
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
    """ann leads a project (5 Oct to 31 Dec); bob and cara are outside; kx manages."""
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob"), "cara": make_person("cara")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    return {"project": project["id"], **people}


def switch_to(client, handle):
    client.delete("/api/msop/session")
    sign_in(client, handle)


def add_phase(client, project_id, **extra):
    body = {"name": "Build", "start_date": "2026-10-05", "end_date": "2026-10-16"}
    body.update(extra)
    return client.post(f"/api/msop/projects/{project_id}/phases", json=body)


def end_of(phase_id):
    return db.get_phase(phase_id)["end_date"]


def backdate(project_id):
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (project_id,))


def activity(project_id):
    return db.get_project(project_id)["last_activity_on"]


# --- I1 / decision 016 QS4: QH's phase and project edit routes are hidden since
# T-061 (test_msop_project_page.py), so their end_date hooks can no longer be reached.

# --- I2 / decision 016 QS1: leavers stay on their projects -------------------

def _team(client, world):
    switch_to(client, "kx")
    url = f"/api/msop/projects/{world['project']}/assignments"
    ann, bob, cara = (world[k]["id"] for k in ("ann", "bob", "cara"))
    assert client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"},
        {"person_id": bob, "role": "implementer"}]}).status_code == 200
    return url, ann, bob, cara


def rows(project_id):
    with db.connect() as connection:
        return sorted((r["person_id"], r["role"]) for r in connection.execute(
            "SELECT person_id, role FROM project_assignment WHERE project_id = ?",
            (project_id,)))


def test_a_disabled_person_already_on_the_project_can_be_kept(client, world):
    url, ann, bob, cara = _team(client, world)
    msop_store.set_disabled(bob, True)
    switch_to(client, "kx")
    response = client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}, {"person_id": bob, "role": "implementer"},
        {"person_id": cara, "role": "implementer"}]})
    assert response.status_code == 200, response.text
    assert rows(world["project"]) == sorted(
        [(ann, "lead"), (bob, "implementer"), (cara, "implementer")])


def test_adding_a_disabled_person_is_still_422(client, world):
    url, ann, bob, cara = _team(client, world)
    msop_store.set_disabled(cara, True)
    switch_to(client, "kx")
    response = client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}, {"person_id": bob, "role": "implementer"},
        {"person_id": cara, "role": "implementer"}]})
    assert response.status_code == 422, response.text
    assert rows(world["project"]) == sorted([(ann, "lead"), (bob, "implementer")])


def test_making_a_disabled_member_the_new_lead_is_422(client, world):
    url, ann, bob, cara = _team(client, world)
    msop_store.set_disabled(bob, True)
    switch_to(client, "kx")
    response = client.put(url, json={"assignments": [
        {"person_id": bob, "role": "lead"}, {"person_id": ann, "role": "implementer"}]})
    assert response.status_code == 422, response.text
    assert response.json()["detail"].startswith("person_id:")
    assert rows(world["project"]) == sorted([(ann, "lead"), (bob, "implementer")])


# --- I3: activity dates are the server's local date --------------------------

def test_activity_date_is_the_local_date_not_utc(client, world, monkeypatch):
    class FakeDate(real_datetime.date):
        @classmethod
        def today(cls):
            return cls(2031, 3, 4)  # a date UTC would never give today

    monkeypatch.setattr(msop_routes, "date", FakeDate)
    monkeypatch.setattr(main_module, "date", FakeDate)
    for attempt in (
            lambda: client.put(f"/api/msop/projects/{world['project']}",
                               json={"name": "A"}),
            lambda: client.put(f"/api/msop/projects/{world['project']}/stakeholders",
                               json={"names": ["X"]}),
            lambda: add_phase(client, world["project"])):
        backdate(world["project"])
        assert attempt().status_code in (200, 201)
        assert activity(world["project"]) == "2031-03-04"


# --- N1: the route-rule walk can fail ----------------------------------------

def _listed(method, path):
    import re
    return any(method == m and re.fullmatch(pattern, path)
               for m, pattern, _ in msop_permissions._WRITE_ROUTES)


def test_every_qh_write_route_has_an_explicit_rule(client):
    for route in app.routes:
        path = getattr(route, "path", None)
        if not path or not path.startswith("/api/") or path.startswith("/api/msop/"):
            continue
        for method in (getattr(route, "methods", None) or set()) - {"GET", "HEAD", "OPTIONS"}:
            concrete = path.replace("{project_id}", "1").replace("{phase_id}", "1")
            import re
            concrete = re.sub(r"\{[^}]+\}", "1", concrete)
            if main_module.msop_route_is_hidden(method, concrete):
                continue  # hidden by method and path: 404 before any rule is asked
            assert _listed(method, concrete), (method, path)


def test_explicit_rule_check_would_catch_an_unlisted_route():
    assert not _listed("POST", "/api/something-new")


MSOP_BODIES = {
    "/api/msop/projects/1": {},
    "/api/msop/projects/1/assignments": {"assignments": []},
    "/api/msop/projects/1/stakeholders": {"names": []},
    "/api/msop/projects/1/phases": {"name": "x", "start_date": "2026-10-05",
                                     "end_date": "2026-10-06"},
    "/api/msop/phases/1": {"name": "x", "start_date": "2026-10-05",
                           "end_date": "2026-10-06"},
    "/api/msop/projects/1/milestones": {"name": "x", "target_date": "2026-10-06", "phase_id": 1},
    "/api/msop/milestones/1": {"name": "x"},
    "/api/msop/projects/1/expectations": {"text": "x"},
    "/api/msop/expectations/1": {"text": "x"},
    "/api/msop/projects/1/state-rows": {"current_state": "x"},
    "/api/msop/state-rows/1": {"achieved": True},
    "/api/msop/accounts": {"name": "x"},
    "/api/msop/accounts/1": {"name": "x"},
    "/api/msop/accounts/1/logo": {"mime": "image/png", "data": ""},
    "/api/msop/target-templates": {"text": "x"},
    "/api/msop/target-templates/1": {"text": "x"},
    "/api/msop/state-row-templates": {"current_state": "x"},
    "/api/msop/state-row-templates/1": {"current_state": "x"},
    "/api/msop/comments/1": {"body": "x"},
    "/api/msop/governance": {"text": "x"},
    "/api/msop/labels": {},
    "/api/msop/projects/1/deadline": {"to_date": "2026-12-01", "reason": "x"},
    "/api/msop/projects/1/actual-end": {"actual_end": "2026-11-18"},
    "/api/msop/projects/1/cancel": {"cancelled_on": "2026-10-20", "reason": "x"},
    "/api/msop/projects/1/reopen": {},
    "/api/msop/projects/1/comments": {"body": "x"},
    "/api/msop/alerts/1/read": {},
}
OPEN_MSOP_WRITES = ("/api/msop/session", "/api/msop/me/password", "/api/msop/people",
                    "/api/msop/projects")


def test_a_non_assignee_is_refused_on_every_msop_write_route(client, world):
    add_phase(client, world["project"])
    db.create_milestone(world["project"], "Walk", target_date="2026-10-06")   # milestone 1
    with db.connect() as connection:  # alert 1 exists, on a project bob is not on
        connection.execute(
            "INSERT INTO alert (id, kind, project_id, dedupe_key, raised_on)"
            " VALUES (1, 'delayed', ?, 'delayed:walk', ?)",
            (world["project"], real_datetime.date.today().isoformat()))
    switch_to(client, "bob")
    import re
    seen = 0
    for route in msop_routes.router.routes:  # app.routes nests included routers
        path = getattr(route, "path", None)
        if not path or not path.startswith("/api/msop/"):
            continue
        for method in (getattr(route, "methods", None) or set()) - {"GET", "HEAD", "OPTIONS"}:
            url = re.sub(r"\{[^}]+\}", "1", path)
            if url in OPEN_MSOP_WRITES or url.startswith("/api/msop/people/"):
                continue
            assert url in MSOP_BODIES, f"give {method} {url} a body in MSOP_BODIES"
            response = client.request(method, url, json=MSOP_BODIES[url])
            # Every target id exists except the expectation, which has no project.
            # An alert you cannot see is a 404, the same as one that is not there.
            expected = ((403, 404) if "/expectations/" in url or "/alerts/" in url
                        or "/state-rows/" in url or "/comments/" in url
                        else (403,))
            assert response.status_code in expected, (method, url, response.text)
            seen += 1
    assert seen >= 12
    with db.connect() as connection:  # the walk marked nothing read for bob
        assert connection.execute("SELECT COUNT(*) FROM alert_read").fetchone()[0] == 0


# --- N2: activity on our own routes ------------------------------------------

def test_our_routes_record_activity(client, world):
    pid = world["project"]
    switch_to(client, "ann")
    phase = add_phase(client, pid).json()
    for name, call in (
            ("assignments", lambda: client.put(
                f"/api/msop/projects/{pid}/assignments", json={"assignments": [
                    {"person_id": world["ann"]["id"], "role": "lead"},
                    {"person_id": world["bob"]["id"], "role": "implementer"}]})),
            ("stakeholders", lambda: client.put(
                f"/api/msop/projects/{pid}/stakeholders", json={"names": ["X"]})),
            ("phase post", lambda: add_phase(client, pid, name="Two")),
            ("phase put", lambda: client.put(f"/api/msop/phases/{phase['id']}", json={
                "name": "Renamed", "start_date": "2026-10-05",
                "end_date": "2026-10-16"}))):
        backdate(pid)
        assert call().status_code in (200, 201), name
        assert activity(pid) > "2020-01-01", name


# --- N4: "Lead" in any spelling is reserved ----------------------------------

@pytest.mark.parametrize("role", ["Lead", "LEAD", " lead", "lead ", "LeAd"])
def test_lookalike_lead_role_is_refused(client, world, role):
    url, ann, bob, cara = _team(client, world)
    response = client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}, {"person_id": bob, "role": role}]})
    assert response.status_code == 422, response.text
    assert rows(world["project"]) == sorted([(ann, "lead"), (bob, "implementer")])


# --- N5: a bad Lead at creation names lead_id --------------------------------

def test_bad_lead_at_creation_names_lead_id(client, world):
    switch_to(client, "kx")
    response = client.post("/api/msop/projects", json={
        "name": "x", "lead_id": 9999, "start_date": "2026-01-05",
        "expected_end": "2026-02-01"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("lead_id:")


# --- N6: one transaction ------------------------------------------------------

def test_a_failed_project_create_leaves_nothing_behind(client, world, monkeypatch):
    switch_to(client, "kx")
    before = len(db.list_projects())

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "record_version", boom)
    with pytest.raises(RuntimeError):
        msop_store.create_project("Half", world["ann"]["id"], "2026-01-05",
                                  "2026-02-01", account_name="Fresh bank",
                                  at=real_datetime.date.today())
    assert len(db.list_projects()) == before
    assert msop_store.account_names("Fresh") == []


def test_a_failed_phase_create_leaves_nothing_behind(client, world, monkeypatch):
    before = len(db.list_phases(world["project"]))

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "record_version", boom)
    with pytest.raises(RuntimeError):
        msop_store.create_phase(world["project"], "Half", "2026-10-05", "2026-10-09",
                                at=real_datetime.date.today())
    assert len(db.list_phases(world["project"])) == before


def test_a_failed_phase_edit_changes_nothing(client, world, monkeypatch):
    phase = add_phase(client, world["project"]).json()

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "record_version", boom)
    with pytest.raises(RuntimeError):
        msop_store.update_phase(phase["id"], "Other", "2026-11-02", "2026-11-06",
                                at=real_datetime.date.today())
    stored = db.get_phase(phase["id"])
    assert (stored["name"], stored["start_date"], stored["end_date"]) == (
        "Build", "2026-10-05", "2026-10-16")


# --- N9: edit trims like create ------------------------------------------------

def test_edit_trims_name_and_blocked_reason(client, world):
    url = f"/api/msop/projects/{world['project']}"
    response = client.put(url, json={"name": "  Trimmed  ", "blocked_reason": "  "})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Trimmed"
    assert response.json()["blocked_reason"] == ""
