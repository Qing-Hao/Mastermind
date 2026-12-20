// Does a held block refuse a keystroke, and does a cell write name the right cells?
//
//   node scripts/lock_check.js        # exit 1 if anything is wrong
//
// The third of the frontend's three readings, beside `wire_check.js` and
// `css_check.js`, and for the same reason they exist: the Python tests are
// API-level and never load the page, so nothing else here executes a line of
// this. What it covers is the half of two-people-in-one-file that lives in the
// browser -- which node a hold names, what a locked one refuses, what a save owes
// as cells rather than as blocks, and which edits `Ctrl+Z` can take back without
// writing over somebody else's.
//
// It loads the real `editor.js` and `app.js` behind a stub DOM, in **one** run so
// the two share a lexical scope: `state` is a `const` in app.js and every
// function in editor.js reads it.
//
// What it cannot tell you: whether any of it looks right. An eyeball is still
// the last step.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC_DIR = path.join(__dirname, "..", "app", "static");
const read = (name) => fs.readFileSync(path.join(STATIC_DIR, name), "utf8");

// --- a DOM, only as far as the locks reach ------------------------------------

// Enough of an element for `matches`, `closest` and `dataset`, which is all the
// lock path asks of one. Deliberately not a DOM: a fuller stub would start
// reporting its own gaps as findings.
class FakeNode {
  constructor(selector, parent = null) {
    this.selector = selector;              // e.g. ".sprint-row"
    this.parent = parent;
    this.dataset = {};
    this.classes = new Set();
    this.classList = {
      add: (name) => this.classes.add(name),
      remove: (name) => this.classes.delete(name),
      contains: (name) => this.classes.has(name),
    };
  }

  child(selector) {
    return new FakeNode(selector, this);
  }

  matches(query) {
    return query.split(",").some((one) => {
      const wanted = one.trim();
      if (wanted.startsWith("[data-locked")) return this.dataset.locked === "1";
      return wanted === this.selector;
    });
  }

  closest(query) {
    let node = this;
    while (node) {
      if (node.matches(query)) return node;
      node = node.parent;
    }
    return null;
  }

  contains(other) {
    let node = other;
    while (node) {
      if (node === this) return true;
      node = node.parent;
    }
    return false;
  }
}

function stubNode() {
  const node = new Proxy(function () {}, {
    get: (target, key) => {
      if (key === Symbol.toPrimitive) return () => "";
      if (key === "then") return undefined;
      if (key === "length") return 0;
      return node;
    },
    set: () => true,
    apply: () => node,
    construct: () => node,
  });
  return node;
}

function load() {
  const node = stubNode();
  const listeners = [];

  const context = {
    document: {
      createElement: () => node,
      createElementNS: () => node,
      createTextNode: () => node,
      addEventListener: (type, handler) => listeners.push({ type, handler }),
      body: node,
      documentElement: node,
      get activeElement() { return null; },
      querySelector: () => node,
      querySelectorAll: () => [],
      getElementById: () => node,
    },
    window: { addEventListener: () => {}, matchMedia: () => node },
    console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    requestAnimationFrame: () => 0,
    fetch: () => Promise.reject(new Error("lock_check makes no requests")),
    alert: () => {}, confirm: () => false, prompt: () => null,
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    Event: class { constructor(type) { this.type = type; } },
    CustomEvent: class { constructor(type) { this.type = type; } },
    Blob: class {}, FormData: class {},
    URL: { createObjectURL: () => "", revokeObjectURL: () => {} },
    navigator: { clipboard: { writeText: () => Promise.resolve() } },
    WebSocket: class { constructor() { this.readyState = 3; } },
    CSS: { escape: (value) => value },
  };
  context.globalThis = context;
  vm.createContext(context);

  const app = read("app.js");
  const boot = app.lastIndexOf("loadProjects();");
  if (boot === -1) throw new Error("lock_check: no loadProjects() boot call found");

  // What the checks below reach for. Everything here is a top-level `function` or
  // `const` of one of the two files, so this is a handle rather than a copy.
  const probe = `globalThis.probe = {
    state, sprintCellField, sprintLocked, sprintTableHeld, setSprintLocked,
    lockField, releaseField, copyGrid, diskBlocks, sameGridShape, changedCells,
    sprintCellWrites, sprintSplices, currentPlace, SPRINT_UNSAVED,
    applyRemoteSprintCells, refuseSprintWrite, SPRINT_REFUSAL_LIMIT,
    sprintUndo, pushSprintUndo, sealSprintUndo, clearSprintUndo, undoBlocks,
    undoRun, undoSprintEdit, redoSprintEdit, insertGridRow, adoptSprintBlocks,
    totalRow, columnTotal, totalMenuItems, addTotalRow, moveGridRow, editSprintCell,
    isShortCell, sprintOutline,
    goalBoxes, composeGoal, carryGoalTyping, keepGoalDraft, applyGoalDraft,
    commitSprintBlock,
  };`;

  vm.runInContext(
    [read("editor.js"), app.slice(0, boot), probe].join("\n"),
    context,
    { filename: "sprint-frontend.js" },
  );
  return { probe: context.probe, listeners, context };
}

