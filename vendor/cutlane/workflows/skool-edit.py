#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "soundfile", "pillow", "scipy"]
# ///
"""skool-edit.py — ONE command, raw(s) -> a finished Skool video (edit-skool-video, P4). No question asked, no human step.

  uv run workflows/skool-edit.py <job> [--raw a.mp4 --raw b.mp4 ...] [--lane screen|talk] [--brief brief.md] [--model opus] [--no-sting] [--from <stage>]

Delivers BOTH in the same run (never waits for her approval of the cut):
  ~/Downloads/<job>-ROUGH-CUT.mp4        the cut with its voice, no graphics (the editorial cut is the most important part: she can judge it first)
  ~/Downloads/<job>-SKOOL-1080p.mp4      the finished video (hook, graphics, cards, bed, v2 sting), 1080p
  projects/<job>/review/REPORT.md        FIRST LINE = the verdict: `BLOCKERS: none` or the list; then the timing table, the three reads, the cost

Stages (each writes review/stamps/<name>.json: a re-run resumes where it stopped; `--from <stage>` forces from there):
  preflight  AC power (a warning, never a refusal), disk >= 30 GB (hard stop), tools
  intake     clone the raw(s) into raw/ (`cp -c -p`, a zero-space APFS clone; the original is never touched), audio-pts check
  transcribe WhisperX large-v3 + word alignment (rough-cut/transcribe.sh), once per video
  cut        skool-cut.py: deterministic retake clusters -> ONE editorial Claude call -> fresh-eyes read -> cuts.json -> VAD-window re-hear
  splice     RENDER=0 splice.sh (refine to the acoustic word edge, frame snap, the cut-clock transcript), cut-edge-audit --fix --gaps, splice again pinned
  render     picture (ONE ffmpeg pass from the raw 4K to 1080p, the hook snap-zoom taken from the 4K) || audio (the splice crossfade chain, lossless)
  voice      Auphonic (4-min timeout) -> falls back to the static voice-gain chain, stated in the report; talk lane: Autumn-Rec709 grade is applied in render
  spec       skool-spec.py (ONE Claude call, the fixed Skool menu, the validator) -- runs while render/voice run
  readback   an independent ASR of the delivered audio: every joint's words whole, no repeat, no fragment
  finish     skool-finish.py (overlays, cards, bed, sfx, sting)
  deliver    the two files above + the contact sheet + the report
"""
import argparse, json, os, re, shutil, subprocess, sys, time, difflib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, run, duration, job_dir, stamp, Log, probe, norm_word, clamp_overlaps  # noqa: E402

STAGES = ["preflight", "intake", "transcribe", "hear", "cut", "splice", "render", "voice", "spec", "readback", "rehear", "finish", "deliver"]
SCR = ROOT / ".claude/skills/rough-cut/scripts"
VSCR = ROOT / ".claude/skills/edit-vertical-short-real-broll/scripts"
FPS = 25
LUT = ROOT / "assets/luts/rec709/Autumn-Rec709.cube"
MAX_REPAIR_ROUNDS = 0          # 2026-10-15: 0 = no repair re-render (dead air / pacing are cut at EDL time by skool-edges.py); was 1: a repair round re-runs splice -> render -> voice -> mask -> read-back (+6 min); a better first cut makes it rare (her 10-minute budget)
DOWNLOADS = Path(os.environ.get("VE_EXPORT_DIR", str(Path.home() / "Downloads")))


class Timer:
    def __init__(self):
        self.rows, self.t0 = [], time.time()

    def stage(self, name):
        return _Stage(self, name)


class _Stage:
    def __init__(self, tm, name):
        self.tm, self.name = tm, name

    def __enter__(self):
        self.t = time.time(); return self

    def __exit__(self, *a):
        self.tm.rows.append((self.name, round(time.time() - self.t, 1)))


class LoadSampler:
    """MEASURES, never asks (her rule: zero manual work). Every 20 s: the load average and the CPU of every process that is NOT part of this run (its own children are excluded by ancestry).
    2026-10-15: the same render took 73 s alone and 417 s inside a run and nobody could say why; now the cause is in review/load-samples.jsonl and the report."""
    def __init__(self, J):
        self.f, self.rows, self.stop_ = J / "review/load-samples.jsonl", [], False
        self.th = None

    @staticmethod
    def others():
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,pcpu=,comm="], capture_output=True, text=True).stdout.splitlines()
        procs, kids = {}, {}
        for l in out:
            parts = l.split(None, 3)
            if len(parts) < 4:
                continue
            pid, ppid, cpu, comm = int(parts[0]), int(parts[1]), float(parts[2]), parts[3]
            procs[pid] = (cpu, comm); kids.setdefault(ppid, []).append(pid)
        mine, todo = set(), [os.getpid()]
        while todo:
            q = todo.pop()
            if q in mine:
                continue
            mine.add(q); todo += kids.get(q, [])
        res = {}
        for pid, (cpu, comm) in procs.items():
            if pid in mine or comm.endswith(("/ps", "/WindowServer")) or cpu < 5:
                continue
            nm = comm.split("/")[-1] if "/Contents/" not in comm else comm.split("/")[-1]
            m = re.search(r"/([^/]+)\.app/", comm)
            res[m.group(1) if m else nm] = res.get(m.group(1) if m else nm, 0.0) + cpu
        return os.getloadavg()[0], res

    def snap(self, stage=""):
        try:
            ld, oth = self.others()
            row = {"t": round(time.time()), "load": round(ld, 1), "others": {k: round(v) for k, v in sorted(oth.items(), key=lambda kv: -kv[1])[:4]}}
            self.rows.append(row)
            with open(self.f, "a") as fh:
                fh.write(json.dumps(row) + "\n")
            return row
        except Exception:
            return None

    def start(self):
        import threading
        def loop():
            while not self.stop_:
                self.snap(); time.sleep(20)
        self.th = threading.Thread(target=loop, daemon=True); self.th.start()

    def summary(self):
        if not self.rows:
            return ""
        agg = {}
        for r in self.rows:
            for k, v in r["others"].items():
                agg.setdefault(k, []).append(v)
        top = sorted(((sum(v) / len(self.rows), k) for k, v in agg.items()), reverse=True)[:4]
        return f"Mac load (1-min avg) over the run: mean {sum(r['load'] for r in self.rows) / len(self.rows):.1f}, peak {max(r['load'] for r in self.rows):.1f}; busiest OTHER processes, mean CPU %: " + (", ".join(f"{k} {v:.0f}" for v, k in top) or "none above 5 %")


