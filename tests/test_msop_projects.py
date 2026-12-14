"""Create project, Lead and assignees, account and stakeholders (Task 4). Fake people only."""

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import make_person, sign_in


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def people(client):
    return {"kx": make_person("kx", is_manager=True),
            "ann": make_person("ann"), "bob": make_person("bob")}


def body(lead_id, **extra):
    base = {"name": "Fake rollout", "lead_id": lead_id,
            "start_date": "2026-01-05", "expected_end": "2026-03-01"}
    base.update(extra)
    return base


def assignments(project_id):
    with db.connect() as connection:
        return [(r["person_id"], r["role"]) for r in connection.execute(
            "SELECT person_id, role FROM project_assignment WHERE project_id = ?"
            " ORDER BY id", (project_id,))]


def account_count():
    with db.connect() as connection:
        return connection.execute("SELECT COUNT(*) FROM account").fetchone()[0]


def test_member_creates_project_as_lead(client, people):
    sign_in(client, "ann")
    response = client.post("/api/msop/projects", json=body(people["ann"]["id"]))
    assert response.status_code == 201, response.text
    project = response.json()
    assert project["stage"] == "active"
    assert project["first_expected_end"] == project["expected_end"] == "2026-03-01"
    assert assignments(project["id"]) == [(people["ann"]["id"], "lead")]
    assert project["last_activity_on"]


def test_member_cannot_make_someone_else_lead(client, people):
    sign_in(client, "ann")
    response = client.post("/api/msop/projects", json=body(people["bob"]["id"]))
    assert response.status_code == 403
    assert db.list_projects() == []


def test_manager_assigns_any_lead(client, people):
    sign_in(client, "kx")
    response = client.post("/api/msop/projects", json=body(people["bob"]["id"]))
    assert response.status_code == 201
    assert assignments(response.json()["id"]) == [(people["bob"]["id"], "lead")]


@pytest.mark.parametrize("field", ["name", "lead_id", "start_date", "expected_end"])
def test_required_fields(client, people, field):
    sign_in(client, "kx")
    payload = body(people["ann"]["id"])
    del payload[field]
    response = client.post("/api/msop/projects", json=payload)
    assert response.status_code == 422
    assert field in response.json()["detail"]
    blank = body(people["ann"]["id"], **{field: ""} if field != "lead_id" else {})
    if field != "lead_id":
        assert client.post("/api/msop/projects", json=blank).status_code == 422


def test_expected_end_before_start_422(client, people):
    sign_in(client, "kx")
    response = client.post("/api/msop/projects", json=body(
        people["ann"]["id"], start_date="2026-03-01", expected_end="2026-02-01"))
    assert response.status_code == 422
    assert "expected_end" in response.json()["detail"]
    assert db.list_projects() == []


def test_an_account_from_the_list_is_reused_ignoring_case(client, people):
    sign_in(client, "kx")
    msop_store.create_account("ABMB")
    first = client.post("/api/msop/projects",
                        json=body(people["ann"]["id"], account_name="ABMB")).json()
    second = client.post("/api/msop/projects",
                         json=body(people["ann"]["id"], account_name="abmb")).json()
    assert account_count() == 1
    assert first["account_id"] == second["account_id"] is not None


def test_blank_account_is_general(client, people):
    sign_in(client, "kx")
    project = client.post("/api/msop/projects",
                          json=body(people["ann"]["id"], account_name="  ")).json()
    assert project["account_id"] is None
    assert account_count() == 0


def make_project(client, lead, **extra):
    return client.post("/api/msop/projects", json=body(lead["id"], **extra)).json()


def test_swap_lead_in_one_request(client, people):
    sign_in(client, "kx")
    project = make_project(client, people["ann"])
    ann, bob = people["ann"]["id"], people["bob"]["id"]
    # Bob joins as a member first.
    assert client.put(f"/api/msop/projects/{project['id']}/assignments", json={
        "assignments": [{"person_id": ann, "role": "lead"},
                        {"person_id": bob, "role": "implementer"}]}).status_code == 200
    response = client.put(f"/api/msop/projects/{project['id']}/assignments", json={
        "assignments": [{"person_id": bob, "role": "lead"},
                        {"person_id": ann, "role": "implementer"}]})
    assert response.status_code == 200, response.text
    rows = assignments(project["id"])
    assert sorted(rows) == sorted([(bob, "lead"), (ann, "implementer")])
    assert [r for r in rows if r[1] == "lead"] == [(bob, "lead")]


