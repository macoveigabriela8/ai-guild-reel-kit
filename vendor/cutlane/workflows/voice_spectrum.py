# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""voice_spectrum.py: is this her real voice or a Voice-Isolated one? (root cause «Claude Code daily uses», 2026-11-06)

  uv run workflows/voice_spectrum.py measure <file> [--stream 0] [--start 30] [--secs 120]
  uv run workflows/voice_spectrum.py intake  <file> [--stream 0]      exit 2 = BLOCK (isolation cliff / > 20 % digital zero)
  uv run workflows/voice_spectrum.py deliver <final> [--ref <ref.json|file>]   exit 2 = FAIL (a band > 10 dB short of her reference)
  uv run workflows/voice_spectrum.py take    <file>                    the filming check (2-min test take): highs > -45, lows > -5, zero < 5 %

Measured on LOUD frames only (top 30 % by 1-4 kHz energy, 85 ms Hann frames), so pauses never decide the spectrum:
  highs = 11-16 kHz vs 1-4 kHz (dB)   Voice Isolation cuts above ~11 kHz: -56.6 on the daily-uses raw, -37.2 on the ElevenLabs body
  lows  = 80-160 Hz vs 1-4 kHz (dB)   Voice Isolation cuts below ~160 Hz: -12.9 on daily-uses, +7.5 on ElevenLabs
  zero  = share of 50 ms slices at digital zero (below one 16-bit step). Isolation gates pauses to zero: 43 % on daily-uses.
