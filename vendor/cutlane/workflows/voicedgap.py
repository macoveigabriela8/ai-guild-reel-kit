#!/usr/bin/env python3
# /// script
# dependencies = ["numpy>=1.24"]
# ///
"""voicedgap (C1 VOICEDGAP, plan 2026-11-04, approved Fable r3 + Sol r4): no repeated phrase hidden in a «pause» of a kept span.

Why (elevenlabs-voices-body 1:43, her «duplicate if you compare this»): both transcripts (WhisperX and the independent mlx hearing
of the raw) wrote «if you compare these to 11 labs» ONCE. The restart «if you compare this to» (raw 293.0-293.9, peak -15.7 dB) sat
under ONE smeared word: words.json «to» 292.98-293.60 (0.62 s), the whole-clip hearing «to» 292.48-293.92 (1.44 s). Whisper drops a
repeated phrase, so the two-transcripts rule and segment-hear's text diff passed it, and it reached her board.

The rule: ENERGY ONLY NOMINATES, THE EAR DECIDES.
 Nominated windows, inside every kept span of the cut:
  P1   a LOUD voiced run (>= RUN_MIN s, dips < DIP_MERGE s merged, peak > LOUD_PEAK dB, pitched) holding no snapped word onset
       of either transcript;
  P1c  (review r2) the onset-free HEAD of a loud pitched run, >= RUN_MIN before its first word: a restart under DIP_MERGE s
       before the line («they generate | they generate in the cloud», a 0.15 s gap) merges into the line's run;
  P1b  a word of either transcript >= LONG_ABS s long that holds a silent gap >= GAP_S (a word smeared over two sound events);
  P2a  (quiet / short speech, Sol r2) a segment where the two transcripts' word COUNTS differ by >= 1 AND that holds a pitched
       voiced run >= RUN_MIN s with no snapped onset at any level (Fable r3: without the run a count difference is ASR fuzz);
  P2b  a word whose snapped duration is > MED_X x its median for that word in the clip (needs >= MED_N occurrences, else the
       LONG_ABS absolute).
 Breath and room tone are never nominated: a run counts only when PITCH_SHARE of its cells are periodic (a voice has a pitch,
 a breath is noise), and only cells over both the room line and SPEECH_DB.
 Each window is heard ALONE with silence padding (cut-audit's slice ASR, the path that cleared the S57 phantom) and diffed with the
 words.json words planned inside it:
  BLOCKER  >= 2 heard words not in the plan (a take or restart left in under a «pause»);
  BLOCKER  the hearing could not run, or heard at an impossible rate (unclear = never a silent pass);
  BLOCKER  a pitched window heard as NOTHING, whatever the plan holds (unclear: never a silent pass), except ...
  WARN     ... a quiet P2a run with no planned word heard as nothing; and 1 extra word (a lone «um», a neighbour's tail).
 A gate that cries wolf is fixed by tightening the NOMINATOR, never by loosening the hearing (Fable r2). So a P1 / P2a run of
 run of <= 0.6 s with at most two syllable peaks (a lone «uh», «um», «mm»; untimed runs under 0.6 s apart are joined
 and sized as ONE window first, so a restart with a pause inside is never two «fillers») is never heard alone as a restart window (a 0.5 s sliver heard alone comes back as
 invented words, «hes all»): it is reported as a WARN «filler-size voice, not heard» and never decides a pass. Every window that
 IS heard keeps the full rule above, with no discount (review r1, both Opus reviewers: a syllable-count discount on the hearing
 turned real hidden restarts into warnings).
 A raw that is missing or shorter than the cut, or a multi-clip job whose segment names no clip, is a BLOCKER (never a pass).

Run alone:  uv run workflows/voicedgap.py projects/<job> [--cuts transcript/cuts.json]   (exit 2 on a blocker)
segment-hear.py calls `check()` on every run, so every lane gets it.  Writes review/voicedgap.json.
"""
import argparse, difflib, importlib.util, json, subprocess, sys, tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hear_lib import (ROOT, HOP, GAP_S, SILENT_DB, norm, clip_path, say_words, island_words, island_ok, energy,  # noqa: E402
                      room_line, snap_onset)

