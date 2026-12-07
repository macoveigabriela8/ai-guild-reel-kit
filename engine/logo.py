#!/usr/bin/env python3
"""logo.py: the BEST high-resolution logo of any tool, for a 96 px icon tile, decided alone, $0, under ~20 s.

Her rule: «if the logo looks good and people recognize it in 1 second, yes, otherwise no»; «one logo has many versions, we always show the best one».

  python3 engine/logo.py get "<Tool>" [--domain example.com] [--repo owner/name] [--bg #ffffff] [--refresh] [--plain]
      -> one JSON line {"ok", "file", "kind", "px", "reads_1s", "why", ...}; kind = app-icon | glyph | mascot | wordmark. Exit 0 when ok, 1 when nothing passes.
      MASCOTS count as logos (the reference flanks his titles with a tool's mascot): a variant with kind "mascot" in MARKS.json (Claude Code = the Clawd crab, Grok =
      the Grok Bot sphere) wins over the plain logo whenever it passes the rule. --plain = the plain logo only.
  python3 engine/logo.py check <file.png|svg> [--bg #ffffff]     judge one file on the tile (same rule, no library, no network)
  python3 engine/logo.py sheet "<Tool>" ... --out sheet.png      contact sheet: each result on a white 96 px tile (+ x3 zoom), verdict under it
  python3 engine/logo.py scan                                    judge every brand in the library (QA of MARKS.json, no network)

ORDER (cheapest first; the first source with a passing mark ends the search):
  1. LIBRARY  assets/logos/MARKS.json: every variant of the brand (+ its main file), judged on the tile; curated `glyph_reads: false` = a lone glyph is
     NOT known (it needs its app icon). No network. A brand whose last search found nothing returns ok:false at once (pass --refresh to search again).
  2. ONLINE, in parallel, all free: Simple Icons (CC0 SVG, pinned simple-icons@16.36.0 on jsDelivr, in the brand's own colour) · the vendor's site
     (svg favicon, apple-touch-icon, web-manifest icons, conventional paths) · the vendor's App Store icon (iTunes search, matched by seller domain or
     exact app name) · for --repo: the logo files in the repo tree and README images, then the org avatar (counts only when the org IS the product).
     Every candidate is judged; the best passing one wins (colourful > flat, then the Apple-style score).
SAVED: every fetched candidate -> assets/logos/variants/<slug>/ (1024 px PNG, + the SVG when vector), the winner -> assets/logos/<slug>-1024.png,
the brand -> MARKS.json in the library's own format (name, aliases, file, source, variants[kind, colours, tone, aspect, score, score_parts ...]).

THE RULE (judge()): about square (ink aspect <= 1.75: a wide wordmark is a no-go), vector or >= 512 px, transparent or one flat background (an app
icon's own plate is fine, a photo / screenshot background is not), on the tile the mark stands out (Lab dE > 20 from the tile; colourful counts, not
only luminance) and fills >= 12 % of its box, and it survives a 64 px render. A library brand with `glyph_reads: false` (the library's default) passes
a lone glyph only in its own colours; a flat black / white glyph then needs its app icon. Never a 32 px favicon, never a screenshot crop of text.
Ported from video-editor-YT-and-IG workflows/logo_pick.py (ink, describe, _round) and logo_fetch.py (site probes, App Store, Apple score)."""
import colorsys, concurrent.futures as cf, datetime, io, json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageStat

Image.MAX_IMAGE_PIXELS = 60_000_000
ROOT = Path(__file__).resolve().parents[1]
LOGOS = ROOT / 'assets' / 'logos'; MARKS = LOGOS / 'MARKS.json'
SI_VER = '16.36.0'; SI_CDN = f'https://cdn.jsdelivr.net/npm/simple-icons@{SI_VER}'; SI_DATA = LOGOS / 'simple-icons' / f'simple-icons-{SI_VER}.json'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36'}
TILE, MARK_FRAC = 96, 0.62                       # the tile and the share of its side the mark is drawn at (logo_pick TILE_MARK)
MIN_PX, MAX_ASPECT, MIN_FILL, MIN_DE, MIN_CON, MAX_BLUR64 = 512, 1.75, 0.12, 20, 3.0, 30
BUDGET = 20.0                                    # seconds for the whole online search
T0 = time.time()
norm = lambda s: re.sub(r'[^a-z0-9]', '', str(s).lower())
slugify = lambda s: re.sub(r'-+', '-', re.sub(r'[^a-z0-9]+', '-', str(s).lower())).strip('-')
rel = lambda p: str(Path(p).resolve().relative_to(ROOT))
left = lambda: BUDGET - (time.time() - T0)


# ---------------------------------------------------------------- colour
def rgb(h):
    h = h.lstrip('#'); h = ''.join(c * 2 for c in h) if len(h) == 3 else h; return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hexc(c):
    return '#%02X%02X%02X' % tuple(int(x) for x in c[:3])


def lum(c):
    f = lambda v: (v / 255) / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True); return round((la + 0.05) / (lb + 0.05), 2)


def lab(a):
    """sRGB 0-255 (..., 3) -> CIE Lab (D65)"""
    c = np.asarray(a, float) / 255.0; c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = np.einsum('...j,ij->...i', c, np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])) / np.array([0.95047, 1.0, 1.08883])   # einsum: Accelerate's matmul warns spuriously
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


