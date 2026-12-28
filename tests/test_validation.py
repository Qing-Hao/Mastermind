from datetime import date, timedelta

import pytest

from app.validation import (
    DEFAULT_SETTINGS,
    check_effort_duration_mismatch,
    check_phase_within_project,
    check_project_dependency_order,
    effective_velocity,
    find_dependency_cycle,
    fortnight_milestones,
    fortnight_slice,
    fortnight_window,
    milestone_band,
    phase_band,
    implied_weeks,
    next_phase_boundary,
    phase_end_date,
    check_milestone_overdue,
    check_phase_done_without_deliverables,
    check_phase_overdue,
    days_late,
    last_open_milestone_date,
    overdue_items,
    phases_late,
    phases_ready_to_close,
    project_effort_points,
    completion_fraction,
    deliverable_progress,
    phase_challenges,
    project_progress,
    project_span,
    last_weekday_before,
    project_stage,
    is_quarter_period,
    quarter_bounds,
    quarter_of,
    quarters_spanned,
    relative_layout,
    retrack,
    roadmap_quarters,
    shift_quarter,
    same_stored_value,
    sequential_layout,
    reorder_by_date,
    shift_offer,
    stage_next_steps,
    phases_left_open,
    stale_expectations,
    task_rings,
    task_state,
    task_tally,
    track_path,
    track_value,
    validate_plan,
    validate_portfolio,
)

PROJECT = {
    "id": 1,
    "name": "Payments",
    "start_date": "2026-01-05",
    "velocity_override": None,
}

LEDGER = {
    "id": 2,
    "name": "Ledger",
    "start_date": "2026-01-05",
    "velocity_override": None,
}


# At the default velocity of 20 over a 14-day sprint, a consistent phase has
# points == weeks * 10. Fixtures below stick to that unless testing V1.
def make_phase(phase_id=1, name="Phase", start="2026-01-05", weeks: float = 6, points=60):
    return {
        "id": phase_id,
        "project_id": 1,
        "name": name,
        "start_date": start,
        "duration_weeks": weeks,
        "effort_points": points,
    }


# --- derived values ---------------------------------------------------------


def test_end_date_is_derived_from_start_plus_duration():
    phase = make_phase(start="2026-01-05", weeks=6)
    assert phase_end_date(phase) == date(2026, 2, 16)


def test_fractional_duration_rounds_down_to_whole_days():
    phase = make_phase(start="2026-01-05", weeks=1.5)
    assert phase_end_date(phase) == date(2026, 1, 15)


def test_project_override_beats_global_velocity():
    assert effective_velocity(PROJECT, DEFAULT_SETTINGS) == 20
    overridden = {**PROJECT, "velocity_override": 35}
    assert effective_velocity(overridden, DEFAULT_SETTINGS) == 35


def test_implied_weeks_matches_the_worked_example():
    assert implied_weeks(55, 20, 14) == pytest.approx(5.5)


def test_implied_weeks_is_none_when_velocity_is_zero():
    assert implied_weeks(55, 0, 14) is None


# --- what a writer expected --------------------------------------------------


def test_a_tick_is_the_same_value_in_either_shape():
    assert same_stored_value(1, True)
    assert same_stored_value(0, False)
    assert not same_stored_value(1, False)


def test_a_whole_number_of_weeks_is_the_same_value_as_its_float():
    assert same_stored_value(4.0, 4)
    assert not same_stored_value(4.0, 4.5)


def test_text_and_empty_and_null_compare_as_they_stand():
    assert same_stored_value("", "")
    assert same_stored_value(None, None)
    assert not same_stored_value("", None)
    assert not same_stored_value("Design", "design")


def test_only_the_fields_that_moved_come_back():
    row = {"name": "Design", "effort_points": 55, "done": 1}
    assert stale_expectations(row, {"name": "Design", "done": True}) == []
    assert stale_expectations(row, {"name": "Discovery", "effort_points": 40}) == [
        "effort_points", "name"]


def test_a_field_the_row_does_not_have_is_not_stale():
    assert stale_expectations({"name": "Design"}, {"invented": "whatever"}) == []


def test_no_expectation_is_never_stale():
    assert stale_expectations({"name": "Design"}, {}) == []


# --- V1 ---------------------------------------------------------------------


def test_v1_fires_on_the_acceptance_criterion_example():
    """6 weeks entered against 55 pts at velocity 20 implies 5.5 weeks."""
    phase = make_phase(weeks=6, points=55)
    warning = check_effort_duration_mismatch(phase, 20, DEFAULT_SETTINGS)
    assert warning is not None
    assert warning.rule == "V1"
    assert "5.5 weeks" in warning.message
    assert "6 weeks" in warning.message


def test_v1_silent_when_duration_matches_effort_exactly():
    phase = make_phase(weeks=6, points=60)
    assert check_effort_duration_mismatch(phase, 20, DEFAULT_SETTINGS) is None


def test_v1_respects_a_widened_tolerance():
    phase = make_phase(weeks=6, points=55)
    relaxed = {**DEFAULT_SETTINGS, "v1_tolerance_pct": 20.0}
    assert check_effort_duration_mismatch(phase, 20, relaxed) is None


def test_v1_skipped_for_zero_duration():
    phase = make_phase(weeks=0, points=55)
    assert check_effort_duration_mismatch(phase, 20, DEFAULT_SETTINGS) is None


# --- project span -----------------------------------------------------------


def test_span_runs_from_the_earliest_start_to_the_latest_end():
    phases = [
        make_phase(1, "Design", start="2026-01-05", weeks=4),   # ends 2026-02-02
        make_phase(2, "Build", start="2026-02-02", weeks=6),    # ends 2026-03-16
    ]
    assert project_span(PROJECT, phases) == (date(2026, 1, 5), date(2026, 3, 16))


def test_last_weekday_steps_back_over_the_weekend():
    """A Monday end is exclusive: the last day worked is the Friday before."""
    assert last_weekday_before(date(2027, 9, 20)) == date(2027, 9, 17)  # Mon -> Fri


def test_last_weekday_is_the_day_before_midweek():
    """A fractional-week phase can end midweek; then it is simply the day before."""
    assert last_weekday_before(date(2026, 3, 18)) == date(2026, 3, 17)  # Wed -> Tue


def test_last_weekday_from_a_sunday_or_saturday_end():
    assert last_weekday_before(date(2026, 3, 22)) == date(2026, 3, 20)  # Sun -> Fri
    assert last_weekday_before(date(2026, 3, 21)) == date(2026, 3, 20)  # Sat -> Fri


def test_last_weekday_of_no_end_is_none():
    assert last_weekday_before(None) is None


def test_span_start_can_precede_the_project_start_date():
    """A phase dated before its project still counts -- V4 reports that, and V2
    needs to see where the work really begins."""
    phases = [make_phase(1, "Design", start="2025-12-01", weeks=4)]
    start, _ = project_span(PROJECT, phases)
    assert start == date(2025, 12, 1)


def test_span_of_a_project_with_no_phases_has_no_end():
    assert project_span(PROJECT, []) == (date(2026, 1, 5), None)


def test_span_is_empty_when_nothing_is_scheduled():
    unscheduled = {**PROJECT, "start_date": ""}
    phases = [make_phase(1, "Design", start=""), make_phase(2, "Build", start="")]
    assert project_span(unscheduled, phases) == (None, None)


def test_span_ignores_unscheduled_phases_among_dated_ones():
    phases = [
        make_phase(1, "Design", start="2026-01-05", weeks=4),
        make_phase(2, "Build", start=""),
    ]
    assert project_span(PROJECT, phases) == (date(2026, 1, 5), date(2026, 2, 2))


# --- relative layout (the W1/W2 timeline) -----------------------------------


def test_relative_layout_stacks_phases_back_to_back_from_week_zero():
    phases = [
        make_phase(1, "Design", start="", weeks=2),
        make_phase(2, "Build", start="", weeks=4),
        make_phase(3, "QA", start="", weeks=1),
    ]
    assert relative_layout(phases) == {1: 0.0, 2: 2.0, 3: 6.0}


def test_relative_layout_of_no_phases_is_empty():
    assert relative_layout([]) == {}


def test_relative_layout_starts_a_single_phase_at_week_zero():
    assert relative_layout([make_phase(1, "Design", start="", weeks=3)]) == {1: 0.0}


def test_relative_layout_carries_half_weeks():
    phases = [
        make_phase(1, "Spike", start="", weeks=0.5),
        make_phase(2, "Build", start="", weeks=1.5),
        make_phase(3, "QA", start="", weeks=0.5),
    ]
    assert relative_layout(phases) == {1: 0.0, 2: 0.5, 3: 2.0}


def test_relative_layout_ignores_dates_already_on_the_phases():
    """Arranging is not scheduling: a dated phase stacks like any other, which
    is why the W-grid and the calendar can legitimately disagree."""
    phases = [
        make_phase(1, "Design", start="2026-06-01", weeks=2),
        make_phase(2, "Build", start="", weeks=4),
    ]
    assert relative_layout(phases) == {1: 0.0, 2: 2.0}


def test_relative_layout_agrees_with_sequential_layout():
    """The W-grid is the pre-image of 'Lay out sequentially': same order, same
    widths, so laying out later produces exactly the shape that was arranged."""
    phases = [
        make_phase(1, "Design", start="", weeks=2),
        make_phase(2, "Build", start="", weeks=4),
        make_phase(3, "QA", start="", weeks=1),
    ]
    project_start = date(2026, 1, 5)
    placements = sequential_layout(phases, project_start.isoformat())

    for phase_id, offset in relative_layout(phases).items():
        expected = project_start + timedelta(days=offset * 7)
        assert placements[phase_id] == expected.isoformat()


# --- shift offer ------------------------------------------------------------


def shift_plan():
    """Design ends (exclusive) on 30 Nov. Build API and Build UI run side by side
    from that day; Hardening sits a week after them, behind a buffer."""
    phases = [
        {**make_phase(1, "Discovery", start="2026-11-02", weeks=2), "status": "done"},
        {**make_phase(2, "Design", start="2026-11-16", weeks=2), "status": "active"},
        {**make_phase(3, "Build API", start="2026-11-30", weeks=3), "status": "planned"},
        {**make_phase(4, "Build UI", start="2026-11-30", weeks=3), "status": "planned"},
        {**make_phase(5, "Hardening", start="2026-12-28", weeks=2), "status": "planned"},
        {**make_phase(6, "Someday", start="", weeks=2), "status": "planned"},
    ]
    milestones = [
        {"id": 10, "name": "Kick-off", "target_date": "2026-11-02", "achieved": 1},
        {"id": 11, "name": "Sign-off", "target_date": "2026-11-30", "achieved": 0},
        {"id": 12, "name": "Launch", "target_date": "2027-01-11", "achieved": 0},
        {"id": 13, "name": "Undated", "target_date": "", "achieved": 0},
    ]
    return phases, milestones


def test_shift_offer_moves_everything_from_the_old_end_by_the_same_days():
    phases, milestones = shift_plan()
    offer = shift_offer(phases, milestones, 2, "2026-11-30", 7)
    moved = [(item["kind"], item["id"], item["from"], item["to"]) for item in offer["move"]]
    assert moved == [
        ("phase", 3, "2026-11-30", "2026-12-07"),
        ("phase", 4, "2026-11-30", "2026-12-07"),   # alongside Build API, still later
        ("milestone", 11, "2026-11-30", "2026-12-07"),
        ("phase", 5, "2026-12-28", "2027-01-04"),   # the week of buffer survives
        ("milestone", 12, "2027-01-11", "2027-01-18"),
    ]
    assert offer["skip"] == []


def test_shift_offer_never_offers_the_edited_phase_or_anything_before_it():
    phases, milestones = shift_plan()
    ids = {item["id"] for item in shift_offer(phases, milestones, 2, "2026-11-30", 7)["move"]}
    assert not ids & {1, 2, 10}


def test_shift_offer_leaves_done_and_achieved_items_and_says_why():
    phases, milestones = shift_plan()
    phases[2]["status"] = "done"
    milestones[2]["achieved"] = 1
    offer = shift_offer(phases, milestones, 2, "2026-11-30", 7)
    assert [(item["id"], item["reason"]) for item in offer["skip"]] == [
        (3, "done"), (12, "achieved")]
    assert {item["id"] for item in offer["move"]} == {4, 5, 11}


def test_shift_offer_ignores_undated_rows():
    phases, milestones = shift_plan()
    offer = shift_offer(phases, milestones, 2, "2026-11-30", 7)
    listed = {item["id"] for item in offer["move"] + offer["skip"]}
    assert 6 not in listed and 13 not in listed


def test_shift_offer_pulls_earlier_when_a_phase_got_shorter():
    phases, milestones = shift_plan()
    offer = shift_offer(phases, milestones, 2, "2026-11-30", -7)
    assert offer["move"][0]["to"] == "2026-11-23"


def test_shift_offer_is_empty_with_no_movement_or_no_old_end():
    phases, milestones = shift_plan()
    assert shift_offer(phases, milestones, 2, "2026-11-30", 0) == {"move": [], "skip": []}
    assert shift_offer(phases, milestones, 2, "", 7) == {"move": [], "skip": []}


def gate_rows():
    """Table order as dragged: Design, Build, Beta, Launch, then Sign-off at the
    bottom as a gate, although it is dated with Build."""
    phases = [{"id": 1, "name": "Design", "sort_order": 0},
              {"id": 2, "name": "Build", "sort_order": 1}]
    milestones = [{"id": 10, "name": "Beta", "sort_order": 2},
                  {"id": 11, "name": "Launch", "sort_order": 3},
                  {"id": 12, "name": "Sign-off", "sort_order": 4}]
    return phases, milestones


def test_reorder_by_date_lifts_only_the_out_of_order_row():
    phases, milestones = gate_rows()
    new = {("phase", 2): "2026-12-07", ("milestone", 10): "2026-12-28",
           ("milestone", 11): "2027-01-18", ("milestone", 12): "2026-12-07"}
    result = reorder_by_date(phases, milestones, new)
    order = {(row["kind"], row["id"]): row["to"] for row in result["orders"]}
    assert order == {("milestone", 12): 2, ("milestone", 10): 3, ("milestone", 11): 4}
    # Beta and Launch went down one each, but only Sign-off was re-placed.
    assert [row["name"] for row in result["replaced"]] == ["Sign-off"]


def test_reorder_by_date_never_moves_a_row_the_shift_does_not_touch():
    phases, milestones = gate_rows()
    # Launch is unticked: it keeps its slot, and Sign-off climbs only past Beta.
    new = {("phase", 2): "2026-12-07", ("milestone", 10): "2026-12-28",
           ("milestone", 12): "2026-12-07"}
    order = {(row["kind"], row["id"]): row["to"]
             for row in reorder_by_date(phases, milestones, new)["orders"]}
    assert order == {("milestone", 12): 2, ("milestone", 10): 4}


def test_reorder_by_date_keeps_the_table_order_on_a_tie():
    phases, milestones = gate_rows()
    new = {("phase", 2): "2026-12-07", ("milestone", 10): "2026-12-07"}
    assert reorder_by_date(phases, milestones, new) == {"orders": [], "replaced": []}


# --- V2 ---------------------------------------------------------------------


def test_v2_fires_when_successor_starts_before_predecessor_ends():
    predecessor_phases = [make_phase(1, "Design", start="2026-01-05", weeks=4)]
    successor_phases = [make_phase(2, "Build", start="2026-01-19", weeks=4)]
    successor = {**LEDGER, "start_date": "2026-01-19"}
    warning = check_project_dependency_order(
        PROJECT, predecessor_phases, successor, successor_phases
    )
    assert warning is not None
    assert warning.rule == "V2"
    assert warning.project_id == 2
    assert warning.related_project_id == 1
    assert warning.phase_id is None


