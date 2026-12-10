"""The bell (Task 9, decisions 010, 012, 017): conditions, raising, per-person read.
Fake people only."""

from datetime import date, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db, msop_routes, msop_rules, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

# --- pure conditions -----------------------------------------------------------

BASE = {"id": 7, "start_date": "2026-10-05", "expected_end": "2026-11-20",
        "actual_end": None, "cancelled_on": None, "last_activity_on": "2026-11-20"}


def kinds(conditions):
    return sorted(c["kind"] for c in conditions)


def test_working_days_skips_weekend():
    assert msop_rules.working_days_between(date(2026, 11, 27), date(2026, 12, 4)) == 5
    assert msop_rules.working_days_between(date(2026, 11, 27), date(2026, 11, 29)) == 0
    assert msop_rules.working_days_between(date(2026, 12, 4), date(2026, 11, 27)) == 0


def test_delayed_condition_key_carries_the_expected_end():
    found = msop_rules.alert_conditions(BASE, [], [], date(2026, 11, 23))
    delayed = [c for c in found if c["kind"] == "delayed"]
    assert [c["dedupe_key"] for c in delayed] == ["delayed:7:2026-11-20"]
    assert delayed[0]["project_id"] == 7


def test_no_activity_after_5_working_days():
    project = {**BASE, "expected_end": "2026-12-31", "last_activity_on": "2026-11-27"}
    assert "no_activity" not in kinds(
        msop_rules.alert_conditions(project, [], [], date(2026, 12, 3)))  # 4 days
    found = msop_rules.alert_conditions(project, [], [], date(2026, 12, 4))  # 5 days
    assert [c["dedupe_key"] for c in found if c["kind"] == "no_activity"] == [
        "no_activity:7:2026-11-27"]


def test_no_activity_counts_working_days_from_a_weekend_last_activity():
    project = {**BASE, "expected_end": "2026-12-31", "last_activity_on": "2026-11-28"}  # Sat
    # Mon 30 Nov to Fri 4 Dec are the 5 working days after a Saturday.
    assert "no_activity" not in kinds(
        msop_rules.alert_conditions(project, [], [], date(2026, 12, 3)))
    assert "no_activity" in kinds(
        msop_rules.alert_conditions(project, [], [], date(2026, 12, 4)))


def test_working_days_from_a_friday_over_the_weekend_to_monday_is_one():
    assert msop_rules.working_days_between(date(2026, 11, 27), date(2026, 11, 30)) == 1
    assert msop_rules.working_days_between(date(2026, 11, 29), date(2026, 11, 30)) == 1


def test_no_activity_is_quiet_on_a_project_starting_on_a_monday_until_5_days_pass():
    project = {**BASE, "start_date": "2026-11-30", "expected_end": "2026-12-31",
               "last_activity_on": None}
    assert "no_activity" not in kinds(
        msop_rules.alert_conditions(project, [], [], date(2026, 12, 4)))


def test_no_activity_not_for_a_project_that_has_not_started():
    project = {**BASE, "start_date": "2027-01-04", "expected_end": "2027-03-01",
               "last_activity_on": "2026-11-02"}
    assert kinds(msop_rules.alert_conditions(project, [], [], date(2026, 12, 4))) == []


def test_a_late_milestone_raises_milestone_late_but_does_not_delay():
    project = {**BASE, "expected_end": "2026-12-31"}
    milestones = [{"id": 3, "target_date": "2026-11-10", "achieved": 0},
                  {"id": 4, "target_date": "2026-11-10", "achieved": 1},
                  {"id": 5, "target_date": "2026-12-20", "achieved": 0}]
    today = date(2026, 11, 20)
    found = msop_rules.alert_conditions(project, milestones, [], today)
    assert [c["dedupe_key"] for c in found if c["kind"] == "milestone_late"] == [
        "milestone_late:3:2026-11-10"]
    assert [c["milestone_id"] for c in found if c["kind"] == "milestone_late"] == [3]
    assert msop_rules.project_status(project, today) == "active"
    assert "delayed" not in kinds(found)


def test_milestone_late_not_for_cancelled():
    milestones = [{"id": 3, "target_date": "2026-11-10", "achieved": 0}]
    for extra in ({"cancelled_on": "2026-11-12"}, {"actual_end": "2026-11-12"}):
        project = {**BASE, "expected_end": "2026-12-31", **extra}
        assert kinds(msop_rules.alert_conditions(
            project, milestones, [], date(2026, 11, 20))) == []


def test_ended_projects_raise_only_end_moved_for_changes_before_the_end():
    changes = [{"id": 1, "changed_at": "2026-11-01T09:00:00"},
               {"id": 2, "changed_at": "2026-11-15T09:00:00"}]
    project = {**BASE, "cancelled_on": "2026-11-10", "last_activity_on": "2026-10-01"}
    found = msop_rules.alert_conditions(project, [], changes, date(2026, 12, 4))
    assert [c["dedupe_key"] for c in found] == ["end_moved:1"]
    assert found[0]["end_date_change_id"] == 1


