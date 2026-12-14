"""T-046: the T-045 findings and decision 017. Fake people only."""

import threading
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, msop_rules, msop_store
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
    """ann leads a project (5 Oct to 31 Dec 2026); bob is outside; kx manages."""
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    return {"project": project["id"], **people}


def switch_to(client, handle):
    client.delete("/api/msop/session")
    sign_in(client, handle)


def detail_url(world):
    return f"/api/msop/projects/{world['project']}"


def bare_project():
    """A project as QH's own create route used to leave it: no end, no Lead."""
    return db.create_project("Old row", "2026-12-01")


# --- I1: a blank or null start is refused ------------------------------------

@pytest.mark.parametrize("blank", ["", None])
def test_blank_start_on_our_project_edit_is_422(client, world, blank):
    response = client.put(detail_url(world), json={"start_date": blank})
    assert response.status_code == 422, response.text
    assert "start_date" in response.json()["detail"]
    assert db.get_project(world["project"])["start_date"] == "2026-10-05"


def test_project_page_never_500s_after_a_start_edit_attempt(client, world):
    for blank in ("", None):
        client.put(detail_url(world), json={"start_date": blank})
    assert client.get(detail_url(world)).status_code == 200


# --- I2: QH's create route is hidden; old rows are safe ----------------------

@pytest.mark.parametrize("handle", ["kx", "ann", "bob"])
def test_qh_create_route_is_404_for_everyone(client, world, handle):
    switch_to(client, handle)
    response = client.post("/api/projects", json={"name": "QH made",
                                                  "start_date": "2026-12-01"})
    assert response.status_code == 404


def test_qh_create_route_is_404_when_signed_out(client, world):
    client.delete("/api/msop/session")
    assert client.post("/api/projects", json={"name": "x"}).status_code == 404


def test_qh_project_reads_are_hidden_now(client, world):
    # Decision 021: our screens read /api/msop/projects, so QH's reads answer 404.
    assert client.get("/api/projects").status_code == 404
    assert client.get(f"/api/projects/{world['project']}").status_code == 404


