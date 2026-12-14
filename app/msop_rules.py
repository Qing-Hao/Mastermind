"""Pure rules: status, % met, deadlines, milestone bar. No I/O; `today` is passed in
(the server's local date, `date.today()`). Decisions 008, 010."""

from datetime import date, datetime, timedelta

ARCHIVE_AFTER_DAYS = 14


def _day(value):
    """The date, or None when it is missing or unreadable (an old row)."""
    try:
        return date.fromisoformat(value or "")
    except (ValueError, TypeError):
        return None


def years_after(start, years):
    """The same calendar day `years` later; a 29 Feb falls back to 28 Feb."""
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return start.replace(year=start.year + years, day=28)


def today_window(today):
    """The Gantt's own window (decision 021): 3 weeks before today to 9 weeks after,
    twelve weeks (both ends shown) with today near the left. The chart opens on it and the
    Today button returns to it."""
    return {"from": (today - timedelta(weeks=3)).isoformat(),
            "to": (today + timedelta(weeks=9)).isoformat()}


def project_status(project, today):
    """First match wins: cancelled, completed, delayed, not started, active."""
    if project.get("cancelled_on"):
        return "cancelled"
    if project.get("actual_end"):
        return "completed"
    expected_end, start = _day(project["expected_end"]), _day(project["start_date"])
    if expected_end and today > expected_end:
        return "delayed"
    if start and today < start:
        return "not_started"
    return "active"


def pct_met(expectations):
    """Share of expectations met; not assessed counts as not met (D17).
    None, never 0, when there are no expectations."""
    if not expectations:
        return None
    met = sum(1 for item in expectations if item["state"] == "met")
    return round(100 * met / len(expectations))


def days_to_deadline(project, today):
    """Negative when late: "due in 14 d" or "+21 d late"."""
    expected_end = _day(project["expected_end"])
    return None if expected_end is None else (expected_end - today).days


def deadline_moves(project, changes):
    now, first = _day(project["expected_end"]), _day(project["first_expected_end"])
    return {"count": len(changes), "days": (now - first).days if now and first else 0}


def is_archived(project, today):
    if not project.get("actual_end"):
        return False
    actual = _day(project["actual_end"])
    return actual is not None and (today - actual).days > ARCHIVE_AFTER_DAYS


def ended_early_or_late(project):
    if not project.get("actual_end"):
        return None
    actual, expected = _day(project["actual_end"]), _day(project["expected_end"])
    if actual is None or expected is None:
        return None
    if actual < expected:
        return "early"
    return "late" if actual > expected else None


def milestone_bar(milestones, today):
    bar = []
    for milestone in milestones:
        if milestone["achieved"]:
            bar.append("achieved")
        elif milestone["target_date"] and (_day(milestone["target_date"]) or today) < today:
            bar.append("late")
        else:
            bar.append("ahead")
    return bar


def milestone_progress(milestones, today):
    """Done of total, and the next one: the earliest milestone not achieved, by date,
    even when its date has passed (decision 023, spec 5.1). `days_late` is 0 until the
    date is past. Undated milestones come after dated ones."""
    open_ones = [m for m in milestones if not m["achieved"]]
    open_ones.sort(key=lambda m: (not m["target_date"], m["target_date"] or ""))
    following = None
    if open_ones:
        first = open_ones[0]
        due = _day(first["target_date"])
        following = {"name": first["name"], "target_date": first["target_date"],
                     "days_late": max(0, (today - due).days) if due else 0}
    return {"total": len(milestones), "done": len(milestones) - len(open_ones),
            "next": following}


# --- the bell (Task 9, decisions 010, 017) ------------------------------------

def working_days_between(start, end):
    """Monday to Friday days after `start`, up to and including `end`."""
    count, day = 0, start
    while day < end:
        day += timedelta(days=1)
        if day.weekday() < 5:
            count += 1
    return count


def local_day(stamp, tz=None):
    """The local calendar date of a stored stamp. Stamps are UTC (`now_iso`); an old
    row without an offset is read as local. `tz` None means the server's zone."""
    try:
        return datetime.fromisoformat(stamp or "").astimezone(tz).date()
    except ValueError:
        return None


def alert_conditions(project, milestones, changes, today, tz=None):
    """What wants attention for one project today. Pure; the store keeps the memory.
    A late milestone raises its own alert and never makes a project Delayed (017)."""
    status = project_status(project, today)
    project_id = project["id"]
    found = []

    def add(kind, key, **ids):
        found.append({"kind": kind, "project_id": project_id,
                      "dedupe_key": key, **ids})

    if status == "delayed":
        add("delayed", f"delayed:{project_id}:{project['expected_end']}")
    if status in ("not_started", "active", "delayed"):
        for milestone in milestones:
            target = _day(milestone["target_date"])
            if target and not milestone["achieved"] and target < today:
                add("milestone_late",
                    f"milestone_late:{milestone['id']}:{milestone['target_date']}",
                    milestone_id=milestone["id"])
    last = _day(project.get("last_activity_on"))
    if status in ("active", "delayed") and last and working_days_between(last, today) >= 5:
        add("no_activity", f"no_activity:{project_id}:{last.isoformat()}")
    ended = _day(project.get("cancelled_on") or project.get("actual_end"))
    for change in changes:
        moved_on = local_day(change["changed_at"], tz)
        if ended and moved_on and moved_on > ended:
            continue
        add("end_moved", f"end_moved:{change['id']}", end_date_change_id=change["id"])
    return found


