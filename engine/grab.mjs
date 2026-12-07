// grab.mjs <url> "<spoken words>" [--out dir] [--name n] [--width 1280] [--height 920] [--wait 1500] [--dark] [--full] [--no-demo]
// ONE real page -> ONE screenshot with the part she names scrolled into view + its box, for the zoom / ring / spotlight / number effects.
//   <name>.png    viewport screenshot (width x height CSS px at 2x). Default 1280x920 = the look v2 frame's aspect (972x692 inner).
//   <name>.json   {url, words, shot, W, H, box:[x,y,w,h] in IMAGE px (tight box of the matched words), el:{tag,text}, score,
//                  matched, number:{spoken,page}, lines:[[y0,y1]...] text-line bands near the box (to crop between lines),
//                  demo:{kind,src,file}|null, needs_motion, secs}
//   --full also writes <name>-full.png (whole page, capped at 8000 px) for a scroll beat.
// The match: spoken words -> content tokens (stop words dropped, numbers normalised so "50,000" finds "49.6k") -> the visible text block
// with the best recall and fewest extra words -> a DOM Range around the smallest window of that block that holds the matched words.
// README demo: on GitHub the first GIF / <video> / animated-image in the README is downloaded (free); elsewhere the first <video src>.
import { createRequire } from 'node:module';
import { writeFileSync, mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { execSync } from 'node:child_process';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }

const a = process.argv.slice(2), [url, words] = a;
if (!url || !words) { console.error('usage: grab.mjs <url> "<spoken words>" [--out dir] [--name n]'); process.exit(2); }
const opt = (n, d) => { const i = a.indexOf(n); return i < 0 ? d : a[i + 1]; };
const out = resolve(opt('--out', '.')), name = opt('--name', 'grab'), W = +opt('--width', 1280), H = +opt('--height', 920), S = 2;
const wait = +opt('--wait', 1500), dark = a.includes('--dark'), full = a.includes('--full'), demo = !a.includes('--no-demo');
mkdirSync(out, { recursive: true });
const T0 = Date.now();
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: S, colorScheme: dark ? 'dark' : 'light', locale: 'en-US',
  userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36' });
const page = await ctx.newPage();
try { await page.goto(url, { waitUntil: 'networkidle', timeout: 25000 }); } catch { /* slow pages: take what loaded */ }
await page.waitForTimeout(wait);
// cookie banners, consent walls and sticky promo bars are never b-roll
await page.evaluate(() => {
  for (const e of document.querySelectorAll('[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],[aria-label*=cookie i],[id*=onetrust i],.osano-cm-window')) e.remove();
  for (const e of document.querySelectorAll('body *')) { const s = getComputedStyle(e); if ((s.position === 'fixed') && e.getBoundingClientRect().height > innerHeight * 0.5) e.remove(); }
});