# ------------------------------------------------------------------ stages
def preflight(J, log, rep):
    out = run("pmset", "-g", "batt", check=False)
    ac = "AC Power" in out
    m = re.search(r"(\d+)%", out)
    pct = int(m.group(1)) if m else 100
    if not ac:
        rep["warnings"].append(f"on battery ({pct}%): the run will be ~2x slower; plug in" + (" (below 40%: do it now)" if pct < 40 else ""))
    low = run("pmset", "-g", check=False)
    if re.search(r"lowpowermode\s+1", low):
        rep["warnings"].append("low-power mode is ON: ~2x slower")
    st = os.statvfs(str(J))
    free_gb = st.f_bavail * st.f_frsize / 1e9
    if free_gb < 30:
        raise SystemExit(f"✗ only {free_gb:.0f} GB free (floor 30 GB): free disk first (test jobs to the Trash)")
    for tool in ("ffmpeg", "ffprobe", "uv", "claude", "rsvg-convert"):
        if not shutil.which(tool):
            raise SystemExit(f"✗ {tool} not found")
    try:                                                    # Auphonic credits BEFORE the build: 2026-10-15 it failed at minute 13 and the voice fell back to the static chain
        key = next((l.split("=", 1)[1].strip().strip('"\'') for l in (ROOT / ".env").read_text().splitlines() if l.startswith("AUPHONIC_API_KEY=")), "")
        if key:
            ud = json.loads(run("curl", "-s", "-m", "10", "https://auphonic.com/api/user.json", "-H", f"Authorization: bearer {key}", check=False) or "{}")
            cr_ = ud.get("data", {}).get("credits")
            rep["auphonic_credits_h"] = cr_
            if cr_ is not None and cr_ < 0.4:
                rep["warnings"].append(f"Auphonic has only {cr_:.2f} h of credits left: add credits at auphonic.com soon (the run stops if a recording needs more than you have)")
                log(f"⚠ Auphonic credits {cr_:.2f} h")
    except Exception:
        pass
    try:                                                    # MEASURE, never ask her to close anything: the ETA and the report carry it
        snap = LoadSampler(J).snap()
        if snap:
            log(f"load at start: {snap['load']} (cores {os.cpu_count()}); other busy processes: {snap['others'] or 'none above 5 % CPU'}")
            rep["load_at_start"] = snap
    except Exception:
        pass
    log(f"preflight ok: {'AC' if ac else 'BATTERY'} {pct}%, {free_gb:.0f} GB free")
    return {"ac": ac, "battery_pct": pct, "free_gb": round(free_gb)}


