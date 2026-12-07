#!/usr/bin/env python3
"""anim_qa.py: the UNIVERSAL animation QA, for any animated clip from any renderer (Blender, HTML / GSAP, HyperFrames, ffmpeg) in any lane.
Her asks 2026-11-05: «I want you to catch all these bugs autonomously yourself whenever we build a 3D»; «extract all logic, all SOP, so
that all future skills, regardless of what we are rendering, catch this type of bugs proactively». Born from her stairs bugs: a word that
overflowed its block («the text in the middle overflows the bar») and one change split into two motions a beat apart («intermediate pops
up, then one second later easy shrinks»).

usage:
  uv run --with numpy --with pillow python workflows/anim_qa.py <clip.mp4> --manifest <clip.anim.json> [--prev <still.png>] [--next <still.png>] [--json out.json]
  uv run ... anim_qa.py <clip.mp4> --no-manifest [--prev ...] [--next ...]     # only the picture checks; prints what it could not check
exit 0 = every check PASS; 1 = a FAIL (a missing manifest is a FAIL unless --no-manifest); 2 = bad input.

CHECKS THAT NEED NO MANIFEST (read the MP4 itself)
  FLASH     no single-frame flash / ghost frame / double cut (runs workflows/flash-scan.py)
  HOLD      the frame where the picture AND every declared element settle, then still to the end for >= 1.2 s. "Moves" is measured on
            8x8 blocks at half size: one block > 8/255 or 3+ blocks > 4/255 (H.264 alone flickers up to two blocks ~4.7/255 on a
            byte-identical hold); declared elements are timed exactly from their tracks (an ease's 0.25 px tail counts)
  CREEP     no slow drift on the hold: hold start vs last frame, the same block rule (a creep under the per-frame change still adds up)
  JOIN      --prev: first frame = the previous shot's last still; --next: last frame = the next shot's first still (each <= 2/255)
  EDGECLIP  no bright ink (text, a pill, a white mark: luma >= 200) touching the frame edge (a 2 px band) on any frame
CHECKS THAT NEED THE MANIFEST
  FIT       every text element inside its container box on every frame it is visible (overflow <= 0 px)
  EDGE      every declared element inside the frame on every frame it is visible
  ONEEVENT  every member of one change starts on the same frame and is 90 % done on the same frame, +-1
  POP       no element changes > 60 % of its opacity / size in one frame (unless listed in "cuts")
  GHOST     on the hold every declared element is fully shown or fully gone (opacity <= 0.02 or >= 0.98)
  GROWINPLACE (manifest with "moving", 2026-11-09) an element that changes size with no declared move keeps one of its 9 points still
            (<= 2 px): a pop grows where it sits (the Parker-route dot that slid 627 px while it popped). workflows/hf_trace.py traces any
            HyperFrames / GSAP comp into this manifest and --fix gives a failing element its pivot back, proven by a re-trace
  ATTACHED  (manifest with "moving") a small thing on a point of a bigger one (dot on a line end, badge on a tile corner) keeps that
            offset (<= 3 px) on every frame both are shown and neither is declared moving
  CUES      one audio onset per declared cue, each within 2 frames of its frame, none extra; peak <= -9.8 dBFS (mono fold-down);
            a cue naming a CUE_CAP_EXCEPTIONS key in "cap" (one today: the levels board click, her «yes match his» 2026-11-06)
            is judged by the file's stereo TRUE PEAK instead (<= its tp_max), every other sound keeps -9.8

THE MANIFEST (<clip>.anim.json), any builder writes it (a DOM trace, a Blender projection, GSAP's own timeline)
{
  "fps": 25, "size": [1920, 1080],
  "elements": {                                   # every text and every drawn thing that moves or appears
    "<id>": {"kind": "text" | "object",
             "box":       TRACK,                  # where it is drawn, [x0, y0, x1, y1] px
             "container": TRACK,                  # text only: the box it must stay inside (a block face, a pill, a card); optional
             "opacity":   TRACK}                  # 0..1, optional (default 1)
  },
  "events": [ {"name": "level 2", "members": {    # the parts of ONE change (one cause)
                 "<member>": [start, end] | [start, null]        # frames, measured by the builder (null = start only)
                          | {"element": "<id>"} | {"element": "<id>", "what": "opacity"}   # anim_qa measures it from the tracks
                          | {"region": [x0, y0, x1, y1]} } } ],  # anim_qa measures the region's colour on the MP4 (avoid text in it)
  "cues": [ {"name": "landing thud", "frame": 25},                # every sound the clip carries, on its motion frame
            {"name": "draw-on scribble", "frame": 0, "until": 35} ], # a continuous sound: its onsets inside [frame, until] count once
  "cuts": ["<id>"],                                                # elements allowed to change in one frame (a hard cut)
  "hold_from": 29,                                                 # optional; else measured
  "live": [ {"box": TRACK, "why": "her camera card"} ]             # optional: REAL FOOTAGE inside the clip (her face card, a screen
}                                                                  # recording): not animation, so its pixels are left out of HOLD, CREEP
                                                                   # and EDGECLIP (FLASH, JOIN and every element check still see them)
DECLARED PUSH + BEAT CUT (rulings 2026-11-05; full rule workflows/MOTION-QA.md § Every animation): two optional manifest fields
  "push": [{"box": TRACK (omit = whole frame), "scale": TRACK (1 = none), "offset": TRACK [dx, dy] px, "origin": TRACK [x, y] (default the
           box centre), "elements": [ids it carries] (default: whole frame = all, a box = the ones centred in it), "max_rate": %/s,
           "max_total": % (default 5), "source": "the approved spec the rate comes from"}]
  PUSH  each push against its OWN numbers: no source / no max_rate = FAIL; peak rate > max_rate, total > max_total, one frame > 60 % of
        the push (a jump at start or stop), a velocity step > 50 % of the median speed (jerk) = FAIL. HOLD and CREEP then judge the
        picture and the element tracks with the push taken out; FIT, EDGE, POP, GHOST judge the boxes as drawn.
  "beat_cut": true   a row cut on the beat: waives ONLY HOLD's 1.2 s length; still settled before the last frame, every other check gates.
BUILD (2026-11-05, the levels boards; MOTION-QA bug 2 «a board builds up only the first time it shows»): optional manifest field
  "build": {"order": [ids in reading order], "first": true | false}
  BUILD "with": "<panel id>" (2026-11-05, the robonuggets board: the COMPLETE board fades in as one piece on its panel): first=false then
        means every listed element is at the panel's own opacity on every frame (a tile that builds on its own still FAILS).
        GHOST then reads every opacity relative to that panel's (a 0.85 done tile riding the fade is designed; one stopping half-way on its own FAILS).
  BUILD first=true: each listed element APPEARS ONCE (its opacity rises through 0.5 at most once, it never comes back after leaving) and
        they start appearing in the listed order (first frame with opacity > 0.02 never earlier than the one before it). first=false (a
        later visit): every listed element is fully shown (>= 0.98 x its own max opacity) from frame 0 to its last frame shown, nothing builds.
GROUP (2026-11-05, the level title v2, her note «logo comes from the top and text from the bottom. There is no proper motion ... If it
comes from the bottom, then this means that the text and the logo are static. Fixed»): optional manifest field
  "groups": [{"name": "title card", "panel": "<id>", "members": [ids fixed on the panel], "tol": 1.0}]
  GROUP every member keeps ONE offset and size against its panel on every frame (box minus panel box within tol px of its rest offset)
        and its opacity relative to the panel's: it moves exactly with the panel, never on its own. FAIL names the defect: a member that
        moves opposite to its panel, that starts on a different beat (frame) than its panel, or that rises / drifts / scales / fades on
        its own. A group that PASSES is one declared entrance: EDGE judges its members (and the panel) at their place on the panel, and
        EDGECLIP skips the frame side(s) the travelling panel crosses, on those frames only. A group that FAILS gets neither.
  GROUP "until": <frame> (optional, 2026-11-05 boards v2): the members hold together through that frame only (a tile that rides the panel in
        and then flips on its own); without it, every frame.
HOUSEENTRY (2026-11-05, boards v2, her rule «in the same video, all chapters and subchapters should have the same motion graphic, like
transition. Like they all enter and exit the screen in the same way»): optional manifest field
  "entry": {"kind": "house", "panel": "<id>"}
  HOUSEENTRY the panel enters by THE HOUSE ENTRY = the Big Numbers chapter card's panel, identical (HOUSE_ENTRY below; her notes
        2026-11-05 «the motion graphic is wrong. It comes from the left and it's very snappy. The idea is that everything is static and the
        page slides from the bottom to the top» and «Identical as the big number chapter animation, right?»): on frame f0 it is 1080 px
        under its rest, it rises (up only, never resized) within 2 px of the Big Numbers panel y on every frame (his PANEL table, read from
        big-numbers/anim.py), at rest from f1 (20 at 25 fps) to the last frame; NOTHING travels horizontally > 2 px during it (the panel or any element), and no frame
        moves faster than HOUSE_SPEED (the Big Numbers panel's peak step + 10 %: the old 12-frame snap fails) (a hard cut out: no exit motion); and EVERYTHING that moves during the entry rides it: every element that
        moves in frames f0..f1 belongs to a PASSED group on that panel (holding through f1). A blur-in (no panel travel) and a split
        motion (a member on its own beat) FAIL.
  "entry": {"kind": "robonuggets", "panel": "<id>", "sharp": <frame>, "rest": <frame>, "out": <frame or None>} (2026-11-05, her note
        word for word: «in terms of motion, how does Robona get the motion, the intro, the transition for the cards? Copy, his identical.
        Because for the cards, I don't think it makes sense to slide them from the bottom. Copy exactly what RoboNuggets does»; his visit
        measured on all 36 in library/references/jay-robonuggets/nIgKOAe3dxs/STUDY.md): the CARD BOARDS' entry, judged against HIS: the
        panel never moves or resizes (> 2 px: no slide, no zoom) and no element travels > 2 px during the in; frame 1 is BLURRED (its
        sharpness = var(Laplacian) / var(luma) of the frame, fade-proof, under RN_SOFT of the rest frame's: a hard cut in or a plain fade
        fails); the picture is SHARP by "sharp" (0.2 s: frame "sharp" vs frame "rest" <= 2/255, a slow blur fails); with "out": from that
        frame the picture blurs (last frame's sharpness < RN_SOFT of rest) and dims (mean luma < RN_DIM of rest), then the clip ends (a
        hard cut). HOLD and CREEP read the frames before "out" (the declared exit is this check's).
MATTE (2026-11-05, boards v2, her note «The cards should not have dots on the front when you flip them over and they are visible. No»):
  optional manifest field "matte": [{"name", "element": "<id of the face>", "skip": [ids drawn on it: icon, name, number, tick], "from":
  frame, "until": frame (optional: a declared blur-out tail is not judged), "inset": 0.12}] = a face that must be a clean matte fill: on every frame from "from" where the face is shown (opacity > 0.5)
  and at least half its rest width, the fine texture inside its box (inset by 12 % a side, the skip boxes + 6 px left out) = the std of
  the luma minus its 5 x 5 mean (half-size read, 0-255) stays <= MATTE_MAX (measured 2026-11-05 on the encoded board clips: the v5 dot
  layer on a lit / done face reads 0.98-1.39 on the encoded v1 board clips (1.04-1.18 on the lossless kit still), the clean fill
  0.004-0.02 lossless; floor 0.5, half the dotted face's lowest).
JELLY (2026-11-05, her note on levels-preview.mp4, word for word: «when the group bot jumps, it seems mechanic, it doesn't respect like the
laws of physics. His is more bouncy, more jelly, more ours seems very mathematical. The jumping itself.»): runs on EVERY manifest, nothing
to declare. A body = an object element, at rest <= 420 px and w/h 0.3-2.0 (a standing figure counts). aspect = (w/h) / its rest w/h, from its box track (the box as drawn,
transforms included). A LANDING = the bottom edge falls >= 6 px/frame and then stops or turns (<= 1 px/frame down); its fall = the bottom's
drop over the frames before. His measured ball (RoboNuggets title, HD): fall stretch w/h 0.89-0.91, landing squash 1.37-1.51 over 2 frames, a
rebound stretch 0.92-0.95, a small landing 1.16 (anim/jelly.js holds the one physics that meets them). A big landing (fall >= 40 px) FAILS
without: a squash (max aspect in L-1..L+2 >= 1.15, held >= 2 frames above 1.06), a stretch in the fall (min aspect in L-4..L-1 <= 0.97) and a
jelly settle (min aspect in L+1..L+8 <= 0.97). A small landing (fall 12-40 px) needs a squash >= 1.04. A TAKE-OFF from rest (still >= 3
frames, then the bottom rises >= 4 px/frame) needs an anticipation crouch (max aspect in T-3..T-1 >= 1.04). A rigid «mathematical» hop
(constant shape) FAILS all of them. "cuts" does not waive it (a 3-frame hop is still a hop); "jelly_skip": [ids] skips a body that is not a jumper (say why).
TRACK = a constant value | {"frames": [value per frame]} (a shorter list holds its last value) | {"keys": [[frame, value], ...]} (held
before the first / after the last key, linear between keys). A text without "container" is checked by EDGE only.
"""
import sys, os, re, json, math, subprocess, argparse
import numpy as np

