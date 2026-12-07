#!/usr/bin/env python3
"""skool_track.py — WHAT IS ON SCREEN, per half second of every raw: her face full screen, or a screen recording (her bubble in the corner), and whether the
screen is doing something (a click, typing, a page loading, a scroll). One ffmpeg pass per clip at 2 fps, 240x135, run beside the transcription.

    uv run --with numpy python workflows/skool_track.py <job>        (skool-fast runs it in a thread during «transcribe»)

Why (her 2026-10-17): «in the intro when I was full screen I said here's the plan, that part should have stayed, not when I am small in the corner»;
«if I recap, show what we covered when I am full screen»; «decide when to leave a natural pause and when to make it tight, based on what is on screen».
Readers: skool-cut (a retake on her face wins; the editor sees FACE / SCREEN per line), skool-takes (the coherence repair), skool-edges (pacing), skool-steps.

Writes build/track-<sha1(clip)[:10]>.npz (face, move per sample) and .json ({"fps": 2, "face": [[t0, t1], ...]}: the spans where her face fills the frame);
the JSON is what the numpy-free readers load (face_spans / face_frac below).
"""
import hashlib, json, subprocess, sys
from pathlib import Path

TW, TH, TFPS = 240, 135, 2


def _base(J, clip):
    return Path(J) / "build" / f"track-{hashlib.sha1(Path(clip).name.encode()).hexdigest()[:10]}"


def screen_track(J, clip, cache=None):
    """(face, move) numpy arrays per 1/TFPS s. face = her face fills the frame (skin >= 5 % outside the bubble corner, mean <= 170: skool-steps.face_full's
    test, measured on her lessons 22-25 % skin on camera, 0 % on a screen recording); move = pixels changed by > 24 levels since the previous sample, the
    bubble corner masked (her talking in the bubble is not the screen doing something)"""
    import numpy as np
    key = ("trk", Path(clip).name)
    if cache is not None and key in cache:
        return cache[key]
    b = _base(J, clip)
    if b.with_suffix(".npz").exists() and b.with_suffix(".json").exists():
        z = np.load(b.with_suffix(".npz")); r = (z["face"], z["move"])
        if cache is not None:
            cache[key] = r
        return r
    src = Path(J) / "raw" / Path(clip).name
    p = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", str(src), "-vf", f"fps={TFPS},scale={TW}:{TH}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE)
    n = TW * TH * 3
    mask = np.ones((TH, TW), bool); mask[int(TH * 0.62):, int(TW * 0.70):] = False
    face, move, prev = [], [], None
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n:
            break
        im = np.frombuffer(buf, np.uint8).reshape(TH, TW, 3).astype(np.int16)
        r, g, bl = im[..., 0], im[..., 1], im[..., 2]
        skin = (r > 95) & (g > 40) & (bl > 20) & (r > g) & (r > bl) & ((r - np.minimum(g, bl)) > 15) & (np.abs(r - g) > 12) & (r < 250) & mask
        face.append(bool(im.mean() <= 170 and skin.mean() >= 0.05))
        gray = im.mean(axis=2)
        move.append(0 if prev is None else int(((np.abs(gray - prev) > 24) & mask).sum()))
        prev = gray
    p.wait()
    face, move = np.array(face, bool), np.array(move, np.int32)
    b.parent.mkdir(parents=True, exist_ok=True)
    np.savez(b.with_suffix(".npz"), face=face, move=move)
    spans, s0 = [], None
    for i, f in enumerate(list(face) + [False]):
        if f and s0 is None:
            s0 = i
        elif not f and s0 is not None:
            if i - s0 >= 2:                                    # >= 1 s of face: a span (a single sample is noise)
                spans.append([round(s0 / TFPS, 2), round(i / TFPS, 2)])
            s0 = None
    b.with_suffix(".json").write_text(json.dumps({"fps": TFPS, "face": spans}))
    if cache is not None:
        cache[key] = (face, move)
    return face, move


def showing(J, clip, cache, a, b):
    """True when the screen SHOWS something during [a, b] (>= 25 % of the sample pairs change >= 6 pixels outside her bubble): the silence plays as it is.
    False on her face or on a still screen (she is looking for the word): the silence is made tight. Unknown (no track) = True, the old pacing."""
    try:
        face, move = screen_track(J, clip, cache)
    except Exception:
        return True
    import numpy as np
    i, j = int(a * TFPS), max(int(a * TFPS) + 1, int(np.ceil(b * TFPS)))
    if i >= len(face):
        return True
    if face[i:j].mean() >= 0.5:
        return False
    mv = move[i + 1:j + 1]
    return bool(len(mv) and (mv >= 6).mean() >= 0.25)


def face_spans(J, clip):
    """[[t0, t1], ...] where her face fills the frame, from the JSON (no numpy); None when the track was not made"""
    f = _base(J, clip).with_suffix(".json")
    try:
        return json.load(open(f))["face"]
    except Exception:
        return None


def face_frac(spans, a, b):
    if not spans or b <= a:
        return 0.0
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in spans) / (b - a)


def track_job(J):
    from concurrent.futures import ThreadPoolExecutor
    clips = sorted(p for p in (Path(J) / "raw").iterdir() if p.suffix.lower() in (".mp4", ".mov", ".m4v", ".mkv"))
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda c: screen_track(J, c.name), clips))
    return {c.name: face_spans(J, c.name) for c in clips}


if __name__ == "__main__":
    for k, v in track_job(Path(sys.argv[1])).items():
        print(f"{k}: face {v}")
