# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow"]
# ///
"""build-sting-v2-16x9.py — the AI Guild sting v2 (her approved IG sting, "perfect, this rocks" 2026-10-13) as its HORIZONTAL twin (her ask 2026-10-14: "need
identical as the vertical one, but for horizontal"). Same design, timing and sound as .claude/skills/edit-vertical-short-real-broll/scripts/build_sting_v2.py
(STING-V2.md), which stays locked and untouched; only the canvas changes: 3840x2160 at the video's own frame rate.

  uv run workflows/build-sting-v2-16x9.py <out.mov> [--fps 25] [--size 3840x2160]       -> <out.mov> (ProRes 4444 with ALPHA, picture only) + <out>.wav (the sound)

A TEMPLATE, rendered once per frame rate: the area the slash has not wiped yet is TRANSPARENT, so workflows/append-sting.py lays it over each video's own frozen last frame in seconds
(the sting is the video's transition out: the slash wipes that frame to navy). Template folder: ~/editor_broll/library/her-brand/aig-sting-v2-16x9/ (outside the repo: big files).

2.4 s, navy #131628. ONE thick slash (violet #6F00FF + lilac #B794FF leading edge, 16 deg) whips right -> left, already ~30 % across on frame 0, wiping the video's frozen last frame
(transparent in the template, laid over that frame at join time); the lockup (white "AI" + violet "Guild", Poppins Black Italic, tracking -0.02, re-rendered from the font so it is crisp at 4K:
it reproduces the library lockup pixels, 838x176 vs 836x171 at 1080 wide) sits at scale 1.06, opaque and fully revealed on 0.20 s (a hard reveal); 0.20-0.40 s settles 1.06 -> 1.00
(ease-out cubic); 0.40-2.40 s push-in to 103 %; 1.05-1.40 s ONE silent lilac sheen (15 %, 16 deg); ends on the lockup (no exit, no black).
Sound (vault only): whoosh peak at 0.06 s, -12 dBFS, silent 0.14-0.20 s; ONE deep hit at 0.20 s, peak -3 dBFS, tail out by 1.5 s. Nothing else.
Proportions: every size scales with the lockup (width 60 % of the frame; the vertical sting's is 77.5 % of its 1080): slash 330/838 of it, stripe 70/330 of the slash, sheen 120/838.
"""
import subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
NAVY = np.array([0x13, 0x16, 0x28], np.float32)
VIOLET, LILAC = np.array([0x6F, 0x00, 0xFF], np.float32), np.array([0xB7, 0x94, 0xFF], np.float32)
K = float(np.tan(np.radians(16)))
VAULT = (Path(__file__).resolve().parents[3] / "assets/sfx-approved")
FONT = ROOT / "assets/fonts/Poppins-BlackItalic.ttf"
DUR, BLUR = 2.4, 8
LOCKUP_FRAC = 0.60                 # lockup ink width / frame width
VERT_LW = 838.0                    # the vertical sting's lockup ink width at 210 px (font size 210)


def lockup(W):
    """white 'AI' + violet 'Guild' (Poppins Black Italic, tracking -0.02) over navy, sized to LOCKUP_FRAC of W -> (rgb crop, alpha mask, ink width)"""
    size = 210 * LOCKUP_FRAC * W / VERT_LW
    f = ImageFont.truetype(str(FONT), int(round(size)))
    tr = -0.02 * size
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    adv = lambda c: d.textlength(c, font=f) + tr
    total = sum(adv(c) for c in "AI Guild")
    pad = int(size * 0.3)
    im = Image.new("RGBA", (int(total) + 2 * pad, int(size * 1.6) + 2 * pad), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    x = pad
    for ch, col in zip("AI Guild", [(255, 255, 255)] * 3 + [(111, 0, 255)] * 5):
        dd.text((x, pad), ch, font=f, fill=col + (255,)); x += adv(ch)
    bb = im.getbbox()
    im = im.crop((bb[0] - 24, bb[1] - 24, bb[2] + 24, bb[3] + 24))
    a = np.asarray(im.split()[3], np.float32) / 255
    rgb = np.asarray(im.convert("RGB"), np.float32)
    crop = rgb * a[..., None] + NAVY * (1 - a[..., None])
    return crop, a, float(bb[2] - bb[0])


def place(img, mask, centre, scale, W, H):
    h, w = img.shape[:2]
    nw, nh = int(round(w * scale)), int(round(h * scale))
    im = np.asarray(Image.fromarray(img.astype(np.uint8)).resize((nw, nh), Image.LANCZOS), np.float32)
    mk = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).resize((nw, nh), Image.LANCZOS), np.float32) / 255
    cv = np.broadcast_to(NAVY, (H, W, 3)).copy()
    mc = np.zeros((H, W), np.float32)
    ox, oy = int(round(centre[0] - nw / 2)), int(round(centre[1] - nh / 2))
    xa, ya, xb, yb = max(ox, 0), max(oy, 0), min(ox + nw, W), min(oy + nh, H)
    cv[ya:yb, xa:xb] = im[ya - oy:yb - oy, xa - ox:xb - ox]
    mc[ya:yb, xa:xb] = mk[ya - oy:yb - oy, xa - ox:xb - ox]
    return cv, mc


