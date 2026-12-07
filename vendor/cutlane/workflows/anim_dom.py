#!/usr/bin/env python3
"""anim_dom.py: the shared manifest writer for ANY HTML animation (a Playwright page that can seek), for the universal animation QA
(`workflows/anim_qa.py`, her rule 2026-11-05: «all future skills, regardless of what we are rendering, catch this type of bugs»).
The levels kit's `anim_gates.trace` needs the element ids up front; a library template, a Sol-written screen, a HyperFrames comp or a
lean-lane scene has an arbitrary DOM, so this tracer tags every visible drawn element itself on the frame it first shows
(`data-aq`), and records per frame: its box, its opacity (the product up the tree), and for a TEXT its glyph box (a Range) plus the box
of the nearest drawn ancestor (a background, a border or an outline: the pill, card or block the words must stay inside, FIT).

    import anim_dom as AD
    tr = AD.Tracer(page, root='#scene')          # root = the composition's container (default: body)
    for f in range(n): page.evaluate(seek, f / fps); tr.grab(); page.screenshot(...)   # inside the builder's own frame loop
    man = tr.manifest(fps, size, events=..., cues=..., cuts=...)                    # the anim.json contract (anim_qa.py docstring)
    ok, lines = AD.check(mp4, man)               # writes <mp4 stem>.anim.json, runs anim_qa.py on a SILENT copy (see below)

Events: a builder that knows the parts of one change passes them (anim_qa's "events"); a page may also declare them itself with
`window.ANIM_EVENTS = [{name, members: {part: "<css selector>"}}]` (each selector's first element is traced as that member).
Sound: the builder's MP4 often carries her voice (a template, a scene of the cut); the voice is not a cue, so `check` runs anim_qa on
the picture only (audio dropped) unless `audio=True` (a clip whose sound is only its declared cues). The voice/SFX mix keeps its own
gates (sound budget, pairs). Tests: workflows/test_anim_dom.py.
"""
import os, sys, json, subprocess, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PROBE = r'''([root, minpx, live, opts]) => {
  opts = opts || {};
  const R = r => [r.left, r.top, r.right, r.bottom];
  const top = (root && document.querySelector(root)) || document.body;
  const op = e => { let o = 1; for (let n = e; n && n.nodeType === 1; n = n.parentElement) { const c = getComputedStyle(n);
      if (c.display === 'none' || c.visibility === 'hidden') return 0; o *= +c.opacity; } return o };
  /* opts.kit (a scene of the explainer kit, FR1 2026-11-07): a box is cut by the overflow of the ancestors that clip it (a proof window's
     overflow:hidden around a tall screenshot is not "past the frame"); null = nothing of it is visible. An absolute child is clipped only
     by the ancestors from its containing block down. */
  const clipBox = (e, r) => { let b = R(r); if (!opts.kit) return b;
    const abs = getComputedStyle(e).position === 'absolute', cb = abs ? e.offsetParent : null;
    if (getComputedStyle(e).position === 'fixed') return b;
    let seen = false;
    for (let p = e.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      if (abs && seen) break; if (p === cb) seen = true;
      const c = getComputedStyle(p); if (c.overflowX === 'visible' && c.overflowY === 'visible') continue;
      const q = p.getBoundingClientRect(); b = [Math.max(b[0], q.left), Math.max(b[1], q.top), Math.min(b[2], q.right), Math.min(b[3], q.bottom)]; }
    return (b[2] > b[0] && b[3] > b[1]) ? b : null; };
  const drawn = c => (c.backgroundColor && c.backgroundColor !== 'rgba(0, 0, 0, 0)' && c.backgroundColor !== 'transparent') || c.backgroundImage !== 'none'
      || (parseFloat(c.borderTopWidth) > 0 && c.borderTopStyle !== 'none' && !/rgba\(0, 0, 0, 0\)/.test(c.borderTopColor)) || (parseFloat(c.outlineWidth) > 0 && c.outlineStyle !== 'none');
  window.__aqn = window.__aqn || 0; const out = {}; const liveEls = (live || []).flatMap(q => [...document.querySelectorAll(q)]);
  for (const e of top.querySelectorAll('*')) {
    if (liveEls.some(l => l === e || l.contains(e))) continue;   // real footage is not animation
    const tag = e.tagName.toLowerCase(); if (['script', 'style', 'link', 'meta', 'br', 'defs', 'clippath', 'mask', 'lineargradient', 'radialgradient', 'stop', 'filter'].includes(tag)) continue;
    const own = [...e.childNodes].some(c => c.nodeType === 3 && c.textContent.trim());
    const c = getComputedStyle(e); const media = ['img', 'svg', 'video', 'canvas', 'image'].includes(tag);
    /* opts.svg (relations, 2026-11-09): an SVG shape is a drawn thing too (the Parker-route dot was a <circle>: untraced, so nothing
       could see it slide); shapes inside defs / clipPath / mask / pattern / symbol / marker are not on screen */
    const shape = !!opts.svg && ['circle', 'ellipse', 'rect', 'path', 'line', 'polyline', 'polygon', 'use'].includes(tag) && !e.closest('defs,clipPath,mask,pattern,symbol,marker');
    if (!own && !media && !shape && !drawn(c)) continue;          // a bare wrapper is not drawn: its children are
    const r = e.getBoundingClientRect(); if (r.width < minpx && r.height < minpx) continue;
    const o = op(e); if (!e.dataset) continue;
    const cb0 = clipBox(e, r); if (!cb0) continue;      // wholly inside a clipped-away part of an ancestor: not on screen this frame
    if (!e.dataset.aq) { if (o < 0.02) continue; e.dataset.aq = (own ? 't' : 'o') + (window.__aqn++); }
    const rec = {r: cb0, o: o, d: drawn(c) || media || shape}; if (opts.kit && e.closest('[data-in="rise"]')) rec.k = 1;   // k: inside the kit's designed `rise` entrance
    if (own) { const g = document.createRange(); g.selectNodeContents(e); rec.t = R(g.getBoundingClientRect());
      if (opts.kit) { const ct = clipBox(e, g.getBoundingClientRect()); if (ct) rec.t = ct; }
      { /* the Range box is the font's CONTENT area (ascent + descent), taller than the ink: trimmed vertically to the glyphs' real ink
           (canvas measureText, same font) so a capital line inside a snug pill is not read as overflow (measured: reel g0, 7 px) */
        const cv = window.__aqcv || (window.__aqcv = document.createElement('canvas').getContext('2d'));
        let txt = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
        if (c.textTransform === 'uppercase') txt = txt.toUpperCase(); else if (c.textTransform === 'lowercase') txt = txt.toLowerCase();
        cv.font = `${c.fontStyle} ${c.fontWeight} ${c.fontSize} ${c.fontFamily}`; const m = cv.measureText(txt);
        const top0 = rec.t[1], bot0 = rec.t[3], k = (r.height && e.offsetHeight) ? r.height / e.offsetHeight : 1;   // a CSS scale on the way up scales the metrics too
        if (txt && m.fontBoundingBoxAscent > 0) { rec.t[1] = top0 + (m.fontBoundingBoxAscent - m.actualBoundingBoxAscent) * k; rec.t[3] = bot0 - (m.fontBoundingBoxDescent - m.actualBoundingBoxDescent) * k;
          if (rec.t[3] < rec.t[1]) { rec.t[1] = top0; rec.t[3] = bot0; } } }
      for (let p = e; p && p !== top.parentElement; p = p.parentElement) { if (p === top || p === document.body) break;
        const pc = getComputedStyle(p); if (drawn(pc)) { const pr = p.getBoundingClientRect(); if (pr.width < 1600) rec.c = R(pr); break; } } }
    out[e.dataset.aq] = rec;
  }
  out.__live = (live || []).map(q => { let u = null;      // per selector: the union of its VISIBLE matches (a hidden section's footage is not on screen)
    for (const el of document.querySelectorAll(q)) { if (op(el) < 0.02) continue; const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue;
      const b = clipBox(el, r); if (!b) continue;      // footage zoomed past its window: only the part the window shows is masked
      u = u ? [Math.min(u[0], b[0]), Math.min(u[1], b[1]), Math.max(u[2], b[2]), Math.max(u[3], b[3])] : b; }
    return u || [0, 0, 0, 0] });
  if (opts.kit) out.__sec = [...document.querySelectorAll('section')].findIndex(x => x.classList.contains('on'));   // which section is on this frame
  const ev = window.ANIM_EVENTS; if (Array.isArray(ev)) { out.__events = ev.map(x => ({name: x.name, members: Object.fromEntries(Object.entries(x.members || {}).map(([k, s]) => { const el = document.querySelector(s); return [k, el && el.dataset ? (el.dataset.aq || null) : null] }))})) }
  return out; }'''


