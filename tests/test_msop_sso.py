"""Decision 027 (T-091): Keycloak sign-in as a second way to get `msop_session`.

The realm is a stub behind `auth.http_client`. Fake people only.
"""

import base64
import json
import logging
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app import auth, db, msop_store
from app.main import app
from msop_helpers import PASSWORD, make_person, sign_in

ISSUER = "https://sso.example.test/realms/fake"
CLIENT_ID = "msop-fake"
SECRET = "fake-secret-value-1234567890"
REDIRECT = "http://testserver/msop/sso/callback"


def b64(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def make_token(claims):
    return f"{b64({'alg': 'none'})}.{b64(claims)}.sig"


class Realm:
    """What the stubbed Keycloak says. Tests change fields before the callback."""

    def __init__(self):
        self.sub = "sub-ann"
        self.username = "ann.fake"
        self.nonce = None            # None = echo the nonce of the login that started it
        self.audience = CLIENT_ID
        self.issuer = ISSUER
        self.expires_in = 300
        self.azp = None
        self.token_endpoint = f"{ISSUER}/protocol/openid-connect/token"
        self.token_status = 200
        self.last_nonce = None
        self.token_posts = []
        self.raw_metadata = None     # N4: a discovery answer that is not the usual object
        self.raw_id_token = None     # N4: an id_token that is not a usual JWT string
        self.auth_endpoint = f"{ISSUER}/protocol/openid-connect/auth"
        self.end_session = f"{ISSUER}/protocol/openid-connect/logout"
        self.metadata_issuer = ISSUER

    def metadata(self):
        if self.raw_metadata is not None:
            return self.raw_metadata
        data = {"issuer": self.metadata_issuer,
                "authorization_endpoint": self.auth_endpoint,
                "token_endpoint": self.token_endpoint}
        if self.end_session:
            data["end_session_endpoint"] = self.end_session
        return data

    def handler(self, request):
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json=self.metadata())
        if request.method == "POST":
            self.token_posts.append(dict(httpx.QueryParams(request.content.decode())))
            if self.token_status != 200:
                return httpx.Response(self.token_status, text="invalid_grant")
            claims = {"iss": self.issuer, "aud": self.audience, "sub": self.sub,
                      "preferred_username": self.username,
                      "exp": int(time.time()) + self.expires_in,
                      "nonce": self.nonce if self.nonce is not None else self.last_nonce}
            if self.azp:
                claims["azp"] = self.azp
            if self.raw_id_token is not None:
                return httpx.Response(200, json={"id_token": self.raw_id_token})
            return httpx.Response(200, json={"id_token": make_token(claims)})
        return httpx.Response(404)


@pytest.fixture
def realm(monkeypatch):
    stub = Realm()
    monkeypatch.setattr(auth, "http_client",
                        lambda timeout=10: httpx.Client(transport=httpx.MockTransport(stub.handler)))
    for name, value in (("MSOP_SSO", "on"), ("MSOP_OIDC_ISSUER", ISSUER),
                        ("MSOP_OIDC_CLIENT_ID", CLIENT_ID), ("MSOP_OIDC_SECRET", SECRET),
                        ("MSOP_OIDC_REDIRECT_URI", REDIRECT)):
        monkeypatch.setenv(name, value)
    return stub


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.fixture
def people(client):
    return {"admin": make_person("root", is_admin=True),
            "ann": make_person("ann"),
            "ben": make_person("ben"),
            "kx": make_person("kx", is_manager=True)}


def set_username(person, username):
    with db.connect() as connection:
        connection.execute("UPDATE person SET sso_username = ? WHERE id = ?",
                           (username, person["id"]))


def start(client, realm, path="/msop/sso/login"):
    """GET the login route; returns (response, state)."""
    response = client.get(path, follow_redirects=False)
    state = None
    if response.status_code in (302, 303, 307):
        query = parse_qs(urlsplit(response.headers["location"]).query)
        state = query["state"][0]
        realm.last_nonce = query["nonce"][0]
    return response, state


def finish(client, state, code="fake-code", **extra):
    query = {"code": code, "state": state, **extra}
    return client.get("/msop/sso/callback", params=query, follow_redirects=False)


def sso_sign_in(client, realm):
    response, state = start(client, realm)
    assert response.status_code in (302, 303, 307), response.text
    return finish(client, state)


def refused_with(response):
    assert response.status_code == 303, response.status_code
    target = urlsplit(response.headers["location"])
    assert target.path == "/msop/signin"
    assert "msop_session" not in response.cookies
    return parse_qs(target.query).get("sso_error", [""])[0]


# --- schema -----------------------------------------------------------------

