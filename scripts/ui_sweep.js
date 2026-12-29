#!/usr/bin/env node
/* The calm front end, driven through a real browser against a real server.
 *
 *   node scripts/ui_sweep.js                 every case
 *   node scripts/ui_sweep.js --only P18,L2   some cases
 *   node scripts/ui_sweep.js --shots DIR     also save the evidence screenshots
 *
 * Starts scripts/ui_server.py (a temp folder, never the real data/ or sprints/),
 * which seeds a known plan. Before each case the plan is put back with
 * /api/import of the export taken after seeding, so cases do not lean on each
 * other. Each case acts through the page, then reads the API back: a page that
 * looks right while nothing was written fails.
 *
 * Every case fails on a page error, a console error or a failed request,
 * except the ones a case names (a 409 the case provokes, for instance).
 *
 * Not a *_check.js: it needs Playwright and a browser, which CI does not have.
 * Uses the preinstalled `playwright` package; installs nothing.
 */
'use strict';
const {spawn} = require('child_process');
const fs = require('fs');
const path = require('path');
const {chromium} = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const argv = process.argv.slice(2);
const opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const ONLY = (opt('--only') || '').split(',').filter(Boolean);
const SHOTS = opt('--shots');
const PORT = +(opt('--port') || 8790);
const PY = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv/Scripts/python.exe')].find(p => fs.existsSync(p)) || 'python3';

/* ---------- dates, as the server sees them ---------- */
const pad = n => String(n).padStart(2, '0');
const iso = t => `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
const d = s => { const [y, m, dd] = s.split('-').map(Number); return new Date(y, m - 1, dd); };
const add = (t, n) => new Date(t.getFullYear(), t.getMonth(), t.getDate() + n);
const now = new Date(), TODAY = new Date(now.getFullYear(), now.getMonth(), now.getDate());

/* ---------- the server ---------- */
let server, BASE, IDS, SNAPSHOT;
function startServer() {
  return new Promise((resolve, reject) => {
    server = spawn(PY, [path.join(ROOT, 'scripts/ui_server.py'), '--port', String(PORT), '--hold-idle', '1'], {cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe']});
    let out = '', err = '';
    const t = setTimeout(() => reject(new Error('server did not start:\n' + err.slice(-2000))), 60000);
    server.stdout.on('data', b => { out += b; const m = /READY (\S+) (\{.*\})/.exec(out); if (m) { clearTimeout(t); BASE = m[1]; IDS = JSON.parse(m[2]); resolve(); } });
    server.stderr.on('data', b => { err += b; });
    server.on('exit', c => { clearTimeout(t); if (!BASE) reject(new Error(`server exited ${c}:\n${err.slice(-2000)}`)); });
  });
}
async function api(method, p, body) {
  const r = await fetch(BASE + p, {method, headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  const text = await r.text(); let json = null; try { json = text ? JSON.parse(text) : null; } catch (e) { json = text; }
  if (!r.ok) { const e = new Error(`${method} ${p} → ${r.status} ${text.slice(0, 300)}`); e.status = r.status; e.body = json; throw e; }
  return json;
}
const GET = p => api('GET', p);
const reset = () => api('POST', '/api/import', SNAPSHOT);
const proj = id => GET(`/api/projects/${id}`);
const phaseRow = async (pid, qid) => (await proj(pid)).phases.find(q => q.id === qid);
const msRow = async (pid, mid) => (await proj(pid)).milestones.find(m => m.id === mid);

/* ---------- small assertions ---------- */
class Fail extends Error {}
function ok(c, msg) { if (!c) throw new Fail(msg); }
function eq(a, b, msg) { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Fail(`${msg}: got ${JSON.stringify(a)}, wanted ${JSON.stringify(b)}`); }
async function until(fn, msg, ms = 6000) {
  const end = Date.now() + ms; let last;
  while (Date.now() < end) { try { last = await fn(); if (last) return last; } catch (e) { last = e; } await new Promise(r => setTimeout(r, 120)); }
  throw new Fail(`${msg}${last instanceof Error ? ' (' + last.message + ')' : ''}`);
}

/* ---------- the browser ---------- */
let browser;
async function openPage({dark = false, allow = [], issues = false, width = 1440} = {}) {
  const ctx = await browser.newContext({viewport: {width, height: 960}, deviceScaleFactor: 1, acceptDownloads: true});
  if (dark) await ctx.addInitScript(() => { try { localStorage.setItem('mm-calm-mode', 'dark'); } catch (e) {} });
  /* ui_server has the Issues feature on, over pretend hosts. A case that is not about
     issues sees the ordinary deployment, which has it off. */
  if (!issues) await ctx.route('**/api/issues/config', r => r.fulfill({json: {enabled: false, repos: []}}));
  const page = await ctx.newPage(), problems = [];
  const allowed = s => allow.some(re => re.test(s));
  page.on('pageerror', e => problems.push('page error: ' + e.message));
  page.on('console', m => { if (m.type() === 'error' && !allowed(m.text())) problems.push('console error: ' + m.text()); });
  page.on('requestfailed', r => { const f = r.failure() ? r.failure().errorText : '';
    /* A read the page abandoned when it navigated is not a failure of the page. */
    if (f.includes('ERR_ABORTED') && r.method() === 'GET') return;
    if (!allowed(r.url())) problems.push(`failed request: ${r.method()} ${r.url()} ${f}`); });
  page.on('response', r => { if (r.status() >= 400 && !allowed(`${r.status()} ${r.url()}`)) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  page.go = async (hash, sel = '#view h1') => { await page.goto(`${BASE}/static/calm/index.html${hash}`); await page.waitForSelector(sel); await page.waitForTimeout(250); };
  page.problems = problems; page.ctx = ctx;
  return page;
}
const textOf = async (page, sel) => (await page.textContent(sel)) || '';
async function pickDay(page, day) {
  for (let i = 0; i < 24; i++) {
    const b = await page.$(`#pk [data-day="${day}"]`); if (b) { await b.click(); return; }
    const first = await page.getAttribute('#pk [data-day]', 'data-day');
    await page.click(`#pk [data-cm="${day < first ? -1 : 1}"]`);
  }
  throw new Fail('day not in the calendar: ' + day);
}
async function why(page, sentence = 'Vendor slipped a week.') {
  await page.waitForSelector('#layer [data-cause]');
  await page.click('#layer [data-cause] >> nth=0');
  await page.fill('#why', sentence);
}
async function undo(page) { await page.click('.toast button'); }
const versions = (ent, id) => GET(`/api/versions/${ent}/${id}`).then(r => r.rows);

/* ---------- the cases ---------- */
const P = () => IDS.projects, Q = () => IDS.phases, D = () => IDS.deliverables, M = () => IDS.milestones;
const cases = [];
const c = (id, name, fn, o = {}) => cases.push({id, name, fn, ...o});

/* ----- project page: writes ----- */
c('P1', 'rename the project in place, then Undo', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('h1.title'); await page.keyboard.press('Control+A'); await page.keyboard.type('Search rebuild'); await page.keyboard.press('Enter');
  await until(async () => (await proj(P().search)).project.name === 'Search rebuild', 'name not saved');
  await undo(page);
  await until(async () => (await proj(P().search)).project.name === 'Search revamp', 'undo did not revert');
});
c('P2', 'set owner from the picker', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pkowner"]'); await page.fill('#pk .ddq', 'jordan'); await page.keyboard.press('Enter');
  await until(async () => (await proj(P().search)).project.owner === 'jordan', 'owner not saved');
});
c('P3', 'set a new track by typing it', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pktrack"]'); await page.fill('#pk .ddq', 'Search / Infra'); await page.keyboard.press('Enter');
  await until(async () => (await proj(P().search)).project.track === 'Search / Infra', 'track not saved');
});
c('P4', 'set tier', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pktier"]'); await page.click('#pk button:has-text("Tier 2")');
  await until(async () => (await proj(P().search)).project.tier === 2, 'tier not saved');
});
c('P5', 'set kind to a new word', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pkkind"]'); await page.fill('#pk .ddq', 'spike'); await page.keyboard.press('Enter');
  await until(async () => (await proj(P().search)).project.kind === 'spike', 'kind not saved');
});
c('P6', 'edit the goal', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-goalbox="earlier"]'); await page.keyboard.press('Control+End'); await page.keyboard.type(' Under a second.');
  await page.click('.crumb');
  await until(async () => (await proj(P().search)).project.goal === 'Teams find a document in one query. Under a second.', 'goal not saved');
});
const goalOf = async id => (await proj(id)).project.goal;
const box = k => `[data-goalbox="${k}"]`;
c('G1', 'the goal is one box per template heading, written back as one goal, and Undo', async page => {
  await api('PUT', '/api/settings', {project_template: '## Goal\nWhy does this exist?\n\n## Objective\nWhat is different after?\n\n## Problem statement\nWhat hurts today?\n'});
  await page.go(`#/project/${P().tokens}`);
  eq(await page.$$eval('.goalbox .gl', els => els.map(e => e.textContent.trim())), ['Goal', 'Objective', 'Problem statement'], 'boxes');
  eq(await page.getAttribute(box('problem-statement'), 'placeholder'), 'What hurts today?', 'hint');
  /* Tabbing from box to box is several saves in a row, none refusing the next. */
  await page.click(box('goal')); await page.keyboard.type('One set of tokens.'); await page.keyboard.press('Tab');
  await page.keyboard.type('Two kits become one.'); await page.keyboard.press('Tab');
  await page.keyboard.type('Every team picks its own grey.\nNobody knows which is right.'); await page.click('.crumb');
  const want = '## Goal\nOne set of tokens.\n\n## Objective\nTwo kits become one.\n\n## Problem statement\nEvery team picks its own grey.\nNobody knows which is right.';
  await until(async () => await goalOf(P().tokens) === want, 'not saved: ' + JSON.stringify(await goalOf(P().tokens)));
  await undo(page); await until(async () => await goalOf(P().tokens) === want.split('\n\n## Problem')[0], 'undo took back more than the last box');
});
c('G2', 'a goal from before the template keeps its words, and moves into a box when somebody says so', async page => {
  await api('PUT', `/api/projects/${P().search}`, {goal: 'Find it in one query.\n\n## Goal\nKept.\n\n## Risks\nThe vendor.'});
  await page.go(`#/project/${P().search}`);
  eq(await page.$$eval('.goalbox textarea', els => els.map(e => [e.dataset.goalbox, e.value])), [['earlier', 'Find it in one query.'], ['goal', 'Kept.'], ['objective', ''], ['success-criteria', ''], ['risks', 'The vendor.']], 'boxes');
  await page.click('[data-act="goalmove"][data-from="earlier"][data-to="goal"]');
  await until(async () => await goalOf(P().search) === '## Goal\nKept.\n\nFind it in one query.\n\n## Risks\nThe vendor.', 'not moved, or something else changed');
});
c('G3', 'a new project starts with an empty goal, not the hints; one already stored with them reads as empty', async page => {
  await page.go('#/plan'); await page.fill('#new-idea', 'Fresh idea'); await page.keyboard.press('Enter');
  const made = await until(async () => (await GET('/api/projects')).find(p => p.name === 'Fresh idea'), 'not made'); eq(made.goal, '', 'stored goal');
  await api('PUT', `/api/projects/${made.id}`, {goal: (await proj(made.id)).settings.project_template});
  await page.go(`#/project/${made.id}`); eq(await page.$$eval('.goalbox textarea', els => els.map(e => e.value)), ['', '', ''], 'hints drawn as answers');
});
c('G4', 'two people in one goal: a box they did not touch is kept, the same box is never written over, and what was typed stays', async (page, extra) => {
  const put = goal => api('PUT', `/api/projects/${P().search}`, {goal});
  await put('## Goal\nOurs.'); await page.go(`#/project/${P().search}`);
  await page.click(box('objective')); await page.keyboard.type('Mine.');
  await put('## Goal\nTheirs.'); await page.waitForTimeout(500); await page.click('.crumb');
  await until(async () => await goalOf(P().search) === '## Goal\nTheirs.\n\n## Objective\nMine.', 'the other box was lost: ' + JSON.stringify(await goalOf(P().search)));
  await page.waitForTimeout(400); await page.click(box('goal')); await page.keyboard.press('Control+A'); await page.keyboard.type('Typed over.');
  await put('## Goal\nTheirs again.\n\n## Objective\nMine.'); await page.waitForTimeout(500); await page.click('.crumb');
  await page.waitForSelector('.gnote'); eq(await goalOf(P().search), '## Goal\nTheirs again.\n\n## Objective\nMine.', 'written over');
  eq(await page.inputValue(box('goal')), 'Typed over.', 'what was typed'); ok(/Theirs again\./.test(await textOf(page, '.gnote')), 'does not show theirs');
  await page.click('[data-act="goalmine"]'); await until(async () => /^## Goal\nTyped over\./.test(await goalOf(P().search)), 'Save mine did nothing'); await page.waitForSelector('.gnote', {state: 'detached'});
});
c('G5', 'refused text stays in its box while other boxes are saved, one per box', async page => {
  const put = goal => api('PUT', `/api/projects/${P().search}`, {goal});
  await put('## Goal\nOurs.\n\n## Objective\nFirst.'); await page.go(`#/project/${P().search}`);
  await page.click(box('goal')); await page.keyboard.press('Control+A'); await page.keyboard.type('My goal.');
  await put('## Goal\nTheirs.\n\n## Objective\nFirst.'); await page.waitForTimeout(500); await page.click('.crumb');
  await page.waitForSelector('.gnote'); await page.waitForTimeout(400);
  await page.click(box('success-criteria')); await page.keyboard.type('Ten seconds.'); await page.click('.crumb');
  await until(async () => /Ten seconds\./.test(await goalOf(P().search)), 'the other box was not saved'); await page.waitForTimeout(400);
  eq(await page.inputValue(box('goal')), 'My goal.', 'refused text after another box was saved'); eq(await page.$$eval('.gnote', x => x.length), 1, 'its note');
  await page.click(box('objective')); await page.keyboard.press('Control+A'); await page.keyboard.type('My objective.');
  await put('## Goal\nTheirs.\n\n## Objective\nSecond.\n\n## Success criteria\nTen seconds.'); await page.waitForTimeout(500); await page.click('.crumb');
  await until(async () => (await page.$$('.gnote')).length === 2, 'a second refusal did not get its own note');
  eq([await page.inputValue(box('goal')), await page.inputValue(box('objective'))], ['My goal.', 'My objective.'], 'both kept');
  await page.click('[data-act="goaltheirs"][data-key="goal"]'); eq(await page.inputValue(box('goal')), 'Theirs.', 'Keep theirs'); eq(await page.inputValue(box('objective')), 'My objective.', 'Keep theirs dropped the other one');
  await page.click('[data-act="goalmine"]'); await until(async () => await goalOf(P().search) === '## Goal\nTheirs.\n\n## Objective\nMy objective.\n\n## Success criteria\nTen seconds.', 'Save mine');
});
c('G6', 'a box the template loses while somebody types in it keeps what they typed', async page => {
  const tpl = second => api('PUT', '/api/settings', {project_template: `## Goal\nWhy?\n\n## ${second}\nWhat changes?\n`});
  await tpl('Objective'); await api('PUT', `/api/projects/${P().search}`, {goal: '## Goal\nOurs.'}); await page.go(`#/project/${P().search}`);
  await page.click(box('objective')); await page.keyboard.type('Half a sentence.');
  await tpl('Outcome'); await page.waitForTimeout(600); await page.click('.crumb');
  await page.waitForSelector('.gnote'); ok(/taken away/.test(await textOf(page, '.gnote')), 'says why');
  eq(await page.inputValue(box('objective')), 'Half a sentence.', 'what was typed'); eq(await goalOf(P().search), '## Goal\nOurs.', 'saved unasked');
  await page.click('[data-act="goalmine"]'); await until(async () => await goalOf(P().search) === '## Goal\nOurs.\n\n## Objective\nHalf a sentence.', 'not saved under its heading');
});
c('G7', 'headings that repeat each keep their own box', async page => {
  await api('PUT', `/api/projects/${P().search}`, {goal: '## Goal\na\n\n## Goal\nb\n\n## Goal 2\nc'}); await page.go(`#/project/${P().search}`);
  const keys = await page.$$eval('.goalbox textarea', els => els.map(e => e.dataset.goalbox)); eq(new Set(keys).size, keys.length, 'two boxes share a key: ' + keys);
  const last = await page.$$eval('.goalbox textarea', els => els.find(e => e.value === 'c').dataset.goalbox);
  await page.click(box(last)); await page.keyboard.press('End'); await page.keyboard.type(' more'); await page.click('.crumb');
  await until(async () => await goalOf(P().search) === '## Goal\na\n\n## Goal\nb\n\n## Goal 2\nc more', 'the wrong box was written');
});
c('P7', 'edit notes', async page => {
  await page.go(`#/project/${P().search}`);
  await page.fill('textarea.notes', 'Ask the vendor about January.'); await page.click('.crumb');
  await until(async () => (await proj(P().search)).project.notes === 'Ask the vendor about January.', 'notes not saved');
});
c('P8', 'velocity override in project settings', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pmenu"]'); await page.click('#layer [data-act="psettings"]');
  await page.fill('#fm input[name="v"]', '12'); await page.click('#fm [type=submit]');
  await until(async () => (await proj(P().search)).project.velocity_override === 12, 'velocity not saved');
});
c('P9', 'promote an idea', async page => {
  await page.go(`#/project/${P().library}`);
  await page.click('[data-act="promote"]');
  await until(async () => (await proj(P().library)).project.stage === 'planned', 'not promoted');
});
c('P10', 'mark finished with what was delivered (needs the amendment 18 backend)', async page => {
  const got = await proj(P().usage);
  ok(got.project.derived_stage === 'ready', `Usage export reads "${got.project.derived_stage}", not "ready": the backend for amendment 18 is not in`);
  await page.go(`#/project/${P().usage}`);
  await page.click('[data-act="finish"]');
  ok(await page.isDisabled('#endok'), 'Finish is enabled with no summary');
  await page.fill('#endnote', 'x'.repeat(84)); eq((await textOf(page, '#endnote-n')).trim(), '84 / 200', 'counter');
  await page.fill('#endnote', 'x'.repeat(185)); ok(await page.$eval('#endnote-n', e => e.classList.contains('near')), 'counter is not red near the limit');
  await page.fill('#endnote', 'Nightly usage export, used by finance for the month close.');
  await page.click('#endok');
  await until(async () => { const p = (await proj(P().usage)).project; return p.stage === 'done' && p.end_kind === 'finished' && p.end_note.startsWith('Nightly'); }, 'not finished');
  await page.waitForSelector('.finban');
  /* The server refuses a finish without a summary, and the page would show it inline. */
  let e = null; try { await api('PUT', `/api/projects/${P().tokens}`, {stage: 'done', end_kind: 'finished'}); } catch (x) { e = x; }
  ok(e && e.status === 422 && e.body && e.body.detail && e.body.detail.code === 'needs_end_note', 'a finish with no summary was not refused with needs_end_note');
});
c('P11', 'close without finishing, with a cause and a sentence (needs the amendment 18 backend)', async page => {
  await page.go(`#/project/${P().tokens}`);
  await page.click('[data-act="pmenu"]'); await page.click('#layer [data-act="closeproj"]');
  await page.click('#layer [data-cause] >> nth=3'); await page.fill('#endnote', 'Priorities moved to the client portal.');
  ok(/\d+ \/ 200/.test(await textOf(page, '#endnote-n')), 'no counter');
  await page.click('#endok');
  await until(async () => { const p = (await proj(P().tokens)).project; return p.stage === 'done' && p.end_kind === 'closed' && p.end_cause && p.end_note; }, 'stored stage/end_kind/end_cause/end_note do not read as closed');
  await page.waitForSelector('.closedban');
}, {allow: [/status of 422/, /^422 /]});
c('P12', 'delete a project', async page => {
  await page.go(`#/project/${P().portal}`);
  await page.click('[data-act="pmenu"]'); await page.click('#layer [data-act="delproj"]');
  await page.fill('#fm input[name="n"]', 'Client portal'); await page.click('#fm [type=submit]');
  await until(async () => { try { await proj(P().portal); return false; } catch (e) { return e.status === 404; } }, 'still there');
}, {allow: [/status of 404/, /^404 /]});
c('P13', 'move the whole project: knock-on, cause, every date written once', async page => {
  const before = await proj(P().search);
  await page.go(`#/project/${P().search}`);
  const start = d(before.project.span_start);
  await page.click('[data-act="pkdates"]'); await pickDay(page, iso(add(start, 14)));
  await page.waitForSelector('#layer [role=dialog]');
  const txt = await textOf(page, '#layer');
  ok(/Design tokens waits on this/.test(txt) && /@?jordan/.test(txt), 'knock-on does not name the blocked project and its owner');
  await why(page);
  await page.click('#mv');
  await until(async () => { const a = await proj(P().search); return a.phases.filter(q => q.status !== 'done' && q.start_date).every(q => { const b = before.phases.find(z => z.id === q.id); return q.start_date === iso(add(d(b.start_date), 14)); }); }, 'open phases did not move 14 days');
  const v = await versions('phase', Q().harness); ok(v.some(r => r.field === 'start_date' && /Vendor slipped/.test(r.reason || '')), 'no reason on the moved phase');
});
c('P14', 'lay out undated phases (asks for a start first)', async page => {
  await page.go(`#/project/${P().library}`);
  await page.click('[data-act="layout"]'); await page.click('#pk [data-cq="today"]');
  await until(async () => (await proj(P().library)).phases.every(q => q.start_date), 'phases not laid out');
});
c('P15', 'reset the first promise inside the slip history', async page => {
  await api('PUT', `/api/phases/${Q().harness}`, {start_date: iso(add(d((await phaseRow(P().search, Q().harness)).start_date), 7)), reason: 'Moved for the sweep.'});
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="slips"]'); await page.click('[data-act="rebaseline"]');
  await why(page, 'Replan agreed at the review.'); await page.click('#endok');
  await until(async () => (await versions('project', P().search)).some(r => r.field === 'baseline'), 'no baseline row');
  const q = await phaseRow(P().search, Q().harness); eq(q.baseline_start, q.start_date, 'baseline start');
});
c('P16', 'add a phase', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="addphase"]'); await page.fill('#fm input[name="name"]', 'QA pass'); await page.click('#fm [type=submit]');
  await until(async () => (await proj(P().search)).phases.some(q => q.name === 'QA pass'), 'phase not added');
});
c('NAV', 'projects are listed in the sidebar on every page; a click opens one, no second panel', async page => {
  for (const h of ['#/home', '#/plan']) {
    await page.go(h);
    const names = await page.$$eval('#side .plist .pli span:first-of-type', s => s.map(x => x.textContent));
    ok(names.includes('Search revamp') && names.includes('Query library'), `${h}: sidebar lists ${JSON.stringify(names)}`);
  }
  await page.click('#side .plist a.pli[href="#/project/' + P().search + '"]');
  await page.waitForFunction(id => location.hash === '#/project/' + id, P().search);
  await until(async () => /Search revamp/.test(await textOf(page, '#view h1')), 'the project did not open');
  ok(!(await page.$('#view .plist')), 'the project page still draws its own list');
  ok(await page.$('#side .plist a.pli[aria-current]'), 'the open project is not marked in the sidebar');
});
c('ARCH', 'a project ended over two weeks ago is in Archive by itself; one ended today is under Completed', async page => {
  await page.go('#/home');
  const shown = async () => page.$$eval('#side .plist .pli span:first-of-type', s => s.map(x => x.textContent));
  let names = await shown();
  ok(names.includes('Billing cleanup'), 'ended today is not listed: ' + JSON.stringify(names));
  ok(!names.includes('Legacy importer'), 'ended a month ago is not archived');
  await page.click('#side .plist [data-act="arch"]');
  names = await shown();
  ok(names.includes('Legacy importer'), 'Archive does not open to show it');
  await page.click('#side .plist a.pli[href="#/project/' + P().old + '"]');
  await until(async () => /Legacy importer/.test(await textOf(page, '#view h1')), 'an archived project does not open');
  ok(await page.$('#side .plist a.pli[aria-current][href="#/project/' + P().old + '"]'), 'Archive closed on the project it holds');
});
c('NOTES', 'notes sit in a panel on the right, in view without scrolling, and still save', async page => {
  await page.go(`#/project/${P().search}`);
  const box = await page.$('aside.pnotes textarea[data-pnotes]');
  ok(box, 'Notes are not in the right-hand panel');
  const r = await box.boundingBox(), vw = await page.evaluate(() => innerWidth), vh = await page.evaluate(() => innerHeight);
  ok(r.x > vw / 2 && r.y < vh && r.y + 40 < vh, 'notes are not in view on the right: ' + JSON.stringify(r));
  ok(!(await page.$('.page textarea[data-pnotes]')), 'a second notes box is still in the page');
  await box.fill('Staging cluster is shared with Support.'); await page.keyboard.press('Tab');
  await until(async () => (await proj(P().search)).project.notes === 'Staging cluster is shared with Support.', 'notes not saved');
});
c('P17', 'rename a phase, change points and weeks', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().harness}"]`);
  await page.fill(`[data-pf="name"][data-q="${Q().harness}"]`, 'Relevance lab'); await page.keyboard.press('Tab');
  await page.fill(`[data-pf="effort_points"][data-q="${Q().harness}"]`, '21'); await page.keyboard.press('Tab');
  await until(async () => { const q = await phaseRow(P().search, Q().harness); return q.name === 'Relevance lab' && q.effort_points === 21; }, 'name/points not saved');
  /* Weeks on an idea: no dialog. */
  await page.go(`#/project/${P().library}`);
  const lib = (await proj(P().library)).phases[0];
  await page.click(`[data-tw="${lib.id}"]`); await page.fill(`[data-pf="duration_weeks"][data-q="${lib.id}"]`, '5'); await page.keyboard.press('Tab');
  await until(async () => (await phaseRow(P().library, lib.id)).duration_weeks === 5, 'weeks not saved');
});
c('P18', 'phase start: knock-on listed, Put it back writes nothing, Move writes date and reason', async page => {
  const q0 = await phaseRow(P().search, Q().index);
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`); await page.click(`[data-act="pkphstart"][data-q="${Q().index}"]`);
  await pickDay(page, iso(add(d(q0.start_date), 28)));
  await page.waitForSelector('#mv');
  const txt = await textOf(page, '#layer');
  ok(/Relevance harness starts/.test(txt), 'knock-on misses the overlapping phase');
  ok(/Beta to 10 teams is due/.test(txt), 'knock-on misses the checkpoint');
  ok(/Design tokens waits on this/.test(txt), 'knock-on misses the blocked project');
  ok(/\+28 d\s*since first promised/.test(txt), 'since-first-promised is not +28');
  await page.click('[data-k="putback"]');
  await page.waitForTimeout(500);
  eq((await phaseRow(P().search, Q().index)).start_date, q0.start_date, 'Put it back wrote something');
  await page.click(`[data-act="pkphstart"][data-q="${Q().index}"]`); await pickDay(page, iso(add(d(q0.start_date), 7)));
  ok(await page.isDisabled('#mv'), 'Move enabled before a cause and a sentence');
  await why(page); await page.click('#mv');
  await until(async () => (await phaseRow(P().search, Q().index)).start_date === iso(add(d(q0.start_date), 7)), 'start not moved');
  ok((await versions('phase', Q().index)).some(r => r.field === 'start_date' && /Vendor slipped/.test(r.reason || '')), 'reason not recorded');
  /* An idea's phase moves with no dialog. */
  const lib = (await proj(P().library)).phases[0];
  await page.go(`#/project/${P().library}`);
  await page.click(`[data-tw="${lib.id}"]`); await page.click(`[data-act="pkphstart"][data-q="${lib.id}"]`); await page.click('#pk [data-cq="today"]');
  await until(async () => (await phaseRow(P().library, lib.id)).start_date === iso(TODAY), 'idea phase date not written');
  ok(!(await page.$('#mv')), 'an idea asked why');
});
c('P19', 'phase status', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().harness}"]`); await page.click(`[data-act="pkphst"][data-q="${Q().harness}"]`);
  await page.click('#pk button:has-text("In progress")');
  await until(async () => (await phaseRow(P().search, Q().harness)).status === 'in_progress', 'status not saved');
});
c('P20+H3', 'clear a challenge; Home loses its row', async page => {
  await page.go('#/home');
  ok(/challenge/.test(await textOf(page, '#attn')), 'Home has no challenge row');
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`); await page.fill(`[data-pf="challenge"][data-q="${Q().index}"]`, ''); await page.keyboard.press('Tab');
  await until(async () => (await phaseRow(P().search, Q().index)).challenge === '', 'challenge not cleared');
  await page.go('#/home');
  ok(!/challenge/.test(await textOf(page, '#attn')), 'challenge row still on Home');
});
c('P21', 'reorder phases with Alt+Up, and checkpoints by dragging the handle', async page => {
  await page.go(`#/project/${P().search}`);
  await page.focus(`[data-drag="phase:${Q().harness}"]`); await page.keyboard.press('Alt+ArrowUp');
  await until(async () => { const a = await proj(P().search); const h = a.phases.find(q => q.id === Q().harness), i = a.phases.find(q => q.id === Q().index); return h.sort_order < i.sort_order; }, 'phase not moved up');
  await page.waitForSelector(`[data-row="milestone:${M().relevance}"]`);
  await page.hover(`[data-row="milestone:${M().relevance}"]`);
  const h = await page.$(`[data-drag="milestone:${M().relevance}"]`), hb = await h.boundingBox();
  const tb = await (await page.$(`[data-row="milestone:${M().beta}"]`)).boundingBox();
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
  await page.mouse.move(hb.x + hb.width / 2, tb.y + 4, {steps: 8}); await page.mouse.up();
  await until(async () => { const a = await proj(P().search); const r = a.milestones.find(m => m.id === M().relevance), b = a.milestones.find(m => m.id === M().beta); return r.sort_order < b.sort_order; }, 'checkpoint not dragged up');
});
c('P22', 'remove a phase', async page => {
  await page.go(`#/project/${P().search}`);
  await page.hover(`[data-row="phase:${Q().harness}"]`); await page.click(`[data-act="rmphase"][data-q="${Q().harness}"]`); await page.click('#fm [type=submit]');
  await until(async () => !(await proj(P().search)).phases.some(q => q.id === Q().harness), 'phase still there');
});
c('P23', 'deliverables: add, rename, tick, remove with Undo', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`); await page.click(`[data-act="adddl"][data-q="${Q().index}"]`);
  await page.fill('#new-dl', 'Cutover plan'); await page.keyboard.press('Enter');
  await until(async () => (await phaseRow(P().search, Q().index)).deliverables.some(z => z.name === 'Cutover plan'), 'not added');
  ok(await page.$eval('#new-dl', e => e === document.activeElement), 'focus left the new-deliverable box');
  await page.keyboard.press('Escape');
  await page.fill(`[data-dlname="${D().backfill}"]`, 'Backfill job v2'); await page.keyboard.press('Tab');
  await page.check(`[data-dl="${D().backfill}"]`);
  await until(async () => { const z = (await phaseRow(P().search, Q().index)).deliverables.find(x => x.id === D().backfill); return z.name === 'Backfill job v2' && z.done; }, 'rename/tick not saved');
  await page.hover(`[data-row="deliverable:${D().reindex}"]`); await page.click(`[data-act="rmdl"][data-d="${D().reindex}"]`);
  await until(async () => !(await page.$(`[data-row="deliverable:${D().reindex}"]`)), 'still drawn');
  await undo(page); await page.waitForSelector(`[data-row="deliverable:${D().reindex}"]`);
  ok((await phaseRow(P().search, Q().index)).deliverables.some(z => z.id === D().reindex && z.done), 'Undo did not keep the same row');
});
c('P23FAST', 'deliverables typed one after another, faster than each is saved: none loses a letter', async page => {
  await page.route('**/api/phases/*/deliverables', async r => { await new Promise(ok => setTimeout(ok, 300)); await r.continue(); });
  await page.go(`#/project/${P().search}?phase=${Q().index}`); await page.click(`[data-act="adddl"][data-q="${Q().index}"]`);
  await page.fill('#new-dl', 'First'); await page.keyboard.press('Enter'); await page.keyboard.type('Sec'); await page.waitForSelector('.dlname[value="First"]'); await page.waitForTimeout(200);
  await page.keyboard.type('ond'); eq(await page.inputValue('#new-dl'), 'Second', 'letters lost'); await page.keyboard.press('Enter');
  await until(async () => (await phaseRow(P().search, Q().index)).deliverables.some(z => z.name === 'Second'), 'the second was not added');
});
c('GONE', 'a removal nobody undoes happens, after the wait and on leaving the page; an undone one keeps its number', async (page, extra) => {
  const has = async () => (await phaseRow(P().search, Q().index)).deliverables.some(z => z.id === D().backfill), rm = async p => { await p.go(`#/project/${P().search}?phase=${Q().index}`); await p.hover(`[data-row="deliverable:${D().backfill}"]`); await p.click(`[data-act="rmdl"][data-d="${D().backfill}"]`); };
  await rm(page); await undo(page); await page.waitForTimeout(300);
  ok((await spPage(IDS.sprint)).rows.some(r => r.ref === D().backfill) && !(await spPage(IDS.sprint)).groups.groups.some(g => g.missing), 'the sprint row lost its link');
  await rm(page); ok(await has(), 'sent before Undo was over'); await until(async () => !(await has()), 'never sent', 12000);
  await reset(); const other = await extra(); await rm(other); await other.goto('about:blank'); await until(async () => !(await has()), 'leaving the page forgot the removal');
});
c('P24', 'reorder deliverables with Alt+Down', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`); await page.focus(`[data-drag="deliverable:${D().backfill}"]`); await page.keyboard.press('Alt+ArrowDown');
  await until(async () => { const dl = (await phaseRow(P().search, Q().index)).deliverables; return dl.find(z => z.id === D().backfill).sort_order > dl.find(z => z.id === D().reindex).sort_order; }, 'not reordered');
});
c('P25', 'add a checkpoint', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="addms"]'); await page.fill('#fm input[name="name"]', 'General availability'); await page.click('#fm [type=submit]');
  await until(async () => (await proj(P().search)).milestones.some(m => m.name === 'General availability' && m.target_date), 'checkpoint not added with a date');
});
c('P26', 'checkpoint date: committed asks why, once', async page => {
  const m0 = await msRow(P().search, M().relevance);
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-act="msopen"][data-m="${M().relevance}"]`); await page.click(`[data-act="pkmsdate"][data-m="${M().relevance}"]`);
  await pickDay(page, iso(add(d(m0.target_date), 7))); await why(page); await page.click('#mv');
  await until(async () => (await msRow(P().search, M().relevance)).target_date === iso(add(d(m0.target_date), 7)), 'target not moved');
  ok((await versions('milestone', M().relevance)).some(r => r.field === 'target_date' && r.reason), 'no reason');
});
c('P27', 'reach a checkpoint, then undo it on the row', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-act="reach"][data-m="${M().relevance}"]`);
  await until(async () => (await msRow(P().search, M().relevance)).achieved, 'not reached');
  await page.waitForSelector(`[data-act="reach"][data-m="${M().relevance}"]:has-text("Undo")`);
  await page.click(`[data-act="reach"][data-m="${M().relevance}"]`);
  await until(async () => !(await msRow(P().search, M().relevance)).achieved, 'not undone');
});
c('P28', 'remove a checkpoint, Undo brings it back', async page => {
  await page.go(`#/project/${P().search}`);
  await page.hover(`[data-row="milestone:${M().relevance}"]`); await page.click(`[data-act="rmms"][data-m="${M().relevance}"]`);
  await until(async () => !(await page.$(`[data-row="milestone:${M().relevance}"]`)), 'still drawn');
  await undo(page); await page.waitForSelector(`[data-row="milestone:${M().relevance}"]`);
  ok((await proj(P().search)).milestones.some(m => m.id === M().relevance), 'Undo did not keep the same row');
});
c('P29', 'link: waits on', async page => {
  await page.go(`#/project/${P().portal}`);
  await page.click('[data-act="link"]'); await page.click('#layer button:has-text("Waits on Usage export")');
  await until(async () => (await proj(P().portal)).dependencies.some(x => x.predecessor_project_id === P().usage), 'not linked');
});
c('P30', 'unlink with Undo', async page => {
  await page.go(`#/project/${P().tokens}`);
  await page.hover('.lchip'); await page.click('[data-act="unlink"]');
  await until(async () => !(await proj(P().tokens)).dependencies.length, 'not unlinked');
  await undo(page);
  await until(async () => (await proj(P().tokens)).dependencies.length === 1, 'Undo did not relink');
});
c('P31', 'who changed this: the hover tip names the change', async page => {
  await api('PUT', `/api/projects/${P().search}`, {owner: 'sam'});
  await page.go(`#/project/${P().search}`);
  await page.waitForSelector('[data-act="pkowner"][data-blame="1"]');
  await page.hover('[data-act="pkowner"]'); await page.waitForSelector('#tipx:not([hidden])');
  const t = await textOf(page, '#tipx'); ok(/changed this/.test(t) && /avery → sam/.test(t), 'tip reads: ' + t);
  ok(!(await page.$('h1.title[data-blame="1"]')), 'an unchanged field has a tip');
});
c('P32', 'slip history lists the move with its reason', async page => {
  const q = await phaseRow(P().search, Q().harness);
  await api('PUT', `/api/phases/${Q().harness}`, {start_date: iso(add(d(q.start_date), 7)), reason: 'Golden set not labelled yet.'});
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="slips"]');
  ok(/Golden set not labelled yet/.test(await textOf(page, '#layer')), 'reason not in the history');
});
c('P33', 'clean for screenshot', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click('[data-act="pmenu"]'); await page.click('#layer [data-act="shot"]');
  ok(!(await page.$('[data-act="addpc"]')) && await page.$('.shotexit'), 'tools still shown');
  await page.click('.shotexit'); await page.waitForSelector('[data-act="addpc"]');
});
c('NOTEAT', '@ in Notes: pick a name with the keyboard or the mouse, drawn as a chip, saved as plain text', async page => {
  const note = async () => (await proj(P().search)).project.notes, box = 'aside.pnotes textarea.notes';
  const chips = () => page.$$eval('.nmirror mark', ms => ms.map(m => m.textContent));
  await page.go(`#/project/${P().search}`, box);
  await page.fill(box, ''); await page.click(box); await page.keyboard.type('Ask @jo');
  await page.waitForSelector('#mention'); eq(await page.$$eval('#mention button', bs => bs.length), 1, 'hits for @jo');
  await page.keyboard.press('Enter'); ok(!(await page.$('#mention')), 'the list stayed open');
  await page.keyboard.type('or @'); await page.waitForSelector('#mention');
  const b = await page.$eval('#mention', e => e.getBoundingClientRect().toJSON()), vw = await page.evaluate(() => innerWidth); ok(b.left >= 0 && b.right <= vw, 'the list runs off the screen');
  await page.click('#mention button:has-text("sam")'); await page.keyboard.type('first; mail x@sam.io, not @nobody');
  eq(await page.inputValue(box), 'Ask @jordan or @sam first; mail x@sam.io, not @nobody', 'text');
  eq(await chips(), ['@jordan', '@sam'], 'only people in the directory, and no address, get a chip');
  await page.click('.crumb'); await until(async () => await note() === 'Ask @jordan or @sam first; mail x@sam.io, not @nobody', 'not saved as typed');
  /* Escape shuts the list and keeps the edit; a name picked last still saves. */
  await page.click(box); await page.keyboard.press('Control+End'); await page.keyboard.type(' @ri'); await page.waitForSelector('#mention');
  await page.keyboard.press('Escape'); ok(!(await page.$('#mention')) && /@ri$/.test(await page.inputValue(box)), 'Escape lost the edit');
  await page.keyboard.type('l'); await page.waitForSelector('#mention'); await page.keyboard.press('Tab');
  await page.click('.crumb'); await until(async () => /@riley\s*$/.test(await note()), 'a pick as the last act was not saved');
  await page.reload(); await page.waitForSelector('.nmirror mark'); eq(await chips(), ['@jordan', '@sam', '@riley'], 'chips after a reload');
  /* The copy wraps as the box does, or the chips drift off their names. */
  await page.fill(box, 'A long line that has to wrap in the panel, more than once, before it gets to @avery at the end. '.repeat(12)); await page.waitForTimeout(100);
  const fit = await page.evaluate(() => { const t = document.querySelector('textarea.notes'), m = document.querySelector('.nmirror'); return [t.scrollHeight - m.scrollHeight, t.clientWidth - m.clientWidth]; });
  eq(fit, [0, 0], 'the copy behind the box does not match it');
});
c('P34', 'no blank: page edits leave descriptions, notes and baselines alone', async page => {
  const before = await proj(P().search);
  await page.go(`#/project/${P().search}`);
  await page.click('h1.title'); await page.keyboard.press('End'); await page.keyboard.type('!'); await page.keyboard.press('Enter');
  await page.click(`[data-tw="${Q().index}"]`); await page.fill(`[data-pf="name"][data-q="${Q().index}"]`, 'Index rebuild 2'); await page.keyboard.press('Tab');
  await page.check(`[data-dl="${D().backfill}"]`);
  await page.click(`[data-act="reach"][data-m="${M().beta}"]`);
  await until(async () => { const a = await proj(P().search); return a.project.name.endsWith('!') && a.phases.find(q => q.id === Q().index).name === 'Index rebuild 2' && a.milestones.find(m => m.id === M().beta).achieved; }, 'edits not saved');
  const a = await proj(P().search);
  eq(a.project.description, before.project.description, 'project description');
  eq(a.project.notes, before.project.notes, 'project notes');
  const qa = a.phases.find(q => q.id === Q().index), qb = before.phases.find(q => q.id === Q().index);
  eq(qa.description, qb.description, 'phase description'); eq([qa.baseline_start, qa.baseline_end], [qb.baseline_start, qb.baseline_end], 'phase baseline');
  eq(a.milestones.find(m => m.id === M().beta).baseline_target, before.milestones.find(m => m.id === M().beta).baseline_target, 'checkpoint baseline');
});

