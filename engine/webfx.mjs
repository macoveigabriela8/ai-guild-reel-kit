// webfx.mjs <grab.json> <fx> "<her words>" <out frames dir> [--fps 30] [--n 60] [--label "stars on GitHub"] [--layout frame|full]
// 30 fps = the reel's own rate (her pick 2026-11-20 "Yes, 30 fps"); <out>.json {count, fps} tells reel.py, whatever beats.json says
// Real web b-roll -> a `frames` stack item: renders engine/webfx.html (the web-broll-grab effects: zoom / ring / spotlight /
// number / highlight + crop search) at p = 1/n .. 1 and saves ONLY the picture window (972x692, ~1.40:1) as 0001.jpg..; the
// engine's v2 dark frame goes around it. Also writes <out>.qa.png (full 1080x1920 end state) + <out>.qa.json for qa_effects.py.
// Beat item: {"k":"frames","w":N,"dir":"frames/<name>","wd":1080,"h":860}  (n=60 at 30 fps = a 2 s move, then held; count + fps come from <out>.json)
import { createRequire } from 'node:module';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execSync } from 'node:child_process';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }
const HERE = dirname(fileURLToPath(import.meta.url));
const a = process.argv.slice(2), opt = (k, d) => (a.includes(k) ? a[a.indexOf(k) + 1] : d);
const [gj, fx, words, out] = a;
if (!out) { console.error('usage: node engine/webfx.mjs <grab.json> <fx> "<words>" <out dir> [--n 30] [--label L] [--layout frame|full]'); process.exit(2); }
const fps = +opt('--fps', 30), n = +opt('--n', 2 * fps), layout = opt('--layout', 'frame'), label = opt('--label', undefined);
const grab = JSON.parse(readFileSync(gj, 'utf8'));
const shot = pathToFileURL(resolve(dirname(gj), grab.shot)).href;
mkdirSync(out, { recursive: true });
const t0 = Date.now();
const browser = await chromium.launch({ args: ['--allow-file-access-from-files'] });
const page = await browser.newPage({ viewport: { width: 1080, height: 1920 } });
const html = pathToFileURL(join(HERE, 'webfx.html')).href;
async function render(p, bare) {
  await page.addInitScript(f => { window.FX = f; }, { grab, shot, fx, words, label, layout, p });
  await page.goto(html, { waitUntil: 'load' });
  if (bare) await page.addStyleTag({ content: '.frame,.cg,.card{display:none!important}.win{border-radius:0!important}' });
  await page.evaluate(() => Promise.all([...document.images].map(i => i.decode().catch(() => 0))));
  await page.evaluate(() => document.fonts.ready);
  return page.evaluate(() => window.FXOUT);
}
const o = await render(1, false);
await page.screenshot({ path: out.replace(/\/$/, '') + '.qa.png' });
writeFileSync(out.replace(/\/$/, '') + '.qa.json', JSON.stringify({ ...o, words, matched: grab.matched, url: grab.url }, null, 1));
const [x, y, w, h] = o.frame;
for (let i = 1; i <= n; i++) {
  await render(i / n, true);
  await page.screenshot({ path: join(out, String(i).padStart(4, '0') + '.jpg'), type: 'jpeg', quality: 90, clip: { x, y, width: w, height: h } });
}
await browser.close();
writeFileSync(out.replace(/\/$/, '') + '.json', JSON.stringify({ count: n, fps }));
console.log(`webfx ${fx}: ${n} frames at ${fps} fps ${w}x${h} -> ${out}  scale ${o.scale} crossings ${o.crossings}  ${((Date.now() - t0) / 1000).toFixed(1)}s`);
