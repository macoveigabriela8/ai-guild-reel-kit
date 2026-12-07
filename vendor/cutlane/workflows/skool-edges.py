#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile", "pillow>=10"]
# ///
"""skool-edges.py — every cut edge lands in SILENCE with its words whole (the strict gate behind the Skool cut; supersedes cut-edge-audit's 120 ms search).

  uv run workflows/skool-edges.py <job> [--fix]

Measured on the RAW waveform (5 ms RMS, floor -50 dBFS), per segment of transcript/cuts.json:
  START ok  = silence in [start-30 ms, start+20 ms]; else the start moves EARLIER (up to 0.9 s) to the nearest silent spot (a laugh / breath belongs to the word it leads)
  END ok    = silence in [end-20 ms, end+30 ms]; else the end moves LATER (up to 0.9 s, never past the next raw word's start - 20 ms) to the nearest silent spot
  WHOLE     = the first kept word starts >= 20 ms after the start and the last kept word ends >= 20 ms before the end (aligner times)
  MID-SPEECH = the next raw word begins < 0.25 s after the last kept word (the sentence was cut in half) or the previous raw word ends < 0.25 s before the first kept word
              that is NOT in the same segment: reported as a BLOCKER (a continuous-speech edge cannot be fixed by moving it)
Writes transcript/cuts.json (old one kept as cuts.pre-skool-edges.json) with --fix; always writes review/edges.json (the verdict per edge).
Exit 0 = every edge clean after the fix, 1 = something listed under `blockers`.
"""
import re, os, argparse, json, shutil, subprocess, sys, hashlib
from pathlib import Path
import numpy as np
import soundfile as sf

SR, HOP = 16000, 80
FLOOR = -50.0
SEARCH = 0.9


_RAW_LIMIT = {}


def raw_limit(J, clip):
    """usable length of a raw (skool_common.usable_end), measured once per clip"""
    if clip not in _RAW_LIMIT:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from skool_common import usable_end
        _RAW_LIMIT[clip] = usable_end(str(Path(J) / "raw" / clip))
    return _RAW_LIMIT[clip]


def envelope(job, clip, cache):
    if clip not in cache:
        wav = Path("/tmp") / f"skool-edges-{job.name}-{clip}.wav"
        if not wav.exists():
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(job / "raw" / clip), "-vn", "-ac", "1", "-ar", str(SR), str(wav)], check=True)
        x, _ = sf.read(wav)
        n = len(x) // HOP
        e = 20 * np.log10(np.sqrt(np.mean(x[: n * HOP].reshape(n, HOP) ** 2, axis=1)) + 1e-9)
        cache[clip] = e
    return cache[clip]


def sound_runs(e, a, b, floor=-48.0, min_frames=3):
    """[(t0, t1)] contiguous stretches above the floor inside [a, b] (5 ms frames)"""
    i, j = max(0, int(a * SR / HOP)), min(len(e), int(b * SR / HOP) + 1)
    runs, cur = [], None
    for k in range(i, j):
        if e[k] > floor:
            cur = k if cur is None else cur
        elif cur is not None:
            if k - cur >= min_frames: runs.append((cur * HOP / SR, k * HOP / SR))
            cur = None
    if cur is not None and j - cur >= min_frames:
        runs.append((cur * HOP / SR, j * HOP / SR))
    return runs


def soft_spot(e, lo, hi, thresh=-42.0):
    """no strictly silent frame (the room is -35 dB between two run-together words): the QUIETEST 50 ms between lo and hi, accepted when it is 8+ dB under thresh-free speech (<= -42 dBFS)"""
    best, bc = None, None
    c = lo
    while c <= hi:
        i, j = max(0, int((c - 0.03) * SR / HOP)), min(len(e), int((c + 0.02) * SR / HOP))
        if j > i:
            m = float(np.max(e[i:j]))
            if best is None or m < best:
                best, bc = m, c
        c += 0.005
    return bc if best is not None and best < thresh else None


ROOM_MARGIN, ROOM_CAP, ROOM_WIN = 9.0, -42.0, 20.0
_ROOM = {}


