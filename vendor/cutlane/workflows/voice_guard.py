# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""voice_guard.py — the processed voice never silences her speech (2026-10-24, E88 of edit-skool-video).

  uv run workflows/voice_guard.py <cut-dialogue.wav> <processed-voice.wav>      (exit 1 + the spans when it does)

A Skool lesson shipped «So this is 53.» with «…cheaper. This is the economy.» gone: the cut was right, but the rebuilt voice held 5.4 s of
digital silence there. Whatever builds a voice from the cut (Auphonic, a reuse of an earlier Auphonic output, a de-noise), this compares the
two on the cut clock: speech-level sound in the cut dialogue (>= -32 dBFS) that is digital silence in the processed voice (<= -90 dBFS) for
0.5 s or more is a bug. Used by workflows/skool-fast.py (voice reuse) and the edit-youtube-body runner (make_body.py, after Auphonic).
"""
import subprocess, sys
from pathlib import Path


def silenced_speech(pre, voice, win=0.25, need_s=0.5):
    """[(t0, t1)] on the cut clock where `pre` holds speech-level sound and `voice` is digital silence, for need_s or longer"""
    import numpy as np
    def lv(f):
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(f), "-ac", "1", "-ar", "8000", "-f", "f32le", "-"], capture_output=True).stdout
        a = np.frombuffer(r, np.float32); h = int(8000 * win); n = len(a) // h
        return 20 * np.log10(np.sqrt((a[:n * h].reshape(n, h) ** 2).mean(1)) + 1e-9)
    if not (Path(pre).exists() and Path(voice).exists()):
        return []
    p, v = lv(pre), lv(voice); n = min(len(p), len(v))
    bad = (p[:n] >= -32) & (v[:n] <= -90)
    out, k = [], 0
    while k < n:
        if bad[k]:
            j = k
            while j < n and bad[j]:
                j += 1
            if (j - k) * win >= need_s:
                out.append((k * win, j * win))
            k = j
        else:
            k += 1
    return out


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    lost = silenced_speech(sys.argv[1], sys.argv[2])
    for a, b in lost:
        print(f"SILENCED {a:.2f}-{b:.2f} s: speech in the cut, digital silence in the processed voice")
    print(f"VOICE GUARD {'FAIL' if lost else 'PASS'}: {len(lost)} silenced span(s)")
    sys.exit(1 if lost else 0)
