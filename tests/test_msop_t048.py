"""T-048: the T-047 audit findings. Fake people only."""

import datetime as real_datetime
import json

import pytest
from fastapi.testclient import TestClient

from app import db, msop_routes, msop_store
from app import main as main_module
from app.main import app
from msop_helpers import PASSWORD, make_person, sign_in


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    """ann leads a project; bob is on it; cat is outside; kx manages. ann signed in."""
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob"), "cat": make_person("cat")}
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


def traces(project_id):
    with db.connect() as connection:
        return [dict(r) for r in connection.execute(
            "SELECT field, old_value, new_value, author FROM item_version"
            " WHERE entity = 'project' AND entity_id = ?"
            " AND field LIKE 'expectation:%' ORDER BY id", (project_id,))]


def backdate(project_id):
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (project_id,))


# --- I1: the before-image is read inside the writing transaction -------------

def test_stale_read_does_not_undo_a_met_mark(client, world, monkeypatch):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    url = f"/api/msop/expectations/{made['id']}"
    stale = msop_store.get_expectation(made["id"])
    assert client.put(url, json={"state": "met"}).status_code == 200
    monkeypatch.setattr(msop_store, "get_expectation", lambda _id: stale)
    assert client.put(url, json={"kx_comment": "Seen"}).status_code == 200
    monkeypatch.undo()
    row = msop_store.get_expectation(made["id"])
    assert (row["state"], row["kx_comment"]) == ("met", "Seen")
    assert row["assessed_on"] is not None
    fields = [(t["field"].split(":")[-1], t["old_value"], t["new_value"])
              for t in traces(world["project"])]
    assert ("state", "not_assessed", "met") in fields
    assert fields[-1] == ("kx_comment", "", "Seen")
    assert len(fields) == 3  # created, state, kx_comment: nothing reverted untraced


def test_delete_trace_holds_the_current_row_not_a_stale_one(client, world, monkeypatch):
    switch_to(client, "kx")
    made = add(client, world["project"], "Old words").json()
    url = f"/api/msop/expectations/{made['id']}"
    stale = msop_store.get_expectation(made["id"])
    client.put(url, json={"text": "New words", "state": "met", "kx_comment": "Fine"})
    monkeypatch.setattr(msop_store, "get_expectation", lambda _id: stale)
    assert client.delete(url).status_code == 200
    monkeypatch.undo()
    last = traces(world["project"])[-1]
    assert last["field"] == f"expectation:{made['id']}:deleted"
    assert json.loads(last["old_value"]) == {
        "text": "New words", "state": "met", "kx_comment": "Fine"}
    assert last["new_value"] == ""


# --- N2: traces match data model section 5 -----------------------------------

def test_creation_is_traced_as_created(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"], "Handover is tidy").json()
    assert traces(world["project"]) == [{
        "field": f"expectation:{made['id']}:created", "old_value": "",
        "new_value": "Handover is tidy", "author": "kx"}]


def test_every_expectation_change_is_traced_exactly(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"], "Handover is tidy").json()
    url = f"/api/msop/expectations/{made['id']}"
    client.put(url, json={"text": "Handover is tidy and signed"})
    client.put(url, json={"state": "met"})
    client.put(url, json={"kx_comment": "Seen on site"})
    client.delete(url)
    prefix = f"expectation:{made['id']}:"
    rows = [(t["field"][len(prefix):], t["old_value"], t["new_value"], t["author"])
            for t in traces(world["project"])]
    assert rows[:4] == [
        ("created", "", "Handover is tidy", "kx"),
        ("text", "Handover is tidy", "Handover is tidy and signed", "kx"),
        ("state", "not_assessed", "met", "kx"),
        ("kx_comment", "", "Seen on site", "kx")]
    assert len(rows) == 5
    assert rows[4][0] == "deleted" and rows[4][3] == "kx"
    assert json.loads(rows[4][1]) == {"text": "Handover is tidy and signed",
                                      "state": "met", "kx_comment": "Seen on site"}


# --- N1: the Lead is read inside the people-list transaction -----------------

def test_stale_lead_cannot_overwrite_a_handover(client, world, monkeypatch):
    ann, bob = world["ann"]["id"], world["bob"]["id"]
    url = f"/api/msop/projects/{world['project']}/assignments"
    switch_to(client, "kx")
    assert client.put(url, json={"assignments": [
        {"person_id": bob, "role": "lead"},
        {"person_id": ann, "role": "implementer"}]}).status_code == 200
    switch_to(client, "ann")
    # The route's own check read the Lead just before the handover committed.
    monkeypatch.setattr(msop_store, "lead_id", lambda _pid: ann)
    response = client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}]})
    monkeypatch.undo()
    assert response.status_code == 403, response.text
    assert msop_store.lead_id(world["project"]) == bob


