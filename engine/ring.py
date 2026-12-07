"""ring.py <job>  — her camera-card BORDER, the reference style in her purple (her pick 2026-11-19: "Yes, the reference's style"; measured in
research/forensic-ref/REPORT.md #18, picture 12-camera-border.jpg / mock 13-camera-border-option.jpg).

the reference (Dfpcc9pvFM9, measured): a SOLID 14 px band on the card edge (2 px darker outer line, 10 px band, 2 px darker inner line; the top edge
a little lighter, like light from above), no neon haze, a soft inner shadow over the footage edge, and ONE short WHITE light (80 x 8 px,
soft ends + a small glow) that travels CLOCKWISE round the card at ~420 px/s (a full turn ~6.9 s on her 880x600 card).
Replaced (her note "his is better"): the 7 px neon ring with a long purple hot arc and inside/outside glow (VERSION 1).

Writes ONE seamless loop (a whole turn) of three layers over the strip y = card top - 50 .. 1920, which reel.py composites after her card
footage and BEFORE the head pop (so the band and the light pass behind her head):
  work/ring_norm.mov  RGBA  the band + the white light        -> overlay
  work/ring_mul.mov   RGB   white = no change                -> blend multiply (in gbrp): inner shadow, faint outer edge
  work/ring_scr.mov   RGB   black = no change                -> blend screen   (in gbrp): the light's glow
Cached: re-renders only when the card, the head alpha or this file change (work/ring.json)."""
import json, os, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter

FPS, SPEED, PHASE0 = 30, 420.0, 0.0                 # px/s along the edge (the reference 412-423); the light starts at the top-left end of the top edge
BAND_W, LINE_W = 14.0, 2.0                          # the reference: 12-14 px band, 2 px darker lines on both sides
STREAK_L, STREAK_SOFT = 64.0, 10.0                  # 64 px flat + 10 px soft ends = ~80 px (the reference 80 px)
BAND = np.array([99, 31, 248], np.float32)          # #631FF8, her purple (the reference's band #4c78d7 = his blue)
DARK = np.array([61, 16, 168], np.float32)          # the darker edge lines (the reference #3d70c6 / #4171c6 against #4c78d7)
LIGHT = np.array([138, 92, 255], np.float32)        # the lighter top edge (the reference's top band #85baf2)
SHADOW = np.array([40, 20, 90], np.float32) / 255   # inner shadow tint over her footage edge (the reference: #6b7aba -> his room)
RAD = 28
VERSION = 2

def blur(a, s):        # float 0..1 -> blurred float 0..1
    return np.asarray(Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(s))).astype(np.float32) / 255

G = {}

def setup(card, layer, head_a, y0):
    X0, CT, w, h = card; X1, CB = X0 + w, CT + h
    H = 1920 - y0
    Y, X = np.mgrid[y0:1920, 0:1080].astype(np.float32)
    cx, cy = (X0 + X1) / 2, (CT + CB) / 2
    bx, by = (X1 - X0) / 2, (CB - CT) / 2
    qx, qy = np.abs(X - cx) - bx + RAD, np.abs(Y - cy) - by + RAD
    SD = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - RAD     # 0 on the card edge, < 0 inside
    # arc-length coordinate along the rounded rectangle, clockwise from the top-left end of the top edge
    pts = []
    segs = [((X0 + RAD, CT), (X1 - RAD, CT)), ((X1, CT + RAD), (X1, CB - RAD)), ((X1 - RAD, CB), (X0 + RAD, CB)), ((X0, CB - RAD), (X0, CT + RAD))]
    corners = [(X1 - RAD, CT + RAD, -90), (X1 - RAD, CB - RAD, 0), (X0 + RAD, CB - RAD, 90), (X0 + RAD, CT + RAD, 180)]
    for (a, b), (ccx, ccy, t0) in zip(segs, corners):
        for u in np.linspace(0, 1, 400, endpoint=False): pts.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))
        for th in np.linspace(t0, t0 + 90, 60, endpoint=False): pts.append((ccx + RAD * np.cos(np.radians(th)), ccy + RAD * np.sin(np.radians(th))))
    P = np.array(pts); seg = np.hypot(*np.diff(np.r_[P, P[:1]], axis=0).T); S = np.r_[0, np.cumsum(seg)[:-1]]; per = float(seg.sum())
    # each pixel's arc position = the arc position of its NEAREST edge point (exact on straight edges and corners alike)
    from scipy.spatial import cKDTree
    _, idx = cKDTree(P).query(np.c_[X.ravel(), Y.ravel()])
    spos = (S[idx] / per).reshape(X.shape).astype(np.float32)
    band = np.clip(0.5 - SD, 0, 1) * np.clip(SD + BAND_W + 0.5, 0, 1)                       # SD in [-14, 0]
    lines = np.maximum(np.clip(np.minimum(0.5 - SD, SD + LINE_W + 0.5), 0, 1),               # outer darker line, SD in [-2, 0]
                       np.clip(np.minimum(-(BAND_W - LINE_W) + 0.5 - SD, SD + BAND_W + 0.5), 0, 1))   # inner darker line, SD in [-14, -12]
    top = np.clip(1 - (Y - CT) / 30, 0, 1) * 0.55                                            # the top edge a little lighter
    col = BAND + (LIGHT - BAND) * top[..., None]
    col = col + (DARK - col) * lines[..., None]
    streak_in = np.clip(np.minimum(SD + BAND_W - LINE_W - 0.5, -LINE_W - 0.5 - SD), 0, 1)    # inside the band, between the lines (~9 px)
    inside = np.clip(0.5 - SD, 0, 1)
    ish = 0.38 * np.clip((SD + 28) / 14, 0, 1) * np.clip(-SD - BAND_W + 1, 0, 1)            # inner shadow, 14 px wide, inside the band
    osh = 0.10 * np.exp(-np.maximum(SD, 0) / 3) * (1 - inside)                               # faint outer edge (the reference: barely tinted 4 px)
    mul = (255 * (1 - (ish + osh)[..., None] * (1 - SHADOW))).astype(np.float32)
    G.update(SD=SD, spos=spos, band=band, col=col, streak_in=streak_in, inside=inside, mul=mul, per=per, H=H)