def test_v2_silent_when_successor_starts_exactly_at_handoff():
    predecessor_phases = [make_phase(1, "Design", start="2026-01-05", weeks=4)]
    successor_phases = [make_phase(2, "Build", start="2026-02-02", weeks=4)]
    successor = {**LEDGER, "start_date": "2026-02-02"}
    assert phase_end_date(predecessor_phases[0]) == date(2026, 2, 2)
    assert check_project_dependency_order(
        PROJECT, predecessor_phases, successor, successor_phases
    ) is None


def test_v2_skipped_when_the_predecessor_has_no_scheduled_phases():
    """No phases means no derived end, so there is no handoff to be early for."""
    successor = {**LEDGER, "start_date": "2026-01-05"}
    assert check_project_dependency_order(
        PROJECT, [], successor, [make_phase(2, "Build", start="2026-01-05")]
    ) is None


def test_v2_skipped_while_the_successor_is_unscheduled():
    predecessor_phases = [make_phase(1, "Design", start="2026-01-05", weeks=4)]
    successor = {**LEDGER, "start_date": ""}
    assert check_project_dependency_order(
        PROJECT, predecessor_phases, successor, [make_phase(2, "Build", start="")]
    ) is None


# --- V3 ---------------------------------------------------------------------


def test_v3_returns_none_for_an_acyclic_graph():
    deps = [
        {"predecessor_project_id": 1, "successor_project_id": 2},
        {"predecessor_project_id": 2, "successor_project_id": 3},
        {"predecessor_project_id": 1, "successor_project_id": 3},
    ]
    assert find_dependency_cycle(deps) is None


def test_v3_detects_a_simple_cycle():
    deps = [
        {"predecessor_project_id": 1, "successor_project_id": 2},
        {"predecessor_project_id": 2, "successor_project_id": 1},
    ]
    cycle = find_dependency_cycle(deps)
    assert cycle is not None
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {1, 2}


def test_v3_detects_a_longer_cycle():
    deps = [
        {"predecessor_project_id": 1, "successor_project_id": 2},
        {"predecessor_project_id": 2, "successor_project_id": 3},
        {"predecessor_project_id": 3, "successor_project_id": 1},
    ]
    cycle = find_dependency_cycle(deps)
    assert cycle is not None
    assert set(cycle) == {1, 2, 3}


def test_v3_detects_a_project_depending_on_itself():
    deps = [{"predecessor_project_id": 4, "successor_project_id": 4}]
    assert find_dependency_cycle(deps) == [4, 4]


# --- V4 ---------------------------------------------------------------------


def test_v4_fires_when_phase_precedes_its_project():
    phase = make_phase(start="2025-12-01")
    warning = check_phase_within_project(phase, PROJECT)
    assert warning is not None
    assert warning.rule == "V4"


def test_v4_silent_when_phase_starts_on_project_start():
    assert check_phase_within_project(make_phase(start="2026-01-05"), PROJECT) is None


# --- whole plan -------------------------------------------------------------


def test_validate_plan_collects_warnings_from_every_rule_it_owns():
    # Design sits before the project start (V4); Build has effort implying
    # 5.5w against 6w entered (V1).
    phases = [
        make_phase(1, "Design", start="2025-12-01", weeks=4, points=40),
        make_phase(2, "Build", start="2026-01-05", weeks=6, points=55),
    ]
    warnings = validate_plan(PROJECT, phases)
    assert {w.rule for w in warnings} == {"V1", "V4"}


def test_validate_plan_is_clean_for_a_consistent_plan():
    phases = [
        make_phase(1, "Design", start="2026-01-05", weeks=4, points=40),
        make_phase(2, "Build", start="2026-02-02", weeks=6, points=60),
    ]
    assert validate_plan(PROJECT, phases) == []


def test_validate_plan_never_reports_v2():
    """Phase order inside a project is the user's business -- no rule reads it."""
    phases = [
        make_phase(1, "Design", start="2026-02-02", weeks=4, points=40),
        make_phase(2, "Build", start="2026-01-05", weeks=6, points=60),
    ]
    assert [w.rule for w in validate_plan(PROJECT, phases)] == []


# --- whole portfolio --------------------------------------------------------


def test_validate_portfolio_reports_v2_across_two_projects():
    phases = {
        1: [make_phase(1, "Design", start="2026-01-05", weeks=4, points=40)],
        2: [make_phase(2, "Build", start="2026-01-19", weeks=4, points=40)],
    }
    deps = [{"predecessor_project_id": 1, "successor_project_id": 2}]
    warnings = validate_portfolio(
        [PROJECT, {**LEDGER, "start_date": "2026-01-19"}], phases, deps
    )
    assert [w.rule for w in warnings] == ["V2"]
    assert warnings[0].project_id == 2


def test_validate_portfolio_is_clean_when_the_handoff_holds():
    phases = {
        1: [make_phase(1, "Design", start="2026-01-05", weeks=4, points=40)],
        2: [make_phase(2, "Build", start="2026-02-02", weeks=4, points=40)],
    }
    deps = [{"predecessor_project_id": 1, "successor_project_id": 2}]
    assert validate_portfolio(
        [PROJECT, {**LEDGER, "start_date": "2026-02-02"}], phases, deps
    ) == []


def test_validate_portfolio_ignores_dependencies_on_missing_projects():
    phases = {1: [make_phase(1, "Design", start="2026-01-05", weeks=4, points=40)]}
    deps = [{"predecessor_project_id": 1, "successor_project_id": 99}]
    assert validate_portfolio([PROJECT], phases, deps) == []


def test_validate_portfolio_handles_a_project_with_no_phases():
    deps = [{"predecessor_project_id": 1, "successor_project_id": 2}]
    assert validate_portfolio([PROJECT, LEDGER], {}, deps) == []


# --- project summaries (map view) -------------------------------------------


def test_progress_counts_only_done_phases():
    phases = [
        {**make_phase(1), "status": "done"},
        {**make_phase(2), "status": "in_progress"},
        {**make_phase(3), "status": "planned"},
    ]
    assert project_progress(phases) == {"done": 1, "total": 3}


def test_progress_of_a_project_with_no_phases_is_zero_of_zero():
    assert project_progress([]) == {"done": 0, "total": 0}


def test_phase_challenges_keeps_only_the_phases_that_raised_one():
    phases = [
        {"id": 1, "name": "Design", "challenge": "", "status": "done"},
        {"id": 2, "name": "Build", "challenge": "Keys late", "status": "in_progress"},
        {"id": 3, "name": "Ship", "challenge": "Who signs off?", "status": "done"},
    ]
    # In the order given, and a finished phase's challenge still counts: hiding
    # it by status would be the status deciding what is drawn (amendment 10).
    assert phase_challenges(phases) == [
        {"phase_id": 2, "name": "Build", "challenge": "Keys late"},
        {"phase_id": 3, "name": "Ship", "challenge": "Who signs off?"},
    ]


def test_phase_challenges_ignores_blank_and_missing():
    phases = [{"id": 1, "name": "Design", "challenge": "  \n"}, {"id": 2, "name": "Old"}]
    assert phase_challenges(phases) == []


def test_deliverable_progress_counts_the_ticks():
    items = [{"done": 1}, {"done": 0}, {"done": 1}, {"done": 0}]
    assert deliverable_progress(items) == {"done": 2, "total": 4}


def test_deliverable_progress_of_a_project_naming_none_is_zero_of_zero():
    """Not 0% and not complete: there is no honest fraction of nothing.

    The same 0-of-0 trap that ruled out deriving a project's `done` rung from
    these ticks. Every caller decides what to draw for it; none may divide.
    """
    assert deliverable_progress([]) == {"done": 0, "total": 0}


# --- completion: phases are the frame, deliverables fill their own share -----


def tick(done):
    return {"done": 1 if done else 0}


def test_completion_gives_every_phase_an_equal_share():
    """Three phases, one delivered: a third, however many rows were written.

    The flat models this replaced would have read 100% here -- every deliverable
    in the project is ticked, but they all sit under one of the three phases.
    """
    phases = [make_phase(1), make_phase(2), make_phase(3)]
    assert completion_fraction(phases, {1: [tick(True), tick(True)]}) == 1 / 3


def test_a_phases_share_is_filled_by_the_deliverables_under_it():
    phases = [make_phase(1), make_phase(2)]
    named = {1: [tick(True), tick(True), tick(True), tick(False)], 2: [tick(False)]}
    # 3/4 of one phase and none of the other, halved.
    assert completion_fraction(phases, named) == 0.375


def test_granularity_does_not_become_weight():
    """One phase with 20 deliverables cannot outvote one with 2."""
    long_list = [tick(False)] * 20
    phases = [make_phase(1), make_phase(2)]
    assert completion_fraction(
        phases, {1: long_list, 2: [tick(True), tick(True)]}) == 0.5


def test_a_closed_phase_counts_whole_whatever_its_ticks_say():
    """Closing a phase is a decision, and the only exit for stale deliverables."""
    phases = [{**make_phase(1), "status": "done"}]
    assert completion_fraction(phases, {1: [tick(True), tick(False)]}) == 1.0


def test_a_phase_naming_nothing_falls_back_to_its_status():
    phases = [{**make_phase(1), "status": "done"}, make_phase(2)]
    assert completion_fraction(phases, {}) == 0.5


def test_in_progress_counts_as_nothing_finished():
    """It says work started, not how much is done. A half would be invented."""
    phases = [{**make_phase(1), "status": "in_progress"}]
    assert completion_fraction(phases, {}) == 0.0


def test_a_project_with_no_phases_has_no_completion_at_all():
    """No frame, no fraction -- and `None` is not zero. Callers draw nothing."""
    assert completion_fraction([], {}) is None


def test_effort_points_sum_the_phases_own_estimates():
    phases = [make_phase(1, points=40), make_phase(2, points=15)]
    assert project_effort_points(phases) == 55


def test_effort_points_of_a_project_with_no_phases_is_zero():
    assert project_effort_points([]) == 0


def test_next_phase_boundary_picks_the_soonest_boundary_ahead():
    phases = [
        make_phase(1, "Design", start="2026-01-05", weeks=4),   # ends 2026-02-02
        make_phase(2, "Build", start="2026-03-02", weeks=2),
    ]
    # The Design end date beats the Build start date.
    assert next_phase_boundary(phases, date(2026, 1, 10)) == "2026-02-02"


def test_next_phase_boundary_ignores_boundaries_already_passed():
    phases = [make_phase(1, "Design", start="2026-01-05", weeks=4)]
    assert next_phase_boundary(phases, date(2026, 3, 1)) is None


def test_next_phase_boundary_counts_a_boundary_falling_today():
    phases = [make_phase(1, "Design", start="2026-01-05", weeks=4)]
    assert next_phase_boundary(phases, date(2026, 1, 5)) == "2026-01-05"


def test_next_phase_boundary_is_none_while_everything_is_unscheduled():
    phases = [make_phase(1, "Design", start=""), make_phase(2, "Build", start="")]
    assert next_phase_boundary(phases, date(2026, 1, 5)) is None


# --- the derived stage ladder -----------------------------------------------


def deliverable(deliverable_id, phase_id, name="Wireframes"):
    return {"id": deliverable_id, "phase_id": phase_id, "name": name, "sort_order": 0}


def milestone(milestone_id, name="Private beta", achieved=0, target_date=""):
    return {"id": milestone_id, "name": name, "achieved": achieved,
            "target_date": target_date, "sort_order": 0}


# Committed work. 'planned' and 'active' are the same thing to the ladder, so
# these two fixtures differ only in their dates.
COMMITTED = {**PROJECT, "stage": "planned"}
UNDATED = {**PROJECT, "start_date": "", "stage": "planned"}

# One checkpoint, not yet reached: what a shaped-but-undelivered plan looks like.
OPEN = [milestone(1)]
REACHED = [milestone(1, achieved=1)]

# The fixture phase runs 2026-01-05 for six weeks, so it ends 2026-02-16.
DURING = date(2026, 1, 20)
BEFORE = date(2025, 12, 1)
AFTER = date(2026, 6, 1)


def test_a_project_with_no_phases_is_planning():
    assert project_stage(COMMITTED, [], [], OPEN, DURING) == "planning"


def test_a_project_whose_phases_name_nothing_is_planning():
    phases = [make_phase(1, "Design", start=""), make_phase(2, "Build", start="")]
    assert project_stage(UNDATED, phases, [], OPEN, DURING) == "planning"


def test_one_named_phase_is_enough_to_leave_planning():
    """Coverage is not all-or-nothing any more: the old rule read `planning`
    for six of seven real projects because one thin phase outranked everything."""
    phases = [make_phase(1, "Design", start=""), make_phase(2, "Build", start="")]
    assert project_stage(UNDATED, phases, [deliverable(1, 1)], OPEN,
                         DURING) == "planned"


def test_a_shaped_plan_with_no_dates_is_planned():
    phases = [make_phase(1, "Design", start="")]
    assert project_stage(UNDATED, phases, [deliverable(1, 1)], OPEN,
                         DURING) == "planned"


def test_the_same_plan_with_nothing_to_aim_at_is_planning():
    """Checkpoint presence replaced the `draft_complete` switch as this gate."""
    phases = [make_phase(1, "Design", start="")]
    assert project_stage(UNDATED, phases, [deliverable(1, 1)], [],
                         DURING) == "planning"


def test_a_fully_dated_project_reads_from_the_calendar():
    phases = [make_phase(1, "Design")]
    deliverables = [deliverable(1, 1)]
    assert project_stage(COMMITTED, phases, deliverables, OPEN, BEFORE) == "dated"
    assert project_stage(COMMITTED, phases, deliverables, OPEN, DURING) == "active"
    assert project_stage(COMMITTED, phases, deliverables, OPEN, AFTER) == "overdue"


def test_dates_outrank_the_planning_gate():
    """The inversion this ladder guards against: a project that is dated and
    running must never read `planning` merely because nobody wrote a checkpoint."""
    phases = [make_phase(1, "Design"), make_phase(2, "Build")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], [],
                         DURING) == "active"


def test_a_half_placed_project_is_not_on_the_calendar_yet():
    """One undated phase means the span is incomplete, so it stays in the tray."""
    phases = [make_phase(1, "Design"), make_phase(2, "Build", start="")]
    deliverables = [deliverable(1, 1), deliverable(2, 2)]
    assert project_stage(UNDATED, phases, deliverables, OPEN, DURING) == "planned"


def test_dated_phases_under_an_undated_project_are_not_scheduled_yet():
    phases = [make_phase(1, "Design"), make_phase(2, "Build")]
    deliverables = [deliverable(1, 1), deliverable(2, 2)]
    assert project_stage(UNDATED, phases, deliverables, OPEN, DURING) == "planned"


def test_the_ladder_ignores_whether_a_deliverable_is_ticked():
    """Naming the work is planning; ticking it is progress, which is not this."""
    phases = [make_phase(1, "Design")]
    ticked = [{**deliverable(1, 1), "done": 1}]
    unticked = [{**deliverable(1, 1), "done": 0}]
    assert project_stage(COMMITTED, phases, ticked, OPEN, DURING) == "active"
    assert project_stage(COMMITTED, phases, unticked, OPEN, DURING) == "active"


