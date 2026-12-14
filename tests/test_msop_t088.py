"""T-088: milestones under phases and the reason for delay (decision 026). Fake people only."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store, msop_locks, msop_routes
from app.main import app
from msop_helpers import make_person, sign_in, PASSWORD

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    msop_locks.LOCKS.clear()
    with TestClient(app) as test_client:
        yield test_client
    msop_locks.LOCKS.clear()
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    w = {"kx": make_person("kx", "Sup Visor", is_manager=True),
         "ann": make_person("ann", "Ann"), "ben": make_person("ben", "Ben Other")}
    w["project"] = msop_store.create_project(
        "Core ledger", w["ann"]["id"], day(-30), day(30), at=date.today())
    pid = w["project"]["id"]
    w["design"] = msop_store.create_phase(pid, "Design", day(-30), day(-10), at=date.today())
    w["build"] = msop_store.create_phase(pid, "Build", day(-9), day(20), at=date.today())
    return w


def versions(entity, entity_id):
    with db.connect() as c:
        return [(r["field"], r["old_value"], r["new_value"]) for r in c.execute(
            "SELECT field, old_value, new_value FROM item_version"
            " WHERE entity = ? AND entity_id = ? ORDER BY id", (entity, entity_id))]


def add(client, w, phase="design", name="Spec signed off", date_=None, **more):
    return client.post(f"/api/msop/projects/{w['project']['id']}/milestones",
                       json={"name": name, "target_date": date_ or day(-12),
                             "phase_id": w[phase]["id"], **more})


# --- the column ---------------------------------------------------------------

def test_the_migration_adds_nullable_phase_id_and_a_delay_reason_default(client):
    with db.connect() as c:
        cols = {r["name"]: r for r in c.execute("PRAGMA table_info(milestone)")}
        assert "phase_id" in cols and cols["phase_id"]["notnull"] == 0
        pcols = {r["name"]: r for r in c.execute("PRAGMA table_info(project)")}
        assert "delay_reason" in pcols and pcols["delay_reason"]["dflt_value"] == "''"


def test_an_old_milestone_has_no_phase_and_the_detail_says_so(client, world):
    p = world["project"]
    old = db.create_milestone(p["id"], "Old checkpoint", target_date=day(-5))
    assert old["phase_id"] is None
    detail = msop_store.project_detail(p["id"])
    assert [m["phase_id"] for m in detail["milestones"]] == [None]


# --- creating -----------------------------------------------------------------

def test_a_milestone_is_created_under_a_phase_of_the_project(client, world):
    assert sign_in(client, "ann").status_code == 200
    r = add(client, world)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["phase_id"] == world["design"]["id"] and body["name"] == "Spec signed off"
    assert body["target_date"] == day(-12)


def test_a_milestone_without_a_valid_phase_is_refused(client, world):
    assert sign_in(client, "ann").status_code == 200
    pid = world["project"]["id"]
    url = f"/api/msop/projects/{pid}/milestones"
    assert client.post(url, json={"name": "X", "target_date": day(1)}).status_code == 422
    assert client.post(url, json={"name": "X", "target_date": day(1), "phase_id": 99999}).status_code == 422
    other = msop_store.create_project("Other", world["ann"]["id"], day(-30), day(30), at=date.today())
    foreign = msop_store.create_phase(other["id"], "Elsewhere", day(-20), day(-1), at=date.today())
    assert client.post(url, json={"name": "X", "target_date": day(1),
                                  "phase_id": foreign["id"]}).status_code == 422
    assert client.post(url, json={"name": "  ", "target_date": day(1),
                                  "phase_id": world["design"]["id"]}).status_code == 422
    assert client.post(url, json={"name": "X", "target_date": "soon",
                                  "phase_id": world["design"]["id"]}).status_code == 422


def test_only_someone_who_can_edit_the_project_may_add(client, world):
    assert sign_in(client, "ben").status_code == 200
    assert add(client, world).status_code == 403


def test_the_detail_lists_milestones_with_their_phase_id(client, world):
    assert sign_in(client, "ann").status_code == 200
    add(client, world, "build", "Beta out", day(10))
    ms = client.get(f"/api/msop/projects/{world['project']['id']}").json()["milestones"]
    assert [(m["name"], m["phase_id"]) for m in ms] == [("Beta out", world["build"]["id"])]


# --- editing, moving, stale ---------------------------------------------------

def test_edit_and_move_a_milestone_with_history_naming_the_phase(client, world):
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    r = client.put(f"/api/msop/milestones/{m['id']}",
                   json={"name": "Spec approved", "phase_id": world["build"]["id"],
                         "base": {"name": "Spec signed off", "target_date": day(-12),
                                  "phase_id": str(world["design"]["id"])}})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Spec approved" and r.json()["phase_id"] == world["build"]["id"]
    log = versions("project", world["project"]["id"])
    mid = m["id"]
    assert (f"milestone:{mid}:added", "", "Spec signed off") in log
    assert (f"milestone:{mid}:phase", "", "Design") in log
    assert (f"milestone:{mid}:phase", "Design", "Build") in log
    assert (f"milestone:{mid}:name", "Spec signed off", "Spec approved") in log


def test_a_stale_milestone_edit_is_a_409(client, world):
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    path = f"/api/msop/milestones/{m['id']}"
    assert client.put(path, json={"name": "Renamed"}).status_code == 200
    stale = client.put(path, json={"name": "Mine", "base": {"name": "Spec signed off"}})
    assert stale.status_code == 409
    assert stale.json()["detail"].startswith("Someone else changed")
    assert client.put(path, json={"phase_id": world["build"]["id"],
                                  "base": {"phase_id": str(world["design"]["id"])}}).status_code == 200
    moved = client.put(path, json={"phase_id": world["design"]["id"],
                                   "base": {"phase_id": str(world["design"]["id"])}})
    assert moved.status_code == 409


def test_an_old_milestone_can_be_moved_into_a_phase_but_not_to_a_foreign_one(client, world):
    assert sign_in(client, "ann").status_code == 200
    p = world["project"]
    old = db.create_milestone(p["id"], "Old", target_date=day(-5))
    path = f"/api/msop/milestones/{old['id']}"
    other = msop_store.create_project("Other", world["ann"]["id"], day(-30), day(30), at=date.today())
    foreign = msop_store.create_phase(other["id"], "Elsewhere", day(-20), day(-1), at=date.today())
    assert client.put(path, json={"phase_id": foreign["id"]}).status_code == 422
    assert client.put(path, json={"phase_id": None}).status_code == 422
    ok = client.put(path, json={"phase_id": world["design"]["id"], "base": {"phase_id": ""}})
    assert ok.status_code == 200 and ok.json()["phase_id"] == world["design"]["id"]
    assert (f"milestone:{old['id']}:phase", "", "Design") in versions("project", p["id"])


def test_ticking_achieved_keeps_working_through_our_route(client, world):
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    r = client.put(f"/api/msop/milestones/{m['id']}", json={"achieved": True})
    assert r.status_code == 200 and r.json()["achieved"] == 1


def test_delete_a_milestone_keeps_a_history_note_with_the_phase(client, world):
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    assert client.delete(f"/api/msop/milestones/{m['id']}").status_code == 200
    assert db.get_milestone(m["id"]) is None
    log = versions("project", world["project"]["id"])
    assert (f"milestone:{m['id']}:deleted", "Spec signed off", "") in log
    assert (f"milestone:{m['id']}:phase", "Design", "") in log
    assert client.delete(f"/api/msop/milestones/{m['id']}").status_code == 404


def test_ben_cannot_edit_or_delete_anns_milestone(client, world):
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    assert sign_in(client, "ben").status_code == 200
    assert client.put(f"/api/msop/milestones/{m['id']}", json={"name": "Z"}).status_code == 403
    assert client.delete(f"/api/msop/milestones/{m['id']}").status_code == 403


# --- deleting a phase ---------------------------------------------------------

def test_deleting_a_phase_takes_its_milestones_and_leaves_the_others(client, world):
    assert sign_in(client, "ann").status_code == 200
    a = add(client, world, "design", "One").json()
    b = add(client, world, "design", "Two").json()
    keep = add(client, world, "build", "Three").json()
    loose = db.create_milestone(world["project"]["id"], "Loose", target_date=day(2))
    r = client.delete(f"/api/msop/phases/{world['design']['id']}")
    assert r.status_code == 200 and r.json()["milestones_removed"] == 2
    assert db.get_milestone(a["id"]) is None and db.get_milestone(b["id"]) is None
    assert db.get_milestone(keep["id"]) and db.get_milestone(loose["id"])
    assert (f"milestone:{a['id']}:deleted", "One", "") in versions("project", world["project"]["id"])


def test_phase_delete_needs_edit_rights_and_a_real_phase(client, world):
    assert sign_in(client, "ben").status_code == 200
    assert client.delete(f"/api/msop/phases/{world['design']['id']}").status_code == 403
    assert sign_in(client, "ann").status_code == 200
    assert client.delete("/api/msop/phases/99999").status_code == 404


# --- the lock table -----------------------------------------------------------

def test_every_milestone_write_route_is_under_the_timeline_lock():
    s = msop_locks.section_for
    assert s("POST", "/api/msop/projects/7/milestones") == ("project", 7, "timeline")
    assert s("PUT", "/api/msop/milestones/3") == ("milestone", 3, "timeline")
    assert s("DELETE", "/api/msop/milestones/3") == ("milestone", 3, "timeline")
    assert s("DELETE", "/api/msop/phases/3") == ("phase", 3, "timeline")
    # QH's routes, while they stay reachable
    assert s("POST", "/api/projects/7/milestones") == ("project", 7, "timeline")
    assert s("PUT", "/api/milestones/3") == ("milestone", 3, "timeline")
    assert s("DELETE", "/api/milestones/3") == ("milestone", 3, "timeline")
    assert s("DELETE", "/api/phases/3") == ("phase", 3, "timeline")
    assert s("GET", "/api/msop/projects/7") is None


def test_a_held_timeline_lock_refuses_milestone_writes_with_423(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    m = add(client, world).json()
    msop_locks.LOCKS.take(pid, "timeline", 999, world["ben"]["id"], "Ben Other")
    assert add(client, world).status_code == 423
    assert client.put(f"/api/msop/milestones/{m['id']}", json={"name": "Z"}).status_code == 423
    assert client.delete(f"/api/msop/milestones/{m['id']}").status_code == 423
    assert client.delete(f"/api/msop/phases/{world['design']['id']}").status_code == 423


def test_live_editing_names_the_project_for_the_new_routes(client, world):
    m = db.create_milestone(world["project"]["id"], "X")
    assert msop_routes.live_project_id("PUT", f"/api/msop/milestones/{m['id']}") == world["project"]["id"]
    assert msop_routes.live_project_id("POST", f"/api/msop/projects/{world['project']['id']}/milestones") \
        == world["project"]["id"]


# --- the reason for delay ---------------------------------------------------------

def test_the_delay_reason_saves_with_base_and_goes_in_the_history(client, world):
    assert sign_in(client, "ann").status_code == 200
    pid = world["project"]["id"]
    path = f"/api/msop/projects/{pid}"
    assert client.get(path).json()["delay_reason"] == ""
    r = client.put(path, json={"delay_reason": "  Waiting on the vendor  ", "base": {"delay_reason": ""}})
    assert r.status_code == 200, r.text
    assert client.get(path).json()["delay_reason"] == "Waiting on the vendor"
    assert ("delay_reason", "", "Waiting on the vendor") in versions("project", pid)
    stale = client.put(path, json={"delay_reason": "Other", "base": {"delay_reason": ""}})
    assert stale.status_code == 409


def test_the_delay_reason_is_capped_at_1000_characters(client, world):
    assert sign_in(client, "ann").status_code == 200
    path = f"/api/msop/projects/{world['project']['id']}"
    assert client.put(path, json={"delay_reason": "x" * 1000}).status_code == 200
    r = client.put(path, json={"delay_reason": "x" * 1001})
    assert r.status_code == 422 and "1000" in r.json()["detail"]


def test_the_delay_reason_takes_the_details_lock(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    msop_locks.LOCKS.take(pid, "details", 999, world["ben"]["id"], "Ben Other")
    assert client.put(f"/api/msop/projects/{pid}", json={"delay_reason": "x"}).status_code == 423


def test_the_delay_reason_is_kept_when_the_project_stops_being_delayed(client, world):
    assert sign_in(client, "ann").status_code == 200
    late = msop_store.create_project("Late", world["ann"]["id"], day(-60), day(-5), at=date.today())
    path = f"/api/msop/projects/{late['id']}"
    assert client.get(path).json()["status"] == "delayed"
    client.put(path, json={"delay_reason": "Vendor slipped"})
    done = client.post(f"{path}/actual-end", json={"actual_end": day(-1)})
    detail = client.get(path).json()
    assert detail["delay_reason"] == "Vendor slipped"      # kept; the page shows it only while Delayed
    assert detail["status"] != "delayed" or done.status_code != 200


def test_the_delay_reason_is_a_column_of_the_overview_csv(client, world):
    assert sign_in(client, "kx").status_code == 200
    late = msop_store.create_project("Late", world["ann"]["id"], day(-60), day(-5), at=date.today())
    msop_store.update_project(late["id"], {"delay_reason": "Vendor slipped"}, at=date.today())
    text = client.get("/api/msop/overview.csv?statuses=delayed").text
    header, *rows = text.strip().splitlines()
    assert header.endswith("Blockers,Reason for delay")
    assert any(r.endswith("Vendor slipped") for r in rows)


# --- the page (source checks; the click-through is in the browser test) ---------------

def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_the_plan_editor_has_a_per_phase_add_row_and_no_project_wide_one():
    src = _js("msop_project.js")
    assert "`/api/projects/${ctx.projectId}/milestones`" not in src
    assert "/api/msop/projects/${ctx.projectId}/milestones" in src
    assert "Not in a phase" in src
    assert "innerHTML" not in src


def test_the_overview_rows_carry_the_delay_reason_and_the_tile_shows_it_only_while_delayed(client, world):
    assert sign_in(client, "kx").status_code == 200
    late = msop_store.create_project("Late", world["ann"]["id"], day(-60), day(-5), at=date.today())
    msop_store.update_project(late["id"], {"delay_reason": "Vendor slipped"}, at=date.today())
    rows = [p for g in client.get("/api/msop/overview").json()["groups"] for p in g["projects"]]
    assert {p["name"]: p["delay_reason"] for p in rows}["Late"] == "Vendor slipped"
    tile = _js("msop_overview.js")
    assert 'p.status === "delayed" && p.delay_reason' in tile and "Delayed: ${p.delay_reason}" in tile


# --- in a browser (one run: the project page and the plan editor) ----------------------

from msop_browser import drive_app


def test_in_a_browser_the_delay_line_and_the_plan_editor_work(client, world, tmp_path):
    pid = world["project"]["id"]
    late = msop_store.create_project("Late one", world["ann"]["id"], day(-60), day(-5), at=date.today())
    db.create_milestone(pid, "Old checkpoint", target_date=day(-3))
    out = drive_app(tmp_path, "ann", PASSWORD, f"""
      const q = (s) => document.querySelector(s);
      const text = () => document.body.textContent;
      const all = (s) => [...document.querySelectorAll(s)];
      const btn = (t) => all('button').find((b) => b.textContent === t);
      await sleep(2500);
      // 1. Delayed with no reason: Ann can edit, so she sees the link
      location.hash = '#/project/{late["id"]}';
      await sleep(2500);
      const link = all('a.msop-delayed-reason')[0];
      const linkText = link ? link.textContent : null;
      link.click();
      await sleep(400);
      const focused = document.activeElement && document.activeElement.getAttribute('aria-label');
      // 2. plan editor on the on-time project
      location.hash = '#/project/{pid}';
      await sleep(2500);
      const notDelayed = all('.msop-delayed-reason').length;
      btn('Edit phases and milestones').click();
      await sleep(600);
      const plan = q('.msop-plan');
      const loose = plan.querySelector('.msop-plan-loose');
      const looseRows = loose ? loose.querySelectorAll('.msop-plan-milestone').length : 0;
      const looseOption = loose ? loose.querySelector('select').value : null;
      const phaseBlocks = plan.querySelectorAll('.msop-plan-phase').length;
      const addButtons = all('button').filter((b) => b.textContent === 'Add milestone').length;
      out = {{linkText, focused, notDelayed, looseRows, looseOption, phaseBlocks, addButtons,
              topAdd: !!document.querySelector('[aria-label="New milestone name"]')}};
    """, hash_=f"#/project/{late['id']}")
    assert out["linkText"] == "Delayed: add a reason", out
    assert out["focused"] == "Reason for delay", out
    assert out["notDelayed"] == 0, out
    assert out["looseRows"] == 1 and out["looseOption"] == "", out
    assert out["phaseBlocks"] == 2 and out["addButtons"] == 2, out
    assert out["topAdd"] is False, out


# --- QH's milestone writes and phase delete are hidden (decision 021 approach) ----------

@pytest.mark.parametrize("handle", ["kx", "ann", "ben"])
def test_qh_milestone_writes_and_phase_delete_answer_404_for_everyone(client, world, handle):
    pid = world["project"]["id"]
    m = db.create_milestone(pid, "Loose", target_date=day(1))
    assert sign_in(client, handle).status_code == 200
    calls = [("POST", f"/api/projects/{pid}/milestones", {"name": "Q", "target_date": day(1)}),
             ("PUT", f"/api/milestones/{m['id']}", {"name": "Renamed"}),
             ("DELETE", f"/api/milestones/{m['id']}", None),
             ("DELETE", f"/api/phases/{world['design']['id']}", None)]
    for method, path, body in calls:
        r = client.request(method, path, json=body) if body is not None else client.request(method, path)
        assert r.status_code == 404, (method, path, r.status_code)
    assert db.get_milestone(m["id"])["name"] == "Loose"
    assert db.get_phase(world["design"]["id"]) is not None
    assert [x["name"] for x in db.list_milestones(pid)] == ["Loose"]     # no phase-less milestone was made


def test_the_hiding_rule_covers_odd_ids_too():
    from app.main import msop_route_is_hidden as hidden
    for method, path in (("POST", "/api/projects/1.0/milestones"), ("PUT", "/api/milestones/01"),
                         ("DELETE", "/api/milestones/+1"), ("DELETE", "/api/phases/1 ")):
        assert hidden(method, path), (method, path)
    assert not hidden("DELETE", "/api/deliverables/1")


def test_no_phase_less_milestone_can_be_created_through_any_route(client, world):
    assert sign_in(client, "kx").status_code == 200
    pid = world["project"]["id"]
    client.post(f"/api/projects/{pid}/milestones", json={"name": "Q"})
    client.post(f"/api/msop/projects/{pid}/milestones", json={"name": "Q", "target_date": day(1)})
    client.post(f"/api/msop/projects/{pid}/milestones",
                json={"name": "Q", "target_date": day(1), "phase_id": None})
    assert db.list_milestones(pid) == []