SPEECH_DB = -45.0      # a cell quieter than this is never voice (her gated mic: -inf between words; a blip at -51 is not a word)
LOUD_PEAK = -30.0      # P1: a run this loud is real speech, whatever the transcripts say
RUN_MIN = 0.35         # s of voice: a syllable pair, never a click
DIP_MERGE = 0.30       # dips shorter than this are inside one run
PITCH_MIN = 0.45       # normalised autocorrelation peak (50-400 Hz) of a periodic, voiced cell
PITCH_SHARE = 0.30     # share of a run's cells that must be periodic (a breath is ~0)
LONG_ABS = 0.80        # s: a word this long is suspect (P1b with a gap inside, P2b without a median)
MED_X, MED_N = 2.0, 3  # P2b: over 2x the word's own median, when the clip says it >= 3 times
WIN_MAX = 4.0          # s: a window heard alone is at most this long
NUC_DB = 6.0           # a syllable peak stands this many dB over the dips either side of it
FILLER_NUC = 1         # P1 / P2a: a run with at most this many syllable peaks is filler-size (WARN, not heard) ...
FILLER_JOIN = 0.60     # s: untimed runs closer than this are one window before the size test (a restart with a pause inside)
FILLER_S = 0.60        # ... and so is a run this short with at most FILLER_NUC + 1 peaks: measured 2026-11-05, her lone «uh» (jev raw
                       # 2024.6) is 0.5 s with 2 peaks (a wobble 7 dB deep) and was heard alone as «betrayal so»; every real restart
                       # in the fixtures is >= 0.7 s with >= 3 peaks (1:43: 1.4 s, 5 peaks). Vowel-spectrum likeness did not separate
                       # them (0.29 vs up to 0.56), the size does. A short one is still REPORTED (WARN), never passed in silence
NUC_EXTRA = 3          # P1b / P2b: a long word is suspect only when its sound holds >= this many syllable peaks MORE than the word has
                       # (a drawn-out «and…» or «so…» is one peak; «to» smeared over «if you compare this» is four more). Measured
                       # 2026-11-04 on 9 clean jobs: +2 nominated 21 windows, 8 of them false blockers (a 0.5 s slice heard alone
                       # is misheard: «autocomed kolleginnen» for «off-center»); +3 keeps the 1:43 restart (+4) and drops them
_P = {}


def periodicity(path):
    """normalised autocorrelation peak per HOP cell (lags 40-320 samples at 16 kHz = 400-50 Hz), cached per path"""
    path = str(path)
    if path in _P:
        return _P[path]
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                       capture_output=True)
    x = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    n = int(16000 * HOP)
    m = len(x) // n
    out = np.zeros(m, dtype=np.float32)
    for b in range(0, m, 2000):                          # blocks keep the memory small on a 1-hour raw
        f = x[b * n:min(m, b + 2000) * n].reshape(-1, n)
        f = f - f.mean(axis=1, keepdims=True)
        F = np.fft.rfft(f, 2048, axis=1)
        r = np.fft.irfft(np.abs(F) ** 2, axis=1)[:, :321]
        r0 = r[:, 0]
        pk = r[:, 40:321].max(axis=1)
        out[b:b + len(f)] = np.where(r0 > 1e-6, pk / np.maximum(r0, 1e-9), 0.0)
    _P[path] = out
    return out


def speech_mask(E, R):
    return (E >= np.maximum(R, SPEECH_DB))


def runs(mask, i0, i1):
    """[(c0, c1)] cell runs of `mask` inside [i0, i1), dips < DIP_MERGE merged, >= RUN_MIN long"""
    i0, i1 = max(0, i0), min(len(mask), i1)
    out, k, dip = [], i0, int(round(DIP_MERGE / HOP))
    while k < i1:
        if not mask[k]:
            k += 1
            continue
        a = k
        last = k
        while k < i1:
            if mask[k]:
                last = k; k += 1
            else:
                j = k
                while j < i1 and not mask[j]:
                    j += 1
                if j < i1 and j - k < dip:
                    k = j
                else:
                    break
        if (last + 1 - a) * HOP >= RUN_MIN - 1e-9:
            out.append((a, last + 1))
    return out