def test_missing_dates_do_not_crash():
    project = {"id": 9, "start_date": None, "expected_end": None, "actual_end": None,
               "cancelled_on": None, "last_activity_on": None}
    milestones = [{"id": 1, "target_date": "", "achieved": 0},
                  {"id": 2, "target_date": "garbage", "achieved": 0}]
    assert msop_rules.alert_conditions(project, milestones, [], date(2026, 12, 4)) == []


# --- store and routes ----------------------------------------------------------

@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    people = {"kx": make_person("kx", is_manager=True), "ann": make_person("ann"),
              "bob": make_person("bob"), "cat": make_person("cat")}
    return people


def project_for(people, lead, name="Fake rollout", end="2026-12-31", at=date(2026, 11, 2)):
    return msop_store.create_project(name, people[lead]["id"], "2026-10-05", end, at=at)


def alert_rows():
    with db.connect() as connection:
        return [dict(r) for r in connection.execute("SELECT * FROM alert ORDER BY id")]


def test_delayed_alert_and_new_alert_after_second_slip(world):
    project = project_for(world, "ann", end="2026-12-31")
    msop_store.refresh_alerts(date(2027, 1, 4))
    assert [r["dedupe_key"] for r in alert_rows() if r["kind"] == "delayed"] == [
        f"delayed:{project['id']}:2026-12-31"]
    for to_date in ("2027-01-02", "2027-01-03"):
        msop_store.move_deadline(project["id"], to_date, "slipped", world["ann"],
                                 date(2027, 1, 4))
        msop_store.refresh_alerts(date(2027, 1, 4))
    delayed = [r for r in alert_rows() if r["kind"] == "delayed"]
    assert [r["dedupe_key"] for r in delayed] == [
        f"delayed:{project['id']}:2026-12-31",
        f"delayed:{project['id']}:2027-01-02",
        f"delayed:{project['id']}:2027-01-03"]
    assert [bool(r["resolved_on"]) for r in delayed] == [True, True, False]
    open_delayed = [a for a in msop_store.alerts_for(world["ann"], date(2027, 1, 4))
                    if a["kind"] == "delayed"]
    assert len(open_delayed) == 1


def test_refresh_twice_raises_each_alert_once(world):
    project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    first = alert_rows()
    msop_store.refresh_alerts(date(2026, 11, 24))
    assert alert_rows() == first


def test_an_alert_resolves_when_its_condition_goes(world):
    project = project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    msop_store.set_actual_end(project["id"], "2026-11-22", "ann", date(2026, 11, 23))
    msop_store.refresh_alerts(date(2026, 11, 24))
    delayed = [r for r in alert_rows() if r["kind"] == "delayed"]
    assert delayed[0]["resolved_on"] == "2026-11-24"
    assert msop_store.alerts_for(world["kx"], date(2026, 11, 24)) == []


def test_a_condition_that_comes_back_reopens_its_alert(world):
    project = project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    msop_store.set_actual_end(project["id"], "2026-11-22", "ann", date(2026, 11, 23))
    msop_store.refresh_alerts(date(2026, 11, 24))
    msop_store.set_actual_end(project["id"], None, "ann", date(2026, 11, 24))
    msop_store.refresh_alerts(date(2026, 11, 25))
    delayed = [r for r in alert_rows() if r["kind"] == "delayed"]
    assert len(delayed) == 1 and delayed[0]["resolved_on"] is None


def test_old_resolved_alerts_are_pruned_after_90_days(world):
    project = project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    msop_store.set_actual_end(project["id"], "2026-11-22", "ann", date(2026, 11, 23))
    msop_store.refresh_alerts(date(2026, 11, 24))  # resolved 2026-11-24
    msop_store.refresh_alerts(date(2026, 11, 24) + timedelta(days=90))
    assert [r for r in alert_rows() if r["kind"] == "delayed"]  # 90 days: kept
    msop_store.refresh_alerts(date(2026, 11, 24) + timedelta(days=91))
    assert [r for r in alert_rows() if r["kind"] == "delayed"] == []


def test_refresh_survives_a_project_with_missing_dates(world):
    project = project_for(world, "ann")
    with db.connect() as connection:
        connection.execute(
            "UPDATE project SET start_date = '', expected_end = NULL,"
            " last_activity_on = NULL WHERE id = ?", (project["id"],))
        connection.execute(
            "INSERT INTO milestone (project_id, name, target_date) VALUES (?, 'm', '')",
            (project["id"],))
    msop_store.refresh_alerts(date(2026, 12, 4))
    assert alert_rows() == []


