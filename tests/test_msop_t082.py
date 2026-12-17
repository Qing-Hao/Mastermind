"""T-082: decision 023 (KX's 9 Dec feedback). Wording, colours, sidebar, and later the
Project Status, project page, Settings and live editing. Fake people only.
Node is not available here, so screen code is pinned by source; API behaviour by route."""

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
STATIC = APP / "static"


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def code_lines(text):
    """The source without comment-only lines."""
    return "\n".join(line for line in text.splitlines()
                     if not line.strip().startswith(("//", "#", "*", "/*")))


# --- step 1: wording ---------------------------------------------------------------

def test_no_kx_in_any_text_a_person_sees():
    for name in sorted(p.name for p in STATIC.glob("msop*.js")):
        assert not re.search(r"\bKX\b", code_lines(js(name))), name
    for name in ("msop_permissions.py", "msop_routes.py", "msop_store.py", "msop_rules.py"):
        tree = ast.parse((APP / name).read_text(encoding="utf-8"))
        docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                      if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
                      and n.body and isinstance(n.body[0], ast.Expr)
                      and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docstrings):
                assert not re.search(r"\bKX\b", node.value), (name, node.value)


def test_the_supervisor_words_are_used():
    project = js("msop_project.js")
    assert "Only a supervisor can edit targets" in project
    assert "Only a supervisor can delete" in project
    assert "Supervisor comment" in project
    assert "visible to supervisors only" in js("msop_performance.js")
    assert "Supervisor: " in js("msop_overview.js")
    assert '"Supervisor"' in js("msop_people.js")


def test_the_project_page_blocks_have_their_new_names():
    project = js("msop_project.js")
    for text in ("Project settings", "Solution requirements (Timeline)",
                 "Project targets and goals", "Add target"):
        assert f'"{text}"' in project, text
    assert 'text: "Objective" }),\n            button("Edit"' not in project
    assert 'h3", { text: "Timeline"' not in project
    assert 'h3", { text: "Expectations"' not in project


def test_the_screen_and_sidebar_are_named_project_targets_and_goals():
    assert 'label: "Project Targets and Goals"' in js("msop_shell.js")
    assert 'text: "Project Targets and Goals"' in js("msop_expectations.js")


def test_the_table_column_is_end_date_changes():
    overview = js("msop_overview.js")
    assert '"End date changes"' in overview
    assert '"Moved",' not in overview


def test_targets_are_not_called_expectations_in_screen_text():
    for name in ("msop_project.js", "msop_overview.js", "msop_gantt.js",
                 "msop_expectations.js", "msop_performance.js"):
        text = code_lines(js(name))
        for old in ("No expectations yet", '"expectation")', "% expectations met",
                    "Add expectation", "Delete this expectation"):
            assert old not in text, (name, old)


# --- step 1: colours -----------------------------------------------------------------

def luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# Decision 028: the six section tints are gone. What text must still read on: the page
# ground, the one accent-soft box (update standard) and the hover wash.
TINTS = {"page": "#f6f7f9", "accent-soft": "#e8f5f3", "hover": "#f1f2f4"}
OLD_TINTS = ("#eef3fb", "#f5f0fa", "#fbf3e6", "#ecf6f5", "#f4f4f5", "#faf0f3")
TEXT_ON_WHITE = {"#16171a": 4.5, "#2b2d33": 4.5, "#d4282f": 4.5, "#5b606b": 4.5,
                 "#0f766e": 4.5, "#115e59": 4.5, "#6c717c": 4.5}
GRAPHICS = {"#115e59": 3.0, "#8b909b": 3.0, "#8a909b": 3.0}


def test_text_colours_meet_aa_on_white():
    for colour, floor in TEXT_ON_WHITE.items():
        assert contrast(colour, "#ffffff") >= floor, colour


def test_graphic_colours_meet_three_to_one_on_white():
    for colour, floor in GRAPHICS.items():
        assert contrast(colour, "#ffffff") >= floor, colour


def test_every_text_colour_meets_aa_on_every_section_tint():
    for tint in TINTS.values():
        for colour in ("#16171a", "#2b2d33", "#5b606b", "#115e59", "#0f766e"):
            assert contrast(colour, tint) >= 4.5, (colour, tint)


def test_the_stylesheet_uses_the_palette_and_active_is_the_teal_accent():
    css = js("msop.css")
    for tint in TINTS.values():
        assert tint in css, tint
    for old in OLD_TINTS:
        assert old not in css, old     # the six section fills are gone (decision 028)
    assert re.search(r"\.msop-st-active\s*\{[^}]*#0f766e", css)
    assert "#115e59" in css            # second Active shade and accent-strong


def test_the_active_icon_uses_the_accent_token():
    core = js("msop_core.js")
    start = core.index('status === "active"')
    assert "msop-icon-half" in core[start:start + 300]   # colour is drawn by CSS (T-104)
    assert re.search(r"\.msop-icon-half\s*\{[^}]*var\(--accent\)", js("msop.css"))


def test_the_status_word_gets_its_status_class():
    assert "msop-st-active" in js("msop_overview.js") or "msop-st-${" in js("msop_overview.js")


def test_each_project_section_has_its_own_tint_class():
    css, project = js("msop.css"), js("msop_project.js")
    for name in ("settings", "state", "targets", "timeline", "details", "comments"):
        assert f".msop-tint-{name}" in css, name
    for name in ("settings", "state", "targets", "timeline", "details", "comments"):
        assert f"msop-tint-{name}" in project, name


# --- step 1: milestones, legend, sidebar ---------------------------------------------

def test_milestones_are_ink_on_the_project_page_and_the_gantt():
    css = js("msop.css")
    assert re.search(r"\.msop-tl-diamond\s*\{[^}]*#16171a", css)
    assert re.search(r"\.msop-g-ms\s*\{[^}]*#16171a", css)
    assert re.search(r"\.msop-g-ms\.late\s*\{[^}]*#d4282f", css)


def test_the_gantt_has_its_legend():
    gantt = js("msop_gantt.js")
    assert '"Legend"' in gantt
    for word in ("Past the expected end", "Phase", "Due date (finished early)",
                 "Deadline moved earlier", "Today", "Milestone: achieved, ahead, past its date",
                 "Targets and goals (number of targets)"):
        assert word in gantt, word


def test_the_sidebar_can_be_hidden_and_shown_and_the_choice_is_kept_in_the_session():
    shell = js("msop_shell.js")
    for needle in ('"Hide sidebar"', '"Show sidebar"', "msop.sidebar", "sessionStorage",
                   "aria-expanded", "aria-controls"):
        assert needle in shell, needle
    css = js("msop.css")
    assert ".msop-sidebar[hidden]" in css or ".msop-root.msop-side-hidden" in css
    assert ".msop-show-sidebar" in css


def test_the_new_files_keep_the_house_rules():
    banned = "inner" + "HTML"
    for name in sorted(p.name for p in STATIC.glob("msop*.js")):
        assert banned not in js(name), name


# --- step 2: milestones on the open tiles ----------------------------------------------

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db, msop_rules, msop_store
from app.main import app
from msop_helpers import make_person, sign_in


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
    return {"kx": make_person("kx", "Sup Visor", is_manager=True),
            "root": make_person("root", "Root Admin", is_admin=True),
            "ann": make_person("ann", "Ann"), "ben": make_person("ben", "Ben")}


