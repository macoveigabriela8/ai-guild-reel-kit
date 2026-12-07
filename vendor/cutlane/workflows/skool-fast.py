#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile", "pillow", "scipy"]
# ///
"""skool-fast.py — the 10-MINUTE Skool lane (edit-skool-video, built 2026-10-15 after three Opus optimisations still took an hour).

  uv run workflows/skool-fast.py --raw "<file>" [<job>] [--brief brief.md] [--model opus] [--no-sting] [--no-bed] [--from <stage>] [--detach]
  (the Finder Quick Action "Edit for Skool" runs exactly this on the right-clicked raw)

ONE file out: ~/Downloads/<lesson title>-SKOOL-1080p.mp4, a macOS notification when it is there, projects/<job>/review/REPORT.md (first line = BLOCKERS).

What was stripped, and why (the 2026-10-15 65-minute run, 32-min raw):
  - WhisperX on CPU (13 min)            -> transcribe-fast.py: Whisper on the GPU for the text, WhisperX's aligner for the edges (90 s). Same words.json.
  - three full 1080p re-encodes (render, overlays, cards+transitions: ~11 min) -> ONE encode: every segment encoded once, in parallel, straight from the
    raw, already trimmed for its transition; the cards and the locked whip transitions are tiny clips; the picture is CONCAT-COPIED, never re-encoded.
  - Auphonic after the render (1.8 min serial)  -> Auphonic runs BESIDE the picture encode (it only needs the spliced audio, ready seconds after the cut).
  - the read-back after the finish + a whole rebuild on a "cut, cut" hit (10 min)  -> the read-back runs on the spliced audio BEFORE Auphonic and the
    picture: a marker or a restart it hears is cut out of the EDL by TIME (not by a guessed index), re-spliced in seconds, read back once more.
  - the graphics spec call, the overlay composite, the mask, the repair rounds -> gone. Chapter cards + hook snap-zoom + bed + sting only
    (her bug 1 of 2026-10-15: icons placed over what she draws on screen; her rule: no graphics unless asked).
  - delivery at 3.7 Mbit/s (blurry text)  -> 12 Mbit/s, one encode from the raw.

Stages (each stamps review/stamps/fast-<name>.json; a re-run resumes; --from <stage> forces from there):
  preflight intake transcribe hear cut splice readback rehear voice+picture assemble deliver
  hear   = her TWO-TRANSCRIPTS rule, before the cut (2026-10-24): `workflows/two-transcripts.py --apply` checks words.json against an
           independent hearing of the raw and re-aligns every disagreeing span at the source (a restart WhisperX smeared, a collapsed repeat)
  rehear = the same rule after the cut: `workflows/segment-hear.py` re-hears every KEPT segment; a take or a false start left in, or a line
           said twice across a joint, is a BLOCKER and the run STOPS here: nothing is rendered, nothing reaches Downloads, Loom or Skool
"""
import argparse, difflib, hashlib, importlib.util, json, math, os, re, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, run, duration, stamp, Log, norm_word, BED_UNDER_LU, SKOOL_MUSIC  # noqa: E402
import skool_common as SC  # noqa: E402
import skool_heal as SH  # noqa: E402   (E98: a stop is repaired by the lane itself, workflows/skool_heal.py + STOPS.md)
import playback as PB  # noqa: E402   (C2: demo samples she plays, transcript/samples.json)


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "workflows" / f"{name}.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


SE = _load("skool-edit")          # preflight, intake, splice, voice (Auphonic), LoadSampler, Timer
SS = _load("skool-steps")        # the plan / recap cards (her 2026-10-16: steps shown synced with what she says)
SP = _load("skool-parts")        # E102: the part cards of a lesson that walks through named parts (a selected doc + her kept speech), decided by the lane itself
SF = _load("skool-finish")        # card_frame / title_sprite / whip / load_sfx / put, the locked constants

JOB_NOW = [None]
STAGE_NOW = [None]                                                   # the stage in plain words, for the heartbeat and the stop dialog
PLAIN_STAGE = {"preflight": "checking the Mac", "intake": "copying the video", "transcribe": "listening to the speech", "hear": "listening a second time (two transcripts)",
               "cut": "deciding the cut (Claude)", "splice": "joining the cut", "readback": "checking the cut by ear", "rehear": "re-hearing every kept segment", "voice": "cleaning the voice", "voiceclock": "laying the voice",
               "picture": "rendering the picture", "mask": "hiding private numbers", "assemble": "mixing and finishing", "publish": "uploading to Loom and Skool"}


def write_status(job, text):
    """her 2026-10-16 («intrusive notifications»): progress is a FILE she can open or ask Claude about («status?»), not a stream of banners:
    projects/<job>/STATUS.txt and /tmp/skool-status.txt (the latest job)"""
    try:
        _status_page(job, text)
    except Exception:
        pass
    try:
        line = time.strftime("%H:%M:%S") + "  " + text
        for f in (ROOT / "projects" / str(job) / "STATUS.txt", Path("/tmp/skool-status.txt")):
            f.parent.mkdir(parents=True, exist_ok=True)
            old = f.read_text().splitlines() if f.exists() and f.name == "STATUS.txt" else []
            f.write_text("\n".join((old + [line])[-40:]) + "\n")
    except Exception:
        pass


STATUS_T0 = [time.time()]
LOOM_FINISHING = [False]     # the background Loom pass (thumbnail, speed, transcript) was started: it, not this run, says DONE
STATUS_STEPS = ["checking the Mac", "reading your recording", "listening to what you said", "deciding the cut", "cutting the audio", "checking the cut", "polishing the voice", "rendering the picture", "mixing and finishing", "uploading to Loom and Skool"]


def _status_page(job, text):
    """ONE self-refreshing page, file:///tmp/skool-status.html: the stage list with ticks, the minutes so far, a red box when it stopped. Never opens by itself."""
    import html as _h
    cur = STAGE_NOW[0]
    done = set(globals().setdefault("_STATUS_DONE", set()))
    if cur and cur in STATUS_STEPS:
        for st in STATUS_STEPS[:STATUS_STEPS.index(cur)]:
            done.add(st)
        globals()["_STATUS_DONE"] = done
    stopped = text.startswith("STOPPED"); finished = text.startswith("DONE")
    rows = "".join(f'<li class="{"ok" if (finished or st in done) else "now" if st == cur and not stopped else ""}">{"✓" if (finished or st in done) else "●" if st == cur and not stopped else "○"} {_h.escape(st)}</li>' for st in STATUS_STEPS)
    head = "Stopped" if stopped else "Done" if finished else "Working"
    col = "#c0392b" if stopped else "#1e8e3e" if finished else "#6F00FF"
    page = (f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="5"><title>Edit for Skool: {head}</title>'
            f'<style>body{{font:18px -apple-system,Inter,sans-serif;margin:40px;color:#1D1D1F;background:#F5F5F7}}h1{{color:{col};margin:0 0 6px}}li{{list-style:none;padding:4px 0;color:#86868B}}li.ok{{color:#1D1D1F}}li.now{{color:{col};font-weight:700}}small{{color:#86868B}}</style>'
            f'<h1>{head}: {_h.escape(str(job))}</h1><p>{_h.escape(text)}</p><ul>{rows}</ul>'
            f'<small>{(time.time() - STATUS_T0[0]) / 60:.0f} min so far · updated {time.strftime("%H:%M:%S")} · this page refreshes by itself</small>')
    Path("/tmp/skool-status.html").write_text(page)


def heartbeat():
    """every 2 min the stage goes into the status file; NO banner (her 2026-10-16: intrusive)"""
    t0 = time.time()
    while True:
        time.sleep(120)
        if STAGE_NOW[0]:
            write_status(JOB_NOW[0], f"working: {STAGE_NOW[0]} ({(time.time() - t0) / 60:.0f} min so far)")


NOTE_START = (("notes", "to", "editor"), ("note", "to", "editor"), ("notes", "to", "the", "editor"), ("note", "to", "the", "editor"),
              ("notes", "for", "the", "editor"), ("note", "for", "the", "editor"), ("notes", "for", "editor"), ("note", "for", "editor"))
NOTE_END = (("end", "of", "note"), ("end", "of", "notes"), ("end", "of", "the", "note"), ("back", "to", "the", "lesson"))


def editor_notes(J, log):
    """her 2026-10-16: she says «notes to editor» on camera and talks to the editor; the note runs to «end of notes» / «back to the lesson» or
    a pause of 1.5 s after at least 3 words. Each note is CUT OUT of the video, saved to review/editor-notes.{json,md}, handed to the editorial
    call as a brief, and a lesson name in it («the lesson is called X», «update the lesson X», «lesson X already exists») names the Skool page."""
    wj = json.load(open(J / "transcript/words.json")); clips = wj.get("clips") or [wj]
    notes = []
    for c in clips:
        ws = [w for w in c["words"] if norm_word(w["w"])]
        toks = [norm_word(w["w"]) for w in ws]
        i = 0
        while i < len(ws):
            hit = next((n for n in NOTE_START if tuple(toks[i:i + len(n)]) == n), None)
            if not hit:
                i += 1; continue
            j = i + len(hit); body = []
            while j < len(ws):
                end = next((e for e in NOTE_END if tuple(toks[j:j + len(e)]) == e), None)
                if end:
                    j += len(end); break
                gap = float(ws[j]["start"]) - float(ws[j - 1]["end"])
                finished = bool(re.search(r"[.?!]$", str(ws[j - 1]["w"]).strip()))
                if len(body) >= 3 and ((gap >= 1.5 and finished) or gap >= 8.0 or float(ws[j]["end"]) - float(ws[i]["start"]) > 120):
                    break                                                   # a pause ends a note only after a finished sentence («And if possible,» + a 4 s pause is NOT its end)
                body.append(ws[j]); j += 1
            t0 = max(0.0, float(ws[i]["start"]) - 0.25); t1 = float(ws[j - 1]["end"]) + 0.30
            notes.append({"clip": c.get("clip") or c.get("file") or "", "t0": round(t0, 3), "t1": round(t1, 3), "text": " ".join(w["w"] for w in body)})
            i = j
    lesson = None
    for n in notes:
        m = re.search(r"\b(?:lesson|page)(?:'s name| name| is called| is named| called| named| is)?\s*[:,.]?\s+(.+)", n["text"], re.I)
        if m:
            name = re.split(r"\b(?:already|exists|is already|update|it is|so |which |and |,|\.)", m.group(1), 1, flags=re.I)[0].strip(" .,'\"")
            if 2 <= len(name) <= 60:
                lesson = name
    doc = {"notes": notes, "lesson": lesson}
    (J / "review").mkdir(exist_ok=True)
    (J / "review/editor-notes.json").write_text(json.dumps(doc, indent=1))
    md = ["# Notes to the editor (spoken, cut out of the video)", ""] + [f"- raw {n['t0']:.1f}-{n['t1']:.1f} s: {n['text']}" for n in notes] + ([f"", f"Lesson named in a note: {lesson}"] if lesson else [])
    (J / "review/editor-notes.md").write_text("\n".join(md) + "\n")
    log(f"notes to editor: {len(notes)}" + (f", lesson «{lesson}»" if lesson else ""))
    return doc


def drop_note_spans(J, log):
    """remove every spoken note from transcript/cuts.json (the segment is split around it); clips are matched by file name"""
    f = J / "review/editor-notes.json"
    if not f.exists():
        return 0
    spans = json.load(open(f)).get("notes", [])
    if not spans:
        return 0
    cd = json.load(open(J / "transcript/cuts.json")); out = []; n = 0
    for s in cd["segments"]:
        parts = [s]
        for sp in spans:
            if sp["clip"] and Path(sp["clip"]).name != Path(s["clip"]).name:
                continue
            nxt = []
            for q in parts:
                a, b = float(q["start"]), float(q["end"])
                if sp["t1"] <= a or sp["t0"] >= b:
                    nxt.append(q); continue
                n += 1
                if sp["t0"] - a >= 0.5:
                    l = dict(q); l["end"] = round(sp["t0"], 3); l["lock_end"] = True; nxt.append(l)
                if b - sp["t1"] >= 0.5:
                    r = dict(q); r["start"] = round(sp["t1"], 3); r["lock_start"] = True; r.pop("title", None); nxt.append(r)
            parts = nxt
        out += parts
    if n:
        cd["segments"] = out; json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
        log(f"notes to editor: {n} span(s) cut out of the video")
    return n


def note_lesson(J, log):
    """the Skool lesson named in her spoken note to the editor, else «auto» (the opening sentence)"""
    try:
        ln = json.load(open(J / "review/editor-notes.json")).get("lesson")
        if ln:
            log(f"publish: Skool lesson «{ln}» (named in her note to the editor)"); return ln
    except Exception:
        pass
    return "auto"


STAGES = ["preflight", "intake", "transcribe", "hear", "notes", "cut", "splice", "readback", "rehear", "voice", "voiceclock", "picture", "mask", "assemble", "deliver"]
FPS, W, H, SR = 25, 1920, 1080, 48000
NB, NF, WHIP, BLACK = SF.NB, SF.NF, SF.WHIP, SF.BLACK
TITLE_AT = 0.40
PAD = "tpad=stop_mode=clone:stop_duration=2"      # a segment that reaches the end of a raw holds its last frame instead of coming out short (-frames:v cuts it to the planned length)
XF = 0.015                        # the splice joint crossfade (s)
ENC = ["-c:v", "h264_videotoolbox", "-b:v", "12M", "-maxrate", "16M", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
       "-color_trc", "bt709", "-r", str(FPS), "-video_track_timescale", "90000", "-profile:v", "high"]
DOWNLOADS = Path(os.environ.get("VE_EXPORT_DIR", str(Path.home() / "Downloads")))
MAX_FIXES = 3
BED_TRACK = SF.BED_TRACK.replace("@auto", "@0")   # feeling-happy: the auto search's own pick, fixed (see voice_on_clock)


def unstick_loop():
    """every second: SIGCONT any STOPPED process in this run's own tree. On this Mac something stops children of a run that was launched from a Claude Code
    session (ffmpeg, uv, curl: within seconds of their start, in bursts; 2026-10-15 pass 4 sat 10 min on three stopped encodes). A Finder / Terminal launch
    never showed it, but the cure is free."""
    import signal
    from skool_common import _tree
    while True:
        try:
            for pid, st in _tree(os.getpid()):
                if st.startswith("T") and pid != os.getpid():
                    os.kill(pid, signal.SIGCONT)
        except Exception:
            pass
        time.sleep(1)


HOOK_SOUND = "/System/Library/Sounds/Hero.aiff"      # the Claude Code Stop-hook sound: her 2026-10-16 «notifications do not mean anything to me»: it plays ONLY when the run is finished or needs her


