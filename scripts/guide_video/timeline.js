/* The guide video's script: for each section, why it helps -> how (the step strip)
 * -> what you get. Times are seconds; coordinates are the captured page's CSS px,
 * and box names are the ones capture.js measured. A new video gets its own copy. */
(() => {
const S = SHOTS.shots;
const TL = {dips: [], shots: [], cam: [], cur: [], clicks: [], wipes: [], hls: [], cos: [], stamps: [], masks: [], whys: [], steps: [], pays: [], whooshes: [], bursts: [], end: 0};
let T = 0, CUR = 'home', lastCam = [640, 400, 1], lastCur = [1100, 700, 0];
const MOVE = .6;                       // cursor move
const CPS = 15;                         // typed characters per second (2-3x real)

const B = (k, shot = CUR) => { const b = S[shot].boxes[k]; if (!b) throw new Error(`no box ${k} in ${shot}`); return {x: b[0], y: b[1], w: b[2], h: b[3], cx: b[0] + b[2] / 2, cy: b[1] + b[3] / 2}; };
const wait = d => { T += d; };
const show = (name, fade = .15, path) => { TL.shots.push({t: T, name, fade, path}); CUR = name; };
const camTo = (cx, cy, z, dur = .6) => { TL.cam.push([T, ...lastCam], [T + dur, cx, cy, z]); lastCam = [cx, cy, z]; };
const camCut = (cx, cy, z) => { TL.cam.push([T, ...lastCam], [T + .001, cx, cy, z]); lastCam = [cx, cy, z]; };
const frame = (k, z, dur = .6, dx = 0, dy = 0, shot = CUR) => { const b = B(k, shot); camTo(b.cx + dx, b.cy + dy, z, dur); };
const tbl = (cy, dur = .55, z = 1.4) => camTo(300 + 560 / (1120 / 1280 * z), cy, z, dur);
const curTo = (x, y, dur = MOVE, vis = 1) => { TL.cur.push([T, ...lastCur], [T + dur, x, y, vis]); lastCur = [x, y, vis]; T += dur; };
const point = (k, dur = MOVE, fx = .5, fy = .5, shot = CUR) => { const b = B(k, shot); curTo(b.x + b.w * fx, b.y + b.h * fy, dur); };
const curHide = () => { TL.cur.push([T, ...lastCur], [T + .15, lastCur[0], lastCur[1], 0]); lastCur = [lastCur[0], lastCur[1], 0]; };
const curPark = (x, y) => { TL.cur.push([T, ...lastCur], [T + .001, x, y, 0]); lastCur = [x, y, 0]; };
const click = (next, fade = .12, path) => { TL.clicks.push(T); wait(.22); if (next) show(next, fade, path); };
const type = (next, k, text, pad = [4, 3]) => {
  const b = B(k, next), dur = Math.max(.35, text.length / CPS), mask = {x: b.x + 3, y: b.y + 3, w: b.w - 6, h: b.h - 6};
  TL.wipes.push({shot: next, x: b.x - pad[0], y: b.y - pad[1], w: b.w + 2 * pad[0], h: b.h + 2 * pad[1], t0: T, t1: T + dur, tEnd: T + dur + .04, chars: text.length, mask});
  T += dur; show(next, 0);
};
const reveal = (next, k, until, pad = [4, 3]) => { const b = B(k, next); TL.wipes.push({shot: next, x: b.x - pad[0], y: b.y - pad[1], w: b.w + 2 * pad[0], h: b.h + 2 * pad[1], t0: T, t1: T, tEnd: until, chars: 1}); };
const hl = (k, dur, pad = 6, shot = CUR) => { const b = B(k, shot); TL.hls.push({...b, t0: T, t1: T + dur, pad}); };
/* a callout pinned beside box k: side r|l|t|b, starting now, for dur seconds (does not advance time) */
const co = (text, k, side = 'r', dur = 1.8, shot = CUR, fx, fy) => {
  const b = B(k, shot); fx ??= side === 'r' ? 1 : side === 'l' ? 0 : .5; fy ??= side === 't' ? 0 : side === 'b' ? 1 : .5;
  TL.cos.push({text, side, ax: b.x + b.w * fx, ay: b.y + b.h * fy, t0: T, t1: T + dur});
};
const scene = (name, path, cx, cy, z) => { TL.dips.push(T); TL.whooshes.push(T - .1); show(name, 0, path); camCut(cx, cy, z); };
const stamp = (n, label) => { TL.stamps.push({t0: T, d: .9, n, label}); TL.whooshes.push(T); };

let SEC = null;
/* a callout pinned at a page point rather than a box */
const coAt = (text, ax, ay, side, dur) => TL.cos.push({text, side, ax, ay, t0: T, t1: T + dur});
/* typing that wraps over several rows of a textarea: each row wipes in turn */
const typeRows = (next, under, rows, cps, notes = {}) => {
  const g = S[next].geo, start = T, first = TL.wipes.length;
  TL.masks.push({x: g.x - 3, y: g.y - 3, w: g.w + 6, h: 3 * g.lh + 6, t0: start, t1: 0});
  rows.forEach((r, i) => { if (notes[i]) coAt(notes[i], g.x - 6, g.y + (i + .5) * g.lh, 'l', 2.0);
    const d = Math.max(.25, r.length / cps); TL.wipes.push({shot: next, x: g.x - 3, y: g.y + i * g.lh, w: g.w + 6, h: g.lh, t0: T, t1: T + d, tEnd: 0, chars: r.length}); T += d; });
  for (let i = first; i < TL.wipes.length; i++) TL.wipes[i].tEnd = T + .04;
  TL.masks[TL.masks.length - 1].t1 = T + .04; show(next, 0);
};
const why = (n, label, text, d = 2.8) => { TL.whys.push({t0: T, d, n, label, text}); TL.whooshes.push(T); curHide(); T += d; };
const steps = (n, label, items) => { SEC = {n, label, items}; step(0); };
const step = i => TL.steps.push({t: T, n: SEC.n, label: SEC.label, items: SEC.items, cur: i});
const pay = (text, d = 2.6) => { step(SEC.items.length); TL.pays.push({t0: T, d, text}); T += d; };


/* ================= TITLE (2 s) ================= */
TL.title = {t1: 2.0};
show('home', 0, '/#/home'); camCut(760, 380, 1.0); curPark(1100, 600);
wait(2.0);

/* ================= 01 YOUR TASKS ================= */
why('01', 'Your tasks', 'Never wonder<br>what\u2019s next.');
steps('01', 'Your tasks', ['Check your plate', 'Add the task', 'Link it to the plan', 'Flag if stuck']); wait(.3);
co('Your day, <em>at a glance</em>', 'attnbox', 'b', 2.0, 'home', .5, 1); curTo(820, 420, .6); wait(1.4);
frame('plate', 1.45, .7, 0, -30); hl('plate', 2.6); wait(.4);
co('Yours: as <em>PIC</em> or <em>reviewer</em>', 'plate', 'r', 2.4); point('plate', MOVE, .35, .35); wait(1.9);
step(1); camTo(640, 330, 1.0, .6); point('navSprint', .6, .4); click(null);
scene('sp_top', '/#/sprint/1', 640, 640, 1.15); wait(.4);
tbl(B('addrow').cy - 120, .7, 1.3); point('addrow', .6, .6); click('sp_new', .1);
tbl(B('field').cy - 40); wait(.3);
type('sp_typed', 'field', 'Write 50 test queries'); wait(.3);
co('<em>Enter</em> adds a subtask', 'field', 'b', 1.9, 'sp_typed', .3, 1); wait(.5);
show('sp_sub', 0); type('sp_sub', 'field', 'Collect queries from three teams'); wait(.5);
tbl(B('field', 'sp_pic').cy + 20, .6);
type('sp_pic', 'field', 'av'); reveal('sp_pic', 'mention', T + 1.0, [2, 2]);
co('Pick who does it', 'field', 'l', 1.6, 'sp_pic', 0, .5); wait(1.0);
show('sp_filled', .12); co('Story points', 'sp', 't', 1.5, 'sp_filled'); wait(1.3);
tbl(B('row').cy + 30, .6); point('prio'); click('sp_prio'); wait(.4); point('high', .45, .25); click('sp_high');
co('How urgent it is', 'prio', 'b', 1.6, 'sp_high'); wait(1.0);
step(2); point('xtag'); click('sp_link1'); co('Which <em>deliverable</em> it serves', 'proj', 'r', 2.8, 'sp_link1'); wait(.5);
point('proj', .45, .3); click('sp_link2'); wait(.5); point('deliv', .5, .3); click('sp_linked', .18);
tbl(B('row').cy - 70, .7); wait(.4); hl('tag', 2.0, 4); co('Now part of <em>D-3</em>', 'tag', 'r', 2.0, 'sp_linked', 1, .5); wait(1.9);
hl('risk', 3.0, 4); point('risk', .55, .6); co('<em>at risk</em>: its phase ends before the sprint', 'risk', 'r', 3.0); wait(2.9);
step(3); camTo(820, B('status').cy + 60, 1.4, .6); point('status'); click('sp_status'); wait(.4); point('blocked', .45, .3); click('sp_wait', 0);
tbl(B('field', 'sp_wait').cy + 20, .6); wait(.25);
co('Blocked? <em>Say what it waits for</em>', 'field', 't', 2.6, 'sp_wait', .25, 0);
type('sp_waittyped', 'field', 'The query list from Finance'); wait(.4); show('sp_blocked', .12); wait(.6);
pay('Your work and the plan stay in step');

/* late: challenge, or move it yourself */
scene('pj_phase', '/#/project/1', B('pedit', 'pj_phase').cx, B('pedit', 'pj_phase').cy, 1.35);
why('01', 'Running late', 'Warn early, without<br>calling a meeting.');
steps('01', 'Running late', ['Raise a challenge', 'Or move the date, with a reason', 'Everyone sees it']); wait(.3);
co('Say <em>what\u2019s in the way</em>', 'challenge', 't', 2.4, 'pj_phase', .3, 0);
point('challenge', .6, .2); click(null);
type('pj_chtyped', 'challenge', 'Finance has not sent the query list yet', [-8, -6]); wait(.4); show('pj_chsaved', .12); wait(.9);
step(1); co('Or move the date <em>yourself</em>', 'starts', 't', 2.2, 'pj_chsaved');
point('starts', .6, .3); click('pj_cal'); frame('cal', 1.2, .6); wait(.5); point('day', .5); click('pj_mv', .18);
camTo(640, 560, 1.05, .7); wait(.5);
co('See what it <em>knocks on</em>', 'cause', 't', 1.6, 'pj_mvfilled', .5, -2.6); wait(1.5);
point('cause', .55); click(null); reveal('pj_mvfilled', 'cause', T + 5.0, [3, 3]);
co('Pick a cause, <em>write one sentence</em>', 'cause', 't', 3.2, 'pj_mvfilled'); wait(.9);
point('why', .45, .2); click(null); type('pj_mvfilled', 'why', 'Finance sends the query list a week later.', [-10, -8]); wait(.3);
frame('move', 1.05, .6, -200, -120); point('move', .5); co('Nothing moves <em>until you press it</em>', 'move', 't', 2.2, 'pj_mvfilled', .5, 0); wait(2.1);
step(2); scene('home_ch', '/#/home', B('attn', 'home_ch').cx + 150, B('attn', 'home_ch').cy, 1.25); curPark(700, 600); wait(.3);
point('row', .6, .45); hl('row', 4.6, 5); co('The challenge, <em>on everyone\u2019s Home</em>', 'row', 'r', 2.0); wait(2.0);
pay('Everyone sees it on Home');

/* ================= 02 SOMETHING URGENT ================= */
scene('ur_top', '/#/sprint/1', B('sec', 'ur_top').cx, B('sec', 'ur_top').cy + 60, 1.2); curPark(900, 500);
why('02', 'Something urgent', 'Support work stops<br>being invisible.');
steps('02', 'Something urgent', ['Log it', 'Time it took', 'Tag the live project']); wait(.3);
co('Support call? <em>Log it here</em>', 'sec', 't', 2.2, 'ur_top', .2, 0);
curTo(600, 380, .5); point('addrow', .5, .6); click('ur_new', .1); tbl(B('field', 'ur_new').cy + 40, .6, 1.35); wait(.2);
type('ur_typed', 'field', 'Export was empty for one team'); wait(.2); click('ur_dated', .12);
co('Today\u2019s date: <em>already in</em>', 'row', 'b', 2.0, 'ur_dated', .04, 1); wait(1.3); show('ur_pic', .12); wait(.3);
step(1); type('ur_filled', 'time', '1h 30m', [10, 4]); co('How long it took', 'time', 't', 2.0, 'ur_filled'); wait(.7);
reveal('ur_filled', 'purpose', T, [2, 2]); co('Why it mattered', 'purpose', 'b', 1.8, 'ur_filled', .3, 1); type('ur_filled', 'remarks', 'Fixed the same day'); wait(1.1);
step(2); point('xtag'); click('ur_link'); wait(.3); co('The <em>live</em> project it was for', 'live', 'r', 2.2, 'ur_link'); point('live', .5, .25); wait(.5); click('ur_done', .15);
hl('row', 2.9, 4); wait(.3);
pay('It shows on that project\u2019s page');

/* ================= 03 LIVE PROJECTS ================= */
scene('lv_before', '/#/sprint/1', 500, 330, 1.0); curPark(800, 450);
why('03', 'Live projects', 'The next person doesn\u2019t<br>have to ask you.');
steps('03', 'Live projects', ['Open Live', 'See what came up', 'Log a lesson', 'Keep the notes']); wait(.3);
curTo(500, 380, .5); point('tab', .5, .5); click('lv_tab', .15);
co('<em>Live</em>: what people use today', 'tab', 'r', 1.5, 'lv_tab'); wait(.9); point('item', .5, .3); click(null);
step(1); scene('lv_page', '/#/project/3', 600, 430, 1.0); wait(.5);
frame('came', 1.35, .7, 40, -10); hl('came', 3.0, 6); point('came', .55, .45, .55);
co('Your urgent task, <em>already here</em>', 'came', 't', 3.0, 'lv_page', .5, 0); wait(2.9);
step(2); frame('log', 1.35, .6, 40, 20); point('input', .5, .2); click(null);
co('What you learned, <em>one line</em>', 'input', 't', 3.0, 'lv_page', .5, 0);
type('lv_typed', 'input', 'Two teams open the file in Excel, so keep the column order.', [-2, -4]); wait(.4); click('lv_logged', .12); wait(.8);
step(3); show('lv_notes', .15); frame('head', 1.45, .7, 60, 150, 'lv_notes'); wait(.3);
co('Notes: for <em>whoever picks this up</em>', 'head', 'l', 2.4, 'lv_notes', 0, .5); point('notes', .6, .25, .12); click(null); curTo(1262, 330, .35);
typeRows('lv_noted', 'lv_notes', ['Decision: one row per team, never', 'merged.', 'Contact: Finance ops, before any', 'column change.', 'Watch out: the job runs at 2am. If it', 'fails, rerun it before 8am.'], 18,
  {0: 'A <em>decision</em>', 2: 'Who to <em>ask</em>', 4: 'What to <em>watch out for</em>'}); wait(.6);
co('Anyone on the team <em>can update it</em>', 'notes', 'l', 2.2, 'lv_noted', 0, .12); wait(1.6);
pay('What you know stays with the project');

/* ================= 04 SHARE A WIN ================= */
scene('wn_page', '/#/wins', 760, 300, 1.0); curPark(900, 450);
why('04', 'Share a win', 'Good work gets noticed,<br>not forgotten.');
steps('04', 'Share a win', ['Share a win', 'Say what happened', 'Pin a project']); wait(.3);
co('Shipped? Thanked? <em>Share it</em>', 'btn', 'l', 2.0, 'wn_page'); curTo(950, 250, .5); point('btn', .5); wait(.5); click('wn_dlg', .18);
step(1); frame('dlg', 1.15, .6, 0, -40); wait(.3);
co('<em>We did it</em>, or <em>someone thanked us</em>', 'theirs', 'r', 2.2, 'wn_dlg'); point('ours', .5); wait(.8);
point('summary', .45, .2); click(null); type('wn_typed', 'summary', 'Finance closed the month in five minutes, not two hours, with the usage export.', [-12, -8]); wait(.5);
step(2); point('about', .5, .4); click('wn_about'); wait(.3); point('usage', .5, .3); click('wn_ready');
co('Which project <em>made it happen</em>', 'about', 'r', 2.0, 'wn_ready'); wait(1.0);
point('share', .55); click('wn_done', .2); TL.bursts.push(T); camTo(760, 300, 1.15, .6);
hl('first', 3.4, 6); wait(.8);
pay('The whole team sees it');

/* ================= 05 CAPTURE AN IDEA ================= */
scene('id_plan', '/#/plan', 640, 700, 1.0); curPark(900, 600);
why('05', 'Capture an idea', 'Ideas don\u2019t get<br>lost in chat.');
steps('05', 'Capture an idea', ['Type it', 'Pick an owner']); wait(.3);
frame('input', 1.4, .7, 80, -60); point('input', .55, .3); click(null);
co('Type it, <em>press Enter</em>', 'input', 't', 2.4, 'id_plan', .4, 0);
type('id_typed', 'input', 'Self-serve reports', [0, 4]); wait(.4); click('id_added', .15); wait(.7);
step(1); point('chip', .5); click(null); scene('id_page', '/#/project/8', 760, 300, 1.15); wait(.5);
point('owner', .55); click('id_ownerdd'); co('Who <em>looks after</em> it?', 'owner', 'r', 2.2, 'id_ownerdd', 1, .5); wait(.7); point('sam', .5, .3); click('id_owned'); wait(.6);
co('No dates, <em>no pressure</em>', 'title', 'r', 3.0, 'id_owned', .62, .5); wait(.4);
pay('It waits safely until someone takes it on', 2.8);

/* ================= OUTRO ================= */
scene('end_home', '/#/home', 560, B('howto', 'end_home').cy - 110, 1.15); wait(.4);
point('howto', .6, .3); hl('howto', 2.6, 6); co('Stuck? <em>Every situation is in here</em>', 'howto', 'r', 2.6, 'end_home'); wait(2.6);
curHide(); TL.outro = {t0: T}; TL.whooshes.push(T); wait(3.8);

TL.end = T;
window.TL = TL;
})();
