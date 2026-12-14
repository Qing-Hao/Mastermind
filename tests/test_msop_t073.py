"""T-073: Performance Tracking and People screens. Route tests for the two API
additions (years in the data, project counts), and source pins for the screen code
(node cannot run here). Fake people only."""

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    people = {"kx": make_person("kx", "KX Manager", is_manager=True),
              "root": make_person("root", "Root Admin", is_admin=True),
              "ann": make_person("ann", "Ann")}
    return people


def project(owner, name, start, end, account=None):
    return msop_store.create_project(name, owner["id"], start, end,
                                     account_name=account, at=date.today())


# --- API: the year picker reads the years in the data -----------------------------

def test_performance_lists_the_years_in_the_data_with_no_gaps(client, world):
    this_year = date.today().year
    project(world["ann"], "Old", f"{this_year - 3}-03-01", f"{this_year - 1}-06-30")
    sign_in(client, "kx")
    body = client.get("/api/msop/performance").json()
    assert body["years"] == list(range(this_year - 3, this_year + 1))
    assert body["year"] == this_year


def test_performance_years_always_include_this_year_even_with_no_projects(client, world):
    sign_in(client, "kx")
    assert client.get("/api/msop/performance").json()["years"] == [date.today().year]


def test_performance_years_leave_out_cancelled_projects(client, world):
    this_year = date.today().year
    gone = project(world["ann"], "Gone", f"{this_year - 5}-01-10", f"{this_year - 5}-02-10")
    msop_store.cancel_project(gone["id"], f"{this_year - 5}-01-20", "Fake reason", "kx",
                              date.today())
    sign_in(client, "kx")
    assert client.get("/api/msop/performance").json()["years"] == [this_year]


# --- API: "12 of 13 projects in 2026" ---------------------------------------------

def test_performance_counts_projects_in_the_year_against_every_live_project(client, world):
    """Decision 020: M is every project that is not Cancelled, in any year."""
    year = date.today().year
    project(world["ann"], "Alpha", f"{year}-01-05", f"{year}-02-05", account="Contoso")
    project(world["ann"], "Beta", f"{year}-01-06", f"{year}-02-06", account="Fabrikam")
    project(world["kx"], "Gamma", f"{year}-01-07", f"{year}-02-07", account="Contoso")
    old = project(world["ann"], "Old", f"{year - 3}-01-05", f"{year - 3}-02-05")
    msop_store.set_actual_end(old["id"], f"{year - 3}-02-01", "kx", date.today())
    sign_in(client, "kx")
    plain = client.get("/api/msop/performance").json()
    assert (plain["project_count"], plain["project_total"]) == (3, 4)
    narrowed = client.get("/api/msop/performance",
                          params={"accounts": ["Contoso"]}).json()
    assert (narrowed["project_count"], narrowed["project_total"]) == (2, 4)


def test_a_project_shared_by_two_people_is_counted_once(client, world):
    year = date.today().year
    shared = project(world["ann"], "Shared", f"{year}-01-05", f"{year}-02-05")
    msop_store.replace_assignments(shared["id"], [
        {"person_id": world["ann"]["id"], "role": "lead"},
        {"person_id": world["kx"]["id"], "role": "implementer"}], date.today())
    sign_in(client, "kx")
    body = client.get("/api/msop/performance").json()
    assert body["project_count"] == 1


# --- API: who may use the screens' routes -----------------------------------------

def test_a_non_manager_gets_no_numbers_and_no_years(client, world):
    project(world["ann"], "Alpha", "2026-01-05", "2026-02-05")
    sign_in(client, "ann")
    response = client.get("/api/msop/performance")
    assert response.status_code == 403
    assert "years" not in response.text and "rows" not in response.text
    assert client.get("/api/msop/performance.csv").status_code == 403


def test_people_changes_are_refused_for_everyone_but_the_admin(client, world):
    sign_in(client, "kx")
    made = client.post("/api/msop/people", json={
        "handle": "newbie", "display_name": "New Bie", "password": "fake-password-2"})
    assert made.status_code == 403 and made.json()["detail"] == "Only the admin can do this."
    target = world["ann"]["id"]
    assert client.put(f"/api/msop/people/{target}",
                      json={"disabled": True}).status_code == 403
    assert client.put(f"/api/msop/people/{target}",
                      json={"password": "fake-password-3"}).status_code == 403