def notify(title, text, window=None, sound=False):
    """A silent banner (macOS hides osascript banners whenever Script Editor's notifications are off or a Focus is on, her 2026-10-16: 'I see no notifications
    at all'; so the status page and file are the real progress). `sound=True` plays the hook sound and is passed ONLY for: finished, stopped, needs her.
    Every other banner (started, progress) is silent: a sound has to mean «look now»."""
    text = text.replace('"', "'").replace("\\", "/")
    title = title.replace('"', "'")
    try:
        subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title}"'], capture_output=True, timeout=10)
    except Exception:
        pass
    if sound:
        try:
            subprocess.Popen(["afplay", HOOK_SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            pass
    if window:
        try:
            subprocess.Popen(["osascript", "-e", f'display dialog "{text}" with title "{title}" buttons {{"OK"}} default button "OK" giving up after 30'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except Exception:
            pass


def slug(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:60] or "skool-video"


# ------------------------------------------------------------------ audio splice (lossless, the 15 ms equal-power joints), grouped so it stays linear
def splice_audio(J, cuts, out):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    ins, idx, parts, trk = [], {}, [], {}
    n = len(cuts)
    for i, s in enumerate(cuts):
        p = str((J / "raw" / s["clip"]).resolve())
        if p not in idx:
            idx[p] = len(idx); ins += ["-i", p]; trk[p] = SE.voice_track(J, p)   # the measured voice track (voice_chain.py), never ffmpeg's first one
        a, b = float(s["start"]), float(s["end"])
        ext = XF if i < n - 1 else 0.0
        edge = (",afade=t=in:st=0:d=0.005" if i == 0 else "") + (f",afade=t=out:st={max(0.0, b - a - 0.005):.6f}:d=0.005" if i == n - 1 else "")
        parts.append(f"[{idx[p]}:a:{trk[p].track}]{trk[p].pre(a, b + ext)}atrim={a}:{b + ext},asetpts=PTS-STARTPTS,aresample=48000:ochl=stereo{edge}[a{i}]")
    GROUP = 16
    groups = [list(range(g, min(g + GROUP, n))) for g in range(0, n, GROUP)]
    tmp = J / "build/aud"; tmp.mkdir(parents=True, exist_ok=True)

    def chain(gi):
        g, idxs = gi
        c = f"a{idxs[0]}"
        keep = [parts[i] for i in idxs]
        for i in idxs[1:]:
            nx = f"ax{i}"; keep.append(f"[{c}][a{i}]acrossfade=d={XF}:c1=qsin:c2=qsin[{nx}]"); c = nx
        keep.append(f"[{c}]anull[ac]")
        dst = tmp / f"g{g:03d}.wav"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", ";".join(keep), "-map", "[ac]", "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(dst))
        return dst
    with ThreadPoolExecutor(3) as ex:
        gfiles = list(ex.map(chain, enumerate(groups)))
    if len(gfiles) == 1:
        shutil.move(gfiles[0], out); return
    fins = sum([["-i", str(g)] for g in gfiles], [])
    c, fc = "0:a", []
    for k in range(1, len(gfiles)):
        nx = f"g{k}"; fc.append(f"[{c}][{k}:a]acrossfade=d={XF}:c1=qsin:c2=qsin[{nx}]"); c = nx
    run("ffmpeg", "-nostdin", "-v", "error", "-y", *fins, "-filter_complex", ";".join(fc) + f";[{c}]anull[o]", "-map", "[o]", "-c:a", "pcm_s24le", out)


def _voice_sources(J):
    """every voice Auphonic already processed for THESE raws: this job's, and any other job whose raw/ holds the same files (same names and sizes),
    each with the EDL it was spliced from (audio/voice-auphonic.edl.json). -> [(wav, segments, offsets)]"""
    out = []
    mine = {p.name: p.stat().st_size for p in (J / "raw").iterdir() if p.is_file()}
    for jd in [J] + [d for d in (J.parent).iterdir() if d.is_dir() and d != J]:
        edl, wav = jd / "audio/voice-auphonic.edl.json", jd / "audio/voice-auphonic.wav"
        if not (edl.exists() and wav.exists()):
            continue
        try:
            if jd != J and not all((jd / "raw" / n).exists() and (jd / "raw" / n).stat().st_size == z for n, z in mine.items()):
                continue
            segs = json.load(open(edl))["segments"]
        except Exception:
            continue
        offs, o = [], 0.0
        for g in segs:
            offs.append(o); o += float(g["end"]) - float(g["start"])
        out.append((wav, segs, offs))
    return out


FILLER = {"we", "are", "is", "am", "i", "im", "i'm", "you", "it", "its", "it's", "the", "a", "an", "to", "going", "gonna", "and", "so", "this", "that", "will", "can",
          "do", "be", "of", "in", "on", "for", "now", "let's", "lets", "here", "there", "what", "with", "our", "your", "my", "just", "then", "if", "or", "have", "has"}


def kept_word_sounds(ED, e, lvl, words_in, t0, t1):
    """True when a transcript word inside [t0, t1] carries its own sound (>= 60 ms near speech level inside the word's own times): a quiet last word is
    speech, never digital silence (2026-10-27, ai-lipsync-test: «…a clip.» trailed off, its vowel ran 115 ms over the 120 ms no_speech run, the voice
    plan muted it and the final had a 0.63 s hole). A word stretched over a long silence (> 1 s) proves nothing and does not count."""
    for w in words_in:
        a, b = max(t0, float(w["start"])), min(t1, float(w["end"]))
        if b - a > 0.05 and float(w["end"]) - float(w["start"]) <= 1.0 and not ED.no_speech(e, lvl, a, b, run_ms=60):
            return True
    return False


def reuse_plan(J, cuts, log=None):
    """her Auphonic credits are billed per hour of audio (2026-10-17: pacing re-runs emptied them, then an Auphonic job timed out): the new cut's voice is
    rebuilt from voices Auphonic ALREADY processed (_voice_sources). Every stretch of every new segment (+ its 15 ms joint tail) comes from a source that
    covers it; a stretch no source covers is digital silence when the raw holds no speech there (a tail, a lead-in); a stretch with speech no source has
    -> None (Auphonic runs). -> per segment a list of pieces (src_index | None for silence, t0, t1) on the source's clock"""
    srcs = _voice_sources(J)
    if not srcs:
        return None
    ED = _load("skool-edges"); cache = {}
    try:
        WJ = {c["clip"]: c["words"] for c in json.load(open(J / "transcript/words.json"))["clips"]}
    except Exception:
        WJ = {}
    plan, n, need, silent = [], len(cuts), [], []
    for i, sg in enumerate(cuts):
        silent.append([])
        a, b = float(sg["start"]), float(sg["end"]) + (XF if i < n - 1 else 0.0)
        cov = []                                                     # (raw_lo, raw_hi, src, src_clock_lo)
        for si, (wav, segs, offs) in enumerate(srcs):
            for k, g in enumerate(segs):
                if g["clip"] != sg["clip"]:
                    continue
                lo, hi = max(a, float(g["start"])), min(b, float(g["end"]))
                # a stretch an earlier REUSE filled with silence is not processed voice (2026-10-24, E88: the job's own rebuilt voice was the source, and
                # copied its own wrong silence back): the source covers only what Auphonic really processed
                parts, c0 = [], lo
                for x0, x1 in sorted((float(x), float(y)) for x, y in g.get("silent", [])):
                    if x1 > c0 and x0 < hi:
                        if x0 > c0:
                            parts.append((c0, x0))
                        c0 = max(c0, x1)
                if hi > c0:
                    parts.append((c0, hi))
                for p0, p1 in parts:
                    if p1 - p0 > 0.001:
                        cov.append((p0, p1, si, offs[k] + p0 - float(g["start"])))
        pieces, t = [], a
        while t < b - 0.0005:
            best = max((c for c in cov if c[0] <= t + 0.0005 and c[1] > t + 0.0005), key=lambda c: c[1], default=None)
            if best:
                lo, hi, si, clk = best
                pieces.append((si, clk + (t - lo), clk + (hi - lo))); t = hi; continue
            nxt = min((c[0] for c in cov if c[0] > t + 0.0005), default=b)
            e = ED.envelope(J, sg["clip"], cache); lvl = float(ED.np.percentile(e, 95))
            words_in = [w for w in WJ.get(sg["clip"], []) if w.get("start") is not None and w["end"] > t + 0.02 and w["start"] < nxt - 0.02]
            # silence, or a SHORT wordless sound at the segment's edge (a breath, a click: <= 0.6 s). Never a longer one on words.json's say-so: WhisperX
            # times no words where it cannot align digits («53% cheaper. This is the economy.», 2026-10-24: 5.4 s of her speech became digital silence)
            if (ED.no_speech(e, lvl, t, nxt) or (not words_in and nxt - t <= 0.6 and (t <= a + 0.001 or nxt >= b - 0.001))) \
                    and not kept_word_sounds(ED, e, lvl, words_in, t, nxt):
                pieces.append((None, 0.0, nxt - t)); silent[i].append([round(t, 3), round(nxt, 3)])
            elif nxt - t <= 30.0:
                need.append((sg["clip"], t, nxt)); pieces.append(("need", len(need) - 1, nxt - t))      # a few words no processed voice has: a tiny Auphonic job
            else:
                if log:
                    log(f"voice reuse: {sg['clip']} {t:.2f}-{nxt:.2f} s holds speech no processed voice has: Auphonic runs on the whole cut")
                return None
            t = nxt
        plan.append(pieces)
    if not need_small_enough(need, sum(float(g["end"]) - float(g["start"]) for g in cuts)):
        if log:
            log(f"voice reuse: {len(need)} stretches of new speech ({sum(b_ - a_ for _, a_, b_ in need):.0f} s): too much for one small job, Auphonic runs on the whole cut")
        return None
    return {"plan": plan, "need": need, "silent": silent}


NEED_PAD, NEED_GAP = 0.4, 1.0                                        # a stretch is sent with 0.4 s of its own raw around it and 1 s of silence after it


def need_small_enough(need, cut_s):
    """2026-10-24: «12 stretches of new speech: Auphonic runs on the whole cut» spent ~0.45 h of credits for 12 short stretches (the old cap was 12 stretches / 20 s).
    ONE small job (every stretch concatenated, then sliced back) is billed by what it holds: it stays worth it while it is under a third of the cut's length;
    only a stretch over 30 s or a job past 90 s / 60 stretches (the leveller then has no context to speak of either way) falls back to the whole cut"""
    if not need:
        return True
    held = sum(b_ - a_ + 2 * NEED_PAD + NEED_GAP for _, a_, b_ in need)
    return len(need) <= 60 and max(b_ - a_ for _, a_, b_ in need) <= 30.0 and held <= min(90.0 + 4 * len(need), cut_s / 3.0)


def concat_need(J, need, pre_n):
    """every new stretch (with its own raw around it) + 1 s of silence into ONE wav -> where each stretch starts inside it (the slice-back offsets)"""
    ins, fc, labs, need_at, t = [], [], [], [], 0.0
    trk = {c: SE.voice_track(J, str((J / "raw" / c).resolve())) for c in {c for c, _, _ in need}}   # once per raw (reviewer finding 5)
    for k, (clip, a_, b_) in enumerate(need):
        ins += ["-i", str((J / "raw" / clip).resolve())]
        fc.append(f"[{k}:a:{trk[clip].track}]{trk[clip].pre(max(0.0, a_ - NEED_PAD), b_ + NEED_PAD)}atrim={max(0.0, a_ - NEED_PAD):.6f}:{b_ + NEED_PAD:.6f},asetpts=PTS-STARTPTS,aresample=48000:ochl=stereo[n{k}]")
        fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{NEED_GAP}[g{k}]")
        lead = min(NEED_PAD, a_)
        need_at.append(t + lead); t += lead + (b_ - a_) + NEED_PAD + NEED_GAP
        labs += [f"[n{k}]", f"[g{k}]"]
    fc.append("".join(labs) + f"concat=n={len(labs)}:v=0:a=1[o]")
    run("ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", ";".join(fc), "-map", "[o]", "-c:a", "pcm_s24le", str(pre_n))
    return need_at


def reuse_auphonic(J, cuts, log):
    rp = reuse_plan(J, cuts, log)
    if rp is None:
        return False
    plan, need = rp["plan"], rp["need"]
    srcs = _voice_sources(J)
    tmp = J / "build/reuse"; shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
    copies = []
    for si, (wav, _, _) in enumerate(srcs):                          # the job's own voice is overwritten below: read from copies
        c = tmp / f"src{si}.wav"; shutil.copyfile(wav, c); copies.append(c)
    need_at = []
    if need:                                                         # the few new words: ONE tiny Auphonic job (each stretch with 0.4 s of its own raw around it, 1 s of silence between)
        pre_n, out_n = tmp / "need-pre.wav", tmp / "need-auphonic.wav"
        need_at = concat_need(J, need, pre_n)
        why = ""
        for attempt in (1, 2):
            try:
                r = subprocess.run(["uv", "run", "--with", "numpy", "--with", "scipy", "--with", "soundfile", "python", str(SE.VSCR / "auphonic.py"), str(pre_n), str(out_n)],
                                   capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600, cwd=ROOT)
                ok = r.returncode == 0 and out_n.exists(); why = (r.stderr or r.stdout)[-200:]
            except subprocess.TimeoutExpired:
                ok, why = False, "timed out"
            if ok or "credit" in why.lower():
                break
        if not ok:                                                   # 2026-10-17: the silent fallback to the WHOLE cut spent her last 0.22 h of credits: never again
            raise RuntimeError(f"Auphonic could not process the {len(need)} new stretch(es) of speech ({why.strip()[-140:]}); the whole voice is NOT re-sent "
                               "automatically (it would cost ~0.2 h per 13 min)")
        copies.append(out_n); NEED_SRC = len(copies) - 1
        log(f"voice reuse: {len(need)} new stretch(es) ({sum(b_ - a_ for _, a_, b_ in need):.1f} s) processed by Auphonic on their own")
        plan = [[(NEED_SRC, need_at[k], need_at[k] + d) if si == "need" else (si, k, d) for si, k, d in p] for p in plan]

    def seg_wav(i):
        ins, fc, labs = [], [], []
        for k, (si, t0, t1) in enumerate(plan[i]):
            if si is None:
                fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{t1:.6f}[p{k}]")
            else:
                ins += ["-i", str(copies[si])]
                fc.append(f"[{len(ins) // 2 - 1}:a]atrim={t0:.6f}:{t1:.6f},asetpts=PTS-STARTPTS,aresample=48000:ochl=stereo[p{k}]")
            labs.append(f"[p{k}]")
        fc.append("".join(labs) + f"concat=n={len(labs)}:v=0:a=1[o]")
        out = tmp / f"s{i:04d}.wav"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", ";".join(fc), "-map", "[o]", "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(out))
        return out
    with ThreadPoolExecutor(6) as ex:
        files = list(ex.map(seg_wav, range(len(cuts))))
    n = len(cuts)                                                    # the segment wavs already hold their joint tail: splice them like raw segments
    fake = [{"clip": os.path.relpath(f, J / "raw"), "start": 0.0, "end": float(cuts[i]["end"]) - float(cuts[i]["start"])} for i, f in enumerate(files)]
    splice_audio(J, fake, J / "audio/voice-auphonic.wav")
    lost = silenced_speech(J / "audio/voice-pre.wav", J / "audio/voice-auphonic.wav")
    if lost:
        raise RuntimeError("voice reuse silenced her speech at " + ", ".join(f"{x:.1f}-{y:.1f} s" for x, y in lost[:5]) + " of the cut (loud in the spliced raw, "
                           "digital silence in the rebuilt voice): a bug in the reuse, not in the recording")
    json.dump({"segments": [dict(c, silent=rp["silent"][i]) if rp["silent"][i] else c for i, c in enumerate(cuts)]},
              open(J / "audio/voice-auphonic.edl.json", "w"), indent=1)      # the filled stretches, so a later reuse never takes them for voice
    sil = sum(t1 for p in plan for si, _, t1 in p if si is None)                  # (silence pieces carry their length as t1)
    log(f"voice: rebuilt from Auphonic's earlier output for all {n} segments ({len(srcs)} source(s), {sil:.1f} s of silent edges filled; no credits)")
    return True


from voice_guard import silenced_speech  # noqa: E402  (shared with the YouTube body runner, 2026-10-24)

def spans(cuts):
    """cut-clock span of every segment. Every segment is trimmed XF longer and the joint crossfades XF, so the audio is EXACTLY the sum of the segment
    lengths (as is the picture): no "- XF per joint" (that assumption drifted 2.3 s by segment 150 and made the marker fix cut the wrong take, 2026-10-15;
    the same drift was behind skool-edit.py's "auto-fix deletes the wrong segment")."""
    t, out = 0.0, []
    for s in cuts:
        d = float(s["end"]) - float(s["start"]); out.append((t, t + d)); t += d
    return out


# ------------------------------------------------------------------ the read-back on the SPLICED audio (before Auphonic, before the picture)
TAKE_STOP = 1.0     # s without a heard word that ends a take. Measured 2026-11-18 on 6 jobs / 103 min of her raw: inside 341 kept segments the pause
                    # after the first word never passes 0.5 s; between an abandoned take and its retake it is 1.0 s or more in 3 of 4 (median 1.7 s)


def stop_between(rw, t0, t1):
    """True when the raw, as the fast ASR heard it, holds a stop longer than TAKE_STOP between t0 and t1: what was said before the stop is a
    take she abandoned, not part of the sentence on the other side. 2026-11-18, «…10 different GitHub repos, this repos. | 2.5 s | This repos kind
    of contain…»: the read-back did not hear the kept segment's opening, the fast ASR heard the abandoned «This» (23.63-24.29) and the real
    take's «repos kind of» (26.76-) as ONE sentence, and the start fix moved the segment start from 26.40 back to 23.51, onto the false start
    (STUMBLE blocker). Measured on the chain t0 -> every heard word between -> t1, so a two-word abandoned take is seen as well as a one-word one."""
    inside = sorted(((float(x["start"]), float(x["end"])) for x in rw if t0 - 0.01 <= float(x["start"]) and float(x["end"]) <= t1 + 0.01))
    at = t0
    for a, b in inside:
        if a - at > TAKE_STOP:
            return True
        at = max(at, b)
    return t1 - at > TAKE_STOP


def raw_words(J, clip, t0, t1):
    """the fast ASR's words of the RAW between t0 and t1, on the raw's clock ([] when the slice is empty). Its times come from the audio, not from
    WhisperX's letter alignment, so they hold where words.json cannot time a word («53%», «7k», «5.5»: 2026-10-23)"""
    t0 = max(0.0, t0)
    if t1 - t0 < 0.3:
        return []
    B = J / "build"; B.mkdir(exist_ok=True)
    wav = B / "edge-slice.wav"; out = J / "review/edge-slice.json"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", J / "raw" / clip, "-vn", "-ac", "1", "-ar", "16000", wav)
    run(sys.executable, ROOT / "workflows/transcribe-fast.py", "--file", wav, "--out", out)
    return [dict(w, start=t0 + float(w["start"]), end=t0 + float(w["end"])) for w in json.load(open(out))["clips"][0]["words"]]


def last_take_start(J, clip, t0, t1, tri):
    """read the RAW between t0 and t1 with the fast ASR and return the raw start of the LAST occurrence of the 4-gram `tri` (None = not heard)"""
    B = J / "build"; B.mkdir(exist_ok=True)
    wav = B / "restart-slice.wav"; out = J / "review/restart-slice.json"
    t0 = max(0.0, t0)
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", J / "raw" / clip, "-vn", "-ac", "1", "-ar", "16000", wav)
    run(sys.executable, ROOT / "workflows/transcribe-fast.py", "--file", wav, "--out", out)
    ws = json.load(open(out))["clips"][0]["words"]
    seq = [(norm_word(w["w"]), float(w["start"])) for w in ws if norm_word(w["w"])]
    hit = None
    for i in range(len(seq) - 3):
        if tuple(x[0] for x in seq[i:i + 4]) == tuple(tri):
            hit = seq[i][1]
    return None if hit is None else round(t0 + hit, 3)


def readback(J, log, fixed_before):
    """fast ASR of audio/voice-pre.wav -> review/readback.json; returns (problems, fixes) where fixes are EDL changes applied by TIME:
    - her marker "cut, cut" audible -> the take holding it is cut out (segment split around the marker, parts kept if they still hold words)
    - a 4-word phrase said twice within 6 s (a restart the aligner hid) -> the first run is cut out
    Any fix re-runs splice (edges measured again) and the read-back once more; after that a leftover is a named blocker."""
    out = J / "review/readback.json"
    run(sys.executable, ROOT / "workflows/transcribe-fast.py", "--file", J / "audio/voice-pre.wav", "--out", out)
    words = json.load(open(out))["clips"][0]["words"]
    cd = json.load(open(J / "transcript/cuts.json")); cuts = cd["segments"]
    W = {c["clip"]: c["words"] for c in json.load(open(J / "transcript/words.json"))["clips"]}
    sp = spans(cuts)
    tr = json.load(open(J / f"outputs/{J.name}.transcript.json"))["words"]
    ew = [w for w in tr if w.get("type", "word") == "word"]
    problems, fixes, points = [], [], []

    def raw_time_from_raw(clip, r):
        for k, s in enumerate(cuts):
            if s["clip"] == clip and float(s["start"]) - 0.05 <= r <= float(s["end"]) + 0.05:
                return k, r
        return None, None

    def raw_time(t):
        for k, (a, b) in enumerate(sp):
            if a - 0.02 <= t < b + 0.02:
                return k, float(cuts[k]["start"]) + (t - a)
        return None, None

    def with_words(part):
        inside = [w for w in W[part["clip"]] if part["start"] <= (w["start"] + w["end"]) / 2 <= part["end"]]
        if part["end"] - part["start"] >= 0.5 and inside:
            part["transcript"] = " ".join(w["w"] for w in inside); return [part]
        return []

    TERM = (".", "?", "!")
    FILL = {"okay", "ok", "so", "um", "uh", "yeah", "right", "alright", "well", "oh", "hmm"}      # real fillers only: «and then I» is a clause, kept for the stumble retake

    def snap_before(clip, r):
        """a read-back time mapped onto the raw is the fast ASR's clock; the EDL is cut on words.json's. The cut lands just BEFORE the words.json word the
        read-back's word is (a 0.3 s disagreement on «I» left that «I» inside the kept part, 2026-10-15 segment 142)."""
        w = next((w for w in W[clip] if (w["start"] + w["end"]) / 2 >= r - 0.35 and w["start"] <= r + 0.5), None)
        return min(r, w["start"] - 0.03) if w else r

    def tidy_tail(left, mode, k):
        """the kept part BEFORE an abandoned run: a dangling clause start after its last whole sentence («...which is correct. It says,» | I will go to...) goes with the
        run she abandoned (a marker: whatever she said since the last sentence end, up to 8 words; a restart: a <= 4-word fragment that ends on a comma, is filler/conjunction
        only, or is one short word). A fragment that IS the whole part, or carries a real clause, stays (the retake of a stumble needs its subject: «and then I | go to the»)."""
        ws = W[left["clip"]]
        inside = [w for w in ws if left["start"] <= (w["start"] + w["end"]) / 2 <= left["end"]]
        if not inside or inside[-1]["w"].rstrip().endswith(TERM):
            return
        last_term = next((i for i in range(len(inside) - 1, -1, -1) if inside[i]["w"].rstrip().endswith(TERM)), None)
        if last_term is None:
            return
        frag = inside[last_term + 1:]
        core = list(frag)
        while core and len(norm_word(core[-1]["w"])) <= 2 and not core[-1]["w"].rstrip().endswith(","):   # the aligner glues a word it cannot place («I») to the previous word's end as a 10 ms phantom
            core.pop()
        ctxt = [norm_word(w["w"]) for w in core]
        drop = (mode == "marker" and len(frag) <= 8) or (mode == "restart" and len(frag) <= 4 and (
            not core or core[-1]["w"].rstrip().endswith(",") or all(t in FILL for t in ctxt) or (len(frag) == 1 and len(norm_word(frag[0]["w"])) <= 4)))
        if drop:
            new_end = inside[last_term]["end"] + 0.12
            nxt = next((w for w in ws if w["start"] > inside[last_term]["end"]), None)
            if nxt:                                           # she goes straight on («correct. It»): the pad must not swallow the next word's onset
                new_end = min(new_end, max(inside[last_term]["end"] + 0.03, nxt["start"] - 0.03))
            # the aligner glues a dropped word into its neighbour («correct.» 1.06 s long held her «So»): the read-back's own words say where the next sound starts
            a0, b0 = sp[k]; t_last = inside[last_term]["start"]
            rb = [(norm_word(w["w"]), float(cuts[k]["start"]) + (w["start"] - a0)) for w in words if a0 - 0.02 <= w["start"] < b0 + 0.02]
            nxt_rb = next((r for t, r in rb if r > t_last + 0.2 and t != norm_word(inside[last_term]["w"])), None)
            if nxt_rb is not None and nxt_rb - 0.03 < new_end:
                new_end = max(t_last + 0.2, nxt_rb - 0.03)
            new_end = round(new_end, 3)
            if new_end > left["start"] + 0.5:
                log(f"readback fix: dangling «{' '.join(w['w'] for w in frag)}» before the abandoned run dropped ({left['end']:.2f} -> {new_end:.2f})")
                left["end"] = new_end

    def cut_raw(k, r0, r1, why, mode="marker"):
        """remove raw [r0, r1] from segment k (split; a part survives only with a word inside and >= 0.5 s)"""
        s = cuts[k]
        if s.get("keep"):                                               # a hand-kept segment (her note) is never re-cut by the read-back
            problems.append(f"kept by hand, not cut: {why}"); return
        left = dict(s); right = dict(s); right.pop("title", None)
        left["end"] = round(snap_before(s["clip"], r0), 3); right["start"] = round(snap_before(s["clip"], r1), 3)
        left["lock_end"] = True; right["lock_start"] = True            # skool-edges never re-extends or re-fills a read-back cut
        tidy_tail(left, mode, k)
        fixes.append((k, with_words(left) + with_words(right), why)); points.append((s["clip"], left["end"]))

    def cut_across(k1, r1, k2, r2, why):
        """the abandoned run starts in segment k1 (raw r1) and the restart begins in a later segment k2 (raw r2) of the same clip: k1 ends before r1, every
        segment between is the abandoned run and goes, k2 starts at r2"""
        if any(cuts[k].get("keep") for k in range(k1, k2 + 1)):
            problems.append(f"kept by hand, not cut: {why}"); return
        left = dict(cuts[k1]); left["end"] = round(snap_before(left["clip"], r1), 3); left["lock_end"] = True
        right = dict(cuts[k2]); right["start"] = round(snap_before(right["clip"], r2), 3); right["lock_start"] = True
        tidy_tail(left, "restart", k1)
        fixes.append((k1, with_words(left), why))
        for k in range(k1 + 1, k2):
            fixes.append((k, [], ""))
        fixes.append((k2, with_words(right), "")); points.append((cuts[k1]["clip"], left["end"]))

    # 1 the marker
    for w, w2 in zip(words, words[1:]):
        if norm_word(w["w"]) == "cut" and norm_word(w2["w"]) == "cut" and w2["start"] - w["end"] < 1.0:
            k, r = raw_time(w["start"])
            if k is None:
                continue
            why = f"'cut, cut' audible at {w['start']:.1f} s (segment {k})"
            if "marker" in fixed_before or len(fixes) >= MAX_FIXES:
                problems.append("BLOCKER " + why + ": still there after one fix, cut it out of transcript/cuts.json by hand"); continue
            cut_raw(k, r - 0.30, r + (w2["end"] - w["start"]) + 0.30, "marker: " + why, mode="marker")
    # 2 restarts the text pass missed
    seq = [(norm_word(x["w"]), x["start"], x["end"]) for x in words if norm_word(x["w"])]
    i = 0
    while i < len(seq) - 8:
        tri = tuple(x[0] for x in seq[i:i + 4])
        # 2026-10-17 («And this | time» cut, «Now we are going to open n8n…» deleted): a phrase of FILLER words only («we are going to», «I'm going to») is said
        # in every other sentence and proves no restart; a real restart repeats at least one word that carries meaning
        if len(set(tri)) >= 3 and any(t not in FILLER for t in tri):
            for j in range(i + 4, min(len(seq) - 3, i + 14)):
                if tuple(x[0] for x in seq[j:j + 4]) == tri and seq[j][1] - seq[i][1] < 6.0:
                    k1, r1 = raw_time(seq[i][1]); k2, r2 = raw_time(seq[j][1])
                    why = f"a phrase repeats at {seq[i][1]:.1f} s: {' '.join(tri)!r}"
                    # her 2026-10-16 (the outro said three times, words.json blind to takes 2-3): the restart point comes from the RAW, not from
                    # words.json: a slice of the raw is read and the LAST take of the phrase wins; a phrase the raw slice does not hear = no cut
                    if k1 is not None and k2 is not None and PB.two_voices(J, cuts[k1]["clip"], r1, cuts[k2]["clip"], r2):
                        problems.append(why + " (two demo samples, two different voices reading one script: transcript/samples.json, kept)"); i = j + 3; break
                    if k1 is not None and k2 is not None:
                        r2_raw = last_take_start(J, cuts[k1]["clip"], r1 - 0.3, r2 + 12.0, tri)
                        if r2_raw is None:
                            problems.append(why + " (the raw slice does not hear the phrase again: not cut, check by ear)"); i = j + 3; break
                        if r2_raw - r2 > 4.0:                                          # the «last take» search found the phrase in a LATER sentence (8.8 s on): not a retake of this one
                            problems.append(why + f" (the raw slice found it again {r2_raw - r2:.1f} s later: another sentence, not cut)"); i = j + 3; break
                        if abs(r2_raw - r2) > 0.4:
                            log(f"readback: restart point moved by the raw slice {r2:.2f} -> {r2_raw:.2f} (the last take wins)")
                            k2b, _ = raw_time_from_raw(cuts[k1]["clip"], r2_raw)
                            if k2b is not None:
                                k2, r2 = k2b, r2_raw
                    free = k1 is not None and k2 is not None and "repeat" not in fixed_before and len(fixes) < MAX_FIXES and not any(k1 <= f[0] <= k2 for f in fixes)
                    if free and k1 == k2:
                        cut_raw(k1, r1 - 0.05, r2 - 0.05, "restart: " + why, mode="restart")
                    elif free and k2 > k1 and SC.two_finished_lines(cuts[k1], r1, r2):
                        problems.append(why + " (two finished lines, far apart in the raw: the join judges own this one)")
                    elif free and k2 > k1 and all(cuts[k]["clip"] == cuts[k1]["clip"] and not cuts[k].get("title") for k in range(k1, k2 + 1)):
                        cut_across(k1, r1 - 0.05, k2, r2 - 0.05, "restart across a joint: " + why)
                    else:
                        problems.append(why)
                    i = j + 3; break
        i += 1
    # 3 every segment's words against the cut transcript (report only)
    SPOKEN = {"gonna": ["going", "to"], "wanna": ["want", "to"], "gotta": ["got", "to"], "autoresponder": ["auto", "responder"], "na10": ["n8n"], "n810": ["n8n"]}
    def spoken(t):                                            # the two ASRs spell "gonna" both ways: compare on the long form
        t = norm_word(t); return SPOKEN.get(t, [t] if t else [])
    for k, (a, b) in enumerate(sp):
        exp = [x for w in ew if a - 0.02 <= w["start"] < b + 0.02 for x in spoken(w["text"])]
        got = [x for w in words if a - 0.02 <= (w["start"] + w["end"]) / 2 < b + 0.02 for x in spoken(w["w"])]
        if len(exp) < 4:                                  # a 1-3 word segment's words spill over the joint in the read-back: not a judgement
            continue
        sm = difflib.SequenceMatcher(None, exp, got)
        m = sum(x.size for x in sm.get_matching_blocks()) / len(exp)
        if m < 0.6:
            problems.append(f"segment {k} ({a:.1f}-{b:.1f} s): the read-back hears {' '.join(got)[:100]!r}, the cut says {' '.join(exp)[:100]!r} (match {m:.2f})")
    # 4 THE ENDS OF EVERY SEGMENT ARE HEARD (2026-10-23, «So this is 53 … ?» at 18:45 of Your fourth workflow): WhisperX cannot time a word made of
    # digits or signs («53%» aligned 0.16 s long, 1.3 s early, its neighbours shifted with it), so an edge set from words.json cut «cheaper. This is the
    # economy.» off a kept segment; the 60 % match above passed it (84 % heard) and the edge audit's «continuous sound, a tail may be clipped» is only
    # a warning. Here the LAST two words of every segment must be heard at its end and the FIRST two at its start; a missing end is found in the RAW by
    # the fast ASR and the edge moves to where she really finished (start: began), locked against the edge polish
    fixed_k = {k for k, _p, _w in fixes}
    for k, (a, b) in enumerate(sp):
        if k in fixed_k or cuts[k].get("title") or cuts[k].get("keep"):     # E92: a hand-kept segment's edges are hers: never moved by a read-back miss
            continue
        exp = [x for w in ew if a - 0.02 <= w["start"] < b + 0.02 for x in spoken(w["text"])]
        got = [x for w in words if a - 0.3 <= (w["start"] + w["end"]) / 2 < b + 0.3 for x in spoken(w["w"])]
        if len(exp) < 3 or not got:
            continue
        lost_end = [x for x in exp[-2:] if x not in got[-5:]]
        lost_head = [x for x in exp[:2] if x not in got[:5]]
        if not lost_end and not lost_head:
            continue
        sg = cuts[k]; clip = sg["clip"]; s0, s1 = float(sg["start"]), float(sg["end"])
        nxt = min((float(c["start"]) for c in cuts if c["clip"] == clip and float(c["start"]) > s1 + 0.01), default=s1 + 8.0)
        prv = max((float(c["end"]) for c in cuts if c["clip"] == clip and float(c["end"]) < s0 - 0.01), default=max(0.0, s0 - 8.0))
        new = dict(sg); why = []; refused = []
        if lost_end:
            rw = raw_words(J, clip, s1 - 2.5, min(s1 + 6.0, nxt - 0.05))
            hit = [w for w in rw if norm_word(w["w"]) == exp[-1] and w["end"] > s1 + 0.05]
            own = [norm_word(w["w"]) for w in rw if s1 - 2.5 < w["end"] <= s1 + 0.05][-2:]
            if own == exp[-2:]:                           # E92: the segment's own last words are inside it: a read-back miss, never an extension onto a later copy
                hit = []
            if hit and hit[0]["end"] + 0.15 < nxt - 0.05:
                new["end"] = round(hit[0]["end"] + 0.15, 3); why.append(f"its last words «{' '.join(exp[-3:])}» were not heard: end {s1:.2f} -> {new['end']:.2f}")
        if lost_head:
            rw = raw_words(J, clip, max(prv + 0.05, s0 - 6.0), s0 + 2.5)
            hit = [w for w in rw if norm_word(w["w"]) == exp[0] and w["start"] < s0 - 0.05]
            own = [norm_word(w["w"]) for w in rw if s0 - 0.05 <= w["start"] < s0 + 2.5][:2]
            if own == exp[:2]:                            # E92: the raw holds the segment's own opening words inside it: the read-back only misheard them;
                hit = []                                  # moving the start back would land on an EARLIER copy (her abandoned «the different» before «the different between»)
            if hit and stop_between(rw, hit[-1]["end"], s0):   # 2026-11-18: a stop lies between that earlier copy and this segment = a take she abandoned
                refused.append(f"its first word «{exp[0]}» is heard only before a stop, at {hit[-1]['start']:.2f} s (an abandoned take)"); hit = []
            if hit and hit[-1]["start"] - 0.12 > prv + 0.05:
                new["start"] = round(hit[-1]["start"] - 0.12, 3); why.append(f"its first words «{' '.join(exp[:3])}» were not heard: start {s0:.2f} -> {new['start']:.2f}")
        if why:
            for key in ("edges_done", "edges_msgs", "tight_end", "tight_start", "act_end"):
                new.pop(key, None)
            new["lock_end"] = True; new["edges_done"] = [new["start"], new["end"]]          # the polish must not pull it back onto the misaligned word
            new["transcript"] = " ".join(w["w"] for w in W[clip] if new["start"] <= (w["start"] + w["end"]) / 2 <= new["end"]) or sg.get("transcript", "")
            fixes.append((k, [new], f"segment {k}: " + "; ".join(why)))
        else:
            problems.append(f"segment {k} ({a:.1f}-{b:.1f} s): " + "; ".join(refused) + ": the edge stays (the re-hear stage decides)" if refused else f"segment {k} ({a:.1f}-{b:.1f} s): its {'last' if lost_end else 'first'} words «{' '.join(exp[-3:] if lost_end else exp[:3])}» are not heard and the raw slice could not place them (the re-hear stage decides: its fuzzy edge check on the raw blocks a real loss)")   # 2026-10-24: this exact-match check mis-fires on spelling («Type 3» for «Step 3», «land» for «length»); segment-hear.py EDGE is the blocker
    # 5 A WORDLESS SLIVER IS NOT KEPT (2026-10-24, Your fourth workflow: «Once | mm | you are logged in»: a 0.32 s segment between two words held only a
    # false start, and the edge audit only named it «no words inside»). A segment under 0.8 s with no word of words.json is read in the RAW by the fast
    # ASR: nothing, or only a hum («mm», «uh»), drops it; a word heard (a «7K» WhisperX could not time) keeps it
    HUM = {"mm", "mmm", "hmm", "um", "uh", "uhm", "ah", "oh", "eh", "er", "erm"}
    fixed_k = {k for k, _p, _w in fixes}
    for k, (a, b) in enumerate(sp):
        sg = cuts[k]
        if k in fixed_k or b - a > 0.8 or sg.get("title") or sg.get("act_start") or sg.get("act_end") or k in (0, len(cuts) - 1):
            continue
        if [w for w in ew if a - 0.02 <= w["start"] < b + 0.02]:
            continue
        heard = [norm_word(w["w"]) for w in raw_words(J, sg["clip"], float(sg["start"]) - 0.05, float(sg["end"]) + 0.05)]
        if all(not h or h in HUM for h in heard):
            fixes.append((k, [], f"segment {k} ({a:.1f}-{b:.1f} s, {b - a:.2f} s) holds no word ({' '.join(heard) or 'nothing heard'}): dropped"))
    if fixes:
        shutil.copyfile(J / "transcript/cuts.json", J / "transcript/cuts.pre-readback-fix.json")
        new = []
        def speech_s(clip, a, b):                             # seconds of real speech (40 ms frames at -35 dB or louder) in the raw between a and b
            try:
                raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{max(0.05, b - a):.3f}", "-i", str(J / "raw" / clip), "-ac", "1", "-ar", "16000",
                                      "-f", "f32le", "-"], capture_output=True).stdout
                x = np.frombuffer(raw, dtype=np.float32); f = 640
                return sum(1 for i in range(len(x) // f) if 20 * np.log10(np.sqrt(np.mean(x[i * f:(i + 1) * f] ** 2)) + 1e-9) >= -35) * 0.04
            except Exception:
                return 1.0
        for i_, (k, parts, why) in enumerate(fixes):          # 2026-10-17: after «So | cut, cut» was cut out, the leftover piece held only the tail of «cut» + silence and played as a stray «it.»
            keep_p = [q for q in parts if len(parts) == 1 or speech_s(q["clip"], float(q["start"]), float(q["end"])) >= 0.35]
            if len(keep_p) < len(parts):
                log(f"readback: {len(parts) - len(keep_p)} leftover piece(s) of segment {k} hold no speech: dropped")
            fixes[i_] = (k, keep_p or parts[:1], why)            # (a fix with no parts drops the segment: section 5)
        fx = {k: (parts, why) for k, parts, why in fixes}
        for k, s in enumerate(cuts):
            if k in fx and not fx[k][0]:                      # a dropped sliver: its neighbours are locked apart, or the edge polish merges them (gap <= 1.5 s)
                if new and new[-1]["clip"] == s["clip"]:      # and split_holes cuts the same sliver back out of the merged span (2026-10-24)
                    new[-1] = dict(new[-1], lock_end=True)
                if k + 1 < len(cuts) and k + 1 not in fx and cuts[k + 1]["clip"] == s["clip"]:
                    cuts[k + 1] = dict(cuts[k + 1], lock_start=True)
            new += fx[k][0] if k in fx else [s]
        cd["segments"] = new
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
        SE_reindex_cards(J, cuts, new)
        for k, parts, why in fixes:
            if why:
                log(f"readback fix: {why} -> segment {k} becomes {len(parts)} part(s)")
    named = [f[2] for f in fixes if f[2]]
    log(f"readback: {len(problems)} problem(s), {len(named)} fix(es)")
    return problems, named, points


def readback_slices(J, log, points, cuts):
    """the SECOND read-back after a fix: only +/- 8 s of the new spliced audio around each cut point (one ASR call on the joined slices, ~15 s instead of a
    full 70 s round). A marker still heard = blocker; a repeat still heard = warning."""
    sp = spans(cuts)
    wins = []
    for clip, r in points:
        for k, (a, b) in enumerate(sp):
            s = cuts[k]
            if s["clip"] == clip and float(s["start"]) - 0.5 <= r <= float(s["end"]) + 0.5:
                t = a + max(0.0, min(r - float(s["start"]), b - a))
                wins.append((max(0.0, t - 8.0), t + 8.0)); break
    if not wins:
        return []
    B = J / "build"; B.mkdir(exist_ok=True)
    fc = ";".join(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[w{i}]" for i, (a, b) in enumerate(wins)) + ";" + "".join(f"[w{i}]" for i in range(len(wins))) + f"concat=n={len(wins)}:v=0:a=1[o]"
    wav = B / "readback-slices.wav"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", J / "audio/voice-pre.wav", "-filter_complex", fc, "-map", "[o]", "-ac", "1", "-ar", "16000", wav)
    out = J / "review/readback-slices.json"
    run(sys.executable, ROOT / "workflows/transcribe-fast.py", "--file", wav, "--out", out)
    words = json.load(open(out))["clips"][0]["words"]
    problems = []
    for w, w2 in zip(words, words[1:]):
        if norm_word(w["w"]) == "cut" and norm_word(w2["w"]) == "cut" and w2["start"] - w["end"] < 1.0:
            problems.append("BLOCKER 'cut, cut' still audible after the fix (slice read-back): cut it out of transcript/cuts.json by hand")
    seq = [norm_word(x["w"]) for x in words if norm_word(x["w"])]
    for i in range(len(seq) - 8):
        tri = tuple(seq[i:i + 4])
        if len(set(tri)) >= 3 and any(tuple(seq[j:j + 4]) == tri for j in range(i + 4, min(len(seq) - 3, i + 14))):
            problems.append(f"a phrase still repeats after the fix: {' '.join(tri)!r}"); break
    log(f"readback (slices around {len(wins)} fix point(s)): {len(problems)} problem(s)")
    return problems


def SE_reindex_cards(J, old, new):
    """cards point at segments by TIME (first_t / first_clip): recompute before_seg / spoken_seg after an EDL change"""
    cr = J / "review/cut-report.json"
    if not cr.exists():
        return
    d = json.load(open(cr))
    for c in d.get("cards", []):
        if c.get("first_t") is not None:
            hit = next((i for i, g in enumerate(new) if g["clip"] == c.get("first_clip", g["clip"]) and g["end"] > c["first_t"] - 0.05), None)
            if hit is not None:
                c["before_seg"] = hit
        if c.get("spoken_seg") is not None:
            osg = old[c["spoken_seg"]] if c["spoken_seg"] < len(old) else None
            sp = next((i for i, g in enumerate(new) if osg and g["clip"] == osg["clip"] and abs(g["start"] - osg["start"]) < 0.05), None)
            c["spoken_seg"] = sp if (sp is not None and sp == c["before_seg"] - 1) else None
    json.dump(d, open(cr, "w"), indent=1)


# ------------------------------------------------------------------ the picture: ONE encode per frame, in parallel, concat-copied
def plan_pieces(cuts, cards):
    """pieces on the cut clock, in frames: ("v", seg_lo, seg_hi) runs of segments, ("c", card) between them (a spoken title's picture is covered by the card)"""
    n = len(cuts)
    cards = sorted([c for c in cards if 0 < c["before_seg"] < n], key=lambda c: c["before_seg"])
    pieces, prev = [], 0
    for c in cards:
        k = c["before_seg"]; sp = c.get("spoken_seg")
        stop = sp if sp is not None else k
        if stop <= prev:
            continue
        pieces.append(("v", prev, stop)); pieces.append(("c", c)); prev = k
    if prev < n:
        pieces.append(("v", prev, n))
    return pieces


def grab_raw(J, s, t_rel, n):
    """n frames of segment s from t_rel s into it, at 1080p rgb"""
    t = float(s["start"]) + t_rel
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.4f}", "-i", str(J / "raw" / s["clip"]), "-frames:v", str(n), "-vf", f"scale={W}:{H}:flags=lanczos",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    if len(fr) < n:                                                          # the raw ended: hold the last frame
        fr = np.concatenate([fr, np.repeat(fr[-1:], n - len(fr), axis=0)])
    return fr


def write_frames(frames, out):
    enc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *ENC, str(out)], stdin=subprocess.PIPE)
    for f in frames:
        enc.stdin.write(np.clip(np.asarray(f, np.float32) + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close(); enc.wait()
    if enc.returncode:
        raise SystemExit(f"✗ frame clip failed: {out}")


def clock_plan(cuts, cards):
    """the final clock without encoding anything: pieces, every card's frame count (long enough for a spoken title), each piece's start, the final length.
    A transition adds NB frames net (3 + NB + NF frames replace 3 tail + NF head frames)."""
    pieces = plan_pieces(cuts, cards)
    nfr = [int(round((float(s["end"]) - float(s["start"])) * FPS)) for s in cuts]
    card_n = {}
    for i, p in enumerate(pieces):
        if p[0] == "c":
            c = p[1]; sp = c.get("spoken_seg")
            spoken = sum(nfr[sp:c["before_seg"]]) if sp is not None else 0
            card_n[i] = max(55, math.ceil((TITLE_AT + spoken / FPS + 0.60) * FPS))
    starts, t = [], 0.0
    for i, p in enumerate(pieces):
        starts.append(t)
        n = sum(nfr[p[1]:p[2]]) if p[0] == "v" else card_n[i]
        t += n / FPS + (NB / FPS if i < len(pieces) - 1 else 0)
    return {"pieces": pieces, "nfr": nfr, "card_n": card_n, "starts": starts, "final_s": round(t, 3)}


ANIMQA_STOP = True   # a red card stops the run (on since 2026-11-05: the title push is declared, anim_qa PUSH measures it); reds named in review/anim-qa.json


def anim_check(out, spr, lo, hi, log):
    """the universal animation QA (workflows/anim_qa.py, her rule 2026-11-05) on a chapter card: the title's ink box and opacity per frame,
    from the same geometry card_frame drew (SF.card_title_box) -> <card>.anim.json, then the picture + manifest checks."""
    import anim_dom as AD
    rec = AD.Recorder()
    rec.declare_push("title push", 1.0, "skool-finish card_geom: the title's z += 0.02 * t / 2 = 1 %/s (her SCREENSHOTS MOVE: 1 %/s, max 5 %)")
    for j in range(lo, hi):
        a, box = SF.card_title_box(spr, j / FPS); rec.text("title", box, a)
        _, (sw, sh), (sx, sy) = SF.card_geom(spr, j / FPS)   # the pushed box = the whole drawn sprite (its soft shadow reaches past the ink)
        rec.push("title push", 1 + 0.01 * j / FPS, box=(sx, sy, sx + sw, sy + sh), origin=((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)); rec.next()
    ok, lines = AD.check(out, rec.manifest(FPS, (W, H)))
    fails = [l for l in lines if l.startswith("FAIL ")]
    rep = out.parent.parent / "review" / "anim-qa.json"; rep.parent.mkdir(exist_ok=True)
    with _AQ_LOCK:
        R = json.loads(rep.read_text()) if rep.exists() else {}
        R[out.name] = {"ok": ok, "fails": fails}; rep.write_text(json.dumps(R, indent=1))
    if not ok:
        log(f"✗ ANIMQA {out.name}: " + "; ".join(f[5:110] for f in fails))
        if ANIMQA_STOP: raise SystemExit(f"✗ ANIMQA {out.name}: {fails}")


_AQ_LOCK = threading.Lock()


def picture(J, log, cuts, cards, hook):
    B = J / "build"; B.mkdir(exist_ok=True)
    STEP_OVS = SS.build(J, SS.load(J))                                      # the plan / recap cards (review/step-overlays.json), rendered once, overlaid per segment
    cp = clock_plan(cuts, cards)
    pieces, nfr, card_n = cp["pieces"], cp["nfr"], cp["card_n"]
    sprites = {i: SF.title_sprite(p[1]["title"]) for i, p in enumerate(pieces) if p[0] == "c"}
    jobs = []                                                                # (order_key, fn)
    files = {}
    import snap_hook; snap = snap_hook.snap_expr("t")                      # P1.3: the shared opening hook (140 -> 100 % in 0.36 s)

    def seg_job(i, k, head, tail):
        s = cuts[k]; n = nfr[k]
        lo = NF if head else 0; hi = n - 3 if tail else n
        if hi - lo < 3:
            lo, hi = 0, n
        ss0 = float(s["start"]) + lo / FPS
        layers = SS.for_segment(STEP_OVS, s["clip"], ss0, (hi - lo) / FPS)
        okey = "|" + "|".join(f"{os.path.basename(l[0])}:{l[1]:.2f}:{l[2]:.2f}:{int(l[3])}{int(l[4])}" for l in layers) if layers else ""
        key = f"{s['clip']}|{float(s['start']):.3f}|{float(s['end']):.3f}|{lo}|{hi}|{int(k == 0 and hook)}{okey}"
        out = B / f"p-seg-{hashlib.sha1(key.encode()).hexdigest()[:12]}.mp4"
        raw = str(J / "raw" / s["clip"])
        if out.exists() and out.stat().st_size > 0:
            try:                                              # 2026-10-17: a run stopped mid-encode left TRUNCATED clips; one is reused only when its length is right
                if abs(duration(out) - (hi - lo) / FPS) <= 1.5 / FPS:
                    return (lambda: None), out                # unchanged since the last run: reused
            except Exception:
                pass
            out.unlink(missing_ok=True)
        if k == 0 and hook and lo == 0:
            sw = SE.probe(raw, "width,height")
            fc = (f"[0:v]split=2[a][b];[a]trim=end_frame=9,setpts=PTS-STARTPTS,scale=w='iw*({snap})':h='ih*({snap})':eval=frame,crop={sw['width']}:{sw['height']},scale={W}:{H}:flags=lanczos[h];"
                  f"[b]trim=start_frame=9,setpts=PTS-STARTPTS,scale={W}:{H}:flags=lanczos[t];[h][t]concat=n=2:v=1:a=0,format=yuv420p,{PAD}[v]")
        else:
            fc = f"[0:v]scale={W}:{H}:flags=lanczos,format=yuv420p,{PAD}[v]"
        last, extra = "v", []
        if layers:
            fc, last, extra = SS.chain(fc, "v", layers, (hi - lo) / FPS)
        part = out.with_name(out.stem + ".part.mp4")              # written under a temporary name, renamed only when complete: a stopped run never leaves a «finished» half clip
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ss0:.4f}", "-i", raw, *extra, "-frames:v", str(hi - lo), "-filter_complex", fc, "-map", f"[{last}]", "-an", *ENC, str(part)]

        def go():
            run(*cmd)                                        # run(): the watchdog SIGCONTs a child something STOPPED (seen on every long run from Claude Code, 2026-10-15)
            if not part.exists():
                raise SystemExit(f"✗ picture segment {k} failed (no output)")
            got, want = duration(part), (hi - lo) / FPS
            if abs(got - want) > 1.5 / FPS:                  # named HERE, at the clip that is wrong, not 80 clips later as «the picture is 0.24 s short»
                raise SystemExit(f"✗ picture segment {k} ({s['clip']} {float(s['start']):.2f}-{float(s['end']):.2f} s) came out {got:.2f} s, planned {want:.2f} s (the raw is {duration(raw):.2f} s long)")
            os.replace(part, out)
        return go, out

    def card_job(i):
        c = pieces[i][1]; n = card_n[i]; spr = sprites[i]
        out = B / f"p-{i:02d}-card.mp4"
        lo, hi = NF, n - 3

        def go():
            write_frames((np.asarray(SF.card_frame(spr, j / FPS).convert("RGB")) for j in range(lo, hi)), out)
            anim_check(out, spr, lo, hi, log)
        return go, out

    def trans_job(i):
        """the LOCKED transition between piece i and i+1: 3 whip frames off X's tail, NB black, NF fade-up into Y's head"""
        X, Y = pieces[i], pieces[i + 1]
        out = B / f"p-{i:02d}-T.mp4"

        def tail_frames():
            if X[0] == "v":
                k = X[2] - 1; return grab_raw(J, cuts[k], (nfr[k] - 3) / FPS, 3).astype(np.float32)
            spr = sprites[i]; n = card_n[i]
            return np.stack([np.asarray(SF.card_frame(spr, j / FPS).convert("RGB"), np.float32) for j in range(n - 3, n)])

        def head_frames():
            if Y[0] == "v":
                return grab_raw(J, cuts[Y[1]], 0.0, NF).astype(np.float32)
            spr = sprites[i + 1]
            return np.stack([np.asarray(SF.card_frame(spr, j / FPS).convert("RGB"), np.float32) for j in range(NF)])

        def go():
            lastw, first = tail_frames(), head_frames()
            frames = [SF.whip(lastw[j], *WHIP[j]) for j in range(3)] + [np.broadcast_to(BLACK, (H, W, 3))] * NB + [BLACK + (first[j] - BLACK) * (j + 1) / NF for j in range(NF)]
            write_frames(frames, out)
        return go, out

    order = []
    for i, p in enumerate(pieces):
        if p[0] == "v":
            for k in range(p[1], p[2]):
                go, out = seg_job(i, k, head=(i > 0 and k == p[1]), tail=(i < len(pieces) - 1 and k == p[2] - 1)); jobs.append(go); order.append(out)
        else:
            go, out = card_job(i); jobs.append(go); order.append(out)
        if i < len(pieces) - 1:
            go, out = trans_job(i); jobs.append(go); order.append(out)
    reused = sum(1 for o in order if o.name.startswith("p-seg-") and o.exists())
    log(f"picture: {len(cuts)} segments, {sum(1 for p in pieces if p[0] == 'c')} cards, {len(order) - reused} clips to encode (3 at a time, hardware), {reused} reused")
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda f: f(), jobs))
    keep = {o.resolve() for o in order}
    for old in B.glob("p-*.mp4"):
        if old.resolve() not in keep:
            old.unlink()
    lst = B / "concat.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in order))
    silent = B / "final-silent.mp4"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", silent)
    got = duration(silent)
    if abs(got - cp["final_s"]) > 0.2:
        raise SystemExit(f"✗ assembled picture is {got:.2f} s, the clock says {cp['final_s']:.2f} s")
    return {"pieces": [(p[0], p[1], p[2]) if p[0] == "v" else ("c", p[1]["title"], card_n[i]) for i, p in enumerate(pieces)], "starts": [round(x, 3) for x in cp["starts"]],
            "final_s": cp["final_s"], "clips": len(order)}


