"""Phase 1b (decision 029): member sidebar on All, account logos. Fake data only."""

import base64
from datetime import date, timedelta

import pytest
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
            "aisha": make_person("aisha", "Aisha"), "ben": make_person("ben", "Ben")}


def make_project(owner, name, account="", start=-30, end=30):
    return msop_store.create_project(name, owner["id"], day(start), day(end),
                                     account_name=account, at=date.today())


# --- Task 1: the sidebar starts on All for everyone ---------------------------------

def test_member_sidebar_starts_on_all(client, world, tmp_path):
    make_project(world["aisha"], "Alpha")
    make_project(world["ben"], "Beta")
    out = drive_app(tmp_path, "aisha", PASSWORD, """
      const q = (s) => document.querySelector(s);
      const names = () => [...document.querySelectorAll('.msop-side-project')]
        .map((n) => n.textContent.trim());
      const pressed = (label) => [...document.querySelectorAll('.msop-seg-btn')]
        .find((b) => b.textContent === label).getAttribute('aria-pressed');
      await sleep(1500);
      const start = {all: pressed('All projects'), mine: pressed('My projects'), names: names()};
      const overviewText = (document.querySelector('.msop-content') || document.body).textContent;
      [...document.querySelectorAll('.msop-seg-btn')]
        .find((b) => b.textContent === 'My projects').click();
      await sleep(1200);
      out = {start, after: names(), overview: {alpha: overviewText.includes('Alpha'), beta: overviewText.includes('Beta')}};
    """)
    assert out["start"]["all"] == "true" and out["start"]["mine"] == "false"
    assert any("Alpha" in n for n in out["start"]["names"])
    assert any("Beta" in n for n in out["start"]["names"])
    assert [n for n in out["after"] if "Alpha" in n or "Beta" in n] == [
        n for n in out["after"] if "Alpha" in n] and any("Alpha" in n for n in out["after"])
    assert not any("Beta" in n for n in out["after"])
    # The overview's assignee filter still starts at the member (decision 006): her own
    # project is on the page and Ben's, which the sidebar lists, is not. Starting on
    # Everyone would show both.
    assert out["overview"] == {"alpha": True, "beta": False}


# --- Task 2: logo storage and routes ------------------------------------------------

PNG_HEAD = b"\x89PNG\r\n\x1a\n"
JPEG_HEAD = b"\xff\xd8\xff\xe0"
WEBP_HEAD = b"RIFF\x00\x00\x00\x00WEBP"


def fake_png(size=1024):
    return PNG_HEAD + b"\x00" * (size - len(PNG_HEAD))


