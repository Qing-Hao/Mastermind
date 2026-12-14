"""T-080: the 9 Dec review notes, the T-079 findings and decision 022."""

from pathlib import Path

from msop_browser import run_page

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"

PAGE_HEAD = """
const PROJECTS = [
  {id: 1, name: "Alpha", status: "active"},
  {id: 2, name: "Beta", status: "completed"}];
window.fetch = async (url) => {
  const u = new URL(url, "http://x");
  const statuses = u.searchParams.getAll("statuses");
  const picked = u.searchParams.getAll("projects").map(Number);
  const shown = PROJECTS.filter((p) => statuses.includes(p.status));
  let body = [];
  if (u.pathname === "/api/msop/expectations") {
    body = {today: "2026-12-10",
      choices: shown.map((p) => ({id: p.id, name: p.name})),
      groups: []};
  } else if (u.pathname === "/api/msop/overview") {
    body = {groups: []};
  }
  return new Response(JSON.stringify(body),
    {status: 200, headers: {"content-type": "application/json"}});
};
"""

DRIVE = """
const sleep = () => new Promise((r) => setTimeout(r, 50));
const root = document.createElement("div"); document.body.appendChild(root);
await window.MSOP.expectations.mount(root, {me: {id: 1, is_manager: true, handle: "ann"},
  people: [], stale: () => false, open: () => {}});
const button = (name) => [...root.querySelectorAll(".msop-filter-btn")]
  .find((b) => b.textContent.startsWith(name + ":"));
async function tick(name, label) {
  button(name).click(); await sleep();
  const box = [...button(name).parentNode.querySelectorAll("label")]
    .find((l) => l.textContent === label).querySelector("input");
  box.click(); await sleep();
  button(name).click(); await sleep();
}
await tick("Status", "Completed");   // Beta joins the Project choices
await tick("Project", "Beta");
const before = button("Project").textContent;
await tick("Status", "Completed");   // Beta is hidden again
out = {before, after: button("Project").textContent};
"""


def test_the_project_button_stops_naming_a_project_the_filters_now_hide(tmp_path):
    out = run_page(tmp_path, ["msop_core.js", "msop_overview.js", "msop_expectations.js"],
                   DRIVE, head=PAGE_HEAD)
    assert out["before"] == "Project: Beta"
    assert out["after"] == "Project: All"


# --- review note 1, on the real app: same checks, with the real routes and the real shell

import pytest
from datetime import date
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_browser import drive_app
from msop_helpers import PASSWORD, make_person, sign_in
from test_msop_t078 import env_file  # noqa: F401  (the temporary .env fixture)


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


def test_the_real_project_button_stops_naming_a_hidden_project(client, tmp_path):
    kx = make_person("kx", "KX Manager", is_manager=True)
    msop_store.create_project("Alpha", kx["id"], "2026-12-01", "2027-03-01", at=date.today())
    out = drive_app(tmp_path, "kx", PASSWORD, """
      const q = (s) => document.querySelector(s);
      const btn = (n) => [...document.querySelectorAll('.msop-filter-btn')].find((b) => b.textContent.startsWith(n + ':'));
      async function tick(name, label) {
        btn(name).click(); await sleep(300);
        [...btn(name).parentNode.querySelectorAll('label')].find((l) => l.textContent === label).querySelector('input').click();
        await sleep(600); btn(name).click(); await sleep(300);
      }
      await tick('Project', 'Alpha');
      const before = btn('Project').textContent;
      await tick('Status', 'Active'); await tick('Status', 'Delayed'); await tick('Status', 'Not started');
      out = {before, after: btn('Project').textContent};
    """, hash_="#/expectations")
    assert out == {"before": "Project: Alpha", "after": "Project: All"}


# --- review note 2: a Manager tick takes effect without signing out ---------------------
# Root cause: the server reads the person row on every request, so it was always right.
# The page asked "who am I" once, at start, and every screen (Edit people, expectations,
# Performance Tracking, the sidebar) kept that answer until the person signed out.

