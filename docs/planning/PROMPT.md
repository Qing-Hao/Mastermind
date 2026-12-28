# Build a Lightweight Internal Roadmap Planning Tool

## Objective

Build a lightweight internal web application that helps a product/engineering lead plan
software delivery from high-level roadmap down to sprint execution.

The long-term purpose is:

1. Plan projects and phases before committing dates
2. Estimate delivery duration based on weeks and effort
3. Visually arrange phases on a timeline
4. Manage dependencies between phases
5. Convert planned work into sprints *(Phase 2 — do not build yet)*
6. Calculate story point capacity and delivery forecast *(Phase 2 — do not build yet)*

**Build items 1–4 only.** Items 5 and 6 are documented here so the data model stays
forward-compatible, but they are explicitly out of scope for this build.

## Build priority

**Usable before pretty.** Correct data model and correct calculations first. Use plain,
unstyled or minimally-styled components. Do not invest effort in visual design, animation,
theming, or polish — the UI will be reworked once the tool is proven useful. If you find
yourself choosing between a working feature and a better-looking one, ship the working one.

## Non-goals

*(Replaced by amendment 23, which keeps three lines out of this list. The list
stays as what the brief first asked for.)*

This is NOT a replacement for Jira, Linear, or a full project management system. Do not build:

- Ticket/issue tracking, comments, mentions, or activity feeds
  *(mentions narrowed by amendment 6 — `@handle` is text in a sprint file, and
  the readout of it remembers nothing; issues narrowed by amendment 7 — the app
  reads somebody else's tracker and links out to it, stores no issue and writes
  nothing back)*
- Notifications or email
  *(narrowed by amendment 6 — a bell derived on read is a readout; email and
  anything with unread state are still out)*
- User accounts, roles, or permissions
  *(narrowed by amendments 4 and 6 — a gate, and a directory of who exists. No
  roles, no permissions.)*
- Integrations with any external system
  *(narrowed by amendment 7 — one read-only reader of repository issues, off
  unless `MASTERMIND_ISSUES` says otherwise. Nothing else reaches out.)*
- Reporting/BI dashboards
- Mobile-specific layouts

## Technical constraints

- **Single user, local.** Runs on localhost. No authentication, no multi-user concurrency.
- **File-backed persistence.** SQLite file, or a single JSON file, in a known location.
  The data file must be trivially backup-able and human-inspectable.
- **JSON export/import** of the entire dataset is required (guards against the tool being
  a dead end, and doubles as backup).
- Pick a boring, mainstream stack; state your choice and why in one line before coding.

### Conventions

- Function naming: `snake_case` where idiomatic to the language (Python, Rust, SQL);
  follow the ecosystem standard where it is camelCase (JS/TS, Go, Java). Do not fight
  the linter.
- Keep the file structure organized. Extend existing modules rather than creating a new
  file per feature. Propose a structure change before adding new top-level files.

---

## Core User Workflow

> ⚠️ **VERIFY THIS SECTION** — reconstructed from the six objectives; the original was
> truncated. Correct or replace before handing this prompt to a builder.

The user should be able to:

1. Create a **project** with a name, description, a target start date, and a **goal** —
   free text they write themselves to stay on track.
2. Add **phases** to a project. Each phase has a name, description, a duration in weeks,
   an effort estimate in story points, and a status. This is the *top-down* estimate.
3. Break a phase into **deliverables**, each with its own week and point estimate entered
   by the user. This is the *bottom-up* estimate, and it is what later converts into tasks.
4. See the rollup of those deliverables **beside** the phase's own numbers, with a warning
   when they disagree (V5). Neither number wins automatically.
5. See all phases of a project laid out on a **horizontal timeline**, positioned by start
   date and sized by duration.
6. Switch to a **portfolio view** showing every project's phases on one shared time axis,
   to spot collisions across projects.
7. **Reposition a phase** by dragging its bar in the portfolio view, or by editing its
   start date in the phase table. Dragging snaps to whole days and moves only that phase.
8. Declare that phase B **depends on** phase A, and see a visual link between them.
9. See **warnings** when the plan is internally inconsistent (see Validation rules below).
10. **Export** the whole dataset to JSON and **import** it back.

---

## Data model

Design to this shape. Names are indicative, not mandatory.

**Settings** (single row / singleton)
- `default_velocity_points_per_sprint` — integer, default 20
- `sprint_length_days` — integer, default 14 *(configurable now, used in Phase 2)*
- `v1_tolerance_pct` — float, default 5.0 — how far effort and duration may disagree
  before V1 fires
- `v5_tolerance_pct` — float, default 5.0 — how far the bottom-up rollup may disagree
  with a phase's top-down estimate before V5 fires

**Project**
- `id`, `name`, `description`
- `goal` — free text. The user's own north star for the project, re-read when the
  plan starts drifting. Never parsed or validated.
- `start_date`
- `velocity_override` — nullable; when set, overrides the global default for this project
- `created_at`, `updated_at`

**Phase**
- `id`, `project_id`
- `name`, `description`
- `start_date`
- `duration_weeks` — decimal, user-entered
- `effort_points` — integer, user-entered
- `status` — enum: `planned` | `in_progress` | `done`
- `sort_order`

`end_date` is **derived** (`start_date + duration_weeks`), never stored.

**Deliverable**
- `id`, `phase_id`
- `name`, `description`
- ~~`duration_weeks`~~, ~~`effort_points`~~ — **removed, amendment 1** (see below)
- `done` — boolean, default false — **added, amendment 2** (see below)
- `sort_order`

Deliverables are **planning units, not tasks**: no assignee, no comments, no dates
of their own. They are what gets converted into tasks in a downstream system once
the plan is agreed.

### Amendments from the requester

The rules below were changed after the brief was written. Where they conflict with
the text above, **the amendment wins** — the code follows the amendments.

1. **Deliverables carry no estimate.** `duration_weeks` and `effort_points` were
   dropped from the table. Naming what a phase produces is the point; the phase
   holds the weeks and the points. This also retires **V5** and its
   `v5_tolerance_pct` setting: with no bottom-up numbers there is nothing to roll
   up, so acceptance criterion 10 no longer applies.
2. **Deliverables carry a `done` tick.** The original text said no status, on the
   grounds that it turns the tool into a task tracker. The requester wants to
   record finished vs. still ongoing, so the table gains one boolean and nothing
   else — no owner, no timestamps, no workflow. It is deliberately a tick rather
   than an enum: the moment it grows intermediate states it has become the status
   field this section warned about. It is recorded and displayed only — it fires
   no validation rule, does not set `phase.status`, and never moves a date.
3. **Dependencies link projects, not phases.** The requester does not want links
   inside a project — the useful question across a roadmap is which whole piece of
   work has to land before another can start. `predecessor_phase_id` /
   `successor_phase_id` became `predecessor_project_id` /
   `successor_project_id`, and the table is now `project_dependency`.

   This **removes** the only check on phase order inside a project, and that was
   accepted knowingly: phases keep `sort_order` and their dates, and nothing
   cross-checks them. Requirement 4 and acceptance criteria 3 and 4 above are to
   be read as being about projects.

   **V2** now compares derived project spans: a project's start is the earliest of
   its own `start_date` and its earliest scheduled phase, its end is the latest
   phase end inside it. Neither is stored. **V3** is unchanged except that it
   walks projects, which also makes a project depending on itself a cycle of
   length one. Existing phase-level links are lifted to the projects they linked
   when a pre-version-6 file is opened or imported; links that collapse onto a
   single project are discarded.

4. **The tool is used by a team, and sign-in is Keycloak's job.** The brief says
   single user, localhost only, no auth. Two of those are now over: several people
   plan out of one instance, and it is served to them rather than to one machine.

   What was built is **a gate, not an account model**. Keycloak answers "is this
   you" over OIDC; Mastermind stores nothing about the answer — no `user` table,
   no roles, no permissions, no `created_by`, no assignee, no audit log, no
   per-user preferences. The non-goal in **Non-goals** is narrowed to exactly
   that, not dropped: the moment a row is keyed by a person, this is the tracker
   the brief forbids.

   The whole gate is configured on its own page, secrets included: the client
   secret, the cookie signing key, the redirect URI override and the plain-http
   flag are columns in the settings row, and the environment variables that used
   to hold them are read only where a column is empty. **Amended 2026-08-21** —
   they were environment-only until then, on the argument that `/api/export`
   writes the settings row to JSON. That argument was answered rather than
   abandoned: every sign-in column is named `sso_` and the whole prefix is
   stripped from the export, so the JSON carries none of it. The cost, accepted
   deliberately, is that `data/roadmap.db` and its backups are now
   secret-bearing files — clear the secret before sharing one.

   Two stay in the environment and are not columns. `MASTERMIND_SSO=off` is the
   recovery hatch, and a hatch stored inside the thing it rescues is no hatch.
   `MASTERMIND_PUBLIC` describes the socket and decides whether the Sign-in page
   itself is gated; as a column it could lock away the page that edits it.

   The AI provider key is unchanged and still environment-only — it belongs to a
   CLI script with no page to configure it on.

