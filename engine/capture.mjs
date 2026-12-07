// capture.mjs <url> <outdir> <name> [--dark] [--width 1200] [--maxh 6000] [--wait 2500] [--click "text"]
// One real page -> <name>.png (full page, 2x) + <name>.json: every visible text block / image / button with its rect in
// IMAGE pixels, so a beat can aim the camera and the highlight box at "the thing she says" by its text.
import { createRequire } from 'node:module';
import { writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { execSync } from 'node:child_process';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }
const a = process.argv.slice(2), [url, outdir, name] = a;
const opt = (n, d) => { const i = a.indexOf(n); return i < 0 ? d : a[i + 1]; };
const width = +opt('--width', 1200), maxh = +opt('--maxh', 6000), wait = +opt('--wait', 2500), dark = a.includes('--dark'), S = 2;
mkdirSync(outdir, { recursive: true });
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: S, colorScheme: dark ? 'dark' : 'light', locale: 'en-US',
  userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36' });
const page = await ctx.newPage();
try { await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 }); } catch { /* slow pages: take what loaded */ }
await page.waitForTimeout(wait);
// cookie banners and sticky bars are never b-roll
await page.evaluate(() => { for (const e of document.querySelectorAll('[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[aria-label*=cookie i]')) e.remove(); });
if (opt('--click')) { try { await page.getByText(opt('--click'), { exact: false }).first().click({ timeout: 4000 }); await page.waitForTimeout(1500); } catch {} }
// lazy content: walk the page once
const full = await page.evaluate(async (maxh) => { const H = Math.min(document.documentElement.scrollHeight, maxh);
  for (let y = 0; y < H; y += 700) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); } window.scrollTo(0, 0); await new Promise(r => setTimeout(r, 300));
  return Math.min(document.documentElement.scrollHeight, maxh); }, maxh);
const els = await page.evaluate(({ S, full }) => {
  const out = [], seen = new Set();
  const push = (e, kind, text) => { const r = e.getBoundingClientRect(); const y = r.top + scrollY;
    if (r.width < 24 || r.height < 12 || y > full || r.left < 0 || r.right > innerWidth + 2) return;
    const st = getComputedStyle(e); if (st.visibility === 'hidden' || st.display === 'none' || +st.opacity < 0.1) return;
    const key = kind + Math.round(r.left) + '_' + Math.round(y) + '_' + Math.round(r.width); if (seen.has(key)) return; seen.add(key);
    out.push({ kind, text: (text || '').replace(/\s+/g, ' ').trim().slice(0, 160), rect: [r.left * S, y * S, r.width * S, r.height * S].map(Math.round), size: parseFloat(st.fontSize) }); };
  for (const e of document.querySelectorAll('h1,h2,h3,h4,p,li,a,button,code,pre,td,th,summary,span,strong,label,img,svg,video,canvas')) {
    const tag = e.tagName.toLowerCase();
    if (['img', 'video', 'canvas'].includes(tag)) { push(e, tag, e.alt || ''); const l = out[out.length - 1]; if (l && l.kind === tag) l.src = e.currentSrc || e.src || (e.querySelector && e.querySelector('source')?.src) || ''; continue; }
    if (tag === 'svg') { if (e.getBoundingClientRect().width > 120) push(e, 'svg', e.getAttribute('aria-label') || ''); continue; }
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').trim();
    if (/^h\d$|button|^a$|code|pre|summary|li|^p$/.test(tag) ? e.innerText?.trim() : own) push(e, tag, e.innerText);
  }
  return out;
}, { S, full });
await page.setViewportSize({ width, height: full }); await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(700);
await page.screenshot({ path: join(outdir, name + '.png'), fullPage: false });
writeFileSync(join(outdir, name + '.json'), JSON.stringify({ url, width: width * S, height: full * S, title: await page.title(), els }, null, 1));
console.log(`capture: ${name}.png ${width * S}x${full * S}, ${els.length} elements`);
await browser.close();