/* ----- the coordinator's case: a live refresh never eats a field being typed in ----- */
c('FOCUS', 'type in several fields quickly, with live refreshes landing, and every one saves', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`);
  await page.click('h1.title'); await page.keyboard.press('End'); await page.keyboard.type(' A');
  await page.click('[data-goalbox="earlier"]'); await page.keyboard.press('Control+End'); await page.keyboard.type(' B');
  await api('PUT', `/api/projects/${P().tokens}`, {notes: 'poke 1'});           // somebody else's write: a live refresh
  await page.click('textarea.notes'); await page.keyboard.press('Control+End'); await page.keyboard.type(' C');
  await page.click(`[data-pf="name"][data-q="${Q().index}"]`); await page.keyboard.press('End'); await page.keyboard.type(' D');
  await api('PUT', `/api/projects/${P().tokens}`, {notes: 'poke 2'});
  await page.waitForTimeout(300);                                                 // the refresh resolves while typing
  await page.keyboard.type('E');
  await page.click(`[data-pf="challenge"][data-q="${Q().index}"]`); await page.keyboard.press('End'); await page.keyboard.type(' F');
  await page.click(`[data-pf="effort_points"][data-q="${Q().index}"]`); await page.keyboard.press('Control+A'); await page.keyboard.type('34');
  await page.click(`[data-dlname="${D().backfill}"]`); await page.keyboard.press('End'); await page.keyboard.type(' G');
  await page.click('.crumb');
  await until(async () => { const a = await proj(P().search), q = a.phases.find(x => x.id === Q().index), z = q.deliverables.find(x => x.id === D().backfill);
    return a.project.name === 'Search revamp A' && a.project.goal === 'Teams find a document in one query. B' && a.project.notes === 'Vendor connector ships in January. C'
      && q.name === 'Index rebuild DE' && q.challenge === 'Vendor API not released F' && q.effort_points === 34 && z.name === 'Backfill job G'; },
    'not every field saved', 8000).catch(async e => { const a = await proj(P().search), q = a.phases.find(x => x.id === Q().index);
    throw new Fail(`${e.message}: name=${a.project.name} | goal=${a.project.goal} | notes=${a.project.notes} | phase=${q.name} | challenge=${q.challenge} | pts=${q.effort_points} | dl=${q.deliverables.find(x => x.id === D().backfill).name}`); });
  /* And the page shows what was typed after the refreshes settle. */
  await page.waitForTimeout(600);
  ok((await textOf(page, 'h1.title')).trim() === 'Search revamp A', 'the title on the page reverted');
});

/* ----- two people ----- */
c('TWO', 'two people in one field: the second gets a 409 naming it, nothing overwritten', async (pageA, extra) => {
  const pageB = await extra({allow: [/status of 409/, /^409 /]});
  await pageA.go(`#/project/${P().search}`); await pageB.go(`#/project/${P().search}`);
  await pageB.click('textarea.notes');
  /* A's page holds the box shut while B is in it (LV1). The hold is not what
     guards the write, so A's lands the way one from outside the page would. */
  await api('PUT', `/api/projects/${P().search}`, {notes: 'A wrote this.'});
  await pageB.waitForTimeout(400);
  await pageB.keyboard.press('Control+End'); await pageB.keyboard.type(' and B wrote this.'); await pageB.click('.crumb');
  await pageB.waitForSelector('#layer [role=dialog]:has-text("Somebody else changed this first")');
  ok(/Notes/.test(await textOf(pageB, '#layer')), 'the 409 dialog does not name Notes');
  eq((await proj(P().search)).project.notes, 'A wrote this.', 'B overwrote A');
});

c('TWODATE', 'two people, one date: the second is refused, and so is an Undo over somebody else', async (page, extra) => {
  const stale = await extra({allow: [/status of 409/, /^409 /]}), start = async () => (await phaseRow(P().search, Q().harness)).start_date, was = await start();
  const byB = iso(add(d(was), 21)), theirs = v => api('PUT', `/api/phases/${Q().harness}`, {start_date: v, reason: 'B moved it.'});
  await stale.go(`#/project/${P().search}?phase=${Q().harness}`); await stale.click(`[data-act="pkphstart"][data-q="${Q().harness}"]`); await stale.waitForSelector('.cal');
  await theirs(byB); await stale.waitForTimeout(400);
  await pickDay(stale, iso(add(d(was), 7))); await why(stale); await stale.click('#mv');
  await stale.waitForSelector('#layer [role=dialog]:has-text("Somebody else changed this first")'); eq(await start(), byB, 'the first write was overwritten');
  await stale.click('#layer .btn');
  /* An Undo is a write like any other. */
  const own = async () => (await proj(P().search)).project.tier, t0 = await own();
  await stale.click('[data-act="pktier"]'); await stale.click('#pk .ddl button:has-text("Tier 3")'); await until(async () => await own() === 3, 'tier not saved');
  await api('PUT', `/api/projects/${P().search}`, {tier: 2}); await stale.click('.toast button');
  await stale.waitForSelector('#layer [role=dialog]:has-text("Somebody else changed this first")'); eq(await own(), 2, `Undo wrote ${t0} over somebody else's tier`);
});
c('REOPEN', 'opening a finished project again can be undone, words and all', async page => {
  const end = async () => { const p = (await proj(P().recent)).project; return [p.stage, p.end_kind, p.end_note]; }, was = await end(); eq(was[0], 'done', 'seed');
  await page.go(`#/project/${P().recent}`); await page.click('[data-act="pmenu"]'); await page.click('[data-act="reopen"]');
  await until(async () => (await end())[0] === 'active', 'not opened');
  if (was[1]) { await undo(page); await until(async () => JSON.stringify(await end()) === JSON.stringify(was), 'Undo lost how it ended'); }
  else ok(!(await page.$('.toast button')), 'offers an Undo that can only fail');
});

