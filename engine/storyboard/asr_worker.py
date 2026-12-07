"""asr_worker.py: one Whisper process for the storyboard page (model loads ONCE, then ~1 s per note).
Run by storyboard.py as: uvx --from mlx-whisper python asr_worker.py   (same model as asr_chunks.py, local, free)
stdin : one JSON per line  {"wav": "/abs/16k-mono.wav", "prompt": "optional words", "lang": "en"}
stdout: one JSON per line  {"text": "..."}   (first line {"ready": true} once the model is loaded)"""
import json, sys, wave
import numpy as np, mlx_whisper

MODEL = "mlx-community/whisper-large-v3-turbo"


def load(path):
    w = wave.open(path)
    return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def hear(a, prompt=None, lang="en"):
    if len(a) < 16000 * 0.35:                      # shorter than a word: Whisper invents "Thank you." on these
        return ""
    r = mlx_whisper.transcribe(a, path_or_hf_repo=MODEL, condition_on_previous_text=False,
                               initial_prompt=prompt, language=lang or None, verbose=None)
    return " ".join(s["text"].strip() for s in r["segments"]).strip()


hear(np.zeros(16000, np.float32) + 1e-4)          # warm the model so the first real note is fast
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    try:
        job = json.loads(line)
        out = {"text": hear(load(job["wav"]), job.get("prompt"), job.get("lang", "en"))}
    except Exception as e:                         # never die: the page keeps working with typed notes
        out = {"text": "", "error": str(e)}
    print(json.dumps(out), flush=True)
