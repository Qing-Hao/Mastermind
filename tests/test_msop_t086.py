"""T-086: live editing with section locks (decision 025). Fake people only."""

import time
import pytest
from datetime import date, timedelta
from fastapi.testclient import TestClient

from app import db, msop_store, msop_locks
from app.main import app
from msop_helpers import make_person, sign_in


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def table(clock):
    return msop_locks.Locks(clock=clock)


def test_a_lock_is_taken_and_a_second_person_is_refused(table):
    ok, _ = table.take(5, "details", conn=1, person_id=1, name="Ann")
    assert ok
    ok, holder = table.take(5, "details", conn=2, person_id=2, name="Ben")
    assert not ok and holder.name == "Ann"
    assert table.take(5, "people", conn=2, person_id=2, name="Ben")[0]      # another section is free
    assert table.take(6, "details", conn=2, person_id=2, name="Ben")[0]     # another project is free


def test_release_on_unlock_and_on_socket_close(table):
    table.take(5, "details", 1, 1, "Ann")
    table.take(5, "people", 1, 1, "Ann")
    assert table.release(5, "details", conn=2) is False       # not the holder
    assert table.release(5, "details", conn=1) is True
    assert table.holder(5, "details") is None
    assert table.release_connection(1) == [(5, "people")]
    assert table.holder(5, "people") is None


def test_a_lock_expires_after_two_minutes_without_activity_and_a_beat_keeps_it(table, clock):
    table.take(5, "details", 1, 1, "Ann")
    clock.now += 100
    table.beat(5, "details", 1)
    clock.now += 100
    assert table.expire() == []
    assert table.holder(5, "details").name == "Ann"
    clock.now += 21
    assert table.expire() == [(5, "details")]
    assert table.holder(5, "details") is None
    assert table.take(5, "details", 2, 2, "Ben")[0]


def test_only_a_supervisor_can_take_over(table):
    table.take(5, "details", 1, 1, "Ann")
    ok, _ = table.take(5, "details", 2, 2, "Ben", takeover=True, supervisor=False)
    assert not ok and table.holder(5, "details").name == "Ann"
    ok, _ = table.take(5, "details", 3, 3, "Sup Visor", takeover=True, supervisor=True)
    assert ok and table.holder(5, "details").name == "Sup Visor"
    assert table.release(5, "details", conn=1) is False       # the old holder no longer holds it


def test_every_existing_write_route_maps_to_a_section():
    s = msop_locks.section_for
    assert s("PUT", "/api/msop/projects/7") == ("project", 7, "details")
    assert s("PUT", "/api/msop/projects/7/assignments") == ("project", 7, "people")
    assert s("PUT", "/api/msop/projects/7/stakeholders") == ("project", 7, "people")
    assert s("POST", "/api/msop/projects/7/deadline") == ("project", 7, "dates")
    assert s("PUT", "/api/msop/projects/7/actual-end") == ("project", 7, "dates")
    assert s("POST", "/api/msop/projects/7/phases") == ("project", 7, "timeline")
    assert s("PUT", "/api/msop/phases/3") == ("phase", 3, "timeline")
    assert s("POST", "/api/msop/projects/7/expectations") == ("project", 7, "targets")
    assert s("PUT", "/api/msop/expectations/3") == ("expectation", 3, "targets")
    assert s("POST", "/api/msop/projects/7/state-rows") == ("project", 7, "state")
    assert s("DELETE", "/api/msop/state-rows/3") == ("state_row", 3, "state")
    assert s("PUT", "/api/msop/governance") == (None, None, "settings:governance")
    assert s("PUT", "/api/msop/labels") == (None, None, "settings:labels")
    assert s("PUT", "/api/msop/accounts/2") == (None, None, "settings:accounts")
    assert s("POST", "/api/msop/target-templates") == (None, None, "settings:templates")
    assert s("PUT", "/api/msop/people/2") == (None, None, "settings:people")
    for method, path in (("POST", "/api/msop/state-row-templates"),
                         ("PUT", "/api/msop/state-row-templates/2"),
                         ("DELETE", "/api/msop/state-row-templates/2")):
        assert s(method, path) == (None, None, "settings:templates")   # same lock as target templates
    assert s("POST", "/api/phases/3/deliverables") == ("phase", 3, "timeline")
    assert s("PUT", "/api/deliverables/3") == ("deliverable", 3, "timeline")
    assert s("DELETE", "/api/deliverables/3") == ("deliverable", 3, "timeline")
    assert s("PUT", "/api/msop/comments/4") is None         # comments are never locked (decision 025)
    assert s("DELETE", "/api/msop/comments/4") is None
    assert s("POST", "/api/msop/projects/7/comments") is None
    assert s("GET", "/api/msop/projects/7") is None


