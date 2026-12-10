"""Deadline moves, actual end, cancel, reopen, worked-out values (Task 7). Fake people only."""

from datetime import date, timedelta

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
    """ann leads, bob is on the project, cat is outside it, kx is a manager."""
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob"), "cat": make_person("cat")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-11-20"}).json()
    assert client.put(f"/api/msop/projects/{project['id']}/assignments", json={
        "assignments": [{"person_id": people["ann"]["id"], "role": "lead"},
                        {"person_id": people["bob"]["id"], "role": "implementer"}]
    }).status_code == 200
    return {"project": project["id"], **people}


def switch_to(client, handle):
    client.delete("/api/msop/session")
    sign_in(client, handle)


def move(client, world, to_date="2026-11-27", reason="Client was late with data"):
    return client.post(f"/api/msop/projects/{world['project']}/deadline",
                       json={"to_date": to_date, "reason": reason})


def detail(client, world):
    return client.get(f"/api/msop/projects/{world['project']}").json()


def versions(project_id, field):
    with db.connect() as connection:
        return [dict(r) for r in connection.execute(
            "SELECT * FROM item_version WHERE entity = 'project' AND entity_id = ?"
            " AND field = ? ORDER BY id", (project_id, field))]


def test_move_deadline_needs_reason(client, world):
    for reason in ("", "   "):
        response = move(client, world, reason=reason)
        assert response.status_code == 422
        assert "reason" in response.json()["detail"]
    assert detail(client, world)["expected_end"] == "2026-11-20"
    assert detail(client, world)["deadline_log"] == []


def test_move_deadline_same_date_422(client, world):
    response = move(client, world, to_date="2026-11-20")
    assert response.status_code == 422
    assert "to_date" in response.json()["detail"]
    assert detail(client, world)["deadline_log"] == []


def test_move_deadline_before_start_or_bad_date_422(client, world):
    for bad in ("2026-10-04", "soon", ""):
        response = move(client, world, to_date=bad)
        assert response.status_code == 422
        assert "to_date" in response.json()["detail"]
    assert detail(client, world)["expected_end"] == "2026-11-20"


def test_move_deadline_logs_and_updates(client, world):
    with db.connect() as connection:  # backdate, so the stamp must really move
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'")
    response = move(client, world)
    assert response.status_code == 200, response.text
    body = detail(client, world)
    assert body["expected_end"] == "2026-11-27"
    assert body["first_expected_end"] == "2026-11-20"
    (change,) = body["deadline_log"]
    assert (change["from_date"], change["to_date"], change["reason"]) == (
        "2026-11-20", "2026-11-27", "Client was late with data")
    assert change["changed_by"] == world["ann"]["id"] and change["changed_at"]
    assert body["deadline_moves"] == {"count": 1, "days": 7}
    assert body["last_activity_on"] == date.today().isoformat()


def test_move_deadline_rights(client, world):
    switch_to(client, "cat")
    assert move(client, world).status_code == 403
    switch_to(client, "bob")
    assert move(client, world).status_code == 200
    switch_to(client, "kx")
    assert move(client, world, to_date="2026-12-04").status_code == 200
    assert len(detail(client, world)["deadline_log"]) == 2
    client.delete("/api/msop/session")
    assert move(client, world).status_code == 401


def test_move_deadline_unknown_project_404(client, world):
    response = client.post("/api/msop/projects/9999/deadline",
                           json={"to_date": "2026-12-01", "reason": "x"})
    assert (response.status_code, response.json()["detail"]) == (404, "No such project.")


def test_actual_end_correction_traced(client, world):
    url = f"/api/msop/projects/{world['project']}/actual-end"
    assert client.put(url, json={"actual_end": "2026-11-18"}).status_code == 200
    assert client.put(url, json={"actual_end": "2026-11-19"}).status_code == 200
    assert client.put(url, json={"actual_end": None}).status_code == 200
    rows = versions(world["project"], "actual_end")
    assert [(r["old_value"], r["new_value"], r["author"]) for r in rows] == [
        ("", "2026-11-18", "ann"), ("2026-11-18", "2026-11-19", "ann"),
        ("2026-11-19", "", "ann")]
    assert detail(client, world)["actual_end"] is None


