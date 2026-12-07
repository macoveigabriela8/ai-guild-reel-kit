// starscard.mjs <out frames dir> --owner Tencent --repo WeKnora --stars 37800 [--label "stars on GitHub"] [--fps 30] [--n 60]
// 30 fps = the reel's own rate (her note 2026-11-20 "something is off on the eyes": at 15 fps every count frame was held twice, so the
// digits stuttered and showed half-blurred numbers). reel.py reads the frame count + fps from <out>.json, never from beats.json.
// Her rule 2026-11-19: "the number of stars needs a stunning design, always" (ref research/stars-ref/lqjHs9IOjNI.mp4 at 5-7 s):
// copied, then recoloured to her brand (count: whole digits while fast, a roll only as it lands, 30 fps): her purple card (#631FF8), white star + count, Playfair italic label (her title pill); octocat + owner / repo, a gold star and the count rolling up like an odometer (Inter 800), the label in
// Instrument Serif italic, a thin bar filling to a tick with the exact count. Frames 1320x882 (the v2 picture card, 1.5:1).
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve, dirname } from 'node:path';
import { execSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require('playwright')); } catch { ({ chromium } = require(join(execSync('npm root -g').toString().trim(), 'playwright'))); }
const a = process.argv.slice(2), o = (k, d) => (a.includes(k) ? a[a.indexOf(k) + 1] : d), out = a[0];
const owner = o('--owner', ''), repo = o('--repo', ''), stars = +o('--stars', 0), label = o('--label', 'stars on GitHub'), fps = +o('--fps', 30), n = +o('--n', 2 * fps);
const F = resolve(dirname(fileURLToPath(import.meta.url)), '../assets/fonts'), b64 = f => 'data:font/ttf;base64,' + readFileSync(join(F, f)).toString('base64');
const FI = b64('InterVariable.ttf'), FS = b64('PlayfairDisplay-Italic-VF.ttf');      // her title-pill serif (look v2)      // inline: a setContent page cannot load file:// fonts
const k = stars >= 1000, val = k ? stars / 1000 : stars, dec = k && val < 100 ? 1 : 0;      // 37800 -> 37.8k
const digits = Math.round(val * 10 ** dec).toString().length;
const GH = '<svg width="64" height="64" viewBox="0 0 16 16" fill="#fff"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>';
mkdirSync(out, { recursive: true });
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1320, height: 882 } });
const ease = x => 1 - Math.pow(1 - Math.min(1, Math.max(0, x)), 3), H = 300;
for (let i = 1; i <= n; i++) {
  const t = i / n, c = ease(t / 0.7), x = val * 10 ** dec * c;          // the count, in its smallest shown unit
  const speed = i > 1 ? val * 10 ** dec * (ease(t / 0.7) - ease((i - 1) / n / 0.7)) : 0;
  let cols = '';
  for (let d = digits - 1; d >= 0; d--) {                                // odometer: every column rolls continuously
    const P = 10 ** d, carry = d ? Math.min(1, Math.max(0, (x % P) - (P - 1))) : 0;     // a column rolls only when the one below passes 9
    // CRISP DIGITS (her note 2026-11-20 "something is off on the eyes"): a column moving faster than ~1/3 digit a frame is only a smear of
    // half digits, so it shows WHOLE digits; it rolls (light blur) only once the count slows down to land, like the odometer settling
    const fast = speed / P > 0.34, v = fast ? Math.floor(x / P) % 10 : d ? (Math.floor(x / P) % 10) + carry : x % 10, blur = fast ? 0 : Math.min(3, speed / P * 6);
    const lead = d === digits - 1 ? Math.min(1, x / (P * 0.9)) : 1;        // the leading 0 fades in as the count reaches it (never "05.6k")
    const strip = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0].map(q => `<div>${q}</div>`).join('');
    cols += `<span class="col" style="opacity:${lead.toFixed(2)}"><span class="st" style="transform:translateY(${-v * H}px);filter:blur(${blur.toFixed(1)}px)">${strip}</span></span>`;
    if (dec && d === dec) cols += '<span class="dot">.</span>';
  }
  const lab = ease((t - 0.45) / 0.25), bar = ease(t / 0.8);
  await p.setContent(`<html><head><style>@font-face{font-family:I;src:url(${FI})}@font-face{font-family:S;src:url(${FS})}
  body{margin:0;width:1320px;height:882px;background:linear-gradient(160deg,#6A27FA 0%,#631FF8 45%,#4E12D6 100%);color:#fff;font-family:I;overflow:hidden;position:relative}
  .hd{position:absolute;left:70px;top:58px;display:flex;align-items:center;gap:22px;font:600 46px I}.hd i{font-style:normal;color:rgba(255,255,255,.72);font-weight:500}
  .num{position:absolute;left:0;right:0;top:190px;display:flex;justify-content:center;align-items:center;gap:30px}
  .row{display:flex;align-items:flex-start;height:${H}px;overflow:hidden;font:800 ${H * 0.92}px/${H}px I;letter-spacing:-12px}
  .col{display:inline-block;height:${H}px;overflow:hidden}.st{display:block}.st div{height:${H}px}.dot,.kk{display:inline-block;height:${H}px}.dot{margin:0 -6px 0 -14px}
  .lab{position:absolute;left:0;right:0;top:520px;text-align:center;font:italic 800 104px S;letter-spacing:-1px;opacity:${lab};transform:translateY(${(1 - lab) * 18}px)}
  .bar{position:absolute;left:110px;right:110px;top:745px;height:8px;border-radius:4px;background:rgba(255,255,255,.22)}
  .fill{position:absolute;left:0;top:0;bottom:0;width:${bar * 92}%;border-radius:4px;background:#fff}
  .tick{position:absolute;left:92%;top:-14px;width:3px;height:36px;background:#fff;opacity:${bar}}
  .tl{position:absolute;left:92%;top:-78px;transform:translateX(-50%);font:700 44px I;opacity:${bar}}</style></head><body>
  <div class="hd">${GH}<span><i>${owner} /</i> ${repo}</span></div>
  <div class="num"><svg width="190" height="190" viewBox="0 0 24 24" style="transform:scale(${0.6 + 0.4 * ease(t / 0.25)})"><path fill="#FFFFFF" d="M12 2.5l2.95 6.1 6.65.9-4.85 4.6 1.2 6.6L12 17.6l-5.95 3.1 1.2-6.6L2.4 9.5l6.65-.9z" stroke="#FFFFFF" stroke-width="1.2" stroke-linejoin="round"/></svg>
  <div class="row">${cols}${k ? '<span class="kk">k</span>' : ''}</div></div>
  <div class="lab">${label}</div>
  <div class="bar"><div class="fill"></div><div class="tick"></div><div class="tl">${stars.toLocaleString('en-US')}</div></div></body></html>`);
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: join(out, String(i).padStart(4, '0') + '.jpg'), type: 'jpeg', quality: 92 });
}
writeFileSync(out.replace(/\/$/, '') + '.sfx.json', JSON.stringify([{ kind: 'count', at: 0, len: +(0.7 * n / fps).toFixed(2), why: 'stars count up' }, { kind: 'stat', at: +(0.7 * n / fps).toFixed(2), why: 'stars land' }]));
writeFileSync(out.replace(/\/$/, '') + '.json', JSON.stringify({ count: n, fps }));
await b.close(); console.log(`starscard: ${n} frames at ${fps} fps, 1320x882 -> ${out}`);
