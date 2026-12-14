"""T-084: the T-083 findings. Fake people only."""

from msop_browser import run_page


def test_i1_a_burst_refreshes_a_page_when_any_message_in_it_affects_the_page(tmp_path):
    out = run_page(tmp_path, ["msop_core.js", "msop_live.js"], """
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const calls = [];
      window.MSOP.say = () => {};
      window.MSOP.live.set({
        affects: (m) => m.kind === 'reconnect' || m.project_id === 5,
        inUse: () => false,
        refresh: async () => { calls.push('refresh'); } });
      const msg = (kind, project_id, by) => ({type: 'changed', scope: 'msop', kind, project_id,
                                              by, by_id: 1, client: 'x'});
      // Ann saves project 5, then Cid comments on project 7, in the same window
      window.MSOP.live.receive(msg('project', 5, 'Ann'));
      window.MSOP.live.receive(msg('project', 7, 'Cid'));
      await sleep(900);
      const burst = calls.length;
      // a reconnect followed by a message that does not affect the page
      window.MSOP.live.receive(msg('reconnect', null, ''));
      window.MSOP.live.receive(msg('project', 7, 'Cid'));
      await sleep(900);
      // only unrelated messages: no refresh
      window.MSOP.live.receive(msg('project', 7, 'Cid'));
      await sleep(900);
      out = {burst, afterReconnect: calls.length, afterUnrelated: calls.length};
    """)
    assert out["burst"] == 1
    assert out["afterReconnect"] == 2
    assert out["afterUnrelated"] == 2


import pytest
from datetime import date, timedelta
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_browser import drive_app
from msop_helpers import PASSWORD, make_person, sign_in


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