/* ----- Plan ----- */
c('L1', 'timeline: window and stepping', async page => {
  await page.go('#/plan');
  ok(await page.$(`[data-bar="${P().search}:${Q().index}"]`), 'Index rebuild bar missing');
  await page.click('[data-win="half"]'); ok(/^H[12] \d{4}/.test((await textOf(page, '.per b')).trim()), 'not a half-year');
  const a = await textOf(page, '.per b'); await page.click('[data-act="rmnext"]'); ok(a !== await textOf(page, '.per b'), '› did not step');
  await page.click('[data-act="rmtoday"]'); eq(await textOf(page, '.per b'), a, 'Today did not come back');
  ok(/win=half/.test(await page.evaluate(() => location.hash)), 'window not in the link');
});
c('L2', 'drag a timeline bar a week: committed asks why', async page => {
  const q0 = await phaseRow(P().search, Q().harness);
  await page.go('#/plan');
  /* The bar may fall in the next quarter by today's date. */
  let off = 0; const sel = `[data-bar="${P().search}:${Q().harness}"]`; if (!(await page.$(sel))) { await page.click('[data-act="rmnext"]'); await page.waitForSelector(sel); off = 1; }
  const bar = await page.$(sel), bb = await bar.boundingBox();
  const wk = await page.evaluate(off => { const r = document.querySelector('.rm-body').getBoundingClientRect(); const t = new Date(), q = Math.floor(t.getMonth() / 3) + off; const s = new Date(t.getFullYear(), q * 3, 1), e = new Date(t.getFullYear(), q * 3 + 3, 1); return r.width / Math.round((e - s) / 864e5) * 7; }, off);
  await page.mouse.move(bb.x + 10, bb.y + bb.height / 2); await page.mouse.down(); await page.mouse.move(bb.x + 10 - wk, bb.y + bb.height / 2, {steps: 6}); await page.mouse.up();
  await why(page); await page.click('#mv');
  await until(async () => (await phaseRow(P().search, Q().harness)).start_date === iso(add(d(q0.start_date), -7)), 'bar move not written');
  /* The keyboard does the same. */
  await page.focus(`[data-bar="${P().search}:${Q().harness}"]`); await page.keyboard.press('ArrowRight');
  await page.waitForSelector('#mv'); await page.click('[data-k="putback"]');
});
/* The filters fold behind one button; open it once, then the chips are there. */
const openFilters = async page => { if (!(await page.$('#fpanel'))) { await page.click('[data-act="ffold"]'); await page.waitForSelector('#fpanel'); } };
const shownLanes = page => page.$$eval('.rm-lane .pnm b', els => els.map(e => e.textContent));
c('L3', 'track and status chips change rows and counts; Clear all restores', async page => {
  await page.go('#/plan');
  // Usage export reads ready (amendment 18): shown by default, so somebody finishes it.
  eq((await shownLanes(page)).sort(), ['Design tokens', 'Search revamp', 'Usage export'], 'default rows');
  ok(!(await page.$('#fpanel')), 'the filters are open before anybody asked');
  await openFilters(page);
  await page.click('[data-fc="track|Developer experience"]');
  eq(await shownLanes(page), ['Design tokens'], 'track filter');
  ok(/1/.test(await textOf(page, '[data-fc="status|active"] .c')) && /0/.test(await textOf(page, '[data-fc="status|overdue"] .c')), 'status counts did not follow the track');
  await page.click('[data-fc="track|Developer experience"]'); await page.click('[data-fc="status|ready"]');
  ok(!(await shownLanes(page)).includes('Usage export'), 'Ready chip off did not hide Usage export');
  /* Shut, what is on still shows, and each can be taken off on its own. */
  await page.click('[data-act="ffold"]'); ok(!(await page.$('#fpanel')), 'the panel did not shut');
  ok(/Dated, Active, Overdue/.test(await textOf(page, '.fsum')), 'the shut bar does not say what is filtered');
  await page.click('[data-act="fclear"]');
  eq((await shownLanes(page)).sort(), ['Design tokens', 'Search revamp', 'Usage export'], 'Clear all');
});
c('L4', 'more filters: tier, kind with counts', async page => {
  await page.go('#/plan');
  await openFilters(page); await page.click('[data-fc="tier|1"]');
  eq(await shownLanes(page), ['Search revamp'], 'tier 1');
  ok(await page.$('[data-fc="kind|feature"] .c'), 'kind has no count');
});
c('L5', 'person: owns and works on, marked apart, nothing saved', async page => {
  await page.go('#/plan');
  await openFilters(page); await page.click('[data-act="fperson"]'); await page.fill('#pk .ddq', 'jordan'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => /person=jordan/.test(location.hash));
  await page.waitForSelector('.rm-lane .pm');
  const marks = await page.$$eval('.rm-lane', ls => ls.map(l => [l.querySelector('.pnm b').textContent, l.querySelector('.pm') ? l.querySelector('.pm').className : '']));
  const m = Object.fromEntries(marks);
  ok(/own/.test(m['Design tokens'] || ''), 'jordan does not own Design tokens on the page');
  ok(/work/.test(m['Search revamp'] || ''), 'jordan has no "works on" mark on Search revamp');
  eq(await page.evaluate(() => Object.keys(localStorage).filter(k => /person|filter/i.test(k))), [], 'a person preference was stored');
});
c('L6', 'the filter is in the link, and the link restores it', async page => {
  await page.go('#/plan');
  await openFilters(page); await page.click('[data-fc="track|Source expansion"]'); await page.click('[data-pm="board"]');
  const h = await page.evaluate(() => location.hash);
  ok(/track=Source%20expansion/.test(h) && /view=board/.test(h), 'hash: ' + h);
  const p2 = await openPage(); try {
    await p2.go(h, '.board');
    ok(/Source expansion/.test(await textOf(p2, '.fsum')), 'the shut bar does not name the filter');
    await openFilters(p2); ok(await p2.$eval('[data-fc="track|Source expansion"]', e => e.getAttribute('aria-pressed') === 'true'), 'link did not restore the chip');
    eq(p2.problems, [], 'second page problems');
  } finally { await p2.ctx.close(); }
});
c('L7', 'board: drag a checkpoint to the next quarter', async page => {
  const m0 = await msRow(P().search, M().relevance);
  await page.go('#/plan?view=board', '.board');
  const src = `[data-card="${M().relevance}"]`, col = await page.$eval(src, e => e.closest('[data-col]').nextElementSibling.dataset.col);
  await page.dragAndDrop(src, `[data-col="${col}"]`);
  await why(page); await page.click('#mv');
  await until(async () => { const t = (await msRow(P().search, M().relevance)).target_date; return t > m0.target_date && t.slice(0, 4) + '-Q' + (Math.floor((+t.slice(5, 7) - 1) / 3) + 1) === col; }, 'target not in the next quarter');
});
c('L8', 'quarter goals: tick, remove, add', async page => {
  await page.go('#/plan?view=board', '.board');
  const per = IDS.quarter;
  await page.check(`[data-goaltick="${per}"]`);
  await until(async () => (((await GET('/api/quarter-goals'))[per]) || {}).achieved, 'not ticked');
  await page.hover(`.qgoals:has([data-period="${per}"]) .dlrow`); await page.click(`[data-act="goalrm"][data-period="${per}"]`);
  await until(async () => !(((await GET('/api/quarter-goals'))[per]) || {}).goal, 'not removed');
  const next = await page.$eval('[data-goal]', e => e.dataset.goal);
  await page.fill(`[data-goal="${next}"]`, 'Tokens shipped'); await page.keyboard.press('Enter');
  await until(async () => (((await GET('/api/quarter-goals'))[next]) || {}).goal === 'Tokens shipped', 'not added');
});
c('L9', 'map draws the projects the filters allow', async page => {
  await page.go('#/plan?view=map', '#map .node');
  const n = await page.$$eval('#map .node', ns => ns.length);
  ok(n >= 3, 'map nodes: ' + n);
});
c('L10', 'tracks: insert a level above, then remove it, with the preview count', async page => {
  await page.go('#/plan');
  await page.click('[data-act="settings"]');
  await page.click('[data-tedit="insert"][data-tv="Data"]'); await page.fill('#tname', 'Platform');
  ok(/2 projects move under “Platform”/.test(await textOf(page, '#tnote')), 'preview: ' + await textOf(page, '#tnote'));
  await page.click('#tgo');
  await until(async () => (await GET('/api/projects')).filter(p => p.track === 'Platform / Data').length === 2, 'not inserted');
  await page.click('[data-tedit="remove"][data-tv="Platform"]');
  ok(/2 projects rise a level/.test(await textOf(page, '#tnote')), 'remove preview');
  await page.click('#tgo');
  await until(async () => (await GET('/api/projects')).filter(p => p.track === 'Data').length === 2, 'not removed');
});
c('L11', 'new project and new idea', async page => {
  await page.go('#/plan');
  await page.fill('#new-idea', 'Offline mode'); await page.keyboard.press('Enter');
  await until(async () => (await GET('/api/projects')).some(p => p.name === 'Offline mode' && p.stage === 'idea'), 'idea not added');
  await page.click('[data-act="newproj"]'); await page.fill('#fm input[name="name"]', 'Audit log export'); await page.click('#fm [type=submit]');
  await page.waitForFunction(() => /#\/project\/\d+/.test(location.hash));
  await until(async () => (await GET('/api/projects')).some(p => p.name === 'Audit log export'), 'project not added');
});
c('L12', 'search with Ctrl+K', async page => {
  await page.go('#/home');
  await page.keyboard.press('Control+K'); await page.fill('#q', 'Index reb');
  await page.waitForSelector('#res li[data-i]'); await page.keyboard.press('Enter');
  await page.waitForFunction(id => location.hash.startsWith(`#/project/${id}`), P().search);
});
c('L13', 'rule warnings on the project', async page => {
  const w = (await proj(P().search)).warnings.length;
  await page.go(`#/project/${P().search}`);
  ok(new RegExp(`${w} things? to look at`).test(await textOf(page, '.attn summary')), 'warning count');
});

/* ----- Home ----- */
c('H1', 'late rows with owner and days', async page => {
  await page.go('#/home');
  const t = await textOf(page, '#attn');
  ok(/Index rebuild/.test(t) && /@avery/.test(t) && /\d+ d late/.test(t), 'late row: ' + t.slice(0, 200));
});
c('H2', 'keeps slipping for one cause', async page => {
  for (let i = 1; i <= 3; i++) {
    const q = await phaseRow(P().search, Q().harness);
    await api('PUT', `/api/phases/${Q().harness}`, {start_date: iso(add(d(q.start_date), 7)), reason: `Move ${i}.`, cause: 'Waiting on another team'});
  }
  const v = await versions('phase', Q().harness);
  ok(v.some(r => r.cause === 'Waiting on another team'), 'the server does not store a cause (item_version.cause)');
  await page.go('#/home');
  await until(async () => /same cause ×3/.test(await textOf(page, '#attn')), 'no repeat row');
});
c('H2UNDO', 'a move taken straight back is no slip, and its cause is not counted', async page => {
  const q = await phaseRow(P().search, Q().harness), put = (day, why) => api('PUT', `/api/phases/${Q().harness}`, {start_date: day, reason: why, cause: 'Scope grew'});
  await put(iso(add(d(q.start_date), 7)), 'Moved.'); await put(q.start_date, 'Undone straight after: Moved.');
  await page.go(`#/project/${P().search}`); await page.waitForTimeout(500); ok(/Never moved/.test(await textOf(page, '.prop:has(dt:has-text("Dates moved"))')), 'counted: ' + await textOf(page, '.prop:has(dt:has-text("Dates moved"))'));
  await page.go('#/home'); await page.waitForTimeout(700); ok(!/same cause/.test(await textOf(page, '#attn')), 'highlighted for a move that did not happen');
});
c('H4', 'ticking the last deliverable puts the phase in "ready to close"', async page => {
  await page.go(`#/project/${P().search}`);
  await page.click(`[data-tw="${Q().index}"]`); await page.check(`[data-dl="${D().backfill}"]`);
  await until(async () => (await phaseRow(P().search, Q().index)).deliverables.every(z => z.done), 'not ticked');
  await page.go('#/home');
  ok(/ready to close/.test(await textOf(page, '#attn')), 'no ready-to-close row');
});
c('H5', 'on your plate, for a handle in the link', async page => {
  await page.go('#/home?as=jordan');
  const t = await textOf(page, '.cols3b');
  ok(/Backfill job/.test(t) && /Golden query set/.test(t), 'plate: ' + t.slice(0, 300));
  ok(/^2$/.test((await textOf(page, '[data-k="sig-mine"] .big')).trim()), 'plate count');
});
c('H6', 'sprint day and SP done, from the current file only', async page => {
  await page.go('#/home');
  const t = await textOf(page, '[data-k="sig-sprint"]');
  ok(new RegExp(`Sprint ${IDS.sprint}, day \\d+`).test(t) && /2 of 10 SP done/.test(t), 'sprint signal: ' + t);
  /* The "/10" sits beside the day, not on a line under it. */
  eq(await page.$eval('[data-k="sig-sprint"] .big small', e => getComputedStyle(e).display), 'inline', 'the sprint length wraps under the day');
});
c('H7', 'coming up', async page => {
  await page.go('#/home');
  ok(/Tokens in the design kit/.test(await textOf(page, '.cols3b')), 'not coming up');
});

c('H10', 'long names are read whole on Home, in the sidebar, on the Plan and on the project', async page => {
  await page.go(`#/project/${P().search}`); eq(await page.$$eval('.ms-act', els => els.filter(e => e.scrollWidth > e.clientWidth).length), 0, 'Reach runs into the cross beside it');
  const long = 'Write down why every query is in the golden set with the three pilot teams, so nobody has to reopen it in March';
  await api('PUT', `/api/projects/${P().tokens}`, {name: long}); await api('PUT', `/api/phases/${Q().audit}`, {name: long});
  await api('PUT', `/api/milestones/${M().relevance}`, {name: long});
  await keepFile(IDS.sprint, async () => {
    const f = await GET(`/api/sprints/${IDS.sprint}`); await api('PUT', `/api/sprints/${IDS.sprint}`, {text: f.text.replace('Backfill job', long), mtime: f.mtime});
    for (const width of [1000, 1360, 1600]) {
      await page.setViewportSize({width, height: 900});
      for (const [hash, sel, least] of [['#/home?as=jordan', '.r1 .t b, .pli > span', 6], ['#/plan', '.rm-name .pnm', 3], [`#/project/${P().tokens}`, '.p-row .nm .ell, .prop dd', 6]]) {
        await page.go(hash, sel.split(',')[0]);
        const seen = await page.$$eval(sel, els => els.map(e => { let cut = false; for (let x = e; x && x.id !== 'view' && x.id !== 'side'; x = x.parentElement) cut = cut || (getComputedStyle(x).overflowX !== 'visible' && x.scrollWidth > x.clientWidth + 1 && !x.matches('.scroll')); return {t: e.textContent.trim(), cut}; }));
        ok(seen.length >= least && (!/home|plan$/.test(hash) || seen.some(x => x.t === long)), `${hash} at ${width}: the long name is not there`);
        eq(seen.filter(x => x.cut).map(x => x.t.slice(0, 40)), [], `${hash} at ${width}: cut off`);
      }
    }
  });
});
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
c('WN1', 'a win: recognition added on its project with a pasted screenshot, read on the Wins page, removed and brought back', async page => {
  await page.go(`#/project/${P().search}`); await page.click('[data-act="wnadd"]');
  await page.fill('#fm [name=summary]', 'We found last year\'s contract in ten seconds.\nIt used to take a day.');
  ok(!(await page.isVisible('#fm [name=said_by]')), 'the team\'s own win asks who said it'); await page.click('[data-w="theirs"]');
  await page.click('#fm [type=submit]'); ok(/Say who said it/.test(await textOf(page, '#ferr')), 'recognition kept without who said it');
  await page.fill('#fm [name=said_by]', 'Mei, Legal'); await page.fill('#fm [name=link]', 'https://chat.example.com/t/42');
  await page.setInputFiles('#wndrop input[type=file]', {name: 'thread.png', mimeType: 'image/png', buffer: Buffer.from(PNG, 'base64')}); await page.waitForSelector('.wnth');
  await page.evaluate(b64 => { const dt = new DataTransfer(); dt.items.add(new File([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], 'pasted.png', {type: 'image/png'})); document.querySelector('#fm').dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); }, PNG);
  await page.waitForSelector('.wnth >> nth=1'); await page.click('#fm [type=submit]');
  const one = await until(async () => (await GET('/api/wins'))[0], 'not kept');
  eq([one.project_id, one.said_by, one.won_on, one.images.map(i => i.name)], [P().search, 'Mei, Legal', iso(TODAY), ['thread.png', 'pasted.png']], 'stored');
  await page.waitForSelector(`.sec [data-wn="${one.id}"]`);
  await page.go('#/wins', '.wn'); ok(/ten seconds/.test(await textOf(page, '.wn blockquote')) && /Search revamp/.test(await textOf(page, '.wnby')), 'not on the page');
  eq(await page.getAttribute('.wnby a[target]', 'rel'), 'noopener noreferrer', 'link out');
  await until(() => page.$eval('.wnpics img', i => i.naturalWidth === 1), 'the picture does not draw');
  await page.hover('.wn'); await page.click('[data-act="wnrm"]'); await page.waitForSelector('[data-wn]', {state: 'detached'}); await undo(page); await page.waitForSelector('[data-wn]'); eq((await GET('/api/wins')).length, 1, 'gone after Undo');
  await page.go(`#/wins?project=${P().tokens}`, '.empty1'); eq(await page.$$eval('.wn:not(.eg)', x => x.length), 0, 'the filter shows another project');
});
c('WN5', 'wins: pasting words that come with a picture of themselves keeps the words; a copied file is still a picture', async page => {
  await page.go('#/wins', '.wnegs'); await page.click('[data-act="wnadd"]'); await page.waitForSelector('#fm [name=summary]');
  const paste = (text, name) => page.evaluate(([b64, text, name]) => { const dt = new DataTransfer(); if (text) dt.setData('text/plain', text);
    dt.items.add(new File([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], name, {type: 'image/png'}));
    const e = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}); document.querySelector('#fm [name=summary]').dispatchEvent(e); return e.defaultPrevented; }, [PNG, text, name]);
  eq(await paste('It saved us a day.\tMei', 'image.png'), false, 'the words were taken away'); await page.waitForTimeout(300); eq(await page.$$eval('.wnth', x => x.length), 0, 'a picture of the words was attached');
  eq(await paste('chart.png', 'chart.png'), true, 'a copied file'); await page.waitForSelector('.wnth');
});
c('WN2', 'a win changed by two people: the second is told what it reads now and keeps what they typed', async page => {
  const made = await api('POST', '/api/wins', {summary: 'Quick.', said_by: 'Ops'});
  await page.go('#/wins', '.wn'); await page.hover('.wn'); await page.click('[data-act="wnedit"]'); await page.fill('#fm [name=summary]', 'Very quick.');
  await api('PUT', `/api/wins/${made.id}`, {summary: 'Quick and calm.'}); await page.click('#fm [type=submit]');
  await until(async () => /now reads “Quick and calm\./.test(await textOf(page, '#ferr')), 'not told'); eq(await page.inputValue('#fm [name=summary]'), 'Very quick.', 'typed'); eq((await GET('/api/wins'))[0].summary, 'Quick and calm.', 'written over');
  await page.click('#fm [type=submit]'); await until(async () => (await GET('/api/wins'))[0].summary === 'Very quick.', 'saving again did nothing');
}, {allow: [/status of 409/, /^409 /]});
c('WN3', 'wins: an empty page shows marked examples; one starts the sentence, a bare start is not a win, and nothing of it is stored', async page => {
  await page.go('#/wins', '.wnegs'); eq(await page.$$eval('.wn.eg', x => x.length), 4, 'examples'); eq(await page.$$eval('.wnex', x => x.map(e => e.textContent)), Array(4).fill('Example'), 'marked');
  eq(await page.$$eval('.wn.eg .px', x => [...new Set(x.map(e => e.textContent))].sort()), ['Achieved', 'Recognised'], 'both sorts'); eq(await GET('/api/wins'), [], 'an example was stored');
  await page.click('.wn.eg >> nth=0'); ok(await page.$eval('#fm [name=summary]', e => e === document.activeElement && e.value === 'We reached ' && e.selectionStart === e.value.length), 'the sentence is not begun');
  await page.click('#fm [type=submit]'); ok(/Finish the sentence/.test(await textOf(page, '#ferr')), 'a bare start was kept');
  await page.click('.wnideas button >> nth=1'); eq(await page.inputValue('#fm [name=summary]'), 'It now takes ', 'another start'); await page.keyboard.type('a minute.');
  ok(await page.isDisabled('.wnideas button >> nth=0'), 'a start could replace what was written'); await page.click('#fm [type=submit]');
  const [one] = await until(async () => { const w = await GET('/api/wins'); return w.length && w; }, 'not kept'); eq([one.summary, one.said_by, one.project_id], ['It now takes a minute.', '', null], 'stored');
  await page.waitForSelector('.wns .wn'); ok(!(await page.$('.wn.eg')) && /Achieved/.test(await textOf(page, '.wns .wn')), 'examples stay beside a real one');
});
c('WN4', 'a checkpoint just reached offers to be shared as a win, begun for you; nothing is shared unless asked, and undoing one offers nothing', async page => {
  const reach = `[data-act="reach"][data-m="${M().relevance}"]`; await page.go(`#/project/${P().search}`); await page.click(reach); await page.waitForSelector('.toast .offer');
  ok(/^Undo/.test(await textOf(page, '.toast button >> nth=0')), 'Undo went'); eq(await GET('/api/wins'), [], 'shared without asking');
  await page.click('.toast .offer'); eq(await page.inputValue('#fm [name=summary]'), 'We reached our milestone: Relevance beats the old box.', 'not begun'); ok(!(await page.isVisible('#fm [name=said_by]')), 'asks who said it');
  await page.keyboard.type(' Two weeks early.'); await page.click('#fm [type=submit]');
  const [one] = await until(async () => { const w = await GET('/api/wins'); return w.length && w; }, 'not shared'); eq([one.summary, one.project_id, one.won_on], ['We reached our milestone: Relevance beats the old box. Two weeks early.', P().search, iso(TODAY)], 'stored');
  await page.click(reach + ':has-text("Undo")'); await page.waitForSelector('.toast:has-text("not reached")'); ok(!(await page.$('.toast .offer')), 'offered for one taken back'); eq((await GET('/api/wins')).length, 1, 'taking a checkpoint back removed the win');
});
c('H8', 'a task on Home, and a sprint found by search, open on this page and not the classic one', async page => {
  await page.go('#/home?as=jordan', '[data-k="mine-0"]');
  for (const k of ['mine-0', 'sig-mine']) ok(/^#\/sprint/.test(await page.getAttribute(`[data-k="${k}"]`, 'href')), k + ' leaves for the classic view');
  await page.click('[data-k="mine-0"]'); await page.waitForSelector('.sptab[data-sec]');
});
c('H9', 'on the day one sprint hands over to the next, Home shows the one the Sprint page does', async page => {
  const list = await GET('/api/sprints'), end = d(list.find(s => s.number === IDS.sprint).window.end);
  await page.clock.setFixedTime(new Date(end.getFullYear(), end.getMonth(), end.getDate(), 10)); await page.go('#/home');
  /* Day 0 when the handover falls on a weekend: working days are what is counted. */
  ok(new RegExp(`Sprint ${IDS.next_sprint}, day [01]`).test(await textOf(page, '[data-k="sig-sprint"]')), 'Home: ' + await textOf(page, '[data-k="sig-sprint"]'));
});
c('L14', 'the person filter sees a deliverable made since the page opened, and one named in another column', async page => {
  const shown = async () => (await page.$$eval('.rm-lane .pnm b', els => els.map(e => e.textContent)));
  await keepFile(IDS.next_sprint, async () => {
    await page.go('#/plan?person=riley'); eq(await shown(), [], 'riley before');
    const z = await api('POST', `/api/phases/${(await proj(P().usage)).phases[0].id}/deliverables`, {name: 'Fresh one'}), f = await GET(`/api/sprints/${IDS.next_sprint}`);
    const row = f.text.split(/\r?\n/).find(l => /Upgrade CI runners/.test(l)), cells = row.split('|'); cells[cells.length - 3] = ` after D-${z.id} `;
    await api('PUT', `/api/sprints/${IDS.next_sprint}`, {text: f.text.replace(row, cells.join('|')), mtime: f.mtime});
    await until(async () => (await shown()).join() === 'Usage export', 'not shown without a reload: ' + (await shown()).join());
  });
});

/* ----- Settings ----- */
c('SET', 'settings: one field each, template guarded, export downloads', async page => {
  await page.go('#/home');
  await page.click('[data-act="settings"]');
  await page.fill('[data-set="department_name"]', 'Search & Data'); await page.keyboard.press('Tab');
  await page.fill('[data-set="sprint_length_days"]', '10'); await page.keyboard.press('Tab');
  await page.fill('[data-set="project_template"]', '## Why\n\n## Done when'); await page.click('.sheet h2');
  await until(async () => { const s = (await proj(P().search)).settings; return s.department_name === 'Search & Data' && s.sprint_length_days === 10 && s.project_template.startsWith('## Why'); }, 'settings not saved');
  ok(await page.$('.sheet a[href="/auth/settings"]') && !(await page.$('.sheet [data-act="isrepos"]')), 'connections: sign-in, and no issue repositories with the feature off');
  ok(!(await page.$('.sheet [data-set*="year"]')), 'a planning-year setting is shown');
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('[data-act="export"]')]);
  ok(/^roadmap-\d{4}-\d{2}-\d{2}\.json$/.test(dl.suggestedFilename()), 'export name');
  await page.keyboard.press('Escape'); ok(!(await page.$('.sheet')), 'Escape did not close the sheet');
});

/* ----- page health, light and dark ----- */
c('HEALTH', 'every page in light and dark: no error, no failed request', async (page, extra) => {
  for (const dark of [false, true]) {
    const p = dark ? await extra({dark: true}) : page;
    for (const [h, sel] of [['#/home', '#attn'], ['#/plan', '.rm'], ['#/plan?view=board', '.board'], ['#/plan?view=map', '#map .node'], [`#/project/${P().search}`, '.plan'], [`#/project/${P().library}`, '.plan'], ['#/sprint', '.spt'], [`#/sprint/${IDS.next_sprint}`, '#duesoon']]) await p.go(h, sel);
    if (dark) eq(await p.evaluate(() => document.documentElement.dataset.mode), 'dark', 'dark mode');
  }
});

/* Each page, and what is on it once it is drawn from what was read. */
const PAGES = () => ({home: ['#/home', '#attn'], time: ['#/plan', '.rm-lane'], board: ['#/plan?view=board', '.board'], map: ['#/plan?view=map', '#map .node'], project: [`#/project/${P().search}`, '.plan'],
  sprint: ['#/sprint', '.spt'], wins: ['#/wins', '.wn:not(.eg)'], issues: ['#/issues', '#view >> text=not switched on'], review: [`#/review/team/${TODAY.getFullYear()}`, '.rvgrid']});
const oneWin = () => api('POST', '/api/wins', {summary: 'Ten seconds, not a day.', said_by: 'Mei'});
/* A page opened by its address, with nothing read before it. */
const openAt = async (page, [hash, sel]) => { await page.goto('about:blank'); await page.goto(`${BASE}/static/calm/index.html${hash}`); await page.waitForSelector(sel); };
/* Another page, and what is drawn the moment it is asked for. */
const turnTo = (page, hash) => page.evaluate(h => new Promise(done => { addEventListener('hashchange', () => done(document.querySelector('#view').textContent.trim()), {once: true}); location.hash = h; }), hash);
c('NEXT', 'from any page opened by its address to any other: never an error, nor an empty answer to what is still being read', async (page, extra) => {
  await oneWin(); const all = PAGES(), names = Object.keys(all);
  const pairs = names.flatMap(a => names.filter(b => b !== a).map(b => [a, b])), walk = async (p, mine) => {
    for (const [a, b] of mine) {
      const at = `${a} to ${b}`; await openAt(p, all[a]); const first = await turnTo(p, all[b][0]);
      ok(!/No sprint yet|No wins|Could not/.test(first), `${at}: at first it says "${first.slice(0, 60)}"`);
      await p.waitForSelector(all[b][1], {timeout: 8000}).catch(() => { throw new Fail(`${at}: never drawn, says "${p.problems[0] || ''}"`); }); ok(!p.problems.length, `${at}: ${p.problems[0]}`);
    }
  };
  const three = [page, await extra(), await extra()]; await Promise.all(three.map((p, i) => walk(p, pairs.filter((_, k) => k % 3 === i))));
  /* Known already, so drawn at once: no Loading between Home and the timeline, nor back to anything read before. */
  await openAt(page, all.home); ok(!/^Loading/.test(await turnTo(page, '#/plan')), 'Loading, though Home had read what the timeline needs'); await page.waitForSelector('.rm-lane');
  await turnTo(page, '#/sprint'); await page.waitForSelector('.spt'); await turnTo(page, '#/wins'); await page.waitForSelector('.wn');
  for (const [k, seen] of [['#/home', /^(?!Loading)/], ['#/sprint', /^Sprint/], ['#/wins', /Ten seconds/], ['#/plan', /^Plan/]]) { const t = await turnTo(page, k); ok(seen.test(t), `${k} was read before and says "${t.slice(0, 40)}"`); }
});
c('NEXTBAD', 'the next page cannot be read: it says so, a live change reads it again, and the page after is not told the same', async page => {
  const all = PAGES(), fell = r => r.fulfill({status: 500, json: {detail: 'The disk is full.'}}), said = () => textOf(page, '#view');
  for (const [name, path] of [['time', 'portfolio'], ['board', 'graph'], ['map', 'graph'], ['home', 'portfolio'], ['wins', 'wins']]) {
    if (name === 'wins') await oneWin();
    await openAt(page, all.sprint); await page.route(`**/api/${path}`, fell); await turnTo(page, all[name][0]);
    await until(async () => /Could not load: The disk is full/.test(await said()), `${name} does not say it could not be read: "${(await said()).slice(0, 60)}"`);
    ok(/^Loading/.test(await turnTo(page, name === 'home' ? '#/plan' : '#/home')), `the page after ${name} starts with its error`); await turnTo(page, all[name][0]);
    await until(async () => /Could not load/.test(await said()), `${name}, asked again`);
    await page.unrouteAll({behavior: 'ignoreErrors'}); await api('PUT', `/api/projects/${P().search}`, {notes: 'Changed while it could not: ' + name}); await page.waitForSelector(all[name][1]);
  }
  /* A change landing while the page is still being read: Loading stays Loading, and the page comes once. */
  await openAt(page, all.sprint); let go; const held = new Promise(r => { go = r; }); await page.route('**/api/graph', async r => { await held; await r.continue(); });
  ok(/^Loading/.test(await turnTo(page, all.map[0])), 'not said to be loading'); await api('PUT', `/api/projects/${P().search}`, {notes: 'Changed meanwhile.'}); await page.waitForTimeout(700);
  ok(/^Loading/.test(await said()), 'drawn before it was read'); go(); await page.waitForSelector(all.map[1]);
}, {allow: [/500/]});

/* ----- Sprint (amendment 19) -----
 * Sprint files are not put back by /api/import, so every case that writes one
 * puts its text back itself, and the one that creates a file runs last. */
