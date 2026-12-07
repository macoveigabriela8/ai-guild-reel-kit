// one-shot-reel composition: every pixel is a pure function of time t (seconds).
// window.JOB is injected by render.mjs; window.renderAt(t) paints frame t. No CSS animations, no timers.
const W = 1080, H = 1920;
const THEMES = {
  midnight: { stage: 'radial-gradient(120% 60% at 50% 8%, #3a1c8c 0%, #1d0f4a 34%, #0f0826 68%, #080414 100%)', grid: 'rgba(183,156,255,.13)', line: '#fff', lineInk: '#1a1626', cap: '#fff', capSh: '0 0 16px rgba(8,4,20,.95),0 5px 0 rgba(8,4,20,.9)', em: '#ffd84a', emSh: '0 4px 0 #0b0618,0 0 30px rgba(255,216,74,.4)',
              panel: 'linear-gradient(180deg,#e4e1ec,#bdb8cc)', glow: 'rgba(111,0,255,.35)', dim: '#05030c', titleInk: '#fff' },
  violet:   { stage: 'radial-gradient(130% 75% at 50% 22%, #5a24d6 0%, #3d14a8 36%, #260c74 66%, #150844 100%)', grid: 'rgba(183,156,255,.16)', line: '#fff', lineInk: '#1a1626', cap: '#fff', capSh: '0 0 14px rgba(14,8,32,.95),0 5px 0 rgba(14,8,32,.9)', em: '#ffd84a', emSh: '0 4px 0 #1a0b44,0 0 30px rgba(255,216,74,.45)',
              panel: 'linear-gradient(180deg,#e6e0f6,#bfb2e6)', glow: 'rgba(111,0,255,.35)', dim: '#06030f', titleInk: '#fff' },
  cream:    { stage: 'radial-gradient(120% 70% at 50% 20%, #fbf9f4 0%, #f3efe6 55%, #e9e3d6 100%)', grid: 'rgba(60,40,120,.09)', line: '#6f00ff', lineInk: '#6f00ff', cap: '#17122b', capSh: '0 0 14px rgba(251,249,244,.95),0 3px 0 rgba(251,249,244,.9)', em: '#6f00ff', emSh: '0 3px 0 #fbf9f4',
              panel: 'linear-gradient(180deg,#7a2bff,#4a14c4)', glow: 'rgba(60,20,140,.18)', dim: '#e2dccd', titleInk: '#17122b' },
};
THEMES.clean = { block: '#111116', stage: 'linear-gradient(180deg,#ffffff 0%,#fcfcfb 60%,#f6f6f4 100%)', grid: 'transparent', line: '#6f00ff', lineInk: '#6f00ff', cap: '#0d0d12', capSh: 'none', em: '#6f00ff', emSh: 'none',
  panel: 'none', glow: 'rgba(20,20,40,.10)', dim: '#ffffff', titleInk: '#0d0d12', clean: true };
THEMES.paper = { stage: 'radial-gradient(120% 70% at 50% 25%, #f6f4ec 0%, #f0eee4 55%, #e7e4d8 100%)', grid: 'rgba(40,40,70,.10)', line: '#6f00ff', lineInk: '#6f00ff', cap: '#101016', capSh: 'none', em: '#6f00ff', emSh: 'none',
  panel: 'none', glow: 'rgba(111,0,255,.35)', dim: '#0b0b10', titleInk: '#101016', clean: true, paper: true };
// LOOK V2 (her pick 2026-11-19, board research/look-v2/board2.jpg, designer 8/10): white stage, real screens in a dark rounded frame,
// drawn cards white, ONE radius 28, ONE shadow, Inter + ONE Instrument Serif italic accent per screen, grey caption pill word by word.
THEMES.v2 = { block: '#121525', stage: '#ffffff', grid: 'transparent', line: '#631FF8', lineInk: '#631FF8', cap: '#121525', capSh: 'none', em: '#631FF8', emSh: 'none',
  panel: 'none', glow: 'rgba(20,20,40,.10)', dim: '#ffffff', titleInk: '#121525', clean: true, v2: true, accent: '#631FF8', royal: '#631FF8' };
const V2 = { r: 28, sh: '0 12px 40px rgba(0,0,0,.10)', ink: '#121525', grey: '#55586A', lav: '#E4D8FF', frame: [40, 120, 1000, 720], capY: 918, card: [100, 1370, 880, 600],
  // REF SPLIT (skill/INTRO-SOP.md, measured on 13 of his openings): ONE tight column above her head (title at 262 -> picture card -> caption),
  // the picture card 880 wide in a thin accent border + soft glow, captions plain (never boxed), her camera card in a thick moving glowing
  // border whose top crosses at her eyes, so her whole forehead and hair break out
  top: 262, acc: '#631FF8', bd: 9, upcoming: '#BDBDC8', pic: 'border:2px solid #631FF8;box-shadow:0 0 28px rgba(99,31,248,.30),0 12px 28px rgba(18,21,37,.10)',
  colA: [100, 300, 880, 588], colAT: [100, 506, 880, 400] };
if (!document.getElementById('v2fonts')) { const st = document.createElement('style'); st.id = 'v2fonts';
  st.textContent = `@font-face{font-family:Inter;src:url(../../assets/fonts/InterVariable.ttf);font-weight:100 900}@font-face{font-family:ISI;src:url(../../assets/fonts/InstrumentSerif-Italic.ttf)}
  .v2, .v2 *{font-family:Inter,system-ui,sans-serif !important;-webkit-font-smoothing:antialiased} @font-face{font-family:PFI;src:url(../../assets/fonts/PlayfairDisplay-Italic-VF.ttf);font-weight:400 900;font-style:italic} .v2 .pfi, .v2 .pfi *{font-family:PFI,serif !important;font-style:italic !important;font-weight:800 !important} .v2 .isi{font-family:ISI,serif !important;font-style:normal;font-weight:400;letter-spacing:0} .v2 [style*="monospace"]{font-family:'SF Mono',Menlo,monospace !important}`; document.head.appendChild(st); }
const isi = (txt, px, color) => `<span class="isi" style="font-size:${px}px;line-height:1;color:${color || V2.ink}">${txt}</span>`;
const T = Object.assign({ bg0: '#1b0a52', bg1: '#7a2bff', royal: '#6f00ff', block: '#6f00ff', accent: '#6f00ff', sky: '#b79cff', pop: '#ffd84a', txt: '#f4efff', muted: '#a99fca', panel: '#d9d2ee', green: '#34c759', star: '#ffc83d' }, THEMES.midnight);
const setTheme = n => Object.assign(T, { clean: false, paper: false, v2: false, block: '#6f00ff', accent: '#6f00ff', royal: '#6f00ff' }, THEMES[n] || THEMES.clean);
const LAY = {                     // card box + caption line per layout
  A:  { card: [90, 236, 900, 660], cap: 985, head: true, panel: true },
  AT: { card: [90, 372, 900, 540], cap: 985, head: true, panel: true },   // A with the hook title above
  B:  { card: [60, 250, 960, 1090], cap: 1470, head: false, panel: false },
  C:  { card: [50, 70, 980, 850], cap: 990, head: true, panel: false },
  S:  { card: [0, 0, 1080, 1920], cap: 1700, head: false, panel: false },
  F:  { card: [0, 0, 0, 0], cap: 1290, head: false, panel: false },
  // D = REFERENCE NO-CAMERA SCREEN in navy (her picks 2026-11-19: "Dark, like the reference", then navy = the AI Guild sting's #111727 so the dark
  // screens and the sting read as one family). The real page as a window card (887 wide, x 96-983, top 250 when full height 1025) on the
  // navy stage, white caption 101 px under the card. No camera card (reel.py: D is not a head layout). Measured: research/forensic-ref #24.
  D:  { card: [96, 250, 887, 1025], cap: 1376, head: false, panel: false },
};
// the D card keeps its picture's shape: 887 wide, as tall as the shape gives (max 1025), centred in y 250-1275; the caption sits 101 px under it
function dBox(beat) {
  const it = ((beat.media || {}).items || [])[0] || {}, h = Math.min(1025, Math.round(887 * (it.h || 860) / (it.wd || 1080)));
  return [96, 250 + Math.round((1025 - h) / 2), 887, h];
}
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, u) => a + (b - a) * u;
const eOut = u => 1 - Math.pow(1 - clamp(u), 3);
const eIO = u => { u = clamp(u); return u < .5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2; };
// REF GLITCH SWAP (forensic 2026-11-19, research/forensic-ref/07-08): the layout stays, the picture changes -> ONLY the picture card
// glitches for 6 frames (old picture .35, .7 | cut | new picture 1, .75, .5, .25, then clean): RGB split (R +14 px, B -14 px), 9 horizontal slices, about half displaced
// up to +-40 px, 4 thin light scanlines. Deterministic per frame (seeded), so a re-render gives the same pixels.
const hash = n => { const x = Math.sin(n * 12.9898 + 78.233) * 43758.5453; return x - Math.floor(x); };
const GLF = '<svg width="0" height="0" style="position:absolute"><filter id="gR" color-interpolation-filters="sRGB"><feColorMatrix values="1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0"/></filter><filter id="gG" color-interpolation-filters="sRGB"><feColorMatrix values="0 0 0 0 0 0 1 0 0 0 0 0 0 0 0 0 0 0 1 0"/></filter><filter id="gB" color-interpolation-filters="sRGB"><feColorMatrix values="0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 0 1 0"/></filter></svg>';
function glitchBox(inner, g, seed, x, w, h, r) {
  const off = Math.round(14 * g), N = 9, wrap = dx => `<div style="position:absolute;left:${-x + dx}px;top:0;width:${W}px;height:${h}px">${inner}</div>`;
  const rgb = `<div style="position:absolute;inset:0;background:#000;isolation:isolate">` + [['gR', off], ['gG', 0], ['gB', -off]].map(([f, dx]) => `<div style="position:absolute;inset:0;filter:url(#${f});mix-blend-mode:screen">${wrap(dx)}</div>`).join('') + '</div>';
  let s = '';
  for (let i = 0; i < N; i++) { const y0 = Math.round(h * i / N), y1 = Math.round(h * (i + 1) / N), dx = hash(seed * 31 + i) > 0.45 ? Math.round((hash(seed * 17 + i) - 0.5) * 80 * g) : 0;
    s += `<div style="position:absolute;inset:0;clip-path:inset(${y0}px 0 ${h - y1}px 0);transform:translateX(${dx}px)">${rgb}</div>`; }
  for (let i = 0; i < 4; i++) s += `<div style="position:absolute;left:0;right:0;top:${Math.round(hash(seed * 7 + i) * h)}px;height:${2 + Math.round(hash(seed + i * 3) * 6)}px;background:rgba(255,255,255,${(0.3 * g).toFixed(2)})"></div>`;
  return `${GLF}<div data-qa="glitch" style="position:absolute;left:${x}px;top:0;width:${w}px;height:${h}px;overflow:hidden;border-radius:${r}px">${s}</div>`;
}
const back = u => { u = clamp(u); const c = 1.70158; return 1 + (c + 1) * Math.pow(u - 1, 3) + c * Math.pow(u - 1, 2); };
const el = (tag, css, html) => { const e = document.createElement(tag); if (css) e.style.cssText = css; if (html != null) e.innerHTML = html; return e; };
const esc = s => String(s).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));

let stage, imgCache = {};
function img(src) { if (!imgCache[src]) { const i = new Image(); i.src = src; imgCache[src] = i; } return imgCache[src]; }

window.preload = async function () {
  const J = window.JOB, list = [];
  for (const b of J.beats) {
    const m = b.media || {};
    if (m.src) list.push(m.src);
    (m.logos || []).forEach(l => l.src && list.push(l.src));
    if (m.logo) list.push(m.logo);
    if (m.dir) for (let i = 1; i <= m.count; i++) list.push(m.dir + '/' + String(i).padStart(4, '0') + '.jpg');
    for (const it of (m.items || [])) { if (it.src) list.push(it.src); if (it.dir) for (let i = 1; i <= it.count; i++) list.push(it.dir + '/' + String(i).padStart(4, '0') + '.jpg'); for (const r of (it.rows || [])) if (r.icon && /\.(png|svg|jpe?g|webp)$/i.test(r.icon)) list.push(r.icon); if (it.icon && /\.(png|svg|jpe?g|webp)$/i.test(it.icon)) list.push(it.icon); }
  }
  await Promise.all([...new Set(list)].map(s => new Promise(r => { const i = img(s); if (i.complete && i.naturalWidth) r(); else { i.addEventListener('load', r); i.addEventListener('error', r); } })));
  if (J.theme === 'v2') { try { await Promise.all([document.fonts.load('700 64px Inter'), document.fonts.load('100px ISI'), document.fonts.load('italic 800 100px PFI')]); } catch (e) {} }
  await document.fonts.ready;
};