def test_ready_is_derived_once_every_milestone_is_achieved():
    """What the plan was aiming at has been reached, so the plan is ready to
    finish -- and only a person finishing it makes it `done` (amendment 18)."""
    phases = [make_phase(1), make_phase(2)]
    reached = [milestone(1, "Private beta", achieved=1),
               milestone(2, "Launch", achieved=1)]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], reached,
                         AFTER) == "ready"


def test_only_the_stored_stage_reads_done():
    phases = [make_phase(1)]
    reached = [milestone(1, "Launch", achieved=1)]
    finished = {**COMMITTED, "stage": "done", "end_kind": "finished"}
    assert project_stage(finished, phases, [deliverable(1, 1)], reached, AFTER) == "done"
    # A legacy close with nothing reached still reads done: the stored stage wins.
    legacy = {**COMMITTED, "stage": "done"}
    assert project_stage(legacy, phases, [], OPEN, AFTER) == "done"


def test_one_unreached_milestone_keeps_a_project_off_done():
    phases = [make_phase(1), make_phase(2)]
    mixed = [milestone(1, "Private beta", achieved=1), milestone(2, "Launch")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], mixed,
                         AFTER) == "overdue"


def test_a_project_with_no_milestones_is_never_vacuously_done():
    """`all([])` is True, which is the 0-of-0 trap. A plan aiming at nothing
    cannot have arrived, so the count is checked before the ticks."""
    phases = [make_phase(1), make_phase(2)]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], [],
                         AFTER) == "overdue"


def test_the_runway_is_the_furthest_open_checkpoint():
    assert last_open_milestone_date([
        milestone(1, "Meeting", target_date="2026-01-20"),
        milestone(2, "Launch", target_date="2026-03-02"),
    ]) == date(2026, 3, 2)


def test_nothing_open_and_dated_names_no_runway():
    assert last_open_milestone_date([]) is None
    assert last_open_milestone_date([milestone(1)]) is None
    assert last_open_milestone_date(
        [milestone(1, achieved=1, target_date="2026-03-02")]) is None


def test_a_checkpoint_still_ahead_is_runway_the_phases_do_not_name():
    """The Gigamon case: one phase ended two days ago, the checkpoint it was
    aimed at falls in three. The plan has not run out of runway, and the bell
    agreed -- V6 skips the phase, which was closed."""
    phases = [make_phase(1, "Research", start="2026-01-05", weeks=1)]
    ahead = [milestone(1, "Meeting", target_date="2026-01-20")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], ahead,
                         date(2026, 1, 14)) == "active"


def test_the_alarm_returns_once_that_checkpoint_is_behind_too():
    phases = [make_phase(1, "Research", start="2026-01-05", weeks=1)]
    ahead = [milestone(1, "Meeting", target_date="2026-01-20")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], ahead,
                         date(2026, 1, 21)) == "overdue"


def test_a_ticked_checkpoint_ahead_is_not_runway():
    """It is behind the plan whatever its date says, so it cannot hold the
    alarm off. Two checkpoints, because one ticked one is `done`."""
    phases = [make_phase(1, "Research", start="2026-01-05", weeks=1)]
    mixed = [milestone(1, "Meeting", achieved=1, target_date="2026-01-20"),
             milestone(2, "Launch")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], mixed,
                         date(2026, 1, 14)) == "overdue"


def test_an_undated_checkpoint_is_not_runway_either():
    phases = [make_phase(1, "Research", start="2026-01-05", weeks=1)]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], OPEN,
                         date(2026, 1, 14)) == "overdue"


def test_runway_does_not_pull_a_project_forward_into_active():
    """The stretch only moves the far end. A project that has not started is
    still `dated`, however far out its checkpoint is."""
    phases = [make_phase(1, "Design")]
    ahead = [milestone(1, "Meeting", target_date="2026-09-30")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], ahead,
                         BEFORE) == "dated"


def test_a_blown_checkpoint_still_shows_with_another_one_ahead():
    """Runway and lateness are separate questions: the far checkpoint holds the
    span open, and the one already missed still rings."""
    phases = [make_phase(1, "Research", start="2026-01-05", weeks=1)]
    both = [milestone(1, "Meeting", target_date="2026-01-08"),
            milestone(2, "Launch", target_date="2026-09-30")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], both,
                         date(2026, 1, 14)) == "overdue"


def test_a_late_checkpoint_reads_overdue_inside_a_running_span():
    """The gap this closed: the last phase end had months to run, so the project
    read `active` while a checkpoint sat ten days past its date."""
    phases = [make_phase(1, "Design")]
    late = [milestone(1, "Private beta", target_date="2026-01-10")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], late,
                         DURING) == "overdue"


def test_a_ticked_checkpoint_is_never_late_however_old_its_date():
    """V8's rule, so V8's boundaries: reached late is not a problem to fix.

    The second checkpoint is what keeps this off `done` -- one ticked milestone
    on its own is every milestone, which is the rung above."""
    phases = [make_phase(1, "Design")]
    mixed = [milestone(1, "Private beta", achieved=1,
                       target_date="2026-01-10"),
             milestone(2, "Launch")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], mixed,
                         DURING) == "active"


def test_an_undated_checkpoint_cannot_be_late():
    phases = [make_phase(1, "Design")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], OPEN,
                         DURING) == "active"


def test_a_checkpoint_due_today_is_not_late_yet():
    phases = [make_phase(1, "Design")]
    today = [milestone(1, "Private beta", target_date=DURING.isoformat())]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], today,
                         DURING) == "active"


def test_a_late_checkpoint_beats_dated_before_the_work_starts():
    """A checkpoint dated before its own project is odd, but it has still
    passed, and the alarm outranks a span that has not opened."""
    phases = [make_phase(1, "Design")]
    late = [milestone(1, "Private beta", target_date="2025-11-01")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], late,
                         BEFORE) == "overdue"


def test_a_late_checkpoint_does_not_pull_an_undated_plan_to_overdue():
    """The placement decision: the alarm needs the project on the calendar
    first. V8 still reports this one, and `/api/late` still lists it."""
    phases = [make_phase(1, "Design", start="")]
    late = [milestone(1, "Private beta", target_date="2026-01-10")]
    assert project_stage(UNDATED, phases, [deliverable(1, 1)], late,
                         DURING) == "planned"


def test_every_checkpoint_reached_still_beats_a_late_one():
    """`ready` is decided above the span, where `done` was, so a plan that
    arrived cannot then be re-read as late -- and an achieved checkpoint is not
    late anyway."""
    phases = [make_phase(1, "Design")]
    reached = [milestone(1, "Private beta", achieved=1,
                         target_date="2026-01-10")]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], reached,
                         AFTER) == "ready"


def test_closing_every_phase_no_longer_derives_done():
    """`phase.status` fell out of the ladder: on the real file nothing
    maintained it, so this route was unreachable. It still feeds V6 and V7."""
    phases = [{**make_phase(1), "status": "done"},
              {**make_phase(2), "status": "done"}]
    assert project_stage(COMMITTED, phases, [deliverable(1, 1)], OPEN,
                         AFTER) == "overdue"


def test_the_manual_close_beats_the_ladder():
    """Cancelled work never reaches every checkpoint and must not nag forever."""
    closed = {**PROJECT, "stage": "done"}
    phases = [{**make_phase(1), "status": "planned"}]
    assert project_stage(closed, phases, [], OPEN, AFTER) == "done"


def test_an_idea_stays_an_idea_whatever_its_plan_says():
    """The portfolio filters on the stored stage, so the two must not disagree.
    Promoting an idea is a deliberate action, never an inference."""
    idea = {**PROJECT, "stage": "idea"}
    assert project_stage(idea, [], [], [], DURING) == "idea"
    phases = [make_phase(1, "Design")]
    assert project_stage(idea, phases, [deliverable(1, 1)], REACHED,
                         DURING) == "idea"


# --- the steps left to active -----------------------------------------------


def unmet(project, phases, deliverables, milestones):
    steps = stage_next_steps(project, phases, deliverables, milestones)
    return [step["key"] for step in steps if not step["met"]]


def test_an_empty_project_has_every_step_left():
    assert unmet(UNDATED, [], [], []) == [
        "phase", "deliverable", "checkpoint", "dates"]


def test_a_shaped_plan_with_no_checkpoint_needs_one_and_its_dates():
    """The case that asked for this: stuck at planning with no checkpoint."""
    phases = [make_phase(1, "Design", start="")]
    assert unmet(UNDATED, phases, [deliverable(1, 1)], []) == [
        "checkpoint", "dates"]


def test_dates_need_the_project_start_as_well_as_every_phase():
    phases = [make_phase(1, "Design")]
    dates = stage_next_steps(UNDATED, phases, [], [])[3]
    assert dates == {"key": "dates", "met": False,
                     "project_start": False, "undated_phases": 0}


def test_undated_phases_are_counted():
    phases = [make_phase(1, "Design"), make_phase(2, "Build", start=""),
              make_phase(3, "Ship", start="")]
    dates = stage_next_steps(COMMITTED, phases, [], [])[3]
    assert dates["met"] is False
    assert dates["undated_phases"] == 2


def test_the_steps_read_presence_and_never_a_tick():
    phases = [make_phase(1, "Design", start="")]
    ticked = [{**deliverable(1, 1), "done": 1}]
    assert (unmet(UNDATED, phases, ticked, REACHED)
            == unmet(UNDATED, phases, [deliverable(1, 1)], OPEN)
            == ["dates"])


@pytest.mark.parametrize("project, phases, deliverables, milestones", [
    (UNDATED, [], [], []),
    (UNDATED, [make_phase(1, start="")], [], OPEN),
    (UNDATED, [make_phase(1, start="")], [deliverable(1, 1)], []),
    (UNDATED, [make_phase(1, start="")], [deliverable(1, 1)], OPEN),
    (COMMITTED, [make_phase(1), make_phase(2, start="")], [deliverable(1, 1)], OPEN),
    (COMMITTED, [make_phase(1)], [], []),
    (COMMITTED, [make_phase(1)], [deliverable(1, 1)], OPEN),
])
def test_the_steps_agree_with_the_ladder(project, phases, deliverables, milestones):
    """Dates met is exactly when the ladder leaves planning and planned."""
    steps = stage_next_steps(project, phases, deliverables, milestones)
    stage = project_stage(project, phases, deliverables, milestones, DURING)
    assert steps[3]["met"] == (stage not in ("planning", "planned"))
    if not steps[3]["met"]:
        # Before dates, the first three steps are what decides the rung.
        drafted = all(step["met"] for step in steps[:3])
        assert stage == ("planned" if drafted else "planning")


# --- V6 / V7 ----------------------------------------------------------------


def test_v6_fires_once_a_phase_end_has_passed():
    phase = make_phase(1, "Design")          # ends 2026-02-16
    warning = check_phase_overdue({**phase, "status": "planned"}, AFTER)
    assert warning is not None
    assert warning.rule == "V6"
    assert warning.phase_id == 1
    assert "2026-02-16" in warning.message


def test_v6_is_quiet_before_the_end_and_once_the_phase_is_done():
    phase = {**make_phase(1, "Design"), "status": "planned"}
    assert check_phase_overdue(phase, DURING) is None
    assert check_phase_overdue({**phase, "status": "done"}, AFTER) is None


def test_v6_skips_an_unscheduled_phase():
    phase = {**make_phase(1, "Design", start=""), "status": "planned"}
    assert check_phase_overdue(phase, AFTER) is None


def test_phases_late_counts_what_v6_finds_and_nothing_else():
    # Phase 1 ran past its end while phase 2 is under way: the project's rung
    # is still `active`, and this is the count shown beside it.
    first = {**make_phase(1, "Design", start="2026-01-05", weeks=4), "status": "in_progress"}
    second = {**make_phase(2, "Build", start="2026-02-02", weeks=12), "status": "planned"}
    today = date(2026, 3, 1)
    assert phases_late([first, second], today) == 1
    # Never started counts the same once its end has passed; done never does;
    # unscheduled never does -- V6's own boundaries, asked rather than copied.
    assert phases_late([{**first, "status": "planned"}, second], today) == 1
    assert phases_late([{**first, "status": "done"}, second], today) == 0
    assert phases_late([{**first, "start_date": ""}, second], today) == 0
    # One day past counts; the end day itself does not.
    end = date(2026, 2, 2)
    assert phases_late([first], end) == 0
    assert phases_late([first], date(2026, 2, 3)) == 1
    assert phases_late([], today) == 0


def test_v7_fires_when_a_done_phase_names_nothing():
    phase = {**make_phase(1, "Design"), "status": "done"}
    warning = check_phase_done_without_deliverables(phase, [])
    assert warning is not None
    assert warning.rule == "V7"
    assert warning.phase_id == 1


def test_v7_reads_presence_and_never_the_tick():
    """Rule 4: the tick fires no rule. An unticked deliverable still counts."""
    phase = {**make_phase(1, "Design"), "status": "done"}
    unticked = [{**deliverable(1, 1), "done": 0}]
    assert check_phase_done_without_deliverables(phase, unticked) is None


def test_v7_is_quiet_while_the_phase_is_open():
    phase = {**make_phase(1, "Design"), "status": "planned"}
    assert check_phase_done_without_deliverables(phase, []) is None


def test_validate_plan_skips_the_newer_rules_without_their_inputs():
    """Both default to None, which skips rather than inventing a clock."""
    phases = [{**make_phase(1, "Design"), "status": "done"}]
    assert [w.rule for w in validate_plan(PROJECT, phases)] == []
    with_both = validate_plan(PROJECT, phases, None, {}, AFTER)
    assert [w.rule for w in with_both] == ["V7"]


# --- V8 ---------------------------------------------------------------------


def test_v8_fires_once_a_checkpoint_target_date_has_passed():
    late = {**milestone(4, "Ethics sign-off", target_date="2026-02-11"),
            "project_id": 1}
    warning = check_milestone_overdue(late, AFTER)
    assert warning is not None
    assert warning.rule == "V8"
    assert warning.milestone_id == 4
    assert warning.project_id == 1
    # V8 belongs to a project and to no phase, which is the whole reason
    # `milestone_id` had to exist.
    assert warning.phase_id is None
    assert "2026-02-11" in warning.message


def test_v8_is_quiet_once_the_checkpoint_is_ticked():
    """A checkpoint reached late is not a problem to fix. V6's rule, V6's reason."""
    reached = milestone(4, achieved=1, target_date="2026-02-11")
    assert check_milestone_overdue(reached, AFTER) is None


def test_v8_skips_an_undated_checkpoint():
    """`""` is unscheduled, here as everywhere else. Chased up in the project view."""
    assert check_milestone_overdue(milestone(4), AFTER) is None


def test_v8_is_quiet_on_the_day_it_is_due():
    """Due today is not late, matching V6's boundary exactly."""
    due_today = milestone(4, target_date=DURING.isoformat())
    assert check_milestone_overdue(due_today, DURING) is None
    assert check_milestone_overdue(due_today, AFTER) is not None


# --- what is past its date, across everything -------------------------------


def open_phase(phase_id, name, start, project_id=1):
    return {**make_phase(phase_id, name, start=start, weeks=1, points=10),
            "project_id": project_id, "status": "planned"}


def test_days_late_counts_only_backwards():
    """Today and anything ahead of it are zero, never negative."""
    assert days_late("2026-01-05", "2026-01-20") == 15
    assert days_late("2026-01-20", "2026-01-20") == 0
    assert days_late("2026-02-20", "2026-01-20") == 0
    assert days_late(None, "2026-01-20") == 0