def intake(J, log, raws):
    (J / "raw").mkdir(exist_ok=True)
    got = []
    for r in raws:
        src = Path(r).expanduser()
        dst = J / "raw" / src.name
        if not dst.exists():
            if subprocess.run(["cp", "-c", "-p", str(src), str(dst)]).returncode:
                shutil.copy2(src, dst)
        got.append(dst.name)
    clips = sorted(list((J / "raw").glob("*.mp4")) + list((J / "raw").glob("*.mov")), key=lambda p: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)])
    if not clips:
        raise SystemExit("✗ no raw in raw/ (pass --raw)")
    probs = []
    for c in clips:
        r = subprocess.run(["uv", "run", ROOT / "workflows/audio-pts-repair.py", str(c), "--check"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode == 1:
            probs.append(f"{c.name}: audio slivers missing (audio-pts-repair --check): the voice may drift ahead of the lips; repair before cutting")
    log(f"intake: {[c.name for c in clips]}" + (f"; PTS problems {probs}" if probs else ""))
    return {"clips": [c.name for c in clips], "pts_problems": probs}


def transcribe(J, log):
    if (J / "transcript/words.json").exists():
        log("transcribe: reusing words.json")
        return {"reused": True}
    run(SCR / "transcribe.sh", J)
    return {"reused": False}


def clamp_after_edges(J, log):
    """skool-edges --fix moves an edge to a word's release and pushes a segment END past the START of the next piece it was split from (claude-code-daily-uses 2026-11-05:
    0 overlaps in, 10 out, «a bit.» 394.48-396.08 | 396.08-396.4 became ...-396.116 | 396.08-...: the pinned re-splice aborted, 1-3 frames played twice). The union is the same audio, so
    ONE boundary (skool_common.clamp_overlaps) before the pinned re-splice. -> how many were clamped"""
    cj = J / "transcript/cuts.json"
    cd = json.load(open(cj))
    n = clamp_overlaps(cd["segments"])
    if n:
        json.dump(cd, open(cj, "w"), indent=1)
        log(f"splice: {n} overlap(s) the edge audit made: clamped to one boundary")
    return n


def edl_keys(J):
    """every key of transcript/cuts.json but «segments» («forbid», …)"""
    return {k: v for k, v in json.load(open(J / "transcript/cuts.json")).items() if k != "segments"}


def keep_edl_keys(J, extra):
    """splice.sh persists its frame-snapped EDL as {"segments": …} only: «forbid» went with it, and skool-edges.ensure_lists put back the «thank you ×4» run the repair had
    forbidden (google-flow-jessica 2026-11-09). The other keys go back, and the splice stamp is re-written so the EDL still reads as the one this splice made"""
    cj = J / "transcript/cuts.json"
    cd = json.load(open(cj))
    miss = {k: v for k, v in extra.items() if k not in cd}
    if not miss:
        return False
    cd.update(miss)
    json.dump(cd, open(cj, "w"), indent=1)
    import hashlib
    (J / "transcript/cuts.splice.sha1").write_text(hashlib.sha1(cj.read_bytes()).hexdigest() + "\n")
    return True


def splice(J, log):
    """EDL -> acoustic refine + frame snap + cut-clock transcript; then the edge audit; then a pinned re-splice"""
    work = Path("/tmp/video-editor") / J.name
    work.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(J / "transcript/cuts.json", work / "cuts.json")
    extra = edl_keys(J)
    env = dict(os.environ, RENDER="0", REFINE="0")             # refine-cuts reads typing/click noise as speech and stretched an edge across a 10 s hole: skool-edges (silence-measured) owns the edges
    run(SCR / "splice.sh", J, env=env)
    keep_edl_keys(J, extra)
    rep = {"edge_audit": ""}
    # the strict edge gate: every edge in silence with its words whole; a continuous-speech edge is a BLOCKER (the file is still delivered)
    r = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-edges.py"), str(J), "--fix"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    edge = r.stdout + r.stderr
    (J / "review/edge-audit.txt").write_text(edge)
    rep["edge_audit"] = edge.strip().splitlines()[0] if edge.strip() else ""
    rep["clamped"] = clamp_after_edges(J, log)
    # the audited EDL is pinned: re-splice with REFINE=0 so the snap + transcript describe exactly what ships
    shutil.copyfile(J / "transcript/cuts.json", work / "cuts.json")
    extra = edl_keys(J)
    run(SCR / "splice.sh", J, env=dict(os.environ, RENDER="0", REFINE="0"))
    keep_edl_keys(J, extra)
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    rep["segments"] = len(cuts)
    rep["length_s"] = round(sum(s["end"] - s["start"] for s in cuts), 1)
    rep["continuous_flags"] = [l.strip()[2:] for l in edge.splitlines() if l.startswith("✗")]
    log(f"splice: {rep['segments']} segments, {rep['length_s']} s; edge audit: {rep['edge_audit']}")
    return rep


def voice_track(J, p):
    """the audio track of raw p that ships her voice: workflows/voice_chain.ship_track (her rule ONE VOICE CHAIN 2026-11-08), the
    one picker every lane's cutter shares (splice.sh, the intro's front.py, this file, skool-fast). -> voice_chain.Voice: the cut reads
    «[k:a:{v.track}]{v.pre(a, b)}atrim=a:b», pre = that span's sample-exact shift onto the timing track ("" within 5 ms; OBS can
    step one frame mid-take). Raises SystemExit on a stop."""
    import voice_chain as VC
    return VC.ship(J, p, log=lambda s: print(s, flush=True))


def render(J, log, lane, rep):
    """picture: 4K raw -> 1080p in one pass (concat demuxer with in/outpoints, hardware decode), hook snap-zoom on the first 9 frames from the 4K source.
    audio: the splice crossfade chain (15 ms equal-power joints), lossless, no gain (Auphonic or the static chain follows)"""
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    log(f"render starts: load average {os.getloadavg()[0]:.1f} (a quiet Mac renders a 6.5-min cut in ~75 s; 2026-10-15 it took 417 s under load)")
    B = J / "build"; B.mkdir(exist_ok=True)
    lst = B / "concat.txt"
    base = J / "review/base-1080.mp4"
    sw = probe(J / "raw" / cuts[0]["clip"], "width,height")
    snap = "1+0.4*pow(max(0,1-t/0.36),4)"                     # her hook: 140 % -> 100 % in 9 frames, taken from the 4K source (sharp), not from a 1080p copy
    grade = (f"split=2[ga][gb];[gb]lut3d=file={LUT},eq=saturation=1.2[gg];[ga][gg]blend=all_expr='A*0.2+B*0.8',"
             if lane == "talk" else "")                        # camera footage only: Autumn-Rec709 80 % + saturation 1.2 (the screen lane stays BARE, her rule)

    def seg_cmd(i, s):
        a, b = float(s["start"]), float(s["end"])
        n = int(round((b - a) * FPS))
        out = B / f"seg-{i:03d}.mp4"
        if i == 0:
            fc = (f"[0:v]split=2[a][b];[a]trim=end_frame=9,setpts=PTS-STARTPTS,scale=w='iw*({snap})':h='ih*({snap})':eval=frame,crop={sw['width']}:{sw['height']},scale=1920:1080:flags=lanczos[h];"
                  f"[b]trim=start_frame=9,setpts=PTS-STARTPTS,scale=1920:1080:flags=lanczos[t];[h][t]concat=n=2:v=1:a=0[c0];")
        else:
            fc = "[0:v]scale=1920:1080:flags=lanczos[c0];"
        fc += f"[c0]{grade}format=yuv420p[v]"
        # -ss BEFORE -i is the decoder-level accurate seek (decodes from the keyframe, drops up to the frame): the concat demuxer's inpoint left the
        # GOP's reference frames behind ("Could not find ref with POC", artifacts), measured 2026-10-14
        return ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{a:.4f}", "-i", str(J / "raw" / s["clip"]), "-frames:v", str(n), "-filter_complex", fc, "-map", "[v]",
                "-an", "-c:v", "h264_videotoolbox", "-b:v", "30M", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-r", str(FPS), "-video_track_timescale", "90000", str(out)], out

    from concurrent.futures import ThreadPoolExecutor

    def one(arg):
        i, s = arg
        cmd, out = seg_cmd(i, s)
        r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode or not out.exists():
            raise SystemExit(f"✗ picture segment {i} failed\n{r.stderr[-800:]}")
        return out
    for old in B.glob("seg-*.mp4"):
        old.unlink()
    with ThreadPoolExecutor(3) as ex:
        segfiles = list(ex.map(one, list(enumerate(cuts))))
    with open(lst, "w") as f:
        for p_ in segfiles:
            f.write(f"file '{p_.resolve()}'\n")
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", base)
    # audio chain
    XF, EDGE = 0.015, 0.005
    ins, idx = [], {}
    parts = []
    n = len(cuts)
    tracks = {}
    for i, s in enumerate(cuts):
        p = str((J / "raw" / s["clip"]).resolve())
        if p not in idx:
            idx[p] = len(idx); ins += ["-i", p]; tracks[p] = voice_track(J, p)
        k = idx[p]
        a, b = float(s["start"]), float(s["end"])
        ext = XF if i < n - 1 else 0.0
        edge = (f",afade=t=in:st=0:d={EDGE}" if i == 0 else "") + (f",afade=t=out:st={max(0.0, b - a - EDGE):.6f}:d={EDGE}" if i == n - 1 else "")
        parts.append(f"[{k}:a:{tracks[p].track}]{tracks[p].pre(a, b + ext)}atrim={a}:{b + ext},asetpts=PTS-STARTPTS,aresample=48000:ochl=stereo{edge}[a{i}]")
    (J / "audio").mkdir(exist_ok=True)
    pre = J / "audio/voice-pre.wav"
    # A single acrossfade chain re-copies the whole accumulated audio at every joint (quadratic): 193 segments took 12+ min for 157 s of audio
    # (2026-10-15, skool-2026-10-15-part1). Chain GROUP segments per ffmpeg (parallel), then crossfade the group files: same joints, same maths, ~1 min.
    GROUP = 16
    gfiles = []

    def chain(idxs, dst):
        c = f"a{idxs[0]}"
        keep = [p for p in parts if any(p.endswith(f"[a{i}]") for i in idxs)]
        for i in idxs[1:]:
            nx = f"ax{i}"
            keep.append(f"[{c}][a{i}]acrossfade=d={XF}:c1=qsin:c2=qsin[{nx}]"); c = nx
        keep.append(f"[{c}]anull[ac]")
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *ins, "-filter_complex", ";".join(keep), "-map", "[ac]", "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(dst)]
        r_ = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r_.returncode:
            raise SystemExit(f"✗ audio group render failed\n{r_.stderr[-1500:]}")
        return dst
    groups = [list(range(g, min(g + GROUP, n))) for g in range(0, n, GROUP)]
    with ThreadPoolExecutor(3) as ex:
        gfiles = list(ex.map(lambda gi: chain(gi[1], J / "audio" / f"voice-g{gi[0]:03d}.wav"), enumerate(groups)))
    if len(gfiles) == 1:
        gfiles[0].replace(pre)
    else:
        fp = [f"[{k}:a]anull[g{k}]" for k in range(len(gfiles))]
        c = "g0"
        for k in range(1, len(gfiles)):
            nx = "ac" if k == len(gfiles) - 1 else f"gx{k}"
            fp.append(f"[{c}][g{k}]acrossfade=d={XF}:c1=qsin:c2=qsin[{nx}]"); c = nx
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *sum((["-i", str(g_)] for g_ in gfiles), []), "-filter_complex", ";".join(fp), "-map", "[ac]",
               "-c:a", "pcm_s24le", "-ar", "48000", "-ac", "2", str(pre)]
        ar = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if ar.returncode:
            raise SystemExit(f"✗ audio render failed\n{ar.stderr[-1500:]}")
        for g_ in gfiles:
            g_.unlink(missing_ok=True)
    dv, da = duration(base), duration(pre)
    if abs(dv - da) > 0.08:
        rep["warnings"].append(f"picture {dv:.2f} s vs audio {da:.2f} s differ by more than 2 frames")
    log(f"render: base-1080.mp4 {dv:.1f} s, voice-pre.wav {da:.1f} s")
    return {"picture_s": round(dv, 2), "audio_s": round(da, 2)}


def voice(J, log, rep):
    """the cut voice (kept speech only, spliced, unprocessed) through Auphonic: MANDATORY (her 2026-10-16: «a deal breaker»). 3 tries, the timeout grows with
    the audio length; no silent fallback to the static chain: a final failure raises and the run stops in plain words (SKOOL_ALLOW_STATIC=1 = debug only)."""
    pre, out = J / "audio/voice-pre.wav", J / "audio/voice-auphonic.wav"
    try:
        import soundfile as _sf
        mins = _sf.info(str(pre)).duration / 60
    except Exception:
        mins = 15.0
    t0 = time.time(); why = ""
    for attempt in range(1, 4):
        try:
            r = subprocess.run(["uv", "run", "--with", "numpy", "--with", "scipy", "--with", "soundfile", "python", str(VSCR / "auphonic.py"), str(pre), str(out)],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=int(300 + 45 * mins), cwd=ROOT)
            ok = r.returncode == 0 and out.exists()
            why = (r.stderr or r.stdout)[-300:]
        except subprocess.TimeoutExpired:
            ok, why = False, f"Auphonic timed out ({int(300 + 45 * mins)} s)"
        if ok:
            log(f"voice: Auphonic ok in {time.time() - t0:.0f} s" + (f" (attempt {attempt})" if attempt > 1 else ""))
            return {"engine": "auphonic"}
        log(f"voice: Auphonic attempt {attempt} failed: {why.strip()[-160:]}")
        if any(k in why.lower() for k in ("credit", "unauthor", "401", "403", "api key")):
            break                                                    # retrying cannot fix credits or a key
        time.sleep(20 * attempt)
    if os.environ.get("SKOOL_ALLOW_STATIC") == "1":
        g = run("uv", "run", ROOT / "workflows/voice-gain.py", J, "--json", check=False)
        try:
            gain = json.loads(g)["gain_db"]
        except Exception:
            gain = 10.0
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", pre, "-af", f"volume={gain}dB,alimiter=level_in=1:level_out=1:limit=0.501:attack=5:release=50:level=disabled:latency=1",
            "-c:a", "pcm_s24le", out)
        rep["warnings"].append(f"Auphonic failed ({why.strip()[:120]}); the voice is the STATIC chain (+{gain} dB, -6 dBFS limiter) (--allow-static)")
        return {"engine": "static", "gain_db": gain}
    raise RuntimeError(f"Auphonic could not process the voice after 3 tries: {why.strip()[-200:]}")


