"""Read APIs for the screens, and the CSVs (Task 10, decisions 005, 006, 010, 012).
Fake people only."""

import csv
import io
from datetime import date, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db, msop_rules, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

TODAY = date(2026, 12, 4)


def proj(**extra):
    base = {"id": 1, "name": "P", "start_date": "2026-10-05",
            "expected_end": "2026-12-31", "first_expected_end": "2026-12-31",
            "actual_end": None, "cancelled_on": None, "account": "Northwind",
            "expectations": []}
    return {**base, **extra}


# --- pure rules ----------------------------------------------------------------

def test_filters_or_within_and_between():
    project = proj(account="Northwind")           # active on TODAY
    ok = msop_rules.matches_filters
    assert ok(project, [1, 2], {"today": TODAY})  # empty lists: no filter
    assert ok(project, [1, 2], {"today": TODAY, "assignees": [2, 9]})   # OR within
    assert not ok(project, [1, 2], {"today": TODAY, "assignees": [8, 9]})
    assert ok(project, [1], {"today": TODAY, "statuses": ["delayed", "active"]})
    assert not ok(project, [1], {"today": TODAY, "statuses": ["delayed"]})
    both = {"today": TODAY, "assignees": [1], "statuses": ["active"],
            "accounts": ["Northwind", "Contoso"]}
    assert ok(project, [1], both)                                       # AND between
    assert not ok(project, [1], {**both, "accounts": ["Contoso"]})
    assert not ok(project, [5], both)


def test_archived_completed_hidden_unless_asked():
    old = proj(actual_end="2026-11-01")   # finished 33 days before TODAY
    assert not msop_rules.matches_filters(old, [], {"today": TODAY})
    assert msop_rules.matches_filters(old, [], {"today": TODAY, "show_old_completed": True})
    fresh = proj(actual_end="2026-11-30")
    assert msop_rules.matches_filters(fresh, [], {"today": TODAY})


def test_cancelled_left_out_of_stats_and_performance():
    projects = [proj(id=1),
                proj(id=2, expected_end="2026-11-20"),                      # delayed
                proj(id=3, expected_end="2026-12-10"),                      # due soon
                proj(id=4, actual_end="2026-11-30"),                        # completed
                proj(id=5, cancelled_on="2026-11-01", expected_end="2026-12-06")]
    assert msop_rules.stats(projects, TODAY) == {
        "projects": 4, "delayed": 1, "active": 2, "completed": 1,
        "due_within_2_weeks": 1}
    rows = [{"person": {"id": 1, "display_name": "Ann"},
             "projects": [proj(id=1, assignee_ids=[1]),
                          proj(id=5, cancelled_on="2026-11-01")]}]
    out = msop_rules.performance(rows, 2026, {}, TODAY)
    assert [p["id"] for p in out[0]["projects"]] == [1]


def test_stats_survive_missing_dates():
    broken = proj(start_date="", expected_end=None)
    assert msop_rules.stats([broken], TODAY)["projects"] == 1


def test_performance_year_overlap():
    straddle = proj(id=1, start_date="2026-11-02", expected_end="2027-02-26")
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": [straddle]}]
    assert len(msop_rules.performance(rows, 2026, {}, TODAY)[0]["projects"]) == 1
    assert len(msop_rules.performance(rows, 2027, {}, TODAY)[0]["projects"]) == 1
    assert msop_rules.performance(rows, 2025, {}, TODAY)[0]["projects"] == []
    assert msop_rules.performance(rows, 2028, {}, TODAY)[0]["projects"] == []