5. **A project says what sort of work it is.** *(Added 2026-09-03.)* The brief
   describes one shape of work — a project with phases and deliverables — and the
   roadmap drew a greenfield build and a tweak to something already live
   identically. That is fine for the team, who know which is which, and useless
   for anyone being shown the roadmap: "here is what we are working on" cannot be
   answered by a picture that says only how much there is and how late it is.

   So `project.kind`: `research`, `new`, `enhancement`, `feature`, `fix`,
   `migration`, or `''` for unclassified, which is what every project written
   before the field arrives as. *(`migration` — the same capability, somewhere
   else — and `research` — finding out whether it can be done at all — were both
   added within a day of the rest.)*
   **It is `tier`'s twin, and the reason it is safe is that it is nothing more
   than that** — a label the map filters on, the roadmap chip and the swimlane
   gutter tag, and the portfolio counts.

   The lines it must not cross, all three of which would turn a label into the
   tracker **Non-goals** forbids:

   - **Nothing derives from it.** No rule reads it, no stage or date moves
     because of it, no default is chosen by it. "Enhancements need no
     checkpoint", "a new build gets contingency" — each is the scheduling
     opinion non-negotiable 1 rules out, wearing a new field's clothes.
   - **Nothing sums points across it.** The work mix counts *projects*. A points
     total per kind is a points-per-day constant in disguise, which the capacity
     design rules out outright, and it would make one large project look like the
     whole department.
   - **It is a property of the work, never of a person.** No "who asked for it",
     no requester, no owner. `feature` means asked for from outside the team; the
     moment it records *who* asked, it is a row keyed by a person.

   No `CHECK` on the column, deliberately: this vocabulary is likelier to gain a
   word than `stage` or `tier`, and changing a `CHECK` means rebuilding the
   project table — which has cost the real dataset once. `db.KINDS` is the list
   and `main.clean_kind` is the boundary. **That call paid for itself within a
   day**, when `migration` was added: one tuple, no migration.

   The list is closed at any moment and not fixed forever, so **a word is added
   deliberately, not casually** — seven buckets a roadmap can be read through is
   useful, and twenty is a tracker's status enum with extra steps. The test is
   whether somebody being shown the roadmap would ask about the difference.

6. **The gate keeps a directory of who exists.** *(Added 2026-09-08. Narrows
   amendment 4; it does not reverse it.)* Amendment 4 said the app stores nothing
   about the answer Keycloak gives, and named a `user` table as the line. One row
   per person now exists, and this is the argument for why that row is a
   directory rather than the account model amendment 4 refused.

   **The use case is specific and the design is deliberately not general.** The
   team writes `@QingHao` into a sprint file's **PIC** and **Reviewer** columns
   already — that convention predates this and is in `templates/sprint.md`. Three
   things were wanted from it: a picker so the name is spelled the way everyone
   else spells it, a way to see the rows that name you without reading four files,
   and a page showing what everyone is carrying. All three need one thing the app
   did not have: **a list of who exists**. Nothing more.

   So `person`: `sub`, `handle`, `display_name`. Populated by upsert at sign-in
   and seeded from `sso_allowlist`, which already names everyone permitted. It
   carries no role, no permissions, no preferences, and **no timestamps** — a
   `last_seen` would be the app remembering when it saw you, which is the first
   step back toward the thing this amendment is narrowing. It is excluded from
   `/api/export` for the reason the `sso_` columns are: an export is a file handed
   to somebody, and the directory rebuilds itself from the allowlist and the next
   sign-in.

   The lines this must not cross, each of which turns a directory into the tracker
   **Non-goals** forbids:

   - **Assignment is markdown, never a column.** A `PIC` cell naming you is text
     in a file the team edits, and `deliverable` gains no `assignee`. Amendment 2's
     reasoning holds unchanged: the moment assignment is a foreign key, the
     deliverable is a ticket.
   - **Nothing remembers who looked.** `GET /api/mine` scans the sprint files and
     derives its answer from them and the handle asked about, exactly as
     `/api/late` derives from the rows and today. The bell rings while a row
     naming you is not `Done` and stops when it is. **No dismissal, no snooze, no
     "new since you last looked", no per-person mute** — each of those is a row
     keyed by a person, and each is still refused.
   - **The dashboard is not gated and there is no root user.** "What is everyone
     carrying" is one page everyone can open, grouped by person, derived from the
     same scan. A viewer who sees more than another viewer is a permission, and a
     permission is the whole of what amendment 4 refused.
   - **The directory describes people, never their work.** It answers "who can be
     named"; it never accumulates what they were named in.

   **Deliberately specific, and generalisable later.** A directory keyed to one
   realm, matched against handles typed in one team's markdown convention, is not
   a user model and should not be mistaken for the beginning of one. If this is
   ever wanted generally, the work is a fresh decision recorded here — not an
   extra column added to `person` on the grounds that the table already exists.

7. **Issues are read from where the engineers already file them.** *(Added
   2026-09-09. Narrows the "Integrations with any external system" non-goal. The
   ticket-tracking non-goal is untouched — see the lines below.)* The engineers
   log issues in their repositories. Planning happens here. The two are read at
   different times by different people, so an issue that should have shaped a
   fortnight's plan is routinely not seen until after it was needed.

   What is built is **a reader, not a tracker**. An Issues page lists what is open
   across the configured repositories, and the Sprint tab carries a panel of
   repository names and open counts so the question is in front of whoever is
   planning. Every issue on both is **a link to the host's own page** — that is
   where an issue is read properly and where it is answered. Mastermind does not
   answer it.

   **Nothing is stored.** The server asks each host at request time, normalises
   the reply and renders it; there is no issue table, no comment body, no cached
   state, no sync job. It is the genus of `/api/late` and `/api/mine`: derived on
   read, remembering nothing, identical for everyone who opens it. A stored issue
   would drift from the host silently, and a drifting copy of somebody else's
   tracker is worse than no copy.

   **Off unless the deployment asks for it.** `MASTERMIND_ISSUES` is
   environment-only and is not a column, for a reason particular to it: the
   settings row travels in `/api/export`, so a column would carry the feature
   into an environment that was never meant to reach the internet. The flag
   describes the deployment, as `MASTERMIND_SSO` and `MASTERMIND_PUBLIC` do. With
   it off the routes are absent and the frontend shows neither the tab nor the
   panel.

   **The repositories are configured on the page**, in one `issues_repos` JSON
   column: provider, base URL, owner, repository, and a **per-repo token**,
   because a self-hosted Forgejo and github.com will never share a credential.
   Read-only scope is sufficient and is what should be issued. Every column is
   named `issues_` and the whole prefix is stripped from `/api/export`, exactly
   as `sso_` is — and for the same reason, with the same trap: **a column added
   without that prefix walks its token straight into the JSON.**

   Hosts are an **adapter registry in `app/issues.py`** — GitHub, GitLab and
   Forgejo to start. A fourth host is thirty lines of code in that file, and
   deliberately not a URL-template language in a settings dialog: authentication
   and pagination differ per host, so the configurable version would not have
   covered the fourth one anyway.

   The lines this must not cross:

   - **No issue is stored, and no issue is linked to a deliverable.** `deliverable`
     gains no `issue_id`, no `issue_url`, no external key of any kind. Amendment
     2's reasoning is unchanged and is the whole point: the moment a planning unit
     points at a ticket, it is one.
   - **No write-back.** No comment, no close, no label, no assignment. The link
     out is the feature. *(Write-back was asked for on 2026-09-09 and withdrawn in
     the same conversation in favour of the link — recorded because the reason was
     cost, not principle, and a later ask should be argued fresh rather than
     treated as settled.)*
   - **Nothing per-person.** No "issues assigned to me", no dismissal, no snooze,
     no unread count, no "new since you last looked". Each is a row keyed by a
     person, and amendment 6 refuses each already.
   - **Nothing derives from an issue.** No rule reads one, no date moves because of
     one, no count feeds a stage or a warning. The panel is a readout beside the
     plan, not an input to it.

   **The one place this crosses the brief rather than narrowing it: a change log.**
   `issues_audit` records changes to the Issues configuration — when a repository
   was added, removed or edited, and which field moved. **Non-goals** and
   amendment 4 both refuse an audit log, and this is one. It is allowed here on a
   bounded argument, and the bounds are the argument:

   - It logs **configuration of an external connection only** — never a project,
     phase, deliverable, sprint file or any planning data. An audit log over the
     plan is still refused outright.
   - It records **no person**. `at`, the repository it concerns, the field, and
     the old and new values. Not who. Recording the handle was offered on
     2026-09-09 and declined: it would be the second row keyed by a person that
     amendment 6 exists to prevent, and the precedent, not the column, is the
     cost.
   - It **never records a token value.** A changed token is logged as the fact
     that it changed. The `issues_` strip keeps the settings row out of the
     export; a log of old and new values would be a second copy of the secret with
     nothing protecting it.
   - It is excluded from `/api/export`, for the reason `person` and the `sso_`
     columns are: it describes this deployment's connections, not the dataset.

   The failure it exists to catch is "a repository stopped appearing and nobody
   knows when". If it is ever asked to answer "who changed this", that is a fresh
   decision argued here — not a column added because the table already exists.

