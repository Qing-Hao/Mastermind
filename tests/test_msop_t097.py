"""T-097: section locks on the Targets and Goals screen and the Settings tabs
(decision 025, the part T-086 cut). Fake people only."""

import time
import pytest
from datetime import date, timedelta
from fastapi.testclient import TestClient

from app import db, msop_store, msop_locks
from app.main import app
from msop_helpers import make_person, sign_in, PASSWORD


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
    people = {"kx": make_person("kx", "Sup Visor", is_manager=True),
              "kz": make_person("kz", "Zed Super", is_manager=True),
              "ann": make_person("ann", "Ann"),
              "root": make_person("root", "Root Admin", is_admin=True)}
    people["p"] = msop_store.create_project(
        "Core ledger", people["ann"]["id"], day(-30), day(30), at=date.today())
    people["q"] = msop_store.create_project(
        "Side ledger", people["ann"]["id"], day(-30), day(30), at=date.today())
    return people


def second_client(handle):
    other = TestClient(app)
    assert sign_in(other, handle).status_code == 200
    return other


def wait_for(socket, kind):
    for _ in range(40):
        message = socket.receive_json()
        if message.get("type") == kind:
            return message
    raise AssertionError(f"no {kind} message")


# --- the server: a page that watches every project (the Targets screen) ----------------

def test_a_watching_page_hears_the_project_locks_of_every_project(client, world):
    p, q = world["p"]["id"], world["q"]["id"]
    assert sign_in(client, "kx").status_code == 200
    zed = second_client("kz")
    with client.websocket_connect("/ws") as watcher, zed.websocket_connect("/ws") as other:
        watcher.send_json({"type": "open", "project_id": None, "watch": "projects"})
        assert wait_for(watcher, "locks_all")["locks"] == []
        other.send_json({"type": "lock", "project_id": q, "section": "targets", "takeover": False})
        got = wait_for(watcher, "locks_all")
        assert got["locks"] == [{"project_id": q, "section": "targets",
                                 "name": "Zed Super", "person_id": world["kz"]["id"]}]
        other.send_json({"type": "unlock", "project_id": q, "section": "targets"})
        assert wait_for(watcher, "locks_all")["locks"] == []
        assert p != q


def test_a_watching_page_is_told_the_locks_already_held_when_it_opens(client, world):
    q = world["q"]["id"]
    msop_locks.LOCKS.take(q, "targets", 999, world["kz"]["id"], "Zed Super")
    msop_locks.LOCKS.take(None, "settings:labels", 999, world["kz"]["id"], "Zed Super")
    assert sign_in(client, "kx").status_code == 200
    with client.websocket_connect("/ws") as watcher:
        watcher.send_json({"type": "open", "project_id": None, "watch": "projects"})
        locks = wait_for(watcher, "locks_all")["locks"]
        assert [(h["project_id"], h["section"]) for h in locks] == [(q, "targets")]   # Settings holds are not project holds


def test_a_page_that_did_not_ask_never_gets_the_all_projects_message():
    import queue
    from types import SimpleNamespace
    quiet = SimpleNamespace(queue=queue.Queue(), name="Quiet", person=None, opened=True, open_project=None)
    watcher = SimpleNamespace(queue=queue.Queue(), name="Watch", person=None, opened=True,
                              open_project=None, watching=True)
    msop_locks._announce(5, {1: quiet, 2: watcher})
    assert [m["type"] for m in list(quiet.queue.queue)] == []
    assert [m["type"] for m in list(watcher.queue.queue)] == ["locks_all"]


def test_a_watching_page_stops_hearing_after_it_opens_a_project_instead(client, world):
    p = world["p"]["id"]
    q = world["q"]["id"]
    assert sign_in(client, "kx").status_code == 200
    zed = second_client("kz")
    with client.websocket_connect("/ws") as page, zed.websocket_connect("/ws") as other:
        page.send_json({"type": "open", "project_id": None, "watch": "projects"})
        wait_for(page, "locks_all")
        page.send_json({"type": "open", "project_id": p})
        wait_for(page, "locks")
        other.send_json({"type": "lock", "project_id": q, "section": "targets", "takeover": False})
        other.send_json({"type": "lock", "project_id": p, "section": "targets", "takeover": False})
        got = wait_for(page, "locks")          # the next thing it hears is about project p
        assert got["project_id"] == p


