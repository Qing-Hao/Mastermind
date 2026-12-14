"""T-066: decision 019 (phase start rule, assessed-year rows), T-065 findings, the
missing-project page. Fake people only."""

import csv
import io
from datetime import date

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
def world(client):
    people = {"kx": make_person("kx", "KX Manager", is_manager=True),
              "ann": make_person("ann", "Ann")}
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake rollout", "lead_id": people["ann"]["id"],
        "start_date": "2026-10-05", "expected_end": "2026-12-31"}).json()
    return {"project": project["id"], **people}


def phase_body(**extra):
    return {"name": "Build", "start_date": "2026-10-05", "end_date": "2026-10-16", **extra}


def add_phase(client, project_id, **extra):
    return client.post(f"/api/msop/projects/{project_id}/phases",
                       json=phase_body(**extra))


# --- 1. phase start (decision 019) ---------------------------------------------

def test_phase_before_the_project_start_is_refused_with_a_message(client, world):
    response = add_phase(client, world["project"], start_date="2026-10-04")
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "start_date: a phase cannot start before the project starts (2026-10-05)")
    assert db.list_phases(world["project"]) == []


def test_phase_on_the_project_start_day_is_accepted(client, world):
    assert add_phase(client, world["project"], start_date="2026-10-05").status_code == 201


def test_phase_may_end_after_the_expected_end(client, world):
    response = add_phase(client, world["project"], start_date="2026-12-20",
                         end_date="2027-02-27")
    assert response.status_code == 201


def test_editing_a_phase_to_start_early_is_refused_and_nothing_saved(client, world):
    phase = add_phase(client, world["project"]).json()
    response = client.put(f"/api/msop/phases/{phase['id']}",
                          json=phase_body(start_date="2026-09-01"))
    assert response.status_code == 422
    assert "before the project starts" in response.json()["detail"]
    assert db.get_phase(phase["id"])["start_date"] == "2026-10-05"


def test_an_existing_early_phase_is_left_alone_but_its_edit_must_fix_the_start(client, world):
    early = db.create_phase(world["project"], "Old", "2026-09-01", 2, 0)
    still_early = client.put(f"/api/msop/phases/{early['id']}", json=phase_body(
        name="Renamed", start_date="2026-09-01", end_date="2026-09-14"))
    assert still_early.status_code == 422
    fixed = client.put(f"/api/msop/phases/{early['id']}", json=phase_body(name="Renamed"))
    assert fixed.status_code == 200
    # Reading it never touched it.
    other = db.create_phase(world["project"], "Older", "2026-08-01", 2, 0)
    client.get(f"/api/msop/projects/{world['project']}")
    assert db.get_phase(other["id"])["start_date"] == "2026-08-01"


def test_moving_the_project_start_past_a_phase_start_is_refused_naming_the_phase(client, world):
    add_phase(client, world["project"], name="Discovery", start_date="2026-10-05")
    response = client.put(f"/api/msop/projects/{world['project']}",
                          json={"start_date": "2026-10-12"})
    assert response.status_code == 422
    assert "Discovery" in response.json()["detail"]
    assert "start_date" in response.json()["detail"]
    assert db.get_project(world["project"])["start_date"] == "2026-10-05"


def test_moving_the_project_start_to_a_phase_start_or_earlier_is_accepted(client, world):
    add_phase(client, world["project"], start_date="2026-10-12", end_date="2026-10-20")
    assert client.put(f"/api/msop/projects/{world['project']}",
                      json={"start_date": "2026-10-12"}).status_code == 200
    assert client.put(f"/api/msop/projects/{world['project']}",
                      json={"start_date": "2026-09-01"}).status_code == 200


def test_renaming_a_project_with_a_legacy_early_phase_is_not_blocked(client, world):
    db.create_phase(world["project"], "Old", "2026-09-01", 2, 0)
    assert client.put(f"/api/msop/projects/{world['project']}",
                      json={"name": "Renamed"}).status_code == 200


