"""The business cases the tool exists for, each pinned as one test.

**Read this file as a list of promises, not as unit tests.** Every test is one
sentence somebody planning delivery would say -- "a phase that ran late shows on
the project", "nothing moves a date by itself" -- driven end to end through the
real API against a scratch database, the way the page drives it. The rules
behind them are tested one at a time in `test_validation.py` and `test_api.py`,
and overlap with these on purpose: those pin *how*, these pin *what the team
relies on*. A change that turns one of these red has changed what the tool
means to the people using it, and is a conversation before it is a commit.

Asked for 2026-12-11. The exception to "test files mirror the module they
cover", agreed then: these cut across every module by design.

Dates are relative to today wherever the answer depends on today, so the suite
means the same thing whenever it runs. No test reaches the real `data/`,
`sprints/` or `templates/` -- see the fixtures.
"""

import shutil
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, main
from app.main import app


# A manual close as amendment 18 has it: a cause and a sentence.
CLOSE_WITHOUT_FINISHING = {"stage": "done", "end_kind": "closed",
                           "end_cause": "Priority changed",
                           "end_note": "Dropped for the platform work."}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db.set_db_path(str(tmp_path / "cases.db"))
    monkeypatch.setattr(main, "SPRINTS_DIR", str(tmp_path / "sprints"))
    # A copy of the template, so a sprint can be started without the suite
    # ever holding the tracked file open.
    template = tmp_path / "templates" / "sprint.md"
    template.parent.mkdir()
    shutil.copyfile(main.SPRINT_TEMPLATE, template)
    monkeypatch.setattr(main, "SPRINT_TEMPLATE", str(template))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


TODAY = date.today()


def day(offset_days):
    return (TODAY + timedelta(days=offset_days)).isoformat()


def project(client, name="Checkout", start="", stage="planned"):
    response = client.post("/api/projects",
                           json={"name": name, "start_date": start, "stage": stage})
    assert response.status_code == 201, response.text
    return response.json()


def phase(client, project_id, name, start="", weeks=4, points=40, status="planned"):
    response = client.post(f"/api/projects/{project_id}/phases", json={
        "name": name, "start_date": start, "duration_weeks": weeks,
        "effort_points": points, "status": status})
    assert response.status_code == 201, response.text
    return response.json()