# THE HOUSE ENTRY = THE BIG NUMBERS PANEL, IDENTICAL (her notes 2026-11-05, word for word: «It's supposed to be fixed and slide from the top
# to up. Identical as the big number chapter animation, right? This one is very snappy and I can see the levels before I see the word easy»):
# the panel y is HIS measured table, read from workflows/chapter-map/big-numbers/anim.py itself (PANEL, share of 1080 under rest per frame of
# his F = 23.976 since the panel starts), sampled per output frame exactly as that file samples it (f_his = t * F, linear between keys). At 25
# fps it is 1080 px under on frame 0 (nothing of it shows) and at rest from frame 20. Never a bezier of our own (the v1 12-frame snap and
# the v2 20-frame bezier are both retired); a 'bez' dict is kept only so the tests can draw the retired curves and prove they FAIL.
def _big_numbers_panel():
    import ast
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'chapter-map', 'big-numbers', 'anim.py')
    t = ast.parse(open(src).read()); v = {}
    for node in t.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], 'id', None) in ('PANEL', 'F'):
            v[node.targets[0].id] = ast.literal_eval(node.value)
    return {int(k): float(x) for k, x in v['PANEL'].items()}, float(v['F'])


_BN_PANEL, _BN_F = _big_numbers_panel()
HOUSE_ENTRY = {'f0': 0, 'f1': 20, 'from': 1080, 'table': _BN_PANEL, 'F': _BN_F, 'fps': 25}
HOUSE_SPEED = None  # set after house_y: the calm speed limit
RN_SOFT, RN_DIM = 0.6, 0.8   # robonuggets entry: a blurred frame keeps < 60 % of the rest frame's fine detail; a dimmed one < 80 % of its luma
MATTE_MAX = 0.5    # MATTE: fine texture on a face that must be matte (measured 2026-11-05: dotted 0.98-1.39, clean 0.004-0.02)


def _bez(p1x, p1y, p2x, p2y):
    cx = 3 * p1x; bx = 3 * (p2x - p1x) - cx; ax = 1 - cx - bx; cy = 3 * p1y; by = 3 * (p2y - p1y) - cy; ay = 1 - cy - by
    X = lambda t: ((ax * t + bx) * t + cx) * t; Y = lambda t: ((ay * t + by) * t + cy) * t
    def f(x):
        if x <= 0: return 0.0
        if x >= 1: return 1.0
        lo, hi, t = 0.0, 1.0, x
        for _ in range(60):
            t = (lo + hi) / 2
            if X(t) < x: lo = t
            else: hi = t
        return Y(t)
    return f


def _tab(T, x):
    k = sorted(T)
    if x <= k[0]: return T[k[0]]
    for a, b in zip(k, k[1:]):
        if x <= b: return T[a] + (T[b] - T[a]) * (x - a) / (b - a)
    return T[k[-1]]


def house_y(f, H=None):
    """px under its rest of a house-entry panel on output frame f (fractional ok), as the builders' JS computes it: the Big Numbers table
    (H 'table') sampled at f * F / fps, or a retired bezier (H 'bez', tests only)."""
    H = H or HOUSE_ENTRY
    if 'table' in H: return H['from'] * _tab(H['table'], (f - H['f0']) * H['F'] / H['fps'])
    e = _bez(*H['bez'])
    return H['from'] * (1 - e((f - H['f0']) / (H['f1'] - H['f0'])))


HOUSE_SPEED = 1.1 * max(abs(house_y(f) - house_y(f - 1)) for f in range(1, HOUSE_ENTRY['f1'] + 1))   # px a frame: the Big Numbers panel's peak step + 10 % (~207 at 25 fps); the retired 12-frame snap peaks ~330


FLASH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flash-scan.py')


# ------------------------------------------------------------------ reading
def decode(mp4, scale=2):
    """frames of the clip, RGB uint8, at 1/scale size (picture checks), + fps, + full size."""
    pr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate', '-of', 'json', mp4], capture_output=True, text=True, check=True)
    st = json.loads(pr.stdout)['streams'][0]; W, H = st['width'], st['height']; a, b = st['r_frame_rate'].split('/'); fps = float(a) / float(b)
    w, h = W // scale, H // scale
    raw = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', mp4, '-fps_mode', 'passthrough', '-vf', f'scale={w}:{h}:flags=area', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), fps, (W, H)


def full_frame(mp4, which):
    """first ('first') or last ('last') frame at full size."""
    args = ['ffmpeg', '-nostdin', '-v', 'error'] + (['-sseof', '-0.2'] if which == 'last' else []) + ['-i', mp4, '-fps_mode', 'passthrough', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
    pr = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', mp4], capture_output=True, text=True, check=True)
    W, H = [int(v) for v in pr.stdout.strip().split(',')[:2]]
    a = np.frombuffer(subprocess.run(args, capture_output=True, check=True).stdout, np.uint8).reshape(-1, H, W, 3)
    return a[0] if which == 'first' else a[-1]


def load_png(p):
    from PIL import Image
    return np.asarray(Image.open(p).convert('RGB'))


def track(v, n):
    """a TRACK -> list of n per-frame values."""
    if isinstance(v, dict) and 'keys' in v:
        ks = sorted(v['keys'], key=lambda k: k[0]); out = []
        for f in range(n):
            if f <= ks[0][0]: out.append(ks[0][1]); continue
            if f >= ks[-1][0]: out.append(ks[-1][1]); continue
            j = next(i for i in range(1, len(ks)) if ks[i][0] >= f); (f0, a), (f1, b) = ks[j - 1], ks[j]; u = (f - f0) / (f1 - f0)
            out.append([x + (y - x) * u for x, y in zip(a, b)] if isinstance(a, list) else a + (b - a) * u)
        return out
    if isinstance(v, dict) and 'frames' in v:
        fr = list(v['frames']); return (fr + [fr[-1]] * n)[:n]   # a shorter list holds its last value
    return [v] * n


# ------------------------------------------------------------------ spans (when a change happens, as the eye times it)
def span(vecs, frac=0.10):
    """from the first frame more than frac of the total change away from the start to the first frame within frac of the end
    (90 % done reads as done; an ease's sub-pixel tail is not a separate motion). Moves-and-returns: any change counts."""
    v = np.asarray(vecs, np.float32).reshape(len(vecs), -1); tot = float(np.abs(v[-1] - v[0]).max())
    if tot < 1e-6:
        ch = [f for f in range(1, len(v)) if np.abs(v[f] - v[f - 1]).max() > 1e-6]; return [ch[0], ch[-1]] if ch else None
    d0 = np.abs(v - v[0]).max(1); d1 = np.abs(v - v[-1]).max(1); late = np.where(d1 > frac * tot)[0]
    return [int(np.argmax(d0 > frac * tot)), int(late[-1]) + 1]


def region_span(frames, box, frac=0.10, scale=1):
    x0, y0, x1, y1 = [int(round(c / scale)) for c in box]
    return span([np.asarray(fr)[y0:y1, x0:x1, :3].reshape(-1, 3).astype(np.float32).mean(0) for fr in frames], frac)


# ------------------------------------------------------------------ picture checks (no manifest)
def fdiff(a, b): return float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())