def test_performance_numbers():
    def done(pid, end, actual, account="Northwind"):
        return proj(id=pid, start_date="2026-03-02", expected_end=end,
                    actual_end=actual, account=account)
    items = [{"state": "met", "assessed_on": "2026-06-01"},
             {"state": "not_met", "assessed_on": "2026-06-01"},
             {"state": "met", "assessed_on": "2025-12-31"},   # a different year
             {"state": "not_assessed", "assessed_on": None}]
    projects = [done(1, "2026-06-30", "2026-06-30"),   # on time
                done(2, "2026-06-30", "2026-07-02", "Contoso"),   # late
                proj(id=3, start_date="2026-03-02", expected_end="2026-09-30",
                     account="Contoso", expectations=items)]
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": projects}]
    row = msop_rules.performance(rows, 2026, {}, TODAY)[0]
    assert row["accounts"] == ["Contoso", "Northwind"]
    assert (row["completed"], row["on_time"], row["pct_on_time"]) == (2, 1, 50)
    assert (row["assessed"], row["met"], row["pct_met"]) == (2, 1, 50)
    none = msop_rules.performance(
        [{"person": {"id": 2, "display_name": "Bob"}, "projects": []}], 2026, {}, TODAY)[0]
    assert none["pct_on_time"] is None and none["pct_met"] is None
    narrowed = msop_rules.performance(rows, 2026, {"accounts": ["Contoso"]}, TODAY)[0]
    assert len(narrowed["projects"]) == 2


# --- the routes ------------------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    return {"kx": make_person("kx", "KX Manager", is_manager=True),
            "ann": make_person("ann", "Ann"), "bob": make_person("bob", "Bob")}


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


def make(world, lead, name, start, end, account="", **later):
    """A project with dates given as day offsets from today."""
    project = msop_store.create_project(name, world[lead]["id"], day(start), day(end),
                                        account_name=account, at=date.today())
    if "actual_end" in later:
        msop_store.set_actual_end(project["id"], day(later["actual_end"]),
                                  "kx", date.today())
    if later.get("cancelled"):
        msop_store.cancel_project(project["id"], day(-1), "Fake reason",
                                  "kx", date.today())
    return project


@pytest.fixture
def five(world):
    return {
        "delayed": make(world, "ann", "Delayed one", -30, -5, "Northwind"),
        "active_late": make(world, "ann", "Active later", -10, 60, "Contoso"),
        "active_soon": make(world, "bob", "Active sooner", -10, 20, "Northwind"),
        "not_started": make(world, "bob", "Not yet", 5, 40),
        "completed": make(world, "ann", "Finished", -40, -10, "Contoso", actual_end=-2),
        "cancelled": make(world, "bob", "Dropped", -20, 30, cancelled=True),
    }


def as_user(client, handle):
    client.delete("/api/msop/session")
    assert sign_in(client, handle).status_code == 200


def rows_of(response):
    text = response.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))


def test_overview_groups_in_status_order(client, world, five):
    sign_in(client, "ann")
    body = client.get("/api/msop/overview").json()
    assert [g["status"] for g in body["groups"]] == [
        "delayed", "active", "not_started", "completed", "cancelled"]
    active = next(g for g in body["groups"] if g["status"] == "active")
    assert [p["name"] for p in active["projects"]] == ["Active sooner", "Active later"]
    assert body["stats"] == {"projects": 5, "delayed": 1, "active": 2,
                             "completed": 1, "due_within_2_weeks": 0}


def test_overview_filters_by_query_lists(client, world, five):
    sign_in(client, "ann")
    got = client.get("/api/msop/overview",
                     params={"statuses": ["active", "delayed"]}).json()
    assert [g["status"] for g in got["groups"]] == ["delayed", "active"]
    got = client.get("/api/msop/overview", params={
        "statuses": ["active", "delayed"], "accounts": ["Northwind"],
        "assignees": [world["bob"]["id"]]}).json()
    names = [p["name"] for g in got["groups"] for p in g["projects"]]
    assert names == ["Active sooner"]
    assert got["stats"]["projects"] == 5   # the stats do not follow the filters
    assert client.get("/api/msop/overview",
                      params={"statuses": ["bogus"]}).status_code == 422


