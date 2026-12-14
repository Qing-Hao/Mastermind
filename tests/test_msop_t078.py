"""T-078: the T-077 findings and decision 021. Route and rule tests first; source
pins for the screen code (node cannot run here). Fake people only."""

import os
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
ROOT = Path(__file__).resolve().parent.parent
BIG = 10 ** 20


def js(name):
    return (STATIC / name).read_text(encoding="utf-8")


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def world(client):
    people = {"kx": make_person("kx", "KX Manager", is_manager=True),
              "root": make_person("root", "Root Admin", is_admin=True),
              "ann": make_person("ann", "Ann"),
              "ben": make_person("ben", "Ben")}
    return people


def project(owner, name="P", start="2026-01-05", end="2026-03-05"):
    return msop_store.create_project(name, owner["id"], start, end, at=date.today())


# --- I1: no out-of-range id gives a 500 on a QH route ----------------------------------

PATH_CASES = [
    ("DELETE", "/api/milestones/%d" % BIG),
    ("PUT", "/api/milestones/%d" % BIG),
    ("DELETE", "/api/phases/" + "1" * 4301),
    ("DELETE", "/api/phases/%d" % BIG),
    ("POST", "/api/phases/%d/deliverables" % BIG),
    ("PUT", "/api/deliverables/%d" % BIG),
    ("DELETE", "/api/deliverables/%d" % BIG),
    ("DELETE", "/api/dependencies/%d" % BIG),
    ("POST", "/api/projects/%d/milestones" % BIG),
    ("DELETE", "/api/projects/" + "9" * 4301),
]


@pytest.mark.parametrize("method,path", PATH_CASES, ids=[f"{m}-{i}" for i, (m, _) in enumerate(PATH_CASES)])
def test_i1_a_path_id_out_of_range_is_a_404_not_a_500(client, world, method, path):
    sign_in(client, "ann")
    response = client.request(method, path, json={})
    assert response.status_code == 404, (method, path[:40])


@pytest.mark.parametrize("value", [BIG, "9" * 4301, str(BIG)], ids=["int", "long", "text"])
def test_i1_a_dependency_body_id_out_of_range_is_a_422(client, world, value):
    sign_in(client, "ann")
    pred = project(world["ann"], "Pred")
    response = client.post("/api/dependencies", json={
        "successor_project_id": value, "predecessor_project_id": pred["id"]})
    assert response.status_code == 422


# --- I2 and N11: a stale tab does not undo a newer edit, and who changed is recorded ----

def authors(entity, entity_id):
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT author FROM item_version WHERE entity = ? AND entity_id = ?",
            (entity, entity_id)).fetchall()
    return {row["author"] for row in rows}


def test_i2_a_stale_objective_save_is_refused_with_409_and_keeps_the_newer_text(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "ann")
    first = client.put(f"/api/msop/projects/{ann_project['id']}",
                       json={"goal": "Newer", "base": {"goal": ""}})
    assert first.status_code == 200
    stale = client.put(f"/api/msop/projects/{ann_project['id']}",
                       json={"goal": "Older", "base": {"goal": ""}})
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"].lower()
    assert client.get(f"/api/msop/projects/{ann_project['id']}").json()["goal"] == "Newer"


def test_i2_a_save_whose_base_still_matches_goes_through(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "ann")
    for text, base in (("One", ""), ("Two", "One")):
        response = client.put(f"/api/msop/projects/{ann_project['id']}",
                              json={"goal": text, "base": {"goal": base}})
        assert response.status_code == 200


def test_i2_a_field_the_other_tab_did_not_touch_is_not_a_conflict(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "ann")
    client.put(f"/api/msop/projects/{ann_project['id']}",
               json={"goal": "Newer", "base": {"goal": ""}})
    other = client.put(f"/api/msop/projects/{ann_project['id']}",
                       json={"blocked_reason": "Fine", "base": {"blocked_reason": ""}})
    assert other.status_code == 200