def deliverable(client, phase_id, name="Spec"):
    response = client.post(f"/api/phases/{phase_id}/deliverables", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def milestone(client, project_id, name="Launch", target=""):
    response = client.post(f"/api/projects/{project_id}/milestones",
                           json={"name": name, "target_date": target})
    assert response.status_code == 201, response.text
    return response.json()


def plan(client, project_id):
    return client.get(f"/api/projects/{project_id}").json()


def stage(client, project_id):
    return plan(client, project_id)["project"]["derived_stage"]


def rules(client, project_id):
    return [warning["rule"] for warning in plan(client, project_id)["warnings"]]


# --- where a project stands ----------------------------------------------------


def test_case_01_a_new_project_with_nothing_in_it_is_still_being_planned(client):
    """A project with no phases reads `planning`."""
    new = project(client)
    assert stage(client, new["id"]) == "planning"


def test_case_02_named_work_and_a_checkpoint_without_dates_is_planned(client):
    """Work named under a phase and a checkpoint set, but no dates: `planned`."""
    new = project(client)
    work = phase(client, new["id"], "Design")
    deliverable(client, work["id"])
    milestone(client, new["id"])
    assert stage(client, new["id"]) == "planned"


def test_case_03_dated_work_reads_dated_before_it_starts_and_active_once_it_has(client):
    """On the calendar and not started: `dated`. Today inside it: `active`."""
    later = project(client, "Later", start=day(14))
    phase(client, later["id"], "Design", start=day(14))
    assert stage(client, later["id"]) == "dated"

    running = project(client, "Running", start=day(-7))
    phase(client, running["id"], "Design", start=day(-7))
    assert stage(client, running["id"]) == "active"


def test_case_04_a_phase_that_ran_late_shows_on_the_project_while_the_next_runs(client):
    """Phase 1 past its end and not done, phase 2 under way.

    The project still reads `active` -- `overdue` waits for the whole runway --
    and says "1 phase late" beside it. V6 names the phase, and the overdue bell
    lists it with how many days late it is. A phase never marked started counts
    the same. Nothing is moved.
    """
    late = project(client, start=day(-42))
    first = phase(client, late["id"], "Design", start=day(-42), weeks=4, status="planned")
    second = phase(client, late["id"], "Build", start=day(-14), weeks=6)

    shown = plan(client, late["id"])
    assert shown["project"]["derived_stage"] == "active"
    assert shown["project"]["phases_late"] == 1
    v6 = [w for w in shown["warnings"] if w["rule"] == "V6"]
    assert [w["phase_id"] for w in v6] == [first["id"]]

    bell = client.get("/api/late").json()
    items = [item for group in bell["groups"] for item in group["items"]]
    assert [(item["rule"], item["phase_id"], item["days_late"]) for item in items] == [
        ("V6", first["id"], 14)]

    # Reported, never repaired: both phases keep the dates they were given.
    assert [p["start_date"] for p in shown["phases"]] == [first["start_date"],
                                                          second["start_date"]]


def test_case_05_running_out_of_runway_with_work_open_is_overdue(client):
    """Every phase's end has passed and one is still open: `overdue`."""
    spent = project(client, start=day(-70))
    phase(client, spent["id"], "Design", start=day(-70), weeks=4)
    phase(client, spent["id"], "Build", start=day(-42), weeks=4)
    assert stage(client, spent["id"]) == "overdue"
    assert plan(client, spent["id"])["project"]["phases_late"] == 2


def test_case_06_a_missed_checkpoint_makes_a_dated_project_overdue(client):
    """A checkpoint past its date and not ticked: V8, and the project is `overdue`."""
    missed = project(client, start=day(-14))
    phase(client, missed["id"], "Build", start=day(-14), weeks=8)
    milestone(client, missed["id"], "Beta", target=day(-1))
    assert "V8" in rules(client, missed["id"])
    assert stage(client, missed["id"]) == "overdue"


def test_case_07_every_checkpoint_reached_is_ready_and_only_a_person_makes_it_done(client):
    """Every checkpoint achieved: `ready`, never `done` by itself. Finishing it
    with a line on what was delivered: `done`. Closing it without finishing,
    with a cause and a sentence: `done`. Ending it without the words is refused.
    An idea: `idea`. Amendment 18 -- until then, the checkpoints alone read
    `done`."""
    shipped = project(client, start=day(-14))
    phase(client, shipped["id"], "Build", start=day(-14), weeks=8)
    launch = milestone(client, shipped["id"], target=day(7))
    client.put(f"/api/milestones/{launch['id']}", json={"achieved": True})
    assert stage(client, shipped["id"]) == "ready"

    refused = client.put(f"/api/projects/{shipped['id']}", json={"stage": "done"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "needs_end_note"
    assert stage(client, shipped["id"]) == "ready"

    finished = client.put(f"/api/projects/{shipped['id']}", json={
        "stage": "done", "end_kind": "finished",
        "end_note": "Checkout v2 live for every market."})
    assert finished.status_code == 200
    assert stage(client, shipped["id"]) == "done"

    closed = project(client, "Cancelled", start=day(-70))
    phase(client, closed["id"], "Build", start=day(-70), weeks=4)
    client.put(f"/api/projects/{closed['id']}", json=CLOSE_WITHOUT_FINISHING)
    assert stage(client, closed["id"]) == "done"

    idea = project(client, "Someday", start=day(-7), stage="idea")
    phase(client, idea["id"], "Build", start=day(-7), weeks=4)
    assert stage(client, idea["id"]) == "idea"


# --- what the rules report -------------------------------------------------------


def test_case_08_points_and_weeks_that_disagree_say_what_the_points_imply(client):
    """6 weeks entered against 55 points at velocity 20: V1 says 5.5 weeks.

    And nothing derives one from the other -- the 6 weeks stay 6.
    """
    sized = project(client)
    work = phase(client, sized["id"], "Build", weeks=6, points=55)
    v1 = [w for w in plan(client, sized["id"])["warnings"] if w["rule"] == "V1"]
    assert len(v1) == 1 and "5.5" in v1[0]["message"]
    assert plan(client, sized["id"])["phases"][0]["duration_weeks"] == 6
    assert work["effort_points"] == 55


def test_case_09_a_dependency_out_of_order_warns_and_a_cycle_is_refused(client):
    """Starting before what it depends on finishes: V2. A loop: refused, named."""
    payments = project(client, "Payments", start=day(0))
    ledger = project(client, "Ledger", start=day(14))
    phase(client, payments["id"], "Design", start=day(0), weeks=4)
    phase(client, ledger["id"], "Build", start=day(14), weeks=4)
    link = {"predecessor_project_id": payments["id"], "successor_project_id": ledger["id"]}
    assert client.post("/api/dependencies", json=link).status_code == 201
    assert "V2" in rules(client, ledger["id"])
    assert "V2" in rules(client, payments["id"])

    loop = client.post("/api/dependencies", json={
        "predecessor_project_id": ledger["id"], "successor_project_id": payments["id"]})
    assert loop.status_code == 409
    assert "Payments" in loop.json()["detail"] and "Ledger" in loop.json()["detail"]
    assert len(plan(client, payments["id"])["dependencies"]) == 1


# --- dates belong to the user ------------------------------------------------------


def test_case_10_nothing_moves_a_date_until_someone_presses_move(client):
    """Lengthening phase 1 leaves phase 2 where it was. The offer to move the
    later items lists the dates it would write, and writes none of them."""
    planned = project(client, start=day(0))
    first = phase(client, planned["id"], "Design", start=day(0), weeks=2)
    second = phase(client, planned["id"], "Build", start=day(14), weeks=3)

    client.put(f"/api/phases/{first['id']}", json={"duration_weeks": 4})
    assert plan(client, planned["id"])["phases"][1]["start_date"] == second["start_date"]

    offer = client.get(f"/api/projects/{planned['id']}/shift",
                       params={"phase": first["id"], "after": day(14), "days": 14})
    assert offer.status_code == 200
    assert [(item["id"], item["to"]) for item in offer.json()["move"]] == [
        (second["id"], day(28))]
    assert plan(client, planned["id"])["phases"][1]["start_date"] == second["start_date"]


# --- the data is the team's --------------------------------------------------------


def test_case_11_export_wipe_import_gives_back_the_same_plan(client):
    """The JSON export restores the identical dataset, goal included -- and the
    field history does not travel, because it names people."""
    kept = project(client, start=day(0))
    client.put(f"/api/projects/{kept['id']}", json={"goal": "Ship checkout v2."})
    work = phase(client, kept["id"], "Design", start=day(0))
    deliverable(client, work["id"], "Wireframes")
    milestone(client, kept["id"], target=day(30))

    exported = client.get("/api/export").json()
    client.delete(f"/api/projects/{kept['id']}")
    assert client.get("/api/projects").json() == []
    assert client.post("/api/import", json=exported).status_code == 200

    again = client.get("/api/export").json()
    for table in ("projects", "phases", "deliverables", "milestones", "dependencies"):
        assert again[table] == exported[table], table
    assert again["projects"][0]["goal"] == "Ship checkout v2."
    assert client.get(f"/api/versions/project/{kept['id']}").json()["rows"] == []


def test_case_12_two_people_editing_one_field_is_refused_never_overwritten(client):
    """A save made against a value somebody else has since changed is a 409
    naming the field, and nothing is written. A save of a *different* field
    goes through -- the form sends only what you changed."""
    shared = project(client, start=day(0))
    client.put(f"/api/projects/{shared['id']}", json={"goal": "Theirs"})

    stale = client.put(f"/api/projects/{shared['id']}",
                       json={"goal": "Mine", "expect": {"goal": ""}})
    assert stale.status_code == 409
    assert stale.json()["detail"]["fields"] == ["goal"]
    assert plan(client, shared["id"])["project"]["goal"] == "Theirs"

    other = client.put(f"/api/projects/{shared['id']}",
                       json={"tier": 2, "expect": {"tier": 0}})
    assert other.status_code == 200
    assert plan(client, shared["id"])["project"]["goal"] == "Theirs"


def test_case_13_one_team_runs_one_sprint_at_a_time(client):
    """A fortnight overlapping a sprint already on disk is refused, and no file
    is written."""
    assert client.post("/api/sprints", json={"start": day(0)}).status_code == 201
    clash = client.post("/api/sprints", json={"start": day(7)})
    assert clash.status_code == 409
    assert len(client.get("/api/sprints").json()) == 1


# --- who changed what ---------------------------------------------------------------


def test_case_14_one_edit_is_one_line_of_history_naming_that_field(client):
    """Changing a project's name records exactly one change, on `name`. A save
    that sends only the field you touched logs nothing about the others --
    the stored stage of a new project is left as it was."""
    named = project(client, "Alpha", stage="active")
    client.put(f"/api/projects/{named['id']}",
               json={"name": "Alpha v2", "expect": {"name": "Alpha"}})
    rows = client.get(f"/api/versions/project/{named['id']}").json()["rows"]
    changes = [(row["field"], row["old_value"], row["new_value"]) for row in rows if row["field"]]
    assert changes == [("name", "Alpha", "Alpha v2")]
    assert plan(client, named["id"])["project"]["stage"] == "active"


def test_case_15_a_sprint_files_history_shows_each_persons_own_change(client, monkeypatch):
    """Three people save a sprint file in turn, minutes apart. Each entry in
    its history shows what that person's save changed -- not everything since."""
    monkeypatch.setattr(main, "SPRINT_COALESCE_SECONDS", 0)
    created = client.post("/api/sprints", json={"start": day(0)}).json()
    number = created["number"]
    text = client.get(f"/api/sprints/{number}").json()["text"]
    for author in ("alice", "bob", "carol"):
        monkeypatch.setattr(main, "signed_in_name", lambda request, who=author: who)
        text += f"{author} was here\n"
        mtime = client.get(f"/api/sprints/{number}").json()["mtime"]
        assert client.put(f"/api/sprints/{number}",
                          json={"text": text, "mtime": mtime}).status_code == 200

    history = client.get(f"/api/sprints/{number}/history").json()["versions"]
    for version in history:
        read = client.get(f"/api/sprints/{number}/history/{version['snapshot']}").json()
        added = [row["text"] for row in read["change"] if row["kind"] == "add"]
        assert added == [f"{version['authors'][0]} was here"], version


# --- after launch -------------------------------------------------------------------


def test_case_16_a_finished_project_that_goes_live_loses_nothing_and_collects_what_came_up(client):
    """People are using it now. Everything it was built with is still there, and
    an incident written in a sprint shows on its page with the time it took."""
    made = project(client, "Portal", stage="active")
    client.put(f"/api/projects/{made['id']}", json={
        "stage": "done", "end_kind": "finished", "end_note": "Clients see their invoices."})
    before = plan(client, made["id"])
    client.put(f"/api/projects/{made['id']}", json={"live_on": day(-30)})
    number = client.post("/api/sprints", json={"start": day(0)}).json()["number"]
    sprint = client.get(f"/api/sprints/{number}").json()
    row = f"| {day(1)} | Login down [#P-{made['id']}] | Production issue | @sam | 2h | Rolled back |"
    client.put(f"/api/sprints/{number}", json={"mtime": sprint["mtime"], "text": (
        f"{sprint['text']}\n\n| Date | Task | Purpose | PIC | Actual Time | Remarks |\n"
        f"|---|---|---|---|---|---|\n{row}\n")})
    after = plan(client, made["id"])
    assert after["phases"] == before["phases"] and after["milestones"] == before["milestones"]
    assert after["project"]["end_note"] == "Clients see their invoices."
    came = after["live"]["came_up"]
    assert (came["count"], came["hours"], came["items"][0]["task"]) == (1, 2, "Login down")
