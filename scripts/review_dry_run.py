"""Dry-run the year review against a copy of real data, before anyone relies on it.

    .\\.venv\\Scripts\\python.exe scripts\\review_dry_run.py
    .\\.venv\\Scripts\\python.exe scripts\\review_dry_run.py --year 2026 --data data\\roadmap.db --sprints sprints
    .\\.venv\\Scripts\\python.exe scripts\\review_dry_run.py --people "QingHao, Bernard"

PROMPT.md amendment 16. The review page reads conventions out of files people
typed by hand -- a Status that says exactly `Done`, a PIC cell naming somebody the
directory knows, a split that adds up to 100% -- and a convention that is not
followed fails *quietly*: the row just does not count. This prints, for one year,
everything that would be miscounted and why, so it can be fixed before the page
is used in a review.

**It never writes to the files it is pointed at.** The database is copied with
SQLite's own backup API and the sprint folder is copied file by file, both into a
temporary directory; every read -- and the migration the copy needs to reach the
current schema -- happens there, and the directory is deleted at the end. Running
that migration on the copy is itself a check: it is what the next deploy will do
to the real file.

`--people` adds handles to the *copy's* directory, for a machine where sign-in is
off and the directory is empty. It shows what the page would say once those
people are in the allowlist; it changes nothing real.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import date

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

DEFAULT_DATA = os.path.join(REPO_ROOT, "data", "roadmap.db")
DEFAULT_SPRINTS = os.path.join(REPO_ROOT, "sprints")

# A header that looks like it names who did the row but is not one the review
# reads -- `PIC(s)`, `Owner / PIC`. Matched loosely on purpose: this only warns.
LOOKS_LIKE_PIC = re.compile(r"\b(pic|owner|assignee|who)\b", re.I)
LOOKS_LIKE_POINTS = re.compile(r"\b(sp|points?|story|estimate)\b", re.I)
# `@Word` in a person cell. A handle with a space in it (`@Song Le`) is only found
# here by its first word, so this list is a prompt to look, not a verdict.
MENTION = re.compile(r"@([\w.-]+)")


def copy_inputs(data, sprints, workdir):
    """Copy the database and the sprint files into `workdir`. Returns the two paths."""
    db_copy = os.path.join(workdir, "data", "roadmap.db")
    os.makedirs(os.path.dirname(db_copy))
    # Read-only either way. `immutable` also stops SQLite creating the `-wal` and
    # `-shm` side files a reader otherwise leaves behind -- but it ignores a WAL,
    # so it is only used when there is none: with a server running, the newest
    # writes may still be in the WAL, and those are worth reading.
    mode = "ro" if os.path.exists(f"{data}-wal") else "ro&immutable=1"
    source = sqlite3.connect(f"file:{data}?mode={mode}", uri=True)
    destination = sqlite3.connect(db_copy)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    sprint_copy = os.path.join(workdir, "sprints")
    os.makedirs(sprint_copy)
    if os.path.isdir(sprints):
        for name in os.listdir(sprints):
            path = os.path.join(sprints, name)
            if name.endswith(".md") and os.path.isfile(path):
                shutil.copy2(path, os.path.join(sprint_copy, name))
    return db_copy, sprint_copy


def status_findings(statuses):
    """Status values that read as open but look as if somebody meant done."""
    from app.validation import DONE_WORDS, TASK_DONE

    suspicious = []
    for one in statuses:
        if one["state"] == TASK_DONE:
            continue
        words = re.findall(r"[a-z]+", one["value"].lower())
        if any(word in DONE_WORDS for word in words):
            suspicious.append(one)
    return suspicious


def table_findings(main, handles):
    """Work tables the review skips or half-reads, and @names nobody knows.

    Walks the files through `main.review_tables`, the walk the page itself
    uses, so a header that reads here reads there.
    """
    from app.validation import REVIEW_INTERRUPT

    skipped, no_points, no_reviewer, strangers = [], [], [], {}
    known = {handle.lower() for handle in handles}
    for number, name in main.sprint_files(main.SPRINTS_DIR):
        text = main.read_sprint_file(os.path.join(main.SPRINTS_DIR, name))
        for one in main.review_tables(text):
            head, original = one["head"], one["table"]["head"]
            if one["pic_at"] < 0:
                near = [original[index] for index, name in enumerate(head)
                        if LOOKS_LIKE_PIC.search(name) and name not in main.REVIEWER_COLUMNS]
                if near and one["status_at"] >= 0:
                    skipped.append({"sprint": number, "headers": near})
                continue
            # Interrupts are recorded in time, not SP, and are not reviewed --
            # no points or reviewer column is right there.
            if one["kind"] != REVIEW_INTERRUPT:
                if one["points_at"] < 0:
                    near = [original[index] for index, name in enumerate(head)
                            if LOOKS_LIKE_POINTS.search(name)]
                    no_points.append({"sprint": number, "headers": near})
                if not one["reviewer_ats"]:
                    no_reviewer.append({"sprint": number, "section": one["section"]})
            for row in one["table"]["rows"]:
                for index in [one["pic_at"]] + one["reviewer_ats"]:
                    if index >= len(row):
                        continue
                    for found in MENTION.findall(row[index]):
                        if not any(handle.startswith(found.lower()) for handle in known):
                            strangers[found] = strangers.get(found, 0) + 1
    return skipped, no_points, no_reviewer, strangers


def project_findings(review, people):
    """Owners nobody matches, projects with no planned SP, deliveries with no day."""
    from app.validation import owned_by

    unmatched = sorted({one["owner"].strip() for one in review["projects"]
                        if one["owner"].strip()
                        and not any(owned_by(one["owner"], person["handle"], person["display_name"])
                                    for person in people)})
    return {
        "unmatched_owners": unmatched,
        "no_owner": [one["name"] for one in review["projects"] if not one["owner"].strip()],
        "no_planned_sp": [one["name"] for one in review["projects"] if not one["planned_sp"]],
        "delivered_no_day": [one["name"] for one in review["projects"]
                             if one["delivered"] and not one["delivered_on"]],
        "against_plan": [one["name"] for one in review["projects"]
                         if one["delivered"] and one["delivered_against"] == "plan"],
    }


def run(year, data, sprints, extra_people=(), today=None):
    """Everything the report prints, as one dict. Reads copies only."""
    from app import db, main

    workdir = tempfile.mkdtemp(prefix="review-dry-run-")
    previous_sprints = main.SPRINTS_DIR
    try:
        db_copy, sprint_copy = copy_inputs(data, sprints, workdir)
        db.set_db_path(db_copy)
        main.SPRINTS_DIR = sprint_copy
        db.init_db()
        if extra_people:
            db.seed_people(list(extra_people))
        people = main.directory_handles()
        handles = [person["handle"] for person in people]
        review = main.build_review(year, "team", today or date.today())
        statuses = main.list_sprint_statuses()
        skipped, no_points, no_reviewer, strangers = table_findings(main, handles)
        return {
            "year": review["year"],
            "people": handles,
            "settings": review["settings"],
            "sprints": review["sprints"],
            "statuses": statuses,
            "suspicious_statuses": status_findings(statuses),
            "skipped_tables": skipped,
            "tables_without_points": no_points,
            "tables_without_reviewer": no_reviewer,
            "unknown_mentions": strangers,
            "problems": review["problems"],
            "projects": project_findings(review, people),
            "glance": review["glance"],
            "team": {key: review["work"][key] for key in ("product", "reviews")}
                    | {"platform_sp": review["work"]["platform"]["sp"],
                       "interrupt_hours": review["work"]["interrupts"]["hours"],
                       "interrupts_without_hours": review["work"]["interrupts"]["no_time"]},
            "delivered": review["delivered"],
        }
    finally:
        db.set_db_path(db.DEFAULT_DB_PATH)
        main.SPRINTS_DIR = previous_sprints
        shutil.rmtree(workdir, ignore_errors=True)


def render(found):
    """The report as text. Each section says what is wrong and what to do."""
    lines = []
    say = lines.append
    year = found["year"]
    say(f"Year review dry run for {year} -- read from copies; nothing real was written.")
    say("")

    say(f"Directory: {len(found['people'])} people"
        + (f" ({', '.join(found['people'])})" if found["people"] else ""))
    if not found["people"]:
        say("  !! Nobody is in the directory, so every done row will count for nobody.")
        say("     Add the team to the sign-in allowlist, or rerun with --people to preview.")
    say("")

    sprints = found["sprints"]
    say(f"Sprint files ending in {year}: {sprints['counted']}")
    for one in sprints["undated"]:
        say(f"  !! {one['name']}: first line has no readable dates -- left out of every year.")
    say("")

    say("Status values (a row counts only when this reads done):")
    for one in found["statuses"]:
        say(f"  {one['value']:<28} {one['count']:>5}  -> {one['state']}")
    for one in found["suspicious_statuses"]:
        say(f"  !! \"{one['value']}\" ({one['count']} rows) reads as {one['state']}, "
            "but looks as if it means done. Write exactly a done word, or ask for it to be added.")
    say("")

    if (found["skipped_tables"] or found["tables_without_points"]
            or found["tables_without_reviewer"]):
        say("Tables read differently than they may look:")
        for one in found["skipped_tables"]:
            say(f"  !! Sprint {one['sprint']}: no PIC / Owner / Assignee column "
                f"(has {', '.join(one['headers'])}) -- the whole table is skipped.")
        for one in found["tables_without_points"]:
            near = f" (has {', '.join(one['headers'])})" if one["headers"] else ""
            say(f"  !! Sprint {one['sprint']}: no SP / Points / Story Points column{near} "
                "-- its rows count with 0 SP.")
        for one in found["tables_without_reviewer"]:
            where = f" under '{one['section']}'" if one["section"] else ""
            say(f"  !! Sprint {one['sprint']}: a work table{where} has no Reviewer column "
                "-- nobody is credited a review for its rows.")
        say("")

    if found["unknown_mentions"]:
        say("@names in PIC / Reviewer cells that match nobody in the directory:")
        for name, count in sorted(found["unknown_mentions"].items(), key=lambda one: -one[1]):
            say(f"  !! @{name}: {count} cell(s)")
        say("")

    problems = found["problems"]
    say(f"Done rows that count for nobody in {year}: {len(problems)}")
    for one in problems[:50]:
        say(f"  !! Sprint {one['sprint']}: {one['task'][:40]!r} -- {one['problem']}")
    if len(problems) > 50:
        say(f"  ... and {len(problems) - 50} more")
    say("")

    projects = found["projects"]
    say(f"Projects (big = {found['settings']['big_points']} planned SP or more):")
    checks = [
        ("unmatched_owners", "Owner matches nobody in the directory -- not counted as anyone's"),
        ("no_owner", "No owner -- counted as nobody's"),
        ("no_planned_sp", "No planned SP on the Project tab -- always reads small"),
        ("delivered_no_day", "Delivered, but no checkpoint day recorded -- no lateness shown"),
        ("against_plan", "Delivered with no recorded promise -- compared with the plan instead"),
    ]
    for key, label in checks:
        if projects[key]:
            say(f"  {label}: {len(projects[key])}")
            for name in projects[key][:20]:
                say(f"      - {name}")
    delivered = found["delivered"]
    say(f"  Delivered in {year}: {delivered['count']} "
        f"({delivered['big']} big, {delivered['small']} small)")
    say("")

    team = found["team"]
    say(f"Team in {year}: product {team['product']['sp']:g} SP over {team['product']['items']} done rows, "
        f"platform {team['platform_sp']:g} SP, interrupts {team['interrupt_hours']:g} h, "
        f"{team['reviews']['count']} reviews")
    if team["interrupts_without_hours"]:
        say(f"  {team['interrupts_without_hours']} interrupt(s) with a time not in hours or minutes "
            "(a day, say) -- counted as items, not hours.")
    say("")
    say(f"{'Person':<22}{'Owned':>6}{'Big':>5}{'Deliv':>7}{'Prod SP':>9}{'Plat SP':>9}{'Reviews':>9}{'Int h':>7}")
    for one in found["glance"]:
        who = ("@" + one["handle"]) if one["in_directory"] else f"{one['display_name']} (?)"
        say(f"{who[:21]:<22}{one['owned']:>6}{one['big']:>5}{one['delivered']:>7}"
            f"{one['product_sp']:>9g}{one['platform_sp']:>9g}{one['reviews']:>9}"
            f"{one['interrupt_hours']:>7g}")
    say("")
    warnings = sum(1 for line in lines if line.lstrip().startswith("!!"))
    say(f"{warnings} warning(s). Lines marked !! are what the page would miscount or leave out.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--year", type=int, default=date.today().year)
    parser.add_argument("--data", default=DEFAULT_DATA, help="the roadmap database to read")
    parser.add_argument("--sprints", default=DEFAULT_SPRINTS, help="the sprint folder to read")
    parser.add_argument("--people", default="",
                        help="comma-separated handles to add to the copy's directory")
    parser.add_argument("--json", action="store_true", help="print the findings as JSON")
    args = parser.parse_args(argv)
    if not os.path.isfile(args.data):
        parser.error(f"no database at {args.data}")
    extra = [one.strip().lstrip("@") for one in args.people.split(",") if one.strip()]
    found = run(args.year, args.data, args.sprints, extra)
    print(json.dumps(found, indent=1, default=str) if args.json else render(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