def test_i2_the_account_is_compared_by_name(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "ann")
    msop_store.create_account("Contoso")
    msop_store.create_account("Fabrikam")
    client.put(f"/api/msop/projects/{ann_project['id']}", json={"account_name": "Contoso"})
    stale = client.put(f"/api/msop/projects/{ann_project['id']}",
                       json={"account_name": "Fabrikam", "base": {"account_name": ""}})
    assert stale.status_code == 409


def test_i2_a_stale_stakeholder_list_is_refused(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "ann")
    url = f"/api/msop/projects/{ann_project['id']}/stakeholders"
    assert client.put(url, json={"names": ["Zed"], "base": []}).status_code == 200
    stale = client.put(url, json={"names": ["Yan"], "base": []})
    assert stale.status_code == 409
    assert client.get(f"/api/msop/projects/{ann_project['id']}").json()["stakeholders"] == ["Zed"]


def test_i2_a_stale_people_list_is_refused(client, world):
    ann_project = project(world["ann"])
    sign_in(client, "kx")
    url = f"/api/msop/projects/{ann_project['id']}/assignments"
    lead = [{"person_id": world["ann"]["id"], "role": "lead"}]
    plus_ben = lead + [{"person_id": world["ben"]["id"], "role": "Analyst"}]
    assert client.put(url, json={"assignments": plus_ben, "base": lead}).status_code == 200
    stale = client.put(url, json={"assignments": lead, "base": lead})
    assert stale.status_code == 409
    now = client.get(f"/api/msop/projects/{ann_project['id']}").json()
    assert len(now["assignees"]) == 2


def test_i2_the_screen_sends_what_it_loaded(client):
    source = js("msop_project.js")
    assert source.count("base:") >= 4
    # which save carries which base (T-079 N11)
    objective = source[source.index("function objective()"):source.index("// --- timeline")]
    assert "base: {}" in objective and "stakeholders_base = loadedNames" in objective
    assert "base: loadedNames" not in objective   # one request now: the base rides in the body
    assert "base:" in source[source.index("function openPeopleDialog"):][:3000]
    phase = source[source.index('button("Save phase"'):source.index('button("Delete phase"')]
    assert "base: { name: phase.name" in phase
    milestone = source[source.index('button("Save milestone"'):source.index("const phaseNodes")]
    assert "base: { name: m.name" in milestone       # decision 026: our route, `base` not QH's `expect`


def test_n11_project_and_phase_traces_name_the_person(client, world):
    sign_in(client, "ann")
    made = client.post("/api/msop/projects", json={
        "name": "Traced", "lead_id": world["ann"]["id"], "start_date": "2026-01-05",
        "expected_end": "2026-03-05"}).json()
    assert authors("project", made["id"]) == {"ann"}
    client.put(f"/api/msop/projects/{made['id']}", json={"goal": "Why"})
    assert authors("project", made["id"]) == {"ann"}
    phase = client.post(f"/api/msop/projects/{made['id']}/phases", json={
        "name": "Build", "start_date": "2026-01-06", "end_date": "2026-01-20"}).json()
    client.put(f"/api/msop/phases/{phase['id']}", json={
        "name": "Build 2", "start_date": "2026-01-06", "end_date": "2026-01-20"})
    assert authors("phase", phase["id"]) == {"ann"}


# --- I3: Dependencies in Details --------------------------------------------------------

def test_i3_the_detail_lists_what_the_project_depends_on_and_what_waits_on_it(client, world):
    mine = project(world["ann"], "Mine")
    before = project(world["ben"], "Before")
    after = project(world["ben"], "After")
    other = project(world["ben"], "Other")
    first = db.create_dependency(before["id"], mine["id"])
    db.create_dependency(mine["id"], after["id"])
    sign_in(client, "ben")
    detail = client.get(f"/api/msop/projects/{mine['id']}").json()
    assert detail["depends_on"] == [
        {"dependency_id": first["id"], "project_id": before["id"], "name": "Before"}]
    assert detail["blocks"] == [{"project_id": after["id"], "name": "After"}]
    assert {c["id"] for c in detail["dependency_choices"]} == {other["id"]}
    assert all(set(c) == {"id", "name"} for c in detail["dependency_choices"])


