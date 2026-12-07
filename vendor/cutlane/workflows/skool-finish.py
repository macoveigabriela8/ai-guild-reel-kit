#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow", "soundfile"]
# ///
"""skool-finish.py — the SPEC-DRIVEN Skool finishing pass (edit-skool-video, P3). Reads ONLY review/spec.json + the base picture + the voice: no engine artifacts.

  uv run workflows/skool-finish.py <job> [--base review/base-1080.mp4] [--voice audio/voice-auphonic.wav] [--no-sting] [--no-bed] [--out final/<job>-final.mp4]

  1 overlays   every spec item -> one alpha clip (ProRes 4444) on the cut clock: list (ALL items on screen), number, callout, logo tiles, emphasis caption,
               photos (the approved Bali screen: rim cards on their own blurred photo, cutaway), cross. Geometry measured on the render's alpha
  2 vis        base + overlays composited by ONE ffmpeg pass (the picture is never re-graded here)
  3 cards      chapter cards (locked: deep-violet radial, ONE huge white Inter Black title, no icon) joined by the LOCKED whip + black + fade-up transition;
               a spoken title's voice plays ON its card (the footage jumps over it)
  4 audio      voice (+ spoken titles) -> flat bed (mixkit feeling-happy, skool_common.BED_UNDER_LU under) -> sfx tied to visible motions only (shutter at 0, pop per tile/number/photo,
               the locked whoosh per transition, the scissors snip per emphasis-caption word, fixed slice) -> -1 dBFS limiter
  5 finish     AAC 320k; the AI Guild sting v2 (workflows/append-sting.py) unless --no-sting; ~/Downloads/<job>-SKOOL-1080p.mp4

Everything is 1920x1080 / 25 fps. Writes <job>/build/*, <job>/final/<job>-final.mp4, review/finish-report.json (overlay geometry, sfx list, mapping).
"""
import argparse, json, math, os, re, shutil, subprocess, sys
from pathlib import Path
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, run, probe, duration, job_dir, FONTS, VAULT, Log, BED_UNDER_LU, SKOOL_MUSIC  # noqa: E402

W, H, FPS, SR = 1920, 1080, 25, 48000
NB, NF = 5, 6                                         # the locked transition: 3 whip frames, NB black frames, NF fade-up frames
WHIP = [(0.01, 0.02), (0.05, 0.10), (0.30, 0.40)]
BLACK = np.array([11, 11, 11], np.float32)
MARGIN = 96                                           # px to the frame edge (SCREEN-AUDIT: nothing key closer)
VIOLET_C, VIOLET_E = np.array([37, 3, 89], np.float32), np.array([16, 4, 40], np.float32)
BED_TRACK = "~/editor_broll/music/mixkit-uplifting/feeling-happy/feeling-happy.mp3@auto"
POP, POP_DB = "icon-pop__pop-1__bundled.wav", -14
SNIP, SNIP_DB, SNIP_START = "word-rise__scissors__bundled.wav", -15, 0.653    # the first hit lands at 0.668 s: start 15 ms before (the 0.668 s of silence before it made a HISS, 2026-10-14)
sys.path.insert(0, str(Path(__file__).resolve().parent)); import snap_hook as _SNAP   # P1.3: ONE opening hook, shared with skool-fast / community / the Nick lane
SHUTTER = _SNAP.SHUTTER
WHOOSH = "pack2__fast-whoosh__bundled.wav"
FACE_BUBBLE = (1440, 780, 1900, 1050)                 # screen lane: the OBS face bubble (bottom-right), measured on first_flow part 1/2 at 1920x1080


# ------------------------------------------------------------------ small helpers
def font(name, px):
    return ImageFont.truetype(str(FONTS / name), px)


def playfair_italic(px, wght=700):
    f = ImageFont.truetype(str(FONTS / "PlayfairDisplay-Italic-VF.ttf"), px)
    try:
        f.set_variation_by_axes([wght])
    except Exception:
        pass
    return f


def ease(x):
    x = min(1.0, max(0.0, x)); return x * x * (3 - 2 * x)


def ease_back(x, c1=1.70158):
    x = min(1.0, max(0.0, x)); return 1 + (c1 + 1) * (x - 1) ** 3 + c1 * (x - 1) ** 2


def p3out(x):
    x = min(1.0, max(0.0, x)); return 1 - (1 - x) ** 3


def fade(im, a):
    if a >= 0.999:
        return im
    im = im.copy(); im.putalpha(im.getchannel("A").point(lambda v: int(v * max(0.0, a)))); return im


def paste_c(dst, im, cx, cy, s=1.0, a=1.0):
    if s <= 0 or a <= 0:
        return
    if abs(s - 1) > 1e-3:
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    if a < 1:
        im = fade(im, a)
    dst.alpha_composite(im, (int(round(cx - im.width / 2)), int(round(cy - im.height / 2))))


def shadow_text(text, f, fill=(255, 255, 255, 255), blur=10, dy=6, shadow=130, pad=60):
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = d0.textbbox((0, 0), text, font=f)
    w, h = r - l, b - t
    spr = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", spr.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((pad - l, pad - t + dy), text, font=f, fill=(0, 0, 0, shadow))
    ImageDraw.Draw(spr).text((pad - l, pad - t), text, font=f, fill=fill)
    return Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)), spr), (pad, pad, pad + w, pad + h)


def zone_xy(zone, w, h):
    """top-left corner of a w x h sprite in a zone, honouring the 96 px margin (the sprite's own transparent pad counts as margin-free)"""
    if zone == "top-left":
        return MARGIN, MARGIN
    if zone == "top-right":
        return W - MARGIN - w, MARGIN
    if zone == "bottom":
        return (W - w) // 2, H - MARGIN - h
    if zone == "left":
        return MARGIN, (H - h) // 2
    return (W - w) // 2, (H - h) // 2


class Overlay:
    """one alpha clip: [t0, t1) on the cut clock, frame(t) -> RGBA image; written once, bbox of the alpha measured on the way"""

    def __init__(self, name, t0, t1, fn, opaque=False, kind="", zone=""):
        self.name, self.t0, self.t1, self.fn, self.opaque, self.kind, self.zone = name, t0, t1, fn, opaque, kind, zone
        self.path = None; self.bbox = None

    def write(self, out_dir):
        self.path = out_dir / f"ov-{self.name}.{'mp4' if self.opaque else 'mov'}"
        n = max(2, int(round((self.t1 - self.t0) * FPS)))
        if self.opaque:
            enc = ["-c:v", "h264_videotoolbox", "-b:v", "40M", "-pix_fmt", "yuv420p"]
        else:
            enc = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"]
        ff = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *enc, str(self.path)],
                              stdin=subprocess.PIPE)
        x0, y0, x1, y1 = W, H, 0, 0
        for i in range(n):
            im = self.fn(self.t0 + i / FPS).convert("RGBA")
            if not self.opaque and i % 3 == 0:
                bb = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
                if bb:
                    x0, y0, x1, y1 = min(x0, bb[0]), min(y0, bb[1]), max(x1, bb[2]), max(y1, bb[3])
            ff.stdin.write(im.tobytes())
        ff.stdin.close(); ff.wait()
        if ff.returncode:
            raise SystemExit(f"✗ overlay {self.name} encode failed")
        self.bbox = None if self.opaque or x1 <= x0 else (x0, y0, x1, y1)
        return self