// --- the checks ---------------------------------------------------------------

let failures = 0;

function check(name, condition, detail) {
  if (condition) return;
  failures += 1;
  console.log(`  FAIL  ${name}${detail ? ` -- ${detail}` : ""}`);
}

const CAPACITY = {
  head: ["Person", "Days", "Notes"],
  align: ["", "right", ""],
  rows: [["@qh", "10", "on leave"], ["@sam", "8", ""]],
};

async function run() {
  const { probe, listeners, context } = load();
  const { state } = probe;
  state.sprint.number = 7;

  // --- what a hold names ------------------------------------------------------

  check("a block key is the file and the position",
    probe.sprintCellField(12, -1, 0) === "sprint:7:12:cell:-1:0",
    probe.sprintCellField(12, -1, 0));
  check("a cell key is the block key plus its coordinates",
    probe.sprintCellField(12, 3, 1) === "sprint:7:12:cell:3:1");

  // --- what a lock does to a node ---------------------------------------------

  const row = new FakeNode(".sprint-row");
  probe.lockField(row);
  check("locking a sprint row flags it", row.dataset.locked === "1");
  check("locking a sprint row marks it held", row.classes.has("presence-locked"));
  probe.releaseField(row);
  check("releasing a sprint row unflags it", row.dataset.locked === undefined);

  const host = new FakeNode(".sprint-cell-host");
  probe.lockField(host);
  check("locking a cell flags the cell", host.dataset.locked === "1");

  const inside = host.child(".sprint-cell-view");
  check("a node inside a locked cell reads as locked", probe.sprintLocked(inside));
  check("a node outside every lock does not",
    !probe.sprintLocked(new FakeNode(".sprint-block")));

  // --- what a locked node refuses ---------------------------------------------

  const refused = listeners.filter((one) =>
    ["mousedown", "click", "keydown", "dragstart", "paste", "beforeinput"].includes(one.type));
  check("the lock guard is armed on every gesture that edits", refused.length >= 6,
    `${refused.length} listeners`);

  const fired = (target, type) => {
    let prevented = false;
    const event = {
      type,
      target,
      preventDefault: () => { prevented = true; },
      stopPropagation: () => {},
    };
    for (const one of refused) if (one.type === type) one.handler(event);
    return prevented;
  };

  check("a keystroke inside a locked cell is refused", fired(inside, "beforeinput"));
  check("a press inside a locked cell is refused", fired(inside, "mousedown"));
  check("a link inside a locked cell is still followed",
    !fired(inside.child("a"), "click"));
  const open = new FakeNode(".sprint-cell-host").child(".sprint-cell");
  check("a keystroke in a cell nobody holds is untouched", !fired(open, "beforeinput"));

  // --- structure waits for the cells somebody is in ---------------------------

  state.presence.me = 1;
  state.presence.users = [
    { id: 1, holding: "sprint:7:4:cell:0:0" },
    { id: 2, holding: "sprint:7:4:cell:1:2" },
  ];
  check("a table with somebody else in a cell holds its structure",
    probe.sprintTableHeld(4));
  check("a table only this page is in does not", !probe.sprintTableHeld(9));
  state.presence.users = [{ id: 1, holding: "sprint:7:4:cell:0:0" }];
  check("your own hold never blocks your own structural edit",
    !probe.sprintTableHeld(4));

  // --- the disk snapshot ------------------------------------------------------

  const live = [{ raw: "| a |", gap: "\n\n", table: CAPACITY }];
  const disk = probe.diskBlocks(live);
  live[0].table.rows[0][1] = "12";
  check("the disk snapshot keeps the grid the file had",
    disk[0].table.rows[0][1] === "10", disk[0].table.rows[0][1]);
  check("the disk snapshot carries no table for a block that is not one",
    probe.diskBlocks([{ raw: "text", gap: "\n\n" }])[0].table === null);

  // --- what a save owes as cells ---------------------------------------------

  const was = probe.copyGrid(CAPACITY);
  const now = probe.copyGrid(CAPACITY);
  now.rows[1][2] = "back Tue";
  check("one edited cell is one cell write",
    JSON.stringify(probe.changedCells(was, now))
      === JSON.stringify([{ r: 1, c: 2, expect: "", text: "back Tue" }]));

  const spelled = probe.copyGrid(CAPACITY);
  spelled.rows[0][2] = "on<br>leave";
  const typed = probe.copyGrid(CAPACITY);
  typed.rows[0][2] = "on\nleave";
  check("a break spelled two ways is not a change",
    probe.changedCells(spelled, typed).length === 0);

  check("a row arriving is not a cell write",
    !probe.sameGridShape(was, { ...now, rows: [...now.rows, ["", "", ""]] }));
  check("an alignment change is not a cell write",
    !probe.sameGridShape(was, { ...now, align: ["", "", "right"] }));

  const writes = probe.sprintCellWrites(
    [{ raw: "| a |", gap: "\n", table: was }],
    [{ raw: "| a |", gap: "\n", table: now }],
  );
  check("a cell write names the table by its header",
    writes.length === 1 && writes[0].at === 0
    && writes[0].head.join("|") === "Person|Days|Notes",
    JSON.stringify(writes));
  check("a table nobody touched owes nothing",
    probe.sprintCellWrites(
      [{ raw: "| a |", gap: "\n", table: was }],
      [{ raw: "| a |", gap: "\n", table: probe.copyGrid(was) }],
    ).length === 0);

  // --- somebody else's cell, arriving -----------------------------------------
  //
  // The case the cell door was cut for: their cell and this page's in one grid,
  // which the splice path has to refuse because the block it replaces is a block
  // this page is inside.

  const grid = probe.copyGrid(CAPACITY);
  state.sprint.blocks = [{ index: 0, type: "table", raw: "| old |", gap: "\n\n", table: grid }];
  state.sprint.disk = probe.diskBlocks(state.sprint.blocks);
  state.sprint.mtime = 1;
  grid.rows[0][2] = "mine, unsaved";

  const landed = probe.copyGrid(CAPACITY);
  landed.rows[1][1] = "6";
  const applied = probe.applyRemoteSprintCells({
    key: 7,
    mtime: 2,
    splice: {
      at: 0,
      expect: ["| old |"],
      blocks: [{ raw: "| new |", html: "", table: landed }],
      cells: [{ r: 1, c: 1, expect: "8", text: "6" }],
    },
  });
  check("a remote cell write merges into a grid this page is editing", applied);
  check("their cell lands", grid.rows[1][1] === "6", grid.rows[1][1]);
  check("the cell this page is typing in is left alone",
    grid.rows[0][2] === "mine, unsaved", grid.rows[0][2]);
  check("the disk snapshot moves to what the file now says",
    state.sprint.disk[0].raw === "| new |");
  check("and so does the mtime, so the echo of it is ignored", state.sprint.mtime === 2);
  check("the table is no longer flagged for re-serialising",
    state.sprint.blocks[0].tableEdited === false);
  check("what this page still owes is still owed",
    probe.sprintCellWrites(state.sprint.disk, state.sprint.blocks).length === 1);

  const elsewhere = probe.applyRemoteSprintCells({
    key: 9,
    mtime: 3,
    splice: { at: 0, expect: ["| old |"], blocks: [{ raw: "x", table: landed }], cells: [] },
  });
  check("a cell write for another file is not applied here", !elsewhere);

  // --- the wall is gone -------------------------------------------------------

  check("a refused write is no longer a state the editor sits in",
    !probe.SPRINT_UNSAVED.has("conflict"));

  // A refusal takes the file as it stands and keeps saving. What stops it is a
  // run of them: a splice two places in the file answer word for word is refused
  // however often it is asked, and a timer retrying that would ask forever.
  const refusal = (text) => ({
    status: 409,
    message: text,
    detail: { current: { mtime: 9, blocks: [{ index: 0, type: "paragraph", raw: "theirs", gap: "\n\n" }] } },
  });

  // Nobody has a caret anywhere, so every block takes the file's version -- the
  // answer a project field gives, and the reason nothing is left owed after it.
  state.sprint.editing = null;
  state.sprint.blocks = [{ index: 0, type: "paragraph", raw: "mine", gap: "\n\n" }];
  state.sprint.disk = probe.diskBlocks([{ raw: "was", gap: "\n\n" }]);
  state.sprint.refusals = 0;
  probe.refuseSprintWrite(refusal("Somebody got there first."));
  check("a refusal takes the file as it stands", state.sprint.mtime === 9);
  check("a block nobody is in takes their version",
    state.sprint.blocks[0].raw === "theirs", state.sprint.blocks[0].raw);
  check("so nothing is left owed", state.sprint.status === "saved", state.sprint.status);
  check("and the run is cleared", state.sprint.refusals === 0);

  // A block with a caret in it keeps what is being typed, so this page still
  // owes a write -- and if that write keeps being refused, the retrying stops.
  state.sprint.refusals = 0;
  state.sprint.editing = 0;
  for (let attempt = 1; attempt <= probe.SPRINT_REFUSAL_LIMIT; attempt += 1) {
    state.sprint.blocks = [{ index: 0, type: "paragraph", raw: "still mine", gap: "\n\n" }];
    state.sprint.disk = probe.diskBlocks([{ raw: "theirs", gap: "\n\n" }]);
    probe.refuseSprintWrite(refusal("Somebody got there first."));
    if (attempt === 1) {
      check("the block being typed in keeps what is in it",
        state.sprint.blocks[0].raw === "still mine", state.sprint.blocks[0].raw);
    }
    if (attempt < probe.SPRINT_REFUSAL_LIMIT) {
      check(`refusal ${attempt} keeps saving`, state.sprint.status === "dirty",
        state.sprint.status);
    }
  }
  check("a run of refusals stops retrying and says so",
    state.sprint.status === "failed", state.sprint.status);
  check("and the message is the one the server gave",
    state.sprint.error === "Somebody got there first.", state.sprint.error);

  // --- taking an edit back ----------------------------------------------------
  //
  // The stack is snapshot pairs, so what is worth checking is the pairing rather
  // than the keystroke: that one gesture is one entry, that a gesture which
  // changed nothing is not an entry at all, and that an entry the document has
  // moved past is refused rather than forced over somebody else's work.

  const document3 = () => [
    { index: 0, type: "paragraph", raw: "one", gap: "\n\n", html: "" },
    { index: 1, type: "table", raw: "| a |", gap: "\n\n", html: "", table: probe.copyGrid(CAPACITY) },
    { index: 2, type: "paragraph", raw: "three", gap: "\n", html: "" },
  ];

  const reset = () => {
    state.sprint.number = 7;
    state.sprint.editing = null;
    state.sprint.editingLine = null;
    state.sprint.blocks = document3();
    state.sprint.disk = probe.diskBlocks(state.sprint.blocks);
    probe.clearSprintUndo(7);
  };

  const liveGrid = () => state.sprint.blocks[1].table;

  // A cell visit is the boundary, so the edit inside it is one entry -- and the
  // grid rather than the block's stale `raw` is what the pair is compared on.
  reset();
  probe.pushSprintUndo();
  liveGrid().rows[1][2] = "back Tue";
  probe.undoSprintEdit();
  check("a cell edit undoes to what the cell held",
    liveGrid().rows[1][2] === "", `"${liveGrid().rows[1][2]}"`);
  check("the block either side of it is untouched",
    state.sprint.blocks[0].raw === "one" && state.sprint.blocks[2].raw === "three");
  check("a restored table is flagged, so the grid and not the stale raw reaches the file",
    state.sprint.blocks[1].tableEdited === true);

  probe.redoSprintEdit();
  check("and a redo puts it back", liveGrid().rows[1][2] === "back Tue",
    liveGrid().rows[1][2]);

  // A restore hands out a copy and never the snapshot itself: an entry can be
  // restored twice, and a grid passed by reference would then be typed into.
  probe.undoSprintEdit();
  liveGrid().rows[1][2] = "scribbled on";
  check("a restored grid is a copy, not the snapshot itself",
    probe.sprintUndo.undone[0].before[1].table.rows[1][2] === "",
    probe.sprintUndo.undone[0].before[1].table.rows[1][2]);

  // A structural edit is one entry however many cells it moves -- the range comes
  // out of the diff, so nothing had to declare it.
  reset();
  probe.insertGridRow(state.sprint.blocks[1], 0);
  check("a row insert happened", liveGrid().rows.length === 3);
  probe.undoSprintEdit();
  check("a structural edit undoes as one entry", liveGrid().rows.length === 2,
    `${liveGrid().rows.length} rows`);
  check("and the stack is empty after it", probe.sprintUndo.done.length === 0);

  // Two boundaries with nothing between them is one entry: the first recorded
  // nothing and is dropped rather than kept as a Ctrl+Z that appears to do nothing.
  reset();
  probe.pushSprintUndo();
  probe.pushSprintUndo();
  check("a boundary that changed nothing is not an entry",
    probe.sprintUndo.done.length === 1, `${probe.sprintUndo.done.length} entries`);
  liveGrid().rows[1][0] = "@ada";
  probe.undoSprintEdit();
  check("so entering a cell and then pasting into it undoes once",
    liveGrid().rows[1][0] === "@sam" && probe.sprintUndo.done.length === 0,
    liveGrid().rows[1][0]);

  // The one thing this must never do quietly. Their write closes the boundary, so
  // the entry describes only this page's edit -- and the block it names no longer
  // holds it, so the undo is refused rather than written over them.
  reset();
  probe.pushSprintUndo();
  state.sprint.blocks[0].raw = "mine";
  probe.sealSprintUndo();
  state.sprint.blocks[0].raw = "theirs";
  probe.undoSprintEdit();
  check("an edit somebody else has since changed cannot be taken back",
    state.sprint.blocks[0].raw === "theirs", state.sprint.blocks[0].raw);

  // A stale entry does not wall off the ones under it.
  reset();
  probe.pushSprintUndo();
  state.sprint.blocks[2].raw = "three, edited";
  probe.pushSprintUndo();
  state.sprint.blocks[0].raw = "mine";
  probe.sealSprintUndo();
  state.sprint.blocks[0].raw = "theirs";
  probe.undoSprintEdit();
  check("the entry under a stale one is still reachable",
    state.sprint.blocks[2].raw === "three" && state.sprint.blocks[0].raw === "theirs",
    `${state.sprint.blocks[2].raw} / ${state.sprint.blocks[0].raw}`);

  // A fresh edit is a different document, so what was undone is not coming back.
  reset();
  probe.pushSprintUndo();
  liveGrid().rows[1][0] = "@ada";
  probe.undoSprintEdit();
  check("an undo leaves something to redo", probe.sprintUndo.undone.length === 1);
  probe.pushSprintUndo();
  check("and a fresh edit empties the redo stack", probe.sprintUndo.undone.length === 0);

  // The stack belongs to one open file.
  reset();
  probe.pushSprintUndo();
  liveGrid().rows[1][0] = "@ada";
  state.sprint.number = 8;
  probe.pushSprintUndo();
  check("a stack of another file's snapshots is dropped",
    probe.sprintUndo.done.length === 1 && probe.sprintUndo.key === 8,
    `${probe.sprintUndo.done.length} entries, key ${probe.sprintUndo.key}`);

  // The file taken as it stands. The stack survives -- this runs on an ordinary
  // refusal, and clearing here emptied it after most saves -- but the boundary
  // closes, so what the file turned out to hold is nobody's edit.
  reset();
  probe.pushSprintUndo();
  liveGrid().rows[1][0] = "@ada";
  probe.adoptSprintBlocks(document3());
  check("an ordinary refusal seals the boundary and keeps the stack",
    probe.sprintUndo.done.length === 1 && !!probe.sprintUndo.done[0].after);
  probe.undoSprintEdit();
  check("and the entry it sealed still undoes",
    liveGrid().rows[1][0] === "@sam", liveGrid().rows[1][0]);

  // A refusal that changed the document's length is the one case a per-entry
  // check cannot see, because then every index means something else.
  reset();
  probe.pushSprintUndo();
  liveGrid().rows[1][0] = "@ada";
  probe.adoptSprintBlocks(document3().slice(0, 2));
  check("a refusal that changed the document's length clears the stack",
    probe.sprintUndo.done.length === 0 && probe.sprintUndo.undone.length === 0,
    `${probe.sprintUndo.done.length} entries`);

  // The range one entry covers, on its own: the common head and tail trimmed, the
  // same walk a save does.
  const before = probe.undoBlocks(document3());
  const after = probe.undoBlocks(document3());
  after[1].table.rows[0][0] = "@ada";
  const run = probe.undoRun(before, after);
  check("an entry's range is the blocks that changed and no others",
    run.head === 1 && run.was.length === 1 && run.now.length === 1,
    `head ${run.head}, ${run.was.length} -> ${run.now.length}`);

  // The one comparison that had to be got right: a table's markdown is derived, so
  // a save that only reformatted it is not an edit anybody can take back.
  const padded = probe.undoBlocks(document3());
  padded[1].raw = "| Person | Days | Notes |\n| --- | ---: | --- |\n";
  check("a table reformatted by a save is not a change",
    probe.undoRun(before, padded).was.length === 0,
    JSON.stringify(probe.undoRun(before, padded).was));
  check("but a paragraph rewritten is",
    probe.undoRun(before, probe.undoBlocks(
      document3().map((b, i) => (i === 0 ? { ...b, raw: "one, edited" } : b)),
    )).was.length === 1);

  // **A paragraph edit and the cell clicked into next undid as one** (2026-12-20).
  // A block commits on blur and is split by the server before its blocks change,
  // and the click that blurred it enters the cell while that split is in the air.
  // The cell's boundary sealed the commit's entry before anything had changed, so
  // it was dropped -- and the cell's entry, opened on the document before the
  // paragraph landed, took both back at once. Driven here in that order: the
  // split is answered only after the cell has been entered.
  reset();
  let answerSplit = null;
  context.fetch = () => new Promise((resolve) => { answerSplit = resolve; });
  const committed = probe.commitSprintBlock(0, "one, edited");
  probe.pushSprintUndo();                    // the click lands in a cell
  answerSplit({
    ok: true,
    status: 200,
    json: async () => ({ blocks: [{ type: "paragraph", raw: "one, edited", gap: "\n\n", html: "" }] }),
  });
  await committed;
  context.fetch = () => Promise.reject(new Error("lock_check makes no requests"));
  liveGrid().rows[1][0] = "@ada";            // typed in the cell
  probe.pushSprintUndo();                    // and clicked away
  probe.undoSprintEdit();
  check("one Ctrl+Z after a paragraph and then a cell takes back only the cell",
    liveGrid().rows[1][0] === "@sam" && state.sprint.blocks[0].raw === "one, edited",
    `cell "${liveGrid().rows[1][0]}", paragraph "${state.sprint.blocks[0].raw}"`);
  probe.undoSprintEdit();
  check("and the second takes back the paragraph",
    state.sprint.blocks[0].raw === "one" && liveGrid().rows[1][0] === "@sam",
    `cell "${liveGrid().rows[1][0]}", paragraph "${state.sprint.blocks[0].raw}"`);

  // **And what is typed in that cell has to land at all** (2026-12-20). The
  // commit ends with a render, the render draws every cell as a view, and the
  // cell the click had opened went with it -- the caret fell to the page, and the
  // typing after it reached neither the grid nor the file. The cell is opened
  // again after the render, found by its block: here the paragraph above splits
  // in two, so the table is one row further down than when it was clicked.
  reset();
  const tableRow = new FakeNode(".sprint-row");
  const openCell = tableRow.child(".sprint-cell");
  openCell.classList.add("sprint-cell");
  openCell.dataset.r = "1";
  openCell.dataset.c = "2";
  const viewNode = stubNode();
  tableRow.querySelector = (query) =>
    (query === '.sprint-cell-view[data-r="1"][data-c="2"]' ? viewNode : null);
  const base = stubNode();
  const fakeDoc = new Proxy(base, {
    get: (target, key) => (key === "children" ? [new FakeNode(".sprint-row"), tableRow, tableRow, tableRow] : base[key]),
    set: () => true,
  });
  const reopened = [];
  const realEdit = context.editSprintCell;
  const realGetById = context.document.getElementById;
  context.editSprintCell = (host, block, at, r, column) => { reopened.push({ block, at, r, column }); return null; };
  context.document.getElementById = (id) => (id === "sprint-document" ? fakeDoc : base);
  Object.defineProperty(context.document, "activeElement", { get: () => openCell, configurable: true });
  context.window.getSelection = () => null;
  context.fetch = () => Promise.resolve({
    ok: true,
    status: 200,
    json: async () => ({ blocks: [
      { type: "paragraph", raw: "one", gap: "\n\n", html: "" },
      { type: "paragraph", raw: "two", gap: "\n\n", html: "" },
    ] }),
  });
  const table = state.sprint.blocks[1];
  try {
    await probe.commitSprintBlock(0, "one\n\ntwo");
  } finally {
    context.editSprintCell = realEdit;
    context.document.getElementById = realGetById;
    Object.defineProperty(context.document, "activeElement", { get: () => null, configurable: true });
    context.fetch = () => Promise.reject(new Error("lock_check makes no requests"));
  }
  check("a cell clicked into while a paragraph commits is open again after the render",
    reopened.length === 1 && reopened[0].block === table && reopened[0].at === 2
      && reopened[0].r === 1 && reopened[0].column === 2,
    JSON.stringify(reopened.map((one) => ({ at: one.at, r: one.r, column: one.column }))));

  // --- a Total row ------------------------------------------------------------
  //
  // Drawn, never typed, and never sent as an edit when only its sum moved. The
  // arithmetic must agree with `markdown.column_total`, which writes the file.

  const work = () => ({
    head: ["Work", "SP", "Actual"],
    align: ["", "right", ""],
    rows: [["SSO", "5", "4d"], ["Deploy", "3", ""], ["Restore", "TBD", ""],
      ["Runbook", "2", "1"], ["**Total**", "0", ""]],
  });
  const totalBlock = { raw: "| t |", gap: "\n\n", type: "table", table: work() };

  check("the last row labelled **Total** is the Total row",
    probe.totalRow(work()) === 4, String(probe.totalRow(work())));
  const plain = work();
  plain.rows[4][0] = "Total";
  check("a plain Total label is an ordinary row", probe.totalRow(plain) === null);

  const sp = probe.columnTotal(work(), 1);
  check("a total adds the numbers and counts what it skipped",
    sp.text === "10" && sp.skipped === 1, JSON.stringify(sp));
  const decimals = { head: ["a", "n"], align: ["", ""],
    rows: [["x", "0.1"], ["y", "0.2"], ["**Total**", "0"]] };
  check("a total adds decimals exactly", probe.columnTotal(decimals, 1).text === "0.3",
    probe.columnTotal(decimals, 1).text);

  const sumWas = work();
  sumWas.rows[4][1] = "10";
  const sumNow = work();
  sumNow.rows[4][1] = "11";
  check("a Total cell moving from one sum to another is not an edit",
    probe.changedCells(sumWas, sumNow).length === 0,
    JSON.stringify(probe.changedCells(sumWas, sumNow)));
  const switchedOff = work();
  switchedOff.rows[4][1] = "";
  check("switching a Total cell off is an edit",
    probe.changedCells(sumWas, switchedOff).length === 1);

  // **An edit in a table with a Total row could not be taken back once you had
  // clicked into another cell** (2026-12-20). Leaving the cell closes the entry,
  // with the Total cell still holding the sum the file had; the save then lands
  // and writes the new sum into the grid. That sum is the server's, not an edit,
  // but the restore read it as somebody having changed the table since and
  // refused. Every table the template makes has a Total row, so in practice no
  // cell edit survived a click into the next cell.
  const totalDoc = () => [
    { index: 0, type: "paragraph", raw: "one", gap: "\n\n", html: "" },
    { index: 1, type: "table", raw: "| t |", gap: "\n", html: "", table: work() },
  ];
  state.sprint.number = 7;
  state.sprint.blocks = totalDoc();
  probe.clearSprintUndo(7);
  const totalGrid = () => state.sprint.blocks[1].table;
  probe.pushSprintUndo();                    // into the SP cell of Deploy
  totalGrid().rows[1][1] = "8";
  probe.pushSprintUndo();                    // click into another cell
  probe.sealSprintUndo();                    // the save lands...
  totalGrid().rows[4][1] = "15";             // ...and writes the server's sum
  probe.undoSprintEdit();
  check("a cell edit still undoes after the next cell is entered and the sum lands",
    totalGrid().rows[1][1] === "3", `SP "${totalGrid().rows[1][1]}"`);

  // The rule is the one `changedCells` keeps: only number-to-number is the sum
  // arriving. Switching a column's sum off is still an edit, and still undoes.
  state.sprint.blocks = totalDoc();
  probe.clearSprintUndo(7);
  probe.pushSprintUndo();
  totalGrid().rows[4][1] = "";
  probe.undoSprintEdit();
  check("switching a column's sum off can still be taken back",
    totalGrid().rows[4][1] === "0", `"${totalGrid().rows[4][1]}"`);

  check("a Total cell cannot be opened for typing",
    probe.editSprintCell(new FakeNode(".sprint-cell-host"), totalBlock, 0, 4, 1) === null);

  state.sprint.blocks = [totalBlock];
  check("a row inserted below the Total row lands above it",
    probe.insertGridRow(totalBlock, 99) === 4 && probe.totalRow(totalBlock.table) === 5);
  probe.moveGridRow(totalBlock, 0, 5);
  check("a row dragged below the Total row lands above it",
    probe.totalRow(totalBlock.table) === 5 && totalBlock.table.rows[4][0] === "SSO",
    totalBlock.table.rows.map((r) => r[0]).join(","));
  probe.moveGridRow(totalBlock, 5, 0);
  check("the Total row itself does not move", probe.totalRow(totalBlock.table) === 5);

  const labels = (column) => probe.totalMenuItems(totalBlock, column).map((one) => one.label);
  check("a summed cell offers to stop, and to drop the format",
    labels(1).join("|") === "Stop summing this column|Remove Total format", labels(1).join("|"));
  check("an unsummed cell offers to start",
    labels(2)[0] === "Sum this column", labels(2).join("|"));
  check("the label cell only offers to drop the format",
    labels(0).join("|") === "Remove Total format");

  const fresh = { raw: "| t |", gap: "\n\n", type: "table", table: work() };
  fresh.table.rows.pop();
  probe.addTotalRow(fresh);
  check("a new Total row sums the columns that are mostly numbers",
    JSON.stringify(fresh.table.rows[4]) === JSON.stringify(["**Total**", "0", ""]),
    JSON.stringify(fresh.table.rows[4]));

  // Short cells hold their line; anything longer may wrap.
  const short = ["@avery", "8", "HIGH", "Development", "Not Started", "", "Reviewer",
    "Available Days", "a<br>b"];
  const long = ["Relevance harness", "Dependency / Remarks", "Needs the backfill to land",
    "short<br>but this line is long"];
  check("short cells are marked to hold their line",
    short.every(probe.isShortCell), short.filter((v) => !probe.isShortCell(v)).join(" / "));
  check("long cells are left to wrap",
    long.every((v) => !probe.isShortCell(v)), long.filter(probe.isShortCell).join(" / "));

  // The outline lists the shallowest level used twice; a lone title is skipped.
  const outline = probe.sprintOutline([
    { type: "heading", raw: "# Title" },
    { type: "heading", raw: "## 1. First" },
    { type: "paragraph", raw: "text" },
    { type: "heading", raw: "## 2. **Second**" },
    { type: "heading", raw: "### deeper" },
  ]);
  check("the outline lists the repeated level, markers stripped",
    JSON.stringify(outline.map((h) => [h.index, h.text]))
      === JSON.stringify([[1, "1. First"], [3, "2. Second"]]),
    JSON.stringify(outline));
  check("a file with one heading per level has no outline",
    probe.sprintOutline([{ type: "heading", raw: "# A" }, { type: "heading", raw: "## B" }])
      .length === 0);
  // --- a templated goal: one stored string, drawn as boxes --------------------
  //
  // Two people in one goal, each in their own box, both writing the whole string
  // back. What has to hold is that writing it back changes nothing nobody typed.

  const TEMPLATE = "## Goal\nwhy\n\n## Objective\nwhat\n\n## Success criteria\nhow\n";
  const roundTrip = (goal) => probe.composeGoal(probe.goalBoxes(TEMPLATE, goal));
  for (const goal of [
    "## Goal\nship it\n\n## Objective\nfaster",
    "Before the template.\n\n## Goal\nship it",
    "## goal\nlower-case heading",
    "## Background\n\n## Goal\nship it",
    "## Risks\nvendor\n\n## Goal\nship it",
  ]) {
    const once = roundTrip(goal);
    check("a goal written back unedited loses no heading and no text",
      ["Before the template.", "ship it", "faster", "## goal", "## Background",
        "## Risks", "vendor"].every((piece) => !goal.includes(piece) || once.includes(piece)),
      `${JSON.stringify(goal)} -> ${JSON.stringify(once)}`);
    check("writing a goal back twice is writing it back once",
      roundTrip(once) === once, `${JSON.stringify(once)} -> ${JSON.stringify(roundTrip(once))}`);
  }
  check("an empty box writes nothing",
    roundTrip("") === "", JSON.stringify(roundTrip("")));
  check("a template with no headings is the goal whole",
    probe.composeGoal(probe.goalBoxes("no headings", "## Goal\nx")) === "## Goal\nx");

  // Typing carried across a redraw that changed the boxes.
  const typing = (key, value, extra = {}) => ({ key, label: "", earlier: false, plain: false,
    value, ...extra });
  const unfilled = probe.goalBoxes(TEMPLATE, "");
  const twin = probe.carryGoalTyping(probe.goalBoxes(TEMPLATE, "Old text"),
    typing("objective", "half-typed"), unfilled);
  check("typing carries into the redrawn box of the same name",
    twin.find((box) => box.key === "objective").body === "half-typed");
  const renamed = probe.carryGoalTyping(
    probe.goalBoxes("## Goal\n\n## Outcome\n", ""),
    typing("objective", "half-typed", { label: "Objective" }), unfilled);
  check("typing in a box the new template dropped is kept as a box of its own",
    probe.composeGoal(renamed) === "## Objective\nhalf-typed", probe.composeGoal(renamed));
  const flattened = probe.carryGoalTyping(probe.goalBoxes("", "## Goal\nship it"),
    typing("objective", "half-typed"),
    probe.goalBoxes(TEMPLATE, "## Goal\nship it"));
  // A refused Goal save: only the boxes this person changed come back, marked
  // unsaved, over whatever the reload drew -- and a non-goal refusal keeps none.
  state.settings = { project_template: TEMPLATE };
  const loaded = { id: 3, goal: "## Goal\nship it" };
  state.goalBoxes = probe.goalBoxes(TEMPLATE, loaded.goal);
  state.goalBoxes.find((box) => box.key === "objective").body = "my objective";
  probe.keepGoalDraft({ status: 409, detail: { fields: ["goal"] } }, loaded);
  check("a refused goal save keeps only the box that was changed",
    state.goalDraft && state.goalDraft.boxes.map((one) => one.key).join() === "objective",
    JSON.stringify(state.goalDraft));
  const reloaded = probe.goalBoxes(TEMPLATE, "## Goal\nship it\n\n## Objective\ntheirs");
  probe.applyGoalDraft(reloaded, 3);
  const mine = reloaded.find((box) => box.key === "objective");
  check("the kept draft goes back into its box, marked unsaved, theirs remembered",
    mine.body === "my objective" && mine.unsaved && mine.theirs === "theirs",
    JSON.stringify(mine));
  check("a draft is put back once", state.goalDraft === null);
  probe.keepGoalDraft({ status: 409, detail: { fields: ["name"] } }, loaded);
  check("a refusal about another field keeps no goal draft", state.goalDraft === null);

  check("typing survives the template losing its headings",
    probe.composeGoal(flattened).includes("half-typed")
      && probe.composeGoal(flattened).includes("ship it"), probe.composeGoal(flattened));
}

async function main() {
try {
  await run();
} catch (failure) {
  console.error(`threw while checking: ${failure.stack}`);
  process.exit(1);
}

if (failures === 0) {
  console.log("locks clean: holds name the right nodes, locked nodes refuse edits, "
    + "cell writes name the right cells, undo takes back one gesture and refuses "
    + "a stale one, a Total row is drawn rather than typed, a templated goal "
    + "writes back what it read and keeps what was being typed");
  process.exit(0);
}

console.log("");
console.log(`${failures} check${failures === 1 ? "" : "s"} failed.`);
process.exit(1);
}

main();
