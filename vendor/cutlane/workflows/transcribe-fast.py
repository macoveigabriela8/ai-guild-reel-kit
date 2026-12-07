#!/usr/bin/env python3
"""transcribe-fast.py — the 10-minute lane's transcriber: Whisper on the Apple GPU for the TEXT, WhisperX's wav2vec2 aligner for the WORD EDGES.

  transcribe-fast.py <job_dir>                      -> <job_dir>/transcript/words.json (reused if present; --force to redo)
  transcribe-fast.py --file <audio|video> --out <words.json>   (a read-back, a pickup: never touches a job's transcript/)

Same words.json shape as rough-cut/scripts/transcribe.sh ({"language","clips":[{"clip","path","duration","words":[{"w","start","end","prob"}]}]}),
so every downstream tool (skool-cut, splice.sh, skool-edges, cut-audit) reads it unchanged.

WHY (measured 2026-10-15 on authentication_methods.mp4, 10.5 min, M4 Pro): WhisperX large-v3 on CPU int8 = 234 s. mlx-whisper large-v3-turbo (GPU) text
14 s + wav2vec2 alignment 16 s = 30 s, and the word edges are the SAME: 97.7 % of words matched, start times a median 9 ms apart, p90 30 ms. The
earlier rejection of mlx-whisper (START.md "tested and rejected") measured mlx-whisper's OWN word timestamps (median 0.25 s off): the fix is to keep
WhisperX's aligner and replace only the slow text pass. The aligner needs segment windows: Whisper's segments are merged into <= 25 s chunks padded
0.3 s each side (a word on a segment edge was squeezed otherwise), and every edge that matters is measured on the waveform by skool-edges anyway.

Falls back to transcribe.sh (WhisperX end to end) on any failure, loudly, so an edit never stops here.
"""
import re, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = Path(os.environ.get("VIDEO_EDITOR_WHISPERX_VENV", Path.home() / ".cache/video-editor/whisperx-venv"))
SH = ROOT / ".claude/skills/rough-cut/scripts/transcribe.sh"
MODEL = os.environ.get("FAST_WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
CHUNK, PAD = 25.0, 0.3

PY = r'''
import json, sys, os, warnings
warnings.filterwarnings("ignore")
wav, out, model, lang, clip, path, chunk, pad = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6], float(sys.argv[7]), float(sys.argv[8])
import mlx_whisper
tr = mlx_whisper.transcribe(wav, path_or_hf_repo=model, language=lang, word_timestamps=False, condition_on_previous_text=False)
segs = [{"start": float(s["start"]), "end": float(s["end"]), "text": s["text"].strip()} for s in tr["segments"] if s["text"].strip()]
# merge into <= chunk s windows, padded (clamped to the neighbours): the aligner gets whole words, never a squeezed edge
merged = []
for s in segs:
    if merged and s["end"] - merged[-1]["start"] <= chunk:
        merged[-1]["end"] = s["end"]; merged[-1]["text"] += " " + s["text"]
    else:
        merged.append(dict(s))
import whisperx
audio = whisperx.load_audio(wav)
dur = len(audio) / 16000.0
for i, m in enumerate(merged):
    lo = merged[i - 1]["end"] if i else 0.0
    hi = merged[i + 1]["start"] if i + 1 < len(merged) else dur
    m["start"] = max(lo, m["start"] - pad); m["end"] = min(hi, m["end"] + pad)
align, meta = whisperx.load_align_model(language_code=lang, device="cpu")
al = whisperx.align(merged, align, meta, audio, "cpu", return_char_alignments=False)
words = []
for s in al.get("segments", []):
    for w in s.get("words", []):
        if "start" in w and "end" in w:
            words.append({"w": str(w.get("word", "")).strip(), "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3), "prob": round(float(w.get("score", 1.0)), 3)})
json.dump({"language": lang, "clips": [{"clip": clip, "path": path, "duration": round(dur, 3), "words": words}]}, open(out, "w"), indent=2)
print(f"[transcribe-fast] {len(words)} words from {len(segs)} whisper segments ({len(merged)} align windows)", file=sys.stderr)
'''


def fast(path: Path, out: Path, lang: str):
    wav = out.with_suffix(".16k.wav")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True)
    py = VENV / "bin/python"
    r = subprocess.run([str(py), "-c", PY, str(wav), str(out), MODEL, lang, path.name, str(path), str(CHUNK), str(PAD)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    wav.unlink(missing_ok=True)
    if r.returncode or not out.exists():
        raise RuntimeError((r.stderr or r.stdout)[-1200:])
    sys.stderr.write(r.stderr.strip().splitlines()[-1] + "\n" if r.stderr.strip() else "")


COVER_PY = r"""
import json, sys, re, numpy as np, warnings
warnings.filterwarnings("ignore")
import mlx_whisper
f32, words_json, model, lang = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
a = np.fromfile(f32, dtype=np.float32); sr = 16000; hop = 640; n = len(a) // hop
db = 20 * np.log10(np.sqrt(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1)) + 1e-9)
thr = max(-45.0, float(np.percentile(db, 95)) - 30.0)
ws = json.load(open(words_json))
cov = np.zeros(n, bool)
for w in ws:
    cov[int(w["start"] / 0.04):int(w["end"] / 0.04) + 1] = True
runs, cur = [], None
for i, v in enumerate(db):
    t = i * 0.04
    if v >= thr:
        if cur and t - cur[1] < 0.5: cur[1] = t + 0.04
        else:
            if cur: runs.append(cur)
            cur = [t, t + 0.04]
if cur: runs.append(cur)
runs = [r for r in runs if r[1] - r[0] >= 0.6 and not cov[int(max(0, r[0] - 0.1) / 0.04):int((r[1] + 0.1) / 0.04) + 1].any()]
silent = []                                                 # a «word» lying on silence (the aligner's / Whisper's invented «Thank you.»)
for w in ws:
    seg = db[max(0, int(w["start"] / 0.04) - 2):int(w["end"] / 0.04) + 3]
    if len(seg) and float(seg.max()) < thr - 10: silent.append(w)
JUNK = {"", "thank you", "thank you.", "you", "thanks for watching", "thanks for watching!"}
fixes = []
align = None
for r in runs:
    before = [w for w in ws if w["end"] <= r[0] + 0.05 and w not in silent]
    k = len(before)
    while k > 0 and r[0] - before[k - 1]["start"] < 12 and not (k < len(before) and str(before[k - 1]["w"]).rstrip().endswith((".", "?", "!"))):
        k -= 1                                              # back to the start of the sentence before the run (a word slid onto the wrong take lies there)
    w0 = max(0.0, (before[k]["start"] if k < len(before) else r[0]) - 0.2); w1 = min(len(a) / sr, r[1] + 0.3)
    import whisperx
    if align is None:
        align = whisperx.load_align_model(language_code=lang, device="cpu")
    new = []
    # TWO short slices, each heard and aligned on its own: the sentence before the run, then the run itself (one combined window lost the
    # «cut, cut» + retake of the closing line, 2026-10-17); a slice of junk (Whisper's «Thank you.» on noise) adds nothing
    cut_at = max(w0, r[0] - 0.25)
    for s0, s1 in ((w0, cut_at), (cut_at, w1)):
        if s1 - s0 < 0.3:
            continue
        clip = a[int(s0 * sr):int(s1 * sr)]
        res = mlx_whisper.transcribe(clip, path_or_hf_repo=model, language=lang, condition_on_previous_text=False)
        text = " ".join(s_["text"].strip() for s_ in res["segments"]).strip()
        if text.lower().strip(" .!") in JUNK or (s0 == cut_at and len(text.split()) <= 1 and r[1] - r[0] < 1.0):
            continue                                        # one word in a sub-second burst is noise («blankets» inside a note, 2026-10-17)
        al = whisperx.align([{"start": 0.0, "end": s1 - s0, "text": text}], align[0], align[1], clip, "cpu", return_char_alignments=False)
        new += [{"w": str(x.get("word", "")).strip(), "start": round(s0 + float(x["start"]), 3), "end": round(s0 + float(x["end"]), 3), "prob": round(float(x.get("score", 0.5)), 3), "relisten": True}
                for s_ in al.get("segments", []) for x in s_.get("words", []) if "start" in x and "end" in x and str(x.get("word", "")).strip()]
    old = [w for w in ws if w0 <= (w["start"] + w["end"]) / 2 <= w1]
    if len(new) >= len(old):
        fixes.append({"t0": w0, "t1": w1, "old": " ".join(w["w"] for w in old), "new": new})
print(json.dumps({"fixes": fixes, "silent": silent, "runs": runs, "thr": thr}))
"""


def coverage_relisten(media: Path, words: list, lang: str):
    """her 2026-10-16/17 («Keep up the good work» cut off twice; «the better the result» kept on her fluffed take with «cut, cut» after it): the first
    pass can MISS speech and the aligner then slides the words it has onto the wrong take. Over the WHOLE part: every run of speech that no word covers
    (measured 2026-10-17: 2 runs in 36 min of raw) is re-transcribed together with the sentence before it as one short window (Whisper hears a «cut, cut»
    in a short window), aligned with WhisperX, and its words REPLACE the window's words (only when the window gains words); a «word» lying 10 dB under the
    speech threshold is removed. Soft: any failure leaves the transcript as it was."""
    try:
        import tempfile
        if not words:
            return words, []
        with tempfile.TemporaryDirectory() as td:
            f32, wj = Path(td) / "all.f32", Path(td) / "w.json"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", str(f32)], check=True)
            wj.write_text(json.dumps(words))
            r = subprocess.run([str(VENV / "bin/python"), "-c", COVER_PY, str(f32), str(wj), MODEL, lang], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
            out = json.loads(r.stdout.strip().splitlines()[-1])
        notes = []
        if out["silent"]:
            gone = {(w["start"], w["end"]) for w in out["silent"]}
            words = [w for w in words if (w["start"], w["end"]) not in gone]
            notes.append("removed words lying on silence: " + " ".join(w["w"] for w in out["silent"]))
        for fx in out["fixes"]:
            words = [w for w in words if not (fx["t0"] <= (w["start"] + w["end"]) / 2 <= fx["t1"])] + fx["new"]
            notes.append(f"re-heard {fx['t0']:.1f}-{fx['t1']:.1f} s: «{fx['old'][:80]}» -> «{' '.join(w['w'] for w in fx['new'])[:120]}»")
        words.sort(key=lambda w: w["start"])
        return words, notes
    except Exception as e:
        return words, [f"coverage re-listen skipped ({str(e)[:100]})"]


def main():
    args = sys.argv[1:]
    lang = os.environ.get("WHISPER_LANGUAGE", "en")
    force = "--force" in args
    args = [a for a in args if a != "--force"]
    if "--language" in args:
        i = args.index("--language"); lang = args[i + 1]; del args[i:i + 2]
    t0 = time.time()
    if args and args[0] == "--file":
        src, out = Path(args[1]).resolve(), Path(args[3]).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            fast(src, out, lang)
        except Exception as e:
            print(f"[transcribe-fast] ⚠ fast path failed ({str(e)[:300]}); WhisperX fallback", file=sys.stderr)
            subprocess.run([str(SH), "--file", str(src), "--out", str(out), "--language", lang], check=True)
        print(f"[transcribe-fast] {out} in {time.time() - t0:.0f} s", file=sys.stderr)
        return
    J = Path(args[0]).resolve()
    canon = J / "transcript/words.json"
    if canon.exists() and not force:
        print(f"[transcribe-fast] reusing {canon}", file=sys.stderr); return
    media = J / "raw" if (J / "raw").is_dir() else J
    clips = sorted((p for p in media.iterdir() if p.suffix.lower() in (".mp4", ".mov", ".mkv", ".m4v")), key=lambda p: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)])
    if not clips:
        raise SystemExit(f"no clips in {media}")
    canon.parent.mkdir(exist_ok=True)
    result = {"language": lang, "clips": []}
    try:
        for c in clips:
            tmp = canon.with_name(f"words.{c.stem}.tmp.json")
            fast(c, tmp, lang)
            got = json.load(open(tmp))["clips"]; tmp.unlink()
            for gc in got:
                gc["words"], tn = coverage_relisten(c, gc["words"], lang)
                for n in tn:
                    print(f"[transcribe-fast] {c.name}: {n}", file=sys.stderr)
            result["clips"] += got
        json.dump(result, open(canon, "w"), indent=2)
    except Exception as e:
        print(f"[transcribe-fast] ⚠ fast path failed ({str(e)[:300]}); WhisperX fallback (slow, same output)", file=sys.stderr)
        subprocess.run([str(SH), str(J), "--language", lang] + (["--force"] if force else []), check=True)
    print(f"[transcribe-fast] {canon} in {time.time() - t0:.0f} s", file=sys.stderr)


if __name__ == "__main__":
    main()