def bdiff(a, b, s=8):
    """the largest mean |diff| of any s x s block (16 px at the half-size read): one small element moving 1 px shows (~20/255), codec noise
    on a still picture stays <= 1.5/255 (measured on the stairs clips, H.264 CRF 16)."""
    d = np.abs(a.astype(np.float32) - b.astype(np.float32)).mean(2); H, W = d.shape; d = d[:H // s * s, :W // s * s].reshape(H // s, s, W // s, s).mean((1, 3))
    return float(d.max())


def bmap(a, b, s=8):
    d = np.abs(a.astype(np.float32) - b.astype(np.float32)).mean(2); H, W = d.shape
    return d[:H // s * s, :W // s * s].reshape(H // s, s, W // s, s).mean((1, 3))


def moved(a, b, still=None):
    """real motion, not codec noise: one block past 2 x STILL, or 3+ blocks past STILL. H.264 alone moved up to TWO blocks of a
    byte-identical hold up to 4.7/255 (mountain frames 151-178 = frame 150's bytes); a moving object's edge spans several blocks.
    Under that floor a declared element is still caught exactly by its track (tracks_settled, GHOST)."""
    still = STILL if still is None else still; d = bmap(a, b); return bool(d.max() > 2 * still or (d > still).sum() >= 3)


STILL = 4.0   # block metric limit for "nothing moves"


def settled_from(frames, still=STILL):
    """the frame the last real motion lands on: it differs from the frame before, and that frame was not yet the final picture. H.264 keeps refining a sharp
    detail for a few frames after the motion stops (mountain: one 16-px block at 4.0-4.7/255 on frames 151-158, the plates frozen
    since 150): there the frame before is already the final picture, so it is not motion. A slow drift is CREEP's job."""
    last = 0; end = frames[-1]
    for f in range(1, len(frames)):
        if moved(frames[f], frames[f - 1], still) and moved(frames[f - 1], end, still): last = f   # a step that comes FROM a picture not yet the final one
    return last


def tracks_settled(E):
    """the last frame on which any declared element still changes (box > 0.25 px, opacity > 0.01): an ease's tail counts."""
    last = 0
    for e in E.values():
        if e.get('carried'):   # under a declared push: settled from the frame it stays within 1 px of its final un-pushed box (a drawn
            end = e['box'][-1]  # integer size rounds by < 1 px each frame; a real drift adds up past 1 px, so it is still caught)
            for f in range(1, len(e['box'])):
                if max(abs(x - y) for x, y in zip(e['box'][f], end)) > 1.0 or abs(e['opacity'][f] - e['opacity'][f - 1]) > 0.01: last = max(last, f)
            continue
        for f in range(1, len(e['box'])):
            if max(abs(x - y) for x, y in zip(e['box'][f], e['box'][f - 1])) > 0.25 or abs(e['opacity'][f] - e['opacity'][f - 1]) > 0.01: last = max(last, f)
    return last


def chk_hold(frames, fps, hold_from=None, min_s=1.2, still=STILL, E=None):
    """hold = from where the picture AND every declared element have settled (or the manifest's hold_from) to the end."""
    hf = hold_from if hold_from is not None else max(settled_from(frames, still), tracks_settled(E) if E else 0); secs = (len(frames) - hf) / fps
    worst = max([bdiff(frames[f], frames[f - 1]) for f in range(hf + 1, len(frames))] or [0.0])
    mv = [f for f in range(hf + 1, len(frames)) if moved(frames[f], frames[f - 1], still)]
    long_enough = secs >= min_s and hf <= len(frames) - 2   # min_s 0 (a beat_cut row): still the last frame must equal the one before
    return long_enough and not mv, f'HOLD settles at frame {hf}, still {secs:.2f} s (>= {min_s}); worst frame-to-frame block change on the hold {worst:.2f}/255 (moves = one block > {2 * still} or 3+ blocks > {still}; moving frames {mv[:5]})', hf


def chk_creep(frames, hf, limit=STILL):
    d = bdiff(frames[hf], frames[-1]); m = moved(frames[hf], frames[-1], limit)
    return not m, f'CREEP hold start vs last frame, worst block {d:.2f}/255 (moves = one block > {2 * limit} or 3+ blocks > {limit}: no slow drift on the hold)'


def chk_join(a, b, what, limit=2.0):
    if a.shape != b.shape:
        from PIL import Image
        b = np.asarray(Image.fromarray(b).resize((a.shape[1], a.shape[0]), Image.LANCZOS))
    d = fdiff(a, b); return d <= limit, f'JOIN {what} {d:.3f}/255 (<= {limit})'


def chk_edgeclip(frames, band=2, luma=200, min_px=3, page=0.9, skip=None, panel=120):   # panel: px of the DECODED frame (run() decodes at half size: 120 = 240 px of a 1080x1920 comp)
    """a side whose band is >= `page` bright is a light BACKGROUND (a white page, a blurred light screenshot) running off the frame,
    not ink cut by the edge (measured false alarm 2026-11-05: Jack intro rows on a light page read 6000 px at frame 0); that side is
    skipped on that frame, the other sides are still read."""
    worst = (0, None)
    for f, fr in enumerate(frames):
        L = fr[..., :3].astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)
        n = 0; sk = (skip or {}).get(f, ())   # skip: the side a declared, PASSED group's panel crosses on this frame (GROUP)
        for nm, side in (('top', L[:band]), ('bottom', L[-band:]), ('left', L[:, :band]), ('right', L[:, -band:])):
            if nm in sk: continue
            b = side >= luma
            if b.mean() >= page: continue
            line = b.any(axis=0 if nm in ('top', 'bottom') else 1)        # along the side: is the band bright here (any of its rows: a panel
            # moving in at a sub-pixel position lights one row of the band only, measured on its drop-in, frame 4)
            # A LIGHT PANEL that fills part of the frame to its edge (a split reel's top-half page, 645 of 1920 px of the side:
            # 33 %, under `page`) is one long unbroken bright run, not ink cut by the edge; ink is short runs (a glyph, a pill
            # <= ~150 px on a 1920 side). A run >= `panel` (240 px of the comp) is the panel's own edge and is not counted (false red 2026-11-18, WeKnora reel:
            # every flat_shots half at margin 1.0 stopped the render, 1920 px at frame 0)
            edges = np.flatnonzero(np.diff(np.concatenate(([0], line.astype(np.int8), [0]))))
            for a, z in zip(edges[::2], edges[1::2]):
                if z - a >= panel: b[(slice(None), slice(a, z)) if nm in ('top', 'bottom') else (slice(a, z), slice(None))] = False
            n += int(b.sum())
        if n > worst[0]: worst = (n, f)
    return worst[0] < min_px, f'EDGECLIP bright ink (luma >= {luma}) in the {band}-px frame border: {worst[0]} px at frame {worst[1]} (< {min_px}; a side >= {int(page * 100)} % bright = a light page, skipped)' + (f' [{len(skip)} frames of a declared group entrance: its side skipped]' if skip else '')


def chk_flash(mp4):
    r = subprocess.run([sys.executable, FLASH, mp4], capture_output=True, text=True)
    tail = ' '.join((r.stdout or r.stderr).strip().splitlines()[-1:])
    return r.returncode == 0, f'FLASH flash-scan: {tail[:200]}'


# ------------------------------------------------------------------ manifest checks
def elements(man, n):
    """"off" = the box lies wholly outside the frame on that frame: not seen there. POP skips a step into or out of off-frame, EDGE skips
    off frames (measured false alarm 2026-11-05, Jack r-cards: the $99 card fell off the bottom, then turned hidden 1011 px below the frame,
    read as a one-frame POP)."""
    out = {}; W, H = man.get('size', (1e9, 1e9))
    for i, e in man.get('elements', {}).items():
        bx = track(e['box'], n)
        out[i] = {'kind': e.get('kind', 'object'), 'box': bx, 'container': track(e['container'], n) if e.get('container') is not None else None,
                  'local': track(e['local'], n) if e.get('local') is not None else None,
                  'opacity': track(e.get('opacity', 1.0), n), 'off': [b[2] <= 0 or b[3] <= 0 or b[0] >= W or b[1] >= H for b in bx]}
    return out


def chk_fit(E, size):
    worst = (-1e9, None)
    for i, e in E.items():
        if e['kind'] != 'text' or e['container'] is None: continue
        for f, (x, c, o) in enumerate(zip(e['box'], e['container'], e['opacity'])):
            if o < 0.05: continue
            ov = max(c[0] - x[0], x[2] - c[2], c[1] - x[1], x[3] - c[3])
            if ov > worst[0]: worst = (round(ov, 2), (f, i))
    return worst[0] <= 0, f'FIT worst text overflow past its container {worst[0]} px at (frame, id) {worst[1]} (<= 0)'


def chk_edge(E, size):
    W, H = size; worst = (-1e9, None)
    for i, e in E.items():
        for f, (x, o, off) in enumerate(zip(e['box'], e['opacity'], e.get('off') or [False] * len(e['box']))):
            if o < 0.05 or off: continue
            if x[0] <= 0 and x[1] <= 0 and x[2] >= W and x[3] >= H: continue   # a BACKDROP covering the whole frame (a full-bleed page under a push): not overflow
            ov = max(-x[0], -x[1], x[2] - W, x[3] - H)
            if ov > worst[0]: worst = (round(ov, 2), (f, i))
    return worst[0] <= 0, f'EDGE worst element past the frame edge {worst[0]} px at {worst[1]} (<= 0)'


def chk_pop(E, cuts=(), share=0.6):
    worst = (0.0, None)
    for i, e in E.items():
        if i in cuts: continue
        op = e['opacity']; area = [max(0, b[2] - b[0]) * max(0, b[3] - b[1]) for b in e['box']]
        off = e.get('off') or [False] * len(op)
        vis = [k for k in range(1, len(op)) if op[k] > 0.02 and op[k - 1] > 0.02 and not off[k] and not off[k - 1]]   # size counts only while seen on both frames: appearing is the opacity's change
        ons = [k for k in range(1, len(op)) if not off[k] and not off[k - 1]]      # an opacity flip off-frame is not seen
        for what, v, ks in (('opacity', op, ons), ('size', area, vis)):
            if not ks: continue
            tot = sum(abs(v[f] - v[f - 1]) for f in ks)
            if tot < 1e-6 or (what == 'size' and tot < 0.03 * max(v)): continue
            f = max(ks, key=lambda k: abs(v[k] - v[k - 1])); s = abs(v[f] - v[f - 1]) / tot
            if s > worst[0]: worst = (round(s, 3), (i, what, f))
    return worst[0] <= share, f'POP largest one-frame share of an element\'s change {worst[0]} at (id, what, frame) {worst[1]} (<= {share})'


def chk_ghost(E, hf, with_=None):
    # an element at ONE opacity on every frame it is seen (a 0.62 dim backdrop, Jack r-cards 2026-11-05) is designed translucent, not a fade left half-way
    # with_ = the panel a whole board fades in ON (BUILD "with", the robonuggets board): opacities are read RELATIVE to that panel's, so a
    # 0.85 done tile riding the panel's fade is still "one opacity"; a tile that fades on its own is still caught
    if with_ and with_ in E:
        po = E[with_]['opacity']; E = {i: dict(e, opacity=[min(1.0, o / po[f]) if po[f] > 0.02 else o for f, o in enumerate(e['opacity'])]) for i, e in E.items()}
    fades = {i for i, e in E.items() if max(e['opacity']) - min(o for o in e['opacity'] if o > 0.02 or o == max(e['opacity'])) > 0.02}
    bad = sorted({(i, round(o, 2)) for i, e in E.items() if i in fades for o in e['opacity'][hf:] if 0.02 < o < 0.98})
    return not bad, 'GHOST ' + ('no half-faded element on the hold' if not bad else f'half-faded on the hold: {bad[:6]}')


def chk_oneevent(man, E, frames, scale, tol=1):
    bad = []; txt = []
    for ev in man.get('events', []):
        got = {}
        for m, v in ev['members'].items():
            if isinstance(v, dict) and 'element' in v:
                e = E[v['element']]; vis = next((b for b, o in zip(e['box'], e['opacity']) if o > 0.02), e['box'][0])
                bx = [b if o > 0.02 else vis for b, o in zip(e['box'], e['opacity'])]   # a hidden element keeps its first visible box (no fake jump from 0,0)
                vec = [[o] for o in e['opacity']] if v.get('what') == 'opacity' else [list(b) + [o * 100] for b, o in zip(bx, e['opacity'])]
                got[m] = span(vec)
            elif isinstance(v, dict) and 'region' in v: got[m] = region_span(frames, v['region'], scale=scale)
            else: got[m] = list(v) if v is not None else None
        miss = [k for k, s in got.items() if s is None]
        if miss: bad.append(f'{ev["name"]}: {miss} never change')
        g = {k: s for k, s in got.items() if s is not None}
        if g:
            s0 = [s[0] for s in g.values()]; s1 = [s[1] for s in g.values() if s[1] is not None]
            if max(s0) - min(s0) > tol or (s1 and max(s1) - min(s1) > tol): bad.append(f'{ev["name"]}: starts {s0} ends {s1}')
        txt.append(ev['name'] + ' ' + ' '.join(f'{k}={s}' for k, s in got.items()))
    if not man.get('events'): return True, 'ONEEVENT no events declared'
    return not bad, 'ONEEVENT ' + '; '.join(txt) + (' | FAIL ' + '; '.join(bad) if bad else f' (each change starts and ends together, +-{tol} frame)')


def chk_build(E, build):
    """the board build: tiles appear once, in reading order, on the first visit only (see the docstring, BUILD)."""
    ids = list(build.get('order') or []); first = bool(build.get('first')); miss = [i for i in ids if i not in E]
    if miss: return False, f'BUILD listed elements not in the manifest: {miss[:5]}'
    if not ids: return False, 'BUILD declared with an empty order'
    bad, starts = [], []
    for i in ids:
        op = E[i]['opacity']; mx = max(op)
        if first:
            ups = sum(1 for f in range(1, len(op)) if op[f - 1] < 0.5 <= op[f]) + (1 if op[0] >= 0.5 else 0)
            if ups > 1: bad.append(f'{i} appears {ups}x')
            st = next((f for f, o in enumerate(op) if o > 0.02), None); starts.append(st)
            if st is None: bad.append(f'{i} never appears')
        else:
            seen = [f for f, o in enumerate(op) if o > 0.02]
            W_ = E.get(build.get('with')) if build.get('with') else None   # "with": the panel the whole board fades in ON (one piece): complete = at the panel's opacity
            ref = W_['opacity'] if W_ else [1.0] * len(op)
            low = [f for f in range(0, (seen[-1] + 1) if seen else 0) if op[f] < 0.98 * mx * ref[f]]
            if low: bad.append(f'{i} not complete from frame 0 (frames {low[:3]})')
    if first:
        inv = [(ids[k - 1], ids[k]) for k in range(1, len(starts)) if starts[k] is not None and starts[k - 1] is not None and starts[k] < starts[k - 1]]
        if inv: bad.append(f'out of reading order: {inv[:3]}')
    what = (f'first visit: {len(ids)} elements appear once, in order, starts {starts[:4]}...{starts[-2:]}' if first else f'later visit: {len(ids)} elements complete from frame 0, nothing builds')
    return not bad, 'BUILD ' + what + (' | FAIL ' + '; '.join(bad[:6]) if bad else '')


def chk_group(E, groups, tol=1.0):
    """every member moves exactly with its panel (see the docstring, GROUP). Returns (ok, msg, passed group dicts)."""
    bad, txt, good = [], [], []
    for g in groups:
        nm = g.get('name', g.get('panel')); P = E.get(g.get('panel')); mem = list(g.get('members') or []); t = float(g.get('tol', tol))
        miss = [m for m in mem if m not in E]
        if P is None or miss or not mem:
            bad.append(f'{nm}: panel {g.get("panel")!r} or members {miss or "(none)"} not in the manifest'); continue
        pb = P['box']; n = len(pb); po = P['opacity']
        if g.get('until') is not None: n = max(1, min(n, int(g['until']) + 1))   # the group holds together through "until" only
        pmove = [f for f in range(1, n) if max(abs(a - b) for a, b in zip(pb[f], pb[f - 1])) > 0.25]
        p0 = pmove[0] if pmove else None; why = []
        for m in mem:
            e = E[m]; mb = e['box']; ref = [mb[n - 1][k] - pb[n - 1][k] for k in range(4)]
            dev = [max(abs((mb[f][k] - pb[f][k]) - ref[k]) for k in range(4)) for f in range(n)]
            rel = [(o / po[f]) if po[f] > 0.02 else None for f, o in enumerate(e['opacity'][:n])]; rv = [r for r in rel if r is not None]
            fade = (max(rv) - min(rv)) if rv else 0.0
            mmove = [f for f in range(1, n) if max(abs(a - b) for a, b in zip(mb[f], mb[f - 1])) > 0.25]
            opp = [f for f in range(1, n) if f in pmove and f in mmove and any((mb[f][k] - mb[f - 1][k]) * (pb[f][k] - pb[f - 1][k]) < -0.25 for k in (1, 3, 0, 2))]
            if opp: why.append(f'{m} moves opposite to its panel (frames {opp[:3]})')
            elif mmove and p0 is not None and mmove[0] != p0: why.append(f'{m} starts on frame {mmove[0]}, its panel on frame {p0} (a different beat)')
            elif max(dev) > t: why.append(f'{m} moves on its own against its panel ({max(dev):.1f} px at frame {dev.index(max(dev))}, tol {t})')
            if fade > 0.02: why.append(f'{m} fades on its own ({fade:.2f} of its opacity against the panel)')
        txt.append(f'{nm}: {len(mem)} members on panel {g["panel"]} (panel moves frames {pmove[:1]}..{pmove[-1:]})')
        if why: bad.append(f'{nm}: ' + '; '.join(why[:4]))
        else: good.append(g)
    return not bad, 'GROUP ' + '; '.join(txt) + (' | FAIL ' + '; '.join(bad) if bad else f' (every member fixed on its panel within {tol} px, one motion)'), good


def group_rest(E, groups):
    """element boxes of PASSED groups with the panel's travel taken out (EDGE judges them at their place on the panel)."""
    if not groups: return E
    out = dict(E)
    for g in groups:
        pb = E[g['panel']]['box']; d = [[pb[f][k] - pb[-1][k] for k in range(4)] for f in range(len(pb))]
        for i in [g['panel']] + list(g['members']):
            e = E[i]; out[i] = dict(e, box=[[b[k] - d[f][k] for k in range(4)] for f, b in enumerate(e['box'])], off=[False] * len(e['box']))
    return out


def group_sides(E, groups, size, n):
    """{frame: sides} the travelling panel of a PASSED group crosses (EDGECLIP skips those sides on those frames)."""
    W, H = size; out = {}
    for g in groups:
        pb = E[g['panel']]['box']
        for f in range(n):
            b = pb[min(f, len(pb) - 1)]
            if max(abs(x - y) for x, y in zip(b, pb[-1])) <= 0.25: continue
            s = out.setdefault(f, set())
            if b[1] < H < b[3]: s.add('bottom')
            if b[1] < 0 < b[3]: s.add('top')
            if b[0] < 0 < b[2]: s.add('left')
            if b[0] < W < b[2]: s.add('right')
    return out


def chk_entry(E, entry, groups_ok, tol=2.0):
    """THE HOUSE ENTRY (see the docstring, HOUSEENTRY)."""
    if not isinstance(entry, dict) or entry.get('kind') != 'house':
        return False, f'HOUSEENTRY unknown entry {entry!r} (only "house" (every levels screen) and "robonuggets" (the card boards) exist)'
    pid = entry.get('panel'); P = E.get(pid)
    if P is None: return False, f'HOUSEENTRY panel {pid!r} not in the manifest'
    H = HOUSE_ENTRY; pb = P['box']; n = len(pb); rest = pb[-1]; why = []
    dy = [b[1] - rest[1] for b in pb]
    dev = [abs(dy[f] - house_y(f)) for f in range(min(n, H['f1'] + 1))]
    if max(dev) > tol: f = dev.index(max(dev)); why.append(f'off the house curve by {max(dev):.1f} px at frame {f} (panel {dy[f]:.1f} px under rest, house {house_y(f):.1f}; tol {tol})')
    side = max(max(abs((b[2] - b[0]) - (rest[2] - rest[0])), abs((b[3] - b[1]) - (rest[3] - rest[1]))) for b in pb)
    if side > 0.5: why.append(f'the panel changes size ({side:.1f} px): the house entry only rises')
    hx = []   # her note «It comes from the left»: NOTHING travels horizontally during the entry (the panel or anything on it), > 2 px = FAIL
    for i, e in E.items():
        xs = [e['box'][f][0] for f in range(min(n, H['f1'] + 1)) if e['opacity'][f] > 0.02]
        if xs and max(abs(x - e['box'][min(n, H['f1'] + 1) - 1][0]) for x in xs) > 2: hx.append((i, round(max(abs(x - e['box'][min(n, H['f1'] + 1) - 1][0]) for x in xs), 1)))
    if hx: why.append(f'horizontal travel during the entry: {hx[:4]} px (> 2; the page only slides bottom -> top)')
    sp = [abs(dy[f] - dy[f - 1]) for f in range(1, min(n, H['f1'] + 1))]; vmax = max(sp or [0.0])
    if vmax > HOUSE_SPEED: why.append(f'too fast: {vmax:.1f} px in one frame (calm limit {HOUSE_SPEED:.1f}, the house curve\'s peak + 10 %): a snap, not the gentle slide')
    down = [f for f in range(1, min(n, H['f1'] + 1)) if dy[f] > dy[f - 1] + 0.25]
    if down: why.append(f'the panel moves DOWN on frames {down[:3]} (the house entry rises)')
    after = [f for f in range(H['f1'], n) if abs(dy[f]) > 0.25]
    if after: why.append(f'the panel is not at rest from frame {H["f1"]} to the end (frames {after[:3]}): the exit is a hard cut')
    riders = set()
    for g in groups_ok:
        if g.get('panel') == pid and (g.get('until') is None or int(g['until']) >= H['f1']): riders |= set(g.get('members') or [])
    if not riders and not why: why.append(f'no PASSED group rides panel {pid!r}: what the panel carries is not proven to move with it')
    loose = []
    for i, e in E.items():
        if i == pid or i in riders: continue
        bx, op = e['box'], e['opacity']
        if any(max(abs(a - b) for a, b in zip(bx[f], bx[f - 1])) > 0.25 or abs(op[f] - op[f - 1]) > 0.02 for f in range(1, min(n, H['f1'] + 1))): loose.append(i)
    if loose: why.append(f'moves during the entry but not on the panel: {loose[:4]} (one panel, one motion)')
    return not why, f'HOUSEENTRY panel {pid!r} rises {dy[0]:.0f} -> 0 px on frames {H["f0"]}-{H["f1"]}, worst {max(dev):.2f} px off the house curve, {len(riders)} riders' + (' | FAIL ' + '; '.join(why) if why else ' (the house entry, one piece, at rest to a hard cut)')


def sharpness(fr):
    """fine detail of a frame, fade-proof: var(4-neighbour Laplacian of the luma) / var(luma) (0 for a flat frame)."""
    l = fr[..., :3].astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)
    lap = 4 * l[1:-1, 1:-1] - l[:-2, 1:-1] - l[2:, 1:-1] - l[1:-1, :-2] - l[1:-1, 2:]
    v = float(l.var()); return float(lap.var()) / v if v > 1e-6 else 0.0


