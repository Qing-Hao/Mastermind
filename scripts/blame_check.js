// Does a field's "who changed this" tip belong to the row it is on?
//
//   node scripts/blame_check.js        # exit 1 if anything is wrong
//
// A fourth reading of the frontend, beside `wire_check.js`, `css_check.js` and
// `lock_check.js`, and for their reason: the Python tests are API-level and never
// load the page. What it covers is the hover tip `drawBlame` writes from
// `/api/blame`, and the two ways it has shown the wrong project's history:
//
// - **A tip left behind.** The project's own fields are fixed elements in
//   `index.html`, reused by every project. Opening a project with no history
//   left the previous project's tip on the Goal box, while Alt+click -- which
//   asks the server afresh -- said "Nothing recorded yet".
// - **An answer landing late.** Each `loadPlan` starts a read and they are not
//   queued, so switching projects quickly could keep the older read's answer.
//
// It loads the real `editor.js` and `app.js` behind a stub DOM in one scope, as
// `lock_check.js` does, and stands in for `fetch` so each read is answered --
// or failed -- when the check says.
//
// What it cannot tell you: whether the tip looks right on screen.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC_DIR = path.join(__dirname, "..", "app", "static");
const read = (name) => fs.readFileSync(path.join(STATIC_DIR, name), "utf8");

// --- a DOM, only as far as the tips reach -------------------------------------

// Attributes, `dataset` and `title`: all `drawBlame` and `clearTip` ask of one.
class Field {
  constructor(presence, attrs = {}, value = "") {
    this.dataset = { presence };
    this.attrs = { ...attrs };
    this.value = value;
  }

  get title() { return this.attrs.title || ""; }
  set title(value) { this.attrs.title = value; }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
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
  // What `document.querySelectorAll("[data-presence]")` finds: whatever the
  // check has put on the page.
  const page = { fields: [] };
  // Every read `api` makes, held until the check answers it.
  const reads = [];