def test_outsider_cannot_change_the_people_list(client, world):
    switch_to(client, "cat")
    url = f"/api/msop/projects/{world['project']}/assignments"
    response = client.put(url, json={"assignments": [
        {"person_id": world["cat"]["id"], "role": "lead"}]})
    assert response.status_code == 403
    assert msop_store.lead_id(world["project"]) == world["ann"]["id"]


def test_signed_out_cannot_change_the_people_list(client, world):
    client.delete("/api/msop/session")
    url = f"/api/msop/projects/{world['project']}/assignments"
    response = client.put(url, json={"assignments": [
        {"person_id": world["cat"]["id"], "role": "lead"}]})
    assert response.status_code == 401
    assert msop_store.lead_id(world["project"]) == world["ann"]["id"]


# --- N4: activity dates on the expectation and comment routes ----------------

def test_expectation_and_comment_routes_stamp_the_local_date(client, world, monkeypatch):
    class FakeDate(real_datetime.date):
        @classmethod
        def today(cls):
            return cls(2031, 3, 4)

    monkeypatch.setattr(msop_routes, "date", FakeDate)
    monkeypatch.setattr(main_module, "date", FakeDate)
    switch_to(client, "kx")
    pid = world["project"]
    backdate(pid)
    made = add(client, pid)
    assert made.status_code == 201
    assert db.get_project(pid)["last_activity_on"] == "2031-03-04"
    url = f"/api/msop/expectations/{made.json()['id']}"
    for attempt in (
            lambda: client.put(url, json={"state": "met"}),
            lambda: client.post(f"/api/msop/projects/{pid}/comments",
                                json={"body": "Hello"}),
            lambda: client.delete(url)):
        backdate(pid)
        assert attempt().status_code in (200, 201)
        assert db.get_project(pid)["last_activity_on"] == "2031-03-04"


def test_comment_is_stored_and_read_back_as_typed(client, world):
    text = "@bob see #12 <b>now</b>"
    client.post(f"/api/msop/projects/{world['project']}/comments", json={"body": text})
    stored = client.get(f"/api/msop/projects/{world['project']}/comments").json()
    assert [c["body"] for c in stored] == [text]


# --- N5: length limits, with a 422 naming the field --------------------------

def test_comment_over_4000_is_422_and_4000_is_accepted(client, world):
    url = f"/api/msop/projects/{world['project']}/comments"
    assert client.post(url, json={"body": "x" * 4000}).status_code == 201
    response = client.post(url, json={"body": "x" * 4001})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("body:")
    assert len(client.get(url).json()) == 1


def test_expectation_text_limit_is_500(client, world):
    switch_to(client, "kx")
    pid = world["project"]
    assert add(client, pid, "x" * 500).status_code == 201
    response = add(client, pid, "x" * 501)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("text:")
    made = add(client, pid).json()
    response = client.put(f"/api/msop/expectations/{made['id']}",
                          json={"text": "x" * 501})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("text:")


def test_kx_comment_limit_is_2000(client, world):
    switch_to(client, "kx")
    made = add(client, world["project"]).json()
    url = f"/api/msop/expectations/{made['id']}"
    assert client.put(url, json={"kx_comment": "x" * 2000}).status_code == 200
    response = client.put(url, json={"kx_comment": "x" * 2001})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("kx_comment:")
    assert msop_store.get_expectation(made["id"])["kx_comment"] == "x" * 2000


# --- N6: a blank display name falls back to the handle -----------------------

def test_comment_author_falls_back_to_the_handle(client, world):
    dee = msop_store.create_person("dee", "", PASSWORD, is_manager=True)
    switch_to(client, "dee")
    response = client.post(f"/api/msop/projects/{world['project']}/comments",
                           json={"body": "Hi"})
    assert response.status_code == 201, response.text
    assert response.json()["author"] == "dee"
    listed = client.get(f"/api/msop/projects/{world['project']}/comments").json()
    assert listed[-1]["author"] == "dee"
    assert dee["handle"] == "dee"
