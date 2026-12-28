"""Every plan validation rule, plus the derived views the frontend reads.

The rules, in one place, because a V-number on screen says nothing by itself:

    V1  effort points and duration weeks disagree, given velocity
    V2  a project starts before the one it depends on finishes
    V4  a phase starts before its own project does
    V6  a phase's derived end has passed and it is not done
    V7  a phase is closed but names nothing it delivered
    V8  a checkpoint is past its target date and is not ticked

`RULE_SUMMARY` below carries the same list as one-line sentences, because the
frontend needs to say this in a tooltip and a second copy of it there would
drift. **Both are the same six.**

Two numbers are missing and neither is dormant -- numbering is never reused, so
a gap means look in `git log`:

- **V3 is not a warning.** It is `find_dependency_cycle`, and it refuses the
  write that would create the cycle (409). A cycle is malformed data rather than
  a scheduling opinion, which is the whole distinction: everything above reports
  something bad about a good plan, V3 refuses to store a broken one.
- **V5 is deleted.** It cross-checked a bottom-up deliverable rollup against the
  phase estimate; a deliverable now only names something the phase produces, so
  there is nothing to roll up and the phase estimate stands alone.

Pure functions only: no database, no framework, no I/O. Every rule reports a
problem and never repairs it -- the timeline must never auto-reschedule, so a
plan is allowed to sit in a warning state indefinitely.

Dependencies link **projects**, not phases: the question this tool answers is
which piece of committed work has to land before another can begin. Ordering
inside a project is left to the user -- phases carry a sort order and dates, and
no rule checks them against each other.

Inputs are plain mappings so this module stays decoupled from storage:

    settings:    default_velocity_points_per_sprint, sprint_length_days,
                 v1_tolerance_pct
    project:     id, name, goal, start_date, velocity_override
    phase:       id, project_id, name, start_date, duration_weeks, effort_points
    deliverable: id, phase_id, name, sort_order
    dependency:  predecessor_project_id, successor_project_id

Dates may be ``datetime.date`` objects or ISO-8601 strings; both are accepted.

A start date may also be **empty**, which means "not scheduled yet". Planning
starts with week and point estimates only; dates get committed once the shape of
the work is settled. Empty is stored as ``""`` rather than NULL so it round-trips
through an HTML ``<input type="date">`` untouched. Rules that need a date (V2,
V4) skip unscheduled records; the estimate rule (V1) does not care about dates
and keeps working throughout.

The last section builds the **fortnight slice**: one fortnight of the roadmap
cut out and flattened for reading, as a lane per scheduled phase with the
deliverables each phase names underneath. Two things about it are load-bearing.
Nothing in it writes a date -- a slice is derived and thrown away, so a sprint
that overruns is recorded in the sprint file and never pushed back onto the
plan. And nothing in it pro-rates points: a lane carries its phase's whole
estimate and the overlap with the window is the bar's width, because summing
points across a window is a points-per-day constant in disguise.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

DAYS_PER_WEEK = 7
UNSCHEDULED = ""

DEFAULT_SETTINGS = {
    "default_velocity_points_per_sprint": 20,
    "sprint_length_days": 14,
    # Percent of duration_weeks that effort may disagree by before V1 fires.
    # 5% makes the canonical 6w / 55pts @ velocity 20 case warn, as intended.
    "v1_tolerance_pct": 5.0,
}

# What each rule checks, in one sentence, for the chip that carries its number.
# A `.rule` chip is bare text on screen and a V-number explains nothing on its
# own, so this is what the tooltip says. It lives here rather than in `app.js`
# because the rules do: a copy in the frontend would drift the first time one of
# these changed wording. Served by `GET /api/rules`.
#
# V3 is absent deliberately -- it refuses a write and never reaches a chip. See
# the module docstring.
RULE_SUMMARY = {
    "V1": "The effort points and the duration in weeks disagree, given velocity.",
    "V2": "This project starts before the one it depends on finishes.",
    "V4": "The phase starts before its own project does.",
    "V6": "The phase's end date has passed and it is not done.",
    "V7": "The phase is closed but names nothing it delivered.",
    "V8": "The checkpoint is past its target date and is not ticked.",
}


@dataclass(frozen=True)
class PlanWarning:
    """A single detected problem. `rule` is one of the numbers in `RULE_SUMMARY`.

    A warning names whatever it is about: V1, V4, V6 and V7 point at a phase, V2
    points at the two projects either side of a dependency, and V8 points at a
    checkpoint, which belongs to a project and to no phase at all. Every id field
    is always present in `as_dict`, whichever rule filled it in, so the frontend
    reads one shape and asks which fields are set rather than which rule it is.
    """

    rule: str
    message: str
    phase_id: int | None = None
    related_phase_id: int | None = None
    project_id: int | None = None
    related_project_id: int | None = None
    milestone_id: int | None = None

    def as_dict(self):
        return {
            "rule": self.rule,
            "message": self.message,
            "phase_id": self.phase_id,
            "related_phase_id": self.related_phase_id,
            "project_id": self.project_id,
            "related_project_id": self.related_project_id,
            "milestone_id": self.milestone_id,
        }


def as_date(value):
    """Accept a date or an ISO-8601 string and return a date. Strict."""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def as_optional_date(value):
    """Like `as_date`, but an unset or unreadable date means "unscheduled".

    Unscheduled is a first-class state: a phase can be fully estimated in weeks
    and points long before anyone commits to a date. Reads are deliberately
    lenient -- a single bad value must never take down the whole project view.
    Writes are validated strictly at the API boundary instead.
    """
    if value is None:
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def is_scheduled(record):
    return as_optional_date(record.get("start_date")) is not None


def same_stored_value(stored, expected):
    """Is a value from the row the same as the one a writer expected?

    JSON and SQLite do not agree on shape: a tick is `true` on the wire and 1 in
    the column, and `duration_weeks` comes back 4.0 where it was sent 4. Neither
    difference is a change anyone made, so both are normalised before comparing.
    Everything else -- names, dates, empty strings, NULL velocity -- compares as
    it stands.
    """
    if isinstance(stored, bool) or isinstance(expected, bool):
        return bool(stored) == bool(expected)
    if (isinstance(stored, (int, float)) and isinstance(expected, (int, float))):
        return float(stored) == float(expected)
    return stored == expected


def stale_expectations(row, expected):
    """Which fields the writer was wrong about. Empty means the write is safe.

    The guard against two people overwriting each other: a write states what it
    believed was stored, and anything that has moved since is named back. Fields
    the row does not have are ignored rather than reported -- a caller cannot be
    stale about something that was never there.
    """
    return sorted(name for name, value in expected.items()
                  if name in row and not same_stored_value(row[name], value))


def phase_end_date(phase):
    """Derived end date, or None while the phase is unscheduled.

    Never stored -- always computed from start + duration.
    """
    start = as_optional_date(phase.get("start_date"))
    if start is None:
        return None
    return start + timedelta(days=float(phase["duration_weeks"]) * DAYS_PER_WEEK)


def project_span(project, phases):
    """The earliest and latest dates a project touches, as a `(start, end)` pair.

    Derived, never stored -- the same principle as `phase_end_date`. A project
    has a start date of its own but no duration, so its end can only come from
    the phases inside it.

    The start is the earliest of the project's own date and its earliest
    scheduled phase, because a phase may legitimately be dated before the
    project start (V4 warns about that separately, and V2 should still see the
    real beginning of the work). Either half is None when nothing is scheduled
    yet, which makes the project invisible to V2 on that side.
    """
    boundaries = [as_optional_date(project.get("start_date"))]
    ends = []

    for phase in phases:
        start = as_optional_date(phase.get("start_date"))
        if start is None:
            continue
        boundaries.append(start)
        ends.append(phase_end_date(phase))

    starts = [value for value in boundaries if value is not None]
    finals = [value for value in ends if value is not None]
    return (min(starts) if starts else None, max(finals) if finals else None)


def last_weekday_before(end):
    """The last Monday-to-Friday day of work that finishes before `end`.

    Every end date here is exclusive -- start plus whole weeks lands on the day
    after the last day, so a phase started on a Monday "ends" on a Monday. That
    is right for arithmetic and wrong for a customer reading a chart, who takes
    "ends 20 Sep" to mean work on the 20th. This is the date to say instead: the
    day before, stepped back over a weekend.

    Weekends only. There is no holiday calendar, and inventing one would be a
    store of dates nobody entered. Display only -- no rule, stage or warning
    reads it, and `end` itself is unchanged. None in, None out.
    """
    if end is None:
        return None
    day = end - timedelta(days=1)
    while day.weekday() >= 5:  # Saturday 5, Sunday 6
        day -= timedelta(days=1)
    return day


# --- quarters ---------------------------------------------------------------
#
# The roadmap mode of the map reads a plan by calendar quarter instead of by
# connection. Everything here is derived from dates that already exist: a
# quarter is a way of *reading* the plan, never a thing a project is assigned
# to. Nothing below writes, moves or invents a date -- a project with no dates
# belongs to no quarter and says so, which is the honest answer and the one the
# undated column is for.
#
# A period is the string '2026-Q3'. It sorts correctly as text, which is why it
# is spelt that way, and it is the key `quarter_goal` rows carry.

MONTHS_PER_QUARTER = 3
QUARTERS_PER_YEAR = 4


def quarter_of(value):
    """The quarter a date falls in, as '2026-Q3'. None when unscheduled."""
    moment = as_optional_date(value)
    if moment is None:
        return None
    return f"{moment.year}-Q{(moment.month - 1) // MONTHS_PER_QUARTER + 1}"


# A period is either well-formed or it is not data: unlike a date, nobody types
# one into a field. `is_quarter_period` is the boundary check the write route
# runs, and everything below it may then assume the string is good -- which is
# what keeps this section free of the Optional-everywhere shape the date helpers
# need for a genuinely unscheduled plan.


def is_quarter_period(period):
    """Whether `period` reads as '2026-Q3'. The check a write route runs."""
    year, _, quarter = str(period).partition("-Q")
    return (year.isdigit() and quarter.isdigit()
            and 1 <= int(quarter) <= QUARTERS_PER_YEAR)


def quarter_parts(period):
    """A well-formed period split into `(year, quarter)`."""
    year, _, quarter = str(period).partition("-Q")
    return int(year), int(quarter)


def quarter_start(period):
    """First day of a well-formed period, as a date."""
    year, quarter = quarter_parts(period)
    return date(year, (quarter - 1) * MONTHS_PER_QUARTER + 1, 1)


def quarter_bounds(period):
    """First and last day of a well-formed period, as a `(date, date)` pair.

    The last day is the day before the next quarter's first, so no month length
    has to be spelt out here.
    """
    return (quarter_start(period),
            quarter_start(shift_quarter(period, 1)) - timedelta(days=1))


def shift_quarter(period, steps):
    """The period `steps` quarters after `period`. Negative steps go back."""
    year, quarter = quarter_parts(period)
    total = year * QUARTERS_PER_YEAR + (quarter - 1) + steps
    return f"{total // QUARTERS_PER_YEAR}-Q{total % QUARTERS_PER_YEAR + 1}"


def quarters_spanned(start, end):
    """Every period a span touches, first to last.

    Empty when either half is unscheduled: a half-dated project has no span to
    place, and guessing the missing end would be inventing a date.
    """
    first, last = quarter_of(start), quarter_of(end)
    if first is None or last is None:
        return []
    periods = [first]
    while periods[-1] != last:
        if len(periods) > QUARTERS_PER_YEAR * 100:
            break  # A date centuries out is bad data, not a roadmap.
        periods.append(shift_quarter(periods[-1], 1))
    return periods


def roadmap_quarters(spans, today, ahead=2, limit=8):
    """The quarter columns the roadmap draws, and how many fall past the last.

    Returns `(periods, beyond)`. The columns run from the earlier of today's
    quarter and the earliest dated work, to the later of the latest dated work
    and `ahead` quarters from now -- so there are always empty future columns.
    An empty column is the point rather than a gap in the picture: a quarter
    nothing lands in is the most useful thing this view says, and `ahead` is 2
    rather than 1 so the emptiness has to run out two quarters before it stops
    being visible.

    `beyond` counts the quarters cut off by `limit`, so the view can name what
    it is not drawing. A single date typed years out would otherwise stretch the
    grid to nothing, and dropping it silently would read as "covered".
    """
    here = quarter_of(today)
    if here is None:
        return [], 0

    touched = {here, shift_quarter(here, ahead)}
    for start, end in spans:
        touched.update(quarters_spanned(start, end))

    edges = sorted(touched, key=quarter_parts)
    periods = quarters_spanned(quarter_start(edges[0]), quarter_start(edges[-1]))
    if len(periods) <= limit:
        return periods, 0
    return periods[:limit], len(periods) - limit


def sequential_layout(phases, project_start):
    """Place unscheduled phases back to back from `project_start`, in order.

    Phases that already have a date are left exactly where they are; they only
    push the cursor forward so newly-placed work lands after them. Returns
    {phase_id: iso_date} for the phases that should be given a date.
    """
    cursor = as_optional_date(project_start)
    if cursor is None:
        return {}
    placements = {}

    for phase in phases:
        start = as_optional_date(phase.get("start_date"))
        if start is not None:
            end = phase_end_date(phase)
            if end and end > cursor:
                cursor = end
            continue
        placements[phase["id"]] = cursor.isoformat()
        cursor = cursor + timedelta(
            days=float(phase["duration_weeks"]) * DAYS_PER_WEEK
        )

    return placements


def relative_layout(phases):
    """Week offsets for phases laid back to back from week zero, in order.

    The calendar stripped out of `sequential_layout`: phases stack in the order
    given, each starting where the last one ended, measured in weeks from the
    beginning of the project rather than from a date. Dates on the phases are
    ignored entirely -- this is the shape of the plan before anyone commits to
    a calendar, which is exactly what makes it useful for arranging.

    Returns {phase_id: offset_weeks} as floats, so half-week durations land
    where they should. Feed the same phases in the same order to
    `sequential_layout` with a project start and the two agree day for day.
    """
    cursor = 0.0
    offsets = {}

    for phase in phases:
        offsets[phase["id"]] = cursor
        cursor += float(phase["duration_weeks"])

    return offsets


def shift_offer(phases, milestones, edited_phase_id, after, days):
    """What a confirmed shift would move, after one phase's dates changed.

    The rule behind the Project page's "move the later items too?" banner.
    **This proposes; it never writes.** Non-negotiable 1 stands: nothing moves
    until somebody presses Move, and the write that follows names every row it
    touches (`/api/projects/{id}/shift`).

    `after` is the edited phase's end date *before* the edit (exclusive, as
    `phase_end_date` returns it). Everything starting -- or, for a checkpoint,
    targeted -- on or after it is "later", whatever its place in the table,
    so a phase running alongside the next one moves with it. The edited phase
    itself is never offered; it has already been saved.

    A done phase or an achieved checkpoint is history and stays put; it is
    returned under `skip` with the reason, so the banner can say why. Undated
    rows are neither: there is nothing to move.

    Every item moves by the same `days`, so a gap somebody left between two
    phases survives the shift. Returns {"move": [...], "skip": [...]}, each item
    a dict of kind, id, name, from (and to, for a move), in date order.
    """
    threshold = as_optional_date(after)
    days = int(days)
    if threshold is None or days == 0:
        return {"move": [], "skip": []}

    rows = []
    for phase in phases:
        if phase["id"] == edited_phase_id:
            continue
        rows.append(("phase", phase, phase.get("start_date"),
                     "done" if phase.get("status") == "done" else ""))
    for milestone in milestones:
        rows.append(("milestone", milestone, milestone.get("target_date"),
                     "achieved" if milestone.get("achieved") else ""))

    move, skip = [], []
    for kind, row, value, held in rows:
        when = as_optional_date(value)
        if when is None or when < threshold:
            continue
        item = {"kind": kind, "id": row["id"], "name": row.get("name", ""),
                "from": when.isoformat()}
        if held:
            skip.append({**item, "reason": held})
        else:
            move.append({**item, "to": shift_date(when, days)})

    def order(item):
        return (item["from"], item["kind"] != "phase", item["id"])
    return {"move": sorted(move, key=order), "skip": sorted(skip, key=order)}


def shift_date(value, days):
    """`value` moved by whole `days`, as an ISO date. Calendar days, so a
    shift of whole weeks keeps every row on its weekday."""
    return (as_date(value) + timedelta(days=int(days))).isoformat()


def plan_rows(phases, milestones):
    """Phases and checkpoints as the phase table lists them: one `sort_order`
    line, a phase before a checkpoint on a tie. The twin of `mergePlanRows` in
    app.js -- the two must agree or a re-place lands somewhere the table does
    not show it."""
    rows = [("phase", phase) for phase in phases]
    rows += [("milestone", milestone) for milestone in milestones]
    return sorted(rows, key=lambda row: (row[1].get("sort_order") or 0,
                                         row[0] != "phase"))


def reorder_by_date(phases, milestones, new_dates):
    """Where the shift's "re-place by date" would put each row in the table.

    `new_dates` maps (kind, id) to the date a shift is about to give that row.
    **Only those rows move, and only among the places they already hold**: their
    slots in the table are kept, and the rows are dealt back into them in date
    order -- a tie keeps the order they were in. Every other row, earlier work,
    a done phase, an achieved or unticked checkpoint, stays exactly where it
    was dragged. So a checkpoint left at the bottom as a gate climbs only past
    the moved rows dated after it, never past anything the shift did not touch.

    The list is renumbered from zero, as a drag renumbers it (`savePlanOrder`).
    Returns {"orders": [...], "replaced": [...]}: every row whose `sort_order`
    value changes, as kind, id, from, to; and, of those, the moved rows whose
    *position* changes, as kind, id, name -- what the banner names.
    """
    rows = plan_rows(phases, milestones)
    slots = [index for index, (kind, row) in enumerate(rows)
             if (kind, row["id"]) in new_dates]
    moving = [rows[index] for index in slots]
    dealt = sorted(moving, key=lambda row: new_dates[(row[0], row[1]["id"])])
    arranged = list(rows)
    for slot, row in zip(slots, dealt):
        arranged[slot] = row

    orders = []
    for index, (kind, row) in enumerate(arranged):
        if (row.get("sort_order") or 0) != index:
            orders.append({"kind": kind, "id": row["id"],
                           "from": row.get("sort_order") or 0, "to": index})

    # Which rows a reader would say "moved". Lifting one checkpoint three places
    # also pushes three rows down one each, but nobody calls those re-placed: the
    # rows that kept their order relative to each other (the longest run that
    # stays in sequence) did not move, and the rest did.
    before = [moving.index(row) for row in dealt]
    kept = longest_increasing(before)
    replaced = [{"kind": kind, "id": row["id"], "name": row.get("name", "")}
                for position, (kind, row) in enumerate(dealt) if position not in kept]
    return {"orders": orders, "replaced": replaced}


def longest_increasing(values):
    """Positions in `values` of one longest strictly increasing run, as a set.

    Where several runs are equally long, the one made of the smallest values is
    kept. Here the values are rows' places in the table before the shift, so a
    tie keeps the rows that sat higher up and names the lower one as re-placed:
    two rows swapping is one move, and the row somebody had dragged down out of
    date order is the one that moved. Quadratic, which is fine for a phase table.
    """
    count = len(values)
    # ahead[i]: the longest increasing run that starts at position i.
    ahead = [1] * count
    for i in range(count - 1, -1, -1):
        for j in range(i + 1, count):
            if values[j] > values[i]:
                ahead[i] = max(ahead[i], ahead[j] + 1)
    kept, need, start, floor = set(), max(ahead, default=0), 0, None
    while need:
        choices = [k for k in range(start, count)
                   if ahead[k] == need and (floor is None or values[k] > floor)]
        pick = min(choices, key=lambda k: values[k])
        kept.add(pick)
        need, start, floor = need - 1, pick + 1, values[pick]
    return kept


def effective_velocity(project, settings):
    """A project's velocity override, falling back to the global default."""
    override = project.get("velocity_override")
    if override:
        return int(override)
    return int(settings["default_velocity_points_per_sprint"])