SWITCH = """
      const as = async (handle, password) => { const r = await fetch('/api/msop/session',
        {method: 'POST', headers: {'Content-Type': 'application/json'},
         body: JSON.stringify({handle, password})}); if (!r.ok) throw new Error('sign-in ' + r.status); };
      const edit = () => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Edit people');
      const nav = (name) => [...document.querySelectorAll('.msop-nav')].some((a) => a.textContent === name);
      let before;
      if (!sessionStorage.t080) {
        before = {edit: edit().disabled};
        sessionStorage.t080 = JSON.stringify(before);
        await as('root', PASSWORD);
        const people = await (await fetch('/api/msop/people')).json();
        const ann = people.find((p) => p.handle === 'ann');
        const put = await fetch('/api/msop/people/' + ann.id, {method: 'PUT',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(CHANGE)});
        if (!put.ok) throw new Error('change ' + put.status);
        await as('ann', PASSWORD);
        location.hash = '#/overview'; await sleep(1500);   // a reload ends this run here
        location.hash = '#/project/' + PROJECT; await sleep(1500);
      } else {
        before = JSON.parse(sessionStorage.t080); location.hash = '#/project/' + PROJECT; await sleep(1500);
      }
      out = {before, edit: edit().disabled, people: nav('Settings'), reloaded: !!performance.getEntriesByType('navigation')
        .find((n) => n.type === 'reload')};
"""


def _switch(tmp_path, change, project_id):
    script = (SWITCH.replace("PASSWORD", repr(PASSWORD)).replace("PROJECT", str(project_id))
              .replace("CHANGE", change))
    return drive_app(tmp_path, "ann", PASSWORD, script, hash_=f"#/project/{project_id}")


def test_a_person_ticked_as_manager_can_edit_people_on_the_open_page(client, tmp_path):
    kx = make_person("kx", "KX Manager", is_manager=True)
    make_person("root", "Root Admin", is_admin=True)
    make_person("ann", "Ann")
    made = msop_store.create_project("Alpha", kx["id"], "2026-12-01", "2027-03-01",
                                     at=date.today())
    out = _switch(tmp_path, "{is_manager: true}", made["id"])
    assert out["before"]["edit"] is True          # a member who is not the Lead
    assert out["edit"] is False                   # now a manager: allowed, as decision 015 says


def test_a_person_whose_manager_tick_is_removed_loses_the_controls_on_the_open_page(client, tmp_path):
    kx = make_person("kx", "KX Manager", is_manager=True)
    make_person("root", "Root Admin", is_admin=True)
    ann = make_person("ann", "Ann", is_manager=True)
    made = msop_store.create_project("Alpha", kx["id"], "2026-12-01", "2027-03-01",
                                     at=date.today())
    out = _switch(tmp_path, "{is_manager: false}", made["id"])
    assert out["before"]["edit"] is False
    assert out["edit"] is True


# --- T-079 N1: the sign-in throttle counts atomically and forgets old typos ------------