def test_actual_end_makes_completed_and_rights(client, world):
    url = f"/api/msop/projects/{world['project']}/actual-end"
    assert client.put(url, json={"actual_end": "not a date"}).status_code == 422
    switch_to(client, "cat")
    assert client.put(url, json={"actual_end": "2026-11-18"}).status_code == 403
    switch_to(client, "bob")
    assert client.put(url, json={"actual_end": "2026-11-18"}).status_code == 200
    body = detail(client, world)
    assert body["status"] == "completed" and body["ended"] == "early"


def test_cancel_needs_date_and_reason(client, world):
    url = f"/api/msop/projects/{world['project']}/cancel"
    for body, field in (({"cancelled_on": "2026-10-20"}, "reason"),
                        ({"cancelled_on": "2026-10-20", "reason": " "}, "reason"),
                        ({"reason": "Budget cut"}, "cancelled_on"),
                        ({"cancelled_on": "nope", "reason": "Budget cut"}, "cancelled_on")):
        response = client.post(url, json=body)
        assert response.status_code == 422, body
        assert field in response.json()["detail"]
    assert detail(client, world)["cancelled_on"] is None
    ok = client.post(url, json={"cancelled_on": "2026-10-20", "reason": "Budget cut"})
    assert ok.status_code == 200, ok.text
    body = detail(client, world)
    assert (body["status"], body["cancel_reason"]) == ("cancelled", "Budget cut")
    switch_to(client, "cat")
    assert client.post(url, json={"cancelled_on": "2026-10-20",
                                  "reason": "x"}).status_code == 403


def test_reopen_recomputes_status(client, world, monkeypatch):
    from app import msop_store

    class Pinned(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 1)

    monkeypatch.setattr(msop_store, "date", Pinned)
    base = f"/api/msop/projects/{world['project']}"
    client.post(f"{base}/cancel", json={"cancelled_on": "2026-10-20", "reason": "Budget cut"})
    assert detail(client, world)["status"] == "cancelled"
    response = client.post(f"{base}/reopen")
    assert response.status_code == 200, response.text
    body = detail(client, world)
    assert body["cancelled_on"] is None and body["cancel_reason"] == ""
    assert body["status"] == "delayed"  # pinned today (2027-01-01) is past 2026-11-20
    assert [r["new_value"] for r in versions(world["project"], "cancelled_on")] == [
        "2026-10-20", ""]
    assert [r["new_value"] for r in versions(world["project"], "cancel_reason")] == [
        "Budget cut", ""]
    switch_to(client, "cat")
    assert client.post(f"{base}/reopen").status_code == 403


def test_milestone_with_no_date_counts_as_ahead(client, world):
    client.post(f"/api/projects/{world['project']}/milestones",
                json={"name": "Undated", "target_date": ""})
    assert detail(client, world)["milestone_bar"] == ["ahead"]


def test_detail_has_worked_out_values(client, world):
    switch_to(client, "kx")
    base = f"/api/msop/projects/{world['project']}"
    assert detail(client, world)["pct_met"] is None  # never 0%
    made = client.post(f"{base}/expectations", json={"text": "Tidy"}).json()
    client.post(f"{base}/expectations", json={"text": "Signed"})
    client.put(f"/api/msop/expectations/{made['id']}", json={"state": "met"})
    today = date.today()
    client.post(f"{base}/deadline", json={
        "to_date": (today + timedelta(days=10)).isoformat(), "reason": "Slip"})
    client.post(f"/api/projects/{world['project']}/milestones",
                json={"name": "Kickoff", "target_date": "2020-01-01"})
    body = detail(client, world)
    assert body["pct_met"] == 50
    assert body["status"] == "active"
    assert body["days_to_deadline"] == 10
    assert body["deadline_moves"]["count"] == 1
    assert body["archived"] is False and body["ended"] is None
    assert body["milestone_bar"] == ["late"]