8. **A roadmap row records who last changed each of its fields.** *(Added
   2026-09-17. This is the fresh decision the last line of amendment 7 asked for,
   and it **overturns two sentences written eight days earlier**: "an audit log
   over the plan is still refused outright", and the declining of a person on
   `issues_audit`. Both stood on the reasoning below being absent. It does not
   reopen roles, permissions, per-user views or an assignee column, each of which
   amendment 6 still refuses.)*

   The request, in the requester's words on 2026-08-24 and again on 2026-09-09:
   *"versioning history, so that I know who did the last changes for the items,
   it is easier for me to follow up."* Not an activity feed and not an approval
   trail — the ordinary question of who to go and ask when a date moved.

   **Why the plan gets a person when the connection log did not.** The two look
   alike and are not. `issues_audit` answers *"a repository stopped appearing and
   nobody knows when"* — a question about the deployment, which a timestamp alone
   settles; a handle there would have bought nothing and cost the precedent. The
   plan's question is *"this phase slipped a fortnight, who moved it"*, and the
   person **is the answer**. Declining it does not narrow the feature, it deletes
   it. That is the whole of the difference, and it is why this is argued here
   rather than added to the table that already exists.

   So `item_version`: `entity`, `entity_id`, `field`, `old_value`, `new_value`,
   `author`, `at` — deliberately the shape `issues_audit` already settled on, plus
   the author. One row per field changed, every row of one write sharing a stamp,
   append-only. `author` is the handle the gate hands over, stored as a **string
   copy and never a foreign key**: `person` gains no column, no row and no
   timestamp, and a handle that leaves the directory leaves a name behind in the
   log rather than a dangling link.

   **Bounded on a knob, and the default is generous.** The newest row for a field
   is kept permanently — it is what the hover tip reads, and a field untouched
   since January must still say who set it. The history behind it expires after
   `MASTERMIND_VERSION_KEEP_DAYS`, default **1825 days, about five years**. Said
   plainly: **at that default the prune will not fire for years**, so this is a
   mechanism that exists and is provable rather than a bound that currently bites.
   `0` switches it off. Environment-only and not a column, for amendment 7's
   reason: it governs how long rows naming people are kept, and a column would
   carry one deployment's retention decision into another through `/api/export`.

   The lines this must not cross:

   - **It is read, never derived from.** No rule, stage, date, warning or chart
     may read a version row. Non-negotiable 1 is untouched: nothing reschedules
     because of who typed something, and a field's history moves no date.
   - **Planning rows only** — project, phase, deliverable, milestone, quarter
     goal. **Not sprint files**, which are markdown the team edits and whose one
     record is the file; `Ctrl+Z` already answers "take that back" there.
   - **No second person-keyed row beyond this one.** No per-person filter of the
     log, no "changes since you last looked", no notification, no digest. Each is
     the thing amendment 6 refuses, and a log of writes is not a licence for them.
   - **A revert writes its own row**, naming whoever pressed it. An untraceable
     revert would be a hole in the one thing this table exists to be.
   - **Out of `/api/export`, and cleared by `/api/import`**, for the reason
     `person` is out: an export is a file that gets emailed, and this one names
     people. Import preserves ids, so a log carried onto another dataset would
     attach real names to rows that now mean something else — which is worse than
     no history at all.
   - **A failed log never fails a write.** With the gate off the author is empty
     and reads as unknown. The record is a record, not a gate.

   **`issues_audit` keeps its own bounds.** It is still connection settings only
   and still records no person; what changes is that its comment no longer claims
   the plan can never have a log. Two tables, two arguments, neither generalising
   to the other.

