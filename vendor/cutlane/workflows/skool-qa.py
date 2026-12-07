#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow"]
# ///
"""skool-qa.py: the automatic gates for what she reported on the first Skool video (no LLM, ~20 s).  edit-skool-video runs it before the finish stage.

  uv run workflows/skool-qa.py <job>           -> review/qa.json, one `BLOCKER:` / `WARN:` line each; exit 1 when there is a blocker

  repeats     a phrase of 4+ words said twice within 20 s in the READ-BACK of the delivered audio (her "repeats and phrases that should have been cut")
  steps       a demo step word ("published", "unpublish", "activate", "save", "deploy") spoken in the raw but missing from the video (her "you cut key points")
  holes       a hesitation of 1.5 s+ inside a sentence still in the delivered audio
  face        her face bubble (violet rim) must be pixel-identical in base and masked picture (her "u blurred my camera")
"""
import difflib, importlib.util, json, re, subprocess, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STOP = set("i m gonna going to the a an and we you is it of in so that this on for be will can are our your with at as now then just".split())
STEP_BLOCK = {"publish", "published", "publishing", "unpublish", "activate", "activated", "deploy", "deployed"}
STEP_WARN = {"save", "saved", "live", "execute", "executed"}


def norm(w):
    return re.sub(r"[^a-z0-9']+", "", (w or "").lower())


def load(p):
    return json.load(open(p))


def repeats(words):
    toks = [(norm(w["w"]), w["start"]) for w in words if norm(w["w"])]
    seen, out = {}, []
    for i in range(len(toks) - 3):
        g = tuple(t for t, _ in toks[i:i + 4])
        if sum(t in STOP for t in g) >= 3:
            continue
        t0 = toks[i][1]
        for j, t_prev in seen.get(g, []):
            if t0 - t_prev <= 20.0 and i - j >= 4 and toks[i + 4:i + 6] == toks[j + 4:j + 6]:      # same words AFTER it too: a real repeat; "this part represents the email / the reply" is parallel phrasing
                out.append((t_prev, t0, " ".join(g)))
        seen.setdefault(g, []).append((i, t0))
    merged = []
    for a, b, g in out:                                         # one line per repeated stretch
        if merged and abs(merged[-1][1] - b) < 2.0:
            continue
        merged.append((a, b, g))
    return merged


def holes(words, min_gap=1.5):
    out = []
    for i in range(1, len(words)):
        g = words[i]["start"] - words[i - 1]["end"]
        prev = words[i - 1]["w"].rstrip()
        if g >= min_gap and not prev.endswith((".", "?", "!")) and words[i]["w"][:1].islower():
            out.append((words[i - 1]["end"], g, words[i - 1]["w"], words[i]["w"]))
    return out


def face_gate(J):
    sm = importlib.util.spec_from_file_location("sm", ROOT / "workflows/skool-mask.py"); m = importlib.util.module_from_spec(sm); sm.loader.exec_module(m)
    base, masked = J / "review/base-1080.mp4", J / "review/base-masked.mp4"
    if not masked.exists():
        return []
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(base)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout or 0)
    bad = []
    for k in range(14):
        t = 3 + (dur - 6) * k / 13
        fr = []
        for src in (base, masked):
            raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080", "-"],
                                 capture_output=True).stdout
            fr.append(np.frombuffer(raw, np.uint8).reshape(1080, 1920, 3) if len(raw) == 1920 * 1080 * 3 else None)
        if fr[0] is None or fr[1] is None:
            continue
        fb = m.face_rect(fr[0])
        if fb is None:
            continue
        x0, y0, x1, y1 = fb
        d = float(np.abs(fr[0][y0:y1, x0:x1].astype(np.int16) - fr[1][y0:y1, x0:x1].astype(np.int16)).mean())
        if d > 3.0:
            bad.append((t, round(d, 1)))
    return bad


def main():
    J = Path(sys.argv[1]) if Path(sys.argv[1]).exists() else ROOT / "projects" / sys.argv[1]
    J = J.resolve()
    blockers, warns = [], []
    rb = load(J / "review/readback.json")
    words = [w for c in rb["clips"] for w in c["words"]]
    for a, b, g in repeats(words):
        blockers.append(f"repeat: «{g}…» said at {a:.1f} s and again at {b:.1f} s (cut-clock)")
    for t, g, p, n in holes(words):
        warns.append(f"hesitation of {g:.1f} s inside a sentence at {t:.1f} s (cut-clock) between «{p}» and «{n}»")
    raw_words = [w for c in load(J / "transcript/words.json")["clips"] for w in c["words"]]
    raw_set, video_set = {norm(w["w"]) for w in raw_words}, {norm(w["w"]) for w in words}
    has = lambda stem, S: any(x.startswith(stem) for x in S)
    for stem in ("publish", "unpublish", "activat", "deploy"):
        if has(stem, raw_set) and not has(stem, video_set):
            blockers.append(f"demo step «{stem}…» is spoken in the raw but missing from the video (her rule: a live demo keeps every step)")
    for w in sorted(STEP_WARN & raw_set - video_set):
        warns.append(f"step word «{w}» is in the raw but not in the video: check it was not a key step")
    for t, d in face_gate(J):
        blockers.append(f"her face bubble was altered by the mask at {t:.1f} s (mean diff {d})")
    json.dump({"blockers": blockers, "warnings": warns}, open(J / "review/qa.json", "w"), indent=1)
    for b in blockers:
        print("BLOCKER:", b)
    for w in warns:
        print("WARN:", w)
    print(f"skool-qa: {len(blockers)} blocker(s), {len(warns)} warning(s)")
    sys.exit(1 if blockers else 0)


if __name__ == "__main__":
    main()