def test_overview_hides_old_completed_by_default(client, world):
    make(world, "ann", "Long gone", -90, -40, actual_end=-30)
    sign_in(client, "ann")
    assert client.get("/api/msop/overview").json()["groups"] == []
    shown = client.get("/api/msop/overview", params={"show_old_completed": True}).json()
    assert [g["status"] for g in shown["groups"]] == ["completed"]


def test_csv_has_header_row(client, world, five):
    sign_in(client, "ann")
    response = client.get("/api/msop/overview.csv")
    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert "project-status.csv" in response.headers["content-disposition"]
    rows = rows_of(response)
    assert rows[0] == [
        "Project", "Status", "Account", "Owner", "Other assignees",
        "Expectations met", "Expectations total", "Expectations met %",
        "Expected end", "First expected end", "Times moved", "Actual end",
        "Cancelled on", "Cancel reason", "Blockers"]
    assert [r[0] for r in rows[1:]][:2] == ["Delayed one", "Active sooner"]
    assert rows[1][1] == "Delayed" and rows[1][10] == "0"
    kx = sign_in(client, "kx")
    assert kx.status_code == 200
    msop_store.create_expectation(five["delayed"]["id"], "Fake aim", "kx",
                                  date.today())
    header = rows_of(client.get("/api/msop/expectations.csv"))[0]
    assert header == ["Person", "Project", "Account", "Project status",
                      "Role on project", "Expectation", "Assessment",
                      "KX comment", "Assessed on"]
    header = rows_of(client.get("/api/msop/performance.csv?year=2026"))[0]
    assert header == ["Person", "Year", "Projects", "Accounts", "Projects completed",
                      "Completed on time", "% projects completed on time",
                      "Expectations assessed", "Expectations met",
                      "% expectations met"]


def test_csv_guards_formula_cells_and_never_holds_a_password_hash(client, world):
    project = make(world, "ann", "=HYPERLINK(1)", -5, 10, "+Account")
    msop_store.create_expectation(project["id"], "@SUM(A1)", "kx", date.today())
    sign_in(client, "kx")
    status = client.get("/api/msop/overview.csv")
    rows = rows_of(status)
    assert rows[1][0] == "'=HYPERLINK(1)" and rows[1][2] == "'+Account"
    expectations = client.get("/api/msop/expectations.csv")
    assert rows_of(expectations)[1][5] == "'@SUM(A1)"
    everything = (status.text + expectations.text + client.get(
        "/api/msop/performance.csv?year=2026").text + client.get(
        "/api/msop/performance?year=2026").text + client.get(
        "/api/msop/overview").text + client.get("/api/msop/expectations").text
        + client.get("/api/msop/gantt").text)
    assert "password_hash" not in everything and "fake-password-1" not in everything
    assert "scrypt" not in everything.lower() and "pbkdf2" not in everything.lower()


def test_performance_403_for_member_page_and_csv(client, world, five):
    for path in ("/api/msop/performance?year=2026", "/api/msop/performance.csv?year=2026"):
        assert client.get(path).status_code == 401
    sign_in(client, "ann")
    for path in ("/api/msop/performance?year=2026", "/api/msop/performance.csv?year=2026"):
        response = client.get(path)
        assert response.status_code == 403
        assert "Ann" not in response.text and "Delayed one" not in response.text
    as_user(client, "kx")
    got = client.get(f"/api/msop/performance?year={date.today().year}")
    assert got.status_code == 200
    by_name = {r["person"]["display_name"]: r for r in got.json()["rows"]}
    assert sorted(p["name"] for p in by_name["Ann"]["projects"]) == [
        "Active later", "Delayed one", "Finished"]
    assert "performance-tracking-2026.csv" in client.get(
        "/api/msop/performance.csv?year=2026").headers["content-disposition"]


