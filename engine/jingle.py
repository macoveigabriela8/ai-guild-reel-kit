"""jingle.py: cut Auphonic's FREE-plan jingle off the cleaned voice (her note 2026-12-07: «the free 2 hours come with the jingles»).

    python3 engine/jingle.py <input voice.wav> <auphonic output.wav>     # rewrites the output in place; prints what it did

Auphonic's free plan puts an audible musical ident at the start and the end of every file (auphonic.com/pricing: "Includes
Auphonic jingle: Free yes, paid no"). We know what went in, so: find where our voice sits inside the output (cross-correlation of the
two loudness envelopes, 10 ms steps) and keep exactly that span. A paid account's file is already the input's length: nothing
changes. Exit 1 when the voice cannot be found inside (match < 0.5): reel.py then falls back to the local cleanup."""
import subprocess, sys
import numpy as np

SR, HOP = 16000, 160          # 10 ms envelope steps


def pcm(p):
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(p), "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def env(x):
    n = len(x) // HOP
    e = np.sqrt((x[:n * HOP].reshape(n, HOP) ** 2).mean(1) + 1e-9)
    e = np.log10(e)
    return (e - e.mean()) / (e.std() + 1e-9)


def strip(src, out):
    a, b = pcm(src), pcm(out)
    extra = (len(b) - len(a)) / SR
    if extra < 0.3:                                    # a paid account (or no jingle): same length, leave it
        return 0.0, extra, 1.0
    ea, eb = env(a), env(b)
    best, score = 0, -1.0
    for k in range(0, len(eb) - len(ea) + 1):          # slide our voice along the output, 10 ms at a time
        s = float(np.dot(ea, eb[k:k + len(ea)]) / len(ea))
        if s > score:
            best, score = k, s
    if score < 0.5:
        sys.exit(f"jingle: our voice not found inside Auphonic's file (match {score:.2f})")
    off = best * HOP / SR
    tmp = str(out) + ".nojingle.wav"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{off:.3f}", "-t", f"{len(a) / SR:.3f}", "-i", str(out), "-c:a", "pcm_s16le", "-ar", "48000", tmp], check=True)
    import os; os.replace(tmp, out)
    return off, extra, score


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    off, extra, score = strip(sys.argv[1], sys.argv[2])
    print(f"jingle: {extra:.2f} s extra in Auphonic's file" + (f", voice found at {off:.2f} s (match {score:.2f}), jingle cut" if extra >= 0.3 else ", nothing to cut"))