def make_project(owner, name="Core ledger", start=-30, end=30, account=""):
    return msop_store.create_project(name, owner["id"], day(start), day(end),
                                     account_name=account, at=date.today())


def add_milestone(project_id, name, target, achieved=False):
    with db.connect() as connection:
        connection.execute(
            "INSERT INTO milestone (project_id, name, target_date, achieved) VALUES (?, ?, ?, ?)",
            (project_id, name, target, int(achieved)))


def test_milestone_progress_counts_done_and_names_the_next_unachieved_one():
    today = date(2026, 12, 10)
    rows = [{"name": "A", "target_date": "2026-11-01", "achieved": 1},
            {"name": "C", "target_date": "2026-12-20", "achieved": 0},
            {"name": "B", "target_date": "2026-12-05", "achieved": 0}]
    progress = msop_rules.milestone_progress(rows, today)
    assert progress == {"total": 3, "done": 1,
                        "next": {"name": "B", "target_date": "2026-12-05", "days_late": 5}}


def test_milestone_progress_next_is_ahead_when_not_past_and_none_when_all_done():
    today = date(2026, 12, 10)
    ahead = msop_rules.milestone_progress(
        [{"name": "X", "target_date": "2026-12-12", "achieved": 0}], today)
    assert ahead["next"] == {"name": "X", "target_date": "2026-12-12", "days_late": 0}
    done = msop_rules.milestone_progress(
        [{"name": "X", "target_date": "2026-12-12", "achieved": 1}], today)
    assert done == {"total": 1, "done": 1, "next": None}
    assert msop_rules.milestone_progress([], today) == {"total": 0, "done": 0, "next": None}


def test_the_overview_rows_carry_milestone_progress(client, world):
    p = make_project(world["ann"])
    add_milestone(p["id"], "Branches live", day(-3))
    add_milestone(p["id"], "Done one", day(-20), achieved=True)
    sign_in(client, "kx")
    row = client.get("/api/msop/overview").json()["groups"][0]["projects"][0]
    assert row["milestone_progress"] == {
        "total": 2, "done": 1,
        "next": {"name": "Branches live", "target_date": day(-3), "days_late": 3}}


def test_the_tile_shows_the_milestone_line_for_open_projects_only():
    overview = js("msop_overview.js")
    assert "milestone_progress" in overview
    assert "milestones done" in overview
    assert "Next: " in overview
    assert " d late" in overview


# --- step 2: resizable columns ----------------------------------------------------------

def test_table_columns_are_resizable_with_a_reset_and_session_widths():
    overview = js("msop_overview.js")
    for needle in ("msop.colwidths.status", "sessionStorage", "Reset column widths",
                   '"separator"', "aria-valuenow", "aria-valuemin", "aria-valuemax", "dblclick",
                   "Resize ", "ArrowLeft", "ArrowRight", "Home"):
        assert needle in overview, needle
    css = js("msop.css")
    assert "table-layout: fixed" in css and ".msop-col-handle" in css
    assert "MIN_COL = 64" in overview and "MAX_COL = 480" in overview


# --- step 2: in a real browser -------------------------------------------------------

from msop_browser import drive_app
from msop_helpers import PASSWORD


def test_in_a_browser_the_tile_shows_the_milestone_line_and_the_table_resizes(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger")
    add_milestone(p["id"], "Branches live", day(-3))
    add_milestone(p["id"], "Done one", day(-20), achieved=True)
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(800);
      const line = q('.msop-ms-line');
      const tile = line ? line.textContent : null;
      [...document.querySelectorAll('.msop-seg-btn')].find((b) => b.textContent === 'Table').click();
      await sleep(600);
      const handle = q('.msop-col-handle');
      const before = handle.getAttribute('aria-valuenow');
      handle.focus();
      handle.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}));
      await sleep(300);
      const after = q('.msop-col-handle').getAttribute('aria-valuenow');
      const saved = sessionStorage.getItem('msop.colwidths.status');
      const reset = [...document.querySelectorAll('button')].some((b) => b.textContent === 'Reset column widths');
      [...document.querySelectorAll('button')].find((b) => b.textContent === 'Reset column widths').click();
      await sleep(300);
      out = {tile, before, after, saved, reset, cleared: sessionStorage.getItem('msop.colwidths.status'),
             back: q('.msop-col-handle').getAttribute('aria-valuenow')};
    """)
    assert out["tile"].startswith("1 of 2 milestones done · Next: Branches live")
    assert out["tile"].endswith("3 d late")
    assert out["before"] == "220" and out["after"] == "230"
    assert out["saved"] == '{"Project":230}' and out["reset"] is True
    assert out["cleared"] is None and out["back"] == "220"


def test_in_a_browser_the_sidebar_hides_and_the_choice_is_kept_and_the_legend_shows(client, world, tmp_path):
    make_project(world["ann"], "Core ledger")
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(600);
      const shownAtFirst = !q('#msop-sidebar').hidden && q('.msop-show-sidebar').hidden;
      q('.msop-hide-sidebar').click();
      const hidden = q('#msop-sidebar').hidden && !q('.msop-show-sidebar').hidden;
      const kept = sessionStorage.getItem('msop.sidebar');
      const focus = document.activeElement.className;
      location.hash = '#/gantt'; await sleep(1200);
      const legend = [...document.querySelectorAll('.msop-g-legend li')].map((li) => li.textContent);
      const stillHidden = q('#msop-sidebar').hidden;
      q('.msop-show-sidebar').click();
      out = {shownAtFirst, hidden, kept, focus, legend, stillHidden,
             shownAgain: !q('#msop-sidebar').hidden, kept2: sessionStorage.getItem('msop.sidebar')};
    """)
    assert out["shownAtFirst"] and out["hidden"] and out["kept"] == "hidden"
    assert out["stillHidden"]
    assert "(shown ? hideButton : showButton).focus()" in js("msop_shell.js")
    assert out["shownAgain"] and out["kept2"] == "shown"
    assert len(out["legend"]) == 12 and "Today" in out["legend"]


# --- step 3: the Current and desired state table ---------------------------------------

import sqlite3

from app import msop_schema

ROW = {"current_state": "Downtime too long", "negative_effects": "120 mins now",
       "desired_state": "Shorter downtime", "business_outcomes": "50% less downtime"}


def old_schema_copy(path):
    """A database as it was before this task: QH's schema and our Phase 1 tables only."""
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.executescript(db.SCHEMA)
    connection.executescript(msop_schema.TABLES)
    for table, column, definition in msop_schema.ADDED_COLUMNS:
        if column not in db.columns_of(connection, table):
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    assert not db.table_exists(connection, "project_state_row")
    return connection


def old_project(connection, name, problem, goal, account_id=None):
    return connection.execute(
        "INSERT INTO project (name, start_date, created_at, updated_at, problem_statement,"
        " end_goal, account_id) VALUES (?, '2026-09-01', 't', 't', ?, ?, ?)",
        (name, problem, goal, account_id)).lastrowid