def test_missing_dates_do_not_crash_any_view(client, world):
    project = make(world, "ann", "No dates", -5, 10)
    other = make(world, "ann", "No start", -5, 10)
    with db.connect() as connection:
        connection.execute(
            "UPDATE project SET start_date = '', expected_end = NULL,"
            " first_expected_end = NULL, last_activity_on = NULL WHERE id = ?",
            (project["id"],))
        connection.execute("UPDATE project SET start_date = '' WHERE id = ?",
                           (other["id"],))
        connection.execute(
            "INSERT INTO milestone (project_id, name, target_date) VALUES (?, 'm', '')",
            (project["id"],))
    msop_store.create_expectation(project["id"], "Aim", "kx", date.today())
    sign_in(client, "kx")
    for path in ("/api/msop/overview", "/api/msop/overview.csv", "/api/msop/gantt",
                 "/api/msop/expectations", "/api/msop/expectations.csv",
                 "/api/msop/performance", "/api/msop/performance.csv"):
        assert client.get(path).status_code == 200, path
    names = [p["name"] for g in client.get("/api/msop/overview").json()["groups"]
             for p in g["projects"]]
    assert "No dates" in names


def test_gantt_lanes_in_staircase_order_with_segments(client, world):
    first = make(world, "ann", "Zeta", -20, 10)
    make(world, "ann", "Alpha", -20, 5)
    make(world, "bob", "Early", -30, 15)
    msop_store.move_deadline(first["id"], day(25), "Bank asked for more",
                             world["ann"], date.today())
    sign_in(client, "ann")
    body = client.get("/api/msop/gantt", params={
        "from": day(-60), "to": day(60)}).json()
    assert [lane["name"] for lane in body["lanes"]] == ["Early", "Alpha", "Zeta"]
    zeta = body["lanes"][2]
    assert [(s["from"], s["to"]) for s in zeta["segments"]] == [
        (day(-20), day(10)), (day(10), day(25))]
    assert zeta["segments"][0]["reason"] is None
    assert zeta["segments"][1]["reason"] == "Bank asked for more"
    assert zeta["segments"][1]["moved_by"] == "Ann"
    assert zeta["actual_end"] is None and zeta["expected_end"] == day(25)
    assert body["stats"]["projects"] == 3
    assert client.get("/api/msop/gantt", params={"from": "nope"}).status_code == 422


def test_gantt_leaves_out_projects_outside_the_window(client, world):
    make(world, "ann", "Inside", -5, 5)
    make(world, "ann", "Past", -200, -150, actual_end=-150)
    sign_in(client, "ann")
    lanes = client.get("/api/msop/gantt", params={
        "from": day(-30), "to": day(30), "show_old_completed": True}).json()["lanes"]
    assert [lane["name"] for lane in lanes] == ["Inside"]


def test_expectations_grouped_by_person_then_project(client, world, five):
    for name, text in (("delayed", "Ship the thing"), ("delayed", "Train the team"),
                       ("active_soon", "Hit budget")):
        msop_store.create_expectation(five[name]["id"], text, "kx", date.today())
    sign_in(client, "ann")
    groups = client.get("/api/msop/expectations").json()["groups"]
    assert [g["person"]["display_name"] for g in groups] == ["Ann", "Bob"]
    ann_projects = [p for p in groups[0]["projects"] if p["name"] == "Delayed one"]
    assert [e["text"] for e in ann_projects[0]["expectations"]] == [
        "Ship the thing", "Train the team"]
    assert ann_projects[0]["role"] == "lead"
    only_bob = client.get("/api/msop/expectations", params={
        "assignees": [world["bob"]["id"]]}).json()["groups"]
    assert [g["person"]["display_name"] for g in only_bob] == ["Bob"]
    rows = rows_of(client.get("/api/msop/expectations.csv"))
    assert len(rows) == 1 + 3  # one row per expectation, none for empty projects


# --- T-071: Project Expectations, the 2 Dec parts "as before" -------------------

