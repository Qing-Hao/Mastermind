"""T-099: a form taken over by someone else who then saves. Its notice offers no "Keep
editing", and "Load their version" closes the read-only form and draws the saved version.
Fake people only. Headless Edge, polling rather than sleeping."""

import threading
import time
from datetime import date

from app import db, main, msop_locks, msop_store
from msop_helpers import make_person   # noqa: F401  (fixtures below need the helpers on the path)
from test_msop_t097 import (client, world, screens, quick_server, drive,   # noqa: F401
                            take_over_when_held)

STAMP = "2026-12-15T10:00:00+00:00"


def take_over_then_save(holder, project_id, section, by_handle, save, message):
    """A helper thread: the second supervisor takes the lock over, saves, and the server
    announces the change, in that order, as one real session would."""
    first = take_over_when_held(holder, project_id, section, by_handle)

    def work():
        first.join(20)
        for _ in range(200):                  # the takeover itself runs on the server's loop
            hold = msop_locks.LOCKS.holder(project_id, section)
            if hold and hold.name == "Zed Super":
                break
            time.sleep(0.05)
        save()
        msop_locks.LOCKS.release(project_id, section, 4242)     # saving gives the lock up
        main.live_loop.call_soon_threadsafe(
            lambda: msop_locks._announce(project_id, main.live_clients))
        main.announce(message)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


def changed(kind, project_id, by_id, **more):
    return {"type": "changed", "scope": "msop", "kind": kind, "project_id": project_id,
            "by": "Zed Super", "by_id": by_id, "at": STAMP, **more}


NOTICE_WAIT = """
      const notice = await until(() => q('.msop-live-notice:not(.msop-lock-note)'), 60);
      const noticeButtons = notice ? [...notice.querySelectorAll('button')].map((b) => b.textContent) : null;
"""


def test_taken_over_on_the_targets_screen_load_their_version_closes_the_form(screens, tmp_path, quick_server):
    p = screens["p"]["id"]
    with db.connect() as connection:
        row = connection.execute("SELECT id FROM expectation WHERE project_id = ?", (p,)).fetchone()
    thread = take_over_then_save(
        "Sup Visor", p, "targets", "kz",
        lambda: msop_store.update_expectation(row["id"], {"text": "Saved by the new holder"},
                                              date.today(), "kz", date.today()),
        changed("project", p, screens["kz"]["id"]))
    out = drive(tmp_path, "kx", """
      await expandAll();
      await until(() => block(__P__));
      btn(block(__P__), 'Edit').click();
      await until(() => q('.msop-dialog textarea'));
      typeInto(q('.msop-dialog textarea'), 'My half-typed wording');
    """ + NOTICE_WAIT + """
      const before = {kept: q('.msop-dialog textarea') ? q('.msop-dialog textarea').value : null,
                      disabled: q('.msop-dialog textarea') ? q('.msop-dialog textarea').disabled : null};
      const load = notice && [...notice.querySelectorAll('button')].find((b) => b.textContent === 'Load their version');
      if (load) load.click();
      const closed = await until(() => !q('.msop-overlay') && block(__P__) && block(__P__).textContent.includes('Saved by the new holder'));
      out = {buttons: noticeButtons, before, closed: !!closed, overlay: !!q('.msop-overlay'),
             lostNote: !!q('[data-lock-note=lost]'), notice: !!q('.msop-live-notice'),
             mine: L().mine.size};
    """, "#/expectations", P=p)
    thread.join(5)
    assert out["buttons"] == ["Load their version"], out
    assert out["before"] == {"kept": "My half-typed wording", "disabled": True}, out
    assert out["closed"] and out["overlay"] is False and out["lostNote"] is False, out
    assert out["notice"] is False, out


