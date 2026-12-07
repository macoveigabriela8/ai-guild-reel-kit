#!/usr/bin/env bash
# splice.sh — cuts + concatenates clips per cuts.json
# usage: splice.sh <job_dir>
# reads:  /tmp/video-editor/<job-name>/cuts.json
# writes: projects/<job-name>/outputs/<job-name>.mp4

set -euo pipefail

# Python launcher, probed by RUNNING it: macOS/Linux have `python3`; Windows installs it
# as `python` (and ships a fake `python3` Store stub that only opens the Microsoft Store,
# which `command -v` can't see through).
PY=python3; "$PY" -c '' 2>/dev/null || PY=python
# Windows pipes default python stdio to cp1252, which can't encode the ⚠/→/✓ glyphs the
# pipeline's status lines use; export-transcript.py died mid-splice on a real job
# (2026-08-13). UTF-8 mode fixes stdio AND default open() encoding; no-op on macOS/Linux.
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

JOB_DIR="${1:?usage: splice.sh <job_dir>}"
JOB_DIR="$(cd "$JOB_DIR" && pwd)"
JOB_NAME="$(basename "$JOB_DIR")"
WORK="/tmp/video-editor/$JOB_NAME"
MEDIA_DIR="$JOB_DIR"
[ -d "$JOB_DIR/raw" ] && MEDIA_DIR="$JOB_DIR/raw"
OUT="$JOB_DIR/outputs"
CUTS="$WORK/cuts.json"
mkdir -p "$WORK" "$OUT"

[ -f "$CUTS" ] || { echo "missing $CUTS" >&2; exit 1; }

# EDL OVERWRITE GUARD. This splice ends by copying the EDL it spliced over transcript/cuts.json. When that file
# changed after the last splice (cut-audit.py --promote, live-edl.py --write, a hand edit) and the /tmp EDL is not
# that file, the copy would silently replace the newer cut with a stale one. The stamp lives in the job folder
# (transcript/cuts.splice.sha1), never in /tmp: polish-boundaries.py deletes cuts.snapped.json.
sha1_of() {
  if command -v shasum >/dev/null 2>&1; then shasum -a 1 "$1" | cut -d' ' -f1
  else "$PY" -c 'import hashlib,sys; print(hashlib.sha1(open(sys.argv[1],"rb").read()).hexdigest())' "$1"; fi
}
JOB_EDL="$JOB_DIR/transcript/cuts.json"; STAMP="$JOB_DIR/transcript/cuts.splice.sha1"
if [ -f "$JOB_EDL" ] && [ -f "$STAMP" ] && [ "$(sha1_of "$JOB_EDL")" != "$(cat "$STAMP")" ] \
   && ! cmp -s "$WORK/cuts.json" "$JOB_EDL"; then
  echo "[splice] ✗ transcript/cuts.json was written after the last splice (cut-audit --promote, live-edl --write or a" >&2
  echo "    hand edit): cp it to $WORK/cuts.json first, or this splice would overwrite it." >&2
  echo "    job EDL: $JOB_EDL" >&2
  echo "    /tmp EDL: $WORK/cuts.json" >&2
  exit 2
fi

# BOUNDARY REFINE — measured onset/offset dial-in (refine-cuts.py). WhisperX word
# START timestamps run ~50-100 ms late vs the real acoustic attack, so cuts authored
# at word.start-minus-pad still land INSIDE the word and clip its onset (a real job
# shipped a sentence-opening word with its first 48 ms missing); word ENDS run
# early the same way and clip decays. The refiner measures each chosen word's
# acoustic edge on the raw audio (5 ms RMS envelope) and moves the cut just outside
# it — in = onset−40 ms, out = offset+50 ms — clamped inside the local gap so it can
# never cross an adjacent word. Cut CHOICE stays Claude's; this only dials the
# boundary of the word already chosen (never snapping a cut to the nearest silence —
# the "don't auto-snap to silence" gotcha still stands). REFINE=0 skips the pass;
# "no_refine": true on a segment skips just that segment.
WORDS_SRC="$JOB_DIR/transcript/words.json"; [ -f "$WORDS_SRC" ] || WORDS_SRC="$WORK/words.json"
if [ "${REFINE:-1}" != "0" ] && [ -f "$WORDS_SRC" ]; then
  if "$PY" "$(dirname "$0")/refine-cuts.py" "$MEDIA_DIR" "$WORDS_SRC" "$CUTS" "$WORK/cuts.refined.json"; then
    CUTS="$WORK/cuts.refined.json"
  else
    echo "[splice] ⚠ refine-cuts failed — splicing authored cuts.json unrefined" >&2
  fi