def test_overdue_items_carries_both_rules_worst_first():
    phases = {1: [open_phase(1, "Design", "2026-01-05"),      # ends 2026-01-12
                  open_phase(2, "Build", "2026-05-04")]}      # ends 2026-05-11
    milestones = {1: [milestone(9, "Ethics sign-off",
                                target_date="2026-03-02")]}
    groups = overdue_items([PROJECT], phases, milestones, date(2026, 6, 1))

    assert len(groups) == 1
    assert groups[0]["project_id"] == 1 and groups[0]["name"] == "Payments"
    # Worst first: Design slipped in January, the checkpoint in March, Build in
    # May. Both rules are in one list, ordered by how late rather than by kind.
    assert [(item["rule"], item["days_late"]) for item in groups[0]["items"]] == [
        ("V6", 140), ("V8", 91), ("V6", 21)]


def test_overdue_items_drops_a_project_with_nothing_late():
    phases = {1: [open_phase(1, "Design", "2026-01-05")],
              2: [open_phase(3, "Ship", "2026-09-07", project_id=2)]}
    groups = overdue_items([PROJECT, LEDGER], phases, {}, date(2026, 6, 1))

    assert [group["project_id"] for group in groups] == [1]


def test_overdue_items_looks_only_at_the_projects_it_is_given():
    """`projects` is the filter -- an idea never reaches this at all."""
    phases = {1: [open_phase(1, "Design", "2026-01-05")],
              2: [open_phase(3, "Ship", "2026-01-05", project_id=2)]}
    groups = overdue_items([LEDGER], phases, {}, date(2026, 6, 1))

    assert [group["project_id"] for group in groups] == [2]


def test_overdue_items_asks_the_rules_rather_than_the_dates():
    """A done phase and a ticked checkpoint are both silent, as V6 and V8 say."""
    phases = {1: [{**open_phase(1, "Design", "2026-01-05"), "status": "done"}]}
    milestones = {1: [milestone(9, achieved=1, target_date="2026-03-02")]}
    assert overdue_items([PROJECT], phases, milestones, date(2026, 6, 1)) == []


def test_overdue_items_orders_projects_by_their_worst():
    phases = {1: [open_phase(1, "Design", "2026-05-04")],
              2: [open_phase(3, "Ship", "2026-01-05", project_id=2)]}
    groups = overdue_items([PROJECT, LEDGER], phases, {}, date(2026, 6, 1))

    assert [group["project_id"] for group in groups] == [2, 1]


# --- phases waiting to be closed --------------------------------------------

# The alert's second list. A readout, not a rule: it reports that a phase's ticks
# and its status disagree, and every one of these tests is about it *reporting*.
# Rule 4 is the last one, and it is the important one.


def ticked(deliverable_id, phase_id, done=1, name="Wireframes"):
    return {**deliverable(deliverable_id, phase_id, name), "done": done}


def test_ready_to_close_names_a_phase_with_every_box_ticked():
    phases = {1: [open_phase(1, "Design", "2026-01-05")]}
    by_phase = {1: [ticked(10, 1), ticked(11, 1, name="Copy")]}
    groups = phases_ready_to_close([PROJECT], phases, by_phase)

    assert len(groups) == 1
    assert groups[0]["project_id"] == 1 and groups[0]["name"] == "Payments"
    item = groups[0]["items"][0]
    assert item["phase_id"] == 1 and item["name"] == "Design"
    assert (item["done"], item["total"]) == (2, 2)
    assert item["message"] == (
        "'Design' has all 2 deliverables ticked and is not marked done.")


def test_ready_to_close_is_silent_while_a_box_is_open():
    phases = {1: [open_phase(1, "Design", "2026-01-05")]}
    by_phase = {1: [ticked(10, 1), ticked(11, 1, done=0, name="Copy")]}

    assert phases_ready_to_close([PROJECT], phases, by_phase) == []


def test_ready_to_close_skips_a_phase_already_done():
    """It has no button left to offer, whatever its ticks say."""
    phases = {1: [{**open_phase(1, "Design", "2026-01-05"), "status": "done"}]}
    by_phase = {1: [ticked(10, 1)]}

    assert phases_ready_to_close([PROJECT], phases, by_phase) == []


def test_ready_to_close_never_calls_an_empty_phase_ready():
    """0 of 0 is not complete -- `deliverable_progress`'s refusal, one level up.

    A phase that names nothing is V7's business, not this one's.
    """
    phases = {1: [open_phase(1, "Design", "2026-01-05")]}

    assert phases_ready_to_close([PROJECT], phases, {}) == []
    assert phases_ready_to_close([PROJECT], phases, {1: []}) == []


def test_ready_to_close_drops_a_project_with_nothing_ready():
    phases = {1: [open_phase(1, "Design", "2026-01-05")],
              2: [open_phase(3, "Ship", "2026-01-05", project_id=2)]}
    by_phase = {1: [ticked(10, 1, done=0)], 3: [ticked(30, 3)]}
    groups = phases_ready_to_close([PROJECT, LEDGER], phases, by_phase)

    assert [group["project_id"] for group in groups] == [2]


def test_ready_to_close_looks_only_at_the_projects_it_is_given():
    """`projects` is the filter, exactly as it is for `overdue_items`."""
    phases = {1: [open_phase(1, "Design", "2026-01-05")],
              2: [open_phase(3, "Ship", "2026-01-05", project_id=2)]}
    by_phase = {1: [ticked(10, 1)], 3: [ticked(30, 3)]}
    groups = phases_ready_to_close([LEDGER], phases, by_phase)

    assert [group["project_id"] for group in groups] == [2]


def test_ready_to_close_changes_nothing_it_reads():
    """**Rule 4.** The tick sets no stored value -- this one reports and stops."""
    phase = open_phase(1, "Design", "2026-01-05")
    rows = [ticked(10, 1)]
    phases_ready_to_close([PROJECT], {1: [phase]}, {1: rows})

    assert phase == open_phase(1, "Design", "2026-01-05")
    assert phase["status"] == "planned"
    assert rows == [ticked(10, 1)]


# --- the fortnight slice ----------------------------------------------------


# Monday 2026-08-03 to Sunday 2026-08-16, lead-out 2026-08-17 to 2026-08-23.
WINDOW = fortnight_window("2026-08-03")

COMMITTED_PROJECT = {**PROJECT, "stage": "planned", "track": "Core / Billing"}
SECOND_PROJECT = {**LEDGER, "stage": "planned", "track": "Core"}


def slice_phase(phase_id=1, name="Build", start="2026-08-04", weeks: float = 1,
                points=10, project_id=1, status="in_progress"):
    return {**make_phase(phase_id, name, start, weeks, points),
            "project_id": project_id, "status": status}


def band_of(**kwargs):
    return phase_band(slice_phase(**kwargs), WINDOW)


def test_the_window_snaps_back_to_its_monday_and_says_that_it_did():
    window = fortnight_window("2026-08-05")          # a Wednesday
    assert window["requested_start"] == "2026-08-05"
    assert window["start"] == "2026-08-03"
    assert window["end"] == "2026-08-16"
    assert window["lead_out_start"] == "2026-08-17"
    assert window["lead_out_end"] == "2026-08-23"
    assert window["days"] == 14


def test_a_monday_start_is_left_where_it_is():
    window = fortnight_window("2026-08-03")
    assert window["requested_start"] == window["start"] == "2026-08-03"


def test_today_rides_along_while_it_is_on_the_strip():
    assert fortnight_window("2026-08-03", today=date(2026, 8, 6))["today"] == "2026-08-06"
    # The lead-out is drawn, so the today line still has somewhere to go.
    assert fortnight_window("2026-08-03", today=date(2026, 8, 20))["today"] == "2026-08-20"


def test_today_outside_the_strip_is_none():
    assert fortnight_window("2026-08-03", today=date(2026, 7, 31))["today"] is None
    assert fortnight_window("2026-08-03", today=date(2026, 8, 24))["today"] is None
    assert fortnight_window("2026-08-03")["today"] is None


# --- bands ------------------------------------------------------------------


def test_a_phase_wholly_inside_the_fortnight_is_in_the_window_band():
    assert band_of(start="2026-08-04", weeks=1) == "window"


def test_a_phase_overlapping_either_edge_is_still_in_the_window_band():
    assert band_of(start="2026-07-27", weeks=2) == "window"     # ends 2026-08-10
    assert band_of(start="2026-08-14", weeks=2) == "window"     # ends 2026-08-28


def test_a_phase_ending_the_day_the_window_opens_is_in_the_window_band():
    """The end is the day work stops, not the last day of work. Nothing may
    fall between `end < start` and `start <= end`, so this belongs to a band."""
    assert band_of(start="2026-07-27", weeks=1) == "window"     # ends 2026-08-03


def test_a_phase_starting_in_the_following_week_is_lead_out():
    assert band_of(start="2026-08-17", weeks=1) == "lead_out"
    assert band_of(start="2026-08-23", weeks=1) == "lead_out"


def test_a_phase_starting_after_the_lead_out_is_in_no_band():
    assert band_of(start="2026-08-24", weeks=1) is None


def test_a_phase_that_ended_before_the_window_is_overdue_while_it_is_open():
    assert band_of(start="2026-07-06", weeks=2) == "overdue"    # ends 2026-07-20


def test_a_phase_that_ended_before_the_window_and_is_done_is_in_no_band():
    assert band_of(start="2026-07-06", weeks=2, status="done") is None


def test_an_unscheduled_phase_is_in_no_band():
    assert band_of(start="") is None


# --- lanes ------------------------------------------------------------------


LANE_KEYS = {
    "project_id", "project_name", "track", "phase_id", "phase_name",
    "start_date", "end_date", "effort_points", "duration_weeks", "status",
    "band", "clipped_start", "clipped_end", "deliverables",
}


def one_lane(phase, deliverables=None, project=COMMITTED_PROJECT):
    lanes = fortnight_slice(
        [project], {project["id"]: [phase]},
        {phase["id"]: deliverables} if deliverables else {}, WINDOW,
    )
    assert len(lanes) == 1
    return lanes[0]


def test_a_lane_carries_the_phase_whole_and_names_its_project():
    lane = one_lane(slice_phase(7, "Build", points=25, weeks=1))
    assert lane["project_id"] == 1
    assert lane["project_name"] == "Payments"
    assert lane["track"] == "Core / Billing"
    assert lane["phase_id"] == 7
    assert lane["phase_name"] == "Build"
    assert lane["start_date"] == "2026-08-04"
    assert lane["end_date"] == "2026-08-11"          # derived, never stored
    assert lane["effort_points"] == 25
    assert lane["duration_weeks"] == 1
    assert lane["status"] == "in_progress"
    assert lane["band"] == "window"


def test_nothing_in_the_slice_sums_points():
    """Invariant 2. A windowed points total is a points-per-day constant in
    disguise -- assert on the key sets so one cannot arrive quietly."""
    lane = one_lane(slice_phase())
    assert set(lane) == LANE_KEYS
    assert set(WINDOW) == {
        "requested_start", "start", "end", "lead_out_start", "lead_out_end",
        "days", "today",
    }


def test_a_phase_starting_before_the_window_is_clipped_at_the_start_only():
    lane = one_lane(slice_phase(start="2026-07-27", weeks=2))    # ends 2026-08-10
    assert lane["clipped_start"] is True
    assert lane["clipped_end"] is False


def test_a_phase_starting_exactly_on_the_window_start_is_not_clipped():
    """The distinction the strip's edge markers exist to draw."""
    lane = one_lane(slice_phase(start="2026-08-03", weeks=1))
    assert lane["clipped_start"] is False
    assert lane["clipped_end"] is False


def test_a_phase_running_past_both_edges_is_clipped_at_both():
    lane = one_lane(slice_phase(start="2026-07-20", weeks=6))    # ends 2026-08-31
    assert lane["clipped_start"] is True
    assert lane["clipped_end"] is True


def test_a_phase_wholly_inside_the_strip_is_clipped_at_neither_edge():
    lane = one_lane(slice_phase(start="2026-08-04", weeks=1))
    assert lane["clipped_start"] is False
    assert lane["clipped_end"] is False


def test_crossing_into_the_lead_out_is_not_clipping():
    """The lead-out is drawn, so a bar that reaches into it is not cut off."""
    lane = one_lane(slice_phase(start="2026-08-10", weeks=1.5))  # ends 2026-08-20
    assert lane["clipped_end"] is False


def test_a_lane_lists_the_deliverables_its_phase_names():
    deliverables = [{"id": 41, "phase_id": 1, "name": "Retry + backoff", "done": 0}]
    lane = one_lane(slice_phase(), deliverables)
    assert lane["deliverables"] == [
        {"id": 41, "name": "Retry + backoff", "done": 0}
    ]


def test_a_phase_naming_nothing_still_gets_a_lane():
    """Presence is a planning fact, and its absence is not a reason to hide
    work that is happening this fortnight."""
    lane = one_lane(slice_phase())
    assert lane["deliverables"] == []


# --- what the slice leaves out ----------------------------------------------


def test_an_idea_never_reaches_the_slice():
    idea = {**COMMITTED_PROJECT, "stage": "idea"}
    phase = slice_phase()
    assert fortnight_slice([idea], {1: [phase]}, {}, WINDOW) == []


def test_an_unscheduled_phase_never_reaches_the_slice():
    phase = slice_phase(start="")
    assert fortnight_slice([COMMITTED_PROJECT], {1: [phase]}, {}, WINDOW) == []


def test_an_overdue_phase_shows_beside_the_projects_other_work_here():
    late = slice_phase(1, "Discovery", start="2026-07-06", weeks=2)
    current = slice_phase(2, "Build", start="2026-08-04", weeks=1)
    lanes = fortnight_slice(
        [COMMITTED_PROJECT], {1: [late, current]}, {}, WINDOW
    )
    assert [(lane["phase_id"], lane["band"]) for lane in lanes] == [
        (1, "overdue"), (2, "window"),
    ]


def test_an_overdue_phase_alone_in_its_project_is_left_out():
    """Otherwise a phase that ended two years ago shows in every fortnight
    forever. V6 answers 'what is late' globally, and answers it better."""
    late = slice_phase(1, "Discovery", start="2026-07-06", weeks=2)
    assert fortnight_slice([COMMITTED_PROJECT], {1: [late]}, {}, WINDOW) == []


def test_a_project_with_nothing_in_the_window_contributes_no_lanes():
    phase = slice_phase(start="2026-09-07", weeks=1)
    assert fortnight_slice([COMMITTED_PROJECT], {1: [phase]}, {}, WINDOW) == []


# --- lane order -------------------------------------------------------------


def test_lanes_sort_by_band_then_by_the_order_they_were_given_in():
    first = [
        slice_phase(1, "Late", start="2026-07-06", weeks=2),
        slice_phase(2, "Now", start="2026-08-04", weeks=1),
        slice_phase(3, "Next", start="2026-08-17", weeks=1),
    ]
    second = [
        slice_phase(4, "Late", start="2026-07-06", weeks=2, project_id=2),
        slice_phase(5, "Now", start="2026-08-10", weeks=1, project_id=2),
    ]
    lanes = fortnight_slice(
        [COMMITTED_PROJECT, SECOND_PROJECT], {1: first, 2: second}, {}, WINDOW
    )
    assert [lane["phase_id"] for lane in lanes] == [1, 4, 2, 5, 3]
    assert [lane["band"] for lane in lanes] == [
        "overdue", "overdue", "window", "window", "lead_out",
    ]