def test_i3_the_screen_has_a_dependencies_line_that_uses_the_dependency_routes(client):
    source = js("msop_project.js")
    assert "Dependencies" in source
    assert 'send("POST", "/api/dependencies"' in source
    assert "`/api/dependencies/${" in source
    assert "depends_on" in source and "#/project/" in source


# --- I4: .env reaches the admin command and the seed script; no start without a path ---

@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """A temporary .env, read even under pytest (the real loader skips pytest)."""
    from app import config
    real = config.load_env
    path = tmp_path / ".env"
    monkeypatch.setattr(config, "ENV_FILE", str(path))
    monkeypatch.setattr(config, "load_env",
                        lambda target=None: real(target or config.ENV_FILE, force=True))
    monkeypatch.delenv("MSOP_DB_PATH", raising=False)
    yield path
    os.environ.pop("MSOP_DB_PATH", None)  # the loader put it there, not monkeypatch
    db.set_db_path(db.DEFAULT_DB_PATH)


def test_i4_the_admin_command_reads_the_path_from_env(env_file, tmp_path, monkeypatch):
    from app import msop_admin
    target = tmp_path / "live.db"
    env_file.write_text(f"MSOP_DB_PATH={target}\n", encoding="utf-8")
    assert msop_admin.main(["create", "--handle", "a1", "--name", "A One",
                            "--password", "fakepass-a1-12345"]) == 0
    import sqlite3
    with sqlite3.connect(target) as conn:
        assert [r[0] for r in conn.execute("SELECT handle FROM person")] == ["a1"]


def test_i4_the_server_refuses_to_start_without_a_database_path(monkeypatch):
    monkeypatch.delenv("MSOP_DB_PATH", raising=False)
    db.set_db_path(db.DEFAULT_DB_PATH)
    with pytest.raises(msop_store.DbPathError) as refused:
        with TestClient(app):
            pass
    assert "MSOP_DB_PATH" in str(refused.value)


def test_i4_the_docs_say_so():
    text = (ROOT / "MSOP.md").read_text(encoding="utf-8")
    assert "refuses to start" in text


# --- I5: no real first names under mastermind/ (copied to QH's public repo) -------------

def test_i5_no_real_team_names_under_mastermind():
    import re
    names = ["sh" + "en", "th" + "au", "er" + "ic", "ts" + "ha", "th" + "eng", "si" + "at"]
    pattern = re.compile(r"\b(" + "|".join(names) + r")\b", re.IGNORECASE)
    skip = {".venv", "node_modules", "data", "__pycache__", "vendor", ".git", "backups"}
    hits = []
    for path in ROOT.rglob("*"):
        if (not path.is_file() or skip & set(path.relative_to(ROOT).parts)
                or path.suffix not in (".py", ".md", ".js", ".html", ".css", ".json",
                                       ".txt", ".yaml", ".yml", ".sh", ".ps1")):
            continue
        if path.name == "test_msop_t078.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore")
                                      .splitlines(), 1):
            if pattern.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{number}")
    assert hits == []


# --- same-host protections (decision 021) -----------------------------------------------

def test_d021_every_response_refuses_framing(client, world):
    response = client.get("/msop/signin")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    sign_in(client, "kx")
    assert client.get("/api/msop/me").headers["X-Frame-Options"] == "DENY"
    assert client.get("/api/msop/nothing").headers["X-Frame-Options"] == "DENY"


def test_d021_the_performance_json_and_csv_are_not_stored(client, world):
    sign_in(client, "kx")
    for path in ("/api/msop/performance", "/api/msop/performance.csv",
                 "/api/msop/overview", "/api/msop/me"):
        assert client.get(path).headers["Cache-Control"] == "no-store", path


