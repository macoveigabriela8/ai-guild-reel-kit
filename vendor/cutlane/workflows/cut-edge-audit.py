#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile"]
# ///
"""cut-edge-audit.py — does every cut of an EDL land in SILENCE, with its word whole? (her note 2026-10-14: "imperfect cuts ... when I make
mistakes / repeats", found on n8n-what-is-n8n: four word onsets clipped by 30-40 ms and a false start "It's real for it's built" that the
transcript-based cuts had kept.)

  uv run workflows/cut-edge-audit.py <job>                 report
  uv run workflows/cut-edge-audit.py <job> --fix           move each flagged START earlier / END later into the nearest quiet spot (<= 120 ms) and
                                                           write transcript/cuts.json (the old one is kept as cuts.pre-edge-audit.json)
  uv run workflows/cut-edge-audit.py <job> --gaps          also list every silent hole > 0.45 s INSIDE a kept segment (a hesitation or a false start)

Reads transcript/cuts.json + the raw it names (raw/<clip>). Per segment it measures the 5 ms envelope of the RAW (not the render):
  START flagged = sound in the 30 ms BEFORE the start (a word is already running) or in the first 20 ms (the onset is clipped);
  END   flagged = sound in the last 20 ms or in the 30 ms AFTER the end (a tail is cut), or a stop's RELEASE burst within 300 ms after
        a silent closure («test», «make»: her note 2026-11-04, the tail heard as cut while both 20/30 ms windows read quiet).
"Sound" = above -50 dBFS RMS. A start flagged because the previous word runs on with no gap (continuous speech) cannot be fixed by moving: it is
reported as CONTINUOUS and must be a real sentence boundary or be re-cut by hand. The false starts / repeats themselves are found by reading the
transcript of the RENDER (slice ASR, `cut-audit.py <job> --say t0 t1`): this tool reports the holes that betray them (--gaps).
"""
import json, sys
from pathlib import Path
import subprocess
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SR, H = 16000, 80                       # 5 ms windows
FLOOR = -50.0


def load(job_dir, clip):
    wav = Path("/tmp") / f"edge-audit-{job_dir.name}-{clip}.wav"
    if not wav.exists():
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(job_dir / "raw" / clip), "-vn", "-ac", "1", "-ar", str(SR), str(wav)], check=True)
    import soundfile as sf               # here, so segment-hear can import this file with numpy alone
    x, _ = sf.read(wav)
    return x


def load_pcm(path):
    """the raw as 16 kHz mono float samples straight from ffmpeg (no cache, no soundfile)"""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).astype(np.float64)


def rms(x, a, b):
    i, j = max(0, int(a * SR)), max(1, int(b * SR))
    seg = x[i:j]
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9) if len(seg) else -180.0


def quiet_start(x, t):
    """the latest t' in [t-0.12, t] whose 30 ms before it is quiet and which sits before the sound begins"""
    for d in range(0, 121, 5):
        c = t - d / 1000
        if rms(x, c - 0.03, c) < FLOOR:
            return round(c - 0.01 if d else c, 2)
    return None


def quiet_end(x, t):
    for d in range(0, 121, 5):
        c = t + d / 1000
        if rms(x, c, c + 0.03) < FLOOR:
            return round(c + 0.01 if d else c, 2)
    return None


CLOSURE_MAX = 0.10                      # her raw: make 15 ms, laptop 35, rights 60, test 65; a longer quiet is a pause, not a closure
NEXT_DB, NEXT_GAP = -35.0, 0.20         # a voiced word this soon after the «burst»: the burst was that word's onset


def release_after(x, b):
    """the end of a final stop's RELEASE cut off after its closure (her note 2026-11-04, elevenlabs-voices-intro: «test», «what you make»):
    a t / k / p ends in a short silent closure and then a 30-100 ms burst, so the last 20 ms and the next 30 ms read quiet while the burst
    sits just past them. A short run of sound (<= 120 ms) inside the next 300 ms, after a quiet of at most CLOSURE_MAX, then quiet, is that
    burst; a longer run is the next word, a longer quiet before it a pause (then the sound is a breath or room tone: reviewer A 2026-11-04)."""
    t = b
    while t < b + 0.30:
        if rms(x, t, t + 0.01) > FLOOR:
            q0 = t
            while q0 > b - 0.30 and rms(x, q0 - 0.005, q0) < FLOOR: q0 -= 0.005
            if t - q0 > CLOSURE_MAX: return None
            e = t
            while e < t + 0.20 and rms(x, e, e + 0.01) > FLOOR - 5: e += 0.005
            if e - t > 0.12 or rms(x, e, e + 0.08) >= FLOOR - 5: return None
            # a soft fricative onset of the NEXT word reads like a burst (grok-bot-7 «them.» 847.56: -49 to -58 dB, then the word at
            # -26 dB 170 ms on, which words.json timed later): a voiced word under NEXT_GAP after it means it was the onset (reviewer B)
            if any(rms(x, k, k + 0.01) > NEXT_DB for k in np.arange(e, e + NEXT_GAP, 0.005)): return None
            return round(e + 0.03, 2)
        t += 0.005
    return None