const spPage = n => GET(`/api/sprints/${n}/page`);
async function keepFile(n, fn) {
  const before = (await GET(`/api/sprints/${n}`)).text;
  try { await fn(); } finally { const now = await GET(`/api/sprints/${n}`); if (now.text !== before) await api('PUT', `/api/sprints/${n}`, {text: before, mtime: now.mtime}); }
}
c('SPR1', 'add row: a blank row at once, no question first; written once it has a name, nothing left behind if not', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), T = t => page.keyboard.type(t), text = async () => (await GET(`/api/sprints/${n}`)).text, find = async t => (await spPage(n)).rows.find(r => r.task === t);
  await keepFile(n, async () => {
    const before = await text(); await page.go(`#/sprint/${n}`, '.spt');
    await page.click('[data-act="sradd"]'); ok(!(await page.$('#pk .dd')), 'a picker opened'); eq(await focused(page), 'new', 'the caret is not in the new row');
    eq(await page.inputValue('[data-newrow]'), '', 'the new row has filler text');
    /* Left empty by each way out: the file has not heard of it. */
    await page.click('.dates'); await page.waitForFunction(() => !document.querySelector('[data-newrow]')); await page.click('[data-act="sradd"]'); await K('Escape'); eq(await focused(page), 'sradd', 'after Escape');
    await K('Enter'); eq(await focused(page), 'new', 'Add row by key'); await K('Enter'); await page.waitForTimeout(200); eq(await text(), before, 'an empty row was written');
    /* Two in a row, by the button: pressing it while the first is being typed loses neither. */
    await page.click('[data-act="sradd"]'); await T('Write release notes');
    const b = await (await page.$('[data-act="sradd"]')).boundingBox(); await page.mouse.move(b.x + 9, b.y + 9); await page.mouse.down(); await page.waitForTimeout(150); await page.mouse.up();
    eq(await focused(page), 'new', 'the second Add row was lost'); eq(await page.inputValue('[data-newrow]'), '', 'the second row is not blank'); await T('Book the demo room');
    /* On to its other cells without waiting. */
    await K('Tab'); eq(await focused(page), 'pic', 'Tab from a new task'); await T('@ri'); await page.waitForSelector('#mention'); await K('Enter'); await K('Enter'); eq(await focused(page), 'sp', 'Enter on PIC'); await T('2'); await K('Enter');
    await until(async () => { const a = await find('Write release notes'), z = await find('Book the demo room'); return a && z && a.row === z.row - 1 && !a.linked && a.ref === null && a.status === 'Not Started' && z.pic === '@riley' && z.sp_raw === '2'; }, 'the rows are not in the file as typed');
    await page.click('.dates'); await page.reload(); await page.waitForSelector('tr:has([data-was="Book the demo room"])');
    ok(/extra/.test(await textOf(page, `tr:has([data-was="Write release notes"])`)), 'extra row has no grey tag');
    ok(!(await page.$('tr:has([data-was="Write release notes"]) .late, tr:has([data-was="Write release notes"]) .px.late')), 'extra row drawn red');
  });
});
c('SPR16', 'two people add a row at the same moment: both rows are there, and a subtask typed straight on follows its own', async page => {
  const n = IDS.next_sprint;
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt'); let k = 0;
    /* Theirs goes in after the page has read where there is room and before it writes there. */
    await page.route('**/api/sprints/*/{cells,blocks}', async r => { if (!k++) { const f = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('| **Total** |', '| Theirs | | | | | Not Started | | |\n| **Total** |'), mtime: f.mtime}); } await r.continue(); });
    await page.click('[data-act="sradd"]'); await page.keyboard.type('Mine'); await page.keyboard.press('Enter'); eq(await focused(page), 'draft', 'Enter on a new task'); await page.keyboard.type('My line'); await page.click('.dates');
    await until(async () => { const rows = (await spPage(n)).rows, of = x => rows.find(r => r.task === x); return of('Mine') && of('Theirs') && of('Mine').subtasks.map(z => z.text).join() === 'My line' && !of('Theirs').subtasks.length; }, 'a row or the subtask is missing, or on the wrong row');
    await page.unrouteAll({behavior: 'ignoreErrors'});
  });
}, {allow: [/status of 409/, /^409 /]});
c('SPR20', 'a row whose save fails while the next one is open is still there to try again', async page => {
  const n = IDS.next_sprint, names = async () => (await spPage(n)).rows.map(r => r.task);
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt'); let k = 0; await page.route('**/api/sprints/*/{cells,blocks}', r => k++ ? r.continue() : r.fulfill({status: 500, json: {detail: 'Disk is full.'}}));
    await page.click('[data-act="sradd"]'); await page.keyboard.type('First task'); await page.click('[data-act="sradd"]'); await page.keyboard.type('Second task'); await page.waitForTimeout(500); await page.click('.dates');
    await until(async () => (await names()).includes('Second task'), 'the second was not saved'); ok(!(await names()).includes('First task'), 'the first save did not fail');
    ok(/Not saved: .First task/.test(await textOf(page, '.sptab .gnote')), 'the first is nowhere'); await page.click('[data-act="srretry"]');
    await until(async () => (await names()).includes('First task'), 'Try again did nothing'); await until(async () => !(await page.$('.sptab .gnote')), 'still said to be unsaved');
    await page.unrouteAll({behavior: 'ignoreErrors'});
  });
}, {allow: [/500/]});
c('SPR21', 'a name typed into one of several unnamed rows goes to that row, though one above it went', async page => {
  const n = IDS.next_sprint;
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`), row = (pic, sp) => `|  | ${pic} |  | ${sp} |  | Not Started |  |  |\n`;
    await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('| **Total** |', `${row('@sam', 3)}${row('@riley', 5)}| **Total** |`), mtime: f.mtime});
    await page.go(`#/sprint/${n}`, '.spt'); const mine = 'tr:has([data-sc$=":pic"][data-was="@sam"]) [data-sc$=":task"][data-was=""]'; await page.click(mine); await page.keyboard.type('Named by sam');
    const g = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: g.text.split('\n').filter(l => !l.startsWith('| Upgrade CI runners')).join('\n'), mtime: g.mtime});
    await page.waitForTimeout(600); await page.click('.dates');
    const found = await until(async () => (await spPage(n)).rows.find(r => r.task === 'Named by sam'), 'the name was not written'); eq([found.pic, found.sp_raw], ['@sam', '3'], 'the name went to another row');
  });
});
/* Bare tasks above the Total, so that the cells of one read like the next one's. `held(act)` keeps the
   page's first write waiting, runs `act`, and only then lets that write go. */
const bare = (name, status = 'Not Started') => `| ${name} |  |  |  |  | ${status} |  |  |\n`;
const editFile = async (n, change) => { const f = await sprintFile(n); await api('PUT', `/api/sprints/${n}`, {text: change(f.text), mtime: f.mtime}); };
async function waitingRows(page, n, rows, fn) {
  await keepFile(n, async () => {
    await editFile(n, t => t.replace('| **Total** |', rows.join('') + '| **Total** |'));
    await page.goto('about:blank'); await page.go(`#/sprint/${n}`, '.spt.rows'); let k = 0, go, came; const gate = new Promise(r => { go = r; }), first = new Promise(r => { came = r; });
    await page.route('**/api/sprints/*/{cells,blocks}', async r => { if (!k++) { came(); await gate; } await r.continue(); });
    await fn(async act => { await first; await act(); go(); });
    await page.unrouteAll({behavior: 'ignoreErrors'});
  });
}
const cellIn = (task, kind) => `tr:has([data-sc$=":task"][data-was="${task}"]) [data-sc$=":${kind}"]`;
const plainRows = async (n, names) => (await spPage(n)).rows.filter(r => names.includes(r.task)).map(r => [r.task, r.pic, r.sp_raw, r.status, r.subtasks.length].join('|'));
c('SPR22', 'a PIC, SP and Status waiting to be saved go to their own row, though one above it is removed or added; so does Undo', async page => {
  const n = IDS.next_sprint;
  await waitingRows(page, n, ['Bare one', 'Bare two', 'Bare three', 'Bare four'].map(x => bare(x)), async held => {
    await page.fill(cellIn('Bare one', 'sp'), '8'); await page.fill(cellIn('Bare three', 'pic'), '@sam'); await page.fill(cellIn('Bare three', 'sp'), '3');
    await page.click('tr:has([data-was="Bare three"]) [data-act="srstatus"]'); await page.fill('#pk .ddq', 'Testing'); await page.keyboard.press('Enter');
    await held(() => dropRow(n, 'Bare two'));
    await until(async () => { const r = await rowAt(n, 'Bare three'); return r.pic === '@sam' && r.sp_raw === '3' && r.status === 'Testing'; }, 'not on its own row');
    eq((await rowAt(n, 'Bare one')).sp_raw, '8', 'the first'); eq(await plainRows(n, ['Bare four']), ['Bare four|||Not Started|0'], 'another row was written');
    await page.waitForSelector('.toast:has-text("Status saved") button'); await editFile(n, t => t.replace('| Bare one', bare('Bare zero', 'Testing') + '| Bare one')); await undo(page);
    await until(async () => (await rowAt(n, 'Bare three')).status === 'Not Started', 'Undo missed its row'); eq((await rowAt(n, 'Bare zero')).status, 'Testing', 'Undo wrote another row');
  });
}, {allow: [/status of 409/, /^409 /]});
c('SPR23', 'names, subtasks and ticks waiting to be saved follow their row: renamed by this page, or with a line added by somebody else', async page => {
  const n = IDS.next_sprint, find = async t => (await rowAt(n, t)) || {subtasks: []};
  await waitingRows(page, n, [bare('Bare one'), bare('Bare two'), bare('Bare three<br>  ☐ Dry run'), bare('Bare four<br>  ☐ Dry run')], async held => {
    await page.fill(cellIn('Bare one', 'sp'), '8'); await page.fill(cellIn('Bare three', 'task'), 'Bare three again'); await page.click('.dates'); await page.fill(cellIn('Bare three again', 'pic'), '@sam'); await page.click('.dates');
    await page.click('tr:has([data-was="Bare three again"]) [data-subtick]'); await page.fill('tr:has([data-was="Bare four"]) [data-sub]', 'Dry run twice'); await page.click('.dates');
    await held(async () => { await dropRow(n, 'Bare two'); await cellByApi(n, 'Bare four', 'task_at', 'Bare four<br>  ☐ First of all<br>  ☐ Dry run'); });
    await until(async () => { const a = await find('Bare three again'), b = await find('Bare four'); return a.pic === '@sam' && a.subtasks[0].done && b.subtasks.map(z => z.text).join() === 'First of all,Dry run twice'; }, 'a write went elsewhere, or nowhere');
    eq((await find('Bare four')).pic, '', 'PIC on another row'); eq((await find('Bare four')).subtasks.map(z => z.done), [false, false], 'tick on another row');
  });
  /* A subtask still being typed when the row above goes. */
  await waitingRows(page, n, ['Bare one', 'Bare two', 'Bare three', 'Bare four'].map(x => bare(x)), async held => {
    await page.click(cellIn('Bare three', 'task')); await page.keyboard.press('Enter'); await page.keyboard.type('Mine'); await dropRow(n, 'Bare two'); await page.waitForTimeout(600); await page.click('.dates'); await held(async () => {});
    await until(async () => (await find('Bare three')).subtasks.map(z => z.text).join() === 'Mine', 'the subtask is not under its task'); eq((await find('Bare four')).subtasks, [], 'it is under another');
  });
}, {allow: [/status of 409/, /^409 /]});
c('SPR25', 'a bare task renamed, then given a PIC: a read that crosses the rename does not lose it', async page => {
  const n = IDS.next_sprint, old = {count: 0};
  for (const late of [false, true]) await waitingRows(page, n, [bare('Bare one'), bare('Bare two')], async held => {
    /* While the rename is on its way, somebody else's edit makes the page read the file. That answer, with
       the old name in it, comes before the rename is confirmed, and then only after it. */
    let renaming = false, answered, confirm; const read = new Promise(r => { answered = r; }), confirmed = new Promise(r => { confirm = r; });
    await page.route('**/api/sprints/*/page', async r => { if (!renaming || old.count) return r.continue(); old.count++; const was = await r.fetch(); if (late) { answered(); await confirmed; await page.waitForTimeout(150); } await r.fulfill({response: was}); if (!late) { await page.waitForTimeout(150); answered(); } });
    await page.fill(cellIn('Bare one', 'task'), 'Bare one again'); await page.click('.dates'); await page.fill(cellIn('Bare one again', 'pic'), '@sam'); await page.click('.dates');
    await held(async () => { renaming = true; await api('PUT', `/api/projects/${P().search}`, {notes: 'Read again ' + late}); await read; });
    await until(async () => (await rowAt(n, 'Bare one again')) || null, 'not renamed'); confirm();
    await until(async () => (await rowAt(n, 'Bare one again')).pic === '@sam', 'the PIC was not written, the old name read ' + (late ? 'after' : 'before') + ' the answer'); ok(!(await page.$('.sptab .gnote')), 'said to be gone');
    eq(old.count, 1, 'no read crossed the rename'); old.count = 0;
  });
});
c('SPR24', 'a waiting write whose row has gone, or cannot be told from another, is written nowhere and its words stay on the page', async page => {
  const n = IDS.next_sprint, pics = async names => (await spPage(n)).rows.filter(r => names.includes(r.task)).map(r => r.pic);
  await waitingRows(page, n, ['Bare one', 'Bare two', 'Bare three', 'Bare four'].map(x => bare(x)), async held => {
    await page.fill(cellIn('Bare one', 'sp'), '8'); await page.fill(cellIn('Bare three', 'pic'), '@sam'); await page.click('.dates'); await held(() => dropRow(n, 'Bare three'));
    await until(async () => (await rowAt(n, 'Bare one')).sp_raw === '8', 'the first'); await page.waitForTimeout(900); eq(await pics(['Bare two', 'Bare four']), ['', ''], 'written on another row');
    ok(/Not saved: “@sam” as PIC of “Bare three”/.test(await textOf(page, '.sptab .gnote')), 'not said'); await page.click('[data-act="srforget"]'); ok(!(await page.$('.sptab .gnote')), 'still said');
  });
  /* Three alike and one of them renamed: the second is still the second. */
  await waitingRows(page, n, [bare('Bare one'), bare('Bare same'), bare('Bare same'), bare('Bare same')], async held => {
    await page.fill(cellIn('Bare one', 'sp'), '8'); await (await page.$$(cellIn('Bare same', 'pic')))[1].fill('@sam'); await page.click('.dates');
    await held(() => editFile(n, t => t.replace('| Bare same', '| Bare other'))); await until(async () => (await pics(['Bare other', 'Bare same'])).join('|') === '|@sam|', 'not the second one');
  });
  /* Two alike and one of them gone: which one is a guess. */
  await waitingRows(page, n, [bare('Bare one'), bare('Bare same'), bare('Bare same'), bare('Bare last')], async held => {
    await page.fill(cellIn('Bare one', 'sp'), '8'); await (await page.$$(cellIn('Bare same', 'pic')))[0].fill('@sam'); await page.click('.dates');
    await held(() => editFile(n, t => t.replace(bare('Bare same'), ''))); await page.waitForSelector('.sptab .gnote'); eq(await pics(['Bare same', 'Bare last']), ['', ''], 'guessed');
  });
}, {allow: [/status of 409/, /^409 /]});
c('SPR26', 'unplanned work: when, why, how long and what came of it, each changed where it stands, and its hours reach the year review', async page => {
  const n = IDS.sprint, sec = '.sptab:has(h2:has-text("Unplanned"))', find = async () => (await spPage(n)).rows.find(r => r.task === 'Export skips archived files'), hours = async () => (await GET(`/api/review?year=${d((await spPage(n)).window.end).getFullYear()}`)).work.interrupts.hours;
  await keepFile(n, async () => {
    const before = await hours(); await page.go(`#/sprint/${n}`, sec); const file = (await GET(`/api/sprints/${n}`)).text;
    await page.click(`${sec} [data-act="sradd"]`); eq((await GET(`/api/sprints/${n}`)).text, file, 'an empty row was written'); await page.keyboard.type('Export skips archived files'); await page.keyboard.press('Tab'); await page.keyboard.type('@sam'); await page.keyboard.press('Enter'); await page.keyboard.press('Enter');
    ok(await page.evaluate(() => document.activeElement.dataset.sc?.endsWith(':time')), 'Enter on PIC does not go on to Time'); await page.keyboard.type('most of a working day'); await page.keyboard.press('Enter');
    await until(async () => (await find())?.time === 'most of a working day', 'time not saved'); const r = await find(); eq([r.date, r.pic, r.time], [iso(TODAY), '@sam', 'most of a working day'], 'the new row');
    eq(await page.$$eval(`${sec} .scell`, els => els.filter(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map(e => e.value)), [], 'a long time is cut off');
    await until(async () => /not read as time/.test(await textOf(page, sec)), 'does not say the time cannot be read'); eq(await hours(), before, 'hours made up');
    const row = `${sec} tr:has([data-was="Export skips archived files"])`; await page.fill(`${row} [data-sc$=":time"]`, '1h 30m'); await page.fill(`${row} [data-sc$=":purpose"]`, 'Support'); await page.fill(`${row} [data-sc$=":remarks"]`, 'They will ask again in January, so the reason belongs on the project'); await page.click('.dates');
    await until(async () => { const x = await find(); return x.time === '1h 30m' && x.purpose === 'Support' && /^They will ask/.test(x.remarks); }, 'not saved: ' + JSON.stringify(await find()));
    await until(async () => !/not read as time/.test(await textOf(page, sec)), 'still says it cannot be read'); eq(await hours(), before + 1.5, 'hours in the year review');
    /* The day, by the calendar, and Undo. */
    const day = iso(add(TODAY, -1)); await page.click(`${row} [data-act="srdate"]`); await pickDay(page, day); await until(async () => (await find()).date === day, 'date not saved'); await page.click('.toast:has-text("Date saved") button'); await until(async () => (await find()).date === iso(TODAY), 'Undo');
    /* Several lines typed in the editor are shown as lines, and stay as they were unless changed. */
    const x = await find(), P = await spPage(n), head = P.tables.find(t => t.block === x.block).head; await api('PATCH', `/api/sprints/${n}/cells`, {at: x.block, head, cells: [{r: x.row, c: x.remarks_at, expect: x.remarks, text: 'First<br>Second'}]});
    await until(async () => await page.inputValue(`${row} [data-sc$=":remarks"]`) === 'First\nSecond', 'lines'); await page.fill(`${row} [data-sc$=":remarks"]`, 'First\nSecond\nThird'); await page.click('.dates'); await until(async () => (await find()).remarks === 'First<br>Second<br>Third', 'lines not kept: ' + (await find()).remarks);
    /* Nothing else in the file moved, and a table of planned work has none of this. */
    const now = (await GET(`/api/sprints/${n}`)).text.split('\n'), was = file.split('\n'); eq(now.filter(l => !was.includes(l) && !/Export skips/.test(l) && !/^\|[\s|:-]*\|$/.test(l) && !/Actual Time/.test(l)), [], 'other lines changed');
    ok(!(await page.$('.sptab:has(h2:has-text("Product Work")) :is([data-sc$=":time"], [data-act="srdate"], .why)')), 'Product Work has them too');
    for (const width of [1000, 1200, 1360, 1600]) { await page.setViewportSize({width, height: 960}); await page.waitForTimeout(200);
      eq(await page.$$eval(`${sec} .scell`, els => els.filter(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map(e => e.value)), [], `cut off at ${width}`); ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `scrolls sideways at ${width}`); }
  });
});
c('SPR27', 'planned work: priority, reviewer, a remark once written or while blocked, the actual once done; each saved in its own cell', async page => {
  const n = IDS.sprint, find = async () => (await spPage(n)).rows.find(r => r.task === 'Golden query set'), row = 'tr:has([data-was="Golden query set"])', box = k => `${row} [data-sc$=":${k}"]`;
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.rows'); const file = (await GET(`/api/sprints/${n}`)).text;
    eq((await textOf(page, `${row} .prio`)).trim(), 'Medium', 'the file\'s MEDIUM'); eq(await page.inputValue(box('reviewer')), '@jordan', 'reviewer'); ok(!(await page.$(box('note'))) && !(await page.$(box('actual'))), 'an empty remark or actual is shown');
    await page.click(`${row} .prio`); await page.click('#pk [role=option]:has-text("High")'); await until(async () => (await find()).priority === 'HIGH', 'priority not saved'); await page.click('.toast:has-text("Priority saved") button'); await until(async () => (await find()).priority === 'MEDIUM', 'Undo');
    /* A reviewer is offered from the directory, as a PIC is. */
    await page.fill(box('reviewer'), ''); await page.type(box('reviewer'), 'ril'); await page.waitForSelector('#mention'); await page.keyboard.press('Enter'); await page.keyboard.press('Enter'); await until(async () => /@riley/.test((await find()).reviewer), 'reviewer not saved: ' + (await find()).reviewer);
    /* Blocked asks what for, and the answer stays when the task moves on. */
    await page.click(`${row} [data-act="srstatus"]`); await page.click('#pk [role=option]:has-text("Blocked")'); await until(async () => page.evaluate(() => /:note$/.test(document.activeElement.dataset.sc || '') && /waiting for/.test(document.activeElement.placeholder)), 'Blocked does not ask'); await page.keyboard.type('The vendor sends the key'); await page.keyboard.press('Enter');
    await until(async () => { const r = await find(); return r.status === 'Blocked' && r.note === 'The vendor sends the key'; }, 'remark not saved: ' + JSON.stringify(await find()));
    await page.click(`${row} [data-act="srstatus"]`); await page.click('#pk [role=option]:has-text("Done")'); await page.waitForSelector(box('actual')); ok(await page.isVisible(box('note')), 'the remark went'); await page.fill(box('actual'), '4'); await page.keyboard.press('Enter'); await until(async () => { const r = await find(); return r.actual === '4' && r.status === 'Done'; }, 'actual not saved');
    /* Emptied, it is gone again; and any task can get one. */
    await page.fill(box('note'), ''); await page.keyboard.press('Enter'); await until(async () => (await find()).note === '' && !(await page.$(box('note'))), 'an emptied remark is still shown');
    await page.hover(row); await page.click(`${row} .addnote`); await until(async () => page.evaluate(() => /:note$/.test(document.activeElement.dataset.sc || '')), 'no box for it'); await page.click('.dates'); await until(async () => !(await page.$(box('note'))), 'an untouched box stays'); ok((await find()).note === '', 'something was written');
    /* Only this row's line changed, and every other cell of it is as it was. */
    const now = (await GET(`/api/sprints/${n}`)).text.split('\n'), was = file.split('\n'), diff = now.filter((l, i) => l.replace(/\s/g, '') !== (was[i] || '').replace(/\s/g, '') && !/^\|[\s:|-]+\|$/.test(l) && !/^\| \*\*Total/.test(l)); eq(diff.length, 1, 'other lines changed: ' + diff.join(' // ')); ok(/Golden query set.*@sam.*@riley.*\| *3 *\| *MEDIUM *\| *Done *\| *\| *4 *\|/.test(diff[0]), diff[0]);
    for (const width of [820, 1000, 1360]) { await page.setViewportSize({width, height: 960}); await page.waitForTimeout(150); ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `scrolls sideways at ${width}`); eq(await page.$$eval('.more .scell, .rmk .scell', els => els.filter(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map(e => e.value)), [], `cut off at ${width}`); }
  });
});
c('SPR28', 'a new planned row starts with nothing set, and the template\'s own prompt is not read as a priority', async page => {
  const n = IDS.sprint, sec = '.sptab:has(h2:has-text("Product Work"))', find = async () => (await spPage(n)).rows.find(r => r.task === 'Write the runbook');
  await keepFile(n, async () => { await page.go(`#/sprint/${n}`, sec); await page.click(`${sec} [data-act="sradd"]`); await page.keyboard.type('Write the runbook'); await page.keyboard.press('Tab'); await until(find, 'not written'); const row = 'tr:has([data-was="Write the runbook"])';
    await until(async () => (await textOf(page, `${row} .prio`)).trim() === 'Priority', 'reads as set'); await page.click(`${row} .prio`); await page.click('#pk [role=option]:has-text("Low")'); await until(async () => (await find()).priority === 'LOW', 'not saved: ' + (await find()).priority); eq((await find()).linked, false, 'linked'); });
});
c('SPR29', 'the goal, why now and the summary are written on the page, at their labels in the file, and Undo puts each back', async (page, extra) => {
  const n = IDS.sprint, text = async () => (await GET(`/api/sprints/${n}`)).text;
  await keepFile(n, async () => {
    const file = await text(); await page.go(`#/sprint/${n}`, '.spgoal .lab'); ok(!(await page.$('.spasks')) && !(await page.$('.closing .ask')), 'empty questions are shown during the sprint'); await page.fill('.spgoal .lab', 'Ten teams on the beta'); await page.keyboard.press('Tab');
    await until(async () => /\*\*Sprint Goal:\*\* Ten teams on the beta\n/.test(await text()), 'the goal'); await page.click('[data-smode="planning"]'); await page.fill('.spasks [data-lab="Success Criteria"]', 'Ten teams\nTwo weeks'); await page.click('.dates'); await until(async () => /\*\*Success Criteria:\*\*\n\nTen teams\nTwo weeks\n/.test(await text()), 'two lines: ' + (await text()).slice(500, 900));
    await until(async () => (await page.inputValue('.spasks [data-lab="Success Criteria"]')) === 'Ten teams\nTwo weeks', 'not shown as typed');
    await page.click('[data-act="closing"]'); await page.fill('.closing [data-lab="Unplanned Work"]', 'Two outages'); await page.keyboard.press('Enter'); await until(async () => /- \*\*Unplanned Work:\*\* Two outages\n/.test(await text()), 'the summary'); await page.click('.toast:has-text("Unplanned Work saved") button'); await until(async () => /- \*\*Unplanned Work:\*\*\n/.test(await text()), 'Undo');
    await page.click('.closing [data-act="gridadd"]'); await page.keyboard.type('Golden query set'); await page.keyboard.press('Tab'); await page.keyboard.type('Vendor key late'); await page.keyboard.press('Enter'); await until(async () => /\| Golden query set *\| Vendor key late *\| *\|/.test(await text()), 'carry over: ' + (await text()).split('Carry Over')[1]);
    /* The rest of the file is as it was. */
    const said = l => /Ten teams|Two weeks|Golden query set *\| Vendor/.test(l), lean = t => t.split('\n').filter(l => !said(l) && l.trim() && !/^\|[\s|:-]*\|$/.test(l) && !/Sprint Goal:\*\*|^\| \*\*Total/.test(l)).map(l => l.replace(/\s+/g, ' ')); eq(lean(await text()), lean(file), 'something else changed');
  });
});
c('SPR30', 'two people answer one question: the second is told, keeps their words, and chooses', async (page, extra) => {
  const n = IDS.sprint, body = (text, expect) => ({heading: '1. Sprint Goal', label: 'Sprint Goal', text, expect}), goal = async () => (await spPage(n)).goal;
  await keepFile(n, async () => {
    const was = await goal(); await page.go(`#/sprint/${n}`, '.spgoal .lab'); await page.focus('.spgoal .lab'); await page.keyboard.type('Mine'); await api('PATCH', `/api/sprints/${n}/label`, body('Theirs', was)); await page.click('.dates');
    await page.waitForSelector('.spgoal .gnote'); eq(await goal(), 'Theirs', 'written over'); ok(/Theirs reads “Theirs”/.test(await textOf(page, '.spgoal .gnote')) && (await page.inputValue('.spgoal .lab')) === 'Mine', 'what was typed is gone'); await page.click('[data-act="labmine"]'); await until(async () => (await goal()) === 'Mine', 'Save mine'); await until(async () => !(await page.$('.spgoal .gnote')), 'the note stays');
  });
}, {allow: [/409/]});
c('SPR31', 'capacity: days, leave and notes in their cells, a person added and removed, each with Undo', async page => {
  const n = IDS.next_sprint, find = async p => (await spPage(n)).capacity.find(c => c.person === p);
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.cap'); await page.fill('[aria-label="Available days of @avery"]', '7'); await page.keyboard.press('Tab'); await page.keyboard.type('3'); await page.keyboard.press('Enter'); await until(async () => { const a = await find('@avery'); return a.available === '7' && a.leave === '3'; }, 'not saved: ' + JSON.stringify(await find('@avery')));
    await page.click('[data-act="capadd"]'); await page.keyboard.type('jordan'); await page.keyboard.press('Enter'); await until(() => find('@jordan'), 'not added'); await page.waitForSelector('.spt.cap td:has-text("@jordan")'); eq((await find('@avery')).available, '7', 'another row changed');
    await page.click('tr:has(td:text-is("@sam")) [data-act="caprm"]'); await until(async () => !(await find('@sam')), 'not removed'); await page.click('.toast:has-text("@sam removed") button'); await until(async () => (await find('@sam'))?.available === '6', 'Undo');
    for (const width of [820, 1000, 1360]) { await page.setViewportSize({width, height: 960}); await page.waitForTimeout(150); ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `scrolls sideways at ${width}`); }
  });
});
c('SPR32', 'the file and the template as text: saved whole, never over somebody else, and not dropped by a stray press', async page => {
  const n = IDS.sprint, text = async () => (await GET(`/api/sprints/${n}`)).text, tpl = await GET('/api/template'), open = async act => { await page.click('[data-act="srmenu"]'); await page.click(`#layer [data-act="${act}"]`); await page.waitForSelector('#astextbox'); };
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.rows'); await open('srtext'); eq(await page.inputValue('#astextbox'), await text(), 'not the file'); await page.fill('#astextbox', (await text()).replace('Backfill job', 'Backfill it all')); await page.click('#astext [data-cancel]'); ok(/not saved/.test(await textOf(page, '#ferr')) && await page.isVisible('#astextbox'), 'dropped at once');
    await page.click('#astext [type=submit]'); await until(async () => /Backfill it all/.test(await text()), 'not saved'); await until(async () => page.$('[data-was="Backfill it all"]'), 'the page does not show it');
    await open('srtext'); await page.fill('#astextbox', 'mine'); const f = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('Backfill it all', 'Theirs'), mtime: f.mtime}); await page.click('#astext [type=submit]'); await page.waitForSelector('#astextagain:not([hidden])'); ok(/Theirs/.test(await text()) && (await page.inputValue('#astextbox')) === 'mine', 'written over, or the words went'); await page.click('#astextagain'); await until(async () => /Theirs/.test(await page.inputValue('#astextbox')), 'not read again'); await page.click('#astext [data-cancel]');
    try { await open('srtemplate'); await page.fill('#astextbox', tpl.text + '\nOne more line.\n'); await page.click('#astext [type=submit]'); await until(async () => /One more line/.test((await GET('/api/template')).text), 'template'); } finally { const now = await GET('/api/template'); await api('PUT', '/api/template', {text: tpl.text, mtime: now.mtime}); }
  });
}, {allow: [/409/]});
c('SPR33', 'history in words: a change, a removal and an answer, one task put back without touching the rest, then the whole sprint', async page => {
  const n = IDS.sprint, cell = async (task, k, text) => { const r = await find(task), P = await spPage(n); await api('PATCH', `/api/sprints/${n}/cells`, {at: r.block, head: P.tables.find(t => t.block === r.block).head, cells: [{r: r.row, c: r[k + '_at'], expect: r[k === 'points' ? 'sp_raw' : k], text}]}); }, find = async t => (await spPage(n)).rows.find(r => r.task === t);
  await keepFile(n, async () => {
    /* Each step is a version of its own: a whole-file put back always takes a copy. */
    const step = async () => { const v = (await GET(`/api/sprints/${n}/history`)).versions.find(x => x.snapshot); const f = await GET(`/api/sprints/${n}`); await api('POST', `/api/sprints/${n}/restore`, {name: v.snapshot}); await api('PUT', `/api/sprints/${n}`, {text: f.text, mtime: (await GET(`/api/sprints/${n}`)).mtime}); };
    await cell('Golden query set', 'points', '3'); await step(); await cell('Golden query set', 'points', '8'); await cell('Golden query set', 'status', 'Blocked'); await api('PATCH', `/api/sprints/${n}/label`, {heading: '1. Sprint Goal', label: 'Sprint Goal', expect: '', text: 'Ship it'});
    await page.go(`#/sprint/${n}`, '.spt.rows'); await page.click('[data-act="srhist"]'); await page.waitForSelector('#histbody .hx'); const says = await textOf(page, '#histbody'); ok(/Golden query set/.test(says) && /SP\s*3→8/.test(says) && /Status\s*Not Started→Blocked/.test(says) && /Sprint Goal\s*empty→Ship it/.test(says), says); ok(/1 task changed, and more in the file/.test(await textOf(page, '[data-hv="0"]')), await textOf(page, '[data-hv="0"]'));
    /* Work done since, on the same task and another, stays. */
    await cell('Golden query set', 'reviewer', '@riley'); await cell('Backfill job', 'points', '6'); await page.click('[data-hback="0"]'); await until(async () => /nothing was put back/.test(await textOf(page, '#ferr')) || !(await page.$('.hist')), 'nothing happened');
    if (await page.$('.hist')) { await until(async () => /Backfill job/.test(await textOf(page, '#histbody')), 'not read again'); await page.click('.hx:has-text("Golden query set") [data-hback]'); }
    await until(async () => { const r = await find('Golden query set'); return r.sp_raw === '3' && r.status === 'Not Started' && r.reviewer !== undefined; }, 'not put back: ' + JSON.stringify(await find('Golden query set'))); eq((await find('Backfill job')).sp_raw, '6', 'another task was changed'); eq((await spPage(n)).goal, 'Ship it', 'the goal went');
    /* The whole sprint, which asks twice. */
    await page.click('[data-act="srhist"]'); await page.waitForSelector('#histbody .hx'); const text = (await GET(`/api/sprints/${n}`)).text; await page.click('#histall'); await until(async () => /Press again/.test(await textOf(page, '#ferr')), 'done at one press'); eq((await GET(`/api/sprints/${n}`)).text, text, 'done at one press'); await page.click('#histall'); await until(async () => (await find('Golden query set')).sp_raw === '8', 'the whole file was not put back');
    for (const width of [820, 1360]) { await page.setViewportSize({width, height: 900}); await page.click('[data-act="srhist"]'); await page.waitForSelector('#histbody .hx'); ok(await page.evaluate(() => { const d = document.querySelector('.hist').getBoundingClientRect(); return d.left >= 0 && d.right <= innerWidth && d.bottom <= innerHeight; }), `the window does not fit at ${width}`); await page.keyboard.press('Escape'); await until(async () => !(await page.$('.hist')), 'Escape'); }
  });
}, {allow: [/409/]});
c('SPR34', 'a whole sentence as a status leaves the task its room, on Home and on the Sprint page, and shows no code', async page => {
  const n = IDS.sprint, long = 'WAITING AFTER THE DEVELOPER ACCOUNT GOT CREATED<br>Then the store review', names = ['Client application deploy to the store', 'Password vault new domain'];
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`), at = f.text.indexOf('| Backfill job'); await api('PUT', `/api/sprints/${n}`, {mtime: f.mtime, text: f.text.slice(0, at) + `| ${names[0]} | @sam | @jordan | 3 | | ${long} | | |\n| ${names[1]} | @jordan | | 1 | | Supercalifragilisticexpialidociousandmore | | |\n| Renew the certificate | @sam | | 1 | | Not Started | Ask @jordan first | |\n` + f.text.slice(at)});
    for (const width of [820, 1000, 1360, 1700]) { await page.setViewportSize({width, height: 1000}); await page.go('#/home?as=jordan', '.r1.blue');
      const rows = await page.$$eval('.r1.blue', els => els.map(e => { const t = e.querySelector('.t b'), r = e.getBoundingClientRect(); return {t: t.textContent, lines: Math.round(t.getBoundingClientRect().height / parseFloat(getComputedStyle(t).lineHeight)), out: [...e.querySelectorAll('*')].some(x => x.getBoundingClientRect().right > r.right + 1), text: e.textContent}; }));
      for (const name of names) { const r = rows.find(x => x.t === name); ok(r && r.lines <= 3, `${name} takes ${r && r.lines} lines at ${width}`); } ok(!rows.some(r => r.out), `something sticks out at ${width}`); ok(!rows.some(r => /<br>/i.test(r.text)), 'code on Home');
      const part = t => /PIC|Review|Mentioned/.exec(rows.find(x => x.t === t).text.slice(t.length))[0]; eq([part(names[0]), part(names[1]), part('Renew the certificate')], ['Review', 'PIC', 'Mentioned'], 'what they are to the task');
      await page.go(`#/sprint/${n}`, '.spt.rows'); const st = await page.$$eval('.spt.rows [data-act="srstatus"]', els => els.map(e => ({t: e.textContent, out: e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > e.closest('td').getBoundingClientRect().right + 1}))); ok(!st.some(x => /<br>/i.test(x.t)), 'code on the Sprint page'); eq(st.filter(x => x.out).map(x => x.t), [], `a status leaves its column at ${width}`); }
  });
});
c('N1', 'the front page is this view, classic is one link away and back, and old addresses and bookmarks still open', async page => {
  const at = async (url, sel) => { await page.goto('about:blank'); await page.goto(BASE + url); await page.waitForSelector(sel); };
  await at('/', '#side .plist'); await at(`/calm#/sprint/${IDS.sprint}`, '.spt.rows'); eq(new URL(page.url()).pathname, '/', '/calm'); await at('/#/map', '#map .node'); await at('/#/portfolio', '.rm'); await at(`/#/project/${P().search}`, '.plan');
  await page.click('#side a:has-text("Classic view")'); await page.waitForSelector('#app-version-text'); eq(new URL(page.url()).pathname, '/classic', 'classic'); await page.click('a:has-text("New view")'); await page.waitForSelector('#side .plist'); eq(new URL(page.url()).pathname, '/', 'back');
});
c('N2', 'the version and its notes: a dot until they are read, on this browser only', async page => {
  await page.go('#/home'); await page.waitForSelector('[data-k="side-notes"]'); const now = JSON.parse(fs.readFileSync(path.join(ROOT, 'app/static/releases.json'), 'utf8')).releases[0]; ok((await textOf(page, '[data-k="side-notes"]')).includes(now.version), 'version'); ok(await page.$('.newdot'), 'no dot'); await page.click('[data-k="side-notes"]'); await page.waitForSelector('.notesdlg'); ok((await textOf(page, '.notesdlg')).includes(now.changes[0].title), 'the newest note'); ok(!(await page.$('.newdot')), 'the dot stays'); await page.keyboard.press('Escape'); await page.reload(); await page.waitForSelector('[data-k="side-notes"]'); ok(!(await page.$('.newdot')), 'the dot is back');
});
c('N3', 'the guide opens from the sidebar, scrolls, and each situation in its table is reached', async page => {
  await page.go('#/home'); eq(await page.getAttribute('#side a:has-text("How to use it")', 'href'), '/guide', 'the link'); await page.goto(`${BASE}/guide`); const links = await page.$$eval('table a[href^="#"]', els => els.map(e => e.getAttribute('href'))); ok(links.length >= 11, 'situations: ' + links.length);
  for (const width of [390, 1200]) { await page.setViewportSize({width, height: 800}); ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `scrolls sideways at ${width}`);
    for (const h of links) { await page.evaluate(() => scrollTo(0, 0)); await page.click(`table a[href="${h}"]`, {timeout: 3000}); ok(await page.evaluate(id => { const r = document.getElementById(id).getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; }, h.slice(1)), `${h} is not reached at ${width}`); } }
  ok(await page.$$eval('img', els => els.every(e => e.alt.length > 20)), 'a picture with no words for it');
});
/* ---------- live projects (amendment 24) ---------- */
const project1 = async id => (await proj(id)).project, liveOf = async id => (await proj(id)).live;
c('LP1', 'finished and live in one go: it moves to the Live tab, its plan stays on the page, and Undo takes both back', async page => {
  const id = P().usage; await page.go(`#/project/${id}`); ok(await page.isVisible('.plist .plg:has-text("In flight")'), 'Plan is not the tab a page opens on');
  await page.click('[data-act="finish"]'); await page.fill('#endnote', 'Nightly usage export'); ok(!(await page.isChecked('#endlive')), 'live is ticked for them'); await page.click('.livebox'); await page.click('#endok');
  await until(async () => { const x = await project1(id); return x.stage === 'done' && x.live_on === iso(TODAY); }, 'not finished and live');
  await page.waitForSelector('.lvhead'); ok(/Live since/.test(await textOf(page, '.lvhead')) && /Finished/.test(await textOf(page, '.lvhead')), 'the top does not say both');
  await until(async () => (await page.getAttribute('[data-k="ptab-live"]', 'aria-pressed')) === 'true' && /Usage export/.test(await textOf(page, '.plist')), 'the Live tab does not show it');
  ok(!(await page.$('.plan')), 'the old plan is open by itself'); await page.click('[data-act="built"]'); await page.waitForSelector('.built .plan'); ok(/Usage schema/.test(await textOf(page, '.built')) && await page.isVisible('.built .goalv, .built [data-k^="goal"], .built .gsec, .built textarea'), 'the plan or the goal is missing');
  await page.click('[data-k="ptab-plan"]'); ok(!/Usage export/.test(await textOf(page, '.plist')), 'finished and live is still under Plan');
  await page.click('.toast button'); await until(async () => { const x = await project1(id); return x.stage === 'planned' && x.live_on === '' && x.end_note === ''; }, 'Undo left something');
});
c('LP2', 'a project ended long ago goes live on a past day; the day can change; no longer in use sends it back, with everything in it', async page => {
  const id = P().old; await page.go(`#/project/${id}`); await page.click('[data-act="golive"]'); await page.click('#layer [data-fd="day"]'); const day = iso(add(TODAY, -3)); await pickDay(page, day); await page.click('#fm [type=submit]');
  await until(async () => (await project1(id)).live_on === day, 'not live since that day'); await page.waitForSelector('.lvhead'); eq((await project1(id)).end_note, 'Dropped for the search work.', 'how it ended');
  await page.fill('#new-log', 'Finance runs this at month end'); await page.keyboard.press('Enter'); await page.waitForSelector('.logtext'); await page.waitForSelector('.toast');
  await page.click('[data-act="livemenu"]'); await page.click('#layer [data-act="retire"], .menu [data-act="retire"]'); await page.click('#fm [type=submit]');
  await until(async () => (await project1(id)).retired_on === iso(TODAY), 'not retired'); await until(async () => (await page.getAttribute('[data-k="ptab-plan"]', 'aria-pressed')) === 'true' && /Legacy importer/.test(await textOf(page, '.plist')), 'not back under Plan');
  ok(/Finance runs this/.test(await textOf(page, '#view')) && !(await page.$('#new-log')), 'its log went, or still takes lines'); ok(/Stopped/.test(await textOf(page, '[data-k="livemenu"]')), 'does not say when it stopped');
  await page.click('[data-k="livemenu"]'); await page.click('[data-act="relive"]'); await until(async () => (await project1(id)).retired_on === '', 'not in use again');
});
c('LP3', 'live before it is finished: in both tabs, its plan first, and nothing about the plan changes', async page => {
  const id = P().search, was = await proj(id); await page.go(`#/project/${id}`); await page.click('[data-act="golive"]'); await page.click('#fm [type=submit]'); await until(async () => (await project1(id)).live_on, 'not live');
  const now = await proj(id); eq([now.phases, now.milestones, now.warnings, now.project.derived_stage], [was.phases, was.milestones, was.warnings, was.project.derived_stage], 'the plan'); ok(await page.isVisible('.plan') && !(await page.$('.foldh')), 'its plan is folded while it is still being worked');
  await page.waitForSelector('#new-log'); await page.click('[data-k="ptab-live"]'); ok(/Search revamp\s*also in Plan/.test(await textOf(page, '.plist')), 'Live tab'); await page.click('[data-k="ptab-plan"]'); ok(/Search revamp/.test(await textOf(page, '.plist')), 'Plan tab');
  await page.reload(); await page.waitForSelector('.plist'); eq(await page.getAttribute('[data-k="ptab-plan"]', 'aria-pressed'), 'true', 'the tab is not remembered');
});
c('LP4', 'something never planned here goes straight to Live, reads Live, and stays out of the Plan', async page => {
  await page.go('#/plan'); const count = await textOf(page, '.fcount'); await page.click('[data-k="ptab-live"]'); ok(/Nothing is live yet/.test(await textOf(page, '.plist')), 'the empty tab says nothing');
  await page.click('[data-act="newlive"]'); await page.fill('#fm [name=name]', 'Payroll bridge'); await page.click('#fm [type=submit]'); await page.waitForSelector('.lvhead');
  const x = (await GET('/api/projects')).find(z => z.name === 'Payroll bridge'); eq([x.live_on, x.has_plan], [iso(TODAY), false], 'stored'); ok(!/Planning/.test(await textOf(page, '#view')), 'reads Planning');
  await page.click('[data-act="built"]'); ok(!/why\?/.test(await textOf(page, '.built')), 'it is asked for a plan'); await page.click('[data-k="ptab-plan"]'); ok(!/Payroll bridge/.test(await textOf(page, '.plist')), 'it is under Plan');
  await page.go('#/plan'); eq(await textOf(page, '.fcount'), count, 'the Plan counts it'); await page.go('#/home'); ok(!/Payroll bridge/.test(await textOf(page, '#attn')), 'Home asks for something');
});
c('LP5', 'the log: a line, a change, a link, removal with Undo; two people on one line', async (page, extra) => {
  const id = P().usage; await api('PUT', `/api/projects/${id}`, {live_on: iso(TODAY)}); await page.go(`#/project/${id}`, '#new-log');
  for (const x of ['First thing', 'Second <b>thing</b>']) { await page.fill('#new-log', x); await page.keyboard.press('Enter'); await until(async () => (await textOf(page, '[data-k="log-sec"]')).includes(x), `${x} is not shown`); }
  eq((await liveOf(id)).log.map(z => [z.text, z.noted_on]), [['Second <b>thing</b>', iso(TODAY)], ['First thing', iso(TODAY)]], 'stored');
  await page.click('.logtext:has-text("First")'); await page.fill('#fm [name=text]', 'First thing, said better'); await page.fill('#fm [name=link]', 'nonsense'); await page.click('#fm [type=submit]'); await until(async () => /must start with http/.test(await textOf(page, '#ferr')), 'a bad link was taken');
  await page.fill('#fm [name=link]', 'https://chat.example.com/a'); await page.click('#fm [type=submit]'); await until(async () => (await liveOf(id)).log[1].link === 'https://chat.example.com/a', 'not changed'); await page.waitForSelector('.logrow a:has-text("chat.example.com")');
  /* Somebody else changes the line while its box is open here. */
  await page.click('.logtext:has-text("Second")'); await api('PUT', `/api/log/${(await liveOf(id)).log[0].id}`, {text: 'Theirs'}); await page.fill('#fm [name=text]', 'Mine'); await page.click('#fm [type=submit]'); await page.waitForSelector('#layer :text("Theirs")'); eq((await liveOf(id)).log[0].text, 'Theirs', 'written over'); await page.keyboard.press('Escape');
  await page.go('#/home'); await page.go(`#/project/${id}`, '.logrow'); await page.click('.logrow:has-text("Theirs") [data-act="logrm"]'); await until(async () => !/Theirs/.test(await textOf(page, '#view')), 'still shown'); await page.click('.toast button'); await until(async () => /Theirs/.test(await textOf(page, '#view')), 'Undo'); eq((await liveOf(id)).log.length, 2, 'removed for good');
}, {allow: [/409/, /422/]});
c('LP6', 'a sprint row names a live project from its tag: still extra, on the project with its hours, and back again; a deliverable takes its place', async page => {
  const n = IDS.sprint, id = P().usage; await api('PUT', `/api/projects/${id}`, {live_on: iso(TODAY)});
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`), at = f.text.indexOf('Unplanned'), rest = f.text.slice(at).replace(/^\|[ |]*\|$/m, `| ${iso(TODAY)} | Clients could not log in | Production issue | @sam | 1h 30m | Rolled back |`); ok(rest !== f.text.slice(at), 'no empty row to fill');
    await api('PUT', `/api/sprints/${n}`, {text: f.text.slice(0, at) + rest, mtime: f.mtime}); const find = async () => (await spPage(n)).rows.find(r => /^Clients/.test(r.task)), extraRows = (await spPage(n)).split.extra_rows;
    await page.go(`#/sprint/${n}`, '.spt.rows'); const row = 'tr:has([data-was="Clients could not log in"])', tag = `${row} [data-act="srlink"]`; await page.click(tag); await page.waitForSelector('#pk .ddg:has-text("Live projects")'); await page.keyboard.type('usage'); await page.keyboard.press('Enter');
    await until(async () => (await find()).project_ref === id, 'not named'); const r = await find(); ok(r.task_raw.endsWith(`[#P-${id}]`) && !r.linked, 'the file, or it counts as planned: ' + r.task_raw); eq((await spPage(n)).split.extra_rows, extraRows, 'extra rows');
    await until(async () => (await textOf(page, tag)).trim() === 'Usage export', 'the tag does not name it'); eq(await page.inputValue(`${row} [data-sc$=":task"]`), 'Clients could not log in', 'the task shows the code');
    const came = (await liveOf(id)).came_up; eq([came.count, came.hours, came.items[0].purpose], [1, 1.5, 'Production issue'], 'what came up');
    /* A rename keeps it, a deliverable replaces it, extra clears it. */
    await page.fill(`${row} [data-sc$=":task"]`, 'Clients could not sign in'); await page.click('.dates'); await until(async () => { const x = await find(); return x.task === 'Clients could not sign in' && x.project_ref === id; }, 'the rename lost it');
    const again = 'tr:has([data-was="Clients could not sign in"]) [data-act="srlink"]'; await until(async () => page.$(again), 'row'); await page.click(again); await page.keyboard.type('reindex'); await page.waitForTimeout(80); const some = await page.$('#pk [role=option] .dchip'); if (!some) { await page.fill('#pk .ddq', ''); await page.fill('#pk .ddq', 'd-'); } await page.click('#pk [role=option]:has(.dchip) >> nth=0'); await until(async () => { const x = await find(); return x.linked && x.project_ref === null; }, 'a deliverable did not replace it: ' + (await find()).task_raw);
    await page.waitForTimeout(200); await page.click(again); await page.click('#pk [role=option]:has(.xtag)'); await until(async () => (await find()).task_raw === 'Clients could not sign in', 'not plain extra again: ' + (await find()).task_raw);
    /* The project's page lists it, and its sprint is a press away. */
    await page.waitForTimeout(200); await page.click(again); await page.keyboard.type('usage'); await page.keyboard.press('Enter'); await until(async () => (await find()).project_ref === id, 'named again');
    await page.go(`#/project/${id}`, '.came'); const shown = await textOf(page, '[data-k="came-sec"]'); ok(/1 item · 1h 30m/.test(shown) && /Clients could not sign in/.test(shown) && /Production issue · Rolled back/.test(shown) && /@sam/.test(shown), shown); await page.click(`.came a:has-text("Sprint ${n}")`); await page.waitForSelector('.spt.rows');
  });
});
c('LP7', 'an enhancement: planned from the live project, each page names the other, and it blocks nothing', async page => {
  const id = P().usage; await api('PUT', `/api/projects/${id}`, {live_on: iso(TODAY)}); await page.go(`#/project/${id}`); await page.click('[data-act="planenh"]'); await page.fill('#fm [name=name]', 'Usage export filters'); await page.click('#fm [type=submit]');
  await page.waitForSelector('dt:has-text("Enhances")'); const x = (await GET('/api/projects')).find(z => z.name === 'Usage export filters'); eq([x.enhances, x.kind, x.stage], [id, 'enhancement', 'idea'], 'stored'); eq((await proj(x.id)).dependencies, [], 'a dependency was made');
  await page.click('.prop:has-text("Enhances") a.chip'); await page.waitForSelector('.enhrow:has-text("Usage export filters")'); await page.go(`#/project/${x.id}`); await page.click('[data-k="pkenh"]'); await page.click('#pk [role=option]:has-text("No project")'); await until(async () => (await project1(x.id)).enhances === null, 'not disconnected'); await page.click('.toast button'); await until(async () => (await project1(x.id)).enhances === id, 'Undo');
  /* Any project can say it later, from its menu. */
  await page.go(`#/project/${P().search}`); ok(!(await page.$('[data-k="pkenh"]')), 'asked of a project that enhances nothing'); await page.click('[data-act="pmenu"]'); await page.click('#layer [data-act="pkenh"]'); await page.waitForSelector('#pk .dd'); await page.keyboard.type('usage export'); await page.click('#pk [role=option] >> nth=0'); await until(async () => (await project1(P().search)).enhances === id, 'from the menu');
});
c('LP8', 'a live page and both tabs fit at every width, long names included, and a colleague sees a new line without a reload', async (page, extra) => {
  const id = P().usage, long = 'Client reconciliation and settlement reporting across regions'; await api('PUT', `/api/projects/${id}`, {live_on: iso(TODAY), name: long, stage: 'done', end_kind: 'finished', end_note: 'Nightly export'}); const other = await extra({dark: true}); await other.go(`#/project/${id}`, '#new-log');
  await page.go(`#/project/${id}`, '#new-log'); await page.fill('#new-log', 'https://example.com/' + 'a'.repeat(180)); await page.keyboard.press('Enter'); await other.waitForSelector('.logtext', {timeout: 6000}); await page.click('[data-act="built"]');
  for (const width of [390, 820, 1000, 1200, 1600]) { await page.setViewportSize({width, height: 900}); await page.waitForTimeout(150); ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `scrolls sideways at ${width}`); }
});
c('SPR2', 'due soon while planning: the unplanned deliverable, and + Add row writes a linked row', async page => {
  await keepFile(IDS.next_sprint, async () => {
    await page.go(`#/sprint/${IDS.next_sprint}`, '#duesoon');
    const t = await textOf(page, '#duesoon');
    ok(/Token audit/.test(t) && /1 deliverable in no sprint/.test(t) && /Type scale/.test(t), 'due soon: ' + t.slice(0, 300));
    ok(/Tokens in the design kit/.test(t), 'checkpoint a week after is not listed');
    await page.click(`[data-act="sraddref"][data-d="${D().typescale}"]`);
    await until(async () => (await spPage(IDS.next_sprint)).rows.some(r => r.ref === D().typescale), 'no linked row');
    await until(async () => !(await page.$(`[data-act="sraddref"][data-d="${D().typescale}"]`)), 'still offered after planning it');
    ok(/all planned/.test(await textOf(page, `[data-k="ds-${Q().audit}"]`)), 'Token audit not all planned');
  });
});
c('SPR3', 'during the sprint: glance band, linked/extra bar, rows under their project, at risk', async page => {
  await page.go('#/home', '#attn');
  eq(await page.getAttribute('[data-k="nav-sprint"]', 'href'), '#/sprint', 'sidebar Sprint is not the calm page');
  await page.click('[data-k="nav-sprint"]'); await page.waitForSelector('.sigband.s4');
  ok(new RegExp(`Sprint ${IDS.sprint}`).test(await textOf(page, 'h1')), 'the running sprint is not the default');
  ok(/^2\s*\/10/.test((await textOf(page, '[data-k="sp-done"] .big')).trim()), 'SP done: ' + await textOf(page, '[data-k="sp-done"]'));
  eq((await textOf(page, '[data-k="sp-risk"] .big')).trim(), '1', 'at risk count');
  ok(/10 SP toward projects · 0 SP extra/.test(await textOf(page, '.lleg')), 'bar legend');
  const secs = await page.$$eval('.sptab[data-sec]', ss => ss.map(s => [s.querySelector('h2').firstChild.textContent, [...s.querySelectorAll('tr.grp b')].map(b => b.textContent)]));
  eq(secs, [['Product Work', ['Search revamp', 'Design tokens']], ['Enablement / Platform Work', []], ['Unplanned / Interrupt Work', []]], 'three sections, projects as parents');
  ok(/at risk/.test(await textOf(page, 'tr:has([data-was="Backfill job"]) .dchip')), 'Backfill not at risk');
  ok(!/at risk/.test(await textOf(page, 'tr:has([data-was="Golden query set"]) .dchip')), 'Golden not on track');
  ok(/Index rebuild/.test(await textOf(page, '#touches')), 'phases touched');
  eq(await page.getAttribute('[data-k="speditor"]', 'href'), `/classic#/sprint/${IDS.sprint}`, 'Open in classic');
  await page.click('[data-smode="planning"]'); await page.waitForSelector('[data-act="sradd"]');
  ok(/mode=planning/.test(await page.evaluate(() => location.hash)), 'mode not in the link');
});
c('SPR7', 'subtasks: drawn under the task, one line written at a time, the rest of the cell as it was', async page => {
  const n = IDS.next_sprint;
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`), cell = 'Upgrade CI runners<br>  ☐ Move the cache<br>    ☑ New image';
    await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('Upgrade CI runners', cell), mtime: f.mtime});
    const raw = async () => (await spPage(n)).rows.find(r => /^Upgrade CI/.test(r.task)).task_raw;
    const before = await raw();
    await page.go(`#/sprint/${n}`, '.sub');
    eq(await page.$$eval('[data-sub]', els => els.map(e => e.value)), ['Move the cache', 'New image'], 'subtasks drawn');
    ok(!/<br/.test(await page.inputValue('[data-was="Upgrade CI runners"]')), 'raw markup in the task box');
    /* Two lines of one cell, one straight after the other: neither write loses the other's. */
    await page.fill('[data-was="Upgrade CI runners"]', 'Upgrade CI'); await page.fill('[data-was="Move the cache"]', 'Move both caches'); await page.keyboard.press('Tab');
    await until(async () => await raw() === before.replace('Upgrade CI runners', 'Upgrade CI').replace('Move the cache', 'Move both caches'), 'cell after two edits');
    await page.click('.dates'); await page.check('[data-subtick] >> nth=0');
    await until(async () => /☑ Move both caches<br>    ☑ New image/.test(await raw()), 'tick, or the nesting under it, lost');
    await page.hover('tr:has([data-was="Verify counts"])'); await page.click('tr:has([data-was="Verify counts"]) [data-act="srsub"]');
    await page.waitForFunction(() => document.activeElement && document.activeElement.matches('[data-draft]'));
    await page.keyboard.type('Compare totals'); await page.keyboard.press('Enter');
    await until(async () => { const r = (await spPage(n)).rows.find(x => x.task === 'Verify counts'); return r.ref === D().backfill && r.subtasks.length === 1 && r.subtasks[0].text === 'Compare totals' && r.subtasks[0].done === false; }, 'subtask not added');
  });
});
/* Both forced, not waited for: the page redrawn while a save is on its way, and a
   read asked for before a save that is answered after it. */
