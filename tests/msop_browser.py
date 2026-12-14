"""A tiny headless-Edge runner for tests that need a real page (T-080).

`run_page(tmp_path, scripts, body)` writes a page that loads our real static files
(in order), runs `body` (JS that sets `out`; may be async, `await` allowed) and
returns the JSON it produced. It skips when no browser is installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def find_browser():
    for candidate in (shutil.which("msedge"), shutil.which("chrome"),
                      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def run_page(tmp_path, scripts, body, head=""):
    browser = find_browser()
    if not browser:
        pytest.skip("no headless Edge or Chrome here")
    tags = "".join(f"<script src='{(STATIC / name).as_uri()}'></script>" for name in scripts)
    page = tmp_path / "page.html"
    page.write_text(
        "<html><head><meta charset=utf-8></head><body><pre id=o></pre>"
        f"<script>{head}</script>{tags}"
        "<script>(async () => { try { let out; " + body
        + "; document.getElementById('o').textContent = 'RESULT:' + JSON.stringify(out); }"
        " catch (e) { document.getElementById('o').textContent = 'ERROR:' + e + ' ' + (e && e.stack); }"
        "})();</script></body></html>", encoding="utf-8")
    try:
        done = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=8000", f"--user-data-dir={tmp_path / 'profile'}",
             "--dump-dom", page.as_uri()],
            capture_output=True, text=True, encoding="utf-8", timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("the headless browser did not run")
    marker = done.stdout.find("RESULT:")
    if marker < 0:
        if "ERROR:" in done.stdout or "<pre" in done.stdout:
            raise AssertionError(done.stdout[-900:])
        pytest.skip("the headless browser gave no page")
    end = done.stdout.index("</pre>", marker)
    return json.loads(done.stdout[marker + 7:end])


# --- the real app, served on a temporary port, driven by a script in headless Edge ----

class LiveApp:
    """The real app on a free local port with the test database. Never port 4002."""

    def __init__(self, base):
        self.base = base
        self.extra = {}


def _free_port():
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def drive_app(tmp_path, handle, password, driver, hash_="#/overview"):
    """Serve the real app (database already set up by the caller), sign `handle` in,
    load the real index page at `hash_`, run `driver` (JS, may await, sets `out`) in it,
    and return `out`. The page is served at /static/__t080 with the session cookie set."""
    import threading
    import time

    import httpx
    import uvicorn
    from starlette.responses import HTMLResponse
    from starlette.routing import Route

    from app.main import app

    browser = find_browser()
    if not browser:
        pytest.skip("no headless Edge or Chrome here")
    port = _free_port()
    assert port != 4002
    base = f"http://127.0.0.1:{port}"
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    holder = {}

    def harness(request):
        page = index.replace("</body>", "<pre id='o'></pre><script>(async () => { const sleep = "
            "(ms) => new Promise((r) => setTimeout(r, ms)); await sleep(300); try { let out; "
            + driver + "; document.getElementById('o').textContent = 'RESULT:' + "
            "JSON.stringify(out); } catch (e) { document.getElementById('o').textContent = "
            "'ERROR:' + e + ' ' + (e && e.stack); } })();</script></body>")
        response = HTMLResponse(page)
        response.set_cookie("msop_session", holder["cookie"], path="/", httponly=True)
        return response

    route = Route("/static/__t080", harness)
    app.router.routes.insert(0, route)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        signed = httpx.post(f"{base}/api/msop/session",
                            json={"handle": handle, "password": password})
        assert signed.status_code == 200, signed.text
        holder["cookie"] = signed.cookies["msop_session"]
        done = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=20000", f"--user-data-dir={tmp_path / 'profile'}",
             "--dump-dom", f"{base}/static/__t080{hash_}"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
    finally:
        server.should_exit = True
        thread.join(10)
        app.router.routes.remove(route)
    import re
    shown = re.search(r"<pre id=\"o\">(.*?)</pre>", done.stdout, re.S)
    text = shown.group(1) if shown else ""
    if not text.startswith("RESULT:"):
        raise AssertionError("the page gave no result: " + (text or done.stdout[-400:])[:900])
    return json.loads(text[7:])


def dump_page(tmp_path, path):
    """Serve the real app on a free port and return the DOM headless Edge sees at `path`
    (no sign-in; for pages that are open to everyone, like the sign-in page)."""
    import threading
    import time

    import uvicorn

    from app.main import app

    browser = find_browser()
    if not browser:
        pytest.skip("no headless Edge or Chrome here")
    port = _free_port()
    assert port != 4002
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        done = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=5000", f"--user-data-dir={tmp_path / 'profile'}",
             "--dump-dom", f"http://127.0.0.1:{port}{path}"],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
    finally:
        server.should_exit = True
        thread.join(10)
    return done.stdout
