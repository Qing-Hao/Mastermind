"""Own username/password sign-in, people and the admin command (decision 012)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import db, msop_admin, msop_auth, msop_store
from app.main import app
from msop_helpers import PASSWORD, make_person, sign_in


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


NOW = datetime(2026, 12, 3, 9, 0, 0, tzinfo=timezone.utc)


# --- pure: hashing and sessions ------------------------------------------

def test_hash_round_trip():
    stored = msop_auth.hash_password("correct horse")
    assert stored.startswith(f"pbkdf2_sha256${msop_auth.iteration_count()}$")
    assert msop_auth.verify_password("correct horse", stored)
    assert not msop_auth.verify_password("wrong", stored)


def test_iterations_are_fast_under_pytest():
    assert msop_auth.iteration_count() == msop_auth.TEST_ITERATIONS == 1_000


def test_iterations_are_full_outside_pytest_whatever_the_environment_says(monkeypatch):
    for name in ("MSOP_ITERATIONS", "ITERATIONS", "MSOP_AUTH"):
        monkeypatch.setenv(name, "1")
    assert msop_auth.iteration_count(modules={}) == 600_000
    assert msop_auth.ITERATIONS == 600_000


def test_full_strength_hash_verifies_and_fast_hash_verifies(monkeypatch):
    monkeypatch.setattr(msop_auth, "iteration_count", lambda modules=None: 600_000)
    strong = msop_auth.hash_password("correct horse")
    monkeypatch.undo()
    fast = msop_auth.hash_password("correct horse")
    assert strong.startswith("pbkdf2_sha256$600000$")
    assert fast.startswith("pbkdf2_sha256$1000$")
    assert msop_auth.verify_password("correct horse", strong)
    assert msop_auth.verify_password("correct horse", fast)
    assert not msop_auth.verify_password("wrong", strong)


def test_hash_is_salted():
    assert msop_auth.hash_password("same") != msop_auth.hash_password("same")


def test_empty_or_malformed_stored_hash_never_verifies():
    assert not msop_auth.verify_password("", "")
    assert not msop_auth.verify_password("x", "")
    assert not msop_auth.verify_password("x", "not-a-hash")


def test_session_expires_after_8_hours():
    session = msop_auth.new_session(7, NOW)
    assert msop_auth.session_valid(session, NOW + timedelta(hours=8))
    assert not msop_auth.session_valid(
        session, NOW + timedelta(hours=8, seconds=1))


# --- the routes -----------------------------------------------------------

def test_short_password_refused(client):
    make_person("avery", is_admin=True)
    sign_in(client, "avery")
    response = client.post("/api/msop/people", json={
        "handle": "ali", "display_name": "Ali", "password": "123456789"})
    assert response.status_code == 422
    assert "password" in response.text
    assert msop_store.find_by_handle("ali") is None


def test_api_needs_session(client):
    assert client.get("/api/export").status_code == 401


def test_page_redirects_to_sign_in(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code in (302, 303, 307)
    assert response.headers["location"] == "/msop/signin"


def test_sign_in_page_and_assets_need_no_session(client):
    assert client.get("/msop/signin").status_code == 200
    assert client.get("/static/app.js").status_code == 200


def test_sign_in_then_me(client):
    make_person("ali", "Ali Fake")
    assert sign_in(client, "ali").status_code == 200
    me = client.get("/api/msop/me")
    assert me.status_code == 200
    assert me.json() == {"id": me.json()["id"], "handle": "ali",
                         "display_name": "Ali Fake", "is_manager": False,
                         "is_admin": False, "echo": ""}


def test_handle_is_case_insensitive_at_sign_in(client):
    make_person("ali")
    assert sign_in(client, "ALI").status_code == 200


def test_wrong_password_401(client):
    make_person("ali")
    assert sign_in(client, "ali", "not-the-password").status_code == 401
    assert client.get("/api/msop/me").status_code == 401


def test_unknown_handle_401(client):
    assert sign_in(client, "nobody").status_code == 401


def test_person_without_password_cannot_sign_in(client):
    with db.connect() as c:
        c.execute("INSERT INTO person (handle) VALUES ('legacy')")
    assert sign_in(client, "legacy", "").status_code == 401
    assert sign_in(client, "legacy", PASSWORD).status_code == 401


def test_disabled_person_cannot_sign_in(client):
    person = make_person("ali")
    assert sign_in(client, "ali").status_code == 200
    msop_store.set_disabled(person["id"], True)
    # the cookie already issued is refused on the next request
    assert client.get("/api/msop/me").status_code == 401
    assert client.get("/api/export").status_code == 401
    client.cookies.clear()
    assert sign_in(client, "ali").status_code == 401


def test_tampered_cookie_refused(client):
    make_person("ali")
    sign_in(client, "ali")
    value = client.cookies.get(msop_auth.SESSION_COOKIE)
    client.cookies.set(msop_auth.SESSION_COOKIE, value[:-3] + "AAA")
    assert client.get("/api/msop/me").status_code == 401


def test_sign_out(client):
    make_person("ali")
    sign_in(client, "ali")
    assert client.delete("/api/msop/session").status_code == 200
    assert client.get("/api/msop/me").status_code == 401


def test_change_own_password(client):
    make_person("ali")
    sign_in(client, "ali")
    bad = client.put("/api/msop/me/password",
                     json={"current": "wrong-wrong-1", "new": "brand-new-pass-1"})
    assert bad.status_code == 403
    short = client.put("/api/msop/me/password",
                       json={"current": PASSWORD, "new": "short"})
    assert short.status_code == 422
    ok = client.put("/api/msop/me/password",
                    json={"current": PASSWORD, "new": "brand-new-pass-1"})
    assert ok.status_code == 200
    client.cookies.clear()
    assert sign_in(client, "ali", PASSWORD).status_code == 401
    assert sign_in(client, "ali", "brand-new-pass-1").status_code == 200


def test_only_admin_creates_people(client):
    make_person("ali")
    sign_in(client, "ali")
    response = client.post("/api/msop/people", json={
        "handle": "bo", "display_name": "Bo", "password": PASSWORD})
    assert response.status_code == 403
    assert msop_store.find_by_handle("bo") is None


def test_admin_creates_person_who_can_sign_in(client):
    make_person("avery", is_admin=True)
    sign_in(client, "avery")
    response = client.post("/api/msop/people", json={
        "handle": "kx", "display_name": "KX", "password": PASSWORD,
        "is_manager": True})
    assert response.status_code == 201
    assert response.json()["is_manager"] is True
    client.cookies.clear()
    assert sign_in(client, "kx").status_code == 200
    assert client.get("/api/msop/me").json()["is_manager"] is True


def test_duplicate_handle_409(client):
    make_person("avery", is_admin=True)
    sign_in(client, "avery")
    response = client.post("/api/msop/people", json={
        "handle": "AVERY", "display_name": "X", "password": PASSWORD})
    assert response.status_code == 409


def test_only_admin_edits_people(client):
    make_person("ali")
    bo = make_person("bo")
    sign_in(client, "ali")
    response = client.put(f"/api/msop/people/{bo['id']}",
                          json={"is_admin": True})
    assert response.status_code == 403
    assert not msop_store.get_person(bo["id"])["is_admin"]


def test_admin_edits_renames_resets_and_disables(client):
    make_person("avery", is_admin=True)
    bo = make_person("bo")
    sign_in(client, "avery")
    url = f"/api/msop/people/{bo['id']}"
    assert client.put(url, json={"display_name": "Bo Renamed",
                                 "is_manager": True}).status_code == 200
    assert client.put(url, json={"password": "short"}).status_code == 422
    assert client.put(url, json={"password": "reset-pass-123"}).status_code == 200
    assert client.put(url, json={"disabled": True}).status_code == 200
    person = msop_store.get_person(bo["id"])
    assert person["display_name"] == "Bo Renamed"
    assert person["is_manager"] and person["disabled"]
    client.cookies.clear()
    assert sign_in(client, "bo", "reset-pass-123").status_code == 401
    # the leaver stays in the database, history intact
    assert msop_store.find_by_handle("bo") is not None


def test_cannot_remove_the_only_enabled_admin(client):
    avery = make_person("avery", is_admin=True)
    sign_in(client, "avery")
    url = f"/api/msop/people/{avery['id']}"
    assert client.put(url, json={"disabled": True}).status_code == 409
    assert client.put(url, json={"is_admin": False}).status_code == 409
    assert msop_store.get_person(avery["id"])["is_admin"]


def test_list_people_hides_disabled_and_accountless(client):
    make_person("avery", is_admin=True)
    make_person("gone")
    msop_store.set_disabled(msop_store.find_by_handle("gone")["id"], True)
    with db.connect() as c:
        c.execute("INSERT INTO person (handle) VALUES ('nopass')")
    sign_in(client, "avery")
    handles = [p["handle"] for p in client.get("/api/msop/people").json()]
    assert handles == ["avery"]
    assert [p["handle"] for p in msop_store.list_people(include_disabled=True)
            if p["handle"] == "gone"] == ["gone"]


def test_hidden_qh_routes_404(client):
    make_person("ali")
    sign_in(client, "ali")
    for path in ("/api/sprints", "/api/graph", "/api/template",
                 "/api/issues", "/api/mine", "/api/workload",
                 "/api/fortnight", "/api/quarter-goals", "/api/sso",
                 "/auth/signin", "/auth/status"):
        assert client.get(path).status_code == 404, path


def test_no_route_returns_password_hash(client):
    make_person("kx", is_manager=True)
    make_person("ali")
    sign_in(client, "kx")
    # QH's /api/people and /api/search are hidden now (decision 021).
    for path in ("/api/msop/people", "/api/msop/me", "/api/export"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "pbkdf2_sha256" not in response.text, path
        assert "password_hash" not in response.text, path


# --- the test-only switch -------------------------------------------------

def test_msop_auth_off_ignored_outside_pytest(client, monkeypatch):
    monkeypatch.setenv("MSOP_AUTH", "off")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert client.get("/api/export").status_code == 401


def test_msop_auth_off_honoured_under_pytest(client, monkeypatch):
    monkeypatch.setenv("MSOP_AUTH", "off")
    assert client.get("/api/projects").status_code == 200


# --- the admin command ----------------------------------------------------

def test_admin_cli_create_then_reset(tmp_path, capsys):
    path = str(tmp_path / "cli.db")
    code = msop_admin.main(["--db", path, "create", "--handle", "avery",
                            "--name", "Avery", "--password", PASSWORD,
                            "--manager", "--admin"])
    assert code == 0
    db.set_db_path(path)
    try:
        person = msop_store.find_by_handle("avery")
        assert person["is_manager"] and person["is_admin"]
        assert msop_store.check_login("avery", PASSWORD)["id"] == person["id"]
        code = msop_admin.main(["--db", path, "reset", "--handle", "avery",
                                "--password", "another-pass-12"])
        assert code == 0
        assert msop_store.check_login("avery", PASSWORD) is None
        assert msop_store.check_login("avery", "another-pass-12")
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)
    assert PASSWORD not in capsys.readouterr().out


def test_admin_cli_refuses_short_password_and_unknown_handle(tmp_path, capsys):
    path = str(tmp_path / "cli.db")
    assert msop_admin.main(["--db", path, "create", "--handle", "a",
                            "--name", "A", "--password", "short"]) == 1
    assert msop_admin.main(["--db", path, "reset", "--handle", "nobody",
                            "--password", PASSWORD]) == 1
    db.set_db_path(db.DEFAULT_DB_PATH)


# --- T-037: a copied cookie dies with the session (audit I1) ----------------

def _copied_cookie(client):
    return client.cookies.get(msop_auth.SESSION_COOKIE)


def _replay(client, cookie):
    """Send `cookie` as a stranger who copied it would."""
    client.cookies.clear()
    client.cookies.set(msop_auth.SESSION_COOKIE, cookie)
    return client.get("/api/msop/me").status_code


def test_copied_cookie_works_before_anything_happens(client):
    make_person("ali")
    sign_in(client, "ali")
    assert _replay(client, _copied_cookie(client)) == 200


def test_copied_cookie_stops_after_sign_out(client):
    make_person("ali")
    sign_in(client, "ali")
    cookie = _copied_cookie(client)
    client.delete("/api/msop/session")
    assert _replay(client, cookie) == 401


def test_copied_cookie_stops_after_own_password_change(client):
    make_person("ali")
    sign_in(client, "ali")
    cookie = _copied_cookie(client)
    client.put("/api/msop/me/password",
               json={"current": PASSWORD, "new": "brand-new-pass-1"})
    assert _replay(client, cookie) == 401


def test_own_password_change_keeps_this_session_signed_in(client):
    make_person("ali")
    sign_in(client, "ali")
    client.put("/api/msop/me/password",
               json={"current": PASSWORD, "new": "brand-new-pass-1"})
    assert client.get("/api/msop/me").status_code == 200


def test_copied_cookie_stops_after_admin_reset(client):
    make_person("avery", is_admin=True)
    ali = make_person("ali")
    sign_in(client, "ali")
    cookie = _copied_cookie(client)
    client.cookies.clear()
    sign_in(client, "avery")
    client.put(f"/api/msop/people/{ali['id']}", json={"password": "reset-pass-123"})
    assert _replay(client, cookie) == 401


def test_copied_cookie_stays_dead_when_person_is_disabled_then_enabled(client):
    ali = make_person("ali")
    sign_in(client, "ali")
    cookie = _copied_cookie(client)
    msop_store.set_disabled(ali["id"], True)
    assert _replay(client, cookie) == 401
    msop_store.set_disabled(ali["id"], False)
    assert _replay(client, cookie) == 401


def test_cookie_without_a_version_is_refused(client):
    from app import auth
    ali = make_person("ali")
    payload = msop_auth.new_session(ali["id"], datetime.now(timezone.utc))
    payload.pop("ver", None)
    cookie = auth.seal(payload, auth.session_key(db.get_settings()))
    assert _replay(client, cookie) == 401


# --- T-037: small audit fixes ----------------------------------------------

def test_auth_off_needs_pytest_loaded_as_well(client):
    environ = {"MSOP_AUTH": "off", "PYTEST_CURRENT_TEST": "x"}
    assert msop_auth.auth_switched_off(environ)
    assert not msop_auth.auth_switched_off(environ, modules={})


def test_upsert_person_never_returns_the_hash(client):
    make_person("ali")
    row = db.upsert_person(None, "ali", "Ali")
    assert "password_hash" not in row


def test_row_without_a_password_still_costs_a_hash_check(client, monkeypatch):
    with db.connect() as c:
        c.execute("INSERT INTO person (handle) VALUES ('legacy')")
    calls = []
    real = msop_auth.verify_password
    monkeypatch.setattr(msop_auth, "verify_password",
                        lambda *a: calls.append(a) or real(*a))
    assert msop_store.check_login("legacy", PASSWORD) is None
    assert len(calls) == 1
