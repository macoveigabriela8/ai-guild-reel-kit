# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy"]
# ///
"""voice_chain.py: which audio track of a raw is HER voice to ship, and which one the transcript reads (her rule ONE VOICE CHAIN,
2026-11-08, CRITICAL; loop 2 of the simple lane, her pick «Path A: small loops»).

  uv run workflows/voice_chain.py pick <raw> [--job <dir>] [--clips <dir>]     exit 2 = BLOCK

Every audio track of the file is measured (never assumed «track 2»), in two 120 s windows of speech:
  jumps  = glitch.py's one-sample skips per minute (the Samson time jumps: 286/min on the Grok Bot body; OBS track 2: 0.2/min)
  iso    = voice_spectrum.intake_problems (macOS Voice Isolation: highs/lows cliff, pauses at digital zero)
Decision, in this order (the measured facts of projects/grok-bot-all-features/review/sound-check/ab-round2/README.md + her ear 11-07):
  1. clean time first: a track over JUMPS_BAD skips/min is never shipped (repairing the clicks does not remove the jump, her B46)
  2. then the natural sound: among clean-time tracks, one with no isolation problem wins; else the fewest skips
  3. the transcript reads the least-isolated mic track (gated pauses mis-time WhisperX, 11-05); the jumps are < 1 ms, so the words
     land on the same clock as the shipped track
  BLOCK when every track jumps (re-record, or repair.py is NOT enough), or when the only mic track is isolated (the 11-05 rule).
  An isolated track shipped because the other one jumps = her 11-07 pick: shipped, with a VOICENOTE line in the report.
Writes <job>/review/voice-chain.json and prints the REPORT line «voice: <file> track N (ship), track M (transcript), x skips/min».
--clips writes each track's 15 s at the first window as wav (her rule 2026-11-08: every voice test sends her the audio it tested).
"""
import json, subprocess, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_spectrum as VS

SR = VS.SR
VERSION = 13              # bump when the measurement or the decision changes: every cached pick is redone
MIN_SPEECH_S = 20.0       # under this much loud speech in the windows a track is "not measured", never "clean"
MAX_OFFSET_S = 0.005      # the edges' tolerance: a kept segment whose lag is not known to within 5 ms is never cut on that track
MAP_EVERY = 10.0          # lag windows TILE the take (10 s each, no gaps: Sol r1 #2): OBS steps (the Grok Bot intro: -40 ms = one 25 fps frame until 127.5-128.0 s, then 0)
STEP_WIN = 2.0            # a step is pinned down with 2 s windows every 1 s between the two windows that disagree
STEP_SCAN_MAX = 60.0      # two disagreeing windows further apart than this are not scanned (each 1 s position costs 2 decodes): the whole stretch is the step zone
NEAR = MAP_EVERY          # a neighbour window counts only within one tile of the span (Sol r2 #2: no evidence from far away)
PURE_WIN, PURE_NOISE, STEP_PAD = 1.0, 4.0, 0.25   # then narrowed with 1 s windows every 0.5 s that hold ONE clock only (the other lag's peak
                          # under 4x median and under a quarter of the main one; the Grok Bot intro: 126.5-127.5 s -40 ms only, 128.0-129.0 s 0 ms
                          # only, the step inside 127.5-128.0 s, d6's hand fix cut there), padded 0.25 s each side for a step in a window's edge
JUMPS_BAD = 5.0           # skips/min; Samson 286, OBS 0.2, her intro take (same mic, 09-59-44) 0; 5 sits far from both
WINDOWS = (30.0, None)    # start of the first window, then the file's middle


def speech_seconds(x):
    """seconds of 50 ms slices louder than -40 dBFS rms: skips are counted per minute of SPEECH, so silence never dilutes them"""
    n = len(x) // 2400
    if not n:
        return 0.0
    sl = x[: n * 2400].reshape(n, 2400).astype(float)
    return float((np.sqrt((sl ** 2).mean(1)) > 0.01).sum() * 0.05)