def test_i2_typing_in_a_supervisor_comment_is_not_wiped_by_a_live_refresh(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger")
    msop_store.create_expectation(p["id"], "Downtime is cut by half", world["kx"]["id"],
                                  date.today())
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(1500);
      const box = q('.msop-ex-row input[type=text]');
      box.focus(); box.value = 'Half typed remark';
      box.dispatchEvent(new Event('input', {bubbles: true}));
      await fetch('/api/msop/projects/%(id)d', {method: 'PUT', body: JSON.stringify(
        {blocked_reason: 'Waiting on the vendor'}),
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'}});
      await sleep(1800);
      const now = q('.msop-ex-row input[type=text]');
      out = {kept: now ? now.value : null, same: now === box,
             notice: !!q('.msop-live-notice')};
    """ % {"id": p["id"]}, hash_=f"#/project/{p['id']}")
    assert out["kept"] == "Half typed remark" and out["same"] is True
    assert out["notice"] is True


import sqlite3
from datetime import datetime, timezone

from app import msop_routes as msop_routes_module

from app import msop_schema
from test_msop_t082 import old_schema_copy, old_project


def test_i5_the_migration_merges_accounts_that_differ_only_by_case_or_surrounding_spaces(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    one = connection.execute("INSERT INTO account (name) VALUES ('Core Bank')").lastrowid
    two = connection.execute("INSERT INTO account (name) VALUES ('core bank ')").lastrowid
    squashed = connection.execute("INSERT INTO account (name) VALUES ('CoreBank')").lastrowid
    a = old_project(connection, "A", "", "", account_id=one)
    b = old_project(connection, "B", "", "", account_id=two)
    c = old_project(connection, "C", "", "", account_id=two)
    d = old_project(connection, "D", "", "", account_id=squashed)
    connection.commit()
    db.migrate(connection)
    names = [r["name"] for r in connection.execute("SELECT name FROM account ORDER BY id")]
    assert names == ["core bank", "CoreBank"]      # the most projects wins; "CoreBank" stays apart
    assert [r[0] for r in connection.execute(
        "SELECT account_id FROM project ORDER BY id")] == [two, two, two, squashed]
    db.migrate(connection)                          # idempotent
    assert connection.execute("SELECT COUNT(*) FROM account").fetchone()[0] == 2


def test_i5_a_tie_keeps_the_first_created_spelling(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    one = connection.execute("INSERT INTO account (name) VALUES ('Contoso')").lastrowid
    two = connection.execute("INSERT INTO account (name) VALUES (' CONTOSO')").lastrowid
    old_project(connection, "A", "", "", account_id=one)
    old_project(connection, "B", "", "", account_id=two)
    connection.commit()
    db.migrate(connection)
    assert [r["name"] for r in connection.execute("SELECT name FROM account")] == ["Contoso"]
    assert {r[0] for r in connection.execute("SELECT account_id FROM project")} == {one}


def test_i5_a_project_keeps_its_own_account_when_a_similar_name_exists(client, world):
    as_kx = lambda: sign_in(client, "kx")
    as_kx()
    client.post("/api/msop/accounts", json={"name": "Core Bank"})
    assert client.post("/api/msop/accounts", json={"name": "CoreBank"}).status_code == 201
    assert client.post("/api/msop/accounts", json={"name": " core BANK "}).status_code == 422
    p = make_project(world["ann"], "Ledger", account="CoreBank")
    edited = client.put(f"/api/msop/projects/{p['id']}",
                        json={"account_name": "CoreBank", "blocked_reason": "Waiting"})
    assert edited.status_code == 200, edited.text
    assert client.get(f"/api/msop/projects/{p['id']}").json()["account"] == "CoreBank"
    # a name that only matches after squashing spaces is not on the list
    refused = client.put(f"/api/msop/projects/{p['id']}", json={"account_name": "Core  Bank"})
    assert refused.status_code == 422


def test_i5_pick_account_matches_exactly_after_trimming_and_ignoring_case(client, world):
    msop_store.create_account("Core Bank")
    assert msop_store.pick_account(" core bank ") == "Core Bank"
    with pytest.raises(msop_store.ProjectError):
        msop_store.pick_account("CoreBank")


EDIT_DETAILS = """
      const q = (s) => document.querySelector(s);
      const btn = (t) => [...document.querySelectorAll('button')].find((b) => b.textContent === t);
      %(break)s
      await sleep(1500);
      const fold = [...document.querySelectorAll('.msop-fold-head')].find((b) => b.textContent.includes('Details'));
      if (fold.getAttribute('aria-expanded') !== 'true') { fold.click(); await sleep(300); }
      btn('Edit details').click(); await sleep(%(wait)d);
      const area = q('.msop-dialog textarea');
      area.value = 'Waiting on the vendor'; area.dispatchEvent(new Event('input', {bubbles: true}));
      const picker = q('.msop-dialog select');
      const shown = picker.options[0].text;
      const disabled = picker.disabled;
      q('.msop-dialog button[type=submit]').click(); await sleep(1500);
      out = {shown, disabled, err: q(".msop-dialog .msop-error") ? q(".msop-dialog .msop-error").textContent : null, dlg: !!q(".msop-dialog")};
"""


def test_i3_edit_details_keeps_the_account_when_the_list_fails_to_load(client, world, tmp_path):
    p = make_project(world["ann"], "Core ledger", account="Contoso")
    out = drive_app(tmp_path, "kx", PASSWORD, EDIT_DETAILS % {"wait": 800, "break": """
      const real = window.fetch;
      window.fetch = (url, ...rest) => String(url).includes('/account-list')
        ? Promise.resolve(new Response('{}', {status: 500})) : real(url, ...rest);"""},
        hash_=f"#/project/{p['id']}")
    sign_in(client, "kx")
    detail = client.get(f"/api/msop/projects/{p['id']}").json()
    assert detail["account"] == "Contoso"
    assert detail["blocked_reason"] == "Waiting on the vendor"
    assert out["shown"] == "Could not load the account list" and out["disabled"] is True


from app import msop_store as store


def as_(client, handle):
    assert sign_in(client, handle).status_code == 200


def test_i4_a_governance_save_on_stale_text_is_refused_with_409(client, world):
    as_(client, "kx")
    assert client.put("/api/msop/governance", json={"text": "Every Friday", "base": ""}).status_code == 200
    late = client.put("/api/msop/governance", json={"text": "Every Monday", "base": ""})
    assert late.status_code == 409 and late.json()["detail"] == store.STALE_MESSAGE
    assert client.get("/api/msop/governance").json()["text"] == "Every Friday"
    assert client.put("/api/msop/governance",
                      json={"text": "Every Monday", "base": "Every Friday"}).status_code == 200


def test_i4_a_template_edit_on_stale_text_is_refused_with_409(client, world):
    as_(client, "kx")
    made = client.post("/api/msop/target-templates", json={"text": "Downtime is cut"}).json()
    url = f"/api/msop/target-templates/{made['id']}"
    assert client.put(url, json={"text": "Downtime is cut by half",
                                 "base": "Downtime is cut"}).status_code == 200
    late = client.put(url, json={"text": "Something else", "base": "Downtime is cut"})
    assert late.status_code == 409 and late.json()["detail"] == store.STALE_MESSAGE
    assert client.get("/api/msop/target-templates").json()[0]["text"] == "Downtime is cut by half"


def test_i4_an_account_rename_on_a_stale_name_is_refused_with_409(client, world):
    as_(client, "kx")
    made = client.post("/api/msop/accounts", json={"name": "Contoso"}).json()
    url = f"/api/msop/accounts/{made['id']}"
    assert client.put(url, json={"name": "Contoso Ltd", "base": {"name": "Contoso"}}).status_code == 200
    late = client.put(url, json={"name": "Contoso Group", "base": {"name": "Contoso"}})
    assert late.status_code == 409 and late.json()["detail"] == store.STALE_MESSAGE
    stale_retire = client.put(url, json={"retired": True, "base": {"retired": True}})
    assert stale_retire.status_code == 409
    assert client.put(url, json={"retired": True, "base": {"retired": False}}).status_code == 200


def test_i4_a_label_save_is_checked_per_key(client, world):
    as_(client, "kx")
    assert client.put("/api/msop/labels", json={"statuses": {"delayed": "Behind schedule"},
                      "base": {"statuses": {"delayed": "Delayed"}}}).status_code == 200
    late = client.put("/api/msop/labels", json={"statuses": {"delayed": "Late"},
                      "base": {"statuses": {"delayed": "Delayed"}}})
    assert late.status_code == 409 and late.json()["detail"] == store.STALE_MESSAGE
    other_key = client.put("/api/msop/labels", json={"statuses": {"active": "Running"},
                           "base": {"statuses": {"active": "Active"}}})
    assert other_key.status_code == 200
    labels = {s["key"]: s["text"] for s in client.get("/api/msop/labels").json()["statuses"]}
    assert labels["delayed"] == "Behind schedule" and labels["active"] == "Running"


def test_qs1_a_label_may_not_equal_another_standard_name_so_there_are_no_swaps(client, world):
    as_(client, "kx")
    swap = client.put("/api/msop/labels",
                      json={"statuses": {"delayed": "Active", "active": "Delayed"}})
    assert swap.status_code == 422
    assert swap.json()["detail"] == "Active is used twice. Each status needs its own name."
    # renaming one away first, then taking its old name, is also refused: the standard name stays taken
    client.put("/api/msop/labels", json={"statuses": {"active": "Running"}})
    take = client.put("/api/msop/labels", json={"statuses": {"delayed": "Active"}})
    assert take.status_code == 422
    clash = client.put("/api/msop/labels", json={"assessments": {"met": "not met"}})
    assert clash.status_code == 422
    assert {s["key"]: s["text"] for s in client.get("/api/msop/labels").json()["statuses"]}[
        "delayed"] == "Delayed"


from starlette.websockets import WebSocketDisconnect

from app import main


def _expect_closed_1008(socket):
    for _ in range(60):
        try:
            socket.receive_json()
        except WebSocketDisconnect as ended:
            assert ended.code == 1008
            return
    raise AssertionError("the socket stayed open after the session ended")


def test_n1_the_socket_closes_when_the_person_signs_out(client, world, monkeypatch):
    monkeypatch.setattr(main, "SESSION_RECHECK_SECONDS", 0.05)
    as_(client, "kx")
    with client.websocket_connect("/ws") as socket:
        assert client.delete("/api/msop/session").status_code == 200
        _expect_closed_1008(socket)


def test_n1_the_socket_closes_when_the_password_is_reset_or_the_person_disabled(client, world, monkeypatch):
    monkeypatch.setattr(main, "SESSION_RECHECK_SECONDS", 0.05)
    as_(client, "ann")
    with client.websocket_connect("/ws") as socket:
        msop_store.set_password(world["ann"]["id"], "another-fake-password")
        _expect_closed_1008(socket)
    msop_store.set_password(world["ben"]["id"], PASSWORD)
    as_(client, "ben")
    with client.websocket_connect("/ws") as socket:
        msop_store.set_disabled(world["ben"]["id"], True)
        _expect_closed_1008(socket)


def test_n1_the_socket_closes_when_the_session_expires(client, world, monkeypatch):
    monkeypatch.setattr(main, "SESSION_RECHECK_SECONDS", 0.05)
    as_(client, "kx")
    with client.websocket_connect("/ws") as socket:
        monkeypatch.setattr(msop_routes_module, "_now",
                            lambda: datetime.now(timezone.utc) + timedelta(hours=9))
        _expect_closed_1008(socket)


def test_n1_the_page_says_so_when_the_socket_is_closed_for_a_ended_session():
    live = open(__import__("pathlib").Path(__file__).resolve().parent.parent / "app" / "static"
                / "msop_live.js", encoding="utf-8").read()
    assert "Live updates stopped: you are signed out." in live


def test_qs3_an_old_project_names_whoever_made_its_newest_recorded_change(client, world):
    p = msop_store.create_project("Old one", world["ann"]["id"], day(-30), day(30),
                                  at=date.today(), author="ann")
    with db.connect() as connection:        # as a project from before this branch: no stored name
        connection.execute("UPDATE project SET last_activity_by = NULL WHERE id = ?", (p["id"],))
    db.record_creation("project", p["id"], "x", "ben")      # a later change in the history
    sign_in(client, "kx")
    assert client.get(f"/api/msop/projects/{p['id']}").json()["last_updated_by"] == "Ben"


def test_qs3_a_project_with_no_recorded_change_shows_the_date_only(client, world):
    p = msop_store.create_project("Old two", world["ann"]["id"], day(-30), day(30),
                                  at=date.today())
    sign_in(client, "kx")
    assert client.get(f"/api/msop/projects/{p['id']}").json()["last_updated_by"] is None


def test_n3_last_updated_always_shows_the_year():
    source = open(__import__("pathlib").Path(__file__).resolve().parent.parent / "app" / "static"
                  / "msop_project.js", encoding="utf-8").read()
    assert "day(detail.last_activity_on, today)" not in source
    assert "Last updated ${day(detail.last_activity_on" in source


from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def source(name):
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def test_n2_the_completed_line_and_the_performance_filter_follow_the_label_names():
    overview = source("msop_overview.js")
    assert "MSOP.ASSESSMENT_LABEL" in overview and "words.met" in overview and "words.not_met" in overview
    assert "met · ${p.expectations_total - p.expectations_met} not met" not in overview
    performance = source("msop_performance.js")
    assert "const STATUS_CHOICES = [" not in performance      # built at mount, after the labels load
    assert "statusChoices()" in performance


def test_n12_performance_counts_say_targets():
    assert "of ${plural(judged.total, \"target\")}" in source("msop_performance.js")


def test_n4_a_reconnect_notice_does_not_claim_someone_changed_the_page(tmp_path):
    out = run_page(tmp_path, ["msop_core.js", "msop_live.js"], """
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      window.MSOP.say = () => {};
      window.MSOP.live.set({affects: () => true, inUse: () => true, refresh: async () => {}});
      window.MSOP.live.receive({type: 'changed', scope: 'msop', kind: 'reconnect',
                                project_id: null, by: '', by_id: 0});
      await sleep(900);
      const notice = document.querySelector('.msop-live-notice');
      out = {text: notice ? notice.textContent : null};
    """)
    assert out["text"] is not None and "changed by" not in out["text"]
    assert out["text"].startswith("Live updates were interrupted")


def test_n4_a_live_refresh_puts_keyboard_focus_back_on_the_same_control(tmp_path):
    out = run_page(tmp_path, ["msop_core.js", "msop_live.js"], """
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      window.MSOP.say = () => {};
      const draw = () => { const b = document.createElement('button');
        b.setAttribute('aria-label', 'Add row'); b.id = 'x'; b.textContent = 'Add row';
        document.body.appendChild(b); return b; };
      draw().focus();
      window.MSOP.live.set({affects: () => true, inUse: () => false,
        refresh: async () => { document.getElementById('x').remove(); draw(); }});
      window.MSOP.live.receive({type: 'changed', scope: 'msop', kind: 'project', project_id: 1,
                                by: 'Ann', by_id: 2, client: 'x'});
      await sleep(900);
      out = {label: document.activeElement.getAttribute('aria-label')};
    """)
    assert out["label"] == "Add row"


def test_n6_links_with_bidi_controls_or_a_login_part_stay_plain_text(tmp_path):
    out = run_page(tmp_path, ["msop_core.js"], """
      const host = document.createElement('div');
      const count = (t) => { host.replaceChildren(...window.MSOP.linkify(t));
        return host.querySelectorAll('a').length; };
      out = {bidi: count('https://files.example.test/\\u202etxt.exe'),
             bidiIso: count('see https://files.example.test/a\\u2067b'),
             userinfo: count('https://bank.example@evil.test/'),
             password: count('https://user:pw@evil.test/'),
             fine: count('https://files.example.test/a.txt')};
    """)
    assert out == {"bidi": 0, "bidiIso": 0, "userinfo": 0, "password": 0, "fine": 1}


def test_n7_a_stop_between_creating_the_table_and_filling_it_does_not_lose_the_fill(tmp_path):
    connection = old_schema_copy(tmp_path / "old.db")
    project_id = old_project(connection, "Both", "Slow", "Fast")
    connection.commit()
    connection.executescript(msop_schema.TABLES_V2)     # the process stopped right after this
    assert connection.execute("SELECT COUNT(*) FROM project_state_row").fetchone()[0] == 0
    db.migrate(connection)
    rows = connection.execute("SELECT current_state, desired_state FROM project_state_row").fetchall()
    assert [tuple(r) for r in rows] == [("Slow", "Fast")]
    connection.execute("DELETE FROM project_state_row")
    connection.commit()
    db.migrate(connection)                              # and a deleted row still stays deleted
    assert connection.execute("SELECT COUNT(*) FROM project_state_row").fetchone()[0] == 0


MOVED = "Problem statement and End goal now live in Current and desired state. Reload the page."


def test_n8_the_old_objective_fields_are_refused_with_a_clear_message(client, world):
    p = make_project(world["ann"], "Core ledger")
    sign_in(client, "ann")
    for field in ("end_goal", "problem_statement"):
        edit = client.put(f"/api/msop/projects/{p['id']}", json={field: "Typed in an old tab"})
        assert edit.status_code == 422 and edit.json()["detail"] == MOVED
        create = client.post("/api/msop/projects", json={
            "name": "New", "lead_id": world["ann"]["id"], "start_date": day(0),
            "expected_end": day(10), field: "Typed in an old tab"})
        assert create.status_code == 422 and create.json()["detail"] == MOVED
    detail = client.get(f"/api/msop/projects/{p['id']}").json()
    assert detail["end_goal"] == "" and detail["problem_statement"] == ""


from app import msop_routes


def test_n9_the_message_carries_a_one_way_tag_not_the_page_id(client, world):
    tag = msop_routes.echo_tag("page-ab12")
    assert tag != "page-ab12" and "page-ab12" not in tag
    assert tag == msop_routes.echo_tag("page-ab12") != msop_routes.echo_tag("page-ab13")
    as_(client, "ann")
    assert client.get("/api/msop/me", headers={"X-MSOP-Client": "page-ab12"}).json()["echo"] == tag
    assert "echo" not in client.get("/api/msop/me").json() or client.get("/api/msop/me").json()["echo"] == ""


def test_n11_a_settings_field_being_typed_in_is_never_overwritten_by_a_live_refresh(client, world, tmp_path):
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(1500);
      const area = q('#msop-standard');
      area.value = 'Half typed standard'; area.dispatchEvent(new Event('input', {bubbles: true}));
      await fetch('/api/msop/governance', {method: 'PUT', body: JSON.stringify({text: 'Every Friday'}),
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'}});
      await sleep(1800);
      const now = q('#msop-standard');
      out = {kept: now.value, same: now === area, notice: !!q('.msop-live-notice'),
             listeners: 1};
    """, hash_="#/settings/governance")
    assert out["kept"] == "Half typed standard" and out["same"] is True and out["notice"] is True


def test_n11_a_label_box_being_typed_in_is_never_overwritten_by_a_live_refresh(client, world, tmp_path):
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(1500);
      const box = q('input[aria-label="Shown as, for Delayed"]');
      box.value = 'Behind sched'; box.dispatchEvent(new Event('input', {bubbles: true}));
      await fetch('/api/msop/governance', {method: 'PUT', body: JSON.stringify({text: 'Every Friday'}),
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'}});
      await sleep(1800);
      const now = q('input[aria-label="Shown as, for Delayed"]');
      out = {kept: now.value, same: now === box, notice: !!q('.msop-live-notice')};
    """, hash_="#/settings/labels")
    assert out["kept"] == "Behind sched" and out["same"] is True and out["notice"] is True


def test_n12_the_boxes_stop_at_the_same_length_the_server_does():
    settings = source("msop_settings.js")
    assert "maxlength: 1000" in source("msop_project.js")
    assert "maxlength: 1200" not in source("msop_project.js")
    assert 'id: "msop-new-account", maxlength: 60' in settings and "maxlength: 200" not in settings
    assert "maxlength: 600" not in settings and settings.count("maxlength: 300") == 2
    assert "maxlength: 24" in settings
    assert msop_store.ACCOUNT_MAX == 60 and msop_store.TEMPLATE_MAX == 300
    assert msop_routes.MAX_STATE_BOX == 1000 and msop_store.LABEL_MAX == 24


def test_n12_a_refused_label_puts_the_focus_on_the_bad_box_not_the_first_changed_one(client, world, tmp_path):
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      await sleep(1500);
      const type = (label, value) => { const b = q('input[aria-label="Shown as, for ' + label + '"]');
        b.value = value; b.dispatchEvent(new Event('input', {bubbles: true})); return b; };
      type('Not started', 'Waiting to begin');
      const bad = type('Delayed', 'Behind schedule on every single count');
      [...document.querySelectorAll('button')].find((b) => b.textContent === 'Save labels').click();
      await sleep(1200);
      out = {focused: document.activeElement.getAttribute('aria-label'),
             invalid: [...document.querySelectorAll('[aria-invalid=true]')].map((n) => n.getAttribute('aria-label'))};
    """, hash_="#/settings/labels")
    assert out["focused"] == "Shown as, for Delayed"
    assert out["invalid"] == ["Shown as, for Delayed"]


def test_n5_the_settings_input_listener_is_not_added_to_the_shared_content_node():
    assert 'root.addEventListener("input"' not in source("msop_settings.js")
