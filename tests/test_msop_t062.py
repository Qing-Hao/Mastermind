"""T-062: the T-060 audit fixes (I1, I3, N1, N3 to N9) and Create project. Fake data only."""

import logging
import re
from datetime import date
from pathlib import Path

import pytest

from app import db, msop_store
from msop_helpers import make_person

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
ROOT = Path(__file__).resolve().parent.parent


def source(name):
    return (STATIC / name).read_text(encoding="utf-8")


@pytest.fixture
def fresh(tmp_path):
    db.set_db_path(str(tmp_path / "t062.db"))
    db.init_db()
    yield
    db.set_db_path(db.DEFAULT_DB_PATH)


# --- I1: QH's hashchange listener must not run under our shell ---------------

def test_i1_qh_hashchange_listener_is_inside_the_own_shell_guard():
    text = source("app.js")
    assert re.search(r"if \(!window\.MSOP_OWN_SHELL\) \{\s*window\.addEventListener\("
                     r"\"hashchange\", applyHash\);\s*\}", text)
    assert text.count('addEventListener("hashchange"') == 1


def test_i1_no_other_unguarded_top_level_qh_listener_touches_the_route():
    # pagehide and resize are the only other top-level ones; neither touches the hash.
    text = source("app.js")
    top = re.findall(r"^(?:window|document)\.addEventListener\(\"(\w+)\"", text, re.M)
    assert sorted(top) == ["pagehide", "resize"]


# --- I3: the count says what the old-completed toggle hides ------------------

def test_i3_count_label_uses_hidden_old_completed():
    text = source("msop_overview.js")
    assert "data.hidden_old_completed" in text
    assert "data.hidden}" not in text and "data.hidden " not in text


# --- N1: which database file is served ---------------------------------------

def test_n1_a_relative_db_path_is_refused_with_a_clear_message():
    with pytest.raises(msop_store.DbPathError, match="absolute"):
        msop_store.apply_env_db_path({"MSOP_DB_PATH": "data/live.db"})
    assert db._db_path == db.DEFAULT_DB_PATH


def test_n1_the_served_file_is_logged(tmp_path, caplog):
    target = tmp_path / "served.db"
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        try:
            assert msop_store.apply_env_db_path({"MSOP_DB_PATH": str(target)}) == str(target)
        finally:
            db.set_db_path(db.DEFAULT_DB_PATH)
    assert str(target) in caplog.text


def test_n1_wal_and_shm_files_are_ignored_by_git():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "*.db-wal" in lines and "*.db-shm" in lines


# --- N4: the bell can say when the last activity was -------------------------

def test_n4_an_alert_carries_the_projects_last_activity_day(fresh):
    kx = make_person("kx", is_manager=True)
    ann = make_person("ann")
    project = msop_store.create_project("Fake rollout", ann["id"], "2026-10-05",
                                        "2026-11-20", at=date(2026, 10, 5))
    msop_store.touch_activity(project["id"], date(2026, 11, 12))
    msop_store.refresh_alerts(date(2026, 11, 23))
    alerts = msop_store.alerts_for(kx, date(2026, 11, 23))
    assert alerts and all(a["last_activity_on"] == "2026-11-12" for a in alerts)


def test_n4_the_no_activity_text_names_the_last_activity_and_the_working_days():
    text = source("msop_shell.js")
    assert "last_activity_on" in text and "working days" in text
    assert "5 working days or more" not in text


# --- N3: the hover card -------------------------------------------------------

def test_n3_hover_card_shows_the_local_moved_date_and_the_spec_reason_wording():
    text = source("msop_overview.js")
    assert "No reason recorded" in text
    assert "localDay(move.changed_at)" in text
    assert "day(move.changed_at" not in text


def test_n3_the_bell_says_no_reason_recorded():
    assert "none given" not in source("msop_shell.js")
    assert "No reason recorded" in source("msop_shell.js")


# --- N5: filter choices -------------------------------------------------------

def test_n5_filters_say_everyone_and_offer_no_account():
    text = source("msop_overview.js")
    assert '"Everyone"' in text
    assert "No account (General)" in text
    assert "ctx.people.map" not in text


# --- N6: tile details ---------------------------------------------------------

def test_n6_milestone_bar_is_in_date_order(fresh):
    ann = make_person("ann")
    project = msop_store.create_project("Fake rollout", ann["id"], "2026-10-05",
                                        "2027-03-01", at=date(2026, 10, 5))
    db.create_milestone(project["id"], "Late one", target_date="2026-10-20")
    db.create_milestone(project["id"], "Far one", target_date="2027-02-01")
    # created last but earliest: the bar must put it first
    first = db.create_milestone(project["id"], "Early one", target_date="2026-10-10")
    with db.connect() as connection:
        connection.execute("UPDATE milestone SET achieved = 1 WHERE id = ?", (first["id"],))
    shown = [p for p in msop_store.project_rows(date(2026, 11, 1))
             if p["id"] == project["id"]][0]
    assert shown["milestone_bar"] == ["achieved", "late", "ahead"]


def test_n6_a_completed_tile_with_no_items_says_so_once():
    text = source("msop_overview.js")
    assert "if (p.expectations_total) foot.push(metBar(p))" in text
    assert re.search(r'p\.status === "completed"\) \{\s*(?://[^\n]*\s*)?if \(!p\.expectations_total\) return null',
                     text)


# --- N7: the tab order follows the 10 Dec spec (T-083 QS4: Targets before Performance) ---

def test_n7_tab_order_follows_the_spec():
    text = source("msop_shell.js")
    order = [text.index(f'label: "{n}"') for n in
             ("Project Status", "Gantt Chart", "Project Targets and Goals", "Performance Tracking")]
    assert order == sorted(order)


# --- N8: the hover card goes when the screen changes --------------------------

def test_n8_the_card_is_hidden_on_route_change_and_when_the_bell_or_a_dialog_opens():
    overview = source("msop_overview.js")
    assert "hideCard" in source("msop_overview.js") and "MSOP.hideCard" in overview
    shell = source("msop_shell.js")
    assert shell.count("MSOP.hideCard") >= 3  # route, bell, dialogs


# --- N9: the source checks see backtick calls and the core file ---------------

def test_n9_core_is_checked_and_template_strings_are_checked():
    text = source("msop_core.js") + source("msop_overview.js") + source("msop_shell.js") \
        + source("msop_project.js")
    calls = re.findall(r"`(/api/(?!msop/|projects/\$\{|milestones/|phases/|deliverables/|dependencies/)[^`]*)", text)
    assert calls == []


# --- I2: Create project -------------------------------------------------------

def test_i2_create_project_dialog_posts_to_our_route_and_shows_the_422_text():
    text = source("msop_shell.js")
    assert "Create project" in text
    assert '"/api/msop/projects"' in text
    assert 'method: "POST"' in text
    assert "lead_id" in text and "expected_end" in text and "account_name" in text
    assert "accountPicker" in text  # the account is picked from the Settings list
    assert "msop-error" in text


def test_i2_the_overview_and_the_sidebar_both_have_the_button():
    assert "MSOP.createProject" in source("msop_overview.js")
    shell = source("msop_shell.js")
    assert shell.count("Create project") >= 2
