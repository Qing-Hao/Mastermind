// Does a live refresh ever draw over the field somebody is typing in?
//
//   node scripts/refresh_check.js        # exit 1 if anything is wrong
//
// A fifth reading of the frontend, beside `wire_check.js`, `css_check.js`,
// `lock_check.js` and `blame_check.js`, and for their reason: the Python tests
// are API-level and never load the page. What it covers is `liveRefresh`, the
// redraw every write announces over `/ws` -- this page's own writes included.
//
// The edit it lost: fill Track, click Owner and type, click Velocity and type,
// click Notes and type. Leaving Track saved it; the save's broadcast was held
// while Owner had the caret and run when Owner lost it -- but the read is not
// instant, so it landed after the caret was already in Velocity, and the redraw
// wrote `.value` on Velocity. A script writing `.value` into a focused box resets
// what the browser compares against, so leaving it fires no `change`, and
// `change` is what saves. One of Owner, Velocity and Notes was silently never
// written. The hold checked for a caret when the refresh was asked for, and not
// again when it was about to draw.
//
// It loads the real `editor.js` and `app.js` behind a stub DOM in one scope, as
// `lock_check.js` does, stands in for `fetch` so the project read is answered
// when the check says, and moves the caret between the project's own fields.
//
// What it cannot tell you: whether the browser then fires `change`. That was
// reproduced in Chromium, and is the reason a write into the focused box is the
// finding here.

// It asks one thing of the new view (`calm.js`) too: going from a page opened by
// its address to another draws nothing before that one has been read. The Plan
// was drawn from a portfolio nobody had asked for yet, threw, and left the
// person on the page they came from.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC_DIR = path.join(__dirname, "..", "app", "static");
const read = (name) => fs.readFileSync(path.join(STATIC_DIR, name), "utf8");

// --- a DOM, only as far as the refresh reaches --------------------------------

const workspace = { id: "workspace" };

// One of the project's own boxes in `index.html`. It records every `.value`
// written into it while it has the caret, which is the whole finding.
class Box {
  constructor(id, page) {
    this.id = id;
    this.page = page;
    this.dataset = {};
    this.listeners = [];
    this.current = "";
    this.writtenWhileFocused = [];
  }

  get value() { return this.current; }
  set value(text) {
    if (this.page.active === this) this.writtenWhileFocused.push(String(text));
    this.current = String(text);
  }

  // Typing, as opposed to a script's write.
  type(text) { this.current = text; }

