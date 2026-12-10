"""T-069: the T-067 findings and the lead's calls on the T-068 questions. Fake people only."""

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_admin, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import msop_seed  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
TESTS = Path(__file__).resolve().parent
BIG = 10 ** 20


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def function_body(text, header):
    start = text.index(header)
    depth, index = 0, text.index(") {", start) + 2
    first = index
    while True:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[first:index + 1]
        index += 1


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
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    return {"project": project["id"], **people}


# --- N2: ids beyond SQLite's range answer 404, never 500 -----------------------------

@pytest.mark.parametrize("method,path", [
    ("get", f"/api/msop/projects/{BIG}"),
    ("put", f"/api/msop/projects/{BIG}"),
    ("put", f"/api/msop/projects/{BIG}/assignments"),
    ("put", f"/api/msop/projects/{BIG}/stakeholders"),
    ("post", f"/api/msop/projects/{BIG}/phases"),
    ("put", f"/api/msop/phases/{BIG}"),
    ("post", f"/api/msop/projects/{BIG}/expectations"),
    ("put", f"/api/msop/expectations/{BIG}"),
    ("delete", f"/api/msop/expectations/{BIG}"),
    ("post", f"/api/msop/projects/{BIG}/deadline"),
    ("put", f"/api/msop/projects/{BIG}/actual-end"),
    ("post", f"/api/msop/projects/{BIG}/cancel"),
    ("post", f"/api/msop/projects/{BIG}/reopen"),
    ("get", f"/api/msop/projects/{BIG}/comments"),
    ("post", f"/api/msop/projects/{BIG}/comments"),
    ("post", f"/api/msop/alerts/{BIG}/read"),
    ("get", f"/api/msop/stakeholders?project_id={BIG}"),
])
def test_n2_an_id_beyond_sqlite_range_is_404_on_every_route(client, world, method, path):
    sign_in(client, "kx")
    response = getattr(client, method)(path, **({} if method in ("get", "delete") else {"json": {}}))
    assert response.status_code == 404, (path, response.status_code)


def test_n2_a_normal_missing_id_is_still_404_and_a_real_one_still_works(client, world):
    assert client.get("/api/msop/projects/999").status_code == 404
    assert client.get(f"/api/msop/projects/{world['project']}").status_code == 200


# --- N4: the phase start check and the write share one transaction -------------------

def _trace(monkeypatch):
    log = []
    real = db.connect
    counter = iter(range(1, 1000))

    def traced():
        connection = real()
        number = next(counter)
        connection.set_trace_callback(lambda sql: log.append((number, sql)))
        return connection
    monkeypatch.setattr(db, "connect", traced)
    return log


def _one_connection_read_and_wrote(log, read, write):
    for number in {n for n, _ in log}:
        statements = [sql for n, sql in log if n == number]
        if any(read in s for s in statements) and any(write in s for s in statements):
            return any("BEGIN IMMEDIATE" in s for s in statements)
    return False


def test_n4_create_phase_reads_the_project_start_and_inserts_in_one_immediate_transaction(
        client, world, monkeypatch):
    log = _trace(monkeypatch)
    msop_store.create_phase(world["project"], "Build", "2026-10-06", "2026-10-16", date.today())
    assert _one_connection_read_and_wrote(log, "SELECT start_date FROM project",
                                          "INSERT INTO phase")


def test_n4_update_phase_reads_the_project_start_and_updates_in_one_immediate_transaction(
        client, world, monkeypatch):
    phase = msop_store.create_phase(world["project"], "Build", "2026-10-06", "2026-10-16", date.today())
    log = _trace(monkeypatch)
    msop_store.update_phase(phase["id"], "Build", "2026-10-07", "2026-10-16", date.today())
    assert _one_connection_read_and_wrote(log, "SELECT start_date FROM project",
                                          "UPDATE phase SET")


# --- N5: the pages that choose the scripts are revalidated too -----------------------