def test_project_order_is_the_callers_and_is_not_re_derived():
    """`db.list_projects` already imposes the order the portfolio swimlanes and
    the map slots share. The fortnight does not get a fourth opinion."""
    phases = {1: [slice_phase(1)], 2: [slice_phase(2, project_id=2)]}
    lanes = fortnight_slice(
        [SECOND_PROJECT, COMMITTED_PROJECT], phases, {}, WINDOW
    )
    assert [lane["project_id"] for lane in lanes] == [2, 1]


# --- checkpoints in the slice -------------------------------------------------


def checkpoint(milestone_id, target_date, name=None, achieved=False):
    return {"id": milestone_id, "name": name or f"M{milestone_id}",
            "target_date": target_date, "achieved": achieved}


def scoped(milestones_by_project, projects=None):
    return fortnight_milestones(
        projects or [COMMITTED_PROJECT], milestones_by_project, WINDOW)


def test_a_checkpoint_dated_in_the_fortnight_is_in_the_window_band():
    assert milestone_band(checkpoint(1, "2026-08-03"), WINDOW) == "window"
    assert milestone_band(checkpoint(1, "2026-08-16"), WINDOW) == "window"


def test_a_checkpoint_dated_in_the_lead_out_is_marked_as_such():
    assert milestone_band(checkpoint(1, "2026-08-17"), WINDOW) == "lead_out"
    assert milestone_band(checkpoint(1, "2026-08-23"), WINDOW) == "lead_out"


def test_a_checkpoint_outside_the_strip_or_with_no_date_is_in_no_band():
    assert milestone_band(checkpoint(1, "2026-08-02"), WINDOW) is None
    assert milestone_band(checkpoint(1, "2026-08-24"), WINDOW) is None
    assert milestone_band(checkpoint(1, ""), WINDOW) is None
    assert milestone_band(checkpoint(1, None), WINDOW) is None


def test_a_reached_checkpoint_still_appears_and_says_so():
    """Shown, never derived from: the tick is the roadmap's own answer to "is
    this done", and the panel draws it exactly as the deliverable list does."""
    scope = scoped({1: [checkpoint(1, "2026-08-05", achieved=True)]})
    assert [one["achieved"] for one in scope] == [True]


def test_checkpoints_sort_by_band_then_date():
    scope = scoped({1: [
        checkpoint(1, "2026-08-20"),
        checkpoint(2, "2026-08-12"),
        checkpoint(3, "2026-08-04"),
    ]})
    assert [one["id"] for one in scope] == [3, 2, 1]
    assert [one["band"] for one in scope] == ["window", "window", "lead_out"]


def test_a_checkpoint_needs_no_phase_in_the_window():
    """The one place this parts company with the lanes. A checkpoint carries its
    own date, so it is in scope on that date whatever its project's phases do --
    and `fortnight_slice` would have dropped this project entirely."""
    scope = scoped({1: [checkpoint(1, "2026-08-05")]})
    assert [one["id"] for one in scope] == [1]
    assert fortnight_slice([COMMITTED_PROJECT], {}, {}, WINDOW) == []


def test_an_ideas_checkpoints_are_skipped():
    """The same skip the lanes make, and for the same reason: nobody has
    committed to an idea."""
    idea = {**PROJECT, "stage": "idea"}
    assert scoped({1: [checkpoint(1, "2026-08-05")]}, [idea]) == []


def test_a_checkpoint_carries_its_project_and_nothing_about_a_person():
    scope = scoped({1: [checkpoint(1, "2026-08-05", name="Beta")]})
    assert scope[0] == {
        "id": 1,
        "name": "Beta",
        "target_date": "2026-08-05",
        "achieved": False,
        "project_id": 1,
        "project_name": COMMITTED_PROJECT["name"],
        "band": "window",
    }


def test_checkpoint_ties_keep_the_callers_project_order():
    milestones = {1: [checkpoint(1, "2026-08-05")],
                  2: [checkpoint(2, "2026-08-05")]}
    scope = fortnight_milestones(
        [SECOND_PROJECT, COMMITTED_PROJECT], milestones, WINDOW)
    assert [one["project_id"] for one in scope] == [2, 1]


# --- track paths ------------------------------------------------------------


def tracked(project_id, track, name=None):
    return {"id": project_id, "name": name or f"P{project_id}", "track": track}


TRACKED = [
    tracked(1, "Source Expansion"),
    tracked(2, "Source Expansion / Platform Engineering"),
    tracked(3, "Source Expansion / Platform Engineering / CI"),
    tracked(4, "Source Expansion / MCP"),
    tracked(5, "Reporting / Platform Engineering"),
    tracked(6, ""),
]


def test_track_path_drops_empty_segments_and_normalises_spacing():
    assert track_path("Source Expansion /  New Metrics ") == [
        "Source Expansion", "New Metrics",
    ]
    assert track_path("/ Metrics") == ["Metrics"]
    assert track_path("") == []
    assert track_path(None) == []
    assert track_value(["A", "B"]) == "A / B"


def test_insert_takes_the_level_and_its_subtree_inside_the_new_one():
    moves = retrack(TRACKED, ["Source Expansion", "Platform Engineering"], "Product")
    assert {move["id"]: move["to"] for move in moves} == {
        2: "Source Expansion / Product / Platform Engineering",
        3: "Source Expansion / Product / Platform Engineering / CI",
    }


def test_insert_above_a_root_re_parents_the_whole_track():
    moves = retrack(TRACKED, ["Source Expansion"], "Product")
    assert [move["id"] for move in moves] == [1, 2, 3, 4]
    assert moves[0]["to"] == "Product / Source Expansion"


def test_a_level_of_the_same_name_under_another_parent_is_left_alone():
    """The map is a tree: one project carries one path, so two levels spelt
    alike under different parents are two rings and only one of them moves."""
    moves = retrack(TRACKED, ["Source Expansion", "Platform Engineering"], "Product")
    assert 5 not in [move["id"] for move in moves]


def test_matching_is_spelling_exact_because_the_map_groups_on_the_string():
    assert retrack(TRACKED, ["source expansion"], "Product") == []


def test_remove_raises_whatever_was_under_the_level():
    moves = retrack(TRACKED, ["Source Expansion", "Platform Engineering"])
    assert {move["id"]: move["to"] for move in moves} == {
        2: "Source Expansion",
        3: "Source Expansion / CI",
    }


def test_removing_the_only_level_leaves_a_project_untracked():
    """An honest result rather than a refusal -- the count is what the page has
    to show before anyone agrees to it."""
    moves = retrack(TRACKED, ["Source Expansion"])
    assert {move["id"]: move["to"] for move in moves} == {
        1: "", 2: "Platform Engineering", 3: "Platform Engineering / CI", 4: "MCP",
    }


def test_retrack_reports_nothing_when_no_project_names_the_level():
    assert retrack(TRACKED, ["Nowhere"], "Product") == []
    assert retrack(TRACKED, [], "Product") == []


def test_a_move_carries_the_row_it_names_and_lands_on_one_spelling():
    """Odd spacing in a stored value is rewritten to the one spelling the map
    groups on, which is the same normalising the picker does on entry."""
    assert retrack([tracked(1, "A /  B")], ["A", "B"], "Mid") == [
        {"id": 1, "name": "P1", "from": "A /  B", "to": "A / Mid / B"},
    ]


# --- quarters: the roadmap mode's bucketing ---------------------------------


def test_quarter_of_reads_the_month_the_date_falls_in():
    assert quarter_of("2026-01-01") == "2026-Q1"
    assert quarter_of("2026-03-31") == "2026-Q1"
    assert quarter_of("2026-08-27") == "2026-Q3"
    assert quarter_of(date(2026, 12, 31)) == "2026-Q4"


def test_an_unscheduled_date_belongs_to_no_quarter():
    """The whole reason the roadmap has an undated column: not a guess, and not
    a default quarter either."""
    assert quarter_of("") is None
    assert quarter_of(None) is None


def test_shift_quarter_crosses_the_year_in_both_directions():
    assert shift_quarter("2026-Q3", 1) == "2026-Q4"
    assert shift_quarter("2026-Q4", 1) == "2027-Q1"
    assert shift_quarter("2026-Q1", -1) == "2025-Q4"
    assert shift_quarter("2026-Q3", 6) == "2028-Q1"


def test_quarter_bounds_cover_the_whole_quarter():
    assert quarter_bounds("2026-Q3") == (date(2026, 7, 1), date(2026, 9, 30))
    assert quarter_bounds("2026-Q4") == (date(2026, 10, 1), date(2026, 12, 31))
    assert quarter_bounds("2026-Q1") == (date(2026, 1, 1), date(2026, 3, 31))


def test_a_period_is_either_well_formed_or_it_is_not_data():
    assert is_quarter_period("2026-Q3")
    assert not is_quarter_period("2026-Q5")
    assert not is_quarter_period("2026-Q0")
    assert not is_quarter_period("2026-3")
    assert not is_quarter_period("")


def test_a_span_names_every_quarter_it_touches():
    assert quarters_spanned("2026-09-17", "2026-10-15") == ["2026-Q3", "2026-Q4"]
    assert quarters_spanned("2026-08-12", "2026-08-24") == ["2026-Q3"]
    assert quarters_spanned("2026-11-01", "2027-04-01") == [
        "2026-Q4", "2027-Q1", "2027-Q2",
    ]


def test_a_half_dated_span_touches_nothing():
    """Guessing the missing end would be inventing a date, which rule 1 forbids
    even for a read."""
    assert quarters_spanned("2026-09-17", "") == []
    assert quarters_spanned("", "2026-09-17") == []


def test_the_roadmap_always_draws_past_the_work_it_has():
    """A quarter nothing lands in is the most useful thing this view says, so
    empty future columns are drawn rather than trimmed away."""
    columns, beyond = roadmap_quarters(
        [("2026-07-01", "2026-09-09")], date(2026, 8, 27))
    assert columns == ["2026-Q3", "2026-Q4", "2027-Q1"]
    assert beyond == 0


def test_the_roadmap_reaches_back_to_work_that_started_before_today():
    columns, _ = roadmap_quarters(
        [("2026-02-01", "2026-03-01")], date(2026, 8, 27), ahead=1)
    assert columns == ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"]


def test_an_empty_dataset_still_has_columns():
    columns, beyond = roadmap_quarters([], date(2026, 8, 27))
    assert columns == ["2026-Q3", "2026-Q4", "2027-Q1"]
    assert beyond == 0


def test_undated_work_adds_no_column():
    columns, _ = roadmap_quarters([("", "")], date(2026, 8, 27))
    assert columns == ["2026-Q3", "2026-Q4", "2027-Q1"]


def test_a_date_typed_years_out_is_capped_and_counted():
    """Named rather than dropped: a grid that silently stops reads as 'that is
    all there is'."""
    columns, beyond = roadmap_quarters(
        [("2026-07-01", "2031-01-01")], date(2026, 8, 27), limit=4)
    assert columns == ["2026-Q3", "2026-Q4", "2027-Q1", "2027-Q2"]
    assert beyond == 15


# --- reading a sprint row's status -------------------------------------------


def test_the_template_workflow_reads_as_done_or_open():
    """The five steps `templates/sprint.md` suggests, plus Blocked."""
    assert task_state("Not Started") == "open"
    assert task_state("Development") == "open"
    assert task_state("PR Review") == "open"
    assert task_state("Testing") == "open"
    assert task_state("Done") == "done"
    assert task_state("Blocked") == "blocked"


def test_status_is_read_case_and_space_insensitively():
    """It is a cell somebody typed, not a value the app wrote."""
    assert task_state("  DONE  ") == "done"
    assert task_state("done") == "done"
    assert task_state("On   Hold") == "blocked"


def test_an_unrecognised_status_is_open():
    """The honest default: nothing in the file said the work was finished."""
    assert task_state("") == "open"
    assert task_state(None) == "open"
    assert task_state("Somebody's own word") == "open"


def test_a_note_is_not_matched_as_a_state():
    """Whole cell only -- otherwise a remark closes a row that is not closed."""
    assert task_state("Blocked on the Done-ness question") == "open"
    assert task_state("nearly done") == "open"


def test_blocked_work_keeps_ringing():
    """Blocked is exactly what wants a reminder; only done stops the bell."""
    assert task_rings("open") is True
    assert task_rings("blocked") is True
    assert task_rings("done") is False


def test_the_tally_counts_what_rings_separately_from_what_is_left():
    rows = [{"state": "open"}, {"state": "blocked"}, {"state": "done"},
            {"state": "done"}]
    assert task_tally(rows) == {"open": 1, "blocked": 1, "done": 2,
                                "ringing": 2, "total": 4}


def test_a_row_with_no_state_counts_as_open():
    """Rows arrive from a scan of markdown; a missing key is not a fourth state."""
    assert task_tally([{}])["open"] == 1


def test_an_empty_tally_rings_nothing():
    assert task_tally([])["ringing"] == 0


def test_nothing_is_left_open_until_every_checkpoint_is_reached():
    phases = [make_phase(1)]
    assert phases_left_open(phases, [], {}) == []
    assert phases_left_open(
        phases, [{"id": 1, "achieved": 1}, {"id": 2, "achieved": 0}], {}) == []


def test_open_phases_are_listed_once_every_checkpoint_is_reached():
    done = {**make_phase(1), "status": "done"}
    running = {**make_phase(2), "status": "in_progress"}
    untouched = {**make_phase(3), "status": "planned"}
    left = phases_left_open([done, running, untouched],
                            [{"id": 1, "achieved": 1}],
                            {2: [deliverable(1, 2)]})
    assert [row["id"] for row in left] == [2, 3]
    # Phase 3 names nothing, so closing it would raise V7.
    assert [row["unnamed"] for row in left] == [False, True]


# --- commitments: reasons, baselines, actual dates (amendment 15) ------------

from app.validation import (  # noqa: E402 -- grouped with the tests that use them
    actual_on_close,
    baseline_fill,
    crosses_commitment,
    date_variance,
    phase_due,
    reason_needed_for,
    uncommit_needs_reason,
)

DATED_PHASE = {"start_date": "2026-01-05", "duration_weeks": 2}


def test_an_idea_moves_its_dates_without_a_reason():
    assert reason_needed_for("phase", "idea", DATED_PHASE,
                             {"start_date": "2026-02-02"}) == []


def test_a_committed_date_change_needs_a_reason():
    for stage in ("planned", "active", "done"):
        assert reason_needed_for("phase", stage, DATED_PHASE,
                                 {"start_date": "2026-02-02"}) == ["start_date"]
    assert reason_needed_for("phase", "planned", DATED_PHASE,
                             {"duration_weeks": 3}) == ["duration_weeks"]
    # Clearing a promised date is a change too.
    assert reason_needed_for("milestone", "planned", {"target_date": "2026-03-02"},
                             {"target_date": ""}) == ["target_date"]


def test_a_first_date_or_an_unchanged_one_needs_no_reason():
    undated = {"start_date": "", "duration_weeks": 2}
    assert reason_needed_for("phase", "planned", undated,
                             {"start_date": "2026-02-02"}) == []
    # Weeks on an undated phase move no date anybody could see.
    assert reason_needed_for("phase", "planned", undated, {"duration_weeks": 5}) == []
    # 2 and 2.0 are the same value in two shapes.
    assert reason_needed_for("phase", "planned", DATED_PHASE,
                             {"duration_weeks": 2.0, "name": "x"}) == []