def test_taken_over_on_the_project_page_load_their_version_closes_the_form(screens, tmp_path, quick_server):
    p = screens["p"]["id"]
    thread = take_over_then_save(
        "Sup Visor", p, "details", "kz",
        lambda: msop_store.update_project(p, {"name": "Renamed by the new holder"},
                                          date.today(), author="kz"),
        changed("project", p, screens["kz"]["id"]))
    out = drive(tmp_path, "kx", """
      await until(() => q('.msop-fold-head'));
      for (let i = 0; i < 100 && !btn(document, 'Edit details'); i++) {
        const head = qa('.msop-fold-head').find((h) => h.textContent.includes('Details'));
        if (head) head.click();
        await until(() => btn(document, 'Edit details'), 10);
      }
      btn(document, 'Edit details').click();
      await until(() => q('.msop-dialog input[type=text]'));
      typeInto(q('.msop-dialog input[type=text]'), 'My half-typed name');
    """ + NOTICE_WAIT + """
      const before = {kept: q('.msop-dialog input[type=text]') ? q('.msop-dialog input[type=text]').value : null};
      const load = notice && [...notice.querySelectorAll('button')].find((b) => b.textContent === 'Load their version');
      if (load) load.click();
      const closed = await until(() => !q('.msop-overlay') && q('.msop-pp-title') && q('.msop-pp-title').textContent === 'Renamed by the new holder');
      out = {buttons: noticeButtons, before, closed: !!closed, overlay: !!q('.msop-overlay'),
             lostNote: !!q('[data-lock-note=lost]'), notice: !!q('.msop-live-notice')};
    """, f"#/project/{p}")
    thread.join(5)
    assert out["buttons"] == ["Load their version"], out
    assert out["before"] == {"kept": "My half-typed name"}, out
    assert out["closed"] and out["overlay"] is False and out["lostNote"] is False, out
    assert out["notice"] is False, out


def test_taken_over_on_a_settings_tab_load_their_version_shows_the_saved_text(screens, tmp_path, quick_server):
    thread = take_over_then_save(
        "Sup Visor", None, "settings:governance", "kz",
        lambda: msop_store.set_setting("update_standard", "Update on Fridays", screens["kz"]["id"]),
        changed("settings", None, screens["kz"]["id"], list="governance"))
    out = drive(tmp_path, "kx", """
      await until(() => q('#msop-standard'));
      typeInto(q('#msop-standard'), 'Half typed standard');
    """ + NOTICE_WAIT + """
      const before = {kept: q('#msop-standard').value, disabled: q('#msop-standard').disabled};
      await until(() => false, 15);          // let the page's own scans run: they lock the read-only form again
      const load = notice && [...notice.querySelectorAll('button')].find((b) => b.textContent === 'Load their version');
      const loadEnabled = !!load && !load.disabled;
      if (load) load.click();
      const done = await until(() => q('#msop-standard') && q('#msop-standard').value === 'Update on Fridays', 60);
      out = {buttons: noticeButtons, before, loadEnabled, done: !!done, disabled: q('#msop-standard').disabled,
             lostNote: !!q('[data-lock-note=lost]'), notice: !!q('.msop-live-notice')};
    """, "#/settings/governance")
    thread.join(5)
    assert out["buttons"] == ["Load their version"], out
    assert out["before"] == {"kept": "Half typed standard", "disabled": True}, out
    assert out["loadEnabled"] is True, out
    assert out["done"] and out["disabled"] is False and out["lostNote"] is False, out
    assert out["notice"] is False, out


def test_close_on_a_taken_over_form_still_works_and_text_stays_until_then(screens, tmp_path, quick_server):
    p = screens["p"]["id"]
    thread = take_over_when_held("Sup Visor", p, "targets", "kz")
    out = drive(tmp_path, "kx", """
      await expandAll();
      await until(() => block(__P__));
      btn(block(__P__), 'Edit').click();
      await until(() => q('.msop-dialog textarea'));
      typeInto(q('.msop-dialog textarea'), 'Keep this');
      await until(() => q('.msop-dialog [data-lock-note=lost]'));
      const kept = q('.msop-dialog textarea').value;
      btn(q('.msop-dialog'), 'Close').click();
      out = {kept, closed: !!(await until(() => !q('.msop-overlay')))};
    """, "#/expectations", P=p)
    thread.join(5)
    assert out == {"kept": "Keep this", "closed": True}, out