# ------------------------------------------------------------------ audio on the final clock + mux + sting
def voice_on_clock(J, log, cuts, cards, no_bed):
    """the Auphonic voice laid on the final clock (+ the spoken titles on their cards) and the flat bed under it. Needs only the voice and the clock plan:
    runs BESIDE the picture encode (the bed's loudness analysis is ~65 s per 7 min of video, single-core; the encode is hardware)."""
    B = J / "build"
    cp = clock_plan(cuts, cards)
    pieces, nfr, starts, final_len = cp["pieces"], cp["nfr"], cp["starts"], cp["final_s"]
    sp = spans(cuts)
    bv, _ = sf.read(J / "audio/voice-auphonic.wav", always_2d=True)
    voice = np.zeros((int(math.ceil(final_len * SR)) + SR, 2), np.float32)
    for i, p in enumerate(pieces):
        if p[0] == "v":
            a = sp[p[1]][0]; b = sp[p[2] - 1][1]
            seg = bv[int(a * SR): int(b * SR), :2]
            s0 = int(starts[i] * SR); voice[s0: s0 + len(seg)] += seg
            if i > 0:
                g = int(0.03 * SR); voice[s0: s0 + g] *= np.linspace(0, 1, g)[:, None]
        else:
            c = p[1]; k = c.get("spoken_seg")
            if k is None or k != c["before_seg"] - 1:
                continue
            seg = bv[int(sp[k][0] * SR): int(sp[c["before_seg"] - 1][1] * SR), :2].copy()
            g = int(0.02 * SR); seg[:g] *= np.linspace(0, 1, g)[:, None]; seg[-g:] *= np.linspace(1, 0, g)[:, None]
            s0 = int((starts[i] + TITLE_AT) * SR); voice[s0: s0 + len(seg)] += seg
    voice = voice[: int(final_len * SR)]
    sf.write(B / "voice-final.wav", voice, SR, subtype="PCM_24")
    (B / "bed.wav").unlink(missing_ok=True)
    if not no_bed:
        # the entry search (@auto: 41 layouts of the whole bed) took 149 s on a 16-min video and chose @0.0 for feeling-happy (seam step 0.51 LU); a fixed @0 lays the
        # IDENTICAL bed in 9 s (measured 2026-10-15). A new track: run make_bed_body once with @auto, write its pick here.
        run("uv", "run", ROOT / ".claude/skills/edit-youtube-body/scripts/audio/make_bed_body.py", B / "voice-final.wav", B / "bed.wav", "--track", BED_TRACK,
            "--under", BED_UNDER_LU, "--fade-in", "2.0", "--fade-out", "2.0")
    log(f"voice on the final clock: {final_len:.1f} s" + ("" if no_bed else ", bed laid"))
    return {"final_s": final_len, "bed": not no_bed}