def implied_weeks(effort_points, velocity, sprint_length_days):
    """Weeks that `effort_points` implies at the given velocity.

    Zero velocity would be a divide-by-zero; treat it as "cannot infer".
    """
    if not velocity:
        return None
    sprints = float(effort_points) / float(velocity)
    return sprints * (float(sprint_length_days) / DAYS_PER_WEEK)


# --- Individual rules -------------------------------------------------------


def check_effort_duration_mismatch(phase, velocity, settings):
    """V1: entered duration and entered effort disagree beyond tolerance."""
    duration = float(phase["duration_weeks"])
    inferred = implied_weeks(phase["effort_points"], velocity, settings["sprint_length_days"])
    if inferred is None or duration <= 0:
        return None

    tolerance_weeks = duration * (float(settings["v1_tolerance_pct"]) / 100.0)
    delta = abs(duration - inferred)
    if delta <= tolerance_weeks:
        return None

    return PlanWarning(
        rule="V1",
        phase_id=phase["id"],
        message=(
            f"'{phase['name']}': {phase['effort_points']} pts at velocity {velocity} "
            f"implies {inferred:g} weeks, but duration is set to {duration:g} weeks "
            f"(off by {delta:g} weeks)."
        ),
    )


def check_project_dependency_order(predecessor, predecessor_phases,
                                   successor, successor_phases):
    """V2: a project begins before the project it depends on has finished.

    Both ends are spans derived by `project_span`, so this compares the last day
    of work in the predecessor against the first day of work in the successor.
    Skipped while either side has nothing scheduled -- work with no date yet
    cannot be in the wrong order.
    """
    successor_start, _ = project_span(successor, successor_phases)
    _, predecessor_end = project_span(predecessor, predecessor_phases)
    if successor_start is None or predecessor_end is None:
        return None
    if successor_start >= predecessor_end:
        return None

    return PlanWarning(
        rule="V2",
        project_id=successor["id"],
        related_project_id=predecessor["id"],
        message=(
            f"'{successor['name']}' starts {successor_start.isoformat()}, before "
            f"'{predecessor['name']}' finishes {predecessor_end.isoformat()}."
        ),
    )


def find_dependency_cycle(dependencies):
    """V3: return the project ids forming a cycle, or None if acyclic.

    The returned path starts and ends on the same project so it can be printed
    directly, e.g. [3, 7, 9, 3]. A project depending on itself is a cycle of
    length one and is caught here too.
    """
    adjacency = {}
    for dep in dependencies:
        adjacency.setdefault(dep["predecessor_project_id"], []).append(
            dep["successor_project_id"]
        )

    WHITE, GREY, BLACK = 0, 1, 2
    color = {}
    path = []

    def visit(node):
        color[node] = GREY
        path.append(node)
        for next_node in adjacency.get(node, ()):
            state = color.get(next_node, WHITE)
            if state == GREY:
                return path[path.index(next_node):] + [next_node]
            if state == WHITE:
                found = visit(next_node)
                if found:
                    return found
        path.pop()
        color[node] = BLACK
        return None

    for node in list(adjacency):
        if color.get(node, WHITE) == WHITE:
            found = visit(node)
            if found:
                return found
    return None


def check_phase_within_project(phase, project):
    """V4: phase starts before the project it belongs to.

    Skipped while either the phase or the project is still undated.
    """
    phase_start = as_optional_date(phase.get("start_date"))
    project_start = as_optional_date(project.get("start_date"))
    if phase_start is None or project_start is None:
        return None
    if phase_start >= project_start:
        return None

    return PlanWarning(
        rule="V4",
        phase_id=phase["id"],
        message=(
            f"'{phase['name']}' starts {phase_start.isoformat()}, before the project "
            f"start {project_start.isoformat()}."
        ),
    )


def check_phase_overdue(phase, today):
    """V6: the phase's derived end has passed and it is not done.

    The counterpart to the derived `overdue` stage, one level down. A project
    only reads overdue once its *last* phase end has passed, which is too coarse
    to find anything early: a phase can sit a month past its end inside a project
    that still has months to run. This is the rule that actually finds it.

    Reports and repairs nothing, like every rule here -- a date that has slipped
    is the user's to move. Skipped while the phase is unscheduled, and skipped
    once it is done, because a phase that finished late is not a problem to fix.
    """
    if phase.get("status") == "done":
        return None
    end = phase_end_date(phase)
    if end is None or end >= as_date(today):
        return None

    return PlanWarning(
        rule="V6",
        phase_id=phase["id"],
        project_id=phase.get("project_id"),
        message=(
            f"'{phase['name']}' ended {end.isoformat()} but is still "
            f"'{phase.get('status')}'."
        ),
    )


def phases_late(phases, today):
    """How many of a project's phases V6 finds late. A count, and nothing else.

    The readout beside the stage (decided 2026-12-11): a project whose first
    phase ran past its end while the second is under way reads `active`, because
    the `overdue` rung waits for the whole runway -- correct for the rung, and
    quiet about the thing a reader most wants to know. This says it without
    moving the ladder: no rung reads it, no rule fires on it, nothing is stored.

    **V6 is asked, never re-derived**, so the label and the warning cannot
    disagree about a boundary: a phase never started counts once its end has
    passed, one day late counts, done never does, unscheduled never does.
    """
    return sum(1 for phase in phases if check_phase_overdue(phase, today))


def check_milestone_overdue(milestone, today):
    """V8: the checkpoint's target date has passed and it is not ticked.

    V6's counterpart for the other dated thing on a plan. Nothing found a late
    checkpoint before this, which mattered more once the ladder started deriving
    `done` from checkpoints rather than phases: the one object designed to carry
    the decision that a project is finished could sit weeks past its date without
    a word being said about it.

    Skipped while undated -- `target_date` follows the same `""` convention every
    other date here does -- and skipped once achieved, because a checkpoint
    reached late is not a problem to fix. Both are V6's rules, for V6's reasons.
    """
    if milestone.get("achieved"):
        return None
    due = as_optional_date(milestone.get("target_date"))
    if due is None or due >= as_date(today):
        return None

    return PlanWarning(
        rule="V8",
        project_id=milestone.get("project_id"),
        milestone_id=milestone["id"],
        message=(
            f"'{milestone['name']}' was due {due.isoformat()} and is not ticked."
        ),
    )


def check_phase_done_without_deliverables(phase, deliverables):
    """V7: the phase is done but never named what it delivered.

    Closing a phase is what completes a project now that `done` is derived, so
    this is the nudge that keeps the plan worth reading: a phase closed with
    nothing under it records no outcome at all.

    It reads deliverable **presence** and deliberately not the `done` tick.
    Presence is a planning fact -- the same fact `project_stage` reads -- while
    the tick is progress, and rule 4 keeps the tick from firing any rule. A
    phase closed with everything under it still unticked is fine here.
    """
    if phase.get("status") != "done":
        return None
    if deliverables:
        return None

    return PlanWarning(
        rule="V7",
        phase_id=phase["id"],
        message=(
            f"'{phase['name']}' is marked done but names no deliverables."
        ),
    )


# --- Project-level summaries ------------------------------------------------

# These answer "how is this going?" rather than "is this wrong?", so they are
# not rules and never produce a PlanWarning. The map view reads them.


def project_progress(phases):
    """Finished phases against the total. A project with no phases is 0 of 0."""
    return {
        "done": sum(1 for phase in phases if phase.get("status") == "done"),
        "total": len(phases),
    }


def phase_challenges(phases):
    """The phases that raised a challenge, in order, for the charts to draw.

    Display only (PROMPT.md amendment 10): no rule, stage or date reads it. A
    finished phase's challenge still counts -- clearing it is the person's job.
    """
    return [
        {"phase_id": phase["id"], "name": phase["name"],
         "challenge": phase["challenge"].strip()}
        for phase in phases
        if (phase.get("challenge") or "").strip()
    ]


def deliverable_progress(deliverables):
    """Ticked deliverables against the total. A project naming none is 0 of 0.

    Display only, and that is the whole contract: the tick fires no rule, never
    sets `phase.status` and never moves a date (rule 4). This reads it so a chart
    can *show* how much of a project is finished, the same way `fortnight_lane`
    carries `done` -- so it can be shown, never so anything can be derived from
    it. Nothing in this module calls it, and the stage ladder still does not.

    0 of 0 is returned as it is rather than as a fraction, because there is no
    honest one: a project naming no deliverables is neither started nor complete.
    Every caller has to decide what to draw for it, which is the same 0-of-0 trap
    `milestones_all_achieved` guards and the reason deriving `done` from these
    ticks was declined.
    """
    return {
        "done": sum(1 for item in deliverables if item.get("done")),
        "total": len(deliverables),
    }


def completion_fraction(phases, deliverables_by_phase):
    """How far through a project is: phases are the 100%, deliverables split their own.

    **The plan is the frame and the ticks are the detail inside it.** Every phase
    owns an equal share of the project, and a phase's share is filled by the
    deliverables named *under that phase*. So a project is 1/3 done when one of
    its three phases is delivered, however many deliverables anybody wrote.

    Two flatter models were measured against the real file first and both were
    worse. Averaging the two ratios, or pooling every phase and deliverable into
    one bucket, let **granularity become weight**: a phase carrying 11
    deliverables outvoted a phase carrying 2, which is a fact about who wrote a
    longer checklist rather than about the project. Worse, on `Transaction Graph
    Fix` -- 2 of 2 deliverables ticked, but they sat under 1 of its 3 phases --
    both read about 60-67%, because "everything written down is ticked" was being
    read as "the project is nearly done". This reads 33%, which is what is true.

    Three rules, each a decision rather than an accident:

    - **A phase marked `done` counts as complete, whatever its ticks say.**
      Closing a phase is an explicit act, and it is the only way a phase whose
      deliverables went stale can ever finish. Checked first for that reason.
    - **A phase naming no deliverables falls back to its status**, so it is
      0 or 1 and nothing in between. 17 of the real file's 39 phases are in this
      state, which is the honest cost of the model: those phases carry no
      evidence, so a project made of them cannot climb until somebody either
      names work under them or closes them.
    - **`in_progress` counts 0**, like `planned`. It says work has started, not
      how much is finished, and turning "started" into a half would be the tool
      inventing a number. (It is no longer the unused value the notes once
      recorded -- one phase on the real file carries it.)

    Returns `None` for a project with no phases: with no frame there is no
    fraction, the same 0-of-0 refusal `deliverable_progress` makes. Every caller
    decides what to draw for that; nothing may treat it as zero.

    Shares are equal per phase rather than weighted by `effort_points`. V1 fires
    on every phase in the real file (FR-19), so the points and the durations
    already disagree everywhere -- weighting the one number read at a glance by
    the field the rules distrust would import that argument into it.
    """
    if not phases:
        return None

    shares = []
    for phase in phases:
        if phase.get("status") == "done":
            shares.append(1.0)
            continue
        named = deliverables_by_phase.get(phase["id"], [])
        shares.append(
            sum(1 for item in named if item.get("done")) / len(named)
            if named else 0.0)
    return sum(shares) / len(shares)


def project_effort_points(phases):
    """Top-down points across a project. The phase estimate is the only estimate
    there is -- deliverables carry no points of their own."""
    return sum(int(phase.get("effort_points") or 0) for phase in phases)


STAGE_IDEA = "idea"
STAGE_PLANNING = "planning"
STAGE_PLANNED = "planned"
STAGE_DATED = "dated"
STAGE_ACTIVE = "active"
STAGE_OVERDUE = "overdue"
STAGE_DONE = "done"
# Every checkpoint reached, waiting for a person to say it is finished. Sits
# where the derived `done` sat in the ladder, so it is never read as overdue.
# PROMPT.md amendment 18.
STAGE_READY = "ready"

def milestones_all_achieved(milestones):
    """True when a project has checkpoints and every one of them is ticked.

    The `and milestones` is the whole guard: `all()` over an empty list is True,
    so a project with no checkpoints would otherwise be vacuously complete -- the
    same 0-of-0 trap that ruled out deriving `done` from deliverable ticks.

    Nothing else in the module reads `achieved`, and nothing repairs it.
    """
    return bool(milestones) and all(
        milestone.get("achieved") for milestone in milestones)


def phases_left_open(phases, milestones, deliverables_by_phase):
    """The phases still open in a project whose every checkpoint is reached.

    **A readout for one moment, not a rule.** `project_stage` reads `ready` off
    the checkpoints alone (it read `done` before amendment 18), so a project can
    reach every checkpoint with phases still `planned` or `in_progress`. That is correct and stays correct -- this only
    lists them, so the tick that finished the project can offer to close them
    too. Nothing here writes, and nothing derives from the answer: the offer is a
    list of tickboxes and a button someone presses (non-negotiable 5).

    Empty unless `milestones_all_achieved`, which carries the 0-of-0 guard. A
    phase is left open whatever its reason -- forgotten, tail work still running,
    or descoped -- and telling those apart is the person's call, so each comes
    back on its own and the offer lets them untick any.

    `unnamed` marks a phase with no deliverables: closing it raises V7, and the
    offer says so before rather than after. The order is the order given -- the
    plan's own sequence.
    """
    if not milestones_all_achieved(milestones):
        return []
    return [
        {"id": phase["id"], "name": phase["name"],
         "status": phase.get("status"),
         "unnamed": not deliverables_by_phase.get(phase["id"])}
        for phase in phases if phase.get("status") != "done"
    ]


