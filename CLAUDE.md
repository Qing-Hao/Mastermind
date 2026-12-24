# Mastermind

Internal tool for planning software delivery from roadmap → phases →
deliverables. All data in one SQLite file.

**It was single-user and localhost-only, and as of 2026-08-21 it is neither.** A
small team plans out of one instance, served from a container; two people editing
one thing is a 409 naming the field, never a silent overwrite, and who is in
which cell is drawn as a badge. Sign-in is Keycloak's over OIDC — **a gate, not
an account model**: nothing about a person is stored. See non-negotiable 7.

**This file is routing, not a record.** It says where things live, how to run
them, and how to work here. It deliberately does not describe what is already
built — the code, `git log` and `STATUS.md` are that record, and a second copy of
it here would drift. For the detail:

| Question | Read |
|---|---|
| What was asked for | `docs/planning/PROMPT.md` (the brief; its **Amendments** override its body) |
| What was decided and why | `git log`, then `STATUS.md` (gitignored, personal) |
| What is still open | `docs/planning/feature_request.md` (open + won't-build only; FR numbers never reused) |
| What the requester said | `docs/planning/comments.md` |

Elsewhere, "PROMPT.md" and "feature_request.md" name those files in
`docs/planning/` — code comments cite them by name, not path.
| How a feature actually behaves | the code — it is small and there is no framework in the way |

**What belongs in here:** working style, and the folder map that routes a change
to the right file — nothing else. A shipped feature is not written up here; it is
already in the code and `git log`, so adding it only creates a second copy to keep
in step. Before adding a section, ask which of those two jobs it does.

## Stack & commands

FastAPI + SQLite (stdlib `sqlite3`) + vanilla JS. No build step, no ORM, no
migration framework. Sign-in is one OIDC redirect and a signed cookie — no auth
framework and no session store, and `MASTERMIND_SSO=off` removes it entirely.

- `requirements/base.txt` — one runtime parsing dependency: `markdown-it-py` (4.2.0) +
  `mdit-py-plugins` (0.6.1), for the sprint editor. Not optional, not lazily
  imported. Pure Python, so still no build step. linkify stays **off** (it needs a
  third package and raises at render time without it). Also `python-dotenv`,
  which `uvicorn[standard]` already installs — named explicitly because
  `app/config.py` imports it, and a transitive dependency is not a promise.
  **Pinned exactly (`==`), because the Dockerfile installs this file** and a
  rebuild months later must be the application that was tested. Bump a line on
  purpose, then run the suite.
- `requirements/dev.txt` — `-r base.txt` plus `pytest`. Runtime and test
  are split so the image carries no test runner; `httpx` stays on the runtime
  side, because `app/auth.py` imports it for the OIDC code exchange and
  `TestClient` only happens to share it.
- `requirements/ai.txt` — `pydantic-ai`, for `scripts/sprint_review.py` only.
  Lazily imported; the app installs, serves and passes its tests without it. The
  model key is read from the environment and **never** the database. The year
  review's AI box does not need it: `app/ai.py` makes its one call over `httpx`.
- `app/static/vendor/mermaid.min.js` — the one vendored frontend file, pinned
  11.16.1, 3.4MB, lazy-loaded. Vendored rather than fetched because the app works
  offline; a test enforces that no frontend file names an external origin.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements\dev.txt   # runtime + pytest
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000   # http://127.0.0.1:8000
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests\test_business_cases.py   # the business cases alone

node scripts\map_sweep.js            # map: label/circle collisions, 1000-1530px
node scripts\map_sweep.js --tree     # map: the track hierarchy as drawn
node scripts\map_sweep.js --stages all            # ...with every rung switched on
node scripts\map_sweep.js --tracks "AI Agent"     # ...focused, as the legend filters

node scripts\wire_check.js           # frontend: ids the JS asks for, index.html lacks
node scripts\css_check.js            # frontend: the [hidden] trap, dead tokens, dead ids
node scripts\lock_check.js           # frontend: holds, locked nodes, cell writes, undo
node scripts\blame_check.js          # frontend: a field's "who changed this" tip names its own row

.\.venv\Scripts\python.exe -m pip install -r requirements\ai.txt          # optional, sprint review only
.\.venv\Scripts\python.exe scripts\sprint_review.py --history 3

docker compose up -d --build        # serve it to the team; http://127.0.0.1:8000
docker compose logs -f              # one worker, so this is the whole story
docker compose down
```

**Serving it to other people.** `compose.yaml` publishes to `127.0.0.1` until
sign-in is armed at `/auth/settings`, and opening that line to `8000:8000` is the
deliberate act of letting the office in. With the gate off, anyone who can reach
the port can read the roadmap and `POST /api/import` over it — that route is
destructive by design. Secrets come from `.env` (copy `.env.example`); the rest
of the sign-in configuration is in the database and edited on the page.

> **Run it with one worker.** `/ws` keeps its connection registry in process
> memory, so a second worker would announce a write to half the open pages and
> leave the rest silently stale. The command above is single-worker already; the
> point is not to add `--workers` to it.

> **`--reload` runs `init_db()` — and therefore `db.migrate()` — against
> `data/roadmap.db` every time a source file is saved.** A half-finished edit is
> executed the moment it hits disk; it does not need to be run deliberately, or
> even to be finished. Before touching schema, migrations or anything destructive:
> stop the server, or point it at a copy. This has already cost the real dataset
> once — 24 phases and 33 deliverables, recovered from a backup.
>
> **Check for one before you start.** Two were found running in August, and a
> reload server left open is the likeliest explanation for a dataset that changed
> when nobody was using it:
> `Get-CimInstance Win32_Process -Filter "Name like '%python%'" | Where-Object { $_.CommandLine -like '*uvicorn*' }`
>
> `init_db()` now copies the file to `data/backups/roadmap-<stamp>.db` first,
> keeping the last ten. That makes the hazard recoverable; it does not make it
> safe, because the copy is only as old as the last start.

Type checking is pyright, `basic` mode, config in `pyrightconfig.json`.
`conftest.py` exists only to put the repo root on `sys.path`.

**CI** (`.github/workflows/checks.yml`) runs on every PR, stacked ones included,
and on `main`: pytest, `pyright app/`, every `scripts/*_check.js`, the amendment
numbering, and decisions-first. A new `*_check.js` joins it by existing.
`map_sweep.js` is not in it, because it needs a server over real data.

## Layout — where work goes

| Path | What lives there |
|---|---|
| `app/validation.py` | Every rule, derived date, derived stage and summary. **Pure functions, no I/O.** The heart of the tool — business logic belongs here, not in a route. |
| `app/db.py` | Schema, CRUD, `migrate`, export/import. Rows in/out as plain dicts. The only module that touches SQLite. |
| `app/markdown.py` | Splits a markdown file into blocks, renders one to HTML, serialises a table back. **Pure functions, no I/O** — the `validation.py` genre. **Knows nothing about sprints, and must not.** |
| `app/auth.py` | The OIDC sign-in flow and its pure predicates — `is_allowed`, the claim checks, the signed cookie. The `validation.py` genre, different subject: scheduling rules do not live here and OIDC does not live there. **A gate, not an account model.** |
| `app/issues.py` | The issue reader: three host adapters, the URL/header/state shapes, normalising three payloads into one, and the configuration change log's diff. The `auth.py` genre — pure functions plus one `http_client` seam. **Reads only; nothing here writes to a host, and it knows nothing about roadmaps or sprints.** |
| `app/ai.py` | The year review's AI suggestions: the digest of the page's figures, the prompt, one OpenAI-compatible call over `httpx` behind an `http_client` seam, an in-memory reuse. The `issues.py` genre. Off without `OPENAI_API_KEY`. |
| `app/config.py` | Reads `.env` into `os.environ` at import of `app.main`, via `python-dotenv` with `override=False`. Environment beats file; does nothing under pytest, because the real `.env` holds the client secret and often `MASTERMIND_SSO=off`. |
| `app/main.py` | FastAPI routes. Thin — assembly and HTTP only, no business logic. |
| `app/static/index.html` | The shell. Deleting an element here is a migration — see Working style. |
| `app/static/signin.html`, `sso.html` | The gate's own two documents: the sign-in page and the Sign-in configuration page. Separate from the shell **so they work when the shell cannot** — no project, gate never armed, or gate armed and broken. |
| `app/static/app.js` | Frontend: shell, the views (Project / Portfolio / Map / Sprint / Issues, and the hidden Year review), all charts. ~15,700 lines. |
| `app/static/editor.js` | The Sprint tab's block editor. Its own file because `app.js` is already large; it reads `state`, `api`, `$` and `element` from there. **Knows nothing about sprints as a concept** — see the gate below. |
| `app/static/style.css` | One theme. Designed above the first chart rule, data-driven below it — see Working style. |
| `app/static/releases.json` | The release notes, newest first. The newest entry **is** the version shown beside the logo (`YYYY.MM.N`, date-shaped) — there is no second copy of the number. |
| `app/static/vendor/` | Third-party JS. Currently one file. Nothing else in the repo is vendored. |
| `tests/test_validation.py` | Rules, pure. |
| `tests/test_markdown.py` | The block model, mirroring `app/markdown.py`. The round trip is the gate. |
| `tests/test_api.py` | Acceptance criteria, via `TestClient` + `tmp_path` db. |
| `tests/test_ai.py` | The AI suggestions, mirroring `app/ai.py`. Offline — the provider is `httpx.MockTransport` behind the one seam. |
| `tests/test_issues.py` | The issue reader, mirroring `app/issues.py`. Offline — the hosts are `httpx.MockTransport` behind the one seam. |
| `tests/test_business_cases.py` | The business cases the team relies on, one test each, end to end through the API: where a project stands, what the rules report, that no date moves by itself, the export round trip, two people in one field, one sprint at a time, and who changed what. **The one test file that mirrors no module** (agreed 2026-12-11) — it cuts across all of them on purpose. A red case here means a change altered what the tool promises; discuss before editing the case. |
| `tests/test_sprint_review.py` | Sprint script — pure helpers + one `TestModel` run. Offline. |
| `tests/test_review_dry_run.py` | The year review's dry run — chiefly that the inputs are byte-identical afterwards. |
| `templates/sprint.md` | The sprint template. **Tracked by git**, unlike `sprints/`. Copied to `sprints/NN.md` on create, and editable in the Sprint tab like a sprint file. |
| `sprints/NN.md` | One markdown file per fortnight. Gitignored. **The markdown file is the one record** — there is no sprint table and no sidecar store. |
| `scripts/sprint_review.py` | Post-sprint LLM review. Optional dep, lazy import, CLI only. |
| `scripts/review_dry_run.py` | Runs the year review over **copies** of a database and a sprint folder, and lists what the page would miscount: status spellings, skipped tables, unknown `@names`, bad splits, unmatched owners. Writes nothing it reads. |
| `scripts/map_sweep.js` | The map's collision sweep and tree dump. Node, no deps — loads the real `app.js` behind a stub DOM. **The map has no test suite; this is its verification.** It drives the real filters rather than reimplementing them. |
| `scripts/wire_check.js` | Runs `bindEvents()` behind a stub DOM and names every id the frontend asks for that `index.html` does not define, and every id the code fires `change` on that no handler listens to (the hidden `#project-goal` the Goal boxes write). Node, no deps. |
| `scripts/css_check.js` | The `[hidden]`-versus-`display` trap, a `var()` with neither definition nor fallback, a rule for an id nothing creates, brace balance. Node, no deps. |
| `scripts/lock_check.js` | Two people in one sprint file: which node a hold names, what a locked one refuses, what a save owes as cells rather than blocks, a remote cell write merging into a grid being typed in, which edits `Ctrl+Z` can take back without writing over somebody else's, what a Total row refuses, and a templated goal writing back what it read without losing what is being typed. Loads both frontend files in one scope behind a stub DOM. Node, no deps. |
| `scripts/blame_check.js` | The hover tip `drawBlame` writes from `/api/blame`: a project with no history shows none on the fields `index.html` reuses, a late read's answer is dropped, a field's own hint is never taken. Loads both frontend files behind a stub DOM and answers each read when the check says. Node, no deps. |
| `Dockerfile`, `compose.yaml`, `.env.example` | How it is served to the team. One worker — the connection registry is process memory. Three mounts: `data/`, `sprints/`, `templates/`, each irreplaceable for its own reason — all three are directories, because a save renames over its target and `rename` onto a single-file bind mount is `EBUSY`. |
| `.design/*.dc.html` | The UI as artboards, plus `canvas.json`. Source only; the published canvas beside them is gitignored. |
| `data/roadmap.db` | The dataset. Gitignored. Backups — `init_db`'s and hand-made ones — go in `data/backups/`, never beside the live file. |
| `docs/` | Team-facing product docs. `docs/planning/` holds the brief, the backlog and the requester's comments. |
| `.github/` | CI (`workflows/checks.yml`) and the PR template. The template is the handoff: a PR is read by someone who has forgotten the session. |

**Keep this shape.** Extend an existing module rather than adding a file; propose
a structure change before adding anything top-level. Test files mirror the module
they cover — a new rule is tested in `test_validation.py`, not a new file. A new business case — a promise the team relies on, not a rule — goes in `test_business_cases.py`.

Two placement rules that are easy to get wrong:

- **A rule, a derived date or a summary goes in `validation.py`**, as a pure
  function taking `today` and its inputs as arguments. Reading the clock or the
  database inside it makes every test of it depend on the day it runs.
- **`markdown.py` and `editor.js` must stay ignorant of sprints.** The test a
  future reader can run: no string from `templates/sprint.md` appears in either.
  (`editor.js` names the *path* `templates/sprint.md` in the picker — a location,
  not a sprint concept.) Under that condition it is a markdown editor that happens
  to open sprint files, and the storage question stays uncommitted.

## Non-negotiables

Short list, because no commit records a decision *not* to build something. Detail
and argument are in `PROMPT.md`, `feature_request.md` and `git log`.

1. **The timeline never auto-reschedules.** Dates belong to the user. Every rule
   reports; nothing repairs. A plan may sit in a warning state forever. Layout and
   placement are user-triggered — a drop supplies the date, nothing is invented.
   The "move the later items too?" banner (PROMPT.md amendment 12) is the same
   footing: it lists every date it would write and moves nothing until Move.
2. **Write-time refusals are for malformed data only, never for scheduling
   opinions.** There are exactly four: a dependency cycle (409), a sprint file
   overlapping one on disk (409), — *added 2026-12-08, PROMPT.md amendment
   15* — a committed date moved without a reason (422 `needs_reason`), and —
   *added 2026-12-20, amendment 18* — a project ended without its words (422:
   finished with no summary, or closed with no cause or sentence; 200 characters
   at most). Each refuses to *write* something missing or bad; none repairs
   something good, the third accepts any date at all once the sentence is there,
   and the fourth accepts any words at all.
3. **Weeks and points are entered independently.** Neither derives the other.
4. **Deliverables are planning units, not tasks.** Name + description + a `done`
   tick. No estimate, no assignee, no dates, no history. Charts may *draw* the
   tick; no rule, stage or stored value may *derive* from it. If asked for an
   intermediate state, push back — an enum is where this becomes the tracker the
   brief forbids.
5. **Promotion is a write, never an inference.** An idea stays an idea until
   someone presses the button. **So is finishing** *(2026-12-20, amendment 18)*: every
   checkpoint reached reads "ready to finish", and a project is `done` only when
   someone marks it finished, with a line on what was delivered, or closes it
   without finishing, with a cause.

   **`kind` is a label of the same family as `tier`** *(added 2026-09-03)* —
   `research`, `new`, `enhancement`, `feature`, `fix`, `migration`, `''` are
   the baseline (`db.KINDS`, no `CHECK`); since 2026-12-08 the team may type any
   other word, picked like a track (PROMPT.md amendment 14). That a free word
   can be misused as a status was accepted knowingly; what still holds is below.
   Nothing derives from it: no
   rule, no stage, no date, no default. Nothing sums points across it — that is
   the points-per-day constant the capacity design forbids. And it describes the
   work, never a person: `feature` means asked for from outside, and recording
   *who* asked makes it a row keyed by a person. PROMPT.md amendment 5 carries
   the argument.
6. **Rule numbering is never reused** (V5 is deleted, not dormant; FR numbers gap
   where things shipped). A gap means "look in `git log`".
7. **Never build:** ticket tracking, comments, activity feeds, notifications,
   accounts/roles/permissions, external integrations, BI dashboards, mobile
   layouts. The one LLM script is a knowing exception, not a precedent.

   **Narrowed 2026-08-21, not dropped.** Keycloak over OIDC is now built, and it
   is *a gate, not an account model*: the app asks the realm "is this you" and
   stores nothing about the answer. Presence shows a name it was handed; it does
   not record one.

   **Narrowed again 2026-09-08 — the gate now keeps a directory.** `person`
   (`sub`, `handle`, `display_name`) is one row per person, upserted at sign-in
   and seeded from `sso_allowlist`. It answers *who can be named* and nothing
   else, so that `@handle` in a sprint file's PIC column can be picked rather than
   spelled from memory. PROMPT.md amendment 6 carries the argument.

   Still never built, and each is the line where the gate would become the tracker
   the brief forbids — **roles, permissions, per-user views**, an **assignee
   column**, per-user preferences, and any *further* row keyed by a person.
   *(`created_by` and "an audit log" stood on this list until 2026-09-17 — see the
   fourth narrowing below. A row recording **who last changed a field** is now
   built; a row recording **who owns a thing** is still refused, and the two are
   not the same. The one exception is `project.owner` — see the sixth narrowing
   below — which is a string on the project, not a row keyed by a person.)*
   Four specific traps, because the directory makes each of them one column
   away:

   - **`person` gains no timestamp.** No `last_seen`, no `first_seen`. The app
     does not record when it saw you.
   - **Assignment is markdown, never a column.** A PIC cell is text in a file;
     `deliverable` gains no `assignee`. Non-negotiable 4 is unchanged.
   - **`/api/mine` and the who-has-what dashboard derive on read**, from the
     sprint files and the handle asked about — the `/api/late` genus. No
     dismissal, no snooze, no "new since you last looked", no per-person mute.
   - **The dashboard is ungated and there is no root user.** Everyone opens the
     same page and sees the same thing. A viewer seeing more than another viewer
     is a permission.

   `person` is excluded from `/api/export` for the reason the `sso_` columns are —
   see `db.export_all`.

   **Narrowed a third time 2026-09-09 — the app reads somebody else's issue
   tracker.** An Issues page and a Sprint-tab count panel list open issues from
   configured repositories and **link out to the host** for every one of them.
   Read through, store nothing: no issue table, no cached state, no sync — the
   `/api/late` genus, reaching one hop further. Off unless
   `MASTERMIND_ISSUES` is on; environment-only and **not a column**, because the
   settings row travels in `/api/export` and a column would carry the feature into
   a deployment never meant to reach the internet. Repositories and their
   per-repo tokens are `issues_` columns, stripped from the export exactly as
   `sso_` is. PROMPT.md amendment 7 carries the argument.

   Still refused, and each is where the reader becomes the tracker: **no
   `deliverable.issue_id`** or external key of any kind, **no write-back** (no
   comment, close, label or assignment — the link out is the feature), nothing
   per-person (no "my issues", dismissal, snooze or unread count), and nothing
   derived from an issue by any rule, stage or date.

   **`issues_audit` is a real exception, bounded on purpose.** It logs changes to
   the Issues configuration — `at`, repository, field, old, new. It is allowed for
   external connection settings *only*, never for planning data; it **records no
   person**, because nothing it answers needs one; it **never records a token
   value**, only that one changed; and it is out of `/api/export`. Do not
   generalise it to anything else — `item_version` below is a separate argument,
   not this table widened.

   **Narrowed a fourth time 2026-09-17 — a roadmap row records who last changed
   each field.** `item_version` (`entity`, `entity_id`, `field`, `old_value`,
   `new_value`, `author`, `at`) is append-only, one row per field changed, and the
   hover tip on a field reads the newest row naming it. This is the audit log the
   list above refused and the `created_by` it named, **built deliberately**:
   "who moved this date" is a question the person *is* the answer to, where
   `issues_audit`'s question was settled by a timestamp alone. PROMPT.md
   amendment 8 carries the argument and is the thing to read before touching it.

   The bounds, and each is where it would become the tracker:

   - **Nothing derives from a version row.** No rule, stage, date, warning or
     chart reads one. Non-negotiable 1 is untouched.
   - **Planning rows only** — project, phase, deliverable, milestone, quarter
     goal. Not sprint files: the markdown *is* the record there, and `Ctrl+Z`
     answers "take that back".
   - **`author` is a string copy of the handle, never a foreign key.** `person`
     gains no column, no row and no timestamp.
   - **No second person-keyed row rides in on it.** No per-person filter, no
     "changes since you last looked", no notification, no digest.
   - **Out of `/api/export`, cleared by `/api/import`** — an export names people,
     and import preserves ids, so a carried-over log would attach real names to
     rows that now mean something else.
   - **A failed log never fails a write.** Gate off means an empty author.

   Retention is `MASTERMIND_VERSION_KEEP_DAYS`, default 1825 (about five years),
   `0` to switch it off; the newest row per field is never pruned. Environment-only
   and not a column, for `MASTERMIND_ISSUES`'s reason. **At that default the prune
   does not fire for years** — it is a mechanism that exists, not a bound that
   currently bites.

   **Narrowed a fifth time 2026-09-17 — a sprint file keeps its older selves.**
   `write_sprint_file` copies the current text into `sprints/.history/` before it
   overwrites, and `sprint_edit` records who saved, when, and what the save
   replaced. PROMPT.md amendment 9 carries the argument; it widens amendment 8,
   which had excluded sprint files.

   **Snapshots are files, never rows** — no sprint content enters the database,
   which is the whole of the sprint design. `sprint_files()` scans for `*.md` and
   never descends, so `.history/` is invisible to the app that made it.

   **There is no per-block blame, and that is a limit rather than a gap.** A block
   is addressed by its index and the index shifts when anyone inserts above it, so
   blame against one would be confidently wrong a week later. Per-block identity
   means changing the markdown format, which is a fresh decision.

   Also: `templates/sprint.md` is not snapshotted (git is its history); a restore
   is a write and logs itself; nothing is ever listed across files, because that
   is the activity feed still refused. Capped by `MASTERMIND_SPRINT_KEEP` per file
   (default 50, `0` unlimited), coalesced to one snapshot per file per ten minutes,
   whoever is saving *(per author until 2026-12-11, when two people in one file
   filled the cap within a minute; PROMPT.md amendment 9)*.

   **Narrowed a sixth time 2026-10-27 — a project names who answers for it, and
   a phase can raise a challenge.** `project.owner` is free text for management
   to call — a string copy, never a foreign key; `phase.challenge` is a note that
   needs discussion, never a status. PROMPT.md amendment 10 carries the argument,
   and FR-7 keeps the phase half refused. The lines: **nothing derives from
   either**; **no owner on a phase, no challenge on a deliverable**; **nothing per
   owner** (no filter, grouping, total or "my projects"); **no severity or
   resolved tick**; and **no chart reads who raised a challenge** — amendment 8's
   "no chart reads a version row" holds. Both travel in `/api/export`.

   **Widened 2026-12-08 — a date change carries why.** `item_version.reason`
   is required for a committed date (amendment 15); `phase` and `milestone` gain
   a **baseline** that is never overwritten except by an explicit, reasoned
   reset, and an **actual** date set by the tick. Nothing derives from any of
   it, and there is **no role** — anybody can do each thing with a reason.

   **Narrowed again 2026-12-08 — a year in review, per team and per person.**
   One hidden page (`#/review/<team|handle>/<year>`, in no menu, no key) counts
   what each person owned and did and what the team delivered, derived on read
   from the plan, the sprint files and the reasons in `item_version`. PROMPT.md
   amendment 16 carries the rules and the argument. The lines: **nothing is
   stored**, **nothing outside the page reads a review figure**, **nothing
   remembers who looks**, and a PIC share is **text in the cell**, never a
   column. Its AI box is the one outbound call the app makes besides Issues —
   off unless `OPENAI_API_KEY` is set, and it sends the page's figures.

   **Widened 2026-12-16 — a moved deadline names its cause.** Amendment 15's
   reason gains a `cause` picked from a short, team-extendable list
   (`item_version.cause`), which overturns 15's "no category". Read off it, on
   read: a project's slip history, a highlight on a project that keeps slipping
   for the same cause, a "dates moved since last sprint" checklist written into
   a new sprint file, and planning accuracy per quarter on the review page.
   PROMPT.md amendment 17. The lines: **causes are never counted per person** —
   who moved a date stays on each line, the sum by person is refused;
   **nothing derives from a cause, a highlight or a tick**; a highlight is not a
   rule or a stage and cannot be dismissed.

   **Changed 2026-12-20 — a project is finished by a person, and the Plan reads
   for one person.**
   - Every checkpoint reached now reads **`ready`** ("Ready to finish"), no
     longer `done`.
   - Only **Mark finished** (a required summary of what was delivered, at most
     200 characters) or **Close without finishing** (amendment 17's cause plus
     a sentence, at most 200 characters) stores `done`. How it ended is in
     `project.end_*`, which travels in the export.
   - A one-time migration keeps every project that read `done` before reading
     `done`, as plain "Done" with no words.
   - The year review's Delivered counts finished projects only.
   - The Plan's **person filter** shows what one person owns and what they
     have open sprint rows on, marked apart. This overturns amendment 10's "no
     filter by owner".

   PROMPT.md amendment 18. The lines:
   - **The button reads no deliverable tick** (non-negotiable 4).
   - **Nothing else derives from `end_*`**, beyond the project list moving
     a project ended over two weeks ago (`end_on`) into Archive.
   - **No per-person total and no saved person**: the person is in the link
     only.
   - **"Works on" is read from the sprint files each time**, and never
     stored.

   **Added 2026-12-24 — Wins.** What the team achieved, or what somebody else said
   about the work: a summary, who said it (free text, never a foreign key; empty
   for the team's own), the day, a link and up to three images, kept in the
   database and carried by `/api/export`. PROMPT.md amendment 22. The lines: **no
   field for a teammate** (a name typed in the summary is only text), and never
   counted or grouped by speaker or owner; **nothing derives from it**, the year
   review and its AI box included; **an example is marked as one and never
   stored**; and **no reply, rating, status or "new"**, which is where it becomes
   comments or an inbox.

   **A readout is not a notification, and the difference is memory.** The overdue
   bell (`GET /api/late`) counts what is past its date, derived on read from the
   rows and today. Everyone sees the same list and nothing about it is stored, so
   it is the same genus as the offline badge beside it. It becomes the forbidden
   thing the moment it remembers: a dismissal, a snooze, a "new since you last
   looked", a per-person mute — each is a row keyed by a person. Push, email and
   a history of what was late last week are out for their own reasons (external
   integration; FR-6 needs a store). **The test before adding to it: does this
   need to remember who is looking?**

   **The gate is configured on its own page, secrets included** *(changed
   2026-08-21 — it was environment-only before, and PROMPT.md amendment 4 carries
   the argument).* Client secret, session key, redirect URI override and the
   plain-http flag are `sso_` columns in the settings row; the matching
   environment variables are a fallback, read only where a column is empty.
   `db.settings_for_export` strips the whole `sso_` prefix from `/api/export`,
   which is the one line keeping a secret out of the JSON — **a sign-in column
   added without that prefix walks straight into the file.**

   **`data/roadmap.db` is therefore a secret-bearing file**, along with every copy
   in `data/backups/` and any `.bak`. Clear the secret on the page before handing
   one to anybody.

   **Two are not columns and must not become columns.** `MASTERMIND_SSO=off` is
   the recovery hatch, unreachable from inside a gate that is broken;
   `MASTERMIND_PUBLIC` decides whether the Sign-in page is itself gated, and as a
   column it could lock away the page that edits it. The AI provider key stays
   environment-only too — `OPENAI_API_KEY`, read by the CLI script and by the
   review page's AI box, never a column.
8. **Still not to be built without asking** (PROMPT.md Phase 2): sprint generation
   from a project's date range, `sprint_goal` as a column, allocating deliverables
   into sprints against velocity, the delivery forecast. And **nothing sums points
   across a window** — that is a points-per-day constant in disguise, which the
   capacity design forbids outright.

   **A sprint table's Total row is not that sum** *(added 2026-10-27, PROMPT.md
   amendment 11)*. It adds whichever columns of one table the file marks, and
   knows nothing about points. The lines: **nothing reads a Total cell** (no rule,
   warning, chart or readout; a velocity warning is not built and needs its own
   decision), and **no total crosses files**.

   **The year review is the one exception to both** *(2026-12-08, PROMPT.md
   amendment 16)*: it sums done sprint rows across a calendar year, per person.
   A look back that nothing plans from — no capacity, forecast or velocity
   warning may read it, and that is the line to hold.

   **The Sprint page's linked-versus-extra bar is the Total row split in two**
   *(2026-12-20, PROMPT.md amendment 19)*: the SP of rows with a `D-` reference
   against the rest, inside one sprint file. Nothing plans from it, it never
   crosses files and never splits by person. Its "Due soon" panel and "at
   risk" mark are readouts that write nothing, and "New sprint" copies the
   unfinished rows someone ticks without writing to the ended sprint.

   **The Sprint page is drawn in the file's own sections** *(2026-12-22,
   PROMPT.md amendment 20)*: each task table under its own heading, projects as
   parents inside it, subtasks as further lines of the task cell. A heading is
   never read for meaning, and a subtask is counted nowhere.

   **A sprint row is written first and linked after** *(2026-12-24, PROMPT.md
   amendment 21)*: Add row asks nothing, and the link is picked on the row's own
   tag, by project. It replaces amendment 19's "a row links first". A table's
   marked Total row is drawn on the page.

## How a change lands

*(Added 2026-12-11. Several sessions run at once, one per idea, and the
requester comes back to each with its context forgotten. Claude does the review.)*

- **Decisions first.** Anything that adds an amendment, or overturns or narrows a
  non-negotiable or an earlier amendment, is its own PR: `PROMPT.md` plus the
  matching `CLAUDE.md` lines, **no code**. It merges before any code relies on
  it. The code PR cites it and is reviewed as "does this match", not "is this
  right". CI refuses a PR that changes `PROMPT.md` together with `app/`, `tests/`
  or `scripts/`. This is the "stop and discuss first" rule above, with the
  discussion's outcome landing as a commit rather than in a chat.
- **One idea per PR.** If a description needs "also" or a second `###` for an
  unrelated feature, it is two PRs. Stack them (each based on the one it needs)
  rather than bundling them.
- **Shared numbers are claimed, then re-checked at merge.** These are the
  amendment number, the export `version` and FR numbers. Parallel branches each
  take "the next one", and an identical `13 → 14` on both merges *silently*.
  Each PR lists what it claims (the template asks). Just before merging, re-read
  `main`, and the PR merging second renumbers. CI catches a repeated amendment,
  but not a repeated export version.
- **A fix lands with the test that failed without it**: pytest for the API and
  rules, a `*_check.js` for the frontend. A regression caught once by hand is
  caught by CI after that.
- **The PR description is the handoff.** Fill every section of the template, for
  a reader with no memory of the session. Lead with what changes existing
  behaviour, since that is where review time belongs.
- **Before merging:** CI green on the PR's current head, numbers re-checked
  against `main`, and the description still true of the final commit.

## Working style here

- **Usable before pretty.** Given a working feature and a better-looking one, ship
  the working one. The chrome has had one deliberate design pass; **the charts are
  untouched, because their colours are data** — the split is marked in
  `style.css` and the test is whether a colour *means* something about the data.
- Python is `snake_case`; the JS follows JS convention (camelCase).
- **Every change a user can see gets a line in `app/static/releases.json`**,
  in user words — under a new `YYYY.MM.N` entry when it ships. A change whose use
  is not obvious also gets a `?` tip where it lives; one that is new *and* not
  obvious gets a "New" callout in `NEW_HINTS` (`app.js`), which expires by itself
  two releases later. What a browser has seen stays in that browser — never a
  row, because that is "new since you last looked".
- **Answer questions before changing code — ask for confirmation before editing.**
- **A new feature runs in three steps** *(added 2026-12-11, at the requester's
  instruction — the reason is the requester's time, not process for its own
  sake).*
  1. **Requirements, one question at a time.** Each question is customised to
     the feature, and says in a line where an answer would clash with logic
     already built (a rule, a stage, a non-negotiable, another open PR) before
     the requester picks. No batch of questions, no survey of options not asked
     about.
  2. **Then build alone until there is visual evidence** — a screenshot or a
     demo of it working. Build, test, run the checks and capture it, without
     progress reports. A backend-only change is shown where its effect appears
     on the page. Stop only if something found
     while building contradicts an agreed answer — one short question, not a
     guess. The blast-radius rule below still applies, but a conflict flagged
     and answered in step 1 is already discussed.
  3. **Report once, short, visuals first.** The screenshot or demo opens the
     report; then what was built, the check results, and at most a short list of
     side issues at the end.
     Name a PR by what it does, with its number in brackets — never the number
     alone. Pushing and merging still wait for the requester's word.
- **Once a design is agreed, how far to go alone depends on the blast radius.**
  *(added 2026-12-02, at the requester's instruction.)* If the change only
  *adds* — a new readout, a new offer, a new function, a new element — and no
  existing rule, stage, date, payload key, write path or test changes meaning,
  build it, verify it, and report back. If it would change what something
  already built does — a rule fires differently, a stage reads differently, an
  existing write or field changes, a test has to be edited to stay green —
  **stop and discuss first**, naming what would break. Unsure which side a change
  is on counts as the second.
- Surface architecture tradeoffs as 2–4 named options with one-line pro/con, then
  a recommendation.
- **Verify a destructive operation before it reaches the disk, not after.** The
  dev server watches these files, so saving is running. Prove out anything that
  drops, renames or rebuilds a table in a scratch database first — an in-memory
  SQLite script is thirty seconds — then write it. Being right two minutes late is
  indistinguishable from being wrong.
- **Back the data file up before schema work**, under a name that does not
  overwrite an existing backup.
- **Deleting an element from `index.html` is a frontend migration**, and nothing
  fails loudly when you get it wrong. `bindEvents()` addresses about a hundred ids;
  a `$()` that finds nothing returns **null**, the next property access throws, and
  every handler wired after that line silently never happens — including the boot
  call, the last statement in `app.js`. Run `node scripts\wire_check.js`. The tests
  are API-level and never load the page.
- **Editing `style.css` is the same kind of migration**, and quieter still. Chief
  trap: **`display` is never set on an element some code toggles with the `hidden`
  attribute** unless a `[hidden]` guard sits beside it — a class setting `display`
  outranks the UA sheet's `[hidden]`. Nine features have been broken invisibly by
  it. Run `node scripts\css_check.js`.
- Those two scripts plus `lock_check.js`, `blame_check.js` and `map_sweep.js` are the **only**
  automated reading of the frontend there is. After them, look at the page.
- **No test may reach the real `sprints/`, `templates/sprint.md` or
  `data/roadmap.db`.** Point the module-level paths at `tmp_path`.
- Commit locally as work lands. **Never push or open a PR without approval.**
- Record decisions and open items in `STATUS.md` (gitignored, personal).
- **A built feature request is deleted from `feature_request.md`, not marked
  built** — the commits and `STATUS.md` are already that record, and a backlog
  carrying it too becomes a second, staler history. Keep only what still needs
  developing, plus won't-build entries and any half of a shipped feature still
  open, reopened under its own number.