# ------------------------------------------------------------------ components
def glass_tile(m):
    """official mark on a frosted glass tile (her look: edit-youtube-body glass_tile)"""
    side = int(max(m.size) * 1.42); r = int(side * 0.26)
    t = Image.new("RGBA", (side, side), (0, 0, 0, 0)); d = ImageDraw.Draw(t)
    top, bot = (255, 255, 255, 235), (244, 241, 250, 210)
    g = Image.new("RGBA", (side, side)); gd = ImageDraw.Draw(g)
    for y in range(side):
        k = y / side; gd.line([(0, y), (side, y)], fill=tuple(int(top[c] + (bot[c] - top[c]) * k) for c in range(4)))
    mk = Image.new("L", (side, side), 0); ImageDraw.Draw(mk).rounded_rectangle([0, 0, side - 1, side - 1], r, fill=255)
    t.paste(g, (0, 0), mk)
    d.rounded_rectangle([1, 1, side - 2, side - 2], r, outline=(255, 255, 255, 240), width=3)
    d.rounded_rectangle([0, 0, side - 1, side - 1], r, outline=(0, 0, 0, 30), width=1)
    t.alpha_composite(m, ((side - m.width) // 2, (side - m.height) // 2))
    pad = 44; out = Image.new("RGBA", (side + 2 * pad, side + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 10, pad + side, pad + side + 10], r, fill=(0, 0, 0, 120))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14))); out.alpha_composite(t, (pad, pad))
    return out


def mark_img(path, box):
    im = Image.open(path).convert("RGBA")
    bb = im.getbbox(); im = im.crop(bb) if bb else im
    s = box / max(im.size)
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)


def chip(text, px=40):
    """white name chip under a tile"""
    f = font("Inter-Black.otf", px)
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tw = int(d0.textlength(text, font=f)); h = int(px * 1.75)
    c = Image.new("RGBA", (tw + int(px * 1.5) + 40, h + 40), (0, 0, 0, 0))
    sh = Image.new("RGBA", c.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).rounded_rectangle([20, 26, 20 + tw + px * 1.5, 26 + h], h // 2, fill=(0, 0, 0, 90))
    c.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)))
    ImageDraw.Draw(c).rounded_rectangle([20, 20, 20 + tw + px * 1.5, 20 + h], h // 2, fill=(255, 255, 255, 245))
    ImageDraw.Draw(c).text((20 + px * 0.75, 20 + h * 0.5), text, font=f, fill=(29, 29, 31, 255), anchor="lm")
    return c


def build_logo(item, idx):
    tools = item["tools"]; n = len(tools); zone = item["zone"]
    box = 150 if zone == "left" else 110
    tiles = [glass_tile(mark_img(t["file"], box)) for t in tools]
    tw = tiles[0].width; gap = 28
    total_w = n * tw + (n - 1) * gap
    if zone == "left":
        x0 = MARGIN - 44; cy = H // 2
    elif zone == "top-left":
        x0 = MARGIN - 44; cy = MARGIN - 44 + tw // 2
    else:
        x0 = W - MARGIN - total_w + 44; cy = MARGIN - 44 + tw // 2
    t0 = item["t"] - 0.05; t1 = item["t_end"] + 0.3

    def fn(t):
        fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        lv = (t - item["t_end"]) / 0.25
        for j, (tool, tile) in enumerate(zip(tools, tiles)):
            k = (t - tool["t"]) / 0.32
            if k <= 0:
                continue
            s = 0.55 + 0.45 * ease_back(k); a = min(1.0, k * 2.2)
            if lv > 0:
                s *= 1 - 0.25 * ease(lv); a *= 1 - ease(lv)
            paste_c(fr, tile, x0 + j * (tw + gap) + tw / 2, cy, s, a)
        return fr
    return Overlay(f"logo{idx}", t0, t1, fn, kind="logo", zone=zone)


def build_list(item, idx, emoji_dir):
    its = item["items"]; n = len(its)
    cols = 3 if n > 4 else 2 if n == 4 else n
    rows = math.ceil(n / cols)
    cut = item["zone"] == "center"
    tile_px = 108 if not cut else 150
    imgs = []
    for x in its:
        em = emoji_dir / f"{abs(hash(x['label'])) % 10**8}.png"
        if x.get("emoji") and not em.exists():
            run("uv", "run", ROOT / "workflows/bake-emoji.py", f"{em.stem}={x['emoji']}", "--out", emoji_dir, check=False)
        mk = mark_img(em, tile_px) if em.exists() else Image.new("RGBA", (tile_px, tile_px), (0, 0, 0, 0))
        imgs.append((glass_tile(mk), chip(x["label"], 34 if not cut else 44)))
    tw = imgs[0][0].width; cw = max(c.width for _, c in imgs); colw = max(tw, cw) + 30; rowh = tw + imgs[0][1].height - 10
    gw, gh = cols * colw, rows * rowh
    gx0, gy0 = (MARGIN if not cut else (W - gw) // 2), (H - gh) // 2
    t0 = item["t"] - 0.05; t1 = item["t_end"] + (0.4 if not cut else 0.35)
    bg = card_bg() if cut else None

    def fn(t):
        fr = bg.copy() if cut else Image.new("RGBA", (W, H), (0, 0, 0, 0))
        lv = (t - item["t_end"]) / 0.3
        if cut:
            a_bg = ease((t - t0) / 0.2) * (1 - ease(lv))
            fr = fade(fr, a_bg)
        for j, (x, (tile, ch)) in enumerate(zip(its, imgs)):
            k = (t - x["t"]) / 0.32
            if k <= 0:
                continue
            r, c = divmod(j, cols)
            cx, cy = gx0 + c * colw + colw / 2, gy0 + r * rowh + tw / 2
            s = 0.55 + 0.45 * ease_back(k); a = min(1.0, k * 2.2)
            if lv > 0:
                s *= 1 - 0.2 * ease(lv); a *= 1 - ease(lv)
            paste_c(fr, tile, cx, cy, s, a)
            paste_c(fr, ch, cx, cy + tw / 2 + ch.height * 0.42, s, a)
        return fr
    return Overlay(f"list{idx}", t0, t1, fn, opaque=False, kind="list", zone=item["zone"])


# ------------------------------------------------------------------ readable placement: WHERE on the real picture, and in WHICH colours (her rule 2026-10-14: "text must contrast with the screen")
VIOLET = (111, 0, 255)
INK = (29, 29, 31)


def rel_lum(rgb):
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def contrast(l1, l2):
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class Scene:
    """samples the BASE picture (never the overlays) so a graphic is placed on what is really there"""

    def __init__(self, base):
        self.base, self.cache = base, {}

    def frame(self, t):
        k = round(t * 5)
        if k not in self.cache:
            raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, k / 5):.3f}", "-i", str(self.base), "-frames:v", "1", "-f", "rawvideo",
                                  "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-"], capture_output=True, check=True).stdout
            self.cache[k] = np.frombuffer(raw, np.uint8).reshape(H, W, 3) if len(raw) == W * H * 3 else np.full((H, W, 3), 128, np.uint8)
        return self.cache[k]

    def frames(self, t0, t1):
        n = int(min(8, max(3, (t1 - t0) / 0.4)))                 # a frame every ~0.4 s of the graphic's life: handwriting appears while it is on screen
        return [self.frame(t0 + 0.1 + i * (t1 - t0 - 0.3) / max(1, n - 1)) for i in range(n)]


