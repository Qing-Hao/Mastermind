"""The fake seed data (Task 11, T-057). Invented people only."""

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import db, msop_store
from app.main import app
from msop_helpers import sign_in
from scripts import msop_seed


@pytest.fixture
def seeded(tmp_path):
    path = str(tmp_path / "seed.db")
    db.set_db_path(path)
    db.init_db()
    msop_seed.seed(date.today())
    with TestClient(app) as client:
        yield client
    db.set_db_path(db.DEFAULT_DB_PATH)


def manager_view(client, path):
    assert sign_in(client, "kx", msop_seed.PASSWORDS["kx"]).status_code == 200
    response = client.get(path)
    assert response.status_code == 200
    return response.json()


def rows():
    return {p["name"]: p for p in msop_store.project_rows(date.today())}


def test_seed_covers_every_status(seeded):
    overview = manager_view(seeded, "/api/msop/overview")
    found = {g["status"] for g in overview["groups"] if g["projects"]}
    assert found == {"delayed", "active", "not_started", "completed", "cancelled"}


def test_seed_has_a_deadline_moved_twice_with_reasons(seeded):
    moved = [p for p in rows().values() if p["deadline_moves"]["count"] == 2]
    assert moved and all(c["reason"].strip() for c in moved[0]["deadline_log"])


def test_seed_has_a_late_milestone_and_a_quiet_project_on_the_bell(seeded):
    msop_store.refresh_alerts(date.today())
    kinds = {a["kind"] for a in manager_view(seeded, "/api/msop/alerts")}
    assert {"milestone_late", "no_activity", "delayed", "end_moved"} <= kinds


def test_seed_expectations_met_not_met_and_not_assessed(seeded):
    states = {e["state"] for p in rows().values() for e in p["expectations"]}
    assert states == {"met", "not_met", "not_assessed"}


def test_seed_has_an_expectation_judged_after_its_project_year(seeded):
    found = [(p, e) for p in rows().values() for e in p["expectations"]
             if e["assessed_on"]
             and int(e["assessed_on"][:4]) > int(p["actual_end"][:4] if p["actual_end"]
                                                 else p["expected_end"][:4])]
    assert found


def test_seed_has_cancelled_with_reason_and_early_and_late_completions(seeded):
    projects = rows().values()
    assert any(p["cancelled_on"] and p["cancel_reason"] for p in projects)
    assert {p["ended"] for p in projects} >= {"early", "late"}


def test_seed_people_roles_and_a_disabled_leaver_on_an_old_project(seeded):
    people = {p["handle"]: p for p in msop_store.list_people(include_disabled=True)}
    assert people["kx"]["is_manager"] and people["kx"]["is_admin"]
    leavers = [p for p in people.values() if p["disabled"]]
    assert leavers
    old = [p for p in rows().values() if leavers[0]["id"] in p["assignee_ids"]]
    assert old and all(p["archived"] for p in old)


def test_seed_has_a_member_on_two_projects_and_every_project_has_a_lead(seeded):
    projects = list(rows().values())
    counts = {}
    for p in projects:
        for a in p["assignees"]:
            counts[a["person_id"]] = counts.get(a["person_id"], 0) + 1
        assert sum(1 for a in p["assignees"] if a["role"] == "lead") == 1
    assert max(counts.values()) >= 2


def test_seed_refuses_a_database_that_already_has_projects(seeded):
    with pytest.raises(msop_seed.SeedError):
        msop_seed.seed(date.today())


def test_seed_command_refuses_twice_and_names_the_database(tmp_path, capsys):
    path = str(tmp_path / "cli.db")
    assert msop_seed.main(["--db", path]) == 0
    assert msop_seed.main(["--db", path]) == 1
    assert "already has people or projects" in capsys.readouterr().err
    db.set_db_path(db.DEFAULT_DB_PATH)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM project").fetchone()[0] >= 9