def test_person_has_sso_columns_and_a_unique_subject(client):
    with db.connect() as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(person)")}
        assert {"sso_username", "sso_subject"} <= columns
        connection.execute("INSERT INTO person (handle, sso_subject) VALUES ('a', 'x')")
        connection.execute("INSERT INTO person (handle) VALUES ('b')")
        connection.execute("INSERT INTO person (handle) VALUES ('c')")   # two NULLs are fine
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO person (handle, sso_subject) VALUES ('d', 'x')")
        default = connection.execute(
            "SELECT sso_username FROM person WHERE handle = 'b'").fetchone()[0]
    assert default == ""


# --- off by default ---------------------------------------------------------

def test_sso_off_routes_answer_404_and_page_has_no_button(client, people, monkeypatch):
    monkeypatch.delenv("MSOP_SSO", raising=False)
    assert client.get("/msop/sso/login", follow_redirects=False).status_code == 404
    assert client.get("/msop/sso/callback?code=a&state=b", follow_redirects=False).status_code == 404
    assert "/msop/sso/login" not in client.get("/msop/signin").text


@pytest.mark.parametrize("value", ["off", "true", "1", ""])
def test_anything_but_on_is_off(client, monkeypatch, value):
    monkeypatch.setenv("MSOP_SSO", value)
    assert client.get("/msop/sso/login", follow_redirects=False).status_code == 404


def test_button_shows_when_on(client, realm):
    html = client.get("/msop/signin").text
    assert 'href="/msop/sso/login"' in html
    assert "Sign in with company account" in html
    assert 'id="form"' in html     # password sign-in stays


def test_qh_gate_stays_hidden(client, realm, people):
    assert client.get("/auth/login", follow_redirects=False).status_code == 404
    assert client.get("/api/sso", follow_redirects=False).status_code == 404


# --- login ------------------------------------------------------------------

def test_login_redirects_to_the_realm_with_state_and_nonce(client, realm):
    response, state = start(client, realm)
    assert response.status_code in (302, 303, 307)
    location = response.headers["location"]
    assert location.startswith(f"{ISSUER}/protocol/openid-connect/auth?")
    query = parse_qs(urlsplit(location).query)
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [REDIRECT]
    assert query["response_type"] == ["code"]
    assert state and query["nonce"][0]
    cookie = response.headers["set-cookie"].lower()
    assert "msop_sso_tx=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert SECRET not in location and SECRET not in response.headers["set-cookie"]


def test_login_with_unreachable_realm_is_a_plain_refusal(client, realm, monkeypatch):
    def broken(request):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(auth, "http_client",
                        lambda timeout=10: httpx.Client(transport=httpx.MockTransport(broken)))
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "unavailable"


def test_login_when_not_configured_is_a_plain_refusal(client, realm, monkeypatch):
    monkeypatch.delenv("MSOP_OIDC_SECRET")
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "config"


# --- callback: the happy path ----------------------------------------------

def test_first_sign_in_links_the_sub_then_later_sign_ins_match_on_it(client, realm, people):
    set_username(people["ann"], "Ann.Fake")        # typed by the admin, mixed case
    realm.username = "ann.fake"
    done = sso_sign_in(client, realm)
    assert done.status_code == 303 and done.headers["location"] == "/"
    assert "msop_session" in done.cookies
    me = client.get("/api/msop/me")
    assert me.status_code == 200 and me.json()["handle"] == "ann"
    with db.connect() as connection:
        stored = connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0]
    assert stored == "sub-ann"

    client.cookies.clear()
    realm.username = "renamed.in.realm"            # the username changed; the sub did not
    again = sso_sign_in(client, realm)
    assert again.status_code == 303 and "msop_session" in again.cookies
    assert client.get("/api/msop/me").json()["handle"] == "ann"


def test_the_code_exchange_carries_the_secret_to_the_realm_only(client, realm, people):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)
    assert realm.token_posts[0]["client_secret"] == SECRET
    assert realm.token_posts[0]["redirect_uri"] == REDIRECT


def test_destination_survives_and_foreign_ones_do_not(client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm, "/msop/sso/login?next=/%23/gantt")
    assert finish(client, state).headers["location"] == "/#/gantt"
    client.cookies.clear()
    response, state = start(client, realm, "/msop/sso/login?next=https://evil.example/x")
    assert finish(client, state).headers["location"] == "/"
    client.cookies.clear()
    response, state = start(client, realm, "/msop/sso/login?next=//evil.example/x")
    assert finish(client, state).headers["location"] == "/"


