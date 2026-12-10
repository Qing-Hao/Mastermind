"""Fake seed data for development. Invented people and clients only (decision 007).

    python scripts/msop_seed.py --db C:/dev/msop-data/dev.db

Refuses a database that already has projects. Everything goes through the store
functions, so the same rules apply as for a person using the app. Dates are
offsets from today, so the screens look current whenever it is run.
"""

import argparse
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config, db, msop_store  # noqa: E402


class SeedError(Exception):
    pass


# handle -> (display name, password, manager, admin). All obviously fake.
PEOPLE = {
    "kx": ("Kira Xander", "fakepass-kx12345", True, True),
    "aisha": ("Aisha", "fakepass-aisha1", False, False),
    "ben": ("Ben", "fakepass-ben12345", False, False),
    "chong": ("Chong", "fakepass-chong1", False, False),
    "devi": ("Devi", "fakepass-devi123", False, False),
    "eli": ("Eli (left the team)", "fakepass-eli1234", False, False),
}
PASSWORDS = {handle: row[1] for handle, row in PEOPLE.items()}


def seed(today):
    """Build everything. `today` is the local date the offsets count from."""
    db.init_db()
    with db.connect() as connection:
        if (connection.execute("SELECT COUNT(*) FROM person").fetchone()[0]
                or connection.execute("SELECT COUNT(*) FROM project").fetchone()[0]):
            raise SeedError("this database already has people or projects; "
                            "seed an empty one")

    def day(offset):
        return (today + timedelta(days=offset)).isoformat()

    ids = {}
    for handle, (name, password, manager, admin) in PEOPLE.items():
        ids[handle] = msop_store.create_person(
            handle, name, password, is_manager=manager, is_admin=admin)["id"]
    kx = {"id": ids["kx"], "handle": "kx"}

    def project(name, lead, start, end, account, others=(), at=0, **text):
        """Offsets are days from today; `at` is when the last activity happened."""
        stamp = today + timedelta(days=at)
        made = msop_store.create_project(
            name, ids[lead], day(start), day(end), account, at=stamp, **text)
        if others:
            rows = [{"person_id": ids[lead], "role": "lead"}] + [
                {"person_id": ids[h], "role": r} for h, r in others]
            msop_store.replace_assignments(made["id"], rows, at=stamp)
        return made["id"], stamp

    def plan(pid, phases, milestones):
        for name, start, end, tasks in phases:
            phase = msop_store.create_phase(pid, name, day(start), day(end), today)
            for task, done in tasks:
                db.create_deliverable(phase["id"], task, done=done)
        for name, target, achieved in milestones:
            db.create_milestone(pid, name, target_date=day(target), achieved=achieved)

    def expect(pid, items, stamp):
        for text, state, comment in items:
            row = msop_store.create_expectation(pid, text, "kx", stamp)
            if state != "not_assessed":
                msop_store.update_expectation(
                    row["id"], {"state": state, "kx_comment": comment},
                    today, "kx", stamp)

    # Active, with a mix of expectations.
    pid, at = project("Loan Portal Revamp", "aisha", -60, 30, "Northwind Bank",
                      [("ben", "developer")], at=-1,
                      goal="Move loan applications online",
                      end_goal="Customers apply without visiting a branch",
                      problem_statement="Paper forms take nine days to process")
    plan(pid, [("Discovery", -60, -35, [("Interview staff", True), ("Map the flow", True)]),
               ("Build", -34, 10, [("Application form", True), ("Status page", False)])],
         [("Prototype signed off", -30, True), ("Pilot branch live", 15, False)])
    expect(pid, [("Applications take under two days", "met", "Pilot data confirms it"),
                 ("Staff trained before launch", "not_met", "Only half trained"),
                 ("Customer feedback survey run", "not_assessed", "")], at)
    msop_store.replace_stakeholders(pid, ["Northwind Branch Ops", "Northwind Risk"], at)
    msop_store.add_comment(pid, {"id": ids["ben"]}, "Form validation is done.", at)

    # Delayed: the deadline moved twice, each with a reason. Aisha is on two projects.
    pid, at = project("Checkout Redesign", "ben", -120, -40, "Contoso Retail",
                      [("aisha", "designer")], at=-2)
    plan(pid, [("Design", -120, -60, [("Wireframes", True)]),
               ("Build", -59, -5, [("Payment step", False), ("Receipt email", False)])],
         [("Design approved", -90, True)])
    msop_store.move_deadline(pid, day(-20), "Payment provider changed their API", kx, at)
    msop_store.move_deadline(pid, day(-5), "Waiting on the client's legal review", kx, at)
    msop_store.add_comment(pid, {"id": ids["aisha"]}, "Legal reply expected this week.", at)

    # Active, but a milestone is late (that alone never makes a project Delayed).
    pid, at = project("Inventory Sync", "chong", -45, 50, "Contoso Retail", at=-1)
    plan(pid, [("Connector", -45, 20, [("Read stock levels", True), ("Write back", False)])],
         [("Test store connected", -10, False), ("All stores live", 45, False)])
    expect(pid, [("Stock counts match within 1%", "not_assessed", "")], at)

    # Not started.
    pid, at = project("Mobile Banking Pilot", "devi", 14, 120, "Northwind Bank", at=-1)
    plan(pid, [("Scoping", 14, 40, [("Choose pilot users", False)])],
         [("Kick-off", 14, False)])

    # Active, but nobody has touched it for weeks: the bell shows no activity.
    pid, at = project("Vendor Onboarding", "devi", -40, 40, "Fabrikam Logistics",
                      [("chong", "analyst")], at=-21)

    # Completed early (finished before its expected end, still recent).
    pid, at = project("Returns Portal", "chong", -90, -5, "Contoso Retail", at=-12)
    plan(pid, [("Build", -90, -12, [("Returns form", True)])],
         [("Launch", -12, True)])
    expect(pid, [("Returns handled in one step", "met", "Shipped early")], at)
    msop_store.set_actual_end(pid, day(-12), "kx", today)

    # Completed late.
    pid, at = project("Quote Calculator", "ben", -100, -30, "Northwind Bank", at=-8)
    msop_store.move_deadline(pid, day(-30), "Pricing rules were reissued", kx, at) \
        if False else None
    expect(pid, [("Quotes match the rate card", "not_met", "Two rates were wrong")], at)
    msop_store.set_actual_end(pid, day(-8), "kx", today)

    # Cancelled, with a reason.
    pid, at = project("Partner Portal", "ben", -50, 60, "Fabrikam Logistics", at=-15)
    msop_store.cancel_project(pid, day(-15), "Client paused the programme", "kx", today)

    # An old project from last year with a leaver on it. Its expectation was
    # judged this year, after the project's own year had closed.
    last = today.year - 1
    pid = msop_store.create_project(
        "Legacy Data Migration", ids["devi"], f"{last}-03-01", f"{last}-10-31",
        "Fabrikam Logistics", at=today)["id"]
    msop_store.replace_assignments(
        pid, [{"person_id": ids["devi"], "role": "lead"},
              {"person_id": ids["eli"], "role": "developer"}], today)
    expect(pid, [("Old records archived", "met", "Checked at the year-end review")], today)
    msop_store.set_actual_end(pid, f"{last}-10-20", "kx", today)
    msop_store.set_disabled(ids["eli"], True)
    return ids


def main(argv=None):
    parser = argparse.ArgumentParser(prog="msop_seed")
    parser.add_argument("--db", required=True,
                        help="the (empty) database file to fill; MSOP_DB_PATH and .env are "
                             "ignored, so the seed can never reach a live database by accident")
    args = parser.parse_args(argv)
    try:
        msop_store.apply_db_argument(args.db)
    except msop_store.DbPathError as error:
        print(error, file=sys.stderr)
        return 2
    try:
        seed(date.today())
    except SeedError as error:
        print(f"Refused: {db._db_path} {error}", file=sys.stderr)
        return 1
    print(f"Seeded {db._db_path}. Sign in as kx / {PASSWORDS['kx']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