def test_project_with_no_expected_end_reads_safely(client, world):
    old = bare_project()
    switch_to(client, "kx")
    response = client.get(f"/api/msop/projects/{old['id']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "active" or body["status"] == "not_started"
    assert body["days_to_deadline"] is None
    assert body["deadline_moves"] == {"count": 0, "days": 0}
    assert body["ended"] is None


def test_project_with_no_start_reads_safely(client, world):
    with db.connect() as connection:
        connection.execute("UPDATE project SET start_date = '' WHERE id = ?",
                           (world["project"],))
    assert client.get(detail_url(world)).status_code == 200


def test_deadline_move_on_project_with_no_expected_end_is_409_not_500(client, world):
    old = bare_project()
    switch_to(client, "kx")
    response = client.post(f"/api/msop/projects/{old['id']}/deadline",
                           json={"to_date": "2026-12-20", "reason": "x"})
    assert response.status_code == 409, response.text
    assert "expected_end" in response.json()["detail"]
    assert db.get_project(old["id"])["expected_end"] in (None, "")


def test_rules_tolerate_missing_dates():
    today = date(2026, 12, 4)
    bare = {"start_date": "", "expected_end": None, "first_expected_end": None,
            "actual_end": "", "cancelled_on": None}
    assert msop_rules.project_status(bare, today) == "active"
    assert msop_rules.days_to_deadline(bare, today) is None
    assert msop_rules.deadline_moves(bare, []) == {"count": 0, "days": 0}
    assert msop_rules.ended_early_or_late({**bare, "actual_end": "2026-12-01"}) is None
    assert msop_rules.is_archived({**bare, "actual_end": "junk"}, today) is False


# --- I3 / decision 017: actual end between start and today -------------------

def put_actual_end(client, world, value):
    return client.put(f"{detail_url(world)}/actual-end", json={"actual_end": value})


def test_actual_end_before_start_is_422(client, world):
    response = put_actual_end(client, world, "2025-11-18")
    assert response.status_code == 422
    assert "actual_end" in response.json()["detail"]
    assert db.get_project(world["project"])["actual_end"] in (None, "")


def test_actual_end_after_today_is_422(client, world):
    future = (date.today() + timedelta(days=1)).isoformat()
    response = put_actual_end(client, world, future)
    assert response.status_code == 422
    assert "actual_end" in response.json()["detail"]
    assert db.get_project(world["project"])["actual_end"] in (None, "")


def test_actual_end_on_start_day_and_on_today_are_accepted(client, world):
    assert put_actual_end(client, world, "2026-10-05").status_code == 200
    assert put_actual_end(client, world, date.today().isoformat()).status_code == 200


def test_actual_end_can_still_be_cleared(client, world):
    put_actual_end(client, world, "2026-10-06")
    assert put_actual_end(client, world, None).status_code == 200


# --- N1: the deadline move reads inside its transaction ----------------------

def test_two_moves_chain_their_from_dates(world, client):
    ann = msop_store.get_person_by_handle("ann") if hasattr(
        msop_store, "get_person_by_handle") else {"id": world["ann"]["id"]}
    errors = []

    def move(to_date):
        try:
            msop_store.move_deadline(world["project"], to_date, "slip", ann,
                                     at=date.today())
        except Exception as error:  # a refused move is fine, a crash is not
            errors.append(error)

    threads = [threading.Thread(target=move, args=(d,))
               for d in ("2027-01-10", "2027-01-20")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with db.connect() as connection:
        rows = [dict(r) for r in connection.execute(
            "SELECT from_date, to_date FROM end_date_change WHERE project_id = ?"
            " ORDER BY id", (world["project"],))]
    assert not [e for e in errors if not isinstance(e, msop_store.ProjectError)]
    assert rows[0]["from_date"] == "2026-12-31"
    for earlier, later in zip(rows, rows[1:]):
        assert later["from_date"] == earlier["to_date"]
    assert db.get_project(world["project"])["expected_end"] == rows[-1]["to_date"]


def test_move_deadline_reads_the_project_on_its_own_connection():
    import inspect
    source = inspect.getsource(msop_store.move_deadline)
    assert "db.get_project" not in source


# --- N2: no stale phase end ---------------------------------------------------

# --- N6: the project edit is one transaction ----------------------------------

def test_project_edit_failure_part_way_saves_nothing(client, world, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("disk full")
    monkeypatch.setattr(msop_store, "touch_activity", boom)
    plain = TestClient(app, raise_server_exceptions=False)
    sign_in(plain, "ann")
    msop_store.create_account("Fake Co")
    response = plain.put(detail_url(world), json={
        "name": "Renamed", "goal": "A new goal", "account_name": "Fake Co"})
    assert response.status_code == 500
    project = db.get_project(world["project"])
    assert project["name"] == "Fake rollout"
    assert project["goal"] != "A new goal"


# --- N7: a second cancel is refused --------------------------------------------

def test_cancelling_a_cancelled_project_is_409_and_keeps_the_first(client, world):
    url = f"{detail_url(world)}/cancel"
    assert client.post(url, json={"cancelled_on": "2026-10-20",
                                  "reason": "Budget cut"}).status_code == 200
    again = client.post(url, json={"cancelled_on": "2026-10-25", "reason": "Other"})
    assert again.status_code == 409, again.text
    project = db.get_project(world["project"])
    assert (project["cancelled_on"], project["cancel_reason"]) == (
        "2026-10-20", "Budget cut")


def test_cancel_after_reopen_works(client, world):
    url = detail_url(world)
    client.post(f"{url}/cancel", json={"cancelled_on": "2026-10-20", "reason": "A"})
    client.post(f"{url}/reopen")
    assert client.post(f"{url}/cancel", json={"cancelled_on": "2026-10-22",
                                              "reason": "B"}).status_code == 200
