"""SQLite storage. Single-user, single file, no migrations framework.

The whole dataset lives in one file (``data/roadmap.db`` by default) so it can be
copied for backup and opened with any SQLite browser. Rows come back as plain
dicts, which is exactly what `app.validation` expects.
"""

import base64
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from app.validation import image_type, web_link

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "roadmap.db")

# What a project's Goal asks for, until somebody edits it on the page. Each `## `
# heading is one box on every project's Goal; the text under it is that box's
# hint. Markdown rather than YAML so it reads the way `templates/sprint.md` does
# and needs no parser beyond a line split -- the page does the split. **It
# shapes the page and nothing else**: no rule reads it, nothing is required, and
# a project's goal is still one text column. PROMPT.md amendment 13.
DEFAULT_PROJECT_TEMPLATE = (
    "## Goal\n"
    "Why does this project exist? One sentence.\n"
    "\n"
    "## Objective\n"
    "What will be measurably different when it is done?\n"
    "\n"
    "## Success criteria\n"
    "How will we know? Name the evidence.\n"
)


def sql_text(value):
    """`value` as a SQL string literal, for a column DEFAULT."""
    return "'" + value.replace("'", "''") + "'"


SETTINGS_TABLE = """
-- `project_template` (the last column) holds the headings every project's Goal
-- is drawn as -- see `DEFAULT_PROJECT_TEMPLATE`. Not secret and not
-- deployment-only, so it has no private prefix and travels in `/api/export` with
-- the dataset. Its comment sits up here, not beside it: on SQLite 3.45 and older
-- (the Docker image ships 3.40), DROP COLUMN on a table's last column breaks if
-- a comment directly above that column contains a comma. See `phase`, and the
-- test `test_no_last_column_sits_under_a_comment_with_a_comma`.
CREATE TABLE IF NOT EXISTS settings (
    id                                INTEGER PRIMARY KEY CHECK (id = 1),
    default_velocity_points_per_sprint INTEGER NOT NULL DEFAULT 20,
    sprint_length_days                INTEGER NOT NULL DEFAULT 14,
    v1_tolerance_pct                  REAL    NOT NULL DEFAULT 5.0,
    -- The hub of the map view. Free text: whatever the team is called.
    department_name                   TEXT    NOT NULL DEFAULT '',
    -- Sign-in configuration, secrets included, all of it editable from the
    -- Sign-in page. `export_all` writes this row out, so every `sso_` column is
    -- stripped from the export by `settings_for_export` -- that strip is what
    -- keeps a secret out of the JSON, and it is a prefix test, so a sign-in
    -- column added without the prefix would walk straight into the file.
    --
    -- The file itself is therefore secret-bearing: `data/roadmap.db`, every copy
    -- under `data/backups/`, and any `.bak` beside them. Clear the two secret
    -- columns before handing the file to anybody.
    --
    -- `sso_enabled` is not a preference: only a completed round trip that
    -- satisfied `auth.is_allowed` sets it. See `main.finish_sign_in`.
    sso_issuer                        TEXT    NOT NULL DEFAULT '',
    sso_client_id                     TEXT    NOT NULL DEFAULT '',
    sso_identity_claim                TEXT    NOT NULL DEFAULT 'preferred_username',
    sso_allowlist                     TEXT    NOT NULL DEFAULT '',
    sso_mode                          TEXT    NOT NULL DEFAULT 'allowlist'
                                      CHECK (sso_mode IN ('allowlist', 'any')),
    sso_enabled                       INTEGER NOT NULL DEFAULT 0
                                      CHECK (sso_enabled IN (0, 1)),
    -- Empty means "fall back to the environment variable", which is how a
    -- deployment configured before these columns existed keeps working.
    sso_client_secret                 TEXT    NOT NULL DEFAULT '',
    sso_session_key                   TEXT    NOT NULL DEFAULT '',
    sso_redirect_uri                  TEXT    NOT NULL DEFAULT '',
    sso_allow_http                    INTEGER NOT NULL DEFAULT 0
                                      CHECK (sso_allow_http IN (0, 1)),
    -- 1 once `migrate_ready_stage` has run on this file (amendment 18). Named
    -- `migrated_` so `settings_for_export` strips it: it is this file's
    -- history, not the dataset, and an import never writes it.
    migrated_ready_stage              INTEGER NOT NULL DEFAULT 0,
    -- The repositories the Issues page reads, as a JSON list: provider, base
    -- URL, owner, name, label, and a per-repo token. One column rather than a
    -- table because it is a handful of connection settings edited on one page
    -- and joined against nothing -- see PROMPT.md amendment 7.
    --
    -- **It holds tokens, so it is named `issues_` for the reason the sign-in
    -- columns are named `sso_`**: `settings_for_export` strips both prefixes,
    -- and that one line is what keeps these out of the JSON. An Issues column
    -- added without the prefix walks its token straight into the file.
    --
    -- Whether the feature exists at all is `MASTERMIND_ISSUES` in the
    -- environment and deliberately not a column: this row travels in
    -- `/api/export`, so a column would carry the feature into a deployment that
    -- was never meant to reach the internet.
    issues_repos                      TEXT    NOT NULL DEFAULT '',
    project_template                  TEXT    NOT NULL DEFAULT {project_template},
    -- The year review (PROMPT.md amendment 16): a project whose planned SP is at
    -- least this is big, and each review of a done sprint row is credited this
    -- much review effort. Both are read by the review page only -- no rule,
    -- stage or warning -- and both travel in the export, being the team's own
    -- yardsticks rather than anything about this deployment.
    review_big_points                 INTEGER NOT NULL DEFAULT 15,
    review_credit                     REAL    NOT NULL DEFAULT 1.0
);
""".format(project_template=sql_text(DEFAULT_PROJECT_TEMPLATE))

# Kept apart from the rest of the schema, and parameterised by name, because
# `migrate_stage_check` has to build an identical table under a temporary name.
# Two spellings of this table would drift the moment one of them was edited.
PROJECT_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL,
    description       TEXT NOT NULL DEFAULT '',
    goal              TEXT NOT NULL DEFAULT '',
    start_date        TEXT NOT NULL,
    velocity_override INTEGER,
    -- Only three of these four values still decide anything, because
    -- `validation.project_stage` derives the rest from the plan and the clock:
    --
    --   'idea'             nobody has committed. Keeps work off the portfolio.
    --   'planned'/'active' both mean simply "committed" and are not
    --                      distinguished any more -- the ladder works out
    --                      whether committed work is drafted, dated, running or
    --                      late. 'planned' is what the UI writes; 'active' is
    --                      what older rows carry and reads identically.
    --   'done'             the manual close, and it beats the ladder outright.
    --                      Not "delivered" but "closed without finishing":
    --                      cancelled work never reaches every-phase-done and
    --                      would otherwise sit overdue forever.
    --
    -- The CHECK keeps all four: narrowing it would mean rebuilding this table
    -- (see `migrate_stage_check`), which has cost a real dataset once, to buy
    -- nothing a reader of this comment does not already know.
    stage             TEXT NOT NULL DEFAULT 'active'
                      CHECK (stage IN ('idea', 'planned', 'active', 'done')),
    -- `draft_complete` lived here between export versions 9 and 10. It said "I
    -- am done drafting this plan" and decided `planning` vs `planned`; the
    -- milestone table answers the same question with evidence instead of a
    -- promise, so the switch went rather than sitting beside it disagreeing.
    --
    -- Free-text grouping for the map view, e.g. 'Developer experience'.
    track             TEXT NOT NULL DEFAULT '',
    -- Priority, 1 highest. 0 is untiered and is a state of its own, not a
    -- fourth tier: it means nobody has ranked this yet. Nothing derives from
    -- it and no rule reads it -- it exists so the map can be filtered down to
    -- what matters when the roadmap gets crowded.
    tier              INTEGER NOT NULL DEFAULT 0
                      CHECK (tier IN (0, 1, 2, 3)),
    -- What sort of work this is: finding out whether something is possible, a
    -- new build, a change to something already live, something asked for from
    -- outside, a fix, or a move from one place to another. '' means nobody has
    -- said yet, and is a state of its own
    -- rather than one more sort -- the same shape as tier 0, and the reason
    -- this list can grow without that changing. **Nothing derives from it**:
    -- no rule reads it, no date moves because of it, and nothing sums against
    -- it. It exists so the map
    -- can be filtered and the portfolio can say what kind of work is running,
    -- which is a question a roadmap gets asked by people who do not read it
    -- daily.
    --
    -- No CHECK, deliberately, where `stage` and `tier` both have one: the
    -- vocabulary here is likelier to gain a word than either of those, and
    -- narrowing or widening a CHECK means rebuilding this table -- see
    -- `migrate_stage_check`, which has cost a real dataset once. `KINDS` below
    -- is the baseline the picker always offers, and since amendment 14 any other
    -- word the team types is a kind too -- `main.clean_kind` tidies it.
    -- **That decision has already paid for itself**: `migration` was added the
    -- day after the field shipped, and it cost one tuple and no migration at
    -- all.
    kind              TEXT NOT NULL DEFAULT '',
    -- Who answers for this project when management asks: a name to call, not
    -- an assignee. Free text and never a foreign key -- `person` gains nothing
    -- from it. '' is nobody named yet. Nothing derives from it, and nothing
    -- filters, groups or totals by it. PROMPT.md amendment 10.
    owner             TEXT NOT NULL DEFAULT '',
    -- What to keep in mind about this project, read first when it is opened.
    -- One free-text box, not a list and not a thread: a conversation is a
    -- comment, and comments are a separate decision. Nothing derives from it.
    -- PROMPT.md amendment 13.
    notes             TEXT NOT NULL DEFAULT '',
    -- How the project ended, PROMPT.md amendment 18: 'finished' (with
    -- `end_note` saying what was delivered), 'closed' without finishing (with
    -- `end_cause` and `end_note`), or '' -- not ended, or ended before the
    -- amendment with no words. Set only by the write that puts `stage` to
    -- 'done' and cleared by the write that takes it away. Nothing derives from
    -- these beyond the review's Delivered.
    end_kind          TEXT NOT NULL DEFAULT '',
    end_note          TEXT NOT NULL DEFAULT '',
    end_cause         TEXT NOT NULL DEFAULT '',
    -- The day it was ended (YYYY-MM-DD), written with `stage` going to or from
    -- 'done' and never typed. '' for a project not ended, or ended before
    -- amendment 18. The page's project list archives two weeks after it.
    end_on            TEXT NOT NULL DEFAULT '',
    -- The day people began using it, and the day they stopped (YYYY-MM-DD), each
    -- written by somebody pressing it. **Not a stage and not a `kind`**: no
    -- rule, stage, date or warning reads either. PROMPT.md amendment 24.
    live_on           TEXT NOT NULL DEFAULT '',
    retired_on        TEXT NOT NULL DEFAULT '',
    -- The project this one is an enhancement of, or NULL. Not a dependency: it
    -- moves nothing and warns about nothing, and either project outlives the other.
    enhances          INTEGER REFERENCES project(id) ON DELETE SET NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
"""

REST_OF_SCHEMA = """
-- `challenge` is something that needs discussion, raised against this phase. A
-- note, not a status: whether it blocks anything is said in the text and nowhere
-- else. '' is none. Drawn on the charts, never derived from. PROMPT.md
-- amendment 10. The comment sits up here rather than beside the column because
-- the column is last: SQLite's DROP COLUMN cuts the definition out of this text,
-- and a comment left between it and the closing parenthesis breaks the rewrite.
--
-- `baseline_start` / `baseline_end` are the promise: the phase's start and the
-- day it was due (its last working day, `validation.phase_due`) as they stood
-- when the project was committed, or when this phase was first dated on a
-- committed project. Filled once and never overwritten except by the explicit
-- re-baseline, which carries a reason. `delivered_on` is the day it was actually
-- finished -- today when the status is set to done, editable after, '' while
-- open. A readout reads all three; no rule, stage or date does. PROMPT.md
-- amendment 15.
CREATE TABLE IF NOT EXISTS phase (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    start_date     TEXT NOT NULL,
    duration_weeks REAL NOT NULL DEFAULT 1,
    effort_points  INTEGER NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'planned'
                   CHECK (status IN ('planned', 'in_progress', 'done')),
    sort_order     INTEGER NOT NULL DEFAULT 0,
    baseline_start TEXT NOT NULL DEFAULT '',
    baseline_end   TEXT NOT NULL DEFAULT '',
    delivered_on   TEXT NOT NULL DEFAULT '',
    challenge      TEXT NOT NULL DEFAULT ''
);

-- Dependencies link projects, not phases: the useful question across a roadmap
-- is which piece of committed work has to land before another can start.
-- Ordering inside a project stays the user's business -- phases have a sort
-- order and dates, and no rule cross-checks them.
--
-- Replaces the old phase-level `dependency` table, which `migrate` translates
-- and drops. Finish-to-start only: no lag, no lead.
CREATE TABLE IF NOT EXISTS project_dependency (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    predecessor_project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    successor_project_id   INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    UNIQUE (predecessor_project_id, successor_project_id)
);