def last_open_milestone_date(milestones):
    """The furthest target date still being aimed at, or None.

    Unticked and dated only: a reached checkpoint is behind the plan whatever
    its date says, and an undated one names no runway at all. Derived, never
    stored, and nothing here repairs anything.
    """
    dates = []
    for milestone in milestones:
        if milestone.get("achieved"):
            continue
        target = as_optional_date(milestone.get("target_date"))
        if target is not None:
            dates.append(target)
    return max(dates) if dates else None


def project_stage(project, phases, deliverables, milestones, today):
    """Where a project stands, derived from its own plan and the calendar.

    This replaced `project_readiness` and the four-step ladder behind it. That
    one measured plan completeness in absolute terms and, on a real dataset,
    answered `planning` for six of the seven projects it rendered on -- including
    every project that was actually running, because one phase with nothing named
    under it outranked every date on the plan. Two axes that disagreed about the
    same project turned out to be one axis asked badly.

    What the stored `project['stage']` column still decides, and all it decides:

    - `idea`   -- nobody has committed. Beats everything below it, so an idea
                  that somehow acquired dates still reads as an idea; the
                  portfolio filters on the stored value and the two must agree.
    - `done`   -- how a project ends, and it wins outright. Since amendment 18
                  it is reached only by a write that says how: finished, with a
                  line on what was delivered, or closed without finishing, with a
                  cause and a sentence (`project.end_kind`). A `done` from before
                  that carries no words and reads plain "Done".

    Everything else is derived here, first match wins:

    - `ready`    -- every milestone achieved, and there is at least one. See
                    `milestones_all_achieved` for why the count matters. This
                    read `done` until amendment 18: finishing is now a write, like
                    promotion, and `ready` is the prompt to make it. Never
                    `done` by inference.
    - `overdue`  -- fully dated, and either the runway has run out with phases
                    still open, or a checkpoint is past its target date and
                    unticked. The one alarm in the vocabulary.
                    `check_phase_overdue` and `check_milestone_overdue` find the
                    same two problems a level down and much earlier.
    - `active`   -- fully dated and today falls inside the runway.
    - `dated`    -- fully dated, not started yet.
    - `planning` -- no phases, nothing named under any of them, or no checkpoint
                    to aim at.
    - `planned`  -- work named and at least one checkpoint set, waiting only for
                    dates.

    **`done` derives from milestones, and it used to derive from every phase
    carrying `status='done'`.** That route was unreachable in practice: on the
    real file `in_progress` had never been used once and 29 of 30 phases sat at
    the untouched default, so no project could finish itself and the only exit
    was the manual close -- a hatch built for *cancelled* work. Deriving from
    dates instead would have silenced V6, the only rule that has found real late
    work, and deriving from deliverable ticks would have broken rule 4, which
    keeps those casual on purpose. A milestone is the one object here designed to
    carry the decision, so it is the one that carries it.

    `phase.status` is therefore no longer read here at all. It keeps exactly one
    job -- feeding V6 and V7 -- which is worth knowing before changing either.

    **Dates outrank the planning gate deliberately.** Checking for checkpoints
    first reads a project that is dated and running as `planning` merely because
    nobody wrote one down, which is the exact inversion the `draft_complete`
    ordering existed to prevent. Once work is on the calendar the calendar speaks
    for it; checkpoint presence only ever decides between `planning` and
    `planned`, where the distinction is the whole question.

    **A late checkpoint only reads `overdue` on a project that is fully dated**,
    because the check sits inside that branch rather than above it. Above it, a
    plan still being drafted would jump straight to the alarm on the strength of
    one date somebody typed early, and `planning` and `planned` would become
    unreachable for it. Below it, the rung keeps meaning "this project is on the
    calendar and something on it has slipped". A checkpoint blown on a plan with
    no dates is not lost either way -- V8 reports it, and `/api/late` lists it
    whatever rung the project reads.

    **The runway is the span stretched to the last open checkpoint**, which is
    the only place the two disagree. A project whose one phase ended on Monday
    with its checkpoint falling on Friday read `overdue` on Wednesday: the phases
    had run out, but the thing the plan was pointed at was two days away and the
    bell said nothing, because V6 skips a phase somebody had already closed. A
    checkpoint still ahead is runway, so it counts as runway here. Ticked and
    undated ones do not -- see `last_open_milestone_date`.

    `project_span` itself is unchanged, and that is the point: it also feeds V2
    and the layout, where "the dates this project occupies" is the right
    question and a checkpoint is not one of them.

    A deliverable's `done` tick is not read here, only its presence -- see rule 4
    and `check_phase_done_without_deliverables`. `deliverables` is a flat list of
    the project's own; only `phase_id` is used. `milestones` is a flat list too.
    Nothing is stored, nothing is repaired.
    """
    stored = project.get("stage")
    if stored == "done":
        return STAGE_DONE
    if stored == "idea":
        return STAGE_IDEA

    if milestones_all_achieved(milestones):
        return STAGE_READY

    if phases and is_scheduled(project) and all(is_scheduled(p) for p in phases):
        start, end = project_span(project, phases)
        if start is not None and end is not None:
            today = as_date(today)
            # A checkpoint still ahead is runway the phases do not name, so the
            # rung reads to the later of the two. `project_span` is left alone
            # deliberately: it also feeds V2 and the layout, and neither asked
            # for this.
            horizon = last_open_milestone_date(milestones)
            if horizon is not None and horizon > end:
                end = horizon
            if end < today:
                return STAGE_OVERDUE
            # A checkpoint past its date is the same alarm as running out of
            # runway, so it reads the same rung -- and a project can have one
            # blown checkpoint behind it and another still ahead. V8 is called
            # rather than re-derived, which keeps one definition of late and
            # answers the boundary cases -- ticked, undated, due today -- once.
            if any(check_milestone_overdue(m, today) for m in milestones):
                return STAGE_OVERDUE
            if start <= today:
                return STAGE_ACTIVE
            return STAGE_DATED

    if not phases:
        return STAGE_PLANNING

    covered = {deliverable["phase_id"] for deliverable in deliverables}
    if not any(phase["id"] in covered for phase in phases):
        return STAGE_PLANNING

    # A plan with nothing to aim at is still being drafted. This replaced the
    # `draft_complete` switch, which asked the same question and had to be
    # answered twice: once by shaping the plan and again by flipping a toggle
    # that could then go stale. A checkpoint is evidence rather than a promise.
    if not milestones:
        return STAGE_PLANNING
    return STAGE_PLANNED


def stage_next_steps(project, phases, deliverables, milestones):
    """The four steps from `planning` to `active`, each marked met or not.

    Guidance for the project view, not a rule: no V number, no `PlanWarning`.
    The steps follow the intended path -- phase, deliverable, checkpoint, dates
    -- but only the dates gate `active`; `project_stage` lets a fully dated plan
    skip the other three, which is why `dates` is listed rather than implied.
    Presence only, like `project_stage`: no tick and no `achieved` is read.
    """
    covered = {deliverable["phase_id"] for deliverable in deliverables}
    undated = sum(1 for phase in phases if not is_scheduled(phase))
    return [
        {"key": "phase", "met": bool(phases)},
        {"key": "deliverable",
         "met": any(phase["id"] in covered for phase in phases)},
        {"key": "checkpoint", "met": bool(milestones)},
        {"key": "dates",
         "met": bool(phases) and is_scheduled(project) and undated == 0,
         "project_start": is_scheduled(project),
         "undated_phases": undated},
    ]


def next_phase_boundary(phases, today):
    """The next phase boundary falling on or after `today`, or None.

    Starts and ends both count: the next thing to happen to a project is either
    work beginning or work landing. Unscheduled phases have no boundary at all
    and are skipped, so a fully unscheduled project returns None.

    Named `next_milestone` until milestones became a real entity with a table of
    their own. This never was one: it derives a date off the phases and nothing
    stores it, where a milestone is a checkpoint you write down and tick.
    """
    today = as_date(today)
    upcoming = []

    for phase in phases:
        start = as_optional_date(phase.get("start_date"))
        if start is None:
            continue
        for boundary in (start, phase_end_date(phase)):
            if boundary is not None and boundary >= today:
                upcoming.append(boundary)

    return min(upcoming).isoformat() if upcoming else None


# --- Whole-plan entry point -------------------------------------------------


def validate_plan(project, phases, settings=None, deliverables_by_phase=None,
                  today=None, milestones=None):
    """Run V1, V4, V6, V7 and V8 across one project and return every warning.

    V2 is not here: it compares two projects, so it needs the whole portfolio
    and lives in `validate_portfolio`. V3 is excluded too -- a cycle blocks the
    edit that would create it, so it is checked by `find_dependency_cycle` at
    write time rather than being reported as an ignorable warning.

    `today`, `deliverables_by_phase` and `milestones` are the inputs the three
    newer rules need, and each defaults to None, which **skips that rule** rather
    than inventing the input. This module stays pure: reading the clock here
    would make every test of it depend on the day it runs, so the caller supplies
    the date the same way `next_phase_boundary` has always required it.

    V8 runs outside the phase loop because a checkpoint hangs off the project and
    not off a phase -- which is also why its warning names `milestone_id` and
    leaves `phase_id` empty.
    """
    settings = {**DEFAULT_SETTINGS, **(settings or {})}
    velocity = effective_velocity(project, settings)
    warnings = []

    for phase in phases:
        mismatch = check_effort_duration_mismatch(phase, velocity, settings)
        if mismatch:
            warnings.append(mismatch)

        outside = check_phase_within_project(phase, project)
        if outside:
            warnings.append(outside)

        if today is not None:
            late = check_phase_overdue(phase, today)
            if late:
                warnings.append(late)

        if deliverables_by_phase is not None:
            empty = check_phase_done_without_deliverables(
                phase, deliverables_by_phase.get(phase["id"], [])
            )
            if empty:
                warnings.append(empty)

    if milestones is not None and today is not None:
        for milestone in milestones:
            late = check_milestone_overdue(milestone, today)
            if late:
                warnings.append(late)

    return warnings


def validate_portfolio(projects, phases_by_project, dependencies):
    """Run V2 across every project dependency and return the warnings found.

    `phases_by_project` maps a project id to its phases; a project with none is
    allowed and simply has no derived end. Dependencies naming a project that no
    longer exists are skipped rather than raising -- the same leniency reads
    apply everywhere else.
    """
    by_id = {project["id"]: project for project in projects}
    warnings = []

    for dep in dependencies:
        predecessor = by_id.get(dep["predecessor_project_id"])
        successor = by_id.get(dep["successor_project_id"])
        if not predecessor or not successor:
            continue
        violation = check_project_dependency_order(
            predecessor, phases_by_project.get(predecessor["id"], []),
            successor, phases_by_project.get(successor["id"], []),
        )
        if violation:
            warnings.append(violation)

    return warnings


def days_late(due, today):
    """Whole days since `due` passed. Zero while it is today or still ahead.

    Derived here rather than in the browser for the reason every other derived
    date is: two implementations of "how late" would be free to disagree, and
    this one is read next to the message the rule already wrote.
    """
    if due is None:
        return 0
    return max((as_date(today) - as_date(due)).days, 0)


def overdue_items(projects, phases_by_project, milestones_by_project, today):
    """Everything past its date across the whole dataset, grouped by project.

    **V6 and V8 only.** This is not a portfolio-wide warning list -- that was
    built, removed at the requester's instruction, and is FR-2. It answers one
    question, *what is past its date*, which is the question a rule about whether
    an estimate hangs together cannot help with and would only bury: V1 fires on
    every phase in the real dataset (FR-19).

    It **calls the two rules rather than re-deriving them**, so there is exactly
    one definition of late and the boundary cases -- a done phase, a ticked or
    undated checkpoint, something due today -- are answered once.

    Reads whatever it is given: `projects` decides what is looked at at all, so
    handing it the schedulable set is what keeps ideas out. Groups with nothing
    late are dropped rather than sent empty.

    Worst first, within a group and between them, because the panel is read from
    the top and the oldest slip is the one to open. Nothing is stored, nothing is
    repaired, and nothing here knows who is reading it.
    """
    groups = []
    for project in projects:
        items = []

        for phase in phases_by_project.get(project["id"], []):
            late = check_phase_overdue(phase, today)
            if late:
                items.append({**late.as_dict(),
                              "days_late": days_late(phase_end_date(phase), today)})

        for milestone in milestones_by_project.get(project["id"], []):
            late = check_milestone_overdue(milestone, today)
            if late:
                due = as_optional_date(milestone.get("target_date"))
                items.append({**late.as_dict(),
                              "days_late": days_late(due, today)})

        if not items:
            continue
        items.sort(key=lambda item: -item["days_late"])
        groups.append({
            "project_id": project["id"],
            "name": project["name"],
            # Whatever the caller derived, if it derived one. The panel draws the
            # project's dot beside its name and this is the same rung the sidebar
            # shows; absent, the dot is simply not drawn. The tally travels with
            # it for the same reason: a project can have reached every checkpoint
            # and still have a phase past its end, and the dot has to say which
            # kind of `done` that is.
            "derived_stage": project.get("derived_stage", ""),
            "milestones_reached": project.get("milestones_reached", 0),
            "milestones_total": project.get("milestones_total", 0),
            "items": items,
        })

    groups.sort(key=lambda group: -group["items"][0]["days_late"])
    return groups


def phases_ready_to_close(projects, phases_by_project, deliverables_by_phase):
    """Phases with every deliverable ticked that nobody has marked done yet.

    **A readout, not a rule, and that distinction is the whole design.** Rule 4
    forbids the tick from firing a rule or setting a stored value, so this
    returns no `PlanWarning`, writes nothing, and repairs nothing. It reports a
    phase whose ticks and whose status disagree; closing the phase stays the
    explicit act non-negotiable 5 asks for. Someone still presses the button.

    `overdue_items` is the genus -- derived on read, the same answer for every
    open page, nothing stored and nothing keyed by a person -- which is what
    keeps the alert a readout under non-negotiable 7. Both ride `/api/late`.

    Two skips, each a decision:

    - **A phase naming no deliverables is never ready.** 0 of 0 is not complete,
      the same 0-of-0 refusal `deliverable_progress` and `completion_fraction`
      make. Its absence is what V7 is for.
    - **A phase already `done` is skipped**, whatever its ticks say. It has no
      button left to press, and reopening one is not this function's business.

    Takes no `today`: nothing here is dated. Groups with nothing ready are
    dropped rather than sent empty, and the order is the order the phases were
    given -- the plan's own sequence. There is no date to sort by and inventing
    one would be inventing urgency.
    """
    groups = []
    for project in projects:
        items = []

        for phase in phases_by_project.get(project["id"], []):
            if phase.get("status") == "done":
                continue
            named = deliverables_by_phase.get(phase["id"], [])
            if not named:
                continue
            ticked = sum(1 for item in named if item.get("done"))
            if ticked < len(named):
                continue
            items.append({
                "phase_id": phase["id"],
                "name": phase["name"],
                "done": ticked,
                "total": len(named),
                "message": (
                    f"'{phase['name']}' has all {len(named)} deliverable"
                    f"{'' if len(named) == 1 else 's'} ticked"
                    " and is not marked done."
                ),
            })

        if not items:
            continue
        groups.append({
            "project_id": project["id"],
            "name": project["name"],
            # The same three the overdue groups carry, so one panel draws one
            # kind of group header rather than two that can drift apart.
            "derived_stage": project.get("derived_stage", ""),
            "milestones_reached": project.get("milestones_reached", 0),
            "milestones_total": project.get("milestones_total", 0),
            "items": items,
        })

    return groups


# --- The fortnight slice ----------------------------------------------------

# A *slice* is one fortnight of the roadmap, cut out and flattened for reading:
# every scheduled phase touching a 14-day window, one lane each, with the
# following week carried along as a greyed lead-out so you can see what lands
# next. Deliverables ride under their phase by name, because they carry no
# dates and cannot be placed on a time axis at all.
#
# Two invariants live here specifically:
#
#   1. Nothing in this section writes a date, and nothing derived here is
#      stored -- the slice is rebuilt on every read.
#   2. No pro-rated points, anywhere. A lane carries `effort_points` whole; the
#      part of it that falls inside the window is the bar's width and nothing
#      else. A windowed points sum would be a points-per-day constant in
#      disguise, which the capacity design forbids outright.
#
# The functions are pure like the rest of the module: `today` arrives as an
# argument, and it is the caller that decides which projects to hand over.

FORTNIGHT_DAYS = 14
LEAD_OUT_DAYS = 7

