# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "pyobjc-framework-Vision; sys_platform == 'darwin'", "pyobjc-framework-Quartz; sys_platform == 'darwin'"]
# ///
"""qa_effects.py <still.png> <box> "<words>" [--frame x,y,w,h] [--json]
   qa_effects.py <dir>                      every <name>.png in dir that has a <name>.json sidecar (ring, frame, words, fx)
Free automatic QA of a real-screen effect still (Apple Vision text recognition on this Mac, zero tokens). Three gates:
  words   the text OCR'd inside the ring holds >= 50 % of her spoken content words (numbers match within 16 %: "38,000" ~ "37.8k")
  clipped no recognised text line touches the window edge (a word chopped by the frame)
  ring    the ring sits inside the window with >= 24 px clear on every side, and its 4 px purple border is really drawn there
<box> = "x,y,w,h" (stage px) or the sidecar .json. Default window = look v2 frame inner rect 54,134,972,692.
Exit 1 when any still fails; only failing stills need a look."""
import json, re, sys
from pathlib import Path
import numpy as np
from PIL import Image

MARGIN, EDGE, PURPLE = 24, 3, np.array([99, 31, 248])
STOP = set('a an the to of and or it is are be your you this that in on for with my i we our its at as by from so just can will all into out up get got has have had over almost about more than like really very now here there what which who how when'.split())


def ocr(rgb):
    """[(text, conf, x0, y0, x1, y1)] in pixels of rgb (Vision: accurate, no language correction so '37.8k' and code survive)"""
    import objc, Vision, Quartz
    h, w, _ = rgb.shape
    out = []
    with objc.autorelease_pool():
        data = np.ascontiguousarray(rgb).tobytes()
        prov = Quartz.CGDataProviderCreateWithData(None, data, len(data), None)
        cg = Quartz.CGImageCreate(w, h, 8, 24, w * 3, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNone, prov, None, False, Quartz.kCGRenderingIntentDefault)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(0)
        req.setUsesLanguageCorrection_(False)
        Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None).performRequests_error_([req], None)
        for o in req.results() or []:
            c = o.topCandidates_(1)
            if not c:
                continue
            bb = o.boundingBox()
            x0, x1 = bb.origin.x * w, (bb.origin.x + bb.size.width) * w
            y1, y0 = (1 - bb.origin.y) * h, (1 - bb.origin.y - bb.size.height) * h
            out.append((str(c[0].string()), float(c[0].confidence()), x0, y0, x1, y1))
    return out


def num(t):
    m = re.match(r'^\$?(\d+(?:\.\d+)?)([km]?)\+?$', t.lower().replace(',', ''))
    return None if not m else float(m.group(1)) * {'k': 1e3, 'm': 1e6}.get(m.group(2), 1)


def toks(s):
    return [re.sub(r"[^\w.$]", '', t.lower()).rstrip('.') for t in re.findall(r"[\w$][\w.,'’+$-]*", s)]


def same(p, w):
    if p == w:
        return True
    a, b = num(p), num(w)
    if a is not None and b is not None:
        return 0.86 < a / b < 1.16
    if a is not None or b is not None:
        return False
    return len(p) >= 5 and len(w) >= 5 and (p.startswith(w[:5]) or w.startswith(p[:5]))