def test_d021_a_write_from_another_origin_is_refused(client, world):
    ann_project = project(world["ann"])
    msop_store.cancel_project(ann_project["id"], "2026-02-01", "Fake", "kx", date.today())
    sign_in(client, "ann")
    for origin in ("http://evil.example", "http://testserver:9999"):
        response = client.post(f"/api/msop/projects/{ann_project['id']}/reopen",
                               headers={"Origin": origin})
        assert response.status_code == 403, origin
    assert client.get(f"/api/msop/projects/{ann_project['id']}").json()["cancelled_on"]
    cross = client.post(f"/api/msop/projects/{ann_project['id']}/reopen",
                        headers={"Sec-Fetch-Site": "same-site"})
    assert cross.status_code == 403


def test_d021_a_write_from_our_own_page_goes_through(client, world):
    ann_project = project(world["ann"])
    msop_store.cancel_project(ann_project["id"], "2026-02-01", "Fake", "kx", date.today())
    sign_in(client, "ann")
    same = client.post(f"/api/msop/projects/{ann_project['id']}/reopen",
                       headers={"Origin": "http://testserver",
                                "Sec-Fetch-Site": "same-origin"})
    assert same.status_code == 200


def test_d021_sign_in_from_another_origin_is_refused(client, world):
    response = client.post("/api/msop/session", headers={"Origin": "http://evil.example"},
                           json={"handle": "ann", "password": "fake-password-1"})
    assert response.status_code == 403


def test_d021_reads_are_not_checked_for_origin(client, world):
    sign_in(client, "ann")
    assert client.get("/api/msop/me", headers={"Origin": "http://evil.example"}).status_code == 200


# --- decision 021: QH's change history and other unused reads are hidden ---------------

UNUSED_READS = ["/api/versions/project/1", "/api/versions/phase/1/anything", "/api/blame/project",
                "/api/people", "/api/portfolio", "/api/rules", "/api/late", "/api/search?q=a",
                "/api/projects", "/api/projects/1", "/api/projects/1/shift",
                "/api/projects/1/milestones", "/api/deliverables", "/api/milestones"]


@pytest.mark.parametrize("path", UNUSED_READS)
def test_d021_unused_qh_reads_answer_404(client, world, path):
    sign_in(client, "ann")
    assert client.get(path).status_code == 404


def test_d021_the_writes_the_page_uses_stay_open(client, world):
    sign_in(client, "ann")
    mine = project(world["ann"])
    phase = msop_store.create_phase(mine["id"], "Build", "2026-01-05", "2026-02-01", at=date.today())
    made = client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Go"})
    assert made.status_code != 404, made.text
    assert client.delete(f"/api/deliverables/{made.json()['id']}").status_code == 204


def test_d021_our_own_people_list_still_works(client, world):
    sign_in(client, "ann")
    assert client.get("/api/msop/people").status_code == 200


# --- N6: the overflow handler tells a path id from a body id ----------------------------

def _request(path):
    from starlette.requests import Request
    return Request({"type": "http", "method": "GET", "path": path, "headers": [],
                    "query_string": b""})


def test_n6_an_overflow_on_a_path_id_is_a_404():
    from app import msop_routes
    response = msop_routes.overflow_refusal(_request(f"/api/things/{BIG}"), OverflowError())
    assert response.status_code == 404


def test_n6_an_overflow_on_a_body_id_is_a_422():
    from app import msop_routes
    response = msop_routes.overflow_refusal(_request("/api/msop/projects"), OverflowError())
    assert response.status_code == 422


def test_n6_a_body_id_out_of_range_on_our_route_is_still_a_422(client, world):
    sign_in(client, "kx")
    response = client.post("/api/msop/projects", json={
        "name": "X", "lead_id": BIG, "start_date": "2026-01-05", "expected_end": "2026-02-05"})
    assert response.status_code == 422


# --- N5: project dates are limited to 2000 to 2100 --------------------------------------