def test_sso_session_keeps_the_ticks_and_the_session_rules(client, realm, people):
    set_username(people["kx"], "kx.fake")
    realm.sub, realm.username = "sub-kx", "kx.fake"
    sso_sign_in(client, realm)
    me = client.get("/api/msop/me").json()
    assert me["is_manager"] is True and me["is_admin"] is False
    # the admin disables them: the session dies at once, as for a password session
    msop_store.set_disabled(people["kx"]["id"], True)
    assert client.get("/api/msop/me").status_code == 401


def test_a_plain_member_gets_the_same_refusals(client, realm, people):
    set_username(people["ben"], "ben.fake")
    realm.sub, realm.username = "sub-ben", "ben.fake"
    sso_sign_in(client, realm)
    assert client.get("/api/msop/people?include_disabled=true").status_code == 200
    assert client.post("/api/msop/people", json={"handle": "x", "display_name": "X",
                                                 "password": PASSWORD}).status_code == 403
    assert client.put("/api/settings", json={}).status_code == 403


# --- callback: refusals -----------------------------------------------------

def test_unknown_user_is_refused_and_nothing_is_created(client, realm, people):
    realm.sub, realm.username = "sub-nobody", "nobody.fake"
    before = len(msop_store.list_people(include_disabled=True))
    code = refused_with(sso_sign_in(client, realm))
    assert code == "unknown"
    assert len(msop_store.list_people(include_disabled=True)) == before
    assert "Ask the admin to add you." in client.get(f"/msop/signin?sso_error={code}").text


def test_blank_username_claim_matches_nobody_even_a_blank_row(client, realm, people):
    realm.sub, realm.username = "sub-x", ""
    assert refused_with(sso_sign_in(client, realm)) == "unknown"


def test_disabled_person_is_refused_by_username_and_not_linked(client, realm, people):
    set_username(people["ann"], "ann.fake")
    msop_store.set_disabled(people["ann"]["id"], True)
    assert refused_with(sso_sign_in(client, realm)) == "disabled"
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] is None


def test_disabled_person_is_refused_by_sub(client, realm, people):
    set_username(people["ann"], "ann.fake")
    assert sso_sign_in(client, realm).status_code == 303
    client.cookies.clear()
    msop_store.set_disabled(people["ann"]["id"], True)
    assert refused_with(sso_sign_in(client, realm)) == "disabled"


def test_a_row_linked_to_another_sub_is_not_taken_over(client, realm, people):
    set_username(people["ann"], "ann.fake")
    assert sso_sign_in(client, realm).status_code == 303      # sub-ann owns the row
    client.cookies.clear()
    realm.sub = "sub-impostor"                                  # same username, other account
    assert refused_with(sso_sign_in(client, realm)) == "linked"
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] == "sub-ann"


def test_sub_match_wins_over_username_match(client, realm, people):
    set_username(people["ann"], "ann.fake")
    set_username(people["ben"], "ben.fake")
    realm.sub, realm.username = "sub-ben", "ben.fake"
    sso_sign_in(client, realm)                                  # ben linked to sub-ben
    client.cookies.clear()
    realm.username = "ann.fake"                                 # sub-ben now claims ann's name
    assert sso_sign_in(client, realm).status_code == 303
    assert client.get("/api/msop/me").json()["handle"] == "ben"
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] is None


def test_a_password_less_row_cannot_sign_in_through_sso(client, realm):
    with db.connect() as connection:
        connection.execute("INSERT INTO person (handle, sso_username) VALUES ('ghost', 'ghost.fake')")
    realm.sub, realm.username = "sub-ghost", "ghost.fake"
    assert refused_with(sso_sign_in(client, realm)) == "unknown"


