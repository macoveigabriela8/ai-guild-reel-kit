// brandcard.mjs <out frames dir> --logo <png> --bg <css colour> [--name "slack"] [--fg #fff] [--type "Hi, where do I start?"] [--fps 30] [--n 60]
// 30 fps = the reel's own rate (her pick 2026-11-20 "Yes, 30 fps"); <out>.json {count, fps} tells reel.py, whatever beats.json says
// SOP rule 0 (skill/BROLL-SOP.md): a KEY MOMENT (she names a brand) = that brand full-bleed: its logo big on its own colour,
// optionally a message typing in a dark input (the thing she says she does there). 1080x860 frames for a "bleed" pin.
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve, dirname } from 'node:path';
import { execSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }
const a = process.argv.slice(2), o = (k, d) => (a.includes(k) ? a[a.indexOf(k) + 1] : d), out = a[0];
const PDF = 'data:image/svg+xml;base64,' + Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 120"><path d="M8 4h58l26 26v82a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4V8a4 4 0 0 1 4-4z" fill="#fff"/><path d="M66 4v22a4 4 0 0 0 4 4h22z" fill="#E6E6E6"/><rect x="0" y="62" width="74" height="34" rx="5" fill="#E2231A"/><text x="37" y="88" text-anchor="middle" font-family="Arial,Helvetica" font-weight="900" font-size="26" fill="#fff">PDF</text></svg>').toString('base64');
// --logo pdf-file = the universal PDF file icon (a file FORMAT is a key moment too: skill/BROLL-SOP.md rule 0)
const lp = o('--logo') === 'pdf-file' ? null : resolve(o('--logo')), logo = !lp ? PDF : 'data:' + (lp.endsWith('.svg') ? 'image/svg+xml' : 'image/png') + ';base64,' + readFileSync(lp).toString('base64');
const search = a.includes('--search'), tile = o('--tile', ''), bg = o('--bg', '#15131C'),      // designer 2026-11-19: her dark stage; the MARK keeps its original colours
  fg = o('--fg', '#fff'), name = o('--name', ''), typ = o('--type', ''), fps = +o('--fps', 30), n = +o('--n', 2 * fps);
const font = resolve(dirname(fileURLToPath(import.meta.url)), '../assets/fonts'), FI = 'data:font/ttf;base64,' + readFileSync(join(font, 'InterVariable.ttf')).toString('base64');
mkdirSync(out, { recursive: true });
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1080, height: 860 } });
for (let i = 1; i <= n; i++) {
  const t = i / n, e = x => 1 - Math.pow(1 - Math.min(1, Math.max(0, x)), 3), pop = e(t / 0.3), k = Math.round(typ.length * Math.min(1, Math.max(0, (t - 0.3) / 0.6)));
  await p.setContent(`<html><head><style>@font-face{font-family:I;src:url(${FI})}body{margin:0;width:1080px;height:860px;background:radial-gradient(120% 90% at 50% 20%,${bg} 0%,${bg} 55%,rgba(0,0,0,.35) 140%),${bg};display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:I,Inter,system-ui;overflow:hidden}
  .m{display:flex;align-items:center;gap:30px;transform:scale(${0.85 + 0.15 * pop});opacity:${pop}} .m img{height:${name ? 170 : 300}px} .m b{font:800 170px/1 I,Inter;letter-spacing:-6px;color:${fg}}
  .in{margin-top:${typ ? 70 : 0}px;width:860px;height:${typ ? 120 : 0}px;border-radius:22px;background:rgba(0,0,0,.38);border:2px solid rgba(255,255,255,.18);display:${typ ? 'flex' : 'none'};align-items:center;padding:0 34px;box-sizing:border-box;font:500 46px I,Inter;color:#fff;opacity:${e((t - 0.2) / 0.15)}}
  .c{display:inline-block;width:4px;height:52px;background:#fff;margin-left:4px;opacity:${i % 8 < 4 ? 1 : 0}}</style></head><body>
  <div class="m">${tile ? `<div style="width:210px;height:210px;border-radius:48px;background:${tile};display:flex;align-items:center;justify-content:center"><img src="${logo}" style="height:130px"></div>` : `<img src="${logo}">`}${name ? `<b>${name}</b>` : ''}</div><div class="in">${search ? '<svg width="50" height="50" viewBox="0 0 24 24" style="margin-right:20px;flex:none"><circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="#fff" stroke-width="2.6"/><path d="M15.5 15.5L21 21" stroke="#fff" stroke-width="2.8" stroke-linecap="round"/></svg>' : ''}${typ.slice(0, k).replace(/</g, '&lt;')}<span class="c"></span></div></body></html>`);
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: join(out, String(i).padStart(4, '0') + '.jpg'), type: 'jpeg', quality: 90 });
}
writeFileSync(out.replace(/\/$/, '') + '.sfx.json', JSON.stringify(typ ? [{ kind: 'type', at: +(0.3 * n / fps).toFixed(2), len: +(0.6 * n / fps).toFixed(2), why: 'message types' }] : [{ kind: 'card', at: 0, why: 'brand card in' }]));
writeFileSync(out.replace(/\/$/, '') + '.json', JSON.stringify({ count: n, fps }));
await b.close(); console.log(`brandcard: ${n} frames at ${fps} fps, 1080x860 -> ${out}`);