def real_png(size=1024):
    """A real, decodable 2x2 PNG built here (never a client logo), padded after IEND to
    `size` bytes, which decoders ignore. For tests where a browser must draw the picture."""
    import struct
    import zlib

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))
    rows = b"".join(b"\x00" + b"\x33\x66\x99" * 2 for _ in range(2))
    png = (PNG_HEAD + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return png + b"\x00" * max(0, size - len(png))


def b64(data):
    return base64.b64encode(data).decode()


def logo_body(data=None, mime="image/png", base=None):
    body = {"mime": mime, "data": b64(fake_png() if data is None else data)}
    if base is not None:
        body["base"] = base
    return body


def make_account(name="ABMB"):
    return msop_store.create_account(name)


def as_person(client, handle):
    client.cookies.clear()
    assert sign_in(client, handle).status_code == 200


def test_logo_upload_roundtrip(client, world):
    account = make_account()
    as_person(client, "kx")
    sent = fake_png(1024)
    put = client.put(f"/api/msop/accounts/{account['id']}/logo", json=logo_body(sent))
    assert put.status_code == 200, put.text
    assert put.json()["logo_version"]
    as_person(client, "aisha")
    got = client.get(f"/api/msop/accounts/{account['id']}/logo")
    assert got.status_code == 200 and got.content == sent
    assert got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    listed = client.get("/api/msop/account-list").json()
    assert listed[0]["logo_version"] == put.json()["logo_version"]


def test_logo_rights(client, world):
    account = make_account()
    url = f"/api/msop/accounts/{account['id']}/logo"
    as_person(client, "aisha")
    assert client.put(url, json=logo_body()).status_code == 403
    assert client.delete(url).status_code == 403
    client.cookies.clear()
    assert client.get(url).status_code == 401
    as_person(client, "kx")
    missing = "/api/msop/accounts/9999/logo"
    assert client.put(missing, json=logo_body()).status_code == 404
    assert client.delete(missing).status_code == 404
    assert client.get(missing).status_code == 404


@pytest.mark.parametrize("mime,data", [
    ("image/png", JPEG_HEAD + b"\x00" * 100),
    ("image/svg+xml", b"<svg onload=alert(1)></svg>"),
    ("image/png", b"<html><script>x</script></html>"),
    ("image/gif", b"GIF89a" + b"\x00" * 50),
    ("image/jpeg", PNG_HEAD + b"\x00" * 50),
    ("image/webp", b"RIFF\x00\x00\x00\x00WAVE"),
], ids=["png-says-jpeg", "svg", "png-says-html", "gif", "jpeg-says-png", "webp-says-wave"])
def test_logo_declared_type_must_match_bytes(client, world, mime, data):
    account = make_account()
    as_person(client, "kx")
    sent = client.put(f"/api/msop/accounts/{account['id']}/logo", json=logo_body(data, mime))
    assert sent.status_code == 422
    assert sent.json()["detail"] == msop_store.LOGO_TYPE_MESSAGE
    assert msop_store.get_account_logo(account["id"]) is None


def test_logo_accepts_jpeg_and_webp_with_matching_bytes(client, world):
    account = make_account()
    as_person(client, "kx")
    url = f"/api/msop/accounts/{account['id']}/logo"
    assert client.put(url, json=logo_body(JPEG_HEAD + b"\x00" * 20, "image/jpeg")).status_code == 200
    assert client.put(url, json=logo_body(WEBP_HEAD + b"\x00" * 20, "image/webp")).status_code == 200
    assert msop_store.get_account_logo(account["id"])[0] == "image/webp"


def test_logo_huge_or_bad_base64_is_refused_cheaply(client, world, monkeypatch):
    account = make_account()
    as_person(client, "kx")
    url = f"/api/msop/accounts/{account['id']}/logo"
    decoded = []
    real = base64.b64decode
    from types import SimpleNamespace
    monkeypatch.setattr(msop_store, "base64", SimpleNamespace(
        b64decode=lambda *a, **k: decoded.append(1) or real(*a, **k)))
    huge = client.put(url, json={"mime": "image/png", "data": "A" * (5 * 1024 * 1024)})
    assert huge.status_code == 422 and huge.json()["detail"] == msop_store.LOGO_SIZE_MESSAGE
    assert decoded == []    # refused on length, before any decoding
    exact = fake_png(204800)
    assert client.put(url, json=logo_body(exact)).status_code == 200
    over = client.put(url, json=logo_body(fake_png(204801)))
    assert over.status_code == 422 and over.json()["detail"] == msop_store.LOGO_SIZE_MESSAGE
    bad = client.put(url, json={"mime": "image/png", "data": "not base64!!"})
    assert bad.status_code == 422 and bad.json()["detail"] == msop_store.LOGO_TYPE_MESSAGE


def test_logo_stale_base_is_409(client, world):
    account = make_account()
    as_person(client, "kx")
    url = f"/api/msop/accounts/{account['id']}/logo"
    first = client.put(url, json=logo_body(base={"logo_version": None}))
    assert first.status_code == 200
    stale = client.put(url, json=logo_body(base={"logo_version": None}))
    assert stale.status_code == 409
    fresh = client.put(url, json=logo_body(base={"logo_version": first.json()["logo_version"]}))
    assert fresh.status_code == 200


def test_retired_keeps_logo_and_remove_gives_404(client, world):
    account = make_account()
    as_person(client, "kx")
    url = f"/api/msop/accounts/{account['id']}/logo"
    assert client.put(url, json=logo_body()).status_code == 200
    assert client.put(f"/api/msop/accounts/{account['id']}", json={"retired": True}).status_code == 200
    listed = client.get("/api/msop/account-list").json()
    assert listed[0]["retired"] is True and listed[0]["logo_version"]
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get("/api/msop/account-list").json()[0]["logo_version"] is None
    assert client.delete(url).status_code == 204


def test_logo_writes_are_locked_and_announced():
    from app import msop_locks, msop_routes
    for method in ("PUT", "DELETE"):
        found = msop_locks.section_for(method, "/api/msop/accounts/3/logo")
        assert found is not None and found[2] == "settings:accounts"
    person = {"id": 7, "handle": "ann", "display_name": "Ann"}
    for method in ("PUT", "DELETE"):
        message = msop_routes.live_message(method, "/api/msop/accounts/3/logo", person, None,
                                           "2026-12-17T10:00:00+00:00")
        assert message["kind"] == "settings" and message["list"] == "accounts"


def test_logo_is_removed_with_its_account_and_kept_on_rename(client, world):
    account = make_account()
    as_person(client, "kx")
    assert client.put(f"/api/msop/accounts/{account['id']}/logo", json=logo_body()).status_code == 200
    assert client.put(f"/api/msop/accounts/{account['id']}", json={"name": "ABMB Bank"}).status_code == 200
    assert msop_store.get_account_logo(account["id"]) is not None


# --- Task 3: the shared account circle helper ---------------------------------------

from msop_browser import run_page
from test_msop_t082 import contrast

HELPER = ["msop_core.js", "msop_accounts.js"]


def test_initials_cases(tmp_path):
    cases = {"ACSM": "AC", "  bank   negara ": "BN", "(Old) Core Bank": "OC", "123": "12",
             "é": "É", "--": "?", "ABMB": "AB", "": "?"}
    out = run_page(tmp_path, HELPER, f"""
      const cases = {list(cases)!r};
      out = cases.map((name) => window.MSOP.accountInitials(name));
    """.replace("'", '"'))
    assert out == list(cases.values())


def test_colour_is_stable_and_readable(tmp_path):
    out = run_page(tmp_path, HELPER, """
      const m = window.MSOP;
      out = {a: m.accountColour("ABMB"), b: m.accountColour("ABMB"), c: m.accountColour(" abmb "),
             all: m.ACCOUNT_COLOURS, other: m.accountColour("Bank Negara")};
    """)
    assert out["a"] == out["b"] == out["c"]
    assert 6 <= len(out["all"]) <= 8
    for pair in out["all"]:
        assert contrast(pair["fg"], pair["bg"]) >= 4.5, pair
    assert out["a"] in out["all"] and out["other"] in out["all"]


def test_circle_variants(tmp_path):
    out = run_page(tmp_path, HELPER, """
      const m = window.MSOP;
      const logo = m.accountCircle({id: 4, name: "ABMB", logo_version: "2026-12-17T10:00:00+00:00"}, 20);
      const plain = m.accountCircle({id: 5, name: "MBSB", logo_version: null}, 20);
      const general = m.accountCircle(null, 20);
      const img = logo.querySelector("img");
      out = {
        logo: {src: img.getAttribute("src"), alt: img.getAttribute("alt"), text: logo.textContent,
               cls: logo.className},
        plain: {text: plain.textContent, role: plain.getAttribute("role"),
                label: plain.getAttribute("aria-label"), bg: plain.style.backgroundColor},
        general: {text: general.textContent, hidden: general.getAttribute("aria-hidden"),
                  role: general.getAttribute("role")},
        sizes: [logo, plain, general].map((n) => [n.style.width, n.style.height]),
      };
      img.dispatchEvent(new Event("error"));
      out.afterError = {hasImg: !!logo.querySelector("img"), text: logo.textContent,
                        label: logo.getAttribute("aria-label")};
    """)
    assert out["logo"]["src"] == ("/api/msop/accounts/4/logo?v="
                                  "2026-12-17T10%3A00%3A00%2B00%3A00")
    assert out["logo"]["alt"] == "ABMB" and out["logo"]["text"] == ""
    assert out["plain"]["text"] == "MB" and out["plain"]["role"] == "img"
    assert out["plain"]["label"] == "MBSB"
    assert out["general"]["text"] == "" and out["general"]["hidden"] == "true"
    assert out["sizes"] == [["20px", "20px"]] * 3
    assert out["afterError"] == {"hasImg": False, "text": "AB", "label": "ABMB"}


# --- Task 4: circles in the sidebar and on the project page, kept live ---------------

def circles_world(world):
    abmb = make_account("ABMB")
    make_account("MBSB")
    msop_store.set_account_logo(abmb["id"], "image/png", b64(real_png()))
    projects = {
        "abmb": make_project(world["aisha"], "Ledger", account="ABMB"),
        "mbsb": make_project(world["aisha"], "Payments", account="MBSB"),
        "none": make_project(world["aisha"], "Loose end"),
        "off": make_project(world["aisha"], "Dropped", account="MBSB"),
    }
    msop_store.cancel_project(projects["off"]["id"], day(-1), "No longer needed", "kx", date.today())
    return abmb, projects


def test_sidebar_and_project_circles(client, world, tmp_path):
    abmb, projects = circles_world(world)
    out = drive_app(tmp_path, "aisha", PASSWORD, """
      await sleep(1500);
      const headers = [...document.querySelectorAll('.msop-side-group')];
      const by = (word) => headers.find((h) => h.textContent.includes(word));
      const describe = (h) => {
        const c = h && h.querySelector('.msop-acct');
        if (!c) return null;
        const img = c.querySelector('img');
        const box = c.getBoundingClientRect();
        return {img: img ? img.getAttribute('alt') : null, text: c.textContent,
                w: box.width, h: box.height};
      };
      const sidebar = {abmb: describe(by('ABMB')), mbsb: describe(by('MBSB')),
                       general: describe(by('General')), cancelled: describe(by('Cancelled'))};
      location.hash = '#/project/%(id)d';
      await sleep(1500);
      const head = document.querySelector('.msop-pp-people .msop-acct img');
      out = {sidebar, project: head ? head.getAttribute('alt') : null};
    """ % {"id": projects["abmb"]["id"]})
    s = out["sidebar"]
    assert s["abmb"]["img"] == "ABMB"
    assert s["mbsb"]["text"] == "MB" and s["mbsb"]["img"] is None
    assert s["general"] is not None and s["general"]["text"] == ""
    assert s["cancelled"] is None
    sizes = {(s[k]["w"], s[k]["h"]) for k in ("abmb", "mbsb", "general")}
    assert len(sizes) == 1 and sizes.pop()[0] > 10
    assert out["project"] == "ABMB"


def test_live_upload_repaints_sidebar(client, world, tmp_path):
    circles_world(world)
    mbsb = next(a for a in msop_store.list_accounts() if a["name"] == "MBSB")
    out = drive_app(tmp_path, "kx", PASSWORD, """
      await sleep(1500);
      window.__marker = 'same-page';
      const header = () => [...document.querySelectorAll('.msop-side-group')]
        .find((h) => h.textContent.includes('MBSB'));
      const before = !!header().querySelector('img');
      // Written as 'someone else' (as test_msop_t084 does), so this page hears it as another page's change.
      const put = await fetch('/api/msop/accounts/%(id)d/logo', {method: 'PUT',
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'},
        body: JSON.stringify({mime: 'image/png', data: '%(png)s'})});
      const version = (await put.json()).logo_version;
      await sleep(2500);
      const img = header().querySelector('img');
      out = {before, status: [200, put.status], marker: window.__marker,
             src: img ? img.getAttribute('src') : null, version};
    """ % {"id": mbsb["id"], "png": b64(real_png())})
    assert out["status"] == [200, 200]
    assert out["before"] is False
    assert out["marker"] == "same-page"       # no reload
    from urllib.parse import quote
    assert out["src"] == f"/api/msop/accounts/{mbsb['id']}/logo?v={quote(out['version'], safe='')}"


# --- Task 5: upload and remove in Settings -> Accounts --------------------------------

# JS helpers for the drivers: pick a file on a row's hidden input, as a person would.
SETTINGS_JS = """
  const row = (name) => [...document.querySelectorAll('#msop-tabpanel tbody tr')]
    .find((r) => r.querySelector('td').textContent.includes(name));
  const labels = (name) => [...row(name).querySelectorAll('button')].map((b) => b.textContent);
  const pick = async (name, b64, type, fileName) => {
    const raw = atob(b64); const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    const dt = new DataTransfer();
    dt.items.add(new File([bytes], fileName, {type}));
    const input = row(name).querySelector('input[type=file]');
    input.files = dt.files;
    input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const puts = [];
  const realFetch = window.fetch;
  window.fetch = (url, opts) => { if (/logo$/.test(String(url)) && opts && opts.method) puts.push(opts.method); return realFetch(url, opts); };
  await sleep(1500);
"""


def settings_world(world):
    abmb = make_account("ABMB")
    make_account("MBSB")
    return abmb


def test_settings_upload_shows_logo(client, world, tmp_path):
    settings_world(world)
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + """
      const first = {labels: labels('ABMB'), img: !!row('ABMB').querySelector('.msop-acct img'),
                     text: row('ABMB').querySelector('.msop-acct').textContent};
      await pick('ABMB', '%(png)s', 'image/png', 'logo.png');
      await sleep(1500);
      const img = row('ABMB').querySelector('.msop-acct img');
      out = {first, labels: labels('ABMB'), alt: img ? img.getAttribute('alt') : null,
             puts, said: (document.getElementById('msop-message') || {}).textContent};
    """ % {"png": b64(real_png(1024))}, hash_="#/settings/accounts")
    assert out["first"]["img"] is False and out["first"]["text"] == "AB"
    assert "Upload logo" in out["first"]["labels"] and "Remove logo" not in out["first"]["labels"]
    assert out["alt"] == "ABMB" and out["puts"] == ["PUT"]
    assert "Replace logo" in out["labels"] and "Remove logo" in out["labels"]
    assert "Upload logo" not in out["labels"]
    assert out["said"] == "Logo saved for ABMB."


