"""Phases with end dates, milestones, tasks (Task 5). Fake people only."""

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
    """ann leads a project; bob is not on it; kx is a manager. ann is signed in."""
    people = {"kx": make_person("kx", is_manager=True),
              "ann": make_person("ann"), "bob": make_person("bob")}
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


def add_task(client, phase_id, name="Write it", done=False):
    return client.post(f"/api/phases/{phase_id}/deliverables",
                       json={"name": name, "done": done})


def activity(project_id):
    return db.get_project(project_id)["last_activity_on"]


def test_phase_stores_end_date_and_derives_weeks(client, world):
    response = add_phase(client, world["project"])
    assert response.status_code == 201, response.text
    phase = response.json()
    assert phase["end_date"] == "2026-10-16"
    assert phase["duration_weeks"] == pytest.approx(12 / 7)
    assert phase["effort_points"] == 0
    stored = db.get_phase(phase["id"])
    assert stored["end_date"] == "2026-10-16"


def test_phase_edit_rederives_weeks(client, world):
    phase = add_phase(client, world["project"]).json()
    response = client.put(f"/api/msop/phases/{phase['id']}", json={
        "name": "Build 2", "start_date": "2026-10-05", "end_date": "2026-10-11"})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Build 2"
    assert response.json()["end_date"] == "2026-10-11"
    assert response.json()["duration_weeks"] == pytest.approx(1.0)


def test_phase_end_before_start_422(client, world):
    response = add_phase(client, world["project"],
                         start_date="2026-10-16", end_date="2026-10-05")
    assert response.status_code == 422
    assert "end_date" in response.json()["detail"]
    assert db.list_phases(world["project"]) == []


def test_phase_edit_end_before_start_422_and_nothing_saved(client, world):
    phase = add_phase(client, world["project"]).json()
    response = client.put(f"/api/msop/phases/{phase['id']}", json={
        "name": "Build", "start_date": "2026-10-16", "end_date": "2026-10-05"})
    assert response.status_code == 422
    assert db.get_phase(phase["id"])["end_date"] == "2026-10-16"


def test_task_tally(client, world):
    phase = add_phase(client, world["project"]).json()
    add_task(client, phase["id"], "One", done=True)
    add_task(client, phase["id"], "Two")
    add_task(client, phase["id"], "Three")
    detail = client.get(f"/api/msop/projects/{world['project']}").json()
    shown = detail["phases"][0]
    assert shown["tally"] == "1/3"
    assert [t["name"] for t in shown["tasks"]] == ["One", "Two", "Three"]


def test_project_detail_has_everything_for_the_screens(client, world):
    add_phase(client, world["project"])
    db.create_milestone(world["project"], "Go live", target_date="2026-12-01")
    client.put(f"/api/msop/projects/{world['project']}/stakeholders",
               json={"names": ["Fake Client"]})
    detail = client.get(f"/api/msop/projects/{world['project']}").json()
    assert detail["name"] == "Fake rollout"
    assert detail["lead"]["handle"] == "ann"
    assert [a["role"] for a in detail["assignees"]] == ["lead"]
    assert detail["stakeholders"] == ["Fake Client"]
    assert detail["phases"][0]["tally"] == "0/0"
    assert detail["milestones"][0]["name"] == "Go live"
    assert detail["expectations"] == []
    assert detail["deadline_log"] == []
    assert "password_hash" not in str(detail)


def test_project_detail_404_and_needs_session(client, world):
    assert client.get("/api/msop/projects/9999").status_code == 404
    client.delete("/api/msop/session")
    assert client.get(f"/api/msop/projects/{world['project']}").status_code == 401


def test_task_tick_counts_as_activity(client, world):
    phase = add_phase(client, world["project"]).json()
    task = add_task(client, phase["id"]).json()
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (world["project"],))
    response = client.put(f"/api/deliverables/{task['id']}", json={"done": 1})
    assert response.status_code == 200, response.text
    assert activity(world["project"]) > "2020-01-01"


def test_milestone_write_counts_as_activity(client, world):
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (world["project"],))
    phase = add_phase(client, world["project"]).json()
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (world["project"],))
    response = client.post(f"/api/msop/projects/{world['project']}/milestones",
                           json={"name": "Go live", "phase_id": phase["id"]})
    assert response.status_code == 201, response.text
    assert activity(world["project"]) > "2020-01-01"


def test_refused_write_is_not_activity(client, world):
    phase = add_phase(client, world["project"]).json()
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (world["project"],))
    switch_to(client, "bob")
    assert add_task(client, phase["id"]).status_code == 403
    assert activity(world["project"]) == "2020-01-01"


def test_non_assignee_cannot_add_task(client, world):
    phase = add_phase(client, world["project"]).json()
    switch_to(client, "bob")
    assert add_task(client, phase["id"]).status_code == 403
    assert db.list_deliverables(phase["id"]) == []


def test_non_assignee_cannot_add_or_edit_phase(client, world):
    phase = add_phase(client, world["project"]).json()
    switch_to(client, "bob")
    assert add_phase(client, world["project"]).status_code == 403
    edit = client.put(f"/api/msop/phases/{phase['id']}", json={
        "name": "Hijack", "start_date": "2026-10-05", "end_date": "2026-10-16"})
    assert edit.status_code == 403
    assert db.get_phase(phase["id"])["name"] == "Build"
    assert len(db.list_phases(world["project"])) == 1


def test_manager_can_add_phase_and_missing_rows_404(client, world):
    switch_to(client, "kx")
    assert add_phase(client, world["project"]).status_code == 201
    assert add_phase(client, 9999).status_code == 404
    assert client.put("/api/msop/phases/9999", json={
        "name": "x", "start_date": "2026-10-05",
        "end_date": "2026-10-16"}).status_code == 404


@pytest.mark.parametrize("field", ["start_date", "end_date"])
def test_phase_needs_real_dates(client, world, field):
    response = add_phase(client, world["project"], **{field: "soon"})
    assert response.status_code == 422
    assert field in response.json()["detail"]