def frame(i):
    n = G['n']; phase = (i / n + PHASE0) % 1
    dpx = (((G['spos'] - phase + 0.5) % 1) - 0.5) * G['per']                                  # px along the edge from the light's centre
    wl = np.clip(1 - (np.abs(dpx) - STREAK_L / 2) / STREAK_SOFT, 0, 1)
    sw = wl * G['streak_in']                                                                  # the white light inside the band
    col = G['col'] + (255 - G['col']) * sw[..., None]
    norm = np.dstack([col, G['band'][..., None] * 255])
    glow = np.clip(blur(sw, 5) * 1.1 + blur(sw, 12) * 0.45, 0, 1) * (0.5 + 0.5 * G['inside'])
    scr = np.repeat((glow * 235)[..., None], 3, -1)
    q = lambda x: np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes()
    return q(norm), q(G['mul']), q(scr)

def main(job):
    job = Path(job); J = json.loads((job / "job.json").read_text())
    card, layer = J["head"]["card"], J["head"].get("layer", [0, 920, 1080, 1000])
    head_a = job / "head_a.mp4"; work = job / "work"; work.mkdir(exist_ok=True)
    y0 = (card[1] - 50) // 2 * 2
    stamp = {"v": VERSION, "card": card, "layer": layer, "y0": y0, "head_a": os.path.getmtime(head_a), "code": os.path.getmtime(__file__)}
    outs = [work / f"ring_{k}.mov" for k in ("norm", "mul", "scr")]
    sj = work / "ring.json"
    if all(o.exists() for o in outs) and sj.exists() and json.loads(sj.read_text()) == stamp:
        print(f"ring: cached (y0 {y0})"); return
    setup(card, layer, head_a, y0)
    H = G['H']; n = int(round(G['per'] / SPEED * FPS)); G['n'] = n                          # one whole turn = one seamless loop
    enc = lambda pf, out: subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", pf, "-s", f"1080x{H}", "-r", str(FPS), "-i", "-",
                                             "-c:v", "png", "-pix_fmt", pf, str(out)], stdin=subprocess.PIPE)
    ps = [enc("rgba", outs[0]), enc("rgb24", outs[1]), enc("rgb24", outs[2])]
    try:
        import multiprocessing as mp
        it = mp.get_context("fork").Pool(min(6, os.cpu_count() or 2)).imap(frame, range(n), chunksize=4)
    except Exception:
        it = map(frame, range(n))
    for fr in it:
        for p, b in zip(ps, fr): p.stdin.write(b)
    for p in ps:
        p.stdin.close(); p.wait()
        if p.returncode: sys.exit("ring: ffmpeg encode failed")
    sj.write_text(json.dumps(stamp))
    print(f"ring: {n} frames ({n / FPS:.2f} s per turn at {SPEED:.0f} px/s), strip y {y0}..1920 -> work/ring_{{norm,mul,scr}}.mov")

if __name__ == "__main__":
    main(sys.argv[1])