The 11-05 lesson: a MICWARN that only warns let a dull, thin voice reach the published video. Intake now BLOCKS; delivery compares
the finished voice with her reference (the ElevenLabs body after the same Auphonic «claude» + voice-soften chain).
"""
import json, subprocess, sys
from pathlib import Path

import numpy as np

SR = 48000
# her reference, measured BY THIS TOOL (same method both sides; the root-cause doc's numbers came from another window/method):
#   elevenlabs-voices-body audio/voice-auphonic.wav  highs -39.8  lows +1.4   (daily-uses after the same chain: -42.6 / -17.6 -> FAIL on lows)
#   elevenlabs-voices-body audio/voice-pre.wav       highs -43.0  lows +5.2   (daily-uses raw splice: -59.0 / -20.3 -> BLOCK)
REF = {"name": "elevenlabs-voices-body after Auphonic claude + voice-soften (filmed 11-04, her «studio level»)",
       "highs": -39.8, "lows": 1.4}
PICK_REF = {"name": "grok-bot-all-features body after Auphonic claude + voice-soften = OBS's own mic (Voice-Isolated), her pick by ear 2026-11-07 (B46)",
            "highs": -41.3, "lows": -17.6}   # 5-15 min of the body; since 2026-11-08 every take records only this voice (samson_rec off, her yes)
RAW_REF = {"highs": -43.0, "lows": 5.2}
INTAKE = {"highs": -50.0, "lows": -5.0, "zero": 0.20}
TAKE = {"highs": -45.0, "lows": -5.0, "zero": 0.05}
SHORTFALL_DB = 10.0


def load(path, stream=0, start=30.0, secs=120.0):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(secs), "-i", str(path), "-map", f"0:a:{stream}",
           "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    x = np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.float32)
    if len(x) < SR * 5 and start > 0:                       # a short file: measure all of it
        return load(path, stream, 0.0, secs)
    return x


def measure(x):
    if len(x) < SR:
        return {"highs": None, "lows": None, "zero": None, "seconds": len(x) / SR}
    n = len(x) // 2400; sl = x[: n * 2400].reshape(n, 2400)
    zero = float((np.abs(sl).max(1) < 1.0 / 32768).mean())
    N, hop = 4096, 2048
    w = np.hanning(N); f = np.fft.rfftfreq(N, 1 / SR)
    idx = np.arange(0, len(x) - N, hop)
    P = np.abs(np.fft.rfft(np.stack([x[i:i + N] * w for i in idx]), axis=1)) ** 2
    band = lambda a, b: P[:, (f >= a) & (f < b)].mean(1)
    mid = band(1000, 4000)
    loud = mid >= np.percentile(mid, 70)
    db = lambda a, b: float(10 * np.log10(band(a, b)[loud].mean() / mid[loud].mean() + 1e-30))
    return {"highs": round(db(11000, 16000), 1), "lows": round(db(80, 160), 1), "zero": round(zero, 3), "seconds": round(len(x) / SR, 1)}


def streams(path):
    """the number of audio streams; a probe that FAILS stops (never read as «one stream = track 0»: Sol r2 #5, loop S2b 2026-11-08)"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_streams", "-of", "json", str(path)],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"✗ VOICECHAIN PROBE {Path(str(path)).name}: ffprobe failed ({(r.stderr or '').strip()[-200:]})")
    return len(json.loads(r.stdout or "{}").get("streams", []))


def intake_problems(m):
    out = []
    if m["highs"] is not None and m["highs"] < INTAKE["highs"]:
        out.append(f"isolation cliff: highs {m['highs']} dB < {INTAKE['highs']} (11-16 kHz vs 1-4 kHz)")
    if m["lows"] is not None and m["lows"] < INTAKE["lows"]:
        out.append(f"isolation cliff: lows {m['lows']} dB < {INTAKE['lows']} (80-160 Hz vs 1-4 kHz)")
    if m["zero"] is not None and m["zero"] > INTAKE["zero"]:
        out.append(f"{m['zero']:.0%} digital zero > {INTAKE['zero']:.0%} (pauses gated)")
    return out


def take_problems(m):
    out = []
    if m["highs"] is None or m["highs"] <= TAKE["highs"]: out.append(f"highs {m['highs']} dB, need > {TAKE['highs']}")
    if m["lows"] is None or m["lows"] <= TAKE["lows"]: out.append(f"lows {m['lows']} dB, need > {TAKE['lows']}")
    if m["zero"] is None or m["zero"] >= TAKE["zero"]: out.append(f"digital zero {m['zero']}, need < {TAKE['zero']}")
    return out


def deliver_problems(m, ref=REF):
    out = []
    for k in ("highs", "lows"):
        if m[k] is None or m[k] < ref[k] - SHORTFALL_DB:
            out.append(f"{k} {m[k]} dB is more than {SHORTFALL_DB:.0f} dB under her reference {ref[k]} ({ref.get('name', 'ref')})")
    return out


def job_voice_reds(job="."):
    """delivery gate for a job folder: her finished voice (audio/voice-auphonic.wav, the voice before music and sfx) vs REF.
    A job with no voice file is a red (an empty answer never reads as a pass)."""
    v = Path(job) / "audio" / "voice-auphonic.wav"
    if not v.exists():
        return [f"VOICESPEC: no {v} to compare with her reference voice"]
    m = measure(load(v))
    a, b = deliver_problems(m), deliver_problems(m, PICK_REF)          # her studio voice OR the OBS voice she picked by ear: a voice
    return [] if not a or not b else [f"VOICESPEC {x}" for x in a + b]  # 10 dB under BOTH is broken (ONE VOICE CHAIN, 2026-11-08)


def main(a):
    if len(a) < 2 or a[0] not in ("measure", "intake", "deliver", "take"):
        print(__doc__); return 2
    mode, path = a[0], a[1]
    opt = lambda k, d: type(d)(a[a.index(k) + 1]) if k in a else d
    stream, start, secs = opt("--stream", 0), opt("--start", 30.0), opt("--secs", 120.0)
    m = measure(load(path, stream, start, secs)); m["file"] = path; m["stream"] = stream
    if mode == "measure":
        print(json.dumps(m)); return 0
    if mode == "intake":
        bad = intake_problems(m)
        if bad:
            print(f"BLOCK voice {Path(path).name} track {stream + 1}: " + "; ".join(bad) +
                  ". This is macOS Voice Isolation on OBS's Samson. Use her clean voice: audio track 1 of a take remuxed by "
                  "voice_take.py, or ~/Movies/samson-clean/samson-clean-<take time>.wav. Never edit on the isolated track.")
            print(json.dumps(m)); return 2
        print("PASS voice", json.dumps(m)); return 0
    if mode == "take":
        bad = take_problems(m)
        print(("FAIL " + "; ".join(bad)) if bad else "PASS clean voice", json.dumps(m)); return 2 if bad else 0
    ref = REF
    if "--ref" in a:
        r = a[a.index("--ref") + 1]
        ref = json.load(open(r)) if r.endswith(".json") else dict(measure(load(r)), name=Path(r).name)
    bad = deliver_problems(m, ref)
    print(("FAIL voice vs reference: " + "; ".join(bad)) if bad else f"PASS voice vs reference ({ref.get('name', 'ref')})", json.dumps(m))
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