def test_n5_the_index_and_the_signin_page_are_revalidated(client, world):
    assert client.get("/msop/signin").headers["cache-control"] == "no-cache"
    sign_in(client, "ann")
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


# --- N6: the CLIs refuse a relative --db with the same message ------------------------

def test_n6_admin_cli_refuses_a_relative_db_argument(capsys):
    assert msop_admin.main(["--db", "data/live.db", "create", "--handle", "ann",
                            "--name", "Ann", "--password", "fakepass-ann12345"]) == 2
    err = capsys.readouterr().err
    assert "absolute" in err and "data/live.db" in err
    assert db._db_path == db.DEFAULT_DB_PATH


def test_n6_seed_cli_refuses_a_relative_db_argument(capsys):
    assert msop_seed.main(["--db", "data/live.db"]) == 2
    err = capsys.readouterr().err
    assert "absolute" in err and "data/live.db" in err
    assert db._db_path == db.DEFAULT_DB_PATH


def test_n6_an_absolute_db_argument_is_still_used(tmp_path, capsys):
    target = tmp_path / "named.db"
    assert msop_admin.main(["--db", str(target), "create", "--handle", "ann",
                            "--name", "Ann", "--password", "fakepass-ann12345"]) == 0
    assert str(target) in capsys.readouterr().out
    db.set_db_path(db.DEFAULT_DB_PATH)


# --- Q2: an open lane draws phases, so the gantt route carries them ------------------

def test_q2_a_gantt_lane_carries_its_phases_in_plan_order(client, world):
    first = msop_store.create_phase(world["project"], "Design", "2026-10-05", "2026-10-16", date.today())
    msop_store.create_phase(world["project"], "Build", "2026-10-19", "2026-11-13", date.today())
    lanes = client.get("/api/msop/gantt", params={
        "from": "2026-10-01", "to": "2026-12-31"}).json()["lanes"]
    phases = lanes[0]["phases"]
    assert [(p["name"], p["start_date"], p["end_date"]) for p in phases] == [
        ("Design", "2026-10-05", "2026-10-16"), ("Build", "2026-10-19", "2026-11-13")]
    assert phases[0]["id"] == first["id"]


def test_q2_a_project_with_no_phases_has_an_empty_list(client, world):
    lanes = client.get("/api/msop/gantt", params={
        "from": "2026-10-01", "to": "2026-12-31"}).json()["lanes"]
    assert lanes[0]["phases"] == []


# --- I1: pytest pins for what only the node scenarios cover --------------------------

def test_i1_dom_check_has_no_string_broken_across_lines():
    text = (TESTS / "dom_check.js").read_text(encoding="utf-8")
    assert 'join("\\n")' in text
    assert not re.search(r'join\("\r?\n', text)


def test_i1_api_treats_a_204_with_an_empty_body_as_null():
    body = function_body(js("msop_core.js"), "MSOP.api = async function api(")
    assert "if (response.status === 204) return null" in body
    assert "text ? JSON.parse(text) : null" in body


def test_i1_the_clear_button_is_built_before_the_dialog_and_passed_as_extra():
    body = function_body(js("msop_project.js"), "function openActualEndDialog()")
    assert body.index("const clearButton") < body.index("dialog({")
    assert "extra: clearButton" in body


def test_i1_append_flattens_nested_child_lists():
    body = function_body(js("msop_core.js"), "MSOP.append = function append(")
    assert "children.flat(Infinity)" in body


def test_i1_every_await_in_the_project_page_is_followed_by_a_stale_check():
    project = js("msop_project.js")
    mount = project[project.index("async function mount("):]
    first_read = mount[mount.index("[detail, comments] = await Promise.all"):]
    assert re.search(r"catch \(problem\) \{\s*if \(stale\(\)\) return;", first_read)
    assert re.search(r"\n    if \(stale\(\)\) return;\n    const isKx", first_read)
    assert re.search(r"function paint\(\) \{\s*if \(stale\(\)\) return;", mount)
    overview = js("msop_overview.js")
    assert re.search(r"await filterDropdowns\([^\n]*\n\s*\n?\s*if \([^\n]*ctx\.stale && ctx\.stale\(\)\)[^\n]*return",
                     overview)


