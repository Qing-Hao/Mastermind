"""Task 12: the first screens. No browser runs here, so these tests read the
frontend files the way a reviewer would: what index.html loads, what the code is
forbidden to do, and that the page is served to a signed-in person."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from msop_helpers import make_person, sign_in

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
OUR_JS = ["msop_core.js", "msop_overview.js", "msop_project.js", "msop_gantt.js",
          "msop_expectations.js", "msop_performance.js", "msop_people.js", "msop_shell.js"]

# QH routes our copy answers 404 (MSOP.md). The screens must never ask for them.
HIDDEN_ROUTES = ["/auth/", "/api/mine", "/api/late", "/api/workload", "/api/sso",
                 "/api/sprints", "/api/issues", "/api/fortnight", "/api/rules",
                 "/api/graph", "/api/tracks", "/ws"]


@pytest.fixture
def client(tmp_path):
    db.set_db_path(str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        make_person("ali")
        assert sign_in(test_client, "ali").status_code == 200
        yield test_client
    db.set_db_path(db.DEFAULT_DB_PATH)


def source(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_index_loads_our_files_before_qh_app_js():
    html = source("index.html")
    assert '<link rel="stylesheet" href="/static/msop.css">' in html
    positions = [html.index(f'src="/static/{name}"') for name in OUR_JS]
    assert positions == sorted(positions)
    assert positions[-1] < html.index('src="/static/app.js"')


def test_our_files_are_served(client):
    for name in OUR_JS + ["msop.css"]:
        assert client.get(f"/static/{name}").status_code == 200, name


@pytest.mark.parametrize("name", OUR_JS)
def test_no_html_injection_with_api_data(name):
    text = source(name)
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
                   "eval(", "new Function"):
        assert banned not in text, f"{name} uses {banned}"


@pytest.mark.parametrize("name", OUR_JS + ["msop.css"])
def test_no_external_origin(name):
    # The SVG namespace is an identifier, not something the browser fetches.
    text = source(name).replace("http://www.w3.org/2000/svg", "")
    assert not re.search(r"(?:https?:)?//[a-z0-9.-]+\.[a-z]{2,}", text, re.I)


@pytest.mark.parametrize("name", OUR_JS)
def test_shell_never_asks_for_a_hidden_qh_route(name):
    text = source(name)
    for route in HIDDEN_ROUTES:
        assert route not in text, f"{name} names {route}"


def test_qh_boot_is_skipped_when_our_shell_owns_the_page():
    """app.js would call /auth/status, /api/mine, /ws and the rest at boot."""
    text = source("app.js")
    assert re.search(r"if \(!window\.MSOP_OWN_SHELL\) \{\s*\n\s*bindEvents\(\);", text)
    assert "window.MSOP_OWN_SHELL = true" in source("msop_core.js")


def test_shell_shows_who_is_signed_in_and_offers_sign_out_and_password():
    text = source("msop_shell.js")
    assert "Signed in as" in text
    assert "Sign out" in text and "Change password" in text
    assert "/api/msop/session" in text and "/api/msop/me/password" in text


def test_overview_uses_only_our_apis():
    text = source("msop_overview.js") + source("msop_shell.js")
    for route in ("/api/msop/overview", "/api/msop/overview.csv", "/api/msop/alerts",
                  "/api/msop/people", "/api/msop/accounts"):
        assert route in text, route
    assert not re.search(r'"/api/(?!msop/)', text)


def test_overview_has_both_views_and_the_old_completed_toggle():
    text = source("msop_overview.js")
    for needle in ("Tiles", "Table", "Show completed over 2 weeks ago",
                   "Download CSV", "No milestones", "judged at the end"):
        assert needle in text, needle


def test_status_filter_defaults_leave_out_completed_and_cancelled():
    text = source("msop_overview.js")
    assert '["active", "delayed", "not_started"]' in text


def test_sign_in_page_posts_to_our_session_route():
    text = source("msop_signin.html")
    assert "/api/msop/session" in text
    assert "http-equiv" not in text and "<script src" not in text


# --- Task 13: the project page (T-061) ---------------------------------------

# QH routes the page may still call: milestones, tasks, phase delete, project delete.


def test_project_page_only_calls_our_apis_and_the_allowed_qh_routes():
    text = source("msop_project.js")
    for route in ("/api/msop/projects/", "/deadline", "/actual-end", "/cancel", "/reopen",
                  "/comments", "/expectations", "/assignments", "/stakeholders",
                  "/api/msop/target-templates", "/api/msop/phases/"):
        assert route in text, route
    # QH's hidden project edit and phase add/edit/layout/shift are never asked for.
    for banned in ("/layout", "/shift"):
        assert banned not in text
    calls = re.findall(r"[\"`](/api/(?!msop/)[^\"`]*)", text)
    for call in calls:
        assert re.match(r"/api/(?:projects/\$\{[^}]+\}(?:/milestones)?|milestones/|"
                        r"phases/|deliverables/|dependencies/)", call) \
            or call in ("/api/projects/", "/api/dependencies"), call


def test_project_page_says_why_controls_are_disabled():
    text = source("msop_project.js")
    assert "Only this project's assignees can edit it" in text
    assert "Only a supervisor can edit targets" in text
    assert "Only a supervisor can delete" in text


def test_project_page_has_the_required_controls():
    text = source("msop_project.js")
    for needle in ("Change expected end", "Reason", "Actual end", "Cancel project", "Reopen",
                   "Add target", "Comments", "Write a message", "Solution requirements (Timeline)",
                   "Delete project", "Project settings",
                   "Stakeholders", "Blocked"):
        assert needle in text, needle


def test_project_page_shows_comment_time_in_local_time_and_never_the_qh_owner():
    text = source("msop_project.js")
    assert "created_at" in text and "new Date(" in text
    assert ".owner" not in text


def test_shell_hands_the_project_route_to_the_project_page():
    text = source("msop_shell.js")
    assert "MSOP.project.mount" in text
    assert "next build step" not in text


# --- Task 14: the Gantt Chart and Project Expectations (T-068) -----------------


def test_shell_hands_gantt_and_expectations_routes_to_their_screens():
    text = source("msop_shell.js")
    assert "MSOP.gantt.mount" in text and "MSOP.expectations.mount" in text
    assert 'placeholder(root, "Gantt Chart"' not in text
    assert 'placeholder(root, "Project Expectations"' not in text


def test_gantt_screen_has_its_controls_and_only_our_routes():
    text = source("msop_gantt.js")
    for needle in ("/api/msop/gantt", "Month", "Quarter", "Year", "Expand all", "Fold all",
                   "First expected end", "Moved on", "judged at the end", "Finished",
                   "past the expected end"):
        assert needle in text, needle
    assert "gantt.csv" not in text and "Download CSV" not in text   # spec: no CSV here
    assert not re.search(r'"/api/(?!msop/)', text)


def test_gantt_dates_shown_come_from_the_local_day_helper():
    text = source("msop_gantt.js")
    assert "localDay" in text           # the moved-on day, from the stamp, local
    assert "toISOString" not in text    # that would give the UTC day


def test_gantt_segments_are_focusable_images():
    text = source("msop_gantt.js")
    assert '"tabindex": "0"' in text or "tabindex: \"0\"" in text
    assert 'role: "img"' in text


def test_expectations_screen_has_csv_filters_and_the_standard_tooltips():
    text = source("msop_expectations.js")
    for needle in ("/api/msop/expectations", "/api/msop/expectations.csv", "Download CSV",
                   "Only a supervisor can edit targets", "Only a supervisor can delete",
                   "No targets yet", "judged at the end", "Add target"):
        assert needle in text, needle
    assert "Due" not in text.replace("judged", "")   # the Due column is gone


def test_index_loads_the_new_screens_before_the_shell():
    html = source("index.html")
    assert html.index("msop_gantt.js") < html.index("msop_shell.js")
    assert html.index("msop_expectations.js") < html.index("msop_shell.js")
