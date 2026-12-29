/* Mastermind, calm front end, on the real API.
 *
 * A second front end beside the old one (app.js), built from the agreed
 * decisions mockup in .design/redesign/. Sprint is the amendment 19 page; the
 * whole file is still edited as markdown in the classic Sprint tab. Every page action is one call to one route with one
 * field changed (operations-and-tests.md), so a future MCP can do the same
 * without this page.
 *
 * Glance first: counts, colour and the owner say where things stand; the why
 * sits in a hover tip, and instructions are `?` tips.
 *
 * Rules held here (CLAUDE.md):
 * - nothing reschedules by itself: a move lists every date it would write;
 * - no count per person outside the year review (amendment 16), and the person
 *   filter saves nothing;
 * - nothing outside that page sums points across sprint files: Home reads the
 *   current file only;
 * - nothing derives from a deliverable tick except drawing it;
 * - a live refresh never writes into the field that has focus (see `render` and
 *   "a redraw that leaves the caret alone").
 */
(() => {
'use strict';

/* ---------- small helpers ---------- */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const MONTHS_LONG = ['January','February','March','April','May','June','July','August','September','October','November','December'];
const DOW = ['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
const d = s => { if (!s) return null; const [y, m, x] = String(s).slice(0, 10).split('-').map(Number); return new Date(y, m - 1, x); };
const pad = n => String(n).padStart(2, '0');
const iso = t => t ? `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}` : '';
const add = (t, n) => new Date(t.getFullYear(), t.getMonth(), t.getDate() + n);
const days = (a, b) => Math.round((b - a) / 864e5);
const fmt = t => t ? `${t.getDate()} ${MON[t.getMonth()]}` : '';
const fmtY = t => t ? `${t.getDate()} ${MON[t.getMonth()]} ${t.getFullYear()}` : '';
const sign = n => (n > 0 ? '+' : '') + n;
let TODAY = new Date(); TODAY = new Date(TODAY.getFullYear(), TODAY.getMonth(), TODAY.getDate());
const plural = (n, w, ws) => `${n} ${n === 1 ? w : (ws || w + 's')}`;

/* ---------- icons (the mockup's set) ---------- */
const I = {
  home:'<path d="M4 11.5 12 5l8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
  road:'<path d="M4 7h9M7 12h11M11 17h9"/>',
  sprint:'<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M4 10h16M9 3v4M15 3v4"/>',
  idea:'<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  find:'<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4-4"/>',
  chev:'<path d="m9 6 6 6-6 6"/>',
  more:'<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  drag:'<circle cx="9" cy="6" r="1.2"/><circle cx="15" cy="6" r="1.2"/><circle cx="9" cy="12" r="1.2"/><circle cx="15" cy="12" r="1.2"/><circle cx="9" cy="18" r="1.2"/><circle cx="15" cy="18" r="1.2"/>',
  sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon:'<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  gear:'<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  flag:'<path d="M5 21V4h12l-2 4 2 4H5"/>',
  warn:'<path d="M12 4 2.5 20h19z"/><path d="M12 10v4M12 17.2v.1"/>',
  x:'<path d="M6 6l12 12M18 6 6 18"/>',
  check:'<path d="m5 12.5 4.5 4.5L19 7"/>',
  folder:'<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  link:'<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  grid:'<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>',
  board:'<rect x="4" y="4" width="4.5" height="16" rx="1.5"/><rect x="10" y="4" width="4.5" height="10" rx="1.5"/><rect x="16" y="4" width="4.5" height="13" rx="1.5"/>',
  map:'<circle cx="12" cy="12" r="3"/><circle cx="5" cy="5" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="19" cy="18" r="2"/><path d="m6.5 6.5 3.3 3.3M17.4 7.2l-3 2.7M7.4 17.6l2.5-3M17.4 16.7l-2.9-2.5"/>',
  filter:'<path d="M4 6h16M7 12h10M10 18h4"/>',
  win:'<path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M8 5.5H5a3 3 0 0 0 3.2 4M16 5.5h3a3 3 0 0 1-3.2 4M12 13v4M8.5 20h7M10 20c0-2 .8-3 2-3s2 1 2 3"/>',
  note:'<path d="M5 5h14v10.5H10.5L5 20z"/>',
  issue:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.2"/>',
  old:'<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>'
};
const ic = (k, s = 18, w = 1.7) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${I[k]}</svg>`;

/* ---------- state ---------- */
const st = {
  view: 'home', pid: 0, pmode: 'time', win: 'quarter', off: 0,
  f: {track: new Set(), status: new Set(['dated', 'active', 'overdue', 'ready']), tier: new Set(), kind: new Set(), person: ''},
  as: '',                  // Home's "show for @handle", from the link only, never stored
  wnp: 0,                  // Wins: which project, from the link only
  open: new Set(), msOpen: new Set(), fold: new Set(), adding: 0, draft: null, newrow: null, unsaved: [], fopen: false, shot: false, arch: false, showIdeas: true, showDone: false,
  spn: 0, smode: '',       // Sprint: which file, and a mode picked by hand (else today against its dates)
  mode: 'light'
};
/* What the server last said. Thrown away on reload; nothing about who looks is kept. */
const S = {
  me: '', armed: false, people: [], projects: [], late: {groups: [], ready: []}, portfolio: null, graph: null,
  plan: null, planId: 0, blame: {}, versions: {}, mine: null, sprint: null, sprints: [],
  releases: [], personRows: {}, settings: null, causesFromServer: null, loaded: false, error: '',
  wins: null, spage: undefined,   // not read yet; `spage` null is a team with no sprint file
  statuses: null, issues: null, issuesAt: 0
};
try { const m = localStorage.getItem('mm-calm-mode'); st.mode = m === 'dark' || m === 'light' ? m : (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); } catch (e) {}

try { st.ptab = localStorage.getItem('mm-calm-tab') === 'live' ? 'live' : 'plan'; } catch (e) { st.ptab = 'plan'; }
st.built = new Set(); st.cameAll = new Set(); st.tabFor = '';

/* The cause list (amendment 17). The team may add a word; the server's list wins once it sends one. */
const BASE_CAUSES = ['Scope grew', 'Estimate was off', 'Waiting on another team', 'People away', 'Priority changed', 'Other'];
const causes = () => {
  const s = S.settings || {}, raw = S.causesFromServer && S.causesFromServer.length ? S.causesFromServer : s.causes || s.cause_list;
  const list = Array.isArray(raw) ? raw : typeof raw === 'string' && raw.trim() ? raw.split(/\n|,/).map(x => x.trim()).filter(Boolean) : [];
  return list.length ? list : BASE_CAUSES;
};
const repeatThreshold = () => +((S.settings || {}).repeat_cause_threshold) || 2;
const NOTE_MAX = 200;   // amendment 18: what was delivered, and the close sentence

/* ---------- the API (the contract app.js uses) ---------- */
class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === 'string' ? detail : (detail && (detail.message || detail.error)) || `Request failed (${status})`);
    this.status = status; this.detail = detail;
  }
}
let revision = 0;
async function api(path, opt = {}) {
  const method = (opt.method || 'GET').toUpperCase();
  const res = await fetch(path, {method, headers: {'Content-Type': 'application/json'}, body: opt.body !== undefined ? JSON.stringify(opt.body) : undefined});
  if (res.status === 401) { location.href = '/auth/signin?next=' + encodeURIComponent(location.pathname + location.hash); throw new ApiError(401, 'Signed out'); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch (e) {}
    /* Amendment 15/17: a committed date moves only with a reason and a cause. The
       server says so with `needs_reason`; ask once, resend the same write with
       both. Cancelling reads as "not saved", and the caller re-reads the truth. */
    if (res.status === 422 && detail && detail.needs_reason && opt.body !== undefined && !opt.asked) {
      const r = await askWhy({fields: detail.fields || [], ...(opt.why || {})});
      if (r) return api(path, {...opt, asked: true, body: {...opt.body, reason: r.why, cause: r.cause}});
      throw new ApiError(499, 'Not saved: a committed date moves only with a reason.');
    }
    throw new ApiError(res.status, detail);
  }
  if (method !== 'GET') revision++;
  return res.status === 204 ? null : res.json();
}

/* ---------- render loop: never write into a field that has focus ----------
 * A live refresh (somebody else's write, or our own save coming back) re-reads
 * and redraws. Replacing the field someone is in, or setting its `.value`,
 * resets the browser's change tracking, so their edit would be lost silently.
 * So a redraw of the page already on screen goes in around that field (`paint`,
 * under "live updates"), and everything else on the page stays current.
 *
 * `render(true)` is a person's own act (another page, a row opened) and puts the
 * page in afresh. Any other redraw that cannot go in around the caret waits:
 * while a drag is on, and for the part of the page the caret's own row has gone
 * from. It is re-checked when focus leaves, after the next field has taken it. */
const EDITABLE = 'input:not([type=checkbox]):not([type=radio]):not([type=button]), textarea, select, [contenteditable="true"]';
function editingNow() {
  if (pressing) return true;   // a button replaced between press and release never gets its click
  const a = document.activeElement;
  if (a && a !== document.body && a.matches && a.matches(EDITABLE) && a.closest('#view, #side')) return true;
  const pk = $('#pk'); return !!(pk && pk.innerHTML);
}
let renderWanted = false, drawnAt = '';
/* What a page cannot be drawn without. `S.loaded` only says that some page has
   been read, and the next one reads other things: until they are here it says
   Loading, never an empty answer. What is here already is drawn at once. The
   project, Issues and the review look after their own. */
const NEEDS = {home: () => S.portfolio, plan: () => S.portfolio && (st.pmode === 'time' || S.graph), sprint: () => S.spage !== undefined, wins: () => S.wins};
const isRead = () => S.loaded && (!NEEDS[st.view] || !!NEEDS[st.view]());
function render(force) {
  const read = isRead(), at = [read, st.view, st.pid, st.view === 'sprint' && S.spage ? S.spage.number : st.spn, st.pmode, st.shot].join();
  soft = !force && at === drawnAt;
  if (!force && (pressing || liveBusy() || (!soft && editingNow()))) { renderWanted = true; return false; }
  drawnAt = at; changed = [];
  const a = caret = document.activeElement, key = a && a.dataset ? a.dataset.k : null;
  document.documentElement.dataset.mode = st.mode;
  clearLive();
  side();
  const v = $('#view');
  renderWanted = !paint(v, !read ? `<div class="page"><p class="lede">${S.error ? esc(S.error) : 'Loading…'}</p></div>` : VIEWS[st.view]());
  after[st.view] && read && after[st.view]();
  if (!(soft && mention.el && mention.el === document.activeElement)) mentionClose();
  drawMentions(); $$('#view textarea.grow').forEach(grow);
  drawBlame();
  if (soft && live.remote) flash(changed);
  live.remote = false;
  sendHere(); drawLive(true);
  if (key && document.activeElement !== a) { const back = $(`[data-k="${CSS.escape(key)}"]`); if (back && !back.matches(EDITABLE)) back.focus({preventScroll: true}); }
  return true;
}
document.addEventListener('focusout', () => setTimeout(() => { if (renderWanted) render(); }, 0));
/* Leaving a box by pressing a button saves the box, and the save redraws: that
   waits for the button to come up, or the first press on it would be lost. */
let pressing = false, onRelease = [];
const afterPress = fn => { pressing ? onRelease.push(fn) : setTimeout(fn, 0); };
document.addEventListener('pointerdown', () => { pressing = true; }, true);
document.addEventListener('click', () => { pressing = false; }, true);
['pointerup', 'pointercancel'].forEach(x => document.addEventListener(x, () => setTimeout(() => {
  pressing = false; onRelease.splice(0).forEach(fn => fn()); if (renderWanted) render(); }, 0), true));

/* ---------- loading ---------- */
let loadSeq = 0;
async function load() {
  const seq = ++loadSeq;
  TODAY = new Date(); TODAY = new Date(TODAY.getFullYear(), TODAY.getMonth(), TODAY.getDate());
  const want = [api('/api/projects'), api('/api/late')];
  const v = st.view;
  if (v === 'home') want.push(api('/api/portfolio'), loadMine(st.as || S.me), loadSprint());
  if (v === 'plan') want.push(api('/api/portfolio'), api('/api/graph'), st.f.person ? loadPerson(st.f.person).catch(() => null) : null, api('/api/milestones').then(r => { S.allMs = r.map(m => ({...m, achieved: m.achieved ?? (m.done ? 1 : 0)})); }).catch(() => null));
  if (v === 'project' && st.pid) want.push(api('/api/portfolio'), loadProject(st.pid), loadWins());
  if (v === 'wins') want.push(loadWins());
  if (v === 'sprint') want.push(loadSprintPage());
  if (v === 'review') want.push(loadReview());
  try {
    const [projects, late, portfolio, graph] = await Promise.all(want);
    if (seq !== loadSeq) return false;
    S.projects = projects; S.late = late;
    S.portfolio = portfolio || S.portfolio;
    if (v === 'plan') S.graph = graph;
    if (!S.settings && projects.length && !(v === 'project')) loadSettings(projects[0].id);
    S.loaded = true; S.error = '';
  } catch (e) {
    if (seq !== loadSeq) return false;
    S.error = e.status === 404 ? 'Not found.' : `Could not load: ${e.message}`;
    S.loaded = v === 'project' ? false : S.loaded;
    if (v === 'project' && e.status === 404) { S.loaded = true; S.plan = null; }
  }
  if (v === 'home') loadRepeats();
  if (!S.issues) loadIssuesOn().then(on => { if (on || st.view === 'issues') render(); });
  if (!S.causesFromServer) { S.causesFromServer = []; api('/api/causes').then(r => { S.causesFromServer = r.causes; }).catch(() => {}); }
  return true;
}
async function refresh() { if (await load()) render(); }
async function loadSettings(pid) {
  try { const p = await api(`/api/projects/${pid}`); S.settings = p.settings; } catch (e) {}
}
/* A delete waits as long as its Undo does and is only then sent, as in app.js. So
   Undo forgets it: the row keeps its number, and with it every D- link in a
   sprint file, its history and its first promise. */
const UNDO_MS = 8000;
const leaving = new Map();   // `kind:id` -> {path, timer}
const stays = (kind, row) => !leaving.has(`${kind}:${row.id}`);
const prune = plan => plan && ({...plan, live: plan.live && {...plan.live, log: plan.live.log.filter(z => stays('live_note', z))}, milestones: plan.milestones.filter(m => stays('milestone', m)), phases: plan.phases.map(q => ({...q, deliverables: (q.deliverables || []).filter(z => stays('deliverable', z))}))});
function removeLater(kind, row) {
  const key = `${kind}:${row.id}`, path = `/api/${ENT_PATH[kind]}/${row.id}`, draw = () => { if (S.plan && S.planRead) S.plan = prune(S.planRead); render(true); };
  const send = async () => { try { await api(path, {method: 'DELETE'}); } catch (e) { fail(e); } await load(); leaving.delete(key); if (S.planRead) S.plan = prune(S.planRead); render(); };
  leaving.set(key, {path, timer: setTimeout(send, UNDO_MS)}); draw();
  toast(`${row.name} removed.`, () => { const one = leaving.get(key); if (one) clearTimeout(one.timer); leaving.delete(key); draw(); });
}
window.addEventListener('pagehide', () => { for (const {path, timer} of leaving.values()) { clearTimeout(timer); fetch(path, {method: 'DELETE', keepalive: true}); } leaving.clear(); });
let planAsked = 0, planKept = 0;
async function loadProject(id) {
  const seq = ++planAsked, plan = await api(`/api/projects/${id}`);
  if (seq < planKept || id !== st.pid) return plan;   // a read answered late: another project is open by now, or a newer answer is in
  planKept = seq;
  S.planRead = plan; S.plan = prune(plan); S.planId = id; S.settings = plan.settings;
  if (!S.people.length) api('/api/people').then(p => { S.people = p; drawMentions(); }).catch(() => {});
  loadBlame(plan); loadVersions(plan);
  return plan;
}
async function loadMine(h) {
  if (!h) { S.mine = null; return; }
  try { S.mine = await api('/api/mine?handle=' + encodeURIComponent(h)); } catch (e) { S.mine = null; }
}
/* The current sprint file, and only it: nothing sums across files (NN 8). */
async function loadSprint() {
  try {
    const list = await api('/api/sprints'); S.sprints = list;
    const today = iso(TODAY);
    const cur = list.find(s => s.window && s.window.start <= today && today < s.window.end) || null;   // the handover day is the next sprint's, as on its page
    S.sprint = cur ? await api(`/api/sprints/${cur.number}`) : null;
    if (S.sprint) S.sprint.window = cur.window;
  } catch (e) { S.sprint = null; }
}
/* "Works on": open sprint rows naming the person, with a D- link, read through
   /api/mine and the deliverable list. Read each time; nothing is stored. */
async function loadPerson(h) {
  const [mine, dl] = await Promise.all([api('/api/mine?handle=' + encodeURIComponent(h)), api('/api/deliverables')]);
  const byId = Object.fromEntries(dl.map(x => [x.id, x.project_id]));
  const ids = new Set();
  (mine.rows || []).filter(r => r.state !== 'done').forEach(r => (r.refs || []).forEach(x => { if (byId[x]) ids.add(byId[x]); }));
  S.personRows[h.toLowerCase()] = ids;
}
async function loadPeople() { if (!S.people.length) { try { S.people = await api('/api/people'); } catch (e) {} } return S.people; }

/* ---------- live updates ----------
 * One socket. Down it come "something changed" (read again) and the roll of who
 * is here; up it go where the caret is (`here`), that it is still typing
 * (`active`) and a field asked for (`take`). app.js speaks the same protocol
 * with the same field names, so the two front ends see and hold each other.
 *
 * **A hold is a caret, not a lock.** It lives in the server's memory beside an
 * open socket and dies with it; no write consults it, and a 409 is still the
 * only refusal on a row. Nothing about who is here is stored, anywhere.
 *
 * How a field takes part: it is found by `LIVE_NAMES` below. `data-blame-at`
 * (every project, phase, deliverable and checkpoint field) and `data-sc` (every
 * sprint cell) are enough by themselves; anything else, a wrapper round several
 * boxes included, says `data-live="project:12:goal"`, and `data-live=""` stays
 * out. Boxes sharing one name are held together. */
const WS_SIGN_IN_REQUIRED = 1008;   // main.py: the gate is armed and this page has no session
const HOLD_IDLE_MS = 30000;         // main.py's HOLD_IDLE_SECONDS decides; this only shows the button
const PING_MS = 5000;
const live = {me: 0, name: '', resume: '', users: [], heard: 0, down: false, said: '', holding: '', btn: '', fresh: '', want: null, pinged: 0, sig: '', tick: 0, rev: 0, remote: false, drag: false};
let sock = null, sockTries = 0, sockTimer = 0, sockRetry = 0;
function connect() {
  clearTimeout(sockRetry);
  try { sock = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws' + (live.resume ? '?was=' + encodeURIComponent(live.resume) : '')); } catch (e) { return; }
  sock.onopen = () => { if (sockTries) refresh(); sockTries = 0; live.down = false; live.said = ''; sendHere(); drawLive(); };
  sock.onmessage = e => {
    let m; try { m = JSON.parse(e.data); } catch (x) { return; }
    if (m.type === 'welcome') { live.me = m.id; live.name = m.name; live.resume = m.resume || ''; live.said = ''; sendHere(); }
    else if (m.type === 'presence') { live.users = m.users || []; live.heard = Date.now(); onRoll(); }
    else if (m.type === 'changed' && concerns(m)) { clearTimeout(sockTimer); sockTimer = setTimeout(() => { live.remote = live.remote || revision === live.rev; live.rev = revision; refresh(); }, 120); }
  };
  /* While it is down nothing here knows where anybody is, so nobody is drawn. */
  sock.onclose = ev => {
    sock = null; live.users = []; live.holding = ''; live.down = true; drawLive();
    if (ev.code === WS_SIGN_IN_REQUIRED) { location.href = '/auth/signin?next=' + encodeURIComponent(location.pathname + location.hash); return; }   // and no reconnect: the next one would be refused too
    sockTries++; sockRetry = setTimeout(connect, Math.min(10000, 500 * 2 ** sockTries));
  };
}
/* A lid opened or a network back: do not sit out the rest of the wait. */
const reconnectNow = () => { if (!sock && live.down && document.visibilityState === 'visible') connect(); };
document.addEventListener('visibilitychange', reconnectNow); window.addEventListener('online', reconnectNow);
/* A sprint file no part of this page is drawn from is not worth a read, nor is
   the echo of a write this page already holds. */
function concerns(m) {
  if (m.scope !== 'sprint') return true;
  if (m.key === 'template' || st.view === 'project') return false;
  if (st.view === 'plan') return !!st.f.person;
  if (st.view !== 'sprint' || !S.spage) return true;
  return m.key === S.spage.number ? m.mtime !== S.spage.mtime : !S.sprints.some(s => s.number === m.key);
}
const sendLive = m => { try { if (sock && sock.readyState === 1) { sock.send(JSON.stringify(m)); return true; } } catch (e) {} return false; };

/* ----- what a field is called: app.js's `data-presence`, letter for letter -----
   A sprint cell is `sprint:<file>:<block>:cell:<row>:<column>`. A subtask is a
   line of the task cell, so it is that cell; so are the task's tag and buttons. */
const cellName = (block, row, col) => S.spage && col >= 0 ? `sprint:${S.spage.number}:${block}:cell:${row}:${col}` : '';
const taskAt = el => { const box = el.closest('[data-srow]')?.querySelector('[data-sc$=":task"]'); return box ? box.dataset.sc.split(':') : null; };
const LIVE_NAMES = [
  ['[data-live]', el => el.dataset.live],
  ['[data-sc]', el => cellName(...el.dataset.sc.split(':'))],
  ['[data-sub], [data-draft], [data-act="srlink"], [data-act="srsub"], [data-act="srsubrm"]', el => { const t = taskAt(el); return t ? cellName(...t) : ''; }],
  ['[data-act="srstatus"]', el => { const t = taskAt(el), T = t && S.spage && S.spage.tables.find(x => x.block === +t[0]); return T ? cellName(t[0], t[1], T.positions.status) : ''; }],
  ['[data-goal]', el => `quarter_goal:${el.dataset.goal}:goal`],
  ['#fm[aria-label="Project settings"] [name="v"]', () => `project:${st.pid}:velocity_override`],
  /* The status tag only explains itself and Reach is a tick: neither is ever held. */
  ['[data-blame-at]:not([data-act="ladder"], [data-act="reach"])', el => el.dataset.blameAt]
];
const LIVE_SEL = LIVE_NAMES.map(x => x[0]).join(', ');
const liveName = el => el ? LIVE_NAMES.find(([sel]) => el.matches(sel))[1](el) || '' : '';
const liveEl = el => el && el.closest ? el.closest(LIVE_SEL) : null;
const liveFields = key => $$(LIVE_SEL).filter(el => { const n = liveName(el); return n && covers(key, n); });
/* Classic can hold a whole block of the file; that holds every cell of it. */
const covers = (held, name) => held === name || name.startsWith(held + ':cell:');
const others = () => live.users.filter(u => u.id !== live.me);
const holderOf = name => name ? others().find(u => u.holding && covers(u.holding, name)) : null;

/* Where this page is. A picker belongs to the button that opened it, and a
   button is only being edited while its picker is open. */
function liveField() {
  const a = document.activeElement; if (!a || a === document.body) return '';
  if (a.closest('#pk')) return live.btn;
  return a.matches('button, input[type=checkbox]') ? '' : liveName(liveEl(a));
}
function sendHere() {
  const view = st.view === 'plan' ? st.pmode === 'map' ? 'map' : 'portfolio' : st.view;   // classic's names for them
  const place = {view, key: st.view === 'project' ? st.pid : st.view === 'sprint' ? S.spage ? S.spage.number : st.spn || null : null, field: liveField()}, now = JSON.stringify(place);
  if (now !== live.said && sendLive({type: 'here', ...place})) live.said = now;
}
document.addEventListener('focusin', e => {
  if (!e.target.closest('#pk')) live.btn = e.target.matches('button') ? liveName(liveEl(e.target)) : '';
  if (live.fresh && liveField() !== live.fresh) live.fresh = '';
  sendHere();
});
document.addEventListener('focusout', () => setTimeout(sendHere, 0));   // after the next field has it: no moment of nothing between two
/* Typing is what keeps a hold, not a caret parked in a box over lunch. */
document.addEventListener('input', e => {
  live.fresh = '';
  if (!liveField() || Date.now() - live.pinged < PING_MS) return;
  live.pinged = Date.now(); sendLive({type: 'active'});
});

/* The roll arrived. */
function onRoll() {
  const me = live.users.find(u => u.id === live.me), had = live.holding, a = document.activeElement, name = liveField(), by = holderOf(name);
  live.holding = me ? me.holding : '';
  if (by && !a.closest('#pk')) {
    /* Somebody else has the box this caret is in: they took it, or got there
       first. What was typed is saved now, as leaving the box would save it. */
    if (typedIn(a) || a.isContentEditable) {
      const kept = typedIn(a), saves = a.matches('[data-was], [data-pf], [data-draft]'); a.blur();
      if (kept || had === name) tellAt(a, `${whoIs(by)} took this field.${kept ? saves ? ' What you typed is being saved.' : ' What you typed is still in it.' : ''}`, 6000);
    } else live.fresh = name;
  } else if (name && me && !live.holding) { live.said = ''; sendHere(); }   // it came free while this caret waited in it
  drawLive();
  const w = live.want; if (!w) return;
  if (live.holding === w.hold) {
    live.want = null; const el = liveFields(w.name).find(x => x.dataset.k === w.k) || liveFields(w.name)[0]; if (!el) return;
    if (el.matches('button')) { el.click(); return; }
    const box = el.matches(EDITABLE) ? el : el.querySelector(EDITABLE); if (!box) return;
    box.focus(); live.fresh = w.name;   // theirs may still be on its way to the file
  } else if (Date.now() > w.until) live.want = null;
}

/* ----- drawn on the page: an edge, who, and after a while the way to take it ----- */
const LIVE_HUES = 6;   // app.js's, so one person is one colour in both
const liveHue = n => [...n].reduce((t, c) => (t + c.charCodeAt(0)) % 997, 0) % LIVE_HUES;
const initials = n => { const p = n.split(/[.\-_\s]+/).filter(Boolean); return (p.length > 1 ? p[0][0] + p[1][0] : n.slice(0, 2)).toUpperCase(); };
/* With the gate off everybody is a guest-N, so only a real name can be one's own. */
const whoIs = u => S.armed && u.name === live.name ? 'You, in another window' : u.name;
const freeAt = u => live.heard + Math.max(0, HOLD_IDLE_MS - (u.idle_ms || 0));
const heldTip = u => S.armed && u.name === live.name ? 'You are editing this in another window' : `${u.name} is editing this. It frees when they move on.`;
function lock(el, u) {
  if (el.matches('input[type=checkbox]')) return;   // a tick is never held
  if (!el.matches(`button, ${EDITABLE}`)) { $$(`button, ${EDITABLE}`, el).forEach(x => lock(x, u)); return; }
  el.classList.add('held', 'lvh' + liveHue(u.name)); el.dataset.heldBy = u.id;
  if (el.isContentEditable) { el.contentEditable = 'false'; el.dataset.heldRich = ''; }
  else if (el.matches('button')) el.setAttribute('aria-disabled', 'true');
  else if (!el.readOnly) { el.readOnly = true; el.dataset.heldRo = ''; }   // readable, and in the tab order still
}
function clearLive() {
  $$('.lvp').forEach(x => x.remove());
  $$('.held').forEach(el => {
    el.classList.remove('held', ...Array.from({length: LIVE_HUES}, (_, i) => 'lvh' + i)); delete el.dataset.heldBy;
    if ('heldRich' in el.dataset) { el.contentEditable = 'true'; delete el.dataset.heldRich; }
    if ('heldRo' in el.dataset) { el.readOnly = false; delete el.dataset.heldRo; }
    if (el.matches('button')) el.removeAttribute('aria-disabled');
  });
}
function drawLive(painted) {
  const all = others(), sig = JSON.stringify([live.down, all.map(u => [u.id, u.name, u.view, u.key, u.field, u.holding])]);
  if (painted || sig !== live.sig) {
    live.sig = sig; clearLive();
    for (const u of all) {
      const els = u.holding ? liveFields(u.holding) : []; if (!els.length) continue;
      els.forEach(el => lock(el, u));
      /* One badge a cell or a field, on its own box rather than on a button beside it. */
      const seen = new Set();
      els.sort((a, b) => b.matches('[data-sc]') - a.matches('[data-sc]')).forEach(el => { const n = liveName(el); if (seen.has(n)) return; seen.add(n); badge(el, n, u); });
    }
    drawStrip(all);
  }
  takeables();
}
/* Beside the field and out of the flow, so a column never moves when somebody arrives. */
function badge(el, name, u) {
  const p = document.createElement('span'); p.className = `lvp lvh${liveHue(u.name)}`; p.lvEl = el; p.dataset.u = u.id; p.dataset.tip = heldTip(u);
  p.innerHTML = `<i>${esc(initials(u.name))}</i><b>${esc(whoIs(u))}</b><button type="button" class="lvtake" aria-label="Take this field from ${esc(u.name)}" hidden>Take</button>`;
  p.onmousedown = e => e.preventDefault();
  p.querySelector('button').onclick = e => { e.preventDefault(); e.stopPropagation(); live.want = {hold: u.holding, name, k: el.dataset.k, until: Date.now() + 3000}; sendLive({type: 'take', field: u.holding}); };
  el.after(p);
}
/* Where the last line of a sprint cell's words ends, read off the copy behind the box. */
function wordsEnd(el) {
  const m = el.closest('.cw')?.querySelector('.nmirror'); if (!m) return -Infinity;
  const r = document.createRange(); r.selectNodeContents(m); const all = [...r.getClientRects()].filter(x => x.width), low = Math.max(...all.map(x => x.bottom));
  return Math.max(...all.filter(x => x.bottom > low - 4).map(x => x.right));
}
function placeBadges() {
  $$('.lvp').forEach(p => {
    const el = p.lvEl, r = el.getBoundingClientRect(), btn = el.matches('button'), room = (el.closest('td, dd') || el.parentElement).getBoundingClientRect().right;
    const end = wordsEnd(el), covers = () => r.right - p.getBoundingClientRect().width - 8 < end;
    p.style.left = p.style.top = '0px'; p.classList.toggle('tight', !btn && r.width < 240);
    if (covers()) p.classList.add('tight');
    /* Words that run to the very edge: on the corner, where only the edge is. */
    if (covers()) { const c = p.getBoundingClientRect(); p.style.left = r.right - c.width / 2 - c.left + 'px'; p.style.top = r.top - c.height / 2 - c.top + 'px'; return; }
    const q = p.getBoundingClientRect(), x = btn && r.right + 4 + q.width <= room ? r.right + 4 : r.right - q.width - 4, 
      /* In a line of a table, on that line, or under a long text's last words; anywhere else, on the top edge, clear of the text. */
      y = !el.closest('td, dd, .dlrow') ? r.top - q.height / 2 : r.height > 44 ? r.bottom - q.height - 4 : r.top + (r.height - q.height) / 2;
    p.style.left = x - q.left + 'px'; p.style.top = y - q.top + 'px';
  });
}
/* The only thing on screen that changes with no message arriving. */
function takeables() {
  let wait = false;
  $$('.lvp').forEach(p => { const u = live.users.find(x => x.id === +p.dataset.u); if (!u) return;
    const free = Date.now() >= freeAt(u); if (!free) wait = true; p.querySelector('.lvtake').hidden = !free; p.classList.toggle('free', free);
    p.dataset.tip = free ? `${u.name} has not typed here for a while. Take moves the field to you; nothing they typed is lost.` : heldTip(u); });
  placeBadges();
  if (!wait) { clearInterval(live.tick); live.tick = 0; } else if (!live.tick) live.tick = setInterval(takeables, 1000);
}
if (window.ResizeObserver) new ResizeObserver(placeBadges).observe($('#view'));   // the page grew under them, or the window changed

/* What a held field refuses, in one place: a guard on each gesture is a guard
   somebody adds a gesture next to. Reading, copying and moving on all still work. */
let saidHeld = 0;
function tellAt(el, tip, ms) {
  const r = el.getBoundingClientRect();
  showTip({dataset: {tip}, getAttribute: () => null, getBoundingClientRect: () => r});
  clearTimeout(saidHeld); saidHeld = setTimeout(() => { tipx.hidden = true; }, ms);
}
function refuse(e, el) {
  e.preventDefault(); e.stopImmediatePropagation();
  const u = live.users.find(x => x.id === +el.dataset.heldBy); if (u) tellAt(el, heldTip(u), 2500);
}
const heldAt = e => e.target.closest && e.target.closest('.held');
document.addEventListener('click', e => {
  const el = heldAt(e), b = e.target.closest && e.target.closest('#view button');
  if (el && el.matches('button')) refuse(e, el); else if (b) live.btn = liveName(liveEl(b));   // some browsers never focus a pressed button
}, true);
document.addEventListener('beforeinput', e => { const el = heldAt(e); if (el) refuse(e, el); }, true);
document.addEventListener('keydown', e => { const el = heldAt(e); if (el && !e.ctrlKey && !e.metaKey && (e.key.length === 1 || ['Enter', 'Backspace', 'Delete'].includes(e.key))) refuse(e, el); }, true);
/* Taking a row out moves what every cell under it is called, so it waits for whoever is in the table. */
function tableHeld(el) {
  const t = taskAt(el), u = t && S.spage && others().find(x => x.holding && x.holding.startsWith(`sprint:${S.spage.number}:${t[0]}:cell:`)); if (!u) return false;
  toast(`${whoIs(u)} is editing a cell of this table. Its rows stay put until they move on.`); return true;
}

/* ----- who is here, at the foot of the sidebar ----- */
function placeOf(u) {
  if (!u.view) return 'just arrived';
  if (u.view === 'project') return (projectById(u.key) || {}).name || 'a project';
  if (u.view === 'sprint') return u.key === 'template' ? 'the sprint template' : u.key == null ? 'Sprint' : `Sprint ${u.key}`;
  return {home: 'Home', plan: 'Plan', portfolio: 'Plan', map: 'Plan, map', issues: 'Issues', wins: 'Wins', review: 'Year review'}[u.view] || u.view;
}
function hrefOf(u) {
  if (u.view === 'project' && u.key) return `#/project/${u.key}`;
  if (u.view === 'sprint') return +u.key ? `#/sprint/${u.key}` : '#/sprint';
  if (u.view === 'map') return '#/plan?view=map';
  if (u.view === 'portfolio') return '#/plan';
  return VIEWS[u.view] ? `#/${u.view}` : u.view ? `/classic#/${u.view}` : '#/home';   // a page only classic has yet
}
function drawStrip(all) {
  const put = (el, html) => { if (!el) return; if (el.lvHtml !== html) { el.innerHTML = html; el.lvHtml = html; } el.hidden = !html; };
  put($('#lvstrip'), live.down ? '<p class="lvdown" role="status"><i></i><span><b>Reconnecting…</b> Other people’s changes are not showing.</span></p>' : '');
  /* At the top right of every page, where the classic page has them: whoever is on
     this page first and in full colour, anybody elsewhere after them and pale. */
  const at = JSON.parse(live.said || '{}'), here = u => u.view === at.view && String(u.key) === String(at.key);
  put($('#online'), [...all.filter(here), ...all.filter(u => !here(u))].map(u => { const row = `${whoIs(u)}, ${here(u) ? 'on this page' : u.view ? `on ${placeOf(u)}` : placeOf(u)}`;
    return `<a class="lvu lvh${liveHue(u.name)} ${here(u) ? '' : 'away'}" href="${esc(hrefOf(u))}" data-lvgo="${u.id}" data-k="lv-${u.id}" aria-label="${esc(row)}" data-tip="${esc(row)}. Press to go there">${esc(initials(u.name))}</a>`; }).join(''));
}
document.addEventListener('click', e => { const a = e.target.closest && e.target.closest('[data-lvgo]'), u = a && live.users.find(x => x.id === +a.dataset.lvgo); if (u && u.field) goTo(u, Date.now() + 4000); });
/* The field itself, once its page has loaded and what folds round it is open. A miss just stops at the page. */
function goTo(u, until) {
  const ready = u.view === 'project' ? st.view === 'project' && S.plan && S.plan.project.id === u.key : u.view === 'sprint' ? st.view === 'sprint' && S.spage && S.spage.number === u.key : true;
  const [, kind, id] = /^(phase|deliverable|milestone):(\d+):/.exec(u.field) || [];
  if (ready && kind && u.view === 'project') {
    const q = kind === 'deliverable' ? S.plan.phases.find(x => x.deliverables.some(z => z.id === +id)) : null, set = kind === 'milestone' ? st.msOpen : st.open, n = q ? q.id : +id;
    if (!set.has(n)) { set.add(n); render(); }
  }
  const el = ready && liveFields(u.field)[0];
  if (el) { el.scrollIntoView({block: 'center', behavior: 'smooth'}); flash([el]); } else if (Date.now() < until) setTimeout(() => goTo(u, until), 200);
}
/* A value that changes with nobody touching it reads as a bug, so it washes once. */
function flash(els) {
  const at = new Set(els.map(x => x.closest('tr[data-srow], [data-row], .prop, .pedit label, .card, .r1, .rm-lane, .gb, .wn, h1, .nwrap')).filter(Boolean)); if (at.size > 12) return;
  const wash = getComputedStyle(document.documentElement).getPropertyValue('--accent-soft');
  at.forEach(x => x.animate && x.animate([{backgroundColor: wash}, {backgroundColor: wash, offset: .4}, {}], 1600));
}

/* ----- a redraw that leaves the caret alone -----
 * `render` still builds the whole page as text. On a page already on screen it
 * is not put in place of the old one: the two trees are walked together and only
 * what differs is written, so every element that stays is the same element.
 *
 * The box with the caret is never written, moved or removed, whatever arrives:
 * its text, `data-was` (what the 409 is judged by), undo and IME stay as they
 * were. Its attributes do follow, so a row that moved is known by its new place.
 * If the new page has no such box, because its row went away, the part that held
 * it is left exactly as it is and drawn when the caret leaves; `rowOf` then
 * finds no row by that name and nothing is written. */
let soft = false, caret = null, changed = [];
const inflight = new WeakSet();   // boxes whose save has not been answered: a read may still have the old text
const liveBusy = () => live.drag || $('#view').inert;
const holdsCaret = x => !!caret && x.nodeType === 1 && x.contains(caret);
const wasOf = el => el.dataset.was ?? (el.isContentEditable || el.hasAttribute('contenteditable') ? el.textContent : el.defaultValue ?? '');
const textIn = el => el.isContentEditable ? el.innerText : el.value ?? '';
const typedIn = el => textIn(el).replace(/\s+$/, '') !== wasOf(el).replace(/\s+$/, '');
function paint(el, html) {
  if (!soft) { el.innerHTML = html; return true; }
  const to = el.cloneNode(false); to.innerHTML = html; return patchKids(el, to);
}
/* What an element is, so that it is matched with itself after rows move. Sprint
   rows are addressed by position, so there the name of the task is the row. */
function keyOf(x) {
  if (x.nodeType !== 1) return x.nodeName;
  const D = x.dataset, row = x.matches('tr[data-srow]') && x.querySelector('[data-sc$=":task"]'), sub = x.matches('.sub') && x.querySelector('[data-sub]');
  const k = row ? `${row.dataset.sc.split(':')[0]}|${row.dataset.was}` : sub ? sub.dataset.was : x.matches('.dls') ? 'under ' + (x.previousElementSibling || x).dataset.row
    : D.row || D.sec || D.col || x.id || (D.k || '').replace(/^(\w+)-\d+:\d+(:\d+)?/, '$1') || x.getAttribute('href') || '.' + (x.getAttribute('class') || '').split(' ')[0];
  return x.nodeName + ' ' + k;
}
/* The row's other cells: a new name at the same place, with these the same, is a rename. */
const restOfRow = tr => { const v = $$('[data-sc]:not([data-sc$=":task"])', tr).map(x => x.dataset.was || ''); return v.some(Boolean) ? [taskAt(tr).slice(0, 2), v, $('[data-act="srstatus"]', tr)?.textContent].join('|') : ''; };
function pair(a, b, hold) {
  const pool = new Map(), out = [];
  for (const x of a.childNodes) { const k = keyOf(x); pool.has(k) ? pool.get(k).push(x) : pool.set(k, [x]); }
  if (hold && hold.matches('tr[data-srow], .sub')) {   // two of one name, and one gone: no telling which
    const k = keyOf(hold), n = [...b.childNodes].filter(y => keyOf(y) === k).length; if (pool.get(k).length > 1 && pool.get(k).length !== n) pool.delete(k);
  }
  for (const y of b.childNodes) { const l = pool.get(keyOf(y)); out.push([y, l && l.length ? l.shift() : null]); }
  const spare = [...pool.values()].flat().filter(x => x.nodeType === 1 && x.matches('tr[data-srow]'));
  if (spare.length) out.forEach(p => { if (p[1] || !p[0].matches || !p[0].matches('tr[data-srow]')) return; const sig = restOfRow(p[0]), i = sig ? spare.findIndex(x => restOfRow(x) === sig) : -1; if (i >= 0) p[1] = spare.splice(i, 1)[0]; });
  return out;
}
function patchKids(a, b) {
  const hold = holdsCaret(a) ? [...a.childNodes].find(holdsCaret) : null, plan = pair(a, b, hold);
  if (hold && caret.matches(EDITABLE) && !plan.some(p => p[1] === hold)) return false;
  const keep = new Set(plan.map(p => p[1])); let whole = true;
  [...a.childNodes].forEach(x => { if (!keep.has(x)) { x.remove(); changed.push(a); } });
  let at = a.firstChild;
  for (const [y, x] of plan) {
    if (x) whole = patch(x, y) && whole; else if (y.nodeType === 1) changed.push(y);
    const node = x || y;
    if (node === at) { at = at.nextSibling; continue; }
    /* Moving the box would take the caret out of it, so what stands before it moves instead. */
    if (node === hold) { while (at !== hold) { const next = at.nextSibling; at.remove(); at = next; } at = hold.nextSibling; continue; }
    a.insertBefore(node, at);
  }
  return whole;
}
function patchAttrs(a, b, skip = []) {
  for (const n of a.getAttributeNames()) if (!b.hasAttribute(n) && !skip.includes(n) && !(n === 'open' && a.nodeName === 'DETAILS')) a.removeAttribute(n);
  for (const n of b.getAttributeNames()) if (!skip.includes(n) && a.getAttribute(n) !== b.getAttribute(n)) a.setAttribute(n, b.getAttribute(n));
}
function patch(a, b) {
  if (a.nodeType !== 1) { if (a.data !== b.data) { a.data = b.data; changed.push(a.parentElement); } return true; }
  if (a.id === 'lvstrip') return true;   // drawn by `drawStrip`
  if (a.matches('.nmirror')) return true;   // the copy behind a box: `drawMentions` redraws it from the box
  if (a === caret && a.matches(EDITABLE)) return patchCaret(a, b);
  const box = a.matches('input, textarea'), mine = box ? inflight.has(a) : a.hasAttribute('contenteditable') && inflight.has(a);
  patchAttrs(a, b, mine ? ['value', 'data-was'] : []);
  if (mine) return true;
  if (!box) return patchKids(a, b);
  if (a.matches('[type=checkbox], [type=radio]')) { if (a.checked !== b.checked) { a.checked = b.checked; changed.push(a); } return true; }
  if (a.nodeName === 'TEXTAREA' && a.defaultValue !== b.defaultValue) a.defaultValue = b.defaultValue;
  /* A box that keeps nothing by itself (a new deliverable's, say): what is in it is still being typed. */
  if (b.dataset.was === undefined && !b.defaultValue) return true;
  if (a.value !== b.value) { a.value = b.value; changed.push(a); }
  return true;
}
/* Only a box this page had to wait for, and has not typed in since, takes the text that was being waited for. */
function patchCaret(a, b) {
  patchAttrs(a, b, ['value', 'data-was', 'style']);
  if (wasOf(a) === wasOf(b)) return true;
  /* Left as it is under the caret, and still owed: false draws it once the caret has gone. */
  if (!live.fresh || live.fresh !== liveField() || typedIn(a)) return false;
  const at = a.selectionStart, end = at === a.value?.length;
  if (b.dataset.was !== undefined) a.dataset.was = b.dataset.was;
  if (a.isContentEditable) a.textContent = b.textContent;
  else { a.defaultValue = b.defaultValue; a.value = b.value; try { const to = end ? a.value.length : Math.min(at, a.value.length); a.setSelectionRange(to, to); } catch (e) {} }   // a number box has no caret to put back
  return true;
}
/* A drag has hold of the elements themselves, so nothing is drawn until it lets go. */
const dragStarts = e => { live.drag = !e.button && !!(e.target.closest && e.target.closest('[data-drag], [data-bar], [data-card]')); };
const dragEnds = () => { if (!live.drag) return; live.drag = false; setTimeout(() => { if (renderWanted) render(); }, 0); };
document.addEventListener('pointerdown', dragStarts, true); document.addEventListener('dragstart', dragStarts, true);
['pointerup', 'dragend', 'drop'].forEach(k => document.addEventListener(k, dragEnds, true));
document.addEventListener('pointercancel', e => { if (!e.target.closest || !e.target.closest('[data-card]')) dragEnds(); }, true);   // a card's own drag starts by cancelling the pointer

/* ---------- toast, tip, dialogs ---------- */
/* `offer`, [label, what it does], is for the one thing worth doing next. It goes with the message: nothing is asked twice. */
function toast(msg, undo, kind = '', offer = null) {
  $$('.toast').forEach(t => t.remove());
  const el = document.createElement('div'); el.className = 'toast ' + kind; el.setAttribute('role', 'status');
  el.innerHTML = `<span>${esc(msg)}</span>${undo ? '<button type="button">Undo</button>' : ''}${offer ? `<button type="button" class="offer">${esc(offer[0])}</button>` : ''}`;
  document.body.appendChild(el);
  if (offer) el.querySelector('.offer').onclick = () => { el.remove(); offer[1](); };
  if (undo) el.querySelector('button').onclick = async () => { el.remove(); try { await undo(); } catch (e) { fail(e); } refresh(); };
  setTimeout(() => el.remove(), offer ? 12000 : undo ? UNDO_MS : 4500);
}
function fail(e) {
  if (!e) return;
  if (e.status === 499) { toast(e.message); refresh(); return; }
  if (e.status === 409 && e.detail && e.detail.fields) { conflict(e.detail); return; }
  toast(e.message || 'Something went wrong.', null, 'bad'); refresh();
}
/* Somebody else changed this field: name what and, from the blame, who. Never overwrite. */
async function conflict(detail) {
  const cur = detail.current || {}, fields = detail.fields || [];
  const ent = 'stage' in cur || 'owner' in cur ? 'project' : 'effort_points' in cur ? 'phase' : 'target_date' in cur ? 'milestone' : 'phase_id' in cur ? 'deliverable' : '';
  let who = {};
  if (ent && cur.id) { try { who = ((await api(`/api/blame/${ent}?ids=${cur.id}`)).blame || {})[cur.id] || {}; } catch (e) {} }
  $('#layer').innerHTML = `<div class="veil" data-close></div><div class="rdlg" role="dialog" aria-modal="true" aria-label="Changed by someone else"><button class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>Somebody else changed this first</h2><p class="sub">Nothing was saved, so nothing of theirs was overwritten.</p>
    <div class="knock" style="margin-top:16px">${fields.map(f => `<div class="kr" style="background:var(--warn-soft)"><span style="color:var(--warn)">${ic('warn', 16)}</span><span><b>${esc(FIELD_NAME[f] || f)}</b> is now “${esc(histVal(f, cur[f]))}”<small>${who[f] ? `${esc(who[f].author || 'Somebody')} changed it ${esc(when(who[f].at))}` : 'Changed since you loaded the page'}</small></span></div>`).join('')}</div>
    <p class="fine">The page now shows their value. Type yours again if it should still change.</p>
    <div class="foot"><button class="btn" data-close>OK</button></div></div>`;
  focusFirst();
  refresh();
}
const FIELD_NAME = {name: 'Name', owner: 'Owner', goal: 'Goal', notes: 'Notes', track: 'Track', kind: 'Kind', tier: 'Tier', challenge: 'Challenge', goal_text: 'Goal', effort_points: 'Points', duration_weeks: 'Weeks', start_date: 'Start', target_date: 'Target', velocity_override: 'Velocity', status: 'Status', stage: 'Stage', project_template: 'Goal template', live_on: 'Live since', retired_on: 'No longer in use', enhances: 'Enhances', text: 'The line', noted_on: 'The day'};
function close() { $('#layer').innerHTML = ''; if (renderWanted) setTimeout(() => render(), 0); }
function focusFirst() { const l = $('#layer'); (l.querySelector('[autofocus]') || l.querySelector('textarea, input:not([type=hidden]), .btn, button:not(.x)'))?.focus(); }
function trapTab(e) {
  const box = $('#layer [role=dialog]'); if (!box || e.key !== 'Tab') return;
  const f = $$('button:not([disabled]), input:not([type=hidden]), textarea, select, [tabindex="0"]', box).filter(x => x.offsetParent);
  if (!f.length) return; const i = f.indexOf(document.activeElement);
  if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); } else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
}

const tipx = document.createElement('div'); tipx.id = 'tipx'; tipx.setAttribute('role', 'tooltip'); tipx.hidden = true; document.body.appendChild(tipx);
let tipT = 0;
function showTip(t) {
  const body = t.getAttribute('data-tip-body'), meta = t.getAttribute('data-tip-meta');
  tipx.innerHTML = `<b>${esc(t.dataset.tip)}</b>${body ? `<span>${esc(body)}</span>` : ''}${meta ? `<small>${esc(meta)}</small>` : ''}`;
  tipx.className = body ? 'rich' : '';
  tipx.hidden = false;
  const r = t.getBoundingClientRect(), w = tipx.offsetWidth, h = tipx.offsetHeight; let top = r.top - h - 8; if (top < 8) top = r.bottom + 8;
  tipx.style.top = top + 'px'; tipx.style.left = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 8)) + 'px';
}
document.addEventListener('mouseover', e => { const t = e.target.closest && e.target.closest('[data-tip]'); clearTimeout(tipT); if (!t) { tipx.hidden = true; return; } tipT = setTimeout(() => showTip(t), 280); });
document.addEventListener('focusin', e => { const t = e.target.closest && e.target.closest('[data-tip]'); clearTimeout(tipT); if (t && e.target.matches(':focus-visible')) tipT = setTimeout(() => showTip(t), 400); else tipx.hidden = true; });
document.addEventListener('scroll', () => { tipx.hidden = true; }, true);

function menu(btn, items) {
  const r = btn.getBoundingClientRect();
  $('#layer').innerHTML = `<div class="veil" data-close style="background:transparent"></div><div class="menu" role="menu" style="top:${r.bottom + 6}px;left:${Math.min(r.left, innerWidth - 240)}px">${items.map(i => i === '-' ? '<hr>' : `<button type="button" role="menuitem" data-close ${i[1] ? `data-act="${i[1]}"` : ''} ${i[2] || ''}>${esc(i[0])}</button>`).join('')}</div>`;
  const mm = $('#layer .menu'), h = mm.offsetHeight; if (r.bottom + 6 + h > innerHeight - 8) mm.style.top = Math.max(8, r.top - 6 - h) + 'px';
  mm.querySelector('button')?.focus();
  mm.addEventListener('keydown', e => { const b = $$('button', mm), i = b.indexOf(document.activeElement); if (e.key === 'ArrowDown') { e.preventDefault(); b[(i + 1) % b.length].focus(); } if (e.key === 'ArrowUp') { e.preventDefault(); b[(i - 1 + b.length) % b.length].focus(); } });
}
function pop(btn, html, w = 600) {
  const r = btn.getBoundingClientRect(), left = Math.max(12, Math.min(r.left, innerWidth - w - 12));
  $('#layer').innerHTML = `<div class="veil" data-close style="background:transparent"></div><div class="popc" role="dialog" aria-label="Details" style="top:${Math.min(r.bottom + 8, innerHeight - 360)}px;left:${left}px;width:min(${w}px,calc(100vw - 24px))">${html}</div>`;
}

/* A form dialog. `onOk(values)` returns an error string to stay open, or a promise. */
function form({title, sub = '', fields, ok = 'Save', onOk, danger = false, wide = false}) {
  $('#layer').innerHTML = `<div class="veil" data-close></div><form class="rdlg ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}" id="fm" novalidate><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>${esc(title)}</h2>${sub ? `<p class="sub">${sub}</p>` : ''}
    <div class="fgrid">${fields.map(f => `<label class="${f.full ? 'full' : ''}"><div class="lbl">${esc(f.label)}</div>${f.type === 'select'
      ? `<button type="button" class="ffb" data-ff="${f.k}"><span class="v">${esc(f.show ? f.show(f.value) : (f.value ?? ''))}</span>${ic('chev', 14, 2)}</button><input type="hidden" name="${f.k}" value="${esc(f.value ?? '')}">`
      : f.type === 'date' ? `<button type="button" class="ffb" data-fd="${f.k}"><span class="v">${f.value ? fmtY(d(f.value)) : 'No date'}</span>${ic('sprint', 15)}</button><input type="hidden" name="${f.k}" value="${esc(f.value || '')}">`
      : f.type === 'textarea' ? `<textarea name="${f.k}" ${f.max ? `maxlength="${f.max}"` : ''} placeholder="${esc(f.ph || '')}">${esc(f.value ?? '')}</textarea>`
      : `<input name="${f.k}" type="${f.type || 'text'}" value="${esc(f.value ?? '')}" placeholder="${esc(f.ph || '')}" ${f.max ? `maxlength="${f.max}"` : ''} ${f.min != null ? `min="${f.min}"` : ''} ${f.step ? `step="${f.step}"` : ''}>`}</label>`).join('')}</div>
    <p class="err" id="ferr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" data-close>Cancel</button><button class="btn" type="submit" ${danger ? 'style="background:var(--late)"' : ''}>${esc(ok)}</button></div></form>`;
  const fm = $('#fm'); (fm.querySelector('input:not([type=hidden]),textarea,.ffb') || fm.querySelector('.btn'))?.focus();
  fm.querySelectorAll('[data-ff]').forEach(b => b.onclick = () => { const f = fields.find(x => x.k === b.dataset.ff), h = fm.querySelector(`input[name="${f.k}"]`);
    pick(b, {opts: f.opts, cur: h.value, free: !!f.free, ph: f.free ? 'Pick, or type a new one' : 'Type to filter', onPick: v => { h.value = v; b.querySelector('.v').textContent = f.show ? f.show(v) : v; }}); });
  fm.querySelectorAll('[data-fd]').forEach(b => b.onclick = () => { const f = fields.find(x => x.k === b.dataset.fd), h = fm.querySelector(`input[name="${f.k}"]`);
    pickDate(b, {cur: h.value, clear: !f.req, onPick: v => { h.value = v; b.querySelector('.v').textContent = v ? fmtY(d(v)) : 'No date'; }}); });
  fm.onsubmit = async ev => { ev.preventDefault(); const v = Object.fromEntries(new FormData(fm).entries());
    const miss = fields.find(f => f.req && !String(v[f.k] || '').trim()); if (miss) { $('#ferr').textContent = `${miss.label} is needed.`; return; }
    const sb = fm.querySelector('[type=submit]'); sb.disabled = true;
    try { const msg = await onOk(v); if (msg) { $('#ferr').textContent = msg; sb.disabled = false; return; } close(); }
    catch (e) { if (e.status === 409 && e.detail && e.detail.fields) { close(); conflict(e.detail); return; } $('#ferr').textContent = e.message; sb.disabled = false; } };
}

/* A short sentence with a live counter: "84 / 200", red near the limit. */
const counterHTML = (id, max = NOTE_MAX, ph = '') => `<textarea id="${id}" maxlength="${max}" placeholder="${esc(ph)}" aria-describedby="${id}-n"></textarea><div class="counter" id="${id}-n" aria-live="polite">0 / ${max}</div>`;
function wireCounter(id, max, onInput) {
  const ta = $('#' + id), n = $('#' + id + '-n');
  const upd = () => { const L = ta.value.length; n.textContent = `${L} / ${max}`; n.classList.toggle('near', L >= max * 0.9); onInput && onInput(ta.value); };
  ta.addEventListener('input', upd); upd(); return ta;
}
const causeButtons = cur => `<div class="causes" role="radiogroup" aria-label="Cause">${causes().map(c => `<button type="button" role="radio" data-cause="${esc(c)}" aria-checked="${c === cur}" aria-pressed="${c === cur}">${esc(c)}</button>`).join('')}</div>`;
function wireCauses(onPick) {
  $$('#layer [data-cause]').forEach(b => b.onclick = () => { $$('#layer [data-cause]').forEach(x => { x.setAttribute('aria-pressed', x === b); x.setAttribute('aria-checked', x === b); }); onPick(b.dataset.cause); });
}

/* The generic "why" for any 422 needs_reason the page did not foresee. */
const REASON_WHAT = {start_date: 'the start date', duration_weeks: 'the weeks (and so the end date)', target_date: 'the target date', stage: 'taking a committed project back to an idea', shift: 'moving the later dates', baseline: 'resetting the first promise', delivered_on: 'the day it was delivered', achieved_on: 'the day it was reached'};
let whyPending = null;
function askWhy({fields = [], title = 'Why is this changing?', sub = ''} = {}) {
  if (whyPending) return whyPending;
  whyPending = new Promise(resolve => {
    let cause = '';
    const named = fields.map(f => REASON_WHAT[f] || f);
    $('#layer').innerHTML = `<div class="veil" data-cancel></div><div class="rdlg" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h2>${esc(title)}</h2>
      <p class="sub">${esc(sub || (named.length ? `This project is committed. You are changing ${named.join(' and ')}.` : 'This project is committed.'))}</p>
      <div class="lbl">Cause</div>${causeButtons('')}
      <div class="lbl">In one sentence</div><textarea id="why" maxlength="500" placeholder="What happened, so the team can learn from it"></textarea>
      <div class="foot"><button type="button" class="ghost" data-cancel>Cancel</button><button type="button" class="btn" id="whyok" disabled>Save with reason</button></div></div>`;
    const ok = $('#whyok'), ta = $('#why'), upd = () => { ok.disabled = !(cause && ta.value.trim()); };
    ta.oninput = upd; wireCauses(c => { cause = c; upd(); });
    const done = v => { whyPending = null; close(); resolve(v); };
    $$('#layer [data-cancel]').forEach(b => b.onclick = () => done(null));
    $('#layer [role=dialog]').dataset.escape = 'cancel';
    ok.onclick = () => done({why: ta.value.trim(), cause});
    ta.focus();
  });
  return whyPending;
}

/* ---------- themed pickers: one dropdown, one calendar (from the mockup) ---------- */
function pk() { let el = $('#pk'); if (!el) { el = document.createElement('div'); el.id = 'pk'; document.body.appendChild(el); } return el; }
function pkClose() { const el = $('#pk'); if (el && el.innerHTML) { el.innerHTML = ''; if (renderWanted) setTimeout(() => { if (!editingNow()) render(); }, 0); } }
function place(btn, el) { const r = btn.getBoundingClientRect(), w = el.offsetWidth, h = el.offsetHeight; let top = r.bottom + 6; if (top + h > innerHeight - 8) top = Math.max(8, r.top - 6 - h); el.style.top = top + 'px'; el.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px'; }
/* `all` is what typing searches when it is more than what is listed; `at` is the
   choice marked first. A choice with `go` answers with another list, drawn in
   place, and `back` is the way out of that one. `group` heads the first of a run. */
function pick(btn, {opts, cur, onPick, free = false, ph = 'Type to filter', all = null, at = 0, back = null}) {
  const box = pk(); let q = '', sel = at, hits = [];
  box.innerHTML = `<div class="pkveil"></div><div class="dd" role="listbox" aria-label="${esc(ph)}"><input class="ddq" placeholder="${esc(ph)}" aria-label="${esc(ph)}"><div class="ddl"></div></div>`;
  const dd = box.querySelector('.dd'), inp = box.querySelector('.ddq'), list = box.querySelector('.ddl'), typed = free || all || opts.length > 6;
  if (!typed) inp.remove();
  const show = level => { ({opts, at = 0, back = null} = level); q = ''; sel = at; if (typed) { inp.value = ''; inp.focus(); } draw(); place(btn, dd); };
  const choose = o => { if (o.go) return show(o.go()); box.innerHTML = ''; btn.focus && btn.focus(); onPick(o.v, o); if (renderWanted) setTimeout(() => { if (!editingNow()) render(); }, 0); };
  const draw = () => { const ql = q.trim().replace(/^@/, '').toLowerCase();
    hits = (ql && all || opts).filter(o => !ql || (o.label + ' ' + (o.sub || '')).toLowerCase().includes(ql));
    if (free && ql && !opts.some(o => String(o.label).toLowerCase() === ql)) hits.push({v: q.trim().replace(/^@/, ''), label: q.trim().replace(/^@/, ''), isNew: 1});
    sel = Math.min(sel, Math.max(0, hits.length - 1));
    list.innerHTML = hits.map((o, i) => `${o.group && o.group !== (hits[i - 1] || {}).group ? `<p class="ddg">${o.group}</p>` : ''}<button type="button" role="option" data-i="${i}" aria-selected="${i === sel}" class="${String(o.v) === String(cur) ? 'cur' : ''}">${o.isNew ? `${ic('plus', 14, 2)}Use “${esc(o.label)}”` : (o.html || esc(o.label))}${String(o.v) === String(cur) && !o.isNew ? `<span class="tick">${ic('check', 15, 2.2)}</span>` : ''}${o.sub ? `<small>${esc(o.sub)}</small>` : ''}</button>`).join('') || '<p class="none">Nothing matches</p>';
    list.querySelectorAll('[data-i]').forEach(b => b.onclick = () => choose(hits[+b.dataset.i]));
    const on = list.querySelector('[aria-selected=true]'); if (on) { const a = on.getBoundingClientRect(), z = list.getBoundingClientRect(); list.scrollTop += Math.min(0, a.top - z.top) + Math.max(0, a.bottom - z.bottom); } };
  dd.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); sel = Math.max(0, Math.min(hits.length - 1, sel + (e.key === 'ArrowDown' ? 1 : -1))); draw(); if (!typed) list.querySelectorAll('button')[sel]?.focus(); }
    else if (e.key === 'Enter' && typed) { e.preventDefault(); if (hits[sel]) choose(hits[sel]); }
    else if (e.key === 'ArrowRight' && typed && !q && hits[sel] && hits[sel].go) { e.preventDefault(); choose(hits[sel]); }
    else if ((e.key === 'ArrowLeft' || e.key === 'Backspace') && typed && !q && back) { e.preventDefault(); show(back()); }
    else if (e.key === 'Escape') { e.stopPropagation(); pkClose(); btn.focus && btn.focus(); }
  });
  box.querySelector('.pkveil').onclick = pkClose;
  if (typed) inp.oninput = () => { q = inp.value; sel = 0; draw(); };
  draw(); place(btn, dd); typed ? inp.focus() : (list.querySelector('.cur') || list.querySelector('button'))?.focus();
}
function pickDate(btn, {cur, onPick, clear}) {
  const box = pk(); let view = cur ? d(cur) : TODAY; view = new Date(view.getFullYear(), view.getMonth(), 1);
  const draw = () => {
    const y = view.getFullYear(), m = view.getMonth(), first = (new Date(y, m, 1).getDay() + 6) % 7, n = new Date(y, m + 1, 0).getDate(), cells = [];
    for (let i = 0; i < first; i++) cells.push('<span></span>');
    for (let i = 1; i <= n; i++) { const t = new Date(y, m, i), k = iso(t); cells.push(`<button type="button" data-day="${k}" class="${k === cur ? 'cur' : ''} ${k === iso(TODAY) ? 'today' : ''}" aria-label="${fmtY(t)}">${i}</button>`); }
    box.innerHTML = `<div class="pkveil"></div><div class="cal" role="dialog" aria-label="Pick a date"><div class="calh"><button type="button" data-cm="-1" aria-label="Previous month">‹</button><b>${MONTHS_LONG[m]} ${y}</b><button type="button" data-cm="1" aria-label="Next month">›</button></div>
      <div class="calg">${['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].map(x => `<i>${x}</i>`).join('')}${cells.join('')}</div>
      <div class="calf"><button type="button" data-cq="today">Today</button>${clear ? '<button type="button" data-cq="clear">No date</button>' : ''}</div></div>`;
    const cal = box.querySelector('.cal'); place(btn, cal);
    box.querySelector('.pkveil').onclick = pkClose;
    cal.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.stopPropagation(); pkClose(); btn.focus && btn.focus(); return; }
      const a = document.activeElement; if (!a || !a.dataset.day) return;
      const step = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[e.key]; if (!step) return;
      e.preventDefault(); const t = add(d(a.dataset.day), step); view = new Date(t.getFullYear(), t.getMonth(), 1); draw(); box.querySelector(`[data-day="${iso(t)}"]`)?.focus();
    });
    cal.querySelectorAll('[data-cm]').forEach(b => b.onclick = () => { view = new Date(y, m + +b.dataset.cm, 1); draw(); box.querySelector(`[data-cm="${b.dataset.cm}"]`)?.focus(); });
    const pickIt = v => { box.innerHTML = ''; btn.focus && btn.focus(); onPick(v); if (renderWanted) setTimeout(() => { if (!editingNow()) render(); }, 0); };
    cal.querySelectorAll('[data-day]').forEach(b => b.onclick = () => pickIt(b.dataset.day));
    cal.querySelector('[data-cq=today]').onclick = () => pickIt(iso(TODAY));
    cal.querySelector('[data-cq=clear]')?.addEventListener('click', () => pickIt(''));
    (cal.querySelector('.cur') || cal.querySelector('.today') || cal.querySelector('[data-day]'))?.focus();
  };
  draw();
}

/* ---------- who changed this (mirrors app.js drawBlame) ----------
 * A hint on the field, and nothing drawn. Changes only: a field nobody has
 * changed since its row was made has no tip. Never written over a hint the
 * field already carries; a late read's answer is dropped. */
const BLAME_ENTITIES = ['project', 'phase', 'deliverable', 'milestone'];
let blameSeq = 0;
async function loadBlame(plan) {
  const seq = ++blameSeq, want = {project: [plan.project.id], phase: plan.phases.map(q => q.id), deliverable: plan.phases.flatMap(q => q.deliverables.map(x => x.id)), milestone: plan.milestones.map(m => m.id), live_note: ((plan.live || {}).log || []).map(z => z.id)};
  const found = {};
  await Promise.all(Object.entries(want).filter(([, ids]) => ids.length).map(async ([ent, ids]) => {
    try { const r = await api(`/api/blame/${ent}?ids=${ids.join(',')}`); for (const [id, fields] of Object.entries(r.blame || {})) found[`${ent}:${id}`] = fields; }
    catch (e) { ids.forEach(id => { const k = `${ent}:${id}`; if (S.blame[k]) found[k] = S.blame[k]; }); }
  }));
  if (seq !== blameSeq) return;
  S.blame = found; drawBlame();
}
function drawBlame() {
  for (const node of $$('[data-blame-at]')) {
    const [ent, id, field] = node.dataset.blameAt.split(':');
    if (!BLAME_ENTITIES.includes(ent)) continue;
    const row = (S.blame[`${ent}:${id}`] || {})[field];
    if (!row || !row.field) { if (node.dataset.blame === '1') { delete node.dataset.blame; node.removeAttribute('data-tip'); node.removeAttribute('data-tip-body'); node.removeAttribute('data-tip-meta'); } continue; }
    if (node.dataset.blame !== '1' && node.getAttribute('data-tip')) continue;
    node.dataset.blame = '1';
    node.setAttribute('data-tip', `${row.author || 'Somebody'} changed this`);
    const change = `${histVal(row.field, row.old_value)} → ${histVal(row.field, row.new_value)}`;
    node.setAttribute('data-tip-body', row.reason ? `${change} — why: ${row.reason}${row.cause ? ` (${row.cause})` : ''}` : change);
    const earlier = Math.max(0, (row.changes || 1) - 1);
    node.setAttribute('data-tip-meta', `${when(row.at)} · ${earlier ? plural(earlier, 'earlier change') : 'no earlier change'}`);
  }
}
const STATUS_LABEL = {planned: 'Planned', in_progress: 'In progress', done: 'Done'};
function histVal(field, v) {
  if (v === undefined || v === null || v === '') return '(empty)';
  const t = String(v);
  if (/(^|_)date$|_on$|^target_date$/.test(field) && /^\d{4}-\d{2}-\d{2}$/.test(t)) return fmtY(d(t));
  if (field === 'tier') return t === '0' ? 'unranked' : `tier ${t}`;
  if (field === 'status' && STATUS_LABEL[t]) return STATUS_LABEL[t];
  if (field === 'done') return t === '1' || t === 'true' ? 'done' : 'not done';
  if (field === 'achieved') return t === '1' || t === 'true' ? 'reached' : 'not reached';
  if (['duration_weeks', 'effort_points', 'velocity_override'].includes(field) && Number.isFinite(+t)) return String(+t);
  return t.length > 80 ? t.slice(0, 79) + '…' : t;
}
function when(at) {
  const w = new Date(at); if (isNaN(w)) return 'at some point';
  const n = days(new Date(w.getFullYear(), w.getMonth(), w.getDate()), TODAY);
  return n <= 0 ? 'today' : n === 1 ? 'yesterday' : n < 60 ? `${n} days ago` : `on ${fmtY(w)}`;
}
const blameAt = (ent, id, field) => `data-blame-at="${ent}:${id}:${field}"`;

/* ---------- reading the payloads ---------- */
const people = () => new Set(S.people.map(p => p.handle.toLowerCase()));
const isHandle = h => !!h && people().has(String(h).toLowerCase());
const HUES = 4;
const trackPath = raw => String(raw || '').split('/').map(x => x.trim()).filter(Boolean);
const rootTrack = p => trackPath(p.track)[0] || '';
const allTracks = () => [...new Set(S.projects.map(rootTrack).filter(Boolean))].sort((a, b) => a.localeCompare(b));
const tcol = name => { const i = allTracks().indexOf(name); return i < 0 ? 0 : (i % HUES) + 1; };
const tk = p => tcol(rootTrack(p)) || 1;
const avatar = h => { const n = (([...String(h)].reduce((a, c) => a + c.charCodeAt(0), 0)) % 4) + 1; return `<i style="background:var(--b${n});color:var(--i${n})">${esc(String(h)[0] || '?').toUpperCase()}</i>`; };
const who = h => !h ? '<span class="muted">—</span>' : `<span class="who">${avatar(h)}${isHandle(h) ? '@' : ''}${esc(h)}</span>`;
const ownerChip = p => !p.owner ? '<span class="noown" data-tip="Nobody answers for this project yet">no owner</span>' : `<span class="oc">${avatar(p.owner)}${isHandle(p.owner) || /^[a-z0-9._-]+$/i.test(p.owner) ? '@' : ''}${esc(p.owner)}</span>`;
const ownerTxt = p => p.owner ? (/^[\w.-]+$/.test(p.owner) ? '@' + p.owner : p.owner) : 'no owner';
/* The status a project reads as. `ready` and the end_* fields are amendment 18's;
   without them in the payload the page reads as before. */
const stageOf = p => p.derived_stage || p.stage || 'planning';
const LABEL = {idea: 'Idea', planning: 'Planning', planned: 'Planned', dated: 'Dated', active: 'Active', overdue: 'Overdue', ready: 'Ready to finish', done: 'Done'};
const TAG = {idea: 'plain', planning: 'plain', planned: 'plain', dated: 'date', active: 'ok', overdue: 'late', ready: 'ok', done: 'plain'};
function doneLabel(p) {
  if (stageOf(p) !== 'done') return LABEL[stageOf(p)] || stageOf(p);
  return p.end_kind === 'finished' ? 'Done · Finished' : p.end_kind === 'closed' ? 'Done · Closed, not finished' : 'Done';
}
const committed = p => (p.stage || '') !== 'idea';
/* Live is a switch beside where the plan stands, never part of it (amendment 24).
   One that was never planned here has no plan to show, so it stays out of the Plan. */
const isLive = p => !!p.live_on && !p.retired_on;
const planless = p => !!p.live_on && p.has_plan === false;
const inPlan = p => !planless(p) && !(isLive(p) && stageOf(p) === 'done');
const liveDot = '<i class="livedot"></i>';
const hoursText = h => { const m = Math.round(h * 60), a = Math.floor(m / 60), b = m % 60; return [a && a + 'h', (b || !a) && b + 'm'].filter(Boolean).join(' '); };
const projectById = id => S.projects.find(p => p.id === +id) || (S.plan && S.plan.project.id === +id ? S.plan.project : null);
const phaseEnd = q => q.end_date ? d(q.end_date) : (q.start_date ? add(d(q.start_date), Math.round((q.duration_weeks || 0) * 7)) : null);
/* Days a phase has run past its planned end, still open. */
const overDays = q => { const e = phaseEnd(q); return q.start_date && q.status !== 'done' && e && e <= TODAY ? days(e, TODAY) : 0; };
const msLate = m => !!m.target_date && !m.achieved && d(m.target_date) < TODAY;
const pct = p => { let c = p.completion; if (c == null && S.portfolio) c = (S.portfolio.projects.find(x => x.id === p.id) || {}).completion; if (c == null && S.plan && S.plan.project.id === p.id) c = S.plan.project.completion; return c == null ? 0 : Math.round(c * 100); };
function pie(p, s = 16) {
  const stg = stageOf(p), f = pct(p) / 100, r = s / 2 - 1.5, c = s / 2, col = stg === 'overdue' ? 'var(--late)' : stg === 'idea' ? 'var(--faint)' : stg === 'done' || stg === 'ready' ? 'var(--ok)' : `var(--i${tk(p)})`;
  if (stg === 'idea') return `<svg width="${s}" height="${s}" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${r}" fill="none" stroke="${col}" stroke-width="1.5" stroke-dasharray="2.5 2.5"/></svg>`;
  const a = f * 2 * Math.PI - Math.PI / 2, ri = r - 2.4, x = c + ri * Math.cos(a), y = c + ri * Math.sin(a);
  const wedge = f >= .999 ? `<circle cx="${c}" cy="${c}" r="${ri}" fill="${col}"/>` : f > 0 ? `<path d="M${c},${c} L${c},${c - ri} A${ri},${ri} 0 ${f > .5 ? 1 : 0} 1 ${x},${y} Z" fill="${col}"/>` : '';
  return `<svg width="${s}" height="${s}" aria-hidden="true"><circle cx="${c}" cy="${c}" r="${r}" fill="none" stroke="${col}" stroke-width="1.5"/>${wedge}</svg>`;
}
function phaseIcon(q, late) {
  const st2 = q.status, done = st2 === 'done', col = late ? 'var(--late)' : done ? 'var(--ok)' : st2 === 'in_progress' ? 'var(--accent)' : 'var(--faint)';
  return `<svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8" fill="${done ? col : 'none'}" stroke="${col}" stroke-width="1.6"/>${done ? '<path d="m6.5 10.2 2.3 2.3 4.7-4.8" fill="none" stroke="var(--bg)" stroke-width="1.8" stroke-linecap="round"/>' : st2 === 'in_progress' ? `<path d="M10 4a6 6 0 0 1 0 12z" fill="${col}"/>` : ''}</svg>`;
}
/* Finished against the first promise: positive late, negative early. No buffer is computed. */
function vsPromise(late, first, actual) {
  if (late == null) return '';
  return late === 0 ? '<span class="px ok" data-tip="Finished on the date first promised">on the first promise</span>'
    : late < 0 ? `<span class="px ok" data-tip="First promised ${fmt(first)}, finished ${fmt(actual)}">${-late} d early</span>`
    : `<span class="px late" data-tip="First promised ${fmt(first)}, finished ${fmt(actual)}">${late} d late vs first promise</span>`;
}

/* ---------- moved deadlines: read off item_version, derived on read (amendments 15, 17) ---------- */
const MOVE_FIELDS = {phase: ['start_date', 'duration_weeks'], milestone: ['target_date']};
function movesFrom(ent, row, rows, name) {
  const out = [];
  /* A move taken straight back is not a slip: the change and the one that reverses it both go. */
  const undone = new Set(), last = {};
  for (const v of rows.slice().sort((a, b) => a.id - b.id)) { const p = last[v.field]; if (p && p.new_value === v.old_value && p.old_value === v.new_value) { undone.add(p.id).add(v.id); last[v.field] = null; } else last[v.field] = v; }
  for (const v of rows) {
    if (undone.has(v.id)) continue;
    if (!MOVE_FIELDS[ent].includes(v.field) || v.old_value === '' || v.old_value == null || !String(v.reason || '').trim()) continue;
    let n = 0;
    if (v.field === 'duration_weeks') n = Math.round((+v.new_value - +v.old_value) * 7);
    else if (v.new_value && v.old_value) n = days(d(v.old_value), d(v.new_value));
    if (!n) continue;
    out.push({ent, id: row.id, item: name, at: v.at, who: v.author || '', reason: String(v.reason).replace(/^\u2192\s*/, ''), cause: v.cause || '', days: n});
  }
  return out;
}
async function versionsOf(ent, id) { try { return (await api(`/api/versions/${ent}/${id}`)).rows || []; } catch (e) { return []; } }
let versionSeq = 0;
async function loadVersions(plan) {
  const seq = ++versionSeq, pid = plan.project.id;
  const [proj, ...lists] = await Promise.all([versionsOf('project', pid), ...plan.phases.map(q => versionsOf('phase', q.id)), ...plan.milestones.map(m => versionsOf('milestone', m.id))]);
  if (seq !== versionSeq) return;
  const reset = proj.filter(v => v.field === 'baseline').map(v => v.at).sort().pop() || '';
  let moves = [];
  plan.phases.forEach((q, i) => { moves = moves.concat(movesFrom('phase', q, lists[i], q.name)); });
  plan.milestones.forEach((m, i) => { moves = moves.concat(movesFrom('milestone', m, lists[plan.phases.length + i], m.name)); });
  moves.sort((a, b) => a.at < b.at ? -1 : 1);
  S.versions[pid] = {moves, reset, counted: moves.filter(m => !reset || m.at > reset)};
  if (st.view === 'project' && st.pid === pid) render();
}
const causeCount = list => { const c = {}; list.filter(m => m.cause).forEach(m => c[m.cause] = (c[m.cause] || 0) + 1); return Object.entries(c).sort((a, b) => b[1] - a[1]); };
const repeatOf = pid => { const v = S.versions[pid]; if (!v) return null; const top = causeCount(v.counted)[0]; return top && top[1] >= repeatThreshold() ? {cause: top[0], n: top[1]} : null; };
/* Home: which committed projects keep slipping for one cause. One read per dated row, after the first paint. */
let repeatsRev = -1;
async function loadRepeats() {
  if (!S.portfolio || repeatsRev === revision) return; repeatsRev = revision;
  const pf = S.portfolio, live = pf.projects.filter(p => !['done', 'idea'].includes(stageOf(p)));
  await Promise.all(live.map(async p => {
    const phases = pf.phases.filter(q => q.project_id === p.id), ms = pf.milestones.filter(m => m.project_id === p.id);
    const [proj, ...lists] = await Promise.all([versionsOf('project', p.id), ...phases.map(q => versionsOf('phase', q.id)), ...ms.map(m => versionsOf('milestone', m.id))]);
    const reset = proj.filter(v => v.field === 'baseline').map(v => v.at).sort().pop() || '';
    let moves = []; phases.forEach((q, i) => { moves = moves.concat(movesFrom('phase', q, lists[i], q.name)); }); ms.forEach((m, i) => { moves = moves.concat(movesFrom('milestone', m, lists[phases.length + i], m.name)); });
    if (!(S.plan && S.plan.project.id === p.id)) S.versions[p.id] = {moves, reset, counted: moves.filter(m => !reset || m.at > reset)};
  }));
  if (st.view === 'home') render();
}

/* ---------- sidebar ---------- */
function attention() {
  const late = (S.late.groups || []).reduce((a, g) => a + g.items.length, 0), ready = (S.late.ready || []).reduce((a, g) => a + g.items.length, 0);
  const fin = S.projects.filter(p => stageOf(p) === 'ready').length;
  const ch = S.projects.filter(p => !['done', 'idea'].includes(stageOf(p))).reduce((a, p) => a + ((S.portfolio && (S.portfolio.projects.find(x => x.id === p.id) || {}).challenges) || []).length, 0);
  const rp = S.projects.filter(p => repeatOf(p.id)).length;
  return late + ready + fin + ch + rp;
}
function side() {
  const n = S.loaded ? attention() : 0;
  const nav = [['home', 'Home', 'home', n], ['plan', 'Plan', 'road']];
  paint($('#side'), `
    <button type="button" class="item find" data-act="search" data-k="side-search">${ic('find', 17)}Search<kbd>Ctrl K</kbd></button>
    ${nav.map(([k, l, i, c]) => `<a class="item" href="#/${k}" data-k="nav-${k}" ${st.view === k ? 'aria-current="page"' : ''}>${ic(i)}${l}${c ? `<span class="n hot" data-tip="Late, challenged, repeating or ready to close">${c}</span>` : ''}</a>`).join('')}
    <a class="item" href="#/sprint" data-k="nav-sprint" ${st.view === 'sprint' ? 'aria-current="page"' : ''}>${ic('sprint')}Sprint</a>
    <a class="item" href="#/wins" data-k="nav-wins" ${st.view === 'wins' ? 'aria-current="page"' : ''}>${ic('win')}Wins</a>
    ${issuesOn() ? `<a class="item" href="#/issues" data-k="nav-issues" ${st.view === 'issues' ? 'aria-current="page"' : ''}>${ic('issue')}Issues</a>` : ''}
    ${''/* Year in review is hidden on purpose (amendment 16). To list it, one more line like these: href="#/review". */}
    ${S.loaded ? plist() : ''}
    <div class="lvstrip" id="lvstrip" hidden></div>
    <div class="bottom">
      <button type="button" class="item" data-act="mode" data-k="side-mode">${ic(st.mode === 'dark' ? 'sun' : 'moon', 16)}${st.mode === 'dark' ? 'Light' : 'Dark'}</button>
      <button type="button" class="item" data-act="settings" data-k="side-settings">${ic('gear', 16)}Settings</button>
      <a class="item" href="/guide" target="_blank" rel="noopener" data-tip="What to press, situation by situation">${ic('note', 16)}How to use it</a>
      <a class="item" href="/classic" data-tip="The view from before this one, with the same data">${ic('old', 16)}Classic view</a>
      ${S.releases.length ? `<button type="button" class="item ver" data-act="notes" data-k="side-notes" aria-label="What's new, version ${esc(S.releases[0].version)}">${ic('idea', 16)}What's new<span class="n">${notesSeen() ? '' : '<i class="newdot" data-tip="Updated since you last read this, on this browser"></i>'}${esc(S.releases[0].version)}</span></button>` : ''}
    </div>`);
}
/* ---------- what's new: the newest entry of releases.json is the version ----------
 * Which one was read stays in this browser, under the classic view's own key:
 * the server never learns who read what (non-negotiable 7). */
const NOTES_KEY = 'roadmap.release-seen';
const notesSeen = () => { try { return JSON.parse(localStorage.getItem(NOTES_KEY) || '""') === S.releases[0].version; } catch (e) { return true; } };
async function loadReleases() {
  try { S.releases = (await (await fetch('/static/releases.json', {cache: 'no-cache'})).json()).releases || []; } catch (e) { S.releases = []; }
  if (S.loaded) side();
}
function notesDlg() {
  const now = S.releases[0].version; try { localStorage.setItem(NOTES_KEY, JSON.stringify(now)); } catch (e) {} side();
  $('#layer').innerHTML = `<div class="veil" data-close></div><div class="rdlg notesdlg" role="dialog" aria-modal="true" aria-label="What's new"><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button><h2>What's new</h2><p class="sub">You are on version ${esc(now)}.</p>
    <div class="nl" tabindex="0">${S.releases.map(r => `<section><h3>${esc(r.version)}${r.date ? `<span>${fmtY(d(r.date))}</span>` : ''}</h3>${(r.changes || []).map(c => `<p><b>${esc(c.title)}</b>${esc(c.text)}</p>`).join('')}</section>`).join('')}</div></div>`;
  $('#layer .nl').focus();
}
function projectHref() { let r = 0; try { r = +localStorage.getItem('mm-calm-recent'); } catch (e) {} const p = projectById(r) || S.projects.find(x => !['idea', 'done'].includes(stageOf(x))) || S.projects[0]; return p ? `#/project/${p.id}` : '#/plan'; }

/* ---------- Home: glance first (decision 16, Signal band) ---------- */
function sprintRows() {
  const sp = S.sprint; if (!sp) return [];
  const out = [];
  for (const b of sp.blocks || []) {
    const T = b.table; if (!T) continue;
    const head = T.head.map(h => h.replace(/\*/g, '').trim().toLowerCase());
    const spAt = head.findIndex(h => h === 'sp' || h === 'points' || h === 'story points'), stAt = head.indexOf('status');
    if (spAt < 0 || stAt < 0) continue;
    T.rows.forEach(r => { const name = (r[0] || '').replace(/\*/g, '').trim(); if (!name || /^total$/i.test(name)) return;
      const n = parseFloat(r[spAt]); out.push({sp: Number.isFinite(n) ? n : 0, done: /^(done|complete|completed|closed|shipped|finished)$/i.test((r[stAt] || '').replace(/\s+/g, ' ').trim())}); });
  }
  return out;
}
const wd = (a, b) => { let n = 0; for (let t = a; t <= b; t = add(t, 1)) if (t.getDay() % 6) n++; return n; };
function home() {
  const pf = S.portfolio || {projects: [], milestones: []}, byId = id => projectById(id) || pf.projects.find(p => p.id === id) || {};
  /* The name is read whole, on as many lines as it needs; where it belongs and who owns it sit under it. */
  const row = (cls, href, name, sub, own, mark, tip, k) => `<a class="r1 ${cls}" href="${href}" data-k="${k}" ${tip ? `data-tip="${esc(tip)}"` : ''}><span class="k"></span><span class="t"><b>${esc(name)}</b><span class="under">${sub ? `<span class="pn">${sub}</span>` : ''}${own}</span></span>${mark}</a>`;
  const late = [];
  (S.late.groups || []).forEach(g => g.items.forEach(it => {
    const p = byId(g.project_id), m = /^'(.+?)'/.exec(it.message || ''), nm = m ? m[1] : it.message;
    late.push({p, name: nm, n: it.days_late || 0, why: it.message, k: `late-${it.rule}-${it.phase_id || it.milestone_id}`});
  }));
  late.sort((a, b) => b.n - a.n);
  const rp = S.projects.map(p => ({p, x: repeatOf(p.id)})).filter(z => z.x && !['done', 'idea'].includes(stageOf(z.p)));
  const ch = pf.projects.filter(p => !['done', 'idea'].includes(stageOf(p))).flatMap(p => (p.challenges || []).map(c => ({p: byId(p.id).id ? byId(p.id) : p, c})));
  const ready = (S.late.ready || []).flatMap(g => g.items.map(it => ({p: byId(g.project_id), it})));
  const fin = S.projects.filter(p => stageOf(p) === 'ready');
  const attn = late.length + rp.length + ch.length + ready.length + fin.length;
  const bits = [[late.length, 'late'], [ch.length, 'challenge'], [rp.length, 'repeating'], [ready.length + fin.length, 'to close']].filter(b => b[0]).map(b => `${b[0]} ${b[1]}`).join(' · ');
  const attnRows = late.map(x => row('late', `#/project/${x.p.id}`, x.name, esc(x.p.name || ''), ownerChip(x.p), `<span class="px late">${x.n} d late</span>`, x.why, x.k)).join('')
    + rp.map(({p, x}) => row('late', `#/project/${p.id}`, p.name, 'keeps slipping', ownerChip(p), `<span class="px late">same cause ×${x.n}</span>`, `${x.n} moves for “${x.cause}”: solve the cause, not only the date`, `rep-${p.id}`)).join('')
    + ch.map(({p, c}) => row('warn', `#/project/${p.id}?phase=${c.phase_id}`, c.name, esc(p.name), ownerChip(p), '<span class="px warn">challenge</span>', c.challenge, `ch-${c.phase_id}`)).join('')
    + fin.map(p => row('ok', `#/project/${p.id}`, p.name, 'every checkpoint reached', ownerChip(p), '<span class="px ok">ready to finish</span>', 'Mark it finished on the project, with what was delivered', `fin-${p.id}`)).join('')
    + ready.map(({p, it}) => row('ok', `#/project/${p.id}?phase=${it.phase_id}`, it.name || it.phase_name || 'Phase', esc(p.name || ''), ownerChip(p), '<span class="px ok">ready to close</span>', `${p.name}: every deliverable ticked, the phase is not marked done`, `rdy-${it.phase_id}`)).join('');
  const me = st.as || S.me, mine = S.mine && S.mine.known ? S.mine.rows.filter(r => r.state !== 'done') : [];
  const mineSp = mine.reduce((a, r) => a + (parseFloat(r.points) || 0), 0), notStarted = mine.filter(r => /not\s*started|to\s*do/i.test(r.status || '')).length;
  /* What this person is to the row. One only named in passing, in a remark, neither does it nor checks it. */
  const part = r => /^(pic|owner|assignee)$/.test(r.role) ? ['PIC', 'You are PIC'] : r.role === 'reviewer' ? ['Review', 'You review'] : ['Mentioned', 'You are named in this row'];
  const plate = mine.map((r, i) => row('blue', '#/sprint/' + r.sprint, plainText(r.task.split(CELL_BREAK)[0].replace(/\*\*/g, '')), `${part(r)[0]}${r.points ? ` · ${esc(r.points)} SP` : ''}`, isSaid(r.status) ? `<span class="said ${statusCls(r.status)}">${esc(inLines(r.status))}</span>` : '', isSaid(r.status) ? '' : `<span class="px ${statusCls(r.status)}">${esc(r.status || 'No status')}</span>`, `${part(r)[1]} · sprint ${r.sprint}`, `mine-${i}`)).join('');
  const up = pf.milestones.filter(m => !m.achieved && m.target_date && d(m.target_date) >= TODAY && d(m.target_date) <= add(TODAY, 60)).sort((a, b) => a.target_date < b.target_date ? -1 : 1);
  const coming = up.map(m => { const p = byId(m.project_id); return row('', `#/project/${p.id}`, m.name, esc(p.name || ''), ownerChip(p), `<span class="px plain">in ${days(TODAY, d(m.target_date))} d</span>`, `${p.name}: due ${fmtY(d(m.target_date))}`, `up-${m.id}`); }).join('');
  const SR = sprintRows(), sp = SR.reduce((a, l) => a + l.sp, 0), spDone = SR.filter(l => l.done).reduce((a, l) => a + l.sp, 0);
  const W = S.sprint && S.sprint.window, sprDay = W ? Math.max(0, wd(d(W.start), TODAY)) : 0, sprLen = W ? wd(d(W.start), add(d(W.end), -1)) : 0;
  const col = (id, title, n, body, empty, tools = '') => `<section class="col3" ${id ? `id="${id}"` : ''}><div class="sec-h"><h2>${title}</h2>${tools}<span class="n">${n}</span></div><div class="list">${body || `<p class="empty1">${empty}</p>`}</div></section>`;
  const plateEmpty = !me ? `Sign-in is off, so the page does not know you. <button type="button" class="linkb" data-act="pickme">Show for…</button>` : S.mine && !S.mine.known ? `No @${esc(me)} in the directory yet.` : 'Nothing open with your name on it.';
  return `<div class="page wide">
    <div class="crumb">${DOW[TODAY.getDay()]}, ${fmtY(TODAY)}</div>
    <h1 class="title">Home</h1>
    <div class="sigband">
      <a class="sig ${attn ? 'red' : 'calm'}" href="#attn" data-act="jumpattn" data-k="sig-attn"><span class="big">${attn}</span><span><b>need attention</b><small>${bits || 'Nothing late, nothing blocked'}</small></span></a>
      <a class="sig blue" href="#/sprint" data-k="sig-mine"><span class="big">${me ? mine.length : '–'}</span><span><b>on your plate${st.as ? ` · @${esc(st.as)}` : ''}</b><small>${me ? `${mineSp} SP · ${notStarted} not started` : 'Sign in to see yours'}</small></span></a>
      <a class="sig" href="#/sprint${S.sprint ? '/' + S.sprint.number : ''}" data-k="sig-sprint" data-tip="Read from the current sprint file only">${S.sprint ? `<span class="big">${sprDay}<small>/${sprLen}</small></span><span><b>Sprint ${S.sprint.number}, day ${sprDay}</b><small>${spDone} of ${sp} SP done</small><span class="mtr"><i style="width:${sp ? spDone / sp * 100 : 0}%"></i></span></span>` : '<span class="big">–</span><span><b>No sprint running</b><small>Start one on the Sprint page</small></span>'}</a>
    </div>
    <div class="cols3b">
      ${col('attn', 'Needs attention', attn, attnRows, 'Nothing late, nothing challenged.')}
      ${col('', 'On your plate', me ? mine.length : 0, plate, plateEmpty, me ? `<button type="button" class="qbtn" data-act="pickme" aria-label="Show for someone else" data-tip="Show another person's plate. Kept in the link only.">@</button>` : '')}
      ${col('', 'Coming up', up.length, coming, 'No checkpoint in the next 60 days.')}
    </div>
  </div>`;
}

/* ---------- Projects: listed in the sidebar, one click to any of them ---------- */
const ARCHIVE_DAYS = 14;
function plist() {
  /* Amendment 18: two weeks after the day it was ended. A project done before
     the amendment has no end_on: its last checkpoint, else its last change. */
  const cut = new Date(TODAY); cut.setDate(cut.getDate() - ARCHIVE_DAYS);
  const over = p => stageOf(p) === 'done' || planless(p);   // one with no plan here is over once nobody uses it
  const endOf = p => [stageOf(p) === 'done' ? p.end_on || p.last_reached_on || (p.updated_at || '').slice(0, 10) : '', p.retired_on || ''].sort().pop();
  const archived = p => over(p) && !!endOf(p) && d(endOf(p)) < cut;
  const planned = S.projects.filter(p => inPlan(p) || (planless(p) && !isLive(p))), used = S.projects.filter(isLive).sort((a, b) => a.name.localeCompare(b.name));
  /* Opening a project shows the tab it is in, and so does its going live or out of
     use. Once each: the other tab can still be looked at from its page. */
  const cur = st.view === 'project' && S.projects.find(p => p.id === st.pid), at = cur && [cur.id, isLive(cur), inPlan(cur)].join();
  if (cur && st.tabFor !== at) { st.tabFor = at; if (!(st.ptab === 'live' ? used : planned).includes(cur)) setTab(isLive(cur) ? 'live' : 'plan'); }
  const live = planned.filter(p => !over(p) && stageOf(p) !== 'idea').sort((a, b) => (stageOf(b) === 'overdue') - (stageOf(a) === 'overdue') || (a.tier || 9) - (b.tier || 9));
  const ideas = planned.filter(p => !over(p) && stageOf(p) === 'idea'), done = planned.filter(p => over(p) && !archived(p)), arch = planned.filter(archived);
  const here = list => st.view === 'project' && list.some(p => p.id === st.pid);
  const showArch = st.arch || here(arch);
  const it = p => `<a class="pli" href="#/project/${p.id}" ${st.view === 'project' && p.id === st.pid ? 'aria-current="page"' : ''}>${stageOf(p) === 'idea' ? ic('idea', 15) : pie(p, 15)}<span>${esc(p.name)}</span></a>`;
  const grp = (t, list) => list.length ? `<div class="plg">${t}</div>${list.map(it).join('')}` : '';
  const fold = (act, t, tip, list, open) => list.length ? `<button type="button" class="pli fold" data-act="${act}" aria-expanded="${open}" data-tip="${tip}">${ic('folder', 15)}<span>${t}</span><span class="n">${list.length}</span></button>${open ? list.map(it).join('') : ''}` : '';
  return `<nav class="plist" aria-label="Projects"><div class="plh"><span>Projects</span><button type="button" class="lblplus" data-act="${st.ptab === 'live' ? 'newlive' : 'newproj'}" aria-label="${st.ptab === 'live' ? 'Add something already in use' : 'New project'}" data-tip="${st.ptab === 'live' ? 'Add something already in use' : 'New project'}">${ic('plus', 15, 2)}</button></div>
    <div class="seg ptabs" role="group" aria-label="Which projects">${[['plan', 'Plan', 'Work with a plan'], ['live', 'Live', 'What people are using now']].map(([k, t, tip]) => `<button type="button" data-act="ptab" data-to="${k}" data-k="ptab-${k}" aria-pressed="${st.ptab === k}" data-tip="${tip}">${t}</button>`).join('')}</div>
    ${st.ptab === 'live' ? (used.length ? used.map(p => `<a class="pli" href="#/project/${p.id}" ${st.view === 'project' && p.id === st.pid ? 'aria-current="page"' : ''}>${liveDot}<span>${esc(p.name)}</span>${inPlan(p) ? '<span class="n" data-tip="Its planned work is not finished">also in Plan</span>' : ''}</a>`).join('') : '<p class="plnone">Nothing is live yet. On a project, press “Not live yet” beside In use.</p>') + '</nav>' : `${grp('In flight', live)}${grp('Ideas', ideas)}${grp('Completed', done)}
    ${fold('arch', 'Archive', 'Ended more than two weeks ago', arch, showArch)}</nav>`}`;
}
/* The browser's own memory: which tab somebody left open is nobody else's business. */
function setTab(to) { st.ptab = to; try { localStorage.setItem('mm-calm-tab', to); } catch (e) {} }
const projectView = () => S.plan && S.plan.project.id === st.pid ? project() : `<div class="page"><p class="lede">${esc(S.error) || (S.plan === null ? 'That project is not there any more.' : 'Loading…')}</p></div>`;

const STEP_WHY = {
  idea: 'Nobody has committed to it yet. It needs a checkpoint before it can be promoted.',
  planning: 'Committed, but its work or its checkpoint is not named yet.',
  planned: 'Work and a checkpoint are named. It is waiting only for dates.',
  dated: 'Every phase has a date. It has not started yet.',
  active: 'Every phase has a date and today falls inside its runway.',
  overdue: 'Its runway has run out with phases still open, or a checkpoint passed without being reached.',
  ready: 'Every checkpoint is reached. It is done once somebody marks it finished, with what was delivered.',
  done: 'Somebody marked it finished, or closed it without finishing.'
};
const STEPS = [['idea', 'Idea'], ['planning', 'Planning'], ['planned', 'Planned'], ['dated', 'Dated'], ['active', 'Active'], ['ready', 'Ready'], ['done', 'Done']];
function ladderSvg(cur) {
  const x = i => 40 + i * 80, Y = 34, ov = cur === 'overdue';
  const node = (i, k, l) => { const on = k === cur; return `<g><circle cx="${x(i)}" cy="${Y}" r="${on ? 11 : 7}" fill="${on ? 'var(--accent)' : 'var(--bg)'}" stroke="${on ? 'var(--accent)' : 'var(--faint)'}" stroke-width="2"/><text x="${x(i)}" y="${Y + 30}" text-anchor="middle" font-size="12.5" font-weight="${on ? 700 : 500}" fill="${on ? 'var(--ink)' : 'var(--muted)'}">${l}</text></g>`; };
  return `<svg viewBox="0 0 560 128" width="100%" role="img" aria-label="Status steps: ${STEPS.map(s => s[1]).join(', ')}, and Overdue">
    <line x1="${x(0)}" y1="${Y}" x2="${x(6)}" y2="${Y}" stroke="var(--hair)" stroke-width="2"/>
    <line x1="${x(0)}" y1="${Y}" x2="${x(1)}" y2="${Y}" stroke="var(--faint)" stroke-width="2" stroke-dasharray="4 4"/>
    <text x="${(x(0) + x(1)) / 2}" y="${Y - 12}" text-anchor="middle" font-size="11" fill="var(--faint)">promote</text>
    <text x="${(x(5) + x(6)) / 2}" y="${Y - 12}" text-anchor="middle" font-size="11" fill="var(--faint)">finish</text>
    <path d="M${x(3)},${Y + 8} C${x(3)},${Y + 70} ${x(4) - 30},${Y + 70} ${x(4) - 6},${Y + 70} M${x(4)},${Y + 8} L${x(4)},${Y + 60}" fill="none" stroke="var(--late)" stroke-opacity=".45" stroke-width="1.6" stroke-dasharray="3 4"/>
    ${STEPS.map(([k, l], i) => node(i, k, l)).join('')}
    <circle cx="${x(4)}" cy="${Y + 70}" r="${ov ? 11 : 7}" fill="${ov ? 'var(--late)' : 'var(--bg)'}" stroke="var(--late)" stroke-width="2"/>
    <text x="${x(4) + 18}" y="${Y + 75}" font-size="12.5" font-weight="${ov ? 700 : 500}" fill="var(--late)">Overdue</text></svg>`;
}

/* The plan's geometry: weeks while nothing is dated (decision 11), else a calendar. */
function planAxis(plan) {
  const ph = plan.phases, ms = plan.milestones;
  const anyDated = ph.some(q => q.start_date) || ms.some(m => m.target_date);
  const weeks = !anyDated;
  if (weeks) {
    const tot = ph.reduce((a, q) => a + (q.duration_weeks || 0), 0) + 1, x = w => w / tot * 100;
    let acc = 0; const w0 = {}; ph.forEach(q => { w0[q.id] = acc; acc += q.duration_weeks || 0; });
    const axis = Array.from({length: Math.ceil(tot)}, (_, i) => i).filter(i => tot <= 14 || i % 2 === 0).map(i => `<span class="m" style="left:${x(i)}%">Wk ${i + 1}</span>`).join('');
    return {weeks, x, tot, w0, axis, tl: '', wks: acc};
  }
  const starts = ph.filter(q => q.start_date).map(q => d(q.start_date)).concat(ms.filter(m => m.target_date).map(m => d(m.target_date)));
  const ends = ph.filter(q => q.start_date).map(phaseEnd).concat(ms.filter(m => m.target_date).map(m => d(m.target_date)));
  const s = starts.reduce((a, b) => a < b ? a : b), e = ends.reduce((a, b) => a > b ? a : b);
  const w0 = add(s, -5), w1 = add(e, 12), tot = days(w0, w1), x = t => days(w0, t) / tot * 100;
  const months = []; for (let t = new Date(w0.getFullYear(), w0.getMonth() + 1, 1); t < w1; t = new Date(t.getFullYear(), t.getMonth() + 1, 1)) months.push(t);
  const showToday = TODAY > w0 && TODAY < w1;
  return {weeks, x, tot, s, e, showToday, tl: showToday ? `<div class="todayline" style="left:${x(TODAY)}%"></div>` : '',
    axis: months.map(t => `<span class="m" style="left:${x(t)}%">${MON[t.getMonth()]}</span>`).join('') + (showToday ? `<span class="todaytag" style="left:${x(TODAY)}%">Today</span>` : '')};
}
const sortedPhases = plan => plan.phases.slice().sort((a, b) => (a.sort_order - b.sort_order) || a.id - b.id);
const sortedMs = plan => plan.milestones.slice().sort((a, b) => (a.sort_order - b.sort_order) || a.id - b.id);
function slipBtn(p, plan) {
  const v = S.versions[p.id], x = repeatOf(p.id), counted = v ? v.counted : [];
  const slip = [...plan.phases.map(q => (q.variance && q.variance.slip) || 0), ...plan.milestones.map(m => (m.variance && m.variance.slip) || 0)].reduce((a, b) => a + Math.max(0, b), 0);
  if (!counted.length && !slip) return '<span style="color:var(--faint)">Never moved</span> <button type="button" class="linkb small2" data-act="slips">History</button>';
  return `<button type="button" class="slipbtn ${x ? 'hot' : ''}" data-act="slips" data-k="slips">${x ? ic('flag', 13, 2.2) + `Same cause ×${x.n} · ` : ''}${counted.length ? plural(counted.length, 'move') + ' · ' : ''}+${slip} d ›</button>`;
}
/* Notes sit beside the page, in view while the plan is read: handover context
   is wanted while looking at the work, not after scrolling past it. Still the
   one notes box of amendment 13 -- a panel, not a thread. */
const notesBox = p => `<div class="sec-h"><h2>Notes</h2><button type="button" class="qbtn" aria-label="About notes" data-tip="Context for whoever picks this up next: decisions, contacts, what to watch. Type @ to name someone; they are not notified. Anyone on the team can edit it; a conversation belongs in an issue.">?</button></div>
      <div class="nwrap"><div class="nmirror" aria-hidden="true"></div><textarea class="notes" data-pnotes="${p.id}" data-k="p-notes" data-was="${esc(p.notes || '')}" aria-label="Notes" placeholder="What the next person should know: decisions, contacts, what to watch out for" ${blameAt('project', p.id, 'notes')}>${esc(p.notes || '')}</textarea></div>`;

/* A name in Notes, and no more: `@handle` is text in the note, picked from the
   directory so it is spelled right, and drawn as a chip. Nothing is stored about
   it, nobody is told, and no list anywhere is made from it.
   The textarea stays the field -- saving, the 409 and the caret are untouched --
   and the chips are drawn on a copy of its text lying behind it. */
function mentionsIn(text) {
  const names = S.people.map(p => p.handle).filter(Boolean).sort((a, b) => b.length - a.length), low = text.toLowerCase(), out = [];
  for (let i = low.indexOf('@'); i >= 0; i = low.indexOf('@', i + 1)) {
    if (i && /[\p{L}\p{N}_]/u.test(text[i - 1])) continue;   // an address, not a name
    const h = names.find(n => low.startsWith(n.toLowerCase(), i + 1) && !/[\p{L}\p{N}_-]/u.test(text[i + 1 + n.length] || ''));
    if (h) out.push([i, i + 1 + h.length]);
  }
  return out;
}
/* The copy behind a box: the same text, its names marked. */
function marked(t) {
  let at = 0, html = '';
  mentionsIn(t).forEach(([a, b]) => { html += esc(t.slice(at, a)) + `<mark>${esc(t.slice(a, b))}</mark>`; at = b; });
  return html + esc(t.slice(at)) + '\u200b';
}
const mirrorOf = el => el.parentNode.querySelector('.nmirror');
const redrawBox = el => { const m = mirrorOf(el); if (m) m.innerHTML = marked(el.value); };
function drawMentions() {
  $$('#view textarea.scell').forEach(redrawBox);
  const el = $('#view textarea.notes'), m = el && mirrorOf(el); if (!m) return;
  m.innerHTML = marked(el.value);
  m.style.width = el.clientWidth + 'px'; m.style.height = el.clientHeight + 'px'; m.scrollTop = el.scrollTop;
}
/* The Sprint page's boxes take a name the same way (textarea.scell). A PIC cell
   holds nothing but names and their shares, so there a name is offered without
   the `@`, and an empty one offers everybody: that offer is only a suggestion
   (`sel` -1), and Enter, Tab and the arrow up still mean what they mean in a cell. */
const MENTION_IN = 'textarea.notes, #view textarea.scell', PIC_BOX = 'textarea.scell:is([data-sc$=":pic"], [data-sc$=":reviewer"])';
const mention = {el: null, from: 0, hits: [], sel: 0};
function mentionClose() { if (!mention.el) return; mention.el = null; $('#mention')?.remove(); }
function mentionFind(el, open) {
  const caret = el.selectionStart; if (el.selectionEnd !== caret) return null;
  const pic = el.matches(PIC_BOX), named = pic ? mentionsIn(el.value) : [], taken = named.map(([a, b]) => el.value.slice(a + 1, b).toLowerCase());
  const before = el.value.slice(Math.max(0, ...named.map(x => x[1]).filter(x => x < caret)), caret);   // past the names already there, and so past their shares
  const found = /(?:^|[\s(,;:/])@([^\n@]{0,40})$/.exec(before);
  if (found) return {q: found[1].toLowerCase(), from: caret - found[1].length - 1, taken};
  const word = pic && /(?:^|[\s,;:/&+%])(\p{L}[^\n@,;:/&+%]{0,40})$/u.exec(before);
  if (!word && !(pic && (open || !el.value.trim()))) return null;
  return {q: word ? word[1].toLowerCase() : '', from: word ? caret - word[1].length : caret, soft: !word, bare: true, taken};
}
function mentionAsk(el, open) {
  const at = mentionFind(el, open), q = at ? at.q : '';
  /* With no `@` it may be any word, so only the start of a name will do. */
  const fits = p => { const t = (p.handle + ' ' + (p.display_name || '')).toLowerCase(); return at.bare ? (' ' + t).includes(' ' + q) : t.includes(q); };
  const hits = at ? S.people.filter(p => fits(p) && !(at.taken.includes(p.handle.toLowerCase()) && q !== p.handle.toLowerCase())).sort((a, b) => b.handle.toLowerCase().startsWith(q) - a.handle.toLowerCase().startsWith(q)).slice(0, 8) : [];
  if (!hits.length) return mentionClose();
  mention.sel = at.soft ? -1 : mention.el === el && mention.from === at.from ? Math.max(0, Math.min(mention.sel, hits.length - 1)) : 0;
  Object.assign(mention, {el, from: at.from, hits}); mentionDraw();
}
function mentionDraw() {
  const {el, from, hits, sel} = mention; let box = $('#mention');
  if (!box) { box = document.createElement('div'); box.id = 'mention'; box.className = 'dd'; box.setAttribute('role', 'listbox'); box.setAttribute('aria-label', 'Name someone'); document.body.appendChild(box);
    box.onmousedown = e => { e.preventDefault(); const b = e.target.closest('[data-i]'); if (b) mentionPick(+b.dataset.i); }; }
  box.innerHTML = `<div class="ddl">${hits.map((p, i) => `<button type="button" tabindex="-1" role="option" data-i="${i}" aria-selected="${i === sel}">${who(p.handle)}${p.display_name ? `<small>${esc(p.display_name)}</small>` : ''}</button>`).join('')}</div>`;
  const at = charRect(el, from); place({getBoundingClientRect: () => at}, box);
}
/* Where one character of a box is: measured on the copy behind it, which wraps as the box does. */
function charRect(el, i) {
  const w = document.createTreeWalker(mirrorOf(el), NodeFilter.SHOW_TEXT); let n, left = i;
  while ((n = w.nextNode()) && left >= n.length) left -= n.length;
  const r = document.createRange(); if (n) { r.setStart(n, left); r.setEnd(n, left + 1); }
  return r.getBoundingClientRect();
}
function mentionPick(i) {
  const {el, from, hits} = mention, p = hits[i]; if (!p) return;
  const after = el.value.slice(el.selectionStart), glued = /[\p{L}\p{N}_%]/u.test(el.value[from - 1] || '');
  el.focus(); el.setSelectionRange(from, el.selectionStart);
  document.execCommand('insertText', false, (glued ? ' @' : '@') + p.handle + (/^\s/.test(after) ? '' : ' '));   // typed, so Ctrl+Z and the save on leaving both work
  mentionClose(); drawMentions();
}
document.addEventListener('input', e => { const el = e.target; if (!el.matches(MENTION_IN)) return; el.matches('.notes') ? drawMentions() : redrawBox(el); mentionAsk(el); });
document.addEventListener('scroll', e => { if (e.target.matches && e.target.matches('textarea.notes')) { drawMentions(); mentionClose(); } else if (mention.el && mention.el.matches('.scell') && !(e.target.closest && e.target.closest('#mention'))) mentionDraw(); }, true);
document.addEventListener('focusout', e => { if (e.target.matches(MENTION_IN)) { mentionClose(); setTimeout(drawMentions, 0); } });
document.addEventListener('click', e => { if (mention.el ? e.target === mention.el : e.target.matches && e.target.matches(PIC_BOX)) mentionAsk(e.target, true); });
window.addEventListener('resize', () => { mentionClose(); drawMentions(); });
/* Before the page's own keys: while the list is open, Enter picks and Escape shuts the list, not the edit. */
document.addEventListener('keydown', e => {
  if (!mention.el || e.target !== mention.el || e.isComposing) return;
  const k = e.key; if (mention.sel < 0 && ['Enter', 'Tab', 'ArrowUp'].includes(k)) return mentionClose();
  if (k === 'ArrowDown' || k === 'ArrowUp') { mention.sel = (mention.sel + (k === 'ArrowDown' ? 1 : -1) + mention.hits.length) % mention.hits.length; mentionDraw(); }
  else if (k === 'Enter' || k === 'Tab') mentionPick(mention.sel);
  else if (k === 'Escape') mentionClose();
  else { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(k)) mentionClose(); return; }
  e.preventDefault(); e.stopImmediatePropagation();
}, true);

/* ---------- the goal, drawn from the team's template (amendment 13) ----------
 * Each `## ` heading of the template is a box and the text under it is the
 * box's hint. The goal stays one stored string: the boxes are written back into
 * it as `## Heading` sections, so history, export and the 409 work on one field.
 * The same reading as `goalBoxes` / `composeGoal` in app.js, so a goal written
 * in either view reads the same in the other. Nothing is moved or renamed on
 * anybody's behalf: text under no heading, or one the template lacks, keeps a
 * box of its own until someone empties it. */
const GOAL_HEAD = /^##(?!#)[ \t]+(.+?)[ \t]*$/;
function goalSplit(text) {
  const top = [], parts = [];
  String(text || '').split(/\r?\n/).forEach(l => { const m = GOAL_HEAD.exec(l); if (m) parts.push({label: m[1], lines: []}); else (parts.length ? parts[parts.length - 1].lines : top).push(l); });
  return {top: top.join('\n').trim(), parts: parts.map(x => ({label: x.label, body: x.lines.join('\n').trim()}))};
}
function goalBoxes(goal) {
  const tpl = goalSplit((S.settings || {}).project_template).parts, one = goalSplit(goal), left = one.parts.slice(), low = x => x.trim().toLowerCase(), keys = new Set(), flat = x => x.replace(/\s+/g, ' ').trim();
  if (!tpl.length) return [{key: 'text', plain: true, label: '', hint: 'What does done look like?', body: String(goal || '')}];
  const key = l => { const k = low(l).replace(/[^\p{L}\p{N}]+/gu, '-') || 'part'; let one = k; for (let n = 2; keys.has(one); n++) one = `${k}-${n}`; keys.add(one); return one; };
  return [...(one.top ? [{key: key('earlier'), top: true, extra: true, label: 'Earlier goal', body: one.top}] : []),
    /* A project made in this view before the boxes was stored with the template's own hints as its goal: those are not an answer. */
    ...tpl.map(t => { const at = left.findIndex(x => low(x.label) === low(t.label)), had = at < 0 ? null : left.splice(at, 1)[0], hint = flat(t.body);
      return {key: key(t.label), label: t.label, head: had ? had.label : t.label, hint, body: had && flat(had.body) !== hint ? had.body : ''}; }),
    ...left.map(x => ({key: key(x.label), label: x.label, head: x.label, extra: true, kept: !x.body, body: x.body}))];
}
const goalText = boxes => boxes[0].plain ? boxes[0].body : boxes.map(b => b.kept ? `## ${b.label}` : !b.body.trim() ? '' : b.top ? b.body.trim() : `## ${b.head}\n${b.body.trim()}`).filter(Boolean).join('\n\n');
/* What a refused save held, one per box: saving another box leaves it alone. */
const goalHeld = pid => { const all = S.goalHeld = S.goalHeld || {}; return all[pid] = all[pid] || {}; };
function goalView(p) {
  const boxes = goalBoxes(p.goal).filter(b => !b.kept), held = goalHeld(p.id);
  /* It keeps its place even when the box it was typed in is gone. */
  Object.entries(held).forEach(([key, one]) => { if (!boxes.some(b => b.key === key)) boxes.push({key, label: one.label, extra: true, gone: true, body: ''}); });
  if (st.shot) return `<div class="goalbox" data-pgoal="${p.id}">${boxes.filter(b => b.body).map(b => `<div class="gb">${b.label ? `<span class="gl">${esc(b.label)}</span>` : ''}<div class="gt">${esc(b.body)}</div></div>`).join('')}</div>`;
  return `<div class="goalbox" role="group" aria-label="Goal" data-pgoal="${p.id}" ${blameAt('project', p.id, 'goal')}>${boxes.map(b => { const mine = held[b.key], k = esc(b.key);
    return `<div class="gb ${b.extra ? 'x' : ''}">${b.label ? `<label class="gl" for="gb-${k}">${esc(b.label)}${b.extra ? '<span class="muted" data-tip="The team\'s goal template has no box for this. It stays until someone moves or empties it."> · not in the template</span>' : ''}</label>` : ''}
      <textarea class="gt grow" id="gb-${k}" rows="1" data-goalbox="${k}" data-k="p-goal-${k}" data-was="${esc(b.body)}" placeholder="${esc(b.hint || '')}" aria-label="${esc(b.label || 'Goal')}">${esc(mine ? mine.value : b.body)}</textarea>
      ${mine ? `<div class="gnote" role="alert"><span>${b.gone ? 'Not saved: this box was taken away while you typed.' : 'Not saved: somebody changed the goal first.'}${b.body ? ` Theirs reads “${esc(b.body)}”.` : ''}</span><button type="button" class="linkb" data-act="goalmine" data-key="${k}">${b.gone ? 'Save it under its old heading' : 'Save mine over it'}</button><button type="button" class="linkb" data-act="goaltheirs" data-key="${k}">${b.gone ? 'Drop it' : 'Keep theirs'}</button></div>` : ''}
      ${b.extra && b.body && !mine ? `<div class="gmove"><span>Move into</span>${boxes.filter(t => !t.extra).map(t => `<button type="button" class="linkb" data-act="goalmove" data-from="${k}" data-to="${esc(t.key)}">${esc(t.label)}</button>`).join('')}</div>` : ''}</div>`; }).join('')}</div>`;
}
/* One box changed; the whole goal is written, expecting the goal the page was
   drawn from. Saves take turns, so tabbing through the boxes is several saves
   that each know what the one before it left. */
let goalQueue = Promise.resolve();
const saveGoal = (key, value, was, label) => writeGoal(boxes => { const b = boxes.find(x => x.key === key);
  /* The box as this page drew it, not as a refresh held back by the caret has it since: theirs is not written over unseen. */
  if (was !== undefined && (b ? b.body : '').trim() !== was.trim()) throw new ApiError(409, {fields: ['goal']});
  if (b) { b.body = value; return; }
  if (!value.trim()) return;
  /* The template lost this box while it was typed in: said, and kept, never dropped. */
  if (was !== undefined) throw new ApiError(409, {fields: ['goal']});
  if (boxes[0].plain) boxes[0].body = [boxes[0].body.trim(), `## ${label}\n${value.trim()}`].filter(Boolean).join('\n\n');
  else boxes.push({label, head: label, body: value}); }, {key, value, label});
const moveGoal = (from, to) => writeGoal(boxes => { const a = boxes.find(x => x.key === from), b = boxes.find(x => x.key === to); if (a && b) { b.body = [b.body.trim(), a.body.trim()].filter(Boolean).join('\n\n'); a.body = ''; } });
function writeGoal(edit, typed) {
  const p = S.plan.project, path = `/api/projects/${p.id}`, was0 = p.goal || '', held = goalHeld(p.id), letGo = () => { if (typed) delete held[typed.key]; };
  return goalQueue = goalQueue.then(async () => {
    let was = p.goalNow ?? was0, boxes;
    for (let again = true; ; again = false) try {
      boxes = goalBoxes(was); const before = goalText(boxes); edit(boxes); const goal = goalText(boxes);
      if (goal === before) { if (typed && held[typed.key]) { letGo(); render(); } return; }
      const from = was; await api(path, {method: 'PUT', body: {goal, expect: {goal: from}}});
      p.goalNow = goal; letGo();
      toast('Goal saved.', () => api(path, {method: 'PUT', body: {goal: from, expect: {goal}}}));
      break;
    } catch (e) {
      if (e.status !== 409) { fail(e); return; }
      /* Perhaps only another box moved, or this page's own last save: read it again, and `edit` says whether this one did. */
      if (again) try { was = (await api(path)).project.goal || ''; continue; } catch (x) { fail(x); return; }
      if (!typed) { fail(e); return; }
      held[typed.key] = {label: typed.label || 'Goal', value: typed.value};
      toast(boxes.some(b => b.key === typed.key) ? 'Somebody else changed the goal first. Yours is kept in its box, not saved.' : 'That box was taken away while you typed. What you typed is kept, not saved.', null, 'bad'); break;
    }
    await load(); render();
  });
}
/* A box as tall as what is in it, so nothing written is hidden. */
function grow(el) { el.style.height = 'auto'; el.style.height = el.scrollHeight + 'px'; }
document.addEventListener('input', e => { if (e.target.matches('textarea.grow')) grow(e.target); });
window.addEventListener('resize', () => $$('#view textarea.grow').forEach(grow));

function project() {
  const plan = S.plan, p = plan.project, stg = stageOf(p);
  try { localStorage.setItem('mm-calm-recent', p.id); } catch (e) {}
  const A = planAxis(plan), phs = sortedPhases(plan), mss = sortedMs(plan);
  const pts = phs.reduce((a, q) => a + (q.effort_points || 0), 0), wks = phs.reduce((a, q) => a + (q.duration_weeks || 0), 0);
  const own = ownerTxt(p);
  const phRow = q => {
    const dl = q.deliverables || [], done = dl.filter(z => z.done).length, o = !st.shot && st.open.has(q.id), ov = A.weeks ? 0 : overDays(q);
    const stc = 'st-' + ({planned: 'plan', in_progress: 'prog', done: 'done'}[q.status] || 'plan'), fill = q.status === 'done' ? 100 : dl.length ? done / dl.length * 100 : 0;
    const e = phaseEnd(q), actual = q.delivered_on ? d(q.delivered_on) : null;
    const vs = q.status === 'done' && q.baseline_end && actual ? ' · ' + vsPromise(q.variance && q.variance.late, d(q.baseline_end), actual) : '';
    const tip = `${q.name}: ${STATUS_LABEL[q.status] || q.status} · ${done} of ${dl.length} deliverables${q.challenge ? ' · challenge: ' + q.challenge : ''}`;
    const flag = q.challenge ? `<span class="chalflag">${ic('flag', 13, 2.2)}</span>` : '';
    let lane;
    if (A.weeks) lane = `<div class="bar ${stc}" style="left:${A.x(A.w0[q.id])}%;width:${A.x(q.duration_weeks)}%" data-tip="${esc(tip)}"><i style="width:${fill}%"></i>${flag}</div>`;
    else if (q.start_date) lane = `<div class="bar ${stc} ${ov ? 'warnout' : ''}" style="left:${A.x(d(q.start_date))}%;width:${(q.duration_weeks * 7) / A.tot * 100}%" data-tip="${esc(tip)}"><i style="width:${fill}%"></i>${flag}</div>${ov ? `<div class="over" style="left:${A.x(e)}%;width:${A.x(TODAY) - A.x(e)}%" data-tip="${ov} days past its planned end"></div><span class="overtxt" style="left:${A.x(TODAY)}%">${ov} d over · ${esc(own)}</span>` : ''}`;
    else lane = `<div class="undated" style="background:var(--bg);z-index:1">${q.duration_weeks} weeks, not placed yet</div>`;
    const ix = A.weeks ? A.w0[q.id] : 0;
    return `<div class="p-row" data-row="phase:${q.id}">
      <span class="grip"><button type="button" class="drag" data-drag="phase:${q.id}" data-k="drag-phase-${q.id}" aria-label="Move ${esc(q.name)}: Alt+Up or Alt+Down" data-tip="Drag, or Alt+↑ / Alt+↓">${ic('drag', 14)}</button>${phaseIcon(q, ov > 0)}</span>
      <button type="button" class="nm" data-tw="${q.id}" data-k="tw-${q.id}" aria-expanded="${o}" aria-label="${o ? 'Hide' : 'Show'} what is in ${esc(q.name)}"><span class="nmt"><span class="chev2">${ic('chev', 14, 2.2)}</span><span class="ell">${esc(q.name)}</span><span class="dlpill">${dl.length ? `${done}/${dl.length} deliverable${dl.length > 1 ? 's' : ''}` : 'No deliverables yet'}</span></span><small>${A.weeks ? `Week ${ix + 1}–${ix + q.duration_weeks} · ` : q.start_date ? `${fmt(d(q.start_date))} – ${fmt(add(e, -1))} · ` : 'Not dated yet · '}${+q.duration_weeks} wk · ${q.effort_points} pts${ov ? ` · <span style="color:var(--late);font-weight:600">${ov} days over</span>` : ''}${vs}${q.challenge ? ' · <span style="color:var(--warn);font-weight:600">challenge</span>' : ''}</small></button>
      <div class="lane">${A.tl}${lane}</div>
      <span class="ct"><button type="button" class="rmx" data-act="rmphase" data-q="${q.id}" aria-label="Remove ${esc(q.name)}">${ic('x', 14, 2)}</button></span></div>
      ${o ? `<div class="dls"><div class="pedit">
          <label>Name<input class="w-name" data-pf="name" data-q="${q.id}" data-k="pf-name-${q.id}" data-was="${esc(q.name)}" value="${esc(q.name)}" ${blameAt('phase', q.id, 'name')}></label>
          <label>Status<button type="button" class="ffb" data-act="pkphst" data-q="${q.id}" data-k="pkphst-${q.id}" ${blameAt('phase', q.id, 'status')}><span class="v">${STATUS_LABEL[q.status] || q.status}</span>${ic('chev', 14, 2)}</button></label>
          <label>Starts<button type="button" class="ffb" data-act="pkphstart" data-q="${q.id}" data-k="pkphstart-${q.id}" ${blameAt('phase', q.id, 'start_date')}><span class="v">${q.start_date ? fmtY(d(q.start_date)) : 'Not dated'}</span>${ic('sprint', 15)}</button></label>
          <label>Weeks<input class="w-num" type="number" min="0.2" step="any" data-pf="duration_weeks" data-q="${q.id}" data-k="pf-wk-${q.id}" value="${+q.duration_weeks}" ${blameAt('phase', q.id, 'duration_weeks')}></label>
          <label>Points<input class="w-num" type="number" min="0" data-pf="effort_points" data-q="${q.id}" data-k="pf-pts-${q.id}" value="${q.effort_points}" ${blameAt('phase', q.id, 'effort_points')}></label>
          <label style="flex:1;min-width:260px">Challenge<input style="width:100%" data-pf="challenge" data-q="${q.id}" data-k="pf-chal-${q.id}" data-was="${esc(q.challenge || '')}" value="${esc(q.challenge || '')}" placeholder="A blocker to raise, or empty" ${blameAt('phase', q.id, 'challenge')}></label>
          ${committed(p) && q.start_date ? '<button type="button" class="qbtn" aria-label="About moving dates" data-tip="This project is committed: changing the start or the weeks asks why, with a cause.">?</button>' : ''}
          ${q.status === 'done' && q.delivered_on ? `<span class="hintx">Done ${fmtY(d(q.delivered_on))}${q.baseline_end ? `, first promised ${fmtY(add(d(q.baseline_end), 0))}` : ''}.</span>` : ''}</div>
        <div class="dlist" data-list="deliverable:${q.id}">${(q.deliverables || []).slice().sort((a, b) => a.sort_order - b.sort_order || a.id - b.id).map(z => `<div class="dlrow" data-row="deliverable:${z.id}"><button type="button" class="drag" data-drag="deliverable:${z.id}" data-k="drag-dl-${z.id}" aria-label="Move ${esc(z.name)}: Alt+Up or Alt+Down" data-tip="Drag, or Alt+↑ / Alt+↓">${ic('drag', 13)}</button><label class="chk"><input type="checkbox" data-dl="${z.id}" data-k="dl-${z.id}" ${z.done ? 'checked' : ''} aria-label="${esc(z.name)} done"></label><input class="dlname ${z.done ? 'on' : ''}" data-dlname="${z.id}" data-k="dlname-${z.id}" data-was="${esc(z.name)}" value="${esc(z.name)}" aria-label="Deliverable name" ${blameAt('deliverable', z.id, 'name')}><span class="dref" data-tip="Write D-${z.id} in a sprint row to link it">D-${z.id}</span><button type="button" class="rmx" data-act="rmdl" data-d="${z.id}" aria-label="Remove ${esc(z.name)}">${ic('x', 14, 2)}</button></div>`).join('')}</div>
        ${st.adding === q.id ? `<div class="dlin"><input id="new-dl" data-q="${q.id}" placeholder="Deliverable name, then Enter" aria-label="New deliverable"><button type="button" class="ghost" data-act="dlcancel">Cancel</button></div>` : `<button type="button" class="addline" data-act="adddl" data-q="${q.id}" data-k="adddl-${q.id}" style="max-width:520px">${ic('plus', 16)}Add a deliverable</button>`}</div>` : ''}`;
  };
  const datedPh = phs.filter(q => A.weeks || q.start_date), loose = A.weeks ? [] : phs.filter(q => !q.start_date);
  const ph = datedPh.map(phRow).join('') + (loose.length ? `<div class="vsp">Not placed yet · ${loose.reduce((a, q) => a + q.duration_weeks, 0)} weeks</div>` + loose.map(phRow).join('') : '');
  const ms = mss.map(m => { const l = !A.weeks && msLate(m), at = m.achieved_on ? d(m.achieved_on) : null, tg = m.target_date ? d(m.target_date) : null;
    return `<div class="p-row" data-row="milestone:${m.id}"><span class="grip"><button type="button" class="drag" data-drag="milestone:${m.id}" data-k="drag-ms-${m.id}" aria-label="Move ${esc(m.name)}: Alt+Up or Alt+Down" data-tip="Drag, or Alt+↑ / Alt+↓">${ic('drag', 14)}</button></span>
      <button type="button" class="nm" data-act="msopen" data-m="${m.id}" data-k="msopen-${m.id}" aria-expanded="${st.msOpen.has(m.id)}">${esc(m.name)}<small>${!tg ? 'Checkpoint · no date yet' : m.achieved ? `Reached ${fmt(at || tg)}${m.baseline_target && at ? ' · ' + vsPromise(m.variance && m.variance.late, d(m.baseline_target), at) : ''}` : l ? `<span style="color:var(--late);font-weight:600">${days(tg, TODAY)} days late · was due ${fmt(tg)} · ${esc(own)}</span>` : `Checkpoint · ${fmt(tg)}`}</small></button>
      <div class="lane">${A.tl}${tg && !A.weeks ? `${l ? `<div class="lateline" style="left:${A.x(tg)}%;width:${A.x(TODAY) - A.x(tg)}%"></div><span class="overtxt" style="left:${A.x(TODAY)}%">${days(tg, TODAY)} d late · ${esc(own)}</span>` : ''}<div class="dia ${m.achieved ? 'hit' : l ? 'late' : ''}" style="left:${A.x(tg)}%"></div>` : A.weeks ? `<div class="dia" style="left:${A.x(A.wks)}%" data-tip="After the last phase, once it is dated"></div>` : '<div class="undated" style="background:var(--bg);z-index:1">No date yet</div>'}</div>
      <span class="ct" style="display:flex;gap:2px;justify-content:flex-end;align-items:center"><button type="button" class="ms-act" data-act="reach" data-m="${m.id}" data-k="reach-${m.id}" ${blameAt('milestone', m.id, 'achieved')}>${m.achieved ? 'Undo' : 'Reach'}</button><button type="button" class="rmx" data-act="rmms" data-m="${m.id}" aria-label="Remove ${esc(m.name)}">${ic('x', 14, 2)}</button></span></div>
      ${!st.shot && st.msOpen.has(m.id) ? `<div class="dls"><div class="pedit"><label>Name<input class="w-name" data-mf="name" data-m="${m.id}" data-k="mf-name-${m.id}" data-was="${esc(m.name)}" value="${esc(m.name)}" ${blameAt('milestone', m.id, 'name')}></label><label>Target<button type="button" class="ffb" data-act="pkmsdate" data-m="${m.id}" data-k="pkmsdate-${m.id}" ${blameAt('milestone', m.id, 'target_date')}><span class="v">${tg ? fmtY(tg) : 'No date'}</span>${ic('sprint', 15)}</button></label>${committed(p) && tg ? '<button type="button" class="qbtn" aria-label="About moving the target" data-tip="Committed: changing the target asks why, with a cause.">?</button>' : ''}</div></div>` : ''}`; }).join('');
  const deps = plan.dependencies || [], waits = deps.filter(x => x.successor_project_id === p.id), blocks = deps.filter(x => x.predecessor_project_id === p.id);
  const chip = (x, other, verb) => { const o = projectById(other) || {id: other, name: verb === 'Waits on' ? x.predecessor_name : x.successor_name}; return `<span class="lchip"><span>${verb}</span><a class="chip" href="#/project/${o.id}">${o.derived_stage ? pie(o, 14) : ''}${esc(o.name)}</a><button type="button" class="rmx unlink" data-act="unlink" data-dep="${x.id}" data-k="unlink-${x.id}" aria-label="Unlink ${esc(o.name)}" data-tip="Unlink">${ic('x', 13, 2)}</button></span>`; };
  const warns = plan.warnings || [];
  const isDone = stg === 'done', finished = isDone && p.end_kind === 'finished', closed = isDone && p.end_kind === 'closed';
  const lastMs = mss.filter(m => m.achieved).sort((a, b) => (a.achieved_on || a.target_date) < (b.achieved_on || b.target_date) ? 1 : -1)[0];
  const finRow = isDone && !closed && lastMs && lastMs.achieved_on ? `${fmtY(d(lastMs.achieved_on))} ${lastMs.baseline_target ? vsPromise(lastMs.variance && lastMs.variance.late, d(lastMs.baseline_target), d(lastMs.achieved_on)) : ''}` : '';
  const stTag = closed ? '<span class="tag warn">Done · Closed, not finished</span>' : `<span class="tag ${TAG[stg] || 'plain'}">${esc(doneLabel(p))}${st.shot ? '' : ' · why?'}</span>`;
  const sp = A.weeks ? null : [A.s, A.e];
  const nUndated = phs.filter(q => !q.start_date).length;
  const bare = !!p.live_on && !phs.length && !mss.length, settled = isLive(p) && !st.shot && (isDone || bare), side = plan.live || {log: [], came_up: {items: []}, enhanced_by: []};
  const now = p.live_on && !st.shot ? logSection(p, side) + cameSection(p, side) : '', bigger = st.shot ? '' : enhSection(p, side), openB = st.built.has(p.id);
  const head = settled ? `<div class="crumb"><span>Live</span><span>/</span><span>${esc(p.track || 'No track')}</span></div>` : '';
  const lvHead = settled ? `<p class="lvhead"><button type="button" class="statusbtn" data-act="livemenu" data-k="livemenu-top" aria-haspopup="menu"><span class="tag ok">Live since ${fmtY(d(p.live_on))}</span></button>${bare ? '' : `<span class="tag plain">${esc(doneLabel(p))}</span>`}<button type="button" class="propbtn" data-act="pkowner" data-k="pkowner-top">${p.owner ? `${who(p.owner)} answers for it` : '<span style="color:var(--late);font-weight:600">No owner</span>'}${ic('chev', 13, 2)}</button></p>${finished && p.end_note ? `<p class="lede">Delivered: ${esc(p.end_note)}</p>` : ''}` : '';
  /* Everything it was planned with is one press away and works as it did: nothing moved, nothing left. */
  const builtHead = `<section class="sec"><div class="sec-h"><button type="button" class="foldh" data-act="built" data-k="built" aria-expanded="${openB}">${ic('chev', 16, 2)}<h2>${bare ? 'Details' : 'How it was built'}</h2></button><span class="aside">${bare ? 'its track, its goal, and a plan if it ever gets one' : 'its goal, phases, checkpoints, dates and wins, as you left them'}</span></div></section>`;
  const inUse = isLive(p) ? `<button type="button" class="propbtn" data-act="livemenu" data-k="livemenu" aria-haspopup="menu" ${blameAt('project', p.id, 'live_on')}>${liveDot}Since ${fmtY(d(p.live_on))}${ic('chev', 13, 2)}</button>`
    : p.live_on ? `<button type="button" class="propbtn" data-act="livemenu" data-k="livemenu" aria-haspopup="menu" ${blameAt('project', p.id, 'retired_on')}>Stopped ${fmtY(d(p.retired_on))}${ic('chev', 13, 2)}</button>`
    : `<button type="button" class="propbtn" data-act="golive" data-k="golive" data-tip="People are using it: it gets a place under Live, with a log. The plan stays as it is."><span style="color:var(--faint)">Not live yet</span>${ic('chev', 13, 2)}</button>`;
  const enh = side.enhances, showEnh = enh || p.kind === 'enhancement';
  return `<div class="pgrid"><div class="page ${st.shot ? 'shot' : ''}">
    ${head || `<div class="crumb"><a href="#/plan">Plan${stg === 'idea' ? ' · Ideas' : ''}</a><span>/</span><span>${esc(p.track || 'No track')}</span></div>`}
    <h1 class="title" contenteditable="true" spellcheck="false" data-pname="${p.id}" data-k="p-name" data-was="${esc(p.name)}" aria-label="Project name" role="textbox" ${blameAt('project', p.id, 'name')}>${esc(p.name)}</h1>
    ${settled ? lvHead + now + bigger + builtHead : ''}
    ${settled && !openB ? '' : `<div class="${settled ? 'built' : ''}">
    <dl class="props">
      <div class="prop"><dt>Status</dt><dd>${bare && !isDone ? `<span class="tag ${isLive(p) ? 'ok' : 'plain'}">${isLive(p) ? 'Live' : 'No longer in use'}</span>` : `<button type="button" class="statusbtn" data-act="ladder" data-k="ladder" aria-label="Why ${esc(doneLabel(p))}" ${blameAt('project', p.id, 'stage')}>${stTag}</button>`}</dd></div>
      <div class="prop"><dt>Owner</dt><dd><button type="button" class="propbtn" data-act="pkowner" data-k="pkowner" ${blameAt('project', p.id, 'owner')}>${p.owner ? who(p.owner) : '<span style="color:var(--late);font-weight:600">No owner</span>'}${ic('chev', 13, 2)}</button></dd></div>
      <div class="prop"><dt>Track</dt><dd><button type="button" class="propbtn" data-act="pktrack" data-k="pktrack" ${blameAt('project', p.id, 'track')}>${p.track ? `<i class="tdot" style="background:var(--i${tk(p)})"></i>${esc(p.track)}` : '<span style="color:var(--faint)">No track</span>'}${ic('chev', 13, 2)}</button></dd></div>
      <div class="prop"><dt>Kind</dt><dd><button type="button" class="propbtn" data-act="pkkind" data-k="pkkind" ${blameAt('project', p.id, 'kind')}>${p.kind ? esc(p.kind) : '<span style="color:var(--faint)">Empty</span>'}${ic('chev', 13, 2)}</button></dd></div>
      <div class="prop"><dt>Dates</dt><dd>${sp ? `<button type="button" class="propbtn" data-act="pkdates" data-k="pkdates" data-tip="Pick a new start. You choose which dates move with it.">${fmt(sp[0])} → ${fmtY(add(sp[1], -1))}${ic('chev', 13, 2)}</button>` : `<span style="color:var(--faint)" data-tip="Give a phase a start, or lay out the undated ones">${A.weeks ? `${wks} weeks, not dated yet` : 'Not dated yet'}</span>`}</dd></div>
      <div class="prop"><dt>Tier</dt><dd><button type="button" class="propbtn" data-act="pktier" data-k="pktier" ${blameAt('project', p.id, 'tier')}>${p.tier ? 'Tier ' + p.tier : 'Unranked'}${ic('chev', 13, 2)}</button></dd></div>
      <div class="prop"><dt>Effort</dt><dd>${+wks.toFixed(1)} weeks · ${pts} pts</dd></div>
      <div class="prop"><dt>Progress</dt><dd style="display:flex;gap:8px;align-items:center">${pie(p, 16)}${pct(p)}%</dd></div>
      ${finRow ? `<div class="prop"><dt>Finished</dt><dd style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${finRow}</dd></div>` : ''}
      ${st.shot || stg === 'idea' ? '' : `<div class="prop"><dt>Dates moved</dt><dd>${slipBtn(p, plan)}</dd></div>`}
      ${st.shot ? '' : `<div class="prop"><dt>In use</dt><dd>${inUse}</dd></div>`}
      ${showEnh && !st.shot ? `<div class="prop"><dt>Enhances</dt><dd>${enh ? `<a class="chip" href="#/project/${enh.id}">${enh.live ? liveDot : ''}${esc(enh.name)}</a>` : ''}<button type="button" class="propbtn" data-act="pkenh" data-k="pkenh" aria-label="Which project it enhances" ${blameAt('project', p.id, 'enhances')}>${enh ? '' : '<span style="color:var(--faint)">Pick a project</span>'}${ic('chev', 13, 2)}</button></dd></div>` : ''}
    </dl>
    ${stg === 'ready' && !st.shot ? `<div class="promo finish">${ic('check', 20, 2)}<span style="flex:1;min-width:240px"><b>Every checkpoint is reached.</b> Confirm the work is done, then mark it finished with a line on what was delivered.</span><button type="button" class="btn" data-act="finish" data-k="finish">Mark finished</button></div>` : ''}
    ${finished ? `<div class="finban">${ic('check', 20, 2)}<span><b>Finished</b><small>${esc(p.end_note || '')}</small></span></div>` : ''}
    ${closed ? `<div class="closedban">${ic('flag', 20)}<span><b>Closed without finishing${p.end_cause ? ' · ' + esc(p.end_cause) : ''}</b><small>${p.end_note ? `“${esc(p.end_note)}”` : ''}</small></span></div>` : ''}
    ${goalView(p)}
    ${warns.length && !st.shot ? `<details class="attn"><summary>${ic('warn', 18)}${plural(warns.length, 'thing')} to look at<span class="chev">${ic('chev', 16)}</span></summary><ul>${warns.map(w => `<li><code>${esc(w.rule)}</code>${esc(w.message)}</li>`).join('')}</ul></details>` : ''}
    ${stg === 'idea' ? `<div class="promo">${ic('idea', 20)}<span style="flex:1;min-width:240px"><b>This is still an idea.</b> Dates move freely until it is promoted; from then on, a moved date asks why.</span><button type="button" class="btn" data-act="promote" data-k="promote" ${mss.length ? '' : 'disabled aria-disabled="true" data-tip="Add a checkpoint first"'}>Promote to the roadmap</button></div>` : ''}
    <section class="sec"><div class="sec-h"><h2>Plan</h2><button type="button" class="qbtn" data-act="anatomy" aria-label="How to read the plan" data-tip="Blue planned, green in progress, grey done. A red outline is late; the stripes are the days over.">?</button><span class="aside">${A.weeks ? 'In weeks, one after another, until a phase is dated' : `${mss.filter(m => m.achieved).length} of ${plural(mss.length, 'checkpoint')} reached`}</span>
      ${nUndated && !st.shot ? `<button type="button" class="ghost" data-act="layout" data-k="layout" style="margin-left:auto;color:var(--accent)">Lay out ${nUndated} undated</button>` : ''}<div class="tools"><button type="button" class="ghost" data-act="addphase" data-k="addphase">${ic('plus', 16)}Phase</button><button type="button" class="ghost" data-act="addms" data-k="addms">${ic('plus', 16)}Checkpoint</button><button type="button" class="ghost" data-act="pmenu" data-k="pmenu" aria-label="More">${ic('more', 18)}</button></div></div>
      <div class="scroll"><div class="plan" style="min-width:560px">
        <div class="p-axis"><span></span><span></span><div class="lane">${A.axis}</div><span></span></div>
        <div data-list="phase:${p.id}">${ph}</div><div data-list="milestone:${p.id}">${ms}</div>
      </div></div>
      ${st.shot ? '' : `<button type="button" class="addline" data-act="addpc" data-k="addpc">${ic('plus', 16)}Add a phase or checkpoint</button>`}
    </section>
    <section class="sec"><div class="sec-h"><h2>Linked work</h2></div>
      <div class="links">${waits.map(x => chip(x, x.predecessor_project_id, 'Waits on')).join('')}${blocks.map(x => chip(x, x.successor_project_id, 'Blocks')).join('')}
      ${!waits.length && !blocks.length ? '<span>Nothing linked.</span>' : ''}${st.shot ? '' : `<button type="button" class="ghost" data-act="link" data-k="link">${ic('plus', 16)}Link</button>`}</div></section>
    ${settled ? '' : now + bigger}
    ${st.shot ? '' : wnSection(p)}</div>`}
  </div>${st.shot ? '' : `<aside class="pnotes" aria-label="Notes">${notesBox(p)}</aside>`}</div>${st.shot ? '<button type="button" class="btn soft shotexit" data-act="shot">Exit screenshot mode</button>' : ''}`;
}

/* ---------- a live project: what was learned, what came up, what is planned for it (amendment 24) ---------- */
const LOG_MAX = 300, CAME_FIRST = 8;
const hostOf = u => { try { return new URL(u).hostname; } catch (e) { return u; } };
const logSection = (p, side) => `<section class="sec" data-k="log-sec"><div class="sec-h"><h2>Log</h2><button type="button" class="qbtn" aria-label="About the log" data-tip="What is worth remembering about it, a line at a time. Something to act on goes in a sprint or the issue tracker.">?</button><span class="aside">worth remembering, not to do</span></div>
  ${isLive(p) ? `<label class="idea-chip new logadd">${ic('plus', 15)}<input id="new-log" data-k="new-log" maxlength="${LOG_MAX}" placeholder="What did you learn? One line, then Enter" aria-label="A line for the log"></label>` : ''}
  ${side.log.map(z => `<div class="logrow" data-row="live_note:${z.id}"><span class="day">${fmtY(d(z.noted_on))}</span><div><button type="button" class="logtext" data-act="logedit" data-id="${z.id}" data-k="log-${z.id}" ${blameAt('live_note', z.id, 'text')}>${esc(z.text)}</button>${z.link ? `<a class="linkb" href="${esc(z.link)}" target="_blank" rel="noopener noreferrer">${esc(hostOf(z.link))} ↗</a>` : ''}</div><button type="button" class="rmx" data-act="logrm" data-id="${z.id}" aria-label="Remove this line">${ic('x', 14, 2)}</button></div>`).join('')}</section>`;
function cameSection(p, side) {
  const came = side.came_up, all = st.cameAll.has(p.id), rows = all ? came.items : came.items.slice(0, CAME_FIRST), more = came.items.length - rows.length;
  const sums = came.count ? [plural(came.count, 'item'), came.hours && hoursText(came.hours), came.untimed && `${came.untimed} with no time it can read`].filter(Boolean).join(' · ') : '';
  return `<section class="sec" data-k="came-sec"><div class="sec-h"><h2>What came up</h2><button type="button" class="qbtn" aria-label="About what came up" data-tip="Sprint rows that name this project, read from the sprint files each time. Change one in its sprint.">?</button><span class="aside">${sums}</span></div>
    ${came.count ? `<div class="scroll"><table class="spt came"><thead><tr><th>Date</th><th>What</th><th>Who</th><th>Time</th><th>Sprint</th></tr></thead><tbody>${rows.map(r => `<tr><td class="day">${r.day ? fmtY(d(r.day)) : esc(r.date) || '–'}</td><td>${esc(plainText(r.task)) || '<span class="muted">No name</span>'}${r.purpose || r.remarks ? `<small>${esc([r.purpose, r.remarks].filter(Boolean).map(inLines).join(' · '))}</small>` : ''}</td><td>${esc(r.pic) || '–'}</td><td>${esc(r.time) || '–'}</td><td><a class="linkb" href="#/sprint/${r.sprint}">Sprint ${r.sprint}</a></td></tr>`).join('')}</tbody></table></div>${more ? `<button type="button" class="linkb" data-act="cameall" data-k="cameall">${more} more</button>` : ''}`
      : '<p class="muted small2">Nothing yet. On the Sprint page, press the tag in front of a task and pick this project.</p>'}</section>`;
}
function enhSection(p, side) {
  if (!p.live_on && !side.enhanced_by.length) return '';
  return `<section class="sec" data-k="enh-sec"><div class="sec-h"><h2>Enhancements</h2><span class="aside">bigger work, each its own project</span></div>
    ${side.enhanced_by.map(z => { const o = projectById(z.id); return `<div class="enhrow"><a class="linkb" href="#/project/${z.id}">${esc(z.name)}</a>${o ? `<span class="tag ${TAG[stageOf(o)] || 'plain'}">${esc(doneLabel(o))}</span>` : ''}</div>`; }).join('')}
    <button type="button" class="addline" data-act="planenh" data-k="planenh">${ic('plus', 16)}Plan an enhancement</button></section>`;
}
/* One write for the switch. Two people pressing it is a 409, like any other field. */
async function setLive(p, body, msg) {
  const path = `/api/projects/${p.id}`, old = {live_on: p.live_on || '', retired_on: p.retired_on || ''};
  const now = await api(path, {method: 'PUT', body: {...body, expect: old}});
  toast(msg, () => api(path, {method: 'PUT', body: {...old, expect: {live_on: now.live_on, retired_on: now.retired_on}}})); refresh();
}
function goLive() {
  const p = S.plan.project;
  form({title: p.live_on ? 'Since when is it live?' : `${esc(p.name)} is live`, sub: 'People are using it. It gets a place under Live, with a log. Its plan, its history and its wins stay as they are.', ok: p.live_on ? 'Save' : 'It is live',
    fields: [{k: 'day', label: 'Live since', type: 'date', req: 1, full: 1, value: p.live_on || (stageOf(p) === 'done' && p.end_on) || iso(TODAY)}],
    onOk: async v => { await setLive(p, {live_on: v.day}, `${p.name} is live since ${fmtY(d(v.day))}.`); }});
}
function retire() {
  const p = S.plan.project;
  form({title: `${esc(p.name)} is no longer in use`, sub: 'It leaves Live. Its log, its plan and its history stay on its page.', ok: 'No longer in use',
    fields: [{k: 'day', label: 'Stopped on', type: 'date', req: 1, full: 1, value: p.retired_on || iso(TODAY)}],
    onOk: async v => { if (v.day < p.live_on) return `It went live on ${fmtY(d(p.live_on))}, after that day.`; await setLive(p, {retired_on: v.day}, `${p.name} is no longer in use.`); }});
}
function liveMenu(btn) {
  menu(btn, isLive(S.plan.project) ? [['Change the day…', 'golive'], ['No longer in use…', 'retire'], '-', ['It was never live', 'unlive']]
    : [['It is in use again', 'relive'], ['Change the day it stopped…', 'retire']]);
}
function editLog(id) {
  const z = S.plan.live.log.find(x => x.id === id); if (!z) return;
  form({title: 'Change this line', fields: [{k: 'text', label: 'What did you learn?', type: 'textarea', full: 1, req: 1, value: z.text, max: LOG_MAX}, {k: 'noted_on', label: 'Day', type: 'date', req: 1, value: z.noted_on}, {k: 'link', label: 'Link', full: 1, value: z.link, ph: 'https://… the message, the page'}],
    onOk: async v => { const changed = Object.fromEntries(['text', 'noted_on', 'link'].filter(k => v[k].trim() !== z[k]).map(k => [k, v[k].trim()])), keys = Object.keys(changed); if (!keys.length) return;
      const now = await api(`/api/log/${id}`, {method: 'PUT', body: {...changed, expect: Object.fromEntries(keys.map(k => [k, z[k]]))}});
      toast('Line saved.', () => api(`/api/log/${id}`, {method: 'PUT', body: {...Object.fromEntries(keys.map(k => [k, z[k]])), expect: Object.fromEntries(keys.map(k => [k, now[k]]))}})); refresh(); }});
}
function pickEnhanced(btn) {
  const p = S.plan.project, cur = p.enhances || '';
  pick(btn, {opts: [{v: '', label: 'No project'}, ...S.projects.filter(o => o.id !== p.id).sort((a, b) => isLive(b) - isLive(a) || a.name.localeCompare(b.name)).map(o => ({v: o.id, label: o.name, html: `<span class="pko">${isLive(o) ? liveDot : pie(o, 14)}<span class="pkn">${esc(o.name)}</span><span class="pkd">${isLive(o) ? 'live' : ''}</span></span>`}))], cur, ph: 'Which project does it enhance?',
    onPick: v => { if (String(v) !== String(cur)) writeField('project', p.id, 'enhances', v || null, cur || null, {msg: v ? `${p.name} enhances ${projectById(v).name}.` : 'Not connected any more.'}); }});
}

/* ---------- a moved date: the item, the later dates if wanted, then why ----------
 * Nothing moves by itself (NN 1): the dialog lists every date it would write,
 * and nothing is written until Move. On a committed project a move asks for a
 * cause and a sentence (amendments 15, 17), once, for all of it. `Put it back`
 * writes nothing.
 *
 * spec: {p, kind:'phase'|'milestone'|'project', row, field, value, old, from, to, name, slip}
 *   from/to are the dates that move (a phase's end, a checkpoint's target, a project's start). */
async function moveFlow(spec) {
  const {p, kind, row, field, value, old, from, to, name} = spec;
  const n = days(from, to), pid = p.id;
  if (!n && kind !== 'project') return writeField(kind, row.id, field, value, old, {msg: `${name} saved.`});
  const needWhy = committed(p) && (kind === 'project' || !!old);
  let later = [];
  try {
    const after = kind === 'phase' ? iso(spec.oldEnd || from) : kind === 'project' ? iso(from) : iso(from);
    const r = await api(`/api/projects/${pid}/shift?phase=${kind === 'phase' ? row.id : 0}&after=${after}&days=${n}`);
    later = (r.move || []).filter(x => !(kind === 'milestone' && x.kind === 'milestone' && x.id === row.id));
  } catch (e) {}
  if (kind === 'project') {
    if (!later.length) { toast('No open dated phase or checkpoint to move.'); return; }
  } else if (!needWhy && !later.length) {
    return writeField(kind, row.id, field, value, old, {msg: `${name} moved to ${fmt(d(kind === 'phase' ? iso(to) : value))}.`});
  }
  const on = new Set(kind === 'project' ? later.map((_, i) => i) : []);
  let cause = '';
  const v = S.versions[pid], prior = v ? v.counted.filter(m => m.ent === kind && m.id === (row && row.id)) : [];
  const since = (spec.slip || 0) + n;
  let pf = S.portfolio;
  if (!pf) { try { pf = S.portfolio = await api('/api/portfolio'); } catch (e) { pf = {projects: [], phases: [], milestones: []}; } }
  const plan = S.plan && S.plan.project.id === pid ? S.plan : null;
  const knock = () => {
    const out = []; if (n <= 0) return out;
    const carried = new Set(later.filter((_, i) => on.has(i)).map(x => x.kind + x.id));
    const phs = plan ? plan.phases : pf.phases.filter(q => q.project_id === pid), mss = plan ? plan.milestones : pf.milestones.filter(m => m.project_id === pid);
    if (kind !== 'project') {
      phs.forEach(q => { if ((kind === 'phase' && q.id === row.id) || carried.has('phase' + q.id) || !q.start_date || q.status === 'done') return; const s0 = d(q.start_date); if (s0 >= from && s0 < to) out.push([`${q.name} starts ${fmt(s0)}`, 'now before this ends: the two overlap']); });
      mss.forEach(m => { if ((kind === 'milestone' && m.id === row.id) || carried.has('milestone' + m.id) || !m.target_date || m.achieved) return; const t = d(m.target_date); if (t >= from && t < to) out.push([`${m.name} is due ${fmt(t)}`, 'now falls before this ends']); });
    }
    const deps = plan ? plan.dependencies : pf.dependencies || [];
    const end = kind === 'project' ? add(d((pf.projects.find(x => x.id === pid) || {}).span_end || iso(to)), n) : to;
    deps.filter(x => x.predecessor_project_id === pid).forEach(x => { const o = pf.projects.find(z => z.id === x.successor_project_id) || projectById(x.successor_project_id); if (!o || !o.span_start) return; const s0 = d(o.span_start); if (s0 < end) out.push([`${o.name} waits on this and starts ${fmt(s0)}`, `owner ${ownerTxt(o)}`]); });
    return out;
  };
  const draw = () => {
    const ko = knock(), picked = later.filter((_, i) => on.has(i)), why = $('#why') ? $('#why').value : '';
    const count = (kind === 'project' ? 0 : 1) + picked.length;
    const would = cause && v ? v.counted.filter(m => m.cause === cause).length + 1 : 0;
    $('#layer').innerHTML = `<div class="veil" data-cancel></div><div class="rdlg wide2" role="dialog" aria-modal="true" aria-label="Move ${esc(name)}">
      <h2>${kind === 'project' ? `Move ${esc(p.name)}?` : needWhy ? `Why is ${esc(name)} moving?` : `Move ${esc(name)}?`}</h2>
      <p class="sub">${esc(kind === 'project' ? 'Its start' : name)} · ${fmt(from)} → ${fmt(to)} · ${sign(n)} days</p>
      ${kind !== 'project' ? `<div class="slipline"><span><b class="${n > 0 ? 'l' : ''}">${sign(n)} d</b>this move</span><span><b class="${since > 0 ? 'l' : ''}">${sign(since)} d</b>since first promised</span><span><b>${prior.length + 1}</b>${prior.length ? 'moves, this one included' : 'first move'}</span>${picked.length ? `<span><b>${picked.length}</b>later date${picked.length > 1 ? 's' : ''} carried along</span>` : ''}</div>` : ''}
      ${later.length ? `<div class="lbl">${kind === 'project' ? 'Every open date on the project' : `Dated after ${esc(name)}: move them too?`}</div>${later.map((x, i) => `<label class="chk rip"><input type="checkbox" data-rip="${i}" ${on.has(i) ? 'checked' : ''}><span>${esc(x.name)}<small>${x.kind === 'phase' ? 'Phase starts' : 'Checkpoint'} ${fmt(d(x.from))} → ${fmt(d(x.to))}</small></span></label>`).join('')}` : ''}
      <div class="lbl">What it knocks on</div>
      <div class="knock">${ko.length ? ko.map(([a, b]) => `<div class="kr"><span>${ic('warn', 16)}</span><span>${esc(a)}<small>${esc(b)}</small></span></div>`).join('') : '<p class="none">Nothing else on the plan is pushed by this.</p>'}</div>
      ${needWhy ? `<div class="lbl">Cause</div>${causeButtons(cause)}
      ${cause && would >= repeatThreshold() ? `<div class="repeat">${ic('warn', 17)}<span>This would be move <b>${would}</b> on ${esc(p.name)} for “${esc(cause)}”. The project is highlighted for the team so the cause gets solved, not only the date.</span></div>` : ''}
      <div class="lbl">In one sentence</div><textarea id="why" maxlength="500" placeholder="What happened, so the team can learn from it">${esc(why)}</textarea>` : ''}
      <p class="fine">Each date above is written only when you press Move.${needWhy ? ' Nothing is blocked and nobody approves this; it goes into the slip history with your name on the line.' : ''}</p>
      <div class="foot"><button type="button" class="ghost" data-cancel data-k="putback">Put it back</button><button type="button" class="btn" id="mv">Move ${plural(count, 'date')}</button></div></div>`;
    const ok = () => { const b = $('#mv'); b.disabled = !count || (needWhy && !(cause && $('#why').value.trim())); };
    $$('[data-rip]').forEach(c => c.onchange = () => { c.checked ? on.add(+c.dataset.rip) : on.delete(+c.dataset.rip); draw(); });
    if (needWhy) { $('#why').oninput = ok; wireCauses(c => { cause = c; draw(); }); }
    $$('#layer [data-cancel]').forEach(b => b.onclick = () => { close(); refresh(); });
    $('#mv').onclick = go;
    ok();
    (needWhy ? $('#why') : $('#mv')).focus();
  };
  const go = async () => {
    const why = needWhy ? $('#why').value.trim() : '', picked = later.filter((_, i) => on.has(i));
    close();
    const extra = needWhy ? {reason: why, cause} : {};
    try {
      if (kind !== 'project') await api(`/api/${kind === 'phase' ? 'phases' : 'milestones'}/${row.id}`, {method: 'PUT', body: {[field]: value, expect: {[field]: old}, ...extra}});
      let shifted = null;
      if (picked.length) shifted = await api(`/api/projects/${pid}/shift`, {method: 'POST', body: {days: n, items: picked.map(x => ({kind: x.kind, id: x.id, expect: x.from})), ...(kind === 'phase' && needWhy ? {follows: row.id} : {}), ...extra}});
      const what = kind === 'project' ? `${p.name} moved ${sign(n)} days` : `${name} moved${picked.length ? `, ${plural(picked.length, 'later date')} with it` : ''}`;
      toast(`${what}.${needWhy ? ' Recorded with its cause.' : ''}`, async () => {
        const back = needWhy ? {reason: `Undone straight after: ${why}`, cause} : {};
        if (picked.length) await api(`/api/projects/${pid}/shift`, {method: 'POST', body: {days: -n, items: picked.map(x => ({kind: x.kind, id: x.id, expect: x.to})), ...back}});
        if (kind !== 'project') await api(`/api/${kind === 'phase' ? 'phases' : 'milestones'}/${row.id}`, {method: 'PUT', body: {[field]: old, expect: {[field]: value}, ...back}});
      });
      void shifted;
    } catch (e) { fail(e); }
    refresh();
  };
  draw();
}
/* One field, one call, with Undo. `expect` guards text a person typed. */
/* A tick carries no expectation, here as in app.js: two people ticking one box agree. */
const TICKS = ['done', 'achieved'];
async function writeField(kind, id, field, value, old, {msg, undo = true, offer = null} = {}) {
  const path = `/api/${ENT_PATH[kind]}/${id}`, tick = TICKS.includes(field);
  try {
    const saved = await api(path, {method: 'PUT', body: {[field]: value, ...(tick ? {} : {expect: {[field]: old}})}});
    /* The server may tidy what it stores, so Undo expects what came back, not what was sent. */
    const now = saved && field in saved ? saved[field] : value;
    toast(msg || 'Saved.', undo ? () => api(path, {method: 'PUT', body: {[field]: old, ...(tick ? {} : {expect: {[field]: now}})}}) : null, '', offer);
  } catch (e) { fail(e); }
  refresh();
}

/* ---------- how a project ends (amendment 18) ---------- */
function finishDlg(p) {
  $('#layer').innerHTML = `<div class="veil" data-cancel></div><div class="rdlg" role="dialog" aria-modal="true" aria-label="Mark finished"><button class="x" data-cancel aria-label="Close">${ic('x', 18)}</button>
    <h2>Mark ${esc(p.name)} finished</h2><p class="sub">Every checkpoint is reached. Confirm the work is done.</p>
    <div class="lbl"><label for="endnote">What was delivered?</label></div>${counterHTML('endnote', NOTE_MAX, 'New usage report design; cleaned up code; can improve the dev work')}
    ${p.live_on ? '' : `<label class="livebox"><input type="checkbox" id="endlive"><span><b>It is live now</b><small>People are using it. It gets a place under Live and stays there, instead of going to Archive.</small></span></label>`}
    <p class="err" id="enderr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" data-cancel>Cancel</button><button type="button" class="btn" id="endok" disabled>Finish</button></div></div>`;
  const ok = $('#endok');
  wireCounter('endnote', NOTE_MAX, v => { ok.disabled = !v.trim(); });
  $$('#layer [data-cancel]').forEach(b => b.onclick = close);
  $('#endnote').focus();
  ok.onclick = () => { const live = $('#endlive') && $('#endlive').checked;
    endWrite(p, {stage: 'done', end_kind: 'finished', end_note: $('#endnote').value.trim(), ...(live ? {live_on: iso(TODAY)} : {})}, `${p.name} finished${live ? ', and live' : ''}.`); };
}
function closeDlg(p) {
  let cause = '';
  $('#layer').innerHTML = `<div class="veil" data-cancel></div><div class="rdlg" role="dialog" aria-modal="true" aria-label="Close without finishing"><button class="x" data-cancel aria-label="Close">${ic('x', 18)}</button>
    <h2>Close ${esc(p.name)} without finishing?</h2><p class="sub">It reads “Closed, not finished”, so it is never counted as delivered.</p>
    <div class="lbl">Cause</div>${causeButtons('')}
    <div class="lbl"><label for="endnote">In one sentence</label></div>${counterHTML('endnote', NOTE_MAX, 'Why it stops here')}
    <p class="err" id="enderr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" data-cancel>Cancel</button><button type="button" class="btn" id="endok" style="background:var(--late)" disabled>Close project</button></div></div>`;
  const ok = $('#endok'), upd = () => { ok.disabled = !(cause && $('#endnote').value.trim()); };
  wireCounter('endnote', NOTE_MAX, upd); wireCauses(c => { cause = c; upd(); });
  $$('#layer [data-cancel]').forEach(b => b.onclick = close);
  $('#endnote').focus();
  ok.onclick = () => endWrite(p, {stage: 'done', end_kind: 'closed', end_cause: cause, end_note: $('#endnote').value.trim()}, `${p.name} closed, not finished.`);
}
async function endWrite(p, body, msg) {
  const ok = $('#endok'); ok.disabled = true;
  try {
    const was = p.stage;
    const r = await api(`/api/projects/${p.id}`, {method: 'PUT', body});
    /* A server without amendment 18 would take the stage and drop the rest: put it back, say so. */
    if (r && typeof r === 'object' && !('end_kind' in r)) {
      await api(`/api/projects/${p.id}`, {method: 'PUT', body: {stage: was}});
      $('#enderr').textContent = 'This server does not record how a project ends yet, so nothing was changed.'; ok.disabled = false; refresh(); return;
    }
    close();
    toast(msg, () => api(`/api/projects/${p.id}`, {method: 'PUT', body: {stage: was, end_kind: '', ...(body.live_on ? {live_on: ''} : {})}}));
    refresh();
  } catch (e) {
    const det = e.detail || {};
    $('#enderr').textContent = det.code === 'needs_end_note' ? det.message : e.message;
    ok.disabled = false;
  }
}

/* ---------- slip history, with the reasoned baseline reset inside it (P15, P32) ---------- */
function slipsPop() {
  const plan = S.plan, p = plan.project, v = S.versions[p.id] || {moves: [], counted: []}, rp = repeatOf(p.id);
  const items = [...plan.phases.filter(q => q.baseline_end && q.end_date).map(q => ({name: q.name, kind: 'Phase end', first: d(q.baseline_end), now: add(phaseEnd(q), -1), slip: (q.variance && q.variance.slip) || 0, ent: 'phase', id: q.id})),
    ...plan.milestones.filter(m => m.baseline_target && m.target_date).map(m => ({name: m.name, kind: 'Checkpoint', first: d(m.baseline_target), now: d(m.target_date), slip: (m.variance && m.variance.slip) || 0, ent: 'milestone', id: m.id}))].filter(i => i.slip || v.moves.some(m => m.ent === i.ent && m.id === i.id));
  let body = '';
  if (items.length) {
    const lo = add(items.map(i => i.first < i.now ? i.first : i.now).reduce((a, b) => a < b ? a : b), -7), hi = add(items.map(i => i.first > i.now ? i.first : i.now).reduce((a, b) => a > b ? a : b), 7), N = Math.max(1, days(lo, hi)), x = t => days(lo, t) / N * 100;
    const ticks = []; for (let t = new Date(lo.getFullYear(), lo.getMonth() + 1, 1); t < hi; t = new Date(t.getFullYear(), t.getMonth() + 1, 1)) ticks.push(t);
    const total = items.reduce((a, i) => a + Math.max(0, i.slip), 0), top = causeCount(v.counted)[0];
    body = `<div class="slipsum"><span><b>${v.counted.length}</b>moves</span><span><b class="l">+${total} d</b>across ${plural(items.length, 'deadline')}</span><span><b>${top ? esc(top[0]) : '—'}</b>${top ? `most common cause · ${top[1]}×` : 'no cause recorded'}</span></div>
      <div class="saxis">${ticks.map(t => `<span style="left:${x(t)}%">${MON[t.getMonth()]}</span>`).join('')}</div>
      ${items.map(i => { const own = v.moves.filter(m => m.ent === i.ent && m.id === i.id); let t = i.first; const pts = [t]; own.forEach(m => { t = add(t, m.days); pts.push(t); }); if (iso(pts[pts.length - 1]) !== iso(i.now)) pts.push(i.now);
        return `<div class="srow"><span class="nm">${esc(i.name)}<small>${i.kind} · promised ${fmt(i.first)}</small></span><div class="ln" role="img" aria-label="${esc(i.name)}: promised ${fmt(i.first)}, now ${fmt(i.now)}"><div class="rail" style="left:${Math.min(x(i.first), x(i.now))}%;width:${Math.abs(x(i.now) - x(i.first))}%"></div>${pts.map((t2, k) => `<span class="pt ${k === 0 ? 'first' : k === pts.length - 1 ? 'now' : ''}" style="left:${x(t2)}%" data-tip="${k === 0 ? 'Promised' : 'Moved to'} ${fmt(t2)}${k && own[k - 1] ? ' · ' + esc(own[k - 1].cause || 'no cause recorded') : ''}"></span>`).join('')}</div><span class="d">${sign(i.slip)} d</span></div>`; }).join('')}
      <p style="color:var(--faint);font-size:12.5px;margin:6px 0 14px">Dashed ring: first promise. Filled: the date now. Point at a dot for its cause.</p>`;
  }
  const list = v.moves.slice().reverse().map(m => `<div class="mv"><span class="when">${fmt(new Date(m.at))}</span><span><b style="font-weight:550">${esc(m.item)}</b> moved <span class="mvd">${sign(m.days)} d</span><br><q>${esc(m.reason)}</q><span class="meta"><span class="tag ${rp && rp.cause === m.cause ? 'late' : 'plain'}">${esc(m.cause || 'no cause recorded')}</span>${m.who ? who(m.who) : ''}${v.reset && m.at <= v.reset ? '<span class="tag plain">before the reset</span>' : ''}</span></span></div>`).join('');
  $('#layer').innerHTML = `<div class="veil" data-close></div><div class="rdlg wide" role="dialog" aria-modal="true" aria-label="Slip history"><button class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>${esc(p.name)}: dates moved</h2><p class="sub">Every moved deadline since it was committed, with who, cause and why.</p>
    ${rp ? `<div class="banner">${ic('flag', 22)}<span><b>Keeps slipping for the same reason: “${esc(rp.cause)}”, ${rp.n} times</b><small>Worth one action on the cause at the next sprint review, not just a new date.</small></span><span></span></div>` : ''}
    <section style="margin-top:22px">${body || '<p class="none" style="color:var(--faint)">No date has moved since it was promised.</p>'}${list}</section>
    ${committed(p) ? `<div class="resetbox"><button type="button" class="ghost" data-act="rebaseline" data-k="rebaseline">${ic('flag', 15)}Reset the first promise…</button><span class="muted small2">Every phase and checkpoint takes its date now as its promise. Needs a reason.</span></div>` : ''}</div>`;
  $('#layer .x').focus();
}
function rebaselineDlg(p) {
  let cause = '';
  $('#layer').innerHTML = `<div class="veil" data-cancel></div><div class="rdlg" role="dialog" aria-modal="true" aria-label="Reset the first promise"><button class="x" data-cancel aria-label="Close">${ic('x', 18)}</button>
    <h2>Reset the first promise?</h2><p class="sub">${esc(p.name)} · every phase and checkpoint takes its current date as what was promised. The moves stay on record; the repeat count starts again.</p>
    <div class="lbl">Cause</div>${causeButtons('')}
    <div class="lbl"><label for="why">In one sentence</label></div><textarea id="why" maxlength="500" placeholder="The agreed replan, and who agreed it"></textarea>
    <p class="err" id="enderr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" data-cancel>Cancel</button><button type="button" class="btn" id="endok" disabled>Reset the promise</button></div></div>`;
  const ok = $('#endok'), upd = () => { ok.disabled = !(cause && $('#why').value.trim()); };
  $('#why').oninput = upd; wireCauses(c => { cause = c; upd(); });
  $$('#layer [data-cancel]').forEach(b => b.onclick = close);
  $('#why').focus();
  ok.onclick = async () => { ok.disabled = true;
    try { await api(`/api/projects/${p.id}/baseline`, {method: 'POST', body: {reason: $('#why').value.trim(), cause}}); close(); toast('The first promise now reads as the plan does.'); refresh(); }
    catch (e) { $('#enderr').textContent = e.message; ok.disabled = false; } };
}

/* ---------- Plan: filters (decision 8), in the link (L6) ---------- */
const FSTAT = [['planning', 'Planning'], ['planned', 'Planned'], ['dated', 'Dated'], ['active', 'Active'], ['overdue', 'Overdue'], ['ready', 'Ready'], ['done', 'Done'], ['idea', 'Idea']];
const KINDS = ['research', 'new', 'enhancement', 'feature', 'fix', 'migration'];
const DEFAULT_STATUS = ['dated', 'active', 'overdue', 'ready'];
const fval = (g, p) => g === 'track' ? (rootTrack(p) || '') : g === 'status' ? stageOf(p) : g === 'tier' ? String(p.tier || 0) : p.kind || '';
const owns = (p, h) => !!h && String(p.owner || '').toLowerCase() === h.toLowerCase();
const worksOn = (p, h) => !!h && !!(S.personRows[h.toLowerCase()] || new Set()).has(p.id);
function passF(p, ign) {
  const f = st.f;
  if (planless(p)) return false;
  for (const g of ['track', 'status', 'tier', 'kind']) if (g !== ign && f[g].size && !f[g].has(fval(g, p))) return false;
  if (ign !== 'person' && f.person && !(owns(p, f.person) || worksOn(p, f.person))) return false;
  return true;
}
/* The chips count what the current view would show. There is no per-person count anywhere. */
const fcount = (g, v) => S.projects.filter(p => passF(p, g) && fval(g, p) === v).length;
const fchip = (g, v, l, dot = '') => `<button type="button" class="fchip" data-fc="${g}|${esc(v)}" data-k="fc-${g}-${esc(v)}" aria-pressed="${st.f[g].has(v)}">${dot}${esc(l)}<span class="c">${fcount(g, v)}</span></button>`;
function fqs() {
  const f = st.f, q = [];
  if (st.pmode !== 'time') q.push('view=' + st.pmode);
  if (st.win !== 'quarter') q.push('win=' + st.win);
  if (st.off) q.push('off=' + st.off);
  ['track', 'tier', 'kind'].forEach(g => f[g].size && q.push(g + '=' + [...f[g]].map(encodeURIComponent).join(',')));
  const sd = [...f.status].sort().join(','), dd = DEFAULT_STATUS.slice().sort().join(',');
  if (sd !== dd) q.push('status=' + (f.status.size ? [...f.status].map(encodeURIComponent).join(',') : '-'));
  if (f.person) q.push('person=' + encodeURIComponent(f.person));
  return q.join('&');
}
function fload(qs) {
  const f = st.f = {track: new Set(), status: new Set(DEFAULT_STATUS), tier: new Set(), kind: new Set(), person: ''};
  st.pmode = 'time'; st.win = 'quarter'; st.off = 0;
  new URLSearchParams(qs || '').forEach((v, k) => {
    if (k === 'person') f.person = v.replace(/^@/, '');
    else if (k === 'view' && ['time', 'board', 'map'].includes(v)) st.pmode = v;
    else if (k === 'win' && ['quarter', 'half', 'year'].includes(v)) st.win = v;
    else if (k === 'off') st.off = +v || 0;
    else if (f[k]) f[k] = new Set(v === '-' ? [] : v.split(',').map(decodeURIComponent));
  });
}
function setPlanHash(replace = true) { const h = '#/plan' + (fqs() ? '?' + fqs() : ''); if (location.hash !== h) { if (replace) history.replaceState(null, '', h); else history.pushState(null, '', h); } }
/* One Filter button, opened in place. What is on shows beside it with the panel
   shut, so nobody has to open it to learn why a project is missing. */
function fbar() {
  const f = st.f, L = (g, v) => g === 'track' ? v || 'No track' : g === 'tier' ? v === '0' ? 'Unranked' : 'Tier ' + v : v || 'No kind';
  const on = ['track', 'tier', 'kind'].flatMap(g => [...f[g]].map(v => [g, v, L(g, v)]));
  const own = [...f.status].sort().join() !== DEFAULT_STATUS.slice().sort().join();
  if (own) on.unshift(['status', '', f.status.size ? FSTAT.filter(([k]) => f.status.has(k)).map(([, l]) => l).join(', ') : 'Any status']);
  if (f.person) on.push(['person', '', '@' + f.person]);
  const shown = S.projects.filter(p => passF(p)).length, o = st.fopen;
  const row = (l, body, note = '') => `<div class="frow"><span class="fl">${l}</span><div class="fgrp">${body}${note}</div></div>`;
  return `<div class="fbar" role="group" aria-label="Filters">
    <button type="button" class="btn soft fbtn" data-act="ffold" data-k="ffold" aria-expanded="${o}" aria-controls="fpanel">${ic('filter', 16, 2)}Filter${on.length ? `<span class="fn">${on.length}</span>` : ''}</button>
    ${on.length ? `<span class="fsum">${on.map(([g, v, l]) => `<button type="button" class="sc" data-act="frm" data-g3="${g}|${esc(v)}" aria-label="Remove ${esc(l)}">${esc(l)} ×</button>`).join('')}</span><button type="button" class="ghost" data-act="fclear" data-k="fclear">Clear all</button>` : ''}
    <span class="fcount" data-tip="${own ? '' : 'Planning, done and ideas are hidden until you pick them under Status'}">${shown} of ${plural(S.projects.filter(p => !planless(p)).length, 'project')}</span>
    <button type="button" class="ghost" data-act="flink" data-k="flink" data-tip="The filter is in the link, so you can share this view">${ic('link', 15)}Copy link</button>
  </div>${o ? `<div class="fpanel" id="fpanel">
    ${row('Status', FSTAT.filter(([k]) => fcount('status', k) || f.status.has(k)).map(([k, l]) => fchip('status', k, l)).join(''))}
    ${row('Track', allTracks().map(t => fchip('track', t, t, `<i class="tdot" style="background:var(--i${tcol(t)})"></i>`)).join('') + (S.projects.some(p => !rootTrack(p)) ? fchip('track', '', 'No track') : ''))}
    ${row('Tier', [['1', 'Tier 1'], ['2', 'Tier 2'], ['3', 'Tier 3'], ['0', 'Unranked']].map(([v, l]) => fchip('tier', v, l)).join(''))}
    ${row('Kind', [...new Set([...KINDS, ...S.projects.map(p => p.kind || '').filter(Boolean)]), ''].map(k => fchip('kind', k, k || 'No kind')).join(''))}
    ${row('Person', `<button type="button" class="fchip" data-act="fperson" data-k="fperson" aria-pressed="${!!f.person}">${f.person ? `<span class="who">${avatar(f.person)}@${esc(f.person)}</span>` : 'Anyone'}</button>`)}
  </div>` : ''}${f.person ? `<p class="flegend"><span class="pm own"></span> @${esc(f.person)} owns it &nbsp; <span class="pm work"></span> @${esc(f.person)} has open sprint rows on it, through a D- link</p>` : ''}`;
}
const pmark = p => { const h = st.f.person; if (!h) return ''; if (owns(p, h)) return `<span class="pm own" data-tip="@${esc(h)} owns this"></span>`; if (worksOn(p, h)) return `<span class="pm work" data-tip="@${esc(h)} has open sprint rows on this"></span>`; return ''; };

/* ---------- Plan: timeline (L1, L2) ---------- */
function periodAt(win, off) {
  const m = {quarter: 3, half: 6, year: 12}[win], y = TODAY.getFullYear(), k = Math.floor(TODAY.getMonth() / m) + off;
  const s = new Date(y, k * m, 1), e = new Date(y, (k + 1) * m, 1), idx = ((k % (12 / m)) + 12 / m) % (12 / m), yy = s.getFullYear();
  const label = win === 'quarter' ? `Q${idx + 1} ${yy}` : win === 'half' ? `H${idx + 1} ${yy}` : String(yy);
  return {s, e, n: days(s, e), label, now: s <= TODAY && TODAY < e};
}
function laneSub(p, ms) {
  const stg = stageOf(p), lm = ms.filter(msLate).sort((a, b) => a.target_date < b.target_date ? -1 : 1)[0];
  const pill = `<span class="px ${TAG[stg] || 'plain'}">${esc(stg === 'done' ? doneLabel(p).replace('Done · ', '') : LABEL[stg] || stg)}</span>`;
  if (lm && stg !== 'done') return `${pill}<span class="px late" data-tip="${esc(lm.name)} was due ${fmt(d(lm.target_date))}">${esc(lm.name)} · ${days(d(lm.target_date), TODAY)} d late</span>`;
  const m = ms.filter(z => !z.achieved && z.target_date).sort((a, b) => a.target_date < b.target_date ? -1 : 1)[0];
  return `${pill}<span>${pct(p)}%${m ? ` · next ${esc(m.name)}, ${fmt(d(m.target_date))}` : ''}</span>`;
}
function timeline() {
  const pf = S.portfolio, W = periodAt(st.win, st.off), N = W.n, x = t => days(W.s, t) / N * 100;
  const pfp = Object.fromEntries(pf.projects.map(p => [p.id, p]));
  const live = S.projects.filter(p => stageOf(p) !== 'idea' && passF(p)).map(p => ({...p, ...(pfp[p.id] || {})}));
  const tiers = [1, 2, 3, 0].map(t => [t, live.filter(p => (p.tier || 0) === t).sort((a, b) => (stageOf(a) === 'done') - (stageOf(b) === 'done'))]).filter(t => t[1].length);
  const ticks = []; for (let t = new Date(W.s); t < W.e; t = new Date(t.getFullYear(), t.getMonth() + 1, 1)) ticks.push(t);
  const clip = (l, w) => { const a = Math.max(0, l), b = Math.min(100, l + w); return b > a ? [a, b - a] : null; };
  const lane = p => {
    const open = !st.fold.has(p.id), phs = pf.phases.filter(q => q.project_id === p.id).sort((a, b) => a.sort_order - b.sort_order), ms = pf.milestones.filter(m => m.project_id === p.id);
    let body;
    const overBar = q => { const ov = overDays(q); if (!ov) return ''; const c = clip(x(phaseEnd(q)), ov / N * 100); return c ? `<div class="rm-over" style="left:${c[0]}%;width:${c[1]}%" data-tip="${ov} days past its planned end"></div>` : ''; };
    if (!open) body = `<div class="rm-row">${phs.map(q => { const c = clip(x(d(q.start_date)), q.duration_weeks * 7 / N * 100); return c ? `<div class="rm-seg" style="left:${c[0]}%;width:calc(${c[1]}% - 2px);background:var(--b${tk(p)});${q.status === 'done' ? 'opacity:.5' : ''}"></div>` : ''; }).join('')}${phs.map(overBar).join('')}</div>`;
    else body = phs.map(q => { const c = clip(x(d(q.start_date)), q.duration_weeks * 7 / N * 100); if (!c) return ''; const e = phaseEnd(q);
        return `<div class="rm-row">${overBar(q)}<div class="rm-bar drag ${q.status === 'done' ? 'done' : ''} ${c[1] < 9 ? 'out' : ''}" data-bar="${p.id}:${q.id}" data-k="bar-${q.id}" tabindex="0" role="button" aria-label="${esc(q.name)}, ${fmt(d(q.start_date))} to ${fmt(add(e, -1))}. Arrow keys move it a week." style="left:${c[0]}%;width:${c[1]}%;background:var(--b${tk(p)});color:var(--i${tk(p)})" data-tip="${esc(q.name)} · ${fmt(d(q.start_date))} – ${fmt(add(e, -1))}"><span>${esc(q.name)}</span></div></div>`; }).join('')
      + ms.map(m => { const l = x(d(m.target_date)); return l < 0 || l > 100 ? '' : `<div class="rm-row"><div class="rm-ms ${msLate(m) ? 'late' : ''} ${m.achieved ? 'hit' : ''}" style="left:calc(${l}% - 5px)"><i></i>${esc(m.name)}</div></div>`; }).join('');
    if (!body) body = `<div class="rm-row"><span class="rm-none">${phs.length ? 'Nothing in this window' : 'No dated phase yet'}</span></div>`;
    return `<div class="rm-lane"><div class="rm-name"><button type="button" class="tw" data-fold="${p.id}" data-k="fold-${p.id}" aria-expanded="${open}" aria-label="${open ? 'Fold' : 'Open'} ${esc(p.name)}">${ic('chev', 14, 2)}</button>
      <div class="nmw"><div class="l1"><a href="#/project/${p.id}" class="pnm"><b>${esc(p.name)}</b></a>${ownerChip(p)}${pmark(p)}</div><div class="l2">${laneSub(p, ms)}</div></div></div>
      <div class="rm-body">${body}</div></div>`;
  };
  const tx = x(TODAY);
  return `<div class="scroll" style="margin-top:14px"><div class="rm">
      <div class="rm-head"><span></span><div class="rm-wk">${ticks.map(t => `<span style="left:${x(t)}%">${MON[t.getMonth()]}</span>`).join('')}</div></div>
      <div style="position:relative">
        ${tiers.map(([t, ps]) => `<div class="rm-tier">${t ? 'Tier ' + t : 'Unranked'}</div>${ps.map(lane).join('')}`).join('') || '<p class="empty1" style="padding:20px 8px;color:var(--faint)">Nothing matches these filters. <button type="button" class="ghost" data-act="fclear">Clear all</button></p>'}
        ${tx > 0 && tx < 100 ? `<div class="rm-today" style="left:calc(var(--label) + (100% - var(--label)) * ${(tx / 100).toFixed(4)})"></div>` : ''}
      </div></div></div>`;
}

/* ---------- Plan: board of calendar quarters (L7, L8) ---------- */
function board() {
  const g = S.graph, cols = [0, 1, 2, 3].map(i => { const P = periodAt('quarter', st.off + i); return {...P, period: `${P.s.getFullYear()}-Q${Math.floor(P.s.getMonth() / 3) + 1}`}; });
  const goals = g.quarter_goals || {};
  const msAll = S.allMs || g.milestones || [];
  const all = S.projects.filter(p => passF(p, 'status') && (stageOf(p) !== 'done' || st.showDone)).flatMap(p => msAll.filter(m => m.project_id === p.id && (!m.achieved || st.showDone)).map(m => ({p, m})));
  const undated = all.filter(({m}) => !m.target_date);
  const card = ({p, m}) => { const l = msLate(m), t = m.target_date ? d(m.target_date) : null;
    return `<div class="card ${stageOf(p) === 'idea' ? 'idea' : ''}" draggable="true" tabindex="0" data-card="${m.id}" data-k="card-${m.id}" style="--c:var(--i${tk(p)})" aria-label="${esc(m.name)}, ${esc(p.name)}. Drag to another quarter."><b>${esc(m.name)}</b><small>${esc(p.name)}${stageOf(p) === 'idea' ? ' · idea' : ''}</small><span class="dt" style="color:${l ? 'var(--late)' : m.achieved ? 'var(--ok)' : 'var(--muted)'}">${!t ? 'No date yet' : l ? `${days(t, TODAY)} d late · was ${fmt(t)}` : m.achieved ? 'Reached' : fmt(t)}</span></div>`; };
  const goalBox = c => { const G = goals[c.period];
    return `<div class="qgoals"><div class="t">Quarter goal</div>${G && G.goal ? `<div class="dlrow"><label class="chk"><input type="checkbox" data-goaltick="${c.period}" data-k="gt-${c.period}" ${G.achieved ? 'checked' : ''}><span>${esc(G.goal)}</span></label><button type="button" class="rmx" data-act="goalrm" data-period="${c.period}" aria-label="Remove the goal">${ic('x', 13, 2)}</button></div>` : `<input class="g" data-goal="${c.period}" data-k="goal-${c.period}" placeholder="+ Add a goal, then Enter" aria-label="Goal for ${c.label}">`}</div>`; };
  return `<div class="scroll"><div class="board">${cols.map(c => { const cards = all.filter(({m}) => m.target_date && d(m.target_date) >= c.s && d(m.target_date) < c.e).sort((a, b) => a.m.target_date < b.m.target_date ? -1 : 1);
      return `<div class="qcol" data-col="${c.period}" data-cs="${iso(c.s)}" data-ce="${iso(c.e)}"><h3>${c.label}${c.now ? '<span class="tag ok">Now</span>' : ''}</h3><div class="when">${fmt(c.s)} – ${fmtY(add(c.e, -1))} · ${plural(cards.length, 'checkpoint')}</div>${goalBox(c)}${cards.map(card).join('')}</div>`; }).join('')}
    <div class="qcol" data-col="none"><h3>No date yet</h3><div class="when">Undated checkpoints, ideas included</div>${undated.map(card).join('') || '<p style="color:var(--faint);font-size:13px;padding:4px">Nothing waiting.</p>'}</div></div></div>`;
}

/* ---------- Plan: map (L9) ---------- */
let mapObs = null;
function drawMap() {
  const el = $('#map'); if (!el) return;
  const g = S.graph, W = el.clientWidth, H = el.clientHeight, cx = W / 2, cy = H / 2, RX = Math.min(W * .4, 360), RY = H * .36;
  const gp = (g.projects || []).filter(p => (stageOf(p) !== 'done' || st.showDone) && (stageOf(p) !== 'idea' || st.showIdeas) && passF(p, 'status'));
  const tracks = [...new Set(gp.map(rootTrack))].sort((a, b) => (a || '~').localeCompare(b || '~')), pos = {};
  let lines = '', marks = '';
  tracks.forEach((t, i) => {
    const a = -Math.PI / 2 + i * 2 * Math.PI / Math.max(1, tracks.length), tx = cx + Math.cos(a) * RX * .5, ty = cy + Math.sin(a) * RY * .5, ps = gp.filter(p => rootTrack(p) === t), n = tcol(t) || 1;
    lines += `<line x1="${cx}" y1="${cy}" x2="${tx}" y2="${ty}" stroke="var(--i${n})" stroke-opacity=".35" stroke-width="1.5"/>`;
    marks += `<circle cx="${tx}" cy="${ty}" r="3.5" fill="var(--i${n})"/><text x="${tx}" y="${ty - 11}" text-anchor="middle" font-size="12.5" font-weight="600" fill="var(--i${n})" paint-order="stroke" stroke="var(--bg)" stroke-width="5">${esc(t || 'No track')}</text>`;
    ps.forEach((p, j) => { const b = a + (j - (ps.length - 1) / 2) * .55; pos[p.id] = [cx + Math.cos(b) * RX, cy + Math.sin(b) * RY, tx, ty, p]; });
  });
  let nodes = '';
  const h = st.f.person;
  Object.values(pos).forEach(([px, py, tx, ty, p]) => {
    const stg = stageOf(p), r = stg === 'idea' ? 15 : 16 + Math.sqrt(p.effort_points || 0) * 2, f = (p.completion || 0), n = tk(p), below = py > cy + 4, hollow = stg !== 'idea' && f === 0;
    lines += `<line x1="${tx}" y1="${ty}" x2="${px}" y2="${py}" stroke="var(--hair)" stroke-width="1.5" ${stg === 'idea' ? 'stroke-dasharray="3 4"' : ''}/>`;
    const ang = f * 2 * Math.PI - Math.PI / 2, ri = r - 4, ex = px + ri * Math.cos(ang), ey = py + ri * Math.sin(ang);
    const wedge = stg === 'idea' ? '' : f >= .999 ? `<circle cx="${px}" cy="${py}" r="${ri}" fill="var(--i${n})" opacity=".85"/>` : f > 0 ? `<path d="M${px},${py} L${px},${py - ri} A${ri},${ri} 0 ${f > .5 ? 1 : 0} 1 ${ex},${ey} Z" fill="var(--i${n})" opacity=".85"/>` : '';
    const ring = h && owns(p, h) ? `<circle cx="${px}" cy="${py}" r="${r + 5}" fill="none" stroke="var(--ink)" stroke-width="2.2"/>` : h && worksOn(p, h) ? `<circle cx="${px}" cy="${py}" r="${r + 5}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-dasharray="4 3"/>` : '';
    const chal = (p.challenges || []).length;
    nodes += `<g class="node" data-n="${p.id}" style="cursor:pointer;transition:opacity .15s">${ring}<circle cx="${px}" cy="${py}" r="${r}" fill="${hollow ? 'var(--bg)' : `var(--b${n})`}" stroke="${stg === 'overdue' ? 'var(--late)' : hollow ? `var(--i${n})` : 'none'}" stroke-width="2" ${stg === 'idea' ? 'fill-opacity=".5" stroke="var(--faint)" stroke-dasharray="3 3" stroke-width="1.5"' : ''}/>${wedge}
      <text x="${px}" y="${below ? py + r + 20 : py - r - 26}" text-anchor="middle" font-size="14" font-weight="600" fill="var(--ink)" paint-order="stroke" stroke="var(--bg)" stroke-width="4">${esc(p.name)}</text>
      <text x="${px}" y="${below ? py + r + 37 : py - r - 10}" text-anchor="middle" font-size="12.5" fill="${stg === 'overdue' ? 'var(--late)' : 'var(--muted)'}" paint-order="stroke" stroke="var(--bg)" stroke-width="4">${stg === 'idea' ? 'Idea' : `${Math.round(f * 100)}% · ${esc(LABEL[stg] || stg)}${p.tier ? ' · Tier ' + p.tier : ''}${chal ? ` · ${chal} challenge${chal > 1 ? 's' : ''}` : ''}`}</text></g>`;
  });
  const deps = (g.dependencies || []).filter(x => pos[x.predecessor_project_id] && pos[x.successor_project_id]).map(x => [x.predecessor_project_id, x.successor_project_id]);
  const arrows = deps.map(([a, b]) => `<path class="dep" data-a="${a}" data-b="${b}" d="M${pos[a][0]},${pos[a][1]} Q${cx},${cy} ${pos[b][0]},${pos[b][1]}" fill="none" stroke="var(--accent)" stroke-width="1.8" marker-end="url(#ar)" opacity="0" style="transition:opacity .15s"/>`).join('');
  el.innerHTML = `<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--accent)"/></marker></defs>
    ${lines}<circle cx="${cx}" cy="${cy}" r="${Math.min(W, H) * .075}" fill="var(--well)"/><text x="${cx}" y="${cy + 5}" text-anchor="middle" font-size="14" font-weight="650" fill="var(--ink)">${esc(g.department_name || 'Team')}</text>${marks}${arrows}${nodes}`;
  el.querySelectorAll('.node').forEach(gn => {
    const id = +gn.dataset.n, near = new Set([id, ...deps.filter(z => z.includes(id)).flat()]);
    gn.onmouseenter = () => { el.querySelectorAll('.node').forEach(n => n.style.opacity = near.has(+n.dataset.n) ? 1 : .18); el.querySelectorAll('.dep').forEach(a => a.setAttribute('opacity', +a.dataset.a === id || +a.dataset.b === id ? 1 : 0)); };
    gn.onmouseleave = () => { el.querySelectorAll('.node').forEach(n => n.style.opacity = 1); el.querySelectorAll('.dep').forEach(a => a.setAttribute('opacity', 0)); };
    gn.onclick = () => { location.hash = '#/project/' + id; };
  });
}

function plan() {
  const W = periodAt(st.win, st.off), ideas = S.projects.filter(p => stageOf(p) === 'idea');
  return `<div class="page wide">
    <h1 class="title" style="display:flex;align-items:center;gap:14px;flex-wrap:wrap">Plan <button type="button" class="btn soft" data-act="newproj" data-k="newproj" style="margin-top:8px">${ic('plus', 16)}New project</button></h1>
    <div class="vtabs" role="group" aria-label="View">${[['time', 'road', 'Timeline', 'When the work happens'], ['board', 'board', 'Board', 'Checkpoints, quarter by quarter'], ['map', 'map', 'Map', 'How projects group and connect']].map(([k, i, l, s]) => `<button type="button" data-pm="${k}" data-k="pm-${k}" aria-pressed="${st.pmode === k}">${ic(i, 22)}<span><b>${l}</b><small>${s}</small></span></button>`).join('')}</div>
    ${fbar()}
    <div class="plan-bar">
      ${st.pmode === 'board' ? `<button type="button" class="ghost" data-act="rmprev" aria-label="Earlier">‹</button><button type="button" class="ghost" data-act="rmtoday">This quarter</button><button type="button" class="ghost" data-act="rmnext" aria-label="Later">›</button><button type="button" class="qbtn" data-tip="Drag a checkpoint to another quarter to move it. Quarters are calendar quarters." aria-label="How the board works">?</button>`
        : st.pmode === 'map' ? `<div class="seg" role="group" aria-label="Show"><button type="button" data-act="ideas" aria-pressed="${st.showIdeas}">Ideas</button><button type="button" data-act="done" aria-pressed="${st.showDone}">Finished</button></div><button type="button" class="qbtn" data-tip="Size is effort, fill is progress. Point at a project to see what it waits on and what waits on it." aria-label="How the map works">?</button>`
        : `<div class="seg" role="group" aria-label="Window">${[['quarter', 'Quarter'], ['half', 'Half-year'], ['year', 'Year']].map(([k, l]) => `<button type="button" data-win="${k}" data-k="win-${k}" aria-pressed="${st.win === k}">${l}</button>`).join('')}</div>
      <button type="button" class="ghost" data-act="rmprev" aria-label="Earlier">‹</button><button type="button" class="ghost" data-act="rmtoday">Today</button><button type="button" class="ghost" data-act="rmnext" aria-label="Later">›</button>
      <span class="per"><b>${W.label}</b>${fmt(W.s)} – ${fmtY(add(W.e, -1))}${W.now ? '<span class="tag ok">You are here</span>' : ''}</span>
      <button type="button" class="qbtn" data-tip="Drag a phase sideways, or focus it and use the arrow keys, to move it a week; a committed one asks why." aria-label="How the timeline works">?</button>`}
    </div>
    ${st.pmode === 'board' ? board() : st.pmode === 'map' ? '<svg id="map" role="img" aria-label="Map of tracks and projects" style="margin-top:12px"></svg>' : timeline()}
    <section class="sec" style="margin-top:34px"><div class="sec-h"><h2>Ideas</h2><button type="button" class="qbtn" data-tip="Not committed to yet. Plan one in weeks, give it a checkpoint, promote it." aria-label="About ideas">?</button></div>
      <div class="ideas-row">${ideas.map(p => `<a class="idea-chip" href="#/project/${p.id}">${ic('idea', 15)}${esc(p.name)}</a>`).join('')}
      <label class="idea-chip new">${ic('plus', 15)}<input id="new-idea" data-k="new-idea" placeholder="New idea, then Enter" aria-label="New idea"></label></div></section>
  </div>`;
}

/* ---------- Settings: one sheet for the team (decision 21) ---------- */
let trackEditing = null;
async function settingsSheet(focusTracks) {
  if (!S.settings) { try { if (S.projects[0]) await loadSettings(S.projects[0].id); else S.settings = (await api('/api/export')).settings; } catch (e) {} }
  const s = S.settings || {};
  const num = (k, l, v, u, h, step) => `<label class="srow2"><span><b>${l}</b>${h ? `<small>${h}</small>` : ''}</span><span><input type="number" ${step ? `step="${step}"` : ''} data-set="${k}" data-k="set-${k}" value="${esc(v ?? '')}">${u ? `<span class="u">${u}</span>` : ''}</span></label>`;
  $('#layer').innerHTML = `<div class="veil" data-close></div><aside class="sheet sett" role="dialog" aria-modal="true" aria-label="Settings"><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>Settings</h2><p class="sub2">Shared by the whole team. Saved as you leave each box.</p>
    <h3>Team</h3><label class="srow2"><span><b>Department</b><small>The centre of the map</small></span><span><input class="wide" data-set="department_name" data-k="set-dept" value="${esc(s.department_name || '')}"></span></label>
    <h3>Sprints</h3>${num('default_velocity_points_per_sprint', 'Default velocity', s.default_velocity_points_per_sprint, 'SP', 'A project can override it in its own settings')}${num('sprint_length_days', 'Sprint length', s.sprint_length_days, 'days')}
    <h3>Rules</h3>${num('v1_tolerance_pct', 'V1 tolerance', s.v1_tolerance_pct, '%', 'How far phase points may drift from the weeks before V1 speaks', 'any')}${'repeat_cause_threshold' in s ? num('repeat_cause_threshold', 'Highlight a project after', s.repeat_cause_threshold, 'moves', 'for the same cause') : ''}
    <h3>Projects</h3><label class="srow2"><span><b>Goal template</b><small>Each “## ” heading is a box on every project's goal; the line under it is its hint</small></span><span></span><textarea data-set="project_template" data-k="set-tpl" data-was="${esc(s.project_template || '')}">${esc(s.project_template || '')}</textarea></label>
    <h3>Year review</h3>${num('review_big_points', 'Big project at', s.review_big_points, 'SP')}${num('review_credit', 'Review credit', s.review_credit, '', 'Weight of a reviewed row against an owned one', 'any')}
    <h3>Tracks <button type="button" class="qbtn" aria-label="About tracks" data-tip="A track nests on “/”. Insert a level above one to group it; remove a level and what was under it rises one. No project is deleted.">?</button></h3><div id="tracked">${trackEditorHTML()}</div>
    <h3>Connections</h3><div class="sbtns">${issuesOn() ? '<button type="button" class="btn soft" data-act="isrepos">Issue repositories…</button>' : ''}<a class="btn soft" href="/auth/settings">Sign-in…</a></div>
    <h3>Data</h3><div class="sbtns"><button type="button" class="btn soft" data-act="export">Export JSON</button><label class="btn soft" style="cursor:pointer">Import…<input type="file" accept="application/json,.json" id="importfile" style="position:absolute;width:1px;height:1px;opacity:0"></label></div>
    <p style="color:var(--faint);font-size:13px;margin-top:18px">Quarters are calendar quarters; there is no planning-year setting.</p></aside>`;
  wireTrackEditor();
  $('#importfile').onchange = async ev => { const file = ev.target.files[0]; if (!file) return;
    if (!confirm('Import replaces ALL current data. Continue?')) { ev.target.value = ''; return; }
    try { await api('/api/import', {method: 'POST', body: JSON.parse(await file.text())}); toast('Imported.'); close(); refresh(); } catch (e) { fail(e); } };
  (focusTracks ? $('#tracked button') : $('.sheet .x'))?.focus();
}
function trackTree(projects) {
  const root = {children: new Map()};
  for (const p of projects) { const path = trackPath(p.track); if (!path.length) continue; let at = root;
    path.forEach((name, i) => { if (!at.children.has(name)) at.children.set(name, {name, path: path.slice(0, i + 1), count: 0, children: new Map()}); at = at.children.get(name); }); at.count++; }
  const settle = at => ({...at, kids: [...at.children.values()].map(settle).sort((a, b) => a.name.localeCompare(b.name))});
  return settle(root).kids;
}
const holdsTrack = (path, target) => target.length > 0 && target.every((n, i) => path[i] === n);
/* The same rewrite the server does, run here for the preview only (port of app.js retrackMoves). */
function retrackMoves(projects, target, name) {
  const cut = target.length - 1, moves = [];
  for (const p of projects) { const path = trackPath(p.track); if (!holdsTrack(path, target)) continue;
    const moved = name ? [...path.slice(0, cut), name, ...path.slice(cut)] : [...path.slice(0, cut), ...path.slice(cut + 1)];
    if (moved.join(' / ') === p.track) continue; moves.push({p, to: moved}); }
  return moves;
}
function retrackNote(moves, name, joins) {
  if (!moves.length) return 'Nothing sits under this level.';
  const deep = moves.filter(m => m.to.length > 4).length, bare = moves.filter(m => m.to.length === 0).length;
  const lead = name ? `${plural(moves.length, 'project')} move under “${name}”.` : `${plural(moves.length, 'project')} rise a level.`;
  const warn = []; if (joins) warn.push(`“${name}” already sits here — this joins it.`);
  if (deep) warn.push(`${deep} would sit past the 4th ring and be drawn against the deepest level that fits.`);
  if (bare) warn.push(`${bare} would be left with no track at all.`);
  return [lead, ...warn].join(' ');
}
function trackEditorHTML() {
  const tree = trackTree(S.projects); if (!tree.length) return '<p class="muted small2">No tracks yet. Write one in a project\'s Track and it appears here.</p>';
  const rows = []; const walk = (nodes, depth) => nodes.forEach(n => {
    const v = n.path.join(' / '), open = trackEditing && trackEditing.value === v;
    rows.push(`<div class="trow" style="padding-left:${(depth - 1) * 18}px"><span class="tname">${esc(n.name)}</span><span class="muted small2">${n.count || ''}</span><button type="button" class="ghost sm" data-tedit="insert" data-tv="${esc(v)}" data-k="ti-${esc(v)}">+ level above</button><button type="button" class="ghost sm" data-tedit="remove" data-tv="${esc(v)}" data-k="tr-${esc(v)}">Remove</button></div>`);
    if (open) rows.push(`<div class="tform" style="margin-left:${(depth - 1) * 18}px">${trackEditing.mode === 'insert' ? `<input id="tname" placeholder="New parent of “${esc(n.name)}”" aria-label="Name of the new level">` : ''}<p class="tnote" id="tnote" aria-live="polite"></p><div class="sbtns" style="padding:4px 0"><button type="button" class="ghost" data-tcancel>Cancel</button><button type="button" class="btn ${trackEditing.mode === 'remove' ? 'danger' : ''}" id="tgo">${trackEditing.mode === 'insert' ? 'Insert' : `Remove “${esc(n.name)}”`}</button></div></div>`);
    walk(n.kids, depth + 1); });
  walk(tree, 1); return rows.join('');
}
function wireTrackEditor() {
  const box = $('#tracked'); if (!box) return;
  $$('[data-tedit]', box).forEach(b => b.onclick = () => { trackEditing = {value: b.dataset.tv, mode: b.dataset.tedit}; box.innerHTML = trackEditorHTML(); wireTrackEditor(); ($('#tname') || $('#tgo')).focus(); });
  const c = $('[data-tcancel]', box); if (c) c.onclick = () => { trackEditing = null; box.innerHTML = trackEditorHTML(); wireTrackEditor(); };
  const go = $('#tgo'); if (!go) return;
  const target = trackPath(trackEditing.value), inp = $('#tname');
  const sibling = name => { const parent = target.slice(0, -1); let at = {kids: trackTree(S.projects)}; for (const n of parent) { at = at.kids.find(k => k.name === n); if (!at) return false; } return at.kids.some(k => k.name === name); };
  const preview = () => {
    const name = inp ? trackPath(inp.value).join(' / ') : null;
    if (inp && !name) { $('#tnote').textContent = 'Name the new level.'; go.disabled = true; return; }
    if (inp && trackPath(inp.value).length > 1) { $('#tnote').textContent = 'A level is one name — “/” makes two.'; go.disabled = true; return; }
    const moves = retrackMoves(S.projects, target, name); $('#tnote').textContent = retrackNote(moves, name, name && sibling(name)); go.disabled = !moves.length;
  };
  if (inp) { inp.oninput = preview; inp.onkeydown = e => { if (e.key === 'Enter' && !go.disabled) { e.preventDefault(); go.click(); } }; }
  preview();
  go.onclick = async () => { const name = inp ? trackPath(inp.value).join(' / ') : null; go.disabled = true;
    try { await api(name ? '/api/tracks/insert' : '/api/tracks/remove', {method: 'POST', body: name ? {path: target, name} : {path: target, confirm: true}});
      trackEditing = null; S.projects = await api('/api/projects'); box.innerHTML = trackEditorHTML(); wireTrackEditor(); toast(name ? `“${name}” inserted.` : 'Level removed.'); refresh(); }
    catch (e) { $('#tnote').textContent = e.message; go.disabled = false; } };
}

/* ---------- search (L12) ---------- */
function search() {
  $('#layer').innerHTML = `<div class="veil" data-close></div><div class="spot" role="dialog" aria-modal="true" aria-label="Search"><input id="q" placeholder="Search everything" aria-label="Search" autocomplete="off"><ul id="res" role="listbox"></ul></div>`;
  let sel = 0, hits = [], seq = 0;
  const href = h => h.kind === 'sprint' ? `#/sprint/${h.number || h.id}` : `#/project/${h.project_id}${h.kind === 'phase' ? '?phase=' + h.id : h.phase_id ? '?phase=' + h.phase_id : ''}`;
  const draw = () => { $('#res').innerHTML = hits.map((h, i) => `<li role="option" data-i="${i}" aria-selected="${i === sel}"><span class="ell">${esc(h.title)}</span><small>${esc(h.kind)} · ${esc(h.meta || '')}</small></li>`).join('') || `<li class="none">${$('#q').value.trim().length < 2 ? 'Type two letters' : 'Nothing matches'}</li>`;
    $$('#res li[data-i]').forEach(li => li.onclick = () => openHit(hits[+li.dataset.i])); };
  const openHit = h => { close(); location.href = href(h); };
  $('#q').oninput = async () => { const q = $('#q').value.trim(), my = ++seq; sel = 0; if (q.length < 2) { hits = []; draw(); return; }
    try { const r = await api('/api/search?q=' + encodeURIComponent(q)); if (my !== seq) return; hits = (Array.isArray(r) ? r : r.results || []).slice(0, 12); } catch (e) { hits = []; } draw(); };
  $('#q').onkeydown = e => { if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, hits.length - 1); draw(); e.preventDefault(); } else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); } else if (e.key === 'Enter' && hits[sel]) openHit(hits[sel]); };
  draw(); $('#q').focus();
}

/* ---------- forms: new project, phase, checkpoint, link ---------- */
const trackOpts = () => trackTree(S.projects).length ? [...new Set(S.projects.map(p => p.track).filter(Boolean))].sort().map(t => ({v: t, label: t})) : [];
async function newProject(stage = 'idea', {inUse = false, enhances = null} = {}) {
  await loadPeople();
  form({title: inUse ? 'Add something already in use' : enhances ? 'Plan an enhancement' : 'New project', sub: inUse ? 'A system people use that was never planned here. It goes straight to Live, with a log and no plan to keep up.' : enhances ? `Its own project, connected to ${esc(enhances.name)}. It starts as an idea: give it a checkpoint, then promote it.` : 'It starts as an idea. Give it a checkpoint, then promote it.', ok: inUse ? 'Add' : 'Create', fields: [
    {k: 'name', label: 'Name', req: 1, full: 1, ph: 'e.g. Audit log export'},
    ...(inUse ? [{k: 'live', label: 'Live since', type: 'date', req: 1, full: 1, value: iso(TODAY)}] : []),
    {k: 'track', label: 'Track', type: 'select', opts: trackOpts(), value: enhances ? enhances.track || '' : '', free: 1, show: v => v || 'No track'},
    {k: 'owner', label: 'Owner', type: 'select', opts: S.people.map(x => ({v: x.handle, label: x.handle, html: who(x.handle)})), value: '', free: 1, show: v => v ? '@' + v : 'Nobody yet'}],
    onOk: async v => { const p = await api('/api/projects', {method: 'POST', body: {name: v.name.trim(), track: v.track, owner: v.owner, stage: inUse ? 'active' : stage, ...(inUse ? {live_on: v.live} : {}), ...(enhances ? {enhances: enhances.id, kind: 'enhancement'} : {})}});
      toast(inUse ? `${p.name} is under Live.` : 'Project created as an idea.'); location.hash = '#/project/' + p.id; } });
}
function addPhase() {
  const p = S.plan.project;
  form({title: 'New phase', sub: `${esc(p.name)} · plan it in weeks; a date can come later`, ok: 'Add phase', fields: [{k: 'name', label: 'Name', req: 1, full: 1, ph: 'e.g. Rollout'}, {k: 'wk', label: 'How many weeks', type: 'number', value: 2, min: 1}, {k: 'pts', label: 'Points', type: 'number', value: 10, min: 0}, {k: 'start', label: 'Starts (optional)', type: 'date', value: '', full: 1}],
    onOk: async v => { if (!(+v.wk > 0)) return 'Weeks must be more than 0.';
      const q = await api(`/api/projects/${p.id}/phases`, {method: 'POST', body: {name: v.name.trim(), duration_weeks: +v.wk, effort_points: +v.pts || 0, start_date: v.start || ''}});
      st.open.add(q.id); toast(`${q.name} added.`, () => api(`/api/phases/${q.id}`, {method: 'DELETE'})); refresh(); } });
}
function addMs() {
  const p = S.plan.project, dated = S.plan.phases.filter(q => q.start_date), opts = ['Decide later', ...dated.map(q => `When ${q.name} ends (${fmt(add(phaseEnd(q), -1))})`), 'Pick a date'];
  form({title: 'New checkpoint', sub: `${esc(p.name)} · what are you aiming at?`, ok: 'Add checkpoint', fields: [{k: 'name', label: 'Name', req: 1, full: 1, ph: 'e.g. Beta to 10 teams'}, {k: 'when', label: 'When', type: 'select', opts: opts.map(o => ({v: o, label: o})), value: dated.length ? opts[dated.length] : 'Decide later', full: 1}, {k: 'date', label: 'Date, if you picked one', type: 'date', value: '', full: 1}],
    onOk: async v => { let date = ''; const i = opts.indexOf(v.when);
      if (v.when === 'Pick a date') { if (!v.date) return 'Pick the date, or choose Decide later.'; date = v.date; } else if (i > 0) date = iso(add(phaseEnd(dated[i - 1]), -1));
      const m = await api(`/api/projects/${p.id}/milestones`, {method: 'POST', body: {name: v.name.trim(), target_date: date}});
      toast(date ? `${m.name} added for ${fmt(d(date))}.` : `${m.name} added, no date yet.`, () => api(`/api/milestones/${m.id}`, {method: 'DELETE'})); refresh(); } });
}
function linkMenu(btn) {
  const p = S.plan.project, deps = S.plan.dependencies || [], linked = new Set(deps.flatMap(x => [x.predecessor_project_id, x.successor_project_id]));
  const others = S.projects.filter(o => o.id !== p.id && !linked.has(o.id));
  menu(btn, others.length ? others.map(o => [`Waits on ${o.name}`, 'linkto', `data-to="${o.id}"`]) : [['Everything is already linked']]);
}

/* ---------- text a person typed: saved when they leave it, guarded by what they saw ----------
 * `data-was` is the value the page drew. It is sent as `expect`, so a field
 * somebody else changed meanwhile is a 409 naming it, never an overwrite. It is
 * moved on as soon as the write is sent, so a second edit of the same field,
 * before any redraw, compares against the first rather than conflicting with it. */
const ENT_PATH = {project: 'projects', phase: 'phases', milestone: 'milestones', deliverable: 'deliverables', win: 'wins', live_note: 'log'};
const TEXT_SAVE = [
  ['[data-pname]', el => ({kind: 'project', id: +el.dataset.pname, field: 'name', value: el.textContent.replace(/\s+/g, ' ').trim()})],
  ['[data-pnotes]', el => ({kind: 'project', id: +el.dataset.pnotes, field: 'notes', value: el.value})],
  ['[data-pf="name"], [data-pf="challenge"]', el => ({kind: 'phase', id: +el.dataset.q, field: el.dataset.pf, value: el.value.trim()})],
  ['[data-mf]', el => ({kind: 'milestone', id: +el.dataset.m, field: 'name', value: el.value.trim()})],
  ['[data-dlname]', el => ({kind: 'deliverable', id: +el.dataset.dlname, field: 'name', value: el.value.trim()})]
];
async function saveText(el) {
  const hit = TEXT_SAVE.find(([sel]) => el.matches(sel)); if (!hit) return false;
  const w = hit[1](el), was = el.dataset.was ?? '';
  if (w.value.replace(/\s+$/, '') === was.replace(/\s+$/, '')) return true;
  if (w.field === 'name' && !w.value) { if (el.isContentEditable) el.textContent = was; else el.value = was; toast('A name cannot be empty.'); return true; }
  el.dataset.was = w.value; inflight.add(el);
  const path = `/api/${ENT_PATH[w.kind]}/${w.id}`;
  try {
    const saved = await api(path, {method: 'PUT', body: {[w.field]: w.value, expect: {[w.field]: was}}}), now = saved && w.field in saved ? saved[w.field] : w.value;
    toast(`${FIELD_NAME[w.field] || w.field} saved.`, () => api(path, {method: 'PUT', body: {[w.field]: was, expect: {[w.field]: now}}}));
  } catch (e) { el.dataset.was = was; fail(e); return true; }
  finally { inflight.delete(el); }
  refresh();
  return true;
}

/* ---------- reorder: a drag handle on hover, or Alt+Up / Alt+Down ---------- */
function listOf(kind, id) {
  const plan = S.plan; if (!plan) return [];
  if (kind === 'phase') return sortedPhases(plan);
  if (kind === 'milestone') return sortedMs(plan);
  const q = plan.phases.find(x => (x.deliverables || []).some(z => z.id === id));
  return q ? q.deliverables.slice().sort((a, b) => a.sort_order - b.sort_order || a.id - b.id) : [];
}
async function reorder(kind, id, to) {
  const list = listOf(kind, id), from = list.findIndex(x => x.id === id);
  if (from < 0 || to < 0 || to >= list.length || to === from) return;
  const next = list.slice(); next.splice(to, 0, next.splice(from, 1)[0]);
  const writes = next.map((x, i) => [x, i]).filter(([x, i]) => x.sort_order !== i);
  const path = x => `/api/${ENT_PATH[kind]}/${x.id}`;
  try {
    for (const [x, i] of writes) await api(path(x), {method: 'PUT', body: {sort_order: i}});
    const name = list[from].name;
    toast(`${name} moved ${to < from ? 'up' : 'down'}.`, async () => { for (const [x] of writes) await api(path(x), {method: 'PUT', body: {sort_order: x.sort_order}}); });
  } catch (e) { fail(e); }
  await refresh();
  $(`[data-drag="${kind}:${id}"]`)?.focus();
}
let dragRow = null;
function startRowDrag(e, handle) {
  const [kind, id] = handle.dataset.drag.split(':'), row = handle.closest('[data-row]'), box = row.parentElement;
  const rows = $$(':scope > [data-row]', box); const from = rows.indexOf(row); if (from < 0) return;
  e.preventDefault(); handle.setPointerCapture(e.pointerId);
  dragRow = {kind, id: +id, from, to: from, rows};
  row.classList.add('dragging');
  const move = ev => { let to = rows.length - 1; for (let i = 0; i < rows.length; i++) { const r = rows[i].getBoundingClientRect(); if (ev.clientY < r.top + r.height / 2) { to = i; break; } }
    dragRow.to = to > from ? to - 0 : to; rows.forEach((r, i) => { r.classList.toggle('dropabove', i === to && to < from); r.classList.toggle('dropbelow', i === to && to > from); }); };
  const up = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', up); handle.removeEventListener('pointercancel', up);
    rows.forEach(r => r.classList.remove('dropabove', 'dropbelow', 'dragging'));
    const {kind: k, id: i, to} = dragRow; dragRow = null; if (to !== from) reorder(k, i, to); };
  handle.addEventListener('pointermove', move); handle.addEventListener('pointerup', up); handle.addEventListener('pointercancel', up);
}

/* ---------- the timeline: drag a phase a week at a time, or arrow keys ---------- */
function barMove(bar, weeks) {
  const [pid, qid] = bar.dataset.bar.split(':').map(Number);
  const q = (S.portfolio.phases || []).find(x => x.id === qid), p = {...(projectById(pid) || {}), ...((S.portfolio.projects || []).find(x => x.id === pid) || {})};
  if (!q || !weeks) return;
  const oldEnd = phaseEnd(q), to = add(d(q.start_date), weeks * 7);
  moveFlow({p, kind: 'phase', row: q, field: 'start_date', value: iso(to), old: q.start_date, from: oldEnd, to: add(oldEnd, weeks * 7), oldEnd, name: q.name, slip: (q.variance && q.variance.slip) || 0});
}
function startBarDrag(e, bar) {
  const lane = bar.closest('.rm-body'); if (!lane) return;
  const W = periodAt(st.win, st.off), px = lane.getBoundingClientRect().width / W.n * 7, x0 = e.clientX, left0 = bar.style.left;
  let wk = 0, moved = false; bar.setPointerCapture(e.pointerId);
  const move = ev => { wk = Math.round((ev.clientX - x0) / px); if (Math.abs(ev.clientX - x0) > 3) moved = true; bar.style.transform = `translateX(${wk * px}px)`; };
  const up = () => { bar.removeEventListener('pointermove', move); bar.removeEventListener('pointerup', up); bar.removeEventListener('pointercancel', up); bar.style.transform = ''; bar.style.left = left0;
    if (moved && wk) barMove(bar, wk); };
  bar.addEventListener('pointermove', move); bar.addEventListener('pointerup', up); bar.addEventListener('pointercancel', up);
}

/* ---------- the board: drop a checkpoint on a quarter ---------- */
function msById(id) { return (S.allMs || []).find(m => m.id === id) || ((S.graph && S.graph.milestones) || []).find(m => m.id === id); }
async function cardTo(id, col) {
  const m = msById(id); if (!m) return;
  const p = projectById(m.project_id) || {id: m.project_id, name: m.project_name};
  if (col.dataset.col === 'none') { if (!m.target_date) return; return writeField('milestone', id, 'target_date', '', m.target_date, {msg: `${m.name} has no date now.`}); }
  const cs = d(col.dataset.cs), ce = d(col.dataset.ce);
  if (m.target_date && d(m.target_date) >= cs && d(m.target_date) < ce) return;
  /* Same place in the new quarter, so a drop means "a quarter later", not "the 1st". */
  let to = cs;
  if (m.target_date) { const t = d(m.target_date), qs = new Date(t.getFullYear(), Math.floor(t.getMonth() / 3) * 3, 1); to = add(cs, Math.min(days(qs, t), days(cs, ce) - 1)); }
  if (!m.target_date) return writeField('milestone', id, 'target_date', iso(to), '', {msg: `${m.name} set for ${fmt(to)}.`});
  if (S.plan && S.plan.project.id !== p.id) S.plan = null;
  moveFlow({p, kind: 'milestone', row: m, field: 'target_date', value: iso(to), old: m.target_date, from: d(m.target_date), to, name: m.name});
}

/* ---------- pop-overs on the project page ---------- */
function ladderPop(btn) {
  const p = S.plan.project, stg = stageOf(p);
  pop(btn, `<h3>Why “${esc(doneLabel(p))}”</h3>${ladderSvg(stg)}<p style="margin:10px 0 0">${esc(STEP_WHY[stg] || '')}</p>
    ${stg === 'done' && p.end_note ? `<p class="muted small2" style="margin-top:6px">${esc(p.end_kind === 'closed' ? 'Why it stopped' : 'What was delivered')}: “${esc(p.end_note)}”</p>` : ''}
    <p class="muted small2" style="margin-top:8px">The status is read from the plan every time; nobody sets it, and nothing moves a date because of it.</p>`, 560);
  $('#layer .popc').focus?.();
}
function anatomyPop(btn) {
  pop(btn, `<h3>Reading the plan</h3><ul class="anat"><li><i class="bar st-plan" style="position:static;display:inline-block;width:34px;height:12px"></i> Planned</li><li><i class="bar st-prog" style="position:static;display:inline-block;width:34px;height:12px"></i> In progress</li><li><i class="bar st-done" style="position:static;display:inline-block;width:34px;height:12px"></i> Done</li><li><i class="dia" style="position:static;display:inline-block"></i> A checkpoint: what the phases are aiming at</li><li><span style="color:var(--late);font-weight:600">Red</span> is late; the stripes are the days over</li></ul>
    <p class="muted small2">Nothing on this page moves a date by itself. A drag, a picker or Move writes it, and a committed project asks why.</p>`, 420);
}
function pmenu(btn) {
  const p = S.plan.project, stg = stageOf(p);
  menu(btn, [['Project settings…', 'psettings'], ['Screenshot mode', 'shot'], ...(p.enhances || p.kind === 'enhancement' ? [] : [['It enhances another project…', 'pkenh']]), '-',
    ...(stg !== 'done' && stg !== 'idea' ? [['Close without finishing…', 'closeproj']] : []),
    ...(stg === 'done' ? [['Open it again', 'reopen']] : []),
    ['Delete project…', 'delproj']]);
}
function projectSettings() {
  const p = S.plan.project, dv = (S.settings || {}).default_velocity_points_per_sprint;
  form({title: 'Project settings', sub: esc(p.name), ok: 'Save', fields: [{k: 'v', label: `Velocity (points a sprint; empty uses the team's ${dv ?? ''})`, type: 'number', value: p.velocity_override ?? '', min: 0, full: 1}],
    onOk: async v => { const val = v.v === '' ? null : +v.v; if (val === (p.velocity_override ?? null)) return;
      await writeField('project', p.id, 'velocity_override', val, p.velocity_override ?? null, {msg: 'Velocity saved.'}); } });
}
async function layout() {
  const p = S.plan.project;
  const go = async () => { const r = await api(`/api/projects/${p.id}/layout`, {method: 'POST'}); toast(`${plural(r.placed, 'phase')} placed from ${fmt(d(S.plan.project.start_date || p.start_date))}.`); refresh(); };
  if (p.start_date) { try { await go(); } catch (e) { fail(e); } return; }
  const btn = $('[data-act="layout"]');
  pickDate(btn, {cur: '', onPick: async v => { if (!v) return;
    try { await api(`/api/projects/${p.id}`, {method: 'PUT', body: {start_date: v}}); p.start_date = v; await go(); } catch (e) { fail(e); } }});
}
function delProject() {
  const p = S.plan.project;
  form({title: `Delete ${p.name}?`, sub: 'Its phases, deliverables and checkpoints go with it. This cannot be undone; an export first keeps a copy.', ok: 'Delete', danger: true, fields: [{k: 'n', label: `Type the name to confirm`, full: 1, ph: p.name}],
    onOk: async v => { if (v.n.trim() !== p.name) return 'The name does not match.'; await api(`/api/projects/${p.id}`, {method: 'DELETE'}); try { localStorage.removeItem('mm-calm-recent'); } catch (e) {} toast(`${p.name} deleted.`); location.hash = '#/plan'; } });
}
function pickProp(btn, field) {
  const p = S.plan.project, cur = p[field] ?? '';
  const put = v => { if (String(v) === String(cur)) return; writeField('project', p.id, field, field === 'tier' ? +v : v, cur, {msg: `${FIELD_NAME[field]} saved.`}); };
  if (field === 'owner') return loadPeople().then(() => pick(btn, {opts: [{v: '', label: 'Nobody yet'}, ...S.people.map(x => ({v: x.handle, label: x.handle, html: who(x.handle), sub: x.display_name || ''}))], cur, free: true, ph: 'Pick, or type a name', onPick: put}));
  if (field === 'track') return pick(btn, {opts: [{v: '', label: 'No track'}, ...trackOpts()], cur, free: true, ph: 'Pick, or type a/b for a sub-track', onPick: put});
  if (field === 'kind') return pick(btn, {opts: [{v: '', label: 'Empty'}, ...[...new Set([...KINDS, ...S.projects.map(x => x.kind).filter(Boolean)])].map(k => ({v: k, label: k}))], cur, free: true, ph: 'Pick, or type a word', onPick: put});
  if (field === 'tier') return pick(btn, {opts: [[1, 'Tier 1'], [2, 'Tier 2'], [3, 'Tier 3'], [0, 'Unranked']].map(([v, label]) => ({v, label})), cur: cur || 0, onPick: put});
}
function phaseOf(id) { return S.plan && S.plan.phases.find(q => q.id === id); }
function msOf(id) { return S.plan && S.plan.milestones.find(m => m.id === id); }
function phaseMove(q, field, value) {
  const p = S.plan.project, oldEnd = phaseEnd(q);
  const newEnd = field === 'start_date' ? add(d(value), Math.round(q.duration_weeks * 7)) : add(d(q.start_date), Math.round(+value * 7));
  moveFlow({p, kind: 'phase', row: q, field, value, old: q[field], from: oldEnd, to: newEnd, oldEnd, name: q.name, slip: (q.variance && q.variance.slip) || 0});
}
function pickMe(btn) {
  loadPeople().then(() => pick(btn, {opts: S.people.map(x => ({v: x.handle, label: x.handle, html: who(x.handle), sub: x.display_name || ''})), cur: st.as, free: true, ph: 'Whose plate?', onPick: v => { location.hash = '#/home' + (v ? '?as=' + encodeURIComponent(v) : ''); }}));
}

/* ---------- Sprint: one file, planned toward the projects (amendment 19) ----------
 * Reads `/api/sprints/{n}/page`, which derives everything on the server; this
 * page draws it and writes cells through the editor's own routes. One file at
 * a time: nothing here adds anything across files, and nothing per person. A row
 * is added blank, and linked to a deliverable afterwards if it serves one
 * (amendment 21).
 * Free-form editing of the whole file stays in the classic Sprint tab. */
/* The team writes whole sentences in Status ("Waiting for the domain"). Its colour
   says stuck wherever that is said, on every page alike; only the bare word asks what
   for (`isStuck`), since a sentence has answered already. */
const statusCls = s => /\b(blocked|on hold|wait|waiting|paused)\b/i.test(s || '') ? 'late' : SP_STATUS_CLS(s);
const isSaid = s => inLines(s).length > 18 || /\n/.test(inLines(s));   // more than a word or two: drawn as text, never as a pill that takes the room
const SP_STATUS_CLS = s => { const t = String(s || '').trim().toLowerCase(); return /^(done|complete|completed|closed|shipped|finished)$/.test(t) ? 'ok' : /^(blocked|on hold|waiting|paused)$/.test(t) ? 'late' : !t || /^(not started|to ?do)$/.test(t) ? 'plain' : 'date'; };
const REF_TOKEN = /\[#[DMP]-\d+\]|\bD-\d+\b/g;
const dchip = id => `<span class="dchip">D-${id}</span>`;
/* A task cell is one line of markdown: `<br>` ends each of its lines, the first
   is the task and the rest are its subtasks, as the editor writes them. */
const CELL_BREAK = /<br\s*\/?>/i;
const LINE_HEAD = /^([ \t]*(?:(?:☐|☑|-[ \t]+\[[ xX]\])(?:[ \t]+|$)|[-*+][ \t]+)?)([\s\S]*)$/;
const spHead = n => String(n || '').replace(/[*_`]/g, ' ').replace(/\(s\)/ig, '').replace(/\s+/g, ' ').trim().toLowerCase();
const sectionName = h => String(h || '').replace(/[*_`]/g, '').replace(/^\s*\d+[.)]\s*/, '').trim();
const inDays = n => n === 0 ? 'today' : n > 0 ? `in ${plural(n, 'day')}` : `${plural(-n, 'day')} ago`;

/* Lines on their way to the file: a redraw meanwhile draws them as typed. */
const saving = new Set();
const drawSaving = one => { if (one.add) { if (S.spage && S.spage.number === one.n) one.add(S.spage); return; } const r = S.spage && S.spage.number === one.n && S.spage.rows.find(x => x.who === one.who);
  if (r && (one.was === undefined || r.task_raw === one.was)) one.draw(r); };   // an answer that already has it is left alone
/* ----- whose row it is -----
   The file knows a row by its place, and places move while a write waits its turn.
   So a row somebody writes to gets a `who`: the table's rows as last read, and
   which of them it is. Every read and every write that lands brings it up to
   date, and a write asks it where the row is now. A row that cannot be told for
   certain is nowhere, and nothing is written. */
const whos = new Set(), TIMED = ['date', 'purpose', 'time', 'remarks'], MORE = ['reviewer', 'priority', 'note', 'actual'], CELLS = ['task', 'pic', 'sp', 'status', ...TIMED, ...MORE], plainText = t => String(t || '').replace(REF_TOKEN, '').replace(/\s+/g, ' ').trim();
const cellOf = (r, k) => ({task: r.task_raw, pic: r.pic, sp: r.sp_raw, status: r.status, ...Object.fromEntries([...TIMED, ...MORE].map(x => [x, r[x]]))})[k], colOf = (r, k) => ({task: r.task_at, pic: r.pic_at, sp: r.points_at, status: r.status_at, ...Object.fromEntries([...TIMED, ...MORE].map(x => [x, r[x + '_at']]))})[k];
const rowKey = x => CELLS.map(k => x[k]).join('\n'), nameOf = x => plainText(x.task.split(CELL_BREAK)[0]);   // the task without its subtasks: a line added under it leaves it the same task
/* Taken before anything still on its way is drawn over it. */
function keepFileRows(page) { page.file = new Map(page.tables.map(t => [t.block, []])); page.rows.forEach(r => page.file.get(r.block).push({row: r.row, ...Object.fromEntries(CELLS.map(k => [k, cellOf(r, k) || '']))})); return page; }
/* Where row `i` of `old` is in `now`, or -1. */
function movedTo(old, i, now) {
  const me = old[i]; if (!me) return -1;
  const same = (a, b) => rowKey(a) === rowKey(b) || (nameOf(a) !== '' && nameOf(a) === nameOf(b) && old.filter(x => nameOf(x) === nameOf(a)).length === 1);
  /* Nothing came or went, and one row at most reads differently. If that one is
     this row it was renamed, unless its other cells say it is another row. */
  if (old.length === now.length) { const odd = old.map((_, k) => k).filter(k => !same(old[k], now[k]));
    if (!odd.length || (odd.length === 1 && (odd[0] !== i || ((me.pic || me.sp) && ['pic', 'sp', 'status'].every(k => me[k] === now[i][k]))))) return i; }
  /* Else by what it says; of several that say the same, the same one in order, as long as none of them came or went. */
  const nth = say => { const a = old.filter(x => say(x) === say(me)), b = now.filter(x => say(x) === say(me)); return a.length === b.length ? now.indexOf(b[a.indexOf(me)]) : -1; };
  const at = nth(rowKey); return at >= 0 || !nameOf(me) ? at : nth(nameOf);
}
/* The row in a page just read: its table, its place among the table's rows, and the row. */
function seek(w, page) {
  const like = t => t.heading === w.table.heading && t.head.join('|') === w.table.head.join('|'), all = page.tables.filter(like), t = all.find(x => x.block === w.table.block) || (all.length === 1 ? all[0] : null); if (!t || w.dead) return null;
  const now = page.file.get(t.block); let i = -1;
  if (w.all) i = movedTo(w.all, w.i, now);
  /* A new row, on the first read since it was placed. */
  else if (w.row !== undefined) { const mine = now.filter(x => nameOf(x) === nameOf(w)), here = mine.find(x => x.row === w.row) || (mine.length === 1 ? mine[0] : null); i = here ? now.indexOf(here) : -1; }
  return i < 0 ? null : {t, now, i, r: page.rows.find(x => x.block === t.block && x.row === now[i].row)};
}
function settle(w, hit) {
  if (w.all && w.all[w.i].task !== hit.now[hit.i].task) w.foreign++;   // not this page's doing: its own are written into `all` as they land
  w.table = hit.t; w.all = hit.now; w.i = hit.i; hit.r.who = w;
}
/* One it cannot place keeps what it knew: a late read may be older than the last write. */
const settleAll = page => whos.forEach(w => { const hit = w.n === page.number && seek(w, page); if (hit) settle(w, hit); });
function whoOf(r) {
  if (r.who) return r.who;
  const all = S.spage.file.get(r.block) || [], w = {n: S.spage.number, table: S.spage.tables.find(x => x.block === r.block), all, i: all.findIndex(x => x.row === r.row), foreign: 0};
  whos.add(w); return r.who = w;
}
let spageAsked = 0, spageKept = 0, landed = 0;   // `landed` counts this page's own row writes
async function loadSprintPage() {
  const list = await api('/api/sprints'); S.sprints = list;
  const today = iso(TODAY), dated = list.filter(s => s.window);
  const running = dated.find(s => s.window.start <= today && today < s.window.end);
  const next = dated.filter(s => s.window.start > today).sort((a, b) => a.window.start < b.window.start ? -1 : 1)[0];
  const n = list.some(s => s.number === st.spn) ? st.spn : (running || next || list[list.length - 1] || {}).number;
  /* Reads overlap and can answer out of order: an older answer never replaces a
     newer one, or the next edit would state a value that has gone. */
  const seq = ++spageAsked; let page = null, before;
  /* One asked before a write of ours landed may still have the old words: asked again. */
  if (n) do { before = landed; page = await api(`/api/sprints/${n}/page`); } while (before !== landed);
  if (seq > spageKept) { spageKept = seq; S.spage = page; if (page) { keepFileRows(page); settleAll(page); } saving.forEach(drawSaving);
    /* A figure is not typed in, so it need not wait for the caret to leave the table. */
    const bar = page && $('#spbar'); if (bar) bar.outerHTML = spBar(page); }
  if (!S.people.length) loadPeople().then(drawMentions);
  if (!S.statuses) api('/api/sprints/statuses').then(r => { S.statuses = r; }).catch(() => {});
  loadIssueCount();
}
const spMode = () => { const P = S.spage; if (!P) return 'during'; return st.smode || (P.mode === 'planning' ? 'planning' : 'during'); };
function spDates(P) {
  const W = P.window; if (!W) return 'No dates on the first line';
  const s = d(W.start), range = `${fmt(s)} → ${fmtY(d(W.end))}`;
  if (P.mode === 'planning') return `${range} · planning, starts ${inDays(days(TODAY, s))}`;
  if (P.mode === 'during') return `${range} · day ${P.day} of ${P.days}`;
  return `${range} · ended`;
}
function issuesLink(cls = '') {
  const I2 = S.issues; if (!I2 || !I2.on || I2.open == null) return '';
  return `<a class="${cls}" href="#/issues" data-k="sp-issues" data-tip="Read from the issue hosts just now; opens the Issues page">${cls === 'sig' ? `<span class="big">${I2.open}</span><span><b>open issues</b><small>${I2.partial ? 'some hosts did not say' : 'across the repositories'}</small></span>` : plural(I2.open, 'open issue')}</a>`;
}
/* A box for words: as tall as they are, so nothing typed is ever cut off. The
   copy behind it is what makes the height, and carries the chips on names. */
const wordBox = (attrs, text, cls = '') => `<span class="cw"><span class="nmirror" aria-hidden="true">${marked(text)}</span><textarea class="scell ${cls}" rows="1" ${attrs}>${esc(text)}</textarea></span>`;
/* The first line starts after the row's tag, whose width is only known once it is drawn. */
const tagRoom = () => $$('#view .tc').forEach(x => x.style.setProperty('--tag', x.firstElementChild.offsetWidth + 7 + 'px'));
const oneLine = t => t.replace(/\s*[\r\n]+\s*/g, ' ');
const setBox = (el, text) => { el.value = text; if (el.matches('textarea')) redrawBox(el); };
/* The row's tag carries what a deliverable's heading used to: its name, its phase, and at risk. */
function refTag(P, r) {
  const k = `${r.block}:${r.row}`, open = (cls, tip, text, label) => `<button type="button" class="${cls}" data-act="srlink" data-k="lk-${k}" aria-haspopup="listbox" aria-label="${esc(label)}" data-tip="${tip}">${text}</button>`;
  if (!r.linked && r.project_ref) { const name = r.project_name || `P-${r.project_ref}`, tip = r.project_name ? `For ${esc(name)}. Still extra work, still counted` : 'That project is not there any more', cls = `dchip ${r.project_name ? 'lv' : ''}`;
    return ownLive(r) ? open(cls, tip + '. Press to change it', `<span>${esc(name)}</span>`, `${r.task}: for ${name}. Change it`) : `<span class="${cls}" data-tip="${tip}. Written elsewhere in this row: change it in the editor"><span>${esc(name)}</span></span>`; }
  if (!r.linked) return open('xtag', 'Not linked to a deliverable: extra work, still counted. Press to link it, or to say which live project it was for', `extra${ic('chev', 11, 2.4)}`, `${r.task}: extra work. Link it to a deliverable`);
  const g = P.groups.groups.find(x => x.id === r.ref), risk = g && g.at_risk && r.state !== 'done', due = g && g.due ? d(g.due) : null, left = due ? days(TODAY, due) : 0;
  const when = due ? ` · phase ends ${fmt(due)}${risk ? left >= 0 ? `, ${plural(left, 'day')} left` : `, ${plural(-left, 'day')} ago` : ''}` : '';
  const tip = !g || g.missing ? 'Not in the plan any more' : `${esc(g.name)}${g.phase_name ? ` · ${esc(g.phase_name)}` : ''}${when}`, cls = `dchip ${risk ? 'risk' : ''}`, text = `D-${r.ref}${risk ? ' at risk' : ''}`;
  /* A reference written in another cell of the row is that cell's text, and is changed there. */
  return ownRef(r) ? open(cls, tip + '. Press to change it', text, `${r.task}: linked to D-${r.ref}. Change the deliverable`) : `<span class="${cls}" data-tip="${tip}. Written elsewhere in this row: change it in the editor">${text}</span>`;
}
const refTokens = (line, id) => (line.match(REF_TOKEN) || []).filter(x => /D-/.test(x) && +/\d+/.exec(x)[0] === id);
const liveTokens = (line, id) => (line.match(REF_TOKEN) || []).filter(x => x === `[#P-${id}]`), ownLive = r => liveTokens(r.task_raw.split(CELL_BREAK)[0], r.project_ref).length > 0;
const ownRef = r => refTokens(r.task_raw.split(CELL_BREAK)[0], r.ref).length > 0;
/* One line of the task cell each. A line naming a deliverable or checkpoint is
   shown and not ticked here: that tick belongs to the plan. */
const subIn = depth => Math.max(0, depth - 1) * 16;
function subRow(r, z) {
  const k = `${r.block}:${r.row}:${z.line}`, tied = z.refs.length > 0;
  return `<div class="sub" style="margin-left:${subIn(z.depth)}px">${z.done === null ? '<span class="dot">•</span>' : `<input type="checkbox" data-subtick="${k}" data-k="st-${k}" ${z.done ? 'checked' : ''} ${tied ? 'disabled' : ''} aria-label="${esc(z.text || 'Subtask')}">`}${z.refs.map(x => `<span class="dchip" data-tip="Ticked on the project, not here">${esc(x)}</span>`).join('')}${tied ? `<span class="subt">${esc(z.text)}</span>` : wordBox(`data-sub="${k}" data-k="su-${k}" data-was="${esc(z.text)}" aria-label="Subtask"`, z.text, z.done ? 'off' : '')}<button type="button" class="rx" tabindex="-1" data-act="srsubrm" data-at="${k}" aria-label="Remove ${esc(z.text || 'this line')}" data-tip="Remove">${ic('x', 14, 2)}</button></div>`;
}
/* A subtask being typed. Nothing is written until it has text, so leaving it empty leaves nothing behind. */
const draftFor = r => st.draft && st.draft.who === r.who ? st.draft : null;
const draftRow = g => `<div class="sub draft" style="margin-left:${subIn(g.depth)}px"><input type="checkbox" disabled tabindex="-1" aria-hidden="true">${wordBox('data-draft data-k="draft" placeholder="Subtask, then Enter" aria-label="New subtask"', g.text)}</div>`;
function subsOf(r) {
  const g = draftFor(r), out = r.subtasks.map(z => subRow(r, z) + (g && g.after === z.line ? draftRow(g) : ''));
  if (g && !r.subtasks.some(z => z.line === g.after)) out.push(draftRow(g));
  return out.length ? `<div class="subs">${out.join('')}</div>` : '';
}
/* A table that keeps time (unplanned work) says when, why, how long and what came of
   it. A cell of several lines is shown as lines, and goes back as the file writes them. */
const inLines = t => String(t || '').replace(/<br\s*\/?>/gi, '\n');
const dayText = v => /^\d{4}-\d\d-\d\d$/.test(v) && !isNaN(d(v)) ? fmt(d(v)) : v;
const dateCell = r => r.date_at < 0 ? '' : `<td><button type="button" class="dayb" data-act="srdate" data-sc="${r.block}:${r.row}:${r.date_at}:date" data-k="sc-${r.block}:${r.row}-d" data-was="${esc(r.date)}" aria-label="Date${r.date ? ': ' + esc(dayText(r.date)) : ''}">${esc(dayText(r.date)) || '–'}</button></td>`;
const timeCell = r => r.time_at < 0 ? '' : `<td>${wordBox(`data-sc="${r.block}:${r.row}:${r.time_at}:time" data-k="sc-${r.block}:${r.row}-h" data-was="${esc(r.time)}" placeholder="–" aria-label="Time taken"`, r.time)}${r.time_problem ? `<small class="picw" data-tip="Write 2h, 90 min or 1h 30m. A day is not read, because nothing says how long one is. The row still counts, with no hours.">${esc(r.time_problem)}</small>` : ''}</td>`;
function whyOf(r) {
  const box = (key, hint) => r[key + '_at'] < 0 ? '' : wordBox(`data-sc="${r.block}:${r.row}:${r[key + '_at']}:${key}" data-k="sc-${r.block}:${r.row}-${key}" data-was="${esc(inLines(r[key]))}" placeholder="${hint}" aria-label="${hint}"`, inLines(r[key]));
  const both = box('purpose', 'Purpose') + box('remarks', 'Impact or remarks'); return both ? `<div class="why">${both}</div>` : '';
}
/* Planned work's second line: how pressing it is and who reviews it, always there to
   fill in. The rest speaks up only when it has something to say, or is owed: a
   remark once written or while the task is blocked, the actual once it is done. */
const isSet = v => !!v && !/^high\s*\/\s*medium\s*\/\s*low$/i.test(v);   // the template's own prompt is no answer
const isStuck = s => SP_STATUS_CLS(s) === 'late', isDone = s => SP_STATUS_CLS(s) === 'ok', noteKey = r => `${r.block}:${r.row}:${r.task}`;
const prioText = v => /^[A-Z]+$/.test(v) ? v[0] + v.slice(1).toLowerCase() : v;
function moreOf(r) {
  if (MORE.every(x => !(r[x + '_at'] >= 0))) return '';
  const box = (key, hint, name = hint) => wordBox(`data-sc="${r.block}:${r.row}:${r[key + '_at']}:${key}" data-k="sc-${r.block}:${r.row}-${key}" data-was="${esc(inLines(r[key]))}" placeholder="${hint}" aria-label="${name}"`, inLines(r[key]));
  const set = isSet(r.priority), stuck = isStuck(r.status), noted = r.note_at >= 0 && (r.note || stuck || st.noteFor === noteKey(r));
  const line = [r.priority_at >= 0 && `<button type="button" class="prio ${set ? /^high/i.test(r.priority) ? 'hi' : 'set' : ''}" data-act="srprio" data-live="${cellName(r.block, r.row, r.priority_at)}" data-k="sc-${r.block}:${r.row}-priority" aria-haspopup="listbox" aria-label="Priority${set ? ': ' + esc(prioText(r.priority)) : ''}">${set ? esc(prioText(r.priority)) : 'Priority'}</button>`,
    r.reviewer_at >= 0 && `<span class="rvw ${r.reviewer ? '' : 'none'}">${r.reviewer ? '<i>review</i>' : ''}${box('reviewer', 'Reviewer')}</span>`,
    r.actual_at >= 0 && (r.actual || isDone(r.status)) && `<span class="rvw ${r.actual ? '' : 'none'}">${r.actual ? '<i>actual</i>' : ''}${box('actual', 'Actual')}</span>`,
    r.note_at >= 0 && !noted && `<button type="button" class="addnote" data-act="srnote" data-k="nt-${r.block}:${r.row}" aria-label="Add a remark to ${esc(r.task || 'this row')}" data-tip="Add a remark">${ic('note', 13, 2)}</button>`].filter(Boolean).join('');
  return `<div class="more">${line}</div>${noted ? `<div class="rmk ${stuck ? 'stuck' : ''}">${box('note', stuck ? 'What is it waiting for?' : 'Remark', 'Remarks')}</div>` : ''}`;
}
function prioPick(btn) {
  const r0 = rowOf(btn); if (!r0) { rowGone(); return; }
  const cur = isSet(r0.priority) ? r0.priority.toUpperCase() : '', known = ['HIGH', 'MEDIUM', 'LOW'];
  pick(btn, {opts: [...known, ...(cur && !known.includes(cur) ? [cur] : [])].map(v => ({v, label: prioText(v)})).concat({v: '', label: 'Not set'}), cur,
    onPick: v => { const r = rowOf(btn); if (!r) return rowGone(); if (v !== cur) sprintCell(r, 'priority', r0.priority, v, 'Priority', x => { x.priority = v; }); }});
}
/* A remark nobody has written yet: the box is there while somebody is in it. */
function openNote(r) {
  st.noteFor = noteKey(r); render(true); $(`[data-sc="${r.block}:${r.row}:${r.note_at}:note"]`)?.focus();
}
document.addEventListener('focusout', e => { if (!st.noteFor || !e.target.matches('[data-sc$=":note"]')) return;
  afterPress(() => { if (document.activeElement?.matches('[data-sc$=":note"]')) return; st.noteFor = ''; render(); }); });
function spRow(P, r, i) {
  const k = `${r.block}:${r.row}`, name = r.task || 'this row';
  return `<tr class="${r.linked ? '' : 'xrow'}" data-srow="${i}">${dateCell(r)}
    <td><div class="tc">${refTag(P, r)}${wordBox(`data-sc="${k}:${r.task_at}:task" data-k="sc-${k}-t" data-was="${esc(r.task)}" placeholder="Name this task" aria-label="Task"`, r.task, 'st')}</div>
      ${whyOf(r)}${moreOf(r)}${subsOf(r)}</td>
    <td>${wordBox(`data-sc="${k}:${r.pic_at}:pic" data-k="sc-${k}-p" data-was="${esc(r.pic)}" placeholder="—" aria-label="PIC" ${r.pic_problem ? 'aria-invalid="true"' : ''}`, r.pic)}${r.pic_problem ? `<small class="picw" data-tip="Counts for nobody in the year review until it adds up">${esc(r.pic_problem)}</small>` : ''}</td>
    ${r.points_at >= 0 ? `<td><input class="scell num" data-sc="${k}:${r.points_at}:sp" data-k="sc-${k}-s" data-was="${esc(r.sp_raw)}" value="${esc(r.sp_raw)}" placeholder="–" aria-label="SP"></td>` : ''}${timeCell(r)}
    ${r.status_at >= 0 ? `<td><button type="button" class="px ${statusCls(r.status)} ${isSaid(r.status) ? 'said' : ''}" data-act="srstatus" data-i="${i}" data-k="sc-${k}-st">${esc(inLines(r.status) || 'No status')}</button></td>` : ''}
    <td class="rxc"><button type="button" class="rx add" tabindex="-1" data-act="srsub" data-k="ss-${k}" aria-label="Add a subtask to ${esc(name)}" data-tip="Add a subtask">${ic('plus', 15, 2)}</button><button type="button" class="rx" tabindex="-1" data-act="srrm" aria-label="Remove ${esc(name)} from this sprint" data-tip="Remove from this sprint">${ic('x', 15, 2)}</button></td></tr>`;
}
/* A row being named. As with a subtask, the file has nothing of it until it has
   text: no filler to delete, and one left empty leaves nothing behind. */
const newRowIn = block => st.newrow && st.newrow.n === S.spage.number && st.newrow.block === block ? st.newrow : null;
const newRowTr = (g, at) => { const later = (kind, name) => `<td><button type="button" class="later" tabindex="-1" data-act="srnewto" data-to="${kind}" aria-label="${name} of the new task">–</button></td>`;
  return `<tr class="xrow newrow">${at.date >= 0 ? `<td><span class="dayb">${newDay() ? esc(dayText(newDay())) : '–'}</span></td>` : ''}<td><div class="tc"><span class="xtag">extra</span>${wordBox('data-newrow data-k="newrow" placeholder="What is the task?" aria-label="New task"', g.text, 'st')}</div></td>${later('pic', 'PIC')}${at.sp >= 0 ? later('sp', 'SP') : ''}${at.time >= 0 ? later('time', 'Time taken') : ''}${at.status >= 0 ? later('status', 'Status') : ''}<td class="rxc"></td></tr>`; };
/* Rows whose save failed while the next one was already open, and words typed for
   a row that has gone since (`why`): those stay in sight to be copied. One whose table
   has gone is shown under the first, so it is never out of sight. */
const unsavedRows = (P, s) => st.unsaved.map((g, i) => g.n === P.number && (g.block === s.block || (s === P.sections[0] && !P.sections.some(x => x.block === g.block)))
  ? `<div class="gnote" role="alert" data-k="unsaved-${i}"><span>Not saved: “${esc(g.text)}”${g.why ? ` ${esc(g.why)}` : ''}.</span>${g.why ? '' : `<button type="button" class="linkb" data-act="srretry" data-i="${i}" data-block="${s.block}">Try again</button>`}<button type="button" class="linkb" data-act="srforget" data-i="${i}">Drop it</button></div>` : '').join('');
/* The table's own Total row (amendment 11): the file says which columns, and the
   sum is of this one table. It is no task, and nothing reads it. */
const sumText = c => `<span data-sum="${c.c}">Σ ${esc(c.sum)}</span>${`<small class="skipped" data-skip="${c.c}" ${c.skipped ? '' : 'hidden'} data-tip="Not plain numbers, so left out of the sum">${c.skipped} skipped</small>`}`;
function totalTr(t) {
  const T = t.total, sp = t.positions.sp, rest = T.columns.filter(c => c.c !== sp && c.sum !== null), own = T.columns.find(c => c.c === sp);
  return `<tr class="tot" data-tot="${t.block}"><td ${t.positions.date >= 0 ? 'colspan="2"' : ''}><button type="button" class="totb" data-act="srtotal" data-block="${t.block}" data-k="srtotal-${t.block}" aria-haspopup="menu" aria-label="Total: choose what it sums">Total${ic('chev', 12, 2.2)}</button>${rest.map(c => `<span class="oth">${esc(c.name)} ${sumText(c)}</span>`).join('')}</td><td></td>${own ? `<td class="n">${own.sum !== null ? sumText(own) : `<button type="button" class="linkb" data-act="srsum" data-block="${t.block}" data-c="${sp}">Sum</button>`}</td>` : ''}${t.positions.time >= 0 ? '<td></td>' : ''}${t.positions.status >= 0 ? '<td></td>' : ''}<td class="rxc"><button type="button" class="rx" tabindex="-1" data-act="srtotrm" data-block="${t.block}" aria-label="Remove the Total row" data-tip="Remove the total">${ic('x', 15, 2)}</button></td></tr>`;
}
/* Kept up with the typing, as the editor does: scaled to whole numbers, so 0.1 + 0.2 is 0.3. */
function liveTotal(block) {
  const box = $(`[data-tot="${block}"]`), t = S.spage.tables.find(x => x.block === block), sum = box && box.querySelector(`[data-sum="${t.positions.sp}"]`); if (!sum) return;
  const all = $$(`#view [data-sc^="${block}:"][data-sc$=":sp"]`).map(x => x.value.trim()).filter(Boolean), nums = all.filter(x => PLAIN.test(x)), scale = 10 ** Math.max(0, ...nums.map(x => (x.split('.')[1] || '').length));
  sum.textContent = `Σ ${nums.reduce((a, x) => a + Math.round(x * scale), 0) / scale}`;
  const skip = box.querySelector(`[data-skip="${t.positions.sp}"]`); skip.textContent = `${all.length - nums.length} skipped`; skip.hidden = all.length === nums.length;
}
const PLAIN = /^-?\d+(?:\.\d+)?$/;
/* The file's own sections, projects as parents inside each (amendment 20). An
   empty one is drawn too, so there is always somewhere to put unplanned work. */
function spSections(P) {
  if (!P.sections.length) return `<p class="empty1">No task table in this file. <a class="linkb" href="/classic#/sprint/${P.number}">Open it in the editor</a></p>`;
  return `<p class="keys"><span><kbd>Enter</kbd> subtask</span><span><kbd>Shift</kbd> <kbd>Enter</kbd> next task</span><span><kbd>@</kbd> name someone</span><span><kbd>↑</kbd> <kbd>↓</kbd> move</span><span><kbd>Backspace</kbd> removes an empty one</span></p>` + P.sections.map(s => {
    const t = P.tables.find(x => x.block === s.block), at = t.positions, g = newRowIn(s.block), total = t.total && t.total.on, cols = 3 + (at.sp >= 0) + (at.status >= 0) + (at.date >= 0) + (at.time >= 0), n = s.extra.length + s.projects.reduce((a, g) => a + g.rows.length, 0);
    const draw = ats => ats.map(i => spRow(P, P.rows[i], i)).join('');
    const parents = s.projects.map(g => `<tr class="grp" data-k="grp-${s.block}-${g.id ?? 'gone'}"><td colspan="${cols}">${g.missing ? '<b>Not in the plan any more</b>' : `<a href="#/project/${g.id}"><b>${esc(g.name)}</b></a>`} <span class="muted">· ${plural(g.rows.length, 'task')}</span>${g.at_risk ? ` · <span class="late">${g.at_risk} at risk</span>` : ''}</td></tr>${draw(g.rows)}`).join('');
    const extra = s.extra.length || g ? (s.projects.length ? `<tr class="grp x" data-k="grp-${s.block}-extra"><td colspan="${cols}">Not linked to a project</td></tr>` : '') + draw(s.extra) + (g ? newRowTr(g, at) : '') : '';
    return `<section class="sptab" data-sec="${s.block}"><h2>${esc(sectionName(s.heading) || 'Tasks')}<span class="cnt">${n}</span></h2>
      ${n || g ? `<table class="spt rows ${at.date >= 0 ? 'dated' : ''}"><thead><tr>${at.date >= 0 ? '<th class="d">Date</th>' : ''}<th>Task</th><th class="p">PIC</th>${at.sp >= 0 ? '<th class="n">SP</th>' : ''}${at.time >= 0 ? '<th class="h">Time</th>' : ''}${at.status >= 0 ? '<th class="s">Status</th>' : ''}<th class="x"></th></tr></thead><tbody>${parents}${extra}</tbody>${total ? `<tfoot>${totalTr(t)}</tfoot>` : ''}</table>` : '<p class="empty1">Nothing here yet.</p>'}${unsavedRows(P, s)}
      <button type="button" class="linkb addrow" data-act="sradd" data-block="${s.block}" data-k="sradd-${s.block}">${ic('plus', 14, 2)}Add row</button>${n && !total && at.sp >= 0 ? `<button type="button" class="linkb addrow quiet" data-act="srtotadd" data-block="${s.block}" data-k="srtotadd-${s.block}">Σ Add total</button>` : ''}</section>`; }).join('');
}
function spBar(P) {
  const L = P.split.linked_sp, X = P.split.extra_sp, T = P.split.sp;
  return `<div id="spbar"><div class="lbar" data-k="sp-bar" data-tip="SP in this file only: rows linked to a deliverable against extra work. Not a capacity, never added across sprints"><i class="a" style="width:${T ? L / T * 100 : 0}%"></i><i class="x" style="width:${T ? X / T * 100 : 0}%"></i></div>
    <p class="lleg">${T ? `<b data-k="sp-total">${T} SP in this sprint</b><span>${L} SP toward projects · ${X} SP extra</span>` : 'No SP written in this file yet'}</p></div>`;
}
function spPlanning(P) {
  const cap = capacityBlock(P);
  return `${spBar(P)}<div class="spwrap"><div>${spSections(P)}${cap}</div>${dueSoonPanel(P)}</div>`;
}
function dueSoonPanel(P) {
  const ds = P.due_soon, end = P.window ? add(d(P.window.end), -1) : TODAY;
  const ph = ds.phases.map(q => { const late = q.days < 0, un = q.unplanned.length;
    const note = `${late ? `ended ${fmt(d(q.due))}, ${plural(-q.days, 'day')} ago` : `ends ${fmt(d(q.due))}`} · ${un ? `${plural(un, 'deliverable')} in no sprint` : q.open ? 'all planned ✓' : q.any === false ? 'no deliverables' : 'every deliverable ticked'}`;
    return `<div class="dsi" data-k="ds-${q.id}"><a href="#/project/${q.project_id}?phase=${q.id}"><b>${esc(q.name)}</b> · ${esc(q.project_name)}</a><div class="m ${un || late ? 'late' : 'okk'}">${note}</div>
      ${q.unplanned.map(z => `<div class="dsd">${dchip(z.id)}<span>${esc(z.name)}</span><button type="button" class="linkb" data-act="sraddref" data-d="${z.id}" data-k="sraddref-${z.id}">${ic('plus', 13, 2)}Add row</button></div>`).join('')}</div>`; }).join('');
  const ms = ds.checkpoints.map(m => `<div class="dsi"><a href="#/project/${m.project_id}"><b>◆ ${esc(m.name)}</b> · ${esc(m.project_name)}</a><div class="m warn">checkpoint due ${fmt(d(m.target))}${m.after_end > 0 ? `, ${plural(m.after_end, 'day')} after` : d(m.target) <= end ? ', inside the sprint' : ''}</div></div>`).join('');
  const isl = issuesLink();
  return `<aside class="sppanel" id="duesoon"><h3>Due soon</h3><p class="s" data-tip="A reminder: it raises no priority and adds nothing by itself">Ends before this sprint does, or within a week after</p>
    ${ph + ms || '<p class="m muted">Nothing due before this sprint ends.</p>'}${isl ? `<div class="dsi"><b>Issues</b><div class="m">${isl}</div></div>` : ''}</aside>`;
}
function spDuring(P) {
  const G = P.groups, W = P.window, end = W ? add(d(W.end), -1) : TODAY;
  const sp = P.split, isl = issuesLink('sig');
  const tp = P.touches.map(q => { const due = q.due ? d(q.due) : null, over = q.slip > 0, late = due && due < TODAY && q.status !== 'done', starts = q.start && W && q.start > W.start && q.start < W.end;
    return `<div class="dsi" data-k="tp-${q.id}"><a href="#/project/${q.project_id}?phase=${q.id}"><b>${esc(q.name)}</b> · ${esc(q.project_name)}</a><div class="m ${over || late ? 'late' : ''}">${starts ? `starts ${fmt(d(q.start))} · ` : ''}${due ? `ends ${fmt(due)}` : 'not dated'}${over ? ` · ${q.slip} d over its first promise` : ''}${q.status === 'done' ? ' · done' : ''}</div></div>`; }).join('');
  return `<div class="sigband s4 ${isl ? '' : 's3'}">
      <div class="sig" data-k="sp-days"><span class="big">${P.day}<small>/${P.days}</small></span><span><b>days</b><small>${P.mode === 'ended' ? 'ended' : `ends ${fmt(end)}`}</small></span></div>
      <div class="sig" data-k="sp-done"><span class="big">${sp.sp_done}<small>/${sp.sp}</small></span><span><b>SP done</b><small>this file only</small></span></div>
      <div class="sig ${G.at_risk ? 'red' : 'calm'}" data-k="sp-risk" data-tip="A deliverable whose phase ends by this sprint's end, with a row here not done. Read from the rows; moves nothing"><span class="big">${G.at_risk}</span><span><b>${G.at_risk === 1 ? 'deliverable' : 'deliverables'} at risk</b><small>${G.groups.length - G.at_risk} on track</small></span></div>
      ${isl}</div>
    ${spBar(P)}
    <div class="spwrap"><div>${spSections(P)}</div>
    <aside class="sppanel" id="touches"><h3>Phases this sprint touches</h3><p class="s">Their end dates; nothing here moves a date.</p>${tp || '<p class="m muted">No linked or running phase.</p>'}</aside></div>`;
}
/* ---------- what the file asks (amendment 25) ----------
 * A bold label is a question, and its answer goes back at that label. Which ones
 * are drawn is the server's say, from what stands beside them; a heading is only
 * a title here. Nothing is filled in or added up for anybody. */
st.labHeld = {}; st.closing = {};
const labKey = (heading, z) => `${S.spage.number}|${heading}|${z.label}|${z.nth}`;
const labAttrs = (heading, z) => `data-lab="${esc(z.label)}" data-lh="${esc(heading)}" data-ln="${z.nth}" data-k="lab-${esc(heading)}-${esc(z.label)}-${z.nth}" data-live="sprint:${S.spage.number}:${z.block}:cell:${esc(z.label)}:${z.nth}" data-was="${esc(z.value)}" aria-label="${esc(z.label)}"`;
function labBox(heading, z, hint, cls = '') {
  const mine = st.labHeld[labKey(heading, z)];
  return `<textarea class="lab grow ${cls}" rows="1" ${z.list ? 'data-one' : ''} ${labAttrs(heading, z)} placeholder="${esc(hint)}">${esc(mine === undefined ? z.value : mine)}</textarea>
    ${mine === undefined ? '' : `<div class="gnote" role="alert"><span>Not saved: somebody changed this first. Theirs reads “${esc(z.value) || 'nothing'}”.</span><button type="button" class="linkb" data-act="labmine" data-key="${esc(labKey(heading, z))}">Save mine over it</button><button type="button" class="linkb" data-act="labtheirs" data-key="${esc(labKey(heading, z))}">Keep theirs</button></div>`}`;
}
const isGoalLabel = z => z.label.trim().toLowerCase() === 'sprint goal';
function goalBlock(P, planning) {
  const G = P.goal_labels;
  /* Written some other way in the file, or asked nowhere in it. */
  if (!G) return `<div class="spgoal"><small>Sprint goal</small>${P.goal ? esc(P.goal) : labBox('', {label: 'Sprint Goal', nth: 0, value: '', block: 0}, 'What should this sprint achieve? One sentence.', 'big')}</div>`;
  const main = G.items.find(isGoalLabel), rest = G.items.filter(z => z !== main && (planning || z.value || st.labHeld[labKey(G.heading, z)] !== undefined));
  return `<div class="spgoal"><small>Sprint goal</small>${labBox(G.heading, main, 'What should this sprint achieve? One sentence.', 'big')}</div>
    ${rest.length ? `<div class="spasks">${rest.map(z => `<div><small>${esc(z.label)}</small>${labBox(G.heading, z, '–')}</div>`).join('')}</div>` : ''}`;
}
/* A small table of words: the summary's carry over, and the available days. */
const gridBox = (block, r, c, text, name, hint = '–') => `<textarea class="scell grid grow" rows="1" data-grid="${block}:${r}:${c}" data-k="gr-${block}:${r}:${c}" data-live="${cellName(block, r, c)}" data-was="${esc(inLines(text))}" placeholder="${esc(hint)}" aria-label="${esc(name)}">${esc(inLines(text))}</textarea>`;
/* Folded while there is nothing in it and the sprint is still on: ten empty lines are not news. */
const closingOpen = (P, g) => st.closing[g.heading] ?? (P.mode === 'ended' || g.items.some(z => z.kind === 'label' ? z.value || st.labHeld[labKey(g.heading, z)] !== undefined : z.kind === 'table' && z.rows.some(r => r.some(c => c.trim()))));
function closingBlock(g) {
  if (!closingOpen(S.spage, g)) return `<section class="sptab closing" data-k="closing-${esc(g.heading)}"><button type="button" class="foldh" data-act="closing" data-h="${esc(g.heading)}" data-k="clfold-${esc(g.heading)}" aria-expanded="false">${ic('chev', 16, 2)}<h2>${esc(sectionName(g.heading))}</h2></button></section>`;
  const items = g.items.map(z => {
    if (z.kind === 'title') return `<h3>${esc(z.title)}</h3>`;
    if (z.kind === 'label') return `<div class="ask"><span>${esc(z.label)}</span><div>${labBox(g.heading, z, '–')}</div></div>`;
    const said = z.rows.map((r, i) => [r, i]).filter(([r]) => r.some(c => c.trim())), next = z.rows.findIndex((r, i) => !r.some(c => c.trim()) && i > (said.length ? said[said.length - 1][1] : -1)), open = st.gridNew === z.block && next >= 0 ? [...said, [z.rows[next], next]] : said;
    return `${open.length ? `<table class="spt words"><thead><tr>${z.head.map(h => `<th>${esc(h.replace(/\*/g, ''))}</th>`).join('')}</tr></thead><tbody>${open.map(([r, i]) => `<tr>${z.head.map((h, c) => `<td>${gridBox(z.block, i, c, r[c] || '', h)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : ''}<button type="button" class="linkb addrow" data-act="gridadd" data-block="${z.block}" data-k="gridadd-${z.block}">${ic('plus', 14, 2)}Add row</button>`;
  }).join('');
  return `<section class="sptab closing" data-k="closing-${esc(g.heading)}"><button type="button" class="foldh" data-act="closing" data-h="${esc(g.heading)}" data-k="clfold-${esc(g.heading)}" aria-expanded="true">${ic('chev', 16, 2)}<h2>${esc(sectionName(g.heading))}</h2></button>${items}</section>`;
}
/* The grid's own row as it was drawn goes along, so a row that moved refuses the write. */
const gridRow = (P, block, r) => { const t = P.closing.flatMap(g => g.items).find(z => z.kind === 'table' && z.block === block); if (t) return {head: t.head, row: t.rows[r] || [], name: c => t.head[c]};
  const p = P.capacity.find(c => c.block === block && c.row === r), head = P.capacity_table && P.capacity_table.head; if (!p || !head) return null;
  const row = []; [['person_at', 'person'], ['available_at', 'available'], ['leave_at', 'leave'], ['notes_at', 'notes']].forEach(([at, k]) => { if (p[at] >= 0) row[p[at]] = p[k]; }); return {head, row, name: c => `${head[c]} of ${p.person}`}; };
let askQueue = Promise.resolve();
/* What this page itself wrote, by cell: the next cell of a row was drawn before the last one landed. */
const gridWrote = new Map();
const asking = job => askQueue = askQueue.then(job).then(refresh);
function writeGrid(el) {
  const [block, r, c] = el.dataset.grid.split(':').map(Number), P = S.spage, n = P.number, g = gridRow(P, block, r), text = el.value.trim().replace(/\s*\n\s*/g, '<br>');
  if (el.value.trim() === el.dataset.was.trim()) return; if (!g) return rowGone();
  const was = g.row[c] || '', at = i => `${n}:${block}:${r}:${i}`, known = (i, x) => { const w = gridWrote.get(at(i)); return w && w.from === x ? w.to : x; };
  const put = async (a, z) => { await api(`/api/sprints/${n}/cells`, {method: 'PATCH', body: {at: block, head: g.head, cells: [{r, c, expect: a, text: z}, ...Object.entries(g.row).filter(([i]) => +i !== c).map(([i, x]) => ({r, c: +i, expect: known(i, x), text: known(i, x)}))]}}); gridWrote.set(at(c), {from: a, to: z}); };
  el.dataset.was = el.value;
  return asking(async () => { try { await put(was, text); toast(`${g.name(c)} saved.`, () => put(text, was)); } catch (e) { if (e.status === 409 && text) wordsLeft(n, block, inLines(text), `as ${g.name(c)}`); else fail(e); } });
}
const labelPut = (n, body) => api(`/api/sprints/${n}/label`, {method: 'PATCH', body});
function writeLabel(el, over = null) {
  const n = S.spage.number, {lab: label, lh: heading, ln, was} = el.dataset, nth = +ln, text = el.value.trim(), expect = over ?? was, key = labKey(heading, {label, nth}), add = !S.spage.goal_labels && isGoalLabel({label});
  if (text === expect.trim()) { if (st.labHeld[key] !== undefined) { delete st.labHeld[key]; refresh(); } return; }
  st.labHeld[key] === undefined || (st.labHeld[key] = text); el.dataset.was = text;
  return asking(async () => { try { await labelPut(n, {heading, label, nth, expect, text, add}); delete st.labHeld[key];
      toast(`${label} saved.`, add ? null : () => labelPut(n, {heading, label, nth, expect: text, text: expect})); }
    catch (e) { if (e.status === 409) { st.labHeld[key] = text; toast(`Not saved: somebody changed ${label} first.`, null, 'bad'); } else fail(e); } });
}
const labelOf = key => $$('#view [data-lab]').find(x => labKey(x.dataset.lh, {label: x.dataset.lab, nth: +x.dataset.ln}) === key);
/* The people of the capacity table: one more, or one fewer. The file's first empty line is used first. */
async function addPersonRow(btn) {
  await loadPeople(); const t = S.spage.capacity_table, n = S.spage.number, at = t.head.findIndex(h => /^person$/i.test(h.replace(/\*/g, '').trim())), here = new Set(S.spage.capacity.map(c => c.person.replace(/^@/, '').toLowerCase()));
  pick(btn, {opts: S.people.filter(x => !here.has(x.handle.toLowerCase())).map(x => ({v: x.handle, label: x.handle, html: who(x.handle), sub: x.display_name || ''})), cur: '', free: true, ph: 'Who is in this sprint?', onPick: v => { if (!v) return; const name = '@' + String(v).replace(/^@/, '');
    asking(async () => { try { const undo = await reshape(n, t.block, (rows, width) => { const free = rows.findIndex(r => !r.some(c => c.trim())), row = Array(width).fill(''); row[at] = name; if (free >= 0) rows[free] = row; else rows.push(row); return rows; }); toast(`${name} added.`, undo); } catch (e) { fail(e); } }); }});
}
function dropPersonRow(b) {
  const p = S.spage.capacity.find(c => c.block === +b.dataset.block && c.row === +b.dataset.row), n = S.spage.number; if (!p) return;
  asking(async () => { try { const undo = await reshape(n, p.block, rows => { const i = (rows[p.row] || [])[p.person_at]?.trim() === p.person ? p.row : -1; if (i < 0) throw new ApiError(409, 'That table changed since this was drawn. Nothing was removed.'); rows.splice(i, 1); return rows; }); toast(`${p.person} removed from this sprint's days.`, undo); } catch (e) { fail(e); } });
}
function capacityBlock(P) {
  if (!P.capacity_table) return '';
  const has = k => P.capacity.some(c => c[k + '_at'] >= 0), box = (c, k, hint) => c[k + '_at'] >= 0 ? gridBox(c.block, c.row, c[k + '_at'], c[k], `${hint} of ${c.person}`) : '';
  return `<section class="sptab" data-k="capacity"><h2>Capacity</h2>${P.capacity.length ? `<table class="spt cap"><thead><tr><th class="pn">Person</th><th class="dy">Available days</th>${has('leave') ? '<th class="lv">Leave</th>' : ''}${has('notes') ? '<th>Notes</th>' : ''}<th>Open rows</th><th class="x"></th></tr></thead><tbody>${P.capacity.map(c => `<tr><td>${esc(c.person)}</td><td>${box(c, 'available', 'Available days')}</td>${has('leave') ? `<td>${box(c, 'leave', 'Leave')}</td>` : ''}${has('notes') ? `<td>${box(c, 'notes', 'Notes')}</td>` : ''}<td class="op">${c.open.length ? esc(c.open.join(', ')) : '<span class="muted">none yet</span>'}</td><td class="rxc"><button type="button" class="rx" tabindex="-1" data-act="caprm" data-block="${c.block}" data-row="${c.row}" aria-label="Remove ${esc(c.person)}" data-tip="Remove from this sprint's days">${ic('x', 15, 2)}</button></td></tr>`).join('')}</tbody></table>` : '<p class="empty1">Nobody here yet.</p>'}
    <button type="button" class="linkb addrow" data-act="capadd" data-k="capadd">${ic('plus', 14, 2)}Add a person</button></section>`;
}
/* The whole file, or the template, as text. Saved whole, and refused if it changed
   since it was read: what was typed stays in the box until its owner lets it go. */
async function asText(path, title, sub) {
  let f; try { f = await api(path); } catch (e) { return fail(e); }
  $('#layer').innerHTML = `<div class="veil" data-leave></div><form class="rdlg astext" role="dialog" aria-modal="true" aria-label="${esc(title)}" id="astext"><button type="button" class="x" data-leave aria-label="Close">${ic('x', 18)}</button>
    <h2>${esc(title)}</h2><p class="sub">${sub}</p><textarea id="astextbox" spellcheck="false" aria-label="${esc(title)}"></textarea><p class="err" id="ferr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" id="astextagain" hidden>Read it again</button><button type="button" class="ghost" data-leave data-cancel>Cancel</button><button class="btn" type="submit">Save</button></div></form>`;
  const box = $('#astextbox'), err = $('#ferr'), again = $('#astextagain'); let asked = false; box.value = f.text; box.focus(); box.setSelectionRange(0, 0); box.scrollTop = 0;
  const base = () => f.text.replace(/\r\n/g, '\n');
  $$('#astext [data-leave], .veil[data-leave]').forEach(b => b.onclick = () => { if (box.value !== base() && !asked) { asked = true; err.textContent = 'What you changed is not saved. Close again to drop it.'; return; } close(); });
  box.oninput = () => { asked = false; };
  again.onclick = async () => { try { f = await api(path); box.value = f.text; err.textContent = ''; again.hidden = true; } catch (e) { err.textContent = e.message; } };
  $('#astext').onsubmit = async e => { e.preventDefault(); if (box.value === base()) return close();
    try { const was = f.text, r = await api(path, {method: 'PUT', body: {text: box.value, mtime: f.mtime}}); close(); toast('Saved.', () => api(path, {method: 'PUT', body: {text: was, mtime: r.mtime}})); refresh(); }
    catch (x) { if (x.status === 409) { err.textContent = 'Somebody changed the file while you had it open, so nothing was saved. Copy what you need from here, then read it again.'; again.hidden = false; } else err.textContent = x.message; } };
}
/* ---------- earlier versions, in words (amendment 25) ----------
 * One entry is what its saves changed: the copy taken before them against the
 * next one. It names who saved, never who wrote which cell. */
const histTime = at => { const w = new Date(at); return `${String(w.getHours()).padStart(2, '0')}:${String(w.getMinutes()).padStart(2, '0')}`; };
const histDay = at => { const w = new Date(at), t = when(at); return /ago$/.test(t) ? fmtY(new Date(w.getFullYear(), w.getMonth(), w.getDate())) : t[0].toUpperCase() + t.slice(1); };
const histWho = a => { const n = a.map(x => x || 'Somebody'); return n.length < 3 ? n.join(' and ') : `${n[0]}, ${n[1]} and ${plural(n.length - 2, 'other')}`; };
function histSays(v) {
  if (!v.snapshot || !v.counts) return 'The copy is no longer kept';
  const c = v.counts, tasks = [[c.changed, 'changed'], [c.added, 'added'], [c.removed, 'removed']].filter(x => x[0]).map(([k, w], i) => i ? `${k} ${w}` : `${plural(k, 'task')} ${w}`);
  return [...tasks, ...(c.other ? [tasks.length ? 'and more in the file' : 'Something besides the tasks'] : [])].join(', ') || 'Nothing that shows';
}
const histCell = v => esc(inLines(v).replace(/\[#([DMP]-\d+)\]/g, '$1')) || '<i>empty</i>';
const histMove = (k, was, now) => `<div class="hc"><span>${esc(k)}</span><span>${was || now ? `<del>${histCell(was)}</del><b aria-hidden="true">→</b><ins>${histCell(now)}</ins>` : ''}</span></div>`;
const histWord = {added: 'Added', removed: 'Removed'};
function histRow(x, i) {
  const back = x.back, said = x.cells.filter(c => c.was || c.now), gone = x.kind !== 'changed';
  const body = gone ? `<div class="hc"><span class="tag ${x.kind === 'added' ? 'ok' : 'late'}">${histWord[x.kind]}</span><span class="muted">${said.slice(1).map(c => histCell(c.now || c.was)).filter(v => !/^high \/ medium/i.test(v)).join(' · ')}</span></div>` : said.map(c => histMove(c.column.replace(/\*/g, ''), c.was, c.now)).join('');
  /* Changed again since: said before it is written over. */
  const moved = back && back.can && back.now ? x.cells.filter(c => back.now[c.c] !== c.now) : [];
  return `<div class="hx"><div class="hn"><b>${esc(x.name) || 'Unnamed task'}</b>${x.task ? '' : `<span class="muted">${esc(sectionName(x.section))}</span>`}${back && back.can ? `<button type="button" class="linkb" data-hback="${i}">${x.kind === 'removed' ? 'Put this task back' : 'Put these back'}</button>` : ''}</div>${body}
    ${moved.map(c => `<p class="hnote">${esc(c.column)} was changed again since: it reads “${histCell(back.now[c.c])}” now.</p>`).join('')}${back && !back.can ? `<p class="hnote">${esc(back.why)}</p>` : ''}</div>`;
}
async function historyDlg() {
  const n = S.spage.number, path = `/api/sprints/${n}/history`; let list;
  try { list = (await api(path + '?words=true')).versions; } catch (e) { return fail(e); }
  const day = v => histDay(v.at), kept = list.filter(v => v.snapshot && v.counts);
  $('#layer').innerHTML = `<div class="veil" data-close></div><div class="rdlg hist" role="dialog" aria-modal="true" aria-label="Earlier versions of Sprint ${n}"><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>Earlier versions of Sprint ${n}</h2><p class="sub">Who saved and what changed, newest first. Nothing changes until you put something back.</p>
    ${list.length ? `<div class="hcols"><div class="hl" role="group" aria-label="Versions">${list.map((v, i) => `${i && day(list[i - 1]) === day(v) ? '' : `<p>${esc(day(v))}</p>`}<button type="button" data-hv="${i}" ${v.snapshot && v.counts ? '' : 'disabled'}><b>${esc(histWho(v.authors))}</b><span class="t">${histTime(v.at)}</span><small>${esc(histSays(v))}</small></button>`).join('')}</div><div class="hr" id="histbody" aria-live="polite"></div></div>` : '<p class="muted" style="margin-top:16px">No save recorded yet. The next one starts it.</p>'}
    <div class="foot"><span class="err" id="ferr" role="alert"></span><button type="button" class="ghost" data-close>Close</button><button type="button" class="btn soft" id="histall" hidden>Put the whole sprint back to before this</button></div></div>`;
  let read = null, cur = null, asked = 0, sure = false; const body = $('#histbody'), all = $('#histall'), err = $('#ferr');
  const open = async v => {
    const seq = ++asked; let r; try { r = await api(`${path}/${v.snapshot}`); } catch (e) { if (seq === asked) body.innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
    if (seq !== asked) return; read = r; cur = v; sure = false; err.textContent = ''; all.hidden = false; all.textContent = 'Put the whole sprint back to before this';
    $$('#layer [data-hv]').forEach(b => b.setAttribute('aria-pressed', list[+b.dataset.hv] === v));
    const w = r.words, lines = r.change.map(l => l.kind === 'skip' ? `<span class="sk">… ${plural(l.hidden, 'line')} the same</span>` : `<span class="${l.kind}">${l.kind === 'add' ? '+' : l.kind === 'drop' ? '−' : ' '} ${esc(l.text) || ' '}</span>`).join('');
    body.innerHTML = `<p class="muted">${esc(histWho(v.authors))}, ${esc(when(v.at))} at ${histTime(v.at)}${v.saves > 1 ? ` · ${v.saves} saves` : ''}</p>${w.rows.map((x, i) => histRow(x, i)).join('')}${w.answers.map(a => `<div class="hx"><div class="hn"><b>${esc(a.label)}</b></div>${histMove('', a.was, a.now)}</div>`).join('')}
      ${w.other ? '<p class="hnote top">Something else in the file changed too: its lines are below.</p>' : ''}${!w.rows.length && !w.answers.length && !w.other ? '<p class="muted">These saves left the file as it was.</p>' : ''}<details class="hraw"><summary>Show the file’s own lines</summary><div>${lines}</div></details>`;
    body.scrollTop = 0;
    body.querySelectorAll('[data-hback]').forEach(b => b.onclick = async () => { const x = w.rows[+b.dataset.hback]; b.disabled = true;
      try { await api(`${path}/${v.snapshot}/row`, {method: 'POST', body: {table: x.table, row: x.row, columns: x.back.columns, expect: x.back.now}}); close(); toast(`“${x.name}” is as it was before ${histTime(v.first_at)}. The history can undo this too.`); refresh(); }
      catch (e) { if (e.status === 409) { await open(v); err.textContent = 'That task changed while you were reading, so nothing was put back. It is read again now.'; } else { b.disabled = false; err.textContent = e.message; } } });
  };
  /* The whole file takes everybody's later work with it, so it says so and asks once more. */
  all.onclick = async () => { const later = list.indexOf(cur);
    if (!sure) { sure = true; err.textContent = later ? `This also drops ${plural(later, 'later version')} of everybody's work. Press again to do it.` : 'Press again to put the whole file back.'; all.textContent = 'Yes, put it back'; return; }
    all.disabled = true; try { await api(`/api/sprints/${n}/restore`, {method: 'POST', body: {name: cur.snapshot, mtime: read.mtime}}); close(); toast(`Sprint ${n} is as it was before ${histTime(cur.first_at)}. The history can undo this too.`); refresh(); } catch (e) { err.textContent = e.message; all.disabled = false; if (e.status === 409) { const v = cur; await open(v); err.textContent = 'The sprint changed while you were reading. Nothing was put back.'; } } };
  $$('#layer [data-hv]').forEach(b => b.onclick = () => open(list[+b.dataset.hv]));
  if (kept[0]) open(kept[0]); $('#layer [data-hv]:not([disabled])')?.focus();
}
function sprintMenu(btn) {
  menu(btn, [['Edit the file as text…', 'srtext'], ['Edit the template…', 'srtemplate']]);
}
function sprintView() {
  const P = S.spage;
  if (!P) return `<div class="page wide"><div class="crumb">Sprint</div><h1 class="title">No sprint yet</h1><p class="lede">A sprint is a markdown file; the first one starts from the template.</p><p style="margin-top:20px"><button type="button" class="btn" data-act="srnew" data-k="srnew">${ic('plus', 16, 2)}New sprint</button></p></div>`;
  const mode = spMode();
  return `<div class="page wide spage">
    <div class="crumb">Sprint</div>
    <div class="sphead"><div><h1 class="title"><button type="button" class="sppick" data-act="sppick" data-k="sppick" aria-haspopup="listbox" aria-label="Sprint ${P.number}, choose another sprint">Sprint ${P.number}${ic('chev', 24, 2.2)}</button></h1><p class="dates">${esc(spDates(P))}</p></div>
      <div class="sptools">
        <a class="ghost" href="/classic#/sprint/${P.number}" data-k="speditor" data-tip="The same file in the classic Sprint tab">Open in classic ↗</a>
        <button type="button" class="ghost" data-act="srhist" data-k="srhist" data-tip="Who changed what in this sprint, and a way back">History</button>
        <button type="button" class="ghost" data-act="srmenu" data-k="srmenu" aria-haspopup="menu" aria-label="More for this sprint">${ic('more', 18)}</button>
        <button type="button" class="btn" data-act="srnew" data-k="srnew">${ic('plus', 16, 2)}New sprint</button></div></div>
    <div class="seg spmode" role="group" aria-label="Mode"><button type="button" data-smode="planning" aria-pressed="${mode === 'planning'}">Planning</button><button type="button" data-smode="during" aria-pressed="${mode === 'during'}">During the sprint</button></div>
    ${goalBlock(P, mode === 'planning')}
    ${mode === 'planning' ? spPlanning(P) : spDuring(P)}
    ${P.closing.map(closingBlock).join('')}
    ${sprintIssues()}
  </div>`;
}

/* A choice's due note: how far off its phase ends, and whether any row plans it. */
function dueNote(c) {
  if (c.days == null) return {t: `phase not dated${c.planned ? '' : ' · not planned'}`, cls: ''};
  const t = `phase ${c.days < 0 ? `ended ${plural(-c.days, 'day')} ago` : c.days === 0 ? 'ends today' : `ends in ${c.days} d`}${c.planned ? '' : ' · not planned'}`;
  return {t, cls: !c.planned && c.days <= 14 ? 'late' : ''};
}
/* The title is the way to another sprint: newest first, each with its dates and where it stands. */
const sprintState = s => { if (!s.window) return ''; const t = iso(TODAY), next = (S.sprints || []).filter(x => x.window && x.window.start > t).sort((a, b) => a.window.start < b.window.start ? -1 : 1)[0];
  return t >= s.window.end ? 'ended' : t >= s.window.start ? 'current' : next && next.number === s.number ? 'next' : 'later'; };
function sprintPick(btn) {
  const tag = {current: 'ok', next: 'date', later: 'plain', ended: 'plain'};
  pick(btn, {cur: S.spage.number, ph: 'Which sprint?', onPick: v => { location.hash = '#/sprint/' + v; },
    opts: [...S.sprints].reverse().map(s => { const k = sprintState(s); return {v: s.number, label: `Sprint ${s.number} ${k}`,
      html: `<b class="spn">Sprint ${s.number}</b><span class="muted small2">${s.window ? `${fmt(d(s.window.start))} → ${fmtY(d(s.window.end))}` : 'no dates'}</span>${k ? `<span class="px ${tag[k]}">${k}</span>` : ''}`}; })});
}
/* Which deliverable a row serves: the project first, then what is open in it, by
   phase. Typing searches every project's; extra work leads the list of a linked row. */
function linkRow(btn) {
  const r0 = rowOf(btn); if (!r0) { rowGone(); return; }
  const C = S.spage.choices, L = S.spage.live_projects || [], tagged = r0.linked || r0.project_ref; if (!C.length && !L.length && !tagged) { toast('No open deliverable or live project to link to yet. Add one on a project first.'); return; }
  const extra = tagged ? [{v: 'extra', label: "No deliverable, it's extra work", html: `<span class="pko x"><span class="xtag">extra</span><span class="pkn">No deliverable, it's extra work</span></span>`}] : [];
  /* A project people use: what the work was for, when no deliverable was (amendment 24). */
  const lives = L.map(p => ({v: 'P' + p.id, label: p.name, group: 'Live projects', html: `<span class="pko">${liveDot}<span class="pkn">${esc(p.name)}</span><span class="pkd">live</span></span>`}));
  const one = (c, note, where) => ({v: c.id, label: `D-${c.id} ${c.name} ${c.project_name} ${c.phase_name}`, html: `<span class="pko">${dchip(c.id)}<span class="pkn">${esc(c.name)}${where ? `<small>${esc(c.project_name)} · ${esc(c.phase_name)}</small>` : ''}</span><span class="pkd ${note.cls}">${esc(note.t)}</span></span>`});
  const projects = () => ({at: extra.length, opts: [...extra, ...[...new Set(C.map(c => c.project_id))].map(id => { const mine = C.filter(c => c.project_id === id), p = projectById(id);
    return {label: mine[0].project_name, go: () => inside(id), html: `<span class="pko">${p ? pie(p, 14) : ''}<span class="pkn">${esc(mine[0].project_name)}</span><span class="pkd">${plural(mine.length, 'deliverable')}</span>${ic('chev', 14, 2)}</span>`}; }), ...lives]});
  const inside = id => { const mine = C.filter(c => c.project_id === id), top = [...extra, {label: 'All projects', go: projects, html: `<span class="pko back">${ic('chev', 14, 2)}<b>${esc(mine[0].project_name)}</b><span class="pkd">All projects</span></span>`}];
    return {back: projects, at: top.length + Math.max(0, mine.findIndex(c => c.id === r0.ref)), opts: [...top, ...mine.map(c => ({...one(c, c.planned ? {t: '', cls: ''} : {t: 'not planned', cls: dueNote(c).cls}), group: `${esc(c.phase_name)}<span class="${c.days !== null && c.days < 0 ? 'late' : ''}">${esc(dueNote({...c, planned: true}).t)}</span>`}))]}; };
  const g = r0.linked && S.spage.groups.groups.find(x => x.id === r0.ref), home = g && C.some(c => c.project_id === g.project_id);
  pick(btn, {...(home ? inside(g.project_id) : projects()), all: [...extra, ...C.map(c => one(c, dueNote(c), true)), ...lives], cur: r0.ref ?? (r0.project_ref ? 'P' + r0.project_ref : null), ph: L.length ? 'Search deliverables and live projects' : 'Search every deliverable', onPick: v => {
    const r = rowOf(btn); if (!r) return rowGone(); if (v === r.ref || (!r.linked && v === 'P' + r.project_ref)) return;
    const forLive = String(v)[0] === 'P' && L.find(p => 'P' + p.id === v), old = line => [...(r.ref === null ? [] : refTokens(line, r.ref)), ...(r.project_ref ? liveTokens(line, r.project_ref) : [])];
    taskLine(r, 0, line => [old(line).reduce((t, x) => t.replace(x, ''), line).replace(/\s+/g, ' ').trim(), v === 'extra' ? '' : forLive ? `[#P-${forLive.id}]` : `[#D-${v}]`].filter(Boolean).join(' '),
      v === 'extra' ? `“${r.task}” is extra work now.` : forLive ? `“${r.task}” is for ${forLive.name}.` : `“${r.task}” linked to D-${v}.`);
  }});
  const dd = $('#pk .dd'); if (dd) { dd.classList.add('linkpick'); place(btn, dd); }
}
/* One table's rows, changed and put back whole, guarded by the table as it was
   read a moment before. Answers with its own Undo. */
async function reshape(n, block, change) {
  const f = await api(`/api/sprints/${n}`), b = f.blocks[block], T = b && b.table;
  if (!T) throw new ApiError(409, 'That table moved. Reload and try again.');
  const width = Math.max(T.head.length, ...T.rows.map(r => r.length)), rows = change(T.rows.map(r => [...r, ...Array(width - r.length).fill('')]), width);
  const raw = (await api('/api/sprints/table', {method: 'POST', body: {head: T.head, align: T.align || [], rows}})).blocks[0].raw;
  const put = (a, z) => api(`/api/sprints/${n}/blocks`, {method: 'PATCH', body: {at: block, expect: [a], blocks: [{raw: z}]}});
  await put(b.raw, raw); return () => put(raw, b.raw);
}
/* Writes a row where the file has room for one now, and says where. Adding
   replaces nothing, so losing that place to somebody else means looking again. */
async function placeRow(n, was, text, day = newDay()) {
  const block = was.block, head = was.head;
  for (let go = 0; ; go++) try {
    const t = (await api(`/api/sprints/${n}/page`)).tables.find(x => x.block === block);
    if (!t || t.heading !== was.heading || t.head.join('|') !== head.join('|')) throw new ApiError(410, 'That table moved. Try again.');
    const {row, blank} = t.next, at = t.positions, cells = [[Math.max(0, at.task), text], ...(at.status >= 0 ? [[at.status, 'Not Started']] : []), ...(at.date >= 0 && day ? [[at.date, day]] : [])];
    if (!blank) await reshape(n, block, (rows, width) => { const fresh = Array(width).fill(''); cells.forEach(([c, x]) => { fresh[c] = x; }); rows.splice(row, 0, fresh); return rows; });
    else {
      const old = (await api(`/api/sprints/${n}`)).blocks[block].table.rows[row] || [];   // what the row says already stays
      await api(`/api/sprints/${n}/cells`, {method: 'PATCH', body: {at: block, head, cells: cells.filter(([c], i) => !i || !String(old[c] || '').trim()).map(([c, x]) => ({r: row, c, expect: '', text: x}))}});
    }
    return row;
  } catch (e) { if (e.status !== 409 || go > 3) throw e; }
}
/* Unplanned work is written down on the day it comes up, so its row starts with today,
   while today is in the sprint. It is a cell like any other, and can be changed. */
const newDay = () => { const w = S.spage && S.spage.window, t = iso(TODAY); return w && w.start <= t && t < w.end ? t : ''; };
/* The row is on the page before the file has it, so the next key can go on into it.
   If it lands on another line than was thought, everything holding it follows. */
function putRow(block, text) {
  const P = S.spage, n = P.number, t = P.tables.find(x => x.block === block), at = t.positions;
  const r = {block, row: t.next.row, task_at: Math.max(0, at.task), pic_at: at.pic, points_at: at.sp, status_at: at.status, task: text, task_raw: text, subtasks: [], pic: '', pic_problem: '', sp: null, sp_raw: '', status: at.status >= 0 ? 'Not Started' : '', state: 'open', ref: null, refs: [], linked: false,
    ...Object.fromEntries([...TIMED, ...MORE].flatMap(x => [[x + '_at', at[x]], [x, '']])), time_problem: ''};
  if (at.date >= 0) r.date = newDay();
  const w = r.who = {n, table: t, all: null, i: -1, task: text, foreign: 0}; whos.add(w);
  const one = {n, who: w, add: page => { const s = page.sections.find(x => x.block === block); if (!s || page.rows.some(x => x.who === w || (x.block === block && x.row === r.row))) return;
    s.extra.push(page.rows.push(r) - 1); const next = page.tables.find(x => x.block === block).next; if (next.row === r.row) next.row++; }};
  saving.add(one); one.add(P);
  taskQueue = taskQueue.then(async () => { r.row = w.row = await placeRow(n, t, text); })
    .catch(e => { r.row = -1; w.dead = true; fail(e); if (!st.newrow && S.spage && S.spage.number === n) st.newrow = {n, block, text}; else st.unsaved.push({n, block, text}); })   // still there to try again, the next row being open or not
    .then(() => { saving.delete(one); return refresh(); });
  return r;
}
const taskBox = r => $(`[data-sc="${r.block}:${r.row}:${r.task_at}:task"]`);
function openNewRow(block) {
  const g = newRowIn(block); if (!g || g.text.trim()) { keepNewRow(); st.newrow = {n: S.spage.number, block, text: ''}; render(true); }
  $('[data-newrow]')?.focus();
}
/* What was typed becomes a row, drawn where it was typed; nothing typed leaves nothing. */
function keepNewRow() {
  const g = st.newrow, tr = $('tr.newrow'); st.newrow = null; if (!g) return null;
  const text = oneLine(g.text).trim(); if (!text || !S.spage || S.spage.number !== g.n) { tr && tr.remove(); return null; }
  const r = putRow(g.block, text); if (tr) { tr.outerHTML = spRow(S.spage, r, S.spage.rows.indexOf(r)); tagRoom(); }
  return r;
}
/* On to another cell of the row being named: it is written first, or, with no name yet, asked for one. */
function newRowTo(kind) {
  const r = st.newrow && st.newrow.text.trim() ? keepNewRow() : null; if (!r) { $('[data-newrow]')?.focus(); return; }
  const tr = taskBox(r).closest('tr'), to = kind === 'status' ? tr.querySelector('[data-act="srstatus"]') : tr.querySelector(`[data-sc$=":${kind}"]`);
  if (to) { to.focus(); if (kind === 'status') statusPick(to); }
}
function dropNewRow() { const g = st.newrow; st.newrow = null; render(true); if (g) $(`[data-k="sradd-${g.block}"]`)?.focus(); }
/* From the Due soon panel: linked from the start, named after its deliverable. */
const addLinked = (block, ref, name) => taskQueue = taskQueue.then(async () => {
  const row = await placeRow(S.spage.number, S.spage.tables.find(x => x.block === block), `${name} [#D-${ref}]`);
  toast(`Task added, linked to D-${ref}. Name the work.`); await load(); render(true);
  const box = $(`[data-sc^="${block}:${row}:"][data-sc$=":task"]`); if (box) { box.focus(); box.select(); }
}).catch(fail);
/* The Total row (amendment 11), written as the editor writes it: a new one sums
   the columns that are mostly numbers already, and taking it away takes the row. */
const tableAt = block => S.spage.tables.find(x => x.block === block);
const totalJob = (block, msg, job) => taskQueue = taskQueue.then(async () => { const n = S.spage.number, undo = await job(n, tableAt(block)); toast(msg, undo); }).catch(fail).then(refresh);
/* With its label, unchanged: a row come between would otherwise take the sum. */
const totalCell = async (n, t, c, expect, text) => { const put = (a, z) => api(`/api/sprints/${n}/cells`, {method: 'PATCH', body: {at: t.block, head: t.head, cells: [{r: t.total.row, c, expect: a, text: z}, ...(c ? [{r: t.total.row, c: 0, expect: t.total.label, text: t.total.label}] : [])]}}); await put(expect, text); return () => put(text, expect); };
const addTotal = block => totalJob(block, 'Total added.', (n, t) => t.total ? totalCell(n, t, 0, t.total.label, '**Total**')
  : reshape(n, block, (rows, width) => [...rows, Array.from({length: width}, (_, c) => { const said = rows.map(r => r[c].trim()).filter(Boolean), k = said.filter(x => PLAIN.test(x)).length; return c ? k > said.length - k ? '0' : '' : '**Total**'; })]));
const dropTotal = block => totalJob(block, 'Total removed.', (n, t) => reshape(n, block, rows => { if (!/^\**total\**$/i.test(rows[t.total.row]?.[0].trim())) throw new ApiError(409, 'That table changed since this was drawn. Nothing was removed.'); rows.splice(t.total.row, 1); return rows; }));
function sumColumn(block, c) {
  const col = tableAt(block).total.columns.find(x => x.c === c), on = col.sum === null;
  return totalJob(block, `${col.name} ${on ? 'is summed' : 'is not summed any more'}.`, (n, t) => totalCell(n, t, c, col.text, on ? '0' : ''));
}
function totalMenu(btn) {
  const block = +btn.dataset.block, t = tableAt(block), at = c => `data-block="${block}" data-c="${c}"`;
  menu(btn, [...t.total.columns.filter(c => c.sum !== null || c.numbers || c.c === t.positions.sp).map(c => [`${c.sum !== null ? 'Stop summing' : 'Sum'} ${c.name}`, 'srsum', at(c.c)]), '-', ['Remove the total', 'srtotrm', at(0)]]);
}
/* The row an element was drawn for. Rows are addressed by position, and removing
   one moves the rest, so the task it was drawn with has the last word. Rows with
   no name yet all share one, so those are told apart by their PIC and SP. */
function rowOf(el) {
  const tr = el.closest('[data-srow]'), box = tr && tr.querySelector('[data-sc$=":task"]'); if (!box) return null;
  const [block, row] = box.dataset.sc.split(':').map(Number), rows = S.spage.rows.filter(x => x.block === block), name = box.dataset.was;
  const drawn = kind => tr.querySelector(`[data-sc$=":${kind}"]`)?.dataset.was, like = x => x.task === name && (!!name || ((drawn('pic') ?? x.pic) === x.pic && (drawn('sp') ?? x.sp_raw) === x.sp_raw && (drawn('time') ?? x.time) === x.time));
  const here = rows.find(x => x.row === row); if (here && like(here)) return here;
  const same = rows.filter(like); return same.length === 1 ? same[0] : null;
}
function rowGone() { toast('That row was moved or removed since this was drawn. Try again.', null, 'bad'); refresh(); }
/* The same, with something typed: it is kept under the table until somebody drops it. */
function wordsLeft(n, block, text, where, clash = false) {
  st.unsaved.push({n, block, text, why: clash ? where : `${where}, which was moved or removed meanwhile`});
  toast(clash ? `Not saved: “${text}”. Somebody changed that first.` : `Not saved: “${text}”. Its row was moved or removed meanwhile.`, null, 'bad');
}
/* Every write to a row waits its turn: two lines of one cell are one guarded
   value, so the second must state what the first one left. */
let taskQueue = Promise.resolve();
function queueWrite(r, draw, job, typed) {
  const w = whoOf(r), one = {n: w.n, who: w, foreign: w.foreign, draw}, name = r.task || 'an unnamed task'; saving.add(one); drawSaving(one);
  return taskQueue = taskQueue.then(() => job(one)).catch(e => { if (e.lost && typed) wordsLeft(one.n, w.table.block, typed[0], `${typed[1]} “${name}”`); else if (e.status === 409 && typed) wordsLeft(one.n, w.table.block, typed[0], `${typed[1]} “${name}”: somebody changed it first`, true); else fail(e); }).then(() => { saving.delete(one); return refresh(); });
}
/* Writes one cell of the row `one` was typed for, wherever that row is by now.
   `say` is given the row as the file has it and answers {k, expect, text}, or
   nothing to write. The row's other cells go along unchanged, and those of any
   row that reads the same: each is guarded, so a row that moves between this read
   and the write refuses it, and it is looked for again. */
const nowhere = () => Object.assign(new ApiError(409, 'That row was moved or removed meanwhile. Nothing was written.'), {lost: true});
async function writeRow(one, say) {
  const w = one.who; let refused = null;
  for (let go = 0; ; go++) {
    const page = keepFileRows(await api(`/api/sprints/${w.n}/page`)), hit = seek(w, page); if (!hit) throw nowhere();
    settleAll(page); const {t, now, i, r} = hit, me = now[i], cell = say(r, one); if (!cell) return null;
    if (refused && me[cell.k] !== cell.expect.trim()) throw refused;   // that cell itself was changed: a true conflict
    const cells = now.filter(x => rowKey(x) === rowKey(me)).flatMap(x => CELLS.filter(k => colOf(r, k) >= 0 && !(x === me && k === cell.k)).map(k => ({r: x.row, c: colOf(r, k), expect: x[k], text: x[k]})));
    try { await api(`/api/sprints/${w.n}/cells`, {method: 'PATCH', body: {at: t.block, head: t.head, cells: [{r: me.row, c: colOf(r, cell.k), expect: cell.expect, text: cell.text}, ...cells]}}); }
    catch (e) { if (e.status !== 409 || go > 3) throw e; refused = e; continue; }
    /* A read that came in while this was on its way may have given the row the words it had before. */
    landed++; me[cell.k] = cell.text.trim(); if (w.all[w.i]) w.all[w.i][cell.k] = me[cell.k]; return cell;
  }
}
/* An Undo takes its turn too, or it could pass a write to the same row. */
const undoCell = (one, cell) => () => { const back = taskQueue.then(() => writeRow(one, () => ({k: cell.k, expect: cell.text, text: cell.expect}))); taskQueue = back.catch(() => {}); return back; };
/* One cell, through the editor's cell route: only that cell is guarded and written. */
function writeSprintCell(el) {
  const [block, , , kind] = el.dataset.sc.split(':'), was = el.dataset.was ?? '', lines = ['purpose', 'remarks', 'note', 'actual'].includes(kind), val = lines ? el.value.trim() : oneLine(el.value).trim(); if (val === was.trim()) return;
  if (kind === 'task' && !val) { setBox(el, was); return; }
  const r = rowOf(el); if (!r) { if (val) wordsLeft(S.spage.number, +block, val, kind === 'task' ? 'as the name of a task' : `as ${SC_NAME[kind]} of “${el.closest('[data-srow]').querySelector('[data-sc$=":task"]').dataset.was || 'an unnamed task'}”`); else rowGone(); refresh(); return; }
  el.dataset.was = val;
  if (kind === 'task') return taskLine(r, 0, line => { const toks = line.match(REF_TOKEN) || []; return [toks.reduce((v, x) => v.replace(x, ''), val).trim(), ...toks].join(' ').trim(); }, 'Task saved.', x => { x.task = val; }, was, [val, 'as the name of']);
  if (kind === 'sp') return sprintCell(r, 'sp', was, val, 'SP', x => { x.sp_raw = val; });
  /* Shown as lines, held as the file has them: what is stated is the file's own spelling. */
  const text = lines ? val.replace(/\s*\n\s*/g, '<br>') : val, held = lines && inLines(r[kind]) === was ? r[kind] : was;
  return sprintCell(r, kind, held, text, SC_NAME[kind], x => { x[kind] = text; if (kind === 'time') x.time_problem = ''; });
}
const SC_NAME = {pic: 'PIC', sp: 'SP', status: 'Status', date: 'Date', time: 'Time', purpose: 'Purpose', remarks: 'Remarks', reviewer: 'Reviewer', priority: 'Priority', note: 'Remarks', actual: 'Actual'};
function dayPick(btn) {
  const was = btn.dataset.was; if (!rowOf(btn)) { rowGone(); return; }
  pickDate(btn, {cur: /^\d{4}-\d\d-\d\d$/.test(was) ? was : '', clear: true, onPick: v => { const r = rowOf(btn); if (!r) return rowGone(); if (v !== was) sprintCell(r, 'date', was, v, 'Date', x => { x.date = v; }); }});
}
function sprintCell(r, k, expect, text, name, draw) {
  return queueWrite(r, draw, async one => { const cell = await writeRow(one, () => ({k, expect, text})); toast(`${name} saved.`, undoCell(one, cell)); }, [text || 'an empty cell', `as ${name} of`]);
}
/* The task cell as its lines and the `<br>`s between them; whatever `edit` leaves
   alone goes back exactly as it was read. `at` is the line it is about and `said`
   what that read: if somebody else changed the cell meanwhile, the line is looked
   for by its words, and `edit` is given where it is now. */
function taskEdit(r, edit, msg, draw = () => {}, at = 0, said = null, typed = null) {
  return queueWrite(r, draw, async one => {
    const cell = await writeRow(one, now => {
      let line = at;
      if (said !== null && one.who.foreign !== one.foreign) {
        const all = [{line: 0, text: now.task}, ...now.subtasks], like = all.filter(z => plainText(z.text) === plainText(said) && (z.line === 0) === (at === 0)), hit = like.find(z => z.line === at) || (like.length === 1 ? like[0] : null);
        if (!hit) throw nowhere(); line = hit.line;
      }
      const was = now.task_raw, parts = was.split(/(<br\s*\/?>)/i); edit(parts, line); one.was = was;
      const text = parts.join(''); return text === was ? null : {k: 'task', expect: was, text};
    });
    if (cell) toast(msg, undoCell(one, cell));
  }, typed);
}
const taskLine = (r, at, change, msg, draw, said = null, typed = null) => taskEdit(r, (p, line) => { if (p[line * 2] !== undefined) p[line * 2] = change(p[line * 2]); }, msg, draw, at, said, typed);
const lineAt = v => +v.split(':')[2];
function writeSub(el) {
  const was = el.dataset.was, val = oneLine(el.value).trim(); if (val === was.trim()) return;
  if (!val) { setBox(el, was); return; }
  /* A line is addressed by position too: somebody may have added one above it. */
  const r = rowOf(el), near = r ? r.subtasks.filter(z => z.text === was) : [], line = near.find(z => z.line === lineAt(el.dataset.sub)) || (near.length === 1 ? near[0] : null); if (!line) { wordsLeft(S.spage.number, +el.dataset.sub.split(':')[0], val, 'as a subtask'); refresh(); return; }
  const at = line.line;
  el.dataset.was = val;
  return taskLine(r, at, line => LINE_HEAD.exec(line)[1] + val, 'Subtask saved.', x => { const z = x.subtasks.find(y => y.line === at); if (z) z.text = val; }, was, [val, 'as a subtask of']);
}
function tickSub(el) {
  const at = lineAt(el.dataset.subtick), on = el.checked, r = rowOf(el), said = r && (r.subtasks.find(z => z.line === at) || {}).text; if (!r) { rowGone(); return; }
  return taskLine(r, at, line => line.replace(/☐|☑|\[[ xX]\]/, x => x[0] === '[' ? (on ? '[x]' : '[ ]') : on ? '☑' : '☐'), on ? 'Subtask ticked.' : 'Subtask unticked.', x => { const z = x.subtasks.find(y => y.line === at); if (z) z.done = on; }, said ?? null);
}
/* A new line goes under the one it was asked from, past that one's own children. */
function openDraft(r, from = null) {
  const all = r.subtasks; let i = from === null ? all.length - 1 : all.findIndex(z => z.line === from);
  const near = from === null ? all.find(z => z) : all[i];
  if (from !== null) while (all[i + 1] && all[i + 1].depth > near.depth) i++;
  st.draft = {n: S.spage.number, who: whoOf(r), after: i >= 0 ? all[i].line : 0, like: near ? near.line : 0, depth: near ? near.depth : 1, box: !near || near.done !== null, text: ''};
  render(true); $('[data-draft]')?.focus();
}
function saveDraft(g) {
  const val = oneLine(g.text).trim(), r = S.spage && S.spage.number === g.n && S.spage.rows.find(x => x.who === g.who); if (!val) return null;
  if (!r) { wordsLeft(g.n, g.who.table.block, val, 'as a subtask'); return null; }
  const at = g.after + 1, over = r.subtasks.find(z => z.line === g.after);
  taskEdit(r, (p, after) => { const head = g.like ? LINE_HEAD.exec(p[(g.like + after - g.after) * 2] || '')[1].replace('☑', '☐').replace(/\[[xX]\]/, '[ ]') : ''; p.splice(after * 2 + 1, 0, '<br>', (head.trim() ? head : '  ☐ ') + val); }, 'Subtask added.',
    x => { x.subtasks.forEach(z => { if (z.line >= at) z.line++; }); const i = x.subtasks.findIndex(z => z.line > at), z = {line: at, depth: g.depth, done: g.box ? false : null, text: val, refs: []}; i < 0 ? x.subtasks.push(z) : x.subtasks.splice(i, 0, z); }, g.after, over ? over.text : null, [val, 'as a subtask of']);
  return at;
}
function removeSub(el, at) {
  const r = rowOf(el); if (!r) { rowGone(); return; }
  taskEdit(r, (p, line) => p.splice(line * 2 - 1, 2), 'Subtask removed.', x => { x.subtasks = x.subtasks.filter(z => z.line !== at); x.subtasks.forEach(z => { if (z.line > at) z.line--; }); }, at, (r.subtasks.find(z => z.line === at) || {}).text ?? null);
}
/* Takes the row out of this sprint's file and nothing else: the deliverable it
   served stays in the plan. The page takes no typing meanwhile, because every
   row under it is about to move up. */
function removeRow(el) {
  if (tableHeld(el)) return;
  const boxes = $$('#view [data-sc$=":task"]'), at = boxes.indexOf(el.closest('[data-srow]').querySelector('[data-sc$=":task"]')), view = $('#view');
  keepNewRow(); view.inert = true; st.draft = null;
  return taskQueue = taskQueue.then(async () => {
    const n = S.spage.number, r = rowOf(el); if (!r) return rowGone();
    const undo = await reshape(n, r.block, rows => {
      if (CELLS.some(k => colOf(r, k) >= 0 && ((rows[r.row] || [])[colOf(r, k)] || '').trim() !== cellOf(r, k))) throw new ApiError(409, 'That row changed since this was drawn. Nothing was removed.');
      const [gone] = rows.splice(r.row, 1); if (!rows.some(x => !/^\**total\**$/i.test(x[0].trim()))) rows.unshift(gone.map(() => ''));   // a table keeps a row to write in
      return rows; });
    toast(`“${r.task || 'Unnamed task'}” removed from Sprint ${n}.`, undo);
  }).catch(fail).then(async () => { await load(); view.inert = false; render(true); const left = $$('#view [data-sc$=":task"]'); (left[Math.max(0, at - 1)] || $('[data-act="sradd"]'))?.focus(); });
}
function statusPick(btn) {
  const r0 = rowOf(btn); if (!r0) { rowGone(); return; }
  const seen = (S.statuses || []).map(s => s.value), opts = [...new Set(['Not Started', 'Development', 'PR Review', 'Testing', 'Done', 'Blocked', ...seen])].map(v => ({v, label: inLines(v).replace(/\n/g, ' · ')}));
  pick(btn, {opts, cur: r0.status, free: true, ph: 'Pick, or type a status', onPick: v => { const r = rowOf(btn); if (!r) return rowGone(); if (v !== r0.status) sprintCell(r, 'status', r0.status, v, 'Status', x => { x.status = v; }), isStuck(v) && r.note_at >= 0 && !r.note && openNote(r); }});
}
/* ---------- the keyboard on the Sprint page ----------
 * As in the classic editor's cells: Enter on a task opens a line under it, Enter
 * on a line opens the next, Enter on an empty one is the way out. Shift+Enter is
 * a new task, blank, in the same table. Backspace takes away what is already
 * empty. The arrows go through a box's own lines first, then on to the next box. */
const SPKIND = ['[data-sc$=":task"], #view [data-sub], #view [data-draft], #view [data-newrow]', ...['pic', 'sp', 'time', 'purpose', 'remarks', 'reviewer', 'note', 'actual'].map(x => `[data-sc$=":${x}"]`)];
/* Whether the caret is on the first line of a box, or on its last. */
function edgeLine(el, down) {
  if (!el.matches('textarea')) return true;
  const here = charRect(el, down ? el.selectionEnd : el.selectionStart), edge = charRect(el, down ? el.value.length : 0);
  return Math.abs(here.top - edge.top) < here.height / 2;
}
document.addEventListener('keydown', e => {
  const el = e.target; if (e.isComposing || !el.matches || !el.matches('#view .spt.rows .scell')) return;
  if (e.ctrlKey || e.metaKey || e.altKey) { if (e.key === 'Enter') e.preventDefault(); return; }
  if (el.matches('[data-grid]')) return;
  const k = e.key, draft = el.matches('[data-draft]'), fresh = el.matches('[data-newrow]'), sub = el.matches('[data-sub]'), task = el.matches('[data-sc$=":task"]');
  const take = () => { e.preventDefault(); e.stopPropagation(); };
  const field = (tr, i) => { const next = [...tr.querySelectorAll('[data-sc$=":pic"], [data-sc$=":sp"], [data-sc$=":time"], [data-act="srstatus"]')][i]; if (next) { next.focus(); next.select && next.select(); } else el.blur(); };
  if (k === 'ArrowDown' || k === 'ArrowUp') {
    const down = k === 'ArrowDown'; if (e.shiftKey || !edgeLine(el, down)) return;
    const set = SPKIND.find(x => el.matches(x.replace(/#view /g, ''))), all = $$('#view ' + set), to = all[all.indexOf(el) + (down ? 1 : -1)];
    take(); if (!to) return;
    arrowed = true; to.focus(); arrowed = false; const at = down ? 0 : to.value.length; to.setSelectionRange(at, at); return;
  }
  if (k === 'Enter' && e.shiftKey) {
    const block = fresh ? st.newrow.block : (rowOf(el) || {}).block, g = st.draft; take(); if (block === undefined) return rowGone();
    if (draft) { st.draft = null; saveDraft(g); } else if (!fresh) el.blur();
    openNewRow(block); return;
  }
  if (fresh && (k === 'Enter' || k === 'Escape' || (k === 'Backspace' && !e.repeat && el.value === ''))) {
    take(); const all = $$('#view ' + SPKIND[0]), back = k === 'Backspace' && all[all.indexOf(el) - 1], key = back && back.dataset.k, r = k === 'Enter' ? keepNewRow() : null;
    if (r) { openDraft(r); return; }
    dropNewRow(); if (key) $(`[data-k="${CSS.escape(key)}"]`)?.focus(); return;
  }
  if (fresh && k === 'Tab' && !e.shiftKey && el.value.trim()) { take(); newRowTo('pic'); return; }
  if (k === 'Enter' && draft) {
    const g = st.draft, tr = el.closest('[data-srow]'), at = saveDraft(g); take();
    if (at === null) { st.draft = null; el.closest('.sub').remove(); field(tr, 0); return; }
    st.draft = {...g, after: at, like: at, text: ''}; render(true); $('[data-draft]')?.focus(); return;
  }
  if (k === 'Enter' && (task || sub)) {
    const at = sub ? lineAt(el.dataset.sub) : null, r = rowOf(el); take(); if (!r) return rowGone();
    el.blur(); openDraft(r, at); return;
  }
  if (k === 'Enter' && el.matches('[data-sc$=":reviewer"], [data-sc$=":note"], [data-sc$=":actual"]')) { take(); el.blur(); return; }
  if (k === 'Enter') { take(); field(el.closest('[data-srow]'), el.matches('[data-sc$=":pic"]') ? 1 : 2); return; }
  if (k === 'Escape' && draft) { const box = el.closest('[data-srow]').querySelector('[data-sc$=":task"]'); take(); st.draft = null; el.closest('.sub').remove(); box.focus(); return; }
  if (k === 'Backspace' && !e.repeat && el.value === '' && (draft || sub || task)) {
    take();
    if (task) { removeRow(el); return; }
    const all = $$('#view ' + SPKIND[0]), back = all[all.indexOf(el) - 1], key = back && back.dataset.k;
    if (draft) st.draft = null; else removeSub(el, lineAt(el.dataset.sub));
    render(true); if (key) $(`[data-k="${CSS.escape(key)}"]`)?.focus();
  }
}, true);
let arrowed = false;
/* An empty PIC cell offers names as it is entered, unless the arrows are only passing through. */
document.addEventListener('focusin', e => { if (!arrowed && e.target.matches && e.target.matches(PIC_BOX) && !e.target.value.trim()) mentionAsk(e.target); });
document.addEventListener('input', e => { const el = e.target;
  if (el.matches('[data-draft]') && st.draft) st.draft.text = el.value;
  if (el.matches('[data-newrow]') && st.newrow) st.newrow.text = el.value;
  if (el.matches('[data-sc$=":sp"]')) liveTotal(+el.dataset.sc.split(':')[0]); });
/* A cell is one line of the file: what is pasted into it comes in as one. */
document.addEventListener('paste', e => { const t = e.clipboardData && e.clipboardData.getData('text/plain'); if (!t || !/[\r\n]/.test(t) || !e.target.matches || !e.target.matches('#view textarea.scell')) return;
  e.preventDefault(); document.execCommand('insertText', false, oneLine(t.trim())); });
document.addEventListener('focusout', e => { const g = st.newrow; if (!g || !e.target.matches('[data-newrow]')) return;
  afterPress(() => { if (st.newrow !== g || document.activeElement?.matches('[data-newrow]')) return; keepNewRow(); render(); }); });
/* Leaving a subtask by any other way keeps what was typed, and drops it when nothing was. */
document.addEventListener('focusout', e => { const g = st.draft, el = e.target; if (!g || !el.matches('[data-draft]')) return;
  /* A redraw that was waiting may have replaced the box by now: the text is what counts, not the box. */
  afterPress(() => { if (st.draft !== g || document.activeElement?.matches('[data-draft]')) return; st.draft = null; saveDraft(g); $('[data-draft]')?.closest('.sub').remove(); render(); }); });
/* New sprint: the latest file's unfinished rows, all ticked. The ended file is only read. */
async function newSprint() {
  const list = S.sprints || [], last = list[list.length - 1];
  let L = null; try { L = last ? (S.spage && S.spage.number === last.number ? S.spage : await api(`/api/sprints/${last.number}/page`)) : null; } catch (e) { fail(e); return; }
  const num = last ? last.number + 1 : 1, carry = L ? L.carry : [];
  let start = L && L.window && L.window.end >= iso(TODAY) ? L.window.end : iso(TODAY);
  const note = r => { if (!r.ref) return ''; if (!r.due) return '<span class="m muted">phase not dated</span>'; const due = d(r.due); return `<span class="m ${due < TODAY ? 'late' : 'muted'}">${due < TODAY ? `phase ended ${fmt(due)}` : `ends ${fmt(due)}`}</span>`; };
  $('#layer').innerHTML = `<div class="veil" data-close></div><form class="rdlg wide2" role="dialog" aria-modal="true" aria-label="New sprint" id="nsp" novalidate><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>New sprint: Sprint ${num}</h2>
    <p class="sub">${L ? (carry.length ? `Sprint ${L.number} left ${plural(carry.length, 'row')} unfinished. Untick what you're dropping; the rest are copied in with their link, reviewer and remarks. Sprint ${L.number} is not changed.` : `Sprint ${L.number} has nothing unfinished.`) : 'The first sprint, copied from the template.'}</p>
    <div class="carry">${carry.map((r, i) => `<label class="ck"><input type="checkbox" data-carry="${i}" checked>${r.linked ? dchip(r.ref) : '<span class="xtag">extra</span>'}<span class="t">${esc(r.task || 'Unnamed task')}${r.subtasks.length ? ` <span class="muted">+ ${plural(r.subtasks.length, 'subtask')}</span>` : ''}${r.pic ? ` · ${esc(r.pic)}` : ''}${r.sp_raw ? ` · ${esc(r.sp_raw)} SP` : ''}</span>${note(r)}</label>`).join('')}</div>
    <div class="nsdate"><span class="lbl">Starts</span><button type="button" class="ffb" id="nsstart"><span class="v">${fmtY(d(start))}</span>${ic('sprint', 15)}</button><span class="muted small2">two weeks from there</span></div>
    <p class="err" id="nserr" role="alert"></p>
    <div class="foot"><button type="button" class="ghost" data-close>Cancel</button><button class="btn" type="submit" id="nsgo"></button></div></form>`;
  const fm = $('#nsp'), go = $('#nsgo');
  const count = () => { const k = $$('[data-carry]', fm).filter(x => x.checked).length; go.textContent = carry.length ? `Create Sprint ${num} with ${plural(k, 'row')}` : `Create Sprint ${num}`; };
  count(); fm.addEventListener('change', count);
  $('#nsstart').onclick = () => pickDate($('#nsstart'), {cur: start, onPick: v => { if (v) { start = v; $('#nsstart .v').textContent = fmtY(d(v)); } }});
  (fm.querySelector('[data-carry]') || go).focus();
  fm.onsubmit = async ev => { ev.preventDefault(); go.disabled = true;
    const picked = $$('[data-carry]', fm).filter(x => x.checked).map(x => carry[+x.dataset.carry]).map(r => ({block: r.block, row: r.row, task: r.task}));
    try { const made = await api('/api/sprints', {method: 'POST', body: {start, ...(picked.length ? {carry_from: L.number, carry: picked} : {})}});
      close(); toast(`Sprint ${made.number} created${made.carried ? ` with ${plural(made.carried, 'row')} carried over` : ''}.`);
      st.smode = ''; location.hash = '#/sprint/' + made.number; }
    catch (e) { $('#nserr').textContent = e.message; go.disabled = false; } };
}

/* ---------- one click handler for the whole page ---------- */
const ACT = {
  search, mode: () => { st.mode = st.mode === 'dark' ? 'light' : 'dark'; try { localStorage.setItem('mm-calm-mode', st.mode); } catch (e) {} render(true); },
  settings: () => settingsSheet(), newproj: () => newProject(), newlive: () => newProject('active', {inUse: true}), ptab: b => { setTab(b.dataset.to); render(true); }, pickme: b => pickMe(b),
  sradd: b => openNewRow(+b.dataset.block), srforget: b => { st.unsaved.splice(+b.dataset.i, 1); render(true); },
  srretry: b => { const [g] = st.unsaved.splice(+b.dataset.i, 1); if (g) { putRow(+b.dataset.block, g.text); render(true); } }, srnewto: b => newRowTo(b.dataset.to), srdate: b => dayPick(b), srmenu: b => sprintMenu(b), notes: notesDlg, srhist: () => historyDlg(), closing: b => { st.closing[b.dataset.h] = b.getAttribute('aria-expanded') !== 'true'; render(true); }, capadd: b => addPersonRow(b), caprm: b => dropPersonRow(b),
  srtext: () => asText(`/api/sprints/${S.spage.number}`, `Sprint ${S.spage.number} as text`, 'The whole file, as it is kept. The first line carries the dates.'), srtemplate: () => asText('/api/template', 'The sprint template', 'What the next new sprint starts from. Sprints that exist already are not changed.'),
  gridadd: async b => { const block = +b.dataset.block, t = S.spage.closing.flatMap(g => g.items).find(z => z.block === block && z.kind === 'table'), said = t.rows.reduce((a, r, i) => r.some(c => c.trim()) ? i : a, -1);
    if (said === t.rows.length - 1) { try { await reshape(S.spage.number, block, (rows, width) => [...rows, Array(width).fill('')]); await load(); } catch (e) { return fail(e); } }
    st.gridNew = block; render(true); $$(`[data-grid^="${block}:${said + 1}:"]`)[0]?.focus(); },
  labmine: b => { const el = labelOf(b.dataset.key); if (el) writeLabel(el, el.dataset.was); }, labtheirs: b => { delete st.labHeld[b.dataset.key]; render(true); }, srprio: b => prioPick(b), srnote: b => { const r = rowOf(b); r ? openNote(r) : rowGone(); }, srtotadd: b => addTotal(+b.dataset.block), srtotrm: b => dropTotal(+b.dataset.block), srtotal: b => totalMenu(b), srsum: b => sumColumn(+b.dataset.block, +b.dataset.c), srsub: b => { const r = rowOf(b); r ? openDraft(r) : rowGone(); }, srsubrm: b => { removeSub(b, lineAt(b.dataset.at)); render(true); }, srrm: b => removeRow(b), sppick: b => sprintPick(b), srnew: () => newSprint(), srlink: b => linkRow(b), srstatus: b => statusPick(b),
  sraddref: b => { const P = S.spage, c = P.choices.find(x => x.id === +b.dataset.d); if (P.task_table == null) { toast('This file has no task table to add to. Open it in the editor.', null, 'bad'); return; } addLinked(P.task_table, +b.dataset.d, c ? c.name : 'D-' + b.dataset.d); },
  jumpattn: (b, e) => { e.preventDefault(); $('#attn')?.scrollIntoView({behavior: 'smooth'}); $('#attn a')?.focus({preventScroll: true}); },
  arch: () => { st.arch = !st.arch; render(); },
  ladder: b => ladderPop(b), anatomy: b => anatomyPop(b),
  pkowner: b => pickProp(b, 'owner'), pktrack: b => pickProp(b, 'track'), pkkind: b => pickProp(b, 'kind'), pktier: b => pickProp(b, 'tier'),
  pkdates: b => { const p = S.plan.project, A = planAxis(S.plan); pickDate(b, {cur: iso(A.s), onPick: v => { if (!v) return; moveFlow({p, kind: 'project', from: A.s, to: d(v), name: p.name}); }}); },
  pkphst: b => { const q = phaseOf(+b.dataset.q); pick(b, {opts: Object.entries(STATUS_LABEL).map(([v, label]) => ({v, label})), cur: q.status, onPick: v => v !== q.status && writeField('phase', q.id, 'status', v, q.status, {msg: `${q.name}: ${STATUS_LABEL[v]}.`})}); },
  pkphstart: b => { const q = phaseOf(+b.dataset.q); pickDate(b, {cur: q.start_date, clear: !committed(S.plan.project), onPick: v => {
    if (v === (q.start_date || '')) return;
    if (!v || !q.start_date) return writeField('phase', q.id, 'start_date', v, q.start_date || '', {msg: v ? `${q.name} starts ${fmt(d(v))}.` : `${q.name} has no date now.`});
    phaseMove(q, 'start_date', v); }}); },
  pkmsdate: b => { const m = msOf(+b.dataset.m), p = S.plan.project; pickDate(b, {cur: m.target_date, clear: true, onPick: v => {
    if (v === (m.target_date || '')) return;
    if (!v || !m.target_date) return writeField('milestone', m.id, 'target_date', v, m.target_date || '', {msg: v ? `${m.name} set for ${fmt(d(v))}.` : `${m.name} has no date now.`});
    moveFlow({p, kind: 'milestone', row: m, field: 'target_date', value: v, old: m.target_date, from: d(m.target_date), to: d(v), name: m.name, slip: (m.variance && m.variance.slip) || 0}); }}); },
  /* The moment there is something to say. An offer only: a reached checkpoint is never a win by itself (amendment 22). */
  reach: b => { const m = msOf(+b.dataset.m); writeField('milestone', m.id, 'achieved', !m.achieved, !!m.achieved, m.achieved ? {msg: `${m.name} not reached.`}
    : {msg: `${m.name} reached.`, offer: ['Share it as a win', () => winDlg(null, 'ours', '', {project_id: m.project_id, summary: `We reached our milestone: ${m.name}.`})]}); },
  msopen: b => { const id = +b.dataset.m; st.msOpen.has(id) ? st.msOpen.delete(id) : st.msOpen.add(id); render(true); },
  rmdl: b => { const id = +b.dataset.d, z = S.plan.phases.flatMap(q => q.deliverables).find(x => x.id === id); if (z) removeLater('deliverable', z); },
  rmms: b => { const m = msOf(+b.dataset.m); if (m) removeLater('milestone', m); },
  rmphase: b => { const q = phaseOf(+b.dataset.q), n = (q.deliverables || []).length;
    form({title: `Remove ${q.name}?`, sub: n ? `Its ${plural(n, 'deliverable')} go with it.` : 'It has no deliverables.', ok: 'Remove', danger: true, fields: [],
      onOk: async () => { await api(`/api/phases/${q.id}`, {method: 'DELETE'}); toast(`${q.name} removed.`); refresh(); }}); },
  adddl: b => { st.adding = +b.dataset.q; render(true); $('#new-dl')?.focus(); },
  dlcancel: () => { st.adding = 0; render(true); },
  addphase: addPhase, addms: addMs, addpc: b => menu(b, [['Phase', 'addphase'], ['Checkpoint', 'addms']]),
  golive: goLive, retire, livemenu: b => liveMenu(b), pkenh: b => pickEnhanced($('[data-act="pkenh"][data-k="pkenh"]') || $('[data-k="pmenu"]') || b), planenh: () => newProject('idea', {enhances: S.plan.project}),
  relive: async () => { const p = S.plan.project; try { await setLive(p, {retired_on: ''}, `${p.name} is in use again.`); } catch (e) { fail(e); } },
  unlive: async () => { const p = S.plan.project; try { await setLive(p, {live_on: '', retired_on: ''}, `${p.name} is not live.`); } catch (e) { fail(e); } },
  built: () => { const id = S.plan.project.id; st.built.has(id) ? st.built.delete(id) : st.built.add(id); render(true); }, cameall: () => { st.cameAll.add(S.plan.project.id); render(true); },
  logedit: b => editLog(+b.dataset.id), logrm: b => removeLater('live_note', {id: +b.dataset.id, name: 'The line'}),
  pmenu: b => pmenu(b), psettings: projectSettings, delproj: delProject, closeproj: () => closeDlg(S.plan.project),
  reopen: async () => { const p = S.plan.project, path = `/api/projects/${p.id}`;
    /* Done takes its words back with it (amendment 18). One that ended before words were asked for has none, so there is no Undo. */
    const back = p.end_kind ? () => api(path, {method: 'PUT', body: {stage: 'done', end_kind: p.end_kind, end_note: p.end_note, end_cause: p.end_cause, expect: {stage: 'active'}}}) : null;
    try { await api(path, {method: 'PUT', body: {stage: 'active', expect: {stage: p.stage}}}); toast(`${p.name} is open again.`, back); } catch (e) { fail(e); }
    refresh(); },
  promote: () => { const p = S.plan.project; writeField('project', p.id, 'stage', 'planned', p.stage, {msg: `${p.name} is on the roadmap. A moved date now asks why.`}); },
  layout, link: b => linkMenu(b),
  linkto: async b => { const p = S.plan.project, to = +b.dataset.to;
    try { const x = await api('/api/dependencies', {method: 'POST', body: {predecessor_project_id: to, successor_project_id: p.id}}); toast(`${p.name} now waits on ${(projectById(to) || {}).name}.`, () => api(`/api/dependencies/${x.id}`, {method: 'DELETE'})); } catch (e) { fail(e); } refresh(); },
  unlink: async b => { const x = (S.plan.dependencies || []).find(z => z.id === +b.dataset.dep); if (!x) return;
    try { await api(`/api/dependencies/${x.id}`, {method: 'DELETE'}); toast(`${x.successor_name} no longer waits on ${x.predecessor_name}.`, () => api('/api/dependencies', {method: 'POST', body: {predecessor_project_id: x.predecessor_project_id, successor_project_id: x.successor_project_id}})); } catch (e) { fail(e); } refresh(); },
  goalmine: b => { const el = $(`[data-goalbox="${CSS.escape(b.dataset.key)}"]`); saveGoal(b.dataset.key, el.value, undefined, el.getAttribute('aria-label')); }, goaltheirs: b => { delete goalHeld(S.plan.project.id)[b.dataset.key]; render(true); }, goalmove: b => moveGoal(b.dataset.from, b.dataset.to),
  finish: () => finishDlg(S.plan.project), slips: () => slipsPop(), rebaseline: () => rebaselineDlg(S.plan.project),
  wnadd: b => winDlg(null, b.dataset.kind, b.dataset.idea), wnedit: b => { const x = S.wins.find(z => z.id === +b.dataset.id); if (x) winDlg(x); },
  wnrm: b => { const x = S.wins.find(z => z.id === +b.dataset.id); if (x) removeLater('win', {id: x.id, name: 'Win'}); },
  wnpic: b => { const im = b.querySelector('img'); $('#layer').innerHTML = `<div class="veil" data-close></div><div class="wnbig" role="dialog" aria-modal="true" aria-label="${esc(im.alt)}"><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button><img src="${esc(im.getAttribute('src'))}" alt="${esc(im.alt)}"></div>`; focusFirst(); $('#layer .x').focus(); },
  wnfilter: b => pick(b, {cur: st.wnp || '', ph: 'Which project?', opts: [{v: '', label: 'Every project'}, ...S.projects.map(p => ({v: p.id, label: p.name}))], onPick: v => { location.hash = '#/wins' + (v ? '?project=' + v : ''); }}),
  shot: () => { st.shot = !st.shot; render(true); },
  export: async () => { try { const data = await api('/api/export'); const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'})); a.download = `roadmap-${iso(TODAY)}.json`; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); } catch (e) { fail(e); } },
  ffold: () => { st.fopen = !st.fopen; render(); },
  fperson: b => loadPeople().then(() => pick(b, {opts: [{v: '', label: 'Anyone'}, ...S.people.map(x => ({v: x.handle, label: x.handle, html: who(x.handle), sub: x.display_name || ''}))], cur: st.f.person, free: true, ph: 'Whose work?', onPick: v => { st.f.person = v; setPlanHash(false); refresh(); }})),
  frm: b => { const [g, v] = b.dataset.g3.split('|'); if (g === 'person') st.f.person = ''; else if (g === 'status') st.f.status = new Set(DEFAULT_STATUS); else st.f[g].delete(v); setPlanHash(); render(); },
  fclear: () => { st.f = {track: new Set(), status: new Set(DEFAULT_STATUS), tier: new Set(), kind: new Set(), person: ''}; setPlanHash(); render(); },
  flink: async () => { setPlanHash(); try { await navigator.clipboard.writeText(location.href); toast('Link copied. It opens this view with these filters.'); } catch (e) { toast('Copy this page\'s address: the filters are in it.'); } },
  rmprev: () => { st.off--; setPlanHash(); render(); }, rmnext: () => { st.off++; setPlanHash(); render(); }, rmtoday: () => { st.off = 0; setPlanHash(); render(); },
  ideas: () => { st.showIdeas = !st.showIdeas; render(); }, done: () => { st.showDone = !st.showDone; render(); },
  goalrm: async b => { const per = b.dataset.period, G = (S.graph.quarter_goals || {})[per];
    try { await api(`/api/quarter-goals/${per}`, {method: 'DELETE'}); toast('Goal removed.', () => api(`/api/quarter-goals/${per}`, {method: 'PUT', body: {goal: G.goal, target: G.target || '', achieved: !!G.achieved}})); } catch (e) { fail(e); } refresh(); }
};
document.addEventListener('click', e => {
  const t = e.target.closest ? e.target : null; if (!t) return;
  const a = t.closest('[data-act]');
  if (a && a.matches('[role=menuitem]')) { close(); ACT[a.dataset.act] && ACT[a.dataset.act](a, e); return; }
  if (t.closest('[data-close]')) { close(); return; }
  if (a && !a.disabled && ACT[a.dataset.act]) { ACT[a.dataset.act](a, e); return; }
  const fc = t.closest('[data-fc]'); if (fc) { const [g, v] = fc.dataset.fc.split('|'); st.f[g].has(v) ? st.f[g].delete(v) : st.f[g].add(v); setPlanHash(); render(); return; }
  const sm = t.closest('[data-smode]'); if (sm) { st.smode = sm.dataset.smode; history.replaceState(null, '', `#/sprint/${S.spage ? S.spage.number : ''}?mode=${st.smode}`); render(); return; }
  const pm = t.closest('[data-pm]'); if (pm) { st.pmode = pm.dataset.pm; st.off = 0; setPlanHash(false); render(); return; }
  const wn = t.closest('[data-win]'); if (wn) { st.win = wn.dataset.win; st.off = 0; setPlanHash(); render(); return; }
  const fo = t.closest('[data-fold]'); if (fo) { const id = +fo.dataset.fold; st.fold.has(id) ? st.fold.delete(id) : st.fold.add(id); render(); return; }
  const tw = t.closest('[data-tw]'); if (tw) { const id = +tw.dataset.tw; st.open.has(id) ? st.open.delete(id) : st.open.add(id); render(true); return; }
});
document.addEventListener('change', async e => {
  const el = e.target;
  if (el.matches('[data-sc]')) return writeSprintCell(el);
  if (el.matches('[data-lab]')) return writeLabel(el);
  if (el.matches('[data-grid]')) return writeGrid(el);
  if (el.matches('[data-sub]')) return writeSub(el);
  if (el.matches('[data-subtick]')) return tickSub(el);
  if (el.matches('[data-goalbox]')) { const was = el.dataset.was; el.dataset.was = el.value; inflight.add(el); return saveGoal(el.dataset.goalbox, el.value, was, el.getAttribute('aria-label')).finally(() => inflight.delete(el)); }
  if (await saveText(el)) return;
  if (el.matches('[data-pf="duration_weeks"], [data-pf="effort_points"]')) {
    /* Judged by what the box was drawn with: the plan behind it may have moved on under the caret. */
    const q = phaseOf(+el.dataset.q), f = el.dataset.pf, v = +el.value, was = +(el.dataset.was ?? el.defaultValue);
    if (!q) { toast('That phase is not there any more.', null, 'bad'); return refresh(); }
    if (!(v >= (f === 'duration_weeks' ? 0.2 : 0)) || v === was) { el.value = was; return; }
    if (f === 'duration_weeks' && q.start_date) return phaseMove({...q, [f]: was}, f, v);
    el.dataset.was = v; inflight.add(el);
    await writeField('phase', q.id, f, v, was, {msg: `${q.name}: ${FIELD_NAME[f].toLowerCase()} saved.`});
    inflight.delete(el); return;
  }
  if (el.matches('[data-dl]')) { const id = +el.dataset.dl; inflight.add(el); return writeField('deliverable', id, 'done', el.checked, !el.checked, {msg: el.checked ? 'Ticked.' : 'Unticked.'}).finally(() => inflight.delete(el)); }
  if (el.matches('[data-goaltick]')) { const per = el.dataset.goaltick; try { await api(`/api/quarter-goals/${per}`, {method: 'PUT', body: {achieved: el.checked}}); toast(el.checked ? 'Goal reached.' : 'Goal not reached.', () => api(`/api/quarter-goals/${per}`, {method: 'PUT', body: {achieved: !el.checked}})); } catch (x) { fail(x); } return refresh(); }
  if (el.matches('[data-set]')) {
    const k = el.dataset.set, s = S.settings || {}, old = s[k] ?? '', raw = el.value;
    const val = el.type === 'number' ? (raw === '' ? null : +raw) : raw;
    if (String(val ?? '') === String(old)) return;
    const body = {[k]: val}; if (k === 'project_template') body.expect = {project_template: el.dataset.was ?? ''};
    try { const r = await api('/api/settings', {method: 'PUT', body}); S.settings = {...s, ...(r && typeof r === 'object' ? r : body)}; if (k === 'project_template') el.dataset.was = raw; delete S.settings.expect;
      toast(`${el.closest('label').querySelector('b').textContent} saved.`, () => api('/api/settings', {method: 'PUT', body: {[k]: old}})); }
    catch (x) { $('#layer').innerHTML && x.status === 422 ? toast(typeof x.detail === 'string' ? x.detail : 'That value is out of range.', null, 'bad') : fail(x); el.value = old; }
  }
});
/* A contenteditable fires no change: save it when focus leaves. */
document.addEventListener('focusout', e => { const el = e.target; if (el.isContentEditable && el.matches('[data-pname]')) saveText(el); });

document.addEventListener('keydown', async e => {
  const t = e.target;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); search(); return; }
  if (e.key === 'Escape') {
    if ($('#pk') && $('#pk').innerHTML) { pkClose(); return; }
    const dlg = $('#layer > :not(.veil)');
    if (dlg) { e.preventDefault(); const c = $('#layer [data-cancel]:not(.veil)') || $('#layer [data-cancel]'); if (c) c.click(); else close(); return; }
    if (t.matches && t.matches('[data-pname]')) { t.textContent = t.dataset.was ?? ''; t.blur(); return; }
    if (t.matches && t.matches('#view input, #view textarea') && t.dataset.was !== undefined) { t.value = t.dataset.was; t.blur(); return; }
    return;
  }
  if (e.key === 'Tab') { trapTab(e); return; }
  if (t.matches && t.matches('[data-pname]') && e.key === 'Enter') { e.preventDefault(); t.blur(); return; }
  if (t.matches && t.matches('#view input:not([type=checkbox])') && e.key === 'Enter' && !t.matches('#new-dl, #new-idea, #new-log, [data-goal]')) { e.preventDefault(); t.blur(); return; }
  if (t.matches && t.matches('#view [data-one], #view [data-grid]') && e.key === 'Enter' && !e.shiftKey && !e.defaultPrevented) { e.preventDefault(); t.blur(); return; }
  if (t.id === 'new-dl' && e.key === 'Enter') {
    e.preventDefault(); const name = t.value.trim(), qid = +t.dataset.q; if (!name) return;
    t.value = '';
    try { const z = await api(`/api/phases/${qid}/deliverables`, {method: 'POST', body: {name}}); toast(`${z.name} added. Write D-${z.id} in a sprint row to link it.`, () => api(`/api/deliverables/${z.id}`, {method: 'DELETE'})); } catch (x) { fail(x); }
    await load(); render(); return;   // drawn round this box: the next name may be half typed already
  }
  if (t.id === 'new-log' && e.key === 'Enter') {
    e.preventDefault(); const text = t.value.trim(); if (!text) return; t.value = '';
    try { const z = await api(`/api/projects/${S.plan.project.id}/log`, {method: 'POST', body: {text, noted_on: iso(TODAY)}}); toast('In the log.', () => api(`/api/log/${z.id}`, {method: 'DELETE'})); } catch (x) { if (!t.value) t.value = text; fail(x); }
    await load(); render(); return;
  }
  if (t.id === 'new-idea' && e.key === 'Enter') {
    e.preventDefault(); const name = t.value.trim(); if (!name) return; t.value = '';
    try { const p = await api('/api/projects', {method: 'POST', body: {name, stage: 'idea'}}); toast(`${p.name} added as an idea.`, () => api(`/api/projects/${p.id}`, {method: 'DELETE'})); } catch (x) { fail(x); }
    await load(); render(); return;
  }
  if (t.matches && t.matches('[data-goal]') && e.key === 'Enter') {
    e.preventDefault(); const goal = t.value.trim(), per = t.dataset.goal; if (!goal) return;
    try { await api(`/api/quarter-goals/${per}`, {method: 'PUT', body: {goal}}); toast('Goal added.', () => api(`/api/quarter-goals/${per}`, {method: 'DELETE'})); } catch (x) { fail(x); }
    t.blur(); refresh(); return;
  }
  if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown') && t.matches && t.matches('[data-drag]')) {
    e.preventDefault(); const [kind, id] = t.dataset.drag.split(':'), list = listOf(kind, +id), i = list.findIndex(x => x.id === +id);
    reorder(kind, +id, i + (e.key === 'ArrowUp' ? -1 : 1)); return;
  }
  if (t.matches && t.matches('[data-bar]') && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) { e.preventDefault(); barMove(t, e.key === 'ArrowLeft' ? -1 : 1); return; }
  if (t.matches && t.matches('[data-card]') && (e.key === 'Enter' || e.key === ' ')) {
    e.preventDefault(); const m = msById(+t.dataset.card), p = projectById(m.project_id) || {id: m.project_id, name: m.project_name};
    pickDate(t, {cur: m.target_date, clear: true, onPick: v => { if (v === (m.target_date || '')) return; if (!v || !m.target_date) return writeField('milestone', m.id, 'target_date', v, m.target_date || '', {msg: 'Saved.'}); moveFlow({p, kind: 'milestone', row: m, field: 'target_date', value: v, old: m.target_date, from: d(m.target_date), to: d(v), name: m.name}); }});
  }
});
document.addEventListener('pointerdown', e => {
  if (e.button !== 0) return;
  const h = e.target.closest && e.target.closest('[data-drag]'); if (h) { startRowDrag(e, h); return; }
  const b = e.target.closest && e.target.closest('[data-bar]'); if (b) startBarDrag(e, b);
});
document.addEventListener('dragstart', e => { const c = e.target.closest && e.target.closest('[data-card]'); if (!c) return; e.dataTransfer.setData('text/plain', c.dataset.card); e.dataTransfer.effectAllowed = 'move'; c.classList.add('dragging'); });
document.addEventListener('dragend', e => { $$('.dragging, .dropover').forEach(x => x.classList.remove('dragging', 'dropover')); });
document.addEventListener('dragover', e => { const col = e.target.closest && e.target.closest('[data-col]'); if (!col) return; e.preventDefault(); $$('.dropover').forEach(x => x !== col && x.classList.remove('dropover')); col.classList.add('dropover'); });
document.addEventListener('drop', e => { const col = e.target.closest && e.target.closest('[data-col]'); if (!col) return; e.preventDefault(); col.classList.remove('dropover'); const id = +e.dataTransfer.getData('text/plain'); if (id) cardTo(id, col); });

/* ---------- Wins: what the team achieved, and what others said about it (amendment 22) ----------
 * About the work, never about a teammate: nothing here is counted, grouped or
 * ranked by who said it or who owns the project, and nothing else reads it.
 * A win with somebody named is recognition; one with nobody is the team's own. */
async function loadWins() { S.wins = await api('/api/wins'); }
const wnShown = pid => (S.wins || []).filter(x => stays('win', x) && (!pid || x.project_id === pid));
/* Examples, so nobody faces an empty box: how to begin, and how it might go on. Shown, never stored. */
const WIN_IDEAS = {
  ours: [['We reached', 'our milestone: ten teams on the new search, two weeks early.'], ['It now takes', 'five minutes to close the month, not two hours.'], ['For the first time,', 'a whole sprint passed without an urgent support call.']],
  theirs: [['They told us', '“I found last year\'s contract in ten seconds.”', 'Mei, Legal'], ['They thanked us for', 'fixing the export the day before month end.', 'Finance team'], ['They asked', 'if their department can use it too.', 'Regional ops lead']]
};
const wnKind = theirs => theirs ? '<span class="px date">Recognised</span>' : '<span class="px ok">Achieved</span>';
function wnCard(x, onProject) {
  const host = x.link ? x.link.replace(/^https?:\/\/(www\.)?/i, '').split(/[/?#]/)[0] : '';
  return `<article class="wn" data-wn="${x.id}">${wnKind(x.said_by)}<blockquote>${esc(x.summary)}</blockquote>
    ${x.images.length ? `<div class="wnpics">${x.images.map(im => `<button type="button" data-act="wnpic" data-im="${im.id}" data-k="wnpic-${im.id}" aria-label="Open ${esc(im.name)}"><img src="/api/wins/images/${im.id}" alt="${esc(im.name)}" loading="lazy"></button>`).join('')}</div>` : ''}
    <div class="wnby">${x.said_by ? `<b>${esc(x.said_by)}</b>` : ''}<span>${fmtY(d(x.won_on))}</span>${onProject ? '' : x.project_id ? `<a href="#/project/${x.project_id}">${esc(x.project_name)}</a>` : '<span>The whole team</span>'}${x.link ? `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer">${esc(host)} ↗</a>` : ''}
      <span class="wntools"><button type="button" class="linkb" data-act="wnedit" data-id="${x.id}" data-k="wnedit-${x.id}">Edit</button><button type="button" class="linkb" data-act="wnrm" data-id="${x.id}" data-k="wnrm-${x.id}">Remove</button></span></div></article>`;
}
/* What a first visitor sees in place of an empty page: one of each sort at a time, marked as examples. */
const wnExamples = () => `<div class="wnegs">${[['ours', 0], ['theirs', 0], ['ours', 1], ['theirs', 2]].map(([k, i]) => { const [a, b, by] = WIN_IDEAS[k][i];
  return `<button type="button" class="wn eg" data-act="wnadd" data-kind="${k}" data-idea="${i}" data-k="wneg-${k}-${i}"><span>${wnKind(k === 'theirs')}<span class="wnex">Example</span></span><span class="q">${esc(a)} ${esc(b)}</span><span class="wnby">${by ? `<b>${esc(by)}</b>` : ''}<span class="linkb">Share one like this</span></span></button>`; }).join('')}</div>`;
function winsView() {
  const p = st.wnp ? projectById(st.wnp) : null, list = wnShown(st.wnp);
  return `<div class="page"><div class="sphead"><div><h1 class="title">Wins</h1><p class="dates">What we achieved, and what others said about it. Small ones count.</p></div><div class="sptools">
      <button type="button" class="ghost" data-act="wnfilter" data-k="wnfilter" aria-haspopup="listbox">${ic('filter', 15)}${p ? esc(p.name) : 'Every project'}${ic('chev', 13, 2)}</button>
      <button type="button" class="btn" data-act="wnadd" data-k="wnadd">${ic('plus', 16, 2)}Share a win</button></div></div>
    ${list.length ? `<div class="wns">${list.map(x => wnCard(x)).join('')}</div>` : `<p class="empty1 wn0">No wins ${p ? `on ${esc(p.name)} ` : ''}yet. Finished something, saved somebody time, got a thank-you? Start with one of these.</p>${wnExamples()}`}</div>`;
}
const wnSection = p => { const list = wnShown(p.id);
  return `<section class="sec" data-k="wn-sec"><div class="sec-h"><h2>Wins</h2><button type="button" class="qbtn" aria-label="About wins" data-tip="What this project achieved, and what others said about it, with something to show for it. A complaint or a request belongs in an issue.">?</button>${list.length ? `<span class="aside">${list.length}</span>` : ''}</div>
    ${list.length ? `<div class="wns">${list.map(x => wnCard(x, true)).join('')}</div>` : ''}
    <button type="button" class="addline" data-act="wnadd" data-k="wnadd">${ic('plus', 16)}${list.length ? 'Share a win' : 'Share a win: a launch, time saved, a thank-you'}</button></section>`; };

const WIN_PICS = 3, WIN_BYTES = 2 * 1024 * 1024;
/* A big screenshot is made smaller here, so what is kept is what anybody can still read. */
async function shrink(file) {
  let blob = file;
  if (file.type !== 'image/gif') {
    const bmp = await createImageBitmap(file), k = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
    if (k < 1 || file.size > WIN_BYTES || !/^image\/(png|jpeg|webp)$/.test(file.type)) {
      const cv = document.createElement('canvas'); cv.width = Math.round(bmp.width * k); cv.height = Math.round(bmp.height * k);
      const g = cv.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, cv.width, cv.height); g.drawImage(bmp, 0, 0, cv.width, cv.height);
      blob = await new Promise(ok => cv.toBlob(ok, 'image/jpeg', .88));
    }
  }
  if (blob.size > WIN_BYTES) throw new Error(`${file.name || 'That image'} is over 2 MB.`);
  const url = await new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(blob); });
  return {name: file.name || 'screenshot', url, data: url.slice(url.indexOf(',') + 1)};
}
function winDlg(x = null, kind = '', idea = '', begun = {}) {
  const was = x || {summary: '', said_by: '', won_on: iso(TODAY), link: '', project_id: st.view === 'project' ? st.pid : st.wnp || null, images: [], ...begun};
  let theirs = x ? !!x.said_by : kind === 'theirs', kept = was.images.slice(), added = [], busy = 0, expect = x && {summary: x.summary, said_by: x.said_by, won_on: x.won_on, link: x.link, project_id: x.project_id};
  const projName = v => v ? (projectById(+v) || {}).name || was.project_name : 'The whole team';
  form({title: x ? 'Edit the win' : 'Share a win', ok: x ? 'Save' : 'Share it', fields: [
    {k: 'summary', label: 'What happened?', type: 'textarea', full: 1, req: 1, value: was.summary, max: 500},
    {k: 'said_by', label: 'Who said it?', full: 1, value: was.said_by, max: 120, ph: 'A name, a team, a customer'},
    {k: 'project_id', label: 'About', type: 'select', value: was.project_id || '', show: projName, opts: [{v: '', label: 'The whole team'}, ...S.projects.map(p => ({v: p.id, label: p.name}))]},
    {k: 'won_on', label: 'When', type: 'date', req: 1, value: was.won_on},
    {k: 'link', label: 'Link', full: 1, value: was.link, ph: 'https://… the message, the demo, the numbers'}],
    onOk: async v => {
      if (busy) return 'One moment, the picture is still being read.';
      if (starts.includes(v.summary.trim())) return 'Finish the sentence first: what happened?';
      if (theirs && !v.said_by.trim()) return 'Say who said it, or choose “We achieved it”.';
      const body = {summary: v.summary.trim(), said_by: theirs ? v.said_by.trim() : '', won_on: v.won_on, link: v.link.trim(), project_id: +v.project_id || null, images: added.map(({name, data}) => ({name, data}))};
      try {
        if (x) await api(`/api/wins/${x.id}`, {method: 'PUT', body: {...body, drop_images: was.images.filter(i => !kept.includes(i)).map(i => i.id), expect}});
        else await api('/api/wins', {method: 'POST', body});
      } catch (e) {
        const now = e.status === 409 && e.detail && e.detail.current; if (!now) throw e;
        /* Their version is named and what was typed stays; pressing Save again is the choice to replace it. */
        expect = Object.fromEntries(Object.keys(expect).map(k => [k, now[k]]));
        return `Somebody changed this first. It now reads “${now.summary}”${now.said_by ? `, said by ${now.said_by}` : ''}. Save again to replace it with yours.`;
      }
      toast(x ? 'Win saved.' : 'Win shared.'); refresh();
    }});
  const fm = $('#fm'), ta = fm.elements.summary, whoBox = fm.elements.said_by.closest('label');
  $('.fgrid', fm).insertAdjacentHTML('beforebegin', '<div class="seg wnseg" role="group" aria-label="What sort of win"><button type="button" data-w="ours">We achieved it</button><button type="button" data-w="theirs">Somebody recognised us</button></div>');
  ta.closest('label').insertAdjacentHTML('afterend', '<div class="full wnideas"></div>');
  /* Starting words, each with how it might go on. They only ever fill an empty box, never replace what somebody wrote. */
  const ideas = $('.wnideas', fm), starts = Object.values(WIN_IDEAS).flat().map(i => i[0]), fresh = () => !ta.value.trim() || starts.includes(ta.value.trim());
  const begin = i => { ta.value = WIN_IDEAS[theirs ? 'theirs' : 'ours'][i][0] + ' '; ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); };
  const dim = () => $$('button', ideas).forEach(b => { b.disabled = !fresh(); });
  const sort = () => { $$('.wnseg button', fm).forEach(b => b.setAttribute('aria-pressed', (b.dataset.w === 'theirs') === theirs)); whoBox.hidden = !theirs;
    ta.closest('label').querySelector('.lbl').textContent = theirs ? 'What did they say?' : 'What happened?';
    ideas.innerHTML = `<span>Not sure how to begin?</span>${WIN_IDEAS[theirs ? 'theirs' : 'ours'].map(([a, b], i) => `<button type="button" data-i="${i}"><b>${esc(a)}</b> ${esc(b)}</button>`).join('')}`; dim(); };
  $('.wnseg', fm).onclick = e => { const b = e.target.closest('[data-w]'); if (!b) return; if (fresh()) ta.value = ''; theirs = b.dataset.w === 'theirs'; sort(); ta.focus(); };
  ideas.onclick = e => { const b = e.target.closest('[data-i]'); if (b) begin(+b.dataset.i); }; ta.addEventListener('input', dim);
  sort(); if (idea !== '' && idea !== undefined) begin(+idea); else if (begun.summary) ta.setSelectionRange(ta.value.length, ta.value.length);
  $('.fgrid', fm).insertAdjacentHTML('beforeend', `<div class="full"><div class="lbl">Something to show for it</div><div class="wndrop" id="wndrop"></div></div>`);
  const box = $('#wndrop'), draw = () => { const n = kept.length + added.length;
    box.innerHTML = [...kept.map((i, at) => [`/api/wins/images/${i.id}`, i.name, `k${at}`]), ...added.map((i, at) => [i.url, i.name, `a${at}`])].map(([src, name, at]) => `<span class="wnth"><img src="${esc(src)}" alt="${esc(name)}"><button type="button" class="rx" data-drop="${at}" aria-label="Remove ${esc(name)}">${ic('x', 13, 2.2)}</button></span>`).join('')
      + (n < WIN_PICS ? `<label class="wnpick" tabindex="-1">${ic('plus', 15, 2)}<span>${busy ? 'Reading…' : 'Add a screenshot, or paste one'}</span><input type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple></label>` : '<span class="muted small2">Three is the most an entry holds.</span>'); };
  const take = async files => { for (const f of [...files].filter(f => f.type.startsWith('image/'))) {
    if (kept.length + added.length + busy >= WIN_PICS) { $('#ferr').textContent = 'Three pictures is the most an entry holds.'; break; }
    busy++; draw(); try { const one = await shrink(f); added.push(one); $('#ferr') && ($('#ferr').textContent = ''); } catch (e) { $('#ferr') && ($('#ferr').textContent = /2 MB/.test(e.message) ? e.message : `${f.name} could not be read as a picture.`); }
    busy--; if (box.isConnected) draw(); } };
  box.addEventListener('change', e => { if (e.target.files) take(e.target.files); });
  box.addEventListener('click', e => { const b = e.target.closest('[data-drop]'); if (!b) return; const at = +b.dataset.drop.slice(1); b.dataset.drop[0] === 'k' ? kept = kept.filter((_, i) => i !== at) : added.splice(at, 1); draw(); });
  /* Cells copied from Excel, and text from Word, come with a picture of themselves:
     the words are what was meant. A copied file brings only its own name as text. */
  fm.addEventListener('paste', e => { const c = e.clipboardData, f = c ? [...c.files] : [], words = c ? c.getData('text/plain').trim() : '';
    if (f.length && (!words || f.some(x => x.name === words))) { e.preventDefault(); take(f); } });
  fm.addEventListener('dragover', e => e.preventDefault());
  fm.addEventListener('drop', e => { e.preventDefault(); take(e.dataTransfer.files); });
  draw();
}

/* ---------- Issues: somebody else's tracker, read live (amendment 7) ----------
 * A window, not a tracker: read from each host when the page opens, kept only
 * until the next read, and every row is a link out to where it is answered.
 * Nothing is written to a host, nothing here is kept per person, and no issue
 * is tied to a project, a deliverable or a sprint row. Titles, labels, names
 * and addresses are other people's text: all of it goes through `esc`, and an
 * address is a link only when it is http(s). */
const ISSUE_HOSTS = [['github', 'GitHub'], ['gitlab', 'GitLab'], ['forgejo', 'Forgejo']];
const ISSUE_STATES = ['open', 'closed', 'all'];
const issueView = size => ({rows: [], counts: [], errors: [], q: '', off: new Set(), page: 0, size, seq: 0, read: false, busy: false});
/* `page` is the Issues page and `fold` the one under a sprint: each keeps its own
   search and place, so typing in one never moves the other. */
const IS = {state: 'open', limit: 50, totals: null, repos: [], page: issueView(25), fold: issueView(5), foldOpen: false};
const issuesOn = () => !!(S.issues && S.issues.on);
const webUrl = u => { try { const x = new URL(String(u || '')); return /^https?:$/.test(x.protocol) ? x.href : ''; } catch (e) { return ''; } };
/* One word, one colour, everywhere. Four hues that mean nothing about the plan. */
const hue = n => `style="background:var(--b${n % 4 + 1});color:var(--i${n % 4 + 1})"`;
const wordHue = w => hue([...String(w)].reduce((a, c) => a + c.charCodeAt(0), 0));
/* A repository takes its place in the list, so neighbours never share one. */
const repoHue = ref => hue(Math.max(0, IS.repos.findIndex(r => r.ref === ref)));
function ago(at) {
  const n = Math.floor((Date.now() - Date.parse(at)) / 864e5); if (!Number.isFinite(n)) return '';
  return n <= 0 ? 'today' : n === 1 ? 'yesterday' : n < 14 ? `${n} days ago` : n < 60 ? `${Math.floor(n / 7)} weeks ago` : n < 730 ? `${Math.floor(n / 30)} months ago` : `${Math.floor(n / 365)} years ago`;
}
async function loadIssuesOn() {
  try { const c = await api('/api/issues/config'); S.issues = {...(S.issues || {}), on: !!c.enabled}; IS.repos = c.repos || []; }
  catch (e) { S.issues = S.issues || {on: false}; }
  return S.issues.on;
}
/* The Sprint page's figure. Asked at most once a minute: it is a request to every host. */
async function loadIssueCount() {
  if (S.issuesAt && Date.now() - S.issuesAt < 60000) return;
  S.issuesAt = Date.now();
  if (await loadIssuesOn()) { try { const t = await api('/api/issues/totals'); S.issues = {on: true, open: t.totals.open, partial: t.partial}; } catch (e) { S.issues = {on: true}; } }
  if (st.view === 'sprint') render();
}
async function readIssues(k) {
  const v = IS[k], seq = ++v.seq; v.read = v.busy = true; drawIssues(k);
  let got; try { got = await api(`/api/issues?state=${k === 'page' ? IS.state : 'open'}&limit=${IS.limit}`); } catch (e) { got = {errors: [{repo_label: '', message: e.message}]}; }
  if (seq !== v.seq) return;
  const day = x => x.updated_at || x.created_at || '';
  v.rows = (got.issues || []).slice().sort((a, b) => day(a) < day(b) ? 1 : day(a) > day(b) ? -1 : 0);
  v.counts = got.counts || []; v.errors = got.errors || []; v.page = 0; v.busy = false;
  /* A repository no longer read has no chip to switch it back on. */
  v.off = new Set([...v.off].filter(ref => v.counts.some(c => c.repo_ref === ref)));
  drawIssues(k);
  if (k !== 'page') return;
  let t = null; try { t = await api('/api/issues/totals'); } catch (e) {}
  if (seq === v.seq) { IS.totals = t; drawIssues(k); }
}
/* Only the results are redrawn, so the search box keeps its caret. */
function swap(el, html) {
  if (!el) return; const a = document.activeElement, key = a && el.contains(a) && a.dataset.k;
  el.innerHTML = html; if (key) $(`[data-k="${CSS.escape(key)}"]`, el)?.focus({preventScroll: true});
}
function drawIssues(k) { if (k === 'page') swap($('#is-tiles'), issueTiles()); swap($(`#is-${k}`), issueResults(k)); }
const issueHit = (x, q) => !q || [x.title, x.repo_label, x.author, '#' + x.number, ...(x.labels || [])].join(' ').toLowerCase().includes(q);
function issueTiles() {
  const T = IS.totals && IS.totals.totals;
  return ISSUE_STATES.map(s => { const n = T ? T[s] : null, on = IS.state === s;
    return `<button type="button" class="sig ${on ? 'blue' : ''}" data-act="isstate" data-s="${s}" data-k="is-${s}" aria-pressed="${on}" data-tip="${n == null ? (T ? 'No host would give a count' : 'Counting…') : `Show ${s === 'all' ? 'open and closed' : s} issues`}"><span class="big">${n == null ? '–' : n}</span><span><b>${s === 'all' ? 'in all' : s}</b><small>${[on ? 'shown below' : '', T && IS.totals.partial && n != null ? 'one host did not say' : ''].filter(Boolean).join(' · ') || 'show these'}</small></span></button>`; }).join('');
}
function issueRow(x, k) {
  const url = webUrl(x.url), age = ago(x.updated_at || x.created_at), tag = url ? 'a' : 'div';
  const meta = [x.number ? '#' + esc(x.number) : '', esc(x.author), age ? `updated ${age}` : '', x.comments ? plural(+x.comments || 0, 'comment') : ''].filter(Boolean).join(' · ');
  return `<${tag} class="isr" ${url ? `href="${esc(url)}" target="_blank" rel="noopener noreferrer"` : ''} data-k="isr-${k}-${esc(x.repo_ref)}-${esc(x.number)}" ${x.created_at ? `data-tip="Opened ${esc(ago(x.created_at))}"` : ''}>
    <span class="ist">${x.state && x.state !== 'open' ? `<span class="px plain">${esc(x.state)}</span> ` : ''}<b>${esc(x.title || 'No title')}</b>${(x.labels || []).map(l => ` <span class="isl" ${wordHue(l)}>${esc(l)}</span>`).join('')}</span>
    <span class="isgo" aria-hidden="true">${url ? '↗' : ''}</span>
    <span class="ism"><span class="isrepo"><i ${repoHue(x.repo_ref)}></i>${esc(x.repo_label)}</span>${meta ? ` · ${meta}` : ''}</span></${tag}>`;
}
function issueResults(k) {
  const v = IS[k], q = v.q.trim().toLowerCase(), hit = v.rows.filter(x => !v.off.has(x.repo_ref) && issueHit(x, q));
  const pages = Math.max(1, Math.ceil(hit.length / v.size)); v.page = Math.max(0, Math.min(v.page, pages - 1));
  const from = v.page * v.size, some = hit.slice(from, from + v.size), what = k === 'page' && IS.state !== 'open' ? (IS.state === 'closed' ? 'closed ' : '') : 'open ';
  if (v.busy && !v.rows.length) return '<p class="empty1">Asking the hosts…</p>';
  /* What a host said, in full: unreachable and quiet are different answers. */
  const bad = v.errors.length ? `<div class="knock" role="status">${v.errors.map(e => `<div class="kr"><span>${ic('warn', 16)}</span><span><b>${esc(e.repo_label || 'Issues')}</b> ${e.repo_label ? 'could not be read' : 'could not be read at all'}<small>${esc(e.message)}</small></span></div>`).join('')}</div>` : '';
  if (!v.counts.length && !v.errors.length) return `<div class="isnone"><p>No repository is being read yet.</p><button type="button" class="btn" data-act="isrepos" data-k="is-first-${k}">${ic('plus', 16, 2)}Add a repository</button></div>`;
  const chips = v.counts.length > 1 ? `<div class="fgrp ischips">${v.counts.map(c => `<button type="button" class="fchip" data-act="ischip" data-is="${k}" data-ref="${esc(c.repo_ref)}" data-k="isc-${k}-${esc(c.repo_ref)}" aria-pressed="${!v.off.has(c.repo_ref)}">${esc(c.repo_label)}<span class="c">${c.count == null ? '–' : c.count >= IS.limit ? c.count + '+' : c.count}</span></button>`).join('')}</div>` : '';
  /* The hosts' own count, so an empty read is not told as an empty tracker. */
  const known = k === 'page' ? IS.totals && IS.totals.totals[IS.state] : S.issues.open;
  const list = some.length ? `<div class="islist">${some.map(x => issueRow(x, k)).join('')}</div>`
    : v.rows.length ? `<div class="isnone"><p>Nothing here matches.</p><button type="button" class="ghost" data-act="isclear" data-is="${k}" data-k="is-clear-${k}">Show everything</button></div>`
    : v.counts.some(c => c.count != null) ? `<div class="isnone"><p>${known ? `None of the newest ${IS.limit} read here is an issue: a host can count pull requests among them. ${known} ${what}issues are further back.` : `No ${what}issues${v.errors.length ? ' in the ones that answered' : ''}.`}</p>${known && k === 'page' && IS.limit < 100 ? '<button type="button" class="ghost" data-act="islimit" data-k="is-limit" aria-haspopup="listbox">Read more per repository</button>' : ''}</div>` : '';
  const step = (n, text, stop) => `<button type="button" class="ghost" data-act="ispage" data-is="${k}" data-n="${n}" data-k="is-go-${k}${n}" ${stop ? 'disabled' : ''}>${text}</button>`;
  const total = k === 'page' && IS.totals && IS.totals.totals[IS.state], cut = total && v.rows.length < total;
  const sizes = k !== 'page' ? '' : `<span class="ispg-r"><button type="button" class="ghost" data-act="issize" data-k="is-size" aria-haspopup="listbox">${v.size} per page</button><button type="button" class="ghost" data-act="islimit" data-k="is-limit" aria-haspopup="listbox" data-tip="How many each host is asked for">${IS.limit} per repository</button></span>`;
  const pager = !v.rows.length ? '' : `<div class="ispg">${pages > 1 ? step(-1, '‹ Newer', !v.page) : ''}<span class="muted small2">${hit.length ? `${from + 1}–${from + some.length} of ${hit.length}` : '0'}${cut ? ` · the newest of ${total}` : ''}</span>${pages > 1 ? step(1, 'Older ›', v.page >= pages - 1) : ''}${sizes}</div>`;
  return `${bad}${chips}<div class="${v.busy ? 'isbusy' : ''}" aria-busy="${v.busy}">${list}${pager}</div>`;
}
const issueSearch = k => `<label class="isq">${ic('find', 16)}<input type="search" data-isq="${k}" data-k="isq-${k}" value="${esc(IS[k].q)}" placeholder="Title, label, repository, person" aria-label="Filter the issues" autocomplete="off"></label>`;
function issuesPage() {
  if (!S.issues) return '<div class="page wide"><h1 class="title">Issues</h1><p class="lede">Loading…</p></div>';
  if (!issuesOn()) return `<div class="page wide"><h1 class="title">Issues</h1><p class="lede">Issues are not switched on here. <button type="button" class="qbtn isq1" aria-label="How to switch it on" data-tip="Whoever runs the server sets MASTERMIND_ISSUES=on. It is off unless a deployment asks for it.">?</button></p></div>`;
  return `<div class="page wide ispage">
    <div class="sphead"><h1 class="title">Issues</h1><button type="button" class="qbtn isq1" aria-label="About this page" data-tip="Read from each host as the page opens, and kept nowhere. A row opens the issue on its own host, which is where it is answered.">?</button>
      <div class="sptools"><button type="button" class="ghost" data-act="isread" data-is="page" data-k="is-read" data-tip="Ask the hosts again">Refresh</button><button type="button" class="ghost" data-act="isrepos" data-k="is-repos">${ic('gear', 16)}Repositories${IS.repos.length ? `<span class="muted">${IS.repos.length}</span>` : ''}</button></div></div>
    <div class="sigband s4 s3" id="is-tiles">${issueTiles()}</div>
    ${issueSearch('page')}
    <div id="is-page" class="isres">${issueResults('page')}</div>
  </div>`;
}
/* The same list under a sprint, folded: what is open is a planning question. */
function sprintIssues() {
  if (!issuesOn()) return '';
  if (IS.foldOpen && !IS.fold.read) setTimeout(() => readIssues('fold'), 0);
  return `<section class="isfold"><button type="button" class="isfb" data-act="isfold" data-k="is-fold" aria-expanded="${IS.foldOpen}">${ic('chev', 16, 2)}<b>Open issues</b>${S.issues.open != null ? `<span class="muted">${S.issues.open}</span>` : ''}</button>
    ${IS.foldOpen ? `<div class="isfh">${issueSearch('fold')}<button type="button" class="ghost" data-act="isread" data-is="fold" data-k="is-read-fold" data-tip="Ask the hosts again">Refresh</button><a class="ghost" href="#/issues" data-k="is-all">All issues</a></div><div id="is-fold" class="isres">${issueResults('fold')}</div>` : ''}</section>`;
}
/* ----- which repositories are read. A draft until Save, held on the sheet itself:
   closing drops it, and a token typed into it, with the element. ----- */
const repoName = r => (r.label || '').trim() || [r.owner, r.repo].filter(Boolean).join('/') || 'New repository';
async function repoSheet(add = false) {
  await loadIssuesOn(); if (!issuesOn()) { render(); return; }
  $('#layer').innerHTML = `<div class="veil" data-close></div><aside class="sheet sett isset" role="dialog" aria-modal="true" aria-label="Repositories"><button type="button" class="x" data-close aria-label="Close">${ic('x', 18)}</button>
    <h2>Repositories</h2><p class="sub2">Read for the whole team. A read-only token is enough. <button type="button" class="qbtn isq1" aria-label="About tokens" data-tip="Nothing here writes to a host. A token is stored with the sign-in secrets, never shown again, and left out of every export.">?</button></p>
    <div id="isrows"></div>
    <div class="sbtns"><button type="button" class="ghost" id="isadd">${ic('plus', 15, 2)}Add repository</button></div>
    <p class="err" id="iserr" role="alert"></p>
    <div class="sbtns"><button type="button" class="btn" id="issave">Save</button><button type="button" class="ghost" data-close>Cancel</button></div>
    <details class="islog"><summary>Change log</summary><div id="islog"></div></details></aside>`;
  const box = $('.isset'); box.draft = IS.repos.map(r => ({...r, token: null, was: repoIs(r)})); box.editing = null;
  const more = () => { box.draft.push({provider: 'github', base_url: '', owner: '', repo: '', label: '', enabled: true, token: '', token_set: false}); box.editing = box.draft.length - 1; repoRows(); $('#isrows [data-f=owner]')?.focus(); };
  $('#isadd').onclick = more; $('#issave').onclick = saveRepos;
  $('.islog').addEventListener('toggle', e => { if (e.target.open) repoLog(); });
  add ? more() : (repoRows(), $('.isset .x').focus());
}
/* A stored token belongs to one repository (`repo_ref` on the server), and the server
   does not carry it to another. `was` is the one it was saved for. */
const repoIs = r => [r.provider || 'github', (r.owner || '').trim(), (r.repo || '').trim()].join('/');
const tokenHint = r => r.token ? 'Typed, kept on Save' : !r.token_set ? 'Read-only token' : r.was === repoIs(r) ? 'Stored. Type to replace it' : 'Needed again: the stored one is for another repository';
const saidHTML = r => !r.said ? '' : r.said.busy ? '<span class="px plain">asking…</span>' : r.said.ok ? '<span class="px ok">✓ answers</span>' : '<span class="px late">refused</span>';
function repoRows() {
  const D = $('.isset'), box = $('#isrows'); if (!box) return;
  box.innerHTML = D.draft.map((r, i) => { const open = D.editing === i;
    return `<div class="isent" data-i="${i}"><div class="isline"><i ${hue(i)}></i><b>${esc(repoName(r))}</b><span class="muted small2">${esc((ISSUE_HOSTS.find(h => h[0] === r.provider) || ['', ''])[1])}${r.enabled === false ? ' · not read' : ''}</span><span class="issaid">${saidHTML(r)}</span><button type="button" class="ghost sm" data-b="edit" aria-expanded="${open}">${open ? 'Done' : 'Edit'}</button></div>
      ${open ? `<div class="isform"><div class="seg full" role="group" aria-label="Host">${ISSUE_HOSTS.map(([v, l]) => `<button type="button" data-b="host" data-v="${v}" aria-pressed="${r.provider === v}">${l}</button>`).join('')}</div>
        ${[['owner', 'Owner', 'Person, organisation or group'], ['repo', 'Repository', 'Its own name'], ['base_url', 'Address', r.provider === 'forgejo' ? 'https://git.example.com' : 'Blank for the public one'], ['label', 'Shown as', 'Blank for owner/name']].map(([f, l, ph]) => `<label><span class="lbl">${l}</span><input data-f="${f}" value="${esc(r[f] || '')}" placeholder="${ph}" autocomplete="off" spellcheck="false"></label>`).join('')}
        <label class="full"><span class="lbl">Token</span><input type="password" data-f="token" value="" placeholder="${tokenHint(r)}" autocomplete="new-password"></label>
        <p class="err full ismsg">${r.said && !r.said.ok && !r.said.busy ? esc(r.said.message) : ''}</p>
        <div class="full isbtns"><label class="chk rip"><input type="checkbox" data-f="enabled" ${r.enabled !== false ? 'checked' : ''}><span>Read this one</span></label><button type="button" class="ghost" data-b="test">Test</button>${r.token_set ? '<button type="button" class="ghost" data-b="forget">Forget token</button>' : ''}<button type="button" class="ghost isrm" data-b="remove">Remove</button></div></div>` : ''}</div>`; }).join('') || '<p class="empty1">None yet.</p>';
  $$('.isent', box).forEach(el => { const i = +el.dataset.i, r = D.draft[i];
    const again = sel => { repoRows(); $(`.isent[data-i="${i}"] ${sel}`, $('#isrows'))?.focus(); };
    const on = {edit: () => { D.editing = D.editing === i ? null : i; again('[data-b=edit]'); }, test: () => testRepo(r, el),
      forget: () => { r.token = ''; r.token_set = false; r.said = null; again('[data-f=token]'); },
      remove: () => { D.draft.splice(i, 1); D.editing = null; repoRows(); $('#isadd').focus(); }};
    $$('[data-b]', el).forEach(b => b.onclick = () => b.dataset.b === 'host' ? (r.provider = b.dataset.v, r.said = null, again(`[data-v=${b.dataset.v}]`)) : on[b.dataset.b]());
    $$('[data-f]', el).forEach(x => { const f = x.dataset.f;
      if (f === 'enabled') x.onchange = () => { r.enabled = x.checked; };
      else x.oninput = () => { r[f] = x.value; $('.isline b', el).textContent = repoName(r); clearTimeout(IS.testT);
        /* Emptied again is not a request to forget: only Forget token clears a stored one. */
        if (f === 'token' && !x.value.trim()) r.token = r.token_set ? null : '';
        /* What the host said was about what was typed then. */
        if (f !== 'label' && r.said) { r.said = null; $('.issaid', el).innerHTML = ''; $('.ismsg', el).textContent = ''; }
        $('[data-f=token]', el).placeholder = tokenHint(r);
        /* A wrong token is what this form is for catching, so it is tried once the typing stops. */
        if (f === 'token' && x.value) IS.testT = setTimeout(() => testRepo(r, el), 900); }; }); });
}
const repoBody = r => ({provider: r.provider || 'github', base_url: (r.base_url || '').trim(), owner: (r.owner || '').trim(), repo: (r.repo || '').trim(), label: (r.label || '').trim(), enabled: r.enabled !== false, token: r.token ?? null});   // null keeps the stored token; '' clears it
async function testRepo(r, el) {
  const say = () => { if (!el.isConnected) return repoRows(); $('.issaid', el).innerHTML = saidHTML(r); const m = $('.ismsg', el); if (m) m.textContent = r.said.ok || r.said.busy ? '' : r.said.message; };
  if (!r.owner || !r.repo) { r.said = {ok: false, message: 'The owner and the repository are needed first.'}; return say(); }
  const mine = r.said = {busy: true}; say(); let got;
  try { got = await api('/api/issues/test', {method: 'POST', body: repoBody(r)}); } catch (e) { got = {ok: false, message: e.message}; }
  if (r.said === mine && $('#isrows')) { r.said = got; say(); }
}
async function saveRepos() {
  const b = $('#issave'); clearTimeout(IS.testT);
  const lost = $('.isset').draft.find(r => r.token_set && !r.token && r.was !== repoIs(r));
  if (lost) { $('#iserr').textContent = `${repoName(lost)} is another repository now, so its stored token was not used. Type a token for it, or press Forget token to go without one.`; return; }
  b.disabled = true;
  try { const c = await api('/api/issues/repos', {method: 'PUT', body: {repos: $('.isset').draft.map(repoBody)}}); IS.repos = c.repos || []; close(); toast('Repositories saved.');
    IS.fold.read = false; S.issuesAt = 0; render(); if (st.view === 'issues') readIssues('page'); }
  catch (e) { const m = $('#iserr'); if (m) m.textContent = e.message; b.disabled = false; }
}
async function repoLog() {
  let rows = null; try { rows = (await api('/api/issues/changes')).changes || []; } catch (e) {}
  const el = $('#islog'); if (!el) return;
  el.innerHTML = !rows ? '<p class="empty1">Could not read the log.</p>' : rows.map(c => `<div class="islg"><span class="muted">${esc((c.at || '').slice(0, 16).replace('T', ' '))}</span><span><b>${esc(c.repo_ref)}</b> ${esc(c.field)}: ${c.old_value ? esc(c.old_value) + ' → ' : ''}${esc(c.new_value || '–')}</span></div>`).join('') || '<p class="empty1">Nothing has changed here yet.</p>';
}
Object.assign(ACT, {
  isstate: b => { if (IS.state === b.dataset.s) return; IS.state = b.dataset.s; IS.page.rows = []; readIssues('page'); },
  isread: b => readIssues(b.dataset.is), isrepos: b => repoSheet((b.dataset.k || '').startsWith('is-first')),
  ischip: b => { const v = IS[b.dataset.is], ref = b.dataset.ref; v.off.has(ref) ? v.off.delete(ref) : v.off.add(ref); v.page = 0; drawIssues(b.dataset.is); },
  isclear: b => { const v = IS[b.dataset.is]; v.q = ''; v.off.clear(); const i = $(`[data-isq=${b.dataset.is}]`); if (i) { i.value = ''; i.focus(); } drawIssues(b.dataset.is); },
  ispage: b => { IS[b.dataset.is].page += +b.dataset.n; drawIssues(b.dataset.is); const el = $(`#is-${b.dataset.is}`); if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({block: 'start'}); },
  issize: b => pick(b, {opts: [10, 25, 50, 100].map(n => ({v: n, label: `${n} per page`})), cur: IS.page.size, onPick: n => { IS.page.size = n; IS.page.page = 0; drawIssues('page'); }}),
  islimit: b => pick(b, {opts: [25, 50, 100].map(n => ({v: n, label: `${n} per repository`})), cur: IS.limit, onPick: n => { IS.limit = n; readIssues('page'); }}),
  isfold: () => { IS.foldOpen = !IS.foldOpen; render(true); }
});
document.addEventListener('input', e => { const k = e.target.dataset && e.target.dataset.isq; if (!k) return; IS[k].q = e.target.value; IS[k].page = 0; drawIssues(k); });
/* Each visit asks the hosts again; a colleague's edit to the plan does not. */
window.addEventListener('hashchange', () => { if (st.view === 'issues') IS.page.read = false; if (st.view === 'sprint') IS.fold.read = false; });

/* ---------- Year in review (amendment 16) ----------
 * `#/review/<team or handle>/<year>`: hidden, in no menu, and the same for
 * whoever opens it. Every figure is `/api/review`'s, worked out from the plan
 * and the sprint files on each visit and stored nowhere; nothing outside this
 * page reads one. Causes are drawn per quarter for the team and never counted
 * for a person (amendment 17). To put it in the sidebar, see `side()`. */
const RV = {who: 'team', year: 0, data: null, error: '', ai: null, seq: 0, aiFor: '', more: new Set(), table: false, printing: false};
const rvHref = (who, year) => `#/review/${encodeURIComponent(who)}/${year}`;
const rvKey = () => RV.who.toLowerCase() + '/' + RV.year;
function rvRoute(parts) {
  let who = 'team'; try { who = decodeURIComponent(parts[1] || '').trim().replace(/^@/, '') || 'team'; } catch (e) {}
  const year = /^\d{4}$/.test(parts[2] || '') && +parts[2] ? +parts[2] : TODAY.getFullYear();
  if (who !== RV.who || year !== RV.year) { RV.who = who; RV.year = year; RV.data = null; RV.error = ''; RV.more.clear(); }
}
async function loadReview() {
  const seq = ++RV.seq, key = rvKey(), q = `year=${RV.year}&subject=${encodeURIComponent(RV.who)}`;
  try {
    const got = await api('/api/review?' + q); if (seq !== RV.seq) return;
    RV.data = got; RV.error = ''; if (!S.people.length) S.people = got.people || [];
    RV.who = got.subject; const h = rvHref(RV.who, RV.year); if (st.view === 'review' && location.hash !== h) history.replaceState(null, '', h);
  } catch (e) { if (seq === RV.seq) { RV.data = null; RV.error = e.status === 404 ? 'who' : e.message || 'Something went wrong.'; } return; }
  /* Asked once a visit, not on every edit a colleague makes: the call costs money. */
  if (RV.aiFor !== key) askReviewAi(false);
}
async function askReviewAi(refresh) {
  const key = RV.aiFor = rvKey(); RV.ai = null; const mine = RV.aiSeq = (RV.aiSeq || 0) + 1;
  /* A server with no key answers at once, and then there is no box at all. */
  const slow = setTimeout(() => { if (mine === RV.aiSeq) { RV.ai = {status: 'asking'}; swap($('#rv-ai'), rvAi()); } }, refresh ? 0 : 700);
  let got; try { got = await api(`/api/review/ai?year=${RV.year}&subject=${encodeURIComponent(RV.who)}${refresh ? '&refresh=true' : ''}`); } catch (e) { got = {status: 'error', detail: e.message}; }
  clearTimeout(slow); if (mine !== RV.aiSeq || key !== rvKey()) return;
  RV.ai = got; swap($('#rv-ai'), rvAi());
}
const n1 = v => String(Math.round(Number(v || 0) * 10) / 10);
const rvOk = t => `<span class="okk">${t}</span>`, rvLate = t => `<span class="late">${t}</span>`;
const rvTally = t => [t.on_time ? rvOk(`${t.on_time} on time`) : '', t.late ? rvLate(`${t.late} late${t.avg_late_days ? `, ${t.avg_late_days} d on average` : ''}`) : '', t.unknown ? `${t.unknown} with no date to compare` : ''].filter(Boolean).join(' · ');
const rvTile = (big, unit, name, sub, tip = '', cls = '') => `<div class="sig ${cls}" ${tip ? `data-tip="${esc(tip)}" tabindex="0"` : ''}><span class="big">${big}${unit ? `<small>${unit}</small>` : ''}</span><span><b>${name}</b><small>${sub}</small></span></div>`;
const rvCard = (title, body, {tip = '', n = '', cls = '', tools = ''} = {}) => `<section class="col3 rvcard ${cls}"><div class="sec-h"><h2>${title}</h2>${tip ? `<button type="button" class="qbtn" aria-label="About ${esc(title)}" data-tip="${esc(tip)}">?</button>` : ''}${tools}${n !== '' ? `<span class="n">${n}</span>` : ''}</div>${body}</section>`;
const rvNone = t => `<p class="empty1">${t}</p>`;
/* A long list opens in place, and whole on paper: nothing is cut off for good. */
function rvList(key, rows, limit, none, wrap = x => x) {
  if (!rows.length) return rvNone(none);
  const all = RV.printing || RV.more.has(key) || rows.length <= limit + 1;
  return wrap(rows.slice(0, all ? rows.length : limit).join('')) + (rows.length > limit + 1 && !RV.printing ? `<button type="button" class="ghost rvmore" data-act="rvmore" data-m="${key}" data-k="rvm-${key}">${all ? 'Show fewer' : `Show all ${rows.length}`}</button>` : '');
}
function rvPromise(p) {
  if (!p.delivered) return '';
  if (p.delivered_late == null) return '<span class="px plain">no date to compare</span>';
  const n = p.delivered_late, plan = p.delivered_against === 'plan';
  return `<span class="px ${n > 0 ? 'late' : 'ok'}" ${plan ? 'data-tip="No promise was recorded, so this is against the plan, which may itself have moved"' : ''}>${n > 0 ? `${n} d late` : n < 0 ? `${-n} d early` : 'on the day'}${plan ? ' vs plan' : ''}</span>`;
}
function rvProject(p, team) {
  const stands = p.delivered ? (p.delivered_on ? `delivered ${fmt(d(p.delivered_on))}` : 'delivered, day not recorded') : LABEL[p.stage] || p.stage;
  const k = p.delivered ? (p.delivered_late > 0 ? 'late' : 'ok') : p.stage === 'overdue' ? 'late' : p.stage === 'active' ? 'blue' : '';
  return `<a class="r1 rvrow ${k}" href="#/project/${p.id}" data-k="rvp-${p.id}"><span class="k"></span><span class="t"><b>${esc(p.name || 'No name')}</b><small>${esc(stands)} · ${p.big ? '<b>big</b>' : 'small'}, ${n1(p.planned_sp)} SP planned · ${esc(p.kind || 'unclassified')}</small></span>${team ? ownerChip(p) : '<span></span>'}${rvPromise(p) || '<span></span>'}</a>`;
}
function rvSlip(x) {
  const by = f => x.fields.includes(f), day = by('delivered_on') || by('achieved_on');
  const what = by('baseline') ? 'first promise reset' : by('stage') ? 'taken back to an idea' : day ? 'delivery day set by hand' : '';
  /* A delivery day put right is a correction, not a slip, so it has no colour. */
  const n = x.days ? `<span class="px ${day ? 'plain' : x.days > 0 ? 'late' : 'ok'}">${sign(x.days)} d</span>` : '';
  return `<div class="rvslip"><span class="when">${fmt(d(x.at))}</span><span class="t"><a href="#/project/${+x.project_id}"><b>${esc(x.item || x.project || 'No name')}</b>${x.item ? ` <span class="muted">${esc(x.project)}</span>` : ''}</a><span class="why">${esc(x.reason)}</span><small>${[x.cause && esc(x.cause), what, x.author && '@' + esc(x.author)].filter(Boolean).join(' · ')}</small></span>${n}</div>`;
}
/* SP done, one column a sprint: product on the baseline, platform above it. */
function rvChart(D) {
  const by = new Map(D.work.per_sprint.map(x => [x.number, x])), cols = D.sprints.numbers.map(n => by.get(n) || {number: n, product: 0, platform: 0});
  if (!cols.length) return rvNone(`No sprint file ends in ${D.year}.`);
  const sum = c => c.product + c.platform, top = Math.max(...cols.map(sum), 1), raw = top / 3, mag = 10 ** Math.floor(Math.log10(raw)), step = Math.max(1, [1, 2, 5, 10].find(m => m * mag >= raw) * mag), max = Math.ceil(top / step) * step;
  const ticks = []; for (let t = 0; t <= max + step / 9; t += step) ticks.push(t);
  const best = cols.reduce((a, c) => sum(c) > sum(a) ? c : a), every = cols.length > 16 ? 2 : 1;
  const legend = '<div class="rvleg"><span><i class="pr"></i>Product</span><span><i class="pl"></i>Platform</span></div>';
  if (RV.table) return `${legend}<table class="spt rvt"><thead><tr><th>Sprint</th><th class="n">Product SP</th><th class="n">Platform SP</th></tr></thead><tbody>${cols.map(c => `<tr><td><a href="#/sprint/${c.number}">Sprint ${c.number}</a></td><td class="n">${n1(c.product)}</td><td class="n">${n1(c.platform)}</td></tr>`).join('')}</tbody></table>`;
  return `${legend}<div class="rvch" role="group" aria-label="SP done in each sprint"><div class="rvax" aria-hidden="true">${ticks.map(t => `<span style="bottom:${t / max * 100}%">${n1(t)}</span>`).join('')}</div>
    <div class="rvpl"><div class="rvgl" aria-hidden="true">${ticks.map(t => `<i style="bottom:${t / max * 100}%"></i>`).join('')}</div>${cols.map((c, i) => `<div class="rvco" tabindex="0" role="img" aria-label="Sprint ${c.number}: ${n1(c.product)} product, ${n1(c.platform)} platform" data-tip="${n1(c.product)} product · ${n1(c.platform)} platform" data-tip-body="Sprint ${c.number}">
      <span class="st">${c === best && sum(c) ? `<em>${n1(sum(c))}</em>` : ''}${c.platform > 0 ? `<b class="pl" style="height:${c.platform / max * 100}%"></b>` : ''}${c.product > 0 ? `<b class="pr" style="height:${c.product / max * 100}%"></b>` : ''}</span><small>${i % every ? '' : c.number}</small></div>`).join('')}</div></div>`;
}
/* How the plan held, by the quarter a date was due in (amendment 17). The team's only. */
function rvAccuracy(D) {
  const A = D.accuracy; if (!A) return '';
  const rows = A.quarters.map(q => { const why = [...q.causes.map(c => `${esc(c.cause)} ×${c.count}`), q.followed ? `moved with another item ×${q.followed}` : '', q.no_cause ? `no cause recorded ×${q.no_cause}` : ''].filter(Boolean).join(' · ');
    return `<div class="rvq"><b>${esc(q.quarter.slice(5))}</b><div>${q.due ? `<span class="mtr" role="img" aria-label="${q.kept} of ${q.due}"><i style="width:${q.kept / q.due * 100}%"></i></span><p>${q.kept} of ${q.due} on time${q.late ? ` · ${rvLate(`${q.late} late, median ${n1(q.median_late_days)} d`)}${q.open ? `, ${q.open} still open` : ''}` : ''}</p>${why ? `<p class="muted small2">${why}</p>` : ''}` : '<p class="muted">Nothing due</p>'}</div></div>`; }).join('');
  return rvCard('How the plan held', rows, {tip: 'Phase ends and checkpoints, in the quarter they were promised for: how many landed on or before that day, and what was behind the rest. One still open past its day counts as late.', n: A.due ? `${A.kept}/${A.due}` : ''});
}
function rvPeople(D) {
  const cols = ['Owned', 'Big / small', 'Delivered', 'Product SP', 'Platform SP', 'Reviews', 'Interrupts'];
  const rows = D.glance.map(g => `<tr><td>${g.in_directory ? `<a href="${esc(rvHref(g.handle, D.year))}" class="who">${avatar(g.handle)}<span>${esc(g.display_name || '@' + g.handle)}</span></a>` : `<span class="who" data-tip="Named as an owner, not in the directory">${avatar(g.display_name || '?')}<span>${esc(g.display_name)}</span></span>`}</td>${[g.owned, `${g.big} / ${g.small}`, g.delivered, n1(g.product_sp), n1(g.platform_sp), g.reviews, g.interrupts ? `${n1(g.interrupt_hours)} h · ${g.interrupts}` : 0].map((v, i) => `<td class="n" data-l="${cols[i]}">${v}</td>`).join('')}</tr>`);
  return rvCard('People', rvList('people', rows, 40, 'Nobody in the directory yet.', x => `<table class="spt rvt rvpeople"><thead><tr><th>Person</th>${cols.map(c => `<th class="n">${c}</th>`).join('')}</tr></thead><tbody>${x}</tbody></table>`), {tip: 'Owned is the project\'s Owner field. SP is sprint rows marked done, as PIC, at their share. In the directory\'s order: this is not a ranking.'});
}
function rvOps(W) {
  const li = (t, sprint, v) => `<div class="rvli"><span class="t">${esc(t || 'No name')} <a class="muted" href="#/sprint/${sprint}">Sprint ${sprint}</a></span><span class="v">${v}</span></div>`;
  const pl = W.platform.list.slice().sort((a, b) => b.sp - a.sp).map(x => li(x.task, x.sprint, `${n1(x.sp)} SP`));
  const it = W.interrupts.list.slice().sort((a, b) => (b.hours ?? -1) - (a.hours ?? -1)).map(x => li(x.task, x.sprint, x.hours == null ? esc(x.time || '–') : `${n1(x.hours)} h`));
  return rvCard('Ops', `<h3 class="rvh">Platform work</h3>${rvList('platform', pl, 6, 'None marked done.')}<h3 class="rvh">Interrupts</h3>${rvList('interrupts', it, 6, 'None written down.')}${W.interrupts.no_time ? `<p class="muted small2">${plural(W.interrupts.no_time, 'interrupt')} with no hours or minutes: listed, not in the total.</p>` : ''}`, {tip: 'Platform rows marked done, and unplanned work as it was written down. Kept apart from product SP.'});
}
function rvAi() {
  const A = RV.ai; if (!A || A.status === 'off') return '';
  const list = (t, items) => `<h3 class="rvh">${t}</h3>${(items || []).length ? `<ul>${items.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : rvNone('Nothing to add.')}`;
  const again = A.status === 'asking' ? '' : '<button type="button" class="ghost rvagain" data-act="rvagain" data-k="rvagain">Ask again</button>';
  return rvCard('Worth talking about', A.status === 'asking' ? rvNone('Asking…') : A.status === 'error' ? `<p class="late">${esc(A.detail || 'No answer.')}</p>`
    : `<div class="rvaig"><div>${list('Patterns', A.patterns)}</div><div>${list(RV.who === 'team' ? 'Questions worth discussing' : 'Questions for the 1:1', A.questions)}</div></div><p class="muted small2">Suggestions, not a judgement${A.model ? `. Written by ${esc(A.model)} from the figures on this page` : ''}.</p>`,
    {cls: 'rvai', tools: again, tip: 'It reads the figures on this page and nothing else, describes patterns and suggests questions. It is told not to rate anyone.'});
}
function reviewPage() {
  const D = RV.data, year = RV.year, nav = `<div class="rvyear" role="group" aria-label="Year"><a class="ghost" href="${esc(rvHref(RV.who, Math.max(1, year - 1)))}" data-k="rvprev" aria-label="The year before">‹</a><b>${year}</b><a class="ghost" href="${esc(rvHref(RV.who, Math.min(9999, year + 1)))}" data-k="rvnext" aria-label="The year after">›</a></div>`;
  const about = '<button type="button" class="qbtn" aria-label="About this page" data-tip="In no menu: it opens by its address, and shows everyone the same. Worked out from the plan and the sprint files each time, and stored nowhere.">?</button>';
  if (RV.error) return `<div class="page wide rvpage"><div class="crumb">Year in review</div><h1 class="title">${RV.error === 'who' ? `Nobody called @${esc(RV.who)}` : 'Could not work it out'}</h1><p class="lede">${RV.error === 'who' ? 'The directory has no such handle.' : esc(RV.error)}</p><p class="rvback"><a class="btn" href="${esc(rvHref('team', year))}">The whole team</a>${RV.error === 'who' ? '' : '<button type="button" class="ghost" data-act="rvretry">Try again</button>'}</p></div>`;
  if (!D) return `<div class="page wide rvpage"><div class="crumb">Year in review</div><h1 class="title">${RV.who === 'team' ? 'The whole team' : '@' + esc(RV.who)}</h1>${nav}<p class="lede">Working it out…</p></div>`;
  const team = D.subject === 'team', W = D.work, name = team ? 'The whole team' : D.person.display_name || '@' + D.person.handle, set = D.settings;
  const box = (k, label, after, v, step, min, tip) => `<label data-tip="${esc(tip)}"><b>${label}</b><input type="number" data-rvset="${k}" data-k="rvset-${k}" min="${min}" step="${step}" value="${esc(v)}">${after}</label>`;
  const interrupts = `${n1(W.interrupts.hours)} h of interrupts, ${plural(W.interrupts.items, 'item')}`;
  const tiles = team ? `<div class="sigband">${rvTile(D.delivered.count, '', D.delivered.count === 1 ? 'project delivered' : 'projects delivered', `${D.delivered.big} big · ${D.delivered.small} small${D.delivered.no_day ? ` · ${D.delivered.no_day} with no day recorded` : ''}`, 'Marked finished, this year. One closed without finishing never counts', D.delivered.count ? 'calm' : '')}
        ${rvTile(D.phases.count, '', 'phases delivered', rvTally(D.phases) || 'None yet')}${rvTile(D.checkpoints.count, '', 'checkpoints reached', rvTally(D.checkpoints) || 'None yet')}</div>
      <div class="sigband rv2">${rvTile(D.quarter_goals.achieved, D.quarter_goals.set ? '/' + D.quarter_goals.set : '', 'quarter goals', !D.quarter_goals.set ? 'None set' : D.quarter_goals.missed.length ? `Not yet: ${D.quarter_goals.missed.map(x => esc(x.slice(5))).join(', ')}` : 'All achieved')}
        ${rvTile(n1(W.product.sp), '', 'product SP done', plural(W.product.items, 'row') + ' marked done')}${rvTile(n1(W.platform.sp), '', 'platform SP done', interrupts)}</div>`
    : `<div class="sigband">${rvTile(D.owned.count, '', D.owned.count === 1 ? 'project owned' : 'projects owned', `${D.owned.big} big · ${D.owned.small} small · ${D.owned.delivered} delivered`)}
        ${rvTile(n1(W.product.sp), '', 'product SP done', `${plural(W.product.items, 'row')} as PIC`, 'Rows marked done. A shared row counts at this person\'s share')}${rvTile(D.phases.count, '', 'owned phases delivered', rvTally(D.phases) || 'None yet')}</div>
      <div class="sigband rv2">${rvTile(W.reviews.count, '', W.reviews.count === 1 ? 'review' : 'reviews', `${n1(W.reviews.credit)} review credit`, 'Review effort, shown on its own. It is never added to SP')}
        ${rvTile(n1(W.platform.sp), '', 'platform SP done', plural(W.platform.items, 'item'))}${rvTile(n1(W.interrupts.hours), ' h', 'of interrupts', plural(W.interrupts.items, 'item'))}</div>`;
  const fix = !D.problems.length ? '' : `<details class="attn rvfix" ${RV.printing || RV.more.has('fix') ? 'open' : ''}><summary data-k="rvfix">${ic('warn', 17)}${D.problems.length === 1 ? '1 done row counts' : `${D.problems.length} done rows count`} for nobody yet<span class="chev">${ic('chev', 16, 2)}</span></summary>
      <div class="rvfixl">${D.problems.map(x => `<div><a href="#/sprint/${+x.sprint}"><b>${esc(x.task || 'No name')}</b> <span class="muted">Sprint ${esc(x.sprint)}</span></a><p>${esc(x.problem)}</p><code>${esc(x.cell || '(empty)')}</code></div>`).join('')}</div></details>`;
  const order = D.projects.filter(p => !p.closed).sort((a, b) => b.delivered - a.delivered || (a.delivered_on || '9').localeCompare(b.delivered_on || '9') || a.name.localeCompare(b.name));
  const closed = (D.closed || []).map(p => `<div class="rvslip rvclosed"><span class="t"><a href="#/project/${+p.id}"><b>${esc(p.name || 'No name')}</b></a><span class="why">${esc(p.end_note)}</span><small>${[p.end_cause && esc(p.end_cause), team && p.owner && esc(ownerTxt(p))].filter(Boolean).join(' · ')}</small></span></div>`);
  const projects = rvCard(team ? 'Projects' : 'Projects owned', rvList('projects', order.map(p => rvProject(p, team)), 8, team ? `No project on the calendar in ${D.year}.` : `Owns no project in ${D.year}.`) + (closed.length ? `<h3 class="rvh">Closed without finishing</h3>${closed.join('')}` : ''),
    {tip: 'On the calendar this year, or delivered in it. Late and early are against the promise made when it was committed.', n: order.length || ''});
  const slips = rvCard(team ? 'Dates moved, and why' : 'Dates moved on owned projects', rvList('slips', D.slips.slice().reverse().map(rvSlip), 6, `No committed date moved in ${D.year}.`),
    {tip: 'Each move with the reason given at the time. Dates that only followed another, and moves taken back, are left out.', n: D.slips.length || ''});
  const bar = (label, v, max, right) => `<div class="rvbar"><span class="t">${label}</span><span class="tr">${max ? `<i style="width:${v / max * 100}%"></i>` : ''}</span><span class="v">${right}</span></div>`;
  const worked = () => { const list = [...W.projects.map(x => ({l: `<a href="#/project/${+x.project_id}">${esc(x.name || 'No name')}</a>`, ...x})), ...(W.unlinked.items ? [{l: '<span class="muted">No project named</span>', ...W.unlinked}] : [])], top = list.length > 1 ? Math.max(0, ...list.map(x => x.sp)) : 0;   // one bar compares with nothing
    return rvCard('Worked on', rvList('worked', list.map(x => bar(x.l, x.sp, top, `${n1(x.sp)} SP <small>${plural(x.items, 'row')}</small>`)), 8, `No sprint row marked done in ${D.year}.`), {tip: 'Sprint rows marked done as PIC, by the project their D- or M- reference belongs to.'}); };
  const kinds = () => rvCard('What was delivered', D.kinds.length ? `<div class="rvmix">${D.kinds.map(x => `<span><b>${x.count}</b> ${esc(x.kind || 'unclassified')}</span>`).join('')}</div>` : rvNone(`Nothing delivered in ${D.year}.`), {tip: 'Finished projects, by their Kind.'});
  const chart = rvCard('SP done, sprint by sprint', rvChart(D), {tools: D.sprints.numbers.length ? `<button type="button" class="ghost sm rvtab" data-act="rvtable" data-k="rvtable" aria-pressed="${RV.table}">${RV.table ? 'As a chart' : 'As a table'}</button>` : ''});
  return `<div class="page wide rvpage">
    <div class="crumb">Year in review ${about}</div>
    <div class="sphead"><div><h1 class="title"><button type="button" class="sppick" data-act="rvwho" data-k="rvwho" aria-haspopup="listbox" aria-label="${esc(name)}, choose the team or a person">${esc(name)}${ic('chev', 24, 2.2)}</button></h1>${nav}</div>
      <div class="sptools"><button type="button" class="btn soft" data-act="rvpdf" data-k="rvpdf">Save as PDF</button></div></div>
    <p class="rvset"><span>${plural(D.sprints.counted, 'sprint file')}${D.sprints.undated.length ? `, ${D.sprints.undated.length} with no dates left out` : ''}</span>${box('big_points', 'Big from', 'SP', set.big_points, 1, 1, 'A project is big when its planned SP is at least this. Shared by everyone')}${box('review_credit', 'Review credit', 'a row', set.review_credit, 0.5, 0, 'What each reviewer is credited for a done row. Never added to SP. Shared by everyone')}</p>
    ${tiles}${fix}
    <div class="rvgrid">${team ? rvPeople(D) : ''}<div>${projects}${slips}${team ? kinds() : ''}</div><div>${team ? rvAccuracy(D) : worked()}${chart}${rvOps(W)}</div></div>
    <div id="rv-ai">${rvAi()}</div>
  </div>`;
}
Object.assign(ACT, {
  rvwho: b => pick(b, {cur: RV.data ? RV.data.subject : RV.who, ph: 'Whose year?', onPick: v => { location.hash = rvHref(v, RV.year); },
    opts: [{v: 'team', label: 'The whole team'}, ...RV.data.people.map(p => ({v: p.handle, label: `${p.handle} ${p.display_name || ''}`, html: `<span class="who">${avatar(p.handle)}<span>${esc(p.display_name || '@' + p.handle)}</span></span>`, sub: p.display_name ? '@' + p.handle : ''}))]}),
  rvmore: b => { const m = b.dataset.m; RV.more.has(m) ? RV.more.delete(m) : RV.more.add(m); render(); },
  rvtable: () => { RV.table = !RV.table; render(); }, rvagain: () => askReviewAi(true), rvretry: () => refresh(), rvpdf: () => window.print()
});
document.addEventListener('toggle', e => { if (e.target.matches && e.target.matches('.rvfix') && !RV.printing) e.target.open ? RV.more.add('fix') : RV.more.delete('fix'); }, true);
document.addEventListener('change', async e => {
  const k = e.target.dataset && e.target.dataset.rvset; if (!k || !RV.data) return;
  const el = e.target, old = RV.data.settings[k], v = k === 'big_points' ? Math.round(+el.value) : +el.value, field = k === 'big_points' ? 'review_big_points' : k;
  if (el.value.trim() === '' || !(k === 'big_points' ? v >= 1 : v >= 0) || v === old) { el.value = old; return; }
  try { await api('/api/settings', {method: 'PUT', body: {[field]: v}}); toast(k === 'big_points' ? `Big from ${v} SP, for everyone.` : `Review credit is ${v}, for everyone.`, () => api('/api/settings', {method: 'PUT', body: {[field]: old}})); refresh(); }
  catch (x) { el.value = old; toast(typeof x.detail === 'string' ? x.detail : 'That value is out of range.', null, 'bad'); }
});
/* On paper: light, and every list open. The stylesheet hides the shell. */
window.addEventListener('beforeprint', () => { if (st.view !== 'review') return; RV.printing = true; render(true); document.documentElement.dataset.mode = 'light'; });
window.addEventListener('afterprint', () => { if (!RV.printing) return; RV.printing = false; render(true); });
window.addEventListener('hashchange', () => { if (st.view === 'review') RV.aiFor = ''; });

/* ---------- routing ---------- */
const VIEWS = {home, plan, project: projectView, sprint: sprintView, wins: winsView, issues: issuesPage, review: reviewPage};
const after = {
  issues: () => { if (issuesOn() && !IS.page.read) readIssues('page'); },
  sprint: tagRoom,
  plan: () => { if (st.pmode !== 'map') return; drawMap(); if (!mapObs && window.ResizeObserver) { mapObs = new ResizeObserver(() => drawMap()); } const m = $('#map'); if (m && mapObs) { mapObs.disconnect(); mapObs.observe(m); } },
  project: () => { const ph = new URLSearchParams(location.hash.split('?')[1] || '').get('phase'); if (ph && !st._phaseShown) { st._phaseShown = ph; st.open.add(+ph); setTimeout(() => { const r = $(`[data-row="phase:${ph}"]`); r && r.scrollIntoView({block: 'center'}); }, 0); } }
};
/* Addresses the classic view used to have here, from a bookmark or a message. */
const OLD_WAYS = {'#/portfolio': '#/plan', '#/map': '#/plan?view=map', '#/sprint/template': '#/sprint', '#/project': '#/plan'};
async function route() {
  if (OLD_WAYS[location.hash]) { history.replaceState(null, '', OLD_WAYS[location.hash]); }
  const h = location.hash || '#/home', [path, qs] = h.slice(1).split('?'), parts = path.split('/').filter(Boolean);
  const was = st.view + ':' + st.pid + ':' + st.spn;
  st.view = Object.hasOwn(VIEWS, parts[0]) ? parts[0] : 'home';
  if (st.view === 'sprint') { const n = +parts[1] || 0; if (n !== st.spn) st.spn = n; const m = new URLSearchParams(qs || '').get('mode'); st.smode = m === 'planning' || m === 'during' ? m : ''; }
  if (st.view === 'project') { const id = +parts[1] || 0; if (id !== st.pid) { st.pid = id; st.open = new Set(); st.msOpen = new Set(); st.adding = 0; st.shot = false; st._phaseShown = null; S.plan = S.plan && S.plan.project.id === id ? S.plan : undefined; } if (!id) { location.replace(projectHref()); return; } }
  if (st.view === 'project' && new URLSearchParams(qs || '').get('phase')) st.built.add(st.pid);
  if (st.view === 'plan') fload(qs);
  if (st.view === 'wins') st.wnp = +new URLSearchParams(qs || '').get('project') || 0;
  if (st.view === 'home') st.as = (new URLSearchParams(qs || '').get('as') || '').replace(/^@/, '');
  if (st.view === 'review') rvRoute(parts);
  close(); pkClose();
  if (was !== st.view + ':' + st.pid + ':' + st.spn || (st.view === 'review' && !RV.data)) { S.error = ''; window.scrollTo(0, 0); render(true); }   // what went wrong on the page before is not this one's news
  sendHere();
  if (await load()) render(true);
}
window.addEventListener('hashchange', route);

/* ---------- boot ---------- */
(async function boot() {
  document.documentElement.dataset.mode = st.mode; loadReleases();
  try { const a = await api('/auth/status'); S.me = (a && (a.handle || a.name)) || ''; S.armed = !!(a && a.armed); } catch (e) {}
  await route();
  connect();
})();
})();