def holds_gap(mask, t0, t1):
    """True when [t0, t1] holds a run of non-speech cells >= GAP_S between speech cells"""
    i0, i1 = int(t0 / HOP), int(np.ceil(t1 / HOP))
    seg = mask[max(0, i0):min(len(mask), i1)]
    if not seg.any():
        return False
    v = np.flatnonzero(seg)
    inner = seg[v[0]:v[-1] + 1]
    best = cur = 0
    for c in inner:
        cur = 0 if c else cur + 1
        best = max(best, cur)
    return best * HOP >= GAP_S - 1e-9


def syllables(w):
    """spoken syllables of a word, every token of it: vowel groups; a token with a digit or no vowel is read out char by char
    («720p» = seven-twenty-p, «mp4» = em-pee-four: one per char is the floor)"""
    import re
    n = 0
    for t in norm(w):
        if any(ch.isdigit() for ch in t) or not re.search(r"[aeiouy]", t):
            n += len(t)
        else:
            n += len(re.findall(r"[aeiouy]+", t))
    return max(1, n)


def nuclei(E, P, t0, t1, skip=()):
    """syllable peaks in [t0, t1]: local energy maxima over SPEECH_DB, periodic, standing NUC_DB over the dips on both sides;
    cells inside `skip` spans (the transcript's OTHER words) are not counted"""
    i0, i1 = max(1, int(t0 / HOP)), min(len(E) - 1, int(np.ceil(t1 / HOP)))
    pk = [k for k in range(i0, i1) if E[k] >= E[k - 1] and E[k] > E[k + 1] and E[k] >= SPEECH_DB]
    keep = []
    for k in pk:
        if keep:
            lo = E[keep[-1]:k + 1].min()
            if min(E[keep[-1]], E[k]) - lo < NUC_DB:      # no real dip between them: one syllable, keep the louder
                if E[k] > E[keep[-1]]:
                    keep[-1] = k
                continue
        keep.append(k)
    out = 0
    for k in keep:
        t = k * HOP
        if any(a <= t < b for a, b in skip):
            continue
        if P[max(0, k - 1):k + 2].max() >= PITCH_MIN:
            out += 1
    return out


def plan_tokens(A, a, b):
    """words.json tokens planned inside [a, b]: the word's onset inside, or over half of it inside"""
    out = []
    for t0, t1, w in A:
        ov = min(t1, b) - max(t0, a)
        if a - 0.02 <= t0 < b or (t1 > t0 and ov / (t1 - t0) > 0.5):
            out += norm(w)
    return out


def extra_words(plan, heard):
    """heard tokens no plan token answers (fuzzy, each plan token used once). Spelling splits are one word on both sides:
    «720p» heard as «7 20 p», «github.com» planned as «github com» (seedance-2-5 S98 was a false blocker without this)"""
    def same(x, y):
        return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.6
    free = list(plan)
    ex, k = [], 0
    while k < len(heard):
        hit = None
        for n in (3, 2, 1):                              # 1-3 heard tokens joined against 1-3 free plan tokens joined
            if k + n > len(heard):
                continue
            hj = "".join(heard[k:k + n])
            for i in range(len(free)):
                for m in (1, 2, 3):
                    if i + m <= len(free) and same("".join(free[i:i + m]), hj):
                        hit = (n, i, m); break
                if hit: break
            if hit: break
        if hit is None:
            ex.append(heard[k]); k += 1
        else:
            n, i, m = hit
            del free[i:i + m]; k += n
    return ex


_CA = [None]


def hear_alone(raw, a, b, lang, J):
    """[(t0, t1, token)] of raw [a, b] heard on its own (silence before it), or None when the ASR cannot run"""
    if _CA[0] is None:
        spec = importlib.util.spec_from_file_location("cut_audit", ROOT / "workflows/cut-audit.py")
        _CA[0] = importlib.util.module_from_spec(spec); spec.loader.exec_module(_CA[0])
    if _CA[0].ASR_LANG[0] is None: _CA[0].ASR_LANG[0] = lang
    scratch = Path(tempfile.gettempdir()) / "video-editor" / Path(J).name / "voicedgap-asr"
    got = _CA[0].asr_words(str(raw), max(0.0, a), b, scratch, pad="pre")
    if got is None:
        return None
    return [(t0, t1, x) for w, t0, t1 in got for x in norm(w)]