def test_bad_state_is_refused(client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    assert refused_with(finish(client, "not-" + state)) == "state"


def test_missing_transaction_cookie_is_refused(client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    client.cookies.clear()
    assert refused_with(finish(client, state)) == "state"


def test_a_callback_cannot_be_replayed(client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    assert finish(client, state).status_code == 303
    client.cookies.clear()
    assert refused_with(finish(client, state)) == "state"


def test_tampered_transaction_cookie_is_refused(client, realm, people):
    response, state = start(client, realm)
    client.cookies.set("msop_sso_tx", "AAAA.BBBB")
    assert refused_with(finish(client, state)) == "state"


def test_expired_transaction_cookie_is_refused(client, realm, people, monkeypatch):
    response, state = start(client, realm)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 3600)
    assert refused_with(finish(client, state)) == "state"


@pytest.mark.parametrize("field, value, code", [
    ("nonce", "some-other-nonce", "token"),
    ("audience", "another-client", "token"),
    ("issuer", "https://elsewhere.example.test/realms/x", "token"),
    ("expires_in", -3600, "token"),
])
def test_a_token_that_fails_its_checks_is_refused(client, realm, people, field, value, code):
    set_username(people["ann"], "ann.fake")
    setattr(realm, field, value)
    assert refused_with(sso_sign_in(client, realm)) == code
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] is None


def test_a_token_issued_to_another_party_is_refused(client, realm, people):
    set_username(people["ann"], "ann.fake")
    realm.azp = "another-client"
    assert refused_with(sso_sign_in(client, realm)) == "token"


def test_a_token_without_a_sub_is_refused(client, realm, people):
    set_username(people["ann"], "ann.fake")
    realm.sub = ""
    assert refused_with(sso_sign_in(client, realm)) == "token"


def test_http_token_endpoint_is_refused(client, realm, people, monkeypatch):
    monkeypatch.delenv("MASTERMIND_OIDC_ALLOW_HTTP", raising=False)
    set_username(people["ann"], "ann.fake")
    # refused before the browser is even sent to the realm
    realm.token_endpoint = "http://sso.example.test/token"
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "token"
    # and, if the realm changes its mind mid-flow, at the exchange
    realm.token_endpoint = f"{ISSUER}/protocol/openid-connect/token"
    response, state = start(client, realm)
    realm.token_endpoint = "http://sso.example.test/token"
    assert refused_with(finish(client, state)) == "token"
    assert realm.token_posts == []         # the secret was never sent over http


def test_token_endpoint_refusal_is_plain_and_hides_the_secret(client, realm, people):
    set_username(people["ann"], "ann.fake")
    realm.token_status = 400
    response = sso_sign_in(client, realm)
    assert refused_with(response) == "token"
    assert SECRET not in response.headers["location"]


def test_realm_error_param_is_a_plain_refusal(client, realm, people):
    response, state = start(client, realm)
    done = client.get("/msop/sso/callback", params={"error": "access_denied", "state": state},
                      follow_redirects=False)
    assert refused_with(done) == "cancelled"


def test_the_error_code_is_looked_up_never_echoed(client, realm):
    html = client.get("/msop/signin?sso_error=<script>alert(1)</script>").text
    assert "<script>alert(1)" not in html
    assert "Ask the admin to add you." in client.get("/msop/signin?sso_error=unknown").text


# --- the secret stays out ---------------------------------------------------

def test_secret_is_in_no_log_no_export_no_page(client, realm, people, caplog):
    set_username(people["ann"], "ann.fake")
    caplog.set_level(logging.DEBUG)
    assert sso_sign_in(client, realm).status_code == 303
    realm.token_status = 400
    client.cookies.clear()
    set_username(people["ben"], "ben.fake")
    sso_sign_in(client, realm)
    assert SECRET not in caplog.text
    client.cookies.clear()
    sign_in(client, "kx")
    assert SECRET not in client.get("/api/export").text
    assert SECRET not in client.get("/api/msop/people?include_disabled=true").text
    assert SECRET not in client.get("/msop/signin").text
    with db.connect() as connection:
        dump = "\n".join(connection.iterdump())
    assert SECRET not in dump


# --- sign-out ---------------------------------------------------------------

def test_sso_sign_out_goes_through_the_realm(client, realm, people):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)
    answer = client.delete("/api/msop/session").json()
    url = urlsplit(answer["logout_url"])
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ISSUER}/protocol/openid-connect/logout"
    query = parse_qs(url.query)
    assert query["post_logout_redirect_uri"] == ["http://testserver/msop/signin"]
    assert query["client_id"] == [CLIENT_ID]
    assert client.get("/api/msop/me").status_code == 401


def test_password_sign_out_is_unchanged(client, realm, people):
    assert sign_in(client, "ann").status_code == 200
    assert client.delete("/api/msop/session").json() == {"ok": True}


def test_sso_sign_out_survives_an_unreachable_realm(client, realm, people, monkeypatch):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)

    def broken(request):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(auth, "http_client",
                        lambda timeout=10: httpx.Client(transport=httpx.MockTransport(broken)))
    answer = client.delete("/api/msop/session").json()
    assert answer.get("logout_url") in (None, "") and answer["ok"] is True
    assert client.get("/api/msop/me").status_code == 401


# --- the admin's field ------------------------------------------------------

def test_admin_sets_the_username_on_create_and_edit(client, people):
    sign_in(client, "root")
    made = client.post("/api/msop/people", json={
        "handle": "cy", "display_name": "Cy", "password": PASSWORD,
        "sso_username": "  cy.fake "})
    assert made.status_code == 201 and made.json()["sso_username"] == "cy.fake"
    edited = client.put(f"/api/msop/people/{made.json()['id']}", json={"sso_username": "cy.two"})
    assert edited.json()["sso_username"] == "cy.two"
    cleared = client.put(f"/api/msop/people/{made.json()['id']}", json={"sso_username": ""})
    assert cleared.json()["sso_username"] == ""