const withSubtask = (n, fn) => keepFile(n, async () => {
  const f = await GET(`/api/sprints/${n}`);
  await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('Upgrade CI runners', 'Upgrade CI runners<br>  ☐ Move the cache'), mtime: f.mtime});
  await fn(async status => { const P = await spPage(n), r = P.rows.find(x => /^Golden/.test(x.task)); await api('PATCH', `/api/sprints/${n}/cells`, {at: r.block, head: P.tables.find(t => t.block === r.block).head, cells: [{r: r.row, c: r.status_at, expect: r.status, text: status}]}); });
});
c('SPR10', 'a redraw while a tick is being saved keeps the tick', async page => {
  const n = IDS.next_sprint;
  await withSubtask(n, async live => {
    await page.go(`#/sprint/${n}`, '.sub');
    await page.route('**/cells', async r => { await new Promise(ok => setTimeout(ok, 900)); await r.continue(); });
    await page.click('[data-subtick]'); await live('Blocked');
    await until(async () => /Blocked/.test(await textOf(page, 'tr:has([data-was="Golden set review"])')), 'the live write was not drawn');
    ok(await page.$eval('[data-subtick]', e => e.checked), 'the redraw took the tick back');
    await until(async () => (await spPage(n)).rows.some(r => r.subtasks.some(z => z.done)), 'tick not saved');
    await page.unrouteAll({behavior: 'ignoreErrors'});
  });
});
c('SPR11', 'a read answered late does not get the next edit refused', async page => {
  const n = IDS.next_sprint;
  await withSubtask(n, async live => {
    await page.go(`#/sprint/${n}`, '.sub');
    let held = null, k = 0; await page.route(`**/api/sprints/${n}/page`, async r => { const first = k++ === 0, res = await r.fetch(); if (first) await new Promise(ok => { held = ok; }); await r.fulfill({response: res}); });
    await live('Blocked'); await until(async () => held, 'no read to hold');
    const name = async (a, b) => { await page.fill(`[data-sc$=":task"][data-was="${a}"]`, b); await page.click('.sphead .dates'); await until(async () => (await spPage(n)).rows.some(r => r.task === b), `“${b}” was refused or lost`); };
    await name('Upgrade CI runners', 'Upgrade CI'); await page.waitForTimeout(300);
    held(); await page.waitForTimeout(200);
    await name('Upgrade CI', 'Upgrade CI once more');
    await page.unrouteAll({behavior: 'ignoreErrors'});
  });
});
const focused = page => page.evaluate(() => { const a = document.activeElement; return a ? a.dataset.newrow !== undefined ? 'new' : a.dataset.draft !== undefined ? 'draft' : (a.dataset.sc || '').split(':')[3] || (a.dataset.sub ? 'sub' : a.dataset.act || a.className) : ''; });
c('SPR12', 'a sprint planned from the keyboard alone: tasks, subtasks, PIC, SP, status', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), T = t => page.keyboard.type(t);
  const row = async name => (await spPage(n)).rows.find(r => r.task === name);
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.rows'); await page.focus('[data-was="Verify counts"]');
    /* No waiting between keys: a person does not wait for a save. */
    await K('Enter'); eq(await focused(page), 'draft', 'Enter on a task');
    await T('Pull the numbers'); await K('Enter'); await T('Compare them'); await K('Enter'); await T('Write it up'); await K('Enter'); await K('Enter');
    eq(await focused(page), 'pic', 'Enter on an empty subtask'); await K('Enter'); eq(await focused(page), 'sp', 'Enter on PIC'); await T('8'); await K('Enter'); eq(await focused(page), 'srstatus', 'Enter on SP');
    await until(async () => { const r = await row('Verify counts'); return r.subtasks.map(z => z.text).join() === 'Pull the numbers,Compare them,Write it up' && r.subtasks.every(z => z.done === false && z.depth === 1) && r.sp_raw === '8' && r.ref === D().backfill; }, 'subtasks or SP not written');
    /* Shift+Enter: a blank row at once, whatever the row it came from serves. */
    await page.focus('[data-was="Verify counts"]'); await K('Shift+Enter'); eq(await focused(page), 'new', 'Shift+Enter on a linked task'); ok(!(await page.$('#pk .dd')), 'a picker opened');
    await T('Publish the counts'); await K('Enter'); eq(await focused(page), 'draft', 'Enter on a new task'); await T('Tell the team');
    await K('Shift+Enter'); eq(await focused(page), 'new', 'Shift+Enter on a subtask'); await T('Close the ticket'); await K('Shift+Enter'); await K('Escape');
    await until(async () => { const r = await row('Publish the counts'), z = await row('Close the ticket'); return r && z && !r.linked && !z.linked && r.subtasks.length === 1 && r.subtasks[0].text === 'Tell the team'; }, 'a task or its subtask is missing');
    /* An abandoned subtask leaves nothing in the file. */
    const before = (await GET(`/api/sprints/${n}`)).text; await page.focus('[data-was="Golden set review"]'); await K('Enter'); await K('Escape'); await K('Enter'); await K('Tab'); await page.waitForTimeout(250);
    eq((await GET(`/api/sprints/${n}`)).text, before, 'an empty subtask was written'); ok(!(await page.$('[data-draft]')), 'the empty line stayed');
    await page.focus('[data-was="Verify counts"]'); await K('ArrowDown'); eq(await focused(page), 'sub', 'the arrows do not move');
  });
});
c('SPR14', 'a subtask left half way is saved, though a redraw was waiting for the box', async page => {
  const n = IDS.next_sprint;
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.rows'); await page.focus('[data-was="Upgrade CI runners"]'); await page.keyboard.press('Enter'); await page.keyboard.type('Half way');
    /* Somebody else's write lands while the caret is in the box: its redraw waits for the caret to leave. */
    const P = await spPage(n), r = P.rows.find(x => /^Golden/.test(x.task)), read = page.waitForResponse(x => /sprints\/\d+\/page$/.test(x.url()));
    await api('PATCH', `/api/sprints/${n}/cells`, {at: r.block, head: P.tables.find(t => t.block === r.block).head, cells: [{r: r.row, c: r.status_at, expect: r.status, text: 'Blocked'}]});
    await read; await page.waitForTimeout(250); await page.click('.dates');
    await until(async () => (await spPage(n)).rows.find(x => x.task === 'Upgrade CI runners').subtasks.map(z => z.text).join() === 'Half way', 'what was typed was not saved');
    ok(!(await page.$('[data-draft]')), 'the box stayed open');
  });
});
c('SPR15', 'the tag in front of a task links it, changes the link, or makes it extra again', async page => {
  const n = IDS.next_sprint, row = async () => (await spPage(n)).rows.find(r => /^Upgrade CI/.test(r.task)), tag = 'tr:has([data-was="Upgrade CI runners"]) [data-act="srlink"]';
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`);
    await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('Upgrade CI runners', 'Upgrade CI runners<br>  ☐ Move the cache').replace('| Fix flaky login test | @sam |  | 1 | LOW | Done | |', `| Fix flaky login test | @sam |  | 1 | LOW | Done | D-${D().golden} |`), mtime: f.mtime});
    const was = (await row()).task_raw, names = () => page.$$eval('#pk .ddl button', bs => bs.map(b => (b.querySelector('.back') ? 'All projects' : [...b.querySelector('.pkn').childNodes].find(x => x.nodeType === 3).textContent)));
    await page.go(`#/sprint/${n}`, '.spt.rows');
    await page.click(tag); await page.waitForSelector('#pk .linkpick'); ok(!/extra work/.test(await textOf(page, '#pk .ddl')), 'an extra row is offered extra');
    eq(await names(), ['Search revamp', 'Design tokens'], 'projects first, soonest phase end first');
    await page.click('#pk .ddl button:has-text("Search revamp")'); eq(await names(), ['All projects', 'Backfill job', 'Golden query set'], 'inside a project');
    eq(await page.$$eval('#pk .ddg', gs => gs.map(g => g.firstChild.textContent)), ['Index rebuild', 'Relevance harness'], 'grouped by phase'); ok(/phase ended \d+ days ago/.test(await textOf(page, '#pk .ddg')), 'no due note');
    await page.click('#pk .ddl button:has-text("Golden query set")');
    await until(async () => (await row()).ref === D().golden, 'not linked');
    eq((await row()).task_raw, was.replace('Upgrade CI runners', `Upgrade CI runners [#D-${D().golden}]`), 'more than the link changed');
    await page.waitForSelector('tr.grp:has-text("Search revamp") ~ tr:has([data-was="Upgrade CI runners"]) button.dchip');
    /* Linked: it opens on that project, with the way out of it on top and extra work above all; typing looks everywhere. */
    await page.click(tag); eq(await names(), ["No deliverable, it's extra work", 'All projects', 'Backfill job', 'Golden query set'], 'opened on its own project');
    ok(/Golden/.test(await textOf(page, '#pk [aria-selected=true]')), 'the present link is not marked');
    await page.keyboard.press('Backspace'); ok(/Design tokens/.test((await names()).join()), 'no way back to the projects');
    await page.keyboard.type('scale'); eq(await names(), ['Type scale'], 'the filter does not look across projects'); ok(/Design tokens · Token audit/.test(await textOf(page, '#pk .ddl')) && /not planned/.test(await textOf(page, '#pk .ddl')), 'no project or due note on a hit');
    await page.keyboard.press('Enter');
    await until(async () => { const r = await row(); return r.ref === D().typescale && r.refs.length === 1; }, 'the old link stayed, or the new one is missing');
    await page.waitForSelector('tr.grp:has-text("Design tokens")');
    await page.click(tag); await page.click('#pk .ddl button:has-text("No deliverable")');
    await until(async () => (await row()).task_raw === was, 'unlinking did not give back what was there');
    /* The keyboard alone: into a project, down, and take it. */
    await until(async () => await page.$(tag + '.xtag'), 'not drawn as extra'); await page.focus(tag); for (const k of ['Enter', 'ArrowDown', 'ArrowRight']) await page.keyboard.press(k); eq(await names(), ['All projects', 'Spacing inventory', 'Type scale'], 'by key into Design tokens');
    await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); await until(async () => (await row()).ref === D().typescale, 'not linked by key'); await until(async () => /linked to/.test(await textOf(page, '.toast')), 'no toast');
    await page.click('.toast button'); await until(async () => (await row()).task_raw === was, 'Undo did not unlink'); await page.waitForSelector(tag + '.xtag'); await page.click(tag); await page.keyboard.type('type sc'); await page.keyboard.press('Enter'); await until(async () => (await row()).ref === D().typescale, 'not linked again');
    await page.waitForSelector('tr.grp:has-text("Design tokens")'); await page.click(tag); await page.click('#pk .ddl button:has-text("No deliverable")'); await until(async () => (await row()).ref === null, 'not unlinked'); await until(async () => /extra work now/.test(await textOf(page, '.toast')), 'no toast');
    await page.click('.toast button'); await until(async () => (await row()).ref === D().typescale, 'Undo did not link it again');
    ok(!(await page.$('tr:has([data-was="Fix flaky login test"]) [data-act="srlink"]')) && await page.$('tr:has([data-was="Fix flaky login test"]) span.dchip'), 'a link in another column is offered here');
  });
});
c('SPR13', 'remove a task or a subtask, by key or by button, each with Undo; the plan is not touched', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), names = async () => (await spPage(n)).rows.map(r => r.task);
  await keepFile(n, async () => {
    const all = await names(), text = (await GET(`/api/sprints/${n}`)).text, plan = JSON.stringify((await phaseRow(P().search, Q().index)).deliverables);
    await page.go(`#/sprint/${n}`, '.spt.rows');
    await page.click('tr:has([data-was="Verify counts"]) [data-act="srrm"]');
    await until(async () => (await names()).join() === all.filter(x => x !== 'Verify counts').join(), 'a linked row is still there');
    eq(JSON.stringify((await phaseRow(P().search, Q().index)).deliverables), plan, 'the deliverable changed');
    /* Straight on to the next row, which has moved up: the edit follows the task, not the place. */
    await page.waitForFunction(() => !document.querySelector('#view').inert); await page.fill('[data-was="Upgrade CI runners"]', 'Upgrade CI'); await page.click('.dates');
    await until(async () => (await names()).join() === 'Golden set review,Upgrade CI,Fix flaky login test', 'the edit landed on another row');
    await page.focus('[data-was="Fix flaky login test"]'); await K('Control+A'); await K('Backspace'); ok((await names()).includes('Fix flaky login test'), 'clearing the text removed the row'); await K('Backspace');
    await until(async () => !(await names()).includes('Fix flaky login test'), 'Backspace on an empty extra row did not remove it');
    await page.click('.toast button'); await until(async () => (await names()).includes('Fix flaky login test'), 'Undo did not bring it back');
    /* Subtasks, by both ways. */
    await page.focus('[data-was="Upgrade CI"]'); for (const s of ['One', 'Two', 'Three']) { await K('Enter'); await page.keyboard.type(s); }
    await page.click('.dates'); const subs = async () => (await spPage(n)).rows.find(r => r.task === 'Upgrade CI').subtasks.map(z => z.text).join();
    await until(async () => await subs() === 'One,Two,Three', 'subtasks not written: ' + await subs());
    await page.focus('[data-was="Two"]'); await K('Control+A'); await K('Backspace'); await K('Backspace'); await page.click('.sub:has([data-was="Three"]) .rx');
    await until(async () => await subs() === 'One', 'subtasks not removed');
    /* The last row of a table can go too, and the table still takes a new one. */
    for (const x of await names()) { await page.click(`tr:has([data-was="${x}"]) [data-act="srrm"]`); await until(async () => !(await names()).includes(x), x + ' not removed'); await page.waitForFunction(() => !document.querySelector('#view').inert); }
    ok(/Nothing here yet/.test(await textOf(page, '.sptab[data-sec]')), 'the section is not drawn empty');
    await page.click('[data-act="sradd"]'); await page.keyboard.type('Start again'); await K('Tab'); await until(async () => (await names()).join() === 'Start again', 'cannot add to an emptied table');
    ok(text.split('\n').length - (await GET(`/api/sprints/${n}`)).text.split('\n').length <= all.length, 'more than the rows went');
  });
});
c('SPR8', 'unplanned work can be added during the sprint, in its own section', async page => {
  await keepFile(IDS.sprint, async () => {
    await page.go(`#/sprint/${IDS.sprint}`, '.sigband');
    await page.click('.sptab[data-sec]:has(h2:has-text("Unplanned")) [data-act="sradd"]'); eq(await focused(page), 'new', 'the caret is not in the new row');
    await page.keyboard.type('Customer outage'); await page.click('.dates');
    await until(async () => { const P = await spPage(IDS.sprint), s = P.sections[2]; return s.extra.length === 1 && P.rows[s.extra[0]].task === 'Customer outage'; }, 'not in the unplanned table');
  });
});
c('SPR17', 'people are tagged: names offered in the PIC cell and at an @ in a task, shares left as written', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), T = t => page.keyboard.type(t), row = async t => (await spPage(n)).rows.find(r => r.task.startsWith(t)), box = t => `tr:has([data-was^="${t}"]) [data-sc$=":pic"]`, open = () => page.$('#mention');
  await keepFile(n, async () => {
    const f = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('| Upgrade CI runners | @riley |', '| Upgrade CI runners |  |'), mtime: f.mtime});
    await page.go(`#/sprint/${n}`, '.spt.rows'); await until(async () => (await page.$$('.cw mark')).length === 3, 'names are not marked');
    /* Empty: everybody is offered, and the keys still belong to the cell until one is chosen. */
    await page.click(box('Upgrade')); await page.waitForSelector('#mention'); eq(await page.$$eval('#mention button', bs => bs.length), 4, 'the directory');
    await K('Enter'); eq(await focused(page), 'sp', 'Enter on an offer nobody chose from'); ok(!(await open()), 'the list stayed open'); await K('Shift+Tab'); await page.waitForSelector('#mention');
    await K('ArrowDown'); await K('Enter'); eq(await page.inputValue(box('Upgrade')), '@avery ', 'picked from the empty cell');
    /* A share, then a second person without an @, who is offered without the first. */
    await T('60%'); ok(!(await open()), 'a list over a share'); await T(' j'); await page.waitForSelector('#mention'); await K('Tab'); eq(await focused(page), 'pic', 'Tab left the cell instead of picking'); await T('40%');
    eq(await page.inputValue(box('Upgrade')), '@avery 60% @jordan 40%', 'text'); await K('Enter'); eq(await focused(page), 'sp', 'Enter with the list shut');
    await until(async () => (await row('Upgrade')).pic === '@avery 60% @jordan 40%', 'not saved as typed');
    ok((await GET('/api/mine?handle=jordan')).rows.some(r => /Upgrade CI/.test(r.task)), 'the row is not on jordan\'s list');
    /* Shares that do not add up are said, and not when they do. */
    await page.click('.dates'); ok(!(await page.$('.picw')), 'a good split is flagged');
    await page.fill(box('Upgrade'), '@avery 60% @jordan 30%'); await page.click('.dates'); await until(async () => /90%, not 100%/.test(await textOf(page, 'tr:has([data-was^="Upgrade"]) .picw')), 'a bad split is not flagged');
    /* In a task and in a subtask, at an @ and only there. Escape shuts the list and keeps the edit. */
    await page.click('[data-was="Fix flaky login test"]'); await K('End'); await T(' sam'); ok(!(await open()), 'a list without an @'); await T(' @ri'); await page.waitForSelector('#mention'); await K('Escape'); ok(!(await open()), 'Escape did not shut the list'); eq(await focused(page), 'task', 'Escape left the box');
    await T('l'); await page.waitForSelector('#mention'); await K('Enter'); eq(await focused(page), 'task', 'Enter did more than pick'); await K('Enter'); eq(await focused(page), 'draft', 'the next Enter'); await T('Ask @sa'); await page.waitForSelector('#mention'); await page.click('#mention button'); await K('Enter'); await K('Escape');
    await until(async () => { const r = await row('Fix flaky'); return r.task === 'Fix flaky login test sam @riley' && r.subtasks.map(z => z.text).join() === 'Ask @sam'; }, 'names in a task or subtask not saved');
  });
});
c('SPR18', 'a long task is all there: wrapped at every width, one line of the file, the arrows go through its lines first', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), long = 'Verify that the document counts in the rebuilt index match the source system for every connector, including the archived spaces that the vendor export leaves out by default', sub = 'Move the build cache to the new volume and check that a cold build still finishes inside the ten minutes we promised the team in March', word = 'customer_lifetime_value_v2_'.repeat(4);
  await keepFile(n, async () => {
    /* One unbroken word too: the Capacity table names the open rows, and it pushed the page wide. */
    const f = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('Verify counts', `Rename ${word}`).replace('Upgrade CI runners |', `${long}<br>  ☐ ${sub} |`).replace('| @riley |', '| @riley 50% @sam 30% @avery 20% |'), mtime: f.mtime});
    for (const width of [1000, 1100, 1200, 1300, 1360, 1600]) for (const mode of ['planning', 'during']) {
      await page.setViewportSize({width, height: 960}); await page.go(`#/sprint/${n}?mode=${mode}`, '.spt.rows');
      eq(await page.$$eval('.spt.rows .scell', els => els.filter(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1).map(e => e.value)), [], `cut off at ${width}`);
      ok(await page.$eval(`[data-was="${long}"]`, e => e.clientHeight > 50 && e.clientWidth > 200), `the long task is not wrapped, or a ribbon, at ${width}`);
      ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.spt.rows')].every(t => t.scrollWidth <= t.parentNode.clientWidth)), `the page scrolls sideways at ${width}`);
    }
    await page.setViewportSize({width: 1360, height: 960}); const box = `[data-was="${long}"]`, at = () => page.evaluate(() => document.activeElement.dataset.was);
    await page.focus('[data-was="Golden set review"]'); await K('ArrowDown'); eq(await at(), long, 'down into it'); await K('ArrowDown'); eq(await at(), long, 'left from the first of its lines');
    for (let i = 0; i < 12 && await at() === long; i++) await K('ArrowDown'); eq(await at(), sub, 'down out of its last line'); await K('ArrowUp'); eq(await at(), long, 'back up'); await K('ArrowUp'); eq(await at(), long, 'up left from the last of its lines');
    /* Grows with the typing, and what is pasted comes in as one line. */
    const tall = await page.$eval(box, e => e.clientHeight); await K('Control+End');
    await page.evaluate(() => { const d = new DataTransfer(); d.setData('text/plain', ' and then\n  report\r\nwhat is missing, connector by connector, to the vendor'); document.activeElement.dispatchEvent(new ClipboardEvent('paste', {clipboardData: d, bubbles: true, cancelable: true})); });
    ok(await page.$eval(box, (e, tall) => e.clientHeight > tall && e.scrollHeight <= e.clientHeight + 1 && !/\n/.test(e.value), tall), 'it did not grow, or took a line break'); await page.click('.dates');
    await until(async () => (await spPage(n)).rows.some(r => r.task === long + 'and then report what is missing, connector by connector, to the vendor' && r.subtasks.length === 1), 'the pasted text was not saved as one line');
  });
});
c('SPR19', 'a Total row: the file says what it sums, it follows the typing, is no task, and can be taken away and added', async page => {
  const n = IDS.next_sprint, K = k => page.keyboard.press(k), text = async () => (await GET(`/api/sprints/${n}`)).text, tot = '.tot td.n', names = async () => (await spPage(n)).rows.map(r => r.task), last = async () => (await text()).split('\n').filter(l => /Total\*{0,2} *\|/.test(l))[0].split('|').map(x => x.trim());
  await keepFile(n, async () => {
    const all = await names(); await page.go(`#/sprint/${n}`, '.tot');
    eq((await page.$$('.tot')).length, 1, 'one table has tasks and a Total'); ok(/Σ 10/.test(await textOf(page, tot)), 'sum: ' + await textOf(page, tot)); ok(/^10 SP in this sprint/.test(await textOf(page, '.lleg')), 'the whole sprint');
    ok(!(await page.$('.tot [data-act="srlink"], .tot [data-act="srrm"], .tot textarea, .tot input')) && !all.includes('Total'), 'the Total is drawn as a task'); eq((await textOf(page, '.sptab[data-sec] .cnt')), '4', 'the Total is counted');
    /* As it is typed, before any save; what is not a plain number is left out and said so. */
    const sp = 'tr:has([data-was="Upgrade CI runners"]) [data-sc$=":sp"]'; await page.fill(sp, '6.5'); ok(/Σ 12.5/.test(await textOf(page, tot)), 'not live: ' + await textOf(page, tot));
    await page.fill(sp, '3h'); ok(/Σ 6 *1 skipped/.test(await textOf(page, tot)), 'skipped: ' + await textOf(page, tot)); await page.fill(sp, '6'); await K('Enter');
    await until(async () => /^12 SP in this sprint/.test(await textOf(page, '.lleg')), 'the sprint total waits for the caret to leave'); await until(async () => (await last())[4] === '12', 'the file has another sum'); await page.click('.dates');
    /* Which columns, as the classic menu writes it. */
    await page.click('[data-act="srtotal"]'); await page.click('.menu button:has-text("Stop summing SP")'); await until(async () => (await last())[4] === '', 'still summed'); await page.waitForSelector('.tot [data-act="srsum"]'); await page.click('.tot [data-act="srsum"]'); await until(async () => (await last())[4] === '12', 'not summed again');
    await until(async () => /Σ 12/.test(await textOf(page, tot)), 'sum not drawn again');
    const before = await text(); await page.click('.tot [data-act="srtotrm"]'); await page.waitForSelector('[data-act="srtotadd"]'); eq(await names(), all, 'the tasks changed with the Total'); ok(!(await page.$('.tot')), 'still drawn');
    await page.click('.toast button'); await page.waitForSelector('.tot'); await page.click('.tot [data-act="srtotrm"]'); await page.waitForSelector('[data-act="srtotadd"]');
    await page.click('[data-act="srtotadd"]'); await page.waitForSelector('.tot'); eq((await last()).slice(1, 6), ['**Total**', '', '', '12', ''], 'what classic writes');
    eq(await text(), before, 'taking it away and adding it back did not end where it began');
    /* Left plain by the classic view, it is still no task, and Add total makes it one again. */
    const f = await GET(`/api/sprints/${n}`); await api('PUT', `/api/sprints/${n}`, {text: f.text.replace('| **Total** ', '| Total     '), mtime: f.mtime}); await page.waitForSelector('[data-act="srtotadd"]'); eq(await names(), all, 'a plain Total is a task');
    await page.click('[data-act="srtotadd"]'); await until(async () => (await text()) === before, 'a second Total row, or another label');
    /* A row added goes above it. */
    await page.click('[data-act="sradd"]'); await page.keyboard.type('Above the line'); await page.click('.dates'); await until(async () => (await names()).includes('Above the line'), 'not added'); ok((await text()).indexOf('Above the line') < (await text()).indexOf('**Total** |'), 'below the Total');
  });
});
c('SPR9', 'the title is the way to another sprint', async page => {
  await page.go(`#/sprint/${IDS.sprint}`, '.sigband');
  await page.click('[data-act="sppick"]');
  const opts = await page.$$eval('#pk .ddl button', bs => bs.map(b => b.textContent.replace(/\s+/g, ' ').trim()));
  ok(opts.length === 2 && /^Sprint 2.*next$/.test(opts[0]) && /^Sprint 1.*current$/.test(opts[1]), 'options: ' + opts.join(' | '));
  await page.click('#pk .ddl button >> nth=0'); await page.waitForSelector('#duesoon');
  ok(/Sprint 2/.test(await textOf(page, 'h1')) && /sprint\/2/.test(await page.evaluate(() => location.hash)), 'did not open Sprint 2');
  await page.focus('[data-act="sppick"]'); await page.keyboard.press('Enter'); await page.waitForSelector('#pk .dd');
  await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); await page.waitForSelector('.sigband');
  ok(/Sprint 1/.test(await textOf(page, 'h1')), 'the keyboard did not open Sprint 1');
});
c('SPR4', 'capacity: available days beside the names of open rows, no SP per person', async page => {
  await page.go(`#/sprint/${IDS.next_sprint}`, '.spt.cap');
  const rows = await page.$$eval('.spt.cap tbody tr', trs => trs.map(tr => [...tr.cells].map(c => c.textContent.replace(/\s+/g, ' ').trim())));
  eq(rows, [['@sam', '6', '3', '', 'Verify counts', ''], ['@avery', '10', '', '', 'Golden set review', ''], ['@riley', '9', '', '', 'Upgrade CI runners', '']], 'capacity rows');
  ok(!/SP/.test(await textOf(page, '.spt.cap')), 'an SP figure per person');
});
c('SPR5', 'cells: type while a live write lands, nothing redraws over the box; status from the picker', async page => {
  await keepFile(IDS.next_sprint, async () => {
    await page.go(`#/sprint/${IDS.next_sprint}`, '.spt');
    const P = await spPage(IDS.next_sprint), ci = P.rows.find(r => r.task === 'Upgrade CI runners'), vc = P.rows.find(r => r.task === 'Verify counts');
    const box = `[data-was="Upgrade CI runners"]`;
    await page.click(box); await page.keyboard.press('End'); await page.keyboard.type(' on arm');
    const head = P.tables.find(t => t.block === vc.block).head;
    await api('PATCH', `/api/sprints/${IDS.next_sprint}/cells`, {at: vc.block, head, cells: [{r: vc.row, c: vc.status_at, expect: vc.status, text: 'Blocked'}]});
    await page.waitForTimeout(700);
    eq(await page.inputValue(box), 'Upgrade CI runners on arm', 'the box was redrawn under the caret');
    ok(await page.evaluate(s => document.activeElement === document.querySelector(s), box), 'focus lost');
    await page.keyboard.press('Tab');
    await until(async () => (await spPage(IDS.next_sprint)).rows.some(r => r.task === 'Upgrade CI runners on arm' && r.block === ci.block && r.row === ci.row), 'task cell not saved');
    await page.click('.sphead .dates');   /* Tab put the caret in the PIC box; the redraw waits until it leaves the table */
    await until(async () => /Blocked/.test(await textOf(page, `tr:has([data-was="Verify counts"])`)), 'live write not drawn after focus left');
    const sp = `[data-sc="${vc.block}:${vc.row}:${vc.points_at}:sp"]`;
    await page.fill(sp, '5'); await page.keyboard.press('Tab');
    await until(async () => (await spPage(IDS.next_sprint)).rows.find(r => r.task === 'Verify counts').sp_raw === '5', 'SP not saved');
    await page.click(`tr:has([data-was="Verify counts"]) [data-act="srstatus"]`); await page.fill('#pk .ddq', 'Testing'); await page.keyboard.press('Enter');
    await until(async () => (await spPage(IDS.next_sprint)).rows.find(r => r.task === 'Verify counts').status === 'Testing', 'status not saved');
  });
});
c('SPR6', 'new sprint copies the ticked unfinished rows; the ended file is byte-identical', async page => {
  const before = (await GET(`/api/sprints/${IDS.next_sprint}`)).text;
  await page.go(`#/sprint/${IDS.sprint}`, '.sigband');
  await page.click('[data-act="srnew"]'); await page.waitForSelector('#nsp');
  const listed = await page.$$eval('#nsp .ck', ls => ls.map(l => l.textContent.replace(/\s+/g, ' ').trim()));
  eq(listed.length, 3, 'unfinished rows listed: ' + listed.join(' | '));
  ok(listed.every(t => !/Fix flaky login test/.test(t)), 'a done row was offered');
  ok(await page.$$eval('#nsp [data-carry]', bs => bs.every(b => b.checked)), 'not all ticked');
  await page.uncheck('#nsp .ck:has-text("Upgrade CI runners") input');
  ok(/with 2 rows/.test(await textOf(page, '#nsgo')), 'button count');
  await page.click('#nsgo');
  await page.waitForFunction(n => location.hash.startsWith('#/sprint/' + n), IDS.next_sprint + 1);
  const made = await spPage(IDS.next_sprint + 1);
  eq(made.rows.map(r => [r.task, r.pic, r.sp_raw, r.priority, r.status, r.ref]),
     [['Verify counts', '@sam', '3', 'HIGH', 'Not Started', D().backfill], ['Golden set review', '@avery', '2', 'MEDIUM', 'Not Started', D().golden]], 'copied rows');
  eq((await GET(`/api/sprints/${IDS.next_sprint}`)).text, before, 'the ended sprint was written to');
  eq(made.mode, 'planning', 'the new sprint does not open in planning');
});

