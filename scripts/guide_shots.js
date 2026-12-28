#!/usr/bin/env node
/* The screenshots in docs/guide.md, taken again from the page as it is now.
 *
 *   node scripts/guide_shots.js                 write docs/guide/*.png
 *   node scripts/guide_shots.js --out DIR       write them somewhere else
 *   node scripts/guide_shots.js --port 9205     another port
 *
 * Run it after changing anything the guide shows, then look at every picture.
 * It presses the same buttons the guide names, so a step that cannot find its
 * button stops the run: that sentence of the guide is out of date too.
 *
 * Starts scripts/ui_server.py (made-up data in a temporary folder, never the
 * real data/, sprints/ or templates/) and adds to it over the API. Two things
 * are dressed in the browser, because sign-in is off on that server: who is
 * looking (`/auth/status`), and the names on the live connection, where people
 * would otherwise be guest-1 and guest-2.
 *
 * The repository is public. The sprint template can name real people, so the
 * temporary copy is given made-up ones first, and a picture is refused if any
 * name from the original template is anywhere on the page.
 *
 * Not a *_check.js: it needs Playwright and a browser, which CI does not have.
 */
'use strict';
const {spawn} = require('child_process');
const fs = require('fs');
const path = require('path');
const {chromium} = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const opt = k => { const i = process.argv.indexOf(k); return i >= 0 ? process.argv[i + 1] : null; };
const PORT = +(opt('--port') || 9205), OUT = path.resolve(opt('--out') || path.join(ROOT, 'docs/guide'));
const PY = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv/Scripts/python.exe')].find(p => fs.existsSync(p)) || 'python3';
const PAGE = '/static/calm/index.html';   // the file itself, so the shots do not depend on which address serves it
const ME = 'avery', COLLEAGUE = 'jordan', CAST = ['avery', 'jordan', 'sam', 'riley'];
const WIDTH = 1280;