def integral(a):
    return np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0)))


def box_sum(I, x0, y0, x1, y1):
    return I[y1, x1] - I[y0, x1] - I[y1, x0] + I[y0, x0]


CLEAR = 44                                                       # px of clear picture around a graphic (her handwriting must not touch it)


def choose_place(scene, t0, t1, w, h, forbid, cands=None, pad=60):
    """the quietest w x h spot of the picture over [t0, t1]: lowest edge energy (text, lines, UI) and flattest luminance, inside the 96 px margins, off every forbidden rect.
    Returns (x, y, stats) with the luminance of the pixels behind the box (min over the sampled frames, so the worst frame decides the colours)"""
    frs = scene.frames(t0, t1)
    edge_sum = np.zeros((H, W), np.float64); lums = []
    for f in frs:
        g = f.astype(np.float64) @ np.array([0.299, 0.587, 0.114])
        e = np.zeros((H, W)); e[:, :-1] += np.abs(np.diff(g, axis=1)); e[:-1, :] += np.abs(np.diff(g, axis=0))
        edge_sum = np.maximum(edge_sum, e); lums.append(rel_lum(f))        # MAX over the sampled frames: strokes that appear later still count
    I_e = integral(edge_sum)
    I_ink = integral((edge_sum > 28).astype(np.float64))                  # a pixel of ink / UI line: nothing of it may sit inside the CLEAR ring (soft 1st pass, relaxed only if no spot exists)
    Ls = [integral(L) for L in lums]; Ls2 = [integral(L * L) for L in lums]
    xs = [c[0] for c in cands] if cands else list(range(MARGIN + 8, W - MARGIN - w + 1, 40))
    ys = [c[1] for c in cands] if cands else list(range(MARGIN + 8, H - MARGIN - h + 1, 40))
    pts = list(zip(xs, ys)) if cands else [(x, y) for y in ys for x in xs]
    best, best_clear = None, None
    area = w * h
    for x, y in pts:
        x = int(min(max(x, MARGIN), W - MARGIN - w)); y = int(min(max(y, MARGIN), H - MARGIN - h))
        if any(x - pad < fr[2] and x + w + pad > fr[0] and y - pad < fr[3] and y + h + pad > fr[1] for fr in forbid):
            continue
        ex0, ey0, ex1, ey1 = max(0, x - CLEAR), max(0, y - CLEAR), min(W, x + w + CLEAR), min(H, y + h + CLEAR)       # the ink of the picture must also stay CLEAR px away from the box
        edge = box_sum(I_e, ex0, ey0, ex1, ey1) / ((ex1 - ex0) * (ey1 - ey0))
        sd = max(np.sqrt(max(box_sum(L2, x, y, x + w, y + h) / area - (box_sum(L, x, y, x + w, y + h) / area) ** 2, 0)) for L, L2 in zip(Ls, Ls2))
        score = edge + 40 * sd + 0.004 * y + 0.002 * x          # edge energy dominates; top-left breaks ties
        ring_ink = box_sum(I_ink, ex0, ey0, ex1, ey1)
        if ring_ink <= 2 and (best_clear is None or score < best_clear[0]):
            best_clear = (score, x, y)
        if best is None or score < best[0]:
            best = (score, x, y)
    if best_clear is not None:
        best = best_clear                                         # a spot with a CLEAR-px ring free of ink wins over a lower average
    if best is None:
        return None
    _, x, y = best
    lo = min(float(np.percentile(L[y:y + h, x:x + w], 8)) for L in lums)
    hi = max(float(np.percentile(L[y:y + h, x:x + w], 92)) for L in lums)
    mean = float(np.mean([L[y:y + h, x:x + w].mean() for L in lums]))
    return x, y, {"lo": lo, "hi": hi, "mean": mean, "score": round(float(best[0]), 2), "clear": best_clear is not None}


def pick_palette(st, large=True):
    """text colours that read on the pixels behind: white or ink, whichever has the better WORST-case contrast against the darkest AND lightest pixel there;
    under 3.2 : 1 (large type) the text gets a solid violet pill instead (white on #6F00FF is 6.6 : 1)"""
    lw = float(rel_lum(np.array([255, 255, 255])))
    li = float(rel_lum(np.array(INK)))
    c_white = min(contrast(lw, st["lo"]), contrast(lw, st["hi"]))
    c_ink = min(contrast(li, st["lo"]), contrast(li, st["hi"]))
    need = 3.2 if large else 4.5
    if max(c_white, c_ink) >= need:
        return ("white", round(c_white, 1)) if c_white >= c_ink else ("ink", round(c_ink, 1))
    return "pill", 6.6


MODE_STYLE = {                                                   # fill, shadow colour+alpha (a soft shadow / halo in the OPPOSITE tone, never a blur backdrop)
    "white": ((255, 255, 255, 255), (0, 0, 0), 150),
    "ink": ((29, 29, 31, 255), (255, 255, 255), 190),
    "pill": ((255, 255, 255, 255), (0, 0, 0), 0),
}


def styled_text(text, f, mode, blur=10, dy=6, pad=40):
    fill, sh, sa = MODE_STYLE[mode]
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = d0.textbbox((0, 0), text, font=f)
    w, h = r - l, b - t
    spr = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    if sa:
        s_ = Image.new("RGBA", spr.size, (0, 0, 0, 0))
        ImageDraw.Draw(s_).text((pad - l, pad - t + dy), text, font=f, fill=sh + (sa,))
        spr = Image.alpha_composite(s_.filter(ImageFilter.GaussianBlur(blur)), spr)
    ImageDraw.Draw(spr).text((pad - l, pad - t), text, font=f, fill=fill)
    return spr, (pad, pad, pad + w, pad + h)