def mask_picture(J, log):
    """her 2026-10-16 («hide my phone number in the whatsapp screen»): ONLY when projects/<job>/pii.json exists, the silent picture gets the private strings mosaicked
    (skool-mask.py --needles-only: no Gmail / e-mail rules, those stay off by her 2026-10-15 decision) and the result is PROVED by a second OCR pass at another
    sample phase. ~5 min per 13-min video. A leak after the proof is a named blocker, never a silent pass."""
    B = J / "build"; sil = B / "final-silent.mp4"; un = B / "final-silent.unmasked.mp4"; mk = B / "final-silent.masked.json"
    if not (J / "pii.json").exists():
        return {"skipped": "no pii.json"}
    st = sil.stat()
    if mk.exists() and json.load(open(mk)).get("size") == st.st_size and un.exists():
        base = un                                                     # final-silent.mp4 IS the masked picture of a previous run: mask the saved original again
    else:
        shutil.copyfile(sil, un); base = un                           # a fresh unmasked picture: keep it, mask a copy
    out = B / "final-silent-masked.mp4"
    h = hashlib.sha1(); h.update((J / "pii.json").read_bytes()); h.update(str(base.stat().st_size).encode())
    with open(base, "rb") as fh:                                       # the picture is cached per segment: an unchanged cut gives byte-identical bytes -> the 7-minute mask is reused
        for off in (0, base.stat().st_size // 3, 2 * base.stat().st_size // 3):
            fh.seek(off); h.update(fh.read(1 << 20))
    cached = B / f"masked-{h.hexdigest()[:12]}.mp4"
    if cached.exists() and cached.stat().st_size > 0:
        shutil.copyfile(cached, sil)
        json.dump({"size": sil.stat().st_size}, open(mk, "w"))
        log("mask: reused the proved mask of the identical picture (0 s)")
        return {"reused": True, "leaks": 0}
    r = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-mask.py"), str(J), "--base", "build/" + base.name, "--out", "build/" + out.name, "--fps", "3", "--needles-only"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (J / "review/mask.log").write_text(r.stdout + r.stderr)
    res = {"exit": r.returncode, "leaks": 0}
    try:
        m = json.load(open(J / "review/mask.json")); res.update(leaks=len(m.get("leaks", [])), tracks=len(m.get("tracks", [])), seconds=m.get("seconds"))
    except Exception:
        pass
    if not (out.exists() and out.stat().st_size > 0):
        raise RuntimeError("hiding the private numbers failed (see review/mask.log); the picture was NOT delivered unmasked")
    if out.exists() and out.stat().st_size > 0 and not res["leaks"]:
        shutil.copyfile(out, cached)                                  # only a PROVED mask (0 leaks) is cached
    if out.exists() and out.stat().st_size > 0:
        os.replace(out, sil)
        json.dump({"size": sil.stat().st_size}, open(mk, "w"))
    log(f"mask: {res.get('tracks', 0)} box(es) hidden, {res['leaks']} leak(s) after the proof")
    return res


def final_listen(J, log, final, cuts, cards=None):
    """her 2026-10-16 («cut audible at 10:13», «keep up the good work cut off»): the DELIVERED file is listened to once (the same fast GPU transcription as the intake):
    a stray spoken «cut» (a stumble she marked aloud that the first transcription never heard, because Whisper drops it) and a clipped last sentence are named
    BLOCKERS with their time in the video, not a surprise for her ear. -> (blockers, warnings)"""
    wav = J / "review/final-listen.wav"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", final, "-vn", "-ac", "1", "-ar", "16000", wav)
    out = J / "review/final-listen.json"
    run(sys.executable, ROOT / "workflows/transcribe-fast.py", "--file", wav, "--out", out)
    ws = [w for c in json.load(open(out))["clips"] for w in c["words"]]
    blockers, warnings = [], []
    for i, w in enumerate(ws):
        t = str(w["w"]).strip().lower()
        if re.sub(r"[^a-z]", "", t) == "cut" and (t.endswith((",", ".", "!")) or (i + 1 < len(ws) and re.sub(r"[^a-z]", "", str(ws[i + 1]["w"]).lower()) == "cut")):
            ctx = " ".join(str(x["w"]) for x in ws[max(0, i - 4):i + 4])
            blockers.append(f"a spoken «cut» is audible at {int(w['start'] // 60)}:{int(w['start'] % 60):02d} of the video: «{ctx}»")
    last = [norm_word(x) for x in re.findall(r"[A-Za-z']+", cuts[-1].get("transcript", ""))][-4:]
    tail = {norm_word(str(w["w"])) for w in ws[-8:]}
    near = lambda x: any(x == t or difflib.SequenceMatcher(None, x, t).ratio() >= 0.7 for t in tail)          # ASR mishears a soft last word («good work» -> «goop do»); a real clip loses the whole word
    if last and len([x for x in last if near(x)]) < max(1, len(last) - 1):
        blockers.append(f"the last sentence is not heard whole: the cut says «{' '.join(last)}», the finished file ends «{' '.join(str(w['w']) for w in ws[-5:])}»")   # her 2026-10-24: a warning about unheard words never delivers
    try:                                                                         # her 2026-10-16 «the cuts are bad … pauses > 3 sec»: no silence over 3.3 s outside the chapter cards
        cp = clock_plan(cuts, cards or [])
        card_iv = [(cp["starts"][i] - 0.6, cp["starts"][i] + cp["card_n"][i] / FPS + 0.6) for i, p_ in enumerate(cp["pieces"]) if p_[0] == "c"]
        sd = subprocess.run(["ffmpeg", "-nostdin", "-i", str(final), "-vn", "-af", "silencedetect=n=-42dB:d=3.3", "-f", "null", "-"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
        for m_ in re.finditer(r"silence_start: ([\d.]+)[\s\S]*?silence_duration: ([\d.]+)", sd):
            a0, dur_ = float(m_.group(1)), float(m_.group(2))
            if a0 < 1 or a0 + dur_ > duration(final) - 2.6 + 0.2 and a0 > duration(final) - 5:
                continue                                                      # the lead-in / the sting
            if not any(c0 <= a0 <= c1 for c0, c1 in card_iv):
                warnings.append(f"a pause of {dur_:.1f} s at {int(a0 // 60)}:{int(a0 % 60):02d} of the video (over 3 s)")
    except Exception as e:
        warnings.append(f"pause check not run ({str(e)[:60]})")
    log(f"final listen: {len(blockers)} spoken cut(s), {len(warnings)} warning(s)")
    return blockers, warnings


SUCCESS_SFX, SUCCESS_PEAK_DB = "success__correct-answer-tone__2870.mp3", -17.0       # her approved vault; a soft tone well under her voice
COUNT_SFX, COUNT_PEAK_DB = "stat-land__pop__2358.mp3", -19.0                        # E103: the pop of a contents row landing (her vault's stat pop)


def raw_to_final(cp, cuts, clip, t):
    """a raw time of `clip` -> the final clock (None when that moment is not kept)"""
    for i, p in enumerate(cp["pieces"]):
        if p[0] != "v":
            continue
        off = cp["starts"][i]
        for k in range(p[1], p[2]):
            s_ = cuts[k]
            if s_["clip"] == clip and float(s_["start"]) - 0.02 <= t <= float(s_["end"]):
                return off + max(0.0, t - float(s_["start"]))
            off += cp["nfr"][k] / FPS
    return None


def assemble(J, log, cuts, cards, pic, no_sting):
    """mix (voice + bed + shutter + the join whooshes) -> mux onto the concat-copied picture -> the v2 sting"""
    B = J / "build"
    cp = clock_plan(cuts, cards)
    pieces, nfr, starts = cp["pieces"], cp["nfr"], cp["starts"]
    voice, _ = sf.read(B / "voice-final.wav", always_2d=True)
    mix = voice[:, :2].astype(np.float32).copy()
    if (B / "bed.wav").exists():
        bed, _ = sf.read(B / "bed.wav", always_2d=True)
        mix[: len(bed)] += bed[: len(mix), :2]
    cues = []
    if not os.environ.get("SKOOL_NO_HOOK"):                          # the shutter belongs to the opening snap-zoom: --no-hook drops both (her 2026-10-28,
        cues.append(("shutter", 0.0))                                # AI for Media intro: «the camera shutter sound after the montage looks bad»)
        import snap_hook; SF.put(mix, SF.load_sfx(snap_hook.SHUTTER), 0.0, snap_hook.SHUTTER_PEAK_DB)
    try:                                                             # her 2026-10-17 «outro: 1 item = 1 item in the list + success sfx»: the success tone on every recap row's word
        ok_sfx = SF.load_sfx(SUCCESS_SFX)
        for ov in SS.load(J):
            if ov.get("kind") != "recap":
                continue
            for it in ov["items"]:
                tf = raw_to_final(cp, cuts, ov["clip"], float(it["t"]))
                if tf is not None:
                    SF.put(mix, ok_sfx, tf, SUCCESS_PEAK_DB); cues.append(("success", round(tf, 2)))
    except Exception as e:
        log(f"assemble: success tones not laid ({str(e)[:80]})")
    try:                                                             # E103: a contents card's rows (47 · 1 · 4) land with a soft pop each, on the row's rise
        pop = SF.load_sfx(COUNT_SFX)
        for ov in SS.load(J):
            if ov.get("kind") == "plan" and ov.get("counts"):
                for it in ov["items"]:
                    tf = raw_to_final(cp, cuts, ov["clip"], float(it["t"]))
                    if tf is not None and not it.get("plain"):
                        SF.put(mix, pop, tf + 0.04, COUNT_PEAK_DB); cues.append(("count", round(tf, 2)))
    except Exception as e:
        log(f"assemble: count pops not laid ({str(e)[:80]})")
    for i in range(len(pieces) - 1):
        n = sum(nfr[pieces[i][1]:pieces[i][2]]) if pieces[i][0] == "v" else cp["card_n"][i]
        t_end = starts[i] + n / FPS
        SF.put(mix, SF.load_sfx(SF.WHOOSH), t_end - 1 / FPS - 0.210, gain=0.55); cues.append(("whoosh", round(t_end, 2)))
    sf.write(B / "mix.wav", mix, SR, subtype="PCM_24")
    (J / "final").mkdir(exist_ok=True)
    out = J / f"final/{J.name}-final.mp4"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", B / "final-silent.mp4", "-i", B / "mix.wav", "-map", "0:v", "-map", "1:a", "-af", "alimiter=limit=0.89:level=disabled",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart", out)
    if not no_sting:
        tmp = out.with_name(out.stem + "-sting.mp4")
        run("uv", "run", ROOT / "workflows/append-sting.py", out, tmp)
        tmp.replace(out)
    log(f"assemble: {out.name} {duration(out):.1f} s, cues {cues}")
    return {"final": str(out), "final_s": round(duration(out), 2), "cues": cues}


def publish_holders():
    """real interpreters running workflows/skool-publish.py, as [(pid, command)]. 2026-10-24: `pgrep -f skool-publish.py` also matched shells, greps and
    other sessions' commands that merely MENTION the file (a publish sat 16 min «waiting» for nothing); this run's own ancestors / descendants never count"""
    own = {os.getpid()}
    try:
        rows = [l.split(None, 2) for l in subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines() if l.strip()]
        par = {int(r[0]): int(r[1]) for r in rows if len(r) >= 3}
        q = os.getpid()
        while q in par and par[q] > 1:
            q = par[q]; own.add(q)
        for pid in par:                                              # descendants of this run
            x = pid
            while x in par and par[x] > 1:
                if x in own:
                    own.add(pid); break
                x = par[x]
        return [(int(r[0]), r[2]) for r in rows if len(r) >= 3 and int(r[0]) not in own and PUBLISH_PROC.search(r[2])]
    except Exception:
        return []


PUBLISH_PROC = re.compile(r"(^|/)(python[0-9.]*|Python) (-\S+ )*\S*workflows/skool-publish\.py\b")


def publish(J, log, skool, title, rep, resources=(), workflows=(), lesson=None):
    """after deliver: workflows/skool-publish.py takes the Downloads file to her Loom folder and the Draft Skool lesson, with the lesson text
    written from the transcript (--auto-description) and, when she dropped a document beside the raw, the branded lesson Doc linked as a
    resource (--resource). Never raises: a failed step is a named blocker (the file stays in Downloads) and the run still reports."""
    out = J / "review/publish"
    extra = [x for r in resources for x in ("--resource", str(r))] + [x for w in workflows for x in ("--workflow", str(w))]
    seen = None
    for _ in range(270):                                             # one browser per profile: a background Loom finisher of an earlier job may still hold it (2026-10-16: «profile already in use»); up to 45 min
        busy = publish_holders()
        if not busy:
            break
        if busy[0][0] != seen:                                       # say WHAT is waited for (the menu bar and the log show it)
            seen = busy[0][0]; log(f"publish: waiting for the browser: pid {busy[0][0]} is running skool-publish.py ({busy[0][1][:90]})")
            write_status(JOB_NOW[0], f"PAUSED: waiting for another lesson's upload to finish (pid {busy[0][0]}); this one uploads right after")   # the menu bar shows ⏸, not «now · 41 min»
        time.sleep(10)
    if seen:
        write_status(JOB_NOW[0], "uploading to Loom and Skool")
    # 2026-10-17 (10-minute target): the Loom transcript pass (audience switches, language, the corrections converge loop: up to 15 min on a long lesson)
    # no longer runs before «done». The lesson is live with its video, title and thumbnail first; the SAME pass then runs in the background finisher
    # (first attempt at once, then 2 more 5 min apart), which notifies only if the transcript is still not clean.
    p = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-publish.py"), str(skool), "--title", lesson or title, "--lesson", lesson or note_lesson(J, log), "--job", str(J), "--auto-thumb",
                        "--auto-description", *extra, "--out", str(out)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=str(ROOT))
    (J / "review/publish.log").write_text(p.stdout + p.stderr)
    res = None
    try:
        res = json.load(open(out / "publish.json"))
    except Exception:
        last = [l for l in p.stdout.splitlines() if l.startswith("{")]
        if last:
            try:
                res = json.loads(last[-1])
            except Exception:
                res = None
    if not res:
        res = {"ok": False, "step": "publish", "error": (p.stderr or p.stdout)[-300:].strip() or f"exit {p.returncode}", "out": str(out)}
    for w in res.get("warnings", []):
        rep["warnings"].append("publish: " + w)
    if not res.get("ok"):
        rep["blockers"].append(f"publish stopped at step {res.get('step')}: {res.get('error')} (the file is still in Downloads; snapshots in {out})")
        log(f"publish: STOPPED at {res.get('step')}: {res.get('error')}")
    else:
        log(f"publish: Loom {res.get('loom_url')} -> Skool {res.get('lesson_url')}")
        pend = res.get("loom_pending") or []
        if res.get("loom_url"):                                      # her 2026-10-16: «bulletproof»: the transcript pass (always) + whatever Loom lacked run in the background (3 tries, 5 min apart), she hears only if it still fails
            try:
                subprocess.Popen(["uv", "run", str(ROOT / "workflows/skool-publish.py"), "--finish-loom", "--loom-url", res["loom_url"], "--job", str(J), "--auto-thumb", "--attempts", "3", "--every", "300",
                                  "--out", str(J / "review/publish-finish")], stdin=subprocess.DEVNULL, stdout=open(J / "review/loom-finish.log", "w"), stderr=subprocess.STDOUT, start_new_session=True, cwd=str(ROOT))
                LOOM_FINISHING[0] = True                             # «done» now waits for this pass: it writes DONE / STOPPED and plays the sound (her 2026-10-23)
                rep["notes"] = rep.get("notes", []) + ["Loom transcript: being corrected now in the background (audience switches, language, word fixes, a final clean read); "
                                                        "you are told only if it is still not clean after 3 tries: review/loom-finish.log, review/publish-finish/loom-finish.json"]
                if pend:
                    rep["warnings"].append(f"loom: {' + '.join(pend)} not done on the first pass: retried in the background too")
            except Exception as e:
                rep["warnings"].append(f"loom: the background transcript pass could not start ({str(e)[:80]}): run skool-publish.py --finish-loom by hand")
    return res


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job", nargs="?", default=None, help="job folder name; default: from the raw's file name")
    ap.add_argument("--raw", action="append", default=[])
    ap.add_argument("--brief", default=None)
    ap.add_argument("--model", default=os.environ.get("SKOOL_CUT_MODEL", "opus"), help="the editorial cut's Claude model (3 calls); SKOOL_CUT_MODEL in .env / the shell overrides; opus by default (her 9/10 cuts)")
    ap.add_argument("--no-sting", action="store_true")
    ap.add_argument("--no-bed", action="store_true")
    ap.add_argument("--bed", action="store_true", help="lay the music bed (off by default since 2026-10-23: skool_common.SKOOL_MUSIC)")
    ap.add_argument("--allow-static", action="store_true", help="DEBUG ONLY: allow the static voice chain when Auphonic is unavailable (her rule: Auphonic is mandatory)")
    ap.add_argument("--no-hook", action="store_true", help="no opening snap-zoom")
    ap.add_argument("--from", dest="from_stage", default=None, choices=STAGES)
    ap.add_argument("--resource", action="append", default=[], help="a document (.docx/.txt/.md) she shares with the lesson: made into the branded Google Doc in her AI Guild Drive folder and linked under the lesson (with --publish)")
    ap.add_argument("--workflow", action="append", default=[], help="the n8n workflow for the lesson: a .json she exported, or «auto» / a name pulled from her n8n (N8N_HOST + N8N_API_KEY in .env); with --publish it becomes a resource file on the lesson")
    ap.add_argument("--publish", action="store_true", help="after deliver: Loom folder + the Draft Skool lesson (workflows/skool-publish.py)")
    ap.add_argument("--lesson", default=None, help="with --publish: the Skool lesson (and Loom title) to use instead of the one named in her spoken note / the opening; "
                    "a test re-run of an already published lesson goes to its own Draft page this way and never replaces the live lesson's video")
    ap.add_argument("--stop-after", choices=["rehear"], default=None, help="STORYBOARD FIRST (her 2026-10-26): run through the cut, the read-back and the re-hear, then stop: "
                    "no Auphonic, no picture encode, nothing in Downloads; a later run (--from voice, or no flag: the stamps resume) finishes it")
    ap.add_argument("--storyboard", action="store_true", help="E102: part cards storyboard FIRST: stop after the cut is proven and the part cards are planned (review/storyboard.jpg/.md), render nothing; a later run without the flag goes on. "
                    "Saying «storyboard» in her spoken notes to the editor does the same")
    ap.add_argument("--detach", action="store_true")
    a = ap.parse_args()
    if a.no_hook:
        os.environ["SKOOL_NO_HOOK"] = "1"                               # assemble() leaves the shutter out with the zoom
    if a.storyboard:
        a.stop_after = "rehear"
    a.no_bed = a.no_bed or not (a.bed or SKOOL_MUSIC)        # no music under a Skool lesson unless --bed (her rule 2026-10-23)
    if not a.job:
        if not a.raw:
            raise SystemExit("give a job name or --raw")
        a.raw = sorted(a.raw, key=lambda r: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(r).name)])   # parts named 1, 2, 3 = their order
        stem = Path(a.raw[0]).stem
        m = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2})-(\d{2})-\d{2}", stem)   # OBS names carry no topic: skool-<date>-<hhmm>
        a.job = f"skool-{m.group(1)}-{m.group(2)}{m.group(3)}" if m else slug(stem)
    J = ROOT / "projects" / a.job
    JOB_NOW[0] = a.job
    os.environ["SKOOL_JOB"] = a.job                               # skool_common.claude_json writes «PAUSED … restarts at HH:MM» into this job's STATUS.txt
    os.environ["SKOOL_ALLOW_STATIC"] = "1" if a.allow_static else "0"
    if a.detach:
        (J / "review").mkdir(parents=True, exist_ok=True)
        logp = J / "run.log"
        pr = subprocess.Popen([sys.executable, str(Path(__file__).resolve())] + [x for x in sys.argv[1:] if x != "--detach"] + ([a.job] if a.job not in sys.argv else []),
                              stdin=subprocess.DEVNULL, stdout=open(logp, "w"), stderr=subprocess.STDOUT, start_new_session=True, cwd=str(ROOT))
        print(f"started pid {pr.pid}; job {a.job}; log {logp}; done when the pid is gone (then read {J}/review/REPORT.md)")
        return
    J.mkdir(parents=True, exist_ok=True); (J / "review").mkdir(exist_ok=True)
    lockf = J / ".build.lock"                                    # ONE build per lesson (her 2026-10-23: «make sure only 1 build is made, no double work»):
    try:                                                         # a second right-click or a second session on the same job stops here, before it touches anything
        other = int(lockf.read_text().split()[0])
        alive = True
        try:
            os.kill(other, 0)
        except ProcessLookupError:
            alive = False
        except PermissionError:
            pass
        if alive and other != os.getpid():
            print(f"another build of {a.job} is already running (pid {other}): this one stops, nothing was changed")
            write_status(a.job, f"a second build was refused: pid {other} is already building this lesson")
            return
    except (FileNotFoundError, ValueError, IndexError):
        pass
    lockf.write_text(f"{os.getpid()} {time.strftime('%H:%M:%S')}\n")
    import atexit
    atexit.register(lambda: lockf.unlink(missing_ok=True) if lockf.exists() and lockf.read_text().split()[:1] == [str(os.getpid())] else None)
    if a.brief and Path(a.brief).is_file():                      # E102: the note she typed / dictated in the box at the right-click: kept in the job, so every re-run and the part cards read it (her direction, given AFTER filming)
        try:
            (J / "review").mkdir(exist_ok=True)
            if Path(a.brief).resolve() != (J / "review/launch-note.md").resolve():
                shutil.copyfile(a.brief, J / "review/launch-note.md")
        except Exception:
            pass
    log = Log(J); tm = SE.Timer(); rep = {"warnings": [], "blockers": [], "stages": {}}
    t_run = time.time()
    force_from = STAGES.index(a.from_stage) if a.from_stage else None

    def go(name, fn, *args, **kw):
        if not (force_from is not None and STAGES.index(name) >= force_from):
            st = stamp(J, f"fast-{name}")
            if st is not None and (name == "rehear" and (st.get("result") or {}).get("blockers") or name == "readback" and any(str(p_).startswith("BLOCKER") for p_ in (st.get("result") or {}).get("problems", []))):
                if name == "readback":                               # the stage runs again and may change the cut: the old re-hearing speaks for the old one
                    (J / "review/stamps/fast-rehear.json").unlink(missing_ok=True)
                st = None                                            # a gate that STOPPED the run is heard again on a retry: a stored «blocked» verdict would replay forever, even after the raw
                                                                     # was listened to and acknowledged (review/segment-hear-ack.json) or words.json was fixed (creating-ai-avatars-images 2026-10-26)
            if st is not None:
                log(f"{name}: resumed from stamp"); rep["stages"][name] = st.get("result"); return st.get("result")
        STAGE_NOW[0] = PLAIN_STAGE.get(name, name); write_status(JOB_NOW[0], f"stage: {STAGE_NOW[0]}")
        with tm.stage(name):
            res = fn(*args, **kw)
        stamp(J, f"fast-{name}", {"result": res, "t": time.time()}); rep["stages"][name] = res
        return res

    sampler = SE.LoadSampler(J); sampler.f.unlink(missing_ok=True); sampler.start()
    threading.Thread(target=unstick_loop, daemon=True).start()
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        go("preflight", SE.preflight, J, log, rep)
    except SystemExit as e:                                        # her 2026-10-16: a silent stop ("no notification, no idea what happens")
        msg = str(e).lstrip("✗ ").strip()
        log(f"preflight stopped: {msg}"); STAGE_NOW[0] = "checking the Mac"; _stop_notice("checking the Mac", msg)
        raise SystemExit(f"did NOT start: {msg}")
    go("intake", SE.intake, J, log, a.raw)
    raw_min = sum(duration(p) for p in (J / "raw").glob("*.mp4")) / 60
    if not a.allow_static:                                           # her 2026-10-16: «Auphonic is mandatory, a deal breaker»: no credits = a stop BEFORE any work, never the static fallback
        need_h = raw_min / 60 * 0.8                                  # the cut keeps at most ~80 % of the raw (measured 56 %, 18 %, 62 %)
        past_cut = force_from > STAGES.index("cut") if force_from is not None else stamp(J, "fast-cut") is not None      # a retry resumes with no --from since C5
        try:                                                         # a re-run after the cut: Auphonic processes the CUT, measure it (2026-10-17: 0.43 h left refused a 0.25 h re-run)
            if past_cut and (J / "review/cuts.authored.json").exists():
                cut_s = sum(float(g["end"]) - float(g["start"]) for g in json.load(open(J / "review/cuts.authored.json"))["segments"])
                need_h = min(need_h, cut_s / 3600 * 1.1)
        except Exception:
            pass
        have = rep.get("auphonic_credits_h")
        if have is None:                                             # a resumed run (--from splice) skips the preflight that reads them: ask Auphonic now
            try:
                key = next((l.split("=", 1)[1].strip().strip('"\'') for l in (ROOT / ".env").read_text().splitlines() if l.startswith("AUPHONIC_API_KEY=")), "")
                ud = json.loads(subprocess.run(["curl", "-s", "-m", "15", "https://auphonic.com/api/user.json", "-H", f"Authorization: bearer {key}"], capture_output=True, text=True).stdout or "{}")
                have = ud.get("data", {}).get("credits"); rep["auphonic_credits_h"] = have
            except Exception:
                have = None
        if have is None:
            raise RuntimeError("Auphonic could not be reached or has no API key (AUPHONIC_API_KEY in .env): the voice cannot be processed")
        if have < need_h and past_cut and (J / "audio/voice-auphonic.edl.json").exists():
            log(f"Auphonic: {have:.2f} h of credits, the re-run will slice the voice Auphonic already processed (falls back to Auphonic only if the cut grew)")
        elif have < need_h:
            raise RuntimeError(f"Auphonic has {have:.2f} h of credits and this recording needs about {need_h:.2f} h: add credits at auphonic.com (Auphonic credits are required)")
    # no «started» banner (her 2026-10-23: «no notification that it started, nor what stage»): the menu bar shows the run
    # WHAT IS ON SCREEN (face / screen, moving / still) is measured beside the transcription: the cut,
    _trk = {}                                                    # the coherence repair, the pacing and the steps cards read it (her 2026-10-17 notes; skool_track.py)
    def _track():
        try:
            from skool_track import track_job
            _trk["face"] = track_job(J)
        except Exception as e:
            _trk["err"] = str(e)[:120]
    th_trk = threading.Thread(target=_track, daemon=True); th_trk.start()
    go("transcribe", lambda: (run(sys.executable, ROOT / "workflows/transcribe-fast.py", J), {"ok": True})[1])

    def hear():                                                      # her 2026-10-24 ("use 2 different transcripts"): words.json vs an independent hearing, BEFORE the cut
        pr = subprocess.run(["uv", "run", str(ROOT / "workflows/two-transcripts.py"), str(J), "--apply"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        (J / "review/two-transcripts.log").write_text(pr.stdout + pr.stderr)
        tail = [l for l in pr.stdout.splitlines() if l.startswith("[two-transcripts]") and ("clip(s):" in l or "digital silence" in l or "LEFT" in l)]
        for l in tail:
            log("hear: " + l.replace("[two-transcripts] ", ""))
        if pr.returncode == 3:
            raise RuntimeError("the second transcript could not be made (two-transcripts.py exit 3: no independent ASR or no WhisperX venv, review/two-transcripts.log): "
                               "her rule is two transcripts or no cut")
        if pr.returncode == 2:
            rep["warnings"].append("two transcripts: a disagreement was left after the re-alignment (review/two-transcripts.json LEFT lines); the post-cut re-hearing stands between it and a delivery")
        try:
            tt = json.load(open(J / "review/two-transcripts.json"))
            for c_ in tt.get("clips", []):
                if c_.get("digital_silence_share", 0) > 0.02:
                    rep["warnings"].append(f"{c_['clip']}: {c_['digital_silence_share']:.0%} of the audio is digital zero (a hard gate / noise gate on the recorder): WhisperX mis-times restarts on such audio, "
                                           f"the two-transcript re-alignment covered it ({len(c_.get('spans', []))} island(s) re-aligned); room tone between words (no gate) makes every cut safer")
        except Exception:
            pass
        return {"exit": pr.returncode}
    go("hear", hear)
    th_trk.join()
    log(f"screen track: {_trk.get('err') or 'face spans ' + ', '.join(f'{Path(k).stem[:18]} {len(v or [])}' for k, v in (_trk.get('face') or {}).items())}")
    notes = go("notes", editor_notes, J, log) or {}
    if not a.stop_after and SP.wants_storyboard(J):                  # E102: «storyboard first» in her spoken notes: stop once, after the part cards are planned; the next run (no note change) goes on
        a.stop_after = "rehear"; log("parts: her spoken note asks for the storyboard first: the run stops after the cut and the part cards")
    brief_args = ["--brief", a.brief] if a.brief else []
    if notes.get("notes"):
        bf = J / "review/editor-brief.md"
        bf.write_text((Path(a.brief).read_text() + "\n\n" if a.brief else "") + "Her spoken notes to the editor (already cut out of the video):\n" +
                      "\n".join("- " + n["text"] for n in notes["notes"]) + "\n")
        brief_args = ["--brief", str(bf)]

    def cut():
        cj = J / "transcript/cuts.json"
        if cj.exists() and (force_from is None or force_from > STAGES.index("cut")) and (J / "review/cut-report.json").exists():
            try:                                              # her 2026-10-16: a re-run without the original --brief re-ran the editorial call and overwrote the hand-built EDL (a lesson built from 3 parts)
                if any(sg.get("keep") for sg in json.load(open(cj)).get("segments", [])):
                    log("cut: the EDL holds hand-kept segments: the editorial call is NOT re-run (--from cut redoes it)")
                    return json.load(open(J / "review/cut-report.json"))
            except Exception:
                pass
        redo = ["--force"] if force_from is not None and force_from <= STAGES.index("cut") else []      # --from cut REDOES the editorial decision (its stamps would resume the old one)
        run("uv", "run", ROOT / "workflows/skool-cut.py", J, "--lane", "screen", "--model", a.model, *brief_args, *redo)
        return json.load(open(J / "review/cut-report.json"))
    cr = go("cut", cut)
    write_status(a.job, "the cut is decided; rendering")
    n_kept = len(json.load(open(J / "transcript/cuts.json")).get("segments", []))
    if n_kept == 0:                                           # a silent / setup-only recording (her OBS scene test, 2026-10-15): nothing to edit is a named stop, never a crash
        why = (cr.get("blockers", []) if isinstance(cr, dict) else []) or ["the editorial cut kept no sentence"]
        story = cr.get("story", "") if isinstance(cr, dict) else ""
        (J / "review/REPORT.md").write_text("\n".join([f"BLOCKERS: {len(why)} (listed below)", "", f"# {a.job}: NOTHING TO EDIT in this {raw_min:.1f}-min raw", "",
                                                          f"- story: {story}", "", "## Blockers"] + [f"- {b}" for b in why] + ["", "No file was delivered. Re-record, or check the OBS scene.", ""]) + "\n")
        log(f"STOP: nothing to edit ({why[0][:120]})")
        notify("Edit for Skool: nothing to edit", f"{a.job}: {why[0][:90]}", sound=True)
        sys.exit(2)
    edl_checks = (force_from is not None and STAGES.index("splice") >= force_from) or stamp(J, "fast-splice") is None
    try:                                                             # E92: a hand-built EDL (cut-report «hand», E26) is the session's / her decision: the coherence repair
        _hand = bool(json.load(open(J / "review/cut-report.json")).get("hand"))      # restored a take behind it («Next you have UGC [15 s] Factory»)
    except Exception:
        _hand = False
    if edl_checks and _hand:
        log("cut checks (takes, coherence, stutter, chapters): hand-built EDL, not re-run")
        edl_checks = False
        try:                                                         # handoffs/cut-failures-grokbot-2026-10-31.md C2: a hand-built EDL gets the lost-idea report only
            rep["warnings"] += [f"left out, said by no kept line: «{x[:90]}»" for x in _load("skool-takes").lost_report(J, log)]
        except Exception as e:
            log(f"lost ideas: report skipped ({str(e)[:120]})")
        try:                                                         # C2 PLAYBACK (2026-11-04): a hand-built EDL is never repaired behind her back, but a demo sample it lost is a BLOCKER
            TK_ = _load("skool-takes"); wj_ = json.load(open(J / "transcript/words.json"))
            _, pb_ = TK_.restore_playback(J, json.load(open(J / "transcript/cuts.json"))["segments"], wj_,
                                          {c["clip"]: TK_.abandoned_spans(c["words"]) for c in wj_["clips"]}, log)
            rep["warnings"] += [f"playback stays out «{x['text'][:60]}» ({x['why']})" for x in pb_["stay_out"]]
            for x in pb_["restored"]:
                rep["blockers"].append(f"PLAYBACK a demo sample she plays is not in the hand-built cut: «{x[:70]}» (put it back: skool-takes.py <job> --playback --apply)")
        except Exception as e:
            rep["blockers"].append(f"PLAYBACK the demo-sample check could not run ({str(e)[:100]})")
    if not edl_checks:                                               # 2026-10-17: a resume from a LATER stage never re-runs the cut checks on an EDL they already changed
        log("cut checks (takes, coherence, stutter, chapters): already applied to this cut, not re-run")
    else:
        au = J / "review/cuts.authored.json"                            # 2026-10-17: «--from splice» re-ran every cut check on the ALREADY trimmed EDL (actions kept twice, pacing found
        if force_from is not None and force_from > STAGES.index("cut") and au.exists():      # nothing left): the checks always start from the editor's own cut
            cj_ = J / "transcript/cuts.json"
            try:
                prev = json.load(open(cj_))
                if not any(sg.get("keep") for sg in prev.get("segments", [])):           # a hand-built EDL («keep»: true) is hers: never replaced
                    shutil.copyfile(au, cj_)
                    st_ = stamp(J, "fast-cut") or {}                      # its chapter cards too: the cards of the trimmed EDL point at the wrong segments
                    rep_ = st_.get("result") if isinstance(st_.get("result"), dict) else None
                    if rep_ and rep_.get("cards") is not None:
                        json.dump(rep_, open(J / "review/cut-report.json", "w"), indent=1)
                    log("cut checks: re-run from the editor's cut (review/cuts.authored.json + its cards), not from the trimmed EDL")
            except Exception as e:
                log(f"cut checks: authored cut not restored ({str(e)[:60]})")
        drop_note_spans(J, log)                                          # a spoken note never reaches the video, whatever the cut kept
        try:                                                             # her 2026-10-16 («the 3 videos were linked bad, at 22 s we say "next .."»): takes she abandoned with «cut cut» never reach the video; the kept speech is read end to end (workflows/skool-takes.py)
            rep["takes_check"] = _load("skool-takes").check(J, log, apply=True)
            for r in rep["takes_check"].get("removed", []):
                rep["warnings"].append(f"abandoned take removed ({r['clip'][:2]} {r['t'][0]:.0f}-{r['t'][1]:.0f} s): «{r['text'][:60]}»")
            for x in (rep["takes_check"].get("repair") or {}).get("dropped", []):
                rep["warnings"].append(f"coherence: dropped «{x[:70]}»")
            for x in (rep["takes_check"].get("repair") or {}).get("restored", []):
                rep["warnings"].append(f"coherence: restored «{x[:70]}»")
            for p_ in rep["takes_check"].get("problems", []):
                rep["warnings"].append(f"read-through: {p_.get('kind')} at segment(s) {p_.get('segs')}: {p_.get('what')}")
            rep["warnings"] += [f"real content with no place in the cut: «{x['text'][:110]}»" for x in (rep["takes_check"].get("ideas") or {}).get("stay_out", []) if "no place" in x["why"]]
            for x in rep["takes_check"].get("lost_ideas", []):
                rep["warnings"].append(f"left out, said by no kept line: «{x[:90]}»")
        except Exception as e:
            log(f"takes: check skipped ({str(e)[:120]})")
        try:                                                             # her 2026-10-16 («from one app, from one app to another»): a stutter the transcript cannot show is found in the AUDIO of the gaps and cut (workflows/skool-stutter.py)
            rw_ = _load("skool-stutter").cut_word_repeats(J, log, apply=True)       # E101: «holding on heavy or heavy barbell»: an immediate repeat in the kept words, the first copy goes
            rep["warnings"] += [f"stumble left in: «{x['words']}» raw {x['t']} s: {x['why']}" for x in rw_["left"]]
            rep["stutter_check"] = _load("skool-stutter").check(J, log, apply=True)
            for f in rep["stutter_check"].get("findings", []):
                if f.get("applied"):
                    rep["warnings"].append(f"repeat cut: «{' '.join(f['before'])} … {' '.join(f['after'][:4])}» {f['applied']}")
                elif "flagged only" in f["verdict"]:
                    rep["warnings"].append(f"possible repeat kept at raw {f['gap'][0]:.0f} s: «{' '.join(f['before'])} [{' '.join(f['gap_words'])}] {' '.join(f['after'][:4])}» ({f['verdict'][:60]})")
        except Exception as e:
            log(f"stutter: check skipped ({str(e)[:120]})")
        try:                                                             # her 2026-10-23 («cuts are the most important part», 14:06 «i would recommend to start … ??»): every join where speech was cut
            JN = _load("skool-joints")                                   # is read by TWO judges (opus + sonnet); a broken one is repaired and read again (workflows/skool-joints.py)
            rep["joints_check"] = JN.check(J, log, apply=True)
            for x in rep["joints_check"].get("changes", []):
                rep["warnings"].append("joints: " + x)
            for u in rep["joints_check"].get("unresolved", []):
                rep["blockers"].append(f"broken join after {JN.ROUNDS} repair rounds: {u['heard']} ({'; '.join(u['why'])[:160]})")
        except Exception as e:
            log(f"joints: check failed ({str(e)[:120]})"); rep["blockers"].append(f"joints: the two-judge cut check could not run ({str(e)[:100]}): the joins were not double-checked")
        try:                                                             # her 2026-10-16: every chapter card double-checked: sits where its topic starts, the name fits what she says (workflows/skool-chapters.py)
            rep["chapter_check"] = _load("skool-chapters").check(J, log, apply=True)
            for x in rep["chapter_check"].get("second_opinion_actions", []):
                rep["warnings"].append("chapters: second look still disagrees: " + x)
        except Exception as e:
            log(f"chapters: double check skipped ({str(e)[:120]})"); rep["warnings"].append(f"chapters: the double check could not run ({str(e)[:100]}): cards are as the cut placed them")
    edl_changed = False
    try:                                                             # E101: a stumble across a join («using the | the guidelines») exists only after the joint judges and the chapter splits
        rb_ = _load("skool-stutter").cut_boundary_repeats(J, log, apply=True)
        rep["warnings"] += [f"stumble left in (across a join): «{x['words']}» raw {x['t']} s: {x['why']}" for x in rb_["left"]]
        edl_changed |= bool(rb_["findings"])
    except Exception as e:
        log(f"stumble check across joins skipped ({str(e)[:100]})")
    try:
        cd_ = json.load(open(J / "transcript/cuts.json"))
        if SC.clamp_overlaps(cd_["segments"]):
            json.dump(cd_, open(J / "transcript/cuts.json", "w"), indent=1); edl_changed = True
            log("overlapping segments: clamped to one boundary")
    except Exception as e:
        log(f"overlap check skipped ({str(e)[:100]})")
    if edl_checks:                                                   # C2 PLAYBACK (review r1): stutter, joints and boundary repeats are not playback-aware, so the
        try:                                                         # samples they cut are put back right here, last, right before the splice (segment-hear re-checks the final cut)
            TK_ = _load("skool-takes"); wj_ = json.load(open(J / "transcript/words.json")); cd_ = json.load(open(J / "transcript/cuts.json"))
            new_, pb_ = TK_.restore_playback(J, cd_["segments"], wj_, {c["clip"]: TK_.abandoned_spans(c["words"]) for c in wj_["clips"]}, log)
            if pb_["restored"]:
                old_ = cd_["segments"]
                cd_["segments"] = new_; json.dump(cd_, open(J / "transcript/cuts.json", "w"), indent=1); edl_changed = True
                SE_reindex_cards(J, old_, new_)                      # review r3: the cards point at segments: re-map them by time
            rep["warnings"] += [f"playback stays out «{x['text'][:60]}» ({x['why']})" for x in pb_["stay_out"]]
        except Exception as e:
            rep["blockers"].append(f"PLAYBACK the demo-sample check could not run ({str(e)[:100]})")
    if edl_changed or _load("skool-retry").changed_since_splice(J):   # a stamp speaks for the cut it was made on: a fix on a resume would otherwise replay the old splice, read-back and voice (Grok Bot: the join fixed, the old audio shipped). In-process: --from splice would restore the authored cut
        for name in STAGES[STAGES.index("splice"):]:
            (J / f"review/stamps/fast-{name}.json").unlink(missing_ok=True)
    sp_res = go("splice", SE.splice, J, log)
    for f in (sp_res or {}).get("continuous_flags", []):
        (rep["warnings"] if "continuous sound" in f else rep["blockers"]).append("cut edge: " + f)

    spec = {}                                                        # SPECULATIVE Auphonic (2026-10-17, measured 11.5 min on a 32-min raw: read-back 96 s THEN Auphonic 127 s on the critical path)

    def voice_will_run():
        return (force_from is not None and STAGES.index("voice") >= force_from) or stamp(J, "fast-voice") is None

    def can_speculate():
        """a read-back fix (a spoken «cut, cut», a restart across a joint: 2 of 3 timed runs) makes the speculative Auphonic run wasted, and Auphonic bills the
        audio's hours: speculate only with room for THREE runs of this audio plus 0.5 h (credits read by the preflight, rep['auphonic_credits_h'])"""
        try:
            import soundfile as _sf
            dur_h = _sf.info(str(J / "audio/voice-pre.wav")).duration / 3600
            cr = rep.get("auphonic_credits_h")
            return isinstance(cr, (int, float)) and cr >= 3 * dur_h + 0.5
        except Exception:
            return False

    def spec_voice():
        try:
            with tm.stage("voice"):
                spec["r"] = SE.voice(J, log, rep)
        except BaseException as e:                                   # a failure is only noted: the voice thread repeats the call in plain view
            spec["err"] = f"{type(e).__name__}: {str(e)[:200]}"

    def cards_now():
        cs = json.load(open(J / "review/cut-report.json")).get("cards", [])
        for c in cs:                                                 # a spoken title is the segment RIGHT BEFORE its card (the same rule the main flow applies below)
            if c.get("spoken_seg") is not None and c["spoken_seg"] != c["before_seg"] - 1:
                c["spoken_seg"] = None; c["spoken_sid"] = None
        return cs

    def spec_picture(cuts_c, cards_c):
        try:
            spec["pic"] = picture(J, log, cuts_c, cards_c, not a.no_hook)
        except BaseException as e:                                   # only noted: the main flow encodes again (finished clips are reused)
            spec["pic_err"] = f"{type(e).__name__}: {str(e)[:200]}"

    def readback_stage():
        cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
        splice_audio(J, cuts, J / "audio/voice-pre.wav")
        if not a.stop_after and (not stamp(J, "fast-picture") or (force_from is not None and STAGES.index("picture") >= force_from)):
            import copy                                              # SPECULATIVE picture encode (2026-10-19): the clips are cached by content, so a read-back fix re-encodes only what changed
            spec["pic_th"] = threading.Thread(target=spec_picture, args=(copy.deepcopy(cuts), cards_now()), daemon=True); spec["pic_th"].start()
            log("picture: encoding started beside the read-back")
        if not a.stop_after and voice_will_run() and can_speculate() and reuse_plan(J, cuts) is None:                     # Auphonic gets the spliced voice NOW, beside the read-back; only a read-back FIX (rare: 0 in both timed runs) makes it stale
            spec["cuts_sent"] = [dict(c) for c in cuts]                  # the cut whose spliced audio Auphonic is processing (its .edl.json lets reuse_plan slice it after a fix)
            spec["th"] = threading.Thread(target=spec_voice, daemon=True); spec["th"].start()
            log("voice: Auphonic started beside the read-back")
        probs, fixes, points = readback(J, log, [])
        if fixes:
            spec["fixed"] = True                                     # the cut changes: the speculative picture is only a cache now
            if spec.get("th") is not None:
                spec["th"].join(); spec["stale"] = True              # the EDL changes: this Auphonic ran on the old audio, voice-pre.wav is rewritten only after it ended
                if spec.get("r", {}).get("engine") == "auphonic":     # keep it as the SOURCE the fixed cut is rebuilt from (no second Auphonic job, no credits): 2026-10-19 the same two fixes hit 2 of 3 timed runs
                    json.dump({"segments": spec["cuts_sent"]}, open(J / "audio/voice-auphonic.edl.json", "w"), indent=1)
                log("voice: the read-back changed the cut: the voice is rebuilt from the Auphonic already done" if spec.get("r") else "voice: the read-back changed the cut: Auphonic will run again on the fixed audio")
            rep["warnings"] += [f"read-back fix: {f}" for f in fixes]
            sp2 = SE.splice(J, log)                             # edges measured again on the changed EDL (seconds); ITS audit is the one that counts
            for key in ("warnings", "blockers"):
                rep[key] = [x for x in rep[key] if not x.startswith("cut edge: ")]
            for f in (sp2 or {}).get("continuous_flags", []):
                (rep["warnings"] if "continuous sound" in f else rep["blockers"]).append("cut edge: " + f)
            cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
            splice_audio(J, cuts, J / "audio/voice-pre.wav")   # the audio Auphonic gets is the fixed one
            probs = [p for p in probs if not p.startswith("BLOCKER")] + readback_slices(J, log, points, cuts)
        # THE LAST LOOK AT THE CUT (2026-10-23): the edge polish and the read-back fixes run AFTER the first join gate and re-cut joins it had passed
        # («‖ popular one is to remove Markdown», «So I will do ‖ alternative option…»): the two judges read the FINAL EDL; a repair is re-polished and read
        # again, and a join the polish breaks twice is repaired once more with its segments locked against the polish
        try:
            JN = _load("skool-joints")
            jr = {}
            for n in range(3):                                   # the pass that changes nothing IS the proof (a separate check-only proof found a join the
                jr = JN.check(J, log, apply=True, lock=n > 0)    # repair pass had just called fine, and could only report it: 2026-10-23, join 30)
                rep["warnings"] += [f"joints (final): {x}" for x in jr.get("changes", [])]
                if not jr.get("changes"):
                    break
                spec["fixed"] = True
                if spec.get("th") is not None and not spec.get("stale"):
                    spec["th"].join(); spec["stale"] = True
                    if spec.get("r", {}).get("engine") == "auphonic":
                        json.dump({"segments": spec["cuts_sent"]}, open(J / "audio/voice-auphonic.edl.json", "w"), indent=1)
                SE.splice(J, log)
                cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
                splice_audio(J, cuts, J / "audio/voice-pre.wav")
                fixes = list(fixes) + ["joints"]
            rep["joints_final"] = jr
            rep["warnings"] += [f"join between two hand-kept segments, the judges disagree: {u['heard']} ({'; '.join(u['why'])[:120]})" for u in jr.get("hand_joins", [])]
            probs = list(probs) + [f"BLOCKER broken join (two judges, final cut): {u['heard']} ({'; '.join(u['why'])[:160]})" for u in jr.get("unresolved", [])]      # never «delivered anyway»: it stops the run below
        except Exception as e:
            log(f"joints (final): failed ({str(e)[:120]})"); probs = list(probs) + [f"BLOCKER joints: the final two-judge cut check could not run ({str(e)[:100]})"]
        return {"problems": probs, "fixes": ["marker" if f.startswith("marker") else "repeat" for f in fixes]}
    rb = go("readback", readback_stage)
    for p in rb["problems"]:
        (rep["blockers"] if p.startswith("BLOCKER") else rep["warnings"]).append("read-back: " + p.replace("BLOCKER ", ""))

    def rehear():                                                    # her 2026-10-24 (BAD CUTS = CRITICAL, NO GO): every kept segment re-heard by the independent ASR
        def hear_all():
            pr = subprocess.run(["uv", "run", str(ROOT / "workflows/segment-hear.py"), str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            (J / "review/segment-hear.log").write_text(pr.stdout + pr.stderr)
            bl = [l[8:].strip() for l in pr.stdout.splitlines() if l.startswith("BLOCKER:")]
            wn = [l[5:].strip() for l in pr.stdout.splitlines() if l.startswith("WARN:")]
            if pr.returncode not in (0, 2):
                bl.append(f"segment-hear.py did not run (exit {pr.returncode}, review/segment-hear.log): the cut was NOT re-heard")
            fl = subprocess.run(["uv", "run", "--with", "numpy", str(ROOT / "workflows/final-fluency.py"), str(J), "--pre", "--file", str(J / "audio/voice-pre.wav"), "--json", str(J / "review/fluency-pre.json")],   # her 2026-10-31 («QA would have caught this»): before the storyboard and before Auphonic is spent; a partial check (no room-tone pauses, E104; no dropped false starts, E101): the final's own check stands
                                capture_output=True, text=True, stdin=subprocess.DEVNULL)
            (J / "review/fluency-pre.txt").write_text(fl.stdout + fl.stderr)
            if fl.returncode == 3:                                   # the voice is not this cut: nothing was measured
                bl.append(f"the pause check measured another cut: {fl.stdout.strip()[:140]}")
            elif fl.returncode in (0, 1) and "final-fluency:" in fl.stdout:
                bl += [l.strip() for l in fl.stdout.splitlines() if l.startswith(("PAUSE at", "STUMBLE at"))]
                wn += [l.strip() for l in fl.stdout.splitlines() if l.startswith("stumble left in")]
            else:
                wn.append(f"the pause check did not run (review/fluency-pre.txt): {(fl.stderr.strip().splitlines() or ['no result'])[-1][:120]}")
            return bl, wn
        bl, wn = hear_all()
        if bl:                                                       # E98 (her 2026-10-26: «this UX must not exist»): a blocked gate is repaired by the lane itself, then heard again by the SAME gate
            res = SH.heal(J, "re-hearing every kept segment", bl, log, status=lambda t: write_status(a.job, t))
            if res["ok"]:
                if res["resume_from"] and res["resume_from"] != "rehear":
                    _resume_from(res["resume_from"], res["summary"] or "the cut was repaired")
                if _load("skool-retry").changed_since_splice(J):     # the repair changed the cut and named no stage: heard now it would be the old voice. Back in with no --from: the stale check re-splices
                    _resume_from(None, res["summary"] or "the cut was repaired")
                bl, wn = hear_all()
        for w_ in wn:
            rep["warnings"].append("re-hear: " + w_)
        log(f"rehear: {len(bl)} blocker(s), {len(wn)} warning(s)")
        return {"blockers": bl, "warnings": wn}
    rh = go("rehear", rehear)
    cut_blockers = [p.replace("BLOCKER ", "") for p in rb["problems"] if p.startswith("BLOCKER")] + rh["blockers"]
    join_b = [b for b in cut_blockers if b.startswith(("broken join", "joints:"))]
    if join_b:                                                       # a join the two judges still call broken goes to the repair agent, then the queue: never to her
        res = SH.heal(J, "reading every cut join", join_b, log, status=lambda t: write_status(a.job, t))
        if res["ok"]:
            _resume_from(res["resume_from"] or "splice", res["summary"] or "the cut was repaired")
    if cut_blockers:                                                 # the run stops HERE: no voice, no picture, nothing in Downloads; the REPORT's first line names it
        (J / "review/REPORT.md").write_text("\n".join([f"BLOCKERS: {len(cut_blockers)} (listed below)", "", f"# {a.job}: STOPPED before the render: the cut has a bad join", "",
            "Her rule 2026-10-24: a bad cut is a critical no-go. Nothing was rendered and nothing reached Downloads, Loom or Skool.", "",
            "## Blockers (the cut, re-heard by the independent ASR)"] + [f"- {b}" for b in cut_blockers] + ["",
            "Fix at the source: `transcript/words.json` where the hearing disagrees (review/segment-hear.md names the raw seconds; `uv run workflows/cut-audit.py "
            f"projects/{a.job} --say <t0> <t1>` reads them), then `--from cut`. Never by hand on cuts.json alone (a re-run's read-back puts the take back).", ""]) + "\n")
        for b in cut_blockers:
            log("STOP: " + b)
        notify("Edit for Skool: stopped, the cut has a bad join", f"{a.job}: {cut_blockers[0][:90]}", sound=True)
        write_status(a.job, "STOPPED: the cut has a bad join (review/REPORT.md) [at: re-hearing every kept segment]")
        SC.write_failure(a.job, {"job": a.job, "stage_plain": "re-hearing every kept segment", "state": "stopped", "kind": "gate", "time": time.strftime("%H:%M:%S"),
                                 "what": "The editor refused to publish: the cut has a bad join (a take or a repeated line left in). Nothing was rendered or published.",
                                 "todo": "The editor already tried to repair it twice by itself and could not; the case is queued for the next engineer session (it reads the queue by itself). Click Try again after that, or any time to give the repair one more go.",
                                 "technical": "; ".join(cut_blockers)[:600], "argv": _argv_for_resume()})
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(2)                                                  # the speculative picture / Auphonic threads are not daemons: a plain exit sat 8 min and refused the re-run («already building»)
    if a.stop_after == "rehear":                                     # storyboard first: the cut is proven (re-heard, 0 blockers); nothing is rendered until she says go
        try:                                                         # E102: the part cards are planned here too, so the storyboard shows them (no Auphonic spent yet)
            SS.detect(J, log)
            SP.run(J, log, docs=a.resource, storyboard_stop=True)
            SP.mark_shown(J)
        except Exception as e:
            log(f"parts: not made ({str(e)[:80]})")
        log("stop-after rehear: the cut is ready and proven; no voice, no picture, nothing delivered")
        write_status(a.job, "the cut is ready (storyboard first); nothing rendered yet")
        json.dump({"job": a.job, "t": time.time(), "warnings": rep["warnings"], "blockers": rep["blockers"], "rehear": rh}, open(J / "review/cut-ready.json", "w"), indent=1)
        SC.clear_failure(a.job)                                      # E114: this pass got to ITS end (fp-intro-take 2026-11-19: «the cut is ready» at 10:18, the 19:59 stop record still said stopped)
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(0)
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    cards = json.load(open(J / "review/cut-report.json")).get("cards", [])
    for c in cards:                                                  # a spoken title is the segment RIGHT BEFORE its card; anything else is no spoken title (the editorial call marked «The Plan» as spoken inside the section's own first sentence: a zero-length slice crashed the voice, 2026-10-16)
        if c.get("spoken_seg") is not None and c["spoken_seg"] != c["before_seg"] - 1:
            c["spoken_seg"] = None; c["spoken_sid"] = None

    # Auphonic (network) BESIDE the picture encode (hardware): the two share nothing
    vres = {}
    # Auphonic -> the voice on the final clock + the bed, in the same thread, all beside the picture encode
    def voice_thread():
        try:
            if spec.get("th") is not None:
                spec["th"].join()
                if "r" in spec and not spec.get("stale"):
                    vres["r"] = spec["r"]; stamp(J, "fast-voice", {"result": spec["r"], "t": time.time()}); rep["stages"]["voice"] = spec["r"]
                else:                                                # stale (the cut changed) or failed
                    with tm.stage("voice"):
                        if spec.get("stale") and spec.get("r") and reuse_auphonic(J, cuts, log):      # slice the voice Auphonic already processed: seconds, no credits
                            vres["r"] = {"engine": "auphonic", "reused": True}
                        else:                                        # no usable source: once more, in plain view
                            vres["r"] = SE.voice(J, log, rep)
                    stamp(J, "fast-voice", {"result": vres["r"], "t": time.time()}); rep["stages"]["voice"] = vres["r"]
            else:
                def _voice():
                    if voice_will_run() and reuse_auphonic(J, cuts, log):
                        return {"engine": "auphonic", "reused": True}
                    return SE.voice(J, log, rep)
                vres["r"] = go("voice", _voice)
            if vres.get("r", {}).get("engine") == "auphonic" and not vres["r"].get("reused"):      # what Auphonic processed: the next re-run can slice it (reuse_plan)
                json.dump({"segments": cuts}, open(J / "audio/voice-auphonic.edl.json", "w"), indent=1)
            vres["clock"] = go("voiceclock", voice_on_clock, J, log, cuts, cards, a.no_bed)
        except BaseException as e:                                   # a thread's exception was invisible; now it ends the run in plain words
            vres["err"] = f"{type(e).__name__}: {str(e)[:300]}"
    th = threading.Thread(target=voice_thread, daemon=True); th.start()
    try:
        SS.detect(J, log)                                           # the announced plan / the recap get a synced card (a hand file review/step-overlays.json always wins)
    except Exception as e:
        log(f"steps: not detected ({str(e)[:80]})")
    try:                                                            # E102: part cards by themselves (a doc selected with the raw + her kept speech walking through named parts); nothing found = nothing changes
        pr_ = SP.run(J, log, docs=a.resource)
        if pr_.get("status") == "planned":
            rep["warnings"].append(f"part cards: {pr_['cards']} card(s)" + (f", dropped: " + "; ".join(f"{n} ({w[:60]})" for n, w in pr_.get("dropped", [])) if pr_.get("dropped") else "") + " (review/parts.json, review/storyboard.md)")
    except Exception as e:
        log(f"parts: not made ({str(e)[:80]})")
    try:                                                            # the rendered-layout gate BEFORE the picture (2026-10-24: a recap card ran off the frame and was published):
        for m in SS.check_layout(J):                                 # a card outside the safe area or a cut-down label is a CRITICAL blocker: nothing is published
            rep["blockers"].append("steps layout: " + m); rep.setdefault("hold", []).append("steps layout: " + m); log("steps: GATE " + m)
    except Exception as e:
        rep["warnings"].append(f"steps: the layout gate could not run ({str(e)[:80]})")
    if spec.get("pic_th") is not None and SS.load(J):                # a detected plan / recap card changes the clips under it: encode again (the rest is cached)
        spec["fixed"] = True

    def _picture():
        th = spec.get("pic_th")
        if th is not None:
            th.join()                                                # never two encoders on the same cache
            if "pic" in spec and not spec.get("fixed"):
                log("picture: the encode that ran beside the read-back is used as it is")
                return spec["pic"]
        return picture(J, log, cuts, cards, not a.no_hook)           # after a fix: only the changed segments are encoded, the rest is reused
    pic = go("picture", _picture)
    mres = go("mask", mask_picture, J, log) or {}
    if mres.get("leaks"):
        rep["blockers"].append(f"mask: {mres['leaks']} private string(s) still readable after the proof (review/mask.json lists where)")
    th.join()
    if vres.get("err"):
        raise RuntimeError(vres["err"])
    if "clock" not in vres:
        raise SystemExit("✗ the voice thread did not finish (read run.log)")
    fr = go("assemble", assemble, J, log, cuts, cards, pic, a.no_sting)

    # ---- deliver: the file goes to Downloads first, so the Loom upload (bandwidth, ~4 min for a 15-min lesson) runs BESIDE the final listen + QA
    # (2026-10-17, 10-minute target: both only read the file and only add report lines; a blocker they find is «delivered anyway, named», as before)
    title = (cr.get("title") if isinstance(cr, dict) else None) or a.job
    name = slug(title) if title != a.job else a.job
    final = Path(fr["final"]); DOWNLOADS.mkdir(exist_ok=True)
    skool = DOWNLOADS / f"{name}-SKOOL-1080p.mp4"
    skool.unlink(missing_ok=True); shutil.copyfile(final, skool)
    pubr = {}

    def pub_thread():
        try:
            with tm.stage("publish"):
                wfs = list(a.workflow)      # ONLY what she gave (a .json selected with the raw): never pulled from n8n, never guessed (her 2026-10-16: «you generated a fake resource»)
                pubr["r"] = publish(J, log, skool, title, rep, a.resource, wfs, a.lesson)
        except BaseException as e:
            pubr["r"] = {"ok": False, "step": "publish", "error": f"{type(e).__name__}: {str(e)[:200]}"}
            rep["blockers"].append(f"publish stopped: {pubr['r']['error']} (the file is still in Downloads)")
    pth = None
    try:                                                             # the finished file is listened to BEFORE anything is uploaded (her 2026-10-24: a cut blocker reaches no one)
        STAGE_NOW[0] = "listening to the finished video"; write_status(JOB_NOW[0], "stage: listening to the finished video")
        fb, fw = final_listen(J, log, fr["final"], cuts, cards)
        try:                                                         # E101 (her 2026-10-26: «too long pause > 0.3, stutter retakes at 0:08»): the delivered AUDIO is measured against a limit (workflows/final-fluency.py)
            pr_ = subprocess.run(["uv", "run", "--with", "numpy", str(ROOT / "workflows/final-fluency.py"), str(J), "--file", str(fr["final"]), "--json", str(J / "review/final-fluency.json")],
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL)
            (J / "review/final-fluency.txt").write_text(pr_.stdout + pr_.stderr)
            lines_ = [l.strip() for l in pr_.stdout.splitlines() if l.startswith(("PAUSE", "STUMBLE", "pause (minor)", "stumble left in"))]
            fb += ["fluency: " + l for l in lines_ if l.startswith(("PAUSE", "STUMBLE"))][:6]
            fw += ["fluency: " + l for l in lines_ if l.startswith("pause (minor)")][:8]
            fw += ["fluency: " + l for l in lines_ if l.startswith("stumble left in") and not any(l.split("«")[-1][:24] in w_ for w_ in rep["warnings"])]    # a resume skips the cut stage that warned
            log(f"final fluency: {len([l for l in lines_ if l.startswith(('PAUSE', 'STUMBLE'))])} blocker(s), {len([l for l in lines_ if l.startswith('pause (minor)')])} minor pause(s)")
        except Exception as e_:
            fw.append(f"fluency: the delivered audio could not be measured ({str(e_)[:80]})")
        rep["blockers"] += ["listen: " + x for x in fb]; rep["warnings"] += ["listen: " + x for x in fw]
    except Exception as e:
        fb = [f"the finished video could not be read back ({str(e)[:80]})"]
        rep["blockers"].append("listen: " + fb[0])
    if fb:                                                           # a spoken «cut» or a clipped last sentence: the file leaves Downloads under a name no one publishes
        held = DOWNLOADS / f"{name}-BLOCKED-do-not-use.mp4"
        held.unlink(missing_ok=True); skool.rename(held); skool = held
        rep.setdefault("hold", []).insert(0, "final listen: " + fb[0])
        rep["blockers"].insert(0, f"NOT DELIVERED: the finished file is {held.name} (a cut blocker: {fb[0][:120]})")
        log(f"deliver: HELD as {held.name}: {fb[0][:120]}")
    SH.adjudicate_cut_edges(J, rep)                                  # E98: a timing guess the two cut judges already cleared is a warning, not a blocker
    left = [b for b in rep["blockers"] if b.startswith("cut edge: ") and any(k in b for k in SH.TIMING_FLAGS)]
    if left and not rep.get("hold"):                                 # a sentence cut in half that no judge cleared reaches no one either
        rep.setdefault("hold", []).append(left[0])
    if rep.get("hold") and int(os.environ.get("SKOOL_HEALED", "0")) < SH.MAX_HEALS:   # E98: held = repaired by the lane itself, then the whole check runs again
        res = SH.heal(J, "listening to the finished video", list(rep["hold"]) + left[1:], log, status=lambda t: write_status(a.job, t))
        if res["ok"]:
            (DOWNLOADS / f"{name}-BLOCKED-do-not-use.mp4").unlink(missing_ok=True)
            _resume_from(res["resume_from"] or "splice", res["summary"] or "the held cut was repaired")
    if a.publish and rep.get("hold"):                                # a critical blocker: the video never goes to Loom / Skool
        rep["blockers"].insert(0, "NOT PUBLISHED: " + rep["hold"][0] + " (fix it, then publish)")
        log("publish: held: " + rep["hold"][0])
    elif a.publish:
        write_status(a.job, "uploading to Loom and Skool")
        pth = threading.Thread(target=pub_thread, daemon=True); pth.start()
    qa = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-qa.py"), str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (J / "review/qa.log").write_text(qa.stdout + qa.stderr)
    for l in qa.stdout.splitlines():
        if l.startswith("BLOCKER:"):
            rep["blockers"].append("qa: " + l[8:].strip())
        elif l.startswith("WARN:"):
            rep["warnings"].append("qa: " + l[5:].strip())
    pub = None
    if pth is not None:
        STAGE_NOW[0] = "uploading to Loom and Skool"; write_status(a.job, "uploading to Loom and Skool")
        pth.join(); pub = pubr.get("r")
    rep["blockers"] = (cr.get("blockers", []) if isinstance(cr, dict) else []) + rep["blockers"]
    rep["blockers"], _stale = SH.adjudicate_vad_drops(J, rep["blockers"])      # E98d: a «DROPPED» the final cut and the delivered file disprove is a warning
    rep["warnings"] += [b + " [cleared: the finished file's own transcript holds this line, E98d]" for b in _stale]
    wall = time.time() - t_run; sampler.stop_ = True
    lines = ["BLOCKERS: none" if not rep["blockers"] else f"BLOCKERS: {len(rep['blockers'])} (listed below)", "",
             f"# {a.job}: Skool video, {fr['final_s'] / 60:.1f} min from a {raw_min:.1f}-min raw", "",
             f"- finished: `{skool}`  (1080p 12 Mbit/s{', no sting' if a.no_sting else ', the v2 sting'})", f"- lesson title: {title}",
             f"- wall time this run: {wall / 60:.1f} min; Claude cost ${round((cr or {}).get('cost_usd', 0), 2) if isinstance(cr, dict) else 0}", ""]
    if pub:
        lines += ([f"- Loom: {pub['loom_url']}  ({pub.get('loom_s', 0):.1f} s, duration gate ✓)"] if pub.get("loom_url") else []) + \
                 ([f"- Skool lesson (Draft): «{pub.get('lesson')}» {pub['lesson_url']}  (embeds the Loom id ✓)"] if pub.get("lesson_url") else []) + \
                 ([f"- publish STOPPED at step {pub.get('step')}: {pub.get('error')}  (snapshots: {pub.get('out')})"] if not pub.get("ok") else []) + [""]
    if rep["blockers"]:
        lines += ["## Blockers (delivered anyway, named)"] + [f"- {b}" for b in rep["blockers"]] + [""]
    if rep.get("notes"):
        lines += ["## Still running in the background"] + [f"- {w}" for w in rep["notes"]] + [""]
    if rep["warnings"]:
        lines += ["## Warnings"] + [f"- {w}" for w in rep["warnings"]] + [""]
    lines += ["## The cut", f"- story: {cr.get('story') if isinstance(cr, dict) else ''}",
              f"- {len(cuts)} segments, {sum(s['end'] - s['start'] for s in cuts):.0f} s kept of {cr.get('raw_speech_s')} s; chapters {[c['title'] for c in cards]}", ""]
    clock = [0.0]
    for g in cuts:
        clock.append(clock[-1] + g["end"] - g["start"])
    lines += ["## Chapter cards (each sits where its section's first words start)"]
    for c in cards:
        k = c["before_seg"]
        if 0 < k < len(cuts):
            lines.append(f"- «{c['title']}» at {clock[k]:.0f} s of the cut, before: «{cuts[k]['transcript'][:90]}»")
    for r in (rep.get("chapter_check") or {}).get("cards", []):
        if r.get("actions"):
            lines.append(f"  - double check «{r['title']}»: " + "; ".join(r["actions"]))
    # her 2026-10-16 ("you cut off me saying jelly has this number"): every dropped raw span over 12 s between two kept segments is listed with its
    # first words, so a lost passage is visible in one line (a retake is marked when the next kept text opens with the same 4 words)
    try:
        wj = json.load(open(J / "transcript/words.json")); allw = [w for c in (wj.get("clips") or [wj]) for w in c["words"]]
        drops = []
        for a_, b_ in zip(cuts, cuts[1:]):
            if a_["clip"] == b_["clip"] and float(b_["start"]) - float(a_["end"]) > 12:
                hw = [w["w"] for w in allw if float(a_["end"]) < float(w["start"]) < float(b_["start"])]
                nx = b_.get("transcript", "").lower().split()[:4]
                retake = " ".join(nx) and " ".join(nx) in " ".join(hw).lower()
                drops.append(f"- {float(b_['start']) - float(a_['end']):.0f} s dropped at raw {float(a_['end']):.0f} s{' (a retake: the next kept line opens the same way)' if retake else ''}: «{' '.join(hw[:12])}…»")
        if drops:
            lines += ["", "## Long drops (over 12 s; a passage she needs is restored by hand in transcript/cuts.json with \"keep\": true, then --from splice)"] + drops
    except Exception as e:
        lines += ["", f"- long-drops list failed: {e}"]
    lines += ["", "## Timing (this run)", "| stage | s |", "|---|---|"] + [f"| {n} | {s} |" for n, s in tm.rows] + [""]
    if sampler.summary():
        lines += [f"- {sampler.summary()}", ""]
    (J / "review/REPORT.md").write_text("\n".join(lines) + "\n")
    log(f"DONE in {wall / 60:.1f} min: {skool}")
    STAGE_NOW[0] = None
    pub_failed = pub is not None and not pub.get("ok")
    if pub_failed and not rep.get("hold"):                           # E98b: a failed Loom / Skool step was only a REPORT line under a «DONE»; it is a stop with its own automatic retries (the Loom state file stops a double upload)
        _why = f"publish stopped at step {pub.get('step')}: {pub.get('error')}"
        STAGE_NOW[0] = "uploading to Loom and Skool"
        _auto_retry("uploading to Loom and Skool", _why)             # returns only when a retry cannot help
        _stop_notice("a stage", _why)
    if rep.get("hold"):                                              # E98: still held after the repairs: a STOP the menu bar shows (never «DONE» over a blocked file), the case queued for the next session
        SH.queue_engine_note(J, "listening to the finished video", list(rep["hold"]), "the repair agent could not clear this hold: " + json.dumps(SH.read_log(J)[-1:], ensure_ascii=False)[:1500])
        STAGE_NOW[0] = "listening to the finished video"
        _stop_notice("a stage", "blocker: " + rep["hold"][0])
    elif not pub_failed:
        SC.clear_failure(JOB_NOW[0])                                 # this pass got to the end: an earlier stop's record (a retry that resumed past it) must not keep the menu bar on «Stuck» while Loom finishes
    if rep.get("hold") or pub_failed:
        pass
    elif LOOM_FINISHING[0]:
        # her 2026-10-23: «it is "done" only after all steps are complete: thumbnail, speed, transcript spell check, Skool published». The video and the
        # Skool page are ready, Loom's thumbnail / speed / transcript are still being finished: silent here, the Loom pass says DONE with the sound
        write_status(JOB_NOW[0], "video ready in Downloads, Skool lesson ready (Draft); finishing Loom: thumbnail, 1.2× speed, transcript spell check")
    else:
        write_status(JOB_NOW[0], "DONE: the finished video is in Downloads" + ("; Loom + Skool lesson ready (Draft)" if pub and pub.get("ok") else ""))
        if not os.environ.get("SKOOL_QUIET"):
            notify("Edit for Skool: done", f"{skool.name} is in Downloads" + ("; Loom + Skool lesson ready (Draft)" if pub and pub.get("ok") else "") + f" ({wall / 60:.0f} min)", sound=True)
    if not os.environ.get("SKOOL_QUIET") and not rep.get("hold"):    # her 2026-10-24: a session's in-between rebuilds never pop Finder or play the sound; she sees the video once, when it is ready
        subprocess.run(["open", "-R", str(skool)], capture_output=True)
    print("\n".join(lines[:14]))


def plain_words(where, why):
    """her 2026-10-16 («these errors mean nothing to me») and 2026-10-26 («no idea why or what to do»): a stop is told in plain words: WHAT happened, that her
    recording and the finished steps are safe, and the ONE thing she does (usually: click Retry). The technical reason stays in run.log / FAILURE.json."""
    low = str(why).lower()
    if "auphonic" in low:
        return ("Auphonic, the voice studio, could not process your voice.", "Check your credits at auphonic.com (add some if they are low), then click Try again.")
    if "gb free" in low or "disk" in low:
        return ("The Mac is almost full: this needs 30 GB free.", "Free space (move big files to the Trash and empty it), then click Try again.")
    if "battery" in low or "ac power" in low:
        return ("The Mac is on battery.", "Plug it in, then click Try again.")
    if any(k in low for k in ("credit", "usage limit", "rate limit", "quota", "insufficient", "billing", "weekly limit", "hit your", "limit · resets")):
        rs = re.search(r"\(resets ([^)]+)\)", str(why))                   # a pause up to SKOOL_LIMIT_WAIT_H is automatic: only a weekly limit further away stops the run
        return ("Claude's weekly usage limit is reached on every subscription signed in here" + (f" (it resets {rs.group(1)})" if rs else "") + ", so the cut could not be decided.",
                "After the reset, click Try again: it starts from where it stopped.")
    if "no claude login" in low:
        return ("Claude is signed out on this Mac, so the cut could not be decided.", "Tell Claude «sign the Skool lane in again» (it opens the sign-in for you), then click Try again.")
    if "no raw" in low or "not found" in low or "no such file" in low:
        return ("The video file could not be read.", "Check that the file plays in QuickTime, then click Try again.")
    if "blocker" in low:                                      # a gate's verdict (the cut, the two transcripts, the final listen), not a crash
        return ("The editor's quality check found a problem it will not publish, and its own repair could not fix it yet (the details are in the report).",
                "Nothing is lost and nothing was published. The case is queued and is repaired the next time Claude Code opens in this folder; click Try again any time to give the repair one more go.")
    if "picture" in low and ("clock says" in low or "came out" in low):       # E95: a clip shorter than planned
        return ("The picture came out a fraction of a second shorter than the sound, so the editor refused to publish it.", "The editor repairs this itself; if you still see this, click Try again.")
    if "splice" in low or "segment " in low:                  # 2026-10-23: a splice error quotes the segment ({'transcript': ''}) and read as «could not be transcribed»
        return ("The cut could not be joined: a bug in the editor, not in your recording.", "The editor tries to repair this itself; click Try again to give it one more go.")
    if "whisper" in low or "transcribe" in low or "transcription" in low:
        return ("The speech could not be transcribed.", "Click Try again.")
    return ("Something broke inside the editor, not in your recording.", "The editor tries to repair this itself; click Try again to give it one more go.")


def _argv_for_resume():
    """the run's own arguments, with the job name always present, as the resume command needs them"""
    argv = list(sys.argv[1:])
    if JOB_NOW[0] and JOB_NOW[0] not in argv:
        argv.append(JOB_NOW[0])
    return argv


def _auto_retry(stage, why):
    """her 2026-10-26: a stop that a second try can fix is tried again by itself, never shown to her. Up to 2 more tries, from the stamps (--from stripped, so finished stages
    are not redone); not for what needs a person (credits, disk, battery, a login) or a gate's verdict; and never when the SAME stage failed with the SAME words twice
    (that is a bug: another try only wastes 5 minutes). Returns only when it did NOT retry."""
    job = JOB_NOW[0]
    attempt = int(os.environ.get("SKOOL_ATTEMPT", "1"))
    if not job or attempt > SC.MAX_AUTO_RETRIES or not SC.is_retryable(why):
        return
    sig = SC.failure_signature(stage, why)
    if SC.read_failure(job).get("signature") == sig:
        return
    what, _ = plain_words("a stage", why)
    SC.write_failure(job, {"job": job, "stage_plain": stage, "technical": str(why)[:600], "signature": sig, "argv": _argv_for_resume(), "attempt": attempt,
                           "time": time.strftime("%H:%M:%S"), "state": "retrying"})
    STAGE_NOW[0] = None
    write_status(job, f"RETRYING {attempt}/{SC.MAX_AUTO_RETRIES}: it stopped while {stage} ({what[:90]}) · starting again by itself in 30 s, finished steps are kept")
    time.sleep(30)
    os.environ["SKOOL_ATTEMPT"] = str(attempt + 1)
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *SC.strip_resume_args(_argv_for_resume())])


def _resume_from(stage, why):
    """E98: after a repair the lane starts again by itself from the earliest stage the repair touched (stamps before it are kept); never returns"""
    job = JOB_NOW[0]
    os.environ["SKOOL_HEALED"] = str(int(os.environ.get("SKOOL_HEALED", "0")) + 1)
    STAGE_NOW[0] = None
    write_status(job, f"RETRYING: repaired by the editor itself ({why[:110]}) · starting again" + (f" from «{stage}»" if stage else "") + ", finished steps are kept")
    argv = SC.strip_resume_args(_argv_for_resume()) + (["--from", stage] if stage else [])
    sys.stdout.flush(); sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *argv])