# --- N1 / QS1: a deleted project in a dialog or the comment box -> the missing page ---

def test_n1_the_dialog_leaves_for_the_missing_page_on_a_404():
    project = js("msop_project.js")
    body = function_body(project, "function openDialog(")
    # T-075 (T-072 N2): `onMissing` answers null when the project is gone.
    assert re.search(r"error\.status === 404 && onMissing\) \{(?:\s*//[^\n]*)*\s*const shown = await onMissing\(error\);"
                     r"\s*if \(shown === null\) \{ close\(\); return; \}", body)
    assert "window.MSOP.dialog = openDialog" in project


def test_n1_every_dialog_on_the_project_page_gets_the_missing_page_handler():
    project = js("msop_project.js")
    mount = project[project.index("async function mount("):]
    assert re.search(r"const dialog = \(options\) => openDialog\(\{\s*onMissing: async \(\) =>", mount)
    assert "if (problem.status === 404) { gone(); return null; }" in mount
    assert re.search(r"const gone = \(\) => \{\s*paintMissing\(\);\s*if \(ctx\.changed\) ctx\.changed\(\);", mount)


def test_n1_the_comment_send_switches_to_the_missing_page_on_a_404():
    project = js("msop_project.js")
    send_part = project[project.index("const sendButton"):]
    send_part = send_part[:send_part.index("queueMicrotask")]
    assert re.search(r"catch \(error\) \{\s*if \(error\.status === 404\) \{ gone\(\); return; \}", send_part)


# --- N2: odd ids ------------------------------------------------------------------

def test_n2_a_route_id_that_is_not_a_whole_positive_number_is_not_a_project():
    shell = js("msop_shell.js")
    route = function_body(shell, "function currentRoute()")
    assert r"/^\d{1,15}$/" in route
    project = js("msop_project.js")
    mount = project[project.index("async function mount("):]
    assert re.search(r"if \(!\(ctx\.projectId > 0\)\) \{ paintMissing\(\); return; \}", mount)
    assert mount.index("ctx.projectId > 0") < mount.index("Loading the project")


def test_n2_the_missing_pages_button_replaces_the_history_entry():
    body = function_body(js("msop_project.js"), "function paintMissing()")
    assert 'window.MSOP.goReplace("#/overview")' in body
    assert 'window.MSOP.go("#/overview")' not in body


# --- N3: a refused phase write keeps what was typed -------------------------------

def test_n3_a_refused_phase_write_shows_the_error_without_reloading():
    project = js("msop_project.js")
    body = function_body(project, "async function phaseAct(work)")
    assert re.search(r"view\.planError = problem\.message;\s*"
                     r"if \(view\.errorBox\) view\.errorBox\.textContent = problem\.message;\s*return;\s*\}",
                     body)
    # the only reload inside the catch is the deleted-phase case (T-072 N3)
    assert body.index("problem.status === 404") < body.index("view.planError = problem.message")
    assert body.rindex("reload()") > body.index("view.planError = problem.message")
    editor = function_body(project, "function planEditor()")
    assert "view.errorBox = " in editor


def test_n3_the_phase_error_is_cleared_by_other_writes_and_by_the_editor_toggle():
    project = js("msop_project.js")
    act = function_body(project, "async function act(work)")
    assert 'view.planError = ""' in act
    assert re.search(r'view\.editPlan = !view\.editPlan;\s*view\.planError = "";', project)


# --- N7: the overview's Tiles/Table toggle paints once ---------------------------------