def test_the_server_still_answers_423_to_a_target_write_while_another_supervisor_holds_it(client, world):
    q = world["q"]["id"]
    assert sign_in(client, "kx").status_code == 200
    zed = second_client("kz")
    with zed.websocket_connect("/ws") as other:
        other.send_json({"type": "lock", "project_id": q, "section": "targets", "takeover": False})
        wait_for(other, "locks")
        refused = client.post(f"/api/msop/projects/{q}/expectations", json={"text": "Faster close"})
        assert refused.status_code == 423
        assert refused.json()["detail"] == "Zed Super is editing this section."


def test_each_settings_tab_is_one_lock_and_only_the_admin_may_lock_people(client, world):
    assert sign_in(client, "kx").status_code == 200
    with client.websocket_connect("/ws") as socket:
        for tab in ("accounts", "templates", "governance", "labels"):
            socket.send_json({"type": "lock", "project_id": None, "section": f"settings:{tab}", "takeover": False})
            assert wait_for(socket, "locks")["locks"][-1]["section"] == f"settings:{tab}"
        socket.send_json({"type": "lock", "project_id": None, "section": "settings:people", "takeover": False})
        assert wait_for(socket, "refused")["section"] == "settings:people"      # not widened
    ann = second_client("ann")
    with ann.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": None, "section": "settings:labels", "takeover": False})
        wait_for(socket, "refused")
        socket.send_json({"type": "lock", "project_id": world["q"]["id"], "section": "targets", "takeover": False})
        wait_for(socket, "refused")


# --- the pages, in headless Edge -----------------------------------------------------------
# The other editor is simulated with a hold on a made-up connection (as in T-086's page tests),
# or, for a take-over, by a helper thread that calls the real lock handler on the server's loop.
# The page's own lock shows in its own `state`, which is the server's answer, so "released"
# below means the server has freed it.

import threading
import queue as queue_module
from types import SimpleNamespace

from msop_browser import drive_app

PRELUDE = """
  const q = (s) => document.querySelector(s);
  const qa = (s) => [...document.querySelectorAll(s)];
  const until = async (fn, tries = 200, gap = 100) => {
    for (let i = 0; i < tries; i++) {
      let v = null; try { v = fn(); } catch (_) { v = null; }
      if (v) return v;
      await fetch('/api/msop/me');       // a pending fetch holds the page's virtual clock
      await sleep(gap);
    }
    return null;
  };
  const btn = (scope, text) => [...(scope || document).querySelectorAll('button')]
    .find((b) => b.textContent.trim() === text);
  const typeInto = (box, text) => { box.value = text; box.dispatchEvent(new Event('input', { bubbles: true })); };
  const L = () => window.MSOP.locks.state;
  const block = (id) => q('.msop-ex-block[data-lock-project="' + id + '"]');
  const expandAll = async () => {
    await until(() => btn(q('.msop-ex-tools'), 'Expand all'));
    btn(q('.msop-ex-tools'), 'Expand all').click();
  };
"""


@pytest.fixture
def screens(client, world):
    msop_store.create_expectation(world["p"]["id"], "Close the books in five days", "ann", date.today())
    msop_store.create_expectation(world["q"]["id"], "Cut report time", "ann", date.today())
    msop_store.create_account("Acme Fake")
    return world


def run(tmp_path, handle, driver, hash_):
    return drive_app(tmp_path, handle, PASSWORD, PRELUDE + driver, hash_=hash_)


def drive(tmp_path, handle, driver, hash_, **ids):
    for key, value in ids.items():
        driver = driver.replace(f"__{key}__", str(value))
    return drive_app(tmp_path, handle, PASSWORD, PRELUDE + driver, hash_=hash_)