fi

# cuts.json schema:
# { "segments": [ { "clip": "clip-01.mov", "start": 1.2, "end": 4.8 }, ... ] }

# SINGLE-PASS CLEAN SPLICE — cut + concat happen in ONE ffmpeg filtergraph, and the audio
# polish (static gain → hard limiter) is applied exactly ONCE to the assembled track, then
# encoded to AAC exactly ONCE. This is the "cut from raw, master once at the end" order:
#   • Audio rides through the cut LOSSLESS (PCM in the filtergraph) — NEVER encoded per-segment.
#     The old approach encoded each segment to AAC, copy-concatenated those AAC chunks (each join
#     splices in ~1024+ samples of AAC encoder priming = a tiny CLICK at every cut), then encoded
#     AAC a 2nd time. Two lossy generations + a click per boundary on pristine PCM source audio.
#     Processing per-segment before assembly is the bug; processing once after assembly is the fix.
#   • A/V stay LOCKED by construction: video and audio are trimmed from the SAME in/out points in
#     the same graph and concatenated together — no independent rebuild that could drift.
#   • trim/setpts rebases the first frame to pts 0 (no empty edit / QuickTime black-flash), verified.
#
# Audio chain — STATIC gain + hard limiter (your Premiere move). NOT loudnorm: single-pass
#   loudnorm runs DYNAMIC (rides gain over time) and PUMPS. This is static + transparent: constant
#   +AMPLIFY_DB gain, peaks brickwalled at −6 dBFS, zero time-varying leveling. Raw record level is
#   ~−30 dB mean, which is what the gain is calibrated against. `level=disabled` is REQUIRED —
#   alimiter's auto-level defaults ON and re-normalizes loud (clips to +TP / crushes LRA);
#   limit=0.501 = −6 dBFS. AMPLIFY_DB is the only loudness knob and, unset, it is MEASURED:
#   workflows/voice-gain.py puts the raw's kept speech at −17 LUFS integrated pre-limiter (locked
#   2026-09-03 off your-job, where +15 was perfect — you like the limiter working hard,
#   which reverses the 2026-06-28 "+15 too hard" call). AMPLIFY_DB overrides it, which is a DEVIATION
#   from the locked measurement: stated in the report and written into RUN.md, never a way round a
#   failed measurement (LANES.md § step 3 owns the rule).
"$PY" - "$MEDIA_DIR" "$CUTS" "$OUT/${JOB_NAME}.mp4" "$JOB_DIR" "$(cd "$(dirname "$0")/../../../.." && pwd)" <<'PY'
import json, os, sys, subprocess, platform
media_dir, cuts_path, out_path, job_dir, repo = sys.argv[1:]
amp = os.environ.get("AMPLIFY_DB")
if not amp and os.environ.get("RENDER", "1") == "0":
    amp = "0"   # EDL-only mode never renders, so the gain is never applied here; step 3 measures its own