# relations (GROWINPLACE / ATTACHED, 2026-11-09): every traced element's box with the CAMERA taken out (a frame-sized container with a
#  transform: the slow push on #stage), so a thing is judged against itself and its host, never against the camera move
LOCAL = r'''([root]) => { const top = (root && document.querySelector(root)) || document.body; const W = innerWidth, H = innerHeight;
  const cams = [top, ...top.querySelectorAll('*')].filter(e => e instanceof HTMLElement && e.offsetWidth * e.offsetHeight >= 0.6 * W * H && getComputedStyle(e).transform !== 'none');
  const sv = cams.map(c => [c, c.style.transform, c.style.scale, c.style.translate, c.style.rotate]);
  for (const [c] of sv) { c.style.transform = 'none'; c.style.scale = 'none'; c.style.translate = 'none'; c.style.rotate = 'none'; }
  const out = {}; for (const e of top.querySelectorAll('[data-aq]')) { const r = e.getBoundingClientRect(); out[e.dataset.aq] = [r.left, r.top, r.right, r.bottom]; }
  for (const [c, a, b, x, y] of sv) { c.style.transform = a; c.style.scale = b; c.style.translate = x; c.style.rotate = y; }
  out.__cams = cams.map(c => c.id ? '#' + c.id : c.tagName.toLowerCase()); return out; }'''