def readback(J, log):
    """independent ASR of the delivered audio; compare every segment's words with the cut transcript; find repeats"""
    wav16 = J / "build/voice-16k.wav"
    run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", J / "audio/voice-auphonic.wav", "-ac", "1", "-ar", "16000", wav16)
    out = J / "review/readback.json"
    vst = (J / "audio/voice-auphonic.wav").stat()
    src = J / "review/readback.src"
    sig = f"{vst.st_size}:{int(vst.st_mtime)}"                # reuse a read-back ONLY when it was made from THIS voice file (a stale one hid every repair once)
    if not (out.exists() and src.exists() and src.read_text() == sig):
        run(SCR / "transcribe.sh", "--file", wav16, "--out", out)
        src.write_text(sig)
    rb = json.load(open(out))
    words = []
    for c in rb["clips"]:
        words += c["words"]
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    tr = json.load(open(J / f"outputs/{J.name}.transcript.json"))["words"]
    ew = [w for w in tr if w.get("type", "word") == "word"]
    clock, t = [], 0.0
    for s in cuts:
        clock.append((round(t, 3), round(t + s["end"] - s["start"], 3))); t += s["end"] - s["start"]
    problems = []
    for k, (a, b) in enumerate(clock):
        def spoken(t):                                        # ASR spells "gonna" both ways: compare on the long form
            t = norm_word(t)
            return {"gonna": ["going", "to"], "wanna": ["want", "to"], "autoresponder": ["auto", "responder"], "na10": ["n8n"], "n810": ["n8n"]}.get(t, [t] if t else [])
        exp = [x for w in ew if a - 0.02 <= w["start"] < b + 0.02 for x in spoken(w["text"])]
        got = [x for w in words if a - 0.02 <= (w["start"] + w["end"]) / 2 < b + 0.02 for x in spoken(w["w"])]       # a word belongs to the segment its MIDPOINT is in (a first word starting on the joint is this segment's)
        if not exp:
            continue
        sm = difflib.SequenceMatcher(None, exp, got)
        match = sum(m.size for m in sm.get_matching_blocks()) / len(exp)
        extra = len(got) - sum(m.size for m in sm.get_matching_blocks())
        if match < 0.85:
            problems.append(f"segment {k} ({a:.1f}-{b:.1f} s): the read-back hears {' '.join(got)[:120]!r}, the cut says {' '.join(exp)[:120]!r} (match {match:.2f}, {extra} extra word(s))")
    seq = [(norm_word(w["w"]), w["start"]) for w in words if norm_word(w["w"])]
    for i in range(len(seq) - 8):
        tri = tuple(x for x, _ in seq[i:i + 4])
        if len(set(tri)) < 3:
            continue
        for j in range(i + 4, min(len(seq) - 3, i + 14)):
            if tuple(x for x, _ in seq[j:j + 4]) == tri and seq[j][1] - seq[i][1] < 6.0:
                problems.append(f"a phrase repeats at {seq[i][1]:.1f} s: {' '.join(tri)!r}"); break
    problems = list(dict.fromkeys(problems))
    log(f"readback: {len(problems)} problem(s)")
    return {"problems": problems, "words": len(words)}


