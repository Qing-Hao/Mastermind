"""Pure rules for status, % met, deadlines (Task 7, decisions 008, 010). Fake data only."""

from datetime import date

import pytest

from app import msop_rules

BASE = {"start_date": "2026-10-05", "expected_end": "2026-11-20",
        "first_expected_end": "2026-11-20", "actual_end": None,
        "cancelled_on": None}


@pytest.mark.parametrize("extra, today, status", [
    ({}, date(2026, 10, 1), "not_started"),
    ({}, date(2026, 10, 5), "active"),
    ({}, date(2026, 11, 20), "active"),
    ({}, date(2026, 11, 21), "delayed"),
    ({"actual_end": "2026-11-27"}, date(2026, 12, 1), "completed"),
    ({"cancelled_on": "2026-10-02"}, date(2026, 10, 1), "cancelled"),
    ({"cancelled_on": "2026-10-02", "actual_end": "2026-11-27"},
     date(2026, 12, 1), "cancelled"),
])
def test_status_order(extra, today, status):
    assert msop_rules.project_status({**BASE, **extra}, today) == status


def test_pct_met_none_without_expectations():
    assert msop_rules.pct_met([]) is None
    items = [{"state": "met"}] + [{"state": "not_assessed"}] * 3
    assert msop_rules.pct_met(items) == 25


def test_days_to_deadline_negative_when_late():
    assert msop_rules.days_to_deadline(BASE, date(2026, 11, 6)) == 14
    assert msop_rules.days_to_deadline(BASE, date(2026, 12, 11)) == -21


def test_deadline_moves():
    project = {**BASE, "expected_end": "2026-11-27"}
    assert msop_rules.deadline_moves(project, [{}, {}]) == {"count": 2, "days": 7}


def test_archived_after_14_days():
    project = {**BASE, "actual_end": "2026-12-04"}
    assert msop_rules.is_archived(project, date(2026, 12, 18)) is False
    assert msop_rules.is_archived(project, date(2026, 12, 19)) is True
    assert msop_rules.is_archived(BASE, date(2027, 6, 1)) is False


def test_ended_early_or_late():
    assert msop_rules.ended_early_or_late(BASE) is None
    assert msop_rules.ended_early_or_late({**BASE, "actual_end": "2026-11-19"}) == "early"
    assert msop_rules.ended_early_or_late({**BASE, "actual_end": "2026-11-21"}) == "late"
    assert msop_rules.ended_early_or_late({**BASE, "actual_end": "2026-11-20"}) is None


def test_milestone_bar():
    today = date(2026, 11, 1)
    milestones = [
        {"target_date": "2026-10-10", "achieved": 1},
        {"target_date": "2026-10-20", "achieved": 0},
        {"target_date": "2026-11-01", "achieved": 0},
        {"target_date": "2026-11-15", "achieved": 0},
    ]
    assert msop_rules.milestone_bar(milestones, today) == [
        "achieved", "late", "ahead", "ahead"]
    assert msop_rules.milestone_bar([], today) == []