def pill_sprite(w, h, pad_x=44, pad_y=26):
    pw, ph = w + 2 * pad_x, h + 2 * pad_y
    m = 36
    out = Image.new("RGBA", (pw + 2 * m, ph + 2 * m), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).rounded_rectangle([m, m + 8, m + pw, m + ph + 8], ph // 2 if ph < 140 else 36, fill=(0, 0, 0, 90))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(out).rounded_rectangle([m, m, m + pw, m + ph], ph // 2 if ph < 140 else 36, fill=VIOLET + (250,))
    return out, (m + pad_x, m + pad_y)


FACE_FORBID = {"screen": [(1440, 0, W, H)], "talk": [(780, 0, 1330, H)]}


def stacked_block(lines, mode):
    """lines = [(text, font)] left-aligned, stacked tight: returns (sprite, (ix0, iy0, ix1, iy1) ink box inside the sprite)"""
    parts = [styled_text(t, f, mode) for t, f in lines]
    inks = [(p[1][2] - p[1][0], p[1][3] - p[1][1]) for p in parts]
    gap = 10
    iw = max(w for w, _ in inks); ih = sum(h for _, h in inks) + gap * (len(inks) - 1)
    pad = 40
    spr = Image.new("RGBA", (iw + 2 * pad, ih + 2 * pad), (0, 0, 0, 0))
    y = pad
    for (sp, tb), (w, h) in zip(parts, inks):
        spr.alpha_composite(sp, (pad - tb[0], y - tb[1])); y += h + gap
    return spr, (pad, pad, pad + iw, pad + ih)


def place_text_block(item, lines, scene, lane, forbid_extra=()):
    """probe the size, find the quiet spot on the REAL picture, pick the colours for it; returns dict(sprite, ink, x, y, mode, contrast, stats, pill)"""
    probe_spr, ink = stacked_block(lines, "white")
    w, h = ink[2] - ink[0], ink[3] - ink[1]
    pad_x, pad_y = 44, 26
    forbid = list(FACE_FORBID[lane]) + list(forbid_extra)
    # first look with the bare box; if the best spot needs a pill the box grows by its padding, so look again with it
    got = choose_place(scene, item["t"], item["t_end"], w, h, forbid)
    if got is None:
        raise SystemExit(f"✗ no free spot for the {item['type']} at {item['t']:.1f}s")
    x, y, st = got
    mode, cr = pick_palette(st, large=h >= 60)
    pill = None
    if mode == "pill":
        got = choose_place(scene, item["t"], item["t_end"], w + 2 * pad_x, h + 2 * pad_y, forbid)
        if got is not None:
            x, y, st = got
            x += pad_x; y += pad_y
        pill = pill_sprite(w, h, pad_x, pad_y)
    spr, ink = stacked_block(lines, "pill" if mode == "pill" else mode)
    return {"sprite": spr, "ink": ink, "x": x, "y": y, "mode": mode, "contrast": cr, "stats": st, "pill": pill, "w": w, "h": h}


def build_number(item, idx, scene, lane):
    big = font("Inter-Black.otf", 190 if item["type"] == "number" else 170)
    lab_f = font("Inter-Bold.otf", 52)
    lab = item.get("label") or ""
    if len(lab) > 18:                                           # a long label wraps in two so the block stays as narrow as the number: a wide block cannot find a spot with a clear ring beside her handwriting
        wds = lab.split(); cut = min(range(1, len(wds)), key=lambda k: abs(len(" ".join(wds[:k])) - len(" ".join(wds[k:])))) if len(wds) > 1 else 0
        labs = [" ".join(wds[:cut]), " ".join(wds[cut:])] if cut else [lab]
    else:
        labs = [lab] if lab else []
    lines = [(item["text"], big)] + [(t, lab_f) for t in labs]
    pl = place_text_block(item, lines, scene, lane)
    spr, ink = pl["sprite"], pl["ink"]
    t0, t1 = item["t"] - 0.04, item["t_end"] + 0.25
    ox, oy = pl["x"] - ink[0], pl["y"] - ink[1]

    def fn(t):
        fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        k = (t - item["t"]) / 0.30
        if k <= 0:
            return fr
        s = 0.70 + 0.30 * ease_back(k); a = min(1.0, k * 2.5) * (1 - ease((t - item["t_end"]) / 0.25))
        cx, cy = pl["x"] + pl["w"] / 2, pl["y"] + pl["h"] / 2
        if pl["pill"]:
            psp, (px, py) = pl["pill"]
            paste_c(fr, psp, cx + (psp.width / 2 - px - pl["w"] / 2) * s, cy + (psp.height / 2 - py - pl["h"] / 2) * s + (1 - s) * 20, s, a)
        paste_c(fr, spr, cx + (spr.width / 2 - ink[0] - pl["w"] / 2) * s, cy + (spr.height / 2 - ink[1] - pl["h"] / 2) * s + (1 - s) * 20, s, a)
        return fr
    ov = Overlay(f"{item['type']}{idx}", t0, t1, fn, kind=item["type"], zone="auto")
    ov.place = {k: pl[k] for k in ("x", "y", "mode", "contrast", "stats", "w", "h")}
    return ov


def build_cross(item, idx, scene, lane):
    lines = [(item["text"], font("Inter-Black.otf", 120))]
    pl = place_text_block(item, lines, scene, lane)
    spr, ink = pl["sprite"], pl["ink"]
    t0, t1 = item["t"] - 0.04, item["t_end"] + 0.25
    ox, oy = pl["x"] - ink[0], pl["y"] - ink[1]

    def fn(t):
        fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        k = (t - item["t"]) / 0.28
        if k <= 0:
            return fr
        a = min(1.0, k * 2.5) * (1 - ease((t - item["t_end"]) / 0.25))
        if pl["pill"]:
            psp, (px, py) = pl["pill"]
            fr.alpha_composite(fade(psp, a), (int(pl["x"] - px), int(pl["y"] - py)))
        fr.alpha_composite(fade(spr, a), (int(ox), int(oy + (1 - ease(k)) * 18)))
        ks = ease((t - item["t"] - 0.35) / 0.3)
        if ks > 0:
            d = ImageDraw.Draw(fr)
            y = pl["y"] + pl["h"] * 0.5
            x0 = pl["x"] - 14; x1 = x0 + (pl["w"] + 28) * ks
            d.line([(x0, y), (x1, y)], fill=(235, 50, 60, int(255 * a)), width=11)
        return fr
    ov = Overlay(f"cross{idx}", t0, t1, fn, kind="cross", zone="auto")
    ov.place = {k: pl[k] for k in ("x", "y", "mode", "contrast", "stats", "w", "h")}
    return ov


def build_caption(item, idx, scene, lane):
    """Jack Roberts type system: ONE row, Inter heaviest weight, tracking -0.062 em, soft shadow, payoff words in Playfair Italic 700; PLACE = one of her 3 places
    (top-left, top-right, bottom centre), whichever is quietest and readable on the real picture; colours chosen for that spot"""
    ph = item["phrase"].split(); pay = {re.sub(r"\W+", "", p.lower()) for p in item.get("payoff", [])}
    size = 104
    fi, fp = font("Inter-Black.otf", size), playfair_italic(int(size * 1.04))
    isp = [re.sub(r"\W+", "", w.lower()) in pay for w in ph]
    probe = [styled_text(w, fp if p else fi, "white", pad=36) for w, p in zip(ph, isp)]
    gap = int(size * 0.30)
    tot = sum(tb[2] - tb[0] for _, tb in probe) + gap * (len(probe) - 1)
    ink_h = max(tb[3] - tb[1] for _, tb in probe)
    cands = {"top-left": (MARGIN, MARGIN), "top-right": (W - MARGIN - tot, MARGIN), "bottom": ((W - tot) // 2, H - MARGIN - ink_h)}
    if lane == "screen":                                         # the right band holds her face; "bottom" is centred on the screen area (x 0-1440)
        cands["bottom"] = ((1440 - tot) // 2, H - MARGIN - ink_h)
        cands.pop("top-right")
    forbid = list(FACE_FORBID[lane])
    best = None
    for zname, (cx_, cy_) in cands.items():
        got = choose_place(scene, item["t"], item["t_end"], tot, ink_h, forbid, cands=[(cx_, cy_)])
        if got and (best is None or got[2]["score"] < best[1][2]["score"]):
            best = (zname, got)
    if best is None:
        raise SystemExit(f"✗ no free place for the caption at {item['t']:.1f}s")
    zname, (x_start, y_top, st) = best
    mode, cr = pick_palette(st, large=True)
    pill = pill_sprite(tot, ink_h) if mode == "pill" else None
    sprites = [styled_text(w, fp if p else fi, "pill" if mode == "pill" else mode, blur=8, dy=5, pad=36) + (p,) for w, p in zip(ph, isp)]
    wt = item.get("word_t") or [item["t"] + 0.14 * i for i in range(len(ph))]
    t0, t1 = item["t"] - 0.04, item["t_end"] + 0.2

    def fn(t):
        fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out = 1 - ease((t - item["t_end"]) / 0.18)
        if pill:
            psp, (px, py) = pill
            fr.alpha_composite(fade(psp, min(1.0, (t - item["t"]) / 0.12) * out if t >= item["t"] else 0.0), (int(x_start - px), int(y_top - py)))
        x = x_start
        for sp, tb, p_, tw in zip([s[0] for s in sprites], [s[1] for s in sprites], isp, wt):
            k = (t - tw) / 0.08                              # lands in <= 2 frames on its spoken word
            if k > 0:
                rise = (1 - p3out(k)) * 22
                fr.alpha_composite(fade(sp, min(1.0, k * 1.6) * out), (int(x - tb[0]), int(y_top - tb[1] + rise + (ink_h - (tb[3] - tb[1])) * 0.5)))
            x += (tb[2] - tb[0]) + gap
        return fr
    ov = Overlay(f"cap{idx}", t0, t1, fn, kind="caption", zone=zname)
    ov.snips = list(wt)
    ov.place = {"x": x_start, "y": y_top, "mode": mode, "contrast": cr, "stats": st, "w": tot, "h": ink_h, "zone": zname}
    return ov


def rim_card(im, r=24):
    im = im.convert("RGBA")
    m = Image.new("L", im.size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, im.width - 1, im.height - 1], r, fill=255)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0)); out.paste(im, (0, 0), m)
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], r, outline=(255, 255, 255, 158), width=3)
    d.rounded_rectangle([3, 3, im.width - 4, im.height - 4], max(r - 3, 2), outline=(0, 0, 0, 77), width=2)
    out.alpha_composite(ov)
    return out