def check(still, ring, words, frame, fx='ring'):
    rgb = np.asarray(Image.open(still).convert('RGB'))
    fails, info = [], {}
    fx_, fy, fw, fh = frame
    rx, ry, rw, rh = ring
    # 1. ring geometry + the border really drawn (sample the middle of the 4 px stroke on all sides)
    gaps = [rx - fx_, ry - fy, fx_ + fw - (rx + rw), fy + fh - (ry + rh)]
    info['ring_gaps'] = [round(g) for g in gaps]
    if min(gaps) < MARGIN - 1:
        fails.append(f'ring only {min(gaps):.0f} px from the window edge (needs {MARGIN})')
    if fx != 'highlight':
        x0, y0, x1, y1 = int(rx + 2), int(ry + 2), int(rx + rw - 3), int(ry + rh - 3)
        pts = np.concatenate([rgb[y0, x0 + 16:x1 - 16], rgb[y1, x0 + 16:x1 - 16], rgb[y0 + 16:y1 - 16, x0], rgb[y0 + 16:y1 - 16, x1]])
        purple = float((np.linalg.norm(pts.astype(int) - PURPLE, axis=1) < 80).mean()) if len(pts) else 0
        info['ring_drawn'] = round(purple, 2)
        if purple < 0.8:
            fails.append(f'ring border only {purple:.0%} purple where the box says (covered, clipped or misplaced)')
    # 2. her words inside the ring (OCR the ring, 2x up for small text)
    pad = 4
    crop = Image.fromarray(rgb[max(0, int(ry) - pad):int(ry + rh) + pad, max(0, int(rx) - pad):int(rx + rw) + pad])
    crop = np.asarray(crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS))
    seen = ' '.join(t for t, c, *_ in ocr(crop) if c > 0.2)
    want = [t for t in toks(words) if t and t not in STOP] or toks(words)
    got = [w for w in want if any(same(p, w) for p in toks(seen))]
    info['ring_text'], info['words_found'] = seen, f'{len(got)}/{len(want)}'
    if len(got) < max(1, 0.5 * len(want)):
        fails.append(f'ring holds {len(got)}/{len(want)} of her words: "{seen[:80]}"')
    # 3. no text line chopped by the window edge
    win = rgb[fy:fy + fh, fx_:fx_ + fw]
    clipped = []
    for t, c, x0, y0, x1, y1 in ocr(win):
        if c < 0.3 or len(t.strip()) < 2:
            continue
        sides = [s for s, hit in (('left', x0 <= EDGE), ('right', x1 >= fw - EDGE), ('top', y0 <= EDGE), ('bottom', y1 >= fh - EDGE)) if hit]
        if sides:
            clipped.append(f'{"/".join(sides)}: "{t[:40]}"')
    info['clipped'] = clipped
    if clipped:
        fails.append(f'{len(clipped)} text line(s) chopped by the window edge: ' + '; '.join(clipped[:4]))
    return fails, info


def main():
    a = sys.argv[1:]
    as_json = '--json' in a
    a = [x for x in a if x != '--json']
    frame = (54, 134, 972, 692)
    if '--frame' in a:
        i = a.index('--frame'); frame = tuple(int(v) for v in a[i + 1].split(',')); del a[i:i + 2]
    jobs = []
    if Path(a[0]).is_dir():
        for js in sorted(Path(a[0]).glob('*.json')):
            png = js.with_suffix('.png')
            if png.exists():
                d = json.loads(js.read_text())
                jobs.append((png, d['ring'], d['words'], tuple(d.get('frame', frame)), d.get('fx', 'ring')))
    else:
        still, box, words = a[0], a[1], a[2]
        if box.endswith('.json'):
            d = json.loads(Path(box).read_text()); ring, frame, fx = d['ring'], tuple(d.get('frame', frame)), d.get('fx', 'ring')
        else:
            ring, fx = [float(v) for v in box.split(',')], 'ring'
        jobs.append((Path(still), ring, words, frame, fx))
    bad = 0
    for png, ring, words, fr, fx in jobs:
        fails, info = check(png, ring, words, fr, fx)
        bad += bool(fails)
        if as_json:
            print(json.dumps({'still': str(png), 'pass': not fails, 'fails': fails, **info}))
        else:
            print(f'{"PASS" if not fails else "FAIL"}  {png.name}  words {info["words_found"]}  gaps {info["ring_gaps"]}' + ''.join(f'\n      - {f}' for f in fails))
    print(f'qa_effects: {len(jobs) - bad}/{len(jobs)} pass')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