def chk_entry_rn(E, entry, frames):
    """THE ROBONUGGETS BOARD ENTRY (see the docstring, HOUSEENTRY "robonuggets"): blur + fade in, sharp by "sharp", no translation, the
    declared blur + dim out."""
    pid = entry.get('panel'); P = E.get(pid); why = []
    if P is None: return False, f'HOUSEENTRY robonuggets: panel {pid!r} not in the manifest'
    if frames is None: return False, 'HOUSEENTRY robonuggets: needs the frames'
    n = min(len(frames), len(P['box'])); sh, rest, out = int(entry['sharp']), int(entry['rest']), entry.get('out')
    if not (1 < sh <= rest < n): return False, f'HOUSEENTRY robonuggets: frames sharp {sh} / rest {rest} out of order (1 < sharp <= rest < {n})'
    rb = P['box'][rest]; mv = max(max(abs(a - b) for a, b in zip(P['box'][f], rb)) for f in range(n))
    if mv > 2: why.append(f'the panel moves or resizes {mv:.1f} px (his board never slides or zooms: > 2 px)')
    tr = []
    for i, e in E.items():
        vis = [f for f in range(min(sh + 1, n)) if e['opacity'][f] > 0.02]
        if vis:
            d = max(max(abs(a - b) for a, b in zip(e['box'][f], e['box'][sh])) for f in vis)
            if d > 2: tr.append((i, round(d, 1)))
    if tr: why.append(f'travel during the in: {tr[:4]} px (> 2; his board blurs in, nothing moves)')
    s_rest = sharpness(frames[rest]); s1 = sharpness(frames[1]) / s_rest if s_rest else 0.0
    if s1 >= RN_SOFT: why.append(f'frame 1 is not blurred: {s1:.2f} of the rest frame\'s detail (>= {RN_SOFT}: a hard cut or a plain fade, not his blur-in)')
    d = float(np.abs(frames[sh].astype(np.float32) - frames[rest].astype(np.float32)).mean())
    if d > 2.0: why.append(f'not sharp by frame {sh}: {d:.2f}/255 from the rest frame {rest} (> 2: his board is sharp by 0.2 s)')
    tail = ''
    if out is not None:
        out = int(out)
        if not (rest < out < n - 1): why.append(f'out frame {out} must sit after rest {rest} and before the last frame {n - 1}')
        else:
            sl = sharpness(frames[n - 1]) / s_rest if s_rest else 0.0
            # the dim is measured ABOVE THE EMPTY STAGE (2026-11-06, the Easy title: the same exit read 0.83 on cyan and 0.77 on violet because the
            # navy stage, which never dims, was counted as the screen): frame 0 of a visit is the empty stage (his board visit opens on it); used
            # only when it is flat and darker than the rest frame, else the plain ratio as before
            lr, l0 = float(frames[rest][..., :3].mean()), float(frames[0][..., :3].mean())
            if entry.get('base') is not None and float(entry['base']) < lr - 1.0: base = float(entry['base'])   # the stage visit's frame after "gone"
            else: base = l0 if (l0 < lr - 1.0 and sharpness(frames[0]) < 0.05 * max(1e-6, s_rest)) else 0.0
            ml = (float(frames[n - 1][..., :3].mean()) - base) / max(1e-6, lr - base)
            if sl >= RN_SOFT: why.append(f'the out does not blur: last frame keeps {sl:.2f} of the detail (>= {RN_SOFT})')
            if ml >= RN_DIM: why.append(f'the out does not dim: last frame luma {ml:.2f} of rest (>= {RN_DIM})')
            tail = f', out from frame {out}: last frame detail {sl:.2f}, luma {ml:.2f}' + (' above the empty stage' if base else '')
    return not why, (f'HOUSEENTRY robonuggets panel {pid!r}: no move ({mv:.1f} px), frame 1 detail {s1:.2f} of rest (< {RN_SOFT}), frame {sh} vs rest {d:.2f}/255'
                     f'{tail}' + (' | FAIL ' + '; '.join(why) if why else ' (his entry: blur + fade in, sharp by 0.2 s, no slide, no zoom)'))


def chk_entry_rn_stage(E, entry, frames):
    """HOUSEENTRY "robonuggets" on HIS MEASURED VISIT (board-stunning 2026-11-05, robonuggets-timing.json "board": C = the hard cut to the EMPTY
    dark stage, the board fades in blurred from frame "in", ... fades out to the empty stage after frame "gone", the cut). Declared with
    "in" (the first frame the board shows), "gone" (the last), "region" [x0, y0, x1, y1] full px (a part of the board the stage texture never
    reaches: the stage's own moving texture is not the board's blur) and "stage" [ids that ARE the stage, shown all along]. The same
    chk_entry_rn (no move, blurred first board frame, sharp by "sharp", the out blurs + dims), read on that region with frame 1 = "in" and
    the last frame = "gone"; plus: before "in" and after "gone" every non-stage element is at opacity 0 (the empty stage)."""
    i0, g = int(entry['in']), int(entry['gone']); n = len(frames); st = set(entry.get('stage', [])) | {entry.get('panel')}; why = []
    if not (0 < i0 < g < n): return False, f'HOUSEENTRY robonuggets (stage): frames in {i0} / gone {g} out of order (0 < in < gone < {n})'
    sc = float(entry.get('scale') or 1920.0 / frames[0].shape[1]); x0, y0, x1, y1 = [int(round(c / sc)) for c in entry.get('region', [0, 0, 1920, 1080])]
    keep = [0] + list(range(i0, g + 1)); F = [frames[f][y0:y1, x0:x1] for f in keep]
    E2 = {k: {**e, 'box': [e['box'][f] for f in keep], 'opacity': [e['opacity'][f] for f in keep]} for k, e in E.items()}
    m = lambda f: f - i0 + 1
    e2 = {**entry, 'sharp': m(int(entry['sharp'])), 'rest': m(int(entry['rest'])), 'out': None if entry.get('out') is None else m(int(entry['out']))}
    if g + 1 < n: e2['base'] = float(frames[g + 1][y0:y1, x0:x1][..., :3].mean())   # what stays when the screen is gone never dims: the dim is read above it
    ok, msg = chk_entry_rn(E2, e2, F)
    shown = [(k, f) for k, e in E.items() if k not in st and not k.startswith('text:') for f in list(range(i0)) + list(range(g + 1, n)) if e['opacity'][f] > 0.01]
    if shown: why.append(f'the stage is not empty before frame {i0} / after {g}: {shown[:4]} (his empty dark stage)')
    return ok and not why, (f'(stage visit: board frames {i0}-{g} on region {entry.get("region")}, frames renumbered from 1) ' + msg + (' | FAIL ' + '; '.join(why) if why else ''))