-- Deliverables are planning units, not tasks: no assignee, no comments, no
-- dates. They become tasks in a downstream system once the plan is agreed.
-- They carry no estimate either: naming what a phase produces is the point, and
-- the phase itself holds the weeks and points.
--
-- `done` is the one exception to "not tasks", and it is deliberately a tick and
-- not an enum: it records whether the thing is finished or still ongoing, which
-- the planner needs to read a phase at a glance. Anything finer -- who has it,
-- when it moved, what is blocking it -- belongs in the downstream tracker.
CREATE TABLE IF NOT EXISTS deliverable (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    phase_id    INTEGER NOT NULL REFERENCES phase(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    done        INTEGER NOT NULL DEFAULT 0,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

-- A milestone is a checkpoint between phases: the thing the plan is aiming at,
-- rather than a piece of work someone does. It belongs to the project and not to
-- a phase, because a checkpoint routinely sits between two of them or spans
-- several, and hanging it off one phase would make that unsayable.
--
-- `achieved` is the only stored state in the model that a derived project status
-- reads. That is deliberate and it is why milestones exist: `done` used to derive
-- from every phase being closed, which nobody maintained, and the alternatives
-- were deriving it from dates (which silences V6, the rule that finds late work)
-- or from deliverable ticks (which rule 4 keeps casual on purpose). A milestone
-- is the one object here designed to carry the decision.
--
-- `target_date` follows the unscheduled convention: '' rather than NULL, so it
-- round-trips an <input type="date"> untouched. An undated milestone is a real
-- state -- name the checkpoint now, date it when you commit -- and simply draws
-- no diamond on the timeline.
CREATE TABLE IF NOT EXISTS milestone (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    target_date TEXT NOT NULL DEFAULT '',
    achieved    INTEGER NOT NULL DEFAULT 0 CHECK (achieved IN (0, 1)),
    sort_order  INTEGER NOT NULL DEFAULT 0,
    -- The promised target and the day it was reached: `phase`'s baseline and
    -- `delivered_on`, for a checkpoint. PROMPT.md amendment 15.
    baseline_target TEXT NOT NULL DEFAULT '',
    achieved_on     TEXT NOT NULL DEFAULT ''
);

-- What a quarter is for, in the team's own words. The one thing on the roadmap
-- view that is stored rather than derived: everything else there -- which
-- quarter a project lands in, what checkpoints fall inside it, how many of them
-- are reached -- is read off the phases and milestones that already exist.
--
-- `period` is '2026-Q3' and it is the whole key. **There is deliberately no
-- project_id and no join table.** A row saying "this project belongs to Q3"
-- would be a second answer to when the work lands, competing with the dates on
-- its phases, and the two would drift the first time somebody moved a date. The
-- goal is a statement about a period; the work under it is derived from the
-- calendar and joins to nothing.
--
-- `achieved` is a tick for the same reason `milestone.achieved` is one: it
-- records a decision somebody made, and nothing derives it from the work below.
-- A quarter can close with its goal unmet, which is a real and useful state.
-- Nothing about a person is stored here -- see non-negotiable 7. The row belongs
-- to the department, not to whoever typed it.
CREATE TABLE IF NOT EXISTS quarter_goal (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    period   TEXT NOT NULL UNIQUE,
    goal     TEXT NOT NULL DEFAULT '',
    target   TEXT NOT NULL DEFAULT '',
    achieved INTEGER NOT NULL DEFAULT 0 CHECK (achieved IN (0, 1))
);

-- What was learned about a live project, a line at a time -- PROMPT.md amendment
-- 24. For remembering: **no status, reply, assignee or due day**, which is where
-- it would become a tracker. Who wrote a line is in `item_version`, not here.
CREATE TABLE IF NOT EXISTS live_note (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    noted_on   TEXT NOT NULL,
    text       TEXT NOT NULL,
    link       TEXT NOT NULL DEFAULT ''
);

-- Wins: what the team achieved, and what others said about the work --
-- PROMPT.md amendment 22.
--
-- `said_by` is empty for the team's own. It is a string copy, never a foreign
-- key: the speaker is usually somebody the directory has never seen. There is no
-- column for the sort of win, because that would be a second answer to whether
-- `said_by` is filled in. **No column names a teammate**, and
-- there is no status, rating or reply: nothing derives from a row here.
-- A deleted project leaves its wins behind, about no project.
CREATE TABLE IF NOT EXISTS win (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES project(id) ON DELETE SET NULL,
    summary    TEXT NOT NULL,
    said_by    TEXT NOT NULL DEFAULT '',
    won_on     TEXT NOT NULL,
    link       TEXT NOT NULL DEFAULT ''
);

-- The evidence. In the file rather than beside it, so one file is still the
-- whole dataset: a backup or an export that left the pictures behind would not
-- restore what was lost. `type` is read from the bytes by
-- `validation.image_type`, never taken from the upload.
CREATE TABLE IF NOT EXISTS win_image (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    win_id INTEGER NOT NULL REFERENCES win(id) ON DELETE CASCADE,
    name        TEXT NOT NULL DEFAULT '',
    type        TEXT NOT NULL,
    data        BLOB NOT NULL
);

-- Who can be named, and nothing else. **The only row in this file keyed to a
-- person**, and the whole of what non-negotiable 7 was narrowed to permit --
-- PROMPT.md amendment 6 carries the argument. It exists so `@handle` in a sprint
-- file's PIC column can be picked from a list instead of spelled from memory.
--
-- What it deliberately does not have, each of which is one column away and each
-- of which would make this the account model the brief forbids:
--
--   * **No timestamp.** No `last_seen`, no `first_seen`. The app does not record
--     when it saw you. This is the easiest one to add by accident and the one
--     that most clearly changes what the table is.
--   * **No role, no permissions, no preferences.** The who-has-what page is
--     ungated and there is no root user: everyone opens it and sees the same
--     thing.
--   * **Nothing about their work.** Assignment is text in a markdown file the
--     team edits; `deliverable` gains no `assignee`. This table answers "who can
--     be named", never "what are they carrying" -- that is derived on read by
--     `main.sprint_task_people`, which stores nothing.
--
-- `sub` is Keycloak's subject and is the durable identity: a realm may rename a
-- username, and the row should follow the person rather than fork. It is NULL
-- for a row seeded from `sso_allowlist` -- somebody permitted who has not signed
-- in yet -- and SQLite permits many NULLs in a UNIQUE column, which is what
-- makes that seeding possible without a second table. `upsert_person` claims the
-- seeded row when its owner first arrives.
--
-- `handle` is what `@` matches, and it is NOCASE for the reason
-- `auth.is_allowed` compares the allowlist case-insensitively: an entry
-- differing only in case is a typo, not a second person. It may contain spaces
-- (`templates/sprint.md` ships `@Song Le`), which is why the scanner matches
-- against this list instead of a word-character regular expression -- that
-- would have matched `@Song` and silently dropped the rest of the name.
--
-- Left out of `export_all` and untouched by `import_all`, for the reason the
-- `sso_` columns are: it describes this deployment's realm, not the dataset, and
-- an export is a file that gets emailed. It rebuilds itself from the allowlist
-- and the next sign-in.
CREATE TABLE IF NOT EXISTS person (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sub          TEXT UNIQUE,
    handle       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT ''
);

-- The Issues configuration change log, and it is the audit log **Non-goals**
-- and amendment 4 both refuse. It is allowed on bounds, and the bounds are the
-- whole argument -- PROMPT.md amendment 7 carries it.
--
-- **This table's bounds are unchanged; one sentence it used to carry is not.**
-- It said an audit log over the plan was refused outright, and PROMPT.md
-- amendment 8 (2026-09-17) overturned that: `item_version` logs changes to
-- planning rows and names the person who made them. The argument there is why
-- the plan's question needs a person and this one does not -- it is not a
-- licence to widen this table, which stays connection settings only.
--
-- Four bounds, each of which is a column this table does not have:
--
-- * **No person.** `at`, which repository, which field, and the two values.
--   Recording the handle was offered and declined: nothing here is answered by
--   knowing it. "A repository stopped appearing and nobody knows when" is
--   settled by the timestamp alone. Contrast `item_version`, where the person
--   *is* the answer -- see amendment 8.
-- * **No token values.** A changed token is logged as 'set', 'changed' or
--   'cleared' -- see `issues.audit_diff`. There is no `issues_` prefix
--   protecting this table, so a value here would be a second copy of a secret
--   with nothing standing between it and an export.
-- * **Connection settings only.** Never a project, phase, deliverable or
--   sprint file.
-- * **Out of `export_all`**, by omission, for the reason `person` is: it
--   describes this deployment's connections, not the dataset.
CREATE TABLE IF NOT EXISTS issues_audit (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    repo_ref  TEXT NOT NULL,
    field     TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT ''
);

-- Who last changed each field of a planning row. **The audit log the brief
-- refused until 2026-09-17, and the `created_by` it named** -- built on the
-- argument in PROMPT.md amendment 8, which is the thing to read before touching
-- this. The short version: "a repository stopped appearing and nobody knows
-- when" is answered by a timestamp, which is why `issues_audit` above records no
-- person; "this phase slipped a fortnight, who moved it" has the person *as* the
-- answer, so refusing the column there would delete the feature rather than
-- narrow it.
--
-- Deliberately the shape `issues_audit` settled on, plus `author`: one row per
-- field changed, every row of one write sharing `at`, append-only. Grouping by
-- (`entity`, `entity_id`, `at`) recovers a whole edit; the newest row for a field
-- is the hover tip's whole answer. There is **no UNIQUE on
-- (entity, entity_id, field)** -- that would be a last-writer column, which is a
-- different feature and the one that was turned down.
--
-- `author` is the handle the gate hands over, stored as a **string copy and
-- never a foreign key**. `person` gains no column, no row and no timestamp; a
-- handle that leaves the directory leaves a name behind here rather than a
-- dangling link. It is '' when the gate is off, which reads as unknown -- a write
-- is never refused for want of somebody to name.
--
-- The bounds, each of which is where this becomes the tracker:
--
-- * **Nothing derives from it.** No rule, stage, date, warning or chart reads a
--   version row. Non-negotiable 1 is untouched.
-- * **Planning rows only** -- project, phase, deliverable, milestone,
--   quarter_goal. Never a sprint file: the markdown is the record there, and
--   `Ctrl+Z` answers "take that back". See FR-25 for the half left open.
-- * **No second person-keyed row rides in on it** -- no per-person filter, no
--   "changes since you last looked", no notification, no digest.
-- * **Out of `export_all`** by omission, for the reason `person` is, and
--   **cleared by `import_all`**: ids are preserved across an import, so a log
--   carried onto another dataset would attach real names to rows that now mean
--   something else.
--
-- `reason` is why, in the words of whoever moved it. Required for a date on a
-- committed project (PROMPT.md amendment 15) and '' everywhere else. Shown beside
-- the row it explains; nothing derives from it. The comment sits up here rather
-- than beside the column because SQLite 3.45 and older cut a last column's
-- DROP COLUMN at a comma inside the comment above it.
--
-- `cause` is what sort of thing moved it, picked beside the reason (amendment
-- 17). Empty is "no cause recorded": a move from before it, or one that gave none.
CREATE TABLE IF NOT EXISTS item_version (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    entity    TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    field     TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    author    TEXT NOT NULL DEFAULT '',
    at        TEXT NOT NULL,
    reason    TEXT NOT NULL DEFAULT '',
    cause     TEXT NOT NULL DEFAULT ''
);

-- Who saved a sprint file, when, and what the save replaced. **The other half of
-- a sprint file's history; the halves are deliberately in different places.**
-- PROMPT.md amendment 9 carries the argument.
--
-- The older copies of the file itself are markdown in `sprints/.history/`, never
-- rows: no sprint content enters this database, which is the whole of the sprint
-- design. `snapshot` is the name of one of those files, and is what joins the two
-- halves -- pick a row, read the document as it stood before that save.
--
-- What this cannot say, and it is a limit rather than a gap: **which block
-- somebody changed.** A block is addressed by its index in the file and the index
-- shifts when anyone inserts above it, so a record against block 4 would name the
-- wrong paragraph a week later. `summary` describes the save in the file's own
-- terms ("replaced 3 blocks from 12") and makes no claim that survives an edit.
-- FR-26 carries what per-block blame would actually cost.
--
-- `file` is the base name, not a path: the directory is a deployment's business
-- and a stored path would be wrong the first time the mount moved.
CREATE TABLE IF NOT EXISTS sprint_edit (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    file     TEXT NOT NULL,
    at       TEXT NOT NULL,
    author   TEXT NOT NULL DEFAULT '',
    summary  TEXT NOT NULL DEFAULT '',
    snapshot TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_phase_project ON phase(project_id);
CREATE INDEX IF NOT EXISTS idx_deliverable_phase ON deliverable(phase_id);
CREATE INDEX IF NOT EXISTS idx_milestone_project ON milestone(project_id);
CREATE INDEX IF NOT EXISTS idx_win_image ON win_image(win_id);
-- The blame read, and the order matters: the tip asks for one field of one row
-- and wants the newest, so the index ends on `id` and the lookup is a seek to the
-- end of a range rather than a scan and a sort.
CREATE INDEX IF NOT EXISTS idx_item_version_field
    ON item_version(entity, entity_id, field, id);
"""

# What `init_db` runs. Assembled rather than written out so the project table
# has exactly one definition -- see PROJECT_TABLE.
SCHEMA = SETTINGS_TABLE + PROJECT_TABLE.format(name="project") + REST_OF_SCHEMA

# The columns the current project table has. Used by the stage rebuild to copy
# across only what both the old file and this build know about, so a column
# retired in some earlier release is left behind rather than failing the copy.
PROJECT_COLUMNS = (
    "id", "name", "description", "goal", "start_date", "velocity_override",
    "stage", "track", "tier", "kind", "owner", "notes",
    "end_kind", "end_note", "end_cause", "end_on", "live_on", "retired_on", "enhances",
    "created_at", "updated_at",
)

# Phase-level dependency rows, translated up to the projects they belonged to.
# Links that collapse onto one project are dropped -- they said "this phase
# before that phase inside one project", which is no longer a thing the tool
# records. Duplicates collapse via the UNIQUE constraint.
TRANSLATE_DEPENDENCIES = """
INSERT OR IGNORE INTO project_dependency (predecessor_project_id, successor_project_id)
SELECT p.project_id, s.project_id
  FROM dependency d
  JOIN phase p ON p.id = d.predecessor_phase_id
  JOIN phase s ON s.id = d.successor_phase_id
 WHERE p.project_id <> s.project_id
"""

# Columns added after the first release. SQLite has no "ADD COLUMN IF NOT
# EXISTS", so `migrate` checks PRAGMA table_info before each ALTER.
ADDED_COLUMNS = [
    ("project", "goal", "TEXT NOT NULL DEFAULT ''"),
    ("project", "stage", "TEXT NOT NULL DEFAULT 'active' "
                         "CHECK (stage IN ('idea', 'planned', 'active', 'done'))"),
    ("project", "track", "TEXT NOT NULL DEFAULT ''"),
    # Existing projects arrive untiered rather than at some middle tier:
    # inventing a rank for work nobody ranked would be a scheduling opinion.
    ("project", "tier", "INTEGER NOT NULL DEFAULT 0 CHECK (tier IN (0, 1, 2, 3))"),
    # Existing projects arrive unclassified rather than guessed at. A roadmap
    # written before the field existed cannot say which of its projects were new
    # builds, and calling them all one thing would be inventing the answer.
    ("project", "kind", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "department_name", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "review_big_points", "INTEGER NOT NULL DEFAULT 15"),
    ("settings", "review_credit", "REAL NOT NULL DEFAULT 1.0"),
    # Existing deliverables predate the tick, so they default to not done --
    # the safe read, since nothing recorded that they were finished.
    ("deliverable", "done", "INTEGER NOT NULL DEFAULT 0"),
    # Existing projects arrive still-drafting rather than drafted. It is the
    # quieter default of the two: it reads `planning`, which understates a plan
    # that is in fact finished, where the opposite would call every half-written
    # plan in the file done. Undoing it is one click per project, and only for
    # projects that have no dates -- once work is dated the flag is ignored.
    ("project", "draft_complete", "INTEGER NOT NULL DEFAULT 0 "
                                  "CHECK (draft_complete IN (0, 1))"),
    # Sign-in configuration, added when the app stopped being localhost-only.
    # Additions only -- no table rebuild, so `migrate_stage_check` is nowhere
    # near this. An existing file arrives with the gate off and no issuer, which
    # is exactly how a file that has never seen SSO should read.
    ("settings", "sso_issuer", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_client_id", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_identity_claim", "TEXT NOT NULL DEFAULT 'preferred_username'"),
    ("settings", "sso_allowlist", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_mode", "TEXT NOT NULL DEFAULT 'allowlist' "
                             "CHECK (sso_mode IN ('allowlist', 'any'))"),
    ("settings", "sso_enabled", "INTEGER NOT NULL DEFAULT 0 "
                                "CHECK (sso_enabled IN (0, 1))"),
    # The secrets and the two deployment overrides, moved out of the environment
    # so the whole gate is configured on its own page. Empty means "read the
    # environment variable instead", so a file that arrives from the previous
    # arrangement gains four empty columns and behaves exactly as it did.
    ("settings", "sso_client_secret", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_session_key", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_redirect_uri", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "sso_allow_http", "INTEGER NOT NULL DEFAULT 0 "
                                   "CHECK (sso_allow_http IN (0, 1))"),
    # The Issues configuration. An existing file arrives with no repositories
    # configured, which with `MASTERMIND_ISSUES` unset is the feature switched
    # off twice over -- exactly how a file that has never seen it should read.
    ("settings", "issues_repos", "TEXT NOT NULL DEFAULT ''"),
    # Existing projects arrive with nobody named and existing phases with nothing
    # raised: a file written before either field cannot say who answered for
    # anything, and naming somebody on its behalf would be inventing it.
    ("project", "owner", "TEXT NOT NULL DEFAULT ''"),
    ("phase", "challenge", "TEXT NOT NULL DEFAULT ''"),
    # Existing projects arrive with no notes, and the settings row arrives with
    # the default template -- so a goal written before it reads as "Earlier goal"
    # beside three empty boxes, and nothing already written is moved or split.
    ("project", "notes", "TEXT NOT NULL DEFAULT ''"),
    ("settings", "project_template",
     "TEXT NOT NULL DEFAULT " + sql_text(DEFAULT_PROJECT_TEMPLATE)),
    # Amendment 15. Existing rows arrive with no baseline and no actual date,
    # and **no backfill writes one**: a file written before promises were
    # recorded cannot say what was promised, and stamping today's plan as the
    # promise would invent it. The first date change on a committed project, or
    # the project crossing the commit line, fills the baseline from the dates as
    # they stood -- see `validation.baseline_fill`. Ticks already set stay
    # without an actual date, which reads as "finished, day not recorded".
    ("phase", "baseline_start", "TEXT NOT NULL DEFAULT ''"),
    ("phase", "baseline_end", "TEXT NOT NULL DEFAULT ''"),
    ("phase", "delivered_on", "TEXT NOT NULL DEFAULT ''"),
    ("milestone", "baseline_target", "TEXT NOT NULL DEFAULT ''"),
    ("milestone", "achieved_on", "TEXT NOT NULL DEFAULT ''"),
    ("item_version", "reason", "TEXT NOT NULL DEFAULT ''"),
    ("item_version", "cause", "TEXT NOT NULL DEFAULT ''"),
    # Amendment 18. Existing projects arrive with no words on how they ended:
    # a `done` from before reads plain "Done", because nothing recorded whether
    # it was finished or cancelled and nothing is guessed.
    ("project", "end_kind", "TEXT NOT NULL DEFAULT ''"),
    ("project", "end_note", "TEXT NOT NULL DEFAULT ''"),
    ("project", "end_cause", "TEXT NOT NULL DEFAULT ''"),
    # A project done before this has no day it ended; the list falls back to
    # its last checkpoint, or its last change.
    ("project", "end_on", "TEXT NOT NULL DEFAULT ''"),
    # Amendment 24. Nothing is live until somebody says so.
    ("project", "live_on", "TEXT NOT NULL DEFAULT ''"),
    ("project", "retired_on", "TEXT NOT NULL DEFAULT ''"),
    ("project", "enhances", "INTEGER REFERENCES project(id) ON DELETE SET NULL"),
    # Whether `migrate_ready_stage` has run on this file. Named `migrated_` so
    # `settings_for_export` strips it: it describes this file's history, not
    # the dataset, and `import_all` never writes it.
    ("settings", "migrated_ready_stage", "INTEGER NOT NULL DEFAULT 0"),
]

# Columns retired after the first release. Deliverables stopped carrying their
# own estimate, which left the V5 rollup rule -- and its tolerance setting --
# with nothing to compare. Dropping the column discards whatever was estimated
# against it, so back the file up before upgrading.
DROPPED_COLUMNS = [
    ("deliverable", "duration_weeks"),
    ("deliverable", "effort_points"),
    ("settings", "v5_tolerance_pct"),
    # The drafting switch, replaced by the milestone table at export version 10.
    # It asked whether a plan was shaped; a checkpoint answers that with
    # evidence rather than a promise, and could not go stale the way the flag
    # could. Dropping discards whatever was set -- back the file up first.
    #
    # ADDED_COLUMNS still carries its `ALTER TABLE ADD`, deliberately: additions
    # run before removals, so a file that skipped version 9 entirely gains the
    # column and loses it again in one pass rather than diverging.
    ("project", "draft_complete"),
]

STAGES = ("idea", "planned", "active", "done")
# The **baseline** causes -- amendment 17's list, offered by every picker that
# asks why. A close without finishing (amendment 18) picks one; the team may type
# any other word, picked like a track, and `list_causes` offers it after.
CAUSES = ("Scope grew", "Estimate was off", "Waiting on another team",
          "People away", "Priority changed", "Other")
# 0 is "untiered", not a fourth tier -- see the column comment.
TIERS = (0, 1, 2, 3)
# The **baseline** kinds -- the six every picker offers whether or not a project
# uses them. Since 2026-12-08 (PROMPT.md amendment 14) the team may type any other
# word and it becomes a kind the way a new track does; `main.clean_kind` tidies
# rather than refuses. '' is "unclassified", not one more kind -- see the column
# comment. This order is the order the map's chips and the portfolio's readout
# draw the baseline in; kinds the team added follow them alphabetically, and ''
# sits last for the reason tier 0 does: the absence of a decision sorts after
# every decision.
KINDS = ("research", "new", "enhancement", "feature", "fix", "migration", "")

# How long a writer waits for another writer's lock before giving up. Named
# rather than left to `sqlite3.connect`'s own five-second default, because that
# default is invisible at the call site and this is now a decision.
BUSY_TIMEOUT_MS = 5000

_db_path = DEFAULT_DB_PATH


def set_db_path(path):
    """Point storage at a different file. Used by tests."""
    global _db_path
    _db_path = path


def connect():
    directory = os.path.dirname(_db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    connection = sqlite3.connect(_db_path)
    connection.row_factory = sqlite3.Row
    # A reader no longer blocks behind a writer, and a writer no longer fails
    # outright while another holds the lock -- it waits. `journal_mode` is a
    # property of the file and persists, so re-asserting it costs nothing after
    # the first connection; `busy_timeout` is per connection and must be set
    # every time. WAL leaves `-wal` and `-shm` beside the file, and does not
    # work over a network share -- keep `data/` on a local disk or a container
    # volume, never a mapped drive.
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# How many startup backups to keep beside the dataset. Ten is a fortnight of
# ordinary restarts and a few megabytes.
BACKUP_KEEP = 10
BACKUP_DIR_NAME = "backups"


def backup_before_migrate():
    """Copy the dataset aside before `migrate` runs. Never raises.

    `init_db()` runs on every start -- and, under `--reload`, every time a source
    file is saved. `migrate` can drop a column, and that has cost the real dataset
    once. This turns a documented hazard into a recoverable one for the price of a
    file copy.

    The SQLite backup API rather than `shutil.copy`, because the file is in WAL
    mode: a plain copy can miss whatever is still in `-wal`.
    """
    if not os.path.exists(_db_path) or os.path.getsize(_db_path) == 0:
        return None
    directory = os.path.join(os.path.dirname(_db_path) or ".", BACKUP_DIR_NAME)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(directory, f"roadmap-{stamp}.db")
    try:
        os.makedirs(directory, exist_ok=True)
        source = sqlite3.connect(_db_path)
        destination = sqlite3.connect(target)
        with source, destination:
            source.backup(destination)
        destination.close()
        source.close()
        prune_backups(directory)
        return target
    except (sqlite3.Error, OSError):
        # A backup that cannot be written is not a reason to refuse to start --
        # a read-only volume would otherwise take the whole app down.
        return None


def prune_backups(directory, keep=BACKUP_KEEP):
    """Keep the newest `keep` startup backups and delete the rest."""
    try:
        existing = sorted(name for name in os.listdir(directory)
                          if name.startswith("roadmap-") and name.endswith(".db"))
    except OSError:
        return
    # Named by timestamp, so alphabetical order is oldest first.
    for name in existing[:-keep] if keep else existing:
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            pass


def init_db():
    backup_before_migrate()
    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.execute("INSERT OR IGNORE INTO settings (id) VALUES (1)")
        migrate(connection)
        # Where `prune_backups` runs, and for the same reason: there is no
        # scheduler here -- one worker, no background jobs -- so start-up is the
        # only recurring moment the app has. The table is small and the delete is
        # indexed, so the cost is nothing beside the backup above it.
        prune_versions(connection=connection)


def columns_of(connection, table):
    return {row["name"] for row in
            connection.execute(f"PRAGMA table_info({table})").fetchall()}


def table_exists(connection, table):
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


def migrate(connection):
    """Bring an existing file up to the current schema.

    Additions run before removals so a file that skipped several releases still
    ends up in the same shape as one created from `SCHEMA` today. The dependency
    table is handled last, once `phase` is guaranteed to be current -- the
    translation reads it.

    The stage rebuild runs before both: it replaces the whole `project` table,
    so anything that ALTERs it has to see the new one.
    """
    migrate_stage_check(connection)

    for table, column, definition in ADDED_COLUMNS:
        if column not in columns_of(connection, table):
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    for table, column in DROPPED_COLUMNS:
        if column in columns_of(connection, table):
            connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")

    migrate_dependencies_to_projects(connection)
    migrate_ready_stage(connection)


# Every committed project the ladder read `done` from its checkpoints alone, the
# moment before amendment 18: not an idea, not already stored `done`, at least
# one checkpoint, every checkpoint reached. `validation.project_stage` before the
# amendment, spelled in SQL so it can run over a whole table in one statement.
STORE_READY_AS_DONE = """
UPDATE project SET stage = 'done'
 WHERE stage NOT IN ('idea', 'done')
   AND EXISTS (SELECT 1 FROM milestone m WHERE m.project_id = project.id)
   AND NOT EXISTS (SELECT 1 FROM milestone m
                    WHERE m.project_id = project.id AND NOT m.achieved)
"""


def migrate_ready_stage(connection):
    """Write stored `done` on every project that read `done` before amendment 18.

    **Once per file, and the marker is the point.** Amendment 18 made every
    checkpoint reached read `ready` rather than `done`, and finishing a write.
    Projects that were already complete stay complete: they arrive as a stored
    `done` with an empty `end_kind`, which reads plain "Done", and nobody is asked
    for words about work that ended before words were asked for. Run on every
    start instead, this would bring back the very inference the amendment
    removed -- every `ready` project would finish itself at the next restart.

    Not a person's edit, so nothing goes in `item_version` and `updated_at` is
    left alone. A brand-new file runs it too, finds nothing and marks itself.
    """
    row = connection.execute(
        "SELECT migrated_ready_stage FROM settings WHERE id = 1").fetchone()
    if row is None or row[0]:
        return
    connection.execute(STORE_READY_AS_DONE)
    connection.execute("UPDATE settings SET migrated_ready_stage = 1 WHERE id = 1")


def migrate_stage_check(connection):
    """Widen the `stage` CHECK so it accepts 'planned'.

    SQLite cannot alter a CHECK in place, and the old constraint was baked into
    the column by the ALTER that first added `stage`, so the only way through is
    to rebuild the table: create, copy, drop, rename. Irreversible -- back the
    file up first.

    The constraint is kept rather than dropped in favour of `main.clean_stage`,
    because `import_all` writes stage straight in without passing the API
    boundary. The CHECK is the only thing guarding that path.

    Detected by reading the stored SQL rather than by a version number, since
    there is no migration table: a file whose project table already names
    'planned' is current, and one with no project table at all is brand new and
    was just built from SCHEMA.
    """
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'project'"
    ).fetchone()
    if row is None or "'planned'" in row[0]:
        return

    # Only the columns this build knows about survive; a column retired in some
    # earlier release is left behind rather than failing the copy.
    kept = [column for column in columns_of(connection, "project")
            if column in PROJECT_COLUMNS]
    names = ", ".join(kept)

    # Foreign keys MUST be off for this. With them on, DROP TABLE runs an
    # implicit DELETE, and phase.project_id is ON DELETE CASCADE -- dropping the
    # old table would take every phase and deliverable in the file with it.
    # PRAGMA foreign_keys is silently ignored inside a transaction, and `migrate`
    # is called from `init_db` with one already open, so commit first and then
    # check the pragma actually took rather than trusting it.
    connection.commit()
    connection.execute("PRAGMA foreign_keys = OFF")
    if connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError(
            "Refusing to rebuild the project table with foreign keys enabled: "
            "the drop would cascade into phase and deliverable.")

    # SQLite's own recommended order: build the replacement alongside, copy,
    # drop, then rename into place. The obvious alternative -- renaming the old
    # table out of the way first -- silently rewrites every REFERENCES clause
    # pointing at `project` to point at the renamed table, with or without
    # foreign keys enabled, which would leave phase and project_dependency
    # referring to a table this function then drops.
    try:
        connection.execute(PROJECT_TABLE.format(name="project_rebuilt"))
        connection.execute(
            f"INSERT INTO project_rebuilt ({names}) SELECT {names} FROM project")
        connection.execute("DROP TABLE project")
        connection.execute("ALTER TABLE project_rebuilt RENAME TO project")
        connection.commit()
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def migrate_dependencies_to_projects(connection):
    """Lift phase-level dependencies to the projects they linked, then drop them.

    Irreversible: intra-project links are discarded outright, so back the file up
    before upgrading. A pathological old file could translate into a cycle, which
    nothing repairs -- V3 is a write-time rule. The next dependency the user adds
    would then be rejected with a 409 naming that cycle, which is the prompt to
    unlink it.
    """
    if not table_exists(connection, "dependency"):
        return
    connection.execute(TRANSLATE_DEPENDENCIES)
    connection.execute("DROP TABLE dependency")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rows_to_dicts(rows):
    return [dict(row) for row in rows]


def as_flag(value):
    """Normalise a tick to the 0/1 SQLite actually stores.

    JSON gives us ``true``/``false``, an older export may give 0/1, and a hand-
    edited file may give neither. All of them collapse to an integer here so the
    column never holds a third thing.
    """
    return 1 if value else 0


def next_plan_sort_order(connection, project_id):
    """Where a new phase or checkpoint goes: last in one shared sequence.

    `phase.sort_order` and `milestone.sort_order` are one number line, because the
    project view draws the two interleaved and a checkpoint's place between two
    phases is the thing worth arranging. Taking each table's own MAX would put a
    new phase and a new checkpoint on the same number, which reads as a tie until
    the first drag renumbers the sequence -- so the MAX is read across both.

    Only *creation* shares this. Reordering renumbers the whole sequence from
    zero client-side, and nothing here validates the line: no rule reads the
    order, so a file with ties or gaps is still a well-formed file.
    """
    return connection.execute(
        """SELECT COALESCE(MAX(sort_order), -1) + 1 FROM (
               SELECT sort_order FROM phase WHERE project_id = ?
               UNION ALL
               SELECT sort_order FROM milestone WHERE project_id = ?
           )""",
        (project_id, project_id),
    ).fetchone()[0]


# --- settings ---------------------------------------------------------------


def get_settings():
    with connect() as connection:
        row = connection.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    return dict(row)


# Every column group that describes this deployment rather than the dataset, and
# each one holds a secret: the OIDC client secret and cookie key, and the tokens
# inside `issues_repos`. A prefix test is why they are named this way, and it is
# the single line standing between them and the JSON that gets emailed -- a
# column of either kind added without its prefix walks straight into the file.
PRIVATE_PREFIXES = ("sso_", "issues_", "migrated_")


def settings_for_export(settings):
    """The settings row minus sign-in and Issues configuration. See `export_all`.

    Also what every page is sent: anything that leaves the server for the main
    page goes through this, because those prefixes carry the client secret, the
    session key and the Issues tokens.
    """
    return {key: value for key, value in settings.items()
            if not key.startswith(PRIVATE_PREFIXES)}


def update_settings(fields):
    allowed = {
        "default_velocity_points_per_sprint",
        "sprint_length_days",
        "v1_tolerance_pct",
        "department_name",
        "review_big_points",
        "review_credit",
        # Sign-in configuration. `sso_enabled` is writable here because arming
        # goes through this one door, but the only caller that passes it is the
        # callback of a real sign-in -- never the settings page.
        "sso_issuer",
        "sso_client_id",
        "sso_identity_claim",
        "sso_allowlist",
        "sso_mode",
        "sso_enabled",
        # Secrets and deployment overrides. Absent from the caller's dict means
        # "leave the stored value alone" -- the page shows a mask, and a save
        # that echoed the mask back would store the dots. Present and empty is
        # the deliberate clear. `main.write_sso_config` decides which it is.
        "sso_client_secret",
        "sso_session_key",
        "sso_redirect_uri",
        "sso_allow_http",
        # The Issues repositories, as one JSON list. `main.write_issue_repos`
        # is the only caller: it cleans the list through `issues.clean_repo`,
        # carries forward a token the page sent back as a mask, and writes the
        # change log in the same breath.
        "issues_repos",
        # The Goal's headings. Shapes the project page and nothing else.
        "project_template",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if updates:
        assignments = ", ".join(f"{key} = ?" for key in updates)
        with connect() as connection:
            connection.execute(
                f"UPDATE settings SET {assignments} WHERE id = 1", list(updates.values())
            )
    return get_settings()


# --- the Issues change log ---------------------------------------------------
#
# Two functions, and they are the whole of it. See the `issues_audit` table's
# comment for the four bounds this must keep, and PROMPT.md amendment 7 for why
# a table the brief refuses exists at all.

# What the page shows without being asked for more. A settings log that needs
# paging is a settings log somebody is using as a history of the work.
CHANGE_LOG_LIMIT = 200


def log_issue_changes(rows):
    """Record configuration changes. Rows come from `issues.audit_diff`, never raw input.

    The caller passing rows it built itself is the one guard against a token
    reaching this table: `audit_diff` is where a token becomes the word 'changed',
    and nothing else may write here.
    """
    if not rows:
        return 0
    stamp = now_iso()
    with connect() as connection:
        connection.executemany(
            "INSERT INTO issues_audit (at, repo_ref, field, old_value, new_value) "
            "VALUES (?, ?, ?, ?, ?)",
            [(stamp, row["repo_ref"], row["field"], row.get("old", ""), row.get("new", ""))
             for row in rows],
        )
    return len(rows)


def list_issue_changes(limit=CHANGE_LOG_LIMIT):
    """The change log, newest first."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM issues_audit ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return rows_to_dicts(rows)


# --- who changed what --------------------------------------------------------
#
# See the `item_version` table comment for the bounds, and PROMPT.md amendment 8
# for why a log over planning data names a person where `issues_audit` does not.
#
# Every write here happens inside its caller's own transaction, on the connection
# the row was written on. That is the point: a version row that could exist
# without its write -- or a write without its row -- would be a log nobody can
# trust, which is worse than no log.

# The rows a version row may describe. A table not on this list has no history,
# and adding one is a decision, not a convenience.
VERSIONED = ("project", "phase", "deliverable", "milestone", "quarter_goal", "live_note")

# Written like any other column and never logged. `updated_at` is bookkeeping
# rather than something somebody typed, and `sort_order` is a drag: "who
# reordered this" is not the question this table exists for, and one drag down a
# list of ten would bury the date change underneath it.
UNLOGGED = ("updated_at", "sort_order")

ENV_VERSION_KEEP_DAYS = "MASTERMIND_VERSION_KEEP_DAYS"
# About five years. Long enough that the prune does not fire for years on a fresh
# install -- see `.env.example`, which says so out loud rather than implying a
# bound that bites.
VERSION_KEEP_DAYS = 1825

# What one read hands back without being asked for more, for `CHANGE_LOG_LIMIT`'s
# reason: a history that needs paging is one somebody is reading as a report.
VERSION_LOG_LIMIT = 200


def version_keep_days():
    """Days of field history to keep. 0 means never prune.

    Read here rather than captured at import: `app.config` applies `.env` to the
    environment when `app.main` is imported, and a module-level constant would
    miss it depending on import order. `auth.sso_env_off` reads its own the same
    way. A value that is not a whole number falls back rather than raising -- a
    typo in `.env` must not stop the app booting.
    """
    raw = os.environ.get(ENV_VERSION_KEEP_DAYS, "").strip()
    if not raw:
        return VERSION_KEEP_DAYS
    try:
        return max(0, int(raw))
    except ValueError:
        return VERSION_KEEP_DAYS


def changed_fields(before, after, columns):
    """The columns of `after` that differ from `before`, as (field, old, new).

    Compared as text, because that is how they are stored and how they are drawn:
    a `duration_weeks` that arrives as 2 where 2.0 was written is not a change
    somebody made and should not read as one. Columns in `UNLOGGED` are skipped.
    """
    found = []
    for column in columns:
        if column not in after or column in UNLOGGED:
            continue
        old = "" if before.get(column) is None else str(before.get(column))
        new = "" if after.get(column) is None else str(after.get(column))
        if old != new:
            found.append((column, old, new))
    return found


def record_version(connection, entity, entity_id, changes, author, stamp=None,
                   reason="", cause=""):
    """Log field changes on an open connection, inside the caller's transaction.

    `changes` is what `changed_fields` returns. One row per field, all sharing a
    stamp, so grouping by (entity, entity_id, at) recovers the whole edit.
    `reason` lands on every row of the edit -- a date and the weeks moved
    together for one cause, and the tip on either should say it -- and so does
    `cause`, the word picked beside it.
    """
    if not changes or entity not in VERSIONED:
        return 0
    stamp = stamp or now_iso()
    connection.executemany(
        "INSERT INTO item_version (entity, entity_id, field, old_value, new_value,"
        "                          author, at, reason, cause) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(entity, entity_id, field, old, new, author or "", stamp, reason or "", cause or "")
         for field, old, new in changes],
    )
    return len(changes)


def update_versioned(table, entity, row_id, updates, author, touch_updated_at=False,
                     reason="", cause=""):
    """UPDATE one row and log what actually moved, in a single transaction.

    The before-state is read on the connection the write lands on. That is the
    whole reason this exists rather than a `get_*` call beside the UPDATE: a
    version row that could exist without its write, or a write without its row,
    is a log nobody can trust.

    `updated_at` is written but never logged -- it is bookkeeping, not something
    somebody typed. The UPDATE runs whether or not a value differs, which is the
    behaviour these tables already had: a PUT carrying identical values still
    bumps the stamp, and only the log is quiet about it.
    """
    with connect() as connection:
        before = connection.execute(
            f"SELECT * FROM {table} WHERE id = ?", (row_id,)
        ).fetchone()
        if before is None:
            return
        changes = changed_fields(dict(before), updates, list(updates))
        written = dict(updates)
        if touch_updated_at:
            written["updated_at"] = now_iso()
        assignments = ", ".join(f"{key} = ?" for key in written)
        connection.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",
            list(written.values()) + [row_id],
        )
        record_version(connection, entity, row_id, changes, author, reason=reason, cause=cause)


# The `field` a creation is logged under. Empty, so it can never collide with a
# real column, and one row rather than one per field: "who made this" is a single
# fact, and nine rows saying it would bury the edits that came after.
CREATED_FIELD = ""


def record_creation(entity, entity_id, name, author):
    """Log that a row was made. One row, `field` empty, `new_value` its name."""
    if entity not in VERSIONED:
        return 0
    with connect() as connection:
        return record_version(connection, entity, entity_id,
                              [(CREATED_FIELD, "", name or "")], author)


def forget_many(connection, entity, entity_ids):
    """Drop the history of deleted rows, on the connection deleting them.

    A log that describes rows nobody can reach is a log that has to be explained
    every time somebody reads it. Callers collect the ids **before** the delete,
    because a cascade leaves nothing behind to look them up from.

    **This is deliberately not a record of who deleted something.** That was not
    asked for, and a deletion trail is the activity feed the brief still refuses.
    If it is ever wanted it is a fresh argument in PROMPT.md, not a column added
    because the table is already here.
    """
    ids = [int(one) for one in entity_ids]
    if entity not in VERSIONED or not ids:
        return 0
    holes = ",".join("?" for _ in ids)
    cursor = connection.execute(
        f"DELETE FROM item_version WHERE entity = ? AND entity_id IN ({holes})",
        [entity] + ids,
    )
    return cursor.rowcount


def list_versions(entity, entity_id, field="", limit=VERSION_LOG_LIMIT):
    """One row's history, newest first. `field` narrows it to a single column."""
    query = ("SELECT * FROM item_version WHERE entity = ? AND entity_id = ?"
             + (" AND field = ?" if field else "")
             + " ORDER BY id DESC LIMIT ?")
    arguments = [entity, entity_id] + ([field] if field else []) + [limit]
    with connect() as connection:
        rows = connection.execute(query, arguments).fetchall()
    return rows_to_dicts(rows)


def versions_in_year(year, fields):
    """Every logged change to `fields` in calendar `year`, oldest first.

    The year review's "slips, and why" list (PROMPT.md amendment 16) -- the one
    reader of version rows besides the hover tip, and like the tip it derives
    nothing: it lists what was moved and the sentence given at the time. Rows
    without a reason are read too, because an undo is recognised by the change
    it reverses, and the change it reverses may not have needed one.
    """
    fields = list(fields)
    if not fields:
        return []
    holes = ",".join("?" for _ in fields)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM item_version WHERE field IN ({holes}) AND substr(at, 1, 4) = ? "
            "ORDER BY at, id", fields + [f"{int(year):04d}"]).fetchall()
    return rows_to_dicts(rows)


