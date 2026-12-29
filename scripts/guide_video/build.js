#!/usr/bin/env node
/* Builds the guide video from the captured screens (run capture.js first).
 *
 *   node scripts/guide_video/build.js stills 3,8.5,40   pictures at those seconds,
 *                                                      plus out/stills/sheet.png
 *   node scripts/guide_video/build.js                  the whole video: out/guide.mp4
 *
 * The player is engine.html; the script is timeline.js. Music and effects come
 * from music.py (numpy + scipy: requirements/video.txt), timed to the events the
 * player reports. Needs ffmpeg on PATH (or FFMPEG=...). Nothing here reaches
 * the app or its data: it only reads out/shots.
 */
'use strict';
const {chromium} = require('playwright');
const {execFileSync} = require('child_process');
const fs = require('fs'), path = require('path');

const HERE = __dirname, OUT = path.join(HERE, 'out'), ROOT = path.resolve(HERE, '../..');
const PY = process.env.PYTHON || [path.join(ROOT, '.venv/bin/python'), path.join(ROOT, '.venv/Scripts/python.exe')].find(p => fs.existsSync(p)) || 'python3';
const FFMPEG = process.env.FFMPEG || 'ffmpeg', FPS = 30, WORKERS = 4;
const ff = (...args) => execFileSync(FFMPEG, ['-v', 'error', '-y', ...args], {stdio: 'inherit'});

async function player(browser) {
  const p = await browser.newPage({viewport: {width: 1280, height: 720}, deviceScaleFactor: 1.5});
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto('file://' + path.join(HERE, 'engine.html'));
  try { await p.waitForFunction(() => window.ready, null, {timeout: 20000}); await p.evaluate(() => window.ready); } catch (e) { errs.push(e.message); }
  if (errs.length) throw new Error('the player failed: ' + errs.join('; '));
  return p;
}

async function stills(browser, times) {
  const dir = path.join(OUT, 'stills'); fs.mkdirSync(dir, {recursive: true});
  const p = await player(browser), files = [];
  for (const t of times) { await p.evaluate(t => render(t), t); const f = path.join(dir, `${t.toFixed(2)}.png`); await p.screenshot({path: f}); files.push([t, f]); }
  /* one sheet of them all, to look at before a full render */
  const s = await browser.newPage({viewport: {width: 1920, height: 400}});
  await s.setContent(`<body style="margin:0;display:grid;grid-template-columns:repeat(3,640px)">${files.map(([t, f]) =>
    `<div style="position:relative"><img src="data:image/png;base64,${fs.readFileSync(f).toString('base64')}" style="width:640px;display:block"><b style="position:absolute;left:0;top:0;background:#000;color:#ff0;font:12px monospace;padding:1px 4px">${t}</b></div>`).join('')}</body>`);
  await s.waitForFunction(() => [...document.images].every(i => i.complete));
  await s.screenshot({path: path.join(dir, 'sheet.png'), fullPage: true});
  console.log(`${files.length} stills, and the sheet: ${path.join(dir, 'sheet.png')}`);
}

async function video(browser) {
  const p = await player(browser), end = await p.evaluate(() => window.T_END), N = Math.ceil(end * FPS);
  fs.writeFileSync(path.join(OUT, 'events.json'), JSON.stringify(await p.evaluate(() => window.EVENTS)));
  console.log(`${end.toFixed(1)} s, ${N} frames`);

  /* sound: music under the action at about -22 LUFS, effects on top */
  const o = f => path.join(OUT, f);
  execFileSync(PY, [path.join(HERE, 'music.py'), o('events.json'), o('music.wav'), o('sfx.wav')], {stdio: 'inherit'});
  ff('-i', o('music.wav'), '-af', 'loudnorm=I=-22:TP=-3:LRA=7', '-ar', '44100', o('music_n.wav'));
  ff('-i', o('sfx.wav'), '-af', 'volume=-14dB', o('sfx_n.wav'));
  ff('-i', o('music_n.wav'), '-i', o('sfx_n.wav'), '-filter_complex', 'amix=inputs=2:normalize=0,alimiter=limit=0.9', '-ar', '44100', o('audio.wav'));

  /* frames, a few pages at once */
  const dir = o('frames'); fs.rmSync(dir, {recursive: true, force: true}); fs.mkdirSync(dir, {recursive: true});
  await Promise.all(Array.from({length: WORKERS}, async (_, i) => {
    const w = i ? await player(browser) : p;
    for (let f = i; f < N; f += WORKERS) {
      await w.evaluate(t => render(t), f / FPS);
      await w.screenshot({path: path.join(dir, `${String(f).padStart(5, '0')}.jpg`), type: 'jpeg', quality: 92});
      if (i === 0 && f % 300 === 0) console.log(`  ${Math.round(f / N * 100)}%`);
    }
  }));
  ff('-framerate', String(FPS), '-i', path.join(dir, '%05d.jpg'), '-i', o('audio.wav'), '-map', '0:v', '-map', '1:a',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-shortest', '-movflags', '+faststart', o('guide.mp4'));
  console.log('done: ' + o('guide.mp4'));
}

(async () => {
  if (!fs.existsSync(path.join(OUT, 'shots', 'shots.js'))) { console.error('No screens yet: run node scripts/guide_video/capture.js first.'); process.exit(1); }
  const browser = await chromium.launch();
  try {
    if (process.argv[2] === 'stills') await stills(browser, (process.argv[3] || '3').split(',').map(Number));
    else await video(browser);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
