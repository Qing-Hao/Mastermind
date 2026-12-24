// Mastermind frontend. Vanilla JS, no build step.
// camelCase here because that is the JS ecosystem standard; the Python side
// uses snake_case. API payload keys stay snake_case end to end.

// The week is the unit the eye reads, so the column is the unit of layout. Its
// width is fitted to the space the chart actually has at render time rather
// than fixed, so a full window fills the page instead of scrolling off it. The
// per-day figure is derived from it and travels on the view object.
const MIN_WEEK_PX = 22;   // narrower than this and the week labels stop reading
const MAX_WEEK_PX = 64;   // wider than this a short window just looks stretched
const FALLBACK_WEEK_PX = 42;  // only used before the chart has been laid out
const MS_PER_DAY = 86400000;

// Six months of week columns is about as much as a page-wide chart can hold
// before the columns get too narrow to read.
// The cap applies to a custom range too, which is clamped rather than refused.
//
// Presets are sized in whole weeks, not months, so every page of a given preset
// is the same width. That is what makes the back and forward arrows exact
// inverses -- month-derived widths vary between 13 and 14 weeks, and stepping
// back by the current width would then drift.
const MAX_WINDOW_WEEKS = 26;

// Past that many columns the project timeline stops naming weeks and reads by
// month instead -- the *same* week grid, squeezed, with a ruler that prints
// months and a gridline per month. Nothing else changes scale: a bar is still
// placed by the day, so its ends are exact even where the ruler no longer says
// so, which is what the pinned dates are for. Two years is the cap; a column
// narrower than MIN_LONG_WEEK_PX is a hairline nobody can hover.
//
// Project timeline only. The portfolio keeps the 26: its ruler is week cells
// you click to open a fortnight, and a 6px cell is not a target.
const MAX_PROJECT_WEEKS = 104;
const MIN_LONG_WEEK_PX = 6;
// The relative timeline has no months, so its long ruler counts in blocks.
const LONG_BLOCK_WEEKS = 4;
const WINDOW_PRESETS = [
  { label: "1 month", weeks: 4 },
  { label: "2 months", weeks: 9 },
  { label: "3 months", weeks: 13 },
  { label: "6 months", weeks: MAX_WINDOW_WEEKS },
];

// Where a project stands, derived server-side by `validation.project_stage`.
// One mark per row, so the badges form a single column you scan.
//
// A coloured glyph rather than a CSS badge: an <option> holds no markup and
// cannot be styled portably, so a character in the label is the only badge a
// native <select> can carry. These are emoji so they render in colour from the
// system font instead of the text colour.
//
// The ramp is not decoration. The cool marks are plan-building, where nothing is
// real yet; colour warms only once the calendar takes over. Red appears exactly
// once in the whole vocabulary and only ever means the dates have passed you by,
// which is what keeps it worth noticing. An unknown value falls through to no
// badge at all.
const STAGE_BADGE = {
  idea: "💡",     // nobody has committed to it
  planning: "⚪",  // no phases, nothing named, or no checkpoint to aim at
  planned: "🟡",  // named and aimed at a checkpoint, waiting only for dates
  dated: "🔵",    // on the calendar, not started
  active: "🟢",   // today falls inside the runway: the span, stretched to the
                  // last checkpoint still being aimed at
  overdue: "🔴",  // the runway has run out with phases still open, or a
                  // checkpoint is past its target date and unticked
  ready: "🏁",    // every checkpoint reached, waiting for somebody to finish
                  // it (amendment 18) -- it read `done` until then
  done: "✅",     // finished or closed by a person, with their words
};

// What a rung is called on screen, where the one-word name is not enough.
// `ready` is the only rung whose stored-word spelling would mislead, and a done
// project says how it ended once it was ended with words (amendment 18). A plain
// "done" is one that ended before words were asked for.
const STAGE_WORD = { ready: "ready to finish" };
const END_WORD = { finished: "done · finished", closed: "done · closed, not finished" };

function stageWord(project) {
  const stage = project.derived_stage;
  if (stage === "done" && END_WORD[project.end_kind]) return END_WORD[project.end_kind];
  return STAGE_WORD[stage] || stage;
}

// Still used on its own by the dependency and Future directions pickers, which
// list projects rather than states: there the only distinction worth drawing is
// committed work against a direction nobody has taken up yet.
const IDEA_BADGE = STAGE_BADGE.idea;

// Priority, 1 highest. 0 is untiered -- not a fourth tier but the absence of a
// decision, which is why it sorts last and is named rather than numbered
// everywhere it shows. Ranking is what lets the map be thinned down to the work
// that matters; nothing else in the tool reads it.
const TIER_ORDER = [1, 2, 3, 0];
const TIER_LABEL = { 1: "T1", 2: "T2", 3: "T3", 0: "untiered" };
// What a node's label carries. Same as TIER_LABEL except for untiered, which is
// abbreviated: spelt out it is the longest marker on the map and it lands on
// every node at once before anything has been ranked, which measured one more
// overlapping label pair than the map already had. The word survives where
// there is room for it -- the filter chip and the tooltip -- and those are what
// make "T?" read as "no tier yet" rather than as a fourth tier.
const TIER_MARK = { ...TIER_LABEL, 0: "T?" };

// What sort of work a project is. Tier's twin in every structural way: stored,
// filtered on, drawn as a mark, and read by no rule anywhere. '' is
// unclassified and sorts last for the reason tier 0 does -- the absence of a
// decision comes after every decision.
//
// Three vocabularies rather than one, because the three places have three
// different amounts of room. The stored word is what `db.KINDS` holds and what
// the export carries; `KIND_LABEL` is the chip and the readout, where there is
// room for a sentence's worth; `KIND_TAG` is the node, the roadmap chip and the
// swimlane gutter, where 27px is the budget. The same split `TIER_LABEL` and
// `TIER_MARK` already make, for the same reason.
// In the order work tends to arrive: find out whether it can be done, build it,
// then everything that happens to a thing already built.
const KIND_ORDER = ["research", "new", "enhancement", "feature", "fix",
                    "migration", ""];
const KIND_LABEL = {
  research: "research",
  new: "new build",
  enhancement: "enhancement",
  feature: "feature asked for",
  fix: "fix / refactor",
  migration: "migration",
  "": "unclassified",
};
// The short forms are the requester's own, not abbreviations invented here.
const KIND_TAG = {
  research: "res", new: "new", enhancement: "enh", feature: "feat",
  fix: "fix", migration: "mgr", "": "",
};
// What each word means, for the key under the canvas. Wording is the form's,
// cut to what fits beside a tag.
const KIND_LEGEND = [
  ["research", "finding out whether it can be done at all"],
  ["new", "built from nothing"],
  ["enhancement", "a change to something already live"],
  ["feature", "asked for from outside the team"],
  ["fix", "refactor, debt, debugging"],
  ["migration", "the same capability, somewhere else"],
  ["", "nobody has said yet"],
];

// **Kinds are open since amendment 14**: the six above are the baseline every
// picker offers, and any other word the team types is a kind the way a new
// track is. These three read a kind nobody wrote a label for -- the word itself
// is the label, and its first four letters are the tag, which `kindTagWidth`
// measures from the glyphs so an unfamiliar word cannot arrive too narrow.
const kindLabel = (kind) => KIND_LABEL[kind || ""] ?? kind;
const kindTag = (kind) => KIND_TAG[kind || ""]
  ?? String(kind).replace(/\s+/g, "").slice(0, 4);
// Every kind worth a chip, a readout cell or a key row: the baseline in its
// order, then whatever else the projects carry, alphabetically, then
// unclassified last -- the absence of a decision sorts after every decision.
function kindsInUse(projects) {
  const baseline = KIND_ORDER.filter(Boolean);
  const added = [...new Set(projects.map((project) => project.kind || ""))]
    .filter((kind) => kind && !baseline.includes(kind))
    .sort((a, b) => a.localeCompare(b));
  return [...baseline, ...added, ""];
}

// The rungs the map's Status chips switch, in the ladder's order.
//
// **Five of the seven, and the two that are missing are the decision here.**
// `planned` and `overdue` have no chip and are always drawn, because neither is
// ever the answer to "should I be looking at this?" being no. Overdue is the
// rung you most want to walk into without having asked for it -- a map that can
// hide late work is a map that will eventually hide it on the day it mattered --
// and `planned` is committed, shaped work waiting only for dates, which is the
// one thing the default view would look wrong without. Both are cheap to leave
// on: they are the two smallest rungs on the real file, 0 projects each today.
//
// The cost, stated rather than discovered: two rungs you cannot switch off, so
// the Status row is not the whole ladder. `renderMapLegend` still lists all
// seven, which is what keeps the picture explainable.
const MAP_STAGE_CHIPS = ["idea", "planning", "dated", "active", "done"];

// What each chip's tooltip calls its rung, since the chip itself has room for
// the ladder's one-word name and nothing else. The words are the data model's,
// cut to what reads after "Show" -- the legend under the canvas is where the
// fuller definition lives, and these must not drift from it.
const STAGE_SUBJECT = {
  idea: "future directions",
  planning: "projects still being shaped",
  dated: "projects on the calendar but not started",
  active: "projects running now",
  done: "finished projects",
};

// What the Status filter starts on, and the one filter in this app that does not
// start with everything showing.
//
// The rule everywhere else is that a filter hiding work by default loses it, and
// the tier chips obey it. This is the deliberate exception, and it rests on what
// the map is *for*: it answers "where is the team pointed **now**", and only one
// rung is an answer to that. On the real file the difference is 29 projects on
// the canvas against 6 -- and the outermost ring, where labels are widest and the
// arc between slots is thinnest, is where all 17 ideas were sitting.
//
// Nothing is lost by it. Every chip counts its rung while it is off, so the map
// says how much it is not showing; ideas are listed in full in **Future
// directions** directly under the canvas; and `planned` and `overdue` are not
// switchable at all, so no committed work can go missing without being asked to.
const MAP_STAGE_DEFAULT = ["active"];

// What the roadmap mode's Status filter starts on: every committed rung.
//
// Deliberately not `MAP_STAGE_DEFAULT`. On the real file that default draws six
// projects of thirty-one, none of them dated in a future quarter -- so a
// roadmap opening on it shows this quarter and then three empty columns, which
// is a picture of the filter rather than of the plan. `dated` is what lands in
// the quarters ahead and `planning` is the entire undated column, so both have
// to be on for the view to say anything.
//
// `idea` and `done` stay off, for the reasons they are off on the graph. An
// idea has no dates and so has no quarter: switching it on adds to the undated
// column and nothing else, which is exactly the deliberate move -- the future
// looks thin, you turn ideas on, you pull one out and date it.
const ROADMAP_STAGE_DEFAULT = ["planning", "dated", "active"];

let state = {
  view: "project",
  // The timeline's "Clean for screenshot" switch. Never saved: off on every load.
  shotMode: false,
  projects: [],
  // What the sidebar's project list is narrowed to. A way of looking, like
  // `mapTiers` and `timelineMode`: nothing is stored, the open project stays open
  // even while filtered out of the list, and a reload clears it.
  projectFilter: "",
  // Who Keycloak says you are, when the gate is armed. Read once at boot and
  // used as a label; nothing about a person is stored anywhere else, here or on
  // the server. Empty means the gate is off.
  signedInAs: "",
  // Who else is here. `me` is this page's connection id -- two tabs of one
  // browser are two ids, so it is the connection that is excluded from the
  // badges, not the person. `said` is the last place announced, so a focus
  // shuffle that changes nothing sends nothing.
  //
  // `heard` is when the roll arrived, which is what the idle countdown is
  // measured from: the server sends how long a holder has been quiet, this page
  // adds the time since. Nothing compares two clocks. `pinged` throttles the
  // keystroke ping, and `tick` is the one-second timer that reveals a Take
  // button, running only while somebody else is holding something.
  presence: { me: null, name: "", users: [], said: null, heard: 0, pinged: 0, tick: null },
  // Who last touched each field on screen, keyed `entity:id` -- the newest
  // version row per field and nothing behind it. Re-read on every render for
  // `late`'s reason: a write by somebody else changes it and no revision here
  // would know. See `loadBlame`.
  blame: {},
  // Somebody else's tracker, read live and held only until the next read. It is
  // a way of looking, like `projectFilter`: `state` never persists, and there is
  // no cache here to invalidate -- `refreshView` asks the hosts again on every
  // visit to the tab. `enabled` comes from `/api/issues/config` at boot and is
  // what unhides the tab; with the feature off nothing below ever runs.
  // The year review (PROMPT.md amendment 16): which year and whose, and the last
  // answer. Held only to draw; every visit asks again, because the figures are
  // derived from files edited outside the app.
  review: { subject: "team", year: new Date().getFullYear(), data: null, ai: null, asked: 0 },
  issues: {
    enabled: false, repos: [], rows: [], counts: [], errors: [],
    state: "open", filter: "", loading: false, changes: [],
    // The repository rows being edited in the ⚙ panel, which are deliberately
    // not `repos`: a half-typed connection must not become what the page reads
    // from until it is saved.
    draft: null,
    // Which entry has its fields open, by index in `draft`. One at a time: six
    // boxes per repository, all open at once, was unreadable.
    editing: null,
    // What the last connection test said, keyed by draft index. Cleared on a
    // re-edit, never stored -- a test is a question asked of the host now.
    tested: {},
    // How many there are per state, from `/api/issues/totals`, and whether a
    // host refused to say. Not how many were fetched -- see `page`.
    totals: null,
    // Drawing, not fetching. `size` is how much of what arrived is shown at
    // once; `limit` is how much is asked of each host, which is the request that
    // actually costs something.
    page: 0, size: 25, limit: 50,
    // The Sprint tab's panel keeps its own way of looking, deliberately: typing
    // in the rail must not move the tab's list, or switching tabs would lose the
    // search you were reading. Same genus as the fields above it, different
    // surface -- `off` holds the repository refs whose chip is switched off, and
    // the panel asks only for `open`, which is the one thing it will not offer.
    panel: { rows: [], counts: [], errors: [], filter: "", page: 0, size: 5, off: [] },
  },
  currentProjectId: null,
  plan: null,
  // The Goal's boxes as last drawn, so a box's change can rewrite the whole
  // goal from all of them. See `renderGoalParts`.
  goalBoxes: [],
  // A refused Goal save's typed boxes, put back by the next draw. See
  // `keepGoalDraft`.
  goalDraft: null,
  // `releases.json`, newest first. See `loadReleases`.
  releases: [],
  portfolio: null,
  graph: null,
  settings: null,
  expandedPhases: new Set(),
  // Which phase's deliverable adder should hold the cursor after the next
  // render. Adding a deliverable reloads the whole plan -- that is what retags
  // the picker badge -- so the box you were typing in is rebuilt underneath you.
  // A phase id here puts the cursor back, which is what makes a list typeable
  // straight through. Consumed by `renderPhases` and cleared as it is read.
  focusAdder: null,
  // The same idea for the milestone adder, which needs no id: there is one list
  // per project rather than one per phase.
  focusMilestoneAdder: false,
  // Which timeline the project view draws. null means "decide from the data":
  // a project with nothing scheduled opens on weeks, anything else on dates.
  // Clicking the switch pins it until you change project.
  timelineMode: null,
  // One viewport per chart. They were shared, on the grounds that switching
  // tabs should keep your place -- but the two charts answer different
  // questions and so want different framings: the portfolio opens on *now*,
  // with a run-up behind it, and the project page opens on *this project's
  // dates*. One viewport cannot be both, and holding it in step meant opening
  // a project always re-framed the portfolio you had just been reading.
  //
  // In each: `start` is an ISO date, or null meaning "the default framing for
  // this chart" (`defaultOrigin`). `weeks` is null while a custom range is set,
  // in which case `customEnd` holds it. The portfolio's `period` ("2026-Q3",
  // "2026-H2") overrides all three while set; see `periodWindow`.
  windows: {
    project: { start: null, weeks: MAX_WINDOW_WEEKS, customEnd: null },
    portfolio: { start: null, weeks: MAX_WINDOW_WEEKS, customEnd: null, period: null },
  },
  // The project the project window was last fitted to. Fitting happens when you
  // *change* project, never on a reload -- every edit calls `loadPlan`, and
  // refitting there would yank the viewport back while you were paging it.
  windowFittedTo: null,
  // Which swimlanes are drawing every phase. **Empty means every lane is
  // collapsed**, which is the default and the point: a lane is one row per phase
  // plus one per dated checkpoint, so the real file drew 45 rows and the tab that
  // exists to show the whole department could not show it at once. Collapsed, a
  // project is one bar over its own span with one strip of checkpoints under it.
  //
  // A set of what is *open* rather than of what is closed, so a project created
  // while the tab is open lands collapsed like every other one. Same lifetime as
  // `mapTiers` and `timelineMode` -- a way of looking, kept across re-renders and
  // tab switches, gone on a reload.
  laneOpen: new Set(),
  // The last tray placement, kept so it can be reversed exactly: the project's
  // previous start date and the phases that drop dated. In memory only -- a
  // reload loses it, and the offer says so rather than pretending otherwise.
  lastPlacement: null,
  // Which tiers the map draws. Everything to start with -- a filter that hides
  // work by default would lose it. Survives re-renders and tab switches but not
  // a reload, same as the timeline mode: it is a way of looking, not a setting.
  mapTiers: new Set(TIER_ORDER),
  // Which kinds the map **hides**, kept across re-renders and tab switches, gone
  // on a reload. A way of looking, not a setting. Held as the hidden ones rather
  // than the shown ones (as `mapTiers` is) since kinds went open in amendment
  // 14: a kind somebody types after the page loaded must start out drawn, and a
  // set of shown kinds would have hidden it by never having heard of it.
  mapKindsHidden: new Set(),
  // Which rungs of the ladder the map draws, holding the ones **shown** exactly
  // as `mapTiers` does -- but starting on one rung rather than on all of them.
  // The argument for the exception is on `MAP_STAGE_DEFAULT`, and the reason
  // only five of the seven rungs can ever be in here is on `MAP_STAGE_CHIPS`.
  //
  // It replaced a pair of booleans, `mapIdeas` and `mapDone`, which was the
  // right shape while the filter was two ends of the ladder being switched off
  // and the wrong one the moment the middle of it became switchable too: five
  // flags to write, five to read, and a `mapDrawn` that named every rung twice.
  // A set says the same thing once and makes a sixth rung a one-line change.
  //
  // Same lifetime as the tiers and the tracks: a way of looking, kept across
  // re-renders and tab switches, gone on a reload.
  mapStages: new Set(MAP_STAGE_DEFAULT),
  // The roadmap mode's own status set, and its own default. See `shownStages`
  // for why these cannot be one set: `active` alone draws a roadmap with
  // nothing in the future, which is the one thing the view exists to show.
  roadmapStages: new Set(ROADMAP_STAGE_DEFAULT),
  // Which drawing the Map tab is showing: "graph" or "roadmap". A way of
  // looking like the sets above, not a setting -- nothing is stored, and a
  // reload opens on the graph.
  mapMode: "graph",
  // Which quarter's goal has its form open, as a period. One at a time, and
  // never persisted: an open form is a moment, not a state of the plan.
  roadmapEditing: null,
  // What is being typed into that form, so somebody else's write re-rendering
  // the grid does not throw away half a sentence. See `quarterGoalForm`.
  roadmapDraft: null,
  // Which root tracks the map draws, and **empty means every one of them**.
  // That is the same stance `laneOpen` takes, for the same reason: a set of
  // what has been *picked* rather than of what has been hidden. It is what
  // makes the first click on a legend swatch mean "draw only this track" --
  // pre-filling the set with all eight would make it mean "hide this one",
  // which is a different control -- and it is what lets a track invented
  // tomorrow arrive drawn rather than arrive already filtered out.
  //
  // Holds the root of the path (`trackRoot`), since the legend lists roots.
  // Same lifetime as the three above: a way of looking, gone on a reload.
  mapTracks: new Set(),
  // The fortnight the drawer is open on: the Monday it starts, and the slice
  // the server computed for it. Same lifetime as the two above -- a way of
  // looking, kept across re-renders and tab switches, gone on reload. `start`
  // null means the drawer is closed.
  // `planFrom` is the day you picked off the ruler, which is a Monday when you
  // clicked the week itself and any weekday or weekend day when you picked one
  // off the hovered strip. It never moves `start` -- a chart window and a file
  // heading are different things, which is why `fortnight_window` snaps and
  // `sprint_window` does not.
  fortnight: { start: null, planFrom: null, slice: null },
  // Fortnights a sprint file has been started for, by window start, holding what
  // `POST /api/sprints` said it made. In memory only, like the two above, and it
  // exists to stop the drawer offering to start a *second* sprint for the same
  // fortnight -- pressing again would be sprint N+1 with the same heading. After
  // a reload the offer comes back; the file on disk is the real record.
  plannedSprints: new Map(),
  // The sprint file the Sprint tab has open, and the state of the edit in
  // flight. Declared here with the rest of the state; everything that reads or
  // writes it lives in editor.js. `mtime` is what a save quotes back to prove
  // the file has not changed underneath it, so it is never updated except from
  // a read or a successful write.
  sprint: {
    files: [], number: null, name: "", blocks: [], mtime: null,
    // What the server last said is on disk, as `{raw, gap, table}`. A save quotes
    // its blocks as the run it expects to replace, so it is never the live
    // `blocks` above: an inline surface respells the block it is typed in, and a
    // write naming what this page holds would be refused by the file it came
    // from. `table` is the same promise one construct down, for a cell write.
    disk: null,
    // clean | dirty | saving | saved | failed
    //
    // `refusals` counts 409s in a row, and only a landed write clears it. A
    // refusal usually makes the next attempt land -- the file has been adopted,
    // so what it was refused for is what this page now quotes -- but a run of
    // blocks two places in the file say word for word is refused however often
    // it is asked, and a timer retrying that would ask forever.
    status: "clean", error: "", refusals: 0,
    // Which block is being typed in, which line of it when that block is a list
    // -- null for every other type, which is edited whole -- and the text in that
    // box if a commit failed and it is being kept rather than thrown away.
    editing: null, editingLine: null, draft: null,
    // doc | raw -- the block document, or the whole file in one textarea. A way
    // of looking, so it is not pinned per file and a reload returns to doc.
    view: "doc",
    // Which block a gutter drag is carrying, by index. Null unless dragging.
    dragIndex: null,
  },
  // How many roadmap writes this page has made. Bumped by `api` on every
  // non-GET that is not a sprint file, and read by anything holding a **cached
  // read of the roadmap** -- which is the scope panel and, so far, only it.
  //
  // A counter rather than an invalidation call per edit: the panel is on a
  // different tab from every gesture that changes what it draws, so wiring each
  // one to it would mean remembering to, in about a dozen places, with nothing
  // failing loudly when somebody forgets. This cannot be forgotten -- a write is
  // an edition, and a cache carrying the edition it was read at can tell.
  roadmapRevision: 0,
  // The roadmap beside the sprint file: one fortnight of it, for the panel down
  // the right of the Sprint tab. `asked` is the **key** a fetch has already been
  // fired for -- success or failure -- so a render never re-asks the same
  // question, and a failure does not loop. See `scopeKey`: the key carries the
  // roadmap's edition as well as the fortnight, which is what lets adding a
  // deliverable on the Project tab reach this panel.
  // `key` is what the slice in hand was read at; `start` is the fortnight half of
  // it on its own, because a slice for the *same* fortnight at an older edition
  // is still worth drawing while the re-read is in flight.
  sprintScope: { asked: null, key: null, start: null, slice: null, error: "" },
  // The other readout beside the file: **another sprint file, read-only**, for
  // planning this fortnight against the last one. A read and nothing else --
  // there is no insert, no carry-over and no tick, and nothing here is stored,
  // so it never has to know who is looking.
  //
  // `key` is the file it is showing and `asked` the one a fetch has been fired
  // for, the same pair `sprintScope` keeps and for the same reason: a render must
  // not re-ask a question it already asked, and a failure must not loop.
  // `sections` is which headings are ticked, by their own text -- null until the
  // file is read, because the pills come off the file rather than from a list of
  // sprint sections kept here.
  sprintRef: {
    tab: "scope", shut: false,
    key: null, asked: null, file: null, sections: null, error: "",
    // Which editor file `key` was last defaulted for. `key` of null is now a
    // resting state rather than "not decided yet" -- the first fortnight has
    // nothing before it, and the picker can be put back to nothing by hand --
    // so the render needs a second value to tell "nobody has chosen" from
    // "chosen, and the answer is none". Starts `false`, which no file key can
    // be, so the first render defaults even with no file open.
    forFile: false,
    // The template's own blocks, as a set of trimmed `raw`. Every sprint file is
    // a copy of it, so this is what tells a sentence the template wrote from one
    // somebody typed -- see `refBoilerplate`. Read once and kept: it is the same
    // answer for every file the panel shows, and `null` until it lands, which
    // draws the file whole rather than guessing.
    boilerplate: null, boilerplateAsked: false,
    // Where a carried row would land: `{number, index}` of the last table cell
    // the caret was in. **Remembered rather than read at the moment of the
    // press**, because pressing a button in the panel takes the focus out of the
    // grid first, and the number rides along so a row cannot land in a file the
    // cursor was never in.
    into: null,
  },
  // `D-42` in a sprint row, read in both directions and cached differently on
  // purpose. `sprintLinks` is the open file's references with the deliverable
  // each one names, keyed by `roadmapRevision` like the scope panel: the tick a
  // chip draws is the deliverable's, so clearing it on the Project tab has to
  // reach the chip. `deliverableSprints` is the other way round -- which files
  // name each deliverable -- and is **not** keyed at all, because a sprint save
  // does not touch the roadmap and so cannot move its edition. It is re-read with
  // the plan instead. `byKey` is keyed `D-42` or `M-3`, since a checkpoint links too.
  sprintLinks: { asked: null, byKey: new Map(), error: "" },
  deliverableSprints: { byId: new Map() },
  // Every deliverable in the roadmap, for the cell picker. Read once per plan
  // load for the same reason: the picker offers across projects, and the open
  // project is not the whole roadmap.
  allDeliverables: [],
  // Every checkpoint in the roadmap, for the same picker. `done` is `achieved`.
  allMilestones: [],
  // What wants attention, as `/api/late` last answered it: `groups` is past its
  // date, `ready` is finished but still open. `asOf` is the date that answer was
  // computed for, which is the only thing that goes stale without a write to
  // notice: nothing lands at midnight, so a page left open overnight would hold
  // yesterday's count until somebody typed. See `watchTheClock`.
  //
  // Held rather than derived from `state.plan` because the question is about
  // every project and the plan is one -- and it is thrown away on reload like
  // every other read here. Nothing about it is stored at either end: no page
  // remembers which of these rows it has already shown you, which is what keeps
  // the bell a readout. A missed toast costs nothing because of this line.
  late: { groups: [], count: 0, ready: [], readyCount: 0, asOf: "" },
  // What the sprint files hand out, as `/api/mine` and `/api/workload` last
  // answered. `who` is the handle the directory matched for this page, empty
  // when it has never seen you -- a real state, and the panel says so rather
  // than drawing an empty list that looks like "nothing to do".
  //
  // `tab` is which half of the panel is open, and it is the one thing here that
  // is remembered at all: in this variable, for as long as the page is open, and
  // nowhere else. Held for the same reason `late` is -- thrown away on reload,
  // and no page remembers which of these rows it has already shown you.
  mine: {
    who: "", known: false, rows: [], tally: { ringing: 0, total: 0 },
    groups: [], tab: "mine", loadedWorkload: false,
    // Whether `/api/mine` has answered at all. The bell is shared with `late`
    // now, so something has to tell "nothing against your name" from "not asked
    // yet" -- see `taskRinging`.
    asked: false,
    // The task card's last write, for this page only and forgotten on reload:
    // `saved` is the row that shows "saved", `undo` the Mark Done that can be
    // taken back. Page memory, never stored -- not a record of who did what.
    saved: "",
    undo: null,
  },
  // The directory, for the `@` picker and the Everyone list. Read on demand.
  people: [],
  // What each rule number means, from `/api/rules`, for the tooltip on a `.rule`
  // chip. Read once at boot: the sentences are a constant, and they live beside
  // the rules in `validation.py` so this page carries no second copy.
  ruleSummary: {},
  // The socket that says somebody else wrote something. `opened` is what tells a
  // reconnect from the first connect: coming back means messages were missed, so
  // the view is reloaded whole; connecting for the first time does not, because
  // the page has only just read everything.
  live: {
    socket: null, opened: false, down: false, attempt: 0,
    pending: false, loading: false, watching: null,
    // The sprint file a held refresh still owes a re-read to, if any.
    sprintReload: null,
  },
};

// --- api --------------------------------------------------------------------

// The gate ended this page's session while it was open, so the page is no longer
// looking at anything it may see. Sent to the sign-in page carrying where it was,
// and latched: several reads fail together and one navigation is the answer to
// all of them.
let signingOut = false;

function goToSignIn() {
  if (signingOut) return;
  signingOut = true;
  const here = location.pathname + location.search + location.hash;
  location.href = "/auth/signin?next=" + encodeURIComponent(here);
}

// --- asking why a promise moved (amendment 15) ---------------------------------
//
// One dialog for every write the server refuses for want of a reason. Built on
// first use rather than in index.html, because it belongs to `api()` and not to
// any one view. Resolves with the reason, or null when cancelled.
const REASON_WHAT = {
  start_date: "the start date",
  duration_weeks: "the weeks (and so the end date)",
  target_date: "the target date",
  stage: "taking a committed project back to an idea",
  shift: "moving the later items",
  baseline: "resetting the baseline",
  delivered_on: "the day it was delivered",
  achieved_on: "the day it was reached",
};
let reasonDialog = null;

function askReason(fields) {
  if (!reasonDialog) {
    const dialog = element("dialog", "reason-dialog");
    const form = element("form");
    form.method = "dialog";
    const title = element("h3", "reason-title", "Why is this changing?");
    const what = element("p", "reason-what");
    const box = element("textarea", "reason-text");
    box.rows = 3;
    box.maxLength = 500;
    box.placeholder = "e.g. Vendor keys arrived late; agreed with Aisha on 3 Feb";
    const note = element("p", "reason-note",
      "Saved beside the change and shown on its hover — the plan keeps the promise it moved away from.");
    const buttons = element("div", "reason-buttons");
    const cancel = element("button", "btn-ghost", "Cancel");
    cancel.type = "button";
    const save = element("button", "btn-primary", "Save with reason");
    save.type = "submit";
    buttons.append(cancel, save);
    form.append(title, what, box, note, buttons);
    dialog.appendChild(form);
    document.body.appendChild(dialog);
    reasonDialog = { dialog, what, box, save, cancel, settle: null, pending: null };
    box.oninput = () => { save.disabled = !box.value.trim(); };
    box.onkeydown = (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && box.value.trim()) {
        event.preventDefault();
        form.requestSubmit();
      }
    };
    form.onsubmit = (event) => {
      event.preventDefault();
      if (!box.value.trim()) return;
      dialog.close();
      reasonDialog.settle(box.value.trim());
    };
    cancel.onclick = () => {
      dialog.close();
      reasonDialog.settle(null);
    };
    // Esc closes a modal dialog on its own; this makes it a cancel.
    dialog.oncancel = () => reasonDialog.settle(null);
  }
  // A second write refused while the dialog is still open -- two quick edits,
  // or one edit firing `change` twice -- waits for the same answer rather than
  // replacing the first one's, which would leave that write hanging forever.
  if (reasonDialog.pending) return reasonDialog.pending;
  const named = fields.map((field) => REASON_WHAT[field] || field);
  reasonDialog.what.textContent = named.length
    ? `This project is committed. You are changing ${named.join(" and ")}.`
    : "This project is committed.";
  reasonDialog.box.value = "";
  reasonDialog.save.disabled = true;
  reasonDialog.pending = new Promise((resolve) => {
    reasonDialog.settle = (value) => {
      if (!reasonDialog.pending) return;
      reasonDialog.pending = null;
      resolve(value);
    };
    reasonDialog.dialog.showModal();
    reasonDialog.box.focus();
  });
  return reasonDialog.pending;
}

// --- how a project ended (amendment 18) ------------------------------------
//
// One dialog for the server's fourth refusal, `needs_end_note`: a project put to
// `done` without its words. The stage picker's "done" sends the bare stage and
// lands here, the way a moved date lands in `askReason`. Resolves with the three
// end fields, or null when cancelled. Built on first use, like the reason
// dialog, and wearing its skin.
const END_NOTE_MAX = 200;
// Amendment 17's baseline, used until `/api/causes` has answered (or if it
// cannot): the picker always offers these.
const END_CAUSES = ["Scope grew", "Estimate was off", "Waiting on another team",
                    "People away", "Priority changed", "Other"];
let endDialog = null;

async function endCauses() {
  try {
    const answer = await fetch("/api/causes");
    if (answer.ok) return (await answer.json()).causes || END_CAUSES;
  } catch (_) { /* the baseline will do */ }
  return END_CAUSES;
}

async function askEnd() {
  if (!endDialog) {
    const dialog = element("dialog", "reason-dialog");
    const form = element("form");
    form.method = "dialog";
    const title = element("h3", "reason-title", "How did this project end?");
    const what = element("p", "reason-what",
      "Finished means the work was delivered. Closed means it stopped without "
      + "finishing — cancelled or descoped.");
    const kind = element("select", "reason-text");
    for (const [value, label] of [["finished", "Finished — the work was delivered"],
                                  ["closed", "Closed without finishing"]]) {
      const option = element("option", null, label);
      option.value = value;
      kind.appendChild(option);
    }
    const causeLine = element("p", "reason-note");
    const cause = element("select", "reason-text");
    causeLine.append(element("span", null, "Cause"), cause);
    const box = element("textarea", "reason-text");
    box.rows = 3;
    box.maxLength = END_NOTE_MAX;
    const counter = element("p", "reason-note");
    const buttons = element("div", "reason-buttons");
    const cancel = element("button", "btn-ghost", "Cancel");
    cancel.type = "button";
    const save = element("button", "btn-primary", "Save");
    save.type = "submit";
    buttons.append(cancel, save);
    form.append(title, what, kind, causeLine, box, counter, buttons);
    dialog.appendChild(form);
    document.body.appendChild(dialog);
    endDialog = { dialog, kind, cause, causeLine, box, counter, save, settle: null,
                  pending: null };
    const refresh = () => {
      const closed = kind.value === "closed";
      causeLine.hidden = !closed;
      box.placeholder = closed
        ? "One sentence on why it stopped"
        : "What was delivered — a summary, not a paragraph";
      const length = box.value.trim().length;
      counter.textContent = `${box.value.length}/${END_NOTE_MAX}`;
      save.disabled = !length || (closed && !cause.value);
    };
    endDialog.refresh = refresh;
    kind.onchange = refresh;
    cause.onchange = refresh;
    box.oninput = refresh;
    form.onsubmit = (event) => {
      event.preventDefault();
      if (save.disabled) return;
      dialog.close();
      const closed = kind.value === "closed";
      endDialog.settle({ end_kind: kind.value, end_note: box.value.trim(),
                         end_cause: closed ? cause.value : "" });
    };
    cancel.onclick = () => {
      dialog.close();
      endDialog.settle(null);
    };
    dialog.oncancel = () => endDialog.settle(null);
  }
  if (endDialog.pending) return endDialog.pending;
  const causes = await endCauses();
  endDialog.cause.innerHTML = "";
  for (const one of causes) {
    const option = element("option", null, one);
    option.value = one;
    endDialog.cause.appendChild(option);
  }
  // A project whose every checkpoint is reached is most likely being finished;
  // anything else reaching `done` from the picker is most likely a close.
  const project = state.plan && state.plan.project;
  endDialog.kind.value = project && project.derived_stage === "ready" ? "finished" : "closed";
  endDialog.box.value = "";
  endDialog.refresh();
  endDialog.pending = new Promise((resolve) => {
    endDialog.settle = (value) => {
      if (!endDialog.pending) return;
      endDialog.pending = null;
      resolve(value);
    };
    endDialog.dialog.showModal();
    endDialog.box.focus();
  });
  return endDialog.pending;
}

async function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  // A 401 is the gate, not a bad request: the cookie ran out under a page that
  // was left open. Showing it as a failed read would leave stale data on screen
  // looking live, so the page leaves instead. The throw still happens, so the
  // caller stops.
  if (response.status === 401) goToSignIn();
  if (!response.ok) {
    let detail = response.statusText;
    try {
      detail = (await response.json()).detail || detail;
    } catch (_) { /* body was not json */ }
    // A detail is usually a string, but it does not have to be: the sprint
    // editor's 409 carries the file's mtime beside its message. So the Error
    // keeps both -- `message` for the callers that only show it, `status` and
    // `detail` for the one that has to act on which failure this was.
    // Amendment 15: a committed date moves only with a reason. The server says
    // so with `needs_reason`; this asks once and sends the same write again
    // with the reason on it, so every control that can move a date -- the
    // table, a bar dragged on the Portfolio, the project form -- asks the same
    // way without knowing it has to. Cancelling reads as a 409: nothing was
    // written, and every caller already answers that by re-reading the truth.
    if (response.status === 422 && detail && detail.needs_reason
        && options.body && !options.reasonAsked) {
      const reason = await askReason(detail.fields || []);
      if (reason) {
        const body = { ...JSON.parse(options.body), reason };
        return api(path, { ...options, body: JSON.stringify(body), reasonAsked: true });
      }
      const refused = new Error("Not saved — a committed date moves only with a reason.");
      refused.status = 409;
      refused.detail = detail;
      throw refused;
    }
    // Amendment 18: a project ended without its words. Asked the same way --
    // once, then the same write again with the words on it.
    if (response.status === 422 && detail && detail.code === "needs_end_note"
        && options.body && !options.endAsked) {
      const words = await askEnd();
      if (words) {
        const body = { ...JSON.parse(options.body), ...words };
        return api(path, { ...options, body: JSON.stringify(body), endAsked: true });
      }
      const refused = new Error("Not saved — a project ends with a line on how it ended.");
      refused.status = 409;
      refused.detail = detail;
      throw refused;
    }
    const error = new Error(typeof detail === "string" ? detail
      : detail.error || detail.message || response.statusText);
    error.status = response.status;
    error.detail = detail;
    throw error;
  }
  // A landed write is a new edition of the roadmap, and the counter is bumped
  // here so no caller has to remember to. Sprint files are excluded on purpose:
  // they are not the roadmap, and the editor `PUT`s a whole file per autosave
  // debounce -- counting those would re-read `/api/fortnight` every time you
  // stopped typing, to draw a panel nothing had changed.
  if (method !== "GET" && !path.startsWith("/api/sprints")) {
    state.roadmapRevision += 1;
  }
  return response.status === 204 ? null : response.json();
}

// --- date fields -------------------------------------------------------------
//
// Every `<input type="date">` in the app -- the four in index.html and every one
// a render builds -- is upgraded in place into a text field that reads
// "7 Sep 2026" and opens a calendar. The browser's own date input writes the
// date in whatever order the viewer's locale says, so the same plan read
// "09/07/2026" on one laptop and "07/09/2026" on the next.
//
// **The element is the same element.** Its `value` still reads and writes ISO,
// its `change` still fires once per committed date, and its presence key, focus
// and disabled state are untouched -- which is why no render or save had to
// change. Only what is drawn in the box is different. Typed text is read day
// first (`17/12` is the 17th of December), and on leaving the field it is
// rewritten in full, so a misread is on screen rather than in the plan.

// Null outside a real browser -- the check scripts load this file behind a stub
// DOM -- and `watchDateFields` then upgrades nothing.
const NATIVE_VALUE = typeof HTMLInputElement === "undefined" ? null
  : Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
const DATE_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun",
  "jul", "aug", "sep", "oct", "nov", "dec"];
const DATE_WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

function watchDateFields() {
  if (!NATIVE_VALUE || typeof MutationObserver === "undefined" || !document.body) return;
  const upgradeAll = (root) => {
    if (root.matches && root.matches('input[type="date"]')) upgradeDateField(root);
    if (root.querySelectorAll) {
      for (const input of root.querySelectorAll('input[type="date"]')) upgradeDateField(input);
    }
  };
  upgradeAll(document.body);
  new MutationObserver((changes) => {
    for (const change of changes) {
      for (const node of change.addedNodes) {
        if (node.nodeType === 1) upgradeAll(node);
      }
    }
  }).observe(document.body, { childList: true, subtree: true });
}

function upgradeDateField(input) {
  if (input.dataset.dateField) return;
  const iso = NATIVE_VALUE.get.call(input);
  input.dataset.dateField = "1";
  input.type = "text";
  input.autocomplete = "off";
  input.spellcheck = false;
  input.classList.add("date-input");
  if (!input.placeholder) input.placeholder = "No date";
  input.setAttribute("aria-haspopup", "dialog");
  let stored = isoOrEmpty(iso);

  // The ISO value is held beside the box; the box shows it written out.
  Object.defineProperty(input, "value", {
    configurable: true,
    get: () => stored,
    set: (next) => {
      stored = isoOrEmpty(next);
      NATIVE_VALUE.set.call(input, stored ? longDate(stored) : "");
    },
  });
  input.value = stored;

  // An icon beside the text, inside one wrapper so the pair lays out as a field.
  const wrap = element("span", "date-field");
  input.replaceWith(wrap);
  wrap.appendChild(dateIcon());
  wrap.appendChild(input);

  // Capture, so this runs before the page's own `onchange`: a box the text does
  // not parse is put back and the change goes no further; a parse that lands on
  // the date already held is no change either.
  input.addEventListener("change", (event) => {
    const typed = NATIVE_VALUE.get.call(input).trim();
    const next = typed ? parseTypedDate(typed, stored || todayISO()) : "";
    if (next === null || next === stored) {
      event.stopImmediatePropagation();
      input.value = stored;
      if (next === null && typed) flashDateRefusal(input);
      return;
    }
    input.value = next;
  }, true);

  input.addEventListener("mousedown", () => {
    if (!input.disabled && !input.readOnly) openDateCalendar(input);
  });
  input.addEventListener("keydown", (event) => dateFieldKey(event, input));
  input.addEventListener("input", () => {
    const typed = parseTypedDate(NATIVE_VALUE.get.call(input).trim(), stored || todayISO());
    if (typed && calendar.input === input) moveCalendar(typed);
  });
  input.addEventListener("blur", () => {
    // Leaving for the calendar itself is not leaving.
    setTimeout(() => {
      if (calendar.input === input && !calendar.node.contains(document.activeElement)
          && document.activeElement !== input) closeDateCalendar();
    }, 0);
  });
}

function isoOrEmpty(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(String(value || "")) ? String(value) : "";
}

function dateIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", "date-icon");
  svg.setAttribute("aria-hidden", "true");
  for (const [tag, attrs] of [
    ["rect", { x: "2.5", y: "3.5", width: "11", height: "10", rx: "2" }],
    ["path", { d: "M2.5 6.5h11M5.5 2v3M10.5 2v3" }],
  ]) {
    const part = document.createElementNS(ns, tag);
    for (const [name, value] of Object.entries(attrs)) part.setAttribute(name, value);
    svg.appendChild(part);
  }
  return svg;
}

// What a person types, read as a date. Day first always; a year left out is the
// year of the date already in the box. Returns ISO, or null when it is not one.
function parseTypedDate(text, around) {
  const words = text.toLowerCase().replace(/,/g, " ").trim();
  if (!words) return "";
  const base = parseDate(around);
  const make = (year, month, day) => {
    const made = new Date(year, month, day);
    return made.getMonth() === month && made.getDate() === day ? formatDate(made) : null;
  };
  let found = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(words);
  if (found) return make(+found[1], +found[2] - 1, +found[3]);
  found = /^(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2}|\d{4}))?$/.exec(words);
  if (found) {
    const year = found[3] ? (found[3].length === 2 ? 2000 + +found[3] : +found[3]) : base.getFullYear();
    return make(year, +found[2] - 1, +found[1]);
  }
  const monthAt = (word) => DATE_MONTHS.indexOf(word.slice(0, 3));
  found = /^(\d{1,2})\s*([a-z]+)\s*(\d{4})?$/.exec(words);
  if (found && monthAt(found[2]) >= 0) {
    return make(found[3] ? +found[3] : base.getFullYear(), monthAt(found[2]), +found[1]);
  }
  found = /^([a-z]+)\s*(\d{1,2})\s*(\d{4})?$/.exec(words);
  if (found && monthAt(found[1]) >= 0) {
    return make(found[3] ? +found[3] : base.getFullYear(), monthAt(found[1]), +found[2]);
  }
  if (words === "today") return todayISO();
  if (words === "tomorrow") return shiftDate(todayISO(), 1);
  const weekday = DATE_WEEKDAYS.indexOf(words.slice(0, 3));
  if (weekday >= 0 && /^[a-z]+$/.test(words)) {
    // The next one after today, never today itself.
    const now = new Date();
    const ahead = ((weekday - now.getDay() + 7) % 7) || 7;
    return shiftDate(todayISO(), ahead);
  }
  return null;
}

function flashDateRefusal(input) {
  input.classList.add("date-refused");
  input.title = "Not a date this field can read. Try 17 Dec, 17/12 or 2026-12-17.";
  setTimeout(() => input.classList.remove("date-refused"), 1600);
}

// --- the calendar: one, shared, attached to whichever field asked ---

const calendar = { node: null, input: null, month: null, cursor: "" };

function openDateCalendar(input) {
  if (!calendar.node) {
    calendar.node = element("div", "date-calendar");
    calendar.node.setAttribute("role", "dialog");
    calendar.node.setAttribute("aria-label", "Choose a date");
    calendar.node.hidden = true;
    // Keep the field's focus when the calendar is clicked.
    calendar.node.addEventListener("mousedown", (event) => event.preventDefault());
    document.body.appendChild(calendar.node);
    document.addEventListener("mousedown", (event) => {
      if (calendar.input && !calendar.node.contains(event.target)
          && !calendar.input.parentElement.contains(event.target)) closeDateCalendar();
    });
    window.addEventListener("resize", closeDateCalendar);
    document.addEventListener("scroll", () => calendar.input && placeDateCalendar(), true);
  }
  calendar.input = input;
  calendar.cursor = input.value || todayISO();
  calendar.month = calendar.cursor.slice(0, 7);
  calendar.node.hidden = false;
  input.setAttribute("aria-expanded", "true");
  drawDateCalendar();
  placeDateCalendar();
}

function closeDateCalendar() {
  if (!calendar.node || !calendar.input) return;
  calendar.input.setAttribute("aria-expanded", "false");
  calendar.node.hidden = true;
  calendar.input = null;
}

function placeDateCalendar() {
  const box = calendar.input.getBoundingClientRect();
  const high = calendar.node.offsetHeight;
  const below = box.bottom + 6 + high <= window.innerHeight;
  calendar.node.style.top = `${below ? box.bottom + 6 : Math.max(8, box.top - 6 - high)}px`;
  calendar.node.style.left = `${Math.min(box.left, window.innerWidth - calendar.node.offsetWidth - 8)}px`;
}

function moveCalendar(iso) {
  calendar.cursor = iso;
  calendar.month = iso.slice(0, 7);
  drawDateCalendar();
}

function commitCalendar(iso) {
  const input = calendar.input;
  if (!input) return;
  closeDateCalendar();
  if (iso === input.value) {
    input.value = iso;
    return;
  }
  NATIVE_VALUE.set.call(input, iso ? longDate(iso) : "");
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.focus();
}

// The fortnight the calendar shades: the sprint file whose window holds today,
// if the Sprint tab has listed them. Nothing is fetched for it.
function sprintWindowToday() {
  const files = (state.sprint && state.sprint.files) || [];
  const today = todayISO();
  return files.find((file) => file.window && file.window.start <= today
    && today <= file.window.end)?.window || null;
}

function drawDateCalendar() {
  const node = calendar.node;
  node.innerHTML = "";
  const [year, month] = calendar.month.split("-").map(Number);
  const first = new Date(year, month - 1, 1);

  const head = element("div", "cal-head");
  head.appendChild(element("span", "cal-title",
    `${first.toLocaleDateString("en-GB", { month: "long" })} ${year}`));
  const nav = element("span", "cal-nav");
  for (const [label, step, hint] of [["‹", -1, "Previous month"], ["›", 1, "Next month"]]) {
    const go = element("button", "cal-step", label);
    go.type = "button";
    go.title = hint;
    go.onclick = () => moveCalendar(shiftMonth(calendar.cursor, step));
    nav.appendChild(go);
  }
  head.appendChild(nav);
  node.appendChild(head);

  const grid = element("div", "cal-grid");
  for (const name of ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]) {
    grid.appendChild(element("span", "cal-dow", name));
  }
  // Monday first, as the week columns on every chart are.
  const lead = (first.getDay() + 6) % 7;
  const start = new Date(year, month - 1, 1 - lead);
  const sprint = sprintWindowToday();
  const today = todayISO();
  const picked = calendar.input ? calendar.input.value : "";
  for (let at = 0; at < 42; at += 1) {
    const day = new Date(start.getFullYear(), start.getMonth(), start.getDate() + at);
    const iso = formatDate(day);
    const cell = element("button", "cal-day", String(day.getDate()));
    cell.type = "button";
    cell.tabIndex = -1;
    cell.title = longDate(iso);
    cell.classList.toggle("is-out", day.getMonth() !== month - 1);
    cell.classList.toggle("is-weekend", day.getDay() === 0 || day.getDay() === 6);
    cell.classList.toggle("is-today", iso === today);
    cell.classList.toggle("is-picked", iso === picked);
    cell.classList.toggle("is-cursor", iso === calendar.cursor);
    if (sprint && sprint.start <= iso && iso <= sprint.end) {
      cell.classList.add("in-sprint");
      if (iso === sprint.start || day.getDay() === 1) cell.classList.add("sprint-from");
      if (iso === sprint.end || day.getDay() === 0) cell.classList.add("sprint-to");
    }
    cell.onclick = () => commitCalendar(iso);
    grid.appendChild(cell);
    if (at === 34 && start.getMonth() !== month - 1 && day.getMonth() !== month - 1) break;
  }
  node.appendChild(grid);

  const foot = element("div", "cal-foot");
  const now = element("button", "cal-link", "Today");
  now.type = "button";
  now.onclick = () => commitCalendar(today);
  const clear = element("button", "cal-link is-quiet", "Clear");
  clear.type = "button";
  clear.title = "Dates are optional. This leaves the field empty.";
  clear.onclick = () => commitCalendar("");
  foot.append(now, clear, element("span", "spacer"));
  if (sprint) foot.appendChild(element("span", "cal-key", "current sprint"));
  node.appendChild(foot);
}

function shiftMonth(iso, step) {
  const day = parseDate(iso);
  const target = new Date(day.getFullYear(), day.getMonth() + step, 1);
  const last = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
  target.setDate(Math.min(day.getDate(), last));
  return formatDate(target);
}

// Arrows move a day or a week, PgUp/PgDn a month, Enter takes the highlighted
// day, Esc closes and keeps what was there. Typing still types: the calendar
// follows the text when it parses.
function dateFieldKey(event, input) {
  const open = calendar.input === input;
  if (!open && (event.key === "ArrowDown" || (event.altKey && event.key === "ArrowDown"))) {
    event.preventDefault();
    openDateCalendar(input);
    return;
  }
  if (!open) return;
  const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
  if (event.key in moves) {
    event.preventDefault();
    moveCalendar(shiftDate(calendar.cursor, moves[event.key]));
  } else if (event.key === "PageUp" || event.key === "PageDown") {
    event.preventDefault();
    moveCalendar(shiftMonth(calendar.cursor, event.key === "PageUp" ? -1 : 1));
  } else if (event.key === "Enter") {
    event.preventDefault();
    const typed = parseTypedDate(NATIVE_VALUE.get.call(input).trim(), input.value || todayISO());
    const shown = typed && typed !== input.value ? typed : calendar.cursor;
    commitCalendar(shown);
  } else if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closeDateCalendar();
    input.value = input.value;
  } else if (event.key === "Tab") {
    closeDateCalendar();
  }
}

// --- helpers ----------------------------------------------------------------

const $ = (id) => document.getElementById(id);
const parseDate = (iso) => new Date(`${iso}T00:00:00`);
const daysBetween = (a, b) => Math.round((b - a) / MS_PER_DAY);

// Built from local parts on purpose: toISOString() would shift the date across
// timezones and silently move phases by a day.
function formatDate(date) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function shiftDate(iso, days) {
  const date = parseDate(iso);
  date.setDate(date.getDate() + days);
  return formatDate(date);
}

const todayISO = () => formatDate(new Date());

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// --- tooltips ---------------------------------------------------------------
// One element for the whole app, moved and refilled each time a hint is shown.
//
// **`title` is still how a hint is written**, and no call site changed to get
// this. The first hover over an element carrying a native `title` -- or, on the
// map, an SVG `<title>` child -- moves the text onto `data-tip`, drops the
// native attribute so the browser's own box stops competing, and leaves an
// `aria-label` behind so the name a screen reader reads is the one that was
// already there. A later `.title =` write is hoisted again on the next hover,
// which is what lets the presence badges, the sync picker and the window
// controls keep rewriting their hints without knowing any of this exists.
// `clearTip` is the other half of that bargain, for the one place that takes a
// hint away again.
//
// A real element rather than a `::after` for two reasons that are not style:
// the sidebar list and the swimlane strip scroll, and would clip a
// pseudo-element positioned inside them; and the map draws its nodes in SVG,
// where a pseudo-element does not render at all. Fixed positioning is what
// makes both go away.
//
// Two skins. `data-tip` alone is the pill; adding `data-tip-body` -- and
// optionally `data-tip-meta` -- makes it the panel, for the handful of hints
// that are teaching rather than labelling. The content picks, not a length
// threshold: two hints of similar length should not look like different
// things.

const TIP_DELAY_IN = 140;    // long enough that crossing a toolbar shows nothing
const TIP_DELAY_OUT = 80;    // short enough that it never trails the pointer
const TIP_GAP = 8;           // target to tooltip
const TIP_EDGE = 8;          // tooltip to viewport

const tip = { layer: null, target: null, timer: null };

function tipLayer() {
  if (!tip.layer) {
    tip.layer = element("div", "tip-layer");
    tip.layer.setAttribute("role", "tooltip");
    document.body.appendChild(tip.layer);
  }
  return tip.layer;
}

// Move a native hint onto `data-tip`, once per write. An empty `title` is a
// hint being cleared rather than a hint of no words -- `.title = ""` is how the
// project heading drops the one it carries when the name fits.
function hoistTip(el) {
  const native = el.getAttribute("title");
  if (native !== null) {
    el.removeAttribute("title");
    if (native === "") el.removeAttribute("data-tip");
    else adoptTip(el, native);
  }
  // SVG has no `title` attribute; the map writes a `<title>` child instead.
  if (el.namespaceURI === SVG_NS) {
    const own = el.querySelector(":scope > title");
    if (own) {
      const text = own.textContent || "";
      own.remove();
      if (text) adoptTip(el, text);
    }
  }
}

function adoptTip(el, text) {
  el.setAttribute("data-tip", text);
  // Only where there is nothing else naming the element: a hint is the
  // accessible name a `title` was already providing, not a replacement for one
  // somebody wrote deliberately.
  if (!el.hasAttribute("aria-label")) el.setAttribute("aria-label", text);
}

// Take a hint away, both halves of it. `drawPresence` is the caller: it drops
// the "somebody is editing this" line by hand every redraw, and before this
// existed a hoisted copy would have outlived the person it named.
function clearTip(el) {
  const hoisted = el.getAttribute("data-tip");
  el.removeAttribute("title");
  el.removeAttribute("data-tip");
  if (hoisted !== null && el.getAttribute("aria-label") === hoisted) {
    el.removeAttribute("aria-label");
  }
  if (tip.target === el) hideTip();
}

function fillTip(el) {
  const head = el.getAttribute("data-tip") || "";
  const body = el.getAttribute("data-tip-body");
  const meta = el.getAttribute("data-tip-meta");
  const layer = tipLayer();
  layer.textContent = "";
  layer.className = `tip-layer ${body ? "tip-panel" : "tip-pill"}`;
  if (!body) {
    pillLines(layer, head);
    return;
  }
  layer.appendChild(element("span", "tip-head", head));
  layer.appendChild(element("span", "tip-body", body));
  if (meta) layer.appendChild(element("span", "tip-meta", meta));
}

// A pill keeps the structure its `title` was written with: a hint of several
// lines leads with its first one in bold -- the phase name, the node's label --
// and a blank line becomes a hairline, so a date range and a challenge note do
// not run together. One line stays one plain line. No text is rewritten.
function pillLines(layer, text) {
  const lines = text.split("\n");
  if (lines.length < 2) {
    layer.textContent = text;
    return;
  }
  layer.appendChild(element("span", "tip-lead", lines[0]));
  let run = [];
  const flush = () => {
    if (run.length) layer.appendChild(element("span", "tip-line", run.join("\n")));
    run = [];
  };
  for (const line of lines.slice(1)) {
    if (line.trim() === "") {
      flush();
      layer.appendChild(element("span", "tip-rule"));
    } else run.push(line);
  }
  flush();
}

// Centred above, flipped under when the target is against the top of the
// window, and never off either side. Measured after filling, because the panel
// and the pill are different heights and a wrapped pill is any height at all.
function placeTip(el) {
  const layer = tipLayer();
  const box = el.getBoundingClientRect();
  const own = layer.getBoundingClientRect();
  const left = Math.max(TIP_EDGE, Math.min(
    box.left + (box.width / 2) - (own.width / 2),
    window.innerWidth - own.width - TIP_EDGE));
  let top = box.top - own.height - TIP_GAP;
  if (top < TIP_EDGE) top = box.bottom + TIP_GAP;
  layer.style.left = `${Math.round(left)}px`;
  layer.style.top = `${Math.round(top)}px`;
}

function showTip(el) {
  hoistTip(el);
  if (!el.getAttribute("data-tip")) {
    hideTip();
    return;
  }
  tip.target = el;
  fillTip(el);
  placeTip(el);
  tipLayer().classList.add("is-shown");
}

function hideTip() {
  clearTimeout(tip.timer);
  tip.timer = null;
  tip.target = null;
  if (tip.layer) tip.layer.classList.remove("is-shown");
}

// The nearest ancestor carrying a hint in any of the three forms it can still
// be in: already hoisted, a native attribute not hovered yet, or the map's SVG
// child element.
function tipTarget(node) {
  for (let at = node; at instanceof Element; at = at.parentElement) {
    if (at.hasAttribute("data-tip") || at.hasAttribute("title")) return at;
    if (at.namespaceURI === SVG_NS && at.querySelector(":scope > title")) return at;
  }
  return null;
}

function bindTooltips() {
  document.addEventListener("pointerover", (event) => {
    // A redraw can take the described element out from under a shown tooltip --
    // nothing fires `pointerout` when a node is simply replaced.
    if (tip.target && !tip.target.isConnected) hideTip();
    const el = tipTarget(event.target);
    if (!el || el === tip.target) return;
    clearTimeout(tip.timer);
    tip.timer = setTimeout(() => showTip(el), TIP_DELAY_IN);
  });

  document.addEventListener("pointerout", (event) => {
    if (!tipTarget(event.target)) return;
    clearTimeout(tip.timer);
    tip.timer = setTimeout(hideTip, TIP_DELAY_OUT);
  });

  // A press has answered whatever the hint was going to say, and a panel parked
  // over the field you just clicked into is in the way of typing.
  document.addEventListener("pointerdown", hideTip, true);

  // Keyboard only, and shown immediately: arriving by Tab is deliberate in a
  // way that crossing a row with the pointer is not, and `:focus-visible` is
  // what tells that apart from the focus a click leaves behind.
  document.addEventListener("focusin", (event) => {
    const el = tipTarget(event.target);
    if (el && el.matches(":focus-visible")) showTip(el);
  });
  document.addEventListener("focusout", hideTip);

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hideTip();
  });
  // Capturing, because the thing that scrolls is a pane rather than the window,
  // and a fixed tooltip would otherwise sit still while its target left.
  window.addEventListener("scroll", hideTip, true);
}

// --- week grid (shared by both charts) --------------------------------------

// Charts are laid out in whole-week columns starting on a Monday so that bars,
// gridlines and the ruler all break on the same edges.
function weekStart(date) {
  const monday = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  return monday;
}

const addDays = (date, days) => {
  const moved = new Date(date.getTime());
  moved.setDate(moved.getDate() + days);
  return moved;
};

// Which chart's viewport is in play. The map has no window, and `redraw` only
// ever reaches a chart whose own view is current, so "not the project view"
// means the portfolio.
const activeWindow = () =>
  state.windows[state.view === "project" ? "project" : "portfolio"];

// How far the portfolio's default framing sits behind this week. Two weeks of
// run-up: the question that tab answers is "where are we", and where the work
// has just come from is part of the answer -- a window opening exactly on today
// puts the run-in off the left edge, which is the half you check against.
const PORTFOLIO_LOOKBACK_WEEKS = 2;

// The origin a chart falls back to with no start of its own. The project view
// is normally fitted to its project by `fitProjectWindow`, so this is what an
// undated project -- which has nothing to fit to -- opens on.
function defaultOrigin(weeks) {
  const monday = weekStart(new Date());
  return state.view === "project" ? monday : portfolioOrigin(monday, weeks);
}

// The run-up, pulled back to the start of any project with a phase running across
// it, so work in flight is drawn whole rather than cut at the left edge. Never
// more than half the window behind this week -- past that today drifts to the far
// right of the chart -- so a project older than that is still cut.
function portfolioOrigin(monday, weeks) {
  const runUp = addDays(monday, -PORTFOLIO_LOOKBACK_WEEKS * 7);
  const halfBack = addDays(monday, -Math.floor(weeks / 2) * 7);
  const furthest = halfBack < runUp ? halfBack : runUp;
  const edge = formatDate(runUp);
  const phases = ((state.portfolio && state.portfolio.phases) || [])
    .filter((phase) => phase.start_date && phase.end_date);
  // ISO dates, so string order is date order. `end_date` is exclusive, as in
  // `inWindow`, so a phase ending on the edge is not running across it.
  const running = new Set(phases
    .filter((phase) => phase.start_date < edge && phase.end_date > edge)
    .map((phase) => phase.project_id));

  let origin = runUp;
  for (const phase of phases) {
    if (!running.has(phase.project_id)) continue;
    const start = weekStart(parseDate(phase.start_date));
    if (start < origin) origin = start;
  }
  return origin < furthest ? furthest : origin;
}

// A calendar period the portfolio can be framed on, keyed "2026-Q3" or "2026-H2".
const periodMonths = (kind) => (kind === "Q" ? 3 : 6);
const periodKey = ({ year, kind, n }) => `${year}-${kind}${n}`;
const periodLabel = ({ year, kind, n }) => `${kind}${n} ${year}`;

function parsePeriod(key) {
  const match = /^(\d{4})-([QH])([1-4])$/.exec(key || "");
  if (!match) return null;
  const period = { year: Number(match[1]), kind: match[2], n: Number(match[3]) };
  return period.n > 12 / periodMonths(period.kind) ? null : period;
}

function periodOf(kind, date) {
  return {
    year: date.getFullYear(), kind, n: Math.floor(date.getMonth() / periodMonths(kind)) + 1,
  };
}

function stepPeriod({ year, kind, n }, direction) {
  const count = 12 / periodMonths(kind);
  const index = year * count + (n - 1) + direction;
  return { year: Math.floor(index / count), kind, n: (index % count) + 1 };
}

// The weeks whose Monday falls inside the period -- the quarter row's own rule, so
// the ruler draws Q3 2026 as one block (6 Jul – 4 Oct). A half-year can take 27
// columns (H2 2024 starts on a Monday), one past MAX_WINDOW_WEEKS, and is not
// clamped: dropping its last week would make it not the half-year it names.
function periodWindow(period) {
  const months = periodMonths(period.kind);
  const first = new Date(period.year, (period.n - 1) * months, 1);
  const last = new Date(period.year, period.n * months, 0);
  const monday = weekStart(first);
  const origin = monday < first ? addDays(monday, 7) : monday;
  return { origin, weeks: Math.floor(daysBetween(origin, last) / 7) + 1 };
}

// The periods offered in the window picker: a year either side of today, plus the
// one on screen when paging has gone past them.
function periodChoices(kind, current) {
  const here = periodOf(kind, weekStart(new Date()));
  const reach = 12 / periodMonths(kind);
  const keys = [];
  for (let step = -reach; step <= reach; step += 1) keys.push(periodKey(stepPeriod(here, step)));
  if (current && current.kind === kind && !keys.includes(periodKey(current))) {
    keys.push(periodKey(current));
    keys.sort();
  }
  return keys;
}

// The dates the open plan occupies, which is what the project page frames
// itself to. Not `validation.project_span`, deliberately, and not named after
// it: that pair is the project's own start and end, while this is a *viewport*
// and so also counts a checkpoint dated past the last phase -- a window that
// opened with the thing the plan is aiming at off its right edge would be
// framing the work and hiding the target. Undated records are skipped, so a
// plan with nothing on the calendar has no range and nothing to fit to.
function planDateRange() {
  if (!state.plan) return null;
  const dated = state.plan.phases.filter(isScheduled);
  if (dated.length === 0) return null;

  const starts = dated.map((phase) => phase.start_date);
  const ends = dated.map((phase) => phase.end_date);
  // The project's own start when it is set: it is the date the plan is measured
  // from, so a window opening after it would cut off the run-in.
  if (state.plan.project.start_date) starts.push(state.plan.project.start_date);
  for (const milestone of state.plan.milestones || []) {
    if (milestone.target_date) ends.push(milestone.target_date);
  }

  // ISO dates, so string order is date order.
  return {
    start: starts.reduce((a, b) => (a < b ? a : b)),
    end: ends.reduce((a, b) => (a > b ? a : b)),
  };
}

// Frame the project window on the open plan. A custom range rather than a week
// count, because the span is whatever it is and the preset list holds five
// numbers; `resolveWindow` rounds it out to whole columns. Past MAX_WINDOW_WEEKS
// the chart draws at month scale (see MAX_PROJECT_WEEKS), so a long plan is
// framed whole rather than cut at six months.
function fitProjectWindow() {
  const range = planDateRange();
  if (!range) return;
  state.windows.project = {
    start: range.start,
    weeks: null,
    customEnd: range.end,
  };
}

// The visible viewport, in whole week columns. Everything else measures against
// this -- the grid is drawn for the full window even where nothing is planned.
function resolveWindow() {
  const win = activeWindow();
  const period = parsePeriod(win.period);
  if (period) {
    const { origin, weeks } = periodWindow(period);
    return { origin, weeks, totalDays: weeks * 7, clamped: false, period };
  }
  const origin = win.start
    ? weekStart(parseDate(win.start))
    : defaultOrigin(win.weeks || MAX_WINDOW_WEEKS);
  // A custom range is rounded out to whole weeks, since a week is the column.
  const requested = win.weeks === null
    ? Math.ceil((daysBetween(origin, parseDate(win.customEnd)) + 1) / 7)
    : win.weeks;

  // A cleared or reversed custom range would otherwise give NaN or a negative,
  // and a chart sized NaN renders as nothing at all.
  const cap = state.view === "project" ? MAX_PROJECT_WEEKS : MAX_WINDOW_WEEKS;
  const weeks = Number.isFinite(requested)
    ? Math.min(Math.max(requested, 1), cap)
    : MAX_WINDOW_WEEKS;
  return {
    origin, weeks, totalDays: weeks * 7, clamped: requested > cap, cap, period: null,
    // Only ever true on the project page, since the portfolio's cap is the
    // threshold itself.
    long: weeks > MAX_WINDOW_WEEKS,
  };
}

// Sizes `chart` to the window, gives it a ruler, and returns the element bars
// belong in. The column width is fitted here and hung on `view`, so everything
// that draws against the grid afterwards measures with the same figure. Bars
// are positioned against the window origin, which is always the Monday on or
// before the window start.
//
// `ruler` is swappable because the relative timeline counts weeks from the
// start of the project instead of naming dates; everything below the ruler --
// the column width, the gridlines, the way a bar is placed -- is identical.
//
// `view.gutterPx` opens a column to the left of the calendar, and only the
// portfolio asks for one (its swimlane names live there). It is a *lane* feature
// paid for here because the ruler and the gridlines have to agree with it: the
// gutter comes off the width fitted to the columns, the ruler rows get a spacer
// in front of them, and the grid body keeps it clear as padding so the gridlines
// start where the calendar does. Everything with no gutter is untouched.
function weekGrid(chart, view, ruler = weekRuler) {
  // Cleared before measuring: a width left over from the previous render would
  // otherwise be what we measured, and the chart would never resize back down.
  chart.style.width = "";
  const gutter = view.gutterPx || 0;
  view.pxPerWeek = fitWeekPx(chart, view.weeks, gutter,
    view.long ? MIN_LONG_WEEK_PX : MIN_WEEK_PX);
  view.pxPerDay = view.pxPerWeek / 7;

  // Set on the chart rather than the document, since each chart fits its own
  // container. The stylesheet reads it for the gridlines and the ruler cells,
  // which is what keeps them from drifting off where the bars are drawn. The
  // gutter rides along the same way, for the lane name column.
  chart.style.setProperty("--week-px", `${view.pxPerWeek}px`);
  chart.style.setProperty("--lane-name-px", `${gutter}px`);

  const weeksWidth = view.weeks * view.pxPerWeek;
  const width = gutter + weeksWidth;
  chart.style.width = `${width}px`;

  const head = ruler(view);
  // A spacer per ruler row rather than one above the whole ruler: the rows are
  // flex, so the months and the weeks each have to be pushed off the gutter to
  // stay over their own columns. Inserted out here so no ruler has to know about
  // it -- `portfolioRuler` has already indexed its `.week` cells by then, and a
  // spacer is not one.
  if (gutter) {
    for (const row of head.querySelectorAll(".ruler-row")) {
      const spacer = element("div", "ruler-gutter");
      spacer.style.width = `${gutter}px`;
      row.insertBefore(spacer, row.firstChild);
    }
  }
  chart.appendChild(head);

  const body = element("div", "grid-body");
  body.style.width = `${width}px`;
  // A long ruler says where its own lines go; the stylesheet's stripe is one per
  // week column, which at month scale is a line every few pixels.
  if (view.lines) drawGridLines(body, view.lines);
  chart.appendChild(body);
  return body;
}

// Gridlines as background layers rather than elements, for the reason the weekly
// stripe is one: a positioned line paints *over* the bars, and these belong
// under them. One 1px-wide layer per line, since months are four columns or five
// and no repeating gradient lands on both. Inline, so it replaces the stripe
// without the stylesheet having to know this mode exists.
function drawGridLines(body, lines) {
  body.style.backgroundImage = lines.length
    ? lines.map(({ color }) => `linear-gradient(${color}, ${color})`).join(", ")
    : "none";
  body.style.backgroundSize = lines.map(({ width }) => `${width || 1}px 100%`).join(", ");
  body.style.backgroundPosition = lines.map(({ x }) => `${x}px 0`).join(", ");
  body.style.backgroundRepeat = "no-repeat";
}

// With its own width cleared the chart is a plain block, so it reports exactly
// the room its container gives it. Whole pixels only: a fractional column
// accumulates over 26 of them and pushes the last one past the edge, which is
// the horizontal scrollbar this is meant to avoid.
//
// The gutter is spent before the columns are fitted, so a name column narrows the
// weeks rather than widening the chart past its container.
function fitWeekPx(chart, weeks, gutter = 0, floor = MIN_WEEK_PX) {
  const available = chart.clientWidth - gutter;
  // Hidden or not yet laid out. The fallback is a weekly width, so a long view
  // takes its own floor instead of drawing two years at 42px a week.
  if (available <= 0) return floor < MIN_WEEK_PX ? floor * 2 : FALLBACK_WEEK_PX;
  const fitted = Math.floor(available / weeks);
  return Math.min(Math.max(fitted, floor), MAX_WEEK_PX);
}

function weekRuler({ origin, weeks, pxPerWeek }) {
  const ruler = element("div", "ruler");
  const monthRow = element("div", "ruler-row ruler-months");
  const weekRow = element("div", "ruler-row ruler-weeks");
  // The column today falls in. This ruler names dates, so the week is a thing
  // it can point at; `relativeRuler` counts weeks from the project start and
  // has no calendar, which is why nothing here reaches it.
  const thisMonday = formatDate(weekStart(new Date()));

  let block = null;
  let blockKey = null;
  let blockWeeks = 0;

  for (let index = 0; index < weeks; index += 1) {
    const monday = addDays(origin, index * 7);

    // A week belongs to the month its Monday falls in, so month dividers always
    // land on a column edge instead of cutting a week in half.
    const key = `${monday.getFullYear()}-${monday.getMonth()}`;
    if (key !== blockKey) {
      blockKey = key;
      blockWeeks = 0;
      block = element("div", "month",
        monday.toLocaleString(undefined, { month: "short", year: "2-digit" }));
      monthRow.appendChild(block);
    }
    blockWeeks += 1;
    block.style.width = `${blockWeeks * pxPerWeek}px`;

    const cell = element("div", "week", String(monday.getDate()));
    cell.title = `Week of ${formatDate(monday)}`;
    if (formatDate(monday) === thisMonday) {
      cell.classList.add("week-now");
      cell.title += " — this week";
    }
    weekRow.appendChild(cell);
  }

  ruler.append(monthRow, weekRow);
  return ruler;
}

// The long view's ruler: years over months, and no week row -- a week column is
// 6-20px here and its Monday's date would not fit in it. Same rule as
// `weekRuler` for which month a column belongs to (its Monday's), so a month
// line still lands on a column edge and the two rulers agree about where March
// starts.
//
// It also says where the gridlines go, on `view.lines`, and draws `view.pins`:
// the project's first and last date, exact to the day, which is what the ruler
// can no longer be read for.
function monthRuler(view) {
  const { origin, weeks, pxPerWeek } = view;
  const ruler = element("div", "ruler");
  const yearRow = element("div", "ruler-row ruler-months");
  const monthRow = element("div", "ruler-row ruler-months");
  // "Jan" needs about 26px; below that a month block holds one letter.
  const narrow = pxPerWeek * 4 < 28;
  const lines = [];

  let year = null;
  let yearKey = null;
  let yearWeeks = 0;
  let month = null;
  let monthKey = null;
  let monthWeeks = 0;

  for (let index = 0; index < weeks; index += 1) {
    const monday = addDays(origin, index * 7);
    const newYear = monday.getFullYear() !== yearKey;
    if (newYear) {
      yearKey = monday.getFullYear();
      yearWeeks = 0;
      year = element("div", "month", String(yearKey));
      yearRow.appendChild(year);
    }
    yearWeeks += 1;
    year.style.width = `${yearWeeks * pxPerWeek}px`;

    const key = `${monday.getFullYear()}-${monday.getMonth()}`;
    if (key !== monthKey) {
      monthKey = key;
      monthWeeks = 0;
      month = element("div", "month",
        monday.toLocaleString(undefined, { month: narrow ? "narrow" : "short" }));
      month.title = monday.toLocaleString(undefined, { month: "long", year: "numeric" });
      monthRow.appendChild(month);
      if (index > 0) {
        lines.push({ x: index * pxPerWeek, color: newYear ? "#c8c8c8" : "#e6e6e6" });
      }
    }
    monthWeeks += 1;
    month.style.width = `${monthWeeks * pxPerWeek}px`;
  }
  ruler.append(yearRow, monthRow);

  const pins = pinRow(view);
  if (pins) {
    ruler.appendChild(pins.row);
    lines.push(...pins.lines);
  }
  view.lines = lines;
  return ruler;
}

// The project's start and end, flagged on the ruler with the date written out.
// A pin off the window is absent, the today line's rule: a flag parked at the
// edge would say the project starts there.
//
// The start label reads rightwards from its pin and the end label leftwards
// into its own, so both sit over the span they bound. Where the span is too
// short for the two of them the end label turns outwards instead.
const PIN_COLOR = "#5c6bc0";
const PIN_PAIR_PX = 420;

function pinRow(view) {
  const placed = (view.pins || [])
    .map((pin) => ({ ...pin, day: daysBetween(view.origin, parseDate(pin.date)) }))
    .filter((pin) => pin.day >= 0 && pin.day <= view.totalDays)
    .map((pin) => ({ ...pin, x: pin.day * view.pxPerDay }));
  if (placed.length === 0) return null;

  const width = view.weeks * view.pxPerWeek;
  const start = placed.find((pin) => pin.side === "start");
  const row = element("div", "ruler-row ruler-pins");
  const lines = [];
  for (const pin of placed) {
    const label = `${pin.label} ${longDate(pin.date)}`;
    const flag = element("div", "ruler-pin", label);
    flag.title = `${pin.title}: ${pin.date}`;
    // The end date is exclusive -- the day after the last day -- so the pin
    // also names the last weekday of work (`validation.last_weekday_before`),
    // which is what a customer reading a screenshot takes "End" to mean.
    if (pin.lastWeekday) {
      flag.appendChild(element("span", "pin-last",
        ` · last working day ${weekdayDate(pin.lastWeekday)}`));
      flag.title += `\nLast working day: ${longDate(pin.lastWeekday)} (weekends skipped, `
        + "holidays not known)";
    }
    const inward = pin.side === "end" && (!start || pin.x - start.x >= PIN_PAIR_PX);
    if (inward) {
      flag.classList.add("pin-end");
      flag.style.right = `${width - pin.x}px`;
    } else {
      flag.style.left = `${pin.x}px`;
    }
    row.appendChild(flag);
    lines.push({ x: Math.min(pin.x, width - 2), color: PIN_COLOR, width: 2 });
  }
  return { row, lines };
}

// The line marking today, for the body `weekGrid` returns. Both calendar charts
// draw it, off the same window arithmetic their bars use.
//
// Null when today is outside the window, so the line is **absent** rather than
// clamped to an edge -- a line at the edge reads as "today is here", which is
// the one thing it must never say. `sliceTodayLine` states the same rule for
// the fortnight strip; this is the third view of one marker.
//
// It takes no pointer events (see the CSS), which costs it the tooltip the
// strip's line carries. That is deliberate: this one sits over bars that are
// dragged, and a 2px column swallowing a mousedown would cost more than a
// tooltip buys. The ruler's `.week-now` cell does the naming instead. The
// drawer never had to decide this -- nothing on its strip is draggable.
// The gutter is inside the grid body, and an absolutely positioned child measures
// from the padding edge -- so the line has to step over the name column, which is
// the whole point of the column: today no longer runs through the names.
function todayLine(view) {
  const day = daysBetween(view.origin, parseDate(todayISO()));
  if (day < 0 || day >= view.totalDays) return null;
  const line = element("div", "today-line");
  line.style.left = `${(view.gutterPx || 0) + day * view.pxPerDay}px`;
  return line;
}

// --- window controls --------------------------------------------------------

// Moving the viewport changes nothing on the server, so redraw from the data
// already in hand rather than refetching the plan on every click.
function redraw() {
  if (state.view === "project") {
    if (state.plan) renderProjectView();
  } else if (state.view === "map") {
    if (state.graph) renderMap();
  } else if (state.portfolio) {
    renderPortfolio();
  }
}

// Rebuilt from scratch on every render. Both views call this with their own
// container; each drives its own viewport, so paging one leaves the other where
// you left it.
function renderWindowBar(container) {
  container.innerHTML = "";
  const win = activeWindow();
  const { origin, weeks, clamped, cap, period } = resolveWindow();
  const custom = win.weeks === null && !period;
  const unit = !period ? "period" : period.kind === "Q" ? "quarter" : "half-year";

  const step = (direction) => {
    // A period pages to the next one rather than by its width, since a quarter
    // is 13 columns or 14 and a fixed shift would drift off its boundaries.
    if (period) {
      win.period = periodKey(stepPeriod(period, direction));
      redraw();
      return;
    }
    // Page by exactly the span on screen, so consecutive windows tile with no
    // gap or overlap and stay Monday-aligned.
    const shift = direction * weeks * 7;
    win.start = formatDate(addDays(origin, shift));
    if (custom) {
      win.customEnd = formatDate(addDays(parseDate(win.customEnd), shift));
    }
    redraw();
  };

  const back = element("button", "nav", "‹");
  back.title = `Previous ${unit}`;
  back.onclick = () => step(-1);

  // Back to this chart's own default framing, which on the portfolio is two
  // weeks of run-up rather than a window starting today. Clearing `start`
  // rather than writing today's Monday is what keeps the button and the
  // default one thing: a button that framed the week differently from the way
  // the tab opens would be a second opinion about where "now" is. So it leaves a
  // quarter too, rather than jumping to the one holding today.
  const today = element("button", null, "Today");
  today.title = state.view === "project"
    ? "Jump back to the period starting this week"
    : `Jump back to now, with ${PORTFOLIO_LOOKBACK_WEEKS} weeks of run-up, `
      + "or from the start of a project already running";
  today.onclick = () => {
    win.start = null;
    if (period) {
      win.period = null;
      // A period entered from a custom range has no length of its own to go back to.
      if (win.weeks === null) {
        win.weeks = MAX_WINDOW_WEEKS;
        win.customEnd = null;
      }
    }
    if (custom) {
      // Pinned, not cleared: the run-up depends on the length, and a custom range
      // has none until it is resolved.
      const home = defaultOrigin(weeks);
      win.start = formatDate(home);
      win.customEnd = formatDate(addDays(home, weeks * 7 - 1));
    }
    redraw();
  };

  const forward = element("button", "nav", "›");
  forward.title = `Next ${unit}`;
  forward.onclick = () => step(1);

  // Only the portfolio offers periods: the project page fits itself to its plan.
  const portfolio = state.view !== "project";
  const select = element("select");
  const lengths = portfolio ? element("optgroup") : select;
  lengths.label = "Length";
  for (const preset of WINDOW_PRESETS) {
    const option = element("option", null, preset.label);
    option.value = String(preset.weeks);
    lengths.appendChild(option);
  }
  if (portfolio) {
    select.appendChild(lengths);
    for (const [kind, label] of [["Q", "Quarter"], ["H", "Half-year"]]) {
      const group = element("optgroup");
      group.label = label;
      for (const key of periodChoices(kind, period)) {
        const option = element("option", null, periodLabel(parsePeriod(key)));
        option.value = key;
        group.appendChild(option);
      }
      select.appendChild(group);
    }
  }
  const customOption = element("option", null, "Custom…");
  customOption.value = "custom";
  select.appendChild(customOption);
  select.value = period ? periodKey(period) : custom ? "custom" : String(win.weeks);

  select.onchange = () => {
    if (parsePeriod(select.value)) {
      win.period = select.value;
      redraw();
      return;
    }
    // Leaving a period starts where it did, so nothing jumps.
    if (period) {
      win.period = null;
      win.start = formatDate(origin);
    }
    if (select.value === "custom") {
      win.weeks = null;
      // Seed the range from whatever was on screen, so nothing jumps -- both
      // ends, since the default start now depends on the length.
      win.start = formatDate(origin);
      win.customEnd = formatDate(addDays(origin, weeks * 7 - 1));
    } else {
      win.weeks = Number(select.value);
      win.customEnd = null;
    }
    redraw();
  };

  container.append(back, today, forward, select);

  // The project page opens fitted to the project's own dates, so it needs a way
  // back to that framing once you have paged away -- `Today` is the portfolio's
  // answer to the same question and is the wrong one here. Offered only where
  // there is a span to fit to; an undated project has nothing to return to.
  if (state.view === "project" && planDateRange()) {
    const fit = element("button", null, "Fit");
    fit.title = "Fit the window to this project's dates";
    fit.onclick = () => { fitProjectWindow(); redraw(); };
    container.appendChild(fit);
  }

  if (custom) {
    const from = element("input");
    from.type = "date";
    from.value = formatDate(origin);
    from.onchange = () => {
      if (from.value) win.start = from.value;
      redraw();
    };

    const to = element("input");
    to.type = "date";
    to.value = win.customEnd;
    to.onchange = () => {
      if (to.value) win.customEnd = to.value;
      redraw();
    };

    container.append(element("span", "window-sep", "from"), from,
                     element("span", "window-sep", "to"), to);
  }

  const last = addDays(origin, weeks * 7 - 1);
  if (period) container.appendChild(element("span", "window-period", periodLabel(period)));
  const range = element("span", "window-range",
    `${longDate(formatDate(origin))}`
    + ` – ${longDate(formatDate(last))}`
    + ` (${weeks} weeks)`);
  container.appendChild(range);

  if (clamped) {
    container.appendChild(element("span", "error",
      `Capped at ${cap} weeks (about ${cap > MAX_WINDOW_WEEKS ? "2 years" : "6 months"}).`));
  }
}

// --- loading ----------------------------------------------------------------

async function loadProjectList() {
  state.projects = (await api("/api/projects"))
    .filter((project) => !isPendingDelete("project", project.id));
  renderProjectList();
  // The track suggestions come off the same read, so naming a new track is
  // enough to make it offerable everywhere -- nothing stores the list.
  refreshTrackPickers();
}

// --- what's new ----------------------------------------------------------------
//
// Three pieces, and each answers a different question (decided 2026-12-08):
//
//   - **The version beside the logo** -- "is this the new build?". It is the
//     newest entry in `releases.json`, so the notes and the number cannot
//     disagree. Date-shaped, `YYYY.MM.N`.
//   - **The release notes it opens** -- "what changed?". A popup that stays open
//     until a click or the caret goes elsewhere, or Esc.
//   - **A "New" callout beside a feature** -- "what is this?", the first time
//     this browser meets it. One per page at a time, and it goes by itself once
//     two newer releases have shipped, whether or not anybody pressed Got it.
//
// **What has been seen lives in this browser and nowhere else.** The server never
// learns who read what -- that would be "new since you last looked", a row keyed
// by a person, which non-negotiable 7 refuses. The cost is that a new browser
// shows the dot and the callouts again, and that is the right cost.
//
// Which a change gets (CLAUDE.md, Working style): every visible change a line in
// `releases.json`; a non-obvious one a `?`; a new and non-obvious one a hint here.

const RELEASE_SEEN_KEY = "roadmap.release-seen";
const HINTS_SEEN_KEY = "roadmap.hints-seen";
// A hint shows while its release is among this many newest: its own and the one
// after it. The second newer release pushes it out -- "two releases later".
const HINT_RELEASES = 2;

// `version` is the release that introduced it. `anchor` is the element the
// callout goes in front of; the hint draws only while that element is on screen.
const NEW_HINTS = [
  {
    id: "goal-template",
    version: "2026.12.1",
    anchor: "#project-goal-parts",
    text: "The goal now has a box for each part. The headings come from the "
      + "project template, and Edit template below the boxes changes them for "
      + "every project.",
  },
];

function readStored(key, fallback) {
  // Guarded both ways, like the sidebar: storage that is switched off throws,
  // and the cost of that is a dot that does not remember, never a page that fails.
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch (_) {
    return fallback;
  }
}

function writeStored(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch (_) { /* see readStored */ }
}

async function loadReleases() {
  try {
    const response = await fetch("/static/releases.json", { cache: "no-cache" });
    state.releases = (await response.json()).releases || [];
  } catch (_) {
    state.releases = [];
  }
  const newest = state.releases[0];
  if (!newest) return;
  $("app-version-text").textContent = newest.version;
  $("app-version").title = `Mastermind ${newest.version} · what's new`;
  $("app-version-dot").hidden = readStored(RELEASE_SEEN_KEY, "") === newest.version;
  $("app-version").hidden = false;
  drawNewHint();
}

function renderReleaseNotes() {
  const body = $("release-notes-body");
  body.replaceChildren();
  for (const release of state.releases) {
    const head = element("h3", null, release.version);
    if (release.date) head.appendChild(element("small", null, longDate(release.date)));
    body.appendChild(head);
    const list = element("ul");
    for (const change of release.changes || []) {
      const item = element("li");
      item.appendChild(element("strong", null, change.title));
      item.appendChild(document.createTextNode(`: ${change.text}`));
      if (change.how) item.appendChild(element("span", "release-notes-how", "how-to on the page"));
      list.appendChild(item);
    }
    body.appendChild(list);
  }
}

function openReleaseNotes() {
  const notes = $("release-notes");
  renderReleaseNotes();
  const at = $("app-version").getBoundingClientRect();
  notes.style.top = `${Math.round(at.bottom + 6)}px`;
  notes.style.left = `${Math.round(Math.max(12, at.left - 8))}px`;
  notes.hidden = false;
  $("app-version").setAttribute("aria-expanded", "true");
  const newest = state.releases[0];
  if (newest) writeStored(RELEASE_SEEN_KEY, newest.version);
  $("app-version-dot").hidden = true;
}

function closeReleaseNotes(returnFocus = false) {
  if ($("release-notes").hidden) return;
  $("release-notes").hidden = true;
  $("app-version").setAttribute("aria-expanded", "false");
  if (returnFocus) $("app-version").focus();
}

function bindReleaseNotes() {
  $("app-version").onclick = () => {
    if ($("release-notes").hidden) openReleaseNotes();
    else closeReleaseNotes();
  };
  // Not a hover tip: it stays while you read it, and goes when you go elsewhere.
  const inside = (node) => node
    && ($("release-notes").contains(node) || $("app-version").contains(node));
  document.addEventListener("mousedown", (event) => {
    if (!inside(event.target)) closeReleaseNotes();
  });
  document.addEventListener("focusin", (event) => {
    if (!inside(event.target)) closeReleaseNotes();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("release-notes").hidden) closeReleaseNotes(true);
  });
}

// At most one callout on the page: the first hint still current, not yet
// dismissed in this browser, whose anchor is drawn and visible. Called after a
// render, because a render is what puts the anchor there.
function drawNewHint() {
  for (const old of document.querySelectorAll(".new-hint")) old.remove();
  const releases = state.releases || [];
  const current = new Set(releases.slice(0, HINT_RELEASES).map((one) => one.version));
  const seen = new Set(readStored(HINTS_SEEN_KEY, []));
  for (const hint of NEW_HINTS) {
    if (!current.has(hint.version) || seen.has(hint.id)) continue;
    const anchor = document.querySelector(hint.anchor);
    if (!anchor || !anchor.isConnected || anchor.offsetParent === null) continue;
    const box = element("div", "new-hint");
    box.appendChild(element("span", "new-hint-tag", "New"));
    box.appendChild(element("span", "new-hint-text", hint.text));
    const done = element("button", "btn-ghost", "Got it");
    done.type = "button";
    // Out of the Tab order, so Tab still walks from one box to the next.
    done.tabIndex = -1;
    done.onclick = () => {
      writeStored(HINTS_SEEN_KEY, [...seen, hint.id]);
      box.remove();
      drawNewHint();
    };
    box.appendChild(done);
    anchor.before(box);
    return;
  }
}

// Whether the sidebar is folded to its icon rail. **In `localStorage`, not in
// `state`**, which is the one place this app keeps a way of looking across a
// reload: the standing `mapTiers` and `timelineMode` have is "gone on reload",
// because they are pinned for the plan in front of you. This is not -- you fold
// the sidebar to get 184px back for a wide table and you want it to stay folded
// next time. Same reasoning, and the same key prefix, as the sprint editor's
// column widths, which is the other thing here worth keeping.
//
// Both directions are guarded: `localStorage` *throws* when it is disabled rather
// than returning nothing, and the cost of failing is a sidebar that does not
// remember, never an app that does not start.
const SIDEBAR_KEY = "roadmap.sidebar-collapsed";

function sidebarCollapsed() {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === "1";
  } catch (_) {
    return false;
  }
}

function applySidebar(collapsed) {
  document.querySelector(".app").classList.toggle("sidebar-collapsed", collapsed);
  const button = $("sidebar-toggle");
  // `aria-expanded` reads off the class rather than being tracked separately, for
  // the reason the ⋯ menu's does: one truth, so the two cannot disagree.
  button.setAttribute("aria-expanded", String(!collapsed));
  button.title = collapsed
    ? "Show the project list"
    : "Fold the sidebar to its icons — the project list needs the width";
  try {
    localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0");
  } catch (_) { /* no storage: it folded, it just will not be remembered */ }
  // Folding changes the container's width, and `weekGrid` fits its columns to
  // that -- so a chart drawn before the fold is fitted to the wrong width until
  // something re-renders it. `redraw` is guarded on every branch, so calling it
  // from the boot path costs nothing and the two stay in step wherever this is
  // called from. The Sprint tab needs no branch: its tables are auto-layout HTML
  // and re-fit themselves.
  redraw();
}

// **A refresh should put you back, not start you over.** Which tab, which
// project and which sprint file, in `localStorage` beside the sidebar's fold and
// for the same reason: where you were looking is a fact about this browser, not
// about the plan, so it has no business in the dataset or in a settings row.
//
// Guarded both ways, like the sidebar: storage that is switched off *throws*, and
// the cost of that is a page that starts where it always used to, never a page
// that fails to start.
const SESSION_KEY = "roadmap.session";

// Read once at boot and consulted by `loadSprints`, which runs later and only
// when the Sprint tab is actually opened -- there is no point fetching a file for
// a tab you may never look at.
let rememberedSprint = null;

// A sprint key that came from the URL rather than from storage, read by
// `openingSprintKey` and preferred there over the fortnight containing today: a
// link naming a file is a request for that file, where a remembered one is only
// where you last were.
let routedSprint = null;

function saveSession() {
  // The review is a hidden page: a bare URL must not reopen it for whoever used
  // this browser last, so it is never what the session remembers.
  if (state.view === "review") return;
  try {
    localStorage.setItem(SESSION_KEY, JSON.stringify({
      view: state.view,
      projectId: state.currentProjectId,
      sprint: state.sprint.number,
    }));
  } catch (_) { /* no storage: it still works, it just will not be remembered */ }
}

// **Back should return you to the tab you left**, and only a history entry can do
// that: the browser reads history, not storage, so `localStorage` remembering
// across a reload is no help across a Back. Every view change therefore writes a
// hash, and the hash is the entry.
//
// A hash rather than a real path (`#/sprint/7`, not `/sprint/7`) because the path
// would cost a FastAPI catch-all and a route grammar the server has to agree
// with, for a URL that is prettier and does nothing more. Storage is kept beside
// it, not replaced -- it is what makes a bare URL still land where you were.
//
// The sprint key goes in raw (`7`, not `07`): `state.sprint.number` is a number
// and `TEMPLATE_KEY` is the string `template`, and the route carries the key the
// code already compares with `===` rather than a second, padded spelling of it.
function routeHash() {
  if (state.view === "project") {
    return state.currentProjectId ? `#/project/${state.currentProjectId}` : "#/project";
  }
  if (state.view === "sprint") {
    const key = state.sprint.number;
    return key === null || key === undefined ? "#/sprint" : `#/sprint/${key}`;
  }
  if (state.view === "review") {
    return `#/review/${encodeURIComponent(state.review.subject)}/${state.review.year}`;
  }
  return `#/${state.view}`;
}

// The inverse, and deliberately strict: anything unrecognised comes back `null`
// and is ignored, so a hand-typed hash is never half-applied.
//
// **The read is guarded**, for a different cause than the storage one above:
// `scripts/wire_check.js` and `scripts/map_sweep.js` run this file under a stub
// with no `location`, where a bare read is a `ReferenceError` that takes the
// whole harness down.
function parseHash() {
  let raw = "";
  try {
    raw = location.hash;
  } catch (_) { return null; }

  const parts = raw.replace(/^#\/?/, "").split("/");
  const view = parts[0];
  // The review alone carries two parts: whose, and which year.
  if (!VIEW_TITLE[view] || parts.length > (view === "review" ? 3 : 2)) return null;

  const route = { view, projectId: null, sprint: null };
  if (view === "review") {
    let subject = "team";
    try {
      subject = decodeURIComponent(parts[1] || "") || "team";
    } catch (_) { return null; }
    const year = parts[2] || "";
    if (year && !/^\d{4}$/.test(year)) return null;
    route.review = { subject, year: year ? Number(year) : null };
    return route;
  }
  const key = parts[1];
  if (key === undefined || key === "") return route;

  if (view === "project") {
    if (!/^\d+$/.test(key)) return null;
    route.projectId = Number(key);
    return route;
  }
  if (view === "sprint") {
    if (!isTemplate(key) && !/^\d+$/.test(key)) return null;
    route.sprint = sprintFileKey(key);
    return route;
  }
  return null;  // portfolio and map carry nothing after the view
}

// **Push, or replace?** A write that records a move you made pushes -- that entry
// is the whole point. A write that only settles the URL on where the app actually
// landed replaces: the boot turning a bare URL into a route, and a pasted route
// that could not be honoured in full. Pushed, those would leave an entry behind
// you for a URL the app has already turned down once, and Back would re-enter the
// view you are standing in.
//
// It is not a `isNavigating` guard and does not suppress anything: the apply/push
// loop is closed by the comparisons in `syncHash` and `applyHash`, and this only
// picks which of two ways to write. Every `syncHash` clears it, and `applyHash`
// raises it again before each step that can write mid-route.
let settlingHash = true;

// Called beside every `saveSession`. Assigning `location.hash` is what pushes the
// entry, so writing nothing when the URL already says what the state says is also
// what stops the `hashchange` our own write fires from being applied back: no
// flag, just a comparison at each end.
function syncHash() {
  const settling = settlingHash;
  settlingHash = false;
  const wanted = routeHash();
  if (location.hash === wanted) return;
  if (settling) history.replaceState(null, "", wanted);
  else location.hash = wanted;
}

// What the state actually is, when it could not be what the URL asked for.
// `replaceState`, never `location.hash`: a push here would make Back walk
// backwards through the refusals.
function replaceHash() {
  if (location.hash !== routeHash()) history.replaceState(null, "", routeHash());
}

// A Back, a Forward, or a hash typed in.
//
// **Every state field the route carries is set before anything is awaited**, and
// that ordering is load-bearing. `loadSprintFile` and `refreshView` each call
// `syncHash` on the way out; reached with the route half-applied, `routeHash()`
// would describe a view nobody asked for and push an entry for it. Set first, the
// hash already matches and both calls write nothing.
async function applyHash() {
  const route = parseHash();
  if (!route) return;

  // A project id is trusted only as far as the list already loaded; an id that is
  // not in it is ignored. That is `loadProjects`' own tolerance for a project
  // deleted since you last looked, and it is why a stale link lands quietly.
  const wanted = state.projects.some((p) => p.id === route.projectId)
    ? route.projectId
    : null;
  let changed = route.view !== state.view
    || (wanted !== null && wanted !== state.currentProjectId);
  if (route.review) changed = applyReviewRoute(route.review) || changed;
  state.view = route.view;
  if (wanted !== null) state.currentProjectId = wanted;

  // Through `switchSprintFile`, never `loadSprintFile`: unsaved work in the file
  // being left is flushed first, and a write that will not land still refuses.
  if (route.sprint !== null && route.sprint !== state.sprint.number) {
    settlingHash = true;
    try {
      await switchSprintFile(route.sprint);
    } catch (_) { /* a hash naming a file that is not there changes nothing */ }
  }
  if (changed) {
    settlingHash = true;
    await refreshView();
  }

  // A sprint file with unsaved work refuses to be left, and a Back cannot be
  // refused -- the browser moved the hash before we heard about it. So the URL is
  // put back to what is really open, along with any other part of the route that
  // could not be honoured.
  settlingHash = false;
  replaceHash();
}

window.addEventListener("hashchange", applyHash);

// Before the first load, because `refreshView` reads `state.view` to decide what
// to fetch and `loadProjects` only picks the first project when nothing is
// selected -- both have to be told before either runs.
//
// The project id is taken on trust and checked by `loadProjects`, which already
// falls back to the first project when the selected one is not in the list. So a
// project deleted since you last looked is a quiet fallback rather than an error.
function restoreSession() {
  let session = {};
  try {
    session = JSON.parse(localStorage.getItem(SESSION_KEY)) || {};
  } catch (_) { /* unreadable or unparseable: start where the app always did */ }

  if (VIEW_TITLE[session.view]) state.view = session.view;
  if (typeof session.projectId === "number") state.currentProjectId = session.projectId;
  if (session.sprint !== undefined) rememberedSprint = session.sprint;

  // **A hash outranks the stored session**, field by field: a pasted or
  // bookmarked link is a request, where storage is only a memory. No hash means
  // the session still wins outright, so a bare URL opens exactly as it did before
  // there was a router.
  const route = parseHash();
  if (!route) return;
  state.view = route.view;
  if (route.projectId !== null) state.currentProjectId = route.projectId;
  if (route.sprint !== null) routedSprint = route.sprint;
  if (route.review) applyReviewRoute(route.review);
}

// The sidebar's project list, and the app's picker. It replaced a native
// `<select>` whose only possible badge was an emoji in the option's text, because
// an `<option>` holds no markup: here the rung is a dot in the map's own colours,
// the rank is the digit the map's pip carries, and the list can be filtered.
//
// **The dot is one step less precise than the map's circle, deliberately.** The
// map splits `done` into delivered (green, every checkpoint reached) and closed
// (grey), off the milestone tally on `GET /api/graph`; `/api/projects` carries no
// tally, and inventing one here would be a second copy of a rule that lives in
// `validation`. So a finished project is grey in the list and the map is where
// the split is drawn. That is less detail, not different detail -- the two never
// disagree about a project, one of them simply says more.
//
// No stored order of its own: `db.list_projects` sorts done last and ideas just
// above, and `GET /api/projects` re-sorts on the derived stage, so the middle of
// this list is the work in flight.
// **`done` is two different things wearing one name.** Every checkpoint reached
// is work delivered; a manual close with checkpoints outstanding is work that
// stopped, which is as often cancelled or descoped as finished -- CLAUDE.md is
// explicit that the stored close is "not delivered but closed without
// finishing". Only the first earns the green: painting a cancelled project as a
// success is worse than leaving it grey.
//
// This reads the milestone tally, not the phase one, because the ladder derives
// `done` from checkpoints. The map asked this question inline until 2026-08-21,
// when the tally started riding on `/api/projects` as well and three more
// surfaces needed the same answer. **One definition, four callers.**
//
// False where the tally is absent, which is what keeps a payload that does not
// carry it drawing exactly as it did before.
function isDelivered(project) {
  // A close without finishing is never a delivery, whatever was ticked before
  // it closed (amendment 18).
  return project.derived_stage === "done"
    && project.end_kind !== "closed"
    && project.milestones_total > 0
    && project.milestones_reached === project.milestones_total;
}

// The rung as a dot: the picker's, the top bar badge's, the swimlane's and the
// alert panel's, which is why it is built in one place. The colours are
// `.project-dot.stage-*` in `style.css`, defined once and worn by all four.
function projectDot(project) {
  const dot = element("span", `project-dot stage-${project.derived_stage}`);
  if (isDelivered(project)) dot.classList.add("delivered");
  return dot;
}

function renderProjectList() {
  const list = $("project-list");
  list.innerHTML = "";

  const needle = state.projectFilter.trim().toLowerCase();
  const shown = needle
    ? state.projects.filter((p) => p.name.toLowerCase().includes(needle))
    : state.projects;

  if (shown.length === 0) {
    list.appendChild(element("div", "project-list-empty", state.projects.length
      ? "Nothing matches."
      : "No projects yet."));
    return;
  }

  for (const project of shown) {
    const row = element("button", "project-row");
    row.type = "button";
    row.dataset.id = project.id;
    // Marked only while the Project tab is the one looking at it. `currentProjectId`
    // outlives the tab switch on purpose -- it is what coming back reopens -- but
    // drawn on Portfolio, Map or Sprint it claims a project is open that no visible
    // view is showing. `refreshView` re-renders the list so the mark follows the tab.
    if (state.view === "project" && project.id === state.currentProjectId) {
      row.classList.add("selected");
    }
    // An idea is not committed work, so its name sits back from the rest -- the
    // list's version of the dashed rim the map draws round it.
    if (project.derived_stage === "idea") row.classList.add("is-idea");

    row.appendChild(projectDot(project));
    row.appendChild(element("span", "project-name", project.name));

    const tier = project.tier || 0;
    row.appendChild(element("span", `project-tier tier-${tier}`,
      tier ? String(tier) : "?"));
    // The words the marks stand for. A dot cannot say "planned, needs dates" and
    // a `?` cannot say "untiered", and this is where the legend went when the
    // `<select>` that used to carry it in a `title` was replaced.
    row.title = `${project.name}\n${stageWord(project)} · ${TIER_LABEL[tier]}`;

    list.appendChild(row);
  }
}

// Open a project on the Project tab, from wherever it was named. Three surfaces
// now point here -- a map node, a Future-directions row and a portfolio lane
// title -- and they were one copy away from drifting apart about what "open"
// clears.
//
// The picker needs nothing set here any more: the sidebar list marks the row
// whose id matches `state.currentProjectId`, so the state below *is* the
// selection, and `loadPlan` re-renders the list at the end of every load. That
// used to be a `select.value` write, which had to happen here because the option
// list was rebuilt from scratch on each read and would otherwise lose its value.
//
// `expandedPhases` and `timelineMode` are cleared because both were pinned for a
// different plan. The window is not touched: `loadPlan` fits it, once per
// selection.
async function openProject(id) {
  state.currentProjectId = id;
  state.view = "project";
  state.expandedPhases.clear();
  state.timelineMode = null;
  await refreshView();
}

async function loadProjects() {
  await loadProjectList();

  if (state.projects.length === 0) {
    state.currentProjectId = null;
    state.plan = null;
  } else if (!state.projects.some((p) => p.id === state.currentProjectId)) {
    state.currentProjectId = state.projects[0].id;
  }
  await refreshView();
}

// What you are looking at, in the bar above it. On the Project tab that is the
// open project, its rung and a line of its own facts; on the other three it is
// the view's name, and the project actions are not there to press.
//
// **The span is read off the payload, never derived here.**
// `validation.project_span` owns a project's dates and `main.with_project_span`
// is what puts them on both the portfolio and this project's own payload, so the
// swimlane title and this line cannot disagree. Deriving the pair in JS would be
// a second copy of that arithmetic, which is the mistake `laneSummary`'s comment
// documents not making -- and it is why this reads `span_end` rather than taking
// a `max` over the phases sitting right there in `state.plan`.
const VIEW_TITLE = {
  project: "Project",
  portfolio: "Portfolio",
  map: "Team map",
  sprint: "Sprint",
  // Named here even where the deployment has the feature off, so a bookmarked
  // `#/issues` is routable rather than half-applied. `refreshView` draws an
  // empty view and the tab beside it stays hidden, which is the honest answer:
  // the page exists in this build and this deployment does not serve it.
  issues: "Issues",
  // Hidden: no tab names it. Reached by `#/review` only (amendment 16).
  review: "Year review",
};

function renderTopbar() {
  const title = $("view-title");
  const badge = $("project-badge");
  const meta = $("project-meta");
  const actions = $("topbar-actions");

  const project = state.view === "project" && state.plan
    ? state.plan.project
    : null;

  if (!project) {
    title.textContent = VIEW_TITLE[state.view] || "Mastermind";
    title.title = "";
    badge.hidden = true;
    meta.hidden = true;
    actions.hidden = true;
    return;
  }

  title.textContent = project.name;
  // A name too long for the bar is clipped by the CSS, so the whole of it lives
  // on the tooltip -- the same trade `.lane-title` makes in a 160px column.
  title.title = project.name;

  badge.hidden = false;
  badge.innerHTML = "";
  badge.appendChild(projectDot(project));
  // Amendment 18: a done project ended with words says how -- finished, or
  // closed without finishing -- and its words are on the hover. A plain "done"
  // ended before words were asked for. `ready` reads "ready to finish".
  badge.appendChild(element("span", null, stageWord(project)));
  badge.title = (project.end_note ? `${project.end_cause ? `${project.end_cause}: ` : ""}`
      + `${project.end_note}\n\n` : "")
    + "Worked out from the plan and today's date. Only idea, committed"
    + " and done are yours to set.";
  const late = lateMark(project);
  if (late) badge.appendChild(late);

  // An undated project says so rather than printing blanks or half a range --
  // the swimlane title's own rule, and `span_*` is `""` on whichever half is
  // unscheduled, so a half-dated project still reports the half it has.
  const dates = project.span_start && project.span_end
    ? `${longDate(project.span_start)} → ${longDate(project.span_end)}`
    : "no dates yet";
  const facts = [
    project.track || "no track",
    dates,
    `${project.phase_count} phase${project.phase_count === 1 ? "" : "s"}`,
    `${project.total_points} pts`,
  ];
  meta.hidden = false;
  meta.textContent = facts.join(" · ");

  actions.hidden = false;
}

// --- what is past its date --------------------------------------------------

// The bell in the top bar and the panel under it. **A readout, not a
// notification.** Everyone connected sees the same list, it is derived from
// dates already on the plan, and nothing about it is remembered: no dismissal,
// no snooze, no "new since you last looked". Each of those would be a row keyed
// by a person, which is the line non-negotiable 7 draws and the line the sign-in
// gate is built not to cross.
//
// It rides the socket message that already exists rather than adding one. Every
// write announces `changed`, every page re-reads on it, and the count is read
// off that re-read -- so nothing is queued for a page that is shut and the
// connection registry is untouched.

// How often to check whether the date has rolled over under an open page. Once a
// minute is far more often than needed for a thing that happens at midnight, and
// still nothing: it compares two strings and returns.
const CLOCK_TICK_MS = 60000;

async function refreshLate() {
  try {
    const payload = await api("/api/late");
    state.late = {
      groups: payload.groups,
      count: payload.count,
      ready: payload.ready || [],
      readyCount: payload.ready_count || 0,
      asOf: payload.as_of,
    };
  } catch (_) {
    // Not worth a toast, for `reloadCurrentView`'s reason: nobody asked for this
    // read, and the next write -- or the next tab switch -- comes back to it.
    // The bell keeps drawing what it last knew rather than blanking.
    return;
  }
  drawLate();
}

// **Silent when there is nothing to say.** Not a grey bell with a zero on it: a
// plan with nothing past its date and nothing waiting to be closed is the normal
// case, and it should say nothing about itself -- the same argument the offline
// badge beside it makes for being absent while the connection is fine.
//
// Three marks, any one enough to show the bell, and never added together: one
// number for two of them would make one colour mean two kinds of news.
function drawLate() {
  const count = $("late-count");
  const ready = $("ready-count");

  count.hidden = state.late.count === 0;
  ready.hidden = state.late.readyCount === 0;
  count.textContent = String(state.late.count);
  ready.textContent = String(state.late.readyCount);
  syncAlertBell();
  if (!$("alert-panel").hidden) renderAlertPanel();
}

// --- one bell, three tabs -----------------------------------------------------
//
// Which pane the panel is showing. Not in `state`: it is where a menu is parked,
// the same kind of thing as `projectMenu`'s own open flag, and nothing reloads
// because of it.
let alertTab = "task";
// The pane last drawn while the panel stayed open, and null once it closes, so
// opening never slides and only a change of tab does.
let alertTabDrawn = null;

// Left to right in the tab strip. The slide direction is read off this order.
const ALERT_TABS = ["task", "late", "ready"];
const ALERT_LABELS = { task: "Assigned", late: "Late", ready: "To close" };
const ALERT_PANES = { task: "task-panel", late: "late-panel", ready: "ready-panel" };

const taskRinging = () => state.mine.asked
  && ((state.mine.tally.ringing || 0) > 0 || state.mine.tally.total > 0
      || !state.mine.known);
const alertNews = {
  task: taskRinging,
  late: () => state.late.count > 0,
  ready: () => state.late.readyCount > 0,
};
const alertCount = {
  task: () => state.mine.tally.ringing || 0,
  late: () => state.late.count,
  ready: () => state.late.readyCount,
};

// The last tab read while it still has news, else the first with news in tab
// order: a press lands on news, and does not move you off what you were reading.
function alertTabWanted() {
  if (alertNews[alertTab]()) return alertTab;
  return ALERT_TABS.find((tab) => alertNews[tab]()) || alertTab;
}

// The bell is silent when no tab has anything, for the reason it always was: a
// plan where nothing has slipped and a fortnight with nothing against your name
// are the ordinary case, and should say nothing about themselves.
function syncAlertBell() {
  const bell = $("late-alert");
  const ringing = ALERT_TABS.filter((tab) => alertNews[tab]());
  bell.hidden = !ringing.length;
  // Amber, the bell's own colour, says "something slipped". One kind of news
  // wears its own colour; more than one goes grey, since no colour speaks for all.
  const only = ringing.length === 1 ? ringing[0] : "";
  bell.classList.toggle("is-task-only", only === "task");
  bell.classList.toggle("is-ready-only", only === "ready");
  bell.classList.toggle("is-mixed", ringing.length > 1);
  bell.title = ALERT_TABS
    .filter((tab) => alertCount[tab]())
    .map((tab) => `${alertCount[tab]()} ${tab === "ready" ? "to close" : ALERT_LABELS[tab].toLowerCase()}`)
    .join(" · ") || ALERT_LABELS.task;
  if (!ringing.length) closeAlerts();
}

function openAlerts(open, tab) {
  if (tab) alertTab = tab;
  $("alert-panel").hidden = !open;
  $("late-alert").setAttribute("aria-expanded", String(open));
  if (!open) {
    alertTabDrawn = null;
    return;
  }
  // Looking at the list is the thing the ring was asking for, so it stops while
  // the panel is up -- and starts again on the next refresh if the rows are
  // still open. Nothing is stored about having looked.
  keepRinging(false);
  renderAlertPanel();
}

function closeAlerts() {
  openAlerts(false);
}

// The tab strip, its three counts, and whichever pane is showing. Each pane keeps
// its own renderer and its own id -- this only decides which one is drawn.
function renderAlertPanel() {
  const from = alertTabDrawn;
  alertTabDrawn = alertTab;
  for (const tab of ALERT_TABS) {
    const button = $(`alert-tab-${tab}`);
    button.classList.toggle("active", tab === alertTab);
    button.classList.toggle("is-zero", !alertNews[tab]());
    button.textContent = "";
    button.append(element("span", `alert-dot alert-dot-${tab}`),
      element("span", null, ALERT_LABELS[tab]),
      element("span", "alert-tab-count", String(alertCount[tab]())));
    const pane = $(ALERT_PANES[tab]);
    pane.hidden = tab !== alertTab;
    pane.classList.remove("is-entering-right", "is-entering-left");
  }
  if (alertTab === "task") renderTaskPanel();
  else if (alertTab === "late") renderLatePanel();
  else renderReadyPanel();
  slideAlertTab(from);
}

// The thumb slides from the old tab to the new one and the pane enters from that
// side. Nothing moves on opening or on a redraw of the same tab: a refresh is not
// a move. `prefers-reduced-motion` is honoured in the stylesheet.
function slideAlertTab(from) {
  const thumb = $("alert-tab-thumb");
  const place = (tab) => {
    const button = $(`alert-tab-${tab}`);
    thumb.style.width = `${button.offsetWidth}px`;
    thumb.style.transform = `translateX(${button.offsetLeft}px)`;
  };
  const moved = Boolean(from) && from !== alertTab;
  thumb.style.transition = "none";
  place(moved ? from : alertTab);
  void thumb.offsetWidth;   // commit the start position before the transition
  thumb.style.transition = "";
  if (!moved) return;
  place(alertTab);
  const pane = $(ALERT_PANES[alertTab]);
  void pane.offsetWidth;    // restart the animation if this pane played one before
  const forward = ALERT_TABS.indexOf(alertTab) > ALERT_TABS.indexOf(from);
  pane.classList.add(forward ? "is-entering-right" : "is-entering-left");
}

function renderLatePanel() {
  const panel = $("late-panel");
  panel.innerHTML = "";
  if (!state.late.count) {
    panel.appendChild(element("div", "task-empty", "Nothing is past its date."));
    return;
  }
  lateSection(panel, "Past their date", "pill-warn", state.late.count,
    state.late.groups, lateRow);
  panel.appendChild(element("div", "late-foot",
    "A row leaves when the date moves or the work closes. Nothing here is"
    + " dismissed or marked read."));
}

// Its own tab rather than a section under Late: a finished phase is not late,
// and sharing a tab put it in the late count.
function renderReadyPanel() {
  const panel = $("ready-panel");
  panel.innerHTML = "";
  if (!state.late.readyCount) {
    panel.appendChild(element("div", "task-empty", "No phase is waiting to be closed."));
    return;
  }
  lateSection(panel, "Ready to close", "pill-ready", state.late.readyCount,
    state.late.ready, readyRow);
  panel.appendChild(element("div", "late-foot",
    "A row leaves when the phase is marked done. Nothing here is dismissed or"
    + " marked read."));
}

// One heading and its project groups. Both sections share this so a group header
// -- the dot, the name, the milestone tally behind it -- has one spelling; only
// the row inside differs, which is the only place the two lists disagree.
function lateSection(panel, title, pillClass, count, groups, drawRow) {
  const head = element("div", "late-head");
  head.appendChild(element("span", "late-title", title));
  head.appendChild(element("span", `pill ${pillClass}`, String(count)));
  head.appendChild(element("span", "spacer"));
  head.appendChild(element("span", "late-asof", `as of ${state.late.asOf}`));
  panel.appendChild(head);

  for (const group of groups) {
    const block = element("div", "late-group");

    const heading = element("div", "late-project");
    if (group.derived_stage) heading.appendChild(projectDot(group));
    heading.appendChild(element("span", null, group.name));
    block.appendChild(heading);

    for (const item of group.items) block.appendChild(drawRow(item, group));
    panel.appendChild(block);
  }
}

// A row is a way back to the project it is about -- the same move `.lane-title`
// makes on the portfolio. It reads; nothing here writes.
function lateRow(item, group) {
  const row = element("button", "late-row");
  row.type = "button";
  row.appendChild(ruleChip(item.rule));
  row.appendChild(element("span", "late-message", item.message));
  row.appendChild(element("span", "late-days", agoText(item.days_late)));
  row.title = `Open ${group.name}.`;
  row.onclick = () => {
    closeLate();
    openProject(group.project_id);
  };
  return row;
}

// The one row in this panel that writes, and it writes only what you clicked:
// this phase, to `done`. It carries no rule chip because it is not a rule --
// nothing derives from the tick, and this button is the person rule 4 requires.
// The name is still a way back to the project, as on an overdue row.
function readyRow(item, group) {
  const row = element("div", "late-row late-row-ready");

  const open = element("button", "late-message late-message-link", item.message);
  open.type = "button";
  open.title = `Open ${group.name}.`;
  open.onclick = () => {
    closeLate();
    openProject(group.project_id);
  };
  row.appendChild(open);

  const close = element("button", "late-close-btn", "Mark done");
  close.type = "button";
  close.title = `Set '${item.name}' to done. Nothing else changes.`;
  close.onclick = async () => {
    close.disabled = true;
    await closePhase(item.phase_id, item.name);
  };
  row.appendChild(close);
  return row;
}

// Marking a phase done, from wherever it was asked for -- the bell, a row chip
// or the toast that follows a tick. One write, no `expect`: it is a status
// somebody set out loud, and the reload puts the answer on screen either way.
//
// The undo is the whole reason a misclick is cheap. `in_progress` rather than
// whatever it was before, because the button is only ever offered on a phase
// with every deliverable ticked, and that is where such a phase was standing.
async function closePhase(phaseId, name) {
  try {
    await api(`/api/phases/${phaseId}`, {
      method: "PUT",
      body: JSON.stringify({ status: "done" }),
    });
  } catch (failure) {
    reportStaleWrite(failure);
    return;
  }
  showToast(`'${name}' marked done.`, async () => {
    await api(`/api/phases/${phaseId}`, {
      method: "PUT",
      body: JSON.stringify({ status: "in_progress" }),
    });
    await afterPhaseClose();
  }, { undoTitle: `Put '${name}' back to in progress` });
  await afterPhaseClose();
}

// The two reads a status write invalidates. `loadPlan` guards itself on there
// being an open project, which matters here in a way it does not for `savePhase`:
// the bell reaches every project, so closing a phase from it does not mean that
// project is the one on screen -- or that any is.
async function afterPhaseClose() {
  await loadPlan();
  await refreshLate();
}

function agoText(days) {
  if (days === 1) return "1 day";
  return `${days} days`;
}

// Kept as names of their own because the rows inside both panes call them to get
// out of the way after a jump.
function closeLate() {
  closeAlerts();
}

// Nothing writes at midnight, so no message arrives to say the date moved and
// every other read on this page is triggered by one. This is the one thing on
// the page that goes stale by sitting still.
function watchTheClock() {
  setInterval(() => {
    if (state.late.asOf && state.late.asOf !== todayISO()) refreshLate();
  }, CLOCK_TICK_MS);
}

// --- what the sprint files hand to you --------------------------------------

// The second bell. **A readout, exactly as the one beside it is**: it scans the
// sprint files every time it is asked and remembers nothing, so it rings while a
// row naming you is not Done and goes quiet when it is. No dismissal, no snooze,
// no "new since you last looked" -- each of those is the app remembering who was
// looking, which is the line non-negotiable 7 draws. See PROMPT.md amendment 6.
//
// Not folded into `/api/late` on purpose: that one is cached against
// `roadmapRevision`, and a sprint save does not touch the roadmap, so the two
// cannot share a trigger without one of them being wrong.

// The ring is a nudge, not an alarm: a short shake, then a long wait. Twenty
// seconds is often enough to catch the eye of somebody looking elsewhere on the
// page and rare enough not to be the thing they end up looking at.
const RING_EVERY_MS = 20000;
const RING_FOR_MS = 900;

let ringTimer = null;

async function refreshMine() {
  try {
    const payload = await api("/api/mine");
    state.mine.who = payload.handle || payload.asked_for || "";
    state.mine.known = Boolean(payload.known);
    state.mine.rows = payload.rows || [];
    state.mine.tally = payload.tally || { ringing: 0, total: 0 };
    // One bell for both halves now, and `drawLate` can reach it first. Without
    // this the Assigned mark would draw off `known: false` -- the "we have never
    // seen you" state -- before the scan has actually answered.
    state.mine.asked = true;
  } catch (_) {
    // `refreshLate`'s reason: nobody asked for this read, the bell keeps drawing
    // what it last knew rather than blanking, and the next write comes back to it.
    return;
  }
  // The Everyone list is the same scan from the other end, so a change to one is
  // a change to both. Re-read only if it has already been opened once.
  if (state.mine.loadedWorkload) await refreshWorkload();
  drawMine();
}

async function refreshWorkload() {
  try {
    const payload = await api("/api/workload");
    state.mine.groups = payload.groups || [];
    state.mine.loadedWorkload = true;
  } catch (_) {
    return;
  }
}

// Silent when there is nothing to say, for the reason `drawLate` is: a fortnight
// with nothing open against your name is the ordinary case and should not
// announce itself. One count, not two -- open and blocked both ring, and the
// difference between them is drawn in the panel where there is room to say it.
function drawMine() {
  const count = $("task-count");
  const ringing = state.mine.tally.ringing || 0;
  // Somebody the directory has never seen has no rows to be missing, and a mark
  // that stayed hidden would look identical to having nothing to do. The pane
  // explains it; the tab has to be there to be opened.
  count.hidden = ringing === 0;
  count.textContent = String(ringing);

  keepRinging(ringing > 0);
  syncAlertBell();
  if (!$("alert-panel").hidden) renderAlertPanel();
}

// The animation is added and taken off again rather than left running: a bell
// that shakes forever is a bell people stop seeing. Nothing is stored about
// whether you have watched it -- the interval restarts with the page.
//
// The class sets `animation` and never `display`, which is the trap `css_check`
// exists for: a class setting `display` on an element toggled with the `hidden`
// attribute outranks the UA sheet and the element never hides.
function keepRinging(on) {
  if (ringTimer) {
    clearInterval(ringTimer);
    ringTimer = null;
  }
  const bell = $("late-alert");
  if (!on) {
    bell.classList.remove("is-ringing");
    return;
  }
  const shake = () => {
    bell.classList.add("is-ringing");
    setTimeout(() => bell.classList.remove("is-ringing"), RING_FOR_MS);
  };
  shake();
  ringTimer = setInterval(shake, RING_EVERY_MS);
}

function renderTaskPanel() {
  const panel = $("task-panel");
  // A rebuild arrives from more than the card's own write -- a roadmap
  // announcement after a deliverable tick redraws this too -- so the caret is
  // carried across every one of them, not only the redraw the card asked for.
  const held = document.activeElement && document.activeElement.dataset
    && document.activeElement.dataset.taskFocus;
  panel.innerHTML = "";
  try {
    drawTaskPanel(panel);
  } finally {
    const twin = held
      && panel.querySelector(`[data-task-focus="${CSS.escape(held)}"]`);
    if (twin && !twin.disabled) twin.focus({ preventScroll: true });
  }
}

function drawTaskPanel(panel) {

  // Mine and Everyone are a filter on the heading, not a second row of tabs
  // inside the first.
  const everyone = state.mine.tab === "everyone";
  const head = element("div", "late-head");
  head.appendChild(element("span", "late-title", everyone ? "Assigned, everyone"
    : `Assigned to ${state.mine.who ? `@${state.mine.who}` : "you"}`));
  head.appendChild(element("span", "spacer"));
  const filter = element("span", "task-filter");
  filter.append(taskTab("mine", "Mine"), taskTab("everyone", "Everyone"));
  head.appendChild(filter);
  panel.appendChild(head);

  if (everyone) renderWorkload(panel);
  else renderMyRows(panel);
}

function taskTab(name, label) {
  const tab = element("button", "task-tab", label);
  tab.type = "button";
  tab.classList.toggle("active", state.mine.tab === name);
  tab.onclick = async () => {
    state.mine.tab = name;
    if (name === "everyone" && !state.mine.loadedWorkload) await refreshWorkload();
    renderTaskPanel();
  };
  return tab;
}

function renderMyRows(panel) {
  if (!state.mine.known) {
    panel.appendChild(element("div", "task-empty",
      state.mine.who
        ? `The directory has no @${state.mine.who} yet. It fills in from the`
          + " sign-in allowlist and from people signing in."
        : "Nobody is signed in, so there is no name to match rows against."));
    return;
  }
  if (!state.mine.rows.length) {
    panel.appendChild(element("div", "task-empty",
      "Nothing in the sprint files has your name on it."));
    return;
  }
  for (const row of taskOrder(state.mine.rows)) panel.appendChild(taskRow(row));
  panel.appendChild(element("div", "late-foot",
    "A row leaves when its Status cell says Done. Nothing here is dismissed or"
    + " marked read, and everybody sees the same lists."));
}

function renderWorkload(panel) {
  const groups = state.mine.groups.filter((group) => group.tally.total > 0);
  const idle = state.mine.groups.filter((group) => group.tally.total === 0);

  if (!groups.length && !idle.length) {
    panel.appendChild(element("div", "task-empty",
      "The directory is empty. It fills in from the sign-in allowlist and from"
      + " people signing in."));
    return;
  }

  for (const group of groups) {
    const block = element("div", "late-group");
    const heading = element("div", "late-project");
    heading.appendChild(element("span", "task-who",
      group.display_name || `@${group.handle}`));
    heading.appendChild(element("span", "spacer"));
    heading.appendChild(element("span", "pill pill-warn", String(group.tally.ringing)));
    block.appendChild(heading);
    for (const row of taskOrder(group.rows)) block.appendChild(taskRow(row));
    panel.appendChild(block);
  }

  if (idle.length) {
    // Named rather than left out: "Bernard has nothing this fortnight" is the
    // answer somebody is looking for, and an absent row reads as Bernard not
    // existing.
    panel.appendChild(element("div", "task-empty",
      `Nothing against ${idle.map((group) => `@${group.handle}`).join(", ")}.`));
  }
  panel.appendChild(element("div", "late-foot",
    "Read from the sprint files every time. Nothing is stored, and this page is"
    + " the same for whoever opens it."));
}

// Blocked first, then open, then done: the order to look at them in. Within a
// state, the newest sprint first -- what somebody is carrying now.
const TASK_STATE_ORDER = { blocked: 0, open: 1, done: 2 };

function taskOrder(rows) {
  return [...rows].sort((one, two) =>
    (TASK_STATE_ORDER[one.state] ?? 1) - (TASK_STATE_ORDER[two.state] ?? 1)
    || two.sprint - one.sprint);
}

// How many subtask lines a card lists before folding the rest into a count.
const TASK_CARD_LINES = 5;
const TASK_LINE_TODO = /^\s*(?:[-*+]\s+\[([ xX])\]|([☐☑]))\s*(.*)$/u;
const TASK_LINE_BULLET = /^\s*[-*+]\s+(.*)$/;

// A Task cell split for the card: first line is the title, the rest its lines.
// A table cell spells its line breaks `<br>`; a list line has none.
function taskCellParts(text) {
  const lines = String(text || "").split(/<br\s*\/?>|\n/i)
    .filter((line) => line.trim());
  const title = (lines.shift() || "").trim().replace(/^\*\*(.+)\*\*$/, "$1");
  const items = lines.map((line) => {
    const todo = TASK_LINE_TODO.exec(line);
    if (todo) {
      return { kind: "todo", done: todo[2] ? todo[2] === "☑" : todo[1] !== " ",
        text: todo[3] };
    }
    const bullet = TASK_LINE_BULLET.exec(line);
    return { kind: bullet ? "group" : "note", text: bullet ? bullet[1] : line.trim() };
  });
  return { title, items };
}

// One line of card text, through the cell's own inline renderer so bold, code,
// links and deliverable chips draw as they do in the sprint file.
function taskCardText(className, text) {
  const node = element("span", className);
  renderCellInline(node, text);
  return node;
}

// A row is a way into the sprint file it came from, and -- for a table row --
// the place to tick its subtasks and say it is done without opening that file.
// Every write is the ordinary cell write the editor makes, quoting the cell as
// the scan read it, so the markdown stays the one record and a card that went
// stale is refused rather than merged. A list line carries no cell address and
// stays read-only.
//
// The card opens the file only from its "Open in sprint" button: a tick landing
// a page away from where it was made would be the four steps this replaces.
function taskRow(row) {
  const card = element("div", `task-card is-${row.state}`);
  const writable = taskRowWritable(row);
  const open = async () => {
    closeTask();
    await openSprintFromTask(row.sprint);
    revealTaskRow(row);
  };

  const head = element("div", "task-card-head");
  head.appendChild(element("span", `pill task-pill task-${row.state}`, row.state));
  if (row.role) head.appendChild(element("span", "task-card-role", row.role.toUpperCase()));
  head.appendChild(element("span", "spacer"));
  head.appendChild(element("span", "task-card-where", `Sprint ${row.sprint}`));
  card.appendChild(head);

  const { title, items } = taskCellParts(row.task);
  card.appendChild(taskCardText("task-card-title", title || "(unnamed)"));

  const todos = items.filter((item) => item.kind === "todo");
  const allTicked = todos.length > 0 && todos.every((item) => item.done);
  if (todos.length) {
    const done = todos.filter((item) => item.done).length;
    const progress = element("div", "task-card-progress");
    const bar = element("span", "task-card-bar");
    const fill = element("span", "task-card-fill");
    fill.style.width = `${Math.round((done / todos.length) * 100)}%`;
    bar.appendChild(fill);
    progress.append(bar, element("span", "task-card-count",
      `${done}/${todos.length} subtask${todos.length === 1 ? "" : "s"}`));
    card.appendChild(progress);
  }

  // A finished row folds to its title: the subtasks are still in the file, and
  // a done card is what the fortnight did rather than what is left to do.
  const undo = taskUndoFor(row);
  if (items.length && row.state !== "done") {
    const list = element("div", "task-card-lines");
    let todoAt = -1;
    for (const item of items.slice(0, TASK_CARD_LINES)) {
      if (item.kind === "todo") todoAt += 1;
      list.appendChild(item.kind === "todo" && writable
        ? taskCheckLine(row, item, todoAt)
        : taskReadLine(item));
    }
    if (items.length > TASK_CARD_LINES) {
      list.appendChild(element("div", "task-card-more",
        `+${items.length - TASK_CARD_LINES} more — open the sprint file to see them`));
    }
    card.appendChild(list);
  }

  const meta = element("div", "task-card-meta");
  if (row.priority) meta.appendChild(element("span", "task-card-chip", row.priority));
  if (row.points) meta.appendChild(element("span", "task-card-chip", `${row.points} SP`));
  for (const other of row.others || []) {
    const chip = element("span", "task-card-chip task-card-person");
    chip.append(element("span", "task-card-person-role", other.role), ` @${other.handle}`);
    meta.appendChild(chip);
  }
  if (meta.childNodes.length && row.state !== "done") card.appendChild(meta);

  if (row.status && row.state !== "done" && !undo) {
    card.appendChild(element("div", "task-card-status", row.status));
  }

  // The offer, and only an offer: Status is written when somebody presses it,
  // never inferred from the boxes. Nothing remembers a "not yet" -- that would be
  // a row keyed by a person -- so it simply stays while every box is ticked.
  if (writable && row.status_col >= 0 && allTicked && row.state !== "done") {
    const offer = element("div", "task-card-offer");
    offer.appendChild(element("span", "task-card-offer-text",
      "All ticked. Mark the task Done?"));
    const mark = element("button", "task-card-mark", "Mark Done");
    mark.type = "button";
    mark.dataset.taskFocus = `${taskRowKey(row)}:mark`;
    mark.title = `Writes "Done" into this row's Status cell in ${row.file}.`;
    mark.onclick = () => markTaskDone(row, mark);
    offer.appendChild(mark);
    card.appendChild(offer);
  }

  const foot = element("div", "task-card-foot");
  const go = element("button", "task-card-open", "Open in sprint ↗");
  go.type = "button";
  go.title = `Open ${row.file}${row.section ? ` — ${row.section}` : ""}.`;
  go.onclick = open;
  foot.appendChild(go);
  foot.appendChild(element("span", "spacer"));
  if (undo) {
    foot.appendChild(element("span", "task-card-saved", `Status set to ${undo.text}`));
    const back = element("button", "task-card-undo", "Undo");
    back.type = "button";
    back.dataset.taskFocus = `${taskRowKey(row)}:undo`;
    back.title = `Put the Status cell back to "${undo.was || "(empty)"}".`;
    back.onclick = () => undoTaskStatus(row, undo, back);
    foot.appendChild(back);
  } else if (state.mine.saved === taskRowKey(row)) {
    foot.appendChild(element("span", "task-card-saved", "saved"));
  }
  card.appendChild(foot);
  return card;
}

function taskReadLine(item) {
  const line = element("div", `task-card-line is-${item.kind}`);
  if (item.kind === "todo") {
    line.classList.toggle("is-done", item.done);
    line.appendChild(element("span", "task-card-box", item.done ? "☑" : "☐"));
  }
  line.appendChild(taskCardText("task-card-line-text", item.text));
  return line;
}

// A real checkbox. A line naming a deliverable or checkpoint ticks that, the
// same write a Sprint-tab tick makes, and the marker in every file follows; any
// other line is a cell write of the Task cell with one box flipped.
function taskCheckLine(row, item, todoAt) {
  const line = element("label", "task-card-line is-todo is-live");
  line.classList.toggle("is-done", item.done);
  const box = element("input", "task-card-check");
  box.type = "checkbox";
  box.checked = item.done;
  box.dataset.taskFocus = `${taskRowKey(row)}:${todoAt}`;
  box.onchange = () => tickTaskLine(row, item, todoAt, box);
  line.appendChild(box);
  // A reference is drawn as a chip at the end rather than as its markdown: the
  // box in front of it is that deliverable's tick, and the chip says whose.
  const ref = DELIVERABLE_REF.exec(item.text);
  const words = ref ? item.text.replace(ref[0], "").replace(/\s{2,}/g, " ").trim() : item.text;
  line.appendChild(taskCardText("task-card-line-text", words));
  if (ref) {
    const kind = ref[1] || "D";
    const chip = element("span", "task-card-ref", `${kind}-${ref[2] || ref[3]}`);
    chip.title = kind === "M"
      ? "A checkpoint. This box is the same tick as the Project tab's."
      : "A deliverable. This box is the same tick as the Project tab's.";
    line.appendChild(chip);
  }
  return line;
}

// What a card needs to write: a table it can name and the cell the task is in.
function taskRowWritable(row) {
  return Array.isArray(row.head) && row.row !== null && row.row !== undefined
    && row.task_col >= 0;
}

function taskRowKey(row) {
  return `${row.sprint}:${row.block}:${row.row}`;
}

function taskUndoFor(row) {
  const undo = state.mine.undo;
  return undo && undo.key === taskRowKey(row) ? undo : null;
}

// The Task cell with its `index`-th checkbox line flipped, every other byte as
// it was. Counted the way `taskCellParts` counts -- the first non-empty line is
// the title and never a box -- so the index a card drew is the line it writes.
function toggleTaskTodo(text, index) {
  const parts = String(text || "").split(/(<br\s*\/?>|\n)/i);
  let seenTitle = false;
  let todoAt = -1;
  for (let at = 0; at < parts.length; at += 2) {
    if (!parts[at].trim()) continue;
    if (!seenTitle) {
      seenTitle = true;
      continue;
    }
    if (!TASK_LINE_TODO.test(parts[at])) continue;
    todoAt += 1;
    if (todoAt !== index) continue;
    parts[at] = parts[at]
      .replace(/\[([ xX])\]/, (_, mark) => (mark === " " ? "[x]" : "[ ]"))
      .replace(/[☐☑]/u, (glyph) => (glyph === "☐" ? "☑" : "☐"));
    return parts.join("");
  }
  return null;
}

// The one cell write every card action goes through.
async function writeTaskCells(row, cells) {
  const open = state.sprint && state.sprint.number;
  if (open === row.sprint && sprintHasUnsavedWork()) {
    throw new Error(`${row.file} is open with unsaved typing. Let it save, then tick here.`);
  }
  await api(`/api/sprints/${row.sprint}/cells`, {
    method: "PATCH",
    body: JSON.stringify({
      at: row.block,
      head: row.head,
      cells: cells.map((cell) => ({ r: row.row, ...cell })),
    }),
  });
  // `pushMarks`'s reason: the open file's mtime moved under it, and its next
  // autosave would be refused as a conflict.
  if (open === row.sprint) {
    await loadSprintFile(open);
    renderSprintView();
  }
}

async function tickTaskLine(row, item, todoAt, box) {
  const done = box.checked;
  const ref = DELIVERABLE_REF.exec(item.text);
  box.disabled = true;
  try {
    if (ref) {
      const kind = ref[1] || "D";
      const id = Number(ref[2] || ref[3]);
      await api(kind === "M" ? `/api/milestones/${id}` : `/api/deliverables/${id}`, {
        method: "PUT",
        body: JSON.stringify(kind === "M" ? { achieved: done } : { done }),
      });
      await pushMarks(kind, id, done);
    } else {
      const text = toggleTaskTodo(row.task, todoAt);
      if (text === null) throw new Error("That line is not in the cell any more.");
      await writeTaskCells(row, [{ c: row.task_col, expect: row.task, text }]);
    }
    state.mine.saved = taskRowKey(row);
    state.mine.undo = null;
  } catch (failure) {
    box.checked = !done;
    showToast(taskWriteFailure(failure));
  }
  await refreshTaskCard(box.dataset.taskFocus);
}

async function markTaskDone(row, button) {
  button.disabled = true;
  try {
    await writeTaskCells(row, [{ c: row.status_col, expect: row.status, text: "Done" }]);
    state.mine.undo = { key: taskRowKey(row), was: row.status, text: "Done" };
    state.mine.saved = "";
  } catch (failure) {
    showToast(taskWriteFailure(failure));
  }
  await refreshTaskCard(`${taskRowKey(row)}:undo`);
}

async function undoTaskStatus(row, undo, button) {
  button.disabled = true;
  try {
    await writeTaskCells(row, [{ c: row.status_col, expect: row.status, text: undo.was }]);
  } catch (failure) {
    showToast(taskWriteFailure(failure));
  }
  state.mine.undo = null;
  await refreshTaskCard(`${taskRowKey(row)}:mark`);
}

function taskWriteFailure(failure) {
  return failure.status === 409
    ? "Somebody changed that row since it was read. The card has been refreshed — try again."
    : `Not saved: ${failure.message}`;
}

// Re-read and redraw, then put the caret back where it was. The panel is rebuilt
// from scratch, so without this a Tab-and-Space run across the boxes would drop
// to the page body after every tick.
async function refreshTaskCard(focusKey) {
  await refreshMine();
  const target = focusKey
    && document.querySelector(`[data-task-focus="${CSS.escape(focusKey)}"]`);
  if (target && !target.disabled) target.focus();
}

// The Sprint tab, on the file the row came from. A tab switch rather than a
// jump inside the document: the row names a section, not a block index, and
// guessing at one would land the caret somewhere nobody asked for.
async function openSprintFromTask(number) {
  state.view = "sprint";
  await refreshView();
  if (state.sprint && state.sprint.number !== number) await loadSprintFile(number);
}

// The card's row, once the file has drawn. A list line is found only as its
// block, because the editor stamps blocks and table cells but not lines. A miss
// -- the file changed since the scan -- lands on the file with nothing flashed.
//
// Looked for again if the row it flashed is gone: a freshly opened file is
// redrawn when its links and scope land, which replaces every row in it.
function revealTaskRow(row, tries = 4) {
  if (row.block === undefined || row.block === null) return;
  const scope = `${sprintPresenceScope()}:${row.block}`;
  const field = row.row === null || row.row === undefined
    ? scope : `${scope}:cell:${row.row}:0`;
  const node = document.querySelector(`[data-presence="${CSS.escape(field)}"]`);
  if (!node) {
    if (tries > 1) setTimeout(() => revealTaskRow(row, tries - 1), 300);
    return;
  }
  const holder = node.closest("tr, .sprint-row") || node;
  holder.scrollIntoView({ block: "center", behavior: "smooth" });
  flashArrival(holder);
  if (tries > 1) {
    setTimeout(() => { if (!holder.isConnected) revealTaskRow(row, tries - 1); }, 300);
  }
}

function closeTask() {
  closeAlerts();
}

async function refreshView() {
  const isProject = state.view === "project";
  const isPortfolio = state.view === "portfolio";
  const isMap = state.view === "map";
  const isSprint = state.view === "sprint";
  // Nothing about the roadmap either, and one step further out: these are
  // somebody else's repositories. The tab is unreachable unless the deployment
  // switched the feature on, so this is false on most of them.
  const isIssues = state.view === "issues";
  const isReview = state.view === "review";
  // The map is still worth showing with nothing planned -- it is where the
  // first future direction gets captured. So is the sprint tab: its files are
  // on disk and have nothing to do with whether a project exists.
  const noProjects = state.projects.length === 0;

  $("empty-state").hidden = !(isProject && noProjects);
  $("workspace").hidden = !isProject || noProjects;
  $("portfolio-view").hidden = !isPortfolio;
  $("map-view").hidden = !isMap;
  $("sprint-view").hidden = !isSprint;
  $("issues-view").hidden = !isIssues;
  $("review-view").hidden = !isReview;
  $("tab-project").classList.toggle("active", isProject);
  $("tab-portfolio").classList.toggle("active", isPortfolio);
  $("tab-map").classList.toggle("active", isMap);
  $("tab-sprint").classList.toggle("active", isSprint);
  $("tab-issues").classList.toggle("active", isIssues);

  if (isProject) {
    if (!noProjects) await loadPlan();
  } else if (isReview) {
    await loadReview();
  } else if (isIssues) {
    // Read on every visit, because there is nothing stored to go stale: what is
    // on screen is what the hosts said when this tab was last opened.
    await loadIssues();
  } else if (isPortfolio) {
    await loadPortfolio();
  } else if (isSprint) {
    // The `@` picker's vocabulary, read beside the files it is typed into. Not
    // awaited with them: a menu that has not loaded yet simply offers nothing,
    // and the next keystroke opens it.
    loadPeople();
    loadSprintStatuses();
    await loadSprints();
  } else {
    await loadGraph();
  }
  // The sidebar's mark is about which tab is open as much as which project, so a
  // tab switch has to redraw it -- nothing else on this path does when the load
  // was not `loadProjectList`.
  renderProjectList();
  // After the load, not before: on the Project tab the bar reads `state.plan`,
  // which is what the load fetches. `renderProjectView` calls it too, so an edit
  // retags the bar without a tab switch.
  renderTopbar();
  // Not awaited: the bell is about every project and this tab switch is about
  // one, so nothing on screen is waiting for the answer. It draws itself when it
  // arrives.
  refreshLate();
  // The task bell, for the same reason and on the same terms. It scans files
  // rather than rows, so it is not tied to `roadmapRevision` and re-reads here.
  refreshMine();
  // A render rebuilds the tables, so the badges drawn on the old nodes went with
  // them. Redraw from the roll this page already holds, and say where this page
  // is now looking -- a tab switch moves you as surely as a click does.
  drawPresence();
  announceHere();
  // Every tab switch and every project opened lands here, so this is the one
  // place that has to remember. The sprint file has its own call in
  // `loadSprintFile`, because switching files never comes back through here.
  saveSession();
  syncHash();
}

// `held`, from a live refresh only, is asked once both reads are back and before
// anything is kept: true means a box has the caret, so nothing is kept or drawn
// and this answers false. The plan stays the one on screen, which is what a save
// from that box must still expect.
async function loadPlan(held) {
  if (!state.currentProjectId) return;
  // Before the render, because the deliverable list draws the badge from it. Read
  // on every plan load rather than cached: the references it counts are typed
  // into markdown, and nothing about a roadmap edit says when that happened.
  const [plan, links] = await Promise.all([
    api(`/api/projects/${state.currentProjectId}`), readDeliverableSprints()]);
  if (held && held()) return false;
  state.plan = plan;
  state.plan.phases = state.plan.phases.filter((phase) => !isPendingDelete("phase", phase.id));
  state.settings = state.plan.settings;
  state.deliverableSprints.byId = links;
  // Opening a project frames the chart on that project's dates. Once per
  // selection, not once per load: every edit lands here, and refitting on each
  // one would drag the viewport back while you were paging it. `Fit` in the
  // window bar is how you ask for it again after moving dates around. Marked
  // even when there was nothing to fit, so an undated project is not refitted
  // out from under you the moment its first phase gets a date.
  if (state.windowFittedTo !== state.plan.project.id) {
    fitProjectWindow();
    state.windowFittedTo = state.plan.project.id;
  }
  // The shift offer is re-asked on every load, not only after the save that
  // opened it: somebody else moving a date under an open offer changes what it
  // should list. Before the render, because the table draws its preview lines.
  await refreshShiftOffer();
  renderProjectView();
  // **Here and not in `refreshView`, because every edit lands here.** `savePhase`
  // and its siblings end with `loadPlan()` and never touch `refreshView`, so a
  // read hung off the tab switch drew the tips once and then never again -- you
  // could edit a field and hover it and get nothing, which is exactly what
  // happened. The write that just landed is the one that changed the answer.
  loadBlame();
  // Naming a deliverable, setting a date or ticking the last milestone all
  // change the badge on the project you are looking at, and every edit lands
  // here. Re-reading the list is one localhost query, and it keeps the ladder
  // in `project_stage` instead of growing a second copy of it in JS.
  await loadProjectList();
}

// `held` as `loadPlan` takes it: asked after the reads, before anything is kept.
async function loadPortfolio(held) {
  const portfolio = await api("/api/portfolio");
  // Dragging a bar moves work into or out of the open fortnight, so the slice
  // is re-read with it. The drawer still writes nothing -- it is the chart's
  // edit that invalidated what it was showing.
  const start = state.fortnight.start;
  // Re-asked with the day that was picked, not the Monday it snapped to, so
  // the slice comes back reporting the same pair of dates it did when it was
  // opened -- the heading's "snapped back from" line is read off that pair.
  const slice = start ? await api(`/api/fortnight?start=${
    encodeURIComponent(state.fortnight.planFrom || start)}`) : null;
  if (held && held()) return false;
  state.portfolio = portfolio;
  if (start) state.fortnight.slice = slice;
  renderPortfolio();
}

async function loadGraph(held) {
  const graph = await api("/api/graph");
  if (held && held()) return false;
  state.graph = graph;
  const gone = (id) => isPendingDelete("project", id);
  state.graph.projects = state.graph.projects.filter((project) => !gone(project.id));
  state.graph.dependencies = state.graph.dependencies.filter((link) =>
    !gone(link.predecessor_project_id) && !gone(link.successor_project_id));
  renderMap();
  renderDirections();
}

// --- project view -----------------------------------------------------------

// A phase is scheduled once it has a real start date. Everything else is still
// just an estimate, and the server reports both dates as "" for those.
const isScheduled = (phase) => Boolean(phase.start_date && phase.end_date);

function renderProjectView() {
  // Every field below is rebuilt, so the one the caret is in is replaced by a
  // twin that is not focused. Tab from Weeks to Points saves Weeks, the save
  // redraws, and the caret would land on the page body. Remember the field by its
  // presence key (or, for a control with none, its focus key) and put the caret back.
  const held = heldField();
  renderTopbar();
  renderProjectFields();
  renderSettingsFields();
  renderWarnings();
  renderRoad();
  renderUnscheduled();
  renderTimeline();
  renderShiftOffer();
  renderCloseOffer();
  // Checkpoints are rows in the phase table now, so `renderPhases` draws both
  // kinds and there is no milestone render of its own to call.
  renderPhases();
  renderDependencies();
  // Every row above was just rebuilt, and a rebuilt input is an unheld one. The
  // roll this page is already holding is redrawn onto it rather than waited for:
  // otherwise a write landing anywhere in the plan quietly unlocks every field
  // somebody else is in, until the next time anyone moves their caret.
  drawPresence();
  // The blame tips on the same terms and for the same reason -- the hints went
  // with the boxes they were on. Drawn from what this page already holds rather
  // than re-read, so panning the window costs nothing: `loadPlan` is what asks
  // the server again, because a write is what changes the answer.
  drawBlame();
  drawNewHint();
  restoreHeldField(held);
}

function heldField() {
  const node = document.activeElement;
  const key = node && node.dataset && (node.dataset.presence || node.dataset.focusKey);
  if (!key) return null;
  const caret = typeof node.selectionStart === "number"
    ? { start: node.selectionStart, end: node.selectionEnd } : null;
  return { key, node, caret };
}

function restoreHeldField(held) {
  if (!held || held.node.isConnected) return;
  const name = CSS.escape(held.key);
  const twin = document.querySelector(`[data-presence="${name}"], [data-focus-key="${name}"]`);
  if (!twin || twin.disabled) return;
  twin.focus({ preventScroll: true });
  if (held.caret && typeof twin.setSelectionRange === "function") {
    try {
      twin.setSelectionRange(held.caret.start, held.caret.end);
    } catch (_) { /* number and date inputs have no caret to set */ }
  }
}

function renderUnscheduled() {
  const pending = state.plan.phases.filter((phase) => !isScheduled(phase));
  const section = $("unscheduled-section");
  const list = $("unscheduled-list");

  section.hidden = pending.length === 0;
  $("unscheduled-count").textContent = pending.length;
  list.innerHTML = "";

  for (const phase of pending) {
    const item = element("li");
    item.appendChild(element("span", "unscheduled-name", phase.name));
    item.appendChild(element("span", "muted",
      `${phase.duration_weeks}w · ${phase.effort_points} pts`));
    list.appendChild(item);
  }
}

// --- the Goal, drawn from the project template ------------------------------
//
// PROMPT.md amendment 13. The template is markdown: each `## ` heading is a box,
// and the text under it is that box's hint. The goal is still **one stored
// string** -- the boxes are written back into it as `## Heading` sections, the
// way a Forgejo issue form writes markdown -- so export, change history, the
// 409 and presence all keep working on one field. Nothing here is required and
// nothing derives from the result.
//
// Pure functions first, so `node` can check them without a page.

// `## Heading` and nothing deeper: a `###` inside a box is the writer's own.
const GOAL_HEADING = /^##(?!#)[ \t]+(.+?)[ \t]*$/;

// The template's boxes, in order: `{ label, hint }`. Text before the first
// heading is the template's own commentary and draws nothing.
function templateSections(text) {
  const sections = [];
  for (const line of String(text || "").split(/\r?\n/)) {
    const heading = GOAL_HEADING.exec(line);
    if (heading) sections.push({ label: heading[1], hint: [] });
    else if (sections.length) sections[sections.length - 1].hint.push(line);
  }
  return sections.map(({ label, hint }) => ({
    label, hint: hint.join(" ").replace(/\s+/g, " ").trim(),
  }));
}

// A stored goal split the same way: whatever sits above the first heading --
// every goal written before the template -- is `earlier`. A heading with
// nothing under it is still a section, so writing the goal back keeps it.
function goalSections(text) {
  const earlier = [];
  const sections = [];
  for (const line of String(text || "").split(/\r?\n/)) {
    const heading = GOAL_HEADING.exec(line);
    if (heading) sections.push({ label: heading[1], lines: [] });
    else (sections.length ? sections[sections.length - 1].lines : earlier).push(line);
  }
  return {
    earlier: earlier.join("\n").trim(),
    sections: sections.map(({ label, lines }) => ({ label, body: lines.join("\n").trim() })),
  };
}

const goalLabelKey = (label) => label.trim().toLowerCase();

// The boxes to draw for one goal under one template. A template with no headings
// is the old single box, holding the goal whole. Otherwise: the text above any
// heading first, as "Earlier goal"; then one box per template heading, matched
// by name; then any heading the goal has and the template does not, with its
// text. **Nothing is moved, renamed or split on anybody's behalf** -- a box the
// template no longer asks for stays until someone empties it. A box matched to a
// template heading keeps the stored spelling (`heading`) for writing back, so
// `## goal` is not quietly rewritten as `## Goal`; a foreign heading with nothing
// under it is `kept` -- not drawn, since there is nothing to read, but written
// back as it was.
function goalBoxes(templateText, goalText) {
  const template = templateSections(templateText);
  if (!template.length) {
    return [{ key: "text", label: "", hint: "", body: String(goalText || ""), plain: true }];
  }
  const { earlier, sections } = goalSections(goalText);
  const unused = sections.slice();
  const boxes = [];
  const keys = new Set();
  const keyFor = (label) => {
    const base = goalLabelKey(label).replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")
      .slice(0, 32) || "part";
    let key = base;
    for (let n = 2; keys.has(key); n += 1) key = `${base}-${n}`;
    keys.add(key);
    return key;
  };
  if (earlier) {
    boxes.push({ key: keyFor("earlier"), label: "Earlier goal", hint: "", body: earlier,
      extra: true, earlier: true });
  }
  for (const { label, hint } of template) {
    const at = unused.findIndex((one) => goalLabelKey(one.label) === goalLabelKey(label));
    const stored = at >= 0 ? unused.splice(at, 1)[0] : null;
    boxes.push({ key: keyFor(label), label, hint, body: stored ? stored.body : "",
      heading: stored ? stored.label : label });
  }
  for (const { label, body } of unused) {
    boxes.push(body
      ? { key: keyFor(label), label, hint: "", body, extra: true }
      : { key: keyFor(label), label, hint: "", body: "", kept: true });
  }
  return boxes;
}

// The boxes written back as one string. An empty box writes nothing, which is
// what lets a template change without stamping empty headings into every goal --
// except a `kept` heading, which was empty before anybody here touched it.
function composeGoal(boxes) {
  if (boxes.length === 1 && boxes[0].plain) return boxes[0].body;
  const parts = [];
  for (const box of boxes) {
    if (box.kept) {
      parts.push(`## ${box.label}`);
      continue;
    }
    const body = String(box.body || "").trim();
    if (!body) continue;
    parts.push(box.earlier ? body : `## ${box.heading || box.label}\n${body}`);
  }
  return parts.join("\n\n");
}

// The goal for a tooltip: `Label: text` per section rather than raw `##`.
function goalForTip(text) {
  const { earlier, sections } = goalSections(text);
  if (!sections.length) return String(text || "").trim();
  return [
    earlier,
    ...sections.filter((one) => one.body)
      .map((one) => `${one.label}: ${one.body.replace(/\s*\n\s*/g, " ")}`),
  ].filter(Boolean).join("\n");
}

// One box's change, written back through the hidden field, so the save is the
// same whole-record write with the same expectation as every other field.
// Bound to blur as well as change, and a no-op when the goal would not change:
// a box redrawn with carried-over typing (see `renderGoalParts`) has a value the
// browser never saw typed, so leaving it fires no `change` of its own.
function goalPartChanged(box, input) {
  return () => {
    box.body = input.value;
    const goal = composeGoal(state.goalBoxes);
    if (goal === $("project-goal").value) return;
    $("project-goal").value = goal;
    $("project-goal").dispatchEvent(new Event("change"));
  };
}

// What the person was typing into the box about to be redrawn, put into the box
// that replaces it. Its twin by key, if the new boxes still have one; otherwise
// a box of its own, the way any heading the template no longer has is kept.
// Without this, a template saved elsewhere -- or an extra box emptied elsewhere --
// redraws every box and drops unsaved typing on the floor.
function carryGoalTyping(boxes, carry, previous) {
  if (!carry) return boxes;
  const twin = boxes.find((box) => !box.kept && box.key === carry.key);
  if (twin) {
    if (twin.body !== carry.value) Object.assign(twin, { body: carry.value, carried: true });
    return boxes;
  }
  if (!carry.value.trim()) return boxes;
  if (boxes.length === 1 && boxes[0].plain) {
    // The template lost its headings under the caret: the single box shows the
    // goal whole, so the goal it shows is the one being typed.
    const before = previous.map((box) => (box.key === carry.key
      ? { ...box, body: carry.value } : box));
    Object.assign(boxes[0], { body: composeGoal(before), carried: true });
    return boxes;
  }
  const earlier = carry.earlier || carry.plain;
  const box = { key: carry.key, label: earlier ? "Earlier goal" : carry.label, hint: "",
    body: carry.value, extra: true, earlier, carried: true };
  if (earlier) boxes.unshift(box);
  else boxes.push(box);
  return boxes;
}

// Rows for a box: one per wrapped line of what it holds, between two and eight.
function goalBoxRows(text) {
  const lines = String(text || "").split("\n")
    .reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 70)), 0);
  return Math.min(8, Math.max(2, lines));
}

// Move an extra box's text into a template box: appended below whatever the
// target already says, never over it, and the extra box empties and goes. **A
// write somebody presses for, never one made on their behalf** -- the same
// footing as promotion (non-negotiable 5). Nothing is split: the whole text
// moves, and anything that belongs elsewhere is the writer's to cut and paste.
function moveGoalText(fromKey, toKey) {
  const boxes = state.goalBoxes;
  const from = boxes.find((box) => box.key === fromKey);
  const to = boxes.find((box) => box.key === toKey);
  if (!from || !to) return;
  const drawn = document.querySelector(`.goal-part-box[data-goal-key="${CSS.escape(fromKey)}"]`);
  const text = String(drawn ? drawn.value : from.body).trim();
  if (!text) return;
  const kept = String(to.body || "").trim();
  to.body = kept ? `${kept}\n\n${text}` : text;
  from.body = "";
  $("project-goal").value = composeGoal(boxes);
  $("project-goal").dispatchEvent(new Event("change"));
}

// The row of buttons under an extra box. Keys, not box objects, so a redraw
// that keeps the same boxes does not leave the buttons pointing at old ones.
function goalMoveRow(fromKey, boxes) {
  const row = element("div", "goal-part-move");
  row.appendChild(element("span", null, "Move this text into"));
  for (const target of boxes) {
    if (target.extra || target.kept || target.plain) continue;
    const button = element("button", "btn-ghost", target.label);
    button.type = "button";
    button.onclick = () => moveGoalText(fromKey, target.key);
    row.appendChild(button);
  }
  return row;
}

// **A refused Goal save keeps what was typed** (review of PR 7, option B). The
// 409 contract elsewhere is "nothing written, the reload shows theirs"; for the
// Goal the reload also puts back each box this person had changed, marked as not
// saved. It is never saved for them and never merged: leaving a Goal box writes
// it over theirs knowingly, and Keep theirs drops it. The one hold on the whole
// Goal makes this rare -- it needs a race, or a Take.
function keepGoalDraft(failure, loaded) {
  if (!failure || failure.status !== 409 || !loaded) return;
  const stale = (failure.detail && failure.detail.fields) || [];
  if (!stale.includes("goal")) return;
  const template = (state.settings && state.settings.project_template) || "";
  const before = new Map(goalBoxes(template, loaded.goal || "")
    .map((box) => [box.key, String(box.body || "").trim()]));
  const draft = state.goalBoxes
    .filter((box) => !box.kept && String(box.body || "").trim() !== (before.get(box.key) || ""))
    .map((box) => ({ key: box.key, label: box.label, earlier: Boolean(box.earlier),
      plain: Boolean(box.plain), value: String(box.body || "") }));
  state.goalDraft = draft.length ? { projectId: loaded.id, boxes: draft } : null;
}

// Put a kept draft into the boxes just drawn from the stored goal: a twin by
// key, or a box of its own when the stored goal no longer has that heading.
function applyGoalDraft(boxes, projectId) {
  const draft = state.goalDraft;
  if (!draft || draft.projectId !== projectId) return false;
  state.goalDraft = null;
  for (const one of draft.boxes) {
    const twin = boxes.find((box) => !box.kept && box.key === one.key);
    if (twin) {
      Object.assign(twin, { theirs: twin.body, body: one.value, unsaved: true });
    } else if (one.value.trim()) {
      const earlier = one.earlier || one.plain;
      const box = { key: one.key, label: earlier ? "Earlier goal" : one.label, hint: "",
        body: one.value, extra: true, earlier, unsaved: true, theirs: "" };
      if (earlier) boxes.unshift(box);
      else boxes.push(box);
    }
  }
  return true;
}

// The line under a box holding a refused draft, and its way back to theirs. The
// box is looked up by key on click, not held: a redraw that keeps the same boxes
// replaces the box objects under a note that stays on screen.
function goalUnsavedNote(key, input) {
  const note = element("div", "goal-part-unsaved");
  note.appendChild(element("span", null,
    "Not saved: the goal changed before yours landed. Leave the box to save "
    + "yours over it."));
  const theirs = element("button", "btn-ghost", "Keep theirs");
  theirs.type = "button";
  theirs.onclick = () => {
    const box = state.goalBoxes.find((one) => one.key === key);
    const stored = box ? box.theirs || "" : "";
    if (box) Object.assign(box, { body: stored, unsaved: false });
    input.value = stored;
    delete input.dataset.unsaved;
    note.remove();
  };
  note.appendChild(theirs);
  return note;
}

// Draw the boxes into `#project-goal-parts` from the hidden `#project-goal`.
// `templateText` is passed only by the template editor's live preview.
function renderGoalParts(templateText) {
  const project = state.plan && state.plan.project;
  const host = $("project-goal-parts");
  if (!project || !host) return;
  // A redraw while the template is being edited keeps previewing the draft,
  // rather than snapping back to the saved template under the person typing.
  const editing = $("goal-template-panel") && !$("goal-template-panel").hidden;
  const template = templateText
    ?? (editing ? $("goal-template-text").value : null)
    ?? ((state.settings && state.settings.project_template) || "");
  const boxes = goalBoxes(template, $("project-goal").value);
  // A refused save's draft forces a full draw, so each box it lands in gets its
  // "Not saved" line.
  const drafted = applyGoalDraft(boxes, project.id);
  // **The box being typed in never loses what is typed in it.** Every save of
  // any field on this card reloads the plan, and Tab from one box to the next
  // is exactly when that reload lands. When the boxes are the same boxes, only
  // the others take the stored text; the focused one keeps what is being typed.
  // When they are not -- the template was saved, or an extra box emptied, by
  // anyone -- the typing is carried into the redrawn box, and `restoreHeldField`
  // puts the caret back in it.
  const drawn = [...host.querySelectorAll(".goal-part-box")];
  const shown = boxes.filter((box) => !box.kept);
  const same = !drafted && drawn.length === shown.length
    && shown.every((box, at) => drawn[at].dataset.goalKey === box.key
      && drawn[at].dataset.goalExtra === String(Boolean(box.extra)));
  if (same) {
    shown.forEach((box, at) => {
      // A refused draft outlives the redraws after it -- the reload its 409
      // started is often followed by one that was held back while it was typed
      // -- until it lands or Keep theirs drops it.
      const node = drawn[at];
      if (node.dataset.unsaved === "true") {
        if (node.value.trim() === String(box.body || "").trim()) {
          delete node.dataset.unsaved;
          const note = node.parentElement && node.parentElement.querySelector(".goal-part-unsaved");
          if (note) note.remove();
        } else {
          Object.assign(box, { theirs: box.body, body: node.value, unsaved: true });
          node.onchange = node.onblur = goalPartChanged(box, node);
          return;
        }
      }
      if (node === document.activeElement) box.body = node.value;
      else node.value = box.body;
      drawn[at].onchange = drawn[at].onblur = goalPartChanged(box, drawn[at]);
    });
    state.goalBoxes = boxes;
    return;
  }
  const focused = drawn.find((node) => node === document.activeElement);
  const carry = focused && {
    key: focused.dataset.goalKey,
    label: focused.dataset.goalLabel || "",
    earlier: focused.dataset.goalEarlier === "true",
    plain: focused.dataset.goalPlain === "true",
    value: focused.value,
  };
  carryGoalTyping(boxes, carry, state.goalBoxes);
  // Before the old boxes go: a blur fired by removing the focused one then
  // composes from these boxes, finds the goal unchanged, and writes nothing.
  state.goalBoxes = boxes;
  host.replaceChildren();
  for (const box of boxes.filter((one) => !one.kept)) {
    const part = element("div", box.extra ? "goal-part goal-part-extra" : "goal-part");
    if (box.label) {
      part.appendChild(element("span", "goal-part-label",
        box.extra ? `${box.label} · not in the template` : box.label));
    }
    if (box.hint) part.appendChild(element("p", "goal-part-hint", box.hint));
    const input = element("textarea", "goal-part-box");
    // Tall enough to show what is already written: an old goal is usually a
    // paragraph, and two rows cut it off mid-sentence.
    input.rows = box.plain ? 4 : goalBoxRows(box.body);
    input.value = box.body;
    // The hint is already the line above the box, so the box itself stays
    // empty rather than saying it twice.
    if (box.plain) input.placeholder = "What is this project actually for? What does success look like?";
    input.setAttribute("aria-label", box.label || "Goal");
    // Not a presence key: the hold is the container's, the whole Goal. This only
    // tells `restoreHeldField` which box to put the caret back in after a redraw.
    input.dataset.focusKey = presenceKey("project", project.id, `goal:${box.key}`);
    input.dataset.goalKey = box.key;
    input.dataset.goalExtra = String(Boolean(box.extra));
    input.dataset.goalLabel = box.label;
    input.dataset.goalEarlier = String(Boolean(box.earlier));
    input.dataset.goalPlain = String(Boolean(box.plain));
    input.onchange = input.onblur = goalPartChanged(box, input);
    part.appendChild(input);
    if (box.unsaved) {
      input.dataset.unsaved = "true";
      part.appendChild(goalUnsavedNote(box.key, input));
    }
    if (box.extra) part.appendChild(goalMoveRow(box.key, boxes));
    host.appendChild(part);
    // Carried typing whose caret did not come back with it -- `restoreHeldField`
    // runs after this, at the end of the render -- has no blur left to save it,
    // so it saves now, as leaving the box would have.
    if (box.carried) {
      queueMicrotask(() => {
        if (input.isConnected && document.activeElement !== input) input.onblur();
      });
    }
  }
}

// The seven fields of the project itself. Unlike a phase or a deliverable they
// are not built by `fieldCell`, so presence has to be stamped here -- without it
// a caret in the Goal box announces the view and no field, and two people rewrote
// the same paragraph with nothing on screen to say so.
//
// **The Goal is one hold, on the boxes' container**, not one per box. Every
// project save writes the whole goal and expects all of it, so two people in two
// boxes was a 409 for whoever saved second (review of PR 7). A caret in any box
// finds this key as its nearest `[data-presence]`, so the Goal is held whole;
// the hidden `#project-goal` carries none, or it would be the node a hold drew on.
const PROJECT_FIELDS = {
  "project-name": "name",
  "project-goal-parts": "goal",
  "project-notes": "notes",
  "project-start": "start_date",
  "project-stage": "stage",
  "project-tier": "tier",
  "project-kind": "kind",
  "project-track": "track",
  "project-velocity": "velocity_override",
  "project-owner": "owner",
};

// The boxes a project save is read from, each with the one column it writes.
// The same as `PROJECT_FIELDS` except the Goal: presence is held on the boxes'
// container, but the save reads the hidden `#project-goal` the boxes compose
// into, which is the node that fires `change`.
const PROJECT_SAVES = Object.fromEntries(Object.entries(PROJECT_FIELDS)
  .map(([id, key]) => [id === "project-goal-parts" ? "project-goal" : id, key]));

// A project field's box value in the type its column takes. Tier and velocity
// are numbers, and an empty velocity means "use the default", which is null.
function projectFieldValue(key, value) {
  if (key === "tier") return Number(value);
  if (key === "velocity_override") return value === "" ? null : Number(value);
  return value;
}

function renderProjectFields() {
  const project = state.plan.project;
  for (const [id, key] of Object.entries(PROJECT_FIELDS)) {
    $(id).dataset.presence = presenceKey("project", project.id, key);
  }
  $("project-goal").value = project.goal || "";
  $("project-notes").value = project.notes || "";
  renderGoalParts();
  $("project-name").value = project.name;
  $("project-start").value = project.start_date;
  // 'active' is a legacy spelling of committed and no longer has an option of
  // its own, so it reads back as 'planned' -- the same thing to the ladder.
  $("project-stage").value = project.stage === "active" ? "planned" : project.stage;
  $("project-tier").value = String(project.tier ?? 0);
  $("project-kind").value = project.kind || "";
  $("project-track").value = project.track || "";
  $("project-velocity").value = project.velocity_override ?? "";
  $("project-owner").value = project.owner || "";
  fillOwnerOptions();
}

// The directory as suggestions for Owner. Display names, because the reader is
// management and a login is not a name to call (amendment 10). Asked for once if
// the Sprint tab has not already loaded it; a failed read leaves the box free text.
async function fillOwnerOptions() {
  if (!state.people || !state.people.length) await loadPeople();
  if (ownerPickerControl) ownerPickerControl.refresh(state.people || []);
}

// The checkpoint list. It replaced the drafting switch, which asked the same
// question twice -- shape the plan, then flip a toggle saying you had -- and
// could go stale. A checkpoint is evidence rather than a promise, and unlike
// the switch it is worth writing down for its own sake.
//
// Ticking every one is what finishes the project, so the tally says how far off
// that is. Nothing here is hidden: the list decides the stage on a plan being
// drafted, and it is the record of what the project is for once it is running.
// The rows themselves are built by `milestoneRow` and drawn interleaved with the
// phases; what is left here is the tally beside the heading and the gate on the
// Promote button, both of which are about the list as a whole.
function renderMilestoneTally(milestones) {
  const reached = milestones.filter((milestone) => milestone.achieved).length;
  $("milestone-tally").textContent = milestones.length === 0
    ? "no checkpoints yet"
    : `${reached}/${milestones.length} reached`;
  renderPromote(milestones.length);
}

// A checkpoint row, in the same table as the phases. It keeps the furniture the
// deliverable list settled on -- grip in its own column, tick, struck-through
// name when it is ticked -- and adds a ◆ before the name, because in a table of
// phases the row has to say what kind of row it is. The four columns a phase
// spends on weeks, points, status and its derived end are one muted cell here: a
// checkpoint is a point with no work of its own, which is the whole distinction.
function milestoneRow(milestone) {
  const line = element("tr",
    `checkpoint-row${milestone.achieved ? " done" : ""}`);
  // What `revealMilestoneRow` finds, the twin of the deliverable row's own.
  line.dataset.milestone = milestone.id;
  line.dataset.shiftKey = `milestone:${milestone.id}`;

  const gripCell = element("td", "grip");
  const grip = element("span", "grip-handle", "⠿");
  grip.title = "Drag to move this checkpoint in the sequence";
  gripCell.appendChild(grip);
  line.appendChild(gripCell);

  const tickCell = element("td", "tick");
  const tick = element("input");
  tick.type = "checkbox";
  tick.checked = Boolean(milestone.achieved);
  tick.title = milestone.achieved ? "Reached" : "Not reached yet";
  tick.onchange = () => saveMilestoneTick(milestone.id, tick.checked);
  tickCell.appendChild(tick);
  line.appendChild(tickCell);

  // A textarea for the phase row's reason: the name is the wide column and a
  // single line hid the end of a long one behind a sideways scroll.
  const nameCell = fieldCell(milestone, "name", "textarea", saveMilestone,
    {}, "milestone");
  nameCell.classList.add("checkpoint-name");
  const mark = element("span", "checkpoint-mark", "◆");
  mark.title = "Checkpoint";
  nameCell.insertBefore(mark, nameCell.firstChild);
  const nameInput = nameCell.querySelector("textarea");
  nameInput.onkeydown = (event) => {
    if (event.key !== "Enter") return;
    // Newline suppressed -- a name is one line. With nothing edited there is no
    // `change` coming, so render now; otherwise the blur is what saves.
    event.preventDefault();
    state.focusMilestoneAdder = true;
    if (nameInput.value === milestone.name) renderPhases();
    else nameInput.blur();
  };
  line.appendChild(nameCell);

  const dateCell = fieldCell(milestone, "target_date", "date", saveMilestone,
    {}, "milestone");
  const dateNext = shiftPreview("milestone", milestone.id);
  if (dateNext) dateCell.appendChild(dateNext);
  line.appendChild(dateCell);

  const spanCell = element("td", "muted", "checkpoint");
  spanCell.colSpan = 4;
  promiseLines(spanCell, milestone, "milestone");
  line.appendChild(spanCell);

  const actionCell = element("td");
  const remove = element("button", "btn-ghost", "✕");
  remove.title = "Delete checkpoint";
  remove.onclick = async () => {
    await api(`/api/milestones/${milestone.id}`, { method: "DELETE" });
    await loadPlan();
  };
  actionCell.appendChild(remove);
  line.appendChild(actionCell);

  return { line, grip };
}

// Turning an idea into a plan, which is the one transition the ladder will not
// make for you. `idea` beats every derived rung on purpose -- the portfolio and
// the map filter on the *stored* stage, so a derived promotion would show a
// planned badge on a project that is still absent from both.
//
// The gate is at least one checkpoint, and it is enforced by disabling the
// button rather than by the server refusing the write. The two write-time
// refusals this app has both guard malformed data; refusing to let you set your
// own project's stage would be a scheduling opinion, which rule 1 forbids. The
// cost, stated: a hand-rolled PUT still promotes an idea with nothing to aim at.
function renderPromote(count) {
  const button = $("promote-project");
  const isIdea = state.plan.project.stage === "idea";
  // An idea has promised nothing, so there is nothing to reset.
  $("rebaseline-project").hidden = isIdea;

  button.hidden = !isIdea;
  if (!isIdea) return;

  button.disabled = count === 0;
  button.title = count === 0
    ? "Add a milestone first. A plan is a direction with something to aim at — "
      + "that is what separates it from an idea."
    : "Commit this idea as a plan. It joins the portfolio and the map; "
      + "the ladder works out the rest.";
}

async function promoteProject() {
  try {
    await api(`/api/projects/${state.currentProjectId}`, {
      method: "PUT",
      // Promotion is a write, not an inference, so it says what it is promoting
      // *from*: a project someone else already committed is not promoted twice.
      body: JSON.stringify({ stage: "planned", expect: { stage: "idea" } }),
    });
  } catch (failure) {
    reportStaleWrite(failure);
  }
  await loadPlan();
}

// --- the plan sequence: phases and checkpoints on one number line -------------

// Phases and milestones are separate tables with a `sort_order` each, and this
// reads the two as one sequence: a checkpoint sits *between* two phases, so the
// order across both is the thing worth arranging and neither column alone can
// say it. No schema change buys this -- `list_phases` and `list_milestones` both
// order by `sort_order` and only ever use it relatively, so gaps in either
// table's numbers are harmless.
//
// A new row of either kind is appended to the shared sequence server-side, by
// `db.next_plan_sort_order` reading the MAX across both tables. Ties are still
// possible and still handled: a file written before the sequence merged has its
// phases at 0..n-1 and its checkpoints at 0..m-1, so almost every row collides
// until the first drag renumbers them. Ties break phases-first, and the sort is
// stable, so rows of one kind keep the order the server sent them in.
// Takes the two lists rather than reading `state.plan`, because the **portfolio**
// merges the same sequence per swimlane off its own flat payload -- both charts
// draw one row per plan row, and two copies of this arithmetic would drift.
// Handed a subset (a window's worth of bars, the checkpoints that could be
// placed) it still holds: a subset of one ordering keeps that ordering.
function mergePlanRows(phases, milestones) {
  const rows = [];
  for (const phase of phases || []) rows.push({ kind: "phase", item: phase });
  for (const milestone of milestones || []) {
    rows.push({ kind: "milestone", item: milestone });
  }
  rows.sort((a, b) => (a.item.sort_order - b.item.sort_order)
    || (a.kind === b.kind ? 0 : a.kind === "phase" ? -1 : 1));
  return rows;
}

function orderedPlanRows() {
  return mergePlanRows(state.plan.phases, state.plan.milestones);
}

// Renumbered from zero across both kinds, each row written to its own endpoint
// and only if it actually moved. Writes `sort_order` and nothing else -- not a
// tick, not a date, not a phase's status -- the same contract the deliverable
// list and the timeline's bar drag have. No rule reads the order, so nothing
// fires.
//
// **No `expect` here, deliberately.** A drag renumbers most of the list, so a
// per-row guard would refuse almost every drag that happened near someone
// else's -- and refuse it halfway through, leaving the line part-written.
// Ordering is arrangement rather than state: nothing validates it, ties and
// gaps are well-formed, and the worst a lost race costs is a second drag.
async function savePlanOrder(rows) {
  for (let index = 0; index < rows.length; index += 1) {
    const { kind, item } = rows[index];
    if (item.sort_order === index) continue;
    const path = kind === "phase"
      ? `/api/phases/${item.id}`
      : `/api/milestones/${item.id}`;
    await api(path, { method: "PUT", body: JSON.stringify({ sort_order: index }) });
  }
  await loadPlan();
}

// One drag for both row kinds, because it is one sequence.
//
// Rows here are **not** uniform height -- an expanded phase carries its
// deliverable table under it -- so the step-per-row arithmetic the deliverable
// list uses cannot work. The drop slot is the number of other rows whose
// midpoint the cursor has passed. Those midpoints are frozen at mousedown, on
// purpose: reading the live boxes would feed the preview back into the decision
// and oscillate on a boundary.
function makePlanRowDraggable(entry, entries, index) {
  entry.grip.onmousedown = (event) => {
    event.preventDefault();
    const from = { x: event.clientX, y: event.clientY };
    const row = entry.line;
    const table = row.parentElement;
    const others = entries.filter((other) => other !== entry);
    const midpoints = others.map((other) => {
      const box = other.line.getBoundingClientRect();
      return box.top + box.height / 2;
    });
    let targetIndex = index;
    let armed = false;

    const onMove = (moveEvent) => {
      if (!armed) {
        const travelled = Math.hypot(moveEvent.clientX - from.x, moveEvent.clientY - from.y);
        if (travelled < DRAG_ARM_PX) return;
        armed = true;
        row.classList.add("dragging");
      }
      const next = midpoints.filter((middle) => middle < moveEvent.clientY).length;
      if (next === targetIndex) return;
      targetIndex = next;
      table.insertBefore(row, others[targetIndex] ? others[targetIndex].line : null);
      // An open phase's deliverables travel with it: they are a sibling row, so
      // leaving them behind would park them under whichever phase took the slot.
      if (entry.extra) table.insertBefore(entry.extra, row.nextSibling);
    };

    const onUp = async () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      row.classList.remove("dragging");
      if (!armed) return;
      if (targetIndex === index) {
        renderPhases();  // put the previewed list back where it was
        return;
      }
      const reordered = others.slice();
      reordered.splice(targetIndex, 0, entry);
      await savePlanOrder(reordered);
    };

    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };
}

async function saveMilestone(milestoneId, fields) {
  try {
    await api(`/api/milestones/${milestoneId}`, {
      method: "PUT",
      body: JSON.stringify(fields),
    });
  } catch (failure) {
    reportStaleWrite(failure);
  }
  // Ticking the last one changes the project's stage, so the whole plan and the
  // picker badge are re-read -- the same trade every other edit here makes.
  await loadPlan();
}

async function addMilestone() {
  const nameInput = $("new-milestone-name");
  const dateInput = $("new-milestone-date");
  const name = nameInput.value.trim();
  if (!name) return;
  await api(`/api/projects/${state.currentProjectId}/milestones`, {
    method: "POST",
    body: JSON.stringify({ name, target_date: dateInput.value }),
  });
  nameInput.value = "";
  dateInput.value = "";
  state.focusMilestoneAdder = true;
  await loadPlan();
}

function renderSettingsFields() {
  $("setting-velocity").value = state.settings.default_velocity_points_per_sprint;
  $("setting-sprint-days").value = state.settings.sprint_length_days;
  $("setting-tolerance").value = state.settings.v1_tolerance_pct;
}

// The banner at the top of the project view. It goes quiet rather than away when
// there is nothing to report: `is-clear` drops the amber, the border and the
// aside, and the count becomes the sentence. Keeping the slot means the page does
// not jump the moment the last warning clears -- and an empty card carrying a `0`
// pill, which is what this was, is furniture.
function renderWarnings() {
  const banner = $("warnings-banner");
  const list = $("warning-list");
  const warnings = state.plan.warnings;
  list.innerHTML = "";

  const clear = warnings.length === 0;
  banner.classList.toggle("is-clear", clear);
  $("warning-count").textContent = clear
    ? "No problems detected."
    : `${warnings.length} warning${warnings.length === 1 ? "" : "s"}`;
  if (clear) return;

  for (const warning of warnings) {
    const item = element("li");
    item.appendChild(ruleChip(warning.rule));
    item.appendChild(document.createTextNode(` ${warning.message}`));
    list.appendChild(item);
  }
}

// Opens an adder row the way the topbar's `Add phase` does: open only, never a
// toggle, scrolled into view because the table may be a screen down.
function openAdder(rowId, fieldId) {
  const row = $(rowId);
  row.hidden = false;
  row.scrollIntoView({ block: "center" });
  $(fieldId).focus();
}

function focusField(id) {
  const field = $(id);
  field.scrollIntoView({ block: "center" });
  field.focus();
}

// Each step's words, and the existing control its button opens. Only `dates`
// gates `active`; the other three move `planning` to `planned`.
const ROAD_STEPS = {
  phase: {
    label: "Name a phase",
    why: () => "The work the plan is made of.",
    button: "+ Phase",
    act: () => openAdder("phase-adder", "new-phase-name"),
  },
  deliverable: {
    label: "Name a deliverable under a phase",
    why: () => "Expand a phase below and name what it produces.",
  },
  checkpoint: {
    label: "Add a checkpoint",
    why: () => "Something the plan is aiming at. The date can wait.",
    button: "+ Checkpoint",
    act: () => openAdder("milestone-adder", "new-milestone-name"),
  },
  dates: {
    label: "Date the project start and every phase",
    why: (step) => {
      const parts = [];
      if (!step.project_start) parts.push("The project has no start date.");
      if (step.undated_phases) {
        parts.push(`${step.undated_phases} phase${step.undated_phases === 1 ? " has" : "s have"} no start.`);
      }
      parts.push("\"Lay out sequentially\" fills phases from the project start.");
      return parts.join(" ");
    },
    button: "Set dates",
    act: (step) => focusField(step.project_start ? "layout-phases" : "project-start"),
  },
};

// Guidance under the warnings banner. Draws `next_steps` from the server and
// derives nothing: which steps are met is `validation.stage_next_steps`'s call.
function renderRoad() {
  const panel = $("road-panel");
  const list = $("road-steps");
  const project = state.plan.project;
  const stage = project.derived_stage;
  list.innerHTML = "";

  if (stage === "dated") {
    panel.hidden = false;
    $("road-title").textContent = `Goes active on ${project.span_start}.`;
    return;
  }
  if (stage !== "planning" && stage !== "planned") {
    panel.hidden = true;
    return;
  }

  const steps = project.next_steps || [];
  const left = steps.filter((step) => !step.met).length;
  panel.hidden = false;
  $("road-title").textContent = `${left} step${left === 1 ? "" : "s"} to go active`;

  let nextMarked = false;
  for (const step of steps) {
    const copy = ROAD_STEPS[step.key];
    if (!copy) continue;
    const item = element("li", "road-step");
    item.classList.toggle("is-met", step.met);
    if (!step.met && !nextMarked) {
      item.classList.add("is-next");
      nextMarked = true;
    }
    item.appendChild(element("span", "road-tick", step.met ? "✓" : ""));
    const label = element("span", "road-label", copy.label);
    if (!step.met) label.appendChild(element("span", "road-why", copy.why(step)));
    item.appendChild(label);
    if (!step.met && copy.act) {
      const button = element("button", null, copy.button);
      button.type = "button";
      button.onclick = () => copy.act(step);
      item.appendChild(button);
    } else {
      item.appendChild(element("span"));
    }
    list.appendChild(item);
  }
}

// The chip carrying a rule number, with what that number means on its tooltip.
// **The one place a chip is built**, so the project view, the dependency list and
// the alert panel cannot end up explaining V6 three different ways -- and the
// sentence itself comes from `validation.py` over `/api/rules`, so none of them
// is a copy at all. Silent if the read has not landed: a chip with no tooltip is
// what this was before, not a broken one.
function ruleChip(rule) {
  const chip = element("span", "rule", rule);
  const summary = state.ruleSummary[rule];
  if (summary) chip.title = `${rule} — ${summary}`;
  return chip;
}

function warnedPhaseIds() {
  const ids = new Set();
  for (const warning of state.plan.warnings) {
    if (warning.phase_id) ids.add(warning.phase_id);
    if (warning.related_phase_id) ids.add(warning.related_phase_id);
  }
  return ids;
}

// The switch is pinned once you touch it; until then a project with no dates
// anywhere opens on the week grid, because the calendar has nothing to show it.
function timelineMode() {
  if (state.timelineMode) return state.timelineMode;
  return state.plan.phases.some(isScheduled) ? "dates" : "weeks";
}

function renderModeSwitch() {
  const mode = timelineMode();
  $("mode-dates").classList.toggle("active", mode === "dates");
  $("mode-weeks").classList.toggle("active", mode === "weeks");
  $("mode-hint").textContent = mode === "weeks"
    ? "Weeks from the start of the project, whoever that start turns out to be. "
      + "Every phase is here, stacked in order. Drag a bar to re-order them — "
      + "that changes the order only, never a date. Set the project start and "
      + "\"Lay out sequentially\" to turn this shape into real dates."
    : "Real dates. Only phases with a start date appear.";
}

function renderTimeline() {
  renderModeSwitch();
  if (timelineMode() === "weeks") {
    renderRelativeTimeline();
    return;
  }

  $("timeline-window").hidden = false;
  renderWindowBar($("timeline-window"));
  const timeline = $("timeline");
  timeline.innerHTML = "";
  timeline.style.width = "";
  const phases = state.plan.phases.filter(isScheduled);
  if (phases.length === 0) {
    timeline.appendChild(element("p", "muted",
      state.plan.phases.length === 0
        ? "Add a phase to see the timeline."
        : "No phase has a start date yet. Switch to Weeks to arrange them first."));
    return;
  }

  const view = resolveWindow();
  const visible = new Set(phases.filter((phase) => inWindow(phase, view))
    .map((phase) => phase.id));
  offWindowNote(timeline, phases.length - visible.size);

  // Past six months the ruler reads by month, so the two dates it can no longer
  // be read for are pinned on it. `span_end` is exclusive -- the day after the
  // last phase's last day -- exactly as a bar's own right edge is.
  if (view.long) {
    const {
      span_start: spanStart, span_end: spanEnd, span_last_weekday: lastWeekday,
    } = state.plan.project;
    view.pins = [
      spanStart && { side: "start", label: "Start", title: "Project start", date: spanStart },
      spanEnd && {
        side: "end", label: "End", title: "Project end", date: spanEnd, lastWeekday,
      },
    ].filter(Boolean);
  }
  const body = weekGrid(timeline, view, view.long ? monthRuler : weekRuler);
  // Before the milestone rows, deliberately: both are positioned, so DOM order
  // is what decides which paints over the other, and a diamond and its label
  // must not be cut by the line. Bars need no such care -- they are plain block
  // elements, so any positioned sibling paints above them whatever the order.
  const now = todayLine(view);
  if (now) body.appendChild(now);

  const { marks, undated, offWindow } = milestoneMarks(state.plan.milestones, view);
  const placed = markIndex(marks);
  const warned = warnedPhaseIds();
  // One chart row per plan row, in the shared `sort_order` -- see the note above
  // `milestoneLane`. A phase with no date, or one scrolled out of the window,
  // takes no row and is counted in the notes below instead.
  for (const row of orderedPlanRows()) {
    if (row.kind === "phase") {
      if (!visible.has(row.item.id)) continue;
      body.appendChild(phaseBar(row.item, view, warned.has(row.item.id)));
    } else if (placed.has(row.item.id)) {
      body.appendChild(milestoneLane([placed.get(row.item.id)]));
    }
  }
  milestoneNotes(timeline, undated, offWindow);
  stackMilestoneLanes(timeline);  // needs layout, so after the chart is attached
  fitBarLabels(timeline);
}

// A phase name cut to "Disc…" by its own bar is a chart that cannot be shown to
// anyone, so on the project timeline a label that does not fit inside its bar
// moves beside it. Every bar owns its row, so the space either side is empty.
//
// The label is the flag, the name and -- month scale only -- the dates, and
// they leave together: half a label inside and half outside reads as two
// things. The name is what has to survive, so the order of preference is
//   right with dates, right without, left with dates, left without,
// and only past all four is the name cut, on whichever side is wider, with an
// ellipsis rather than mid-letter. A dropped date is still on the hover.
//
// The Portfolio has its own `fitBarText` and is not touched here: its lanes put
// several bars on one row, where the space beside a bar is somebody else's.
// Needs layout, so it runs after the chart is attached.
const LABEL_GAP_PX = 8;
const BAR_PADDING_PX = 12;  // `.bar`'s 6px either side -- mirrors the CSS

function fitBarLabels(root) {
  for (const bar of root.querySelectorAll(".bar")) {
    const label = bar.querySelector(".bar-label");
    if (!label || bar.scrollWidth <= bar.clientWidth) continue;
    const dates = label.querySelector(".bar-dates");
    const full = label.offsetWidth + LABEL_GAP_PX;
    const bare = full - (dates ? dates.offsetWidth + LABEL_GAP_PX : 0);
    const row = bar.parentElement.getBoundingClientRect();
    const box = bar.getBoundingClientRect();
    const right = row.right - box.right;
    const left = box.left - row.left;

    // A bar wide enough for its name but not its dates keeps the name: an empty
    // bar with its own name printed beside it reads as a mistake. Only the dates
    // step out, on the same right-then-left preference.
    const inside = bar.clientWidth - BAR_PADDING_PX;
    const datesNeed = dates ? dates.offsetWidth + LABEL_GAP_PX : 0;
    if (dates && bare - LABEL_GAP_PX <= inside) {
      if (datesNeed <= right) bar.classList.add("dates-outside");
      else if (datesNeed <= left) bar.classList.add("dates-outside", "dates-left");
      else bar.classList.add("label-no-dates");
      continue;
    }

    bar.classList.add("label-outside");
    const choice = [
      [right, full, false, false], [right, bare, false, true],
      [left, full, true, false], [left, bare, true, true],
    ].find(([room, need]) => need <= room);
    if (choice) {
      const [, , onLeft, noDates] = choice;
      bar.classList.toggle("label-left", onLeft);
      bar.classList.toggle("label-no-dates", noDates);
      continue;
    }
    bar.classList.add("label-no-dates");
    bar.classList.toggle("label-left", left > right);
    label.style.maxWidth = `${Math.max(left, right) - LABEL_GAP_PX}px`;
  }
}

// Half-open against the window: a phase touching the last day is still in.
function phaseSpan(phase, view) {
  return {
    from: daysBetween(view.origin, parseDate(phase.start_date)),
    to: daysBetween(view.origin, parseDate(phase.end_date)),
  };
}

function inWindow(phase, view) {
  const { from, to } = phaseSpan(phase, view);
  return to > 0 && from < view.totalDays;
}

function offWindowNote(chart, count) {
  if (count > 0) {
    chart.appendChild(element("p", "muted",
      `${count} scheduled phase(s) outside this window.`));
  }
}

// Positions a bar inside the window, trimming whatever falls off either end.
// The trimmed edge is marked so a clipped bar cannot be misread as a short one.
function placeBar(bar, from, to, view) {
  const left = Math.max(from, 0);
  const right = Math.min(to, view.totalDays);
  bar.style.marginLeft = `${left * view.pxPerDay}px`;
  bar.style.width = `${Math.max(right - left, 1) * view.pxPerDay}px`;
  bar.classList.toggle("clip-start", from < 0);
  bar.classList.toggle("clip-end", to > view.totalDays);
}

function phaseBar(phase, view, isWarned) {
  const { from, to } = phaseSpan(phase, view);
  const bar = element("div", `bar status-${phase.status}${isWarned ? " bar-warn" : ""}`);
  bar.dataset.shiftKey = `phase:${phase.id}`;  // what `slideFrom` follows across a redraw
  placeBar(bar, from, to, view);
  bar.title = `${phase.name}: ${longDate(phase.start_date)} to ${longDate(phase.end_date)} `
    + `(${phase.duration_weeks}w, ${phase.effort_points} pts)`
    + (phase.last_weekday ? `\nLast working day: ${longDate(phase.last_weekday)}` : "");
  // A raised challenge is a tag inside the bar and its text on the hover. The
  // bar keeps its status colour and gains no outline -- an outline is a rule's
  // warning, and a challenge is not a rule (amendment 10). The flag alone, no
  // word: a one-week bar is narrower than "challenge", and the word ate the
  // phase's name on every short bar of the real dataset.
  // Everything written on the bar sits in one `.bar-label`, so the project
  // timeline's `fitBarLabels` can move it beside the bar as a whole.
  const label = element("span", "bar-label");
  const challenge = phaseChallenge(phase);
  if (challenge) {
    label.appendChild(challengeTag("", "span"));
    bar.title += `\n\nChallenge: ${challenge}`;
  }
  // A span rather than a bare text node, so `fitBarText` can move it beside a
  // bar too short to hold it.
  label.appendChild(element("span", "bar-text", phase.name));
  // Month scale only: with week columns the ruler already dates both ends.
  if (view.long) {
    // Ends on the last working day, as the End pin does: the stored end is the
    // day after, which on a slide reads as one more day of work.
    label.appendChild(element("span", "bar-dates",
      `${shortDate(phase.start_date)} – ${shortDate(phase.last_weekday || phase.end_date)}`));
  }
  bar.appendChild(label);
  return bar;
}

// --- milestone diamonds ------------------------------------------------------

// A milestone is a point rather than a span, so it draws as a diamond and needs
// a lane of its own: a zero-width bar among the phases would be invisible and
// impossible to hover.
//
// Diamonds are absolutely positioned inside the lane so several could share one
// line. Every other bar in this app is a block element owning its own row, which
// is exactly what a point marker must not be.
//
// **Both charts now hand it exactly one mark**, and get one row per checkpoint
// interleaved among the bars on the shared `sort_order` -- the project timeline in
// either mode, and a portfolio swimlane. Every checkpoint in a single lane above
// the bars was the first shape and it made the sequence unreadable: a checkpoint
// belonging between phases 3 and 4 drew above phase 1, while the phase table right
// below the chart interleaved them properly -- two pictures of one number line.
// Row position is the sequence; the mark's x is still its own date, so a
// checkpoint dated in the middle of a phase draws in the middle of it. The two
// are independent and neither is snapped to the other.
//
// It still takes a list, and `stackMilestoneLanes` still sweeps the finished
// chart, so a shared strip remains a thing this can draw. Nothing asks for one:
// interleaving is what dissolved the label collisions the sweep exists for, since
// one mark per row cannot collide with anything. Both are a row's worth of code
// away from being deleted -- the CSS carries the one-row height already.
function milestoneLane(marks) {
  const lane = element("div", "milestone-lane");
  for (const { milestone, x } of marks) {
    const mark = element("div",
      `milestone-mark${milestone.achieved ? " reached" : ""}`);
    mark.style.left = `${x}px`;
    mark.dataset.shiftKey = `milestone:${milestone.id}`;
    mark.title = `${milestone.name}${milestone.target_date ? ` — ${longDate(milestone.target_date)}` : ""}`
      + (milestone.achieved ? " (reached)" : "");
    mark.appendChild(element("span", "milestone-diamond"));
    mark.appendChild(element("span", "milestone-label", milestone.name));
    lane.appendChild(mark);
  }
  return lane;
}

// A label is wider than the gap between two nearby dates, so a single line put
// one checkpoint's name on top of another's -- which is what this lane did until
// now, with the `title` as the consolation. Marks are dropped into the first row
// that has cleared them, so a cluster grows the lane downwards instead of
// printing over itself, and the lane's own height grows with it: the bars below
// are block elements, so a second row has to push them down rather than paint
// across them.
//
// It runs over the finished chart rather than inside `milestoneLane`, and that is
// forced: a detached element has no layout, so `offsetWidth` inside the builder
// is 0 -- and neither the project timeline's grid body nor a portfolio swimlane
// is in the document when its lane is built. Failing to call it costs only the
// overlap it fixes, which is why it is a sweep and not a step.
const MILESTONE_ROW_PX = 16;
const MILESTONE_LABEL_GAP_PX = 8;
// A bar's height, and the inset that centres a 10px mark in it -- mirrors the CSS.
const MILESTONE_LANE_PX = 24;
const MILESTONE_INSET_PX = 7;

function stackMilestoneLanes(root) {
  for (const lane of root.querySelectorAll(".milestone-lane")) {
    // Ascending by position, not by `sort_order`: the greedy row assignment is
    // only correct left to right, and the marks arrive in list order.
    const marks = Array.from(lane.children)
      .map((mark) => ({ mark, left: parseFloat(mark.style.left) || 0 }))
      .sort((a, b) => a.left - b.left);
    const rowEnds = [];

    for (const { mark, left } of marks) {
      let row = 0;
      while (row < rowEnds.length && rowEnds[row] > left) row += 1;
      rowEnds[row] = left + mark.offsetWidth + MILESTONE_LABEL_GAP_PX;
      mark.style.top = `${MILESTONE_INSET_PX + row * MILESTONE_ROW_PX}px`;
    }
    const extraRows = Math.max(rowEnds.length - 1, 0);
    lane.style.height = `${MILESTONE_LANE_PX + extraRows * MILESTONE_ROW_PX}px`;
  }
}

// Undated and off-window are counted apart because they are different problems:
// one is a checkpoint nobody has committed to a date, the other is one you have
// simply scrolled away from.
function milestoneNotes(chart, undated, offWindow) {
  if (undated > 0) {
    chart.appendChild(element("p", "muted",
      `${undated} milestone(s) with no target date.`));
  }
  if (offWindow > 0) {
    chart.appendChild(element("p", "muted",
      `${offWindow} milestone(s) outside this window.`));
  }
}

// Placed on the calendar, the same arithmetic `phaseSpan` uses. Takes the list
// rather than reading `state.plan`, because the portfolio draws checkpoints per
// swimlane off its own payload and two copies of this would drift.
function milestoneMarks(milestones, view) {
  const marks = [];
  let undated = 0;
  let offWindow = 0;

  for (const milestone of milestones || []) {
    if (!milestone.target_date) { undated += 1; continue; }
    const day = daysBetween(view.origin, parseDate(milestone.target_date));
    if (day < 0 || day > view.totalDays) { offWindow += 1; continue; }
    marks.push({ milestone, x: day * view.pxPerDay });
  }
  return { marks, undated, offWindow };
}

// Both mark builders return a list; both charts draw one mark per row, so they
// need to find one by id while walking the plan sequence -- and a milestone
// missing from here is one that could not be placed, which is what skips its row.
function markIndex(marks) {
  return new Map(marks.map((mark) => [mark.milestone.id, mark]));
}

// Weeks mode has no calendar, so a milestone's stored date has to be measured
// against something: the project's own start. Without that there is no origin to
// count from and nothing can be placed -- which is the common case here, since
// this mode is what an undated project opens on. Counting them as undated says
// so rather than dropping them silently.
function relativeMilestoneMarks(view) {
  const marks = [];
  let undated = 0;
  let offWindow = 0;
  // Tested as a string: `parseDate("")` is an Invalid Date, which is truthy.
  const start = state.plan.project.start_date;

  for (const milestone of state.plan.milestones || []) {
    if (!milestone.target_date || !start) { undated += 1; continue; }
    const weeks = daysBetween(parseDate(start), parseDate(milestone.target_date)) / 7;
    if (weeks < 0 || weeks > view.weeks) { offWindow += 1; continue; }
    marks.push({ milestone, x: weeks * view.pxPerWeek });
  }
  return { marks, undated, offWindow };
}

// --- relative timeline (W1, W2, ...) ----------------------------------------

// The same grid with the calendar taken out: column one is the first week of
// the project, whenever that turns out to be. Phases stack back to back in
// sort order and every one of them is drawn, dated or not -- this view is for
// arranging the shape of the work before committing to when it happens, so a
// date on a phase is simply not what it is measuring.

const phaseWeeks = (phase) => Number(phase.duration_weeks) || 0;

// The saved offsets arrive on each phase as `offset_weeks`; this is the same
// arithmetic client-side, used only to preview an order mid-drag that has not
// been saved yet. A dropped bar reloads and goes back to the server's numbers.
function stackOffsets(phases) {
  const offsets = [];
  let cursor = 0;
  for (const phase of phases) {
    offsets.push(cursor);
    cursor += phaseWeeks(phase);
  }
  return offsets;
}

function renderRelativeTimeline() {
  // Nothing to page through without dates, so the window controls go away.
  $("timeline-window").hidden = true;
  const timeline = $("timeline");
  timeline.innerHTML = "";
  timeline.style.width = "";

  const phases = state.plan.phases;
  if (phases.length === 0) {
    timeline.appendChild(element("p", "muted", "Add a phase to see the timeline."));
    return;
  }

  // Sized to the whole plan rather than a six-month window: there is no date to
  // scroll to. Only a plan too long for MIN_LONG_WEEK_PX scrolls sideways.
  const total = phases.reduce((sum, phase) => sum + phaseWeeks(phase), 0);
  // Past six months of them the columns squeeze to fit the page and the ruler
  // counts in blocks, the date timeline's long view with the calendar taken out.
  const view = { weeks: Math.max(Math.ceil(total), 1) };
  view.totalDays = view.weeks * 7;
  view.long = view.weeks > MAX_WINDOW_WEEKS;

  const body = weekGrid(timeline, view, relativeRuler);
  const { marks, undated, offWindow } = relativeMilestoneMarks(view);
  const placed = markIndex(marks);
  const warned = warnedPhaseIds();

  // One row per plan row, the same sequence the phase table shows. The phase
  // index counted here is its index in `state.plan.phases`, which is what the
  // drag re-sequences: both lists are `sort_order` ascending and the merge sorts
  // stably, so counting the phase rows off reproduces it.
  const rows = [];
  let phaseIndex = 0;
  for (const row of orderedPlanRows()) {
    if (row.kind === "phase") {
      const bar = relativeBar(row.item, row.item.offset_weeks, view, warned);
      rows.push({ kind: "phase", item: row.item, node: bar, index: phaseIndex });
      phaseIndex += 1;
      body.appendChild(bar);
    } else if (placed.has(row.item.id)) {
      const lane = milestoneLane([placed.get(row.item.id)]);
      rows.push({ kind: "milestone", item: row.item, node: lane });
      body.appendChild(lane);
    }
  }

  // Armed only once every row exists: the drag previews the whole sequence, so
  // it has to know about the rows that are not bars.
  for (const row of rows) {
    if (row.kind !== "phase") continue;
    makeResequenceable(row.node, row.item, row.index, row.item.offset_weeks, view, rows);
  }
  milestoneNotes(timeline, undated, offWindow);
  stackMilestoneLanes(timeline);
  fitBarLabels(timeline);
}

function relativeRuler(view) {
  const { weeks } = view;
  const ruler = element("div", "ruler");
  const weekRow = element("div", "ruler-row ruler-weeks");
  // Long: one cell per LONG_BLOCK_WEEKS, named for the week it opens on, and a
  // gridline per block. Deliberately not "M1, M2" -- four weeks is not a month,
  // and this view has no calendar to make it one.
  if (view.long) {
    view.lines = [];
    for (let index = 0; index < weeks; index += LONG_BLOCK_WEEKS) {
      const span = Math.min(LONG_BLOCK_WEEKS, weeks - index);
      const cell = element("div", "month", `W${index + 1}`);
      cell.style.width = `${span * view.pxPerWeek}px`;
      cell.title = `Weeks ${index + 1}–${index + span} of the project`;
      weekRow.appendChild(cell);
      if (index > 0) view.lines.push({ x: index * view.pxPerWeek, color: "#e6e6e6" });
    }
    ruler.appendChild(weekRow);
    return ruler;
  }
  for (let index = 0; index < weeks; index += 1) {
    const cell = element("div", "week", `W${index + 1}`);
    cell.title = `Week ${index + 1} of the project`;
    weekRow.appendChild(cell);
  }
  ruler.appendChild(weekRow);
  return ruler;
}

// The drag is armed by the caller rather than here, since it needs the finished
// row list -- checkpoint rows included -- and that does not exist yet.
function relativeBar(phase, offset, view, warned) {
  const isWarned = warned.has(phase.id);
  const bar = element("div",
    `bar status-${phase.status}${isWarned ? " bar-warn" : ""} draggable`);
  placeRelativeBar(bar, offset, phaseWeeks(phase), view);
  const span = `W${Math.floor(offset) + 1}–W${Math.ceil(offset + phaseWeeks(phase))}`;
  bar.title = `${phase.name}: ${span} (${phase.duration_weeks}w, `
    + `${phase.effort_points} pts)  (drag to re-order)`;
  // The date timeline's label shape, so `fitBarLabels` handles both modes.
  const label = element("span", "bar-label");
  label.appendChild(element("span", "bar-text", phase.name));
  bar.appendChild(label);
  return bar;
}

// A zero-week phase would otherwise be an invisible bar with nothing to grab,
// so it gets a sliver. Nothing here can fall outside the grid, since the grid
// is sized to the stack -- no clipping to do.
function placeRelativeBar(bar, offset, weeks, view) {
  bar.style.marginLeft = `${offset * view.pxPerWeek}px`;
  bar.style.width = `${Math.max(weeks, 0.25) * view.pxPerWeek}px`;
}

// Dragging re-sequences: it writes `sort_order` and nothing else. No date is
// created and none is moved, so the rule that the timeline never reschedules
// itself is untouched -- this is the ordering the layout button will later
// turn into dates, not a schedule.
function makeResequenceable(bar, phase, index, offset, view, rows) {
  bar.onmousedown = (event) => {
    event.preventDefault();
    const startX = event.clientX;
    const body = bar.parentElement;
    const others = state.plan.phases.filter((other) => other.id !== phase.id);
    const barsById = new Map(rows.filter((row) => row.kind === "phase")
      .map((row) => [row.item.id, row.node]));
    let targetIndex = index;
    bar.classList.add("dragging");

    const onMove = (moveEvent) => {
      const held = offset + (moveEvent.clientX - startX) / view.pxPerWeek;
      targetIndex = insertionIndex(others, held + phaseWeeks(phase) / 2);

      // Reflow the rest around the gap this phase would leave, so the drop
      // point is read off the stack itself rather than guessed.
      const preview = others.slice();
      preview.splice(targetIndex, 0, phase);
      const offsets = stackOffsets(preview);

      // Re-appended in the *merged* sequence, checkpoint rows included, which is
      // the same merge `saveOrder` writes on the drop: the phase slots take the
      // previewed order and a checkpoint keeps the slot it occupies. Re-appending
      // the bars alone would sweep every one of them past every checkpoint, so
      // the preview would show a sequence the drop then would not produce.
      // A checkpoint's own x is a date and a re-order writes none, so no mark
      // moves sideways here.
      let next = 0;
      for (const row of rows) {
        if (row.kind !== "phase") {
          body.appendChild(row.node);
          continue;
        }
        const item = preview[next];
        const node = barsById.get(item.id);
        body.appendChild(node);
        if (item.id !== phase.id) {
          placeRelativeBar(node, offsets[next], phaseWeeks(item), view);
        }
        next += 1;
      }
      // The held bar follows the cursor instead of snapping, so it reads as
      // picked up; the drop lands it wherever the others have made room.
      bar.style.marginLeft = `${Math.max(held, 0) * view.pxPerWeek}px`;
    };

    const onUp = async () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      bar.classList.remove("dragging");
      if (targetIndex === index) {
        renderTimeline();  // put the previewed stack back where it was
        return;
      }
      const reordered = others.slice();
      reordered.splice(targetIndex, 0, phase);
      await saveOrder(reordered);
    };

    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };
}

// Where the held phase lands among the others: past the midpoint of a bar means
// past that bar, which is what makes a short drag feel like it took effect.
function insertionIndex(others, heldCentre) {
  let cursor = 0;
  let index = 0;
  for (const other of others) {
    if (heldCentre < cursor + phaseWeeks(other) / 2) break;
    cursor += phaseWeeks(other);
    index += 1;
  }
  return index;
}

// Renumbered from zero so the stored order matches what is on screen. Only the
// rows that actually moved are written.
// A phase-only reorder, from dragging a bar on the Weeks timeline. Phases share
// one number line with checkpoints now (see `orderedPlanRows`), so renumbering
// the phases 0..n-1 on their own would walk them straight through the
// checkpoints between them. The new phase order is written back into the merged
// sequence instead: checkpoints keep the slots they occupy, and the phases fill
// the rest in the order the drop put them in.
async function saveOrder(phases) {
  let next = 0;
  const merged = orderedPlanRows().map((row) =>
    row.kind === "phase" ? { kind: "phase", item: phases[next++] } : row);
  await savePlanOrder(merged);
}

// --- phases and deliverables ------------------------------------------------

// The plan's one ordered list: phases, and the checkpoints between them. It was
// two sections and two tables, which could hold no opinion at all about what
// comes before what -- and where a checkpoint sits in the sequence is exactly
// what a plan is being drafted to decide.
function renderPhases() {
  const body = $("phase-table").querySelector("tbody");
  const warned = warnedPhaseIds();
  const milestones = state.plan.milestones || [];
  body.innerHTML = "";
  renderMilestoneTally(milestones);

  const entries = [];
  for (const row of orderedPlanRows()) {
    const built = row.kind === "phase"
      ? phaseRow(row.item, warned)
      : milestoneRow(row.item);
    body.appendChild(built.line);
    // An open phase's deliverables are a second row rather than a cell, so the
    // drag has to know to carry it along.
    if (built.extra) body.appendChild(built.extra);
    entries.push({ ...built, kind: row.kind, item: row.item });
  }

  // Wired once the whole sequence exists: a drag needs its neighbours' boxes.
  entries.forEach((entry, index) => makePlanRowDraggable(entry, entries, index));

  // An input can only take focus once it is in the document, so this happens
  // here rather than where the adder is built.
  if (state.focusAdder !== null) {
    const adder = body.querySelector(`input.adder[data-phase="${state.focusAdder}"]`);
    state.focusAdder = null;
    if (adder) adder.focus();
  }
  if (state.focusMilestoneAdder) {
    state.focusMilestoneAdder = false;
    $("new-milestone-name").focus();
  }
  // The table this just rebuilt is where most of the badges live.
  drawPresence();
}

function phaseRow(phase, warned) {
  const row = element("tr", warned.has(phase.id) ? "row-warn" : null);
  // How a live refresh finds the row again to flash it. The table is rebuilt on
  // every render, so nothing can hold the node -- the deliverable rows carry the
  // same marker for `revealDeliverableRow`, and for the same reason.
  row.dataset.phase = phase.id;
  row.dataset.shiftKey = `phase:${phase.id}`;  // what `slideFrom` follows
  const isOpen = state.expandedPhases.has(phase.id);

  // Its own column, the same conclusion the deliverable list reached: a drag
  // surface over the rest of the row would cost click-to-place-cursor inside the
  // name. Phases had no grip at all until the sequence merged -- they reordered
  // only by dragging a bar on the Weeks timeline, which still works and still
  // writes nothing but `sort_order`.
  const gripCell = element("td", "grip");
  const grip = element("span", "grip-handle", "⠿");
  grip.title = "Drag to move this phase in the sequence";
  gripCell.appendChild(grip);
  row.appendChild(gripCell);

  const toggleCell = element("td");
  const toggle = element("button", "toggle", isOpen ? "▾" : "▸");
  toggle.title = "Show deliverables";
  toggle.onclick = () => {
    if (isOpen) state.expandedPhases.delete(phase.id);
    else state.expandedPhases.add(phase.id);
    renderPhases();
  };
  toggleCell.appendChild(toggle);
  // A raised challenge, said on the closed row so it is not only found by
  // opening it. Pressing it opens the row, where the text is.
  if (phaseChallenge(phase)) {
    const flag = challengeTag("");
    flag.title = `Challenge: ${phaseChallenge(phase)}`;
    flag.onclick = () => {
      state.expandedPhases.add(phase.id);
      renderPhases();
    };
    toggleCell.className = "tally-cell";
    toggleCell.appendChild(flag);
  }
  // Ticked-off count, so a collapsed phase still says how far along it is.
  // Display only: it never feeds a warning and never sets phase.status by
  // itself. What it does do in two of its three states is offer, which is a
  // different thing -- see `deliverableTally`.
  const tally = deliverableTally(phase);
  if (tally) {
    // The column is `width: 1%`, so without this the chip breaks between the
    // count and its tick and shoves the twisty onto a line of its own.
    toggleCell.className = "tally-cell";
    toggleCell.appendChild(tally);
  }
  row.appendChild(toggleCell);

  // A textarea rather than an input, the answer the deliverable list reached
  // first: a phase name is often a phrase, and a single line hid its end behind a
  // sideways scroll in the widest column on the page. It wraps and grows instead.
  const nameCell = fieldCell(phase, "name", "textarea", savePhase, {}, "phase");
  const nameInput = nameCell.querySelector("textarea");
  nameInput.onkeydown = (event) => {
    if (event.key !== "Enter") return;
    // A textarea would take this as a newline, and a name is one line. Blur
    // instead: a textarea fires `change` on blur, and that is what saves.
    event.preventDefault();
    nameInput.blur();
  };
  row.appendChild(nameCell);
  const startCell = fieldCell(phase, "start_date", "date", savePhaseDates, {}, "phase");
  const startNext = shiftPreview("phase", phase.id);
  if (startNext) startCell.appendChild(startNext);
  row.appendChild(startCell);
  row.appendChild(fieldCell(phase, "duration_weeks", "number", savePhaseDates,
    { step: "0.5", min: "0" }, "phase"));
  row.appendChild(fieldCell(phase, "effort_points", "number", savePhase,
    { step: "1", min: "0" }, "phase"));

  row.appendChild(statusCell(phase));

  const ends = element("td", "muted phase-ends",
    phase.end_date ? longDate(phase.end_date) : "unscheduled");
  promiseLines(ends, phase, "phase");
  row.appendChild(ends);

  const actionCell = element("td");
  // The same ✕ the checkpoint row beside it has always used, rather than the word
  // "Delete": one table, one row-removal mark, and the label was the widest thing
  // in a column that holds nothing else. The confirm is what makes it safe to be
  // small, and the title is what makes it readable.
  const remove = element("button", "btn-ghost", "✕");
  remove.title = "Delete phase";
  remove.onclick = () => {
    const count = (phase.deliverables || []).length;
    deferDelete("phase", phase.id, `/api/phases/${phase.id}`,
      `Deleted phase "${phase.name}" and its ${count} deliverable${count === 1 ? "" : "s"}`,
      loadPlan);
  };
  actionCell.appendChild(remove);
  row.appendChild(actionCell);

  return { line: row, grip, extra: isOpen ? deliverableRow(phase) : null };
}

// --- the promise and the delivery (amendment 15) ------------------------------
//
// Under a phase's end, or beside a checkpoint: the promised day when the plan
// has moved off it, and the day it was actually finished once it is. Read off
// the row's `variance`, which the server derives; nothing here decides lateness.
// The delivered day is a date field, because "today" is only the default --
// somebody ticking a phase done on Monday for work that landed on Friday says so.
const signedDays = (days) => days === 0 ? "on the day"
  : `${Math.abs(days)}d ${days > 0 ? "late" : "early"}`;

function promiseLines(cell, row, kind) {
  const variance = row.variance || {};
  const promised = kind === "phase" ? row.baseline_end : row.baseline_target;
  if (promised && variance.slip) {
    const moved = element("div", `promise-line${variance.slip > 0 ? " is-late" : ""}`,
      `promised ${longDate(promised)} (${variance.slip > 0 ? "+" : ""}${variance.slip}d)`);
    moved.title = "The date this was due when the project was committed. "
      + "Hover the dates for who moved them and why.";
    cell.appendChild(moved);
  }
  const closed = kind === "phase" ? row.status === "done" : Boolean(row.achieved);
  if (!closed) return;
  const field = kind === "phase" ? "delivered_on" : "achieved_on";
  // Two lines rather than one, so the date control does not widen the column:
  // "delivered · 4d late" over the date itself.
  const line = element("div", "promise-line promise-actual");
  const label = element("div", null, kind === "phase" ? "delivered" : "reached");
  line.appendChild(label);
  const input = element("input", "promise-date");
  input.type = "date";
  input.value = row[field] || "";
  input.title = "The day it was actually finished. Set when it was ticked; correct it here.";
  input.dataset.presence = presenceKey(kind, row.id, field);
  input.onchange = async () => {
    const path = kind === "phase" ? `/api/phases/${row.id}` : `/api/milestones/${row.id}`;
    try {
      await api(path, {
        method: "PUT",
        body: JSON.stringify({ [field]: input.value, expect: { [field]: row[field] } }),
      });
    } catch (failure) {
      reportStaleWrite(failure);
    }
    await loadPlan();
  };
  if (variance.late !== null && variance.late !== undefined) {
    label.appendChild(document.createTextNode(" · "));
    label.appendChild(element("span",
      `promise-verdict${variance.late > 0 ? " is-late" : ""}`, signedDays(variance.late)));
  }
  line.appendChild(input);
  cell.appendChild(line);
}

async function rebaselineProject() {
  const project = state.plan && state.plan.project;
  if (!project) return;
  const reason = await askReason(["baseline"]);
  if (!reason) return;
  await api(`/api/projects/${project.id}/baseline`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
  showToast("Baseline reset to the plan as it stands.");
  await loadPlan();
}

// What the three statuses are called on screen, and the only place they are
// spelled for a reader. `in_progress` is a column value, not a label -- it was
// being shown raw, underscore and all, in the one control the plan is steered by.
const STATUS_LABEL = {
  planned: "Planned",
  in_progress: "In progress",
  done: "Done",
};

// The status cell: a coloured dot, then the picker. All three remain a manual
// choice -- **nothing here derives a status from a tick**, which is rule 4, and
// nothing repairs one, which is non-negotiable 1. The dot is what the cell was
// missing: a column of identical grey selects says nothing at a glance, and a
// status you cannot read without focusing is a status you stop maintaining.
//
// The colours are the chrome's, not the charts': `.bar.status-*` on the timeline
// stays exactly as drawn, because a bar's colour is data. This is a control.
function statusCell(phase) {
  const cell = element("td", "status-cell");
  cell.appendChild(element("span", `status-dot status-dot-${phase.status}`));

  const select = element("select", "status-select");
  for (const status of ["planned", "in_progress", "done"]) {
    const option = element("option", null, STATUS_LABEL[status]);
    option.value = status;
    select.appendChild(option);
  }
  select.value = phase.status;
  select.dataset.focusKey = `phase:${phase.id}:status`;
  select.title = "Set by hand. Nothing moves this for you.";
  select.onchange = () => savePhase(phase.id,
    { status: select.value, expect: { status: phase.status } });
  cell.appendChild(select);
  return cell;
}

// The tally beside the toggle, in one of three states. Null for a phase naming
// no deliverables: 0 of 0 is not a fraction of anything, the same refusal
// `deliverable_progress` makes on the server.
//
// - **Ready**: every deliverable ticked, status not `done`. A button, and the
//   durable half of the toast that fired when the last box went green -- a
//   missed toast costs nothing because this is still here. Pressing it writes;
//   the tick never does.
// - **Stale**: status `done`, but a deliverable under it is not ticked --
//   usually because one was added after the phase was closed. Said, and only
//   said. It cannot be a rule: rule 4 forbids a rule reading the tick, which is
//   why `check_phase_done_without_deliverables` reads presence instead.
// - **Plain**: the count, as it always was.
function deliverableTally(phase) {
  const named = phase.deliverables || [];
  if (named.length === 0) return null;
  const ticked = named.filter((one) => one.done).length;
  const text = `${ticked}/${named.length}`;

  if (phase.status !== "done" && ticked === named.length) {
    const chip = element("button", "done-count done-count-ready", `${text} ✓`);
    chip.type = "button";
    chip.title = `Every deliverable is ticked. Mark '${phase.name}' done.`;
    chip.onclick = async (event) => {
      event.stopPropagation();
      chip.disabled = true;
      await closePhase(phase.id, phase.name);
    };
    return chip;
  }

  if (phase.status === "done" && ticked < named.length) {
    const chip = element("span", "done-count done-count-stale", text);
    chip.title = `'${phase.name}' is marked done, but ${named.length - ticked} of`
      + ` its ${named.length} deliverables ${named.length - ticked === 1
        ? "is" : "are"} not ticked. Nothing has changed the status.`;
    return chip;
  }

  const tally = element("span", "done-count", text);
  tally.title = `${ticked} of ${named.length} deliverables done`;
  return tally;
}

// --- challenge (PROMPT.md amendment 10) --------------------------------------
//
// Something that needs discussion, raised against a phase. A note and not a
// status: whether it blocks anything is said in its text. Drawn on the charts in
// the indigo that means "somebody decided this", and read by no rule.

function phaseChallenge(phase) {
  return (phase.challenge || "").trim();
}

// The outlined flag pill. A `<button>` where pressing it goes somewhere, a plain
// `<span>` inside a chart bar, which is itself the thing you press or drag.
// `label` is the word or count beside the flag, or "" for the flag alone where
// the row is narrow.
function challengeTag(label, tagName = "button") {
  const tag = element(tagName, "challenge-tag");
  if (tagName === "button") tag.type = "button";
  const flag = svgElement("svg", {
    width: 8, height: 9, viewBox: "0 0 8 9", "aria-hidden": "true",
  });
  flag.appendChild(svgElement("path", { d: "M1.2 0.5v8", class: "challenge-pole" }));
  flag.appendChild(svgElement("path", { d: "M1.8 0.8h5l-1.3 1.7 1.3 1.7h-5z" }));
  tag.appendChild(flag);
  if (label) tag.appendChild(document.createTextNode(label));
  tag.setAttribute("aria-label", label ? `challenge: ${label}` : "challenge");
  return tag;
}

// The box itself, at the top of the open row and above the deliverables. Built
// by `fieldCell`, so it gets presence, the stale-write guard and the who-changed
// tip like every other typed field -- which is why it carries a placeholder and
// no `title`: a title would sit where the blame tip goes.
function challengeField(phase) {
  const holder = element("div", "phase-challenge");
  const label = element("label", "phase-challenge-label", "Challenge");
  const input = fieldCell(phase, "challenge", "textarea", savePhase, {
    placeholder: "Something that needs discussion — leave empty if nothing does",
  }, "phase").firstChild;
  input.classList.add("phase-challenge-input");
  label.appendChild(input);
  holder.append(label, element("p", "hint",
    "Shown on the Portfolio bar and the Map node. Nothing is worked out from it."));
  return holder;
}

function deliverableRow(phase) {
  const row = element("tr", "deliverable-row");
  const cell = element("td");
  // Nine now, not eight: the phase table grew a grip column when checkpoints
  // moved into it.
  cell.colSpan = 9;
  cell.appendChild(challengeField(phase));

  const table = element("table", "deliverables");
  const head = element("tr");
  for (const heading of ["", "Done", "Deliverable", ""]) {
    head.appendChild(element("th", null, heading));
  }
  table.appendChild(head);

  const lines = [];
  for (const deliverable of phase.deliverables) {
    const line = element("tr", deliverable.done ? "done" : null);
    // What `revealDeliverableRow` finds the row by. The table is rebuilt on every
    // render, so an arriving jump has to look the row up rather than hold a node.
    line.dataset.deliverable = deliverable.id;

    // The grip is its own column because the rest of the row is a checkbox and
    // a text field: a drag surface over either would cost you click-to-place-
    // cursor inside the name.
    const gripCell = element("td", "grip");
    const grip = element("span", "grip-handle", "⠿");
    grip.title = "Drag to reorder";
    gripCell.appendChild(grip);
    line.appendChild(gripCell);

    const tickCell = element("td", "tick");
    const tick = element("input");
    tick.type = "checkbox";
    tick.checked = Boolean(deliverable.done);
    tick.title = deliverable.done ? "Done" : "Still ongoing";
    tick.dataset.focusKey = `deliverable:${deliverable.id}:done`;
    tick.onchange = () => saveDeliverableTick(deliverable.id, tick.checked);
    tickCell.appendChild(tick);
    line.appendChild(tickCell);

    // A textarea rather than an input: a deliverable is named in a sentence
    // often enough that a single line hid the end of it, and a field that
    // scrolls sideways is a field you cannot read. It wraps and grows instead.
    const nameCell = fieldCell(deliverable, "name", "textarea", saveDeliverable,
      {}, "deliverable");
    // Enter on a name already in the list ends up in the adder too, so a
    // correction leaves the cursor where the next one is typed. The flag is set
    // in keydown; the `change` that follows is what saves and re-renders.
    // With nothing edited there is no change to wait for, so render now.
    const nameInput = nameCell.querySelector("textarea");
    // The reference you would type into a sprint file, on hover. A tooltip rather
    // than a column: the id matters only while writing `[#D-42]` somewhere else,
    // and a column of ids would be read once a fortnight and looked past daily.
    nameInput.title = `D-${deliverable.id}`;
    nameInput.onkeydown = (event) => {
      if (event.key !== "Enter") return;
      // A textarea would take this as a newline, and a name is one line. Blur
      // instead: a textarea fires `change` on blur rather than on Enter, so the
      // blur is what reaches `saveDeliverable`.
      event.preventDefault();
      state.focusAdder = phase.id;
      if (nameInput.value === deliverable.name) renderPhases();
      else nameInput.blur();
    };
    // The other end of `D-42`: which sprint files planned this, and a way into
    // the newest of them. In the name cell rather than a column of its own --
    // most deliverables are in no sprint file, and a column would be four-fifths
    // empty to serve the fifth.
    const planned = state.deliverableSprints.byId.get(deliverable.id) || [];
    if (planned.length > 0) {
      // Flex, so the badge sits beside the name field rather than under it. The
      // same answer `#phase-table td.checkpoint-name` reached, and for the same
      // reason: `td input` is 100% wide and would push anything after it down.
      nameCell.classList.add("deliverable-name");
      const numbers = planned.map((one) => one.number);
      const last = numbers[numbers.length - 1];
      const jump = element("a", "deliverable-sprint", `↗ ${numbers.join(", ")}`);
      jump.href = "#";
      jump.title = numbers.length === 1
        ? `Planned in sprint ${last} — open it`
        : `Planned in sprints ${numbers.join(", ")} — open sprint ${last}`;
      jump.onclick = async (event) => {
        event.preventDefault();
        await revealSprintFile(last);
        revealSprintReference(deliverable.id);
      };
      nameCell.appendChild(jump);
    }
    line.appendChild(nameCell);

    const actionCell = element("td");
    const remove = element("button", "btn-ghost", "✕");
    remove.title = "Delete deliverable";
    remove.onclick = async () => {
      await api(`/api/deliverables/${deliverable.id}`, { method: "DELETE" });
      await loadPlan();
    };
    actionCell.appendChild(remove);
    line.appendChild(actionCell);
    table.appendChild(line);
    lines.push({ line, grip, deliverable });
  }

  const adder = element("tr");
  // Nothing to tick yet -- a new deliverable always starts ongoing.
  const gripSpacer = element("td");
  const spacerCell = element("td");
  const nameCell = element("td");
  const nameInput = element("input", "adder");
  nameInput.placeholder = "New deliverable";
  nameInput.dataset.phase = phase.id;
  nameCell.appendChild(nameInput);

  const buttonCell = element("td");
  const add = element("button", null, "Add");
  add.onclick = async () => {
    const name = nameInput.value.trim();
    if (!name) return;
    await api(`/api/phases/${phase.id}/deliverables`, {
      method: "POST",
      body: JSON.stringify({ name }),
    });
    // The reload rebuilds this box; the cursor comes back to the new one.
    state.focusAdder = phase.id;
    await loadPlan();
  };
  nameInput.onkeydown = (event) => { if (event.key === "Enter") add.click(); };
  buttonCell.appendChild(add);

  adder.append(gripSpacer, spacerCell, nameCell, buttonCell);
  table.appendChild(adder);

  // Wired once the whole list exists: a drag needs its neighbours, and the
  // adder is the anchor for a drop past the last row.
  lines.forEach((entry, index) =>
    makeDeliverableDraggable(entry, lines, index, adder, phase));

  cell.appendChild(table);
  row.appendChild(cell);
  return row;
}

// Dragging a deliverable writes `sort_order` and nothing else -- not the tick,
// not the phase above it, and no date anywhere. Rows are uniform height, so the
// drop index is the distance travelled in rows; the row itself moves during the
// drag and the others close the gap behind it, so the landing place is read off
// the list on screen rather than guessed.
function makeDeliverableDraggable(entry, lines, index, adder, phase) {
  entry.grip.onmousedown = (event) => {
    event.preventDefault();
    const from = { x: event.clientX, y: event.clientY };
    const row = entry.line;
    const table = row.parentElement;
    const others = lines.filter((other) => other !== entry).map((other) => other.line);
    const step = row.getBoundingClientRect().height;
    let targetIndex = index;
    let armed = false;

    const onMove = (moveEvent) => {
      if (!armed) {
        const travelled = Math.hypot(moveEvent.clientX - from.x, moveEvent.clientY - from.y);
        if (travelled < DRAG_ARM_PX) return;
        armed = true;
        row.classList.add("dragging");
      }
      const moved = Math.round((moveEvent.clientY - from.y) / step);
      const next = Math.min(Math.max(index + moved, 0), lines.length - 1);
      if (next === targetIndex) return;
      targetIndex = next;
      table.insertBefore(row, others[targetIndex] || adder);
    };

    const onUp = async () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      row.classList.remove("dragging");
      if (!armed) return;
      if (targetIndex === index) {
        renderPhases();  // put the previewed list back where it was
        return;
      }
      const reordered = phase.deliverables.filter((item) => item.id !== entry.deliverable.id);
      reordered.splice(targetIndex, 0, entry.deliverable);
      await saveDeliverableOrder(reordered);
    };

    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };
}

// Renumbered from zero so the stored order matches what is on screen, and only
// the rows that actually moved are written. The phase twin is `saveOrder`, and
// so is its unguarded-on-purpose note.
async function saveDeliverableOrder(deliverables) {
  for (let index = 0; index < deliverables.length; index += 1) {
    if (deliverables[index].sort_order === index) continue;
    await api(`/api/deliverables/${deliverables[index].id}`, {
      method: "PUT",
      body: JSON.stringify({ sort_order: index }),
    });
  }
  await loadPlan();
}

// `type` is an input type, plus one word that is not: "textarea" asks for a
// field that wraps. It is still one value and still one line of record -- the
// call site is what keeps Enter meaning "done" so a newline never reaches the
// database. Everything below this point is the same for both.
function fieldCell(record, key, type, save, attributes = {}, kind = "") {
  const cell = element("td");
  const multiline = type === "textarea";
  const input = element(multiline ? "textarea" : "input");
  if (multiline) {
    input.rows = 1;
    input.oninput = () => growField(input);
  } else {
    input.type = type;
  }
  input.value = record[key];
  Object.assign(input, attributes);
  // What presence names this cell by, and the reason every typed field in the
  // plan gets a badge for free: they all come through here. `kind` is passed
  // rather than derived, so a renamed save function cannot silently unname a
  // cell that two people are looking at.
  if (kind) input.dataset.presence = presenceKey(kind, record.id, key);
  input.onchange = () => {
    const value = type === "number" ? Number(input.value) : input.value;
    // What this row held when it was drawn. The server refuses the write if
    // someone else has moved this field since -- see `expect` in `main.py`.
    // Every typed field in the plan goes through here, so this one line is the
    // guard for all of them.
    save(record.id, { [key]: value, expect: { [key]: record[key] } });
  };
  cell.appendChild(input);
  // Measured after the cell is in the document: `scrollHeight` on a detached
  // node is 0, and this function returns before its caller appends the row.
  if (multiline) requestAnimationFrame(() => growField(input));
  return cell;
}

// A textarea as tall as its own text -- one line at rest, taller as the name
// wraps. `auto` first, so deleting a line gives the height back. The border is
// added on because `box-sizing: border-box` is global here and `scrollHeight`
// does not count it, which would otherwise leave the last line clipped.
function growField(field) {
  field.style.height = "auto";
  field.style.height = `${field.scrollHeight + field.offsetHeight - field.clientHeight}px`;
}

// A refused write, said out loud. 409 here means the field this save was about
// to overwrite had already moved: nothing was written, and the reload that
// follows puts the other person's value on screen. Never merged, never retried
// -- the same contract the sprint editor's "Changed on disk" has. Anything
// other than a conflict is rethrown, because it is not this function's failure.
function reportStaleWrite(failure) {
  if (failure.status !== 409) throw failure;
  showToast(failure.message);
}

async function savePhase(phaseId, fields) {
  try {
    await api(`/api/phases/${phaseId}`, { method: "PUT", body: JSON.stringify(fields) });
  } catch (failure) {
    reportStaleWrite(failure);
  }
  await loadPlan();
}

// --- shifting the later items --------------------------------------------------
//
// After a phase's start or weeks change, the banner above the phase table offers
// to move everything later by the same number of days. **An offer, never a
// move:** the edit itself saves as it always did, and nothing else moves until
// Move is pressed -- non-negotiable 1. Which items count as later is
// `validation.shift_offer`, asked of the server rather than copied here.
//
// The banner holds the question and the buttons; **the new dates are drawn in
// the table**, under each row's own date, each with its tickbox -- so there is
// no second list to match against the rows. Rows that stay (done, achieved) say
// so in the same place.
//
// "Re-place by date" is a second, opt-in tickbox in the banner: the moved rows
// are dealt back into the slots they already hold, in date order
// (`validation.reorder_by_date`). Unticked by default, because it undoes an
// order somebody may have dragged on purpose.
//
// One offer at a time, for one phase. Several edits to the same phase add up
// into it (`after` is that phase's end before the *first* of them), so nudging
// Weeks up three clicks is one offer of three half-weeks, and nudging it back
// to where it was closes the offer. Editing a different phase starts afresh.
// Not in `state` and never stored: a reload forgets it, as it should.
let shiftState = null;

const shiftItemKey = (item) => `${item.kind}:${item.id}`;

async function savePhaseDates(phaseId, fields) {
  const phase = state.plan.phases.find((one) => one.id === phaseId);
  const current = shiftState;
  const continuing = current && !current.done && current.phaseId === phaseId
    && current.projectId === state.currentProjectId;
  if (!continuing) {
    if (current && current.done) clearTimeout(current.done.timer);
    // `end_date` is exclusive, the day after the last day -- exactly what
    // `shift_offer` measures "later" from. An undated phase has none, and so
    // nothing to measure a shift by: giving it its first date offers nothing.
    shiftState = phase && phase.end_date ? {
      projectId: state.currentProjectId,
      phaseId,
      after: phase.end_date,
      days: 0,
      offer: null,
      unticked: new Set(),
      replace: false,
      done: null,
    } : null;
  }
  await savePhase(phaseId, fields);
}

// Brings the offer up to date with `state.plan`. Draws nothing: `loadPlan` calls
// it before `renderProjectView`, so the banner and the table's preview lines are
// drawn by the same render as everything else.
async function refreshShiftOffer() {
  const offer = shiftState;
  if (offer && !offer.done) {
    const phase = offer.projectId === state.currentProjectId
      && state.plan.phases.find((one) => one.id === offer.phaseId);
    offer.days = phase && phase.end_date
      ? daysBetween(parseDate(offer.after), parseDate(phase.end_date)) : 0;
    if (!offer.days) {
      shiftState = null;
      return;
    }
    offer.phaseName = phase.name;
    const query = new URLSearchParams({
      phase: offer.phaseId, after: offer.after, days: offer.days,
      exclude: [...offer.unticked].join(","),
    });
    let answer = null;
    try {
      answer = await api(`/api/projects/${offer.projectId}/shift?${query}`);
    } catch (_) { /* no offer is the safe answer */ }
    // A newer edit replaced this offer while it was being asked for.
    if (shiftState !== offer) return;
    offer.offer = answer;
    if (!answer || answer.move.length === 0) shiftState = null;
  } else if (offer && offer.done && offer.projectId !== state.currentProjectId) {
    clearTimeout(offer.done.timer);
    shiftState = null;
  }
}

// The banner and every preview line in the table, after a change only the offer
// knows about -- a tick, a dismissal. The rows are rebuilt, so presence and the
// blame tips go back on, as `renderProjectView` does.
function redrawShift(focusId) {
  renderShiftOffer();
  renderPhases();
  drawPresence();
  drawBlame();
  if (focusId) $(focusId)?.focus();
}

async function toggleShiftItem(key, on, focusId) {
  const offer = shiftState;
  if (!offer || offer.done) return;
  if (on) offer.unticked.delete(key); else offer.unticked.add(key);
  // Re-asked, because which rows "re-place by date" would move depends on
  // which ones are moving at all.
  await refreshShiftOffer();
  redrawShift(focusId);
}

// "1 week", "3 weeks", or "10 days" when it is not whole weeks.
function shiftAmount(days) {
  const size = Math.abs(days);
  if (size % 7 === 0) return `${size / 7} week${size === 7 ? "" : "s"}`;
  return `${size} day${size === 1 ? "" : "s"}`;
}

function shiftWhat(items) {
  const phases = items.filter((item) => item.kind === "phase").length;
  const checkpoints = items.length - phases;
  return [
    phases && `${phases} later phase${phases === 1 ? "" : "s"}`,
    checkpoints && `${checkpoints} checkpoint${checkpoints === 1 ? "" : "s"}`,
  ].filter(Boolean).join(" and ");
}

const shiftChosen = (offer) =>
  offer.offer.move.filter((item) => !offer.unticked.has(shiftItemKey(item)));

function renderShiftOffer() {
  const box = $("shift-offer");
  const body = $("shift-offer-body");
  const offer = shiftState;
  const open = Boolean(offer && (offer.done || (offer.offer && offer.offer.move.length)));
  box.classList.toggle("is-open", open);
  // Shut, it still holds its last content while it slides away -- so it is
  // taken out of the tab order and away from screen readers rather than emptied.
  box.inert = !open;
  if (!open) return;

  body.replaceChildren();
  body.classList.toggle("is-done", Boolean(offer.done));
  const later = (offer.done ? offer.done.days : offer.days) > 0;
  const direction = later ? "later" : "earlier";

  if (offer.done) {
    const head = element("div", "shift-head");
    const count = offer.done.items.length;
    const placed = offer.done.reordered.length ? ", and re-placed by date" : "";
    head.appendChild(element("span", "",
      `Moved ${count} item${count === 1 ? "" : "s"} ${shiftAmount(offer.done.days)} `
      + `${direction}${placed}.`));
    const undo = element("button", "btn-ghost", "Undo");
    undo.type = "button";
    undo.onclick = undoShift;
    head.appendChild(undo);
    body.appendChild(head);
    return;
  }

  const { move, replace } = offer.offer;
  const chosen = shiftChosen(offer);
  const amount = shiftAmount(offer.days);

  const head = element("div", "shift-head");
  head.appendChild(element("strong", "",
    `${offer.phaseName} now ends ${amount} ${direction}. `
    + `Move ${shiftWhat(move)} ${direction} by ${amount} too?`));
  head.appendChild(element("span", "spacer"));
  const dismiss = element("button", "", "Only this phase");
  dismiss.type = "button";
  dismiss.onclick = () => {
    shiftState = null;
    redrawShift();
  };
  const apply = element("button", "btn-primary",
    `Move ${chosen.length} item${chosen.length === 1 ? "" : "s"}`);
  apply.type = "button";
  apply.disabled = chosen.length === 0;
  apply.onclick = applyShift;
  head.append(dismiss, apply);
  body.appendChild(head);

  // Offered only when re-placing would actually change the table.
  if (replace.length) {
    const line = element("label", "shift-replace");
    const tick = element("input");
    tick.type = "checkbox";
    tick.id = "shift-replace";
    tick.checked = offer.replace;
    tick.onchange = () => {
      offer.replace = tick.checked;
      redrawShift("shift-replace");
    };
    const names = replace.map((row) => (row.kind === "milestone" ? "◆ " : "") + row.name);
    line.append(tick, element("span", "",
      `Also re-place ${names.join(", ")} by ${replace.length === 1 ? "its" : "their"} `
      + "new date in the table. This changes the order you arranged."));
    body.appendChild(line);
  }

  body.appendChild(element("div", "shift-foot",
    "The new dates are shown in the table under each row. Untick a row there to "
    + "leave it where it is. Your change to this phase is already saved."));
}

// The line under a row's date while an offer is open: its new date and tickbox,
// or why it stays. Null for a row the offer does not touch.
function shiftPreview(kind, id) {
  const offer = shiftState;
  if (!offer || offer.done || !offer.offer) return null;
  const key = `${kind}:${id}`;
  const moving = offer.offer.move.find((item) => shiftItemKey(item) === key);
  if (moving) {
    const on = !offer.unticked.has(key);
    const line = element("label", `shift-next${on ? "" : " is-off"}`);
    const tick = element("input");
    tick.type = "checkbox";
    tick.id = `shift-tick-${kind}-${id}`;
    tick.checked = on;
    tick.title = on ? "Moves with the shift" : "Stays where it is";
    tick.onchange = () => toggleShiftItem(key, tick.checked, tick.id);
    line.append(tick, `→ ${shortDate(moving.to)}`);
    if (on && offer.replace && offer.offer.replace.some((row) => shiftItemKey(row) === key)) {
      line.appendChild(element("span", "shift-tag", "re-placed by date"));
    }
    return line;
  }
  const held = offer.offer.skip.find((item) => shiftItemKey(item) === key);
  return held ? element("div", "shift-next is-held", `stays (${held.reason})`) : null;
}

async function applyShift() {
  const offer = shiftState;
  if (!offer || !offer.offer || offer.done) return;
  const chosen = shiftChosen(offer);
  if (chosen.length === 0) return;
  const replace = offer.replace && offer.offer.replace.length > 0;
  const before = shiftPositions();
  let answer;
  try {
    answer = await api(`/api/projects/${offer.projectId}/shift`, {
      method: "POST",
      body: JSON.stringify({
        days: offer.days,
        replace,
        items: chosen.map((item) => ({ kind: item.kind, id: item.id, expect: item.from })),
        // The edited phase carries the real explanation (amendment 15). The
        // server writes the followers' reason from it, marked as a follow --
        // and asks, as any refused write does, when that edit gave no reason.
        follows: offer.phaseId,
      }),
    });
  } catch (failure) {
    // Somebody moved one of these since the offer was drawn. Nothing was
    // written; the reload re-asks the offer against the dates as they are now.
    reportStaleWrite(failure);
    await loadPlan();
    return;
  }
  offer.done = { items: chosen, days: offer.days, reordered: answer.reordered || [] };
  offer.done.timer = setTimeout(() => {
    if (shiftState === offer) {
      shiftState = null;
      renderShiftOffer();
    }
  }, 15000);
  await loadPlan();
  slideFrom(before);
  flashShifted(chosen);
}

// The same call with the days negated, each item expected where the shift put
// it, and the table order the re-place changed put back. Refused like any shift
// if a date has moved again since.
async function undoShift() {
  const offer = shiftState;
  if (!offer || !offer.done) return;
  clearTimeout(offer.done.timer);
  const { items, days, reordered } = offer.done;
  shiftState = null;
  const before = shiftPositions();
  try {
    await api(`/api/projects/${offer.projectId}/shift`, {
      method: "POST",
      body: JSON.stringify({
        days: -days,
        items: items.map((item) => ({ kind: item.kind, id: item.id, expect: item.to })),
        order: reordered.map((row) => ({ kind: row.kind, id: row.id, sort_order: row.from })),
        reason: `Undid the move that followed “${offer.phaseName || "the edited phase"}”`,
      }),
    });
  } catch (failure) {
    reportStaleWrite(failure);
  }
  await loadPlan();
  slideFrom(before);
  flashShifted(items);
}

// Where every bar and checkpoint on the project timeline, and every row of the
// phase table, sits right now -- so the redraw after a shift can start each one
// there and slide it to its new place, across the chart or up the table.
const SHIFT_NODES = "#timeline [data-shift-key], #phase-table tr[data-shift-key]";

function shiftPositions() {
  const where = new Map();
  for (const node of document.querySelectorAll(SHIFT_NODES)) {
    const box = node.getBoundingClientRect();
    // Page coordinates, not the window's: a shorter table can move the scroll
    // position, and that is not something any row did.
    where.set(`${node.tagName}:${node.dataset.shiftKey}`,
      { x: box.left + scrollX, y: box.top + scrollY });
  }
  return where;
}

// FLIP: put each redrawn node back where it was with `translate`, let the
// browser see that, then drop it and let the transition carry it home. A node
// that was not there before (scrolled in from outside the window) just appears.
function slideFrom(before) {
  if (!before.size || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  for (const node of document.querySelectorAll(SHIFT_NODES)) {
    const was = before.get(`${node.tagName}:${node.dataset.shiftKey}`);
    if (!was) continue;
    const box = node.getBoundingClientRect();
    const dx = was.x - (box.left + scrollX);
    const dy = was.y - (box.top + scrollY);
    if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
    node.style.translate = `${dx}px ${dy}px`;
    // Table rows only, and kept under the sticky top bar's 10: the chart's marks
    // are positioned already, and a climbing row must not paint over the bar.
    if (node.tagName === "TR") node.style.zIndex = String(1 + Math.min(8, Math.round(Math.abs(dy) / 24)));
    node.getBoundingClientRect();
    node.classList.add("is-sliding");
    node.style.translate = "";
    node.addEventListener("transitionend", () => {
      node.classList.remove("is-sliding");
      node.style.zIndex = "";
    }, { once: true });
  }
}

function flashShifted(items) {
  for (const item of items) {
    const field = item.kind === "phase" ? "start_date" : "target_date";
    const input = document.querySelector(
      `#phase-table [data-presence="${presenceKey(item.kind, item.id, field)}"]`);
    if (!input) continue;
    input.classList.add("shift-moved");
    input.addEventListener("animationend",
      () => input.classList.remove("shift-moved"), { once: true });
  }
}

async function saveDeliverable(deliverableId, fields) {
  try {
    await api(`/api/deliverables/${deliverableId}`, {
      method: "PUT",
      body: JSON.stringify(fields),
    });
  } catch (failure) {
    reportStaleWrite(failure);
  }
  await loadPlan();
}

// The tick has a second half the other fields do not: a task line in a sprint
// file draws this deliverable, so the marker on that line goes with it. See
// `pushMarks`.
//
// **No `expect` on a tick, deliberately**, here or on a checkpoint's. A box is
// one click and holds nothing typed: two people ticking the same thing agree,
// and the guard would refuse the second of them for reaching the same answer.
// What the guard is for is a write that overwrites something someone wrote.
async function saveDeliverableTick(deliverableId, done) {
  await saveDeliverable(deliverableId, { done });
  const marks = await pushMarks("D", deliverableId, done);
  announceTick(deliverableName(deliverableId), done, marks,
    () => saveDeliverableTick(deliverableId, !done),
    phaseJustFinished(deliverableId));
}

// A checkpoint's tick has the same second half: lines naming `[#M-3]` follow it.
async function saveMilestoneTick(milestoneId, achieved) {
  await saveMilestone(milestoneId, { achieved });
  const marks = await pushMarks("M", milestoneId, achieved);
  announceTick(milestoneName(milestoneId), achieved, marks,
    () => saveMilestoneTick(milestoneId, !achieved), null);
  offerToClosePhases(achieved);
}

// --- the close offer ----------------------------------------------------------

// The tick that reaches a project's last checkpoint closes the project -- the
// ladder reads `done` off checkpoints alone -- and can leave phases `planned` or
// `in_progress` behind. This offers to close them too: one tickbox per phase,
// all on, and nothing is written until Close is pressed (non-negotiable 5).
// Untick a phase with tail work still running; it stays open and V6 keeps
// watching its date.
//
// **Once, at the moment of the tick, and never remembered.** There is no bell
// entry and no dismissal to store: miss it and the phases are simply open, as
// they were before this existed. The list is the server's
// (`validation.phases_left_open`), read off the plan `saveMilestone` reloaded.
//
// Project tab only. A Sprint-tab tick has no plan on screen to draw this in.
let closeState = null;

function offerToClosePhases(achieved) {
  const plan = state.plan;
  const left = achieved && plan ? plan.project.phases_left_open || [] : [];
  if (!left.length) {
    // Unticking a checkpoint reopens the project; an open offer no longer holds.
    if (closeState && !closeState.done) closeState = null;
    renderCloseOffer();
    return;
  }
  closeState = {
    projectId: plan.project.id,
    reached: (plan.milestones || []).length,
    phases: left,
    unticked: new Set(),
    done: null,
  };
  renderCloseOffer();
}

function renderCloseOffer() {
  const box = $("close-offer");
  const body = $("close-offer-body");
  const offer = closeState;
  const open = Boolean(offer && offer.projectId === state.currentProjectId);
  box.classList.toggle("is-open", open);
  box.inert = !open;
  if (!open) return;

  body.replaceChildren();
  body.classList.toggle("is-done", Boolean(offer.done));

  if (offer.done) {
    const head = element("div", "shift-head");
    const count = offer.done.length;
    head.appendChild(element("span", "",
      `Marked ${count} phase${count === 1 ? "" : "s"} done.`));
    const undo = element("button", "btn-ghost", "Undo");
    undo.type = "button";
    undo.onclick = undoClosePhases;
    head.appendChild(undo);
    body.appendChild(head);
    return;
  }

  const chosen = offer.phases.filter((phase) => !offer.unticked.has(phase.id));
  const left = offer.phases.length;
  const head = element("div", "shift-head");
  head.appendChild(element("strong", "",
    `All ${offer.reached} checkpoint${offer.reached === 1 ? "" : "s"} reached — `
    + `${left} phase${left === 1 ? " is" : "s are"} still open. Close `
    + `${left === 1 ? "it" : "them"} too?`));
  head.appendChild(element("span", "spacer"));
  const leave = element("button", "", "Leave open");
  leave.type = "button";
  leave.onclick = () => {
    closeState = null;
    renderCloseOffer();
  };
  const apply = element("button", "btn-primary",
    `Close ${chosen.length} phase${chosen.length === 1 ? "" : "s"}`);
  apply.type = "button";
  apply.disabled = chosen.length === 0;
  apply.onclick = applyClosePhases;
  head.append(leave, apply);
  body.appendChild(head);

  for (const phase of offer.phases) {
    const line = element("label", "shift-replace");
    const tick = element("input");
    tick.type = "checkbox";
    tick.id = `close-tick-${phase.id}`;
    tick.checked = !offer.unticked.has(phase.id);
    tick.onchange = () => {
      if (tick.checked) offer.unticked.delete(phase.id);
      else offer.unticked.add(phase.id);
      renderCloseOffer();
      $(tick.id)?.focus();
    };
    const status = (phase.status || "planned").replace("_", " ");
    const note = phase.unnamed ? " — names no deliverables, so closing it shows V7" : "";
    line.append(tick, element("span", "", `${phase.name} (${status})${note}`));
    body.appendChild(line);
  }

  body.appendChild(element("div", "shift-foot",
    "Untick a phase whose tail work is still running — it stays open and its "
    + "date is still watched. Nothing changes until you press Close."));
}

// One status write per phase, the same write `closePhase` makes. The statuses
// they had are kept so Undo puts each back where it was rather than guessing.
async function applyClosePhases() {
  const offer = closeState;
  if (!offer || offer.done) return;
  const chosen = offer.phases.filter((phase) => !offer.unticked.has(phase.id));
  const written = [];
  for (const phase of chosen) {
    try {
      await api(`/api/phases/${phase.id}`, {
        method: "PUT",
        body: JSON.stringify({ status: "done" }),
      });
      written.push(phase);
    } catch (failure) {
      reportStaleWrite(failure);
    }
  }
  offer.done = written;
  offer.timer = setTimeout(() => {
    if (closeState === offer) {
      closeState = null;
      renderCloseOffer();
    }
  }, 15000);
  await afterPhaseClose();
}

async function undoClosePhases() {
  const offer = closeState;
  if (!offer || !offer.done) return;
  clearTimeout(offer.timer);
  closeState = null;
  for (const phase of offer.done) {
    try {
      await api(`/api/phases/${phase.id}`, {
        method: "PUT",
        body: JSON.stringify({ status: phase.status || "planned" }),
      });
    } catch (failure) {
      reportStaleWrite(failure);
    }
  }
  await afterPhaseClose();
}

// Both directions are listed together: what this project waits on, and what
// waits on it. The server sends every link the project is an end of, with the
// other project's name already resolved.
function renderDependencies() {
  const list = $("dependency-list");
  const current = state.currentProjectId;
  list.innerHTML = "";

  if (state.plan.dependencies.length === 0) {
    list.appendChild(element("li", "muted", "No dependencies."));
  }
  for (const dep of state.plan.dependencies) {
    const waitsOnThis = dep.predecessor_project_id === current;
    const item = element("li", null, waitsOnThis
      ? `→ ${dep.successor_name} waits on this project`
      : `← waits on ${dep.predecessor_name}`);
    // Ghost, because the row is a fact being read and the button is the exception
    // you occasionally want -- the same weight the ✕ carries in the plan table.
    const remove = element("button", "btn-ghost", "Unlink");
    remove.onclick = async () => {
      await api(`/api/dependencies/${dep.id}`, { method: "DELETE" });
      await loadPlan();
    };
    item.appendChild(remove);
    list.appendChild(item);
  }

  const select = $("dep-other");
  const previous = select.value;
  select.innerHTML = "";
  // Every project but this one -- a project cannot depend on itself, and
  // offering it would only earn a 409.
  for (const project of state.projects.filter((p) => p.id !== current)) {
    const option = element("option", null,
      project.stage === "idea" ? `${IDEA_BADGE} ${project.name}` : project.name);
    option.value = project.id;
    select.appendChild(option);
  }
  select.value = previous;
}

// --- portfolio view ---------------------------------------------------------

// The swimlane name column: a quarter of the chart, held between 168px and 400px.
// Sized off the chart rather than the longest name, so the calendar's width never
// depends on the dataset; a name still too long keeps its ellipsis and tooltip.
// 168 is the floor a laptop already had; 400 stops an ultrawide spending on names.
const LANE_NAME_SHARE = 0.25;
const LANE_NAME_MIN_PX = 168;
const LANE_NAME_MAX_PX = 400;

// Width of the name column for this chart, read before `weekGrid` fits weeks.
function laneNamePx(chart) {
  const share = Math.round(chart.clientWidth * LANE_NAME_SHARE);
  return Math.min(Math.max(share, LANE_NAME_MIN_PX), LANE_NAME_MAX_PX);
}

// The name column of a lane. A cell of its own with the clickable title inside
// it, rather than the title being the cell: the title stays `fit-content`, so
// the underline and the click target are the name and not the empty half of the
// column beside it.
//
// The twisty goes in here beside the name rather than on the rows, because the
// name column is the one part of a lane that is always in the same place --
// the rows start wherever the project's dates put them, which on a paged window
// can be the far right of the chart or nowhere at all.
// The rail is identity, never meaning: which track this project belongs to, in
// the same hue the map paints that track's rings. The bar's fill still says how
// far along the work is and the dot below still says which rung it is on, so no
// vocabulary is spent -- what it buys is being able to see that three of the
// lanes are one programme, which a column of names cannot say.
//
// `trackPalette` is keyed off the whole dataset on both surfaces, so a project
// takes the same colour here as on the map. Untracked, and anything past the
// eighth track, take the grey it hands back rather than a hue nobody could tell
// from another.
function laneName(title, twisty, hue, meta) {
  const cell = element("div", "lane-name");
  // The name and the rung it is on, stacked, so the twisty and the rail keep
  // their own widths while the name still shrinks to its ellipsis.
  const text = element("div", "lane-name-text");
  text.append(...[title, meta].filter(Boolean));
  // A lane with a twisty carries its rail inside it; the tray's ghost has neither.
  cell.append(twisty || trackRail(hue), text);
  return cell;
}

function trackRail(hue) {
  const rail = element("div", "track-rail");
  rail.style.background = hue || "var(--faint)";
  return rail;
}

// The rung the ladder put this project on, said on the lane rather than left in
// the title's tooltip. The dot is the sidebar's own `.project-dot`, class and
// all: the map draws a rung as a circle, the picker as a dot, and this is the
// picker's dot -- one colour table, and this surface adds only its size.
//
// The rung is a pill in its own stage colours and the track is written in its
// rail's hue: grey 10.5px text was the first shape, and nobody saw either word.
// "1 phase late", beside the rung and never instead of it (decided 2026-12-11).
// A project whose first phase ran past its end while the second is under way
// reads `active`: the `overdue` rung waits for the whole runway. The count is
// V6's, worked out on the server by `validation.phases_late`, so this and the
// warning list cannot disagree. Nothing when nothing is late -- a "0 late" on
// every healthy project is noise.
function lateMark(project) {
  const count = Number(project && project.phases_late) || 0;
  if (!count) return null;
  const mark = element("span", "late-mark", `${count} phase${count === 1 ? "" : "s"} late`);
  mark.title = `${count === 1 ? "A phase is" : `${count} phases are`} past ${count === 1 ? "its" : "their"} end`
    + " date and not done (V6). Worked out from the plan and today's date; nothing is moved.";
  return mark;
}

function laneMeta(project, hue) {
  const meta = element("div", "lane-meta");
  const stage = element("span", `lane-stage stage-${project.derived_stage}`);
  stage.append(projectDot(project), stageWord(project));
  meta.appendChild(stage);
  const late = lateMark(project);
  if (late) meta.appendChild(late);
  const track = trackPath(project.track);
  if (track.length) {
    const word = element("span", "lane-track", track[0]);
    if (hue) word.style.color = hue;
    meta.appendChild(word);
  }
  return meta;
}

// Open this lane, or fold it back to one bar. A `<button>` rather than a div
// with a handler, so it is in the tab order and takes Enter and Space for free
// -- the same reason the sprint editor's rail grip is one.
//
// The track rail is inside the button, so the whole strip left of the name is the
// target: the 11px chevron alone was hard to hit.
function laneTwisty(project, open, hue) {
  const twisty = element("button", "lane-twisty");
  twisty.type = "button";
  twisty.append(trackRail(hue), element("span", "lane-chevron", open ? "▾" : "▸"));
  // Which lane this one belongs to, so the redraw it triggers can hand focus
  // back to its replacement. Without it the press destroys the element the
  // keyboard was on and focus falls to `<body>` -- from where the next Tab
  // starts at the top of the document and takes the view with it.
  twisty.dataset.project = String(project.id);
  twisty.setAttribute("aria-expanded", String(open));
  twisty.title = open
    ? `Fold ${project.name} back to one bar`
    : `Show every phase and checkpoint in ${project.name}`;
  twisty.onclick = () => {
    if (open) state.laneOpen.delete(project.id);
    else state.laneOpen.add(project.id);
    renderPortfolio();
  };
  return twisty;
}

// The folded lane: every phase of the project as one block, at its own dates,
// on a single row -- so the today line cuts through the phase the project is in,
// and a phase whose end has passed without being Done is red. The three things
// management asks of a row: which phase, are we behind, what is challenged.
//
// Not draggable, for the summary bar's old reason: a drag on this chart moves
// one phase, and the folded row is a reading, not a handle. Open the lane to move
// something. Red is V6 as the server decided it (`phase.overdue`), never a second
// copy of the rule here, and it is the only warning colour on the row -- a
// planned phase the calendar has already entered stays blue on purpose.
//
// The deliverable fraction the old bar was filled with now lives in each block's
// hover: it says how much is ticked, which is not when, and the row is about when.
function lanePhaseStrip(project, phases, view) {
  const strip = element("div", "lane-strip");
  const facts = `${laneSummary(project)}\n${completionNote(project)}`;
  const ordered = [...phases].sort((one, two) =>
    one.start_date.localeCompare(two.start_date));
  for (const phase of ordered) {
    const { from, to } = phaseSpan(phase, view);
    const left = Math.max(from, 0);
    const right = Math.min(to, view.totalDays);
    if (right <= left) continue;
    const kind = phase.overdue ? "overdue" : phase.status;
    const block = element("div", `lane-seg seg-${kind}`);
    block.style.left = `${left * view.pxPerDay}px`;
    // A hairline of gap between neighbours, so two blocks of one colour still
    // read as two phases.
    block.style.width = `${Math.max((right - left) * view.pxPerDay - 2, 2)}px`;
    block.classList.toggle("clip-start", from < 0);
    block.classList.toggle("clip-end", to > view.totalDays);

    const challenge = phaseChallenge(phase);
    if (challenge) block.appendChild(challengeTag("", "span"));
    block.appendChild(element("span", "lane-seg-name", phase.name));

    const said = phase.overdue
      ? `ended ${longDate(phase.last_weekday || phase.end_date)}, not Done`
      : STATUS_LABEL[phase.status] || phase.status;
    block.title = `${phase.name}\n${longDate(phase.start_date)} → `
      + `${longDate(phase.last_weekday || phase.end_date)} · ${said}`
      + (challenge ? `\n\nChallenge: ${challenge}` : "")
      + `\n\n${facts}\n\nOpen the lane to move a phase.`;
    strip.appendChild(block);
  }

  // The today line runs under the lanes, so on a solid block it would vanish
  // exactly where it matters. The strip draws its own short stroke over itself.
  const now = daysBetween(view.origin, parseDate(todayISO()));
  if (now >= 0 && now < view.totalDays) {
    const cut = element("span", "lane-now");
    cut.style.left = `${now * view.pxPerDay}px`;
    strip.appendChild(cut);
  }

  // Where the project lands, said at the end of the row. Read off the payload's
  // span, never the blocks on screen, for `laneSummary`'s reason. Red when any
  // phase of the project -- drawn or not -- is overdue.
  if (project.span_end) {
    const end = daysBetween(view.origin, parseDate(project.span_end));
    if (end >= 0 && end <= view.totalDays) {
      const late = state.portfolio.phases.some((phase) =>
        phase.project_id === project.id && phase.overdue);
      const tag = element("span", `lane-end${late ? " is-late" : ""}`,
        `ends ${longDate(project.span_end)}`);
      // After the last block when it fits; otherwise before the first, so a
      // project ending near the window's edge does not lose its date off it.
      // The width is estimated from the text because the tag is not laid out yet.
      const wide = tag.textContent.length * 6.6 + 12;
      const after = end * view.pxPerDay + 6;
      const first = Math.max(0, Math.min(...phases.map((phase) =>
        phaseSpan(phase, view).from)));
      if (after + wide <= view.totalDays * view.pxPerDay) {
        tag.style.left = `${after}px`;
      } else if (first * view.pxPerDay >= wide + 6) {
        tag.style.left = `${first * view.pxPerDay - wide - 6}px`;
        tag.classList.add("is-before");
      } else {
        tag.style.left = `${after}px`;
      }
      tag.title = late
        ? "A phase of this project has passed its end without being marked Done."
        : "The project's last phase end.";
      strip.appendChild(tag);
    }
  }
  return strip;
}

// "14 Dec 2026": the one way a date is written for reading, day first and the
// month as a word, so nobody's browser locale decides which number is the day.
function longDate(iso) {
  if (!iso) return "";
  const day = parseDate(iso);
  return `${day.getDate()} ${MONTH_SHORT[day.getMonth()]} ${day.getFullYear()}`;
}
const MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Who answers for the project, under its rung. Empty says so: the Portfolio
// draws committed work only, and a gap there is worth seeing (amendment 10).
function laneOwner(project) {
  const owner = (project.owner || "").trim();
  const line = element("div", `lane-owner${owner ? "" : " is-none"}`,
    owner || "no owner yet");
  line.title = owner ? `Owner: ${owner}` : "Nobody named as owner yet.";
  return line;
}

// The owner line, with the kind tag at its right end.
//
// Neither beside the title, where it pushed names into their ellipsis, nor on
// the rung line, where the stage pill left the 168px column no room and the
// track was cut to three letters. The owner is short or "no owner yet", so here
// the tag costs nothing, and at the column's edge it lines up down the lanes.
function laneFoot(project) {
  const foot = element("div", "lane-foot");
  foot.appendChild(laneOwner(project));
  const tag = kindTag(project.kind);
  if (tag) {
    const mark = element("span", "lane-kind", tag);
    mark.title = kindLabel(project.kind);
    foot.appendChild(mark);
  }
  return foot;
}

// The fraction as a whole number, and the two roundings that matter.
//
// **100% is only ever printed by a project that is actually complete**, and 0%
// only by one where nothing is: 199 of 200 rounds to 99, not to a finish that
// has not happened, and one of 200 rounds to 1 rather than reporting nothing
// started. Everything between is ordinary rounding. A percentage on a chart is
// read as a claim, and those two are the claims worth being exact about.
function percentText(fraction) {
  const percent = Math.round(fraction * 100);
  if (percent >= 100 && fraction < 1) return "99%";
  if (percent <= 0 && fraction > 0) return "1%";
  return `${percent}%`;
}

// What the number was read off, spelt out wherever there is room for a sentence.
// The arithmetic is not guessable from one figure -- phases as the frame,
// deliverables filling their own phase's share -- and a percentage nobody can
// account for is a percentage nobody trusts.
function completionNote(project) {
  if (project.completion === null || project.completion === undefined) {
    return "No phases yet, so there is nothing to measure against.";
  }
  return `${percentText(project.completion)} complete — each phase is an equal `
    + `share, filled by the deliverables named under it`
    + `\n${project.phases_done}/${project.phase_count} phases closed · `
    + `${project.deliverables_done}/${project.deliverables_total} deliverables ticked`;
}

// How far ahead the checkpoint strip looks. A fortnight because that is the
// cadence everything else here is planned on -- the sprint length, the drawer,
// the slice -- not because two weeks is a natural horizon for a roadmap.
const HORIZON_DAYS = 14;

// The four readings a chart of bars cannot give you: how much is committed, what
// the plans are aiming at next, whether anything has run past its dates, and how
// much has never been committed to at all.
//
// Every figure is read off a payload already in hand. Three come from
// `/api/portfolio`; **ideas come from `state.projects`**, and that is not an
// oversight -- `/api/portfolio` omits them deliberately ("an idea nobody has
// committed to does not belong on a delivery timeline"), so the count of what is
// *not* on this tab has to come from the list that holds everything. That list is
// the sidebar's and is loaded before any view renders.
//
// Nothing here derives a stage or reads a rule: `derived_stage` is the ladder's
// own answer, arriving on the payload.
function renderPortfolioHeadline() {
  const band = $("portfolio-headline");
  band.innerHTML = "";

  const tile = (caption, value, sub, tone) => {
    const box = element("div", `tile${tone ? ` tile-${tone}` : ""}`);
    box.appendChild(element("div", "tile-cap", caption));
    box.appendChild(element("div", "tile-num", String(value)));
    box.appendChild(element("div", "tile-sub", sub));
    return box;
  };

  // Committed is every project on this payload the ladder has not called done --
  // the payload is already every stage but `idea`, so this is the second half of
  // "committed and not finished".
  const live = state.portfolio.projects.filter(
    (project) => project.derived_stage !== "done");
  const dated = live.filter((project) => project.span_start && project.span_end);
  band.appendChild(tile("Committed", live.length,
    `${dated.length} on the calendar · ${live.length - dated.length} waiting for dates`));

  const soon = checkpointsAhead();
  const reached = soon.filter((mark) => mark.achieved).length;
  const projects = new Set(soon.map((mark) => mark.project_id)).size;
  band.appendChild(tile(`Checkpoints, next ${HORIZON_DAYS} days`, soon.length,
    soon.length
      ? `across ${projects} project(s) · ${reached} reached`
      : "nothing is being aimed at this fortnight",
    soon.length ? "live" : "quiet"));

  // The `overdue` rung, not V6 -- a rule about one project's phases belongs in
  // the project view, which is the standing decision in FR-2. So this counts
  // projects that have run out of runway with phases still open, or that have a
  // checkpoint past its date, and it will read 0 on a plan whose late work is
  // all mid-project phases. That is the honest reading of the field rather than
  // a second copy of a rule.
  const overdue = state.portfolio.projects.filter(
    (project) => project.derived_stage === "overdue");
  band.appendChild(tile("Overdue", overdue.length,
    overdue.length
      ? "out of runway, or past a checkpoint date"
      : "nothing has run past its dates",
    overdue.length ? "warn" : "quiet"));

  const ideas = state.projects.filter(
    (project) => project.derived_stage === "idea");
  band.appendChild(tile("Ideas", ideas.length, "captured, not committed to", "quiet"));

  renderWorkMix();
}

// **What sort of work the department is doing, counted on read.** The question
// a roadmap gets asked by people who do not read it daily -- "what are you
// working on" -- which the four tiles above cannot answer: they count how much
// and how late, never what.
//
// Counted off `state.projects`, the sidebar's list, because that is the only one
// holding ideas as well as committed work; the portfolio payload deliberately
// drops them. A direction nobody has taken up is exactly what somebody being
// shown the roadmap wants to hear about, so the count would be wrong without
// them.
//
// **Projects, never points.** A total of points per kind would be a
// points-per-day constant in disguise, which the capacity design rules out --
// and it would make a kind with one big project look like the whole department.
//
// Nothing is stored and nothing is remembered: the same numbers for everybody,
// derived from the rows and today, which is what keeps this the same genus as
// the overdue bell rather than a per-person view.
function renderWorkMix() {
  const band = $("portfolio-mix");
  band.innerHTML = "";
  const projects = state.projects;

  const box = element("div", "tile");
  box.appendChild(element("div", "tile-cap", "Work mix"));
  const row = element("div", "mix-row");

  for (const kind of kindsInUse(projects)) {
    const held = projects.filter((project) => (project.kind || "") === kind);
    const cell = element("div", `mix-cell${kind ? "" : " mix-quiet"}`);
    const mark = element("div", "mix-mark");
    // The map's tag, so the two surfaces cannot drift apart. Unclassified draws
    // the key's empty outline, the one place that shape is used outside the
    // legend -- on a node it draws nothing at all.
    mark.appendChild(element("span",
      `mix-tag${kind ? "" : " is-none"}`, kindTag(kind)));
    mark.appendChild(element("span", "mix-num", String(held.length)));
    cell.appendChild(mark);
    cell.appendChild(element("span", "mix-label", kindLabel(kind)));

    // Where that kind sits on the ladder, as the stage ramp's own colours. No
    // new vocabulary: the same rungs the dots and the nodes wear, read across a
    // kind instead of across a track. A kind nobody has used draws no bar
    // rather than an empty frame.
    if (held.length) {
      const bar = element("div", "mix-bar");
      for (const rung of MIX_RUNGS) {
        const count = held.filter(
          (project) => project.derived_stage === rung).length;
        if (!count) continue;
        const part = element("span", `mix-seg stage-${rung}`);
        part.style.flexGrow = String(count);
        part.title = `${count} ${STAGE_WORD[rung] || rung}`;
        bar.appendChild(part);
      }
      cell.appendChild(bar);
    }
    row.appendChild(cell);
  }

  box.appendChild(row);
  band.appendChild(box);
}

// The ladder's order, for the mix bars. Every rung a project can be on, so the
// segments of one bar always add up to the number above them -- a bar missing a
// rung would be a bar that lied about its own count.
const MIX_RUNGS = ["idea", "planning", "planned", "dated", "active", "overdue",
                   "ready", "done"];

// The dated checkpoints falling inside the horizon, in date order. Read off the
// portfolio payload, which already carries every dated checkpoint on a committed
// project -- so an undated one is absent here for the same reason it draws no
// diamond on the chart.
function checkpointsAhead() {
  const from = formatDate(new Date());
  const to = shiftDate(from, HORIZON_DAYS);
  return (state.portfolio.milestones || [])
    .filter((mark) => mark.target_date >= from && mark.target_date < to)
    .sort((a, b) => a.target_date.localeCompare(b.target_date));
}

// The fortnight ahead as a day strip, one diamond per checkpoint.
//
// The chart below already draws every one of these, spread across as many lanes
// as there are projects -- which is exactly why they are hard to read as a set.
// This is the same marks on one dated line, and it is the one question a plan
// gets asked most often: what is supposed to land next.
//
// Read-only, like the fortnight drawer: a checkpoint is reached in the project
// view, where the record is kept.
function renderCheckpointHorizon() {
  const strip = $("checkpoint-horizon");
  const marks = checkpointsAhead();
  // `.horizon` sets `display`, so the attribute alone would not hide it -- the
  // stylesheet carries the `[hidden]` guard that makes this work.
  strip.hidden = marks.length === 0;
  strip.innerHTML = "";
  if (!marks.length) return;

  const named = new Map(state.portfolio.projects.map(
    (project) => [project.id, project.name]));
  const byDate = new Map();
  for (const mark of marks) {
    if (!byDate.has(mark.target_date)) byDate.set(mark.target_date, []);
    byDate.get(mark.target_date).push(mark);
  }

  const caption = element("div", "horizon-cap");
  caption.appendChild(element("div", "horizon-title", `Next ${HORIZON_DAYS} days`));
  caption.appendChild(element("div", "hint", "What the plans are aiming at"));
  strip.appendChild(caption);

  const days = element("div", "horizon-days");
  const today = formatDate(new Date());
  for (let index = 0; index < HORIZON_DAYS; index += 1) {
    const iso = shiftDate(today, index);
    const date = parseDate(iso);
    const weekend = date.getDay() === 0 || date.getDay() === 6;
    const cell = element("div", `horizon-day${weekend ? " is-weekend" : ""}`
      + `${index === 0 ? " is-today" : ""}`);
    cell.appendChild(element("div", "horizon-date", weekdayDate(iso)));

    for (const mark of byDate.get(iso) || []) {
      const hit = element("div", `horizon-mark${mark.achieved ? " reached" : ""}`);
      hit.appendChild(element("div", "milestone-diamond"));
      hit.appendChild(element("div", "horizon-name", mark.name));
      hit.title = `${mark.name}\n${named.get(mark.project_id) || ""}\n`
        + `${weekdayDate(iso)} — ${mark.achieved ? "reached" : "not reached yet"}`;
      cell.appendChild(hit);
    }
    days.appendChild(cell);
  }
  strip.appendChild(days);
}

// What a redraw of this chart destroys and cannot put back by itself.
//
// `renderPortfolio` empties `#portfolio-chart` and builds it again, so the scroll
// box around it loses the place you had paged to -- fold one lane and the chart
// snaps back to the first week of the window. Focus goes the same way: the
// twisty you pressed no longer exists, focus falls to `<body>`, and the next Tab
// starts at the top of the document rather than beside the lane you were reading.
//
// Both are saved and put back **synchronously, inside the same call**. A restore
// on a timer is a visible jump and back.
function portfolioPlace() {
  const box = $("portfolio-scroll");
  const held = document.activeElement;
  return {
    left: box ? box.scrollLeft : 0,
    // Only a lane twisty is worth chasing: it is the one control on this chart
    // that both takes focus and is rebuilt under it.
    twisty: held && held.classList && held.classList.contains("lane-twisty")
      ? held.dataset.project
      : null,
  };
}

function restorePortfolioPlace(place) {
  const box = $("portfolio-scroll");
  // Clamped by the browser if the new chart is narrower than the old one, which
  // is the honest answer -- there is no place left to go back to.
  if (box) box.scrollLeft = place.left;
  if (!place.twisty) return;
  const twisty = document.querySelector(
    `.lane-twisty[data-project="${place.twisty}"]`);
  if (twisty) twisty.focus();
}

function renderPortfolio() {
  const place = portfolioPlace();
  renderPortfolioHeadline();
  renderCheckpointHorizon();
  renderWindowBar($("portfolio-window"));
  renderPortfolioDependencies();
  const chart = $("portfolio-chart");
  chart.innerHTML = "";
  chart.style.width = "";
  const { projects, phases, unscheduled } = state.portfolio;

  if (phases.length === 0) {
    chart.appendChild(element("p", "muted",
      unscheduled.length
        ? "Nothing is scheduled yet — drag a project from above onto a week."
        : "Nothing planned yet."));
  }

  const view = resolveWindow();
  // The swimlane names get a column of their own, left of the calendar. They used
  // to be a row above each lane's bars, which put every name on the gridlines and
  // under the today line -- the one marker on this chart that is deliberately 2px
  // of near-black ink, so it cut straight through whichever name it landed on.
  // A column also means the names line up as a list you can scan, which is how
  // you find a lane among a dozen.
  view.gutterPx = laneNamePx(chart);
  const visible = phases.filter((phase) => inWindow(phase, view));
  // Said beside the lane count rather than above the ruler, where it was a
  // paragraph of air between the controls and the calendar.
  const offWindow = phases.length - visible.length;

  // Drawn even with nothing on it: the empty grid is the drop target for the
  // tray, and a dataset where nothing is dated yet is exactly when you need it.
  const body = weekGrid(chart, view, portfolioRuler);
  const now = todayLine(view);
  if (now) body.appendChild(now);

  // Checkpoints, per lane. Grouped once rather than filtered per project: the
  // payload is flat because a milestone belongs to a project and not to a
  // phase, which is the one thing the chart cannot read off a bar.
  const checkpoints = new Map();
  for (const milestone of state.portfolio.milestones || []) {
    if (!checkpoints.has(milestone.project_id)) checkpoints.set(milestone.project_id, []);
    checkpoints.get(milestone.project_id).push(milestone);
  }

  // Keyed off `state.projects` -- every project there is, ideas included -- and
  // not off the projects this chart draws. Same rule the map follows and for the
  // same reason: a colour must not move because a project got dated, left the
  // window, or was filtered out somewhere else.
  const palette = trackPalette(state.projects);

  // Bars decide which lanes exist, as they always have. A project whose work
  // is all off-window keeps its checkpoints off-window with it rather than
  // opening a lane holding nothing but a diamond.
  //
  // Grouped by tier, 1 first and untiered last. `sort` is stable, so inside a
  // tier the server's order (stage, start date) stands. Display only.
  const laned = projects
    .filter((project) => visible.some((phase) => phase.project_id === project.id))
    .sort((a, b) => tierRank(a) - tierRank(b));

  const drawn = [];
  let heading = null;
  for (const project of laned) {
    const own = visible.filter((phase) => phase.project_id === project.id);
    const tier = project.tier ?? 0;
    if (tier !== heading) {
      heading = tier;
      body.appendChild(tierHeading(tier,
        laned.filter((other) => (other.tier ?? 0) === tier).length));
    }
    drawn.push(project.id);

    const lane = element("div", "lane");
    const title = element("div", "lane-title", project.name);
    // The way from a bar you are reading to the plan behind it. Same affordance
    // as the ruler's week cells -- a div with a tabIndex rather than a button,
    // so it keeps the lane's own type -- and the same wording pattern on the
    // tooltip. It is a read, so nothing about the chart is disturbed by it.
    title.title = `${laneSummary(project)}\n\nClick to open this project.`;
    title.tabIndex = 0;
    title.onclick = () => openProject(project.id);
    title.onkeydown = (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      openProject(project.id);
    };
    const open = state.laneOpen.has(project.id);
    lane.classList.toggle("open", open);
    const hue = palette.get(trackPath(project.track)[0]);
    const name = laneName(title, laneTwisty(project, open, hue), hue, laneMeta(project, hue));
    name.querySelector(".lane-name-text").appendChild(laneFoot(project));
    lane.appendChild(name);
    // One row per plan row inside the lane, the same shape and the same
    // components as the project timeline: a bar for a phase, a one-mark lane for
    // a checkpoint, interleaved on the shared `sort_order`. Every checkpoint in
    // one strip above the bars was the first shape here too, and it read as
    // "these come first" -- while a lane's bars have always been in `sort_order`
    // (`db.list_all_phases`), so the sequence was already the thing the rows say.
    // The lane grows by a row per dated checkpoint, which is what it costs.
    const marks = milestoneMarks(checkpoints.get(project.id), view).marks;
    const placed = markIndex(marks);
    // The rows go in the lane's second column, beside the name rather than under
    // it. Bars still measure from the column's own left edge, which is where the
    // calendar starts, so nothing about how one is placed changed.
    const rows = element("div", "lane-rows");
    if (!open) {
      // Two rows at most, and usually one: the span, then every checkpoint on a
      // single strip. That strip is the shape `milestoneLane` and
      // `stackMilestoneLanes` were kept alive for after interleaving left them
      // with one mark per row and nothing to stack -- "the cheap way back if a
      // compact all-checkpoints strip is ever wanted". This is it, and the sweep
      // below has a real input again.
      rows.appendChild(lanePhaseStrip(project, own, view));
      if (marks.length) rows.appendChild(milestoneLane(marks));
    } else {
      for (const row of mergePlanRows(own, checkpoints.get(project.id))) {
        if (row.kind === "phase") {
          const bar = phaseBar(row.item, view, false);
          bar.classList.add("draggable");
          bar.title += "  (drag to move; hold Alt for day steps)";
          makeDraggable(bar, row.item, view);
          rows.appendChild(bar);
        } else if (placed.has(row.item.id)) {
          rows.appendChild(milestoneLane([placed.get(row.item.id)]));
        }
      }
    }
    lane.appendChild(rows);
    body.appendChild(lane);
  }

  // The lanes actually on screen, not every committed project: a track whose
  // work is all off-window has no rail here to explain.
  renderTrackKey(palette, projects.filter((project) => drawn.includes(project.id)));
  renderLaneControls(drawn, offWindow);
  // Every lane at once, now that they are all attached and have a layout.
  stackMilestoneLanes(chart);
  fitBarText(chart);
  renderTray(body, view);
  renderPlacementUndo();
  // Redrawn from the slice already in hand: the chart moving underneath it
  // does not change which fortnight you opened.
  renderFortnightDrawer();

  // Last, once everything that decides the chart's width is attached.
  restorePortfolioPlace(place);
}

// The header row over one tier's lanes: its pip, its name, how many lanes.
function tierHeading(tier, count) {
  const row = element("div", `lane-tier tier-${tier}`);
  row.appendChild(element("span", "lane-tier-pip", tier ? String(tier) : "?"));
  row.appendChild(element("span", "lane-tier-name", tier ? `Tier ${tier}` : "Untiered"));
  row.appendChild(element("span", "lane-tier-count",
    `${count} lane${count === 1 ? "" : "s"}`
    + (tier ? "" : " · nobody has ranked these yet")));
  return row;
}

// What the rails stand for. Only the tracks with a lane on this chart are
// listed -- the map's legend keys the whole dataset because the map draws the
// whole dataset, while a rail here belongs to a swimlane and a track with no
// swimlane has no rail to explain.
//
// The colours still come from the whole-dataset palette, so this narrows what is
// *listed* without moving what anything is *painted*. The greys are claimed only
// when something is wearing one.
function renderTrackKey(palette, drawnProjects) {
  const key = $("track-key");
  key.innerHTML = "";

  const roots = [...new Set(drawnProjects
    .map((project) => trackPath(project.track)[0]))];
  const named = roots.filter(Boolean).sort();
  if (!named.length && !roots.length) return;

  key.appendChild(element("span", "filter-caption", "Track"));
  const entry = (name, hue, tooltip) => {
    const item = element("span", "track-key-item");
    const swatch = element("span", "track-key-swatch");
    swatch.style.background = hue || "var(--faint)";
    item.append(swatch, element("span", "track-key-name", name));
    item.title = tooltip;
    key.appendChild(item);
  };

  for (const name of named) {
    const hue = palette.get(name);
    entry(name, hue, hue
      ? `${name} — the same colour this track wears on the map.`
      : `${name} — past the eighth track, so it takes the grey rather than a `
        + "hue nobody could tell from another.");
  }
  if (roots.some((root) => !root)) {
    entry("untracked", null, "Projects with no track written down.");
  }
}

// One button for the whole chart, beside the count of what it is showing.
// Twelve lanes means twelve twisties, and the gesture this tab is for -- read
// the department, then open the one project you are asking about -- starts with
// all of them one way.
//
// Built here rather than wired in `bindEvents` because its label is a reading of
// the state: it says the thing it will do next, so with any lane open it offers
// to collapse. Only the lanes actually **drawn** are counted, so a project whose
// work is all off-window is neither counted nor opened by it.
function renderLaneControls(drawn, offWindow = 0) {
  const bar = $("lane-controls");
  bar.innerHTML = "";
  // Before the early return: a window with every lane off it still has to say so.
  const note = offWindow > 0
    ? element("span", "muted", `${offWindow} scheduled phase(s) outside this window`)
    : null;
  if (drawn.length === 0) {
    if (note) bar.appendChild(note);
    return;
  }

  const openCount = drawn.filter((id) => state.laneOpen.has(id)).length;
  const collapse = openCount > 0;
  const button = element("button", null, collapse ? "Collapse all" : "Expand all");
  button.type = "button";
  button.title = collapse
    ? "Fold every lane back to one bar per project"
    : "Show every phase and checkpoint in every lane";
  button.onclick = () => {
    // Collapsing clears the whole set rather than the drawn ids, so paging the
    // window cannot leave a lane open off-screen and make the next press read
    // "Collapse all" with nothing on screen open.
    if (collapse) state.laneOpen.clear();
    else for (const id of drawn) state.laneOpen.add(id);
    renderPortfolio();
  };
  bar.append(button, element("span", "muted",
    `${drawn.length} lane(s) · ${openCount} open`));
  if (note) bar.append(element("span", "muted", "·"), note);
}

// Moves a bar's text beside the bar when the bar is too short to hold it.
// Only where the text then fits before the chart's edge; otherwise it stays
// clipped and the tooltip carries it. Needs layout, so it runs after attach.
function fitBarText(root) {
  for (const bar of root.querySelectorAll(".bar")) {
    const text = bar.querySelector(".bar-text");
    if (!text || bar.scrollWidth <= bar.clientWidth) continue;
    const room = bar.parentElement.getBoundingClientRect().right
      - bar.getBoundingClientRect().right;
    if (text.offsetWidth + 6 <= room) bar.classList.add("text-outside");
  }
}

// The lane's own dates, which its bars cannot say between them: each bar carries
// one phase, and the span is the question the Portfolio tab exists to answer.
//
// Every number here is read off the payload, never derived from the bars on
// screen -- a lane only draws the phases inside the current window, so measuring
// those would make the same project report different dates as you page the
// chart. `validation.project_span` owns the arithmetic.
function laneSummary(project) {
  const dates = project.span_start && project.span_end
    ? `${longDate(project.span_start)} → ${longDate(project.span_end)}`
    : "no dates yet";
  return `${project.name}\n${dates} · ${project.phase_count} phase(s) · `
    + `${project.total_points} pts\n${STAGE_BADGE[project.derived_stage] || ""} `
    + `${stageWord(project)}`;
}

// Work that is estimated but undated, waiting to be dropped onto the grid. The
// project view is where a plan is shaped -- weeks, points, phase order -- and
// this is where that shape gets a date, without retyping any of it.
function renderTray(body, view) {
  const { unscheduled, unscheduled_count: pending } = state.portfolio;
  const tray = $("portfolio-tray");
  $("tray-section").hidden = unscheduled.length === 0;
  $("tray-count").textContent = `${pending} phase(s)`;
  tray.innerHTML = "";

  for (const entry of unscheduled) {
    const chip = element("div", "tray-chip");
    chip.appendChild(element("span", "tray-name", entry.project_name));
    chip.appendChild(element("span", "muted",
      `${entry.phases.length} phase(s) · ${entry.total_weeks}w · ${entry.total_points} pts`));
    // What the drop will and will not touch, spelled out before you commit to it.
    if (entry.scheduled_count) {
      chip.appendChild(element("span", "tray-note",
        `${entry.scheduled_count} dated phase(s) stay put`));
    }
    if (entry.start_date) {
      chip.appendChild(element("span", "tray-note",
        `starts ${longDate(entry.start_date)} — dropping moves it`));
    }
    chip.title = `${entry.project_name}\n`
      + entry.phases.map((phase) =>
        `  ${phase.name} — ${phase.duration_weeks}w, ${phase.effort_points} pts`).join("\n")
      + "\n\nDrag onto a week to place. Hold Alt for single days.";
    makeTrayDraggable(chip, entry, body, view);
    tray.appendChild(chip);
  }
}

// --- the drag readout -------------------------------------------------------

// The date you are about to drop on, pinned to the cursor.
//
// Both drags already wrote it into the thing being dragged, and that is where it
// failed: a bar is exactly as wide as its phase, so at the 22px/week floor a
// two-week bar is 44px and the text is clipped to nothing -- in precisely the
// case where the readout matters. Alt then moves it by a few pixels, so the
// gesture that most needs a date had the least room to print one.
//
// `position: fixed`, so clientX/clientY land it without any scroll arithmetic;
// the portfolio chart sits in a scroll container and the pill deliberately does
// not live in it.
const DRAG_PILL_OFFSET = 14;

let dragPill = null;

function showDragPill(event, text) {
  if (!dragPill) {
    dragPill = element("div", "drag-pill");
    document.body.appendChild(dragPill);
  }
  dragPill.textContent = text;
  dragPill.style.left = `${event.clientX + DRAG_PILL_OFFSET}px`;
  dragPill.style.top = `${event.clientY + DRAG_PILL_OFFSET}px`;
}

function hideDragPill() {
  if (dragPill) dragPill.remove();
  dragPill = null;
}

// Alt is what drops the snap from a week to a single day, and coming off a
// Monday deliberately is the only reason to hold it -- so that is exactly when
// the weekday is worth printing.
function dropLabel(iso, altKey) {
  if (!altKey) return longDate(iso);
  return `${longDate(iso)} · ${parseDate(iso).toLocaleDateString(
    "en-GB", { weekday: "short" })}`;
}

// How far the pointer has to travel before a press on a chip counts as a drag.
// A placement dates every undated phase in a project, so it has to come from a
// deliberate gesture: without this, a few pixels of hand shake during a click
// reads as a drag to the left edge and files the project at the start of the
// window. Bars do not need it -- their snap is relative to where they already
// are, so a twitch resolves to a zero-day move and writes nothing.
const DRAG_ARM_PX = 4;

// The portfolio-side twin of the project view's "Lay out" button: the drop
// writes the project start date you let go on, then asks the server to stack
// the undated phases from it. Still nothing automatic -- the date comes from
// the gesture, and only the phases with no date of their own move.
function makeTrayDraggable(chip, entry, body, view) {
  chip.onmousedown = (event) => {
    event.preventDefault();
    const from = { x: event.clientX, y: event.clientY };
    // Half a week minimum so a project of tiny phases is still grabbable.
    const span = Math.max(entry.total_weeks * 7, 3.5);
    let lane = null;
    let ghost = null;
    let dropDay = null;

    // A ghost lane rather than a floating element: the bar lands on the same
    // gridlines the real ones use, so the week you are about to pick is read
    // off the ruler instead of guessed. Built on arming, not on mousedown, so
    // an unarmed press leaves the chart untouched.
    //
    // **First row, not last.** It was appended, which put it under however many
    // lanes the chart already had -- on a real dataset that is below the fold, so
    // the one thing the gesture is aimed at was the one thing you could not see.
    // At the top it sits directly under the tray the chip came from, whatever the
    // chart has grown to. The rows below shift down by a row while the drag is
    // live; the placement is horizontal, so that costs the gesture nothing.
    const arm = () => {
      lane = element("div", "lane lane-ghost");
      lane.appendChild(laneName(element("div", "lane-title", entry.project_name)));
      const rows = element("div", "lane-rows");
      ghost = element("div", "bar tray-ghost");
      rows.appendChild(ghost);
      lane.appendChild(rows);
      // The today line is in here too and is positioned, so DOM order costs it
      // nothing -- it stays over the bars either way.
      body.insertBefore(lane, body.firstChild);
      chip.classList.add("dragging");
    };

    const onMove = (moveEvent) => {
      if (!lane) {
        const travelled = Math.hypot(moveEvent.clientX - from.x, moveEvent.clientY - from.y);
        if (travelled < DRAG_ARM_PX) return;
        arm();
      }
      // The body's box starts at the name column, which the calendar does not:
      // the gutter comes off before the pointer is turned into a day, or every
      // drop would land a column's worth of weeks early.
      const rect = body.getBoundingClientRect();
      const raw = (moveEvent.clientX - rect.left - (view.gutterPx || 0))
        / view.pxPerDay;
      // Whole weeks by default, matching how bars are dragged; Alt for a
      // project that has to begin mid-week.
      const snapped = moveEvent.altKey ? Math.round(raw) : Math.round(raw / 7) * 7;
      dropDay = Math.min(Math.max(snapped, 0), view.totalDays - 1);
      placeBar(ghost, dropDay, dropDay + span, view);
      const landing = formatDate(addDays(view.origin, dropDay));
      ghost.textContent = `${entry.project_name} → ${landing}`;
      showDragPill(moveEvent, dropLabel(landing, moveEvent.altKey));
    };

    const onUp = async () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      hideDragPill();
      chip.classList.remove("dragging");
      if (lane) lane.remove();
      // A press that never armed is a click, and a click must not schedule
      // anything -- a date this consequential only comes from a real drag.
      if (dropDay === null) return;

      const startDate = formatDate(addDays(view.origin, dropDay));
      try {
        await api(`/api/projects/${entry.project_id}`, {
          method: "PUT",
          body: JSON.stringify({
            start_date: startDate,
            expect: { start_date: entry.start_date },
          }),
        });
        // The layout call reports exactly which phases it dated, which together
        // with the project's previous start is the whole of what this drop
        // changed -- so the undo below is an exact inverse, not a guess.
        const result = await api(`/api/projects/${entry.project_id}/layout`,
          { method: "POST" });
        state.lastPlacement = {
          projectId: entry.project_id,
          projectName: entry.project_name,
          startDate,
          previousStart: entry.start_date,
          phaseIds: Object.keys(result.placements),
          // Kept whole, not just the ids: the undo states each date it is
          // clearing, so a phase re-dated by someone else after the drop is
          // refused rather than blanked.
          placements: result.placements,
        };
      } catch (failure) {
        alert(`Could not place ${entry.project_name}: ${failure.message}`);
      }
      await loadPortfolio();
    };

    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };
}

// One drop writes a date to a whole run of phases, so undoing it by hand means
// clearing them one at a time in the project view. This offers the reversal
// while the client still remembers what the drop did.
function renderPlacementUndo() {
  const bar = $("place-undo");
  const last = state.lastPlacement;
  bar.innerHTML = "";
  bar.hidden = !last;
  if (!last) return;

  bar.appendChild(element("span", null,
    `Placed ${last.projectName} at ${last.startDate} — `
    + `${last.phaseIds.length} phase(s) dated.`));

  const undo = element("button", null, "Undo");
  undo.onclick = undoPlacement;
  bar.appendChild(undo);

  const dismiss = element("button", null, "Dismiss");
  dismiss.onclick = () => {
    state.lastPlacement = null;
    renderPlacementUndo();
  };
  bar.appendChild(dismiss);

  bar.appendChild(element("span", "muted", "Reloading the page loses this."));
}

// The exact inverse of the drop: blank the phases it dated -- and only those,
// so a half-placed project keeps the dates it already had -- then put the
// project's own start date back to whatever it was, empty included.
async function undoPlacement() {
  const last = state.lastPlacement;
  if (!last) return;
  try {
    for (const phaseId of last.phaseIds) {
      await api(`/api/phases/${phaseId}`, {
        method: "PUT",
        body: JSON.stringify({
          start_date: "",
          expect: { start_date: (last.placements || {})[phaseId] },
          // Amendment 15: clearing a committed date needs a reason, and this
          // one is the Undo that was pressed.
          reason: "Undid a placement on the Portfolio",
        }),
      });
    }
    await api(`/api/projects/${last.projectId}`, {
      method: "PUT",
      body: JSON.stringify({
        start_date: last.previousStart,
        expect: { start_date: last.startDate },
        reason: "Undid a placement on the Portfolio",
      }),
    });
  } catch (failure) {
    alert(`Could not undo: ${failure.message}`);
  }
  state.lastPlacement = null;
  await loadPortfolio();
}

// Dependencies are drawn as a list rather than arrows between swimlanes: a link
// can point at an idea, which has no bar to draw an arrow to. Ordered as linked,
// which is the order the server returns.
function renderPortfolioDependencies() {
  const list = $("portfolio-dep-list");
  const { dependencies, warnings } = state.portfolio;
  const count = $("portfolio-dep-count");
  list.innerHTML = "";

  const violated = new Map();
  for (const warning of warnings) {
    violated.set(`${warning.related_project_id}->${warning.project_id}`, warning);
  }
  count.textContent = dependencies.length;
  count.className = violated.size ? "pill pill-warn" : "pill";

  if (dependencies.length === 0) {
    list.appendChild(element("li", "muted", "No dependencies between projects."));
    return;
  }
  for (const dep of dependencies) {
    const item = element("li", null,
      `${dep.predecessor_name} → ${dep.successor_name}`);
    const warning = violated.get(
      `${dep.predecessor_project_id}->${dep.successor_project_id}`);
    if (warning) {
      item.appendChild(ruleChip("V2"));
      item.appendChild(element("span", "muted", warning.message));
    }
    list.appendChild(item);
  }
}

function makeDraggable(bar, phase, view) {
  bar.onmousedown = (event) => {
    event.preventDefault();
    const startX = event.clientX;
    const { from, to } = phaseSpan(phase, view);
    // The name span when there is one, so the readout follows the text beside a
    // short bar and the challenge tag survives the drag.
    const text = bar.querySelector(".bar-text") || bar;
    const label = text.textContent;
    let dayDelta = 0;
    bar.classList.add("dragging");

    const onMove = (moveEvent) => {
      const rawDelta = (moveEvent.clientX - startX) / view.pxPerDay;
      // Land on a column edge so the drop point is readable off the grid.
      // Alt drops back to whole days for a phase that must start mid-week.
      dayDelta = moveEvent.altKey
        ? Math.round(rawDelta)
        : Math.round((from + rawDelta) / 7) * 7 - from;
      // Re-clip as it moves, so dragging a bar off the edge of the window
      // shortens it against the boundary instead of overflowing the chart.
      placeBar(bar, from + dayDelta, to + dayDelta, view);
      const landing = shiftDate(phase.start_date, dayDelta);
      text.textContent = dayDelta === 0 ? label : `${label} → ${landing}`;
      showDragPill(moveEvent, dropLabel(landing, moveEvent.altKey));
    };

    const onUp = async () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      hideDragPill();
      bar.classList.remove("dragging");
      text.textContent = label;
      if (dayDelta === 0) return;
      // Only this phase moves. Dependents stay put and start warning instead.
      try {
        await api(`/api/phases/${phase.id}`, {
          method: "PUT",
          body: JSON.stringify({
            start_date: shiftDate(phase.start_date, dayDelta),
            expect: { start_date: phase.start_date },
          }),
        });
      } catch (failure) {
        reportStaleWrite(failure);
      }
      await loadPortfolio();
    };

    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };
}

// --- fortnight slice --------------------------------------------------------

// One fortnight of the roadmap, drawn as a day-resolution strip of phase bars
// over a list of deliverables. Two layers because that is what the schema has,
// not as a design preference: a phase carries dates and can be placed on a time
// axis, while a deliverable carries none and cannot be placed on one at all.
//
// Divs on a CSS grid rather than SVG. The two charts this sits beside are divs
// on a week grid; the map is the one hand-rolled SVG in the codebase and this
// is not the map.
//
// The component reads and never writes. It is handed a slice and draws it --
// no fetching, no opening, no closing. `compact` is what the drawer passes:
// the same DOM at tighter metrics, so the drawer and the eventual sprint tab
// cannot drift into two different pictures of one fortnight.
//
// Points are drawn **whole, on the bar**, and the part of a phase that falls
// inside the window is carried by the bar's width and nothing else. There is no
// windowed points total here and there must not be one.

const BAND_NOTE = {
  overdue: "ended before this fortnight and is still open",
  window: "in this fortnight",
  lead_out: "starts in the lead-out week",
};

// "7 Sep": day first, the app's own month names -- a browser's "en-GB" writes
// "Sept", which would put two spellings on one screen.
const shortDate = (iso) => {
  const day = parseDate(iso);
  return `${day.getDate()} ${MONTH_SHORT[day.getMonth()]}`;
};

// The strip is the fortnight plus its lead-out, so it is measured off the
// window rather than assumed: the server owns how long either half is.
const sliceDays = (window) =>
  daysBetween(parseDate(window.start), parseDate(window.lead_out_end)) + 1;

const dayIndex = (window, iso) =>
  daysBetween(parseDate(window.start), parseDate(iso));

function renderSprintSlice(container, slice, { compact = false } = {}) {
  const { window, lanes } = slice;
  const milestones = slice.milestones || [];
  const days = sliceDays(window);
  container.innerHTML = "";
  container.classList.add("slice");
  container.classList.toggle("slice-compact", compact);
  container.style.setProperty("--slice-days", days);

  container.appendChild(sliceHeading(window));

  const strip = element("div", "slice-strip");
  strip.appendChild(sliceRuler(window, days));
  // Checkpoints are fed in after the lanes so the strip's own colour order is
  // untouched; a project with a checkpoint but no phase in the window takes the
  // next hue rather than none.
  const colours = laneColours([...lanes, ...milestones]);

  const body = element("div", "slice-body");
  body.appendChild(sliceBackdrop(window, days));
  // Absent rather than parked off-screen when today is not on the strip: a
  // line at an edge would read as "today is here", which is the one thing it
  // must never say.
  if (window.today) body.appendChild(sliceTodayLine(window, days));
  for (const lane of lanes) {
    body.appendChild(sliceLane(lane, window, days, colours.get(lane.project_id)));
  }
  strip.appendChild(body);
  container.appendChild(strip);

  // A fortnight with no phase in it can still have a checkpoint dated in it --
  // the checkpoint carries its own date, so it is in scope on its own. The
  // message still says the strip is empty, and the list below says what is not.
  if (lanes.length === 0) {
    container.appendChild(element("p", "muted",
      "Nothing scheduled in this fortnight."));
  } else {
    container.appendChild(sliceDeliverables(lanes, colours));
  }
  container.appendChild(sliceMilestones(milestones, colours));
}

// One colour per project, so several lanes of one project read as one project
// and its neighbour reads as somebody else's. It is **identity, not meaning**:
// the bar fill still says status and the one red still says overdue, which is
// why the colour goes on the row's rail, its name and a wash faint enough to
// leave the weekend shading showing through, and never on the bar.
//
// Assigned in order of first appearance rather than by project id, so adjacent
// rows differ: `TRACK_HUES` is sequenced for exactly that -- neighbouring pairs
// -- and lanes sort by band then project, so first-appearance order is the
// order down the strip. The cost is that a project can take a different colour
// in a different fortnight. Accepted: this panel is one fortnight read on its
// own, and the alternative -- a stable hash -- lets two adjacent rows collide,
// which is the thing being fixed.
//
// The eight are the map's, deliberately reused rather than a second palette
// invented: they are already checked for the three common colour-blindnesses
// against a 3:1 floor. They mean *track* on the map, but the map is a different
// picture and this panel draws no tracks at all, so nothing is being said twice
// in one place. A ninth project in one fortnight wraps, which is one more than
// the real dataset has ever put in a fortnight.
function laneColours(lanes) {
  const colours = new Map();
  for (const lane of lanes) {
    if (colours.has(lane.project_id)) continue;
    colours.set(lane.project_id, TRACK_HUES[colours.size % TRACK_HUES.length]);
  }
  return colours;
}

function sliceHeading(window) {
  const head = element("div", "slice-head");
  head.appendChild(element("strong", null,
    `${shortDate(window.start)} – ${shortDate(window.end)}`));
  head.appendChild(element("span", "muted",
    `lead-out to ${shortDate(window.lead_out_end)}`));
  // A fortnight always starts on a Monday. Saying so when the date you asked
  // for was not one is cheaper than silently drawing a different fortnight.
  if (window.requested_start !== window.start) {
    head.appendChild(element("span", "muted",
      `snapped back from ${shortDate(window.requested_start)}`));
  }
  return head;
}

function sliceRuler(window, days) {
  const ruler = element("div", "slice-ruler");
  const origin = parseDate(window.start);
  for (let index = 0; index < days; index += 1) {
    const day = addDays(origin, index);
    const cell = element("div", sliceDayClass(window, day, index, "slice-tick"),
      String(day.getDate()));
    cell.title = day.toLocaleDateString(
      "en-GB", { weekday: "long", day: "numeric", month: "long" });
    ruler.appendChild(cell);
  }
  return ruler;
}

// Weekends and the lead-out are shading rather than anything positional, so
// they are one layer behind the lanes instead of a class on every bar.
function sliceBackdrop(window, days) {
  const backdrop = element("div", "slice-backdrop");
  const origin = parseDate(window.start);
  for (let index = 0; index < days; index += 1) {
    const day = addDays(origin, index);
    backdrop.appendChild(
      element("div", sliceDayClass(window, day, index, "slice-day")));
  }
  return backdrop;
}

function sliceDayClass(window, day, index, base) {
  const weekend = day.getDay() === 0 || day.getDay() === 6;
  // The fortnight is the first 14 columns; everything past it is the lead-out,
  // and the first of those carries the divider.
  const leadOut = index >= 14;
  // Today's whole column is shaded, alongside the line that marks the day
  // exactly. The line says *where* today is to the day; the shading is what you
  // find without looking for it. `window.today` is already null when today is
  // off the strip, so this cannot land on a column that is not today.
  const today = window.today && formatDate(day) === window.today;
  return `${base}${weekend ? " is-weekend" : ""}`
    + `${leadOut ? " is-lead-out" : ""}${index === 14 ? " is-lead-edge" : ""}`
    + `${today ? " is-today" : ""}`;
}

function sliceTodayLine(window, days) {
  const line = element("div", "slice-today");
  line.style.left = `calc(${dayIndex(window, window.today)} * 100% / ${days})`;
  line.title = `Today, ${shortDate(window.today)}`;
  return line;
}

function sliceLane(lane, window, days, colour) {
  const row = element("div", `slice-lane band-${lane.band}`);
  // Inline, like the map's --track-dot and for the same reason: the hue is a
  // value worked out from the data, not one of a fixed set of classes. The wash
  // carries an alpha rather than being mixed towards white, so the weekend and
  // lead-out shading behind the row still shows through it.
  if (colour) {
    row.style.setProperty("--lane-hue", colour);
    row.style.setProperty("--lane-tint", hexRgba(colour, 0.09));
  }

  const title = element("div", "slice-lane-title");
  title.appendChild(element("span", "slice-project", lane.project_name));
  title.appendChild(element("span", "slice-phase", lane.phase_name));
  if (lane.band === "overdue") {
    title.appendChild(element("span", "slice-flag", "overdue"));
  }
  row.appendChild(title);
  row.appendChild(sliceBar(lane, window, days));
  return row;
}

function sliceBar(lane, window, days) {
  const bar = element("div",
    `slice-bar band-${lane.band} status-${lane.status}`);

  let from = dayIndex(window, lane.start_date);
  // The end date is the day work stops, so the last day drawn is the one
  // before it. A same-week phase would otherwise reach a column too far.
  let to = dayIndex(window, lane.end_date) - 1;
  from = Math.max(from, 0);
  to = Math.min(Math.max(to, from), days - 1);
  // An overdue phase ends before the strip begins, so both ends clamp to the
  // first column: it pins to the left edge, which is where "before this
  // fortnight" belongs.
  bar.style.gridColumn = `${from + 1} / ${to + 2}`;

  bar.classList.toggle("clip-start", lane.clipped_start);
  bar.classList.toggle("clip-end", lane.clipped_end);
  // Whole, never pro-rated: this is the phase's own estimate, not a share of
  // it apportioned to the fortnight.
  bar.textContent = `${lane.effort_points} pts`;
  bar.title = `${lane.project_name} · ${lane.phase_name}\n`
    + `${longDate(lane.start_date)} to ${longDate(lane.end_date)} `
    + `(${lane.duration_weeks}w, ${lane.effort_points} pts, ${lane.status})\n`
    + BAND_NOTE[lane.band];
  return bar;
}

// Names and their tick. A deliverable is still a planning unit -- no estimate,
// no owner, no date -- but "which of these is already done" is the first thing
// asked of a fortnight's scope, and the tick is the only answer the roadmap has.
// `fortnight_lane` has always carried `done` for exactly this: shown, never
// derived from. An earlier version of this drew names alone.
//
// **Read-only, in a panel that reads.** The boxes are disabled: ticking one is
// roadmap state and the project view owns that gesture, the same line this panel
// is on the safe side of everywhere else. The strike-through is the deliverable
// list's own vocabulary, so a done row reads the same in both places.
function sliceDeliverables(lanes, colours) {
  const wrap = element("div", "slice-deliverables");
  wrap.appendChild(element("div", "slice-deliv-head", "Deliverables in scope"));

  let named = 0;
  for (const lane of lanes) {
    if (lane.deliverables.length === 0) continue;
    named += 1;
    const group = element("div", "slice-deliv-group");
    // The same rail as the strip above, so a group of names is traceable back
    // to the row it came from without reading the project name twice.
    const colour = colours.get(lane.project_id);
    if (colour) group.style.setProperty("--lane-hue", colour);
    group.appendChild(element("div", "slice-deliv-title",
      `${lane.project_name} · ${lane.phase_name}`));
    const list = element("ul", "slice-deliv-list");
    for (const deliverable of lane.deliverables) {
      const done = Boolean(deliverable.done);
      const row = element("li", done ? "done" : null);
      const tick = element("input", null);
      tick.type = "checkbox";
      tick.checked = done;
      tick.disabled = true;
      // The box says what it is rather than looking broken: a disabled control
      // takes no pointer events, so the title rides on the row.
      row.title = done ? "Done -- tick it in the project view" : "Not done yet";
      row.appendChild(tick);
      row.appendChild(element("span", null, deliverable.name));
      row.appendChild(sliceJump(
        `Open ${deliverable.name} in ${lane.project_name || "its project"}`,
        () => jumpToSliceDeliverable(lane.project_id, lane.phase_id, deliverable.id)));
      list.appendChild(row);
    }
    group.appendChild(list);
    wrap.appendChild(group);
  }

  if (named === 0) {
    wrap.appendChild(element("p", "muted",
      "None of this fortnight's phases name a deliverable yet."));
  }
  return wrap;
}

// The checkpoints the same fortnight covers, drawn as their own list rather than
// mixed into the one above. **They are a different kind of thing**: a deliverable
// is undated and belongs to a phase, a checkpoint is a date and belongs to a
// project, so one list would need two group headings and two vocabularies to
// explain itself. Kept side by side, each says what it is by where it is.
//
// Read-only on the same terms as `sliceDeliverables`: the box is disabled because
// ticking a checkpoint is roadmap state and the project view owns that gesture.
// The arrow is not a write -- it is the way through to the row that does own it.
//
// A lead-out checkpoint is marked rather than hidden: the strip already draws
// that week greyed, and "next Tuesday, not this fortnight" is the whole reason
// to look.
function sliceMilestones(milestones, colours) {
  const wrap = element("div", "slice-milestones");
  wrap.appendChild(element("div", "slice-deliv-head", "Milestones in scope"));

  if (milestones.length === 0) {
    wrap.appendChild(element("p", "muted",
      "No checkpoint falls in this fortnight."));
    return wrap;
  }

  // Grouped in first-appearance order, which is the server's band-then-date
  // order, so the soonest checkpoint's project heads the list.
  const byProject = new Map();
  for (const milestone of milestones) {
    if (!byProject.has(milestone.project_id)) byProject.set(milestone.project_id, []);
    byProject.get(milestone.project_id).push(milestone);
  }

  for (const [projectId, rows] of byProject) {
    const group = element("div", "slice-deliv-group");
    const colour = colours.get(projectId);
    if (colour) group.style.setProperty("--lane-hue", colour);
    group.appendChild(element("div", "slice-deliv-title", rows[0].project_name));

    const list = element("ul", "slice-deliv-list");
    for (const milestone of rows) {
      const reached = Boolean(milestone.achieved);
      const row = element("li", reached ? "done" : null);
      if (milestone.band === "lead_out") row.classList.add("lead-out");

      const tick = element("input", null);
      tick.type = "checkbox";
      tick.checked = reached;
      tick.disabled = true;
      row.title = reached
        ? "Reached -- tick it in the project view"
        : "Not reached yet";
      row.appendChild(tick);

      row.appendChild(element("span", "slice-milestone-date",
        shortDate(milestone.target_date)));
      row.appendChild(element("span", null, milestone.name));
      row.appendChild(sliceJump(
        `Open ${milestone.name} in ${milestone.project_name || "its project"}`,
        () => jumpToMilestone(projectId, milestone.id)));
      list.appendChild(row);
    }
    group.appendChild(list);
    wrap.appendChild(group);
  }
  return wrap;
}

// The arrow both slice lists carry. `<a>` rather than a button for the same
// reason the sprint chip's is one: it reads as a way through, and the panel is
// the one place in the app that draws roadmap rows it cannot edit.
function sliceJump(title, go) {
  const jump = element("a", "slice-jump", "↗");
  jump.href = "#";
  jump.title = title;
  jump.onclick = (event) => {
    event.preventDefault();
    go();
  };
  return jump;
}

// --- the sprint tab's scope panel -------------------------------------------

// **The roadmap, beside the file you are planning into.** The Sprint tab had no
// roadmap in it at all: the fortnight drawer on Portfolio was the one place the
// two met, and it is on the wrong tab to fill a capacity table from.
//
// It **reads and never writes**, which is the line this panel is deliberately on
// the safe side of: allocating deliverables into sprints is a Phase 2 non-goal,
// and a panel that could put one into the file is a step towards allocating them.
// You read it and type what you decide.
//
// It costs no endpoint and no server code. The file's fortnight is already on
// `GET /api/sprints` -- `sprint_window_from_heading` reads it off the first line,
// leniently, so a heading with no dates in it simply has no window -- and
// `GET /api/fortnight` already answers "what is in that fortnight". The panel is
// the two of them joined, drawn with `sliceDeliverables`, the same component the
// drawer uses, so the two pictures of one fortnight cannot drift apart.
const openSprintWindow = () => state.sprint.files.find(
  (file) => file.number === state.sprint.number)?.window || null;

// What the cached slice is a read of: **which fortnight, at which edition of the
// roadmap.** The fortnight alone was the whole key until 2026-08-17, and that was
// the bug -- a slice fetched once was kept forever, so adding a deliverable on
// the Project tab left this panel drawing the scope from before the edit, with
// nothing on screen admitting it was stale.
//
// Keying on `roadmapRevision` rather than clearing the cache when the Sprint tab
// opens: the tab is reached by a click that changes nothing far more often than
// by one that follows an edit, and a key that says what it was read at re-asks
// exactly when the answer can have changed.
const scopeKey = (window) => `${window.start}#${state.roadmapRevision}`;

function scopeSilence() {
  if (state.sprint.number === null) return "No sprint file open.";
  if (isTemplate(state.sprint.number)) {
    return "The template covers no fortnight — its heading is filled in when a "
      + "sprint is created from it.";
  }
  return "This file's first line names no dates, so there is no fortnight to look up.";
}

// **A panel rebuilt from scratch forgets where it was scrolled to**, and these
// two are rebuilt on writes that have nothing to do with them -- a landed sprint
// save redrew the scope panel, so scrolling down a long list of deliverables and
// then typing put the list back at the top a second later. Emptying a scroller
// does it as surely as replacing one: the content collapses, the browser clamps
// `scrollTop` to 0, and refilling does not bring it back.
//
// So the positions are read before the redraw and written back after, in the
// same task, before anything is painted. Each caller names **its own** scroller,
// because only the caller knows which of its nodes is one -- the selector may
// match `host` itself (the reference panel is the scroller) or its descendants
// (the scope panel's two halves are rebuilt inside it).
//
// Matched by document order, since these lists carry no ids. That is exact while
// the redraw draws the same shape, and a redraw that draws a *different* shape --
// switching file, a fortnight with nothing in it -- has fewer scrollers or none,
// so the position is dropped rather than pasted onto somebody else's list.
function keepingScroll(host, selector, redraw) {
  const scrollers = () => (host.matches(selector) ? [host] : [])
    .concat(Array.from(host.querySelectorAll(selector)));
  const was = scrollers().map((node) => node.scrollTop);
  redraw();
  scrollers().forEach((node, at) => {
    if (was[at]) node.scrollTop = was[at];
  });
}

function renderSprintScope() {
  // The links ride in on this render rather than one of their own: it is the
  // app.js end of the sprint view, it runs on every draw of the tab, and the
  // chips are drawn from `state` by the cell renderer whenever the answer lands.
  loadSprintLinks();

  const panel = $("sprint-scope");
  if (!panel) return;
  keepingScroll(panel, ".sprint-scope-half-body", () => drawSprintScope(panel));
}

function drawSprintScope(panel) {
  const scope = state.sprintScope;
  const window = openSprintWindow();
  panel.innerHTML = "";
  // Off until the split is actually drawn: the class is what gives the panel a
  // definite height, and a panel holding one line of "no sprint file open" must
  // not stand a full viewport tall. Every early return below leaves it off.
  panel.classList.remove("has-split");
  // "In scope", not "Deliverables in scope": the panel holds two lists now, and
  // each carries its own heading inside the split below.
  panel.appendChild(element("h3", "sprint-scope-head", "In scope"));

  if (!window) {
    // Three different silences, and they are worth telling apart: nothing open,
    // the template, or a heading whose dates cannot be read. None of them is
    // guessed at -- inventing a fortnight is exactly what the server refuses to
    // do for the overlap check. The template's heading is a *placeholder* for the
    // dates the server fills in on create, so it has no fortnight by design
    // rather than by an edit that went wrong.
    panel.appendChild(element("p", "muted", scopeSilence()));
    return;
  }

  panel.appendChild(element("p", "sprint-scope-window",
    `${shortDate(window.start)} → ${shortDate(window.end)}`));

  // The slice already in hand is kept on screen while a re-read is in flight, so
  // an edit does not blank the panel and flash "Reading the roadmap…" over a
  // picture that is one deliverable out of date. It is replaced when the answer
  // lands; only a panel with nothing at all to draw says it is reading.
  const key = scopeKey(window);
  if (scope.asked !== key) loadSprintScope(window, key);
  if (!scope.slice || scope.start !== window.start) {
    panel.appendChild(element("p", "muted", scope.error || "Reading the roadmap…"));
    return;
  }

  // The heading's dates are the sprint's own and are never snapped; the chart
  // window is Monday-based and is. So when the two differ the panel says so
  // rather than quietly showing two days the sprint does not cover -- the same
  // distinction `sprint_window` and `fortnight_window` exist separately to keep.
  const framed = scope.slice.window.start;
  if (framed !== window.start) {
    panel.appendChild(element("p", "muted sprint-scope-note",
      `Read from the week of ${shortDate(framed)}.`));
  }

  // **Half the panel each, and neither half can grow into the other.** Mixing
  // them in one scroll meant a project with thirty deliverables pushed every
  // checkpoint below the fold, and the two are different kinds of thing anyway.
  // A fixed split is worth the empty space under a short list: the checkpoints
  // are in the same place on every file you open.
  const milestones = scope.slice.milestones || [];
  const colours = laneColours([...scope.slice.lanes, ...milestones]);
  const split = element("div", "sprint-scope-split");
  split.appendChild(scopeHalf(sliceDeliverables(scope.slice.lanes, colours)));
  split.appendChild(scopeHalf(sliceMilestones(milestones, colours)));
  panel.appendChild(split);
  panel.classList.add("has-split");
}

// One half of the split: its list's heading stays put and only the rows under it
// scroll, so a half that is scrolled down still says what it is.
function scopeHalf(list) {
  const half = element("div", "sprint-scope-half");
  const head = list.querySelector(".slice-deliv-head");
  if (head) half.appendChild(head);
  const body = element("div", "sprint-scope-half-body");
  body.appendChild(list);
  half.appendChild(body);
  return half;
}

// Fired from the render and re-rendering when it lands, so nothing else has to
// be made async. `asked` is set before the request and never cleared: a failure
// leaves the message on screen rather than asking again on the next render,
// which would be a request per keystroke on a localhost that is refusing.
async function loadSprintScope(window, key) {
  const scope = state.sprintScope;
  scope.asked = key;
  try {
    const slice = await api(`/api/fortnight?start=${encodeURIComponent(window.start)}`);
    Object.assign(scope, { key, start: window.start, slice, error: "" });
  } catch (failure) {
    Object.assign(scope, { key: null, start: null, slice: null, error: failure.message });
  }
  // Only if the panel is still asking the same question: switching file mid-flight
  // must not paint the previous file's fortnight over the new one's, and an edit
  // landing mid-flight has already asked a newer one that will draw itself.
  const open = openSprintWindow();
  if (open && scopeKey(open) === key) renderSprintScope();
}

// --- the reference panel ----------------------------------------------------
//
// **Another fortnight, beside the one being planned.** Planning sprint 4 means
// knowing what 3 left unfinished, what the interrupts cost and what the
// reflection said; the picker opens one file at a time, so that was a round trip
// -- switch, read, switch back, type from memory.
//
// It is a **readout and nothing else**: no insert, no carry-over, no tick, no
// write of any kind. Carrying rows and items across files was designed in full
// and deliberately dropped -- see `.design/sprint-carryover/` and STATUS.md.
// That is what keeps it the same genus as the scope panel beside it: it never
// remembers who is looking, so there is no dismissal, no "new since you last
// looked" and no per-person state, each of which would be a row keyed by a
// person and is the line non-negotiable 7 draws.
//
// It lives here rather than in `editor.js` because knowing what "3. Product
// Work" is, is sprint knowledge, and that file has to stay ignorant of sprints.
// What it borrows from there is the reading of a *cell*: `cellText`,
// `renderCellInline`, `cellDepth`, `CELL_TODO` and `CELL_BULLET`, so what this
// panel calls an item is exactly what the grid calls one. A second inline
// renderer here would be a second copy to keep in step.

// Which pills start ticked: the numbered three of the template, matched on the
// heading's own text. Nothing insists they exist -- a file whose headings say
// something else gets all of them ticked instead, and the list is always what
// the file actually has.
const REF_DEFAULT_SECTION = /^([345])\s*[.)]/;

// The two column names the template gives the body of a row. A two-name list on
// purpose, and the reason is in `refBodyColumn`.
const REF_BODY_HEADS = ["task", "work"];

// A cell short enough to be a pill beside the others rather than its own line.
const REF_LABEL_MAX = 34;

// A pill's label, and the width it is cut to. The whole heading rides in the
// tooltip, so nothing is lost.
const refPillLabel = (title) => (title.length > 24 ? `${title.slice(0, 23)}…` : title);

// A heading as one line of text: its `#` marks off the front, and any run of
// whitespace collapsed. The collapse is load-bearing rather than tidy --
// `sprints/02.md` has a paragraph followed by a lone `- `, which is a **setext**
// heading two lines tall, and a pill cannot be two lines tall. The markdown is
// left in the text and drawn by `renderCellInline`, so `**Sprint Goal:**` reads
// as bold here the way it does in a cell.
const headingText = (raw) => String(raw ?? "")
  .replace(/^\s*#+\s*/, "")
  .replace(/\s+/g, " ")
  .trim();

// The panel column: which tab, and whether it is there at all.
//
// `loadSprintLinks` is fired from here rather than from the scope panel's own
// render, which is where it used to sit: with the Reference tab open that render
// never runs, and the chips in the *document* would have lost their ticks.
function renderSprintSide() {
  const side = $("sprint-side");
  if (!side) return;
  loadSprintLinks();

  const ref = state.sprintRef;
  const layout = side.closest(".sprint-layout");
  const onRef = ref.tab === "ref";
  const collapse = $("sprint-side-collapse");

  // Three readouts, so "which tab" is a name rather than a boolean.
  const onIssues = ref.tab === "issues" && state.issues.enabled;
  const onScope = !onRef && !onIssues;

  side.classList.toggle("shut", ref.shut);
  if (layout) {
    // Two of the three tabs want the wider column: a reference file's cards, and
    // the issue panel's search box, repository chips and pager. The scope list
    // reads in 260px and leaves the document its 4:1.
    layout.classList.toggle("side-wide", !ref.shut && (onRef || onIssues));
    layout.classList.toggle("side-shut", ref.shut);
  }
  collapse.textContent = ref.shut ? "‹" : "›";
  collapse.title = ref.shut ? "Show the panel" : "Hide the panel";

  $("sprint-side-scope").classList.toggle("active", onScope);
  $("sprint-side-ref").classList.toggle("active", onRef);
  $("sprint-side-issues").classList.toggle("active", onIssues);
  // All three panels set `display`, so all three carry a `[hidden]` guard in the
  // stylesheet -- the trap that has broken nine features here.
  $("sprint-ref").hidden = !onRef;
  $("sprint-scope").hidden = !onScope;
  $("sprint-issues").hidden = !onIssues;

  // Nothing to draw while it is shut: the render behind a 34px rail is work
  // nobody can see, and switching back runs it again.
  if (ref.shut) {
    side.classList.remove("tall");
    return;
  }

  if (onRef) renderSprintRef();
  else if (onIssues) loadSprintIssues();
  else renderSprintScope();

  // The definite height the scope panel's split needs -- see the measured note
  // on `.sprint-scope.has-split`. The reference panel wants it too: its body is
  // the thing that scrolls, and a body with no height to fill scrolls nothing.
  side.classList.toggle("tall",
    onRef || $("sprint-scope").classList.contains("has-split"));
}

function setSprintSideTab(tab) {
  state.sprintRef.tab = tab;
  renderSprintSide();
}

// The newest fortnight earlier than `open`, or null when there is none.
//
// Computed rather than taken off the front of the list: `sprint.files` is newest
// first, but that is the picker's ordering, and a default that quietly depends
// on it breaks the day the picker sorts differently. `open` is `'template'` or
// null when no numbered file is open, and neither has a place in the sequence,
// so neither has anything before it.
function previousSprintFile(files, open) {
  if (typeof open !== "number") return null;
  const earlier = files.filter((file) => file.number < open);
  return earlier.length ? Math.max(...earlier.map((file) => file.number)) : null;
}

// Why the body is empty, in terms of what the reader can do about it. Two of
// these say there is nothing to offer; the other two say nothing is picked and
// the select above is how to pick.
function refEmptyNote(files) {
  if (!files.length) {
    return state.sprint.files.length
      ? "The only sprint file on disk is the one open here — there is nothing to read it against."
      : "No sprint files on disk yet — there is nothing to read against.";
  }
  // Only when there really is nothing earlier: the same empty body is what a
  // hand-picked `— no reference —` leaves behind, and that one is not the
  // earliest anything.
  const open = state.sprint.number;
  if (typeof open === "number" && !files.some((file) => file.number < open)) {
    return `${state.sprint.name || "This file"} is the earliest fortnight on disk — nothing comes before it. Pick a later one above if you want to read it anyway.`;
  }
  return "No fortnight picked — choose one above.";
}

function renderSprintRef() {
  // The body **is** the scroller here, and emptying it loses the position the
  // same way the scope panel's rebuild does -- see `keepingScroll`.
  keepingScroll($("sprint-ref-body"), ".sprint-ref-body", drawSprintRef);
}

function drawSprintRef() {
  const ref = state.sprintRef;
  const select = $("sprint-ref-select");
  const pills = $("sprint-ref-pills");
  const body = $("sprint-ref-body");
  // `sprint.files` is the picker's own list, newest first, and the template is
  // deliberately not in it -- which is most of the list wanted here: the
  // template plans no fortnight, so there is nothing to read it against.
  //
  // The file open in the editor comes off it too. Reading the file you are
  // typing in, beside itself, says nothing, so offering it in the list is
  // offering a choice with no answer.
  const files = state.sprint.files.filter(
    (file) => file.number !== state.sprint.number);

  // Fired from the render for `loadSprintLinks`' reason: the panel is the only
  // thing that wants it, and asking on boot would be a request nobody opening
  // the Project tab ever needs.
  if (!ref.boilerplateAsked) loadRefBoilerplate();

  // Which file, by default: **the fortnight before the one being planned**, and
  // nothing at all when there is none. Planning 4 means reading 3, so that is
  // what opening 4 draws; the earliest file on disk has nothing behind it and
  // says so rather than reaching forward to a later fortnight, which would be
  // reading the future against the past.
  //
  // Defaulted once per editor file: a pick made by hand stands until the editor
  // moves to another file, and then the new file's own default wins. That does
  // discard a deliberate choice on every switch -- the alternative, remembering
  // a pick per file, is per-file state for a panel whose whole point is that it
  // remembers nothing.
  //
  // The `some` half is a file leaving disk while the same one is open.
  if (ref.forFile !== state.sprint.number
    || (ref.key !== null && !files.some((file) => file.number === ref.key))) {
    Object.assign(ref, {
      forFile: state.sprint.number,
      key: previousSprintFile(files, state.sprint.number),
      file: null, asked: null, sections: null, error: "",
    });
  }

  select.innerHTML = "";
  // Nothing picked is a real answer here, so it is a real option: without one,
  // a null key would leave the select showing a file the panel is not drawing.
  const none = element("option", null, "— no reference —");
  none.value = "";
  select.appendChild(none);
  for (const file of files) {
    const option = element("option", null,
      file.heading ? `${file.name} · ${file.heading}` : file.name);
    option.value = file.number;
    select.appendChild(option);
  }
  select.disabled = files.length === 0;
  select.value = ref.key === null ? "" : String(ref.key);

  pills.innerHTML = "";
  body.innerHTML = "";

  if (ref.key === null) {
    body.appendChild(element("p", "sprint-ref-note", refEmptyNote(files)));
    return;
  }

  // Same contract as the scope panel: `asked` is set before the request and
  // never cleared on failure, so a refusal leaves its message on screen rather
  // than asking again on the next render.
  if (ref.asked !== ref.key) loadSprintRef(ref.key);
  if (!ref.file || ref.file.number !== ref.key) {
    body.appendChild(element("p", "sprint-ref-note", ref.error || "Reading the file…"));
    return;
  }

  const sections = refSections(ref.file.blocks);
  if (!sections.length) {
    body.appendChild(element("p", "sprint-ref-note",
      `${ref.file.name} has no headings to pick from.`));
    return;
  }

  if (ref.sections === null) ref.sections = defaultRefSections(sections);
  renderRefPills(pills, sections, ref.sections);

  const chosen = sections.filter((section) => ref.sections.has(section.title));
  if (!chosen.length) {
    body.appendChild(element("p", "sprint-ref-note", "Nothing picked above."));
    return;
  }
  let drew = 0;
  for (const section of chosen) {
    const node = refSection(section);
    if (!node) continue;
    body.appendChild(node);
    drew += 1;
  }

  // Every picked section was template and nothing else. **Saying so is the price
  // of not drawing an empty heading**: a pill that is on over a blank body reads
  // as broken, and this is the line that says which of the two it is.
  if (!drew) {
    body.appendChild(element("p", "sprint-ref-note",
      chosen.length === 1
        ? `Nothing was filled in under ${chosen[0].title}.`
        : "Nothing was filled in under the sections picked above."));
  }
}

// The template, once, in the shape a sprint file is read in -- so the comparison
// in `refBoilerplate` is block against block rather than a second parse.
//
// **A failure is not an error here.** `boilerplate` stays null, `refBoilerplate`
// answers no to everything, and the panel draws the file whole, which is what it
// did before this cut existed. A readout that refuses to draw because a second
// file could not be read would be worse than one that draws too much.
async function loadRefBoilerplate() {
  const ref = state.sprintRef;
  ref.boilerplateAsked = true;
  let payload;
  try {
    payload = await api(sprintEndpoint(TEMPLATE_KEY));
  } catch (_) {
    return;
  }
  ref.boilerplate = new Set(payload.blocks.map((block) => refRaw(block)));
  if (state.view === "sprint" && !ref.shut && ref.tab === "ref") renderSprintSide();
}

// Fired from the render and re-rendering when it lands, like `loadSprintScope`.
// **Its own copy of the file, never `state.sprint`**: that object belongs to the
// editor, and a read into it would drop whatever is being typed.
async function loadSprintRef(number) {
  const ref = state.sprintRef;
  ref.asked = number;
  try {
    const payload = await api(`/api/sprints/${number}`);
    ref.file = { number, name: payload.name, blocks: payload.blocks };
    // `sections` is deliberately left alone: this also runs when somebody else
    // saves the file being read, and re-reading it must not put the pills back
    // to their defaults under you. Picking a different file is what clears them.
    ref.error = "";
  } catch (failure) {
    ref.file = null;
    ref.error = failure.message;
  }
  // Only if the panel is still asking the same question -- switching file
  // mid-flight must not paint the previous one over the new one.
  if (ref.key === number) renderSprintSide();
}

// The file as headings and what sits under each: a heading block, then every
// block up to the next heading. **Any heading is a section** -- nothing here
// knows what a sprint section is, which is `markdown.py`'s own ignorance one
// floor up. Blocks before the first heading belong to no section and are not
// drawn; in both real files that is the HTML comment the template ships with.
function refSections(blocks) {
  const found = [];
  for (const block of blocks) {
    if (block.type === "heading") {
      found.push({ title: headingText(block.raw), blocks: [] });
      continue;
    }
    if (found.length) found[found.length - 1].blocks.push(block);
  }
  return found.filter((section) => section.title);
}

// The numbered three where the file has them, everything otherwise. A file whose
// headings were renamed is still readable -- it just opens wide rather than
// blank, which is the failure worth having.
function defaultRefSections(sections) {
  const numbered = sections.filter((section) => REF_DEFAULT_SECTION.test(section.title));
  const wanted = numbered.length ? numbered : sections;
  return new Set(wanted.map((section) => section.title));
}

function renderRefPills(host, sections, chosen) {
  for (const section of sections) {
    const pill = element("button", "ref-pill", refPillLabel(section.title));
    pill.type = "button";
    pill.dataset.section = section.title;
    pill.title = section.title;
    if (chosen.has(section.title)) pill.classList.add("on");
    host.appendChild(pill);
  }
  const all = element("button", "ref-pill", "Whole file");
  all.type = "button";
  all.dataset.all = "1";
  all.title = "Every heading in the file";
  if (chosen.size === sections.length) all.classList.add("on");
  host.appendChild(all);
}

function toggleRefSection(title) {
  const ref = state.sprintRef;
  if (!ref.sections) return;
  if (ref.sections.has(title)) ref.sections.delete(title);
  else ref.sections.add(title);
  renderSprintSide();
}

function toggleAllRefSections() {
  const ref = state.sprintRef;
  if (!ref.file || !ref.sections) return;
  const sections = refSections(ref.file.blocks);
  ref.sections = ref.sections.size === sections.length
    ? new Set()
    : new Set(sections.map((section) => section.title));
  renderSprintSide();
}

// **What the template wrote is not what last fortnight said.** Every sprint file
// is a copy of `templates/sprint.md`, so every one of them carries the same
// prompts: "Work that directly advances the Sprint Goal.", the italic note under
// §5, and a label for every answer nobody filled in. Read beside the fortnight
// being planned they are noise -- the same sentence in both columns, saying
// nothing about either one.
//
// Two cuts, deliberately different in kind:
//
// 1. **A block identical to one in the template is dropped**, byte for byte on
//    `raw`. That is what tells a prompt from a paragraph somebody typed, and
//    shape cannot: "What meaningful product outcome are we trying to achieve in
//    this Sprint?" and a real note written into §6 are both plain prose. It also
//    keeps the sentences out of this file, which matters -- a copy of them here
//    would be a second thing to keep in step with the template.
//    Edit the template and an old file's copies stop matching and start being
//    drawn: that degrades to showing a sentence rather than to hiding one, and
//    every file made afterwards is right again.
//
// 2. **Inside a list, a line with no answer on it is dropped**, because
//    `- **Planned Product SP: 16**` and `- **Must SP:**` are one block and only
//    the first is an answer. Survivors go through `refLine`, the editor's own
//    reader, so an item here is what the grid calls one.
//
// And the section itself is dropped when the two cuts leave nothing but its
// heading. A heading with nothing under it is a hole rather than a readout; the
// pill stays on, and `renderSprintRef` says why the body is empty.
function refSection(section) {
  const blocks = section.blocks;
  const drawn = [];

  blocks.forEach((block, at) => {
    if (block.table) {
      for (const row of block.table.rows) {
        const card = refCard(block.table, row);
        if (card) drawn.push(card);
      }
      return;
    }
    // The comment the template ships with is an HTML block, and drawing it would
    // be drawing instructions to yourself from a file about last fortnight.
    if (!refDrawable(block)) return;
    for (const node of refProse(block, blocks, at)) drawn.push(node);
  });

  if (!drawn.length) return null;

  const box = element("div", "ref-sec");
  const head = element("h4", "ref-sec-head");
  // Through the cell renderer, so a heading written `**Sprint Goal:**` reads as
  // bold rather than as four asterisks.
  renderCellInline(head, section.title, { ownTick: false });
  box.appendChild(head);
  for (const node of drawn) box.appendChild(node);
  return box;
}

// A block's markdown, trimmed -- the one spelling both cuts compare on.
const refRaw = (block) => String(block?.raw ?? "").trim();

// Worth drawing at all, before either cut: a table, or a block with rendered
// HTML that is not the template's own comment.
const refDrawable = (block) =>
  Boolean(block) && (Boolean(block.table) || (block.type !== "html" && Boolean(block.html)));

// A line with its marker and emphasis off. `**Must SP:**` and `Must SP:` are the
// same unanswered prompt, and `refLineText` already knows every marker the editor
// writes -- a bullet, both checkbox spellings, a bold title.
const refBare = (line) => refLineText(line).replace(/[*_`]/g, "").trim();

// Does this line carry an answer? What is left ending in a colon is a label
// nobody filled in.
const refTyped = (line) => {
  const bare = refBare(line);
  return Boolean(bare) && !bare.endsWith(":");
};

// `**Sprint Goal:**` alone in its block -- a label whose answer is the block
// underneath rather than the rest of its own line.
function refLabelOnly(block) {
  const lines = refRaw(block).split("\n").filter((line) => line.trim());
  return lines.length === 1 && refBare(lines[0]).endsWith(":");
}

// Cut 1's question. Null until `/api/template` lands, and null forever if it
// refused: both answer no to everything, which draws the file whole.
function refBoilerplate(block) {
  const seen = state.sprintRef.boilerplate;
  return Boolean(seen) && seen.has(refRaw(block));
}

// Does this block still draw something after both cuts? Asked of the *next*
// block, to decide whether a label the template wrote is a prompt nobody
// answered or the caption on something that was.
function refAnswered(block) {
  if (block.table) {
    return block.table.rows.some((row) => row.some((cell) => cellText(cell).trim()));
  }
  if (!refDrawable(block)) return false;
  const lines = refRaw(block).split("\n");
  if (refListed(lines)) return !refBoilerplate(block) && lines.some(refTyped);
  return !refBoilerplate(block);
}

const refListed = (lines) =>
  lines.some((line) => CELL_TODO.test(line) || CELL_BULLET.test(line));

// One non-table block, as the nodes it is worth drawing -- none, one, or a line
// each. A list is filtered a line at a time; a paragraph is kept or dropped
// whole and still drawn from its own rendered HTML, so a link or a code span in
// something somebody typed reads the way it does in the document.
function refProse(block, blocks, at) {
  const lines = refRaw(block).split("\n");

  if (refListed(lines)) {
    // Cut 1 reaches a list too, and it has to: `templates/sprint.md` ships a
    // Definition of Done checklist, and a copy of it nobody has touched is the
    // template tick for tick. One box ticked and the raw differs, so it is drawn.
    if (refBoilerplate(block)) return [];
    const kept = [];
    lines.forEach((line, i) => {
      // A label with the answer on the line below it survives, the same rescue
      // the paragraph branch makes across blocks: `- Backend:` over two ticked
      // children is a group, not a prompt.
      const next = lines.slice(i + 1).find((one) => one.trim());
      if (!refTyped(line) && !(refBare(line) && next && refTyped(next))) return;
      const node = refLine(line);
      if (node) kept.push(node);
    });
    return kept;
  }

  if (refBoilerplate(block)) {
    const next = blocks.slice(at + 1).find(refDrawable);
    if (!refLabelOnly(block) || !next || !refAnswered(next)) return [];
  }

  const prose = element("div", "ref-prose");
  prose.innerHTML = block.html;
  return [prose];
}

// **One card per table row**, and the reason is measured rather than aesthetic:
// the panel is 380px, a sprint table is eight columns, and the Task cell in
// `sprints/01.md` runs past 300 characters. Drawing the grid here shows the Task
// column and scrolls PIC, SP, Priority, Status and the dependency off the right
// edge -- which are the five things being scanned while planning.
//
// So the row is re-laid out and **nothing is dropped**: the body cell becomes a
// title with its checklist under it, and every other non-empty cell is drawn as
// a label or, when it is too long for one, as its own captioned line. The file
// is untouched, and the whole-file pill still draws it as the editor does.
function refCard(grid, row) {
  const cells = row.map((cell) => cellText(cell).trim());
  // The template ships its tables with empty rows, and 02.md still has three of
  // them in §5. A card for a row with nothing in it is a card about nothing.
  if (!cells.some((text) => text)) return null;

  const at = refBodyColumn(grid, cells);
  const lines = cells[at].split("\n");
  const card = element("div", "ref-card");
  card.appendChild(refCarryButton(grid, row));

  const title = element("div", "ref-title");
  renderCellInline(title, refLineText(lines[0]), { ownTick: false });
  card.appendChild(title);

  const meta = element("div", "ref-meta");
  const notes = [];
  cells.forEach((text, column) => {
    if (column === at || !text) return;
    const head = headingCell(grid, column);
    if (text.length <= REF_LABEL_MAX && !text.includes("\n")) {
      const label = element("span", "ref-label");
      if (head) label.appendChild(element("span", "ref-label-head", `${head} `));
      label.appendChild(document.createTextNode(text));
      label.title = head ? `${head}: ${text}` : text;
      meta.appendChild(label);
      return;
    }
    notes.push({ head, text });
  });
  if (meta.childElementCount) card.appendChild(meta);

  for (const note of notes) {
    const line = element("div", "ref-note");
    if (note.head) line.appendChild(element("span", "ref-note-head", note.head));
    for (const text of note.text.split("\n")) {
      const row = refLine(text);
      if (row) line.appendChild(row);
    }
    card.appendChild(line);
  }

  for (const line of lines.slice(1)) {
    const node = refLine(line);
    if (node) card.appendChild(node);
  }
  return card;
}

const headingCell = (grid, column) => cellText(grid.head[column] ?? "").trim();

// Which cell is the row's body. **The template's own two names first**, because
// position cannot answer this and neither can a guess: the first column is the
// task in §3 and §4 and the *date* in §5, and the three headers your files use
// are `Task`, `Work` and `Date`.
//
// A hand-made table with neither name falls back to the shape of the text: the
// first cell that reads like a body -- more than one line, a checkbox, or bold
// at the front -- whose own first line is not itself a bullet, so §5's
// `Purpose` column of bullets does not win the title. Then the first non-empty
// cell. A wrong guess costs a swap and not a fact: every other cell is still
// drawn beside it.
function refBodyColumn(grid, cells) {
  const named = cells.findIndex((text, column) =>
    text && REF_BODY_HEADS.includes(headingCell(grid, column).toLowerCase()));
  if (named !== -1) return named;

  const bodyish = cells.findIndex((text) => {
    if (!text) return false;
    const first = text.split("\n")[0];
    if (CELL_TODO.test(first) || CELL_BULLET.test(first)) return false;
    return text.includes("\n") || CELL_TODO.test(text) || /^\*\*/.test(text);
  });
  if (bodyish !== -1) return bodyish;
  return Math.max(0, cells.findIndex((text) => text));
}

// The title line without whatever marker it was written with: a bold title, a
// bullet or a checkbox are all things people put there, and the card draws the
// title as a title.
function refLineText(line) {
  const todo = CELL_TODO.exec(line);
  if (todo) return line.slice(todo[0].length);
  const bullet = CELL_BULLET.exec(line);
  return bullet ? line.slice(bullet[0].length) : line.trim();
}

// One line under the title. `CELL_TODO` and `CELL_BULLET` are the editor's own
// readers, so what this calls an item is what the grid calls one -- including
// both checkbox spellings, `- [ ]` and `☐`, which a hand-edited file mixes.
function refLine(line) {
  if (!line.trim()) return null;
  const depth = cellDepth(/^[ \t]*/.exec(line)[0]);
  const todo = CELL_TODO.exec(line);

  if (todo) {
    const done = cellTodoDone(todo[2]);
    const row = element("div", "ref-item");
    row.style.setProperty("--line-depth", depth);
    const box = element("input");
    box.type = "checkbox";
    box.checked = done;
    // Read-only, and disabled rather than absent: an item that was ticked last
    // fortnight and one that was not are the whole point of looking here, and a
    // box you can press would be this panel writing to a file you are not in.
    box.disabled = true;
    row.appendChild(box);
    const label = element("span", done ? "ref-item-done" : null);
    renderCellInline(label, line.slice(todo[0].length), { ownTick: false });
    row.appendChild(label);
    return row;
  }

  const row = element("div", "ref-group");
  row.style.setProperty("--line-depth", depth);
  renderCellInline(row, refLineText(line), { ownTick: false });
  return row;
}

// --- carrying a row across -----------------------------------------------
//
// **The panel's one write, and it reverses the second half of a refusal.**
// Carrying rows across files was designed in full and dropped on 2026-08-17 --
// see `.design/sprint-carryover/` -- and `e123e87` then reversed that refusal
// for the roadmap by narrowing what a press writes down to a name and a
// `[#D-42]`. This is wider on purpose: the requester asked for the row, PIC, SP
// and Status included, and the line it stays on is what it does **not** do.
//
// Nothing is stored outside the markdown file. Nothing is summed -- the SP that
// lands is text in a cell, exactly as it was text in a cell, and no window adds
// it up. Nothing is derived: the Status that rides across is last fortnight's
// word for it, drawn as written and parsed by nothing. And the panel still
// writes no file itself -- it hands the row to `insertGridRow` and
// `tableEdited`, which is the same path `+ Row` takes, so a hold, an undo,
// presence and autosave all behave exactly as they do for a row typed by hand.
//
// It carries a **person's name** across, and that is inside non-negotiable 7
// rather than over it: `@Song Le` is eight characters of markdown in a file, and
// the app grows no row keyed by them, no assignee field, no lookup. It would be
// over the line the moment anything read that cell as a person.

// The Task cell of a row that has come across arrives as text; `Actual` does not
// come at all. It is time already spent, in a fortnight that is over, and a
// carried row has spent none of this one's -- the single value in the row that
// would be **wrong** rather than merely stale. Every other column is carried as
// written, including the ones that are only nearly right.
const CARRY_SKIP = ["actual"];

// **Two columns the template gives two names and one meaning.** §3 heads its
// body `Task` and §4 heads it `Work`; §3 calls the HIGH / MEDIUM / LOW column
// `Priority` and §4 calls it `Commitment`. Matched on the name alone, a row
// carried from §3 into §4 loses its task text -- the one cell the row is
// actually about -- and that is a mapping failing rather than two columns
// honestly disagreeing.
//
// It is the same licence `REF_BODY_HEADS` above already takes, and kept to the
// same size for the same reason: a list of column names is a thing to keep in
// step with `templates/sprint.md`, so it holds the two pairs the template itself
// creates and nothing else. Anything outside it is dropped and named in the
// toast, which is where a third disagreement will show up rather than be guessed
// at.
const CARRY_SAME = [["task", "work"], ["priority", "commitment"]];

// Every name this column answers to, itself first.
const carryNames = (name) => {
  const pair = CARRY_SAME.find((names) => names.includes(name));
  return pair ? [name, ...pair.filter((one) => one !== name)] : [name];
};

// The caret is in a cell, so that cell's table is where a carried row would go.
// Read off the presence field rather than the DOM's shape, because that string
// is already the editor's own answer to "which cell is this" -- `sprintCellField`
// builds it, and re-deriving it here would be a second spelling to keep in step.
//
// **It is never cleared.** A row carried after the caret has moved elsewhere in
// the same file still has a table to land in, and one carried after switching
// files does not, because the file number rides along and stops matching.
function rememberCarryGrid() {
  const active = document.activeElement;
  const holder = active && typeof active.closest === "function"
    ? active.closest("[data-presence]")
    : null;
  const found = /:(\d+):cell:\d+:\d+$/.exec(holder ? holder.dataset.presence || "" : "");
  if (!found) return;
  state.sprintRef.into = { number: state.sprint.number, index: Number(found[1]) };
}

function refCarryButton(grid, row) {
  const button = element("button", "ref-carry", "+");
  button.type = "button";
  button.title = "Add this row to the file you are planning";
  button.setAttribute("aria-label", "Add this row to the file you are planning");
  button.onclick = () => carryRefRow(grid, row);
  return button;
}

// **Columns are matched by the name in the header**, trimmed and case-folded.
// Position cannot do it -- §5's first column is a Date where §3's is the Task --
// and neither can order, since the two tables need not have the same width.
//
// It maps what matches rather than refusing a carry that does not line up
// exactly: a row landing with one column missing is a cell to fill in, where a
// refusal is the whole row to retype. **What it will not do is drop something
// quietly** -- a column that held text and found no home is named in the toast.
// A column that was empty is not, because nothing was lost.
//
// A target column is claimed once. Two source columns can want the same one
// through `CARRY_SAME` -- a hand-made table heading two columns `Task` and
// `Work` -- and the second would otherwise overwrite the first silently, which
// is the one thing this is written not to do.
function carryColumns(from, to, row) {
  const heads = to.head.map((cell) => cellText(cell).trim().toLowerCase());
  const taken = new Set();
  const pairs = [];
  const dropped = [];

  from.head.forEach((cell, at) => {
    const name = cellText(cell).trim();
    if (!name) return;
    const lower = name.toLowerCase();
    const found = CARRY_SKIP.includes(lower)
      ? -1
      : carryNames(lower)
        .map((one) => heads.indexOf(one))
        .find((one) => one !== -1 && !taken.has(one)) ?? -1;
    if (found !== -1) {
      taken.add(found);
      pairs.push([at, found]);
      return;
    }
    if (cellText(row[at] ?? "").trim()) dropped.push(name);
  });
  return { pairs, dropped };
}

// One row, into the grid the caret was last in. Every refusal says why: a
// gesture that does nothing and explains nothing is the one thing worse than a
// gesture that is not offered.
function carryRefRow(grid, row) {
  const number = state.sprint.number;
  const into = state.sprintRef.into;

  if (number === null || isTemplate(number)) {
    showToast("Open a sprint file to carry a row into. The template plans no fortnight.");
    return;
  }
  if (state.sprintRef.key === number) {
    showToast("This panel is reading the file you have open — the row is already in it.");
    return;
  }

  const index = into && into.number === number ? into.index : null;
  const block = index === null ? null : state.sprint.blocks[index];
  if (!block || !block.table) {
    showToast("Put the cursor in the table this row should join, then press + again.");
    return;
  }
  // A row arriving renumbers every cell below it, so it waits for anybody in a
  // cell of that table -- the same reason `+ Row` and the grip menu wait.
  if (refuseWhileHeld(index)) return;

  const map = carryColumns(grid, block.table, row);
  if (!map.pairs.length) {
    showToast("No column in that table is named like this one — nothing to carry across.");
    return;
  }

  // `insertGridRow` takes the undo snapshot, so `Ctrl+Z` takes the whole row
  // back in one press.
  const rows = block.table.rows;
  insertGridRow(block, rows.length);
  const landed = rows[rows.length - 1];
  // The cell's own spelling, not its text: `<br>`, the checklist and a `[#D-42]`
  // are what the file said, and the file is what is being written.
  for (const [from, to] of map.pairs) landed[to] = row[from] ?? "";

  applyGridChange(block, index, rows.length - 1, 0);
  showToast(map.dropped.length
    ? `Row carried across. That table has no ${map.dropped.join(", ")} — those stayed behind.`
    : "Row carried across.");
}

// Somebody else saved the file this panel is reading. It owes no merge and has
// nothing typed into it -- it is a read -- so it just asks again. Clearing
// `asked` is what re-arms the fetch; the render that follows fires it, and a
// panel that is shut or on the other tab picks it up when it is next drawn.
function liveSprintRefChanged(key) {
  const ref = state.sprintRef;

  // The template was saved, so what counts as boilerplate just changed under
  // every file this panel can show. Re-armed rather than re-read: the render
  // that follows fires the fetch, and a panel that is shut or on the other tab
  // picks it up when it is next drawn.
  if (isTemplate(sprintFileKey(key))) {
    ref.boilerplate = null;
    ref.boilerplateAsked = false;
    if (state.view === "sprint" && !ref.shut && ref.tab === "ref") renderSprintSide();
    return;
  }

  if (ref.key === null || sprintFileKey(key) !== ref.key) return;
  ref.asked = null;
  if (state.view === "sprint" && !ref.shut && ref.tab === "ref") renderSprintSide();
}

// --- deliverable links ------------------------------------------------------

// **`D-42` in a sprint row is deliverable 42**, and this is the half of that
// which draws. The reference is text in your markdown; the chip it draws carries
// the deliverable's own tick and an arrow to it.
//
// Why the tick is the deliverable's rather than the row's Status cell: two places
// claiming to own "is this done" is what makes a two-way sync undefinable. Clear
// the tick on the Project tab and there is no value to write back into a Status
// column -- the work was maybe in `Testing`, and inventing `Not Started` would be
// the app editing your file with a guess. One owner and the reverse direction
// stops needing a definition: the chip is drawing the deliverable, so it is
// already right.
//
// The row's Status column is never read here and never written here. It stays
// your five-state note about how the work is going.
//
// This lives in `app.js` and reaches the editor through two seams it exposes,
// `registerCellInline` and `registerCellMenu`. That is the whole reason those
// exist: `editor.js` renders a cell but must not know what a deliverable is, and
// its own discipline is that a cell renders only what its menu can insert -- so
// the chip and the picker are registered together or neither is.

// Kept in step with `DELIVERABLE_REF` in `main.py`, which is what decides whether
// a row is linked at all. This one only decides where the chip is drawn.
//
// Two spellings, one written: `[#D-42]` is what the picker writes, `D-42` is what
// the files already on disk say. See the argument in `main.py`. `[#M-3]` is a
// checkpoint, bracketed only.
const DELIVERABLE_REF = /\[#([DM])-(\d+)\]|\bD-(\d+)\b/;

// `{kind, id}` out of whichever spelling matched.
const referencedKey = (match) => (match[1]
  ? { kind: match[1], id: Number(match[2]) }
  : { kind: "D", id: Number(match[3]) });

// A link's key, `D-42` or `M-3`, and the way back.
const refKey = (kind, id) => `${kind}-${id}`;
const parseRefKey = (key) => ({ kind: key[0], id: Number(key.slice(2)) });

// Whether a matched reference names this `kind` and `id`.
const namesRef = (match, kind, id) => {
  const found = referencedKey(match);
  return found.kind === kind && found.id === id;
};

// The roadmap's own list for one kind.
const linkableRows = (kind) => (kind === "M" ? state.allMilestones : state.allDeliverables);

// The word for one kind, for tooltips and the dead-reference note.
const refNoun = (kind) => (kind === "M" ? "checkpoint" : "deliverable");

// The deliverable a chip draws: the file's read links when they are in hand, the
// roadmap's own list when they are not.
//
// **The fallback is what makes a reference you have just typed draw at once.**
// `/api/sprints/{number}/links` is cached against `roadmapRevision`, and a sprint
// save deliberately does not move that counter -- a `PUT` per autosave debounce
// would re-read the fortnight to redraw a panel nothing had changed. So a fresh
// `D-42` is not in `byId` and would sit there as plain text until some unrelated
// roadmap write happened to re-read it. Everything a chip needs is already in
// `/api/deliverables`; only `rows`, the "named in N rows of this file" count, is
// the links' to answer, and it is a tooltip rather than the link.
//
// Null rather than a made-up link while there is nothing to answer from: no file
// open, the template (it plans no fortnight, so a live tick in it would link real
// data to a document about nothing), or the roadmap not read yet -- calling a
// reference dead before reading the roadmap would accuse it of being a typo.
function sprintLink(kind, id) {
  const found = state.sprintLinks.byKey.get(refKey(kind, id));
  if (found) return found;
  if (state.sprint.number === null || isTemplate(state.sprint.number)) return null;
  if (!state.allDeliverables.length && !state.allMilestones.length) return null;

  const one = linkableRows(kind).find((row) => row.id === id);
  if (!one) return { kind, id, label: "", rows: 1, missing: true };
  return {
    kind,
    id,
    label: "",
    rows: 1,
    missing: false,
    name: one.name,
    done: one.done,
    phase_id: one.phase_id ?? null,
    project_id: one.project_id,
    project_name: one.project_name,
  };
}

// Null rather than a node when there is nothing to draw the chip from:
// `firstCellInline` skips a rule that declines to build, and leaves the text it
// matched alone. So an unresolved `D-42` is the characters you typed, which is
// also exactly what it is in the file.
// `where.ownTick === false` is a surface saying it already draws a box for this
// line, so the chip must not draw a second one. **A tick belongs to one control**,
// and on a task line the control is the box at the front -- nearest the thumb, and
// the one every other line in the file has. The chip keeps the reference and the
// way through, which is all it ever was besides the tick.
//
// A table cell says nothing, so the chip carries its own box there: a row has no
// box of its own to hand it to.
function deliverableChip(match, where) {
  const { kind, id } = referencedKey(match);
  const link = sprintLink(kind, id);
  if (!link) return null;

  const chip = element("span", link.missing ? "cell-ref cell-ref-dead" : "cell-ref");
  if (link.missing) {
    // The characters you typed, in the spelling you typed them: a dead reference
    // is a typo to find in the file, so the file's own text is what to show.
    chip.textContent = match[0];
    chip.title = `No ${refNoun(kind)} ${id} in the roadmap — check the reference.`;
    return chip;
  }

  // The box is the only thing in a cell that is not "click here to type", so it
  // stops the click that would otherwise open the editor over it -- the same
  // reason and the same handling as a checkbox line.
  let box = null;
  if (!where || where.ownTick !== false) {
    box = element("input", "cell-ref-tick");
    box.type = "checkbox";
    box.checked = link.done;
    box.title = kind === "M"
      ? (link.done ? "Reached — untick to reopen" : "Not reached — tick when it is")
      : (link.done ? "Done — untick to reopen" : "Still ongoing — tick to finish");
    box.onclick = (event) => {
      event.stopPropagation();
      toggleLinked(kind, id, box.checked);
    };
  }

  // The reference stays on screen as written. The deliverable's name is the
  // tooltip rather than the label: the row already carries a task name you typed,
  // and drawing the name again would say the same thing twice in one cell.
  const label = element("span", "cell-ref-id", refKey(kind, id));

  // An `<a>` on purpose -- `sprintCellHost` lets a click through a link rather
  // than opening the editor under it, which is the behaviour a jump wants.
  const jump = element("a", "cell-ref-jump", "↗");
  jump.href = "#";
  jump.title = `Open ${link.name} in ${link.project_name || "its project"}`;
  jump.onclick = (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (kind === "M") jumpToMilestone(link.project_id, id);
    else jumpToDeliverable(id);
  };

  chip.title = link.rows > 1
    ? `${link.name} · ${link.project_name} · named in ${link.rows} rows of this file`
    : `${link.name} · ${link.project_name}`;
  if (box) chip.append(box);
  chip.append(label, jump);
  return chip;
}

// Nothing for an empty filter, which is the contract `registerCellMenu` states:
// `/` on its own is the editor's own inventory, and the roadmap only joins it
// once you have typed something to narrow it. `d` is the something that reaches
// all of them, since every key here starts with it.
// `lineUnique` is the editor's "one of these per line" mark, and this regex is why
// it exists: `row_references` and `line_reference` in `main.py` both take a line's
// **first** reference and stop, so a second one on the same line is not a second
// link -- it would draw a tick the file's own reader ignores. Picking again
// therefore moves the reference the line already has rather than adding one beside
// it. A second *line*, in the same cell or not, is its own link and takes its own
// reference.
function deliverableMenuEntries(filter) {
  if (!filter.trim()) return [];
  return [
    ...state.allDeliverables.map((one) => ({
      key: `d${one.id}`,
      label: one.name,
      markdown: `[#D-${one.id}] `,
      lineUnique: DELIVERABLE_REF,
    })),
    // The diamond is the timeline's checkpoint mark, and tells a checkpoint from
    // a deliverable of the same name.
    ...state.allMilestones.map((one) => ({
      key: `m${one.id}`,
      label: `◆ ${one.name}`,
      markdown: `[#M-${one.id}] `,
      lineUnique: DELIVERABLE_REF,
    })),
  ];
}

registerCellInline({ mark: DELIVERABLE_REF, render: deliverableChip });
registerCellMenu(deliverableMenuEntries);

// --- naming somebody in a cell ----------------------------------------------

// The `@` picker. Here rather than in `editor.js` for `registerCellMenu`'s
// reason: that file draws the menu and must not learn what a person is, any more
// than it may learn what a deliverable is. It knows one character; everything
// behind it comes through the seam.
//
// **What this writes is text, and that is the whole design.** `@QingHao` in a
// PIC cell is a convention the team had before the app did; the picker only
// spells it the way everybody else spells it, so `/api/mine` can match it. No
// row is written, no deliverable gains an assignee, and a name typed by hand
// works exactly as well as one picked -- see PROMPT.md amendment 6.
//
// No `lineUnique`: a row hands the work to one person and its review to another,
// and both are on the same line.
function personMenuEntries() {
  return state.people.map((person) => ({
    key: person.handle.toLowerCase(),
    // The handle is the label, because the handle is what gets written and a
    // menu that showed a full name would leave you guessing what landed. The
    // name rides behind it where the two differ.
    label: person.display_name && person.display_name !== person.handle
      ? `${person.handle} — ${person.display_name}`
      : person.handle,
    // The key is the handle lowercased, so printing it beside the label would
    // say the same word twice. `openSprintMenu` filters on it either way.
    hint: false,
    markdown: `@${person.handle} `,
  }));
}

// The directory, for the picker. Failing is quiet: the menu offers nothing, the
// handles people type by hand still work, and the next tab switch asks again.
async function loadPeople() {
  try {
    state.people = await api("/api/people");
  } catch (_) {
    // Left as it was rather than emptied -- a picker that forgets everybody
    // because one read failed is worse than a slightly stale one.
  }
}

registerCellMention(personMenuEntries);

// --- the Status column offers what has been typed before ------------------------
//
// PROMPT.md amendment 16. The year review counts a row once its Status reads
// done, so the column picks like a track: every value already written in a
// Status cell of any sprint file, most used first, with a dot saying whether the
// word counts as done. Anything typed is still allowed -- the list is a memory of
// the files, not a vocabulary.
let sprintStatuses = [];

async function loadSprintStatuses() {
  try {
    sprintStatuses = await api("/api/sprints/statuses");
  } catch (_) { /* the menu offers what it offered last time */ }
}

// `validation.column_name`, mirrored: emphasis and a trailing `(s)` dropped, so
// the cell checked here is the cell the year review reads.
const columnName = (header) => String(header || "").replace(/[*_`]/g, " ")
  .replace(/\(s\)/gi, "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();

function statusMenuEntries(header, typed) {
  if (columnName(header) !== "status") return [];
  const wanted = typed.toLowerCase();
  return sprintStatuses
    .filter((one) => !wanted || one.value.toLowerCase().startsWith(wanted))
    .map((one) => ({
      key: one.value.toLowerCase(),
      label: one.value,
      hint: false,
      note: one.count,
      dot: `is-${one.state}`,
      markdown: one.value,
    }));
}

registerCellColumnMenu(statusMenuEntries);

// --- a PIC split is checked where it is typed -------------------------------------
//
// `validation.pic_split`, mirrored: no percentages is an equal split; otherwise
// every name carries its share after it and they add up to 100. A cell that does
// not is flagged at the spot, and the year review counts that row for nobody
// until it is fixed. Only names the directory knows are read, as on the server.
const PIC_HEADERS = ["pic", "pics", "owner", "owners", "assignee", "assignees"];
const SHARE_PATTERN = /(\d+(?:\.\d+)?)\s*%/g;

function handleSpots(cell, handles) {
  let lowered = cell.toLowerCase();
  const spots = [];
  for (const handle of handles.slice().sort((a, b) => b.length - a.length)) {
    const needle = handle.toLowerCase();
    let start = 0;
    for (;;) {
      const at = lowered.indexOf(needle, start);
      if (at < 0) break;
      const after = at + needle.length;
      if (after < lowered.length && /[\p{L}\p{N}_-]/u.test(lowered[after])) {
        start = after;
        continue;
      }
      spots.push([at, handle]);
      lowered = lowered.slice(0, at) + " ".repeat(needle.length) + lowered.slice(after);
      break;
    }
  }
  return spots.sort((a, b) => a[0] - b[0]);
}

function picSplitProblem(cell, handles) {
  const percents = [...String(cell || "").matchAll(SHARE_PATTERN)];
  if (!percents.length) return "";
  const spots = handleSpots(cell, handles);
  if (!spots.length) return "";
  const given = new Map();
  for (const found of percents) {
    const before = spots.filter(([at]) => at < found.index);
    if (!before.length) return "Write each share after the name it belongs to.";
    const owner = before[before.length - 1][1];
    if (given.has(owner)) return `Two shares after @${owner}.`;
    given.set(owner, Number(found[1]));
  }
  const missing = spots.find(([, handle]) => !given.has(handle));
  if (missing) return `@${missing[1]} has no share. Give every name a share, or none.`;
  const total = [...given.values()].reduce((sum, value) => sum + value, 0);
  if (Math.abs(total - 100) > 0.01) {
    return `Shares add up to ${Math.round(total * 100) / 100}%, not 100%.`;
  }
  return "";
}

registerCellCheck((header, value) => PIC_HEADERS.includes(columnName(header))
  ? picSplitProblem(value, (state.people || []).map((person) => person.handle))
  : "");

// --- a task line's own link --------------------------------------------------

// **A checkbox line is a unit of work, so it can be one of the roadmap's.** The
// two halves are the editor's `registerLineOwner` and `registerLineAction` seams,
// and they are registered together for the same reason the two above are: the
// action is the only way to give a line an owner, so an owner nothing can create
// would be a state you could only reach by typing the reference by hand.
//
// What the owner does: the line's box draws the deliverable's tick, and pressing
// it ticks the deliverable. The marker in the file is written too -- your file
// keeps saying what you ticked -- but the roadmap is what the box *shows*, so the
// two cannot sit there disagreeing about a line you are looking at.

// The line's first reference, resolved, or null when it has none, when it names
// nothing, or when there is no roadmap read yet to say either way.
function lineDeliverable(text) {
  const found = DELIVERABLE_REF.exec(text);
  if (!found) return null;
  const { kind, id } = referencedKey(found);
  const link = sprintLink(kind, id);
  if (!link || link.missing) return null;
  return { kind, id, link };
}

function deliverableLineOwner(text) {
  const owned = lineDeliverable(text);
  if (!owned) return null;
  const { kind, id, link } = owned;
  const title = kind === "M"
    ? (link.done
      ? `${link.name} is reached. Untick to reopen the checkpoint on the roadmap.`
      : `${link.name} is not reached yet. Tick to mark the checkpoint reached.`)
    : (link.done
      ? `${link.name} is done. Untick to reopen it on the roadmap.`
      : `${link.name} is still ongoing. Tick to finish it on the roadmap.`);
  return {
    done: Boolean(link.done),
    title,
    toggle: (done) => toggleLinked(kind, id, done),
  };
}

// One glyph in front of both labels, line and row alike, so "this press is about a
// link" reads before the word does. Part of the label rather than a span of its
// own: the seam hands the editor a string, and a press is not worth a second seam.
const SYNC_ICON = "🔗";

// The press that opens the picker. Offered on every task line rather than only on
// an unlinked one: picking again is how a line's reference is *moved*, which is
// the gesture for "this turned out to be the other deliverable".
//
// Null in the template, for `loadSprintLinks`' reason -- it plans no fortnight, so
// a link from it would point real roadmap state at a document about nothing.
function deliverableLineAction(text) {
  const number = state.sprint.number;
  if (number === null || isTemplate(number)) return null;
  const owned = lineDeliverable(text);
  return {
    label: owned ? `${SYNC_ICON} Linked` : `${SYNC_ICON} Sync`,
    title: owned
      ? `Synced to ${owned.link.name} — press to sync it elsewhere, or pick it again to unlink`
      : "Sync this line to a deliverable or checkpoint",
    run: (press, current, write, where) => openSyncPicker(press,
      owned ? refKey(owned.kind, owned.id) : null,
      (key) => linkTickedLine(press, key, current, write, where),
      owned ? () => write(withoutReference(current)) : null),
  };
}

registerLineOwner(deliverableLineOwner);
registerLineAction(deliverableLineAction);

// --- a checkbox line inside a table cell -------------------------------------

// **The line is the unit here too.** A cell often holds a checklist rather than
// one task, and `row_references` in `main.py` reads each of its lines as its own
// link -- so each gets the press a task line outside the table has, through
// `registerCellLineAction`.
//
// Per line and not per row: a row that plans three things names three
// deliverables, and a single press somewhere in the row could only ever mean one
// of them. The provider, the picker and the write are the list line's; all that
// differs is which surface drew the press.
function deliverableCellLineAction(text) {
  return deliverableLineAction(text);
}

// The same owner a task line outside the table has. A checkbox line in a cell is
// the same unit of work, so its box draws the deliverable's tick and pressing it
// ticks the deliverable -- and the cell's own marker is written too, so the file
// keeps saying what you ticked.
registerCellLineOwner(deliverableLineOwner);
registerCellLineAction(deliverableCellLineAction);

// One reference per line, so a line that has one has it **moved** rather than
// joined by a second. Same rule as a table row's, and the same reason:
// `line_reference` in `main.py` takes the first and stops.
function withReference(text, key) {
  const mark = `[#${key}]`;
  const found = DELIVERABLE_REF.exec(text);
  if (found) {
    return text.slice(0, found.index) + mark + text.slice(found.index + found[0].length);
  }
  const base = text.replace(/\s+$/, "");
  return base ? `${base} ${mark}` : mark;
}

// The reverse. The line keeps its marker, its box and its words -- only the
// reference goes, and **nothing is ticked or unticked by unlinking**: the box was
// drawing the deliverable's state, and the file's own marker already says the
// same thing, so it stays exactly as it was drawn.
//
// The gap the reference leaves is closed, because `Ship it [#D-42]` unlinked
// should read `Ship it` and not `Ship it ` -- a trailing space is a diff nobody
// asked for.
function withoutReference(text) {
  const found = DELIVERABLE_REF.exec(text);
  if (!found) return text;
  const cut = text.slice(0, found.index) + text.slice(found.index + found[0].length);
  return cut.replace(/[ \t]{2,}/g, " ").replace(/[ \t]+$/, "");
}

// --- tasks taken from the roadmap --------------------------------------------

// **The other direction.** Everything above links a line you have already typed;
// this writes the lines. `/` on an empty block offers one entry, it opens the
// picker in its many-pick mode, and every deliverable marked lands as its own task
// line carrying its own reference -- the same text the picker would have written
// onto a line you typed yourself, and the same text you could type by hand.
//
// **It reverses a decision, so the line it is on is worth writing down.** An
// insert was asked for on 2026-08-17 and refused, as one step from allocating
// deliverables into sprints -- a Phase 2 non-goal, and still one. What keeps this
// on the safe side of it is what it writes: a name and a `[#D-42]`, nothing else.
// No points, no dates, no owner, no sum, nothing stored anywhere but the markdown
// file, and nothing that reads back as an allocation. The scope panel beside it
// still writes nothing at all.
//
// Registered through `registerBlockMenu` for `registerCellMenu`'s reason:
// `editor.js` draws the menu and must not learn what a deliverable is.
function roadmapMenuEntries() {
  const number = state.sprint.number;
  // The template's reason is `loadSprintLinks`': it plans no fortnight and copies
  // into every future file, so a reference written into it would point real
  // roadmap state at a document about nothing.
  if (number === null || isTemplate(number)) return [];
  // Nothing to offer until the roadmap has been read. An entry that opens an
  // empty picker teaches nothing about why it is empty.
  if (!state.allDeliverables.length) return [];
  return [{
    key: "roadmap",
    label: "Tasks from the roadmap",
    run: openRoadmapTasks,
  }];
}

registerBlockMenu(roadmapMenuEntries);

// The picker, anchored to the box the slash was typed in.
//
// **The `/roadmap` text is left to commit.** Focusing the picker's search blurs
// that box, and a blur commits what was typed -- which is the editor's own stated
// answer for blurring past an open menu. So the block becomes a paragraph reading
// `/roadmap`, the insert below replaces it, and closing the picker without marking
// anything leaves that paragraph on screen one edit from gone. Deliberate: the
// alternative is this file reaching in to undo a commit the editor owns.
function openRoadmapTasks(index, area) {
  const number = state.sprint.number;
  openSyncPicker(area, null,
    (keys) => insertRoadmapTasks(number, index, keys.map((key) => parseRefKey(key).id)),
    null, { many: true, kinds: ["D"] });
}

// One task line per deliverable, in the order they were marked.
//
// **The box is written ticked when the deliverable is done**, which is the answer
// `linkTickedLine` reaches by asking: a linked line's box draws the deliverable,
// so a fresh line showing `[ ]` for something already finished would be a
// disagreement nobody typed. Nothing on the roadmap is written from here.
function roadmapTaskLine(one) {
  const link = sprintLink("D", one.id);
  const done = Boolean(link && !link.missing ? link.done : one.done);
  return `- [${done ? "x" : " "}] ${withReference(one.name, refKey("D", one.id))}`;
}

async function insertRoadmapTasks(number, index, ids) {
  const rows = ids
    .map((id) => state.allDeliverables.find((one) => one.id === id))
    .filter(Boolean);
  if (!rows.length) return;

  // The blur commit is already in flight -- see `openRoadmapTasks` -- and a commit
  // splices at the index it began with, so this waits for it rather than racing
  // it. What it leaves behind is one paragraph, because `/roadmap` is one line with
  // no whitespace in it, so `index` still names the block to replace.
  await sprintCommit;
  if (state.sprint.number !== number || !state.sprint.blocks[index]) return;

  const lines = rows.map(roadmapTaskLine);
  await commitSprintBlock(index, lines.join("\n"));
  // The last line, so the caret is where the next thing gets typed. Only when the
  // split gave back what it should have: a failed commit has kept the text as a
  // draft and opening a line of it would fight that.
  const fresh = state.sprint.blocks[index];
  if (fresh && fresh.type === "list") editSprintBlock(index, lines.length - 1);
}

// --- saying what just happened ------------------------------------------------

// One notice at a time, at the foot of the window, gone in eight seconds or when
// you dismiss it. Built and removed like the picker: no element in `index.html`
// to keep in step, and no `hidden` attribute to be caught by the `display` trap.
//
// This exists for one message -- a sprint file rewritten by a tick you made
// somewhere else -- and should stay that narrow. An app that announces its every
// success is one you stop reading.
const toast = { node: null, timer: null, onClose: null };

// `onClose` runs on every way out except Undo -- timeout, ×, or a newer toast.
function hideToast() {
  clearTimeout(toast.timer);
  if (toast.node) toast.node.remove();
  const onClose = toast.onClose;
  toast.node = null;
  toast.timer = null;
  toast.onClose = null;
  if (onClose) onClose();
}

// `extras.action` is an offer rather than a reversal -- `{label, title, run}`,
// drawn before Undo because it is the thing you would click. It is how a toast
// can hand you the next step without the tool taking it for you: the one caller
// is the tick that finishes a phase, and the button it draws is the person rule
// 4 requires between a tick and a stored status.
//
// `extras.undoTitle` because Undo's own tooltip used to name the sprint marker,
// which is a lie on any toast that is not about a tick.
function showToast(text, undo, extras) {
  hideToast();
  const node = element("div", "app-toast");
  node.appendChild(element("span", "app-toast-text", text));

  const offer = extras && extras.action;
  if (offer) {
    const act = element("button", "app-toast-act", offer.label);
    act.type = "button";
    act.title = offer.title || "";
    act.onclick = () => {
      hideToast();
      offer.run();
    };
    node.appendChild(act);
  }

  if (undo) {
    const back = element("button", "app-toast-undo", "Undo");
    back.type = "button";
    back.title = (extras && extras.undoTitle)
      || "Put the marker back and clear the tick";
    back.onclick = () => {
      toast.onClose = null;
      hideToast();
      undo();
    };
    node.appendChild(back);
  }

  const close = element("button", "app-toast-close", "×");
  close.type = "button";
  close.title = "Dismiss";
  close.onclick = hideToast;
  node.appendChild(close);

  document.body.appendChild(node);
  toast.node = node;
  toast.onClose = (extras && extras.onClose) || null;
  toast.timer = setTimeout(hideToast, 8000);
}

// --- deferred deletes --------------------------------------------------------

// A delete is held for the toast's eight seconds, then sent. Undo just forgets
// it, so ids, deliverables, links and history all survive -- nothing to restore.
// Key is `kind:id`; the loaders filter these out so every view agrees.
const pendingDeletes = new Map();

const isPendingDelete = (kind, id) => pendingDeletes.has(`${kind}:${id}`);

function deferDelete(kind, id, path, text, reload) {
  const key = `${kind}:${id}`;
  const settle = () => {
    const live = pendingDeletes.has(key);
    pendingDeletes.delete(key);
    return live;
  };
  const commit = async () => {
    if (!settle()) return;
    try {
      await api(path, { method: "DELETE" });
    } catch (failure) {
      showToast(`Could not delete: ${failure.message}`);
    }
    await reload();
  };
  const undo = async () => {
    if (settle()) await reload();
  };
  pendingDeletes.set(key, path);
  showToast(text, undo, {
    undoTitle: "Bring it back -- nothing has been deleted yet",
    onClose: commit,
  });
  return reload();
}

// Leaving inside the window still deletes: `keepalive` outlives the page.
window.addEventListener("pagehide", () => {
  for (const path of pendingDeletes.values()) {
    fetch(path, { method: "DELETE", keepalive: true });
  }
  pendingDeletes.clear();
});

// --- the sync picker ---------------------------------------------------------

// **The fortnight first, the roadmap behind it.** A sprint file plans the work
// that overlaps its dates, so those are the deliverables worth offering; the rest
// of the roadmap is one press away rather than absent, because a plan that reaches
// forward is a thing people write and refusing to link it would be an opinion
// about scheduling this app does not get to have.
//
// Grouped by project, sub-headed by phase, in the scope panel's own lane colours:
// the two lists are answering the same question a foot apart, and a deliverable
// should look the same in both.
//
// Built and removed rather than hidden. Nothing in here is toggled with the
// `hidden` attribute, so nothing here can be caught by the `display` trap that
// `css_check.js` exists for.
const syncPicker = { node: null, dismiss: null };

function closeSyncPicker() {
  if (!syncPicker.node) return;
  document.removeEventListener("mousedown", syncPicker.dismiss, true);
  syncPicker.node.remove();
  syncPicker.node = null;
  syncPicker.dismiss = null;
}

// The keys the open fortnight has in scope -- its deliverables and its
// checkpoints -- or null while the slice has not been read. Null rather than an
// empty set, because "nothing in scope" and "not read yet" want different words.
function scopedRefKeys() {
  const slice = state.sprintScope.slice;
  if (!slice) return null;
  const keys = new Set();
  for (const lane of slice.lanes) {
    for (const one of lane.deliverables) keys.add(refKey("D", one.id));
  }
  for (const one of slice.milestones || []) keys.add(refKey("M", one.id));
  return keys;
}

// The picker's rows: deliverables, then checkpoints, each carrying its `key`.
// Checkpoints take the phase heading slot, since they belong to no phase.
function pickerItems(kinds) {
  const items = [];
  if (kinds.includes("D")) {
    for (const one of state.allDeliverables) {
      items.push({ ...one, kind: "D", key: refKey("D", one.id) });
    }
  }
  if (kinds.includes("M")) {
    for (const one of state.allMilestones) {
      items.push({ ...one, kind: "M", key: refKey("M", one.id),
        phase_id: "M", phase_name: "◆ Checkpoints" });
    }
  }
  return items;
}

// Rows in list order, grouped project by project and phase by phase, with a
// project's checkpoints after its phases. The order inside a group is the API's
// own -- by id -- so a name edited elsewhere does not reshuffle the list.
function pickerGroups(rows) {
  const groups = [];
  const at = new Map();
  for (const one of rows) {
    const key = `${one.project_id}#${one.phase_id}`;
    let group = at.get(key);
    if (!group) {
      group = {
        key,
        project_id: one.project_id,
        project_name: one.project_name || "No project",
        phase_name: one.phase_name || "",
        rows: [],
      };
      at.set(key, group);
      groups.push(group);
    }
    group.rows.push(one);
  }
  const first = new Map();
  groups.forEach((group, index) => {
    if (!first.has(group.project_id)) first.set(group.project_id, index);
  });
  return groups.sort((a, b) => first.get(a.project_id) - first.get(b.project_id));
}

function pickerMatches(one, filter) {
  if (!filter) return true;
  const hay = `${one.name} ${one.project_name} ${one.phase_name} ${one.key}`;
  return hay.toLowerCase().includes(filter);
}

// `unlink` is null on a line that has no reference yet. When it is given, picking
// the row already linked -- the one drawn `.here` -- takes the reference off
// instead of writing it again. **A link you cannot undo is a link you hesitate to
// make**, and picking the same thing twice is the gesture people try first.
//
// `options.many` makes it a **many-pick** picker: a press marks a row instead of
// closing the panel, and `choose` is handed the ids in the order they were marked
// when the press at the foot is made. One picker rather than two, because writing
// a reference and writing a task line are the same question -- *which deliverable*
// -- and the fortnight toggle, the grouping and the keyboard are worth having once.
//
// **Selection is a fill on the row, never a second checkbox.** Every row already
// draws one for the deliverable's own tick, and a box beside it that meant
// "chosen" is exactly the two-box confusion a linked line had before the chip
// handed its tick over.
//
// Rows and `currentKey` are keys -- `D-42`, `M-3` -- and so is what `choose` is
// handed. `options.kinds` narrows the list; the default offers both.
function openSyncPicker(anchor, currentKey, choose, unlink = null, options = {}) {
  closeSyncPicker();

  const kinds = options.kinds || ["D", "M"];
  const items = pickerItems(kinds);
  const panel = element("div", "sync-picker");
  const head = element("div", "sync-picker-head");
  const search = element("input", "sync-picker-search");
  search.type = "text";
  search.placeholder = kinds.includes("M")
    ? "Search deliverables and checkpoints"
    : "Search deliverables";
  const tally = element("span", "sync-picker-tally");
  head.append(search, tally);

  const list = element("div", "sync-picker-list");
  const foot = element("div", "sync-picker-foot");
  const scopeOnly = element("button", "sync-picker-scope");
  const everything = element("button", "sync-picker-scope");
  scopeOnly.type = "button";
  everything.type = "button";
  const many = Boolean(options.many);
  const hint = element("span", "sync-picker-hint",
    many ? "↑↓ · ⏎ mark · ⌃⏎ add · esc" : "↑↓ · ⏎ · esc");
  const add = many ? element("button", "sync-picker-add btn-primary") : null;
  foot.append(scopeOnly, everything, hint);
  if (add) {
    add.type = "button";
    add.title = "Write one task line per deliverable marked above";
    foot.appendChild(add);
  }
  panel.append(head, list, foot);

  const allScoped = scopedRefKeys();
  // Only the kinds on offer: a deliverables-only picker must not count the
  // fortnight's checkpoints as in scope.
  const scoped = allScoped && new Set([...allScoped].filter((key) => kinds.includes(key[0])));
  // The roadmap outright when there is no fortnight to narrow to: an empty list
  // with a toggle to press is a worse answer than the list you can use.
  let wide = scoped === null || scoped.size === 0;
  let selected = 0;
  let shown = [];

  // The keys marked so far, in the order they were marked -- which is the order
  // they are written in. Many-pick only; empty everywhere else.
  const taken = [];

  // One place, so the keyboard and the mouse cannot disagree about what picking
  // the row you are already on means. In many-pick mode a press marks and
  // unmarks, and nothing is written until the press at the foot.
  const pick = (key) => {
    if (many) {
      const at = taken.indexOf(key);
      if (at === -1) taken.push(key);
      else taken.splice(at, 1);
      draw();
      return;
    }
    closeSyncPicker();
    if (key === currentKey && unlink) unlink();
    else choose(key);
  };

  const commit = () => {
    if (!taken.length) return;
    const ids = taken.slice();
    closeSyncPicker();
    choose(ids);
  };

  const draw = () => {
    const filter = search.value.trim().toLowerCase();
    const pool = wide || !scoped
      ? items
      : items.filter((one) => scoped.has(one.key));
    shown = pool.filter((one) => pickerMatches(one, filter));
    if (selected >= shown.length) selected = Math.max(0, shown.length - 1);

    tally.textContent = `${shown.length} of ${pool.length}`;
    scopeOnly.textContent = `In scope (${scoped ? scoped.size : 0})`;
    everything.textContent = `Whole roadmap (${items.length})`;
    scopeOnly.disabled = !scoped || scoped.size === 0;
    scopeOnly.classList.toggle("on", !wide);
    everything.classList.toggle("on", wide);
    if (add) {
      // The count and not just "Add": what the press writes is several lines, and
      // a marked row can be scrolled out of sight above it.
      add.textContent = taken.length === 1 ? "Add 1 task" : `Add ${taken.length} tasks`;
      add.disabled = taken.length === 0;
    }

    list.textContent = "";
    if (shown.length === 0) {
      list.appendChild(element("p", "sync-picker-empty", wide
        ? "Nothing in the roadmap matches. This picker only writes a reference — name the deliverable on the Project tab first."
        : "Nothing in this fortnight matches. Widen to the whole roadmap, or name it on the Project tab first."));
      return;
    }

    // The scope panel's own colours, so a deliverable reads the same in the panel
    // and in the picker a foot away from it. Empty while there is no fortnight
    // read: an uncoloured group is honest about there being nothing to colour by.
    const hues = state.sprintScope.slice
      ? laneColours(state.sprintScope.slice.lanes)
      : new Map();

    for (const group of pickerGroups(shown)) {
      const title = element("div", "sync-picker-group");
      const colour = hues.get(group.project_id);
      if (colour) title.style.setProperty("--lane-hue", colour);
      title.appendChild(element("span", "sync-picker-project", group.project_name));
      if (group.phase_name) {
        title.appendChild(element("span", "sync-picker-phase", group.phase_name));
      }
      list.appendChild(title);

      for (const one of group.rows) {
        const row = element("div", "sync-picker-row");
        if (shown[selected] && shown[selected].key === one.key) {
          row.setAttribute("aria-selected", "true");
        }
        const here = one.key === currentKey;
        if (here) row.classList.add("here");
        // Marked for writing, and -- separately -- already named somewhere in the
        // open file. The second is a note and never a refusal: a deliverable
        // carried over into the next fortnight is named twice on purpose, and
        // `sprint_task_refs` keeps repeats for that reason.
        if (many && taken.includes(one.key)) row.classList.add("picked");
        const named = many && state.sprintLinks.byKey.has(one.key);
        if (named) row.classList.add("named");
        const tick = element("input", null);
        tick.type = "checkbox";
        tick.checked = Boolean(one.done);
        tick.disabled = true;
        const name = element("span", one.done ? "sync-picker-name done" : "sync-picker-name",
          one.name);
        row.append(tick, name, element("span", "sync-picker-ref", one.key));
        // The row you are already linked to says what pressing it does, because
        // what it does there is the opposite of what it does everywhere else.
        if (here && unlink) row.title = "Linked to this line — press again to unlink";
        else if (here) row.title = "Linked to this line";
        else if (named) row.title = "Already named in this file — pick it to name it again";
        else if (one.kind === "M") row.title = one.done ? "Already reached" : "Not reached yet";
        else row.title = one.done ? "Already done" : "Not done yet";
        // `mousedown` rather than `click`: the press must not blur the search field
        // first, which is what closes the picker.
        row.onmousedown = (event) => {
          event.preventDefault();
          pick(one.key);
        };
        list.appendChild(row);
      }
    }
  };

  search.oninput = () => {
    selected = 0;
    draw();
  };

  search.onkeydown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeSyncPicker();
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      // `Ctrl`/`Cmd`+`Enter` is the write, so `Enter` stays the mark and a
      // many-pick run never needs the mouse: mark, mark, mark, write.
      if (many && (event.ctrlKey || event.metaKey)) commit();
      else if (shown[selected]) pick(shown[selected].key);
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      if (shown.length) selected = (selected + step + shown.length) % shown.length;
      draw();
      const here = list.querySelector('[aria-selected="true"]');
      if (here) here.scrollIntoView({ block: "nearest" });
    }
  };

  scopeOnly.onclick = () => {
    wide = false;
    selected = 0;
    draw();
    search.focus();
  };
  everything.onclick = () => {
    wide = true;
    selected = 0;
    draw();
    search.focus();
  };

  // `mousedown` like the rows, and for the same reason: the press must not blur
  // the search field, which is what the dismiss handler closes the panel on.
  if (add) {
    add.onmousedown = (event) => {
      event.preventDefault();
      commit();
    };
  }

  // Filled before it is placed: an empty panel measures a few pixels tall, and a
  // panel placed on that measurement is one that fits everywhere and then grows
  // off the bottom of the window.
  document.body.appendChild(panel);
  draw();
  placeSyncPicker(panel, anchor);
  search.focus();

  // Capture, so a press anywhere else closes this before that press does whatever
  // else it was going to do.
  syncPicker.node = panel;
  syncPicker.dismiss = (event) => {
    if (!panel.contains(event.target)) closeSyncPicker();
  };
  document.addEventListener("mousedown", syncPicker.dismiss, true);
}

// Under the press it was opened from, flipped above it when there is no room
// below, and pushed back inside the window when there is room for neither -- a
// panel hanging off the bottom edge is a list you cannot reach the end of.
// `position: fixed`, so the numbers are viewport ones and a scrolled document
// needs no correction.
function placeSyncPicker(panel, anchor) {
  const at = anchor.getBoundingClientRect();
  const size = panel.getBoundingClientRect();
  const below = window.innerHeight - at.bottom;
  const wanted = below > size.height + 8 || at.top < size.height + 8
    ? at.bottom + 4
    : at.top - size.height - 4;
  const top = Math.max(8, Math.min(wanted, window.innerHeight - size.height - 8));
  const left = Math.max(8, Math.min(at.left, window.innerWidth - size.width - 8));
  panel.style.top = `${top}px`;
  panel.style.left = `${left}px`;
}

// --- linking two records that already disagree --------------------------------

// **Linking is where a line's box and a deliverable's tick meet, and they may
// already say different things.** Neither is wrong: the box is what the file
// recorded and the tick is what the roadmap recorded, both were typed by someone
// on purpose, and this app does not get to pick between two user-entered states.
// So it asks once, at the moment the link is made, and from then on there is one
// answer -- the box draws the deliverable, and the question cannot come back.
//
// Asked **only** when they disagree. A question with one possible answer is a
// keystroke tax, so agreeing states link silently, as they always have.
//
// Nothing is repaired here and nothing is inferred: cancelling writes neither the
// reference nor either tick, which is the same stance as the rest of the app --
// every rule reports, and the user's press is what changes something.
function linkTickedLine(anchor, key, current, write, where) {
  const { kind, id } = parseRefKey(key);
  const text = withReference(current, key);
  const link = sprintLink(kind, id);
  const lineDone = Boolean(where && where.done);
  // A reference to nothing has no state to disagree with, and neither has a
  // roadmap that has not been read yet.
  if (!link || link.missing || Boolean(link.done) === lineDone) {
    write(text);
    return;
  }

  openTickConflict(anchor, link, lineDone, (winner) => {
    if (winner === "line") {
      // The file's answer wins: the line keeps the box it has and the roadmap is
      // told. `toggleLinked` is the same write the box itself makes,
      // so this reaches every other file naming it, exactly as a press would.
      write(text);
      toggleLinked(kind, id, lineDone);
      return;
    }
    // The roadmap's answer wins: the reference and the marker are written
    // together, so the file agrees with the box before the next render draws it.
    write(text, Boolean(link.done));
  });
}

// Built and removed like the picker, anchored to the same press, and dismissed
// the same way -- no element in `index.html` to keep in step, and no `hidden`
// attribute for the `display` trap to catch.
const tickConflict = { node: null, dismiss: null, keys: null };

function closeTickConflict() {
  if (!tickConflict.node) return;
  document.removeEventListener("mousedown", tickConflict.dismiss, true);
  document.removeEventListener("keydown", tickConflict.keys, true);
  tickConflict.node.remove();
  tickConflict.node = null;
  tickConflict.dismiss = null;
  tickConflict.keys = null;
}

// The two states, spelled out as what each one would do rather than as "yes" and
// "no": the press has to say which record is about to change, because one of them
// is a file and the other is the roadmap.
function openTickConflict(anchor, link, lineDone, choose) {
  closeTickConflict();

  const panel = element("div", "tick-conflict");
  panel.appendChild(element("p", "tick-conflict-head",
    `${link.name} is ${link.done ? "done" : "not done"} on the roadmap.`));
  panel.appendChild(element("p", "tick-conflict-note",
    `This line says ${lineDone ? "done" : "not done"}. Which one starts the link?`));

  const answer = (winner) => {
    closeTickConflict();
    choose(winner);
  };

  const roadmap = element("button", "tick-conflict-pick",
    `Take the roadmap's — ${link.done ? "tick" : "untick"} this line`);
  roadmap.type = "button";
  roadmap.title = "The line's box is rewritten to match the deliverable.";
  roadmap.onclick = () => answer("deliverable");

  const file = element("button", "tick-conflict-pick",
    `Take this line's — mark ${link.name} ${lineDone ? "done" : "not done"}`);
  file.type = "button";
  file.title = "The roadmap is written to match, and every other file naming it follows.";
  file.onclick = () => answer("line");

  panel.append(roadmap, file);
  panel.appendChild(element("p", "tick-conflict-hint", "esc · don't link"));

  document.body.appendChild(panel);
  placeSyncPicker(panel, anchor);
  roadmap.focus();

  tickConflict.node = panel;
  // Dismissing is cancelling: nothing has been written yet, so the line is left
  // exactly as it was, unlinked.
  tickConflict.dismiss = (event) => {
    if (!panel.contains(event.target)) closeTickConflict();
  };
  tickConflict.keys = (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    closeTickConflict();
  };
  document.addEventListener("mousedown", tickConflict.dismiss, true);
  document.addEventListener("keydown", tickConflict.keys, true);
}

// Same shape as `scopeKey` and for the same reason: the answer can change when
// the roadmap does, so the key says which edition it was read at. The file is in
// it too, because switching file changes the question entirely.
const sprintLinksKey = () => `${state.sprint.number}#${state.roadmapRevision}`;

// Fired from the render and re-rendering when it lands, like `loadSprintScope`.
// `asked` is set before the request and never cleared on failure, so a refusal
// leaves the chips undrawn rather than asking again on every keystroke.
async function loadSprintLinks() {
  const links = state.sprintLinks;
  const number = state.sprint.number;
  // The template plans no fortnight and copies into every future file, so a live
  // tick in it would be a link to real data from a document about nothing.
  if (number === null || isTemplate(number)) {
    links.asked = null;
    links.byKey = new Map();
    links.error = "";
    return;
  }

  const key = sprintLinksKey();
  if (links.asked === key) return;
  links.asked = key;
  try {
    const [found, all, checkpoints] = await Promise.all([
      api(`/api/sprints/${number}/links`),
      api("/api/deliverables"),
      api("/api/milestones"),
    ]);
    links.byKey = new Map(found.map((one) => [refKey(one.kind, one.id), one]));
    state.allDeliverables = all;
    state.allMilestones = checkpoints;
    links.error = "";
  } catch (failure) {
    links.byKey = new Map();
    links.error = failure.message;
  }
  // Only if the page is still asking the same question -- switching file
  // mid-flight must not paint the previous file's links over the new one's.
  if (sprintLinksKey() === key) renderSprintView();
}

// The write, and the only one this feature makes. Optimistic on the way out so
// the box does not flick back while the request is in the air; the PUT moves
// `roadmapRevision`, so the render behind it re-reads the links and the server's
// answer is what survives.
function toggleLinked(kind, id, done) {
  return kind === "M" ? toggleLinkedMilestone(id, done) : toggleLinkedDeliverable(id, done);
}

async function toggleLinkedDeliverable(id, done) {
  const link = state.sprintLinks.byKey.get(refKey("D", id));
  if (link) link.done = done;
  // The roadmap copy too, because a chip drawn from the fallback above is built
  // fresh from this row on every render -- setting it only on a link object that
  // may not exist would let the box flick back on the next draw.
  const one = state.allDeliverables.find((row) => row.id === id);
  if (one) one.done = done;
  await api(`/api/deliverables/${id}`, {
    method: "PUT",
    body: JSON.stringify({ done }),
  });
  const marks = await pushMarks("D", id, done);
  renderSprintView();
  // No ready-to-close offer here: a Sprint-tab tick reaches deliverables the
  // open plan does not hold, so there is no phase to name. The bell counts them
  // all -- see `phaseJustFinished`.
  announceTick(deliverableName(id), done, marks,
    () => toggleLinkedDeliverable(id, !done), null);
}

// The checkpoint's twin of the above. Ticking one can move its project's stage,
// which the PUT's roadmap announcement redraws everywhere.
async function toggleLinkedMilestone(id, done) {
  const link = state.sprintLinks.byKey.get(refKey("M", id));
  if (link) link.done = done;
  const one = state.allMilestones.find((row) => row.id === id);
  if (one) one.done = done;
  await api(`/api/milestones/${id}`, {
    method: "PUT",
    body: JSON.stringify({ achieved: done }),
  });
  const marks = await pushMarks("M", id, done);
  renderSprintView();
  announceTick(milestoneName(id), done, marks,
    () => toggleLinkedMilestone(id, !done), null);
}

// --- the tick, going out to the files ----------------------------------------

// **The reverse direction, and the only writing this app does to a document you
// did not type in.** A task line's box draws the deliverable, so a tick anywhere
// has to reach the marker on that line -- otherwise the file says one thing and
// the screen beside it says another.
//
// Narrow on purpose: task markers only. A table row has no marker and its Status
// column stays a note the app has no opinion about, so a deliverable named only
// in tables changes nothing here and nothing is announced.
//
// The file the editor is holding unsaved is the editor's own to change. Its disk
// copy is already behind what is on screen, and a server write under it is how a
// half-typed line goes missing -- so it is named in `skip` and flipped in memory
// instead, riding out on the next autosave.
async function pushMarks(kind, id, done) {
  const open = state.sprint.number;
  const holding = open !== null && !isTemplate(open) && sprintHasUnsavedWork();
  const answer = await api("/api/sprints/marks", {
    method: "POST",
    body: JSON.stringify({
      [kind === "M" ? "milestone_id" : "deliverable_id"]: id,
      done,
      skip: holding ? [open] : [],
    }),
  });

  const changed = answer.files || [];
  const mine = holding ? markOpenSprint(kind, id, done) : 0;

  // A file the server wrote that is also the one on screen. It had no unsaved
  // work -- that is why it was not skipped -- but its mtime has moved, and the
  // next autosave quotes the old one and would be refused as a conflict.
  if (open !== null && changed.some((one) => one.number === open)) {
    await loadSprintFile(open);
    renderSprintView();
  }
  return { changed, mine };
}

// The same flip as `marked_for` in `main.py`, against the blocks in memory. Kept
// in step with it; the server's is the one that decides what is on disk.
const TASK_MARKER = /^([ \t]*(?:>[ \t]*)*(?:[-*+]|\d{1,9}[.)])[ \t]+)\[([ xX])\]/;

// A checkbox line inside a cell, in either spelling. `_CELL_MARKER` in `main.py`
// is the same expression, and the two are kept in step for the same reason
// `TASK_MARKER` is: the server decides what is on disk, this decides what the
// open file shows until the next save carries it there.
const CELL_MARKER = /^([ \t]*)(☐|☑|(?:[-*+]|\d{1,9}[.)])[ \t]+\[[ xX]\])/;

// One consequence worth stating: a block being typed in at this moment holds its
// text in `sprint.draft`, and the draft is written back over `raw` when the edit
// lands. So a flip that arrives while you are editing that very line loses to
// what you type, which is the right way round for it to lose.
function markOpenSprint(kind, id, done) {
  let changed = 0;
  for (const block of state.sprint.blocks) {
    if (block.table) {
      changed += markOpenSprintTable(block, kind, id, done);
      continue;
    }
    if (block.type !== "list" && block.type !== "quote") continue;
    block.raw = block.raw.split("\n").map((line) => {
      const found = TASK_MARKER.exec(line);
      if (!found) return line;
      const rest = line.slice(found[0].length);
      const reference = DELIVERABLE_REF.exec(rest);
      if (!reference || !namesRef(reference, kind, id)) return line;
      if ((found[2].toLowerCase() === "x") === done) return line;
      changed += 1;
      return `${found[1]}[${done ? "x" : " "}]${rest}`;
    }).join("\n");
  }
  if (changed) scheduleSprintSave();
  return changed;
}

// The same flip inside a table the editor is holding. The grid is the client's
// copy of the table -- `serialiseEditedTables` turns it back into markdown at save
// time -- so the write is to the cell value and the block is flagged, exactly as a
// press on the box in that cell would leave it.
function markOpenSprintTable(block, kind, id, done) {
  let changed = 0;
  for (const row of block.table.rows) {
    row.forEach((cell, column) => {
      const lines = String(cell ?? "").replace(/<br\s*\/?>/gi, "\n").split("\n");
      let touched = 0;
      const written = lines.map((line) => {
        const found = CELL_MARKER.exec(line);
        if (!found) return line;
        const rest = line.slice(found[0].length);
        const reference = DELIVERABLE_REF.exec(rest);
        if (!reference || !namesRef(reference, kind, id)) return line;
        const marker = found[2] === "☑" || /\[[xX]\]/.test(found[2]);
        if (marker === done) return line;
        touched += 1;
        return `${found[1]}${cellMarkerFor(found[2], done)}${rest}`;
      });
      if (!touched) return;
      row[column] = written.join("\n");
      changed += touched;
    });
  }
  if (changed) block.tableEdited = true;
  return changed;
}

// One cell marker set to `done`, in the spelling the line already uses --
// `markCellTodo`'s rule in `editor.js`, and `_tick_cell_marker`'s in `main.py`.
function cellMarkerFor(marker, done) {
  if (marker === "☐" || marker === "☑") return done ? "☑" : "☐";
  return marker.replace(/\[[ xX]\]/, done ? "[x]" : "[ ]");
}

// Said out loud, for two reasons that share one toast. A sprint file changing
// while you were not typing in it is the one edit here nobody asked for
// directly; a phase whose last deliverable just went green is the one moment
// the tool knows something you would want to act on. Silent when neither
// happened, which is most ticks: most deliverables are in no sprint file, and
// most ticks are not the last one.
//
// **`ready` is an offer, never a write.** The tool has noticed; the status still
// moves only when you press the button, which is the line rule 4 draws and the
// reason nothing here sets `phase.status` itself.
function announceTick(label, done, marks, undo, ready) {
  const names = marks.changed.map((one) => one.name);
  if (marks.mine) names.push(state.sprint.name || "the open file");

  const parts = [];
  if (names.length) {
    parts.push(`${label} ${done ? "ticked" : "unticked"} — `
      + `${names.join(" and ")} updated.`);
  }
  if (ready) {
    parts.push(`'${ready.name}' now has all ${ready.total} deliverable`
      + `${ready.total === 1 ? "" : "s"} ticked.`);
  }
  if (parts.length === 0) return;

  showToast(parts.join(" "), undo, ready ? {
    action: {
      label: "Mark done",
      title: `Set '${ready.name}' to done. Nothing else changes.`,
      run: () => closePhase(ready.id, ready.name),
    },
  } : undefined);
}

// The phase the ticked deliverable belongs to, if that tick was the last one it
// was waiting for. Read from `state.plan`, which `saveDeliverable` has just
// reloaded, so it is the server's answer rather than a guess made locally.
//
// **Null on any tick outside the open project** -- a Sprint-tab tick reaches
// deliverables this plan does not hold, and there is no phase name here to offer.
// Nothing is lost by that: the bell is the durable half of this and it counts
// every project. The toast is a shortcut, never the record.
//
// A phase naming no deliverables is never ready, and one already `done` has
// nothing to offer -- the same two skips `phases_ready_to_close` makes, because
// this is the same question asked one project at a time.
function phaseJustFinished(deliverableId) {
  if (!state.plan) return null;
  for (const phase of state.plan.phases) {
    const named = phase.deliverables || [];
    if (!named.some((row) => row.id === deliverableId)) continue;
    if (phase.status === "done") return null;
    if (!named.length || !named.every((row) => row.done)) return null;
    return { id: phase.id, name: phase.name, total: named.length };
  }
  return null;
}

// Whichever list is in hand. `allDeliverables` is the Sprint tab's read of the
// whole roadmap and the open plan is the Project tab's, and a tick happens on
// both -- neither tab has a reason to load the other's list to name one row.
function deliverableName(id) {
  const known = state.allDeliverables.find((row) => row.id === id);
  if (known) return known.name;
  for (const phase of state.plan ? state.plan.phases : []) {
    const one = (phase.deliverables || []).find((row) => row.id === id);
    if (one) return one.name;
  }
  return `Deliverable ${id}`;
}

// The same lookup for a checkpoint.
function milestoneName(id) {
  const known = state.allMilestones.find((row) => row.id === id);
  if (known) return known.name;
  const one = (state.plan ? state.plan.milestones || [] : []).find((row) => row.id === id);
  return one ? one.name : `Checkpoint ${id}`;
}

// The arrow. `openProject` clears the open phases, so the one being jumped to is
// expanded after it rather than before -- otherwise the tab arrives with the
// deliverable's phase shut and nothing on screen saying where it went.
async function jumpToDeliverable(id) {
  const link = sprintLink("D", id);
  if (!link || link.missing || link.project_id === null) return;
  await openProject(link.project_id);
  if (link.phase_id !== null) {
    state.expandedPhases.add(link.phase_id);
    renderPhases();
  }
  revealDeliverableRow(id);
}

// The slice lists' own two arrows. They do not go through `sprintLink`: the lane
// already carries the project and the phase, and that lookup answers "which
// deliverable is `D-42`" for a *sprint file*, which returns null on the Portfolio
// tab where the drawer draws the same list.
async function jumpToSliceDeliverable(projectId, phaseId, deliverableId) {
  if (projectId === null || projectId === undefined) return;
  await openProject(projectId);
  if (phaseId !== null && phaseId !== undefined) {
    state.expandedPhases.add(phaseId);
    renderPhases();
  }
  revealDeliverableRow(deliverableId);
}

// No phase to open on the way: a checkpoint is a row of the plan table itself,
// so it is on screen as soon as the project is.
async function jumpToMilestone(projectId, milestoneId) {
  if (projectId === null || projectId === undefined) return;
  await openProject(projectId);
  revealMilestoneRow(milestoneId);
}

// --- landing on the thing you asked for --------------------------------------

// **Arriving on a tab is not the same as arriving at the row.** Both jumps used
// to stop at the tab: the phase opened, and the deliverable was wherever it
// happened to be -- often below the fold, which reads as "it did nothing".
//
// Centred rather than `nearest`, because the row is the whole point of the press
// and one resting a pixel inside the bottom edge is still something to go looking
// for. The flash is what says *which* row, once the scrolling has stopped.

// A second jump to the same row has to flash again, and an animation does not
// restart on an element already carrying the class -- so it is taken off, the
// layout is read to force the style to settle, and it goes back on.
const ARRIVAL_FLASH_MS = 1600;

function flashArrival(node) {
  node.classList.remove("just-arrived");
  void node.offsetWidth;
  node.classList.add("just-arrived");
  setTimeout(() => node.classList.remove("just-arrived"), ARRIVAL_FLASH_MS);
}

function revealDeliverableRow(id) {
  const row = document.querySelector(`tr[data-deliverable="${id}"]`);
  if (!row) return;
  row.scrollIntoView({ block: "center", behavior: "smooth" });
  flashArrival(row);
}

// The same for a checkpoint. `milestoneRow` carries `data-milestone` for this
// one reader, the way a deliverable row carries `data-deliverable`.
function revealMilestoneRow(id) {
  const row = document.querySelector(`tr[data-milestone="${id}"]`);
  if (!row) return;
  row.scrollIntoView({ block: "center", behavior: "smooth" });
  flashArrival(row);
}

// --- Ctrl+K search -------------------------------------------------------------

// One box over every tab: roadmap names, then lines in sprint files. Built and
// removed like the toast, so there is no `hidden` to trip over. Remembers nothing.
const SEARCH_LABEL = {
  project: "Projects", idea: "Ideas", phase: "Phases",
  checkpoint: "Checkpoints", deliverable: "Deliverables", sprint: "Sprint files",
};
const SEARCH_ORDER = Object.keys(SEARCH_LABEL);
const finder = { node: null, hits: [], active: 0, asked: 0, timer: null, opener: null };

function closeSearch(restoreFocus = true) {
  clearTimeout(finder.timer);
  if (finder.node) finder.node.remove();
  const opener = finder.opener;
  finder.node = null;
  finder.hits = [];
  finder.opener = null;
  if (restoreFocus && opener && opener.isConnected) opener.focus();
}

function openSearch() {
  if (finder.node) {
    finder.node.querySelector(".search-input").select();
    return;
  }
  finder.opener = document.activeElement;
  finder.hits = [];
  finder.active = 0;

  const backdrop = element("div", "search-backdrop");
  const box = element("div", "search-box");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", "Go to");
  const field = element("div", "search-field");
  const input = element("input", "search-input");
  input.type = "text";
  input.autocomplete = "off";
  input.placeholder = "Go to a project, phase, checkpoint, deliverable or sprint file";
  input.setAttribute("aria-label", "Search");
  field.append(input, element("kbd", "", "Esc"));
  const list = element("div", "search-results");
  list.setAttribute("role", "listbox");
  const foot = element("div", "search-foot",
    "↑ ↓ to move · Enter to open · D-5 jumps to a deliverable");
  box.append(field, list, foot);
  backdrop.appendChild(box);

  backdrop.onmousedown = (event) => {
    if (event.target === backdrop) closeSearch();
  };
  input.oninput = () => {
    clearTimeout(finder.timer);
    finder.timer = setTimeout(() => runSearch(input.value), 150);
  };
  input.onkeydown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeSearch();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!finder.hits.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      finder.active = (finder.active + step + finder.hits.length) % finder.hits.length;
      drawSearchResults(input.value);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const hit = finder.hits[finder.active];
      if (hit) goToSearchHit(hit);
    }
  };

  document.body.appendChild(backdrop);
  finder.node = backdrop;
  drawSearchResults("");
  input.focus();
}

async function runSearch(text) {
  const asked = ++finder.asked;
  let hits = [];
  if (text.trim().length >= 2) {
    try {
      hits = await api(`/api/search?q=${encodeURIComponent(text)}`);
    } catch (_) {
      hits = [];
    }
  }
  // A later keystroke, or a closed box, wins over this answer.
  if (asked !== finder.asked || !finder.node) return;
  finder.hits = hits.slice().sort(
    (a, b) => SEARCH_ORDER.indexOf(a.kind) - SEARCH_ORDER.indexOf(b.kind));
  finder.active = 0;
  drawSearchResults(text);
}

// `text` with the first match of `query` marked. Text nodes only, never HTML.
function markedText(className, text, query) {
  const span = element("span", className);
  const at = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (at < 0) {
    span.textContent = text;
    return span;
  }
  span.append(text.slice(0, at), element("mark", "", text.slice(at, at + query.length)),
    text.slice(at + query.length));
  return span;
}

function drawSearchResults(text) {
  const list = finder.node && finder.node.querySelector(".search-results");
  if (!list) return;
  list.innerHTML = "";
  const query = text.trim().replace(/\s+/g, " ");
  if (query.length < 2) {
    list.appendChild(element("p", "search-empty", "Type two letters or more."));
    return;
  }
  if (!finder.hits.length) {
    list.appendChild(element("p", "search-empty", `Nothing matches "${query}".`));
    return;
  }
  let kind = null;
  finder.hits.forEach((hit, index) => {
    if (hit.kind !== kind) {
      kind = hit.kind;
      list.appendChild(element("div", "search-caption", SEARCH_LABEL[kind] || kind));
    }
    const row = element("button", "search-hit");
    row.type = "button";
    row.setAttribute("role", "option");
    row.setAttribute("aria-selected", String(index === finder.active));
    row.append(markedText("search-title", hit.title || "", query),
      markedText("search-meta", hit.meta || "", query));
    row.onmousemove = () => {
      if (finder.active === index) return;
      finder.active = index;
      list.querySelectorAll(".search-hit").forEach(
        (one, at) => one.setAttribute("aria-selected", String(at === index)));
    };
    row.onclick = () => goToSearchHit(hit);
    list.appendChild(row);
  });
  const current = list.querySelector('[aria-selected="true"]');
  if (current) current.scrollIntoView({ block: "nearest" });
}

// Each kind lands where its own existing jump lands, row flashed.
async function goToSearchHit(hit) {
  closeSearch(false);
  if (hit.kind === "sprint") {
    await openSprintFromTask(hit.number);
    revealTaskRow(hit);
  } else if (hit.kind === "deliverable") {
    await jumpToSliceDeliverable(hit.project_id, hit.phase_id, hit.id);
  } else if (hit.kind === "checkpoint") {
    await jumpToMilestone(hit.project_id, hit.id);
  } else if (hit.kind === "phase") {
    await openProject(hit.project_id);
    const row = document.querySelector(`tr[data-phase="${hit.id}"]`);
    if (row) {
      row.scrollIntoView({ block: "center", behavior: "smooth" });
      flashArrival(row);
    }
  } else {
    await openProject(hit.id);
  }
}

// The other direction. The chip is `deliverableChip`'s and carries the id as the
// text it draws, so that is what is matched -- nothing else in the document
// writes `D-42` into an element of its own.
//
// Retried once: `loadSprintLinks` lands after the render that opened the file and
// re-renders when it does, which would replace the chip found on the first look.
function revealSprintReference(id, retry = true) {
  const wanted = `D-${id}`;
  const chip = Array.from(document.querySelectorAll(".cell-ref-id"))
    .find((one) => one.textContent === wanted);
  if (!chip) {
    if (retry) setTimeout(() => revealSprintReference(id, false), 300);
    return;
  }
  const host = chip.closest(".cell-ref") || chip;
  host.scrollIntoView({ block: "center", behavior: "smooth" });
  flashArrival(host);
}

// The other direction, for the Project tab's badge. Read with the plan and never
// cached against `roadmapRevision`: a sprint save does not touch the roadmap, so
// the roadmap's edition cannot tell you a reference was typed into a file.
async function readDeliverableSprints() {
  try {
    const found = await api("/api/sprints/links");
    return new Map(found.map((one) => [one.deliverable_id, one.sprints]));
  } catch {
    return new Map();
  }
}

// --- the fortnight drawer ---------------------------------------------------

// Reads and nothing else, including file creation. Clicking a week on the
// portfolio ruler opens the fortnight that starts on that Monday; the drawer
// draws the same slice component the sprint tab will, and offers no edit.

// `day` is any date, not necessarily a Monday: the ruler's day chips open the
// fortnight *containing* a day. The server snaps the window back to its Monday
// and reports both dates, so `start` is read off the answer rather than assumed
// -- it is what marks the two open weeks on the ruler, and marking a Wednesday
// would mark nothing. `planFrom` is the day you actually picked, and it is what
// the sprint file gets written from; see `plannedFrom`.
async function openFortnight(day) {
  const slice = await api(`/api/fortnight?start=${encodeURIComponent(day)}`);
  state.fortnight.start = slice.window.start;
  state.fortnight.planFrom = day;
  state.fortnight.slice = slice;
  // The portfolio render draws the drawer and marks the two open weeks on the
  // ruler. Nothing refetches: looking at a fortnight changes no plan.
  renderPortfolio();
}

// Esc is bound on the document, so this can fire from any tab. Only the
// portfolio has a ruler to unmark, and only it is guaranteed to have a chart
// in hand to redraw.
function closeFortnight() {
  if (!state.fortnight.start) return;
  state.fortnight = { start: null, planFrom: null, slice: null };
  if (state.view === "portfolio" && state.portfolio) renderPortfolio();
  else renderFortnightDrawer();
}

function renderFortnightDrawer() {
  const drawer = $("fortnight-drawer");
  const { start, slice } = state.fortnight;
  drawer.hidden = !start || !slice;
  if (drawer.hidden) return;

  drawer.innerHTML = "";
  const head = element("div", "drawer-head");
  head.appendChild(element("h3", null, "This fortnight"));
  const close = element("button", "drawer-close", "✕");
  close.title = "Close (Esc)";
  close.onclick = closeFortnight;
  head.appendChild(close);
  drawer.appendChild(head);

  const body = element("div", "drawer-body");
  drawer.appendChild(body);
  renderSprintSlice(body, slice, { compact: true });

  drawer.appendChild(fortnightFooter(slice.window));
}

// The date a sprint file gets written from: the day picked off the ruler, or
// the fortnight's own Monday when the week itself was clicked.
//
// This is the whole point of the day chips. `fortnight_window` snaps to a
// Monday and must -- the strip is drawn on Monday-based week columns -- while
// `sprint_window` deliberately does not, because the cadence is the team's own
// and planning happens on a Wednesday here. The two functions exist separately
// for exactly this reason, and until now the drawer could only ever post the
// snapped Monday, so a Wednesday sprint could not be started from this tab at
// all.
const plannedFrom = (window) => state.fortnight.planFrom || window.start;

// "Thu 3 Dec".
const weekdayDate = (iso) => `${WEEKDAY_SHORT[parseDate(iso).getDay()]} ${shortDate(iso)}`;
const WEEKDAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

// The drawer's one write, and it writes a file rather than a plan: the sprint
// template, copied and numbered. The drawer still only reads the roadmap -- what
// it creates is a markdown file, and editing that file is the Sprint tab's job,
// which is where this hands you.
//
// A second press for the same fortnight is the thing to guard against, because
// the number comes off the directory: it would make sprint N+1 with the same
// heading. So once a file exists for this window the button opens it instead.
function fortnightFooter(window) {
  const footer = element("div", "drawer-foot");
  const from = plannedFrom(window);
  const made = state.plannedSprints.get(from);
  const note = element("span", "muted", made
    ? `Started ${made.path}.`
    : "Copies templates/sprint.md to the next sprints/NN.md and opens it on the "
      + "Sprint tab.");
  const button = element("button", null,
    made ? `Open ${made.name} →` : "Plan this fortnight →");
  const result = element("span", "muted");

  // Only when it is not the Monday the strip is framed on, because that is the
  // one case where the file's dates and the picture above it differ. Saying so
  // here is cheaper than explaining a heading that reads two days later than
  // the strip you planned it from.
  if (from !== window.start) {
    footer.appendChild(element("span", "drawer-from",
      `planning from ${weekdayDate(from)}`));
  }

  button.onclick = async () => {
    button.disabled = true;
    try {
      const created = made || await api("/api/sprints", {
        method: "POST",
        body: JSON.stringify({ start: from }),
      });
      state.plannedSprints.set(from, created);
      // Creating the file and then leaving you to find it in a picker is the
      // step that makes a button not worth pressing.
      closeFortnight();
      await revealSprintFile(created.number);
    } catch (error) {
      result.className = "error";
      result.textContent = error.message;
      button.disabled = false;
    }
  };

  footer.append(note, button, result);
  return footer;
}

// The portfolio's own ruler: the shared one plus a click target per week. Kept
// separate rather than flagged on, so the project timeline's ruler is untouched
// and nothing there has to know the drawer exists.
// A quarter band above the months, so a window can be placed at a glance without
// reading week numbers or counting month blocks. Only this ruler grows one:
// `weekGrid` takes the ruler as an argument, so the project timeline is untouched
// by every line of it, and `relativeRuler` has no calendar to put quarters on.
//
// Prepended rather than built inside `weekRuler`, and after `weekRuler` has run,
// so the `.week` cells this function goes on to index are unaffected -- and the
// gutter spacer `weekGrid` inserts into every `.ruler-row` finds this row like
// any other.
function quarterRow(view) {
  const row = element("div", "ruler-row ruler-quarters");
  let block = null;
  let key = null;
  let weeks = 0;

  for (let index = 0; index < view.weeks; index += 1) {
    const monday = addDays(view.origin, index * 7);
    // A week belongs to the quarter of its Monday, the same rule the month row
    // follows, so the two can never disagree about where a boundary falls.
    const stamp = `${monday.getFullYear()}-${Math.floor(monday.getMonth() / 3)}`;
    if (stamp !== key) {
      key = stamp;
      weeks = 0;
      block = element("div", "quarter",
        `Q${Math.floor(monday.getMonth() / 3) + 1} ${monday.getFullYear()}`);
      row.appendChild(block);
    }
    weeks += 1;
    block.style.width = `${weeks * view.pxPerWeek}px`;
  }
  return row;
}

function portfolioRuler(view) {
  const ruler = weekRuler(view);
  ruler.insertBefore(quarterRow(view), ruler.firstChild);
  const open = state.fortnight.start;
  const second = open ? shiftDate(open, 7) : null;

  ruler.querySelectorAll(".week").forEach((cell, index) => {
    const monday = formatDate(addDays(view.origin, index * 7));
    cell.classList.add("week-target");
    cell.classList.toggle("week-open", monday === open || monday === second);
    cell.tabIndex = 0;
    cell.title += " — click to read the fortnight starting here";
    cell.onclick = () => openFortnight(monday);
    cell.onkeydown = (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      openFortnight(monday);
    };
    // The strip is far wider than a column, so the last few open leftwards
    // rather than hanging off the end of the chart and growing a scrollbar.
    cell.appendChild(weekDays(monday, index >= view.weeks - 3));
  });
  return ruler;
}

// Sunday-first, because `Date.getDay()` is.
const DAY_INITIALS = ["S", "M", "T", "W", "T", "F", "S"];

// The seven days inside a week cell, revealed on hover. The cell prints its
// Monday's date and nothing else, so until now a fortnight could only be opened
// from a Monday -- while the planning day is the team's own and lands on a
// Wednesday here, and a fortnight is occasionally started over a weekend.
//
// Picking a day opens the fortnight *containing* it and, more to the point,
// becomes the date the sprint file is written from (`plannedFrom`). The strip
// itself stays Monday-framed: it is drawn on week columns, which is why
// `fortnight_window` snaps and `sprint_window` does not.
//
// Built for every cell on every render rather than on demand -- 7 nodes across
// at most 26 weeks, against a chart that is already drawing a bar per phase --
// so revealing is pure CSS and there is no hover state in JS to get wrong.
// Mouse only, deliberately: making 182 chips focusable would put that many
// stops in the tab order to reach the chart. `Enter` on the cell still opens
// the Monday, which is the keyboard path this had before.
function weekDays(monday, openLeft = false) {
  const strip = element("div", `week-days${openLeft ? " days-end" : ""}`);
  const origin = parseDate(monday);

  for (let index = 0; index < 7; index += 1) {
    const day = addDays(origin, index);
    const iso = formatDate(day);
    const weekend = day.getDay() === 0 || day.getDay() === 6;
    const chip = element("div", `week-day${weekend ? " is-weekend" : ""}`);
    chip.appendChild(element("span", "week-day-initial", DAY_INITIALS[day.getDay()]));
    chip.appendChild(element("span", "week-day-num", String(day.getDate())));
    chip.title = `Plan the fortnight from ${weekdayDate(iso)}`;
    // The cell underneath opens the Monday, and a chip is inside it.
    chip.onclick = (event) => {
      event.stopPropagation();
      openFortnight(iso);
    };
    strip.appendChild(chip);
  }
  return strip;
}

// --- map view ---------------------------------------------------------------

// A hand-rolled radial layout rather than a force simulation: the same projects
// land in the same places every time the page opens, so the shape of the team's
// work is something you can learn to read rather than re-decipher.
const SVG_NS = "http://www.w3.org/2000/svg";
// The rings are ellipses (see below), and the gap between two of them is at its
// thinnest on the short vertical axis -- which is where the rings run out of
// room for the labels between them. The floor buys that gap back.
//
// The height is not fixed, because the width is not either: the map view is the
// one part of the page that is not capped at 1100px, so on a wide monitor a
// fixed height would stretch the rings flat and push every node out to the far
// left and right. It grows just enough to hold the ellipse under
// MAX_RING_ASPECT, then stops so the map still fits on a screen. At the width
// the old 1100px cap allowed, the floor wins and nothing moves.
const MIN_MAP_HEIGHT = 680;
const MAX_MAP_HEIGHT = 860;
const MAX_RING_ASPECT = 1.8;
// Rings are ellipses, not circles: a page-wide canvas is far wider than it is
// tall, and a circle sized to the height would leave the sides empty and crowd
// everything into the middle.
// The margins differ because a label is far wider than it is tall, and on the
// flanks -- the ends of the long axis -- it runs outwards rather than across.
// The x margin has to clear most of a label rather than half of one: on the
// flanks a label runs outwards from its node instead of straddling it. Sized
// against a typical name rather than the widest possible one -- 20 characters
// at 12px on a 38px node would want 186px, and buying that back off the rings
// crowds every label on the map to keep one hypothetical one off the edge.
const MAP_MARGIN_X = 170;
const MAP_MARGIN_Y = 92;
const HUB_RADIUS = 54;
const MIN_NODE_R = 16;
const MAX_NODE_R = 38;
// Ring positions as fractions of the usable radius. Ideas sit furthest out:
// distance from the centre reads as distance from being committed to.
// Pulled in towards the hub to open up the track-to-subtrack gap, which is the
// tightest one on the map: both rings carry a label and neither has a node big
// enough to need the room elsewhere.
// A track nests on the slash to any depth, so the rings between the hub and the
// projects are a table rather than two constants. Every row starts at 0.36 and
// the deeper ones fill the band out to 0.625 -- past that a 38px node on the
// 0.74 ring reaches back into the label space.
//
// Depth 2 is exactly the 0.36/0.48 this used to hard-code, so a map with no
// third level anywhere draws pixel-for-pixel as it did before. 0.48 is not the
// midpoint of track and project and is deliberately nearer its parent: a group
// with a single project sits at that project's own angle, and the clearance is
// set by the node reaching back rather than by the text.
//
// The band runs out at four. Derived on the short vertical axis, which is the
// binding one: at 1530px `rings.y` is 330, the node clearance eats 0.115, and a
// level needs its dot plus LABEL_GAP plus LABEL_LINE -- about 25px. Four levels
// leaves 29px between rings; five leaves 22px and adjacent labels touch, with
// nothing at runtime able to detect it. So the model nests without limit and
// the *renderer* stops here -- see foldPath, which makes the flattening say so
// instead of silently dropping a level the way the first-slash split did.
const RING_FRACTIONS = {
  1: [0.36],
  2: [0.36, 0.48],
  3: [0.36, 0.49, 0.625],
  4: [0.36, 0.448, 0.537, 0.625],
};
const MAX_DRAWN_DEPTH = 4;
const PROJECT_RING = 0.74;
const IDEA_RING = 1.0;
// Dot radius per level, shrinking with depth so the hierarchy reads off weight
// as well as tone. The first two are the 6 and 4 the two rings used to carry.
const LEVEL_DOTS = [6, 4, 3.5, 3];
// How many characters a level's label keeps. Deeper rings sit in tighter arcs.
const LEVEL_LIMITS = [22, 18, 16, 14];
// The tier-1 pip. Deliberately not derived from the node radius -- see
// projectNode. Big enough to hold a 10px numeral, small enough not to read as
// a second node.
const TIER_PIP_R = 8;
// The kind tag: fixed size like the pip and for the same reason. Its height is
// a constant; **its width is measured from its own letters rather than looked
// up per word.** It was a table of widths per kind, which reads fine and is
// unverifiable: `mgr` shipped at `fix`'s 20px, and `m` is the widest lowercase
// letter there is, so the three glyphs overran the rounded ends. Nothing but
// drawing it could have caught that, so the width comes from the glyphs now and
// a seventh word cannot arrive too narrow.
//
// Advances for 9.5px/700 system-ui, near enough: the pill is a rounded box with
// 4px of air either side, so half a pixel out costs nothing. A glyph not in the
// table takes the average, which errs wide. `KIND_TAG_PAD` is duplicated in
// `map_sweep.js` -- it measures the text and has to add the same air back.
// The challenge count's box: wide enough for the flag and two digits.
const CHALLENGE_BADGE_W = 24;
const CHALLENGE_BADGE_H = 15;
const KIND_TAG_H = 14;
const KIND_TAG_PAD = 4;
const GLYPH_W = {
  a: 5.6, e: 5.6, f: 3.6, g: 5.9, h: 6.1, i: 2.9, m: 8.6, n: 6.1, r: 4.1,
  s: 5.0, t: 3.9, w: 8.4, x: 5.4,
};
const kindTagWidth = (tag) => Math.ceil(
  [...tag].reduce((total, glyph) => total + (GLYPH_W[glyph] || 5.6), 0)
  + KIND_TAG_PAD * 2);
// Line height of a label block, and the clear space between a circle's rim and
// the nearest edge of its label.
const LABEL_LINE = 13;
const LABEL_GAP = 8;
// Which way a label leans off its node -- see labelPlace.
const ALONG_RING = true;
const ACROSS_RING = false;
// A track nests on the slash: "Source Expansion / New Metrics / Network".
// Convention, not schema -- project.track stays one free-text column and a name
// without a slash is simply a track with nothing under it.
const SUBTRACK_SEPARATOR = "/";
// Hues for the track and subtrack rings. Bounded at eight because
// distinguishable colours are bounded and free-text tracks are not; a ninth
// track takes the grey rather than a hue nobody could tell from another.
//
// Picked by maximising the worst pair under protanopia, deuteranopia and
// tritanopia, with a floor of 3:1 on white because the ring labels are drawn in
// the hue as well as the dots. That floor is what ruled out the light entries
// of the palettes these come from -- Okabe-Ito and Tol muted, both designed for
// exactly this. One green only: two were the weakest pair on the map and green
// now means delivered on a project node.
//
// The order is load-bearing. Wedges are laid out in sorted track order, so
// slots N and N+1 land side by side; sequenced for the weakest *neighbouring*
// pair, which it lifts from 17 to 36.
const TRACK_HUES = [
  "#CC79A7", "#D55E00", "#882255", "#EE6677",
  "#0072B2", "#009E73", "#332288", "#40607A",
];
// How far each level's dot sits from its track's hue, mixed towards white, so
// depth reads as a tone of one colour rather than as a colour of its own. Level
// 2 is the 0.45 the subtrack ring has always used.
//
// Fixed rather than spread over whatever depth a track happens to reach: an
// allocated ramp would shift every tone above a node the moment somebody added
// a child, which is the "adding data moves a colour" complaint `trackPalette`
// is keyed off the whole dataset specifically to avoid. Running out at four
// levels is a feature -- it makes the tone ceiling and the ring ceiling the
// same number instead of two independent limits to explain.
//
// Only the *dot* takes a tone. Labels keep the full hue at every depth, which
// is what keeps TRACK_HUES' 3:1-on-white floor -- picked because ring labels
// are drawn in the hue -- untouched by nesting: measured, the ramp runs 3.06 ->
// 1.78 -> 1.47 -> 1.33 on the palette's weakest entry, so a lightened *label*
// would have walked straight through that floor by level two.
const LEVEL_TONES = [0, 0.45, 0.62, 0.72];

function svgElement(tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) {
    node.setAttribute(key, String(value));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

const truncate = (text, limit) =>
  text.length > limit ? `${text.slice(0, limit - 1)}…` : text;

// Track colour has to be inline: a track is free text, so the hue is a value
// rather than one of a fixed set of classes. It goes on `style` and not on a
// `fill`/`stroke` attribute because the CSS rule would outrank the attribute --
// the same specificity trap `[hidden]` has now cost five features. Every
// variable falls back to the grey already in style.css, so a group with no hue
// draws exactly as it did before.
const paint = (node, variables) => {
  for (const [name, value] of Object.entries(variables)) {
    if (value) node.style.setProperty(name, value);
  }
  return node;
};

const polar = (cx, cy, rings, fraction, angle) => ({
  x: cx + rings.x * fraction * Math.cos(angle),
  y: cy + rings.y * fraction * Math.sin(angle),
});

// Area carries the comparison, not radius -- twice the points should look twice
// as big, which is what the square root gives.
function nodeRadius(points, largest) {
  if (!largest) return MIN_NODE_R;
  return MIN_NODE_R + (MAX_NODE_R - MIN_NODE_R)
    * Math.sqrt(Math.max(points, 0) / largest);
}

// How tall the canvas has to be for a ring of this width to stay under
// MAX_RING_ASPECT. Inverts the `height / 2 - MAP_MARGIN_Y` that gives the
// vertical radius, so the two stay in step.
function mapHeight(ringX) {
  const wanted = 2 * (ringX / MAX_RING_ASPECT + MAP_MARGIN_Y);
  return Math.round(
    Math.min(Math.max(wanted, MIN_MAP_HEIGHT), MAX_MAP_HEIGHT));
}

// Equal angles are not equal distances on an ellipse: a radian near 3 o'clock
// buys `rings.y` pixels of travel where one near 12 buys `rings.x`, so evenly
// spaced angles bunch up the flanks -- exactly where a label needs the most
// room. Slots are spaced along the ring's arc length instead. The curve is
// sampled once per render and the mapping inverted by lookup; there is a closed
// form, but it is an elliptic integral and this is a chart. The project ring is
// the one measured, because it is the crowded one -- the inner rings only
// follow the angles it hands out.
function arcRuler(rings, fraction, samples = 720) {
  const rx = rings.x * fraction;
  const ry = rings.y * fraction;
  const step = (Math.PI * 2) / samples;
  const start = -Math.PI / 2;  // 12 o'clock, going clockwise
  const at = (index) => ({
    x: rx * Math.cos(start + index * step),
    y: ry * Math.sin(start + index * step),
  });

  const lengths = [0];
  let previous = at(0);
  for (let index = 1; index <= samples; index += 1) {
    const point = at(index);
    lengths.push(lengths[index - 1]
      + Math.hypot(point.x - previous.x, point.y - previous.y));
    previous = point;
  }

  const total = lengths[samples];
  return {
    total,
    // Distance travelled around the ring from 12 o'clock -> the angle you are
    // standing at, straddling the two samples it falls between.
    angleAt(distance) {
      const along = ((distance % total) + total) % total;
      let low = 0;
      let high = samples;
      while (high - low > 1) {
        const mid = Math.floor((low + high) / 2);
        if (lengths[mid] <= along) low = mid;
        else high = mid;
      }
      const gap = lengths[high] - lengths[low] || 1;
      return start + (low + (along - lengths[low]) / gap) * step;
    },
  };
}

// Which side of its circle a node's label hangs on. The text itself always
// stays horizontal; only the side changes, and it is picked off the ellipse
// rather than off the screen -- "below the circle" is only away from the hub on
// the bottom half of the map, which is why hanging every label downwards put
// half of them on the ring inside.
//
// A project leans ACROSS_RING, straight out, into the empty space past the
// outermost ring. A track or subtrack leans ALONG_RING instead, following the
// arc it sits on: the gap between two rings is 40-55px where a label is up to
// 140px wide, so anything reaching outwards or inwards from an inner ring lands
// on the ring behind it. Along the ring there is nothing but empty arc, because
// an inner ring holds one node per group rather than one per project.
//
// Whichever way it leans, the bigger component of that direction picks the axis
// and its sign picks the side, so a label never straddles the thing it is
// trying to avoid.
function labelPlace(point, rings, angle, clearance, along) {
  const radial = {
    x: rings.x * Math.cos(angle), y: rings.y * Math.sin(angle),
  };
  const tangent = {
    x: -rings.x * Math.sin(angle), y: rings.y * Math.cos(angle),
  };
  const lean = along ? tangent : radial;

  if (Math.abs(lean.x) >= Math.abs(lean.y)) {
    const side = lean.x >= 0 ? 1 : -1;
    return {
      x: point.x + side * clearance, y: point.y,
      anchor: side > 0 ? "start" : "end", stack: 0,
    };
  }

  const side = lean.y >= 0 ? 1 : -1;
  return {
    x: point.x, y: point.y + side * clearance, anchor: "middle", stack: side,
  };
}

// A block of horizontal lines placed clear of a node's circle. `stack` says
// where the block sits relative to the attachment point: below it, above it, or
// straddling it. A tspan's `dy` only ever stacks downwards, so a block that
// hangs above its node has to start a whole block-height higher, and one
// alongside half of that.
function labelText(lines, place, className) {
  const attributes = { x: place.x, y: place.y, "text-anchor": place.anchor };
  if (className) attributes.class = className;
  const text = svgElement("text", attributes);

  const height = LABEL_LINE * (lines.length - 1);
  let first = 4 - height / 2;
  if (place.stack > 0) first = 9;
  if (place.stack < 0) first = -height - 3;

  lines.forEach((line, index) => {
    const span = { x: place.x, dy: index === 0 ? first : LABEL_LINE };
    if (line.className) span.class = line.className;
    text.appendChild(svgElement("tspan", span, line.text));
  });
  return text;
}

// "Source Expansion / New Metrics / Network" -> the three names it nests
// through. Every slash splits, to any depth.
//
// This replaced a `splitTrack` that cut on the *first* slash and returned
// exactly {track, sub}, which meant a third level became part of the second
// one's name: the value above drew a subtrack literally labelled "New Metrics /
// Network", sitting as a *sibling* of the "New Metrics" it belongs inside. The
// field is free text and nothing validates it, so the hierarchy was already
// being typed and already being drawn wrongly.
//
// Empty segments are dropped, which is what keeps "/ Metrics" a track rather
// than half a hierarchy, and absorbs the spacing already in the dataset
// ("AI Agent /  Alerting", "Agent Memory ").
const trackPath = (raw) => String(raw || "")
  .split(SUBTRACK_SEPARATOR)
  .map((part) => part.trim())
  .filter(Boolean);

// The path as the map is willing to *draw* it. The model nests without limit;
// the rings run out at four (see RING_FRACTIONS), so a deeper path is cut there
// and the project hangs off the deepest level that fits.
//
// It **truncates rather than joining the tail into a name**, and that is the
// whole correctness of this function. Joining looks like the obvious fold and
// was tried first: "A/B/C/D/E" becomes a node called "D / E" which then sits
// beside the "D" it belongs inside -- a node claiming to be a peer of its own
// parent, which is exactly the bug the first-slash split caused and this item
// exists to remove. Verified against a synthetic six-deep track, where the join
// put three siblings on one ring that were really a chain.
//
// So a level past the ceiling is **omitted from the picture, never misstated**.
// What is dropped is not lost: the node is marked (a dashed rim) and its
// tooltip names every stored value folded into it.
const foldPath = (path) => path.slice(0, MAX_DRAWN_DEPTH);

// The branch a drawn thing belongs to, as one string, so hovering a level can
// find everything under it with a prefix test rather than walking the tree again
// at hover time. Unambiguous because a segment can never hold a separator --
// `trackPath` splits on every one of them -- so "A/B" is under "A" and a track
// called "Ax" is not.
//
// Empty for the untracked group, which draws no level node: its projects belong
// to no branch and are dimmed by every branch hover, which is what they are.
const trackKey = (path) => path.join(SUBTRACK_SEPARATOR);

// One hue per track name, keyed off **every** track in the dataset rather than
// the tracks currently drawn. The tier filter runs before mapGroups, so a track
// can leave the map entirely; keying off what is drawn would recolour the whole
// map when you toggle a tier off. Counting off the whole dataset is what the
// tier chips already do, for the same reason.
//
// Sorted, so the assignment is deterministic: adding a project never moves a
// colour, and adding a new track only moves the tracks after it alphabetically.
// A track past the eighth gets no hue and falls back to the map's grey.
// Keyed off the *root* of the path, so nesting spends nothing from the eight:
// depth is a tone of the root's hue, never a hue of its own. That is what keeps
// a dataset already holding eight top-level tracks from running out of colours
// the moment somebody nests one a level deeper.
function trackPalette(projects) {
  const names = [...new Set(
    projects.map((project) => trackPath(project.track)[0]))]
    .filter(Boolean)
    .sort();
  return new Map(names.map((name, index) => [name, TRACK_HUES[index]]));
}

// The same hue at an alpha, for a wash that has to let what is behind it
// through -- the fortnight strip's row tint sits over the weekend and lead-out
// shading, which mixing towards white would paint out.
function hexRgba(hex, alpha) {
  const channel = (at) => parseInt(hex.slice(at, at + 2), 16);
  return `rgba(${channel(1)}, ${channel(3)}, ${channel(5)}, ${alpha})`;
}

// Mix a hue towards white. The subtrack ring is its track's colour a few steps
// lighter, so the hierarchy still reads off weight the way the two greys it
// replaces did.
function mixWhite(hex, amount) {
  const channel = (at) => {
    const value = parseInt(hex.slice(at, at + 2), 16);
    return Math.round(value + (255 - value) * amount);
  };
  return `rgb(${channel(1)}, ${channel(3)}, ${channel(5)})`;
}

// Whether the status filter is letting a project through.
//
// A rung with no chip is **always drawn** -- see `MAP_STAGE_CHIPS` for which two
// those are and why. That is the half worth reading twice: the set holds what is
// shown, so testing membership alone would hide `planned` and `overdue` the
// instant the default set stopped mentioning them, which is a filter switching
// off work nobody can switch back on.
//
// Read off `derived_stage` rather than the stored column, so the picture ages by
// itself and every filter here reads one field. For `idea` the two can never
// disagree anyway -- it beats every derived rung by design -- but reading the
// same field as the rest is what keeps them one kind of thing. The `done` rung
// covers both of the things it means, work that shipped and work closed with
// phases still open: the node colours tell those apart, the filter deliberately
// does not, because neither bears on where the team is pointed next.
const stageShown = (project) =>
  !MAP_STAGE_CHIPS.includes(project.derived_stage)
  || shownStages().has(project.derived_stage);

// **The one filter the two map modes do not share.** Tier, track and department
// govern both drawings; status cannot, because the two modes ask different
// questions of the same rows. The graph asks where the team is pointed *now*,
// and `active` alone is the right answer to that -- see `MAP_STAGE_DEFAULT`. A
// roadmap on that default is empty from the next quarter onward by
// construction: `dated` is what fills the future columns and `planning` is the
// whole undated column, so a view opening without them answers nothing.
//
// Two sets rather than one that resets on the switch, so each mode remembers
// what you did to it. Same lifetime as every other way of looking here: kept
// across re-renders and tab switches, gone on a reload.
const shownStages = () =>
  state.mapMode === "roadmap" ? state.roadmapStages : state.mapStages;

// The track a legend swatch stands for: the **root** of the path, since roots
// are what the legend lists and what `trackPalette` keys a hue off. Depth is a
// tone of the root rather than a colour of its own, so there is nothing deeper
// for the key to offer.
//
// Untracked projects collapse onto `UNTRACKED_KEY`, which is safe as a sentinel
// for the reason `TEMPLATE_KEY` is: `trackPath` drops empty segments, so no real
// track can ever be the empty string. They are a group the map genuinely draws
// -- hanging straight off the hub -- so they get a swatch like anything else.
const UNTRACKED_KEY = "";
const trackRoot = (project) => trackPath(project.track)[0] || UNTRACKED_KEY;

// Whether the track filter is letting a project through. An empty set is the
// default and means every track; see `state.mapTracks`.
const trackShown = (project) =>
  state.mapTracks.size === 0 || state.mapTracks.has(trackRoot(project));

// **The map's four filters, in one place.** They were written inline in
// `renderMap` and copied into `map_sweep.js --tree`, which is a copy that goes
// stale the moment a filter changes -- the sweep would then print a hierarchy
// the map does not draw, which is the one thing that tool exists to be trusted
// about. Exported to the sweep so both read the same function.
//
// Four questions, deliberately independent: how much of the ranking, how far
// along, which part of the tree, and what sort of work. The status one covers
// five rungs in a single set, where it used to be `done` and `ideas` as two
// flags.
//
// Filtering happens **before `mapGroups`**, so a wedge is sized by what is
// actually drawn and a track with nothing left in it leaves the map entirely.
// Hiding the noise is what widens the room around everything else, and it is why
// all four of these are worth having.
function mapDrawn(projects) {
  return projects.filter((project) =>
    state.mapTiers.has(project.tier ?? 0)
    && !state.mapKindsHidden.has(project.kind || "")
    && stageShown(project)
    && trackShown(project));
}

// Where a project sits in tier order: 1, 2, 3, then untiered. Untiered last
// because it is an unanswered question, not the lowest priority.
const tierRank = (project) => {
  const found = TIER_ORDER.indexOf(project.tier ?? 0);
  return found === -1 ? TIER_ORDER.length : found;
};

// The track hierarchy as a tree of any depth. Each node carries the projects
// sitting on its exact value (`direct`), the nodes below it (`kids`), and the
// total underneath it, which is what sizes its wedge.
//
// Levels sorted by name, projects by tier then id, so nothing reshuffles
// between renders. Untracked projects come last and hang straight off the hub;
// inside any level, projects on that exact value come before the levels below
// it and hang straight off it -- the same rule the two-level version had, now
// applied at every depth.
//
// Tier orders each `direct` list rather than the whole wedge: a node owns a
// contiguous run of slots and sits at the middle of it, so sorting across the
// wedge would interleave subtrees and leave their nodes pointing at nothing.
function mapGroups(projects) {
  const node = (name, path) => ({
    name, path, direct: [], children: new Map(), kids: [], total: 0,
    // Set when a path was deeper than the rings can draw. `folded` holds the
    // stored values that landed here, so the tooltip can say what was folded
    // rather than leaving the label to imply a level that is not there.
    flattened: false, folded: new Set(),
  });
  const root = node(null, []);
  // The untracked projects get a node of their own rather than sitting on
  // `root`. Root is the container every track hangs off, so handing it to the
  // renderer as a wedge draws the whole map a second time: `collectSlots` and
  // `place` both recurse into `.kids`, and root's kids are every track there
  // is. That second copy came out grey (a nameless group takes no hue), one
  // ring further out (kids placed at `depth + 1`) and about half a turn round
  // the map (root's `total` counts every project, so its wedge claimed half the
  // ring). One untracked project switched it on for everybody.
  const untracked = node(null, []);

  for (const project of projects) {
    const full = trackPath(project.track);
    const shown = foldPath(full);
    let at = shown.length ? root : untracked;
    shown.forEach((name, index) => {
      if (!at.children.has(name)) {
        at.children.set(name, node(name, shown.slice(0, index + 1)));
      }
      at = at.children.get(name);
    });
    if (shown.length < full.length) {
      at.flattened = true;
      at.folded.add(full.join(` ${SUBTRACK_SEPARATOR} `));
    }
    at.direct.push(project);
  }

  const settle = (at) => {
    at.direct.sort((a, b) => tierRank(a) - tierRank(b) || a.id - b.id);
    at.kids = [...at.children.keys()].sort().map(
      (name) => settle(at.children.get(name)));
    at.total = at.direct.length
      + at.kids.reduce((sum, kid) => sum + kid.total, 0);
    return at;
  };
  settle(root);
  settle(untracked);

  // One wedge per top-level track, then the untracked projects last -- they
  // draw no group node at all and hang straight off the hub.
  const groups = [...root.kids];
  if (untracked.direct.length) groups.push(untracked);
  return groups;
}

// How deep the tree actually goes, which picks the ring table. Measured across
// the whole map rather than per track: different tracks placing their levels at
// different radii would stop the rings being rings.
function treeDepth(groups) {
  const deepest = (at) => (at.name === null ? 0 : 1)
    + Math.max(0, ...at.kids.map(deepest));
  return Math.max(1, ...groups.map(deepest));
}

// Every slot in a wedge, in drawing order, each remembering the node it hangs
// off. Building it flat is what lets a node sit at the middle of the run of
// slots its subtree occupies -- the trick the subtrack ring already used, which
// turns out to be exactly the recursive step an intermediate level needs.
function collectSlots(at, out = []) {
  at.slotFrom = out.length;
  for (const project of at.direct) out.push({ project, owner: at });
  for (const kid of at.kids) collectSlots(kid, out);
  at.slotTo = out.length - 1;
  return out;
}

// Two groups of chips, because they answer two different questions: how much of
// the ranking to draw, and how far along the work has to be to be on the picture
// at all. Mixing them into one row read as four tiers and some stray extra ones,
// and that only got truer when the status row grew from two chips to five.
//
// Every count is off the whole dataset rather than the filtered view, so a chip
// still tells you what is behind it while it is switched off. That means a tier
// count routinely exceeds what is drawn, since the status row is hiding four
// rungs by default -- the alternative is counts that move when you touch a
// different filter, which is worse. Turning everything off is allowed: the empty
// map says why, and it is one click back.
function renderMapFilters() {
  const projects = state.graph.projects;

  const openGroup = (id, caption) => {
    const bar = $(id);
    bar.innerHTML = "";
    bar.appendChild(element("span", "filter-caption", caption));
    return bar;
  };

  const chip = (bar, modifier, label, held, shown, subject, toggle) => {
    const button = element("button",
      `map-chip ${modifier}${shown ? " on" : ""}`, `${label} ${held}`);
    button.type = "button";
    button.setAttribute("aria-pressed", String(shown));
    button.title = `${shown ? "Hide" : "Show"} ${subject} `
      + `(${held} project${held === 1 ? "" : "s"})`;
    button.onclick = () => {
      toggle();
      renderMap();
    };
    bar.appendChild(button);
    return button;
  };

  const tiers = openGroup("tier-filter", "Tier");
  for (const tier of TIER_ORDER) {
    const held = projects.filter(
      (project) => (project.tier ?? 0) === tier).length;
    const shown = state.mapTiers.has(tier);
    chip(tiers, `tier-${tier}`, TIER_LABEL[tier], held, shown,
      TIER_LABEL[tier], () => {
        if (shown) state.mapTiers.delete(tier); else state.mapTiers.add(tier);
      });
  }

  // In the ladder's order, which is what makes the row read as a ramp with a
  // window open on it rather than as five unrelated switches. `active` is the
  // one that starts on; see `MAP_STAGE_DEFAULT` for why the map opens there.
  //
  // The two rungs with no chip, `planned` and `overdue`, are drawn whatever this
  // row says and are deliberately not represented in it -- a chip that cannot be
  // switched off is a control lying about what it does. `MAP_STAGE_CHIPS` is
  // where that is argued, and the legend under the canvas is where all seven
  // rungs are still spelt out.
  //
  // **Writes through `shownStages`, so each mode keeps its own row.** Switching
  // to the roadmap and back finds the graph exactly as it was left.
  const status = openGroup("status-filter", "Status");
  const stages = shownStages();
  for (const rung of MAP_STAGE_CHIPS) {
    const held = projects.filter(
      (project) => project.derived_stage === rung).length;
    const shown = stages.has(rung);
    chip(status, `status-${rung}`, rung, held, shown, STAGE_SUBJECT[rung], () => {
      if (shown) stages.delete(rung); else stages.add(rung);
    });
  }

  // A third row, and the last one that fits: what sort of work it is. All on to
  // start with, unlike Status -- there is no equivalent of "the map opens on
  // committed work" here, because no kind is noise.
  //
  // The chip says the tag rather than the label, so the row reads as the same
  // vocabulary the nodes are wearing. The full wording is on the tooltip and in
  // the key, which is the split `TIER_MARK` already makes.
  const kinds = openGroup("kind-filter", "Kind");
  for (const kind of kindsInUse(projects)) {
    const held = projects.filter(
      (project) => (project.kind || "") === kind).length;
    const shown = !state.mapKindsHidden.has(kind);
    chip(kinds, `kind-${kind ? kind.replace(/\s+/g, "-") : "none"}`,
      kindTag(kind) || "unclassified", held, shown, kindLabel(kind), () => {
        if (shown) state.mapKindsHidden.add(kind);
        else state.mapKindsHidden.delete(kind);
      });
  }
}

// What a node's own colours mean, in the ladder's order. The map has carried two
// colour axes for a while -- the stage on a project node, the track hue on the
// rings -- and explained neither anywhere you could see while looking at it.
//
// The wording is the data model's, cut to what fits beside a swatch; the
// sentence each rung actually means is on the tooltip. `done` is the one rung
// listed twice, because the map is the one place it is drawn as two things: a
// close with checkpoints outstanding is as often cancelled as finished, and only
// reaching every checkpoint earns the green.
const STAGE_LEGEND = [
  ["idea", "idea", "A future direction. Nobody has committed to it yet."],
  ["planning", "planning", "Committed, but with no work named or nothing to aim at."],
  ["planned", "planned", "Work named and a checkpoint set. Waiting only for dates."],
  ["dated", "dated", "On the calendar, not started."],
  // Green, and beating where it is drawn as a dot. The wording says what the
  // rung is derived from, because the colour now shares a hue with delivered and
  // the beat could be misread as something about the live connection.
  ["active", "active", "Today falls inside the project's span, or before a "
    + "checkpoint it is still aiming at. Nobody has to be working on it for "
    + "this to be true."],
  ["overdue", "overdue", "The phases have run out and no checkpoint is still "
    + "ahead, or a checkpoint is past its date and not ticked."],
  ["done", "done · closed", "Closed by hand with checkpoints outstanding — "
    + "descoped or cancelled as often as finished."],
  ["done delivered", "done · delivered", "Every checkpoint reached."],
];

// The two colour vocabularies, drawn from the map's own CSS rather than from a
// second palette: a stage swatch is a real `.map-node` circle and a track swatch
// a real `.map-group` one, so a rule that changes the picture changes the key
// with it. A legend that can drift from what it explains is worse than none.
function renderMapLegend() {
  const legend = $("map-legend");
  legend.innerHTML = "";

  const group = (caption) => {
    const box = element("div", "legend-group");
    box.appendChild(element("span", "filter-caption", caption));
    legend.appendChild(box);
    return box;
  };

  const swatch = (className, painted) => {
    const svg = svgElement("svg", {
      class: "legend-swatch", width: 20, height: 20, viewBox: "0 0 20 20",
    });
    const node = svgElement("g", { class: className });
    node.appendChild(svgElement("circle", { cx: 10, cy: 10, r: 6 }));
    if (painted) paint(node, painted);
    svg.appendChild(node);
    return svg;
  };

  // One row of the key, and -- when it is given a `pick` -- one control as well.
  // A `<button>` rather than a clickable `<span>` so it is in the tab order and
  // answers the keyboard, which is the whole difference between a control and a
  // thing that happens to respond to a mouse.
  //
  // Three states rather than two: with no filter on, every track sits plain,
  // because "all of them" is the default and dressing eight rows as *selected*
  // would say a filter was running when none is. Once one is picked the others
  // are the ones that have to look switched off.
  const entry = (box, className, label, tooltip, painted, colour, pick) => {
    const picked = pick && state.mapTracks.has(pick.key);
    const item = pick
      ? element("button", "legend-item legend-pick"
        + (state.mapTracks.size === 0 ? "" : picked ? " is-picked" : " is-muted"))
      : element("span", "legend-item");
    item.title = tooltip;
    if (pick) {
      item.type = "button";
      item.setAttribute("aria-pressed", String(Boolean(picked)));
      item.onclick = () => {
        pickMapTrack(pick.key);
        renderMap();
      };
    }
    item.appendChild(swatch(className, painted));
    const name = element("span", "legend-name", label);
    if (colour) name.style.color = colour;
    item.appendChild(name);
    box.appendChild(item);
  };

  const stages = group("Stage");
  for (const [className, label, tooltip] of STAGE_LEGEND) {
    entry(stages, `map-node stage-${className}`, label, tooltip);
  }

  // The kind tags, drawn as the tags themselves rather than as swatches: the
  // mark on a node *is* a word, so a coloured dot beside the word would explain
  // it twice and match it never. Same rule as the two axes above -- the pill
  // here carries the real `.map-kind` classes, so a rule that changes the
  // picture changes the key with it.
  //
  // Unclassified gets a row like the rest even though it draws no tag, because
  // "no tag" is the thing that needs explaining. Its swatch is the empty
  // outline the chip row uses.
  const kinds = group("Kind");
  // The baseline's own wording, then any kind the team added, which has no
  // sentence of its own -- the word is all anybody wrote, so that is all the
  // key can say.
  const legendKinds = [...KIND_LEGEND];
  for (const kind of kindsInUse((state.graph && state.graph.projects) || [])) {
    if (!legendKinds.some(([known]) => known === kind)) {
      legendKinds.splice(legendKinds.length - 1, 0, [kind, "added by the team"]);
    }
  }
  for (const [kind, meaning] of legendKinds) {
    const tag = kindTag(kind);
    const item = element("span", "legend-item");
    item.title = `${kindLabel(kind)} — ${meaning}. Nothing is derived from `
      + "it: it groups and filters, nothing more.";
    const svg = svgElement("svg", {
      class: "legend-swatch", width: tag ? 30 : 26, height: 16,
      viewBox: `0 0 ${tag ? 30 : 26} 16`,
    });
    const mark = svgElement("g", {
      class: tag ? "map-kind" : "map-kind is-none",
    });
    mark.appendChild(svgElement("rect", {
      x: 1.5, y: 1, width: tag ? 26 : 22, height: 14, rx: 7,
    }));
    if (tag) {
      mark.appendChild(svgElement("text", {
        class: "map-kind-text", x: 14.5, y: 11.3, "text-anchor": "middle",
      }, tag));
    }
    svg.appendChild(mark);
    item.appendChild(svg);
    item.appendChild(element("span", "legend-name",
      `${kindLabel(kind)} — ${meaning}`));
    kinds.appendChild(item);
  }

  // Keyed off the whole dataset, exactly as `trackPalette` is and for the same
  // reason: hiding a tier must not move a colour, and a key that only lists the
  // tracks currently drawn would empty itself as you filter. That reason is now
  // twice as load-bearing, since this half of the key is also the track filter:
  // a legend that dropped the tracks it was hiding would be a filter you could
  // not switch back off.
  const palette = trackPalette(state.graph.projects);
  const tracks = group("Track");
  const held = (key) => state.graph.projects
    .filter((project) => trackRoot(project) === key).length;
  const focus = (key) => state.mapTracks.has(key)
    ? "Click to stop drawing it."
    : state.mapTracks.size
      ? "Click to add it to what the map is drawing."
      : "Click to draw only this track.";

  // **Every root track gets its own row, named, including the ones past the
  // eighth that take the grey.** It used to collapse those into one `N more`
  // entry, which was fine while the key only explained the picture and is wrong
  // now that it filters it: a track with no row of its own is a track you cannot
  // focus, and the real dataset has nine roots, so exactly one of them — `UIUX` —
  // was unreachable. Several grey rows saying nothing but their names is also the
  // honest drawing of what the map does to them, since it paints them the same
  // grey; the tooltip is where "the palette ran out" is said.
  //
  // A no-hue row paints nothing, so `--track-dot` falls back to the grey the
  // stylesheet already carries, and its name is left in the legend's own ink
  // rather than coloured.
  let pickable = 0;
  for (const [name, hue] of palette) {
    pickable += 1;
    entry(tracks, "map-group", name,
      `${name} — ${held(name)} project${held(name) === 1 ? "" : "s"}. `
      + (hue
        ? "Every level under it is a lighter tone of this colour. "
        : "Past the eighth track the map runs out of colours anyone could tell "
          + "apart, so this one takes the grey. ")
      + focus(name),
      hue ? { "--track-dot": hue } : undefined, hue, { key: name });
  }
  if (state.graph.projects.some((project) => !trackPath(project.track).length)) {
    pickable += 1;
    entry(tracks, "map-group", "untracked",
      `Projects with no track — ${held(UNTRACKED_KEY)} of them. They hang `
      + `straight off the hub and draw no ring. ${focus(UNTRACKED_KEY)}`,
      undefined, undefined, { key: UNTRACKED_KEY });
  }

  // The way out of the filter, and it is **only here while there is one to get
  // out of**. A control that appears and disappears is normally the one you
  // cannot find, which is why it sits at the end of the row it belongs to,
  // says the count it is about to throw away, and is the one thing in the key
  // wearing a border. Switching your last track back off lands in the same
  // place, so this is the findable way rather than the only way.
  if (state.mapTracks.size) {
    const clear = element("button", "legend-clear",
      `✕ clear track filter (${state.mapTracks.size} of ${pickable})`);
    clear.type = "button";
    clear.title = "Draw every track again. The map is filtered to "
      + `${[...state.mapTracks].map((key) => key || "untracked").join(", ")}.`;
    clear.onclick = () => {
      state.mapTracks.clear();
      renderMap();
    };
    tracks.appendChild(clear);
  }

  legend.appendChild(element("p", "legend-note",
    "Circle size is total effort points. The percentage in a circle — and how "
    + "far it is filled — counts every phase as an equal share, each one filled "
    + "by the deliverables named under it; a phase closed by hand counts whole. "
    + "The numbered pip is the project's tier; an unpipped node has never been "
    + "ranked. Click a track above to draw only that one, then click others to "
    + "add them — the whole key stays listed, so nothing you hide is lost."));
}

// Clicking a track in the key, and it needs **no special case for the default**
// -- which is the whole payoff of storing what has been picked rather than what
// has been hidden. "Draw only this one" and "add this one as well" are the same
// write, and the difference between them lives entirely in what an empty set
// means to `trackShown`.
//
// Clicking your last pick back off empties the set, which is the same state the
// ✕ writes: the way back to every track, arrived at from the other direction.
function pickMapTrack(key) {
  if (state.mapTracks.has(key)) state.mapTracks.delete(key);
  else state.mapTracks.add(key);
}

function renderMap() {
  const canvas = $("map-canvas");
  canvas.innerHTML = "";
  $("department-name").value = state.graph.department_name || "";
  renderMapFilters();

  // Which of the two drawings this tab is showing. Everything above the switch
  // -- the department, the tier row, the track filter -- governs both; only the
  // status row differs, and `shownStages` is where that is argued.
  const roadmap = state.mapMode === "roadmap";
  $("map-mode-graph").classList.toggle("active", !roadmap);
  $("map-mode-roadmap").classList.toggle("active", roadmap);
  $("map-canvas").hidden = roadmap;
  $("map-legend").hidden = roadmap;
  $("map-roadmap").hidden = !roadmap;
  $("map-hint-graph").hidden = roadmap;
  $("map-hint-roadmap").hidden = !roadmap;

  // Before the two empty-canvas returns, like the legend: the tree is the whole
  // dataset's, so it is still worth editing when every project is filtered out.
  renderTrackEditor();

  if (roadmap) {
    renderRoadmap();
    return;
  }
  renderMapLegend();

  // Every filter, in `mapDrawn` rather than here, so `map_sweep.js` reads the
  // same one. Filtered before grouping -- see that function.
  const projects = mapDrawn(state.graph.projects);
  if (state.graph.projects.length === 0) {
    canvas.appendChild(element("p", "muted",
      "Nothing here yet. Capture a future direction below to start the map."));
    return;
  }
  if (projects.length === 0) {
    // Either filter above can empty the map, so the message names the two rows
    // rather than the individual chips it used to -- there are five status chips
    // now, and listing them would be longer than the sentence is worth. The
    // legend is drawn before this return, so the ✕ that clears a track filter is
    // on screen next to the empty canvas.
    canvas.appendChild(element("p", "muted",
      "Every project is filtered out. Switch a tier or a status back on "
      + "above — or clear the track filter under the canvas — to see them."));
    return;
  }

  const width = Math.max(canvas.clientWidth || 900, 480);
  // Width first, then the height that keeps the ellipse in shape, then the
  // vertical radius that falls out of it. Both radii are floored so a narrow
  // container still leaves the rings clear of the hub rather than collapsing
  // them onto it.
  const ringX = Math.max(width / 2 - MAP_MARGIN_X, HUB_RADIUS + MAX_NODE_R);
  const height = mapHeight(ringX);
  const cx = width / 2;
  const cy = height / 2;
  const rings = {
    x: ringX,
    y: Math.max(height / 2 - MAP_MARGIN_Y, HUB_RADIUS + MAX_NODE_R),
  };

  const svg = svgElement("svg", {
    class: "map", width, height,
    viewBox: `0 0 ${width} ${height}`,
  });
  svg.appendChild(arrowDefs());
  const edges = svgElement("g", { class: "map-edges" });
  // Between the two: a focus line should pass under the circles it joins, not
  // across their labels.
  const focusEdges = svgElement("g", { class: "map-focus-edges" });
  const nodes = svgElement("g", { class: "map-nodes" });
  svg.append(edges, focusEdges, nodes);
  const centres = new Map();

  const largest = Math.max(...projects.map((project) => project.effort_points), 0);
  const groups = mapGroups(projects);
  // A wedge per group, sized by how many projects it holds, so a busy track
  // gets the room it needs instead of every track getting an equal slice. The
  // size is a length of ring rather than an angle -- see arcRuler.
  const weight = groups.reduce(
    (total, group) => total + Math.max(group.total, 1), 0);
  const ruler = arcRuler(rings, PROJECT_RING);
  // Unfiltered on purpose -- see trackPalette.
  const palette = trackPalette(state.graph.projects);

  // Which ring each level sits on. The whole map shares one table, so a level
  // is a ring rather than a per-track radius -- see RING_FRACTIONS.
  const fractions = RING_FRACTIONS[Math.min(treeDepth(groups), MAX_DRAWN_DEPTH)];

  let travelled = 0;  // start at 12 o'clock and go clockwise
  for (const group of groups) {
    const span = (Math.max(group.total, 1) / weight) * ruler.total;
    // Null for the untracked group, which draws no group node at all, and for
    // a track past the end of the palette. Both then fall back to the grey.
    const hue = group.name ? palette.get(group.name) : null;

    // Every project gets one angular slot, and a level owns the contiguous run
    // of slots its subtree occupies -- which is what lets it sit at the middle
    // of the slice its projects take up, at any depth.
    const slots = collectSlots(group);
    // Every slot owns an equal length of the group's ring, so two neighbours
    // are the same number of pixels apart wherever on the map they land.
    const step = span / (slots.length + 1);
    const distanceAt = (index) => travelled + step * (index + 1);

    // Group nodes are collected rather than appended: they go on after the
    // projects, because a level sits close enough to the ring outside it that a
    // large circle would otherwise paint over its label.
    const levelNodes = [];
    const anchorOf = new Map([[group, { x: cx, y: cy }]]);

    // Depth-first from the top level down, so a node's parent always has an
    // anchor by the time the edge to it is drawn.
    const place = (at, depth, from) => {
      let anchor = from;
      if (at.name !== null) {
        // The middle of the run measured in ring *length*, not in angle: the
        // two stopped being the same thing once the steps became unequal.
        // Distances also climb steadily where angles wrap, so there is no seam
        // at 12 o'clock to handle.
        const middle = (distanceAt(at.slotFrom) + distanceAt(at.slotTo)) / 2;
        const angle = ruler.angleAt(middle);
        anchor = polar(cx, cy, rings, fractions[depth - 1], angle);
        anchorOf.set(at, anchor);

        // Tagged with the branch it *arrives at*, not the one it leaves, so the
        // spoke down from the hub is part of the branch a track hover lights and
        // the lit shape reaches the centre instead of floating.
        edges.appendChild(paint(svgElement("line", {
          class: "map-edge", "data-track": trackKey(at.path),
          x1: from.x, y1: from.y, x2: anchor.x, y2: anchor.y,
        }), { "--track-edge": hue }));
        levelNodes.push(levelNode(at, depth, anchor, labelPlace(
          anchor, rings, angle, dotFor(depth) + LABEL_GAP, ALONG_RING), hue));
      }
      for (const kid of at.kids) place(kid, depth + 1, anchor);
    };
    place(group, 1, { x: cx, y: cy });

    slots.forEach((slot, index) => {
      const isIdea = slot.project.stage === "idea";
      const from = anchorOf.get(slot.owner);
      const angle = ruler.angleAt(distanceAt(index));
      const point = polar(cx, cy, rings, isIdea ? IDEA_RING : PROJECT_RING,
        angle);
      // The project and its spoke belong to the level they hang off, which is
      // the deepest one that fits -- a project on a path past the ring ceiling
      // lights with the folded node it was drawn under, since that is where the
      // picture put it.
      const branch = trackKey(slot.owner.path);
      edges.appendChild(svgElement("line", {
        class: `map-edge${isIdea ? " map-edge-idea" : ""}`, "data-track": branch,
        x1: from.x, y1: from.y, x2: point.x, y2: point.y,
      }));
      const radius = nodeRadius(slot.project.effort_points, largest);
      centres.set(slot.project.id, { x: point.x, y: point.y, r: radius });
      nodes.appendChild(projectNode(slot.project, point, radius, labelPlace(
        point, rings, angle, radius + LABEL_GAP, ACROSS_RING), branch));
    });

    // Deepest first, so a shallower level's label draws over a deeper one's
    // dot rather than under it where the two rings crowd.
    for (const node of levelNodes.reverse()) nodes.appendChild(node);
    travelled += span;
  }

  // Last, so the hub draws over any spoke that passes near the centre.
  nodes.appendChild(hubNode(state.graph.department_name, cx, cy));
  wireMapFocus(svg, focusEdges, centres);
  wireTrackFocus(svg);
  canvas.appendChild(svg);
}

function arrowDefs() {
  const defs = svgElement("defs");
  const marker = svgElement("marker", {
    id: "map-arrow", viewBox: "0 0 10 10", refX: 9, refY: 5,
    markerWidth: 5, markerHeight: 5, orient: "auto-start-reverse",
  });
  marker.appendChild(svgElement("path", { d: "M 0 0 L 10 5 L 0 10 z" }));
  defs.appendChild(marker);
  return defs;
}

// Pull a line's end back to the rim of the circle it points at, so the
// arrowhead lands where you can see it instead of under the node.
function trimToRim(from, to, clearance) {
  const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
  return {
    x: from.x + ((to.x - from.x) / length) * clearance,
    y: from.y + ((to.y - from.y) / length) * clearance,
  };
}

// Pointing at a project dims the rest of the map and draws the dependencies it
// sits on. Drawing every link on every render was the alternative and it turns
// a radial layout into spaghetti; this way a correlation that crosses tracks is
// still one hover away. Hovering a project with no links does nothing -- there
// is no reason to grey out the map to say "nothing here".
function wireMapFocus(svg, focusEdges, centres) {
  const links = state.graph.dependencies || [];
  const neighbours = new Map();
  for (const link of links) {
    const ends = [link.predecessor_project_id, link.successor_project_id];
    for (const [end, other] of [ends, [...ends].reverse()]) {
      if (!neighbours.has(end)) neighbours.set(end, new Set());
      neighbours.get(end).add(other);
    }
  }

  const marked = () => svg.querySelectorAll(".focus-self, .focus-linked");
  const clear = () => {
    svg.classList.remove("map-focused");
    while (focusEdges.firstChild) focusEdges.removeChild(focusEdges.firstChild);
    for (const node of marked()) {
      node.classList.remove("focus-self", "focus-linked");
    }
  };

  const focus = (projectId) => {
    const linked = neighbours.get(projectId);
    if (!linked || linked.size === 0) return;

    clear();
    svg.classList.add("map-focused");
    for (const node of svg.querySelectorAll("[data-project-id]")) {
      const id = Number(node.dataset.projectId);
      if (id === projectId) node.classList.add("focus-self");
      else if (linked.has(id)) node.classList.add("focus-linked");
    }

    for (const link of links) {
      const from = centres.get(link.predecessor_project_id);
      const to = centres.get(link.successor_project_id);
      if (!from || !to) continue;
      if (link.predecessor_project_id !== projectId
        && link.successor_project_id !== projectId) continue;

      const start = trimToRim(from, to, from.r + 2);
      const end = trimToRim(to, from, to.r + 3);
      focusEdges.appendChild(svgElement("line", {
        class: "map-focus-edge", "marker-end": "url(#map-arrow)",
        x1: start.x, y1: start.y, x2: end.x, y2: end.y,
      }));
    }
  };

  for (const node of svg.querySelectorAll("[data-project-id]")) {
    const id = Number(node.dataset.projectId);
    node.addEventListener("mouseenter", () => focus(id));
    node.addEventListener("mouseleave", clear);
    // The nodes are already focusable for the click-to-open handler, so the
    // keyboard gets the same highlight for free.
    node.addEventListener("focus", () => focus(id));
    node.addEventListener("blur", clear);
  }
}

// Pointing at a track or a subtrack dims the map to that branch: the level
// itself, every level under it, the projects hanging off any of them and the
// spokes joining the lot. On a map of a dozen projects across eight tracks, "what
// is actually in here" was a question you had to answer by following spokes with
// your eye -- the hue says which ring a node belongs to, not which subtree.
//
// A second mode rather than a reuse of `wireMapFocus`, because the two answer
// different questions and want opposite things from the edges: dependency focus
// dims every spoke to .12 (the arrows it draws are the point), while a branch
// *is* its spokes -- lit, they make one connected shape instead of a scatter of
// circles that happen to be bright.
//
// Membership is a prefix test over `data-track` (see trackKey) rather than a walk
// of the tree, so nothing here needs the group nodes it was built from and the
// whole mechanism is two attributes and a class.
//
// Mouse only, deliberately. Project nodes get the dependency highlight from the
// keyboard for free because they are already focusable for click-to-open; a level
// node is not focusable and making it so would add a tab stop per track on the way
// to the chart, which is the same trade the ruler's day chips declined.
function wireTrackFocus(svg) {
  const inBranch = (key, root) => key === root
    || key.startsWith(`${root}${SUBTRACK_SEPARATOR}`);

  const clear = () => {
    svg.classList.remove("map-branched");
    for (const node of svg.querySelectorAll(".branch-lit")) {
      node.classList.remove("branch-lit");
    }
  };

  const focus = (root) => {
    clear();
    svg.classList.add("map-branched");
    for (const node of svg.querySelectorAll("[data-track]")) {
      if (inBranch(node.dataset.track, root)) node.classList.add("branch-lit");
    }
  };

  // `.map-group` rather than `.map-group[data-track]`: every level node carries
  // the attribute by construction, and the compound selector would be a third
  // shape for `map_sweep.js`'s stub DOM to support for no gain.
  for (const node of svg.querySelectorAll(".map-group")) {
    const root = node.dataset.track;
    if (!root) continue;
    node.addEventListener("mouseenter", () => focus(root));
    node.addEventListener("mouseleave", clear);
  }
}

function hubNode(name, cx, cy) {
  const group = svgElement("g", { class: "map-hub" });
  group.appendChild(svgElement("circle", { cx, cy, r: HUB_RADIUS }));

  // "Platform Engineering | Product" reads as two lines; the pipe is the break.
  const parts = (name || "Your department")
    .split("|").map((part) => part.trim()).filter(Boolean);
  const text = svgElement("text", { x: cx, y: cy, "text-anchor": "middle" });
  parts.forEach((part, index) => {
    text.appendChild(svgElement("tspan", {
      x: cx,
      dy: index === 0 ? 4 - (parts.length - 1) * 7 : 14,
    }, truncate(part, 18)));
  });

  group.appendChild(text);
  return group;
}

// Per-level metrics, clamped so a level past the drawn ceiling still has
// numbers rather than undefined ones.
const atLevel = (table, depth) => table[Math.min(depth, table.length) - 1];
const dotFor = (depth) => atLevel(LEVEL_DOTS, depth);

// One node for every level of the track hierarchy: the ring it lands on, the
// tone it takes and the room its label gets are all the depth.
//
// Placed ALONG_RING by its caller, so the name runs into the empty arc beside
// it rather than onto the ring in front or behind.
//
// The dot takes the level's tone and the label keeps the *full* hue at every
// depth. At 10px, text in a tone is the one place the lightening would cost
// legibility -- and it is what would walk the palette through its contrast
// floor. The hierarchy is carried by the dot, the type size and the ring.
//
// Colour rides on the group: custom properties inherit, so the circle and the
// text below pick them up from here.
function levelNode(at, depth, point, place, hue) {
  const tone = hue ? mixWhite(hue, atLevel(LEVEL_TONES, depth)) : null;
  // A folded node wears a dashed rim, because its *label* is indistinguishable
  // from the bug this replaced -- a name with a slash in it. The rim is what
  // says "there is more here than the rings can draw" rather than "somebody
  // typed a slash into a name".
  const group = paint(svgElement("g", {
    class: `map-group level-${depth}${at.flattened ? " folded" : ""}`,
    // What a hover reads to light this branch, and what everything under it is
    // tested against -- see wireTrackFocus.
    "data-track": trackKey(at.path),
  }), { "--track-dot": tone, "--track-text": hue });
  group.appendChild(svgElement("circle", {
    cx: point.x, cy: point.y, r: dotFor(depth),
  }));
  group.appendChild(labelText(
    [{ text: truncate(at.name, atLevel(LEVEL_LIMITS, depth)) }], place));

  // The label is truncated and, past the ring ceiling, is carrying more than
  // one level of the path. Both are things the picture cannot say for itself,
  // so the tooltip says them: the full path, what is underneath it, and -- when
  // the rings ran out -- the stored values that were folded into this node.
  //
  // Written as `data-tip` rather than the SVG `<title>` this was: the folded
  // case is a sentence plus a list, which is the panel skin, and a `<title>` can
  // only ever be one run of text. `aria-label` carries what the `<title>` did.
  const path = at.path.join(` ${SUBTRACK_SEPARATOR} `);
  const count = `${at.total} project${at.total === 1 ? "" : "s"}`;
  if (at.flattened) {
    group.setAttribute("data-tip", path);
    group.setAttribute("data-tip-body", `${count}. Flattened — the map draws `
      + `${MAX_DRAWN_DEPTH} levels, so what sits below this is folded in.`);
    group.setAttribute("data-tip-meta", [...at.folded].sort().join(" · "));
  } else {
    group.setAttribute("data-tip", `${path}\n${count}`);
  }
  group.setAttribute("aria-label", `${path}, ${count}`);
  return group;
}

function projectNode(project, point, radius, place, branch) {
  const tier = project.tier ?? 0;
  // Styled off the derived stage, not the stored one. The map used to show a
  // project as committed-not-started until somebody remembered to change the
  // field by hand; now the picture ages by itself as dates pass.
  // The split between work delivered and work merely stopped. It used to be
  // asked here and only here; `isDelivered` is now the one definition, because
  // the picker, the top bar and the alert panel ask it too.
  const delivered = isDelivered(project);

  const group = svgElement("g", {
    class: `map-node stage-${project.derived_stage} tier-${tier}`
      + (delivered ? " delivered" : ""),
    tabindex: "0", role: "button", "data-project-id": project.id,
    // The branch this node hangs off, so a track hover can light it. Read off
    // the level it was *drawn* under rather than off `project.track`, which the
    // ring ceiling can fold -- the picture is what the hover is dimming.
    "data-track": branch || "",
  });
  group.appendChild(svgElement("circle", { cx: point.x, cy: point.y, r: radius }));
  // **Every ranked project wears its number.** Tier 3 used to recede instead --
  // half opacity on the fill and the stroke -- and that failed twice over: it
  // was reported as not reading as a rank at all, and it sat on top of the stage
  // fill, so a faded `dated` node and a faded `idea` were the same wash. A rank
  // is a number and now says so; untiered gets no pip, because the absence of a
  // decision is not a fourth rank and the label's `T?` is where that is said.
  //
  // A ring around the node was the first attempt and failed at the bottom of the
  // radius clamp -- at 16px the gap between node and ring is narrower than the
  // stroke, so the two merge. The pip is a fixed 8px whatever the node does,
  // which is the whole point; a mark that scales with the node fails wherever
  // the node is smallest. All three ranks take the same indigo: the digit is the
  // cue, and a paler pip could not hold white 10px text at the contrast floor.
  //
  // Fixed to the upper-right rather than placed away from the label: a mark
  // that moves stops being scannable, which is the only job it has. It sits at
  // 0.707r diagonally, so its far edge is `0.707r + 8` against a label starting
  // at `r + LABEL_GAP` -- clear at every radius in the 16-38 clamp, which is why
  // putting one on three times as many nodes moves no label.
  if (tier > 0) {
    const px = point.x + radius * 0.707;
    const py = point.y - radius * 0.707;
    group.appendChild(svgElement("circle", {
      class: "map-pip", cx: px, cy: py, r: TIER_PIP_R,
    }));
    group.appendChild(svgElement("text", {
      class: "map-pip-text", x: px, y: py + 3.4, "text-anchor": "middle",
    }, String(tier)));
  }

  // **What sort of work it is, as a word under the tier pip.** Built on the
  // pip's own three arguments: fixed size whatever the node does, so it still
  // reads at the bottom of the 16-38px radius clamp; fixed position, because a
  // mark that moves stops being scannable; and the pip's indigo, which is the
  // map's one colour that is not data. Every hue here means something -- blue
  // planned, green running, red late, purple a checkpoint, eight hues for the
  // tracks -- so a fifth meaning would have had to take one of theirs. Indigo
  // already says "somebody decided this", which is exactly what tier and kind
  // both are.
  //
  // A word rather than a letter: `N`/`E`/`R`/`F` was drawn first and read as a
  // code you had to learn, where `enh` reads as itself. It costs width -- 27px
  // of `feat` on a node that can be 32px across -- so unlike the pip this one
  // reaches past the rim, and where it reaches was measured rather than
  // reasoned. `map_sweep` on the real dataset with every rung switched on and a
  // kind forced onto all 31 projects: fixed upper left fouls 64 times across
  // the six widths, fixed lower left 60, fixed lower right 42, and the side
  // chosen per node below 39 -- with nothing else on the picture moving, so the
  // other three counts stay exactly where they were. At the map's own default
  // -- `active`, six nodes -- it is zero, which is what the fixed placements
  // could not manage.
  //
  // Unclassified draws nothing at all. The absence of a decision is not a fifth
  // kind, and a tag saying so on every node of a dataset that has never used
  // the field would be the loudest thing on the map.
  const tag = kindTag(project.kind);
  if (tag) {
    const width = kindTagWidth(tag);
    // Always under the node; the side is the one the label did not take. A
    // label leaning right starts at `r + LABEL_GAP`, which is exactly where a
    // right-hand tag's outer edge lands on a small node -- so the two swap
    // sides rather than argue. One axis fixed and one following the label is
    // still scannable ("under the node, away from the name"); a mark free to
    // land in any of four corners would not be.
    const side = place.anchor === "start" ? -1 : 1;
    const kx = point.x + side * radius * 0.707;
    const ky = point.y + radius * 0.707;
    const mark = svgElement("g", { class: "map-kind" });
    mark.appendChild(svgElement("rect", {
      x: kx - width / 2, y: ky - KIND_TAG_H / 2, width, height: KIND_TAG_H,
      rx: KIND_TAG_H / 2,
    }));
    mark.appendChild(svgElement("text", {
      class: "map-kind-text", x: kx, y: ky + 3.3, "text-anchor": "middle",
    }, tag));
    group.appendChild(mark);
  }

  // How much of the work is ticked off, as the circle filling from the bottom.
  //
  // It is a **rect clipped to the node's own circle**, not a second circle, and
  // that is the one mechanical thing to know here: every stage rule in the CSS
  // is `.map-node circle:not(.map-pip)`, which outranks anything a class on a
  // `<circle>` could say, so a circle drawn for this would be painted whatever
  // colour the stage is. A rect is not matched by any of them. The clip is a
  // circle a hair inside the rim, so the stroke -- which is half the stage
  // vocabulary -- stays its own colour all the way round.
  //
  // It sits *over* the stage fill rather than replacing it, because the fill is
  // already saying something: hollow is undated, pale is dated, solid is
  // running, green is delivered. Progress reads as depth of colour inside that.
  //
  // Drawn only where there is a plan to measure against. A project with no
  // phases sends `null` rather than 0 and gets neither a wedge nor a number --
  // no frame, no fraction. `validation.completion_fraction` owns the
  // arithmetic; both charts read the same field so they cannot disagree.
  const filled = project.completion;
  if (filled !== null && filled !== undefined) {
    const clipId = `map-fill-${project.id}`;
    const clip = svgElement("clipPath", { id: clipId });
    clip.appendChild(svgElement("circle", {
      cx: point.x, cy: point.y, r: Math.max(radius - 0.75, 1),
    }));
    const height = 2 * radius * filled;
    group.appendChild(clip);
    group.appendChild(svgElement("rect", {
      class: "map-fill", "clip-path": `url(#${clipId})`,
      x: point.x - radius, y: point.y + radius - height,
      width: 2 * radius, height,
    }));
    // The number in the middle of the circle. The wedge says roughly how far at
    // a glance and this says exactly, which is the pair a dashboard usually
    // gets wrong by drawing only one of them.
    //
    // **The font is scaled to the node**, because the radius clamp is 16-38px
    // and a fixed size cannot serve both ends: at 9px "100%" is about 22px wide
    // inside a 32px circle, and at the top of the clamp it would be a speck.
    // Clamped rather than a straight ratio so it never outgrows the circle or
    // falls below legibility.
    group.appendChild(svgElement("text", {
      class: "map-percent", x: point.x, y: point.y,
      "text-anchor": "middle",
      "font-size": Math.max(9, Math.min(radius * 0.45, 13)),
    }, percentText(filled)));
  }

  const meta = [];
  if (project.stage === "idea") {
    meta.push("future direction");
  } else if (project.phases_total > 0) {
    meta.push(`${project.phases_done}/${project.phases_total} phases`);
  } else {
    meta.push("no phases yet");
  }
  if (project.next_date) meta.push(`next ${longDate(project.next_date)}`);
  // Marked on the first meta line rather than a line of its own: an extra line
  // would grow every label block by one, and the map's label clearances are
  // sized against the block. Marked at all because the circle cannot separate a
  // middling rank from no rank -- tier 2 and untiered are both the plain node.
  meta[0] = `${TIER_MARK[tier]} · ${meta[0]}`;

  // **Who answers for it, as a line of its own** -- the one exception to the
  // rule above, asked for by name (amendment 10, option A): the map is shown to
  // management as a picture, and a name on hover is a name nobody sees. Only
  // when there is one: an empty owner draws nothing, for the reason an
  // unclassified kind does -- a dataset not yet using the field would print the
  // same words under every node. `map_sweep` measured what the line costs.
  const owner = (project.owner || "").trim();
  group.appendChild(labelText([
    { text: truncate(project.name, 20), className: "map-name" },
    ...meta.map((line) => ({ text: line, className: "map-meta" })),
    ...(owner ? [{ text: truncate(owner, 24), className: "map-owner" }] : []),
  ], place, "map-label"));

  // **What its phases have raised, as a count opposite the tier pip.** Square
  // and outlined where the pip is round and filled, so it never reads as a
  // second rank; at the pip's own 0.707r diagonal, mirrored, so it is clear of a
  // left-hand label at every radius in the clamp for the pip's reason.
  const raised = project.challenges || [];
  if (raised.length) {
    //
    // Fixed, and measured rather than reasoned (`map_sweep`, real dataset, every
    // project owned, eight challenges): placements beside or above the node
    // scored a few collisions lower, but only because the sweep does not count
    // the pip -- each of them lands on the pip or the kind tag somewhere in the
    // 16-38px clamp. Upper left is the one spot clear of both at every radius.
    const cx = point.x - radius * 0.707;
    const cy = point.y - radius * 0.707;
    const badge = svgElement("g", { class: "map-challenge" });
    badge.appendChild(svgElement("rect", {
      x: cx - CHALLENGE_BADGE_W / 2, y: cy - CHALLENGE_BADGE_H / 2,
      width: CHALLENGE_BADGE_W, height: CHALLENGE_BADGE_H, rx: 3,
    }));
    const fx = cx - CHALLENGE_BADGE_W / 2 + 5;
    const fy = cy - 4;
    badge.appendChild(svgElement("path", {
      class: "map-challenge-pole", d: `M${fx} ${fy}v8`,
    }));
    badge.appendChild(svgElement("path", {
      class: "map-challenge-flag",
      d: `M${fx + 0.6} ${fy + 0.2}h4.6l-1.2 1.6 1.2 1.6h-4.6z`,
    }));
    badge.appendChild(svgElement("text", {
      class: "map-challenge-text", x: cx + 5, y: cy + 3.4, "text-anchor": "middle",
    }, String(raised.length)));
    group.appendChild(badge);
  }

  // The full name and goal live in the tooltip, since the label is truncated.
  // Ten lines of equal weight was what the SVG `<title>` could offer; the panel
  // skin can separate the three kinds of thing they are. The name and stage are
  // the head, what somebody wrote about the project is the body, and the counts
  // are the rule of numbers under it.
  const head = `${project.name} — ${stageWord(project)}${delivered ? ", delivered" : ""}`;
  const said = [
    // What the node is filled to, and how that number was arrived at. On the
    // tooltip rather than the label: the map's label clearances are sized
    // against the height of the label block, so a fourth line would move every
    // one of them. `phase_count` is the graph payload's `phases_total`, so the
    // note is built here rather than shared with the swimlane's.
    project.completion === null || project.completion === undefined ? null
      : `${percentText(project.completion)} complete — each phase an equal `
        + `share, filled by the deliverables under it.`,
    goalForTip(project.goal) || null,
    owner ? `Owner: ${owner}` : null,
    raised.length
      ? `${raised.length} challenge${raised.length === 1 ? "" : "s"} raised:\n`
        + raised.map((one) => `${one.name} — ${one.challenge}`).join("\n")
      : null,
  ].filter(Boolean);
  const counts = [
    tier === 0 ? "untiered" : `tier ${tier}`,
    `${project.effort_points} pts`,
    project.phases_total ? `${project.phases_done}/${project.phases_total} phases done` : null,
    project.deliverables_total
      ? `${project.deliverables_done}/${project.deliverables_total} deliverables ticked`
      : null,
    project.milestones_total
      ? `${project.milestones_reached}/${project.milestones_total} milestones reached`
      : null,
    project.next_date ? `next ${longDate(project.next_date)}` : null,
  ].filter(Boolean);
  if (said.length) {
    group.setAttribute("data-tip", head);
    group.setAttribute("data-tip-body", said.join("\n"));
    group.setAttribute("data-tip-meta", counts.join(" · "));
  } else {
    // Nothing to explain, so nothing to open a panel for: an idea with no goal
    // is a name and a row of numbers.
    group.setAttribute("data-tip", `${head}\n${counts.join(" · ")}`);
  }
  group.setAttribute("aria-label", `${head}. ${counts.join(", ")}`);

  const open = () => openProject(project.id);
  group.onclick = open;
  group.onkeydown = (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open();
    }
  };
  return group;
}

// --- roadmap mode -----------------------------------------------------------
//
// The same projects the graph draws, through the same tier and track filters,
// placed on the quarter their dates land in. Rows are root tracks in the map's
// own hues; a project's subtrack rides on its chip as a neutral tag, because
// the row already spends the hue and a second colour here would claim to mean
// something about the data that it does not.
//
// **Nothing in here writes a date.** A column is a place a project is *read*
// into, never assigned to: `node.quarters` comes off the span its phases imply,
// and a project with none lands in the undated column rather than being given a
// quarter. The one write on this whole view is the quarter's goal, which is a
// sentence about a period and moves nothing under it.
//
// Two things this must never grow, both non-negotiables rather than taste:
// a points total per column (a per-window sum is a points-per-day constant in
// disguise), and drag-to-quarter (a column is thirteen weeks wide, so a drop
// would have to invent a date).

// The column undated work falls into. Not a period, and deliberately not
// spellable as one -- `is_quarter_period` rejects it server-side, so nothing can
// write a goal against it.
const UNDATED_COLUMN = "none";

function roadmapColumns() {
  return [...state.graph.quarters, { period: UNDATED_COLUMN }];
}

// Which columns a project occupies. Empty `quarters` means undated, which is a
// column of its own rather than an absence.
function projectColumns(project) {
  const quarters = project.quarters || [];
  return quarters.length ? quarters : [UNDATED_COLUMN];
}

function renderRoadmap() {
  const host = $("map-roadmap");
  host.innerHTML = "";

  const projects = mapDrawn(state.graph.projects);
  const columns = roadmapColumns();
  host.style.gridTemplateColumns =
    `var(--roadmap-rail) repeat(${columns.length}, minmax(0, 1fr))`;

  if (state.graph.projects.length === 0) {
    host.appendChild(element("p", "muted",
      "Nothing here yet. Capture a future direction below to start the map."));
    host.style.gridTemplateColumns = "1fr";
    return;
  }

  // The checkpoints each column holds, grouped once rather than per cell.
  //
  // **Only those on projects the filters left.** The payload carries every dated
  // checkpoint in the dataset, and a header counting the ones hanging off work
  // that is not on screen says a number nobody can find by looking -- which is
  // exactly the complaint a filtered view has to avoid.
  const drawn = new Set(projects.map((project) => project.id));
  const marks = {};
  for (const item of state.graph.milestones || []) {
    if (!drawn.has(item.project_id)) continue;
    (marks[item.quarter] ||= []).push(item);
  }

  host.appendChild(element("div", "roadmap-corner"));
  for (const column of columns) {
    host.appendChild(quarterHeader(column, projects, marks[column.period] || []));
  }

  const palette = trackPalette(state.graph.projects);
  const rows = roadmapRows(projects);
  for (const [index, row] of rows.entries()) {
    const last = index === rows.length - 1;
    host.appendChild(roadmapRowName(row, palette, last));
    for (const column of columns) {
      host.appendChild(roadmapCell(row, column, marks, last));
    }
  }

  if (rows.length === 0) {
    const empty = element("p", "muted roadmap-empty",
      "Every project is filtered out. Switch a tier or a status back on above "
      + "— or clear the track filter under the grid — to see them.");
    host.appendChild(empty);
  }
  host.appendChild(roadmapFooter(projects));
}

// One row per root track, in the legend's order, holding only the projects the
// filters left. A track with nothing drawn gets no row -- the same stance the
// graph takes when a wedge empties.
function roadmapRows(projects) {
  const grouped = new Map();
  for (const project of projects) {
    const key = trackRoot(project);
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(project);
  }
  return [...grouped.entries()]
    .sort(([a], [b]) => (a || "￿").localeCompare(b || "￿"))
    .map(([key, held]) => ({ key, projects: held }));
}

function roadmapRowName(row, palette, last) {
  const cell = element("div", "roadmap-row-name" + (last ? " is-last" : ""));
  const rail = element("div", "track-rail");
  rail.style.background = palette.get(row.key) || "var(--faint)";

  const text = element("div", "roadmap-row-text");
  text.appendChild(element("div", "roadmap-row-title", row.key || "Untracked"));
  const subtracks = new Set(
    row.projects.map((project) => trackPath(project.track)[1]).filter(Boolean));
  text.appendChild(element("div", "roadmap-row-sub",
    `${row.projects.length} drawn`
    + (subtracks.size ? ` · ${subtracks.size} subtrack${subtracks.size > 1 ? "s" : ""}`
      : "")));

  cell.append(rail, text);
  return cell;
}

function roadmapCell(row, column, marks, last) {
  const undated = column.period === UNDATED_COLUMN;
  const cell = element("div", "roadmap-cell"
    + (undated ? " is-undated" : "")
    + (column.period === quarterOfToday() ? " is-now" : "")
    + (last ? " is-last" : ""));

  const held = row.projects.filter(
    (project) => projectColumns(project).includes(column.period));
  for (const project of held) cell.appendChild(roadmapChip(project, column));

  // Checkpoints belong to a project, so they are drawn under the row that holds
  // that project rather than once per column.
  const ids = new Set(row.projects.map((project) => project.id));
  const own = (marks[column.period] || []).filter(
    (item) => ids.has(item.project_id));
  if (own.length) cell.appendChild(roadmapMarks(own));

  if (!held.length && !own.length) {
    cell.appendChild(element("span", "roadmap-cell-empty", "—"));
  }
  return cell;
}

function roadmapChip(project, column) {
  // A project that started in an earlier column is drawn again as a tail, so a
  // quarter says everything running in it rather than only what began in it.
  const first = projectColumns(project)[0];
  const tail = column.period !== UNDATED_COLUMN && column.period !== first;

  const chip = element("button", "roadmap-chip" + (tail ? " is-tail" : ""));
  chip.type = "button";
  // The picker's own dot, class and all -- one colour table across the sidebar,
  // the swimlanes and this grid.
  chip.appendChild(projectDot(project));

  const body = element("div", "roadmap-chip-body");
  body.appendChild(element("div", "roadmap-chip-name", project.name));
  body.appendChild(element("div", "roadmap-chip-meta", chipDates(project, tail)));
  const subtrack = trackPath(project.track)[1];
  // Both tags on one line, so a chip carrying either grows by one row rather
  // than two. The subtrack keeps the neutral pill it has always had and the kind
  // takes the node's indigo: they are different sorts of fact -- where the work
  // sits, and what sort of work it is -- and drawing them alike would say they
  // were the same kind of label.
  const tagText = kindTag(project.kind);
  if (subtrack || tagText) {
    const tags = element("span", "roadmap-tags");
    if (subtrack) tags.appendChild(element("span", "roadmap-subtag", subtrack));
    if (tagText) {
      const mark = element("span", "roadmap-kind", tagText);
      mark.title = kindLabel(project.kind);
      tags.appendChild(mark);
    }
    body.appendChild(tags);
  }
  chip.appendChild(body);

  if (project.tier) {
    chip.appendChild(element("span", "roadmap-tier", String(project.tier)));
  }
  chip.title = `${project.name}\n${stageWord(project)}`
    + `\n\nClick to open this project.`;
  chip.onclick = () => openProject(project.id);
  return chip;
}

function chipDates(project, tail) {
  if (!project.span_start || !project.span_end) {
    return "no dates yet";
  }
  if (tail) return `continues · ends ${shortDate(project.span_end)}`;
  const spans = (project.quarters || []).length > 1 ? " · runs on" : "";
  return `${shortDate(project.span_start)} – ${shortDate(project.span_end)}${spans}`;
}

// Reached ones collapse to a count: a quarter's open checkpoints are what it is
// still aiming at, and a list of everything already ticked buries them.
function roadmapMarks(items) {
  const box = element("div", "roadmap-marks");
  const open = items.filter((item) => !item.achieved);
  for (const item of open) {
    const line = element("div", "roadmap-mark");
    line.append(element("span", "roadmap-dia"),
      element("span", "", `${shortDate(item.target_date)} · ${item.name}`));
    box.appendChild(line);
  }
  const reached = items.length - open.length;
  if (reached) {
    const line = element("div", "roadmap-mark is-reached");
    line.append(element("span", "roadmap-dia is-reached"),
      element("span", "", `${reached} reached`));
    box.appendChild(line);
  }
  return box;
}

// What the grid is not drawing, said rather than left as a silent gap. An
// absence nobody can account for is the failure mode of a filtered view.
function roadmapFooter(drawn) {
  const foot = element("div", "roadmap-foot");
  const all = state.graph.projects;
  const hidden = all.length - drawn.length;
  const undated = drawn.filter(
    (project) => !(project.quarters || []).length).length;
  const said = [];

  if (hidden) said.push(`${hidden} project${hidden > 1 ? "s" : ""} filtered out`);
  if (undated) {
    said.push(`${undated} carrying no dates`);
  }
  if (state.graph.quarters_beyond) {
    said.push(`${state.graph.quarters_beyond} later quarter`
      + `${state.graph.quarters_beyond > 1 ? "s" : ""} not drawn`);
  }
  // Checkpoints on drawn work that name no date, so they sit in no column. The
  // same count read two ways: what the projects say they have, less what
  // arrived dated.
  const ids = new Set(drawn.map((project) => project.id));
  const dated = (state.graph.milestones || []).filter(
    (item) => ids.has(item.project_id)).length;
  const held = drawn.reduce(
    (total, project) => total + (project.milestones_total || 0), 0);
  if (held > dated) {
    said.push(`${held - dated} checkpoint${held - dated > 1 ? "s" : ""} `
      + "with no target date");
  }

  foot.appendChild(element("span", "", said.join(" · ") || "Everything is drawn."));
  return foot;
}

function quarterHeader(column, projects, marks) {
  if (column.period === UNDATED_COLUMN) {
    const head = element("div", "roadmap-head is-undated");
    head.appendChild(element("div", "roadmap-quarter", "No date yet"));
    head.appendChild(element("div", "roadmap-goal-empty is-quiet",
      "Committed work with nowhere honest to sit on a calendar. Carries no "
      + "goal of its own."));
    const held = projects.filter(
      (project) => !(project.quarters || []).length).length;
    head.appendChild(element("div", "roadmap-count",
      `${held} project${held === 1 ? "" : "s"}`));
    return head;
  }

  const now = column.period === quarterOfToday();
  const head = element("div", "roadmap-head" + (now ? " is-now" : ""));
  const name = element("div", "roadmap-quarter", column.period.replace("-", " "));
  name.appendChild(element("span", "roadmap-span",
    `${monthRange(column)}${now ? " · now" : ""}`));
  head.appendChild(name);
  head.appendChild(quarterGoal(column.period));

  const held = projects.filter(
    (project) => (project.quarters || []).includes(column.period)).length;
  const reached = marks.filter((item) => item.achieved).length;
  const counts = [`${held} project${held === 1 ? "" : "s"}`];
  if (marks.length) {
    counts.push(`${marks.length} checkpoint${marks.length === 1 ? "" : "s"}`
      + (reached ? `, ${reached} reached` : ""));
  }
  // Counts of things, never a sum of points: a per-quarter points total is the
  // points-per-day constant the capacity design rules out.
  head.appendChild(element("div", "roadmap-count", counts.join(" · ")));
  return head;
}

// What the quarter is for, and how anyone will know it happened. The only
// stored thing on this view and the only write it has -- everything else in the
// grid is derived from dates that already exist.
//
// A quarter nobody has written a goal on is an absent row, not a blank one, so
// the empty state is a button rather than two empty fields: one state on screen
// instead of two that look the same.
function quarterGoal(period) {
  const written = (state.graph.quarter_goals || {})[period];
  if (state.roadmapEditing === period) return quarterGoalForm(period, written);

  if (!written || (!written.goal && !written.target)) {
    const invite = element("button", "roadmap-goal-empty",
      "No goal written for this quarter");
    invite.type = "button";
    invite.title = "Write what this quarter is for.";
    invite.onclick = () => {
      state.roadmapEditing = period;
      renderRoadmap();
    };
    return invite;
  }

  const box = element("div", "roadmap-goal");
  const open = element("button", "roadmap-goal-open");
  open.type = "button";
  open.title = "Edit this quarter's goal.";
  open.append(element("div", "roadmap-goal-cap", "Goal"),
    element("div", "roadmap-goal-text", written.goal || "—"));
  if (written.target) {
    open.append(element("div", "roadmap-goal-cap", "Target"),
      element("div", "roadmap-goal-target", written.target));
  }
  open.onclick = () => {
    state.roadmapEditing = period;
    renderRoadmap();
  };
  box.appendChild(open);

  // The tick is a write somebody presses, never something the work below
  // derives -- the same decision `milestone.achieved` carries. A quarter can
  // close with its goal unmet, and should be able to.
  const tick = element("label", "roadmap-goal-tick"
    + (written.achieved ? " is-on" : ""));
  const flag = element("input");
  flag.type = "checkbox";
  flag.checked = !!written.achieved;
  flag.onchange = () => writeQuarterGoal(period, { achieved: flag.checked });
  tick.append(flag, element("span", "", written.achieved
    ? "Achieved" : "Not yet achieved"));
  box.appendChild(tick);
  return box;
}

// The open form, seeded from what is being typed rather than from the stored
// row. **This grid re-renders on somebody else's write** -- a phase edit two
// tabs away bumps the roadmap revision and `loadGraph` redraws everything -- so
// a form that rebuilt from the row would throw away half a sentence for a
// change that had nothing to do with it. The draft is what survives that; it is
// a moment, like `roadmapEditing`, and nothing stores it.
function quarterGoalForm(period, written) {
  const draft = state.roadmapDraft || {};
  const form = element("div", "roadmap-goal is-editing");
  const goal = element("textarea", "roadmap-field");
  goal.rows = 2;
  goal.value = draft.goal ?? (written ? written.goal : "");
  goal.placeholder = "What this quarter is for";
  const target = element("textarea", "roadmap-field");
  target.rows = 2;
  target.value = draft.target ?? (written ? written.target : "");
  target.placeholder = "How anyone will know it happened";

  const remember = () => {
    state.roadmapDraft = { goal: goal.value, target: target.value };
  };
  goal.oninput = remember;
  target.oninput = remember;

  form.append(element("div", "roadmap-goal-cap", "Goal"), goal,
    element("div", "roadmap-goal-cap", "Target"), target);

  const row = element("div", "roadmap-goal-actions");
  const note = element("div", "roadmap-goal-note");
  const save = element("button", "primary", "Save");
  save.type = "button";
  save.onclick = () => writeQuarterGoal(period, {
    goal: goal.value.trim(),
    target: target.value.trim(),
    // What was on screen when the form opened, so a second person saving over
    // it is a 409 naming the field rather than a silent overwrite.
    expect: written ? { goal: written.goal, target: written.target } : undefined,
  }, note);
  const cancel = element("button", "", "Cancel");
  cancel.type = "button";
  cancel.onclick = () => closeQuarterGoal();
  row.append(save, cancel);

  if (written) {
    const clear = element("button", "roadmap-goal-clear", "Clear");
    clear.type = "button";
    clear.title = "Leave this quarter with no goal written on it.";
    clear.onclick = async () => {
      await api(`/api/quarter-goals/${period}`, { method: "DELETE" });
      closeQuarterGoal();
      await loadGraph();
    };
    row.appendChild(clear);
  }
  form.append(row, note);
  // Only on the first draw of the form: a re-render behind an open form must not
  // steal the caret back to the top field mid-sentence.
  if (!state.roadmapDraft) goal.focus();
  return form;
}

function closeQuarterGoal() {
  state.roadmapEditing = null;
  state.roadmapDraft = null;
  renderRoadmap();
}

// The write, and the only one on this view. A refusal leaves the form open over
// what was typed: the 409 exists so nothing is silently overwritten, and
// throwing the loser's text away would defeat the point of refusing.
async function writeQuarterGoal(period, fields, note) {
  try {
    await api(`/api/quarter-goals/${period}`, {
      method: "PUT",
      body: JSON.stringify(fields),
    });
  } catch (error) {
    // The form stays open over what was typed. A 409 exists so nothing is
    // silently overwritten; throwing the loser's sentence away would defeat it.
    if (note) note.textContent = error.message;
    return;
  }
  state.roadmapEditing = null;
  state.roadmapDraft = null;
  await loadGraph();
}

// "Jul – Sep" under the quarter's name. Read off the bounds the server sent
// rather than derived from the period, so the calendar is spelt out in exactly
// one place -- `validation.quarter_bounds` -- and the label cannot drift from
// the column it sits on. `shortDate` above is the app's one day formatter and
// this is the only thing here that is not it.
function monthRange(column) {
  const month = (iso) => MONTH_SHORT[parseDate(iso).getMonth()];
  return `${month(column.start)} – ${month(column.end)}`;
}

function quarterOfToday() {
  const now = new Date();
  return `${now.getFullYear()}-Q${Math.floor(now.getMonth() / 3) + 1}`;
}

// --- future directions ------------------------------------------------------

// The Project tab spells these two out in its HTML; the map builds a pair per
// idea row, so they live here instead. Same order and same sentence, with
// "idea" for "project" only because every row on this list is one -- the link
// written is the ordinary project-to-project dependency, not a second kind.
const LINK_DIRECTIONS = [
  ["incoming", "must finish before this idea"],
  ["outgoing", "cannot start until this idea finishes"],
];

// Options for the far end of a link. `exclude` drops the idea itself -- a
// project cannot depend on itself, and offering it would only earn a 409.
// `blank` is the "no link" row the capture field needs and a row's form does
// not: capturing an idea is complete without a link, pressing Link is not.
function fillLinkOptions(select, exclude, blank) {
  const previous = select.value;
  select.innerHTML = "";
  if (blank) {
    const none = element("option", null, blank);
    none.value = "";
    select.appendChild(none);
  }
  for (const project of state.graph.projects.filter((p) => p.id !== exclude)) {
    const option = element("option", null,
      project.stage === "idea" ? `${IDEA_BADGE} ${project.name}` : project.name);
    option.value = project.id;
    select.appendChild(option);
  }
  select.value = previous;
  // The project that was selected may have just been deleted or promoted, and a
  // select holding a value none of its options carries renders blank.
  if (select.selectedIndex < 0) select.selectedIndex = 0;
}

function directionSelect() {
  const select = element("select");
  for (const [value, label] of LINK_DIRECTIONS) {
    const option = element("option", null, label);
    option.value = value;
    select.appendChild(option);
  }
  return select;
}

// One link, oriented the way the Project tab orients it: "incoming" reads as
// the other project must finish before this one starts.
function linkProjects(subjectId, otherId, direction) {
  const incoming = direction === "incoming";
  return api("/api/dependencies", {
    method: "POST",
    body: JSON.stringify({
      predecessor_project_id: incoming ? otherId : subjectId,
      successor_project_id: incoming ? subjectId : otherId,
    }),
  });
}

// Both ends in the project view's vocabulary -- "← waits on X", "→ Y waits on
// this". Read straight off the graph payload, which already carries every link
// with its names resolved for the hover highlight, so the column costs no fetch.
function linkChips(idea, links) {
  const box = element("span", "direction-links");
  for (const dep of links) {
    const outgoing = dep.predecessor_project_id === idea.id;
    const incoming = dep.successor_project_id === idea.id;
    if (!outgoing && !incoming) continue;

    const chip = element("span", "link-chip",
      outgoing ? `→ ${dep.successor_name}` : `← ${dep.predecessor_name}`);
    chip.title = outgoing
      ? `${dep.successor_name} waits on this idea`
      : `This idea waits on ${dep.predecessor_name}`;

    const unlink = element("button", "link-unlink", "✕");
    unlink.title = "Remove this link";
    unlink.onclick = async () => {
      await api(`/api/dependencies/${dep.id}`, { method: "DELETE" });
      await loadGraph();
    };
    chip.appendChild(unlink);
    box.appendChild(chip);
  }
  return box;
}

// Hidden until asked for: ten ideas each showing a pair of selects would bury
// the list they hang off. Every write re-renders the list, so the form folds
// itself away again once the link lands.
function linkForm(idea) {
  const form = element("div", "direction-link-form");
  form.hidden = true;

  const other = element("select");
  fillLinkOptions(other, idea.id, null);
  if (other.options.length === 0) {
    form.appendChild(element("p", "muted", "Nothing else to link to yet."));
    return form;
  }

  const direction = directionSelect();
  const error = element("p", "error");
  error.hidden = true;

  const submit = element("button", null, "Link");
  submit.onclick = async () => {
    error.hidden = true;
    const otherId = Number(other.value);
    if (!otherId) return;
    try {
      await linkProjects(idea.id, otherId, direction.value);
      await loadGraph();
    } catch (failure) {
      // V3 rejections land here: the edit is refused, nothing was written.
      error.textContent = failure.message;
      error.hidden = false;
    }
  };

  form.append(other, direction, submit, error);
  return form;
}

function renderDirections() {
  const list = $("direction-list");
  const ideas = state.graph.projects.filter((project) => project.stage === "idea");
  const links = state.graph.dependencies || [];
  $("direction-count").textContent = ideas.length;
  list.innerHTML = "";
  // Refilled whether or not an idea exists yet: the first one captured can be
  // linked to real work on the way in.
  fillLinkOptions($("new-direction-dep"), null, "No link");
  // A refill can drop the project that was picked -- setting a select's value in
  // script fires no `change`, so the direction is re-synced by hand.
  $("new-direction-direction").disabled = !$("new-direction-dep").value;

  if (ideas.length === 0) {
    list.appendChild(element("li", "muted", "No future directions captured yet."));
    return;
  }

  for (const idea of ideas) {
    const item = element("li");
    item.appendChild(element("span", "direction-name", idea.name));
    if (idea.track) item.appendChild(element("span", "muted", idea.track));
    item.appendChild(linkChips(idea, links));

    const form = linkForm(idea);
    // Ghost, so the row reads as an idea with one action on it: promoting is what
    // this list is for, and three buttons of equal weight said otherwise.
    const link = element("button", "btn-ghost", "Link…");
    link.title = "Tie this idea to another project without opening it";
    link.onclick = () => { form.hidden = !form.hidden; };

    const promote = element("button", null, "Promote to project");
    promote.title = "Commit to this, keeping everything already written against it";
    promote.onclick = async () => {
      // 'planned' is what committing writes now. Where it lands on the ladder
      // is worked out from the plan -- an idea with no phases becomes
      // `planning`, one already dated becomes `dated` or `active`.
      try {
        await api(`/api/projects/${idea.id}`, {
          method: "PUT",
          body: JSON.stringify({ stage: "planned", expect: { stage: idea.stage } }),
        });
      } catch (failure) {
        reportStaleWrite(failure);
      }
      await loadProjects();
    };

    const remove = element("button", "btn-ghost", "✕");
    remove.title = "Delete this direction";
    remove.onclick = () => deferDelete("project", idea.id, `/api/projects/${idea.id}`,
      `Deleted the direction "${idea.name}"`, loadProjects);

    item.append(link, promote, remove, form);
    list.appendChild(item);
  }
}

// --- track picker -----------------------------------------------------------

// The Track field is the only door into the taxonomy the map draws, and the
// grouping key is the raw string: "Source expansion" and "Source Expansion" are
// two rings, not one. So the field offers back what has already been typed,
// nested the way `trackPath` reads it, and normalises spacing on the way in.
// It stays a text input -- a track nobody has used yet needs no ceremony, it is
// simply typed, and it starts existing when the project is saved.
//
// Hand-rolled because a <datalist> cannot nest, count or offer a create row:
// the browser draws that popup and exposes none of it. Here to stop bad data
// rather than to look nicer -- `ownerPicker` borrows its panel for the other job.
const trackPickers = [];

// Any depth, because that is what `trackPath` reads and what the map draws.
// Counts are projects sitting on that exact value, so a level's own count and
// its children's counts are separate numbers that sum to its weight.
//
// Unlike `mapGroups` this does *not* fold at MAX_DRAWN_DEPTH: the ceiling is
// the renderer's, and a field that refused to offer back a value already in the
// dataset would be the picker inventing a rule the data does not have.
function trackTree(projects, pathOf = (project) => trackPath(project.track)) {
  const root = { name: null, path: [], count: 0, children: new Map() };
  for (const project of projects) {
    const path = pathOf(project);
    if (!path.length) continue;
    let at = root;
    path.forEach((name, index) => {
      if (!at.children.has(name)) {
        at.children.set(name, {
          name, path: path.slice(0, index + 1), count: 0, children: new Map(),
        });
      }
      at = at.children.get(name);
    });
    at.count += 1;
  }

  const settle = (at) => ({
    ...at,
    value: at.path.join(` ${SUBTRACK_SEPARATOR} `),
    kids: [...at.children.values()]
      .map(settle)
      .sort((a, b) => a.name.localeCompare(b.name)),
  });
  return settle(root).kids;
}

// Walk every level of the tree, parents before their children.
function eachLevel(tree, visit, depth = 1) {
  for (const node of tree) {
    visit(node, depth);
    eachLevel(node.kids, visit, depth + 1);
  }
}

const findLevel = (tree, path) => {
  let at = { kids: tree };
  for (const name of path) {
    at = at.kids.find((kid) => kid.name.toLowerCase() === name.toLowerCase());
    if (!at) return null;
  }
  return at.kids ? at : null;
};

// "Mobile /Offline" and "Mobile/ Offline" are one track, at any depth.
// Everything the picker commits goes through here, for the same reason the tree
// is built through `trackPath`: one spelling per ring.
const canonicalTrack = (raw) =>
  trackPath(raw).join(` ${SUBTRACK_SEPARATOR} `);

// The same picker, flat, for Kind (amendment 14). A kind does not nest, so a
// slash is dropped rather than read as a level; it is lower-cased because the
// grouping key is the raw string and "Ops" beside "ops" would be two kinds --
// `main.clean_kind` does the same on the way in. The six baseline kinds are
// offered at a count of zero when nothing uses them, which is what keeps them
// the baseline rather than whatever happens to be in the data today.
const canonicalKind = (raw) =>
  String(raw || "").replace(/\//g, " ").split(/\s+/).filter(Boolean)
    .join(" ").toLowerCase();
const KIND_PICKER = {
  noun: "kind",
  canonical: canonicalKind,
  tree(projects) {
    const counts = new Map(KIND_ORDER.filter(Boolean).map((kind) => [kind, 0]));
    for (const project of projects) {
      if (project.kind) counts.set(project.kind, (counts.get(project.kind) || 0) + 1);
    }
    return kindsInUse(projects).filter(Boolean).map((kind) => ({
      name: kind, path: [kind], value: kind, count: counts.get(kind) || 0, kids: [],
    }));
  },
};
const TRACK_PICKER = {
  noun: "track",
  canonical: canonicalTrack,
  tree: (projects) => trackTree(projects),
};

function trackPicker(input, spec = TRACK_PICKER) {
  const canonicalTrack = spec.canonical;
  const root = input.parentElement;
  const panel = element("div", "track-panel");
  const crumb = element("div", "track-crumb");
  const rowsBox = element("div", "track-rows");
  const foot = element("div", "track-foot");
  rowsBox.setAttribute("role", "listbox");
  rowsBox.setAttribute("aria-label", spec === TRACK_PICKER ? "Tracks" : "Kinds");
  panel.append(crumb, rowsBox, foot);
  root.appendChild(panel);
  root.dataset.open = "false";
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-autocomplete", "list");
  input.autocomplete = "off";
  input.spellcheck = false;

  let tree = [];
  let rows = [];
  let active = 0;
  // Opening a field that already holds a track shows the whole tree with that
  // track highlighted, rather than filtering the list down to the one value
  // already in the box -- otherwise you could never browse from a project that
  // has a track, which is most of them. Typing anything turns it back into a
  // filter.
  let browsing = false;

  const matches = (text, term) =>
    !term || text.toLowerCase().includes(term.toLowerCase());

  const everyValue = () => {
    const out = [];
    eachLevel(tree, (node) => out.push(node.value));
    return out;
  };

  // What the field is asking for right now: the levels already committed --
  // every complete segment -- and the partial name being typed after the last
  // slash. Splitting on the *last* separator rather than the first is what lets
  // the field be "inside" a path of any depth; the first-slash version could
  // only ever be inside a top-level track.
  function parseQuery(value) {
    // A kind does not nest, so a slash in one is only a character.
    if (spec !== TRACK_PICKER) return { scope: null, term: value.trim() };
    const cut = value.lastIndexOf(SUBTRACK_SEPARATOR);
    if (cut === -1) return { scope: null, term: value.trim() };
    return {
      scope: trackPath(value.slice(0, cut)),
      term: value.slice(cut + 1).trim(),
    };
  }

  const rowFor = (node, depth, match) => ({
    kind: depth === 1 ? "track" : "sub", depth, label: node.name, match,
    value: node.value, count: node.count, kids: node.kids.length,
  });

  function buildRows() {
    const raw = browsing ? "" : input.value;
    const { scope, term } = parseQuery(raw);
    const out = [];

    if (scope === null || scope.length === 0) {
      crumb.hidden = true;
      // A level stays visible when only something below it matches, so the
      // parent you are aiming at never disappears from under the thing you
      // typed. Recursive now, so that holds however deep the match is.
      const deepHit = (node) =>
        matches(node.name, term) || node.kids.some(deepHit);

      const emit = (node, depth, all) => {
        const hit = matches(node.name, term);
        out.push(rowFor(node, depth, all && !hit ? "" : term));
        for (const kid of node.kids) {
          if (all || hit) emit(kid, depth + 1, true);
          else if (deepHit(kid)) emit(kid, depth + 1, false);
        }
      };
      for (const node of tree) if (deepHit(node)) emit(node, 1, false);
    } else {
      const parent = findLevel(tree, scope);
      crumb.hidden = false;
      crumb.textContent = "";
      crumb.append(element("span", null, "inside"),
        element("em", null, parent
          ? parent.value
          : scope.join(` ${SUBTRACK_SEPARATOR} `) || "…"));
      for (const kid of parent ? parent.kids : []) {
        if (!matches(kid.name, term)) continue;
        out.push(rowFor(kid, 2, term));
      }
    }

    // A create row only when the text is genuinely new. Text that matches an
    // existing value in a different case offers the existing spelling instead:
    // two spellings of one track would draw two rings.
    const typed = canonicalTrack(raw);
    if (typed) {
      const existing = everyValue()
        .find((value) => value.toLowerCase() === typed.toLowerCase());
      if (!existing) {
        out.push({
          kind: "create", label: typed, value: typed,
          tag: spec !== TRACK_PICKER ? `new ${spec.noun}`
            : trackPath(typed).length > 1 ? "new subtrack" : "new track",
        });
      } else if (existing !== typed) {
        const row = out.find((candidate) => candidate.value === existing);
        if (row) row.tag = "same, different case";
      }
    }
    return out;
  }

  // The matched run is emboldened the way a browser does it, so you can see
  // which part of a name your typing caught.
  function labelFor(row) {
    const label = element("span", "track-label");
    if (row.kind === "create") {
      label.append(document.createTextNode("Use "),
        element("b", null, row.label));
      return label;
    }
    const at = row.match ? row.label.toLowerCase().indexOf(row.match.toLowerCase()) : -1;
    if (at === -1) {
      label.textContent = row.label;
      return label;
    }
    label.append(
      document.createTextNode(row.label.slice(0, at)),
      element("b", null, row.label.slice(at, at + row.match.length)),
      document.createTextNode(row.label.slice(at + row.match.length)));
    return label;
  }

  function paint() {
    rows = buildRows();
    active = Math.min(Math.max(active, 0), Math.max(rows.length - 1, 0));
    rowsBox.textContent = "";

    if (rows.length === 0) {
      rowsBox.appendChild(element("div", "track-empty", "nothing yet — keep typing"));
    }
    rows.forEach((row, index) => {
      const option = element("div", `track-opt track-${row.kind}`);
      // Indent by depth. Level 2 keeps the 25px `.track-sub` already carries,
      // so a two-level tree looks exactly as it did; deeper levels step in from
      // there rather than all sharing one indent and reading as siblings.
      if (row.depth > 2) option.style.paddingLeft = `${25 + (row.depth - 2) * 14}px`;
      option.id = `${input.id}-opt-${index}`;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(index === active));
      option.dataset.active = String(index === active);
      option.appendChild(labelFor(row));
      if (row.tag) option.appendChild(element("span", "track-tag", row.tag));
      if (row.count !== undefined) {
        option.appendChild(element("span", "track-count", row.count));
      }
      // mousedown, not click: the default would blur the input first and close
      // the panel out from under the pointer.
      option.onmousedown = (event) => {
        event.preventDefault();
        commit(row.value);
      };
      option.onmouseenter = () => {
        active = index;
        for (const other of rowsBox.children) other.dataset.active = "false";
        option.dataset.active = "true";
        input.setAttribute("aria-activedescendant", option.id);
      };
      rowsBox.appendChild(option);
    });

    const current = rows[active];
    if (current) {
      input.setAttribute("aria-activedescendant", `${input.id}-opt-${active}`);
      $(`${input.id}-opt-${active}`).scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }

    // The hint offers the key the highlighted row can actually use: a level
    // with anything under it can be opened, anything else can only be taken.
    // No longer restricted to the top level -- the tree nests as far as the
    // slashes do, so a subtrack with children opens exactly like a track.
    foot.textContent = "";
    const openable = Boolean(current && current.kids);
    if (openable) {
      foot.append(
        element("b", null, "/"), element("span", null, "opens this track"),
        element("span", null, "·"),
        element("b", null, "Enter"), element("span", null, "takes it as-is"));
    } else {
      foot.append(
        element("b", null, "Enter"), element("span", null, "commits"),
        element("span", null, "·"),
        element("span", null, "anything you type is allowed"));
    }
  }

  const committed = () => {
    const typed = canonicalTrack(input.value);
    return typed && everyValue().some((value) => value.toLowerCase() === typed.toLowerCase())
      ? typed : "";
  };

  function show(browse) {
    browsing = browse;
    root.dataset.open = "true";
    input.setAttribute("aria-expanded", "true");
    if (browsing) {
      // Built early only to point `active` at the row the field already holds.
      rows = buildRows();
      const at = rows.findIndex((row) =>
        row.value.toLowerCase() === input.value.trim().toLowerCase());
      active = at === -1 ? 0 : at;
    }
    paint();
  }

  // Clicking or arrowing in browses; typing filters.
  const open = () => show(Boolean(committed()));

  function close() {
    root.dataset.open = "false";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  // Committing fires `change` itself rather than waiting for blur: the field's
  // existing onchange is what saves the project, and picking a row would
  // otherwise appear to do nothing until you clicked elsewhere.
  function commit(value) {
    input.value = canonicalTrack(value);
    close();
    input.dispatchEvent(new Event("change"));
  }

  // A slash on a highlighted level means "go inside it", the way a path field
  // completes a directory -- at any depth now, not just on a top-level track.
  // Anywhere else a slash is just a slash, which is how a level nobody has
  // typed yet gets created.
  function drillInto(row) {
    if (!row || !row.kids) return false;
    input.value = `${row.value} ${SUBTRACK_SEPARATOR} `;
    active = 0;
    show(false);
    return true;
  }

  input.onclick = open;
  input.oninput = () => {
    active = 0;
    show(false);
  };
  input.onblur = close;

  input.onkeydown = (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (root.dataset.open !== "true") return open();
      if (rows.length === 0) return;
      active = (active + (event.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length;
      paint();
      return;
    }
    if (event.key === "Enter" && root.dataset.open === "true") {
      event.preventDefault();
      commit(rows[active] ? rows[active].value : input.value);
      return;
    }
    // No longer gated on the field holding no slash: that guard was the two-
    // level ceiling, and it is the one the request was actually about.
    if (event.key === SUBTRACK_SEPARATOR) {
      if (root.dataset.open === "true" && drillInto(rows[active])) event.preventDefault();
      return;
    }
    // One key to undo a wrong turn: backspacing off a trailing slash pops out
    // one level rather than nibbling the last letter of the name before it.
    if (event.key === "Backspace" && /\s*\/\s*$/.test(input.value)) {
      event.preventDefault();
      input.value = canonicalTrack(input.value);
      active = 0;
      open();
      return;
    }
    if (event.key === "Escape" && root.dataset.open === "true") {
      event.preventDefault();
      close();
    }
  };

  // Dragging the panel's scrollbar would otherwise blur the input and close it.
  panel.onmousedown = (event) => event.preventDefault();

  return {
    refresh(projects) {
      tree = spec.tree(projects);
      if (root.dataset.open === "true") paint();
    },
  };
}

function refreshTrackPickers() {
  for (const picker of trackPickers) picker.refresh(state.projects);
}

// --- owner picker -------------------------------------------------------------
//
// The Owner field's panel: the directory with initials and handles, the current
// owner ticked. The second hand-rolled control, and unlike the track picker it
// is here to read better rather than to stop bad data -- a <datalist> popup is
// the browser's, so it could show neither. It borrows that picker's panel, rows
// and key hints so the two read as one family.
//
// Still a text box: a name typed by hand is as valid as one picked (amendment
// 10), so the panel offers it back as a row and a blur keeps it.
let ownerPickerControl = null;

const ownerInitials = (name) => {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  const letters = words.length > 1
    ? words[0][0] + words[words.length - 1][0]
    : words[0].slice(0, 2);
  return letters.toUpperCase();
};

function ownerPicker(input) {
  const root = input.parentElement;
  const chip = element("span", "owner-chip");
  chip.setAttribute("aria-hidden", "true");
  const panel = element("div", "track-panel owner-panel");
  const head = element("div", "owner-head");
  const rowsBox = element("div", "track-rows");
  const foot = element("div", "track-foot");
  rowsBox.setAttribute("role", "listbox");
  rowsBox.setAttribute("aria-label", "People");
  foot.append(
    element("b", null, "↑↓"), element("span", null, "move"), element("span", null, "·"),
    element("b", null, "Enter"), element("span", null, "picks"), element("span", null, "·"),
    element("b", null, "Esc"), element("span", null, "closes"));
  panel.append(head, rowsBox, foot);
  root.prepend(chip);
  root.appendChild(panel);
  root.dataset.open = "false";
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("aria-autocomplete", "list");
  input.spellcheck = false;

  let people = [];
  let rows = [];
  let active = 0;
  // Opening shows everybody with the owner highlighted; typing filters.
  let browsing = false;
  // What the field held when the panel opened, which Esc puts back.
  let before = "";

  const known = (text) => {
    const wanted = text.trim().toLowerCase();
    return people.find((person) => person.name.toLowerCase() === wanted);
  };

  function paintChip() {
    const value = input.value.trim();
    const person = known(value);
    chip.textContent = value ? ownerInitials(person ? person.name : value) : "";
    chip.dataset.known = String(Boolean(person));
    root.dataset.filled = String(Boolean(value));
  }

  function buildRows() {
    const term = browsing ? "" : input.value.trim();
    const low = term.toLowerCase();
    const out = [];
    for (const person of people) {
      const at = low ? person.name.toLowerCase().indexOf(low) : -1;
      if (low && at === -1 && !person.handle.toLowerCase().includes(low)) continue;
      out.push({
        kind: "person", value: person.name, person, at, length: term.length,
        current: person.name.toLowerCase() === before.trim().toLowerCase(),
      });
    }
    if (term && !known(term)) out.push({ kind: "create", value: term });
    if (before.trim()) out.push({ kind: "clear", value: "" });
    return out;
  }

  function personRow(row) {
    const avatar = element("span", "owner-avatar", ownerInitials(row.person.name));
    avatar.dataset.current = String(row.current);
    const name = element("span", "owner-name");
    if (row.at === -1) {
      name.textContent = row.person.name;
    } else {
      const text = row.person.name;
      name.append(
        document.createTextNode(text.slice(0, row.at)),
        element("b", null, text.slice(row.at, row.at + row.length)),
        document.createTextNode(text.slice(row.at + row.length)));
    }
    const words = element("span", "owner-words");
    words.append(name, element("span", "owner-handle", `@${row.person.handle}`));
    const parts = [avatar, words];
    if (row.current) parts.push(element("span", "owner-check", "✓"));
    return parts;
  }

  function paint() {
    rows = buildRows();
    active = Math.min(Math.max(active, 0), Math.max(rows.length - 1, 0));

    const shown = rows.filter((row) => row.kind === "person").length;
    head.textContent = "";
    head.append(element("span", null, "Directory"),
      element("span", "owner-head-count", browsing || shown === people.length
        ? `${people.length} ${people.length === 1 ? "person" : "people"}`
        : `${shown} of ${people.length}`));

    rowsBox.textContent = "";
    if (!people.length && !input.value.trim()) {
      rowsBox.appendChild(element("div", "track-empty",
        "nobody in the directory yet — type any name"));
    }
    rows.forEach((row, index) => {
      const option = element("div", `track-opt owner-opt owner-${row.kind}`);
      if (row.kind === "create") option.classList.add("track-create");
      option.id = `${input.id}-opt-${index}`;
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(index === active));
      option.dataset.active = String(index === active);
      if (row.kind === "person") {
        option.append(...personRow(row));
      } else if (row.kind === "create") {
        const label = element("span", "track-label");
        label.append(document.createTextNode("Use "), element("b", null, row.value));
        option.append(label, element("span", "track-tag", "not in directory"));
      } else {
        option.append(element("span", "track-label", "Clear owner"));
      }
      // mousedown, not click, for the track picker's reason: a click blurs first.
      option.onmousedown = (event) => {
        event.preventDefault();
        commit(row.value);
      };
      option.onmouseenter = () => {
        active = index;
        for (const other of rowsBox.children) other.dataset.active = "false";
        option.dataset.active = "true";
        input.setAttribute("aria-activedescendant", option.id);
      };
      rowsBox.appendChild(option);
    });

    if (rows[active]) {
      input.setAttribute("aria-activedescendant", `${input.id}-opt-${active}`);
      $(`${input.id}-opt-${active}`).scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }

  function show(browse) {
    if (root.dataset.open !== "true") before = input.value;
    browsing = browse;
    root.dataset.open = "true";
    input.setAttribute("aria-expanded", "true");
    if (browsing) {
      rows = buildRows();
      const at = rows.findIndex((row) => row.kind === "person" && row.current);
      active = at === -1 ? 0 : at;
    }
    paint();
  }

  function close() {
    root.dataset.open = "false";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  // Fires `change` itself, as the track picker does, because the field's
  // onchange is what saves the project. Only when something actually changed:
  // re-picking the owner already there would write a version row for nothing.
  function commit(value) {
    input.value = value;
    close();
    paintChip();
    if (value !== before) input.dispatchEvent(new Event("change"));
  }

  input.onclick = () => {
    if (root.dataset.open !== "true") show(true);
  };
  input.oninput = () => {
    active = 0;
    paintChip();
    show(false);
  };
  input.onblur = close;

  input.onkeydown = (event) => {
    const open = root.dataset.open === "true";
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) return show(true);
      if (rows.length === 0) return;
      active = (active + (event.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length;
      paint();
      return;
    }
    if (event.key === "Enter" && open) {
      event.preventDefault();
      commit(rows[active] ? rows[active].value : input.value.trim());
      return;
    }
    if (event.key === "Escape" && open) {
      event.preventDefault();
      input.value = before;
      close();
      paintChip();
    }
  };

  panel.onmousedown = (event) => event.preventDefault();

  return {
    refresh(directory) {
      people = directory.map((person) => ({
        name: person.display_name || person.handle,
        handle: person.handle,
      }));
      paintChip();
      if (root.dataset.open === "true") paint();
    },
  };
}

// --- track editor -----------------------------------------------------------
//
// Two edits to the shape of the tree the map draws: insert a level above an
// existing one, or take one out. Neither is an edit to a record -- a level is
// only the strings the projects under it spell, so both are a rewrite of
// `project.track` on that subtree, and `POST /api/tracks/{insert,remove}` does
// the whole set in one transaction. Everything on either surface re-derives from
// those strings on the next read, so there is nothing here to keep in step.
//
// **Insert is above, never below.** A level nothing names cannot be drawn, so
// there is no such thing as an empty new group waiting to be filled: the level
// arrives already holding the subtree it was pointed at. Grouping a second
// branch under the same name is a second insert, and the two stay two rings --
// a project carries one path, so the map is a tree and a level cannot have two
// parents.
//
// It is a panel under the canvas rather than buttons on the nodes: a map node is
// deliberately not focusable (see `wireTrackFocus`), and hanging two controls
// off every level would add a pair of tab stops per track and put hit targets
// inside a layout that is already collision-swept.

// Which row has its form open, as `{ value, mode }` -- the level's stored
// spelling and "insert" or "remove". Local rather than in `state`, for the
// reason the sprint drawer's toggle is: it is a form halfway through being
// filled in, not a way of looking that should survive anything.
let trackEditing = null;

// Whether `path` is `target` or sits inside it. Segment-exact, because that is
// what the map groups on -- two spellings of one name are two rings, and a
// retrack that folded them would move rows nobody pointed at.
const holdsTrack = (path, target) => target.length > 0
  && target.every((name, index) => path[index] === name);

// The same rewrite `validation.retrack` does, run here for the preview. Both
// exist on purpose: the server decides what actually moves, and the page has to
// be able to say how much *before* anyone agrees to it.
function retrackMoves(projects, target, name) {
  const cut = target.length - 1;
  const moves = [];
  for (const project of projects) {
    const path = trackPath(project.track);
    if (!holdsTrack(path, target)) continue;
    const moved = name
      ? [...path.slice(0, cut), name, ...path.slice(cut)]
      : [...path.slice(0, cut), ...path.slice(cut + 1)];
    if (moved.join(` ${SUBTRACK_SEPARATOR} `) === project.track) continue;
    moves.push({ project, to: moved });
  }
  return moves;
}

// What the rewrite costs, in the two ways it can cost something. Depth is the
// renderer's ceiling (see foldPath): a path pushed past it still stores fine and
// the map draws the project against the deepest level that fits, with a dashed
// rim saying so. No track left is the remove case, and the only one that loses
// information -- so both are counted and said out loud rather than discovered.
function retrackNote(moves, name, joins) {
  if (!moves.length) return "Nothing sits under this level.";
  const deep = moves.filter((move) => move.to.length > MAX_DRAWN_DEPTH).length;
  const bare = moves.filter((move) => move.to.length === 0).length;
  const count = `${moves.length} project${moves.length === 1 ? "" : "s"}`;
  const lead = name
    ? `${count} move under “${name}”.`
    : `${count} rise a level.`;
  const warn = [];
  // The grouping case: a level of that name is already a sibling here, so this
  // moves the subtree into it rather than drawing a second ring beside it.
  if (joins) warn.push(`“${name}” already sits here — this joins it.`);
  if (deep) {
    warn.push(`${deep} would sit past the ${MAX_DRAWN_DEPTH}th ring and be `
      + "drawn against the deepest level that fits.");
  }
  if (bare) warn.push(`${bare} would be left with no track at all.`);
  return [lead, ...warn].join(" ");
}

async function applyRetrack(target, name) {
  const path = name ? "/api/tracks/insert" : "/api/tracks/remove";
  const body = name ? { path: target, name } : { path: target, confirm: true };
  await api(path, { method: "POST", body: JSON.stringify(body) });
  trackEditing = null;
  // The graph for the map, the list for the pickers and the sidebar: one write
  // moved rows both of them read. No toast -- the map redrawing with the level
  // in it is the confirmation, and the count was on screen before the click.
  await loadGraph();
  await loadProjectList();
}

// One row per level, parents before children, each carrying its two buttons and
// -- when it is the row being edited -- the form underneath.
function renderTrackEditor() {
  const box = $("track-editor");
  if (!box) return;
  box.innerHTML = "";
  const projects = state.graph.projects || [];
  const tree = trackTree(projects);
  if (!tree.length) {
    box.appendChild(element("p", "muted",
      "No tracks yet. Write one in a project's Track field and it appears here."));
    return;
  }

  eachLevel(tree, (node, depth) => {
    const row = element("div", "track-edit-row");
    row.style.paddingLeft = `${(depth - 1) * 16}px`;
    row.appendChild(element("span", "track-edit-name", node.name));
    row.appendChild(element("span", "track-count", node.count || ""));

    const insert = element("button", "btn-ghost track-edit-act", "+ level");
    insert.type = "button";
    insert.title = `Insert a new level above “${node.name}”, bringing it and `
      + "everything under it inside the new one.";
    insert.onclick = () => {
      trackEditing = { value: node.value, mode: "insert" };
      renderTrackEditor();
    };

    const remove = element("button", "btn-ghost track-edit-act", "remove");
    remove.type = "button";
    remove.title = `Take “${node.name}” out of the tree. Whatever is under it `
      + "rises one level; no project is deleted.";
    remove.onclick = () => {
      trackEditing = { value: node.value, mode: "remove" };
      renderTrackEditor();
    };
    row.append(insert, remove);
    box.appendChild(row);

    if (!trackEditing || trackEditing.value !== node.value) return;
    box.appendChild(trackEditForm(node, projects));
  });
}

// The open row's form. Insert asks for a name and previews as you type; remove
// has nothing to ask, so it is the preview and a second click -- which is the
// whole guard, since a remove rewrites rows nobody is looking at.
function trackEditForm(node, projects) {
  const form = element("div", "track-edit-form");
  const note = element("p", "track-edit-note");
  const insertMode = trackEditing.mode === "insert";
  const cancel = element("button", "btn-ghost", "cancel");
  cancel.type = "button";
  cancel.onclick = () => {
    trackEditing = null;
    renderTrackEditor();
  };

  const go = element("button", "btn-primary",
    insertMode ? "Insert" : `Remove “${node.name}”`);
  go.type = "button";

  let input = null;
  const typed = () => canonicalTrack(input.value);

  // Whether a level of that name is already a peer of the one being wrapped.
  // Exact spelling, because two spellings are two rings on the map.
  const sibling = (name) => {
    const parent = node.path.slice(0, -1);
    const above = parent.length
      ? findLevel(trackTree(projects), parent)
      : { kids: trackTree(projects) };
    return !!above && above.kids.some((kid) => kid.name === name);
  };

  const preview = () => {
    const name = insertMode ? typed() : null;
    if (insertMode && !name) {
      note.textContent = "Name the new level.";
      go.disabled = true;
      return;
    }
    // One name, not a path: a slash here would ask for two levels at once, and
    // the server refuses it for the same reason.
    if (insertMode && trackPath(input.value).length > 1) {
      note.textContent = `A level is one name — “${SUBTRACK_SEPARATOR}” makes two.`;
      go.disabled = true;
      return;
    }
    const moves = retrackMoves(projects, node.path, name);
    note.textContent = retrackNote(moves, name, name && sibling(name));
    go.disabled = moves.length === 0;
  };

  if (insertMode) {
    input = element("input", "track-edit-input");
    input.type = "text";
    input.placeholder = `new parent of “${node.name}”`;
    input.oninput = preview;
    input.onkeydown = (event) => {
      if (event.key === "Enter" && !go.disabled) {
        event.preventDefault();
        go.onclick();
      }
      if (event.key === "Escape") {
        event.preventDefault();
        cancel.onclick();
      }
    };
    form.appendChild(input);
  } else {
    // Removing is the destructive direction, so the button wears the danger
    // colour the row menus use rather than the accent.
    go.classList.add("track-edit-danger");
  }

  go.onclick = async () => {
    go.disabled = true;
    try {
      await applyRetrack(node.path, insertMode ? typed() : null);
    } catch (error) {
      note.textContent = error.message;
      go.disabled = false;
    }
  };

  form.append(go, cancel, note);
  preview();
  if (input) requestAnimationFrame(() => input.focus());
  return form;
}

// --- issues -------------------------------------------------------------------
//
// A window onto somebody else's tracker. Everything here reads: there is no
// tick, no assignee, no state to change, and every row is a link out to the host
// because that is where an issue is answered. The one write on this tab is the
// configuration -- which repositories, and their tokens.
//
// PROMPT.md amendment 7 carries the argument. The lines that matter while
// editing this file: nothing here may store an issue, link one to a deliverable,
// or remember anything per person.

const ISSUE_PROVIDERS = [
  ["github", "GitHub"],
  ["gitlab", "GitLab"],
  ["forgejo", "Forgejo"],
];

// How old, in words, without a library and without pretending to a precision the
// host's timestamp does not have. Planning wants "a fortnight ago", not a date.
function issueAge(iso) {
  if (!iso) return "";
  const days = Math.floor((Date.now() - Date.parse(iso)) / MS_PER_DAY);
  if (!Number.isFinite(days)) return "";
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 14) return `${days} days ago`;
  if (days < 60) return `${Math.floor(days / 7)} weeks ago`;
  return `${Math.floor(days / 30)} months ago`;
}

// Asked once at boot, and it is the only Issues call that answers with the
// feature off. Everything else on this tab is behind the flag, including the tab
// itself -- a deployment without it should look like a build that never had it.
async function loadIssuesConfig() {
  let config;
  try {
    config = await api("/api/issues/config");
  } catch (_) {
    // An older server has no such route. The tab stays hidden, which is exactly
    // what a deployment without the feature should look like.
    return;
  }
  state.issues.enabled = Boolean(config.enabled);
  state.issues.repos = config.repos || [];
  $("tab-issues").hidden = !state.issues.enabled;
  $("sprint-side-issues").hidden = !state.issues.enabled;
  // How many are configured, on the button itself: an Issues tab drawing nothing
  // is either "no repositories" or "nothing open", and the two want different
  // reactions.
  const tally = $("issues-repo-tally");
  if (tally) tally.textContent = state.issues.repos.length ? String(state.issues.repos.length) : "";
}

// Eight hues, and they are **chrome rather than data**: a hue means "this label
// is that label", never anything about the plan or about how bad an issue is.
// The words are the host's and a severity ramp would be us inventing a reading
// of them, so this is the presence-badge trick, not the map's stage colours.
const ISSUE_LABEL_HUES = 8;

function issueLabelHue(label) {
  let total = 0;
  for (const character of label) total = (total + character.charCodeAt(0)) % 997;
  return total % ISSUE_LABEL_HUES;
}

async function loadIssues() {
  if (!state.issues.enabled) return;
  const status = $("issues-status");
  state.issues.loading = true;
  if (status) status.textContent = "Reading…";
  try {
    const body = await api(
      `/api/issues?state=${encodeURIComponent(state.issues.state)}`
      + `&limit=${state.issues.limit}`);
    state.issues.rows = body.issues || [];
    state.issues.counts = body.counts || [];
    state.issues.errors = body.errors || [];
  } catch (error) {
    // The whole read failed rather than one host: nothing to draw and something
    // to say, which is not the same as a repository being quiet.
    state.issues.rows = [];
    state.issues.counts = [];
    state.issues.errors = [{ repo_label: "", message: error.message }];
  } finally {
    state.issues.loading = false;
    if (status) status.textContent = "";
  }
  // A new read is a new list, so page 1: staying on page 4 of a list that just
  // got shorter shows an empty page and reads as a broken filter.
  state.issues.page = 0;
  renderIssues();
  // Its own request, and not awaited with the list: three small calls per
  // repository, and the list should draw the moment it arrives rather than
  // waiting on a count.
  loadIssueTotals();
}

// How many there are, against how many were fetched. Best-effort by design: a
// host that will not answer contributes nothing and `partial` says so, because
// "none closed" and "nobody would tell me" must not read the same.
async function loadIssueTotals() {
  if (!state.issues.enabled) return;
  try {
    state.issues.totals = await api("/api/issues/totals");
  } catch (_) {
    state.issues.totals = null;
  }
  renderIssueTotals();
}

function renderIssueTotals() {
  const host = $("issues-totals");
  if (!host) return;
  host.replaceChildren();
  const answer = state.issues.totals;
  if (!answer) return;

  for (const [label, key] of [["open", "open"], ["closed", "closed"], ["all", "all"]]) {
    const chip = element("button", "issues-total");
    chip.type = "button";
    const found = answer.totals[key];
    chip.classList.toggle("is-current", state.issues.state === key);
    chip.append(element("span", "issues-total-n", found === null ? "—" : String(found)));
    chip.append(element("span", "issues-total-label", label));
    chip.title = found === null
      ? "No host would give a count for this. The list below is still real."
      : `${found} ${label} across every repository being read. Click to show them.`;
    // The totals row doubles as the state switch: the number you just read is
    // the thing you then want listed.
    chip.onclick = () => {
      state.issues.state = key;
      $("issues-state").value = key;
      loadIssues();
    };
    host.append(chip);
  }

  const fetched = state.issues.rows.length;
  const shown = answer.totals[state.issues.state];
  if (shown !== null && shown !== undefined && fetched < shown) {
    // The one thing the reader can be wrong about, said out loud rather than
    // left for somebody to work out from a short list.
    host.append(element("span", "issues-total-note",
      `showing ${fetched} — raise “read per repository” to fetch more`));
  }
  if (answer.partial) {
    host.append(element("span", "issues-total-note",
      "one host would not give a count"));
  }
}

function issueMatches(issue, needle) {
  if (!needle) return true;
  const haystack = [
    issue.title, issue.repo_label, issue.author, `#${issue.number}`,
    ...(issue.labels || []),
  ].join(" ").toLowerCase();
  return haystack.includes(needle);
}

// One issue, as the row both surfaces draw: the Issues tab's list and the Sprint
// tab's panel. Extracted rather than copied, so the two cannot drift.
function issueRow(issue) {
  // An anchor rather than a div with a click handler: this is a link out, and
  // it should behave like one -- middle-click, copy address, open in a tab.
  const row = element("a", "issue-row");
  row.href = issue.url || "#";
  row.target = "_blank";
  row.rel = "noopener noreferrer";
  row.title = `Opens #${issue.number} on ${issue.repo_label}. Answering it happens there.`;

  const head = element("div", "issue-head");
  if (issue.state && issue.state !== "open") {
    head.append(element("span", "issue-state", issue.state));
  }
  head.append(element("span", "issue-title", issue.title));
  for (const label of issue.labels || []) {
    head.append(element("span",
      `issue-label issue-hue-${issueLabelHue(label)}`, label));
  }
  row.append(head);

  const meta = element("div", "issue-meta");
  const repo = element("span", "issue-repo", issue.repo_label);
  // The same hue the settings entry draws, so a repository is the same colour
  // wherever it appears.
  repo.classList.add(`issue-hue-${issueLabelHue(issue.repo_label)}`);
  meta.append(repo);
  if (issue.number) meta.append(element("span", "issue-number", `#${issue.number}`));
  if (issue.author) meta.append(element("span", "", issue.author));
  const age = issueAge(issue.updated_at || issue.created_at);
  if (age) meta.append(element("span", "", `updated ${age}`));
  if (issue.comments) {
    meta.append(element("span", "", `${issue.comments} comments`));
  }
  row.append(meta);
  return row;
}

function renderIssues() {
  const list = $("issues-list");
  if (!list) return;
  const needle = state.issues.filter.trim().toLowerCase();
  const matched = state.issues.rows.filter((issue) => issueMatches(issue, needle));

  const errors = $("issues-errors");
  errors.hidden = state.issues.errors.length === 0;
  errors.textContent = state.issues.errors
    .map((failure) => (failure.repo_label
      ? `${failure.repo_label}: ${failure.message}`
      : failure.message))
    .join("  ·  ");

  // Paged after filtering, not before: a filter that left three matches on page
  // four would draw nothing and read as broken.
  const size = state.issues.size;
  const pages = Math.max(1, Math.ceil(matched.length / size));
  state.issues.page = Math.min(Math.max(state.issues.page, 0), pages - 1);
  const from = state.issues.page * size;
  const rows = matched.slice(from, from + size);

  list.replaceChildren();
  $("issues-empty").hidden = matched.length > 0 || state.issues.loading;

  for (const issue of rows) list.append(issueRow(issue));

  renderIssuePager(matched.length, pages);
  renderIssueTotals();
}

function renderIssuePager(found, pages) {
  const pager = $("issues-pager");
  if (!pager) return;
  // Kept on screen even at one page: the two size controls are the reason it is
  // there, and a bar that appears only once a list is long is a control nobody
  // finds when they need it.
  pager.hidden = state.issues.rows.length === 0;
  const size = state.issues.size;
  const from = state.issues.page * size;
  $("issues-page-label").textContent = found === 0
    ? "nothing to show"
    : `${from + 1}–${Math.min(from + size, found)} of ${found}`
      + (pages > 1 ? ` · page ${state.issues.page + 1}/${pages}` : "");
  $("issues-prev").disabled = state.issues.page === 0;
  $("issues-next").disabled = state.issues.page >= pages - 1;
}

// --- the repositories, and what has changed about them ------------------------

function issueRepoDraft() {
  // Cloned rather than aliased: the panel is a draft until Save, and a cancelled
  // edit must leave the list the page reads from untouched.
  if (!state.issues.draft) {
    state.issues.draft = state.issues.repos.map((repo) => ({ ...repo, token: null }));
  }
  return state.issues.draft;
}

const issueRepoName = (repo) => (repo.label || "").trim()
  || [repo.owner, repo.repo].filter(Boolean).join("/")
  || "new repository";

// One line per repository, its fields only while it is being edited. Every
// repository's six boxes open at once was the mess this replaces.
function renderIssueRepoRows() {
  const host = $("issues-repo-rows");
  if (!host) return;
  host.replaceChildren();
  const draft = issueRepoDraft();

  const tally = $("issues-repo-tally");
  if (tally) {
    tally.textContent = state.issues.repos.length
      ? String(state.issues.repos.length) : "";
  }

  if (draft.length === 0) {
    host.append(element("p", "hint",
      "Nothing configured yet. Add one, test it, then save."));
    return;
  }

  draft.forEach((repo, index) => {
    const entry = element("div", "issue-repo-entry");
    if (state.issues.editing === index) entry.classList.add("is-editing");

    const line = element("div", "issue-repo-line");
    line.append(element("span",
      `issue-repo-dot issue-hue-${issueLabelHue(issueRepoName(repo))}`, ""));
    line.append(element("span", "issue-repo-name", issueRepoName(repo)));
    line.append(element("span", "issue-repo-host",
      (ISSUE_PROVIDERS.find(([value]) => value === repo.provider) || ["", ""])[1]));
    if (repo.enabled === false) {
      line.append(element("span", "issue-repo-off", "not read"));
    }

    const result = state.issues.tested[index];
    if (result) {
      line.append(element("span",
        `issue-repo-test ${result.ok ? "is-ok" : "is-bad"}`,
        result.ok ? `✓ ${result.open} open` : "✗ refused"));
    }

    line.append(element("span", "spacer", ""));
    const edit = element("button", "btn-ghost issue-repo-edit",
      state.issues.editing === index ? "Done" : "Edit");
    edit.type = "button";
    edit.onclick = () => {
      state.issues.editing = state.issues.editing === index ? null : index;
      renderIssueRepoRows();
    };
    line.append(edit);
    entry.append(line);

    if (state.issues.editing === index) entry.append(issueRepoFields(repo, index));
    host.append(entry);
  });
}

function issueRepoFields(repo, index) {
  const form = element("div", "issue-repo-fields");

  const providerLabel = element("label", "issue-repo-field");
  providerLabel.append(element("span", "issue-repo-field-name", "Host"));
  const provider = element("select", "issue-repo-provider");
  for (const [value, label] of ISSUE_PROVIDERS) {
    const option = element("option", "", label);
    option.value = value;
    provider.append(option);
  }
  provider.value = repo.provider || "github";
  provider.onchange = () => {
    repo.provider = provider.value;
    renderIssueRepoRows();
  };
  providerLabel.append(provider);
  form.append(providerLabel);

  const fields = [
    ["base_url", "Base URL", "https://git.example.com",
      "Blank uses the host's own cloud. Forgejo needs one."],
    ["owner", "Owner", "owner or group", "The owner, organisation or GitLab group."],
    ["repo", "Repository", "name", "The repository's own name."],
    ["label", "Shown as", "optional", "What to call it on screen. Blank uses owner/name."],
  ];
  for (const [field, name, placeholder, hint] of fields) {
    const wrap = element("label", "issue-repo-field");
    wrap.append(element("span", "issue-repo-field-name", name));
    const input = element("input", `issue-repo-${field.replace("_", "-")}`);
    input.type = "text";
    input.placeholder = placeholder;
    input.title = hint;
    input.value = repo[field] || "";
    input.oninput = () => {
      repo[field] = input.value;
      // The entry's own line is what changed, and re-rendering it while the
      // caret is in a box would take the caret with it. So only the name is
      // touched, in place.
      const line = input.closest(".issue-repo-entry").querySelector(".issue-repo-name");
      if (line) line.textContent = issueRepoName(repo);
    };
    wrap.append(input);
    form.append(wrap);
  }

  // A token box that starts empty means "leave the stored one alone" -- the
  // server reads an absent token that way, which is what lets this panel show a
  // placeholder rather than the secret. Typing replaces it; Forget clears it.
  const tokenWrap = element("label", "issue-repo-field issue-repo-field-wide");
  tokenWrap.append(element("span", "issue-repo-field-name", "Token"));
  const token = element("input", "issue-repo-token");
  token.type = "password";
  token.placeholder = repo.token_set ? "•••••• stored" : "read-only token";
  token.title = "Read-only scope is enough — nothing here ever writes to a host.";
  token.oninput = () => {
    repo.token = token.value;
    // **Tested as it is typed, not on save.** A token that is wrong is the
    // failure this panel exists to catch, and finding out after a save means the
    // list quietly reads nothing. Debounced, because every keystroke of a
    // 40-character token would be forty requests.
    scheduleIssueRepoTest(index);
  };
  tokenWrap.append(token);
  form.append(tokenWrap);

  const controls = element("div", "issue-repo-controls");
  const enabled = element("label", "issue-repo-enabled");
  const tick = element("input");
  tick.type = "checkbox";
  tick.checked = repo.enabled !== false;
  tick.title = "Unticked: kept here, not read.";
  tick.onchange = () => {
    repo.enabled = tick.checked;
    renderIssueRepoRows();
  };
  enabled.append(tick, element("span", "", "read this one"));
  controls.append(enabled);

  const test = element("button", "btn-ghost issue-repo-test-now", "Test connection");
  test.type = "button";
  test.onclick = () => testIssueRepo(index);
  controls.append(test);

  if (repo.token_set) {
    const clear = element("button", "btn-ghost", "Forget token");
    clear.type = "button";
    clear.onclick = () => {
      repo.token = "";
      repo.token_set = false;
      delete state.issues.tested[index];
      renderIssueRepoRows();
    };
    controls.append(clear);
  }

  controls.append(element("span", "spacer", ""));
  const remove = element("button", "btn-ghost issue-repo-remove", "Remove");
  remove.type = "button";
  remove.onclick = () => {
    state.issues.draft.splice(index, 1);
    state.issues.editing = null;
    state.issues.tested = {};
    renderIssueRepoRows();
  };
  controls.append(remove);
  form.append(controls);

  const said = state.issues.tested[index];
  if (said && !said.ok) {
    form.append(element("p", "error issue-repo-said", said.message));
  }
  return form;
}

// Debounced per entry: typing a token is a burst of keystrokes and each one
// would otherwise be a request to somebody else's host.
const ISSUE_TEST_AFTER_MS = 900;
let issueTestTimer = null;

function scheduleIssueRepoTest(index) {
  if (issueTestTimer) clearTimeout(issueTestTimer);
  issueTestTimer = setTimeout(() => testIssueRepo(index), ISSUE_TEST_AFTER_MS);
}

// Asks the host whether this connection works, before it is saved. Nothing about
// the attempt is stored -- not the token that was tried, not the fact of trying.
async function testIssueRepo(index) {
  const repo = (state.issues.draft || [])[index];
  if (!repo || !repo.owner || !repo.repo) return;
  state.issues.tested[index] = { ok: false, message: "Asking the host…", pending: true };
  renderIssueRepoRows();
  try {
    const answer = await api("/api/issues/test", {
      method: "POST",
      body: JSON.stringify({
        provider: repo.provider || "github",
        base_url: repo.base_url || "",
        owner: repo.owner,
        repo: repo.repo,
        label: repo.label || "",
        enabled: repo.enabled !== false,
        token: repo.token === null || repo.token === undefined ? null : repo.token,
      }),
    });
    state.issues.tested[index] = answer;
  } catch (failure) {
    state.issues.tested[index] = { ok: false, message: failure.message };
  }
  renderIssueRepoRows();
}

async function saveIssueRepos() {
  const error = $("issues-repo-error");
  error.hidden = true;
  const repos = issueRepoDraft().map((repo) => ({
    provider: repo.provider || "github",
    base_url: repo.base_url || "",
    owner: repo.owner || "",
    repo: repo.repo || "",
    label: repo.label || "",
    enabled: repo.enabled !== false,
    // null is "keep what is stored". An empty string is the deliberate clear,
    // and the two must stay distinguishable all the way to the server.
    token: repo.token === null || repo.token === undefined ? null : repo.token,
  }));
  try {
    const config = await api("/api/issues/repos", {
      method: "PUT",
      body: JSON.stringify({ repos }),
    });
    state.issues.repos = config.repos || [];
    state.issues.draft = null;
    state.issues.editing = null;
    state.issues.tested = {};
    renderIssueRepoRows();
    await loadIssueChanges();
    await loadIssues();
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }
}

async function loadIssueChanges() {
  try {
    const body = await api("/api/issues/changes");
    state.issues.changes = body.changes || [];
  } catch (_) {
    state.issues.changes = [];
  }
  renderIssueChanges();
}

function renderIssueChanges() {
  const host = $("issues-changes");
  if (!host) return;
  host.replaceChildren();
  if (state.issues.changes.length === 0) {
    host.append(element("p", "hint", "Nothing has changed here yet."));
    return;
  }
  for (const change of state.issues.changes) {
    const row = element("div", "issue-change");
    row.append(element("span", "issue-change-when", (change.at || "").slice(0, 16)));
    row.append(element("span", "issue-change-repo", change.repo_ref));
    const moved = change.old_value
      ? `${change.field}: ${change.old_value} → ${change.new_value || "—"}`
      : `${change.field}: ${change.new_value || "—"}`;
    row.append(element("span", "", moved));
    host.append(row);
  }
}

function openIssueSettings(open) {
  $("issues-settings-panel").hidden = !open;
  $("issues-settings").setAttribute("aria-expanded", String(open));
  $("issues-settings").classList.toggle("is-open", open);
  if (!open) {
    // Closing is cancelling: the draft goes, and the next open reads the saved
    // list again. Focus goes back to the button that opened it, or a keyboard is
    // left standing in a panel that is no longer there.
    state.issues.draft = null;
    state.issues.editing = null;
    state.issues.tested = {};
    if (issueTestTimer) clearTimeout(issueTestTimer);
    $("issues-settings").focus();
    return;
  }
  renderIssueRepoRows();
  loadIssueChanges();
  // The panel takes focus so Esc and Tab belong to it, and so the click-outside
  // handler has something to move away from.
  $("issues-settings-panel").focus();
}

// --- the sprint tab's issue panel ---------------------------------------------
//
// The Issues tab, beside the fortnight being planned, minus the one control that
// asks a different question: there is no Show switch here, because the planning
// question is what is *open*. Closed and all stay on the tab.
//
// The search box, the repository chips and the pager are all **drawing**: one
// request per visit to the tab, and nothing about the looking is stored. The
// panel keeps its own filter, chips and page rather than the tab's -- typing in
// the rail must not move the tab's list, and vice versa, or switching surfaces
// would lose the search you were reading.

const SPRINT_ISSUE_STATE = "open";

async function loadSprintIssues() {
  if (!state.issues.enabled) return;
  const panel = $("sprint-issues");
  if (!panel) return;
  const view = state.issues.panel;
  try {
    const body = await api(`/api/issues?state=${SPRINT_ISSUE_STATE}`
      + `&limit=${state.issues.limit}`);
    view.rows = body.issues || [];
    view.counts = body.counts || [];
    view.errors = body.errors || [];
  } catch (error) {
    view.rows = [];
    view.counts = [];
    view.errors = [{ repo_ref: "", repo_label: "", message: error.message }];
  }
  // A repository dropped from the configuration has no chip to switch back on,
  // so its ref must not go on narrowing a list nobody can see it in.
  const known = new Set(view.counts.map((row) => row.repo_ref));
  view.off = view.off.filter((ref) => known.has(ref));
  renderSprintIssues();
}

// The chrome, drawn once per load. The list and the pager are filled by
// `drawSprintIssueList`, which is also what the filter, the chips and the pager
// call -- redrawing the whole panel on a keystroke would take the search box,
// and the caret in it, out from under the typing.
function renderSprintIssues() {
  const panel = $("sprint-issues");
  if (!panel) return;
  panel.replaceChildren();
  const view = state.issues.panel;

  panel.append(sprintIssueLink());

  if (view.counts.length === 0 && view.errors.length === 0) {
    panel.append(element("p", "hint",
      "No repositories configured. The Issues tab's ⚙ is where they go."));
    return;
  }

  panel.append(element("div", "sprint-issue-rule"));
  panel.append(sprintIssueBar());
  panel.append(element("div", "sprint-issue-only",
    "Open issues only — closed and all are on the tab."));
  panel.append(sprintIssueChips());

  // What a host said, spelled out rather than left as a dash on a chip: "quiet"
  // and "unreachable" are different answers to a planning question.
  for (const row of view.errors) {
    const label = row.repo_label || row.repo_ref;
    panel.append(element("p", "sprint-issue-said",
      label ? `${label}: ${row.message}` : row.message));
  }

  panel.append(element("div", "sprint-issue-list"));
  panel.append(element("div", "sprint-issue-pager"));
  drawSprintIssueList();
}

// The way out, at the top of the panel and wearing `.btn-settings`' skin: the
// tab has the closed issues, the state switch and the repository settings, and
// this is what says so. Not `.btn-primary` -- the app's one indigo fill belongs
// to a write, and this navigates.
function sprintIssueLink() {
  const link = element("button", "sprint-issue-open");
  link.type = "button";
  link.title = "The same issues, plus closed ones, the Show switch and the repositories";

  const icon = svgElement("svg", {
    width: 15, height: 15, viewBox: "0 0 24 24", fill: "none",
    stroke: "currentColor", "stroke-width": 2,
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
  });
  icon.append(svgElement("path",
    { d: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" }));
  icon.append(svgElement("path", { d: "M15 3h6v6" }));
  icon.append(svgElement("path", { d: "M10 14 21 3" }));
  link.append(icon);

  link.append(element("span", "sprint-issue-open-label", "Open the Issues tab"));

  // One page per repository is what the counts are derived from, so this is the
  // same honest total the tab's own note explains -- and a repository that
  // refused to answer adds nothing to it rather than a nought.
  const total = state.issues.panel.counts.reduce(
    (sum, row) => (row.count === null || row.count === undefined ? sum : sum + row.count), 0);
  link.append(element("span", "sprint-issue-open-tally", String(total)));

  link.onclick = async () => {
    state.view = "issues";
    await refreshView();
  };
  return link;
}

function sprintIssueBar() {
  const view = state.issues.panel;
  const bar = element("div", "sprint-issue-bar");

  const filter = element("input", "sprint-issue-filter");
  filter.type = "search";
  filter.placeholder = "Filter…";
  filter.value = view.filter;
  filter.title = "Matches the title, the repository, a label or the author."
    + " Nothing is stored; it only narrows what is drawn.";
  filter.oninput = () => {
    view.filter = filter.value;
    // A narrower list has fewer pages, and page four of one match draws nothing.
    view.page = 0;
    drawSprintIssueList();
  };
  bar.append(filter);

  const refresh = element("button", "sprint-issue-refresh", "↻");
  refresh.type = "button";
  refresh.title = "Ask the hosts again. There is no cache — the panel holds what"
    + " the last request returned and nothing else.";
  refresh.onclick = () => loadSprintIssues();
  bar.append(refresh);
  return bar;
}

// The count line and the repository filter in one control: the number you just
// read is the thing you then switch off. Same hue the row's repository name and
// the settings entry wear, so a repository is one colour everywhere.
function sprintIssueChips() {
  const view = state.issues.panel;
  const said = new Map(view.errors.map((row) => [row.repo_ref, row.message]));
  const chips = element("div", "sprint-issue-chips");

  for (const row of view.counts) {
    const off = view.off.includes(row.repo_ref);
    const chip = element("button", `sprint-issue-chip${off ? " is-off" : " is-on"}`);
    chip.type = "button";
    chip.title = said.has(row.repo_ref)
      ? said.get(row.repo_ref)
      : (off ? `Draw ${row.repo_label} again` : `Leave ${row.repo_label} out`);

    chip.append(element("span",
      `sprint-issue-chip-dot issue-hue-${issueLabelHue(row.repo_label)}`, ""));
    chip.append(element("span", "", row.repo_label));
    const quiet = row.count === null || row.count === undefined;
    chip.append(element("span",
      `sprint-issue-chip-n${quiet ? " is-dash" : ""}`, quiet ? "—" : String(row.count)));

    chip.onclick = () => {
      view.off = off
        ? view.off.filter((ref) => ref !== row.repo_ref)
        : view.off.concat(row.repo_ref);
      view.page = 0;
      chip.classList.toggle("is-off");
      chip.classList.toggle("is-on");
      drawSprintIssueList();
    };
    chips.append(chip);
  }
  return chips;
}

function sprintIssuesShown() {
  const view = state.issues.panel;
  const needle = view.filter.trim().toLowerCase();
  const off = new Set(view.off);
  return view.rows.filter((issue) =>
    !off.has(issue.repo_ref) && issueMatches(issue, needle));
}

function drawSprintIssueList() {
  const panel = $("sprint-issues");
  const list = panel && panel.querySelector(".sprint-issue-list");
  const pager = panel && panel.querySelector(".sprint-issue-pager");
  if (!list || !pager) return;
  const view = state.issues.panel;

  const matched = sprintIssuesShown();
  const pages = Math.max(1, Math.ceil(matched.length / view.size));
  view.page = Math.min(Math.max(view.page, 0), pages - 1);
  const from = view.page * view.size;

  list.replaceChildren();
  for (const issue of matched.slice(from, from + view.size)) {
    list.append(issueRow(issue));
  }
  if (matched.length === 0) {
    list.append(element("p", "hint", view.rows.length === 0
      ? "Nothing open on the repositories that answered."
      : "Nothing here matches — the filter and the chips both narrow."));
  }

  pager.replaceChildren();
  // One page of five and no size control: the rail has room for the question,
  // and a second row of selects is what it does not have room for.
  if (matched.length === 0) return;

  const prev = element("button", "sprint-issue-page", "‹ Newer");
  prev.type = "button";
  prev.disabled = view.page === 0;
  prev.onclick = () => { view.page -= 1; drawSprintIssueList(); };
  pager.append(prev);

  pager.append(element("span", "sprint-issue-page-label",
    `${from + 1}–${Math.min(from + view.size, matched.length)} of ${matched.length}`
    + (pages > 1 ? ` · page ${view.page + 1}/${pages}` : "")));

  const next = element("button", "sprint-issue-page", "Older ›");
  next.type = "button";
  next.disabled = view.page >= pages - 1;
  next.onclick = () => { view.page += 1; drawSprintIssueList(); };
  pager.append(next);
}

// --- events -----------------------------------------------------------------

// --- the year review -----------------------------------------------------------
//
// PROMPT.md amendment 16. One hidden page for the team and for each person,
// reached by `#/review/<who>/<year>` and named in no menu. Everything drawn here
// is `/api/review`'s, which derives it on every read; the page computes nothing
// it could disagree with the server about. The AI box is its own request, so the
// figures draw at once and the slower call fills in after.

// Apply a route's subject and year. True when either changed what is on screen.
function applyReviewRoute(route) {
  const subject = route.subject || "team";
  const year = route.year || state.review.year || new Date().getFullYear();
  const changed = subject !== state.review.subject || year !== state.review.year;
  state.review.subject = subject;
  state.review.year = year;
  return changed;
}

const reviewQuery = () =>
  `year=${state.review.year}&subject=${encodeURIComponent(state.review.subject)}`;

async function loadReview() {
  // Every visit and every change asks again, and an answer that arrives after a
  // newer question was asked is dropped rather than drawn over it.
  const asked = ++state.review.asked;
  $("review-body").replaceChildren(element("p", "hint", "Working it out…"));
  let data;
  try {
    data = await api(`/api/review?${reviewQuery()}`);
  } catch (error) {
    if (asked !== state.review.asked) return;
    $("review-body").replaceChildren(element("p", "review-error", error.message));
    return;
  }
  if (asked !== state.review.asked) return;
  state.review.data = data;
  state.review.subject = data.subject;
  state.review.ai = { status: "asking" };
  renderReview();
  syncHash();
  loadReviewAi(false, asked);
}

async function loadReviewAi(refresh, asked = state.review.asked) {
  state.review.ai = { status: "asking" };
  renderReviewAi();
  let found;
  try {
    found = await api(`/api/review/ai?${reviewQuery()}${refresh ? "&refresh=true" : ""}`);
  } catch (error) {
    found = { status: "error", detail: error.message };
  }
  if (asked !== state.review.asked) return;
  state.review.ai = found;
  renderReviewAi();
}

const reviewNumber = (value) => {
  const rounded = Math.round(Number(value || 0) * 10) / 10;
  return String(rounded);
};

function reviewTile(caption, value, unit, ...split) {
  const tile = element("div", "review-tile");
  tile.append(element("span", "review-cap", caption));
  const number = element("span", "review-num", String(value));
  if (unit) number.append(element("small", "", unit));
  tile.append(number);
  const line = element("span", "review-split");
  for (const part of split.filter(Boolean)) {
    if (line.childNodes.length) line.append(" · ");
    line.append(typeof part === "string" ? part : part);
  }
  tile.append(line);
  return tile;
}

const reviewOk = (text) => element("span", "review-ok", text);
const reviewLate = (text) => element("span", "review-late", text);

function reviewCard(title, hint) {
  const card = element("section", "review-card");
  card.append(element("h3", "", title));
  if (hint) card.append(element("p", "review-hint", hint));
  return card;
}

// `columns` is `[label, numeric?]`; a cell is a string, a number or a node.
function reviewTable(columns, rows, empty) {
  if (!rows.length) return element("p", "review-empty", empty || "Nothing this year.");
  const table = element("table", "review-table");
  const head = element("tr");
  for (const [label, numeric] of columns) head.append(element("th", numeric ? "n" : "", label));
  table.append(head);
  for (const row of rows) {
    const line = element("tr");
    row.forEach((cell, index) => {
      const td = element("td", columns[index] && columns[index][1] ? "n" : "");
      if (cell instanceof Node) td.append(cell);
      else td.textContent = cell === null || cell === undefined ? "" : String(cell);
      line.append(td);
    });
    table.append(line);
  }
  return table;
}

// The promise column: on the day, early or late -- and said plainly when the
// comparison is with the plan because no promise was recorded.
function reviewPromise(late, against) {
  if (late === null || late === undefined) {
    return element("span", "review-muted", against ? "not delivered" : "no date to compare");
  }
  const text = signedDays(late) + (against === "plan" ? " (vs plan)" : "");
  const node = late > 0 ? reviewLate(text) : reviewOk(text);
  if (against === "plan") {
    node.title = "No promise was recorded for this, so it is compared with the plan's current date -- which may itself have moved.";
  }
  return node;
}

function reviewSize(project, bigPoints) {
  const node = element("span", "review-size");
  if (project.big) node.append(element("b", "", "big"));
  else node.append("small");
  node.append(` · ${reviewNumber(project.planned_sp)} SP`);
  node.title = `Big from ${bigPoints} SP planned`;
  return node;
}

function reviewKind(kind) {
  return kind ? element("span", "review-tag", kindLabel(kind)) : element("span", "review-muted", "—");
}

function reviewProjectLink(id, name) {
  const link = element("a", "review-link", name || "(unnamed)");
  link.href = `#/project/${id}`;
  return link;
}

function reviewStanding(project) {
  if (project.delivered) {
    return project.delivered_on ? `delivered ${shortDate(project.delivered_on)}`
      : "delivered, day not recorded";
  }
  return (project.stage || "").replace(/_/g, " ");
}

// SP done, sprint by sprint: product below, platform stacked on top. The two
// colours are data (see the chart rules in style.css), so they are classes.
function reviewBars(perSprint, numbers) {
  const byNumber = new Map(perSprint.map((one) => [one.number, one]));
  const bars = numbers.map((number) => byNumber.get(number) || { number, product: 0, platform: 0 });
  if (!bars.length) return element("p", "review-empty", "No sprint file ends in this year.");
  const width = 560;
  const height = 160;
  const left = 28;
  const gap = Math.max(2, Math.min(8, 160 / bars.length));
  const barWidth = Math.max(4, (width - left - gap * (bars.length - 1)) / bars.length);
  const top = Math.max(1, ...bars.map((one) => one.product + one.platform));
  const scale = (height - 34) / top;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "review-chart");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "SP done per sprint");
  const add = (tag, attributes, text) => {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    svg.append(node);
    return node;
  };
  const base = height - 20;
  for (const tick of [0, Math.round(top / 2), Math.round(top)]) {
    const y = base - tick * scale;
    add("line", { x1: left, x2: width, y1: y, y2: y, class: "review-grid" });
    add("text", { x: left - 6, y: y + 3, class: "review-axis", "text-anchor": "end" }, String(tick));
  }
  bars.forEach((one, index) => {
    const x = left + index * (barWidth + gap);
    const product = one.product * scale;
    const platform = one.platform * scale;
    const label = `Sprint ${one.number}: product ${reviewNumber(one.product)} SP, platform ${reviewNumber(one.platform)} SP`;
    if (product > 0) {
      add("rect", { x, y: base - product, width: barWidth, height: product, class: "review-bar-product" })
        .append(Object.assign(document.createElementNS(ns, "title"), { textContent: label }));
    }
    if (platform > 0) {
      add("rect", { x, y: base - product - platform - (product > 0 ? 2 : 0), width: barWidth,
        height: platform, class: "review-bar-platform" })
        .append(Object.assign(document.createElementNS(ns, "title"), { textContent: label }));
    }
    if (bars.length <= 30 || index % 2 === 0) {
      add("text", { x: x + barWidth / 2, y: height - 6, class: "review-axis", "text-anchor": "middle" },
        String(one.number));
    }
  });
  return svg;
}

function reviewLegend(extra) {
  const legend = element("div", "review-legend");
  const swatch = (cls, text) => {
    const item = element("span");
    item.append(element("span", `review-swatch ${cls}`), text);
    return item;
  };
  legend.append(swatch("review-bar-product", "Product"), swatch("review-bar-platform", "Platform"));
  if (extra) legend.append(element("span", "review-muted", extra));
  return legend;
}

function reviewSlips(slips, limit = 12) {
  const rows = slips.slice().reverse().slice(0, limit).map((one) => {
    const what = element("div");
    what.append(reviewProjectLink(one.project_id, one.project));
    if (one.item) what.append(` · ${one.item}`);
    const deliveryDay = one.fields.includes("delivered_on") || one.fields.includes("achieved_on");
    if (one.fields.includes("baseline")) what.append(" · ", element("b", "", "baseline reset"));
    else if (one.fields.includes("stage")) what.append(" · ", element("b", "", "taken back to an idea"));
    else if (deliveryDay) what.append(" · ", element("b", "", "delivery day set by hand"));
    // A delivery day moved is a correction, not a slip, so it is not coloured.
    if (one.days && deliveryDay) {
      what.append(" ", element("span", "review-muted", `${one.days > 0 ? "+" : ""}${one.days}d`));
    } else if (one.days) {
      what.append(" ", one.days > 0 ? reviewLate(`+${one.days}d`) : reviewOk(`${one.days}d`));
    }
    what.append(element("div", "review-why", `“${one.reason}”`));
    return [shortDate(one.at.slice(0, 10)), what, one.author ? `@${one.author}` : ""];
  });
  const table = reviewTable([["When"], ["What moved"], ["By"]], rows,
    "No committed date moved this year.");
  if (slips.length > limit && table.tagName === "TABLE") {
    const more = element("tr");
    const cell = element("td", "review-muted", `+ ${slips.length - limit} more`);
    cell.colSpan = 3;
    more.append(cell);
    table.append(more);
  }
  return table;
}

function reviewProblems(problems) {
  if (!problems.length) return null;
  const card = reviewCard(`Rows to fix (${problems.length})`,
    "Done sprint rows that count for nobody until the PIC cell is fixed. A split must name every PIC's share after the name and add up to 100%, or name no shares at all for an equal split.");
  card.classList.add("review-problems");
  card.append(reviewTable([["Sprint"], ["Task"], ["PIC cell"], ["Why"]],
    problems.map((one) => {
      const link = element("a", "review-link", `Sprint ${one.sprint}`);
      link.href = `#/sprint/${one.sprint}`;
      return [link, one.task, element("code", "review-cell", one.cell || "(empty)"), one.problem];
    })));
  return card;
}

function reviewOps(work, limit = 8) {
  const card = reviewCard("Ops contribution",
    "Platform work done, and unplanned work as it was written down. Kept apart from product SP.");
  const platform = work.platform.list.slice().sort((a, b) => b.sp - a.sp);
  const interrupts = work.interrupts.list.slice()
    .sort((a, b) => (b.hours ?? -1) - (a.hours ?? -1));
  card.append(reviewTable([["Platform work"], ["Sprint", true], ["SP", true]],
    platform.slice(0, limit).map((one) => [one.task, one.sprint, reviewNumber(one.sp)]),
    "No platform work marked done."));
  card.append(reviewTable([["Interrupts"], ["Sprint", true], ["Time", true]],
    interrupts.slice(0, limit).map((one) => [one.task, one.sprint,
      one.hours === null ? element("span", "review-muted", one.time || "—") : `${reviewNumber(one.hours)} h`]),
    "No unplanned work written down."));
  const hidden = Math.max(0, platform.length - limit) + Math.max(0, interrupts.length - limit);
  if (hidden) card.append(element("p", "review-muted", `+ ${hidden} more`));
  if (work.interrupts.no_time) {
    card.append(element("p", "review-hint",
      `${work.interrupts.no_time} interrupt${work.interrupts.no_time === 1 ? "" : "s"} with a time that is not in hours or minutes (a day, say) — counted as an item, not in the hours.`));
  }
  return card;
}

function renderReviewBar() {
  const data = state.review.data;
  const select = $("review-subject");
  select.replaceChildren();
  select.append(new Option("The whole team", "team"));
  for (const person of (data ? data.people : [])) {
    select.append(new Option(
      person.display_name ? `${person.display_name} (@${person.handle})` : `@${person.handle}`,
      person.handle));
  }
  select.value = state.review.subject;
  $("review-year").textContent = String(state.review.year);
  if (data) {
    $("review-big").value = data.settings.big_points;
    $("review-credit").value = data.settings.review_credit;
  }
  const person = data && data.person;
  $("review-title").textContent = person
    ? (person.display_name || `@${person.handle}`) : "Year in review";
}

function renderReview() {
  renderReviewBar();
  const data = state.review.data;
  const body = $("review-body");
  body.replaceChildren();
  if (!data) return;
  const work = data.work;
  const team = data.subject === "team";
  const sprintsLine = `${data.sprints.counted} sprint file${data.sprints.counted === 1 ? "" : "s"} end in ${data.year}`
    + (data.sprints.undated.length ? `; ${data.sprints.undated.length} with no readable dates left out` : "");
  body.append(element("p", "review-sub", team
    ? `The whole team's ${data.year}. ${sprintsLine}. Big = ${data.settings.big_points} SP planned or more.`
    : `What @${data.person.handle} owned and did in ${data.year}. ${sprintsLine}.`));

  const tiles = element("div", "review-tiles");
  if (team) {
    const delivered = data.delivered;
    tiles.append(
      reviewTile("Projects delivered", delivered.count, "", `${delivered.big} big · ${delivered.small} small`,
        delivered.no_day ? `${delivered.no_day} with no day recorded` : ""),
      reviewTile("Phases delivered", data.phases.count, "",
        reviewOk(`${data.phases.on_time} on time`), reviewLate(`${data.phases.late} late`),
        data.phases.late ? `avg ${data.phases.avg_late_days}d` : ""),
      reviewTile("Checkpoints reached", data.checkpoints.count, "",
        reviewOk(`${data.checkpoints.on_time} on time`), reviewLate(`${data.checkpoints.late} late`)),
      reviewTile("Quarter goals", data.quarter_goals.achieved, data.quarter_goals.set ? `of ${data.quarter_goals.set}` : "",
        !data.quarter_goals.set ? "none set"
          : data.quarter_goals.missed.length
            ? `not achieved: ${data.quarter_goals.missed.map((p) => p.slice(5)).join(", ")}`
            : "all achieved"),
      reviewTile("Product SP done", reviewNumber(work.product.sp), "",
        `${work.product.items} rows marked done, PIC only`),
      reviewTile("Ops contribution", reviewNumber(work.platform.sp), "SP platform",
        `+ ${reviewNumber(work.interrupts.hours)} h interrupts (${work.interrupts.items} items)`),
    );
  } else {
    const owned = data.owned;
    tiles.append(
      reviewTile("Projects owned", owned.count, "", `${owned.big} big · ${owned.small} small · ${owned.delivered} delivered`),
      reviewTile("Product SP done (as PIC)", reviewNumber(work.product.sp), "",
        `${work.product.items} rows, split rows at their share`),
      reviewTile("Review effort", work.reviews.count, work.reviews.count === 1 ? "review" : "reviews",
        `${reviewNumber(work.reviews.credit)} review credit · not SP`),
      reviewTile("Platform SP done", reviewNumber(work.platform.sp), "",
        `${work.platform.items} item${work.platform.items === 1 ? "" : "s"}`),
      reviewTile("Interrupts", reviewNumber(work.interrupts.hours), "h",
        `${work.interrupts.items} item${work.interrupts.items === 1 ? "" : "s"}`),
      reviewTile("Owned phases vs promise", data.phases.count, "",
        reviewOk(`${data.phases.on_time} on time`), reviewLate(`${data.phases.late} late`)),
    );
  }
  body.append(tiles);

  const problems = reviewProblems(data.problems);
  if (problems) body.append(problems);

  if (team) {
    const glance = reviewCard("People at a glance",
      "Owned = named in a project's Owner field. SP is sprint rows marked done, as PIC, at their share. Pick a person above for their page.");
    glance.append(reviewTable(
      [["Person"], ["Owned", true], ["Big / small", true], ["Delivered", true], ["Product SP", true],
        ["Platform SP", true], ["Reviews", true], ["Interrupts", true]],
      data.glance.map((one) => {
        let who;
        if (one.in_directory) {
          who = element("a", "review-link", one.display_name || `@${one.handle}`);
          who.href = `#/review/${encodeURIComponent(one.handle)}/${data.year}`;
        } else {
          who = element("span", "", one.display_name);
          who.append(element("span", "review-muted", " · owner not in the directory"));
        }
        return [who, one.owned, `${one.big} / ${one.small}`, one.delivered,
          reviewNumber(one.product_sp), reviewNumber(one.platform_sp), one.reviews,
          one.interrupts ? `${reviewNumber(one.interrupt_hours)} h · ${one.interrupts}` : "0"];
      }), "No one in the directory yet."));
    body.append(glance);
  }

  const grid = element("div", "review-grid2");
  const projects = reviewCard(team ? `Projects in ${data.year}` : "Projects owned",
    team ? "Every project on the calendar this year or delivered in it. Delivered = every checkpoint reached, on the last one's day, against the promise made when it was committed."
      : "From each project's Owner field, for the projects on the calendar this year or delivered in it.");
  const projectColumns = [["Project"], ["Kind"], ...(team ? [["Owner"]] : []), ["Size"], ["Where it stands"], ["vs promise"]];
  projects.append(reviewTable(projectColumns,
    data.projects.slice().sort((a, b) => Number(b.delivered) - Number(a.delivered)
      || (a.delivered_on || "9").localeCompare(b.delivered_on || "9") || a.name.localeCompare(b.name))
      .map((one) => [reviewProjectLink(one.id, one.name), reviewKind(one.kind),
        ...(team ? [one.owner || element("span", "review-muted", "—")] : []),
        reviewSize(one, data.settings.big_points), reviewStanding(one),
        reviewPromise(one.delivered_late, one.delivered ? one.delivered_against : "open")]),
    team ? "No project on the calendar this year." : "Owns no project this year."));
  grid.append(projects);

  if (team) {
    const slips = reviewCard("Slips, and why",
      "Every committed date moved this year, and every delivery day set by hand, with the reason given at the time. Items moved along with another are counted once, under the one that moved; a move that was undone is left out.");
    slips.append(reviewSlips(data.slips));
    grid.append(slips);
  } else {
    const worked = reviewCard("Worked on",
      `Sprint rows marked done with @${data.person.handle} as PIC, by the project their D- or M- reference belongs to.`);
    worked.append(reviewTable([["Project"], ["Rows done", true], ["SP", true]],
      [...work.projects.map((one) => [reviewProjectLink(one.project_id, one.name), one.items, reviewNumber(one.sp)]),
        ...(work.unlinked.items ? [[element("span", "review-muted", "Rows with no link"), work.unlinked.items, reviewNumber(work.unlinked.sp)]] : [])],
      "No sprint row marked done this year."));
    grid.append(worked);
  }
  body.append(grid);

  const lower = element("div", "review-grid2");
  const chart = reviewCard("SP done, sprint by sprint");
  chart.append(reviewLegend(team ? "" : "Review credit and interrupts are not in these bars"),
    reviewBars(work.per_sprint, data.sprints.numbers));
  lower.append(chart, reviewOps(work));
  body.append(lower);

  if (team) {
    const mix = reviewCard("What sort of work was delivered");
    const row = element("div", "review-mix");
    for (const one of data.kinds) {
      const item = element("div");
      item.append(element("b", "", String(one.count)), one.kind ? kindLabel(one.kind) : "unclassified");
      row.append(item);
    }
    mix.append(data.kinds.length ? row : element("p", "review-empty", "Nothing delivered this year."));
    body.append(mix);
  } else if (data.slips.length) {
    const slips = reviewCard("Dates moved on owned projects",
      "Committed dates moved this year, with the reason given at the time.");
    slips.append(reviewSlips(data.slips));
    body.append(slips);
  }

  const ai = element("section", "review-ai");
  ai.id = "review-ai";
  body.append(ai);
  renderReviewAi();
}

function renderReviewAi() {
  const box = document.getElementById("review-ai");
  if (!box) return;
  const found = state.review.ai || { status: "asking" };
  const team = state.review.subject === "team";
  box.replaceChildren();
  const head = element("h3");
  head.append("AI review suggestions ",
    element("span", "review-pill", found.model ? `${found.model} · from the figures on this page` : "from the figures on this page"));
  if (found.status === "ok" || found.status === "error") {
    const again = element("button", "btn-ghost review-again", "Ask again");
    again.type = "button";
    again.onclick = () => loadReviewAi(true);
    head.append(again);
  }
  box.append(head);
  if (found.status === "asking") {
    box.append(element("p", "review-muted", "Asking…"));
  } else if (found.status === "off" || found.status === "error") {
    box.append(element("p", found.status === "error" ? "review-error" : "review-muted", found.detail || "Unavailable."));
  } else {
    const list = (title, items) => {
      box.append(element("h4", "", title));
      const ul = element("ul");
      for (const item of items) ul.append(element("li", "", item));
      if (!items.length) ul.append(element("li", "review-muted", "Nothing to add."));
      box.append(ul);
    };
    list("Patterns", found.patterns || []);
    list(team ? "Questions worth discussing" : "Questions for the 1:1", found.questions || []);
  }
  box.append(element("p", "review-foot",
    "Suggestions, not a judgement: it describes patterns in the figures and suggests questions, and does not rate anyone. Worked out again when the figures change."));
}

function bindReview() {
  $("review-subject").onchange = async () => {
    state.review.subject = $("review-subject").value;
    await loadReview();
  };
  const step = (by) => async () => {
    state.review.year += by;
    await loadReview();
  };
  $("review-year-prev").onclick = step(-1);
  $("review-year-next").onclick = step(1);
  const saveYardsticks = async () => {
    const big = Number($("review-big").value);
    const credit = Number($("review-credit").value);
    if (!(big >= 1) || !(credit >= 0)) {
      renderReviewBar();
      return;
    }
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ review_big_points: Math.round(big), review_credit: credit }),
    });
    await loadReview();
  };
  $("review-big").onchange = saveYardsticks;
  $("review-credit").onchange = saveYardsticks;
  $("review-print").onclick = () => window.print();
}

function bindEvents() {
  // First, and delegated on `document`: everything wired below this line draws
  // elements carrying hints, and none of them has to know about it.
  bindTooltips();

  $("tab-project").onclick = async () => {
    state.view = "project";
    await refreshView();
  };
  $("tab-portfolio").onclick = async () => {
    state.view = "portfolio";
    await refreshView();
  };
  $("tab-map").onclick = async () => {
    state.view = "map";
    await refreshView();
  };
  $("tab-sprint").onclick = async () => {
    state.view = "sprint";
    await refreshView();
  };
  // Wired whether or not the deployment has the feature: the button exists in
  // the shell either way and is unhidden by `loadIssuesConfig`, so there is no
  // second code path to keep in step.
  $("tab-issues").onclick = async () => {
    state.view = "issues";
    await refreshView();
  };

  bindReview();

  $("issues-refresh").onclick = () => loadIssues();
  $("issues-state").onchange = () => {
    state.issues.state = $("issues-state").value;
    loadIssues();
  };
  $("issues-filter").oninput = () => {
    // Narrows what is drawn, never what is asked for: re-reading three hosts on
    // every keystroke would be a request per letter.
    state.issues.filter = $("issues-filter").value;
    renderIssues();
  };
  // The panel, and getting out of it: a press outside closes it, Esc closes it,
  // and the panel stops its own clicks so typing in a field does not close the
  // box you are typing in. The same arrangement as the ⋯ menu and the bell.
  $("issues-settings").onclick = (event) => {
    event.stopPropagation();
    openIssueSettings($("issues-settings-panel").hidden);
  };
  $("issues-settings-panel").onclick = (event) => event.stopPropagation();
  $("issues-settings-close").onclick = () => openIssueSettings(false);
  document.addEventListener("click", () => {
    if (!$("issues-settings-panel").hidden) openIssueSettings(false);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("issues-settings-panel").hidden) {
      openIssueSettings(false);
    }
  });

  $("issues-repo-add").onclick = () => {
    const draft = issueRepoDraft();
    draft.push({
      provider: "github", base_url: "", owner: "", repo: "",
      label: "", enabled: true, token: "", token_set: false,
    });
    // Opened on the one just added: an entry that is only a name is a line
    // saying "new repository" and nothing to type into.
    state.issues.editing = draft.length - 1;
    renderIssueRepoRows();
  };
  $("issues-repo-save").onclick = () => saveIssueRepos();

  const turnIssuePage = (by) => {
    state.issues.page += by;
    renderIssues();
  };
  $("issues-prev").onclick = () => turnIssuePage(-1);
  $("issues-next").onclick = () => turnIssuePage(1);
  $("issues-page-size").onchange = () => {
    state.issues.size = Number($("issues-page-size").value);
    state.issues.page = 0;
    renderIssues();
  };
  // The one control here that costs a request: it changes what is asked of each
  // host, so it re-reads rather than redrawing.
  $("issues-limit").onchange = () => {
    state.issues.limit = Number($("issues-limit").value);
    loadIssues();
  };

  // `sprintFileKey` rather than `Number`: the last row of the picker is the
  // template, whose key is a string.
  $("sprint-select").onchange = (event) => switchSprintFile(sprintFileKey(event.target.value));
  // The template opens in this same editor. `switchSprintFile` is what gets used
  // rather than a path of its own, so unsaved work in the file being left is
  // flushed first and a write that will not land still refuses to move.
  $("sprint-template").onclick = () => switchSprintFile(TEMPLATE_KEY);
  $("sprint-history").onclick = () => openSprintHistory();
  $("history-window-close").onclick = closeSprintHistory;
  // The backdrop and nothing inside it: a click that lands on the window itself
  // is somebody reading, not somebody leaving.
  $("history-window").onclick = (event) => {
    if (event.target === $("history-window")) closeSprintHistory();
  };
  $("sprint-new").onclick = createSprintFile;
  $("sprint-view-doc").onclick = () => setSprintView("doc");
  $("sprint-view-raw").onclick = () => setSprintView("raw");

  // The panel beside the document: which readout, and whether it is there.
  $("sprint-side-scope").onclick = () => setSprintSideTab("scope");
  $("sprint-side-ref").onclick = () => setSprintSideTab("ref");
  $("sprint-side-issues").onclick = () => setSprintSideTab("issues");
  $("sprint-side-collapse").onclick = () => {
    state.sprintRef.shut = !state.sprintRef.shut;
    renderSprintSide();
  };
  // A second picker, and it deliberately does **not** go through
  // `switchSprintFile`: nothing is being left, because nothing here is open for
  // writing. The pills are cleared, since a different file has different headings
  // and its own three to pre-select.
  //
  // The empty value is the `— no reference —` row, and `Number("")` is 0 rather
  // than null, which would ask the server for a file called `00`. `forFile` is
  // written along with the key so the render reads this as a decision already
  // made for the open file and leaves it alone -- including the decision to
  // draw nothing.
  $("sprint-ref-select").onchange = (event) => {
    const picked = event.target.value;
    Object.assign(state.sprintRef, {
      forFile: state.sprint.number,
      key: picked === "" ? null : Number(picked),
      file: null, asked: null, sections: null, error: "",
    });
    renderSprintSide();
  };
  // Delegated: the pills are rebuilt from the file on every draw of the panel.
  $("sprint-ref-pills").onclick = (event) => {
    const pill = event.target.closest(".ref-pill");
    if (!pill) return;
    if (pill.dataset.all) toggleAllRefSections();
    else toggleRefSection(pill.dataset.section);
  };
  // Where a carried row would land. Delegated on the document rather than bound
  // per cell, for the reason presence is: the cells are rebuilt by every render
  // of the document, and a binding per cell would be a binding to forget.
  document.addEventListener("focusin", rememberCarryGrid);

  // Blur, not input: re-splitting the whole file on every keystroke would rebuild
  // the document under the cursor.
  $("sprint-raw-file").onblur = (event) => commitSprintRawFile(event.target.value);
  // Esc leaves the box first and the view second, in that order: the blur is what
  // re-splits the document, so switching away before it would drop the edit.
  $("sprint-raw-file").onkeydown = (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault();
    event.target.blur();
    setSprintView("doc");
  };

  // Delegated, because the rows are rebuilt on every read of `/api/projects` and
  // binding each one would mean re-binding twenty-eight handlers per edit. It
  // opens the project the ordinary way, so the sidebar clears exactly what a map
  // node and a portfolio lane title clear.
  $("project-list").onclick = async (event) => {
    const row = event.target.closest(".project-row");
    if (!row) return;
    await openProject(Number(row.dataset.id));
  };

  // The filter narrows the list and nothing else -- no fetch, nothing stored, and
  // the open project stays open even when it is filtered out of view. `input`
  // rather than `change` so it narrows as you type, and a re-render is 28 rows.
  $("project-filter").oninput = (event) => {
    state.projectFilter = event.target.value;
    renderProjectList();
  };

  $("sidebar-toggle").onclick = () => applySidebar(
    !document.querySelector(".app").classList.contains("sidebar-collapsed"));

  // Search: the sidebar button, and Ctrl+K (Cmd+K) from anywhere.
  $("open-search").onclick = () => openSearch();
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      openSearch();
    }
  });

  // The ⋯ menu: rename, the global settings, delete. `aria-expanded` is on the
  // button rather than tracked in `state`, because the panel's own `hidden` is
  // already the truth and a second copy of it could disagree.
  const projectMenu = (open) => {
    $("project-menu-panel").hidden = !open;
    $("project-menu").setAttribute("aria-expanded", String(open));
  };
  $("project-menu").onclick = (event) => {
    event.stopPropagation();
    projectMenu($("project-menu-panel").hidden);
  };
  // Anywhere outside closes it. On `document`, so it fires for a press on the
  // chart or the sidebar as well; the panel's own clicks are stopped below, or
  // typing in the name field would close the box you are typing in.
  $("project-menu-panel").onclick = (event) => event.stopPropagation();
  document.addEventListener("click", () => projectMenu(false));

  // The bell, the same way: the panel's own `hidden` is the truth, a press
  // outside closes it, and the panel stops its own clicks so pressing a row does
  // not race the document handler that would close it.
  $("late-alert").onclick = (event) => {
    event.stopPropagation();
    // A badge opens its own tab, and keeps the panel open if it already is.
    // Anywhere else toggles, landing on a tab with news rather than an empty one.
    const badge = event.target.closest && event.target.closest("[data-tab]");
    if (badge) openAlerts(true, badge.dataset.tab);
    else openAlerts($("alert-panel").hidden, alertTabWanted());
  };
  $("alert-panel").onclick = (event) => event.stopPropagation();
  document.addEventListener("click", () => closeAlerts());
  for (const tab of ALERT_TABS) $(`alert-tab-${tab}`).onclick = () => openAlerts(true, tab);

  // Both reveals, and the topbar's primary action is the third caller. Focus
  // follows, because the button's whole purpose is to get you into the first
  // field -- and pressing it again folds the row back.
  const revealAdder = (rowId, fieldId) => {
    const row = $(rowId);
    row.hidden = !row.hidden;
    if (!row.hidden) $(fieldId).focus();
  };
  $("show-phase-adder").onclick = () => revealAdder("phase-adder", "new-phase-name");
  $("show-milestone-adder").onclick =
    () => revealAdder("milestone-adder", "new-milestone-name");
  // The page's primary action. It only ever opens -- a primary button that
  // sometimes closes the thing it names would be a toggle wearing the wrong
  // label -- and it scrolls the row into view, since the bar is sticky and the
  // table it belongs to may be a screen down.
  $("add-phase-open").onclick = () => {
    const row = $("phase-adder");
    row.hidden = false;
    row.scrollIntoView({ block: "center" });
    $("new-phase-name").focus();
  };

  // The drawer reads and nothing else, so Esc can close it unconditionally --
  // there is never unsaved work behind it to lose.
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    closeFortnight();
    projectMenu(false);
    closeLate();
    // Esc out of the raw file view too, but only from outside the textarea:
    // inside it, Esc is how you leave the box, and the blur that follows is what
    // re-splits the document. Leaving the view first would throw that away.
    if (state.sprint.view === "raw" && document.activeElement !== $("sprint-raw-file")) {
      setSprintView("doc");
    }
  });

  $("mode-dates").onclick = () => {
    state.timelineMode = "dates";
    renderTimeline();
  };
  $("mode-weeks").onclick = () => {
    state.timelineMode = "weeks";
    renderTimeline();
  };
  // A view of the chart for a customer's slide: the rule outlines, today, the
  // challenge flags, the controls and the notes are all ours, not theirs. A
  // class on the section, so the CSS does the hiding and nothing about a phase
  // changes. Not saved anywhere -- a reload turns it off, so nobody plans for a
  // week without seeing the warnings, and there is no per-person setting.
  // Redrawn rather than restyled, because hiding a flag changes how much room a
  // label needs and `fitBarLabels` has to measure again.
  $("shot-mode").onclick = () => {
    state.shotMode = !state.shotMode;
    const on = state.shotMode;
    $("timeline").closest("section").classList.toggle("shot-mode", on);
    $("shot-mode").setAttribute("aria-pressed", String(on));
    $("shot-mode").textContent = on ? "Show everything" : "Clean for screenshot";
    if (state.plan) renderTimeline();
  };

  $("new-project").onclick = async () => {
    const name = prompt("Project name?");
    if (!name) return;
    // No start date on purpose: plan and estimate first, commit dates later.
    const project = await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({ name, start_date: "" }),
    });
    state.currentProjectId = project.id;
    state.view = "project";
    state.timelineMode = null;
    await loadProjects();
  };

  $("delete-project").onclick = async () => {
    if (!state.currentProjectId) return;
    if (!confirm("Delete this project and all its phases?")) return;
    await api(`/api/projects/${state.currentProjectId}`, { method: "DELETE" });
    state.currentProjectId = null;
    await loadProjects();
  };

  // **One field per save, the one that changed** (decided 2026-12-11). This
  // used to send all nine whenever any one changed, and the server logs every
  // column whose stored text differs from what arrives -- so a rename also
  // logged "Stage: active → planned" (the dropdown draws the legacy `active` as
  // committed and sent it back that way) and a Goal "change" whose only
  // difference was line endings the textarea normalised, both under the name of
  // whoever renamed. It also guarded the eight untouched fields and refused a
  // save when somebody else had moved one of them, which is a refusal about a
  // field this save never wrote. Now the write and its expectation are the
  // field you changed and nothing else.
  const saveProject = async (event) => {
    const input = event && event.currentTarget;
    const key = input && PROJECT_SAVES[input.id];
    if (!key || !state.currentProjectId) return;
    const loaded = state.plan ? state.plan.project : null;
    const fields = { [key]: projectFieldValue(key, input.value) };
    if (loaded) fields.expect = { [key]: loaded[key] };
    try {
      const saved = await api(`/api/projects/${state.currentProjectId}`, {
        method: "PUT",
        body: JSON.stringify(fields),
      });
      // What this save wrote is what the next save of the field expects, even
      // while the redraw below is held: the Goal is one field over several
      // boxes, and box two's save expecting the goal from before box one's was
      // a 409 against your own write. Only the field written -- anybody else's
      // change still waits for the redraw, so a save over it is still refused.
      if (saved && loaded && state.plan && state.plan.project === loaded) {
        loaded[key] = saved[key];
      }
    } catch (failure) {
      keepGoalDraft(failure, loaded);
      reportStaleWrite(failure);
    }
    // A text box saves on leaving it, usually by clicking into the next, so
    // this lands with the caret already there, and a redraw writing `.value`
    // into it meant leaving it saved nothing. Then the redraw waits under the
    // live refresh's hold. A dropdown saves while it keeps the caret, and that
    // redraws at once as it always did.
    if (editableWithFocus() && document.activeElement !== input) liveRefresh();
    else await loadProjects();
  };
  for (const id of Object.keys(PROJECT_SAVES)) {
    $(id).onchange = saveProject;
  }

  // The project template, edited where its result is seen: the Goal boxes above
  // the panel redraw as it is typed, and nothing is written until Save. It is one
  // setting for every project, which is what the Save button says.
  const closeGoalTemplate = () => {
    $("goal-template-panel").hidden = true;
    $("goal-template-open").hidden = false;
    renderGoalParts();
  };
  // The template as it was when the editor opened: Save states it, and a save
  // that finds something else stored is refused rather than written over it.
  let templateOpened = "";
  $("goal-template-open").onclick = () => {
    templateOpened = (state.settings && state.settings.project_template) || "";
    $("goal-template-text").value = templateOpened;
    $("goal-template-panel").hidden = false;
    $("goal-template-open").hidden = true;
    $("goal-template-text").focus();
  };
  $("goal-template-text").oninput = () => renderGoalParts($("goal-template-text").value);
  $("goal-template-cancel").onclick = closeGoalTemplate;
  $("goal-template-save").onclick = async () => {
    let saved;
    try {
      saved = await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ project_template: $("goal-template-text").value,
          expect: { project_template: templateOpened } }),
      });
    } catch (failure) {
      if (failure.status !== 409) throw failure;
      // Somebody saved the template while this draft was open. Nothing was
      // written. The draft stays in the box, and what is stored now becomes the
      // expectation -- so a second Save is a knowing replacement, never a silent
      // one, and Cancel shows theirs.
      const current = failure.detail && failure.detail.current;
      if (current && typeof current.project_template === "string") {
        templateOpened = current.project_template;
        if (state.settings) state.settings.project_template = current.project_template;
      }
      showToast(`${failure.message} Save again to replace it with yours, `
        + "or Cancel to see theirs.");
      return;
    }
    state.settings = saved;
    if (state.plan) state.plan.settings = saved;
    closeGoalTemplate();
  };

  // Built once and refilled by `refreshTrackPickers` whenever the project list
  // is re-read, so a track invented in one field shows up in the other.
  trackPickers.push(trackPicker($("project-track")),
    trackPicker($("new-direction-track")),
    trackPicker($("project-kind"), KIND_PICKER));
  ownerPickerControl = ownerPicker($("project-owner"));

  // The two drawings of the Map tab. A re-render rather than a reload: the
  // payload already carries both, which is the whole reason the span and the
  // quarters ride on `/api/graph`.
  const mapMode = (mode) => () => {
    if (state.mapMode === mode) return;
    state.mapMode = mode;
    // An open goal form belongs to a column that is about to stop existing.
    state.roadmapEditing = null;
    state.roadmapDraft = null;
    renderMap();
  };
  $("map-mode-graph").onclick = mapMode("graph");
  $("map-mode-roadmap").onclick = mapMode("roadmap");

  $("department-name").onchange = async () => {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ department_name: $("department-name").value }),
    });
    await loadGraph();
  };

  // The direction only means something once there is something to point at.
  $("new-direction-dep").onchange = (event) => {
    $("new-direction-direction").disabled = !event.target.value;
  };

  $("add-direction").onclick = async () => {
    const name = $("new-direction-name").value.trim();
    if (!name) return;
    const error = $("direction-error");
    error.hidden = true;
    const other = Number($("new-direction-dep").value);
    // No start date and no phases: a direction is a note to yourself until the
    // day it gets promoted.
    const idea = await api("/api/projects", {
      method: "POST",
      body: JSON.stringify({
        name,
        start_date: "",
        stage: "idea",
        track: $("new-direction-track").value.trim(),
      }),
    });

    if (other) {
      try {
        await linkProjects(idea.id, other, $("new-direction-direction").value);
      } catch (failure) {
        // Two calls, so half of this can fail. A brand new project has no other
        // links and so cannot make a cycle, but say what actually happened
        // rather than letting the idea appear as though nothing went wrong.
        error.textContent = `Captured "${name}", but the link failed: ${failure.message}`;
        error.hidden = false;
      }
    }

    $("new-direction-name").value = "";
    $("new-direction-track").value = "";
    $("new-direction-dep").value = "";
    $("new-direction-direction").disabled = true;
    await loadProjects();
  };
  $("new-direction-name").onkeydown = (event) => {
    if (event.key === "Enter") $("add-direction").click();
  };

  const saveSettings = async () => {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({
        default_velocity_points_per_sprint: Number($("setting-velocity").value),
        sprint_length_days: Number($("setting-sprint-days").value),
        v1_tolerance_pct: Number($("setting-tolerance").value),
      }),
    });
    await loadPlan();
  };
  for (const id of ["setting-velocity", "setting-sprint-days", "setting-tolerance"]) {
    $(id).onchange = saveSettings;
  }

  $("promote-project").onclick = promoteProject;
  $("rebaseline-project").onclick = rebaselineProject;
  $("add-milestone").onclick = addMilestone;
  $("new-milestone-name").onkeydown = (event) => {
    if (event.key === "Enter") addMilestone();
  };

  $("add-phase").onclick = async () => {
    const name = $("new-phase-name").value.trim();
    if (!name) return;
    await api(`/api/projects/${state.currentProjectId}/phases`, {
      method: "POST",
      body: JSON.stringify({
        name,
        start_date: $("new-phase-start").value,
        duration_weeks: Number($("new-phase-weeks").value),
        effort_points: Number($("new-phase-points").value),
      }),
    });
    $("new-phase-name").value = "";
    await loadPlan();
  };

  $("layout-phases").onclick = async () => {
    if (!state.plan.project.start_date) {
      alert("Set the project start date first, then lay out.");
      return;
    }
    const pending = state.plan.phases.filter((phase) => !isScheduled(phase)).length;
    if (pending === 0) {
      alert("Every phase already has a start date.");
      return;
    }
    if (!confirm(`Give ${pending} undated phase(s) dates, back to back from `
      + `${longDate(state.plan.project.start_date)}? Phases that already have dates keep them.`)) {
      return;
    }
    await api(`/api/projects/${state.currentProjectId}/layout`, { method: "POST" });
    await loadPlan();
  };

  $("add-dependency").onclick = async () => {
    const error = $("dep-error");
    error.hidden = true;
    const other = Number($("dep-other").value);
    const current = state.currentProjectId;
    if (!other || !current) return;
    // "incoming" reads as: the other project must finish before this one starts.
    const incoming = $("dep-direction").value === "incoming";
    try {
      await api("/api/dependencies", {
        method: "POST",
        body: JSON.stringify({
          predecessor_project_id: incoming ? other : current,
          successor_project_id: incoming ? current : other,
        }),
      });
      await loadPlan();
    } catch (failure) {
      // V3 rejections land here: the edit is refused, nothing was written.
      error.textContent = failure.message;
      error.hidden = false;
    }
  };

  $("export").onclick = async () => {
    const data = await api("/api/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const link = element("a");
    link.href = URL.createObjectURL(blob);
    link.download = `roadmap-${todayISO()}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  // The foot's More menu, wired like the ⋯ menu: `hidden` is the truth.
  const dataMenu = (open) => {
    $("data-menu-panel").hidden = !open;
    $("data-menu").setAttribute("aria-expanded", String(open));
  };
  $("data-menu").onclick = (event) => {
    event.stopPropagation();
    dataMenu($("data-menu-panel").hidden);
  };
  document.addEventListener("click", () => dataMenu(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") dataMenu(false);
  });

  $("import").onclick = () => {
    dataMenu(false);
    $("import-file").click();
  };
  $("import-file").onchange = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    if (!confirm("Import replaces ALL current data. Continue?")) return;
    const payload = JSON.parse(await file.text());
    await api("/api/import", { method: "POST", body: JSON.stringify(payload) });
    event.target.value = "";
    state.currentProjectId = null;
    state.expandedPhases.clear();
    await loadProjects();
  };
}

// --- live invalidation ------------------------------------------------------

// One socket per open page, and the server talks down it when somebody else's
// write lands. Nothing is diffed and nothing is patched: the message says the
// roadmap moved, and the tab makes the same read it already makes after its own
// edits. What arrives is a **hint** -- the server is the record, so a page that
// misses one is repaired by the reload its reconnect does.
//
// Nothing here carries identity. Who is where is presence, and presence waits on
// a name that cannot be typed -- see PLAN-multi-user.md B1.

const LIVE_BACKOFF_MS = 1000;
const LIVE_BACKOFF_CAP_MS = 30000;
// The close code the server sends when the gate is armed and this socket carries
// no session. Its own constant in `main.py` -- see `WS_SIGN_IN_REQUIRED` there.
const WS_SIGN_IN_REQUIRED = 1008;

function connectLive() {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  let socket;
  try {
    socket = new WebSocket(`${scheme}://${location.host}/ws`);
  } catch (_) {
    scheduleLiveReconnect();
    return;
  }
  state.live.socket = socket;

  socket.onopen = () => {
    state.live.attempt = 0;
    markLiveDown(false);
    // Messages were missed while it was down, and there is no replay: the only
    // sound answer is to read everything again. Not on the first connect --
    // the page has just loaded, so it is already current.
    if (state.live.opened) liveRefresh();
    state.live.opened = true;
    // Nobody is holding a place for this page while it was away, so the first
    // thing it says on coming back is where it is.
    state.presence.said = null;
    announceHere(true);
  };

  socket.onmessage = (event) => {
    let message;
    try {
      message = JSON.parse(event.data);
    } catch (_) {
      return;  // a message this page cannot read is not a reason to stop listening
    }
    handleLiveMessage(message);
  };

  // `onerror` fires before `onclose` on a failed connect, so the reconnect is
  // scheduled from `onclose` alone -- both would double the attempts.
  socket.onclose = (event) => {
    state.live.socket = null;
    markLiveDown(true);
    // Their badges are as stale as this page is. Clearing them is the honest
    // read: while the socket is down, nothing here knows where anybody is.
    state.presence.users = [];
    drawPresence();
    // The gate refused the socket: armed, and this page's cookie has run out
    // under it. **No reconnect** -- the server would refuse the next one too, and
    // the page has no business drawing the roadmap either way. This is the case
    // that used to come back as a `guest-N` badge.
    if (event && event.code === WS_SIGN_IN_REQUIRED) {
      goToSignIn();
      return;
    }
    scheduleLiveReconnect();
  };
}

function scheduleLiveReconnect() {
  const attempt = state.live.attempt;
  state.live.attempt += 1;
  // Exponential with a cap and a little jitter: a closed laptop lid must come
  // back on its own, and a server restart must not have every open page knocking
  // in step.
  const wait = Math.min(LIVE_BACKOFF_CAP_MS, LIVE_BACKOFF_MS * 2 ** attempt);
  setTimeout(connectLive, wait + Math.random() * 250);
}

function handleLiveMessage(message) {
  if (message.type === "welcome") {
    // Which connection this page is. Two tabs of one browser are two of them, so
    // this is what stops a badge drawing you as a stranger in your other window.
    state.presence.me = message.id;
    state.presence.name = message.name;
    announceHere(true);
    return;
  }
  if (message.type === "presence") {
    state.presence.users = message.users || [];
    // The moment the roll was read, not the moment it was sent: the idle values
    // in it are elapsed times, so adding local time to them needs no agreement
    // about what o'clock it is at either end.
    state.presence.heard = Date.now();
    drawPresence();
    return;
  }
  if (message.type !== "changed") return;
  if (message.scope === "sprint") {
    // Somebody wrote a sprint file, so what it hands out may have moved. Read
    // ahead of every guard below: those decide what happens to the *document* on
    // screen, and the bell is about the files whether or not one is open here.
    refreshMine();
    // The reference panel is holding a **different** file, so a write to that one
    // is a change to nothing this page has open and none of the guards below
    // apply to it. Checked first and unconditionally, because every one of them
    // can return.
    liveSprintRefChanged(message.key);
    // The guard below only works once this page holds the mtime the file now has,
    // and a write of its own is broadcast before its own reply arrives. Anything
    // landing mid-write is held and replayed after -- see `deferLiveSprint`.
    if (deferLiveSprint(message)) return;
    // Your own save comes back to you, and the mtime is how this page knows: it
    // is already holding the value the file now has. Ignoring it is what stops a
    // save reloading over the typing that followed it.
    if (message.mtime && message.mtime === state.sprint.mtime) return;
    // ...or one save earlier: a pass that made two writes replays both echoes
    // after it has adopted the second, and the first must not read as a stranger's.
    if (isOwnSprintWrite(message.mtime)) return;
    // A write that named one run of blocks can be repeated here rather than
    // re-read, provided this page holds the text it replaced and owes nothing
    // inside it. That is the whole point of the block API: an edit of theirs
    // elsewhere in the file is not a conflict with an edit of yours.
    if (message.splice && applyRemoteSprintSplice(message)) return;
    // A cell write refused by the line above, because the block it replaced is a
    // block this page is inside. Two people in one table is exactly what the
    // cell door was cut for, so it merges by cell rather than falling through.
    if (message.splice && applyRemoteSprintCells(message)) return;
    // Unsaved work in the open file is answered on the spot, by the save bar,
    // and nothing is re-read -- see `liveSprintChanged`.
    if (liveSprintChanged(message.key)) return;
    if (state.view !== "sprint") return;
    // A clean open file is re-read like any other view, through the guard: the
    // caret may be sitting in a block nobody has typed into yet.
    if (sprintFileKey(message.key) === state.sprint.number) {
      state.live.sprintReload = state.sprint.number;
    }
    liveRefresh();
    return;
  }
  // A write is a new edition of the roadmap whoever made it, so the caches keyed
  // by the counter re-ask exactly as they do after an edit of your own.
  state.roadmapRevision += 1;
  liveRefresh();
}

// --- presence ---------------------------------------------------------------

// Who else is here, and which cell their caret is in. **A field belongs to the
// caret that reached it first**, and the rest of the office draws it read-only
// with a line naming whose it is.
//
// That is a hold and not a lock, and the difference is the whole design: it dies
// with the tab that owns it, `take` moves it off anybody who has stopped typing
// for 30 seconds, and no write consults it -- the stale-expectation 409 is still
// the only refusal on a row. A stale badge costs a moment's confusion; a stuck
// lock would cost somebody the ability to type. See PLAN-multi-user.md B6.
//
// The name is Keycloak's; with the gate off it is `guest-N`. Nothing about a
// person is stored at either end: the server holds it beside an open socket and
// forgets it when the tab closes.

// Six hues, so two people in one table are told apart at a glance. Chrome, not
// data -- a hue means "somebody", never anything about the plan, which is why
// this sits above the chart rules in `style.css`.
const PRESENCE_HUES = 6;

// **The field belongs to the caret that got there first.** Everyone else draws it
// read-only, which is the whole of the change: two people no longer type into one
// box without knowing. It is not a lock and cannot strand anybody -- the hold
// dies with the tab, and once the holder has been quiet this long the Take button
// appears and moves it. The server holds the same number and is the one that
// decides; this is what draws the button.
const HOLD_IDLE_MS = 30000;
// One ping per five seconds of typing is enough to keep a hold fresh, and is the
// difference between presence traffic and a keylogger's worth of it. It also sets
// the slack on the countdown: a holder can read as idle up to this much early.
const ACTIVITY_PING_MS = 5000;

function sendLive(message) {
  const socket = state.live.socket;
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  try {
    socket.send(JSON.stringify(message));
  } catch (_) {
    // Presence is a hint. A socket that will not take it is not a reason to
    // interrupt anything the page is doing.
  }
}

function presenceKey(kind, id, field) {
  return `${kind}:${id}:${field}`;
}

// The file a block belongs to, so a block index from one fortnight cannot mark a
// row in another. `editor.js` stamps it on every row it draws.
function sprintPresenceScope() {
  return `sprint:${state.sprint.number}`;
}

function presenceHue(name) {
  let total = 0;
  for (const character of name) total = (total + character.charCodeAt(0)) % 997;
  return total % PRESENCE_HUES;
}

function presenceInitials(name) {
  const parts = name.split(/[.\-_\s]+/).filter(Boolean);
  if (parts.length > 1) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

// Where this page is looking. `field` is the cell the caret is in, stamped on
// the input by `fieldCell` and on a sprint row by `sprintRow`.
function currentPlace() {
  const active = document.activeElement;
  // Walked up rather than read off the focused node: a sprint block's caret is
  // inside a contenteditable child of the row that carries the name, and a table
  // cell's is inside the cell. The nearest named ancestor is the answer in both.
  const holder = active && typeof active.closest === "function"
    ? active.closest("[data-presence]")
    : null;
  // Furniture inside a named element claims nothing: a block's rail and a
  // table's grips are buttons that sit inside the thing they move, and pressing
  // one is not editing it. `editor.js` stamps the flag.
  const skip = holder && active.closest("[data-presence-skip]");
  const field = holder && !skip ? holder.dataset.presence : "";
  const key = state.view === "sprint" ? state.sprint.number : state.currentProjectId;
  return { view: state.view, key: key === undefined ? null : key, field };
}

function announceHere(force = false) {
  const socket = state.live.socket;
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const place = currentPlace();
  const said = state.presence.said;
  if (!force && said && said.view === place.view && said.key === place.key
      && said.field === place.field) {
    return;
  }
  state.presence.said = place;
  sendLive({ type: "here", ...place });
}

// The whole of the wiring: one pair of delegated listeners, so a cell drawn by
// any render gets this for free and no render site has to remember it.
function watchPresence() {
  document.addEventListener("focusin", () => announceHere());
  document.addEventListener("focusout", () => {
    // After the browser has moved focus on, so tabbing from one cell to the next
    // announces the new cell rather than a moment of nothing.
    setTimeout(() => announceHere(), 0);
  });
  // **Typing is what keeps a hold, not the caret sitting in the box.** A caret
  // parked in a field while its owner is at lunch is exactly the case the Take
  // button exists for, so the ping is on `input` and never on focus.
  document.addEventListener("input", (event) => {
    const target = event.target;
    if (!target || typeof target.closest !== "function") return;
    if (!target.closest("[data-presence]")) return;
    const now = Date.now();
    if (now - state.presence.pinged < ACTIVITY_PING_MS) return;
    state.presence.pinged = now;
    sendLive({ type: "active" });
  });
}

function drawPresence() {
  for (const held of document.querySelectorAll(".presence-held")) {
    held.classList.remove("presence-held");
    // Both halves: by now the hint may have been hoisted onto `data-tip`, and
    // dropping only the native attribute would leave a departed collaborator
    // named on a cell nobody is in.
    clearTip(held);
  }
  for (const badge of document.querySelectorAll(".presence-badge")) badge.remove();
  for (const note of document.querySelectorAll(".presence-note")) note.remove();
  releaseHolds();

  const others = state.presence.users.filter((user) => user.id !== state.presence.me);
  for (const user of others) {
    if (!user.field) continue;
    const input = document.querySelector(`[data-presence="${CSS.escape(user.field)}"]`);
    if (!input) continue;
    // `th` for a table's header cells, which are cells like any other and would
    // otherwise fall through to the whole block.
    const holder = input.closest("td, th, .sprint-row") || input.parentElement;
    if (!holder) continue;
    const held = user.holding === user.field;
    holder.classList.add("presence-held");
    holder.title = held
      ? `${user.name} is editing this. It frees when they move on.`
      : `${user.name} is editing this. You can still type — nothing is locked.`;
    const badge = element("span", `presence-badge presence-hue-${presenceHue(user.name)}`,
      presenceInitials(user.name));
    badge.title = holder.title;
    // In a table cell the badge floats over the input's own padding, so a column
    // does not reflow when somebody arrives. Anywhere else -- the project's own
    // fields -- the holder is a `section` or a `label` laying its children out in
    // a column, where a floated badge would stretch into a bar. There it goes in
    // the line under the field instead, beside the name.
    const cell = holder.matches("td, th, .sprint-row");
    if (cell) holder.appendChild(badge);
    if (!cell || held) {
      const note = element("span", "presence-note");
      if (!cell) note.appendChild(badge);
      note.appendChild(element("span", "presence-note-text", `${user.name} is editing this`));
      if (held) note.appendChild(takeButton(input, user, note, cell));
      holder.appendChild(note);
    }
    if (held) lockField(input);
  }

  drawPresenceStrip(others);
  drawSprintPresence(others);
  watchTakeable();
}

// **Everything a caret can be in is holdable, sprint blocks and table cells
// included** *(changed 2026-08-22 -- they were the exception, and PLAN-multi-user
// B6 carries the argument that was revisited)*. A block is a box like a field is
// a box; the difference was that the editor answered a collision with a wall
// saying "Changed on disk", and it no longer does -- a refused write is a toast
// and a re-read now, the same answer the roadmap's rows have always given.
//
// Ticks are still never reached, because a checkbox is never stamped: a
// deliverable's `done` is its only state, and taking it away would be a
// scheduling opinion the tool does not get to have.
//
// A box **you** have the caret in is not an exception, and that is deliberate:
// the two cases where it happens are somebody taking a field off you after you
// went quiet, and losing the race for a box two people clicked at once. Both are
// exactly what the read-only edge and the line under it are there to say. Your
// text is never touched -- a lock refuses keystrokes and nothing else.

// `readOnly` rather than `disabled` wherever it exists: a disabled field leaves
// the tab order and stops being selectable, and the text somebody else is typing
// is often the thing you opened the row to read. A `select` has no `readOnly`, so
// that one is disabled. A sprint block and a table cell have neither, so those
// go to `editor.js`, which knows what a locked one refuses.
function lockField(node) {
  node.classList.add("presence-locked");
  // The Goal is held whole: every box and every Move button inside it.
  if (node.matches(".goal-parts")) {
    for (const box of node.querySelectorAll(".goal-part-box")) lockField(box);
    for (const button of node.querySelectorAll("button")) button.disabled = true;
    return;
  }
  if (node.matches(".sprint-row, .sprint-cell-host")) setSprintLocked(node, true);
  else if (node.tagName === "SELECT") node.disabled = true;
  else node.readOnly = true;
}

// The way out. Hidden until the holder has been quiet for `HOLD_IDLE_MS`, which
// is the whole reason a hold cannot strand anybody.
function takeButton(input, user, note, cell) {
  // One word in a table cell, where the button sits over the input's own text and
  // every character of it covers a character of theirs. A block has the room for
  // a sentence and needs it: what is being taken is a paragraph, not a box.
  const take = element("button", "presence-take",
    input.matches(".sprint-row") ? "Take the block" : cell ? "Take" : "Take the field");
  take.type = "button";
  take.title = `Take this field from ${user.name}`;
  // When the button may appear: what the server said was left of the wait, plus
  // however long this roll has been sitting here. One timer re-checks it.
  take.dataset.takeableAt = String(
    state.presence.heard + Math.max(0, HOLD_IDLE_MS - (user.idle_ms || 0)));
  take.hidden = Date.now() < Number(take.dataset.takeableAt);
  take.onclick = () => {
    sendLive({ type: "take", field: input.dataset.presence });
    // Opened here rather than on the answer: the server has the same idle rule
    // and the next roll redraws either way, so a refused take closes again in
    // the time it takes to arrive.
    releaseField(input);
    note.remove();
    // A cell opens by being clicked, and that is the gesture rather than a
    // second way in. A field takes the caret directly; a block is left as it is,
    // so the take does not also decide where in the paragraph you meant to be.
    if (input.matches(".sprint-cell-host")) input.click();
    else if (input.matches(".goal-parts")) {
      const first = input.querySelector(".goal-part-box");
      if (first) first.focus();
    } else input.focus();
  };
  return take;
}

function releaseField(node) {
  node.classList.remove("presence-locked");
  if (node.matches(".goal-parts")) {
    for (const box of node.querySelectorAll(".goal-part-box")) releaseField(box);
    for (const button of node.querySelectorAll("button")) button.disabled = false;
    return;
  }
  if (node.matches(".sprint-row, .sprint-cell-host")) setSprintLocked(node, false);
  else if (node.tagName === "SELECT") node.disabled = false;
  else node.readOnly = false;
}

function releaseHolds() {
  for (const input of document.querySelectorAll(".presence-locked")) releaseField(input);
}

// One timer for the whole page, and only while somebody else is holding
// something: the countdown is the only thing on screen that changes without a
// message arriving.
function watchTakeable() {
  const waiting = document.querySelectorAll(".presence-take[hidden]").length;
  if (!waiting) {
    clearInterval(state.presence.tick);
    state.presence.tick = null;
    return;
  }
  if (state.presence.tick) return;
  state.presence.tick = setInterval(() => {
    const now = Date.now();
    let left = 0;
    for (const take of document.querySelectorAll(".presence-take")) {
      take.hidden = now < Number(take.dataset.takeableAt);
      if (take.hidden) left += 1;
    }
    if (!left) {
      clearInterval(state.presence.tick);
      state.presence.tick = null;
    }
  }, 1000);
}

// **Go to where somebody else is.** Presence already carries the three values
// this needs -- the view, the project or file inside it, and the field their
// caret is in -- so the jump is those same values read back the other way.
// Nothing is stored and nothing is asked for: the roll on screen is the whole
// input, and a badge that has gone stale simply lands on the view and stops.
async function jumpToPresence(user) {
  // Calm has a page this shell does not (its Home): nowhere to land.
  if (!VIEW_TITLE[user.view]) return;
  if (user.view === "sprint") {
    // `key` is null for somebody on the Sprint tab with no file open yet.
    if (user.key === null) {
      state.view = "sprint";
      await refreshView();
    } else {
      await openSprintFromTask(user.key);
    }
  } else if (user.view === "project" && user.key !== null) {
    await openProject(user.key);
  } else {
    state.view = user.view;
    await refreshView();
  }
  revealPresenceField(user.field);
}

// The cell itself, once the view holding it has rendered. Retried once for the
// reason `revealSprintReference` is: a sprint file's blocks land after the
// render that opened it, so the first look can miss a row about to exist.
//
// A miss is not an error. They may be in a project this page cannot draw, or
// have moved on between the roll and the press -- landing on the right view
// with nothing flashed is the honest answer to both.
function revealPresenceField(field, retry = true) {
  if (!field) return;
  const node = document.querySelector(`[data-presence="${CSS.escape(field)}"]`);
  if (!node) {
    if (retry) setTimeout(() => revealPresenceField(field, false), 300);
    return;
  }
  const holder = node.closest("td, th, .sprint-row, .sprint-cell-host") || node;
  holder.scrollIntoView({ block: "center", behavior: "smooth" });
  flashArrival(holder);
}

// Only the strips build these. The badge drawn on a cell stays a span: it sits
// on the very thing a press would travel to.
function presenceJumpBadge(user, title) {
  const badge = element("button", `presence-badge presence-hue-${presenceHue(user.name)}`,
    presenceInitials(user.name));
  badge.type = "button";
  badge.title = title;
  badge.onclick = () => jumpToPresence(user);
  return badge;
}

function drawPresenceStrip(others) {
  const strip = $("presence-strip");
  if (!strip) return;
  strip.textContent = "";
  strip.hidden = others.length === 0;
  for (const user of others) {
    strip.appendChild(
      presenceJumpBadge(user, `${user.name} — ${describePlace(user)}. Press to go there.`));
  }
}

function describePlace(user) {
  if (!user.view) return "just arrived";
  if (user.view === "sprint") {
    return user.key === null ? "the Sprint tab" : `sprint file ${user.key}`;
  }
  // The project is named where it can be. `key` already travels and the name is
  // already in `state.projects`, so this costs nothing on the wire -- and "the
  // project view" reads the same whether somebody is in this plan or another
  // one, which is the question the badge is being hovered to answer.
  const project = state.projects.find((one) => one.id === user.key);
  if (project) return `${project.name} — project view`;
  return `the ${user.view} view`;
}

// --- who changed what -------------------------------------------------------
//
// **A hint on the field, and nothing drawn.** Asked for that way on 2026-09-09:
// who moved a date matters when you go looking for it, and a caption on every
// box would be noise on the ninety-nine nobody is asking about.
//
// Read off the same `data-presence` stamps the hold badges use, so a field earns
// a blame tip for the reason it earns a badge -- every typed box comes through
// `fieldCell`, and no render site has to remember either. See PROMPT.md
// amendment 8 for why the server has a person to name at all.

// Sprint files are not versioned -- the markdown is the record there -- and
// their stamps carry more than three parts, so they fall out of the split below
// as well as off this list.
const BLAME_ENTITIES = ["project", "phase", "deliverable", "milestone"];

function blameKey(entity, id) {
  return `${entity}:${id}`;
}

// `entity:id:field`, the three parts `presenceKey` writes. Anything longer is a
// sprint cell, which carries a row and a column too.
function blameParts(node) {
  const parts = (node.dataset.presence || "").split(":");
  if (parts.length !== 3 || !BLAME_ENTITIES.includes(parts[0])) return null;
  return { entity: parts[0], id: parts[1], field: parts[2] };
}

// Which read is the newest. Every `loadPlan` starts one and they are not
// queued, so opening project A and then B quickly can land A's answer after
// B's -- and the last to land used to be the one kept, leaving B's fields
// reading A's history until the next edit. Only the newest read may write.
let blameReadSeq = 0;

async function loadBlame() {
  const seq = ++blameReadSeq;
  const wanted = {};
  for (const node of document.querySelectorAll("[data-presence]")) {
    const parts = blameParts(node);
    if (parts) (wanted[parts.entity] = wanted[parts.entity] || new Set()).add(parts.id);
  }
  const found = {};
  for (const [entity, ids] of Object.entries(wanted)) {
    try {
      const payload = await api(`/api/blame/${entity}?ids=${[...ids].join(",")}`);
      for (const [id, fields] of Object.entries(payload.blame || {})) {
        found[blameKey(entity, id)] = fields;
      }
    } catch (_) {
      // `refreshLate`'s reason: nobody asked for this read. The tips stay as
      // they were rather than blanking, and the next render asks again -- so
      // what this page already held for these very rows is carried over. Keyed
      // by id, so it can only ever be the same row's answer.
      for (const id of ids) {
        const key = blameKey(entity, id);
        if (state.blame[key]) found[key] = state.blame[key];
      }
    }
  }
  if (seq !== blameReadSeq) return;
  state.blame = found;
  drawBlame();
}

function drawBlame() {
  for (const node of document.querySelectorAll("[data-presence]")) {
    const parts = blameParts(node);
    if (!parts) continue;
    // **Changes only.** A field nobody has changed since its row was made has
    // no tip: falling back to the creation entry put one on nearly every box in
    // the plan, and the ask was a tip for when you go looking, not on the way
    // past. Alt+click still ends on who made the row and what the field started
    // as -- see `historyOrigin`.
    const row = (state.blame[blameKey(parts.entity, parts.id)] || {})[parts.field];
    if (!row) {
      // **A tip this code wrote is taken back when there is nothing to say.**
      // The project's own fields are fixed elements in `index.html`, reused by
      // every project: opening one with no history used to leave the last
      // project's tip on the box, while Alt+click -- which asks afresh -- said
      // "Nothing recorded yet". Only our own: a hint is never touched here.
      if (node.dataset.blame === "1") forgetBlame(node);
      continue;
    }
    // **Never written over a hint the field already carries.** Those teach what
    // the box is for, which outranks who last touched it -- and by the time a
    // hover has happened the text has moved to `data-tip`, so both are checked.
    // The flag is what lets this one be replaced on the next render.
    const mine = node.dataset.blame === "1";
    if (!mine && (node.title || node.getAttribute("data-tip"))) continue;
    node.dataset.blame = "1";
    node.removeAttribute("title");
    // The panel skin rather than the pill, because there are three things to
    // say and a run-on line would say none of them: who, what moved, and how
    // much history is behind it. `adoptTip` is bypassed deliberately -- a
    // `title` here would be hoisted over the body on the next hover.
    node.setAttribute("data-tip", blameHead(row));
    node.setAttribute("data-tip-body", blameChange(row));
    node.setAttribute("data-tip-meta", blameMeta(row));
  }
}

// The `field` the server logs a row's creation under. Empty, so it can never
// collide with a column -- `db.CREATED_FIELD`, spelled the same way.
const CREATED_FIELD = "";

// What a box holds right now, in the stored form `historyValue` formats. A
// select's value is the code; every date field reads and writes ISO.
function shownValue(node) {
  return node && typeof node.value === "string" ? node.value : "";
}

// A field nobody has changed since its row was made: the value it was made with,
// as the last line of the Alt+click panel. The name is what the creation entry
// itself records, so it is said in its words.
function blameMadeWith(field, created, value) {
  if (field === "name" && created.new_value) return `Created as “${created.new_value}”`;
  if (value === "") return "Empty since it was made";
  return `Set when it was made: ${historyValue(field, value)}`;
}

// **A stored value in the words the page uses for it.** The log keeps what the
// column holds -- an ISO date, a stage code, a 0/1 tick -- and a history that
// read `2026-12-07 → 2026-12-14` beside a page that says "7 Dec 2026" made the
// reader translate. Display only: nothing reads this back.
// `done` read "closed" until amendment 18; now it is finished or closed, and
// `end_kind` beside it in the history says which.
const HISTORY_STAGE = { idea: "idea", planned: "committed", active: "committed", done: "done" };
const HISTORY_NUMBERS = ["duration_weeks", "effort_points", "velocity_override"];

function historyValue(field, value) {
  if (value === undefined || value === null || value === "") return "(empty)";
  const text = String(value);
  if (/(^|_)date$/.test(field) && /^\d{4}-\d{2}-\d{2}$/.test(text)) return longDate(text);
  if (field === "stage" && HISTORY_STAGE[text]) return HISTORY_STAGE[text];
  if (field === "tier" && TIER_LABEL[text] !== undefined) {
    return text === "0" ? TIER_LABEL[text] : `tier ${text}`;
  }
  if (field === "kind" && KIND_LABEL[text] !== undefined) return KIND_LABEL[text];
  if (field === "status" && STATUS_LABEL[text]) return STATUS_LABEL[text];
  if (field === "done") return text === "1" ? "done" : "not done";
  if (field === "achieved") return text === "1" ? "achieved" : "not achieved";
  // A templated goal reads as `Label: text` lines here as on the map, rather
  // than as its stored `##` markdown.
  if (field === "goal") return goalForTip(text) || "(empty)";
  // `2.0` is how a REAL column hands back 2; the box shows 2.
  if (HISTORY_NUMBERS.includes(field) && text.trim() !== "" && Number.isFinite(Number(text))) {
    return String(Number(text));
  }
  return text;
}

// All three parts and the flag. `clearTip` does the head, and hides the tip if
// it is the one showing; the body and meta lines are blame's own.
function forgetBlame(node) {
  delete node.dataset.blame;
  clearTip(node);
  node.removeAttribute("data-tip-body");
  node.removeAttribute("data-tip-meta");
}

function blameHead(row) {
  const who = row.author || "Somebody";
  return row.field ? `${who} changed this` : `${who} made this`;
}

// What actually moved. A creation has no old value to show, so it names what
// the row was called instead of drawing an arrow from nothing.
function blameChange(row) {
  if (!row.field) return row.new_value ? `Created as “${row.new_value}”` : "Created";
  const change = `${historyValue(row.field, row.old_value)} → ${historyValue(row.field, row.new_value)}`;
  return row.reason ? `${change} — why: ${row.reason}` : change;
}

function blameMeta(row) {
  const earlier = Math.max(0, (row.changes || 1) - 1);
  const behind = earlier === 0
    ? "no earlier change"
    : `${earlier} earlier change${earlier === 1 ? "" : "s"}`;
  return `${blameWhen(row.at)} · ${behind} · Alt+click for the history`;
}

// Whole days, in `agoText`'s words, so the history speaks the same way the
// overdue bell does. Anything inside a day is "today" rather than a count of
// hours: this answers "who do I go and ask", not "how long ago exactly".
function blameWhen(at) {
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return "at some point";
  const days = daysBetween(when, new Date());
  if (days <= 0) return "today";
  return `${agoText(days)} ago`;
}

// --- a sprint file's older selves -------------------------------------------
//
// **About the open file, and never a list across files** -- that would be the
// activity feed Non-goals refuses. PROMPT.md amendment 9 carries the argument,
// including why there is no per-block blame here: a block is addressed by its
// index, and the index moves when anybody inserts above it.
//
// The template has no history. It is tracked by git, which is a better one.

async function openSprintHistory() {
  const window_ = $("history-window");
  const list = $("history-window-list");
  if (!window_ || !list) return;
  list.textContent = "";
  $("history-window-diff").textContent = "";
  $("history-window-tally").textContent = "";
  $("history-window-title").textContent =
    `${state.sprint.name || "This file"} — earlier versions`;
  window_.hidden = false;

  if (isTemplate(state.sprint.number)) {
    list.appendChild(element("span", "history-empty",
      "The template is tracked by git, which already keeps its history."));
    return;
  }

  let versions = [];
  try {
    versions = (await api(`/api/sprints/${state.sprint.number}/history`)).versions || [];
  } catch (_) {
    list.appendChild(element("span", "history-empty", "Could not read the history."));
    return;
  }
  if (!versions.length) {
    list.appendChild(element("span", "history-empty",
      "No save recorded yet. The next one starts it."));
    return;
  }
  for (const version of versions) list.appendChild(sprintHistoryPick(version));
  // Open on the newest, because a window that opens empty makes you press twice
  // to learn anything.
  const first = versions.find((version) => version.snapshot);
  if (first) showSprintDiff(first);
}

// Who made a version, in the words the rest of the app uses for an unknown name.
function versionAuthors(version) {
  const named = (version.authors || []).map((one) => one || "Somebody");
  if (named.length <= 1) return named[0] || "Somebody";
  if (named.length === 2) return `${named[0]} and ${named[1]}`;
  return `${named[0]} and ${named.length - 1} others`;
}

function closeSprintHistory() {
  const window_ = $("history-window");
  if (window_) window_.hidden = true;
}

function sprintHistoryPick(version) {
  const pick = element("button", "history-pick");
  pick.type = "button";
  pick.dataset.snapshot = version.snapshot || "";
  // The saves that went into this version, because "1 save" and "9 saves" are
  // different things to be looking at and the summary of the last one alone
  // does not say which this is.
  const saves = version.saves > 1 ? `${version.saves} saves` : version.summary || "saved";
  pick.appendChild(element("span", "history-change", saves));
  pick.appendChild(element("span", "history-who",
    `${versionAuthors(version)} · ${blameWhen(version.at)}`));
  // A version whose copy the cap has dropped still says who saved and when.
  // What it no longer offers is the document, because there is not one to offer.
  if (!version.snapshot) {
    pick.appendChild(element("span", "history-empty", "No longer kept."));
    pick.disabled = true;
    return pick;
  }
  pick.onclick = () => showSprintDiff(version);
  return pick;
}

// **What this version's own saves changed** (decided 2026-12-11): the copy
// against the one taken after it, or the file now for the newest. Every entry
// used to be compared with the file now, so the newest edit showed under every
// name and nobody's own change was under theirs -- a copy is the file *before*
// the saves listed with it. What putting the copy back would undo is a
// different question, asked by the restore button and answered in its
// confirmation, from the same read so the two cannot describe different "nows".
async function showSprintDiff(version) {
  const pane = $("history-window-diff");
  const tally = $("history-window-tally");
  if (!pane) return;
  for (const pick of document.querySelectorAll(".history-pick")) {
    pick.classList.toggle("active", pick.dataset.snapshot === version.snapshot);
  }
  pane.textContent = "";
  tally.textContent = "";

  let payload = null;
  try {
    payload = await api(
      `/api/sprints/${state.sprint.number}/history/${encodeURIComponent(version.snapshot)}`);
  } catch (_) {
    pane.appendChild(element("div", "diff-none", "Could not read that version."));
    return;
  }
  const counts = payload.change_tally || { added: 0, dropped: 0 };
  tally.textContent = `${versionAuthors(version)} added ${counts.added} line(s) `
    + `and removed ${counts.dropped} in ${version.saves > 1 ? `${version.saves} saves` : "this save"}`;

  const rows = payload.change || [];
  if (!rows.some((row) => row.kind === "add" || row.kind === "drop")) {
    pane.appendChild(element("div", "diff-none",
      "These saves left the file as they found it."));
  } else {
    for (const row of rows) pane.appendChild(diffRow(row));
  }

  const undo = payload.tally || { added: 0, dropped: 0 };
  const differs = undo.added > 0 || undo.dropped > 0;
  const actions = element("div", "history-actions");
  actions.style.padding = "12px";
  const restore = element("button", "history-restore", "Put the file back as it was before these saves");
  restore.type = "button";
  restore.disabled = !differs;
  restore.title = differs
    ? "Undoes these saves and every one after them. What is there now is kept as another version."
    : "The file is already as it was before these saves.";
  restore.onclick = () => restoreSprint(version, undo);
  actions.appendChild(restore);
  pane.appendChild(actions);
}

function diffRow(row) {
  const line = element("div", `diff-row diff-${row.kind}`);
  if (row.kind === "skip") {
    line.appendChild(element("span", "diff-no", ""));
    line.appendChild(element("span", "diff-no", ""));
    line.appendChild(element("span", "diff-text",
      `${row.hidden} unchanged line(s)`));
    return line;
  }
  line.appendChild(element("span", "diff-no",
    row.old_line === null ? "" : String(row.old_line)));
  line.appendChild(element("span", "diff-no",
    row.new_line === null ? "" : String(row.new_line)));
  // `textContent`, never `innerHTML`: these are lines out of a file somebody
  // types markdown and HTML islands into.
  line.appendChild(element("span", "diff-text", row.text || " "));
  return line;
}

// **Confirmed, because it overwrites a file somebody may be typing in.** The
// restore is a save like any other -- it snapshots what it replaces first, so
// this is undoable, which is what the message says rather than implying.
async function restoreSprint(version, undo = { added: 0, dropped: 0 }) {
  // Said in numbers, because putting a copy back undoes every save after it --
  // other people's included -- and "the version from Tuesday" does not say so.
  const answer = confirm(
    `Put ${state.sprint.name} back as it was before the saves by `
    + `${versionAuthors(version)} ${blameWhen(version.at)}?\n\n`
    + `Against the file as it is now, ${undo.dropped} line(s) would come back `
    + `and ${undo.added} would go -- this undoes these saves and every one after them.\n\n`
    + "What is in the file now is kept as another version, so this can be undone.");
  if (!answer) return;
  try {
    await api(`/api/sprints/${state.sprint.number}/restore`, {
      method: "POST",
      body: JSON.stringify({ name: version.snapshot }),
    });
  } catch (failure) {
    showToast(failure.message || "The restore did not land.");
    return;
  }
  closeSprintHistory();
  await loadSprintFile(state.sprint.number);
  renderSprintView();
  showToast("Restored. The version you replaced is kept in the history.");
}

// --- one field's history ----------------------------------------------------
//
// **Per field, opened against the field.** Deliberately not a list of what
// changed across the plan today: that is the activity feed non-negotiable 7
// refuses, and the difference is whether you have to be looking at the thing to
// be told about it.
//
// Alt+click rather than a control drawn in the cell, because the ask on
// 2026-09-09 was explicit that this must not add furniture to a plan full of
// boxes -- the hint says the gesture, and nothing is drawn until it is used.

async function openHistory(node) {
  const parts = blameParts(node);
  const panel = $("history-panel");
  if (!parts || !panel) return;
  panel.textContent = "";
  panel.appendChild(element("span", "history-title",
    parts.field ? `${labelOfField(parts.field)} — every change` : "This row"));
  panel.hidden = false;
  placeHistory(panel, node);

  let rows = [];
  let keepDays = 0;
  try {
    const payload = await api(
      `/api/versions/${parts.entity}/${parts.id}?field=${encodeURIComponent(parts.field)}`);
    rows = payload.rows || [];
    keepDays = Number(payload.keep_days) || 0;
  } catch (_) {
    // Same bargain the tips make: nobody asked for this beyond the press, so a
    // failed read says so in the panel rather than throwing a toast over the plan.
  }
  // Where the field started, as the last line. Read off the creation entry the
  // tips already hold rather than asked for again.
  const created = (state.blame[blameKey(parts.entity, parts.id)] || {})[CREATED_FIELD];
  if (!rows.length && !created) {
    panel.appendChild(element("span", "history-empty", "Nothing recorded yet."));
    placeHistory(panel, node);
    return;
  }
  for (const row of rows) {
    const line = element("div", "history-row");
    line.appendChild(historyChange(row));
    line.appendChild(element("span", "history-who",
      `${row.author || "Somebody"} · ${blameWhen(row.at)}`));
    if (row.reason) line.appendChild(element("span", "history-why", `why: ${row.reason}`));
    panel.appendChild(line);
  }
  if (created) {
    const line = element("div", "history-row");
    line.appendChild(element("span", "history-change",
      historyOrigin(parts.field, created, rows, shownValue(node), keepDays)));
    line.appendChild(element("span", "history-who",
      `${created.author || "Somebody"} · ${blameWhen(created.at)}`));
    panel.appendChild(line);
  }
  placeHistory(panel, node);
}

// What the field held when its row was made. With changes since, that is the
// oldest change's "before" -- every write is logged, so nothing came between.
//
// **Only when nothing in between can be missing**, and two things can hide it.
// A full page of rows may not reach back that far. And the prune drops changes
// older than `keepDays` bar the newest per field, while the creation entry --
// the newest of its own -- always survives: for a row made before the window,
// the oldest change still listed may be from the middle of its life. Either
// way it says only that the row was made, rather than naming a value it cannot
// vouch for. `keepDays` 0 means nothing is ever pruned.
const VERSION_LOG_LIMIT = 200;
const DAY_MS = 24 * 60 * 60 * 1000;

function historyOrigin(field, created, rows, value, keepDays = 0, now = Date.now()) {
  if (field === "name" && created.new_value) return `Created as “${created.new_value}”`;
  if (rows.length >= VERSION_LOG_LIMIT) return "Made";
  const madeAt = new Date(created.at).getTime();
  if (keepDays > 0 && !(madeAt >= now - keepDays * DAY_MS)) return "Made";
  if (!rows.length) return blameMadeWith(field, created, value);
  const first = rows[rows.length - 1].old_value;
  return first === "" ? "Made with this empty" : `Made with ${historyValue(field, first)}`;
}

// Built from spans rather than one string so the replaced value can be struck
// through -- two values of similar length in one colour read as one sentence.
function historyChange(row) {
  const change = element("span", "history-change");
  if (!row.field) {
    change.textContent = row.new_value ? `Created as “${row.new_value}”` : "Created";
    return change;
  }
  change.appendChild(element("span", "history-was", historyValue(row.field, row.old_value)));
  change.appendChild(element("span", null, " → "));
  change.appendChild(element("span", "history-now", historyValue(row.field, row.new_value)));
  return change;
}

// Under the field, pulled back inside the viewport. Measured after the content
// lands, which is why every caller runs it again once the rows are in.
function placeHistory(panel, node) {
  const box = node.getBoundingClientRect();
  const own = panel.getBoundingClientRect();
  const left = Math.max(TIP_EDGE,
    Math.min(box.left, window.innerWidth - own.width - TIP_EDGE));
  const below = box.bottom + TIP_GAP;
  const top = below + own.height > window.innerHeight - TIP_EDGE
    ? Math.max(TIP_EDGE, box.top - TIP_GAP - own.height)
    : below;
  panel.style.left = `${left}px`;
  panel.style.top = `${top}px`;
}

function closeHistory() {
  const panel = $("history-panel");
  if (panel) panel.hidden = true;
}

// The column heading a field is drawn under, where there is one to borrow, so
// the panel names the box in the words already on screen.
const FIELD_LABELS = {
  name: "Name", description: "Description", goal: "Goal",
  start_date: "Start date", target_date: "Target date",
  duration_weeks: "Weeks", effort_points: "Points", status: "Status",
  stage: "Stage", track: "Track", tier: "Tier", kind: "Kind",
  velocity_override: "Velocity", done: "Done", achieved: "Achieved",
  end_kind: "How it ended", end_note: "Ending note", end_cause: "Cause",
};

function labelOfField(field) {
  return FIELD_LABELS[field] || field.replace(/_/g, " ");
}

// One delegated pair, so a field drawn by any render gets this for free.
function watchHistory() {
  document.addEventListener("click", (event) => {
    const node = event.target && typeof event.target.closest === "function"
      ? event.target.closest("[data-presence]")
      : null;
    if (event.altKey && node && blameParts(node)) {
      // Alt+click would otherwise put the caret in the box behind the panel.
      event.preventDefault();
      openHistory(node);
      return;
    }
    if (!event.target || !event.target.closest("#history-panel")) closeHistory();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    closeHistory();
    closeSprintHistory();
  });
}

// The Sprint tab's own line, which is the high-value one: it is the highest
// collision surface in the app, and seeing that somebody is in this fortnight
// before you open it is social locking -- cheaper and more honest than a lock.
function drawSprintPresence(others) {
  const line = $("sprint-presence");
  if (!line) return;
  const here = others.filter((user) => user.view === "sprint"
    && String(user.key) === String(state.sprint.number));
  line.textContent = "";
  line.hidden = here.length === 0;
  for (const user of here) {
    // Everybody here is already in this file, so the press is worth making only
    // when they are in a block -- otherwise it would scroll nowhere.
    line.appendChild(presenceJumpBadge(user, user.field
      ? `${user.name} has this file open. Press to go to where they are.`
      : `${user.name} has this file open`));
  }
}

// A refresh must never eat what is being typed. `loadPlan()` rebuilds the phase
// table, and Chrome fires `blur` on a focused element that gets removed -- which
// is the handler that *saves the field*. So an unguarded live refresh does not
// merely interrupt: it can save a half-typed value or throw it away. Hold it
// while something in the open view has focus, and run it on blur.
//
// **And ask again when the read comes back, before drawing.** The read is not
// instant, and leaving one box is usually clicking into the next: a refresh
// released by Track's blur landed with the caret already in Owner, and the
// redraw wrote `.value` into Owner. A script's write into a focused box resets
// what the browser compares against, so leaving it fired no `change` -- the save
// -- and that edit was silently never written. So each loader takes `held`, asks
// it once its reads are back, and keeps and draws nothing if a box has the caret;
// the refresh is owed again and runs on that box's blur. The one await left
// between that question and the draw is an open "move the later items too?"
// offer re-asking the server, which is rare and local.
const LIVE_EDITABLE = "input, textarea, select, [contenteditable='true']";

function editableWithFocus() {
  const active = document.activeElement;
  if (!active || typeof active.closest !== "function") return null;
  if (!active.matches(LIVE_EDITABLE)) return null;
  return active.closest("#workspace, #portfolio-view, #map-view, #sprint-view");
}

function liveRefresh() {
  if (editableWithFocus()) {
    state.live.pending = true;
    watchForBlur();
    return;
  }
  // One read at a time. A burst of edits from two other people is one reload,
  // and the last one wins rather than three overlapping loads racing to render.
  if (state.live.loading) {
    state.live.pending = true;
    return;
  }
  state.live.pending = false;
  state.live.loading = true;
  reloadCurrentView(editableWithFocus).then((drawn) => {
    state.live.loading = false;
    // Held under a caret that arrived while reading: owed, and `liveRefresh`
    // arms the blur that pays it.
    if (drawn === false) state.live.pending = true;
    if (state.live.pending) liveRefresh();
  });
}

function watchForBlur() {
  const active = document.activeElement;
  if (state.live.watching === active) return;
  state.live.watching = active;
  active.addEventListener("blur", () => {
    state.live.watching = null;
    if (state.live.pending) liveRefresh();
  }, { once: true });
}

// False when `held` said a box had the caret once the reads were back, so
// nothing was kept or drawn and the refresh is still owed.
async function reloadCurrentView(held) {
  try {
    if (state.view === "portfolio") {
      if (await loadPortfolio(held) === false) return false;
    } else if (state.view === "map") {
      if (await loadGraph(held) === false) return false;
    } else if (state.view === "sprint") {
      const wanted = state.live.sprintReload;
      state.live.sprintReload = null;
      // The listing always refreshes -- naming the files on disk touches nothing
      // anyone is typing. The open document only if it is still the same file and
      // still has nothing unsaved: both can have changed while the refresh was
      // held under a cursor.
      await loadSprints();
      if (wanted !== null && wanted === state.sprint.number && !sprintHasUnsavedWork()) {
        if (held && held()) {
          state.live.sprintReload = wanted;
          return false;
        }
        await loadSprintFile(wanted);
        renderSprintView();
      }
    } else if (state.projects.length) {
      const before = planRowSignatures();
      if (await loadPlan(held) === false) return false;
      flashChangedRows(before);
    } else {
      await loadProjects();  // the first project somebody else created
    }
    renderTopbar();
    // Every write announces itself to every page, this one included, so this is
    // the one hook the count needs: somebody else moving a date and you closing
    // a phase both arrive here.
    refreshLate();
  } catch (_) {
    // A failed read is not worth a toast: it was not asked for, and the next
    // message -- or the reconnect -- comes back to it.
  }
}

// A value that changes with no explanation reads as a bug, so a row that moved
// under you washes indigo -- the same 1.6s flash a jump arriving already draws.
// It is a **diff of what this page was holding**, which is also why your own
// write never flashes at you: by the time your edit echoes back off the socket,
// the read you made after it is already the value on screen.
function planRowSignatures() {
  const found = new Map();
  if (!state.plan) return found;
  for (const phase of state.plan.phases) {
    // The phase's own signature carries its deliverables, so a tick flashes the
    // phase row as well as the deliverable's. That is right rather than sloppy:
    // the phase row prints the tally, and the tally is what just moved.
    found.set(`phase:${phase.id}`, JSON.stringify(phase));
    for (const deliverable of phase.deliverables || []) {
      found.set(`deliverable:${deliverable.id}`, JSON.stringify(deliverable));
    }
  }
  return found;
}

function flashChangedRows(before) {
  if (!before.size) return;  // nothing to compare against: the first load
  for (const [key, signature] of planRowSignatures()) {
    // Only what changed, never what arrived: a new row is already conspicuous,
    // and flashing every row of a project that was empty is noise.
    if (!before.has(key) || before.get(key) === signature) continue;
    const [kind, id] = key.split(":");
    const row = document.querySelector(`tr[data-${kind}="${id}"]`);
    if (row) flashArrival(row);
  }
}

// Drawn only when it is broken. Silence when it is working is the whole point of
// it working; silence when it is not is exactly when you want to be told.
function markLiveDown(down) {
  state.live.down = down;
  const badge = $("live-down");
  if (badge) badge.hidden = !down;
}

// Column width is measured from the container, so a resized window has to
// redraw to stay fitted. Debounced because dragging a window edge fires this
// continuously and every render rebuilds a whole chart.
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(redraw, 150);
});

// Who the gate says you are. The label is the only thing the shell knows about
// sign-in: the configuration lives in its own document, and a signed-out visitor
// never reaches this file at all -- the server redirects the page request.
async function loadSignInLabel() {
  const link = $("signin-link");
  if (!link) return;
  try {
    const status = await (await fetch("/auth/status")).json();
    state.signedInAs = status.name || "";
    if (status.armed && status.name) {
      link.textContent = status.name;
      link.title = "Signed in through Keycloak. Opens the Sign-in settings.";
    }
  } catch {
    // The label is decoration; a failed read must not stop the app booting.
  }
}

// What each V-number means, for the tooltip on a `.rule` chip. A constant, read
// once, and a failure only costs the tooltips -- every chip still draws.
async function loadRuleSummary() {
  try {
    state.ruleSummary = await api("/api/rules");
  } catch (_) {
    state.ruleSummary = {};
  }
}

bindEvents();
bindReleaseNotes();
watchPresence();
// Alt+click on any field with history. Delegated for `watchPresence`'s reason:
// every render rebuilds the boxes, and a listener per box would go with them.
watchHistory();
// The other half of presence: what a block or a cell somebody else is in
// refuses. Capture-phase and delegated on the document, so it is armed before
// the Sprint tab has drawn anything.
watchSprintLocks();
// `Ctrl+Z` in the Sprint tab. Capture-phase on the document for the same reason:
// the caret is usually inside a cell or an inline surface, and those own their own
// keydown. See `editor.js` -- the browser's own undo stack cannot survive the
// redraws that editor does, so the app keeps one.
watchSprintUndo();
// Copying a selection in the Sprint tab as markdown or as text (FR-28). On the
// document for the reason above, and so the bar survives every render.
watchSprintCopy();
watchTheClock();
// Every date input, the ones in index.html and every one a render builds, reads
// "7 Sep 2026" and opens the app's own calendar. See `watchDateFields`.
watchDateFields();
// Before the first load, so the sidebar is already the width it was left at when
// the charts measure their container -- `weekGrid` fits its columns to that
// width, so applying it after would fit them to the wrong one and need a redraw.
applySidebar(sidebarCollapsed());
restoreSession();
loadSignInLabel();
// Before the first `refreshLate`, so the chips the panel draws already have
// their tooltips rather than gaining them on the second read.
loadRuleSummary();
// Whether this deployment has the Issues tab at all. Not awaited: the tab
// unhides itself when the answer arrives, and every other tab is usable in the
// meantime. With the feature off this is the only Issues request ever made.
loadIssuesConfig();
// Not awaited: the version and the notes are furniture, and a failed read only
// leaves the logo without a number.
loadReleases();
loadProjects();
// After the first read, not before: the socket's job is to say what changed
// *since*, and its own first open deliberately reloads nothing.
connectLive();