def matte_tex(fr, box, skips, scale=2, inset=0.12, pad=6):
    """the fine texture inside box (full-size px) on one half-size frame: std of luma minus its 5x5 mean (0-255), skip boxes left out.
    None when too little face is left to judge."""
    l = fr[..., :3].astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)
    k = 5; pad_ = np.pad(l, k // 2, mode='edge'); c = np.cumsum(np.cumsum(pad_, 0), 1); c = np.pad(c, ((1, 0), (1, 0)))
    mean = (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k); hp = l - mean
    h, w = l.shape; m = np.zeros((h, w), bool)
    bw, bh = box[2] - box[0], box[3] - box[1]
    x0, y0, x1, y1 = [int(round(v / scale)) for v in (box[0] + inset * bw, box[1] + inset * bh, box[2] - inset * bw, box[3] - inset * bh)]
    m[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
    for s in skips:
        a0, b0, a1, b1 = [int(round(v / scale)) for v in (s[0] - pad, s[1] - pad, s[2] + pad, s[3] + pad)]
        m[max(0, b0):max(0, b1), max(0, a0):max(0, a1)] = False
    if m.sum() < 200: return None
    return float(hp[m].std())


def chk_matte(E, mattes, frames, scale=2):
    """every declared face is a clean matte fill on every frame it is shown from "from" (see the docstring, MATTE)."""
    bad, txt = [], []
    for M in mattes:
        nm = M.get('name', M.get('element')); e = E.get(M.get('element')); sk = [E[i] for i in M.get('skip', []) if i in E]
        if e is None: bad.append(f'{nm}: element {M.get("element")!r} not in the manifest'); continue
        rw = e['box'][-1][2] - e['box'][-1][0]; worst = (0.0, None); n_ = 0
        for f in range(int(M.get('from', 0)), min(len(frames), len(e['box']), int(M.get('until', 10 ** 9)))):
            b = e['box'][f]
            if e['opacity'][f] <= 0.5 or (b[2] - b[0]) < 0.5 * rw: continue
            # a face turning in perspective is a trapezoid: its box is the NEAR edge's height, the far edge about as much shorter than the
            # rest height (her calm flip swing, 2026-11-11: near edge 1.25x). Judge the rectangle inside the trapezoid, never the stage corners
            # and the slanted edges the box takes in (they read as texture 12.4 on a clean card).
            rh = e['box'][-1][3] - e['box'][-1][1]; bh = b[3] - b[1]
            if bh > rh + 2:
                cy, hh = (b[1] + b[3]) / 2, max(2, 2 * rh - bh) / 2; b = [b[0], cy - hh, b[2], cy + hh]
            t = matte_tex(frames[f], b, [s['box'][f] for s in sk if s['opacity'][f] > 0.05], scale, M.get('inset', 0.12))
            if t is None: continue
            n_ += 1
            if t > worst[0]: worst = (round(t, 2), f)
        txt.append(f'{nm} texture worst {worst[0]} at frame {worst[1]} over {n_} frames')
        if not n_: bad.append(f'{nm}: no frame where the face is shown to judge')
        elif worst[0] > MATTE_MAX: bad.append(f'{nm}: texture {worst[0]} > {MATTE_MAX} at frame {worst[1]} (a dot layer or a pattern on a face that must be matte)')
    return not bad, 'MATTE ' + '; '.join(txt) + f' (<= {MATTE_MAX})' + (' | FAIL ' + '; '.join(bad) if bad else '')


# ------------------------------------------------------------------ BOARDKPI + STAGE: the lit card as stunning as his (board-stunning 2026-11-05)
# Her note, word for word: «I noticed that he has some more intense effect on one card. Can we do the same? ... make us as stunning as his»;
# his 4 visits measured in projects/_chapter-levels-study/anim/board-stunning/KPIS.md (kpis.json "gate"). The levels kit's anim_gates.kpi()
# runs that folder's measure.measure() on the MP4 and hands the numbers here (the judge is pure: a test feeds it numbers).
BOARD_KPI = dict(dim=(-45.0, -30.0), litratio=1.75, littext=1.5, rim_px=(3, 6), rim_s=50.0, rim_v=85.0, rim_hue=15.0, halo=(15.0, 40.0),
                 d50=(18, 45), d10=(35, 70), onelit=0.6, scale=(1.03, 1.07), overshoot=1.0, flip=(0.30, 0.42), edge=(0.50, 0.66), dim_after=0.12)
STAGE_KPI = dict(contrast=12.0, dots_per_100k=100.0, motion=20.0)


def chk_board_kpi(M, hue_deg, fps=25, K=BOARD_KPI):
    """BOARDKPI on measure()'s dict M (+ M['onelit_ratio'] = the brightest other tile's rim band / the lit card's): DIM (amount, from the
    edge-on frame, 90 % by landing + 0.12 s), LITRATIO, LITTEXT, RIM (top edge), HALO (top edge), ONELIT, SCALE (+ overshoot), FLIP (visible
    span, edge-on share). Returns (ok, line, {kpi: (value, ok)})."""
    r = {}; L = lambda x: x if x is not None else float('nan')
    r['DIM'] = (M['dim_others_pct'], K['dim'][0] <= M['dim_others_pct'] <= K['dim'][1] and M.get('dim_10_f') is not None and M.get('dim_90_f') is not None
                and M['dim_10_f'] >= M['edge_on_f'] and M['dim_90_f'] <= M['rot_f'][1] + round(K['dim_after'] * fps))
    others = [t['p95_luma'] for t in M.get('rest_done', []) + M.get('rest_future', [])]
    lr = M['rest_cur']['mean_luma'] / max(1e-6, M['others_rest_mean']); r['LITRATIO'] = (round(lr, 2), lr >= K['litratio'])
    lt = M['rest_cur']['p95_luma'] / max(1e-6, max(others) if others else 1e9); r['LITTEXT'] = (round(lt, 2), lt >= K['littext'])
    rim = next((x for x in M.get('rims', []) if x['side'] == 'top'), None)
    dh = min(abs(rim['hue'] - hue_deg), 360 - abs(rim['hue'] - hue_deg)) if rim else 999
    r['RIM'] = ((rim['width_px'], rim['sat'], rim['val'], rim['hue']) if rim else None, bool(rim) and K['rim_px'][0] <= rim['width_px'] <= K['rim_px'][1]
                and rim['sat'] >= K['rim_s'] and rim['val'] >= K['rim_v'] and dh <= K['rim_hue'])
    # the halo is read on the side with the most free stage (a top-row card in a tight grid has ~36 px above it): its d10 must be in range,
    # or, only when that side's free stage ends before K d10's upper bound, still above 10 % at the end of it (named "beyond <reach> px")
    gs = {x['side']: x for x in M.get('glows', [])}; g = gs.get('top')   # top first; a top with < 30 px of stage: the wider of left / right (never
    if g is None or g['reach'] < 30:                                         # the bottom: the card's drop shadow sits there)
        g = max([gs[k] for k in ('left', 'right') if k in gs] + ([g] if g else []), key=lambda x: x['reach'], default=None)
    d10ok = bool(g) and ((g['d10'] is not None and K['d10'][0] <= g['d10'] <= K['d10'][1]) or (g['d10'] is None and g['reach'] < K['d10'][1]))
    r['HALO'] = ((g['side'], g['excess_at_rim'], g['d50'], g['d10'] if g['d10'] is not None else f'beyond {g["reach"]} px') if g else None,
                 bool(g) and K['halo'][0] <= g['excess_at_rim'] <= K['halo'][1] and g['d50'] is not None and K['d50'][0] <= g['d50'] <= K['d50'][1] and d10ok)
    ol = M.get('onelit_ratio'); r['ONELIT'] = (ol, ol is not None and ol < K['onelit'] and r['RIM'][1] and r['HALO'][1])
    r['SCALE'] = ((M['rest_scale'], M['overshoot_pct']), K['scale'][0] <= M['rest_scale'] <= K['scale'][1] and M['overshoot_pct'] <= K['overshoot'])
    sp = M['rot_f'][1] - M['rot_f'][0]; ed = (M['edge_on_f'] - M['rot_f'][0]) / sp if sp else 0.0
    r['FLIP'] = ((M['rot_s'], round(ed, 2)), K['flip'][0] <= M['rot_s'] <= K['flip'][1] and K['edge'][0] <= ed <= K['edge'][1])
    bad = [k for k, v in r.items() if not v[1]]
    return not bad, 'BOARDKPI ' + '; '.join(f'{k} {v[0]}' for k, v in r.items()) + (' | FAIL ' + ', '.join(bad) if bad else ' (his KPIs, board-stunning/KPIS.md)'), r


def _mm(a, k, fn):
    """k x k min / max filter (numpy only, separable, edge-padded)."""
    from numpy.lib.stride_tricks import sliding_window_view as sw
    p = k // 2; a = np.pad(a, p, mode='edge'); return fn(sw(fn(sw(a, k, axis=0), axis=-1), k, axis=1), axis=-1)


def chk_stage(frames, tiles, fps=25, step=5, title_y=260, pad=40, K=STAGE_KPI):
    """STAGE: the board's background texture on the stage (outside every tile + pad, below the title), RGB frames of the hold (numpy only):
    the texture's median contrast (white top-hat 9 px, its pixels > 2 luma) <= K contrast; no dot grid: ISOLATED peaks (a local max of the
    top-hat > 4 whose square ring 3-7 px out stays < 2: a dot, never a line, which runs on through the ring) fewer than K dots_per_100k
    per 100k stage px (his halftone ~720); the texture never slides: phase correlation of the top-hat between frames `step` apart <= K motion
    px/s (his dots <= 0.3 px/s; only the field's edge may move). An empty stage passes (no texture)."""
    Lf = lambda fr: fr[..., :3].astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)
    h, w = frames[0].shape[:2]; m = np.ones((h, w), bool); m[:title_y] = False
    for b in tiles: m[max(0, int(b[1]) - pad):int(b[3]) + pad, max(0, int(b[0]) - pad):int(b[2]) + pad] = False
    th = lambda fr: (lambda l: l - _mm(_mm(l, 9, np.min), 9, np.max))(Lf(fr))
    t0 = th(frames[0]); px = (t0 > 2) & m; con = float(np.median(t0[px])) if px.sum() > 50 else 0.0
    t5 = _mm(t0, 5, np.max); pk = (t0 > 4) & (t0 >= t5) & m; ys, xs = np.where(pk); iso = np.ones(len(ys), bool)
    for dy in (-5, 0, 5):   # the square ring 3-7 px round the peak (8 blocks of the 5 x 5 max): a dot is alone there, a line runs through it
        for dx in (-5, 0, 5):
            if dy or dx: iso &= t5[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)] < 2
    dots = float(iso.sum()) / max(1, m.sum()) * 1e5
    def shift(a, b_):
        A = np.fft.fft2(a); B = np.fft.fft2(b_); R = B * np.conj(A); R /= np.abs(R) + 1e-9; c = np.abs(np.fft.ifft2(R)); y, x = np.unravel_index(np.argmax(c), c.shape)
        return (x - w if x > w // 2 else x), (y - h if y > h // 2 else y)
    mv = 0.0
    for k in range(step, len(frames), step):
        dx, dy = shift(t0 * m, th(frames[k]) * m); mv = max(mv, math.hypot(dx, dy) * fps / k)
    ok = con <= K['contrast'] and dots < K['dots_per_100k'] and mv <= K['motion']
    return ok, (f'STAGE texture contrast {con:.1f} luma (<= {K["contrast"]}), isolated dots {dots:.1f} / 100k px (< {K["dots_per_100k"]}: no dot grid), '
                f'texture slide {mv:.1f} px/s (<= {K["motion"]})' + ('' if ok else ' | FAIL'))


def audio(mp4, sr=48000):
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', mp4, '-vn', '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'], capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def onsets(a, sr=48000, gap=0.15, rel=0.2):
    if not len(a) or np.abs(a).max() < 1e-6: return []
    env = np.convolve(np.abs(a), np.ones(240) / 240, 'same'); ab = (env > rel * env.max()).astype(int); on = np.where(np.diff(ab) == 1)[0]; m = []
    for i in on:
        if not m or (i - m[-1]) / sr > gap: m.append(i)
    return [i / sr for i in m]


# NAMED EXCEPTIONS to the -9.8 dBFS cue cap. ONE entry each, carrying her words and date; a cue opts in with "cap": "<key>" in the manifest.
# The excepted cue's window (its frame -tol .. +EXC_WIN s) is judged by the FILE's stereo true peak (ffmpeg ebur128 peak=true, after the
# AAC encode: no clipping, <= tp_max dBTP); everything outside those windows keeps the old mono cap. An unknown key fails.
CUE_CAP_EXCEPTIONS = {
    'board-click-his-level': dict(tp_max=-1.0, date='2026-11-06', her='«yes match his»',
        why='the levels board card click (levels-kit anim/board.py CUE_DB) at his tick\'s relation to the voice: his peak +14.7 dB over '
            'his voice loudness (10 board visits, projects/_chapter-levels-study/anim/click-level/); her question: raise the sound limit '
            'so the card click is as loud as his? Only this click; every other sound keeps -9.8 dBFS.'),
}
EXC_WIN = 0.25


def true_peak(mp4):
    """the file's stereo true peak in dBTP (ffmpeg ebur128 peak=true), read on the decoded final file."""
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'info', '-i', mp4, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'], capture_output=True, text=True)
    m = re.findall(r'True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf)', r.stderr)
    return float(m[-1]) if m and m[-1] != '-inf' else -120.0


def chk_cues(mp4, man, fps, tol=2, peak_max=-9.8):
    a = audio(mp4); cs = sorted(man.get('cues', []), key=lambda c: c['frame']); want = [c['frame'] / fps for c in cs]
    got = onsets(a)
    for c in cs:   # a continuous sound (a draw-on scribble, a whoosh bed) with "until": its own onsets inside it count once
        if 'until' in c:
            t0, t1 = c['frame'] / fps, c['until'] / fps; inside = [g for g in got if t0 - tol / fps <= g <= t1]
            got = sorted([g for g in got if g not in inside] + inside[:1])
    exc = [c for c in cs if c.get('cap')]; bad = [c['cap'] for c in exc if c['cap'] not in CUE_CAP_EXCEPTIONS]
    keep = np.ones(len(a), bool)
    for c in exc:
        if c['cap'] in CUE_CAP_EXCEPTIONS: keep[max(0, int((c['frame'] - tol) / fps * 48000)):int((c['frame'] / fps + EXC_WIN) * 48000)] = False
    rest = a[keep]; pk = 20 * math.log10(np.abs(rest).max() + 1e-9) if len(rest) else -120
    ok = len(got) == len(want) and all(abs(g - w) <= tol / fps for g, w in zip(got, want)) and pk <= peak_max and not bad
    msg = f'CUES onsets {[round(g, 3) for g in got]} s vs declared {[round(w, 3) for w in want]} s (+-{tol} frames, one each), peak ' + (f'{pk:.1f} dBFS' if pk > -150 else 'silent') + f' (<= {peak_max})'
    if exc:
        tp = true_peak(mp4); lim = min([CUE_CAP_EXCEPTIONS[c['cap']]['tp_max'] for c in exc if c['cap'] in CUE_CAP_EXCEPTIONS] or [-120.0])
        ok = ok and tp <= lim
        msg += (' outside the excepted cue' + ('s' if len(exc) > 1 else '') + f'; excepted {[c["cap"] for c in exc]}' + (f' UNKNOWN {bad}' if bad else '')
                + f': file true peak {tp:.2f} dBTP (<= {lim})')
    return ok, msg


# ------------------------------------------------------------------ run
def mask_live(frames, live, scale=2):
    """real footage (her camera card, a recording) declared in the manifest's "live": flat black on every frame, so footage that moves
    is never read as an animation that does not hold. Only the picture checks that judge motion and ink see the masked frames."""
    fr = np.array(frames); n, h, w = fr.shape[:3]
    for L in live:
        for f, b in enumerate(track(L['box'], n)):
            x0, y0 = max(0, int(b[0] // scale)), max(0, int(b[1] // scale)); x1, y1 = min(w, int(-(-b[2] // scale))), min(h, int(-(-b[3] // scale)))
            if x1 > x0 and y1 > y0: fr[f, y0:y1, x0:x1] = 0
    return fr


# ------------------------------------------------------------------ declared push (a slow push / drift the design wants: her «SCREENSHOTS MOVE»)
def pushes(man, n, size):
    """the manifest's "push" list -> per-frame scale / offset / origin / box (full-size px). No "box" = the whole frame."""
    W, H = size; out = []
    for k, p in enumerate(man.get('push') or []):
        bx = track(p['box'], n) if p.get('box') is not None else [[0, 0, W, H]] * n
        org = track(p['origin'], n) if p.get('origin') is not None else [[(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] for b in bx]
        out.append({'name': p.get('name', f'push {k}'), 'whole': p.get('box') is None, 'box': bx, 'origin': org,
                    'scale': [float(v) for v in track(p.get('scale', 1.0), n)], 'offset': track(p.get('offset', [0, 0]), n),
                    'max_rate': p.get('max_rate'), 'max_total': p.get('max_total', 5.0), 'source': (p.get('source') or '').strip(),
                    'elements': p.get('elements')})
    return out


def push_curve(P):
    """the push as one number per frame, in % of its box: scale change + offset as a share of the box width."""
    w0 = max(1.0, P['box'][0][2] - P['box'][0][0])
    return [100 * (s - 1) + 100 * math.hypot(o[0], o[1]) / w0 for s, o in zip(P['scale'], P['offset'])]


def chk_push(PS, fps, share=0.6, jerk=0.5):
    """each declared push is MEASURED against its own numbers: a source and a max_rate from the lane's approved spec (none = FAIL),
    the peak rate <= max_rate %/s, the total <= max_total % (her max 5 %), no frame > 60 % of the change (a push never starts or stops
    in a jump) and a steady velocity (no frame-to-frame velocity step > 50 % of the median moving speed inside the push: a stutter, a
    stop-and-go or a kick is jerk)."""
    if not PS: return True, 'PUSH none declared'
    bad, txt = [], []
    for P in PS:
        c = push_curve(P); v = [(c[f] - c[f - 1]) * fps for f in range(1, len(c))]; tot = max(c) - min(c)
        rate = max([abs(x) for x in v] or [0.0]); mov = [f for f, x in enumerate(v) if abs(x) > 1e-6]
        steps = [abs(x) / fps for x in v]; big = max(steps or [0.0]) / tot if tot > 1e-9 else 0.0
        jr = 0.0
        if len(mov) >= 3:
            seg = v[mov[0]:mov[-1] + 1]; med = float(np.median([abs(x) for x in seg])) or 1e-9
            jr = max(abs(seg[i] - seg[i - 1]) for i in range(1, len(seg))) / med
        why = []
        if not P['source']: why.append('no source for its rate')
        if not isinstance(P['max_rate'], (int, float)): why.append('no max_rate')
        elif rate > P['max_rate'] + 1e-6: why.append(f'rate {rate:.2f} %/s > {P["max_rate"]}')
        if tot > P['max_total'] + 1e-6: why.append(f'total {tot:.2f} % > {P["max_total"]}')
        if big > share: why.append(f'one frame holds {big:.0%} of the push')
        if jr > jerk: why.append(f'jerky: velocity step {jr:.2f} x the median speed')
        txt.append(f'{P["name"]} rate {rate:.2f} %/s (<= {P["max_rate"]}), total {tot:.2f} % (<= {P["max_total"]}), largest frame {big:.0%}, jerk {jr:.2f}')
        if why: bad.append(f'{P["name"]}: ' + ', '.join(why))
    return not bad, 'PUSH ' + '; '.join(txt) + (' | FAIL ' + '; '.join(bad) if bad else f' (each within its own declared numbers, no jump, no jerk)')


def unpush_frames(frames, PS, scale=2):
    """HOLD and CREEP judge the picture with the declared push taken out: a whole-frame push is undone by its inverse affine per frame
    (a band as wide as the largest push is left out at the border, where an un-scaled frame has no picture); a push on a box is masked
    flat (its content is judged by PUSH and by its elements' tracks), so every move outside the pushed box still counts."""
    from PIL import Image
    fr = np.array(frames); n, h, w = fr.shape[:3]
    for P in PS:
        if not P['whole']:
            # the UNION of the box over the clip (a push moves its box <= its 5 %), padded by one 8x8 block of the half-size read: a mask
            # that followed the box would move its own edge 1 px a frame and read as motion (measured, Skool card «The Rules» 2026-11-05:
            # 8 blocks at 4.3-4.8/255 along the sprite's edge, the hold cut to 0.20 s)
            u = [min(b[0] for b in P['box']) - 16, min(b[1] for b in P['box']) - 16, max(b[2] for b in P['box']) + 16, max(b[3] for b in P['box']) + 16]
            fr = mask_live(fr, [{'box': u}], scale); continue
        for f in range(n):
            s = P['scale'][f]; (cx, cy), (ox, oy) = P['origin'][f], P['offset'][f]
            if abs(s - 1) < 1e-9 and abs(ox) < 1e-9 and abs(oy) < 1e-9: continue
            cx, cy, ox, oy = cx / scale, cy / scale, ox / scale, oy / scale
            fr[f] = np.asarray(Image.fromarray(fr[f]).transform((w, h), Image.AFFINE, (s, 0, cx * (1 - s) + ox, 0, s, cy * (1 - s) + oy), Image.BILINEAR))
        m = max([abs(s - 1) for s in P['scale']] + [0.0]); bx = int(math.ceil(m * w / 2 + max(abs(o[0]) for o in P['offset']) / scale)) + 2
        by = int(math.ceil(m * h / 2 + max(abs(o[1]) for o in P['offset']) / scale)) + 2
        fr[:, :by] = 0; fr[:, h - by:] = 0; fr[:, :, :bx] = 0; fr[:, :, w - bx:] = 0
        # undoing a scale resamples the picture: a hard edge re-sampled twice reads up to 13/255 on its 8x8 block with nothing moving
        # (measured, test t_push, no codec). A 1.5 px blur on EVERY frame takes that down to 3.7/255; a real 1 px shift still reads 27/255.
        from PIL import ImageFilter
        fr = np.stack([np.asarray(Image.fromarray(x).filter(ImageFilter.GaussianBlur(1.5))) for x in fr])
    return fr


def unpush_elements(E, PS):
    """element boxes with the push taken out (for the settle time only; FIT and EDGE judge the boxes as drawn): a whole-frame push carries
    every element, a box push the ids it lists, else every element whose centre lies in the pushed box on the first frame."""
    if not PS or not E: return E
    out = {i: dict(e, box=[list(b) for b in e['box']]) for i, e in E.items()}
    for P in PS:
        b0 = P['box'][0]
        ids = P['elements'] if P['elements'] is not None else list(E) if P['whole'] else ([i for i, e in E.items() if b0[0] <= (e['box'][0][0] + e['box'][0][2]) / 2 <= b0[2] and b0[1] <= (e['box'][0][1] + e['box'][0][3]) / 2 <= b0[3]])
        for i in ids:
            if i not in out: continue
            for f, b in enumerate(out[i]['box']):
                s = P['scale'][f]; (cx, cy), (ox, oy) = P['origin'][f], P['offset'][f]
                out[i]['box'][f] = [(b[0] - ox - cx) / s + cx, (b[1] - oy - cy) / s + cy, (b[2] - ox - cx) / s + cx, (b[3] - oy - cy) / s + cy]
            out[i]['carried'] = True
    return out


# ------------------------------------------------------------------ RNTIMING: the levels screens copy RoboNuggets' measured frames (±1)
# Her decision 2026-11-05, word for word: «identical as robo nuggets transitions and sound 100% identical»; «If we copied from him, then copy
# entirely». His table: library/references/jay-robonuggets/nIgKOAe3dxs/robonuggets-timing.json (f25 values per screen, relative to each
# screen's frame 0). Optional manifest field
#   "rn": {"screen": "title" | "stairs" | "mountain" | ..., "tol": 1, "source": <json path, default his table>,
#          "beats": [{"name", "his": "<dotted path in that screen, e.g. inner.0 or entry.glow_rises>",
#                     "element": "<id>", "what": "top|bottom|left|right|width|height|opacity"  |  "region": [x0, y0, x1, y1] (mean luma on the MP4),
#                     "dir": "up" | "down" (optional: only runs of that sign), "edges": "both" | "from" | "to" (default both)}],
#          "exit": {"his": "<dotted path>", "kind": "cut"},   # our clip ends (hard cut after the last frame) on his cut frame
#          "out": <frame>,                                     # optional: a declared exit motion from this frame (HOLD / CREEP read before it)
#          "cues": "on-beat"}                                  # every manifest cue sits on a declared beat's first or last frame (±tol)
#   RNTIMING each beat's motion is MEASURED on the track (or the region of the MP4) as runs of frame-to-frame change (one sign per run): the
#         run that overlaps his window most must start on his "from" and end on his "to" within ±tol frames; the exit cut must be his cut ±tol;
#         a beat with no motion near his window, an unknown path or an exit off his frame FAILS. Reports the worst frame error.
RN_TIMING = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'library', 'references', 'jay-robonuggets', 'nIgKOAe3dxs', 'robonuggets-timing.json')
RN_EPS = {'opacity': 0.01, 'region': 0.6}   # box edges: 0.5 px; the region's mean luma: 0.6 (H.264 noise on a still is ~0.3)


def rn_his(table, screen, path):
    """his (from, to) in f25 for a dotted path ('inner.0', 'entry.glow_rises', 'exit_A.cut'); a single point -> (f, f)."""
    v = table[screen]
    for k in path.split('.'):
        v = v[int(k)] if isinstance(v, list) else v[k]
    if isinstance(v, dict) and 'from' in v: return int(v['from']['f25']), int(v['to']['f25'])
    if isinstance(v, dict) and 'f25' in v: return int(v['f25']), int(v['f25'])
    raise KeyError(f'{screen}.{path} has no f25 value')


def rn_runs(vals, eps):
    """maximal runs of consecutive changing frames of one sign: [(first changed frame, last changed frame, sign)]."""
    out = []; cur = None
    for f in range(1, len(vals)):
        d = vals[f] - vals[f - 1]; s = (d > eps) - (d < -eps)
        if s and cur and cur[2] == s and cur[1] == f - 1: cur[1] = f
        else:
            if cur: out.append(tuple(cur))
            cur = [f, f, s] if s else None
    if cur: out.append(tuple(cur))
    return out


def rn_series(E, b, frames, scale):
    if 'region' in b:
        x0, y0, x1, y1 = [int(round(c / scale)) for c in b['region']]
        return [float((fr[y0:y1, x0:x1, :3].astype(np.float32) @ np.array([.2126, .7152, .0722], np.float32)).mean()) for fr in frames], RN_EPS['region']
    e = E[b['element']]; w = b.get('what', 'top')
    if w == 'opacity': return list(e['opacity']), RN_EPS['opacity']
    ix = {'left': 0, 'top': 1, 'right': 2, 'bottom': 3}
    if w in ix: return [bx[ix[w]] for bx in e['box']], 0.5
    if w == 'width': return [bx[2] - bx[0] for bx in e['box']], 0.5
    if w == 'height': return [bx[3] - bx[1] for bx in e['box']], 0.5
    raise KeyError(f'what={w!r}')


def chk_rn(E, rn, frames, scale, n, cues=()):
    """RNTIMING (see the comment block above)."""
    try:
        table = json.load(open(rn.get('source') or RN_TIMING))
    except Exception as ex:
        return False, f'RNTIMING his table unreadable: {ex}'
    sc = rn.get('screen'); tol = int(rn.get('tol', 1)); why = []; rows = []; worst = 0; edges_all = []
    if sc not in table: return False, f'RNTIMING screen {sc!r} not in his table'
    for b in rn.get('beats', []):
        nm = b.get('name', b.get('his'))
        try:
            hf, ht = rn_his(table, sc, b['his']); vals, eps = rn_series(E, b, frames, scale)
        except (KeyError, IndexError, TypeError) as ex:
            why.append(f'{nm}: {ex}'); continue
        runs = [r for r in rn_runs(vals[:n], eps) if not b.get('dir') or r[2] == (1 if b['dir'] == 'up' else -1)]
        ov = [(min(r[1], ht + tol) - max(r[0], hf - tol), r) for r in runs]; ov = [o for o in ov if o[0] >= 0]
        if not ov: why.append(f'{nm}: no motion near his frames {hf}-{ht} (runs {[r[:2] for r in runs][:6]})'); continue
        ed = b.get('edges', 'both')   # one edge declared (a bounce's up run vs its landing): the overlapping run whose THAT edge is nearest his
        r = (min(ov, key=lambda o: abs(o[1][0] - hf))[1] if ed == 'from' else min(ov, key=lambda o: abs(o[1][1] - ht))[1] if ed == 'to' else max(ov, key=lambda o: o[0])[1])
        err = max(abs(r[0] - hf) if ed in ('both', 'from') else 0, abs(r[1] - ht) if ed in ('both', 'to') else 0)
        worst = max(worst, err); rows.append(f'{nm} {r[0]}-{r[1]} vs his {hf}-{ht}'); edges_all += [r[0], r[1]]
        if err > tol: why.append(f'{nm}: ours frames {r[0]}-{r[1]}, his {hf}-{ht} (off {err} > {tol})')
    ex = rn.get('exit')
    if ex:
        try:
            hf, ht = rn_his(table, sc, ex['his']); cut = ht if hf == ht else ht + 1
            err = abs(n - cut); worst = max(worst, err); rows.append(f'exit cut after {n} frames vs his {cut}')
            if err > tol: why.append(f'exit: our hard cut after {n} frames, his at {cut} (off {err} > {tol})')
        except (KeyError, IndexError, TypeError) as e_:
            why.append(f'exit: {e_}')
    if rn.get('cues') == 'on-beat':
        for c in cues:
            d = min([abs(c['frame'] - x) for x in edges_all] or [99])
            if d > tol: why.append(f'cue {c.get("name")!r} on frame {c["frame"]} sits on no copied beat (nearest {d} frames)')
    if not rn.get('beats') and not ex: why.append('no beats and no exit declared')
    return not why, f'RNTIMING {sc}: {len(rows)} beats vs his f25 table, worst {worst} frame(s) (tol {tol}): ' + '; '.join(rows)[:900] + (' | FAIL ' + '; '.join(why) if why else '')



# ------------------------------------------------------------------ JELLY (2026-11-05): a hop is a body with physics, never a rigid box
JELLY_KPI = dict(drop=6.0, stop=1.0, big=40.0, small=12.0, squash=1.15, hold=1.06, stretch=0.97, small_squash=1.04, rise=4.0, antic=1.04, size=420, ar=(0.3, 2.0))   # 0.3: a standing figure (the stairs «You», w/h ~0.4) is a body too (2026-11-05)


def chk_jelly(E, cuts=(), skip=(), K=JELLY_KPI):
    out, bad, n_l = [], [], 0
    for i, e in (E or {}).items():
        if i in skip or e['kind'] != 'object': continue   # "cuts" (POP's one-frame waiver) does NOT waive the physics
        b = np.asarray(e['box'], np.float32); op = np.asarray(e['opacity'], np.float32)
        if b.ndim != 2 or len(b) < 6: continue
        w, h = b[:, 2] - b[:, 0], b[:, 3] - b[:, 1]; bot = b[:, 3]; n = len(b)
        if (h <= 1).any(): continue
        v = np.diff(bot, prepend=bot[0]); still = np.abs(v) < 0.5
        rest_i = [f for f in range(n) if still[f] and op[f] > 0.5 and not e['off'][f]]
        if not rest_i: continue
        rar = float(np.median((w / h)[rest_i])); rw, rh = float(np.median(w[rest_i])), float(np.median(h[rest_i]))
        if max(rw, rh) > K['size'] or not (K['ar'][0] <= rar <= K['ar'][1]): continue
        a = (w / h) / rar
        for L in range(2, n):
            if not (v[L - 1] >= K['drop'] and v[L] <= K['stop'] and op[L] > 0.5): continue
            f0 = L - 1
            while f0 > 0 and v[f0] > 0.5: f0 -= 1
            fall = float(bot[L - 1] - bot[f0]) + float(max(v[L], 0)); n_l += 1
            sq = a[max(0, L - 1):L + 3]; held = int((a[max(0, L - 1):L + 4] >= K['hold']).sum())
            if fall >= K['big']:
                st = float(a[max(0, L - 4):L].min()); ov = float(a[L + 1:L + 9].min()) if L + 1 < n else 9
                ok = float(sq.max()) >= K['squash'] and held >= 2 and st <= K['stretch'] and ov <= K['stretch']
                m = f'{i} lands f{L} (fall {fall:.0f} px): squash {float(sq.max()):.2f} held {held} f, fall stretch {st:.2f}, jelly settle {ov:.2f}'
            elif fall >= K['small']:
                ok = float(sq.max()) >= K['small_squash']; m = f'{i} small landing f{L} (fall {fall:.0f} px): squash {float(sq.max()):.2f}'
            else: continue
            (out if ok else bad).append(m)
        for T in range(3, n):
            if still[T - 3:T].all() and -v[T] >= K['rise'] and op[T] > 0.5 and not e['off'][T]:
                an = float(a[T - 3:T].max()); n_l += 1; m = f'{i} takes off f{T}: anticipation {an:.2f}'
                (out if an >= K['antic'] else bad).append(m)
    if not out and not bad: return True, 'JELLY no hop in the manifest (no landing or take-off of a body)'
    return (not bad), 'JELLY ' + ('; '.join(bad) + ' | ' if bad else '') + f'{len(out)} of {len(out) + len(bad)} hop moments jelly ' + ('(his: squash >= 1.15 over 2 f, stretch <= 0.97 falling and after, crouch >= 1.04 before a take-off)' if bad else '') + ('; ' + '; '.join(out[:4]) if out else '')

# ------------------------------------------------------------------ GROWINPLACE + ATTACHED (her notes 2026-11-09, the dot that slid while it popped)
# «The idea is not to fix this specific dot, but to scope this type of bug properly» / «Can it be a QA that fails and fixes?»
# Judged on the drawn boxes ("local" when the builder took a camera push out), so ANY cause shows: a pixel pivot on an SVG shape, a CSS
# transform-origin, a parent scaling around another point, a badge that is not inside its tile. Runs on a manifest that carries "moving"
# (frames an element is moved on purpose: workflows/hf_trace.py reads them from the GSAP timeline; a builder may write its own).
GIP_RATE, GIP_TOL, ATT_NEAR, ATT_TOL, BIG = 0.5, 2.0, 8.0, 3.0, 0.6
ANAMES = ('top-left', 'top', 'top-right', 'left', 'centre', 'right', 'bottom-left', 'bottom', 'bottom-right')


def _anchors(b):
    b = np.asarray(b, np.float64); x0, y0, x1, y1 = b[..., 0], b[..., 1], b[..., 2], b[..., 3]; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return np.stack([np.stack(p, -1) for p in ((x0, y0), (cx, y0), (x1, y0), (x0, cy), (cx, cy), (x1, cy), (x0, y1), (cx, y1), (x1, y1))], -2)


def _mask(man, i, n, key='moving', tid=None):
    """frames element i is moved on purpose ("moving") or rides something that scales / turns ("rides": [f0, f1, which target])."""
    m = np.zeros(n, bool)
    for iv in (man.get(key) or {}).get(i, []):
        if tid is None or (len(iv) > 2 and iv[2] in tid): m[max(0, int(iv[0])):min(n, int(iv[1]) + 1)] = True
    return m


def _shared_ride(man, a, b, n):
    """frames a and b both ride the SAME scaling / turning thing (two parts of one spinning icon move together by design)."""
    R = man.get('rides') or {}; ta = {iv[2] for iv in R.get(a, []) if len(iv) > 2}; tb = {iv[2] for iv in R.get(b, []) if len(iv) > 2}
    both = ta & tb
    return (_mask(man, a, n, 'rides', both) & _mask(man, b, n, 'rides', both)) if both else np.zeros(n, bool)


def _runs(flags):
    out, a = [], None
    for f, v in enumerate(list(flags) + [False]):
        if v and a is None: a = f
        if not v and a is not None: out.append((a, f - 1)); a = None
    return out


def _geo(E):
    G = {}
    for i, e in E.items():
        b = np.asarray(e.get('local') or e['box'], np.float64); G[i] = (b, np.asarray(e['opacity'], np.float64))
    return G


def growinplace_fails(E, man):
    """an element that changes size (> GIP_RATE px a frame, shown, not declared moving) keeps one of its 9 points within GIP_TOL px over
    the whole growth. A child that only rides its parent's growth (same size ratio, inside it) is the parent's business."""
    if not E: return []
    G = _geo(E); n = len(next(iter(G.values()))[0]); W, H = man.get('size', (1920, 1080)); out = []
    for i, (b, o) in G.items():
        mv = _mask(man, i, n) | _mask(man, i, n, 'rides'); wh = np.stack([b[:, 2] - b[:, 0], b[:, 3] - b[:, 1]], 1)
        dsz = np.r_[0, np.abs(np.diff(wh, axis=0)).max(1)]
        grow = (dsz > GIP_RATE) & (o > 0.05) & np.r_[False, o[:-1] > 0.05] & ~mv & ~np.r_[False, mv[:-1]]
        rr = []
        for a, z in _runs(grow):   # one growth = one report: a back ease's turn (a frame or two of no change) does not split it
            if rr and a - rr[-1][1] <= 3: rr[-1] = (rr[-1][0], z)
            else: rr.append((a, z))
        for a, z in rr:
            f0 = a - 1; fr = np.arange(f0, z + 1)
            if (wh[z] <= 0).any() or wh[z].prod() >= BIG * W * H: continue
            rides = None
            for j, (pb, po) in G.items():
                if j == i or po[z] <= 0.05: continue
                pwh = np.stack([pb[:, 2] - pb[:, 0], pb[:, 3] - pb[:, 1]], 1)
                if (pwh[z] <= 0).any() or not (pb[z, 0] - 2 <= b[z, 0] and pb[z, 1] - 2 <= b[z, 1] and b[z, 2] <= pb[z, 2] + 2 and b[z, 3] <= pb[z, 3] + 2): continue
                if np.abs(wh[fr] / wh[z] - pwh[fr] / pwh[z]).max() < 0.03 and np.abs(pwh[fr] - pwh[z]).max() > GIP_RATE: rides = j; break
            if rides: continue
            A = _anchors(b[fr]); trav = np.linalg.norm(A - A[-1], axis=-1).max(0)
            if trav.min() > GIP_TOL:
                k = int(trav.argmin()); c0 = A[0, 4]; c1 = A[-1, 4]
                out.append({'id': i, 'name': (man.get('names') or {}).get(i, i), 'frames': [int(f0), int(z)], 'fps': man.get('fps', 25), 'travel': {ANAMES[q]: round(float(trav[q]), 1) for q in range(9)},
                            'best': ANAMES[k], 'best_px': round(float(trav[k]), 1), 'from': [round(float(c0[0])), round(float(c0[1]))],
                            'to': [round(float(c1[0])), round(float(c1[1]))], 'size': [round(float(wh[f0].max()), 1), round(float(wh[z].max()), 1)]})
    return out


def attached_fails(E, man):
    """B sits on a point of A (B's centre within ATT_NEAR px of one of A's 9 points where the window starts or ends, B under 60 % of A's area): on every
    frame both are shown (> 0.5) and neither is declared moving, B's centre keeps that offset within ATT_TOL px."""
    if not E: return []
    G = _geo(E); n = len(next(iter(G.values()))[0]); W, H = man.get('size', (1920, 1080)); out = []; seen = set()
    ids = [i for i, (b, o) in G.items() if ((b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])).max() < BIG * W * H]
    MV = {i: _mask(man, i, n) for i in ids}; AN = {i: _anchors(G[i][0]) for i in ids}; PAR = man.get('parents') or {}
    GROW = {}   # B's own growth is GROWINPLACE's to judge (a line drawing on from its end moves its own centre by design)
    for i in ids:
        wh = np.stack([G[i][0][:, 2] - G[i][0][:, 0], G[i][0][:, 3] - G[i][0][:, 1]], 1); GROW[i] = np.r_[False, np.abs(np.diff(wh, axis=0)).max(1) > GIP_RATE]
    CEN = {i: AN[i][:, 4, :] for i in ids}; AREA = {i: (G[i][0][:, 2] - G[i][0][:, 0]) * (G[i][0][:, 3] - G[i][0][:, 1]) for i in ids}
    for bi in ids:
        for ai in ids:
            if ai == bi or (bi in seen) or ai in PAR.get(bi, ()): continue   # B inside A rides A by construction
            ok = (G[bi][1] > 0.5) & (G[ai][1] > 0.5) & ~MV[bi] & ~MV[ai] & ~GROW[bi] & ~_shared_ride(man, ai, bi, n)
            for s, e in _runs(ok):
                if e - s < 1: continue
                # touching where the window starts (then left behind) or where it ends (it slid onto the point): judged from that frame
                ds, de = (np.linalg.norm(AN[ai][t] - CEN[bi][t], axis=-1) for t in (s, e))
                r, d = (s, ds) if ds.min() < de.min() else (e, de); k = int(d.argmin())
                if d[k] > ATT_NEAR or AREA[bi][r] <= 0 or AREA[bi][r] >= 0.6 * AREA[ai][r]: continue
                off = CEN[bi][s:e + 1] - AN[ai][s:e + 1, k]; drift = np.linalg.norm(off - off[r - s], axis=-1); f = int(drift.argmax())
                if drift[f] > ATT_TOL:
                    nm = man.get('names') or {}
                    out.append({'b': bi, 'a': ai, 'b_name': nm.get(bi, bi), 'a_name': nm.get(ai, ai), 'point': ANAMES[k], 'frames': [int(s), int(e)], 'worst_frame': int(s + f), 'drift': round(float(drift[f]), 1),
                                'fps': man.get('fps', 25)}); seen.add(bi); break
    return out


def gip_line(x):
    fps = x.get('fps', 25); a, z = x['frames']
    return (f"GROWINPLACE {x.get('name', x['id'])} grows {x['size'][0]:g} -> {x['size'][1]:g} px on frames {a}-{z} ({a / fps:.2f}-{z / fps:.2f} s) with no point of "
            f"it staying put: its centre travels {x['from']} -> {x['to']}; the stillest point ({x['best']}) moves {x['best_px']} px (<= {GIP_TOL:g}). "
            f"A pop grows where it sits: give it its own pivot (GSAP transformOrigin \"50% 50%\" / svgOrigin at its own centre); hf_trace.py --fix does it")


def att_line(x):
    fps = x.get('fps', 25); a, z = x['frames']
    return (f"ATTACHED {x.get('b_name', x['b'])} sits on the {x['point']} of {x.get('a_name', x['a'])} but drifts {x['drift']} px off it (worst frame {x['worst_frame']}, "
            f"{x['worst_frame'] / fps:.2f} s, while both are shown, frames {a}-{z}; <= {ATT_TOL:g}). What belongs to something stays on it: "
            f"grow it in place, or put it inside {x.get('a_name', x['a'])} so it rides every move and scale of it")


def chk_growinplace(E, man):
    g = growinplace_fails(E, man)
    return (not g, gip_line(g[0]) + (f' (+{len(g) - 1} more)' if len(g) > 1 else '')) if g else (True, f'GROWINPLACE every growing element keeps a point still (<= {GIP_TOL:g} px)')


def chk_attached(E, man):
    a = attached_fails(E, man)
    return (not a, att_line(a[0]) + (f' (+{len(a) - 1} more)' if len(a) > 1 else '')) if a else (True, f'ATTACHED every thing on a point of another stays on it (<= {ATT_TOL:g} px)')


def run(mp4, man=None, no_manifest=False, prev=None, nxt=None, scale=2):
    frames, fps, size = decode(mp4, scale); res = {}
    if man and man.get('live'): frames = mask_live(frames, man['live'], scale)
    hold_from = (man or {}).get('hold_from'); E = elements(man, len(frames)) if man else None
    PS = pushes(man, len(frames), tuple(man.get('size', size))) if man else []
    beat = bool((man or {}).get('beat_cut'))
    held = unpush_frames(frames, PS, scale) if PS else frames
    ent = (man or {}).get('entry'); rn_out = ent.get('out') if isinstance(ent, dict) and ent.get('kind') == 'robonuggets' else None
    if rn_out is None and isinstance((man or {}).get('rn'), dict): rn_out = man['rn'].get('out')   # RNTIMING's declared exit motion (his blur + fade out)
    if rn_out is not None:   # the declared robonuggets exit (blur + dim) is HOUSEENTRY's; HOLD and CREEP read the frames before it
        held = held[:int(rn_out)]
    EH = {i: dict(e, box=e['box'][:int(rn_out)], opacity=e['opacity'][:int(rn_out)]) for i, e in E.items()} if (rn_out is not None and E) else E
    ok, msg, hf = chk_hold(held, fps, hold_from, min_s=0 if beat else 1.2, E=unpush_elements(EH, PS)); res['HOLD'] = (ok, msg + (' [beat_cut: the 1.2 s length waived, settled before the last frame]' if beat else '') + (' [declared push taken out]' if PS else ''))
    res['CREEP'] = chk_creep(held, hf)
    if PS or beat: res['PUSH'] = chk_push(PS, fps)
    res['FLASH'] = chk_flash(mp4)
    GOK = []
    if man and man.get('groups'):
        res['GROUP'] = chk_group(E, man['groups'])[:2]; GOK = chk_group(E, man['groups'])[2]
    res['EDGECLIP'] = chk_edgeclip(frames, skip=group_sides(E, GOK, tuple(man.get('size', size)), len(frames)) if GOK else None)
    if prev: res['JOIN prev'] = chk_join(full_frame(mp4, 'first'), load_png(prev), 'first frame vs --prev still')
    if nxt: res['JOIN next'] = chk_join(full_frame(mp4, 'last'), load_png(nxt), 'last frame vs --next still')
    if man is None:
        skipped = 'FIT, EDGE, ONEEVENT, POP, GHOST, CUES'
        res['MANIFEST'] = (bool(no_manifest), ('--no-manifest: NOT checked: ' if no_manifest else 'no manifest (a FAIL; pass --manifest or --no-manifest): NOT checked: ') + skipped)
        return res
    size = tuple(man.get('size', size))
    res['FIT'] = chk_fit(E, size); res['EDGE'] = chk_edge(group_rest(E, GOK), size); res['POP'] = chk_pop(E, man.get('cuts', []))
    res['GHOST'] = chk_ghost(E, hf, (man.get('build') or {}).get('with')); res['ONEEVENT'] = chk_oneevent(man, E, frames, scale); res['CUES'] = chk_cues(mp4, man, fps)
    if man.get('build'): res['BUILD'] = chk_build(E, man['build'])
    if man.get('entry'): res['HOUSEENTRY'] = (chk_entry_rn_stage if 'in' in man['entry'] else chk_entry_rn)(elements(man, len(frames)), man['entry'], frames) if isinstance(man['entry'], dict) and man['entry'].get('kind') == 'robonuggets' else chk_entry(E, man['entry'], GOK)
    if man.get('matte'): res['MATTE'] = chk_matte(E, man['matte'], frames, scale)
    if man.get('rn'): res['RNTIMING'] = chk_rn(E, man['rn'], frames, scale, len(frames), man.get('cues', []))
    res['JELLY'] = chk_jelly(E, man.get('cuts', []), man.get('jelly_skip', []))
    if man.get('moving') is not None: res['GROWINPLACE'] = chk_growinplace(E, man); res['ATTACHED'] = chk_attached(E, man)
    return res


def report(res, log=print):
    for k, (ok, msg) in res.items(): log(('PASS ' if ok else 'FAIL ') + msg)
    bad = [k for k, (ok, _) in res.items() if not ok]; log('RESULT ' + ('PASS' if not bad else 'FAIL: ' + ', '.join(bad))); return not bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0]); ap.add_argument('mp4'); ap.add_argument('--manifest'); ap.add_argument('--no-manifest', action='store_true')
    ap.add_argument('--prev'); ap.add_argument('--next'); ap.add_argument('--json'); a = ap.parse_args(argv)
    if not os.path.exists(a.mp4): print('no such clip', a.mp4); return 2
    man = json.load(open(a.manifest)) if a.manifest else None
    res = run(a.mp4, man, a.no_manifest, a.prev, a.next); ok = report(res)
    if a.json: json.dump({k: {'ok': v[0], 'msg': v[1]} for k, v in res.items()}, open(a.json, 'w'), indent=1)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