// the reference's stage (10 of 13 openings): light graph paper with ruler ticks on both edges, in her ink; calm, never flat white, never loud
// option 2: a dot grid on a soft lilac-grey light (same calm, a softer texture)
function dotStage() {
  return `<div style="position:absolute;inset:0;background:radial-gradient(120% 70% at 50% 16%,#ffffff 0%,#f3f1fa 55%,#e8e5f3 100%)"></div>
  <div style="position:absolute;inset:0;background-image:radial-gradient(rgba(18,21,37,.20) 1.7px,transparent 2px);background-size:27px 27px;background-position:13px 13px"></div>`;
}
// BORDER LIGHT (measured on the reference's Dfg5JcTvzKZ, 2026-11-19): on BOTH his card borders two short bright segments sit opposite each
// other and travel CLOCKWISE at a constant ~480 px/s. SVG dashes on the border's centre line give exactly that (path starts top-left, clockwise).
function beam(x, y, w, h, r, sw, t, id) {
  // the reference's light reads as a LIGHT, not a gap: a white core, a bright lilac halo wider than the border, ~120 px long
  const P = 2 * (w + h) - (8 - 2 * Math.PI) * r, seg = 120, off = (-(480 * t) % P).toFixed(1), dash = `${seg} ${(P / 2 - seg).toFixed(1)}`;
  const halo = Math.max(14, sw * 2.8), rect = (stroke, width, extra = '') => `<rect x="${sw + 30}" y="${sw + 30}" width="${w}" height="${h}" rx="${r}" fill="none" stroke="${stroke}" stroke-width="${width}" stroke-dasharray="${dash}" stroke-dashoffset="${off}" stroke-linecap="round" ${extra}/>`;
  return `<svg data-qa="beam" width="${w + 2 * sw + 60}" height="${h + 2 * sw + 60}" style="position:absolute;left:${x - sw - 30}px;top:${y - sw - 30}px;overflow:visible;pointer-events:none">
    <defs><filter id="bm${id}" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="${Math.max(6, sw)}"/></filter></defs>
    ${rect('#a77bff', halo, `filter="url(#bm${id})"`)}${rect('#cdb4ff', Math.max(6, sw * 1.6))}${rect('#ffffff', Math.max(2.5, sw * 0.8))}</svg>`;
}
function gridStage() {
  let tk = '';
  for (let y = 0; y <= H; y += 27) { const big = y % 135 === 0; tk += `<line x1="0" y1="${y}" x2="${big ? 22 : 10}" y2="${y}"/><line x1="${W}" y1="${y}" x2="${W - (big ? 22 : 10)}" y2="${y}"/>`;
    if (big && y > 100 && y < H - 60) tk += `<text x="27" y="${y + 5}" stroke="none">${y / 27}</text><text x="${W - 27}" y="${y + 5}" text-anchor="end" stroke="none">${y / 27}</text>`; }
  return `<div style="position:absolute;inset:0;background:radial-gradient(120% 70% at 50% 18%,#ffffff 0%,#f6f5fa 60%,#eeedf4 100%)"></div>
  <div style="position:absolute;inset:0;background-image:linear-gradient(rgba(18,21,37,.10) 1.5px,transparent 1.5px),linear-gradient(90deg,rgba(18,21,37,.10) 1.5px,transparent 1.5px),linear-gradient(rgba(18,21,37,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(18,21,37,.045) 1px,transparent 1px);background-size:135px 135px,135px 135px,27px 27px,27px 27px"></div>
  <svg width="${W}" height="${H}" style="position:absolute;inset:0" stroke="rgba(18,21,37,.34)" stroke-width="1.6" fill="rgba(18,21,37,.40)" font-size="15">${tk}</svg>`;
}
// NAVY STAGE for D (the sting's #111727 at the top, a little lighter in the middle like the reference's #222 -> #3b3b3d -> #1e1e1e, darker edges)
function navyStage() {
  return `<div data-qa="navy" style="position:absolute;inset:0;background:linear-gradient(180deg,#111727 0%,#1e2642 50%,#0d1220 100%)"></div>
  <div style="position:absolute;inset:0;background:radial-gradient(85% 60% at 50% 45%,transparent 45%,rgba(4,6,14,.55) 100%)"></div>`;
}
function bg(t, beat) {
  if (T.v2 && beat.layout === 'D') return navyStage();
  if (T.v2) return window.JOB.stage === 'white' ? `<div style="position:absolute;inset:0;background:#fff"></div>` : window.JOB.stage === 'dots' ? dotStage() : gridStage();
  if (T.clean && !T.paper) return `<div style="position:absolute;inset:0;background:${(beat.media || {}).type === 'cta2' ? 'radial-gradient(90% 60% at 50% 30%, #fbf9ff 0%, #f1eaff 100%)' : T.stage}"></div>`;
  const dim = T.paper ? (beat.layout === 'B' ? 0.96 : 0) : beat.layout === 'B' ? 0.34 : beat.layout === 'C' ? 0.42 : 0;
  let ticks = '';
  for (let i = 1; i < 20; i++) ticks += `<line x1="0" y1="${i * 96}" x2="${i % 5 ? 14 : 26}" y2="${i * 96}" stroke="${T.grid}" stroke-width="2"/><line x1="${W}" y1="${i * 96}" x2="${W - (i % 5 ? 14 : 26)}" y2="${i * 96}" stroke="${T.grid}" stroke-width="2"/>`;
  return `<div style="position:absolute;inset:0;background:${T.stage}"></div>
  <div style="position:absolute;inset:0;background-image:linear-gradient(${T.grid} 1px,transparent 1px),linear-gradient(90deg,${T.grid} 1px,transparent 1px);background-size:108px 108px;background-position:54px 30px"></div>
  <svg width="${W}" height="${H}" style="position:absolute;inset:0">${ticks}<circle cx="1010" cy="150" r="560" fill="none" stroke="${T.grid}" stroke-width="1.5"/><circle cx="80" cy="1560" r="760" fill="none" stroke="${T.grid}" stroke-width="1.5"/>
    <line x1="0" y1="690" x2="1080" y2="250" stroke="${T.grid}" stroke-width="1.5" stroke-dasharray="8 12"/></svg>
  <svg width="${W}" height="${H}" style="position:absolute;inset:0;opacity:${T.paper ? .05 : .11};mix-blend-mode:${T.paper ? 'multiply' : 'overlay'}"><filter id="gr"><feTurbulence type="fractalNoise" baseFrequency=".9" numOctaves="2" seed="7"/><feColorMatrix values="0 0 0 0 .5  0 0 0 0 .5  0 0 0 0 .5  0 0 0 1 0"/></filter><rect width="100%" height="100%" filter="url(#gr)"/></svg>
  <div style="position:absolute;inset:0;background:${T.dim};opacity:${dim}"></div>`;
}

// selection frame: her version of the reference's design-tool box, rounded, with a cursor that "drops" the card
function frameBox(x, y, w, h, r, u, cursor = true) {
  // u 0..1 over the first 0.4 s of a beat: the cursor drags the box open from its top-left corner (0..0.7), then rests on the right handle
  const o = 14, d = eOut(clamp(u / 0.7)), X = x - o, Y = y - o, FW = (w + 2 * o) * d, FH = (h + 2 * o) * d;
  const dot = (px, py) => `<div style="position:absolute;left:${px - 11}px;top:${py - 11}px;width:22px;height:22px;border-radius:50%;background:#fff;border:3px solid ${T.lineInk};box-sizing:border-box"></div>`;
  const pill = (px, py, v) => `<div style="position:absolute;left:${px - (v ? 7 : 17)}px;top:${py - (v ? 17 : 7)}px;width:${v ? 14 : 34}px;height:${v ? 34 : 14}px;border-radius:7px;background:#fff;border:3px solid ${T.lineInk};box-sizing:border-box"></div>`;
  let s = `<div style="position:absolute;left:${X}px;top:${Y}px;width:${FW}px;height:${FH}px;border:4px solid ${T.line};box-sizing:border-box;box-shadow:0 0 0 1px rgba(0,0,0,.18)"></div>`;
  s += dot(X, Y) + dot(X + FW, Y) + dot(X, Y + FH) + dot(X + FW, Y + FH);
  if (d > 0.5) s += pill(X + FW / 2, Y, 0) + pill(X + FW / 2, Y + FH, 0) + pill(X, Y + FH / 2, 1) + pill(X + FW, Y + FH / 2, 1);
  if (cursor) {
    const k = eIO(clamp((u - 0.7) / 0.3)), cx = X + FW - 4, cy = lerp(Y + FH - 4, Y + FH / 2 + 4, k);
    s += `<svg width="52" height="60" viewBox="0 0 23 26" style="position:absolute;left:${cx}px;top:${cy}px;filter:drop-shadow(0 3px 5px rgba(0,0,0,.45))"><path d="M2 1 L2 20 L7 15.5 L10.5 24 L14 22.5 L10.5 14.5 L17.5 14.5 Z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>`;
  }
  return s;
}
const dragOpen = u => eOut(clamp(u / 0.7));

// ---------- media painters: each returns html filling a w x h box ----------
function camRect(m, w, h, u) {
  // image-space rect shown at progress u, always the card's aspect ratio
  const im = img(m.src), iw = im.naturalWidth || 2400, ih = im.naturalHeight || 1600, ar = w / h;
  const fit = r => { let [x, y, rw, rh] = r; if (rw / rh > ar) { const nh = rw / ar; y -= (nh - rh) / 2; rh = nh; } else { const nw = rh * ar; x -= (nw - rw) / 2; rw = nw; }
    if (rw > iw) { rw = iw; rh = rw / ar; } x = clamp(x, 0, Math.max(0, iw - rw)); y = clamp(y, 0, Math.max(0, ih - rh)); return [x, y, rw, rh]; };
  const a = fit(m.from || [0, 0, iw, iw / ar]), b = fit(m.to || m.from || [0, 0, iw, iw / ar]);
  const k = eIO(clamp((u - (m.hold0 ?? 0.12)) / (m.move ?? 0.5)));
  return a.map((v, i) => lerp(v, b[i], k));
}
function paintShot(m, w, h, u, dur) {
  const top = m.chrome === false ? 0 : 54, ch = h - top, r = camRect(m, w, ch, u), s = w / r[2];
  let hl = '';
  for (const q of (m.hl || [])) {
    const at = q.at ?? 0.45, k = eOut((u - at) / (0.28 / Math.max(dur, 1) * 1.6 + 0.08));
    if (u < at) continue;
    const [x, y, bw, bh] = q.rect, pad = 10 / s;
    const X = (x - pad - r[0]) * s, Y = (y - pad - r[1]) * s, BW = (bw + 2 * pad) * s, BH = (bh + 2 * pad) * s;
    hl += `<div style="position:absolute;left:${X}px;top:${Y}px;width:${BW * k}px;height:${BH}px;border:5px solid ${T.star};border-radius:14px;box-sizing:border-box;background:rgba(255,200,61,.14);box-shadow:0 0 28px rgba(255,200,61,.55)"></div>`;
  }
  const chrome = top ? `<div style="position:absolute;left:0;top:0;width:100%;height:${top}px;background:#17171c;display:flex;align-items:center;gap:9px;padding-left:20px;box-sizing:border-box">
    <i style="width:14px;height:14px;border-radius:50%;background:#ff5f57"></i><i style="width:14px;height:14px;border-radius:50%;background:#febc2e"></i><i style="width:14px;height:14px;border-radius:50%;background:#28c840"></i>
    <div style="margin-left:${w / 2 - 250}px;width:380px;height:32px;border-radius:16px;background:#26262d;color:#d6d6dc;font:500 19px Poppins;display:flex;align-items:center;justify-content:center">${esc(m.url || '')}</div></div>` : '';
  return `${chrome}<div style="position:absolute;left:0;top:${top}px;width:${w}px;height:${ch}px;overflow:hidden;background:#fff">
    <img src="${m.src}" style="position:absolute;left:${-r[0] * s}px;top:${-r[1] * s}px;width:${img(m.src).naturalWidth * s}px;max-width:none">${hl}</div>`;
}
function fmtNum(n, m) { if (m.format === 'k') return (n / 1000).toFixed(1) + 'k'; return Math.round(n).toLocaleString('en-US'); }
function paintStat(m, w, h, u) {
  // stack-style proof card: logo, repo line, big counter, progress bar. Light card on the purple stage.
  const k = eOut(clamp((u - 0.15) / 0.55)), n = lerp(m.from || 0, m.value, k);
  const logo = m.logo ? `<img src="${m.logo}" style="height:150px;max-width:420px;object-fit:contain;transform:scale(${back(u * 5)})">` : '';
  const icon = m.icon === 'star' || !m.icon ? `<svg width="92" height="92" viewBox="0 0 24 24"><path d="M12 2.5l2.9 6.1 6.6.9-4.8 4.6 1.2 6.6L12 17.6 6.1 20.7l1.2-6.6L2.5 9.5l6.6-.9z" fill="${T.star}" stroke="#e0a200" stroke-width="1"/></svg>` : `<div style="font-size:84px">${m.icon}</div>`;
  return `<div style="position:absolute;inset:0;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:26px">
    ${logo}<div style="font:700 62px Poppins;color:#14101f;opacity:${clamp(u * 6)}">${esc(m.name || '')}</div>
    ${m.sub ? `<div style="font:500 34px Poppins;color:#6a6a76;margin-top:-18px">${esc(m.sub)}</div>` : ''}
    <div style="display:flex;align-items:center;gap:30px;background:#fff;border:2px solid #e6e6ea;border-radius:30px;padding:26px 54px;box-shadow:0 14px 40px rgba(20,20,40,.10);transform:scale(${back(clamp((u - 0.08) * 5))})">
      <div style="width:132px;height:132px;border-radius:26px;background:#fff3cf;display:flex;align-items:center;justify-content:center">${icon}</div>
      <div><div style="font:700 128px/1 Poppins;color:#1a1626;letter-spacing:-3px;font-variant-numeric:tabular-nums">${(m.prefix || '') + fmtNum(n, m) + (m.suffix || '')}</div>
      <div style="font:500 32px Poppins;color:#6a6a76;margin-top:6px">${esc(m.label || '')}</div></div></div>
    <div style="width:${w * 0.72}px;height:16px;border-radius:8px;background:#ececf0;overflow:hidden"><div style="width:${k * 100}%;height:100%;background:${T.star}"></div></div></div>`;
}
function paintTerminal(m, w, h, u, dur) {
  const lines = m.lines || [], total = lines.reduce((a, l) => a + l.text.length, 0), typed = Math.floor(clamp((u - 0.06) / 0.7) * total);
  let left = typed, out = '';
  for (const l of lines) { const n = Math.min(l.text.length, Math.max(0, left)); left -= l.text.length; if (n <= 0 && left < 0 && out) break;
    out += `<div style="white-space:pre;margin-bottom:14px"><span style="color:${l.out ? '#9a9aa6' : T.green}">${l.out ? '' : '$ '}</span><span style="color:${l.out ? '#d0d0d6' : '#fff'}">${esc(l.text.slice(0, n))}</span>${n < l.text.length ? `<span style="background:#fff;color:#fff">.</span>` : ''}</div>`; if (n < l.text.length) break; }
  return `<div style="position:absolute;inset:0;background:#0d0d11"></div><div style="position:absolute;left:0;top:0;width:100%;height:54px;background:#17171c;display:flex;align-items:center;gap:9px;padding-left:20px;box-sizing:border-box">
    <i style="width:14px;height:14px;border-radius:50%;background:#ff5f57"></i><i style="width:14px;height:14px;border-radius:50%;background:#febc2e"></i><i style="width:14px;height:14px;border-radius:50%;background:#28c840"></i><span style="margin-left:14px;color:#a0a0aa;font:500 20px Poppins">${esc(m.title || 'Terminal')}</span></div>
    <div style="position:absolute;left:40px;right:40px;top:${Math.max(96, h * .2)}px;font:600 ${m.size || Math.round(Math.max(24, Math.min(76, (w - 80) / (Math.max(...lines.map(l => l.text.length + 2), 12) * 0.615))))}px/1.5 'SF Mono',Menlo,monospace">${out}</div>`;
}
function paintLogos(m, w, h, u) {
  const L = m.logos || [], n = L.length, cols = m.cols || (n <= 3 ? n : n <= 4 ? 2 : 3), rows = Math.ceil(n / cols);
  const cell = Math.min((w - 60) / cols, (h - 60 - (m.title ? 100 : 0)) / rows), size = Math.min(cell * 0.74, h * 0.56);
  let s = `<div style="position:absolute;inset:0;background:#fff"></div>`;
  if (m.title) s += `<div style="position:absolute;left:0;right:0;top:40px;text-align:center;font:700 ${Math.min(54, w * .058)}px Poppins;color:#111116">${esc(m.title)}</div>`;
  L.forEach((l, i) => { const at = i === 0 ? -1 : (m.stagger ?? 0.45) * i / Math.max(n, 1), k = back((u - at) * 7), cx = w / 2 + ((i % cols) - (Math.min(cols, n - Math.floor(i / cols) * cols) - 1) / 2) * cell, cy = (m.title ? 90 : 0) + (h - (m.title ? 90 : 0)) / 2 + (Math.floor(i / cols) - (rows - 1) / 2) * cell;
    if (u < at) return;
    s += `<div style="position:absolute;left:${cx - size / 2}px;top:${cy - size / 2 - (l.name ? 18 : 0)}px;width:${size}px;height:${size}px;border-radius:${size * .24}px;background:#fff;display:flex;align-items:center;justify-content:center;transform:scale(${k});box-shadow:0 18px 44px rgba(20,20,40,.10);border:2px solid #e6e6ea"><img src="${l.src}" style="width:74%;height:74%;object-fit:contain"></div>` +
      (l.name ? `<div style="position:absolute;left:${cx - cell / 2}px;width:${cell}px;top:${cy + size / 2 - 8}px;text-align:center;font:600 ${Math.min(44, cell * .12)}px Poppins;color:#15151b;opacity:${clamp(k)}">${esc(l.name)}</div>` : ''); });
  return s;
}
function paintList(m, w, h, u) {
  const R = m.rows || [], n = R.length, rh = Math.min(210, (h - 150) / n);
  let s = `<div style="position:absolute;inset:0;background:#fff"></div><div style="position:absolute;left:48px;right:48px;top:34px;font:700 56px Poppins;color:#111116">${esc(m.title || '')}</div>`;
  R.forEach((r, i) => { const at = i === 0 ? -1 : 0.62 * i / n, k = eOut((u - at) * 6); if (u < at) return; const on = u >= at && (i === n - 1 || u < 0.62 * (i + 1) / n);
    s += `<div style="position:absolute;left:${48 + (1 - k) * 60}px;right:48px;top:${130 + i * rh}px;height:${rh - 18}px;border-radius:22px;background:${on ? T.block : '#fff'};border:2px solid ${on ? T.block : '#e6e6ea'};box-shadow:0 10px 26px rgba(20,20,40,.10);display:flex;align-items:center;gap:22px;padding:0 28px;box-sizing:border-box;opacity:${k}">
      <div style="width:76px;height:76px;border-radius:50%;background:${on ? '#fff' : T.block};color:${on ? T.block : '#fff'};font:700 40px Poppins;display:flex;align-items:center;justify-content:center;flex:none">${r.icon || (i + 1)}</div>
      <div style="font:600 ${m.size || 50}px Poppins;color:${on ? '#fff' : '#111116'};flex:1">${esc(r.text)}</div>${r.tag ? `<div style="font:700 38px Poppins;color:#0e0820;background:${T.green};border-radius:14px;padding:6px 18px">${esc(r.tag)}</div>` : ''}</div>`; });
  return s;
}
function paintFrames(m, w, h, u, dur, tl) {
  const i = Math.min(m.count, 1 + Math.floor(tl * (m.fps || 30) * (m.speed || 1)));
  return `<img src="${m.dir}/${String(i).padStart(4, '0')}.jpg" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover">`;
}
function paintComment(m, w, h, u) {       // CTA card: "comment WORD"
  const word = m.word || '', n = Math.floor(clamp((u - 0.18) / 0.35) * word.length);
  return `<div style="position:absolute;inset:0;background:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:34px">
    <div style="font:600 46px Poppins;color:#5a5a66">${esc(m.line || 'Comment the word')}</div>
    <div style="width:${w * .82}px;border-radius:60px;border:3px solid #e6e6ea;background:#fff;display:flex;align-items:center;padding:26px 40px;box-sizing:border-box;box-shadow:0 14px 40px rgba(20,20,40,.10)">
      <div style="font:700 ${Math.min(92, Math.floor((w * .82 - 230) / Math.max(4, word.length) / 0.7))}px Poppins;color:${T.accent};letter-spacing:1px;flex:1;white-space:nowrap;overflow:hidden">${esc(word.slice(0, n))}<span style="opacity:${Math.floor(u * 12) % 2 ? 1 : 0};color:#1a1626;font-weight:300">|</span></div>
      <div style="flex:none;width:104px;height:104px;border-radius:50%;background:${T.block};display:flex;align-items:center;justify-content:center;transform:scale(${n >= word.length ? back((u - 0.55) * 6) * .15 + 1 : 1})"><svg width="50" height="50" viewBox="0 0 24 24"><path d="M3 20l18-8L3 4v6l11 2-11 2z" fill="#fff"/></svg></div></div>
    <div style="font:500 38px Poppins;color:#5a5a66">${esc(m.sub || "and I'll send it to you")}</div></div>`;
}