def test_uncommitting_needs_a_reason_and_both_crossings_are_seen():
    assert uncommit_needs_reason("planned", "idea")
    assert not uncommit_needs_reason("idea", "planned")
    assert crosses_commitment("idea", "planned")
    assert crosses_commitment("active", "idea")
    assert not crosses_commitment("planned", "active")


def test_the_baseline_is_the_promise_before_the_first_change():
    after = {**DATED_PHASE, "start_date": "2026-02-02"}
    assert baseline_fill("phase", "planned", DATED_PHASE, after) == {
        "baseline_start": "2026-01-05", "baseline_end": "2026-01-16"}


def test_an_undated_row_is_promised_the_date_it_is_given():
    before = {"target_date": ""}
    assert baseline_fill("milestone", "planned", before, {"target_date": "2026-03-02"}) \
        == {"baseline_target": "2026-03-02"}


def test_a_baseline_is_never_overwritten_and_an_idea_promises_nothing():
    promised = {**DATED_PHASE, "baseline_end": "2026-01-16"}
    assert baseline_fill("phase", "planned", promised, {**promised, "duration_weeks": 4}) == {}
    assert baseline_fill("phase", "idea", DATED_PHASE, DATED_PHASE) == {}


def test_a_phase_is_due_on_its_last_working_day():
    # Two weeks from Monday 5 Jan end on Monday 19 Jan, exclusive: due Friday 16.
    assert phase_due(DATED_PHASE) == date(2026, 1, 16)
    assert phase_due({"start_date": "", "duration_weeks": 2}) is None


def test_closing_writes_today_and_reopening_clears_it():
    today = date(2026, 3, 4)
    assert actual_on_close(False, True, "", today) == "2026-03-04"
    # A corrected date is kept through a re-save of the tick.
    assert actual_on_close(False, True, "2026-03-01", today) == "2026-03-01"
    assert actual_on_close(True, False, "2026-03-01", today) == ""
    assert actual_on_close(True, True, "2026-03-01", today) is None


def test_variance_reads_slip_and_lateness_against_the_promise():
    assert date_variance("2026-01-16", "2026-01-23", "2026-01-20") == {"slip": 7, "late": 4}
    assert date_variance("2026-01-16", "2026-01-16", "2026-01-14") == {"slip": 0, "late": -2}
    assert date_variance("", "2026-01-16", "2026-01-14") == {"slip": None, "late": None}
    assert date_variance("2026-01-16", "2026-01-16", "") == {"slip": 0, "late": None}


# --- the year review (PROMPT.md amendment 16) ----------------------------------

from app.validation import (  # noqa: E402 -- grouped with the tests that use them
    REVIEW_INTERRUPT,
    REVIEW_PLATFORM,
    REVIEW_PRODUCT,
    delivery_tally,
    days_moved,
    owned_by,
    parse_hours,
    parse_points,
    pic_split,
    planning_accuracy,
    promised_items,
    project_delivery,
    project_in_year,
    promise_check,
    quarter_goal_tally,
    review_section,
    review_work,
    sprint_year,
)


def test_finished_counts_as_done():
    assert task_state("Finished") == "done"
    assert task_state(" finished ") == "done"


def test_no_percentages_is_an_equal_split():
    split = pic_split("@QingHao @Bernard", ["QingHao", "Bernard"])
    assert split == {"shares": {"QingHao": 0.5, "Bernard": 0.5}, "problem": ""}


def test_a_written_split_is_read_after_each_name():
    split = pic_split("@QingHao 60% @Bernard 40%", ["QingHao", "Bernard"])
    assert split["problem"] == ""
    assert split["shares"] == {"QingHao": 0.6, "Bernard": 0.4}


def test_a_split_that_does_not_add_up_to_100_is_a_problem_not_a_guess():
    split = pic_split("@QingHao 70% @Bernard 70%", ["QingHao", "Bernard"])
    assert split["shares"] == {}
    assert "140%" in split["problem"]
    assert "100%" in split["problem"]


def test_one_name_with_less_than_everything_is_a_problem():
    assert pic_split("@QingHao 50%", ["QingHao"])["problem"]
    assert pic_split("@QingHao 100%", ["QingHao"])["shares"] == {"QingHao": 1.0}


def test_a_share_on_only_some_names_is_a_problem():
    split = pic_split("@QingHao 60% @Bernard", ["QingHao", "Bernard"])
    assert "@Bernard" in split["problem"]


def test_a_share_written_before_any_name_is_a_problem():
    assert pic_split("60% @QingHao 40% @Bernard", ["QingHao", "Bernard"])["problem"]


def test_rounding_to_a_third_still_adds_up():
    split = pic_split("@A 33.33% @B 33.33% @C 33.34%", ["A", "B", "C"])
    assert split["problem"] == ""


def test_a_shorter_handle_is_not_found_inside_a_longer_one():
    split = pic_split("@Bernard 30% @Bern 70%", ["Bern", "Bernard"])
    assert split["shares"] == {"Bernard": 0.3, "Bern": 0.7}


def test_section_kind_is_read_off_the_heading():
    assert review_section("3. Product Work") == REVIEW_PRODUCT
    assert review_section("4. Enablement / Platform Work") == REVIEW_PLATFORM
    assert review_section("5. Unplanned / Interrupt Work") == REVIEW_INTERRUPT
    assert review_section("") == REVIEW_PRODUCT


@pytest.mark.parametrize("text, hours", [
    ("2h", 2.0), ("1.5 hours", 1.5), ("90 min", 1.5), ("1h 30m", 1.5), ("3", 3.0),
    ("", None), ("1d", None), ("a while", None),
])
def test_actual_time_reads_hours_and_minutes_but_never_invents_a_day(text, hours):
    assert parse_hours(text) == hours


def test_points_read_the_first_number():
    assert parse_points("5") == 5.0
    assert parse_points("3.5 SP") == 3.5
    assert parse_points("") is None


def test_a_sprint_belongs_to_the_year_it_ends_in():
    assert sprint_year({"start": "2025-12-22", "end": "2026-01-05"}) == 2026
    assert sprint_year(None) is None


def review_row(**fields):
    row = {"kind": REVIEW_PRODUCT, "task": "Task", "pic": "@A", "pic_handles": ["A"],
           "reviewers": [], "points": "4", "status": "Done", "time": "",
           "project_id": None, "block": 1, "row": 0}
    row.update(fields)
    return row


def sprint(number, end, *rows):
    return {"number": number, "name": f"{number:02d}.md",
            "window": {"start": "2026-01-01", "end": end}, "rows": list(rows)}


def test_sp_counts_only_on_done_rows_and_goes_to_the_pic_at_its_share():
    figures = review_work([sprint(1, "2026-01-15",
                                  review_row(pic="@A 75% @B 25%", pic_handles=["A", "B"]),
                                  review_row(status="Development"))], 2026)
    assert figures["people"]["A"]["product"] == {"sp": 3.0, "items": 1}
    assert figures["people"]["B"]["product"] == {"sp": 1.0, "items": 1}
    assert figures["team"]["product"] == {"sp": 4.0, "items": 1}


def test_a_reviewer_gets_review_credit_never_sp():
    figures = review_work([sprint(1, "2026-01-15", review_row(reviewers=["R"]))], 2026,
                          review_credit=2)
    assert figures["people"]["R"]["reviews"] == {"count": 1, "credit": 2.0}
    assert figures["people"]["R"]["product"]["sp"] == 0


def test_a_row_with_a_bad_split_counts_for_nobody_and_is_listed():
    figures = review_work([sprint(1, "2026-01-15",
                                  review_row(pic="@A 70% @B 70%", pic_handles=["A", "B"]))],
                          2026)
    assert figures["team"]["product"]["sp"] == 0
    assert figures["people"] == {}
    assert figures["problems"][0]["handles"] == ["A", "B"]


def test_a_done_row_naming_nobody_known_is_listed_too():
    figures = review_work([sprint(1, "2026-01-15",
                                  review_row(pic="Bob", pic_handles=[]))], 2026)
    assert "Bob" in figures["problems"][0]["problem"]


def test_interrupts_count_without_a_status_and_keep_unreadable_time_as_an_item():
    figures = review_work([sprint(1, "2026-01-15",
                                  review_row(kind=REVIEW_INTERRUPT, status="", time="2h"),
                                  review_row(kind=REVIEW_INTERRUPT, status="", time="1d"))],
                          2026)
    box = figures["people"]["A"]["interrupts"]
    assert (box["items"], box["hours"], box["no_time"]) == (2, 2.0, 1)


def test_platform_work_is_kept_apart_from_product():
    figures = review_work([sprint(1, "2026-01-15", review_row(kind=REVIEW_PLATFORM))], 2026)
    assert figures["people"]["A"]["platform"]["sp"] == 4.0
    assert figures["people"]["A"]["product"]["sp"] == 0
    assert figures["people"]["A"]["per_sprint"] == [
        {"number": 1, "product": 0, "platform": 4.0}]


def test_other_years_and_undated_sprints_are_left_out():
    undated = {"number": 3, "name": "03.md", "window": None, "rows": [review_row()]}
    figures = review_work([sprint(1, "2025-12-20", review_row()), undated], 2026)
    assert figures["team"]["product"]["sp"] == 0
    assert figures["undated"] == [{"number": 3, "name": "03.md"}]


def test_linked_rows_are_grouped_by_project():
    figures = review_work([sprint(1, "2026-01-15", review_row(project_id=7),
                                  review_row(project_id=7), review_row())], 2026)
    assert figures["people"]["A"]["projects"] == [{"project_id": 7, "items": 2, "sp": 8.0}]
    assert figures["people"]["A"]["unlinked"] == {"items": 1, "sp": 4.0}


def test_owner_matches_handle_or_display_name_however_written():
    assert owned_by("@QingHao", "QingHao")
    assert owned_by("qinghao / Bernard", "Bernard")
    assert owned_by("Qing  Hao", "QingHao", "Qing Hao")
    assert not owned_by("QingHaoX", "QingHao")


FINISHED = {"stage": "done", "end_kind": "finished"}
LEGACY_DONE = {"stage": "done", "end_kind": ""}


def test_delivery_is_the_last_checkpoint_reached_against_the_promise():
    found = project_delivery(FINISHED, [
        {"achieved": 1, "achieved_on": "2026-03-10", "target_date": "2026-03-01",
         "baseline_target": "2026-03-05"},
        {"achieved": 1, "achieved_on": "2026-03-14", "target_date": "2026-03-10",
         "baseline_target": "2026-03-05"},
    ])
    assert found == {"delivered": True, "on": "2026-03-14", "late": 9, "against": "promise"}


def test_without_a_promise_delivery_is_compared_with_the_plan_and_says_so():
    found = project_delivery(FINISHED, [{"achieved": 1, "achieved_on": "2026-03-10",
                                         "target_date": "2026-03-12",
                                         "baseline_target": ""}])
    assert (found["late"], found["against"]) == (-2, "plan")


def test_a_project_reached_before_days_were_recorded_has_no_day_rather_than_a_guess():
    found = project_delivery(LEGACY_DONE,
                             [{"achieved": 1, "achieved_on": "", "target_date": "2026-03-12"}])
    assert found["delivered"] is True and found["on"] == ""


def test_a_legacy_done_with_no_checkpoints_is_never_delivered():
    # A plain "Done" from before amendment 18 counts only on the reading the
    # review used then -- every checkpoint reached -- so a legacy manual close
    # is not promoted to a delivery.
    assert project_delivery(LEGACY_DONE, [])["delivered"] is False


REACHED_ONE = [{"achieved": 1, "achieved_on": "2026-03-10", "target_date": "2026-03-12"}]


def test_a_ready_project_is_not_delivered_until_somebody_finishes_it():
    ready = {"stage": "active", "end_kind": ""}
    assert project_delivery(ready, REACHED_ONE)["delivered"] is False
    assert project_delivery(FINISHED, REACHED_ONE)["delivered"] is True


def test_a_project_closed_without_finishing_is_never_delivered():
    closed = {"stage": "done", "end_kind": "closed"}
    assert project_delivery(closed, REACHED_ONE)["delivered"] is False


def test_which_projects_belong_to_a_year():
    base = {"stage": "active", "delivered_on": "", "start": "", "end": ""}
    assert project_in_year({**base, "delivered_on": "2026-02-01"}, 2026, "2027-01-01")
    assert not project_in_year({**base, "delivered_on": "2025-12-01",
                                "start": "2025-06-01", "end": "2026-02-01"}, 2026, "2026-06-01")
    assert project_in_year({**base, "start": "2025-11-01", "end": "2026-02-01"}, 2026, "2026-06-01")
    assert project_in_year(base, 2026, "2026-06-01")
    assert not project_in_year(base, 2025, "2026-06-01")
    assert not project_in_year({**base, "stage": "idea"}, 2026, "2026-06-01")


def test_promise_check_and_tally():
    assert promise_check("", "", "2026-01-01") == {"late": None, "against": ""}
    tally = delivery_tally([{"late": 3}, {"late": 0}, {"late": -2}, {"late": None}])
    assert tally == {"count": 4, "on_time": 2, "late": 1, "unknown": 1, "avg_late_days": 3}


def test_quarter_goals_of_the_year_only():
    goals = [{"period": "2026-Q1", "goal": "Ship", "achieved": 1},
             {"period": "2026-Q2", "goal": "Grow", "achieved": 0},
             {"period": "2026-Q3", "goal": "", "achieved": 0},
             {"period": "2025-Q4", "goal": "Old", "achieved": 1}]
    assert quarter_goal_tally(goals, 2026) == {"set": 2, "achieved": 1, "missed": ["2026-Q2"]}


def _move(id, entity_id, at, cause, old="2026-01-10", new="2026-01-20", **over):
    return {"id": id, "entity": "milestone", "entity_id": entity_id, "field": "target_date",
            "old_value": old, "new_value": new, "reason": "Because", "cause": cause,
            "author": "QingHao", "at": at, **over}


def test_planning_accuracy_counts_what_was_due_in_each_quarter():
    def item(id, due, on=""):
        return {"entity": "milestone", "id": id, "project_id": 1, "due": due, "on": on}

    items = [item(1, "2026-01-10", "2026-01-10"),   # on the day
             item(2, "2026-02-10", "2026-02-13"),   # 3 late
             item(3, "2026-03-10", "2026-04-09"),   # 30 late, still the quarter it was due in
             item(4, "2026-04-20"),                 # open, 10 days past
             item(5, "2026-04-30"),                 # due today: not judged yet
             item(6, "2026-12-01", "2026-04-01"),   # landed early: judged already
             item(7, "2025-12-01", "2026-01-05")]   # last year's
    moves = [_move(1, 2, "2026-01-05", "Scope grew"),
             _move(2, 2, "2026-01-06", "Scope grew", "2026-01-20", "2026-02-01"),  # one item, once
             _move(3, 3, "2026-01-05", "People away", "2026-03-10", "2026-03-01")]  # brought forward
    found = planning_accuracy(items, moves, 2026, "2026-04-30")
    first, second, third, fourth = found["quarters"]
    assert first == {"quarter": "2026-Q1", "due": 3, "kept": 1, "late": 2, "open": 0,
                     "median_late_days": 16.5, "followed": 0, "no_cause": 1,
                     "causes": [{"cause": "Scope grew", "count": 1}]}
    assert (second["due"], second["late"], second["open"], second["median_late_days"]) == (1, 1, 1, 10)
    assert third["due"] == 0
    assert (fourth["due"], fourth["kept"]) == (1, 1)
    assert (found["due"], found["kept"], found["late"]) == (5, 2, 3)
    # Amendment 17: causes are never counted per person, and nothing here names one.
    assert "QingHao" not in str(found)