/* ----- Issues (amendment 7): over ui_server's pretend hosts ----- */
const REPOS = [{provider: 'github', owner: 'acme', repo: 'search-service', label: 'Search', token: 'secret-one'}, {provider: 'gitlab', owner: 'data', repo: 'etl'}, {provider: 'forgejo', owner: 'ops', repo: 'runbooks', base_url: 'https://git.example.test'}];
const setRepos = repos => api('PUT', '/api/issues/repos', {repos: REPOS.filter(r => !repos || repos.includes(r.repo))});
const onIssues = {page: {issues: true}};
/* Every element that hides what runs over it, and every line that is cut short. */
const clipped = page => page.evaluate(() => [document.documentElement.scrollWidth > innerWidth ? 'the page scrolls sideways' : '',
  ...[...document.querySelectorAll('#view *')].filter(e => e.clientWidth && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX !== 'visible').map(e => (e.className || e.tagName) + ': ' + e.textContent.slice(0, 40))].filter(Boolean));
c('IS1', 'issues: list, totals, links out, and other people\'s text stays text', async page => {
  await setRepos(); await page.go('#/home', '#attn');
  await page.click('[data-k="nav-issues"]'); await page.waitForSelector('#is-page .isr');
  const T = (await GET('/api/issues/totals')).totals, L = await GET('/api/issues');
  await until(async () => (await textOf(page, '[data-k="is-open"] .big')) === String(T.open), 'open total');
  eq([await textOf(page, '[data-k="is-closed"] .big'), await textOf(page, '[data-k="is-all"] .big')], [String(T.closed), String(T.all)], 'totals');
  ok(/one host did not say/.test(await textOf(page, '#is-tiles')), 'a missing count is not said');
  ok(/ops\/runbooks could not be read/.test(await textOf(page, '#is-page .knock')) && /Connection refused/.test(await textOf(page, '#is-page .knock')), 'the host that is down is not named');
  ok((await textOf(page, '.ispg')).includes(`1–25 of ${L.issues.length}`) && (await textOf(page, '.ispg')).includes(`the newest of ${T.open}`), 'pager: ' + await textOf(page, '.ispg'));
  const a = await page.$eval('#is-page a.isr', x => [x.target, x.rel, x.protocol]); eq(a, ['_blank', 'noopener noreferrer', 'https:'], 'a row opens on its host');
  await page.click('[data-act="ispage"][data-n="1"]'); ok((await textOf(page, '.ispg')).includes('26–50'), 'second page');
  /* The hostile one is the 60th: asked for only when more are read. */
  await page.click('[data-act="islimit"]'); await page.click('#pk button:has-text("100 per")'); await page.waitForSelector('.isr >> text=quotes');
  const bad = page.locator('.isr', {hasText: 'quotes'});
  eq(await bad.evaluate(x => [x.tagName, x.getAttribute('href')]), ['DIV', null], 'a javascript: address became a link');
  ok((await bad.textContent()).includes('<img src=x onerror=') && (await bad.textContent()).includes('<b>bold</b>') && (await bad.textContent()).includes('<i>eve</i>'), 'hostile text not shown as text');
  ok(!(await page.$('#view .isr img')) && !(await page.evaluate(() => window.pwned)), 'markup ran');
  eq(await clipped(page), [], 'cut-off text');
}, onIssues);
c('IS2', 'issues: search keeps its caret, chips, closed, and no match', async page => {
  await setRepos(); await page.go('#/issues', '#is-page .isr');
  await page.type('[data-isq="page"]', 'PARTITION'); eq(await page.$$eval('#is-page .isr', r => r.length), 1, 'filtered by title');
  ok(await page.evaluate(() => document.activeElement.dataset.isq === 'page' && document.activeElement.selectionStart === 9), 'the search box lost its caret');
  await page.fill('[data-isq="page"]', 'nothing like this'); await page.click('[data-act="isclear"]'); ok(await page.$$eval('#is-page .isr', r => r.length) === 25, 'show everything');
  await page.click('[data-act="ischip"][data-ref="github:acme/search-service"]'); eq(await page.$$eval('#is-page .isr', r => r.length), 3, 'a repository switched off');
  ok(await page.$('[data-ref="github:acme/search-service"][aria-pressed="false"]'), 'chip not drawn off');
  await page.click('[data-act="ischip"][data-ref="github:acme/search-service"]');
  await page.click('[data-k="is-closed"]'); await page.waitForSelector('.isr >> text=Fixed long ago 3'); eq(await page.$$eval('#is-page .isr', r => r.length), 12, 'closed ones');
  ok(await page.$('.isr .px >> text=closed'), 'closed not marked');
}, onIssues);
c('IS3', 'repositories: a token is tried, saved, and never shown again', async page => {
  await setRepos(['search-service']); await page.go('#/issues', '#is-page .isr');
  await page.click('[data-k="is-repos"]'); await page.click('.isset [data-b="edit"]');
  ok(!(await page.innerHTML('.isset')).includes('secret-one'), 'the stored token is on the page');
  eq(await page.$eval('.isset [data-f="token"]', x => [x.type, x.value, x.placeholder]), ['password', '', 'Stored. Type to replace it'], 'token box');
  await page.type('.isset [data-f="token"]', 'wrong'); await page.waitForSelector('.isset .issaid >> text=refused');
  ok(/refused the token \(401\)/.test(await textOf(page, '.ismsg')) && await page.$eval('.isset [data-f="token"]', x => x === document.activeElement && x.value === 'wrong'), 'the test took the box away');
  eq((await GET('/api/issues/config')).repos.length, 1, 'a test saved something');
  await page.fill('.isset [data-f="token"]', 'secret-two'); await page.waitForSelector('.isset .issaid >> text=answers');
  await page.click('#isadd'); await page.click('.isset [data-v="gitlab"]'); await page.fill('.isset [data-f="owner"]', 'data'); await page.fill('.isset [data-f="repo"]', 'etl');
  await page.click('#issave'); await page.waitForSelector('.isr >> text=Retry on a 502');
  const C = await GET('/api/issues/config'), log = JSON.stringify(await GET('/api/issues/changes'));
  eq(C.repos.map(r => [r.owner, r.token_set]), [['acme', true], ['data', false]], 'saved');
  ok(!(JSON.stringify(C) + log).includes('secret'), 'a token value came back'); ok(/"token"/.test(log) && /changed/.test(log), 'the change is not logged');
  await page.click('[data-k="is-repos"]'); await page.click('.islog summary'); await page.waitForSelector('#islog .islg'); ok(/token: changed/.test(await textOf(page, '#islog')), 'log: ' + (await textOf(page, '#islog')).slice(0, 200));
  await page.click('#isadd'); await page.click('#issave'); ok(/needs both an owner and a name/.test(await until(() => textOf(page, '#iserr'), 'no reason given')), 'refusal');
  await page.click('.isset [data-i="0"] [data-b="edit"]'); await page.click('.isset [data-i="0"] [data-b="forget"]'); await page.click('.isset [data-i="2"] [data-b="edit"]'); await page.click('.isset [data-i="2"] [data-b="remove"]'); await page.click('#issave');
  await until(async () => !(await GET('/api/issues/config')).repos[0].token_set, 'token not forgotten');
}, {...onIssues, allow: [/400/]});
c('IS4', 'issues off: no nav item, no fold, and the address says so without asking a host', async page => {
  const asked = []; page.on('request', r => { if (/\/api\/issues(\?|\/(totals|changes))/.test(r.url())) asked.push(r.url()); });
  await page.go('#/issues'); await page.waitForSelector('text=not switched on');
  ok(!(await page.$('[data-k="nav-issues"]')), 'nav item'); await page.go(`#/sprint/${IDS.sprint}`, '.spage'); ok(!(await page.$('.isfold')), 'fold');
  eq(asked, [], 'requests');
});
c('IS5', 'issues: nothing set up yet, and a read that fails whole', async page => {
  await api('PUT', '/api/issues/repos', {repos: []}); await page.go('#/issues'); await page.click('[data-act="isrepos"]:has-text("Add")'); await page.waitForFunction(() => document.activeElement.matches('.isset [data-f="owner"]'));   // ready to type
  await page.keyboard.press('Escape'); await page.route('**/api/issues?*', r => r.fulfill({status: 500, json: {detail: 'The reader fell over.'}})); await page.route('**/api/issues/totals', r => r.fulfill({status: 500, json: {}}));
  await page.click('[data-k="is-read"]'); await page.waitForSelector('text=could not be read at all'); ok(/The reader fell over/.test(await textOf(page, '#is-page')), 'why'); ok(await page.$('[data-k="nav-issues"]'), 'the nav item went with it');
}, {...onIssues, allow: [/500/]});
c('IS6', 'sprint: open issues fold, on its own search, and hosts are not re-asked by a plan edit', async page => {
  await setRepos(); let asked = 0; page.on('request', r => { if (/\/api\/issues\?/.test(r.url())) asked++; });
  await page.go(`#/sprint/${IDS.sprint}`, '.isfb'); eq(asked, 0, 'a closed fold asked the hosts');
  await until(async () => (await textOf(page, '.isfb .muted')) === '63', 'count'); eq(await page.getAttribute('[data-k="sp-issues"]', 'href'), '#/issues', 'the tile goes to the calm page');
  await page.click('.isfb'); await page.waitForSelector('#is-fold .isr'); eq(await page.$$eval('#is-fold .isr', r => r.length), 5, 'five at a time');
  await page.fill('[data-isq="fold"]', '502'); eq(await page.$$eval('#is-fold .isr', r => r.length), 1, 'filtered');
  await page.click('.isfb b'); await page.click('.isfb'); const before = asked;
  await api('PUT', `/api/projects/${P().search}`, {notes: 'Edited elsewhere.'}); await page.waitForTimeout(700); eq(asked, before, 'a plan edit re-read the hosts');
  await page.click('[data-k="is-all"]'); await page.waitForSelector('#is-page .isr'); eq(await page.inputValue('[data-isq="page"]'), '', 'the fold\'s search moved the page\'s');
}, onIssues);