def test_targets_screen_disables_only_the_project_someone_else_holds(screens, tmp_path):
    p, q = screens["p"]["id"], screens["q"]["id"]
    msop_locks.LOCKS.take(p, "targets", 999, screens["kz"]["id"], "Zed Super")
    out = drive(tmp_path, "kx", """
      await expandAll();
      await until(() => block(__P__) && block(__Q__));
      const badge = await until(() => block(__P__).querySelector('[data-lock-badge=targets]'));
      const add = (id) => btn(block(id), 'Add target');
      out = {badge: badge ? badge.textContent : null, addDisabled: add(__P__).disabled, addTip: add(__P__).title,
             editDisabled: btn(block(__P__), 'Edit').disabled, deleteDisabled: btn(block(__P__), 'Delete').disabled,
             otherDisabled: add(__Q__).disabled, otherEdit: btn(block(__Q__), 'Edit').disabled,
             otherBadge: !!block(__Q__).querySelector('[data-lock-badge]'),
             takeOver: !!(badge && badge.querySelector('button'))};
    """, "#/expectations", P=p, Q=q)
    assert out["badge"].startswith("Zed Super is editing"), out
    assert out["addDisabled"] and out["editDisabled"] and out["deleteDisabled"]
    assert out["addTip"] == "Zed Super is editing this section"
    assert out["otherDisabled"] is False and out["otherEdit"] is False and out["otherBadge"] is False
    assert out["takeOver"] is True          # kx is a supervisor


def test_a_lock_taken_on_the_project_page_is_the_same_lock_the_targets_screen_shows(screens):
    # One key for both pages: the project page's "targets" section of project p.
    assert msop_locks.section_for("POST", f"/api/msop/projects/{screens['p']['id']}/expectations") \
        == ("project", screens["p"]["id"], "targets")
    assert "targets" in msop_locks.PROJECT_SECTIONS


def test_the_targets_screen_takes_the_lock_for_add_edit_and_delete_and_gives_it_up(screens, tmp_path):
    p, q = screens["p"]["id"], screens["q"]["id"]
    out = drive(tmp_path, "kx", """
      const held = (id) => { const h = L().all[id + '|targets']; return h ? h.name : null; };
      await expandAll();
      await until(() => block(__P__));
      const steps = {};
      btn(block(__P__), 'Add target').click();
      steps.addTakes = !!(await until(() => held(__P__) === 'Sup Visor'));
      steps.otherFree = !held(__Q__);
      btn(q('.msop-dialog'), 'Cancel').click();
      steps.cancelFrees = !!(await until(() => !held(__P__)));
      btn(block(__P__), 'Edit').click();
      steps.editTakes = !!(await until(() => held(__P__) === 'Sup Visor'));
      typeInto(q('.msop-dialog textarea'), 'Close the books in four days');
      btn(q('.msop-dialog'), 'Save').click();
      steps.saveFrees = !!(await until(() => !held(__P__) && !q('.msop-overlay')));
      btn(block(__P__), 'Delete').click();
      steps.deleteTakes = !!(await until(() => held(__P__) === 'Sup Visor'));
      btn(q('.msop-dialog'), 'Cancel').click();
      steps.deleteCancelFrees = !!(await until(() => !held(__P__)));
      btn(block(__P__), 'Add target').click();
      steps.againTakes = !!(await until(() => held(__P__) === 'Sup Visor'));
      location.hash = '#/overview';
      steps.leaveFrees = !!(await until(() => !held(__P__) && !L().mine.size));
      out = steps;
    """, "#/expectations", P=p, Q=q)
    assert all(out.values()), out


def test_typing_in_a_supervisor_comment_takes_the_projects_targets_lock(screens, tmp_path):
    p = screens["p"]["id"]
    out = drive(tmp_path, "kx", """
      const held = () => { const h = L().all['__P__|targets']; return h ? h.name : null; };
      await expandAll();
      await until(() => block(__P__));
      typeInto(block(__P__).querySelector('input[type=text]'), 'Looks good');
      out = {taken: !!(await until(() => held() === 'Sup Visor'))};
    """, "#/expectations", P=p)
    assert out["taken"], out