def versions_of_fields(fields):
    """Every logged change to `fields`, in any year, oldest first.

    For planning accuracy (PROMPT.md amendment 17): a date due in January may
    have been moved the year before, so the calendar year is the wrong cut.
    """
    fields = list(fields)
    if not fields:
        return []
    holes = ",".join("?" for _ in fields)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT * FROM item_version WHERE field IN ({holes}) ORDER BY at, id",
            fields).fetchall()
    return rows_to_dicts(rows)


def blame(entity, entity_ids):
    """Who last touched each field of these rows: {entity_id: {field: row}}.

    One pair of queries for the whole subtree rather than one per box on screen --
    the project view draws a plan's worth of fields and wants every tip at once.
    Each row carries `changes`, the number of times that field has moved, so the
    hint can say how much history sits behind the line it is showing.
    """
    ids = [int(one) for one in entity_ids]
    if entity not in VERSIONED or not ids:
        return {}
    holes = ",".join("?" for _ in ids)
    with connect() as connection:
        tally = connection.execute(
            "SELECT entity_id, field, COUNT(*) AS changes FROM item_version "
            f"WHERE entity = ? AND entity_id IN ({holes}) "
            "GROUP BY entity_id, field",
            [entity] + ids,
        ).fetchall()
        rows = connection.execute(
            "SELECT entity_id, field, author, at, old_value, new_value, reason, cause "
            "FROM item_version WHERE id IN ("
            "    SELECT MAX(id) FROM item_version "
            f"    WHERE entity = ? AND entity_id IN ({holes}) "
            "    GROUP BY entity_id, field)",
            [entity] + ids,
        ).fetchall()
    counted = {(row["entity_id"], row["field"]): row["changes"] for row in tally}
    found = {}
    for row in rows:
        entry = dict(row)
        entry["changes"] = counted.get((row["entity_id"], row["field"]), 1)
        found.setdefault(row["entity_id"], {})[row["field"]] = entry
    return found