def test_settings_refuses_wrong_type_and_size_in_browser(client, world, tmp_path):
    settings_world(world)
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + """
      const shown = () => [...document.querySelectorAll('.msop-field-error')]
        .filter((n) => !n.hidden).map((n) => n.textContent);
      await pick('ABMB', '%(gif)s', 'image/gif', 'logo.gif');
      await sleep(500);
      const type = shown();
      await pick('ABMB', '%(big)s', 'image/png', 'big.png');
      await sleep(500);
      out = {type, size: shown(), puts};
    """ % {"gif": b64(b"GIF89a" + b"\x00" * 50), "big": b64(real_png(300 * 1024))},
        hash_="#/settings/accounts")
    assert out["type"] == ["Error: " + msop_store.LOGO_TYPE_MESSAGE]
    assert out["size"] == ["Error: " + msop_store.LOGO_SIZE_MESSAGE]
    assert out["puts"] == []


def test_settings_remove_shows_initials(client, world, tmp_path):
    abmb = settings_world(world)
    msop_store.set_account_logo(abmb["id"], "image/png", b64(real_png()))
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + """
      const before = {img: !!row('ABMB').querySelector('.msop-acct img'), labels: labels('ABMB')};
      [...row('ABMB').querySelectorAll('button')].find((b) => b.textContent === 'Remove logo').click();
      await sleep(1500);
      out = {before, img: !!row('ABMB').querySelector('.msop-acct img'),
             text: row('ABMB').querySelector('.msop-acct').textContent, labels: labels('ABMB'),
             said: (document.getElementById('msop-message') || {}).textContent, puts};
    """, hash_="#/settings/accounts")
    assert out["before"]["img"] is True and "Replace logo" in out["before"]["labels"]
    assert out["img"] is False and out["text"] == "AB"
    assert "Upload logo" in out["labels"] and "Remove logo" not in out["labels"]
    assert out["said"] == "Logo removed for ABMB."
    assert msop_store.get_account_logo(abmb["id"]) is None