def merge_spans(segs):
    """contiguous pieces of one clip are ONE kept span, exactly as segment-hear merges them: S<i> below is segment-hear's own S<i>"""
    out = []
    for s in segs:
        if out and s.get("clip") == out[-1].get("clip") and abs(float(s["start"]) - float(out[-1]["end"])) < 0.05:
            out[-1] = dict(out[-1], end=s["end"])
        else:
            out.append(dict(s))
    return out


def nominate(E, P, R, A, B, t0, t1, med):
    """[(a, b, why)] windows of kept span [t0, t1] to hear alone. A = words.json [(t0, t1, w)], B = the independent hearing,
    E / P / R = energy, periodicity and room line per cell, med = {token: median snapped duration}."""
    mask = speech_mask(E, R)
    wins = []
    sA = [(snap_onset(E, a, min(b, a + 4.0)), b, w, a) for a, b, w in A if a < t1 and b > t0]
    sB = [(snap_onset(E, a, min(b, a + 4.0)), b, w, a) for a, b, w in B if a < t1 and b > t0]
    onsets = sorted(x[0] for x in sA + sB)
    i0, i1 = int(round(t0 / HOP)), int(round(t1 / HOP))

    def pitched(c0, c1):
        return float((P[c0:c1] >= PITCH_MIN).mean()) >= PITCH_SHARE if c1 > c0 else False

    def no_onset(c0, c1):
        a, b = c0 * HOP, c1 * HOP
        return not any(a - 0.05 <= o < b for o in onsets)

    def tag(c0, c1, why):                                # a filler-size run is reported, never heard as a restart window
        n = nuclei(E, P, c0 * HOP, c1 * HOP)
        d = (c1 - c0) * HOP
        small = d <= FILLER_S + 1e-9 and n <= FILLER_NUC + 1     # review r2: the size cap holds for one peak too (smooth speech can read as one)
        return f"FILLER {why}, {n} syllable peak(s) in {d:.2f} s" if small else f"{why}, {n} syllable peaks"

    raw_runs = []                                        # (c0, c1, why) untimed voice, before the size test
    for c0, c1 in runs(mask, i0, i1):
        if not pitched(c0, c1):
            continue
        if no_onset(c0, c1):                             # P1: a loud pitched run with no word starting in it
            if E[c0:c1].max() > LOUD_PEAK:
                raw_runs.append((c0, c1, "P1 loud voice, no word starts in it"))
            continue
        first = min(o for o in onsets if c0 * HOP - 0.05 <= o < c1 * HOP)     # P1c (review r2): a restart under 0.3 s before the line
        h1 = int(round(first / HOP))                                            # merges into the line's run: its onset-free HEAD is heard
        if (h1 - c0) * HOP >= RUN_MIN - 1e-9 and pitched(c0, h1) and E[c0:h1].max() > LOUD_PEAK:
            raw_runs.append((c0, h1, "P1c loud voice before the first word of a run"))
    nA = sum(1 for x in sA if t0 <= x[0] < t1)
    nB = sum(1 for x in sB if t0 <= x[0] < t1)
    if nA != nB:                                         # P2a: the transcripts disagree on how many words, AND a voiced run nobody timed
        for c0, c1 in runs(mask, i0, i1):
            if pitched(c0, c1) and no_onset(c0, c1) and not any(c0 == r[0] for r in raw_runs):
                raw_runs.append((c0, c1, f"P2a word counts differ ({nA} vs {nB}), voice no word starts in"))
    raw_runs.sort()
    joined = []                                          # review r2: a restart split by a pause into two small runs is ONE window, sized whole
    for c0, c1, why in raw_runs:
        if joined and (c0 - joined[-1][1]) * HOP < FILLER_JOIN and (c1 - joined[-1][0]) * HOP <= WIN_MAX:
            joined[-1] = (joined[-1][0], max(c1, joined[-1][1]), joined[-1][2] + " + " + why)
        else:
            joined.append((c0, c1, why))
    for c0, c1, why in joined:
        wins.append((c0 * HOP, c1 * HOP, tag(c0, c1, why)))
    for src, S in (("words.json", sA), ("hearing", sB)):
        for k, (o, e, w, raw0) in enumerate(S):
            tok = (norm(w) or [""])[0]
            d = e - o
            nxt = S[k + 1][0] if k + 1 < len(S) else t1
            others = [(x[3], x[1]) for j, x in enumerate(S) if j != k and x[3] < e + 1 and x[1] > raw0 - 1]
            need = syllables(w) + NUC_EXTRA
            if e - raw0 >= LONG_ABS and holds_gap(mask, raw0, e):
                win = (max(t0, raw0), min(t1, max(e, nxt), raw0 + WIN_MAX))     # from where the ASR put the word: the sound before the gap is the suspect
                n = nuclei(E, P, win[0], win[1], others)
                if win[1] - win[0] >= RUN_MIN and n >= need:
                    wins.append((*win, f"P1b {src} «{w}» {e - raw0:.2f} s holds a silence and {n} syllable peaks"))
            elif tok and (d > MED_X * med[tok] if tok in med else d > LONG_ABS) and d > RUN_MIN:
                win = (max(t0, o), min(t1, max(e, nxt), o + WIN_MAX))
                n = nuclei(E, P, win[0], win[1], others)
                if win[1] - win[0] >= RUN_MIN and n >= need:
                    wins.append((*win, f"P2b {src} «{w}» {d:.2f} s vs median {med.get(tok, 0):.2f} s, {n} syllable peaks"))
    wins.sort()
    merged = []                                          # overlapping windows are heard once
    for a, b, why in wins:
        if merged and a < merged[-1][1] and max(b, merged[-1][1]) - merged[-1][0] <= WIN_MAX:
            prev = merged[-1][2]
            if prev.startswith("FILLER") or why.startswith("FILLER"):     # two runs merged (or a heard window swallows a filler one): heard
                prev, why = prev.removeprefix("FILLER "), why.removeprefix("FILLER ")
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]), prev + "; " + why)
        else:
            merged.append((a, b, why))
    return merged