  matches(query) { return query.split(",").some((one) => one.trim() === "input"); }
  closest(query) { return query.includes("#workspace") ? workspace : null; }
  addEventListener(type, handler) { this.listeners.push({ type, handler }); }
  removeEventListener() {}
  focus() { this.page.moveTo(this); }
  blur() { if (this.page.active === this) this.page.moveTo(null); }
  setAttribute() {}
  removeAttribute() {}
  getAttribute() { return null; }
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

const FIELD_IDS = ["project-name", "project-goal", "project-notes", "project-start",
  "project-stage", "project-tier", "project-kind", "project-track",
  "project-velocity", "project-owner"];

function load() {
  const node = stubNode();
  const page = {
    active: null,
    boxes: {},
    puts: [],
    // Leaving a box: the browser fires `blur` while the caret is on the body,
    // then puts it in the next box.
    moveTo(next) {
      const left = this.active;
      this.active = null;
      if (left) {
        for (const { type, handler } of left.listeners.splice(0)) {
          if (type === "blur") handler({ target: left });
        }
      }
      this.active = next;
    },
  };
  // Anything else bindEvents or a render asks of a box -- its parent, its
  // class list -- is the same absorbing stub as every other node.
  for (const id of FIELD_IDS) {
    page.boxes[id] = new Proxy(new Box(id, page), {
      get: (target, key) => (key in target ? target[key] : node),
    });
  }

  // The project read is held until the check answers it; everything else the
  // redraw asks for is answered at once, with nothing in it.
  const held = [];
  const answer = (body) => Promise.resolve({ ok: true, status: 200, json: async () => body });
  const empty = {
    "/api/sprints/links": [],
    "/api/projects": [{ id: 1, name: "Atlas", stage: "planned" }],
    "/api/late": { late: [] },
    "/api/people": [],
  };

  const context = {
    document: {
      createElement: () => node,
      createElementNS: () => node,
      createTextNode: () => node,
      addEventListener: () => {},
      body: node,
      documentElement: node,
      get activeElement() { return page.active; },
      querySelector: () => node,
      querySelectorAll: () => [],
      getElementById: (id) => page.boxes[id] || node,
    },
    window: { addEventListener: () => {}, matchMedia: () => node },
    location: { pathname: "/", search: "", hash: "", href: "" },
    history: { replaceState: () => {}, pushState: () => {} },
    console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    requestAnimationFrame: () => 0,
    fetch: (url, options = {}) => {
      const where = String(url).split("?")[0];
      if (where === "/api/projects/1" && options.method === "PUT") {
        // The server answers a project save with the row as stored.
        const { expect, ...written } = JSON.parse(options.body);
        page.puts.push({ ...written, expect });
        return answer({ id: 1, ...written });
      }
      if (where === "/api/projects/1") {
        return new Promise((resolve) => held.push((plan) => resolve({
          ok: true, status: 200, json: async () => plan,
        })));
      }
      if (where.startsWith("/api/blame/")) return answer({ blame: {} });
      if (where in empty) return answer(empty[where]);
      return Promise.reject(new Error(`refresh_check answers no ${where}`));
    },
    alert: () => {}, confirm: () => false, prompt: () => null,
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    sessionStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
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
  if (boot === -1) throw new Error("refresh_check: no loadProjects() boot call found");

  vm.runInContext(
    [read("editor.js"), app.slice(0, boot),
      "globalThis.probe = { state, liveRefresh };"].join("\n"),
    context,
    { filename: "frontend.js" },
  );
  return { probe: context.probe, page, held };
}

// --- the checks ---------------------------------------------------------------

let failures = 0;

function check(name, condition, detail) {
  if (condition) return;
  failures += 1;
  console.log(`  FAIL  ${name}${detail ? ` -- ${detail}` : ""}`);
}

// Lets every awaited read inside a reload run to its end.
const settle = async () => {
  for (let turn = 0; turn < 20; turn += 1) await new Promise((r) => setImmediate(r));
};

function plan(fields) {
  return {
    project: {
      id: 1, name: "Atlas", goal: "", notes: "", start_date: "2026-12-01",
      stage: "planned", tier: 0, kind: "", track: "", velocity_override: null,
      owner: "", ...fields,
    },
    phases: [], milestones: [], dependencies: [], warnings: [],
    settings: { default_velocity: 20, project_template: "" },
  };
}

function next(held) {
  if (!held.length) throw new Error("expected a read of the project and none was made");
  return held.shift();
}

async function run() {
  const { probe, page, held } = load();
  const { state } = probe;
  const box = page.boxes;
  state.view = "project";
  state.projects = [{ id: 1, name: "Atlas", stage: "planned" }];
  state.currentProjectId = 1;
  state.plan = plan({});

  // --- a read that lands after the caret has moved on -------------------------

  // Track was just saved; its broadcast arrives while the caret is still there.
  box["project-track"].focus();
  box["project-track"].type("Platform");
  probe.liveRefresh();
  check("a refresh asked for under a caret waits", held.length === 0 && state.live.pending);

  // Click Owner: Track loses the caret, the held refresh starts its read...
  box["project-owner"].focus();
  check("leaving the box starts the held refresh", held.length === 1, `${held.length} reads`);
  // ...and the person is typing in Owner before the answer comes back.
  box["project-owner"].type("Dana");
  next(held)(plan({ track: "Platform" }));
  await settle();

  const owner = box["project-owner"];
  check("a refresh landing while a box has the caret writes nothing into it",
    owner.writtenWhileFocused.length === 0,
    `wrote ${JSON.stringify(owner.writtenWhileFocused)} into Owner while typing in it`);
  check("...and the box keeps what was typed", owner.value === "Dana", owner.value);
  check("...and the redraw it skipped is still owed", state.live.pending === true);
  check("...and the stored plan is the one the page drew, so a save still expects it",
    state.plan.project.track === "", `plan holds track ${state.plan.project.track}`);

  // --- and the redraw it owes still happens -----------------------------------

  // Velocity next: the owed refresh is asked again on leaving Owner, and again
  // the caret is in a box by the time it lands.
  box["project-velocity"].focus();
  box["project-velocity"].type("30");
  if (held.length) next(held)(plan({ track: "Platform", owner: "Dana" }));
  await settle();
  check("a second read landing under a caret is held as well",
    box["project-velocity"].writtenWhileFocused.length === 0,
    `wrote ${JSON.stringify(box["project-velocity"].writtenWhileFocused)} into Velocity`);

  // Clicking a heading: nothing editable has the caret, so this one draws.
  box["project-velocity"].blur();
  check("leaving the last box asks for the read once more", held.length === 1,
    `${held.length} reads`);
  if (held.length) next(held)(plan({ track: "Platform", owner: "Dana", velocity_override: 30 }));
  await settle();
  check("with no caret anywhere the refresh draws",
    state.plan.project.velocity_override === 30 && owner.value === "Dana"
      && box["project-track"].value === "Platform"
      && box["project-velocity"].value === "30",
    `plan velocity ${state.plan.project.velocity_override}, `
      + `boxes ${box["project-track"].value}/${owner.value}/${box["project-velocity"].value}`);
  check("...and owes nothing after", state.live.pending === false && held.length === 0);

  // --- the save's own redraw ---------------------------------------------------

  // Leaving Owner saves it, and the save redraws the plan. By the time the PUT
  // is back the caret is in Velocity and "30" is typed -- the same write into a
  // focused box, from the save path rather than the socket. Change fires before
  // blur, so the save starts while Owner still has the caret.
  box["project-owner"].focus();
  box["project-owner"].type("Dana Lee");
  const saving = box["project-owner"].onchange({ currentTarget: box["project-owner"] });
  box["project-velocity"].focus();
  box["project-velocity"].type("31");
  // A redraw read made while the caret was in Velocity, answered there.
  await settle();
  if (held.length) next(held)(plan({ track: "Platform", owner: "Dana Lee", velocity_override: 30 }));
  await saving;
  await settle();
  const velocity = box["project-velocity"];
  check("the save went out", page.puts.length === 1
    && page.puts[0].owner === "Dana Lee", JSON.stringify(page.puts));
  check("...and the page's plan holds what it wrote, though the redraw is held",
    state.plan.project.owner === "Dana Lee", state.plan.project.owner);
  check("a save's redraw landing while the next box has the caret writes nothing into it",
    velocity.writtenWhileFocused.length === 0,
    `wrote ${JSON.stringify(velocity.writtenWhileFocused)} into Velocity while typing in it`);
  check("...and the box keeps what was typed", velocity.value === "31", velocity.value);

  // Back into Owner before the held redraw has run. The Goal does this on every
  // move between its boxes -- one field, several boxes -- so a second save must
  // expect what the first one wrote, not the plan from before it.
  box["project-owner"].focus();
  box["project-owner"].type("Dana L.");
  const again = box["project-owner"].onchange({ currentTarget: box["project-owner"] });
  box["project-velocity"].focus();
  await again;
  await settle();
  check("a second save of a field expects what this page's first save wrote",
    page.puts.length === 2 && page.puts[1].expect.owner === "Dana Lee",
    JSON.stringify(page.puts[1]));

  // Each move between boxes released a read, and leaving the last asks again:
  // answer whatever is waiting until nothing is.
  box["project-velocity"].blur();
  for (let round = 0; round < 5 && held.length; round += 1) {
    next(held)(plan({ track: "Platform", owner: "Dana L.", velocity_override: 30 }));
    await settle();
  }
  check("the save's redraw is drawn once the caret leaves",
    state.plan.project.owner === "Dana L." && state.live.pending === false && held.length === 0,
    `plan owner ${state.plan.project.owner}, pending ${state.live.pending}, ${held.length} reads`);

  // --- a dropdown still redraws at once -----------------------------------------

  // A dropdown saves while it keeps the caret, and nothing is typed into it, so
  // its save redraws straight away -- the ladder and the badge follow the pick.
  const stage = box["project-stage"];
  stage.focus();
  stage.type("idea");
  const picked = stage.onchange({ currentTarget: stage });
  await settle();
  check("a dropdown's save reads the plan while it still has the caret", held.length === 1,
    `${held.length} reads`);
  if (held.length) next(held)(plan({ track: "Platform", owner: "Dana L.", stage: "idea" }));
  await picked;
  await settle();
  check("...and draws it", state.plan.project.stage === "idea", state.plan.project.stage);
  stage.blur();
  await settle();

  // --- a refresh with no caret anywhere is not held at all --------------------

  probe.liveRefresh();
  check("a refresh with no caret reads at once", held.length === 1);
  if (held.length) next(held)(plan({ track: "Platform", owner: "Dana", notes: "vendor" }));
  await settle();
  check("...and draws what it read", box["project-notes"].value === "vendor",
    box["project-notes"].value);
}

// --- the new view: the next page waits for its own reads ------------------------

// Boots the real `calm.js` on one page of an empty team, then goes to another
// whose reads are never answered. Returns what `#view` says, or the throw.
async function calmTurn(first, next) {
  const node = stubNode();
  // The shell's own elements, each keeping what is drawn into it. Anything inside
  // them is not there to be found: an endless stub in its place would be read for
  // ever by the code that draws names in a box.
  const shell = {};
  const part = (id) => shell[id] = shell[id] || new Proxy({ innerHTML: "" }, {
    get: (target, key) => (key in target ? target[key] : node[key]),
  });
  const view = part("#view");
  const portfolio = { projects: [], phases: [], milestones: [] };
  const empty = {
    "/auth/status": {}, "/api/projects": [], "/api/late": { groups: [], ready: [] },
    "/api/portfolio": portfolio, "/api/milestones": [], "/api/sprints": [], "/api/wins": [],
    "/api/graph": { ...portfolio, quarter_goals: {}, dependencies: [] },
  };
  const turned = [];
  let answering = true;
  const context = {
    document: {
      createElement: () => node, addEventListener: () => {}, body: node, documentElement: node,
      activeElement: null, visibilityState: "visible",
      querySelector: (query) => (/^#[\w-]+$/.test(query) ? part(query) : null), querySelectorAll: () => [],
    },
    location: { hash: first, host: "check", protocol: "http:", pathname: "/calm", href: "" },
    history: { replaceState: () => {} }, console, setTimeout: () => 0, clearTimeout: () => {},
    setInterval: () => 0, clearInterval: () => {},
    fetch: (url) => (answering
      ? Promise.resolve({ ok: true, status: 200, json: async () => empty[String(url).split("?")[0]] ?? {} })
      : new Promise(() => {})),
    matchMedia: () => node, scrollTo: () => {}, URLSearchParams,
    CSS: { escape: (value) => value },
    localStorage: { getItem: () => null, setItem: () => {} },
    WebSocket: class { constructor() { this.readyState = 3; } },
    addEventListener: (type, handler) => { if (type === "hashchange") turned.push(handler); },
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(read("calm/calm.js"), context, { filename: "calm.js" });
  await settle();
  const opened = view.innerHTML;
  answering = false;
  context.location.hash = next;
  let threw = "";
  // `route` is async, so a throw while drawing is its promise's, not ours.
  for (const handler of turned) Promise.resolve(handler()).catch((error) => { threw = error.message; });
  await settle();
  return { opened, says: threw ? `threw: ${threw}` : view.innerHTML };
}

async function calmPages() {
  const plain = (html) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, 70);
  const pages = ["#/home", "#/plan", "#/plan?view=board", "#/plan?view=map", "#/sprint", "#/wins"];
  for (const first of ["#/sprint", "#/wins"]) {
    for (const next of pages.filter((one) => one !== first)) {
      const { opened, says } = await calmTurn(first, next);
      check(`${first} is drawn once read`, !!opened && !opened.includes("Loading"), plain(opened));
      check(`${first} to ${next} says Loading until it is read`, says.includes("Loading"), plain(says));
    }
  }
  const known = await calmTurn("#/home", "#/plan");
  check("the Plan's timeline is drawn at once after Home", !known.says.includes("Loading")
    && known.says.includes("rm-head"), plain(known.says));
}

// A read the check never answers would wait forever, so nothing here may.
setTimeout(() => {
  console.error("refresh_check: still waiting after 10s -- a read was never answered");
  process.exit(1);
}, 10000).unref();

run().then(calmPages).then(() => {
  if (failures === 0) {
    console.log("refresh clean: a live refresh never writes into the box being typed "
      + "in, a save's redraw included, keeps the plan it drew until it can draw "
      + "again, and still draws once the caret leaves; the new view draws no page "
      + "before it is read");
    process.exit(0);
  }
  console.log("");
  console.log(`${failures} check${failures === 1 ? "" : "s"} failed.`);
  process.exit(1);
}, (failure) => {
  console.error(`threw while checking: ${failure.stack}`);
  process.exit(1);
});