const found = await page.evaluate((spoken) => {
  const STOP = new Set('a an the to of and or it is are be your you this that in on for with my i we our its at as by from so just can will all into out up get got has have had over almost about more than like really very now here there what which who how when on'.split(' '));
  const num = t => { const m = t.toLowerCase().replace(/,/g, '').match(/^\$?(\d+(?:\.\d+)?)([km]?)\+?$/); if (!m) return null; return +m[1] * (m[2] === 'k' ? 1e3 : m[2] === 'm' ? 1e6 : 1); };
  const norm = t => t.toLowerCase().replace(/[’']s$/, '').replace(/[^\p{L}\p{N}.$]/gu, '').replace(/\.$/, '');
  const tok = s => [...s.matchAll(/[\p{L}\p{N}$][\p{L}\p{N}.,'’+$-]*/gu)].map(m => ({ t: norm(m[0]), raw: m[0], i: m.index, j: m.index + m[0].length }));
  let want = tok(spoken).map(x => x.t).filter(Boolean);
  const content = want.filter(t => !STOP.has(t));
  if (content.length) want = content;
  const wantNums = want.map(num).filter(v => v != null);
  const same = (p, w) => { if (p === w) return true; const a = num(p), b = num(w); if (a != null && b != null) return a / b > 0.86 && a / b < 1.16;
    if (a != null || b != null) return false; if (p.length >= 5 && w.length >= 5 && (p.startsWith(w.slice(0, 5)) || w.startsWith(p.slice(0, 5)))) return true; return false; };
  // group visible text nodes by their nearest block-level ancestor
  const blocks = new Map(), tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const isBlock = e => { const d = getComputedStyle(e).display; return !d.startsWith('inline') && d !== 'contents'; };
  for (let n; (n = tw.nextNode());) {
    if (!n.textContent.trim()) continue;
    const p = n.parentElement; if (!p || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|svg)$/i.test(p.tagName)) continue;
    const r = p.getBoundingClientRect(); if (!r.width || !r.height) continue;
    const st = getComputedStyle(p); if (st.visibility === 'hidden' || +st.opacity < 0.1) continue;
    let b = p; while (b && b !== document.body && !isBlock(b)) b = b.parentElement;
    if (!blocks.has(b)) blocks.set(b, []); blocks.get(b).push(n);
  }
  let best = null;
  for (const [b, nodes] of blocks) {
    let text = '', map = [];
    for (const n of nodes) { map.push({ n, at: text.length }); text += n.textContent + ' '; }
    if (text.length > 600) continue;
    const toks = tok(text); if (!toks.length) continue;
    const hit = toks.map(x => want.findIndex(w => same(x.t, w)));
    const got = new Set(hit.filter(h => h >= 0)); if (!got.size) continue;
    // smallest window holding every matched spoken token
    let bi = 0, bj = toks.length - 1;
    for (let i = 0; i < toks.length; i++) { if (hit[i] < 0) continue; const seen = new Set();
      for (let j = i; j < toks.length; j++) { if (hit[j] >= 0) seen.add(hit[j]); if (seen.size === got.size) { if (j - i < bj - bi) { bi = i; bj = j; } break; } } }
    const recall = got.size / want.length, extra = toks.length - got.size;
    const r = b.getBoundingClientRect(), y = r.top + scrollY;
    const inNav = !!b.closest('nav,header,footer,[role=navigation],[role=banner]');
    const inMain = !!b.closest('main,article,[role=main],.markdown-body');
    const numHit = wantNums.length && toks.some((x, k) => hit[k] >= 0 && num(x.t) != null) ? 0.3 : 0;
    const score = recall - 0.006 * Math.min(extra, 60) - (inNav ? 0.12 : 0) + (inMain ? 0.05 : 0) + numHit - y * 0.000004;
    if (!best || score > best.score) best = { b, map, toks, bi, bj, score, recall, text };
  }
  if (!best) return null;
  // DOM Range around the matched window -> the tight box of exactly those words
  const at = off => { let k = best.map.length - 1; while (k > 0 && best.map[k].at > off) k--; const m = best.map[k];
    return [m.n, Math.max(0, Math.min(m.n.textContent.length, off - m.at))]; };
  // grow the window over spoken stop words right next to it ("Or speak 150"), then out to whitespace (never cut "@playwright/test")
  const all = tok(spoken).map(x => x.t);
  while (best.bi > 0 && all.includes(best.toks[best.bi - 1].t)) best.bi--;
  while (best.bj < best.toks.length - 1 && all.includes(best.toks[best.bj + 1].t)) best.bj++;
  let ci = best.toks[best.bi].i, cj = best.toks[best.bj].j;
  while (ci > 0 && /\S/.test(best.text[ci - 1])) ci--;
  while (cj < best.text.length && /\S/.test(best.text[cj])) cj++;
  best.toks[best.bi] = { ...best.toks[best.bi], i: ci }; best.toks[best.bj] = { ...best.toks[best.bj], j: cj };
  const [sn, so] = at(ci), [en, eo] = at(cj);
  const range = document.createRange(); range.setStart(sn, so); range.setEnd(en, eo);
  window.__grabRange = range;
  const el = best.b;
  const matched = best.text.slice(best.toks[best.bi].i, best.toks[best.bj].j);
  const pageNum = best.toks.slice(best.bi, best.bj + 1).map(x => x.raw).find(x => num(norm(x)) != null) || null;
  const inMotion = !!el.closest('video,canvas,[class*=marquee i],[class*=carousel i]');
  return { tag: el.tagName.toLowerCase(), text: best.text.trim().slice(0, 200), matched, score: +best.score.toFixed(3), recall: +best.recall.toFixed(2),
    number: wantNums.length ? { spoken: wantNums[0], page: pageNum } : null, inMotion };
}, words);

if (!found) { console.error(`grab: no visible text on ${url} matches "${words}"`); await browser.close(); process.exit(1); }
// put the words at ~40 % of the viewport height (room above for context, the zoom has space to breathe)
await page.evaluate(H => { const r = window.__grabRange.getBoundingClientRect(); window.scrollTo(0, Math.max(0, r.top + scrollY - H * 0.4)); }, H);
await page.waitForTimeout(500);
const geo = await page.evaluate(() => {
  const rs = [...window.__grabRange.getClientRects()].filter(r => r.width > 1 && r.height > 1);
  const x0 = Math.min(...rs.map(r => r.left)), y0 = Math.min(...rs.map(r => r.top)), x1 = Math.max(...rs.map(r => r.right)), y1 = Math.max(...rs.map(r => r.bottom));
  // text-line bands on screen (so a crop can start / end between lines, never through words)
  const bands = [], tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = tw.nextNode());) { if (!n.textContent.trim()) continue; const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) if (r.height > 4 && r.bottom > 0 && r.top < innerHeight && r.width > 2) bands.push([r.top, r.bottom, r.left, r.right]); }
  for (const e of document.querySelectorAll('button,[role=button],.btn,svg,img,input,select')) {   // buttons / icons: a half-cut one reads as junk ("3 Notifications")
    const r = e.getBoundingClientRect(); if (r.width > 6 && r.height > 6 && r.width < innerWidth * 0.5 && r.bottom > 0 && r.top < innerHeight) bands.push([r.top, r.bottom, r.left, r.right, 1]); }   // 5th field 1 = not text
  for (const e of document.querySelectorAll('*')) if (e.shadowRoot && e.shadowRoot.textContent.trim()) {   // e.g. GitHub <relative-time>
    const r = e.getBoundingClientRect(); if (r.height > 4 && r.bottom > 0 && r.top < innerHeight) bands.push([r.top, r.bottom, r.left, r.right]); }
  // per-line rects of the matched words (merged per line) for the highlighter; page background for edge fades
  const lr = [];
  for (const r of rs) { const l = lr.find(q => Math.abs(q[1] - r.top) < r.height * 0.5); if (l) { l[0] = Math.min(l[0], r.left); l[2] = Math.max(l[2], r.right); l[3] = Math.max(l[3], r.bottom); } else lr.push([r.left, r.top, r.right, r.bottom]); }
  let bg = 'rgb(255, 255, 255)'; for (const e of [document.body, document.documentElement]) { const c = getComputedStyle(e).backgroundColor; if (c && !/rgba\(0, 0, 0, 0\)|transparent/.test(c)) { bg = c; break; } }
  return { box: [x0, y0, x1 - x0, y1 - y0], bands, scrollY, rects: lr.map(q => [q[0], q[1], q[2] - q[0], q[3] - q[1]]), bg };
});
await page.screenshot({ path: join(out, name + '.png') });
if (full) { await page.evaluate(() => window.scrollTo(0, 0)); await page.screenshot({ path: join(out, name + '-full.png'), fullPage: true, clip: { x: 0, y: 0, width: W, height: Math.min(8000, await page.evaluate(() => document.documentElement.scrollHeight)) } }); }

// README demo GIF / video (free b-roll that already moves)
let demoInfo = null;
if (demo) {
  const cand = await page.evaluate(() => {
    const md = document.querySelector('article.markdown-body, .markdown-body');
    const root = md || document;
    for (const v of root.querySelectorAll('video')) { const s = v.currentSrc || v.src || v.querySelector('source')?.src; if (s) return { kind: 'video', src: s }; }
    for (const i of root.querySelectorAll('animated-image img, img')) { const s = i.getAttribute('data-canonical-src') || i.src || '';
      if (/\.gif(\?|$)/i.test(s) || i.closest('animated-image')) return { kind: 'gif', src: i.src }; }
    if (md) for (const l of md.querySelectorAll('a[href*="youtube.com/watch"],a[href*="youtu.be/"]')) return { kind: 'youtube', src: l.href };
    return null;
  });
  if (cand && cand.kind !== 'youtube') {
    try { const r = await page.request.get(cand.src, { timeout: 20000 }); const buf = await r.body();
      if (r.ok() && buf.length < 40e6) { const ext = cand.kind === 'gif' ? 'gif' : 'mp4'; writeFileSync(join(out, `${name}-demo.${ext}`), buf); cand.file = `${name}-demo.${ext}`; cand.bytes = buf.length; } } catch { /* keep the src only */ }
  }
  demoInfo = cand;   // youtube: fetch it with workflows/yt_video.py (free), never a bare yt-dlp
}
const [bx, by, bw, bh] = geo.box.map(v => v * S);
const near = geo.bands.map(b => b.map((v, k) => k < 4 ? Math.round(v * S) : v));   // every text line / icon on screen: [top, bottom, left, right(, 1 = icon)] image px
const res = { url, words, title: await page.title(), shot: name + '.png', W: W * S, H: H * S, dpr: S, scrollY: geo.scrollY,
  box: [bx, by, bw, bh].map(Math.round), rects: geo.rects.map(r => r.map(v => Math.round(v * S))), bg: geo.bg, el: { tag: found.tag, text: found.text }, matched: found.matched, score: found.score, recall: found.recall,
  number: found.number, lines: near, demo: demoInfo, needs_motion: found.inMotion, secs: +((Date.now() - T0) / 1000).toFixed(1) };
writeFileSync(join(out, name + '.json'), JSON.stringify(res, null, 1));
console.log(`grab: ${name}.png "${found.matched}" (score ${found.score}, recall ${found.recall}) box ${res.box.join(',')}${demoInfo ? ` demo ${demoInfo.kind}${demoInfo.file ? ' ' + demoInfo.file : ''}` : ''} ${res.secs}s`);
await browser.close();