def _ann_expectations(client, world, five):
    for name in ("delayed", "active_late", "completed"):
        msop_store.create_expectation(five[name]["id"], f"E {name} 1", "kx", date.today())
        msop_store.create_expectation(five[name]["id"], f"E {name} 2", "kx", date.today())
    first = msop_store.project_rows(date.today())
    done = next(p for p in first if p["id"] == five["completed"]["id"])
    msop_store.update_expectation(done["expectations"][0]["id"], {"state": "met"},
                                  date.today(), "kx", date.today())
    sign_in(client, "ann")


def test_t071_projects_inside_a_person_follow_urgency_then_name(client, world, five):
    _ann_expectations(client, world, five)
    groups = client.get("/api/msop/expectations").json()["groups"]
    ann = next(g for g in groups if g["person"]["display_name"] == "Ann")
    assert [p["name"] for p in ann["projects"]] == ["Delayed one", "Active later", "Finished"]
    csv_rows = rows_of(client.get("/api/msop/expectations.csv"))[1:]
    ann_csv = [r[1] for r in csv_rows if r[0] == "Ann"]
    assert ann_csv[0] == "Delayed one" and ann_csv[-1] == "Finished"


def test_t071_the_projects_filter_keeps_only_the_ticked_projects(client, world, five):
    _ann_expectations(client, world, five)
    params = {"projects": [five["active_late"]["id"]]}
    groups = client.get("/api/msop/expectations", params=params).json()["groups"]
    names = {p["name"] for g in groups for p in g["projects"]}
    assert names == {"Active later"}
    csv_rows = rows_of(client.get("/api/msop/expectations.csv", params=params))[1:]
    assert {r[1] for r in csv_rows} == {"Active later"}


def test_t071_the_assessment_filter_keeps_matching_items_and_the_whole_project_summary(
        client, world, five):
    _ann_expectations(client, world, five)
    body = client.get("/api/msop/expectations", params={"states": ["met"]}).json()
    projects = [p for g in body["groups"] for p in g["projects"]]
    assert [p["name"] for p in projects] == ["Finished"]       # no other project has a met item
    assert [e["state"] for e in projects[0]["expectations"]] == ["met"]
    assert projects[0]["summary"] == {"met": 1, "total": 2}     # the whole project, not the filter
    todo = client.get("/api/msop/expectations",
                      params={"states": ["not_assessed"]}).json()["groups"]
    assert {p["name"] for g in todo for p in g["projects"]} == {
        "Delayed one", "Active later", "Finished"}
    rows = rows_of(client.get("/api/msop/expectations.csv", params={"states": ["met"]}))
    assert len(rows) == 1 + 1 and rows[1][6] == "Met"
    assert client.get("/api/msop/expectations",
                      params={"states": ["bogus"]}).status_code == 422


def test_t071_the_project_choices_ignore_the_project_and_assessment_filters(
        client, world, five):
    _ann_expectations(client, world, five)
    body = client.get("/api/msop/expectations", params={
        "projects": [five["delayed"]["id"]], "states": ["met"]}).json()
    names = [c["name"] for c in body["choices"]]
    assert "Delayed one" in names and "Active later" in names and "Finished" in names
    assert set(body["choices"][0]) == {"id", "name"}


# --- T-054: the T-053 findings and decision 018 ---------------------------------

def test_i1_an_expectation_assessed_after_the_project_ended_counts_in_its_own_year():
    p = proj(start_date="2026-10-01", expected_end="2026-12-20", actual_end="2026-12-18",
             expectations=[{"state": "met", "assessed_on": "2027-01-06"}])
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": [p]}]
    later = date(2027, 1, 10)
    assert msop_rules.performance(rows, 2027, {}, later)[0]["assessed"] == 1
    assert msop_rules.performance(rows, 2027, {}, later)[0]["pct_met"] == 100
    assert msop_rules.performance(rows, 2026, {}, later)[0]["assessed"] == 0