SNAP_S = 0.021                          # splice.sh rounds every boundary to the NEAREST frame: an end may come back up to half a frame earlier (20.8 ms at 24 fps)
RELEASE_GAP = 0.025                     # a moved end stays this far (> SNAP_S) before the next same-clip segment / the next word words.json has


def snap_to(t, fps):
    """splice.sh's frame-grid snap of one boundary (round to the nearest frame)"""
    return round(round(t * fps) / fps, 3)


def clip_fps(path):
    """the frame rate splice.sh snaps this clip to (its video r_frame_rate), None for a file without video (no snap to foresee)"""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
        n, d = (r.split("/") + ["1"])[:2]
        f = float(n) / float(d)
        return f if 1.0 <= f <= 240.0 else None
    except Exception:
        return None


def release_end(x, b, fps=None):
    """THE release-aware end (claude-code-daily-uses 2026-11-05: pauses.py pinned «interviews» at 902.90, splice.sh's frame snap made it 902.88, the gate
    heard the release cut): the end that keeps the ONE burst release_after finds after b (or, with the clip's fps, at the frame splice.sh will snap b to)
    whole, also once splice.sh has snapped it: at most SNAP_S past that burst's own end, never walking on through a later sound (a train of clicks or
    typing after the word is not this release: reviewer B, 1.00 -> 2.05). None when b keeps it already. Only ever later, into the silence after the burst."""
    r1 = release_after(x, b)
    if r1 is None and fps and snap_to(b, fps) < b:
        r1 = release_after(x, snap_to(b, fps))
    if r1 is None:
        return None
    e = max(r1, b)
    while fps and e < r1 + SNAP_S - 1e-9:   # the same burst only: the snapped end must not land back inside it
        sn = snap_to(e, fps)
        r2 = release_after(x, sn) if sn < e else None
        if r2 is None or r2 > r1 + 0.005:   # clean, or only a NEW burst after another quiet gap: not this release
            break
        e = round(e + 0.005, 3)
    return round(e, 3) if e > b + 1e-6 else None


def release_verdict(x, s, segs, words, presnap=False, fps=None):
    """(kind, new_end, bound) for a segment whose end leaves out its final stop's release, else None. kind «cut»: the release ends before
    the next same-clip segment and the next word words.json has, so the end can move to new_end (release_end: it survives the frame snap when fps is
    known, and stays RELEASE_GAP before both); kind «verify»: past one of them, for the ear.
    The one place this decision lives: segment-hear (the gate every lane runs before delivery), cut-edge-audit --fix and pauses.py --apply all call it.
    x = load_pcm's samples (the gate's level; cut-edge-audit's own load() reads 3 dB lower on a stereo raw). presnap (pauses.py, with fps): the end is not
    on the frame grid yet, so a clipped burst at the frame it will snap to counts too; the gate (presnap False) judges the snapped end exactly as it ships."""
    r0 = release_after(x, s["end"])
    if r0 is None and presnap and fps and snap_to(s["end"], fps) < s["end"]:
        r0 = release_after(x, snap_to(s["end"], fps))
    if r0 is None:
        return None
    r = max(r0, release_end(x, s["end"], fps) or r0)
    nxt = [t2["start"] for t2 in segs if t2.get("clip") == s.get("clip") and t2["start"] > s["start"]] + [w for w in words if w >= s["end"] - 0.01]
    if nxt and r0 >= min(nxt):
        return ("verify", r0, min(nxt))
    new = max(r0, min(r, min(nxt) - RELEASE_GAP)) if nxt else r
    return ("cut", round(new, 3), None)


def burst_db(x, a, b):
    """the loudest 10 ms of [a, b] (dBFS): the level of the release a moved end was extended over"""
    return round(max((rms(x, t, t + 0.01) for t in np.arange(a, max(a + 0.01, b - 0.0099), 0.005)), default=-180.0), 1)