def test_no_kept_qh_route_can_move_a_phase_start(client, world):
    """QH's remaining phase route is DELETE; milestone and task routes are kept.
    None of them writes a phase start, and the ones that did are 404 for kx."""
    phase = add_phase(client, world["project"]).json()
    before = db.get_phase(phase["id"])["start_date"]
    db.create_milestone(world["project"], "M", target_date="2026-09-01")
    task = client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "T"}).json()
    client.put(f"/api/deliverables/{task['id']}", json={"done": True})
    assert db.get_phase(phase["id"])["start_date"] == before
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    pid = world["project"]
    assert client.post(f"/api/projects/{pid}/phases", json={
        "name": "X", "start_date": "2020-01-01"}).status_code == 404
    assert client.put(f"/api/phases/{phase['id']}",
                      json={"start_date": "2020-01-01"}).status_code == 404
    assert client.post(f"/api/projects/{pid}/shift", json={}).status_code == 404
    assert client.post(f"/api/projects/{pid}/layout", json={}).status_code == 404
    assert db.get_phase(phase["id"])["start_date"] == before


# --- 2. Performance Tracking rows (decision 019) ---------------------------------

@pytest.fixture
def dee(world):
    """Not on the world's project, so her rows come only from what each test makes."""
    return make_person("dee", "Dee")


def _csv_rows(response):
    return list(csv.reader(io.StringIO(response.text)))


def last_year_project_judged_this_year(dee):
    year = date.today().year
    project = msop_store.create_project(
        "Closed last year", dee["id"], f"{year - 1}-02-02", f"{year - 1}-06-30",
        account_name="Contoso", at=date.today())
    msop_store.set_actual_end(project["id"], f"{year - 1}-06-20", "kx", date.today())
    item = msop_store.create_expectation(project["id"], "Handover done", "kx", date.today())
    msop_store.update_expectation(item["id"], {"state": "met"}, date.today(), "kx",
                                  date.today())
    return project, year


def test_i1_person_with_a_project_that_ended_last_year_gets_a_row_for_an_item_judged_this_year(
        client, world, dee):
    project, year = last_year_project_judged_this_year(dee)
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    rows = client.get(f"/api/msop/performance?year={year}").json()["rows"]
    dee_rows = [r for r in rows if r["person"]["display_name"] == "Dee"]
    assert len(dee_rows) == 1
    assert dee_rows[0]["assessed"] == 1 and dee_rows[0]["met"] == 1
    assert [p["id"] for p in dee_rows[0]["projects"]] == [project["id"]]
    assert dee_rows[0]["accounts"] == ["Contoso"]
    # Last year she has the project but nothing was judged then.
    last = client.get(f"/api/msop/performance?year={year - 1}").json()["rows"]
    assert [r["assessed"] for r in last if r["person"]["display_name"] == "Dee"] == [0]


def test_i1_the_csv_has_the_same_row(client, world, dee):
    project, year = last_year_project_judged_this_year(dee)
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    rows = _csv_rows(client.get(f"/api/msop/performance.csv?year={year}"))
    dee_rows = [r for r in rows[1:] if r[0] == "Dee"]
    assert len(dee_rows) == 1
    assert dee_rows[0][2] == "1" and dee_rows[0][3] == "Contoso"      # Projects, Accounts
    assert dee_rows[0][7] == "1" and dee_rows[0][8] == "1"            # assessed, met


def test_a_cancelled_project_with_a_judged_item_gives_no_row(client, world, dee):
    year = date.today().year
    project = msop_store.create_project(
        "Cancelled", dee["id"], f"{year - 1}-02-02", f"{year - 1}-06-30",
        at=date.today())
    item = msop_store.create_expectation(project["id"], "X", "kx", date.today())
    msop_store.update_expectation(item["id"], {"state": "not_met"}, date.today(), "kx",
                                  date.today())
    msop_store.cancel_project(project["id"], f"{year - 1}-05-01", "Fake reason", "kx",
                              date.today())
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    rows = client.get(f"/api/msop/performance?year={year}").json()["rows"]
    assert [r for r in rows if r["person"]["display_name"] == "Dee"] == []


def test_an_unassessed_item_on_an_old_project_gives_no_row(client, world, dee):
    year = date.today().year
    project = msop_store.create_project(
        "Old", dee["id"], f"{year - 1}-02-02", f"{year - 1}-06-30",
        at=date.today())
    msop_store.set_actual_end(project["id"], f"{year - 1}-06-20", "kx", date.today())
    msop_store.create_expectation(project["id"], "Not judged", "kx", date.today())
    client.delete("/api/msop/session")
    sign_in(client, "kx")
    rows = client.get(f"/api/msop/performance?year={year}").json()["rows"]
    assert [r for r in rows if r["person"]["display_name"] == "Dee"] == []


# --- 2b. T-065 findings -----------------------------------------------------------
# No node on some machines, so these read the source (and run the Python) instead.
# Each says which change would make it fail.