c('IS7', 'repositories: a stored token is lost only by Forget token, and a renamed repository asks for one', async page => {
  await setRepos(['search-service']); await page.go('#/issues', '#is-page .isr'); const T = '.isset [data-f="token"]', set = async () => (await GET('/api/issues/config')).repos.map(r => [r.repo, r.token_set]);
  await page.click('[data-k="is-repos"]'); await page.click('.isset [data-b="edit"]');
  await page.type(T, 'x'); await page.keyboard.press('Backspace'); eq(await page.getAttribute(T, 'placeholder'), 'Stored. Type to replace it', 'hint after emptying');
  await page.click('#issave'); await page.waitForSelector('.isset', {state: 'detached'}); eq(await set(), [['search-service', true]], 'emptying the box forgot the token');
  await page.click('[data-k="is-repos"]'); await page.click('.isset [data-b="edit"]'); await page.click('.isset [data-b="test"]'); await page.waitForSelector('.isset .issaid >> text=answers');
  await page.fill('.isset [data-f="repo"]', 'other'); ok(/Needed again/.test(await page.getAttribute(T, 'placeholder')), 'still says stored'); eq(await textOf(page, '.isset .issaid'), '', 'still says it answers');
  await page.click('#issave'); ok(/another repository now/.test(await until(() => textOf(page, '#iserr'), 'saved without a word')), 'why'); eq(await set(), [['search-service', true]], 'saved');
  await page.fill('.isset [data-f="repo"]', 'search-service'); eq(await page.getAttribute(T, 'placeholder'), 'Stored. Type to replace it', 'named back');
  await page.fill('.isset [data-f="repo"]', 'other'); await page.click('.isset [data-b="forget"]'); await page.click('#issave'); await until(async () => JSON.stringify(await set()) === '[["other",false]]', 'going without one');
}, {...onIssues, allow: [/40\d/]});
c('IS8', 'issues: a read of nothing but pull requests is not told as no issues', async page => {
  await setRepos(['search-service']);
  await page.route('**/api/issues?*', r => r.fulfill({json: {issues: [], errors: [], counts: [{repo_ref: 'github:acme/search-service', repo_label: 'Search', count: 0}]}}));
  await page.route('**/api/issues/totals', r => r.fulfill({json: {totals: {open: 300, closed: 0, all: 300}, repos: []}}));
  await page.go('#/issues', '#is-page .isnone'); await until(async () => /300 open issues are further back/.test(await textOf(page, '#is-page')), 'says none: ' + await textOf(page, '#is-page'));
  await page.click('#is-page [data-act="islimit"]'); await page.waitForSelector('#pk [role=option], #pk button');
}, onIssues);

/* ----- Year in review (amendments 16-18): every figure against /api/review ----- */
const YEAR = TODAY.getFullYear();
/* The half of the year away from today, so no file overlaps the seed's current and next sprint. */
const HALF = TODAY.getMonth() < 5 ? 6 : 0;
let yearFiles = false;
async function seedYear() {
  await api('PUT', `/api/phases/${Q().index}`, {duration_weeks: 6, reason: 'Vendor API came late', cause: 'Waiting on another team'});
  await api('PUT', `/api/projects/${P().usage}`, {stage: 'done', end_kind: 'finished', end_note: 'Nightly export.'});
  if (yearFiles) return; yearFiles = true;
  const table = (head, rows) => `| ${head.join(' | ')} |\n|${head.map(() => ' --- |').join('')}\n${rows.map(r => `| ${r.join(' | ')} |`).join('\n')}\n`;
  const work = ['Task', 'PIC', 'Reviewer', 'SP', 'Priority', 'Status'];
  for (let i = 0; i < 10; i++) {
    const made = await api('POST', '/api/sprints', {start: iso(new Date(YEAR, HALF, 5 + i * 14))}), now = await GET(`/api/sprints/${made.number}`);
    const text = `${now.text.split('\n')[0]}\n\n## 3. Product Work\n\n${table(work, [[`Token refresh ${i} D-${D().backfill}`, '@avery 60% @jordan 40%', '@sam', 3 + i % 5, 'HIGH', 'Done'], ['Not yet', '@avery', '', 8, 'HIGH', 'Development'], ...(i === 3 ? [['Rotate <b>keys</b>', '@avery 70% @jordan 70%', '', 3, 'HIGH', 'Done']] : [])])}\n## 4. Enablement / Platform Work\n\n${table(work, [[`CI cache ${i}`, '@riley', '@avery', 1 + i % 4, '', 'Done']])}\n## 5. Unplanned / Interrupt Work\n\n${table(['Date', 'Work', 'Purpose', 'PIC', 'Actual Time', 'Impact / Remarks'], [['03-04', `Webhook incident ${i}`, 'prod', '@sam', i ? '1h 30m' : '1 day', '']])}`;
    await api('PUT', `/api/sprints/${made.number}`, {text, mtime: now.mtime});
  }
}
const n1 = v => String(Math.round(v * 10) / 10);
const tiles = page => page.$$eval('.rvpage .sig .big', b => b.map(x => x.textContent.replace(/ h$|\/\d+$/, '')));
c('RV1', 'review, team: every figure is the server\'s, and it is in no menu', async page => {
  await seedYear(); await page.go(`#/review/team/${YEAR}`, '.rvgrid'); const R = await GET(`/api/review?year=${YEAR}`), t = await textOf(page, '#view');
  eq(await tiles(page), [R.delivered.count, R.phases.count, R.checkpoints.count, R.quarter_goals.achieved, n1(R.work.product.sp), n1(R.work.platform.sp)].map(String), 'tiles');
  eq(await page.$$eval('.rvpeople tbody tr', rs => rs.map(r => [...r.cells].slice(1, 6).map(x => x.textContent))), R.glance.map(g => [g.owned, `${g.big} / ${g.small}`, g.delivered, n1(g.product_sp), n1(g.platform_sp)].map(String)), 'people');
  eq((await page.$$eval('.rvrow .t > b', b => b.map(x => x.textContent))).sort(), R.projects.filter(p => !p.closed).map(p => p.name).sort(), 'projects');
  for (const p of R.closed) ok((await page.$$eval('.rvclosed', x => x.map(y => y.textContent))).some(x => x.includes(p.name) && x.includes(p.end_cause) && x.includes(p.end_note)), `closed: ${p.name}`);
  eq(await page.$$eval('.rvco', x => x.map(y => y.getAttribute('aria-label'))), R.sprints.numbers.map(n => { const s = R.work.per_sprint.find(x => x.number === n) || {product: 0, platform: 0}; return `Sprint ${n}: ${n1(s.product)} product, ${n1(s.platform)} platform`; }), 'bars');
  R.accuracy.quarters.forEach(q => q.due && ok(t.includes(`${q.kept} of ${q.due} on time`), `accuracy ${q.quarter}`));
  /* What was due last month may be last year's, in January. */
  R.accuracy.quarters.forEach(q => q.followed && ok(t.includes(`moved with another item ×${q.followed}`), 'an item that followed another'));
  R.accuracy.quarters.flatMap(q => q.causes).forEach(x => ok(t.includes(`${x.cause} ×${x.count}`), 'cause of a late quarter'));
  ok(t.includes('Vendor API came late') && t.includes('Waiting on another team'), 'the slip with its cause');
  ok(t.includes('1 done row counts for nobody yet') && t.includes('Rotate <b>keys</b>') && t.includes('140%'), 'the row to fix');
  await page.click('[data-m="interrupts"]'); eq(await page.$$eval('.rvli', x => x.filter(y => /Webhook/.test(y.textContent)).length), R.work.interrupts.list.length, 'show all');
  await page.click('[data-act="rvtable"]'); eq(await page.$$eval('.rvt:not(.rvpeople) tbody tr', x => x.length), R.sprints.numbers.length, 'as a table');
  ok(!(await page.$('#side a[href*="review"]')), 'it is in the sidebar');
}, {late: true});
c('RV2', 'review, one person: the picker, the years, and no count of causes', async page => {
  await seedYear(); await page.go(`#/review/team/${YEAR}`, '.rvgrid'); await page.click('[data-act="rvwho"]'); await page.click('#pk .ddl button:has-text("avery")');
  await page.waitForFunction(y => location.hash === `#/review/avery/${y}` && document.querySelector('.rvpage .title').textContent.includes('avery') && document.querySelector('.rvgrid'), YEAR);
  const R = await GET(`/api/review?year=${YEAR}&subject=avery`), W = R.work, t = await textOf(page, '#view');
  eq(await tiles(page), [R.owned.count, n1(W.product.sp), R.phases.count, W.reviews.count, n1(W.platform.sp), n1(W.interrupts.hours)].map(String), 'tiles');
  ok(W.projects.every(p => t.includes(`${n1(p.sp)} SP`)), 'worked on'); ok(t.includes('Vendor API came late') && t.includes('Waiting on another team'), 'the slip with its cause');
  ok(!t.includes('×') && !t.includes('How the plan held'), 'causes counted on a person\'s page');
  await page.click('[data-k="rvprev"]'); await page.waitForSelector(`.rvyear b:text-is("${YEAR - 1}")`); await page.waitForSelector('.rvgrid'); eq(new URL(page.url()).hash, `#/review/avery/${YEAR - 1}`, 'the year before');
  await page.go('#/review/avery/2020', '.rvgrid'); ok(/Owns no project in 2020/.test(await textOf(page, '#view')) && /No sprint file ends in 2020/.test(await textOf(page, '#view')), 'an empty year');
}, {late: true});
c('RV3', 'review: an unknown handle, an empty year and a broken address all read plainly', async page => {
  await page.go('#/review/no%2Fbody%3Cimg%3E/2020'); await page.waitForSelector('h1:has-text("Nobody called @no/body<img>")'); await page.click('.rvback a'); await page.waitForSelector('.rvgrid');
  eq(new URL(page.url()).hash, '#/review/team/2020', 'keeps the year'); ok(/No sprint file ends in 2020/.test(await textOf(page, '#view')), 'empty chart');
  await page.go('#/review/%E0%A4%A/20x6', '.rvgrid'); eq(new URL(page.url()).hash, `#/review/team/${YEAR}`, 'a broken address reads as this year\'s team');
  await page.go('#/review/@AVERY', '.rvgrid'); eq(new URL(page.url()).hash, `#/review/avery/${YEAR}`, 'a handle as the directory writes it');
  await page.route('**/api/review?*', r => r.fulfill({status: 500, json: {detail: 'Bad sprint file.'}})); await page.click('[data-k="rvprev"]'); await page.waitForSelector('text=Could not work it out'); await page.unroute('**/api/review?*'); await page.click('[data-act="rvretry"]'); await page.waitForSelector('.rvgrid');
}, {late: true, allow: [/404/, /500/]});
c('RV4', 'review: the big-project line and the review credit are saved for everyone, with Undo', async page => {
  const set = async () => (await GET('/api/review')).settings, was = await set();
  await page.go('#/review', '.rvgrid'); await page.fill('[data-rvset="big_points"]', '5'); await page.keyboard.press('Enter');
  await until(async () => (await set()).big_points === 5, 'not saved'); const big = (await GET('/api/review')).delivered; await until(async () => (await textOf(page, '.rvpage .sig')).includes(`${big.big} big`), 'not redrawn');
  await undo(page); await until(async () => (await set()).big_points === was.big_points, 'undo');
  await page.fill('[data-rvset="big_points"]', '0'); await page.keyboard.press('Enter'); await page.waitForTimeout(200); eq([await page.inputValue('[data-rvset="big_points"]'), (await set()).big_points], [String(was.big_points), was.big_points], 'a nonsense line');
  await page.fill('[data-rvset="review_credit"]', '0.5'); await page.keyboard.press('Enter'); await until(async () => (await set()).review_credit === 0.5, 'credit not saved');
}, {late: true});
c('RV5', 'review: the AI box only when it is on, asked once a visit, its words as text', async page => {
  await page.go('#/review', '.rvgrid'); await page.waitForTimeout(900); eq(await page.innerHTML('#rv-ai'), '', 'a box with no key');
  const asked = []; await page.route('**/api/review/ai?*', r => { asked.push(r.request().url()); r.fulfill({json: {status: 'ok', model: 'm-1', patterns: ['<img src=x onerror="window.pwned=1"> late in Q4'], questions: ['What would help?'], cached: false}}); });
  await page.go('#/home', '#attn'); await page.go('#/review', '.rvai'); const t = await textOf(page, '.rvai'); ok(t.includes('<img src=x') && t.includes('What would help?') && t.includes('not a judgement') && !(await page.evaluate(() => window.pwned)), 'suggestions: ' + t);
  eq(asked.length, 1, 'asked'); await api('PUT', `/api/projects/${P().search}`, {notes: 'Edited elsewhere.'}); await page.waitForTimeout(700); eq(asked.length, 1, 'a plan edit asked the AI again');
  await page.click('[data-act="rvagain"]'); await until(() => asked.length === 2 && asked[1].includes('refresh=true'), 'ask again');
}, {late: true});
c('RV6', 'review on paper: light, no shell, every list open, nothing cut off', async (page, extra) => {
  await seedYear();
  for (const who of ['team', 'avery']) {
    const p = await extra({dark: true, width: 720}); await p.go(`#/review/${who}/${YEAR}`, '.rvgrid');
    await p.emulateMedia({media: 'print'}); await p.evaluate(() => window.dispatchEvent(new Event('beforeprint'))); await p.waitForTimeout(200);
    ok(!(await p.isVisible('#side')) && !(await p.isVisible('.sptools')) && !(await p.isVisible('.qbtn')), 'the shell is on the page');
    eq(await p.evaluate(() => [document.documentElement.dataset.mode, getComputedStyle(document.body).backgroundColor]), ['light', 'rgb(255, 255, 255)'], 'colours');
    ok(!(await p.$('.rvmore')) && await p.$eval('.rvfix', x => x.open), 'something is folded'); eq(await clipped(p), [], 'cut-off text');
    await p.evaluate(() => window.dispatchEvent(new Event('afterprint'))); eq(await p.evaluate(() => document.documentElement.dataset.mode), 'dark', 'the screen did not come back');
  }
}, {late: true});
c('RV7', 'review and issues at 1000 and 1360: nothing is cut off', async (page, extra) => {
  await seedYear(); await setRepos();
  await api('PUT', `/api/projects/${P().search}`, {name: 'Search revamp with a name nobody thought to keep short, across every connector', owner: 'The platform group and the people on call'});
  for (const width of [1000, 1360]) { const p = await extra({width, issues: true});
    for (const [h, sel] of [[`#/review/team/${YEAR}`, '.rvgrid'], [`#/review/avery/${YEAR}`, '.rvgrid'], ['#/issues', '#is-page .isr']]) { await p.go(h, sel); eq(await clipped(p), [], `${h} at ${width}`); } }
}, {late: true});
/* ----- live: who is here, holds, and other people's changes landing (LV) -----
   Every page here is its own browser context, so each is its own person. The
   server frees a quiet hold after one second (`--hold-idle`), and the page's own
   half minute is passed on its clock, so nothing waits it out. */