def _heal_crash(stage, why):
    """E98: a crash two plain retries did not cure goes to the repair agent (an engine bug, a data oddity). Not for what only a person can change (credits, a login, disk, the file).
    Returns only when the agent could not fix it; then the stop says so."""
    job = JOB_NOW[0]
    if not job or SC.needs_person(why) or int(os.environ.get("SKOOL_HEALED", "0")) >= SH.MAX_HEALS:
        return
    try:
        res = SH.heal(ROOT / "projects" / job, str(stage), [f"the run crashed: {str(why)[:500]}"], Log(ROOT / "projects" / job), status=lambda t: write_status(job, t))
        if res["ok"]:
            _resume_from(res["resume_from"], res["summary"] or "the crash was repaired")
    except SystemExit:
        raise
    except Exception as e:
        print(f"heal: could not run ({type(e).__name__}: {e})", file=sys.stderr)


def _stop_notice(where, why):
    """every stop, whatever the stage: review/FAILURE.json (what, where, the resume command), a notification and a window in plain words with
    [Try again] [Close] (shown by skool-retry.py, a SEPARATE process: this one ends at once and frees the build lock, so Retry is never refused);
    the technical line goes to run.log"""
    why = re.sub(r"\s+", " ", str(why)).strip()
    what, todo = plain_words(where, why)
    stage = STAGE_NOW[0] or ("starting up" if where in ("a stage", "", None) else where)
    job = JOB_NOW[0] or "the last job"
    rec = {"job": job, "stage_plain": stage, "what": what, "todo": todo, "technical": why[:600], "signature": SC.failure_signature(stage, why), "argv": _argv_for_resume(),
           "attempt": int(os.environ.get("SKOOL_ATTEMPT", "1")), "time": time.strftime("%H:%M:%S"), "state": "stopped",
           "kind": "gate" if "blocker" in why.lower() else "crash"}
    SC.write_failure(job, rec)
    STAGE_NOW[0] = None                                            # 2026-10-17: the heartbeat kept writing «working: deciding the cut» for 4.7 h over the STOPPED line while the dialog waited
    if os.environ.get("SKOOL_QUIET"):                              # a Claude session drives the lane (explainer-video-gabriela's cut, 2026-11-02): it reads review/FAILURE.json and repairs; her screen gets no dialog, sound or ⚠️ (a retry-or-paste box sat 15 min on her screen)
        return
    notify("Edit for Skool stopped", f"{what[:100]} Click the ⚠️ in the menu bar: Try again.", window=False, sound=True)
    write_status(job, f"STOPPED: {what[:200]} [at: {stage}]")
    try:                                                           # the window lives in its own process; this one ends now
        subprocess.Popen([sys.executable, str(ROOT / "workflows/skool-retry.py"), job, "--dialog"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            if "did NOT start" not in str(e):
                if isinstance(e.code, str):                        # a message = a failure; an int = a deliberate stop (a gate), never retried
                    _auto_retry(STAGE_NOW[0] or "a stage", e)      # returns only when a retry cannot help
                    _heal_crash(STAGE_NOW[0] or "a stage", e)      # E98: then the repair agent; returns only when it could not
                _stop_notice("a stage", e)
        raise
    except Exception as e:
        import traceback; traceback.print_exc()                    # the full trace into run.log: the notice only carries the last line
        _auto_retry(STAGE_NOW[0] or "a stage", f"{type(e).__name__}: {e}")
        _heal_crash(STAGE_NOW[0] or "a stage", f"{type(e).__name__}: {e}")
        _stop_notice("a stage", f"{type(e).__name__}: {e}")
        raise