def test_the_subject_is_never_returned(client, people):
    sign_in(client, "root")
    for person in client.get("/api/msop/people?include_disabled=true").json():
        assert "sso_subject" not in person


def test_duplicate_username_is_refused_case_insensitively(client, people):
    sign_in(client, "root")
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "Shared.Fake"})
    clash = client.put(f"/api/msop/people/{people['ben']['id']}", json={"sso_username": "shared.fake"})
    assert clash.status_code == 409 and "sso_username" in clash.json()["detail"]


def test_overlong_username_is_refused(client, people):
    sign_in(client, "root")
    r = client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "x" * 201})
    assert r.status_code == 422


def test_only_the_admin_may_set_it_and_others_do_not_see_it(client, people):
    set_username(people["ben"], "ben.fake")
    sign_in(client, "ann")
    assert client.put(f"/api/msop/people/{people['ben']['id']}",
                      json={"sso_username": "mine"}).status_code == 403
    listed = client.get("/api/msop/people").json()
    assert all("sso_username" not in person for person in listed)


def test_edits_to_the_username_are_in_the_change_history(client, people):
    sign_in(client, "root")
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "ann.one"})
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "ann.two"})
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT field, old_value, new_value, author FROM item_version"
            " WHERE entity = 'person' AND entity_id = ? ORDER BY id",
            (people["ann"]["id"],)).fetchall()
    assert [tuple(r) for r in rows] == [("sso_username", "", "ann.one", "root"),
                                         ("sso_username", "ann.one", "ann.two", "root")]


def test_changing_the_username_clears_the_link(client, realm, people):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)
    client.cookies.clear()
    sign_in(client, "root")
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "ann.new"})
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] is None


def test_unrelated_edits_keep_the_link(client, realm, people):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)
    client.cookies.clear()
    sign_in(client, "root")
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"display_name": "Ann F"})
    client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "ann.fake"})
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject FROM person WHERE handle = 'ann'").fetchone()[0] == "sub-ann"


# --- the page and the shell, read as source ---------------------------------

def test_people_page_and_shell_source_know_the_field_and_the_logout_url():
    from pathlib import Path
    static = Path(__file__).resolve().parent.parent / "app" / "static"
    assert "Keycloak username" in (static / "msop_people.js").read_text(encoding="utf-8")
    assert "logout_url" in (static / "msop_shell.js").read_text(encoding="utf-8")


# --- in a browser -----------------------------------------------------------

def test_in_a_browser_the_button_shows_only_when_sso_is_on(client, realm, tmp_path, monkeypatch):
    from msop_browser import dump_page
    on = dump_page(tmp_path, "/msop/signin")
    assert 'href="/msop/sso/login"' in on and "Sign in with company account" in on
    monkeypatch.setenv("MSOP_SSO", "off")
    off = dump_page(tmp_path, "/msop/signin")
    assert "/msop/sso/login" not in off and 'id="form"' in off


# --- T-093: the T-092 findings ----------------------------------------------

def test_i1_an_http_issuer_counts_as_not_configured(client, realm, people, monkeypatch):
    set_username(people["ann"], "ann.fake")
    monkeypatch.setenv("MSOP_OIDC_ISSUER", "http://sso.example.test/realms/fake")
    assert "/msop/sso/login" not in client.get("/msop/signin").text
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "config"
    # a started flow, so the state check passes and the callback's own config check decides
    monkeypatch.setenv("MSOP_OIDC_ISSUER", ISSUER)
    response, state = start(client, realm)
    monkeypatch.setenv("MSOP_OIDC_ISSUER", "http://sso.example.test/realms/fake")
    assert refused_with(finish(client, state)) == "config"
    assert realm.token_posts == []


def test_i1_http_issuer_with_a_rewritten_token_endpoint_never_gets_the_secret(
        client, realm, people, monkeypatch):
    """T-092's repro."""
    set_username(people["ann"], "ann.fake")
    monkeypatch.setenv("MSOP_OIDC_ISSUER", "http://sso.example.test/realms/fake")
    realm.token_endpoint = "https://other.example.test/token"
    response = client.get("/msop/sso/login", follow_redirects=False)
    assert refused_with(response) == "config"
    assert realm.token_posts == []


def test_i1_a_discovery_issuer_that_differs_is_refused(client, realm, people):
    set_username(people["ann"], "ann.fake")
    realm.metadata_issuer = "https://evil.example.test/realms/fake"
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "token"
    assert realm.token_posts == []


