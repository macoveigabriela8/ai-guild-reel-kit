#!/usr/bin/env python
"""asr_cli.py: the slice-ASR engine behind cut-audit.py and cut-proof.py, on every OS.

Both tools shell out to an `mlx_whisper`-shaped CLI and read its JSON back. mlx-whisper runs only
on Apple Silicon, so on Windows and Linux every slice-ASR check silently degraded to envelope
heuristics ("ASR unavailable (needs uvx + mlx-whisper on macOS)", measured on a Windows RTX 5070
box 2026-09-27): no content gate, no --say, no gap verification, and no cut-proof at all.

`argv()` is what a caller runs:
  - macOS: `uvx --from mlx-whisper mlx_whisper` (unchanged, the calibrated engine)
  - elsewhere: THIS file under the WhisperX venv's python (transcribe.sh builds it; CUDA when the
    venv was verified for it), running faster-whisper large-v3-turbo, the same weights mlx uses.

As a script it takes the mlx_whisper flags the callers pass (--model, --word-timestamps,
--condition-on-previous-text, --output-format json, --output-dir, one audio file) and writes
mlx_whisper's JSON shape, {"text", "segments": [{"start", "end", "text", "words": [{"word",
"start", "end", "probability"}]}]}, named by the input's basename up to its FIRST dot, exactly as
mlx_whisper names it (both callers rely on that).
"""
import json
import os
import shutil
import sys
from pathlib import Path

FW_MODEL = "large-v3-turbo"


def venv_python():
    # transcribe.sh's venv, by its own name (the client package renames both in one scrub)
    v = Path(os.environ.get("VIDEO_EDITOR_WHISPERX_VENV") or Path.home() / ".cache/video-editor/whisperx-venv")
    for p in (v / "Scripts" / "python.exe", v / "bin" / "python"):
        if p.exists():
            return str(p)
    return None


def argv():
    """The command prefix for one mlx_whisper-shaped call, or None when no engine exists here."""
    if sys.platform == "darwin":
        return ["uvx", "--from", "mlx-whisper", "mlx_whisper"]
    py = venv_python()
    return [py, str(Path(__file__).resolve())] if py else None


def serve_argv():
    """ONE long-lived ASR process for a whole cut-audit (macOS): the model loads once instead of once per
    slice. Each per-call launch spent ~3 of its ~4.4 s loading, and 50 slices were 3.7 min of a 4 min splice
    step (opus-vs-sonnet, 2026-10-04). Same weights, same decode flags, same JSON: words and times were
    identical on 12 cut-audit slices. None elsewhere: the per-call CLI stays the path there."""
    if sys.platform == "darwin" and shutil.which("uvx"):
        return ["uvx", "--from", "mlx-whisper", "python", str(Path(__file__).resolve()), "--serve"]
    return None


def serve():
    """stdin: one '<wav>\t<out.json>\t<model>[\t<language>]' line per slice; stdout: 'ok' or 'err <why>' per line. The
    JSON is mlx_whisper's own result, the shape its CLI writes. An empty or missing language = detected per slice."""
    import mlx_whisper
    proto, sys.stdout = sys.stdout, sys.stderr      # anything the decoder prints must stay off the protocol
    for line in sys.stdin:
        try:
            wav, out, model, *lang = line.rstrip("\n").split("\t")
            r = mlx_whisper.transcribe(wav, path_or_hf_repo=model, word_timestamps=True,
                                       condition_on_previous_text=False, verbose=None,
                                       language=(lang[0] if lang and lang[0] else None))
            Path(out).write_text(json.dumps(r), encoding="utf-8")
            proto.write("ok\n")
        except Exception as e:                       # one bad slice answers err; the caller falls back
            proto.write("err " + repr(e).replace("\n", " ") + "\n")
        proto.flush()


def job_language(words_json):
    """the language WhisperX transcribed the job in (words.json "language", e.g. "en"), or None (then the ASR detects it per slice).
    2026-10-29, jev-for-images: her English (Romanian accent) was auto-detected as Romanian in 22 of 784 slices, and Whisper then
    TRANSLATED the line: «Send the PDF to Claude and it will know what to build» came back «suntem o pdf în claude și-l știu ce să
    construi», a false re-hear blocker; with the job's language forced the same slice is heard word for word."""
    try:
        return json.loads(Path(words_json).read_text(encoding="utf-8")).get("language") or None
    except (OSError, ValueError, AttributeError):
        return None


def lang_args(lang):
    """the CLI flag that forces the decode language (mlx_whisper's own flag; main() below takes the same one)"""
    return ["--language", lang] if lang else []


def unavailable_reason():
    if sys.platform == "darwin":
        return "needs uvx + mlx-whisper"
    return "needs the WhisperX venv (run transcribe.sh once to build it)"


def main(args):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--model", default=FW_MODEL)            # an mlx repo id is mapped to the same weights
    ap.add_argument("--word-timestamps", default="True")
    ap.add_argument("--condition-on-previous-text", default="True")
    ap.add_argument("--output-format", default="json")
    ap.add_argument("--output-dir", default=".")
    ap.add_argument("--language", default=None)             # job_language(): forced, never guessed per slice (2026-10-29)
    a = ap.parse_args(args)
    from faster_whisper import WhisperModel
    device, ctype = "cpu", "int8"
    mode = Path(venv_python() or "").parents[1] / ".mode" if venv_python() else None
    if mode and mode.exists() and mode.read_text(encoding="utf-8").strip() == "cuda":
        device, ctype = "cuda", "float16"
    try:
        model = WhisperModel(FW_MODEL, device=device, compute_type=ctype)
    except Exception:                                        # a broken CUDA stack degrades, never blocks
        model = WhisperModel(FW_MODEL, device="cpu", compute_type="int8")
    segs, info = model.transcribe(a.audio, word_timestamps=a.word_timestamps == "True",
                                  condition_on_previous_text=a.condition_on_previous_text == "True",
                                  vad_filter=False, language=a.language)
    out = {"text": "", "segments": [], "language": getattr(info, "language", None)}
    for s in segs:
        out["segments"].append({
            "start": s.start, "end": s.end, "text": s.text,
            "words": [{"word": w.word, "start": w.start, "end": w.end, "probability": w.probability}
                      for w in (s.words or [])]})
    out["text"] = "".join(s["text"] for s in out["segments"])
    od = Path(a.output_dir)
    od.mkdir(parents=True, exist_ok=True)
    (od / (Path(a.audio).name.split(".")[0] + ".json")).write_text(json.dumps(out), encoding="utf-8")


if __name__ == "__main__":
    serve() if sys.argv[1:2] == ["--serve"] else main(sys.argv[1:])