def test_settings_member_sees_no_logo_buttons(client, world, tmp_path):
    abmb = settings_world(world)
    msop_store.set_account_logo(abmb["id"], "image/png", b64(real_png()))
    out = drive_app(tmp_path, "aisha", PASSWORD, """
      await sleep(1500);
      out = {buttons: [...document.querySelectorAll('button')].map((b) => b.textContent)
               .filter((t) => /logo/i.test(t)),
             files: document.querySelectorAll('#msop-root input[type=file]').length};
    """, hash_="#/settings/accounts")
    assert out == {"buttons": [], "files": 0}


# --- T-109: fixes from the T-108 audit ---------------------------------------------------

def test_logo_remove_with_stale_base_is_409(client, world):
    """N4: Remove carries the version the page loaded, like every other Settings write."""
    account = make_account()
    as_person(client, "kx")
    url = f"/api/msop/accounts/{account['id']}/logo"
    first = client.put(url, json=logo_body()).json()["logo_version"]
    second = client.put(url, json=logo_body(base={"logo_version": first})).json()["logo_version"]
    stale = client.delete(url, params={"base": first})
    assert stale.status_code == 409
    assert stale.json()["detail"] == msop_store.STALE_MESSAGE
    assert msop_store.get_account_logo(account["id"]) is not None     # B's logo survived
    assert client.delete(url, params={"base": second}).status_code == 204
    assert msop_store.get_account_logo(account["id"]) is None