def test_member_sees_only_own_projects_manager_sees_all(world):
    mine = project_for(world, "ann", "Ann's", end="2026-11-20")
    theirs = project_for(world, "bob", "Bob's", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    today = date(2026, 11, 23)
    assert {a["project_id"] for a in msop_store.alerts_for(world["ann"], today)} == {
        mine["id"]}
    assert {a["project_id"] for a in msop_store.alerts_for(world["cat"], today)} == set()
    assert {a["project_id"] for a in msop_store.alerts_for(world["kx"], today)} == {
        mine["id"], theirs["id"]}


def test_read_is_per_person(client, world):
    project = project_for(world, "ann", end="2026-11-20")
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO project_assignment (project_id, person_id, role)"
            " VALUES (?, ?, 'implementer')", (project["id"], world["bob"]["id"]))
    sign_in(client, "ann")
    alerts = client.get("/api/msop/alerts").json()
    assert alerts and all(a["read"] is False for a in alerts)
    assert client.post(f"/api/msop/alerts/{alerts[0]['id']}/read").status_code == 200
    assert client.get("/api/msop/alerts").json()[0]["read"] is True
    client.delete("/api/msop/session")
    sign_in(client, "bob")
    assert client.get("/api/msop/alerts").json()[0]["read"] is False


def test_signed_out_is_refused(client, world):
    assert client.get("/api/msop/alerts").status_code == 401
    assert client.post("/api/msop/alerts/1/read").status_code == 401


def test_cannot_mark_read_an_alert_you_cannot_see(client, world):
    project_for(world, "bob", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    alert_id = alert_rows()[0]["id"]
    sign_in(client, "cat")
    assert client.post(f"/api/msop/alerts/{alert_id}/read").status_code == 404
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM alert_read").fetchone()[0] == 0
    assert client.post("/api/msop/alerts/9999/read").status_code == 404


def test_the_alerts_route_refreshes_with_the_local_date(client, world, monkeypatch):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return cls(2031, 3, 4)

    monkeypatch.setattr(msop_routes, "date", FakeDate)
    project_for(world, "ann", end="2026-11-20")
    sign_in(client, "ann")
    found = client.get("/api/msop/alerts").json()
    assert "delayed" in {a["kind"] for a in found}
    assert {r["raised_on"] for r in alert_rows()} == {"2031-03-04"}


# --- T-052 fixes -----------------------------------------------------------------

def cancel_after_a_move(world):
    project = project_for(world, "ann", end="2026-12-31")
    msop_store.move_deadline(project["id"], "2027-01-15", "x", world["ann"],
                             date(2026, 12, 1))
    msop_store.cancel_project(project["id"], date.today().isoformat(), "stopped", "ann",
                              date(2026, 12, 2))
    return project


def test_i1_a_cancelled_project_is_not_in_the_bell_for_anyone(client, world, monkeypatch):
    class FakeDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 3)

    monkeypatch.setattr(msop_routes, "date", FakeDate)  # inside the 30 days
    project = cancel_after_a_move(world)
    msop_store.refresh_alerts(date(2026, 12, 3))
    assert alert_rows()  # still remembered, so a reopen brings it back
    for who in ("kx", "ann"):
        assert msop_store.alerts_for(world[who], date(2026, 12, 3)) == []
        sign_in(client, who)
        assert client.get("/api/msop/alerts").json() == []
        client.delete("/api/msop/session")
    sign_in(client, "ann")
    assert client.post(f"/api/msop/alerts/{alert_rows()[0]['id']}/read").status_code == 404
    msop_store.reopen_project(project["id"], "ann", date(2026, 12, 3))
    assert [a["kind"] for a in msop_store.alerts_for(world["kx"], date(2026, 12, 3))
            ] == ["end_moved"]


def end_moved_raised(world, on=date(2026, 12, 1)):
    project = project_for(world, "ann", end="2026-12-31")
    msop_store.move_deadline(project["id"], "2027-01-15", "vendor late", world["ann"], on)
    msop_store.refresh_alerts(on)
    return project


def test_end_moved_is_shown_for_30_days_and_not_on_day_31(world):
    end_moved_raised(world)
    raised = date(2026, 12, 1)
    for who in ("kx", "ann"):
        assert [a["kind"] for a in msop_store.alerts_for(
            world[who], raised + timedelta(days=30))] == ["end_moved"]
        assert msop_store.alerts_for(world[who], raised + timedelta(days=31)) == []


def test_end_moved_past_30_days_cannot_be_marked_read(world):
    end_moved_raised(world)
    alert = alert_rows()[0]["id"]
    assert not msop_store.mark_alert_read(world["kx"], alert, date(2027, 1, 1))
    assert msop_store.mark_alert_read(world["kx"], alert, date(2026, 12, 31))