const pad = n => String(n).padStart(2, '0');
const iso = t => `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
const day = n => { const t = new Date(); return iso(new Date(t.getFullYear(), t.getMonth(), t.getDate() + n)); };
const later = (s, n) => { const [y, m, d] = s.split('-').map(Number); return iso(new Date(y, m - 1, d + n)); };

/* ---------- the server ---------- */
let server, BASE, IDS;
const startServer = () => new Promise((resolve, reject) => {
  server = spawn(PY, [path.join(ROOT, 'scripts/ui_server.py'), '--port', String(PORT)], {cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe']});
  let out = '', err = '';
  const t = setTimeout(() => reject(new Error('server did not start:\n' + err.slice(-2000))), 60000);
  server.stdout.on('data', b => { out += b; const m = /READY (\S+) (\{.*\})/.exec(out); if (m) { clearTimeout(t); BASE = m[1]; IDS = JSON.parse(m[2]); resolve(); } });
  server.stderr.on('data', b => { err += b; });
  server.on('exit', c => { clearTimeout(t); if (!BASE) reject(new Error(`server exited ${c}:\n${err.slice(-2000)}`)); });
});
async function api(method, p, body) {
  const r = await fetch(BASE + p, {method, headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  const text = await r.text(); if (!r.ok) throw new Error(`${method} ${p} → ${r.status} ${text.slice(0, 300)}`);
  return text ? JSON.parse(text) : null;
}

/* ---------- no real name reaches a picture ---------- */
let banned = [];
const recast = text => { let i = 0; return text.replace(/^\| @[^|]*\|/gm, was => CAST.some(n => was.includes('@' + n)) || i >= CAST.length ? was : `| @${CAST[i++]} |`); };
async function rename() {
  const rewrite = async p => { const f = await api('GET', p); await api('PUT', p, {text: recast(f.text), mtime: f.mtime}); return f.text; };
  const was = await rewrite('/api/template');
  banned = [...was.matchAll(/^\| @([^|]*?)\s*\|/gm)].map(m => m[1]).filter(n => n && !CAST.includes(n));
  for (const s of await api('GET', '/api/sprints')) await rewrite(`/api/sprints/${s.number}`);
}

/* ---------- the browser ---------- */
let browser;
async function openPage(name) {
  const ctx = await browser.newContext({viewport: {width: WIDTH, height: 900}, deviceScaleFactor: 2, colorScheme: 'light', reducedMotion: 'reduce'});
  const page = await ctx.newPage(); page.setDefaultTimeout(10000);
  page.on('pageerror', e => { throw e; });
  await page.route('**/auth/status', async r => { const res = await r.fetch(), j = await res.json(); await r.fulfill({response: res, json: {...j, name, armed: true}}); });
  let mine = '';
  await page.routeWebSocket(/\/ws/, ws => { const s = ws.connectToServer(); s.onMessage(m => {
    const said = JSON.parse(m); if (said.type === 'welcome') mine = said.name;
    ws.send(String(m).replace(/guest-\d+/g, g => g === mine ? name : COLLEAGUE)); }); });
  page.go = async (hash, sel = '#view h1') => { await page.goto('about:blank'); await page.goto(BASE + PAGE + hash); await page.waitForSelector(sel);
    /* Behind a dialog, one plain colour: half-hidden words round its edge only distract. */
    await page.addStyleTag({content: '#layer .veil:not([style]){background:#e7e7e4!important}'}); await page.waitForTimeout(600); };
  return page;
}
/* The area round what `sels` match, `room` pixels wider on each side; `sels` empty is the window. */
async function shot(page, name, sels = [], {room = 16, height = 0, width = 0} = {}) {
  const text = await page.evaluate(() => document.body.innerText + [...document.querySelectorAll('input, textarea')].map(x => x.value).join('\n'));
  const seen = banned.find(n => text.toLowerCase().includes(n.toLowerCase())); if (seen) throw new Error(`${name}: a name from the real template is on the page`);
  await page.evaluate(() => document.activeElement && document.activeElement.matches('button') && document.activeElement.blur());
  await page.waitForTimeout(350);
  const wide = page.viewportSize().width;
  let clip = {x: 0, y: 0, width: width || wide, height: 900};
  if (sels.length) {
    const box = [];
    for (const s of sels) { const b = await (typeof s === 'string' ? page.locator(s).first() : s).boundingBox(); if (!b) throw new Error(`${name}: nothing at ${s}`); box.push(b); }
    const x = Math.max(0, Math.min(...box.map(b => b.x)) - room), y = Math.max(0, Math.min(...box.map(b => b.y)) - room);
    clip = {x, y, width: Math.min(wide, Math.max(...box.map(b => b.x + b.width)) + room) - x, height: Math.max(...box.map(b => b.y + b.height)) + room - y};
  }
  if (height) clip.height = height;
  const file = path.join(OUT, name + '.png');
  await page.screenshot({path: file, clip, animations: 'disabled'});
  console.log(`  ${name}.png  ${Math.round(clip.width)}x${Math.round(clip.height)}  ${Math.round(fs.statSync(file).size / 1024)} KB`);
}
/* Tall enough that nothing the clip needs is under the fold. */
const tall = (page, h, w = WIDTH) => page.setViewportSize({width: w, height: h});
const saved = page => page.waitForSelector('.toast');
const quiet = page => page.evaluate(() => document.querySelectorAll('.toast').forEach(t => t.remove()));
async function pickDay(page, on) {
  for (let i = 0; i < 24; i++) {
    const b = await page.$(`#pk [data-day="${on}"]`); if (b) return b.click();
    const first = await page.getAttribute('#pk [data-day]', 'data-day'); await page.click(`#pk [data-cm="${on < first ? -1 : 1}"]`);
  }
  throw new Error('day not in the calendar: ' + on);
}
const section = (page, title) => page.locator('.sptab', {has: page.locator('h2', {hasText: title})});
const task = (page, name) => page.locator('tr[data-srow]', {has: page.locator(`[data-was="${name}"]`)});