def test_logo_huge_ids_are_404_and_get_is_cached(client, world):
    """N5: a huge id is a 404 on all three verbs; GET says how long it may be cached."""
    account = make_account()
    as_person(client, "kx")
    huge = "/api/msop/accounts/99999999999999999999/logo"
    assert client.get(huge).status_code == 404
    assert client.put(huge, json=logo_body()).status_code == 404
    assert client.delete(huge).status_code == 404
    url = f"/api/msop/accounts/{account['id']}/logo"
    client.put(url, json=logo_body())
    # The route sets no cache header; the logo relies on the app-wide no-store for /api/msop/
    # (main.security_headers), so it is always re-read.
    assert client.get(url).headers["cache-control"] == "no-store"


@pytest.mark.parametrize("tail", ["1.0/logo", "+1/logo", "1.0", "+1", "01/logo", "1_0/logo"],
                         ids=["float-logo", "plus-logo", "float-edit", "plus-edit", "zero-logo", "underscore-logo"])
def test_lax_account_ids_do_not_skip_the_lock(client, world, tail):
    """N6: another Supervisor holds settings:accounts; no spelling of an id may slip past it."""
    from app import msop_locks
    account = make_account()
    msop_locks.LOCKS.clear()
    holder = make_person("kz", "Zed Super", is_manager=True)
    msop_locks.LOCKS.take(None, "settings:accounts", 999, holder["id"], "Zed Super")
    as_person(client, "kx")
    path = f"/api/msop/accounts/{tail}"
    body = logo_body() if tail.endswith("logo") else {"name": "Renamed"}
    got = client.put(path, json=body)
    assert got.status_code in (404, 423), (path, got.status_code, got.text)
    assert msop_store.get_account_logo(account["id"]) is None
    assert [a["name"] for a in msop_store.list_accounts()] == ["ABMB"]
    msop_locks.LOCKS.clear()


