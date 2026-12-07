#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow"]
# ///
"""skool-repair.py — close the loop: the transcript of the DELIVERED audio finds what the cut still says wrong, and the EDL is repaired (edit-skool-video).

  uv run workflows/skool-repair.py <job> [--apply]

Reads review/readback.json (an independent ASR of the finished voice, word times on the CUT clock), transcript/cuts.json, review/base-1080.mp4 and finds:
  RESTART   a phrase said, a pause >= 0.25 s, then said again ("here's the problem that | here's what problem we are solving", "our purpose | our purpose is..."):
            the abandoned first attempt is deleted (it is the second that stays). WhisperX misses these when it aligns the clean take over the false start,
            which is why the read-back (a different pass on the real audio) is the judge.
  DEAD AIR  a stretch of >= 2.5 s with NO speech while the SCREEN is static (no motion outside the face bubble): cut down to ~1.2 s. Screen ACTION (typing, clicking,
            a result appearing) is never touched.
Each repair splits the segment at the raw times (pauses only, so every new edge lands in silence) and rewrites transcript/cuts.json (the old one: cuts.pre-repair.json);
cards in review/cut-report.json are re-indexed. Exit 10 = it changed the EDL (the caller re-renders), 0 = nothing to repair.
"""
import argparse, difflib, json, shutil, subprocess, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, norm_word  # noqa: E402

PAUSE = 0.25
HOLE_MIN, HOLE_KEEP, MID_MIN = 3.0, 1.2, 1.0     # HOLE_MIN > the 2.5 s the EDL-time trim keeps, so the read-back never re-triggers on its own leftovers (a whole second pass, +6 min)
LONG_WAIT, LONG_KEEP = 6.0, 2.5          # a silence this long is cut to 2.5 s even when the screen moves (typing the name of a credential)
STATIC_P90 = 1.6          # 90th percentile of the mean abs frame difference (0-255) over the screen area below which the picture counts as static


def screen_motion(base, t0, t1):
    """per 0.2 s: mean abs difference of the screen area (x < 1440) at 160x90; returns the array"""
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t0:.2f}", "-t", f"{t1 - t0:.2f}", "-i", str(base), "-vf", "fps=5,crop=1440:1080:0:0,scale=160:90,format=gray",
                          "-f", "rawvideo", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, np.uint8).reshape(-1, 90, 160).astype(np.float32)
    return np.abs(np.diff(a, axis=0)).mean(axis=(1, 2)) if len(a) > 1 else np.zeros(1)


def restarts(words):
    """-> [(t_a, t_b, text_a, text_b)] cut-clock deletion ranges"""
    out = []
    n = len(words)
    gap = [words[i]["start"] - words[i - 1]["end"] if i else 9.0 for i in range(n)]
    for i in range(1, n):
        if gap[i] < PAUSE:
            continue
        j = i - 1
        while j > 0 and gap[j] < PAUSE and i - j < 6:
            j -= 1
        if gap[j] < PAUSE and j > 0:
            continue                                         # no pause before the fragment within 6 words: not a clean cut point
        A = [norm_word(w["w"]) for w in words[j:i]]
        B = [norm_word(w["w"]) for w in words[i:i + len(A) + 3]]
        if not A or not B or not A[0] or A[0] != B[0]:
            continue
        r = difflib.SequenceMatcher(None, A, B[:len(A)]).ratio()
        if len(A) == 1 or r >= 0.5:
            out.append((words[j]["start"] - 0.03, words[i]["start"] - 0.03, " ".join(w["w"] for w in words[j:i]), " ".join(w["w"] for w in words[i:i + len(A) + 2])))
    return out


def voice_env(path):
    """20 ms RMS (dBFS) of the delivered voice on the cut clock: a hole counts only where the audio really is silent (the read-back ASR drops words, and a dropped word looks like a hole)"""
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    n = len(a) // 320
    e = 20 * np.log10(np.sqrt((a[: n * 320].reshape(n, 320) ** 2).mean(axis=1)) + 1e-9)
    return e, float(np.percentile(e, 95))