def test_a_member_on_the_targets_screen_sends_no_lock_message(screens, tmp_path):
    out = drive(tmp_path, "ann", """
      const frames = [];
      const original = window.MSOP.live.send;
      window.MSOP.live.send = (message) => { frames.push(message.type); return original(message); };
      await expandAll();
      await until(() => qa('.msop-ex-block').length, 100);
      typeInto(q('.msop-ex-block input[type=text]'), 'trying');     // disabled for a member, but try anyway
      for (let i = 0; i < 30; i++) { await fetch('/api/msop/me'); await sleep(100); }
      out = {frames, blocks: qa('.msop-ex-block').length, addDisabled: btn(q('.msop-ex-block'), 'Add target').disabled};
    """, "#/expectations")
    assert out["blocks"] >= 1 and out["addDisabled"] is True, out
    assert not {"lock", "unlock", "beat"} & set(out["frames"]), out


def test_a_member_cannot_lock_a_project_target_over_the_socket_and_the_server_still_answers_423(client, world):
    pid = world["q"]["id"]
    assert sign_in(client, "ann").status_code == 200
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": pid, "section": "targets", "takeover": False})
        wait_for(socket, "refused")
    assert msop_locks.LOCKS.holder(pid, "targets") is None


SETTINGS_TABS = [("accounts", "kx"), ("templates", "kx"), ("governance", "kx"),
                 ("labels", "kx"), ("people", "root")]

TAB_CONTROLS = ("#msop-tabpanel input:not([type=checkbox]), #msop-tabpanel textarea, "
                "#msop-tabpanel button")


@pytest.mark.parametrize("tab,viewer", SETTINGS_TABS)
def test_a_settings_tab_another_person_holds_is_disabled_with_the_badge(screens, tmp_path, tab, viewer):
    msop_locks.LOCKS.take(None, f"settings:{tab}", 999, screens["kz"]["id"], "Zed Super")
    other = "labels" if tab != "labels" else "accounts"
    out = drive(tmp_path, viewer, """
      await until(() => q('#msop-tabpanel[data-lock-section]'));
      const badge = await until(() => q('#msop-tabpanel [data-lock-badge]'));
      const usable = () => qa('__CONTROLS__').filter((c) => !c.disabled && !c.closest('[data-lock-badge]'));
      out = {badge: badge ? badge.textContent : null, usable: usable().length,
             tips: qa('#msop-tabpanel button').filter((b) => b.title).map((b) => b.title).slice(0, 1),
             takeOver: !!(badge && badge.querySelector('button')),
             tabsEnabled: qa('[role=tab]').every((t) => !t.disabled)};
      location.hash = '#/settings/__OTHER__';
      await until(() => q('#msop-tabpanel') && q('#msop-tabpanel').getAttribute('data-lock-section') === 'settings:__OTHER__');
      await sleep(400);
      out.otherBadge = !!q('#msop-tabpanel [data-lock-badge]');
      out.otherUsable = usable().length;
    """.replace("__CONTROLS__", TAB_CONTROLS), f"#/settings/{tab}", OTHER=other)
    assert out["badge"] and out["badge"].startswith("Zed Super is editing"), out
    assert out["tips"] == ["Zed Super is editing this section"], out
    assert out["usable"] == 0 and out["tabsEnabled"] is True, out
    assert out["otherBadge"] is False and out["otherUsable"] > 0, out
    # Take over is for supervisors, and People needs the admin as well (Root is only the admin).
    assert out["takeOver"] is (viewer == "kx"), out