def medians(A, E):
    d = {}
    for a, b, w in A:
        o = snap_onset(E, a, min(b, a + 4.0))
        for t in norm(w)[:1]:
            d.setdefault(t, []).append(b - o)
    return {t: float(np.median(v)) for t, v in d.items() if len(v) >= MED_N}


def verdict(plan, heard, a, b, P, E, R, why=""):
    """('BLOCKER' | 'WARN' | 'PASS', extra tokens, note). No discount: >= 2 extra words heard = BLOCKER, always."""
    if heard is None:
        return "BLOCKER", [], "the hearing could not run (unclear: never a silent pass)"
    if heard and not island_ok(f"{a}-{b}", heard):
        return "BLOCKER", [h for _, _, h in heard], "heard at an impossible rate (unclear: never a silent pass)"
    ex = extra_words(plan, [h for _, _, h in heard])
    if len(ex) >= 2:
        return "BLOCKER", ex, "words beyond the plan inside a «pause»: a take or restart left in"
    if len(ex) == 1:
        return "WARN", ex, "one word beyond the plan (a filler, or a neighbour's tail): read it"
    if not heard:                                        # review r2: heard as NOTHING is unclear whatever the plan holds
        c0, c1 = int(a / HOP), int(np.ceil(b / HOP))
        if float((P[c0:c1] >= PITCH_MIN).mean() if c1 > c0 else 0) >= PITCH_SHARE:
            loud = c1 > c0 and float(E[c0:c1].max()) > LOUD_PEAK
            if why.startswith("P2a") and not plan and not loud:
                return "WARN", [], "a quiet pitched voice heard as nothing (a quiet filler?): read it"
            return "BLOCKER", [], f"a pitched voice heard as nothing{' (its plan «' + ' '.join(plan) + '» unheard too)' if plan else ''} (unclear: never a silent pass)"
    return "PASS", ex, ""