def really_silent(env, g0, g1):
    """no SPEECH in the hole: no sustained (>= 120 ms) stretch within 20 dB of her speech level. Typing clicks and room noise are not speech, so a typing wait still counts as a hole;
    a word the read-back ASR dropped is a sustained stretch, so it is protected"""
    e, speech = env
    i, j = int((g0 + 0.08) / 0.02), int((g1 - 0.08) / 0.02)
    if j - i < 4:
        return False
    run = 0
    for v in e[i:j]:
        run = run + 1 if v > speech - 20 else 0
        if run >= 6:
            return False
    return True


def dead_air(words, base, total, env=None):
    """a stretch with no speech: a static-screen wait is cut to ~1.2 s; a hesitation INSIDE a sentence (no punctuation before, a lower-case word after) to ~0.5 s"""
    out = []
    for i in range(1, len(words)):
        g0, g1 = words[i - 1]["end"], words[i]["start"]
        if g1 - g0 < MID_MIN:
            continue
        prev, nxt = words[i - 1]["w"], words[i]["w"]
        if env is not None and not really_silent(env, g0, g1):
            continue                                            # there is sound in the hole: a word the read-back missed, never dead air
        mid_sentence = prev.rstrip().endswith("...") or (not prev.rstrip().endswith((".", "?", "!")) and nxt[:1].islower())     # "send... [1.9 s] I can see" is a hesitation too
        m = screen_motion(base, g0 + 0.3, g1 - 0.1)
        static = np.percentile(m, 50) < 1.2 or np.percentile(m, 90) < STATIC_P90
        if g1 - g0 >= LONG_WAIT:
            keep = LONG_KEEP / 2
            out.append((g0 + keep, g1 - keep, f"{g1 - g0:.1f} s of silence (a typing / loading wait) between «{prev}» and «{nxt}»"))
        elif mid_sentence and g1 - g0 >= MID_MIN:
            keep = 0.25
            out.append((g0 + keep, g1 - keep, f"{g1 - g0:.1f} s hesitation inside a sentence between «{prev}» and «{nxt}»"))
        elif static and g1 - g0 >= HOLE_MIN:
            keep = HOLE_KEEP / 2
            out.append((g0 + keep, g1 - keep, f"{g1 - g0:.1f} s of nothing (static screen) between «{prev}» and «{nxt}»"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    J = J.resolve()
    rb = json.load(open(J / "review/readback.json"))
    words = [w for c in rb["clips"] for w in c["words"]]
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    W = {c["clip"]: c["words"] for c in json.load(open(J / "transcript/words.json"))["clips"]}
    clock, t = [], 0.0
    for s in cuts:
        clock.append(t); t += s["end"] - s["start"]
    total = t
    dels = []                                               # (ta, tb, why) on the cut clock
    for ta, tb, x, y in restarts(words):
        dels.append((ta, tb, f"RESTART: «{x}» then «{y}…»"))
    env = voice_env(J / "audio/voice-auphonic.wav")
    for ta, tb, why in dead_air(words, J / "review/base-1080.mp4", total, env):
        dels.append((ta, tb, "DEAD AIR: " + why))
    dels.sort()
    # drop overlaps
    clean = []
    for d in dels:
        if clean and d[0] < clean[-1][1]:
            continue
        clean.append(d)
    report = {"repairs": [], "skipped": []}
    new = [dict(s) for s in cuts]
    # apply from the END so indices stay valid
    for ta, tb, why in sorted(clean, reverse=True):
        k = max(i for i in range(len(clock)) if clock[i] <= ta + 1e-6)
        seg = new[k]
        seg_end_clock = clock[k] + (cuts[k]["end"] - cuts[k]["start"])
        if tb > seg_end_clock + 0.02 and k + 1 < len(cuts) and tb <= clock[k + 1] + (cuts[k + 1]["end"] - cuts[k + 1]["start"]) + 0.02 and ta >= clock[k] - 0.02:
            ra = cuts[k]["start"] + (ta - clock[k]); rb = cuts[k + 1]["start"] + (tb - clock[k + 1])      # the hole straddles a joint: close it from both sides (it is silence on both)
            if ra - cuts[k]["start"] >= 0.3 and (cuts[k + 1]["end"] - rb) >= 0.3:
                new[k]["end"] = round(ra, 3); new[k + 1]["start"] = round(rb, 3)
                report["repairs"].append({"why": why, "seg": k, "raw": [round(ra, 2), round(rb, 2)], "how": "joint closed"}); continue
        if tb > seg_end_clock + 0.02 or ta < clock[k] - 0.02:
            report["skipped"].append(f"{why}: spans a joint, left for the next round"); continue
        ra = cuts[k]["start"] + (ta - clock[k]); rb = cuts[k]["start"] + (tb - clock[k])
        if ra - cuts[k]["start"] < 0.15:                    # at the very head of a segment: just move the start
            new[k]["start"] = round(rb, 3)
            report["repairs"].append({"why": why, "seg": k, "raw": [round(ra, 2), round(rb, 2)], "how": "start moved"}); continue
        if cuts[k]["end"] - rb < 0.15:
            new[k]["end"] = round(ra, 3)
            report["repairs"].append({"why": why, "seg": k, "raw": [round(ra, 2), round(rb, 2)], "how": "end moved"}); continue
        left, right = dict(seg), dict(seg)
        left["end"], right["start"] = round(ra, 3), round(rb, 3)
        right.pop("title", None)
        for part in (left, right):
            ws = W[part["clip"]]
            part["transcript"] = " ".join(w["w"] for w in ws if part["start"] <= (w["start"] + w["end"]) / 2 <= part["end"])
        new[k:k + 1] = [left, right]
        report["repairs"].append({"why": why, "seg": k, "raw": [round(ra, 2), round(rb, 2)], "how": "split"})
    json.dump(report, open(J / "review/repair.json", "w"), indent=1)
    # re-index the cards from the sentence ids (idempotent: never by counting splits)
    crp = J / "review/cut-report.json"
    if report["repairs"] and a.apply and crp.exists():
        cr = json.load(open(crp))
        def seg_of(sid):
            for i, g in enumerate(new):
                if sid in g.get("sid", []):
                    return i
            for i, g in enumerate(new):
                if g.get("sid") and min(g["sid"]) >= sid:
                    return i
            return None
        for c in cr.get("cards", []):
            if c.get("first_sid") is not None and seg_of(c["first_sid"]) is not None:
                c["before_seg"] = seg_of(c["first_sid"])
            if c.get("first_t") is not None:     # by TIME, as skool-edges.reindex_cards
                hit = next((i for i, g in enumerate(new) if g["clip"] == c.get("first_clip", g["clip"]) and g["end"] > c["first_t"] - 0.05), None)
                if hit is not None:
                    c["before_seg"] = hit
            if c.get("spoken_sid") is not None and seg_of(c["spoken_sid"]) is not None:
                c["spoken_seg"] = seg_of(c["spoken_sid"])
        json.dump(cr, open(crp, "w"), indent=1)
    for r in report["repairs"]:
        print("✓", r["why"], r["how"])
    for s in report["skipped"]:
        print("·", s)
    if report["repairs"] and a.apply:
        shutil.copyfile(J / "transcript/cuts.json", J / "transcript/cuts.pre-repair.json")
        json.dump({"segments": new}, open(J / "transcript/cuts.json", "w"), indent=1)
        print(f"skool-repair: {len(report['repairs'])} repair(s) written")
        sys.exit(10)
    print(f"skool-repair: {len(report['repairs'])} repair(s) found" + ("" if a.apply else " (dry run)"))
    sys.exit(0)


if __name__ == "__main__":
    main()
