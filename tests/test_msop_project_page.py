"""Task 13 (T-061): QH's phase and project edit routes are hidden (decision 016),
and the project page's own API rules. Fake people only."""

import pytest
from fastapi.testclient import TestClient

from app import db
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
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    phase = client.post(f"/api/msop/projects/{project['id']}/phases", json={
        "name": "Build", "start_date": "2026-10-05", "end_date": "2026-10-16"}).json()
    return {"project": project["id"], "phase": phase["id"], **people}


def switch_to(client, handle):
    client.delete("/api/msop/session")
    sign_in(client, handle)


def hidden_calls(w):
    p, ph = w["project"], w["phase"]
    return [
        ("PUT", f"/api/projects/{p}", {"name": "Renamed"}),
        ("POST", f"/api/projects/{p}/phases",
         {"name": "QH phase", "start_date": "2026-11-02", "duration_weeks": 2}),
        ("PUT", f"/api/phases/{ph}", {"name": "Renamed"}),
        ("POST", f"/api/projects/{p}/layout", None),
        ("POST", f"/api/projects/{p}/shift", {"days": 1, "items": []}),
    ]


@pytest.mark.parametrize("handle", ["kx", "ann", "bob"])
def test_qh_phase_and_project_edit_routes_are_404_for_everyone(client, world, handle):
    switch_to(client, handle)
    for method, path, body in hidden_calls(world):
        response = (client.request(method, path, json=body) if body is not None
                    else client.request(method, path))
        assert response.status_code == 404, (method, path, response.status_code)
    project = db.get_project(world["project"])
    assert project["name"] == "Fake rollout"
    assert db.get_phase(world["phase"])["name"] == "Build"


def test_qh_routes_the_page_still_needs_stay_open(client, world):
    """Phases are deleted, and milestones and tasks edited, through QH's routes
    until our own replace them (T-061). Rights are still the guard's."""
    assert client.post(f"/api/projects/{world['project']}/milestones",
                       json={"name": "Beta", "target_date": "2026-11-01"}).status_code == 201
    assert client.post(f"/api/phases/{world['phase']}/deliverables",
                       json={"name": "Task"}).status_code == 201
    switch_to(client, "bob")
    assert client.delete(f"/api/phases/{world['phase']}").status_code == 403
    switch_to(client, "ann")
    assert client.delete(f"/api/phases/{world['phase']}").status_code == 204


def test_our_project_edit_ignores_qhs_owner_field(client, world):
    response = client.put(f"/api/msop/projects/{world['project']}",
                          json={"owner": "Someone Else", "goal": "New goal"})
    assert response.status_code == 200, response.text
    project = db.get_project(world["project"])
    assert project["goal"] == "New goal"
    assert project["owner"] != "Someone Else"


def test_our_phase_edit_is_refused_for_a_non_assignee(client, world):
    switch_to(client, "bob")
    response = client.put(f"/api/msop/phases/{world['phase']}", json={
        "name": "X", "start_date": "2026-10-05", "end_date": "2026-10-16"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Only this project's assignees and KX can edit it"}
