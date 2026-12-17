"""T-085: decision 024 (quick changes from the 10 Dec review). Fake people only."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_routes, msop_schema, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
NOT_ALLOWED = "Only supervisors and the admin can change this."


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
            "ann": make_person("ann", "Ann"), "ben": make_person("ben", "Ben"),
            "cid": make_person("cid", "Cid")}


def as_(client, handle):
    client.delete("/api/msop/session")
    assert sign_in(client, handle).status_code == 200


def project_with(world, *members):
    """A project led by ann; the given people are added as implementers."""
    p = msop_store.create_project("Core ledger", world["ann"]["id"], day(-30), day(30),
                                  account_name="", at=date.today())
    assignments = [{"person_id": world["ann"]["id"], "role": "lead"}] + [
        {"person_id": world[m]["id"], "role": "implementer"} for m in members]
    msop_store.replace_assignments(p["id"], assignments, date.today()) \
        if hasattr(msop_store, "replace_assignments") else None
    return p


# --- state row templates ------------------------------------------------------------------

BOXES = {"current_state": "Manual month-end close", "negative_effects": "Three days lost",
         "desired_state": "Close in one day", "business_outcomes": "Earlier reports"}
URL = "/api/msop/state-row-templates"


def test_state_row_templates_are_added_edited_and_deleted_by_staff_only(client, world):
    as_(client, "kx")
    made = client.post(URL, json={**BOXES, "current_state": "  Manual month-end close "})
    assert made.status_code == 201 and made.json()["current_state"] == "Manual month-end close"
    second = client.post(URL, json={"current_state": "Paper forms"}).json()
    listed = client.get(URL).json()
    assert [t["current_state"] for t in listed] == ["Manual month-end close", "Paper forms"]
    assert set(listed[0]) == {"id", "current_state", "negative_effects", "desired_state",
                              "business_outcomes"}
    saved = client.put(f"{URL}/{second['id']}", json={"current_state": "Paper forms",
                                                      "desired_state": "Online forms"})
    assert saved.status_code == 200 and saved.json()["desired_state"] == "Online forms"
    as_(client, "ann")
    assert client.get(URL).status_code == 200
    for response in (client.post(URL, json={"current_state": "x"}),
                     client.put(f"{URL}/{second['id']}", json={"current_state": "x"}),
                     client.delete(f"{URL}/{second['id']}")):
        assert response.status_code == 403 and response.json() == {"detail": NOT_ALLOWED}
    as_(client, "root")
    assert client.delete(f"{URL}/{second['id']}").status_code == 200
    assert len(client.get(URL).json()) == 1
    assert client.delete(f"{URL}/{second['id']}").status_code == 404


def test_a_state_row_template_needs_a_box_and_each_box_is_limited(client, world):
    as_(client, "kx")
    assert client.post(URL, json={}).status_code == 422
    assert client.post(URL, json={"desired_state": "  "}).status_code == 422
    assert client.post(URL, json={"current_state": "x" * 1001}).status_code == 422
    made = client.post(URL, json={"current_state": "x" * 1000})
    assert made.status_code == 201
    assert client.put(f"{URL}/{made.json()['id']}", json={}).status_code == 422
    assert client.put(f"{URL}/999", json={"current_state": "x"}).status_code == 404


def test_editing_a_state_row_template_from_a_stale_copy_is_a_409(client, world):
    as_(client, "kx")
    t = client.post(URL, json=BOXES).json()
    client.put(f"{URL}/{t['id']}", json={**BOXES, "desired_state": "Close in two hours"})
    stale = client.put(f"{URL}/{t['id']}", json={**BOXES, "business_outcomes": "Other",
                                                   "base": BOXES})
    assert stale.status_code == 409 and stale.json()["detail"] == msop_store.STALE_MESSAGE
    fresh = client.put(f"{URL}/{t['id']}", json={**BOXES, "business_outcomes": "Other",
                                                   "base": {**BOXES, "desired_state": "Close in two hours"}})
    assert fresh.status_code == 200 and fresh.json()["business_outcomes"] == "Other"


def test_a_state_row_copies_the_template_and_keeps_no_link(client, world):
    p = project_with(world)
    as_(client, "kx")
    t = client.post(URL, json=BOXES).json()
    added = client.post(f"/api/msop/projects/{p['id']}/state-rows",
                        json={k: t[k] for k in BOXES})
    client.put(f"{URL}/{t['id']}", json={"current_state": "Changed"})
    rows = client.get(f"/api/msop/projects/{p['id']}").json()["state_rows"]
    assert added.status_code == 201 and rows[0]["current_state"] == "Manual month-end close"


def test_the_migration_adds_the_state_row_template_table_to_an_older_database(tmp_path):
    db.set_db_path(str(tmp_path / "old.db"))
    try:
        db.init_db()
        with db.connect() as connection:
            connection.execute("DROP TABLE state_row_template")
            connection.execute("DROP TABLE target_template")
            assert not db.table_exists(connection, "state_row_template")
            db.migrate(connection)
            assert db.table_exists(connection, "state_row_template")
            assert db.table_exists(connection, "target_template")
            db.migrate(connection)   # idempotent
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_state_row_template_writes_are_announced_as_a_templates_change():
    message = msop_routes.live_message("POST", URL, {"id": 7, "handle": "ann", "display_name": "Ann"},
                                       None, "2026-12-12T10:00:00+00:00")
    assert message["kind"] == "settings" and message["list"] == "templates"


# --- comment edit and delete --------------------------------------------------------------

def comments_url(pid):
    return f"/api/msop/projects/{pid}/comments"


def post_comment(client, pid, body="Kickoff done"):
    response = client.post(comments_url(pid), json={"body": body})
    assert response.status_code == 201
    return response.json()


def test_the_author_edits_their_own_comment_and_it_shows_as_edited(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    c = post_comment(client, p["id"], "Server redy")
    assert c["edited_at"] is None
    saved = client.put(f"/api/msop/comments/{c['id']}", json={"body": "  Server ready ",
                                                              "base": "Server redy"})
    assert saved.status_code == 200
    assert saved.json()["body"] == "Server ready" and saved.json()["edited_at"]
    listed = client.get(comments_url(p["id"])).json()
    assert [(x["body"], bool(x["edited_at"])) for x in listed] == [("Server ready", True)]
    assert listed[0]["created_at"] == c["created_at"] and listed[0]["author"] == "Ben"


def test_nobody_else_edits_a_comment_not_even_a_supervisor(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    c = post_comment(client, p["id"])
    for handle in ("ann", "kx", "root", "cid"):
        as_(client, handle)
        response = client.put(f"/api/msop/comments/{c['id']}", json={"body": "Changed"})
        assert response.status_code == 403, handle
    assert client.get(comments_url(p["id"])).json()[0]["body"] == "Kickoff done"


def test_an_edit_is_checked_like_a_new_comment(client, world):
    p = project_with(world)
    as_(client, "ann")
    c = post_comment(client, p["id"])
    assert client.put(f"/api/msop/comments/{c['id']}", json={"body": " "}).status_code == 422
    assert client.put(f"/api/msop/comments/{c['id']}", json={}).status_code == 422
    assert client.put(f"/api/msop/comments/{c['id']}",
                      json={"body": "x" * 4001}).status_code == 422
    assert client.put("/api/msop/comments/999", json={"body": "x"}).status_code == 404


def test_a_stale_edit_is_a_409_and_changes_nothing(client, world):
    p = project_with(world)
    as_(client, "ann")
    c = post_comment(client, p["id"], "First")
    client.put(f"/api/msop/comments/{c['id']}", json={"body": "Second"})
    stale = client.put(f"/api/msop/comments/{c['id']}", json={"body": "Third", "base": "First"})
    assert stale.status_code == 409 and stale.json()["detail"] == msop_store.STALE_MESSAGE
    assert client.get(comments_url(p["id"])).json()[0]["body"] == "Second"


def test_the_author_deletes_their_own_comment_and_it_disappears(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    c = post_comment(client, p["id"], "Wrong thread")
    assert client.delete(f"/api/msop/comments/{c['id']}").status_code == 200
    assert client.get(comments_url(p["id"])).json() == []
    assert client.delete(f"/api/msop/comments/{c['id']}").status_code == 404


def test_a_supervisor_deletes_anyones_comment_but_a_member_cannot(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    mine = post_comment(client, p["id"], "Ben's note")
    as_(client, "ann")
    for handle in ("ann", "cid", "root"):
        as_(client, handle)
        assert client.delete(f"/api/msop/comments/{mine['id']}").status_code == 403, handle
    as_(client, "kx")
    assert client.delete(f"/api/msop/comments/{mine['id']}").status_code == 200
    assert client.get(comments_url(p["id"])).json() == []


def test_the_change_history_keeps_the_edit_and_the_delete(client, world):
    p = project_with(world)
    as_(client, "ann")
    c = post_comment(client, p["id"], "Before")
    client.put(f"/api/msop/comments/{c['id']}", json={"body": "After"})
    as_(client, "kx")
    client.delete(f"/api/msop/comments/{c['id']}")
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT field, old_value, new_value, author FROM item_version"
            " WHERE entity = 'project' AND entity_id = ? AND field LIKE 'comment:%' ORDER BY id",
            (p["id"],)).fetchall()
    assert [tuple(r) for r in rows] == [
        (f"comment:{c['id']}:edited", "Before", "After", "ann"),
        (f"comment:{c['id']}:deleted", "After", "", "kx")]


def test_a_demoted_supervisor_can_no_longer_delete_someone_elses_comment(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    c = post_comment(client, p["id"], "Ben's note")
    as_(client, "kx")
    msop_store.change_person(world["kx"]["id"], is_manager=False)
    assert client.delete(f"/api/msop/comments/{c['id']}").status_code == 403
    assert len(client.get(comments_url(p["id"])).json()) == 1


def test_a_disabled_author_cannot_edit_their_comment(client, world):
    p = project_with(world, "ben")
    as_(client, "ben")
    c = post_comment(client, p["id"], "Before")
    msop_store.set_disabled(world["ben"]["id"], True)
    assert client.put(f"/api/msop/comments/{c['id']}", json={"body": "After"}).status_code == 401
    msop_store.set_disabled(world["ben"]["id"], False)
    as_(client, "ben")
    assert client.get(comments_url(p["id"])).json()[0]["body"] == "Before"


def test_editing_a_deleted_comment_is_a_404(client, world):
    p = project_with(world)
    as_(client, "ann")
    c = post_comment(client, p["id"])
    assert client.delete(f"/api/msop/comments/{c['id']}").status_code == 200
    assert client.put(f"/api/msop/comments/{c['id']}",
                      json={"body": "Too late", "base": "Kickoff done"}).status_code == 404


def test_signed_out_cannot_edit_or_delete(client, world):
    assert client.put("/api/msop/comments/1", json={"body": "x"}).status_code == 401
    assert client.delete("/api/msop/comments/1").status_code == 401


def test_a_comment_edit_or_delete_is_announced_as_a_change_to_its_project(client, world):
    p = project_with(world)
    as_(client, "ann")
    c = post_comment(client, p["id"])
    for method in ("PUT", "DELETE"):
        assert msop_routes.live_project_id(method, f"/api/msop/comments/{c['id']}") == p["id"]
    assert msop_routes.live_project_id("PUT", "/api/msop/comments/999") is None


def test_the_migration_adds_edited_at_to_an_older_comment_table(tmp_path):
    db.set_db_path(str(tmp_path / "old.db"))
    try:
        db.init_db()
        with db.connect() as connection:
            connection.execute("ALTER TABLE comment DROP COLUMN edited_at")
            assert "edited_at" not in db.columns_of(connection, "comment")
            db.migrate(connection)
            assert "edited_at" in db.columns_of(connection, "comment")
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


# --- the screens, pinned by source (no node here for the page) ----------------------------

def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_the_settings_tab_is_named_templates_and_calls_both_lists():
    text = js("msop_settings.js")
    assert '{ key: "templates", label: "Templates" }' in text
    assert "/api/msop/state-row-templates" in text and "/api/msop/target-templates" in text
    assert "State row templates" in text and "Target templates" in text
    assert "innerHTML" not in text


def test_the_state_section_offers_add_from_template():
    text = js("msop_project.js")
    assert "/api/msop/state-row-templates" in text
    assert "innerHTML" not in text


def test_the_comments_panel_shows_edited_and_calls_edit_and_delete():
    text = js("msop_project.js")
    assert "(edited)" in text
    assert "/api/msop/comments/" in text
    assert "innerHTML" not in text


def test_the_active_tile_has_a_green_top_bar_like_the_delayed_one():
    overview = js("msop_overview.js")
    assert re.search(r'p\.status === "active"[^\n]*msop-band-active', overview)
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert re.search(r"\.msop-band-active\s*\{[^}]*background:\s*#0f766e", css)
    assert ".msop-tile-active" in css       # the same room for the bar as a Delayed tile


def test_every_stats_number_is_black():
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert ".msop-stat-n.msop-green" not in css and ".msop-stat-n.msop-red" not in css
    body = js("msop_overview.js")
    paint = body[body.index("function paintStats"):body.index("window.MSOP.paintStats")]
    assert "green" not in paint and "red" not in paint


def test_the_weekly_gridlines_on_the_project_timeline_sit_behind_the_bars():
    """The white lines seen across the bars were the faint weekly lines, drawn in an
    overlay after the rows. They are now drawn first, and only the Today line is on top."""
    text = js("msop_project.js")
    block = text[text.index('el("div", { class: `msop-tl msop-tl-s-'):]
    weeks_at = block.index("weeks, monthLines)")
    rows_at = block.index("rows.map(")
    today_at = block.index("todayLine)")
    assert weeks_at < rows_at < today_at
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert re.search(r"\.msop-tl-overlay-top\s*\{[^}]*z-index", css)


def test_a_gantt_segment_has_one_thin_boundary_and_none_is_drawn_over_a_bar():
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert "border-right: 1px solid #fff" in css      # one 1 px line per deadline change
    # Decision 028: the table grid is one layer, and it is behind the bars, never over them.
    grid = css.split(".msop-g-grid {")[1].split("}")[0]
    assert "z-index: 0" in grid and "pointer-events: none" in grid


def test_the_state_row_template_help_says_anyone_who_can_edit_a_project_can_add_one():
    """T-099 N4: any assignee can add a state row from a template; target templates stay
    supervisor only and keep their wording."""
    text = js("msop_settings.js")
    state_help = text[text.index("A state row template holds"):][:400]
    assert "Anyone who can edit a project can add one in one step." in state_help
    assert "A supervisor can add one to a project in one step." in text      # the target wording stays
    assert text.count("A supervisor can add one to a project in one step.") == 1


# --- in a browser (skipped where there is none) -------------------------------------------

from msop_browser import drive_app
from msop_helpers import PASSWORD


def test_in_a_browser_a_comment_is_edited_and_deleted_and_a_row_added_from_a_template(client, world, tmp_path):
    p = project_with(world)
    msop_store.add_comment(p["id"], world["ann"], "Server redy", at=date.today())
    msop_store.add_comment(p["id"], world["kx"], "Supervisor note", at=date.today())
    msop_store.create_state_row_template(BOXES)
    out = drive_app(tmp_path, "ann", PASSWORD, """
      const q = (s) => document.querySelector(s);
      const qa = (s) => [...document.querySelectorAll(s)];
      const byText = (s, t) => qa(s).find((n) => n.textContent.trim() === t);
      await sleep(1500);
      const result = {};
      const mine = qa('.msop-comment')[0], theirs = qa('.msop-comment')[1];
      result.theirButtons = [...theirs.querySelectorAll('button')].map((b) => b.textContent);
      mine.querySelector('button[aria-label="Edit your comment"]').click();
      const box = mine.querySelector('textarea');
      box.value = 'Server ready';
      byText('.msop-comment button', 'Save').click();
      await sleep(800);
      result.after = qa('.msop-comment')[0].textContent;
      qa('.msop-comment')[0].querySelector('button[aria-label="Delete your comment"]').click();
      await sleep(200);
      byText('.msop-overlay button', 'Delete comment').click();
      await sleep(900);
      result.left = qa('.msop-comment').map((n) => n.textContent.slice(0, 20));
      byText('button', 'Add from template').click();
      await sleep(600);
      q('.msop-menu [role=menuitem]').click();
      await sleep(1200);
      result.editing = qa('.msop-state-edit textarea').map((t) => t.value);
      out = result;
    """, hash_=f"#/project/{p['id']}")
    assert out["theirButtons"] == []
    assert "Server ready" in out["after"] and "(edited)" in out["after"]
    assert len(out["left"]) == 1 and out["left"][0].startswith("Sup Visor")
    assert out["editing"] == list(BOXES.values())