def test_planning_accuracy_names_followers_and_leaves_out_undone_moves_and_what_a_reset_forgave():
    items = [{"entity": "milestone", "id": 1, "project_id": 9, "due": "2026-01-10",
              "on": "2026-01-12"}]

    def causes(*moves):
        box = planning_accuracy(items, list(moves), 2026, "2026-06-01")["quarters"][0]
        return [one["cause"] for one in box["causes"]], box["followed"], box["no_cause"]

    followed = _move(1, 1, "2026-01-05", "Other", reason=FOLLOWED_MARK + "Because")
    assert causes(_move(1, 1, "2026-01-05", "Other")) == (["Other"], 0, 0)
    # It has a cause on record, on the item it followed: said, and not counted twice.
    assert causes(followed) == ([], 1, 0)
    # Moved with another item and later for its own reason: its own is what is read.
    assert causes(followed, _move(2, 1, "2026-01-06", "Scope grew", "2026-01-20", "2026-02-01")) == (
        ["Scope grew"], 0, 0)
    assert causes(_move(1, 1, "2026-01-05", "Other"),
                  _move(2, 1, "2026-01-05", "", "2026-01-20", "2026-01-10")) == ([], 0, 1)
    reset = {"id": 2, "entity": "project", "entity_id": 9, "field": "baseline",
             "old_value": "", "new_value": "reset", "reason": "Replan", "cause": "Other",
             "at": "2026-01-06"}
    assert causes(_move(1, 1, "2026-01-05", "Other"), reset) == ([], 0, 1)


def test_promised_items_read_the_promise_and_skip_an_unrecorded_day():
    phases = [{"id": 1, "project_id": 1, "status": "done", "delivered_on": "2026-01-15",
               "baseline_end": "2026-01-16", "start_date": "2026-01-12", "duration_weeks": 2},
              {"id": 2, "project_id": 1, "status": "done", "delivered_on": "",
               "baseline_end": "2026-01-16", "start_date": "2026-01-05", "duration_weeks": 2},
              {"id": 3, "project_id": 1, "status": "planned", "start_date": "2026-01-05",
               "duration_weeks": 2},
              {"id": 4, "project_id": 1, "status": "planned", "start_date": "",
               "duration_weeks": 2}]
    milestones = [{"id": 5, "project_id": 1, "achieved": 1, "achieved_on": "",
                   "target_date": "2026-01-05"},
                  {"id": 6, "project_id": 1, "achieved": 0, "achieved_on": "",
                   "baseline_target": "2026-01-05", "target_date": "2026-02-05"}]
    assert [(one["id"], one["due"], one["on"]) for one in promised_items(phases, milestones)] == [
        (1, "2026-01-16", "2026-01-15"), (3, "2026-01-16", ""), (6, "2026-01-05", "")]


def test_days_moved_by_a_logged_change():
    assert days_moved("target_date", "2026-01-01", "2026-01-08") == 7
    assert days_moved("duration_weeks", "4", "6") == 14
    # The column is REAL, so the log holds "3.0" -- the shape it really arrives in.
    assert days_moved("duration_weeks", "2.0", "3.0") == 7
    assert days_moved("duration_weeks", "2.0", "2.5") == 4
    assert days_moved("baseline", "", "reset") is None


# --- follow-ups from the review of #8, 2026-12-11 ------------------------------

from app.validation import (  # noqa: E402 -- grouped with the tests that use them
    FOLLOWED_MARK,
    is_followed_reason,
    strip_followed_mark,
)

TODAY_DAY = date(2026, 12, 11)


def test_an_actual_date_other_than_today_needs_a_reason_on_a_committed_project():
    closed = {"status": "done", "delivered_on": "2026-12-11"}
    # The tick's own value -- today -- is not a claim anybody has to explain.
    assert reason_needed_for("phase", "active", {"delivered_on": ""},
                             {"delivered_on": "2026-12-11"}, TODAY_DAY) == []
    # Back-dating at the tick, correcting it after, and clearing it all are.
    assert reason_needed_for("phase", "active", {"delivered_on": ""},
                             {"delivered_on": "2026-12-01"}, TODAY_DAY) == ["delivered_on"]
    assert reason_needed_for("phase", "active", closed,
                             {"delivered_on": "2026-12-01"}, TODAY_DAY) == ["delivered_on"]
    assert reason_needed_for("milestone", "planned", {"achieved_on": "2026-12-01"},
                             {"achieved_on": ""}, TODAY_DAY) == ["achieved_on"]
    # An idea promised nothing, and an unchanged value moved nothing.
    assert reason_needed_for("phase", "idea", closed,
                             {"delivered_on": "2026-12-01"}, TODAY_DAY) == []
    assert reason_needed_for("phase", "active", closed,
                             {"delivered_on": "2026-12-11"}, TODAY_DAY) == []


def test_the_follow_mark_is_the_servers_alone():
    assert is_followed_reason(f"{FOLLOWED_MARK}Moved with \u201cBuild\u201d")
    assert not is_followed_reason("Moved with \u201cBuild\u201d")
    # Typed by a person, it comes off.
    assert strip_followed_mark(f"  {FOLLOWED_MARK}{FOLLOWED_MARK}Vendor late ") == "Vendor late"


# --- the year review reads headers and headings as written (review of #8) ------

from app.validation import (  # noqa: E402 -- grouped with the tests that use them
    column_name,
    heading_chain,
    review_kind,
    reversed_changes,
)


def test_headers_read_through_emphasis_and_plurals():
    assert column_name("**PIC**") == "pic"
    assert column_name("PIC(s)") == "pic"
    assert column_name(" Reviewer(s) ") == "reviewer"
    assert column_name("`Status`") == "status"
    assert column_name("Actual   Time") == "actual time"


def test_a_sub_heading_inherits_the_kind_of_the_section_it_sits_in():
    assert review_kind(["4. Enablement / Platform Work", "Carry-over"]) == REVIEW_PLATFORM
    assert review_kind(["5. Unplanned / Interrupt Work", "Week 2"]) == REVIEW_INTERRUPT
    # A sub-heading that names a kind decides for its own tables.
    assert review_kind(["3. Product Work", "Platform chores"]) == REVIEW_PLATFORM
    assert review_kind([]) == REVIEW_PRODUCT


def test_a_heading_closes_the_ones_at_its_own_level_and_deeper():
    chain = heading_chain([], 2, "4. Platform")
    chain = heading_chain(chain, 3, "Carry-over")
    assert chain == [(2, "4. Platform"), (3, "Carry-over")]
    assert heading_chain(chain, 2, "5. Unplanned") == [(2, "5. Unplanned")]
    assert heading_chain(chain, 3, "Other") == [(2, "4. Platform"), (3, "Other")]


def version(id_, field, old, new, entity="phase", entity_id=1):
    return {"id": id_, "entity": entity, "entity_id": entity_id, "field": field,
            "old_value": old, "new_value": new}


def test_a_change_and_its_undo_cancel_out():
    rows = [version(1, "start_date", "2026-01-05", "2026-01-12"),
            version(2, "start_date", "2026-01-12", "2026-01-05")]
    assert reversed_changes(rows) == {1, 2}


def test_only_the_next_change_can_undo_one():
    rows = [version(1, "start_date", "A", "B"),
            version(2, "start_date", "B", "C"),
            version(3, "start_date", "C", "B"),   # undoes 2, not 1
            version(4, "start_date", "B", "D")]
    assert reversed_changes(rows) == {2, 3}
    # Another row, or another field, never pairs.
    assert reversed_changes([version(1, "start_date", "A", "B"),
                             version(2, "start_date", "B", "A", entity_id=2)]) == set()
    assert reversed_changes([version(1, "start_date", "A", "B"),
                             version(2, "target_date", "B", "A")]) == set()


# --- how a project ends (amendment 18) --------------------------------------

from app.validation import (  # noqa: E402 -- grouped with the tests that use them
    END_NOTE_MAX,
    end_on_write,
    end_problem,
    end_writes,
)

RUNNING = {"stage": "active", "end_kind": "", "end_note": "", "end_cause": ""}


def test_ending_a_project_without_saying_how_is_refused():
    assert end_problem(RUNNING, {"stage": "done"})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "shipped",
                                 "end_note": "x"})


def test_finishing_needs_a_line_on_what_was_delivered():
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "finished"})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "finished",
                                 "end_note": "   \n "})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "finished",
                                 "end_note": "Ledger v2 live for all teams"}) is None


def test_the_note_is_at_most_two_hundred_characters_after_trimming():
    assert END_NOTE_MAX == 200
    exact = "  " + "x" * 200 + "  "
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "finished",
                                 "end_note": exact}) is None
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "finished",
                                 "end_note": "x" * 201})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "closed",
                                 "end_cause": "Priority changed",
                                 "end_note": "x" * 201})


def test_closing_without_finishing_needs_a_cause_and_a_sentence():
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "closed",
                                 "end_note": "Dropped for Q3"})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "closed",
                                 "end_cause": "Priority changed"})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "closed",
                                 "end_cause": "  ", "end_note": "Dropped"})
    assert end_problem(RUNNING, {"stage": "done", "end_kind": "closed",
                                 "end_cause": "Priority changed",
                                 "end_note": "Dropped for Q3"}) is None


def test_a_write_that_leaves_done_alone_has_nothing_to_answer():
    legacy = {"stage": "done", "end_kind": "", "end_note": "", "end_cause": ""}
    assert end_problem(legacy, {"name": "Renamed"}) is None
    assert end_problem(legacy, {"stage": "done"}) is None
    assert end_problem(RUNNING, {"stage": "planned"}) is None
    # But changing how a done project ended is checked like ending it.
    finished = {"stage": "done", "end_kind": "finished", "end_note": "Shipped",
                "end_cause": ""}
    assert end_problem(finished, {"end_note": ""})
    assert end_problem(finished, {"end_note": "Shipped v2"}) is None


def test_the_stored_words_are_trimmed_and_a_finish_carries_no_cause():
    writes = end_writes(RUNNING, {"stage": "done", "end_kind": "finished",
                                  "end_note": "  Shipped  ", "end_cause": "Other"})
    assert writes == {"end_kind": "finished", "end_note": "Shipped", "end_cause": ""}
    writes = end_writes(RUNNING, {"stage": "done", "end_kind": "closed",
                                  "end_note": " Dropped ", "end_cause": " Priority changed "})
    assert writes == {"end_kind": "closed", "end_note": "Dropped",
                      "end_cause": "Priority changed"}


def test_leaving_done_clears_how_it_ended():
    closed = {"stage": "done", "end_kind": "closed", "end_note": "Dropped",
              "end_cause": "Priority changed"}
    assert end_writes(closed, {"stage": "active"}) == {
        "end_kind": "", "end_note": "", "end_cause": ""}
    # End fields sent to a project that is not ending describe nothing.
    assert end_writes(RUNNING, {"end_kind": "finished", "end_note": "x"}) == {
        "end_kind": "", "end_note": "", "end_cause": ""}
    assert end_writes(RUNNING, {"name": "x"}) == {}


def test_the_day_a_project_ended_is_written_by_ending_it_and_cleared_by_reopening():
    today = date(2026, 12, 20)
    assert end_on_write(RUNNING, {"stage": "done", "end_kind": "finished"}, today) == {
        "end_on": "2026-12-20"}
    done = dict(RUNNING, stage="done", end_kind="finished", end_note="x", end_on="2026-12-01")
    # Rewording an ended project keeps the day it ended.
    assert end_on_write(done, {"end_note": "y"}, today) == {}
    assert end_on_write(done, {"stage": "done"}, today) == {}
    # Reopening clears it; a write that never touches done says nothing.
    assert end_on_write(done, {"stage": "active"}, today) == {"end_on": ""}
    assert end_on_write(RUNNING, {"name": "x"}, today) == {}


# --- the Sprint page (PROMPT.md amendment 19) ----------------------------------

from app.validation import (  # noqa: E402
    deliverable_choices,
    deliverable_groups,
    due_soon,
    link_split,
    next_row,
    names_person,
    rows_into_table,
    sprint_capacity,
    sprint_day,
    sprint_goal,
    sprint_mode,
    sprint_rows,
    sprint_sections,
    subtasks,
    touched_phases,
    carry_row,
    carry_table,
)

SPRINT_WINDOW = {"start": "2027-01-04", "end": "2027-01-18"}
TASK_HEAD = ["task", "pic", "reviewer", "sp", "priority", "status"]


def task_table(rows, refs=None, block=3, head=TASK_HEAD, total=None):
    refs = refs or [[] for _ in rows]
    return {"block": block, "head": head, "rows": rows, "total": total, "refs": refs,
            "labels": [row[0] for row in rows]}


def test_sprint_mode_is_today_against_the_files_own_dates():
    assert sprint_mode(SPRINT_WINDOW, date(2027, 1, 3)) == "planning"
    assert sprint_mode(SPRINT_WINDOW, date(2027, 1, 4)) == "during"
    assert sprint_mode(SPRINT_WINDOW, date(2027, 1, 17)) == "during"
    # The handover day is the next sprint's first.
    assert sprint_mode(SPRINT_WINDOW, date(2027, 1, 18)) == "ended"


def test_sprint_day_counts_working_days_and_not_the_handover():
    assert sprint_day(SPRINT_WINDOW, date(2027, 1, 1)) == (0, 10)
    assert sprint_day(SPRINT_WINDOW, date(2027, 1, 4)) == (1, 10)
    assert sprint_day(SPRINT_WINDOW, date(2027, 1, 11)) == (6, 10)
    assert sprint_day(SPRINT_WINDOW, date(2027, 2, 1)) == (10, 10)


def test_a_row_naming_a_deliverable_is_linked_any_other_is_extra_in_any_table():
    product = task_table([["Backfill", "@sam", "", "5", "HIGH", "Development"],
                          ["Flaky test", "@sam", "", "3", "", "Done"]],
                         refs=[[41], []])
    # A second table, whatever its heading says: a link is what makes a row linked.
    platform = task_table([["CI runners", "@riley", "", "4", "", "Testing"],
                           ["Export", "@avery", "", "2", "", "Not Started"]],
                          refs=[[], [52]], block=7, head=["work", "pic", "reviewer", "sp", "commitment", "status"])
    rows = sprint_rows([product, platform])
    assert [(row["task"], row["linked"]) for row in rows] == [
        ("Backfill", True), ("Flaky test", False), ("CI runners", False), ("Export", True)]
    assert link_split(rows) == {"linked_sp": 7, "extra_sp": 7, "linked_rows": 2,
                                "extra_rows": 2, "sp": 14, "sp_done": 3}


def test_sprint_rows_skip_prompts_totals_and_tables_with_no_pic():
    table = task_table([["", "", "", "", "HIGH / MEDIUM / LOW", "Not Started"],
                        ["Real", "@sam", "", "2", "", ""],
                        ["**Total**", "", "", "2", "", ""]], total=2)
    capacity = task_table([["@sam", "6"]], head=["person", "available days"])
    rows = sprint_rows([table, capacity])
    assert [row["task"] for row in rows] == ["Real"]
    assert rows[0]["not_started"] and rows[0]["state"] == "open"


def test_a_row_with_anything_filled_in_is_a_row_named_or_not():
    # Its points are in the table's Total, so it cannot be out of sight.
    rows = sprint_rows([task_table([["", "", "", "5", "", "Not Started"], ["", "@sam", "", "", "", ""],
                                    ["", "", "", "", "", "Blocked"], ["", "", "", "", "LOW", "To Do"]])])
    assert [(row["row"], row["task"], row["sp"]) for row in rows] == [(0, "", 5), (1, "", None), (2, "", None)]