# the moves the timeline makes ON PURPOSE (x, y, xPercent, yPercent, left, top, motionPath, attr x/y/cx/cy/d ..., and a TURN round a pivot
#  far outside the element: an orbit) on an element or an ancestor, from every GSAP timeline in window.__timelines; + a readable name per
#  traced element (for the report and the fix). "orbits" = the turns alone (hf_trace --fix never moves an orbit's pivot).
MOVES = r'''() => { const POS = new Set(['x','y','xPercent','yPercent','left','top','right','bottom','motionPath','translate','translateX','translateY','marginLeft','marginTop','transform']);
  const APOS = new Set(['x','y','cx','cy','x1','y1','x2','y2','d','points','transform']);
  const TF = new Set(['scale','scaleX','scaleY','rotation','rotate','rotationX','rotationY','rotationZ','skewX','skewY','width','height']);
  const ATF = new Set(['r','rx','ry','width','height','transform']);
  const ROT = new Set(['rotation','rotate','rotationZ']), NONE = new Set();
  const kf = v => !v || !v.keyframes ? [] : Array.isArray(v.keyframes) ? v.keyframes : [Object.fromEntries(Object.keys(v.keyframes).map(k => [k, 1]))];
  const has = (v, S, AS) => !!v && (Object.keys(v).some(k => S.has(k) || (k === 'attr' && v.attr && Object.keys(v.attr).some(a => AS.has(a)))) || kf(v).some(x => has(x, S, AS)));
  const isPos = v => has(v, POS, APOS), isTf = v => has(v, TF, ATF), isRot = v => has(v, ROT, NONE);   // a GSAP keyframes shake {x: [0, -14, 12 ...]} is a move too
  /* ORBIT (2026-11-09, the loop-template arrowheads + dot): a turn round a pivot FAR outside the element's own box carries it round that
     point on purpose (svgOrigin at a loop's centre), so it is a declared move, never a wrong pop pivot. A turn round its own centre, corner
     or edge stays judged by GROWINPLACE. The pivot and the box are read in the element's own units: an SVG shape's getBBox() against GSAP's
     own record of the pivot (_gsap.xOrigin / yOrigin, the same units, set by svgOrigin or transformOrigin, in this tween or an earlier set);
     an HTML element's border box against its transform-origin. Far = outside the box by more than half its size (and > 8 px). */
  const org = (s, w, h) => { const K = {left: 0, top: 0, center: 50, centre: 50, right: 100, bottom: 100};
    let p = String(s).trim().split(/[\s,]+/).slice(0, 2); if (p.length < 2) p.push('center');
    if (/^(top|bottom)$/.test(p[0]) || /^(left|right)$/.test(p[1])) p = [p[1], p[0]];
    return p.map((v, i) => { const d = i ? h : w; return v in K ? K[v] / 100 * d : /%$/.test(v) ? parseFloat(v) / 100 * d : (parseFloat(v) || 0); }); };
  const farPivot = (t, v) => { const vo = k => (v && v[k] != null) ? v[k] : (v && v.startAt && v.startAt[k] != null) ? v.startAt[k] : null; let box, px, py;
    if (t instanceof SVGGraphicsElement && t.getBBox) { let b; try { b = t.getBBox(); } catch (e) { return false; }
      box = [b.x, b.y, b.x + b.width, b.y + b.height]; const g = t._gsap, to = vo('transformOrigin'), so = vo('svgOrigin');
      if (to != null) { [px, py] = org(to, b.width, b.height); px += b.x; py += b.y; }          // GSAP reads an SVG transformOrigin from the box's corner
      else if (g && isFinite(g.xOrigin) && isFinite(g.yOrigin)) { px = g.xOrigin; py = g.yOrigin; }   // svgOrigin here or in an earlier set: GSAP's record
      else if (so != null) [px, py] = org(so, 0, 0);
      else return false; }
    else if (t instanceof HTMLElement) { const w = t.offsetWidth, h = t.offsetHeight; box = [0, 0, w, h];
      [px, py] = org(vo('transformOrigin') != null ? vo('transformOrigin') : getComputedStyle(t).transformOrigin, w, h); }
    else return false;
    const out = Math.hypot(Math.max(box[0] - px, 0, px - box[2]), Math.max(box[1] - py, 0, py - box[3]));
    return out > Math.max(8, 0.5 * Math.max(box[2] - box[0], box[3] - box[1])); };
  const W = innerWidth, H = innerHeight, big = t => { const r = t.getBoundingClientRect(); return r.width * r.height >= 0.6 * W * H; };
  const res = {}, rides = {}, orbits = {}; const TL = window.__timelines || {}; let tid = 0;
  const startOf = k => { const c = document.querySelector(`[data-composition-id="${k}"]`); return c ? parseFloat(c.dataset.start || 0) : 0; };
  const walk = (tl, off) => { for (const c of tl.getChildren(false, true, true)) { const s = off + c.startTime();
      if (c.getChildren) { walk(c, s); continue; }
      const pos = isPos(c.vars) || isPos(c.vars && c.vars.startAt), tf = isTf(c.vars) || isTf(c.vars && c.vars.startAt);
      const rot = isRot(c.vars) || isRot(c.vars && c.vars.startAt);
      for (const t of c.targets()) { if (!(t instanceof Element)) continue;
        const orb = rot && farPivot(t, c.vars);
        if (orb) for (const e of [t, ...t.querySelectorAll('[data-aq]')]) if (e.dataset && e.dataset.aq) (orbits[e.dataset.aq] = orbits[e.dataset.aq] || []).push([s, s + c.totalDuration()]);
        if (pos || orb) for (const e of [t, ...t.querySelectorAll('[data-aq]')]) if (e.dataset && e.dataset.aq) (res[e.dataset.aq] = res[e.dataset.aq] || []).push([s, s + c.totalDuration()]);
        /* parts INSIDE something that scales / turns ride it: the target itself is judged, its parts are not (the camera is taken out by LOCAL) */
        if (tf && !big(t)) { const k = tid++; for (const e of t.querySelectorAll('[data-aq]')) (rides[e.dataset.aq] = rides[e.dataset.aq] || []).push([s, s + c.totalDuration(), k]); } } } };
  for (const [k, tl] of Object.entries(TL)) if (tl && tl.getChildren) walk(tl, startOf(k));
  const names = {}; for (const e of document.querySelectorAll('[data-aq]')) { const t = e.tagName.toLowerCase();
    names[e.dataset.aq] = e.id ? t + '#' + e.id : t + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : ''); }
  const parents = {}; for (const e of document.querySelectorAll('[data-aq]')) { const up = []; for (let n = e.parentElement; n; n = n.parentElement) if (n.dataset && n.dataset.aq) up.push(n.dataset.aq); if (up.length) parents[e.dataset.aq] = up; }
  return {moves: res, rides, orbits, names, parents}; }'''