# --- who saved a sprint file -------------------------------------------------
#
# The rows only. The documents are markdown in `sprints/.history/` and belong to
# `main.write_sprint_file`, which is the one place every sprint write goes
# through. See the `sprint_edit` table comment and PROMPT.md amendment 9.

# What one read hands back, for `CHANGE_LOG_LIMIT`'s reason.
SPRINT_LOG_LIMIT = 200


def log_sprint_edit(file, author, summary, snapshot=""):
    """Record one save of a sprint file. `snapshot` names the copy it displaced."""
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO sprint_edit (file, at, author, summary, snapshot) "
            "VALUES (?, ?, ?, ?, ?)",
            (file, now_iso(), author or "", summary or "", snapshot or ""),
        )
    return cursor.lastrowid


def list_sprint_edits(file, limit=SPRINT_LOG_LIMIT):
    """One file's saves, newest first.

    **One file, never all of them.** A listing across files would be the activity
    feed Non-goals refuses -- you ask a file about itself, the way you ask a field
    about itself.
    """
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM sprint_edit WHERE file = ? ORDER BY id DESC LIMIT ?",
            (file, limit),
        ).fetchall()
    return rows_to_dicts(rows)


def last_sprint_edit(file):
    """The most recent save of a file, or None. Read by the coalescing rule."""
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM sprint_edit WHERE file = ? ORDER BY id DESC LIMIT 1",
            (file,),
        ).fetchone()
    return dict(row) if row else None


