#!/usr/bin/env python3
"""voice-soften.py <voice.wav> [out.wav] : the step after her Auphonic preset, version X of her blind test on the Jev intro (her pick 2026-10-31, after B).

Her voice «sounds like I am screaming at people»: she picked, blind, the preset plus a split-band dynamic cut at 2.2-4.5 kHz. The band dips only when
it pushes, nothing else moves. It is not a preset setting: Auphonic has no band or dynamic EQ control, so `auphonic.py` runs this on what comes back,
for every lane. Her preset stays as approved. In place when no out is given; length and timing kept to the sample (asserted, the voice sits under picture).

Numbers: `projects/_lessons/capcut/ref/RESEARCH-real-voice-2026-10-31.md`. THR_DB is an absolute level, not a percentile: Auphonic
puts every voice on one loudness, so a fixed level also holds on a short repair patch, where a percentile would not.
"""
import os, re, subprocess, sys

import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, uniform_filter1d
from scipy.signal import butter, sosfiltfilt

LO, HI = 2200, 4500        # the band she heard softened
THR_DB = -36.0             # the band's level over 8 ms, above which it dips
RATIO = 4
MAX_CUT = 8.0              # dB
PEAK_DB = -1.5             # her preset's ceiling: nothing leaves this step above it
BASS = "bass=g=7:f=140:w=0.7"  # warmth, OFF by default. Picked 2026-11-08 by ear on the Voice-Isolated OBS voice («2 sounds better»), then
                           # the same day OBS's Mic Mode went to Standard and on her full voice she picked «A, no warmth»
                           # (projects/_voice-test-2026-11-08/). VOICE_BASS=1 turns it on (an old isolated take only).


def soften(y, sr):
    """y = samples x channels. One gain from the mid signal, applied to the band of every channel, so a stereo file keeps its image."""
    sos = butter(3, [LO, HI], "bandpass", fs=sr, output="sos")
    band = sosfiltfilt(sos, y, axis=0)
    lvl = 10 * np.log10(uniform_filter1d(band.mean(1) ** 2, int(.008 * sr)) + 1e-14)
    cut = np.minimum(np.maximum(lvl - THR_DB, 0) * (1 - 1 / RATIO), MAX_CUT)
    cut = gaussian_filter1d(cut, .012 * sr)
    return y - band + band * 10 ** (-cut / 20)[:, None], cut


def ceiling(x, sr):
    """The few peaks over her ceiling get a 5 ms dip, looking ahead, so nothing shifts in time. A band cut can raise a peak (-1.3 -> -1.0 dBFS on a whole video)."""
    ceil = 10 ** ((PEAK_DB - .1) / 20)
    env = maximum_filter1d(np.abs(x).max(1), int(.005 * sr))
    g = np.minimum(1.0, ceil / np.maximum(env, 1e-9))
    g = gaussian_filter1d(g, .001 * sr)
    x = x * np.minimum(g, ceil / np.maximum(np.abs(x).max(1), 1e-9))[:, None]
    return x, float((g < .9999).mean() * 100)


def bass(y, sr):
    """her warmth step: ffmpeg's low shelf (the exact filter of the clip she picked), same sample count in and out (asserted)"""
    ch = y.shape[1]
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", str(ch), "-i", "-", "-af", BASS,
                        "-f", "f32le", "-"], input=y.astype("<f4").tobytes(), capture_output=True)
    if r.returncode:
        sys.exit(f"voice bass failed: {r.stderr.decode(errors='replace').strip()[-200:]}")
    out = np.frombuffer(r.stdout, "<f4").astype("float64").reshape(-1, ch)
    if len(out) != len(y):
        sys.exit(f"voice bass changed the length: {len(out)} vs {len(y)}: refused, the voice is the clock")
    return out


def lufs(y, sr):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-af", "ebur128", "-f", "null", "-"],
                       input=y.mean(1).astype("<f4").tobytes(), capture_output=True).stderr.decode()
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])


def run(src, dst):
    info = sf.info(src)
    y, sr = sf.read(src, always_2d=True, dtype="float64")
    out, cut = soften(y, sr)
    warm = os.environ.get("VOICE_BASS", "0") == "1"
    if warm:
        out = bass(out, sr)
    before, after = lufs(y, sr), lufs(out, sr)     # no level given back: on a whole video it lands on the preset's -14, and a gain would dip far more peaks
    out, dipped = ceiling(out, sr)
    if len(out) != info.frames:
        sys.exit(f"voice-soften changed the length: {len(out)} vs {info.frames}: refused, the voice is the clock")
    tmp = f"{dst}.soften.tmp.wav"
    sf.write(tmp, out, sr, subtype=info.subtype)
    os.replace(tmp, dst)
    print(f"  voice soften: 2.2-4.5 kHz cut up to {cut.max():.1f} dB, active {100 * (cut > .1).mean():.0f} % of the time, loudness {after - before:+.1f} dB, peaks dipped on {dipped:.3f} % of samples"
          + (f", warmth {BASS}" if warm else ", warmth off (her pick on the full voice; VOICE_BASS=1 on)"))


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else sys.argv[1])