def skips(x):
    """glitch.py (projects/grok-bot-all-features/review/sound-check/glitch.py), calibrated on her intro take: a one-sample jump
    >= 12x the local 10 ms second-difference rms AND >= 0.01, events merged within 10 ms -> event count"""
    from scipy.ndimage import uniform_filter1d
    x = x.astype(float)
    if len(x) < 3:
        return 0
    d2 = np.abs(np.diff(x, 2)); loc = np.sqrt(np.maximum(uniform_filter1d(d2 ** 2, 480), 0)) + 1e-7
    idx = np.where((d2 > 12 * loc) & (d2 > 0.01))[0]
    n, last = 0, -10 ** 9
    for i in idx:
        if i - last > 480:
            n += 1
        last = i
    return n


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def measure_track(path, k, dur):
    starts = [WINDOWS[0], max(WINDOWS[0], dur / 2 - 60)] if dur > 300 else [WINDOWS[0] if dur >= 150 else 0.0]   # a short take from 0
    n = speech = 0.0; xs = []
    for s in starts:
        x = VS.load(path, k, s, 120.0)
        n += skips(x); speech += speech_seconds(x); xs.append(x)
    spec = VS.measure(np.concatenate(xs)) if xs and sum(map(len, xs)) else None
    need = MIN_SPEECH_S if dur >= 150 else min(MIN_SPEECH_S, 0.4 * dur)              # a 45 s pickup is measured on what it has
    per_min = round(n / speech * 60, 1) if speech >= need else None      # too little speech = not measured (never "clean")
    return {"track": k, "skips_per_min": per_min, "spectrum": spec, "isolation": VS.intake_problems(spec) if spec else ["no audio"],
            "speech_seconds": round(speech, 1)}


def load_at(path, k, start, secs):
    """track k from `start` for `secs`, exactly there: voice_spectrum.load re-reads from 0:00 when it gets under 5 s (its short-file
    rule), which put every short lag window (a kept span, the take's last window) at the wrong place (found 2026-11-08 by the step test)"""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.6f}", "-t", f"{secs:.6f}", "-i", str(path), "-map", f"0:a:{k}",
           "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode:                                         # a failed decode is never «a quiet window» (Sol r3 #2)
        raise SystemExit(f"✗ VOICECHAIN DECODE {Path(path).name}: track {k} at {start:.1f} s: {r.stderr.decode(errors='replace').strip()[-200:]}")
    return np.frombuffer(r.stdout, np.float32)


def _peaks(path, a, b, s, length, lags):
    """the |xcorr| peak at each lag in `lags` (seconds, +-3 samples), over the median; None when the window is too short"""
    n = int(SR * length); xa, xb = load_at(path, a, s, length)[:n], load_at(path, b, s, length)[:n]
    m = min(len(xa), len(xb))
    if m < SR // 2:
        return None
    xa, xb = xa[:m] - xa[:m].mean(), xb[:m] - xb[:m].mean()
    L = 1 << int(np.ceil(np.log2(2 * m)))
    c = np.fft.irfft(np.fft.rfft(xb, L) * np.conj(np.fft.rfft(xa, L)), L)
    W = int(0.1 * SR); c = np.abs(np.concatenate([c[-W:], c[:W + 1]])); med = np.median(c) + 1e-12
    return [float(c[max(0, W + int(round(l * SR)) - 3): W + int(round(l * SR)) + 4].max() / med) for l in lags]


def _pure(pk):
    """index of the ONE clock a window holds (its peak clear, the other one noise), else None"""
    if not pk:
        return None
    for i in (0, 1):
        if pk[i] >= CLEAR and pk[1 - i] < min(PURE_NOISE, 0.25 * pk[i]):
            return i
    return None


def _narrow(path, a, b, lo, hi, la, lb):
    """[lo, hi] narrowed to where no window holds one clock only: the END of the last pure-la window, the START of the first pure-lb one
    after it (padded STEP_PAD); unchanged when the pure windows are out of order (a third lag, a repeat step)"""
    seen, t = [], lo
    while t + PURE_WIN <= hi + 1e-6:
        k = _pure(_peaks(path, a, b, t, PURE_WIN, (la, lb)))
        if k is not None:
            seen.append((t, k))
        t += 0.5
    if any(k0 == 1 and k1 == 0 for (_, k0), (_, k1) in zip(seen, seen[1:])):
        return lo, hi
    ea = [t0 + PURE_WIN for t0, k in seen if k == 0]          # ends of windows holding la only (in time order)
    sb = [t0 for t0, k in seen if k == 1]                     # starts of windows holding lb only (all after them: order checked)
    nlo = max(lo, ea[-1] - STEP_PAD) if ea else lo
    nhi = min(hi, sb[0] + STEP_PAD) if sb else hi
    return (nlo, nhi) if nhi > nlo else (lo, hi)              # pure windows that overlap = contradictory evidence: keep the wide zone