@pytest.mark.parametrize("start,end", [("0226-01-01", "2026-02-01"),
                                       ("2026-01-01", "2101-01-01"),
                                       ("1999-12-31", "2026-01-01")])
def test_n5_create_refuses_dates_outside_2000_to_2100(client, world, start, end):
    sign_in(client, "kx")
    response = client.post("/api/msop/projects", json={
        "name": "X", "lead_id": world["ann"]["id"], "start_date": start, "expected_end": end})
    assert response.status_code == 422
    assert "2000" in response.json()["detail"]


def test_n5_the_edges_are_accepted(client, world):
    sign_in(client, "kx")
    response = client.post("/api/msop/projects", json={
        "name": "X", "lead_id": world["ann"]["id"], "start_date": "2000-01-01",
        "expected_end": "2100-12-31"})
    assert response.status_code == 201


def test_n5_edit_deadline_and_cancel_refuse_a_year_outside(client, world):
    mine = project(world["ann"])
    sign_in(client, "kx")
    base = f"/api/msop/projects/{mine['id']}"
    assert client.put(base, json={"start_date": "0226-01-01"}).status_code == 422
    assert client.post(f"{base}/deadline", json={
        "to_date": "2101-01-01", "reason": "Fake"}).status_code == 422
    assert client.post(f"{base}/cancel", json={
        "cancelled_on": "0226-01-01", "reason": "Fake"}).status_code == 422


# --- N3: a simple sign-in throttle ------------------------------------------------------

def test_n3_five_wrong_passwords_lock_that_handle_and_client_for_a_minute(client, world):
    from app import msop_auth
    clock = {"now": 1000.0}
    msop_auth.THROTTLE.clock = lambda: clock["now"]
    try:
        for _ in range(5):
            assert sign_in(client, "ann", "wrong-password-1").status_code == 401
        locked = sign_in(client, "ann", "fake-password-1")  # even the right one waits
        assert locked.status_code == 429
        assert "wait" in locked.json()["detail"].lower()
        assert "Wrong handle or password" not in locked.json()["detail"]
        # another handle from the same client is not locked by that
        assert sign_in(client, "ben", "fake-password-1").status_code == 200
        clock["now"] += 61
        assert sign_in(client, "ann", "fake-password-1").status_code == 200
    finally:
        msop_auth.THROTTLE.clock = __import__("time").monotonic


def test_n3_a_success_clears_the_count(client, world):
    for _ in range(4):
        sign_in(client, "ann", "wrong-password-1")
    assert sign_in(client, "ann", "fake-password-1").status_code == 200
    for _ in range(4):
        assert sign_in(client, "ann", "wrong-password-1").status_code == 401


def test_n3_many_handles_from_one_client_lock_the_client(client, world):
    from app import msop_auth
    for number in range(msop_auth.THROTTLE.client_limit):
        assert sign_in(client, f"nobody{number}", "wrong-password-1").status_code == 401
    assert sign_in(client, "ben", "fake-password-1").status_code == 429


def test_n3_unknown_and_known_handles_are_throttled_alike(client, world):
    for _ in range(5):
        sign_in(client, "nobody", "wrong-password-1")
    assert sign_in(client, "nobody", "wrong-password-1").status_code == 429


# --- N4: the admin command prompts for the password ------------------------------------