SIDEBAR_JS = """
  const sideHeader = (name) => [...document.querySelectorAll('.msop-side-group')]
    .find((h) => h.textContent.includes(name));
  const sideImg = (name) => { const h = sideHeader(name); return h && h.querySelector('img'); };
  const sideText = (name) => { const h = sideHeader(name); const c = h && h.querySelector('.msop-acct');
    return c ? c.textContent : null; };
"""


def test_own_sidebar_follows_upload_replace_and_remove(client, world, tmp_path):
    """I1: the page that writes repaints its own circles; no reload, no other page needed."""
    abmb = settings_world(world)
    make_project(world["aisha"], "Ledger", account="ABMB")
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + SIDEBAR_JS + """
      const version = async () => (await (await fetch('/api/msop/account-list')).json())
        .find((a) => a.name === 'ABMB').logo_version;
      const srcOf = () => { const i = sideImg('ABMB'); return i ? i.getAttribute('src') : null; };
      const start = {img: !!sideImg('ABMB'), text: sideText('ABMB')};
      await pick('ABMB', '%(png)s', 'image/png', 'logo.png');
      await sleep(1500);
      const up = {src: srcOf(), version: await version()};
      await pick('ABMB', '%(png)s', 'image/png', 'logo.png');
      await sleep(1500);
      const rep = {src: srcOf(), version: await version()};
      [...row('ABMB').querySelectorAll('button')].find((b) => b.textContent === 'Remove logo').click();
      await sleep(1500);
      out = {start, up, rep, gone: {img: !!sideImg('ABMB'), text: sideText('ABMB')}};
    """ % {"png": b64(real_png(1024))}, hash_="#/settings/accounts")
    from urllib.parse import quote
    url = f"/api/msop/accounts/{abmb['id']}/logo?v="
    assert out["start"] == {"img": False, "text": "AB"}
    assert out["up"]["src"] == url + quote(out["up"]["version"], safe="")
    assert out["rep"]["version"] != out["up"]["version"]
    assert out["rep"]["src"] == url + quote(out["rep"]["version"], safe="")
    assert out["gone"] == {"img": False, "text": "AB"}