BAND_OVERDUE = "overdue"
BAND_WINDOW = "window"
BAND_LEAD_OUT = "lead_out"

# Left to right on the strip: what has already slipped, what is in hand, what
# is coming. Lanes sort in this order.
BAND_ORDER = (BAND_OVERDUE, BAND_WINDOW, BAND_LEAD_OUT)


def fortnight_window(start, days=FORTNIGHT_DAYS, lead_out=LEAD_OUT_DAYS,
                     today=None):
    """The fortnight a slice covers, snapped back to the Monday of its week.

    `end` is **inclusive** -- the last day of the fortnight, not the day after
    it. The lead-out is the week that follows, drawn greyed, so the strip is
    `days + lead_out` columns wide even though the fortnight is `days` long.

    The requested start is echoed alongside the snapped one so the view can say
    that it snapped rather than silently moving what you clicked. Reading is
    strict here, unlike `as_optional_date`: a window is the frame everything
    else is measured against, and a frame that quietly failed to parse would
    hand back a slice of the wrong fortnight instead of an error.

    `today` is echoed back only when it falls **inside the drawn strip**, which
    includes the lead-out: the marker exists so the view can draw a today line,
    and a line that vanished as today crossed into the greyed week would leave
    the strip showing today with nothing on it. Outside the strip it is None
    and no line is drawn. Passing no `today` at all is the same thing -- the
    module never reads the clock itself.
    """
    requested = as_date(start)
    monday = requested - timedelta(days=requested.weekday())
    end = monday + timedelta(days=days - 1)
    marker = as_optional_date(today)
    lead_out_end = end + timedelta(days=lead_out)

    if marker is not None and not monday <= marker <= lead_out_end:
        marker = None

    return {
        "requested_start": requested.isoformat(),
        "start": monday.isoformat(),
        "end": end.isoformat(),
        "lead_out_start": (end + timedelta(days=1)).isoformat(),
        "lead_out_end": lead_out_end.isoformat(),
        "days": days,
        "today": marker.isoformat() if marker else None,
    }


def window_bounds(window):
    """A window's four dates as `date` objects, in strip order.

    `(start, end, lead_out_start, lead_out_end)`. The window travels as ISO
    strings because it is part of an API payload; everything that measures
    against it wants dates.
    """
    return (
        as_date(window["start"]),
        as_date(window["end"]),
        as_date(window["lead_out_start"]),
        as_date(window["lead_out_end"]),
    )


def phase_band(phase, window):
    """Which band of the slice a phase belongs to, or None if it is not in it.

    - `overdue`   -- ended before the window opened and is not done. This is
                     **window-relative, not clock-relative**, so it needs no
                     `today` and the function stays pure. `fortnight_slice`
                     bounds it further; see there.
    - `window`    -- overlaps the fortnight at all, inclusive of both edges.
    - `lead_out`  -- begins in the week after the fortnight.

    An unscheduled phase is in no band: it has no position on a time axis, and
    inventing one is what the staging tray exists to avoid.

    A phase end is the day work stops rather than the last day of work, so a
    phase ending exactly on `window.start` is neither overdue nor absent -- it
    lands in `window` and draws at the very left edge. Following the band rules
    literally is deliberate: the two tests either side of that boundary are
    `end < start` and `start <= end`, which between them leave no phase without
    a band.
    """
    start = as_optional_date(phase.get("start_date"))
    if start is None:
        return None

    window_start, window_end, lead_out_start, lead_out_end = window_bounds(window)
    end = phase_end_date(phase)

    if end is not None and end < window_start:
        if phase.get("status") == "done":
            return None
        return BAND_OVERDUE
    if start <= window_end:
        return BAND_WINDOW
    if lead_out_start <= start <= lead_out_end:
        return BAND_LEAD_OUT
    return None


def fortnight_lane(project, phase, band, deliverables, window):
    """One phase, flattened into everything the strip needs to draw it.

    Both clip flags are measured against the **drawn strip**, which runs from
    the window start to the end of the lead-out: they tell the renderer that a
    bar runs off an edge and needs a marker, and the edges it can run off are
    the ones on screen. A phase that merely crosses from the fortnight into the
    lead-out is not clipped -- both parts of it are drawn.

    `effort_points` and `duration_weeks` come through whole and unscaled, per
    invariant 2. Deliverables come through as name and tick only; the tick is
    carried so it can be shown, never so anything can be derived from it.
    """
    strip_start, _, _, strip_end = window_bounds(window)
    start = as_optional_date(phase.get("start_date"))
    end = phase_end_date(phase)

    return {
        "project_id": project["id"],
        "project_name": project.get("name"),
        "track": project.get("track"),
        "phase_id": phase["id"],
        "phase_name": phase.get("name"),
        "start_date": start.isoformat() if start else UNSCHEDULED,
        "end_date": end.isoformat() if end else UNSCHEDULED,
        "effort_points": phase.get("effort_points"),
        "duration_weeks": phase.get("duration_weeks"),
        "status": phase.get("status"),
        "band": band,
        "clipped_start": start is not None and start < strip_start,
        "clipped_end": end is not None and end > strip_end,
        "deliverables": [
            {
                "id": deliverable["id"],
                "name": deliverable.get("name"),
                "done": deliverable.get("done", 0),
            }
            for deliverable in deliverables
        ],
    }


def fortnight_slice(projects, phases_by_project, deliverables_by_phase, window):
    """Every phase in the window, as lanes, in the order the strip draws them.

    Lanes sort by band first, then by the order `projects` arrives in, then by
    the order each project's phases arrive in. Both orders are the caller's --
    `db.list_projects` and `db.list_phases` already impose the ones the
    portfolio swimlanes and the map slots share, and re-deriving them here
    would give the fortnight a fourth opinion about project order.

    Ideas are skipped. They are every stored stage `SCHEDULABLE_STAGES` leaves
    out, and the same reasoning applies twice over: nobody has committed, and
    the drawer opens off a portfolio chart that never drew them.

    **An overdue phase only appears if its project has other work in this
    window or lead-out.** Without that bound a phase that ended two years ago
    would surface in every fortnight forever. The slice answers "is this
    fortnight's work ok", not "what is late across the dataset" -- V6 already
    answers the second, globally and much earlier.
    """
    lanes = []

    for project in projects:
        if project.get("stage") == STAGE_IDEA:
            continue

        banded = []
        for phase in phases_by_project.get(project["id"], []):
            band = phase_band(phase, window)
            if band is not None:
                banded.append((band, phase))

        if not any(band != BAND_OVERDUE for band, _ in banded):
            continue

        for band, phase in banded:
            lanes.append(fortnight_lane(
                project, phase, band,
                deliverables_by_phase.get(phase["id"], []), window,
            ))

    # Stable, so project and phase order survive inside each band.
    lanes.sort(key=lambda lane: BAND_ORDER.index(lane["band"]))
    return lanes


def milestone_band(milestone, window):
    """Which band of the slice a checkpoint falls in, or None if it is outside.

    Only `window` and `lead_out`, deliberately: unlike a phase there is no
    `overdue` band here. A checkpoint that slipped is what `GET /api/late`
    answers, globally and much earlier, and a slice that also reported it would
    carry the same miss in two places with two different bounds on it.

    An undated checkpoint is in no band, for the same reason an unscheduled
    phase is in none: it has no position on a time axis.
    """
    due = as_optional_date(milestone.get("target_date"))
    if due is None:
        return None

    window_start, window_end, lead_out_start, lead_out_end = window_bounds(window)
    if window_start <= due <= window_end:
        return BAND_WINDOW
    if lead_out_start <= due <= lead_out_end:
        return BAND_LEAD_OUT
    return None


def fortnight_milestones(projects, milestones_by_project, window):
    """Every checkpoint dated in the window or its lead-out, soonest first.

    A checkpoint is dated, so it is in scope on its own date -- **its project
    does not need a phase in this fortnight.** That is the one place this parts
    company with `fortnight_slice`, which bounds a lane to a project with work
    in the window: a lane inherits its position from a phase, and a checkpoint
    carries its own.

    Ideas are skipped, the same skip and the same reasoning as the slice:
    nobody has committed to them.

    Sorted by band then date so the panel reads as a countdown; ties keep the
    order `projects` arrives in, which is `db.list_projects`' order and the one
    every other view already shares.
    """
    dated = []

    for order, project in enumerate(projects):
        if project.get("stage") == STAGE_IDEA:
            continue

        for milestone in milestones_by_project.get(project["id"], []):
            band = milestone_band(milestone, window)
            if band is None:
                continue
            dated.append({
                "id": milestone["id"],
                "name": milestone.get("name"),
                "target_date": milestone.get("target_date"),
                "achieved": milestone.get("achieved", 0),
                "project_id": project["id"],
                "project_name": project.get("name"),
                "band": band,
                "_order": order,
            })

    dated.sort(key=lambda one: (
        BAND_ORDER.index(one["band"]), one["target_date"], one["_order"]))
    for one in dated:
        del one["_order"]
    return dated


# --- track paths ------------------------------------------------------------
#
# A track is one free-text column on the project, and the map derives its rings
# by splitting that string: "Source Expansion / New Metrics" is a level inside a
# level. There is no track table, so a level exists exactly as long as some
# project names it -- which is what makes inserting or removing one a rewrite of
# other rows rather than an edit to a row of its own.
#
# The frontend splits the same way (`trackPath` in app.js). Duplicated on
# purpose: the server has to be the one that decides which rows move, and a
# retrack posted by anything other than the page must land the same way.
#
# Matching is **case- and spelling-exact on each segment**, because that is what
# the map groups on: "Source expansion" and "Source Expansion" are two rings, so
# a retrack that folded them would move rows nobody pointed at. Only the spacing
# around a separator is normalised, exactly as the picker normalises it on entry.

TRACK_SEPARATOR = "/"
TRACK_JOIN = f" {TRACK_SEPARATOR} "


def track_path(raw):
    """Split a stored track into its levels, dropping empty segments."""
    return [part.strip() for part in str(raw or "").split(TRACK_SEPARATOR)
            if part.strip()]


def track_value(path):
    """Join levels back into the one spelling the map groups on."""
    return TRACK_JOIN.join(path)


def is_track_segment(name):
    """Whether `name` can be one level: non-empty and holding no separator."""
    return bool(str(name or "").strip()) and TRACK_SEPARATOR not in str(name)


def track_holds(path, target):
    """Whether `path` is `target` itself or sits somewhere inside it."""
    return bool(target) and path[:len(target)] == target


def insert_above(path, target, name):
    """`path` with `name` slotted in as the new parent of `target`'s last level.

    Insert-above rather than insert-below: a level with nothing under it cannot
    be drawn at all, since the map only knows a level a project names. So the
    new one arrives already holding the subtree it was pointed at.
    """
    if not track_holds(path, target):
        return list(path)
    cut = len(target) - 1
    return path[:cut] + [name] + path[cut:]


def remove_level(path, target):
    """`path` with `target`'s own last level taken out, children rising a level.

    Removing the only level a project had leaves it untracked -- an honest
    result rather than a refusal, and the count is the caller's to show before
    anyone agrees to it.
    """
    if not track_holds(path, target):
        return list(path)
    cut = len(target) - 1
    return path[:cut] + path[cut + 1:]


def retrack(projects, target, name=None):
    """Every project whose stored track moves, as dicts of id, name, from, to.

    `name` inserts a level above `target`; leaving it out removes `target`.
    Rows that would end up spelt exactly as they are stored are left out, so an
    empty list means nothing actually moved.
    """
    target = track_path(track_value(target))
    moves = []
    for project in projects:
        stored = project.get("track", "")
        path = track_path(stored)
        if not track_holds(path, target):
            continue
        moved = (insert_above(path, target, name) if name
                 else remove_level(path, target))
        value = track_value(moved)
        if value == stored:
            continue
        moves.append({
            "id": project["id"],
            "name": project.get("name", ""),
            "from": stored,
            "to": value,
        })
    return moves


# --- what a sprint row's status means ---------------------------------------
#
# The Status column is free text a person types into a markdown table, and
# `templates/sprint.md` suggests a five-step workflow plus `Blocked`. This reads
# it and says nothing else about it: no status is stored anywhere, nothing here
# writes one, and no date or stage moves because of one. It exists so the task
# bell can stop ringing, and so the who-has-what page can group.
#
# **Deliberately not an enum on a column.** Non-negotiable 4 keeps deliverables
# free of intermediate states; this is the same restraint applied one level out.
# The file stays the record, this is a reading of it, and a row whose status is
# something nobody anticipated is open rather than rejected.

TASK_DONE = "done"
TASK_BLOCKED = "blocked"
TASK_OPEN = "open"

# Matched case- and space-insensitively, and only ever as the whole cell: a
# Status cell reading "Blocked on Done-ness" is one person's note, not two
# states. Anything unrecognised -- including empty -- reads as open, which is the
# honest default: nothing in the file said the work was finished.
# `finished` joined on 2026-12-08 (PROMPT.md amendment 16): the team writes it,
# and the year review counts a row only once its Status reads done.
DONE_WORDS = ("done", "complete", "completed", "closed", "shipped", "finished")
BLOCKED_WORDS = ("blocked", "on hold", "waiting", "paused")


def normalised_status(status):
    """A Status cell reduced to lowercase words with single spaces."""
    return " ".join(str(status or "").split()).strip().lower()


def task_state(status):
    """Read a sprint row's Status cell as `done`, `blocked` or `open`."""
    text = normalised_status(status)
    if text in DONE_WORDS:
        return TASK_DONE
    if text in BLOCKED_WORDS:
        return TASK_BLOCKED
    return TASK_OPEN


def task_rings(state):
    """Whether a row in this state should keep the bell ringing.

    Blocked rings with open: blocked work is exactly what somebody needs to be
    reminded of, and treating it as finished would let a stuck row go quiet.
    """
    return state != TASK_DONE


def task_tally(rows):
    """Count rows by state, plus how many of them ring. Pure -- reads no file."""
    tally = {TASK_OPEN: 0, TASK_BLOCKED: 0, TASK_DONE: 0}
    for row in rows:
        state = row.get("state") or TASK_OPEN
        if state in tally:
            tally[state] += 1
    tally["ringing"] = sum(count for state, count in tally.items() if task_rings(state))
    tally["total"] = sum(tally[state] for state in (TASK_OPEN, TASK_BLOCKED, TASK_DONE))
    return tally


# --- commitments: reasons, baselines, actual dates ---------------------------
#
# PROMPT.md amendment 15. Once a project is committed, its dates are a promise,
# and moving one needs a sentence saying why. The baseline is the promise as it
# stood when made; the actual date is when the thing was finished. Every function
# here is pure -- the routes read the rows and today and hand them in.
#
# **Nothing here moves a date.** The reason check refuses a write that lacks a
# sentence (non-negotiable 2's third refusal, amendment 15); the baseline fill
# copies dates that already exist; the actual date is today only when somebody
# ticks something done today. Non-negotiable 1 is untouched.

# The date-bearing fields of each entity. Weeks are on the list because they move
# a phase's end -- but only on a dated phase; on an undated one they move nothing.
DATED_FIELDS = {
    "project": ("start_date",),
    "phase": ("start_date", "duration_weeks"),
    "milestone": ("target_date",),
}


def is_committed(stage):
    """Has somebody promised this work? Every stored stage but `idea` says so.

    `done` counts: a closed project's dates are still the record of what was
    promised, and moving one after the fact is exactly what needs a reason.
    """
    return (stage or "") != STAGE_IDEA


# The day a thing was actually finished. Written by the tick as today; a value
# sent explicitly is somebody saying when it *really* landed, and on a committed
# project that moves the comparison with the promise -- so it needs a reason
# like a planned date does (widened 2026-12-11, at the requester's instruction:
# an unexplained back-date would turn a late delivery into an on-time one).
ACTUAL_FIELDS = {
    "phase": ("delivered_on",),
    "milestone": ("achieved_on",),
}


def reason_needed_for(entity, stage, before, updates, today=None):
    """The date fields of this write that need a reason, in order. Empty if none.

    A field needs one when the project is committed, the write changes it, and
    it moves a date somebody could already see: giving an undated row its first
    date is a decision rather than a change, and so is the weeks of a phase that
    has no start. Clearing a date that was set *is* a change.

    An actual date (`ACTUAL_FIELDS`) is stricter, because the empty value is not
    "not yet decided" but "the tick has not run": any explicit value other than
    `today` -- what the tick itself would write -- needs a reason, and so does
    changing or clearing one already recorded. Without `today`, only changes to
    a recorded value are caught.
    """
    if not is_committed(stage):
        return []
    needed, actual = [], []
    for field in ACTUAL_FIELDS.get(entity, ()):
        if field not in updates or same_stored_value(before.get(field), updates[field]):
            continue
        recorded = str(before.get(field) or "").strip()
        written = as_optional_date(updates[field])
        if recorded or (today is not None and written != as_date(today)):
            actual.append(field)
    for field in DATED_FIELDS.get(entity, ()):
        if field not in updates or same_stored_value(before.get(field), updates[field]):
            continue
        if field == "duration_weeks":
            if not is_scheduled(before):
                continue
        elif not str(before.get(field) or "").strip():
            continue
        needed.append(field)
    return needed + actual


