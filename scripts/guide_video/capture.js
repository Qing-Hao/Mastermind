#!/usr/bin/env node
/* Screens for the Mastermind guide video, taken from the real new view over
 * made-up data (scripts/ui_server.py: a temporary folder, never the real data/).
 * Same arrangement as scripts/guide_shots.js: avery is "you", jordan/sam/riley
 * are teammates, and a picture is refused if a name from the real sprint
 * template is anywhere on the page.
 *
 *   node scripts/guide_video/capture.js
 * Writes out/shots/<shot>.png (1280 css px wide at 1.5x = 1920 px), and
 * out/shots/shots.json (+ shots.js for the player): per shot its css size and
 * named element boxes.
 */
'use strict';
const {spawn} = require('child_process');
const fs = require('fs');
const path = require('path');
const {chromium} = require('playwright');

const ROOT = path.resolve(__dirname, '../..'), OUT = path.join(__dirname, 'out/shots');
const PY = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv/Scripts/python.exe')].find(p => fs.existsSync(p)) || 'python3', PORT = 9420, PAGE = '/static/calm/index.html';
const ME = 'avery', CAST = ['avery', 'jordan', 'sam', 'riley'], W = 1280, DSF = 1.5;

let server, BASE, IDS, banned = [];
const startServer = () => new Promise((resolve, reject) => {
  server = spawn(PY, [path.join(ROOT, 'scripts/ui_server.py'), '--port', String(PORT)], {cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe']});
  let out = '', err = '';
  const t = setTimeout(() => reject(new Error('server did not start:\n' + err.slice(-2000))), 60000);
  server.stdout.on('data', b => { out += b; const m = /READY (\S+) (\{.*\})/.exec(out); if (m) { clearTimeout(t); BASE = m[1]; IDS = JSON.parse(m[2]); resolve(); } });
  server.stderr.on('data', b => { err += b; });
});
async function api(method, p, body) {
  const r = await fetch(BASE + p, {method, headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  const text = await r.text(); if (!r.ok) throw new Error(`${method} ${p} -> ${r.status} ${text.slice(0, 300)}`);
  return text ? JSON.parse(text) : null;
}
const pad = n => String(n).padStart(2, '0');
const iso = t => `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
const day = n => { const t = new Date(); return iso(new Date(t.getFullYear(), t.getMonth(), t.getDate() + n)); };
const later = (s, n) => { const [y, m, d] = s.split('-').map(Number); return iso(new Date(y, m - 1, d + n)); };

const recast = text => { let i = 0; return text.replace(/^\| @[^|]*\|/gm, was => CAST.some(n => was.includes('@' + n)) || i >= CAST.length ? was : `| @${CAST[i++]} |`); };
async function rename() {
  const rewrite = async p => { const f = await api('GET', p); await api('PUT', p, {text: recast(f.text), mtime: f.mtime}); return f.text; };
  const was = await rewrite('/api/template');
  banned = [...was.matchAll(/^\| @([^|]*?)\s*\|/gm)].map(m => m[1]).filter(n => n && !CAST.includes(n));
  for (const s of await api('GET', '/api/sprints')) await rewrite(`/api/sprints/${s.number}`);
}

async function dress() {
  const P = IDS.projects, n = IDS.sprint, f = await api('GET', `/api/sprints/${n}`);
  await api('PUT', `/api/sprints/${n}`, {mtime: f.mtime, text: f.text.replace('**Sprint Goal:**', "**Sprint Goal:** The new index holds every team's files")
    .replace(/\| Backfill job (D-\d+)/, '| Backfill job $1<br>  ☑ Copy the last two years<br>  ☐ Compare the counts')});
  await api('PUT', `/api/projects/${P.search}`, {goal: '## Goal\nTeams find a document in one query.'});
  /* An older win, so Wins reads like a page in use. */
  await api('POST', '/api/wins', {summary: 'They found last year\'s contract in ten seconds with the new search.', said_by: 'Legal team', project_id: P.search, won_on: day(-6)});
}

/* ---------- the browser ---------- */
let browser, page;
const shots = {};
async function openPage() {
  const ctx = await browser.newContext({viewport: {width: W, height: 800}, deviceScaleFactor: DSF, colorScheme: 'light', reducedMotion: 'reduce'});
  const p = await ctx.newPage(); p.setDefaultTimeout(10000);
  p.on('pageerror', e => { console.error('PAGEERROR', e.message); });
  await p.route('**/auth/status', async r => { const res = await r.fetch(), j = await res.json(); await r.fulfill({response: res, json: {...j, name: ME, armed: true}}); });
  let mine = '';
  await p.routeWebSocket(/\/ws/, ws => { const s = ws.connectToServer(); s.onMessage(m => {
    const said = JSON.parse(m); if (said.type === 'welcome') mine = said.name;
    ws.send(String(m).replace(/guest-\d+/g, g => g === mine ? ME : 'jordan')); }); });
  return p;
}
const go = async (hash, sel = '#view h1', h = 800) => {
  await page.setViewportSize({width: W, height: h});
  await page.goto('about:blank'); await page.goto(BASE + PAGE + hash); await page.waitForSelector(sel);
  await page.addStyleTag({content: '#layer .veil:not([style]){background:rgba(20,20,20,.28)!important} .toast{display:none!important}'});
  await page.waitForTimeout(600);
};
const away = () => page.mouse.move(W - 2, 2);
const loc = s => typeof s === 'string' ? page.locator(s).first() : s;
/* One picture of the whole viewport, plus the boxes the video's cursor and camera aim at. */
async function shot(name, boxes = {}) {
  const text = await page.evaluate(() => document.body.innerText + [...document.querySelectorAll('input, textarea')].map(x => x.value).join('\n'));
  const seen = banned.find(n => text.toLowerCase().includes(n.toLowerCase())); if (seen) throw new Error(`${name}: a real name is on the page`);
  await page.waitForTimeout(350);
  const vp = page.viewportSize(), b = {};
  for (const [k, s] of Object.entries(boxes)) {
    const r = await loc(s).boundingBox(); if (!r) throw new Error(`${name}: nothing at ${k}`);
    b[k] = [r.x, r.y, r.width, r.height].map(v => Math.round(v * 10) / 10);
  }
  await page.screenshot({path: path.join(OUT, name + '.png'), animations: 'disabled'});
  shots[name] = {w: vp.width, h: vp.height, boxes: b};
  console.log(`  ${name}  ${vp.width}x${vp.height}  ${Object.keys(b).join(' ')}`);
}
async function pickDay(on) {
  for (let i = 0; i < 24; i++) {
    const b = await page.$(`#pk [data-day="${on}"]`); if (b) return b.click();
    const first = await page.getAttribute('#pk [data-day]', 'data-day'); await page.click(`#pk [data-cm="${on < first ? -1 : 1}"]`);
  }
  throw new Error('day not in the calendar: ' + on);
}
const section = t => page.locator('.sptab', {has: page.locator('h2', {hasText: t})});
const task = n => page.locator('tr[data-srow]', {has: page.locator(`[data-was="${n}"]`)});
const settle = (ms = 700) => page.waitForTimeout(ms);

async function run() {
  const P = IDS.projects, S = IDS.sprint;
  const T = 'Write 50 test queries', SUB = 'Collect queries from three teams';

  /* ===== 01 Your tasks ===== */
  await go('#/home', '#attn', 800); await away();
  await shot('home', {attn: '#attn', plate: page.locator('#view section.col3').nth(1), coming: page.locator('#view section.col3').nth(2),
    platebox: '.sig.blue', attnbox: '.sig.red', navSprint: 'a:has-text("Sprint") >> nth=0'});

  await go(`#/sprint/${S}`, '.sptab', 1200); await away();
  const pw = section('Product Work');
  await shot('sp_top', {product: pw, addrow: pw.locator('text="Add row"'), stats: '.sptab >> nth=0'});
  await pw.locator('text="Add row"').click(); await settle(500); await away();
  await shot('sp_new', {field: '[data-newrow]'});
  await page.click('[data-newrow]'); await page.keyboard.type(T); await settle(300);
  await shot('sp_typed', {field: '[data-newrow]'});
  await page.keyboard.press('Enter'); await settle(500);
  await page.keyboard.type(SUB); await settle(300);
  await shot('sp_sub', {field: page.locator(`[data-draft]`).first()});
  await page.keyboard.press('Enter'); await settle(500); await page.keyboard.press('Enter'); await settle(500);
  await page.keyboard.type('av'); await page.waitForSelector('#mention'); await settle(300);
  await shot('sp_pic', {field: page.locator('textarea:focus'), mention: '#mention'});
  await page.keyboard.press('Enter'); await page.keyboard.press('Tab'); await settle(300); await page.keyboard.type('3'); await page.keyboard.press('Tab'); await settle(800);
  await page.evaluate(() => document.activeElement && document.activeElement.blur()); await away();
  await shot('sp_filled', {row: task(T), sp: task(T).locator('input.num'), pic: task(T).locator('[aria-label="PIC"]'), prio: task(T).locator('[data-act="srprio"]'), xtag: task(T).locator('.xtag')});
  await task(T).locator('[data-act="srprio"]').click(); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('sp_prio', {prio: task(T).locator('[data-act="srprio"]'), dd: '#pk .dd', high: '#pk button:has-text("High")'});
  await page.click('#pk button:has-text("High")'); await settle(700); await away();
  await shot('sp_high', {row: task(T), prio: task(T).locator('[data-act="srprio"]'), xtag: task(T).locator('.xtag')});
  await task(T).locator('.xtag').click(); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('sp_link1', {xtag: task(T).locator('.xtag'), dd: '#pk .dd', proj: '#pk button:has-text("Search revamp")'});
  await page.click('#pk button:has-text("Search revamp")'); await settle(400);
  await shot('sp_link2', {dd: '#pk .dd', deliv: '#pk button:has-text("Golden query set")'});
  await page.click('#pk button:has-text("Golden query set")'); await settle(900); await away();
  await shot('sp_linked', {row: task(T), tag: task(T).locator('.xtag, .dchip, [data-act="srlink"]'), group: page.locator('tr', {hasText: 'Search revamp'}).first(),
    risk: task('Backfill job').locator('[data-act="srlink"]'), status: task(T).locator('[data-act="srstatus"]')});
  await task(T).locator('[data-act="srstatus"]').click(); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('sp_status', {status: task(T).locator('[data-act="srstatus"]'), dd: '#pk .dd', blocked: '#pk button:has-text("Blocked")'});
  await page.click('#pk button:has-text("Blocked")');
  await page.waitForFunction(() => document.activeElement.placeholder === 'What is it waiting for?'); await settle(300); await away();
  await shot('sp_wait', {field: page.locator('[placeholder="What is it waiting for?"]')});
  await page.keyboard.type('The query list from Finance'); await settle(300);
  await shot('sp_waittyped', {field: page.locator('[placeholder="What is it waiting for?"]')});
  await page.keyboard.press('Enter'); await settle(900); await away();
  await shot('sp_blocked', {row: task(T), status: task(T).locator('[data-act="srstatus"]')});

  /* Late? Raise a challenge on the phase, or move the date with a reason. */
  const q = (await api('GET', `/api/projects/${P.search}`)).phases.find(x => x.id === IDS.phases.harness);
  await go(`#/project/${P.search}?phase=${q.id}`, '.pedit', 1000); await away();
  const chal = `[data-pf="challenge"][data-q="${q.id}"]`;
  await page.locator(chal).scrollIntoViewIfNeeded(); await settle(300);
  await shot('pj_phase', {challenge: chal, pedit: '.pedit', starts: `[data-act="pkphstart"][data-q="${q.id}"]`});
  await page.click(chal); await page.keyboard.type('Finance has not sent the query list yet'); await settle(300);
  await shot('pj_chtyped', {challenge: chal, pedit: '.pedit', starts: `[data-act="pkphstart"][data-q="${q.id}"]`});
  await page.keyboard.press('Enter'); await settle(900); await page.evaluate(() => document.activeElement && document.activeElement.blur()); await away();
  await shot('pj_chsaved', {challenge: chal, pedit: '.pedit', starts: `[data-act="pkphstart"][data-q="${q.id}"]`});
  await go('#/home', '#attn', 800); await away();
  await shot('home_ch', {attn: '#attn', row: page.locator('#attn a', {hasText: 'Relevance harness'}).first()});
  await go(`#/project/${P.search}?phase=${q.id}`, '.pedit', 1000); await away();
  await page.locator(`[data-act="pkphstart"][data-q="${q.id}"]`).scrollIntoViewIfNeeded();
  await page.click(`[data-act="pkphstart"][data-q="${q.id}"]`); await page.waitForSelector('#pk [data-day]'); await settle(300);
  const newDay = later(q.start_date, 7);
  await shot('pj_cal', {starts: `[data-act="pkphstart"][data-q="${q.id}"]`, cal: '#pk > *:not(.pkveil)', day: `#pk [data-day="${newDay}"]`});
  await pickDay(newDay); await page.waitForSelector('#mv'); await settle(500);
  await shot('pj_mv', {dlg: '#layer .rdlg', cause: '#layer [data-cause="Waiting on another team"]', why: '#why'});
  await page.click('#layer [data-cause="Waiting on another team"]'); await page.click('#why');
  await page.keyboard.type('Finance sends the query list a week later.'); await settle(300);
  await shot('pj_mvfilled', {dlg: '#layer .rdlg', cause: '#layer [data-cause="Waiting on another team"]', why: '#why', move: '#layer button:has-text("Move")'});
  await page.click('#layer button:has-text("Put it back")'); await settle(500);

  /* Off camera: Usage export is finished and live, with a log, as guide.md section 8 does it. */
  await go(`#/project/${P.usage}`, '.plan', 900);
  await page.click('text="Mark finished"'); await page.fill('#endnote', 'A usage export every night. Finance closes the month from it.'); await page.check('#endlive');
  await page.click('#endok'); await settle(800);
  await api('PUT', `/api/projects/${P.usage}`, {live_on: day(-12)});
  for (const [ago, text] of [[9, 'Finance runs this on the last day of the month.']]) await api('POST', `/api/projects/${P.usage}/log`, {text, noted_on: day(-ago)});

  /* ===== 02 Something urgent ===== */
  await go(`#/sprint/${S}`, '.sptab', 900);
  const urgent = section('Unplanned');
  await urgent.evaluate(e => window.scrollBy(0, e.getBoundingClientRect().top - 90)); await settle(400); await away();
  await shot('ur_top', {sec: urgent, addrow: urgent.locator('text="Add row"')});
  await urgent.locator('text="Add row"').click(); await settle(500); await away();
  await shot('ur_new', {sec: urgent, field: page.locator('textarea:focus, input:focus')});
  const UT = 'Export was empty for one team';
  await page.keyboard.type(UT); await settle(200);
  await shot('ur_typed', {sec: urgent, field: page.locator('textarea:focus, input:focus')});
  await page.keyboard.press('Tab'); await settle(900);
  await shot('ur_dated', {sec: urgent, row: urgent.locator('tr[data-srow]').first(), field: page.locator('textarea:focus, input:focus')});
  await page.keyboard.type('av'); await page.waitForSelector('#mention'); await page.keyboard.press('Enter'); await page.keyboard.press('Tab'); await settle(300);
  await shot('ur_pic', {sec: urgent, row: urgent.locator('tr[data-srow]').first(), field: page.locator('textarea:focus, input:focus')});
  await page.keyboard.type('1h 30m'); await page.keyboard.press('Tab'); await settle(900);
  await page.fill('[data-sc$=":purpose"]', 'Finance could not close the month'); await page.keyboard.press('Tab');
  await page.fill('[data-sc$=":remarks"]', 'Fixed the same day'); await page.keyboard.press('Tab'); await settle(900);
  await page.evaluate(() => document.activeElement && document.activeElement.blur()); await away();
  await shot('ur_filled', {sec: urgent, row: urgent.locator('tr[data-srow]').first(), time: urgent.locator('[aria-label*="ime"]').first(),
    purpose: '[data-sc$=":purpose"]', remarks: '[data-sc$=":remarks"]', xtag: urgent.locator('.xtag')});
  await urgent.locator('.xtag').click(); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('ur_link', {sec: urgent, xtag: urgent.locator('.xtag'), dd: '#pk .dd', live: '#pk button:has-text("Usage export")'});
  await page.click('#pk button:has-text("Usage export")'); await settle(900); await away();
  await shot('ur_done', {sec: urgent, row: urgent.locator('tr[data-srow]').first()});

  /* ===== 03 Live projects ===== */
  await page.evaluate(() => window.scrollTo(0, 0)); await settle(300);
  await shot('lv_before', {tab: '[data-act="ptab"][data-to="live"]'});
  await page.click('[data-act="ptab"][data-to="live"]'); await settle(600); await away();
  await shot('lv_tab', {tab: '[data-act="ptab"][data-to="live"]', item: 'nav.plist a:has-text("Usage export")'});
  await go(`#/project/${P.usage}`, '[data-k="log-sec"]', 900); await away();
  const came = page.locator('section.sec', {has: page.locator('h2', {hasText: 'What came up'})});
  await shot('lv_page', {log: '[data-k="log-sec"]', input: '#new-log', came, notes: page.locator('h2:has-text("Notes")').first()});
  await page.click('#new-log'); await page.keyboard.type('Two teams open the file in Excel, so keep the column order.'); await settle(300);
  await shot('lv_typed', {log: '[data-k="log-sec"]', input: '#new-log', came});
  await page.keyboard.press('Enter'); await settle(900); await page.evaluate(() => document.activeElement && document.activeElement.blur()); await away();
  await shot('lv_logged', {log: '[data-k="log-sec"]', came});
  /* Notes: the handover box beside the page */
  const nb = 'textarea.notes', nh = page.locator('h2:has-text("Notes")').first();
  await page.evaluate(() => window.scrollTo(0, 0)); await settle(300);
  await shot('lv_notes', {notes: nb, head: nh, log: '[data-k="log-sec"]'});
  await page.click(nb);
  await page.keyboard.type('Decision: one row per team, never merged.\nContact: Finance ops, before any column change.\nWatch out: the job runs at 2am. If it fails, rerun it before 8am.', {delay: 5});
  await page.evaluate(() => document.activeElement && document.activeElement.blur()); await settle(1200); await away();
  const geo = await page.evaluate(() => { const t = document.querySelector('textarea.notes'), cs = getComputedStyle(t), r = t.getBoundingClientRect();
    const pl = parseFloat(cs.paddingLeft), pt = parseFloat(cs.paddingTop), pr = parseFloat(cs.paddingRight), lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
    return {x: r.x + pl, y: r.y + pt, w: r.width - pl - pr, lh, rows: Math.round((t.scrollHeight - pt - parseFloat(cs.paddingBottom)) / lh)}; });
  await shot('lv_noted', {notes: nb, head: nh, log: '[data-k="log-sec"]'});
  shots.lv_noted.geo = geo; console.log('  notes geo', JSON.stringify(geo));
  await page.click('[data-act="ptab"][data-to="plan"]'); await settle(400);

  /* ===== 04 Share a win ===== */
  await go('#/wins', '#view h1', 800); await away();
  await shot('wn_page', {btn: 'button:has-text("Share a win")', list: '#view'});
  await page.click('button:has-text("Share a win")'); await page.waitForSelector('#fm'); await settle(400); await away();
  await shot('wn_dlg', {dlg: '#fm', ours: '#fm [data-w="ours"]', theirs: '#fm [data-w="theirs"]', summary: '#fm [name=summary]', about: '#fm [data-ff="project_id"]'});
  await page.click('#fm [name=summary]'); await page.keyboard.type('Finance closed the month in five minutes, not two hours, with the usage export.'); await settle(300);
  await shot('wn_typed', {dlg: '#fm', summary: '#fm [name=summary]', about: '#fm [data-ff="project_id"]'});
  await page.click('#fm [data-ff="project_id"]'); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('wn_about', {dlg: '#fm', about: '#fm [data-ff="project_id"]', dd: '#pk .dd', usage: '#pk button:has-text("Usage export")'});
  await page.click('#pk button:has-text("Usage export")'); await settle(400); await away();
  await shot('wn_ready', {dlg: '#fm', about: '#fm [data-ff="project_id"]', share: '#fm button[type=submit]'});
  await page.click('#fm button[type=submit]'); await settle(1000); await away();
  await shot('wn_done', {first: page.locator('#view article, #view .win, #view [class*=win]').first(), btn: 'button:has-text("Share a win")'});

  /* ===== 05 Capture an idea ===== */
  await go('#/plan', '#view h1', 1000); await away();
  const ni = '[placeholder="New idea, then Enter"]';
  await shot('id_plan', {input: ni, ideas: page.locator('h2:has-text("Ideas")').first()});
  await page.click(ni); await page.keyboard.type('Self-serve reports'); await settle(300);
  await shot('id_typed', {input: ni});
  await page.keyboard.press('Enter'); await settle(1000); await away();
  await shot('id_added', {chip: page.locator('#view :text-is("Self-serve reports")').first(), input: ni});
  await page.locator('#view :text-is("Self-serve reports")').first().click(); await page.waitForSelector('.pgrid'); await settle(700); await away();
  await shot('id_page', {title: '.pgrid h1', owner: '[data-act="pkowner"]', goal: '.pgrid .goalbox, [data-goalbox="goal"]'});
  await page.click('[data-act="pkowner"]'); await page.waitForSelector('#pk .dd'); await settle(300);
  await shot('id_ownerdd', {owner: '[data-act="pkowner"]', dd: '#pk .dd', sam: '#pk button:has-text("sam")'});
  await page.click('#pk button:has-text("sam")'); await settle(800); await away();
  await shot('id_owned', {owner: '[data-act="pkowner"]', title: '.pgrid h1', goal: '.pgrid .goalbox, [data-goalbox="goal"]'});

  /* End card helper: the sidebar's How to use it */
  await go('#/home', '#attn', 1000); await away();
  await shot('end_home', {howto: 'text="How to use it"', whatsnew: 'text="What\'s new"'});
}

(async () => {
  let code = 0;
  try {
    fs.mkdirSync(OUT, {recursive: true});
    await startServer(); await rename(); await dress();
    browser = await chromium.launch(); page = await openPage(); await run();
  } catch (e) { console.error(e); code = 1; }
  finally {
    const all = JSON.stringify({dsf: DSF, ids: IDS, shots}, null, 1);
    fs.writeFileSync(path.join(OUT, 'shots.json'), all); fs.writeFileSync(path.join(OUT, 'shots.js'), `window.SHOTS=${all};\n`);
    if (browser) await browser.close().catch(() => {}); if (server) server.kill();
  }
  process.exit(code);
})();