def _lag(path, a, b, s, length=10.0):
    """(lag of track b vs track a in seconds, clarity = peak / median of |xcorr|) over `length` s from s; None when the window is too short"""
    n = int(SR * length)
    return _lag_arr(load_at(path, a, s, length)[:n], load_at(path, b, s, length)[:n])


INNER_OFF, INNER_CLEAR = 0.010, 16.0   # a change-and-back inside one window: 2+ pieces in a row, each >= 16x median, agreeing within 1 ms,
                          # more than 10 ms off. Measured 2026-11-08: the Samson file's own clock wobbles single 2 s pieces 2-27 ms at clarity 8-17
                          # and runs of pieces up to 5.4 ms (body 20:00), so a smaller change is not separable from track 0's own jumps; an
                          # OBS step is a whole frame (16-40 ms)


def _pieces(xa, xb, t):
    """2 s pieces every 1 s of one map window, from the audio already decoded: [(start s, lag s, clarity)]"""
    w, out = int(STEP_WIN * SR), []
    for k in range(0, max(0, min(len(xa), len(xb)) - w) + 1, SR):
        r = _lag_arr(xa[k:k + w], xb[k:k + w])
        if r:
            out.append((t + k / SR, r[0], r[1]))
    return out


def inner_changes(m, pieces, steps):
    """a lag that changes and comes BACK inside one map window (Sol r2 #1, Opus r2 #1: 40 ms ahead, 0 for 4 s, ahead again) leaves the
    window's main peak on the majority lag and no neighbour disagrees: each window's pieces are checked against the lag they should read
    (the window's, or a found step's la / lb on either side of it; pieces touching a step are skipped), and a run of off pieces marks the
    whole window as a change -> [[t0, t1, lag, lag]], never cut there"""
    out, first, last = [], (m[0][0] if m else None), (m[-1][0] if m else None)
    for t0, t1, lag in m:
        def want(s, e):
            for lo, hi, la, lb in steps:
                if lo < t1 and hi > t0:
                    if s < hi and e > lo:
                        return None
                    return la if e <= lo else lb
            return lag
        off = [(s, l) for s, l, c in pieces.get(t0, []) if c >= INNER_CLEAR and want(s, s + STEP_WIN) is not None
               and abs(l - want(s, s + STEP_WIN)) > INNER_OFF]
        ps = pieces.get(t0, [])
        edge = off and ps and ((t0 == last and off[-1][0] == ps[-1][0]) or (t0 == first and off[0][0] == ps[0][0]))   # Sol r3 #1: a step in
        if edge or any(abs(l1 - l2) <= 0.001 and abs(s2 - s1 - 1.0) < 1e-6 for (s1, l1), (s2, l2) in zip(off, off[1:])):  # the take's first/last 2 s
            out.append([t0, t1, lag, lag])
    return out


def _lag_arr(xa, xb):
    m = min(len(xa), len(xb))
    if m < SR:
        return None
    xa, xb = xa[:m] - xa[:m].mean(), xb[:m] - xb[:m].mean()
    L = 1 << int(np.ceil(np.log2(2 * m)))
    c = np.fft.irfft(np.fft.rfft(xb, L) * np.conj(np.fft.rfft(xa, L)), L)
    W = int(0.1 * SR); c = np.abs(np.concatenate([c[-W:], c[:W + 1]])); i = int(np.argmax(c))
    return (i - W) / SR, float(c[i] / (np.median(c) + 1e-12))


CLEAR = 8.0               # a lag is trusted only when its peak stands 8x over the median (speech); silence gave 2.5 and a false 33 ms