class Tracer:
    def __init__(self, page, root=None, minpx=4, live=(), kit=False, relations=False):
        """live = CSS selectors of REAL FOOTAGE on the page (her camera card, a screen recording): its box per frame goes to the
        manifest's "live", left out of HOLD / CREEP / EDGECLIP (anim_qa.mask_live); its own elements are not traced.
        kit=True (the explainer kit's chapter scenes, FR1 2026-11-07): boxes are cut by the overflow of their clipping ancestors, the
        section on each frame is recorded (hard cuts between sections are declared in the manifest as "cuts" / "section_cuts"), and
        elements inside the kit's `rise` entrance are declared in "jelly_skip". Default False: nothing changes for any other lane."""
        self.page, self.root, self.minpx, self.live, self.frames, self.kit = page, root, minpx, list(live), [], kit
        self.relations, self.rel = relations, None   # relations=True (GROWINPLACE / ATTACHED): SVG shapes traced, camera-free boxes, declared moves

    def grab(self):
        o = ({'kit': True} if self.kit else {}) | ({'svg': True} if self.relations else {})
        self.frames.append(self.page.evaluate(PROBE, [self.root, self.minpx, self.live, o]))
        if self.relations: self.frames[-1]['__local'] = self.page.evaluate(LOCAL, [self.root])

    def read_moves(self):
        """after the last grab, while the page is open: the timeline's declared moves + a name per traced element."""
        self.rel = self.page.evaluate(MOVES)

    def manifest(self, fps, size=(1920, 1080), events=(), cues=(), cuts=(), hold_from=None):
        m = manifest(self.frames, fps, size, events, cues, cuts, hold_from)
        if self.relations:
            if self.rel is None: self.read_moves()
            n = len(self.frames); mv = {}; ob = {}
            for key, dst in (('moves', mv), ('orbits', ob)):
                for i, iv in (self.rel or {}).get(key, {}).items():
                    fr = sorted({(max(0, int(a * fps) - 1), min(n - 1, int(b * fps + 0.999) + 1)) for a, b in iv})
                    for k in (i, i + ':text'):
                        if k in m['elements']: dst[k] = [list(x) for x in fr]
            rd = {}
            for i, iv in (self.rel or {}).get('rides', {}).items():
                fr = sorted({(max(0, int(a * fps) - 1), min(n - 1, int(b * fps + 0.999) + 1), int(k)) for a, b, k in iv})
                for k in (i, i + ':text'):
                    if k in m['elements']: rd[k] = [list(x) for x in fr]
            m['rides'] = rd; m['parents'] = {k: v for k, v in (self.rel or {}).get('parents', {}).items() if k in m['elements']}
            m['parents'].update({k: [k[:-5]] + m['parents'].get(k[:-5], []) for k in m['elements'] if k.endswith(':text')})
            m['moving'] = mv; m['orbits'] = ob; m['names'] = {**(self.rel or {}).get('names', {})}
            m['names'].update({k: m['names'].get(k[:-5], k) + ' (text)' for k in m['elements'] if k.endswith(':text')})
            m['camera'] = sorted({c for s in self.frames for c in (s.get('__local') or {}).get('__cams', [])})
        return m