  const context = {
    document: {
      createElement: () => node,
      createElementNS: () => node,
      createTextNode: () => node,
      addEventListener: () => {},
      body: node,
      documentElement: node,
      get activeElement() { return null; },
      querySelector: () => node,
      querySelectorAll: (query) => (query === "[data-presence]" ? page.fields : []),
      getElementById: () => node,
    },
    window: { addEventListener: () => {}, matchMedia: () => node },
    console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    requestAnimationFrame: () => 0,
    // Only the blame reads are held. The rest of the page asks for things as it
    // loads, and is refused as `lock_check.js` refuses it.
    fetch: (url) => (!String(url).startsWith("/api/blame/")
      ? Promise.reject(new Error("blame_check answers only /api/blame"))
      : new Promise((resolve) => {
      reads.push({
        url,
        answer: (blame) => resolve({ ok: true, status: 200, json: async () => ({ blame }) }),
        fail: () => resolve({
          ok: false, status: 500, statusText: "down", json: async () => ({}),
        }),
      });
    })),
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
  if (boot === -1) throw new Error("blame_check: no loadProjects() boot call found");

  vm.runInContext(
    [read("editor.js"), app.slice(0, boot),
      "globalThis.probe = { state, loadBlame, drawBlame, historyValue, historyOrigin };"].join("\n"),
    context,
    { filename: "frontend.js" },
  );
  return { probe: context.probe, page, reads };
}

// --- the checks ---------------------------------------------------------------

let failures = 0;

function check(name, condition, detail) {
  if (condition) return;
  failures += 1;
  console.log(`  FAIL  ${name}${detail ? ` -- ${detail}` : ""}`);
}

// One field's newest version row, as `/api/blame` answers it.
function change(oldValue, newValue, changes = 2) {
  return {
    field: "goal", old_value: oldValue, new_value: newValue,
    author: "", at: new Date().toISOString(), changes,
  };
}

// The oldest read still waiting. A missing one is a finding, not a hang.
function next(reads) {
  if (!reads.length) throw new Error("expected a read of /api/blame and none was made");
  return reads.shift();
}

// Lets every awaited `api` call inside `loadBlame` run to its end.
const settle = () => new Promise((resolve) => setImmediate(resolve));

const tipOf = (field) => ({
  head: field.getAttribute("data-tip"),
  body: field.getAttribute("data-tip-body"),
  meta: field.getAttribute("data-tip-meta"),
  flag: field.dataset.blame,
});

async function run() {
  const { probe, page, reads } = load();

  // --- a tip left behind ------------------------------------------------------

  // The Goal box is one element; opening a project re-stamps its key.
  const goal = new Field("project:1:goal");
  page.fields = [goal];

  let loading = probe.loadBlame();
  next(reads).answer({ 1: { goal: change("Alpha v1", "Alpha v2") } });
  await loading;
  check("a field with history carries its tip",
    goal.getAttribute("data-tip-body") === "Alpha v1 → Alpha v2", JSON.stringify(tipOf(goal)));

  goal.dataset.presence = "project:2:goal";
  loading = probe.loadBlame();
  next(reads).answer({});
  await loading;
  const left = tipOf(goal);
  check("a new project's Goal keeps none of the last project's tip",
    left.head === null && left.body === null && left.meta === null,
    JSON.stringify(left));
  check("...and is no longer flagged as carrying one", left.flag === undefined);

  // --- a hint is not ours to take back ----------------------------------------

  const stage = new Field("project:2:stage", { "data-tip": "The three things only you can say" });
  page.fields = [goal, stage];
  loading = probe.loadBlame();
  next(reads).answer({});
  await loading;
  check("a field's own hint survives a read with no history",
    stage.getAttribute("data-tip") === "The three things only you can say");

  // --- an answer landing late -------------------------------------------------

  page.fields = [new Field("project:1:goal")];
  const older = probe.loadBlame();
  page.fields = [goal];
  goal.dataset.presence = "project:2:goal";
  const newer = probe.loadBlame();
  const [readA, readB] = reads.splice(0, 2);
  readB.answer({ 2: { goal: change("Beta v1", "Beta v2") } });
  await newer;
  readA.answer({ 1: { goal: change("Alpha v1", "Alpha v2") } });
  await older;
  check("the newer read's answer is kept when the older one lands after it",
    probe.state.blame["project:2"] && !probe.state.blame["project:1"],
    Object.keys(probe.state.blame).join(", "));
  check("...and the field reads its own project's history",
    goal.getAttribute("data-tip-body") === "Beta v1 → Beta v2", JSON.stringify(tipOf(goal)));

  // --- a failed read ----------------------------------------------------------

  loading = probe.loadBlame();
  next(reads).fail();
  await loading;
  check("a failed read leaves the same row's tip as it was",
    goal.getAttribute("data-tip-body") === "Beta v1 → Beta v2", JSON.stringify(tipOf(goal)));

  goal.dataset.presence = "project:3:goal";
  loading = probe.loadBlame();
  next(reads).fail();
  await loading;
  check("...but never carries one row's tip onto another",
    goal.getAttribute("data-tip-body") === null, JSON.stringify(tipOf(goal)));

  // --- where a field started -------------------------------------------------

  // The server logs a row's creation under the empty field. **The hover tip is
  // for changes only**: a field nobody has changed since carries none, however
  // its row came to exist. Where it started is the Alt+click panel's last line.
  const made = { field: "", old_value: "", new_value: "Gamma", author: "alice",
    at: new Date().toISOString(), changes: 1 };
  const fresh = new Field("project:4:goal", {}, "Ship it");
  page.fields = [fresh];
  loading = probe.loadBlame();
  next(reads).answer({ 4: { "": made } });
  await loading;
  check("an unchanged field has no hover tip, though its row's creation is logged",
    fresh.getAttribute("data-tip") === null && fresh.dataset.blame === undefined,
    JSON.stringify(tipOf(fresh)));

  check("the panel's last line names an unchanged field's value as it was made",
    probe.historyOrigin("goal", made, [], "Ship it") === "Set when it was made: Ship it",
    probe.historyOrigin("goal", made, [], "Ship it"));
  check("...and says so when it was made empty",
    probe.historyOrigin("start_date", made, [], "") === "Empty since it was made");
  check("...and names a row by what it was created as",
    probe.historyOrigin("name", made, [], "Gamma") === "Created as “Gamma”");

  const dated = [{ field: "start_date", old_value: "2026-12-07", new_value: "2026-12-14" }];
  check("with changes since, it is the value before the oldest change",
    probe.historyOrigin("start_date", made, dated, "2026-12-14") === "Made with 7 Dec 2026",
    probe.historyOrigin("start_date", made, dated, "2026-12-14"));
  check("...and says only \"Made\" when the page may not reach back that far",
    probe.historyOrigin("goal", made, new Array(200).fill(dated[0]), "x") === "Made");

  // The prune keeps `keep_days` of changes; the creation entry always survives.
  // A row made before that window may have lost its first changes, so its
  // oldest listed change says nothing about where it started.
  const now = Date.parse("2026-12-11T12:00:00Z");
  const old = { ...made, at: "2026-10-01T09:00:00+00:00" };
  const recent = { ...made, at: "2026-12-01T09:00:00+00:00" };
  check("a row made before the kept window names no starting value",
    probe.historyOrigin("start_date", old, dated, "2026-12-14", 30, now) === "Made",
    probe.historyOrigin("start_date", old, dated, "2026-12-14", 30, now));
  check("...not even for a field with no change listed",
    probe.historyOrigin("goal", old, [], "Ship it", 30, now) === "Made");
  check("...but still names what it was created as, which is never pruned",
    probe.historyOrigin("name", old, dated, "x", 30, now) === "Created as “Gamma”");
  check("a row made inside the window still names its starting value",
    probe.historyOrigin("start_date", recent, dated, "2026-12-14", 30, now)
      === "Made with 7 Dec 2026");
  check("with pruning off, any row names its starting value",
    probe.historyOrigin("start_date", old, dated, "2026-12-14", 0, now)
      === "Made with 7 Dec 2026");

  // --- values in the page's own words ----------------------------------------

  const words = [
    ["start_date", "2026-12-07", "7 Dec 2026"],
    ["target_date", "2027-01-15", "15 Jan 2027"],
    ["stage", "planned", "committed"],
    ["stage", "active", "committed"],
    ["stage", "done", "closed"],
    ["tier", "0", "untiered"],
    ["tier", "2", "tier 2"],
    ["kind", "new", "new build"],
    ["duration_weeks", "2.0", "2"],
    ["velocity_override", "", "(empty)"],
    ["goal", "Line one", "Line one"],
  ];
  for (const [field, stored, shown] of words) {
    check(`${field} ${JSON.stringify(stored)} reads as ${JSON.stringify(shown)}`,
      probe.historyValue(field, stored) === shown, probe.historyValue(field, stored));
  }
  const tipped = new Field("project:5:start_date");
  page.fields = [tipped];
  loading = probe.loadBlame();
  next(reads).answer({ 5: { start_date: { ...dated[0], author: "", at: made.at, changes: 1 } } });
  await loading;
  check("a date's tip reads as the page writes dates",
    tipped.getAttribute("data-tip-body") === "7 Dec 2026 → 14 Dec 2026",
    JSON.stringify(tipOf(tipped)));

  await settle();
  check("every read was answered", reads.length === 0, `${reads.length} left`);
}

// A read the check never answers would wait forever, so nothing here may.
setTimeout(() => {
  console.error("blame_check: still waiting after 10s -- a read was never answered");
  process.exit(1);
}, 10000).unref();

run().then(() => {
  if (failures === 0) {
    console.log("blame clean: a tip names its own row, a project with no history "
      + "shows none, a late answer is dropped, a hint is never taken, an unchanged "
      + "field has no tip, the panel names where a field started only when "
      + "nothing can be missing, values read as the page writes them");
    process.exit(0);
  }
  console.log("");
  console.log(`${failures} check${failures === 1 ? "" : "s"} failed.`);
  process.exit(1);
}, (failure) => {
  console.error(`threw while checking: ${failure.stack}`);
  process.exit(1);
});
