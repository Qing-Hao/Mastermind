"""The year review's dry run, mirroring `scripts/review_dry_run.py`.

What matters most is that it never writes to what it reads: the database and the
sprint folder it is pointed at are byte-for-byte the same afterwards, with no new
file beside them. Every path here is under `tmp_path`.
"""

import gc
import hashlib
import os
import sqlite3

import pytest

from app import db, main
from scripts import review_dry_run

SPRINT = """# Sprint 1 · 2026-03-02 → 2026-03-16

## 3. Product Work

| Task | PIC | Reviewer | SP | Status |
| --- | --- | --- | --- | --- |
| Token refresh | @QingHao 60% @Bernard 40% | @Bernard | 5 | Done |
| Retry | @QingHao 70% @Bernard 70% | | 3 | Done |
| Cache | @QingHao | @Bob | 2 | Done ✅ |

## 4. Extra

| Task | Who | SP | Status |
| --- | --- | --- | --- |
| Hotfix | @QingHao | 2 | Done |

## 5. Unplanned / Interrupt Work

| Date | Work | PIC | Actual Time |
|---|---|---|---|
| 03-04 | Incident | @Bernard | 2h |
"""


def snapshot(folder):
    return {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in sorted(os.listdir(folder))}


@pytest.fixture
def inputs(tmp_path):
    data = tmp_path / "data"
    sprints = tmp_path / "sprints"
    data.mkdir()
    sprints.mkdir()
    db.set_db_path(str(data / "roadmap.db"))
    db.init_db()
    db.create_project("Payments", "2026-03-02", owner="Hao")
    db.set_db_path(db.DEFAULT_DB_PATH)
    # Fold the write-ahead log into the file before tidying up, or deleting the
    # -wal below would take the project with it. Connections close on collection.
    gc.collect()
    with sqlite3.connect(data / "roadmap.db") as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
    for leftover in os.listdir(data):
        if leftover != "roadmap.db":
            path = data / leftover
            if path.is_dir():
                for inner in os.listdir(path):
                    os.remove(path / inner)
                path.rmdir()
            else:
                os.remove(path)
    (sprints / "01.md").write_text(SPRINT, encoding="utf-8")
    return data, sprints


def test_it_reads_copies_and_leaves_the_originals_untouched(inputs):
    data, sprints = inputs
    before = (snapshot(data), snapshot(sprints))
    sprints_dir = main.SPRINTS_DIR

    review_dry_run.run(2026, str(data / "roadmap.db"), str(sprints), ["QingHao", "Bernard"])

    assert (snapshot(data), snapshot(sprints)) == before
    assert main.SPRINTS_DIR == sprints_dir
    assert db._db_path == db.DEFAULT_DB_PATH


def test_it_names_what_the_page_would_miscount(inputs):
    data, sprints = inputs
    found = review_dry_run.run(2026, str(data / "roadmap.db"), str(sprints),
                               ["QingHao", "Bernard"])

    assert [one["value"] for one in found["suspicious_statuses"]] == ["Done ✅"]
    assert found["skipped_tables"] == [{"sprint": 1, "headers": ["Who"]}]
    assert found["tables_without_points"] == []
    assert found["tables_without_reviewer"] == []
    assert found["unknown_mentions"] == {"Bob": 1}
    assert [one["problem"] for one in found["problems"]] == ["Shares add up to 140%, not 100%."]
    assert found["projects"]["unmatched_owners"] == ["Hao"]
    assert found["team"]["product"] == {"sp": 5.0, "items": 1}
    assert found["team"]["interrupt_hours"] == 2.0

    text = review_dry_run.render(found)
    assert "Done ✅" in text and "has Who" in text and "@Bob" in text


def test_an_empty_directory_is_called_out(inputs):
    data, sprints = inputs
    found = review_dry_run.run(2026, str(data / "roadmap.db"), str(sprints))
    assert found["people"] == []
    assert "Nobody is in the directory" in review_dry_run.render(found)


def test_a_work_table_with_no_reviewer_column_is_called_out(inputs):
    data, sprints = inputs
    (sprints / "02.md").write_text("""# Sprint 2 · 2026-03-16 → 2026-03-30

## 4. Enablement / Platform Work

| Task | PIC | SP | Status |
| --- | --- | --- | --- |
| Upgrade | @QingHao | 3 | Done |
""", encoding="utf-8")
    found = review_dry_run.run(2026, str(data / "roadmap.db"), str(sprints), ["QingHao"])
    assert found["tables_without_reviewer"] == [
        {"sprint": 2, "section": "4. Enablement / Platform Work"}]
    assert "has no Reviewer column" in review_dry_run.render(found)