def test_i1_a_discovery_issuer_differing_at_the_exchange_never_gets_the_secret(
        client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    realm.metadata_issuer = "https://evil.example.test/realms/fake"
    assert refused_with(finish(client, state)) == "token"
    assert realm.token_posts == []


def test_i1_a_trailing_slash_on_the_configured_issuer_is_fine(client, realm, people, monkeypatch):
    set_username(people["ann"], "ann.fake")
    monkeypatch.setenv("MSOP_OIDC_ISSUER", ISSUER + "/")
    realm.metadata_issuer = ISSUER
    realm.issuer = ISSUER            # Keycloak's own `iss` carries no slash
    assert sso_sign_in(client, realm).status_code == 303
    assert "msop_session" in client.cookies


def test_i1_an_http_authorization_endpoint_is_refused(client, realm, people):
    realm.auth_endpoint = "http://sso.example.test/auth"
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "token"


def test_i1_an_http_end_session_endpoint_is_refused(client, realm, people):
    realm.end_session = "http://sso.example.test/logout"
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "token"


def test_i1_no_end_session_endpoint_is_fine(client, realm, people):
    realm.end_session = ""
    response, state = start(client, realm)
    assert response.status_code in (302, 303, 307)


def test_i2_the_qh_allow_http_variable_never_applies(client, realm, people, monkeypatch):
    monkeypatch.setenv("MASTERMIND_OIDC_ALLOW_HTTP", "1")
    set_username(people["ann"], "ann.fake")
    realm.token_endpoint = "http://sso.example.test/token"
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "token"
    realm.token_endpoint = f"{ISSUER}/protocol/openid-connect/token"
    response, state = start(client, realm)
    realm.token_endpoint = "http://sso.example.test/token"
    assert refused_with(finish(client, state)) == "token"
    monkeypatch.setenv("MSOP_OIDC_ISSUER", "http://sso.example.test/realms/fake")
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "config"
    assert realm.token_posts == []


def test_i2_env_example_says_the_variable_does_not_apply():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    block = text[text.index("MASTERMIND_OIDC_ALLOW_HTTP"):].split("MSOP_SSO", 1)[0]
    assert "does not apply to" in block and "MSOP_" in block


def test_n1_changing_your_own_password_keeps_the_sso_marker(client, realm, people):
    set_username(people["ann"], "ann.fake")
    sso_sign_in(client, realm)
    changed = client.put("/api/msop/me/password", json={"current": PASSWORD,
                                                        "new": "another-fake-pass-99"})
    assert changed.status_code == 200
    assert "logout_url" in client.delete("/api/msop/session").json()


def test_n1_an_admin_resetting_their_own_password_keeps_the_sso_marker(client, realm, people):
    set_username(people["admin"], "ann.fake")
    sso_sign_in(client, realm)
    reset = client.put(f"/api/msop/people/{people['admin']['id']}",
                       json={"password": "another-fake-pass-99"})
    assert reset.status_code == 200
    assert "logout_url" in client.delete("/api/msop/session").json()


def test_n1_a_password_session_stays_a_password_session(client, realm, people):
    sign_in(client, "ann")
    client.put("/api/msop/me/password", json={"current": PASSWORD, "new": "another-fake-pass-99"})
    assert client.delete("/api/msop/session").json() == {"ok": True}


def test_n2_a_case_only_change_keeps_the_link(client, realm, people):
    set_username(people["ann"], "Ann.Fake")
    sso_sign_in(client, realm)
    client.cookies.clear()
    sign_in(client, "root")
    done = client.put(f"/api/msop/people/{people['ann']['id']}", json={"sso_username": "ann.fake"})
    assert done.status_code == 200
    with db.connect() as connection:
        assert connection.execute(
            "SELECT sso_subject, sso_username FROM person WHERE handle = 'ann'"
        ).fetchone()[:] == ("sub-ann", "ann.fake")


def test_n2_a_control_character_has_its_own_message(client, people):
    sign_in(client, "root")
    answer = client.put(f"/api/msop/people/{people['ann']['id']}",
                        json={"sso_username": "ann\x07fake"})
    assert answer.status_code == 422
    assert "200" not in answer.json()["detail"]
    assert "control" in answer.json()["detail"]


def test_n3_the_database_refuses_two_rows_with_one_username(client, people):
    set_username(people["ann"], "Same.Fake")
    with pytest.raises(sqlite3.IntegrityError):
        set_username(people["ben"], "same.FAKE")


def test_n3_blank_usernames_may_repeat(client, people):
    set_username(people["ann"], "")
    set_username(people["ben"], "")


def test_n3_two_creates_with_one_name_the_second_gets_409(client, people):
    sign_in(client, "root")
    body = {"password": PASSWORD, "sso_username": "Twin.Fake"}
    first = client.post("/api/msop/people", json={"handle": "cy", **body})
    second = client.post("/api/msop/people", json={"handle": "di", **{**body, "sso_username": "twin.fake"}})
    assert first.status_code == 201 and second.status_code == 409
    assert "sso_username" in second.json()["detail"]


def test_n3_a_race_past_the_pre_check_is_still_a_409_naming_the_username(client, people, monkeypatch):
    sign_in(client, "root")
    set_username(people["ann"], "race.fake")
    monkeypatch.setattr(msop_store, "_username_taken", lambda *a, **k: False)
    answer = client.post("/api/msop/people", json={"handle": "cy", "password": PASSWORD,
                                                  "sso_username": "Race.Fake"})
    assert answer.status_code == 409 and "sso_username" in answer.json()["detail"]
    answer = client.put(f"/api/msop/people/{people['ben']['id']}", json={"sso_username": "race.fake"})
    assert answer.status_code == 409 and "sso_username" in answer.json()["detail"]


def test_n3_the_migration_survives_existing_duplicates_and_logs_it(client, people, caplog):
    from app import msop_schema
    with db.connect() as connection:
        connection.execute("DROP INDEX IF EXISTS idx_person_sso_username")
        connection.execute("UPDATE person SET sso_username = 'dup.fake' WHERE handle IN ('ann','ben')")
    caplog.set_level(logging.WARNING)
    with db.connect() as connection:
        msop_schema.migrate_msop(connection)       # must not raise
    assert "idx_person_sso_username" in caplog.text
    assert "dup.fake" not in caplog.text            # names stay out of logs
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM person WHERE sso_username = 'dup.fake'"
                                  ).fetchone()[0] == 2