// ---------- drawn concept scenes (used when the real page is a wall of text: "is it stunning? no -> draw it") ----------
const sub = (m, u) => lerp(m.p0 ?? 0, m.p1 ?? 1, u);            // a scene can run across several beats: each beat plays p0..p1 of it
const winBar = (title, w) => `<div style="position:absolute;left:0;top:0;width:100%;height:58px;background:#f3f3f5;border-bottom:2px solid #e6e6ea;display:flex;align-items:center;gap:9px;padding-left:22px;box-sizing:border-box">
  <i style="width:15px;height:15px;border-radius:50%;background:#ff5f57"></i><i style="width:15px;height:15px;border-radius:50%;background:#febc2e"></i><i style="width:15px;height:15px;border-radius:50%;background:#28c840"></i>
  <span style="position:absolute;left:0;right:0;text-align:center;font:600 24px Poppins;color:#3a3a44">${esc(title)}</span></div>`;
const folderIcon = (sz, c = '#6fb6ff') => `<svg width="${sz}" height="${sz * .8}" viewBox="0 0 50 40"><path d="M2 6a4 4 0 0 1 4-4h12l5 6h21a4 4 0 0 1 4 4v22a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4z" fill="${c}"/><path d="M2 14h46v20a4 4 0 0 1-4 4H6a4 4 0 0 1-4-4z" fill="#8cc6ff"/></svg>`;
const KIND = { pdf: '#e5484d', doc: '#3b82f6', xls: '#22a559', ppt: '#f08c2e', txt: '#7c6fb0' };
const fileIcon = (kind, sz) => `<div style="width:${sz}px;height:${sz * 1.26}px;border-radius:${sz * .12}px;background:#fff;border:2px solid #dcdce2;box-shadow:0 8px 20px rgba(20,20,40,.10);position:relative;overflow:hidden">
  <div style="position:absolute;left:14%;right:14%;top:16%;height:6%;background:#e4e4e9;border-radius:4px"></div><div style="position:absolute;left:14%;right:30%;top:30%;height:6%;background:#e4e4e9;border-radius:4px"></div><div style="position:absolute;left:14%;right:20%;top:44%;height:6%;background:#e4e4e9;border-radius:4px"></div>
  <div style="position:absolute;left:0;right:0;bottom:0;height:30%;background:${KIND[kind] || KIND.txt};color:#fff;font:700 ${sz * .2}px Poppins;display:flex;align-items:center;justify-content:center;letter-spacing:1px">${(kind || 'txt').toUpperCase()}</div></div>`;