def test_i1_cancelled_and_filtered_projects_still_do_not_feed_assessed():
    item = [{"state": "met", "assessed_on": "2027-01-06"}]
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": [
        proj(id=1, start_date="2026-10-01", expected_end="2026-12-20",
             actual_end="2026-12-18", account="Contoso", expectations=item),
        proj(id=2, start_date="2026-10-01", expected_end="2026-12-20",
             cancelled_on="2026-12-01", expectations=item)]}]
    later = date(2027, 1, 10)
    assert msop_rules.performance(rows, 2027, {}, later)[0]["assessed"] == 1
    assert msop_rules.performance(
        rows, 2027, {"accounts": ["Northwind"]}, later)[0]["assessed"] == 0


def test_i2_a_delayed_project_counts_in_every_year_up_to_today():
    late = proj(start_date="2026-10-01", expected_end="2026-12-15")
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": [late]}]
    today = date(2027, 2, 1)
    assert len(msop_rules.performance(rows, 2027, {}, today)[0]["projects"]) == 1
    assert len(msop_rules.performance(rows, 2026, {}, today)[0]["projects"]) == 1
    assert msop_rules.performance(rows, 2028, {}, today)[0]["projects"] == []


def test_a_running_project_not_yet_late_still_ends_at_its_expected_end():
    on_track = proj(start_date="2026-10-01", expected_end="2026-12-31")
    rows = [{"person": {"id": 1, "display_name": "Ann"}, "projects": [on_track]}]
    assert msop_rules.performance(rows, 2027, {}, date(2026, 12, 20))[0]["projects"] == []


def test_n1_a_leaver_has_a_row_and_people_without_projects_do_not(client, world, five):
    make_person("cara", "Cara")               # an account, no projects
    msop_store.set_disabled(world["ann"]["id"], True)
    sign_in(client, "kx")
    names = [r["person"]["display_name"]
             for r in client.get(f"/api/msop/performance?year={date.today().year}"
                                 ).json()["rows"]]
    assert "Ann" in names and "Bob" in names
    assert "KX Manager" not in names and "Cara" not in names


def test_n1_a_person_only_on_other_years_projects_has_no_row(client, world):
    make(world, "ann", "Now", -5, 20)
    sign_in(client, "kx")
    names = [r["person"]["display_name"]
             for r in client.get(f"/api/msop/performance?year={date.today().year - 5}"
                                 ).json()["rows"]]
    assert names == []


def test_n2_a_year_out_of_range_is_422_not_500(client, world, five):
    sign_in(client, "kx")
    for path in ("/api/msop/performance", "/api/msop/performance.csv"):
        for year in (0, 1999, 10000):
            response = client.get(f"{path}?year={year}")
            assert response.status_code == 422, (path, year)
            assert "year" in response.text
        assert client.get(f"{path}?year=2026").status_code == 200


def test_n3_a_gantt_window_that_runs_backwards_is_422(client, world):
    sign_in(client, "ann")
    response = client.get("/api/msop/gantt?from=2027-01-01&to=2026-01-01")
    assert response.status_code == 422 and "to" in response.text
    assert client.get("/api/msop/gantt?from=2026-01-01&to=2026-01-01").status_code == 200


def test_n4_the_overview_splits_hidden_by_filters_from_hidden_by_the_toggle(client, world):
    make(world, "ann", "Live", -5, 20, "Northwind")
    make(world, "bob", "Other account", -5, 20, "Contoso")
    make(world, "ann", "Long gone", -90, -40, "Northwind", actual_end=-30)
    sign_in(client, "ann")
    body = client.get("/api/msop/overview").json()
    assert (body["shown"], body["hidden"]) == (2, 1)
    assert (body["hidden_by_filters"], body["hidden_old_completed"]) == (0, 1)
    body = client.get("/api/msop/overview", params={"accounts": ["Northwind"]}).json()
    assert (body["shown"], body["hidden_by_filters"], body["hidden_old_completed"]) == (1, 1, 1)
    body = client.get("/api/msop/overview", params={
        "accounts": ["Northwind"], "show_old_completed": True}).json()
    assert (body["shown"], body["hidden_by_filters"], body["hidden_old_completed"]) == (2, 1, 0)
    # an archived project the status filter already removes is counted once, as filtered
    body = client.get("/api/msop/overview", params={"statuses": ["active"]}).json()
    assert (body["hidden_by_filters"], body["hidden_old_completed"]) == (1, 0)