/* ---------- the plan, dressed for the guide ---------- */
async function dress() {
  const P = IDS.projects;
  await api('PUT', `/api/projects/${P.library}`, {goal: '## Goal\nAnalysts reuse reviewed queries.\n\n## Objective\nHalf of new reports start from the library.\n\n## Success criteria\nThree teams use it every week.'});
  await api('PUT', `/api/projects/${P.search}`, {goal: '## Goal\nTeams find a document in one query.', notes: 'The vendor connector ships in January.\nAsk @riley about the old index.'});
  const phases = (await api('GET', `/api/projects/${P.library}`)).phases;
  for (const [i, names] of [['List of all queries', 'Owner for each query'], ['Review checklist', 'Search page'], ['Dashboards moved']].entries())
    for (const [k, name] of names.entries()) await api('POST', `/api/phases/${phases[i].id}/deliverables`, {name, done: false});
  /* The sprint that is running: a task with subtasks. */
  const n = IDS.sprint, f = await api('GET', `/api/sprints/${n}`);
  await api('PUT', `/api/sprints/${n}`, {mtime: f.mtime, text: f.text.replace('**Sprint Goal:**', "**Sprint Goal:** The new index holds every team's files")
    .replace(/\| Backfill job (D-\d+)/, '| Backfill job $1<br>  ☑ Copy the last two years<br>  ☐ Compare the counts')});
}