function paintFolders(m, w, h, u0) {
  // a Finder window: the tree opens row by row while a search lens hunts through it ("searching through documents")
  const u = sub(m, u0), R = m.rows || [], n = R.length, rh = Math.min(124, (h - 100) / n), shown = Math.max(m.pre || 0, clamp((u - 0.02) / 0.5) * n);
  let s = `<div style="position:absolute;inset:0;background:#fff"></div>${winBar(m.title || 'Company docs', w)}`;
  R.forEach((r, i) => { if (i >= shown) return; const k = eOut(shown - i), hot = Math.floor(clamp((u - 0.1) / 0.85) * n * 1.0) % n === i && u > 0.12;
    s += `<div style="position:absolute;left:${28 + (r.d || 0) * 54 + (1 - k) * 30}px;right:28px;top:${78 + i * rh}px;height:${rh - 8}px;border-radius:18px;display:flex;align-items:center;gap:16px;padding-left:16px;opacity:${k};background:${hot ? 'rgba(20,20,40,.08)' : 'transparent'}">
      ${r.file ? `<div style="transform:scale(.9)">${fileIcon(r.file, rh * .46)}</div>` : folderIcon(rh * .62)}<span style="font:${r.d ? 500 : 600} ${Math.min(50, rh * .46)}px Poppins;color:#15151b;white-space:nowrap">${esc(r.t)}</span>
      ${r.q ? `<span style="margin-left:auto;margin-right:18px;font:700 ${Math.min(50, rh * .5)}px Poppins;color:#e5484d">${esc(r.q)}</span>` : ''}</div>`; });
  const li = clamp((u - 0.1) / 0.85) * n, ly = 78 + (li % n) * rh + rh / 2;
  if (u > 0.12 && m.lens !== false) s += `<svg width="120" height="120" viewBox="0 0 60 60" style="position:absolute;left:${w - 190 + Math.sin(u * 14) * 40}px;top:${ly - 60}px;filter:drop-shadow(0 6px 10px rgba(20,20,40,.10))"><circle cx="24" cy="24" r="17" fill="rgba(111,0,255,.10)" stroke="${T.accent}" stroke-width="6"/><line x1="37" y1="37" x2="54" y2="54" stroke="${T.accent}" stroke-width="8" stroke-linecap="round"/></svg>`;
  return s;
}
function paintChat(m, w, h, u0) {
  // the product moment, drawn clean: she asks, the answer writes itself, the source chip lands with a highlight
  const u = sub(m, u0), q = m.q || '', a = m.a || '', big = h > 700;
  const fs = big ? 56 : 46, tq = clamp((u - 0.03) / 0.24), sent = u > 0.3, ta = clamp((u - 0.42) / 0.3), src = u > 0.78;
  const aw = a.split(' '), an = Math.floor(ta * aw.length);
  let s = `<div style="position:absolute;inset:0;background:#fff"></div>${winBar(m.app || 'Assistant', w)}`;
  if (m.logo) s += `<img src="${m.logo}" style="position:absolute;left:22px;top:9px;height:40px;display:none">`;
  if (sent) s += `<div style="position:absolute;right:34px;top:96px;max-width:${w * .76}px;background:${T.block};color:#fff;font:600 ${fs}px/1.25 Poppins;border-radius:30px 30px 8px 30px;padding:20px 28px;transform:scale(${back((u - 0.3) * 9)});transform-origin:100% 100%;box-shadow:0 10px 26px rgba(20,20,40,.12)">${esc(q)}</div>`;
  const ay = 96 + (big ? 290 : 190);
  if (u > 0.34 && an === 0) s += `<div style="position:absolute;left:34px;top:${ay}px;background:#f3f3f5;border-radius:26px;padding:22px 28px;display:flex;gap:10px">${[0, 1, 2].map(i => `<i style="width:16px;height:16px;border-radius:50%;background:#9a9aa6;opacity:${0.35 + 0.65 * Math.abs(Math.sin(u * 40 + i))}"></i>`).join('')}</div>`;
  if (an > 0) s += `<div style="position:absolute;left:34px;top:${ay}px;max-width:${w * .82}px;background:#fff;border:2px solid #e6e6ea;color:#111116;font:500 ${fs}px/1.3 Poppins;border-radius:30px 30px 30px 8px;padding:22px 28px;box-shadow:0 10px 26px rgba(20,20,40,.10)">${aw.slice(0, an).map(x => m.bold && m.bold.includes(x.replace(/[.,]/g, '')) ? `<b style="background:linear-gradient(transparent 55%,rgba(255,216,74,.75) 55%)">${esc(x)}</b>` : esc(x)).join(' ')}
      ${src ? `<div style="margin-top:18px;display:inline-flex;align-items:center;gap:14px;background:#fff8dc;border:3px solid ${T.pop};border-radius:18px;padding:10px 20px;font:600 ${fs * .72}px Poppins;color:#5b4a00;transform:scale(${back((u - 0.78) * 8)});transform-origin:0 50%"><div style="transform:scale(.5);margin:-22px -14px">${fileIcon(m.kind || 'pdf', 56)}</div>${esc(m.source || '')}</div>` : ''}</div>`;
  const typed = sent ? '' : q.slice(0, Math.floor(tq * q.length));
  if (!sent) { const hf = Math.min(64, w * .058);
    return s + `<div style="position:absolute;left:0;right:0;top:${h * .2}px;text-align:center;font:700 ${hf}px Poppins;color:#111116">${esc(m.ask || 'Ask your documents')}</div>
    <div style="position:absolute;left:40px;right:40px;top:${h * .2 + hf * 2.1}px;min-height:${hf * 2.6}px;border-radius:${hf * .9}px;background:#fff;border:4px solid ${T.block};box-shadow:0 18px 44px rgba(20,20,40,.12);padding:${hf * .55}px ${hf * 2.2}px ${hf * .55}px ${hf * .8}px;box-sizing:border-box;font:600 ${hf * .92}px/1.25 Poppins;color:#111116">${esc(typed)}<span style="color:${T.block};opacity:${Math.floor(u * 30) % 2 ? 1 : .2}">|</span>
      <div style="position:absolute;right:${hf * .3}px;top:50%;margin-top:-${hf * .85}px;width:${hf * 1.7}px;height:${hf * 1.7}px;border-radius:50%;background:${T.block};display:flex;align-items:center;justify-content:center"><svg width="${hf * .8}" height="${hf * .8}" viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg></div></div>`; }
  if (an === 0 || big) s += `<div style="position:absolute;left:28px;right:28px;bottom:26px;height:${big ? 124 : 92}px;border-radius:62px;background:#fff;border:3px solid ${sent ? '#e6e6ea' : T.royal};display:flex;align-items:center;padding:0 34px;box-sizing:border-box;font:500 ${fs * .86}px Poppins;color:${typed ? '#111116' : '#a0a0aa'};white-space:nowrap;overflow:hidden">${esc(typed) || (sent ? esc(m.placeholder || 'Ask anything…') : '')}${!sent ? `<span style="color:${T.block};opacity:${Math.floor(u * 30) % 2 ? 1 : .2}">|</span>` : ''}
    <div style="position:absolute;right:14px;width:${big ? 92 : 64}px;height:${big ? 92 : 64}px;border-radius:50%;background:${T.block};display:flex;align-items:center;justify-content:center"><svg width="30" height="30" viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg></div></div>`;
  return s;
}
function paintDocs(m, w, h, u0) {
  // files fly from all sides into one box: "you load all your company documents into it"
  const u = sub(m, u0), F = m.files || ['pdf', 'doc', 'xls', 'ppt', 'pdf', 'doc', 'pdf', 'xls'], n = F.length, cx = w / 2, cy = h * .56, sz = Math.min(120, w * .13);
  let s = `<div style="position:absolute;inset:0;background:#fff"></div>`;
  const land = clamp((u - 0.1) / 0.62) * n, cnt = Math.round(lerp(0, m.count || 128, eOut(clamp((u - 0.1) / 0.7))));
  F.forEach((k, i) => { const p = clamp(land - i); if (p >= 1) return; const ang = (i / n) * Math.PI * 2 - 1.2, R = Math.max(w, h) * .62, sx = cx + Math.cos(ang) * R * (i % 2 ? .78 : .6), sy = cy + 70 + Math.sin(ang) * R * .62, e = eIO(p);
    const x = lerp(sx, cx, e) - sz / 2, y = lerp(sy, cy + 20, e) - sz * .63, rest = clamp((u * 3 - i * 0.05));
    s += `<div style="position:absolute;left:${x}px;top:${y}px;transform:rotate(${lerp((i % 2 ? 1 : -1) * (8 + i * 2), 0, e)}deg) scale(${lerp(1, .35, e) * back(rest * 2)});opacity:${1 - clamp((p - .8) / .2)}">${fileIcon(k, sz)}</div>`; });
  s += `<div style="position:absolute;left:${cx - 190}px;top:${cy - 120}px;width:380px;height:280px;border-radius:36px;background:${T.block};box-shadow:0 24px 60px rgba(20,20,40,.12);transform:scale(${1 + 0.05 * Math.sin(land * Math.PI) * (u < 0.75 ? 1 : 0)});display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px">
     ${m.logo ? `<img src="${m.logo}" style="height:86px;max-width:300px;object-fit:contain">` : `<div style="font:700 50px Poppins;color:#fff">${esc(m.name || '')}</div>`}
     <div style="font:700 74px/1 Poppins;color:#fff;font-variant-numeric:tabular-nums">${cnt}</div><div style="font:500 28px Poppins;color:#e3d8ff">${esc(m.label || 'documents')}</div></div>`;
  if (m.title) s += `<div style="position:absolute;left:0;right:0;top:${h * .07}px;text-align:center;font:700 ${Math.min(54, w * .058)}px Poppins;color:#111116">${esc(m.title)}</div>`;
  return s;
}
function paintMessage(m, w, h, u0) {
  // a team chat: questions pile up, nobody knows ("messaging someone on Slack")
  const u = sub(m, u0), M = m.msgs || [], n = M.length;
  let s = `<div style="position:absolute;inset:0;background:${m.dark === false ? '#faf8ff' : '#1a1d21'}"></div><div style="position:absolute;left:0;top:0;width:100%;height:92px;background:${m.dark === false ? '#f3f3f5' : '#3f0e40'};display:flex;align-items:center;gap:18px;padding-left:28px;box-sizing:border-box">
    ${m.logo ? `<img src="${m.logo}" style="height:54px">` : ''}<span style="font:700 36px Poppins;color:#fff">${esc(m.channel || '# team')}</span></div>`;
  let y = 124;
  M.forEach((x, i) => { const at = i === 0 ? -0.2 : 0.7 * i / n; if (u < at) return; const k = back((u - at) * 8), txt = x.text.slice(0, Math.floor(clamp((u - at) / (0.6 / n)) * x.text.length) || (x.typing === false ? x.text.length : 0));
    s += `<div style="position:absolute;left:28px;right:28px;top:${y}px;display:flex;gap:18px;transform:scale(${k});transform-origin:0 50%"><div style="width:84px;height:84px;border-radius:20px;background:${x.color || T.royal};color:#fff;font:700 40px/84px Poppins;text-align:center;flex:none">${esc(x.who[0])}</div>
      <div><div style="font:700 34px Poppins;color:${m.dark === false ? '#111116' : '#fff'}">${esc(x.who)} <span style="font-weight:400;font-size:20px;color:#9a93a8">${esc(x.time || '')}</span></div><div style="font:500 44px/1.22 Poppins;color:${m.dark === false ? '#2a2a33' : '#d7d3de'};max-width:${w - 150}px">${esc(x.typing === false ? x.text : txt)}</div></div></div>`;
    y += 150 + (x.text.length > 26 ? 54 : 0); });
  return s;
}
function paintImage(m, w, h, u) {       // a clean picture (logo plate, product still) with a slow push-in
  const z = lerp(m.z0 ?? 1.0, m.z1 ?? 1.08, eIO(u));
  return `<div style="position:absolute;inset:0;background:${m.bg || '#0b1220'}"></div><img src="${m.src}" style="position:absolute;inset:0;width:100%;height:100%;object-fit:${m.fit || 'cover'};object-position:${m.pos || '50% 50%'};transform:scale(${z})">`;
}
// ---------- STACK: the stack language. No card. Small crisp elements straight on the white stage, added ONE AT A TIME on the word that
// names them (name types on -> repo line fades in -> the counter counts -> the bar grows); the group re-centres as it grows and clears
// together. Each item: {k, t (abs seconds it appears, set by reel.py from "w"), ...}. Heights are fixed per kind so layout is exact.
const GH = '<svg viewBox="0 0 16 16" width="SZ" height="SZ"><path fill="#111116" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>';
const ICON = { github: sz => GH.replace(/SZ/g, sz), folder: sz => folderIcon(sz), star: sz => `<svg width="${sz}" height="${sz}" viewBox="0 0 24 24"><path d="M12 2.5l2.9 6.1 6.6.9-4.8 4.6 1.2 6.6L12 17.6 6.1 20.7l1.2-6.6L2.5 9.5l6.6-.9z" fill="${T.star}" stroke="#e0a200" stroke-width="1"/></svg>`,
  search: sz => `<svg width="${sz}" height="${sz}" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="${T.accent}" stroke-width="2.6"/><line x1="15.5" y1="15.5" x2="21" y2="21" stroke="${T.accent}" stroke-width="2.8" stroke-linecap="round"/></svg>`,
  check: sz => `<svg width="${sz}" height="${sz}" viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#1fa855"/><path d="M6.5 12.5l3.6 3.6 7.4-7.8" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  cross: sz => `<svg width="${sz}" height="${sz}" viewBox="0 0 24 24"><circle cx="12" cy="12" r="11" fill="#e5484d"/><path d="M7.5 7.5l9 9M16.5 7.5l-9 9" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/></svg>`,
  dollar: sz => `<div style="width:${sz}px;height:${sz}px;border-radius:50%;background:#111116;color:#fff;font:700 ${sz * .6}px/${sz}px Poppins;text-align:center">$</div>`,
  user: sz => `<div style="width:${sz}px;height:${sz}px;border-radius:50%;background:#e9e9ee;position:relative;overflow:hidden"><div style="position:absolute;left:30%;top:18%;width:40%;height:40%;border-radius:50%;background:#9a9aa6"></div><div style="position:absolute;left:12%;top:64%;width:76%;height:60%;border-radius:50%;background:#9a9aa6"></div></div>` };
const icon = (n, sz) => !n ? '' : n.startsWith('file:') ? `<div style="transform:scale(${sz / 70});transform-origin:0 50%;width:${sz * .8}px;height:${sz}px;display:flex;align-items:center">${fileIcon(n.slice(5), 56)}</div>` : ICON[n] ? ICON[n](sz) : /\.(png|svg|jpg|jpeg|webp)$/i.test(n) ? `<img src="${n}" style="width:${sz}px;height:${sz}px;object-fit:contain">` : `<span style="font:600 ${sz * .8}px Poppins">${esc(n)}</span>`;
const lines = (txt, fs, maxw) => Math.max(1, Math.ceil(String(txt).length * fs * 0.54 / maxw));
function itemH(it) {
  switch (it.k) {
    case 'text': return (it.size || 76) * 1.22 * lines(it.t, it.size || 76, 940);
    case 'sub': return 54; case 'logo': return (it.h || 150) + 6; case 'row': return 78; case 'pill': return 70;
    case 'stat': return 196; case 'bar': return 78; case 'input': return 116; case 'source': return 84; case 'files': return 132;
    case 'bubble': return lines(it.t, 42, 640) * 55 + 50;
    case 'rows': return (it.rows || []).length * (it.rh || 88);
    case 'code': return (it.lines || [it.t]).length * 62 + 60;
    case 'image': case 'frames': return it.h || 500;
    default: return 80;
  }
}
function typed(txt, t, t0, cps = 26) { const n = Math.floor(clamp((t - t0) * cps / Math.max(1, txt.length)) * txt.length); return [txt.slice(0, n), n < txt.length]; }
function paintItem(it, t, w) {
  const a = t - it.ts, k = eOut(clamp(a / (it.kin || 0.28))), pop = back(clamp(a / 0.3));
  switch (it.k) {
    case 'text': { const [tx, more] = it.anim === 'pop' ? [it.t, false] : typed(it.t, t, it.ts, it.cps || 24);
      if (T.v2 && it.anim === 'pop') { const ws = it.t.split(' '), last = ws.pop(), sz = it.size || 76;
        return `<div style="text-align:center"><span style="display:inline-block;font:700 ${sz}px/1.2 Inter;color:${V2.ink};letter-spacing:-2px;transform:scale(${pop})">${esc(ws.join(' '))} ${isi(esc(last), Math.round(sz * 1.25), T.accent)}</span></div>`; }
      return `<div style="text-align:center"><span style="display:inline-block;font:${it.weight || 600} ${it.size || 76}px/1.2 Poppins;color:${it.color === 'accent' ? T.accent : it.color || '#111116'};letter-spacing:-2px;${it.anim === 'pop' ? `transform:scale(${pop})` : ''}">${esc(it.anim === 'pop' ? it.t : tx)}${more ? `<span style="opacity:.35">_</span>` : ''}</span></div>`; }
    case 'sub': return `<div style="display:flex;align-items:center;justify-content:center;gap:14px;font:500 36px/54px Poppins;color:#5c5c68;opacity:${k};transform:translateY(${(1 - k) * 14}px)">${icon(it.icon, 38)}<span>${it.html || esc(it.t)}</span>${it.tag ? `<span style="font:500 22px Poppins;color:#6a6a76;border:1.5px solid #d6d6dc;border-radius:16px;padding:1px 12px">${esc(it.tag)}</span>` : ''}</div>`;
    case 'logo': return `<div style="display:flex;justify-content:center;transform:scale(${pop})"><img src="${it.src}" style="height:${it.h || 150}px;max-width:640px;object-fit:contain;${it.round ? `border-radius:${it.round}px;` : ''}${it.shadow ? 'box-shadow:0 14px 34px rgba(20,20,40,.16);' : ''}"></div>`;
    case 'row': return `<div style="display:flex;align-items:center;justify-content:center;gap:18px;font:600 44px/78px Poppins;color:#111116;opacity:${k};transform:translateX(${(1 - k) * -26}px)">${icon(it.icon, 50)}<span>${esc(it.t)}</span>${it.tag ? `<span style="font:700 26px Poppins;color:#fff;background:${it.tone === 'red' ? '#e5484d' : it.tone === 'dark' ? '#111116' : '#1fa855'};border-radius:10px;padding:3px 14px">${esc(it.tag)}</span>` : ''}</div>`;
    case 'pill': return `<div style="display:flex;justify-content:center"><div style="font:700 34px/62px Poppins;color:${it.tone === 'light' ? '#111116' : '#fff'};background:${it.tone === 'green' ? '#1fa855' : it.tone === 'accent' ? T.accent : it.tone === 'light' ? '#f0f0f3' : it.tone === 'red' ? '#e5484d' : '#111116'};border-radius:34px;padding:0 30px;transform:scale(${pop})">${esc(it.t)}</div></div>`;
    case 'stat': { const c = eOut(clamp((a - 0.1) / (it.dur || 1.1))), n = lerp(it.from || 0, it.value, c);
      return `<div style="display:flex;justify-content:center"><div style="display:flex;align-items:center;gap:28px;background:#fff;border:1.5px solid #e9e9ee;border-radius:${T.v2 ? 28 : 26}px;padding:22px 46px 22px 28px;box-shadow:${T.v2 ? V2.sh : '0 14px 40px rgba(20,20,40,.10)'};transform:scale(${pop})">
        <div style="width:118px;height:118px;border-radius:24px;background:${it.tint || '#fff3cf'};display:flex;align-items:center;justify-content:center">${icon(it.icon || 'star', 78)}</div>
        <div><div style="font:600 112px/1 Poppins;color:#17171c;letter-spacing:-4px;font-variant-numeric:tabular-nums">${(it.prefix || '') + fmtNum(n, it) + (it.suffix || '')}</div><div style="font:500 30px Poppins;color:#6a6a76;margin-top:2px;display:flex;align-items:center;gap:10px">${esc(it.label || '')}${it.gh ? ICON.github(30) : ''}</div></div></div></div>`; }
    case 'bar': { const c = eOut(clamp((a - 0.05) / (it.dur || 1.0))) * (it.to ?? 0.8);
      return `<div style="position:relative;width:640px;height:78px;margin:0 auto;opacity:${k}"><div style="position:absolute;left:0;right:0;top:46px;height:13px;border-radius:7px;background:#fbf0c4"></div><div style="position:absolute;left:0;top:46px;height:13px;border-radius:7px;width:${c * 100}%;background:${it.color || '#f0c545'}"></div>
        ${it.mark != null ? `<div style="position:absolute;left:${it.mark * 100}%;top:38px;width:3px;height:30px;background:#111116"></div><div style="position:absolute;left:${it.mark * 100}%;top:0;transform:translateX(-50%) scale(${back(clamp((a - 0.5) / 0.3))});font:700 24px/34px Poppins;color:#fff;background:#111116;border-radius:17px;padding:0 14px;white-space:nowrap">${esc(it.label || '')}</div>` : ''}</div>`; }
    case 'input': { const [tx, more] = typed(it.t, t, it.ts + 0.15, it.cps || 24), sent = it.send != null && t >= it.send;
      return `<div style="width:${it.wd || 860}px;height:104px;margin:0 auto;border-radius:52px;background:#fff;border:2px solid ${sent ? '#e6e6ea' : '#111116'};box-shadow:0 14px 36px rgba(20,20,40,.10);display:flex;align-items:center;padding:0 16px 0 38px;box-sizing:border-box;opacity:${k};transform:translateY(${(1 - k) * 18}px)">
        <div style="flex:1;font:500 40px Poppins;color:${sent ? '#a0a0aa' : '#111116'};white-space:nowrap;overflow:hidden">${sent ? esc(it.placeholder || 'Ask anything…') : esc(tx)}${more && !sent ? `<span style="color:${T.accent}">|</span>` : ''}</div>
        <div style="flex:none;width:74px;height:74px;border-radius:50%;background:#111116;display:flex;align-items:center;justify-content:center"><svg width="34" height="34" viewBox="0 0 24 24"><path d="M12 19V5M5 12l7-7 7 7" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg></div></div>`; }
    case 'bubble': { const me = it.side !== 'left', ws = it.t.split(' '), n = me ? ws.length : Math.floor(clamp((a - 0.12) / (it.dur || 0.9)) * ws.length);
      return `<div style="display:flex;justify-content:${me ? 'flex-end' : 'flex-start'};width:860px;margin:0 auto"><div style="max-width:700px;font:${me ? 600 : 500} 42px/55px Poppins;color:${me ? '#fff' : '#111116'};background:${me ? '#111116' : '#fff'};${me ? '' : 'border:1.5px solid #e6e6ea;box-shadow:0 10px 28px rgba(20,20,40,.08);'}border-radius:${me ? '30px 30px 8px 30px' : '30px 30px 30px 8px'};padding:22px 30px;transform:scale(${pop});transform-origin:${me ? '100%' : '0'} 100%">
        ${n ? ws.slice(0, n).map(x => it.bold && it.bold.includes(x.replace(/[.,!?]/g, '')) ? `<b style="background:linear-gradient(transparent 58%,rgba(255,216,74,.8) 58%)">${esc(x)}</b>` : esc(x)).join(' ') : [0, 1, 2].map(i => `<i style="width:14px;height:14px;margin:0 4px;border-radius:50%;background:#9a9aa6;opacity:${0.35 + 0.65 * Math.abs(Math.sin(t * 6 + i))}"></i>`).join('')}</div></div>`; }
    case 'source': return `<div style="display:flex;justify-content:center"><div style="display:flex;align-items:center;gap:16px;background:#fff8dc;border:2.5px solid ${T.pop};border-radius:20px;padding:10px 26px 10px 16px;font:600 34px/60px Poppins;color:#4a3d00;transform:scale(${pop})">${icon('file:' + (it.kind || 'pdf'), 56)}${esc(it.t)}</div></div>`;
    case 'files': { const F = it.kinds || ['pdf', 'doc', 'xls', 'ppt', 'pdf'];
      return `<div style="display:flex;justify-content:center;gap:22px;height:132px;align-items:center">${F.map((f, i) => { const p = back(clamp((a - i * (it.stagger ?? 0.09)) / 0.28)); return `<div style="transform:scale(${p}) rotate(${(i % 2 ? 1 : -1) * (1 - clamp(a - i * 0.09, 0, 1)) * 14}deg);opacity:${clamp((a - i * (it.stagger ?? 0.09)) * 8)}">${fileIcon(f, 92)}</div>`; }).join('')}</div>`; }
    case 'rows': { const R = it.rows || [], rh = it.rh || 88; let h = '';
      R.forEach((r, i) => { const ai = a - i * (it.stagger ?? 0.16), ki = eOut(clamp(ai / 0.25)); if (ai < 0) return;
        const hot = it.scan && Math.floor(clamp((a - 0.2) / (it.scan)) * R.length) === i;
        h += `<div style="position:absolute;left:${(r.d || 0) * 46}px;right:0;top:${i * rh}px;height:${rh - 10}px;display:flex;align-items:center;gap:16px;padding:0 20px;border-radius:16px;background:${hot ? '#f0f0f3' : 'transparent'};opacity:${ki};transform:translateX(${(1 - ki) * -22}px)">${icon(r.icon || 'folder', 52)}<span style="font:${r.d ? 500 : 600} 44px Poppins;color:${r.dim ? '#a0a0aa' : '#111116'};white-space:nowrap">${esc(r.t)}</span>${r.q ? `<span style="margin-left:auto;font:700 38px Poppins;color:#e5484d">${esc(r.q)}</span>` : ''}${r.tag ? `<span style="margin-left:auto;font:700 26px Poppins;color:#fff;background:${r.tone === 'red' ? '#e5484d' : r.tone === 'dark' ? '#111116' : '#1fa855'};border-radius:10px;padding:3px 14px">${esc(r.tag)}</span>` : ''}</div>`; });
      // the purple magnifier hunts down the rows on the spoken "search" (it.lens = the time it starts, set by the engine's GESTURES table)
      if (it.lens != null && t >= it.lens) { const u = t - it.lens, p = clamp(u / (it.scan || 2.4)), k = back(clamp(u / 0.22)), ly = (0.5 + p * (R.length - 1)) * rh - 5, lx = (it.wd || 760) - 250 + Math.sin(u * 5.2) * 70;
        h += `<svg width="150" height="150" viewBox="0 0 60 60" style="position:absolute;left:${lx}px;top:${ly - 62}px;transform:scale(${k}) rotate(${Math.sin(u * 5.2) * 6}deg);filter:drop-shadow(0 10px 16px rgba(80,0,200,.28))"><circle cx="24" cy="24" r="17" fill="rgba(111,0,255,.12)" stroke="${T.accent}" stroke-width="5.5"/><path d="M13 20a12 12 0 0 1 8-8" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" opacity=".9"/><line x1="37" y1="37" x2="54" y2="54" stroke="${T.accent}" stroke-width="8" stroke-linecap="round"/></svg>`; }
      return `<div style="position:relative;width:${it.wd || 760}px;height:${R.length * rh}px;margin:0 auto">${h}</div>`; }
    case 'code': { const L = it.lines || [it.t], tot = L.reduce((x, l) => x + l.length, 0); let left = Math.floor(clamp((a - 0.15) * (it.cps || 30) / Math.max(1, tot)) * tot), h = '';
      const fs = Math.round(Math.max(26, Math.min(46, 800 / (Math.max(...L.map(l => l.length + 2), 14) * 0.61))));
      for (const l of L) { const n = Math.min(l.length, Math.max(0, left)); left -= l.length; const out = /^[✓→#]/.test(l);
        h += `<div style="white-space:pre;height:62px;font:600 ${fs}px/62px 'SF Mono',Menlo,monospace;color:${out ? '#7ee2a8' : '#fff'}">${out ? '' : '<span style="color:#7ee2a8">$ </span>'}${esc(l.slice(0, n))}${n < l.length && n > 0 || (n === 0 && left + l.length >= 0 && left < 0 && !out) ? '<span style="background:#fff;color:#fff">.</span>' : ''}</div>`; if (n < l.length) break; }
      return `<div style="width:860px;margin:0 auto;background:#0e0e12;border-radius:28px;padding:30px 36px;box-sizing:border-box;height:${L.length * 62 + 60}px;box-shadow:0 18px 44px rgba(20,20,40,.22);opacity:${k};transform:translateY(${(1 - k) * 18}px)">${h}</div>`; }
    case 'image': case 'frames': { const src = it.k === 'frames' ? `${it.dir}/${String(Math.min(it.count, 1 + Math.floor(Math.max(0, a) * (it.fps || 15) * (it.speed || 1)))).padStart(4, '0')}.jpg` : it.src, hh = it.h || 500, ww = it.wd || 860;
      // D window card (the reference #24): white page, 2 px accent border + soft accent glow, radius 16; fades in over 3 frames, no scale (T1),
      // from 60 % on frame 0 (her note "flickering awkwardly": never an empty navy frame at a cut; gate: no blank or faded frame)
      if (T.v2 && it.dk) return `<div style="width:${ww}px;height:${hh}px;margin:0 auto;border-radius:16px;overflow:hidden;background:#fff;border:2px solid ${V2.acc};box-sizing:border-box;box-shadow:0 0 30px rgba(99,31,248,.45),0 20px 54px rgba(0,0,0,.45);opacity:${0.6 + 0.4 * k}"><img src="${src}" style="width:100%;height:100%;object-fit:cover;object-position:${it.pos || '50% 0%'};transform:scale(${lerp(1, it.zoom || 1.04, clamp(a / 3))})"></div>`;
      if (T.v2 && it.bleed) return `<div data-bleed="1" style="width:${ww}px;height:${hh}px;overflow:hidden;opacity:${k}"><img src="${src}" style="width:100%;height:100%;object-fit:cover;object-position:${it.pos || '50% 50%'};transform:scale(${lerp(1, it.zoom || 1.06, clamp(a / 3))})"></div>`;
      if (T.v2) return `<div style="width:${ww}px;height:${hh}px;margin:0 auto;border-radius:${V2.r}px;${it.acc ? 'background:#fff;padding:0;' : 'background:#15131C;padding:14px;'}box-sizing:border-box;${it.acc ? V2.pic + ';' : 'box-shadow:' + V2.sh + ';'}opacity:${k};transform:translateY(${(1 - k) * 22}px) scale(${0.97 + 0.03 * k})"><div style="width:100%;height:100%;border-radius:16px;overflow:hidden;background:#fff"><img src="${src}" style="width:100%;height:100%;object-fit:cover;object-position:${it.pos || '50% 0%'};transform:scale(${lerp(1, it.zoom || 1.04, clamp(a / 3))})"></div></div>`;
      return `<div style="width:${ww}px;height:${hh}px;margin:0 auto;border-radius:${it.r ?? 30}px;overflow:hidden;box-shadow:0 0 0 1.5px #e7e7ec,0 22px 56px rgba(20,20,40,.14);opacity:${k};transform:translateY(${(1 - k) * 22}px) scale(${0.97 + 0.03 * k})"><img src="${src}" style="width:100%;height:100%;object-fit:cover;object-position:${it.pos || '50% 0%'};transform:scale(${lerp(1, it.zoom || 1.04, clamp(a / 3))})"></div>`; }
  }
  return '';
}
function stack(beat, t) {
  const m = beat.media, L = LAY[beat.layout] || LAY.A, all = m.items || [], gap = m.gap ?? 26;
  // v2 (her pick 2026-11-19, board2 tile 2): a screen that OPENS on a real picture pins it as the dark frame at the top, x 40, 1000 wide
  // (as tall as its own shape allows: 720 above her card, 900 without it); the rest of the screen stacks under it
  const pin = T.v2 && (beat.layout !== 'AT' || L.head) && all[0] && (all[0].k === 'image' || all[0].k === 'frames') ? all[0] : null;
  const db = T.v2 && beat.layout === 'D' && pin ? dBox(beat) : null, items = db ? [] : pin ? all.slice(1) : all;     // D: the card alone (the reference)
  const col = T.v2 && L.head ? (beat.layout === 'AT' ? V2.colAT : V2.colA) : null;
  // "bleed": true (skill/BROLL-SOP.md rule 2): the real picture fills the top of the screen edge to edge, no card, no border (the reference)
  const bleed = !!(T.v2 && pin && m.bleed && !db);
  const gapT = col && beat.layout === 'AT' ? 14 : 0;      // a picture under the title keeps 14 px clear of the title pill
  const pw = db ? db[2] : bleed ? W : col ? col[2] : 1000, px = db ? db[1] : bleed ? 0 : col ? col[1] + gapT : 120, ph = db ? db[3] : pin ? (bleed ? (m.bleedH || 860) : Math.min(col ? col[3] - 10 - gapT : 900, Math.round(pw * (pin.h || 500) / (pin.wd || 860)))) : 0;
  const y0 = pin ? px + ph + 30 : col ? col[1] + 30 : T.v2 ? 165 : beat.layout === 'AT' ? 520 : beat.label ? 190 : 130, y1 = col ? col[1] + col[3] - (pin ? 10 : 30) : T.v2 ? 1395 : (L.head ? Math.min(L.cap, 1000) : 1500) - 78;
  let total = 0; const hs = items.map(it => { const p = eIO(clamp((t - it.ts) / 0.3)); const h = (itemH(it) + gap) * p; total += h; return [h, p]; });
  total = Math.max(0, total - gap);
  let y = y0 + (T.v2 ? (y1 - y0 - total) / 2 : Math.max(0, (y1 - y0 - total) / 2) * (m.align === 'top' ? 0.25 : 1)), html = '';     // v2: centred on the card, the zoom fits it
  const out = (T.v2 || beat.exit === false) ? 1 : 1 - clamp((t - (beat.t1 - 0.14)) / 0.14);      // v2: HARD cuts (her note: the fade to white between screens flickers)
  // fill the area (designer review 2026-11-19: subjects at 25 % of the width floating in white): the whole stack scales up until it
  // fills its region or 1000 px of width, never past 1.7x; "zoom" on the media overrides
  const full = items.reduce((q, it) => q + itemH(it) + gap, -gap), wide = Math.max(560, ...items.map(it => it.wd || (it.k === 'input' || it.k === 'bubble' || it.k === 'source' ? 900 : it.k === 'rows' || it.k === 'files' || it.k === 'code' ? 860 : 600)));
  const zoom = m.zoom ?? (T.v2 ? Math.max(0.6, Math.min(col ? 1.8 : 1.5, (y1 - y0) * (col ? (items.some(it => it.k === 'stat' || it.k === 'pill') ? 0.86 : 0.96) : 1) / Math.max(1, full), (col ? 820 : 900) / wide)) : Math.max(1, Math.min(1.7, (y1 - y0) / Math.max(1, full), 1000 / wide)));
  items.forEach((it, i) => { const [h, p] = hs[i]; if (t >= it.ts - 0.001) html += `<div data-qa="item" style="position:absolute;left:0;width:${W}px;top:${y}px;height:${itemH(it)}px;opacity:${clamp((t - it.ts) / 0.1 + 0.3)}">${paintItem(it, t, 940)}</div>`; y += h; });
  const pts = pin ? (beat.layout === 'AT' ? Math.min(pin.ts, beat.t0) - 0.2 : pin.ts) : 0;      // the reference: the hook picture is already ON at frame 0
  // REF ENTRANCES (forensic 2026-11-19): a new picture on a layout cut fades in from 0 over 3 frames, no scale; a picture that replaces
  // another in the SAME layout (reel.py marks it "swap": "glitch") is on at once and glitches for 3 frames
  // the reference (Dfr6dXevXxu 12.20 s, 29.63 s): it starts on the OLD picture 2 frames before the cut (.35, .7), then the new one 4 frames (1, .75, .5, .25)
  const nb = window.JOB.beats[window.JOB.beats.indexOf(beat) + 1], fe = Math.floor((beat.t1 - t) * 30 + 1e-6);
  const gf = Math.floor((t - beat.t0) * 30 + 1e-6), gl = !T.v2 ? 0 : Math.max(beat.swap === 'glitch' ? ([1, 0.75, 0.5, 0.25][gf] || 0) : 0, nb && nb.swap === 'glitch' ? ([0.7, 0.35][fe] || 0) : 0);
  const pin2 = pin && Object.assign({}, pin, { wd: pw, h: ph, acc: !!col, bleed, dk: !!db, ts: gl > 0 || (T.v2 && beat.swap === 'glitch') ? Math.min(pts, beat.t0) - 0.01 : pts, kin: T.v2 ? (beat.swap === 'glitch' ? 0.001 : 0.1) : 0 });
  const pinIn = pin && (gl > 0 ? glitchBox(paintItem(pin2, t, 940), gl, gf + 1 + beat.id * 13, bleed ? 0 : Math.round((W - pw) / 2), bleed ? W : pw, ph, bleed ? 0 : db ? 16 : 22) : paintItem(pin2, t, 940));
  const pinned = pin && (t >= pts - 0.001 || (T.v2 && beat.swap === 'glitch')) ? `<div data-qa="item" style="position:absolute;left:0;width:${W}px;top:${px}px;height:${ph}px;opacity:${T.v2 ? 1 : clamp((t - pts) / 0.1 + 0.3)}">${pinIn}</div>` : '';
  const real = all.some(it => it.k === 'image' || it.k === 'frames');      // v2: a real picture brings its own dark frame = the box (no box in a box)
  const box = T.v2 && !real ? `<div data-qa="v2card" style="position:absolute;left:${col ? col[0] : V2.frame[0]}px;top:${col ? col[1] : y0 - 45}px;width:${col ? col[2] : V2.frame[2]}px;height:${col ? col[3] : y1 - y0 + 90}px;border-radius:${col ? 22 : V2.r}px;background:#fff;${col ? V2.pic : `border:1px solid #ECEBF2;box-shadow:${V2.sh}`}"></div>` : '';
  const bw = col && (box || pinned) ? (box ? beam(col[0] + 2, col[1] + 2, col[2] + 4, col[3] + 4, 24, 4, t, 'pic') : '') : '';
  // the moving light runs on the navy D card too (her note 2026-11-20 + Nate Herk's reel: the light travels round the document card on dark)
  // the light fades in WITH its picture (3 frames): never two light brackets floating on an empty stage on a cut's first frame
  const pbeam = (col || db) && pinned && !bleed ? `<div style="position:absolute;inset:0;opacity:${clamp((t - pin2.ts) / 0.1)}">${beam((db ? db[0] : col[0]) + 2, px + 2, pw - 4, ph - 4, (db ? 16 : V2.r) - 2, 4, t, 'pin')}</div>` : '';
  return box + bw + `<div data-qa="stack" data-y0="${y0}" data-y1="${y1}" style="position:absolute;inset:0;opacity:${out};transform:scale(${(0.985 + 0.015 * out) * (beat.cont || T.v2 ? 1 : 1 + 0.06 * Math.pow(1 - clamp((t - beat.t0) / 0.27), 3))});transform-origin:50% 30%">${pinned}${pbeam}<div style="position:absolute;inset:0;transform:scale(${zoom});transform-origin:50% ${(y0 + y1) / 2}px">${html}</div></div>`;
}
// ---------- SIGNATURE SCREEN (her brand moment; spec measured on a reference, in her purple with ONE yellow word). Full screen,
// hard cut in and out, 1.0-1.6 s, once per reel right after the hook. Line 1 white; line 2 huge, yellow, capitals; each word blurs in
// on the word she says; four blurred asterisks turn slowly behind.
const ASTER = (sz, rot) => `<svg width="${sz}" height="${sz}" viewBox="-50 -50 100 100" style="transform:rotate(${rot}deg)">${[0, 60, 120].map(a => `<rect x="-9" y="-48" width="18" height="96" rx="9" fill="#8a3dff" transform="rotate(${a})"/>`).join('')}</svg>`;
function signature(beat, t) {
  const m = beat.media, tl = t - beat.t0, t2 = (m.ts2 ?? beat.t0 + (beat.t1 - beat.t0) * 0.45) - beat.t0;
  const A = [[-140, 40, 640, 14, .38, 6], [600, 1180, 760, 14, .38, -6], [760, 180, 330, 22, .22, 9], [-60, 1420, 380, 22, .22, -8]];
  const stars = A.map(([x, y, sz, bl, op, sp]) => `<div style="position:absolute;left:${x}px;top:${y}px;filter:blur(${bl}px);opacity:${op}">${ASTER(sz, t * sp)}</div>`).join('');
  const w1 = (m.l1 || '').split(' '), n1 = w1.length;
  const l1 = w1.map((x, i) => { const a = clamp((tl - i * Math.min(0.06, t2 / Math.max(1, n1))) / 0.1); return `<span style="display:inline-block;margin:0 14px;opacity:${a};filter:blur(${(1 - a) * 14}px);transform:translateY(${(1 - a) * 18}px)">${esc(x)}</span>`; }).join('');
  const L2 = (m.l2 || '').toUpperCase(), fs = Math.min(320, Math.floor(980 / Math.max(2, L2.length) / 0.66));
  const l2 = [...L2].map((c, i) => { const a = clamp((tl - t2 - i * 0.05) / 0.12); return `<span style="display:inline-block;opacity:${a};filter:blur(${(1 - a) * 18}px);transform:scale(${0.8 + 0.2 * back(a)})">${c === ' ' ? '&nbsp;' : esc(c)}</span>`; }).join('');
  return `<div style="position:absolute;inset:0;background:radial-gradient(120% 70% at 50% 0%, #6f00ff 0%, #2a0b7a 45%, #0e0820 100%)"></div>${stars}
    <div style="position:absolute;inset:0;background:radial-gradient(70% 45% at 50% 50%, transparent 40%, rgba(8,4,20,.45) 100%)"></div>
    <div data-qa="sig" style="position:absolute;left:0;right:0;top:${760 - fs * 0.2}px;text-align:center">
      <div style="font:800 116px/1.1 Poppins;color:#fff;letter-spacing:-3px">${l1}</div>
      <div style="font:900 ${fs}px/1.02 Poppins;color:#ffd84a;letter-spacing:-6px;text-shadow:0 0 60px rgba(255,216,74,.45),0 8px 0 rgba(14,8,32,.35);margin-top:6px;white-space:nowrap">${l2}</div></div>`;
}
// a 2-3 word section headline above the picture, last word in her purple (the reference changes one every clause; we use one per section)
function label(beat, t) {
  if (T.v2 || !beat.label || beat.layout === 'AT' || beat.layout === 'S' || beat.layout === 'F') return '';
  const ws = beat.label.split(' '), k = beat.labelCont ? 1 : back(clamp((t - beat.t0) / 0.22));
  return `<div data-qa="label" style="position:absolute;left:0;right:0;top:${(LAY[beat.layout] || LAY.A).head ? 96 : 150}px;text-align:center;font:800 46px/1 Poppins;letter-spacing:1px;text-transform:uppercase;color:#111116;transform:scale(${k});opacity:${beat.labelCont ? 1 : clamp((t - beat.t0) / 0.08)}">${esc(ws.slice(0, -1).join(' '))} <span style="color:${T.accent}">${esc(ws[ws.length - 1])}</span></div>`;
}
function cta(beat, t) {
  const m = beat.media || {}; if (m.type !== 'cta') return '';
  const tl = t - beat.t0, t2 = (m.ts2 ?? beat.t0 + 0.4) - beat.t0, t3 = (m.ts3 ?? beat.t0 + 1.1) - beat.t0, word = (m.word || '').toUpperCase();
  const fs = Math.min(150, Math.floor(820 / Math.max(4, word.length) / 0.7)), a1 = clamp(tl / 0.12), wp = eIO(clamp((tl - t2) / 0.24)), a3 = clamp((tl - t3) / 0.15);
  const sh = 'text-shadow:0 4px 24px rgba(0,0,0,.55),0 0 2px rgba(0,0,0,.6)';
  return `<div style="position:absolute;left:0;right:0;top:900px;height:700px;background:linear-gradient(180deg,transparent 0%,rgba(10,6,24,.62) 38%,rgba(10,6,24,.62) 72%,transparent 100%)"></div>
  <div data-qa="cta" style="position:absolute;left:0;right:0;top:1090px;text-align:center">
    <div style="font:800 84px/1 Poppins;color:#fff;letter-spacing:-2px;opacity:${a1};transform:translateY(${(1 - a1) * 20}px);${sh}">${esc(m.line || 'Comment')}</div>
    <div style="display:inline-block;margin-top:30px;padding:22px 54px 18px;border-radius:40px;background:#6f00ff;box-shadow:0 18px 50px rgba(60,0,160,.55);clip-path:inset(0 ${(1 - wp) * 100}% 0 0 round 40px);transform:scale(${1 + 0.06 * Math.sin(Math.PI * clamp((tl - t2 - 0.2) / 0.25))})">
      <span style="font:900 ${fs}px/1.1 Poppins;color:#ffd84a;letter-spacing:-2px;white-space:nowrap">${esc(word)}</span></div>
    <div style="font:600 50px/1.2 Poppins;color:#fff;margin-top:34px;opacity:${a3};transform:translateY(${(1 - a3) * 16}px);${sh}">${esc(m.sub || "and I'll send you the link")}</div></div>`;
}
function ctaCard(beat, t) {            // base layer: the logo card (name letters drop in one by one)
  const m = beat.media, tl = t - beat.t0, k = eIO(clamp(tl / 0.25)), name = m.name || '';
  const letters = [...name].map((c, i) => { const a = back(clamp((tl - 0.18 - i * 0.035) / 0.2)); return `<span style="display:inline-block;transform:translateY(${(1 - a) * 46}px);opacity:${clamp((tl - 0.18 - i * 0.035) / 0.08)}">${c === ' ' ? '&nbsp;' : esc(c)}</span>`; }).join('');
  return `<div data-qa="card" style="position:absolute;left:190px;top:${250 + (1 - k) * 30}px;width:700px;height:360px;border-radius:44px;background:#fff;border:3px solid #e4e1ea;box-shadow:0 22px 60px rgba(30,20,60,.14);opacity:${clamp(tl / 0.1)};display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;overflow:hidden">
    ${m.logo ? `<img src="${m.logo}" style="height:${m.logoH || 150}px;max-width:560px;object-fit:contain;border-radius:${m.logoR ?? 28}px">` : ''}
    <div style="font:600 ${m.logo ? 78 : 110}px/1 Poppins;color:#111116;letter-spacing:-2px;white-space:nowrap">${letters}</div></div>`;
}
function ctaWords(beat, t) {           // captions layer: COMMENT, then the word in quotes, both italic serif capitals
  const m = beat.media, tl = t - beat.t0, t2 = (m.ts2 ?? beat.t0 + 0.4) - beat.t0, word = `\u201C${(m.word || '').toUpperCase()}\u201D`;
  const a1 = back(clamp(tl / 0.18)), a2 = back(clamp((tl - t2) / 0.2)), fs = Math.min(116, Math.floor(940 / word.length / 0.72));
  return `<div data-qa="cta" style="position:absolute;left:0;right:0;top:${(m.capY ?? 985) - 190}px;text-align:center;font-family:Georgia,'Times New Roman',serif;font-style:italic;font-weight:700;letter-spacing:-2px">
    <div style="font-size:116px;line-height:.96;margin-bottom:14px;color:#111116;transform:scale(${0.86 + 0.14 * a1});opacity:${clamp(tl / 0.06)}">COMMENT</div>
    <div style="font-size:${fs}px;line-height:1;color:${T.accent};transform:scale(${0.8 + 0.2 * a2});opacity:${clamp((tl - t2) / 0.06)};white-space:nowrap">${word}</div></div>`;
}
// v2 signature: a drawn card (board2 tile 3): small grey line 1, line 2 huge in Instrument Serif italic purple, each on its spoken word
function signatureV2(beat, t) {      // her note "the free screen is visually unappealing": a full-screen brand moment in her purple, the word huge
  const m = beat.media, tl = t - beat.t0, t2 = (m.ts2 ?? beat.t0 + 0.3) - beat.t0, k = eOut(clamp(tl / 0.18)), a2 = back(clamp((tl - t2) / 0.24));
  return `<div data-qa="sig" style="position:absolute;inset:0;background:linear-gradient(160deg,#6A27FA 0%,#631FF8 45%,#4E12D6 100%)">
    <div style="position:absolute;inset:0;background-image:radial-gradient(rgba(255,255,255,.16) 2px,transparent 2.5px);background-size:44px 44px"></div>
    <div style="position:absolute;left:0;right:0;top:600px;text-align:center;font:700 78px Inter;letter-spacing:-2px;color:rgba(255,255,255,.86);transform:translateY(${(1 - k) * 30}px);opacity:${k}">${esc(m.l1 || '')}</div>
    <div class="pfi" style="position:absolute;left:0;right:0;top:700px;text-align:center;font-size:330px;line-height:1.05;color:#fff;letter-spacing:-6px;transform:scale(${0.6 + 0.4 * a2});opacity:${clamp((tl - t2) / 0.06)}">${esc((m.l2 || '').toLowerCase())}</div></div>`;
}
// v2 CTA = tile 4b (research/look-v2/o2_B_ctaA.png): "Comment", the word in black Instrument Serif italic on a lavender highlighter slab
// tilted -2deg, "and I'll send you the link", the tool's logo tile + the GitHub tile; her card with head pop below (reel.py)
function ctaV2(beat, t) {
  // the comment word sits in HER brand purple with white letters, the same purple as the hook's title pill (her note 2026-11-20)
  const m = beat.media, tl = t - beat.t0, t2 = (m.ts2 ?? beat.t0 + 0.4) - beat.t0, word = `“${(m.word || '').toUpperCase()}”`;
  const a1 = back(clamp(tl / 0.2)), wp = eIO(clamp((tl - t2) / 0.26)), aw = clamp((tl - t2 - 0.08) / 0.1), a3 = clamp((tl - t2 - 0.35) / 0.2), a4 = back(clamp((tl - t2 - 0.5) / 0.26));
  const fs = Math.min(190, Math.floor(1000 / word.length / 0.52));
  const tile = (inner, dark) => `<div style="width:140px;height:140px;border-radius:34px;background:${dark ? V2.ink : '#fff'};${dark ? '' : 'border:2px solid #E5E5EA;'}display:flex;align-items:center;justify-content:center;box-shadow:0 14px 30px rgba(18,21,37,.10);transform:scale(${a4})">${inner}</div>`;
  return `<div data-qa="cta" style="position:absolute;left:0;right:0;top:200px;text-align:center">
    <div style="font:700 120px/1.2 Inter;letter-spacing:-4px;color:${V2.ink};transform:scale(${0.86 + 0.14 * a1});opacity:${clamp(tl / 0.06)}">${esc(m.line || 'Comment')}</div>
    <div data-qa="ctaword" style="display:inline-block;background:${V2.acc};border-radius:10px;padding:0 30px 10px;margin-top:8px;transform:rotate(-2deg);clip-path:inset(-20px ${(1 - wp) * 100}% -20px 0 round 10px)"><span class="isi" style="font-size:${fs}px;line-height:1.25;color:#fff;white-space:nowrap;opacity:${aw}">${esc(word)}</span></div>
    <div style="font:500 50px Inter;color:${V2.grey};margin-top:30px;opacity:${a3};transform:translateY(${(1 - a3) * 14}px)">${esc(m.sub || "and I'll send you the link")}</div>
    <div style="display:flex;gap:26px;justify-content:center;margin-top:50px">${m.logo ? tile(`<img src="${m.logo}" style="width:110px;max-height:110px;object-fit:contain">`) : ''}${tile(ICON.github(84).replace(/#111116/g, '#fff').replace(/fill="#[0-9a-fA-F]{3,6}"/, 'fill="#fff"'), true)}</div></div>`;
}
function phoneBox(beat, m) {       // a phone as tall as the layout allows, centred
  const big = beat.layout === 'B', h = big ? 1400 : beat.layout === 'C' ? 850 : 660, w = Math.round(h * (m.ar || 0.49));
  return [Math.round((W - w) / 2), big ? 170 : beat.layout === 'C' ? 60 : 236, w, h];
}
function paintPhone(m, w, h, u, dur, tl) {   // real phone footage inside a phone body (frames dir or one still), with an optional tap dot
  const i = m.dir ? Math.min(m.count, 1 + Math.floor(tl * (m.fps || 15) * (m.speed || 1))) : 0, src = m.dir ? `${m.dir}/${String(i).padStart(4, '0')}.jpg` : m.src;
  let taps = '';
  for (const tp of (m.taps || [])) { const k = (u - tp.at) / 0.12; if (k < 0 || k > 1.6) continue;
    taps += `<div style="position:absolute;left:${tp.x * w - 60}px;top:${tp.y * h - 60}px;width:120px;height:120px;border-radius:50%;border:8px solid ${T.pop};background:rgba(255,216,74,.3);transform:scale(${0.4 + 0.6 * eOut(k)});opacity:${1 - clamp(k - 0.6)}"></div>`; }
  return `<div style="position:absolute;inset:0;background:#0b0b10"></div><img src="${src}" style="position:absolute;left:14px;top:14px;width:${w - 28}px;height:${h - 28}px;object-fit:cover;object-position:${m.pos || '50% 0%'};border-radius:64px">
    <div style="position:absolute;left:50%;top:30px;width:${w * .3}px;height:34px;margin-left:${-w * .15}px;border-radius:17px;background:#000"></div>${taps}
    <div style="position:absolute;inset:0;border-radius:78px;box-shadow:inset 0 0 0 4px #3a3a46, inset 0 0 0 14px #0b0b10"></div>`;
}
const PAINT = { phone: paintPhone, folders: paintFolders, chat: paintChat, docs: paintDocs, message: paintMessage, image: paintImage, shot: paintShot, stat: paintStat, terminal: paintTerminal, logos: paintLogos, list: paintList, frames: paintFrames, comment: paintComment };

