"""asr_chunks.py <wav16k mono> <out.json> [prompt]
Whisper in SHORT pieces split at her pauses, each heard alone (no memory of the piece before).
WHY (2026-11-19): heard as one file, Whisper AND WhisperX merge a line she says twice in a row into ONE line
("Setting it up, it's simple. Setting it up, it's simple." -> one), so every text check passed and the retake shipped.
A piece of <= ~9 s that starts at a pause has nothing to merge with. One process, the model loads once."""
import json, os, sys, wave
import numpy as np, mlx_whisper
wav, out = sys.argv[1], sys.argv[2]; prompt = sys.argv[3] if len(sys.argv) > 3 else None
w = wave.open(wav); a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768; sr = w.getframerate()
hop = sr // 100; n = len(a) // hop
db = 20 * np.log10(np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(1) + 1e-12))
thr = max(np.percentile(db, 8) + 9, np.percentile(db, 95) - 24); sp = db > thr
runs, i = [], 0
while i < n:
    if sp[i]:
        j = i
        while j < n and sp[j]: j += 1
        if runs and i - runs[-1][1] < 22: runs[-1][1] = j
        else: runs.append([i, j])
        i = j
    else: i += 1
runs = [r for r in runs if r[1] - r[0] >= 8]
CAP = int(os.environ.get("REEL_PIECE", "900"))   # longest piece, 1/100 s. The re-hear after the cut uses 400: two takes said with no pause between them still land in different pieces
q = []
for s_, e_ in runs:                           # an island longer than the cap is broken at its quietest moment (away from its ends)
    while e_ - s_ > CAP:
        lo, hi = s_ + max(60, CAP // 3), min(e_ - 60, s_ + CAP)
        if hi <= lo: break
        m = lo + int(np.argmin(db[lo:hi])); q.append([s_, m]); s_ = m
    q.append([s_, e_])
runs = q
chunks = []                                   # join islands into pieces of <= 9 s, always breaking at a pause
for s, e in runs:
    if chunks and e - chunks[-1][0] <= CAP and s - chunks[-1][1] < 60: chunks[-1][1] = e
    else: chunks.append([s, e])
words = []
for s, e in chunks:
    t0 = max(0, s - 12) / 100; seg = a[int(t0 * sr):int((e + 15) / 100 * sr)]
    r = mlx_whisper.transcribe(seg, path_or_hf_repo="mlx-community/whisper-large-v3-turbo", word_timestamps=True, condition_on_previous_text=False, initial_prompt=prompt, verbose=None)
    for sg in r["segments"]:
        for x in sg.get("words", []):
            if x["word"].strip(): words.append({"w": x["word"].strip(), "start": round(x["start"] + t0, 3), "end": round(x["end"] + t0, 3)})
json.dump({"words": words, "chunks": [[s / 100, e / 100] for s, e in chunks]}, open(out, "w"))
print(f"asr_chunks: {len(chunks)} pieces, {len(words)} words")