def test_n5_the_guard_covers_a_leading_tab_and_carriage_return():
    from app import msop_routes
    for bad in ("=1", "+1", "-1", "@x", "\tx", "\rx"):
        assert msop_routes._cell(bad) == "'" + bad
    assert msop_routes._cell("plain") == "plain" and msop_routes._cell(None) == ""


def test_n5_the_expectations_csv_prints_the_role_with_a_capital(client, world):
    project = make(world, "ann", "P", -5, 10)
    msop_store.create_expectation(project["id"], "Aim", "kx", date.today())
    sign_in(client, "ann")
    assert rows_of(client.get("/api/msop/expectations.csv"))[1][4] == "Lead"


def test_n6_gantt_bar_ends_for_delayed_completed_cancelled_and_running(client, world, five):
    sign_in(client, "ann")
    body = client.get("/api/msop/gantt", params={"from": day(-90), "to": day(90)}).json()
    ends = {lane["name"]: lane["bar_end"] for lane in body["lanes"]}
    assert ends["Delayed one"] == day(0)         # a late project runs to today
    assert ends["Finished"] == day(-2)           # actual end
    assert ends["Dropped"] == day(-1)            # cancelled date
    assert ends["Active later"] == day(60)       # expected end
    from_today = client.get("/api/msop/gantt", params={"from": day(0), "to": day(90)}).json()
    names = [lane["name"] for lane in from_today["lanes"]]
    assert "Delayed one" in names and "Finished" not in names
    tomorrow = client.get("/api/msop/gantt", params={"from": day(1), "to": day(90)}).json()
    assert "Delayed one" not in [lane["name"] for lane in tomorrow["lanes"]]


def test_n6_due_within_two_weeks_edges():
    def stats_for(**extra):
        return msop_rules.stats([proj(**extra)], TODAY)["due_within_2_weeks"]
    assert stats_for(expected_end="2026-12-04") == 1       # day 0
    assert stats_for(expected_end="2026-12-18") == 1       # day 14
    assert stats_for(expected_end="2026-12-19") == 0       # day 15
    assert stats_for(expected_end="2026-12-03") == 0       # yesterday: Delayed
    assert stats_for(start_date="2026-12-10", expected_end="2026-12-12") == 1  # not started


def test_n6_every_text_column_of_every_csv_is_guarded(client):
    kx = make_person("kx", "KX Manager", is_manager=True)
    world = {"kx": kx, "evil": make_person("evil", "=Evil Lead")}
    project = make(world, "evil", "-Proj", -5, 10, "+Acct")
    msop_store.update_project(project["id"], {"blocked_reason": "@blocked"}, date.today())
    item = msop_store.create_expectation(project["id"], "=text", "kx", date.today())
    msop_store.update_expectation(item["id"], {"state": "met", "kx_comment": "\tcomment"},
                                  date.today(), "kx", date.today())
    gone = make(world, "evil", "Gone", -5, 10)
    msop_store.cancel_project(gone["id"], day(-1), "=cancel reason", "kx", date.today())
    sign_in(client, "kx")
    seen = set()
    for path in ("/api/msop/overview.csv", "/api/msop/expectations.csv",
                 f"/api/msop/performance.csv?year={date.today().year}"):
        response = client.get(path)
        assert response.status_code == 200, path
        for row in rows_of(response)[1:]:
            for cell in row:
                assert cell[:1] not in ("=", "+", "-", "@", "\t", "\r"), (path, cell)
                seen.add(cell)
    for guarded in ("'=Evil Lead", "'-Proj", "'+Acct", "'@blocked", "'=text",
                    "'\tcomment", "'=cancel reason"):
        assert guarded in seen, guarded