def contact_sheet(J, final, log):
    """every graphic at phone size on one sheet (read 2 of 3)"""
    spec = json.load(open(J / "review/spec.json"))
    fin = json.load(open(J / "review/finish-report.json"))
    starts = fin["starts"]; pieces = fin["pieces"]
    times = []
    for it in spec["items"]:
        mid = (it["t"] + min(it["t_end"], it["t"] + 2.0)) / 2 + 0.3
        for i, (kind, a, b) in enumerate(pieces):
            if kind == "v" and a <= mid * FPS < b:
                times.append((it["type"], starts[i] + (mid * FPS - a) / FPS)); break
    for i, (kind, a, b) in enumerate(pieces):
        if kind == "c":
            times.append(("card", starts[i] + 1.4))
    times = sorted(times, key=lambda x: x[1])[:24]
    tiles = []
    from PIL import Image
    d = J / "build/sheet"; d.mkdir(exist_ok=True)
    for k, (kind, t) in enumerate(times):
        p = d / f"s{k:02d}.jpg"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", final, "-frames:v", "1", "-vf", "scale=640:-1", p)
        tiles.append((kind, t, p))
    if not tiles:
        return None
    cols = 4; rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (640 * cols, 360 * rows), (20, 20, 24))
    for k, (kind, t, p) in enumerate(tiles):
        sheet.paste(Image.open(p), ((k % cols) * 640, (k // cols) * 360))
    out = J / "review/contact-sheet.jpg"
    sheet.save(out, quality=88)
    return out


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--raw", action="append", default=[])
    ap.add_argument("--lane", default="screen", choices=["screen", "talk"])
    ap.add_argument("--brief", default=None)
    ap.add_argument("--model", default="opus", help="the editorial call (the most important one)")
    ap.add_argument("--no-sting", action="store_true")
    ap.add_argument("--mask", action="store_true", help="hide the Gmail message list / account chooser (OFF by default: her decision 2026-10-15, she shows everything)")
    ap.add_argument("--rough", action="store_true", help="also write ~/Downloads/<job>-ROUGH-CUT.mp4 (off by default)")
    ap.add_argument("--graphics", action="store_true", help="keep number / callout / caption / cross items of the spec (off by default; logos, lists and photos stay)")
    ap.add_argument("--no-bed", action="store_true")
    ap.add_argument("--from", dest="from_stage", default=None, choices=STAGES)
    ap.add_argument("--detach", action="store_true", help="start the run in its OWN session (nothing that happens to the launching shell can stop it), print the log path and return at once")
    a = ap.parse_args()
    if a.detach:
        J0 = job_dir(a.job) if (ROOT / "projects" / a.job).exists() else ROOT / "projects" / a.job
        (J0 / "review").mkdir(parents=True, exist_ok=True)
        logp = J0 / "run.log"
        pr = subprocess.Popen([sys.executable, str(Path(__file__).resolve())] + [x for x in sys.argv[1:] if x != "--detach"],
                              stdin=subprocess.DEVNULL, stdout=open(logp, "w"), stderr=subprocess.STDOUT, start_new_session=True)
        print(f"started pid {pr.pid} in its own session; log {logp}; finished when pid {pr.pid} is gone (then read {J0}/review/REPORT.md)")
        return
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    J.mkdir(parents=True, exist_ok=True)
    J = J.resolve()
    log = Log(J)
    tm = Timer()
    rep = {"warnings": [], "blockers": [], "stages": {}}
    force_from = STAGES.index(a.from_stage) if a.from_stage else None
    run_t0 = time.time()

    def go(name, fn, *args, **kw):
        if force_from is not None and STAGES.index(name) >= force_from:
            pass
        else:
            st = stamp(J, f"edit-{name}")
            if st is not None:
                log(f"{name}: resumed from stamp"); rep["stages"][name] = st.get("result"); return st.get("result")
        with tm.stage(name):
            res = fn(*args, **kw)
        stamp(J, f"edit-{name}", {"result": res, "t": time.time()})
        rep["stages"][name] = res
        return res

    sampler = LoadSampler(J); (J / "review").mkdir(exist_ok=True); sampler.f.unlink(missing_ok=True); sampler.start()
    go("preflight", preflight, J, log, rep)
    go("intake", intake, J, log, a.raw)
    go("transcribe", transcribe, J, log)

    def hear():                                                      # her TWO-TRANSCRIPTS rule (2026-10-24): words.json vs an independent hearing, re-aligned BEFORE the cut
        pr = subprocess.run(["uv", "run", str(ROOT / "workflows/two-transcripts.py"), str(J), "--apply"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        (J / "review/two-transcripts.log").write_text(pr.stdout + pr.stderr)
        if pr.returncode == 3:
            raise RuntimeError("the second transcript could not be made (two-transcripts.py exit 3, review/two-transcripts.log): her rule is two transcripts or no cut")
        log("hear: " + next((l.replace("[two-transcripts] ", "") for l in pr.stdout.splitlines() if "clip(s):" in l), f"exit {pr.returncode}"))
        return {"exit": pr.returncode}
    go("hear", hear)
    brief_args = ["--brief", a.brief] if a.brief else []

    def cut():
        run("uv", "run", ROOT / "workflows/skool-cut.py", J, "--lane", a.lane, "--model", a.model, *brief_args)
        return json.load(open(J / "review/cut-report.json"))
    cr = go("cut", cut)
    sp_res = go("splice", splice, J, log)
    for f in (sp_res or {}).get("continuous_flags", []):
        # "continuous sound, a word may be clipped" is only a hint (the read-back lists a REALLY clipped word as a problem and was clean on both flagged joints of 2026-10-15): a warning;
        # a sentence cut in half stays a blocker
        (rep["warnings"] if "continuous sound" in f else rep["blockers"]).append("cut edge: " + f)

    # spec call runs while the picture/audio render and the voice run (the only real overlap)
    spec_proc = None
    if not (stamp(J, "edit-spec") and not (force_from is not None and STAGES.index("spec") >= force_from)):
        spec_proc = subprocess.Popen(["uv", "run", str(ROOT / "workflows/skool-spec.py"), str(J), "--lane", a.lane, *brief_args, *(["--graphics"] if a.graphics else [])],
                                     stdout=open(J / "review/spec.log", "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    go("render", render, J, log, a.lane, rep)
    # masking her private data (e-mails, phone numbers, pii.json needles) runs beside the Auphonic call (network) and the spec call
    mask_proc = None
    masked = J / "review/base-masked.mp4"
    if (not a.mask or (force_from is not None and STAGES.index("render") >= force_from)) and masked.exists():
        masked.unlink()                                      # a stale masked picture must never be used
    if a.mask and not masked.exists():
        mask_proc = subprocess.Popen(["uv", "run", str(ROOT / "workflows/skool-mask.py"), str(J)], stdout=open(J / "review/mask.log", "w"), stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL)
    go("voice", voice, J, log, rep)
    if mask_proc:
        t = time.time(); mask_proc.wait()
        log(f"mask: waited {time.time() - t:.0f} s after the voice; exit {mask_proc.returncode}")
    if a.mask and (J / "review/mask.json").exists():
        mk = json.load(open(J / "review/mask.json"))
        rep["stages"]["mask"] = {"boxes": len(mk["tracks"]), "leaks": len(mk["leaks"]), "seconds": mk["seconds"]}
        for lk in mk["leaks"]:
            rep["blockers"].append(f"private data may still be readable at {lk['t']:.1f} s (box {lk['box']}, {lk['why']}): check by eye")
    if spec_proc:
        t = time.time()
        spec_proc.wait()
        log(f"spec: waited {time.time() - t:.0f} s after the voice; exit {spec_proc.returncode}")
        if spec_proc.returncode:
            # one auto-repair round: re-ask once with the validator's complaints
            rep["warnings"].append("spec validation failed: " + (J / "review/spec.log").read_text()[-600:])
            sj = J / "review/spec.json"
            try:
                spec = json.load(open(sj))
                errs = spec.get("errors", [])
                if errs and (J / "review/stamps/spec-raw.json").exists():
                    rawp = J / "review/stamps/spec-raw.json"
                    raw = json.load(open(rawp))["raw"]
                    # drop the items the validator names, by type+time, then re-validate
                    bad_t = [float(m) for e in errs for m in re.findall(r"(\d+\.\d)s", e)]
                    keep_items = [it for it in spec["items"] if not any(abs(it["t"] - bt) < 0.35 for bt in bad_t)]
                    spec["items"] = keep_items
                    json.dump(spec, open(sj, "w"), indent=1, ensure_ascii=False)
                    r2 = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-spec.py"), str(J), "--validate"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                    if r2.returncode:
                        spec["items"] = []
                        spec["errors"] = []
                        json.dump(spec, open(sj, "w"), indent=1, ensure_ascii=False)
                        rep["blockers"].append("the graphics spec could not be validated after one repair: the video is delivered WITHOUT graphics items: " + r2.stdout[-300:])
                    else:
                        rep["warnings"].append(f"spec repaired: dropped {len(spec.get('items', [])) and 'the items the validator named'}")
            except Exception as e:
                raise SystemExit(f"✗ spec failed and could not be repaired: {e}")
        stamp(J, "edit-spec", {"result": "ok", "t": time.time()})
    # READ-BACK || FINISH (2026-10-15: the read-back ASR, ~170 s, only decides whether a "cut, cut" forces a rebuild; finish (~143 s) needs only the spec, the base picture and the voice,
    # all final here). Both run at once; the read-back verdict is processed after finish, and a rebuild (--from splice) re-forces every stage, so a hit just wastes the finish.
    from concurrent.futures import ThreadPoolExecutor
    rb_ex = ThreadPoolExecutor(1)
    rb_future = rb_ex.submit(go, "readback", readback, J, log)
    if not a.graphics:                                       # her 2026-10-15 decision: no number / callout / caption / cross unless asked (logos, lists, photos stay)
        sj = J / "review/spec.json"
        if sj.exists():
            sp_ = json.load(open(sj))
            kept = [it for it in sp_.get("items", []) if it.get("type") not in ("number", "callout", "caption", "cross")]
            if len(kept) != len(sp_.get("items", [])):
                sp_["items"] = kept
                json.dump(sp_, open(sj, "w"), indent=1, ensure_ascii=False)
    def finish():
        args = ["uv", "run", ROOT / "workflows/skool-finish.py", J, "--base", "review/base-masked.mp4" if masked.exists() else "review/base-1080.mp4"]
        if a.no_sting: args.append("--no-sting")
        if a.no_bed: args.append("--no-bed")
        run(*args)
        return json.load(open(J / "review/finish-report.json"))
    def rehear():                                                    # her rule, the AFTER half: every kept segment re-heard; a blocker stops the run before any file is finished
        pr = subprocess.run(["uv", "run", str(ROOT / "workflows/segment-hear.py"), str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        (J / "review/segment-hear.log").write_text(pr.stdout + pr.stderr)
        bl = [l[8:].strip() for l in pr.stdout.splitlines() if l.startswith("BLOCKER:")]
        if pr.returncode not in (0, 2):
            bl.append(f"segment-hear.py did not run (exit {pr.returncode}): the cut was NOT re-heard")
        if bl:
            (J / "review/REPORT.md").write_text("\n".join([f"BLOCKERS: {len(bl)} (listed below)", "", f"# {J.name}: STOPPED before the finish: the cut has a bad join", ""]
                                                          + [f"- {b}" for b in bl] + ["", "Fix at the source (transcript/words.json where review/segment-hear.md names the raw seconds), then --from cut.", ""]) + "\n")
            raise SystemExit("✗ the cut has a bad join (review/segment-hear.md): nothing finished, nothing delivered")
        return {"blockers": 0}
    go("rehear", rehear)
    fr = go("finish", finish)
    t_rb = time.time()
    rb_res = rb_future.result()                              # re-raises a read-back failure
    rb_ex.shutdown()
    log(f"readback: waited {time.time() - t_rb:.0f} s after the finish (ran beside it)")
    # AUTO-FIX 1 (her 2026-10-15 note "cut cut audible"): the read-back hears her marker "cut, cut" in the delivered audio (the VAD dropped it, the aligner hid it inside another word):
    # the short segment that holds it is deleted from the EDL and the run rebuilds ONCE, no human in the loop. A longer segment is a blocker (named).
    if int(os.environ.get("SKOOL_MARKER_ROUND", "0")) < 1:
        rbw = json.load(open(J / "review/readback.json"))["clips"][0]["words"]
        hits = [w["start"] for w, w2 in zip(rbw, rbw[1:]) if re.sub(r"\W", "", w["w"].lower()) == "cut" and re.sub(r"\W", "", w2["w"].lower()) == "cut" and w2["start"] - w["end"] < 1.0]
        if hits:
            cj = J / "transcript/cuts.json"
            cd = json.load(open(cj)); segs = cd["segments"]
            t, spans = 0.0, []
            for k, sg in enumerate(segs):
                d_ = float(sg["end"]) - float(sg["start"]); spans.append((t, t + d_)); t += d_      # the splice pads each segment by the 15 ms it crossfades: the clock is the plain sum (the "- 0.015 per joint" drifted 2.3 s by segment 150 and deleted the wrong segment, 2026-10-15)
            drop = sorted({k for h in hits for k, (a0, b0) in enumerate(spans) if a0 - 0.3 <= h <= b0 + 0.3 and (b0 - a0) <= 3.5})
            if drop:
                log(f"auto-fix: read-back hears 'cut cut' at {[round(h, 1) for h in hits]} s; deleting segment(s) {drop} and rebuilding once")
                shutil.copyfile(cj, J / "transcript/cuts.pre-marker-fix.json")
                cd["segments"] = [sg for k, sg in enumerate(segs) if k not in drop]
                json.dump(cd, open(cj, "w"), indent=1)
                (J / "review/stamps/spec-raw.json").unlink(missing_ok=True)
                env = dict(os.environ, SKOOL_MARKER_ROUND="1")
                cmd = ["uv", "run", str(ROOT / "workflows/skool-edit.py"), str(J), "--lane", a.lane, "--from", "splice"] + (["--brief", a.brief] if a.brief else []) + \
                      (["--no-sting"] if a.no_sting else []) + (["--no-bed"] if a.no_bed else []) + (["--mask"] if a.mask else []) + (["--rough"] if a.rough else []) + (["--graphics"] if a.graphics else [])
                sys.exit(subprocess.run(cmd, env=env).returncode)
            rep["blockers"].append(f"AUDIBLE 'cut cut' at {[round(h, 1) for h in hits]} s in the delivered audio (its segment is longer than 3.5 s): cut it out of transcript/cuts.json by hand")
    # the read-back is the judge of what the audio STILL says wrong: restarts / dead air are cut out of the EDL and the run re-renders (at most 3 rounds)
    rnd = int(os.environ.get("SKOOL_ROUND", "0"))
    rr = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-repair.py"), str(J), "--apply"] if rnd < MAX_REPAIR_ROUNDS else ["uv", "run", str(ROOT / "workflows/skool-repair.py"), str(J)],
                        capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (J / "review/repair.log").write_text(rr.stdout + rr.stderr)
    if rr.returncode == 10 and rnd < MAX_REPAIR_ROUNDS:
        log(f"repair round {rnd + 1}: " + "; ".join(l[2:] for l in rr.stdout.splitlines() if l.startswith("✓"))[:400])
        (J / "review/stamps/spec-raw.json").unlink(missing_ok=True)       # the cut-clock sentences changed: the spec's anchors must be asked again
        env = dict(os.environ, SKOOL_ROUND=str(rnd + 1))
        cmd = ["uv", "run", str(ROOT / "workflows/skool-edit.py"), str(J), "--lane", a.lane, "--from", "splice"] + (["--brief", a.brief] if a.brief else []) + \
              (["--no-sting"] if a.no_sting else []) + (["--no-bed"] if a.no_bed else []) + (["--mask"] if a.mask else []) + (["--rough"] if a.rough else []) + (["--graphics"] if a.graphics else [])
        sys.exit(subprocess.run(cmd, env=env).returncode)
    if rr.stdout.strip():
        rep["warnings"].append("repair (final round): " + " | ".join(l for l in rr.stdout.splitlines() if l.startswith(("✓", "·")))[:500])
    for p in (rb_res or {}).get("problems", []):
        m_ = re.search(r"match (0\.\d+)", p)
        # a read-back match >= 0.75 with one extra word is the ASR mishearing ("it's" for "is"): a warning; a real clipped / repeated / missing stretch scores lower
        (rep["warnings"] if m_ and float(m_.group(1)) >= 0.75 else rep["blockers"]).append("read-back: " + p)

    qa = subprocess.run(["uv", "run", str(ROOT / "workflows/skool-qa.py"), str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    (J / "review/qa.log").write_text(qa.stdout + qa.stderr)
    for l in qa.stdout.splitlines():
        if l.startswith("BLOCKER:"):
            rep["blockers"].append("qa: " + l[8:].strip())
        elif l.startswith("WARN:"):
            rep["warnings"].append("qa: " + l[5:].strip())


    # ---- deliver
    final = Path(fr["final"])
    DOWNLOADS.mkdir(exist_ok=True)
    rough = DOWNLOADS / f"{J.name}-ROUGH-CUT.mp4"
    for old_f in (rough, DOWNLOADS / f"{J.name}-SKOOL-1080p.mp4"):
        old_f.unlink(missing_ok=True)                       # an overwritten file keeps its old Finder "Date Added" and looks like yesterday's (her 2026-10-15 question)
    if a.rough:
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", masked if masked.exists() else J / "review/base-1080.mp4", "-i", J / "audio/voice-auphonic.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", rough)
    skool = DOWNLOADS / f"{J.name}-SKOOL-1080p.mp4"
    shutil.copyfile(final, skool)
    sheet = contact_sheet(J, final, log)
    for g in fr.get("geometry_problems", []):
        rep["blockers"].append(f"graphic geometry: {g['item']} {g['bbox']}: {', '.join(g['problems'])}")
    spec = json.load(open(J / "review/spec.json"))
    for w in spec.get("warnings", []):
        rep["warnings"].append(w)
    cr_b = cr.get("blockers", []) if isinstance(cr, dict) else []
    rep["blockers"] = cr_b + rep["blockers"]
    wall = time.time() - run_t0
    cost = round((cr or {}).get("cost_usd", 0) + spec.get("cost_usd", 0), 2) if isinstance(cr, dict) else 0
    lines = []
    lines.append("BLOCKERS: none" if not rep["blockers"] else "BLOCKERS: " + str(len(rep["blockers"])) + " (listed below)")
    lines += ["", f"# {J.name}: Skool video, {fr['final_s'] / 60:.1f} min", "",
              f"- finished: `{skool}`  (1080p, with the v2 sting)", (f"- rough cut with sound (graphics-free, judge the EDITORIAL cut here first): `{rough}`" if a.rough else ""),
              f"- contact sheet of every graphic: `{sheet}`" if sheet else "", f"- wall time this run: {wall / 60:.1f} min; Claude cost ${cost}", ""]
    if rep["blockers"]:
        lines += ["## Blockers (delivered anyway, named)"] + [f"- {b}" for b in rep["blockers"]] + [""]
    if rep["warnings"]:
        lines += ["## Warnings"] + [f"- {w}" for w in rep["warnings"]] + [""]
    lines += ["## The cut", f"- story: {cr.get('story') if isinstance(cr, dict) else ''}", f"- {cr.get('segments')} segments, {cr.get('cut_length_s')} s from {cr.get('raw_speech_s')} s of speech; chapters {[c['title'] for c in cr.get('cards', [])]}", ""]
    try:                                                    # CARD CHECK (her note 2026-10-15: "Live Test" landed 14 s before "Let's send a test email"): each card, its cut-clock time and the words right after it
        segs_ = json.load(open(J / "transcript/cuts.json"))["segments"]
        clock_ = [0.0]
        for g_ in segs_:
            clock_.append(clock_[-1] + g_["end"] - g_["start"])
        lines += ["## Chapter cards: read each «words after» line; the card must sit at the START of the section it names (<= 1 s before its first word)"]
        for c_ in cr.get("cards", []):
            k_ = c_["before_seg"]
            lines.append(f"- «{c_['title']}» at {clock_[k_]:.0f} s of the cut, before: «{segs_[k_]['transcript'][:90]}»" + (f"  (previous segment ends: «{segs_[k_ - 1]['transcript'][-50:]}»)" if k_ else ""))
        lines.append("")
    except Exception:
        pass
    if cr.get("optional_pickups"):
        lines += ["## Optional pickups (nice to have)"] + [f"- {x}" for x in cr["optional_pickups"]] + [""]
    lines += ["## Graphics", f"- {[(i['type'], round(i['t'], 1)) for i in spec['items']]}", f"- notes: {spec.get('notes')}", ""]
    sampler.stop_ = True
    lines += ["## Timing (this run)", "| stage | s |", "|---|---|"] + [f"| {n} | {s} |" for n, s in tm.rows] + [""]
    if sampler.summary():
        lines += [f"- {sampler.summary()} (a quiet Mac renders a 6.5-min cut in ~75 s; samples: `review/load-samples.jsonl`)", ""]
    lines += ["## The three reads", "1. ASR read-back: " + ("clean" if not (rb_res or {}).get("problems") else f"{len(rb_res['problems'])} problem(s) above"),
              "2. contact sheet: `review/contact-sheet.jpg` (look at it: blur, margins, face clear)",
              "3. lens cuts: " + ("n/a on the screen lane (her face is a bubble: cuts on word edges + scene continuity)" if a.lane == "screen" else "run lens_cuts.py --alt"), ""]
    (J / "review/REPORT.md").write_text("\n".join(lines) + "\n")
    log(f"DONE in {wall / 60:.1f} min: {skool}")
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