def test_n4_create_prompts_when_password_is_left_out(tmp_path, monkeypatch):
    import getpass
    from app import msop_admin
    answers = iter(["fakepass-prompt1", "fakepass-prompt1"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    path = str(tmp_path / "p.db")
    assert msop_admin.main(["--db", path, "create", "--handle", "pia", "--name", "Pia"]) == 0
    db.set_db_path(path)
    try:
        assert msop_store.check_login("pia", "fakepass-prompt1")
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_n4_reset_prompts_and_a_mismatch_changes_nothing(tmp_path, monkeypatch, capsys):
    import getpass
    from app import msop_admin
    path = str(tmp_path / "p.db")
    msop_admin.main(["--db", path, "create", "--handle", "pia", "--name", "Pia",
                     "--password", "fakepass-first1"])
    answers = iter(["fakepass-second1", "fakepass-other11"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    assert msop_admin.main(["--db", path, "reset", "--handle", "pia"]) == 1
    assert "do not match" in capsys.readouterr().err
    db.set_db_path(path)
    try:
        assert msop_store.check_login("pia", "fakepass-first1")
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)


def test_n4_the_docs_show_the_prompt():
    text = (ROOT / "MSOP.md").read_text(encoding="utf-8")
    assert "--password <" not in text
    assert "prompts" in text


def test_n3_the_sign_in_page_shows_the_wait_message():
    page = (STATIC / "msop_signin.html").read_text(encoding="utf-8")
    assert "429" in page


def test_n7_only_a_404_in_the_check_means_deleted():
    source = js("msop_project.js")
    start = source.index("async function missing()")
    body = source[start:source.index("const dialog =", start)]
    assert "problem.status === 404" in body
    assert "SOMETHING_WRONG" in body
    assert source.count("SOMETHING_WRONG") >= 3  # defined, returned, and checked by the callers


# --- decision 021: Comments Enlarge (source pins; node cannot run here) -----------------

def test_d021_comments_have_an_enlarge_view_that_keeps_the_send_box_and_closes_with_esc():
    source = js("msop_project.js")
    start = source.index("function commentsPanel()")
    panel = source[start:source.index("// --- assemble", start)]
    assert "view.enlarged" in panel
    assert '"Enlarge"' in panel and "✕" in panel
    assert 'role: "dialog"' in panel and '"aria-modal"' in panel
    assert '"Escape"' in panel
    assert "msop-comments-full" in panel
    assert "enlargeButton" in panel and ".focus()" in panel  # focus in, and back to the button
    assert "Write a message" in panel  # the one Send box is part of the same panel
    css = (STATIC / "msop.css").read_text(encoding="utf-8")
    assert ".msop-comments-full" in css and "position: fixed" in css[css.index(".msop-comments-full"):]


# --- decision 021: the Today window (3 weeks before to 9 weeks after) -------------------

@pytest.mark.parametrize("today,start,end", [
    (date(2026, 12, 9), "2026-11-18", "2027-02-10"),   # crosses a year end
    (date(2026, 1, 10), "2025-12-20", "2026-03-14"),   # starts the year before
    (date(2028, 2, 29), "2028-02-08", "2028-05-02"),   # a leap day
    (date(2026, 3, 1), "2026-02-08", "2026-05-03"),    # a month start, no leap year
])
def test_d021_today_window_is_21_days_before_to_63_after(today, start, end):
    from app import msop_rules
    window = msop_rules.today_window(today)
    assert (window["from"], window["to"]) == (start, end)
    assert (date.fromisoformat(end) - date.fromisoformat(start)).days == 12 * 7


def test_d021_the_gantt_opens_on_the_today_window_when_no_dates_are_given(client, world):
    from app import msop_rules
    sign_in(client, "ann")
    body = client.get("/api/msop/gantt").json()
    expected = msop_rules.today_window(date.today())
    assert (body["from"], body["to"]) == (expected["from"], expected["to"])


# --- decision 021: Week step and the Today button (window maths, run in headless Edge) ----

def _edge():
    import shutil
    for candidate in (shutil.which("msedge"), shutil.which("chrome"),
                      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _run_in_browser(tmp_path, script):
    """Load our real msop_core.js and msop_gantt.js in a headless browser, run `script`
    (which must set `out` to something JSON-able) and return it. Skips with no browser."""
    import json
    import subprocess
    browser = _edge()
    if not browser:
        pytest.skip("no headless Edge or Chrome here")
    page = tmp_path / "windows.html"
    page.write_text(
        "<html><head><meta charset=utf-8></head><body><pre id=o></pre>"
        f"<script src='{(STATIC / 'msop_core.js').as_uri()}'></script>"
        f"<script src='{(STATIC / 'msop_gantt.js').as_uri()}'></script>"
        "<script>try { const G = window.MSOP.gantt; let out; " + script
        + "; document.getElementById('o').textContent = 'RESULT:' + JSON.stringify(out); }"
        " catch (e) { document.getElementById('o').textContent = 'ERROR:' + e; }</script>"
        "</body></html>", encoding="utf-8")
    try:
        done = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
             f"--user-data-dir={tmp_path / 'profile'}", "--dump-dom", page.as_uri()],
            capture_output=True, text=True, encoding="utf-8", timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("the headless browser did not run")
    marker = done.stdout.find("RESULT:")
    if marker < 0:
        if "ERROR:" in done.stdout or "<pre" in done.stdout:
            raise AssertionError(done.stdout[-600:])
        pytest.skip("the headless browser gave no page")
    end = done.stdout.index("</pre>", marker)
    return json.loads(done.stdout[marker + 7:end])


def test_d021_week_windows_are_monday_to_sunday_across_months_and_years(tmp_path):
    out = _run_in_browser(tmp_path, '''out = ["2026-12-09", "2026-12-13", "2026-12-07",
      "2026-11-30", "2026-12-28", "2027-01-01", "2028-02-29"].map((d) => {
        const w = G.windowOf("week", d); return [w.from, w.to, G.windowLabel("week", w, d)]; })''')
    assert out == [
        ["2026-12-07", "2026-12-13", "7–13 Dec 2026"],       # a Wednesday
        ["2026-12-07", "2026-12-13", "7–13 Dec 2026"],       # the Sunday stays in its week
        ["2026-12-07", "2026-12-13", "7–13 Dec 2026"],       # the Monday starts it
        ["2026-11-30", "2026-12-06", "30 Nov – 6 Dec 2026"],  # crosses a month
        ["2026-12-28", "2027-01-03", "28 Dec 2026 – 3 Jan 2027"],  # crosses a year end
        ["2026-12-28", "2027-01-03", "28 Dec 2026 – 3 Jan 2027"],  # 1 Jan is in that week
        ["2028-02-28", "2028-03-05", "28 Feb – 5 Mar 2028"],  # a leap day
    ]


def test_d021_the_arrows_step_one_week(tmp_path):
    out = _run_in_browser(tmp_path, '''const w = G.windowOf("week", "2026-12-28");
      out = [G.stepWindow("week", w, 1), G.stepWindow("week", w, -1),
             G.stepWindow("week", G.stepWindow("week", w, 1), 1)]''')
    assert out == [{"from": "2027-01-04", "to": "2027-01-10"},
                   {"from": "2026-12-21", "to": "2026-12-27"},
                   {"from": "2027-01-11", "to": "2027-01-17"}]


def test_d021_a_week_has_a_column_per_day(tmp_path):
    out = _run_in_browser(tmp_path, '''out = G.ticks(G.windowOf("week", "2026-12-28")).map(
      (t) => [t.at, t.text])''')
    assert out[0] == ["2026-12-28", "Mon 28"] and out[-1] == ["2027-01-03", "Sun 3"]
    assert len(out) == 7


def test_d021_the_today_button_window_matches_the_servers(tmp_path):
    from app import msop_rules
    out = _run_in_browser(tmp_path, '''out = ["2026-12-09", "2026-01-10", "2028-02-29"].map(
      (d) => G.todayWindow(d))''')
    for today, got in zip((date(2026, 12, 9), date(2026, 1, 10), date(2028, 2, 29)), out):
        assert got == msop_rules.today_window(today)


def test_d021_the_unit_buttons_and_today_are_on_the_screen():
    source = js("msop_gantt.js")
    for needle in ('["week", "Week"]', 'text: "Today"', "todayWindow(localToday)",
                   "windowOf(name, localToday)"):
        assert needle in source
