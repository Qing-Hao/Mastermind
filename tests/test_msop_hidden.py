"""Our copy hides QH's Map, Sprint and Issues tabs (decision 008)."""

import re

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from msop_helpers import make_person, sign_in


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        make_person("ali")
        assert sign_in(test_client, "ali").status_code == 200
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


def visible_tab_labels(html):
    """Labels of the nav buttons (id tab-*) that carry no `hidden` attribute."""
    labels = []
    for match in re.finditer(r'<button\b([^>]*)>(.*?)</button>', html, re.S):
        attrs, inner = match.groups()
        if not re.search(r'\bid="tab-', attrs):
            continue
        if re.search(r'(?<![\w-])hidden(?![\w-])', attrs):
            continue
        label = re.search(r'class="nav-label">([^<]*)<', inner)
        labels.append(label.group(1).strip())
    return labels


def test_shell_has_no_map_sprint_issues_tabs(client):
    html = client.get("/").text
    labels = visible_tab_labels(html)
    assert "Project Status" in labels
    assert "Gantt Chart" in labels
    for gone in ("Map", "Sprint", "Issues"):
        assert gone not in labels


def test_import_is_hidden_and_its_button_too(client):
    assert client.post("/api/import", json={}).status_code == 404
    html = client.get("/").text
    assert re.search(r'<span class="foot-menu"[^>]*\bhidden\b', html)
    assert 'id="export"' in html


def test_hidden_views_are_not_routable_in_the_shell(client):
    js = client.get("/static/app.js").text
    assert "HIDDEN_VIEWS" in js


def test_expired_session_goes_to_our_sign_in_page(client):
    js = client.get("/static/app.js").text
    assert '"/auth/signin?next="' not in js
    assert 'location.href = "/msop/signin"' in js
