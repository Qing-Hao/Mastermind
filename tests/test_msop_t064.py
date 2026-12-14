"""T-064: the T-063 audit fixes and the lead's browser notes S1 and S2. The page's JS is
run behind a stub DOM (tests/dom_check.js), one scenario per test. Fake data only."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import make_person, sign_in

TESTS = Path(__file__).resolve().parent
NODE = shutil.which("node")


def node_runs():
    """False when node is missing or cannot start (some machines inject a broken preload)."""
    if NODE is None:
        return False
    try:
        return subprocess.run([NODE, "-p", "1"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


NODE_OK = node_runs()


def scenario_names():
    text = (TESTS / "dom_check.js").read_text(encoding="utf-8")
    start = text.index("const scenarios = {")
    return re.findall(r"^  async (\w+)\(\) \{", text[start:], re.M)


@pytest.mark.skipif(not NODE_OK, reason="node is missing or cannot start")
@pytest.mark.parametrize("scenario", scenario_names())
def test_page_scenario(scenario):
    run = subprocess.run([NODE, str(TESTS / "dom_check.js"), scenario],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr + run.stdout


# --- N1: decision 016 hides QH's routes whatever the id looks like -----------

@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "t064.db"))
    with TestClient(app) as test_client:
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


@pytest.mark.parametrize("ident", ["1.0", "1%20", "01", "-1", "abc", "+1", "1_0"])
def test_n1_hidden_routes_are_404_for_kx_with_odd_ids(client, ident):
    kx = make_person("kx", is_manager=True)
    sign_in(client, "kx")
    # A real project 1 and phase 1, so a 404 can only come from the hiding rule.
    project = client.post("/api/msop/projects", json={
        "name": "Fake", "lead_id": kx["id"], "start_date": "2026-10-05",
        "expected_end": "2026-12-31"}).json()
    assert project["id"] == 1
    assert client.post("/api/msop/projects/1/phases", json={
        "name": "Build", "start_date": "2026-10-05", "end_date": "2026-10-16"}).status_code == 201
    for method, path, body in (
            ("PUT", f"/api/projects/{ident}", {"start_date": ""}),
            ("POST", f"/api/projects/{ident}/phases",
             {"name": "x", "start_date": "2026-11-02", "duration_weeks": 1}),
            ("POST", f"/api/projects/{ident}/layout", None),
            ("POST", f"/api/projects/{ident}/shift", {"days": 1, "items": []}),
            ("PUT", f"/api/phases/{ident}", {"name": "x"})):
        response = client.request(method, path, json=body)
        assert response.status_code == 404, (method, path, response.status_code)
    assert db.get_project(1)["start_date"] == "2026-10-05"
    assert db.get_phase(1)["name"] == "Build"


def test_n1_the_kept_qh_routes_are_not_hidden(client):
    # Task and project deletes stay reachable. Milestone writes and phase delete are
    # hidden since decision 026 (tests/test_msop_t088.py).
    from app.main import msop_route_is_hidden
    assert not msop_route_is_hidden("DELETE", "/api/deliverables/1")
    assert not msop_route_is_hidden("DELETE", "/api/projects/1")
    assert msop_route_is_hidden("PUT", "/api/projects/1.0")


# --- N2: the middleware stamps activity with the local date for kept QH writes

def test_n2_a_kept_qh_write_stamps_the_local_date(client, monkeypatch):
    import datetime as real_datetime
    from app import main as main_module

    class FakeDate(real_datetime.date):
        @classmethod
        def today(cls):
            return cls(2031, 3, 4)

    monkeypatch.setattr(main_module, "date", FakeDate)
    ann = make_person("ann")
    sign_in(client, "ann")
    project = client.post("/api/msop/projects", json={
        "name": "Fake", "lead_id": ann["id"], "start_date": "2026-10-05",
        "expected_end": "2026-12-31"}).json()
    with db.connect() as connection:
        connection.execute("UPDATE project SET last_activity_on = '2020-01-01'"
                           " WHERE id = ?", (project["id"],))
    phase = msop_store.create_phase(project["id"], "Build", "2026-10-05", "2026-11-30",
                                    at=real_datetime.date.today())
    response = client.post(f"/api/phases/{phase['id']}/deliverables", json={"name": "Door open"})
    assert response.status_code in (200, 201), response.text
    assert db.get_project(project["id"])["last_activity_on"] == "2031-03-04"


# --- N8: the page may only send the allowed method and path pairs ------------

ALLOWED_QH = [
    ("POST", r"/api/projects/\$\{[^}]+\}/milestones"),
    ("PUT", r"/api/milestones/\$\{[^}]+\}"),
    ("DELETE", r"/api/milestones/\$\{[^}]+\}"),
    ("DELETE", r"/api/phases/\$\{[^}]+\}"),
    ("POST", r"/api/phases/\$\{[^}]+\}/deliverables"),
    ("PUT", r"/api/deliverables/\$\{[^}]+\}"),
    ("DELETE", r"/api/deliverables/\$\{[^}]+\}"),
    ("DELETE", r"/api/projects/\$\{[^}]+\}"),
    # Dependencies line in Details (decision 021).
    ("POST", r"/api/dependencies"),
    ("DELETE", r"/api/dependencies/\$\{[^}]+\}"),
]


def test_n8_every_qh_call_is_an_allowed_method_and_path_pair():
    text = (TESTS.parent / "app" / "static" / "msop_project.js").read_text(encoding="utf-8")
    pairs = re.findall(r"send\(\"(\w+)\",\s*[`\"](/api/(?!msop/)[^`\"]*)[`\"]", text)
    assert pairs, "no QH calls found: the pattern is stale"
    for method, path in pairs:
        assert any(method == m and re.fullmatch(p, path) for m, p in ALLOWED_QH), (method, path)
    # The two the old prefix check let through:
    assert ("PUT", "/api/projects/${ctx.projectId}") not in pairs