def forget_sprint_snapshots(names):
    """Blank the `snapshot` of rows whose file has been pruned off disk.

    The row stays: who saved and when is still true once the copy is gone. What
    stops being true is that the document can be read back, and a row pointing at
    a file that is not there would say otherwise.
    """
    wanted = [name for name in names or [] if name]
    if not wanted:
        return 0
    holes = ",".join("?" for _ in wanted)
    with connect() as connection:
        cursor = connection.execute(
            f"UPDATE sprint_edit SET snapshot = '' WHERE snapshot IN ({holes})",
            wanted,
        )
    return cursor.rowcount


PRUNE_VERSIONS = (
    "DELETE FROM item_version WHERE at < ? AND id NOT IN ("
    "    SELECT MAX(id) FROM item_version GROUP BY entity, entity_id, field)"
)


def prune_versions(days=None, connection=None):
    """Drop history older than `days`, keeping the newest row for every field.

    **The newest row per field is never pruned**, whatever its age: it is what the
    hover tip reads, and a field nobody has touched since last January must still
    be able to say who set it. What expires is the history behind it.

    `MAX(id)` rather than `MAX(at)` picks the survivor, because every row of one
    write shares a stamp and `at` alone could tie.

    `connection` lets `init_db` run this inside the transaction it already has.
    """
    days = version_keep_days() if days is None else days
    if not days:
        return 0
    cutoff = (datetime.now(timezone.utc)
              - timedelta(days=days)).isoformat(timespec="seconds")
    if connection is not None:
        return connection.execute(PRUNE_VERSIONS, (cutoff,)).rowcount
    with connect() as open_connection:
        return open_connection.execute(PRUNE_VERSIONS, (cutoff,)).rowcount


# --- people -----------------------------------------------------------------
#
# A directory, not an account model. See the `person` table's comment for what
# this must never grow, and PROMPT.md amendment 6 for why it exists at all.


def list_people():
    """Everyone who can be named, best display name first, then handle."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM person "
            "ORDER BY display_name = '', display_name COLLATE NOCASE, "
            "handle COLLATE NOCASE"
        ).fetchall()
    return rows_to_dicts(rows)


def upsert_person(sub, handle, display_name=""):
    """Record who just signed in. Claims a seeded row rather than duplicating it.

    Three cases, in order. A row already carrying this `sub` is the same person
    and is updated -- a realm that renames a username must move the handle, not
    fork the row. Otherwise a sub-less row with this handle is the allowlist seed
    for exactly this person, and signing in is what claims it. Otherwise this is
    somebody new, which happens whenever `sso_mode` is 'any'.

    `display_name` is left alone when the caller has none, so a realm that stops
    sending the `name` claim does not blank what it sent last time.
    """
    handle = (handle or "").strip()
    if not handle:
        return None
    sub = (sub or "").strip() or None
    display_name = (display_name or "").strip()

    with connect() as connection:
        existing = None
        if sub:
            existing = connection.execute(
                "SELECT * FROM person WHERE sub = ?", (sub,)
            ).fetchone()
        if existing is None:
            existing = connection.execute(
                "SELECT * FROM person WHERE handle = ? AND sub IS NULL", (handle,)
            ).fetchone()

        if existing is None:
            connection.execute(
                "INSERT INTO person (sub, handle, display_name) VALUES (?, ?, ?)",
                (sub, handle, display_name),
            )
        else:
            connection.execute(
                "UPDATE person SET sub = ?, handle = ?, display_name = ? WHERE id = ?",
                (sub or existing["sub"], handle,
                 display_name or existing["display_name"], existing["id"]),
            )
        row = connection.execute(
            "SELECT * FROM person WHERE handle = ?", (handle,)
        ).fetchone()
    return dict(row) if row else None


def seed_people(handles):
    """Add allowlist entries nobody has signed in as yet. Returns how many landed.

    The picker is useful before anyone has signed in because the allowlist
    already names everyone permitted -- which is what saves this feature an admin
    screen. `INSERT OR IGNORE` leans on the NOCASE UNIQUE on `handle`, so an
    entry that differs only in case is the person already there.
    """
    wanted = [handle.strip() for handle in handles or [] if handle.strip()]
    if not wanted:
        return 0
    added = 0
    with connect() as connection:
        for handle in wanted:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO person (sub, handle) VALUES (NULL, ?)",
                (handle,),
            )
            added += cursor.rowcount or 0
    return added


# --- projects ---------------------------------------------------------------


def list_projects(stages=None):
    """Every project, or only those in `stages`.

    Finished work sorts to the very bottom and ideas just above it, so the
    middle of the list is the work actually in flight. Both have to be pushed
    explicitly: a done project keeps its dates and would otherwise sort by
    them, and an idea has none at all, so date order alone would scatter the
    two through the live projects from opposite ends.
    """
    query = ("SELECT * FROM project ORDER BY stage = 'done', stage = 'idea', "
             "stage = 'planned', start_date = '', start_date, id")
    with connect() as connection:
        rows = connection.execute(query).fetchall()
    projects = rows_to_dicts(rows)
    if stages is None:
        return projects
    wanted = set(stages)
    return [project for project in projects if project["stage"] in wanted]


def list_causes():
    """The baseline causes, then any other the team has used.

    The way a picker offers tracks: what exists is what the rows spell, on a
    project closed without finishing or on a moved date. Nothing is counted -- a
    cause is a word to pick, not a tally.
    """
    with connect() as connection:
        rows = connection.execute(
            "SELECT end_cause AS cause FROM project WHERE end_cause <> '' "
            "UNION SELECT cause FROM item_version WHERE cause <> '' "
            "ORDER BY cause").fetchall()
    return list(CAUSES) + [row[0] for row in rows if row[0] not in CAUSES]


def get_project(project_id):
    with connect() as connection:
        row = connection.execute("SELECT * FROM project WHERE id = ?", (project_id,)).fetchone()
    return dict(row) if row else None


def create_project(name, start_date, description="", goal="", velocity_override=None,
                   stage="active", track="", tier=0, kind="", owner="", notes="",
                   live_on="", enhances=None, author=""):
    timestamp = now_iso()
    with connect() as connection:
        cursor = connection.execute(
            """INSERT INTO project (name, description, goal, start_date,
                                    velocity_override, stage, track, tier, kind,
                                    owner, notes, live_on, enhances,
                                    created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (name, description, goal, start_date, velocity_override, stage, track,
             tier, kind, owner, notes, live_on, enhances, timestamp, timestamp),
        )
        project_id = cursor.lastrowid
    record_creation("project", project_id, name, author)
    return get_project(project_id)