const heldBy = (page, sel) => page.waitForSelector(`${sel}.held`), freed = (page, sel) => page.waitForSelector(`${sel}:not(.held)`);
/* Everybody at the top right, as each badge is read out. */
const whoHere = page => page.$$eval('#online .lvu', x => x.map(e => (e.classList.contains('away') ? 'pale: ' : '') + e.getAttribute('aria-label')).join(' | '));
const classic = async (page, hash, sel) => { await page.goto(`${BASE}/classic${hash}`); await page.waitForSelector(sel); await page.waitForTimeout(300); };
const sprintFile = n => GET(`/api/sprints/${n}`);
const rowAt = async (n, task) => (await spPage(n)).rows.find(r => r.task === task);
async function cellByApi(n, task, col, text) { const P = await spPage(n), r = P.rows.find(x => x.task === task); await api('PATCH', `/api/sprints/${n}/cells`, {at: r.block, head: P.tables.find(t => t.block === r.block).head, cells: [{r: r.row, c: r[col], expect: col === 'pic_at' ? r.pic : col === 'points_at' ? r.sp_raw : col === 'status_at' ? r.status : r.task_raw, text}]}); }
const dropRow = async (n, task) => { const f = await sprintFile(n); await api('PUT', `/api/sprints/${n}`, {text: f.text.split('\n').filter(l => !l.startsWith(`| ${task}`)).join('\n'), mtime: f.mtime}); };
c('LV1', 'a field somebody is in is drawn held, with who, and takes no typing; it comes back when they leave', async (a, extra) => {
  const b = await extra(); await a.go(`#/project/${P().search}`); await b.go(`#/project/${P().search}`);
  for (const [sel, leave] of [['textarea.notes', '.crumb'], ['[data-goalbox="earlier"]', '.crumb'], ['h1.title', '.crumb']]) {
    await b.click(sel); await heldBy(a, sel);
    const who = (await whoHere(a)).split(',')[0];
    ok(/^guest-\d+$/.test(who) && (await textOf(a, '.lvp b')) === who, `badge says "${await textOf(a, '.lvp b')}", the top right "${who}"`);
    const was = await textOf(a, sel) + await a.$eval(sel, e => e.value || '');
    await a.click(sel, {force: true}); await a.keyboard.type('zzz'); await a.keyboard.press('Backspace'); await a.keyboard.press('Enter');
    eq(await textOf(a, sel) + await a.$eval(sel, e => e.value || ''), was, `${sel} took typing while held`);
    await b.click(leave); await freed(a, sel); ok(!(await a.$('.lvp')), 'the badge stayed');
  }
  await a.fill('textarea.notes', 'Free again.'); await a.click('.crumb');
  await until(async () => (await proj(P().search)).project.notes === 'Free again.', 'a freed field did not save');
  /* Closing the page frees what it held. */
  await b.click('textarea.notes'); await heldBy(a, 'textarea.notes'); await b.ctx.close(); await freed(a, 'textarea.notes');
  ok(await a.$eval('#online', e => e.hidden && !e.children.length), 'nobody is here and somebody is still drawn');
});
c('LV2', 'a picker somebody has open is refused with who has it; ticks never are', async (a, extra) => {
  const b = await extra(), h = `#/project/${P().search}?phase=${Q().index}`; await a.go(h); await b.go(h);
  await b.click('[data-act="pkowner"]'); await heldBy(a, '[data-act="pkowner"]');
  await a.hover('[data-act="pkowner"]', {force: true}); await a.waitForTimeout(200); await a.click('[data-act="pkowner"]', {force: true}); await a.waitForSelector('#tipx:not([hidden]):has-text("is editing this")'); ok(!(await a.$('#pk .dd')), 'the picker opened');
  await b.keyboard.press('Escape'); await freed(a, '[data-act="pkowner"]');
  await b.click(`[data-dlname="${D().backfill}"]`); await heldBy(a, `[data-dlname="${D().backfill}"]`);
  await a.check(`[data-dl="${D().backfill}"]`); await until(async () => (await phaseRow(P().search, Q().index)).deliverables.find(z => z.id === D().backfill).done, 'a tick was held');
  await until(async () => b.$eval(`[data-dl="${D().backfill}"]`, e => e.checked), 'the tick did not reach the page typing beside it');
});
c('LV3', 'calm and classic see and hold each other: project fields, phase fields, sprint cells and their subtasks', async (a, extra) => {
  const b = await extra(), n = IDS.next_sprint, on = (kind, id, f) => `[data-presence="${kind}:${id}:${f}"]`;
  await a.go(`#/project/${P().search}?phase=${Q().index}`); await classic(b, `#/project/${P().search}`, '#project-notes');
  await b.click('#project-notes'); await heldBy(a, 'textarea.notes');
  ok(/Search revamp|on this page/.test(await whoHere(a)), 'top right: ' + await whoHere(a));
  await b.click('#project-goal-parts textarea'); await heldBy(a, '[data-goalbox="earlier"]'); await freed(a, 'textarea.notes');
  for (const [sel, name] of [['textarea.notes', on('project', P().search, 'notes')], [`[data-pf="duration_weeks"][data-q="${Q().index}"]`, on('phase', Q().index, 'duration_weeks')], [`[data-pf="name"][data-q="${Q().index}"]`, on('phase', Q().index, 'name')]]) {
    await a.click(sel); await b.waitForSelector(`${name}.presence-locked`, {state: 'attached'});
  }
  await withSubtask(n, async () => {
    await classic(b, `#/sprint/${n}`, '.sprint-cell-host'); await a.go(`#/sprint/${n}`, '.sub');
    const r = await rowAt(n, 'Upgrade CI runners'), cell = col => `[data-presence="sprint:${n}:${r.block}:cell:${r.row}:${col}"]`, tr = 'tr:has([data-was="Upgrade CI runners"])';
    await a.click(`${tr} [data-sc$=":pic"]`); await b.waitForSelector(`${cell(r.pic_at)}.presence-locked`);
    await a.click(`${tr} [data-sub]`); await b.waitForSelector(`${cell(r.task_at)}.presence-locked`); await b.waitForSelector(`${cell(r.pic_at)}:not(.presence-locked)`);
    await a.click(`${tr} [data-act="srstatus"]`); await b.waitForSelector(`${cell(r.status_at)}.presence-locked`); await a.keyboard.press('Escape');
    await b.click(cell(r.task_at)); await heldBy(a, `${tr} [data-sc$=":task"]`); await heldBy(a, `${tr} [data-sub]`);
    ok(!(await a.$(`${tr} [data-subtick].held`)) && !(await a.$(`${tr} [data-sc$=":pic"].held`)), 'more than the cell is held');
    /* What a held task cell refuses: a line under it, and taking a row of its table out. */
    const before = (await sprintFile(n)).text; await a.focus(`${tr} [data-sub]`); await a.keyboard.press('Enter'); ok(!(await a.$('[data-draft]')), 'a subtask opened in a held cell');
    await a.click('tr:has([data-was="Fix flaky login test"]) [data-act="srrm"]'); await a.waitForSelector('.toast:has-text("rows stay put")'); eq((await sprintFile(n)).text, before, 'the file was written');
    await b.click(`[data-presence="sprint:${n}:${r.block}:cell:${r.row}:${r.points_at}"]`); await heldBy(a, `${tr} [data-sc$=":sp"]`); await freed(a, `${tr} [data-sc$=":task"]`);
  });
});
c('LV4', 'Take: after a quiet half minute the field moves, and what they had typed is kept', async (a, extra) => {
  const b = await extra(); await a.clock.install(); await a.go(`#/project/${P().search}`); await b.go(`#/project/${P().search}`);
  await b.click('textarea.notes'); await b.keyboard.press('Control+End'); await b.keyboard.type(' Half a thought'); await heldBy(a, 'textarea.notes');
  ok(!(await a.isVisible('.lvtake')), 'Take is offered while they are typing');
  await a.waitForTimeout(1100); await a.clock.runFor(31000); await a.waitForSelector('.lvtake:visible'); await a.click('.lvtake');
  await a.waitForFunction(() => document.activeElement && document.activeElement.matches('textarea.notes:not(.held)'));
  await heldBy(b, 'textarea.notes'); await b.waitForSelector('#tipx:not([hidden]):has-text("took this field")');
  await until(async () => /Half a thought$/.test((await proj(P().search)).project.notes), 'what was typed is gone'); await a.clock.runFor(1000);
  await until(async () => /Half a thought$/.test(await a.inputValue('textarea.notes')), 'the taker does not see it');
  await a.keyboard.press('Control+End'); await a.keyboard.type(', finished.'); await a.click('.crumb');
  await until(async () => (await proj(P().search)).project.notes === 'Vendor connector ships in January. Half a thought, finished.', 'the taker could not save');
  await until(async () => /finished\.$/.test(await b.inputValue('textarea.notes')), 'and the first page did not follow');
});
c('LV5', 'other changes land round the box being typed in: text, caret, undo and the save survive', async page => {
  const p = P().search; await page.go(`#/project/${p}?phase=${Q().index}`);
  const goal = '[data-goalbox="earlier"]', at = () => page.evaluate(() => { const s = getSelection(), e = document.activeElement; return e.selectionStart !== undefined ? [e.selectionStart, e.selectionEnd] : [s.anchorOffset, s.focusOffset]; });
  for (const [sel, field] of [[`[data-dlname="${D().backfill}"]`, null], ['textarea.notes', 'notes'], [goal, 'goal']]) {
    await page.click(sel); await page.keyboard.press('Control+Home'); await page.keyboard.type('Now: '); await page.keyboard.press('Shift+ArrowRight'); await page.keyboard.press('Shift+ArrowRight');
    const was = await at(), text = () => page.$eval(sel, e => e.value ?? e.textContent), typed = await text(), owner = 'o' + field, name = 'Phase ' + field;
    await page.$eval(sel, e => { window.kept = e; });
    await api('PUT', `/api/projects/${p}`, {owner}); await api('PUT', `/api/phases/${Q().harness}`, {name}); await api('POST', `/api/projects/${p}/milestones`, {name: 'New ' + field, target_date: ''});
    await until(async () => (await textOf(page, '[data-act="pkowner"]')).includes(owner) && (await textOf(page, `[data-tw="${Q().harness}"]`)).includes(name) && (await textOf(page, '.plan')).includes('New ' + field), 'nothing landed while typing');
    ok(await page.evaluate(() => document.activeElement === window.kept && window.kept.isConnected), 'the box is not the same one, or lost the caret');
    eq(await text(), typed, 'text'); eq(await at(), was, 'selection');
    await page.keyboard.press('Control+z'); ok(!(await text()).startsWith('Now: '), 'Ctrl+Z does nothing after a change landed'); await page.keyboard.press('Control+Shift+z'); eq(await text(), typed, 'redo');
    await page.click('.crumb');
    await until(async () => { const r = await proj(p), v = field ? r.project[field] : r.phases[0].deliverables.find(z => z.id === D().backfill).name; return v.startsWith('Now: '); }, `${sel}: leaving it did not save`);
  }
  /* A word half composed (Chinese, Japanese) is as good as typed. */
  await page.click('textarea.notes'); await page.keyboard.press('Control+End'); const cdp = await page.ctx.newCDPSession(page);
  await cdp.send('Input.imeSetComposition', {text: 'ni', selectionStart: 2, selectionEnd: 2}); await api('PUT', `/api/projects/${p}`, {owner: 'mid'});
  await until(async () => (await textOf(page, '[data-act="pkowner"]')).includes('mid'), 'nothing landed'); await cdp.send('Input.insertText', {text: '你'}); await page.click('.crumb');
  await until(async () => /January\.你$/.test((await proj(p)).project.notes), 'the composed word was lost: ' + (await proj(p)).project.notes);
});
c('LV6', 'a true conflict is still refused, though the rest of the page had moved on', async page => {
  const p = P().search, q = Q().index; await page.go(`#/project/${p}?phase=${q}`);
  const refused = async (sel, type, write, read, theirs) => {
    await page.click(sel); await page.keyboard.press('Control+A'); await page.keyboard.type(type); await write(); await api('PUT', `/api/projects/${p}`, {owner: 'o' + type});
    await until(async () => (await textOf(page, '[data-act="pkowner"]')).includes('o' + type), 'nothing landed'); await page.keyboard.press('Tab');
    await page.waitForSelector('#layer [role=dialog]:has-text("Somebody else changed this first")'); eq(await read(), theirs, 'overwritten'); await page.click('#layer .btn');
    await until(async () => page.$eval(sel, (e, v) => (e.value ?? e.textContent) === String(v), theirs), 'theirs is not shown after');
  };
  /* The goal keeps what was typed in its box instead of a dialog: G4. */
  await refused(`[data-pf="effort_points"][data-q="${q}"]`, '7', () => api('PUT', `/api/phases/${q}`, {effort_points: 9}), async () => (await phaseRow(p, q)).effort_points, 9);
  const n = IDS.next_sprint, sp = 'tr:has([data-was="Upgrade CI runners"]) [data-sc$=":sp"]';
  await keepFile(n, async () => { await page.go(`#/sprint/${n}`, '.spt.rows'); await page.click(sp); await page.keyboard.press('Control+A'); await page.keyboard.type('7');
    await cellByApi(n, 'Upgrade CI runners', 'points_at', '9'); await page.waitForTimeout(500); await page.keyboard.press('Tab');
    await page.waitForSelector('.toast.bad'); eq((await rowAt(n, 'Upgrade CI runners')).sp_raw, '9', 'SP overwritten'); await until(async () => await page.inputValue(sp) === '9', 'theirs is not shown'); });
}, {allow: [/status of 409/, /^409 /]});
c('LV7', 'rows move under a caret: the box goes with its own row; with the row gone, nothing is written', async page => {
  const n = IDS.next_sprint, sp = t => `tr:has([data-was="${t}"]) [data-sc$=":sp"]`;
  /* A deliverable moved up from under its neighbour, with the caret in it. */
  const box = `[data-dlname="${D().reindex}"]`, order = () => page.$$eval('[data-dlname]', x => x.map(e => +e.dataset.dlname));
  await page.go(`#/project/${P().search}?phase=${Q().index}`); eq((await order()).slice(0, 2), [D().backfill, D().reindex], 'seeded order'); await page.click(box); await page.keyboard.press('End'); await page.keyboard.type(' v2');
  await api('PUT', `/api/deliverables/${D().backfill}`, {sort_order: 1}); await api('PUT', `/api/deliverables/${D().reindex}`, {sort_order: 0});
  await until(async () => (await order())[0] === D().reindex, 'the move did not land'); ok(await page.$eval(box, e => e === document.activeElement && e.value === 'Reindex script v2'), 'the move took the caret');
  await keepFile(n, async () => {
    await page.go(`#/sprint/${n}`, '.spt.rows'); await page.click(sp('Fix flaky login test')); await page.keyboard.press('Control+A'); await page.keyboard.type('6');
    await dropRow(n, 'Upgrade CI runners'); await until(async () => !(await page.$('[data-was="Upgrade CI runners"]')), 'the removal did not land');
    ok(await page.$eval(sp('Fix flaky login test'), e => e === document.activeElement && e.value === '6'), 'the caret is not in its own row');
    /* Somebody renames the task meanwhile: still the same row. */
    await cellByApi(n, 'Fix flaky login test', 'task_at', 'Fix the login test'); await page.waitForSelector('[data-was="Fix the login test"]');
    ok(await page.$eval(sp('Fix the login test'), e => e === document.activeElement && e.value === '6'), 'a rename took the caret'); await page.keyboard.press('Tab');
    await until(async () => (await rowAt(n, 'Fix the login test')).sp_raw === '6', 'not saved'); eq((await rowAt(n, 'Golden set review')).sp_raw, '2', 'written to another row');
    await page.click(sp('Fix the login test')); await page.keyboard.press('Control+A'); await page.keyboard.type('88'); await dropRow(n, 'Fix the login test');
    await page.waitForTimeout(600); eq(await page.evaluate(() => document.activeElement.value), '88', 'the box went while being typed in');
    const text = (await sprintFile(n)).text; await page.click('.dates'); await page.waitForSelector('.toast:has-text("moved or removed")'); await until(async () => !(await page.$('[data-was="Fix the login test"]')), 'the row is still drawn');
    eq((await sprintFile(n)).text, text, 'something was written');
  });
});
c('LV8', 'an open picker, a dialog, the @ list and boxes not saved yet all outlive a change landing', async page => {
  const p = P().search, land = async v => { await api('PUT', `/api/projects/${p}`, {kind: v}); await until(async () => (await textOf(page, '[data-act="pkkind"]')).includes(v), 'did not land'); };
  await page.go(`#/project/${p}?phase=${Q().index}`);
  await page.click('[data-act="pkowner"]'); await page.fill('#pk .ddq', 'jor'); await land('one'); eq(await page.inputValue('#pk .ddq'), 'jor', 'picker'); await page.keyboard.press('Enter'); await until(async () => (await proj(p)).project.owner === 'jordan', 'picked nothing');
  await page.click('[data-act="addphase"]'); await page.fill('#fm [name="name"]', 'Half a na'); await land('two'); eq(await page.inputValue('#fm [name="name"]'), 'Half a na', 'dialog'); await page.keyboard.press('Escape');
  await page.click('textarea.notes'); await page.keyboard.press('Control+End'); await page.keyboard.type(' @jo'); await page.waitForSelector('#mention'); await land('three'); ok(await page.$('#mention'), 'the @ list closed'); await page.keyboard.press('Enter');
  ok(/@jordan $/.test(await page.inputValue('textarea.notes')), 'the @ list picked nothing');
  await page.click(`[data-act="adddl"][data-q="${Q().index}"]`); await page.fill('#new-dl', 'Half a deliv'); await land('four'); eq(await page.inputValue('#new-dl'), 'Half a deliv', 'new deliverable'); await page.click('.crumb'); await land('five'); eq(await page.inputValue('#new-dl'), 'Half a deliv', 'new deliverable, left');
  const n = IDS.next_sprint; await keepFile(n, async () => { await page.go(`#/sprint/${n}`, '.spt.rows'); await page.focus('[data-was="Upgrade CI runners"]'); await page.keyboard.press('Enter'); await page.keyboard.type('Half a line');
    await cellByApi(n, 'Golden set review', 'status_at', 'Blocked'); await until(async () => /Blocked/.test(await textOf(page, 'tr:has([data-was="Golden set review"])')), 'did not land beside a new subtask'); ok(await page.$eval('[data-draft]', e => e === document.activeElement && e.value === 'Half a line'), 'subtask draft'); });
});
c('LV9', 'your own save coming back moves nothing: the next box keeps the caret and its text', async page => {
  await page.go(`#/project/${P().search}?phase=${Q().index}`); const pts = `[data-pf="effort_points"][data-q="${Q().index}"]`, wk = `[data-pf="name"][data-q="${Q().index}"]`;
  await page.fill(wk, 'Index redo'); await page.click(pts); await page.keyboard.press('Control+A'); await page.keyboard.type('3'); await page.$eval(pts, e => { window.kept = e; });
  await until(async () => (await textOf(page, `[data-tw="${Q().index}"]`)).includes('Index redo'), 'not redrawn'); await page.waitForTimeout(500); await page.keyboard.type('4');
  ok(await page.evaluate(() => document.activeElement === window.kept && window.kept.value === '34'), 'the caret or the text went'); await page.click('.crumb');
  await until(async () => (await phaseRow(P().search, Q().index)).effort_points === 34, 'not saved');
});
c('LV10', 'the top right says who is here and where; pressing it goes to the field they are in', async (a, extra) => {
  const b = await extra(), k = await extra(); await a.go('#/home'); await b.go(`#/project/${P().search}?phase=${Q().index}`); await classic(k, '#/portfolio', '#portfolio-view');
  await until(async () => /pale: guest-\d+, on Search revamp/.test(await whoHere(a)) && /pale: guest-\d+, on Plan/.test(await whoHere(a)), 'top right: ' + await whoHere(a));
  await b.click(`[data-dlname="${D().backfill}"]`); await a.waitForTimeout(300); await a.click('#online .lvu[aria-label*="Search revamp"]');
  await heldBy(a, `[data-dlname="${D().backfill}"]`); ok(await a.evaluate(id => location.hash === '#/project/' + id, P().search), 'not their page');
  await until(async () => /^guest-\d+, on this page \| pale: /.test(await whoHere(a)), 'whoever is on this page is not first, in full colour: ' + await whoHere(a));
});
c('LV18', 'the badge on a held task never covers its words, however long they are', async (a, extra) => {
  const n = IDS.next_sprint, words = 'Agree the golden query set with the three pilot teams and publish it before the freeze so nobody has to reopen it', cuts = [18, 27, 33, 40, 48, 57, 66, 90, words.length].map(k => words.slice(0, k).trim());
  await keepFile(n, async () => {
    await editFile(n, t => t.replace('| **Total** |', cuts.map(x => bare(x)).join('') + '| **Total** |'));
    const b = await extra(); await a.go(`#/sprint/${n}`, '.spt.rows'); await b.go(`#/sprint/${n}`, '.spt.rows');
    for (const x of cuts) { const box = `[data-sc$=":task"][data-was="${x}"]`; await b.click(box); await heldBy(a, box);
      for (const width of [1000, 1360]) { await a.setViewportSize({width, height: 960}); await a.waitForTimeout(150);
        /* A corner may touch the tip of a letter, and no more. */
        eq(await a.evaluate(sel => { const p = document.querySelector('.lvp').getBoundingClientRect(), r = document.createRange(); r.selectNodeContents(document.querySelector(sel).closest('.cw').querySelector('.nmirror'));
          return [...r.getClientRects()].map(t => [Math.min(t.right, p.right) - Math.max(t.left, p.left), Math.min(t.bottom, p.bottom) - Math.max(t.top, p.top)]).filter(([w, h]) => w > 2 && h > 9).map(z => z.map(Math.round)); }, box), [], `words under the badge at ${width}: ${x}`); } }
  });
});
c('LV17', 'five people online: on every page they stand clear of what is there, and nothing moves when they come', async (a, extra) => {
  const at = page => page.$eval('#view h1', e => Math.round(e.getBoundingClientRect().top)), pages = ['#/home', '#/plan', `#/project/${P().search}`, `#/sprint/${IDS.next_sprint}`, '#/wins', '#/review'], alone = {};
  const sizes = [1000, 1200, 1360, 1600]; for (const w of sizes) { await a.setViewportSize({width: w, height: 900}); for (const h of pages) { await a.go(h); alone[w + h] = await at(a); } }
  for (let i = 0; i < 5; i++) await (await extra()).go(i < 2 ? '#/home' : '#/plan');
  for (const w of sizes) { await a.setViewportSize({width: w, height: 900}); for (const h of pages) {
    await a.go(h); await until(async () => (await a.$$('#online .lvu')).length === 5, 'not all five'); eq(await at(a), alone[w + h], `${h} moved at ${w}`);
    eq(await a.evaluate(() => { const b = document.querySelector('#online').getBoundingClientRect(), over = r => r.width && r.height && r.left < b.right && r.right > b.left && r.top < b.bottom && r.bottom > b.top, found = [];
      for (const e of document.querySelectorAll('#view button, #view a, #view input, #view textarea')) if (over(e.getBoundingClientRect())) found.push(e.className || e.tagName);
      const walk = document.createTreeWalker(document.querySelector('#view'), 4), r = document.createRange(); while (walk.nextNode()) if (walk.currentNode.data.trim()) { r.selectNodeContents(walk.currentNode); if ([...r.getClientRects()].some(over)) found.push(walk.currentNode.data.trim().slice(0, 30)); }
      if (b.right > innerWidth) found.push('off the page'); return found; }), [], `covers something on ${h} at ${w}`); } }
}, {late: true});
c('LV11', 'signed out is told once: one refusal, no second knock', async page => {
  let knocks = 0; await page.routeWebSocket(/\/ws(\?|$)/, ws => { knocks++; ws.close({code: 1008}); });
  await page.route('**/auth/signin*', r => r.fulfill({contentType: 'text/html', body: '<h1>Sign in</h1>'}));
  await page.goto(`${BASE}/static/calm/index.html#/project/${P().search}`); await page.waitForURL(/\/auth\/signin\?next=.*project/); await page.waitForTimeout(1500); eq(knocks, 1, 'knocks');
});
c('LV13', 'the goal is held whole, whichever of its boxes they are in, and what they wrote lands beside the box being typed in', async (a, extra) => {
  const b = await extra(), h = `#/project/${P().search}`, gb = k => `[data-goalbox="${k}"]`; await a.go(h); await b.go(h);
  await b.click(gb('objective')); for (const k of ['earlier', 'goal', 'objective']) await heldBy(a, gb(k)); eq(await a.$$eval('.lvp', x => x.length), 1, 'badges for one goal');
  await b.keyboard.type('Ten seconds.'); await b.click('.crumb'); await freed(a, gb('goal')); await until(async () => await a.inputValue(gb('objective')) === 'Ten seconds.', 'their box did not follow');
  await a.click(gb('goal')); await a.keyboard.type('Find it'); const p = await proj(P().search);
  await api('PUT', `/api/projects/${P().search}`, {goal: p.project.goal.replace('Ten', 'Five')}); await until(async () => await a.inputValue(gb('objective')) === 'Five seconds.', 'the other box waits for the caret');
  eq(await a.inputValue(gb('goal')), 'Find it', 'typing lost'); await a.click('.crumb'); await until(async () => { const g = (await proj(P().search)).project.goal; return /Find it/.test(g) && /Five seconds/.test(g); }, 'one of the two was lost');
});
c('LV14', 'a blank sprint row being typed outlives a change landing, and is written once', async page => {
  await keepFile(IDS.sprint, async () => {
    await page.go(`#/sprint/${IDS.sprint}`, '.sptab'); await page.click('[data-act="sradd"] >> nth=0'); await page.keyboard.type('Half a ta');
    await cellByApi(IDS.sprint, 'Golden query set', 'points_at', '8'); await until(async () => (await page.$$eval('[data-sc$=":sp"]', x => x.map(e => e.value))).includes('8'), 'nothing landed');
    eq(await page.evaluate(() => [document.activeElement.matches('[data-newrow]'), document.activeElement.value]), [true, 'Half a ta'], 'the new row lost the caret or its text');
    await page.keyboard.type('sk'); await page.click('.crumb'); await until(() => rowAt(IDS.sprint, 'Half a task'), 'not written'); await page.waitForTimeout(500);
    eq((await spPage(IDS.sprint)).rows.filter(r => /^Half/.test(r.task)).length, 1, 'rows written');
  });
});
c('LV12', 'a lost connection says so, comes back by itself, and shows what was missed', async page => {
  let live, up = true; await page.routeWebSocket(/\/ws(\?|$)/, ws => { if (!up) { ws.close({code: 1011}); return; } live = ws; ws.connectToServer(); });
  await page.go(`#/project/${P().search}`); ok(!(await page.$('.lvdown')), 'says it is down while it is up');
  up = false; await live.close({code: 1011}); await page.waitForSelector('.lvdown:visible'); await api('PUT', `/api/projects/${P().search}`, {owner: 'riley'});
  await page.waitForTimeout(300); ok(!/riley/.test(await textOf(page, '[data-act="pkowner"]')), 'not down at all'); up = true;
  await until(async () => /riley/.test(await textOf(page, '[data-act="pkowner"]')) && !(await page.$('.lvdown')), 'did not come back', 12000);
});

c('LV15', 'a box somebody only looked into shows what changed meanwhile, once they leave it', async page => {
  const p = P().search, q = Q().index, sel = `[data-pf="effort_points"][data-q="${q}"]`, was = (await phaseRow(p, q)).effort_points, reads = v => until(async () => await page.inputValue(sel) === String(v), 'the box does not read ' + v);
  await page.go(`#/project/${p}?phase=${q}`); await api('PUT', `/api/phases/${q}`, {effort_points: was + 13}); await reads(was + 13);
  await page.click(sel); await api('PUT', `/api/phases/${q}`, {effort_points: was}); await page.waitForTimeout(700); await page.click('.crumb');
  await reads(was); eq((await phaseRow(p, q)).effort_points, was, 'leaving it wrote something');
});
c('LV16', 'a page whose network dropped takes its own box back, and typing goes on in it', async page => {
  /* The page's side closes and the server's stays open: a network that went without saying so. */
  let mine; await page.routeWebSocket(/\/ws(\?|$)/, ws => { mine = ws; const s = ws.connectToServer(); ws.onClose(() => {}); s.onMessage(m => { try { ws.send(m); } catch (e) {} }); ws.onMessage(m => s.send(m)); });
  const N = 'textarea.notes', first = 'one two ', all = 'one two three four';
  await page.go(`#/project/${P().search}`); await page.fill(N, ''); await page.click('.crumb'); await page.waitForTimeout(400); await page.click(N); await page.keyboard.type(first); await page.waitForTimeout(300);
  await mine.close({code: 1011}); await page.waitForSelector('.lvdown:visible'); await until(async () => !(await page.$('.lvdown')), 'did not come back', 12000); await page.waitForTimeout(500);
  await page.keyboard.type(all.slice(first.length)); eq([await page.inputValue(N), await page.$eval(N, e => e.readOnly)], [all, false], 'locked out of its own box'); ok(await page.$eval('#online', e => e.hidden), 'drawn as somebody else');
  await page.click('.crumb'); await until(async () => (await proj(P().search)).project.notes === all, 'not saved');
});

/* ---------- evidence screenshots ---------- */
async function shots(dir) {
  fs.mkdirSync(dir, {recursive: true});
  const snap = async (page, name) => { await page.mouse.move(1, 1); await page.waitForTimeout(300); await page.screenshot({path: path.join(dir, name + '.png')}); console.log('  shot', name); };
  await reset();
  let page = await openPage({allow: [/.*/]});
  await page.go('#/home', '#attn'); await snap(page, '01-home');
  await page.go('#/plan', '.rm'); await snap(page, '02-plan-timeline');
  await page.go('#/plan?view=board', '.board'); await snap(page, '03-plan-board');
  await page.go('#/plan?view=map', '#map .node'); await snap(page, '04-plan-map');
  await page.go('#/plan?person=jordan&status=dated,active,overdue,ready,done', '.rm'); await page.waitForSelector('.rm-lane .pm'); await snap(page, '05-plan-filter-person');
  await page.go(`#/project/${P().search}`, '.plan'); await snap(page, '06-project-dated');
  await page.go(`#/project/${P().library}`, '.plan'); await snap(page, '07-project-weeks');
  await page.go(`#/project/${P().search}?phase=${Q().index}`, '.pedit'); await page.evaluate(() => window.scrollTo(0, 380)); await snap(page, '08-project-open-phase');
  await page.click(`[data-act="pkphstart"][data-q="${Q().index}"]`); await pickDay(page, iso(add(d((await phaseRow(P().search, Q().index)).start_date), 28)));
  await page.waitForSelector('#mv'); await page.click('#layer [data-cause] >> nth=2'); await page.fill('#why', 'Vendor API slipped to January.'); await snap(page, '09-move-dialog-knock-on');
  await page.click('[data-k="putback"]');
  const usage = (await proj(P().usage)).project;
  await page.go(`#/project/${P().usage}`, '.plan');
  if (!(await page.$('[data-act="finish"]'))) {
    /* Without the amendment 18 backend nothing reads "ready": draw the dialog over a
       read that says it does, so the screenshot shows the page, and say so. */
    await page.route(`**/api/projects/${P().usage}`, async r => { const res = await r.fetch(), j = await res.json(); j.project.derived_stage = 'ready'; await r.fulfill({response: res, json: j}); });
    await page.reload(); await page.waitForSelector('[data-act="finish"]');
    console.log('  shot 10-mark-finished: "ready" simulated in the browser; the backend does not derive it yet');
  }
  if (await page.$('[data-act="finish"]')) { await page.click('[data-act="finish"]'); await page.fill('#endnote', 'Nightly usage export; finance closed November from it.'); await snap(page, '10-mark-finished'); await page.keyboard.press('Escape'); }
  else console.log(`  shot 10-mark-finished skipped: Usage export reads "${usage.derived_stage}", the amendment 18 backend is not in`);
  await page.click('[data-act="settings"]'); await page.waitForSelector('.sheet'); await snap(page, '11-settings');
  await page.ctx.close();
  page = await openPage({dark: true, allow: [/.*/]});
  await page.go(`#/project/${P().search}`, '.plan'); await snap(page, '12-project-dark');
  await page.go('#/home', '#attn'); await snap(page, '13-home-dark');
  await page.ctx.close();
}

/* ---------- run ---------- */
(async () => {
  let code = 0;
  try {
    await startServer();
    SNAPSHOT = await GET('/api/export');
    browser = await chromium.launch();
    /* `late` cases leave sprint files behind, which no other case expects to find. */
    const run = cases.filter(k => !ONLY.length || ONLY.includes(k.id)).sort((a, b) => !!a.late - !!b.late);
    const results = [];
    for (const k of run) {
      await reset();
      const pages = [], extra = async o => { const p = await openPage({...o, allow: [...(k.allow || []), ...((o && o.allow) || [])]}); pages.push(p); return p; };
      const page = await extra(k.page || {});
      let err = null;
      try { await k.fn(page, extra); await page.waitForTimeout(150); } catch (e) { err = e; }
      const probs = pages.flatMap(p => p.problems);
      for (const p of pages) await p.ctx.close().catch(() => {});
      const pass = !err && !probs.length;
      results.push({k, pass});
      console.log(`${pass ? 'PASS' : 'FAIL'}  ${k.id.padEnd(7)} ${k.name}`);
      if (err) console.log(`        ${err instanceof Fail ? '' : 'error: '}${String(err.message).split('\n')[0]}`);
      if (err && process.env.SWEEP_DEBUG) console.log(err.message);
      for (const p of [...new Set(probs)].slice(0, 6)) console.log(`        ${p}`);
    }
    const failed = results.filter(r => !r.pass);
    console.log(`\n${results.length - failed.length} passed, ${failed.length} failed${failed.length ? ': ' + failed.map(r => r.k.id).join(', ') : ''}`);
    if (failed.length) code = 1;
    if (SHOTS) await shots(path.resolve(SHOTS));
  } catch (e) { console.error(e); code = 2; }
  finally { if (browser) await browser.close().catch(() => {}); if (server) server.kill(); }
  process.exit(code);
})();
