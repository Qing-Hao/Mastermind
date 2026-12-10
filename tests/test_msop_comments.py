"""Project comments: plain text, assignees and KX write, all read (Task 8, decision 010).
Fake people only."""

from datetime import date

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
    """ann leads a project; bob is on it; cat is not; kx is a manager. ann signed in."""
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


def post(client, project_id, body="Kickoff done"):
    return client.post(f"/api/msop/projects/{project_id}/comments", json={"body": body})


def test_anyone_reads_comments(client, world):
    pid = world["project"]
    assert post(client, pid, "Kickoff done").status_code == 201
    switch_to(client, "bob")
    assert post(client, pid, "Server ready").status_code == 201
    switch_to(client, "cat")  # not on the project
    response = client.get(f"/api/msop/projects/{pid}/comments")
    assert response.status_code == 200
    comments = response.json()
    assert [c["body"] for c in comments] == ["Kickoff done", "Server ready"]
    assert [c["author"] for c in comments] == ["Ann", "Bob"]
    assert comments[0]["created_at"]


def test_kx_who_is_not_assigned_can_comment(client, world):
    switch_to(client, "kx")
    assert post(client, world["project"]).status_code == 201


def test_non_assignee_cannot_comment(client, world):
    switch_to(client, "cat")
    response = post(client, world["project"])
    assert response.status_code == 403
    switch_to(client, "ann")
    assert client.get(f"/api/msop/projects/{world['project']}/comments").json() == []


def test_comment_counts_as_activity(client, world):
    pid = world["project"]
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (pid,))
    post(client, pid)
    assert db.get_project(pid)["last_activity_on"] == date.today().isoformat()


@pytest.mark.parametrize("body", ["", "   \n\t "])
def test_empty_comment_422(client, world, body):
    assert post(client, world["project"], body).status_code == 422


def test_missing_body_422(client, world):
    response = client.post(f"/api/msop/projects/{world['project']}/comments", json={})
    assert response.status_code == 422


def test_comment_stays_plain_text(client, world):
    text = "@bob see #12 <b>now</b>"
    created = post(client, world["project"], text).json()
    assert created["body"] == text  # stored as typed: no mention or tag handling


def test_unknown_project_404(client, world):
    assert client.get("/api/msop/projects/999/comments").status_code == 404
    assert post(client, 999).status_code == 404


def test_signed_out_cannot_read(client, world):
    client.delete("/api/msop/session")
    assert client.get(f"/api/msop/projects/{world['project']}/comments").status_code == 401