def update_project(project_id, fields, author="", reason="", cause=""):
    allowed = {"name", "description", "goal", "start_date", "velocity_override",
               "stage", "track", "tier", "kind", "owner", "notes",
               "end_kind", "end_note", "end_cause", "end_on",
               "live_on", "retired_on", "enhances"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if updates:
        update_versioned("project", "project", project_id, updates, author,
                         touch_updated_at=True, reason=reason, cause=cause)
    return get_project(project_id)


def retrack_projects(changes, author=""):
    """Rewrite `track` on many projects at once. `changes` is (id, track) pairs.

    One statement in one transaction, because a track level is only the strings
    the rows spell: half a rewrite is a level that exists under two names, which
    the map would draw as two rings. Row by row through `update_project` could
    leave exactly that behind.

    Logged for the same reason a single edit is: a project that moved level and
    nobody knows who is exactly the question amendment 8 exists for, and a bulk
    path that quietly skipped the log would make the answer depend on which
    button was pressed.
    """
    pairs = list(changes)
    if not pairs:
        return 0
    timestamp = now_iso()
    with connect() as connection:
        holes = ",".join("?" for _ in pairs)
        before = {row["id"]: row["track"] for row in connection.execute(
            f"SELECT id, track FROM project WHERE id IN ({holes})",
            [project_id for project_id, _ in pairs]).fetchall()}
        connection.executemany(
            "UPDATE project SET track = ?, updated_at = ? WHERE id = ?",
            [(track, timestamp, project_id) for project_id, track in pairs],
        )
        for project_id, track in pairs:
            old = before.get(project_id)
            if old is not None and str(old) != str(track):
                record_version(connection, "project", project_id,
                               [("track", str(old), str(track))], author, timestamp)
    return len(pairs)


def delete_project(project_id):
    """Delete a project, its plan, and the history of everything in it.

    **The cascade is the part to keep in step.** `phase`, `deliverable` and
    `milestone` all go with the project through `ON DELETE CASCADE`, and their
    version rows have no foreign key to follow -- `item_version.entity` is
    polymorphic on purpose. So the ids are collected before the delete and their
    history is dropped explicitly. Miss this and the log keeps describing rows
    nobody can reach.
    """
    with connect() as connection:
        phase_ids = [row["id"] for row in connection.execute(
            "SELECT id FROM phase WHERE project_id = ?", (project_id,)).fetchall()]
        deliverable_ids = [row["id"] for row in connection.execute(
            "SELECT d.id FROM deliverable d JOIN phase p ON d.phase_id = p.id "
            "WHERE p.project_id = ?", (project_id,)).fetchall()]
        milestone_ids = [row["id"] for row in connection.execute(
            "SELECT id FROM milestone WHERE project_id = ?", (project_id,)).fetchall()]
        forget_many(connection, "phase", phase_ids)
        forget_many(connection, "deliverable", deliverable_ids)
        forget_many(connection, "milestone", milestone_ids)
        forget_many(connection, "live_note", [row["id"] for row in connection.execute(
            "SELECT id FROM live_note WHERE project_id = ?", (project_id,)).fetchall()])
        forget_many(connection, "project", [project_id])
        connection.execute("DELETE FROM project WHERE id = ?", (project_id,))


# --- phases -----------------------------------------------------------------


def list_phases(project_id):
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM phase WHERE project_id = ? ORDER BY sort_order, start_date, id",
            (project_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def get_phase(phase_id):
    with connect() as connection:
        row = connection.execute("SELECT * FROM phase WHERE id = ?", (phase_id,)).fetchone()
    return dict(row) if row else None


def create_phase(project_id, name, start_date, duration_weeks, effort_points,
                 description="", status="planned", challenge="", author=""):
    with connect() as connection:
        next_order = next_plan_sort_order(connection, project_id)
        cursor = connection.execute(
            """INSERT INTO phase (project_id, name, description, start_date,
                                  duration_weeks, effort_points, status, sort_order,
                                  challenge)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (project_id, name, description, start_date, duration_weeks,
             effort_points, status, next_order, challenge),
        )
        phase_id = cursor.lastrowid
    record_creation("phase", phase_id, name, author)
    return get_phase(phase_id)


def update_phase(phase_id, fields, author="", reason="", cause=""):
    allowed = {"name", "description", "start_date", "duration_weeks",
               "effort_points", "status", "sort_order", "challenge",
               "baseline_start", "baseline_end", "delivered_on"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if updates:
        update_versioned("phase", "phase", phase_id, updates, author, reason=reason, cause=cause)
    return get_phase(phase_id)


def delete_phase(phase_id):
    """Delete a phase and its deliverables, history included. See `delete_project`."""
    with connect() as connection:
        deliverable_ids = [row["id"] for row in connection.execute(
            "SELECT id FROM deliverable WHERE phase_id = ?", (phase_id,)).fetchall()]
        forget_many(connection, "deliverable", deliverable_ids)
        forget_many(connection, "phase", [phase_id])
        connection.execute("DELETE FROM phase WHERE id = ?", (phase_id,))


def list_all_phases():
    """Every phase across every project, for the portfolio view."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM phase ORDER BY project_id, sort_order, start_date, id"
        ).fetchall()
    return rows_to_dicts(rows)


def phases_by_project():
    """Every phase grouped by project id, for the map view."""
    grouped = {}
    for phase in list_all_phases():
        grouped.setdefault(phase["project_id"], []).append(phase)
    return grouped


# --- deliverables -----------------------------------------------------------


def list_deliverables(phase_id):
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM deliverable WHERE phase_id = ? ORDER BY sort_order, id",
            (phase_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def deliverables_by_phase(project_id):
    """Every deliverable in a project, grouped by phase id."""
    with connect() as connection:
        rows = connection.execute(
            """SELECT d.* FROM deliverable d
               JOIN phase p ON p.id = d.phase_id
               WHERE p.project_id = ?
               ORDER BY d.sort_order, d.id""",
            (project_id,),
        ).fetchall()
    grouped = {}
    for row in rows_to_dicts(rows):
        grouped.setdefault(row["phase_id"], []).append(row)
    return grouped


def deliverables_by_project():
    """Every deliverable grouped by the project it belongs to.

    The project list needs deliverable coverage for all projects at once, and
    `deliverables_by_phase` would be one query each.
    """
    with connect() as connection:
        rows = connection.execute(
            """SELECT d.*, p.project_id FROM deliverable d
               JOIN phase p ON p.id = d.phase_id
               ORDER BY d.sort_order, d.id"""
        ).fetchall()
    grouped = {}
    for row in rows_to_dicts(rows):
        grouped.setdefault(row["project_id"], []).append(row)
    return grouped


def get_deliverable(deliverable_id):
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM deliverable WHERE id = ?", (deliverable_id,)
        ).fetchone()
    return dict(row) if row else None


def create_deliverable(phase_id, name, description="", done=False, author=""):
    with connect() as connection:
        next_order = connection.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM deliverable WHERE phase_id = ?",
            (phase_id,),
        ).fetchone()[0]
        cursor = connection.execute(
            """INSERT INTO deliverable (phase_id, name, description, done, sort_order)
               VALUES (?, ?, ?, ?, ?)""",
            (phase_id, name, description, as_flag(done), next_order),
        )
        deliverable_id = cursor.lastrowid
    record_creation("deliverable", deliverable_id, name, author)
    return get_deliverable(deliverable_id)


def update_deliverable(deliverable_id, fields, author=""):
    allowed = {"name", "description", "done", "sort_order"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if "done" in updates:
        updates["done"] = as_flag(updates["done"])
    if updates:
        update_versioned("deliverable", "deliverable", deliverable_id, updates, author)
    return get_deliverable(deliverable_id)


def delete_deliverable(deliverable_id):
    with connect() as connection:
        forget_many(connection, "deliverable", [deliverable_id])
        connection.execute("DELETE FROM deliverable WHERE id = ?", (deliverable_id,))


# --- milestones -------------------------------------------------------------


def list_milestones(project_id):
    """A project's checkpoints, in the order they were arranged.

    Sorted by `sort_order` and not by date, like phases and deliverables: order
    is the user's arrangement, and an undated milestone has no date to sort on.
    """
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM milestone WHERE project_id = ? ORDER BY sort_order, id",
            (project_id,),
        ).fetchall()
    return rows_to_dicts(rows)


def milestones_by_project():
    """Every milestone grouped by project id.

    The project list and the map need milestone coverage for every project at
    once -- the stage ladder now reads it -- and `list_milestones` would be one
    query each. The twin of `deliverables_by_project`.
    """
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM milestone ORDER BY sort_order, id"
        ).fetchall()
    grouped = {}
    for row in rows_to_dicts(rows):
        grouped.setdefault(row["project_id"], []).append(row)
    return grouped


def get_milestone(milestone_id):
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM milestone WHERE id = ?", (milestone_id,)
        ).fetchone()
    return dict(row) if row else None