def shadow_of(im, blur=22, alpha=0.38, grow=6):
    a = im.split()[3].filter(ImageFilter.MaxFilter(3)).point(lambda v: int(v * alpha))
    pad = blur * 2 + grow
    out = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 255)); sh.putalpha(a)
    out.alpha_composite(sh, (pad, pad)); return out.filter(ImageFilter.GaussianBlur(blur))


def build_photos(item, idx):
    """the APPROVED Bali screen (body 'how-claude-edits-my-shorts-body', move photos): rim cards (white rim, slight tilt, rounded corners) side by side on THEIR OWN blurred photo,
    a cutaway; card 1 lands with the cut, card 2 on its word; no violet. Ported 1:1 from build_body.py photos()"""
    ims = [Image.open(p).convert("RGB") for p in item["images"]]
    ch = 820
    cards = [rim_card(im.resize((int(im.width * ch / im.height), ch), Image.LANCZOS), 24) for im in ims]
    bgim = ims[0].resize((W, int(ims[0].height * W / ims[0].width)), Image.LANCZOS)
    bgim = bgim.crop((0, (bgim.height - H) // 2, W, (bgim.height - H) // 2 + H)).filter(ImageFilter.GaussianBlur(40))
    bgim = Image.blend(bgim, Image.new("RGB", (W, H), (0, 0, 0)), 0.35).convert("RGBA")
    tot = sum(c.width for c in cards) + 60 * (len(cards) - 1); xs = []; x = (W - tot) / 2
    for c in cards:
        xs.append(x + c.width / 2); x += c.width + 60
    t_in = [item["t"], item["t2"]] if len(cards) == 2 else [item["t"] + 0.9 * i for i in range(len(cards))]
    t0, t1 = item["t"], item["t_end"]
    rots = (-2.5, 2.5, -1.5, 1.5)

    def fn(t):
        z = 1.0 + 0.03 * (t - t0) / max(0.1, t1 - t0)
        fr = bgim.copy()
        for c, cx, ti, rot in zip(cards, xs, t_in, rots):
            k = (t - (ti - 0.06)) / 0.36
            if k <= 0 and ti - 0.06 > t0 + 1e-3:
                continue
            if ti - 0.06 <= t0 + 1e-3:
                k = 1.0
            s = 0.86 + 0.14 * min(1.04, ease_back(min(1, k), 1.04)); dy = 60 * (1 - p3out(min(1, k)))
            cc = c.rotate(rot, Image.BICUBIC, expand=True)
            paste_c(fr, shadow_of(cc, 28, 0.5), cx, H / 2 + 16 + dy, s, 1.0); paste_c(fr, cc, cx, H / 2 + dy, s, 1.0)
        fr = fr.convert("RGB").resize((int(W * z), int(H * z)), Image.LANCZOS)
        ox, oy = (fr.width - W) // 2, (fr.height - H) // 2
        return fr.crop((ox, oy, ox + W, oy + H)).convert("RGBA")
    ov = Overlay(f"photos{idx}", t0, t1, fn, opaque=True, kind="photos")
    ov.pops = t_in
    return ov


# ------------------------------------------------------------------ chapter cards (her locked look)
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
_u, _v = (xx - W / 2) / W, (yy - H * 0.47) / H
_r = np.sqrt(_u * _u + _v * _v)
_tt = np.clip(1 - _r / 0.72, 0, 1) ** 1.6
CARD_BASE = VIOLET_E + (VIOLET_C - VIOLET_E) * _tt[..., None]
CARD_STYLE = os.environ.get("SKOOL_CARD_STYLE", "skool")              # "c1" = the navy brand's chapter card (AI for media lessons, her 2026-10-24 ask:
if CARD_STYLE == "c1":                                               # «my videos look the same» as the navy YouTube look); unset = her Skool card, unchanged
    # presets/youtube/body-nick-saraev/kit/layouts.json `chapter` (C1 + her rings R1, design study 8.5/10): radial-gradient(ellipse 70% 86% at 50% 44%,
    # rgb(52,10,128) 0%, rgb(37,3,89) 38%, rgb(16,4,40) 100%) + a faint top-left lilac light (4 %); rings at 72 px; title centre (960, 508), 232 px max
    _d = np.sqrt(((xx - 0.5 * W) / (0.70 * W)) ** 2 + ((yy - 0.44 * H) / (0.86 * H)) ** 2)
    _c0, _c1, _c2 = (np.array(c, np.float32) for c in ((52, 10, 128), (37, 3, 89), (16, 4, 40)))
    _k1 = np.clip(_d / 0.38, 0, 1)[..., None]; _k2 = np.clip((_d - 0.38) / 0.62, 0, 1)[..., None]
    CARD_BASE = np.where(_d[..., None] <= 0.38, _c0 + (_c1 - _c0) * _k1, _c1 + (_c2 - _c1) * _k2)
    _l = np.clip(1 - np.sqrt(((xx - 0.18 * W) / (0.60 * W)) ** 2 + (yy / (0.70 * H)) ** 2), 0, 1)[..., None] * 0.04
    CARD_BASE = CARD_BASE * (1 - _l) + np.array((167, 139, 250), np.float32) * _l
    _r = np.sqrt((xx - 0.5 * W) ** 2 + (yy - 0.44 * H) ** 2) / 72.0 / 14.0   # ring spacing 72 px in card_frame's r * 14 phase


def card_bg():
    return Image.fromarray(np.clip(CARD_BASE, 0, 255).astype(np.uint8)).convert("RGBA")


def title_sprite(title):
    if CARD_STYLE == "c1":                                           # C1: Inter Black <= 232 px in 1344 px, the soft violet shadow 0 12px 40px rgba(40,0,110,.45)
        d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        for size in range(232, 80, -4):
            f = font("Inter-Black.otf", size)
            if d0.textlength(title, font=f) <= 1344:
                break
        tw = int(d0.textlength(title, font=f))
        spr = Image.new("RGBA", (tw + 200, int(size * 1.6)), (0, 0, 0, 0))
        ImageDraw.Draw(spr).text((100, int(size * 0.25)), title, font=f, fill=(255, 255, 255, 255))
        sh = Image.new("RGBA", spr.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).text((100, int(size * 0.25) + 12), title, font=f, fill=(40, 0, 110, 115))
        return Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(20)), spr)
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    for size in range(230, 80, -5):
        f = font("Inter-Black.otf", size)
        if d0.textlength(title, font=f) <= W * 0.80:
            break
    tw = int(d0.textlength(title, font=f))
    spr = Image.new("RGBA", (tw + 160, int(size * 1.5)), (0, 0, 0, 0))
    ImageDraw.Draw(spr).text((80, int(size * 0.2)), title, font=f, fill=(255, 255, 255, 255))
    sh = Image.new("RGBA", spr.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).text((80, int(size * 0.2) + 7), title, font=f, fill=(0, 0, 0, 110))
    return Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8)), spr)