def test_other_alert_kinds_do_not_expire_at_30_days(world):
    project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    assert msop_store.alerts_for(world["kx"], date(2027, 1, 20))


def delayed_alerts(person, day):
    return [a for a in msop_store.alerts_for(person, day) if a["kind"] == "delayed"]


def test_n1_a_returning_condition_is_new_unread_and_dated_today(world):
    project = project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    (alert_id,) = [r["id"] for r in alert_rows() if r["kind"] == "delayed"]
    msop_store.mark_alert_read(world["ann"], alert_id, date(2026, 11, 23))
    msop_store.mark_alert_read(world["kx"], alert_id, date(2026, 11, 23))
    msop_store.set_actual_end(project["id"], "2026-11-22", "ann", date(2026, 11, 23))
    msop_store.refresh_alerts(date(2026, 11, 24))
    msop_store.set_actual_end(project["id"], None, "ann", date(2026, 11, 24))
    msop_store.refresh_alerts(date(2026, 11, 25))
    for who in ("ann", "kx"):
        (alert,) = delayed_alerts(world[who], date(2026, 11, 25))
        assert alert["read"] is False and alert["raised_on"] == "2026-11-25"
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM alert_read").fetchone()[0] == 0


def test_n1_an_unchanged_open_alert_keeps_its_read_state_and_date(world):
    project_for(world, "ann", end="2026-11-20")
    msop_store.refresh_alerts(date(2026, 11, 23))
    (delayed,) = [r for r in alert_rows() if r["kind"] == "delayed"]
    msop_store.mark_alert_read(world["ann"], delayed["id"], date(2026, 11, 23))
    msop_store.refresh_alerts(date(2026, 11, 24))
    (alert,) = delayed_alerts(world["ann"], date(2026, 11, 24))
    assert alert["read"] is True and alert["raised_on"] == "2026-11-23"


def test_n2_end_moved_compares_the_local_date_not_the_utc_date():
    changes = [{"id": 1, "changed_at": "2026-11-10T23:30:00+00:00"}]
    project = {**BASE, "cancelled_on": "2026-11-10"}
    today = date(2026, 12, 4)
    utc8 = timezone(timedelta(hours=8))  # 07:30 on 11 Nov locally: after the cancel
    assert msop_rules.alert_conditions(project, [], changes, today, tz=utc8) == []
    utc = timezone.utc  # 23:30 on 10 Nov: the same day, so before the end
    assert [c["dedupe_key"] for c in msop_rules.alert_conditions(
        project, [], changes, today, tz=utc)] == ["end_moved:1"]
    behind = timezone(timedelta(hours=-5))  # 18:30 on 10 Nov
    assert [c["dedupe_key"] for c in msop_rules.alert_conditions(
        {**project, "cancelled_on": "2026-11-10"}, [], changes, today, tz=behind)
        ] == ["end_moved:1"]


def test_n3_end_moved_payload_has_reason_dates_and_who(world):
    project = end_moved_raised(world)
    (alert,) = msop_store.alerts_for(world["kx"], date(2026, 12, 1))
    assert alert["reason"] == "vendor late"
    assert (alert["from_date"], alert["to_date"]) == ("2026-12-31", "2027-01-15")
    assert alert["moved_by"] == "Ann"
    assert alert["project_name"] == "Fake rollout" and alert["project_id"] == project["id"]


def test_n3_milestone_and_delayed_payloads(world):
    project = project_for(world, "ann", end="2026-11-20")
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO milestone (project_id, name, target_date) VALUES (?, 'Go live', "
            "'2026-11-10')", (project["id"],))
    msop_store.refresh_alerts(date(2026, 11, 23))
    found = {a["kind"]: a for a in msop_store.alerts_for(world["kx"], date(2026, 11, 23))}
    assert found["milestone_late"]["milestone_name"] == "Go live"
    assert found["milestone_late"]["milestone_date"] == "2026-11-10"
    assert found["delayed"]["expected_end"] == "2026-11-20"


def test_n5_a_members_bell_route_leaves_out_other_projects(client, world):
    mine = project_for(world, "ann", "Ann's", end="2026-11-20")
    project_for(world, "bob", "Bob's", end="2026-11-20")
    sign_in(client, "ann")
    found = client.get("/api/msop/alerts").json()
    assert found and {a["project_id"] for a in found} == {mine["id"]}
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    assert len({a["project_id"] for a in client.get("/api/msop/alerts").json()}) == 2


def test_n5_the_route_walk_can_fail_for_the_alert_route(client, world):
    project_for(world, "bob", end="2026-11-20")
    sign_in(client, "cat")
    client.get("/api/msop/alerts")  # raises bob's alert; cat is not on the project
    alert_id = alert_rows()[0]["id"]
    assert client.post(f"/api/msop/alerts/{alert_id}/read").status_code == 404