class Recorder:
    """the same per-frame trace for a builder that DRAWS (PIL, numpy, ffmpeg overlays: no DOM to probe). The builder says what it drew
    on each frame, then calls next(); a Playwright page it screenshots can be probed into the same frame (page()).
        rec = AD.Recorder()
        rec.box('chip:music', (x0, y0, x1, y1), opacity=a)                       # a drawn thing
        rec.text('word:free', glyph_box, opacity=a, container=pill_box)          # a text: its ink box (+ the pill it must stay inside)
        rec.live('camera card', box)                                             # real footage pasted in (masked from HOLD/CREEP/EDGECLIP)
        rec.next()                                                               # one call per written frame
        man = rec.manifest(fps, size)                                            # the anim.json contract
    An id absent on a frame = not drawn there (opacity 0). Ids must be stable across frames (name + resting position, not the frame)."""
    def __init__(self):
        self.frames, self.cur, self.lives = [], {}, []
        self.pushes, self.push_frames, self.beat_cut = {}, [], None

    def push(self, name, scale=1.0, offset=(0, 0), box=None, origin=None):
        """this frame's value of a DECLARED slow push (anim_qa "push"): the builder's own numbers, never a guess. box None = whole frame."""
        rec = {'s': float(scale), 'o': [float(v) for v in offset]}
        if box is not None: rec['b'] = [float(v) for v in box]
        if origin is not None: rec['c'] = [float(v) for v in origin]
        self.cur.setdefault('__push', {})[name] = rec

    def declare_push(self, name, max_rate, source, max_total=5.0, elements=None):
        """the push's bounds from the lane's APPROVED spec (max_rate %/s, max_total %) and where they come from; elements = the ids it
        carries ([] = none: the boxes were recorded before the push was applied; None = anim_qa's default)."""
        self.pushes[name] = {'max_rate': float(max_rate), 'max_total': float(max_total), 'source': source, 'elements': elements}

    def box(self, id_, box, opacity=1.0):
        self.cur[str(id_)] = {'r': [float(v) for v in box], 'o': float(opacity)}

    def text(self, id_, box, opacity=1.0, container=None):
        rec = {'r': [float(v) for v in (container or box)], 'o': float(opacity), 't': [float(v) for v in box]}
        if container is not None: rec['c'] = [float(v) for v in container]
        self.cur[str(id_)] = rec

    def live(self, name, box):
        if name not in self.lives: self.lives.append(name)
        self.cur.setdefault('__live', {})[name] = [float(v) for v in box]

    def page(self, page, root=None, minpx=4, live=()):
        got = page.evaluate(PROBE, [root, minpx, list(live)])
        for i, (q, b) in enumerate(zip(live, got.pop('__live', []))): self.live(q, b)
        got.pop('__events', None); self.cur.update({k: v for k, v in got.items() if k != '__live'})

    def next(self):
        self.push_frames.append(self.cur.pop('__push', {}))
        lv = self.cur.pop('__live', {}); f = dict(self.cur)
        if self.lives: f['__live'] = [lv.get(n, [0, 0, 0, 0]) for n in self.lives]
        self.frames.append(f); self.cur = {}

    def manifest(self, fps, size=(1920, 1080), events=(), cues=(), cuts=(), hold_from=None):
        n = len(self.lives)   # a live name first seen late: earlier frames get an empty box for it
        fr = [dict(f, __live=(f.get('__live', []) + [[0, 0, 0, 0]] * n)[:n]) if n else f for f in self.frames]
        man = manifest(fr, fps, size, events, cues, cuts, hold_from)
        PS = []
        for name, meta in self.pushes.items():
            last = {'s': 1.0, 'o': [0.0, 0.0]}; sc, of, bx, og = [], [], [], []
            for pf in self.push_frames:
                last = pf.get(name, last); sc.append(last['s']); of.append(last['o']); bx.append(last.get('b')); og.append(last.get('c'))
            P = {'name': name, 'scale': {'frames': sc}, 'offset': {'frames': of}, 'max_rate': meta['max_rate'], 'max_total': meta['max_total'], 'source': meta['source']}
            if any(b is not None for b in bx): P['box'] = {'frames': [b or next(x for x in bx if x) for b in bx]}
            if any(c is not None for c in og): P['origin'] = {'frames': [c or next(x for x in og if x) for c in og]}
            if meta['elements'] is not None: P['elements'] = list(meta['elements'])
            PS.append(P)
        if PS: man['push'] = PS
        if self.beat_cut: man['beat_cut'] = True; man['beat_cut_why'] = self.beat_cut
        return man