def card_frame(spr, t):
    rings = 2.6 * np.sin(2 * np.pi * (_r * 14 - t * 0.55)) * np.clip(1 - _r / 0.9, 0, 1)
    fr = np.clip(CARD_BASE + rings[..., None] * np.array([0.6, 0.1, 1.0], np.float32), 0, 255)
    img = Image.fromarray(fr.astype(np.uint8)).convert("RGBA")
    a, (w, h), xy = card_geom(spr, t)
    sp = spr.resize((w, h), Image.LANCZOS)
    img.alpha_composite(fade(sp, a), xy)
    return img


def card_geom(spr, t):
    """the title's opacity, drawn size and top-left at t: card_frame draws it, the anim_qa trace (skool-fast picture) records it"""
    a = ease((t - 0.04) / 0.30)
    z = 0.94 + 0.06 * ease((t - 0.04) / 0.5) + 0.02 * t / 2.0
    w, h = int(spr.width * z), int(spr.height * z)
    return a, (w, h), ((W - w) // 2, int(H * 0.47 - h / 2 + (1 - a) * 40))


def card_title_box(spr, t):
    """the title's INK box at t (the sprite's opaque white letters, not its blurred shadow), for anim_qa"""
    a, (w, h), (x, y) = card_geom(spr, t)
    al = np.asarray(spr.split()[3]); ys, xs = np.where(al >= 250); z = w / spr.width
    return a, (x + xs.min() * z, y + ys.min() * z, x + (xs.max() + 1) * z, y + (ys.max() + 1) * z)


def build_card_clip(title, n, out):
    spr = title_sprite(title)
    ff = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "h264_videotoolbox", "-b:v", "40M", "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        ff.stdin.write(card_frame(spr, i / FPS).convert("RGB").tobytes())
    ff.stdin.close(); ff.wait()


def grab(path, start_frame, n):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, (start_frame - 0.25) / FPS):.4f}", "-i", str(path), "-frames:v", str(n),
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)


def whip(fr, shift, smear):
    dx, k = int(round(shift * W)), max(1, int(round(smear * W)))
    moved = np.empty(fr.shape, np.float32); moved[:] = BLACK
    moved[:, dx:] = fr[:, :W - dx]
    c = np.cumsum(np.pad(moved, ((0, 0), (k, 0), (0, 0)), mode="edge"), axis=1, dtype=np.float32)
    return (c[:, k:] - c[:, :-k]) / k