function cardBox(beat) {
  const L = LAY[beat.layout] || LAY.A, m = beat.media || {};
  let b = beat.card || (m.type === 'phone' ? phoneBox(beat, m) : L.card);
  if (!L.head && !beat.cardFixed) b = [b[0], Math.round(Math.max(110, 110 + (1290 - b[3]) / 2)), b[2], Math.min(b[3], 1290)];
  return b;
}
function card(beat, t) {
  const m = beat.media; if (!m) return '';
  if (beat.layout === 'F') return '';
  if (m.type === 'signature') return T.v2 ? signatureV2(beat, t) : signature(beat, t);
  if (m.type === 'cta2') return T.v2 ? ctaV2(beat, t) : ctaCard(beat, t);
  if (m.type === 'stack') return stack(beat, t);
  const L = LAY[beat.layout] || LAY.A, [x, y, w, h] = cardBox(beat), dur = beat.t1 - beat.t0, tl = t - beat.t0, u = clamp(tl / dur);
  if (T.clean) { const k = beat.cont ? 1 : eOut(clamp(tl / 0.2)), rad0 = m.type === 'phone' ? 78 : 44;
    return `<div data-qa="card" style="position:absolute;left:${x}px;top:${y + (1 - k) * 30}px;width:${w}px;height:${h}px;opacity:${beat.cont ? 1 : clamp(0.55 + tl / 0.07)};transform:scale(${0.975 + 0.025 * k});border-radius:${rad0}px;overflow:hidden;background:#fff;box-shadow:${T.paper ? `0 0 0 5px ${T.royal},0 0 34px rgba(111,0,255,.45),0 28px 70px rgba(20,20,50,.22)` : '0 0 0 1.5px #e7e7ec,0 22px 60px rgba(20,20,40,.10)'}">${(PAINT[m.type] || paintShot)(m, w, h, u, dur, tl)}</div>`; }
  const fu = beat.cont ? 1 : clamp(tl / 0.4), d = dragOpen(fu), inner = (PAINT[m.type] || paintShot)(m, w, h, u, dur, tl), rad = m.type === 'phone' ? 78 : 38;
  return `<div style="position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;clip-path:inset(0 ${(1 - d) * 100}% ${(1 - d) * 100}% 0 round ${rad}px);border-radius:${rad}px;overflow:hidden;box-shadow:0 30px 80px rgba(0,0,0,.4),0 0 90px ${T.glow};background:#120b26">${inner}</div>
    ${m.type === 'phone' ? '' : frameBox(x, y, w, h, rad, fu)}`;
}
function headPanel(beat, t) {
  const L = LAY[beat.layout] || LAY.A; if (!L.head || beat.head === false) return '';
  const G = window.JOB.head || { panel: [110, 1300, 860, 700] }, [x, y, w, h] = G.panel;
  if (T.v2) { const c = V2.card, b = V2.bd;
    const hh = H - c[1] + b + 80;
    // camera border = the NEON RING drawn by engine/ring.py and composited in reel.py OVER her footage, behind her head (her pick
    // 2026-11-19, skill/reports/camera-border.md); the base layer keeps only an empty geometry marker + the grey card under the footage
    return `<div data-qa="camborder" style="position:absolute;left:${c[0] - b}px;top:${c[1] - b}px;width:${c[2] + 2 * b}px;height:${hh}px;border-radius:${V2.r + b}px"></div>
    <div style="position:absolute;left:${c[0]}px;top:${c[1]}px;width:${c[2]}px;height:${H - c[1] + 40}px;border-radius:${V2.r}px;background:#e9e9ee"></div>`; }
  if (T.clean && !G.card) return `<div style="position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;border-radius:64px 64px 0 0;background:linear-gradient(180deg,#ececf0,#dcdce3);box-shadow:0 0 0 4px ${T.royal},0 24px 60px rgba(20,20,40,.16)"></div>`;
  if (T.clean) { const c = G.card; return `<div style="position:absolute;left:${c[0]}px;top:${c[1]}px;width:${c[2]}px;height:${H - c[1] + 90}px;border-radius:64px;box-shadow:${T.paper ? `0 0 0 6px ${T.royal},0 0 40px rgba(111,0,255,.5),` : `0 0 0 4px ${T.royal},`}0 24px 60px rgba(20,20,40,.16);background:#e9e9ee"></div>`; }
  if (!L.panel) return `<div style="position:absolute;left:0;top:${H - 1050}px;width:${W}px;height:1050px;background:linear-gradient(180deg,transparent 0%,${T.dim}e0 34%,${T.dim} 62%)"></div>`;
  return `<div style="position:absolute;left:${x}px;top:${y}px;width:${w}px;height:${h}px;border-radius:44px 44px 0 0;background:${T.panel};box-shadow:0 0 70px ${T.glow}"></div>` + frameBox(x, y, w, h + 60, 44, 1, false);
}
function title(t, onFootage) {
  const J = window.JOB, ti = J.title; if (!ti || t >= ti.until) return '';
  // THE HOOK (her note 2026-11-19: "my eyes do not go on the hook"): ONE design on the face opening and on the next screen, as wide as the
  // frame allows (each line fitted to ~900 px), line 2 in a purple pill that wipes open (the reference rule 2). On footage a dark scrim sits behind it.
  // SAFE ZONE (her note 2026-11-19): Instagram covers the top ~220 px and the bottom ~420 px; the reference's titles start at y 255. Ours start at 256.
  // TWO PURPLE PILLS GLUED TOGETHER (her ask): a small one for line 1, a bigger one for line 2 that overlaps it and wipes open.
  if (T.v2) { const out = 1, n1 = ti.l1.trim().split(/\s+/).length, wp = eIO(clamp((t - 0.13) / 0.3));      // her note: the hook must visibly APPEAR
    // REF HOOK (forensic 2026-11-19, research/forensic-ref/01-hook.jpg): the words of line 1 land ONE BY ONE, 0.1 s apart (3 frames), each
    // fading in from a light ghost to ink in 0.12 s; the accent pill wipes open left -> right from 0.13 s while its words keep landing one by one
    const hw = (txt, t0, ink, ghost) => txt.trim().split(/\s+/).map((w, i) => { const u = clamp((t - t0 - 0.1 * i) / 0.12);
      return `<span style="color:${u >= 1 ? ink : ghost};opacity:${u <= 0 ? 0 : 0.35 + 0.65 * u}">${esc(w)}</span>`; }).join(' ');
    // the reference (10 of 13 openings): line 1 bold ink; line 2 white serif italic in a SATURATED accent pill, flanked by the tool's icon; top at 14-17 %
    // REF TITLE WIDTH (REPORT #5): line 1 is sized so it is AS WIDE AS THE PILL under it (measured in the page's own fonts), 60-140 px,
    // <= 940 px, and the two lines must END 8 px above the hook picture card (AT: colAT top + 14). When that room caps line 1 below the pill's
    // width, the pill steps down 5 % at a time until both lines match (never under 72 px)
    const TS = window.__ts ?? (window.__ts = (() => { const cx = document.createElement('canvas').getContext('2d');
      const meas = (font, txt, ls) => { cx.font = font; return cx.measureText(txt).width + ls * (txt.length - 1); };
      const w100 = Math.max(1, meas('700 100px Inter', ti.l1, -2)); let a2 = Math.min(108, Math.floor(720 / Math.max(4, ti.l2.length) / 0.5)), a1 = 60;
      for (let k = 0; k < 10; k++) {
        const pw = Math.min(940, meas(`italic 800 ${a2}px PFI`, ti.l2, -1) + 60), room = Math.floor((V2.colAT[1] + 14 - 8 - V2.top - 6 - (a2 * 1.18 + 14)) / 1.12);
        a1 = Math.max(60, Math.min(140, room, Math.floor(100 * pw / w100)));
        if (a1 * w100 / 100 >= 0.93 * pw || a2 <= 72) break;
        a2 = Math.max(72, Math.floor(a2 * 0.95));
      }
      return { s1: a1, s2: a2 }; })());
    const s1 = TS.s1, s2 = TS.s2;
    const J2 = window.JOB, logo = ti.logo || ((J2.beats.find(b => (b.media || {}).logo) || {}).media || {}).logo;
    const li = logo && img(logo), sq = li && li.naturalWidth && li.naturalWidth / li.naturalHeight < 1.5;
    const tile = rot => sq ? `<div style="flex:none;width:96px;height:96px;border-radius:24px;background:#fff;border:2px solid #E5E5EA;box-shadow:0 10px 24px rgba(18,21,37,.14);display:flex;align-items:center;justify-content:center;transform:rotate(${rot}deg) scale(${back(clamp((t - 0.35) / 0.25))})"><img src="${logo}" style="width:80px;max-height:80px;object-fit:contain"></div>` : '';
    return `${onFootage ? `<div style="position:absolute;left:0;right:0;top:0;height:720px;background:linear-gradient(180deg,rgba(8,6,20,.5),rgba(8,6,20,.25) 60%,rgba(8,6,20,0))"></div>` : ''}
    <div data-qa="title" style="position:absolute;left:0;right:0;top:${V2.top}px;text-align:center;opacity:${out}">
      <div style="font:700 ${s1}px/1.12 Inter;letter-spacing:-2px">${hw(ti.l1, 0.03, onFootage ? '#fff' : V2.ink, onFootage ? 'rgba(255,255,255,.35)' : '#C9C9D3')}</div>
      <div style="display:flex;align-items:center;justify-content:center;gap:18px;margin-top:6px">${tile(-8)}<div style="background:${V2.acc};border-radius:10px;padding:2px 30px 12px;clip-path:inset(-20px ${(1 - wp) * 100}% -20px 0 round 10px)"><span class="pfi" style="font-size:${s2}px;line-height:1.18;letter-spacing:-1px;white-space:nowrap">${hw(ti.l2, 0.03 + 0.1 * n1, '#fff', 'rgba(255,255,255,.4)')}</span></div>${tile(8)}</div></div>`; }
  const fit = (s, max) => Math.min(max, Math.floor(880 / Math.max(4, s.length) / 0.6));
  const s1 = fit(ti.l1, 74), s2 = fit(ti.l2, 100), k1 = back(clamp(t / 0.22)), wipe = clamp((t - 0.2) / 0.24), e = 1 - Math.pow(1 - wipe, 3);
  const out = onFootage ? 1 : 1 - clamp((t - (ti.until - 0.12)) / 0.12), top = ti.y ?? 256;
  const pill = `display:inline-block;background:linear-gradient(180deg,#8226ff,#6400ee);color:#fff;white-space:nowrap;box-shadow:inset 0 2px 0 rgba(255,255,255,.22),0 14px 34px rgba(80,0,200,.32)`;
  return `${onFootage ? `<div style="position:absolute;left:0;right:0;top:0;height:700px;background:linear-gradient(180deg,rgba(8,6,20,.55),rgba(8,6,20,.3) 60%,rgba(8,6,20,0))"></div>` : ''}
  <div data-qa="title" style="position:absolute;left:0;right:0;top:${top}px;text-align:center;opacity:${out}">
    <div><div style="${pill};padding:10px 30px 18px;border-radius:22px 22px 0 0;font:700 ${s1}px/1.1 Poppins;letter-spacing:-1.5px;transform:scale(${k1});transform-origin:50% 100%;opacity:${clamp(t / 0.08)}">${esc(ti.l1)}</div></div>
    <div style="margin-top:-10px"><div style="${pill};padding:8px 40px 16px;border-radius:26px;font:800 ${s2}px/1.1 Poppins;letter-spacing:-2.5px;clip-path:inset(-40px ${(1 - e) * 100}% -60px 0);opacity:${clamp((t - 0.2) / 0.05)}">${esc(ti.l2)}</div></div></div>`;
}
const mixC = (a, b, u) => { const p = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)), A = p(a), B = p(b); return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * u)).join(',')})`; };
function caption(beat, t) {
  const J = window.JOB, c = (J.captions || []).find(c => t >= c.t0 && t < c.t1); if (!c) return '';
  if (T.v2) { const L2 = LAY[beat.layout] || LAY.A, D2 = beat.layout === 'D' && ((beat.media || {}).items || []).length, db = D2 && dBox(beat);
    const F2 = beat.layout === 'F' || !!D2, y = beat.layout === 'F' ? 1290 : db ? db[1] + db[3] + 101 : L2.head ? V2.capY : 1478;     // D: white words under the card (the reference)
    let on = -1; c.words.forEach((w, i) => { if (t >= w.s - 0.02) on = i; });
    // the reference (10 of 10 openings): plain bold words, NEVER boxed; said words in ink (an accent word in her purple), the words still to come light grey
    // REF ACCENT (forensic 2026-11-19, research/forensic-ref): ONE payoff word in the accent colour. A name (brand / tool, capital letter
    // inside or first) in the bold serif italic ("Vercel", "Playwright MCP"); a number or a plain word ("free", "90%") in the same bold sans.
    const acc = F2 ? '#B48CFF' : V2.acc, isName = s => /^[A-Z0-9]/.test(s) && /[a-z]/.test(s) && !/^\d/.test(s);
    // REF WORD FADE (REPORT #7 / #34): every word lands LIGHT GREY and turns ink (white on dark, the accent for the payoff word) in 2-3 frames
    const g0 = F2 ? '#7E849C' : V2.upcoming, fade = w => clamp((t - w.s + 0.02) / 0.08);
    const ws = c.words.filter((w, i) => i <= Math.max(0, on)).map(w => !w.em ? `<span style="color:${mixC(g0, F2 ? '#FFFFFF' : V2.ink, fade(w))}">${esc(w.w)}</span>`
      : isName(w.w) ? `<span class="pfi" style="color:${mixC(g0, acc, fade(w))};font-size:1.08em;letter-spacing:-1px">${esc(w.w)}</span>` : `<span style="color:${mixC(g0, acc, fade(w))}">${esc(w.w)}</span>`).join(' ');
    return `<div data-qa="caption" style="position:absolute;left:0;right:0;top:${y}px;text-align:center;white-space:nowrap;font:700 80px/1.15 Inter;letter-spacing:-1.5px;${F2 ? 'text-shadow:0 4px 20px rgba(0,0,0,.7),0 0 3px rgba(0,0,0,.6);' : ''}opacity:${clamp((t - c.t0) / 0.05)}">${ws}</div>`; }
  const L = LAY[beat.layout] || LAY.A, m = beat.media || {};
  if (beat.layout === 'F') { }
  const cb = beat.layout === 'F' ? [0, 0, 0, L.cap - 78] : m.type === 'stack' ? [0, 0, 0, (L.head ? Math.min(L.cap, 1000) : 1500) - 78] : cardBox(beat), y = L.head ? Math.max(Math.min(L.cap, 1000), cb[1] + cb[3] + 78) : beat.layout === 'F' ? L.cap : 1520;
  let s = '';
  for (const w of c.words) { if (t < w.s - 0.02) break; const k = back(clamp((t - w.s + 0.02) / 0.12));
    s += w.em && T.clean ? `<span style="display:inline-block;margin:0 11px;color:${beat.layout === 'F' ? '#ffd84a' : T.paper && beat.layout === 'B' ? '#c9a8ff' : T.em};transform:scale(${0.8 + 0.2 * k})">${esc(w.w)}</span>` : w.em ? `<span style="display:inline-block;font:700 108px/1 Caveat;color:${T.em};margin:0 12px;transform:scale(${k}) rotate(-3deg);text-shadow:${T.emSh}">${esc(w.w)}</span>`
              : `<span style="display:inline-block;margin:0 11px;transform:scale(${0.8 + 0.2 * k})">${esc(w.w)}</span>`; }
  return `<div style="position:absolute;left:30px;right:30px;top:${y - 60}px;height:120px;display:flex;align-items:center;justify-content:center;font:${T.clean && !T.paper && !L.head && beat.layout !== 'F' ? `italic 700 92px/1 Georgia,'Times New Roman',serif` : `700 ${T.clean ? 84 : 78}px/1 Poppins`};${T.clean && !T.paper && !L.head && beat.layout !== 'F' ? 'text-transform:uppercase;' : ''}color:${beat.layout === 'F' || (T.paper && beat.layout === 'B') ? '#fff' : T.cap};letter-spacing:${T.clean ? -2.5 : -1}px;white-space:nowrap;
    text-shadow:${beat.layout === 'F' ? '0 4px 20px rgba(0,0,0,.8),0 0 4px rgba(0,0,0,.7)' : T.capSh}">${s}</div>`;
}
function beatNo(beat) {
  return window.JOB.review ? `<div style="position:absolute;left:28px;top:28px;min-width:92px;height:92px;border-radius:24px;background:#fff;color:${T.royal};font:700 60px/92px Poppins;text-align:center;padding:0 12px;box-shadow:0 6px 20px rgba(0,0,0,.5)">${beat.id}</div>` : '';
}
window.renderAt = function (t) {
  const J = window.JOB; stage = stage || document.getElementById('stage'); setTheme(J.theme); stage.classList.toggle('v2', !!T.v2);
  const beat = J.beats.find(b => t >= b.t0 && t < b.t1) || J.beats[J.beats.length - 1];
  const F = beat.layout === 'F'; window.__beat = beat; window.__t = t;
  stage.innerHTML = J.layer === 'captions' ? (F ? title(t, true) + cta(beat, t) : '') + (beat.layout === 'S' || (beat.media || {}).type === 'cta' ? '' : (beat.media || {}).type === 'cta2' ? (T.v2 ? '' : ctaWords(beat, t)) : caption(beat, t)) + beatNo(beat) : bg(t, beat) + headPanel(beat, t) + card(beat, t) + label(beat, t) + (F ? '' : title(t));
};