def test_n4_a_discovery_document_that_is_not_an_object(client, realm):
    realm.raw_metadata = ["not", "an", "object"]
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "unavailable"


@pytest.mark.parametrize("raw", [12345, ["a", "b", "c"], {"x": 1}])
def test_n4_an_id_token_that_is_not_a_jwt_string(client, realm, people, raw):
    set_username(people["ann"], "ann.fake")
    realm.raw_id_token = raw
    assert refused_with(sso_sign_in(client, realm)) == "token"


@pytest.mark.parametrize("payload", [["a"], "just a string", 7])
def test_n4_a_payload_that_is_not_an_object(client, realm, people, payload):
    set_username(people["ann"], "ann.fake")
    realm.raw_id_token = f"{b64({'alg': 'none'})}.{b64(payload)}.sig"
    assert refused_with(sso_sign_in(client, realm)) == "token"


def test_n5_the_second_callback_with_the_same_state_is_refused_keeping_cookies(
        client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    assert finish(client, state).status_code == 303
    assert refused_with(finish(client, state)) == "state"


def test_n5_the_transaction_cookie_is_deleted_on_success(client, realm, people):
    set_username(people["ann"], "ann.fake")
    response, state = start(client, realm)
    done = finish(client, state)
    cookies = [value for key, value in done.headers.multi_items() if key == "set-cookie"]
    gone = [c for c in cookies if c.startswith("msop_sso_tx=")]
    assert gone and "Path=/msop/sso" in gone[0]
    assert "Max-Age=0" in gone[0] or "1970" in gone[0]
    assert "msop_sso_tx" not in client.cookies


@pytest.fixture
def caplog(caplog, monkeypatch):
    """The browser test starts a real uvicorn server, whose log set-up can turn the app's
    logger down or off for the rest of the process. Switch it back on so these tests see its lines."""
    logger = logging.getLogger("uvicorn.error")
    monkeypatch.setattr(logger, "disabled", False)
    monkeypatch.setattr(logger, "propagate", True)
    monkeypatch.setattr(logger, "level", logging.WARNING)
    return caplog


@pytest.fixture(autouse=True)
def fresh_log_throttle():
    from app import msop_routes
    msop_routes.SSO_LOG_STATE.clear()


def refusal_lines(caplog):
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and "SSO" in r.getMessage()]


def test_n6_each_refusal_logs_one_line_with_the_code_and_issuer_host(client, realm, people, caplog):
    caplog.set_level(logging.WARNING)
    set_username(people["ann"], "ann.fake")
    realm.token_status = 400
    assert refused_with(sso_sign_in(client, realm)) == "token"
    lines = refusal_lines(caplog)
    assert len(lines) == 1
    assert "token" in lines[0] and "sso.example.test" in lines[0]