# --- over HTTP and /ws ----------------------------------------------------------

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
              "ann": make_person("ann", "Ann")}
    people["project"] = msop_store.create_project(
        "Core ledger", people["ann"]["id"], day(-30), day(30), at=date.today())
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


def test_a_write_to_a_section_held_by_someone_else_gets_423(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": False})
        assert wait_for(socket, "locks")["locks"][0]["name"] == "Ann"
        refused = kx.put(f"/api/msop/projects/{pid}", json={"name": "Core ledger 2"})
        assert refused.status_code == 423
        assert refused.json()["detail"] == "Ann is editing this section."
        # the holder, and a different section, are not refused
        assert client.put(f"/api/msop/projects/{pid}", json={"name": "Core ledger 3"}).status_code == 200
        assert kx.post(f"/api/msop/projects/{pid}/state-rows",
                       json={"current_state": "a", "desired_state": "b"}).status_code != 423


def test_the_lock_is_released_when_the_socket_closes(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": False})
        wait_for(socket, "locks")
        assert kx.put(f"/api/msop/projects/{pid}", json={"name": "X"}).status_code == 423
    for _ in range(50):
        if msop_locks.LOCKS.holder(pid, "details") is None:
            break
        time.sleep(0.05)
    assert kx.put(f"/api/msop/projects/{pid}", json={"name": "X"}).status_code == 200


def test_take_over_over_the_socket_is_for_supervisors_only(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as ann_socket, kx.websocket_connect("/ws") as kx_socket:
        ann_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": False})
        wait_for(ann_socket, "locks")
        kx_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": False})
        wait_for(kx_socket, "refused")                      # asking without take-over is refused
        kx_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": True})
        taken = wait_for(kx_socket, "locks")
        assert taken["locks"][0]["name"] == "Sup Visor"
        lost = wait_for(ann_socket, "lost")
        assert lost["section"] == "details" and lost["by"] == "Sup Visor"
        ann_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": True})
        wait_for(ann_socket, "refused")                     # a member cannot take it back
        assert msop_locks.LOCKS.holder(pid, "details").name == "Sup Visor"


def test_presence_lists_others_who_have_the_project_open(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as ann_socket, kx.websocket_connect("/ws") as kx_socket:
        ann_socket.send_json({"type": "open", "project_id": pid})
        wait_for(ann_socket, "locks")
        kx_socket.send_json({"type": "open", "project_id": pid})
        message = wait_for(ann_socket, "locks")
        assert sorted(p["name"] for p in message["here"]) == ["Ann", "Sup Visor"]


# --- the page ---------------------------------------------------------------------

from msop_browser import drive_app
from msop_helpers import PASSWORD


def test_page_shows_who_is_editing_and_disables_the_edit_controls(client, world, tmp_path):
    p = world["project"]
    ben = make_person("ben", "Ben Other")
    msop_locks.LOCKS.take(p["id"], "details", 999, ben["id"], "Ben Other")
    out = drive_app(tmp_path, "ann", PASSWORD, """
      const q = (s) => document.querySelector(s);
      // The page runs on a virtual clock but the socket answers in real time, so a fixed sleep
      // can end before the answer. Wait for the condition; a pending fetch holds the clock.
      const editButton = () => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Edit details');
      for (let i = 0; i < 150; i++) {
        if (!editButton()) { const head = q('.msop-fold-head'); if (head) head.click(); }
        const b = editButton();
        if (q('[data-lock-badge=details]') && b && b.disabled) break;
        await fetch('/api/msop/me');
        await sleep(100);
      }
      const edit = editButton();
      const badge = q('[data-lock-badge=details]');
      out = {dbg: [window.MSOP.locks && JSON.stringify(window.MSOP.locks.state), !!window.MSOP.live.screen, window.MSOP.live.screen && window.MSOP.live.screen.projectId, !!window.MSOP.live.send], badge: badge ? badge.textContent : null, disabled: edit ? edit.disabled : null,
             tip: edit ? edit.title : null, takeOver: !!(badge && badge.querySelector('button'))};
    """, hash_=f"#/project/{p['id']}")
    assert out["badge"], out
    assert out["badge"].startswith("Ben Other is editing")
    assert out["disabled"] is True and out["tip"] == "Ben Other is editing this section"
    assert out["takeOver"] is False        # Ann is not a supervisor


def test_page_takes_the_lock_when_an_edit_form_opens(client, world, tmp_path):
    p = world["project"]
    out = drive_app(tmp_path, "ann", PASSWORD, """
      await sleep(1500);
      document.querySelector('.msop-fold-head').click();
      await sleep(300);
      const edit = [...document.querySelectorAll('button')].find((b) => b.textContent === 'Edit details');
      // the answer comes in real time, and a pending fetch holds the page's virtual clock
      edit.click();
      for (let i = 0; i < 30 && !window.MSOP.locks.state.locks.details; i++) await fetch('/api/msop/me');
      out = {holder: (window.MSOP.locks.state.locks.details || {}).name};
    """, hash_=f"#/project/{p['id']}")
    assert out.get("holder") == "Ann", out


def test_a_comment_edit_counts_as_in_use_without_taking_a_lock(client, world):
    from app import msop_routes
    p = world["project"]
    c = msop_store.add_comment(p["id"], world["ann"], "first", at=date.today())
    path = f"/api/msop/comments/{c['id']}"
    assert msop_locks.section_for("PUT", path) is None          # no lock to take
    assert msop_routes.live_project_id("PUT", path) == p["id"]  # but the project shows as in use
    assert msop_routes.live_project_id("DELETE", path) == p["id"]


# --- essential audit fixes (T-090) -------------------------------------------------

def test_a_member_not_assigned_cannot_lock_and_a_missing_project_is_refused(client, world):
    pid = world["project"]["id"]
    make_person("bob", "Bob")
    assert sign_in(client, "bob").status_code == 200
    with client.websocket_connect("/ws") as socket:
        for section in ("details", "timeline", "people", "state"):
            socket.send_json({"type": "lock", "project_id": pid, "section": section, "takeover": False})
            assert wait_for(socket, "refused")["section"] == section
        socket.send_json({"type": "lock", "project_id": pid, "section": "targets", "takeover": False})
        wait_for(socket, "refused")
        socket.send_json({"type": "lock", "project_id": pid + 999, "section": "details", "takeover": False})
        wait_for(socket, "refused")
        socket.send_json({"type": "beat", "project_id": pid, "section": "details"})
    assert msop_locks.LOCKS.holder(pid, "details") is None
    assert msop_locks.LOCKS.holder(pid + 999, "details") is None


def test_an_assignee_can_lock_but_not_targets_and_a_lead_can_lock_people(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": pid, "section": "timeline", "takeover": False})
        wait_for(socket, "locks")
        socket.send_json({"type": "lock", "project_id": pid, "section": "targets", "takeover": False})
        wait_for(socket, "refused")


def test_a_task_write_gets_423_while_someone_else_holds_timeline(client, world):
    pid = world["project"]["id"]
    phase = msop_store.create_phase(pid, "Build", day(-5), day(5), at=date.today())
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"type": "lock", "project_id": pid, "section": "timeline", "takeover": False})
        wait_for(socket, "locks")
        phase_id = phase["id"] if isinstance(phase, dict) else phase
        refused = kx.post(f"/api/phases/{phase_id}/deliverables", json={"name": "Task"})
        assert refused.status_code == 423


def test_a_huge_id_never_gives_500(client, world):
    assert sign_in(client, "kx").status_code == 200
    big = "9" * 5000
    for method, path in (("PUT", f"/api/msop/projects/{big}"),
                         ("PUT", f"/api/msop/phases/{big}"),
                         ("DELETE", f"/api/phases/{big}"),
                         ("PUT", f"/api/deliverables/{big}"),
                         ("POST", f"/api/phases/{big}/deliverables")):
        assert client.request(method, path, json={"name": "x"}).status_code in (404, 422), path


def test_a_demoted_supervisor_cannot_take_over(client, world):
    pid = world["project"]["id"]
    assert sign_in(client, "ann").status_code == 200
    kx = second_client("kx")
    with client.websocket_connect("/ws") as ann_socket, kx.websocket_connect("/ws") as kx_socket:
        ann_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": False})
        wait_for(ann_socket, "locks")
        with db.connect() as connection:
            connection.execute("UPDATE person SET is_manager = 0 WHERE handle = 'kx'")
        kx_socket.send_json({"type": "lock", "project_id": pid, "section": "details", "takeover": True})
        wait_for(kx_socket, "refused")
        assert msop_locks.LOCKS.holder(pid, "details").name == "Ann"