def release_tag(x, s, pinned, new):
    """the record a release-extended end carries, written by pauses.py --apply and cut-edge-audit --fix alike: release_end (skool-edges never trims the end
    back before it), release_from (the end before the move: pauses.py allows the pause only release_end - release_from more, at most RELEASE_TAIL) and
    release_db (the burst's level: JOINTLEAK excuses only that burst, nothing louder or later)"""
    s["release_end"], s["release_from"] = round(new, 3), round(pinned, 3)
    s["release_db"] = burst_db(x, pinned, new - 0.03)


def words_of(J, clip):
    """the word onsets words.json has for `clip` (sorted), [] when it has none"""
    try:
        d = json.load(open(J / "transcript/words.json"))
        return sorted(w["start"] for c in d.get("clips", []) if Path(c.get("clip", "")).name == Path(clip).name
                      for w in c.get("words", []) if w.get("start") is not None)
    except Exception:
        return []


def main():
    job = sys.argv[1]
    J = ROOT / "projects" / job if "/" not in job else Path(job)
    fix, gaps = "--fix" in sys.argv, "--gaps" in sys.argv
    P = J / "transcript/cuts.json"
    d = json.load(open(P))
    segs = d["segments"]
    audio, words, pcm = {}, {}, {}
    changed, flagged = 0, 0
    for i, s in enumerate(segs):
        x = audio.setdefault(s["clip"], load(J, s["clip"]))
        a, b = s["start"], s["end"]
        msg = []
        pre, first, last, post = rms(x, a - 0.03, a), rms(x, a, a + 0.02), rms(x, b - 0.02, b), rms(x, b, b + 0.03)
        if pre > FLOOR or first > FLOOR:
            q = quiet_start(x, a)
            msg.append(f"START {a:.2f} (pre {pre:.0f} dB, first20ms {first:.0f} dB) " + (f"-> {q:.2f}" if q is not None else "CONTINUOUS speech: no quiet spot within 120 ms"))
            if fix and q is not None:
                s["start"] = q; changed += 1
        if last > FLOOR or post > FLOOR:
            q = quiet_end(x, b)
            msg.append(f"END {b:.2f} (last20ms {last:.0f} dB, post {post:.0f} dB) " + (f"-> {q:.2f}" if q is not None else "CONTINUOUS speech: no quiet spot within 120 ms"))
            if fix and q is not None:
                s["end"] = q; changed += 1
        # the release check runs on EVERY end, not only when the 20 / 30 ms windows read quiet (2026-11-05: «interviews» 902.88 read -45 dB in its last
        # 20 ms, quiet_end answered 902.88 itself, and the old elif never asked the release question the gate then blocked on), and on the gate's samples
        if s["clip"] not in pcm:
            pcm[s["clip"]] = (load_pcm(J / "raw" / s["clip"]), clip_fps(J / "raw" / s["clip"]))
        xr, fps = pcm[s["clip"]]
        if (rv := release_verdict(xr, s, segs, words.setdefault(s["clip"], words_of(J, s["clip"])), fps=fps)) is not None:
            # --fix moves the end only while it stays before the next same-clip segment (an overlap aborts splice.sh) and before the next
            # word words.json has (a killed word would come back); past either it is reported for the ear (reviewer A 2026-11-04)
            kind, r, bound = rv
            if kind == "verify":
                msg.append(f"END {s['end']:.2f} RELEASE? a short burst ends at {r:.2f}, past the next word / segment at {bound:.2f}: verify by ear")
            else:
                msg.append(f"END {s['end']:.2f} RELEASE cut: the final t / k / p burst runs past the end -> {r:.2f}")
                if fix: release_tag(xr, s, s["end"], r); s["end"] = r; changed += 1     # release_end/_from/_db: skool-edges, pauses.py and JOINTLEAK read them
        if gaps:
            t, run0 = a, None
            while t < b:
                lv = rms(x, t, t + 0.005)
                if lv < -60 and run0 is None: run0 = t
                if lv >= -60 and run0 is not None:
                    if t - run0 > 0.45 and run0 > a + 0.1: msg.append(f"HOLE {run0:.2f}-{t:.2f} ({t - run0:.2f} s of silence inside the segment)")
                    run0 = None
                t += 0.005
        if msg:
            flagged += 1
            print(f"[{i:2}] {s['transcript'][:40]!r}")
            for m in msg: print("      " + m)
    print(f"{flagged} segments flagged of {len(segs)}" + (f"; {changed} edges moved" if fix else ""))
    if fix and changed:
        (J / "transcript/cuts.pre-edge-audit.json").write_text(P.read_text())
        json.dump(d, open(P, "w"), indent=1)
        print("wrote", P, "(re-run splice.sh: copy cuts.json to /tmp/video-editor/<job>/cuts.json first)")


if __name__ == "__main__":
    main()