def manifest(frames, fps, size=(1920, 1080), events=(), cues=(), cuts=(), hold_from=None):
    """frames = the per-frame probe dicts -> the anim.json contract. An element absent on a frame = opacity 0 there, box held."""
    ids = []
    for s in frames:
        for i in s:
            if not i.startswith('__') and i not in ids: ids.append(i)
    E = {}
    for i in ids:
        first = next(s[i] for s in frames if i in s)
        box, opa, tbox, cont, loc = [], [], [], [], []
        last = first; lastl = None
        for s in frames:
            rec = s.get(i)
            if rec: last = rec
            box.append(last['r']); opa.append(rec['o'] if rec else 0.0)
            if '__local' in s: lastl = s['__local'].get(i, lastl or last['r']); loc.append(lastl)
            if 't' in first: tbox.append(last.get('t', last['r'])); cont.append(last.get('c'))
        if 't' in first and not first.get('d', True): box = tbox   # a text with no background / border is drawn only by its glyphs: its layout box
        E[i] = {'kind': 'object', 'box': {'frames': box}, 'opacity': {'frames': opa}}   # is not on screen
        if len(loc) == len(frames) and 't' not in first: E[i]['local'] = {'frames': loc}   # relations: the box with the camera push taken out (measured: the punch-cut reference's off-frame word read 1907 px past the edge)
        if 't' in first:
            E[i + ':text'] = {'kind': 'text', 'box': {'frames': tbox}, 'opacity': {'frames': opa}}
            if all(c is not None for c in cont): E[i + ':text']['container'] = {'frames': cont}
    ev = list(events)
    if not ev:   # the page's own window.ANIM_EVENTS, resolved to the traced ids on the first frame they all exist
        for s in frames:
            if '__events' in s and all(v for x in s['__events'] for v in x['members'].values()):
                ev = [{'name': x['name'], 'members': {k: {'element': v} for k, v in x['members'].items()}} for x in s['__events']]; break
    m = {'fps': fps, 'size': list(size), 'elements': E, 'events': ev, 'cues': list(cues), 'cuts': list(cuts)}
    nl = max((len(s.get('__live', [])) for s in frames), default=0)
    if nl: m['live'] = [{'box': {'frames': [(s.get('__live') or [[0, 0, 0, 0]] * nl)[j] for s in frames]}, 'why': 'real footage (Tracer live)'} for j in range(nl)]
    if hold_from is not None: m['hold_from'] = hold_from
    if any('__sec' in s for s in frames): section_declares(m, frames, size)
    return m


