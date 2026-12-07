"""qa_pictures.py: every picture on screen, read by its PIXELS once it has settled (her note 2026-12-07: «at ~23 s it shows
the source and 3/4 of the screen is empty» + a blank white card one beat earlier; the DOM layout gate saw a full <img> and passed).

    python3 engine/qa_pictures.py <job> [video]      # prints one line per problem; exit 1 when any

Where: render.mjs --qa writes qa-rects.json = each picture element's box at each settled moment (each item 1.4 s after it
arrives, and the beat's last 0.25 s). Here: that box is cut from the video (4 % inset: ring and shadow out), and
  BLANK    the box is one flat colour (std < 6 or < 1 % content): an empty card, a white page, a frame that never loaded
  CUT OFF  the content runs off one side while the other side holds nothing (touches an edge within 3 %, and the far 40 % is empty):
           a logo or page pushed out of its card, the WeKnora «NORA» case
Content = pixels 22+ levels away from the box's own background (its median), after a 4x downscale (text strokes, not noise)."""
import json, subprocess, sys
from pathlib import Path
import numpy as np


def frame(video, t, w=1080, h=1920):
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w).astype(np.float32) if len(raw) == w * h else None


def read_box(g, rect):
    x, y, w, h = rect
    ix, iy = w * 0.04, h * 0.04
    x0, y0, x1, y1 = int(max(0, x + ix)), int(max(0, y + iy)), int(min(g.shape[1], x + w - ix)), int(min(g.shape[0], y + h - iy))
    if x1 - x0 < 40 or y1 - y0 < 40:
        return None
    b = g[y0:y1, x0:x1]
    hh, ww = (b.shape[0] // 4) * 4, (b.shape[1] // 4) * 4
    s = b[:hh, :ww].reshape(hh // 4, 4, ww // 4, 4).mean(axis=(1, 3))            # 4x downscale: strokes stay, noise goes
    m = np.abs(s - np.median(s)) > 22
    cov = float(m.mean())
    if s.std() < 6 or cov < 0.01:
        return "blank", f"flat picture (std {s.std():.0f}, content {cov * 100:.1f} %)"
    cols = np.where(m.mean(0) > 0.005)[0]; rows = np.where(m.mean(1) > 0.005)[0]
    W, H = m.shape[1], m.shape[0]
    fx0, fx1 = cols[0] / W, (cols[-1] + 1) / W
    fy0, fy1 = rows[0] / H, (rows[-1] + 1) / H
    if (fx0 < 0.03 and fx1 < 0.60) or (fx1 > 0.97 and fx0 > 0.40):
        side = "left" if fx0 < 0.03 else "right"
        return "cut", f"content runs off the {side} edge, {round((1 - fx1 if side == 'left' else fx0) * 100)} % of the picture empty"
    if (fy0 < 0.03 and fy1 < 0.60) or (fy1 > 0.97 and fy0 > 0.40):
        side = "top" if fy0 < 0.03 else "bottom"
        return "cut", f"content runs off the {side} edge, {round((1 - fy1 if side == 'top' else fy0) * 100)} % of the picture empty"
    return None


def check(job, video=None):
    job = Path(job)
    video = Path(video) if video else job / ("final.mp4" if (job / "final.mp4").exists() else "review.mp4")
    rf = job / "qa-rects.json"
    if not rf.exists():
        return [{"beat": 0, "t": 0, "problem": "qa-rects.json missing (render.mjs --qa writes it): pictures not read"}]
    out = []
    for r in json.loads(rf.read_text()):
        g = frame(video, r["t"])
        if g is None:
            continue
        for rect in r["rects"]:
            p = read_box(g, rect)
            if p:
                out.append({"beat": r["beat"], "t": round(r["t"], 2), "kind": p[0], "problem": f"beat {r['beat']} at {r['t']:.1f} s: {p[1]}"})
    seen, uniq = set(), []
    for o in out:                                    # one line per beat and kind
        if (o["beat"], o["kind"]) not in seen:
            seen.add((o["beat"], o["kind"])); uniq.append(o)
    (job / "qa-pictures.json").write_text(json.dumps(uniq, indent=1))
    return uniq


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    res = check(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    for o in res:
        print("  " + o["problem"])
    print(f"pictures: {len(res)} problem(s)")
    sys.exit(1 if res else 0)