// ---------- layout QA (render.mjs --qa): what must never reach her. Returns a list of plain-language problems for the frame on stage.
window.layoutProblems = function () {
  const P = [], R = e => e.getBoundingClientRect(), leafs = root => [...root.querySelectorAll('*')].filter(e => !e.children.length && e.tagName !== 'IMG' && (e.textContent || '').trim() && R(e).width > 2);
  const title = document.querySelector('[data-qa=title]'), st = document.querySelector('[data-qa=stack]'), card = document.querySelector('[data-qa=card]');
  if (title && R(title).height > 2 && R(title).top < 220) P.push(`title starts at y ${Math.round(R(title).top)}: Instagram covers the top 220 px (safe zone)`);
  if (st) {
    const y0 = +st.dataset.y0, y1 = +st.dataset.y1;
    for (const it of st.querySelectorAll('[data-qa=item]')) {
      const r = R(it); if (r.bottom > y1 + 6 && !it.querySelector('[data-bleed]')) P.push(`stack is too tall: an element ends at y ${Math.round(r.bottom)}, the caption line needs everything above ${y1}`);
      if (title && r.top < R(title).bottom + 4 && +getComputedStyle(title).opacity > 0.2) P.push('an element overlaps or touches the hook title (needs 4 px clear)');
      for (const e of [...it.querySelectorAll('*')]) { const q = R(e); if (!q.width || e.closest('[data-bleed]')) continue; const cs = getComputedStyle(e);
        if (e.children.length && cs.backgroundColor === 'rgba(0, 0, 0, 0)' && cs.borderTopWidth === '0px') continue;      // a layout wrapper, not a thing she sees
        if (q.left < 20 || q.right > 1060) { P.push(`"${(e.textContent || e.tagName).trim().slice(0, 30)}" runs off the side of the screen`); break; }
        if (q.bottom > r.bottom + 26 && !e.closest('svg')) { P.push(`"${(e.textContent || e.tagName).trim().slice(0, 30)}" is taller than its slot (text wrapped)`); break; } }
    }
  }
  if (card) { const c = R(card);
    if (title && c.top < R(title).bottom + 4 && +getComputedStyle(title).opacity > 0.2) P.push('the card overlaps or touches the hook title (needs 4 px clear)');
    for (const e of leafs(card)) { const q = R(e); if (q.right > c.right + 3 || q.left < c.left - 3 || q.bottom > c.bottom + 3) { P.push(`"${e.textContent.trim().slice(0, 30)}" is cut off by its card`); break; } } }
  for (const e of document.querySelectorAll('#stage *')) if (e.scrollWidth > e.clientWidth + 3 && getComputedStyle(e).overflow === 'hidden' && getComputedStyle(e).whiteSpace === 'nowrap' && e.clientWidth > 40 && !e.querySelector('img')) { P.push(`text is clipped: "${e.textContent.trim().slice(0, 30)}"`); break; }
  // FIRST SCREEN = the reference's split opening (skill/INTRO-SOP.md), checked while the hook title is up on a split screen; problems start "first screen:"
  const Jq = window.JOB, bt = window.__beat, tt = window.__t;
  // EVERY split screen (her rule 2026-11-19: one standard for every screen): the same fill + caption checks at the beat's end state
  // (all items arrived), problems start "screen SOP:"; the title checks stay on the first screen
  const first = Jq.title && tt < Jq.title.until, pre = first ? 'first screen' : 'screen SOP';
  if (T.v2 && bt && (first || tt >= bt.t1 - 0.25) && (LAY[bt.layout] || {}).head) {
    const vc = document.querySelector('[data-qa=v2card]'), cardEl = vc || [...document.querySelectorAll('[data-qa=item]')].find(e => e.querySelector('img')), tr = title && R(title), cr = cardEl && R(cardEl.firstElementChild && !vc ? cardEl.firstElementChild : cardEl);
    if (first && tr && (tr.top < 220 || tr.top > 340)) P.push(`first screen: the title starts at y ${Math.round(tr.top)} (the reference: 270-330)`);
    if (first && tr && cr && cr.top - tr.bottom > 45) P.push(`first screen: ${Math.round(cr.top - tr.bottom)} px of empty stage between title and picture (the reference: one tight column, <= 45)`);
    if (st && vc) { let x0 = 1e9, y0 = 1e9, x1 = 0, y1 = 0;
      for (const e of st.querySelectorAll('*')) { if (e.closest('svg') && e.tagName !== 'svg') continue; if (e.children.length && e.tagName !== 'svg') continue;
        const q = R(e); if (q.width < 3 || q.height < 3) continue; x0 = Math.min(x0, q.left); y0 = Math.min(y0, q.top); x1 = Math.max(x1, q.right); y1 = Math.max(y1, q.bottom); }
      const fill = x1 > x0 ? (x1 - x0) * (y1 - y0) / (cr.width * cr.height) : 0;
      if (fill < 0.55) P.push(`${pre}: the picture fills ${Math.round(fill * 100)} % of its card (the reference: the subject fills its card, >= 55 %)`); }
    const tmp = document.createElement('div'); tmp.innerHTML = caption(bt, tt); document.getElementById('stage').appendChild(tmp);
    const cap = tmp.querySelector('[data-qa=caption]');
    if (cap) { const kids = [cap, ...cap.querySelectorAll('*')], boxed = kids.some(e => { const b = getComputedStyle(e).backgroundColor; return b !== 'rgba(0, 0, 0, 0)' && b !== 'transparent'; });
      const q = kids.slice(1).reduce((r, e) => { const z = R(e); return z.width ? { top: Math.min(r.top, z.top) } : r; }, { top: 1e9 });
      if (boxed) P.push(pre + ': the caption sits in a box (the reference: plain words, never boxed)');
      if (cr && q.top < 1e9 && q.top - cr.bottom > 70) P.push(`${pre}: ${Math.round(q.top - cr.bottom)} px gap between picture and caption (the reference <= 70)`); }
    tmp.remove();
  }
  return [...new Set(P)];
};