def lag_map(path, a, b, dur):
    """SIGNED lag of track b against track a in 10 s windows that TILE the take, clear windows only -> [[t0, t1, lag_s], ...]; b(t) = a(t - lag).
    Measured 2026-11-08: the Grok Bot body 0.02-0.42 ms where she speaks, 3.1 ms at 25:00 (one steady clock); the Grok Bot intro raw
    -40.0 ms (track 1 AHEAD) until 127.5 s, then 0.0 ms from 128.0 s: OBS STEPPED one 25 fps frame mid-take, so no single shift is
    right for the whole file (d6's hand fix: -40 ms on its spans before the step, 0 after); the silent 0:30 window of the body gave a
    false 33 ms at clarity 2.5, hence CLEAR"""
    out, pieces, t = [], {}, 0.0
    while t < dur - 1.0:                                      # the take's last second-or-more is a window too (Sol r2 #2: 200-202 s was never read)
        ln = min(MAP_EVERY, dur - t); n = int(SR * ln)
        xa, xb = load_at(path, a, t, ln)[:n], load_at(path, b, t, ln)[:n]
        r = _lag_arr(xa, xb)
        if r and r[1] >= CLEAR:
            out.append([round(t, 3), round(t + ln, 3), round(r[0], 7)]); pieces[round(t, 3)] = _pieces(xa, xb, t)
        t += MAP_EVERY
    t = round(max(0.0, dur - MAP_EVERY), 3)                   # ALWAYS one last window ending at the take's end, overlapping the one
    if dur > 1.0 and t not in pieces:                         # before: the final second is read too (Sol r3 #2)
        n = int(SR * (dur - t))
        xa, xb = load_at(path, a, t, dur - t)[:n], load_at(path, b, t, dur - t)[:n]
        r = _lag_arr(xa, xb)
        if r and r[1] >= CLEAR:
            out.append([round(t, 3), round(dur, 3), round(r[0], 7)]); pieces[round(t, 3)] = _pieces(xa, xb, t)
    out.sort()
    return out, pieces


def find_steps(path, a, b, m):
    """[[lo, hi], ...]: where the lag CHANGES by more than the tolerance between two consecutive clear windows (an OBS step, or a quiet
    stretch the map cannot see through), pinned down with 2 s windows every 1 s. Conservative: a 2 s window that still reads the earlier
    lag moves lo to its START, one that reads the later lag sets hi to its END; anything else (a third lag, a window read out of order)
    keeps the whole stretch between the two windows. A kept span that touches [lo, hi] is never cut on that track (Sol r1 #3, Opus r1 #1)."""
    steps = []
    for (p0, p1, la), (q0, q1, lb) in zip(m, m[1:]):
        if abs(la - lb) <= MAX_OFFSET_S:
            continue
        lo, hi, subs, t = p0, q1, [], p0
        if q1 - p0 > STEP_SCAN_MAX:                            # a long quiet stretch between them: no speech to cut there, keep it whole (Sol r2 #8)
            steps.append([round(p0, 3), round(q1, 3), round(la, 7), round(lb, 7)]); continue
        while t + STEP_WIN <= q1 + 1e-6:
            r = _lag(path, a, b, t, STEP_WIN)
            if r and r[1] >= CLEAR:
                subs.append((t, r[0]))
            t += 1.0
        odd = any(abs(l - la) > MAX_OFFSET_S and abs(l - lb) > MAX_OFFSET_S for _, l in subs)
        if not odd:
            lo = max([p0] + [t0 for t0, l in subs if abs(l - la) <= MAX_OFFSET_S])
            hi = min([q1] + [t0 + STEP_WIN for t0, l in subs if abs(l - lb) <= MAX_OFFSET_S and t0 >= lo])
            if hi <= lo or any(abs(l - lb) <= MAX_OFFSET_S for t0, l in subs if t0 < lo):
                lo, hi = p0, q1
            else:
                lo, hi = _narrow(path, a, b, lo, hi, la, lb)
        steps.append([round(lo, 3), round(hi, 3), round(la, 7), round(lb, 7)])
    return steps


def map_covers(m, dur):
    """enough evidence to trust the map: clear windows in the first, middle and last third (2 of 3 for a take <= 10 min)"""
    thirds = {min(2, int((t0 + t1) / 2 / max(dur, 1e-9) * 3)) for t0, t1, _ in m}
    return len(thirds) >= (3 if dur > 600 else 2)