def test_a_settings_tab_takes_the_lock_on_typing_and_gives_it_up_on_save_cancel_and_leaving(screens, tmp_path):
    out = drive(tmp_path, "kx", """
      const held = (tab) => { const h = L().locks['settings:' + tab]; return h ? h.name : null; };
      const steps = {};
      await until(() => q('#msop-new-account'));
      typeInto(q('#msop-new-account'), 'Fresh Account');
      steps.typeTakes = !!(await until(() => held('accounts') === 'Sup Visor'));
      btn(q('#msop-tabpanel'), 'Add account').click();
      steps.saveFrees = !!(await until(() => !held('accounts') && !q('#msop-new-account').value));
      btn(q('#msop-tabpanel'), 'Rename').click();
      steps.renameTakes = !!(await until(() => held('accounts') === 'Sup Visor'));
      btn(q('#msop-tabpanel'), 'Cancel').click();
      steps.cancelFrees = !!(await until(() => !held('accounts')));
      location.hash = '#/settings/governance';
      await until(() => q('#msop-standard'));
      typeInto(q('#msop-standard'), 'Update on Fridays');
      steps.governanceTakes = !!(await until(() => held('governance') === 'Sup Visor'));
      btn(q('#msop-tabpanel'), 'Save').click();
      steps.governanceSaveFrees = !!(await until(() => !held('governance')));
      typeInto(q('#msop-standard'), 'Update on Mondays');
      steps.againTakes = !!(await until(() => held('governance') === 'Sup Visor'));
      location.hash = '#/overview';
      steps.leaveFrees = !!(await until(() => !L().mine.size));
      out = steps;
    """, "#/settings/accounts")
    assert all(out.values()), out


def test_a_settings_delete_dialog_takes_the_templates_lock(screens, tmp_path):
    out = drive(tmp_path, "kx", """
      const held = () => { const h = L().locks['settings:templates']; return h ? h.name : null; };
      const steps = {};
      await until(() => q('#msop-new-template'));
      typeInto(q('#msop-new-template'), 'Faster close');
      btn(q('#msop-tabpanel'), 'Add template').click();
      await until(() => btn(q('#msop-tabpanel'), 'Delete'));
      steps.freedAfterAdd = !!(await until(() => !held()));
      btn(q('#msop-tabpanel'), 'Delete').click();
      steps.dialogTakes = !!(await until(() => held() === 'Sup Visor'));
      btn(q('.msop-dialog'), 'Cancel').click();
      steps.cancelFrees = !!(await until(() => !held()));
      out = steps;
    """, "#/settings/templates")
    assert all(out.values()), out


def take_over_when_held(handle_of_holder, project_id, section, by_handle):
    """A helper thread: once `handle_of_holder` holds the lock, a second supervisor takes it
    over through the real handler, on the server's own loop."""
    from app import main

    def work():
        who = msop_store.get_person_by_handle(by_handle) if hasattr(msop_store, "get_person_by_handle") \
            else None
        for _ in range(400):
            hold = msop_locks.LOCKS.holder(project_id, section)
            if hold and hold.name == handle_of_holder:
                break
            time.sleep(0.05)
        else:
            return
        with db.connect() as connection:
            row = connection.execute("SELECT id FROM person WHERE handle = ?", (by_handle,)).fetchone()
        person = msop_store.get_person(row["id"])
        taker = SimpleNamespace(queue=queue_module.Queue(), name=person["display_name"], person=person,
                                opened=False, open_project=None, watching=False)
        message = {"type": "lock", "project_id": project_id, "section": section, "takeover": True}
        main.live_loop.call_soon_threadsafe(
            lambda: msop_locks.handle("lock", message, taker, 4242, main.live_clients))

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


@pytest.fixture
def quick_server(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "SESSION_RECHECK_SECONDS", 1)     # the sweep and queue wake each second


def test_taken_over_on_the_targets_screen_the_form_is_read_only_and_keeps_the_text(screens, tmp_path, quick_server):
    p = screens["p"]["id"]
    thread = take_over_when_held("Sup Visor", p, "targets", "kz")
    out = drive(tmp_path, "kx", """
      await expandAll();
      await until(() => block(__P__));
      btn(block(__P__), 'Edit').click();
      await until(() => q('.msop-dialog textarea'));
      typeInto(q('.msop-dialog textarea'), 'My half-typed wording');
      const note = await until(() => q('.msop-dialog [data-lock-note=lost]'));
      const box = q('.msop-dialog textarea');
      const actions = qa('.msop-dialog-actions button');
      out = {note: note ? note.textContent : null, disabled: box.disabled, kept: box.value,
             save: btn(q('.msop-dialog'), 'Save').disabled,
             closeEnabled: !!actions.find((b) => b.textContent === 'Close' && !b.disabled)};
    """, "#/expectations", P=p)
    thread.join(5)
    assert out["note"] == ("Zed Super took over this section. "
                           "Your text is kept below so you can copy it."), out
    assert out["disabled"] is True and out["kept"] == "My half-typed wording", out
    assert out["save"] is True and out["closeEnabled"] is True, out


