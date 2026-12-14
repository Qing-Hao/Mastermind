"""T-089: comment "null" text, and the delay reason on hover and in the Gantt details.
Fake people only."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, msop_locks, msop_store
from app.main import app
from msop_browser import drive_app
from msop_helpers import PASSWORD, make_person, sign_in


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
    w["late"] = msop_store.create_project("Late with reason", w["ann"]["id"], day(-60),
                                          day(-5), at=date.today())
    w["bare"] = msop_store.create_project("Late no reason", w["ann"]["id"], day(-60),
                                          day(-4), at=date.today())
    with db.connect() as c:
        c.execute("UPDATE project SET delay_reason = ? WHERE id = ?",
                  ("Waiting on the vendor", w["late"]["id"]))
    return w


# --- the comments panel never shows the word null -------------------------------------

def test_a_member_sees_no_null_under_a_supervisors_comment_on_load_and_on_live_refresh(
        client, world, tmp_path):
    pid = world["late"]["id"]
    msop_store.add_comment(pid, world["kx"], "Please send the plan", at=date.today())
    out = drive_app(tmp_path, "ben", PASSWORD, """
      await sleep(2000);
      const texts = () => [...document.querySelectorAll('.msop-comment')].map((n) => n.textContent);
      const result = { load: texts() };
      await window.MSOP.live.screen.refresh({});
      await sleep(500);
      result.refreshed = texts();
      out = result;
    """, hash_=f"#/project/{pid}")
    assert len(out["load"]) == 1 and len(out["refreshed"]) == 1, out
    for shown in out["load"] + out["refreshed"]:
        assert "null" not in shown and "Please send the plan" in shown, out


# --- the route -------------------------------------------------------------------------

def test_the_gantt_lane_carries_the_delay_reason_to_signed_in_people_only(client, world):
    assert client.get("/api/msop/gantt").status_code == 401
    assert sign_in(client, "ben").status_code == 200
    lanes = {x["id"]: x for x in client.get("/api/msop/gantt").json()["lanes"]}
    assert lanes[world["late"]["id"]]["delay_reason"] == "Waiting on the vendor"
    assert lanes[world["bare"]["id"]]["delay_reason"] == ""


# --- in a browser (one run: tile hover, Gantt hover and Gantt details) ----------------

def test_in_a_browser_the_reason_shows_on_hover_and_in_the_gantt_details(client, world, tmp_path):
    late, bare = world["late"]["id"], world["bare"]["id"]
    out = drive_app(tmp_path, "ann", PASSWORD, f"""
      const all = (s) => [...document.querySelectorAll(s)];
      const card = () => (document.querySelector('.msop-card') || {{}}).textContent || '';
      const result = {{}};
      await sleep(2500);
      const tile = (name) => all('.msop-tile').find((t) => t.textContent.includes(name));
      tile('Late with reason').dispatchEvent(new MouseEvent('mouseenter'));
      result.tileHover = card();
      tile('Late no reason').focus();
      result.tileFocus = card();
      location.hash = '#/gantt';
      await sleep(2500);
      const lane = (name) => all('.msop-g-lane').find((l) => l.textContent.includes(name));
      lane('Late with reason').querySelector('.msop-g-name').dispatchEvent(new MouseEvent('mouseenter'));
      result.ganttName = card();
      lane('Late with reason').querySelector('.msop-g-seg').dispatchEvent(new MouseEvent('mouseenter'));
      result.ganttBar = card();
      lane('Late no reason').querySelector('.msop-g-seg').dispatchEvent(new MouseEvent('mouseenter'));
      result.ganttBare = card();
      result.closedDetails = all('.msop-g-details .msop-red').map((n) => n.textContent);
      lane('Late with reason').querySelector('.msop-g-arrow').click();
      await sleep(300);
      result.details = all('.msop-g-details .msop-red').map((n) => n.textContent);
      out = result;
    """, hash_="#/overview")
    assert "Delayed: Waiting on the vendor" in out["tileHover"], out
    assert "Delayed: no reason given yet" in out["tileFocus"], out
    assert "Delayed: Waiting on the vendor" in out["ganttName"], out
    assert "Delayed: Waiting on the vendor" in out["ganttBar"], out
    assert "Delayed: no reason given yet" in out["ganttBare"], out
    assert out["closedDetails"] == [], out
    assert any("Waiting on the vendor" in t for t in out["details"]), out