# ---------------------------------------------------------------- image helpers (ported from logo_pick.py)
def ink(im):
    """(ink colour, edge colour, ink bbox) of an RGBA mark (logo_pick.ink)"""
    im = im.convert('RGBA'); bb = im.getbbox() or (0, 0, im.width, im.height)
    s = im.crop(bb).resize((128, max(8, round(128 * (bb[3] - bb[1]) / max(1, bb[2] - bb[0])))))
    px = [p for p in s.getdata() if p[3] > 200]
    if not px: return (0, 0, 0), None, bb
    W, H = s.size; edge = [s.getpixel((x, y)) for x in range(W) for y in (0, H - 1)] + [s.getpixel((x, y)) for y in range(H) for x in (0, W - 1)]
    edge = [p for p in edge if p[3] > 200]
    med = lambda ps: tuple(sorted(p[i] for p in ps)[len(ps) // 2] for i in range(3))
    e = med(edge) if len(edge) > (W + H) else None
    body = [p for p in px if e is None or sum(abs(p[i] - e[i]) for i in range(3)) > 90] or px
    return med(body), e, bb


def describe(im):
    """kind / colours / tone / aspect (logo_pick.describe; the wordmark line is MAX_ASPECT)"""
    im = im.convert('RGBA'); c, e, bb = ink(im); w, h = bb[2] - bb[0], bb[3] - bb[1]; asp = w / max(1, h)
    corners = [im.getpixel(p)[3] for p in ((bb[0] + 2, bb[1] + 2), (bb[2] - 3, bb[1] + 2), (bb[0] + 2, bb[3] - 3), (bb[2] - 3, bb[3] - 3))]
    centre = im.getpixel((bb[0] + w // 2, bb[1] + h // 2))[3]
    kind = 'wordmark' if asp >= MAX_ASPECT else 'app-icon' if e is not None and 0.8 <= asp <= 1.25 and centre > 200 and (
        min(corners) > 200 or im.getpixel((bb[0] + w // 2, bb[1] + 3))[3] > 200) else 'glyph'
    cols = [hexc(c)] + ([hexc(e)] if e is not None and kind == 'app-icon' else [])
    return dict(kind=kind, colours=cols, tone='dark' if lum(c) < 0.18 else 'light', aspect=round(asp, 2))


def rounded(im, frac=0.225):
    """the phone's corner on a square icon (logo_pick._round), drawn 4x for a smooth edge"""
    W, H = im.size; k = 4; r = frac * min(W, H); mk = Image.new('L', (W * k, H * k), 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, W * k - 1, H * k - 1), radius=r * k, fill=255)
    out = im.copy(); out.putalpha(ImageChops.multiply(im.getchannel('A'), mk.resize(im.size, Image.LANCZOS))); return out


def apple_score(im, vector=False, src_px=None):
    """nick_logo_fetch.score on an RGBA mark: square, fills, sharp, legible64, both_tiles (max ~12)"""
    im = im.convert('RGBA'); a = im.split()[3]; bb = a.getbbox() or (0, 0, 1, 1); w, h = bb[2] - bb[0], bb[3] - bb[1]; S = max(im.size); pts = {}
    asp = w / max(1, h); pts['square'] = 3 if 0.85 <= asp <= 1.18 else 1 if 0.6 <= asp <= 1.6 else -3
    fill = max(w, h) / S; pts['fills'] = 2 if fill >= 0.9 else 1 if fill >= 0.7 else 0
    px = src_px or min(im.size); pts['sharp'] = 3 if vector else 2 if px >= 512 else 1 if px >= 256 else 0
    small = im.resize((64, 64), Image.LANCZOS).resize(im.size, Image.LANCZOS); d = ImageStat.Stat(ImageChops.difference(im.convert('RGB'), small.convert('RGB'))).mean
    pts['legible64'] = 2 if sum(d) / 3 < 14 else 1 if sum(d) / 3 < 24 else 0
    op = [0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in im.resize((64, 64)).getdata() if p[3] > 200]
    ml = sum(op) / len(op) if op else 128
    pts['both_tiles'] = 2 if ((abs(ml - 30) > 55 or len(op) > 3000) and (abs(ml - 245) > 55 or len(op) > 3000)) else 0
    return sum(pts.values()), pts


def load(data, url=''):
    """bytes -> (RGBA image, vector?, source px). SVG via rsvg-convert at 1024 on the long side."""
    head = data[:600].lstrip().lower()
    if url.split('?')[0].lower().endswith('.svg') or head.startswith(b'<svg') or (head.startswith(b'<?xml') and b'<svg' in data[:3000].lower()):
        with tempfile.TemporaryDirectory() as d:
            s, o = Path(d) / 'a.svg', Path(d) / 'a.png'; s.write_bytes(data)
            subprocess.run(['rsvg-convert', '-w', '1024', '-h', '1024', '-a', str(s), '-o', str(o)], check=True, capture_output=True, timeout=15)
            im = Image.open(o); im.load(); return im.convert('RGBA'), True, None
    im = Image.open(io.BytesIO(data))
    if getattr(im, 'format', '') == 'ICO':                      # the largest frame of a .ico
        im.size = max(im.ico.sizes()); im.load()
    return im.convert('RGBA'), False, min(im.size)


def clean(im, store=False):
    """-> (1024 square RGBA, background note, busy?). One flat white background is made transparent (flood from the border), one flat colour is an
    app icon's plate (rounded), a busy opaque background (photo, screenshot) is flagged; the mark is cropped to its ink and centred."""
    im = im.convert('RGBA'); W, H = im.size; note = 'transparent'; busy = False; plate = False
    corners = [im.getpixel(p)[3] for p in ((1, 1), (W - 2, 1), (1, H - 2), (W - 2, H - 2))]
    if min(corners) > 200:
        s = im.convert('RGB').resize((min(W, 256), min(H, 256))); a = np.asarray(s, float)
        border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]); sd = border.std(0).max(); med = np.median(border, 0)
        if sd < 14 and med.min() > 232:                          # one flat white (or near-white) background -> transparent
            rgbim = im.convert('RGB'); sentinel = (1, 254, 3)
            for xy in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1), (W // 2, 0), (W // 2, H - 1), (0, H // 2), (W - 1, H // 2)):
                if min(rgbim.getpixel(xy)) > 225: ImageDraw.floodfill(rgbim, xy, sentinel, thresh=28)
            m = np.all(np.asarray(rgbim) == sentinel, -1); al = np.asarray(im.getchannel('A')).copy(); al[m] = 0
            im.putalpha(Image.fromarray(al)); note = 'flat white background removed'
        elif sd < 14:
            note = f'flat {hexc(med)} plate'; plate = True
        elif store:
            note = 'store app icon'; plate = True
        else:
            busy = True; note = 'busy opaque background (photo or screenshot)'
    al = np.asarray(im.getchannel('A')); ys, xs = np.nonzero(al > 16)
    if not len(xs): return None, 'empty', True
    im = im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)); w, h = im.size
    sq = Image.new('RGBA', (max(w, h),) * 2, (0, 0, 0, 0)); sq.paste(im, ((sq.width - w) // 2, (sq.height - h) // 2))
    sq = sq.resize((1024, 1024), Image.LANCZOS)
    if plate and 0.9 <= w / h <= 1.1 and min(sq.getpixel(p)[3] for p in ((3, 3), (1020, 3), (3, 1020), (1020, 1020))) > 200:
        sq = rounded(sq)
    return sq, note, busy


def on_tile(im, bg, size=TILE, frac=MARK_FRAC, k=4):
    """the mark drawn on a flat tile at frac of its side: (RGB tile, mark box in tile px)"""
    S = size * k; mk = im.crop(im.getbbox() or (0, 0, *im.size)); s = frac * S / max(mk.size)
    mk = mk.resize((max(1, round(mk.width * s)), max(1, round(mk.height * s))), Image.LANCZOS)
    big = Image.new('RGBA', (S, S), tuple(bg) + (255,)); off = ((S - mk.width) // 2, (S - mk.height) // 2); big.alpha_composite(mk, off)
    box = (off[0] // k, off[1] // k, -(-(off[0] + mk.width) // k), -(-(off[1] + mk.height) // k))
    return big.resize((size, size), Image.LANCZOS).convert('RGB'), box


def plate_of(im):
    """an app icon's plate = its most common opaque colour (logo_pick.plate_of: iOS icons carry a thin rim, so the edge pixel is not the plate)"""
    from collections import Counter
    s = im.convert('RGBA'); s.thumbnail((96, 96))
    q = Counter((p[0] // 16 * 16 + 8, p[1] // 16 * 16 + 8, p[2] // 16 * 16 + 8) for p in s.getdata() if p[3] > 200)
    return q.most_common(1)[0][0] if q else (0, 0, 0)


def deplate(c, bg):
    """an app icon whose own plate is (almost) the tile colour draws a faint box inside the tile (the Codex fix in the library README, done by hand
    there): keep only its glyph, i.e. the pixels that differ from the plate, inside the plate minus its rim. None when the plate differs from the tile."""
    a = np.asarray(c, float); op = a[..., 3] > 200
    if op.mean() < 0.45: return None
    plate = np.array(plate_of(c), float); lb = lab(np.array(bg, float))
    if np.linalg.norm(lab(plate) - lb) >= 12: return None
    W = c.width; ring = np.concatenate([a[int(W * f), int(W * .25):int(W * .75), :3] for f in (.07, .93)] + [a[int(W * .25):int(W * .75), int(W * f), :3] for f in (.07, .93)])
    if (np.linalg.norm(lab(ring) - lab(plate), axis=-1) < 12).mean() < 0.85: return None    # the plate must ring the icon: Grok Bot's white sphere is its most common colour, not its plate
    k = int(W * 0.05); inner = Image.new('L', c.size, 0)
    ImageDraw.Draw(inner).rounded_rectangle((k, k, W - 1 - k, W - 1 - k), radius=0.2 * (W - 2 * k), fill=255)
    dE = np.linalg.norm(lab(a[..., :3]) - lab(plate), axis=-1)
    al = np.clip((dE - 8) / 22, 0, 1) * (np.asarray(inner, float) / 255) * a[..., 3]
    out = c.copy(); out.putalpha(Image.fromarray(al.astype('uint8')))
    bb = Image.fromarray((al > 16).astype('uint8') * 255).getbbox()
    if not bb: return None
    out = out.crop(bb); w, h = out.size; sq = Image.new('RGBA', (max(w, h),) * 2, (0, 0, 0, 0)); sq.paste(out, ((sq.width - w) // 2, (sq.height - h) // 2))
    return sq.resize((1024, 1024), Image.LANCZOS)


# ---------------------------------------------------------------- the rule
def judge(im, bg=(255, 255, 255), vector=False, src_px=None, busy=False, kind=None, glyph_reads=None, not_brand=None):
    """one candidate on the tile -> dict(reads_1s, why, kind, aspect, fill, contrast, colourful, blur64, score, score_parts, colours, tone)"""
    d = describe(im); kind = kind or d['kind']; why = []; ok = True
    if kind in ('wordmark', 'lockup', 'sheet') or d['aspect'] > MAX_ASPECT:
        ok = False; why.append(f'wide {kind if kind in ("wordmark", "lockup", "sheet") else "mark"} (aspect {d["aspect"]}): no-go for an icon tile')
    elif d['aspect'] < 1 / MAX_ASPECT:
        ok = False; why.append(f'tall mark (aspect {d["aspect"]}): no-go for an icon tile')
    if not vector and (src_px or 0) < MIN_PX:
        ok = False; why.append(f'only {src_px} px (< {MIN_PX}, not vector)')
    if busy:
        ok = False; why.append('busy background: not a clean mark')
    t, (x0, y0, x1, y1) = on_tile(im, bg); reg = np.asarray(t, float)[y0:y1, x0:x1]
    dE = np.linalg.norm(lab(reg) - lab(np.array(bg, float)), axis=-1); stand = dE > MIN_DE; fill = float(stand.mean()) if stand.size else 0.0
    px = reg[stand]
    if len(px):
        con = contrast(np.median(px, 0), bg); mx = px.max(1); sat = np.where(mx > 0, (mx - px.min(1)) / np.maximum(mx, 1), 0)
        colourful = bool(((sat > 0.35) & (mx > 70)).mean() >= 0.2 and dE[stand].mean() >= 35)
    else:
        con, colourful = 1.0, False
    if fill < MIN_FILL:
        ok = False; why.append(f'fills {fill:.0%} of its box on the tile (< {MIN_FILL:.0%}): invisible or too thin')
    elif con < MIN_CON and not colourful:
        ok = False; why.append(f'contrast {con}:1 on the tile and not colourful')
    big, _ = on_tile(im, bg, 256, MARK_FRAC, 2); small, _ = on_tile(im, bg, 64, MARK_FRAC, 2)
    blur = float(np.abs(np.asarray(big, float) - np.asarray(small.resize((256, 256), Image.LANCZOS), float)).mean() * (256 * 256) / max(1, (x1 - x0) * (y1 - y0) * (256 / TILE) ** 2))
    if blur > MAX_BLUR64:
        ok = False; why.append(f'fine detail lost at 64 px (blur {blur:.0f} > {MAX_BLUR64})')
    if ok and kind == 'glyph' and glyph_reads is False and not colourful:   # glyph_reads false is the library's default, not a curated no: the brand's own colours carry a glyph
        ok = False; why.append('a flat mono glyph not marked known (MARKS glyph_reads: false; set it true if people know it in 1 s): needs its app icon or colour mark')
    if ok and not_brand:
        ok = False; why.append(not_brand)
    sc, parts = apple_score(im, vector, src_px)
    if ok: why.append(f'{kind}, aspect {d["aspect"]}, fills {fill:.0%}, ' + ('colourful' if colourful else f'contrast {con}:1') + f', {"vector" if vector else f"{src_px} px"}')
    return dict(reads_1s=ok, why='; '.join(why), kind=kind, plated=d['kind'] == 'app-icon', aspect=d['aspect'], fill=round(fill, 3), contrast=con, colourful=colourful, blur64=round(blur, 1),
                score=sc, score_parts=parts, colours=d['colours'], tone=d['tone'])


def rank(j):
    return (j['reads_1s'], not j.get('faint_plate'), j['kind'] == 'mascot', not (j['kind'] == 'mascot' and j.get('plated')), j['colourful'], j.get('tier_bonus', 0), j['score'], j['fill'])
    # (a bare mascot beats the same character on its plate: the tile is already the box)


# ---------------------------------------------------------------- library
def marks():
    return json.loads(MARKS.read_text()) if MARKS.exists() else {}


def save_brand(slug, entry):
    """re-read, merge, atomic write (another session may read MARKS.json meanwhile)"""
    M = marks(); old = M.get(slug, {})
    if old:
        seen = {v.get('file') for v in entry.get('variants', [])}
        entry['variants'] = [v for v in old.get('variants', []) if v.get('file') not in seen] + entry.get('variants', [])
        entry['aliases'] = sorted(set(old.get('aliases', [])) | set(entry.get('aliases', [])))
        entry = {**old, **entry}
    M[slug] = entry; tmp = MARKS.with_suffix('.json.tmp'); tmp.write_text(json.dumps(M, indent=1, ensure_ascii=False)); os.replace(tmp, MARKS)


def find(M, name, domain=None, repo=None):
    n = norm(name)
    for slug, m in M.items():
        if n in {norm(slug), norm(m.get('name', ''))} | {norm(a) for a in m.get('aliases', [])}: return slug, m
    for slug, m in M.items():
        if (repo and str(m.get('repo', '')).lower() == repo.lower()) or (domain and m.get('domain') == domain): return slug, m
    return None, None


def lib_variants(m):
    vs = [dict(v) for v in m.get('variants', []) if v.get('file') and (ROOT / v['file']).exists()]
    if m.get('file') and (ROOT / m['file']).exists() and m['file'] not in {v['file'] for v in vs}:
        vs.insert(0, dict(file=m['file'], source=m.get('source'), main=True))
    return vs


def from_library(m, bg, plain=False):
    out = []
    for v in lib_variants(m):
        if v.get('kind') == 'sheet' or (plain and v.get('kind') == 'mascot'): continue
        f = ROOT / v['file']
        try:
            if v.get('svg') and (ROOT / v['svg']).exists():
                im, vec, spx = load((ROOT / v['svg']).read_bytes(), v['svg'])
            else:
                im, vec, spx = load(f.read_bytes(), f.name)
            if 'src_px' in v: vec, spx = bool(v.get('vector')), v['src_px']          # a fetched variant was saved at 1024 px: judge the size it came in at
            c, note, busy = clean(im, store='mzstatic' in str(v.get('source', '')))
            if c is None: continue
            kind = v.get('kind') if v.get('kind') in ('wordmark', 'lockup', 'mascot') else None
            j = judge(c, bg, vec, spx, busy, kind, m.get('glyph_reads'), not_brand=v.get('not_brand'))
            j.update(file=str(f), variant=v, tier_bonus=1 if v.get('main') else 0); out.append(j)
            g = deplate(c, bg) if j['kind'] == 'app-icon' and j['reads_1s'] and not v.get('derived_from') else None
            if g is not None:                                    # the app icon's glyph is what people know from their phone: it reads (glyph_reads not needed)
                j['faint_plate'] = True; jg = judge(g, bg, vec, spx, False, 'glyph', None)
                jg.update(file=None, image=g, variant=dict(derived_from=v['file'], source=v.get('source')), tier_bonus=j['tier_bonus']); out.append(jg)
        except Exception as e:
            out.append(dict(reads_1s=False, colourful=False, score=-9, fill=0, why=f'unreadable: {e}', file=str(f), kind=v.get('kind'), variant=v))
    return sorted(out, key=rank, reverse=True)


# ---------------------------------------------------------------- online sources
def http(url, timeout=8, accept=None, limit=8_000_000):
    h = dict(UA); h.update({'Accept': accept} if accept else {})
    tok = os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN')
    if tok and url.startswith('https://api.github.com/'): h['Authorization'] = f'Bearer {tok}'
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=max(1.5, min(timeout, left()))) as r:
        return r.read(limit)


def jget(url, **k):
    return json.loads(http(url, **k).decode('utf8', 'ignore'))


def simple_icons(name, slug):
    """[(url, svg bytes, label, meta)]: the brand's Simple Icons glyph in its own colour (+ black when the colour is too pale for the tile)"""
    if SI_DATA.exists():
        data = json.loads(SI_DATA.read_text())
    else:
        raw = http(f'{SI_CDN}/data/simple-icons.json', timeout=10); SI_DATA.parent.mkdir(parents=True, exist_ok=True); SI_DATA.write_bytes(raw); data = json.loads(raw)
    data = data.get('icons', data) if isinstance(data, dict) else data
    n = norm(name); hit = None
    for e in data:
        names = {norm(e['title']), norm(e.get('slug', ''))} | {norm(a) for a in (e.get('aliases', {}) or {}).get('aka', [])}
        if n in names: hit = e; break
    if not hit: return [], None
    s = hit.get('slug') or si_slug(hit['title']); url = f'{SI_CDN}/icons/{s}.svg'; svg = http(url, timeout=6).decode('utf8')
    hx = '#' + hit['hex']; out = [(url, re.sub(r'<svg ', f'<svg fill="{hx}" ', svg, 1).encode(), 'si-color', dict(brand_hex=hx, licence='CC0-1.0 (Simple Icons data); the mark is a trademark of its owner'))]
    if contrast(rgb(hx), (255, 255, 255)) < 3: out.append((url, re.sub(r'<svg ', '<svg fill="#000000" ', svg, 1).encode(), 'si-black', dict(brand_hex=hx, licence=out[0][3]['licence'])))
    host = urllib.parse.urlparse(hit.get('source', '')).hostname or ''
    dom = host.removeprefix('www.') if n[:4] in norm(host) and not re.search(r'wikipedia|wikimedia|github|simpleicons|brandfetch|figma', host) else None
    return out, dom


def si_slug(t):
    t = t.lower().replace('+', 'plus').replace('.', 'dot').replace('&', 'and').replace('đ', 'd').replace('ħ', 'h').replace('ı', 'i').replace('ĸ', 'k').replace('ŀ', 'l').replace('ł', 'l').replace('ß', 'ss').replace('ŧ', 't')
    import unicodedata; t = unicodedata.normalize('NFD', t); return re.sub(r'[^a-z0-9]', '', t)


def site_urls(domain):
    """icon URLs the vendor's own site declares (nick_logo_fetch.candidates + manifest_icons + guess_icons, mask-icon added); a 16-48 px favicon is dropped by the judge"""
    out = []
    for base in (f'https://{domain}', f'https://www.{domain}'):
        try:
            html = http(base + '/', timeout=6, limit=1_500_000).decode('utf8', 'ignore')
        except Exception:
            continue
        for m in re.finditer(r'<link[^>]+>', html, re.I):
            tag = m.group(0)
            if not re.search(r'rel=["\'][^"\']*(icon|apple-touch|mask-icon)[^"\']*["\']', tag, re.I): continue
            h = re.search(r'href=["\']([^"\']+)["\']', tag)
            if not h: continue
            u = urllib.parse.urljoin(base + '/', h.group(1).replace('&amp;', '&')); sz = max([int(x) for x in re.findall(r'(\d+)x\d+', tag)] or [0])
            out.append((0 if u.split('?')[0].endswith('.svg') else 1 if 'apple-touch' in tag else 2, -sz, u))
        mf = re.search(r'<link[^>]+rel=["\']manifest["\'][^>]*href=["\']([^"\']+)', html, re.I) or re.search(r'<link[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\']manifest', html, re.I)
        for mu in [urllib.parse.urljoin(base + '/', mf.group(1))] if mf else [base + '/site.webmanifest']:
            try:
                for ic in jget(mu, timeout=2.5).get('icons', []):
                    px = max([int(x) for x in re.findall(r'\d+', str(ic.get('sizes', '')))] or [0])
                    if ic.get('src'): out.append((1, -px, urllib.parse.urljoin(mu, ic['src'])))
                break
            except Exception:
                continue
        out += [(3, 0, base + p) for p in ('/apple-touch-icon.png', '/favicon.svg', '/icon.svg')]
        break
    seen, res = set(), []
    for _, _, u in sorted(out):
        if u not in seen: seen.add(u); res.append(u)
    return res[:8]


def appstore_urls(name, domain):
    """the vendor's iOS app icon (1024 px master): seller site on the domain, or the app's name IS the tool's name (nick_logo_fetch.appstore_icons)"""
    res = jget('https://itunes.apple.com/search?entity=software&limit=10&country=us&term=' + urllib.parse.quote(name), timeout=6).get('results', [])
    n = norm(name); out = []
    for r in res:
        site = (r.get('sellerUrl') or '').lower(); title = norm(re.split(r'[:\-–|]', r.get('trackName') or '')[0])
        sc = (2 if domain and domain.lower() in site else 0) + (1 if title == n else 0)
        art = r.get('artworkUrl512') or r.get('artworkUrl100') or ''
        if art and (sc >= 2 or (sc == 1 and not domain)):
            out.append((sc, re.sub(r'/\d+x\d+bb\.(jpg|png|webp)$', '/1024x1024bb.png', art), r.get('trackViewUrl'), r.get('sellerName')))
    return [o[1:] for o in sorted(out, reverse=True)[:1]]


LOGOWORD = re.compile(r'logo(?!ut)|favicon|apple-touch|app-?icon|brand-?mark|mascot')
ICONSET = re.compile(r'/(providers?|integrations?|partners?|brands?|connectors?|plugins?|sponsors?|customers?|logos)/', re.I)
BADGE = re.compile(r'shields\.io|badge|/actions/|star-history|contrib\.rocks|codecov|travis|circleci|deepwiki|trendshift|producthunt|vercel\.com/button|ko-fi|buymeacoffee|readme-typing|visitor|hits\.|\.gif(\?|$)', re.I)


def github_urls(repo):
    """[(url, label, meta)]: logo files in the repo tree, README images, then the org avatar; + the repo's homepage (a vendor domain)"""
    owner, name = repo.split('/', 1); n = norm(name); cands = []; branch = 'HEAD'
    api = lambda path, t: jget(f'https://api.github.com/repos/{repo}{path}', timeout=t, accept='application/vnd.github+json')
    with cf.ThreadPoolExecutor(3) as gx:                         # the three API calls at once (the tree alone is ~5 s on a big repo)
        f_info, f_tree, f_rd = gx.submit(api, '', 6), gx.submit(api, '/git/trees/HEAD?recursive=1', 9), gx.submit(api, '/readme', 6)
    res = lambda f: f.result() if not f.exception() else {}
    homepage = res(f_info).get('homepage') or None
    raw = lambda p: f'https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(p)}'
    try:
        tree = res(f_tree).get('tree', [])
        imgs = [t['path'] for t in tree if t.get('type') == 'blob' and re.search(r'\.(svg|png|webp|jpe?g|ico)$', t.get('path', ''), re.I)]
        per_dir = __import__('collections').Counter(p.rsplit('/', 1)[0] if '/' in p else '' for p in imgs)
        sc = []
        for p in imgs:
            b = p.rsplit('/', 1)[-1].lower(); stem = re.sub(r'\.\w+$', '', b); d = p.rsplit('/', 1)[0] if '/' in p else ''
            if re.search(r'node_modules|vendor/|third_party|/test|fixtures|screenshots?/', p, re.I): continue
            own = bool(LOGOWORD.search(stem))
            if not (own or norm(stem).startswith(n) or stem in ('icon', 'icon-512', 'icon512', 'mark')): continue
            if (ICONSET.search('/' + d + '/') or per_dir[d] >= 6) and not (own and (n in norm(stem) or not ICONSET.search('/' + d + '/'))):
                continue                                         # a folder of other brands' icons (model providers, partners, a 20-icon set): not the product's own mark
            s = (3 if n in norm(stem) else 0) + (2 if 'logo' in stem else 0) + (2 if b.endswith('.svg') else 0) + (1 if re.search(r'icon|favicon|apple-touch|512|1024', stem) else 0) - p.count('/') * 0.3 - (2 if re.search(r'dark|white|text|wordmark|banner|full|poster', stem) else 0)
            sc.append((s, p))
        cands += [(raw(p), 'gh-mascot' if 'mascot' in p.rsplit('/', 1)[-1].lower() else 'gh-tree', dict(path=p, kind='mascot') if 'mascot' in p.rsplit('/', 1)[-1].lower() else dict(path=p))
                  for _, p in sorted(sc, reverse=True)[:6]]
    except Exception:
        pass
    try:
        rd = res(f_rd); md = __import__('base64').b64decode(rd['content']).decode('utf8', 'ignore')
        base = rd['path'].rsplit('/', 1)[0] + '/' if '/' in rd['path'] else ''
        imgs = re.findall(r'!\[[^\]]*\]\(\s*<?([^)\s>]+)', md) + re.findall(r'<img[^>]+src=["\']([^"\']+)', md, re.I) + re.findall(r'srcset=["\']([^"\'\s]+)', md, re.I)
        seen = set()
        for i, u in enumerate(imgs[:30]):
            if BADGE.search(u) or ICONSET.search(u) or u in seen: continue
            seen.add(u); bn = u.split('?')[0].rsplit('/', 1)[-1].lower()
            if not (LOGOWORD.search(bn) or n in norm(bn) or (not seen - {u} and not re.search(r'/icons?/', u))): continue   # the product's own file, or the README's first picture
            full = u if u.startswith('http') else raw(os.path.normpath(base + u.lstrip('./')) if not u.startswith('/') else u.lstrip('/'))
            full = re.sub(r'github\.com/([^/]+/[^/]+)/(blob|raw)/', r'raw.githubusercontent.com/\1/', full)
            cands.append((full, 'gh-readme', dict(readme_order=i)))
            if len([c for c in cands if c[1] == 'gh-readme']) >= 4: break
    except Exception:
        pass
    cands.append((f'https://github.com/{owner}.png?size=512', 'gh-avatar', dict(org=owner, not_brand=None if norm(owner) in (n, n[:len(norm(owner))]) or n in norm(owner) else
                                                                           f'the org avatar is {owner}\'s mark, not {name}\'s own')))
    dom = None
    if homepage:
        h = urllib.parse.urlparse(homepage if '://' in homepage else 'https://' + homepage).hostname or ''
        dom = h.removeprefix('www.') if h and 'github' not in h else None
    return cands, dom


def drain(futs, until, notes):
    """(key, result) of every future done before `until` s into the run; the rest are noted and left behind (never blocks past the budget)"""
    try:
        for f in cf.as_completed(futs, timeout=max(0.5, until - (time.time() - T0))):
            try:
                yield futs[f], f.result()
            except Exception as e:
                notes.append(f'{futs[f] if isinstance(futs[f], str) else futs[f][1]}: {type(e).__name__}')
    except cf.TimeoutError:
        notes += [f'{k if isinstance(k, str) else k[1]}: over time budget' for f, k in futs.items() if not f.done()]


def go_online(name, slug, domain, repo, bg):
    """all free sources in parallel -> judged candidates (each with its image). Phases end at 10 s (discovery), 14.5 s (a learnt domain), BUDGET-1.5 s (downloads)."""
    jobs, found, notes = [], [], []
    store = lambda r: [(u, 'store-app-icon', dict(tier='appstore', page=p, licence=f'App Store icon of «{name}» by {s}; trademark of its owner')) for u, p, s in r]
    ex = cf.ThreadPoolExecutor(10)
    fut = {ex.submit(simple_icons, name, slug): 'simple-icons'}
    if repo: fut[ex.submit(github_urls, repo)] = 'github'
    if domain: fut[ex.submit(site_urls, domain)] = 'site'
    fut[ex.submit(appstore_urls, name, domain)] = 'appstore'
    extra_dom = None
    for src, r in drain(fut, 10, notes):
        if src == 'simple-icons':
            items, d = r; extra_dom = extra_dom or d
            found += [(u, data, lab_, dict(meta, tier='simple-icons')) for u, data, lab_, meta in items]
        elif src == 'github':
            items, d = r; extra_dom = extra_dom or d; jobs += [(u, lab_, dict(meta, tier='github')) for u, lab_, meta in items]
        elif src == 'site':
            jobs += [(u, f'site-{i}', dict(tier='site')) for i, u in enumerate(r)]
        elif src == 'appstore':
            jobs += store(r)
    dom2 = None if domain else extra_dom
    if dom2:                                                     # a domain learnt from the repo homepage or Simple Icons: its site + its App Store seller
        notes.append(f'domain {dom2} (learnt)'); later = {ex.submit(site_urls, dom2): 'site', ex.submit(appstore_urls, name, dom2): 'appstore'}
        for src, r in drain(later, 14.5, notes):
            have = {j[0] for j in jobs}
            jobs += [j for j in ([(u, f'site-{i}', dict(tier='site')) for i, u in enumerate(r)] if src == 'site' else store(r)) if j[0] not in have]
    dl = {ex.submit(http, u, 8): (u, lab_, meta) for u, lab_, meta in jobs}
    for (u, lab_, meta), data in drain(dl, BUDGET - 1.5, notes):
        found.append((u, data, lab_, meta))
    ex.shutdown(wait=False, cancel_futures=True)
    out = []
    for u, data, lab_, meta in found:
        try:
            im, vec, spx = load(data, u)
            if not vec and spx < 64: notes.append(f'{lab_}: {spx} px favicon skipped'); continue
            c, note, busy = clean(im, store=meta['tier'] == 'appstore')
            if c is None: continue
            j = judge(c, bg, vec, spx, busy, meta.get('kind'), None, meta.get('not_brand'))
            j.update(url=u, label=lab_, meta=meta, image=c, vector=vec, src_px=spx, raw=data if vec else None, bgnote=note,
                     tier_bonus={'appstore': 2, 'site': 1}.get(meta['tier'], 0))
            out.append(j)
            g = deplate(c, bg) if j['kind'] == 'app-icon' and j['reads_1s'] else None
            if g is not None:
                j['faint_plate'] = True; jg = judge(g, bg, vec, spx, False, 'glyph', None, meta.get('not_brand'))
                jg.update(url=u, label=lab_ + '-glyph', meta=meta, image=g, vector=vec, src_px=spx, raw=None, bgnote='plate removed', tier_bonus=j['tier_bonus']); out.append(jg)
        except Exception as e:
            notes.append(f'{lab_}: unreadable ({type(e).__name__})')
    return sorted(out, key=rank, reverse=True), notes


# ---------------------------------------------------------------- get
def result(ok, file=None, kind=None, reads=False, why='', **extra):
    px = list(Image.open(file).size) if file and Path(file).exists() and not str(file).endswith('.svg') else None
    return dict(ok=ok, file=str(Path(file).resolve()) if file else None, kind=kind, px=px, reads_1s=reads, why=why, **extra, secs=round(time.time() - T0, 1))


def get(name, domain=None, repo=None, bg='#ffffff', refresh=False, plain=False):
    global T0; T0 = time.time()                                  # each tool gets its own budget (a sheet runs several)
    bgc = rgb(bg); M = marks(); slug, m = find(M, name, domain, repo); tried = []
    if m:
        lib = from_library(m, bgc, plain)
        if lib and lib[0]['reads_1s']:
            b = lib[0]
            if b.get('file') is None:                            # a glyph derived from a faint-plate app icon: saved once as a variant
                src = b['variant']['derived_from']; dst = LOGOS / 'variants' / slug / (Path(src).stem + '-glyph.png'); dst.parent.mkdir(parents=True, exist_ok=True)
                b['image'].save(dst); b['file'] = str(dst)
                save_brand(slug, dict(name=m.get('name', name), aliases=[], variants=[dict(file=rel(dst), kind='glyph', variant=dst.stem, derived_from=src,
                           source=b['variant'].get('source'), fetched=datetime.date.today().isoformat(), colours=b['colours'], tone=b['tone'], aspect=b['aspect'],
                           score=b['score'], score_parts=b['score_parts'], reads_1s=True, best_on=['white'], why=f'the glyph of {Path(src).name}: its plate draws a faint box on the tile')]))
            return result(True, b['file'], b['kind'], True, 'library: ' + b['why'], brand=m.get('name', name), slug=slug, source='library',
                          others=[dict(file=rel(j['file']) if j.get('file') else 'glyph of ' + j['variant']['derived_from'], reads_1s=j['reads_1s'], why=j['why']) for j in lib[1:4]])
        tried = [f'library {Path(j["file"]).name}: {j["why"]}' for j in lib[:4]]
        s = m.get('search') or {}
        if s.get('result') == 'none passes' and not refresh and s.get('bg', '#ffffff').lower() == bg.lower() and s.get('plain', False) == plain:
            wm = ROOT / m['wordmark'] if m.get('wordmark') else None
            return result(False, wm or (lib[0]['file'] if lib else None), 'wordmark' if wm else lib[0]['kind'] if lib else None, False,
                          f'searched {s.get("date")}: no source gave a mark that reads in 1 s ({s.get("why", "")}); pass --refresh to search again', brand=m.get('name'), slug=slug, source='library')
    slug = slug or slugify(name); domain = domain or (m or {}).get('domain'); repo = repo or (m or {}).get('repo')
    cands, notes = go_online(name, slug, domain, repo, bgc)
    if plain: cands = [j for j in cands if j['kind'] != 'mascot']
    vdir = LOGOS / 'variants' / slug; vdir.mkdir(parents=True, exist_ok=True); today = datetime.date.today().isoformat(); variants = []
    for j in cands:                                              # every candidate is kept: the next reel never searches again
        base = j['label']; k = 0
        while (vdir / f'{base}{"-" + str(k) if k else ""}.png').exists() and not any(v['file'].endswith(f'{base}{"-" + str(k) if k else ""}.png') and False for v in variants): k += 1
        stem = f'{base}{"-" + str(k) if k else ""}'; dst = vdir / f'{stem}.png'; j['image'].save(dst); j['file'] = str(dst)
        v = dict(file=rel(dst), kind=j['kind'], variant=stem, source=j['url'], fetched=today, colours=j['colours'], tone=j['tone'], aspect=j['aspect'],
                 score=j['score'], score_parts=j['score_parts'], reads_1s=j['reads_1s'], why=j['why'], tier=j['meta']['tier'],
                 licence=j['meta'].get('licence', 'official mark, trademark of its owner'), best_on=['white'] if j['reads_1s'] and bg.lower() in ('#fff', '#ffffff') else [],
                 src_px=j['src_px'], vector=j['vector'])
        if j['raw']: (vdir / f'{stem}.svg').write_bytes(j['raw']); v['svg'] = rel(vdir / f'{stem}.svg')
        for key in ('page', 'brand_hex', 'org', 'path', 'not_brand'):
            if j['meta'].get(key): v[key] = j['meta'][key]
        variants.append(v)
    best = cands[0] if cands else None; entry = dict(name=(m or {}).get('name', name), aliases=[name], variants=variants, official=True)
    if domain: entry['domain'] = domain
    if repo: entry['repo'] = repo
    if best and best['reads_1s']:
        main = LOGOS / f'{slug}-1024.png'
        if (m or {}).get('file') and (ROOT / m['file']).exists() and m['file'] != rel(main):
            entry['file_previous'] = m['file']
        best['image'].save(main); entry.update(file=rel(main), source=best['url'], fetched=today, px=[1024, 1024], score=best['score'], score_parts=best['score_parts'],
                                               search=dict(date=today, result='found', from_=best['meta']['tier'], bg=bg))
        save_brand(slug, entry)
        return result(True, main, best['kind'], True, f'{best["meta"]["tier"]}: {best["why"]}', brand=entry['name'], slug=slug, source=best['url'],
                      variant=rel(best['file']), others=[dict(file=rel(j['file']), reads_1s=j['reads_1s'], why=j['why']) for j in cands[1:5]], notes=notes)
    why = '; '.join(tried + [f'{j["label"]}: {j["why"]}' for j in cands[:5]]) or 'no source returned a usable image'
    wm = sorted([j for j in cands if j['kind'] == 'wordmark' and 'not_brand' not in j['meta'] and (j['vector'] or (j['src_px'] or 0) >= 150)],
                key=lambda j: (bool(LOGOWORD.search(j['url'].split('?')[0].rsplit('/', 1)[-1].lower())), j['vector'], j['src_px'] or 9999, j['score']), reverse=True)
    if wm: best = wm[0]                                          # no icon: the record points at the brand's sharpest wordmark (a name card can still use it)
    if variants or m:
        if not (m or {}).get('file'): entry['file'] = rel(best['file']) if best else None
        if wm: entry['wordmark'] = rel(wm[0]['file'])
        entry['search'] = dict(date=today, result='none passes', bg=bg, plain=plain, why=why[:400], notes=notes[:8])
        if entry.get('file'): save_brand(slug, entry)
    return result(False, best['file'] if best else None, best['kind'] if best else None, False, 'NOTHING PASSES: ' + why, brand=entry['name'], slug=slug, notes=notes)


# ---------------------------------------------------------------- check / scan / sheet
def check(path, bg='#ffffff'):
    p = Path(path); im, vec, spx = load(p.read_bytes(), p.name); c, note, busy = clean(im); j = judge(c, rgb(bg), vec, spx, busy)
    return result(j['reads_1s'], p, j['kind'], j['reads_1s'], j['why'], fill=j['fill'], contrast=j['contrast'], colourful=j['colourful'], blur64=j['blur64'],
                  aspect=j['aspect'], score=j['score'], background=note)


def scan(bg='#ffffff'):
    M = marks(); bad = []
    for slug, m in sorted(M.items()):
        lib = from_library(m, rgb(bg)); b = lib[0] if lib else None
        fn = (Path(b['file']).name if b.get('file') else 'glyph of ' + Path(b['variant']['derived_from']).name) if b else '-'
        line = f'{"PASS" if b and b["reads_1s"] else "FAIL":4}  {slug:22} {fn:38} {b["why"] if b else "no file"}'
        print(line[:220]); bad += [] if b and b['reads_1s'] else [slug]
    print(f'\n{len(M) - len(bad)}/{len(M)} brands have a variant that reads on a {bg} 96 px tile; fail: {", ".join(bad)}')


def sheet(names, out, bg='#ffffff', opts=None):
    from PIL import ImageFont
    rows = []
    for n in names:
        nm, _, flag = n.partition('@')                           # "Grok@plain" = the plain logo, never the mascot
        r = get(nm, bg=bg, plain=flag == 'plain') if not n.startswith('file:') else check(n[5:], bg); rows.append((n.removeprefix('file:').rsplit('/', 1)[-1], r))
        print(json.dumps(r, ensure_ascii=False))
    W = 330; S = Image.new('RGB', (W * len(rows), 470), (236, 236, 240)); d = ImageDraw.Draw(S)
    try:
        fnt = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 15); big = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 20)
    except Exception:
        fnt = big = ImageFont.load_default()
    for i, (n, r) in enumerate(rows):
        x = i * W
        if r.get('file') and Path(r['file']).exists():
            im, _, _ = load(Path(r['file']).read_bytes(), r['file']); c, _, _ = clean(im)
            t, _ = on_tile(c, rgb(bg)); tm = Image.new('L', (TILE, TILE), 0); ImageDraw.Draw(tm).rounded_rectangle((0, 0, TILE - 1, TILE - 1), radius=21, fill=255)
            S.paste(t, (x + 20, 30), tm); z = t.resize((TILE * 2, TILE * 2), Image.NEAREST); zm = tm.resize(z.size); S.paste(z, (x + 125, 30), zm)
        d.text((x + 20, 245), n, fill=(20, 20, 30), font=big); d.text((x + 20, 275), ('PASS' if r['ok'] else 'FAIL') + f'  {r.get("kind")}  {r.get("px")}', fill=(20, 130, 60) if r['ok'] else (200, 40, 40), font=big)
        words, line, y = (r.get('why') or '').split(), '', 305
        for w_ in words:
            if d.textlength(line + ' ' + w_, font=fnt) > W - 30: d.text((x + 20, y), line, fill=(60, 60, 70), font=fnt); line, y = w_, y + 19
            else: line = (line + ' ' + w_).strip()
            if y > 440: break
        if y <= 440: d.text((x + 20, y), line, fill=(60, 60, 70), font=fnt)
    Path(out).parent.mkdir(parents=True, exist_ok=True); S.save(out); return out


if __name__ == '__main__':
    a = sys.argv[1:]; opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    if not a or a[0] in ('-h', '--help'): sys.exit(__doc__)
    if a[0] == 'get' and len(a) > 1:
        r = get(a[1], opt('--domain'), opt('--repo'), opt('--bg', '#ffffff'), '--refresh' in a, '--plain' in a); print(json.dumps(r, ensure_ascii=False), flush=True); os._exit(0 if r['ok'] else 1)   # never wait for a straggling download thread
    elif a[0] == 'check' and len(a) > 1:
        r = check(a[1], opt('--bg', '#ffffff')); print(json.dumps(r, ensure_ascii=False)); sys.exit(0 if r['ok'] else 1)
    elif a[0] == 'scan': scan(opt('--bg', '#ffffff'))
    elif a[0] == 'sheet':
        names = [x for i, x in enumerate(a[1:], 1) if not x.startswith('--') and a[i - 1] not in ('--out', '--bg')]
        print(sheet(names, opt('--out', str(ROOT / 'skill/reports/logo-sheet.png')), opt('--bg', '#ffffff')))
    else: sys.exit(__doc__)
