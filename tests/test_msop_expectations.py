"""Expectations: KX only, with traces (Task 6, decisions 003, 012). Fake people only."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import db
from app.msop_rules import pct_met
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
    """ann leads a project; bob is on it too; kx is a manager. ann is signed in."""
    people = {"kx": make_person("kx", is_manager=True),
              "ann": make_person("ann"), "bob": make_person("bob")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    assert client.put(f"/api/msop/projects/{project['id']}/assignments", json={
        "assignments": [{"person_id": people["ann"]["id"], "role": "lead"},
                        {"person_id": people["bob"]["id"], "role": "implementer"}]
    }).status_code == 200
    return {"project": project["id"], **people}


def switch_to(client, handle):
    client.delete("/api/msop/session")
    sign_in(client, handle)


def add(client, project_id, text="Handover is tidy"):
    return client.post(f"/api/msop/projects/{project_id}/expectations",
                       json={"text": text})


def expectations(client, project_id):
    return client.get(f"/api/msop/projects/{project_id}").json()["expectations"]


def traces(project_id):
    with db.connect() as connection:
        return [dict(r) for r in connection.execute(
            "SELECT * FROM item_version WHERE entity = 'project' AND entity_id = ?"
            " AND field LIKE 'expectation:%' ORDER BY id", (project_id,))]


def test_member_cannot_write_expectations(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    for handle in ("ann", "bob"):  # ann is the Lead; neither may write
        switch_to(client, handle)
        assert add(client, world["project"], "Sneaky").status_code == 403
        assert client.put(f"/api/msop/expectations/{made['id']}",
                          json={"state": "met"}).status_code == 403
        assert client.delete(f"/api/msop/expectations/{made['id']}").status_code == 403
    stored = expectations(client, world["project"])
    assert [(e["text"], e["state"]) for e in stored] == [("Handover is tidy", "not_assessed")]


def test_member_can_read_expectations(client, world):
    switch_to(client, "kx")
    add(client, world["project"])
    switch_to(client, "bob")
    assert len(expectations(client, world["project"])) == 1


def test_signed_out_cannot_write_expectations(client, world):
    client.delete("/api/msop/session")
    assert add(client, world["project"]).status_code == 401


def test_manager_marks_met_sets_assessed_on(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"])
    assert made.status_code == 201, made.text
    assert made.json()["assessed_on"] is None
    url = f"/api/msop/expectations/{made.json()['id']}"
    today = date.today().isoformat()  # KX may judge before the project ends (DM-13)
    for state in ("met", "not_met"):
        response = client.put(url, json={"state": state})
        assert response.status_code == 200, response.text
        assert response.json()["assessed_on"] == today
        assert expectations(client, world["project"])[0]["assessed_on"] == today
    response = client.put(url, json={"state": "not_assessed"})
    assert response.json()["assessed_on"] is None
    assert expectations(client, world["project"])[0]["assessed_on"] is None


def test_comment_alone_does_not_touch_assessed_on(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    response = client.put(f"/api/msop/expectations/{made['id']}",
                          json={"kx_comment": "Not looked at yet"})
    assert response.json()["kx_comment"] == "Not looked at yet"
    assert response.json()["assessed_on"] is None


def test_blank_text_and_unknown_state_are_refused(client, world):
    switch_to(client, "kx")
    assert add(client, world["project"], "   ").status_code == 422
    made = add(client, world["project"]).json()
    url = f"/api/msop/expectations/{made['id']}"
    assert client.put(url, json={"state": "maybe"}).status_code == 422
    assert client.put(url, json={"text": " "}).status_code == 422
    assert client.put("/api/msop/expectations/9999", json={}).status_code == 404
    assert client.delete("/api/msop/expectations/9999").status_code == 404
    assert client.post("/api/msop/projects/9999/expectations",
                       json={"text": "x"}).status_code == 404
    assert expectations(client, world["project"])[0]["state"] == "not_assessed"


def test_unchanged_edit_writes_no_trace(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    before = len(traces(world["project"]))
    client.put(f"/api/msop/expectations/{made['id']}", json={"text": "Handover is tidy"})
    assert len(traces(world["project"])) == before


def test_refused_write_leaves_no_trace(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    before = len(traces(world["project"]))
    switch_to(client, "ann")
    client.put(f"/api/msop/expectations/{made['id']}", json={"state": "met"})
    client.delete(f"/api/msop/expectations/{made['id']}")
    assert len(traces(world["project"])) == before


def test_delete_removes_from_pct_met(client, world):
    switch_to(client, "kx")
    first = add(client, world["project"], "One").json()
    second = add(client, world["project"], "Two").json()
    client.put(f"/api/msop/expectations/{first['id']}", json={"state": "met"})
    assert pct_met(expectations(client, world["project"])) == 50
    assert client.delete(f"/api/msop/expectations/{second['id']}").status_code == 200
    assert pct_met(expectations(client, world["project"])) == 100


def test_deleting_the_last_expectation_serves_pct_met_none(client, world):
    switch_to(client, "kx")
    only = add(client, world["project"], "One").json()
    client.put(f"/api/msop/expectations/{only['id']}", json={"state": "met"})
    url = f"/api/msop/projects/{world['project']}"
    assert client.get(url).json()["pct_met"] == 100
    assert client.delete(f"/api/msop/expectations/{only['id']}").status_code == 200
    assert client.get(url).json()["pct_met"] is None  # never 0%