def test_cannot_remove_only_lead(client, people):
    sign_in(client, "kx")
    project = make_project(client, people["ann"])
    ann, bob = people["ann"]["id"], people["bob"]["id"]
    url = f"/api/msop/projects/{project['id']}/assignments"
    assert client.put(url, json={"assignments": [
        {"person_id": ann, "role": "implementer"}]}).status_code == 409
    assert client.put(url, json={"assignments": []}).status_code == 409
    assert client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}, {"person_id": bob, "role": "lead"}]}
    ).status_code == 409
    assert assignments(project["id"]) == [(ann, "lead")]


def test_cannot_assign_disabled_or_accountless_person(client, people):
    sign_in(client, "kx")
    project = make_project(client, people["ann"])
    gone = make_person("gone")
    msop_store.set_disabled(gone["id"], True)
    with db.connect() as connection:
        cursor = connection.execute(
            "INSERT INTO person (handle, display_name) VALUES ('noacct', 'No Account')")
        accountless = cursor.lastrowid
    url = f"/api/msop/projects/{project['id']}/assignments"
    for person_id in (gone["id"], accountless):
        response = client.put(url, json={"assignments": [
            {"person_id": people["ann"]["id"], "role": "lead"},
            {"person_id": person_id, "role": "implementer"}]})
        assert response.status_code == 422, response.text
    assert client.post("/api/msop/projects",
                       json=body(gone["id"])).status_code == 422
    assert assignments(project["id"]) == [(people["ann"]["id"], "lead")]


def test_stakeholder_suggestions_same_account(client, people):
    sign_in(client, "kx")
    for listed in ("ABMB", "Other Bank"):
        msop_store.create_account(listed)
    x = make_project(client, people["ann"], account_name="ABMB")
    y = make_project(client, people["ann"], account_name="abmb")
    z = make_project(client, people["ann"], account_name="Other Bank")
    assert client.put(f"/api/msop/projects/{x['id']}/stakeholders",
                      json={"names": ["Finance team", "Ops"]}).status_code == 200
    assert client.put(f"/api/msop/projects/{z['id']}/stakeholders",
                      json={"names": ["Legal"]}).status_code == 200
    suggestions = client.get(f"/api/msop/stakeholders?project_id={y['id']}").json()
    assert suggestions == ["Finance team", "Ops"]


def test_stakeholder_suggestions_no_account_uses_no_account(client, people):
    sign_in(client, "kx")
    a = make_project(client, people["ann"])
    b = make_project(client, people["ann"])
    msop_store.create_account("ABMB")
    c = make_project(client, people["ann"], account_name="ABMB")
    client.put(f"/api/msop/projects/{a['id']}/stakeholders", json={"names": ["Admin"]})
    client.put(f"/api/msop/projects/{c['id']}/stakeholders", json={"names": ["Finance"]})
    assert client.get(f"/api/msop/stakeholders?project_id={b['id']}").json() == ["Admin"]


def test_accounts_prefix_search_case_insensitive(client, people):
    sign_in(client, "kx")
    for listed in ("ABMB", "Acme", "Zed"):
        msop_store.create_account(listed)
    make_project(client, people["ann"], account_name="ABMB")
    make_project(client, people["ann"], account_name="Acme")
    make_project(client, people["ann"], account_name="Zed")
    names = client.get("/api/msop/accounts?q=ab").json()
    assert names == ["ABMB"]
    assert client.get("/api/msop/accounts?q=A").json() == ["ABMB", "Acme"]


def test_replace_stakeholders_dedupes_and_replaces(client, people):
    sign_in(client, "kx")
    p = make_project(client, people["ann"])
    url = f"/api/msop/projects/{p['id']}/stakeholders"
    client.put(url, json={"names": ["A team", "a team", " B team ", ""]})
    assert msop_store.get_stakeholders(p["id"]) == ["A team", "B team"]
    client.put(url, json={"names": ["C"]})
    assert msop_store.get_stakeholders(p["id"]) == ["C"]