TIMED_HEAD = ["date", "work", "purpose", "pic", "actual time", "impact / remarks"]


def test_a_table_that_keeps_time_says_when_why_how_long_and_what_came_of_it():
    rows = sprint_rows([task_table([
        ["2026-12-22", "Export question", "Support", "@sam", "1h 30m", "They will ask again"],
        ["2026-12-23", "Restart", "", "@avery", "a while", ""],
        ["", "", "", "", "2h", ""],
        ["2026-12-24", "", "", "", "", ""]], head=TIMED_HEAD)])
    assert [(row["date"], row["purpose"], row["time"], row["remarks"]) for row in rows] == [
        ("2026-12-22", "Support", "1h 30m", "They will ask again"),
        ("2026-12-23", "", "a while", ""), ("", "", "2h", "")]
    assert [row[f"{key}_at"] for key in ("date", "purpose", "time", "remarks")
            for row in rows[:1]] == [0, 2, 4, 5]
    # The year review's own reading. An empty time is not a mistake; one it cannot read is.
    assert [row["time_problem"] for row in rows] == ["", "not read as time", ""]
    # Any other table has none of them, though it may hold a column called Remarks.
    plain = sprint_rows([task_table([["Real", "@sam", "3", "Done", "Late"]],
                                    head=["task", "pic", "sp", "status", "remarks"])])[0]
    assert (plain["time_at"], plain["remarks_at"], plain["remarks"]) == (-1, -1, "")


def test_a_new_task_never_lands_in_a_row_that_already_says_how_long_something_took():
    at = {"task": 1, "pic": 3, "sp": -1, "status": -1, "date": 0, "purpose": 2, "time": 4,
          "remarks": 5}
    assert next_row([["", "", "", "", "2h", ""], [""] * 6], at) == {"row": 1, "blank": True}
    # A date filled down the column is still a row to write in.
    assert next_row([["2026-12-22", "", "", "", "", ""]], at) == {"row": 0, "blank": True}


def test_a_new_row_goes_after_the_last_filled_one_and_never_below_the_total():
    at = {"task": 0, "pic": 1, "sp": 2, "status": 3}
    blank, filled = ["", "", "", "Not Started"], ["Real", "", "", ""]
    assert next_row([filled, blank, blank, ["**Total**", "", "0", ""]], at) == {"row": 1, "blank": True}
    assert next_row([blank, filled, ["**Total**", "", "0", ""]], at) == {"row": 2, "blank": False}
    assert next_row([filled, ["Total", "", "3", ""]], at) == {"row": 1, "blank": False}
    # A task somebody named "Total" is work: it has a PIC or a status, and a sum has neither.
    assert next_row([filled, ["Total", "@sam", "7", ""]], at) == {"row": 2, "blank": False}
    assert next_row([filled, ["Total", "", "", "Not Started"]], at) == {"row": 2, "blank": False}
    assert next_row([filled, ["**Total**", "@sam", "0", ""]], at) == {"row": 1, "blank": False}
    # A status somebody moved on makes the row theirs, not a blank to write over.
    assert next_row([["", "", "", "Blocked"]], at) == {"row": 1, "blank": False}
    assert next_row([], at) == {"row": 0, "blank": False}


def test_choices_list_open_deliverables_by_their_phase_end_soonest_first():
    today = date(2027, 1, 1)
    deliverables = [
        {"id": 1, "name": "Later", "done": False, "phase_id": 20, "sort_order": 0},
        {"id": 2, "name": "Undated", "done": False, "phase_id": 30, "sort_order": 0},
        {"id": 3, "name": "Soon", "done": False, "phase_id": 10, "sort_order": 1},
        {"id": 4, "name": "Finished", "done": True, "phase_id": 10, "sort_order": 0},
        {"id": 5, "name": "Soon first", "done": False, "phase_id": 10, "sort_order": 0},
    ]
    due = {10: date(2027, 1, 8), 20: date(2027, 1, 22), 30: None}
    found = deliverable_choices(deliverables, due, {3}, today)
    assert [one["name"] for one in found] == ["Soon first", "Soon", "Later", "Undated"]
    assert found[0]["days"] == 7 and not found[0]["planned"]
    assert found[1]["planned"]
    assert found[3]["due"] == "" and found[3]["days"] is None


def test_due_soon_lists_phases_ending_before_the_sprint_and_checkpoints_a_week_after():
    phases = [
        {"id": 1, "name": "Index", "status": "in_progress", "due": date(2027, 1, 8)},
        {"id": 2, "name": "Late one", "status": "planned", "due": date(2026, 12, 20)},
        {"id": 3, "name": "After", "status": "planned", "due": date(2027, 1, 29)},
        {"id": 4, "name": "Closed", "status": "done", "due": date(2027, 1, 8)},
        {"id": 5, "name": "Undated", "status": "planned", "due": None},
    ]
    deliverables = [
        {"id": 41, "name": "Planned", "phase_id": 1, "done": False},
        {"id": 44, "name": "Reindex", "phase_id": 1, "done": False},
        {"id": 45, "name": "Ticked", "phase_id": 1, "done": True},
    ]
    milestones = [
        {"id": 7, "name": "Beta", "target_date": "2027-01-22", "achieved": False},
        {"id": 8, "name": "Too far", "target_date": "2027-01-27", "achieved": False},
        {"id": 9, "name": "Reached", "target_date": "2027-01-10", "achieved": True},
        {"id": 10, "name": "Before", "target_date": "2027-01-02", "achieved": False},
    ]
    found = due_soon(SPRINT_WINDOW, phases, deliverables, milestones, {41}, date(2027, 1, 1))
    assert [one["name"] for one in found["phases"]] == ["Late one", "Index"]
    index = found["phases"][1]
    assert index["unplanned"] == [{"id": 44, "name": "Reindex"}] and index["open"] == 2
    assert [(one["name"], one["after_end"]) for one in found["checkpoints"]] == [("Beta", 4)]


def test_a_deliverable_is_at_risk_when_its_phase_ends_in_the_sprint_and_a_row_is_open():
    rows = sprint_rows([task_table(
        [["Backfill", "@jordan", "", "5", "", "Development"],
         ["Verify", "@sam", "", "3", "", "Not Started"],
         ["Golden", "@sam", "", "3", "", "Done"],
         ["Later", "@avery", "", "1", "", "Not Started"],
         ["Extra", "@riley", "", "4", "", "Testing"]],
        refs=[[44], [44], [52], [61], []])])
    info = {44: {"name": "Reindex", "due": date(2027, 1, 8)},
            52: {"name": "Golden set", "due": date(2027, 1, 8)},
            61: {"name": "UI copy", "due": date(2027, 1, 29)}}
    found = deliverable_groups(rows, info, SPRINT_WINDOW)
    assert [(one["id"], one["at_risk"]) for one in found["groups"]] == [(44, True), (52, False), (61, False)]
    assert found["groups"][0]["rows"] == [0, 1] and found["groups"][0]["not_started"] == 1
    assert found["extra"] == [4] and found["at_risk"] == 1


def test_a_reference_to_nothing_is_grouped_and_never_at_risk():
    rows = sprint_rows([task_table([["Ghost", "@sam", "", "1", "", ""]], refs=[[99]])])
    found = deliverable_groups(rows, {}, SPRINT_WINDOW)
    assert found["groups"][0]["missing"] and not found["groups"][0]["at_risk"]


def test_sections_are_the_files_tables_with_projects_as_parents_and_an_empty_one_kept():
    product = task_table([["Backfill", "@jordan", "", "5", "", "Development"],
                          ["Audit", "@avery", "", "2", "", ""],
                          ["Verify", "@sam", "", "3", "", "Done"],
                          ["Flaky test", "@sam", "", "1", "", ""],
                          ["Ghost", "@sam", "", "1", "", ""]],
                         refs=[[44], [61], [44], [], [99]])
    platform = task_table([["Runners for search", "@riley", "", "4", "", ""]], refs=[[44]], block=7)
    rows = sprint_rows([product, platform])
    info = {44: {"name": "Reindex", "project_id": 1, "due": date(2027, 1, 8)},
            61: {"name": "Tokens", "project_id": 2, "due": date(2027, 1, 29)}}
    groups = deliverable_groups(rows, info, SPRINT_WINDOW)["groups"]
    found = sprint_sections(rows, [{"block": 3, "heading": "Product"}, {"block": 7, "heading": "Platform"},
                                   {"block": 9, "heading": "Unplanned"}], groups, {1: "Search", 2: "Design"})
    # A linked row stays in the table it was written in, under its project there.
    assert [(one["heading"], [(p["name"], p["rows"], p["at_risk"]) for p in one["projects"]], one["extra"])
            for one in found] == [
        ("Product", [("Search", [0, 2], 1), ("Design", [1], 0), ("", [4], 0)], [3]),
        ("Platform", [("Search", [5], 1)], []),
        ("Unplanned", [], [])]
    assert found[0]["projects"][2]["missing"]


def test_a_task_cells_further_lines_are_its_subtasks():
    cell = "Upgrade CI<br>  ☐ Move the cache<br>    ☑ New image<BR/>- [x] Ship<br>- a note<br><br>plain"
    assert [(one["line"], one["depth"], one["done"], one["text"]) for one in subtasks(cell)] == [
        (1, 1, False, "Move the cache"), (2, 2, True, "New image"), (3, 0, True, "Ship"),
        (4, 0, None, "a note"), (6, 0, None, "plain")]
    assert subtasks("One line") == [] and subtasks("") == []


def test_capacity_lists_open_row_names_beside_each_person_and_sums_nothing():
    rows = sprint_rows([task_table([["Backfill", "@sam", "", "5", "", "Development"],
                                    ["Done one", "@sam", "", "3", "", "Done"],
                                    ["Pair", "@song le, @sam", "", "2", "", ""]])])
    capacity = {"block": 2, "head": ["person", "available days", "leave / holiday", "notes"],
                "rows": [["@sam", "6", "3", ""], ["@Song Le", "9", "", ""], ["@avery", "10", "", ""]],
                "total": None, "refs": [], "labels": []}
    found = sprint_capacity([capacity], rows)
    assert [(one["person"], one["available"], one["leave"], one["open"]) for one in found] == [
        ("@sam", "6", "3", ["Backfill", "Pair"]), ("@Song Le", "9", "", ["Pair"]), ("@avery", "10", "", [])]
    # Beyond those, only where each cell is: nothing added up for anybody.
    assert set(found[0]) == {"person", "available", "leave", "notes", "open", "block", "row",
                             "person_at", "available_at", "leave_at", "notes_at"}


def test_names_person_matches_whole_names_only():
    assert names_person("@sam, @riley", "@sam")
    assert not names_person("@samantha", "@sam")


def test_the_sprint_goal_is_read_like_a_templated_label():
    assert sprint_goal(["# Sprint 8", "**Sprint Goal:** Search beta in ten teams"]) == "Search beta in ten teams"
    assert sprint_goal(["**Sprint Goal:**", "Ship the beta", "**Why now:**"]) == "Ship the beta"
    # The template as copied: the label is followed by another label, so no goal.
    assert sprint_goal(["## 1. Sprint Goal", "What outcome?", "**Sprint Goal:**", "**Why now:**"]) == ""
    assert sprint_goal(["**Sprint Goal:**", "## 2. Capacity"]) == ""


def test_a_carried_row_goes_under_its_own_heading_only_where_nothing_would_be_lost():
    full = {"task": 0, "pic": 1, "sp": 3, "priority": 4, "status": 5}
    no_points = {"task": 1, "pic": 3, "sp": -1, "priority": -1, "status": -1}
    targets = [{"heading": "3. Product Work", "positions": full}, {"heading": "4. Platform **Work**", "positions": full},
               {"heading": "5. Unplanned", "positions": no_points}]
    land = lambda heading, positions: carry_table({"heading": heading, "positions": positions}, targets)
    assert land("7) platform work", full) is targets[1]
    assert land("Unplanned", no_points) is targets[2]
    # Its points have nowhere to go under that heading; no such heading; no heading at all.
    assert land("Unplanned", full) is None and land("Hiring", full) is None and land("", full) is None


def test_carried_rows_fill_blank_rows_first_then_go_above_the_total():
    table = {"head": ["Task", "PIC", "SP", "Priority", "Status"], "align": [],
             "rows": [["", "", "", "HIGH / MEDIUM / LOW", "Not Started"],
                      ["**Total**", "", "0", "", ""]]}
    positions = {"task": 0, "pic": 1, "sp": 2, "priority": 3, "status": 4}
    row = {"task_raw": "Verify", "pic": "@sam", "sp_raw": "3", "priority": "", "ref": 44}
    copies = [carry_row(row, False), carry_row({**row, "task_raw": "Export [#D-33]", "ref": 33}, True)]
    found = rows_into_table(table, positions, copies)
    assert found["rows"] == [
        ["Verify [#D-44]", "@sam", "3", "HIGH / MEDIUM / LOW", "Not Started"],
        ["Export [#D-33]", "@sam", "3", "", "Not Started"],
        ["**Total**", "", "0", "", ""],
    ]
    assert table["rows"][0][0] == ""  # the table passed in is not changed


def test_touched_phases_are_the_linked_ones_and_the_ones_running_in_the_sprint():
    phases = [
        {"id": 1, "name": "Linked", "status": "done", "start": date(2026, 12, 1), "due": date(2026, 12, 20), "slip": 20},
        {"id": 2, "name": "Running", "status": "planned", "start": date(2027, 1, 11), "due": date(2027, 2, 1), "slip": None},
        {"id": 3, "name": "Elsewhere", "status": "planned", "start": date(2027, 3, 1), "due": date(2027, 3, 20), "slip": None},
    ]
    found = touched_phases(SPRINT_WINDOW, phases, {1})
    assert [(one["name"], one["linked"]) for one in found] == [("Linked", True), ("Running", False)]
    assert found[0]["slip"] == 20


# --- planned work's other columns ----------------------------------------------------


def test_planned_work_says_who_reviews_it_and_what_was_remarked():
    head = ["task", "pic", "reviewer", "sp", "priority", "status", "dependency / remarks", "actual"]
    table = {"block": 1, "head": head, "total": None, "refs": [[]], "labels": ["Ship"],
             "rows": [["Ship", "@sam", "@riley", "3", "HIGH", "Blocked", "The vendor", "4"]]}
    row, = sprint_rows([table])
    assert (row["reviewer"], row["priority"], row["note"], row["actual"]) == ("@riley", "HIGH", "The vendor", "4")
    assert (row["reviewer_at"], row["note_at"], row["actual_at"]) == (2, 6, 7)
    # Unplanned work keeps its own remarks, and gains no second name for them.
    timed = {**table, "head": ["date", "work", "purpose", "pic", "actual time", "impact / remarks"],
             "rows": [["2026-12-28", "Ship", "Support", "@sam", "2h", "Fixed"]]}
    row, = sprint_rows([timed])
    assert (row["note_at"], row["reviewer_at"], row["actual_at"], row["remarks"]) == (-1, -1, -1, "Fixed")


def test_a_stray_remark_does_not_turn_a_prompt_row_into_a_task():
    head = ["task", "pic", "sp", "status", "remarks"]
    assert sprint_rows([{"block": 1, "head": head, "total": None, "refs": [[]], "labels": [""],
                         "rows": [["", "", "", "Not Started", "see last sprint"]]}]) == []