import re
from pathlib import Path

from app import msop_admin, msop_rules, msop_routes
from scripts import msop_seed
from test_msop_t064 import ALLOWED_QH

APP = Path(__file__).resolve().parent.parent
REPO = APP.parent
STATIC = APP / "app" / "static"


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def function_body(text, header):
    """The text of `header ... {` up to the matching closing brace at column 0 or the
    function's own indent. Good enough for the flat functions checked here."""
    start = text.index(header)
    indent = len(text[text.rfind("\n", 0, start) + 1:start])
    end = text.index("\n" + " " * indent + "}\n", start)
    return text[start:end]


def test_n1_create_dialog_keeps_the_member_lead_rule():
    # Fails if a member's Lead list stops being just themselves, or the select stays enabled.
    body = function_body(js("msop_shell.js"), "function openCreateDialog()")
    assert "state.people.filter((p) => p.id === me.id)" in body
    assert "lead.disabled = !me.is_manager" in body


def test_n1_the_sidebar_button_opens_the_create_dialog():
    # Fails if the sidebar's own Create project button loses its handler.
    shell = js("msop_shell.js")
    assert re.search(r'class: "msop-primary msop-side-create",\s*text: "Create project",'
                     r"\s*onclick: openCreateDialog", shell)


def test_n1_the_create_dialog_writes_the_refusal_into_its_own_error_line():
    body = function_body(js("msop_shell.js"), "function openCreateDialog()")
    assert re.search(r"catch \(error\) \{\s*problem\.textContent = error\.message;", body)


QH_PATH = re.compile(r"/api/(?!msop/)")


def test_n2_every_qh_path_in_our_scripts_is_a_send_with_an_allowed_method():
    # Fails if any non-msop /api path is used by anything but send("METHOD", ...) with
    # a method and path listed in ALLOWED_QH. Includes `/api/projects/${...}`.
    seen = 0
    for name in ("msop_core.js", "msop_overview.js", "msop_shell.js", "msop_project.js"):
        text = js(name)
        for found in QH_PATH.finditer(text):
            seen += 1
            before = text[max(0, found.start() - 40):found.start()]
            call = re.search(r'send\("(\w+)",\s*[`"]$', before)
            assert call, (name, text[found.start() - 40:found.start() + 40])
            path = re.match(r"[^`\"]*", text[found.start():]).group(0)
            assert any(call.group(1) == m and re.fullmatch(p, path) for m, p in ALLOWED_QH), \
                (name, call.group(1), path)
    assert seen >= 5, "the pattern found too few QH calls: it is stale"   # 8 before decision 026 moved milestones and phase delete to our routes


def test_n2_editor_js_has_only_the_two_known_top_level_listeners():
    # app.js is pinned by test_msop_t062; editor.js loads on the same page.
    top = re.findall(r"^(?:window|document)\.addEventListener\(\"(\w+)\"",
                     js("editor.js"), re.M)
    assert sorted(top) == ["beforeunload", "scroll"]


def test_n3_a_gantt_moved_on_is_the_local_day_in_a_zone_ahead_of_utc():
    # Fails on a UTC server too if _segments reads changed_at[:10] instead of the local day.
    from datetime import timedelta, timezone
    stamp = "2026-11-10T23:30:00+00:00"
    project = {"start_date": "2026-10-01", "first_expected_end": "2026-11-01",
               "expected_end": "2026-12-01",
               "deadline_log": [{"from_date": "2026-11-01", "to_date": "2026-12-01",
                                 "reason": "x", "moved_by": "ann", "changed_at": stamp}]}
    ahead = timezone(timedelta(hours=8))
    assert msop_routes._segments(project, tz=ahead)[1]["moved_on"] == "2026-11-11"
    behind = timezone(timedelta(hours=-8))
    assert msop_routes._segments(project, tz=behind)[1]["moved_on"] == "2026-11-10"
    assert msop_rules.local_day(stamp, ahead) == date(2026, 11, 11)


def test_n5_a_partial_failure_message_stays_until_dismissed():
    core, shell = js("msop_core.js"), js("msop_shell.js")
    assert "MSOP.say = function say(text, options" in core
    assert "sticky" in core and "Dismiss" in core
    assert re.search(r"window\.MSOP\.say\(notes\.length \?[^;]*\{ sticky: true \}", shell) or \
        re.search(r"sticky: notes\.length", shell)


