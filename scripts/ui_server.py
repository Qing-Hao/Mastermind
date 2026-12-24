"""Serve the app over a throwaway database and sprint folder, with a known plan.

The launcher behind `scripts/ui_sweep.js`, and usable alone for a look at the
page with nothing real behind it:

    python scripts/ui_server.py --port 8765

**It never touches the real `data/` or `sprints/`.** The database path, the
sprint folder and the sprint template are pointed into a temporary folder
*before* the app starts, which is the moment `init_db()` would otherwise open
`data/roadmap.db`. There is no environment variable for either, so this is the
`tests/` arrangement (`db.set_db_path`, `main.SPRINTS_DIR`) run as a server.

Sign-in is off (`MASTERMIND_SSO=off`, set before the app is imported, so `.env`
cannot arm it). Everything is seeded through the HTTP API, the way a person
would make it, so the seed also proves those routes answer.

Prints one line, `READY <url>`, once the plan is in, then serves until killed.
The temporary folder goes with it unless `--keep` is given.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def call(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request) as response:
            text = response.read().decode()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as error:
        raise SystemExit(f"seed failed: {method} {path} -> {error.code} {error.read().decode()}")


def iso(day):
    return day.isoformat()


def monday(day):
    return day - timedelta(days=day.weekday())


def issue_hosts(request):
    """Three pretend issue hosts, in the shapes `app/issues.py` reads. No socket.

    `acme/search-service` (GitHub) has 60 open and 12 closed, one of them hostile:
    markup in its title and label, and a `javascript:` address. `data/etl`
    (GitLab) has three, one with a very long word. `git.example.test` (Forgejo)
    is down. The token `wrong` is refused by all of them.
    """
    import httpx
    if "wrong" in " ".join(request.headers.get(key, "") for key in ("authorization", "private-token")):
        return httpx.Response(401, json={"message": "Bad credentials"})
    path, params, today = request.url.path, request.url.params, date.today()
    if request.url.host == "git.example.test":
        raise httpx.ConnectError("[Errno 111] Connection refused")

    def day(ago):
        return f"{iso(today - timedelta(days=ago))}T09:00:00Z"

    if "acme" in path or "acme" in params.get("q", ""):
        rows = [{"number": n, "title": f"Search result {n} opens the wrong tab", "state": "open",
                 "html_url": f"https://github.com/acme/search-service/issues/{n}",
                 "labels": [{"name": "bug" if n % 2 else "ranking"}], "user": {"login": "mona"},
                 "comments": n % 4, "created_at": day(200 + n), "updated_at": day(n)}
                for n in range(1, 60)]
        rows.append({"number": 60, "state": "open", "html_url": "javascript:alert(1)",
                     "title": "<img src=x onerror=\"window.pwned=1\"> title & \"quotes\"",
                     "labels": [{"name": "<b>bold</b>"}], "user": {"login": "<i>eve</i>"},
                     "comments": 0, "created_at": day(9), "updated_at": day(0)})
        shut = [{**rows[n], "number": 100 + n, "title": f"Fixed long ago {n}", "state": "closed"}
                for n in range(12)]
        if path.endswith("/search/issues"):
            wanted = params["q"]
            return httpx.Response(200, json={"total_count": 60 if "state:open" in wanted
                                             else 12 if "state:closed" in wanted else 72})
        found = {"open": rows, "closed": shut}.get(params["state"], rows + shut)
        return httpx.Response(200, json=found[:int(params["per_page"])])
    if "etl" in path:
        names = ["Nightly load drops the last partition when the warehouse is resized while the "
                 "job is still writing, and nobody is told until finance asks", "Retry on a 502",
                 "Rename " + "customer_lifetime_value_v2_" * 6]
        rows = [{"iid": n + 1, "title": name, "state": "opened", "labels": ["data quality"],
                 "web_url": f"https://gitlab.com/data/etl/-/issues/{n + 1}",
                 "author": {"username": "sam"}, "user_notes_count": n,
                 "created_at": day(40), "updated_at": day(3 + n)}
                for n, name in enumerate(names)]
        rows = [] if params["state"] == "closed" else rows
        return httpx.Response(200, headers={"X-Total": str(len(rows))},
                              json=rows[:int(params["per_page"])])
    return httpx.Response(404, json={"message": "Not Found"})


def seed(base):
    """A small known plan. Every dated fact is relative to today, so it reads the
    same whenever the sweep runs: one phase late, one checkpoint late, one
    project with every checkpoint reached, one idea planned in weeks only."""
    today = date.today()
    week0 = monday(today)

    # The directory, so `@handle` resolves. The allowlist seeds `person`; it
    # does not arm anything.
    call(base, "PUT", "/api/sso", {"allowlist": "avery, jordan, sam, riley"})

    def project(**fields):
        return call(base, "POST", "/api/projects", fields)

    def phase(pid, **fields):
        return call(base, "POST", f"/api/projects/{pid}/phases", fields)

    def deliverable(qid, name, done=False):
        return call(base, "POST", f"/api/phases/{qid}/deliverables", {"name": name, "done": done})

    def milestone(pid, **fields):
        return call(base, "POST", f"/api/projects/{pid}/milestones", fields)

    # 1. Search revamp: committed, a phase past its end, a late checkpoint, a
    #    challenge, owner avery. Created as an idea, dated, then promoted, so the
    #    first dates are free and the baseline is taken at the promote.
    search = project(name="Search revamp", track="Source expansion", tier=1,
                     kind="feature", owner="avery", stage="idea",
                     start_date=iso(week0 - timedelta(weeks=6)),
                     description="Kept as written.", notes="Vendor connector ships in January.",
                     goal="Teams find a document in one query.")
    p1 = phase(search["id"], name="Index rebuild", start_date=iso(week0 - timedelta(weeks=6)),
               duration_weeks=4, effort_points=20, status="in_progress",
               challenge="Vendor API not released", description="Phase description kept.")
    d11 = deliverable(p1["id"], "Backfill job")
    d12 = deliverable(p1["id"], "Reindex script", done=True)
    p2 = phase(search["id"], name="Relevance harness", start_date=iso(week0 + timedelta(weeks=1)),
               duration_weeks=3, effort_points=13)
    d21 = deliverable(p2["id"], "Golden query set")
    m1 = milestone(search["id"], name="Beta to 10 teams", target_date=iso(today - timedelta(days=5)))
    m2 = milestone(search["id"], name="Relevance beats the old box",
                   target_date=iso(week0 + timedelta(weeks=5)))
    call(base, "PUT", f"/api/projects/{search['id']}", {"stage": "planned"})

    # 2. Design tokens: committed, on track, owner jordan, waits on Search.
    tokens = project(name="Design tokens", track="Developer experience", tier=2,
                     kind="enhancement", owner="jordan", stage="idea",
                     start_date=iso(week0 - timedelta(weeks=1)))
    p3 = phase(tokens["id"], name="Token audit", start_date=iso(week0 - timedelta(weeks=1)),
               duration_weeks=3, effort_points=8, status="in_progress")
    d31 = deliverable(p3["id"], "Colour inventory", done=True)
    d32 = deliverable(p3["id"], "Spacing inventory")
    # Planned in no sprint file: the Sprint page's Due soon panel names it.
    d33 = deliverable(p3["id"], "Type scale")
    p4 = phase(tokens["id"], name="Rollout", start_date=iso(week0 + timedelta(weeks=2)),
               duration_weeks=2, effort_points=5)
    # Due within a week after the next sprint ends (Sprint page, Due soon),
    # whatever weekday the sweep runs on: the next sprint is 4 days before
    # today + 2 weeks, so it ends about 24 days from today.
    milestone(tokens["id"], name="Tokens in the design kit",
              target_date=iso(today + timedelta(days=27)))
    call(base, "PUT", f"/api/projects/{tokens['id']}", {"stage": "planned"})
    call(base, "POST", "/api/dependencies", {"predecessor_project_id": search["id"],
                                              "successor_project_id": tokens["id"]})

    # 3. Usage export: every checkpoint reached and every phase done -- reads
    #    `ready` once the amendment 18 backend is in, `done` before it.
    usage = project(name="Usage export", track="Data", tier=2, kind="new",
                    owner="sam", stage="idea",
                    start_date=iso(week0 - timedelta(weeks=8)))
    p5 = phase(usage["id"], name="Usage schema", start_date=iso(week0 - timedelta(weeks=8)),
               duration_weeks=3, effort_points=8)
    deliverable(p5["id"], "Schema doc", done=True)
    p6 = phase(usage["id"], name="Export job", start_date=iso(week0 - timedelta(weeks=5)),
               duration_weeks=3, effort_points=8)
    deliverable(p6["id"], "Nightly export", done=True)
    m5 = milestone(usage["id"], name="Finance closes a month from it",
                   target_date=iso(week0 - timedelta(weeks=2)))
    call(base, "PUT", f"/api/projects/{usage['id']}", {"stage": "planned"})
    call(base, "PUT", f"/api/phases/{p5['id']}", {"status": "done"})
    call(base, "PUT", f"/api/phases/{p6['id']}", {"status": "done"})
    call(base, "PUT", f"/api/milestones/{m5['id']}", {"achieved": True})

    # 4. Query library: an idea, planned in weeks only, no dates.
    lib = project(name="Query library", track="Data", tier=0, kind="research",
                  owner="riley", stage="idea", goal="Analysts reuse reviewed queries.")
    for name, weeks, points in (("Catalogue the queries", 2, 10),
                                ("Library and review flow", 3, 20),
                                ("Move the dashboards", 2, 12)):
        phase(lib["id"], name=name, duration_weeks=weeks, effort_points=points)
    milestone(lib["id"], name="First team on the library")

    # 5. Client portal: committed with no dates yet (planning), no owner.
    portal = project(name="Client portal", track="Client", tier=3, stage="idea")
    phase(portal["id"], name="Discovery", duration_weeks=2, effort_points=5)
    milestone(portal["id"], name="Pilot client signed")
    call(base, "PUT", f"/api/projects/{portal['id']}", {"stage": "planned"})

    # 6-7. Two projects closed without finishing: one today, one a month ago.
    #    The project list keeps the first under Completed and archives the
    #    second by itself (amendment 18, two weeks after `end_on`). `end_on` is
    #    never typed, so the old one is backdated in the file directly.
    ended = {}
    for name, days in (("Billing cleanup", 0), ("Legacy importer", 30)):
        made = project(name=name, tier=3, stage="idea")
        call(base, "PUT", f"/api/projects/{made['id']}",
             {"stage": "done", "end_kind": "closed", "end_cause": "Priority changed",
              "end_note": "Dropped for the search work."})
        ended[name] = made["id"]
        if days:
            from app import db
            with db.connect() as connection:
                connection.execute("UPDATE project SET end_on = ? WHERE id = ?",
                                   (iso(today - timedelta(days=days)), made["id"]))

    # Quarter goal for the current quarter.
    quarter = f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    call(base, "PUT", f"/api/quarter-goals/{quarter}", {"goal": "Search beta in ten teams' hands"})

    # A current sprint file naming handles and D- references.
    sprint_start = today - timedelta(days=4)
    made = call(base, "POST", "/api/sprints", {"start": iso(sprint_start)})
    number = made.get("number")
    current = call(base, "GET", f"/api/sprints/{number}")
    text = current["text"]
    rows = (f"| Backfill job D-{d11['id']} | @jordan | @avery | 5 | HIGH | In Progress | | |\n"
            f"| Golden query set D-{d21['id']} | @sam | @jordan | 3 | MEDIUM | Not Started | | |\n"
            f"| Spacing inventory D-{d32['id']} | @avery | @riley | 2 | LOW | Done | | |\n")
    empty = "|           |     |          |     | HIGH / MEDIUM / LOW | Not Started |                      |        |\n"
    first = text.index(empty)   # index, not find: a template that moved on must stop the seed
    text = text[:first] + rows + text.replace(empty, "", 3)[first:]
    call(base, "PUT", f"/api/sprints/{number}", {"text": text, "mtime": current["mtime"]})

    # The next sprint, not started yet (amendment 19's planning mode): two
    # linked rows, two extra ones, a goal and a capacity table. Nobody here is
    # @jordan, so Home's "on your plate" for jordan is unchanged.
    upcoming = call(base, "POST", "/api/sprints", {"start": made["window"]["end"]})
    following = call(base, "GET", f"/api/sprints/{upcoming['number']}")
    text = following["text"].replace("**Sprint Goal:**", "**Sprint Goal:** Search beta in ten teams' hands", 1)
    rows = (f"| Verify counts [#D-{d11['id']}] | @sam |  | 3 | HIGH | Not Started | | |\n"
            f"| Golden set review [#D-{d21['id']}] | @avery |  | 2 | MEDIUM | Development | | |\n"
            f"| Upgrade CI runners | @riley |  | 4 | LOW | Testing | | |\n"
            f"| Fix flaky login test | @sam |  | 1 | LOW | Done | | |\n")
    first = text.index(empty)
    text = text[:first] + rows + text.replace(empty, "", 3)[first:]
    for old, new in (("| @QingHao  |                |                 |",
                      "| @sam      | 6              | 3               |"),
                     ("| @Shahirul |                |                 |",
                      "| @avery    | 10             |                 |"),
                     ("| @Song Le  |                |                 |",
                      "| @riley    | 9              |                 |"),
                     ("| @Bernard  |                |                 |       |\n", "")):
        text = text.replace(old, new, 1)
    call(base, "PUT", f"/api/sprints/{upcoming['number']}", {"text": text, "mtime": following["mtime"]})

    return {"projects": {"search": search["id"], "tokens": tokens["id"], "usage": usage["id"],
                         "library": lib["id"], "portal": portal["id"],
                         "recent": ended["Billing cleanup"], "old": ended["Legacy importer"]},
            "phases": {"index": p1["id"], "harness": p2["id"], "audit": p3["id"],
                       "rollout": p4["id"], "schema": p5["id"], "export": p6["id"]},
            "deliverables": {"backfill": d11["id"], "reindex": d12["id"], "golden": d21["id"],
                             "colour": d31["id"], "spacing": d32["id"], "typescale": d33["id"]},
            "milestones": {"beta": m1["id"], "relevance": m2["id"], "finance": m5["id"]},
            "sprint": number, "next_sprint": upcoming["number"], "quarter": quarter}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder")
    parser.add_argument("--no-seed", action="store_true", help="start empty")
    parser.add_argument("--hold-idle", type=float, default=None,
                        help="seconds of silence before a held field may be taken (default: the app's own)")
    args = parser.parse_args()

    os.environ["MASTERMIND_SSO"] = "off"
    # On, over pretend hosts (`issue_hosts`), so nothing here reaches the internet.
    # The sweep answers `/api/issues/config` itself in the cases that are not
    # about issues, so they see the ordinary deployment, which has them off.
    os.environ["MASTERMIND_ISSUES"] = "on"
    os.environ["OPENAI_API_KEY"] = ""
    folder = tempfile.mkdtemp(prefix="mastermind-ui-")
    for sub in ("data", "sprints", "templates"):
        os.makedirs(os.path.join(folder, sub))
    # LF whatever the checkout: with core.autocrlf on, Windows has this file as
    # CRLF, and the seed finds the template's empty rows by their exact text.
    with open(os.path.join(ROOT, "templates", "sprint.md"), encoding="utf-8") as handle:
        template = handle.read()
    with open(os.path.join(folder, "templates", "sprint.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(template)

    from app import db
    from app import main as app_main
    import httpx
    app_main.issues.http_client = lambda timeout=10: httpx.Client(
        transport=httpx.MockTransport(issue_hosts), timeout=timeout)
    db.set_db_path(os.path.join(folder, "data", "roadmap.db"))
    app_main.SPRINTS_DIR = os.path.join(folder, "sprints")
    app_main.SPRINT_TEMPLATE = os.path.join(folder, "templates", "sprint.md")
    if args.hold_idle is not None:
        app_main.HOLD_IDLE_SECONDS = args.hold_idle
    # Belt and braces: refuse to go on if anything still names the real files.
    real = (db.DEFAULT_DB_PATH, os.path.join(ROOT, "sprints"))
    assert db._db_path not in real and app_main.SPRINTS_DIR not in real

    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app_main.app, host="127.0.0.1", port=args.port,
                                           log_level="warning", workers=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit("server did not start")
        time.sleep(0.05)
    base = f"http://127.0.0.1:{args.port}"
    ids = {} if args.no_seed else seed(base)
    print("READY " + base + " " + json.dumps(ids), flush=True)
    try:
        while thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.should_exit = True
        if not args.keep:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