async function shots() {
  const P = IDS.projects, page = await openPage(ME);

  /* 1. Home */
  await page.go('#/home', '#attn'); await shot(page, 'home', [], {height: 620});

  /* 2-3. An idea, and its plan */
  await tall(page, 1500);
  await page.go(`#/project/${P.library}`, '.plan');
  await shot(page, 'idea', ['.pgrid .crumb', '.promo'], {room: 20});
  await tall(page, 2000, 1600);
  await page.click('.nm[data-tw] >> nth=0'); await page.waitForSelector('.pedit'); await page.mouse.move(700, 5);
  await shot(page, 'plan', [page.locator('.sec', {has: page.locator('h2:text-is("Plan")')})], {room: 14});

  /* 4. A date that moves */
  const q = (await api('GET', `/api/projects/${P.search}`)).phases.find(x => x.id === IDS.phases.harness);
  await tall(page, 900);
  await page.go(`#/project/${P.search}?phase=${q.id}`, '.pedit');
  await page.click(`[data-act="pkphstart"][data-q="${q.id}"]`); await pickDay(page, later(q.start_date, 7));
  await page.waitForSelector('#mv'); await page.click('#layer [data-cause="Waiting on another team"]'); await page.check('#layer [data-rip="0"]');
  await page.fill('#why', 'The vendor sends the test data a week later.');
  await shot(page, 'move-date', ['#layer .rdlg'], {room: 12});
  await page.click('#layer button:has-text("Put it back")');

  /* 5. Finished, and in use */
  await page.go(`#/project/${P.usage}`, '.plan');
  await page.click('text="Mark finished"'); await page.fill('#endnote', 'A usage export every night. Finance closes the month from it.'); await page.check('#endlive');
  await shot(page, 'finish', ['#layer .rdlg'], {room: 12});
  await page.click('#endok'); await saved(page);
  await api('PUT', `/api/projects/${P.usage}`, {live_on: day(-12)});
  for (const [ago, text] of [[9, 'Finance runs this on the last day of the month.'], [2, 'Two teams open the file in Excel, so keep the column order.']]) await api('POST', `/api/projects/${P.usage}/log`, {text, noted_on: day(-ago)});
  await api('POST', '/api/projects', {name: 'Usage export by team', owner: 'sam', track: 'Data', stage: 'idea', kind: 'enhancement', enhances: P.usage});

  /* 6. Daily work in the sprint */
  await tall(page, 1300);
  await page.go(`#/sprint/${IDS.sprint}`, '.sptab');
  await task(page, 'Golden query set').locator('[data-act="srstatus"]').click(); await page.click('#pk button:has-text("Blocked")');
  await page.waitForFunction(() => document.activeElement.placeholder === 'What is it waiting for?');
  await page.keyboard.type('Test data from the vendor, promised for Friday'); await page.keyboard.press('Enter'); await page.waitForTimeout(900); await quiet(page);
  await page.mouse.move(5, 5);
  await shot(page, 'sprint', ['.keys', section(page, 'Product Work')], {room: 12});

  /* 7. Something urgent, tagged with the live project it was for */
  const urgent = section(page, 'Unplanned');
  await urgent.locator('text="Add row"').click(); await page.keyboard.type('Export was empty for one team'); await page.keyboard.press('Tab'); await page.waitForTimeout(900);
  await page.keyboard.type('sam'); await page.waitForSelector('#mention'); await page.keyboard.press('Enter'); await page.keyboard.press('Tab');
  await page.keyboard.type('1h 30m'); await page.keyboard.press('Tab'); await page.waitForTimeout(900);
  await page.fill('[data-sc$=":purpose"]', 'Finance could not close the month'); await page.keyboard.press('Tab');
  await page.fill('[data-sc$=":remarks"]', 'Fixed the same day'); await page.keyboard.press('Tab'); await page.waitForTimeout(900); await quiet(page);
  await urgent.locator('.xtag').click(); await page.waitForSelector('#pk .dd');
  await shot(page, 'urgent', [urgent, '#pk .dd'], {room: 12});
  await page.click('#pk button:has-text("Usage export")'); await saved(page); await page.waitForTimeout(600);

  /* 8. What a live project's page keeps */
  await tall(page, 850);
  await page.go(`#/project/${P.usage}`, '[data-k="log-sec"]');
  await shot(page, 'live', [], {height: 850, width: 958});   // the Notes panel is the next column

  /* 9. What was changed, and a way back. Each version here is made by a put back, which always starts one. */
  const n = IDS.sprint, read = () => api('GET', `/api/sprints/${n}`), write = async change => { const f = await read(); await api('PUT', `/api/sprints/${n}`, {text: change(f.text), mtime: f.mtime}); };
  const version = async () => { const f = await read(), v = (await api('GET', `/api/sprints/${n}/history`)).versions.find(x => x.snapshot); await api('POST', `/api/sprints/${n}/restore`, {name: v.snapshot}); await write(() => f.text); };
  await version(); const before = (await read()).text;
  await write(t => t.replace(/(\| Golden query set[^|]*\|[^|]*\|[^|]*\|) *3 */, '$1 8 ').split('\n').filter(l => !/Spacing inventory/.test(l)).join('\n'));
  await page.route('**/history*', async r => { const res = await r.fetch(), j = await res.json(); j.versions.forEach((v, i) => { v.authors = [[COLLEAGUE], [ME, 'sam'], ['riley']][i % 3]; }); await r.fulfill({response: res, json: j}); });
  await tall(page, 900); await page.go(`#/sprint/${n}`, '.sptab'); await page.click('text="History"'); await page.waitForSelector('#histbody .hx');
  await shot(page, 'history', ['.hist'], {room: 12});
  await page.keyboard.press('Escape'); await page.unroute('**/history*'); await write(() => before);

  /* 10. The next sprint */
  await tall(page, 900);
  await page.go(`#/sprint/${IDS.next_sprint}`, '.sptab');
  await page.click('.sptools >> text="New sprint"'); await page.waitForSelector('#nsp'); await page.uncheck('[data-carry="2"]');
  await shot(page, 'new-sprint', ['#nsp'], {room: 12});
  await page.keyboard.press('Escape');

  /* 11. A win */
  await page.go('#/wins'); await page.click('text="Share a win"'); await page.click('text="Somebody recognised us"');
  await page.fill('#fm [name=summary]', 'They asked if their department can use the export too.'); await page.fill('#fm [name=said_by]', 'Finance team');
  await shot(page, 'win', ['#fm'], {room: 12});

  /* 12. Two people on one page */
  const other = await openPage(COLLEAGUE);
  await page.go(`#/project/${P.search}`, '[data-goalbox="goal"]'); await other.go(`#/project/${P.search}`, '[data-goalbox="goal"]');
  await other.click('[data-goalbox="goal"]'); await page.waitForSelector('[data-goalbox="goal"].held'); await page.waitForSelector('#online .lvu');
  await page.mouse.move(5, 5);
  await shot(page, 'together', ['.pgrid .crumb', '.goalbox', '#online'], {room: 16, height: 510});
}

(async () => {
  let code = 0;
  try {
    fs.mkdirSync(OUT, {recursive: true});
    await startServer(); await rename(); await dress();
    browser = await chromium.launch(); await shots();
  } catch (e) { console.error(e); code = 1; }
  finally { if (browser) await browser.close().catch(() => {}); if (server) server.kill(); }
  process.exit(code);
})();