def test_n6_the_log_line_carries_no_secret_code_token_sub_or_error_text(client, realm, people, caplog):
    caplog.set_level(logging.DEBUG)
    set_username(people["ann"], "ann.fake")
    realm.token_status = 400                      # the body "invalid_grant" is in the AuthError text
    refused_with(sso_sign_in(client, realm))
    realm.token_status = 200
    realm.sub = "sub-secret-zzz"
    realm.username = "nobody.fake"
    client.cookies.clear()
    refused_with(sso_sign_in(client, realm))
    # httpx's own request lines name the test client's URL; only the app's lines count
    text = "\n".join(r.getMessage() for r in caplog.records if r.name != "httpx")
    for forbidden in (SECRET, "fake-code", "invalid_grant", "sub-secret-zzz", "nobody.fake"):
        assert forbidden not in text
    assert any("unknown" in line for line in refusal_lines(caplog))


# --- T-095: the T-094 nits and the startup line -------------------------------

def test_t095_n2_a_token_response_that_is_not_an_object(client, realm, people, monkeypatch):
    set_username(people["ann"], "ann.fake")
    original = realm.handler

    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json=["x"])
        return original(request)
    monkeypatch.setattr(auth, "http_client",
                        lambda timeout=10: httpx.Client(transport=httpx.MockTransport(handler)))
    assert refused_with(sso_sign_in(client, realm)) == "token"


@pytest.mark.parametrize("issuer", ["https://[kc", "https://", "https:///realms/x"])
def test_t095_n3_a_malformed_issuer_counts_as_not_configured(client, realm, people, monkeypatch, issuer):
    monkeypatch.setenv("MSOP_OIDC_ISSUER", issuer)
    assert "/msop/sso/login" not in client.get("/msop/signin").text
    assert refused_with(client.get("/msop/sso/login", follow_redirects=False)) == "config"
    assert refused_with(finish(client, "x")) in ("state", "config")


def test_t095_n3_a_refusal_code_is_logged_once_a_minute_with_a_count(client, realm, caplog, monkeypatch):
    from app import msop_routes
    clock = [1000.0]
    monkeypatch.setattr(msop_routes, "SSO_LOG_CLOCK", lambda: clock[0])
    caplog.set_level(logging.WARNING)
    for _ in range(5):
        refused_with(finish(client, "none"))
    assert len(refusal_lines(caplog)) == 1
    clock[0] += 61
    refused_with(finish(client, "none"))
    lines = refusal_lines(caplog)
    assert len(lines) == 2 and "4 similar" in lines[1]
    # another code is not held back by the first
    monkeypatch.setenv("MSOP_OIDC_SECRET", "")
    refused_with(client.get("/msop/sso/login", follow_redirects=False))
    assert len(refusal_lines(caplog)) == 3


def startup_lines(caplog):
    return [r.getMessage() for r in caplog.records
            if r.levelno == logging.WARNING and "SSO is on but" in r.getMessage()]


def start_app(tmp_path):
    db.set_db_path(str(tmp_path / "start.db"))
    with TestClient(app):
        pass
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.mark.parametrize("name,value,setting", [
    ("MSOP_OIDC_ISSUER", "", "MSOP_OIDC_ISSUER"),
    ("MSOP_OIDC_ISSUER", "http://sso.example.test/realms/fake", "MSOP_OIDC_ISSUER"),
    ("MSOP_OIDC_ISSUER", "https://[kc", "MSOP_OIDC_ISSUER"),
    ("MSOP_OIDC_CLIENT_ID", "", "MSOP_OIDC_CLIENT_ID"),
    ("MSOP_OIDC_SECRET", "", "MSOP_OIDC_SECRET"),
])
def test_t095_startup_warns_once_naming_the_wrong_setting(tmp_path, realm, caplog, monkeypatch,
                                                         name, value, setting):
    monkeypatch.setenv(name, value)
    caplog.set_level(logging.WARNING)
    start_app(tmp_path)
    lines = startup_lines(caplog)
    assert len(lines) == 1 and setting in lines[0]
    for secret in (SECRET, CLIENT_ID, "sso.example.test"):
        assert secret not in lines[0]


def test_t095_startup_is_quiet_when_sso_is_off_or_complete(tmp_path, realm, caplog, monkeypatch):
    caplog.set_level(logging.WARNING)
    start_app(tmp_path)
    monkeypatch.setenv("MSOP_SSO", "off")
    monkeypatch.setenv("MSOP_OIDC_SECRET", "")
    start_app(tmp_path)
    assert startup_lines(caplog) == []
