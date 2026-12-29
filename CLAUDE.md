# Mastermind

Internal tool for planning software delivery from roadmap → phases →
deliverables. All data in one SQLite file.

**It was single-user and localhost-only, and as of 2026-08-21 it is neither.** A
small team plans out of one instance, served from a container; two people editing
one thing is a 409 naming the field, never a silent overwrite, and who is in
which cell is drawn as a badge. Sign-in is Keycloak's over OIDC — **a gate, not
an account model**: it keeps who can be named, and nothing else about them.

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
- `requirements/video.txt` — `numpy` + `scipy`, for `scripts/guide_video/music.py`
  only. The app, its tests and CI never import them.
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
| `app/static/calm/` | **The view the team uses**: `index.html`, `calm.js`, `calm.css`, one file each and no build step. Its test is `scripts/ui_sweep.js`. The rows below it are the classic view. |
| `app/static/index.html` | The classic view's shell. Deleting an element here is a migration — see Working style. |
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
| `scripts/ui_sweep.js`, `scripts/ui_server.py` | The new view driven through a real browser against a seeded server in a temporary folder: acts on the page, then reads the API back. Needs Playwright, so it is not in CI: run it before a change to `calm/` is merged. |
| `scripts/guide_video/` | The guide video for the operations side: `capture.js` takes the screens over made-up data (the `ui_server.py` seed), `timeline.js` is the script, `build.js` renders it. Needs Playwright, ffmpeg and `requirements/video.txt`, so it is not in CI. Its `out/` is gitignored: the MP4 is posted, never committed. |
| `scripts/wire_check.js` | Runs `bindEvents()` behind a stub DOM and names every id the frontend asks for that `index.html` does not define, and every id the code fires `change` on that no handler listens to (the hidden `#project-goal` the Goal boxes write). Node, no deps. |
| `scripts/css_check.js` | The `[hidden]`-versus-`display` trap, a `var()` with neither definition nor fallback, a rule for an id nothing creates, brace balance. Node, no deps. |
| `scripts/lock_check.js` | Two people in one sprint file: which node a hold names, what a locked one refuses, what a save owes as cells rather than blocks, a remote cell write merging into a grid being typed in, which edits `Ctrl+Z` can take back without writing over somebody else's, what a Total row refuses, and a templated goal writing back what it read without losing what is being typed. Loads both frontend files in one scope behind a stub DOM. Node, no deps. |
| `scripts/blame_check.js` | The hover tip `drawBlame` writes from `/api/blame`: a project with no history shows none on the fields `index.html` reuses, a late read's answer is dropped, a field's own hint is never taken. Loads both frontend files behind a stub DOM and answers each read when the check says. Node, no deps. |
| `Dockerfile`, `compose.yaml`, `.env.example` | How it is served to the team. One worker — the connection registry is process memory. Three mounts: `data/`, `sprints/`, `templates/`, each irreplaceable for its own reason — all three are directories, because a save renames over its target and `rename` onto a single-file bind mount is `EBUSY`. |
| `.design/*.dc.html` | The UI as artboards, plus `canvas.json`. Source only; the published canvas beside them is gitignored. |
| `data/roadmap.db` | The dataset. Gitignored. Backups — `init_db`'s and hand-made ones — go in `data/backups/`, never beside the live file. |
| `docs/` | Team-facing product docs. `guide.md` is how to use the app, by situation, and the app serves it at `/guide`: a changed button name is changed there too, and `scripts/guide_shots.js` takes its pictures again. `docs/planning/` holds the brief, the backlog and the requester's comments. |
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
and argument are in `PROMPT.md`, `feature_request.md` and `git log`. **A feature
that breaks none of these needs no exception written here**: its lines go in its
amendment and one row of the table below.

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
6. *Moved to "How a change lands" (amendment 23). The number is not reused.*
7. **No scoring people, no private views, no notifications, no writing
   outside.** *(Rewritten 2026-12-24, PROMPT.md amendment 23. It was a list of
   kinds of feature never to build; these four lines are what that list was
   for.)*
   - **No scoring or ranking people, anywhere.** Showing what somebody has open
     now is a readout; adding up what they have done, to compare them, is a
     score. A name on a thing says who to ask. The year review is the one place
     that adds up a person's work, for a conversation with them, and it does not
     rank either.
   - **Everyone sees the same thing.** No roles, no permissions, and no page that
     shows one viewer more than another. A page may be *about* one person; it is
     the same page whoever opens it. This is what makes the year review fair.
   - **No notifications.** A readout is fine: worked out when the page is read,
     and the same for everyone. It is a notification once it remembers who
     looked (dismiss, snooze, unread, "new since") or reaches out (push, email).
     **The test: does this need to remember who is looking?**
   - **Never write to an outside system.** Reading one is fine. What the app calls
     today: Keycloak to sign in, the issue hosts to read, and the review's AI box,
     which sends that page's figures.

   Anything else the old list named (comments, an activity feed, dashboards, a
   mobile layout) is **not refused and not approved**: it is asked
   for like any other feature, and has to earn its place.
