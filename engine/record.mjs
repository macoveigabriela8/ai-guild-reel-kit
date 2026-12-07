// record.mjs <url> <job>/frames/<name> --clip x,y,w,h [--n 60] [--gap 66] [--click "button text"] [--scroll-to "heading text"] [--dark]
// A demo that is ANIMATED IN THE PAGE (CSS / JS, no video or GIF file to fetch): screenshots of one region, numbered JPGs ready for
// {"type":"frames","dir":"frames/<name>","count":n,"fps":15}. Clip is in CSS pixels of a 1200-wide page (after the scroll).
import { createRequire } from 'node:module';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { execSync } from 'node:child_process';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }
const a = process.argv.slice(2), [url, out] = a, opt = (n, d) => { const i = a.indexOf(n); return i < 0 ? d : a[i + 1]; };
const [x, y, width, height] = opt('--clip', '0,0,1200,800').split(',').map(Number), n = +opt('--n', 60), gap = +opt('--gap', 66);
mkdirSync(out, { recursive: true });
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2, colorScheme: a.includes('--dark') ? 'dark' : 'light' });
try { await p.goto(url, { waitUntil: 'networkidle', timeout: 30000 }); } catch {}
if (opt('--scroll-to')) await p.evaluate(t => { const e = [...document.querySelectorAll('h1,h2,h3,section,div')].find(e => e.children.length < 6 && e.textContent.includes(t)); e && e.scrollIntoView({ block: 'start' }); }, opt('--scroll-to'));
if (opt('--click')) { try { await p.getByText(opt('--click'), { exact: true }).first().click({ timeout: 4000 }); } catch {} }
await p.waitForTimeout(200);
for (let i = 1; i <= n; i++) { await p.screenshot({ path: join(out, String(i).padStart(4, '0') + '.jpg'), clip: { x, y, width, height }, quality: 90, type: 'jpeg' }); await p.waitForTimeout(gap); }
await b.close();
console.log(JSON.stringify({ type: 'frames', dir: out.split('/').slice(-2).join('/'), count: n, fps: 15, size: `${width * 2},${height * 2}` }));