def main():
    a = sys.argv[1:]
    if not a or a[0].startswith("-"):
        sys.exit(__doc__)
    out = Path(a[0])
    FPS = int(a[a.index("--fps") + 1]) if "--fps" in a else 25
    W, H = (int(v) for v in (a[a.index("--size") + 1] if "--size" in a else "3840x2160").split("x"))
    N = int(round(DUR * FPS))
    crop, lmask, lw = lockup(W)
    centre = (W / 2, H / 2 - 0.005 * H)
    s = lw / VERT_LW
    SLASH_W, STRIPE_W = 330 * s, 70 * s
    L0 = 0.70 * W
    lx = centre[0] - 1.06 * lw / 2                                   # the lockup's left edge at scale 1.06: the slash's trailing edge is there at 0.20 s
    L1 = L0 + (lx - SLASH_W - L0) * 1.5                              # linear whip: leading edge L0 at t=0 -> L1 at t=0.30
    xs = np.arange(W, dtype=np.float32)[None, :]
    ys = np.arange(H, dtype=np.float32)[:, None]
    skew = K * (ys - H / 2)                                          # (H,1): the slash's lean, one value per row
    cache = {}
    enc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
                            "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le", "-r", str(FPS), str(out)], stdin=subprocess.PIPE)
    for f in range(N):
        nb = BLUR if f / FPS < 0.42 else (4 if 1.0 <= f / FPS <= 1.45 else 1)       # motion blur only while something fast moves; the slow push-in needs none
        acc = np.zeros((H, W, 3), np.float32); acc_a = np.zeros((H, W), np.float32)
        for j in range(nb):
            t = (f + 0.5 * (j + 0.5) / nb) / FPS                                   # 180 degree shutter
            sc = 1.06 if t < 0.20 else (1.0 + 0.06 * (1 - (t - 0.20) / 0.20) ** 3 if t < 0.40 else 1.0 + 0.03 * (t - 0.40) / 2.0)
            key = round(sc, 4)
            if key not in cache:
                cache.clear()
                cache[key] = place(crop, lmask, centre, sc, W, H)
            base, mc = cache[key]
            if 1.05 <= t <= 1.40:                                           # the silent sheen: 15 % lilac, 16 degree, on the letters only
                u = (t - 1.05) / 0.35
                cxs = (centre[0] - 0.668 * lw) + 1.336 * lw * u
                sh = (np.abs(xs - (cxs + skew)) < 0.0716 * lw).astype(np.float32) * mc * 0.15
                base = base * (1 - sh[..., None]) + LILAC * sh[..., None]
            if t < 0.30:
                xl = L0 + (L1 - L0) * min(t / 0.30, 1.0) + skew            # (H,1) leading edge per row
                behind = (xs > xl + SLASH_W)                                # (H,W): navy + lockup where the slash has passed
                body = (xs >= xl) & (xs <= xl + SLASH_W)
                col = np.where(xs <= xl + STRIPE_W, 1.0, 0.0).astype(np.float32)[..., None]
                slash = LILAC * col + VIOLET * (1 - col)
                frame = np.where(body[..., None], slash, base)
                alpha = (behind | body).astype(np.float32)                  # ahead of the slash: transparent (the video's last frame shows)
            else:
                frame = base; alpha = np.ones((H, W), np.float32)
            acc += frame * alpha[..., None]; acc_a += alpha
        rgb = np.where(acc_a[..., None] > 0, acc / np.maximum(acc_a[..., None], 1e-6), 0)
        out_a = np.clip(acc_a / nb, 0, 1)
        buf = np.empty((H, W, 4), np.uint8)
        buf[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8); buf[..., 3] = np.clip(out_a * 255 + 0.5, 0, 255).astype(np.uint8)
        enc.stdin.write(buf.tobytes())
    enc.stdin.close(); enc.wait()
    # ---- sound: the vertical's two cues, vault only -> <out>.wav
    fc = ("[0:a]atrim=0.15:0.29,asetpts=PTS-STARTPTS,volume=-10.1dB,afade=t=out:st=0.10:d=0.04[w];"
          "[1:a]atrim=0:1.5,asetpts=PTS-STARTPTS,volume=-5.8dB,afade=t=out:st=1.1:d=0.4,adelay=200|200[h];"
          "[w][h]amix=inputs=2:duration=longest:normalize=0,apad=whole_dur=2.4,atrim=0:2.4,aformat=sample_rates=48000:channel_layouts=stereo[a]")
    wav = out.with_suffix(".wav")
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(VAULT / "pack2__fast-whoosh__bundled.wav"), "-i", str(VAULT / "pack2__deep-hit-3__bundled.wav"),
                        "-filter_complex", fc, "-map", "[a]", "-c:a", "pcm_s24le", str(wav)], capture_output=True, text=True)
    if r.returncode:
        sys.exit("✗ " + r.stderr[-600:])
    print(f"wrote {out} + {wav}  ({W}x{H} @ {FPS} fps, {N} frames, ProRes 4444 alpha)")


if __name__ == "__main__":
    main()