def create_milestone(project_id, name, description="", target_date="",
                     achieved=False, author=""):
    with connect() as connection:
        next_order = next_plan_sort_order(connection, project_id)
        cursor = connection.execute(
            """INSERT INTO milestone (project_id, name, description, target_date,
                                      achieved, sort_order)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (project_id, name, description, target_date, as_flag(achieved),
             next_order),
        )
        milestone_id = cursor.lastrowid
    record_creation("milestone", milestone_id, name, author)
    return get_milestone(milestone_id)


def update_milestone(milestone_id, fields, author="", reason="", cause=""):
    allowed = {"name", "description", "target_date", "achieved", "sort_order",
               "baseline_target", "achieved_on"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if "achieved" in updates:
        updates["achieved"] = as_flag(updates["achieved"])
    if updates:
        update_versioned("milestone", "milestone", milestone_id, updates, author,
                         reason=reason, cause=cause)
    return get_milestone(milestone_id)


SHIFT_COLUMNS = {"phase": "start_date", "milestone": "target_date"}


def shift_dates(project_id, moves, author="", orders=(), reason="", fill=None, cause=""):
    """Re-date several rows of one project in one transaction, or none of them.

    `moves` is a list of (kind, id, expected, new): `kind` is "phase" or
    "milestone", `expected` the date the caller was looking at. If any row is
    missing, belongs to another project, or no longer holds `expected`, nothing
    is written and the offending items come back -- the caller answers 409. The
    `expect` guard of a single-field PUT, for a batch: a shift that landed on
    half its rows would be worse than one that landed on none.

    Each row moved is logged in `item_version` under the same stamp, so the
    hover tip on each date names who shifted it -- and `reason`, which on a
    committed project says which edit the shift followed (amendment 15). A row
    with no baseline yet gets one from the date it held before the move:
    `fill(kind, before, after)` returns the columns to add, and the caller
    passes `validation.baseline_fill` bound to the project's stage, so the rule
    stays in the module that holds rules.

    `orders` is a list of (kind, id, sort_order) written in the same transaction
    -- the banner's "re-place by date", or an undo putting the order back. Not
    guarded and not logged, as a drag is not (`savePlanOrder`): order is
    arrangement, and `sort_order` is in `UNLOGGED`. A row of another project is
    skipped rather than refused, since nothing about it was shown.
    """
    stale = []
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        stamp = now_iso()
        for kind, row_id, expected, new in moves:
            column = SHIFT_COLUMNS[kind]
            row = connection.execute(
                f"SELECT * FROM {kind} WHERE id = ?", (row_id,)).fetchone()
            if (row is None or row["project_id"] != project_id
                    or (row[column] or "") != (expected or "")):
                stale.append({"kind": kind, "id": row_id,
                              "current": row[column] if row is not None else None})
                continue
            before = dict(row)
            written = {column: new}
            if fill:
                written.update(fill(kind, before, {**before, column: new}))
            changes = changed_fields(before, written, list(written))
            assignments = ", ".join(f"{key} = ?" for key in written)
            connection.execute(
                f"UPDATE {kind} SET {assignments} WHERE id = ?",
                list(written.values()) + [row_id])
            record_version(connection, kind, row_id, changes, author, stamp,
                           reason=reason, cause=cause)
        if not stale:
            for kind, row_id, sort_order in orders:
                connection.execute(
                    f"UPDATE {kind} SET sort_order = ? WHERE id = ? AND project_id = ?",
                    (int(sort_order), row_id, project_id))
        if stale:
            connection.rollback()
    return stale


def set_baselines(project_id, baselines, author="", reason="", cause=""):
    """Write baseline columns on many rows of one project, in one transaction.

    `baselines` is a list of (kind, id, columns). The caller decides which rows
    and what values -- a commit-line crossing fills only the empty ones, the
    explicit re-baseline replaces all of them -- and each row is logged with
    `reason` under one stamp, so a re-baseline reads as one act.
    """
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        stamp = now_iso()
        written = 0
        for kind, row_id, columns in baselines:
            if kind not in SHIFT_COLUMNS or not columns:
                continue
            row = connection.execute(
                f"SELECT * FROM {kind} WHERE id = ? AND project_id = ?",
                (row_id, project_id)).fetchone()
            if row is None:
                continue
            changes = changed_fields(dict(row), columns, list(columns))
            if not changes:
                continue
            assignments = ", ".join(f"{key} = ?" for key in columns)
            connection.execute(
                f"UPDATE {kind} SET {assignments} WHERE id = ?",
                list(columns.values()) + [row_id])
            record_version(connection, kind, row_id, changes, author, stamp,
                           reason=reason, cause=cause)
            written += 1
    return written


def log_project_event(project_id, field, new_value, author="", reason="", cause=""):
    """One version row on a project that is not a column write: a re-baseline.

    Logged so the project's own history says when the promise was reset, by
    whom and why -- the rows it reset each carry the same reason as well.
    """
    with connect() as connection:
        record_version(connection, "project", project_id,
                       [(field, "", new_value)], author, reason=reason, cause=cause)


def delete_milestone(milestone_id):
    with connect() as connection:
        forget_many(connection, "milestone", [milestone_id])
        connection.execute("DELETE FROM milestone WHERE id = ?", (milestone_id,))


# --- quarter goals ----------------------------------------------------------
#
# Keyed by period, so there is no create-then-edit dance: the roadmap draws a
# column for a quarter whether or not a row exists for it, and writing one is an
# upsert. A goal nobody has written is an absent row, not a blank one.


def quarter_goals_by_period():
    """Every quarter goal, keyed by its period. The shape the roadmap reads.

    A dict rather than a list because the caller has a column per period and
    wants to ask for one; the twin of `deliverables_by_project` in intent.
    """
    with connect() as connection:
        rows = connection.execute("SELECT * FROM quarter_goal ORDER BY period").fetchall()
    return {row["period"]: row for row in rows_to_dicts(rows)}


def get_quarter_goal(period):
    with connect() as connection:
        row = connection.execute(
            "SELECT * FROM quarter_goal WHERE period = ?", (period,)
        ).fetchone()
    return dict(row) if row else None


def set_quarter_goal(period, fields, author=""):
    """Write one period's goal, creating the row if it is the first write.

    Only the named fields move: a PUT carrying just `achieved` ticks the quarter
    without touching what was written in it, which is what the tick on the
    column header sends.
    """
    allowed = {"goal", "target", "achieved"}
    updates = {key: value for key, value in fields.items() if key in allowed}
    if "achieved" in updates:
        updates["achieved"] = as_flag(updates["achieved"])

    with connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO quarter_goal (period) VALUES (?)", (period,)
        )
        # Keyed by period, so the row id is looked up rather than handed in --
        # `item_version.entity_id` is the id for every entity, and a period
        # string in that column would be the one exception to explain forever.
        row = connection.execute(
            "SELECT * FROM quarter_goal WHERE period = ?", (period,)
        ).fetchone()
        if updates and row is not None:
            changes = changed_fields(dict(row), updates, list(updates))
            assignments = ", ".join(f"{key} = ?" for key in updates)
            connection.execute(
                f"UPDATE quarter_goal SET {assignments} WHERE period = ?",
                list(updates.values()) + [period],
            )
            record_version(connection, "quarter_goal", row["id"], changes, author)
    return get_quarter_goal(period)


def delete_quarter_goal(period):
    """Clear a period back to having no goal at all.

    Deleting rather than blanking, so "nobody has written one" stays one state
    instead of two that look the same on screen.
    """
    with connect() as connection:
        row = connection.execute(
            "SELECT id FROM quarter_goal WHERE period = ?", (period,)).fetchone()
        if row is not None:
            forget_many(connection, "quarter_goal", [row["id"]])
        connection.execute("DELETE FROM quarter_goal WHERE period = ?", (period,))


# --- a live project's log ------------------------------------------------------


def list_live_notes(project_id):
    """One project's log, newest day first."""
    with connect() as connection:
        return rows_to_dicts(connection.execute(
            "SELECT * FROM live_note WHERE project_id = ? ORDER BY noted_on DESC, id DESC",
            (project_id,)).fetchall())


def get_live_note(note_id):
    with connect() as connection:
        row = connection.execute("SELECT * FROM live_note WHERE id = ?", (note_id,)).fetchone()
    return dict(row) if row else None


def create_live_note(project_id, noted_on, text, link="", author=""):
    with connect() as connection:
        note_id = connection.execute(
            "INSERT INTO live_note (project_id, noted_on, text, link) VALUES (?, ?, ?, ?)",
            (project_id, noted_on, text, link)).lastrowid
    record_creation("live_note", note_id, text, author)
    return get_live_note(note_id)


def update_live_note(note_id, fields, author=""):
    updates = {key: value for key, value in fields.items() if key in ("noted_on", "text", "link")}
    if updates:
        update_versioned("live_note", "live_note", note_id, updates, author)
    return get_live_note(note_id)


def delete_live_note(note_id):
    with connect() as connection:
        forget_many(connection, "live_note", [note_id])
        connection.execute("DELETE FROM live_note WHERE id = ?", (note_id,))


# --- wins --------------------------------------------------------------------

WIN_COLUMNS = ("project_id", "summary", "said_by", "won_on", "link")


def list_wins(win_id=None):
    """Every entry, newest first, each with its images named but not loaded."""
    where, args = ("WHERE f.id = ?", (win_id,)) if win_id is not None else ("", ())
    with connect() as connection:
        entries = rows_to_dicts(connection.execute(
            f"""SELECT f.*, COALESCE(p.name, '') AS project_name
                FROM win f LEFT JOIN project p ON p.id = f.project_id
                {where} ORDER BY f.won_on DESC, f.id DESC""", args).fetchall())
        images = rows_to_dicts(connection.execute(
            "SELECT id, win_id, name FROM win_image ORDER BY id").fetchall())
    held = {}
    for image in images:
        held.setdefault(image.pop("win_id"), []).append(image)
    return [{**entry, "images": held.get(entry["id"], [])} for entry in entries]


def get_win(win_id):
    found = list_wins(win_id)
    return found[0] if found else None


def create_win(fields, images=()):
    """Write one entry with its images, `(name, type, bytes)` each, or nothing."""
    with connect() as connection:
        cursor = connection.execute(
            f"INSERT INTO win ({', '.join(WIN_COLUMNS)}) VALUES (?, ?, ?, ?, ?)",
            [fields[column] for column in WIN_COLUMNS])
        connection.executemany(
            "INSERT INTO win_image (win_id, name, type, data) VALUES (?, ?, ?, ?)",
            [(cursor.lastrowid, *image) for image in images])
    return get_win(cursor.lastrowid)


def update_win(win_id, fields, add=(), drop=()):
    """Change an entry's fields, and add or drop images, in one write."""
    updates = {key: value for key, value in fields.items() if key in WIN_COLUMNS}
    with connect() as connection:
        if updates:
            connection.execute(
                f"UPDATE win SET {', '.join(f'{key} = ?' for key in updates)} WHERE id = ?",
                [*updates.values(), win_id])
        connection.executemany(
            "DELETE FROM win_image WHERE id = ? AND win_id = ?",
            [(image_id, win_id) for image_id in drop])
        connection.executemany(
            "INSERT INTO win_image (win_id, name, type, data) VALUES (?, ?, ?, ?)",
            [(win_id, *image) for image in add])
    return get_win(win_id)


def delete_win(win_id):
    with connect() as connection:
        connection.execute("DELETE FROM win WHERE id = ?", (win_id,))


def get_win_image(image_id):
    with connect() as connection:
        row = connection.execute(
            "SELECT name, type, data FROM win_image WHERE id = ?", (image_id,)).fetchone()
    return dict(row) if row else None


# --- dependencies -----------------------------------------------------------


def list_dependencies(project_id):
    """Every dependency the project is an end of, in either direction.

    The project view needs both: what has to land before this can start, and
    what is waiting on it. Each row carries the *other* project's name so the
    view can label the link without a second fetch.
    """
    with connect() as connection:
        rows = connection.execute(
            """SELECT d.*, p.name AS predecessor_name, s.name AS successor_name
                 FROM project_dependency d
                 JOIN project p ON p.id = d.predecessor_project_id
                 JOIN project s ON s.id = d.successor_project_id
                WHERE d.predecessor_project_id = ? OR d.successor_project_id = ?
                ORDER BY d.id""",
            (project_id, project_id),
        ).fetchall()
    return rows_to_dicts(rows)


def list_all_dependencies(with_names=False):
    """Every dependency in the dataset. Names are for display only."""
    columns = (", p.name AS predecessor_name, s.name AS successor_name"
               if with_names else "")
    joins = ("""JOIN project p ON p.id = d.predecessor_project_id
                JOIN project s ON s.id = d.successor_project_id"""
             if with_names else "")
    with connect() as connection:
        rows = connection.execute(
            f"SELECT d.*{columns} FROM project_dependency d {joins} ORDER BY d.id"
        ).fetchall()
    return rows_to_dicts(rows)


def create_dependency(predecessor_project_id, successor_project_id):
    with connect() as connection:
        cursor = connection.execute(
            """INSERT OR IGNORE INTO project_dependency
                   (predecessor_project_id, successor_project_id)
               VALUES (?, ?)""",
            (predecessor_project_id, successor_project_id),
        )
        dependency_id = cursor.lastrowid
    return {
        "id": dependency_id,
        "predecessor_project_id": predecessor_project_id,
        "successor_project_id": successor_project_id,
    }


def delete_dependency(dependency_id):
    with connect() as connection:
        connection.execute(
            "DELETE FROM project_dependency WHERE id = ?", (dependency_id,)
        )


# --- export / import --------------------------------------------------------


def export_all():
    """Whole dataset as plain JSON-ready dicts."""
    with connect() as connection:
        projects = rows_to_dicts(connection.execute("SELECT * FROM project").fetchall())
        phases = rows_to_dicts(connection.execute("SELECT * FROM phase").fetchall())
        deliverables = rows_to_dicts(connection.execute("SELECT * FROM deliverable").fetchall())
        dependencies = rows_to_dicts(
            connection.execute("SELECT * FROM project_dependency").fetchall()
        )
        milestones = rows_to_dicts(connection.execute("SELECT * FROM milestone").fetchall())
        quarter_goals = rows_to_dicts(
            connection.execute("SELECT * FROM quarter_goal").fetchall()
        )
        live_notes = rows_to_dicts(connection.execute("SELECT * FROM live_note").fetchall())
        wins = rows_to_dicts(connection.execute("SELECT * FROM win").fetchall())
        win_images = [
            {**dict(row), "data": base64.b64encode(row["data"]).decode("ascii")}
            for row in connection.execute("SELECT * FROM win_image").fetchall()
        ]
    return {
        # 3 added project.stage/track and settings.department_name; 4 dropped
        # the deliverable estimate and the V5 tolerance; 5 added deliverable.done;
        # 6 moved dependencies from phases up to projects; 7 added project.tier;
        # 8 added the 'planned' stage; 9 added project.draft_complete; 10 added
        # the milestone table and dropped draft_complete again.
        # Reads stay tolerant of older files, so a version-2 through -9 export
        # still imports -- fields that no longer exist are ignored, ones that did
        # not exist yet fall back to their default, and phase-level dependencies
        # are translated on the way in. Nothing in an older file is ever
        # 'planned', so no translation is needed for version 8. A pre-10 file has
        # no milestones, which reads as a plan still being drafted -- the same
        # quiet default `draft_complete` arrived with, and the honest one: a file
        # written before checkpoints existed cannot say what it was aiming at.
        # 11 added quarter goals -- a pre-11 file simply has none, which reads
        # as a roadmap nobody has written a goal on yet. 12 added project.kind,
        # and a pre-12 file arrives unclassified, which is the honest reading: it
        # was written by a tool that could not say what sort of work a project
        # was. 13 added project.owner and phase.challenge; a pre-13 file arrives
        # with nobody named and nothing raised, since it could record neither.
        # Unlike `person` and `item_version` both travel: an owner is planning
        # text the team typed, like a goal, and the export is the plan -- so an
        # export now names who answers for each project. PROMPT.md amendment 10.
        # 14 added project.notes and settings.project_template; a pre-14 file
        # arrives with no notes and leaves this deployment's template as it is.
        # PROMPT.md amendment 13.
        # 15 added the promise and the delivery (amendment 15): phase
        # baseline_start / baseline_end / delivered_on, milestone baseline_target
        # / achieved_on. They travel -- they are what was promised and when it
        # landed, which is the plan's own record. A pre-15 file arrives with no
        # baseline and no actual date, the honest reading. The reasons do not
        # travel: they live in `item_version`, which never does.
        # 16 added project.end_kind / end_note / end_cause / end_on (amendment 18), and
        # changed what every checkpoint reached means: it read `done` before and
        # reads `ready` now. A pre-16 file is converted on the way in by
        # `import_all` -- the same one-time step `migrate_ready_stage` runs on a
        # live file -- so an old backup restores as it was shown when made.
        # 17 added wins and win_images, the pictures as base64
        # (amendment 22). A pre-17 file has none.
        # 18 added project.live_on / retired_on / enhances and live_notes
        # (amendment 24). In a pre-18 file nothing is live.
        "version": 18,
        "exported_at": now_iso(),
        # Sign-in configuration is stripped rather than exported. It describes
        # this deployment's gate, not the dataset -- an issuer and an allowlist
        # mean nothing on the machine an export is carried to, and an export is
        # the file that gets emailed. `import_all` names its six settings
        # columns explicitly, so a restore leaves the gate exactly as it found
        # it. The version does not move: what a consumer reads is unchanged.
        #
        # `person` is absent for the same reason and it is absent by omission --
        # this function names its tables, so the safeguard is that nobody adds a
        # line for it. A directory of one realm's handles means nothing on the
        # machine an export is carried to, and an export names people. It
        # rebuilds from the allowlist and the next sign-in. The version does not
        # move here either.
        #
        # `item_version` and `issues_audit` are absent on the same footing.
        # `item_version` names people harder than `person` does -- a handle
        # against every field somebody moved -- and `import_all` clears it rather
        # than reading it, because ids are preserved across an import and a log
        # carried onto another dataset would attach real names to rows that now
        # mean something else.
        # `issues_audit` is absent for the reason `person` is, and by the same
        # mechanism -- omission from the list of tables above. It records this
        # deployment's connection settings, not the dataset.
        "settings": settings_for_export(get_settings()),
        "projects": projects,
        "phases": phases,
        "deliverables": deliverables,
        "dependencies": dependencies,
        "milestones": milestones,
        "quarter_goals": quarter_goals,
        "live_notes": live_notes,
        "wins": wins,
        "win_images": win_images,
    }


def project_dependencies_from(payload):
    """The payload's dependencies as project links, whatever version wrote it.

    A version-6 file already stores project ids. Anything older stored phase
    ids, so those are looked up through the payload's own phases and lifted to
    the projects they belonged to -- same as `migrate_dependencies_to_projects`,
    including dropping links that collapse onto a single project. Ids are not
    preserved when translating: several phase links can fold into one project
    link, so they are renumbered from scratch.
    """
    rows = payload.get("dependencies", [])
    if any("predecessor_project_id" in row for row in rows):
        return [
            {
                "id": row["id"],
                "predecessor_project_id": row["predecessor_project_id"],
                "successor_project_id": row["successor_project_id"],
            }
            for row in rows
        ]

    project_of = {phase["id"]: phase["project_id"]
                  for phase in payload.get("phases", [])}
    seen = []
    for row in rows:
        predecessor = project_of.get(row.get("predecessor_phase_id"))
        successor = project_of.get(row.get("successor_phase_id"))
        if predecessor is None or successor is None or predecessor == successor:
            continue
        pair = (predecessor, successor)
        if pair not in seen:
            seen.append(pair)

    return [
        {"id": index, "predecessor_project_id": predecessor,
         "successor_project_id": successor}
        for index, (predecessor, successor) in enumerate(seen, start=1)
    ]


def export_version(payload):
    """The `version` an export says it is, or 0 when it says nothing readable."""
    try:
        return int(payload.get("version") or 0)
    except (TypeError, ValueError):
        return 0


def import_all(payload):
    """Replace the entire dataset with `payload`. Destructive by design.

    Ids are preserved so dependency links survive the round trip -- except when
    a pre-version-6 file has to have its phase links translated, which cannot
    keep them.

    `person` is not cleared, for the reason the `sso_*` columns are not written:
    it describes this deployment's realm rather than the dataset, and importing
    somebody's plan must not empty the directory the sprint files are written
    against. It is not in the payload either -- see `export_all`.

    **`item_version` is cleared, and that is the opposite call for a reason.**
    Ids are preserved here so dependency links survive, which means an incoming
    dataset reuses the numbers the outgoing one had. A history left in place
    would go on naming real people against rows that are now somebody else's
    work. Wrong attribution is worse than none, so the log starts empty and
    fills from the first edit after the import.
    """
    with connect() as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM item_version")
        connection.execute("DELETE FROM project_dependency")
        connection.execute("DELETE FROM quarter_goal")
        connection.execute("DELETE FROM live_note")
        connection.execute("DELETE FROM win_image")
        connection.execute("DELETE FROM win")
        connection.execute("DELETE FROM milestone")
        connection.execute("DELETE FROM deliverable")
        connection.execute("DELETE FROM phase")
        connection.execute("DELETE FROM project")

        # The six dataset settings, named one by one. The `sso_*` columns are
        # deliberately absent: importing somebody's plan must not reconfigure --
        # or disarm -- the gate on this machine.
        settings = payload.get("settings") or {}
        if settings:
            connection.execute(
                """UPDATE settings SET default_velocity_points_per_sprint = ?,
                                       sprint_length_days = ?, v1_tolerance_pct = ?,
                                       department_name = ?, review_big_points = ?,
                                       review_credit = ?
                   WHERE id = 1""",
                (
                    settings.get("default_velocity_points_per_sprint", 20),
                    settings.get("sprint_length_days", 14),
                    settings.get("v1_tolerance_pct", 5.0),
                    settings.get("department_name", ""),
                    settings.get("review_big_points", 15),
                    settings.get("review_credit", 1.0),
                ),
            )
            # A file from before the template carries none, and leaves this
            # deployment's own alone rather than blanking it.
            if settings.get("project_template") is not None:
                connection.execute(
                    "UPDATE settings SET project_template = ? WHERE id = 1",
                    (settings["project_template"],))

        for project in payload.get("projects", []):
            connection.execute(
                """INSERT INTO project (id, name, description, goal, start_date,
                                        velocity_override, stage, track, tier,
                                        kind, owner, notes, end_kind, end_note,
                                        end_cause, end_on, live_on, retired_on,
                                        created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    project["id"], project["name"], project.get("description", ""),
                    project.get("goal", ""),
                    project["start_date"], project.get("velocity_override"),
                    # A version-2 file has neither: everything in it was a
                    # committed project, so 'active' with no track is right.
                    project.get("stage") or "active",
                    project.get("track", ""),
                    # Anything before 7 predates tiers: untiered is the honest
                    # read, since nothing in the file ranked it.
                    project.get("tier") or 0,
                    # Anything before 12 predates kinds, and the same argument
                    # applies: a file that could not say what sort of work this
                    # was arrives unclassified rather than guessed at.
                    project.get("kind") or "",
                    # Anything before 13 named nobody.
                    project.get("owner") or "",
                    # Anything from before notes existed had none.
                    project.get("notes") or "",
                    # Anything before 16 recorded no words on how it ended.
                    project.get("end_kind") or "",
                    project.get("end_note") or "",
                    project.get("end_cause") or "",
                    project.get("end_on") or "",
                    # Anything before 18 had nothing live.
                    project.get("live_on") or "",
                    project.get("retired_on") or "",
                    # A version-9 file carries `draft_complete`. It is read and
                    # discarded rather than translated: the milestone list is
                    # what answers that question now, and inventing a checkpoint
                    # to carry a flag across would be making up a target the
                    # file never named.
                    project.get("created_at") or now_iso(),
                    project.get("updated_at") or now_iso(),
                ),
            )

        # Once every project is in: one may enhance a project later in the file.
        held = {project["id"] for project in payload.get("projects", [])}
        connection.executemany(
            "UPDATE project SET enhances = ? WHERE id = ?",
            [(project["enhances"], project["id"]) for project in payload.get("projects", [])
             if project.get("enhances") in held and project["enhances"] != project["id"]])

        for phase in payload.get("phases", []):
            connection.execute(
                """INSERT INTO phase (id, project_id, name, description, start_date,
                                      duration_weeks, effort_points, status, sort_order,
                                      challenge, baseline_start, baseline_end,
                                      delivered_on)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    phase["id"], phase["project_id"], phase["name"],
                    phase.get("description", ""), phase["start_date"],
                    phase.get("duration_weeks", 1), phase.get("effort_points", 0),
                    phase.get("status", "planned"), phase.get("sort_order", 0),
                    # Anything before 13 raised nothing.
                    phase.get("challenge") or "",
                    # Anything before 15 promised nothing on record.
                    phase.get("baseline_start") or "",
                    phase.get("baseline_end") or "",
                    phase.get("delivered_on") or "",
                ),
            )

        for deliverable in payload.get("deliverables", []):
            # A version-3 file still carries duration_weeks and effort_points.
            # Nothing reads them any more, so they are dropped on the way in.
            # A file older than version 5 has no tick, which reads as not done.
            connection.execute(
                """INSERT INTO deliverable (id, phase_id, name, description,
                                            done, sort_order)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    deliverable["id"], deliverable["phase_id"], deliverable["name"],
                    deliverable.get("description", ""),
                    as_flag(deliverable.get("done", 0)),
                    deliverable.get("sort_order", 0),
                ),
            )

        # Absent from anything before version 10, where `.get` returning an empty
        # list is the whole compatibility story -- a file written before
        # checkpoints existed simply has none.
        for milestone in payload.get("milestones", []):
            connection.execute(
                """INSERT INTO milestone (id, project_id, name, description,
                                          target_date, achieved, sort_order,
                                          baseline_target, achieved_on)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    milestone["id"], milestone["project_id"], milestone["name"],
                    milestone.get("description", ""),
                    milestone.get("target_date", ""),
                    as_flag(milestone.get("achieved", 0)),
                    milestone.get("sort_order", 0),
                    milestone.get("baseline_target") or "",
                    milestone.get("achieved_on") or "",
                ),
            )

        # Absent before version 11, and `.get` covers it the same way. Keyed by
        # period rather than by id, so a row whose period the file repeats is
        # ignored rather than failing the whole import on the UNIQUE constraint.
        for quarter_goal in payload.get("quarter_goals", []):
            connection.execute(
                """INSERT OR IGNORE INTO quarter_goal (period, goal, target, achieved)
                   VALUES (?, ?, ?, ?)""",
                (
                    quarter_goal["period"], quarter_goal.get("goal", ""),
                    quarter_goal.get("target", ""),
                    as_flag(quarter_goal.get("achieved", 0)),
                ),
            )

        # Absent before version 18.
        for entry in payload.get("live_notes", []):
            link = entry.get("link") or ""
            connection.execute(
                "INSERT INTO live_note (id, project_id, noted_on, text, link) VALUES (?, ?, ?, ?, ?)",
                (entry["id"], entry["project_id"], entry.get("noted_on", ""),
                 entry.get("text", ""), link if web_link(link) else ""))

        # Absent before version 17. A link or a picture is served to a browser, so
        # each is checked here as it is on the way in through the page.
        for entry in payload.get("wins", []):
            link = entry.get("link") or ""
            connection.execute(
                """INSERT INTO win (id, project_id, summary, said_by, won_on, link)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    entry["id"], entry.get("project_id"), entry.get("summary", ""),
                    entry.get("said_by", ""), entry.get("won_on", ""),
                    link if web_link(link) else "",
                ),
            )
        for image in payload.get("win_images", []):
            data = base64.b64decode(image.get("data") or "")
            kind = image_type(data)
            if kind:
                connection.execute(
                    """INSERT INTO win_image (id, win_id, name, type, data)
                       VALUES (?, ?, ?, ?, ?)""",
                    (image["id"], image["win_id"], image.get("name", ""), kind, data))

        for dependency in project_dependencies_from(payload):
            connection.execute(
                """INSERT OR IGNORE INTO project_dependency
                       (id, predecessor_project_id, successor_project_id)
                   VALUES (?, ?, ?)""",
                (
                    dependency["id"], dependency["predecessor_project_id"],
                    dependency["successor_project_id"],
                ),
            )
        # A pre-16 file was made when every checkpoint reached read `done`.
        # Converted here, as `migrate_ready_stage` converts a live file, so the
        # restore reads as the file did when it was made. Never for a current
        # file: there, `ready` is a state somebody is about to finish.
        if export_version(payload) < 16:
            connection.execute(STORE_READY_AS_DONE)
        connection.execute("PRAGMA foreign_keys = ON")