def test_taken_over_on_a_settings_tab_the_form_is_read_only_and_keeps_the_text(screens, tmp_path, quick_server):
    thread = take_over_when_held("Sup Visor", None, "settings:governance", "kz")
    out = drive(tmp_path, "kx", """
      await until(() => q('#msop-standard'));
      typeInto(q('#msop-standard'), 'Half typed standard');
      const note = await until(() => q('#msop-tabpanel [data-lock-note=lost]'));
      out = {note: note ? note.textContent : null, disabled: q('#msop-standard').disabled,
             kept: q('#msop-standard').value};
    """, "#/settings/governance")
    thread.join(5)
    assert out["note"] == ("Zed Super took over this section. "
                           "Your text is kept below so you can copy it."), out
    assert out["disabled"] is True and out["kept"] == "Half typed standard", out


def age_the_hold_once_taken(project_id, section):
    """A helper thread: once the page holds the lock, make it look two minutes idle (the
    server's own sweep then frees it, as it would after two quiet minutes)."""
    def work():
        for _ in range(400):
            hold = msop_locks.LOCKS.holds.get((project_id, section))
            if hold:
                hold.at -= msop_locks.IDLE_SECONDS + 1
                return
            time.sleep(0.05)
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def test_an_idle_hold_runs_out_frees_the_section_and_keeps_the_text(screens, tmp_path, quick_server):
    p = screens["p"]["id"]
    thread = age_the_hold_once_taken(p, "targets")
    out = drive(tmp_path, "kx", """
      await expandAll();
      await until(() => block(__P__));
      btn(block(__P__), 'Add target').click();
      await until(() => q('.msop-dialog textarea'));
      typeInto(q('.msop-dialog textarea'), 'Still here');
      const steps = {};
      // short gaps and many tries: the server's sweep runs on real time, the page's clock is virtual
      steps.freed = !!(await until(() => L().mine.size && !L().all['__P__|targets'] && q('.msop-dialog [data-lock-note=lost]'), 1500, 10));
      const note = q('.msop-dialog [data-lock-note=lost]');
      steps.note = note ? note.textContent : null;
      steps.kept = q('.msop-dialog textarea').value;
      steps.stillEditable = !q('.msop-dialog textarea').disabled;
      out = steps;
    """, "#/expectations", P=p)
    thread.join(5)
    assert out["freed"], out
    assert out["note"] == "Your lock ran out. Your text is kept; Save will check for newer changes.", out
    assert out["kept"] == "Still here" and out["stillEditable"] is True, out


def test_keep_editing_holds_the_lock_past_the_warning(screens, tmp_path, monkeypatch, quick_server):
    monkeypatch.setattr(msop_locks, "IDLE_SECONDS", 6)
    p = screens["p"]["id"]
    out = drive(tmp_path, "kx", """
      window.MSOP.locks.timing.warnAfter = 1500;
      await expandAll();
      await until(() => block(__P__));
      btn(block(__P__), 'Add target').click();
      await until(() => L().all['__P__|targets']);
      const keep = await until(() => btn(q('.msop-dialog'), 'Keep editing'), 100);
      keep.click();
      out = {warnGone: !q('.msop-dialog [data-lock-note=warn]'), held: !!L().all['__P__|targets']};
    """, "#/expectations", P=p)
    assert out["warnGone"] and out["held"], out


def test_an_idle_release_is_told_to_a_watching_page_too(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(msop_locks, "LOCKS", msop_locks.Locks(clock=clock))
    watcher = SimpleNamespace(queue=queue_module.Queue(), name="Watch", person=None, opened=True,
                              open_project=None, watching=True)
    msop_locks.LOCKS.take(7, "targets", 1, 1, "Ann")
    clock.now += 500
    msop_locks.sweep({2: watcher})
    kinds = [m["type"] for m in list(watcher.queue.queue)]
    assert kinds == ["locks_all", "expired"]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now