def check(J, segs, wdoc, log=None, playback=None):
    """([blockers], [warnings], [rows]) for the kept spans of `segs` (raw clock). playback = {clip: [(a, b)]} spans of demo audio
    (transcript/samples.json): a window inside one is a played sample, its words are not hers, it is skipped."""
    J = Path(J)
    lang = (wdoc or {}).get("language")
    clips = {Path(c["clip"]).name: c for c in (wdoc or {}).get("clips", [])}
    blockers, warns, rows, ctx = [], [], [], {}
    for i, s in enumerate(merge_spans(segs)):
        if not s.get("clip") and len(clips) > 1:
            blockers.append(f"VOICEDGAP S{i}: the segment names no clip on a {len(clips)}-clip job (cannot read its raw: never a pass)")
            continue
        clip = Path(s.get("clip") or next(iter(clips), "")).name
        if clip not in ctx:
            raw = clip_path(J, clip, wdoc)
            E = energy(raw) if raw and Path(raw).exists() else np.zeros(0, np.float32)
            P = periodicity(raw) if len(E) else np.zeros(0, np.float32)
            R = room_line(E) if len(E) else E
            n = min(len(E), len(P)); E, P, R = E[:n], P[:n], R[:n]
            A = [(float(w["start"]), float(w["end"]), w["w"]) for w in clips.get(clip, {}).get("words", []) if "start" in w and "end" in w]
            B = (say_words(J, clip, raw) or []) if len(E) else []
            isl = island_words(J, clip) if len(E) else None
            if isl:
                wins, heard = isl
                B = sorted([x for x in B if not any(a - 0.1 <= x[0] <= b + 0.1 for a, b in wins)] + heard, key=lambda x: x[0])
            ctx[clip] = (raw, E, P, R, A, B, medians(A, E))
        raw, E, P, R, A, B, med = ctx[clip]
        t0, t1 = float(s["start"]), float(s["end"])
        if len(E) * HOP < t1 - 0.1:
            blockers.append(f"VOICEDGAP S{i} raw {t0:.2f}-{t1:.2f} ({clip}): the raw is missing or ends at {len(E) * HOP:.2f} s, "
                            "before the kept span (cannot hear it: never a pass)")
            continue
        for a, b, why in nominate(E, P, R, A, B, t0, t1, med):
            if any(pa - 0.05 <= a and b <= pb + 0.05 for pa, pb in (playback or {}).get(clip, [])):
                continue
            plan = plan_tokens(A, a, b)
            if why.startswith("FILLER"):                 # one syllable peak: never heard alone as a restart window (the sliver is misheard)
                heard, v, ex, note = None, "WARN", [], "filler-size voice no transcript timed (one peak, or two in <= 0.6 s), not heard alone: read it"
            else:
                heard = hear_alone(raw, a, b, lang, J)
                v, ex, note = verdict(plan, heard, a, b, P, E, R, why)
            row = {"seg": i, "clip": clip, "raw": [round(a, 2), round(b, 2)], "why": why, "plan": " ".join(plan),
                   "heard": None if heard is None else " ".join(h for _, _, h in heard), "extra": ex, "verdict": v}
            rows.append(row)
            msg = (f"VOICEDGAP S{i} raw {a:.2f}-{b:.2f} ({clip}): {note}; planned «{row['plan']}», heard alone "
                   f"«{row['heard']}» [{why}]")
            if v == "BLOCKER":
                blockers.append(msg)
            elif v == "WARN":
                warns.append(msg)
            if log:
                log(f"  {v:7s} {msg}")
    return blockers, warns, rows


def playback_spans(J):
    """{clip: [(a, b)]} of the confirmed demo samples >= 1 s (C2, `playback.spans`): a shorter span is her own word over a click"""
    import playback
    return playback.spans(J)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--cuts", default="transcript/cuts.json")
    a = ap.parse_args()
    J = Path(a.job)
    wdoc = json.load(open(J / "transcript/words.json"))
    c = json.load(open(J / a.cuts))
    segs = c["segments"] if isinstance(c, dict) else c
    bl, wa, rows = check(J, segs, wdoc, log=print, playback=playback_spans(J))
    (J / "review").mkdir(exist_ok=True)
    json.dump({"blockers": bl, "warnings": wa, "windows": rows}, open(J / "review/voicedgap.json", "w"), indent=1)
    print(f"[voicedgap] {len(rows)} window(s) heard alone: {len(bl)} blocker(s), {len(wa)} warning(s)")
    sys.exit(2 if bl else 0)


if __name__ == "__main__":
    main()