def test_n1_parallel_guesses_cannot_all_slip_past_the_limit():
    import threading
    from app import msop_auth
    throttle = msop_auth.SignInThrottle()
    gate = threading.Barrier(40)
    allowed = []

    def guess():
        gate.wait()
        wait, ticket = throttle.begin("ann", "10.0.0.1")
        if not wait:
            allowed.append(ticket)

    threads = [threading.Thread(target=guess) for _ in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(allowed) == throttle.handle_limit


def test_n1_typos_spread_over_a_day_never_lock_the_client_behind_a_proxy():
    from app import msop_auth
    clock = {"now": 0.0}
    throttle = msop_auth.SignInThrottle()
    throttle.clock = lambda: clock["now"]
    for number in range(60):          # 60 typos by 60 different people, 10 minutes apart
        wait, ticket = throttle.begin(f"person{number}", "10.0.0.1")
        assert wait == 0, number
        clock["now"] += 600


def test_n1_a_burst_from_one_client_still_locks_it():
    from app import msop_auth
    throttle = msop_auth.SignInThrottle()
    results = [throttle.begin(f"person{n}", "10.0.0.1")[0] for n in range(30)]
    assert results[:throttle.client_limit] == [0] * throttle.client_limit
    assert all(results[throttle.client_limit:])


def test_n1_a_success_on_the_last_allowed_try_leaves_no_lock():
    from app import msop_auth
    throttle = msop_auth.SignInThrottle()
    for _ in range(throttle.handle_limit - 1):
        throttle.begin("ann", "10.0.0.1")
    wait, ticket = throttle.begin("ann", "10.0.0.1")
    assert wait == 0
    throttle.succeeded(ticket)
    assert throttle.begin("ann", "10.0.0.1")[0] == 0


# --- decision 022: the disabled-account message ----------------------------------------

DISABLED_TEXT = "This account is disabled. Ask the admin to enable it."


def _disable(handle):
    person = [p for p in msop_store.list_people(include_disabled=True) if p["handle"] == handle][0]
    msop_store.change_person(person["id"], disabled=True)


def test_d022_a_disabled_person_with_the_right_password_is_told_why(client):
    make_person("ann", "Ann")
    make_person("root", "Root Admin", is_admin=True)
    _disable("ann")
    response = sign_in(client, "ann")
    assert response.status_code == 401
    assert response.json()["detail"] == DISABLED_TEXT


def test_d022_a_disabled_person_with_the_wrong_password_gets_the_one_message(client):
    make_person("ann", "Ann")
    make_person("root", "Root Admin", is_admin=True)
    _disable("ann")
    wrong = sign_in(client, "ann", "not-the-password-1")
    unknown = sign_in(client, "nobody", "not-the-password-1")
    assert wrong.json()["detail"] == unknown.json()["detail"] == "Wrong handle or password."


def test_d022_a_disabled_sign_in_does_not_count_towards_the_throttle(client):
    from app import msop_auth
    make_person("ann", "Ann")
    make_person("root", "Root Admin", is_admin=True)
    _disable("ann")
    for _ in range(msop_auth.THROTTLE.handle_limit + 2):
        assert sign_in(client, "ann").status_code == 401
    assert sign_in(client, "ann").json()["detail"] == DISABLED_TEXT


def test_d022_the_sign_in_page_shows_the_servers_refusal_text():
    page = (STATIC_DIR / "msop_signin.html").read_text(encoding="utf-8")
    assert "response.status === 401" in page and "response.status === 429" in page


# --- T-079 N10: the real-name guard covers the whole team list, held as hashes -----------
# The names themselves must not appear in the repo, so the list is SHA-256 hashes of the
# lower-case first names. To add a name: hash its lower-case form and append it here.

TEAM_NAME_HASHES = {
    "5c625117b5389ff38f1ef340cef16b9470b7873a512cc02c3522dcfba1ff1e12",
    "02c8698cee75902e8d34771c419198af8d3bf5256f70b29a23b01fd306affdc0",
    "6f9edcd3408cbda14a837e6a44fc5b7f64ccc9a2477c1498fcb13c777ffb9605",
    "d83373801506f4f3552f2ddbc046803974b70ecc24bb8b23bbe30f42708ffdd0",
    "923bafe034e9f66f4bb12c2d8b577eed793ea1a1a160e653c33da89aedde478d",
    "02bf9b3a5bfb9ac5221343a88dfe27f69a2bef631da1fc73a7280405da203adc",
    "4fee1dbead187ec2e3642001ab66eccd4bdc736ce0b704a63e9ca19d2477d963",
    "3a6d8a06852b99fd3e3a4f924b4808bfa84141030e055c2af0a550d0c37cb53b",
}


def _names_in(text):
    import hashlib
    import re
    return sorted({word for word in re.findall(r"[A-Za-z]+", text)
                   if hashlib.sha256(word.lower().encode()).hexdigest() in TEAM_NAME_HASHES})


def test_n10_the_guard_finds_a_listed_name_and_ignores_others():
    assert _names_in("lead is " + "Je" + "e, others Ann and Ben") == ["Je" + "e"]
    assert _names_in("Ann, Ben, Cara") == []


def test_n10_no_real_team_name_appears_under_mastermind():
    root = Path(__file__).resolve().parent.parent
    skip = {".venv", "node_modules", "data", "__pycache__", "vendor", ".git", "backups"}
    hits = []
    for path in root.rglob("*"):
        if (not path.is_file() or skip & set(path.relative_to(root).parts)
                or path.suffix not in (".py", ".md", ".js", ".html", ".css", ".json",
                                       ".txt", ".yaml", ".yml", ".sh", ".ps1")):
            continue
        found = _names_in(path.read_text(encoding="utf-8", errors="ignore"))
        if found:
            hits.append(str(path.relative_to(root)))
    assert hits == []


# --- T-079 N2 and decision 022: the same-site check behind a proxy ----------------------

def _write(client, headers):
    return client.post("/api/msop/me/password", json={"current": "x", "new": "y"},
                       headers=headers)


def test_d022_a_proxy_rewritten_host_is_refused_unless_forwarded_headers_are_trusted(client):
    make_person("ann", "Ann")
    sign_in(client, "ann")
    headers = {"Origin": "https://pm.example.test", "X-Forwarded-Host": "pm.example.test"}
    assert _write(client, headers).status_code == 403


def test_d022_the_forwarded_host_is_accepted_when_forwarded_headers_are_trusted(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "forwarded_headers_trusted", lambda: True)
    make_person("ann", "Ann")
    sign_in(client, "ann")
    headers = {"Origin": "https://pm.example.test", "X-Forwarded-Host": "pm.example.test"}
    assert _write(client, headers).status_code != 403          # reaches the route (403 text differs)
    assert "did not come from" not in _write(client, headers).text


def test_d022_trusting_the_proxy_never_lets_a_third_origin_in(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "forwarded_headers_trusted", lambda: True)
    make_person("ann", "Ann")
    sign_in(client, "ann")
    headers = {"Origin": "https://evil.example", "X-Forwarded-Host": "pm.example.test"}
    response = _write(client, headers)
    assert response.status_code == 403 and "did not come from" in response.text


def test_d022_forwarded_headers_count_as_trusted_only_when_the_server_was_told_to():
    from app import main
    assert main.forwarded_headers_trusted(["uvicorn", "app.main:app"], {}) is False
    assert main.forwarded_headers_trusted(
        ["uvicorn", "--proxy-headers", "--forwarded-allow-ips", "10.0.0.5"], {}) is True
    assert main.forwarded_headers_trusted(
        ["uvicorn", "--forwarded-allow-ips=10.0.0.5"], {}) is True
    assert main.forwarded_headers_trusted(
        ["uvicorn", "--forwarded-allow-ips=10.0.0.5", "--no-proxy-headers"], {}) is False
    assert main.forwarded_headers_trusted(["uvicorn"], {"FORWARDED_ALLOW_IPS": "10.0.0.5"}) is True


def test_d022_msop_md_documents_the_proxy_settings():
    text = (Path(__file__).resolve().parent.parent / "MSOP.md").read_text(encoding="utf-8")
    for needle in ("X-Forwarded-Host", "--forwarded-allow-ips", "nginx", "IIS"):
        assert needle in text


# --- T-079 N3: the headers are on a 500 too -------------------------------------------

def test_n3_a_server_error_still_carries_the_security_headers(client, monkeypatch):
    from app import msop_store as store
    make_person("ann", "Ann")
    sign_in(client, "ann")

    def boom(*args, **kwargs):
        raise RuntimeError("fake failure")
    monkeypatch.setattr(store, "list_people", boom)
    quiet = TestClient(app, raise_server_exceptions=False, cookies=client.cookies)
    response = quiet.get("/api/msop/people")
    assert response.status_code == 500
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Cache-Control"] == "no-store"
    assert "fake failure" not in response.text


# --- T-079 N9: /ws stays served, but needs our own origin and the session ---------------

def test_n9_the_socket_refuses_a_page_from_another_origin(client):
    from starlette.websockets import WebSocketDisconnect
    make_person("ann", "Ann")
    sign_in(client, "ann")
    with client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as socket:
        with pytest.raises(WebSocketDisconnect) as stopped:
            socket.receive_text()
    assert stopped.value.code == 1008


def test_n9_the_socket_refuses_a_visitor_with_no_session(client):
    from starlette.websockets import WebSocketDisconnect
    make_person("ann", "Ann")
    with client.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as socket:
        with pytest.raises(WebSocketDisconnect) as stopped:
            socket.receive_text()
    assert stopped.value.code == 1008


def test_n9_the_socket_accepts_our_own_page_with_a_session(client):
    make_person("ann", "Ann")
    sign_in(client, "ann")
    with client.websocket_connect("/ws", headers={"Origin": "http://testserver"}) as socket:
        socket.send_json({"type": "ping"})   # still open: nothing closed it
        socket.close()


def test_n9_the_socket_takes_the_forwarded_host_when_trusted(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "forwarded_headers_trusted", lambda: True)
    make_person("ann", "Ann")
    sign_in(client, "ann")
    with client.websocket_connect("/ws", headers={
            "Origin": "https://pm.example.test", "X-Forwarded-Host": "pm.example.test"}) as socket:
        socket.close()


# --- T-079 I1 and N8, decision 022: the seed script and the admin command -----------------

def test_i1_the_seed_script_needs_db_every_time_and_ignores_env(env_file, tmp_path, capsys):
    from scripts import msop_seed
    target = tmp_path / "from_env.db"
    env_file.write_text(f"MSOP_DB_PATH={target}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        msop_seed.main([])
    assert stopped.value.code == 2
    assert not target.exists()
    assert "--db" in capsys.readouterr().err


def test_i1_the_seed_script_refuses_a_database_that_has_people_but_no_projects(tmp_path, capsys):
    from scripts import msop_seed
    path = str(tmp_path / "live.db")
    db.set_db_path(path)
    try:
        db.init_db()
        make_person("real1", "Real One", is_admin=True)
        assert msop_seed.main(["--db", path]) == 1
        assert "already has people or projects" in capsys.readouterr().err
        assert [p["handle"] for p in msop_store.list_people(include_disabled=True)] == ["real1"]
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_n8_the_admin_command_refuses_when_no_database_is_named(env_file, capsys):
    from app import msop_admin
    code = msop_admin.main(["create", "--handle", "a1", "--name", "A One",
                            "--password", "fakepass-a1-12345"])
    assert code == 2
    err = capsys.readouterr().err
    assert "--db" in err and "MSOP_DB_PATH" in err


def test_n8_the_admin_command_still_works_with_db(tmp_path):
    from app import msop_admin
    assert msop_admin.main(["--db", str(tmp_path / "x.db"), "create", "--handle", "a1",
                            "--name", "A One", "--password", "fakepass-a1-12345"]) == 0
    db.set_db_path(db.DEFAULT_DB_PATH)


# --- T-079 N5: the Objective save is all or nothing -------------------------------------

@pytest.fixture
def world(client):
    return {"kx": make_person("kx", "KX Manager", is_manager=True),
            "ann": make_person("ann", "Ann"), "ben": make_person("ben", "Ben")}


def _project(owner, name="P"):
    return msop_store.create_project(name, owner["id"], "2026-01-05", "2026-06-05",
                                     at=date.today())


def test_n5_the_objective_and_stakeholders_save_together(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    response = client.put(f"/api/msop/projects/{made['id']}", json={
        "goal": "New goal", "base": {"goal": ""},
        "stakeholders": ["Zed", "Yan"], "stakeholders_base": []})
    assert response.status_code == 200
    now = client.get(f"/api/msop/projects/{made['id']}").json()
    assert now["goal"] == "New goal" and now["stakeholders"] == ["Zed", "Yan"]


def test_n5_stale_stakeholders_refuse_the_whole_save_and_the_objective_is_not_written(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    client.put(f"/api/msop/projects/{made['id']}/stakeholders", json={"names": ["Zed"], "base": []})
    stale = client.put(f"/api/msop/projects/{made['id']}", json={
        "goal": "Half saved?", "base": {"goal": ""},
        "stakeholders": ["Yan"], "stakeholders_base": []})
    assert stale.status_code == 409
    now = client.get(f"/api/msop/projects/{made['id']}").json()
    assert now["goal"] == "" and now["stakeholders"] == ["Zed"]


def test_n5_a_stale_objective_leaves_the_stakeholders_alone(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    client.put(f"/api/msop/projects/{made['id']}", json={"goal": "Newer"})
    stale = client.put(f"/api/msop/projects/{made['id']}", json={
        "goal": "Older", "base": {"goal": ""}, "stakeholders": ["Yan"], "stakeholders_base": []})
    assert stale.status_code == 409
    assert client.get(f"/api/msop/projects/{made['id']}").json()["stakeholders"] == []


def test_n5_the_screen_sends_one_request_and_keeps_the_editor_open_on_a_refusal():
    source = (STATIC_DIR / "msop_project.js").read_text(encoding="utf-8")
    start = source.index("function objective()")
    saver = source[start:source.index("// --- timeline", start)]
    assert "/stakeholders`" not in saver            # no second PUT after the first
    assert "stakeholders_base" in saver
    stale_branch = saver[saver.index("} catch (error) {"):saver.index("view.editObjective = false;\n              await reload()")]
    assert "view.editObjective = false" not in stale_branch
    assert "reload()" not in stale_branch


# --- T-079 N6: phase and milestone saves carry what the row was loaded with ----------------

def test_n6_a_stale_phase_save_is_refused(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    phase = msop_store.create_phase(made["id"], "Build", "2026-02-01", "2026-03-01",
                                    at=date.today())
    url = f"/api/msop/phases/{phase['id']}"
    loaded = {"name": "Build", "start_date": "2026-02-01", "end_date": "2026-03-01"}
    ok = client.put(url, json={"name": "Build", "start_date": "2026-02-01",
                               "end_date": "2026-03-10", "base": loaded})
    assert ok.status_code == 200
    stale = client.put(url, json={"name": "Renamed", "start_date": "2026-02-01",
                                  "end_date": "2026-03-01", "base": loaded})
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"].lower()
    assert db.get_phase(phase["id"])["name"] == "Build"


def test_n6_a_phase_save_without_a_base_still_works(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    phase = msop_store.create_phase(made["id"], "Build", "2026-02-01", "2026-03-01",
                                    at=date.today())
    assert client.put(f"/api/msop/phases/{phase['id']}", json={
        "name": "Other", "start_date": "2026-02-01", "end_date": "2026-03-01"}).status_code == 200


def test_n6_a_stale_milestone_save_is_refused(client, world):
    made = _project(world["ann"])
    sign_in(client, "ann")
    phase = msop_store.create_phase(made["id"], "Build", "2026-02-01", "2026-03-01",
                                    at=date.today())
    milestone = client.post(f"/api/msop/projects/{made['id']}/milestones",
                            json={"name": "Go", "target_date": "2026-02-01",
                                  "phase_id": phase["id"]}).json()
    url = f"/api/msop/milestones/{milestone['id']}"
    assert client.put(url, json={"target_date": "2026-02-09",
                                 "base": {"name": "Go", "target_date": "2026-02-01"}}).status_code == 200
    stale = client.put(url, json={"name": "Renamed",
                                  "base": {"name": "Go", "target_date": "2026-02-01"}})
    assert stale.status_code == 409


def test_n6_the_screen_sends_the_base_with_phase_and_milestone_saves():
    source = (STATIC_DIR / "msop_project.js").read_text(encoding="utf-8")
    phase = source[source.index('button("Save phase"'):source.index('button("Delete phase"')]
    assert "base:" in phase
    milestone = source[source.index('button("Save milestone"'):source.index("const phaseNodes")]
    assert "base:" in milestone


# --- T-079 N4: the phase editor shows the follow-up-check message ---------------------

def test_n4_a_failed_follow_up_check_writes_the_message_into_the_editor_box():
    source = (STATIC_DIR / "msop_project.js").read_text(encoding="utf-8")
    act = source[source.index("async function phaseAct"):source.index("// The day a change was made")]
    branch = act[act.index("view.planError = text;"):act.index("return;", act.index("view.planError = text;"))]
    assert "view.errorBox.textContent = text" in branch


# --- T-079 N11: Enlarge keeps focus inside and Esc works from anywhere -----------------

def test_n11_the_enlarged_comments_trap_tab_and_close_on_escape_from_anywhere():
    source = (STATIC_DIR / "msop_project.js").read_text(encoding="utf-8")
    panel = source[source.index("function commentsPanel()"):source.index("// --- assemble")]
    assert 'document.addEventListener("keydown", view.onEscape)' in panel
    assert 'document.removeEventListener("keydown", view.onEscape)' in panel
    assert 'event.key !== "Tab"' in panel and "last.focus()" in panel and "first.focus()" in panel


# --- T-079 N7: the 3 Dec spec follows decision 021 --------------------------------------

def test_n7_the_three_december_spec_no_longer_opens_the_gantt_on_the_current_quarter():
    spec = (Path(__file__).resolve().parent.parent.parent / "docs" / "design"
            / "phase1-2026-12-03" / "spec.md").read_text(encoding="utf-8")
    assert "opens on the current quarter" not in spec
    assert "Default: the current quarter" not in spec
    assert "Opens on the current quarter. Confirm with KX" not in spec
    assert "opens on the Today window (decision 021)" in spec


def test_a_person_ticked_as_admin_gets_the_people_entry_on_the_open_page(client, tmp_path):
    kx = make_person("kx", "KX Manager", is_manager=True)
    make_person("root", "Root Admin", is_admin=True)
    make_person("ann", "Ann")
    made = msop_store.create_project("Alpha", kx["id"], "2026-12-01", "2027-03-01",
                                     at=date.today())
    out = _switch(tmp_path, "{is_admin: true}", made["id"])
    assert out["people"] is True


def test_the_shell_checks_the_rights_on_every_route_and_when_the_tab_is_shown_again():
    source = (STATIC_DIR / "msop_shell.js").read_text(encoding="utf-8")
    route = source[source.index("async function route("):]
    assert "rightsChanged()" in route[:300]
    assert "visibilitychange" in source