def test_n7_a_remount_from_the_view_toggle_drops_the_older_mount():
    overview = js("msop_overview.js")
    mount = overview[overview.index("async function mount("):]
    assert "const mine = ++mounts;" in mount
    assert re.search(r"await filterDropdowns\([^\n]*\n[^\n]*\n?\s*if \(mine !== mounts \|\| \(ctx\.stale && ctx\.stale\(\)\)\) return;", mount)
    assert re.search(r"if \(ticket !== latest \|\| mine !== mounts\) return;", mount)
    assert "let mounts = 0;" in overview


# --- Q1: a bar click folds the lane; the name opens the project ---------------------------

def test_q1_a_bar_or_segment_click_and_enter_fold_the_lane_and_the_name_opens_the_project():
    gantt = js("msop_gantt.js")
    lane = function_body(gantt, "function lane(l, w, today, repaint, open)")
    assert "const toggle = () =>" in lane
    assert "paintTrack(track, l, w, today, toggle, isOpen)" in lane
    assert re.search(r'msop-g-name", text: l\.name,\s*onclick: open', lane)
    assert "onclick: toggle" in lane or "onclick: () => toggle()" in lane
    paint = function_body(gantt, "function paintTrack(")
    assert 'node.addEventListener("click", open)' in paint
    assert 'event.key === "Enter"' in paint


# --- Q2: phases on an open lane ---------------------------------------------------------

def test_q2_an_open_lane_draws_its_phases_and_only_an_open_one():
    gantt = js("msop_gantt.js")
    lane = function_body(gantt, "function lane(l, w, today, repaint, open)")
    assert "if (isOpen) paintPhases(track, l, w, today)" in lane
    body = function_body(gantt, "function paintPhases(")
    assert "msop-g-phase" in body and "text: ph.name" in body
    assert "textContent" not in body
    assert ".msop-g-phase" in (STATIC / "msop.css").read_text(encoding="utf-8")


# --- Q3: a deadline moved earlier is drawn as a short marked segment -----------------------

def test_q3_a_deadline_moved_earlier_gets_a_marked_segment_with_its_reason():
    gantt = js("msop_gantt.js")
    paint = function_body(gantt, "function paintTrack(")
    assert "msop-g-back" in paint
    assert re.search(r"num\(seg\.to\) <= num\(seg\.from\)", paint)
    assert "segmentSentence(seg, today)" in paint
    assert ".msop-g-back" in (STATIC / "msop.css").read_text(encoding="utf-8")


# --- T-070 I1: the bar ends at the CURRENT expected end, not the last forward segment ----

def test_t070_i1_the_bar_stops_at_the_current_expected_end_so_the_red_part_shows(client, world):
    """Start 1 Nov, first end 20 Nov, moved to 30 Nov, then back to 25 Nov, today 27 Nov:
    the API says expected_end 25 Nov and bar_end today; the screen must stop the grey at
    the expected end, not at the 30 Nov segment left after the moved-back one is dropped."""
    from datetime import timedelta
    today = date.today()
    d = lambda n: (today + timedelta(days=n)).isoformat()
    project = client.post("/api/msop/projects", json={
        "name": "Moved twice", "lead_id": world["ann"]["id"],
        "start_date": d(-30), "expected_end": d(-7)}).json()
    for target in (d(3), d(-2)):
        assert client.post(f"/api/msop/projects/{project['id']}/deadline", json={
            "to_date": target, "reason": "Fake reason"}).status_code == 200
    lane = next(l for l in client.get("/api/msop/gantt", params={
        "from": d(-60), "to": d(60)}).json()["lanes"] if l["name"] == "Moved twice")
    assert lane["expected_end"] == d(-2) and lane["bar_end"] == today.isoformat()
    assert [s["to"] for s in lane["segments"]] == [d(-7), d(3), d(-2)]
    # The screen's grey part ends at lane.expected_end, whatever forward segment is last.
    gantt = js("msop_gantt.js")
    paint = function_body(gantt, "function paintTrack(")
    assert "const finalEnd = lane.expected_end ||" in paint