# Leads the reason the server writes on items moved *because* another one was
# -- the "move the later items too?" banner. The edit they followed carries the
# real reason; the followers say which edit they followed, under this mark, so a
# reader that lists slips can count that edit once rather than once per
# follower. The server writes the mark and strips it from anything typed, so a
# person cannot pass a reason off as a follow.
FOLLOWED_MARK = "\u21b3 "


def is_followed_reason(reason):
    return str(reason or "").startswith(FOLLOWED_MARK)


def strip_followed_mark(text):
    """A typed reason with any leading follow mark taken off."""
    text = str(text or "").strip()
    while text.startswith(FOLLOWED_MARK.strip()):
        text = text[len(FOLLOWED_MARK.strip()):].strip()
    return text


def uncommit_needs_reason(stage_before, stage_after):
    """Taking a committed project back to an idea is a change of promise too."""
    return is_committed(stage_before) and not is_committed(stage_after)


def crosses_commitment(stage_before, stage_after):
    """Does this stage write move the project across the commit line, either way?

    Either way, because the baseline is filled on both crossings: on the way in
    it records the promise, and on the way out it pins whatever a project that
    predates baselines had promised, so un-committing, re-dating and
    re-committing cannot launder a slip.
    """
    return is_committed(stage_before) != is_committed(stage_after)


# --- how a project ends (PROMPT.md amendment 18) -----------------------------
#
# The fourth write-time refusal under non-negotiable 2: **a project ended
# without its words.** Like amendment 15's reason it refuses something missing,
# never a date or a judgement -- any summary at all is accepted. Nothing derives
# from `end_*` beyond the stored stage itself and the review's Delivered.

END_FINISHED = "finished"
END_CLOSED = "closed"
END_KINDS = (END_FINISHED, END_CLOSED)
END_FIELDS = ("end_kind", "end_note", "end_cause")
# A summary, not a paragraph -- the requester's limit, shown with a live counter.
END_NOTE_MAX = 200


def _end_after(before, patch):
    """The stage and the three end fields as this write would leave them."""
    stage_before = before.get("stage") or ""
    stage_after = patch.get("stage", stage_before)
    staying = stage_before == STAGE_DONE
    merged = {field: str(patch[field] if field in patch
                         else (before.get(field, "") if staying else "") or "")
              for field in END_FIELDS}
    merged["end_note"] = merged["end_note"].strip()
    merged["end_cause"] = merged["end_cause"].strip()
    merged["end_kind"] = merged["end_kind"].strip()
    return stage_before, stage_after, merged


def _end_changes(before, patch):
    """Does this write end the project, or change how an ended one ended?"""
    stage_before, stage_after, merged = _end_after(before, patch)
    if stage_after != STAGE_DONE:
        return False
    if stage_before != STAGE_DONE:
        return True
    return any(merged[field] != str(before.get(field) or "").strip()
               for field in END_FIELDS if field in patch)


# --- wins (PROMPT.md amendment 22) ------------------------------------------

WIN_SUMMARY_MAX = 500
WIN_SAID_BY_MAX = 120
WIN_IMAGES_MAX = 3
WIN_IMAGE_BYTES = 2 * 1024 * 1024


def web_link(text):
    """Whether `text` is an address a page may link to: http or https, no spaces."""
    return bool(re.fullmatch(r"https?://[^\s<>\"']+", text or "", re.I))


LIVE_NOTE_MAX = 300


def is_live(project):
    """Whether people use this project today, because somebody said so (amendment 24).

    For drawing it in its tab and offering it to a sprint row. **No rule, stage,
    date or warning may read this.**
    """
    return bool(project.get("live_on")) and not project.get("retired_on")


def live_note_problem(entry):
    """Why this log line is refused, or None. Missing or malformed data only."""
    if not entry["text"]:
        return "Write what you learned. Nothing was saved."
    if len(entry["text"]) > LIVE_NOTE_MAX:
        return f"Keep it to {LIVE_NOTE_MAX} characters. Nothing was saved."
    if not _is_day(entry["noted_on"]):
        return "The day is not a date. Nothing was saved."
    if entry["link"] and not web_link(entry["link"]):
        return "The link must start with http:// or https://. Nothing was saved."
    return None


def _is_day(text):
    try:
        return date.fromisoformat(str(text)).isoformat() == text
    except ValueError:
        return False


def came_up(rows):
    """Sprint rows naming one live project, newest first, with what they took.

    `rows` carry `sprint`, `start` (the sprint's first day or ''), `date` as the
    cell has it, `time`, and whatever else the page draws. A row whose date cannot
    be read stands at its sprint's start. `hours` is time already spent on **one
    project**: nothing plans from it, and it is never split by person
    (amendment 24). `untimed` is how many rows had no time this could read.
    """
    items = []
    for row in rows:
        day = row.get("date", "") if _is_day(row.get("date", "")) else ""
        items.append({**row, "day": day, "hours": parse_hours(row.get("time"))})
    items.sort(key=lambda one: (one["day"] or one.get("start") or "", one["sprint"],
                                one.get("row", 0)), reverse=True)
    timed = [one["hours"] for one in items if one["hours"] is not None]
    return {"items": items, "count": len(items), "hours": _tidy(sum(timed)),
            "untimed": len(items) - len(timed)}


def win_problem(entry):
    """Why this win is refused, or None. Missing or malformed data only.

    Who said it may be empty: that is a win of the team's own.
    """
    if not entry["summary"]:
        return "Write what happened. Nothing was saved."
    if len(entry["summary"]) > WIN_SUMMARY_MAX:
        return f"Keep the win to {WIN_SUMMARY_MAX} characters. Nothing was saved."
    if len(entry["said_by"]) > WIN_SAID_BY_MAX:
        return f"Keep who said it to {WIN_SAID_BY_MAX} characters. Nothing was saved."
    try:
        date.fromisoformat(entry["won_on"])
    except ValueError:
        return "Pick the day it happened. Nothing was saved."
    if entry["link"] and not web_link(entry["link"]):
        return "The link must start with http:// or https://. Nothing was saved."
    return None