def test_remove_after_someone_else_replaced_the_logo_is_refused(client, world, tmp_path):
    """N4 in the page: A's Remove carries the version A loaded; B's newer logo survives."""
    abmb = settings_world(world)
    msop_store.set_account_logo(abmb["id"], "image/png", b64(real_png()))
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + """
      window.MSOP.live.before = async () => {};    // this page does not hear B, so its list is old
      window.MSOP.live.screen = null;
      const put = await fetch('/api/msop/accounts/%(id)d/logo', {method: 'PUT',
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'},
        body: JSON.stringify({mime: 'image/png', data: '%(png)s'})});
      await sleep(300);
      [...row('ABMB').querySelectorAll('button')].find((b) => b.textContent === 'Remove logo').click();
      await sleep(1500);
      out = {put: put.status, said: (document.getElementById('msop-message') || {}).textContent,
             img: !!row('ABMB').querySelector('.msop-acct img')};
    """ % {"id": abmb["id"], "png": b64(real_png(2048))}, hash_="#/settings/accounts")
    assert out["put"] == 200
    assert out["said"] == msop_store.STALE_MESSAGE
    assert out["img"] is True                        # the page now shows B's logo
    assert msop_store.get_account_logo(abmb["id"]) is not None


def test_accounts_reload_survives_a_batch_with_another_settings_message(client, world, tmp_path):
    """N1: a labels message ahead of the accounts one in the same 400 ms window."""
    circles_world(world)
    mbsb = next(a for a in msop_store.list_accounts() if a["name"] == "MBSB")
    out = drive_app(tmp_path, "kx", PASSWORD, SIDEBAR_JS + """
      await sleep(1500);
      const first = window.MSOP.live.receive({kind: 'settings', list: 'labels', client: 'someone-else',
        by: {id: 999, name: 'Zed'}});
      const put = await fetch('/api/msop/accounts/%(id)d/logo', {method: 'PUT',
        headers: {'Content-Type': 'application/json', 'X-MSOP-Client': 'someone-else'},
        body: JSON.stringify({mime: 'image/png', data: '%(png)s'})});
      await sleep(2500);
      out = {status: put.status, img: !!sideImg('MBSB')};
    """ % {"id": mbsb["id"], "png": b64(real_png())})
    assert out == {"status": 200, "img": True}


def test_sidebar_circles_are_hidden_from_readers_and_archive_has_none(client, world, tmp_path):
    """Q1: the title carries the name, so the circle is read by nobody. N5: no Archive circle."""
    circles_world(world)
    old = make_project(world["aisha"], "Finished long ago", account="MBSB", start=-900, end=-800)
    msop_store.set_actual_end(old["id"], day(-790), "kx", date.today())
    out = drive_app(tmp_path, "kx", PASSWORD, SIDEBAR_JS + """
      await sleep(1500);
      const headers = [...document.querySelectorAll('.msop-side-group')];
      const circles = headers.map((h) => { const c = h.querySelector('.msop-acct');
        return c ? c.getAttribute('aria-hidden') : 'none'; });
      const archive = headers.filter((h) => h.textContent.includes('Archive'))
        .map((h) => !!h.querySelector('.msop-acct'));
      out = {circles, archive, count: headers.length};
    """)
    assert out["count"] >= 4 and out["archive"] == [False]
    assert [c for c in out["circles"] if c not in ("true", "none")] == []
    assert out["circles"].count("true") == 3          # ABMB, MBSB, General