def section_declares(m, frames, size, share=0.6):
    """FR1 (her kit's chapter scenes, Tracer kit=True): what the scene itself DECLARES, written into the manifest so anim_qa judges the animation
    and not the layout rotation. The kit changes the picture on HARD CUTS between sections (locked), so:
      "section_cuts": the frames on which the section changes (run_chapter judges HOLD / CREEP on the last section, not across the cuts);
      "cuts":         an element whose ONE big opacity / size step (anim_qa POP's rule: > 60 % of its whole change in one frame) falls on a
                      section-cut frame appears or leaves with its section: that step is the cut. An element that also pops anywhere else,
                      or whose big step is inside a section, is NOT listed: POP still judges it;
      "jelly_skip":   elements inside a `data-in="rise"` entrance: the kit's designed 28 px rise of text, not a body that takes off."""
    sec = [s.get('__sec', -1) for s in frames]; B = {k for k in range(1, len(sec)) if sec[k] != sec[k - 1]}
    W, H = size; cuts = list(m.get('cuts', [])); n = len(frames)
    for i, e in m['elements'].items():
        if i in cuts: continue
        bx, op = e['box']['frames'], e['opacity']['frames']; area = [max(0, b[2] - b[0]) * max(0, b[3] - b[1]) for b in bx]
        off = [b[2] <= 0 or b[3] <= 0 or b[0] >= W or b[1] >= H for b in bx]
        vis = [k for k in range(1, n) if op[k] > 0.02 and op[k - 1] > 0.02 and not off[k] and not off[k - 1]]; ons = [k for k in range(1, n) if not off[k] and not off[k - 1]]
        big = []
        for v, ks in ((op, ons), (area, vis)):
            if not ks: continue
            tot = sum(abs(v[f] - v[f - 1]) for f in ks)
            if tot < 1e-6 or (v is area and tot < 0.03 * max(v)): continue
            f = max(ks, key=lambda k: abs(v[k] - v[k - 1]))
            if abs(v[f] - v[f - 1]) / tot > share: big.append(f)
        if big and all(f in B for f in big): cuts.append(i)
    m['cuts'] = cuts; m['section_cuts'] = sorted(B)
    skip = list(m.get('jelly_skip', []))
    for s in frames:
        for i, r in s.items():
            if not i.startswith('__') and r.get('k') and i not in skip: skip.append(i)
    if skip: m['jelly_skip'] = skip


def run_chapter(mp4, manifest_path, **kw):
    """anim_qa on one CHAPTER render of the explainer kit (render.py's out.anim.json, written with Tracer kit=True). A chapter is a rotation of
    sections joined by hard cuts and it hard-cuts into the next chapter, so it is not one animation that settles: the full anim_qa answer
    stands for everything (FIT, EDGE, POP, JELLY ...), except HOLD and CREEP, which are judged where the picture can hold: on the LAST
    section (a final frame or two that are only the next chapter's first picture are left off). That section must settle and not creep;
    it must also hold 1.2 s when it lasts 1.2 s or more, and a shorter last section (it ends on a beat cut) only has to be settled
    before its last frame. A manifest with no "section_cuts" (an older render) is judged exactly as run() does. Returns (ok, lines)."""
    ok, lines = run(mp4, manifest_path, **kw)
    man = json.load(open(manifest_path))
    if ok or 'section_cuts' not in man or not any(l.startswith(('FAIL HOLD', 'FAIL CREEP')) for l in lines): return ok, lines
    import anim_qa as Q
    frames, fps, _ = Q.decode(str(mp4), 2)
    if man.get('live'): frames = Q.mask_live(frames, man['live'], 2)
    n = len(frames); cuts = [c for c in man['section_cuts'] if c < n]; end = n
    if cuts and n - cuts[-1] < 2: end = cuts[-1]; cuts = cuts[:-1]       # one frame of the next picture is not a section
    a = cuts[-1] if cuts else 0
    if end - a < 2: return ok, lines
    E = Q.elements(man, n); Es = {i: dict(e, box=e['box'][a:end], opacity=e['opacity'][a:end], off=e['off'][a:end]) for i, e in E.items()}
    held = (end - a) / fps >= 1.2; ok1, msg, hf = Q.chk_hold(frames[a:end], fps, None, min_s=1.2 if held else 0, E=Es); ok2, msg2 = Q.chk_creep(frames[a:end], hf)
    tag = f' [chapter: judged on its last section, frames {a}-{end}, {"1.2 s hold" if held else "ends on a beat cut, settled before its last frame"}]'
    out = [l for l in lines if not l.startswith(('PASS HOLD', 'FAIL HOLD', 'PASS CREEP', 'FAIL CREEP', 'RESULT'))]
    out += [('PASS ' if ok1 else 'FAIL ') + msg + tag, ('PASS ' if ok2 else 'FAIL ') + msg2 + tag]
    bad = [l.split(' ')[1] for l in out if l.startswith('FAIL ')]; out.append('RESULT ' + ('PASS' if not bad else 'FAIL: ' + ', '.join(bad)))
    return not bad, out


def check(mp4, man, prev=None, nxt=None, audio=False, out_json=None):
    """write <mp4 stem>.anim.json beside the clip, run anim_qa.py; returns (ok, lines). audio=False: the picture only (her voice is not a cue)."""
    mp = os.path.splitext(str(mp4))[0] + '.anim.json'
    with open(mp, 'w') as fh: json.dump(man, fh)
    return run(mp4, mp, prev, nxt, audio, out_json)