def image_type(data):
    """The content type of an image by its first bytes, or None.

    Read from the bytes and never from what the upload claims: the file is served
    back to everybody's browser, and one that is really HTML or SVG would run
    there as this app.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def end_problem(before, patch):
    """Why this project write is refused as a project ended without its words, or None.

    `before` is the stored project, `patch` the fields being written. Checked
    only when the write puts the project into `done`, or changes how a `done`
    project ended; a write that leaves `done` alone, or leaves it entirely, has
    nothing to say here. A legacy `done` with no words stays as it is until
    somebody writes to its end fields.

    - **finished** needs a line on what was delivered, trimmed, at most
      `END_NOTE_MAX` characters.
    - **closed** needs a cause (amendment 17's list, or any word the team
      added) and a sentence, the same limit.
    """
    if not _end_changes(before, patch):
        return None
    _, _, merged = _end_after(before, patch)
    kind, note, cause = merged["end_kind"], merged["end_note"], merged["end_cause"]
    if kind not in END_KINDS:
        return ("Say how the project ended: finished, with a line on what was "
                "delivered, or closed without finishing, with a cause and a "
                "sentence. Nothing was saved.")
    if kind == END_CLOSED and not cause:
        return "Pick a cause for closing it without finishing. Nothing was saved."
    if not note:
        if kind == END_FINISHED:
            return "Write a line on what was delivered. Nothing was saved."
        return "Write a sentence on why it closed without finishing. Nothing was saved."
    if len(note) > END_NOTE_MAX:
        return (f"Keep it to {END_NOTE_MAX} characters -- a summary, not a "
                f"paragraph. Nothing was saved.")
    return None


def end_writes(before, patch):
    """The end fields this write stores, as a dict to merge into the patch.

    Leaving `done` clears all three in the same write. Entering it, or changing
    how it ended, stores the kind, the trimmed note and -- for a close only --
    the trimmed cause. Anything else stores nothing: end fields sent to a
    project that is not ending are dropped, because they would describe an end
    that has not happened. Call `end_problem` first; this does not check.
    """
    stage_before, stage_after, merged = _end_after(before, patch)
    if stage_after != STAGE_DONE:
        if stage_before == STAGE_DONE or any(field in patch for field in END_FIELDS):
            return {field: "" for field in END_FIELDS}
        return {}
    if not _end_changes(before, patch):
        return {}
    if merged["end_kind"] != END_CLOSED:
        merged["end_cause"] = ""
    return merged


def end_on_write(before, patch, today):
    """The day this write records the project as ended, as a dict to merge.

    Entering `done` stores `today`; leaving it clears the day. Changing the
    words of a project already done keeps the day it ended. Never typed by a
    person -- the page's project list reads it to move a project into Archive
    two weeks later, and nothing else derives from it (amendment 18).
    """
    stage_before = before.get("stage") or ""
    stage_after = patch.get("stage", stage_before)
    if stage_after == STAGE_DONE and stage_before != STAGE_DONE:
        return {"end_on": as_date(today).isoformat()}
    if stage_after != STAGE_DONE and stage_before == STAGE_DONE:
        return {"end_on": ""}
    return {}


def phase_due(phase):
    """The last working day of a dated phase, as a date -- the day it is due.

    `end_date` is exclusive (see `last_weekday_before`), and a promise is read
    as "done by Friday", so the baseline and the actual both compare against the
    day a reader would say. None while the phase is undated.
    """
    return last_weekday_before(phase_end_date(phase))


def baseline_of(entity, row):
    """The baseline columns as `row` stands now: what "commit to this" records."""
    if entity == "phase":
        due = phase_due(row)
        return {
            "baseline_start": str(row.get("start_date") or "") if due else "",
            "baseline_end": due.isoformat() if due else "",
        }
    if entity == "milestone":
        target = as_optional_date(row.get("target_date"))
        return {"baseline_target": target.isoformat() if target else ""}
    return {}


def has_baseline(entity, row):
    if entity == "phase":
        return bool(str(row.get("baseline_end") or "").strip())
    if entity == "milestone":
        return bool(str(row.get("baseline_target") or "").strip())
    return False


def baseline_fill(entity, stage, before, after):
    """Baseline columns a write should add, or {} when it should add none.

    Only on a committed project, and only where the row has no baseline yet --
    **a baseline is never overwritten here**; replacing one is the explicit
    re-baseline, which carries its own reason. When the row was already dated,
    the baseline is the date *before* this write, because this write is the
    first change to the promise; when it was undated, it is the date this write
    gives it, because that is the promise being made.
    """
    if not is_committed(stage) or has_baseline(entity, before):
        return {}
    for row in (before, after):
        filled = baseline_of(entity, row)
        if any(filled.values()):
            return filled
    return {}


def actual_on_close(was_closed, now_closed, actual_before, today):
    """The actual date a tick writes: today when it closes, '' when it reopens.

    None means "leave the column alone" -- nothing about being closed changed.
    A date somebody already entered is kept rather than replaced by today, so
    correcting the actual date and then re-saving the tick does not undo it.
    """
    if now_closed and not was_closed:
        return str(actual_before or "").strip() or as_date(today).isoformat()
    if was_closed and not now_closed:
        return ""
    return None


def date_variance(baseline, planned, actual):
    """How far the plan and the delivery sit from the promise, in days.

    `baseline`, `planned` and `actual` are dates or ISO strings, any of them
    empty. `slip` is planned minus baseline -- how far the plan has moved since
    the promise; `late` is actual minus baseline -- positive means delivered
    after the promised day, negative early, None while not delivered or never
    promised. A readout: no rule, stage, warning or date reads it.
    """
    promised = as_optional_date(baseline)
    plan = as_optional_date(planned)
    done = as_optional_date(actual)
    return {
        "slip": (plan - promised).days if promised and plan else None,
        "late": (done - promised).days if promised and done else None,
    }


def phase_variance(phase):
    """`date_variance` for one phase, against the day it is due."""
    due = phase_due(phase)
    return date_variance(phase.get("baseline_end"), due, phase.get("delivered_on"))


def milestone_variance(milestone):
    return date_variance(milestone.get("baseline_target"),
                         milestone.get("target_date"), milestone.get("achieved_on"))


# --- the year review ----------------------------------------------------------
#
# PROMPT.md amendment 16. What a person owned and did in a calendar year, and
# what the team achieved, worked out on every read from the plan and the sprint
# files. **Nothing here is stored and nothing here writes.** The functions take
# rows that `main.py` has already read -- the sprint files parsed into rows, the
# projects with their phases and checkpoints -- and `today` where the answer
# depends on it.
#
# Two sources, and they answer different questions. The project's planned SP
# (the phases' `effort_points`) is the *plan*, and it is what makes a project big
# or small. A sprint row's SP is *what happened*, and it counts only when the
# row's Status reads done -- `task_state`, the same reading the task bell uses.
#
# What this deliberately overturns, each named in amendment 16: points summed
# across sprint files (non-negotiable 8, amendment 11), counting by owner
# (amendment 10), a page about one person (amendment 6), and a list that reads
# version rows (amendment 8). What it keeps: nothing below derives a stage, a
# date or a warning, and nothing is remembered about who looked.

REVIEW_PRODUCT = "product"
REVIEW_PLATFORM = "platform"
REVIEW_INTERRUPT = "interrupt"

# Matched inside the section heading, so `4. Enablement / Platform Work` and
# `Platform` both read as platform. Interrupts are tested first: a heading that
# says both is about the unplanned work.
INTERRUPT_HEADING_WORDS = ("unplanned", "interrupt")
PLATFORM_HEADING_WORDS = ("enablement", "platform")

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_SHARE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]*)", re.I)
HOUR_UNITS = ("", "h", "hr", "hrs", "hour", "hours")
MINUTE_UNITS = ("m", "min", "mins", "minute", "minutes")
# A split may be off by rounding -- 33.3 + 33.3 + 33.4 -- and still mean 100.
SHARE_TOLERANCE = 0.01


def review_section(heading):
    """Which kind of work a sprint table holds, read off the heading above it."""
    text = normalised_status(heading)
    if any(word in text for word in INTERRUPT_HEADING_WORDS):
        return REVIEW_INTERRUPT
    if any(word in text for word in PLATFORM_HEADING_WORDS):
        return REVIEW_PLATFORM
    return REVIEW_PRODUCT


def review_kind(headings):
    """Which kind of work a table holds, from the chain of headings above it.

    `headings` runs outermost first -- `["4. Enablement / Platform Work",
    "Carry-over"]` for a table under a `###` inside a `##`. The innermost heading
    that names a kind decides; one that names none (a `### Carry-over`) inherits
    from the heading it sits under, so a sub-heading never turns platform work
    into product work. Product when nothing on the chain names a kind.
    """
    for heading in reversed(list(headings)):
        kind = review_section(heading)
        if kind != REVIEW_PRODUCT:
            return kind
    return REVIEW_PRODUCT


def heading_chain(chain, level, text):
    """`chain` after a heading of `level`: deeper or equal ones closed, this one open.

    `chain` is a list of `(level, text)`, outermost first. Returns a new list.
    """
    return [one for one in chain if one[0] < level] + [(level, text)]


def column_name(header):
    """A table header as the review matches it: `**PIC**`, `PIC(s)` and `pic` are one.

    Emphasis and code marks are dropped, a trailing `(s)` is dropped, spacing is
    collapsed and case folded. The editor's `columnName` mirrors this, so the
    cell it checks is the cell the review reads.
    """
    text = re.sub(r"[*_`]", " ", str(header or ""))
    text = re.sub(r"\(s\)", "", text, flags=re.I)
    return " ".join(text.split()).lower()


def parse_points(text):
    """The first number in an SP cell, or None. `5`, `3.5` and `5 SP` all read."""
    found = _NUMBER.search(str(text or ""))
    return float(found.group(0)) if found else None


def parse_hours(text):
    """An Actual Time cell in hours, or None when it cannot be read as time.

    `2h`, `1.5 hours`, `90 min`, `1h 30m` and a bare `3` (hours) all read. A day
    does not: how many hours a day is would be a constant this module would have
    to invent, so `1d` is unreadable and the row is counted as an item with no
    hours rather than guessed at.
    """
    text = str(text or "").strip().lower()
    if not text:
        return None
    total = 0.0
    found = False
    for number, unit in _DURATION.findall(text):
        if unit in HOUR_UNITS:
            total += float(number)
        elif unit in MINUTE_UNITS:
            total += float(number) / 60
        else:
            return None
        found = True
    return round(total, 2) if found else None


def handle_spots(cell, handles):
    """Where each handle sits in `cell`, as `(position, handle)` in reading order.

    The same longest-first, blank-out matching `main.mentioned_handles` uses, so
    `@Bern` is never found inside `@Bernard`; the `@` is optional, because inside
    a PIC column a bare name means the same thing.
    """
    lowered = (cell or "").lower()
    spots = []
    for handle in sorted(handles, key=len, reverse=True):
        needle = handle.lower()
        start = 0
        while True:
            at = lowered.find(needle, start)
            if at < 0:
                break
            after = at + len(needle)
            if after < len(lowered) and (lowered[after].isalnum() or lowered[after] in "_-"):
                start = after
                continue
            spots.append((at, handle))
            lowered = lowered[:at] + " " * len(needle) + lowered[after:]
            break
    return sorted(spots)


def pic_split(cell, handles):
    """How a PIC cell shares its row between the people it names.

    `handles` is who the cell names (the caller matched them against the
    directory). Returns `{"shares": {handle: fraction}, "problem": text}`.

    - **No percentages** is an equal split: `@QingHao @Bernard` is half each.
    - **Every name carries one**, written after it: `@QingHao 60% @Bernard 40%`.
      They must add up to 100.
    - Anything else is a `problem`, and a row with a problem counts for nobody
      until it is fixed -- the editor flags it in the cell, and the review lists
      it. Guessing a share would put a number on a person nobody wrote down.
    """
    named = list(dict.fromkeys(handles))
    if not named:
        return {"shares": {}, "problem": ""}
    text = cell or ""
    percents = [(found.start(), float(found.group(1))) for found in _SHARE.finditer(text)]
    if not percents:
        return {"shares": {handle: 1 / len(named) for handle in named}, "problem": ""}

    spots = handle_spots(text, named)
    given = {}
    for at, value in percents:
        owner = next((handle for spot, handle in reversed(spots) if spot < at), None)
        if owner is None:
            return {"shares": {}, "problem": "Write each share after the name it belongs to."}
        if owner in given:
            return {"shares": {}, "problem": f"Two shares after @{owner}."}
        given[owner] = value
    missing = [handle for handle in named if handle not in given]
    if missing:
        return {"shares": {}, "problem":
                f"@{missing[0]} has no share. Give every name a share, or none."}
    total = sum(given.values())
    if abs(total - 100) > SHARE_TOLERANCE:
        return {"shares": {}, "problem": f"Shares add up to {total:g}%, not 100%."}
    return {"shares": {handle: value / 100 for handle, value in given.items()},
            "problem": ""}


def in_year(day, year):
    """True when an ISO date string falls in calendar `year`."""
    found = as_optional_date(day)
    return found is not None and found.year == int(year)


def sprint_year(window):
    """The calendar year a sprint counts towards: the year it ends in. None if undated.

    A sprint that starts on 22 December and ends on 5 January is next year's.
    One rule, so no sprint is ever counted in two years or none.
    """
    end = as_optional_date((window or {}).get("end"))
    return end.year if end else None


def _blank_figures():
    return {
        "product": {"sp": 0.0, "items": 0},
        "platform": {"sp": 0.0, "items": 0, "list": []},
        "interrupts": {"hours": 0.0, "items": 0, "no_time": 0, "list": []},
        "reviews": {"count": 0, "credit": 0.0},
        "per_sprint": {},
        "projects": {},
        "unlinked": {"items": 0, "sp": 0.0},
    }


def _round_figures(figures):
    for key in ("product", "platform"):
        figures[key]["sp"] = round(figures[key]["sp"], 2)
    figures["interrupts"]["hours"] = round(figures["interrupts"]["hours"], 2)
    figures["reviews"]["credit"] = round(figures["reviews"]["credit"], 2)
    figures["unlinked"]["sp"] = round(figures["unlinked"]["sp"], 2)
    figures["per_sprint"] = [
        {"number": number, "product": round(one["product"], 2),
         "platform": round(one["platform"], 2)}
        for number, one in sorted(figures["per_sprint"].items())]
    figures["projects"] = sorted(
        ({"project_id": project_id, "items": one["items"], "sp": round(one["sp"], 2)}
         for project_id, one in figures["projects"].items()),
        key=lambda one: (-one["sp"], -one["items"]))
    return figures


def review_row_problem(row, split):
    """Why a row that would count cannot be credited to anyone, or ''."""
    if split["problem"]:
        return split["problem"]
    if not row.get("pic_handles"):
        if (row.get("pic") or "").strip():
            return f"No one in the directory is named here: “{row['pic'].strip()}”."
        return "No PIC named."
    return ""


def review_work(sprints, year, review_credit=1.0):
    """Sprint-file figures for one calendar year, per person and for the team.

    `sprints` is every sprint file as `{"number", "name", "window", "rows"}`, and
    each row is what `main.review_rows` read from one table row: `kind` (from
    `review_section`), `task`, `pic`, `pic_handles`, `reviewers`, `points`,
    `status`, `time`, `project_id`, `block`, `row`.

    What counts:

    - **Product and platform rows count once their Status reads done**, at the
      SP in the row, split between the PICs by `pic_split`. SP goes to the PIC
      only.
    - **Each reviewer of a done row is credited one review**, and
      `review_credit` SP of review effort. Kept apart and never added to SP.
    - **Interrupt rows count as soon as they are written down** -- the table is
      filled in after the fact and has no Status. Hours are split like SP.
    - **A row with a problem counts for nobody**, the team included, and is
      listed under `problems` so somebody can fix the cell. That keeps the team
      figure equal to the sum of the people.
    """
    year = int(year)
    people = {}
    team = _blank_figures()
    problems = []
    counted, undated = [], []

    def figures_for(handle):
        return people.setdefault(handle, _blank_figures())

    for sprint in sprints:
        ends_in = sprint_year(sprint.get("window"))
        if ends_in is None:
            undated.append({"number": sprint["number"], "name": sprint.get("name", "")})
            continue
        if ends_in != year:
            continue
        counted.append({"number": sprint["number"], "name": sprint.get("name", ""),
                        "window": sprint["window"]})
        for row in sprint.get("rows", []):
            kind = row.get("kind", REVIEW_PRODUCT)
            interrupt = kind == REVIEW_INTERRUPT
            if not interrupt and task_state(row.get("status")) != TASK_DONE:
                continue
            split = pic_split(row.get("pic", ""), row.get("pic_handles", []))
            problem = review_row_problem(row, split)
            if problem:
                problems.append({
                    "sprint": sprint["number"], "name": sprint.get("name", ""),
                    "block": row.get("block"), "row": row.get("row"),
                    "task": row.get("task", ""), "cell": row.get("pic", ""),
                    "problem": problem,
                    "handles": list(row.get("pic_handles", []))
                               + list(row.get("reviewers", [])),
                })
                continue

            if interrupt:
                hours = parse_hours(row.get("time"))
                for target, share in [(team, 1.0)] + [
                        (figures_for(handle), part) for handle, part in split["shares"].items()]:
                    box = target["interrupts"]
                    box["items"] += 1
                    if hours is None:
                        box["no_time"] += 1
                    else:
                        box["hours"] += hours * share
                    box["list"].append({
                        "task": row.get("task", ""), "sprint": sprint["number"],
                        "time": row.get("time", ""),
                        "hours": round(hours * share, 2) if hours is not None else None,
                    })
                continue

            points = parse_points(row.get("points")) or 0.0
            for target, share in [(team, 1.0)] + [
                    (figures_for(handle), part) for handle, part in split["shares"].items()]:
                sp = points * share
                box = target[kind]
                box["items"] += 1
                box["sp"] += sp
                if kind == REVIEW_PLATFORM:
                    box["list"].append({"task": row.get("task", ""),
                                        "sprint": sprint["number"], "sp": round(sp, 2)})
                bar = target["per_sprint"].setdefault(
                    sprint["number"], {"product": 0.0, "platform": 0.0})
                bar[kind] += sp
                project_id = row.get("project_id")
                if project_id is None:
                    target["unlinked"]["items"] += 1
                    target["unlinked"]["sp"] += sp
                else:
                    one = target["projects"].setdefault(project_id, {"items": 0, "sp": 0.0})
                    one["items"] += 1
                    one["sp"] += sp
            for reviewer in dict.fromkeys(row.get("reviewers", [])):
                for target in (team, figures_for(reviewer)):
                    target["reviews"]["count"] += 1
                    target["reviews"]["credit"] += float(review_credit)

    return {
        "sprints": counted,
        "undated": undated,
        "people": {handle: _round_figures(one) for handle, one in people.items()},
        "team": _round_figures(team),
        "problems": problems,
    }


def owner_names(owner):
    """The people a project's Owner field names, normalised for matching.

    Free text (amendment 10), so `@QingHao`, `Qing Hao` and `QingHao / Bernard`
    are all written. Split on the separators a PIC cell uses; each piece loses
    its `@`, its case and its extra spaces.
    """
    pieces = re.split(r"[,;/&]|\band\b", str(owner or ""), flags=re.I)
    return [name for name in (" ".join(piece.split()).lstrip("@").strip().casefold()
                              for piece in pieces) if name]


def owned_by(owner, handle, display_name=""):
    """True when the Owner field names this person, by handle or display name."""
    wanted = {" ".join(str(one).split()).casefold()
              for one in (handle, display_name) if str(one or "").strip()}
    return any(name in wanted for name in owner_names(owner))


def promise_check(baseline, planned, actual):
    """How a delivery compares with what was promised: `{"late", "against"}`.

    Against the baseline when there is one (`against = "promise"`). A row made
    before baselines existed (amendment 15) has none, so it falls back to the
    plan's current date and says so (`against = "plan"`) -- that reading is
    weaker, because the plan may have moved to meet the delivery. `late` is days,
    positive late and negative early; None while not delivered or with nothing
    to compare against.
    """
    done = as_optional_date(actual)
    promised = as_optional_date(baseline)
    against = "promise"
    if promised is None:
        promised = as_optional_date(planned)
        against = "plan"
    if done is None or promised is None:
        return {"late": None, "against": against if promised else ""}
    return {"late": (done - promised).days, "against": against}


def project_delivery(project, milestones):
    """When a project was delivered. Never by a close without finishing.

    Amendment 18 narrowed amendment 16's reading: a project is delivered when
    its stored stage is `done` and it ended `finished` -- or ended before
    amendment 18 with no words (`end_kind` empty), which counts only when every
    checkpoint was reached, the reading the review used until then, so a legacy
    manual close is not promoted to a delivery. A project `closed` without
    finishing is **never** delivered. A project reading `ready` is not either:
    nobody has said it is finished.

    The day is the latest `achieved_on`. A project whose checkpoints were
    reached before amendment 15 recorded the day is delivered with `on = ''`,
    and the page lists it apart rather than placing it in a month nobody
    recorded.
    """
    kind = project.get("end_kind") or ""
    if project.get("stage") != STAGE_DONE or kind == END_CLOSED:
        return {"delivered": False, "on": "", "late": None, "against": ""}
    if kind != END_FINISHED and not milestones_all_achieved(milestones):
        return {"delivered": False, "on": "", "late": None, "against": ""}
    days = [one.get("achieved_on") or "" for one in milestones]
    on = max(days) if days and all(days) else ""
    baselines = [one.get("baseline_target") for one in milestones if one.get("baseline_target")]
    targets = [one.get("target_date") for one in milestones if one.get("target_date")]
    check = promise_check(max(baselines) if baselines else "",
                          max(targets) if targets else "", on)
    return {"delivered": True, "on": on, **check}


def review_project(project, phases, milestones, stage, big_points):
    """One project as the review draws it: size, where it stands, the promise."""
    planned = project_effort_points(phases)
    start, end = project_span(project, phases)
    return {
        "id": project["id"],
        "name": project.get("name", ""),
        "kind": project.get("kind", ""),
        "track": project.get("track", ""),
        "owner": project.get("owner", ""),
        "stage": stage,
        "planned_sp": planned,
        "big": planned >= int(big_points),
        "start": start.isoformat() if start else "",
        "end": end.isoformat() if end else "",
        # How it ended (amendment 18). `closed` is listed apart with its cause
        # and is never delivered; the words are shown, nothing counts them.
        "end_kind": project.get("end_kind") or "",
        "end_note": project.get("end_note") or "",
        "end_cause": project.get("end_cause") or "",
        "closed": project.get("stage") == STAGE_DONE
                  and project.get("end_kind") == END_CLOSED,
        **{f"delivered_{key}" if key != "delivered" else key: value
           for key, value in project_delivery(project, milestones).items()},
    }


def project_in_year(project, year, today):
    """Whether a reviewed project belongs to calendar `year`.

    Delivered that year; or not an idea and on the calendar at some point that
    year (and not delivered in an earlier one); or not an idea, with no dates
    yet, and the year asked about is this one -- an owned project still being
    planned is part of somebody's year even before it has dates.
    """
    year = int(year)
    if project["stage"] == STAGE_IDEA:
        return False
    if project["delivered_on"]:
        return as_date(project["delivered_on"]).year == year
    start = as_optional_date(project["start"])
    end = as_optional_date(project["end"])
    if start and end:
        return start.year <= year <= end.year
    return as_date(today).year == year


def delivery_tally(items):
    """Count deliveries against their promise: on time, late, and by how much.

    `items` carry `late` (days or None). On time is on or before the day.
    `unknown` counts deliveries with nothing to compare against.
    """
    lates = [one["late"] for one in items if one.get("late") is not None]
    late = [days for days in lates if days > 0]
    return {
        "count": len(items),
        "on_time": len(lates) - len(late),
        "late": len(late),
        "unknown": len(items) - len(lates),
        "avg_late_days": round(sum(late) / len(late), 1) if late else 0,
    }


def phase_deliveries(phases, year):
    """Phases delivered in `year`, each with its promise check."""
    found = []
    for phase in phases:
        if not in_year(phase.get("delivered_on"), year):
            continue
        due = phase_due(phase)
        found.append({"id": phase["id"], "project_id": phase.get("project_id"),
                      "name": phase.get("name", ""), "on": phase["delivered_on"],
                      **promise_check(phase.get("baseline_end"),
                                      due.isoformat() if due else "",
                                      phase["delivered_on"])})
    return found


def checkpoint_deliveries(milestones, year):
    """Checkpoints reached in `year`, each with its promise check."""
    return [{"id": one["id"], "project_id": one.get("project_id"),
             "name": one.get("name", ""), "on": one["achieved_on"],
             **promise_check(one.get("baseline_target"), one.get("target_date"),
                             one["achieved_on"])}
            for one in milestones if in_year(one.get("achieved_on"), year)]


def quarter_goal_tally(goals, year):
    """The year's quarter goals: how many were set and how many achieved."""
    mine = sorted((goal for goal in goals
                   if str(goal.get("period", "")).startswith(f"{int(year)}-Q")
                   and str(goal.get("goal", "")).strip()),
                  key=lambda goal: goal["period"])
    return {
        "set": len(mine),
        "achieved": sum(1 for goal in mine if goal.get("achieved")),
        "missed": [goal["period"] for goal in mine if not goal.get("achieved")],
    }


def promised_items(phases, milestones):
    """Phase ends and checkpoints with a day they were due, as planning accuracy reads them.

    The day is the promise, or the plan's date where none was recorded
    (`promise_check`'s fallback). One finished before the day was recorded is
    left out: nobody can say whether it landed on time.
    """
    items = []
    for phase in phases:
        due, on = phase_due(phase), phase.get("delivered_on") or ""
        if phase.get("status") == "done" and not on:
            continue
        items.append({"entity": "phase", "id": phase["id"], "project_id": phase.get("project_id"),
                      "due": phase.get("baseline_end") or (due.isoformat() if due else ""),
                      "on": on})
    for one in milestones:
        on = one.get("achieved_on") or ""
        if one.get("achieved") and not on:
            continue
        items.append({"entity": "milestone", "id": one["id"], "project_id": one.get("project_id"),
                      "due": one.get("baseline_target") or one.get("target_date") or "",
                      "on": on})
    return [one for one in items if one["due"]]