def test_n6_the_root_gitignore_keeps_database_files_out():
    lines = {l.strip() for l in (REPO / ".gitignore").read_text().splitlines()}
    assert {"*.db", "*.db-wal", "*.db-shm"} <= lines


def test_n7_admin_cli_refuses_a_relative_path_and_says_which_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MSOP_DB_PATH", "data/live.db")
    assert msop_admin.main(["create", "--handle", "ann", "--name", "Ann",
                            "--password", "fakepass-ann12345"]) == 2
    assert "absolute" in capsys.readouterr().err
    target = tmp_path / "named.db"
    monkeypatch.setenv("MSOP_DB_PATH", str(target))
    assert msop_admin.main(["create", "--handle", "ann", "--name", "Ann",
                            "--password", "fakepass-ann12345"]) == 0
    assert str(target) in capsys.readouterr().out
    db.set_db_path(db.DEFAULT_DB_PATH)


def test_n7_seed_cli_refuses_a_relative_path(monkeypatch, capsys):
    assert msop_seed.main(["--db", "data/live.db"]) == 2
    assert "absolute" in capsys.readouterr().err
    assert db._db_path == db.DEFAULT_DB_PATH


def test_n8_the_create_dialog_gives_focus_back_when_it_closes():
    body = function_body(js("msop_shell.js"), "function openCreateDialog()")
    assert "const opener = document.activeElement" in body
    assert re.search(r"const close = \(\) => \{\s*overlay\.remove\(\);\s*"
                     r"if \(opener && opener\.focus && document\.body\.contains\(opener\)\) "
                     r"opener\.focus\(\);", body)


# --- 2c. "No such project" after Create (9 Dec) -------------------------------------

def test_the_qh_boot_makes_no_request_in_the_own_shell():
    # Fails if QH's route, session restore, or plan/project reads can run when
    # msop_core.js has set MSOP_OWN_SHELL (decision: our shell owns the page).
    text = js("app.js")
    for header in ("async function applyHash()", "function restoreSession()",
                   "async function loadProjects()", "async function loadPlan()"):
        head = text[text.index(header):][:400]
        assert re.search(r"\{\s*(?://[^\n]*\n\s*)*if \(window\.MSOP_OWN_SHELL\) return", head), header
    guard = text.index("if (!window.MSOP_OWN_SHELL) {\nbindEvents();")
    for call in ("restoreSession();", "loadProjects();", "connectLive();", "loadPlan();"):
        for found in re.finditer(r"^" + re.escape(call), text, re.M):
            assert found.start() > guard, call


def test_static_files_are_revalidated_so_an_old_app_js_is_never_run(client):
    # A browser that kept a pre-guard app.js would still boot QH and read /api/projects/<id>.
    for name in ("app.js", "msop_core.js", "msop.css"):
        response = client.get(f"/static/{name}")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache", name


def test_a_missing_project_gets_a_plain_page_with_a_way_back():
    core, project = js("msop_core.js"), js("msop_project.js")
    assert "error.status = response.status" in core
    assert "This project was deleted or doesn't exist" in project
    body = function_body(project, "function paintMissing()")
    assert "Back to Project Status" in body and 'window.MSOP.goReplace("#/overview")' in body
    # The first read, and every later reload (another tab deleted it), use it on a 404.
    mount = project[project.index("async function mount("):]
    assert re.search(r"catch \(problem\) \{\s*if \(stale\(\)\) return;\s*"
                     r"if \(problem\.status === 404\) \{ paintMissing\(\); return; \}", mount)
    reload = function_body(project, "async function reload()")
    assert "status === 404" in reload and "paintMissing()" in reload


def test_deleting_a_project_replaces_the_history_entry():
    core, project = js("msop_core.js"), js("msop_project.js")
    assert re.search(r"MSOP\.goReplace = function goReplace\(hash\) \{[^}]*location\.replace\(hash\)",
                     core, re.S)
    body = function_body(project, "function openDeleteProject()")
    assert 'window.MSOP.goReplace("#/overview")' in body
    assert 'window.MSOP.go("#/overview")' not in body


def test_the_phase_editor_shows_the_422_text_inline():
    project = js("msop_project.js")
    editor = function_body(project, "function planEditor()")
    assert "view.planError" in editor and 'class: "msop-error"' in editor
    assert editor.count("phaseAct(") >= 2          # Save phase and Add phase
    body = function_body(project, "async function phaseAct(work)")
    assert "view.planError = problem.message" in body