def test_the_admin_sees_disabled_people_and_nobody_else_does(client, world):
    msop_store.set_disabled(world["ann"]["id"], True)
    sign_in(client, "kx")
    assert "ann" not in [p["handle"] for p in
                         client.get("/api/msop/people?include_disabled=true").json()]
    client.delete("/api/msop/session")
    sign_in(client, "root")
    listed = client.get("/api/msop/people?include_disabled=true").json()
    assert "ann" in [p["handle"] for p in listed]


def test_a_short_preset_password_is_refused_with_text_the_form_can_show(client, world):
    sign_in(client, "root")
    response = client.post("/api/msop/people", json={
        "handle": "newbie", "display_name": "New Bie", "password": "x"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("password:")


def test_no_people_response_carries_a_password_or_its_hash(client, world):
    sign_in(client, "root")
    made = client.post("/api/msop/people", json={
        "handle": "newbie", "display_name": "New Bie", "password": "fake-password-2"})
    assert made.status_code == 201
    reset = client.put(f"/api/msop/people/{made.json()['id']}",
                       json={"password": "fake-password-4"})
    listed = client.get("/api/msop/people?include_disabled=true")
    for response in (made, reset, listed):
        assert "fake-password" not in response.text
        assert "password_hash" not in response.text
        assert "$" not in response.text  # no hash text; has_password is only a flag


# --- screens: source pins ----------------------------------------------------------

def test_index_loads_the_two_new_screens_before_the_shell():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    order = [html.index(f'src="/static/{n}"') for n in
             ("msop_expectations.js", "msop_performance.js", "msop_people.js",
              "msop_shell.js")]
    assert order == sorted(order)


def test_performance_screen_never_calls_the_data_route_for_a_non_manager():
    """Remove the is_manager guard and the first API call moves before it."""
    text = js("msop_performance.js")
    mount = text[text.index("async function mount"):]
    guard = mount.index("is_manager")
    assert guard < mount.index("api(")
    assert "Performance Tracking is visible to supervisors only" in text
    before = mount[guard:mount.index("api(")]
    assert "locked(root)" in before and "return" in before


def test_the_shell_routes_performance_and_people_to_their_screens():
    text = js("msop_shell.js")
    assert "window.MSOP.performance.mount" in text
    assert "window.MSOP.settings.mount" in text         # People is Settings' first tab (decision 023)
    assert '"#/settings/people"' in text                # the old address still lands there
    assert "window.MSOP.people.mount" in js("msop_settings.js")
    assert "This screen comes in a later build step" not in text


def test_the_people_tab_is_for_the_admin_only_and_settings_for_staff():
    text = js("msop_shell.js")
    # Delete the filter and Settings shows for everyone: this line is the rule.
    assert "TABS.filter((tab) => !tab.staff || state.me.is_admin || state.me.is_manager)" in text
    assert "const tabs = TABS.filter((t) => !t.admin || me.is_admin)" in js("msop_settings.js")
    people = js("msop_people.js")
    mount = people[people.index("async function mount"):]
    assert mount.index("is_admin") < mount.index("api(")


@pytest.mark.parametrize("name", ["msop_performance.js", "msop_people.js"])
def test_new_screens_keep_the_house_rules(name):
    text = js(name)
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                   "eval(", "new Function", "console.", "localStorage", "sessionStorage"):
        assert banned not in text, f"{name} uses {banned}"
    assert not re.search(r"(?:https?:)?//[a-z0-9.-]+\.[a-z]{2,}", text, re.I)


def test_people_screen_never_keeps_a_password_after_it_is_sent():
    """The password inputs are cleared once sent, whether it worked or not; nothing is
    shown or stored."""
    text = js("msop_people.js")
    assert 'type: "password"' in text
    assert "textContent = password" not in text and "text: password" not in text
    assert "autocomplete" in text and "new-password" in text
    assert text.count('} finally {') >= 2
    assert text.count('password.input.value = "";') == 2


def test_performance_screen_uses_the_stale_ticket_and_the_shared_filters():
    text = js("msop_performance.js")
    load = text[text.index("async function load()"):text.index("function pickYear")]
    assert load.count("ticket !== latest") == 2 and "const ticket = ++latest;" in load
    assert "MSOP.filterDropdown" in text
    assert "/api/msop/performance.csv" in text
    assert "MSOP.day(" in text
