"""End-to-end API tests mapped to the acceptance criteria in PROMPT.md."""

import base64
import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from app.validation import shift_date
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth, db, issues, main
from app.main import app


# The manual close as amendment 18 has it: a cause and a sentence. A bare
# `{"stage": "done"}` is now the fourth write-time refusal.
CLOSE_WITHOUT_FINISHING = {"stage": "done", "end_kind": "closed",
                           "end_cause": "Priority changed",
                           "end_note": "Dropped for the platform work."}


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


def make_project(client, name="Payments", start="2026-01-05"):
    response = client.post("/api/projects", json={"name": name, "start_date": start})
    assert response.status_code == 201
    return response.json()


def make_phase(client, project_id, name, start, weeks, points):
    response = client.post(
        f"/api/projects/{project_id}/phases",
        json={"name": name, "start_date": start,
              "duration_weeks": weeks, "effort_points": points},
    )
    assert response.status_code == 201
    return response.json()


def plan_of(client, project_id):
    response = client.get(f"/api/projects/{project_id}")
    assert response.status_code == 200
    return response.json()


def link(client, predecessor, successor):
    """Make `successor` depend on `predecessor`. Returns the raw response so
    tests can assert on a rejection as well as a success."""
    return client.post("/api/dependencies", json={
        "predecessor_project_id": predecessor["id"],
        "successor_project_id": successor["id"],
    })


# --- criterion 2: phases carry correct derived dates ------------------------


def test_phase_end_date_is_returned_and_correct(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    assert phase["end_date"] == "2026-02-02"
    # Exclusive Monday end: the last weekday of work is the Friday before.
    assert phase["last_weekday"] == "2026-01-30"


# --- criterion 5: the V1 worked example -------------------------------------


def test_v1_warning_reports_the_implied_duration(client):
    project = make_project(client)
    make_phase(client, project["id"], "Build", "2026-01-05", 6, 55)
    warnings = plan_of(client, project["id"])["warnings"]
    v1 = [w for w in warnings if w["rule"] == "V1"]
    assert len(v1) == 1
    assert "5.5 weeks" in v1[0]["message"]


# --- criterion 3: V2 surfaces on both projects ------------------------------


def test_v2_warning_names_both_projects(client):
    """Ledger begins 2026-01-19 but Payments does not finish until 2026-02-02."""
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-01-19")
    make_phase(client, payments["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, ledger["id"], "Build", "2026-01-19", 4, 40)
    assert link(client, payments, ledger).status_code == 201

    v2 = [w for w in plan_of(client, ledger["id"])["warnings"] if w["rule"] == "V2"]
    assert len(v2) == 1
    assert v2[0]["project_id"] == ledger["id"]
    assert v2[0]["related_project_id"] == payments["id"]
    assert "Payments" in v2[0]["message"] and "Ledger" in v2[0]["message"]


def test_v2_is_visible_from_the_predecessor_project_too(client):
    """Both ends must see it -- the warning is about the link, not one project."""
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-01-19")
    make_phase(client, payments["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, ledger["id"], "Build", "2026-01-19", 4, 40)
    link(client, payments, ledger)

    assert any(w["rule"] == "V2" for w in plan_of(client, payments["id"])["warnings"])


def test_v2_also_surfaces_on_the_portfolio(client):
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-01-19")
    make_phase(client, payments["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, ledger["id"], "Build", "2026-01-19", 4, 40)
    link(client, payments, ledger)

    portfolio = client.get("/api/portfolio").json()
    assert [w["rule"] for w in portfolio["warnings"]] == ["V2"]
    assert len(portfolio["dependencies"]) == 1
    assert portfolio["dependencies"][0]["predecessor_name"] == "Payments"


def test_extending_a_project_never_reschedules_its_dependents(client):
    """The timeline must never auto-move anything -- only warn."""
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-02-02")
    design = make_phase(client, payments["id"], "Design", "2026-01-05", 4, 40)
    build = make_phase(client, ledger["id"], "Build", "2026-02-02", 4, 40)
    link(client, payments, ledger)
    assert not any(w["rule"] == "V2" for w in plan_of(client, ledger["id"])["warnings"])

    client.put(f"/api/phases/{design['id']}", json={"duration_weeks": 12, "reason": "test: date moved"})

    phases = {p["id"]: p for p in plan_of(client, ledger["id"])["phases"]}
    assert phases[build["id"]]["start_date"] == "2026-02-02"
    assert any(w["rule"] == "V2" for w in plan_of(client, ledger["id"])["warnings"])


def test_phase_order_inside_a_project_is_never_validated(client):
    """Deliberate: dependencies moved up to projects, so nothing checks phases
    against each other any more."""
    project = make_project(client)
    make_phase(client, project["id"], "Design", "2026-02-02", 4, 40)
    make_phase(client, project["id"], "Build", "2026-01-05", 4, 40)
    assert not any(w["rule"] == "V2" for w in plan_of(client, project["id"])["warnings"])


# --- criterion 4: cycles are blocked, not warned ----------------------------


def test_dependency_cycle_is_rejected_with_a_readable_message(client):
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-02-02")
    assert link(client, payments, ledger).status_code == 201

    response = link(client, ledger, payments)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "cycle" in detail.lower()
    assert "Payments" in detail and "Ledger" in detail


def test_rejected_cycle_leaves_no_dependency_behind(client):
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-02-02")
    link(client, payments, ledger)
    link(client, ledger, payments)
    assert len(plan_of(client, payments["id"])["dependencies"]) == 1


def test_a_project_cannot_depend_on_itself(client):
    project = make_project(client)
    response = link(client, project, project)
    assert response.status_code == 409
    assert "cycle" in response.json()["detail"].lower()


def test_a_dependency_on_a_missing_project_is_a_404(client):
    project = make_project(client)
    response = client.post("/api/dependencies", json={
        "predecessor_project_id": project["id"], "successor_project_id": 999,
    })
    assert response.status_code == 404


def test_both_directions_of_a_link_are_listed_on_a_project(client):
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-02-02")
    search = make_project(client, "Search", "2026-04-01")
    link(client, payments, ledger)   # Ledger waits on Payments
    link(client, ledger, search)     # Search waits on Ledger

    dependencies = plan_of(client, ledger["id"])["dependencies"]
    assert len(dependencies) == 2
    incoming = [d for d in dependencies if d["successor_project_id"] == ledger["id"]]
    outgoing = [d for d in dependencies if d["predecessor_project_id"] == ledger["id"]]
    assert incoming[0]["predecessor_name"] == "Payments"
    assert outgoing[0]["successor_name"] == "Search"


def test_deleting_a_project_takes_its_dependencies_with_it(client):
    payments = make_project(client, "Payments", "2026-01-05")
    ledger = make_project(client, "Ledger", "2026-02-02")
    link(client, payments, ledger)

    client.delete(f"/api/projects/{payments['id']}")
    assert plan_of(client, ledger["id"])["dependencies"] == []


# --- criterion 7: export / wipe / import round trip -------------------------


def test_export_then_import_restores_the_identical_dataset(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"goal": "Ship payments v1."})
    design = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 60)
    wireframes = client.post(f"/api/phases/{design['id']}/deliverables",
                             json={"name": "Wireframes"}).json()
    client.put(f"/api/deliverables/{wireframes['id']}", json={"done": True})
    client.post(f"/api/phases/{design['id']}/deliverables", json={"name": "Prototype"})
    search = make_project(client, "Search", "2026-03-01")
    link(client, project, search)

    exported = client.get("/api/export").json()

    for existing in client.get("/api/projects").json():
        client.delete(f"/api/projects/{existing['id']}")
    assert client.get("/api/projects").json() == []

    assert client.post("/api/import", json=exported).status_code == 200
    reimported = client.get("/api/export").json()

    assert reimported["projects"] == exported["projects"]
    assert reimported["phases"] == exported["phases"]
    assert reimported["deliverables"] == exported["deliverables"]
    assert reimported["dependencies"] == exported["dependencies"]
    assert reimported["projects"][0]["goal"] == "Ship payments v1."
    assert [d["done"] for d in reimported["deliverables"]] == [1, 0]


# --- settings ---------------------------------------------------------------


def test_project_velocity_override_changes_v1_outcome(client):
    project = make_project(client)
    make_phase(client, project["id"], "Build", "2026-01-05", 6, 55)
    assert any(w["rule"] == "V1" for w in plan_of(client, project["id"])["warnings"])

    # 55 pts over 6 weeks needs ~18.3 pts/sprint; at 18 the plan reconciles.
    client.put(f"/api/projects/{project['id']}", json={"velocity_override": 18})
    assert not any(w["rule"] == "V1" for w in plan_of(client, project["id"])["warnings"])


def test_widening_tolerance_silences_v1(client):
    project = make_project(client)
    make_phase(client, project["id"], "Build", "2026-01-05", 6, 55)
    client.put("/api/settings", json={"v1_tolerance_pct": 20})
    assert not any(w["rule"] == "V1" for w in plan_of(client, project["id"])["warnings"])


# --- unscheduled planning ---------------------------------------------------


def test_empty_start_date_does_not_break_the_project_view(client):
    """Regression: '' used to raise ValueError and 500 the whole project."""
    project = make_project(client, start="")
    make_phase(client, project["id"], "Dev", "", 1, 20)
    response = client.get(f"/api/projects/{project['id']}")
    assert response.status_code == 200
    assert response.json()["phases"][0]["end_date"] == ""


def test_a_project_can_be_created_with_no_start_date(client):
    project = make_project(client, start="")
    assert project["start_date"] == ""


def test_estimate_rules_still_run_on_undated_phases(client):
    """The whole point: estimate first, schedule later."""
    project = make_project(client, start="")
    phase = make_phase(client, project["id"], "Build", "", 6, 55)
    client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Chunk"})

    rules = {w["rule"] for w in plan_of(client, project["id"])["warnings"]}
    assert "V1" in rules


def test_date_rules_are_skipped_while_unscheduled(client):
    payments = make_project(client, "Payments", start="")
    ledger = make_project(client, "Ledger", start="")
    make_phase(client, payments["id"], "Design", "", 4, 40)
    make_phase(client, ledger["id"], "Build", "", 4, 40)
    link(client, payments, ledger)

    for project in (payments, ledger):
        rules = {w["rule"] for w in plan_of(client, project["id"])["warnings"]}
        assert "V2" not in rules and "V4" not in rules


def test_a_garbage_date_is_rejected_rather_than_stored(client):
    project = make_project(client)
    response = client.post(f"/api/projects/{project['id']}/phases",
                           json={"name": "Bad", "start_date": "not-a-date"})
    assert response.status_code == 422


def test_clearing_a_date_returns_a_phase_to_unscheduled(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Dev", "2026-01-05", 2, 20)
    updated = client.put(f"/api/phases/{phase['id']}", json={"start_date": "", "reason": "test: date moved"}).json()
    assert updated["start_date"] == ""
    assert updated["end_date"] == ""


# --- relative week offsets (the W1/W2 timeline) -----------------------------


def test_plan_carries_week_offsets_for_undated_phases(client):
    """A project nobody has dated still has a shape: W1 onwards, in order."""
    project = make_project(client, start="")
    make_phase(client, project["id"], "Dev", "", 1, 10)
    make_phase(client, project["id"], "Validation", "", 2, 20)
    make_phase(client, project["id"], "Rollout", "", 1, 10)

    phases = plan_of(client, project["id"])["phases"]
    assert [p["offset_weeks"] for p in phases] == [0, 1, 3]
    assert [p["start_date"] for p in phases] == ["", "", ""]


def test_week_offsets_follow_sort_order_not_dates(client):
    project = make_project(client, start="2026-09-01")
    make_phase(client, project["id"], "First", "2026-12-01", 2, 20)
    make_phase(client, project["id"], "Second", "2026-09-01", 1, 10)

    phases = plan_of(client, project["id"])["phases"]
    assert [(p["name"], p["offset_weeks"]) for p in phases] == [
        ("First", 0), ("Second", 2),
    ]


def test_reordering_a_phase_restacks_the_week_offsets(client):
    """What a drag in the W-grid writes: sort_order only, no dates touched."""
    project = make_project(client, start="")
    dev = make_phase(client, project["id"], "Dev", "", 1, 10)
    validation = make_phase(client, project["id"], "Validation", "", 2, 20)

    client.put(f"/api/phases/{validation['id']}", json={"sort_order": 0})
    client.put(f"/api/phases/{dev['id']}", json={"sort_order": 1})

    phases = plan_of(client, project["id"])["phases"]
    assert [(p["name"], p["offset_weeks"]) for p in phases] == [
        ("Validation", 0), ("Dev", 2),
    ]
    assert all(p["start_date"] == "" for p in phases)


def test_week_offsets_carry_half_weeks(client):
    project = make_project(client, start="")
    make_phase(client, project["id"], "Spike", "", 0.5, 5)
    make_phase(client, project["id"], "Build", "", 1.5, 15)

    phases = plan_of(client, project["id"])["phases"]
    assert [p["offset_weeks"] for p in phases] == [0, 0.5]


# --- sequential layout ------------------------------------------------------


def test_layout_places_undated_phases_back_to_back(client):
    project = make_project(client, start="2026-09-01")
    make_phase(client, project["id"], "Dev", "", 1, 10)
    make_phase(client, project["id"], "Validation", "", 2, 20)
    make_phase(client, project["id"], "Rollout", "", 1, 10)

    assert client.post(f"/api/projects/{project['id']}/layout").json()["placed"] == 3

    dates = [p["start_date"] for p in plan_of(client, project["id"])["phases"]]
    assert dates == ["2026-09-01", "2026-09-08", "2026-09-22"]


def test_layout_leaves_already_dated_phases_alone(client):
    project = make_project(client, start="2026-09-01")
    pinned = make_phase(client, project["id"], "Pinned", "2026-10-01", 1, 10)
    make_phase(client, project["id"], "Floating", "", 1, 10)

    client.post(f"/api/projects/{project['id']}/layout")
    phases = {p["name"]: p for p in plan_of(client, project["id"])["phases"]}
    assert phases["Pinned"]["start_date"] == "2026-10-01"
    assert phases["Floating"]["start_date"] == "2026-10-08"
    assert pinned["start_date"] == "2026-10-01"


# --- shift later items -----------------------------------------------------


def shift_setup(client):
    project = make_project(client, start="2026-11-16")
    design = make_phase(client, project["id"], "Design", "2026-11-16", 2, 10)
    build = make_phase(client, project["id"], "Build", "2026-11-30", 3, 30)
    milestone = client.post(f"/api/projects/{project['id']}/milestones",
                            json={"name": "Launch", "target_date": "2026-12-21"}).json()
    return project, design, build, milestone


def test_shift_preview_lists_later_items_and_writes_nothing(client):
    project, design, build, milestone = shift_setup(client)
    response = client.get(f"/api/projects/{project['id']}/shift",
                          params={"phase": design["id"], "after": "2026-11-30", "days": 7})
    assert response.status_code == 200
    assert [(i["kind"], i["id"], i["to"]) for i in response.json()["move"]] == [
        ("phase", build["id"], "2026-12-07"), ("milestone", milestone["id"], "2026-12-28")]
    phases = plan_of(client, project["id"])["phases"]
    assert [p["start_date"] for p in phases] == ["2026-11-16", "2026-11-30"]


def test_shift_moves_exactly_the_items_sent_and_undo_puts_them_back(client):
    project, design, build, milestone = shift_setup(client)
    url = f"/api/projects/{project['id']}/shift"
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"},
             {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-21"}]
    assert client.post(url, json={"days": 7, "items": items, "reason": "test: date moved"}).json()["moved"] == 2
    plan = plan_of(client, project["id"])
    assert [p["start_date"] for p in plan["phases"]] == ["2026-11-16", "2026-12-07"]
    assert plan["milestones"][0]["target_date"] == "2026-12-28"
    versions = client.get(f"/api/versions/phase/{build['id']}",
                          params={"field": "start_date"}).json()["rows"]
    assert versions[0]["old_value"] == "2026-11-30"

    back = [{"kind": "phase", "id": build["id"], "expect": "2026-12-07"},
            {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-28"}]
    assert client.post(url, json={"days": -7, "items": back, "reason": "test: date moved"}).json()["moved"] == 2
    plan = plan_of(client, project["id"])
    assert plan["phases"][1]["start_date"] == "2026-11-30"
    assert plan["milestones"][0]["target_date"] == "2026-12-21"


def gate_setup(client):
    """Build, then a Launch checkpoint, then a Sign-off checkpoint dragged to the
    bottom as a gate although it is dated with Build."""
    project, design, build, launch = shift_setup(client)
    sign = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Sign-off", "target_date": "2026-11-30"}).json()
    for kind, row_id, order in (("phases", design["id"], 0), ("phases", build["id"], 1),
                                ("milestones", launch["id"], 2), ("milestones", sign["id"], 3)):
        client.put(f"/api/{kind}/{row_id}", json={"sort_order": order})
    return project, design, build, launch, sign


def table_order(client, project_id):
    plan = plan_of(client, project_id)
    rows = [(p["sort_order"], 0, p["name"]) for p in plan["phases"]]
    rows += [(m["sort_order"], 1, m["name"]) for m in plan["milestones"]]
    return [name for _, _, name in sorted(rows)]


def test_shift_preview_names_the_rows_re_place_would_move(client):
    project, design, build, launch, sign = gate_setup(client)
    url = f"/api/projects/{project['id']}/shift"
    params = {"phase": design["id"], "after": "2026-11-30", "days": 7}
    assert [r["name"] for r in client.get(url, params=params).json()["replace"]] == ["Sign-off"]
    # Unticked in the table, it is not moving, so there is nothing to re-place.
    params["exclude"] = f"milestone:{sign['id']}"
    assert client.get(url, params=params).json()["replace"] == []


def test_shift_re_place_reorders_and_undo_puts_the_order_back(client):
    project, design, build, launch, sign = gate_setup(client)
    url = f"/api/projects/{project['id']}/shift"
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"},
             {"kind": "milestone", "id": launch["id"], "expect": "2026-12-21"},
             {"kind": "milestone", "id": sign["id"], "expect": "2026-11-30"}]
    answer = client.post(url, json={"days": 7, "items": items, "replace": True, "reason": "test: date moved"}).json()
    assert table_order(client, project["id"]) == ["Design", "Build", "Sign-off", "Launch"]

    back = [{"kind": i["kind"], "id": i["id"],
             "expect": shift_date(i["expect"], 7)} for i in items]
    order = [{"kind": r["kind"], "id": r["id"], "sort_order": r["from"]}
             for r in answer["reordered"]]
    client.post(url, json={"days": -7, "items": back, "order": order, "reason": "test: date moved"})
    assert table_order(client, project["id"]) == ["Design", "Build", "Launch", "Sign-off"]
    assert plan_of(client, project["id"])["phases"][1]["start_date"] == "2026-11-30"


def test_shift_without_re_place_keeps_the_dragged_order(client):
    project, design, build, launch, sign = gate_setup(client)
    items = [{"kind": "milestone", "id": sign["id"], "expect": "2026-11-30"}]
    client.post(f"/api/projects/{project['id']}/shift", json={"days": 7, "items": items, "reason": "test: date moved"})
    assert table_order(client, project["id"]) == ["Design", "Build", "Launch", "Sign-off"]


def test_shift_refuses_the_whole_batch_if_one_date_moved_meanwhile(client):
    project, design, build, milestone = shift_setup(client)
    client.put(f"/api/milestones/{milestone['id']}", json={"target_date": "2026-12-24", "reason": "test: date moved"})
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"},
             {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-21"}]
    response = client.post(f"/api/projects/{project['id']}/shift",
                           json={"days": 7, "items": items, "reason": "test: date moved"})
    assert response.status_code == 409
    assert response.json()["detail"]["stale"] == [
        {"kind": "milestone", "id": milestone["id"], "current": "2026-12-24"}]
    # All or nothing: the phase that was still as shown did not move either.
    assert plan_of(client, project["id"])["phases"][1]["start_date"] == "2026-11-30"


def test_shift_refuses_a_row_from_another_project(client):
    project, design, build, milestone = shift_setup(client)
    other = make_project(client, name="Other")
    response = client.post(f"/api/projects/{other['id']}/shift", json={
        "days": 7, "items": [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"}], "reason": "test: date moved"})
    assert response.status_code == 409
    assert plan_of(client, project["id"])["phases"][1]["start_date"] == "2026-11-30"


def test_layout_refuses_without_a_project_start_date(client):
    project = make_project(client, start="")
    make_phase(client, project["id"], "Dev", "", 1, 10)
    response = client.post(f"/api/projects/{project['id']}/layout")
    assert response.status_code == 400
    assert "start date" in response.json()["detail"].lower()


def test_portfolio_omits_unscheduled_phases_but_counts_them(client):
    project = make_project(client, start="2026-09-01")
    make_phase(client, project["id"], "Dated", "2026-09-01", 1, 10)
    make_phase(client, project["id"], "Undated", "", 1, 10)

    portfolio = client.get("/api/portfolio").json()
    assert len(portfolio["phases"]) == 1
    assert portfolio["unscheduled_count"] == 1


# --- the staging tray: undated work waiting to be placed ---------------------


def test_portfolio_stages_undated_work_by_project(client):
    """Estimated but undated phases come back grouped, ready to be placed."""
    project = make_project(client, "Payments", start="")
    make_phase(client, project["id"], "Design", "", 2, 20)
    make_phase(client, project["id"], "Build", "", 4, 40)

    tray = client.get("/api/portfolio").json()["unscheduled"]
    assert len(tray) == 1
    assert tray[0]["project_name"] == "Payments"
    assert [phase["name"] for phase in tray[0]["phases"]] == ["Design", "Build"]
    assert tray[0]["total_weeks"] == 6
    assert tray[0]["total_points"] == 60
    assert tray[0]["scheduled_count"] == 0


def test_a_fully_dated_project_is_not_in_the_tray(client):
    project = make_project(client, start="2026-09-07")
    make_phase(client, project["id"], "Design", "2026-09-07", 2, 20)
    assert client.get("/api/portfolio").json()["unscheduled"] == []


def test_a_project_with_no_phases_is_not_in_the_tray(client):
    """The tray places work; a project with none has nothing to place."""
    make_project(client, start="")
    assert client.get("/api/portfolio").json()["unscheduled"] == []


def test_a_half_placed_project_stays_in_the_tray(client):
    """Only the undated phases are offered, and the dated one is counted."""
    project = make_project(client, start="2026-09-07")
    make_phase(client, project["id"], "Design", "2026-09-07", 2, 20)
    make_phase(client, project["id"], "Build", "", 4, 40)

    tray = client.get("/api/portfolio").json()["unscheduled"]
    assert [phase["name"] for phase in tray[0]["phases"]] == ["Build"]
    assert tray[0]["total_weeks"] == 4
    assert tray[0]["scheduled_count"] == 1
    assert tray[0]["start_date"] == "2026-09-07"


def test_an_idea_never_reaches_the_tray(client):
    """Committing to a direction is a project-view decision, not a drag."""
    idea = make_direction(client)
    make_phase(client, idea["id"], "Sketch", "", 1, 10)
    assert client.get("/api/portfolio").json()["unscheduled"] == []


def test_placing_a_project_dates_it_and_lays_out_its_phases(client):
    """What the tray drop does: set the start date, then lay out from it.

    Two existing endpoints, no new one -- the drop is the gesture, the server
    still only does what it was already asked to do explicitly.
    """
    project = make_project(client, "Payments", start="")
    make_phase(client, project["id"], "Design", "", 2, 20)
    make_phase(client, project["id"], "Build", "", 4, 40)

    client.put(f"/api/projects/{project['id']}", json={"start_date": "2026-09-07"})
    client.post(f"/api/projects/{project['id']}/layout")

    portfolio = client.get("/api/portfolio").json()
    assert portfolio["unscheduled"] == []
    assert [(p["name"], p["start_date"]) for p in portfolio["phases"]] == [
        ("Design", "2026-09-07"), ("Build", "2026-09-21")]


def test_layout_reports_exactly_which_phases_it_dated(client):
    """`placements` is what makes a placement reversible -- the client keeps it."""
    project = make_project(client, start="2026-09-07")
    already = make_phase(client, project["id"], "Design", "2026-09-07", 2, 20)
    pending = make_phase(client, project["id"], "Build", "", 4, 40)

    placed = client.post(f"/api/projects/{project['id']}/layout").json()
    assert placed["placed"] == 1
    assert placed["placements"] == {str(pending["id"]): "2026-09-21"}
    assert str(already["id"]) not in placed["placements"]


def test_undoing_a_placement_returns_the_project_to_the_tray(client):
    """The reversal the tray's Undo runs: blank those phases, restore the date.

    Only the phases the drop dated are cleared, so a half-placed project keeps
    the dates it already had.
    """
    project = make_project(client, "Payments", start="")
    kept = make_phase(client, project["id"], "Spike", "2026-08-10", 1, 10)
    make_phase(client, project["id"], "Build", "", 4, 40)

    client.put(f"/api/projects/{project['id']}", json={"start_date": "2026-09-07"})
    placed = client.post(f"/api/projects/{project['id']}/layout").json()

    for phase_id in placed["placements"]:
        client.put(f"/api/phases/{phase_id}", json={"start_date": "", "reason": "test: date moved"})
    client.put(f"/api/projects/{project['id']}", json={"start_date": "", "reason": "test: date moved"})

    portfolio = client.get("/api/portfolio").json()
    tray = portfolio["unscheduled"]
    assert tray[0]["project_name"] == "Payments"
    assert [phase["name"] for phase in tray[0]["phases"]] == ["Build"]
    assert tray[0]["start_date"] == ""
    # The phase that was already dated before the drop is untouched by the undo.
    assert [(p["id"], p["start_date"]) for p in portfolio["phases"]] == [
        (kept["id"], "2026-08-10")]


# --- project goal -----------------------------------------------------------


def test_project_goal_defaults_empty_and_persists(client):
    project = make_project(client)
    assert project["goal"] == ""
    client.put(f"/api/projects/{project['id']}",
               json={"goal": "Cut checkout abandonment to under 20%."})
    assert plan_of(client, project["id"])["project"]["goal"] == (
        "Cut checkout abandonment to under 20%."
    )


# --- deliverables -----------------------------------------------------------


def add_deliverable(client, phase_id, name):
    response = client.post(f"/api/phases/{phase_id}/deliverables", json={"name": name})
    assert response.status_code == 201
    return response.json()


def test_deliverables_are_returned_with_their_phase(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 5.5, 55)
    add_deliverable(client, phase["id"], "Payment intent API")
    add_deliverable(client, phase["id"], "Webhook receiver")
    add_deliverable(client, phase["id"], "Refund flow")

    returned = plan_of(client, project["id"])["phases"][0]
    names = [deliverable["name"] for deliverable in returned["deliverables"]]
    assert names == ["Payment intent API", "Webhook receiver", "Refund flow"]


def test_deliverables_can_be_resequenced(client):
    """What a drag on the grip writes: sort_order only, tick untouched."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 5.5, 55)
    intent = add_deliverable(client, phase["id"], "Payment intent API")
    webhook = add_deliverable(client, phase["id"], "Webhook receiver")
    refund = add_deliverable(client, phase["id"], "Refund flow")
    client.put(f"/api/deliverables/{intent['id']}", json={"done": True})

    # Refund flow dragged to the top: every row that moved is renumbered.
    for index, moved in enumerate([refund, intent, webhook]):
        client.put(f"/api/deliverables/{moved['id']}", json={"sort_order": index})

    returned = plan_of(client, project["id"])["phases"][0]["deliverables"]
    assert [deliverable["name"] for deliverable in returned] == [
        "Refund flow", "Payment intent API", "Webhook receiver"]
    assert [deliverable["done"] for deliverable in returned] == [0, 1, 0]


def test_deliverable_carries_no_estimate(client):
    """Weeks and points live on the phase; a deliverable is just an entry."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 6, 60)
    deliverable = add_deliverable(client, phase["id"], "Only one")

    assert "duration_weeks" not in deliverable
    assert "effort_points" not in deliverable

    returned = plan_of(client, project["id"])["phases"][0]
    assert returned["duration_weeks"] == 6
    assert returned["effort_points"] == 60
    assert returned["end_date"] == "2026-02-16"


def test_deliverable_can_be_edited_and_deleted(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 4, 40)
    deliverable = add_deliverable(client, phase["id"], "Draft")

    updated = client.put(f"/api/deliverables/{deliverable['id']}",
                         json={"name": "Final draft"}).json()
    assert updated["name"] == "Final draft"

    assert client.delete(f"/api/deliverables/{deliverable['id']}").status_code == 204
    assert plan_of(client, project["id"])["phases"][0]["deliverables"] == []


def test_deleting_a_phase_removes_its_deliverables(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 4, 40)
    add_deliverable(client, phase["id"], "Draft")
    client.delete(f"/api/phases/{phase['id']}")
    assert client.get("/api/export").json()["deliverables"] == []


def test_a_new_deliverable_starts_ongoing(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 4, 40)
    assert add_deliverable(client, phase["id"], "Draft")["done"] == 0


def test_ticking_a_deliverable_persists(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 4, 40)
    deliverable = add_deliverable(client, phase["id"], "Draft")

    ticked = client.put(f"/api/deliverables/{deliverable['id']}",
                        json={"done": True}).json()
    assert ticked["done"] == 1
    assert plan_of(client, project["id"])["phases"][0]["deliverables"][0]["done"] == 1

    unticked = client.put(f"/api/deliverables/{deliverable['id']}",
                          json={"done": False}).json()
    assert unticked["done"] == 0


def test_ticking_leaves_the_phase_estimate_and_status_alone(client):
    """The tick records progress. It does not schedule, estimate, or roll up."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 6, 60)
    for name in ("First", "Second"):
        deliverable = add_deliverable(client, phase["id"], name)
        client.put(f"/api/deliverables/{deliverable['id']}", json={"done": True})

    returned = plan_of(client, project["id"])["phases"][0]
    assert returned["duration_weeks"] == 6
    assert returned["effort_points"] == 60
    assert returned["status"] == "planned"


def test_renaming_a_deliverable_does_not_clear_its_tick(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Core", "2026-01-05", 4, 40)
    deliverable = add_deliverable(client, phase["id"], "Draft")
    client.put(f"/api/deliverables/{deliverable['id']}", json={"done": True})

    renamed = client.put(f"/api/deliverables/{deliverable['id']}",
                         json={"name": "Final draft"}).json()
    assert renamed["name"] == "Final draft"
    assert renamed["done"] == 1


# --- portfolio --------------------------------------------------------------


def test_portfolio_returns_every_project_and_phase(client):
    first = make_project(client, "Payments", "2026-01-05")
    second = make_project(client, "Search", "2026-03-01")
    make_phase(client, first["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, second["id"], "Spike", "2026-03-01", 2, 20)

    portfolio = client.get("/api/portfolio").json()
    assert len(portfolio["projects"]) == 2
    assert len(portfolio["phases"]) == 2
    assert all("end_date" in phase for phase in portfolio["phases"])
    assert {p["project_id"] for p in portfolio["phases"]} == {first["id"], second["id"]}


def test_portfolio_marks_a_phase_overdue_exactly_when_v6_fires(client):
    """The folded lane's red block is V6 read per phase, not a rule of its own.

    Past its end and not done is overdue; done is never overdue however late it
    finished; a phase still running or still ahead is not. Nothing is stored.
    """
    project = make_project(client, "Payments", "2020-01-06")
    late = make_phase(client, project["id"], "Late", "2020-01-06", 2, 5)
    closed = make_phase(client, project["id"], "Closed", "2020-01-20", 2, 5)
    client.put(f"/api/phases/{closed['id']}", json={"status": "done"})
    ahead = make_phase(client, project["id"], "Ahead", "2099-01-05", 2, 5)

    flags = {phase["id"]: phase["overdue"]
             for phase in client.get("/api/portfolio").json()["phases"]}
    assert flags == {late["id"]: True, closed["id"]: False, ahead["id"]: False}
    v6 = {warning["phase_id"] for warning in plan_of(client, project["id"])["warnings"]
          if warning["rule"] == "V6"}
    assert v6 == {late["id"]}


def test_portfolio_carries_each_project_span_and_totals(client):
    """The swimlane title's content: the project's own dates, counts and stage."""
    project = make_project(client, "Payments", "2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 55)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["span_start"] == "2026-01-05"
    assert lane["span_end"] == "2026-03-16"
    assert lane["phase_count"] == 2
    assert lane["total_points"] == 95


def test_a_project_payload_carries_the_same_span_the_portfolio_reports(client):
    """The top bar prints a project's dates, and it must be the portfolio's answer.

    Both routes run `with_project_span`, so this is really asserting that neither
    one grew its own copy of the arithmetic. The frontend reads `span_end` rather
    than taking a `max` over the phases it already holds for the same reason.
    """
    project = make_project(client, "Payments", "2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 55)

    plan = client.get(f"/api/projects/{project['id']}").json()["project"]
    lane = client.get("/api/portfolio").json()["projects"][0]

    assert plan["span_start"] == lane["span_start"] == "2026-01-05"
    assert plan["span_end"] == lane["span_end"] == "2026-03-16"
    # 2026-03-16 is a Monday, exclusive: the last day worked is the Friday.
    assert plan["span_last_weekday"] == lane["span_last_weekday"] == "2026-03-13"
    assert plan["phase_count"] == lane["phase_count"] == 2
    assert plan["total_points"] == lane["total_points"] == 95
    assert plan["completion"] == lane["completion"]


def test_an_undated_project_reports_no_span_on_its_own_payload_either(client):
    """Half a range is worse than none, so the unscheduled convention holds here."""
    project = make_project(client, "Payments", start="")
    make_phase(client, project["id"], "Design", "", 4, 40)

    plan = client.get(f"/api/projects/{project['id']}").json()["project"]
    assert plan["span_start"] == ""
    assert plan["span_end"] == ""
    assert plan["span_last_weekday"] == ""
    assert plan["phase_count"] == 1


def test_a_swimlane_carries_its_deliverable_tally(client):
    """What the collapsed lane's progress bar fills from. Display only.

    Read off the ticks rather than `phase.status`, which nothing maintains --
    see `validation.deliverable_progress`. A project naming no deliverables
    reports 0 of 0 and gets no bar at all, never an empty one.
    """
    project = make_project(client, "Payments", "2026-01-05")
    design = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 55)
    ticked = add_deliverable(client, design["id"], "Wireframes")
    add_deliverable(client, design["id"], "Prototype")
    client.put(f"/api/deliverables/{ticked['id']}", json={"done": True})

    bare = make_project(client, "Search", "2026-01-05")
    make_phase(client, bare["id"], "Spike", "2026-01-05", 1, 10)

    lanes = {lane["name"]: lane for lane in
             client.get("/api/portfolio").json()["projects"]}
    assert (lanes["Payments"]["deliverables_done"],
            lanes["Payments"]["deliverables_total"]) == (1, 2)
    assert (lanes["Search"]["deliverables_done"],
            lanes["Search"]["deliverables_total"]) == (0, 0)
    # Design is half ticked and Build names nothing, so the bar fills a quarter.
    assert lanes["Payments"]["completion"] == 0.25
    assert lanes["Search"]["completion"] == 0.0


def test_a_swimlane_with_no_phases_reports_no_completion(client):
    """`None`, never 0 -- with no phases there is no frame to measure against."""
    make_project(client, "Payments", "2026-01-05")
    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["completion"] is None


def test_a_swimlane_carries_the_derived_stage_too(client):
    """Dated around today, so the rung is the clock's answer and not the file's."""
    started = (date.today() - timedelta(days=7)).isoformat()
    project = make_project(client, "Payments", started)
    make_phase(client, project["id"], "Build", started, 6, 55)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["derived_stage"] == "active"
    # The stored commitment travels untouched beside it, the same contract
    # /api/projects has: `active` is what this route's default writes, and it
    # reads identically to `planned` -- both simply mean committed.
    assert lane["stage"] == "active"


def test_the_project_view_carries_the_steps_left_to_active(client):
    project = make_project(client, "Payments", "")
    make_phase(client, project["id"], "Build", "", 6, 55)

    plan = client.get(f"/api/projects/{project['id']}").json()["project"]
    assert plan["derived_stage"] == "planning"
    assert [step["key"] for step in plan["next_steps"] if not step["met"]] \
        == ["deliverable", "checkpoint", "dates"]


def test_portfolio_carries_dated_milestones_for_the_chart(client):
    """The diamonds the swimlanes draw: dated checkpoints, flat, project-tagged."""
    first = make_project(client, "Payments", "2026-01-05")
    second = make_project(client, "Search", "2026-03-02")
    client.post(f"/api/projects/{first['id']}/milestones",
                json={"name": "Private beta", "target_date": "2026-02-02"})
    client.post(f"/api/projects/{second['id']}/milestones",
                json={"name": "Launch", "target_date": "2026-04-06"})

    drawn = client.get("/api/portfolio").json()["milestones"]
    assert [(m["project_id"], m["name"]) for m in drawn] == [
        (first["id"], "Private beta"),
        (second["id"], "Launch"),
    ]


def test_portfolio_omits_an_undated_milestone(client):
    """Same rule as an unscheduled phase: no honest place on a calendar.

    Unlike a phase it is not handed back in a tray either -- a checkpoint has no
    work to place, and the project view is where an undated one is chased up.
    """
    project = make_project(client, start="2026-01-05")
    client.post(f"/api/projects/{project['id']}/milestones", json={"name": "Someday"})

    assert client.get("/api/portfolio").json()["milestones"] == []


def test_portfolio_omits_an_idea_s_milestones(client):
    """An idea has no swimlane, so its checkpoints have no lane to draw in."""
    idea = make_project(client, "Someday", start="2026-01-05")
    client.put(f"/api/projects/{idea['id']}", json={"name": "Someday", "stage": "idea", "reason": "test: date moved"})
    client.post(f"/api/projects/{idea['id']}/milestones",
                json={"name": "Private beta", "target_date": "2026-02-02"})

    assert client.get("/api/portfolio").json()["milestones"] == []


def test_a_project_span_ignores_the_chart_window(client):
    """The span is every phase, so a lane cannot report the visible slice.

    A lane only draws the phases inside the window it is scrolled to. Measuring
    those would make the same project claim different dates depending on where
    the chart sits, which is the one trap in this feature.
    """
    project = make_project(client, "Payments", "2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    # Years away: no window shows both of these at once.
    make_phase(client, project["id"], "Rollout", "2029-06-04", 2, 20)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["span_start"] == "2026-01-05"
    assert lane["span_end"] == "2029-06-18"


def test_an_undated_project_reports_no_span_rather_than_a_guess(client):
    project = make_project(client, "Payments", start="")
    make_phase(client, project["id"], "Design", "", 4, 40)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["span_start"] == ""
    assert lane["span_end"] == ""
    assert lane["phase_count"] == 1
    assert lane["total_points"] == 40


def test_a_span_covers_a_phase_dated_before_its_project(client):
    """V4 warns about this separately; the span still reports where work starts."""
    project = make_project(client, "Payments", "2026-03-01")
    make_phase(client, project["id"], "Discovery", "2026-01-05", 2, 20)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert lane["span_start"] == "2026-01-05"


def test_portfolio_is_empty_when_nothing_is_planned(client):
    assert client.get("/api/portfolio").json() == {
        "projects": [], "phases": [], "milestones": [], "unscheduled": [],
        "unscheduled_count": 0, "dependencies": [], "warnings": [],
    }


def test_deleting_a_project_removes_its_phases(client):
    project = make_project(client)
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    client.delete(f"/api/projects/{project['id']}")
    assert client.get(f"/api/projects/{project['id']}").status_code == 404
    assert client.get("/api/export").json()["phases"] == []


# --- the derived stage on the project list ----------------------------------
#
# The ladder reads the clock, so these follow the convention the graph tests
# already use: 2026-01-05 is unambiguously behind us and 2099 unambiguously
# ahead, which keeps every expectation below deterministic.


def stages_of(client):
    """The list as {name: derived_stage}, plus the order it came back in."""
    projects = client.get("/api/projects").json()
    return ({project["name"]: project["derived_stage"] for project in projects},
            [project["name"] for project in projects])


def test_the_project_list_carries_the_ladder_through_the_whole_lifecycle(client):
    project = make_project(client, start="")
    assert stages_of(client)[0] == {"Payments": "planning"}

    phase = make_phase(client, project["id"], "Design", "", 4, 40)
    assert stages_of(client)[0] == {"Payments": "planning"}

    client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Wireframes"})
    # Named, but a plan with nothing to aim at is still being drafted.
    assert stages_of(client)[0] == {"Payments": "planning"}

    db.create_milestone(project["id"], "Private beta")
    assert stages_of(client)[0] == {"Payments": "planned"}

    client.put(f"/api/projects/{project['id']}", json={"start_date": "2099-01-05"})
    client.post(f"/api/projects/{project['id']}/layout")
    assert stages_of(client)[0] == {"Payments": "dated"}

    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    assert stages_of(client)[0] == {"Payments": "done"}


def test_a_dated_project_reads_active_or_overdue_from_the_calendar(client):
    project = make_project(client, start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    assert stages_of(client)[0] == {"Payments": "overdue"}

    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    assert stages_of(client)[0] == {"Payments": "done"}


def test_a_thin_phase_no_longer_drags_the_whole_project_backwards(client):
    """The rule this replaced read `planning` for six of seven real projects,
    because one phase with nothing under it outranked every date on the plan."""
    project = make_project(client, start="2099-01-05")
    first = make_phase(client, project["id"], "Design", "2099-01-05", 4, 40)
    client.post(f"/api/phases/{first['id']}/deliverables", json={"name": "Wireframes"})
    assert stages_of(client)[0] == {"Payments": "dated"}

    make_phase(client, project["id"], "Build", "2099-02-02", 4, 40)
    assert stages_of(client)[0] == {"Payments": "dated"}


def test_the_ladder_is_computed_per_project(client):
    empty = make_project(client, "Ledger")
    dated = make_project(client, "Payments", start="2099-01-05")
    phase = make_phase(client, dated["id"], "Design", "2099-01-05", 4, 40)
    client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Wireframes"})

    assert stages_of(client)[0] == {"Ledger": "planning", "Payments": "dated"}
    assert empty["id"] != dated["id"]


def test_finished_work_sorts_below_ideas_and_ideas_below_live_work(client):
    make_project(client, "Payments", start="2099-01-05")
    finished = make_project(client, "Ledger", start="2026-01-05")
    client.post("/api/projects", json={
        "name": "Caching", "start_date": "", "stage": "idea",
    })
    client.put(f"/api/projects/{finished['id']}", json=CLOSE_WITHOUT_FINISHING)

    assert stages_of(client)[1] == ["Payments", "Caching", "Ledger"]


def test_a_project_ready_to_finish_stays_with_live_work_until_it_is_finished(client):
    """Amendment 18: every checkpoint reached reads `ready`, and finishing it is
    still a thing somebody has to do -- so it sorts among the work in flight
    until it is finished, and last after."""
    make_project(client, "Payments", start="2099-01-05")
    finished = make_project(client, "Ledger", start="2026-01-05")
    make_phase(client, finished["id"], "Design", "2026-01-05", 4, 40)
    reached = created(db.create_milestone(finished["id"], "Launch"))
    db.update_milestone(reached["id"], {"achieved": True})

    listed, order = stages_of(client)
    assert listed["Ledger"] == "ready"
    assert order == ["Ledger", "Payments"]

    client.put(f"/api/projects/{finished['id']}", json={
        "stage": "done", "end_kind": "finished", "end_note": "Ledger live."})
    listed, order = stages_of(client)
    assert listed["Ledger"] == "done"
    assert order == ["Payments", "Ledger"]


def test_closing_every_phase_does_not_finish_a_project(client):
    """`phase.status` left the ladder: nothing maintained it, so the route was
    unreachable. Milestones carry the decision now; V6 and V7 still read status."""
    project = make_project(client, "Ledger", start="2026-01-05")
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    client.put(f"/api/phases/{phase['id']}", json={"status": "done"})

    assert stages_of(client)[0]["Ledger"] == "overdue"


def test_a_late_phase_is_counted_beside_the_stage_not_in_it(client):
    # Phase 1 ran past its end while phase 2 is under way. The rung stays
    # `active` -- `overdue` waits for the whole runway -- and the count sits
    # beside it on every payload that draws the rung (decided 2026-12-11).
    today = date.today()
    project = make_project(client, start=(today - timedelta(weeks=6)).isoformat())
    make_phase(client, project["id"], "Design",
               (today - timedelta(weeks=6)).isoformat(), 4, 40)
    make_phase(client, project["id"], "Build",
               (today - timedelta(weeks=2)).isoformat(), 6, 60)

    single = plan_of(client, project["id"])["project"]
    assert single["derived_stage"] == "active"
    assert single["phases_late"] == 1
    listed = next(one for one in client.get("/api/projects").json()
                  if one["id"] == project["id"])
    assert (listed["derived_stage"], listed["phases_late"]) == ("active", 1)
    lane = next(one for one in client.get("/api/portfolio").json()["projects"]
                if one["id"] == project["id"])
    assert lane["phases_late"] == 1
    # The same phase V6 names -- the label and the warning agree.
    assert [w["rule"] for w in plan_of(client, project["id"])["warnings"]].count("V6") == 1


# --- future directions ------------------------------------------------------


def make_direction(client, name="Build caching", track=""):
    response = client.post("/api/projects", json={
        "name": name, "start_date": "", "stage": "idea", "track": track,
    })
    assert response.status_code == 201
    return response.json()


def test_a_project_is_active_with_no_track_by_default(client):
    project = make_project(client)
    assert project["stage"] == "active"
    assert project["track"] == ""


def test_an_unknown_stage_is_rejected_rather_than_stored(client):
    response = client.post("/api/projects", json={"name": "Odd", "stage": "maybe"})
    assert response.status_code == 422
    assert "maybe" in response.json()["detail"]

    project = make_project(client)
    assert client.put(f"/api/projects/{project['id']}",
                      json={"stage": "shipped"}).status_code == 422
    assert client.get(f"/api/projects/{project['id']}").json()["project"]["stage"] \
        == "active"


# --- tier -------------------------------------------------------------------


def test_a_project_starts_untiered(client):
    """Nobody has ranked a project the moment it is created, and 0 says so.

    Defaulting to a middle tier would invent a priority the user never set --
    the same reason an unscheduled project keeps an empty start date.
    """
    project = make_project(client)
    assert project["tier"] == 0
    assert make_direction(client)["tier"] == 0


def test_a_tier_is_stored_and_reaches_the_map(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "tier": 1,
    }).json()
    assert project["tier"] == 1

    node = next(item for item in client.get("/api/graph").json()["projects"]
                if item["id"] == project["id"])
    assert node["tier"] == 1

    assert client.put(f"/api/projects/{project['id']}",
                      json={"tier": 3}).json()["tier"] == 3


def test_an_unknown_tier_is_rejected_rather_than_stored(client):
    response = client.post("/api/projects", json={"name": "Odd", "tier": 4})
    assert response.status_code == 422
    assert "4" in response.json()["detail"]

    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "tier": 2,
    }).json()
    assert client.put(f"/api/projects/{project['id']}",
                      json={"tier": -1}).status_code == 422
    assert client.get(f"/api/projects/{project['id']}").json()["project"]["tier"] == 2


def test_tier_changes_nothing_a_rule_reads(client):
    """It is a label for the map, not a scheduling opinion."""
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "tier": 1,
    }).json()
    make_phase(client, project["id"], "Design", "2026-01-05", 6, 55)
    before = client.get(f"/api/projects/{project['id']}").json()
    stage_before = client.get("/api/projects").json()[0]["derived_stage"]

    client.put(f"/api/projects/{project['id']}", json={"tier": 3})
    after = client.get(f"/api/projects/{project['id']}").json()

    assert after["warnings"] == before["warnings"]
    assert [phase["start_date"] for phase in after["phases"]] \
        == [phase["start_date"] for phase in before["phases"]]
    assert client.get("/api/projects").json()[0]["derived_stage"] == stage_before


def test_a_pre_tier_export_imports_as_untiered(client):
    """A version-6 file ranked nothing, so everything in it arrives unranked."""
    legacy = {
        "version": 6,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform Engineering"},
        "projects": [{"id": 1, "name": "Payments", "description": "", "goal": "",
                      "start_date": "2026-01-05", "velocity_override": None,
                      "stage": "active", "track": "Source expansion",
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [], "deliverables": [], "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    project = client.get("/api/projects").json()[0]
    assert project["tier"] == 0
    assert project["track"] == "Source expansion"


def test_tier_survives_a_round_trip(client):
    client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "tier": 1,
    })
    client.post("/api/projects", json={
        "name": "Caching", "start_date": "", "stage": "idea", "tier": 3,
    })

    exported = client.get("/api/export").json()
    for existing in client.get("/api/projects").json():
        client.delete(f"/api/projects/{existing['id']}")
    assert client.post("/api/import", json=exported).status_code == 200

    assert {project["name"]: project["tier"]
            for project in client.get("/api/projects").json()} \
        == {"Payments": 1, "Caching": 3}


# --- kind -------------------------------------------------------------------


def test_a_project_starts_unclassified(client):
    """Nobody has said what sort of work it is, and '' says so.

    Defaulting to 'new' would be the same invention as defaulting to a middle
    tier: a fact about the work that nobody entered.
    """
    project = make_project(client)
    assert project["kind"] == ""
    assert make_direction(client)["kind"] == ""


def test_a_kind_is_stored_and_reaches_the_map(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "kind": "enhancement",
    }).json()
    assert project["kind"] == "enhancement"

    node = next(item for item in client.get("/api/graph").json()["projects"]
                if item["id"] == project["id"])
    assert node["kind"] == "enhancement"

    assert client.put(f"/api/projects/{project['id']}",
                      json={"kind": "fix"}).json()["kind"] == "fix"


def test_every_named_kind_is_accepted(client):
    """The vocabulary the column carries no CHECK for -- so this is the guard.

    Read off `db.KINDS` rather than spelt out again: the list is expected to
    gain words, and a copy of it here would pass while saying nothing about
    whichever one was added last.
    """
    assert "" in db.KINDS, "unclassified has to stay a valid kind"
    for kind in db.KINDS:
        project = client.post("/api/projects", json={
            "name": f"Project {kind or 'none'}", "start_date": "2026-01-05",
            "kind": kind,
        }).json()
        assert project["kind"] == kind

    # And every one of them survives the round trip, which is the half a
    # hard-coded list would have quietly stopped covering.
    exported = client.get("/api/export").json()
    assert client.post("/api/import", json=exported).status_code == 200
    assert {project["kind"] for project in client.get("/api/projects").json()} \
        == set(db.KINDS)


def test_a_new_kind_is_tidied_and_kept_rather_than_refused(client):
    """Amendment 14: the team names its own kinds, the way it names tracks.

    Replaces the test that refused 'chore'. The guard that is left is spelling:
    the grouping key is the raw string, so "Platform  Work" and "platform work"
    must land as one kind, and a slash -- the track's nesting mark -- is dropped.
    """
    created = client.post("/api/projects", json={
        "name": "Odd", "start_date": "2026-01-05", "kind": "  Platform   Work "})
    assert created.status_code == 201
    assert created.json()["kind"] == "platform work"

    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "kind": "feature",
    }).json()
    assert client.put(f"/api/projects/{project['id']}",
                      json={"kind": "Ops/Support"}).status_code == 200
    assert client.get(f"/api/projects/{project['id']}").json()["project"]["kind"] \
        == "ops support"

    # A paragraph is still not a kind.
    assert client.put(f"/api/projects/{project['id']}",
                      json={"kind": "x" * 40}).status_code == 422

    # And a kind nobody planned for survives the round trip.
    exported = client.get("/api/export").json()
    assert client.post("/api/import", json=exported).status_code == 200
    assert {one["kind"] for one in client.get("/api/projects").json()} \
        == {"platform work", "ops support"}


def test_kind_changes_nothing_a_rule_reads(client):
    """It is a label for the map and the readout, not a scheduling opinion."""
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "kind": "new",
    }).json()
    make_phase(client, project["id"], "Design", "2026-01-05", 6, 55)
    before = client.get(f"/api/projects/{project['id']}").json()
    stage_before = client.get("/api/projects").json()[0]["derived_stage"]

    client.put(f"/api/projects/{project['id']}", json={"kind": "fix"})
    after = client.get(f"/api/projects/{project['id']}").json()

    assert after["warnings"] == before["warnings"]
    assert [phase["start_date"] for phase in after["phases"]] \
        == [phase["start_date"] for phase in before["phases"]]
    assert client.get("/api/projects").json()[0]["derived_stage"] == stage_before


def test_a_stale_kind_write_names_the_field(client):
    """Two people editing one project's kind is a 409 naming Kind, not a
    silent overwrite -- the same contract every other project field has."""
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "kind": "new",
    }).json()
    client.put(f"/api/projects/{project['id']}", json={"kind": "fix"})

    response = client.put(f"/api/projects/{project['id']}", json={
        "kind": "feature", "expect": {"kind": "new"},
    })
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["fields"] == ["kind"]
    assert detail["error"].startswith("Kind changed")
    assert detail["current"]["kind"] == "fix"


def test_a_pre_kind_export_imports_as_unclassified(client):
    """A version-11 file could not say what sort of work anything was."""
    legacy = {
        "version": 11,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform Engineering"},
        "projects": [{"id": 1, "name": "Payments", "description": "", "goal": "",
                      "start_date": "2026-01-05", "velocity_override": None,
                      "stage": "active", "track": "Source expansion", "tier": 2,
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [], "deliverables": [], "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    project = client.get("/api/projects").json()[0]
    assert project["kind"] == ""
    assert project["tier"] == 2


def test_kind_survives_a_round_trip(client):
    client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "kind": "enhancement",
    })
    client.post("/api/projects", json={
        "name": "Caching", "start_date": "", "stage": "idea", "kind": "new",
    })
    client.post("/api/projects", json={
        "name": "Ledger", "start_date": "2026-02-02",
    })

    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    for existing in client.get("/api/projects").json():
        client.delete(f"/api/projects/{existing['id']}")
    assert client.post("/api/import", json=exported).status_code == 200

    assert {project["name"]: project["kind"]
            for project in client.get("/api/projects").json()} \
        == {"Payments": "enhancement", "Caching": "new", "Ledger": ""}


# --- owner and challenge (PROMPT.md amendment 10) ---------------------------


def test_an_owner_is_stored_trimmed(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "owner": "  Aisha Rahman ",
    }).json()
    assert project["owner"] == "Aisha Rahman"

    updated = client.put(f"/api/projects/{project['id']}",
                         json={"owner": " Daniel Ong\n"}).json()
    assert updated["owner"] == "Daniel Ong"
    assert make_project(client, "Ledger")["owner"] == ""


def test_an_owner_past_the_limit_is_refused_rather_than_stored(client):
    project = make_project(client)
    response = client.put(f"/api/projects/{project['id']}",
                          json={"owner": "x" * (main.OWNER_MAX + 1)})
    assert response.status_code == 422
    assert client.get(f"/api/projects/{project['id']}").json()["project"]["owner"] == ""
    assert client.put(f"/api/projects/{project['id']}",
                      json={"owner": "x" * main.OWNER_MAX}).status_code == 200


def test_a_challenge_is_stored_on_the_phase(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    assert phase["challenge"] == ""

    text = "Vendor keys late.\nBlocks the nightly load from 2 Oct."
    updated = client.put(f"/api/phases/{phase['id']}", json={"challenge": text}).json()
    assert updated["challenge"] == text


def test_a_whitespace_challenge_reads_as_none(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    updated = client.put(f"/api/phases/{phase['id']}",
                         json={"challenge": "   \n\t "}).json()
    assert updated["challenge"] == ""


def test_owner_and_challenge_change_nothing_a_rule_reads(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 6, 55)
    before = client.get(f"/api/projects/{project['id']}").json()
    stage_before = client.get("/api/projects").json()[0]["derived_stage"]

    client.put(f"/api/projects/{project['id']}", json={"owner": "Aisha Rahman"})
    client.put(f"/api/phases/{phase['id']}", json={"challenge": "Keys late"})
    after = client.get(f"/api/projects/{project['id']}").json()

    assert after["warnings"] == before["warnings"]
    assert [one["start_date"] for one in after["phases"]] \
        == [one["start_date"] for one in before["phases"]]
    assert [one["status"] for one in after["phases"]] \
        == [one["status"] for one in before["phases"]]
    assert client.get("/api/projects").json()[0]["derived_stage"] == stage_before


def test_owner_and_challenge_are_versioned(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    client.put(f"/api/projects/{project['id']}", json={"owner": "Aisha Rahman"})
    client.put(f"/api/phases/{phase['id']}", json={"challenge": "Keys late"})

    owner = client.get("/api/blame/project", params={"ids": project["id"]}) \
        .json()["blame"][str(project["id"])]["owner"]
    assert (owner["old_value"], owner["new_value"]) == ("", "Aisha Rahman")
    challenge = client.get("/api/blame/phase", params={"ids": phase["id"]}) \
        .json()["blame"][str(phase["id"])]["challenge"]
    assert challenge["new_value"] == "Keys late"


def test_a_stale_owner_write_names_the_field(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"owner": "Aisha Rahman"})
    response = client.put(f"/api/projects/{project['id']}", json={
        "owner": "Daniel Ong", "expect": {"owner": ""},
    })
    assert response.status_code == 409
    assert response.json()["detail"]["error"].startswith("Owner changed")


def test_owner_and_challenge_survive_a_round_trip(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "owner": "Aisha Rahman",
    }).json()
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    client.put(f"/api/phases/{phase['id']}", json={"challenge": "Keys late"})

    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    assert exported["projects"][0]["owner"] == "Aisha Rahman"
    assert exported["phases"][0]["challenge"] == "Keys late"

    client.delete(f"/api/projects/{project['id']}")
    assert client.post("/api/import", json=exported).status_code == 200
    assert client.get("/api/projects").json()[0]["owner"] == "Aisha Rahman"
    assert client.get(f"/api/projects/{project['id']}").json()["phases"][0]["challenge"] \
        == "Keys late"


def test_a_pre_owner_export_imports_with_no_owner_or_challenge(client):
    """A version-12 file was written by a tool that could record neither."""
    legacy = {
        "version": 12,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform Engineering"},
        "projects": [{"id": 1, "name": "Payments", "description": "", "goal": "",
                      "start_date": "2026-01-05", "velocity_override": None,
                      "stage": "active", "track": "", "tier": 1, "kind": "fix",
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [{"id": 1, "project_id": 1, "name": "Build", "description": "",
                    "start_date": "2026-01-05", "duration_weeks": 2,
                    "effort_points": 8, "status": "planned", "sort_order": 0}],
        "deliverables": [], "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200
    assert client.get("/api/projects").json()[0]["owner"] == ""
    assert client.get("/api/projects/1").json()["phases"][0]["challenge"] == ""


def test_the_map_node_carries_its_owner_and_challenges(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "owner": "Aisha Rahman",
    }).json()
    build = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    make_phase(client, project["id"], "Ship", "2026-01-19", 1, 3)
    client.put(f"/api/phases/{build['id']}", json={"challenge": "Keys late"})

    node = client.get("/api/graph").json()["projects"][0]
    assert node["owner"] == "Aisha Rahman"
    assert node["challenges"] == [
        {"phase_id": build["id"], "name": "Build", "challenge": "Keys late"}]


def test_a_portfolio_lane_counts_a_challenge_on_an_undated_phase(client):
    """The chart drops undated bars; the lane's count must not drop with them."""
    project = make_project(client)
    make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    undated = make_phase(client, project["id"], "Later", "", 1, 3)
    client.put(f"/api/phases/{undated['id']}", json={"challenge": "Needs a sponsor"})

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert [one["name"] for one in lane["challenges"]] == ["Later"]
    assert lane["owner"] == ""


def test_migrate_adds_owner_and_challenge_to_an_older_file(tmp_path):
    try:
        db.set_db_path(str(tmp_path / "old.db"))
        db.init_db()
        project = db.create_project("Payments", "2026-01-05")
        with db.connect() as connection:
            connection.execute("ALTER TABLE project DROP COLUMN owner")
            connection.execute("ALTER TABLE phase DROP COLUMN challenge")

        db.init_db()   # migrate runs on every open

        assert db.get_project(project["id"])["owner"] == ""
        phase = db.create_phase(project["id"], "Build", "2026-01-05", 2, 8)
        assert phase["challenge"] == ""
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


# --- project notes and the Goal template (amendment 13) -------------------


def test_notes_are_stored_and_start_empty(client):
    project = make_project(client)
    assert project["notes"] == ""

    text = "Vendor contract renews in March.\nPilot is one office only."
    updated = client.put(f"/api/projects/{project['id']}", json={"notes": text}).json()
    assert updated["notes"] == text
    created = client.post("/api/projects", json={
        "name": "Ledger", "start_date": "", "notes": "Read the audit first."}).json()
    assert created["notes"] == "Read the audit first."


def test_notes_and_the_template_change_nothing_a_rule_reads(client):
    project = make_project(client)
    make_phase(client, project["id"], "Design", "2026-01-05", 6, 55)
    before = client.get(f"/api/projects/{project['id']}").json()

    client.put(f"/api/projects/{project['id']}", json={"notes": "Keys late"})
    client.put("/api/settings", json={"project_template": "## Why\nOne line."})
    after = client.get(f"/api/projects/{project['id']}").json()

    assert after["warnings"] == before["warnings"]
    assert after["project"]["goal"] == before["project"]["goal"]
    assert after["project"]["derived_stage"] == before["project"]["derived_stage"]


def test_notes_are_versioned_and_a_stale_write_names_them(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"notes": "First"})

    notes = client.get("/api/blame/project", params={"ids": project["id"]}) \
        .json()["blame"][str(project["id"])]["notes"]
    assert (notes["old_value"], notes["new_value"]) == ("", "First")

    response = client.put(f"/api/projects/{project['id']}", json={
        "notes": "Second", "expect": {"notes": ""},
    })
    assert response.status_code == 409
    assert response.json()["detail"]["error"].startswith("Notes changed")


def test_the_project_template_has_a_default_and_can_be_edited(client):
    settings = client.get(f"/api/projects/{make_project(client)['id']}") \
        .json()["settings"]
    assert settings["project_template"] == db.DEFAULT_PROJECT_TEMPLATE
    assert "## Objective" in settings["project_template"]

    template = "## Goal\nWhy?\n\n## Outcome\nWhat changes?\n"
    saved = client.put("/api/settings", json={"project_template": template}).json()
    assert saved["project_template"] == template
    # Another setting saved later leaves it alone.
    client.put("/api/settings", json={"sprint_length_days": 10})
    assert db.get_settings()["project_template"] == template


def test_notes_and_the_template_survive_a_round_trip(client):
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "notes": "Ask Finance",
        "goal": "## Goal\nFaster payouts.",
    }).json()
    client.put("/api/settings", json={"project_template": "## Goal\nWhy?\n"})

    exported = client.get("/api/export").json()
    assert exported["projects"][0]["notes"] == "Ask Finance"
    assert exported["settings"]["project_template"] == "## Goal\nWhy?\n"

    client.put("/api/settings", json={"project_template": "## Other\n"})
    client.delete(f"/api/projects/{project['id']}")
    assert client.post("/api/import", json=exported).status_code == 200
    restored = client.get(f"/api/projects/{project['id']}").json()
    assert restored["project"]["notes"] == "Ask Finance"
    assert restored["project"]["goal"] == "## Goal\nFaster payouts."
    assert restored["settings"]["project_template"] == "## Goal\nWhy?\n"


def test_an_export_without_a_template_keeps_this_deployments_own(client):
    """A file from before the template must not blank the one in use here."""
    client.put("/api/settings", json={"project_template": "## Ours\n"})
    legacy = {
        "version": 13,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": ""},
        "projects": [{"id": 1, "name": "Payments", "description": "",
                      "goal": "Plain goal", "start_date": "2026-01-05",
                      "velocity_override": None, "stage": "active", "track": "",
                      "tier": 0, "kind": "", "owner": "",
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [], "deliverables": [], "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200
    assert db.get_settings()["project_template"] == "## Ours\n"
    project = client.get("/api/projects/1").json()["project"]
    assert (project["notes"], project["goal"]) == ("", "Plain goal")


def test_a_stale_template_save_is_refused_and_writes_nothing(client):
    """Two people editing the template: the second save names the field."""
    opened = db.get_settings()["project_template"]
    first = client.put("/api/settings", json={
        "project_template": "## Goal\n\n## Risks\n",
        "expect": {"project_template": opened}})
    assert first.status_code == 200
    second = client.put("/api/settings", json={
        "project_template": "## Goal\n\n## Evidence\n",
        "expect": {"project_template": opened}})
    assert second.status_code == 409
    assert "Project template" in second.json()["detail"]["error"]
    assert db.get_settings()["project_template"] == "## Goal\n\n## Risks\n"


def test_a_settings_refusal_never_carries_a_secret(client):
    """The 409 hands back the current row: only the page's own fields."""
    db.update_settings({"sso_client_secret": "s3cret"})
    refused = client.put("/api/settings", json={
        "project_template": "## X\n",
        "expect": {"project_template": "not what is stored",
                   "sso_client_secret": "guess"}})
    assert refused.status_code == 409
    body = refused.json()["detail"]
    assert body["fields"] == ["project_template"]
    assert "s3cret" not in refused.text
    assert all(not key.startswith("sso_") for key in body["current"])


def test_migrate_adds_notes_and_the_default_template_to_an_older_file(tmp_path):
    try:
        db.set_db_path(str(tmp_path / "old.db"))
        db.init_db()
        project = db.create_project("Payments", "2026-01-05", goal="Written before")
        with db.connect() as connection:
            connection.execute("ALTER TABLE project DROP COLUMN notes")
            connection.execute("ALTER TABLE settings DROP COLUMN project_template")

        db.init_db()   # migrate runs on every open

        migrated = db.get_project(project["id"])
        assert (migrated["notes"], migrated["goal"]) == ("", "Written before")
        assert db.get_settings()["project_template"] == db.DEFAULT_PROJECT_TEMPLATE
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_no_last_column_sits_under_a_comment_with_a_comma(tmp_path):
    """SQLite 3.45 and older cut a last column's DROP COLUMN at a comma inside the
    comment above it, and the rewrite fails with "incomplete input". The Docker
    image ships 3.40, so a migration dropping such a column would fail at
    startup there. Newer SQLite is immune, which is why this reads the text
    rather than trying the drop."""
    try:
        db.set_db_path(str(tmp_path / "fresh.db"))
        db.init_db()
        offenders = []
        with db.connect() as connection:
            tables = connection.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = 'table' "
                "AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall()
            for name, sql in tables:
                last = connection.execute(f"PRAGMA table_info({name})").fetchall()[-1][1]
                lines = sql.splitlines()
                where = max(index for index, line in enumerate(lines)
                            if re.match(rf"\s*{re.escape(last)}\s", line))
                above = where - 1
                while above >= 0 and lines[above].strip().startswith("--"):
                    if "," in lines[above]:
                        offenders.append(f"{name}.{last}")
                        break
                    above -= 1
        assert offenders == [], (
            "move the comment above CREATE TABLE, as `phase` does: " + ", ".join(offenders))
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


# --- the planned stage ------------------------------------------------------


def make_planned(client, name="Payments"):
    response = client.post("/api/projects", json={
        "name": name, "start_date": "", "stage": "planned",
    })
    assert response.status_code == 201
    return response.json()


def test_planned_is_stored_and_round_trips(client):
    """The stage the schema rebuild exists for."""
    project = make_planned(client)
    assert project["stage"] == "planned"
    assert client.get(f"/api/projects/{project['id']}").json()["project"]["stage"] \
        == "planned"

    exported = client.get("/api/export").json()
    for existing in client.get("/api/projects").json():
        client.delete(f"/api/projects/{existing['id']}")
    assert client.post("/api/import", json=exported).status_code == 200
    assert client.get("/api/projects").json()[0]["stage"] == "planned"


def test_a_planned_project_reaches_the_staging_tray(client):
    """The point of the stage: committed work with nothing slotted yet."""
    project = make_planned(client)
    make_phase(client, project["id"], "Design", "", 2, 20)
    make_phase(client, project["id"], "Build", "", 4, 40)

    portfolio = client.get("/api/portfolio").json()
    tray = portfolio["unscheduled"]
    assert [entry["project_name"] for entry in tray] == ["Payments"]
    assert tray[0]["total_weeks"] == 6
    # No bars until something is dated -- a swimlane is drawn from phases.
    assert portfolio["phases"] == []


def test_a_planned_project_draws_bars_once_its_phases_are_dated(client):
    project = make_planned(client)
    make_phase(client, project["id"], "Design", "2026-09-07", 2, 20)

    portfolio = client.get("/api/portfolio").json()
    assert [phase["name"] for phase in portfolio["phases"]] == ["Design"]
    assert portfolio["unscheduled"] == []


def test_an_idea_still_stays_off_the_portfolio_entirely(client):
    """Widening SCHEDULABLE_STAGES must not have let ideas in with it."""
    idea = make_direction(client)
    make_phase(client, idea["id"], "Sketch", "2026-09-07", 1, 10)

    portfolio = client.get("/api/portfolio").json()
    assert portfolio["phases"] == []
    assert portfolio["unscheduled"] == []
    assert [project["name"] for project in portfolio["projects"]] == []


def test_planned_sorts_between_live_work_and_ideas(client):
    make_project(client, "Payments", start="2026-01-05")
    make_planned(client, "Caching")
    client.post("/api/projects", json={
        "name": "Telemetry", "start_date": "", "stage": "idea",
    })
    finished = make_project(client, "Ledger", start="2026-01-05")
    client.put(f"/api/projects/{finished['id']}", json=CLOSE_WITHOUT_FINISHING)

    assert [project["name"] for project in client.get("/api/projects").json()] \
        == ["Payments", "Caching", "Telemetry", "Ledger"]


def test_the_stored_stage_and_the_derived_one_both_travel(client):
    """The stored column keeps recording commitment, because the portfolio
    filters on it and a write echoes it back. The ladder rides alongside."""
    project = make_planned(client)
    phase = make_phase(client, project["id"], "Design", "", 2, 20)
    client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Wireframes"})
    db.create_milestone(project["id"], "Private beta")

    listed = client.get("/api/projects").json()[0]
    assert listed["stage"] == "planned"
    assert listed["derived_stage"] == "planned"

    # 'active' is the same commitment as 'planned' as far as the ladder cares:
    # both mean committed, and the dates decide the rest.
    client.put(f"/api/projects/{project['id']}", json={"stage": "active"})
    listed = client.get("/api/projects").json()[0]
    assert listed["stage"] == "active"
    assert listed["derived_stage"] == "planned"


def test_an_unknown_stage_is_still_rejected(client):
    response = client.post("/api/projects", json={"name": "Odd", "stage": "queued"})
    assert response.status_code == 422
    assert "queued" in response.json()["detail"]


def test_promoting_a_direction_keeps_its_id_and_everything_written_on_it(client):
    idea = make_direction(client, "Build caching", track="Developer experience")
    client.put(f"/api/projects/{idea['id']}", json={"goal": "Cut CI to 5 minutes."})

    promoted = client.put(f"/api/projects/{idea['id']}", json={"stage": "active"}).json()
    assert promoted["id"] == idea["id"]
    assert promoted["stage"] == "active"
    assert promoted["track"] == "Developer experience"
    assert promoted["goal"] == "Cut CI to 5 minutes."


def test_a_direction_stays_off_the_portfolio_timeline(client):
    project = make_project(client, start="2026-09-01")
    make_phase(client, project["id"], "Dated", "2026-09-01", 1, 10)
    idea = make_direction(client)
    # Even with a scheduled phase hung off it, an uncommitted idea stays off.
    make_phase(client, idea["id"], "Sketch", "2026-09-01", 1, 10)

    portfolio = client.get("/api/portfolio").json()
    assert [p["id"] for p in portfolio["projects"]] == [project["id"]]
    assert len(portfolio["phases"]) == 1
    assert portfolio["unscheduled_count"] == 0


# --- map view ---------------------------------------------------------------


def test_graph_reports_progress_size_and_what_lands_next(client):
    project = make_project(client, start="2026-01-05")
    client.put(f"/api/projects/{project['id']}", json={"track": "Payments"})
    design = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 60)
    client.put(f"/api/phases/{design['id']}", json={"status": "done"})

    node = client.get("/api/graph").json()["projects"][0]
    assert node["track"] == "Payments"
    assert (node["phases_done"], node["phases_total"]) == (1, 2)
    assert node["effort_points"] == 100
    # Dates are all in the past by the time this runs, so nothing is upcoming.
    assert node["next_date"] is None


def test_graph_carries_the_deliverable_tally_the_node_fills_from(client):
    """How full a node draws. A different question from the phase tally beside it.

    The fill reads ticks rather than `phase.status` because that field is
    maintained by nobody on the real file, so a phase-driven fill draws every
    circle empty. Both tallies travel; neither derives anything (rule 4).
    """
    project = make_project(client, start="2026-01-05")
    design = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    build = make_phase(client, project["id"], "Build", "2026-02-02", 6, 60)
    ticked = add_deliverable(client, design["id"], "Wireframes")
    add_deliverable(client, design["id"], "Prototype")
    add_deliverable(client, build["id"], "Refund flow")
    client.put(f"/api/deliverables/{ticked['id']}", json={"done": True})

    node = client.get("/api/graph").json()["projects"][0]
    assert (node["deliverables_done"], node["deliverables_total"]) == (1, 3)
    # Nothing was closed, so the phase tally disagrees -- which is the point of
    # carrying both.
    assert (node["phases_done"], node["phases_total"]) == (0, 2)
    # Half of Design's two, none of Build's one, over two phases.
    assert node["completion"] == 0.25


def test_the_two_charts_read_one_completion_field(client):
    """The map node and the swimlane must not be able to disagree."""
    project = make_project(client, "Payments", "2026-01-05")
    design = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 55)
    ticked = add_deliverable(client, design["id"], "Wireframes")
    client.put(f"/api/deliverables/{ticked['id']}", json={"done": True})

    lane = client.get("/api/portfolio").json()["projects"][0]
    node = client.get("/api/graph").json()["projects"][0]
    assert lane["completion"] == node["completion"] == 0.5


def test_a_closed_phase_completes_its_share_on_the_map(client):
    """The one place `phase.status` still moves the number: a hand-closed phase."""
    project = make_project(client, "Payments", "2026-01-05")
    first = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-02-02", 6, 55)
    add_deliverable(client, first["id"], "Wireframes")

    assert client.get("/api/graph").json()["projects"][0]["completion"] == 0.0
    client.put(f"/api/phases/{first['id']}", json={"status": "done"})
    # Its deliverable is still unticked; closing the phase counts it whole.
    assert client.get("/api/graph").json()["projects"][0]["completion"] == 0.5


def test_graph_tally_of_a_project_naming_no_deliverables_is_zero_of_zero(client):
    """The map draws no fill for this, rather than an empty one meaning 0%."""
    project = make_project(client, start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)

    node = client.get("/api/graph").json()["projects"][0]
    assert (node["deliverables_done"], node["deliverables_total"]) == (0, 0)


# --- the roadmap mode -------------------------------------------------------


def quarter_of_today(offset_quarters=0):
    """Today's period, so these tests do not go stale on 1 January."""
    today = date.today()
    total = today.year * 4 + (today.month - 1) // 3 + offset_quarters
    return f"{total // 4}-Q{total % 4 + 1}"


def test_graph_carries_the_span_the_roadmap_places_a_project_by(client):
    """Same function the portfolio's swimlanes use, so the two tabs cannot
    disagree about when a project runs."""
    project = make_project(client, "Payments", "2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    make_phase(client, project["id"], "Build", "2026-03-30", 2, 20)

    node = client.get("/api/graph").json()["projects"][0]
    assert node["span_start"] == "2026-01-05"
    assert node["span_end"] == "2026-04-13"
    assert node["quarters"] == ["2026-Q1", "2026-Q2"]

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert (lane["span_start"], lane["span_end"]) == (node["span_start"],
                                                      node["span_end"])


def test_undated_work_belongs_to_no_quarter(client):
    """It lands in the roadmap's undated column rather than being given one."""
    project = make_project(client, "Payments", "")
    make_phase(client, project["id"], "Design", "", 4, 40)

    node = client.get("/api/graph").json()["projects"][0]
    assert (node["span_start"], node["span_end"]) == ("", "")
    assert node["quarters"] == []


def test_the_graph_names_its_quarter_columns_with_their_dates(client):
    """The bounds ride along so the frontend never reimplements the calendar."""
    columns = client.get("/api/graph").json()["quarters"]
    assert [column["period"] for column in columns] == [
        quarter_of_today(), quarter_of_today(1), quarter_of_today(2),
    ]
    assert columns[0]["start"] < columns[0]["end"] < columns[1]["start"]
    assert client.get("/api/graph").json()["quarters_beyond"] == 0


def test_dated_checkpoints_reach_the_roadmap_tagged_with_their_quarter(client):
    """Undated ones are left out: there is no quarter to put them in."""
    project = make_project(client, "Payments", "2026-01-05")
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "v1.0", "target_date": "2026-02-10"})
    client.post(f"/api/projects/{project['id']}/milestones", json={"name": "someday"})

    drawn = client.get("/api/graph").json()["milestones"]
    assert [(item["name"], item["quarter"]) for item in drawn] == [
        ("v1.0", "2026-Q1"),
    ]


def test_an_idea_keeps_its_checkpoint_on_the_map(client):
    """Unlike the portfolio, which filters to committed work: the map draws
    ideas and lets the status filter decide."""
    idea = client.post("/api/projects", json={
        "name": "Someday", "start_date": "", "stage": "idea",
    }).json()
    client.post(f"/api/projects/{idea['id']}/milestones",
                json={"name": "Decide", "target_date": "2026-02-10"})

    assert len(client.get("/api/graph").json()["milestones"]) == 1
    assert client.get("/api/portfolio").json()["milestones"] == []


def test_a_quarter_goal_is_written_by_period_and_read_back_on_the_graph(client):
    written = client.put("/api/quarter-goals/2026-Q3", json={
        "goal": "One platform ingests every source.",
        "target": "v3.0.0 released.",
    })
    assert written.status_code == 200
    assert written.json()["achieved"] == 0

    goals = client.get("/api/graph").json()["quarter_goals"]
    assert goals["2026-Q3"]["goal"] == "One platform ingests every source."


def test_ticking_a_quarter_leaves_what_was_written_in_it(client):
    """The header's tick sends `achieved` alone, and must not blank the text."""
    client.put("/api/quarter-goals/2026-Q3", json={"goal": "Ship it.",
                                                   "target": "Released."})
    ticked = client.put("/api/quarter-goals/2026-Q3", json={"achieved": True}).json()
    assert (ticked["goal"], ticked["target"], ticked["achieved"]) == (
        "Ship it.", "Released.", 1)


def test_a_quarter_with_no_goal_is_an_absent_row(client):
    """One state, not two that look the same on screen."""
    client.put("/api/quarter-goals/2026-Q3", json={"goal": "Ship it."})
    assert client.delete("/api/quarter-goals/2026-Q3").status_code == 204
    assert client.get("/api/quarter-goals").json() == {}


def test_a_malformed_period_is_refused_rather_than_stored(client):
    """Malformed data, not a scheduling opinion -- nobody types a period."""
    for period in ("2026-Q5", "2026-3", "whenever"):
        response = client.put(f"/api/quarter-goals/{period}", json={"goal": "x"})
        assert response.status_code == 422
    assert client.get("/api/quarter-goals").json() == {}


def test_two_people_writing_one_quarter_goal_is_a_409_naming_the_field(client):
    client.put("/api/quarter-goals/2026-Q3", json={"goal": "First wins."})
    clash = client.put("/api/quarter-goals/2026-Q3", json={
        "goal": "Second loses.", "expect": {"goal": "something else"},
    })
    assert clash.status_code == 409
    assert clash.json()["detail"]["fields"] == ["goal"]
    # Refused the write rather than merging it: the stored text is untouched.
    assert client.get("/api/quarter-goals").json()["2026-Q3"]["goal"] == "First wins."


def test_the_first_write_of_a_quarter_states_no_expectation(client):
    """There is no stored text for a concurrent edit to have overtaken."""
    response = client.put("/api/quarter-goals/2026-Q3", json={
        "goal": "New.", "expect": {"goal": "anything at all"},
    })
    assert response.status_code == 200


def test_quarter_goals_survive_the_export_round_trip(client):
    client.put("/api/quarter-goals/2026-Q3", json={
        "goal": "One platform.", "target": "Released.", "achieved": True,
    })
    export = client.get("/api/export").json()
    assert export["version"] == 18
    assert export["quarter_goals"][0]["period"] == "2026-Q3"

    assert client.post("/api/import", json=export).status_code == 200
    restored = client.get("/api/quarter-goals").json()["2026-Q3"]
    assert (restored["goal"], restored["target"], restored["achieved"]) == (
        "One platform.", "Released.", 1)


def test_a_file_written_before_quarter_goals_still_imports(client):
    """A pre-11 export has no goals, which reads as none written."""
    export = client.get("/api/export").json()
    del export["quarter_goals"]
    export["version"] = 10

    assert client.post("/api/import", json=export).status_code == 200
    assert client.get("/api/quarter-goals").json() == {}


def test_graph_next_date_is_the_soonest_boundary_still_ahead(client):
    project = make_project(client, start="2099-01-05")
    make_phase(client, project["id"], "Build", "2099-01-05", 2, 20)
    node = client.get("/api/graph").json()["projects"][0]
    assert node["next_date"] == "2099-01-05"


def test_graph_includes_directions_with_nothing_planned(client):
    make_direction(client, "Build caching", track="Developer experience")
    node = client.get("/api/graph").json()["projects"][0]
    assert node["stage"] == "idea"
    assert (node["phases_done"], node["phases_total"]) == (0, 0)
    assert node["effort_points"] == 0
    assert node["next_date"] is None


def test_graph_carries_dependencies_for_the_hover_highlight(client):
    """The map draws links only on hover, so the payload has to hold them."""
    payments = make_project(client, "Payments", "2026-01-05")
    caching = make_project(client, "Caching", "2026-03-02")
    link(client, payments, caching)

    graph = client.get("/api/graph").json()
    assert len(graph["dependencies"]) == 1

    dependency = graph["dependencies"][0]
    assert dependency["predecessor_project_id"] == payments["id"]
    assert dependency["successor_project_id"] == caching["id"]
    # Names ride along so the map never needs a second fetch to label a link.
    assert dependency["predecessor_name"] == "Payments"
    assert dependency["successor_name"] == "Caching"


def test_graph_dependencies_are_empty_when_nothing_is_linked(client):
    make_project(client, "Payments", "2026-01-05")
    assert client.get("/api/graph").json()["dependencies"] == []


def test_department_name_defaults_empty_and_persists(client):
    assert client.get("/api/graph").json()["department_name"] == ""
    client.put("/api/settings", json={"department_name": "Platform Engineering | Product"})
    assert client.get("/api/graph").json()["department_name"] \
        == "Platform Engineering | Product"


def test_stage_track_and_department_survive_a_round_trip(client):
    client.put("/api/settings", json={"department_name": "Platform Engineering"})
    make_project(client, "Payments")
    make_direction(client, "Build caching", track="Developer experience")

    exported = client.get("/api/export").json()
    assert exported["version"] == 18

    for existing in client.get("/api/projects").json():
        client.delete(f"/api/projects/{existing['id']}")
    assert client.post("/api/import", json=exported).status_code == 200

    reimported = client.get("/api/export").json()
    assert reimported["projects"] == exported["projects"]
    assert reimported["settings"]["department_name"] == "Platform Engineering"


def test_milestones_survive_the_round_trip_with_their_ids(client):
    """Ids are preserved so a milestone stays attached to its project."""
    project = make_project(client, start="2026-01-05")
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Private beta", "target_date": "2026-03-02"})
    client.post(f"/api/projects/{project['id']}/milestones", json={"name": "Launch"})

    exported = client.get("/api/export").json()
    assert [m["name"] for m in exported["milestones"]] == ["Private beta", "Launch"]

    assert client.post("/api/import", json=exported).status_code == 200
    assert client.get("/api/export").json()["milestones"] == exported["milestones"]


def test_a_version_9_export_imports_and_drops_its_drafting_flag(client):
    """v9 is the one version that carried `draft_complete`. It is read and
    discarded rather than translated: inventing a checkpoint to carry the flag
    across would be making up a target the file never named."""
    legacy = {
        "version": 9,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform"},
        "projects": [{"id": 1, "name": "Payments", "description": "", "goal": "",
                      "start_date": "", "velocity_override": None,
                      "stage": "planned", "track": "", "tier": 2,
                      "draft_complete": 1,
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [{"id": 1, "project_id": 1, "name": "Design", "description": "",
                    "start_date": "", "duration_weeks": 4, "effort_points": 40,
                    "status": "planned", "sort_order": 0}],
        "deliverables": [{"id": 1, "phase_id": 1, "name": "Wireframes",
                          "description": "", "done": 0, "sort_order": 0}],
        "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    assert "draft_complete" not in exported["projects"][0]
    assert exported["milestones"] == []
    # A plan that was flagged drafted arrives with nothing to aim at, so the
    # ladder reads it as still drafting. Understating a finished plan is the
    # quieter of the two errors, the same trade the flag itself arrived with.
    assert stages_of(client)[0]["Payments"] == "planning"


def test_a_version_2_export_still_imports(client):
    """Files written before stage/track existed must not need hand-editing."""
    legacy = {
        "version": 2,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14,
                     "v1_tolerance_pct": 5.0, "v5_tolerance_pct": 5.0},
        "projects": [{"id": 1, "name": "Payments", "description": "",
                      "goal": "Ship it.", "start_date": "2026-01-05",
                      "velocity_override": None,
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [], "deliverables": [], "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    project = client.get("/api/projects").json()[0]
    assert project["goal"] == "Ship it."
    # Everything in a v2 file was committed work, so 'active' is the honest read.
    assert project["stage"] == "active"
    assert project["track"] == ""
    assert client.get("/api/graph").json()["department_name"] == ""


def test_a_version_3_export_imports_without_its_deliverable_estimates(client):
    """Deliverables used to carry weeks and points. The fields are ignored now."""
    legacy = {
        "version": 3,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14,
                     "v1_tolerance_pct": 5.0, "v5_tolerance_pct": 5.0},
        "projects": [{"id": 1, "name": "Payments", "description": "",
                      "goal": "", "start_date": "2026-01-05",
                      "velocity_override": None, "stage": "active", "track": "",
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [{"id": 1, "project_id": 1, "name": "Design", "description": "",
                    "start_date": "2026-01-05", "duration_weeks": 4,
                    "effort_points": 40, "status": "planned", "sort_order": 0}],
        "deliverables": [{"id": 1, "phase_id": 1, "name": "Wireframes",
                          "description": "", "duration_weeks": 2.0,
                          "effort_points": 20, "sort_order": 0}],
        "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    deliverable = client.get("/api/export").json()["deliverables"][0]
    assert deliverable["name"] == "Wireframes"
    assert "duration_weeks" not in deliverable
    assert "effort_points" not in deliverable


def test_a_version_4_export_imports_with_every_deliverable_ongoing(client):
    """The tick did not exist yet, and nothing recorded these as finished."""
    legacy = {
        "version": 4,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform"},
        "projects": [{"id": 1, "name": "Payments", "description": "",
                      "goal": "", "start_date": "2026-01-05",
                      "velocity_override": None, "stage": "active", "track": "",
                      "created_at": "2026-01-01T00:00:00+00:00",
                      "updated_at": "2026-01-01T00:00:00+00:00"}],
        "phases": [{"id": 1, "project_id": 1, "name": "Design", "description": "",
                    "start_date": "2026-01-05", "duration_weeks": 4,
                    "effort_points": 40, "status": "done", "sort_order": 0}],
        "deliverables": [{"id": 1, "phase_id": 1, "name": "Wireframes",
                          "description": "", "sort_order": 0}],
        "dependencies": [],
    }
    assert client.post("/api/import", json=legacy).status_code == 200

    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    # Even under a phase marked done -- the tick is the user's to set, and a
    # phase status is not evidence about any particular deliverable.
    assert exported["deliverables"][0]["done"] == 0
    # A version-4 file predates checkpoints, so it names nothing to aim at and
    # the project reads as still being drafted.
    assert exported["milestones"] == []
    assert "draft_complete" not in exported["projects"][0]


def version_5_file(dependencies):
    """A v5 export -- two projects, one phase each -- with phase-level links."""
    def project(project_id, name, start):
        return {"id": project_id, "name": name, "description": "", "goal": "",
                "start_date": start, "velocity_override": None,
                "stage": "active", "track": "",
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00"}

    def phase(phase_id, project_id, name, start):
        return {"id": phase_id, "project_id": project_id, "name": name,
                "description": "", "start_date": start, "duration_weeks": 4,
                "effort_points": 40, "status": "planned", "sort_order": 0}

    return {
        "version": 5,
        "settings": {"default_velocity_points_per_sprint": 20,
                     "sprint_length_days": 14, "v1_tolerance_pct": 5.0,
                     "department_name": "Platform"},
        "projects": [project(1, "Payments", "2026-01-05"),
                     project(2, "Ledger", "2026-03-02")],
        "phases": [phase(1, 1, "Design", "2026-01-05"),
                   phase(2, 1, "Build", "2026-02-02"),
                   phase(3, 2, "Ledger core", "2026-03-02")],
        "deliverables": [],
        "dependencies": dependencies,
    }


def test_a_version_5_export_lifts_phase_dependencies_up_to_projects(client):
    """Phase 2 (Payments) before phase 3 (Ledger) becomes Payments before Ledger."""
    legacy = version_5_file([
        {"id": 1, "predecessor_phase_id": 2, "successor_phase_id": 3},
    ])
    assert client.post("/api/import", json=legacy).status_code == 200

    dependencies = client.get("/api/export").json()["dependencies"]
    assert len(dependencies) == 1
    assert dependencies[0]["predecessor_project_id"] == 1
    assert dependencies[0]["successor_project_id"] == 2
    assert "predecessor_phase_id" not in dependencies[0]


def test_a_version_5_intra_project_dependency_is_discarded(client):
    """Design before Build inside Payments is no longer something we record."""
    legacy = version_5_file([
        {"id": 1, "predecessor_phase_id": 1, "successor_phase_id": 2},
    ])
    assert client.post("/api/import", json=legacy).status_code == 200
    assert client.get("/api/export").json()["dependencies"] == []


def test_version_5_links_folding_onto_the_same_pair_collapse_to_one(client):
    """Two phase links between the same two projects say one thing at this level."""
    legacy = version_5_file([
        {"id": 1, "predecessor_phase_id": 1, "successor_phase_id": 3},
        {"id": 2, "predecessor_phase_id": 2, "successor_phase_id": 3},
    ])
    assert client.post("/api/import", json=legacy).status_code == 200
    assert len(client.get("/api/export").json()["dependencies"]) == 1


# --- editing the track tree --------------------------------------------------
#
# A level is not a record: it exists because projects name it. So both edits are
# a rewrite of `project.track` across a subtree, and what they must never do is
# move a row nobody pointed at.


def make_tracked(client, name, track):
    project = make_project(client, name, "2026-01-05")
    client.put(f"/api/projects/{project['id']}", json={"track": track})
    return project


def tracks_of(client):
    return {project["name"]: project["track"]
            for project in client.get("/api/projects").json()}


def test_inserting_a_level_takes_the_subtree_inside_the_new_one(client):
    make_tracked(client, "Sources", "Source Expansion")
    make_tracked(client, "Pipelines", "Source Expansion / Platform Engineering")
    make_tracked(client, "CI", "Source Expansion / Platform Engineering / CI")

    response = client.post("/api/tracks/insert", json={
        "path": ["Source Expansion", "Platform Engineering"], "name": "Product",
    })
    assert response.status_code == 200
    assert response.json()["moved"] == 2
    assert tracks_of(client) == {
        "Sources": "Source Expansion",
        "Pipelines": "Source Expansion / Product / Platform Engineering",
        "CI": "Source Expansion / Product / Platform Engineering / CI",
    }


def test_a_level_spelt_alike_under_another_parent_does_not_move(client):
    """The map is a tree and a project carries one path, so two levels of the
    same name under different parents are two rings. Only one of them moves."""
    make_tracked(client, "Pipelines", "Source Expansion / Platform Engineering")
    make_tracked(client, "Dashboards", "Reporting / Platform Engineering")

    client.post("/api/tracks/insert", json={
        "path": ["Source Expansion", "Platform Engineering"], "name": "Product",
    })
    assert tracks_of(client)["Dashboards"] == "Reporting / Platform Engineering"


def test_inserting_the_name_of_an_existing_peer_groups_under_it(client):
    """Which is how a second branch joins a level someone made earlier: there is
    no shared node, so grouping is the second insert naming the same level."""
    make_tracked(client, "Sources", "Delivery / Product / Source Expansion")
    make_tracked(client, "Pipelines", "Delivery / Platform Engineering")

    client.post("/api/tracks/insert", json={
        "path": ["Delivery", "Platform Engineering"], "name": "Product",
    })
    assert tracks_of(client)["Pipelines"] == (
        "Delivery / Product / Platform Engineering")


def test_removing_a_level_raises_whatever_was_under_it(client):
    make_tracked(client, "Pipelines", "Source Expansion / Platform Engineering")
    make_tracked(client, "CI", "Source Expansion / Platform Engineering / CI")

    response = client.post("/api/tracks/remove", json={
        "path": ["Source Expansion", "Platform Engineering"], "confirm": True,
    })
    assert response.status_code == 200
    assert tracks_of(client) == {
        "Pipelines": "Source Expansion",
        "CI": "Source Expansion / CI",
    }


def test_removing_the_only_level_leaves_the_project_untracked(client):
    """It removes a level, never a project. Untracked is the honest result, and
    the page says how many before anyone agrees to it."""
    make_tracked(client, "Sources", "Source Expansion")
    client.post("/api/tracks/remove", json={
        "path": ["Source Expansion"], "confirm": True,
    })
    assert tracks_of(client) == {"Sources": ""}
    assert len(client.get("/api/projects").json()) == 1


def test_a_remove_without_confirm_is_refused(client):
    make_tracked(client, "Pipelines", "Source Expansion / Platform Engineering")
    response = client.post("/api/tracks/remove", json={
        "path": ["Source Expansion", "Platform Engineering"],
    })
    assert response.status_code == 400
    assert tracks_of(client)["Pipelines"] == "Source Expansion / Platform Engineering"


def test_a_level_holding_no_project_is_a_404(client):
    make_tracked(client, "Pipelines", "Source Expansion")
    assert client.post("/api/tracks/insert", json={
        "path": ["Nowhere"], "name": "Product"}).status_code == 404
    assert client.post("/api/tracks/remove", json={
        "path": ["Nowhere"], "confirm": True}).status_code == 404


def test_an_inserted_level_cannot_be_a_path(client):
    """One name per press. A slash would ask for two levels at once."""
    make_tracked(client, "Pipelines", "Source Expansion")
    for name in ["Product / Delivery", "  ", ""]:
        response = client.post("/api/tracks/insert", json={
            "path": ["Source Expansion"], "name": name})
        assert response.status_code == 400
    assert tracks_of(client)["Pipelines"] == "Source Expansion"


def test_an_idea_under_the_level_moves_with_the_committed_work(client):
    """A future direction carries a track and the map draws it on the outer
    ring, so a retrack that skipped ideas would split the level in two."""
    idea = client.post("/api/projects", json={
        "name": "Streaming", "stage": "idea",
        "track": "Source Expansion / Platform Engineering"}).json()
    client.post("/api/tracks/insert", json={
        "path": ["Source Expansion", "Platform Engineering"], "name": "Product"})
    assert client.get(f"/api/projects/{idea['id']}").json()["project"]["track"] == (
        "Source Expansion / Product / Platform Engineering")


# --- the fortnight slice -----------------------------------------------------


def fortnight(client, start=None):
    response = client.get("/api/fortnight",
                          params={"start": start} if start else None)
    assert response.status_code == 200
    return response.json()


def test_the_fortnight_returns_a_lane_per_phase_in_the_window(client):
    project = make_project(client, "Payments", "2026-08-03")
    client.put(f"/api/projects/{project['id']}", json={"track": "Core / Billing"})
    build = make_phase(client, project["id"], "Build", "2026-08-04", 1, 10)
    client.post(f"/api/phases/{build['id']}/deliverables",
                json={"name": "Retry + backoff"})

    lanes = fortnight(client, "2026-08-03")["lanes"]
    assert len(lanes) == 1
    lane = lanes[0]
    assert lane["project_name"] == "Payments"
    assert lane["track"] == "Core / Billing"
    assert lane["phase_name"] == "Build"
    assert lane["start_date"] == "2026-08-04"
    assert lane["end_date"] == "2026-08-11"
    assert lane["effort_points"] == 10
    assert lane["band"] == "window"
    assert lane["clipped_start"] is False
    assert [d["name"] for d in lane["deliverables"]] == ["Retry + backoff"]


def test_the_fortnight_snaps_to_a_monday_and_says_that_it_did(client):
    window = fortnight(client, "2026-08-05")["window"]      # a Wednesday
    assert window["requested_start"] == "2026-08-05"
    assert window["start"] == "2026-08-03"
    assert window["end"] == "2026-08-16"
    assert window["lead_out_end"] == "2026-08-23"


def test_the_fortnight_defaults_to_the_monday_of_this_week(client):
    today = date.today()
    window = fortnight(client)["window"]
    assert window["start"] == (today - timedelta(days=today.weekday())).isoformat()
    # Today is inside its own fortnight, so the strip always has a today line.
    assert window["today"] == today.isoformat()


def test_a_garbage_start_is_rejected_rather_than_guessed_at(client):
    assert client.get("/api/fortnight", params={"start": "next week"}).status_code == 422


def test_the_fortnight_leaves_ideas_out(client):
    """The drawer opens off the portfolio chart, which never drew them."""
    idea = make_direction(client, "Build caching")
    client.put(f"/api/projects/{idea['id']}", json={"start_date": "2026-08-03"})
    make_phase(client, idea["id"], "Spike", "2026-08-04", 1, 10)
    client.post(f"/api/projects/{idea['id']}/milestones",
                json={"name": "Decide", "target_date": "2026-08-05"})
    payload = fortnight(client, "2026-08-03")
    assert payload["lanes"] == []
    assert payload["milestones"] == []


def test_the_fortnight_carries_the_checkpoints_dated_in_it(client):
    project = make_project(client, "Payments", "2026-08-03")
    make_phase(client, project["id"], "Build", "2026-08-04", 1, 10)
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Beta", "target_date": "2026-08-12"})
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Launch", "target_date": "2026-08-19"})
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Later", "target_date": "2026-09-30"})
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Someday"})

    scope = fortnight(client, "2026-08-03")["milestones"]
    assert [(one["name"], one["band"]) for one in scope] == [
        ("Beta", "window"), ("Launch", "lead_out"),
    ]
    assert all(set(one) == {
        "id", "name", "target_date", "achieved", "project_id", "project_name",
        "band",
    } for one in scope)


def test_a_checkpoint_is_in_scope_even_with_no_phase_that_fortnight(client):
    """It carries its own date, unlike a deliverable. A project with nothing
    running still has a checkpoint to hit."""
    project = make_project(client, "Payments", "2026-08-03")
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Beta", "target_date": "2026-08-12"})

    payload = fortnight(client, "2026-08-03")
    assert payload["lanes"] == []
    assert [one["name"] for one in payload["milestones"]] == ["Beta"]


def test_the_fortnight_never_sums_points(client):
    """Invariant 2, checked at the boundary: a windowed total is a
    points-per-day constant in disguise, and nothing may add one quietly."""
    project = make_project(client, "Payments", "2026-08-03")
    make_phase(client, project["id"], "Build", "2026-08-04", 1, 10)
    make_phase(client, project["id"], "Ship", "2026-08-11", 1, 10)

    payload = fortnight(client, "2026-08-03")
    assert set(payload) == {"window", "lanes", "milestones"}
    assert set(payload["window"]) == {
        "requested_start", "start", "end", "lead_out_start", "lead_out_end",
        "days", "today",
    }
    assert all(set(lane) == {
        "project_id", "project_name", "track", "phase_id", "phase_name",
        "start_date", "end_date", "effort_points", "duration_weeks", "status",
        "band", "clipped_start", "clipped_end", "deliverables",
    } for lane in payload["lanes"])


def test_the_fortnight_bands_late_work_beside_what_is_running(client):
    project = make_project(client, "Payments", "2026-07-06")
    make_phase(client, project["id"], "Discovery", "2026-07-06", 2, 20)
    make_phase(client, project["id"], "Build", "2026-08-04", 1, 10)
    make_phase(client, project["id"], "Ship", "2026-08-17", 1, 10)

    lanes = fortnight(client, "2026-08-03")["lanes"]
    assert [(lane["phase_name"], lane["band"]) for lane in lanes] == [
        ("Discovery", "overdue"), ("Build", "window"), ("Ship", "lead_out"),
    ]


def test_an_empty_fortnight_still_returns_its_window(client):
    """The strip is the drop target for the tray, so the frame always exists."""
    payload = fortnight(client, "2026-08-03")
    assert payload["lanes"] == []
    assert payload["window"]["start"] == "2026-08-03"


def test_unscheduled_work_stays_off_the_fortnight(client):
    project = make_project(client, "Payments", "2026-08-03")
    make_phase(client, project["id"], "Dated", "2026-08-04", 1, 10)
    make_phase(client, project["id"], "Undated", "", 1, 10)

    lanes = fortnight(client, "2026-08-03")["lanes"]
    assert [lane["phase_name"] for lane in lanes] == ["Dated"]


# --- starting a sprint file --------------------------------------------------


@pytest.fixture
def sprints(tmp_path, monkeypatch):
    """Point the sprint directory somewhere disposable.

    The real one is `sprints/` at the repo root and holds work you have
    actually done, so no test may go near it.
    """
    directory = tmp_path / "sprints"
    monkeypatch.setattr(main, "SPRINTS_DIR", str(directory))
    return directory


def template_body():
    """The template below its heading -- what a new file must reproduce."""
    with open(main.SPRINT_TEMPLATE, encoding="utf-8", newline="") as handle:
        return handle.read().partition("\n")[2]


def start_sprint(client, start="2026-08-03"):
    response = client.post("/api/sprints", json={"start": start})
    assert response.status_code == 201, response.text
    return response.json()


def test_the_first_sprint_file_is_01(client, sprints):
    created = start_sprint(client)
    assert created["number"] == 1
    assert created["name"] == "01.md"
    assert created["path"] == "sprints/01.md"
    assert (sprints / "01.md").exists()


def test_the_heading_carries_the_number_and_the_fortnight(client, sprints):
    start_sprint(client, "2026-08-03")
    first = (sprints / "01.md").read_text(encoding="utf-8").partition("\n")[0]
    # Ends on the handover day -- the day sprint 2 starts, not the day before it.
    assert first == "# Sprint 1 · 2026-08-03 → 2026-08-17"


def test_everything_below_the_heading_is_the_template_untouched(client, sprints):
    """The template is the sprint format. This only fills in the top line."""
    start_sprint(client)
    with open(sprints / "01.md", encoding="utf-8", newline="") as handle:
        assert handle.read().partition("\n")[2] == template_body()


def test_numbering_carries_on_from_the_highest_file_present(client, sprints):
    sprints.mkdir()
    (sprints / "01.md").write_text("done", encoding="utf-8")
    (sprints / "03.md").write_text("done", encoding="utf-8")
    # 4, not 2: a gap is a sprint that was skipped, not a number to reuse.
    assert start_sprint(client)["name"] == "04.md"


def test_names_with_no_number_do_not_count(client, sprints):
    sprints.mkdir()
    (sprints / "notes.md").write_text("scratch", encoding="utf-8")
    assert start_sprint(client)["name"] == "01.md"


def test_a_sprint_file_is_never_overwritten(client, sprints, monkeypatch):
    """Needs the number pinned: 'next after the highest' cannot collide on its
    own, and this guard is here for the case where something else did.

    The second start is the **next** fortnight, not the same one. Reusing it would
    trip the overlap check first and this test would pass without ever reaching the
    exclusive create it exists for.
    """
    start_sprint(client)
    monkeypatch.setattr(main, "next_sprint_number", lambda _: 1)
    response = client.post("/api/sprints", json={"start": "2026-08-17"})
    assert response.status_code == 409
    # The filled-in file is still exactly what it was.
    with open(sprints / "01.md", encoding="utf-8", newline="") as handle:
        assert handle.read().partition("\n")[2] == template_body()


def test_the_sprint_start_is_the_date_it_was_given(client, sprints):
    """Nothing is snapped: the cadence is the team's, and it is not always Monday.

    `validation.fortnight_window` still snaps, and `GET /api/fortnight` still
    wants it to -- the drawer's strip is drawn on Monday week columns. A sprint
    file's heading is not a chart window.
    """
    created = start_sprint(client, "2026-08-05")          # a Wednesday, and it stays one
    assert created["window"]["start"] == "2026-08-05"
    assert created["window"]["end"] == "2026-08-19"
    assert (sprints / "01.md").read_text(encoding="utf-8").partition("\n")[0] \
        == "# Sprint 1 · 2026-08-05 → 2026-08-19"


def test_a_garbage_sprint_start_is_rejected(client, sprints):
    assert client.post("/api/sprints", json={"start": "soon"}).status_code == 422
    assert not sprints.exists()


# --- one team, one sprint at a time ------------------------------------------
#
# Two sprints covering the same day cannot both be run by one team, so creating
# that is refused and existing files that manage it anyway are reported. The dates
# are read back out of the heading `sprint_heading` writes; a heading that cannot
# be read has no window and takes part in nothing.
#
# The **handover day is the exception**: one sprint may end on the day the next
# begins, which is how the sprints are written down. Every window this app
# generates now lands exactly there -- `sprint_window` ends a sprint on its
# successor's first day -- so the allowance is what makes consecutive sprints
# creatable at all. The strictly-back-to-back case is the one that now only
# arrives by hand, and it is written that way below.


def test_a_heading_window_is_read_back_out_of_the_line_it_was_written_on():
    assert main.sprint_window_from_heading("# Sprint 1 · 2026-08-03 → 2026-08-16") \
        == {"start": "2026-08-03", "end": "2026-08-16"}
    # Retitled by hand, but it still says which fortnight it is about.
    assert main.sprint_window_from_heading("# The bad one, 2026-08-03 to 2026-08-16") \
        == {"start": "2026-08-03", "end": "2026-08-16"}


@pytest.mark.parametrize("heading", [
    "# Sprint 1",                                  # no dates at all
    "# Sprint 1 · 2026-08-03",                     # only one
    "# Sprint 1 · 2026-08-16 → 2026-08-03",        # backwards, so not a window
    "# Sprint 1 · 2026-13-01 → 2026-13-14",        # not dates
    "",
])
def test_a_heading_that_cannot_be_read_has_no_window(heading):
    """Lenient like `as_optional_date`: none of these is guessed at."""
    assert main.sprint_window_from_heading(heading) is None


def test_a_fortnight_overlapping_a_sprint_on_disk_is_refused(client, sprints):
    start_sprint(client, "2026-08-03")                     # covers 03 -> 17 Aug
    response = client.post("/api/sprints", json={"start": "2026-08-10"})
    assert response.status_code == 409
    assert "one sprint at a time" in response.json()["detail"]
    assert "sprint 1" in response.json()["detail"]
    # Refused means nothing was written, not written and then complained about.
    assert sorted(path.name for path in sprints.iterdir()) == ["01.md"]


def test_the_very_same_fortnight_is_an_overlap_too(client, sprints):
    start_sprint(client, "2026-08-03")
    assert client.post("/api/sprints", json={"start": "2026-08-03"}).status_code == 409
    assert sorted(path.name for path in sprints.iterdir()) == ["01.md"]


def test_back_to_back_fortnights_are_not_an_overlap(client, sprints):
    """One ending the day *before* the next begins is still fine.

    Written by hand: a generated window ends on the handover day now, so a gapless
    pair that does not share a day only arrives by editing a heading.
    """
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-16\n")
    created = start_sprint(client, "2026-08-17")           # 17 -> 31 Aug
    assert created["name"] == "02.md"
    assert (sprints / "02.md").exists()


def test_a_shared_handover_day_is_not_an_overlap(client, sprints):
    """`... -> 17 Aug` then `17 Aug -> ...` is one day of planning, not two sprints.

    **This is the cadence, created twice through the API.** A sprint ends on the
    day the next one starts, so continuing a cadence means asking for a fortnight
    that begins on the previous sprint's end date -- and it has to be accepted, or
    the app could not start a second sprint at all.
    """
    first = start_sprint(client, "2026-08-03")
    assert first["window"]["end"] == "2026-08-17"

    created = start_sprint(client, first["window"]["end"])
    assert created["window"]["start"] == "2026-08-17"      # the day 01.md ends
    assert created["window"]["end"] == "2026-08-31"
    assert created["name"] == "02.md"
    assert (sprints / "02.md").exists()


def test_the_cadence_keeps_the_weekday_it_started_on(client, sprints):
    """Wednesday to Wednesday, sprint after sprint, with nothing snapping it back.

    The point of the unsnapped start: a team whose sync is on a Wednesday plans on
    Wednesdays, and the file headings say so.
    """
    made = []
    start = "2026-08-12"                                   # a Wednesday
    for _ in range(3):
        created = start_sprint(client, start)
        made.append((created["window"]["start"], created["window"]["end"]))
        start = created["window"]["end"]                   # hand over, carry on

    assert made == [
        ("2026-08-12", "2026-08-26"),
        ("2026-08-26", "2026-09-09"),
        ("2026-09-09", "2026-09-23"),
    ]


def test_one_day_past_the_handover_is_still_an_overlap(client, sprints):
    """The allowance is the touching endpoint alone, not a day of slack."""
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-07-27 → 2026-08-11\n")
    response = client.post("/api/sprints", json={"start": "2026-08-10"})
    assert response.status_code == 409
    assert "one sprint at a time" in response.json()["detail"]
    assert sorted(path.name for path in sprints.iterdir()) == ["01.md"]


def test_a_one_day_sprint_inside_another_is_an_overlap():
    """A single shared day is only forgiven at an endpoint -- nested is not that."""
    outer = {"start": "2026-08-03", "end": "2026-08-16"}
    inner = {"start": "2026-08-10", "end": "2026-08-10"}
    assert main.windows_overlap(outer, inner)
    assert main.windows_overlap(inner, outer)


def test_a_file_whose_heading_cannot_be_read_blocks_nothing(client, sprints):
    """It might cover those days. Guessing that it does would refuse a real sprint
    on the strength of an invented window."""
    write_sprint(sprints, "01.md", "# notes to self\n\nnothing here yet.\n")
    assert start_sprint(client, "2026-08-03")["name"] == "02.md"


def test_the_list_reports_the_window_and_who_it_overlaps(client, sprints):
    # Written by hand, because the app refuses to create this state.
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-16\n")
    write_sprint(sprints, "02.md", "# Sprint 2 · 2026-08-10 → 2026-08-23\n")
    write_sprint(sprints, "03.md", "# Sprint 3 · 2026-08-24 → 2026-09-06\n")

    listed = {file["number"]: file for file in client.get("/api/sprints").json()}
    assert listed[1]["window"] == {"start": "2026-08-03", "end": "2026-08-16"}
    # Reported at both ends, so opening either file tells you.
    assert listed[1]["overlaps"] == [2]
    assert listed[2]["overlaps"] == [1]
    # Back to back with 2, and nowhere near 1.
    assert listed[3]["overlaps"] == []


def test_the_list_does_not_report_a_shared_handover_day(client, sprints):
    """The convention the sprints are actually written in must read as clean."""
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-06-17 → 2026-07-01\n")
    write_sprint(sprints, "02.md", "# Sprint 2 · 2026-07-01 → 2026-07-15\n")
    listed = {file["number"]: file for file in client.get("/api/sprints").json()}
    assert listed[1]["overlaps"] == []
    assert listed[2]["overlaps"] == []


def test_a_file_with_no_readable_window_overlaps_nothing(client, sprints):
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-16\n")
    write_sprint(sprints, "02.md", "# untitled\n")
    listed = {file["number"]: file for file in client.get("/api/sprints").json()}
    assert listed[2]["window"] is None
    assert listed[2]["overlaps"] == []
    assert listed[1]["overlaps"] == []


# --- reading and writing a sprint file ---------------------------------------

SPRINT_FILE = """# Sprint 3 · 2026-08-10 → 2026-08-23

**Goal:** something.

| Person | Days |
|---|---|
| @qh | 10 |
"""


def write_sprint(sprints, name="03.md", text=SPRINT_FILE):
    sprints.mkdir(exist_ok=True)
    path = sprints / name
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return path


def read_sprint(client, number=3):
    response = client.get(f"/api/sprints/{number}")
    assert response.status_code == 200, response.text
    return response.json()


def test_the_sprint_list_is_sorted_and_carries_headings(client, sprints):
    write_sprint(sprints, "10.md", "# Sprint 10 · later\n")
    write_sprint(sprints, "03.md")
    listed = client.get("/api/sprints").json()
    assert [row["number"] for row in listed] == [3, 10]
    assert listed[0]["heading"] == "Sprint 3 · 2026-08-10 → 2026-08-23"
    assert listed[1]["name"] == "10.md"


def test_the_sprint_list_is_empty_before_any_sprint_exists(client, sprints):
    assert client.get("/api/sprints").json() == []


def test_a_name_with_no_number_is_ignored_but_left_alone(client, sprints):
    write_sprint(sprints, "notes.md", "scratch\n")
    assert client.get("/api/sprints").json() == []
    assert (sprints / "notes.md").exists()


def test_reading_a_sprint_returns_its_text_and_its_blocks(client, sprints):
    write_sprint(sprints)
    payload = read_sprint(client)
    assert payload["text"] == SPRINT_FILE
    assert [block["type"] for block in payload["blocks"]] == [
        "heading",
        "paragraph",
        "table",
    ]
    assert payload["blocks"][2]["table"]["head"] == ["Person", "Days"]
    assert payload["mtime"] > 0


def test_reading_a_missing_sprint_is_a_404(client, sprints):
    assert client.get("/api/sprints/7").status_code == 404


def test_saving_a_sprint_persists_it_and_returns_a_new_mtime(client, sprints):
    path = write_sprint(sprints)
    payload = read_sprint(client)
    edited = SPRINT_FILE.replace("something", "something else")

    response = client.put("/api/sprints/3", json={"text": edited, "mtime": payload["mtime"]})
    assert response.status_code == 200, response.text
    with open(path, encoding="utf-8", newline="") as handle:
        assert handle.read() == edited
    assert response.json()["mtime"] == os.path.getmtime(path)


def test_a_stale_mtime_is_a_409_and_the_file_is_untouched(client, sprints):
    """The AI review script reads these files and you will edit them by hand, so
    the app never decides whose version wins."""
    path = write_sprint(sprints)
    response = client.put("/api/sprints/3", json={"text": "clobbered", "mtime": 1.0})
    assert response.status_code == 409
    assert response.json()["detail"]["mtime"] == os.path.getmtime(path)
    with open(path, encoding="utf-8", newline="") as handle:
        assert handle.read() == SPRINT_FILE


def test_saving_leaves_no_temporary_file_behind(client, sprints):
    write_sprint(sprints)
    payload = read_sprint(client)
    client.put("/api/sprints/3", json={"text": "edited\n", "mtime": payload["mtime"]})
    left = sorted(path.name for path in sprints.iterdir())
    # `.history` is the file's older selves and is meant to be there -- see
    # PROMPT.md amendment 9. The scratch file the atomic write renames from is
    # not, which is what this has always been guarding.
    assert left == [".history", "03.md"]
    assert not any(name.endswith(".tmp") for name in left)


def test_saving_a_missing_sprint_is_a_404_and_creates_nothing(client, sprints):
    sprints.mkdir()
    response = client.put("/api/sprints/7", json={"text": "new", "mtime": 0.0})
    assert response.status_code == 404
    assert list(sprints.iterdir()) == []


@pytest.mark.parametrize("read", ["/api/sprints/{number}", "/api/sprints/{number}/page",
                                  "/api/template"])
def test_a_save_landing_while_a_file_is_read_is_never_taken_for_the_text_before_it(
        client, sprints, template, monkeypatch, read):
    """The old text must not go out with the new save's mtime: a save quoting it would pass."""
    number = client.post("/api/sprints", json={"start": "2026-07-27"}).json()["number"]
    path = template if "template" in read else sprints / f"{number:02d}.md"
    real, landed = main.read_sprint_file, []

    def read_then_somebody_saves(asked):
        text = real(asked)
        if not landed and os.path.samefile(asked, path):
            landed.append(True)
            stat = os.stat(asked)
            os.utime(asked, (stat.st_atime, stat.st_mtime + 5))
        return text

    before = os.path.getmtime(path)
    monkeypatch.setattr(main, "read_sprint_file", read_then_somebody_saves)
    found = client.get(read.format(number=number)).json()
    assert landed and os.path.getmtime(path) != before
    assert found["mtime"] == before


def test_saving_without_an_mtime_is_rejected(client, sprints):
    # The guard is not optional: a caller cannot save by leaving it out.
    write_sprint(sprints)
    assert client.put("/api/sprints/3", json={"text": "edited"}).status_code == 422


def test_line_endings_survive_a_save(client, sprints):
    text = SPRINT_FILE.replace("\n", "\r\n")
    path = write_sprint(sprints, text=text)
    payload = read_sprint(client)
    client.put("/api/sprints/3", json={"text": payload["text"], "mtime": payload["mtime"]})
    with open(path, encoding="utf-8", newline="") as handle:
        assert handle.read() == text


# --- the template ------------------------------------------------------------
#
# The one openable file that is not a sprint. Same two verbs and the same mtime
# guard, on `templates/sprint.md` -- which is checked into git and edited by hand
# as well, so **no test may go near the real one**: the fixture below points the
# module-level path at `tmp_path`, the same shape the `sprints` fixture uses.

TEMPLATE_FILE = """# Sprint N · YYYY-MM-DD → YYYY-MM-DD

## 1. Sprint Goal

**Sprint Goal:**
"""


@pytest.fixture
def template(tmp_path, monkeypatch):
    path = tmp_path / "template" / "sprint.md"
    path.parent.mkdir()
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(TEMPLATE_FILE)
    monkeypatch.setattr(main, "SPRINT_TEMPLATE", str(path))
    return path


def read_template(client):
    response = client.get("/api/template")
    assert response.status_code == 200, response.text
    return response.json()


def test_reading_the_template_returns_its_text_and_its_blocks(client, template):
    payload = read_template(client)
    assert payload["text"] == TEMPLATE_FILE
    assert payload["path"] == "templates/sprint.md"
    assert [block["type"] for block in payload["blocks"]] == [
        "heading",
        "heading",
        "paragraph",
    ]
    assert payload["mtime"] > 0


def test_saving_the_template_persists_it_and_returns_a_new_mtime(client, template):
    payload = read_template(client)
    edited = TEMPLATE_FILE.replace("Sprint Goal", "Goal")

    response = client.put("/api/template", json={"text": edited, "mtime": payload["mtime"]})
    assert response.status_code == 200, response.text
    with open(template, encoding="utf-8", newline="") as handle:
        assert handle.read() == edited
    assert response.json()["mtime"] == os.path.getmtime(template)


def test_a_stale_template_mtime_is_a_409_and_the_file_is_untouched(client, template):
    """The template is checked in and hand-edited, so the app does not decide
    whose version wins here either."""
    response = client.put("/api/template", json={"text": "clobbered", "mtime": 1.0})
    assert response.status_code == 409
    assert response.json()["detail"]["mtime"] == os.path.getmtime(template)
    with open(template, encoding="utf-8", newline="") as handle:
        assert handle.read() == TEMPLATE_FILE


def test_a_missing_template_is_a_500_at_both_verbs(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "SPRINT_TEMPLATE", str(tmp_path / "gone.md"))
    assert client.get("/api/template").status_code == 500
    assert client.put("/api/template", json={"text": "x", "mtime": 0.0}).status_code == 500
    assert not (tmp_path / "gone.md").exists()


def test_editing_the_template_changes_what_the_next_sprint_copies(client, sprints, template):
    """The whole point of the route: a new file is a copy of whatever is in the
    template *now*, and no file already on disk is touched by the edit."""
    first = start_sprint(client, "2026-08-03")
    payload = read_template(client)
    client.put("/api/template", json={
        "text": TEMPLATE_FILE + "\n## 7. Anything else\n",
        "mtime": payload["mtime"],
    })

    start_sprint(client, "2026-08-17")
    assert "## 7. Anything else" in (sprints / "02.md").read_text(encoding="utf-8")
    # The sprint written before the edit still says what it said.
    assert "## 7. Anything else" not in (sprints / first["name"]).read_text(encoding="utf-8")


def test_split_turns_one_edited_block_into_several(client):
    blocks = client.post(
        "/api/sprints/split", json={"text": "one\n\ntwo\n\nthree"}
    ).json()["blocks"]
    assert [block["raw"] for block in blocks] == ["one", "two", "three"]


def test_split_changes_the_type_when_a_heading_is_typed(client):
    blocks = client.post("/api/sprints/split", json={"text": "## Capacity"}).json()["blocks"]
    assert [block["type"] for block in blocks] == ["heading"]
    assert "<h2>" in blocks[0]["html"]


def test_an_edited_grid_comes_back_as_aligned_markdown(client):
    blocks = client.post(
        "/api/sprints/table",
        json={"head": ["Person", "Days"], "align": ["", "right"], "rows": [["@qh", "10"]]},
    ).json()["blocks"]
    assert [block["type"] for block in blocks] == ["table"]
    # The right-aligned column pads on the left, so its numbers line up in the
    # file the same way they line up when the table is rendered.
    assert blocks[0]["raw"].splitlines() == [
        "| Person | Days |",
        "| ------ | ---: |",
        "| @qh    |   10 |",
    ]


def test_an_empty_grid_is_rejected_rather_than_written_as_pipes(client):
    response = client.post("/api/sprints/table", json={"head": [], "align": [], "rows": []})
    assert response.status_code == 422


# --- block-addressed writes ---------------------------------------------------
#
# The same file, written one run of blocks at a time. Whole-file PUT is
# untouched above; this is the finer door, and its only two outcomes are the
# right block and a 409.

SPLICE_FILE = """# Sprint 1 · 2026-08-03 → 2026-08-17

## 1. Sprint Goal

- [ ] Token refresh on the auth API
"""


@pytest.fixture
def splice_file(sprints):
    """One sprint file on disk, in the disposable directory."""
    return write_sprint(sprints, "01.md", SPLICE_FILE)


def file_text(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def tick():
    return {
        "at": 2,
        "expect": ["- [ ] Token refresh on the auth API"],
        "blocks": [{"raw": "- [x] Token refresh on the auth API"}],
    }


def test_a_splice_writes_one_block_and_leaves_the_rest_of_the_file_alone(client, splice_file):
    response = client.patch("/api/sprints/1/blocks", json=tick())
    assert response.status_code == 200, response.text
    assert file_text(splice_file) == SPLICE_FILE.replace("- [ ]", "- [x]")


def test_the_reply_carries_the_new_mtime_the_index_and_the_whole_block_list(client, splice_file):
    payload = client.patch("/api/sprints/1/blocks", json=tick()).json()
    assert payload["mtime"] == os.path.getmtime(splice_file)
    assert payload["at"] == 2
    # The whole document, so the caller re-syncs without a second GET.
    assert [block["raw"] for block in payload["blocks"]] == [
        "# Sprint 1 · 2026-08-03 → 2026-08-17",
        "## 1. Sprint Goal",
        "- [x] Token refresh on the auth API",
    ]


def test_a_block_that_moved_is_still_written(client, splice_file):
    """Someone inserted a section above. The write lands on the same block."""
    client.patch("/api/sprints/1/blocks", json={
        "at": 1, "expect": [], "blocks": [{"raw": "## 0. Notes"}]})
    response = client.patch("/api/sprints/1/blocks", json=tick())
    assert response.status_code == 200, response.text
    # Asked for block 2, applied at 3.
    assert response.json()["at"] == 3
    assert "- [x] Token refresh on the auth API" in file_text(splice_file)
    assert "## 0. Notes" in file_text(splice_file)


def test_a_stale_expectation_is_a_409_carrying_the_file_as_it_stands(client, splice_file):
    response = client.patch("/api/sprints/1/blocks", json={
        "at": 2,
        "expect": ["- [ ] Something nobody wrote"],
        "blocks": [{"raw": "- [x] Something nobody wrote"}],
    })
    assert response.status_code == 409
    current = response.json()["detail"]["current"]
    assert current["text"] == SPLICE_FILE
    assert current["mtime"] == os.path.getmtime(splice_file)
    assert [block["raw"] for block in current["blocks"]][0].startswith("# Sprint 1")
    # Refused, so nothing was written.
    assert file_text(splice_file) == SPLICE_FILE


def test_two_identical_blocks_are_refused_rather_than_guessed_at(client, splice_file):
    with open(splice_file, "w", encoding="utf-8", newline="") as handle:
        handle.write("- \n\n## Middle\n\n- \n")
    response = client.patch("/api/sprints/1/blocks", json={
        "at": 1, "expect": ["- "], "blocks": [{"raw": "- typed"}]})
    assert response.status_code == 409
    assert "guess" in response.json()["detail"]["error"]


def test_an_insert_and_a_delete_are_the_same_operation(client, splice_file):
    added = client.patch("/api/sprints/1/blocks", json={
        "at": 3, "expect": [], "blocks": [{"raw": "## 2. What happened"}]})
    assert added.status_code == 200, added.text
    assert file_text(splice_file).endswith("## 2. What happened\n")

    removed = client.patch("/api/sprints/1/blocks", json={
        "at": 3, "expect": ["## 2. What happened"], "blocks": []})
    assert removed.status_code == 200, removed.text
    assert file_text(splice_file) == SPLICE_FILE


def test_a_splice_against_a_sprint_that_is_not_on_disk_is_a_404(client, sprints):
    sprints.mkdir(exist_ok=True)
    assert client.patch("/api/sprints/7/blocks", json=tick()).status_code == 404


def test_a_write_that_lands_mid_splice_is_re_read_and_both_survive(
    client, splice_file, monkeypatch
):
    """The retry, forced: somebody else's write lands between this one's read and
    its write. Ours is recomputed against the new text rather than clobbering it."""
    real_read = main.read_sprint_file
    reads = []

    def read_and_meddle(path):
        text = real_read(path)
        reads.append(path)
        if len(reads) == 1:
            main.write_sprint_file(path, text.replace("## 1. Sprint Goal", "## 1. Goal"))
        return text

    monkeypatch.setattr(main, "read_sprint_file", read_and_meddle)
    response = client.patch("/api/sprints/1/blocks", json=tick())
    assert response.status_code == 200, response.text

    text = file_text(splice_file)
    assert "## 1. Goal" in text  # the other write survived
    assert "- [x] Token refresh on the auth API" in text  # and so did this one


def test_a_file_that_keeps_moving_is_refused_rather_than_retried_forever(
    client, splice_file, monkeypatch
):
    """One retry. Contention becomes a visible refusal rather than a loop."""
    real_read = main.read_sprint_file
    version = [0]

    def read_and_meddle(path):
        text = real_read(path)
        version[0] += 1
        main.write_sprint_file(path, text + f"\n\nEdit {version[0]}\n")
        return text

    monkeypatch.setattr(main, "read_sprint_file", read_and_meddle)
    response = client.patch("/api/sprints/1/blocks", json=tick())

    assert response.status_code == 409
    assert "being written to" in response.json()["detail"]["error"]
    assert "- [x]" not in file_text(splice_file)


def test_the_template_takes_the_same_splice(client, template):
    response = client.patch("/api/template/blocks", json={
        "at": 2, "expect": ["**Sprint Goal:**"], "blocks": [{"raw": "**Goal:**"}]})
    assert response.status_code == 200, response.text
    assert file_text(template) == TEMPLATE_FILE.replace("**Sprint Goal:**", "**Goal:**")


def test_a_splice_leaves_the_whole_file_route_working(client, splice_file):
    """PUT still writes whole files, and still refuses a stale mtime, after a splice.

    Deliberately not asserting that the mtime the caller read *before* the splice
    is now stale: two writes inside one clock tick can share an mtime, which is a
    hole in that guard rather than in this one -- `apply_splice` compares the text.
    """
    assert client.patch("/api/sprints/1/blocks", json=tick()).status_code == 200
    assert client.put("/api/sprints/1", json={
        "text": "clobbered", "mtime": 1.0}).status_code == 409
    assert file_text(splice_file) == SPLICE_FILE.replace("- [ ]", "- [x]")

    fresh = client.get("/api/sprints/1").json()
    assert client.put("/api/sprints/1", json={
        "text": "# Sprint 1\n", "mtime": fresh["mtime"]}).status_code == 200
    assert file_text(splice_file) == "# Sprint 1\n"


# --- cell-addressed writes ----------------------------------------------------
#
# One door finer than a splice, and for the same reason the roadmap's guard is
# per field: a table is one block, so two people in two of its cells were one
# write refusing the other. Here they are two writes that both land, and the
# only 409 left is a cell whose own text moved.

CELL_FILE = """# Sprint 1 · 2026-08-03 → 2026-08-17

## 2. Capacity

| Person | Days | Notes    |
| ------ | ---: | -------- |
| @qh    |   10 | on leave |
| @sam   |    8 |          |
"""


@pytest.fixture
def cell_file(sprints):
    return write_sprint(sprints, "01.md", CELL_FILE)


def cells(at, head, written):
    return {"at": at, "head": head, "cells": written}


def capacity_cell(r, c, expect, text):
    return {"r": r, "c": c, "expect": expect, "text": text}


def table_of(client, number=1):
    """The capacity table as it now stands on disk."""
    blocks = client.get(f"/api/sprints/{number}").json()["blocks"]
    return next(block["table"] for block in blocks if block["type"] == "table")


CAPACITY_HEAD = ["Person", "Days", "Notes"]

# Where the capacity table sits in `CELL_FILE`: heading, heading, table.
CAPACITY_AT = 2


def test_a_cell_write_changes_one_cell_and_leaves_the_file_alone(client, cell_file):
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(0, 1, "10", "12")]))
    assert response.status_code == 200, response.text
    assert file_text(cell_file) == CELL_FILE.replace("|   10 |", "|   12 |")


def test_two_people_in_two_cells_of_one_table_both_land(client, cell_file):
    """The whole point: this pair was a 409 when the block was the unit."""
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(0, 1, "10", "12")])).status_code == 200
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(1, 2, "", "back Tue")])).status_code == 200

    assert table_of(client)["rows"] == [["@qh", "12", "on leave"], ["@sam", "8", "back Tue"]]


def test_a_cell_that_moved_is_refused_and_nothing_is_written(client, cell_file):
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(0, 1, "10", "12")])).status_code == 200

    stale = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(0, 1, "10", "20")]))
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert "Column 2 of row 1" in detail["error"]
    # The refusal carries the file as it stands, exactly as a splice's does.
    assert detail["current"]["text"] == CELL_FILE.replace("|   10 |", "|   12 |")
    assert file_text(cell_file) == CELL_FILE.replace("|   10 |", "|   12 |")


def test_the_header_is_written_as_row_minus_one(client, cell_file):
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(-1, 2, "Notes", "Comment")]))
    assert response.status_code == 200, response.text
    assert table_of(client)["head"] == ["Person", "Days", "Comment"]


def test_a_cell_write_finds_its_table_after_something_is_inserted_above(client, cell_file):
    """`at` is a hint; the header row is the name -- `find_run`'s reasoning, one down."""
    assert client.patch("/api/sprints/1/blocks", json={
        "at": 0, "expect": [], "blocks": [{"raw": "Note above."}]}).status_code == 200

    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(0, 1, "10", "12")]))
    assert response.status_code == 200, response.text
    assert table_of(client)["rows"][0] == ["@qh", "12", "on leave"]


def test_a_table_that_is_gone_is_refused(client, cell_file):
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, ["Nothing", "Here"], [capacity_cell(0, 0, "", "x")]))
    assert response.status_code == 409
    assert "not in the file" in response.json()["detail"]["error"]


def test_a_cell_off_the_end_of_the_grid_is_refused(client, cell_file):
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD, [capacity_cell(9, 0, "", "x")]))
    assert response.status_code == 409
    assert file_text(cell_file) == CELL_FILE


def test_a_cell_write_announces_the_splice_and_the_cells_it_wrote(client, cell_file):
    """Other pages apply it as a splice; the cell list is what lets one merge it."""
    with client.websocket_connect("/ws") as socket:
        assert client.patch("/api/sprints/1/cells", json=cells(
            CAPACITY_AT, CAPACITY_HEAD,
            [capacity_cell(0, 1, "10", "12")])).status_code == 200
        message = next_change(socket)

    assert message["scope"] == "sprint"
    assert message["key"] == 1
    splice = message["splice"]
    assert splice["at"] == CAPACITY_AT
    assert splice["expect"] == [CELL_FILE.split("\n\n")[2].rstrip("\n")]
    assert splice["blocks"][0]["raw"].splitlines()[2] == "| @qh    |   12 | on leave |"
    assert splice["cells"] == [{"r": 0, "c": 1, "expect": "10", "text": "12"}]


def test_a_cell_named_only_to_be_sure_of_its_row_guards_and_is_not_announced(client, cell_file):
    """The row's other cells go along unchanged, so a blank cell cannot match on
    the wrong row. Announcing one would write it over what somebody is typing there."""
    with client.websocket_connect("/ws") as socket:
        assert client.patch("/api/sprints/1/cells", json=cells(
            CAPACITY_AT, CAPACITY_HEAD,
            [capacity_cell(0, 1, "10", "12"), capacity_cell(0, 0, "@qh", "@qh")])).status_code == 200
        message = next_change(socket)
    assert message["splice"]["cells"] == [{"r": 0, "c": 1, "expect": "10", "text": "12"}]
    assert db.list_sprint_edits("01.md")[0]["summary"] == "wrote 1 cell(s)"

    before = file_text(cell_file)
    refused = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, CAPACITY_HEAD,
        [capacity_cell(0, 1, "12", "9"), capacity_cell(0, 0, "@sam", "@sam")]))
    assert refused.status_code == 409 and file_text(cell_file) == before


# A Total row is recalculated by the server on every write that serialises its
# table, so two people changing two SP cells never meet on the Total cell.

TOTAL_FILE = """# Sprint 1 · 2026-08-03 → 2026-08-17

## 4. Enablement

| Work      | SP  |
| --------- | --: |
| SSO       |   5 |
| Deploy    |   3 |
| Restore   | TBD |
| Runbook   |   2 |
| **Total** |  10 |
"""

TOTAL_HEAD = ["Work", "SP"]


@pytest.fixture
def total_file(sprints):
    return write_sprint(sprints, "01.md", TOTAL_FILE)


def test_a_cell_write_recalculates_the_total_row(client, total_file):
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, TOTAL_HEAD, [capacity_cell(0, 1, "5", "6")]))
    assert response.status_code == 200, response.text
    assert table_of(client)["rows"][-1] == ["**Total**", "11"]


def test_two_people_in_two_sp_cells_both_land_and_the_total_is_both(client, total_file):
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, TOTAL_HEAD, [capacity_cell(0, 1, "5", "6")])).status_code == 200
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, TOTAL_HEAD, [capacity_cell(1, 1, "3", "4")])).status_code == 200
    assert table_of(client)["rows"][-1] == ["**Total**", "12"]


def test_switching_a_total_off_lands_after_somebody_moved_it(client, total_file):
    assert client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, TOTAL_HEAD, [capacity_cell(0, 1, "5", "6")])).status_code == 200
    # Quoted as the 10 this page last saw; the file now says 11.
    response = client.patch("/api/sprints/1/cells", json=cells(
        CAPACITY_AT, TOTAL_HEAD, [capacity_cell(4, 1, "10", "")]))
    assert response.status_code == 200, response.text
    assert table_of(client)["rows"][-1] == ["**Total**", ""]


def test_a_structural_edit_writes_the_real_total(client):
    """The grid comes back through `/api/sprints/table` whenever its shape moved."""
    response = client.post("/api/sprints/table", json={
        "head": ["Work", "SP"], "align": ["", "right"],
        "rows": [["SSO", "5"], ["Deploy", "3"], ["New", ""], ["**Total**", "99"]],
    })
    assert response.status_code == 200, response.text
    assert response.json()["blocks"][0]["table"]["rows"][-1] == ["**Total**", "8"]


def test_the_announced_splice_carries_the_recalculated_total(client, total_file):
    with client.websocket_connect("/ws") as socket:
        assert client.patch("/api/sprints/1/cells", json=cells(
            CAPACITY_AT, TOTAL_HEAD, [capacity_cell(0, 1, "5", "6")])).status_code == 200
        message = next_change(socket)
    assert message["splice"]["blocks"][0]["table"]["rows"][-1] == ["**Total**", "11"]


TEMPLATE_WITH_TABLE = """# Sprint N · YYYY-MM-DD → YYYY-MM-DD

## 2. Capacity

| Person | Days |
| ------ | ---- |
| @you   |      |
"""


@pytest.fixture
def template_with_table(tmp_path, monkeypatch):
    path = tmp_path / "template" / "sprint.md"
    path.parent.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(TEMPLATE_WITH_TABLE)
    monkeypatch.setattr(main, "SPRINT_TEMPLATE", str(path))
    return path


def test_the_template_takes_the_same_cell_write(client, template_with_table):
    response = client.patch("/api/template/cells", json=cells(
        CAPACITY_AT, ["Person", "Days"], [capacity_cell(0, 1, "", "5")]))
    assert response.status_code == 200, response.text
    assert "| @you   | 5    |" in file_text(template_with_table)


# --- two writers on one row ---------------------------------------------------


def test_a_write_whose_expectation_is_current_goes_through(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    response = client.put(f"/api/phases/{phase['id']}", json={
        "effort_points": 55, "expect": {"effort_points": 40}})
    assert response.status_code == 200
    assert response.json()["effort_points"] == 55


def test_a_stale_expectation_is_refused_and_nothing_is_written(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)

    # Someone else saves first.
    assert client.put(f"/api/phases/{phase['id']}",
                      json={"effort_points": 55}).status_code == 200

    stale = client.put(f"/api/phases/{phase['id']}", json={
        "effort_points": 70, "expect": {"effort_points": 40}})
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["fields"] == ["effort_points"]
    assert "Effort points changed" in detail["error"]
    # The refusal carries the row as it stands, and the write did not land.
    assert detail["current"]["effort_points"] == 55
    assert plan_of(client, project["id"])["phases"][0]["effort_points"] == 55


def test_two_people_editing_different_fields_of_one_row_both_land(client):
    """The reason this is per field and not per row: these do not collide."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)

    assert client.put(f"/api/phases/{phase['id']}", json={
        "name": "Discovery", "expect": {"name": "Design"}}).status_code == 200
    assert client.put(f"/api/phases/{phase['id']}", json={
        "effort_points": 55, "expect": {"effort_points": 40}}).status_code == 200

    saved = plan_of(client, project["id"])["phases"][0]
    assert (saved["name"], saved["effort_points"]) == ("Discovery", 55)


def test_the_whole_form_save_names_every_field_that_moved(client):
    """A project save sends seven fields, so it can overwrite six nobody touched."""
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"track": "Platform"})
    client.put(f"/api/projects/{project['id']}", json={"tier": 2})

    stale = client.put(f"/api/projects/{project['id']}", json={
        "name": "Payments", "track": "AI Agent", "tier": 1,
        "expect": {"name": "Payments", "track": "", "tier": 0},
    })
    assert stale.status_code == 409
    assert stale.json()["detail"]["fields"] == ["tier", "track"]
    assert plan_of(client, project["id"])["project"]["track"] == "Platform"


def test_a_tick_and_a_date_compare_across_the_shapes_json_uses(client):
    """`done` is true on the wire and 1 in the column; weeks arrive 4 and 4.0."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    response = client.post(f"/api/phases/{phase['id']}/deliverables",
                           json={"name": "Wireframes", "done": True})
    deliverable = response.json()

    assert client.put(f"/api/deliverables/{deliverable['id']}", json={
        "name": "Wireframes v2", "expect": {"done": True}}).status_code == 200
    assert client.put(f"/api/phases/{phase['id']}", json={
        "start_date": "2026-02-02", "expect": {"duration_weeks": 4}, "reason": "test: date moved"}).status_code == 200


def test_a_write_that_states_no_expectation_is_not_guarded(client):
    """Reorder and the ticks send nothing, and last writer wins by design."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    client.put(f"/api/phases/{phase['id']}", json={"sort_order": 5})

    assert client.put(f"/api/phases/{phase['id']}",
                      json={"sort_order": 9}).status_code == 200
    assert plan_of(client, project["id"])["phases"][0]["sort_order"] == 9


def test_the_guard_covers_deliverables_and_checkpoints_too(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    deliverable = client.post(f"/api/phases/{phase['id']}/deliverables",
                              json={"name": "Wireframes"}).json()
    milestone = client.post(f"/api/projects/{project['id']}/milestones",
                            json={"name": "Design signed off"}).json()

    client.put(f"/api/deliverables/{deliverable['id']}", json={"name": "Mockups"})
    refused = client.put(f"/api/deliverables/{deliverable['id']}", json={
        "name": "Sketches", "expect": {"name": "Wireframes"}})
    assert refused.status_code == 409
    assert "deliverable" in refused.json()["detail"]["error"]

    client.put(f"/api/milestones/{milestone['id']}", json={"target_date": "2026-03-02"})
    refused = client.put(f"/api/milestones/{milestone['id']}", json={
        "target_date": "2026-04-06", "expect": {"target_date": ""}})
    assert refused.status_code == 409
    assert "checkpoint" in refused.json()["detail"]["error"]


def test_an_expectation_about_a_field_the_row_lacks_is_ignored(client):
    """A caller cannot be stale about something that was never stored."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    response = client.put(f"/api/phases/{phase['id']}", json={
        "name": "Discovery", "expect": {"name": "Design", "invented": "whatever"}})
    assert response.status_code == 200


# --- the connection ----------------------------------------------------------


def test_connect_opens_the_file_in_wal_with_a_busy_timeout(tmp_path):
    db.set_db_path(str(tmp_path / "pragmas.db"))
    try:
        db.init_db()
        with db.connect() as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert (connection.execute("PRAGMA busy_timeout").fetchone()[0]
                    == db.BUSY_TIMEOUT_MS)
            # WAL must not have cost the cascade guard the rebuild depends on.
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_a_second_writer_waits_for_the_lock_rather_than_failing(tmp_path):
    """Without the busy timeout this is `database is locked` and a lost save."""
    db.set_db_path(str(tmp_path / "contended.db"))
    try:
        db.init_db()
        holder = db.connect()
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("UPDATE settings SET sprint_length_days = 14 WHERE id = 1")

        outcome = {}

        def second_writer():
            connection = db.connect()
            try:
                connection.execute(
                    "UPDATE settings SET sprint_length_days = 21 WHERE id = 1")
                connection.commit()
                outcome["result"] = "committed"
            except sqlite3.OperationalError as error:
                outcome["result"] = str(error)
            finally:
                connection.close()

        thread = threading.Thread(target=second_writer)
        thread.start()
        time.sleep(0.3)  # well inside the timeout, so the wait has to succeed
        holder.commit()
        holder.close()
        thread.join(timeout=db.BUSY_TIMEOUT_MS / 1000 + 5)

        assert outcome["result"] == "committed"
        with db.connect() as connection:
            assert connection.execute(
                "SELECT sprint_length_days FROM settings WHERE id = 1"
            ).fetchone()[0] == 21
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


# --- live invalidation --------------------------------------------------------

# A landed write is announced down every open socket so the other windows re-read
# themselves. The database is the record and the socket is a hint: nothing here
# may fail a write, which is what the last two tests in this section are for.


def wait_for_clients(count, timeout=2.0):
    """Wait for the registry to reach `count`. Registering happens on the loop."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if len(main.live_clients) == count:
            return True
        time.sleep(0.01)
    return len(main.live_clients) == count


def next_change(socket, timeout=2.0):
    """The next *write* announcement, stepping over presence traffic.

    A socket carries two conversations: what changed, and who is where. These
    tests are about the first, and a page's own `welcome` plus the presence roll
    that follows every connect and disconnect would otherwise arrive first.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        message = socket.receive_json()
        if message.get("type") == "changed":
            return message
    raise AssertionError("no write was announced")


def test_a_row_write_is_announced_to_every_open_page(client):
    project = make_project(client)
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        assert wait_for_clients(2)
        client.put(f"/api/projects/{project['id']}", json={"name": "Renamed"})
        for socket in (one, two):
            assert next_change(socket) == {"type": "changed", "scope": "roadmap"}


def test_a_read_announces_nothing(client):
    """The GET must not queue anything, so the next message is the write's."""
    project = make_project(client)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.get(f"/api/projects/{project['id']}")
        client.get("/api/portfolio")
        client.put(f"/api/projects/{project['id']}", json={"name": "Renamed"})
        assert next_change(socket)["scope"] == "roadmap"


def test_laying_out_a_project_announces_once_for_the_batch(client):
    project = make_project(client)
    make_phase(client, project["id"], "One", "", 2, 20)
    make_phase(client, project["id"], "Two", "", 2, 20)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.post(f"/api/projects/{project['id']}/layout")
        assert next_change(socket)["scope"] == "roadmap"
        # If the batch had announced per phase, this would be the second of two.
        client.delete(f"/api/projects/{project['id']}")
        assert next_change(socket)["scope"] == "roadmap"


def test_a_sprint_save_is_announced_with_the_new_mtime(client, sprints):
    """The mtime is what stops your own save reloading over your own typing."""
    write_sprint(sprints)
    payload = read_sprint(client)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        saved = client.put("/api/sprints/3",
                           json={"text": SPRINT_FILE + "\nmore\n",
                                 "mtime": payload["mtime"]})
        assert saved.status_code == 200, saved.text
        assert next_change(socket) == {
            "type": "changed", "scope": "sprint", "key": 3,
            "mtime": saved.json()["mtime"],
        }


def test_a_refused_sprint_save_announces_nothing(client, sprints):
    write_sprint(sprints)
    read_sprint(client)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        stale = client.put("/api/sprints/3", json={"text": "x", "mtime": 1.0})
        assert stale.status_code == 409
        # Nothing was written, so the next message is the one that follows it.
        client.put("/api/settings", json={"sprint_length_days": 14})
        assert next_change(socket)["scope"] == "roadmap"


def test_a_splice_is_announced_with_the_new_mtime(client, splice_file):
    """Step 3 rests entirely on this: the broadcast is how a remote splice
    reaches the other windows at all."""
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        spliced = client.patch("/api/sprints/1/blocks", json=tick())
        assert spliced.status_code == 200, spliced.text
        announced = next_change(socket)
        assert {key: announced[key] for key in ("type", "scope", "key", "mtime")} == {
            "type": "changed", "scope": "sprint", "key": 1,
            "mtime": spliced.json()["mtime"],
        }
        # What the write did rides along -- see the test below.
        assert announced["splice"]["at"] == 2


def test_the_announcement_carries_what_the_splice_did(client, splice_file):
    """The other pages repeat the write instead of re-reading the file, so the
    message has to say what it did -- rendered, and with what it replaced."""
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.patch("/api/sprints/1/blocks", json=tick())
        splice = next_change(socket)["splice"]

    assert splice["at"] == 2
    assert splice["expect"] == ["- [ ] Token refresh on the auth API"]
    # The run's **new** blocks, drawn: a page applying this needs no second call.
    assert [block["raw"] for block in splice["blocks"]] == [
        "- [x] Token refresh on the auth API"]
    assert "checkbox" in splice["blocks"][0]["html"]


def test_an_insert_announces_the_blocks_it_added_and_no_expectation(client, splice_file):
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.patch("/api/sprints/1/blocks", json={
            "at": 1, "expect": [], "blocks": [{"raw": "## 0. Notes"}]})
        splice = next_change(socket)["splice"]

    assert splice == {
        "at": 1, "expect": [],
        "blocks": [dict(splice["blocks"][0])],
    }
    assert splice["blocks"][0]["raw"] == "## 0. Notes"


def test_a_delete_announces_an_expectation_and_no_blocks(client, splice_file):
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.patch("/api/sprints/1/blocks", json={
            "at": 2, "expect": ["- [ ] Token refresh on the auth API"], "blocks": []})
        splice = next_change(socket)["splice"]

    assert splice["blocks"] == []
    assert splice["expect"] == ["- [ ] Token refresh on the auth API"]


def test_a_whole_file_save_announces_no_splice(client, splice_file):
    """It has none to name, so those pages re-read exactly as they always did."""
    payload = client.get("/api/sprints/1").json()
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        client.put("/api/sprints/1", json={"text": "# Sprint 1\n", "mtime": payload["mtime"]})
        assert "splice" not in next_change(socket)


def test_a_refused_splice_announces_nothing(client, splice_file):
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        refused = client.patch("/api/sprints/1/blocks", json={
            "at": 2, "expect": ["- [ ] Nobody wrote this"], "blocks": [{"raw": "x"}]})
        assert refused.status_code == 409
        # Nothing was written, so the next message is the one that follows it.
        client.put("/api/settings", json={"sprint_length_days": 14})
        assert next_change(socket)["scope"] == "roadmap"


def test_a_template_splice_announces_under_the_template_key(client, template):
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        spliced = client.patch("/api/template/blocks", json={
            "at": 2, "expect": ["**Sprint Goal:**"], "blocks": [{"raw": "**Goal:**"}]})
        assert spliced.status_code == 200, spliced.text
        assert next_change(socket)["key"] == "template"


def test_a_template_save_announces_under_the_template_key(client, template):
    payload = read_template(client)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        saved = client.put("/api/template",
                           json={"text": TEMPLATE_FILE, "mtime": payload["mtime"]})
        assert saved.status_code == 200, saved.text
        assert next_change(socket)["key"] == "template"


def test_pushing_a_tick_into_files_announces_each_one(client, sprints):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    deliverable = client.post(f"/api/phases/{phase['id']}/deliverables",
                              json={"name": "Ship it"}).json()
    marker = f"- [ ] work [#D-{deliverable['id']}]\n"
    write_sprint(sprints, "03.md", SPRINT_FILE + marker)
    write_sprint(sprints, "04.md", SPRINT_FILE + marker)
    with client.websocket_connect("/ws") as socket:
        assert wait_for_clients(1)
        response = client.post("/api/sprints/marks",
                               json={"deliverable_id": deliverable["id"], "done": True})
        assert len(response.json()["files"]) == 2
        announced = [next_change(socket) for _ in range(2)]
        assert [one["key"] for one in announced] == [3, 4]
        assert all(one["scope"] == "sprint" for one in announced)


# --- the startup backup -------------------------------------------------------


def test_a_start_copies_the_dataset_aside_before_migrating(client, tmp_path):
    make_project(client, name="Worth keeping")
    main.db.init_db()

    backups = sorted((tmp_path / "backups").glob("roadmap-*.db"))
    assert len(backups) == 1
    kept = sqlite3.connect(backups[0])
    assert kept.execute("SELECT name FROM project").fetchone()[0] == "Worth keeping"
    kept.close()


def test_only_the_last_few_backups_are_kept(client, tmp_path):
    directory = tmp_path / "backups"
    directory.mkdir()
    for index in range(db.BACKUP_KEEP + 5):
        (directory / f"roadmap-2026010{index:02d}-000000.db").write_text("x")

    db.prune_backups(str(directory))
    assert len(list(directory.glob("roadmap-*.db"))) == db.BACKUP_KEEP


def test_a_backup_that_cannot_be_written_does_not_stop_the_app(client, tmp_path, monkeypatch):
    real_makedirs = db.os.makedirs

    def refuse_the_backup_directory(path, **kwargs):
        # Only the backup directory: `connect` makes the data directory through
        # this same call, and failing that would test something else.
        if str(path).endswith(db.BACKUP_DIR_NAME):
            raise OSError("read-only volume")
        return real_makedirs(path, **kwargs)

    monkeypatch.setattr(db.os, "makedirs", refuse_the_backup_directory)
    assert db.backup_before_migrate() is None
    # And the app still starts.
    db.init_db()
    assert client.get("/api/projects").status_code == 200


# --- presence -----------------------------------------------------------------

# Who is where, drawn as a badge on the cell they are in. A field belongs to the
# caret that reached it first and the other pages draw it read-only -- but that is
# a hold and not a lock, and the difference is what the second half of this
# section is about. No write consults it: the only refusal on a row is still the
# stale-expectation 409, which is about the data having moved rather than whose
# turn it is.


def next_presence(socket, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        message = socket.receive_json()
        if message.get("type") == "presence":
            return message["users"]
    raise AssertionError("no presence was announced")


def test_a_page_is_told_who_it_is_and_who_else_is_here(client):
    with client.websocket_connect("/ws") as one:
        welcome = one.receive_json()
        assert welcome["type"] == "welcome"
        # With the gate off there is no name to be had, and a typed one would be
        # the self-asserted label B1 rejected. So: honestly anonymous.
        assert welcome["name"].startswith("guest-")
        roll = next_presence(one)
        # `idle_ms` is a stopwatch and cannot be asserted exactly; it has its own
        # test below.
        assert [{key: user[key] for key in
                 ("id", "name", "view", "key", "field", "holding")} for user in roll] == [
            {"id": welcome["id"], "name": welcome["name"],
             "view": "", "key": None, "field": "", "holding": ""}]

        with client.websocket_connect("/ws") as two:
            two.receive_json()
            assert len(next_presence(one)) == 2
        # A close is an event: the badge goes when the tab does.
        assert len(next_presence(one)) == 1


def test_a_page_says_where_its_caret_is_and_everyone_is_told(client):
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        one.receive_json()
        two.receive_json()
        two.send_json({"type": "here", "view": "project", "key": 4,
                       "field": "phase:12:duration_weeks"})

        roll = next_presence(one)
        while len(roll) != 2 or not any(user["field"] for user in roll):
            roll = next_presence(one)
        held = [user for user in roll if user["field"]][0]
        assert held["field"] == "phase:12:duration_weeks"
        assert held["view"] == "project"
        assert held["key"] == 4


def test_presence_never_refuses_a_write(client):
    """B6: the badge informs. Two pages in one cell both write, and both land."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    with client.websocket_connect("/ws") as socket:
        socket.receive_json()
        socket.send_json({"type": "here", "view": "project", "key": project["id"],
                          "field": f"phase:{phase['id']}:duration_weeks"})
        time.sleep(0.05)
        # Somebody else writes the very cell that socket is sitting in.
        assert client.put(f"/api/phases/{phase['id']}",
                          json={"duration_weeks": 3, "reason": "test: date moved"}).status_code == 200


def test_the_name_comes_from_keycloak_once_the_gate_is_armed(client, realm):
    sign_in(client, realm, arm=True)
    with client.websocket_connect("/ws") as socket:
        assert socket.receive_json()["name"] == "qinghao"


# --- holds: the caret that got there first ------------------------------------

# **A hold is a caret, not a lease**, and that is what these tests are pinning
# down: it dies with the socket, it never takes a field off somebody who is
# typing, and it moves off anybody who has stopped for `HOLD_IDLE_SECONDS`. The
# write path knows none of it -- `test_presence_never_refuses_a_write` above is
# still true and is the one that says so.

GOAL_FIELD = "project:1:goal"
TRACK_FIELD = "project:1:track"


def here(field, view="project", key=1):
    return {"type": "here", "view": view, "key": key, "field": field}


def own_id(socket):
    """This page's own connection id, off the first message on the socket."""
    message = socket.receive_json()
    assert message["type"] == "welcome"
    return message["id"]


def wait_until(predicate, timeout=2.0):
    """Wait for the loop to catch up with a message just sent.

    Asserted against the registry rather than the socket on purpose: a *refused*
    take announces nothing, and a test that waited on a message for it would
    block until the suite gave up rather than fail.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def roll_until(socket, connection_id, wanted, timeout=2.0):
    """Read rolls until this connection's entry satisfies `wanted`."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        message = socket.receive_json()
        if message.get("type") != "presence":
            continue
        for user in message["users"]:
            if user["id"] == connection_id:
                last = user
                if wanted(user):
                    return user
    raise AssertionError(f"no roll matched; the last one said {last}")


def test_a_caret_holds_the_field_it_lands_in(client):
    """And the roll says so, which is what the other pages draw."""
    with client.websocket_connect("/ws") as socket:
        mine = own_id(socket)
        assert wait_for_clients(1)
        socket.send_json(here(GOAL_FIELD))
        entry = roll_until(socket, mine, lambda user: user["holding"] == GOAL_FIELD)
        assert entry["field"] == GOAL_FIELD
        assert entry["idle_ms"] < 2000


def test_a_second_caret_does_not_take_a_held_field(client):
    """Both carets are in the box; only the first one owns it."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[first].holding == GOAL_FIELD)

        two.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[second].place["field"] == GOAL_FIELD)
        assert main.live_clients[second].holding == ""
        assert main.live_clients[first].holding == GOAL_FIELD


def test_a_page_that_reconnects_keeps_its_own_field(client):
    """Its old socket is dead and not yet noticed: it must not hold the field against it."""
    with client.websocket_connect("/ws") as old:
        first = old.receive_json()
        old.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[first["id"]].holding == GOAL_FIELD)
        with client.websocket_connect(f"/ws?was={first['resume']}") as new:
            second = new.receive_json()
            assert list(main.live_clients) == [second["id"]]
            assert main.live_clients[second["id"]].holding == GOAL_FIELD
            assert second["resume"] != first["resume"]
        # A made-up one, or none, takes nothing from anybody.
        with client.websocket_connect("/ws") as holder:
            mine = own_id(holder)
            holder.send_json(here(GOAL_FIELD))
            assert wait_until(lambda: main.live_clients[mine].holding == GOAL_FIELD)
            for guess in ("?was=nothing", "?was=%C3%A9", "?was=", ""):
                with client.websocket_connect(f"/ws{guess}") as stranger:
                    assert main.live_clients[own_id(stranger)].holding == ""
                    assert main.live_clients[mine].holding == GOAL_FIELD


def test_a_hold_is_given_up_when_the_caret_moves_on(client):
    with client.websocket_connect("/ws") as socket:
        mine = own_id(socket)
        assert wait_for_clients(1)
        socket.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[mine].holding == GOAL_FIELD)

        socket.send_json(here(TRACK_FIELD))
        assert wait_until(lambda: main.live_clients[mine].holding == TRACK_FIELD)
        assert main.field_holder(GOAL_FIELD) is None


def test_a_hold_dies_with_the_socket(client):
    """The reason this is not a lease: there is nothing left to expire."""
    with client.websocket_connect("/ws") as socket:
        mine = own_id(socket)
        assert wait_for_clients(1)
        socket.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[mine].holding == GOAL_FIELD)

    assert wait_for_clients(0)
    assert main.field_holder(GOAL_FIELD) is None


def test_a_fresh_hold_cannot_be_taken(client):
    """Somebody typing keeps their field, whatever the other page asks for."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[first].holding == GOAL_FIELD)

        two.send_json({"type": "take", "field": GOAL_FIELD})
        assert not wait_until(
            lambda: main.live_clients[second].holding == GOAL_FIELD, timeout=0.4)
        assert main.live_clients[first].holding == GOAL_FIELD


def test_an_idle_hold_can_be_taken(client):
    """The lunch break case: the field moves, and the holder loses it."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[first].holding == GOAL_FIELD)

        # Thirty seconds of nothing, without the test waiting thirty seconds.
        main.live_clients[first].active_at -= main.HOLD_IDLE_SECONDS + 1
        two.send_json({"type": "take", "field": GOAL_FIELD})
        assert wait_until(lambda: main.live_clients[second].holding == GOAL_FIELD)
        assert main.live_clients[first].holding == ""


def test_typing_puts_a_hold_back_out_of_reach(client):
    """`active` is a keystroke, and it is what the countdown is counting."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(GOAL_FIELD))
        assert wait_until(lambda: main.live_clients[first].holding == GOAL_FIELD)

        main.live_clients[first].active_at -= main.HOLD_IDLE_SECONDS + 1
        one.send_json({"type": "active"})
        assert wait_until(lambda: main.live_clients[first].idle_ms() < 1000)

        two.send_json({"type": "take", "field": GOAL_FIELD})
        assert not wait_until(
            lambda: main.live_clients[second].holding == GOAL_FIELD, timeout=0.4)


# A sprint block and a table cell are held by the same machinery as a field, and
# these are here so they stay that way: the registry knows a field by its string
# and must never learn what a `sprint:` one means. What the two keys look like is
# `sprintPresenceScope` and `sprintCellHost` in the frontend.
BLOCK_FIELD = "sprint:7:12"
CELL_FIELD = "sprint:7:12:cell:3:1"


def test_a_sprint_block_is_held_like_any_other_field(client):
    with client.websocket_connect("/ws") as socket:
        mine = own_id(socket)
        assert wait_for_clients(1)
        socket.send_json(here(BLOCK_FIELD, view="sprint", key=7))
        entry = roll_until(socket, mine, lambda user: user["holding"] == BLOCK_FIELD)
        assert entry["view"] == "sprint"


def test_an_idle_sprint_block_can_be_taken(client):
    """The lunch break case again, in the tab where it actually happens."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(BLOCK_FIELD, view="sprint", key=7))
        assert wait_until(lambda: main.live_clients[first].holding == BLOCK_FIELD)

        two.send_json({"type": "take", "field": BLOCK_FIELD})
        assert not wait_until(
            lambda: main.live_clients[second].holding == BLOCK_FIELD, timeout=0.4)

        main.live_clients[first].active_at -= main.HOLD_IDLE_SECONDS + 1
        two.send_json({"type": "take", "field": BLOCK_FIELD})
        assert wait_until(lambda: main.live_clients[second].holding == BLOCK_FIELD)
        assert main.live_clients[first].holding == ""


def test_two_cells_of_one_table_are_two_holds(client):
    """The cell is the unit in a grid, so one caret in it leaves the rest open."""
    other_cell = "sprint:7:12:cell:3:2"
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(CELL_FIELD, view="sprint", key=7))
        assert wait_until(lambda: main.live_clients[first].holding == CELL_FIELD)

        two.send_json(here(other_cell, view="sprint", key=7))
        assert wait_until(lambda: main.live_clients[second].holding == other_cell)
        assert main.live_clients[first].holding == CELL_FIELD


def test_a_held_cell_does_not_hold_the_block_around_it(client):
    """Nothing is nested: a cell key and a block key are two unrelated strings."""
    with client.websocket_connect("/ws") as one, client.websocket_connect("/ws") as two:
        first, second = own_id(one), own_id(two)
        assert wait_for_clients(2)
        one.send_json(here(CELL_FIELD, view="sprint", key=7))
        assert wait_until(lambda: main.live_clients[first].holding == CELL_FIELD)

        two.send_json(here(BLOCK_FIELD, view="sprint", key=7))
        assert wait_until(lambda: main.live_clients[second].holding == BLOCK_FIELD)


def test_a_cell_hold_never_refuses_a_cell_write(client, cell_file):
    """A hold is a caret, not a lease -- the write path does not consult it."""
    with client.websocket_connect("/ws") as socket:
        own_id(socket)
        assert wait_for_clients(1)
        socket.send_json(here("sprint:1:2:cell:0:1", view="sprint", key=1))
        assert wait_until(lambda: main.field_holder("sprint:1:2:cell:0:1") is not None)

        assert client.patch("/api/sprints/1/cells", json=cells(
            CAPACITY_AT, CAPACITY_HEAD,
            [capacity_cell(0, 1, "10", "12")])).status_code == 200


def test_a_page_that_talks_nonsense_is_ignored_rather_than_dropped(client):
    with client.websocket_connect("/ws") as socket:
        socket.receive_json()
        socket.send_text("not json at all")
        socket.send_json({"type": "something-else"})
        socket.send_json({"type": "here", "view": "map", "key": None, "field": ""})
        # Still connected, still answering.
        assert wait_for_clients(1)


def test_a_write_lands_with_nobody_listening(client):
    """The common case, and the one that must not need a socket at all."""
    assert not main.live_clients
    project = make_project(client)
    assert client.put(f"/api/projects/{project['id']}",
                      json={"name": "Renamed"}).status_code == 200


def test_a_closed_page_is_deregistered_and_does_not_fail_a_write(client):
    project = make_project(client)
    with client.websocket_connect("/ws"):
        assert wait_for_clients(1)
    assert wait_for_clients(0), "a closed socket kept its slot in the registry"
    assert client.put(f"/api/projects/{project['id']}",
                      json={"name": "Renamed"}).status_code == 200


# --- migrating an existing file ---------------------------------------------


def created(row):
    """Narrow the `dict | None` the db create helpers return."""
    assert row is not None
    return row


def test_migrate_lifts_an_old_phase_dependency_table_to_projects(tmp_path):
    """The one-way upgrade of a real file: translate, then drop the old table."""
    db.set_db_path(str(tmp_path / "old.db"))
    try:
        db.init_db()
        with db.connect() as connection:
            # Rebuild the pre-version-6 table and populate it directly.
            connection.execute("""
                CREATE TABLE dependency (
                    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                    predecessor_phase_id INTEGER NOT NULL,
                    successor_phase_id   INTEGER NOT NULL,
                    UNIQUE (predecessor_phase_id, successor_phase_id))""")
        payments = created(db.create_project("Payments", "2026-01-05"))
        ledger = created(db.create_project("Ledger", "2026-03-02"))
        design = created(db.create_phase(payments["id"], "Design", "2026-01-05", 4, 40))
        build = created(db.create_phase(payments["id"], "Build", "2026-02-02", 4, 40))
        core = created(db.create_phase(ledger["id"], "Ledger core", "2026-03-02", 4, 40))

        with db.connect() as connection:
            connection.executemany(
                "INSERT INTO dependency (predecessor_phase_id, successor_phase_id)"
                " VALUES (?, ?)",
                [(design["id"], build["id"]),   # inside Payments -- dropped
                 (build["id"], core["id"])],    # Payments -> Ledger -- kept
            )
            db.migrate(connection)
            assert not db.table_exists(connection, "dependency")

        assert db.list_all_dependencies() == [
            {"id": 1, "predecessor_project_id": payments["id"],
             "successor_project_id": ledger["id"]},
        ]
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def pre_planned_file(path):
    """A file whose project table still carries the old three-value CHECK.

    Built the way a real one was: create the modern schema, then swap the
    project table for the pre-'planned' definition, carrying the rows over.
    """
    db.set_db_path(str(path))
    db.init_db()
    payments = created(db.create_project("Payments", "2026-01-05", stage="active"))
    design = created(db.create_phase(payments["id"], "Design", "2026-01-05", 4, 40))
    db.create_deliverable(design["id"], "Wireframes")

    with db.connect() as connection:
        connection.commit()
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("""
            CREATE TABLE project_old (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                name              TEXT NOT NULL,
                description       TEXT NOT NULL DEFAULT '',
                goal              TEXT NOT NULL DEFAULT '',
                start_date        TEXT NOT NULL,
                velocity_override INTEGER,
                stage             TEXT NOT NULL DEFAULT 'active'
                                  CHECK (stage IN ('idea', 'active', 'done')),
                track             TEXT NOT NULL DEFAULT '',
                tier              INTEGER NOT NULL DEFAULT 0
                                  CHECK (tier IN (0, 1, 2, 3)),
                created_at        TEXT NOT NULL,
                updated_at        TEXT NOT NULL)""")
        # A file this old predates every column added since, not just the wider
        # CHECK -- so copy the intersection rather than PROJECT_COLUMNS, which
        # is the current shape and grows.
        current = db.columns_of(connection, "project")
        columns = ", ".join(column for column in db.columns_of(connection, "project_old")
                            if column in current)
        connection.execute(
            f"INSERT INTO project_old ({columns}) SELECT {columns} FROM project")
        connection.execute("DROP TABLE project")
        connection.execute("ALTER TABLE project_old RENAME TO project")
        connection.commit()
    return payments, design


def test_migrate_widens_the_stage_check_without_losing_anything(tmp_path):
    """The rebuild that 'planned' needs, on a file that predates it.

    The dangerous part is the drop: phase.project_id is ON DELETE CASCADE, so
    dropping the old project table with foreign keys enabled would take every
    phase and deliverable with it.
    """
    try:
        payments, design = pre_planned_file(tmp_path / "old.db")

        with db.connect() as connection:
            with pytest.raises(Exception):
                connection.execute(
                    "UPDATE project SET stage = 'planned' WHERE id = ?",
                    (payments["id"],))

        db.init_db()   # migrate runs on every open

        updated = created(db.update_project(payments["id"], {"stage": "planned"}))
        assert updated["stage"] == "planned"
        # Nothing cascaded away.
        assert [phase["name"] for phase in db.list_phases(payments["id"])] == ["Design"]
        assert [d["name"] for d in db.list_deliverables(design["id"])] == ["Wireframes"]
        assert created(db.get_project(payments["id"]))["name"] == "Payments"
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_stage_rebuild_keeps_the_foreign_keys_pointing_at_project(tmp_path):
    """Renaming the old table out of the way would have repointed them."""
    try:
        pre_planned_file(tmp_path / "old.db")
        db.init_db()

        with db.connect() as connection:
            phase_sql = connection.execute(
                "SELECT sql FROM sqlite_master WHERE name = 'phase'").fetchone()[0]
            assert "REFERENCES project(id)" in phase_sql
            assert "project_rebuilt" not in phase_sql
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_stage_rebuild_runs_once_and_then_leaves_the_file_alone(tmp_path):
    try:
        payments, _ = pre_planned_file(tmp_path / "old.db")
        db.init_db()
        db.update_project(payments["id"], {"stage": "planned"})

        db.init_db()   # a second open must not rebuild or reset anything
        assert created(db.get_project(payments["id"]))["stage"] == "planned"
        with db.connect() as connection:
            assert not db.table_exists(connection, "project_rebuilt")
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_frontend_loads_nothing_from_off_this_machine(client):
    """Localhost-only, and it works offline: mermaid is vendored, never fetched.

    The failure this guards is a missing `vendor/mermaid.min.js` being "fixed"
    with a CDN tag, which would quietly make the app need the internet to draw.
    """
    page = client.get("/static/index.html")
    assert page.status_code == 200
    assert not re.search(r'(?:src|href)\s*=\s*"[^"]*//', page.text)

    editor = client.get("/static/editor.js")
    assert editor.status_code == 200
    assert 'MERMAID_SRC = "/static/vendor/mermaid.min.js"' in editor.text


def test_migrate_is_a_no_op_once_the_old_table_is_gone(tmp_path):
    db.set_db_path(str(tmp_path / "current.db"))
    try:
        db.init_db()
        payments = created(db.create_project("Payments", "2026-01-05"))
        ledger = created(db.create_project("Ledger", "2026-03-02"))
        db.create_dependency(payments["id"], ledger["id"])
        db.init_db()   # migrate runs again on every open
        assert len(db.list_all_dependencies()) == 1
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


# --- milestones -------------------------------------------------------------


def test_a_file_predating_milestones_gains_the_table_on_open(tmp_path):
    """The whole milestone migration: CREATE TABLE IF NOT EXISTS, nothing else.

    No `migrate` step, no table rebuild, no foreign-key pragma -- the additive
    path, nowhere near `migrate_stage_check`. Built the way a real old file
    arrives: create the schema, drop the table back off, reopen.
    """
    db.set_db_path(str(tmp_path / "old.db"))
    try:
        db.init_db()
        payments = created(db.create_project("Payments", "2026-01-05"))
        with db.connect() as connection:
            connection.execute("DROP TABLE milestone")
            assert not db.table_exists(connection, "milestone")

        db.init_db()

        with db.connect() as connection:
            assert db.table_exists(connection, "milestone")
        # And the project it belongs to came through untouched.
        assert created(db.get_project(payments["id"]))["name"] == "Payments"
        assert db.list_milestones(payments["id"]) == []
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_milestones_are_created_in_order_and_default_to_unachieved(tmp_path):
    db.set_db_path(str(tmp_path / "milestones.db"))
    try:
        db.init_db()
        payments = created(db.create_project("Payments", "2026-01-05"))
        beta = created(db.create_milestone(payments["id"], "Private beta",
                                           target_date="2026-03-02"))
        launch = created(db.create_milestone(payments["id"], "Launch"))

        assert [beta["sort_order"], launch["sort_order"]] == [0, 1]
        assert beta["achieved"] == 0 and launch["achieved"] == 0
        # Unscheduled is '' and not NULL, so it round-trips a date input.
        assert launch["target_date"] == ""
        assert [m["name"] for m in db.list_milestones(payments["id"])] == [
            "Private beta", "Launch"]
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_milestones_by_project_groups_every_project_in_one_query(tmp_path):
    db.set_db_path(str(tmp_path / "grouped.db"))
    try:
        db.init_db()
        payments = created(db.create_project("Payments", "2026-01-05"))
        ledger = created(db.create_project("Ledger", "2026-03-02"))
        db.create_milestone(payments["id"], "Private beta")
        db.create_milestone(payments["id"], "Launch")
        db.create_milestone(ledger["id"], "Books balance")

        grouped = db.milestones_by_project()
        assert [m["name"] for m in grouped[payments["id"]]] == [
            "Private beta", "Launch"]
        assert [m["name"] for m in grouped[ledger["id"]]] == ["Books balance"]
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_milestones_round_trip_through_their_routes(client):
    project = make_project(client, start="")
    created_at = client.post(f"/api/projects/{project['id']}/milestones", json={
        "name": "Private beta", "target_date": "2026-03-02",
    })
    assert created_at.status_code == 201
    assert created_at.json()["achieved"] == 0

    listed = client.get(f"/api/projects/{project['id']}/milestones").json()
    assert [m["name"] for m in listed] == ["Private beta"]

    # They ride on the plan payload too, so the view needs no second fetch.
    plan = client.get(f"/api/projects/{project['id']}").json()
    assert [m["name"] for m in plan["milestones"]] == ["Private beta"]


def test_phases_and_milestones_are_created_on_one_sort_order_sequence(client):
    """One number line, so a new row of either kind lands last in the sequence.

    The project view draws the two interleaved, and where a checkpoint falls
    between two phases is what you arrange. Taking each table's own MAX would put
    a new phase and a new checkpoint on the same number.
    """
    project = make_project(client, start="")
    first = make_phase(client, project["id"], "Discovery", "", 2, 20)
    beta = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Private beta"}).json()
    second = make_phase(client, project["id"], "Build", "", 4, 40)
    launch = client.post(f"/api/projects/{project['id']}/milestones",
                         json={"name": "Launch"}).json()

    assert [first["sort_order"], beta["sort_order"],
            second["sort_order"], launch["sort_order"]] == [0, 1, 2, 3]

    # And a second project counts from zero again: the sequence is per project.
    other = make_project(client, name="Ledger", start="")
    fresh = client.post(f"/api/projects/{other['id']}/milestones",
                        json={"name": "Books balance"}).json()
    assert fresh["sort_order"] == 0


def test_a_milestone_date_is_strict_on_the_way_in(client):
    """Writes are strict so a bad value never gets stored; empty stays empty."""
    project = make_project(client, start="")
    bad = client.post(f"/api/projects/{project['id']}/milestones", json={
        "name": "Private beta", "target_date": "next tuesday",
    })
    assert bad.status_code == 422

    undated = client.post(f"/api/projects/{project['id']}/milestones",
                          json={"name": "Launch"})
    assert undated.json()["target_date"] == ""


def test_missing_projects_and_milestones_are_404(client):
    assert client.get("/api/projects/999/milestones").status_code == 404
    assert client.post("/api/projects/999/milestones",
                       json={"name": "Launch"}).status_code == 404
    assert client.put("/api/milestones/999", json={"achieved": True}).status_code == 404
    assert client.delete("/api/milestones/999").status_code == 404


def test_ticking_the_last_milestone_through_the_route_finishes_the_project(client):
    project = make_project(client, start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    beta = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Private beta"}).json()
    launch = client.post(f"/api/projects/{project['id']}/milestones",
                         json={"name": "Launch"}).json()

    client.put(f"/api/milestones/{beta['id']}", json={"achieved": True})
    assert stages_of(client)[0]["Payments"] == "overdue"

    client.put(f"/api/milestones/{launch['id']}", json={"achieved": True})
    assert stages_of(client)[0]["Payments"] == "ready"

    # Untick one and the project is unfinished again -- nothing latches.
    client.put(f"/api/milestones/{launch['id']}", json={"achieved": False})
    assert stages_of(client)[0]["Payments"] == "overdue"

    # And deleting the only unreached one finishes it, which is the same rule
    # read the other way: what is left to aim at is all that counts.
    client.delete(f"/api/milestones/{launch['id']}")
    assert stages_of(client)[0]["Payments"] == "ready"


def test_the_graph_carries_the_milestone_tally_the_map_colours_from(client):
    """The map's colour reads the checkpoint tally. The ladder derives `ready`
    (it was `done` before amendment 18) from checkpoints, so the tally reads
    checkpoints too -- reading the phase tally would be wrong in both
    directions."""
    project = make_project(client, start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    beta = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Private beta"}).json()

    node = client.get("/api/graph").json()["projects"][0]
    assert (node["milestones_reached"], node["milestones_total"]) == (0, 1)
    assert node["derived_stage"] == "overdue"

    client.put(f"/api/milestones/{beta['id']}", json={"achieved": True})
    node = client.get("/api/graph").json()["projects"][0]
    assert (node["milestones_reached"], node["milestones_total"]) == (1, 1)
    assert node["derived_stage"] == "ready"
    # The phase is still open, and the node is still green -- reaching what the
    # plan aimed at is the delivery, not the phase bookkeeping under it.
    assert (node["phases_done"], node["phases_total"]) == (0, 1)


def test_a_checkpoint_ahead_of_the_last_phase_end_holds_the_alarm_off(client):
    """Reported on the real file: a one-week phase that ended two days ago, with
    the checkpoint it was aimed at three days out, read overdue -- and the bell
    said nothing, because V6 skips the phase somebody had already closed."""
    started = (date.today() - timedelta(days=9)).isoformat()
    ahead = (date.today() + timedelta(days=3)).isoformat()
    project = make_project(client, "Gigamon", started)
    phase = make_phase(client, project["id"], "Research", started, 1, 10)
    client.put(f"/api/phases/{phase['id']}", json={"status": "done"})
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Meeting", "target_date": ahead})

    assert client.get("/api/projects").json()[0]["derived_stage"] == "active"
    assert client.get("/api/late").json()["count"] == 0


def test_a_checkpoint_past_its_date_turns_a_running_project_overdue(client):
    """Dated around today so the clock answers, and the checkpoint is the only
    thing that has slipped -- the phase has weeks left to run."""
    started = (date.today() - timedelta(days=7)).isoformat()
    passed = (date.today() - timedelta(days=3)).isoformat()
    project = make_project(client, "Payments", started)
    make_phase(client, project["id"], "Build", started, 6, 55)
    beta = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Private beta",
                             "target_date": passed}).json()
    client.post(f"/api/projects/{project['id']}/milestones",
                json={"name": "Launch"})

    assert client.get("/api/projects").json()[0]["derived_stage"] == "overdue"
    # The same slip is on the bell, from the same rule -- one definition of late.
    items = client.get("/api/late").json()["groups"][0]["items"]
    assert [item["rule"] for item in items] == ["V8"]
    assert items[0]["milestone_id"] == beta["id"]

    # Ticking it clears the alarm without finishing the project: `Launch` is
    # still open, so the rung is the calendar's again.
    client.put(f"/api/milestones/{beta['id']}", json={"achieved": True})
    assert client.get("/api/projects").json()[0]["derived_stage"] == "active"


def test_a_manual_close_carries_no_milestones_to_earn_the_green(client):
    """The case the split exists for: closed without finishing stays grey."""
    project = make_project(client, start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)

    node = client.get("/api/graph").json()["projects"][0]
    assert node["derived_stage"] == "done"
    assert node["milestones_total"] == 0


def test_promoting_an_idea_is_a_write_and_never_an_inference(client):
    """`idea` beats every derived rung, so a checkpoint alone must not promote:
    the portfolio and map filter on the stored stage and the two must agree.
    The frontend gates the button on >=1 milestone; the server refuses nothing,
    because setting your own project's stage is not malformed data."""
    idea = client.post("/api/projects", json={
        "name": "Caching", "start_date": "", "stage": "idea",
    }).json()
    phase = make_phase(client, idea["id"], "Design", "", 2, 20)
    client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Wireframes"})
    db.create_milestone(idea["id"], "Private beta")

    # Everything a plan needs, and it is still an idea until you say otherwise.
    assert stages_of(client)[0]["Caching"] == "idea"

    promoted = client.put(f"/api/projects/{idea['id']}", json={"stage": "planned"})
    assert promoted.status_code == 200
    assert promoted.json()["stage"] == "planned"
    assert stages_of(client)[0]["Caching"] == "planned"


def test_ticking_a_milestone_stores_a_flag_and_deleting_a_project_takes_it(tmp_path):
    db.set_db_path(str(tmp_path / "achieved.db"))
    try:
        db.init_db()
        payments = created(db.create_project("Payments", "2026-01-05"))
        beta = created(db.create_milestone(payments["id"], "Private beta"))

        ticked = created(db.update_milestone(beta["id"], {"achieved": True}))
        assert ticked["achieved"] == 1
        # project_id is not writable -- a milestone cannot move house.
        moved = created(db.update_milestone(beta["id"], {"project_id": 999}))
        assert moved["project_id"] == payments["id"]

        db.delete_project(payments["id"])
        assert db.get_milestone(beta["id"]) is None
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def checkpoint(client, project, name="Ethics sign-off", target_date="",
               achieved=False):
    response = client.post(f"/api/projects/{project['id']}/milestones", json={
        "name": name, "target_date": target_date, "achieved": achieved,
    })
    assert response.status_code == 201
    return response.json()


def test_v8_reaches_the_project_view(client):
    """The bell is not the only place a late checkpoint is said out loud."""
    project = make_project(client, "Payments", start="2026-01-05")
    beta = checkpoint(client, project, target_date="2020-01-01")

    v8 = [w for w in plan_of(client, project["id"])["warnings"]
          if w["rule"] == "V8"]
    assert len(v8) == 1
    assert v8[0]["milestone_id"] == beta["id"]
    assert v8[0]["project_id"] == project["id"]
    # A checkpoint hangs off the project, so there is no phase to name.
    assert v8[0]["phase_id"] is None
    assert "2020-01-01" in v8[0]["message"]


def test_v8_is_silent_once_the_checkpoint_is_ticked(client):
    project = make_project(client, "Payments", start="2026-01-05")
    beta = checkpoint(client, project, target_date="2020-01-01")
    assert client.put(f"/api/milestones/{beta['id']}",
                      json={"achieved": True}).status_code == 200

    assert not [w for w in plan_of(client, project["id"])["warnings"]
                if w["rule"] == "V8"]


def test_v8_says_nothing_about_an_undated_checkpoint(client):
    """No date is not a late date. The project view is where that gets chased."""
    project = make_project(client, "Payments", start="2026-01-05")
    checkpoint(client, project)

    assert not [w for w in plan_of(client, project["id"])["warnings"]
                if w["rule"] == "V8"]


# --- what is past its date --------------------------------------------------


def test_late_gathers_both_rules_under_the_project_they_belong_to(client):
    project = make_project(client, "Payments", start="2020-01-01")
    make_phase(client, project["id"], "Design", "2020-01-01", 1, 10)
    beta = checkpoint(client, project, target_date="2020-03-02")

    payload = client.get("/api/late").json()
    assert payload["count"] == 2
    assert payload["as_of"] == date.today().isoformat()
    assert len(payload["groups"]) == 1

    group = payload["groups"][0]
    assert group["project_id"] == project["id"] and group["name"] == "Payments"
    assert group["derived_stage"] == "overdue"
    # Worst first, and both rules in one list.
    assert [item["rule"] for item in group["items"]] == ["V6", "V8"]
    assert group["items"][0]["days_late"] > group["items"][1]["days_late"]
    assert group["items"][1]["milestone_id"] == beta["id"]


def test_late_is_empty_when_nothing_has_slipped(client):
    project = make_project(client, "Payments", start="2099-01-05")
    make_phase(client, project["id"], "Design", "2099-01-05", 4, 40)
    checkpoint(client, project, target_date="2099-06-01")

    payload = client.get("/api/late").json()
    assert payload == {"groups": [], "count": 0, "ready": [], "ready_count": 0,
                       "as_of": date.today().isoformat()}


def test_late_never_counts_an_idea(client):
    """An uncommitted idea has no date to be late against."""
    idea = make_direction(client, "Caching")
    client.post(f"/api/projects/{idea['id']}/milestones",
                json={"name": "Spike", "target_date": "2020-01-01"})

    assert client.get("/api/late").json()["count"] == 0


def test_late_falls_silent_when_the_work_closes(client):
    """It leaves because the plan changed -- there is nothing to dismiss."""
    project = make_project(client, "Payments", start="2020-01-01")
    beta = checkpoint(client, project, target_date="2020-03-02")
    assert client.get("/api/late").json()["count"] == 1

    client.put(f"/api/milestones/{beta['id']}", json={"achieved": True})
    assert client.get("/api/late").json()["count"] == 0


def test_late_carries_the_phases_waiting_to_be_closed(client):
    """The alert's second list: finished work the plan has not been told about.

    Counted apart from the overdue one, because the bell draws two marks and a
    slipped date is not the same news as a finished phase.
    """
    project = make_project(client, "Payments", start="2099-01-05")
    phase = make_phase(client, project["id"], "Design", "2099-01-05", 4, 40)
    first = make_deliverable(client, phase["id"], "Wireframes")
    second = make_deliverable(client, phase["id"], "Copy")

    payload = client.get("/api/late").json()
    assert payload["ready_count"] == 0 and payload["ready"] == []

    client.put(f"/api/deliverables/{first['id']}", json={"done": True})
    assert client.get("/api/late").json()["ready_count"] == 0

    client.put(f"/api/deliverables/{second['id']}", json={"done": True})
    payload = client.get("/api/late").json()
    assert payload["count"] == 0 and payload["ready_count"] == 1
    group = payload["ready"][0]
    assert group["project_id"] == project["id"] and group["name"] == "Payments"
    assert group["items"][0]["phase_id"] == phase["id"]
    assert group["items"][0]["name"] == "Design"


def test_ticking_every_deliverable_leaves_the_phase_status_alone(client):
    """**Rule 4, over HTTP.** The tick reports; only a write closes a phase.

    The alert offers it and the page draws a button; nothing between the tick
    and the stored status is automatic, which is the whole shape of this feature.
    """
    project = make_project(client, "Payments", start="2099-01-05")
    phase = make_phase(client, project["id"], "Design", "2099-01-05", 4, 40)
    only = make_deliverable(client, phase["id"], "Wireframes")

    client.put(f"/api/deliverables/{only['id']}", json={"done": True})
    plan = client.get(f"/api/projects/{project['id']}").json()
    assert plan["phases"][0]["status"] == "planned"
    assert client.get("/api/late").json()["ready_count"] == 1

    # The write the button makes, and the row leaves because the plan changed.
    client.put(f"/api/phases/{phase['id']}", json={"status": "done"})
    assert client.get("/api/late").json()["ready_count"] == 0


def test_a_deliverable_added_after_a_phase_closed_does_not_reopen_it(client):
    """Nothing repairs. The status stays where somebody put it (non-negotiable 1).

    The page says so on the row -- `done` beside an unticked count -- but the
    stored value does not move, and this readout does not claim it back either:
    a closed phase has no button left to offer.
    """
    project = make_project(client, "Payments", start="2099-01-05")
    phase = make_phase(client, project["id"], "Design", "2099-01-05", 4, 40)
    only = make_deliverable(client, phase["id"], "Wireframes")
    client.put(f"/api/deliverables/{only['id']}", json={"done": True})
    client.put(f"/api/phases/{phase['id']}", json={"status": "done"})

    make_deliverable(client, phase["id"], "Copy")
    plan = client.get(f"/api/projects/{project['id']}").json()
    assert plan["phases"][0]["status"] == "done"
    assert client.get("/api/late").json()["ready_count"] == 0


def test_the_milestone_tally_rides_on_the_project_list_and_the_portfolio(client):
    """What tells a delivered project from one closed by hand, off the map.

    Both read `done`; only "every checkpoint achieved" is work delivered. The
    tally was on `/api/graph` alone, so the sidebar dot and the top bar badge
    drew a cancelled project and a finished one exactly the same grey.
    """
    project = make_project(client, "Payments", start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    beta = checkpoint(client, project, target_date="2026-03-02")
    checkpoint(client, project, name="Launch", target_date="2026-04-01")

    listed = client.get("/api/projects").json()[0]
    assert (listed["milestones_reached"], listed["milestones_total"]) == (0, 2)

    client.put(f"/api/milestones/{beta['id']}", json={"achieved": True})
    listed = client.get("/api/projects").json()[0]
    assert (listed["milestones_reached"], listed["milestones_total"]) == (1, 2)

    lane = client.get("/api/portfolio").json()["projects"][0]
    assert (lane["milestones_reached"], lane["milestones_total"]) == (1, 2)


def test_the_map_and_the_project_list_agree_about_the_tally(client):
    """One helper feeds both, so the two surfaces cannot disagree."""
    project = make_project(client, "Payments", start="2026-01-05")
    make_phase(client, project["id"], "Design", "2026-01-05", 4, 40)
    done = checkpoint(client, project, target_date="2026-03-02")
    client.put(f"/api/milestones/{done['id']}", json={"achieved": True})

    listed = client.get("/api/projects").json()[0]
    node = [n for n in client.get("/api/graph").json()["projects"]
            if n["id"] == project["id"]][0]
    assert (node["milestones_reached"], node["milestones_total"]) == (
        listed["milestones_reached"], listed["milestones_total"])


def test_rules_names_every_number_a_chip_can_carry(client):
    """V3 refuses a write and never reaches a chip; V5 is deleted."""
    rules = client.get("/api/rules").json()
    assert sorted(rules) == ["V1", "V2", "V4", "V6", "V7", "V8"]
    assert "checkpoint" in rules["V8"]


# --- deliverable links --------------------------------------------------------

# `[#D-42]` in a sprint file means deliverable 42, in a table row or on a list
# line. The reference is text in the file and the tick is the deliverable's, which
# is the whole design: there is nothing stored in between for these tests to
# check.
#
# `D-42` without the brackets is the older spelling and is still read, because
# every file written before the brackets says it. Nothing writes it any more.


def make_deliverable(client, phase_id, name):
    response = client.post(f"/api/phases/{phase_id}/deliverables", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def stage_sprint(sprints, number, text):
    """Put a sprint file on disk directly, the way you would in a text editor."""
    sprints.mkdir(parents=True, exist_ok=True)
    path = sprints / f"{number:02d}.md"
    path.write_text(text, encoding="utf-8")
    return path


def linked_plan(client):
    """A project with one phase and two deliverables, for a file to refer to."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    first = make_deliverable(client, phase["id"], "Auth API")
    second = make_deliverable(client, phase["id"], "Audit log")
    return project, phase, first, second


def test_a_reference_is_read_from_anywhere_in_the_row(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | PIC | Status | Remarks |\n"
        "| --- | --- | --- | --- |\n"
        f"| Auth API D-{first['id']} | @me | Development | |\n"
        f"| Something else | @you | Done | blocked on D-{second['id']} |\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"], second["id"]]
    # The label is the row's first non-empty cell, not the cell the reference is in.
    assert links[1]["label"] == "Something else"
    assert links[1]["name"] == "Audit log"


def test_a_link_carries_the_deliverables_tick_and_not_the_rows_status(client, sprints):
    _, _, first, _ = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | Done |\n"
    ))

    # The row says Done. The deliverable does not, and the deliverable is what the
    # link reports -- a five-state note in a cell is never read as a tick.
    assert client.get("/api/sprints/1/links").json()[0]["done"] is False

    client.put(f"/api/deliverables/{first['id']}", json={"done": True})
    assert client.get("/api/sprints/1/links").json()[0]["done"] is True


def test_ticking_through_a_link_never_writes_the_sprint_file(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | Testing |\n"
    )
    path = stage_sprint(sprints, 1, text)

    client.put(f"/api/deliverables/{first['id']}", json={"done": True})
    client.put(f"/api/deliverables/{first['id']}", json={"done": False})

    # Byte-for-byte: no Status rewritten, no table realigned, no value invented to
    # put back when the tick was cleared. Saving a deliverable is a roadmap write
    # and stays one; the file write lives on `/api/sprints/marks`, is asked for by
    # name, and reaches task markers only.
    assert path.read_text(encoding="utf-8") == text


def test_a_reference_to_nothing_is_reported_rather_than_dropped(client, sprints):
    linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        "| Long gone D-999 | Done |\n"
    ))

    link = client.get("/api/sprints/1/links").json()[0]
    assert link["deliverable_id"] == 999
    assert link["missing"] is True
    assert link["done"] is False


def test_one_deliverable_named_twice_is_one_link_counting_its_rows(client, sprints):
    _, _, first, _ = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | Development |\n\n"
        "| Carried over | Reason |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | ran out of time |\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert len(links) == 1
    assert links[0]["rows"] == 2


def test_a_reference_outside_a_table_is_not_a_link(client, sprints):
    _, _, first, _ = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"We should finish D-{first['id']} this fortnight.\n"
    ))

    # Prose is prose. The reference belongs to a unit of planned work -- a row or a
    # line -- and a paragraph mentioning one is neither.
    assert client.get("/api/sprints/1/links").json() == []


def test_both_spellings_of_a_reference_are_read(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API [#D-{first['id']}] | Development |\n"
        f"| Audit log D-{second['id']} | Development |\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"], second["id"]]
    assert [one["missing"] for one in links] == [False, False]


def test_each_checkbox_line_in_a_cell_is_its_own_link(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | PIC |\n"
        "| --- | --- |\n"
        f"| ☐ Ship the auth API [#D-{first['id']}]<br>"
        f"- [ ] Write the audit log [#D-{second['id']}] | @me |\n"
    ))

    # A cell holding a checklist plans one thing per line, and the editor puts a
    # sync press on each of them -- so each line is its own link, not one link for
    # whichever reference happened to come first.
    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"], second["id"]]
    # And the label is that line, marker and reference out, rather than the row's
    # first cell repeated twice.
    assert [one["label"] for one in links] == ["Ship the auth API", "Write the audit log"]


def test_two_cells_of_one_row_naming_different_deliverables_are_two_links(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Remarks |\n"
        "| --- | --- |\n"
        f"| Auth API [#D-{first['id']}] | blocked on [#D-{second['id']}] |\n"
    ))

    # Every reference in the row is read, not only the first. The label of one that
    # sits on a line with no marker of its own is still the row's first cell --
    # there is nothing else on that line to call it.
    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"], second["id"]]
    row_label = f"Auth API [#D-{first['id']}]"
    assert [one["label"] for one in links] == [row_label, row_label]


def test_a_cell_line_carrying_two_references_links_only_the_first(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | PIC |\n"
        "| --- | --- |\n"
        f"| ☐ Both at once [#D-{first['id']}] [#D-{second['id']}] | @me |\n"
    ))

    # One link per line, first spelling wins -- the same rule a list line has, and
    # the reason the picker moves a line's reference rather than adding a second.
    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"]]


def test_a_reference_on_a_checkbox_line_is_a_link(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship the auth API [#D-{first['id']}]\n"
        "- [x] Write the migration note\n"
        f"- [ ] Audit log D-{second['id']}\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"], second["id"]]
    # The label is the line without its marker and without the reference: what you
    # would call the task if asked.
    assert links[0]["label"] == "Ship the auth API"
    assert links[0]["name"] == "Auth API"


def test_a_quoted_checkbox_line_is_a_link_too(client, sprints):
    _, _, first, _ = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"> - [ ] Carried over: ship the auth API [#D-{first['id']}]\n"
    ))

    # A quote is where a carried-over plan gets parked. The editor draws it as a
    # task line, so it is one here as well.
    assert client.get("/api/sprints/1/links").json()[0]["deliverable_id"] == first["id"]


def test_a_line_and_a_row_naming_one_deliverable_count_together(client, sprints):
    _, _, first, _ = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship the auth API [#D-{first['id']}]\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API [#D-{first['id']}] | Development |\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert len(links) == 1
    assert links[0]["rows"] == 2


def test_a_line_carrying_two_references_links_only_the_first(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Both at once [#D-{first['id']}] [#D-{second['id']}]\n"
    ))

    # The same "first one wins" a row has, and the reason the picker moves a line's
    # reference rather than adding a second beside it.
    links = client.get("/api/sprints/1/links").json()
    assert [one["deliverable_id"] for one in links] == [first["id"]]


# --- the tick going the other way ---------------------------------------------

# A task line's box draws the deliverable's tick, so ticking the deliverable has to
# reach the marker in the file -- otherwise the file disagrees with the screen it
# is drawn on. This is the one place the app writes a document you did not type
# in, and every test below is about how narrow that write is.


def test_a_tick_reaches_the_task_lines_that_name_it(client, sprints):
    _, _, first, _ = linked_plan(client)
    one = stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship the auth API [#D-{first['id']}]\n"
        "- [ ] Something else\n"
    ))
    two = stage_sprint(sprints, 2, (
        "# Sprint 2 · 2026-01-19 → 2026-02-02\n\n"
        f"- [ ] Carried over: the auth API D-{first['id']}\n"
    ))

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    assert answer.status_code == 200
    assert [one["number"] for one in answer.json()["files"]] == [1, 2]

    # Both spellings, and only the line that names it.
    assert f"- [x] Ship the auth API [#D-{first['id']}]" in one.read_text(encoding="utf-8")
    assert "- [ ] Something else" in one.read_text(encoding="utf-8")
    assert f"- [x] Carried over" in two.read_text(encoding="utf-8")


def test_a_tick_reaches_a_checkbox_line_inside_a_cell(client, sprints):
    _, _, first, second = linked_plan(client)
    path = stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | PIC |\n"
        "| --- | --- |\n"
        f"| ☐ Ship the auth API [#D-{first['id']}]<br>"
        f"- [ ] Write the audit log [#D-{second['id']}] | @me |\n"
    ))

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    # A checkbox line in a cell draws the deliverable's tick like any other, so the
    # marker has to follow. The line beside it names something else and is left as
    # it was, in the spelling it was written in.
    assert [one["lines"] for one in answer.json()["files"]] == [1]
    written = path.read_text(encoding="utf-8")
    assert f"☑ Ship the auth API [#D-{first['id']}]" in written
    assert f"- [ ] Write the audit log [#D-{second['id']}]" in written


def test_a_tick_inside_a_cell_keeps_the_table_aligned(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task                        | PIC  |\n"
        "| --------------------------- | ---- |\n"
        f"| - [ ] Ship the API [#D-{first['id']}]   | @me  |\n"
    )
    path = stage_sprint(sprints, 1, text)

    client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    # `[ ]` and `[x]` are the same three characters, so the padding the user last
    # aligned still lines up: one character changed in the whole file.
    written = path.read_text(encoding="utf-8")
    assert written == text.replace("- [ ] Ship", "- [x] Ship")
    assert len(written) == len(text)


def test_clearing_a_tick_reaches_a_cell_too(client, sprints):
    _, _, first, _ = linked_plan(client)
    path = stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | PIC |\n"
        "| --- | --- |\n"
        f"| ☑ Ship the auth API [#D-{first['id']}] | @me |\n"
    ))
    client.put(f"/api/deliverables/{first['id']}", json={"done": True})

    client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": False,
    })
    assert f"☐ Ship the auth API" in path.read_text(encoding="utf-8")


def test_a_pipe_inside_a_fence_is_code_and_never_a_row(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "```\n"
        f"| ☐ Ship the auth API [#D-{first['id']}] | @me |\n"
        "```\n"
    )
    path = stage_sprint(sprints, 1, text)

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    # A fenced block is a document about a table, not a table. Nothing in it draws
    # a checkbox, so nothing in it is a marker to flip.
    assert answer.json()["files"] == []
    assert path.read_text(encoding="utf-8") == text


def test_a_tick_never_writes_a_table_row(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API [#D-{first['id']}] | Testing |\n"
    )
    path = stage_sprint(sprints, 1, text)

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    # Nothing to flip: a row has no marker, and its Status column is a note the app
    # does not get an opinion about.
    assert answer.json()["files"] == []
    assert path.read_text(encoding="utf-8") == text


def test_a_file_the_editor_is_holding_is_skipped(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship the auth API [#D-{first['id']}]\n"
    )
    path = stage_sprint(sprints, 1, text)

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True, "skip": [1],
    })
    # The editor's copy is newer than the disk's. Writing under it is how a
    # half-typed line goes missing, so the caller keeps that one to apply itself.
    assert answer.json()["files"] == []
    assert path.read_text(encoding="utf-8") == text


def test_a_line_already_in_that_state_is_left_alone(client, sprints):
    _, _, first, _ = linked_plan(client)
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [X] Ship the auth API [#D-{first['id']}]\n"
    )
    path = stage_sprint(sprints, 1, text)

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    # `[X]` already says done. Rewriting it to `[x]` would be the app tidying a
    # spelling it does not own, and would report a change nobody made.
    assert answer.json()["files"] == []
    assert path.read_text(encoding="utf-8") == text


def test_a_tick_keeps_every_other_character_of_the_line(client, sprints):
    _, _, first, _ = linked_plan(client)
    sprints.mkdir(parents=True, exist_ok=True)
    path = sprints / "01.md"
    # Bytes both ways: the line endings are the thing under test, and every
    # convenience that reads or writes text translates them.
    path.write_bytes((
        "# Sprint 1 · 2026-01-05 → 2026-01-19\r\n\r\n"
        f">   * [x]   Carried over: **the auth API** [#D-{first['id']}]\r\n"
    ).encode("utf-8"))

    client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": False,
    })
    # Quote, indent, bullet, spacing, emphasis and the CRLF endings all survive:
    # the box is the only thing rewritten.
    assert path.read_bytes().endswith(
        f">   * [ ]   Carried over: **the auth API** [#D-{first['id']}]\r\n".encode("utf-8"))


def test_links_of_a_sprint_that_is_not_there_is_a_404(client, sprints):
    sprints.mkdir(parents=True, exist_ok=True)
    assert client.get("/api/sprints/7/links").status_code == 404


def test_the_reverse_index_names_every_file_a_deliverable_is_in(client, sprints):
    _, _, first, second = linked_plan(client)
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | Development |\n"
    ))
    stage_sprint(sprints, 2, (
        "# Sprint 2 · 2026-01-19 → 2026-02-02\n\n"
        "| Task | Status |\n"
        "| --- | --- |\n"
        f"| Auth API D-{first['id']} | Done |\n"
        f"| Audit log D-{second['id']} | Not Started |\n"
    ))

    found = {one["deliverable_id"]: one["sprints"] for one
             in client.get("/api/sprints/links").json()}
    assert [one["number"] for one in found[first["id"]]] == [1, 2]
    assert [one["number"] for one in found[second["id"]]] == [2]
    # `links` is not a number, and the route above `/api/sprints/{number}` is the
    # one that answers -- the same ordering `split` and `table` rely on.
    assert client.get("/api/sprints/links").status_code == 200


def test_the_picker_offers_every_deliverable_in_the_roadmap(client):
    _, phase, first, second = linked_plan(client)
    other = make_project(client, name="Billing", start="2026-02-02")
    other_phase = make_phase(client, other["id"], "Build", "2026-02-02", 2, 8)
    third = make_deliverable(client, other_phase["id"], "Invoices")

    listed = client.get("/api/deliverables").json()
    assert [one["id"] for one in listed] == [first["id"], second["id"], third["id"]]
    # A fortnight is planned across projects, so the picker says which one each
    # deliverable belongs to.
    assert listed[2]["project_name"] == "Billing"
    assert listed[0]["phase_id"] == phase["id"]
    # And which phase, because the picker groups by project and a project with
    # thirty deliverables needs a second heading to stay readable.
    assert listed[0]["phase_name"] == "Build"


# --- checkpoint links ---------------------------------------------------------

# `[#M-3]` is checkpoint 3, linked exactly as a deliverable is: the reference is
# text in the file and the tick drawn beside it is `milestone.achieved`. Only the
# bracketed spelling is read -- no file on disk predates it.


def make_milestone(client, project_id, name):
    response = client.post(f"/api/projects/{project_id}/milestones", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_checkpoint_reference_is_a_link_carrying_its_achieved_tick(client, sprints):
    project, _, _, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Go-live sign-off [#M-{gate['id']}]\n"
    ))

    link = client.get("/api/sprints/1/links").json()[0]
    assert (link["kind"], link["id"]) == ("M", gate["id"])
    assert link["name"] == "Go-live"
    assert link["label"] == "Go-live sign-off"
    assert link["project_id"] == project["id"]
    assert link["done"] is False

    client.put(f"/api/milestones/{gate['id']}", json={"achieved": True})
    assert client.get("/api/sprints/1/links").json()[0]["done"] is True


def test_a_checkpoint_and_a_deliverable_sharing_a_number_are_two_links(client, sprints):
    project, _, first, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    assert gate["id"] == first["id"]
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship [#D-{first['id']}]\n"
        f"- [ ] Sign off [#M-{gate['id']}]\n"
    ))

    links = client.get("/api/sprints/1/links").json()
    assert [(one["kind"], one["id"]) for one in links] == [
        ("D", first["id"]), ("M", gate["id"])]
    assert [one["rows"] for one in links] == [1, 1]


def test_a_bare_checkpoint_number_is_not_a_reference(client, sprints):
    project, _, _, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Order the M-{gate['id']} bolts\n"
    ))

    # `D-42` is read bare only because older files say it. Nothing says `M-3`
    # yet, and a part number in a task name must not quietly become a link.
    assert client.get("/api/sprints/1/links").json() == []


def test_a_checkpoint_tick_reaches_its_lines_and_no_deliverables(client, sprints):
    project, _, first, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    path = stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Go-live sign-off [#M-{gate['id']}]\n"
        f"- [ ] Ship [#D-{first['id']}]\n"
    ))

    answer = client.post("/api/sprints/marks", json={
        "milestone_id": gate["id"], "done": True,
    })
    assert answer.status_code == 200
    assert [one["lines"] for one in answer.json()["files"]] == [1]
    written = path.read_text(encoding="utf-8")
    assert f"- [x] Go-live sign-off [#M-{gate['id']}]" in written
    # Same number, other kind: the deliverable's line is left as it was.
    assert f"- [ ] Ship [#D-{first['id']}]" in written


def test_a_checkpoint_tick_inside_a_cell_keeps_the_table_aligned(client, sprints):
    project, _, _, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        "| Task                        | PIC  |\n"
        "| --------------------------- | ---- |\n"
        f"| ☐ Sign off [#M-{gate['id']}]            | @me  |\n"
    )
    path = stage_sprint(sprints, 1, text)

    client.post("/api/sprints/marks", json={"milestone_id": gate["id"], "done": True})
    written = path.read_text(encoding="utf-8")
    assert written == text.replace("☐ Sign off", "☑ Sign off")


def test_a_deliverable_tick_never_reaches_a_checkpoint_line(client, sprints):
    project, _, first, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    text = (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Sign off [#M-{gate['id']}]\n"
    )
    path = stage_sprint(sprints, 1, text)

    answer = client.post("/api/sprints/marks", json={
        "deliverable_id": first["id"], "done": True,
    })
    assert answer.json()["files"] == []
    assert path.read_text(encoding="utf-8") == text


def test_marks_names_exactly_one_thing_to_tick(client, sprints):
    sprints.mkdir(parents=True, exist_ok=True)
    assert client.post("/api/sprints/marks", json={"done": True}).status_code == 422
    assert client.post("/api/sprints/marks", json={
        "deliverable_id": 1, "milestone_id": 1, "done": True,
    }).status_code == 422


def test_the_reverse_index_lists_deliverables_only(client, sprints):
    project, _, first, _ = linked_plan(client)
    gate = make_milestone(client, project["id"], "Go-live")
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-01-05 → 2026-01-19\n\n"
        f"- [ ] Ship [#D-{first['id']}]\n"
        f"- [ ] Sign off [#M-{gate['id']}]\n"
    ))

    # The Project tab's "named in sprint N" jump is a deliverable feature, and a
    # checkpoint with the same number must not be counted as that deliverable.
    found = client.get("/api/sprints/links").json()
    assert [(one["deliverable_id"], len(one["sprints"])) for one in found] == [
        (first["id"], 1)]


def test_the_picker_offers_every_checkpoint_in_the_roadmap(client):
    project, _, _, _ = linked_plan(client)
    other = make_project(client, name="Billing", start="2026-02-02")
    gate = make_milestone(client, project["id"], "Go-live")
    later = make_milestone(client, other["id"], "Invoices out")

    listed = client.get("/api/milestones").json()
    assert [one["id"] for one in listed] == [gate["id"], later["id"]]
    assert listed[1]["project_name"] == "Billing"
    assert listed[0]["done"] is False


# --- the sign-in gate ---------------------------------------------------------

# A whole OIDC round trip, offline. `auth.http_client` is the one seam both
# provider calls go through, so a stub realm served by ASGI stands in for
# Keycloak -- no network, no VPN, nothing that fails when a realm is down.

STUB_ISSUER = "http://realm.test/realms/mastermind"


def jwt_of(claims):
    """A JWT whose payload is `claims`. The signature is junk on purpose.

    Nothing verifies it: the ID token arrives over the back channel, which is the
    case OIDC Core 3.1.3.7(6) lets TLS validation cover. A test that signed it
    would be testing a check the app deliberately does not make.
    """
    def segment(payload):
        raw = json.dumps(payload).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{segment({'alg': 'RS256'})}.{segment(claims)}.{'x' * 8}"


class StubRealm:
    """Keycloak's two endpoints, and a handle on what the next token will say."""

    def __init__(self):
        self.claims = {"sub": "abc-123", "preferred_username": "qinghao",
                       "email": "qinghao@example.com"}
        self.nonce = ""
        self.exchanges = 0

    def metadata(self):
        return {
            "issuer": STUB_ISSUER,
            "authorization_endpoint": f"{STUB_ISSUER}/protocol/openid-connect/auth",
            "token_endpoint": f"{STUB_ISSUER}/protocol/openid-connect/token",
            "end_session_endpoint": f"{STUB_ISSUER}/protocol/openid-connect/logout",
        }

    def id_token(self):
        claims = {
            "iss": STUB_ISSUER,
            "aud": "mastermind",
            "exp": int(time.time()) + 300,
            "nonce": self.nonce,
            **self.claims,
        }
        return jwt_of(claims)

    def handle(self, request):
        """Answer one request the way the realm would. Wired in as a transport."""
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json=self.metadata())
        if path.endswith("/token"):
            self.exchanges += 1
            return httpx.Response(200, json={"id_token": self.id_token(),
                                             "token_type": "Bearer"})
        return httpx.Response(404, json={"error": "not found"})


@pytest.fixture
def realm(client, monkeypatch):
    """A configured, reachable stub realm. The gate is not armed yet."""
    stub = StubRealm()
    monkeypatch.setattr(
        auth, "http_client",
        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(stub.handle)),
    )
    monkeypatch.setenv(auth.ENV_CLIENT_SECRET, "shhh")
    monkeypatch.setenv(auth.ENV_SESSION_KEY, "test-signing-key")
    # The stub speaks http, which `check_transport` refuses without this. One
    # test below asserts that refusal.
    monkeypatch.setenv(auth.ENV_ALLOW_HTTP, "1")
    monkeypatch.delenv(auth.ENV_SSO, raising=False)
    monkeypatch.delenv(auth.ENV_PUBLIC, raising=False)

    response = client.put("/api/sso", json={
        "issuer": STUB_ISSUER,
        "client_id": "mastermind",
        "identity_claim": "preferred_username",
        "allowlist": "qinghao",
        "mode": "allowlist",
    })
    assert response.status_code == 200
    return stub


def start_sign_in(client, realm, arm=False, destination="/"):
    """Follow `/auth/login` far enough to hold the state the realm was given."""
    response = client.get(
        f"/auth/login?arm={1 if arm else 0}&next={destination}", follow_redirects=False
    )
    assert response.status_code == 303
    query = dict(parse_qsl(urlsplit(response.headers["location"]).query))
    realm.nonce = query["nonce"]
    return query


def sign_in(client, realm, arm=False, destination="/", state=None):
    query = start_sign_in(client, realm, arm=arm, destination=destination)
    return client.get(
        f"/auth/callback?code=abc&state={state or query['state']}", follow_redirects=False
    )


def refusal_of(response):
    """The message a refused sign-in carries back to the sign-in page."""
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/auth/signin")
    return dict(parse_qsl(urlsplit(location).query)).get("error", "")


def test_is_allowed_is_pure_and_answers_all_three_ways():
    claims = {"preferred_username": "Qinghao", "sub": "abc"}
    assert auth.is_allowed(claims, "allowlist", "qinghao, amir")
    # Case is a typo, not a different person.
    assert auth.is_allowed(claims, "allowlist", "QINGHAO")
    assert not auth.is_allowed(claims, "allowlist", "amir")
    assert auth.is_allowed(claims, "any", "")
    # No identity at all is never allowed, whatever the mode.
    assert not auth.is_allowed({"sub": "abc"}, "any", "")
    assert auth.parse_allowlist("a, b\nc,\n") == ["a", "b", "c"]


def test_a_sealed_cookie_survives_a_round_trip_and_not_a_tamper():
    payload = auth.new_session({"sub": "abc", "preferred_username": "qinghao"},
                               "preferred_username")
    sealed = auth.seal(payload, "key")
    assert auth.unseal(sealed, "key")["name"] == "qinghao"
    assert auth.unseal(sealed, "another key") is None
    body, _, signature = sealed.rpartition(".")
    assert auth.unseal(f"{body}x.{signature}", "key") is None
    stale = auth.seal({"name": "qinghao", "exp": time.time() - 1}, "key")
    assert auth.unseal(stale, "key") is None


def test_the_gate_is_off_until_a_real_sign_in_arms_it(client, realm):
    # Configuration alone changes nothing: the app is as open as it was.
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/sso").json()["armed"] is False

    response = sign_in(client, realm, arm=True)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    assert auth.SESSION_COOKIE in response.cookies

    status = client.get("/auth/status").json()
    assert status["armed"] is True
    assert status["name"] == "qinghao"
    # And the roadmap still answers, because the cookie is held.
    assert client.get("/api/projects").status_code == 200


def test_a_misconfiguration_cannot_arm_the_gate(client, realm):
    realm.claims["preferred_username"] = "someone-else"

    message = refusal_of(sign_in(client, realm, arm=True))
    # The refusal names what was seen and which claim was read: a bare 403 is
    # indistinguishable from a broken realm.
    assert "someone-else" in message
    assert "preferred_username" in message
    assert client.get("/api/sso").json()["armed"] is False


def test_an_armed_gate_refuses_a_stranger_and_answers_an_api_call_with_401(client, realm):
    sign_in(client, realm, arm=True)
    client.cookies.clear()

    assert client.get("/api/projects").status_code == 401
    page = client.get("/", follow_redirects=False)
    assert page.status_code == 303
    assert page.headers["location"] == "/auth/signin"
    # The gate's own page, its assets and the socket stay reachable.
    assert client.get("/auth/signin").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_a_tampered_cookie_is_not_a_session(client, realm):
    sign_in(client, realm, arm=True)
    sealed = client.cookies[auth.SESSION_COOKIE]
    client.cookies.set(auth.SESSION_COOKIE, sealed[:-2] + "xy")
    assert client.get("/api/projects").status_code == 401


def age_session(client, seconds):
    """Push this client's recheck stamp into the past, as a quiet fortnight would.

    Re-sealed into the jar's own cookie rather than set as a new one: a host-only
    cookie is stored under `testserver.local`, so `cookies.set` would add a second
    of the same name that the app can neither replace nor delete.
    """
    key = auth.session_key(db.get_settings())
    for cookie in client.cookies.jar:
        if cookie.name != auth.SESSION_COOKIE:
            continue
        session = auth.unseal(cookie.value, key)
        session["checked"] = int(time.time()) - seconds
        cookie.value = auth.seal(session, key)
        return session
    raise AssertionError("there is no session cookie to age")


def test_a_session_lasts_thirty_days_and_asks_the_allowlist_again_twice_a_day():
    now = 1_700_000_000
    session = auth.new_session({"sub": "abc", "preferred_username": "qinghao"},
                               "preferred_username", now=now)
    assert session["exp"] == now + 30 * 86400
    assert not auth.is_recheck_due(session, now=now + 11 * 3600)
    assert auth.is_recheck_due(session, now=now + 13 * 3600)
    # A cookie sealed before `checked` existed owes an answer at once, which is
    # what upgrades it in place instead of signing that person out.
    assert auth.is_recheck_due({"name": "qinghao", "exp": now + 60}, now=now)

    slid = auth.slide_session(session, now=now + 13 * 3600)
    assert slid["exp"] == now + 13 * 3600 + 30 * 86400
    assert not auth.is_recheck_due(slid, now=now + 13 * 3600)
    # Who it is does not change: a slide re-decides the session, not the person.
    assert (slid["sub"], slid["name"]) == (session["sub"], session["name"])


def test_using_the_app_carries_the_session_forward(client, realm):
    sign_in(client, realm, arm=True)
    key = auth.session_key(db.get_settings())
    first = auth.unseal(client.cookies[auth.SESSION_COOKIE], key)

    # Inside the recheck window nothing is re-sealed, so the ordinary response
    # carries no Set-Cookie.
    response = client.get("/api/projects")
    assert response.status_code == 200
    assert auth.SESSION_COOKIE not in response.cookies

    age_session(client, auth.SESSION_RECHECK_HOURS * 3600 + 60)
    response = client.get("/api/projects")
    assert response.status_code == 200
    assert auth.SESSION_COOKIE in response.cookies
    slid = auth.unseal(client.cookies[auth.SESSION_COOKIE], key)
    assert slid["exp"] >= first["exp"]
    assert slid["name"] == "qinghao"
    assert not auth.is_recheck_due(slid)
    # And no second round trip to Keycloak: the slide is the app's own decision.
    assert realm.exchanges == 1


def test_leaving_the_allowlist_ends_a_session_at_the_next_recheck(client, realm):
    sign_in(client, realm, arm=True)
    assert client.get("/api/projects").status_code == 200

    assert client.put("/api/sso", json={"allowlist": "someone-else"}).status_code == 200
    # Still in until the recheck falls due. That lag is the point of the recheck:
    # without it the lag would be the whole thirty days.
    assert client.get("/api/projects").status_code == 200

    age_session(client, auth.SESSION_RECHECK_HOURS * 3600 + 60)
    assert client.get("/api/projects").status_code == 401
    # The cookie goes with the refusal, so the next request is a clean sign-in
    # rather than this same refusal again.
    assert not client.cookies.get(auth.SESSION_COOKIE)


def test_an_armed_socket_refuses_a_page_whose_session_has_run_out(client, realm):
    sign_in(client, realm, arm=True)
    with client.websocket_connect("/ws") as socket:
        # Signed in, so the badge is the Keycloak claim and never a guest number.
        assert socket.receive_json()["name"] == "qinghao"

    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect) as refusal:
        with client.websocket_connect("/ws") as socket:
            socket.receive_json()
    # The page reads this code as "go and sign in". Before it existed the socket
    # was accepted and everybody's badges drew the expired page as `guest-N`.
    assert refusal.value.code == main.WS_SIGN_IN_REQUIRED


def test_the_wrong_state_or_nonce_is_refused(client, realm):
    assert "state" in refusal_of(sign_in(client, realm, state="not-the-state"))

    query = start_sign_in(client, realm)
    realm.nonce = "a different sign-in"
    response = client.get(f"/auth/callback?code=abc&state={query['state']}",
                          follow_redirects=False)
    assert "nonce" in refusal_of(response)


def test_an_expired_or_foreign_token_is_refused(client, realm):
    stale = {"iss": STUB_ISSUER, "aud": "mastermind", "exp": time.time() - 3600,
             "preferred_username": "qinghao"}
    with pytest.raises(auth.AuthError, match="expired"):
        auth.check_claims(stale, STUB_ISSUER, "mastermind", nonce="")

    other_realm = {**stale, "exp": time.time() + 60, "iss": "http://elsewhere"}
    with pytest.raises(auth.AuthError, match="issuer"):
        auth.check_claims(other_realm, STUB_ISSUER, "mastermind", nonce="")

    other_client = {**stale, "exp": time.time() + 60, "aud": "another-app"}
    with pytest.raises(auth.AuthError, match="issued for this client"):
        auth.check_claims(other_client, STUB_ISSUER, "mastermind", nonce="")


def test_sso_off_in_the_environment_opens_the_gate_again(client, realm, monkeypatch):
    sign_in(client, realm, arm=True)
    client.cookies.clear()
    assert client.get("/api/projects").status_code == 401

    monkeypatch.setenv(auth.ENV_SSO, "off")
    assert client.get("/api/projects").status_code == 200
    # The flag in the database is untouched -- this is a way in, not a way to
    # disarm by accident.
    assert client.get("/api/sso").json()["enabled"] is True
    assert client.get("/api/sso").json()["reason"] == f"{auth.ENV_SSO}=off"


def test_the_settings_surface_is_reachable_on_loopback_and_gated_when_public(
        client, realm, monkeypatch):
    sign_in(client, realm, arm=True)
    client.cookies.clear()
    # Loopback: whoever reaches the port can read the database file anyway, so
    # gating the page that repairs the gate buys nothing.
    assert client.get("/api/sso").status_code == 200

    monkeypatch.setenv(auth.ENV_PUBLIC, "1")
    assert client.get("/api/sso").status_code == 401


def test_signing_out_drops_the_cookie_and_visits_the_realm(client, realm):
    sign_in(client, realm, arm=True)
    response = client.get("/auth/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith(
        f"{STUB_ISSUER}/protocol/openid-connect/logout")
    assert client.get("/api/projects", follow_redirects=False).status_code == 401


def test_a_plain_http_realm_is_refused_without_the_escape_hatch(client, realm, monkeypatch):
    monkeypatch.delenv(auth.ENV_ALLOW_HTTP, raising=False)
    result = client.post("/api/sso/test").json()
    assert result["ok"] is False
    assert auth.ENV_ALLOW_HTTP in result["detail"]


def test_the_connection_test_reports_the_realms_endpoints_and_never_a_secret(client, realm):
    result = client.post("/api/sso/test").json()
    assert result["ok"] is True
    assert result["token_endpoint"].endswith("/token")
    assert result["client_secret_set"] is True
    assert result["client_secret_masked"] == "••••"
    assert result["client_secret_length"] == 4
    assert "shhh" not in json.dumps(result)


def test_the_connection_test_shows_the_tail_of_a_realistic_secret(client, realm, monkeypatch):
    monkeypatch.setenv(auth.ENV_CLIENT_SECRET, "0123456789abcdef0123456789abQ4f2")
    result = client.post("/api/sso/test").json()
    assert result["client_secret_masked"].endswith("Q4f2")
    assert result["client_secret_length"] == 32
    assert "0123456789abcdef0123456789ab" not in json.dumps(result)


def test_masking_hides_a_short_secret_whole_and_a_long_one_but_its_tail():
    assert auth.mask_secret("") == ""
    assert auth.mask_secret("shhh") == "••••"
    assert auth.mask_secret("12345678") == "•" * 8
    assert auth.mask_secret("123456789") == "•" * 5 + "6789"


def test_the_config_route_never_hands_back_a_secret(client, realm):
    body = client.get("/api/sso").json()
    assert body["env"]["client_secret"] == {
        "name": auth.ENV_CLIENT_SECRET, "set": True,
        "source": auth.ENVIRONMENT, "masked": "••••", "length": 4,
    }
    assert "shhh" not in json.dumps(body)


def test_a_stored_secret_beats_the_environment_and_says_which_it_used(client, realm):
    # The fixture set the environment; the page has not been used yet.
    assert client.post("/api/sso/test").json()["client_secret_source"] == auth.ENVIRONMENT

    client.put("/api/sso", json={"client_secret": "0123456789abcdef0123456789abQ4f2"})
    result = client.post("/api/sso/test").json()
    assert result["client_secret_source"] == auth.DATABASE
    assert result["client_secret_masked"].endswith("Q4f2")
    assert result["client_secret_length"] == 32
    assert "0123456789abcdef0123456789ab" not in json.dumps(result)

    # Cleared, the environment is the fallback again rather than nothing.
    client.put("/api/sso", json={"client_secret": ""})
    assert client.post("/api/sso/test").json()["client_secret_source"] == auth.ENVIRONMENT


def test_a_save_that_omits_a_secret_leaves_the_stored_one_alone(client, realm):
    """The page shows a mask, so an ordinary save must not write anything back."""
    client.put("/api/sso", json={"client_secret": "0123456789abcdef0123456789abQ4f2"})
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    result = client.post("/api/sso/test").json()
    assert result["client_secret_source"] == auth.DATABASE
    assert result["client_secret_length"] == 32


def test_the_stored_session_key_signs_the_cookie_and_changing_it_signs_everybody_out(
        client, realm):
    client.put("/api/sso", json={"session_key": "a-stored-signing-key"})
    sign_in(client, realm, arm=True)
    assert client.get("/api/projects").status_code == 200

    client.put("/api/sso", json={"session_key": "a-different-signing-key"})
    assert client.get("/api/projects", follow_redirects=False).status_code == 401


def test_the_stored_redirect_uri_overrides_the_one_derived_from_the_request(client, realm):
    client.put("/api/sso", json={"redirect_uri": "https://mastermind.example.com/auth/callback"})
    assert client.get("/api/sso").json()["redirect_uri"] == (
        "https://mastermind.example.com/auth/callback")

    query = start_sign_in(client, realm)
    assert query["redirect_uri"] == "https://mastermind.example.com/auth/callback"

    client.put("/api/sso", json={"redirect_uri": ""})
    assert client.get("/api/sso").json()["redirect_uri"].endswith("/auth/callback")


def test_the_stored_flag_accepts_a_plain_http_realm_without_the_variable(client, realm,
                                                                        monkeypatch):
    monkeypatch.delenv(auth.ENV_ALLOW_HTTP, raising=False)
    assert client.post("/api/sso/test").json()["ok"] is False

    client.put("/api/sso", json={"allow_http": True})
    assert client.post("/api/sso/test").json()["ok"] is True


def test_the_export_carries_no_sign_in_column_at_all(client, realm):
    client.put("/api/sso", json={"client_secret": "0123456789abcdef0123456789abQ4f2",
                                 "session_key": "a-stored-signing-key"})
    payload = client.get("/api/export").json()
    assert not any(key.startswith("sso_") for key in payload["settings"])
    assert "0123456789abcdef0123456789abQ4f2" not in json.dumps(payload)
    assert "a-stored-signing-key" not in json.dumps(payload)


SECRETS = ("0123456789abcdef0123456789abQ4f2", "a-stored-signing-key", "ghp_s3cretT0ken")


def store_secrets(client):
    """A client secret, a session key and an Issues token, all in the row."""
    client.put("/api/sso", json={"client_secret": SECRETS[0], "session_key": SECRETS[1]})
    db.update_settings({"issues_repos": json.dumps(
        [{"host": "github", "repo": "acme/app", "token": SECRETS[2]}])})
    assert all(secret in json.dumps(db.get_settings()) for secret in SECRETS)


def test_saving_settings_answers_with_no_secret(client, realm):
    """Every page's Save gets this answer back; the Sign-in page has `/api/sso`."""
    store_secrets(client)
    answer = client.put("/api/settings", json={"department_name": "Delivery"})
    assert answer.status_code == 200
    assert answer.json()["department_name"] == "Delivery"
    assert not [key for key in answer.json() if key.startswith(("sso_", "issues_"))]
    assert not any(secret in answer.text for secret in SECRETS)


def test_a_project_page_carries_no_secret(client, realm):
    """The plan payload every open page loads holds the settings the rules read."""
    store_secrets(client)
    project = client.post("/api/projects", json={"name": "Payments",
                                                 "start_date": "2026-01-05"}).json()
    plan = client.get(f"/api/projects/{project['id']}")
    assert plan.json()["settings"]["default_velocity_points_per_sprint"] == 20
    assert not [key for key in plan.json()["settings"]
                if key.startswith(("sso_", "issues_"))]
    assert not any(secret in plan.text for secret in SECRETS)


def test_the_page_cannot_arm_the_gate_by_writing_a_field(client, realm):
    client.put("/api/sso", json={"enabled": True, "sso_enabled": 1})
    assert client.get("/api/sso").json()["enabled"] is False
    assert client.put("/api/sso", json={"mode": "everyone"}).status_code == 400


def test_disarming_from_inside_turns_the_gate_off(client, realm):
    sign_in(client, realm, arm=True)
    assert client.post("/api/sso/disarm").json()["enabled"] is False
    client.cookies.clear()
    assert client.get("/api/projects").status_code == 200


def test_an_export_carries_no_sign_in_configuration(client, realm):
    settings = client.get("/api/export").json()["settings"]
    assert not [key for key in settings if key.startswith("sso_")]
    # And importing somebody's plan does not disarm the gate on this machine.
    sign_in(client, realm, arm=True)
    client.post("/api/import", json={"version": 10, "settings": {}, "projects": []})
    assert client.get("/api/sso").json()["enabled"] is True


# --- the directory, and the two readouts on top of it ------------------------
#
# A directory, never an account model: PROMPT.md amendment 6 and non-negotiable
# 7. The tests that matter most here are the ones asserting what is *absent* --
# no timestamp, nothing in the export, no gate on the workload page.


WORK_TABLE = """# Sprint 1 · 2026-08-03 → 2026-08-17

## 2. Capacity & Constraints

| Person   | Available Days | Leave / Holiday | Notes |
| -------- | -------------- | --------------- | ----- |
| @qinghao | 9              |                 |       |
| @bernard | 10             |                 |       |

## 3. Product Work

| Task | PIC | Reviewer | SP | Priority | Status | Dependency / Remarks | Actual |
| ---- | --- | -------- | -- | -------- | ------ | -------------------- | ------ |
| Auth API | @qinghao | bernard | 5 | HIGH | Development | | |
| Map legend | bernard | | 3 | LOW | Done | ask @qinghao | |
| Import fix | @bernard | | 2 | HIGH | Blocked | | |

## 6. Sprint Summary

**Carry Over**

| Work | Reason | New Plan |
|---|---|---|
| Map legend | @qinghao was away | next sprint |
"""


def people_of(client):
    response = client.get("/api/people")
    assert response.status_code == 200
    return response.json()


def test_the_directory_is_seeded_from_the_allowlist(client, realm):
    """The picker works before anybody has signed in -- which is what saves this
    feature an admin screen."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard\nsong le",
                                 "mode": "allowlist"})
    handles = [person["handle"] for person in people_of(client)]
    assert sorted(handles) == ["bernard", "qinghao", "song le"]
    assert all(person["sub"] is None for person in people_of(client))


def test_seeding_is_idempotent_and_case_insensitive(client, realm):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "QingHao", "mode": "allowlist"})
    people_of(client)
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "QingHao\nqinghao\nQINGHAO",
                                 "mode": "allowlist"})
    assert len(people_of(client)) == 1


def test_signing_in_claims_the_seeded_row_rather_than_adding_a_second(client, realm):
    realm.claims = {"sub": "abc-123", "preferred_username": "qinghao",
                    "name": "Qing Hao Tan"}
    people_of(client)          # seeds `qinghao` from the allowlist, sub NULL
    sign_in(client, realm)

    people = people_of(client)
    assert len(people) == 1
    assert people[0]["sub"] == "abc-123"
    assert people[0]["display_name"] == "Qing Hao Tan"


def test_the_directory_records_no_timestamp(client, realm):
    """The line non-negotiable 7 was narrowed to: who can be named, never when
    the app last saw them."""
    sign_in(client, realm)
    assert set(people_of(client)[0]) == {"id", "sub", "handle", "display_name"}


def test_a_renamed_username_moves_the_row_it_does_not_fork_it(client, realm):
    realm.claims = {"sub": "abc-123", "preferred_username": "qinghao"}
    sign_in(client, realm)
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, qing.hao", "mode": "allowlist"})
    realm.claims = {"sub": "abc-123", "preferred_username": "qing.hao"}
    client.cookies.clear()
    sign_in(client, realm)

    subs = [person["sub"] for person in people_of(client) if person["sub"]]
    assert subs == ["abc-123"]
    assert "qing.hao" in [person["handle"] for person in people_of(client)]


def test_the_directory_is_not_in_the_export(client, realm):
    """An export is a file that gets emailed, and this one names people."""
    sign_in(client, realm)
    payload = client.get("/api/export").json()
    assert "person" not in payload
    assert "qinghao" not in json.dumps(payload).lower()


def test_importing_a_plan_leaves_the_directory_alone(client, realm):
    """It describes this deployment's realm, not the dataset."""
    sign_in(client, realm)
    client.post("/api/import", json={"version": 12, "settings": {}, "projects": []})
    assert [person["handle"] for person in people_of(client)] == ["qinghao"]


def test_mine_reads_the_pic_and_reviewer_columns(client, realm, sprints):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    mine = client.get("/api/mine?handle=qinghao").json()
    assert mine["handle"] == "qinghao"
    tasks = {(row["task"], row["role"]) for row in mine["rows"]}
    assert ("Auth API", "pic") in tasks
    # Parked in Remarks rather than a person column: still your name on the work.
    assert ("Map legend", "") in tasks


def test_mine_carries_the_rows_points_priority_and_partners(client, realm, sprints):
    """What the task card draws. Read off the row as written; nothing is summed."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    rows = {row["task"]: row for row in
            client.get("/api/mine?handle=qinghao").json()["rows"]}
    auth = rows["Auth API"]
    assert (auth["points"], auth["priority"]) == ("5", "HIGH")
    assert auth["others"] == [{"handle": "bernard", "role": "reviewer"}]
    # Named only in Remarks: bernard is the PIC there, and still listed as such.
    assert rows["Map legend"]["others"] == [{"handle": "bernard", "role": "pic"}]


def test_mine_names_the_deliverables_a_row_serves_in_whichever_cell(client, realm, sprints):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md", "# Sprint 1 \u00b7 2026-08-03 \u2192 2026-08-17\n\n"
                 "| Task | PIC | Remarks |\n|---|---|---|\n| Auth [#D-7] | @QingHao | after D-4, [#M-2] |\n"
                 "| Plain | @QingHao | |\n\n- [ ] @QingHao ships D-9\n")
    assert [row["refs"] for row in client.get("/api/mine?handle=qinghao").json()["rows"]] == [[4, 7], [], [9]]


def test_the_capacity_and_carry_over_tables_are_not_read_as_work(client, realm, sprints):
    """Neither has a PIC column, and that is exactly the test -- both name
    people and neither assigns anything."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    sections = {row["section"] for row in client.get("/api/mine?handle=qinghao").json()["rows"]}
    assert sections == {"3. Product Work"}


def test_the_untouched_template_assigns_nobody(client, realm, sprints):
    """The shipped template's capacity table names four people. None of them is
    thereby carrying anything."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "QingHao, Shahirul, Song Le, Bernard",
                                 "mode": "allowlist"})
    with open(main.SPRINT_TEMPLATE, encoding="utf-8") as handle:
        write_sprint(sprints, "01.md", handle.read())

    assert client.get("/api/workload").json()["tally"]["total"] == 0


def test_the_bell_rings_for_open_and_blocked_but_not_done(client, realm, sprints):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    tally = client.get("/api/mine?handle=bernard").json()["tally"]
    # Reviewer on Auth API (open), PIC on Map legend (done), PIC on Import fix
    # (blocked). Blocked rings: stuck work is what wants a reminder.
    assert tally == {"open": 1, "blocked": 1, "done": 1, "ringing": 2, "total": 3}


def test_reading_mine_twice_gives_the_same_answer(client, realm, sprints):
    """No read state, no dismissal, no 'new since you last looked'."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    first = client.get("/api/mine?handle=qinghao").json()
    assert client.get("/api/mine?handle=qinghao").json() == first


def test_ticking_the_status_cell_stops_the_bell(client, realm, sprints):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)
    assert client.get("/api/mine?handle=qinghao").json()["tally"]["ringing"] > 0

    write_sprint(sprints, "01.md", WORK_TABLE.replace("| Development |", "| Done |"))
    assert client.get("/api/mine?handle=qinghao").json()["tally"]["ringing"] == 0


def test_mine_defaults_to_whoever_holds_the_cookie(client, realm, sprints):
    write_sprint(sprints, "01.md", WORK_TABLE)
    sign_in(client, realm)
    assert client.get("/api/mine").json()["handle"] == "qinghao"


def test_mine_answers_the_same_for_anybody_who_asks(client, realm, sprints):
    """There is nothing private here. A page that hid one person's rows from
    another would be the per-user view non-negotiable 7 rules out."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    anonymous = client.get("/api/mine?handle=bernard").json()
    sign_in(client, realm)
    assert client.get("/api/mine?handle=bernard").json() == anonymous


def test_a_name_the_directory_has_never_seen_is_a_state_not_an_error(client, sprints):
    answer = client.get("/api/mine?handle=nobody").json()
    assert answer["known"] is False
    assert answer["asked_for"] == "nobody"
    assert answer["rows"] == []


def test_the_workload_page_lists_everybody_including_the_idle(client, realm, sprints):
    """'Bernard has nothing this fortnight' is the answer somebody is looking
    for; dropping the row would read as Bernard not existing."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard, idle",
                                 "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    groups = client.get("/api/workload").json()["groups"]
    assert [group["handle"] for group in groups] == ["bernard", "qinghao", "idle"]
    assert groups[-1]["rows"] == []


def test_the_workload_page_is_not_gated_and_takes_no_handle(client, realm, sprints):
    """Everyone opens it and sees the same thing -- there is no root user."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao, bernard", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)

    anonymous = client.get("/api/workload").json()
    sign_in(client, realm)
    assert client.get("/api/workload").json() == anonymous


def test_a_handle_with_a_space_is_matched_whole(client, realm, sprints):
    """`templates/sprint.md` ships `@Song Le`. A word-character pattern would
    read that as `@Song` and drop the rest."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "Song Le, Song", "mode": "allowlist"})
    write_sprint(sprints, "01.md",
                 "# Sprint 1\n\n## 3. Product Work\n\n"
                 "| Task | PIC | Status |\n| --- | --- | --- |\n"
                 "| Migration note | @Song Le | Testing |\n")

    assert client.get("/api/mine?handle=Song Le").json()["tally"]["total"] == 1
    assert client.get("/api/mine?handle=Song").json()["tally"]["total"] == 0


def test_a_bare_name_in_prose_is_not_an_assignment(client, realm, sprints):
    """Outside a person column an `@` is required, or every mention of somebody
    becomes work they are carrying."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md",
                 "# Sprint 1\n\n## 3. Product Work\n\n"
                 "- ask qinghao about the realm\n- and email qinghao@example.com\n")

    assert client.get("/api/mine?handle=qinghao").json()["rows"] == []


def test_a_ticked_list_line_is_done(client, realm, sprints):
    """A fortnight is as often planned as a checklist as it is as a table, and a
    list line has no Status column to read."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md",
                 "# Sprint 1\n\n## Definition of Done\n\n"
                 "- [x] @qinghao merged it\n- [ ] @qinghao wrote it up\n")

    tally = client.get("/api/mine?handle=qinghao").json()["tally"]
    assert tally == {"open": 1, "blocked": 0, "done": 1, "ringing": 1, "total": 2}


def test_the_scan_names_the_sprint_a_row_came_from(client, realm, sprints):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md", WORK_TABLE)
    write_sprint(sprints, "02.md", WORK_TABLE.replace("Sprint 1", "Sprint 2"))

    rows = client.get("/api/mine?handle=qinghao").json()["rows"]
    assert {row["sprint"] for row in rows} == {1, 2}
    assert {row["file"] for row in rows} == {"01.md", "02.md"}


def test_the_scan_names_the_block_and_row_a_card_jumps_to(client, realm, sprints):
    """Indices into the blocks `/api/sprints/{n}` serves, so a card lands on its row."""
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    write_sprint(sprints, "01.md",
                 WORK_TABLE + "\n## Definition of Done\n\n- [ ] @qinghao wrote it up\n")

    blocks = client.get("/api/sprints/1").json()["blocks"]
    rows = {row["task"]: row for row in
            client.get("/api/mine?handle=qinghao").json()["rows"]}

    auth = rows["Auth API"]
    assert blocks[auth["block"]]["table"]["rows"][auth["row"]][0].strip() == "Auth API"
    line = next(row for task, row in rows.items() if "wrote it up" in task)
    assert blocks[line["block"]]["type"] == "list"
    assert line["row"] is None


def test_a_task_card_can_write_its_own_cells(client, realm, sprints):
    """The card's address is enough for the ordinary cell write, and nothing more.

    A subtask tick and Mark Done are both `PATCH .../cells` quoting what the scan
    read, so the file stays the one record and a stale card is refused, not merged.
    """
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username",
                                 "allowlist": "qinghao", "mode": "allowlist"})
    table = WORK_TABLE.replace(
        "| Auth API | @qinghao |",
        "| **Auth API**<br>- [x] endpoint<br>- [ ] retry | @qinghao |")
    write_sprint(sprints, "01.md", table + "\n## Done list\n\n- [ ] @qinghao wrote it up\n")

    rows = client.get("/api/mine?handle=qinghao").json()["rows"]
    auth = next(row for row in rows if row["task"].startswith("**Auth API**"))
    assert auth["head"][0] == "Task" and auth["task_col"] == 0
    assert auth["head"][auth["status_col"]] == "Status"
    line = next(row for row in rows if "wrote it up" in row["task"])
    assert (line["head"], line["task_col"], line["status_col"]) == (None, -1, -1)

    ticked = auth["task"].replace("- [ ] retry", "- [x] retry")
    done = client.patch("/api/sprints/1/cells", json={
        "at": auth["block"], "head": auth["head"], "cells": [
            {"r": auth["row"], "c": auth["task_col"], "expect": auth["task"], "text": ticked},
            {"r": auth["row"], "c": auth["status_col"], "expect": auth["status"],
             "text": "Done"},
        ]})
    assert done.status_code == 200
    after = next(row for row in client.get("/api/mine?handle=qinghao").json()["rows"]
                 if row["task"].startswith("**Auth API**"))
    assert after["state"] == "done" and "- [x] retry" in after["task"]

    stale = client.patch("/api/sprints/1/cells", json={
        "at": auth["block"], "head": auth["head"], "cells": [
            {"r": auth["row"], "c": auth["task_col"], "expect": auth["task"], "text": "x"}]})
    assert stale.status_code == 409


def test_no_deliverable_ever_gains_an_assignee(client, realm, sprints):
    """Assignment is markdown. Non-negotiable 4 is untouched by any of this."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    created = client.post(f"/api/phases/{phase['id']}/deliverables",
                          json={"name": "Auth API"}).json()
    assert "assignee" not in created
    assert "person_id" not in created


# --- the Issues reader --------------------------------------------------------

# The routes, the flag, the token mask and the change log. The hosts themselves
# are stubbed through `issues.http_client` -- the same one seam `test_issues.py`
# uses, so nothing here needs a network or a token either.


@pytest.fixture
def issues_on(monkeypatch):
    """The feature switched on, with every host answering with one open issue."""
    monkeypatch.setenv(issues.ENV_ISSUES, "on")

    def handler(request):
        return httpx.Response(200, json=[
            {"number": 1, "title": "Import drops dependencies", "state": "open",
             "html_url": "https://github.com/core/mm/issues/1",
             "labels": [{"name": "bug"}], "user": {"login": "engineer"},
             "comments": 2, "created_at": "2026-09-01T09:00:00Z",
             "updated_at": "2026-09-08T09:00:00Z"},
        ])

    monkeypatch.setattr(
        issues, "http_client",
        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(handler)),
    )


GITHUB_REPO = {"provider": "github", "owner": "core", "repo": "mm", "token": "t0ken"}


def configure_repos(client, repos):
    response = client.put("/api/issues/repos", json={"repos": repos})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_whole_feature_is_absent_until_the_environment_says_otherwise(client, monkeypatch):
    """Off means absent, not empty: a quiet page would read as no issues."""
    monkeypatch.delenv(issues.ENV_ISSUES, raising=False)
    for path in ("/api/issues", "/api/issues/totals", "/api/issues/changes"):
        assert client.get(path).status_code == 404
    assert client.put("/api/issues/repos", json={"repos": []}).status_code == 404
    # The one route that answers either way, because the shell asks it before
    # drawing and a 404 would look like an older build.
    off = client.get("/api/issues/config")
    assert off.status_code == 200
    assert off.json() == {"enabled": False, "repos": []}


def test_issues_are_read_live_and_carry_the_link_out(client, issues_on):
    configure_repos(client, [GITHUB_REPO])
    body = client.get("/api/issues").json()
    assert [issue["title"] for issue in body["issues"]] == ["Import drops dependencies"]
    assert body["issues"][0]["url"] == "https://github.com/core/mm/issues/1"
    assert body["errors"] == []


def test_one_read_answers_the_list_and_the_per_repository_counts(client, issues_on):
    """The Sprint panel draws both from this one payload, which is why it has no route of its own."""
    configure_repos(client, [GITHUB_REPO])
    body = client.get("/api/issues", params={"state": "open"}).json()
    assert body["counts"] == [{"repo_ref": "github:core/mm",
                              "repo_label": "core/mm", "count": 1}]
    assert [issue["repo_ref"] for issue in body["issues"]] == ["github:core/mm"]


def test_the_configured_token_never_reaches_the_frontend(client, issues_on):
    """Not the token, and not its tail. The Sign-in page already echoes one secret."""
    configured = configure_repos(client, [GITHUB_REPO])
    assert configured["repos"][0]["token_set"] is True
    assert "token" not in configured["repos"][0]
    assert "t0ken" not in client.get("/api/issues/config").text


def test_a_save_that_sends_no_token_keeps_the_stored_one(client, issues_on):
    """The page shows a mask; a save that echoed it back would store the dots."""
    configure_repos(client, [GITHUB_REPO])
    configure_repos(client, [{"provider": "github", "owner": "core", "repo": "mm",
                              "label": "Mastermind"}])
    stored = issues.repos_from_json(db.get_settings()["issues_repos"])
    assert stored[0]["token"] == "t0ken"
    assert stored[0]["label"] == "Mastermind"


def test_a_token_sent_empty_is_the_deliberate_clear(client, issues_on):
    configure_repos(client, [GITHUB_REPO])
    configure_repos(client, [{**GITHUB_REPO, "token": ""}])
    stored = issues.repos_from_json(db.get_settings()["issues_repos"])
    assert stored[0]["token"] == ""


def test_a_repository_listed_twice_is_refused(client, issues_on):
    response = client.put("/api/issues/repos",
                          json={"repos": [GITHUB_REPO, dict(GITHUB_REPO)]})
    assert response.status_code == 400


def test_an_unknown_provider_is_refused_by_name(client, issues_on):
    response = client.put("/api/issues/repos",
                          json={"repos": [{"provider": "bitbucket", "owner": "c", "repo": "m"}]})
    assert response.status_code == 400
    assert "bitbucket" in response.json()["detail"]


def test_the_change_log_records_what_moved_and_never_who(client, issues_on):
    configure_repos(client, [GITHUB_REPO])
    configure_repos(client, [{**GITHUB_REPO, "label": "Mastermind", "token": None}])
    changes = client.get("/api/issues/changes").json()["changes"]
    fields = [(row["field"], row["old_value"], row["new_value"]) for row in changes]
    assert ("label", "", "Mastermind") in fields
    assert ("repository", "", "github:core/mm") in fields
    # Amendment 7's bound, asserted rather than trusted.
    for row in changes:
        assert set(row) == {"id", "at", "repo_ref", "field", "old_value", "new_value"}


def test_the_change_log_never_stores_a_token_value(client, issues_on):
    configure_repos(client, [GITHUB_REPO])
    configure_repos(client, [{**GITHUB_REPO, "token": "rotated"}])
    body = client.get("/api/issues/changes").text
    assert "t0ken" not in body and "rotated" not in body
    assert issues.TOKEN_CHANGED in body


def test_the_issues_configuration_is_stripped_from_the_export(client, issues_on):
    """A token in the JSON that gets emailed. The `issues_` prefix is the one line."""
    configure_repos(client, [GITHUB_REPO])
    exported = client.get("/api/export")
    assert "t0ken" not in exported.text
    assert not [key for key in exported.json()["settings"] if key.startswith("issues_")]


def test_an_import_leaves_the_configured_repositories_alone(client, issues_on):
    """Importing somebody's plan must not reconfigure this deployment's connections."""
    configure_repos(client, [GITHUB_REPO])
    exported = client.get("/api/export").json()
    assert client.post("/api/import", json=exported).status_code == 200
    assert issues.repos_from_json(db.get_settings()["issues_repos"])[0]["token"] == "t0ken"


def test_the_change_log_is_not_exported(client, issues_on):
    configure_repos(client, [GITHUB_REPO])
    assert "issues_audit" not in client.get("/api/export").text


def test_no_deliverable_ever_gains_an_issue(client, issues_on):
    """Amendment 7's line: a planning unit that points at a ticket is one."""
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    created = client.post(f"/api/phases/{phase['id']}/deliverables",
                          json={"name": "Auth API"}).json()
    assert "issue_id" not in created and "issue_url" not in created


def test_nothing_writes_back_to_a_host(client, issues_on):
    """No comment, no close, no label. The link out is the feature."""
    paths = [getattr(route, "path", "") for route in app.routes
             if getattr(route, "path", "").startswith("/api/issues")]
    methods = {method for route in app.routes
               if getattr(route, "path", "").startswith("/api/issues")
               for method in getattr(route, "methods", set())}
    # The two writes are inward: PUT the configuration, POST a connection test
    # that does one GET against the host and stores nothing. Neither sends the
    # host anything to keep.
    assert methods <= {"GET", "PUT", "POST", "HEAD", "OPTIONS"}
    assert not [path for path in paths if path.rstrip("/").endswith(("comment", "close"))]
    writes = {getattr(route, "path", "") for route in app.routes
              if "POST" in getattr(route, "methods", set()) or "PUT" in getattr(route, "methods", set())}
    assert {path for path in writes if path.startswith("/api/issues")} == \
        {"/api/issues/repos", "/api/issues/test"}


def test_a_connection_test_uses_the_stored_token_when_the_page_sends_none(client, issues_on):
    """The page shows a mask, so Test has to work without the secret being retyped."""
    configure_repos(client, [GITHUB_REPO])
    answer = client.post("/api/issues/test", json={"provider": "github", "owner": "core",
                                                   "repo": "mm"})
    assert answer.status_code == 200
    assert answer.json()["ok"] is True


@pytest.mark.parametrize("address", [
    "https://evil.example.com", "http://api.github.com", "https://api.github.com:8443",
    "https://api.github.com@evil.example.com"])
def test_a_stored_token_never_follows_a_changed_address(client, issues_on, monkeypatch, address):
    """Changing only the address and pressing Test would hand the token to that server."""
    configure_repos(client, [GITHUB_REPO])
    sent = []
    monkeypatch.setattr(issues, "http_client", lambda timeout=None: httpx.Client(
        transport=httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(200, json=[]))))
    moved = {**GITHUB_REPO, "base_url": address, "token": None}
    answer = client.post("/api/issues/test", json=moved)
    assert answer.status_code == 200 and answer.json()["ok"] is False
    assert "Type the token again" in answer.json()["message"]
    saved = client.put("/api/issues/repos", json={"repos": [moved]})
    assert saved.status_code == 400 and "Type the token again" in saved.json()["detail"]
    assert sent == [] and "t0ken" not in answer.text + saved.text
    # Refused whole: the repository still points where it did, token and all.
    [held] = issues.repos_from_json(db.get_settings()["issues_repos"])
    assert (held["base_url"], held["token"]) == ("", "t0ken")
    # Typing it again, or going without one, is how the address does change.
    for token in ("retyped", ""):
        assert client.post("/api/issues/test", json={**moved, "token": token}).json()["ok"] is True
        assert "t0ken" not in str(sent[-1].headers)
    configure_repos(client, [{**moved, "token": ""}])
    assert issues.repos_from_json(db.get_settings()["issues_repos"])[0]["base_url"] == address


@pytest.mark.parametrize("address", ["https://api.github.com", "https://API.github.com:443/"])
def test_a_stored_token_is_kept_when_the_same_host_is_spelled_out(client, issues_on, address):
    configure_repos(client, [GITHUB_REPO])
    configure_repos(client, [{**GITHUB_REPO, "base_url": address, "token": None}])
    assert issues.repos_from_json(db.get_settings()["issues_repos"])[0]["token"] == "t0ken"


BAD_ADDRESS = "https://git.example.com:abc"


def store_a_bad_address():
    """A row saved before addresses were checked: the route no longer lets one in."""
    db.update_settings({"issues_repos": issues.repos_to_json([
        {"provider": "forgejo", "owner": "ops", "repo": "runbooks", "base_url": BAD_ADDRESS,
         "token": "s3cret"}, GITHUB_REPO])})


@pytest.mark.parametrize("token", ["typed", "", None])
def test_an_address_that_cannot_be_used_is_refused_by_name(client, issues_on, token):
    bad = {"provider": "forgejo", "owner": "ops", "repo": "runbooks", "base_url": BAD_ADDRESS,
           "token": token}
    tried = client.post("/api/issues/test", json=bad)
    assert tried.status_code == 200 and tried.json()["ok"] is False
    saved = client.put("/api/issues/repos", json={"repos": [GITHUB_REPO, bad]})
    assert saved.status_code == 400
    for said in (tried.json()["message"], saved.json()["detail"]):
        assert "ops/runbooks" in said and "cannot be used" in said
    assert client.get("/api/issues/config").json()["repos"] == []


def test_a_bad_address_already_stored_is_named_and_the_others_are_read(client, issues_on):
    store_a_bad_address()
    read = client.get("/api/issues").json()
    assert len(read["issues"]) == 1
    assert [error["repo_ref"] for error in read["errors"]] == ["forgejo:ops/runbooks"]
    totals = client.get("/api/issues/totals")
    assert totals.status_code == 200
    assert [error["repo_ref"] for error in totals.json()["errors"]] == ["forgejo:ops/runbooks"]


def test_a_bad_address_already_stored_can_be_left_corrected_or_removed(client, issues_on):
    store_a_bad_address()
    # It is still listed, so there is something to correct.
    rows = [{**row, "token": None} for row in client.get("/api/issues/config").json()["repos"]]
    assert [row["base_url"] for row in rows] == [BAD_ADDRESS, ""]
    # Another repository is added and this one is not blamed for a "new address".
    configure_repos(client, [*rows, {"provider": "gitlab", "owner": "data", "repo": "etl"}])
    held = issues.repos_from_json(db.get_settings()["issues_repos"])
    assert [repo["token"] for repo in held] == ["s3cret", "t0ken", ""]
    # A corrected address is a new server, so its token is typed again.
    right = {**rows[0], "base_url": "https://git.example.com"}
    refused = client.put("/api/issues/repos", json={"repos": [right, rows[1]]})
    assert refused.status_code == 400 and "Type the token again" in refused.json()["detail"]
    configure_repos(client, [{**right, "token": "again"}, rows[1]])
    assert client.get("/api/issues").json()["errors"] == []
    store_a_bad_address()
    configure_repos(client, [rows[1]])


def test_a_failed_connection_test_is_an_answer_not_an_error(client, issues_on, monkeypatch):
    monkeypatch.setattr(
        issues, "http_client",
        lambda timeout=None: httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(404, json={}))),
    )
    answer = client.post("/api/issues/test", json={"provider": "github", "owner": "core",
                                                   "repo": "nope", "token": "t"})
    assert answer.status_code == 200
    body = answer.json()
    assert body["ok"] is False and "cannot see it" in body["message"]


def test_a_connection_test_stores_nothing(client, issues_on):
    """Not the repository, and not the token that was tried."""
    client.post("/api/issues/test", json={"provider": "github", "owner": "core",
                                          "repo": "mm", "token": "typed-but-not-saved"})
    assert db.get_settings()["issues_repos"] in ("", "[]")
    assert client.get("/api/issues/changes").json()["changes"] == []


def test_the_totals_route_answers_per_state(client, issues_on, monkeypatch):
    monkeypatch.setattr(
        issues, "http_client",
        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=[], headers={"X-Total": "3"}))),
    )
    configure_repos(client, [{"provider": "gitlab", "owner": "core", "repo": "mm"}])
    body = client.get("/api/issues/totals").json()
    assert body["totals"] == {"open": 3, "closed": 3, "all": 3}
    assert body["partial"] is False


def test_totals_are_behind_the_flag_like_everything_else(client, monkeypatch):
    monkeypatch.delenv(issues.ENV_ISSUES, raising=False)
    assert client.get("/api/issues/totals").status_code == 404
    assert client.post("/api/issues/test", json={"provider": "github", "owner": "c",
                                                 "repo": "m"}).status_code == 404


# --- who changed what (PROMPT.md amendment 8) --------------------------------


def test_a_create_logs_one_row_naming_whoever_made_it(client):
    project = make_project(client)
    rows = client.get(f"/api/versions/project/{project['id']}").json()["rows"]
    assert len(rows) == 1
    # The field is empty for a creation, so it can never collide with a column.
    assert rows[0]["field"] == ""
    assert rows[0]["new_value"] == "Payments"


def test_an_edit_logs_only_the_fields_that_moved(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}",
               json={"name": "Payments", "tier": 2})

    tier = client.get(f"/api/versions/project/{project['id']}",
                      params={"field": "tier"}).json()["rows"]
    assert [(row["old_value"], row["new_value"]) for row in tier] == [("0", "2")]

    # Sent unchanged, so nothing is logged for it.
    name = client.get(f"/api/versions/project/{project['id']}",
                      params={"field": "name"}).json()["rows"]
    assert name == []


def test_bookkeeping_and_reordering_are_written_but_never_logged(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    client.put(f"/api/phases/{phase['id']}", json={"sort_order": 4})
    client.put(f"/api/projects/{project['id']}", json={"goal": "ship it"})

    assert client.get(f"/api/versions/phase/{phase['id']}",
                      params={"field": "sort_order"}).json()["rows"] == []
    assert client.get(f"/api/versions/project/{project['id']}",
                      params={"field": "updated_at"}).json()["rows"] == []


def test_history_accumulates_rather_than_overwriting(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    for points in (13, 21, 34):
        client.put(f"/api/phases/{phase['id']}", json={"effort_points": points})

    rows = client.get(f"/api/versions/phase/{phase['id']}",
                      params={"field": "effort_points"}).json()["rows"]
    assert [row["new_value"] for row in rows] == ["34", "21", "13"]


def test_every_row_of_one_edit_shares_a_stamp(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    client.put(f"/api/phases/{phase['id']}",
               json={"start_date": "2026-02-02", "effort_points": 13})

    rows = [row for row in
            client.get(f"/api/versions/phase/{phase['id']}").json()["rows"]
            if row["field"]]
    assert len(rows) == 2
    assert rows[0]["at"] == rows[1]["at"]


def test_blame_answers_a_whole_subtree_in_one_call(client):
    project = make_project(client)
    first = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    second = make_phase(client, project["id"], "Ship", "2026-03-02", 1, 3)
    client.put(f"/api/phases/{first['id']}", json={"effort_points": 21})
    client.put(f"/api/phases/{second['id']}", json={"status": "in_progress"})

    body = client.get("/api/blame/phase",
                      params={"ids": f"{first['id']},{second['id']}"}).json()
    assert body["blame"][str(first["id"])]["effort_points"]["new_value"] == "21"
    assert body["blame"][str(second["id"])]["status"]["new_value"] == "in_progress"


def test_blame_says_what_moved_and_how_much_is_behind_it(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    for points in (13, 21, 34):
        client.put(f"/api/phases/{phase['id']}", json={"effort_points": points})

    row = client.get("/api/blame/phase", params={"ids": phase["id"]}) \
        .json()["blame"][str(phase["id"])]["effort_points"]
    # The newest change, and the count of every change behind it -- what the
    # hint needs to say "21 to 34, and there are two earlier ones".
    assert (row["old_value"], row["new_value"]) == ("21", "34")
    assert row["changes"] == 3


def test_a_creation_row_counts_but_does_not_pretend_to_be_a_field(client):
    project = make_project(client)
    row = client.get("/api/blame/project", params={"ids": project["id"]}) \
        .json()["blame"][str(project["id"])][""]
    assert row["old_value"] == "" and row["new_value"] == "Payments"
    assert row["changes"] == 1


def test_with_the_gate_off_the_author_is_empty_and_the_write_still_lands(client):
    project = make_project(client)
    response = client.put(f"/api/projects/{project['id']}", json={"tier": 3})
    assert response.status_code == 200
    rows = client.get(f"/api/versions/project/{project['id']}",
                      params={"field": "tier"}).json()["rows"]
    assert rows[0]["author"] == ""


def test_deleting_a_project_takes_the_whole_plans_history_with_it(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    deliverable = client.post(f"/api/phases/{phase['id']}/deliverables",
                              json={"name": "Schema note"}).json()
    client.put(f"/api/deliverables/{deliverable['id']}", json={"done": True})
    assert client.get(f"/api/versions/deliverable/{deliverable['id']}").json()["rows"]

    client.delete(f"/api/projects/{project['id']}")
    with db.connect() as connection:
        left = connection.execute("SELECT COUNT(*) FROM item_version").fetchone()[0]
    assert left == 0


def test_the_log_is_out_of_the_export_and_cleared_by_an_import(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"goal": "ship it"})
    payload = client.get("/api/export").json()
    assert "item_version" not in payload
    assert "versions" not in payload

    assert client.post("/api/import", json=payload).status_code == 200
    with db.connect() as connection:
        left = connection.execute("SELECT COUNT(*) FROM item_version").fetchone()[0]
    assert left == 0


def test_a_history_read_says_how_far_back_it_reaches(client, monkeypatch):
    # The panel names a field's starting value only when nothing older could
    # have been pruned, so it has to be told the window the prune keeps.
    project = make_project(client)
    url = f"/api/versions/project/{project['id']}"
    assert client.get(url).json()["keep_days"] == db.VERSION_KEEP_DAYS
    monkeypatch.setenv(db.ENV_VERSION_KEEP_DAYS, "30")
    assert client.get(url).json()["keep_days"] == 30
    monkeypatch.setenv(db.ENV_VERSION_KEEP_DAYS, "0")
    assert client.get(url).json()["keep_days"] == 0


def test_a_table_that_is_not_versioned_is_a_404(client):
    assert client.get("/api/versions/sprint/1").status_code == 404
    assert client.get("/api/blame/settings", params={"ids": "1"}).status_code == 404


def test_the_prune_keeps_the_newest_row_for_every_field(client, tmp_path):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 8)
    for points in (13, 21, 34):
        client.put(f"/api/phases/{phase['id']}", json={"effort_points": points})

    old = (datetime.now(timezone.utc) - timedelta(days=4000)).isoformat(timespec="seconds")
    with db.connect() as connection:
        connection.execute("UPDATE item_version SET at = ?", (old,))

    db.prune_versions(days=1825)
    rows = client.get(f"/api/versions/phase/{phase['id']}",
                      params={"field": "effort_points"}).json()["rows"]
    # One survivor, and it is the newest -- a field untouched for years must
    # still be able to say who set it.
    assert [row["new_value"] for row in rows] == ["34"]


def test_zero_days_switches_the_prune_off(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={"tier": 1})
    with db.connect() as connection:
        connection.execute("UPDATE item_version SET at = '2001-01-01T00:00:00+00:00'")
    assert db.prune_versions(days=0) == 0
    assert client.get(f"/api/versions/project/{project['id']}").json()["rows"]


def test_a_typo_in_the_retention_variable_falls_back_instead_of_raising(monkeypatch):
    monkeypatch.setenv(db.ENV_VERSION_KEEP_DAYS, "not a number")
    assert db.version_keep_days() == db.VERSION_KEEP_DAYS
    monkeypatch.setenv(db.ENV_VERSION_KEEP_DAYS, "30")
    assert db.version_keep_days() == 30
    monkeypatch.setenv(db.ENV_VERSION_KEEP_DAYS, "0")
    assert db.version_keep_days() == 0


# --- a sprint file's older selves (PROMPT.md amendment 9) ---------------------


def sprint_history(client, number=3):
    return client.get(f"/api/sprints/{number}/history").json()["versions"]


def test_a_save_keeps_the_copy_it_replaced(client, sprints):
    write_sprint(sprints)
    first = read_sprint(client)
    client.put("/api/sprints/3", json={"text": "second\n", "mtime": first["mtime"]})

    edits = sprint_history(client)
    assert len(edits) == 1
    assert edits[0]["summary"] == "saved the whole file"
    assert edits[0]["snapshot"].startswith("03-")

    kept = client.get(f"/api/sprints/3/history/{edits[0]['snapshot']}").json()
    # The copy is what was there *before* the save, which is the whole point.
    assert kept["text"] == first["text"]


def test_snapshots_are_files_beside_the_sprint_and_invisible_to_it(client, sprints):
    write_sprint(sprints)
    first = read_sprint(client)
    client.put("/api/sprints/3", json={"text": "second\n", "mtime": first["mtime"]})

    history = sprints / ".history"
    assert history.is_dir()
    assert [path.suffix for path in history.iterdir()] == [".md"]
    # No sprint content in the database, and the picker cannot see the copies.
    assert [one["number"] for one in client.get("/api/sprints").json()] == [3]


def test_the_editors_autosaves_fold_into_one_version(client, sprints):
    write_sprint(sprints)
    for text in ("one\n", "two\n", "three\n"):
        client.put("/api/sprints/3",
                   json={"text": text, "mtime": read_sprint(client)["mtime"]})

    # One copy, because they landed inside the window and by the same author.
    # Forty versions of one afternoon is not a history anybody can read.
    assert len(list((sprints / ".history").iterdir())) == 1
    # And **one entry**, not three that would all compare identically -- the log
    # records saves, the list shows versions.
    versions = sprint_history(client)
    assert len(versions) == 1
    assert versions[0]["saves"] == 3
    # Every save is still recorded underneath; only the reading is folded.
    assert len(db.list_sprint_edits("03.md")) == 3


def test_the_window_is_aged_from_the_copy_not_from_the_last_save(client, sprints,
                                                                 monkeypatch):
    # Saving steadily must not hold one version open forever. Measured from the
    # previous save, an hour of editing produced a single version and the feature
    # read as broken.
    write_sprint(sprints)
    monkeypatch.setattr(main, "SPRINT_COALESCE_SECONDS", 3600)
    client.put("/api/sprints/3",
               json={"text": "one\n", "mtime": read_sprint(client)["mtime"]})
    assert len(sprint_history(client)) == 1

    # Age the copy past the window, leaving the log row's own time alone.
    copy = next((sprints / ".history").iterdir())
    old = time.time() - 4000
    os.utime(copy, (old, old))

    client.put("/api/sprints/3",
               json={"text": "two\n", "mtime": read_sprint(client)["mtime"]})
    versions = sprint_history(client)
    assert len(versions) == 2, versions
    assert len(list((sprints / ".history").iterdir())) == 2


def save_as(client, monkeypatch, author, text):
    monkeypatch.setattr(main, "signed_in_name", lambda request: author)
    client.put("/api/sprints/3", json={"text": text, "mtime": read_sprint(client)["mtime"]})


def test_two_people_saving_in_turn_share_one_copy_inside_the_window(client, sprints,
                                                                    monkeypatch):
    # Per author, alternating autosaves opened a copy nearly every time, and a
    # minute of two people in one file filled the cap and erased its history.
    write_sprint(sprints)
    for turn in range(6):
        save_as(client, monkeypatch, ("alice", "bob")[turn % 2], f"turn {turn}\n")

    assert len(list((sprints / ".history").iterdir())) == 1
    versions = sprint_history(client)
    assert len(versions) == 1
    assert versions[0]["saves"] == 6
    assert sorted(versions[0]["authors"]) == ["alice", "bob"]


def test_each_version_shows_what_its_own_saves_changed(client, sprints, monkeypatch):
    # Every copy used to be compared with the file now, so the newest edit showed
    # in every entry and Alice's entry held none of her work.
    monkeypatch.setattr(main, "SPRINT_COALESCE_SECONDS", 0)
    write_sprint(sprints, text="start\n")
    save_as(client, monkeypatch, "alice", "start\nalice\n")
    save_as(client, monkeypatch, "bob", "start\nalice\nbob\n")
    save_as(client, monkeypatch, "carol", "start\nalice\nbob\ncarol\n")

    def changed(version):
        read = client.get(f"/api/sprints/3/history/{version['snapshot']}").json()
        return [(row["kind"], row["text"]) for row in read["change"]
                if row["kind"] in ("add", "drop")]

    by_author = {version["authors"][0]: version for version in sprint_history(client)}
    assert changed(by_author["alice"]) == [("add", "alice")]
    assert changed(by_author["bob"]) == [("add", "bob")]
    assert changed(by_author["carol"]) == [("add", "carol")]

    # `diff` keeps its meaning -- what putting the copy back would change -- so
    # Alice's copy still undoes all three.
    alice = client.get(
        f"/api/sprints/3/history/{by_author['alice']['snapshot']}").json()
    assert alice["tally"]["added"] == 3
    # The newest version's "after" is the file itself.
    assert client.get(
        f"/api/sprints/3/history/{by_author['carol']['snapshot']}").json()["next"] == ""


def test_a_restore_puts_the_file_back_and_logs_itself(client, sprints):
    write_sprint(sprints)
    first = read_sprint(client)
    client.put("/api/sprints/3", json={"text": "wrong\n", "mtime": first["mtime"]})
    name = sprint_history(client)[0]["snapshot"]

    restored = client.post("/api/sprints/3/restore", json={"name": name})
    assert restored.status_code == 200
    assert restored.json()["text"] == first["text"]
    assert read_sprint(client)["text"] == first["text"]

    edits = sprint_history(client)
    assert edits[0]["summary"] == f"restored the copy from {name}"
    # A restore is itself undoable: it snapshotted what it replaced, and forced
    # past the coalescing window rather than folding into the save before it.
    assert edits[0]["snapshot"] and edits[0]["snapshot"] != name
    assert client.get(
        f"/api/sprints/3/history/{edits[0]['snapshot']}").json()["text"] == "wrong\n"


def test_a_snapshot_name_from_outside_this_files_history_is_a_404(client, sprints):
    write_sprint(sprints)
    first = read_sprint(client)
    client.put("/api/sprints/3", json={"text": "second\n", "mtime": first["mtime"]})

    # Another file's copy, and a name that is nobody's. Neither is this file's
    # history, so neither is readable through it.
    for name in ("04-20260101-000000.md", "nonsense.md"):
        assert client.get(f"/api/sprints/3/history/{name}").status_code == 404
        assert client.post("/api/sprints/3/restore",
                           json={"name": name}).status_code == 404

    # A traversal never reaches the route at all -- the slashes make it a
    # different path. The restore body has no such protection, which is why the
    # name is checked against the listing rather than joined onto a directory.
    assert client.post("/api/sprints/3/restore",
                       json={"name": "../../data/roadmap.db"}).status_code == 404
    assert client.post("/api/sprints/3/restore",
                       json={"name": "../03.md"}).status_code == 404


def test_the_cap_drops_the_oldest_and_the_row_stops_claiming_it(client, sprints,
                                                                monkeypatch):
    monkeypatch.setenv(main.ENV_SPRINT_KEEP, "2")
    # No coalescing, so each save is its own copy.
    monkeypatch.setattr(main, "SPRINT_COALESCE_SECONDS", 0)
    write_sprint(sprints)
    for text in ("one\n", "two\n", "three\n", "four\n"):
        client.put("/api/sprints/3",
                   json={"text": text, "mtime": read_sprint(client)["mtime"]})

    kept = sorted(path.name for path in (sprints / ".history").iterdir())
    assert len(kept) == 2, kept

    versions = sprint_history(client)
    # Two versions that can still be read, plus one entry standing for the saves
    # whose copies have gone.
    still_there = sorted(one["snapshot"] for one in versions if one["snapshot"])
    assert still_there == kept
    dropped = [one for one in versions if not one["snapshot"]]
    assert len(dropped) == 1 and dropped[0]["saves"] == 2


def test_a_typo_in_the_sprint_cap_falls_back_instead_of_raising(monkeypatch):
    monkeypatch.setenv(main.ENV_SPRINT_KEEP, "not a number")
    assert main.sprint_keep() == main.SPRINT_KEEP
    monkeypatch.setenv(main.ENV_SPRINT_KEEP, "3")
    assert main.sprint_keep() == 3
    monkeypatch.setenv(main.ENV_SPRINT_KEEP, "0")
    assert main.sprint_keep() == 0


def test_history_is_asked_of_one_file_and_never_across_them(client, sprints):
    # There is no route that lists saves across files, and that is deliberate --
    # a panel of everything that changed today is the activity feed Non-goals
    # refuses. The only door in is a sprint number.
    write_sprint(sprints)
    assert client.get("/api/sprints/9/history").status_code == 404
    paths = [getattr(route, "path", "") for route in app.routes]
    assert "/api/sprint-edits" not in paths
    assert "/api/history" not in paths


# --- Ctrl+K search ------------------------------------------------------------


def search_plan(client, sprints):
    project = make_project(client, name="Unified Search", start="2026-06-01")
    phase = make_phase(client, project["id"], "Beta rollout", "2026-07-13", 3, 30)
    make_phase(client, project["id"], "Index rebuild", "2026-06-15", 4, 40)
    make_milestone(client, project["id"], "Search beta to 10 teams")
    harness = make_deliverable(client, phase["id"], "Relevance harness")
    stage_sprint(sprints, 1, (
        "# Sprint 1 · 2026-08-17 → 2026-08-31\n\n"
        "## 1. Sprint Goal\n\n"
        "Get the harness running, so the beta decision is made on numbers.\n\n"
        "| Task | PIC |\n|---|---|\n| Fork list | @sam |\n| Beta smoke test | @avery |\n"
    ))
    return project, phase, harness


def search(client, q):
    response = client.get("/api/search", params={"q": q})
    assert response.status_code == 200, response.text
    return response.json()


def test_search_finds_phases_checkpoints_and_sprint_text(client, sprints):
    project, phase, _ = search_plan(client, sprints)
    hits = search(client, "BETA")
    kinds = [(hit["kind"], hit["title"]) for hit in hits]
    assert ("phase", "Beta rollout") in kinds
    assert ("checkpoint", "Search beta to 10 teams") in kinds
    assert ("phase", "Index rebuild") not in kinds
    beta = next(hit for hit in hits if hit["kind"] == "phase")
    assert beta["id"] == phase["id"] and beta["project_id"] == project["id"]
    assert "Unified Search" in beta["meta"]
    sprint = next(hit for hit in hits if hit["kind"] == "sprint")
    assert sprint["number"] == 1
    assert sprint["title"].startswith("Sprint 1")
    assert "beta decision" in sprint["meta"]
    # The paragraph comes first in the file, so it is the block the jump lands on.
    assert sprint["block"] == 2 and sprint["row"] is None


def test_search_lands_a_table_hit_on_its_row(client, sprints):
    search_plan(client, sprints)
    sprint = next(hit for hit in search(client, "smoke") if hit["kind"] == "sprint")
    assert sprint["block"] == 3 and sprint["row"] == 1
    assert "Beta smoke test" in sprint["meta"]


def test_a_deliverable_reference_finds_exactly_that_deliverable(client, sprints):
    project, phase, harness = search_plan(client, sprints)
    for spelling in (f"D-{harness['id']}", f"d{harness['id']}", f"[#D-{harness['id']}]"):
        hits = [hit for hit in search(client, spelling) if hit["kind"] == "deliverable"]
        assert [hit["id"] for hit in hits] == [harness["id"]], spelling
        assert hits[0]["project_id"] == project["id"]
        assert hits[0]["phase_id"] == phase["id"]


def test_a_query_under_two_characters_finds_nothing(client, sprints):
    search_plan(client, sprints)
    assert search(client, "") == []
    assert search(client, " b ") == []


def test_an_idea_is_found_as_an_idea(client):
    client.post("/api/projects", json={"name": "Mobile offline mode", "start_date": "",
                                       "stage": "idea"})
    hits = search(client, "offline")
    assert [(hit["kind"], hit["title"]) for hit in hits] == [("idea", "Mobile offline mode")]


def test_search_reads_only_the_disposable_sprint_folder(client, sprints):
    # `sprints` points SPRINTS_DIR at tmp_path; nothing staged there, nothing found.
    assert main.SPRINTS_DIR == str(sprints)
    assert [hit for hit in search(client, "sprint") if hit["kind"] == "sprint"] == []


# --- commitments: reasons, baselines, actual dates (amendment 15) ------------


def test_moving_a_committed_date_without_a_reason_is_refused_and_saves_nothing(client):
    project = make_project(client)  # 'active': committed
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)

    refused = client.put(f"/api/phases/{phase['id']}", json={"start_date": "2026-02-02"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["needs_reason"] is True
    assert refused.json()["detail"]["fields"] == ["start_date"]
    assert plan_of(client, project["id"])["phases"][0]["start_date"] == "2026-01-05"

    # A blank reason is no reason.
    assert client.put(f"/api/phases/{phase['id']}", json={
        "start_date": "2026-02-02", "reason": "   "}).status_code == 422


def test_the_reason_is_logged_on_the_change_and_shown_on_its_tip(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    assert client.put(f"/api/phases/{phase['id']}", json={
        "start_date": "2026-02-02", "reason": "Vendor keys late"}).status_code == 200

    rows = client.get(f"/api/versions/phase/{phase['id']}",
                      params={"field": "start_date"}).json()["rows"]
    assert rows[0]["reason"] == "Vendor keys late"
    blame = client.get("/api/blame/phase", params={"ids": phase["id"]}).json()
    assert blame["blame"][str(phase["id"])]["start_date"]["reason"] == "Vendor keys late"


def test_an_idea_and_a_first_date_need_no_reason(client):
    idea = client.post("/api/projects", json={
        "name": "Someday", "start_date": "2026-01-05", "stage": "idea"}).json()
    phase = make_phase(client, idea["id"], "Spike", "2026-01-05", 1, 5)
    assert client.put(f"/api/phases/{phase['id']}",
                      json={"start_date": "2026-03-02"}).status_code == 200

    project = make_project(client)
    undated = make_phase(client, project["id"], "Later", "", 2, 10)
    assert client.put(f"/api/phases/{undated['id']}",
                      json={"start_date": "2026-03-02"}).status_code == 200


def test_the_first_change_records_the_promise_it_moved_away_from(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    # Dated at birth on a committed project: that is the promise.
    assert phase["baseline_end"] == "2026-01-16"

    client.put(f"/api/phases/{phase['id']}", json={
        "duration_weeks": 3, "reason": "Scope grew"})
    moved = plan_of(client, project["id"])["phases"][0]
    assert moved["baseline_end"] == "2026-01-16"
    assert moved["variance"]["slip"] == 7


def test_uncommitting_needs_a_reason_and_cannot_launder_a_slip(client):
    """The loophole the requester named: commit, uncommit, re-date, recommit."""
    project = client.post("/api/projects", json={
        "name": "Payments", "start_date": "2026-01-05", "stage": "idea"}).json()
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    assert phase["baseline_end"] == ""  # an idea promises nothing

    client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    assert plan_of(client, project["id"])["phases"][0]["baseline_end"] == "2026-01-16"

    assert client.put(f"/api/projects/{project['id']}",
                      json={"stage": "idea"}).status_code == 422
    assert client.put(f"/api/projects/{project['id']}", json={
        "stage": "idea", "reason": "Paused by management"}).status_code == 200
    # As an idea, the date moves freely...
    assert client.put(f"/api/phases/{phase['id']}",
                      json={"start_date": "2026-03-02"}).status_code == 200
    client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    # ...but the promise is still the first one.
    again = plan_of(client, project["id"])["phases"][0]
    assert again["baseline_end"] == "2026-01-16"
    assert again["variance"]["slip"] > 0


def test_closing_a_phase_records_the_day_and_reopening_clears_it(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    closed = client.put(f"/api/phases/{phase['id']}", json={"status": "done"}).json()
    assert closed["delivered_on"] == date.today().isoformat()

    # Correcting the recorded day moves the comparison with the promise, so on
    # a committed project it needs a reason like a planned date does.
    refused = client.put(f"/api/phases/{phase['id']}", json={"delivered_on": "2026-01-20"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["fields"] == ["delivered_on"]
    corrected = client.put(f"/api/phases/{phase['id']}", json={
        "delivered_on": "2026-01-20", "reason": "Ticked late; it shipped on the 20th"}).json()
    assert corrected["variance"]["late"] == 4  # due Fri 16 Jan, done Tue 20th

    reopened = client.put(f"/api/phases/{phase['id']}", json={"status": "in_progress"})
    assert reopened.json()["delivered_on"] == ""


def test_reaching_a_checkpoint_records_the_day(client):
    project = make_project(client)
    milestone = client.post(f"/api/projects/{project['id']}/milestones", json={
        "name": "Launch", "target_date": "2026-03-02"}).json()
    assert milestone["baseline_target"] == "2026-03-02"
    reached = client.put(f"/api/milestones/{milestone['id']}",
                         json={"achieved": True}).json()
    assert reached["achieved_on"] == date.today().isoformat()
    early = client.put(f"/api/milestones/{milestone['id']}", json={
        "achieved_on": "2026-02-27", "reason": "Reached on the 27th; ticked today"}).json()
    assert early["variance"]["late"] == -3


def test_a_shift_needs_a_reason_and_keeps_each_promise(client):
    project, design, build, milestone = shift_setup(client)
    url = f"/api/projects/{project['id']}/shift"
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"}]
    assert client.post(url, json={"days": 7, "items": items}).status_code == 422
    client.post(url, json={"days": 7, "items": items, "reason": "Moved with Design"})
    moved = plan_of(client, project["id"])["phases"][1]
    assert moved["start_date"] == "2026-12-07"
    assert moved["baseline_start"] == "2026-11-30"
    rows = client.get(f"/api/versions/phase/{build['id']}",
                      params={"field": "start_date"}).json()["rows"]
    assert rows[0]["reason"] == "Moved with Design"


def test_rebaseline_resets_the_promise_only_with_a_reason(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    client.put(f"/api/phases/{phase['id']}", json={"duration_weeks": 4, "reason": "Scope"})
    url = f"/api/projects/{project['id']}/baseline"

    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"reason": "Replan agreed 3 Feb"}).json()["reset"] == 1
    rebased = plan_of(client, project["id"])["phases"][0]
    assert rebased["baseline_end"] == "2026-01-30"
    assert rebased["variance"]["slip"] == 0
    rows = client.get(f"/api/versions/project/{project['id']}",
                      params={"field": "baseline"}).json()["rows"]
    assert rows[0]["reason"] == "Replan agreed 3 Feb"


def test_promises_and_deliveries_survive_a_round_trip(client):
    project = make_project(client)
    phase = make_phase(client, project["id"], "Build", "2026-01-05", 2, 20)
    client.put(f"/api/phases/{phase['id']}", json={
        "status": "done", "delivered_on": "2026-01-15", "reason": "Finished on the 15th"})
    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    assert client.post("/api/import", json=exported).status_code == 200
    back = plan_of(client, project["id"])["phases"][0]
    assert (back["baseline_end"], back["delivered_on"]) == ("2026-01-16", "2026-01-15")


# --- the year review (PROMPT.md amendment 16) ----------------------------------

REVIEW_SPRINT = """# Sprint 1 · 2026-03-02 → 2026-03-16

## 3. Product Work

| Task | PIC | Reviewer | SP | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| Token refresh D-{deliverable} | @QingHao 60% @Bernard 40% | @Song Le | 5 | HIGH | Done |
| Retry on 401 | @QingHao @Bernard | @Bernard | 4 | HIGH | Finished |
| Rotate keys | @QingHao 70% @Bernard 70% | | 3 | HIGH | Done |
| Not yet | @QingHao | | 8 | HIGH | Development |
| **Total** | | | 20 | | |

## 4. Enablement / Platform Work

| Work | PIC | Reviewer | SP | Commitment | Status |
| --- | --- | --- | --- | --- | --- |
| CI cache | @Bernard | @QingHao | 5 | | Done |

## 5. Unplanned / Interrupt Work

| Date | Work | Purpose | PIC | Actual Time | Impact / Remarks |
|---|---|---|---|---|---|
| 03-04 | Webhook incident | prod | @Song Le | 1h 30m | |
|  |  |  |  |  |  |
"""


def review_plan(client, sprints):
    db.seed_people(["QingHao", "Bernard", "Song Le"])
    project = make_project(client, "Payments v2", "2026-03-02")
    client.put(f"/api/projects/{project['id']}", json={"owner": "@QingHao", "kind": "feature"})
    phase = make_phase(client, project["id"], "Build", "2026-03-02", 4, 20)
    deliverable = make_deliverable(client, phase["id"], "Token refresh")
    write_sprint(sprints, "01.md", REVIEW_SPRINT.replace("{deliverable}", str(deliverable["id"])))
    return project, phase


def test_the_team_review_reads_the_sprint_files_for_the_year(client, sprints):
    project, _ = review_plan(client, sprints)
    review = client.get("/api/review?year=2026").json()

    assert review["subject"] == "team"
    assert review["work"]["product"] == {"sp": 9.0, "items": 2}
    assert review["work"]["platform"]["sp"] == 5.0
    assert review["work"]["interrupts"]["hours"] == 1.5
    assert review["work"]["reviews"]["count"] == 3
    assert [one["problem"] for one in review["problems"]] == ["Shares add up to 140%, not 100%."]

    glance = {one["handle"]: one for one in review["glance"]}
    assert glance["QingHao"]["product_sp"] == 5.0
    assert glance["Bernard"]["product_sp"] == 4.0
    assert glance["QingHao"]["owned"] == 1 and glance["QingHao"]["big"] == 1
    assert [one["id"] for one in review["projects"]] == [project["id"]]


def test_another_year_reads_nothing_from_this_years_sprints(client, sprints):
    review_plan(client, sprints)
    review = client.get("/api/review?year=2025").json()
    assert review["work"]["product"]["sp"] == 0
    assert 2026 in review["years"]


def test_a_person_review_names_what_they_owned_and_did(client, sprints):
    project, _ = review_plan(client, sprints)
    review = client.get("/api/review?year=2026&subject=@qinghao").json()

    assert review["subject"] == "QingHao"
    assert review["work"]["product"] == {"sp": 5.0, "items": 2}
    assert review["work"]["reviews"]["count"] == 1
    assert review["owned"] == {"count": 1, "big": 1, "small": 0, "delivered": 0}
    assert review["work"]["projects"] == [
        {"project_id": project["id"], "items": 1, "sp": 3.0, "name": "Payments v2"}]
    assert len(review["problems"]) == 1

    assert client.get("/api/review?year=2026&subject=nobody").status_code == 404


def test_the_big_project_threshold_is_a_setting(client, sprints):
    review_plan(client, sprints)
    assert client.put("/api/settings", json={"review_big_points": 30}).status_code == 200
    review = client.get("/api/review?year=2026").json()
    assert review["settings"]["big_points"] == 30
    assert review["projects"][0]["big"] is False
    assert client.put("/api/settings", json={"review_big_points": 0}).status_code == 422


def test_review_credit_is_a_setting_and_never_sp(client, sprints):
    review_plan(client, sprints)
    client.put("/api/settings", json={"review_credit": 0.5})
    review = client.get("/api/review?year=2026&subject=Bernard").json()
    assert review["work"]["reviews"] == {"count": 1, "credit": 0.5}
    assert review["work"]["product"]["sp"] == 4.0


def test_delivery_and_slips_with_their_reasons(client, sprints):
    project, phase = review_plan(client, sprints)
    gate = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Go-live", "target_date": "2026-03-27"}).json()
    moved = client.put(f"/api/milestones/{gate['id']}",
                       json={"target_date": "2026-04-03", "reason": "Vendor keys arrived late"})
    assert moved.status_code == 200
    client.put(f"/api/milestones/{gate['id']}",
               json={"achieved": True, "achieved_on": "2026-04-06",
                     "reason": "Went live on the 6th"})

    # Every checkpoint reached is `ready`, not yet delivered (amendment 18).
    review = client.get("/api/review?year=2026").json()
    assert review["delivered"]["count"] == 0
    assert client.put(f"/api/projects/{project['id']}", json={
        "stage": "done", "end_kind": "finished",
        "end_note": "Payments live."}).status_code == 200

    review = client.get("/api/review?year=2026").json()
    assert review["delivered"]["count"] == 1
    delivered = review["projects"][0]
    assert (delivered["delivered_on"], delivered["delivered_late"]) == ("2026-04-06", 10)
    assert delivered["delivered_against"] == "promise"
    assert review["checkpoints"]["late"] == 1
    # The back-dated tick needed a reason, and is listed beside the slip so a
    # delivery day nobody saw being set is not invisible to the review.
    assert [(one["item"], one["fields"], one["days"], one["reason"])
            for one in review["slips"]] == [
        ("Go-live", ["target_date"], 7, "Vendor keys arrived late"),
        ("Go-live", ["achieved_on"], None, "Went live on the 6th")]
    assert review["kinds"] == [{"kind": "feature", "count": 1}]

    mine = client.get("/api/review?year=2026&subject=QingHao").json()
    assert mine["owned"]["delivered"] == 1
    assert len(mine["slips"]) == 2


def test_the_review_settings_travel_in_the_export(client):
    client.put("/api/settings", json={"review_big_points": 21, "review_credit": 2})
    exported = client.get("/api/export").json()
    assert exported["settings"]["review_big_points"] == 21
    client.put("/api/settings", json={"review_big_points": 15, "review_credit": 1})
    assert client.post("/api/import", json=exported).status_code == 200
    settings = db.get_settings()
    assert (settings["review_big_points"], settings["review_credit"]) == (21, 2.0)


def test_the_ai_box_is_off_without_a_key_and_the_review_still_answers(client, sprints, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    review_plan(client, sprints)
    found = client.get("/api/review/ai?year=2026").json()
    assert found["status"] == "off"
    assert client.get("/api/review?year=2026").status_code == 200


def test_the_status_picker_offers_what_the_files_already_say(client, sprints):
    write_sprint(sprints, "01.md", REVIEW_SPRINT.replace("{deliverable}", "1"))
    write_sprint(sprints, "02.md", REVIEW_SPRINT.replace("{deliverable}", "1")
                 .replace("# Sprint 1 · 2026-03-02 → 2026-03-16", "# Sprint 2 · 2026-03-16 → 2026-03-30")
                 .replace("| Development |", "| development |"))
    statuses = client.get("/api/sprints/statuses").json()
    assert statuses[0] == {"value": "Done", "count": 6, "state": "done"}
    by_value = {one["value"].lower(): one for one in statuses}
    assert by_value["finished"]["state"] == "done"
    assert by_value["development"]["count"] == 2
    assert all(one["value"] != "" for one in statuses)


# --- follow-ups from the review of #8, 2026-12-11 ------------------------------

def test_items_that_follow_a_reasoned_edit_say_so_without_asking_again(client):
    project, design, build, milestone = shift_setup(client)
    assert client.put(f"/api/phases/{design['id']}", json={
        "duration_weeks": 3, "reason": "Scope grew"}).status_code == 200
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"},
             {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-21"}]
    assert client.post(f"/api/projects/{project['id']}/shift", json={
        "days": 7, "items": items, "follows": design["id"]}).status_code == 200
    tip = client.get(f"/api/versions/phase/{build['id']}",
                     params={"field": "start_date"}).json()["rows"][0]
    assert tip["reason"] == "\u21b3 Moved with \u201cDesign\u201d"


# --- review fixes, 2026-12-11 -------------------------------------------------

SUB_HEADED_SPRINT = """# Sprint 2 · 2026-03-16 → 2026-03-30

## 4. Enablement / Platform Work

### Carry-over

| Task | **PIC** | Reviewers | SP | **Status** |
| --- | --- | --- | --- | --- |
| Upgrade Postgres | @QingHao | @Bernard | 3 | Done |
"""


def test_the_review_reads_bold_headers_plural_reviewers_and_sub_headings(client, sprints):
    db.seed_people(["QingHao", "Bernard"])
    write_sprint(sprints, "02.md", SUB_HEADED_SPRINT)
    review = client.get("/api/review?year=2026").json()
    # The `### Carry-over` sits inside the platform section, so it is platform.
    assert review["work"]["platform"]["sp"] == 3.0
    assert review["work"]["product"]["sp"] == 0
    assert review["work"]["reviews"]["count"] == 1
    statuses = client.get("/api/sprints/statuses").json()
    assert [one["value"] for one in statuses] == ["Done"]


def test_items_that_followed_a_reasoned_edit_are_one_slip_not_three(client, sprints):
    project, design, build, milestone = shift_setup(client)
    assert client.put(f"/api/phases/{design['id']}", json={
        "duration_weeks": 3, "reason": "Scope grew"}).status_code == 200
    url = f"/api/projects/{project['id']}/shift"
    items = [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"},
             {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-21"}]
    # Following an edit that gave its reason, the banner is not asked again...
    assert client.post(url, json={"days": 7, "items": items,
                                  "follows": design["id"]}).status_code == 200
    # ...and the followers say which edit they followed, on their hover tip.
    tip = client.get(f"/api/versions/phase/{build['id']}",
                     params={"field": "start_date"}).json()["rows"][0]
    assert tip["reason"] == "↳ Moved with “Design”"

    slips = client.get("/api/review?year=2026").json()["slips"]
    assert [(one["item"], one["reason"]) for one in slips] == [("Design", "Scope grew")]

    # Undo puts the followers back: a move and its undo are no slip at all.
    undo = [{"kind": "phase", "id": build["id"], "expect": "2026-12-07"},
            {"kind": "milestone", "id": milestone["id"], "expect": "2026-12-28"}]
    assert client.post(url, json={"days": -7, "items": undo,
                                  "reason": "Undid the move"}).status_code == 200
    slips = client.get("/api/review?year=2026").json()["slips"]
    assert [(one["item"], one["reason"]) for one in slips] == [("Design", "Scope grew")]


def test_follows_without_a_reasoned_edit_still_needs_a_reason(client):
    project, design, build, _ = shift_setup(client)
    response = client.post(f"/api/projects/{project['id']}/shift", json={
        "days": 7, "follows": design["id"],
        "items": [{"kind": "phase", "id": build["id"], "expect": "2026-11-30"}]})
    assert response.status_code == 422
    assert response.json()["detail"]["needs_reason"] is True


def test_a_typed_follow_mark_is_taken_off(client):
    project, design, _, _ = shift_setup(client)
    assert client.put(f"/api/phases/{design['id']}", json={
        "start_date": "2026-11-23", "reason": "\u21b3 Moved with \u201cNothing\u201d"}
    ).status_code == 200
    tip = client.get(f"/api/versions/phase/{design['id']}",
                     params={"field": "start_date"}).json()["rows"][0]
    assert tip["reason"] == "Moved with \u201cNothing\u201d"


def test_a_typed_follow_mark_cannot_hide_a_slip(client, sprints):
    project, design, _, _ = shift_setup(client)
    assert client.put(f"/api/phases/{design['id']}", json={
        "start_date": "2026-11-23", "reason": "↳ Moved with “Nothing”"}
    ).status_code == 200
    slips = client.get("/api/review?year=2026").json()["slips"]
    assert [one["reason"] for one in slips] == ["Moved with “Nothing”"]


def test_a_phase_or_checkpoint_created_closed_records_today(client):
    project = make_project(client)
    phase = client.post(f"/api/projects/{project['id']}/phases", json={
        "name": "Spike", "start_date": "2026-01-05", "status": "done"}).json()
    assert phase["delivered_on"] == date.today().isoformat()
    milestone = client.post(f"/api/projects/{project['id']}/milestones", json={
        "name": "Kick-off", "target_date": "2026-01-05", "achieved": True}).json()
    assert milestone["achieved_on"] == date.today().isoformat()


def test_ticking_today_needs_no_reason_but_back_dating_does(client):
    project = make_project(client)
    first = client.post(f"/api/projects/{project['id']}/milestones",
                        json={"name": "Beta", "target_date": "2026-03-02"}).json()
    assert client.put(f"/api/milestones/{first['id']}", json={
        "achieved": True, "achieved_on": date.today().isoformat()}).status_code == 200
    second = client.post(f"/api/projects/{project['id']}/milestones",
                         json={"name": "GA", "target_date": "2026-03-02"}).json()
    refused = client.put(f"/api/milestones/{second['id']}",
                         json={"achieved": True, "achieved_on": "2026-03-02"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["fields"] == ["achieved_on"]


# --- a project is finished by a person (PROMPT.md amendment 18) --------------


def ready_project(client, name="Payments"):
    """A dated project with its one checkpoint reached: reads `ready`."""
    project = make_project(client, name, start="2026-01-05")
    make_phase(client, project["id"], "Build", "2026-01-05", 4, 40)
    launch = client.post(f"/api/projects/{project['id']}/milestones",
                         json={"name": "Launch"}).json()
    client.put(f"/api/milestones/{launch['id']}", json={"achieved": True})
    return project


def end_refusal(response):
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "needs_end_note"
    assert detail["message"]
    return detail


def test_marking_a_ready_project_finished_stores_what_was_delivered(client):
    project = ready_project(client)
    assert stages_of(client)[0]["Payments"] == "ready"

    response = client.put(f"/api/projects/{project['id']}", json={
        "stage": "done", "end_kind": "finished",
        "end_note": "  Card payments live in all three markets.  "})
    assert response.status_code == 200
    stored = response.json()
    assert (stored["stage"], stored["end_kind"], stored["end_note"], stored["end_cause"]) == (
        "done", "finished", "Card payments live in all three markets.", "")
    assert stages_of(client)[0]["Payments"] == "done"

    # On every project payload.
    listed = client.get("/api/projects").json()[0]
    assert listed["end_kind"] == "finished"
    assert plan_of(client, project["id"])["project"]["end_note"].startswith("Card")
    portfolio = client.get("/api/portfolio").json()
    assert portfolio["projects"][0]["end_kind"] == "finished"

    # Logged like any other field.
    rows = client.get(f"/api/versions/project/{project['id']}").json()["rows"]
    assert {"stage", "end_kind", "end_note"} <= {row["field"] for row in rows}


def test_closing_without_finishing_needs_a_cause_and_a_sentence(client):
    project = make_project(client)
    response = client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    assert response.status_code == 200
    stored = response.json()
    assert (stored["stage"], stored["end_kind"], stored["end_cause"]) == (
        "done", "closed", "Priority changed")
    assert stored["end_note"] == "Dropped for the platform work."


def test_ending_a_project_records_the_day_and_reopening_clears_it(client):
    project = make_project(client)
    url = f"/api/projects/{project['id']}"
    stored = client.put(url, json=CLOSE_WITHOUT_FINISHING).json()
    assert stored["end_on"] == date.today().isoformat()
    assert client.get("/api/projects").json()[0]["end_on"] == stored["end_on"]
    # A day sent by the page is not a write it can make.
    assert client.put(url, json={"end_on": "2020-01-01"}).json()["end_on"] == stored["end_on"]
    assert client.put(url, json={"stage": "active"}).json()["end_on"] == ""


def test_a_project_ended_without_its_words_is_refused_and_nothing_is_saved(client):
    project = ready_project(client)
    url = f"/api/projects/{project['id']}"
    end_refusal(client.put(url, json={"stage": "done"}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "finished"}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "finished",
                                      "end_note": "   "}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "finished",
                                      "end_note": "x" * 201}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "closed",
                                      "end_note": "Dropped"}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "closed",
                                      "end_cause": "Other"}))
    end_refusal(client.put(url, json={"stage": "done", "end_kind": "closed",
                                      "end_cause": "Other", "end_note": "y" * 201}))
    assert client.get(url).json()["project"]["stage"] == "active"
    # Exactly 200 is accepted.
    assert client.put(url, json={"stage": "done", "end_kind": "finished",
                                 "end_note": "z" * 200}).status_code == 200


def test_leaving_done_clears_how_it_ended(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    reopened = client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    assert reopened.status_code == 200
    stored = reopened.json()
    assert (stored["stage"], stored["end_kind"], stored["end_note"], stored["end_cause"]) == (
        "planned", "", "", "")


def test_the_causes_offered_are_the_baseline_and_any_the_team_used(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json={
        **CLOSE_WITHOUT_FINISHING, "end_cause": "Vendor folded"})
    causes = client.get("/api/causes").json()["causes"]
    assert causes[:6] == list(db.CAUSES)
    assert causes[6:] == ["Vendor folded"]


def test_how_a_project_ended_travels_in_the_export(client):
    project = make_project(client)
    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    exported = client.get("/api/export").json()
    assert exported["version"] == 18
    row = exported["projects"][0]
    assert (row["end_kind"], row["end_cause"]) == ("closed", "Priority changed")
    # The migration marker is this file's history, not the dataset.
    assert not any(key.startswith("migrated_") for key in exported["settings"])

    assert client.post("/api/import", json=exported).status_code == 200
    again = client.get(f"/api/projects/{project['id']}").json()["project"]
    assert (again["stage"], again["end_kind"], again["end_note"]) == (
        "done", "closed", "Dropped for the platform work.")


def test_a_current_export_keeps_a_ready_project_ready(client):
    ready_project(client)
    exported = client.get("/api/export").json()
    client.post("/api/import", json=exported)
    assert stages_of(client)[0]["Payments"] == "ready"


def test_an_old_export_restores_complete_projects_as_done(client):
    """A pre-16 file was made when every checkpoint reached read `done`, so it
    arrives as stored `done` with no words -- as it was shown when made."""
    ready_project(client, "Shipped")
    open_one = make_project(client, "Open", start="2026-01-05")
    client.post(f"/api/projects/{open_one['id']}/milestones", json={"name": "Beta"})
    idea = client.post("/api/projects", json={"name": "Someday", "stage": "idea"}).json()
    client.post(f"/api/projects/{idea['id']}/milestones", json={"name": "Maybe"})
    maybe = client.get(f"/api/projects/{idea['id']}/milestones").json()[0]
    client.put(f"/api/milestones/{maybe['id']}", json={"achieved": True})
    exported = client.get("/api/export").json()
    exported["version"] = 15
    for row in exported["projects"]:
        for field in ("end_kind", "end_note", "end_cause"):
            row.pop(field)
    # Importing must not write the marker either way.
    exported["settings"]["migrated_ready_stage"] = 0

    assert client.post("/api/import", json=exported).status_code == 200
    listed = {row["name"]: row for row in client.get("/api/projects").json()}
    assert (listed["Shipped"]["stage"], listed["Shipped"]["end_kind"]) == ("done", "")
    assert listed["Shipped"]["derived_stage"] == "done"
    assert listed["Open"]["stage"] == "active"
    assert listed["Someday"]["stage"] == "idea"
    assert db.get_settings()["migrated_ready_stage"] == 1


def test_the_ready_stage_migration_runs_once_on_a_scratch_file(tmp_path):
    """Proved on a scratch file, as a destructive step must be: a file from
    before amendment 18 has its complete projects stored `done`, once."""
    path = tmp_path / "old.db"
    try:
        db.set_db_path(str(path))
        db.init_db()
        done_one = db.create_project(name="Shipped", start_date="2026-01-05")
        reached = db.create_milestone(done_one["id"], "Launch")
        db.update_milestone(reached["id"], {"achieved": True})
        unreached = db.create_project(name="Open", start_date="2026-01-05")
        db.create_milestone(unreached["id"], "Beta")
        empty = db.create_project(name="No checkpoints", start_date="2026-01-05")
        idea = db.create_project(name="Idea", start_date="", stage="idea")
        db.create_milestone(idea["id"], "Someday")
        with db.connect() as connection:
            connection.execute("UPDATE milestone SET achieved = 1 WHERE project_id = ?",
                               (idea["id"],))
            # As a file from before the amendment: never migrated.
            connection.execute("UPDATE settings SET migrated_ready_stage = 0")
            before_versions = connection.execute(
                "SELECT COUNT(*) FROM item_version").fetchone()[0]
            before_updated = connection.execute(
                "SELECT updated_at FROM project WHERE id = ?", (done_one["id"],)).fetchone()[0]

        db.init_db()
        stages = {row["name"]: (row["stage"], row["end_kind"]) for row in db.list_projects()}
        assert stages == {"Shipped": ("done", ""), "Open": ("active", ""),
                          "No checkpoints": ("active", ""), "Idea": ("idea", "")}
        assert db.get_settings()["migrated_ready_stage"] == 1
        with db.connect() as connection:
            # Not a person's edit: no history row, no touched timestamp.
            assert connection.execute(
                "SELECT COUNT(*) FROM item_version").fetchone()[0] == before_versions
            assert connection.execute(
                "SELECT updated_at FROM project WHERE id = ?",
                (done_one["id"],)).fetchone()[0] == before_updated

        # Once: reopen it, restart, and it stays reopened -- `ready`, not `done`.
        db.update_project(done_one["id"], {"stage": "active"})
        db.init_db()
        assert db.get_project(done_one["id"])["stage"] == "active"
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_a_fresh_file_marks_itself_migrated_without_changing_anything(tmp_path):
    try:
        db.set_db_path(str(tmp_path / "fresh.db"))
        db.init_db()
        assert db.get_settings()["migrated_ready_stage"] == 1
        assert db.list_projects() == []
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_review_never_counts_a_closed_project_as_delivered(client, sprints):
    project, _ = review_plan(client, sprints)
    gate = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Go-live", "target_date": "2026-03-27"}).json()
    client.put(f"/api/milestones/{gate['id']}",
               json={"achieved": True, "achieved_on": "2026-03-27"})
    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)

    review = client.get("/api/review?year=2026").json()
    assert review["delivered"]["count"] == 0
    assert review["closed"] == [{
        "id": project["id"], "name": "Payments v2", "owner": "@QingHao",
        "end_cause": "Priority changed", "end_note": "Dropped for the platform work."}]
    mine = client.get("/api/review?year=2026&subject=QingHao").json()
    assert mine["owned"]["delivered"] == 0
    assert [one["id"] for one in mine["closed"]] == [project["id"]]


def test_the_team_review_says_how_the_plan_held_and_a_person_s_does_not(client, sprints):
    project, phase = review_plan(client, sprints)
    client.put(f"/api/phases/{phase['id']}", json={
        "duration_weeks": 5, "reason": "More screens than thought", "cause": "Scope grew"})
    client.put(f"/api/phases/{phase['id']}", json={
        "status": "done", "delivered_on": "2026-04-06", "reason": "Finished on the 6th",
        "cause": "Other"})

    accuracy = client.get("/api/review?year=2026").json()["accuracy"]
    first = accuracy["quarters"][0]
    # Promised Friday 27 March: late by ten days, in the quarter it was due.
    assert (first["due"], first["kept"], first["late"], first["median_late_days"]) == (1, 0, 1, 10)
    assert first["causes"] == [{"cause": "Scope grew", "count": 1}]
    assert "accuracy" not in client.get("/api/review?year=2026&subject=QingHao").json()

    # A project closed without finishing never counts (amendment 18).
    client.put(f"/api/projects/{project['id']}", json=CLOSE_WITHOUT_FINISHING)
    assert client.get("/api/review?year=2026").json()["accuracy"]["due"] == 0


def test_the_calm_front_end_is_gated_like_the_shell(client, realm):
    sign_in(client, realm, arm=True)
    client.cookies.clear()
    for path in ("/", "/classic", "/calm"):
        page = client.get(path, follow_redirects=False)
        assert page.status_code == 303, path
        assert page.headers["location"].startswith("/auth/signin")


def test_the_front_page_is_the_new_view_and_classic_has_its_own_address(client):
    assert "/static/calm/calm.js" in client.get("/").text
    assert "/static/app.js" in client.get("/classic").text
    moved = client.get("/calm", follow_redirects=False)
    assert (moved.status_code, moved.headers["location"]) == (307, "/")


def test_a_project_cannot_be_made_already_done(client):
    refused = client.post("/api/projects", json={"name": "Born done", "stage": "done"})
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "needs_end_note"
    assert client.get("/api/projects").json() == []


# --- the cause of a moved date (PROMPT.md amendment 17) --------------------------


def test_a_moved_date_keeps_its_cause_on_every_row_the_reason_lands_on(client):
    project = make_project(client, "Search", "2027-01-04")
    client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    phase = make_phase(client, project["id"], "Index", "2027-01-04", 2, 5)
    gate = client.post(f"/api/projects/{project['id']}/milestones",
                       json={"name": "Beta", "target_date": "2027-02-01"}).json()
    why = {"reason": "The vendor slipped.", "cause": " waiting on  another team "}
    assert client.put(f"/api/phases/{phase['id']}", json={"start_date": "2027-01-11", **why}).status_code == 200
    assert client.put(f"/api/milestones/{gate['id']}", json={"target_date": "2027-02-08", **why}).status_code == 200
    assert client.post(f"/api/projects/{project['id']}/shift", json={
        "days": 7, "items": [{"kind": "milestone", "id": gate["id"], "expect": "2027-02-08"}], **why}).status_code == 200

    def newest(entity, row_id, field):
        return next(row for row in client.get(f"/api/versions/{entity}/{row_id}").json()["rows"]
                    if row["field"] == field)
    # Spelled as the list spells it, so one cause is one word.
    assert newest("phase", phase["id"], "start_date")["cause"] == "Waiting on another team"
    assert newest("milestone", gate["id"], "target_date")["new_value"] == "2027-02-15"
    assert newest("milestone", gate["id"], "target_date")["cause"] == "Waiting on another team"
    tip = client.get(f"/api/blame/phase?ids={phase['id']}").json()["blame"][str(phase["id"])]["start_date"]
    assert tip["cause"] == "Waiting on another team"


def test_a_missing_cause_is_not_refused_and_a_new_one_is_offered_after(client):
    project = make_project(client, "Search", "2027-01-04")
    client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    phase = make_phase(client, project["id"], "Index", "2027-01-04", 2, 5)
    move = lambda day, **more: client.put(f"/api/phases/{phase['id']}", json={
        "start_date": day, "reason": "Agreed.", **more}).status_code
    assert move("2027-01-11") == 200
    assert client.get(f"/api/versions/phase/{phase['id']}").json()["rows"][0]["cause"] == ""
    assert move("2027-01-18", cause="Holiday freeze") == 200
    assert client.get("/api/causes").json()["causes"][-1] == "Holiday freeze"
    assert move("2027-01-25", cause="x" * 61) == 422
    # Amendment 8's bound: the log never travels, and its cause with it.
    assert "Holiday freeze" not in client.get("/api/export").text


# --- the Sprint page (PROMPT.md amendment 19) ----------------------------------

TEMPLATE_BLANK_ROW = ("|           |     |          |     | HIGH / MEDIUM / LOW "
                      "| Not Started |                      |        |")


def sprint_page_plan(client):
    """A committed project with a phase due inside the sprint below, two deliverables."""
    today = date.today()
    project = make_project(client, "Search", (today - timedelta(days=30)).isoformat())
    client.put(f"/api/projects/{project['id']}", json={"stage": "planned"})
    phase = make_phase(client, project["id"], "Index", (today - timedelta(days=14)).isoformat(), 3, 5)
    backfill = client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Backfill"}).json()
    reindex = client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Reindex"}).json()
    return project, phase, backfill, reindex


def write_rows(client, number, rows, goal=None):
    found = client.get(f"/api/sprints/{number}").json()
    text = found["text"]
    # Without its line ending: a Windows checkout has the template as CRLF.
    for row in rows:
        assert TEMPLATE_BLANK_ROW in text
        text = text.replace(TEMPLATE_BLANK_ROW, row, 1)
    if goal:
        text = text.replace("**Sprint Goal:**", f"**Sprint Goal:** {goal}", 1)
    text = text.replace("| @QingHao  |                |", "| @sam      | 6              |")
    response = client.put(f"/api/sprints/{number}", json={"text": text, "mtime": found["mtime"]})
    assert response.status_code == 200, response.text


def test_the_sprint_page_reads_links_risk_goal_and_capacity_from_one_file(client, sprints):
    _, _, backfill, reindex = sprint_page_plan(client)
    sprint = start_sprint(client, (date.today() - timedelta(days=2)).isoformat())
    write_rows(client, sprint["number"], [
        f"| Backfill [#D-{backfill['id']}] | @sam | | 3 | HIGH | Development | | |",
        "| Flaky test | @sam | | 2 | LOW | Done | | |",
    ], goal="Search beta in ten teams")
    page = client.get(f"/api/sprints/{sprint['number']}/page").json()
    assert page["mode"] == "during" and page["goal"] == "Search beta in ten teams"
    assert page["split"]["linked_sp"] == 3 and page["split"]["extra_sp"] == 2
    assert [(row["task"], row["linked"]) for row in page["rows"]] == [("Backfill", True), ("Flaky test", False)]
    group = page["groups"]["groups"][0]
    assert group["id"] == backfill["id"] and group["at_risk"]
    first = page["capacity"][0]
    assert (first["person"], first["available"], first["leave"], first["open"]) == ("@sam", "6", "", ["Backfill"])
    assert not any("sp" in key or "point" in key for key in first)   # nothing summed per person
    # The picker: open deliverables, the unplanned one says so.
    assert {(one["id"], one["planned"]) for one in page["choices"]} == {(backfill["id"], True), (reindex["id"], False)}
    assert [row["task"] for row in page["carry"]] == ["Backfill"]


def test_due_soon_names_the_unplanned_deliverable_of_a_phase_ending_in_the_sprint(client, sprints):
    _, phase, backfill, reindex = sprint_page_plan(client)
    sprint = start_sprint(client, (date.today() + timedelta(days=1)).isoformat())
    write_rows(client, sprint["number"], [f"| Backfill D-{backfill['id']} | @sam | | 3 | | | | |"])
    page = client.get(f"/api/sprints/{sprint['number']}/page").json()
    assert page["mode"] == "planning"
    found = page["due_soon"]["phases"]
    assert [one["id"] for one in found] == [phase["id"]]
    assert found[0]["unplanned"] == [{"id": reindex["id"], "name": "Reindex"}]


def test_the_sprint_page_answers_sections_projects_and_subtasks(client, sprints):
    project, _, backfill, _ = sprint_page_plan(client)
    sprint = start_sprint(client)
    write_rows(client, sprint["number"], [
        f"| Backfill [#D-{backfill['id']}]<br>  ☐ Dry run<br>  ☑ Index [#D-{backfill['id']}] | @sam | | 3 | | | | |"])
    page = client.get(f"/api/sprints/{sprint['number']}/page").json()
    assert [one["heading"].split(". ")[-1] for one in page["sections"]] == [
        "Product Work", "Enablement / Platform Work", "Unplanned / Interrupt Work"]
    assert [(one["id"], one["name"], one["rows"]) for one in page["sections"][0]["projects"]] == [
        (project["id"], "Search", [0])]
    row = page["rows"][0]
    # The task is its first line; carrying it still copies the whole cell.
    assert row["task"] == "Backfill" and "Dry run" in row["task_raw"]
    assert [(one["text"], one["done"], one["refs"]) for one in row["subtasks"]] == [
        ("Dry run", False, []), ("Index", True, [f"D-{backfill['id']}"])]
    made = client.post("/api/sprints", json={
        "start": "2026-08-17", "carry_from": sprint["number"],
        "carry": [{"block": row["block"], "row": row["row"], "task": row["task"]}]}).json()
    carried = client.get(f"/api/sprints/{made['number']}/page").json()["rows"][0]
    assert carried["task_raw"] == row["task_raw"]


def test_the_sprint_page_reads_the_total_row_the_file_marks_and_never_as_a_task(client, sprints):
    sprint = start_sprint(client)
    url = f"/api/sprints/{sprint['number']}"
    write_rows(client, sprint["number"], ["| One | | | 2.5 | | | | 4 |", "| Two | | | 3 | | | | |",
                                          "| Three | | | 3h | | | | |"])
    page = client.get(f"{url}/page").json()
    block = page["rows"][0]["block"]
    table = lambda: next(one for one in client.get(f"{url}/page").json()["tables"] if one["block"] == block)
    total = table()["total"]
    marked = lambda found: {one["name"]: (one["sum"], one["skipped"]) for one in found["columns"] if one["sum"] is not None}
    # SP is marked by the template; `Actual` holds a number and is not.
    assert total["on"] and marked(total) == {"SP": ("5.5", 1)}
    assert [row["task"] for row in page["rows"]] == ["One", "Two", "Three"]
    # `next` is where a row goes: above the Total, now that no blank row is left.
    assert table()["next"] == {"row": 3, "blank": False} and total["row"] == 3
    # Left plain by the editor's "Remove Total format", it sums nothing and is still no task.
    client.patch(f"{url}/cells", json={"at": block, "head": table()["head"],
                                       "cells": [{"r": 3, "c": 0, "expect": "**Total**", "text": "Total"}]})
    assert not table()["total"]["on"] and marked(table()["total"]) == {}
    page = client.get(f"{url}/page").json()
    assert len(page["rows"]) == 3 and page["split"]["sp"] == 8.5
    # With a PIC it is a task somebody named "Total": drawn, and its points counted.
    pic = table()["positions"]["pic"]
    client.patch(f"{url}/cells", json={"at": block, "head": table()["head"],
                                       "cells": [{"r": 3, "c": pic, "expect": "", "text": "@sam"}]})
    page = client.get(f"{url}/page").json()
    assert [row["task"] for row in page["rows"]][-1] == "Total" and table()["total"] is None
    # A table with no such row has none.
    assert page["tables"][-1]["total"] is None


def test_the_sprint_page_flags_a_pic_split_that_does_not_add_up(client, sprints):
    client.put("/api/sso", json={"allowlist": "sam, avery"})
    sprint = start_sprint(client)
    write_rows(client, sprint["number"], ["| One | @sam 60% @avery 30% | | 2 | | | | |", "| Two | @sam 60% @avery 40% | | 3 | | | | |",
                                          "| Three | @sam @avery | | 3 | | | | |"])
    rows = client.get(f"/api/sprints/{sprint['number']}/page").json()["rows"]
    assert [row["pic_problem"] for row in rows] == ["Shares add up to 90%, not 100%.", "", ""]


def test_the_sprint_page_writes_nothing(client, sprints):
    sprint_page_plan(client)
    sprint = start_sprint(client)
    path = sprints / sprint["name"]
    before = path.read_bytes()
    assert client.get(f"/api/sprints/{sprint['number']}/page").status_code == 200
    assert path.read_bytes() == before


def test_a_new_sprint_copies_the_ticked_unfinished_rows_and_leaves_the_old_file_alone(client, sprints):
    _, _, backfill, reindex = sprint_page_plan(client)
    old = start_sprint(client, "2026-08-03")
    write_rows(client, old["number"], [
        f"| Verify counts | @sam | | 3 | HIGH | Development | D-{backfill['id']} | |",
        f"| Reindex [#D-{reindex['id']}] | @avery | | 1 | LOW | Not Started | | |",
        "| Upgrade CI | @riley | | 4 | | Testing | | |",
    ])
    before = (sprints / old["name"]).read_bytes()
    page = client.get(f"/api/sprints/{old['number']}/page").json()
    picked = [{"block": row["block"], "row": row["row"], "task": row["task"]}
              for row in page["carry"] if row["linked"]]
    response = client.post("/api/sprints", json={"start": "2026-08-17", "carry_from": old["number"],
                                                 "carry": picked})
    assert response.status_code == 201, response.text
    assert response.json()["carried"] == 2
    assert (sprints / old["name"]).read_bytes() == before
    new = client.get(f"/api/sprints/{response.json()['number']}/page").json()
    assert [(row["task"], row["pic"], row["sp_raw"], row["priority"], row["status"], row["ref"])
            for row in new["rows"]] == [
        ("Verify counts", "@sam", "3", "HIGH", "Not Started", backfill["id"]),
        ("Reindex", "@avery", "1", "LOW", "Not Started", reindex["id"]),
    ]


def test_a_carried_row_keeps_the_section_it_was_written_in(client, sprints):
    old = start_sprint(client, "2026-08-03")
    write_rows(client, old["number"], ["| Backfill | @sam | | 3 | HIGH | Development | | |"])
    found = client.get(f"/api/sprints/{old['number']}").json()
    before, heading, platform = found["text"].partition("## 4.")
    platform = platform.replace(TEMPLATE_BLANK_ROW, "| CI runners | @riley | | 4 | LOW | Testing | | |", 1)
    platform = platform.replace("|  |  |  |  |  |  |", "| 4 Aug | Outage | support | @jo | 3h | |", 1)
    client.put(f"/api/sprints/{old['number']}", json={"text": before + heading + platform, "mtime": found["mtime"]})
    carry = client.get(f"/api/sprints/{old['number']}/page").json()["carry"]
    made = client.post("/api/sprints", json={"start": "2026-08-17", "carry_from": old["number"], "carry": [
        {"block": row["block"], "row": row["row"], "task": row["task"]} for row in carry]}).json()
    assert made["carried"] == 3
    page = client.get(f"/api/sprints/{made['number']}/page").json()
    assert [[page["rows"][at]["task"] for at in one["extra"]] for one in page["sections"]] == [
        ["Backfill"], ["CI runners"], ["Outage"]]
    assert next(row for row in page["rows"] if row["task"] == "CI runners")["sp_raw"] == "4"


def test_carrying_a_row_that_moved_refuses_and_creates_nothing(client, sprints):
    old = start_sprint(client, "2026-08-03")
    write_rows(client, old["number"], ["| Verify counts | @sam | | 3 | | Development | | |"])
    row = client.get(f"/api/sprints/{old['number']}/page").json()["carry"][0]
    response = client.post("/api/sprints", json={
        "start": "2026-08-17", "carry_from": old["number"],
        "carry": [{"block": row["block"], "row": row["row"], "task": "Something else"}]})
    assert response.status_code == 409
    assert sorted(path.name for path in sprints.iterdir() if path.suffix == ".md") == [old["name"]]


def test_a_new_sprint_without_carry_is_the_template_as_before(client, sprints):
    created = start_sprint(client)
    assert created["carried"] == 0
    # Bytes, not read_text: that would turn a CRLF checkout's endings into LF.
    assert (sprints / created["name"]).read_bytes().decode("utf-8").partition("\n")[2] == template_body()


# --- wins (PROMPT.md amendment 22) ------------------------------------------

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"pixels").decode()


def say(client, **fields):
    response = client.post("/api/wins", json={
        "summary": "Finance closes in a day now.", "said_by": "Mei, Finance", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def test_wins_keeps_what_was_said_who_said_it_and_the_evidence(client):
    project = make_project(client)
    made = say(client, project_id=project["id"], won_on="2026-12-01",
               link="https://chat.example.com/1", images=[{"name": "thread.png", "data": PNG}])
    assert (made["project_name"], made["said_by"]) == ("Payments", "Mei, Finance")
    image = client.get(f"/api/wins/images/{made['images'][0]['id']}")
    assert image.content == base64.b64decode(PNG)
    assert image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff"
    later = say(client, summary="The product is quicker.", won_on="2026-12-05")
    assert [one["id"] for one in client.get("/api/wins").json()] == [later["id"], made["id"]]
    assert later["project_id"] is None


def test_the_team_adds_a_win_of_its_own_with_nobody_named(client):
    made = client.post("/api/wins", json={"summary": "The month closes in five minutes."})
    assert made.status_code == 201
    assert (made.json()["said_by"], made.json()["project_id"]) == ("", None)
    assert made.json()["won_on"] == date.today().isoformat()


@pytest.mark.parametrize("fields, said", [
    ({"summary": "  "}, "what happened"), ({"said_by": "x" * 121}, "120"),
    ({"summary": "x" * 501}, "500"), ({"won_on": "soon"}, "day"),
    ({"link": "javascript:alert(1)"}, "http"),
    ({"images": [{"name": "page.png", "data": base64.b64encode(b"<svg onload=x>").decode()}]}, "page.png is not"),
    ({"images": [{"name": "a.png", "data": PNG}] * 4}, "3 images"),
    ({"images": [{"name": "big.png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 2 * 1024 * 1024).decode()}]}, "2 MB"),
])
def test_wins_refuses_what_is_missing_or_malformed_and_stores_nothing(client, fields, said):
    response = client.post("/api/wins", json={"summary": "Good.", "said_by": "Mei", **fields})
    assert response.status_code == 422
    assert said.lower() in response.json()["detail"].lower()
    assert client.get("/api/wins").json() == []


def test_editing_a_win_swaps_a_picture_and_refuses_a_stale_write(client):
    made = say(client, images=[{"name": "a.png", "data": PNG}], project_id=make_project(client)["id"])
    path = f"/api/wins/{made['id']}"
    saved = client.put(path, json={"summary": "Two days, not ten.", "project_id": None,
                                   "images": [{"name": "b.png", "data": PNG}],
                                   "drop_images": [made["images"][0]["id"]],
                                   "expect": {"summary": made["summary"]}}).json()
    assert saved["summary"] == "Two days, not ten." and saved["said_by"] == made["said_by"]
    assert saved["project_id"] is None and [one["name"] for one in saved["images"]] == ["b.png"]
    stale = client.put(path, json={"summary": "Mine.", "expect": {"summary": made["summary"]}})
    assert stale.status_code == 409 and stale.json()["detail"]["fields"] == ["summary"]
    assert client.delete(path).status_code == 204
    assert client.get(f"/api/wins/images/{saved['images'][0]['id']}").status_code == 404


def test_wins_and_its_pictures_survive_the_export_round_trip_and_a_deleted_project(client):
    project = make_project(client)
    made = say(client, project_id=project["id"], images=[{"name": "a.png", "data": PNG}])
    exported = client.get("/api/export").json()
    client.delete(f"/api/projects/{project['id']}")
    left = client.get("/api/wins").json()
    assert [(one["summary"], one["project_id"]) for one in left] == [(made["summary"], None)]
    client.post("/api/import", json=exported)
    assert client.get("/api/wins").json() == [made]
    assert client.get(f"/api/wins/images/{made['images'][0]['id']}").content == base64.b64decode(PNG)


def test_an_import_brings_in_no_script_link_and_no_file_that_is_not_a_picture(client):
    client.post("/api/import", json={"version": 17, "projects": [], "wins": [
        {"id": 1, "project_id": None, "summary": "Hi", "said_by": "A", "won_on": "2026-12-01", "link": "javascript:x"}],
        "win_images": [{"id": 1, "win_id": 1, "name": "x", "data": base64.b64encode(b"<html>").decode()}]})
    [entry] = client.get("/api/wins").json()
    assert (entry["link"], entry["images"]) == ("", [])


# --- live projects (amendment 24) ---------------------------------------------------


INTERRUPTS = """# Sprint {n} · {start} → {end}

## Unplanned

| Date | Task | Purpose | PIC | Actual Time | Remarks |
|---|---|---|---|---|---|
{rows}
"""


def interrupts(sprints, number, start, end, *rows):
    write_sprint(sprints, f"{number:02}.md",
                 INTERRUPTS.format(n=number, start=start, end=end, rows="\n".join(rows)))


def go_live(client, project_id, day="2026-10-01", **more):
    response = client.put(f"/api/projects/{project_id}", json={"live_on": day, **more})
    assert response.status_code == 200, response.text
    return response.json()


def test_going_live_changes_no_stage_date_or_warning(client):
    made = make_project(client)
    make_phase(client, made["id"], "Build", "2026-01-05", 2, 10)
    before = client.get(f"/api/projects/{made['id']}").json()
    late = client.get("/api/late").json()
    go_live(client, made["id"])
    after = client.get(f"/api/projects/{made['id']}").json()
    assert after["project"]["live_on"] == "2026-10-01"
    for key in ("phases", "milestones", "warnings", "dependencies"):
        assert after[key] == before[key]
    assert after["project"]["derived_stage"] == before["project"]["derived_stage"]
    assert client.get("/api/late").json() == late


def test_a_project_ended_long_ago_can_go_live_on_a_past_day_and_keeps_how_it_ended(client):
    made = make_project(client)
    client.put(f"/api/projects/{made['id']}", json=CLOSE_WITHOUT_FINISHING)
    saved = go_live(client, made["id"], "2024-02-01")
    assert (saved["live_on"], saved["stage"], saved["end_note"]) == (
        "2024-02-01", "done", CLOSE_WITHOUT_FINISHING["end_note"])


def test_a_project_can_start_live_with_no_plan(client):
    made = client.post("/api/projects", json={
        "name": "Old billing", "start_date": "", "live_on": "2020-01-01"}).json()
    listed = {one["id"]: one for one in client.get("/api/projects").json()}[made["id"]]
    assert listed["live_on"] == "2020-01-01"
    assert listed["has_plan"] is False
    planned = make_project(client)
    make_phase(client, planned["id"], "Build", "", 2, 10)
    listed = {one["id"]: one for one in client.get("/api/projects").json()}[planned["id"]]
    assert listed["has_plan"] is True


def test_a_live_day_that_is_not_a_date_is_refused(client):
    made = make_project(client)
    assert client.put(f"/api/projects/{made['id']}", json={"live_on": "soon"}).status_code == 422
    assert client.get(f"/api/projects/{made['id']}").json()["project"]["live_on"] == ""


def test_a_log_line_is_kept_changed_and_removed_and_says_who(client, monkeypatch):
    made = make_project(client)
    go_live(client, made["id"])
    monkeypatch.setattr(main, "signed_in_name", lambda request: "sam")
    note = client.post(f"/api/projects/{made['id']}/log",
                       json={"text": " Finance runs this\nat month end ", "noted_on": "2026-12-09"}).json()
    assert note["text"] == "Finance runs this at month end"
    today = client.post(f"/api/projects/{made['id']}/log", json={"text": "Later"}).json()
    assert today["noted_on"] == date.today().isoformat()
    log = client.get(f"/api/projects/{made['id']}").json()["live"]["log"]
    assert [one["text"] for one in log] == ["Later", "Finance runs this at month end"]

    changed = client.put(f"/api/log/{note['id']}", json={
        "text": "Finance runs this on the last day", "expect": {"text": note["text"]}})
    assert changed.status_code == 200
    clash = client.put(f"/api/log/{note['id']}", json={
        "text": "Mine", "expect": {"text": note["text"]}})
    assert clash.status_code == 409
    rows = client.get(f"/api/versions/live_note/{note['id']}").json()["rows"]
    assert [(row["field"], row["author"]) for row in rows] == [("text", "sam"), ("", "sam")]
    assert client.delete(f"/api/log/{note['id']}").status_code == 204
    assert client.get(f"/api/versions/live_note/{note['id']}").json()["rows"] == []
    assert client.delete(f"/api/log/{note['id']}").status_code == 404


@pytest.mark.parametrize("body", [
    {"text": "  "}, {"text": "x" * 301}, {"text": "ok", "noted_on": "yesterday"},
    {"text": "ok", "link": "javascript:alert(1)"},
])
def test_a_log_line_missing_or_malformed_is_refused(client, body):
    made = make_project(client)
    assert client.post(f"/api/projects/{made['id']}/log", json=body).status_code == 422
    assert client.get("/api/export").json()["live_notes"] == []


def test_a_log_line_carries_no_status_reply_or_assignee(client):
    made = make_project(client)
    note = client.post(f"/api/projects/{made['id']}/log", json={"text": "One"}).json()
    assert set(note) == {"id", "project_id", "noted_on", "text", "link"}


def test_what_came_up_is_read_from_every_sprint_naming_the_project(client, sprints):
    made, other = make_project(client, "Portal"), make_project(client, "Billing")
    go_live(client, made["id"])
    interrupts(sprints, 3, "2026-08-10", "2026-08-23",
               f"| 2026-08-12 | Login down [#P-{made['id']}] | Production issue | @sam | 2h | Rolled back |",
               f"| 2026-08-13 | Not ours [#P-{other['id']}] | Support | @sam | 9h | |",
               "| 2026-08-14 | Names nobody | Support | @sam | 9h | |")
    interrupts(sprints, 4, "2026-08-24", "2026-09-06",
               f"| 2026-08-25 | File name [#P-{made['id']}] | Change request | @riley | 45 min | |",
               f"| | No day or time [#P-{made['id']}] | Support | @riley | half a day | |")
    came = client.get(f"/api/projects/{made['id']}").json()["live"]["came_up"]
    assert [(one["task"], one["sprint"], one["day"]) for one in came["items"]] == [
        ("File name", 4, "2026-08-25"), ("No day or time", 4, ""), ("Login down", 3, "2026-08-12")]
    assert (came["count"], came["hours"], came["untimed"]) == (3, 2.75, 1)
    assert came["items"][2]["purpose"] == "Production issue"
    assert "people" not in came and "by_person" not in came


def test_a_row_naming_a_live_project_is_still_extra_and_shows_the_name(client, sprints):
    made = make_project(client, "Portal")
    interrupts(sprints, 3, "2026-08-10", "2026-08-23",
               f"| 2026-08-12 | Login down [#P-{made['id']}] | Production issue | @sam | 2h | |",
               "| 2026-08-13 | Gone [#P-999] | Support | @sam | 1h | |")
    page = client.get("/api/sprints/3/page").json()
    assert page["live_projects"] == []
    go_live(client, made["id"])
    page = client.get("/api/sprints/3/page").json()
    assert page["live_projects"] == [{"id": made["id"], "name": "Portal"}]
    first, gone = page["rows"]
    assert (first["task"], first["project_ref"], first["project_name"]) == ("Login down", made["id"], "Portal")
    assert first["linked"] is False and page["split"]["extra_rows"] == 2
    assert (gone["project_ref"], gone["project_name"]) == (999, "")
    client.put(f"/api/projects/{made['id']}", json={"retired_on": "2026-12-01"})
    page = client.get("/api/sprints/3/page").json()
    assert page["live_projects"] == []
    assert page["rows"][0]["project_name"] == "Portal"
    assert client.get(f"/api/projects/{made['id']}").json()["live"]["came_up"]["count"] == 1


def test_an_enhancement_and_its_project_name_each_other_and_block_nothing(client):
    portal, sso = make_project(client, "Portal"), make_project(client, "Single sign-on")
    go_live(client, portal["id"])
    assert client.put(f"/api/projects/{sso['id']}", json={"enhances": portal["id"]}).status_code == 200
    side = client.get(f"/api/projects/{sso['id']}").json()
    assert side["live"]["enhances"] == {"id": portal["id"], "name": "Portal", "live": True}
    assert side["dependencies"] == []
    assert [one["name"] for one in client.get(
        f"/api/projects/{portal['id']}").json()["live"]["enhanced_by"]] == ["Single sign-on"]
    assert client.put(f"/api/projects/{sso['id']}", json={"enhances": sso["id"]}).status_code == 422
    assert client.put(f"/api/projects/{sso['id']}", json={"enhances": 999}).status_code == 422
    client.delete(f"/api/projects/{portal['id']}")
    left = client.get(f"/api/projects/{sso['id']}").json()
    assert left["project"]["enhances"] is None and left["live"]["enhances"] is None


def test_live_travels_in_the_export_and_an_older_file_has_none(client):
    sso, portal = make_project(client, "Single sign-on"), make_project(client, "Portal")
    go_live(client, portal["id"], retired_on="2026-12-01")
    client.post(f"/api/projects/{portal['id']}/log",
                json={"text": "One", "noted_on": "2026-10-02", "link": "https://example.com/a"})
    client.put(f"/api/projects/{sso['id']}", json={"enhances": portal["id"]})
    out = client.get("/api/export").json()
    assert client.post("/api/import", json=out).status_code == 200
    back = client.get("/api/export").json()
    for key in ("projects", "live_notes"):
        assert back[key] == out[key]
    assert next(one for one in back["projects"] if one["id"] == sso["id"])["enhances"] == portal["id"]

    out["live_notes"][0]["link"] = "javascript:alert(1)"
    client.post("/api/import", json=out)
    assert client.get("/api/export").json()["live_notes"][0]["link"] == ""

    old = {**out, "version": 17}
    del old["live_notes"]
    old["projects"] = [{key: value for key, value in one.items()
                        if key not in ("live_on", "retired_on", "enhances")} for one in out["projects"]]
    assert client.post("/api/import", json=old).status_code == 200
    back = client.get("/api/export").json()
    assert back["live_notes"] == []
    assert all((one["live_on"], one["retired_on"], one["enhances"]) == ("", "", None)
               for one in back["projects"])


def test_deleting_a_project_takes_its_log_and_the_logs_history(client):
    made = make_project(client)
    note = client.post(f"/api/projects/{made['id']}/log", json={"text": "One"}).json()
    client.delete(f"/api/projects/{made['id']}")
    assert client.get("/api/export").json()["live_notes"] == []
    assert client.get(f"/api/versions/live_note/{note['id']}").json()["rows"] == []


def test_a_file_from_before_live_projects_gains_the_columns_and_keeps_its_rows(tmp_path):
    path = str(tmp_path / "old.db")
    db.set_db_path(path)
    try:
        db.init_db()
        made = db.create_project("Portal", "2026-01-05")
        with sqlite3.connect(path) as connection:
            for column in ("live_on", "retired_on", "enhances"):
                connection.execute(f"ALTER TABLE project DROP COLUMN {column}")
            connection.execute("DROP TABLE live_note")
        db.init_db()
        kept = db.get_project(made["id"])
        assert (kept["name"], kept["live_on"], kept["retired_on"], kept["enhances"]) == (
            "Portal", "", "", None)
        assert db.create_live_note(made["id"], "2026-10-01", "One")["text"] == "One"
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_a_carried_row_brings_its_reviewer_and_remarks_and_leaves_the_actual(client, sprints):
    old = start_sprint(client, "2026-08-03")
    write_rows(client, old["number"], [
        "| Backfill | @sam | @riley | 3 | HIGH | Blocked | Waiting for the<br>vendor's key | 5 |"])
    before = (sprints / old["name"]).read_bytes()
    row = client.get(f"/api/sprints/{old['number']}/page").json()["carry"][0]
    carry = {"start": "2026-08-17", "carry_from": old["number"], "carry": [
        {"block": row["block"], "row": row["row"], "task": row["task"]}]}
    number = client.post("/api/sprints", json=carry).json()["number"]
    new = client.get(f"/api/sprints/{number}/page").json()["rows"][0]
    assert (new["reviewer"], new["note"], new["status"], new["actual"]) == (
        "@riley", "Waiting for the<br>vendor's key", "Not Started", "")
    assert (sprints / old["name"]).read_bytes() == before

    # A template with no task table: the row makes one, and nothing is lost there either.
    text = main.carried_into("# Sprint 9\n", old["number"], [main.CarryIn(**carry["carry"][0])])[0]
    assert "| Backfill | @sam | @riley" in " ".join(text.split()) and "vendor's key" in text


# --- what the file asks (amendment 25) ----------------------------------------------


def test_the_sprint_page_offers_the_goals_labels_and_the_closing_ones_and_no_others(client, sprints):
    number = start_sprint(client)["number"]
    page = client.get(f"/api/sprints/{number}/page").json()
    assert [one["label"] for one in page["goal_labels"]["items"]] == ["Sprint Goal", "Why now", "Success Criteria"]
    closing, = page["closing"]
    assert closing["heading"] == "6. Sprint Summary"
    assert [one.get("label") or one.get("title") or "table" for one in closing["items"]] == [
        "Commitment", "Product SP Planned", "Enablement SP Planned", "Total Planned SP", "Outcome",
        "Product Work Completed", "Enablement Work Completed", "Unplanned Work", "Carry Over", "table"]


def test_an_answer_goes_into_the_file_at_its_label_and_is_guarded_and_logged(client, sprints, monkeypatch):
    monkeypatch.setattr(main, "signed_in_name", lambda request: "sam")
    made = start_sprint(client)
    url, path = f"/api/sprints/{made['number']}/label", sprints / made["name"]
    before = path.read_text(encoding="utf-8")
    goal = {"heading": "1. Sprint Goal", "label": "Sprint Goal"}
    assert client.patch(url, json={**goal, "text": "Ship the beta"}).status_code == 200
    assert path.read_text(encoding="utf-8") == before.replace("**Sprint Goal:**", "**Sprint Goal:** Ship the beta", 1)
    assert client.get(f"/api/sprints/{made['number']}/page").json()["goal"] == "Ship the beta"

    clash = client.patch(url, json={**goal, "text": "Mine", "expect": ""})
    assert clash.status_code == 409
    assert "Ship the beta" in path.read_text(encoding="utf-8")
    assert client.patch(url, json={"heading": "Gone", "label": "Sprint Goal", "text": "x"}).status_code == 409
    versions = client.get(f"/api/sprints/{made['number']}/history").json()["versions"]
    assert versions[0]["authors"] == ["sam"]
    assert client.patch(url, json={**goal, "text": "", "expect": "Ship the beta"}).status_code == 200
    assert path.read_text(encoding="utf-8") == before


def test_a_file_that_asks_for_no_goal_can_be_given_one_and_nothing_else(client, sprints):
    write_sprint(sprints, "03.md", "# Sprint 3 · 2026-08-10 → 2026-08-23\n\nWords.\n")
    assert client.get("/api/sprints/3/page").json()["goal_labels"] is None
    added = client.patch("/api/sprints/3/label", json={"label": "Sprint Goal", "text": "Ship", "add": True})
    assert added.status_code == 200
    page = client.get("/api/sprints/3/page").json()
    assert (page["goal"], page["window"]["start"]) == ("Ship", "2026-08-10")
    assert client.patch("/api/sprints/3/label", json={"label": "Other", "text": "x", "add": True}).status_code == 422


def test_the_capacity_table_says_where_each_cell_is(client, sprints):
    number = start_sprint(client)["number"]
    page = client.get(f"/api/sprints/{number}/page").json()
    first, table = page["capacity"][0], page["capacity_table"]
    assert first["block"] == table["block"]
    assert [table["head"][first[key]] for key in ("person_at", "available_at", "leave_at", "notes_at")] == [
        "Person", "Available Days", "Leave / Holiday", "Notes"]


# --- history in words (amendment 25) ------------------------------------------------


def saved_by(monkeypatch, who):
    monkeypatch.setattr(main, "SPRINT_COALESCE_SECONDS", 0)
    monkeypatch.setattr(main, "signed_in_name", lambda request: who)


def sprint_text(client, number):
    return client.get(f"/api/sprints/{number}").json()


def change_file(client, number, *swaps):
    found = sprint_text(client, number)
    text = found["text"]
    for old, new in swaps:
        assert old in text, old
        text = text.replace(old, new, 1)
    assert client.put(f"/api/sprints/{number}", json={"text": text, "mtime": found["mtime"]}).status_code == 200


def newest(client, number):
    one = client.get(f"/api/sprints/{number}/history", params={"words": True}).json()["versions"][0]
    return one, client.get(f"/api/sprints/{number}/history/{one['snapshot']}").json()


@pytest.fixture
def three_tasks(client, sprints, monkeypatch):
    saved_by(monkeypatch, "sam")
    number = start_sprint(client)["number"]
    write_rows(client, number, ["| Backfill | @sam | | 3 | HIGH | Development | | |",
                                "| Verify | @riley | | 2 | LOW | Not Started | | |",
                                "| Report | @avery | | 1 | LOW | Not Started | | |"])
    return number


def test_history_says_what_changed_in_words(client, three_tasks):
    change_file(client, three_tasks, ("| Development", "| Blocked"), ("| Report", "| Write the report"),
                ("**Sprint Goal:**", "**Sprint Goal:** Ship"), ("| Work | Reason | New Plan |\n|---|---|---|\n|  |  |  |", "| Work | Reason | New Plan |\n|---|---|---|\n| One | Late |  |"),
                ("Work that directly", "Work which directly"))
    version, read = newest(client, three_tasks)
    assert version["counts"] == {"added": 0, "removed": 0, "changed": 2, "other": 3}
    words = read["words"]
    assert [(one["kind"], one["name"], [(cell["column"], cell["was"], cell["now"]) for cell in one["cells"]])
            for one in words["rows"] if one["task"]] == [
        ("changed", "Backfill", [("Status", "Development", "Blocked")]),
        ("changed", "Write the report", [("Task", "Report", "Write the report")])]
    assert words["answers"] == [{"label": "Sprint Goal", "was": "", "now": "Ship"}]
    assert words["other"] is True


def put_task_back(client, number, name, change):
    return client.post(f"/api/sprints/{number}/history/{name}/row", json={
        "table": change["table"], "row": change["row"], "columns": change["back"]["columns"],
        "expect": change["back"]["now"]})


def test_one_task_is_put_back_and_everybody_elses_work_stays(client, three_tasks, monkeypatch):
    change_file(client, three_tasks, ("| 3 | HIGH", "| 8 | LOW"))
    version, _ = newest(client, three_tasks)
    # Later, somebody else moves the row, changes another cell of it, and works on another task.
    saved_by(monkeypatch, "riley")
    change_file(client, three_tasks, ("| Backfill", "| First | @jo | | 1 | LOW | Done | | |\n| Backfill"),
                ("| Development", "| Testing"), ("| Report", "| Report it"))
    read = client.get(f"/api/sprints/{three_tasks}/history/{version['snapshot']}").json()
    change, = read["words"]["rows"]
    assert change["back"]["can"]
    assert put_task_back(client, three_tasks, version["snapshot"], change).status_code == 200
    now = {row["task"]: (row["sp_raw"], row["priority"], row["status"])
           for row in client.get(f"/api/sprints/{three_tasks}/page").json()["rows"]}
    assert now == {"Backfill": ("3", "HIGH", "Testing"), "First": ("1", "LOW", "Done"),
                   "Verify": ("2", "LOW", "Not Started"), "Report it": ("1", "LOW", "Not Started")}
    latest = client.get(f"/api/sprints/{three_tasks}/history").json()["versions"][0]
    assert (latest["authors"], latest["summary"]) == (["riley"], "put back “Backfill”")
    # Said twice, the second changes nothing: the row no longer reads as it did.
    assert put_task_back(client, three_tasks, version["snapshot"], change).status_code == 409


def test_a_removed_task_goes_back_in_and_is_not_offered_once_it_is_there(client, three_tasks):
    found = sprint_text(client, three_tasks)
    line = next(one for one in found["text"].splitlines() if one.startswith("| Verify"))
    change_file(client, three_tasks, (line + "\n", ""))
    version, read = newest(client, three_tasks)
    change, = read["words"]["rows"]
    assert (change["kind"], change["name"], change["back"]) == ("removed", "Verify", {"can": True, "columns": [], "now": None})
    assert put_task_back(client, three_tasks, version["snapshot"], change).status_code == 200
    row = next(one for one in client.get(f"/api/sprints/{three_tasks}/page").json()["rows"] if one["task"] == "Verify")
    assert (row["pic"], row["sp_raw"], row["status"]) == ("@riley", "2", "Not Started")
    again = client.get(f"/api/sprints/{three_tasks}/history/{version['snapshot']}").json()["words"]["rows"][0]
    assert again["back"] == {"can": False, "why": "It is in the sprint now."}


def test_a_task_that_cannot_be_told_from_another_is_shown_and_not_offered(client, three_tasks):
    change_file(client, three_tasks, ("| Report", "| Verify"))
    change_file(client, three_tasks, ("| Verify | @riley | | 2", "| Verify | @riley | | 5"))
    version, read = newest(client, three_tasks)
    assert [one["back"]["can"] for one in read["words"]["rows"] if one["back"]] == [False]


def test_the_whole_file_is_not_put_back_over_a_change_nobody_saw(client, three_tasks):
    change_file(client, three_tasks, ("| Report", "| Report it"))
    version, read = newest(client, three_tasks)
    change_file(client, three_tasks, ("| Verify", "| Verify it"))
    body = {"name": version["snapshot"], "mtime": read["mtime"]}
    assert client.post(f"/api/sprints/{three_tasks}/restore", json=body).status_code == 409
    assert "Verify it" in sprint_text(client, three_tasks)["text"]
    body["mtime"] = sprint_text(client, three_tasks)["mtime"]
    assert client.post(f"/api/sprints/{three_tasks}/restore", json=body).status_code == 200
    assert "Verify it" not in sprint_text(client, three_tasks)["text"]


# --- what is on somebody's plate ----------------------------------------------------


def plate(client, handle="sam"):
    return [(one["sprint"], one["task"], one["state"])
            for one in client.get(f"/api/mine?handle={handle}").json()["rows"]]


@pytest.fixture
def sam(client, realm):
    client.put("/api/sso", json={"issuer": STUB_ISSUER, "client_id": "mastermind",
                                 "identity_claim": "preferred_username", "allowlist": "sam, riley",
                                 "mode": "allowlist"})


def test_a_carried_task_is_on_the_plate_once_and_a_dropped_one_stays(client, sam, sprints):
    table = "| Task | PIC | Reviewer | Status |\n|---|---|---|---|\n"
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-17\n\n" + table
                 + "| Backfill [#D-4] | @sam | @riley | Development |\n| Dropped | @sam | | Blocked |\n"
                 + "| Report | @sam | | Done |\n")
    write_sprint(sprints, "02.md", "# Sprint 2 · 2026-08-17 → 2026-08-31\n\n" + table
                 + "| Backfill [#D-4] | @sam | @riley | Not Started |\n| Report | @sam | | Not Started |\n")
    assert plate(client) == [(1, "Dropped", "blocked"), (1, "Report", "done"),
                             (2, "Backfill [#D-4]", "open"), (2, "Report", "open")]
    assert plate(client, "riley") == [(2, "Backfill [#D-4]", "open")]


def test_a_carried_task_is_known_again_though_its_bold_or_its_part_changed(client, sam, sprints):
    table = "| Task | PIC | Reviewer | Status |\n|---|---|---|---|\n"
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-17\n\n" + table
                 + "| **Client app** deploy | @riley | @sam | WAITING AFTER ACCOUNT GOT CREATED |\n")
    write_sprint(sprints, "02.md", "# Sprint 2 · 2026-08-17 → 2026-08-31\n\n" + table
                 + "| Client app  Deploy [#D-4] | @sam | @riley | Document required |\n")
    assert [one[0] for one in plate(client)] == [2]
    assert [one[0] for one in plate(client, "riley")] == [2]


def test_a_linked_task_handed_over_leaves_the_first_persons_plate_and_a_namesake_does_not(client, sam, sprints):
    table = "| Task | PIC | Reviewer | Status |\n|---|---|---|---|\n"
    write_sprint(sprints, "01.md", "# Sprint 1 · 2026-08-03 → 2026-08-17\n\n" + table
                 + "| Backfill [#D-4] | @sam | | Development |\n| Support | @sam | | Development |\n"
                 + "| Report [#D-5] | @sam | | Development |\n")
    write_sprint(sprints, "02.md", "# Sprint 2 · 2026-08-17 → 2026-08-31\n\n" + table
                 + "| Backfill [#D-4] | @riley | | Not Started |\n| Support | @riley | | Not Started |\n"
                 + "| Report again [#D-5] | @riley | | Not Started |\n")
    # The same name alone says nothing about somebody else's work, nor does the same deliverable alone.
    assert plate(client) == [(1, "Support", "open"), (1, "Report [#D-5]", "open")]


def test_unplanned_work_is_named_by_its_task_and_over_once_its_time_is_written(client, sam, sprints):
    interrupts(sprints, 3, "2026-08-10", "2026-08-23",
               "| 2026-08-12 | Login down | Production issue | @sam | 2h | |",
               "| 2026-08-13 | Vendor call | Support | @sam | | |")
    assert plate(client) == [(3, "Login down", "done"), (3, "Vendor call", "open")]


# --- the guide ----------------------------------------------------------------------


def test_the_guide_is_served_whole_with_every_link_and_picture_in_it(client):
    page = client.get("/guide")
    assert page.status_code == 200 and "<!-- guide -->" not in page.text
    anchors = re.findall(r'href="#([^"]+)"', page.text)
    pictures = re.findall(r'src="(guide/[^"]+)"', page.text)
    assert len(anchors) >= 10 and len(pictures) >= 10
    for anchor in anchors:
        assert f'id="{anchor}"' in page.text, anchor
    for picture in pictures:
        found = client.get("/" + picture)
        assert (found.status_code, found.headers["content-type"]) == (200, "image/png"), picture
    assert "TODO" not in page.text


def test_the_guide_hands_out_its_pictures_and_no_other_file(client):
    for name in ("..%2FREADME.md", "home.txt", "nothing.png"):
        assert client.get(f"/guide/{name}").status_code == 404, name
