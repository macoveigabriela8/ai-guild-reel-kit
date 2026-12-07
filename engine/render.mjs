// render.mjs <jobdir> [--beats 3,7] [--stills] [--review] [--workers 4]
// Renders the graphics layer (everything except her head) per beat into <jobdir>/render/beat-XX.mp4, cached by a hash of
// the beat + captions + title, so a fix re-renders only the beats that changed. --stills writes one PNG per beat (mid-beat).
import { createRequire } from 'node:module';
import { readFileSync, writeFileSync, existsSync, mkdirSync, rmSync } from 'node:fs';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { spawn, execSync } from 'node:child_process';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }

const HERE = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2), jobdir = resolve(args[0]);
const opt = n => { const i = args.indexOf(n); return i < 0 ? null : args[i + 1]; };
const capLayer = args.includes('--captions');
const only = opt('--beats') ? opt('--beats').split(',') : null, stills = args.includes('--stills'), review = args.includes('--review');
const workers = +(opt('--workers') || 4);
const J = JSON.parse(readFileSync(join(jobdir, 'job.json'), 'utf8'));
J.review = review; J.layer = capLayer ? 'captions' : 'base';
const fps = J.fps || 30, out = join(jobdir, capLayer ? (review ? 'captions-review' : 'captions') : (review ? 'render-review' : 'render'));
mkdirSync(out, { recursive: true });
const compSrc = readFileSync(join(HERE, 'comp/comp.js'), 'utf8');
const hashOf = b => createHash('sha1').update(compSrc + JSON.stringify([capLayer ? [b.id, b.t0, b.t1, b.layout, b.card, (b.media || {}).type] : b, J.theme, J.title, J.head, fps, review, capLayer,
  (J.captions || []).filter(c => c.t1 > b.t0 && c.t0 < b.t1)])).digest('hex').slice(0, 12);