def test_migration_turns_problem_statement_and_end_goal_into_the_first_state_row(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    both = old_project(connection, "Both", "Slow ledger", "Fast ledger")
    only_problem = old_project(connection, "Problem only", "Slow", "")
    only_goal = old_project(connection, "Goal only", "", "Fast")
    neither = old_project(connection, "Neither", "  ", "")
    connection.commit()
    db.migrate(connection)
    rows = {r["project_id"]: dict(r) for r in connection.execute(
        "SELECT * FROM project_state_row")}
    assert set(rows) == {both, only_problem, only_goal}
    assert rows[both]["current_state"] == "Slow ledger"
    assert rows[both]["desired_state"] == "Fast ledger"
    assert rows[both]["negative_effects"] == "" and rows[both]["business_outcomes"] == ""
    assert rows[both]["achieved"] == 0 and rows[both]["position"] == 1
    assert rows[only_problem]["desired_state"] == ""
    assert rows[only_goal]["current_state"] == ""
    # nothing is lost: the old text is still there, unread
    assert connection.execute("SELECT problem_statement FROM project WHERE id = ?",
                              (both,)).fetchone()[0] == "Slow ledger"
    assert neither not in rows


def test_migration_does_not_bring_back_a_row_the_user_deleted(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    project_id = old_project(connection, "Both", "Slow", "Fast")
    connection.commit()
    db.migrate(connection)
    connection.execute("DELETE FROM project_state_row WHERE project_id = ?", (project_id,))
    connection.commit()
    db.migrate(connection)
    db.migrate(connection)
    assert connection.execute("SELECT COUNT(*) FROM project_state_row").fetchone()[0] == 0


def test_a_fresh_database_has_the_new_tables_and_columns(client):
    with db.connect() as connection:
        assert db.table_exists(connection, "project_state_row")
        assert db.table_exists(connection, "setting")
        assert "last_activity_by" in db.columns_of(connection, "project")


def state_url(project_id):
    return f"/api/msop/projects/{project_id}/state-rows"


def test_an_assignee_adds_edits_ticks_and_deletes_a_state_row(client, world):
    p = make_project(world["ann"])
    sign_in(client, "ann")
    made = client.post(state_url(p["id"]), json=ROW)
    assert made.status_code == 201
    row = made.json()
    assert row["current_state"] == "Downtime too long" and row["position"] == 1
    assert row["achieved"] == 0 and row["achieved_on"] is None
    second = client.post(state_url(p["id"]), json={"current_state": "Second"}).json()
    assert second["position"] == 2
    saved = client.put(f"/api/msop/state-rows/{row['id']}", json={"desired_state": "Under 60 mins"})
    assert saved.status_code == 200 and saved.json()["desired_state"] == "Under 60 mins"
    assert saved.json()["current_state"] == "Downtime too long"
    ticked = client.put(f"/api/msop/state-rows/{row['id']}", json={"achieved": True}).json()
    assert ticked["achieved"] == 1 and ticked["achieved_on"] == date.today().isoformat()
    unticked = client.put(f"/api/msop/state-rows/{row['id']}", json={"achieved": False}).json()
    assert unticked["achieved"] == 0 and unticked["achieved_on"] is None
    detail = client.get(f"/api/msop/projects/{p['id']}").json()
    assert [r["id"] for r in detail["state_rows"]] == [row["id"], second["id"]]
    assert client.delete(f"/api/msop/state-rows/{second['id']}").status_code == 200
    assert len(client.get(f"/api/msop/projects/{p['id']}").json()["state_rows"]) == 1


def test_a_supervisor_who_is_not_an_assignee_may_edit_state_rows(client, world):
    p = make_project(world["ann"])
    sign_in(client, "kx")
    assert client.post(state_url(p["id"]), json=ROW).status_code == 201


def test_a_person_not_on_the_project_is_refused_on_every_state_row_write(client, world):
    p = make_project(world["ann"])
    sign_in(client, "ann")
    row = client.post(state_url(p["id"]), json=ROW).json()
    sign_in(client, "ben")
    refusal = "Only this project's assignees and supervisors can edit it"
    for response in (client.post(state_url(p["id"]), json=ROW),
                     client.put(f"/api/msop/state-rows/{row['id']}", json={"achieved": True}),
                     client.delete(f"/api/msop/state-rows/{row['id']}")):
        assert response.status_code == 403 and response.json() == {"detail": refusal}
    assert client.get(f"/api/msop/projects/{p['id']}").json()["state_rows"][0]["achieved"] == 0


def test_state_row_text_is_limited_and_a_new_row_needs_some_text(client, world):
    p = make_project(world["ann"])
    sign_in(client, "ann")
    assert client.post(state_url(p["id"]), json={}).status_code == 422
    assert client.post(state_url(p["id"]), json={"current_state": "   "}).status_code == 422
    long = client.post(state_url(p["id"]), json={"current_state": "x" * 1001})
    assert long.status_code == 422 and "1000" in long.json()["detail"]
    ok = client.post(state_url(p["id"]), json={"current_state": "x" * 1000})
    assert ok.status_code == 201


def test_a_state_row_save_on_stale_text_is_refused_with_409(client, world):
    p = make_project(world["ann"])
    sign_in(client, "ann")
    row = client.post(state_url(p["id"]), json=ROW).json()
    client.put(f"/api/msop/state-rows/{row['id']}", json={"current_state": "Newer"})
    stale = client.put(f"/api/msop/state-rows/{row['id']}", json={
        "current_state": "Mine", "base": {"current_state": "Downtime too long"}})
    assert stale.status_code == 409 and stale.json()["detail"].startswith("Someone else changed")
    assert client.get(f"/api/msop/projects/{p['id']}").json()["state_rows"][0]["current_state"] == "Newer"


def test_an_unknown_state_row_is_a_404_and_deleting_a_project_deletes_its_rows(client, world):
    p = make_project(world["ann"])
    sign_in(client, "kx")
    assert client.put("/api/msop/state-rows/999", json={"achieved": True}).status_code == 404
    client.post(state_url(p["id"]), json=ROW)
    assert client.delete(f"/api/projects/{p['id']}").status_code in (200, 204)
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM project_state_row").fetchone()[0] == 0


# --- step 3: last updated, and who ------------------------------------------------------

def test_the_project_says_who_changed_it_last_and_on_what_day(client, world):
    sign_in(client, "ann")
    made = client.post("/api/msop/projects", json={
        "name": "Fresh", "lead_id": world["ann"]["id"], "start_date": day(-1),
        "expected_end": day(30)}).json()
    detail = client.get(f"/api/msop/projects/{made['id']}").json()
    assert detail["last_updated_by"] == "Ann" and detail["last_activity_on"] == day(0)
    sign_in(client, "kx")
    client.post(f"/api/msop/projects/{made['id']}/expectations", json={"text": "A target"})
    assert client.get(f"/api/msop/projects/{made['id']}").json()["last_updated_by"] == "Sup Visor"
    sign_in(client, "ann")
    client.post(f"/api/msop/projects/{made['id']}/comments", json={"body": "hello"})
    assert client.get(f"/api/msop/projects/{made['id']}").json()["last_updated_by"] == "Ann"
    sign_in(client, "kx")
    client.post(state_url(made["id"]), json=ROW)
    assert client.get(f"/api/msop/projects/{made['id']}").json()["last_updated_by"] == "Sup Visor"


def test_a_project_nobody_touched_has_no_last_updated_name(client, world):
    p = make_project(world["ann"])      # made straight through the store: no signed-in person
    sign_in(client, "kx")
    detail = client.get(f"/api/msop/projects/{p['id']}").json()
    assert detail["last_updated_by"] is None


# --- step 3: the update standard on every project page -----------------------------------

def test_the_project_detail_carries_the_update_standard(client, world):
    p = make_project(world["ann"])
    sign_in(client, "kx")
    assert client.get(f"/api/msop/projects/{p['id']}").json()["update_standard"] == ""
    msop_store.set_setting("update_standard", "Update the timeline and targets every Friday",
                           world["kx"]["id"])
    assert client.get(f"/api/msop/projects/{p['id']}").json()["update_standard"] == \
        "Update the timeline and targets every Friday"


# --- step 3: the project page in a real browser ------------------------------------------

def test_in_a_browser_comment_links_are_safe_dom_links(tmp_path):
    from msop_browser import run_page
    out = run_page(tmp_path, ["msop_core.js"], """
      const host = document.createElement('div');
      const render = (text) => { host.replaceChildren(...window.MSOP.linkify(text)); return host; };
      const a = render('Test plan is here: https://wiki.example.test/core-ledger/test-plan. Please read.');
      const link = a.querySelector('a');
      const first = {href: link.getAttribute('href'), shown: link.firstChild.textContent,
        target: link.target, rel: link.rel, after: link.nextSibling.textContent,
        sr: link.querySelector('.msop-sr').textContent};
      const bad = ['javascript:alert(1)', '<img src=x onerror=alert(1)>', 'mail me at a@example.test',
        'www.example.test', 'data:text/html,hi', 'ftp://example.test/file'].map((t) => ({
          links: render(t).querySelectorAll('a').length, text: host.textContent, imgs: host.querySelectorAll('img').length}));
      const paren = render('see (https://example.test/a) and https://example.test/b?x=1, then');
      const hrefs = [...paren.querySelectorAll('a')].map((n) => n.getAttribute('href'));
      out = {first, bad, hrefs};
    """)
    assert out["first"] == {"href": "https://wiki.example.test/core-ledger/test-plan",
                            "shown": "https://wiki.example.test/core-ledger/test-plan",
                            "target": "_blank", "rel": "noopener noreferrer",
                            "after": ". Please read.", "sr": " (opens in a new tab)"}
    assert all(b["links"] == 0 and b["imgs"] == 0 for b in out["bad"])
    assert out["bad"][0]["text"] == "javascript:alert(1)"
    assert out["hrefs"] == ["https://example.test/a", "https://example.test/b?x=1"]


def test_in_a_browser_the_project_page_has_the_new_sections_in_order(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger")
    add_milestone(p["id"], "Branches live", day(-3))
    msop_store.create_expectation(p["id"], "Downtime is cut by half", "kx", date.today())
    msop_store.set_setting("update_standard", "Update the timeline and targets every Friday",
                           world["kx"]["id"])
    row = msop_store.create_state_row(p["id"], ROW, "kx", date.today())
    msop_store.add_comment(p["id"], world["kx"], "See https://wiki.example.test/plan.", date.today())
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(900);
      const heads = [...document.querySelectorAll('.msop-pp-card h3, .msop-pp-card strong')].map((n) => n.textContent);
      const sections = [...document.querySelectorAll('.msop-pp-main > section')].map((s) => s.className);
      const governance = q('.msop-governance').textContent;
      const updated = q('.msop-pp-updated') ? q('.msop-pp-updated').textContent : null;
      const link = q('.msop-comment .msop-comment-link');
      const stateText = [...document.querySelectorAll('.msop-state-box')].map((b) => b.textContent);
      // the timeline is labelled with the project name and has no Targets row
      q('.msop-tl-name').click(); await sleep(300);
      const labels = [...document.querySelectorAll('.msop-tl-label')].map((n) => n.textContent.trim());
      // tick the row, then add one
      q('.msop-achieved').click(); await sleep(700);
      const ticked = q('.msop-achieved').getAttribute('aria-checked');
      const summary = q('.msop-tint-state .msop-pp-card-head').textContent;
      const addRow = [...document.querySelectorAll('.msop-tint-state button')].find((b) => b.textContent === 'Add row');
      addRow.click(); await sleep(200);
      const areas = document.querySelectorAll('.msop-state-edit textarea');
      const saveDisabledEmpty = [...document.querySelectorAll('.msop-state-edit button')].find((b) => b.textContent === 'Save row').disabled;
      areas[0].value = 'Second issue'; areas[0].dispatchEvent(new Event('input', {bubbles: true}));
      [...document.querySelectorAll('.msop-state-edit button')].find((b) => b.textContent === 'Save row').click();
      await sleep(900);
      out = {heads, sections, governance, updated, href: link && link.getAttribute('href'),
             linkText: link && link.firstChild.textContent, stateText, labels, ticked, summary,
             saveDisabledEmpty, rows: document.querySelectorAll('.msop-state-row').length,
             oldFields: q('.msop-pp-main').textContent.includes('Problem statement') || q('.msop-pp-main').textContent.includes('End goal')};
    """, hash_=f"#/project/{p['id']}")
    kinds = [s.split()[-1] for s in out["sections"] if "msop-tint" in s]
    assert kinds == ["msop-tint-settings", "msop-tint-state", "msop-tint-targets",
                     "msop-tint-timeline", "msop-tint-details"]
    assert out["governance"].startswith("Update standard")
    assert "Update the timeline and targets every Friday" in out["governance"]
    assert "Change in Settings" in out["governance"]
    assert out["updated"].startswith(f"Last updated {date.today().day} {date.today():%b %Y}")   # T-083 N3
    assert out["href"] == "https://wiki.example.test/plan"
    assert out["linkText"] == "https://wiki.example.test/plan"
    assert out["stateText"][:4] == ["Downtime too long", "120 mins now", "Shorter downtime", "50% less downtime"]
    assert out["labels"][0].endswith("Core ledger") and "Targets" not in out["labels"]
    assert "Milestones" in out["labels"]
    assert out["ticked"] == "true" and "1 of 1 achieved" in out["summary"]
    assert out["saveDisabledEmpty"] is True and out["rows"] == 2
    assert out["oldFields"] is False
    assert out["heads"].count("Current and desired state") == 1
    assert "Solution requirements (Timeline)" in out["heads"] and "Project settings" in out["heads"]
    assert row["id"] > 0


# --- step 4: Settings, the lists --------------------------------------------------------

NOT_ALLOWED = "Only supervisors and the admin can change this."


@pytest.fixture
def staff(world):
    """A supervisor who is not the admin, the admin who is not a supervisor, and members."""
    return world


def as_(client, handle):
    assert sign_in(client, handle).status_code == 200


def test_the_account_list_is_open_to_everyone_signed_in_and_counts_projects(client, world):
    make_project(world["ann"], "One", account="Contoso")
    make_project(world["ann"], "Two", account="Contoso")
    make_project(world["ann"], "Three", account="Acme")
    as_(client, "ben")
    listed = client.get("/api/msop/account-list").json()
    assert [(a["name"], a["projects"], a["retired"]) for a in listed] == [
        ("Acme", 1, False), ("Contoso", 2, False)]


def test_a_supervisor_and_the_admin_add_accounts_and_a_member_cannot(client, world):
    for handle in ("kx", "root"):
        as_(client, handle)
        made = client.post("/api/msop/accounts", json={"name": f"  Bank of {handle}  "})
        assert made.status_code == 201 and made.json()["name"] == f"Bank of {handle}"
    as_(client, "ann")
    refused = client.post("/api/msop/accounts", json={"name": "Nope"})
    assert refused.status_code == 403 and refused.json() == {"detail": NOT_ALLOWED}
    assert [a["name"] for a in client.get("/api/msop/account-list").json()] == [
        "Bank of kx", "Bank of root"]


def test_account_names_are_checked(client, world):
    as_(client, "kx")
    client.post("/api/msop/accounts", json={"name": "Contoso Bank"})
    clash = client.post("/api/msop/accounts", json={"name": " CONTOSO bank "})
    assert clash.status_code == 422
    assert clash.json()["detail"] == 'An account called "CONTOSO bank" already exists.'
    assert client.post("/api/msop/accounts", json={"name": "   "}).json()["detail"] == "Enter a name."
    long = client.post("/api/msop/accounts", json={"name": "x" * 61})
    assert long.json()["detail"] == "Use 60 characters or fewer."
    assert client.post("/api/msop/accounts", json={"name": "x" * 60}).status_code == 201


def test_a_retired_name_cannot_be_reused(client, world):
    as_(client, "kx")
    made = client.post("/api/msop/accounts", json={"name": "Old Co"}).json()
    client.put(f"/api/msop/accounts/{made['id']}", json={"retired": True})
    assert client.post("/api/msop/accounts", json={"name": "old co"}).status_code == 422


def test_renaming_an_account_renames_it_on_every_project(client, world):
    p = make_project(world["ann"], "One", account="Contoso")
    as_(client, "kx")
    account = client.get("/api/msop/account-list").json()[0]
    renamed = client.put(f"/api/msop/accounts/{account['id']}", json={"name": "Contoso Group"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Contoso Group"
    assert client.get(f"/api/msop/projects/{p['id']}").json()["account"] == "Contoso Group"
    clash = client.post("/api/msop/accounts", json={"name": "Other"}).json()
    assert client.put(f"/api/msop/accounts/{clash['id']}",
                      json={"name": "contoso group"}).status_code == 422
    assert client.put("/api/msop/accounts/9999", json={"name": "x"}).status_code == 404


def test_retire_keeps_the_account_on_old_projects_and_restore_brings_it_back(client, world):
    p = make_project(world["ann"], "One", account="Contoso")
    as_(client, "kx")
    account = client.get("/api/msop/account-list").json()[0]
    retired = client.put(f"/api/msop/accounts/{account['id']}", json={"retired": True}).json()
    assert retired["retired"] is True and retired["projects"] == 1
    assert client.get(f"/api/msop/projects/{p['id']}").json()["account"] == "Contoso"
    # a new project cannot pick it; the project that has it can still save with it
    new = client.post("/api/msop/projects", json={
        "name": "New", "lead_id": world["kx"]["id"], "start_date": day(0),
        "expected_end": day(10), "account_name": "Contoso"})
    assert new.status_code == 422 and new.json()["detail"].startswith("account_name:")
    again = client.put(f"/api/msop/projects/{p['id']}", json={"account_name": "Contoso", "name": "One!"})
    assert again.status_code == 200
    client.put(f"/api/msop/accounts/{account['id']}", json={"retired": False})
    ok = client.post("/api/msop/projects", json={
        "name": "New", "lead_id": world["kx"]["id"], "start_date": day(0),
        "expected_end": day(10), "account_name": "contoso"})
    assert ok.status_code == 201


def test_accounts_in_the_list_sort_a_to_z_with_retired_ones_last(client, world):
    as_(client, "kx")
    ids = {n: client.post("/api/msop/accounts", json={"name": n}).json()["id"]
           for n in ("Zed", "Acme", "Mid")}
    client.put(f"/api/msop/accounts/{ids['Acme']}", json={"retired": True})
    assert [a["name"] for a in client.get("/api/msop/account-list").json()] == ["Mid", "Zed", "Acme"]


def test_a_project_must_pick_its_account_from_the_list(client, world):
    as_(client, "kx")
    body = {"name": "New", "lead_id": world["kx"]["id"], "start_date": day(0), "expected_end": day(10)}
    refused = client.post("/api/msop/projects", json={**body, "account_name": "Typed by hand"})
    assert refused.status_code == 422
    assert refused.json()["detail"] == "account_name: pick an account from the list"
    assert client.post("/api/msop/projects", json=body).status_code == 201   # no account is allowed
    client.post("/api/msop/accounts", json={"name": "Contoso"})
    assert client.post("/api/msop/projects", json={**body, "account_name": "CONTOSO"}).status_code == 201


def test_migration_gives_every_project_account_name_a_row_in_the_list(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    first = connection.execute("INSERT INTO account (name) VALUES ('Contoso')").lastrowid
    old_project(connection, "A", "", "", account_id=first)
    connection.commit()
    db.migrate(connection)
    row = connection.execute("SELECT * FROM account WHERE id = ?", (first,)).fetchone()
    assert row["name"] == "Contoso" and row["retired"] == 0
    assert connection.execute("SELECT account_id FROM project").fetchone()[0] == first


# templates

def test_templates_are_added_edited_and_deleted_by_staff_only(client, world):
    as_(client, "kx")
    made = client.post("/api/msop/target-templates", json={"text": "  Downtime is cut by half "})
    assert made.status_code == 201 and made.json()["text"] == "Downtime is cut by half"
    second = client.post("/api/msop/target-templates", json={"text": "Handover guide is signed off"}).json()
    listed = client.get("/api/msop/target-templates").json()
    assert [t["text"] for t in listed] == ["Downtime is cut by half", "Handover guide is signed off"]
    saved = client.put(f"/api/msop/target-templates/{second['id']}", json={"text": "Guide is signed off"})
    assert saved.json()["text"] == "Guide is signed off"
    as_(client, "ann")
    assert client.get("/api/msop/target-templates").status_code == 200
    for response in (client.post("/api/msop/target-templates", json={"text": "x"}),
                     client.put(f"/api/msop/target-templates/{second['id']}", json={"text": "x"}),
                     client.delete(f"/api/msop/target-templates/{second['id']}")):
        assert response.status_code == 403 and response.json() == {"detail": NOT_ALLOWED}
    as_(client, "root")
    assert client.delete(f"/api/msop/target-templates/{second['id']}").status_code == 200
    assert len(client.get("/api/msop/target-templates").json()) == 1


def test_template_wording_is_checked(client, world):
    as_(client, "kx")
    client.post("/api/msop/target-templates", json={"text": "No priority 1 incident"})
    dup = client.post("/api/msop/target-templates", json={"text": "no PRIORITY 1 incident"})
    assert dup.status_code == 422 and dup.json()["detail"] == "This template already exists."
    assert client.post("/api/msop/target-templates", json={"text": " "}).status_code == 422
    assert client.post("/api/msop/target-templates", json={"text": "x" * 301}).status_code == 422
    assert client.post("/api/msop/target-templates", json={"text": "x" * 300}).status_code == 201
    assert client.put("/api/msop/target-templates/999", json={"text": "x"}).status_code == 404


def test_a_target_copies_the_template_wording_and_keeps_no_link(client, world):
    p = make_project(world["ann"])
    as_(client, "kx")
    t = client.post("/api/msop/target-templates", json={"text": "Downtime is cut by half"}).json()
    added = client.post(f"/api/msop/projects/{p['id']}/expectations", json={"text": t["text"]})
    client.put(f"/api/msop/target-templates/{t['id']}", json={"text": "Changed wording"})
    texts = [e["text"] for e in client.get(f"/api/msop/projects/{p['id']}").json()["expectations"]]
    assert added.status_code == 201 and texts == ["Downtime is cut by half"]


# governance

def test_the_update_standard_is_read_by_all_and_saved_by_staff(client, world):
    as_(client, "ann")
    assert client.get("/api/msop/governance").json() == {"text": "", "updated_by": None, "updated_at": None}
    assert client.put("/api/msop/governance", json={"text": "x"}).status_code == 403
    as_(client, "kx")
    saved = client.put("/api/msop/governance", json={"text": "Update the timeline and targets every Friday"})
    assert saved.status_code == 200
    body = client.get("/api/msop/governance").json()
    assert body["text"] == "Update the timeline and targets every Friday"
    assert body["updated_by"] == "Sup Visor" and body["updated_at"]
    assert client.put("/api/msop/governance", json={"text": "x" * 201}).status_code == 422
    assert client.put("/api/msop/governance", json={"text": ""}).status_code == 200
    assert client.get("/api/msop/governance").json()["text"] == ""


# labels

def test_labels_default_to_the_fixed_names_and_can_be_renamed_and_reset(client, world):
    as_(client, "ann")
    body = client.get("/api/msop/labels").json()
    assert [(s["key"], s["text"], s["default"]) for s in body["statuses"]] == [
        ("not_started", "Not started", "Not started"), ("active", "Active", "Active"),
        ("delayed", "Delayed", "Delayed"), ("completed", "Completed", "Completed"),
        ("cancelled", "Cancelled", "Cancelled")]
    assert [(a["key"], a["text"]) for a in body["assessments"]] == [
        ("met", "Met"), ("not_met", "Not met"), ("not_assessed", "Not assessed")]
    assert all(row["meaning"] for row in body["statuses"] + body["assessments"])
    assert client.put("/api/msop/labels", json={"statuses": {"delayed": "x"}}).status_code == 403
    as_(client, "kx")
    saved = client.put("/api/msop/labels", json={"statuses": {"delayed": " Behind schedule "},
                                                 "assessments": {"met": "Achieved"}})
    assert saved.status_code == 200
    again = {s["key"]: s["text"] for s in client.get("/api/msop/labels").json()["statuses"]}
    assert again["delayed"] == "Behind schedule" and again["active"] == "Active"
    client.put("/api/msop/labels", json={"statuses": {"delayed": "Delayed"}})
    with db.connect() as connection:       # a name equal to its default leaves no row
        assert connection.execute("SELECT COUNT(*) FROM label WHERE kind = 'status'").fetchone()[0] == 0


def test_label_names_are_checked(client, world):
    as_(client, "kx")
    twice = client.put("/api/msop/labels", json={"statuses": {"delayed": "Active"}})
    assert twice.status_code == 422
    assert twice.json()["detail"] == "Active is used twice. Each status needs its own name."
    swap = client.put("/api/msop/labels", json={"statuses": {"delayed": "Active", "active": "Delayed"}})
    assert swap.status_code == 422      # T-083 QS1: no swaps
    reuse = client.put("/api/msop/labels", json={"assessments": {"met": "Not met"}})
    assert reuse.json()["detail"] == "Not met is used twice. Each assessment needs its own name."
    assert client.put("/api/msop/labels", json={"statuses": {"delayed": " "}}).json()["detail"] == \
        "Enter a name for Delayed."
    assert client.put("/api/msop/labels", json={"statuses": {"delayed": "x" * 25}}).json()["detail"] == \
        "Use 24 characters or fewer."
    assert client.put("/api/msop/labels", json={"statuses": {"nonsense": "x"}}).status_code == 422


def test_a_renamed_status_shows_in_the_csv_but_the_rules_and_keys_do_not_change(client, world):
    p = make_project(world["ann"], "Late one", start=-60, end=-5)
    as_(client, "kx")
    client.put("/api/msop/labels", json={"statuses": {"delayed": "Behind schedule"},
                                         "assessments": {"met": "Achieved"}})
    csv_text = client.get("/api/msop/overview.csv").text
    assert "Behind schedule" in csv_text and "Delayed" not in csv_text
    overview = client.get("/api/msop/overview").json()
    assert overview["groups"][0]["status"] == "delayed"
    assert overview["stats"]["delayed"] == 1
    msop_store.create_expectation(p["id"], "Aim", "kx", date.today())
    row = client.get("/api/msop/expectations.csv").text
    assert "Behind schedule" in row and "Not assessed" in row


def test_no_label_or_setting_write_route_is_open_to_a_member(client, world):
    as_(client, "ann")
    account = None
    as_(client, "kx")
    account = client.post("/api/msop/accounts", json={"name": "Contoso"}).json()
    as_(client, "ann")
    for method, url, body in (("PUT", f"/api/msop/accounts/{account['id']}", {"name": "x"}),
                              ("PUT", "/api/msop/labels", {}), ("PUT", "/api/msop/governance", {"text": ""}),
                              ("POST", "/api/msop/accounts", {"name": "x"})):
        response = client.request(method, url, json=body)
        assert response.status_code == 403 and response.json() == {"detail": NOT_ALLOWED}, url


# --- step 4: Settings in a real browser --------------------------------------------------

def test_in_a_browser_settings_tabs_follow_the_role(client, world, tmp_path):
    out_admin = drive_app(tmp_path / "a", "root", PASSWORD, """
      await sleep(600);
      const side = [...document.querySelectorAll('.msop-nav')].map((a) => a.textContent);
      location.hash = '#/settings'; await sleep(1200);
      const tabs = [...document.querySelectorAll('[role=tab]')].map((b) => b.textContent);
      const selected = document.querySelector('[role=tab][aria-selected=true]').textContent;
      location.hash = '#/people'; await sleep(1200);
      out = {side, tabs, selected, redirected: location.hash};
    """)
    assert "Settings" in out_admin["side"] and "People" not in out_admin["side"]
    assert out_admin["tabs"] == ["People", "Accounts", "Templates", "Governance", "Labels"]
    assert out_admin["selected"] == "People" and out_admin["redirected"] == "#/settings/people"
    out_sup = drive_app(tmp_path / "s", "kx", PASSWORD, """
      await sleep(600);
      location.hash = '#/settings'; await sleep(1200);
      out = {tabs: [...document.querySelectorAll('[role=tab]')].map((b) => b.textContent),
             selected: document.querySelector('[role=tab][aria-selected=true]').textContent};
    """)
    assert out_sup["tabs"] == ["Accounts", "Templates", "Governance", "Labels"]
    assert out_sup["selected"] == "Accounts"


def test_in_a_browser_a_member_sees_no_settings_and_a_typed_address_makes_no_request(client, world, tmp_path):
    out = drive_app(tmp_path, "ann", PASSWORD, """
      await sleep(600);
      const side = [...document.querySelectorAll('.msop-nav')].map((a) => a.textContent);
      const seen = [];
      const original = window.fetch;
      window.fetch = (...args) => { seen.push(String(args[0])); return original(...args); };
      location.hash = '#/settings/accounts'; await sleep(1200);
      out = {side, seen: seen.filter((u) => u.includes('settings') || u.includes('account') || u.includes('labels')),
             text: document.querySelector('.msop-locked').textContent};
    """)
    assert "Settings" not in out["side"]
    assert out["text"] == "Settings are for supervisors and the admin."
    assert out["seen"] == []


def test_in_a_browser_accounts_are_added_renamed_retired_and_a_label_rename_shows_everywhere(client, world, tmp_path):
    make_project(world["ann"], "Core ledger", account="Contoso")
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      const btn = (t) => [...document.querySelectorAll('button')].find((b) => b.textContent === t);
      await sleep(600);
      location.hash = '#/settings/accounts'; await sleep(1200);
      q('#msop-new-account').value = 'contoso'; btn('Add account').click(); await sleep(700);
      const dupe = q('#msop-new-account-error').textContent;
      q('#msop-new-account').value = 'Fabrikam'; btn('Add account').click(); await sleep(900);
      const nameOf = (r) => r.cells[0].querySelector('.msop-acct-name > span:last-child').textContent;   // the circle's initials are not the name (decision 029)
      const rows = [...document.querySelectorAll('.msop-tabpanel tbody tr')].map((r) => nameOf(r) + '|' + r.cells[1].textContent + '|' + r.cells[2].textContent);
      btn('Retire').click(); await sleep(300);
      const dialog = q('.msop-dialog h3').textContent;
      [...document.querySelectorAll('.msop-dialog button')].find((b) => b.textContent === 'Retire account').click();
      await sleep(900);
      const after = [...document.querySelectorAll('.msop-tabpanel tbody tr')].map((r) => nameOf(r) + '|' + r.cells[2].textContent);
      // labels
      location.hash = '#/settings/labels'; await sleep(1200);
      const delayedBox = q('input[aria-label="Shown as, for Delayed"]');
      const saveDisabled = btn('Save labels').disabled;
      delayedBox.value = 'Behind schedule'; delayedBox.dispatchEvent(new Event('input', {bubbles: true}));
      const enabled = !btn('Save labels').disabled;
      btn('Save labels').click(); await sleep(1500);
      location.hash = '#/gantt'; await sleep(1500);
      const legend = [...document.querySelectorAll('.msop-g-legend li')].map((li) => li.textContent);
      out = {dupe, rows, dialog, after, saveDisabled, enabled, legend};
    """)
    assert out["dupe"] == 'Error: An account called "contoso" already exists.'
    assert out["rows"] == ["Contoso|1|In use", "Fabrikam|0|In use"]
    assert out["dialog"] == "Retire Contoso?"
    assert out["after"] == ["Fabrikam|In use", "Contoso|Retired"]
    assert out["saveDisabled"] is True and out["enabled"] is True
    assert "Behind schedule" in out["legend"] and "Delayed" not in out["legend"]


def test_in_a_browser_add_from_template_adds_a_target_for_a_supervisor_only(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger")
    msop_store.create_template("Downtime is cut by half")
    out = drive_app(tmp_path / "k", "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(900);
      const trigger = [...document.querySelectorAll('button')].filter((b) => b.textContent === 'Add from template').pop();  // the targets one is last (the state section has its own)
      trigger.click(); await sleep(500);
      const items = [...document.querySelectorAll('[role=menuitem]')].map((b) => b.textContent);
      q('[role=menuitem]').click(); await sleep(1200);
      const dialog = q('.msop-dialog h3') ? q('.msop-dialog h3').textContent : null;
      const filled = q('.msop-dialog textarea') ? q('.msop-dialog textarea').value : null;
      out = {items, dialog, filled};
    """, hash_=f"#/project/{p['id']}")
    assert out["items"] == ["Downtime is cut by half"]
    assert out["dialog"] == "Edit target" and out["filled"] == "Downtime is cut by half"
    sign_in(client, "kx")
    assert [e["text"] for e in client.get(f"/api/msop/projects/{p['id']}").json()["expectations"]] == \
        ["Downtime is cut by half"]
    out2 = drive_app(tmp_path / "m", "ann", PASSWORD, """
      await sleep(900);
      const trigger = [...document.querySelectorAll('button')].filter((b) => b.textContent === 'Add from template').pop();  // the targets one is last (the state section has its own)
      out = {disabled: trigger.disabled, tip: trigger.title};
    """, hash_=f"#/project/{p['id']}")
    assert out2 == {"disabled": True, "tip": "Only a supervisor can edit targets"}


# --- step 5: live editing over /ws --------------------------------------------------------

from app import msop_routes

ANN = {"id": 7, "handle": "ann", "display_name": "Ann"}
STAMP = "2026-12-12T10:00:00+00:00"


def test_a_project_write_is_announced_as_a_project_change_with_no_data():
    message = msop_routes.live_message("POST", "/api/msop/projects/5/comments", ANN, 5, STAMP)
    assert message == {"type": "changed", "scope": "msop", "kind": "project", "project_id": 5,
                       "by": "Ann", "by_id": 7, "at": STAMP}


def test_other_writes_are_named_by_kind():
    kinds = {
        ("PUT", "/api/msop/accounts/3"): ("settings", "accounts"),
        ("POST", "/api/msop/accounts"): ("settings", "accounts"),
        ("POST", "/api/msop/target-templates"): ("settings", "templates"),
        ("DELETE", "/api/msop/target-templates/2"): ("settings", "templates"),
        ("PUT", "/api/msop/governance"): ("settings", "governance"),
        ("PUT", "/api/msop/labels"): ("settings", "labels"),
        ("PUT", "/api/msop/people/4"): ("people", None),
        ("POST", "/api/msop/people"): ("people", None),
        ("DELETE", "/api/projects/5"): ("deleted", None),
        ("POST", "/api/msop/projects"): ("created", None),
    }
    for (method, path), (kind, which) in kinds.items():
        message = live_for(method, path)
        assert message["kind"] == kind, path
        assert message.get("list") == which, path


def live_for(method, path, project_id=None):
    return msop_routes.live_message(method, path, ANN, project_id, STAMP)


def test_what_nobody_else_needs_to_hear_is_not_announced():
    assert live_for("GET", "/api/msop/projects/5") is None
    assert live_for("POST", "/api/msop/session") is None
    assert live_for("DELETE", "/api/msop/session") is None
    assert live_for("PUT", "/api/msop/me/password") is None
    assert live_for("POST", "/api/msop/alerts/3/read") is None
    assert live_for("PUT", "/api/msop/projects/5", project_id=5)["project_id"] == 5


def open_socket(client):
    socket = client.websocket_connect("/ws")
    return socket


def next_change(socket):
    for _ in range(20):
        message = socket.receive_json()
        if message.get("type") == "changed" and message.get("scope") == "msop":
            return message
    raise AssertionError("no change was announced")


def test_a_save_reaches_every_open_page_and_carries_no_text(client, world):
    p = make_project(world["ann"], "Core ledger")
    as_(client, "kx")
    with client.websocket_connect("/ws") as socket:
        as_(client, "ann")
        client.post(f"/api/msop/projects/{p['id']}/comments", json={"body": "a private remark"})
        message = next_change(socket)
        assert message["kind"] == "project" and message["project_id"] == p["id"]
        assert message["by"] == "Ann" and message["by_id"] == world["ann"]["id"]
        assert "private" not in str(message)
        row = client.post(f"/api/msop/projects/{p['id']}/state-rows", json={"current_state": "x"}).json()
        assert next_change(socket)["project_id"] == p["id"]
        client.delete(f"/api/msop/state-rows/{row['id']}")
        assert next_change(socket)["project_id"] == p["id"]
        as_(client, "kx")
        client.put("/api/msop/governance", json={"text": "Update every Friday"})
        change = next_change(socket)
        assert change["kind"] == "settings" and change["list"] == "governance"
        client.delete(f"/api/projects/{p['id']}")
        assert next_change(socket)["kind"] == "deleted"


def test_a_refused_write_is_not_announced(client, world):
    p = make_project(world["ann"], "Core ledger")
    as_(client, "kx")
    with client.websocket_connect("/ws") as socket:
        as_(client, "ben")
        assert client.post(f"/api/msop/projects/{p['id']}/comments", json={"body": "x"}).status_code == 403
        as_(client, "ann")
        client.post(f"/api/msop/projects/{p['id']}/comments", json={"body": "real"})
        assert next_change(socket)["by"] == "Ann"      # the first change heard is the real one


def test_a_page_with_no_session_gets_no_socket(client, world):
    from starlette.websockets import WebSocketDisconnect
    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect) as refused:      # T-083 N11: closed 1008, not any error
        with client.websocket_connect("/ws") as socket:
            socket.receive_json()
    assert refused.value.code == 1008


def test_the_message_names_the_page_that_made_the_write_so_it_can_skip_its_own_echo():
    message = msop_routes.live_message("PUT", "/api/msop/projects/5", ANN, 5, STAMP, "page-ab12")
    assert message["client"] == msop_routes.echo_tag("page-ab12") != "page-ab12"    # T-083 N9
    assert "client" not in msop_routes.live_message("PUT", "/api/msop/projects/5", ANN, 5, STAMP)
    assert "client" not in msop_routes.live_message("PUT", "/api/msop/projects/5", ANN, 5, STAMP, "<x>")
    assert "client" not in msop_routes.live_message("PUT", "/api/msop/projects/5", ANN, 5, STAMP, "a" * 41)


def test_a_header_sent_with_a_write_reaches_the_message(client, world):
    p = make_project(world["ann"], "Core ledger")
    as_(client, "kx")
    with client.websocket_connect("/ws") as socket:
        client.post(f"/api/msop/projects/{p['id']}/comments", json={"body": "hi"},
                    headers={"X-MSOP-Client": "page-ab12"})
        assert next_change(socket)["client"] == msop_routes.echo_tag("page-ab12")


def test_in_a_browser_another_save_refreshes_the_page_and_never_overwrites_a_form(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger")
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      const btn = (t) => [...document.querySelectorAll('button')].find((b) => b.textContent === t);
      const other = (path, method, body) => fetch(path, {method, body: JSON.stringify(body),
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'}});
      await sleep(1500);
      // 1. nothing in use: a comment from another page appears with no reload
      const before = document.querySelectorAll('.msop-comment').length;
      await other('/api/msop/projects/%(id)d/comments', 'POST', {body: 'From the other page'});
      await sleep(1800);
      const after = [...document.querySelectorAll('.msop-comment')].map((c) => c.textContent);
      const toast = q('#msop-message') ? q('#msop-message').textContent : null;
      // 2. my own save is not announced back to me as someone else's change
      const own = await fetch('/api/msop/projects/%(id)d/comments', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': window.MSOP.clientId},
        body: JSON.stringify({body: 'My own'})});
      await sleep(1500);
      const noticeAfterOwn = !!q('.msop-live-notice');
      // 3. a row being typed in is left alone, and a notice appears
      btn('Add row').click(); await sleep(200);
      const area = q('.msop-state-edit textarea');
      area.value = 'Half typed sentence'; area.dispatchEvent(new Event('input', {bubbles: true}));
      await other('/api/msop/projects/%(id)d', 'PUT', {blocked_reason: 'Waiting on the vendor'});
      await sleep(1800);
      const notice = q('.msop-live-notice') ? q('.msop-live-notice').textContent : null;
      const kept = q('.msop-state-edit textarea') ? q('.msop-state-edit textarea').value : null;
      const blockedNow = q('.msop-pp-main').textContent.includes('Waiting on the vendor');
      // 4. Load their version drops the typing and shows the change
      btn('Load their version').click(); await sleep(1500);
      out = {before, after, toast, noticeAfterOwn, notice, kept, blockedNow,
             editorGone: !q('.msop-state-edit'),
             blockedAfter: q('.msop-pp-main').textContent.includes('Waiting on the vendor')};
    """ % {"id": p["id"]}, hash_=f"#/project/{p['id']}")
    assert out["before"] == 0 and len(out["after"]) == 1 and "From the other page" in out["after"][0]
    assert out["toast"] == "Updated by you in another tab."
    assert out["noticeAfterOwn"] is False
    assert out["notice"].startswith("This project was changed by you in another tab.")
    assert "Keep editing" in out["notice"] and "Load their version" in out["notice"]
    assert out["kept"] == "Half typed sentence" and out["blockedNow"] is False
    assert out["editorGone"] is True and out["blockedAfter"] is True


def test_in_a_browser_the_status_screen_and_the_sidebar_follow_a_change_by_someone_else(client, world, tmp_path):
    make_project(world["ann"], "Core ledger")
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(1500);
      const before = [...document.querySelectorAll('.msop-tile-name')].map((n) => n.textContent);
      const added = await fetch('/api/msop/projects', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'},
        body: JSON.stringify({name: 'Fresh project', lead_id: %(lead)d, start_date: '%(start)s',
                              expected_end: '%(end)s'})});
      await sleep(2200);
      out = {before, after: [...document.querySelectorAll('.msop-tile-name')].map((n) => n.textContent),
             side: [...document.querySelectorAll('.msop-side-project')].map((n) => n.textContent),
             status: added.status};
    """ % {"lead": world["kx"]["id"], "start": day(0), "end": day(20)})
    assert out["status"] == 201 and out["before"] == ["Core ledger"]
    assert sorted(out["after"]) == ["Core ledger", "Fresh project"]
    assert "Fresh project" in out["side"]


def test_the_live_files_keep_the_house_rules():
    live = js("msop_live.js")
    for banned in ("inner" + "HTML", "outerHTML", "insertAdjacentHTML", "eval(", "new Function"):
        assert banned not in live
    assert "Live updates paused. Reconnecting." in js("msop_shell.js")
    assert "1008" in live and "Math.min(retry * 2, 30000)" in live
    assert "This project was changed by" in js("msop_project.js")
    assert "Keep editing" in live and "Load their version" in live
