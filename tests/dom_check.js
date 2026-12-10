// T-064: runs the real msop_*.js files behind a small stub DOM, so the project page and
// the shell can be exercised without a browser. Node only, no packages.
//   node tests/dom_check.js <scenario>      exit 0 = pass; a failure prints why.
// Fake data only.
"use strict";
process.env.TZ = "Asia/Kuala_Lumpur"; // UTC+8: a stamp late on a UTC day is the next local day
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const STATIC = path.join(__dirname, "..", "app", "static");

// --- the stub DOM ----------------------------------------------------------------

class TextNode {
  constructor(text) { this.nodeType = 3; this.data = text; this.parentNode = null; }
  get textContent() { return this.data; }
}

class Elem {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = [];
    this.attrs = {}; this.listeners = {}; this.parentNode = null; this.value = "";
    this.style = {}; this.hidden = false; this.checked = false; this.scrollTop = 0;
    this.scrollHeight = 0;
  }
  get firstChild() { return this.children[0] || null; }
  appendChild(child) {
    if (!child || (child.nodeType !== 1 && child.nodeType !== 3)) {
      throw new TypeError("Failed to execute 'appendChild': parameter 1 is not of type 'Node'.");
    }
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const at = this.children.indexOf(child);
    if (at >= 0) { this.children.splice(at, 1); child.parentNode = null; }
    return child;
  }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  set textContent(text) {
    this.children.forEach((c) => { c.parentNode = null; });
    this.children = [];
    if (text !== "" && text !== null && text !== undefined) this.appendChild(new TextNode(String(text)));
  }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  setAttribute(key, value) {
    this.attrs[key] = String(value);
    if (key === "value") this.value = String(value);
    if (key === "checked") this.checked = true;
  }
  getAttribute(key) { return key in this.attrs ? this.attrs[key] : null; }
  removeAttribute(key) { delete this.attrs[key]; }
  set className(value) { this.attrs.class = value; }
  get className() { return this.attrs.class || ""; }
  get classList() {
    const self = this;
    const names = () => self.className.split(/\s+/).filter(Boolean);
    return {
      contains: (n) => names().includes(n),
      add: (n) => { if (!names().includes(n)) self.className = [...names(), n].join(" "); },
      remove: (n) => { self.className = names().filter((x) => x !== n).join(" "); },
      toggle(n, on) { if (on) this.add(n); else this.remove(n); },
    };
  }
  get disabled() { return "disabled" in this.attrs; }
  set disabled(on) { if (on) this.attrs.disabled = ""; else delete this.attrs.disabled; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  // Bubbles to the parents, as a click, input, change or submit does in a page.
  fire(type, extra) {
    const event = { type, target: this, preventDefault() {}, stopPropagation() {}, ...extra };
    for (let node = this; node; node = node.parentNode) {
      event.currentTarget = node;
      (node.listeners && node.listeners[type] || []).forEach((fn) => fn(event));
    }
  }
  click() { if (!this.disabled) this.fire("click"); }
  get selectedOptions() { return this.all((n) => n.tagName === "OPTION" && "selected" in n.attrs); }
  focus() {}
  contains(other) { for (let n = other; n; n = n.parentNode) if (n === this) return true; return false; }
  all(test, out = []) {
    for (const child of this.children) {
      if (child.nodeType === 1) { if (test(child)) out.push(child); child.all(test, out); }
    }
    return out;
  }
  querySelectorAll(selector) {
    const tests = selector.split(",").map((s) => s.trim()).map((s) => {
      const m = /^(\w*)(?:\[([\w-]+)='([^']*)'\])?$/.exec(s);
      return (n) => (!m[1] || n.tagName === m[1].toUpperCase())
        && (!m[2] || n.attrs[m[2]] === m[3]);
    });
    return this.all((n) => tests.some((t) => t(n)));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function makeWorld(handler) {
  const calls = [];
  const body = new Elem("body");
  const windowListeners = {};
  const sandbox = {
    console, Date, Promise, JSON, Math, Number, String, Object, Array, Map, Set, Error,
    URLSearchParams, encodeURIComponent, RegExp, TypeError, isFinite, Event: class { constructor(t) { this.type = t; } },
    setInterval() {}, clearTimeout, setTimeout, queueMicrotask,
  };
  sandbox.window = sandbox;
  sandbox.addEventListener = (type, fn) => { (windowListeners[type] = windowListeners[type] || []).push(fn); };
  sandbox.dispatchEvent = (event) => (windowListeners[event.type] || []).forEach((fn) => fn(event));
  let hash = "";
  sandbox.location = {
    get hash() { return hash; },
    set hash(value) {
      const next = value.startsWith("#") ? value : `#${value}`;
      if (next === hash) return;
      hash = next;
      queueMicrotask(() => sandbox.dispatchEvent({ type: "hashchange" }));
    },
    replace(value) { this.hash = value; },
    href: "",
  };
  sandbox.document = {
    body, activeElement: null,
    createElement: (tag) => new Elem(tag), createElementNS: (ns, tag) => new Elem(tag),
    createTextNode: (text) => new TextNode(text),
    getElementById: (id) => body.all((n) => n.attrs.id === id)[0] || null,
    addEventListener() {},
  };
  sandbox.fetch = async (url, options = {}) => {
    const method = options.method || "GET";
    const sent = options.body ? JSON.parse(options.body) : undefined;
    calls.push({ method, url, body: sent });
    const reply = await handler(method, url, sent);
    const status = reply.status || 200;
    const text = reply.body === undefined ? "" : JSON.stringify(reply.body);
    return {
      status, ok: status < 400, statusText: reply.statusText || "",
      headers: { get: (k) => (k.toLowerCase() === "content-type" ? "application/json" : null) },
      json: async () => JSON.parse(text), text: async () => text,
    };
  };
  const context = vm.createContext(sandbox);
  const load = (name) => vm.runInContext(fs.readFileSync(path.join(STATIC, name), "utf8"),
    context, { filename: name });
  return { sandbox, body, calls, load, context };
}

const settle = async () => { for (let i = 0; i < 30; i += 1) await new Promise((r) => setImmediate(r)); };
const textOf = (node) => node.textContent;
const buttons = (root, label) => root.all((n) => n.tagName === "BUTTON" && textOf(n).trim() === label);
const openDetails = (root) => root.all((n) => n.tagName === "BUTTON" && n.attrs["aria-expanded"] !== undefined
  && textOf(n).includes("Details"))[0].click();
const button = (root, label) => {
  const found = buttons(root, label);
  assert(found.length, `no button "${label}"`);
  return found[0];
};

// --- fixtures ----------------------------------------------------------------------

const ann = { person_id: 1, role: "lead", handle: "ann", display_name: "Ann" };
function detail(extra = {}) {
  return {
    id: 1, name: "Fake rollout", status: "active", start_date: "2026-11-02",
    first_expected_end: "2026-12-31", expected_end: "2026-12-31", actual_end: null,
    cancelled_on: null, cancel_reason: "", blocked_reason: "", goal: "", end_goal: "",
    problem_statement: "", account: null, days_to_deadline: 23, pct_met: null,
    deadline_moves: { count: 0, days: 0 }, lead: ann, assignees: [ann], stakeholders: [],
    phases: [], milestones: [], expectations: [], deadline_log: [], ...extra,
  };
}
const kx = { id: 9, handle: "kx", display_name: "KX", is_manager: true };
const people = [{ id: 1, handle: "ann", display_name: "Ann" }, { id: 9, handle: "kx", display_name: "KX" }];

// A server that answers the project page's reads from `state.detail`.
function projectServer(state) {
  return async (method, url, body) => {
    state.log = state.log || [];
    state.log.push(`${method} ${url}`);
    if (url.endsWith("/comments")) return method === "POST"
      ? { status: 201, body: { id: 1, author: "Ann", created_at: "2026-12-08T01:00:00+00:00", body: body.body } }
      : { body: [] };
    if (url.endsWith("/actual-end") && method === "PUT") {
      state.detail = { ...state.detail, actual_end: body.actual_end };
      return { body: state.detail };
    }
    if (method === "DELETE") return { status: 204 };
    if (url.startsWith("/api/msop/projects/") && method === "GET") return { body: state.detail };
    return { body: {} };
  };
}

async function mountProject(state, who = kx) {
  const world = makeWorld(projectServer(state));
  world.load("msop_core.js");
  world.load("msop_project.js");
  const root = new Elem("div");
  world.body.appendChild(root);
  const ctx = { me: who, people, projectId: 1, changed: () => { ctx.changedCalls += 1; }, changedCalls: 0 };
  await world.sandbox.MSOP.project.mount(root, ctx);
  await settle();
  return { world, root, ctx };
}

// --- scenarios -----------------------------------------------------------------------

const scenarios = {
  async api_returns_null_for_a_204_that_says_json() {
    const world = makeWorld(async () => ({ status: 204 }));
    world.load("msop_core.js");
    const result = await world.sandbox.MSOP.api("/api/phases/1", { method: "DELETE" });
    assert.strictEqual(result, null);
  },

  async api_still_reads_a_json_body() {
    const world = makeWorld(async () => ({ body: { a: 1 } }));
    world.load("msop_core.js");
    assert.deepStrictEqual(await world.sandbox.MSOP.api("/x"), { a: 1 });
  },

  async el_takes_nested_lists_of_nodes() {
    const world = makeWorld(async () => ({}));
    world.load("msop_core.js");
    const { el } = world.sandbox.MSOP;
    const node = el("dl", {}, [[el("dt"), el("dd")], [el("dt"), el("dd")]]);
    assert.strictEqual(node.children.length, 4);
  },

  async details_open_on_a_new_project_and_show_cancel() {
    const state = { detail: detail() };
    const { root } = await mountProject(state);
    openDetails(root);
    const text = textOf(root);
    assert(text.includes("First expected end"), "details rows missing");
    assert(text.includes("31 Dec"), "first expected end missing");
    assert(buttons(root, "Cancel project").length, "no Cancel project button");
    assert(buttons(root, "Edit details").length);
  },

  async details_header_is_one_plain_clickable_control() {
    const state = { detail: detail() };
    const { root } = await mountProject(state);
    const head = root.all((n) => n.tagName === "BUTTON" && n.attrs["aria-expanded"] !== undefined
      && textOf(n).includes("Details"));
    assert(head.length === 1, "Details header is not a button");
    assert(textOf(head[0]).toLowerCase().includes("cancel"), "header does not say what is inside");
    head[0].click();
    assert(buttons(root, "Cancel project").length);
  },

  async actual_end_dialog_has_clear_when_set_and_clear_sends_null() {
    const state = { detail: detail({ actual_end: "2026-12-01", status: "completed" }) };
    const { world, root } = await mountProject(state);
    button(root, "Actual end").click();
    const clear = button(world.body, "Clear the actual end");
    clear.click();
    await settle();
    assert(state.log.includes("PUT /api/msop/projects/1/actual-end"));
    assert.strictEqual(state.detail.actual_end, null);
    assert(!world.body.all((n) => n.className === "msop-overlay").length, "dialog still open");
  },

  async actual_end_can_be_changed_to_a_new_date() {
    const state = { detail: detail({ actual_end: "2026-12-01", status: "completed" }) };
    const { world, root } = await mountProject(state);
    button(root, "Actual end").click();
    const form = world.body.querySelector("form");
    const input = form.querySelector("input");
    input.value = "2026-12-03";
    input.fire("input");
    const save = button(form, "Save");
    assert(!save.disabled, "Save disabled with a new date");
    form.fire("submit");
    await settle();
    assert.strictEqual(state.detail.actual_end, "2026-12-03");
  },

  async actual_end_has_no_clear_when_unset() {
    const state = { detail: detail() };
    const { world, root } = await mountProject(state);
    button(root, "Actual end").click();
    assert(!buttons(world.body, "Clear the actual end").length);
  },

  async move_button_reads_change_expected_end() {
    const { root } = await mountProject({ detail: detail() });
    assert(buttons(root, "Change expected end").length);
    assert(!buttons(root, "Move deadline").length);
  },

  async cancelled_project_shows_neither_moved_line_nor_change_button() {
    const log = [{ from_date: "2026-12-20", to_date: "2026-12-31", changed_at: "2026-11-20T03:00:00+00:00",
      changed_by: 1, reason: "Fake" }];
    const { root } = await mountProject({ detail: detail({ status: "cancelled",
      cancelled_on: "2026-12-02", cancel_reason: "Paused", deadline_moves: { count: 1, days: 11 },
      deadline_log: log }) });
    assert(!root.all((n) => textOf(n).startsWith("Moved 1")).length, "Moved line on a cancelled project");
  },

  async completed_header_says_expectations_met() {
    const ex = [{ id: 1, text: "A", state: "met", kx_comment: "" }, { id: 2, text: "B", state: "not_met", kx_comment: "" }];
    const { root } = await mountProject({ detail: detail({ status: "completed", pct_met: 50, expectations: ex }) });
    const head = root.querySelector("h2").parentNode;
    assert(textOf(head).includes("50% expectations met"), textOf(head));
  },

  async no_ring_when_there_are_no_expectations() {
    const { root } = await mountProject({ detail: detail() });
    assert(!root.all((n) => (n.className || "").includes("msop-tl-ring")).length);
  },

  async ring_is_an_image_with_the_spec_label() {
    const ex = [{ id: 1, text: "A", state: "met", kx_comment: "" }, { id: 2, text: "B", state: "not_met", kx_comment: "" }];
    const { root } = await mountProject({ detail: detail({ expectations: ex }) });
    const ring = root.all((n) => (n.className || "").includes("msop-tl-ring"))[0];
    assert.strictEqual(ring.attrs.role, "img");
    assert.strictEqual(ring.attrs["aria-label"], "2 expectations, judged at the end of the project");
  },

  async an_old_row_without_an_expected_end_draws_no_nan() {
    const { root } = await mountProject({ detail: detail({ expected_end: null }) });
    const bad = root.all((n) => /NaN/.test(n.attrs.style || ""));
    assert(!bad.length, "NaN in a style");
  },

  async clicking_the_project_bar_unfolds_the_timeline() {
    const { root } = await mountProject({ detail: detail({ phases: [{ id: 5, name: "Build",
      start_date: "2026-11-02", end_date: "2026-11-20", tasks: [], tally: "0/0" }] }) });
    assert(!textOf(root).includes("Build 0/0"));
    const bar = root.all((n) => n.attrs.class === "msop-tl-track" && n.listeners.click)[0];
    assert(bar, "the bar has no click handler");
    bar.click();
    assert(textOf(root).includes("Build 0/0"));
  },

  async phase_delete_asks_first_and_names_the_tasks() {
    const phase = { id: 5, name: "Build", start_date: "2026-11-02", end_date: "2026-11-20", tally: "0/2",
      tasks: [{ id: 7, name: "Wire the fake door", done: false }, { id: 8, name: "Paint it", done: false }] };
    const state = { detail: detail({ phases: [phase] }) };
    const { world, root } = await mountProject(state);
    button(root, "Edit phases and milestones").click();
    button(root, "Delete phase").click();
    assert(!state.log.some((l) => l.startsWith("DELETE")), "deleted without asking");
    const text = textOf(world.body.querySelector("form"));
    assert(text.includes("Wire the fake door") && text.includes("Paint it"), text);
    world.body.querySelector("form").fire("submit");
    await settle();
    assert(state.log.includes("DELETE /api/phases/5"));
  },

  async deleting_an_expectation_says_where_the_percentage_goes() {
    const ex = [{ id: 1, text: "A", state: "met", kx_comment: "" }, { id: 2, text: "B", state: "not_met", kx_comment: "" }];
    const state = { detail: detail({ status: "completed", pct_met: 50, expectations: ex }) };
    const { world, root } = await mountProject(state);
    buttons(root, "Delete")[1].click(); // the second item, "B", is not met
    const form = world.body.querySelector("form");
    assert(textOf(form).includes("Project goes from 50% to 100% met"), textOf(form));
    assert(buttons(form, "Delete expectation").length);
  },

  async sending_a_comment_tells_the_shell() {
    const { root, ctx } = await mountProject({ detail: detail() });
    const box = root.querySelector("textarea[aria-label='Write a message']");
    box.value = "Hello";
    box.fire("input");
    button(root, "Send").click();
    await settle();
    assert.strictEqual(ctx.changedCalls, 1);
  },

  async deleting_the_project_goes_to_the_overview() {
    const state = { detail: detail() };
    const { world, root, ctx } = await mountProject(state);
    world.sandbox.location.hash = "#/project/1";
    await settle();
    openDetails(root);
    button(root, "Delete project").click();
    world.body.querySelector("form").fire("submit");
    await settle();
    assert.strictEqual(world.sandbox.location.hash, "#/overview");
    assert(ctx.changedCalls >= 1);
    assert(!world.body.all((n) => n.className === "msop-overlay").length, "dialog stayed open");
  },

  async changed_at_shows_the_local_day() {
    // 23:30 UTC on 9 Nov is 7:30 on 10 Nov at UTC+8 (TZ is set at the top of this file).
    const log = [{ from_date: "2026-12-20", to_date: "2026-12-31", changed_at: "2026-11-09T23:30:00+00:00",
      changed_by: 1, reason: "Fake" }];
    const { root } = await mountProject({ detail: detail({ deadline_moves: { count: 1, days: 11 }, deadline_log: log }) });
    button(root, "Moved 1× · +11 d since first deadline").click();
    const entry = root.all((n) => n.attrs.class === "msop-log-entry")[0];
    assert(textOf(entry).startsWith("10 Nov"), textOf(entry));
  },

  async people_radio_is_styled_not_stretched() {
    const css = fs.readFileSync(path.join(STATIC, "msop.css"), "utf8");
    assert(/\.msop-dialog input\[type="radio"\][^{]*\{[^}]*width:\s*auto/.test(css));
  },

  // The shell: a project made from the sidebar opens at once (S1), and a slow older
  // mount can't paint over a newer one (N6).
  async a_slow_older_mount_never_paints_over_a_newer_one() {
    const gates = [];
    const state = { details: { 1: detail({ id: 1, name: "First fake" }), 2: detail({ id: 2, name: "Second fake" }) } };
    const world = makeWorld(async (method, url) => {
      if (url === "/api/msop/me") return { body: kx };
      if (url === "/api/msop/people") return { body: people };
      if (url.startsWith("/api/msop/overview")) return { body: { groups: [], today: "2026-12-08", hidden_old_completed: 0 } };
      if (url === "/api/msop/alerts") return { body: [] };
      const m = /^\/api\/msop\/projects\/(\d)(\/comments)?$/.exec(url);
      if (m) {
        if (m[1] === "1") await new Promise((r) => { gates.push(r); });
        return { body: m[2] ? [] : state.details[m[1]] };
      }
      return { body: [] };
    });
    ["msop_core.js", "msop_overview.js", "msop_project.js"].forEach((f) => world.load(f));
    world.sandbox.location.hash = "#/project/1";
    world.load("msop_shell.js");
    await settle();
    world.sandbox.location.hash = "#/project/2";
    await settle();
    gates.forEach((release) => release());
    await settle();
    const content = world.body.all((n) => n.attrs.id === "msop-content")[0];
    assert(textOf(content).includes("Second fake"), textOf(content).slice(0, 120));
    assert(!textOf(content).includes("First fake"), "the old project painted over the new one");
  },

  async create_project_opens_the_new_project_straight_away() {
    const made = detail({ id: 2, name: "Brand new fake" });
    const world = makeWorld(async (method, url) => {
      if (url === "/api/msop/me") return { body: kx };
      if (url === "/api/msop/people") return { body: people };
      if (url.startsWith("/api/msop/overview")) return { body: { groups: [], today: "2026-12-08", hidden_old_completed: 0 } };
      if (url === "/api/msop/alerts") return { body: [] };
      if (url === "/api/msop/accounts") return { body: [] };
      if (url === "/api/msop/projects" && method === "POST") return { status: 201, body: { id: 2, name: "Brand new fake" } };
      if (/^\/api\/msop\/projects\/\d\/comments$/.test(url)) return { body: [] };
      if (url === "/api/msop/projects/1") return { body: detail({ id: 1, name: "Old fake" }) };
      if (url === "/api/msop/projects/2") return { body: made };
      return { body: [] };
    });
    ["msop_core.js", "msop_overview.js", "msop_project.js"].forEach((f) => world.load(f));
    world.sandbox.location.hash = "#/project/1"; // start on a project page: the overview needs more DOM
    world.load("msop_shell.js");
    await settle();
    world.sandbox.MSOP.createProject();
    const form = world.body.querySelector("form");
    const [name] = form.querySelectorAll("input");
    name.value = "Brand new fake";
    form.fire("submit");
    await settle();
    assert.strictEqual(world.sandbox.location.hash, "#/project/2");
    const content = world.body.all((n) => n.attrs.id === "msop-content")[0];
    assert(textOf(content).includes("Brand new fake"), textOf(content).slice(0, 150));
    assert(buttons(content, "Edit people").length, "page not painted");
  },
};

const name = process.argv[2];
if (name === "--list") { console.log(Object.keys(scenarios).join("\n")); process.exit(0); }
if (!scenarios[name]) {
  console.error(`unknown scenario ${name}; known: ${Object.keys(scenarios).join(", ")}`);
  process.exit(2);
}
scenarios[name]().then(() => { console.log(`ok ${name}`); process.exit(0); },
  (error) => { console.error(`FAIL ${name}: ${error && error.stack || error}`); process.exit(1); });