if not amp:
    # the measured gain (kept speech -> -17 LUFS pre-limiter); a failure here is loud, never a silent +10.
    # Resolved from the REPO root, not the cuts path: cuts live in /tmp/video-editor/<job>/ (2026-09-03 fix).
    # Measured on the EDL this splice renders (--edl: the refined one when refine ran), never on a
    # transcript/cuts.json from an earlier splice, or missing on a first one (a fresh clipper clip).
    vg = os.path.join(repo, "workflows", "voice-gain.py")
    r = subprocess.run(["uv", "run", vg, job_dir, "--json", "--edl", cuts_path], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("voice-gain.py failed - FIX it; AMPLIFY_DB overrides the locked measurement "
                         "and must be announced:\n" + (r.stderr or r.stdout))
    amp = str(json.loads(r.stdout)["gain_db"])
    print(f"[splice] AMPLIFY_DB measured: {amp} dB (voice-gain.py)")
with open(cuts_path) as f:
    segs = json.load(f)["segments"]
if not segs:
    raise SystemExit("cuts.json has no segments")

# One -i per unique clip; segments reference the right input index.
inputs, idx = [], {}
tracks = {}   # input index -> the audio track that ships her voice (ONE VOICE CHAIN, her rule 2026-11-08)


def voice_chain(p, spans=None):
    """workflows/voice_chain.py measures every audio track of an OBS raw (the first one is the Samson file, which jumps in time),
    picks the clean one and, with `spans` ([[a, b], ...] of this raw), the filter that puts each kept span on the timing track's
    clock (OBS can sit a frame off and even STEP mid-take: the Grok Bot intro, -40 ms then 0). A stop (every track jumps, no proof
    of where the track lines up, a span that holds a step) stops the splice: never a silent fallback to the first track."""
    cmd = ["uv", "run", "--quiet", os.path.join(repo, "workflows", "voice_chain.py"), "track", p, "--job", job_dir]
    if spans is not None:
        sp = os.path.join(os.path.dirname(os.path.abspath(cuts_path)), f"voice-spans-{idx[p]}.json")
        with open(sp, "w") as f:
            json.dump(spans, f)
        cmd += ["--segs", sp]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if spans is None:
        for line in (r.stderr or "").strip().splitlines()[-3:]:
            print(f"[splice] {line}", file=sys.stderr)
    if r.returncode:
        raise SystemExit(f"[splice] ✗ voice track of {os.path.basename(p)}: {(r.stderr or r.stdout).strip()[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def voice_track(p):
    """the audio track of raw p that ships her voice: one audio stream = track 0, nothing measured"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode:                                   # a failed probe is never «one stream» (Sol r2 #5)
        raise SystemExit(f"✗ voice track: ffprobe failed on {p}: {r.stderr.strip()[-200:]}")
    n = r.stdout.split()
    return (0, False) if len(n) <= 1 else (int(voice_chain(p)["track"]), True)


def input_index(clip):
    p = clip if os.path.isabs(clip) else os.path.join(media_dir, clip)
    if not os.path.exists(p):
        raise SystemExit(f"clip not found: {p}")
    if p not in idx:
        idx[p] = len(inputs); inputs.append(p); tracks[idx[p]] = voice_track(p)
    return idx[p]

# FRAME-GRID SNAP — the silence-gap fix. Video trim keeps whole frames while atrim cuts
# sample-exact, so un-snapped fractional cut times give every segment a video duration up
# to ±1 frame different from its audio duration. concat (v=1:a=1) then pads the shorter
# audio with DIGITAL ZEROS at each joint — measured +120 ms of inserted silence across one
# real 16-segment job: audible room-tone dropouts, extra click edges, and a progressive
# timeline stretch that desyncs the transcript/captions (the long-standing "render cut
# drift"). Snapping every boundary to the video frame grid makes video and audio durations
# IDENTICAL per segment: concat pads nothing, joints are pure (faded) butt-joins, and the
# output timeline equals the snapped cuts.json exactly.
STD_RATES = ((24000, 1001), (24, 1), (25, 1), (30000, 1001), (30, 1), (48000, 1001), (48, 1), (50, 1), (60000, 1001),
             (60, 1), (100, 1), (120000, 1001), (120, 1))


def video_fps(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=r_frame_rate,avg_frame_rate", "-of", "json", path], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True).stdout
    # json, not csv: iPhone .MOV footage carries stream side data, which the csv writer emits as extra
    # elements/rows ("30000/1001," with a trailing comma crashed int() once, 2026-08-13, real job)
    st = json.loads(out or "{}").get("streams", [{}])[0]
    num, den = (int(x) for x in st["r_frame_rate"].split("/"))
    try:
        an, ad = (int(x) for x in st.get("avg_frame_rate", "0/0").split("/"))
        avg = an / ad
    except (ValueError, ZeroDivisionError):
        avg = 0.0
    # The grid below snaps every boundary AND conforms the stream to it (fps=), so a nonsense r_frame_rate would
    # multiply frames: a heavily jittered test file read r 30000/1 and a 0.3 s segment rendered 9000 frames
    # (2026-09-27). Only a nominal rate that is BOTH off every standard rate and not backed by the average (off by more
    # than 2%) gives way to the standard rate nearest the average: a QuickTime screen recording at r 60/1 whose static
    # stretches write fewer frames (avg 30) keeps its 60 grid, a 15 fps capture keeps 15, and a phone take's r
    # 30000/1001 against avg 29.977 stays as it is.
    std = any(abs(num / den - a / b) < 1e-3 for a, b in STD_RATES)
    if avg > 0 and not std and abs(num / den - avg) / avg > 0.02:
        sn, sd = min(STD_RATES, key=lambda r: abs(r[0] / r[1] - avg))
        print(f"[splice] ⚠ {os.path.basename(path)}: r_frame_rate {num}/{den} is not backed by its average "
              f"{avg:.3f} fps: the grid is {sn}/{sd}", file=sys.stderr)
        return sn, sd
    return num, den

_END_CACHE = {}


def usable_end(path, fn, fd, track=0):
    """the last second BOTH streams of a clip can serve, floored to the frame grid. A cut that ends later cannot be rendered to its planned length: the picture comes
    out short and every layer laid on the cut clock (captions, graphics, the voice) drifts by the difference (2026-10-26, influencer-studio: an end 0.24 s past a
    589.40 s clip stopped a Skool run). A segment end past it is held at the end of the file and said out loud."""
    if (path, track) not in _END_CACHE:
        ends = []
        for sel in ("v:0", f"a:{track}"):            # the audio track the cut ships (voice_track), not always the first
            out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", sel, "-show_entries", "stream=duration", "-of", "csv=p=0", path], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True).stdout.strip().splitlines()
            try:
                d = float(out[0])
                if d > 0:
                    ends.append(d)
            except (ValueError, IndexError):
                pass
        _END_CACHE[(path, track)] = (int(min(ends) * fn / fd + 1e-6) * fd / fn) if ends else float("inf")
    return _END_CACHE[(path, track)]


parts, vlabels, spans_of = [], [], {}
# Joint treatment: J-CUT CROSSFADES, not fades-to-zero. A butt-splice clicks whenever a
# joint misses a zero crossing (measured 1-sample jumps up to ~80x local signal), but
# fading each edge down to silence trades the click for a ~20 ms ROOM-TONE HOLE at every
# joint — measured 8-13 dB ambience dips, still audible on headphones. The editorial fix:
# each segment's AUDIO runs XF seconds PAST its video cut (real continuing room tone from
# the raw) and equal-power crossfades into the next segment's head. Ambience never dips,
# a step discontinuity is impossible, and the chain arithmetic keeps timing exact:
# sum((dur_i + XF)) - (n-1)*XF == sum(dur_i) == video duration. The rising head gain also
# softens mouth/lip transients that sit a few ms after cut-ins (word starts run late vs
# acoustic onsets). This is part of the CUT (a DAW's auto-crossfade), NOT per-segment
# mastering — the gain->limiter->encode chain still runs exactly once on the whole track.
XF = 0.015          # default crossfade at each joint (min word padding ~31 ms, speech untouched)
EDGE = 0.005        # tiny fade from/to silence at the very start and end of the file
# Per-joint override: a segment may carry "xfade": <seconds> in cuts.json — the crossfade
# INTO that segment uses it instead of XF. Use when a cut-in clips an already-in-progress
# acoustic onset (word attacks often start tens of ms before the word timestamp): a longer
# ramp (e.g. 0.06) rebuilds a natural attack without moving the timeline.
def xf_into(i):
    return float(segs[i].get("xfade", XF)) if 0 < i < len(segs) else 0.0
max_shift = 0.0
n = len(segs)
for i, seg in enumerate(segs):
    a, b = float(seg["start"]), float(seg["end"])
    if b <= a:
        raise SystemExit(f"segment {i} has end <= start: {seg}")
    k = input_index(seg["clip"])
    fn, fd = video_fps(inputs[k])
    sa = round(a * fn / fd) * fd / fn
    sb = round(b * fn / fd) * fd / fn
    if sb <= sa:
        sb = sa + fd / fn
    lim = usable_end(inputs[k], fn, fd, tracks[k][0])
    if sb > lim + 1e-6:
        print(f"[splice] ⚠ segment {i} ends at {sb:.3f} s but {seg['clip']} ends at {lim:.3f} s: the end is held at the end of the file", file=sys.stderr)
        sb = lim
        if sb <= sa:
            raise SystemExit(f"segment {i} starts at {sa:.3f} s, after the end of {seg['clip']} ({lim:.3f} s): {seg}")
    max_shift = max(max_shift, abs(sa - a), abs(sb - b))
    seg["start"], seg["end"] = a, b = sa, sb
    # CONFORM to the nominal grid BEFORE the trim: an iPhone .MOV is variable frame rate (avg 29.988 against a
    # 30000/1001 r_frame_rate), so a time trim straight off the stream kept one frame too many or too few at some
    # joints and the flat cut's V1 cuts landed a frame off the EDL (2 of 6 on a real job, 2026-09-27; the flash scan
    # of the chat-only composite caught it). fps= puts every frame on the grid the boundaries were snapped to.
    parts.append(f"[{k}:v]fps={fn}/{fd},trim={a}:{b},setpts=PTS-STARTPTS[v{i}]")
    ext = xf_into(i + 1) if i < n - 1 else 0.0   # tail extension feeds the next joint's crossfade
    edge = ""
    if i == 0:
        edge += f",afade=t=in:st=0:d={EDGE}"
    if i == n - 1:
        edge += f",afade=t=out:st={max(0.0, (b - a) - EDGE):.6f}:d={EDGE}"
    parts.append(f"[{k}:a:{tracks[k][0]}]@PRE{i}@atrim={a}:{b + ext},asetpts=PTS-STARTPTS,aresample=48000:ochl=stereo{edge}[a{i}]")
    spans_of.setdefault(k, []).append((i, a, b + ext))
    vlabels.append(f"[v{i}]")
# each kept span's shift onto the timing track's clock, one call per measured raw (ONE VOICE CHAIN, her rule 2026-11-08)
for k, sp in spans_of.items():
    pre = voice_chain(inputs[k], [[a, b] for _, a, b in sp])["pre"] if tracks[k][1] else [""] * len(sp)
    for (i, _, _), f in zip(sp, pre):
        parts = [x.replace(f"@PRE{i}@", f, 1) if f"@PRE{i}@" in x else x for x in parts]
if any("@PRE" in x for x in parts):
    raise SystemExit("[splice] internal: a kept span has no voice shift")
parts.append("".join(vlabels) + f"concat=n={n}:v=1:a=0[vc]")
cur = "a0"
for i in range(1, n):
    nxt = "ac" if i == n - 1 else f"ax{i}"
    parts.append(f"[{cur}][a{i}]acrossfade=d={xf_into(i)}:c1=qsin:c2=qsin[{nxt}]")
    cur = nxt
if n == 1:
    parts.append("[a0]anull[ac]")
# latency=1: alimiter's 5 ms lookahead otherwise delays the audio 239 samples relative
# to video (measured) — compensation keeps A/V aligned by construction.
parts.append(f"[ac]volume={amp}dB,"
             "alimiter=level_in=1:level_out=1:limit=0.501:attack=5:release=50:level=disabled:latency=1[ao]")
fc = ";".join(parts)

# Video encoder, cross-platform: Apple's hardware encoder (videotoolbox) on macOS for speed;
# libx264 everywhere else (Windows/Linux) — always present in any ffmpeg build, no GPU needed.
# CRF 18 is visually ≈ the 8 Mbps videotoolbox target for a talking-head source.
if platform.system() == "Darwin":
    venc = ["-c:v", "h264_videotoolbox", "-b:v", "8M"]
else:
    venc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]

# NO-DUPLICATE-FRAMES GUARD. Two boundaries of one joint are measured independently
# (refine-cuts.py) and can cross, which lays the same source frames down twice — a
# 1-15 frame stutter that is invisible in every per-segment check (each segment is
# individually fine; only the PAIR is wrong) and that propagates into the flat render
# AND every EDL replay downstream. refine-cuts.py resolves joints pairwise now, but the
# EDL can also be hand-authored or come in with REFINE=0, so the invariant is asserted
# HERE, on the exact times that ship, after the snap. Fail loud: a stutter that reaches
# a timeline costs a rebuild, and on a hand-edited timeline there is no clean rebuild.
bad = []
for i in range(len(segs) - 1):
    x, y = segs[i], segs[i + 1]
    if os.path.basename(x["clip"]) != os.path.basename(y["clip"]):
        continue
    if x["start"] < y["start"] < x["end"]:
        xn, xd = video_fps(inputs[input_index(x["clip"])])
        bad.append((i, x["end"], y["start"], xn / xd))
if bad:
    lines = "\n".join(
        f"    seg{i} ends {e:.3f} but seg{i + 1} starts {s:.3f} "
        f"— {(e - s) * 1000:.0f} ms ({(e - s) * r:.1f} frames) played twice"
        for i, e, s, r in bad)
    raise SystemExit(
        f"[splice] ABORT — {len(bad)} joint(s) reuse the same source frames:\n{lines}\n"
        "    Overlapping segments duplicate footage at the cut and read as a stutter.\n"
        "    A continuous split (nothing removed between two segments) must share ONE\n"
        "    boundary time, not a padded end AND a padded start. Fix cuts.json, or let\n"
        "    refine-cuts.py resolve it (this ran with REFINE=0, or BOTH sides of the\n"
        "    joint are no_refine-pinned — joint resolution never moves a pinned boundary).")

# persist the SNAPPED cut times — the canonical EDL and the caption transcript must
# describe the timeline that actually shipped, not the pre-snap request.
snapped = os.path.join(os.path.dirname(cuts_path), "cuts.snapped.json")
with open(snapped, "w") as f:
    json.dump({"segments": segs}, f, indent=1)
print(f"[splice] frame-grid snap: max boundary shift {max_shift*1000:.1f} ms -> {snapped}",
      file=sys.stderr)

# RENDER=0 — EDL-only mode (every app finish: Premiere, Resolve, CapCut — and the FIRST
# splice on any lane, chat-only included): the timeline replay + canonical transcript need
# only the refined/snapped EDL, so skip the flat render entirely.
if os.environ.get("RENDER", "1") == "0":
    print("[splice] RENDER=0 — EDL-only: skipping the flat render", file=sys.stderr)
    sys.exit(0)

cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
for p in inputs:
    cmd += ["-i", p]
cmd += ["-filter_complex", fc, "-map", "[vc]", "-map", "[ao]",
        *venc,
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
        "-video_track_timescale", "90000", "-movflags", "+faststart",
        out_path]
sys.exit(subprocess.run(cmd).returncode)
PY

if [ "${RENDER:-1}" != "0" ]; then
  echo "[splice] wrote $OUT/${JOB_NAME}.mp4" >&2
  ffprobe </dev/null -hide_banner -loglevel error -show_entries format=duration -of default=nw=1:nk=1 "$OUT/${JOB_NAME}.mp4"
fi

# Persist the EDL durably alongside the canonical raw-timeline transcript.
# cuts.json otherwise lives only in /tmp (macOS clears it). The `premiere-pro`
# app-finish replay rebuilds the cut as separate timeline clips FROM this EDL, so it must
# survive past this session — same raw-timeline domain as transcript/words.json.
mkdir -p "$JOB_DIR/transcript"
# the frame-snapped EDL is the canonical one — it describes the timeline that shipped
EDL="$WORK/cuts.snapped.json"; [ -f "$EDL" ] || EDL="$CUTS"
cp "$EDL" "$JOB_DIR/transcript/cuts.json" \
  && echo "[splice] persisted EDL (frame-snapped) → $JOB_DIR/transcript/cuts.json" >&2
sha1_of "$JOB_DIR/transcript/cuts.json" > "$STAMP"     # the EDL this splice wrote: the guard above reads it

# Derive the cut-aligned caption transcript from the SAME large-v3 words — no re-transcription.
# The locked caption presets + graphics-plan consume this instead of running their own whisper.
WORDS="$JOB_DIR/transcript/words.json"; [ -f "$WORDS" ] || WORDS="$WORK/words.json"
if [ -f "$WORDS" ]; then
  "$PY" "$(dirname "$0")/export-transcript.py" "$WORDS" "$EDL" "$OUT/${JOB_NAME}.transcript.json" >&2 \
    && echo "[splice] derived caption transcript → $OUT/${JOB_NAME}.transcript.json" >&2
fi

# Audio self-check: joint declick verification + limiter-pressure report (advisory).
# Needs the rendered file — skipped in EDL-only mode.
if [ "${RENDER:-1}" != "0" ]; then
  "$PY" "$(dirname "$0")/audio-qa.py" "$JOB_DIR" >&2 || true
fi
