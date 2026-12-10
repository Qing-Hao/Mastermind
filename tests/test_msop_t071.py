"""T-071: the T-070 findings. Route tests, plus source pins for the screen code (node
cannot run here). Fake people only."""

from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def day(offset):
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    people = {"kx": make_person("kx", "KX Manager", is_manager=True),
              "ann": make_person("ann", "Ann")}
    sign_in(client, "ann")
    return people


# --- N1: the Gantt count says how many are hidden by the completed toggle -------------

def test_n1_gantt_reports_how_many_old_completed_projects_the_toggle_hides(client, world):
    fresh = msop_store.create_project("Fresh", world["ann"]["id"], day(-30), day(-3),
                                      at=date.today())
    old = msop_store.create_project("Old", world["ann"]["id"], day(-90), day(-60),
                                    at=date.today())
    msop_store.set_actual_end(fresh["id"], day(-2), "kx", date.today())
    msop_store.set_actual_end(old["id"], day(-50), "kx", date.today())
    window = {"from": day(-120), "to": day(30)}
    body = client.get("/api/msop/gantt", params=window).json()
    assert [lane["name"] for lane in body["lanes"]] == ["Fresh"]
    assert body["hidden_old_completed"] == 1
    shown = client.get("/api/msop/gantt", params={**window, "show_old_completed": True}).json()
    assert shown["hidden_old_completed"] == 0


# --- N5: impossible years are refused, years 2000 to 2100 are accepted ----------------

@pytest.mark.parametrize("params", [
    {"from": "0001-01-01"}, {"to": "9999-12-31"}, {"from": "1999-12-31", "to": "2001-01-01"},
    {"from": "2000-01-01", "to": "2101-01-01"}])
def test_n5_gantt_refuses_a_window_outside_2000_to_2100(client, world, params):
    assert client.get("/api/msop/gantt", params=params).status_code == 422


def test_n5_gantt_accepts_the_edges_of_2000_to_2100(client, world):
    for params in ({"from": "2000-01-01", "to": "2010-01-01"},
                   {"from": "2090-12-31", "to": "2100-12-31"}):
        assert client.get("/api/msop/gantt", params=params).status_code == 200


# --- source pins for the screens ------------------------------------------------------

def test_n1_both_new_screens_use_the_greyed_out_toggle():
    for name in ("msop_gantt.js", "msop_expectations.js"):
        assert "MSOP.oldToggle(" in js(name)
    assert "hidden_old_completed" in js("msop_gantt.js")
    assert "msop-disabled" in js("msop_overview.js")


def test_n2_the_gantt_marker_and_milestones_follow_the_spec():
    gantt = js("msop_gantt.js")
    assert "judged at the end of the project" in gantt
    assert "at the expected end`" not in gantt
    assert "STATE_WORD" in gantt
    assert '${!m.achieved && num(m.target_date) < num(today) ? " late" : ""}' in gantt
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert ".msop-g-ms.late" in css and "#d4282f" in css.split(".msop-g-ms.late")[1][:60]
    assert 'l.status === "delayed" ? "msop-red"' in gantt


def test_n4_the_gantt_stats_are_36px_like_the_overview():
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert "44px" not in css
    assert ".msop-stats-big" not in css


def test_n3_the_expectations_wording_follows_the_spec():
    ex = js("msop_expectations.js")
    assert "No expectations match these filters." in ex
    assert "No projects match these filters." not in ex
    assert '"person", "people"' not in ex


def test_i2_expectations_has_the_filters_and_foldable_people():
    ex = js("msop_expectations.js")
    for needle in ("Project", "Assessment", "Expand all", "Collapse all", "aria-expanded",
                   "states", "projects", "filterDropdown("):
        assert needle in ex


def test_n5_gantt_shows_a_refused_window_inline_and_clears_the_lanes():
    gantt = js("msop_gantt.js")
    assert "2000" in gantt and "2100" in gantt
    refused = gantt.split("function refuse(")[1].split("\n    }\n")[0]
    assert "clear(lanesBox)" in refused and "error.hidden = false" in refused


def test_n6_an_expectations_write_does_not_rebuild_the_other_rows():
    ex = js("msop_expectations.js")
    act = ex.split("async function act(")[1].split("\n    }\n")[0]
    assert "patchRow(await work())" in act   # the success path patches its own row
    assert "load()" not in act.split("catch")[0]


def test_t069_gap_a_deleted_project_on_expectations_shows_a_plain_message_and_refreshes():
    ex = js("msop_expectations.js")
    assert "was deleted" in ex
    assert "No such project" in ex