if (args.includes('--qa')) {          // layout QA: every beat at several moments; exit 1 with a plain list when anything is off
  const browser = await chromium.launch({ args: ['--allow-file-access-from-files'] });
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 } });
  J.layer = 'base';
  await page.addInitScript(j => { window.JOB = j; }, J);
  await page.goto(pathToFileURL(join(HERE, 'comp/index.html')).href, { waitUntil: 'load' });
  await page.evaluate(() => { window.__ready = false; window.preload().then(() => { window.__ready = true; }); return 1; });
  await page.waitForFunction(() => window.__ready === true, null, { timeout: 60000 });
  const found = [], rects = [];
  for (const b of J.beats) {
    const d = b.t1 - b.t0, ts = new Set([b.t0 + Math.min(0.45, d * 0.5), b.t0 + d * 0.6, b.t1 - 0.2]);
    for (const it of ((b.media || {}).items || [])) { ts.add(Math.min(b.t1 - 0.18, it.ts + 0.5)); ts.add(Math.min(b.t1 - 0.18, it.ts + 1.4)); }
    const probs = new Set();
    for (const t of ts) { await page.evaluate(t => window.renderAt(t), t); for (const p of await page.evaluate(() => window.layoutProblems())) probs.add(p); }
    for (const p of probs) found.push({ beat: b.id, problem: p });
    // picture boxes at each SETTLED moment (each item 1.4 s after it arrives, the beat's last 0.25 s): qa_pictures.py reads their pixels
    const settled = new Set([b.t1 - 0.25]);
    for (const it of ((b.media || {}).items || [])) if (it.ts + 1.4 < b.t1 - 0.25) settled.add(it.ts + 1.4);
    for (const t of settled) {
      await page.evaluate(t => window.renderAt(t), t);
      // the VISIBLE picture: each img / canvas / video inside a stack item or the camera-screen card, clipped by every
      // overflow-hidden parent (the wrapper item spans the whole width; the card the viewer sees is smaller)
      const boxes = await page.evaluate(() => [...document.querySelectorAll('[data-qa=v2card] img, [data-qa=v2card] canvas, [data-qa=v2card] video, [data-qa=item] img, [data-qa=item] canvas, [data-qa=item] video')]
        .filter(e => !e.closest('[data-bleed]'))
        .map(e => { let r = e.getBoundingClientRect(), x0 = r.left, y0 = r.top, x1 = r.right, y1 = r.bottom, op = 1;
          for (let a = e; a && a !== document.body; a = a.parentElement) { const cs = getComputedStyle(a); op *= +cs.opacity;
            if (cs.overflow !== 'visible' || cs.clipPath !== 'none') { const q = a.getBoundingClientRect(); x0 = Math.max(x0, q.left); y0 = Math.max(y0, q.top); x1 = Math.min(x1, q.right); y1 = Math.min(y1, q.bottom); } }
          return op > 0.9 ? [x0, y0, x1 - x0, y1 - y0] : null; })
        .filter(r => r && r[2] > 120 && r[3] > 120));
      if (boxes.length) rects.push({ beat: b.id, t, rects: boxes });
    }
  }
  await browser.close();
  writeFileSync(join(jobdir, 'qa-layout.json'), JSON.stringify(found, null, 1));
  writeFileSync(join(jobdir, 'qa-rects.json'), JSON.stringify(rects, null, 1));
  for (const f of found) console.log(`  beat ${f.beat}: ${f.problem}`);
  console.log(`layout qa: ${found.length} problem(s)`);
  process.exit(found.length ? 1 : 0);
}
const todo = [];
for (const b of J.beats) {
  if (only && !only.includes(String(b.id))) continue;
  const h = hashOf(b), mp4 = join(out, `beat-${String(b.id).padStart(2, '0')}.${capLayer ? 'mov' : 'mp4'}`), tag = mp4 + '.hash';
  if (!stills && existsSync(mp4) && existsSync(tag) && readFileSync(tag, 'utf8') === h) continue;
  todo.push({ b, h, mp4, tag });
}
if (!todo.length) { console.log('render: all beats cached'); process.exit(0); }
const t0 = Date.now();
const browser = await chromium.launch({ args: ['--allow-file-access-from-files', '--font-render-hinting=none'] });
async function work(queue) {
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
  await page.addInitScript(j => { window.JOB = j; }, J);
  await page.goto(pathToFileURL(join(HERE, 'comp/index.html')).href, { waitUntil: 'load' });
  await page.waitForFunction(() => typeof window.preload === 'function');
  if (capLayer) await page.addStyleTag({ content: 'html,body,#stage{background:transparent!important}' });
  await page.evaluate(() => { window.__ready = false; window.preload().then(() => { window.__ready = true; }); return 1; });
  await page.waitForFunction(() => window.__ready === true, null, { timeout: 60000 });
  for (let it; (it = queue.shift());) {
    const { b, h, mp4, tag } = it;
    if (stills) {
      const t = b.still ?? (b.t0 + (b.t1 - b.t0) * 0.72);
      await page.evaluate(t => window.renderAt(t), t);
      await page.screenshot({ path: join(out, `still-${String(b.id).padStart(2, '0')}.png`) });
      continue;
    }
    const f0 = Math.round(b.t0 * fps), f1 = Math.round(b.t1 * fps);
    const ff = capLayer
      ? spawn('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'png', '-i', '-', '-c:v', 'qtrle', '-pix_fmt', 'argb', '-r', String(fps), mp4])
      : spawn('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
      '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '14', '-pix_fmt', 'yuv420p', '-r', String(fps), mp4]);
    const done = new Promise(r => ff.on('close', r));
    for (let f = f0; f < f1; f++) {
      await page.evaluate(t => window.renderAt(t), f / fps + 1e-4);
      // every picture fully loaded before the shot (a beat's first frame was caught half-loaded: black boxes in the glitch swap, 2026-11-19)
      await page.evaluate(() => Promise.all([...document.images].filter(i => !i.complete).map(i => new Promise(r => { i.onload = i.onerror = r; setTimeout(r, 3000); }))));
      const buf = capLayer ? await page.screenshot({ type: 'png', omitBackground: true, clip: { x: 0, y: 0, width: 1080, height: 1600 } }) : await page.screenshot({ type: 'jpeg', quality: 95 });
      if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
    }
    ff.stdin.end(); await done;
    writeFileSync(tag, h);
    console.log(`  beat ${b.id}: ${f1 - f0} frames`);
  }
  await page.close();
}
const queue = [...todo];
await Promise.all(Array.from({ length: Math.min(workers, todo.length) }, () => work(queue)));
await browser.close();
console.log(`render: ${todo.length} beat(s) in ${((Date.now() - t0) / 1000).toFixed(1)} s -> ${out}`);