def seg_lag(a, b, m, steps, rate=SR):
    """(lag_s, why) for the kept span [a, b] of the shipped track: never across a step; else every map window that overlaps the span
    plus the nearest clear window on each side of it, the shift chosen from them (0 when they all sit within the tolerance, so a clock
    that is already right is never touched), and then EVERY one of those windows must sit within MAX_OFFSET_S of the shift actually
    applied (Sol r1 #4: lags 4, 4, 8 ms -> a shift of 4, not 0). None = never cut that span on this track."""
    for lo, hi, la, lb in steps:
        if a < hi and b > lo:
            return None, ((f"the lag steps from {la * 1000:+.0f} to {lb * 1000:+.0f} ms" if la != lb else "the lag changes and comes back")
                          + f" between {lo:.1f} and {hi:.1f} s, inside the kept "
                          f"span {a:.2f}-{b:.2f} s")
    hit = lambda t0, t1: any(t0 < hi and t1 > lo for lo, hi, _, _ in steps)            # a window that holds part of a step
    cov = sorted((t0, t1) for t0, t1, _ in m if t0 < b and t1 > a and not hit(t0, t1))
    gap, edge_t = 0.0, a                                       # the longest stretch of the span no clear window measured (Sol r3 #2)
    for t0, t1 in cov:
        gap, edge_t = max(gap, t0 - edge_t), max(edge_t, t1)
    gap = max(gap, b - edge_t)
    if gap > MAP_EVERY + 1e-6:
        return None, f"{gap:.1f} s of the kept span {a:.2f}-{b:.2f} s has no clear window: its lag is not known there"
    over = [l for t0, t1, l in m if t0 < b and t1 > a and not hit(t0, t1)]
    before = [l for t0, t1, l in m if a - NEAR <= t1 <= a and not hit(t0, a)][-1:]      # never a neighbour from across a step or far away
    after = [l for t0, t1, l in m if b <= t0 <= b + NEAR and not hit(b, t1)][:1]
    v = sorted(over + before + after)
    if not v:
        return None, f"no clear window within {NEAR:.0f} s places the kept span {a:.2f}-{b:.2f} s"
    lo, hi = v[-1] - MAX_OFFSET_S, v[0] + MAX_OFFSET_S          # every shift in [lo, hi] puts EVERY window within the tolerance (Sol r2 #6)
    spread = (f"the lag around the kept span {a:.2f}-{b:.2f} s spreads {v[0] * 1000:+.1f} to {v[-1] * 1000:+.1f} ms: no one shift "
              f"puts it within {MAX_OFFSET_S * 1000:.0f} ms")
    if lo > hi + 1e-12:
        return None, spread
    if lo <= 0.0 <= hi:
        return 0.0, "map"                                       # a clock that is already right is never touched
    want = min(max(v[len(v) // 2], lo), hi)
    for n in sorted({int(round(want * rate)), int(np.floor(want * rate)), int(np.ceil(want * rate))}, key=lambda n: abs(n / rate - want)):
        if lo - 1e-12 <= n / rate <= hi + 1e-12:                 # the shift ACTUALLY applied, whole samples at the track's rate (Sol r2 #3)
            return n / rate, "map"
    return None, spread


def pre_filter(shift, rate=SR):
    """the filter that puts the shipped track on the timing track's clock, sample-exact AT THE TRACK'S OWN RATE (Sol r1 #1: adelay «S»
    and atrim start_sample count input samples): b(t) = a(t - lag), so a track AHEAD (lag < 0) is delayed and a track BEHIND (lag > 0)
    loses its first samples and is padded at the end, so a span at the very end of the file keeps its length (Sol r1 #5)"""
    n = int(round(abs(shift) * rate))
    if not n:
        return ""
    return f"adelay=delays={n}S:all=1," if shift < 0 else f"atrim=start_sample={n},asetpts=PTS-STARTPTS,apad,"


def decide(tracks):
    """tracks = measure_track() rows -> {ship, transcript, block, note}; pure, so test_voice_chain.py checks it on known numbers"""
    mic = [t for t in tracks if t["skips_per_min"] is not None and t["spectrum"] and t["spectrum"].get("highs") is not None]
    if not mic:
        return {"ship": None, "transcript": None, "code": "NOEVIDENCE", "note": "",
                "block": f"no audio track has {MIN_SPEECH_S:.0f} s of measurable speech in the measured windows"}
    clean = [t for t in mic if t["skips_per_min"] <= JUMPS_BAD]
    if not clean:
        worst = ", ".join(f"track {t['track']} {t['skips_per_min']}/min" for t in mic)
        return {"ship": None, "transcript": None, "note": "", "code": "ALLJUMP",
                "block": f"every track jumps in time ({worst} > {JUMPS_BAD}/min): repairing the clicks does not remove the jumps; re-record or hand her the clean file"}
    ship = sorted(clean, key=lambda t: (bool(t["isolation"]), t["skips_per_min"]))[0]
    transcript = sorted(mic, key=lambda t: (len(t["isolation"]), t["skips_per_min"]))[0]
    note, block, code = "", "", ""
    if ship["isolation"]:
        if len(mic) == 1:                                    # since 2026-11-08 (samson_rec off, her yes) every take has only this voice
            code = "ONLYISO"
            note = (f"VOICENOTE track {ship['track']} is Voice-Isolated, the only voice recorded: OBS's own mic, her pick of 2026-11-07 (B46); "
                    f"the 11-05 block is retired (one voice recording per take, 2026-11-08)")
        else:
            note = (f"VOICENOTE track {ship['track']} is Voice-Isolated but the only one clean in time (the others jump): her pick of "
                    f"2026-11-07 (B46), shipped as the chain says")
    return {"ship": None if block else ship["track"], "transcript": transcript["track"], "block": block, "note": note, "code": code}


def pick(raw, job=None, clips=None):
    raw = Path(raw); dur = duration(raw)
    tracks = [measure_track(raw, k, dur) for k in range(VS.streams(raw))]
    d = decide(tracks)
    TIMING = 0                # the transcriber and the edge tools read the first audio track: the cut was TIMED on it (Sol round 2)
    d["lag_map"], d["steps"] = [], []
    if d["ship"] is not None and d["ship"] != TIMING:
        m, pieces = lag_map(raw, TIMING, d["ship"], dur); d["lag_map"] = m
        if not map_covers(m, dur):
            d.update(ship=None, code="NOEVIDENCE", block=f"no clear speech windows across the take to prove where track {d['ship']} "
                     f"lines up with track {TIMING}")
        else:
            st = find_steps(raw, TIMING, d["ship"], m)
            d["steps"] = sorted(st + inner_changes(m, pieces, st))        # a change and back: la == lb
            ls = sorted(l for _, _, l in m); d["lag_range_ms"] = [round(ls[0] * 1000, 2), round(ls[-1] * 1000, 2)]
    out = {"version": VERSION, "file": str(raw), "duration": round(dur, 1), "tracks": tracks, **d,
           "chain": "picked track -> the shipped cut -> Auphonic preset «claude» -> workflows/voice-soften.py"}
    if job:
        p = Path(job) / "review" / "voice-chain.json"; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    if clips:
        Path(clips).mkdir(parents=True, exist_ok=True)
        for t in tracks:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(WINDOWS[0]), "-t", "15", "-i", str(raw), "-map", f"0:a:{t['track']}",
                            "-ac", "1", "-ar", str(SR), str(Path(clips) / f"{raw.stem}-track{t['track']}-{t['skips_per_min']}skips-per-min.wav")], check=False)
    return out


def stream_info(path, k):
    """(sample rate, duration s, start s) of audio stream k, from the STREAM (Sol r3 #3: never the container's duration): its duration, else
    its DURATION tag (MKV), else its samples counted by decoding it; a probe that fails STOPS (never a guessed rate: Sol r2 #5)"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"a:{k}", "-show_entries", "stream=sample_rate,duration,start_time:stream_tags=DURATION",
                        "-of", "json", str(path)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    try:
        st = json.loads(r.stdout)["streams"][0]; rate = int(st["sample_rate"]); start = float(st.get("start_time") or 0.0)
    except (ValueError, KeyError, IndexError, TypeError):
        raise SystemExit(f"✗ VOICECHAIN PROBE {Path(path).name}: audio stream {k} unreadable by ffprobe ({(r.stderr or '').strip()[-200:]})")
    d, tag = st.get("duration"), (st.get("tags") or {}).get("DURATION")
    if d not in (None, "N/A"):
        return rate, float(d), start
    if tag:
        h, mi, se = tag.split(":"); return rate, int(h) * 3600 + int(mi) * 60 + float(se), start
    dec = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", f"0:a:{k}", "-ac", "1", "-c:a", "pcm_s16le", "-f", "s16le", "-"],
                         stdin=subprocess.DEVNULL, capture_output=True)
    if dec.returncode:
        raise SystemExit(f"✗ VOICECHAIN PROBE {Path(path).name}: audio stream {k} has no duration and does not decode")
    return rate, len(dec.stdout) / 2 / rate, start


class Voice:
    """what a cutter needs from the chain for one raw: .track (the audio stream that ships her voice) and .pre(a, b) = the filter that
    puts the kept span [a, b] of that track on the timing track's clock, sample-exact ("" when within 5 ms), written before its atrim:
    «[k:a:{v.track}]{v.pre(a, b)}atrim=a:b». pre() raises SystemExit (OFFSET) for a span that touches an OBS step."""
    def __init__(self, path, track, m=None, steps=None, timing=0):
        self.path, self.track, self.map, self.steps, self.timing = path, track, m or [], steps or [], timing
        self.rate, self.dur, self.start = stream_info(path, track) if track != timing else (SR, None, 0.0)

    def lag(self, a, b):
        if self.track == self.timing:
            return 0.0, "timing"
        return seg_lag(float(a), float(b), self.map, self.steps, self.rate)

    def pre(self, a, b):
        l, why = self.lag(a, b)
        if l is None:
            raise SystemExit(f"✗ VOICECHAIN OFFSET {Path(self.path).name}: {why} (the word edges are measured on track {self.timing}): "
                             f"never cut on it; move the cut off the step or cut that span from track {self.timing}")
        if self.dur is not None and (b + max(l, 0.0) > self.dur + 0.5 / self.rate or a + min(l, 0.0) < -0.5 / self.rate):
            raise SystemExit(f"✗ VOICECHAIN EDGE {Path(self.path).name}: the kept span {a:.3f}-{b:.3f} s needs track {self.track} from "     # Sol r2 #4: never
                             f"{a + l:.3f} to {b + l:.3f} s, outside its 0-{self.dur:.3f} s: the shift would fill it with silence")   # padded voice
        if l > 0 and abs(self.start) > 0.5 / self.rate:     # the atrim path rebases to 0 (Opus r2 #3, Sol r3 #4): only for a stream that starts at 0
            raise SystemExit(f"✗ VOICECHAIN ORIGIN {Path(self.path).name}: track {self.track} starts at {self.start:.4f} s, not 0: a shifted cut "
                             f"would move it; cut that span from track {self.timing}")
        return pre_filter(l, self.rate)


def ship(J, p, log=print):
    """the audio track of file p that ships her voice, for ANY lane's cutter (splice.sh: reels + Nick body + rough-cut; the intro's
    front.py; skool-edit / skool-fast; the body lane's dialogue.py): before this every cutter took «[k:a]» = ffmpeg's FIRST audio
    track, the Samson file that jumps in time, on every OBS raw. Every file with two or more audio streams is measured, wherever it
    lives (a job with no raw/, a pickup by absolute path: Sol r1 #6, Opus r1 #3); a file with ONE stream has no other choice: track 0,
    nothing measured, no cost (iPhone reels, reuse segments). Cached per file (size + mtime + VERSION) in J/review/voice-chain/. Every
    track jumps = stop (fail-closed); two or more streams and no pick = stop. -> Voice (.track, .pre(a, b)). SystemExit on a stop."""
    import hashlib, os, time
    J = Path(J)
    f = Path(os.path.abspath(p)); jd = Path(os.path.abspath(J))
    if jd not in f.parents:                          # a raw handed by its link target is named by its place in the job (Sol r2 #4)
        f = next((Path(os.path.abspath(e)) for e in (jd / "raw").rglob("*") if e.is_file() and e.resolve() == Path(p).resolve()), f)
    n = VS.streams(f)
    if n == 0:
        raise SystemExit(f"✗ VOICECHAIN NOAUDIO {f.name}: no audio stream")
    if n == 1:                                        # one track = no other choice: nothing to measure, no cost
        return Voice(f, 0)
    rel = str(f.relative_to(jd)) if jd in f.parents else "abs-" + hashlib.sha1(str(f).encode()).hexdigest()[:12] + "-" + f.name
    st = f.stat()
    c = J / "review" / "voice-chain" / (rel.replace("/", "__") + ".json")
    key = [rel, st.st_size, st.st_mtime_ns, VERSION]
    try:
        r = json.loads(c.read_text())
        if (r.get("key") != key or not isinstance(r.get("ship"), int) or not 0 <= r["ship"] < n or not isinstance(r.get("tracks"), list)
                or not isinstance(r.get("lag_map"), list) or not all(isinstance(x, list) and len(x) == 3 and abs(x[2]) < 0.5 for x in r["lag_map"])
                or not isinstance(r.get("steps"), list) or not all(isinstance(x, list) and len(x) == 4 for x in r["steps"])):
            raise ValueError
    except Exception:
        r = dict(pick(f), key=key)
        if r["ship"] is not None:                     # a stop is never cached: the next run measures again
            c.parent.mkdir(parents=True, exist_ok=True); tmp = c.with_name(f"{c.name}.{os.getpid()}.{time.time_ns()}.tmp")
            tmp.write_text(json.dumps(r, indent=1, ensure_ascii=False)); os.replace(tmp, c)
    log(report_line(r))
    if r["ship"] is not None:
        return Voice(f, int(r["ship"]), r["lag_map"], r["steps"])
    raise SystemExit(f"✗ VOICECHAIN {r.get('code') or 'NOPICK'} {f.name}: {r['block']}")


def report_line(r):
    if r["block"]:
        return f"voice: BLOCK {Path(r['file']).name}: {r['block']}"
    ship = next(t for t in r["tracks"] if t["track"] == r["ship"])
    return (f"voice: {Path(r['file']).name} track {r['ship']} (ship), track {r['transcript']} (transcript), "
            f"{ship['skips_per_min']} skips/min" + (f", lag vs track 0 {r['lag_range_ms'][0]:+.1f} to {r['lag_range_ms'][1]:+.1f} ms "
            f"(each kept span shifted by its own)" if r.get("lag_range_ms") and max(map(abs, r["lag_range_ms"])) > MAX_OFFSET_S * 1000 else "")
            + "".join((f"; OBS step {st[2] * 1000:+.0f} -> {st[3] * 1000:+.0f} ms" if st[2] != st[3] else "; the lag changes and comes back")
                      + f" at {st[0]:.1f}-{st[1]:.1f} s (no cut there)" for st in r.get("steps") or [])
            + (f"; {r['note']}" if r["note"] else ""))


if __name__ == "__main__":
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    if len(a) >= 2 and a[0] == "track":           # for shell cutters (splice.sh): {"track", "pre": [per --segs span]} as JSON on stdout, the report on stderr
        if not opt("--job"):
            sys.exit("track needs --job <dir>")
        try:
            v = ship(opt("--job"), a[1], log=lambda s: print(s, file=sys.stderr, flush=True))
            segs = json.loads(Path(opt("--segs")).read_text()) if opt("--segs") else []      # [[a, b], ...] of this raw, in the cut's order
            print(json.dumps({"track": v.track, "pre": [v.pre(x, y) for x, y in segs]}))
        except SystemExit as e:
            print(e, file=sys.stderr); sys.exit(2)
        sys.exit(0)
    if len(a) < 2 or a[0] != "pick":
        sys.exit(__doc__)
    r = pick(a[1], opt("--job"), opt("--clips"))
    for t in r["tracks"]:
        print(f"  track {t['track']}: {t['skips_per_min']} skips/min, highs {t['spectrum'].get('highs') if t['spectrum'] else None}, "
              f"isolation: {'; '.join(t['isolation']) or 'none'}")
    print(report_line(r))
    sys.exit(2 if r["block"] else 0)