8. **Nothing sums points across a window**, a chart that is only looked at
   included: that is a points-per-day constant in disguise. Two sums are not
   that: a Total inside one sprint file, which nothing reads, and the year
   review's, which looks back and which nothing plans from. Not built without asking: a forecast, a
   velocity warning, fitting work into a sprint by its points, generating
   sprints from a project's dates, and a `sprint_goal` column.

### What each built feature keeps to

Design, not non-negotiables: each line is argued in its amendment, and a new
amendment can change it. Read the amendment before touching the feature.

| Feature | Amendment | Easy to break |
|---|---|---|
| The directory (`person`) | 6 | Who can be named, nothing more: no timestamp, no preference. Who does a task is text in a sprint file, never a column. |
| Roles | 4, 6, 23 | There are none: number 7. |
| Issues | 7 | Read through, never stored; no issue linked to a deliverable; nothing derived from one. `issues_audit` logs connection settings only, with no person and no token value. |
| Who changed what (`item_version`) | 8, 15, 17 | No rule, stage or date reads it. `author` is a copy of the name. Out of the export, cleared by an import. A failed log never fails a write. |
| Sprint file history | 9, 25 | Snapshots are files in `sprints/.history/`, never rows. No blame per block: a block's index moves. A task is put back by its words and link, never its place. |
| Owner, challenge | 10 | Text only, and nothing derives from either. No owner on a phase, no challenge on a deliverable. |
| Totals in a sprint file | 11, 19, 21 | One file only, never per person, and no reader. |
| Live projects | 24 | A switch, never a stage or a `kind`, and nothing derives from it. The log has no status or reply. Hours are per project, on its own page only, never per person. A row naming one is still extra. An enhancement link is not a dependency. |
| Moved dates: reason, cause, baseline | 15, 17 | A baseline changes only by a reasoned reset. Causes are never counted per person. |
| Year review | 16, 17, 18 | Hidden, nothing stored, and nothing outside the page reads its figures. It does not rank, and causes are not counted per person here either. |
| Finishing, the person filter | 18 | Finishing reads no deliverable tick. The person is in the link only. |
| Sprint page | 19, 20, 21, 25 | A heading is never read for meaning. Carrying never writes to the ended sprint. Labels are answered in the file; nothing fills one in. |
| The two views | 25 | The new one opens at `/`, classic at `/classic`. New features go in the new one only. |
| Wins | 22 | About the work: no field for a teammate, and a name typed in the summary is only text. An example is marked as one and never stored. No reply, rating or status. |

### Secrets

- **`data/roadmap.db` holds secrets**, and so does every copy in `data/backups/`
  and any `.bak`: the sign-in secret, the session key and the issue tokens. Clear
  them on their pages before handing a copy to anybody.
- **A sign-in column is named `sso_`, an issues column `issues_`.**
  `db.settings_for_export` strips both prefixes, and that is all that keeps a
  secret out of `/api/export`. A column without its prefix walks straight into
  the file.
- **The directory and the logs stay out of the export too**: `person`,
  `item_version`, `sprint_edit` and `issues_audit` are left out by `db.export_all`
  not listing them. **The export still holds names**: a project's owner, and who
  said a win and its pictures. Do not hand one out as if it named nobody.
- **Environment only, never a column**, each for its own reason:
  `MASTERMIND_SSO=off` (the way back in when the gate is broken),
  `MASTERMIND_PUBLIC` (it decides whether the Sign-in page is gated),
  `MASTERMIND_ISSUES`, `MASTERMIND_VERSION_KEEP_DAYS` and
  `MASTERMIND_SPRINT_KEEP` (a column would travel in the export), and
  `OPENAI_API_KEY`.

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
  release version, the amendment number, the export `version` and FR numbers. Parallel branches each
  take "the next one", and an identical `13 → 14` on both merges *silently*.
  Each PR lists what it claims (the template asks). Just before merging, re-read
  `main`, and the PR merging second renumbers. CI catches a repeated amendment,
  but not a repeated export version.
- **A number is never reused**: a rule's, an FR's or a non-negotiable's. V5 is
  deleted, not dormant, and a gap means "look in `git log`".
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
- **Every merge into `main` raises the version** *(2026-12-28, at the requester's
  instruction)*: each PR adds its own `YYYY.MM.N` entry at the top of
  `app/static/releases.json`, in user words, never a line under a number already
  on `main`. A PR nobody can see on the page says so in a line. A decision PR
  does it too. CI refuses one that does not. A change whose use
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
