"""T-058: MSOP_DB_PATH picks the database file at startup. Fake data only."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import db, msop_admin, msop_store
from app.main import app
from scripts import msop_seed


@pytest.fixture(autouse=True)
def restore_path():
    yield
    db.set_db_path(db.DEFAULT_DB_PATH)


def people_in(path):
    with sqlite3.connect(path) as conn:
        return [r[0] for r in conn.execute("SELECT handle FROM person")]


def test_app_startup_uses_the_file_named_by_the_variable(tmp_path, monkeypatch):
    target = tmp_path / "chosen.db"
    monkeypatch.setenv("MSOP_DB_PATH", str(target))
    with TestClient(app):
        msop_store.create_person("zed", "Zed", "fakepass-zed12345")
    assert target.exists()
    assert people_in(target) == ["zed"]


def test_unset_variable_leaves_the_default(tmp_path, monkeypatch):
    monkeypatch.delenv("MSOP_DB_PATH", raising=False)
    other = str(tmp_path / "set_by_test.db")
    db.set_db_path(other)
    assert msop_store.apply_env_db_path() is None
    assert db._db_path == other


def test_empty_variable_counts_as_unset(tmp_path, monkeypatch):
    monkeypatch.setenv("MSOP_DB_PATH", "  ")
    assert msop_store.apply_env_db_path() is None
    assert db._db_path == db.DEFAULT_DB_PATH


def test_admin_cli_honours_the_variable(tmp_path, monkeypatch):
    target = tmp_path / "cli.db"
    monkeypatch.setenv("MSOP_DB_PATH", str(target))
    msop_admin.main(["create", "--handle", "ann", "--name", "Ann",
                     "--password", "fakepass-ann12345"])
    assert people_in(target) == ["ann"]


def test_admin_cli_flag_beats_the_variable(tmp_path, monkeypatch):
    env_file, flag_file = tmp_path / "env.db", tmp_path / "flag.db"
    monkeypatch.setenv("MSOP_DB_PATH", str(env_file))
    msop_admin.main(["--db", str(flag_file), "create", "--handle", "ann",
                     "--name", "Ann", "--password", "fakepass-ann12345"])
    assert people_in(flag_file) == ["ann"]
    assert not env_file.exists()


def test_seed_ignores_the_variable_and_needs_db(tmp_path, monkeypatch):
    target = tmp_path / "seeded.db"
    monkeypatch.setenv("MSOP_DB_PATH", str(target))
    with pytest.raises(SystemExit):   # decision 022: --db every time
        msop_seed.main([])
    assert not target.exists()


def test_seed_without_flag_or_variable_is_refused(monkeypatch):
    monkeypatch.delenv("MSOP_DB_PATH", raising=False)
    with pytest.raises(SystemExit):
        msop_seed.main([])