def room_floor(e):
    """the silence line per 5 ms frame: FLOOR (-50 dBFS) in a gated or quiet room; where the room's OWN tone is louder, that tone (the 5th percentile over
    the 20 s around the frame) + 9 dB, never above -42 dBFS (soft_spot's «8+ dB under speech»). Camera-moves, 2026-10-27: her tricks and outro were filmed
    with no noise gate, the room ran -54 to -42 dBFS between sentences, no 50 ms ever stayed under -50, so every START took the quietest spot up to 0.9 s
    back, the lead-in/tail trims (which need a silent edge) never fired, and the finished audio held 17 pauses of 0.7-2.1 s. A gated room (-180 between
    words) or a room under -59 dBFS keeps -50 exactly as before."""
    hit = _ROOM.get(id(e))
    if hit is None or hit[0] is not e:
        blk, win = int(SR / HOP), int(ROOM_WIN * SR / HOP)
        thr = np.full(len(e), FLOOR)
        for b0 in range(0, len(e), blk):
            c = b0 + blk // 2
            p5 = float(np.percentile(e[max(0, c - win // 2):min(len(e), c + win // 2)], 5))
            thr[b0:b0 + blk] = max(FLOOR, min(ROOM_CAP, p5 + ROOM_MARGIN))
        hit = _ROOM[id(e)] = (e, thr)
    return hit[1]


ROOM_RUN = 0.030                        # s above a louder room's line that make SOUND (her tricks: 99 % of the room's flickers <= 20 ms, 95 % of her words >= 60 ms)


def quiet(e, a, b):
    """no sound in [a, b]. A gated or quiet room: every frame under -50 dBFS, exactly as before. A louder room (room_floor above -50): no stretch of ROOM_RUN
    or longer over its line; a lone 5-20 ms flicker of room tone is not sound (E104: one flicker at the end kept moving the last edge LATER on every pass,
    2516.5 -> 2517.0 -> 2517.5 -> 2518.1 s, and a flicker at «last word + 0.25 s» kept 1.0-1.5 s tails untrimmed)"""
    i, j = max(0, int(a * SR / HOP)), min(len(e), max(int(a * SR / HOP) + 1, int(b * SR / HOP)))
    if j <= i:
        return True
    thr = room_floor(e)[i:j]
    over = e[i:j] >= thr
    if not over.any():
        return True
    if thr.max() <= FLOOR:
        return False
    need = max(1, int(ROOM_RUN * SR / HOP))
    return not bool((np.convolve(over.astype(int), np.ones(need, int), "valid") >= need).any()) if len(over) >= need else True


def no_speech(e, lvl, a, b, run_ms=120, margin=14.0):
    """True when [a, b] holds no SPEECH: no sustained (>= run_ms) stretch within `margin` dB of the clip's speech level (typing clicks and room noise are not speech;
    a word the aligner dropped is a sustained stretch, so it protects itself). A LONG wait (>= LONG_WAIT) is judged with run_ms=400, margin=10: her keyboard and mouse
    are loud on the mic (a 155 ms click at -16 dB and a 395 ms drag at -19 dB kept two 4 s waits on 2026-10-15), and a real word is longer and louder than a click."""
    i, j = int(a * SR / HOP), int(b * SR / HOP)
    need = int(run_ms / 1000 * SR / HOP)
    run = 0
    for v in e[i:j]:
        run = run + 1 if v > lvl - margin else 0
        if run >= need:
            return False
    return True


END_PAD = 0.6                           # s after her LAST word before the sting (her 2026-10-23: «after "see you in the next one" the AI Guild sting to be faster without cutting my words»: it waited 3.4 s)
END_MIN, BREATH_DB, BREATH_RUN = 0.25, -40.0, 0.12   # E112: the end-before-a-breath spot is >= 0.25 s after the last word; a 120 ms+ stretch over -40 dBFS after it is not a breath


def tail_given(s):
    """True when THIS script, measuring this segment as the video's last, already gave it the safety tail and its end has not moved since (frame snap: 50 ms).
    Its own marker `tail_end`, never `edges_done` (reviewer A, E112): every segment and other tools (skool-fast's E85 pin, skool-joints) write edges_done, and a
    middle segment that becomes the last one (its successor dropped) still needs the tail"""
    t = s.get("tail_end")
    return t is not None and abs(float(t) - float(s["end"])) <= 0.05


def end_before_breath(e, le, en):
    """THE LAST TAIL WITH A BREATH IN IT (E112, grok-bot-all-features 2026-11-07, «See you in the next one!» + a -45 dBFS breath 0.6 s later): the END_PAD trim
    needs a full silent second after le + END_PAD, so a breath there kept the whole tail, and every pass's +0.5 s safety tail stayed (2947.06 -> 2948.0 -> 2948.5):
    a 1.14 s PAUSE at the end that two repairs could not hold. The end goes to the LATEST silent spot in [le + END_MIN, le + END_PAD], before the breath, only
    when nothing from there to the old end is speech (`no_speech` at the clip's level) and no stretch of BREATH_RUN or longer rises over BREATH_DB (a last word
    WhisperX timed short, the «53%» class, is louder and longer than a breath and keeps its tail). None = leave the end as it is."""
    c = None
    for k in range(int(round(END_PAD / 0.005)), int(round(END_MIN / 0.005)) - 1, -1):
        t = le + k * 0.005
        if quiet(e, t - 0.02, t + 0.03):
            c = t; break
    if c is None:
        return None
    if not no_speech(e, float(np.percentile(e, 95)), c, en):
        return None
    if any(r1 - r0 >= BREATH_RUN for r0, r1 in sound_runs(e, c, en, floor=BREATH_DB)):
        return None
    return round(c, 3)


JOINT_PAD = 0.25                        # s of silence kept on each side of a joint (a joint = 0.5 s at most; 0.35 felt «too big» 2026-10-17; her 2026-10-16 «sped up» was 0.2 + 0.2 between sentences)
SENT_HOLE, SENT_KEEP = 1.2, 0.4         # PACING while the screen SHOWS something: a sentence break over 1.2 s becomes 0.8 s (was 1.6 -> 0.9 s: «pauses feel too big» 2026-10-17)
MID_HOLE, LONG_WAIT = 1.4, 2.5          # s (screen showing something): a hesitation inside a sentence over 1.4 s -> 0.9 s; ANY silence over 2.5 s -> 1.8 s (was 2 -> 1.2 and 3 -> 3: 2026-10-17)
MID_KEEP, LONG_KEEP = 0.45, 0.9         # s kept on EACH side of a mid-sentence hole / a long wait
ACTION_FRAC, ACTION_MAX, ACTION_EDGE = 0.08, 3.0, 1.5   # a silent gap where the SCREEN changes (>= 8 % of the frame pairs move) is footage she acts in: kept whole up to 10 s, else its first and last 3 s
NOISE = {"thank", "you", "okay", "ok", "uh", "um", "hmm", "yeah", "mm", "so", "right", "the"}


def activity(J, clip, cache):
    """mean absolute frame difference per pair at 4 fps on a 160x90 gray copy (the screen / face moving), cached per clip"""
    key = ("act", clip)
    if key in cache:
        return cache[key]
    f = Path(J) / "build" / f"activity-{hashlib.sha1(clip.encode()).hexdigest()[:10]}.npy"
    if f.exists():
        cache[key] = np.load(f); return cache[key]
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(Path(J) / "raw" / clip), "-vf", "fps=4,scale=160:90,format=gray", "-f", "rawvideo", "-"], capture_output=True)
    a = np.frombuffer(p.stdout, np.uint8)
    n = len(a) // (160 * 90)
    d = np.abs(np.diff(a[: n * 160 * 90].reshape(n, 90, 160).astype(np.float32), axis=0)).mean(axis=(1, 2)) if n > 1 else np.zeros(1, np.float32)
    f.parent.mkdir(exist_ok=True); np.save(f, d); cache[key] = d
    return d


ACTION_VERBS = re.compile(r"\b(click|clicking|select|selecting|press|pressing|scan|scanning|choose|open|opening|paste|pasting|type|typing|save|publish|activate|connect|link|drag|drop|add|create|go to|go here|sign up|log in|install|copy|hit)\b", re.I)
ACTION_AFTER, ACTION_TOTAL = 1.2, 30.0     # s of the silent gap AFTER an announced action that stay, and the most the whole video spends on them


def bridge_actions(cuts, W, J, cache, notes):
    """her 2026-10-16 («I don't get a chance to see when you click», then «the cuts are bad … pauses > 3 sec»): the silent seconds AFTER a sentence that announces an action
    («I will click here», «scan the code», «create the webhook») stay up to 1.8 s, only where the screen really moves (>= 8 % of the frame pairs) and only <= 30 s per video;
    plus the windows she or Claude list by hand in review/keep-actions.json ([[clip, t0, t1], ...] raw seconds, <= 4 s each). Never a silence over 3 s: the first version kept
    every moving gap (+170 s of pauses) and was rejected. Every other gap is paced by split_holes as before."""
    hand = []
    try:
        hand = [(c, float(a), float(b)) for c, a, b in json.load(open(Path(J) / "review/keep-actions.json"))]
    except Exception:
        pass
    out, spent = [], 0.0
    for s in cuts:
        if out and out[-1]["clip"] == s["clip"] and s["start"] - out[-1]["end"] > 0.05:
            a = out[-1]; g = s["start"] - a["end"]
            real = [w for w in W[s["clip"]] if w["start"] >= a["end"] - 0.02 and w["end"] <= s["start"] + 0.02 and re.sub(r"[^a-z]", "", w["w"].lower()) not in NOISE]
            for c_, t0, t1 in hand:                                                  # a window she / Claude listed inside this gap (<= 4 s): kept, flagged so pacing leaves it
                if c_ == s["clip"] and t0 >= a["end"] - 0.05 and t1 <= s["start"] + 0.05 and len(real) <= 1:
                    if s["start"] - t1 <= 0.6:                                       # the window runs up to the next sentence: that sentence starts earlier
                        s = dict(s, start=round(max(a["end"] + 0.05, max(t0, t1 - 2.4)), 3), act_start=True)
                    else:                                                            # the window follows the previous sentence: that one ends later
                        a["end"] = round(min(t1, max(t0, a["end"]) + 2.4), 3); a["act_end"] = True
                    notes.append(f"{s['clip']}: hand-listed screen action {t0:.1f}-{t1:.1f} s kept")
                    break
            else:
                # E113 (google-flow-jessica 2026-11-09, «Give it a name, select one of the available voices»: end 103.44 -> 104.48 -> 105.68 -> 106.88 -> 108.08 over
                # five runs): the room is measured from the segment's LAST WORD, never from its end (an end this function already moved), and a segment that
                # already carries `act_end` is left as it is, so a second run from splice adds nothing (idempotent like edges_done)
                if a.get("act_end"):
                    out.append(s); continue
                le = max([w["end"] for w in W[a["clip"]] if a["start"] <= (w["start"] + w["end"]) / 2 <= a["end"]] or [a["end"]])
                if len(real) <= 1 and g > 0.8 and spent < ACTION_TOTAL and ACTION_VERBS.search(a.get("transcript", "")[-90:]) and not a.get("transcript", "").rstrip().endswith("?"):
                    # the screen must really move, her bubble masked (2026-10-17: the full-frame test counted her face talking in the corner bubble as a click,
                    # and kept 1.5-2 s after 17 «action» sentences: the «too much space between my cuts»)
                    moving = showing(J, s["clip"], cache, a["end"], min(s["start"], a["end"] + ACTION_AFTER))
                    if moving and not a.get("keep"):
                        new_end = min(le + ACTION_AFTER, s["start"] - 0.3)
                        if real:                                 # E92 («use a | CapCut»): the kept action time stops before a word she said in the gap (the editor cut it)
                            new_end = min(new_end, real[0]["start"] - 0.05)
                        add = new_end - a["end"]
                        if add > 0.3:
                            a["end"] = round(new_end, 3); a["act_end"] = True; spent += add
                            notes.append(f"{s['clip']}: {add:.1f} s of screen action kept after «{a.get('transcript', '')[-35:]}»")
        out.append(s)
    return out


TIGHT_MID, TIGHT_MID_KEEP = 0.32, 0.10     # her 2026-10-17 «too much space between my cuts», «decide when to leave a natural pause and when to make it tight, based on what is on screen»:
TIGHT_SENT, TIGHT_SENT_KEEP = 0.45, 0.17  # on a STILL picture (her face, or a screen where nothing happens) a hesitation >= 0.4 s mid-sentence -> 0.2 s, a sentence break >= 0.7 s -> 0.5 s (2026-10-17 round 2);
                                         # while the screen SHOWS something (skool_track.showing) the old, natural pacing below
# E101 (her 2026-10-26: «pause > 0.3 is too long»): the numbers above are now the DEFAULT EVERYWHERE (hesitation >= 0.32 s -> ~0.25 s, sentence break >= 0.45 s -> ~0.4 s) and the «screen shows something»
# exemption is OFF unless review/pace.json says {"tight_always": false}: a lesson where she types while she speaks is «showing something» the whole time, so nothing was ever trimmed.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_track import showing  # noqa: E402


def split_holes(cuts, W, cache, J, log):
    """trim the dead air at EDL time (no render, no read-back needed): inside every segment, consecutive words with a silent gap >= MID_HOLE mid-sentence (or >= LONG_WAIT
    anywhere) become two segments with the gap cut down. Returns (new cuts, [notes])."""
    out, notes = [], []
    tight_n, tight_s = [0], [0.0]
    try:                                                         # review/pace.json {"tight_always": true} (her 2026-10-26, ai-prompt-framework: «cuts are bad»: she TYPES the prompt on screen while she dictates it, so the screen
        tight_always = bool(json.load(open(Path(J) / "review" / "pace.json")).get("tight_always", True))     # «shows something» the whole time and every stumble pause stayed: «with ... the ... background ... softly blurred»)
    except Exception:
        tight_always = True                                      # E101: the default since 2026-10-26
    try:                                                         # E113: confirmed demo samples (transcript/samples.json, C2)
        import playback as _pb
        play = _pb.samples(J)
    except Exception:
        play = []
    for s in cuts:
        # E113 (google-flow-jessica 2026-11-09, Jessica's 638.9-642.9 line came back as three pieces, a 0.68 s cut, the PLAYBACK gate blocked at 83 %):
        # a demo sample she plays keeps the clip's own pauses: a gap inside a confirmed sample span is kept like an `acted` range; her own voice in the same
        # segment (a `playback` piece grown over her signpost) is paced as before (reviewer B: no blanket exemption for the whole segment)
        inside = [(p["start"], p["end"]) for p in play if p["clip"] == Path(s["clip"]).name and p["start"] < s["end"] and p["end"] > s["start"]]
        e = envelope(J, s["clip"], cache)
        lvl = float(np.percentile(e, 95))
        ws = []
        for w in W[s["clip"]]:
            if not (s["start"] <= (w["start"] + w["end"]) / 2 <= s["end"]):
                continue
            if w["end"] - w["start"] > 2.0:               # the aligner stretched one word over a silence ("i'm" 85.1-95.6 across a 10 s typing wait): its real speech is the sound runs
                # only the runs INSIDE this segment (2026-10-23: «you» aligned 227.57-229.73 over a 0.32 s segment 228.40-228.72; its runs outside the segment
                # made the «hole» cuts land outside it and split it into pieces that end before they start: splice aborted)
                rr = [(max(r0, s["start"]), min(r1, s["end"])) for r0, r1 in sound_runs(e, max(w["start"], s["start"]), min(w["end"], s["end"]))]
                rr = [r for r in rr if r[1] - r[0] > 0.01]
                if len(rr) >= 1:
                    ws += [{"w": w["w"], "start": r0, "end": r1} for r0, r1 in rr]
                    continue
            ws.append(w)
        cur = dict(s)
        for a_, b_ in zip(ws, ws[1:]):
            g = b_["start"] - a_["end"]
            if any(r0 < b_["start"] and r1 > a_["end"] for r0, r1 in s.get("acted", [])) \
                    or any(r0 - 0.1 <= a_["end"] and b_["start"] <= r1 + 0.1 for r0, r1 in inside):      # screen action she is doing (a click, a form): kept in real time, never trimmed as a pause
                continue
            mid = a_["w"].rstrip().endswith("...") or (not a_["w"].rstrip().endswith((".", "?", "!")) and b_["w"][:1].islower())
            # the gap is measured on the SOUND, not on the aligner's times (2026-10-17: «…our WhatsApp. | Then» kept 4.0 s: «Then» was aligned at 324.08 but
            # its sound starts at 323.77, so the speech test saw her voice inside the «gap» and left it whole): a sound run touching a word's edge is that word
            a_e, b_s = a_["end"], b_["start"]
            if g >= TIGHT_MID:
                rr = sound_runs(e, a_e - 0.02, b_s + 0.02)
                # a word's own tail can be two runs split by a 30 ms dip (2026-10-25, ai-models «desired»: the aligner ended the word at 257.87, its
                # tail ran 257.94-258.48, and that 0.5 s read as "speech in the gap", so a 5.9 s digital-silence wait stayed whole): runs chained
                # by gaps <= 0.1 s are ONE sound, on both sides
                if rr and rr[0][0] <= a_e + 0.15:
                    k = 0
                    while k + 1 < len(rr) and rr[k + 1][0] - rr[k][1] <= 0.1:
                        k += 1
                    a_e = max(a_e, rr[k][1])
                if rr and rr[-1][1] >= b_s - 0.15:
                    k = len(rr) - 1
                    while k - 1 >= 0 and rr[k][0] - rr[k - 1][1] <= 0.1 and rr[k - 1][1] > a_e:
                        k -= 1
                    b_s = min(b_s, rr[k][0])
                if b_s - a_e < 0.2:
                    continue
            tight = (b_s - a_e) >= TIGHT_MID and (tight_always or not showing(J, s["clip"], cache, a_e, b_s))
            if tight:
                if b_s - a_e < (TIGHT_MID if mid else TIGHT_SENT):
                    continue
                if not no_speech(e, lvl, a_e + 0.06, b_s - 0.06):
                    continue
                g = b_s - a_e
                a_ = dict(a_, end=a_e); b_ = dict(b_, start=b_s)
                keep = TIGHT_MID_KEEP if mid else TIGHT_SENT_KEEP
                tight_n[0] += 1; tight_s[0] += g - 2 * keep
            else:
                sent_gap = (not mid) and g >= SENT_HOLE
                if not ((mid and g >= MID_HOLE) or sent_gap or g >= LONG_WAIT):
                    continue
                if not (no_speech(e, lvl, a_["end"] + 0.1, b_["start"] - 0.1) or (g >= LONG_WAIT and no_speech(e, lvl, a_["end"] + 0.1, b_["start"] - 0.1, run_ms=400, margin=10.0))):
                    continue
                keep = LONG_KEEP if g >= LONG_WAIT else (SENT_KEEP if sent_gap else MID_KEEP)
            left_end, right_start = a_["end"] + keep, b_["start"] - keep
            if left_end >= right_start - 0.2 or left_end <= cur["start"] + 0.05 or right_start >= s["end"] - 0.05:
                continue
            right = dict(cur); right.pop("title", None)
            cur["end"] = round(left_end, 3); right["start"] = round(right_start, 3)
            out.append(cur); cur = right
            if not tight:
                notes.append(f"{s['clip']}: {g:.1f} s hole between «{a_['w']}» and «{b_['w']}» cut to {2 * keep:.1f} s")
        out.append(cur)
    for seg in out:
        wds = [w for w in W[seg["clip"]] if seg["start"] <= (w["start"] + w["end"]) / 2 <= seg["end"]]
        seg["transcript"] = " ".join(w["w"] for w in wds)
    if tight_n[0]:
        notes.append(f"pacing: {tight_n[0]} pause(s) on a still picture made tight ({tight_s[0]:.1f} s of dead air out); pauses while the screen shows something kept")
    return out, notes


TERM = (".", "?", "!")
CONJ = {"and", "so", "but", "then", "because", "which", "okay"}
FILL = {"okay", "ok", "so", "um", "uh", "yeah", "right", "alright", "well", "cut", "and", "now", "oh", "hmm"}


def complete_sentences(cuts, W, notes):
    """a kept segment that stops in the MIDDLE of a sentence (her 2026-10-15 outro: "...transform this workflow into" | 1.5 s | "an AI agent so that it's actually valuable.") is
    extended to that sentence's last word, when the raw goes straight on in lower case within 3 s and the end is <= 10 s away and no other kept segment is in the way.
    The pause inside the extended sentence is then trimmed by split_holes like any other. A clause that starts with and/so/but/then is a new clause, not a cut-off one."""
    for i, sg in enumerate(cuts):
        if sg.get("lock_end"):                                # an end the read-back set on purpose (a marker or a restart cut out): never re-extended
            continue
        ws = W[sg["clip"]]
        inside = [k for k, w in enumerate(ws) if sg["start"] <= (w["start"] + w["end"]) / 2 <= sg["end"]]
        if not inside:
            continue
        k = inside[-1]
        lw = ws[k]
        if lw["w"].rstrip().endswith(TERM + (":", ";")) or k + 1 >= len(ws):
            continue
        nw = ws[k + 1]
        if not nw["w"][:1].islower() or nw["w"].lower().strip(",.") in CONJ or nw["start"] - lw["end"] > 3.0:
            continue
        je = next((j for j in range(k + 1, min(k + 16, len(ws))) if ws[j]["w"].rstrip().endswith(TERM)), None)
        if je is None or ws[je]["end"] - lw["end"] > 10.0:
            continue
        between = [ws[j]["w"].lower().strip(".,!?") for j in range(k + 1, je + 1)]
        if between.count("cut") >= 2:                         # her marker "cut, cut" sits inside the span: the take was abandoned here, never complete INTO it (2026-10-15 segment 150)
            continue
        end = ws[je]
        new_end = end["end"] + 0.15
        if je + 1 < len(ws):                                  # she goes straight on ("reply. It will..."): the pad must not swallow the next sentence's first word
            new_end = min(new_end, max(end["end"] + 0.03, ws[je + 1]["start"] - 0.03))
        nxt = cuts[i + 1] if i + 1 < len(cuts) else None
        if nxt and nxt["clip"] == sg["clip"] and nxt["start"] < new_end + 0.05:
            continue
        if nxt and nxt["clip"] == sg["clip"]:                # 2026-11-18 («…GitHub repos | this repos. | 2.5 s | This repos kind of…»): the words that would be
            opening = [norm(w["w"]) for w in ws if nxt["start"] <= (w["start"] + w["end"]) / 2 <= nxt["end"]][:len(between)]   # added are the opening of the NEXT kept
            first = min((w["start"] for w in ws if nxt["start"] <= (w["start"] + w["end"]) / 2 <= nxt["end"]), default=nxt["start"])
            if opening and opening == [norm(x) for x in between] and (len(between) > 1 or first - end["end"] > 0.7):  # ONE equal word needs a stop too («…that's | it.» «It will…» is no restart)                                                           # segment said once before: a false start
                notes.append(f"{sg['clip']}: segment ending «{lw['w']}» NOT completed to «{end['w']}»: «{' '.join(between)}» is a false start of the next kept segment")
                sg["lock_end"] = True                         # a restart cut out on purpose: the edge audit below must not re-extend it or call it cut in half
                continue
        notes.append(f"{sg['clip']}: segment ending «{lw['w']}» completed to «{end['w']}» ({sg['end']:.2f} -> {new_end:.2f})")
        sg["end"] = round(new_end, 3)
    return cuts


def stray_starts(cuts, W, notes):
    """a segment whose LAST word is the first word of a sentence the editor dropped ("...any email reply. It | will be ..." -> the take ends on a stray "It",
    2026-10-15 segment 151): the end moves back to the sentence boundary before it."""
    for sg in cuts:
        ws = W[sg["clip"]]
        inside = [k for k, w in enumerate(ws) if sg["start"] <= (w["start"] + w["end"]) / 2 <= sg["end"]]
        if len(inside) < 2:
            continue
        k = inside[-1]; lw, pw = ws[k], ws[k - 1]
        if not pw["w"].rstrip().endswith(TERM) or lw["w"].rstrip().endswith(TERM) or k + 1 >= len(ws):
            continue
        nw = ws[k + 1]
        if nw["start"] - lw["end"] > 0.3 or len(lw["w"].strip(".,")) > 4:
            continue
        new_end = round(pw["end"] + 0.12, 3)
        if new_end > sg["start"] + 0.5:
            notes.append(f"{sg['clip']}: stray sentence start «{lw['w']}» dropped from the end ({sg['end']:.2f} -> {new_end:.2f})")
            sg["end"] = new_end
    return cuts


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def fill_short_holes(cuts, W, notes):
    """two kept segments of one clip with a hole <= 1.5 s between them that still holds 1-4 of her words, the first ending MID-sentence ("...it's snippet | as of now | it's empty",
    2026-10-15 segment 62): the editor cut a clause inside a sentence; the words come back (a jump cut inside a sentence is never worth 0.9 s)."""
    out = []
    for sg in cuts:
        # her 2026-10-16 ("a token is 75 % of a word": "So we will count in tokens, not in words." was cut between two kept lines): a hole <= 6 s that is
        # one or two WHOLE sentences of hers (starts after a sentence end, ends on sentence punctuation) comes back, unless it repeats a neighbour
        if out and out[-1]["clip"] == sg["clip"] and not sg.get("title") and not out[-1].get("lock_end") and not sg.get("lock_start") and 1.5 < sg["start"] - out[-1]["end"] <= 6.0:
            prev = out[-1]; ws = W[sg["clip"]]
            inside = [k for k, w in enumerate(ws) if prev["start"] <= (w["start"] + w["end"]) / 2 <= prev["end"]]
            hole = [w for w in ws if prev["end"] < (w["start"] + w["end"]) / 2 < sg["start"]]
            if inside and 3 <= len(hole) <= 16 and ws[inside[-1]]["w"].rstrip().endswith(TERM) and hole[-1]["w"].rstrip().endswith(TERM):
                def bag(t): return set(re.sub(r"[^a-z0-9' ]", " ", t.lower()).split())
                hb = bag(" ".join(w["w"] for w in hole))
                dup = any(hb and len(hb & bag(n)) / len(hb) >= 0.75 for n in (prev.get("transcript", ""), sg.get("transcript", "")))
                if not dup and not any(norm(w["w"]) == "cut" for w in hole):
                    notes.append(f"{sg['clip']}: a whole sentence restored between two kept lines ({prev['end']:.2f}-{sg['start']:.2f}): «{' '.join(w['w'] for w in hole)[:90]}»")
                    prev["end"] = sg["end"]; prev["sid"] = list(dict.fromkeys(prev.get("sid", []) + sg.get("sid", [])))
                    wd = [w for w in ws if prev["start"] <= (w["start"] + w["end"]) / 2 <= prev["end"]]
                    prev["transcript"] = " ".join(w["w"] for w in wd)
                    continue
        if out and out[-1]["clip"] == sg["clip"] and not sg.get("title") and not out[-1].get("lock_end") and not sg.get("lock_start") and 0 < sg["start"] - out[-1]["end"] <= 1.5 \
                and not out[-1].get("keep") and not sg.get("keep"):     # E92: a hand cut between two kept segments is never undone
            prev = out[-1]; ws = W[sg["clip"]]
            inside = [k for k, w in enumerate(ws) if prev["start"] <= (w["start"] + w["end"]) / 2 <= prev["end"]]
            hole = [w for w in ws if prev["end"] < (w["start"] + w["end"]) / 2 < sg["start"]]
            hesit = len(hole) == 1 and norm(hole[0]["w"]) in HESIT_WORDS and sg["start"] - hole[0]["end"] >= 0.7   # E92: «use a [1.0 s] CapCut»: a lone article before her pause is a hesitation, never restored
            if inside and 1 <= len(hole) <= 4 and not hesit and not ws[inside[-1]]["w"].rstrip().endswith(TERM):
                notes.append(f"{sg['clip']}: {len(hole)} dropped word(s) «{' '.join(w['w'] for w in hole)}» restored inside a sentence ({prev['end']:.2f}-{sg['start']:.2f})")
                prev["end"] = sg["end"]; prev["sid"] = list(dict.fromkeys(prev.get("sid", []) + sg.get("sid", [])))
                wd = [w for w in ws if prev["start"] <= (w["start"] + w["end"]) / 2 <= prev["end"]]
                prev["transcript"] = " ".join(w["w"] for w in wd)
                continue
        out.append(dict(sg))
    return out


HESIT_WORDS = {"a", "an", "the"}


def inner_restarts(cuts, W, notes):
    """E92 (2026-10-24, «the different … the different between Wise and ChatGPT»): a 2-3 word run said twice back to back INSIDE one kept segment, with a pause
    after the first copy, is a restart nobody else sees (the join judges read only joins, the read-back's restart detector needs 4 words). The first copy is cut:
    the segment ends before it and a new one starts on the second copy. A hand-kept segment is left alone."""
    out = []
    for sg in cuts:
        ws = W[sg["clip"]]
        inside = [w for w in ws if sg["start"] <= (w["start"] + w["end"]) / 2 <= sg["end"]] if not sg.get("keep") and not sg.get("title") else []
        cut_at = None
        for i in range(len(inside)):
            for L in (3, 2):
                a_, b_ = inside[i:i + L], inside[i + L:i + 2 * L]
                if len(b_) < L or [norm(w["w"]) for w in a_] != [norm(w["w"]) for w in b_] or not all(norm(w["w"]) for w in a_):
                    continue
                opens = i == 0 or inside[i - 1]["w"].rstrip().endswith(TERM + (",",)) or a_[0]["start"] - inside[i - 1]["end"] >= 0.4   # a restart BEGINS a phrase («assistant. The different | the different between»); «this is the row number | row number is» does not
                if opens and b_[0]["start"] - a_[-1]["end"] >= 0.25 and b_[-1]["end"] - a_[0]["start"] <= 4.0 and not a_[-1]["w"].rstrip().endswith(TERM + (",",)):
                    cut_at = (a_[0], b_[0]); break
            if cut_at:
                break
        if not cut_at:
            out.append(sg); continue
        a0, b0 = cut_at
        left = dict(sg); right = dict(sg); right.pop("title", None)
        left["end"] = round(a0["start"] - 0.03, 3); left["lock_end"] = True
        right["start"] = round(b0["start"] - 0.05, 3); right["lock_start"] = True
        for part in (left, right):
            wd = [w for w in ws if part["start"] <= (w["start"] + w["end"]) / 2 <= part["end"]]
            part["transcript"] = " ".join(w["w"] for w in wd)
        notes.append(f"{sg['clip']}: a restart inside a segment cut («{a0['w']} …» said twice, {a0['start']:.2f} -> {b0['start']:.2f})")
        if left["end"] - left["start"] >= 0.5 and left["transcript"]:
            out.append(left)
        out.append(right)
    return out


SIGNPOST = ("we covered", "we have covered", "we've covered", "next,", "next up", "now that", "let's move on", "moving on", "so far we", "to recap", "in this lesson we")


FORBID = []


sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import is_trial_reminder  # noqa: E402


def trial_reminders(ws):
    """[(t0, t1, text)] of every sentence that reminds the viewer to cancel a free trial («Don't forget to cancel your free trial so that you don't get
    charged. I will cancel as well by the end of this tutorial.»: both sentences, the second only rides on the first)"""
    sents, cur = [], []
    for w in ws:
        if w.get("start") is None:
            continue
        cur.append(w)
        if str(w["w"]).rstrip().endswith((".", "?", "!")):
            sents.append(cur); cur = []
    if cur:
        sents.append(cur)
    out, prev_hit = [], False
    for sn in sents:
        txt = " ".join(str(w["w"]) for w in sn)
        real = is_trial_reminder(txt)
        if real or (prev_hit and re.search(r"\bcancel\w*\b", txt, re.I) and len(sn) <= 16):
            out.append((float(sn[0]["start"]) - 0.05, float(sn[-1]["end"]) + 0.05, txt))
        prev_hit = real
    return out


def drop_abandoned(cuts, W, notes):
    """her 2026-10-17 («speech the cuts are bad, not coherent end to end»): an INVARIANT, run after every helper that restores speech (complete_sentences,
    fill_short_holes, keep_signposts, ensure_lists, bridge_actions): no word of a take she abandoned with «cut, cut» (skool-takes.abandoned_spans: back to where
    she last began the line she restarts with) survives. keep_signposts had brought back «Next, we are going to use the webhook…» and «Next, after we created
    the One account…» from two abandoned plan takes, so the plan was heard three times in pieces. A «keep»: true segment (a hand decision) is never touched."""
    import importlib.util
    sp = importlib.util.spec_from_file_location("skool_takes", str(Path(__file__).resolve().parent / "skool-takes.py"))
    T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
    spans = {clip: T.abandoned_spans(ws) for clip, ws in W.items()}
    for clip, ws in W.items():                             # her rule (2026-10-16, again 2026-10-17 «cut the parts "don't forget to cancel your free trial"»): a reminder to
        for a, b, txt in trial_reminders(ws):              # cancel a free trial / not get charged never reaches the video
            spans.setdefault(clip, []).append((a, b))
            notes.append(f"{clip}: trial reminder cut {a:.1f}-{b:.1f} s («{txt[:60]}»)")
    for clip, a, b in FORBID:                              # lines the coherence repair dropped on purpose (skool-takes.repair): no helper restores them either
        spans.setdefault(clip, []).append((float(a), float(b)))
    out = []
    for sg in cuts:
        parts = [sg]
        if not sg.get("keep"):
            for a, b in spans.get(sg["clip"], []):
                nxt = []
                for q in parts:
                    qa, qb = float(q["start"]), float(q["end"])
                    if b <= qa or a >= qb:
                        nxt.append(q); continue
                    notes.append(f"{sg['clip']}: abandoned take {a:.1f}-{b:.1f} s kept out of segment {qa:.2f}-{qb:.2f} («{str(q.get('transcript', ''))[:60]}»)")
                    if a - qa >= 0.3:
                        nxt.append(dict(q, end=round(a, 3), lock_end=True))
                    if qb - b >= 0.3:
                        nxt.append(dict(q, start=round(b, 3), lock_start=True))
                parts = nxt
        for q in parts:
            if q is not sg:
                q["transcript"] = " ".join(w["w"] for w in W[q["clip"]] if q["start"] <= (w["start"] + w["end"]) / 2 <= q["end"])
        out += parts
    return out


def keep_signposts(cuts, W, notes):
    """a SIGNPOST sentence ("We covered how to use OAuth for Gmail and for Google Sheet.", "Next, the API key") is the lesson's structure (her note 2026-10-15,
    "you cut 'we covered OAuth for Gmail and Sheets'"); the editorial prompt says SIGNPOSTS STAY, yet the fresh 32-min build dropped that exact line again
    (its sentence id was missing from the list the editor saw). Deterministic: every raw sentence that opens with a signpost phrase, is whole (ends on
    sentence punctuation, 0.8-15 s) and is not kept (< 50 % of its span inside a kept segment) comes back as its own segment, unless she retakes it
    (the same first 4 words start a KEPT sentence within the next 60 s)."""
    TERMS = (".", "?", "!")
    for clip, ws in W.items():
        sents, cur = [], []
        for w in ws:
            cur.append(w)
            if w["w"].rstrip().endswith(TERMS):
                sents.append(cur); cur = []
        if cur:
            sents.append(cur)
        mine = [c for c in cuts if c["clip"] == clip]
        def kept_frac(a, b):
            return sum(max(0.0, min(b, c["end"]) - max(a, c["start"])) for c in mine) / max(0.01, b - a)
        for si, sent in enumerate(sents):
            text = " ".join(w["w"] for w in sent)
            low = text.lower().lstrip("\"'(")
            if not low.startswith(SIGNPOST):
                continue
            a, b = sent[0]["start"], sent[-1]["end"]
            if not (0.8 <= b - a <= 15.0) or kept_frac(a, b) >= 0.5:
                continue
            head = " ".join(w["w"].lower().strip(".,!?") for w in sent[:4])
            retaken = any(" ".join(w["w"].lower().strip(".,!?") for w in s2[:4]) == head and 0 < s2[0]["start"] - b <= 60.0
                          and kept_frac(s2[0]["start"], s2[-1]["end"]) >= 0.5 for s2 in sents[si + 1:si + 40])
            if retaken:
                continue
            prev_end = max([c["end"] for c in mine if c["end"] <= a + 0.05] or [0.0])
            nxt = next((w for w in ws if w["start"] > b), None)
            start = max(prev_end, a - 0.15); end = b + 0.12
            if nxt:
                end = min(end, max(b + 0.03, nxt["start"] - 0.03))
            seg = {"clip": clip, "start": round(start, 3), "end": round(end, 3), "transcript": text, "beat": True, "sid": [], "signpost": True}
            # placed right after the last kept segment of this clip that ends before it (never a global sort: a multi-clip EDL keeps its authored order)
            after = [i for i, c in enumerate(cuts) if c["clip"] == clip and c["end"] <= a + 0.05]
            cuts.insert((after[-1] + 1) if after else 0, seg); mine.append(seg)
            notes.append(f"{clip}: signpost restored «{text[:70]}» ({start:.2f}-{end:.2f})")
    return cuts


def ensure_lists(cuts, W, notes):
    """a LIST she says while writing it ("...arrive on Gmail ... instagram ... tiktok ... whatsapp ... facebook or meta ... on the company website": short lower-case phrases with
    pauses between) must stay whole (her 2026-10-15 note); the editorial pass dropped every item. A run of >= 3 consecutive short phrases (<= 4 words, no sentence punctuation,
    not filler) plus the phrase that leads into it is added back as one segment per phrase unless it is already kept. Capped at 45 s."""
    added_total = 0.0
    for clip, ws in W.items():
        groups, cur = [], []
        for w in ws:
            if cur and w["start"] - cur[-1]["end"] >= 1.2:
                groups.append(cur); cur = []
            cur.append(w)
        if cur:
            groups.append(cur)
        def item(g):
            t = g[0]["w"].lower().strip(",.")
            return len(g) <= 4 and not g[-1]["w"].rstrip().endswith(TERM) and g[0]["w"][:1].islower() and t not in FILL
        i = 0
        while i < len(groups):
            if not item(groups[i]):
                i += 1; continue
            j = i
            while j < len(groups) and item(groups[j]):
                j += 1
            if j - i >= 3:
                run = groups[i:j]
                if i > 0 and len(groups[i - 1]) <= 8 and groups[i][0]["start"] - groups[i - 1][-1]["end"] < 25 and groups[i - 1][0]["w"][:1].islower():
                    run = [groups[i - 1]] + run          # the lead-in phrase ("...can arrive on Gmail")
                for g in run:
                    a, b = g[0]["start"] - 0.12, g[-1]["end"] + 0.15
                    kept = sum(max(0.0, min(b, c["end"]) - max(a, c["start"])) for c in cuts if c["clip"] == clip)
                    if kept >= 0.8 * (b - a) or added_total + (b - a) > 45:
                        continue
                    pos = next((q for q, c in enumerate(cuts) if c["clip"] == clip and c["start"] > a), len(cuts))
                    if pos > 0 and cuts[pos - 1]["clip"] == clip:
                        a = max(a, cuts[pos - 1]["end"] + 0.05)
                    if pos < len(cuts) and cuts[pos]["clip"] == clip:
                        b = min(b, cuts[pos]["start"] - 0.05)
                    if b - a < 0.3:
                        continue
                    cuts.insert(pos, {"clip": clip, "start": round(a, 3), "end": round(b, 3), "beat": True, "sid": [], "added": "list"})
                    added_total += b - a
                    notes.append(f"{clip}: list item «{' '.join(x['w'] for x in g)}» kept ({a:.2f}-{b:.2f})")
            i = j
    return cuts


# words a sentence cannot end on: a cut after one of these IS mid-sentence, whatever the pause
DANGLING = {"a", "an", "the", "to", "into", "of", "for", "with", "in", "on", "at", "by", "from", "and", "or", "but", "so", "that", "which", "is", "are", "was", "be", "it", "this", "these", "those", "your", "my", "our", "their", "i", "we", "you", "will", "can", "would", "should", "as", "if", "when", "because", "then", "than", "not", "also", "just"}


def reindex_cards(J, cuts):
    crp = J / "review/cut-report.json"
    if not crp.exists():
        return
    cr = json.load(open(crp))
    def seg_of(sid):
        for i, g in enumerate(cuts):
            if sid in g.get("sid", []):
                return i
        for i, g in enumerate(cuts):
            if g.get("sid") and min(g["sid"]) >= sid:
                return i
        return None
    for c in cr.get("cards", []):
        for key, sk in (("first_sid", "before_seg"), ("spoken_sid", "spoken_seg")):
            if c.get(key) is not None and seg_of(c[key]) is not None:
                c[sk] = seg_of(c[key])
        if c.get("first_t") is not None:     # by TIME: sid membership puts the card at the start of a merged segment that holds EARLIER sentences
            hit = next((i for i, g in enumerate(cuts) if g["clip"] == c.get("first_clip", g["clip"]) and g["end"] > c["first_t"] - 0.05), None)
            if hit is not None:
                c["before_seg"] = hit
    json.dump(cr, open(crp, "w"), indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else (Path(__file__).resolve().parents[1] / "projects") / a.job
    J = J.resolve()
    _cd = json.load(open(J / "transcript/cuts.json")); cuts = _cd["segments"]
    FORBID[:] = _cd.get("forbid", [])
    W = {c["clip"]: c["words"] for c in json.load(open(J / "transcript/words.json"))["clips"]}
    cache, rows, blockers, moved = {}, [], [], 0
    soft = []
    pre_notes = []
    tail_soft = []
    try:
        hand = bool(json.load(open(J / "review/cut-report.json")).get("hand"))
    except Exception:
        hand = False
    if hand:                                              # a hand-built EDL (cut-report "hand": true) is exactly what she / the editor decided: nothing dropped on purpose comes back (2026-10-16: «Next, we are going to use the webhook» was restored three times)
        pre_notes.append("hand-built EDL: no sentence is restored, only the edges are measured")
    else:
        cuts = stray_starts(cuts, W, pre_notes)              # before complete_sentences: a stray "It" must not be "completed" into the next (dropped) sentence
        cuts = complete_sentences(cuts, W, pre_notes)
        cuts = fill_short_holes(cuts, W, pre_notes)
        cuts = keep_signposts(cuts, W, pre_notes)         # a dropped 'we covered ...' sentence comes back (her 2026-10-15 note; the editor dropped it twice)
        cuts = ensure_lists(cuts, W, pre_notes)
    cuts = bridge_actions(cuts, W, J, cache, pre_notes)
    cuts = drop_abandoned(cuts, W, pre_notes)             # the invariant: whatever the helpers above restored, an abandoned take never comes back
    cuts = inner_restarts(cuts, W, pre_notes)             # E92: a 2-3 word restart inside one segment loses its first copy
    if cuts and not tail_given(cuts[-1]):              # the last word is never clipped by the end of the video («Keep up the goop do», 2026-10-16): 0.5 s of its own tail, up to the next word
        last = cuts[-1]; nxt_ = [w["start"] for w in W[last["clip"]] if w["start"] > last["end"] + 0.02]   # ONCE per end (E112): an end this script already measured got it
        room = (min(nxt_) - 0.15 - last["end"]) if nxt_ else 0.5
        if room > 0.05:
            last["end"] = round(last["end"] + min(0.5, room), 3)
    for c_ in cuts:                                        # no segment ends after the file does (2026-10-26: the 0.5 s tail above ran 0.24 s past a 589.40 s raw and the picture stage stopped)
        lim_ = raw_limit(J, c_["clip"])
        if float(c_["end"]) > lim_:
            pre_notes.append(f"{c_['clip']}: a segment ended at {float(c_['end']):.2f} s but the recording ends at {lim_:.2f} s: the end is held at the end of the file")
            c_["end"] = round(lim_, 3)
    for clip_, ws_ in W.items():                           # the transcription can END before the recording does («Keep up the good work» said again after «cut, cut», 2026-10-16): sound after the last word is named
        try:
            e_ = envelope(J, clip_, cache); lvl_ = float(np.percentile(e_, 95)); t_end = len(e_) * HOP / SR; t_ = max(w["end"] for w in ws_) + 0.4
            if t_ < t_end - 0.5 and not no_speech(e_, lvl_, t_, t_end - 0.05):
                pre_notes.append(f"{clip_}: speech continues after the last transcribed word ({t_ - 0.4:.1f} s of {t_end:.1f} s): check for a retake of the closing line")
                tail_soft.append(f"{clip_}: the recording holds speech after the last transcribed word at {t_ - 0.4:.1f} s (a retake of the closing line?): check it by ear")
        except Exception:
            pass
    cuts, hole_notes = split_holes(cuts, W, cache, J, None)
    hole_notes = pre_notes + hole_notes
    if hole_notes and a.fix:
        reindex_cards(J, cuts)
    ORIG = [(c["clip"], float(c["start"]), float(c["end"])) for c in cuts]
    for i, s in enumerate(cuts):
        # A SEGMENT WHOSE EDGES WERE ALREADY MEASURED AND THAT HAS NOT CHANGED SINCE IS NOT MEASURED AGAIN (2026-10-19, 32-min run: the audit after a read-back fix moved
        # 109 edges of untouched segments, so none of the 181 picture clips could be reused and the voice had to fill 6 s of edges): the edges the first pass settled
        # stay, its findings are carried over (the segment number in a message is rewritten to the current one). A changed segment (a trim, a split) is audited fresh.
        if s.get("edges_done") == [round(float(s["start"]), 3), round(float(s["end"]), 3)] and not os.environ.get("EDGES_FORCE"):
            for kind_, lst_ in (("b", blockers), ("s", soft)):
                lst_.extend(m_.replace("segment @@ ", f"segment {i} ", 1) for m_ in (s.get("edges_msgs") or {}).get(kind_, []))
            rows.append({"seg": i, "start": float(s["start"]), "end": float(s["end"]), "notes": ["edges already measured, unchanged since: kept"]})
            continue
        n_b, n_s = len(blockers), len(soft)
        e = envelope(J, s["clip"], cache)
        ws = W[s["clip"]]
        st, en = float(s["start"]), float(s["end"])
        # a silent HOLE between two segments of one clip (a typing wait, a hesitation) is shared: each edge may search only up to the HOLE'S MIDDLE, otherwise the end
        # slides to the far side of the hole and the next start back to the near side and the two cross (segments overlap, splice aborts: 2026-10-15, hole 336.49-337.23)
        mid_next = mid_prev = None
        if i + 1 < len(ORIG) and ORIG[i + 1][0] == s["clip"] and ORIG[i + 1][1] > ORIG[i][2]:
            mid_next = (ORIG[i][2] + ORIG[i + 1][1]) / 2
        if i > 0 and ORIG[i - 1][0] == s["clip"] and ORIG[i][1] > ORIG[i - 1][2]:
            mid_prev = (ORIG[i - 1][2] + ORIG[i][1]) / 2
        # the aligner stretches a word over a silent hole ("i'm" 85.13-95.64 across a 10 s typing pause): its true span is where the SOUND is (the last run)
        def eff(w):
            if w["end"] - w["start"] > 1.5:
                rr = sound_runs(e, w["start"], w["end"])
                return (rr[-1][0], rr[-1][1]) if rr else (w["end"] - 0.3, w["end"])
            return (w["start"], w["end"])
        E = {id(w): eff(w) for w in ws if st - 12 < w["start"] < en + 12}
        # a FALSE START the aligner hid: one long "word" holding two sound runs with a silent gap between them ("Here's the problem that, | here's what problem we are solving"
        # was aligned as Here's + what[1.7 s]); everything before the last run, when it sits in the first 3 s of the segment, is the abandoned attempt: the segment starts at the last run
        pre = [w for w in ws if id(w) in E and E[id(w)][1] > st + 0.02 and E[id(w)][0] < en - 0.02][:3]
        for w in pre:
            if w["end"] - w["start"] > 1.0:
                rr = sound_runs(e, w["start"], w["end"] + 0.1)
                jb = [j for j in range(1, len(rr)) if rr[j][0] - rr[j - 1][1] >= 0.25]      # the last silent gap inside the word: what follows it is the real line
                if jb and rr[jb[-1]][0] - st < 3.0 and rr[jb[-1]][0] > st + 0.4:
                    j = jb[-1]
                    E[id(w)] = (rr[j][0], max(w["end"], rr[j][0] + 0.2))
                    new_st = rr[j][0] - 0.04
                    rows_note = f"false start before «{w['w']}» (unaligned speech {st:.2f}-{rr[j - 1][1]:.2f}): start moved {st:.3f} -> {new_st:.3f}"
                    st = new_st
                    break
        else:
            rows_note = None
        inside = [w for w in ws if id(w) in E and E[id(w)][1] > st + 0.02 and E[id(w)][0] < en - 0.02]
        if not inside:
            (soft if s.get("keep") else blockers).append(f"segment {i}: no words inside {st:.2f}-{en:.2f}" + (" (a hand-kept take the transcription does not hold: check by ear)" if s.get("keep") else ""))
            continue
        fw, lw = inside[0], inside[-1]
        fs, le = E[id(fw)][0], E[id(lw)][1]
        # a word the aligner stretched over a silent hole ("how" 336.23-337.63 across a 1.2 s pause, the sound is only its first 0.2 s): the kept part of the word is the
        # sound run on THIS side of the cut, otherwise the "word must stay whole" rule pushes the end (and the next start) across the whole hole and the two segments overlap
        if lw["end"] - lw["start"] > 0.9:
            rr = sound_runs(e, lw["start"], lw["end"])
            inr = [r_ for r_ in rr if r_[0] < en - 0.02]
            if len(rr) > 1 and inr:
                le = min(le, inr[-1][1])
        if fw["end"] - fw["start"] > 0.9:
            rr = sound_runs(e, fw["start"], fw["end"])
            inr = [r_ for r_ in rr if r_[1] > st + 0.02]
            if len(rr) > 1 and inr:
                fs = max(fs, inr[0][0])
        prevw = max((w for w in ws if id(w) in E and E[id(w)][1] <= fs + 1e-6 and w is not fw), key=lambda w: E[id(w)][1], default=None)
        nextw = min((w for w in ws if id(w) in E and E[id(w)][0] >= le - 1e-6 and w is not lw), key=lambda w: E[id(w)][0], default=None)
        row = {"seg": i, "start": st, "end": en, "first": fw["w"], "last": lw["w"], "notes": [rows_note] if rows_note else []}
        stray_ = False
        if len(inside) >= 2 and inside[-2]["w"].rstrip().endswith(TERM) and not lw["w"].rstrip().endswith(TERM) and len(lw["w"].strip(".,")) <= 4:
            j_ = ws.index(lw)
            if j_ + 1 < len(ws) and E.get(id(ws[j_ + 1]), (ws[j_ + 1]["start"],))[0] - E[id(lw)][1] <= 0.3:
                # a stray first word of a sentence she went straight on with ("...email reply. It | will be..."): the segment ends on the sentence before it
                row["notes"].append(f"stray sentence start «{lw['w']}» dropped from the end"); moved += 1; stray_ = True
                lw = inside[-2]; le = E[id(lw)][1]; inside = inside[:-1]; row["last"] = lw["w"]
        # A SENTENCE CUT IN HALF IS REPAIRED, NOT DELIVERED (2026-10-17, 32-min lesson: «...the items | the raw goes on» was a named blocker in the delivered
        # file): when the last kept word has no sentence punctuation and the raw goes straight on (< 0.9 s) in the same sentence, the segment is EXTENDED to
        # that sentence's last word, unless the span is long, not contiguous, or belongs to another kept segment (then the old blocker logic judges it).
        if nextw and not s.get("keep") and not s.get("lock_end") and not lw["w"].rstrip().endswith(TERM + (":", ";")) and E[id(nextw)][0] - le < 0.9 \
                and nextw["w"][:1].islower() and nextw["w"].lower().strip(",.") not in ("and", "so", "but", "then", "because", "which", "okay"):
            j_ = ws.index(lw); cand, prev_e = [], le
            for w_ in ws[j_ + 1:j_ + 16]:
                if id(w_) not in E or E[id(w_)][0] - prev_e >= 0.9 or E[id(w_)][1] - le > 8.0:
                    cand = []; break
                cand.append(w_); prev_e = E[id(w_)][1]
                if w_["w"].rstrip().endswith(TERM):
                    break
            else:
                cand = []
            if cand and cand[-1]["w"].rstrip().endswith(TERM):
                span_end = E[id(cand[-1])][1]
                taken_ = any(k_ != i and c_["clip"] == s["clip"] and c_["start"] < span_end + 0.02 and c_["end"] > le + 0.05 for k_, c_ in enumerate(cuts))
                if not taken_:
                    inside = inside + cand; lw = cand[-1]; le = span_end; row["last"] = lw["w"]
                    nextw = min((w for w in ws if id(w) in E and E[id(w)][0] >= le - 1e-6 and w is not lw), key=lambda w: E[id(w)][0], default=None)
                    en = le + JOINT_PAD if nextw is None else max(le + 0.05, min(le + JOINT_PAD, E[id(nextw)][0] - 0.03))
                    s["transcript"] = (str(s.get("transcript", "")).rstrip() + " " + " ".join(w["w"] for w in cand)).strip()
                    moved += 1; row["notes"].append(f"cut mid-sentence: extended to the sentence end «{lw['w']}» at {le:.2f} s")
                    soft.append(f"segment {i} was cut mid-sentence: extended to the sentence end «{' '.join(w['w'] for w in cand)}» (to {le:.2f} s)")
        if rows_note:
            moved += 1
        # START
        if not quiet(e, st - 0.03, st + 0.02):
            c, found = st, None
            lo_bound = (E[id(prevw)][1] - 0.005) if prevw else 0.0       # never back INTO the word before (a deleted stutter must stay deleted)
            if mid_prev is not None:
                lo_bound = max(lo_bound, mid_prev)
            for k in range(1, int(SEARCH / 0.005) + 1):
                c = st - k * 0.005
                if c < max(0.0, lo_bound):
                    break
                if quiet(e, c - 0.03, c + 0.02):
                    found = c; break
            if found is None:
                found = soft_spot(e, max(0.0, lo_bound, st - SEARCH), fs - 0.03)
                if found is not None:
                    row["notes"].append(f"start {st:.3f}: no silent frame, moved to the quietest spot {found:.3f} (<= -42 dBFS)")
            if found is not None:
                row["notes"].append(f"start {st:.3f} was in sound: moved to {found:.3f}")
                st = found; moved += 1
            else:
                row["notes"].append("START in continuous sound (no silent spot within 0.9 s)")
                blockers.append(f"segment {i} start {st:.2f} s ({s['clip']}): continuous sound, a word may be clipped: «{fw['w']}…»")
        if st > fs - 0.02:
            st = fs - 0.04
            row["notes"].append(f"start pulled to {st:.3f}: the first word «{fw['w']}» began at {fs:.3f}")
            moved += 1
        # END
        if not quiet(e, en - 0.02, en + 0.03):
            limit = (E[id(nextw)][0] - 0.03) if nextw else en + SEARCH
            if mid_next is not None:
                limit = min(limit, mid_next)
            found = None
            for k in range(1, int(SEARCH / 0.005) + 1):
                c = en + k * 0.005
                if c > limit:
                    break
                if quiet(e, c - 0.02, c + 0.03):
                    found = c; break
            if found is None:
                found = soft_spot(e, le + 0.03, min(limit, en + SEARCH))
                if found is not None:
                    row["notes"].append(f"end {en:.3f}: no silent frame, moved to the quietest spot {found:.3f} (<= -42 dBFS)")
            if found is not None:
                row["notes"].append(f"end {en:.3f} was in sound: moved to {found:.3f}")
                en = found; moved += 1
            else:
                row["notes"].append("END in continuous sound")
                blockers.append(f"segment {i} end {en:.2f} s ({s['clip']}): continuous sound after «{lw['w']}», a tail may be clipped")
        # A GAP INSIDE A WORD IS NOT ITS END (2026-10-17, her «words cut off» at 2:24: «UniPile.» aligned 6.68-6.98, its «p» closure is silent at 7.15-7.18,
        # «-pile» runs at speech level to 7.50: the end stopped in the closure and cut the syllable): speech-level sound starting within 0.15 s after the end,
        # with no transcribed word of its own, is the rest of the last word: the end moves through it to the next real silence (up to 3 times, never past the
        # next word or the hole's middle)
        lvl_ = float(np.percentile(e, 95))
        cap_ = min([x for x in ((E[id(nextw)][0] - 0.03) if nextw else None, mid_next) if x is not None], default=en + 1.5)
        for _ in range(3):
            rr = [r for r in sound_runs(e, en, min(cap_, en + 0.6), floor=-40.0) if r[1] - r[0] >= 0.06]
            if not rr or rr[0][0] - en > 0.15:
                break
            r0, r1 = rr[0]
            pk = float(np.max(e[int(r0 * SR / HOP):max(int(r0 * SR / HOP) + 1, int(r1 * SR / HOP))]))
            if pk < lvl_ - 14 or any(r0 - 0.05 <= w["start"] <= r1 for w in ws if w is not lw and w["start"] > le - 0.02):
                break
            nxt_q = next((c / 1000 for c in range(int(r1 * 1000), int(min(cap_, r1 + 0.4) * 1000), 5) if quiet(e, c / 1000 - 0.02, c / 1000 + 0.03)), None)
            if nxt_q is None:
                break
            row["notes"].append(f"end {en:.3f} sat in a gap inside «{lw['w']}»: moved past its last syllable to {nxt_q:.3f}")
            en = nxt_q; moved += 1
        if en < le + 0.02:
            en = le + 0.05
            row["notes"].append(f"end pushed to {en:.3f}: the last word «{lw['w']}» ended at {le:.3f}")
            moved += 1
        # PACING at every joint (her note 2026-10-15, "pauses too big"): at most JOINT_PAD of silence before the first word and after the last word of a segment,
        # so a joint is <= 0.5 s (the dead-air trims left 0.6 + 0.6 = 1.2 s). Only where the new edge is itself silent; the first segment's lead-in and the last tail stay.
        if i > 0 and not s.get("act_start") and st < fs - JOINT_PAD and quiet(e, fs - JOINT_PAD - 0.03, fs - JOINT_PAD + 0.02):
            st = fs - JOINT_PAD; moved += 1; row["notes"].append(f"lead-in trimmed to {JOINT_PAD:.2f} s")
        if i < len(cuts) - 1 and not s.get("act_end") and en > le + JOINT_PAD and quiet(e, le + JOINT_PAD - 0.02, le + JOINT_PAD + 0.03):
            en = le + JOINT_PAD; moved += 1; row["notes"].append(f"tail trimmed to {JOINT_PAD:.2f} s")
        # THE END: the sting follows her last word by END_PAD, never sooner (0.6 s lets «one.» ring out). Only when a full second after the new end is silent, so a
        # last word WhisperX timed short (the «53%» class, 2026-10-23) keeps its sound; the read-back's end check and final_listen hear it again
        if i == len(cuts) - 1 and en > le + END_PAD + 0.1 and quiet(e, le + END_PAD - 0.02, min(en, le + END_PAD + 1.0)):
            row["notes"].append(f"end tail trimmed from {en - le:.2f} s to {END_PAD:.2f} s after «{lw['w']}»: the sting follows at once")
            en = le + END_PAD; moved += 1
        elif i == len(cuts) - 1 and en > le + END_PAD + 0.1 and (cb_ := end_before_breath(e, le, en)) is not None:
            row["notes"].append(f"end tail trimmed from {en - le:.2f} s to {cb_ - le:.2f} s after «{lw['w']}», before the breath that follows it: the sting follows at once")
            en = cb_; moved += 1
        # MID-SPEECH: the raw goes straight on after the last kept word (or comes straight in before the first) and that neighbour is not itself the adjacent segment
        nxt_seg = cuts[i + 1] if i + 1 < len(cuts) else None
        prv_seg = cuts[i - 1] if i > 0 else None
        if nextw and E[id(nextw)][0] - le < 0.25 and not (nxt_seg and nxt_seg["clip"] == s["clip"] and nxt_seg["start"] <= E[id(nextw)][0] + 0.05):
            done_ = s.get("lock_end") or s.get("keep") or s.get("tight_end") or lw["w"].rstrip().endswith(TERM)      # a sentence that ENDS on its last kept word is whole, however fast she went on (". It will..." 0.12 s later)
            (soft if done_ else blockers).append(f"segment {i} ends after «{lw['w']}» at {lw['end']:.2f} s but the raw goes straight on with «{nextw['w']}» ({E[id(nextw)][0] - le:.2f} s later): " + ("the sentence is whole, the next one starts at once" if done_ else "the sentence is cut in half") + (" (the read-back cut a marker / restart here on purpose)" if s.get("lock_end") else ""))
        # CUT OFF MID-SENTENCE at any distance (2026-10-15: "...transform this workflow into | an AI agent" ended the video on "into", the rest came 1.5 s later):
        # the last kept word has no sentence punctuation, the raw continues in the same sentence (lower-case word, < 3 s) and the next kept segment does not pick it up
        if nextw and not lw["w"].rstrip().endswith((".", "?", "!", ":", ";")) and nextw["w"][:1].islower() and nextw["w"].lower().strip(",.") not in ("and", "so", "but", "then", "because", "which", "okay") and E[id(nextw)][0] - le < 3.0 \
                and not (nxt_seg and nxt_seg["clip"] == s["clip"] and nxt_seg["start"] <= E[id(nextw)][0] + 0.05) \
                and E[id(nextw)][0] - le >= 0.25:
            gap_ = E[id(nextw)][0] - le
            msg_ = f"segment {i} ends mid-sentence after «{lw['w']}» at {le:.2f} s: the raw continues with «{nextw['w']}» ({gap_:.1f} s later) and the cut drops it; keep the whole sentence or use her later take"
            if gap_ >= 0.9 and lw["w"].lower().strip(",.?!") not in DANGLING:     # a noun/verb that closes a clause + a 1 s breath = her sentence ended (4 false alarms on authentication-methods, 2026-10-15)
                soft.append(msg_.replace("ends mid-sentence", "ends at a pause (sentence boundary, check by ear)"))
            elif s.get("tight_end"):                     # the line edit deleted the rest of this sentence on purpose (skool-cut build_edl flags it): a note, never a blocker
                soft.append(msg_.replace("ends mid-sentence", "ends where the line edit trimmed the sentence (deliberate)"))
            elif s.get("keep") or s.get("lock_end"):  # a hand-kept / locked segment is what the editor decided; the aligner's times on it are the unreliable part (2026-10-16 false blockers) -> a note for the ear check, never a stop
                soft.append(msg_.replace("ends mid-sentence", "hand-kept segment ends mid-sentence by the aligner's times (check by ear)"))
            else:
                blockers.append(msg_)
        if prevw and fs - E[id(prevw)][1] < 0.25 and not (prv_seg and prv_seg["clip"] == s["clip"] and prv_seg["end"] >= E[id(prevw)][1] - 0.05):
            (soft if (s.get("lock_start") or s.get("keep") or s.get("tight_start") or norm(prevw["w"]) == "cut") else blockers).append(f"segment {i} starts at «{fw['w']}» ({fw['start']:.2f} s) but «{prevw['w']}» is only {fs - E[id(prevw)][1]:.2f} s before it: the sentence starts mid-way")
        # A RELEASE IS NEVER TRIMMED BACK (2026-11-05, claude-code-daily-uses: «interviews», «it» re-clipped on every re-splice): an end that pauses.py --apply or
        # cut-edge-audit --fix set past its last word's t / k / p release carries `release_end` (cut-edge-audit.release_end); the tail trims above never pull
        # it back before that burst. Only while the end is still that one (a later re-cut that moved the end away drops the claim), and never when the last
        # word itself was dropped as a stray sentence start («…reply. It»: the release belonged to the word that went, reviewer A)
        if not stray_ and s.get("release_end") and abs(float(s["end"]) - float(s["release_end"])) <= 0.05 and en < float(s["release_end"]):
            row["notes"].append(f"end {en:.3f} kept at {float(s['release_end']):.3f}: the release of «{lw['w']}» runs to there")
            en = float(s["release_end"])
        en = min(en, raw_limit(J, s["clip"]))                  # the search for a silent spot may move an end LATER: never past the end of the file
        s["start"], s["end"] = round(st, 3), round(en, 3)
        s["edges_done"] = [s["start"], s["end"]]
        if i == len(cuts) - 1:
            s["tail_end"] = s["end"]                         # E112: the safety tail is given once per end (tail_given), so a tail no trim can remove never grows again
        s["edges_msgs"] = {"b": [m_.replace(f"segment {i} ", "segment @@ ", 1) for m_ in blockers[n_b:]], "s": [m_.replace(f"segment {i} ", "segment @@ ", 1) for m_ in soft[n_s:]]}
        row.update(start_fixed=s["start"], end_fixed=s["end"])
        rows.append(row)
    # THE INVARIANT splice relies on (2026-10-23, an 80-min run stopped at «checking the cut by ear» on «segment 18 has end <= start»): no segment shorter than
    # 50 ms leaves this script; whatever helper made it, it is dropped and named, never handed to splice
    bad = [k for k, s in enumerate(cuts) if float(s["end"]) - float(s["start"]) < 0.05]
    if bad:
        for k in bad:
            soft.append(f"segment {k} ({cuts[k]['clip']} {float(cuts[k]['start']):.2f}-{float(cuts[k]['end']):.2f}) had no length: dropped before splice")
        cuts = [s for k, s in enumerate(cuts) if k not in set(bad)]
        if a.fix:
            reindex_cards(J, cuts)
    json.dump({"moved": moved, "blockers": blockers, "soft": soft + tail_soft, "edges": rows, "holes": hole_notes}, open(J / "review/edges.json", "w"), indent=1)
    if a.fix:
        shutil.copyfile(J / "transcript/cuts.json", J / "transcript/cuts.pre-skool-edges.json")
        json.dump(dict(_cd, segments=cuts), open(J / "transcript/cuts.json", "w"), indent=1)   # every other key (forbid, …) is kept
    print(f"skool-edges: {len(cuts)} segments, {moved} edge(s) moved, {len(blockers)} blocker(s)")
    for b in blockers:
        print("✗", b)
    for b in soft:
        print("·", b)
    sys.exit(1 if blockers else 0)


if __name__ == "__main__":
    main()