def test_n6_an_empty_database_gives_empty_views_not_errors(client, world):
    sign_in(client, "kx")
    zero = {"projects": 0, "delayed": 0, "active": 0, "completed": 0,
            "due_within_2_weeks": 0}
    body = client.get("/api/msop/overview").json()
    assert body["groups"] == [] and body["stats"] == zero and body["shown"] == 0
    gantt = client.get("/api/msop/gantt").json()
    assert gantt["lanes"] == [] and gantt["stats"] == zero
    assert client.get("/api/msop/expectations").json()["groups"] == []
    assert client.get("/api/msop/performance").json()["rows"] == []
    for path in ("/api/msop/overview.csv", "/api/msop/expectations.csv",
                 "/api/msop/performance.csv"):
        response = client.get(path)
        assert response.status_code == 200 and len(rows_of(response)) == 1, path


def test_n1_a_free_text_role_keeps_its_case_in_the_csv(client, world):
    project = make(world, "ann", "P", -5, 10)
    msop_store.replace_assignments(
        project["id"], [{"person_id": world["ann"]["id"], "role": "lead"},
                        {"person_id": world["bob"]["id"], "role": "QA Engineer"}],
        date.today())
    msop_store.create_expectation(project["id"], "Aim", "kx", date.today())
    sign_in(client, "kx")
    roles = {r[0]: r[4] for r in rows_of(client.get("/api/msop/expectations.csv"))[1:]}
    assert roles == {"Ann": "Lead", "Bob": "QA Engineer"}


def test_n3_a_gantt_moved_on_is_the_local_date():
    from app import msop_routes
    stamp = "2026-11-10T23:30:00+00:00"  # 07:30 on the 11th at UTC+8
    project = {"start_date": "2026-10-01", "first_expected_end": "2026-11-01",
               "expected_end": "2026-12-01",
               "deadline_log": [{"from_date": "2026-11-01", "to_date": "2026-12-01",
                                 "reason": "x", "moved_by": "ann", "changed_at": stamp}]}
    moved = msop_routes._segments(project)[1]["moved_on"]
    assert moved == msop_rules.local_day(stamp).isoformat()
    # Zone-independent: the same stamp is the next day at UTC+8, whatever this server's zone.
    assert msop_rules.local_day(stamp, timezone(timedelta(hours=8))) == date(2026, 11, 11)


def test_n4_a_filter_never_removes_a_persons_row(client, world, five):
    sign_in(client, "kx")
    year = date.today().year
    plain = client.get(f"/api/msop/performance?year={year}").json()["rows"]
    filtered = client.get(
        f"/api/msop/performance?year={year}&statuses=completed").json()["rows"]
    assert [r["person"]["display_name"] for r in filtered] == [
        r["person"]["display_name"] for r in plain]
    assert len(plain) >= 2


def test_t068_gantt_lane_carries_its_expectations_for_the_marker_list(client, world):
    project = make(world, "ann", "With items", -10, 20)
    first = msop_store.create_expectation(project["id"], "Weekly report", "kx", at=date.today())
    msop_store.update_expectation(first["id"], {"state": "met"}, date.today(), "kx",
                                  at=date.today())
    make(world, "ann", "Bare", -10, 20)
    sign_in(client, "ann")
    lanes = {lane["name"]: lane for lane in client.get("/api/msop/gantt", params={
        "from": day(-60), "to": day(60)}).json()["lanes"]}
    items = lanes["With items"]["expectations"]
    assert [(e["text"], e["state"]) for e in items] == [("Weekly report", "met")]
    assert lanes["Bare"]["expectations"] == []