def test_update_details_does_not_change_expected_end(client, people):
    sign_in(client, "ann")
    msop_store.create_account("ABMB")
    p = make_project(client, people["ann"])
    response = client.put(f"/api/msop/projects/{p['id']}", json={
        "name": "Renamed", "goal": "G",
        "account_name": "ABMB", "start_date": "2026-01-06",
        "blocked_reason": "Waiting", "expected_end": "2027-01-01"})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated["name"], updated["goal"], updated["blocked_reason"],
            updated["start_date"]) == ("Renamed", "G", "Waiting", "2026-01-06")
    assert updated["account_id"] is not None
    assert updated["expected_end"] == "2026-03-01"
    assert updated["last_activity_on"]


def test_update_start_after_expected_end_422(client, people):
    sign_in(client, "ann")
    p = make_project(client, people["ann"])
    assert client.put(f"/api/msop/projects/{p['id']}",
                      json={"start_date": "2026-06-01"}).status_code == 422


def test_non_assignee_is_refused_on_every_project_write(client, people):
    sign_in(client, "kx")
    p = make_project(client, people["ann"])
    client.delete("/api/msop/session")
    sign_in(client, "bob")
    pid = p["id"]
    ann = people["ann"]["id"]
    for method, path, payload in (
            ("PUT", f"/api/msop/projects/{pid}", {"name": "Hacked"}),
            ("PUT", f"/api/msop/projects/{pid}/assignments",
             {"assignments": [{"person_id": people["bob"]["id"], "role": "lead"}]}),
            ("PUT", f"/api/msop/projects/{pid}/stakeholders", {"names": ["X"]})):
        response = client.request(method, path, json=payload)
        assert response.status_code == 403, (path, response.text)
    assert db.get_project(pid)["name"] == "Fake rollout"
    assert assignments(pid) == [(ann, "lead")]
    assert msop_store.get_stakeholders(pid) == []


def test_unknown_project_404(client, people):
    sign_in(client, "kx")
    assert client.put("/api/msop/projects/9999", json={"name": "x"}).status_code == 404
    assert client.put("/api/msop/projects/9999/stakeholders",
                      json={"names": []}).status_code == 404


# --- decision 015: only the Lead and KX change the people list ---------------

def _people_list_project(client, people):
    """ann leads; bob is an implementer; cat is outside. kx makes it."""
    sign_in(client, "kx")
    project = make_project(client, people["ann"])
    url = f"/api/msop/projects/{project['id']}/assignments"
    assert client.put(url, json={"assignments": [
        {"person_id": people["ann"]["id"], "role": "lead"},
        {"person_id": people["bob"]["id"], "role": "implementer"}]}).status_code == 200
    client.delete("/api/msop/session")
    return project["id"], url


def test_non_lead_assignee_cannot_change_people_list(client, people):
    pid, url = _people_list_project(client, people)
    before = assignments(pid)
    sign_in(client, "bob")
    response = client.put(url, json={"assignments": [
        {"person_id": people["bob"]["id"], "role": "lead"}]})
    assert response.status_code == 403, response.text
    assert assignments(pid) == before


def test_lead_can_change_people_list(client, people):
    pid, url = _people_list_project(client, people)
    sign_in(client, "ann")
    response = client.put(url, json={"assignments": [
        {"person_id": people["ann"]["id"], "role": "lead"}]})
    assert response.status_code == 200, response.text
    assert assignments(pid) == [(people["ann"]["id"], "lead")]


def test_manager_can_change_people_list_without_being_on_project(client, people):
    pid, url = _people_list_project(client, people)
    sign_in(client, "kx")
    response = client.put(url, json={"assignments": [
        {"person_id": people["bob"]["id"], "role": "lead"}]})
    assert response.status_code == 200, response.text
    assert assignments(pid) == [(people["bob"]["id"], "lead")]


def test_old_lead_loses_people_list_right_after_handover(client, people):
    pid, url = _people_list_project(client, people)
    ann, bob = people["ann"]["id"], people["bob"]["id"]
    sign_in(client, "ann")
    assert client.put(url, json={"assignments": [
        {"person_id": bob, "role": "lead"},
        {"person_id": ann, "role": "implementer"}]}).status_code == 200
    response = client.put(url, json={"assignments": [
        {"person_id": ann, "role": "lead"}]})
    assert response.status_code == 403, response.text
    assert sorted(assignments(pid)) == sorted([(bob, "lead"), (ann, "implementer")])