# --- the read screens (Task 10, decisions 005, 006, 010, 012) -------------------

STATUS_ORDER = ("delayed", "active", "not_started", "completed", "cancelled")
DUE_SOON_DAYS = 14


def matches_filters(project, assignee_ids, f):
    """OR within a filter, AND between filters; an empty or absent list is no
    filter. `f` holds assignees, statuses, accounts, show_old_completed and
    `today` (the server's local date)."""
    today = f.get("today") or date.today()
    if f.get("assignees") and not set(f["assignees"]) & set(assignee_ids):
        return False
    if f.get("statuses") and project_status(project, today) not in f["statuses"]:
        return False
    if f.get("accounts") and (project.get("account") or "") not in f["accounts"]:
        return False
    return f.get("show_old_completed", False) or not is_archived(project, today)


def stats(projects, today):
    """The five numbers. Cancelled projects count nowhere; the filters do not apply."""
    counted = [p for p in projects if project_status(p, today) != "cancelled"]
    statuses = [project_status(p, today) for p in counted]
    due = 0
    for project, status in zip(counted, statuses):
        left = days_to_deadline(project, today)
        if status in ("active", "not_started") and left is not None \
                and 0 <= left <= DUE_SOON_DAYS:
            due += 1
    return {"projects": len(counted), "delayed": statuses.count("delayed"),
            "active": statuses.count("active"),
            "completed": statuses.count("completed"), "due_within_2_weeks": due}


def _span(project, today):
    """First and last day a project covers (DM-12, decision 018), or None when it
    has no dates. A finished one ends at its actual end, a Delayed one runs up to
    today (as the Gantt does), a running one to its expected end."""
    start = _day(project.get("start_date"))
    end = _day(project.get("actual_end")) or _day(project.get("expected_end"))
    if (end is not None and not project.get("actual_end")
            and project_status(project, today) == "delayed"):
        end = max(end, today)
    if start is None and end is None:
        return None
    return (start or end), (end or start)


def in_year(project, year, today):
    span = _span(project, today)
    return bool(span) and span[0] <= date(year, 12, 31) and span[1] >= date(year, 1, 1)


def judged_in_year(project, year):
    """The project's Met or Not met expectations whose `assessed_on` is in `year`."""
    return [e for e in project.get("expectations", [])
            if e["state"] in ("met", "not_met")
            and (_day(e.get("assessed_on")) or date.min).year == year]


def counts_in_year(project, year, today):
    """Decision 019: a project is on someone's Performance Tracking year when it
    runs in the year, or when an expectation on it was judged in the year."""
    return in_year(project, year, today) or bool(judged_in_year(project, year))


def _pct(part, whole):
    return round(100 * part / whole) if whole else None


def performance(person_rows, year, f, today):
    """One row per person for the year. `person_rows` is a list of
    {"person": {...}, "projects": [project dicts with "account", "expectations"]}.
    Only the status and account filters narrow it. Cancelled never count.
    An expectation counts in the year it was assessed, whatever year its project
    ran in (decision 018, QS1), and that project is listed for the year too
    (decision 019)."""
    result = []
    for entry in person_rows:
        counted = [p for p in entry["projects"]
                   if project_status(p, today) != "cancelled"
                   and (not f.get("statuses") or project_status(p, today) in f["statuses"])
                   and (not f.get("accounts") or (p.get("account") or "") in f["accounts"])]
        mine = [p for p in counted if counts_in_year(p, year, today)]
        done = [p for p in mine
                if (_day(p.get("actual_end")) or date.min).year == year]
        on_time = [p for p in done if _day(p.get("expected_end")) is not None
                   and _day(p["actual_end"]) <= _day(p["expected_end"])]
        assessed = [e for p in counted for e in p.get("expectations", [])
                    if e["state"] in ("met", "not_met")
                    and (_day(e.get("assessed_on")) or date.min).year == year]
        met = [e for e in assessed if e["state"] == "met"]
        result.append({
            "person": entry["person"], "year": year, "projects": mine,
            "accounts": sorted({p["account"] for p in mine if p.get("account")}),
            "completed": len(done), "on_time": len(on_time),
            "pct_on_time": _pct(len(on_time), len(done)),
            "assessed": len(assessed), "met": len(met),
            "pct_met": _pct(len(met), len(assessed))})
    return result


def performance_years(projects, today):
    """The years the Performance picker offers: every year any counted project
    touches (its start, ends and judged items), no gaps, and always this year.
    Cancelled projects and dates outside 2000-2100 are left out (decisions 018, 019)."""
    seen = {today.year}
    for p in projects:
        if project_status(p, today) == "cancelled":
            continue
        days = [_day(p.get(k)) for k in ("start_date", "expected_end", "actual_end")]
        days += [_day(e.get("assessed_on")) for e in p.get("expectations", [])
                 if e["state"] in ("met", "not_met")]
        seen.update(d.year for d in days if d is not None and 2000 <= d.year <= 2100)
    return list(range(min(seen), max(seen) + 1))