def transition(x_path, x_end_frame, y_path, y_start_frame, out):
    """the LOCKED transition: 3 whip frames off X's tail, NB black frames, NF fade-up into Y's head"""
    lastw = grab(x_path, x_end_frame - 3, 3).astype(np.float32)
    first = grab(y_path, y_start_frame, NF).astype(np.float32)
    head = [whip(lastw[i], *WHIP[i]) for i in range(3)] + [np.broadcast_to(BLACK, (H, W, 3))] * NB + [BLACK + (first[i] - BLACK) * (i + 1) / NF for i in range(NF)]
    enc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                            "-c:v", "prores_ks", "-profile:v", "3", str(out)], stdin=subprocess.PIPE)
    for f in head:
        enc.stdin.write(np.clip(f + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close(); enc.wait()


# ------------------------------------------------------------------ audio
def load_sfx(file, dur=None, start=0.0):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start}", "-i", str(VAULT / file), "-ar", str(SR), "-ac", "2", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    if dur:
        x = x[: int(dur * SR)]
        f = min(len(x), int(0.05 * SR)); x[-f:] *= np.linspace(1, 0, f)[:, None]
    return x


def put(mix, x, t, peak_db=None, gain=None):
    x = x * gain if gain is not None else x * (10 ** (peak_db / 20) / (np.abs(x).max() + 1e-9))
    s0 = int(round(t * SR))
    if s0 < 0 or s0 >= len(mix):
        return
    mix[s0: s0 + len(x)] += x[: len(mix) - s0]


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--base", default="review/base-1080.mp4")
    ap.add_argument("--voice", default="audio/voice-auphonic.wav")
    ap.add_argument("--no-sting", action="store_true")
    ap.add_argument("--no-bed", action="store_true")
    ap.add_argument("--bed", action="store_true", help="lay the music bed (off by default since 2026-10-23: skool_common.SKOOL_MUSIC)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--overlays-only", action="store_true", help="stop after vis.mp4 (preview of the overlays)")
    a = ap.parse_args()
    a.no_bed = a.no_bed or not (a.bed or SKOOL_MUSIC)        # no music under a Skool lesson unless --bed (her rule 2026-10-23)
    J = job_dir(a.job)
    log = Log(J)
    B = J / "build"; B.mkdir(exist_ok=True)
    spec = json.load(open(J / "review/spec.json"))
    if spec.get("errors"):
        raise SystemExit("✗ spec.json has validation errors; run skool-spec.py --validate")
    base = J / a.base; voice_p = J / a.voice
    for p in (base, voice_p):
        if not p.exists():
            raise SystemExit(f"✗ missing {p}")
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    total_s = duration(base)
    Gf = [int(round(t * FPS)) for t in spec["segments_t"]] + [int(round(total_s * FPS))]

    # ---- 1 overlays (placed on what the BASE picture really shows: quietest spot, colours that contrast there)
    scene = Scene(base)
    ovs, sfx_pops, sfx_snips = [], [], []
    emoji_dir = B / "emoji"; emoji_dir.mkdir(exist_ok=True)
    for i, it in enumerate(spec["items"]):
        t = it["type"]
        if t == "logo":
            ov = build_logo(it, i); sfx_pops += [x["t"] for x in it["tools"]]
        elif t == "list":
            ov = build_list(it, i, emoji_dir); sfx_pops += [x["t"] for x in it["items"]]
        elif t in ("number", "callout"):
            ov = build_number(it, i, scene, spec["lane"]); sfx_pops.append(it["t"])
        elif t == "cross":
            ov = build_cross(it, i, scene, spec["lane"]); sfx_pops.append(it["t"])
        elif t == "caption":
            ov = build_caption(it, i, scene, spec["lane"]); sfx_snips += ov.snips
        elif t == "photos":
            ov = build_photos(it, i); sfx_pops += ov.pops
        else:
            raise SystemExit(f"unknown spec item {t}")
        ov.item = it; ovs.append(ov)
    log(f"finish: {len(ovs)} overlays, {len(spec['cards'])} cards")
    for ov in ovs:
        ov.write(B)
    geom = []
    for ov in ovs:
        if ov.bbox is None:
            continue
        x0, y0, x1, y1 = ov.bbox
        bad = []
        if x0 < MARGIN - 24 or y0 < MARGIN - 24 or x1 > W - MARGIN + 24 or y1 > H - MARGIN + 24:
            bad.append("closer than ~96 px to the frame edge")
        fb = FACE_FORBID[spec["lane"]][0]
        if x0 < fb[2] and x1 > fb[0] and y0 < fb[3] and y1 > fb[1]:
            bad.append("overlaps her face" + (" bubble/column" if spec["lane"] == "screen" else ""))
        pl = getattr(ov, "place", None)
        if pl:
            need = 3.0
            if pl["mode"] != "pill" and pl["contrast"] < need:
                bad.append(f"text contrast {pl['contrast']}:1 against the picture behind it (needs >= {need}:1)")
        geom.append({"item": ov.name, "bbox": ov.bbox, "problems": bad, "place": ({k: (v if k != 'stats' else v) for k, v in pl.items()} if pl else None)})

    # ---- 2 vis = base + overlays in ONE pass
    vis = B / "vis.mp4"
    ins = ["-i", str(base)]
    chain, cur = [], "0:v"
    for k, ov in enumerate(ovs):
        ins += ["-i", str(ov.path)]
        chain.append(f"[{k + 1}:v]format=rgba,setpts=PTS-STARTPTS+{ov.t0:.4f}/TB[o{k}]")
        chain.append(f"[{cur}][o{k}]overlay=format=auto:eof_action=pass:enable='between(t,{ov.t0:.4f},{ov.t1:.4f})'[v{k}]")
        cur = f"v{k}"
    if ovs:
        fc = ";".join(chain) + f";[{cur}]format=yuv420p[v]"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", fc, "-map", "[v]", "-c:v", "h264_videotoolbox", "-b:v", "40M", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-r", str(FPS), vis)
    else:
        shutil.copyfile(base, vis)
    log("vis.mp4 composited")
    if a.overlays_only:
        print(f"✓ {vis}"); return

    # ---- 3 cards + transitions: pieces of (kind, file, a_frame, b_frame) on vis/card clips
    cards = [c for c in spec["cards"] if c["before_seg"] > 0]            # defense: never a card before the first segment (negative frame count)
    spec["cards"] = cards
    TITLE_AT = 0.40
    order = sorted(range(len(cards)), key=lambda i: cards[i]["before_seg"])
    n_card, cfile = {}, {}
    for i in order:
        c = cards[i]; k = c["before_seg"]; sp = c.get("spoken_seg")
        n_card[i] = max(55, math.ceil((TITLE_AT + (Gf[k] - Gf[sp]) / FPS + 0.60) * FPS)) if sp is not None else 55
        cfile[i] = B / f"card-{i}.mp4"; build_card_clip(c["title"], n_card[i], cfile[i])
    pieces, prev = [], 0
    for i in order:
        c = cards[i]; k = c["before_seg"]; sp = c.get("spoken_seg")
        stop = Gf[sp] if sp is not None else Gf[k]
        pieces.append(("v", vis, prev, stop, None)); pieces.append(("c", cfile[i], 0, n_card[i], i)); prev = Gf[k]
    pieces.append(("v", vis, prev, Gf[-1], None))
    trans = []
    for i in range(len(pieces) - 1):
        X, Y = pieces[i], pieces[i + 1]
        tp = B / f"T{i}.mov"; transition(X[1], X[3], Y[1], Y[2], tp); trans.append(tp)
    starts, t = [], 0.0
    for i, (kind, f, a_, b_, _) in enumerate(pieces):
        starts.append(t); t += (b_ - a_) / FPS + (NB / FPS if i < len(pieces) - 1 else 0)
    final_len = t

    def to_final(tc):
        """cut-clock seconds -> final seconds (through the footage piece that holds it)"""
        f = tc * FPS
        for i, (kind, _, a_, b_, _) in enumerate(pieces):
            if kind == "v" and a_ <= f < b_:
                return starts[i] + (f - a_) / FPS
        return None

    if len(pieces) == 1:
        silent = vis
    else:
        idx = {}
        ins = []
        for p in [vis] + [cfile[i] for i in order]:
            idx[str(p)] = len(idx); ins += ["-i", str(p)]
        ins += sum([["-i", str(tp)] for tp in trans], [])
        chain, labels = [], []
        for i, (kind, f, a_, b_, _) in enumerate(pieces):
            lo = a_ + (NF if i > 0 else 0); hi = b_ - (3 if i < len(pieces) - 1 else 0)
            chain.append(f"[{idx[str(f)]}:v]trim=start_frame={lo}:end_frame={hi},setpts=PTS-STARTPTS[p{i}]"); labels.append(f"[p{i}]")
            if i < len(trans):
                chain.append(f"[{len(idx) + i}:v]setpts=PTS-STARTPTS[t{i}]"); labels.append(f"[t{i}]")
        fc = ";".join(chain) + ";" + "".join(labels) + f"concat=n={len(labels)}:v=1:a=0,format=yuv420p[v]"
        silent = B / "final-silent.mp4"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", fc, "-map", "[v]", "-c:v", "h264_videotoolbox", "-b:v", "16M", "-maxrate", "20M",
            "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", silent)
    log(f"picture assembled: {len(pieces)} pieces, final {final_len:.1f} s")

    # ---- 4 audio on the final clock
    bv, _ = sf.read(voice_p, always_2d=True)
    voice = np.zeros((int(math.ceil(final_len * SR)) + SR, 2), np.float32)
    for i, (kind, f, a_, b_, _) in enumerate(pieces):
        if kind != "v":
            continue
        seg = bv[int(a_ / FPS * SR): int(b_ / FPS * SR)]
        s0 = int(starts[i] * SR); voice[s0: s0 + len(seg)] += seg[:, :2]
        if i > 0:
            g = int(0.03 * SR); voice[s0: s0 + g] *= np.linspace(0, 1, g)[:, None]
    for i, (kind, f, a_, b_, ci) in enumerate(pieces):          # the spoken title, ON its card
        if kind != "c":
            continue
        c = cards[ci]; sp = c.get("spoken_seg")
        if sp is None:
            continue
        seg = bv[Gf[sp] * SR // FPS: Gf[c["before_seg"]] * SR // FPS, :2].copy()
        g = int(0.02 * SR); seg[:g] *= np.linspace(0, 1, g)[:, None]; seg[-g:] *= np.linspace(1, 0, g)[:, None]
        s0 = int((starts[i] + TITLE_AT) * SR); voice[s0: s0 + len(seg)] += seg
    voice = voice[: int(final_len * SR)]
    sf.write(B / "voice-final.wav", voice, SR, subtype="PCM_24")
    mix = voice.copy()
    if not a.no_bed:
        run("uv", "run", ROOT / ".claude/skills/edit-youtube-body/scripts/audio/make_bed_body.py", B / "voice-final.wav", B / "bed.wav", "--track", BED_TRACK,
            "--under", BED_UNDER_LU, "--fade-in", "2.0", "--fade-out", "2.0")
        bed, _ = sf.read(B / "bed.wav", always_2d=True)
        mix[: len(bed)] += bed[: len(mix), :2]
    cues = []
    put(mix, load_sfx(SHUTTER), 0.0, -12); cues.append(("shutter", 0.0))
    pop_x = load_sfx(POP, 0.6)
    last_pop = -9
    for tp_ in sorted(sfx_pops):                                 # a pop only on a visible entrance; two within 0.12 s are one
        tf = to_final(tp_)
        if tf is None or tf - last_pop < 0.12:
            continue
        put(mix, pop_x, tf, POP_DB); cues.append(("pop", round(tf, 2))); last_pop = tf
    snip_x = load_sfx(SNIP, 0.3, SNIP_START)
    last_snip = -9
    for ts_ in sorted(sfx_snips):                                # two snips < 0.25 s apart rattle like typing: the second is skipped
        tf = to_final(ts_)
        if tf is None or tf - last_snip < 0.25:
            continue
        put(mix, snip_x, tf, SNIP_DB); cues.append(("snip", round(tf, 2))); last_snip = tf
    for i in range(len(pieces) - 1):                             # the join whoosh: peak (0.21 s in) on the third whip frame, native level x 0.55
        t_end = starts[i] + (pieces[i][3] - pieces[i][2]) / FPS
        put(mix, load_sfx(WHOOSH), t_end - 1 / FPS - 0.210, gain=0.55); cues.append(("whoosh", round(t_end, 2)))
    sf.write(B / "mix.wav", mix, SR, subtype="PCM_24")

    # ---- 5 mux, sting, deliver
    (J / "final").mkdir(exist_ok=True)
    out = Path(a.out) if a.out else J / f"final/{J.name}-final.mp4"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", silent, "-i", B / "mix.wav", "-map", "0:v", "-map", "1:a", "-af", "alimiter=limit=0.89:level=disabled",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", out)
    nosting = J / f"final/{J.name}-nosting.mp4"
    shutil.copyfile(out, nosting)
    if not a.no_sting:
        tmp = out.with_name(out.stem + "-sting.mp4")
        run("uv", "run", ROOT / "workflows/append-sting.py", out, tmp)
        tmp.replace(out)
    rep = {"final": str(out), "final_s": round(duration(out), 2), "pieces": [(p[0], p[2], p[3]) for p in pieces], "starts": [round(s, 2) for s in starts],
           "cards": [c["title"] for c in cards], "geometry": geom, "cues": cues,
           "geometry_problems": [g for g in geom if g["problems"]]}
    json.dump(rep, open(J / "review/finish-report.json", "w"), indent=1)
    log(f"finish done: {out} {rep['final_s']} s, geometry problems {len(rep['geometry_problems'])}")
    print(f"✓ {out}  {rep['final_s']} s")


if __name__ == "__main__":
    main()