def planning_accuracy(items, versions, year, today):
    """Per quarter of `year`: what was due, what landed on its promise, and why not.

    PROMPT.md amendment 17, for the team view only. `items` are
    `promised_items`; `versions` are the logged date changes, oldest first. An
    item belongs to the quarter it was **due** in, and is counted once that day
    has passed or it has landed. One still open past its day is late by the days
    so far, which is why a quarter's median can grow.

    `causes` counts items, not moves: a phase moved twice for one cause is one.
    A move that brought a date forward explains nothing late, one that was undone
    is left out, and a reset baseline starts the count again. An item that only
    moved because another one did is counted in `followed`: its cause belongs to
    the item it followed, and one slip that pushed five would otherwise read as
    five. An item with neither is counted in `no_cause`, never guessed. **Nothing
    here is keyed by a person**, and no row carries who moved the date.
    """
    today = as_date(today)
    undone = reversed_changes(versions)
    resets, moves = {}, {}
    for version in versions:
        followed = is_followed_reason(version["reason"])
        if version["entity"] == "project" and version["field"] == "baseline":
            resets[version["entity_id"]] = version["at"]
        elif ((version.get("cause") or followed) and version["id"] not in undone
                and (days_moved(version["field"], version["old_value"],
                                version["new_value"]) or 0) > 0):
            moves.setdefault((version["entity"], version["entity_id"]), []).append(
                {"at": version["at"], "cause": "" if followed else version["cause"]})

    quarters = [{"quarter": f"{int(year)}-Q{number}", "due": 0, "kept": 0, "late": 0,
                 "open": 0, "median_late_days": 0, "causes": {}, "followed": 0, "no_cause": 0,
                  "days": []}
                for number in (1, 2, 3, 4)]
    for item in items:
        due, on = as_date(item["due"]), as_optional_date(item["on"])
        if due.year != int(year) or (on is None and due >= today):
            continue
        box = quarters[(due.month - 1) // 3]
        box["due"] += 1
        late = ((on or today) - due).days
        if late <= 0:
            box["kept"] += 1
            continue
        box["late"] += 1
        box["open"] += 1 if on is None else 0
        box["days"].append(late)
        since = resets.get(item["project_id"], "")
        found = {one["cause"] for one in moves.get((item["entity"], item["id"]), [])
                 if one["at"] > since}
        own = found - {""}
        for cause in own:
            box["causes"][cause] = box["causes"].get(cause, 0) + 1
        if not own:
            box["followed" if found else "no_cause"] += 1
    for box in quarters:
        days = box.pop("days")
        box["median_late_days"] = round(median(days), 1) if days else 0
        box["causes"] = [{"cause": cause, "count": count} for cause, count in
                         sorted(box["causes"].items(), key=lambda one: (-one[1], one[0]))]
    return {"quarters": quarters, **{key: sum(box[key] for box in quarters)
                                     for key in ("due", "kept", "late")}}


def reversed_changes(versions):
    """Ids of logged changes that an immediately later change put back.

    `versions` are item_version rows, oldest first. When the next change to the
    same field of the same row swaps its old and new values back, both are an
    act and its undo -- moved +7 then -7 -- and neither is a slip: the date is
    where it was. Only the *next* change pairs, so a date moved, moved again and
    then put back keeps all three.
    """
    last = {}
    cancelled = set()
    for one in versions:
        key = (one["entity"], one["entity_id"], one["field"])
        before = last.get(key)
        if (before is not None and before["id"] not in cancelled
                and str(before["old_value"]) == str(one["new_value"])
                and str(before["new_value"]) == str(one["old_value"])):
            cancelled.update((before["id"], one["id"]))
            last.pop(key)
            continue
        last[key] = one
    return cancelled


def days_moved(field, old, new):
    """How far one logged change moved a date, in days, or None.

    A date field compares its two dates. `duration_weeks` moves a phase's end by
    the difference in weeks. Anything else -- a baseline reset, an un-commit --
    moves nothing by itself.
    """
    if field == "duration_weeks":
        # Stored as REAL, so the log holds "3.0" -- and a phase may run 2.5 weeks.
        try:
            return round((float(new or 0) - float(old or 0)) * 7)
        except ValueError:
            return None
    before, after = as_optional_date(old), as_optional_date(new)
    if before and after:
        return (after - before).days
    return None


# --- the Sprint page (PROMPT.md amendment 19) ---------------------------------
#
# Two readouts over **one** sprint file and one user-triggered copy between
# files. Everything here is pure: the route reads the file and the plan and
# hands them in, already split into tables. Nothing reads a heading for meaning
# -- only the first line of a sprint file does -- and nothing here writes a
# date, a status or a tick. The deliverable tick is read only to leave finished
# deliverables out of a picker and a reminder, never to decide "at risk".
#
# The linked/extra bar adds `SP` cells inside one file: the Total row's genus
# (amendment 11) split in two. Never across files, never per person, and nothing
# plans from it.

SPRINT_PLANNING = "planning"
SPRINT_DURING = "during"
SPRINT_ENDED = "ended"
# A checkpoint this close after a sprint ends is close enough to plan for in it.
DUE_SOON_AFTER_DAYS = 7
# What a copied row's Status cell is reset to: the template's own first state.
CARRY_STATUS = "Not Started"
NOT_STARTED_WORDS = ("", "not started", "to do", "todo")
SPRINT_GOAL_LABEL = "sprint goal"
SPRINT_TASK_COLUMNS = ("task", "work")
SPRINT_PIC_COLUMNS = ("pic", "pics", "owner", "owners", "assignee", "assignees")
SPRINT_POINTS_COLUMNS = ("sp", "points", "story points")
SPRINT_PRIORITY_COLUMNS = ("priority", "commitment")
# Work written down after it happened keeps the time it took, never SP. A table
# with one of these columns is where interrupts go, whatever its heading says.
SPRINT_TIME_COLUMNS = ("actual time", "time", "hours")
SPRINT_DATE_COLUMNS = ("date", "day")
SPRINT_PURPOSE_COLUMNS = ("purpose",)
SPRINT_REMARKS_COLUMNS = ("impact / remarks", "remarks", "impact", "notes")
# What planned work says besides who, how big and how far. A table that keeps time
# has its own remarks, so these are read in the others only.
SPRINT_REVIEWER_COLUMNS = ("reviewer", "reviewers")
SPRINT_NOTE_COLUMNS = ("dependency / remarks", "dependency/remarks", "remarks", "remark",
                       "dependency", "dependencies", "notes", "comments")
SPRINT_ACTUAL_COLUMNS = ("actual", "actual sp", "actual points")
CAPACITY_PERSON = "person"
CAPACITY_DAYS = "available days"
CAPACITY_LEAVE = ("leave / holiday", "leave", "holiday")


def weekdays_between(first, last):
    """Monday-to-Friday days from `first` to `last`, both counted. 0 if reversed."""
    first, last = as_date(first), as_date(last)
    count = 0
    day = first
    while day <= last:
        if day.weekday() < 5:
            count += 1
        day += timedelta(days=1)
    return count


def sprint_mode(window, today):
    """`planning` before the first day, `during` until the handover day, then `ended`.

    The window's `end` is the day the next sprint begins (see `sprint_window`),
    so on that day this one has ended and the next one is running.
    """
    start, end = as_date(window["start"]), as_date(window["end"])
    today = as_date(today)
    if today < start:
        return SPRINT_PLANNING
    if today < end:
        return SPRINT_DURING
    return SPRINT_ENDED


def sprint_day(window, today):
    """`(day, length)` in working days: which day of the sprint today is, of how many.

    The handover day is the next sprint's first, so it is not counted here.
    Before the sprint starts the day is 0; after it ends it is the length.
    """
    start, end = as_date(window["start"]), as_date(window["end"])
    last = end - timedelta(days=1)
    length = weekdays_between(start, last)
    today = as_date(today)
    if today < start:
        return 0, length
    return weekdays_between(start, min(today, last)), length


def _column(head, names):
    """Position of the first header in `names`, or -1. `head` is already matched."""
    return next((at for at, name in enumerate(head) if name in names), -1)


def _cell(row, at):
    return row[at].strip() if 0 <= at < len(row) else ""


_CELL_BREAK = re.compile(r"<br\s*/?>", re.I)
_CELL_LINE_HEAD = re.compile(r"^([ \t]*)(?:(☐|☑|-[ \t]+\[[ xX]\])(?:[ \t]+|$)|[-*+][ \t]+)?")


def cell_lines(cell):
    """A task cell's lines. A table cell holds one line of markdown, so `<br>` ends each."""
    return _CELL_BREAK.split(str(cell or ""))


def subtasks(cell):
    """The lines under a task cell's first: what the editor writes as subtasks.

    `line` is the position among `cell_lines`, so a page can write one line and
    hand the others back untouched. `done` is None for a line with no box. Text
    in a cell: nothing counts these, and none has a status of its own.
    """
    found = []
    for at, line in enumerate(cell_lines(cell)):
        if at == 0 or not line.strip():
            continue
        head = _CELL_LINE_HEAD.match(line)
        if head is None:   # every part of the pattern is optional, so never
            continue
        box = head.group(2)
        found.append({
            "line": at, "depth": len(head.group(1).replace("\t", "  ")) // 2,
            "done": None if box is None else box not in ("☐",) and "[ ]" not in box,
            "text": line[head.end():].strip(),
        })
    return found


def total_label_row(rows, positions):
    """Index of a last row whose first cell says Total, bold or not, or None.

    Bold is a sum (`markdown.total_row`); plain is what the editor's "Remove
    Total format" leaves behind. Neither is work, so neither is read as a task,
    and a new row lands above both. **A plain one with a PIC or a status is
    work**: somebody named a task "Total", and a sum has neither.
    """
    if not rows or not rows[-1]:
        return None
    label = str(rows[-1][0] or "").strip()
    if label.strip("*").strip().lower() != "total":
        return None
    if not label.startswith("**") and any(
            _cell(rows[-1], positions.get(key, -1)) for key in ("pic", "status")):
        return None
    return len(rows) - 1


def time_positions(head):
    """Where the columns of a table that keeps time are: -1 for each in any other table."""
    at = _column(head, SPRINT_TIME_COLUMNS)
    return {"time": at, **{key: _column(head, names) if at >= 0 else -1 for key, names in (
        ("date", SPRINT_DATE_COLUMNS), ("purpose", SPRINT_PURPOSE_COLUMNS),
        ("remarks", SPRINT_REMARKS_COLUMNS))}}


def detail_positions(head):
    """Where planned work's reviewer, remarks and actual are: -1 where absent.

    Named `note` rather than `remarks`, which is a time table's: `blank_row` reads
    that one, and a stray remark on a prompt row must not make it a task.
    """
    timed = _column(head, SPRINT_TIME_COLUMNS) >= 0
    return {key: -1 if timed else _column(head, names) for key, names in (
        ("reviewer", SPRINT_REVIEWER_COLUMNS), ("note", SPRINT_NOTE_COLUMNS),
        ("actual", SPRINT_ACTUAL_COLUMNS))}


def blank_row(row, positions):
    """Whether a task row is a prompt nobody filled in.

    No task, PIC or SP, and a status nobody has moved on; in a table that keeps
    time, no time, purpose or remark either, or a new task would be written into
    a row that already says how long something else took. `positions` names the
    columns (-1 where the table has none). The rest of the row -- the template's
    `HIGH / MEDIUM / LOW`, a date somebody filled down -- does not count.
    """
    return (all(not _cell(row, positions.get(key, -1))
                for key in ("task", "pic", "sp", "time", "purpose", "remarks"))
            and normalised_status(_cell(row, positions.get("status", -1))) in NOT_STARTED_WORDS)


def next_row(rows, positions):
    """Where a new row of a task table goes: `{"row": index, "blank": bool}`.

    The first blank row after the last filled one, so rows read in the order they
    were added; failing that a row inserted at the end, above the Total.
    """
    total = total_label_row(rows, positions)
    end = len(rows) if total is None else total
    after = max((at for at in range(end) if not blank_row(rows[at], positions)), default=-1) + 1
    return {"row": after, "blank": after < end}


def sprint_rows(tables):
    """Every task row of one sprint file, read for the Sprint page.

    `tables` is one entry per table in file order: `block`, `head` (matched with
    `column_name`), `rows` (cells as written), `total` (the Total row's index or
    None), `labels` (the first line of each row's task cell, references taken
    out), `refs` (each row's deliverable ids, reading order) and optionally
    `subtasks` (each row's, see `subtasks`). A task table is one with a PIC
    column, the year review's rule, so the capacity and carry-over tables stay
    out. A row with no task, PIC, SP or started status is a prompt nobody filled in
    (`blank_row`); one with any of them is a row, named or not, so nothing the
    Total adds up is out of sight.

    **Linked** is a row naming a deliverable anywhere in it; every other row is
    **extra**, in whichever table it sits.
    """
    found = []
    for table in tables:
        head = table["head"]
        pic_at = _column(head, SPRINT_PIC_COLUMNS)
        if pic_at < 0:
            continue
        task_at = _column(head, SPRINT_TASK_COLUMNS)
        if task_at < 0:
            task_at = 0
        points_at = _column(head, SPRINT_POINTS_COLUMNS)
        status_at = _column(head, ("status",))
        priority_at = _column(head, SPRINT_PRIORITY_COLUMNS)
        timed = time_positions(head)
        details = detail_positions(head)
        positions = {"task": task_at, "pic": pic_at, "sp": points_at, "status": status_at, **timed}
        for number, row in enumerate(table["rows"]):
            if number == table.get("total") or blank_row(row, positions):
                continue
            refs = list(table["refs"][number]) if number < len(table["refs"]) else []
            label = table["labels"][number] if number < len(table["labels"]) else _cell(row, task_at)
            status = _cell(row, status_at)
            under = table.get("subtasks") or []
            time = _cell(row, timed["time"])
            found.append({
                "block": table["block"], "row": number,
                "task_at": task_at, "pic_at": pic_at, "points_at": points_at,
                "status_at": status_at, "priority_at": priority_at,
                "task": label or cell_lines(_cell(row, task_at))[0].strip(),
                "task_raw": _cell(row, task_at),
                "subtasks": under[number] if number < len(under) else [],
                "pic": _cell(row, pic_at),
                "sp": parse_points(_cell(row, points_at)), "sp_raw": _cell(row, points_at),
                "priority": _cell(row, priority_at), "status": status,
                "state": task_state(status),
                "not_started": normalised_status(status) in NOT_STARTED_WORDS,
                "ref": refs[0] if refs else None, "refs": refs,
                "linked": bool(refs),
                # The live project it was for (amendment 24). Still extra work.
                "project_ref": (table.get("project_refs") or {}).get(number),
                **{f"{key}_at": at for key, at in timed.items()},
                **{key: _cell(row, at) for key, at in timed.items()},
                **{f"{key}_at": at for key, at in details.items()},
                **{key: _cell(row, at) for key, at in details.items()},
                # The year review's own reading, so the page can say so while it
                # is still easy to put right.
                "time_problem": "not read as time" if time and parse_hours(time) is None else "",
            })
    return found


def link_split(rows):
    """SP toward deliverables against SP of extra work, inside one file. Not a capacity."""
    linked = sum(row["sp"] or 0 for row in rows if row["linked"])
    extra = sum(row["sp"] or 0 for row in rows if not row["linked"])
    done = sum(row["sp"] or 0 for row in rows if row["state"] == TASK_DONE)
    return {
        "linked_sp": _tidy(linked), "extra_sp": _tidy(extra),
        "linked_rows": sum(1 for row in rows if row["linked"]),
        "extra_rows": sum(1 for row in rows if not row["linked"]),
        "sp": _tidy(linked + extra), "sp_done": _tidy(done),
    }


def _tidy(number):
    """3.0 reads 3; 2.5 stays 2.5."""
    return int(number) if float(number).is_integer() else round(number, 2)


def _due_key(due):
    return (due is None, due or date.max)


def deliverable_choices(deliverables, phase_due, planned_ids, today):
    """The link-first picker: deliverables not ticked done, soonest phase end first.

    `deliverables` carry `id`, `name`, `done`, `phase_id`, `sort_order` and the
    names to show; `phase_due` maps a phase id to the day it is due (None while
    undated, which sorts last); `planned_ids` is every deliverable some sprint
    row references, in any file. Each choice says how far off its phase ends and
    whether it is planned yet -- the due note the requester asked for.
    """
    today = as_date(today)
    out = []
    for one in deliverables:
        if one.get("done"):
            continue
        due = phase_due.get(one["phase_id"])
        out.append({
            "id": one["id"], "name": one["name"],
            "phase_id": one["phase_id"], "phase_name": one.get("phase_name", ""),
            "project_id": one.get("project_id"), "project_name": one.get("project_name", ""),
            "due": due.isoformat() if due else "",
            "days": (due - today).days if due else None,
            "planned": one["id"] in planned_ids,
            "_key": (_due_key(due), one["phase_id"], one.get("sort_order", 0), one["id"]),
        })
    out.sort(key=lambda one: one["_key"])
    for one in out:
        del one["_key"]
    return out


def due_soon(window, phases, deliverables, milestones, planned_ids, today):
    """What is almost up, beside a sprint that has not started. A reminder, no more.

    Phases not done whose due day falls on or before the sprint's end -- one
    already past is the most urgent of them, so it stays -- each with its
    deliverables that are not ticked and that no sprint row references. And the
    checkpoints not reached that fall due from the sprint's first day to a week
    after its end. `phases` carry `due` as a date; the caller has left out ideas
    and finished projects. Raises no priority and adds nothing by itself.
    """
    start, end = as_date(window["start"]), as_date(window["end"])
    today = as_date(today)
    found = []
    for phase in phases:
        due = phase.get("due")
        if phase.get("status") == "done" or due is None or due > end:
            continue
        mine = [one for one in deliverables
                if one["phase_id"] == phase["id"] and not one.get("done")]
        found.append({
            "id": phase["id"], "name": phase["name"],
            "project_id": phase.get("project_id"), "project_name": phase.get("project_name", ""),
            "due": due.isoformat(), "days": (due - today).days,
            "open": len(mine), "any": any(one["phase_id"] == phase["id"] for one in deliverables),
            "unplanned": [{"id": one["id"], "name": one["name"]}
                          for one in mine if one["id"] not in planned_ids],
        })
    found.sort(key=lambda one: (one["due"], one["id"]))
    last = end + timedelta(days=DUE_SOON_AFTER_DAYS)
    checkpoints = []
    for one in milestones:
        target = as_optional_date(one.get("target_date"))
        if one.get("achieved") or target is None or not (start <= target <= last):
            continue
        checkpoints.append({
            "id": one["id"], "name": one["name"],
            "project_id": one.get("project_id"), "project_name": one.get("project_name", ""),
            "target": target.isoformat(), "after_end": (target - end).days,
        })
    checkpoints.sort(key=lambda one: (one["target"], one["id"]))
    return {"phases": found, "checkpoints": checkpoints}


def touched_phases(window, phases, referenced_phase_ids):
    """The phases a sprint touches: those its rows link to, and those running in it.

    `phases` carry `start` and `due` as dates (either may be None) and `slip`,
    the days the plan has moved past its first promise (None when there is
    none). A phase finished and not linked from the file is left out.
    """
    start, end = as_date(window["start"]), as_date(window["end"])
    out = []
    for phase in phases:
        linked = phase["id"] in referenced_phase_ids
        running = (phase.get("status") != "done" and phase.get("start") is not None
                   and phase.get("due") is not None
                   and phase["start"] < end and phase["due"] >= start)
        if not linked and not running:
            continue
        out.append({
            "id": phase["id"], "name": phase["name"],
            "project_id": phase.get("project_id"), "project_name": phase.get("project_name", ""),
            "start": phase["start"].isoformat() if phase.get("start") else "",
            "due": phase["due"].isoformat() if phase.get("due") else "",
            "slip": phase.get("slip"), "linked": linked, "status": phase.get("status", ""),
        })
    out.sort(key=lambda one: (_due_key(as_optional_date(one["due"])), one["id"]))
    return out


def deliverable_groups(rows, deliverables, window):
    """Rows grouped under the deliverable they reference, then the extra ones.

    `deliverables` maps an id to `name`, `phase_name` and `due` (the phase's due
    day, a date or None). A deliverable is **at risk** when its phase is due on
    or before the sprint's end and one of its rows here is not done -- row
    statuses and a date, never the deliverable's tick. A readout: it moves no
    date and writes no status. A reference to nothing is grouped and named so,
    never at risk.
    """
    end = as_date(window["end"])
    groups, order = {}, []
    extra = []
    for at, row in enumerate(rows):
        if not row["linked"]:
            extra.append(at)
            continue
        if row["ref"] not in groups:
            order.append(row["ref"])
            groups[row["ref"]] = []
        groups[row["ref"]].append(at)
    out = []
    for ref in order:
        info = deliverables.get(ref)
        ats = groups[ref]
        open_rows = [at for at in ats if rows[at]["state"] != TASK_DONE]
        due = info.get("due") if info else None
        out.append({
            "id": ref, "name": info["name"] if info else "",
            "missing": info is None,
            "phase_name": info.get("phase_name", "") if info else "",
            "project_id": info.get("project_id") if info else None,
            "due": due.isoformat() if due else "",
            "rows": ats, "open": len(open_rows),
            "not_started": sum(1 for at in open_rows if rows[at]["not_started"]),
            "at_risk": bool(info and due and due <= end and open_rows),
        })
    return {"groups": out, "extra": extra,
            "at_risk": sum(1 for one in out if one["at_risk"])}


def sprint_sections(rows, tables, groups, project_names):
    """The page as drawn: the file's task tables, projects as parents inside each.

    `tables` is each task table's `block` and `heading`, in file order; one with
    no rows still answers, so there is always somewhere to put unplanned work.
    `groups` is `deliverable_groups(...)["groups"]`. A row stays in the table it
    was written in: linked rows under their deliverable's project, in order of
    first appearance, then the extra ones. References to nothing share one
    group with no project. `at_risk` on a project counts its deliverables at
    risk through an open row in this section.
    """
    by_ref = {one["id"]: one for one in groups}
    out = []
    for table in tables:
        parents, extra = {}, []
        for at, row in enumerate(rows):
            if row["block"] != table["block"]:
                continue
            if not row["linked"]:
                extra.append(at)
                continue
            parents.setdefault(by_ref[row["ref"]]["project_id"], []).append(at)
        out.append({
            "block": table["block"], "heading": table["heading"],
            "projects": [{
                "id": pid, "name": project_names.get(pid, ""), "missing": pid is None, "rows": ats,
                "at_risk": len({rows[at]["ref"] for at in ats
                                if by_ref[rows[at]["ref"]]["at_risk"] and rows[at]["state"] != TASK_DONE}),
            } for pid, ats in parents.items()],
            "extra": extra,
        })
    return out


def _bare_name(text):
    return " ".join(re.sub(r"[*_`@]", " ", str(text or "")).split()).lower()


def names_person(cell, person):
    """Whether a PIC cell names `person` -- `@Song Le`, `song le, @sam` -- as a whole name."""
    name = _bare_name(person)
    if not name:
        return False
    return re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", _bare_name(cell)) is not None


def is_capacity(head):
    """Whether a table's matched header says who is here and for how many days."""
    return _column(head, (CAPACITY_PERSON,)) >= 0 and _column(head, (CAPACITY_DAYS,)) >= 0


def sprint_capacity(tables, rows):
    """Each person's available days, read from the file, beside their open rows' names.

    The capacity table is the one with a `Person` and an `Available Days` column.
    **No points per person**: the open rows are listed by name, and nothing is
    summed or ranked.
    """
    found = []
    for table in tables:
        head = table["head"]
        person_at, days_at = _column(head, (CAPACITY_PERSON,)), _column(head, (CAPACITY_DAYS,))
        if person_at < 0 or days_at < 0:
            continue
        leave_at = _column(head, CAPACITY_LEAVE)
        notes_at = _column(head, ("notes", "remarks"))
        for at, row in enumerate(table["rows"]):
            person = _cell(row, person_at)
            if not person or person.lower() == "total":
                continue
            found.append({
                "person": person, "available": _cell(row, days_at), "leave": _cell(row, leave_at),
                "notes": _cell(row, notes_at), "block": table["block"], "row": at,
                "person_at": person_at, "available_at": days_at, "leave_at": leave_at, "notes_at": notes_at,
                "open": [one["task"] or "Unnamed task" for one in rows
                         if one["state"] != TASK_DONE and names_person(one["pic"], person)],
            })
    return found


def match_rows(old, new):
    """Which row of `new` each row of `old` is: `{old index: (new index, how)}`.

    Rows carry `cells`, `name` and `refs`. **By what they say, never by where they
    stand** (amendment 25): the same row, then the only one of its name, then the
    only one with its links, and last a lone row left on each side with the same
    PIC and SP, which is a rename. `how` is `same`, `name`, `link` or `guess`; a
    row that could be two is in neither, and nothing is put back on a guess.
    """
    pairs, left, right = {}, list(range(len(old))), list(range(len(new)))

    def pair(i, j, how):
        pairs[i] = (j, how)
        left.remove(i)
        right.remove(j)

    for i in list(left):
        j = next((j for j in right if new[j]["cells"] == old[i]["cells"]), None)
        if j is not None:
            pair(i, j, "same")
    for how, key in (("name", lambda row: row["name"].strip().lower()),
                     ("link", lambda row: tuple(row["refs"]))):
        # Unique in the whole of each side: a name used twice names neither.
        def only(rows, wanted):
            return [at for at, row in enumerate(rows) if key(row) == wanted]
        for i in list(left):
            wanted = key(old[i])
            there = only(new, wanted) if wanted else []
            if len(there) == 1 and there[0] in right and len(only(old, wanted)) == 1:
                pair(i, there[0], how)
    if len(left) == 1 and len(right) == 1:
        one, other = old[left[0]], new[right[0]]
        if one.get("who") and one.get("who") == other.get("who"):
            pair(left[0], right[0], "guess")
    return pairs


def table_changes(old, new):
    """What came, went and changed between two readings of one table, in reading order.

    Each is `{"kind", "name", "row", "cells"}`: `row` is its place in `old` for a
    changed or removed one, and `cells` are `[column, was, now]` for each cell
    that moved.
    """
    pairs = match_rows(old["rows"], new["rows"])
    found = []
    for i, row in enumerate(old["rows"]):
        if i not in pairs:
            found.append({"kind": "removed", "name": row["name"], "row": row["at"],
                          "cells": [[c, text, ""] for c, text in enumerate(row["cells"]) if text]})
            continue
        now = new["rows"][pairs[i][0]]
        moved = [[c, was, text] for c, (was, text) in enumerate(zip(row["cells"], now["cells"])) if was != text]
        if moved:
            found.append({"kind": "changed", "name": now["name"], "row": row["at"], "cells": moved})
    taken = {j for j, _ in pairs.values()}
    found += [{"kind": "added", "name": row["name"], "row": None,
               "cells": [[c, "", text] for c, text in enumerate(row["cells"]) if text]}
              for j, row in enumerate(new["rows"]) if j not in taken]
    return found


def put_back(old, now, at):
    """What putting row `at` of an older table back into the table `now` means.

    `(place in now, how)`: a place to write over, or `(None, "gone")` when the row
    is nowhere there and can go in as a new one, or `(None, "unsure")` when it
    might still be there under other words.
    """
    index = next((i for i, row in enumerate(old["rows"]) if row["at"] == at), None)
    if index is None:
        return None, "unsure"
    pairs = match_rows(old["rows"], now["rows"])
    if index in pairs:
        place, how = pairs[index]
        return (None, "unsure") if how == "guess" else (place, how)
    row, taken = old["rows"][index], {j for j, _ in pairs.values()}
    alike = any((other["name"].strip().lower() == row["name"].strip().lower() and row["name"].strip())
                or (row["refs"] and other["refs"] == row["refs"])
                for j, other in enumerate(now["rows"]) if j not in taken)
    twice = sum(1 for other in old["rows"] if other["cells"] == row["cells"]) > 1
    return None, "unsure" if alike or twice or not row["name"].strip() else "gone"


def sprint_labels(groups, work_blocks, capacity_blocks):
    """The labels the Sprint page asks for: the goal's own, and what closes the file.

    `groups` is `markdown.label_groups`. **No heading is read** (amendment 25): the
    goal's are the ones that stand with the sprint goal, and the rest are under a
    heading with labels and neither a task table nor the capacity one. Labels
    beside either of those are the file's own arithmetic and stay in the file.
    """
    goal, closing = None, []
    for group in groups:
        labels = [item for item in group["items"] if item["kind"] == "label"]
        if not labels:
            continue
        if goal is None and any(item["label"].strip().lower() == SPRINT_GOAL_LABEL for item in labels):
            goal = {**group, "items": labels}
        elif not (set(group["tables"]) & (set(work_blocks) | set(capacity_blocks))) and group["heading"]:
            closing.append(group)
    return {"goal": goal, "closing": closing}


def _bare_line(line):
    text = re.sub(r"^\s*(?:>\s*)*(?:#+\s*|[-*+]\s+|\d+[.)]\s+)?", "", str(line or ""))
    return " ".join(re.sub(r"[*_`]", "", text).split())


def _is_label(bare):
    return bool(bare) and bare.endswith(":")


def sprint_goal(blocks):
    """The sprint goal a file states, or ''. `blocks` is each block's raw text.

    Read the way the editor reads a templated label: `**Sprint Goal:** text`
    answers on its own line, and `**Sprint Goal:**` alone is answered by the
    block under it -- unless that block is another label nobody filled in, or a
    heading, in which case nobody wrote a goal.
    """
    for at, raw in enumerate(blocks):
        lines = str(raw).splitlines()
        for number, line in enumerate(lines):
            found = re.match(r"^sprint goal\s*:\s*(.*)$", _bare_line(line), re.I)
            if not found:
                continue
            if found.group(1).strip():
                return found.group(1).strip()
            nxt = next((one for one in lines[number + 1:] if one.strip()), None)
            if nxt is None:
                nxt_block = next((one for one in blocks[at + 1:] if str(one).strip()), "")
                if str(nxt_block).lstrip().startswith(("#", "|")):
                    return ""
                filled = [one for one in str(nxt_block).splitlines() if one.strip()]
                nxt = filled[0] if filled else ""
            answer = _bare_line(nxt)
            return "" if _is_label(answer) else answer
    return ""


def carry_row(row, ref_in_task):
    """One unfinished row as it is copied in: who, how big, how pressing, why, its link.

    Status is reset to `Not Started`, and the reviewer and remarks come along: what
    a task was waiting for is still true the day after. The actual stays behind, as
    in the classic editor: it is what the ended sprint took. A reference
    written outside the task cell is moved into it, so the copy keeps its link.
    """
    task = row["task_raw"]
    if row.get("ref") is not None and not ref_in_task:
        task = f"{task} [#D-{row['ref']}]"
    return {"task": task, "pic": row["pic"], "sp": row["sp_raw"],
            "priority": row["priority"], "status": CARRY_STATUS,
            "reviewer": row.get("reviewer", ""), "note": row.get("note", "")}


def _section_name(heading):
    """A heading compared by its words: `## 4. Platform **Work**` and `Platform work` are one."""
    bare = re.sub(r"[*_`#]", "", str(heading or ""))
    return " ".join(re.sub(r"^\s*\d+[.)]\s*", "", bare).split()).lower()


def carry_table(source, targets):
    """Which of a new file's task tables a row carried from `source` lands in, or None.

    The one under the same heading, so platform work stays platform work
    (amendment 20: a row keeps the section it was written in). Headings are
    compared with each other and never read for what they mean. It must have
    every column the row brings something for, or the row's points would be lost
    on the way; None sends it to the first task table, as before. `source` and
    each of `targets` carry `heading` and `positions`.
    """
    name = _section_name(source["heading"])
    if not name:
        return None
    needed = [key for key in ("pic", "sp", "status") if source["positions"].get(key, -1) >= 0]
    return next((one for one in targets if _section_name(one["heading"]) == name
                 and all(one["positions"].get(key, -1) >= 0 for key in ["task", "pic"] + needed)), None)


def rows_into_table(table, positions, new_rows):
    """`table` with `new_rows` written into it: blank rows first, then above the Total.

    `positions` names the columns: `task`, `pic`, `sp`, `priority`, `status`,
    `reviewer`, `note` (-1 where the table has none). A blank row (`blank_row`)
    keeps whatever else it says, except that an empty value never overwrites a
    placeholder. Returns a new table; the one passed in is not changed.
    """
    head = list(table.get("head", []))
    rows = [list(row) for row in table.get("rows", [])]
    width = max([len(head)] + [len(row) for row in rows])
    total = total_label_row(rows, positions)
    free = [at for at, row in enumerate(rows) if at != total and blank_row(row, positions)]
    for one in new_rows:
        if free:
            at = free.pop(0)
            target = rows[at] + [""] * (width - len(rows[at]))
        else:
            at = None
            target = [""] * width
        for key in ("task", "pic", "sp", "priority", "status", "reviewer", "note"):
            column = positions.get(key, -1)
            if column < 0:
                continue
            value = one.get(key, "")
            if value or key in ("task", "pic", "sp"):
                target[column] = value
        if at is not None:
            rows[at] = target
        elif total is not None:
            rows.insert(total, target)
            total += 1
        else:
            rows.append(target)
    return {**table, "head": head, "rows": rows}