def run(mp4, manifest_path=None, prev=None, nxt=None, audio=False, out_json=None, no_manifest=False):
    src = str(mp4); tmp = None
    if not audio:
        tmp = tempfile.NamedTemporaryFile(suffix=os.path.splitext(src)[1] or '.mp4', delete=False).name   # same container (an alpha .mov stays a .mov)
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', src, '-an', '-c:v', 'copy', tmp], check=True); src = tmp
    cmd = [sys.executable, os.path.join(HERE, 'anim_qa.py'), src] + (['--manifest', str(manifest_path)] if manifest_path else []) + (['--no-manifest'] if no_manifest else [])
    cmd += (['--prev', str(prev)] if prev else []) + (['--next', str(nxt)] if nxt else []) + (['--json', str(out_json)] if out_json else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    finally:
        if tmp: os.unlink(tmp)
    lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
    return r.returncode == 0, lines


def trace_hf(html, n, fps=None, root='#root', live=('video',), relations=False):
    """a HyperFrames composition (a paused GSAP timeline at window.__timelines.main; hf-anim.js H.finish(), any HyperFrames comp) traced
    the way it renders: the page opened at the comp's own size, the timeline seeked to each of the n frames, the probe read. <video> =
    footage: its src dropped (a seeking video stalls headless Chrome), its box kept as live. Returns the manifest."""
    import re
    from playwright.sync_api import sync_playwright
    src = open(html, errors='ignore').read()
    W = int((re.search(r'data-width="(\d+)"', src) or re.search(r'width=(\d+)', src)).group(1)); H = int((re.search(r'data-height="(\d+)"', src) or re.search(r'height=(\d+)', src)).group(1))
    if fps is None:
        m = re.search(r'const FPS = ([\d.]+)(?:/([\d.]+))?', src); fps = float(m.group(1)) / float(m.group(2) or 1) if m else 30.0
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=['--allow-file-access-from-files']); pg = b.new_page(viewport={'width': W, 'height': H})
        pg.goto('file://' + os.path.abspath(html)); pg.wait_for_function('!!(window.__timelines && window.__timelines.main)', timeout=120000, polling=250)
        pg.evaluate('document.fonts.ready')
        pg.evaluate('() => { for (const v of document.querySelectorAll("video, audio")) { try { v.pause(); } catch (e) {} v.removeAttribute("src"); v.querySelectorAll("source").forEach(x => x.remove()); v.load(); } }')
        tr = Tracer(pg, root if pg.query_selector(root) else None, live=live, relations=relations)
        for f in range(n):
            pg.evaluate('t => { window.__timelines.main.seek(Math.max(t, 1e-6), false); }', f / fps); tr.grab()   # seek(0) on a paused timeline skips its time-0 set()s; the renderer shows them on frame 0 (measured: reel g0)
        if relations: tr.read_moves()
        b.close()
    return tr.manifest(fps, (W, H))


def frames_of(clip):
    r = subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames', '-of', 'csv=p=0', str(clip)], capture_output=True, text=True)
    return int(r.stdout.strip())


def rows(placement, log=print):
    """the gate of a lane that places rendered rows (placement-moves.json, placement.json): anim_qa on every row's file, picture only,
    each against its own <file stem>.anim.json (a row with no manifest = FAIL, the builder never traced it). Returns the failed ids."""
    R = json.load(open(placement)); R = R.get('rows', R) if isinstance(R, dict) else R; bad = []
    for r in R:
        f = r.get('file') or r.get('path')
        if not f or not os.path.exists(f): continue
        mp = os.path.splitext(f)[0] + '.anim.json'
        if not os.path.exists(mp): bad.append(r.get('id', f)); log(f"FAIL {r.get('id', f)}: no {os.path.basename(mp)} (re-render it with the traced Writer)"); continue
        ok, lines = run(f, mp)
        fails = [l for l in lines if l.startswith('FAIL ')]
        log(('PASS ' if ok else 'FAIL ') + f"{r.get('id', f)}: " + ('; '.join(l[5:120] for l in fails) if fails else lines[-1] if lines else ''))
        if not ok: bad.append(r.get('id', f))
    log('RESULT ' + ('PASS' if not bad else 'FAIL: ' + ', '.join(bad))); return bad


if __name__ == '__main__':   # anim_dom.py <clip.mp4> [--manifest m.json] [--audio]: anim_qa on the picture only (her voice dropped)
    a = sys.argv[1:]                                            # anim_dom.py --rows <placement.json>: every placed row (a lane gate)
    if a[0] == '--rows': sys.exit(1 if rows(a[1]) else 0)
    if a[0] == '--hf':                                          # anim_dom.py --hf <comp.html> <clip>: trace the HyperFrames comp, check its render
        ok, lines = check(a[2], trace_hf(a[1], frames_of(a[2]))); print('\n'.join(lines)); sys.exit(0 if ok else 1)
    mp = a[a.index('--manifest') + 1] if '--manifest' in a else os.path.splitext(a[0])[0] + '.anim.json'
    ok, lines = run(a[0], mp, audio='--audio' in a); print('\n'.join(lines)); sys.exit(0 if ok else 1)