9. **A sprint file keeps its older selves, and a log of who saved it.** *(Added
   2026-09-17. Widens amendment 8, which said "planning rows only — not sprint
   files". That line was written the same day and was right about the mechanism
   and wrong about the want: the question it excluded — "what did this file look
   like on Tuesday" — was the original half of FR-23 and never went away.)*

   **Why amendment 8's table cannot simply be pointed at these files.**
   `item_version` is keyed `entity / entity_id / field`, and that works because a
   phase has a stable id and named columns. A sprint file has neither. Its unit of
   editing is a **block addressed by its index**, and the index shifts the moment
   anybody inserts a block above it; table cells are `row:col` and move the same
   way. Blame against a block index a week later would be confidently wrong rather
   than politely absent, which is worse than having none. **So there is no
   per-block blame here, and that is a limit, not an oversight.**

   What is built instead is two halves that answer the question between them:

   - **The file's older selves, anonymously.** `write_sprint_file` copies the
     current text aside before it overwrites, into `sprints/.history/`. Markdown
     stays markdown: **no sprint content enters the database**, which is the whole
     of the sprint design and the reason these are files and not rows. They are
     readable and restorable by hand with the app stopped, they ride the `sprints/`
     mount that already exists, and `sprint_files()` scans for `*.md` and never
     descends, so the app cannot mistake one for a sprint.
   - **Who saved it, in `sprint_edit`.** File, when, the handle, what the save
     replaced, and the snapshot it produced. This is the half that names a person,
     and it names one for amendment 8's reason: "who do I go and ask" is the
     question, and a save with no name answers half of it.

   **Coalesced on purpose.** The editor autosaves, so one snapshot per write would
   give forty copies of one afternoon — a history nobody can read through is not a
   history. One snapshot per file per ten minutes, **whoever is saving**, and the
   most recent is always kept. *(Changed 2026-12-11; it was per author. Two people
   typing in one file alternate their autosaves, so per author opened a copy on
   nearly every save, and a minute of editing together filled the cap and pushed
   out the older history. A version now lists everybody who saved into it, which
   is all the app can honestly say about whose line was whose inside ten
   minutes; `sprint_edit` still records each save's author.)* Capped at
   `MASTERMIND_SPRINT_KEEP` per file (default 50, `0` for unlimited),
   environment-only for the reason `MASTERMIND_VERSION_KEEP_DAYS` is.

   The lines this must not cross:

   - **No per-block or per-cell blame**, for the reason above. If it is ever
     wanted, the work is stable identity inside the markdown — a change to the
     file format, and a fresh decision here.
   - **`templates/sprint.md` is not snapshotted.** It is tracked by git, which is
     already a better history than this one.
   - **Restoring is a write and logs itself**, through the same path as any other
     save. A restore that left no trace would be a hole in the only thing this
     exists to be.
   - **Nothing is listed across files.** A panel of everything that changed today
     is the activity feed **Non-goals** still refuses; you ask a file about
     itself, the way you ask a field about itself.
   - **Nothing derives from it.** No rule, no date, no warning reads a snapshot or
     an edit row, and no sprint content is parsed out of one *(except to show it
     and put it back, amendment 25)*.
   - **Out of `/api/export`**, like `item_version` and for the same reason — and
     the snapshots are not in it either, because sprint files never were.

10. **A project names who answers for it, and a phase can raise a challenge.**
    *(Added 2026-10-27. Overturns FR-7's won't-build verdict **for projects
    only** — it still stands for phases — and narrows amendment 6's "the
    directory describes people, never their work" by one string column that is
    not in the directory at all.)*

    The request, in the requester's words: owner and challenge on the project,
    *"in order for the portfolio and map has a better presentation for the upper
    management."* Asked what management needs the owner for: *"a name to call,
    just accountability. For the carries, it should come from the sprint planning
    part."* And of the challenge: *"it just raising that there is something
    potential block, need discussion or what. but instead directly deciding it as
    blocked."*

    **Why an owner is not the assignee every earlier amendment refused.** FR-7
    argued that a name on a phase is a guess made months out that then looks
    authoritative, and that it turns the roster into assignment. Both hold at the
    phase, which is why the phase still gets no owner. At the project they
    weaken: the question is *who answers for this when management asks*, which is
    settled when the project is committed and rarely moves, not *who does this
    work*, which is the fortnight's question and stays in the sprint file's `PIC`
    column. The capacity question — who carries how much — is the requester's own
    line, and it stays on the sprint side.

    So `project.owner`: free text, `''` for nobody named yet. The Details form
    offers the `person` directory as suggestions so a name is spelled the way
    everyone else spells it, and accepts a name that is not in it — a sponsor
    outside the app is a legitimate answer. **It is a string copy, never a
    foreign key**, for `item_version.author`'s reason: `person` gains no column,
    no row and no timestamp, and someone who leaves the directory leaves a name
    behind rather than a dangling link. A suggestion fills in the **display
    name** — falling back to the handle where the directory has none — because
    the reader is management, and "Aisha Rahman" is a name to call where
    `aisha` is a login. It carries no `@`, so nothing that scans for handles can
    mistake an owner for a PIC.

    **Why a challenge is not the status field amendment 2 refused.** A challenge
    is a note that asks for a discussion, not a claim about where the work
    stands. "Blocked" was considered and rejected by the requester for exactly
    that reason: it declares a state, and a declared state is one rung below a
    red/amber/green column. Whether a challenge actually blocks anything is said
    in its text — *"vendor keys late; blocks the nightly load from 2 Oct"* — and
    nowhere else.

    So `phase.challenge`: free text, `''` for none. On the phase rather than the
    project because delivery happens phase by phase and that is where something
    stalls; on the phase rather than the deliverable because the deliverable is
    the task-sized unit, and a challenge per task is the tracker.

    **Where they show.** The owner under the lane name on the Portfolio and as a
    line of the node's label on the Map — readable in a screenshot, which is how
    a roadmap reaches the people it is presented to. A challenge as a tag on the
    phase's Portfolio bar and a count on its project's Map node, the text on the
    hover. The bar keeps its status colour and gains no outline: an outline on a
    bar is a rule's warning, and a challenge is not a rule. Both in the indigo the
    map already uses for things somebody decided, tier and kind.

    An empty owner reads *no owner yet* in the Portfolio gutter, where only
    committed work is drawn and a gap is worth seeing. On the Map it draws
    nothing, for the reason an unclassified kind draws nothing: a dataset that
    has not started using the field would otherwise print the same three words
    under every node. A challenge on a finished phase **still shows** — hiding it
    by status would be the phase's status deciding what is drawn about something
    else, and clearing it is the person's job, not the tool's.

    The lines these must not cross, each of which is where a label becomes the
    tracker **Non-goals** forbids:

    - **Nothing derives from either.** No rule, stage, warning, date or headline
      count reads them. The Map's challenge count is drawn from the rows on read,
      the `/api/late` genus, and moves nothing. Non-goal 1 is untouched.
    - **No owner on a phase, no challenge on a deliverable.** FR-7 still stands
      for the one, amendment 2 for the other.
    - **Nothing per owner.** *(The filter half is overturned by amendment 18,
      for the Plan's person filter only.)* No filter by owner, no "my projects", no grouping or
      total by owner, and `/api/mine` does not read it. Each is a person-keyed
      view, which amendment 6 still refuses.
    - **No severity, no "resolved" tick, no history list on a challenge.** Each is
      a status with extra steps. A challenge that is over is cleared, and
      `item_version` already remembers that it was there.
    - **No chart reads who raised it.** Amendment 8 says no chart reads a version
      row, and that holds: the Portfolio and Map hovers carry the text only. Who
      raised it and when is on the field's own tip in the Project tab, where every
      other field's is.

    **Both travel in `/api/export`** (version 13), unlike `person` and
    `item_version`. This was asked and answered: an owner is planning text the
    team typed, like a goal, and the export is the plan. The cost, accepted
    knowingly, is that an export now names the people who answer for each
    project. A pre-13 file arrives with no owners and no challenges, which is the
    honest reading — it was written by a tool that could not record either.

    Both are logged in `item_version` with no extra work, because `project` and
    `phase` are versioned entities already.

11. **A sprint table can add up its own columns.** *(Added 2026-10-27. Clarifies
    "nothing sums points across a window" rather than narrowing it.)*

    The request: the "Planned Product SP" lines were being added up by hand every
    fortnight, and the requester wanted the table to do the arithmetic. It is
    for the requester's own planning, not for a report: *"this SP is just an
    enhancement for my own sprint planning work."*

    **Why this is not the forbidden sum.** That rule exists because a 55-point,
    six-week phase split into fortnights invents a points-per-day rate. A Total
    row invents nothing. It adds the numbers somebody typed into one table of one
    sprint file, exactly what was being done by hand, and it knows nothing about
    points: it adds whichever columns the file marks. Under the sprint design's
    gate (`markdown.py` and `editor.js` know nothing of sprints) that is the only
    shape it could take.

    The shape: the table's **last** row, labelled `**Total**`, sums each column
    whose Total cell holds a plain number. An empty or text cell is left alone. So
    the choice of columns is in the file, survives a renamed header or a
    reordered column, and reads correctly in a text editor. The row cannot be
    typed into in the app, only switched per column or unformatted. The server
    recalculates it on every write that serialises the table, so two people
    editing two cells never meet on the Total cell.

    The lines:

    - **Nothing reads a Total cell.** No rule, warning, chart, bell or readout. A
      warning comparing a sprint's total to its velocity was discussed and is
      **not built**; it would be a sprint-aware reader, so it would sit outside
      `markdown.py`, and it needs its own decision.
    - **No total crosses files.** Adding sprints together is the
      points-per-window sum, and velocity from history is FR-5's question.
    - **Plain numbers only.** `3h` and `half day` are skipped, not parsed. A unit
      grammar is a second format inside the first.

12. **A changed phase can offer to move what comes after it.** *(Added
    2026-11-19. Clarifies "never auto-reschedules" rather than narrowing it.)*

    The request: lengthening a phase left every later phase and checkpoint where
    it was, and re-dating each one by hand was the annoying part. The requester
    wanted to be *asked*, every time, and to be able to say no: *"I want it
    optional, not necessarily it is needed."*

    **Why this is not auto-rescheduling.** Nothing moves on its own. Saving a
    phase's start or weeks saves that phase and nothing else; a banner then lists
    each later item with its old and new date, and only **Move** writes them.
    That is "Lay out sequentially"'s footing: user-triggered, and every date
    written is one somebody was shown.

    The shape (`validation.shift_offer`, `POST /api/projects/{id}/shift`):

    - **Later means by date, not by row:** everything starting or targeted on or
      after the edited phase's *old* end, so a phase running alongside the next
      one moves with it.
    - **Everything moves by the same days**, so a buffer left between two phases
      survives. Shortening offers to pull items earlier the same way.
    - **Done phases and achieved checkpoints stay**, listed with the reason.
    - **The new dates are drawn in the table**, under each row's own date, with
      a tickbox to leave that row behind. The banner holds only the question and
      the buttons, and sticks under the top bar so Move stays in reach on a long
      plan. The write is all-or-nothing against the dates shown (409 if any has
      moved since), and **Undo** is the same call reversed, for fifteen seconds.
    - **"Re-place by date" is opt-in, unticked by default.** The moved rows are
      dealt back into the slots they already hold, in date order
      (`validation.reorder_by_date`), so a checkpoint dragged to the bottom as a
      gate climbs past the moved rows only, never past anything the shift did
      not touch. Off by default because it undoes an order somebody may have
      chosen on purpose; Undo puts the order back too. *(Added 2026-11-20.)*

    The lines: **never across projects** (a dependency still warns, never
    moves); **never without the banner** (no setting that makes it automatic, and
    no remembered answer, which would be a per-user preference); and **nothing
    derives from it** (it is a write of dates, logged in `item_version` like any
    other).

13. **A project has notes, and its goal follows a template.** *(Added
    2026-12-08.)*

    The request: practices change, and the requester would rather change a
    template than wait for the app to change — *"instead of keep update the app,
    I would rather to go with able to change the template, just the frontend
    change accordingly with it."* The goal is to be standardised as goal,
    objective and success criteria, modelled on how Forgejo builds issue forms
    from a template. And separately, one place for what to keep in mind about a
    project, *"expected when I first view the project"*, kept apart from
    comments so it is not lost in a thread.

    **`project.notes`** is one free-text box on the project page, under Details
    and beside the Goal. (It was first drawn above the Goal; on 2026-12-10 the
    requester chose this layout instead, to close the gap the taller Goal left
    under Details -- read-first gave way to no wasted space.)
    One per project; more than one is a conversation, and comments are a
    separate decision not yet taken.

    **`settings.project_template`** is markdown: each `## ` heading is a box on
    every project's Goal, and the text under it is that box's hint. Markdown
    rather than Forgejo's YAML because it reads the way `templates/sprint.md`
    does and needs no parser beyond a line split. Edited on the project page,
    beside the boxes it shapes, and saved for every project at once.

    **The goal is still one stored string.** The boxes are written back into it
    as `## Heading` sections, as a Forgejo form writes markdown into an issue
    body, so export, `item_version`, the 409 and presence keep working on one
    field. A goal written before the template, or under a heading the template
    has since renamed, is drawn as an extra box with its text and **never moved,
    split or renamed on anybody's behalf**; an empty box writes nothing. An extra
    box carries one button per template box, **Move this text into**: the whole
    text is appended below what that box already says, and the extra box goes.
    A write somebody presses for, on promotion's footing (non-negotiable 5) --
    nothing is split or sorted for them.

    **The Goal is one hold, not one per box.** Every project save writes and
    expects the whole goal, so per-box holds let two people type in two boxes
    and handed the second a 409 that wiped their box. A caret in any box now
    holds the Goal whole, and everyone else sees every box read-only. When a
    Goal save is refused anyway (a race, or a Take), the boxes that person had
    changed come back with their text and a "Not saved" line: leaving a Goal
    box writes it over the stored goal knowingly, and **Keep theirs** drops it.
    Never saved for them, never merged.

    **The template is guarded like a field.** Its editor states the template it
    opened with, and a save that finds another one stored is a 409 naming
    "Project template": nothing is written, the draft stays in the box, and a
    second Save replaces it knowingly. The refusal carries back only the page's
    own settings fields -- never the `sso_` row it shares a table with. The other
    settings fields send no expectation and are unguarded, as before.

    The lines: **nothing derives from either** (no rule, stage, date or
    warning); **nothing is required** — non-negotiable 2 allows two write-time
    refusals and an empty box is neither, so it is not even highlighted; and
    **one template, not one per project or per kind**, at the requester's
    choice. Both travel in `/api/export`, which is **version 14** for them; an
    older file without a template leaves the deployment's own in place.

    Seen and agreed by the requester before merge, including what every existing
    project looks like on the first morning: its goal in an "Earlier goal" box
    above empty template boxes, with the move buttons to sort it.

14. **Kinds are the team's own words.** *(Added 2026-12-08. Overturns
    amendment 5's closed list; keeps every other line amendment 5 drew.)*

    The request, in the requester's words: *"right now is static, I would
    suggest to go same mechanism as track where it will auto track repeatable
    as selection, if there is new direction they can add on, but can set
    current as the baseline."* Offered a managed list on the settings page
    instead, the requester declined it for upkeep: *"I want minimal
    maintenance ... let the user decide how to use it ... a fast pace dynamic
    app to let people adopt."*

    So `project.kind` takes any word, the way `track` does. The Kind field is
    the track's picker, flat: the six words amendment 5 named are **the
    baseline** and are always offered, at a count of zero when nothing uses
    them; anything else the team has typed is offered beside them with its
    count; typing a new word offers "new kind". `main.clean_kind` tidies
    instead of refusing -- whitespace collapsed, lower-cased, a slash dropped
    (the track's nesting mark) -- because the grouping key is the raw string
    and "Ops" beside "ops" would be two kinds of one thing. Too long is the one
    refusal left. No migration: the column never had a CHECK.

    What changed to keep it from regressing: the Map's kind filter holds the
    kinds it **hides** rather than the ones it shows, so a word typed after the
    page loaded is drawn rather than silently filtered out; a kind with no
    label of its own is its own label, and its first four letters are its tag;
    the key lists added kinds as *"added by the team"*; the work mix and the
    chips draw the baseline in its order, added kinds alphabetically, then
    unclassified.

    **Accepted knowingly:** a free word can be used as a status ("on hold",
    "blocked"). Amendment 5 warned against exactly that, and the requester
    chose adoption over the guard. The guard that remains is the one that
    matters -- **nothing derives from a kind**: no rule, stage, date or default
    reads it, and nothing sums points across it.

15. **A committed date moves only with a reason, against a promise that
    stays put.** *(Added 2026-12-08. Adds a third write-time refusal to
    non-negotiable 2; widens amendment 8 by one column; reopens FR-6.)*

    The request, in the requester's words: *"add reasoning of that changing
    the dates, this can showcase of actual delivery date shall be comply if not
    you shall need to justify it."* Asked whether the reason should be required
    or merely asked for, the requester chose **required**. Asked what "comply"
    compares against, the requester chose **the dates as they stood when the
    project was committed**. Asked for an admin who alone could take a project
    back from committed to idea -- to close the loophole of un-committing,
    re-dating and re-committing -- the requester accepted the role-free answer
    below instead: *"comes with reason then. No need admin role."*

    **The reason.** On a project whose stored stage is not `idea`, a write that
    changes a date somebody could already see -- a phase's start or weeks (weeks
    only on a dated phase), a checkpoint's target, the project's start, or
    clearing any of them -- is refused with 422 `needs_reason` unless it carries
    a `reason`. So is taking a committed project back to an idea, the shift
    banner's Move and its Undo, and the re-baseline. Giving an undated row its
    first date is a decision, not a change, and needs none. The page asks once,
    in one dialog owned by `api()`, and resends; cancelling saves nothing. The
    shift sends its own reason naming the phase it followed -- the edited phase
    carries the real one, which is what the requester asked for. The reason is
    `item_version.reason`, shown on the field's hover tip and in its history.

    **Why this is the third refusal, and still not a scheduling opinion.** Any
    date at all is accepted once the sentence is there. What is refused is a
    write that is missing something the team decided every such write must
    carry -- the same footing as the two that already exist, which refuse
    malformed writes rather than inconvenient dates.

    **The promise.** `phase.baseline_start` / `baseline_end` (the day it was
    due: its last working day, `validation.phase_due`) and
    `milestone.baseline_target`. Filled when a project crosses the commit line
    **in either direction**, and on a committed row's first date change (from
    the date it held *before* the change) or first dating. **Never overwritten**
    except by **Reset baseline** (`POST /api/projects/{id}/baseline`), which
    needs a reason, rewrites every row from the plan as it stands, and logs one
    `baseline` row on the project. That is the loophole closed without a role:
    un-committing needs a reason and leaves the promise exactly where it was.

    **The delivery.** `phase.delivered_on` and `milestone.achieved_on`: today
    when the status is set to done or the checkpoint is ticked, editable after
    (Monday's tick for Friday's work), cleared when reopened. **No backfill**:
    rows finished before this arrives say "finished, day not recorded", and
    rows promised before it have no baseline until they first move.

    **What is read off them.** `slip` (planned due minus promised) and `late`
    (delivered minus promised), in days, under each phase's end and beside each
    checkpoint. A readout -- **no rule, stage, warning or date reads any of
    this**, and non-negotiable 1 is untouched: nothing moves because it is late.

    The lines:

    - **A reason is required, never judged.** *(The "no category" half is
      overturned by amendment 17.)* No list of acceptable reasons, no
      category, no approval. Free text only, at the requester's choice.
    - **No role.** Anybody signed in can move a date with a reason, un-commit
      with a reason, and reset the baseline with a reason. Who did is on record.
    - **Amendment 8's bounds otherwise hold.** The reason lives in
      `item_version`, which still does not travel in `/api/export`; the
      baselines and actual dates are planning data and **do** travel (version
      15). Listing reasons beside the slips they explain -- the yearly review
      this was asked for alongside -- is the first thing to read a version row
      for something other than its own field's tip, and it is that review's
      decision to argue, not this one's.
    - **Known gap:** Undo after a Portfolio drop clears the dates it placed but
      not the baseline the placement recorded; a re-placement then reads as a
      slip from the undone drop. Reset baseline clears it.

16. **A year in review, for the team and for each person.** *(Added
    2026-12-08. Overturns non-negotiable 8's "nothing sums points across a
    window" and amendment 11's "no total crosses files" for this page; narrows
    amendment 10's "nothing per owner", amendment 6's "no per-person page" and
    amendment 8's "no other reader of a version row"; narrows non-negotiable 7
    by one outbound call.)*

    The request: *"a page where I can see all users on their responsibility
    through the year ... how many projects they had picked up (ownership),
    including big and small projects by story points, with a threshold of 15
    that I can adjust, how many were completed, the projects they were involved
    in ... platform or interrupt work as well. Then ... what the team achieved."*
    Asked what it is for, the requester answered **performance reviews and 1:1s,
    backed by numbers, not impressions alone**. The answers that shaped it:

    - **Two sources of SP.** The project's planned SP (its phases' points) is
      the *plan* and decides big or small. A sprint row's SP is *what happened*.
    - **Big** = planned SP at or above a threshold, default 15, edited on the
      page (`settings.review_big_points`).
    - **Owned** = named in `project.owner` (by handle or display name).
    - **A row counts only once its Status reads done.** `Finished` joins the
      done words. The Status column picks from what the files already say.
    - **SP goes to the PIC only.** Two PICs split it by the share written after
      each name -- `@QingHao 60% @Bernard 40%` -- or equally with no shares.
      **Shares must add up to 100%**; a cell that does not is flagged where it
      is typed, and the row counts for nobody, the team included, until fixed.
    - **A reviewer gets review credit, never SP**: one review per done row,
      worth `settings.review_credit` (default 1), shown on its own.
    - **Platform and interrupt work are shown apart**, as ops contribution.
      Interrupts count when written down (the table has no Status), in hours;
      a time in days is counted as an item and left out of the hours rather than
      converted by a constant nobody chose.
    - **Calendar year**, by the day a sprint ends. Undated sprint files are left
      out and counted.
    - **Delivered** = every checkpoint reached, on the last one's `achieved_on`,
      compared with the promise (amendment 15) or, where none was recorded, with
      the plan -- and said so. **The requester will tune this definition against
      real data after go-live.**
      *(Narrowed by amendment 18: only a project marked finished is
      delivered; one closed without finishing never is.)*
    - **One hidden page**, `#/review/<team or handle>/<year>`, in no menu, with a
      Team / person picker. The team view and a person's view are different
      analyses on the same page. **No key, no permission**: everyone who opens it
      sees the same thing.
    - **AI review suggestions** on both views, from the page's own figures,
      through an OpenAI-compatible endpoint (`app/ai.py`, over `httpx`). Off
      without `OPENAI_API_KEY`, which is environment-only. It describes patterns
      and suggests questions; it is told not to rate anybody.
    - **Save as PDF** is the browser's print, with the shell hidden.

    **What it overturns, knowingly.** Points are summed across sprint files and
    per person -- the thing non-negotiable 8 forbade as a points-per-day
    constant in disguise. It is allowed here because it is a *look back* that
    nothing plans from: no capacity, no forecast, no velocity warning reads it.
    Counting by owner (amendment 10) and a page per person (amendment 6) are what
    was asked for. The slips list reads version rows (amendment 8) to show each
    moved date beside its reason -- the use amendment 15 deferred to this page.

    **What still holds, and each is where it would become the tracker:**

    - **Nothing is stored.** No review table, no snapshot of a year, no cached
      figure; every open derives it again. The AI reply is reused in memory
      while the figures are unchanged, and forgotten on restart.
    - **Nothing derives from it.** No rule, stage, date, warning or chart outside
      this page reads a review figure, a share or a review credit.
    - **Nothing remembers who looks.** No per-person view settings, no "seen",
      no notification. A hidden page is not a permission.
    - **No assignee column, no person-keyed row.** Shares are text in a PIC cell;
      `person` gains nothing.
    - **The AI sends the page's figures off the machine** -- handles, project
      names, reasons. That is the one outbound call this adds, and the key is
      what switches it on.

17. **A moved deadline names its cause, and the team learns from the
    pattern.** *(Added 2026-12-16. Overturns amendment 15's "no category";
    narrows amendment 8's readers by two more; widens amendment 16 by a quarter
    view. Non-negotiables 1, 2 and 4 are untouched.)*

    The request: *"changing deadlines doesn't have much consequences of it, so
    people doesn't adhere to it."* Asked what should happen, the requester
    answered that **nothing is blocked**, but the team is **alerted to
    reconsider, so they learn how to plan**; that accountability is **sign-off
    in sprint review**; and, on how it should feel: *"more from the team
    perspective ... if really thats the project keep on running into same
    thing, it shall be highlighted so we can actually solve it ... we need to
    transparent on these."* Deadlines here are **checkpoint targets and phase
    ends** -- the rows amendment 15 already guards.

    **The cause.** Every write amendment 15 asks a reason for now also carries a
    `cause`, picked from a short list, beside the sentence: `item_version.cause`.
    The baseline list is *Scope grew*, *Estimate was off*, *Waiting on another
    team*, *People away*, *Priority changed*, *Other*; the team may add a word,
    picked like a track (amendment 14). A missing cause is the same 422
    `needs_reason` -- still a missing field, not an opinion about the date.

    **Four readouts, all derived on read:**

    - **Slip history, on the project.** The first promise, the date now, and
      every move between them: when, who, cause, sentence, days. Read from the
      version rows amendment 15 already writes.
    - **A project that keeps slipping for the same cause is highlighted** -- on
      the project, and in the team's review -- when one cause recurs on the same
      project at or above a threshold, default 2, edited on the review page
      (`settings.repeat_cause_threshold`). It names the project and the cause,
      in plain sight, because the point is to fix the cause. **It is not a rule
      and not a stage**: it does not join the V-list, colour the status or
      change what the project reads as.
    - **"Dates moved since last sprint"** -- when a sprint file is created, a
      checklist of the moves made since the previous sprint's start, one line
      each (item, days, cause, sentence, who), for the team to talk through and
      tick. **The ticks are markdown and nothing reads them**; the file's save
      history already says who ticked. Written once, at creation, by the route
      -- `markdown.py` and `editor.js` stay ignorant of it.
    - **Planning accuracy per quarter**, on the team view of the review page
      (amendment 16): of the checkpoints and phase ends due that quarter, how
      many landed on or before their promise, the median days late, and the
      causes behind the rest. **Team and project only.**

    **What still holds, and each is where it would become the tracker:**

    - **Causes are never counted per person.** No tally, ranking, share or
      chart of causes by who moved a date -- not on a person's review, not in
      the AI box's figures, not anywhere. The person who moved a date is still
      named on each line, because hiding it is not the transparency asked for;
      what is refused is the *sum*, which turns a planning lesson into a score
      and teaches people to choose the cause that protects them.
    - **A cause is required, never judged.** No approval, no "valid cause", no
      cause that is refused or costs anything. Amendment 15's "no role" holds.
    - **Nothing derives from a cause, a highlight or a tick.** No rule, stage,
      date or warning reads them; non-negotiable 1 is untouched -- a highlighted
      project moves nothing.
    - **Nothing remembers who looks.** No dismissal or snooze of a highlight; it
      goes when the pattern does (a reset baseline starts the count again).
    - **No backfill.** Moves recorded before this carry no cause and are shown as
      "no cause recorded", never guessed from the sentence.
    - **Amendment 8's export bound holds**: `item_version.cause` does not travel
      in `/api/export`. The cause list and the threshold are settings and do;
      the code PR claims the export version.

18. **A project is finished by a person, with a line on what was delivered;
    and the Plan can be read for one person.** *(Added 2026-12-20, for the calm
    redesign. Changes the derived stage: "every checkpoint reached" no longer
    reads `done`. Adds a fourth write-time refusal to non-negotiable 2. Widens
    amendment 15 by one reasoned write. Narrows amendment
    16's "Delivered". Overturns amendment 10's "no filter by owner" for one
    filter. Non-negotiables 1 and 4 are untouched.)*

    The request came while the redesign was agreed. On finishing, the requester
    said: *"mark finished button appears once every checkpoint is reached, this
    will remind them to confirm all the work is done only mark it as finished,
    if not it is not considered finished"*. On projects already complete:
    *"all previous complete project stay as it is, just they might have no
    reasoning as already passed, but for incoming they need to fill in their
    words to make it done"*. On the words: *"what was delivered, keep it short
    ... we want summary instead of paragraph"*. They chose a 200-character limit
    with a live counter. On the person filter, asked whether it shows what a
    person owns or what they work on: *"Both, marked apart"*.

    **Finishing is a write, like promotion (non-negotiable 5).** In
    `validation.project_stage`, the derived `done`, meaning every milestone
    achieved with at least one, becomes **`ready`** ("Ready to finish"). It sits
    in the same place in the order, so a ready project never reads overdue. A
    project reads `done` only from the stored stage. Two writes put it there,
    and each is one request:

    - **Mark finished.** The button shows only while the project reads `ready`.
      It needs a **summary of what was delivered**, required, at most **200
      characters**, trimmed. A missing or longer one is refused with 422, as a
      missing field.
    - **Close without finishing.** For cancelled or descoped work, at any
      stage. It needs a **cause** from amendment 17's list and a **sentence**
      of at most 200 characters, refused with 422 when missing. This is the
      manual close the stored `done` has always been. It now says so.

    **Together these are the fourth write-time refusal under non-negotiable 2:
    a project ended without its words.** Like amendment 15's, it refuses
    something missing, never a date or a judgement. Any summary at all is
    accepted.

    The project keeps how it ended in its own columns (`end_kind`: `finished`,
    `closed` or empty; `end_note`; `end_cause`; `end_on`, the day it was
    ended, written by the same write and never typed; the code PR names
    them). It does
    not use `item_version`, because a stage that read a version row would break
    amendment 8. They are planning data and travel in `/api/export`; the code PR
    claims the version. Both writes are logged in `item_version` as any field
    change is.

    **What is shown.** "Ready to finish" on the project and on Home, with its
    owner. "Done · Finished" with the summary. "Done · Closed, not finished"
    with the cause and sentence. A plain **"Done"** for anything that reached
    `done` before this amendment, with no words asked for.

    **The project list archives by itself.** *(A live project does not: amendment
    24.)* A project ended more than two
    weeks ago (14 days after `end_on`) moves from "Completed" to "Archive" in
    the project list. It is grouping in a list, not a stage: nothing is
    written, and it opens as before. A project done before this amendment has
    no `end_on` and counts from its last checkpoint's `achieved_on`, or its
    last change if it has none.

    **Nothing already complete has to be finished again.** A one-time
    migration writes stage `done`, with an empty `end_kind`, on every project
    that reads `done` the moment before it runs (every checkpoint reached, not
    an idea). It runs **once**, marked as done in the settings row. Run on every
    start, it would bring back the inference this amendment removes. A stored
    `done` from before stays as it is and reads plain "Done", even though it
    may have been a cancellation: nothing recorded which, and nothing is
    guessed.

    **Amendment 16's "Delivered"** becomes: stage `done` with `end_kind`
    `finished`, or empty from before this amendment, on the last checkpoint's
    `achieved_on`. A project closed without finishing is **never** delivered.
    It is listed apart with its cause, and it never counts toward planning
    accuracy (amendment 17).

    **The person filter (overturns amendment 10's "no filter by owner").** The
    Plan's timeline and Map take one person at a time. They show the projects
    that person **owns** (`project.owner`) and those they **have open sprint
    rows on** (a `D-` reference in a row naming them, read from the sprint
    files as `/api/sprints/links` does), marked apart: a solid mark for owns, a
    half mark for works on. It lives in the page's link, like the other
    filters.

    **What still holds, and each is where it would become the tracker:**

    - **Nothing derives from how a project ended**, beyond the stage itself and
      the review's Delivered above and the list's Archive. No rule, date or
      warning reads `end_*`, and
      **no rule, stage or button reads a deliverable tick** (non-negotiable 4):
      the button asks a person to confirm the work. It does not check it.
    - **No per-person total from the filter.** The chips count what the current
      view shows. There is no tally or ranking of people by projects, no "my
      projects" page, and no saved choice of person: the person is in the link,
      and nothing remembers who looks.
    - **The person filter stores nothing.** `deliverable` gains no assignee,
      `person` gains no column, and "works on" is read from the files each time.
    - **The summary is not a review.** No approval, no edit lock, no length
      score. 200 characters is a limit, not a target.

19. **The Sprint page plans toward the projects, and shows what is almost
    due.** *(Added 2026-12-20, for the calm redesign's Sprint page. Adds two
    readouts over one sprint file and one user-triggered copy between sprint
    files. Narrows non-negotiable 8's "nothing sums points across a window"
    for one figure inside one sprint. Non-negotiables 1, 4 and 7 are
    untouched.)*

    The requester, on the page: *"normally i will just look within this sprint
    how is the progress, then when planning for next sprint i will look into
    current sprint progress and the timeline to get a balance"*; on due work:
    *"unfinished work from this sprint and phases due soon, this could be
    helpful, reminding me what is almost up to raise the priority of it"*; and
    on engineers' own tasks: *"i want recognise their effort along the way
    also ... from my perspective, they are not contributing towards the
    project but extra"*.

    **A row links first.** Adding a row asks which deliverable it serves,
    listing deliverables by their phase's end, soonest first. "No deliverable,
    it's extra work" is one click and writes an ordinary row with no `D-`
    reference. A row with a `D-` reference is **linked**; any other row is
    **extra**, in whichever table of the file it sits. The page never reads a
    heading for meaning: only the first line of a sprint file does.

    **Linked versus extra.** The page draws one bar: the `SP` cells of linked
    rows against those of extra rows, inside **one sprint file**. It is the
    Total row's genus (amendment 11) split in two, not a window sum: nothing
    plans from it, no rule or warning reads it, it is never added across files
    and never per person.

    **Due soon, while planning.** Beside a sprint that has not started, a panel
    lists the phases ending before it ends and the checkpoints due within a
    week after; under each phase, its deliverables that no sprint row
    references, each with **+ Add row**, which writes a linked row. Derived on
    read from the plan and the sprint files, like `/api/late`; it raises no
    priority and adds nothing by itself.

    **At risk, during the sprint.** Rows are grouped under the deliverable
    they reference. A deliverable reads **at risk** when its phase ends before
    the sprint does and one of its rows is not done. It is a readout: it moves
    no date and writes no status, and nothing else reads it.

    **Carrying unfinished work.** "New sprint" lists the previous sprint's rows
    that are not done, all ticked. Unticked rows are left behind; ticked ones
    are copied into the new file with their PIC, SP and reference *(and more
    since amendment 25)*. **The
    ended sprint is not written to**: what slipped stays as it was recorded,
    and a row done later is counted once, in the sprint where it is done.

    **What else the page shows**, each read from the file or the plan, none
    stored: the sprint goal, each person's available days beside the names of
    their open rows (no sum per person), and the open-issue count, linking out
    as amendment 7 does.

    **What still holds:**

    - **No per-person total.** No SP done per person, no ranking, no
      scoreboard; the year review (amendment 16) stays the one exception.
    - **No allocation against velocity** (non-negotiable 8): the page suggests
      nothing to fit a capacity, and the bar is not a capacity.
    - **No board.** Rows are not dragged between status columns; a status is
      text in a cell (non-negotiable 7).
    - **The deliverable tick is untouched** (non-negotiable 4): at risk reads
      row statuses and the phase's date, never the tick.

20. **The Sprint page is drawn in the file's own sections, with projects as
    parents inside them.** *(Added 2026-12-22. Replaces one paragraph of
    amendment 19, "At risk, during the sprint", which grouped rows under their
    deliverable. The rest of 19 stands. No non-negotiable is touched.)*

    The requester, after trying the page: *"i thought there is still the parent
    children design? because we can separate different work project more
    cleanly, and also like platform work and unplanned work"*, then *"group by
    project"* and *"i want it these 3 distinct sections as well"*.

    **Sections are the file's task tables.** Each table with a PIC column is one
    section, in file order, under its own heading: with the shipped template,
    Product Work, Enablement / Platform Work and Unplanned / Interrupt Work.
    All of them are drawn in both modes, an empty one included, so there is
    always somewhere to put unplanned work. The heading is a label and is still
    never read for meaning: a team that renames or adds a table gets that
    section, and nothing depends on the three names.

    **Projects are the parents inside a section.** A row with a `D-` reference
    sits under the project that deliverable belongs to; a row with none sits
    after them as extra work. A row never leaves the table it was written in,
    so a linked row in the platform table is under its project *there*. A
    reference to a deliverable no longer in the plan is grouped and named so.

    **At risk moves to the row.** The rule is amendment 19's, unchanged. What
    changes is where it reads: on the row's own `D-` tag, with the count beside
    the project's name, instead of on a deliverable's heading.

    **Subtasks are the children of a row.** The editor already writes them, as
    further lines of the task cell. The page draws them under the task, each
    with its tick, and writes one line at a time: the other lines of the cell
    go back exactly as they were read. A subtask is text in a cell. It has no
    status, points, date or PIC of its own, and is not counted anywhere. A line
    naming a `D-` or `M-` is shown and not ticked here, because that tick
    belongs to the plan.

    **What still holds:** no SP per project or per section is shown, the one bar
    is still linked against extra inside one file, nothing sums across files or
    per person, and non-negotiable 4 stands: a deliverable gains nothing.

21. **A sprint row is written first and linked after.** *(Added 2026-12-24.
    Replaces one paragraph of amendment 19, "A row links first". The rest of 19
    and all of 20 stand. No non-negotiable is touched.)*

    The requester, after the team tried the page: *"Add row, cannot add extra,
    only allow deliverables selection. I dont want this"*, and *"Deliverables
    choosing based on project"*.

    Amendment 19 made **Add row** open a list of every deliverable, with "it's
    extra work" as the last line of it. On a real plan that line is below the
    fold, so the page read as refusing extra work.

    **Add row adds an empty row**, in the table it was pressed in, with the
    caret in Task. It asks nothing. Until it is linked the row is **extra**, as
    19 defines it: the grey tag says so and is where a deliverable is picked.

    **The picker goes by project.** It lists projects first and then the chosen
    project's deliverables under their phases, with the due note 19 describes. A
    row already linked opens on its own project. Typing searches every project.

    **A table's Total row is drawn again** (amendment 11), for a table whose file
    marks one: *"Total for sprint gone"*. This narrows amendment 20's "no SP per
    section": the sum of one marked table is shown, and still none per project
    and none per person. Amendment 11's lines hold: nothing reads a Total, and
    no total crosses files.

    **What still holds:** linked and extra mean what they meant, the bar is
    unchanged, and "Due soon" still adds a linked row, because there the
    deliverable is what was pressed.

22. **Wins: what the team achieved, and what others said about it.** *(Added
    2026-12-24 as "good feedback"; renamed and widened the same day, before any
    of it was built into `main`. A new kind of record. Non-negotiable 7's
    "comments" and "activity feeds" stay refused, and the lines below are where
    this would become either.)*

    The requester: *"no place to collect good feedback (summary, evidence
    screenshot or other, who are saying this)"*; then, on what would make people
    use it: *"call it Wins, team can add their own, the wins can be a milestone
    the team achieved, or something we get recognised by the others, it must
    give some examples for the people so they start sharing it"*.

    **A win is one of two things**: something the team achieved, or recognition
    from somebody else. It has:

    - a **summary**, required, at most 500 characters;
    - **who said it**, free text: a name, a team, a customer. Filled in for
      recognition and empty for the team's own. Usually somebody outside the
      directory, so a string and never a foreign key, as `project.owner` is
      (amendment 10). **There is no stored "kind"**: whether somebody is named is
      what tells the two apart, so the two cannot disagree;
    - the **day**, today unless changed;
    - **something to show for it**, optional: one link, and up to three images
      (PNG, JPEG, GIF or WebP, 2 MB each);
    - the **project** it is about, or none, for the team as a whole.

    **Examples are part of the feature, not decoration.** An empty page shows
    what a win looks like, of both sorts, small ones included; the form offers
    ways to begin a sentence. An example is always marked as one, is never
    stored, and never counts as an entry.

    **Where.** One Wins page listing every entry, newest first, filtered by
    project; and the same entries on the project they are about, where one is
    added with the project already filled in. A project that is deleted leaves
    its wins behind, about no project.

    **Images live in the database**, so one file is still the whole dataset
    (Data model). They travel in `/api/export` with the rest, because an export
    that dropped them would not restore what was wiped. A large picture is made
    smaller in the browser before it is sent.

    **The lines:**

    - **It is about the work, not a teammate.** There is no "who is this praise
      for" field, and nothing is counted, grouped or ranked by speaker or by
      owner. Whoever writes the entry may put a teammate's name, or "the team",
      in the summary: that is text, and nothing reads it. *(Asked whether an
      entry should credit a teammate, the requester chose this: "keep feedback
      about the work only, as i can add in the alias".)*
    - **Nothing derives from it.** No rule, stage, date, warning, chart or
      review figure reads an entry, and the AI box is not sent one. A reached
      checkpoint does not become a win by itself: somebody shares it. The message
      that a checkpoint was reached may offer to, once, with the sentence begun.
    - **Not a conversation.** No reply, reaction, rating, status or
      notification; no "new since you last looked".
    - **Not an inbox for requests.** A complaint or a feature request belongs
      in the issue tracker; this has no "open" or "resolved".

23. **The non-negotiables are trimmed to what still protects the plan.**
    *(Added 2026-12-24. Replaces **Non-goals** and non-negotiable 7, shortens
    non-negotiable 8 without changing it, and moves 6 out of the list. 1 to 5
    are untouched, word for word. Tightens amendment 7 on one point: writing back
    to an issue host.)*

    The requester, asked whether a new record fitted non-negotiable 7: *"what is
    each non-negotiable doing? is it really necessary? or is it blocking how this
    app can progress?"*

    **What was wrong with 7.** The brief was written for one person on one
    machine, and 7 carried its list of things never to build: tickets, comments,
    activity feeds, notifications, accounts, integrations, dashboards, mobile.
    Sign-in, the directory, Issues, the change log, sprint history, owners, the
    year review, the person filter and Wins each had to be written as an
    exception to it. A rule with that many exceptions was no longer deciding
    anything; it made every feature argue the same case again, and the few lines
    that did matter were hard to find among them.

    **What 7 says now**, the four things the exceptions kept protecting:

    - **No scoring or ranking people, anywhere.** What somebody has open now may
      be shown, as Home and the who-has-what page do; what they have done is not
      added up to compare them. The year review adds up a person's work for a
      conversation with them. It does not rank, and amendment 17's refusal to
      count causes per person holds there too.
    - **Everyone sees the same thing.** No roles, permissions, or page that shows
      one viewer more than another. Kept as a rule, and not left to each
      feature's design, because the year review holds figures about each person:
      that is fair only while nobody has a special view of it.
    - **No notifications.** A readout is worked out when read and is the same for
      everyone; a notification remembers who looked, or reaches out.
    - **Never write to an outside system.** Reading one is allowed. **This is
      firmer than amendment 7**, which dropped writing back to an issue host for
      its cost, "not principle", and left it to be argued fresh. It can still be
      argued, but now as a change to this rule.

    **What 8 says now** is what it said, in one paragraph: nothing sums points
    across a window, not even to look at. The two sums already allowed stay: a
    Total inside one sprint file, and the year review looking back.

    **6 is housekeeping**, that numbers are never reused, and moves to "How a
    change lands". 7 and 8 keep their numbers, because code comments cite them.

    **What this opens.** Comments, an activity feed, dashboards and a mobile
    layout are no longer refused outright. **None is approved either.** Each is asked for, questioned
    and decided like any other feature.

    **What this does not change:**

    - **Every earlier amendment stands**, with the lines it drew for its own
      feature. The directory still has no timestamp, an issue is still not linked
      to a deliverable, and a win still has no field for a teammate. Those are
      now that feature's design, changed by a new amendment, and no longer an
      exception to a rule.
    - **A deliverable is still not a task** (non-negotiable 4): no assignee, no
      dates, no status. That line, not 7, is what keeps this from becoming a
      ticket tracker.
    - **Decisions first** still holds: changing a non-negotiable or an earlier
      amendment is its own PR.
    - **A won't-build entry** in `feature_request.md` stays one until somebody
      asks for it again. "Non-negotiable 7" is no longer a reason by itself.

    **The cost, accepted knowingly.** The old list is part of why the app is small:
    each exception made somebody write down why. With it gone, nothing but
    judgement stops a feature that is reasonable alone and one too many
    together. If that starts to show, the answer is to say no to a feature,
    not to bring the list back.

24. **A project can be live: people are using it, wherever its plan stands.**
    *(Added 2026-12-28. Narrows amendment 18's "The project list archives by
    itself": a live project stays in the list. Narrows "nothing sums across
    files" (amendments 11, 19, 21) for one readout, the hours of one live
    project. Adds a third thing a sprint row can name. No non-negotiable is
    touched, and no write-time refusal is added.)*

    The requester: *"projects that is on live, which is on the operations, it is
    still projects, i want it to be recorded because during conversation, we
    might get new info, but there is no place to record it, and it always lie to
    interrupted work only"*. On small requests: *"sprint row that will link back
    to the live projects, telling there is this incident"*. On enhancements:
    *"separate out as another entry, then connecting ... if its not, it still can
    live on its own"*.

    **What was wrong.** To the app, finishing is the end: two weeks later a
    project is in Archive, and no sprint row can name it. To the team it is often
    the start. Questions and incidents then landed in Unplanned Work with no
    project, and what was learned in a conversation landed nowhere.

    **Live is a switch, and a write** (the footing of promotion and finishing,
    non-negotiable 5). `project.live_on` is the day it went live.

    - Mark finished asks "Is it live now?". It can also be pressed at any time
      before, because people do use a thing before the last piece is built; and
      on a project finished long ago, out of Archive too. It offers today and
      takes any past day.
    - **Nothing is moved or removed.** It is the same project, with its goal,
      phases, deliverables, checkpoints, moved dates, history, wins and notes. On
      a finished live project's page they stand together under **How it was
      built**, below what is happening now, folded until somebody opens them.
    - "No longer in use" sets `project.retired_on`. The project leaves the Live
      tab and goes the way of any finished one. Nothing it held is removed.
    - **It is not a stage and not a `kind`.** Where the plan stands, and whether
      it is finished, read exactly as before. `kind` says what sort of work it
      is; live says that people use it.
    - A system that was never planned here can be added straight to Live. With no
      phase and no checkpoint there is no plan to judge: it reads "Live", stays
      out of the Plan, and is asked for nothing.

    **The sidebar has two tabs, Plan and Live.** Live is every project that is
    live and still in use. Plan is every other project, and also a live one whose
    planned work is not finished: it is in both, on purpose. Ideas, Completed and
    Archive stay under Plan. Which tab is open is the browser's own memory.

    **A live project has a log**: a day, one line of at most 300 characters, and
    a link if there is one. It is for what is worth remembering: "Finance runs
    this on the last day of the month". It does not replace Notes, which is the
    one page to read first; the log is what was learned, and when.

    **A sprint row can name a live project**, picked on the row's own tag below
    the deliverables. The file holds `[#P-12]`, the spelling `[#D-42]` already
    has. The live project's page lists those rows under **What came up**, read
    from the sprint files each time and never stored: the day, the task, its
    purpose, the time, who did it and which sprint. It says how many there are and
    the hours they took, and how many had no time it could read. A row written
    before this names no project, and none is guessed: somebody can open that
    sprint and pick one, a past sprint's row included.

    **An enhancement is a project of its own.** It may say which project it
    enhances (`project.enhances`), or not, and either can change at any time.
    Each page then names the other. Work with no dates and no checkpoint of its
    own is a sprint row instead: as a project it would read "Planning" until
    somebody closed it.

    **The lines:**

    - **Nothing derives from live.** No rule, stage, date or warning reads it.
      "Delivered" in the year review still means finished, and the AI box is not
      sent a log line.
    - **The log is not a tracker.** No status, reply, assignee, due day or
      reminder, and no "new since you last looked". A request somebody should act
      on goes into a sprint or the issue tracker.
    - **Hours are per project, never per person**, and only on that project's page.
      They are time already spent, looked back on: no plan, forecast, capacity or
      warning reads them, and no two projects are compared by them. Points are
      still summed across nothing (non-negotiable 8).
    - **A row naming a live project is still extra.** The sprint bar compares
      planned work with the rest, and an incident was not planned.
    - **An enhancement link is not a dependency.** It moves nothing and warns
      about nothing. Deleting one project leaves the other as it was.
    - **No "incident" status.** The row's own Purpose says what it was.

    The log, `live_on`, `retired_on` and `enhances` are planning data and travel
    in `/api/export`; the code PR claims the version. Changes to them are logged
    in `item_version` like any other field, so who wrote a log line is a hover,
    not a column.

25. **The new view does the whole sprint, and is the one that opens.** *(Added
    2026-12-28. Widens amendment 19, whose Sprint page read the goal and the
    available days and could not write them, and its list of what a carried row
    brings. Narrows amendment 9's "no sprint content is parsed out of" a
    snapshot, for showing and putting back only. No non-negotiable is touched,
    and no write-time refusal is added.)*

    The requester, on moving over: *"if considered fully filled, then we can
    migrate directly"*, and on the steps left: *"repeat the steps until it
    finished ... so i can test it all at once"*.

    **The page writes what the file already asks.** A sprint file asks questions
    as bold labels (`**Sprint Goal:**`, `- **Product Work Completed:**`). The page
    draws the ones that stand under the same heading as the sprint goal at the
    top, and those under a heading with labels and no task or capacity table (the
    summary, in the shipped template) at the end. An answer goes back into the
    file at its label and nowhere else. **A heading is still never read for
    meaning**: which labels are drawn follows from what stands beside them, so a
    renamed heading changes nothing. Available days, leave and notes are cells
    like any other. **Nothing is worked out for anybody**: no planned or
    completed points are filled in, no days are added up, and no warning compares
    them (non-negotiables 3 and 8).

    **The rest of the file, and the template,** can be opened as text on the page
    and saved whole, refused if it changed meanwhile, as in the classic view.

    **A carried row** brings its task, link, PIC, SP, priority, reviewer and
    remarks. The status starts again, and the actual stays with the sprint it
    was for.

    **History says what changed in words, and can put one task back.** An entry
    lists the tasks its saves added, removed and changed, cell by cell, and what
    else in the file moved. Two things can be put back: one task as it was, or
    the whole file as before, for a morning that went wrong.

    - **A task is found by its words and its link, never by its place**, for
      amendment 9's reason: places move. One that cannot be told for certain is
      shown and not offered, and the whole file still is.
    - **Putting back is a save like any other**: guarded by what the row says now,
      logged under whoever pressed it, and it can be undone the same way.
    - **Still no blame per line.** An entry names everybody who saved into it, not
      who wrote which cell.
    - A copy is parsed when somebody opens it, to show it. Nothing else reads one:
      no rule, no count, no page beside the history itself.

    **The new view opens at `/`.** The classic one stays at `/classic`, with
    everything it does, for as long as the team wants it to fall back on, and
    gets no new features. Both read and write the same data, so going back is a
    link and nothing is converted. Removing it is a decision of its own.

Deliverables inside a phase are treated as **sequential**, so durations sum. Work
that genuinely runs in parallel belongs in separate phases.

**Dependency** *(superseded by amendment 3 — projects, not phases)*
- `id`
- `predecessor_phase_id`, `successor_phase_id`
- Finish-to-start only in v1. Do not model lag, lead, or other dependency types.

### Estimation model

Duration in weeks and effort in points are **entered independently** by the user. The tool
does not derive one from the other — it cross-checks them and warns on disagreement.

Effective velocity for a phase = its project's `velocity_override`, falling back to
`Settings.default_velocity_points_per_sprint`.

---

## Validation rules

These are the heart of the tool. Get them exactly right.

| ID | Rule | Behavior |
|----|------|----------|
| **V1** | Effort/duration mismatch: `implied_weeks = (effort_points / velocity) × (sprint_length_days / 7)`. Flag if `abs(duration_weeks − implied_weeks) > v1_tolerance_pct%` of `duration_weeks`. Default tolerance **5%** — chosen so the acceptance-criteria example below actually fires (a 20% tolerance would not). | **Warn.** Show both numbers and the delta. Never auto-correct. |
| **V2** | Dependency violation: successor's `start_date` is earlier than predecessor's derived `end_date`. | **Warn.** Highlight both phases and the link. Never auto-move anything. |
| **V3** | Dependency cycle. | **Block.** Reject the edit with a clear error naming the cycle. This is the one case that is not a warning. |
| **V4** | Phase starts before its project's `start_date`. | **Warn.** |
| **V5** | Bottom-up rollup disagrees with the phase's top-down estimate: `sum(deliverable.duration_weeks)` or `sum(deliverable.effort_points)` differs from the phase's own by more than `v5_tolerance_pct%`. A zero phase estimate against a non-zero rollup always counts as a mismatch. | **Warn.** Show both totals. The phase estimate is **never** overwritten by the rollup — same philosophy as V1. |

**Critical scheduling behavior:** the timeline **never auto-reschedules**. The user is
always in control of dates. Dependencies produce warnings, not movement. A plan is allowed
to be in a warning state — the tool shows problems, it does not fix them.

Warnings must be visible in two places: inline on the affected phase, and in a
project-level list so the user can see every problem at once.

---

## Acceptance criteria

The build is done when all of the following are true:

1. A user can enter a roadmap of ~5 phases across 2 projects, from empty state, in under
   15 minutes, without reading documentation.
2. Every phase appears on the timeline in the correct position and at the correct width.
3. Creating a dependency that violates V2 produces a visible warning on both phases and in
   the project warning list.
4. Attempting to create a dependency cycle is rejected with a message naming the cycle.
5. Entering `duration_weeks = 6` and `effort_points = 55` at velocity 20 produces a V1
   warning stating the implied duration is 5.5 weeks.
6. Closing and reopening the app preserves all data.
7. Export → wipe the data file → import restores the identical dataset.
8. No feature from the Non-goals list has been built.
9. A project's `goal` persists and survives an export/import round trip.
10. A phase with deliverables totalling 5.5w / 55pts against an entered 6w / 55pts
    raises V5 on duration only, and the phase's own 6w is left untouched.
11. The portfolio view shows every project's phases on one shared time axis, and
    dragging a bar changes only that phase's `start_date`.

---

## Phase 2 — documented, DO NOT BUILD

Recorded so the data model does not need reworking later:

- Generate sprints of `sprint_length_days` across a project's date range
- **Every sprint carries a `sprint_goal`** — free text, the same role `project.goal`
  plays at roadmap altitude: one sentence on what this sprint is actually for, so
  the sprint can be judged against intent rather than just ticket count. Entered by
  the user, never derived, never validated.
- Allocate deliverables into sprints against velocity — deliverables are the unit
  that becomes tasks, so this is the natural handoff point
- Per-sprint capacity adjustments for holidays, leave, and partial team availability
- Delivery forecast date derived from allocated vs. remaining points

Do not create tables, endpoints, or UI for these. The only concessions to Phase 2 in
this build are that `sprint_length_days` and velocity already exist in Settings, and
that deliverables are modelled as convertible-to-task planning units.

---

## Open questions for the requester

Answer before or during the build; do not guess silently:

1. Is drag-to-reposition on the timeline required for v1, or is editing a date field enough?
2. What is the expected scale — tens of phases, or hundreds? Affects whether the timeline
   needs virtualization.
3. Should phase `status` drive anything (filtering, timeline colour), or is it metadata only?