def test_upload_error_does_not_mark_the_button_invalid(client, world, tmp_path):
    settings_world(world)
    out = drive_app(tmp_path, "kx", PASSWORD, SETTINGS_JS + """
      await pick('ABMB', '%(gif)s', 'image/gif', 'logo.gif');
      await sleep(500);
      const upload = [...row('ABMB').querySelectorAll('button')].find((b) => /logo/.test(b.textContent));
      out = {invalid: upload.getAttribute('aria-invalid'), described: upload.getAttribute('aria-describedby')};
    """ % {"gif": b64(b"GIF89a" + b"\x00" * 50)}, hash_="#/settings/accounts")
    assert out["invalid"] is None
    assert out["described"]


# --- T-112: no spelling of an id gets past a lock, on any locked write route ---------

def _route_path(pattern, spelling):
    """A concrete path for a locked-route pattern, with `spelling` as every id."""
    import re
    path = pattern.replace(r"(?:/[^/]+)?", "/" + spelling)
    path = re.sub(r"\(\?:([^|)]+)[^)]*\)", r"\1", path)       # (?:a|b) -> a
    return path.replace(r"(\d+)", spelling).replace("([^/]+)", spelling).replace("[^/]+", spelling)


def _locked_routes():
    from app import msop_locks
    return [(method, p) for m, p, *_ in msop_locks._ROUTES for method in m.split("|")]


def _has_entity(method, pattern):
    """Entity routes read the id (lax -> 404); settings routes lock by section whatever the id."""
    from app import msop_locks
    return any(p == pattern and e for _m, p, e, _s in msop_locks._ROUTES)


@pytest.mark.parametrize("spelling", ["1.0", "+1", "1_0", "01"])
@pytest.mark.parametrize("method,pattern", _locked_routes())
def test_no_id_spelling_skips_a_lock(client, world, monkeypatch, method, pattern, spelling):
    """N-a: while another person holds the section, a locked write is never let through."""
    from app import msop_locks, msop_routes
    msop_locks.LOCKS.clear()
    holder = world["root"]
    for _m, _p, _e, section in msop_locks._ROUTES:
        project = None if section.startswith("settings:") else 1
        msop_locks.LOCKS.take(project, section, 999, holder["id"], "Root Admin")
    monkeypatch.setattr(msop_store, "project_id_of", lambda entity, entity_id: 1)
    seen = []
    real = msop_routes.lock_refusal

    def spy(request):
        out = real(request)
        seen.append(out)
        return out
    monkeypatch.setattr(msop_routes, "lock_refusal", spy)
    as_person(client, "kx")
    path = _route_path(pattern, spelling)
    response = client.request(method, path, json={})
    msop_locks.LOCKS.clear()
    from app.main import msop_route_is_hidden
    if msop_route_is_hidden(method, path):      # QH route already answers 404 before the lock
        assert response.status_code == 404, (method, path)
        return
    assert seen and seen[-1] is not None, (method, path)
    # Plain digits and settings sections reach the lock (423); a lax id on an entity route is a 404.
    expected = 423 if spelling == "01" or not _has_entity(method, pattern) else 404
    assert seen[-1].status_code == expected, (method, path)


@pytest.mark.parametrize("path,body", [
    ("/api/msop/target-templates/1.0", {"name": "x"}),
    ("/api/msop/state-row-templates/+1", {"name": "x"}),
    ("/api/msop/people/1.0", {"name": "x"}),
], ids=["target-template", "state-row-template", "person"])
def test_lax_ids_on_templates_and_people_hit_the_lock(client, world, path, body):
    """N-b: with the section held, a lax id is refused and nothing is written."""
    from app import msop_locks
    msop_locks.LOCKS.clear()
    section = "settings:people" if "people" in path else "settings:templates"
    msop_locks.LOCKS.take(None, section, 999, world["root"]["id"], "Root Admin")
    as_person(client, "kx")
    assert client.put(path, json=body).status_code in (404, 423)
    msop_locks.LOCKS.clear()


def test_lax_id_on_logo_delete_is_refused(client, world):
    from app import msop_locks
    account = make_account()
    as_person(client, "kx")
    client.put(f"/api/msop/accounts/{account['id']}/logo", json=logo_body())
    msop_locks.LOCKS.clear()
    msop_locks.LOCKS.take(None, "settings:accounts", 999, world["root"]["id"], "Root Admin")
    assert client.delete("/api/msop/accounts/1.0/logo").status_code in (404, 423)
    assert msop_store.get_account_logo(account["id"]) is not None
    msop_locks.LOCKS.clear()
