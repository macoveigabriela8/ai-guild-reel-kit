#!/usr/bin/env python3
"""reel.py — the one-shot reel engine (one file drives every step; each step is cached, so a re-run only redoes what changed).

  reel.py intake  <job> --raw <video> [--speed 1.03] [--no-cut] [--no-auphonic]
        raw -> 1080x1920 at 1.03x -> words -> HER CUT LANE, unchanged (hercut.py -> her kit/cut.py, paths.CUT_LANE) -> cut.mp4 -> 4-s re-hear -> Auphonic "claude" voice
        -> words of the cut (words.json) -> her head cut out (head_rgb.mp4 + head_a.mp4)
  reel.py words   <job>            the numbered words of the cut ("12:WeKnora"), what beats.json points at
  reel.py build   <job> [--final]  beats.json -> job.json -> render changed beats -> review.mp4 (+ final.mp4 WITH the approved sound effects, final-nosfx.mp4)
  reel.py review  <job>            review.html: the player + one numbered row per beat + a note box per beat
  reel.py qa      <job>            the measured gates (KPIs from the reference's reels); exit 1 when one fails
"""
import json, math, os, re, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths as CFG          # every path and key outside this repo, in ONE place (engine/paths.py; importing it loads the repo .env)
AUPHONIC_PRESET = CFG.AUPHONIC_PRESET   # her ONE preset "claude" on her Mac; anyone else's own (or "" = auphonic.py picks)
STING = CFG.STING                       # her approved end sting (2.4 s, its own sound at its own level), look v2 ends on it; missing = no sting
SFX_DIR = CFG.SFX_DIR                   # approved SFX files (skill/SFX-PAIRS.md; config/sfx-approved.json + engine/fetch_sfx.py)
FPS = 30
HEAD_LAYOUTS = {"A", "AT", "C"}
FACE_LAYOUTS = HEAD_LAYOUTS | {"F"}


def sh(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.exit(f"FAILED: {' '.join(map(str, cmd))[:300]}\n{r.stderr[-1500:]}")
    return r


def dur(p):
    return float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).stdout.strip())


def step(name, out):
    if Path(out).exists():
        print(f"  [{name}] cached"); return False
    print(f"  [{name}] ...", flush=True); return True


VERBATIM = "Umm, uh, so, like... I- I mean, the the, wait. Verbatim transcript with every false start, repeated word and filler."


def asr(wav, outdir, name, verbatim=True, piece=900):
    """verbatim by default: plain Whisper tidies speech and HIDES false starts ("Your team probably wastes... Your team probably
    wastes hours"), so they shipped in her first reel (her note 2026-11-19: 'cuts are bad, retakes, pauses, mistakes')"""
    # heard in short pieces split at her pauses (asr_chunks.py): a line said twice in a row can no longer be merged into one
    o = Path(outdir) / f"{name}.json"
    sh(["uvx", "--from", "mlx-whisper", "python", str(Path(__file__).parent / "asr_chunks.py"), str(wav), str(o)] + ([VERBATIM] if verbatim else []), env={**os.environ, "REEL_PIECE": str(piece)})
    return json.loads(o.read_text())["words"]


# ------------------------------------------------------------------ intake
def intake(job, a):
    job.mkdir(parents=True, exist_ok=True)
    w = job / "work"; w.mkdir(exist_ok=True)
    raw = a[a.index("--raw") + 1]
    speed = float(a[a.index("--speed") + 1]) if "--speed" in a else 1.03
    t0 = time.time()
    r103 = w / "raw103.mp4"
    if step("speed 1.03 + 1080x1920", r103):
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", raw, "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setpts=PTS/{speed},fps={FPS}",
            "-af", f"atempo={speed}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(r103)])
    wj = job / "transcript/words.json"
    if step("words of the raw", wj):
        wj.parent.mkdir(exist_ok=True)
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(r103), "-ac", "1", "-ar", "16000", str(w / "raw.wav")])
        words = asr(w / "raw.wav", w, "raw_asr")
        wj.write_text(json.dumps({"language": "en", "clips": [{"clip": "raw103.mp4", "path": str(r103), "duration": dur(r103), "words": words}]}))
    cuts = job / "cuts.json"
    if step("her cut lane (kit/cut.py, unchanged)", cuts):
        (job / "review").mkdir(exist_ok=True)
        if "--no-cut" in a:
            cuts.write_text(json.dumps({"segments": [{"clip": "raw103.mp4", "start": 0, "end": dur(r103), "transcript": ""}]}))
        else:
            # THE CUT = her cut lane, plug and play (engine/hercut.py runs video-editor's kit/cut.py unchanged; it picks the last take)
            r = subprocess.run([sys.executable, str(HERE / "hercut.py"), raw, str(job), "--speed", str(speed)])
            if r.returncode:
                sys.exit("intake stopped: her cut lane has a blocker (see the message above); no reel is built on a cut she did not approve")
        print(f"      review the cut: {job}/review/keep-proposal.md  (edit cuts.json, delete work/cut.mp4, re-run intake)")
    cut = w / "cut.mp4"
    if step("splice", cut):
        raw_words = json.loads(wj.read_text())["clips"][0]["words"]
        cj = json.loads(cuts.read_text()); segs = cj["segments"] if cj.get("by") else tighten(cj["segments"], raw_words)      # her lane set its own edges (edge audit): never moved here
        parts = "".join(f"[0:v]trim={s['start']}:{s['end']},setpts=PTS-STARTPTS[v{i}];[0:a]atrim={s['start']}:{s['end']},asetpts=PTS-STARTPTS,afade=t=in:d=0.012,afade=t=out:st={max(0, s['end'] - s['start'] - 0.015):.3f}:d=0.015[a{i}];" for i, s in enumerate(segs))
        fc = parts + "".join(f"[v{i}][a{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=1[v][a]"
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(r103), "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(cut)])
    tg = w / "tight.done"
    if step("second pass: false starts + every silence, by ear", tg) and "--no-cut" not in a:
        log = []
        for _ in range(8):
            sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(cut), "-ac", "1", "-ar", "16000", str(w / "t.wav")])
            cw = asr(w / "t.wav", w, "tight_asr", piece=400)      # 4 s pieces: a line said twice with no pause between is heard twice
            drops = [(a_, b_, f"false start: {t_}") for a_, b_, t_ in find_restarts(cw) if b_ - a_ >= 0.3] + [(a_, b_, "silence") for a_, b_ in find_silences(w / "t.wav")]
            # restarts < 0.3 s are two hearings disagreeing, not a retake (weknora-v3: 5 slivers at one spot ate "needs"; a real retake is 1-2 s)
            drops = merge_spans(drops)
            if not drops:
                break
            keep, a0 = [], 0.0
            for d0, d1, _why in drops:
                if d0 - a0 > 0.05:
                    keep.append((a0, d0))
                a0 = d1
            keep.append((a0, dur(cut)))
            parts = "".join(f"[0:v]trim={k0:.3f}:{k1:.3f},setpts=PTS-STARTPTS[v{i}];[0:a]atrim={k0:.3f}:{k1:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.008,afade=t=out:st={max(0, k1 - k0 - 0.01):.3f}:d=0.01[a{i}];" for i, (k0, k1) in enumerate(keep))
            fc = parts + "".join(f"[v{i}][a{i}]" for i in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=1[v][a]"
            sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(cut), "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-r", str(FPS),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k", str(w / "cut2.mp4")])
            os.replace(w / "cut2.mp4", cut)
            log += [f"{d0:.2f}-{d1:.2f} {why}" for d0, d1, why in drops]
            print(f"      removed {len(drops)} span(s), {sum(d1 - d0 for d0, d1, _ in drops):.1f} s: " + "; ".join(why for _, _, why in drops if why != "silence")[:200])
        tg.write_text("\n".join(log) or "nothing to remove")
    voice = job / "voice.wav"
    if step("voice (Auphonic preset claude + soften)", voice):
        src = w / "cut.wav"
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(cut), "-ac", "1", "-ar", "48000", str(src)])
        key = CFG.AUPHONIC_API_KEY       # repo .env, else her older key file (engine/paths.py)
        ok = False
        if "--voice-raw" in a:           # a replica test: the reference's own finished audio, untouched
            shutil.copy(src, voice); ok = True
        pre = AUPHONIC_PRESET
        if not ok and key and not pre and "--no-auphonic" not in a:     # a new account: her voice preset, made once (engine/auphonic_preset.py)
            pre = subprocess.run([sys.executable, str(HERE / "auphonic_preset.py")], capture_output=True, text=True).stdout.strip()
        if not ok and key and "--no-auphonic" not in a:
            r = subprocess.run(["uv", "run", "--no-project", "--with", "numpy", "python", str(CFG.AUPHONIC_PY), str(src), str(voice)], capture_output=True, text=True,
                               env={**os.environ, "AUPHONIC_API_KEY": key, **({"AUPHONIC_PRESET": pre} if pre else {})}, timeout=900)
            ok = r.returncode == 0 and voice.exists()
            if not ok:
                print("      Auphonic failed:", (r.stderr or r.stdout)[-300:])
            else:                         # the FREE plan adds a jingle at the start and end: cut back to exactly our voice (engine/jingle.py)
                jr = subprocess.run([sys.executable, str(HERE / "jingle.py"), str(src), str(voice)], capture_output=True, text=True)
                print("      " + (jr.stdout or jr.stderr).strip()[-200:])
                ok = jr.returncode == 0
        if not ok:      # never block the reel on a paid service: a local chain, flagged in status.json
            sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-af", "highpass=f=80,afftdn=nf=-25,acompressor=threshold=-18dB:ratio=3:attack=5:release=80,loudnorm=I=-14:TP=-1.5:LRA=7", "-ar", "48000", str(voice)])
            (job / "voice.LOCAL-FALLBACK").write_text("Auphonic did not run; local cleanup used")
    words = job / "words.json"
    if step("words of the cut", words):
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(voice), "-ac", "1", "-ar", "16000", str(w / "cut16.wav")])
        words.write_text(json.dumps(one_hearing(asr(w / "cut16.wav", w, "cut_asr")), indent=0))
    if step("head cut-out (Apple Vision)", job / "head_a.mp4"):
        sh(["uv", "run", str(HERE / "matte.py"), str(cut), str(job)] + (["--crop", a[a.index("--crop") + 1]] if "--crop" in a else []) + (["--v2"] if "--v2" in a else []))
    print(f"intake done in {time.time() - t0:.0f} s · cut {dur(cut):.1f} s · next: reel.py words {job}")


# spoken verb -> the motion that acts it out. (regex on the bare word, item kinds it works on, the item property the comp reads = the time it starts, in seconds)
GESTURES = [
    (r"^(search|searching|searches|look|looking|hunt|hunting|dig|digging|scroll|scrolling)$", ("rows", "files"), "lens"),   # the purple magnifier she called stunning
]


def _norm(t):
    return re.sub(r"[^a-z0-9']", "", t.lower())


def one_hearing(W):
    """the chunked ASR can hear the SAME audio twice where two pieces overlap («It's called... It's called» at 8.00-8.28 and
    8.04-8.42, WeKnora 2026-12-07): the captions then doubled the words and the retake gate failed a clean cut. Time running
    backwards = a second hearing: the earlier words it overlaps go, the later (fuller) hearing stays."""
    out = []
    for x in W:
        if out and x["start"] < out[-1]["end"] - 0.05:
            k = len(out)
            while k and out[k - 1]["end"] > x["start"] + 0.05:
                k -= 1
            # only a REPEAT is a second hearing (an end time running long, «MCP.» into «And», is not): from the overlapped word
            # that says the same as x onwards
            hit = next((i for i in range(k, len(out)) if _norm(out[i]["w"]) and _norm(out[i]["w"]) == _norm(x["w"])), None)
            if hit is not None:
                del out[hit:]
        out.append(x)
    return out


def find_restarts(W):
    """false starts inside the cut: the same 2-4 words said again within a few words ("your team probably wastes ... your team
    probably wastes hours") -> the FIRST saying goes, up to where the repeat begins. Also a trailing-off word ("somebody...") before a
    restart. Returns (t0, t1, text)."""
    T = [_norm(w["w"]) for w in W]
    out, i, n = [], 0, len(W)
    while i < n:
        hit = None
        for k in (6, 5, 4, 3, 2):
            if i + k > n or not all(T[i:i + k]):
                continue
            for j in range(i + 1, min(n - k, i + (6 if k == 2 else 14)) + 1):
                if T[j:j + k] == T[i:i + k]:
                    hit = j; break
            if hit:
                break
        if hit is None and re.search(r"(\.\.\.|-|–|—)$", W[i]["w"]) and i + 1 < n:      # she trailed off: find where the sentence starts again
            st = i
            while st > 0 and not re.search(r"[.!?]$", W[st - 1]["w"]):
                st -= 1
            # the restart must say the sentence's first TWO words again (one word when it trailed off on the first word): one
            # shared word is not a restart («... components and... and seven» once threw away a whole real sentence)
            m_ = min(2, i - st + 1)
            h_ = next((h for h in range(i + 1, min(n - m_ + 1, i + 4)) if T[st] and T[h:h + m_] == T[st:st + m_]), None)
            if h_ is not None:
                hit = h_; i = st
            elif T[i] and T[i] in T[i + 1:i + 3]:      # «components and... and seven»: only the trailed-off word goes, the sentence stays
                hit = i + 1 + T[i + 1:i + 3].index(T[i])
        if hit:
            out.append((max(0.0, W[i]["start"] - 0.04), max(W[i]["start"], W[hit]["start"] - 0.05), " ".join(w["w"] for w in W[i:hit])))
            i = hit
        else:
            # one word that lasts far too long hides a false start Whisper folded into it: keep only its last, normal-length saying
            d, est = W[i]["end"] - W[i]["start"], 0.085 * len(T[i]) + 0.16
            if d > max(1.0, est * 2.2):
                out.append((max(0.0, W[i]["start"] - 0.03), W[i]["end"] - est, f"hidden false start inside '{W[i]['w']}' ({d:.1f} s)"))
            i += 1
    return out


def find_silences(wav16, min_len=0.24, leave=0.13):
    """every silence by AUDIO LEVEL (word clocks stretch over pauses and hide them): runs quieter than the room + a margin for
    >= min_len are cut down to `leave` seconds"""
    import wave, numpy as np
    wv = wave.open(str(wav16)); sr = wv.getframerate()
    x = np.frombuffer(wv.readframes(wv.getnframes()), np.int16).astype(np.float32) / 32768
    hop = int(sr * 0.01); n = len(x) // hop
    r = np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1) + 1e-12)
    loud, floor = np.percentile(r, 90), np.percentile(r, 4)
    thr = max(floor * 2.2, loud * 0.075)        # breaths count as silence
    q = r < thr
    out, st = [], None
    for i, v in enumerate(list(q) + [False]):
        if v and st is None:
            st = i
        if not v and st is not None:
            a_, b_ = st * 0.01, i * 0.01
            if b_ - a_ >= min_len and a_ > 0.02:
                out.append((a_ + leave * 0.5, b_ - leave * 0.5))
            elif b_ - a_ >= 0.12 and a_ <= 0.02:            # dead air before her first word
                out.append((0.0, b_ - 0.04))
            st = None
    return [(a_, b_) for a_, b_ in out if b_ - a_ > 0.05]


def merge_spans(sp):
    sp = sorted(sp); out = []
    for a_, b_, why in sp:
        if out and a_ <= out[-1][1] + 0.03:
            out[-1] = (out[-1][0], max(out[-1][1], b_), out[-1][2] if out[-1][2] != "silence" else why)
        else:
            out.append((a_, b_, why))
    return out


def tighten(segs, words=None, max_gap=0.28, pad_in=0.07, pad_out=0.09):
    """her cut ranges in order, with NO dead air (the reference: no pause over 0.5 s, none in 8 of 12 reels): inside a kept range every
    pause between two words longer than max_gap is cut down to pad_out + pad_in; ranges closer than 60 ms are merged"""
    fine = []
    for s in segs:
        ws = [w for w in (words or []) if w["start"] >= s["start"] - 0.05 and w["end"] <= s["end"] + 0.05]
        if len(ws) < 2:
            fine.append(dict(s)); continue
        a = s["start"]
        for p, q in zip(ws, ws[1:]):
            if q["start"] - p["end"] > max_gap:
                fine.append({"start": round(a, 3), "end": round(p["end"] + pad_out, 3)}); a = q["start"] - pad_in
        fine.append({"start": round(a, 3), "end": s["end"]})
    out = []
    for s in fine:
        if out and 0 <= s["start"] - out[-1]["end"] < 0.06:
            out[-1]["end"] = s["end"]
        else:
            out.append(dict(s))
    return out


# ------------------------------------------------------------------ plan -> job.json
def load_words(job, fixes=None):
    W = json.loads((job / "words.json").read_text())
    for k, v in (fixes or {}).items():
        W[int(k)]["w"] = v
    return W


def captions(W, beats, em, hide):
    """1-3 words a caption (the reference: 1.6 words on average), never across a beat or a sentence end, <= 15 characters"""
    starts = {b["w"] for b in beats}
    caps, cur = [], []

    def flush():
        nonlocal cur
        if cur:
            caps.append(cur); cur = []
    for i, w in enumerate(W):
        if i in hide:
            flush(); continue
        if i in starts:
            flush()
        txt = re.sub(r"[.,!?;:]+$", "", w["w"])
        ln = sum(len(x["w"]) + 1 for x in cur)
        gap = cur and w["start"] - cur[-1]["e"] > 0.35
        if cur and (len(cur) >= 3 or ln + len(txt) > 15 or gap or (i in em) != cur[-1]["em"] and len(cur) >= 2):
            flush()
        cur.append({"w": txt, "s": w["start"], "e": w["end"], "em": i in em, "i": i})
        if re.search(r"[.!?,]$", w["w"]):
            flush()
    flush()
    out = []
    for k, c in enumerate(caps):
        nxt = caps[k + 1][0]["s"] if k + 1 < len(caps) else c[-1]["e"] + 0.4
        bend = min([b["t0"] for b in beats if b.get("t0", 0) > c[0]["s"] + 0.01] or [1e9])
        out.append({"t0": round(max(0, c[0]["s"] - 0.03), 3), "t1": round(min(nxt - 0.03, c[-1]["e"] + 0.6, bend), 3), "words": c})
    return out


def logo_ok(path):
    """LOGO RULE (her ask 2026-11-19, INTRO-SOP.md): a logo goes on screen as an icon tile only when it reads at 80 px on a phone.
    Returns (ok, reason). Fails: a wordmark (not about square), under 128 px, a busy background, a mark too thin/small for its box, low contrast."""
    import numpy as np
    from PIL import Image
    try:
        im = Image.open(path).convert("RGBA")
    except Exception as e:
        return False, f"unreadable ({e.__class__.__name__})"
    w, h = im.size
    if max(w, h) / min(w, h) > 1.5:
        return False, f"wordmark shape {w}x{h}: an icon must be about square"
    if min(w, h) < 128:
        return False, f"too small {w}x{h}: needs >= 128 px"
    a = np.asarray(im.resize((160, 160), Image.LANCZOS)).astype(np.float32)
    al, lum = a[..., 3], a[..., :3] @ np.float32([0.2126, 0.7152, 0.0722])
    edge = np.concatenate([al[:6].ravel(), al[-6:].ravel(), al[:, :6].ravel(), al[:, -6:].ravel()])
    edge_l = np.concatenate([lum[:6].ravel(), lum[-6:].ravel(), lum[:, :6].ravel(), lum[:, -6:].ravel()])
    if edge.mean() > 128 and edge_l.std() > 18:
        return False, "busy background behind the mark (needs transparent or one flat colour)"
    bg = float(np.median(edge_l)) if edge.mean() > 128 else 255.0
    mark = (al > 128) & (np.abs(lum - bg) > 40)
    cov = float(mark.mean())
    if cov < 0.10:
        return False, f"the mark fills {cov:.0%} of its box: too thin to read at 80 px (needs >= 10 %)"
    ml = float(np.median(lum[mark])) if mark.any() else 255.0
    con = (max(ml, 255.0) + 13) / (min(ml, 255.0) + 13)
    if con < 1.6 and bg > 200:
        return False, f"low contrast on a white tile ({con:.1f}:1)"
    return True, f"ok: {w}x{h}, mark fills {cov:.0%}"


def smooth_frames(d_, fps_in):
    """SAFETY NET (her pick 2026-11-20 "Yes, 30 fps"): a moving picture slower than the reel (record.mjs's real-time 15 fps, an older job's
    frames) is turned into FPS once, cached in <dir>@30/ with <dir>@30.json. In-betweens are motion-compensated (ffmpeg minterpolate,
    mci): clean on scrolls, zooms and pushes. A pair that JUMPS (mean change > 12 levels: a slide change, a cut in the source) gets a
    soft blend instead: a made-up frame there was a smeared blob with doubled text (WeKnora gallery, tested 2026-11-20).
    Returns (out dir, {count, fps})."""
    from PIL import Image, ImageChops, ImageStat
    src = sorted(d_.glob("*.jpg")); out = d_.parent / f"{d_.name}@{FPS}"; meta = d_.parent / f"{out.name}.json"
    newest = max((p_.stat().st_mtime for p_ in src), default=0)
    if meta.exists() and meta.stat().st_mtime >= newest and json.loads(meta.read_text()).get("src_fps") == fps_in and out.exists():
        return out, json.loads(meta.read_text())
    if out.exists(): shutil.rmtree(out)
    out.mkdir(parents=True)
    sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fps_in), "-i", str(d_ / "%04d.jpg"),
        "-vf", f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1", "-q:v", "2", str(out / "%04d.jpg")])
    if FPS % fps_in == 0:                    # out frame j (1-based) = source position (j-1)/r
        r = FPS // fps_in; want = (len(src) - 1) * r + 1; ims = [Image.open(p_).convert("RGB") for p_ in src]
        put = lambda j, im: im.save(out / f"{j:04d}.jpg", quality=92)
        for i in range(len(src) - 1):
            jump = ImageStat.Stat(ImageChops.difference(ims[i].convert("L"), ims[i + 1].convert("L"))).mean[0] > 12
            for m in range(1, r):
                j = i * r + 1 + m
                if jump or not (out / f"{j:04d}.jpg").exists(): put(j, Image.blend(ims[i], ims[i + 1], m / r))
        for i in range(len(src)):            # minterpolate drops the last frames at the end of the stream: the end state is kept exact
            if not (out / f"{i * r + 1:04d}.jpg").exists(): put(i * r + 1, ims[i])
        for x in sorted(out.glob("*.jpg")):
            if int(x.stem) > want: x.unlink()
    for ext in (".sfx.json", ".qa.json", ".qa.png"):    # the side files gates read next to a frames folder
        if (d_.parent / (d_.name + ext)).exists(): shutil.copy(d_.parent / (d_.name + ext), d_.parent / (out.name + ext))
    m_ = {"count": len(list(out.glob("*.jpg"))), "fps": FPS, "src_fps": fps_in, "from": d_.name}
    meta.write_text(json.dumps(m_)); return out, m_


def compile_job(job):
    P = json.loads((job / "beats.json").read_text())
    import look                              # her look is LOCKED (skill/LOOK-LOCK.md): beats.json cannot turn it off; every change is printed
    for n_ in look.lock(P):
        print("  look lock:", n_)
    for b_ in P["beats"]:                    # a renderer declares its own approved sounds next to its frames (<dir>.sfx.json): never forgotten
        for it_ in ((b_.get("media") or {}).get("items") or []):
            sc_ = job / (str(it_.get("dir", "")) + ".sfx.json")
            if it_.get("dir") and "sfx" not in it_ and sc_.exists():
                it_["sfx"] = json.loads(sc_.read_text())
    W = load_words(job, P.get("fix"))
    total = dur(job / "voice.wav")
    beats = sorted(P["beats"], key=lambda b: b["w"])
    for i, b in enumerate(beats):
        b["id"] = i + 1
        b["t0"] = 0.0 if i == 0 else round(max(0, W[b["w"]]["start"] - 0.04) * FPS) / FPS
    for i, b in enumerate(beats):
        b["t1"] = beats[i + 1]["t0"] if i + 1 < len(beats) else round(total * FPS) / FPS
        b.setdefault("layout", "A")
        b["say"] = " ".join(w["w"] for w in W[b["w"]:(beats[i + 1]["w"] if i + 1 < len(beats) else len(W))])
        m = b.get("media") or {}
        for k in ("src", "logo", "dir"):
            if m.get(k) and not m[k].startswith(("file:", "http", "data:")):
                m[k] = "file://" + str((job / m[k]).resolve() if not m[k].startswith("/") else m[k])
        if m.get("type") == "signature" and "w2" in m:
            m["ts2"] = W[m["w2"]]["start"] - 0.05
        if m.get("w3") is not None:
            m["ts3"] = W[m["w3"]]["start"] - 0.05
        bw = [x for x in W if b["t0"] - 0.06 <= x["start"] < b.get("t1", b["t0"] + 12)]
        for it in m.get("items", []):
            # WORD GESTURES, picked by the engine (her rule 2026-11-19: "these decisions must be done autonomously"): a spoken verb in the beat
            # switches on the motion that acts it out on the matching item, timed to that word. One table: GESTURES. `"gesture": false` on an item opts out.
            for rx, kinds, prop in GESTURES:
                hit = next((x for x in bw if re.match(rx, _norm(x["w"]))), None)
                if hit and it["k"] in kinds and it.get("gesture") is not False and prop not in it:
                    it[prop] = round(max(b["t0"], hit["start"] - 0.1), 3)
                    print(f"      gesture: '{hit['w']}' at {hit['start']:.2f} s -> {prop} on {it['k']}")
            it["ts"] = b["t0"] if "w" not in it else max(b["t0"], round((W[it["w"]]["start"] - 0.05) * FPS) / FPS)
            if "send_w" in it:
                it["send"] = W[it["send_w"]]["start"] - 0.03
            for k in ("src", "dir", "icon"):
                v = it.get(k)
                if v and (k != "icon" or re.search(r"\.(png|svg|jpe?g|webp)$", v, re.I)) and not v.startswith(("file:", "http", "data:")):
                    it[k] = "file://" + str((job / v).resolve() if not v.startswith("/") else v)
            for r in it.get("rows", []):
                v = r.get("icon")
                if v and re.search(r"\.(png|svg|jpe?g|webp)$", v, re.I) and not v.startswith(("file:", "http")):
                    r["icon"] = "file://" + str((job / v).resolve())
        for l in m.get("logos", []):
            if not l["src"].startswith(("file:", "http")):
                l["src"] = "file://" + str((job / l["src"]).resolve() if not l["src"].startswith("/") else l["src"])
    hide = set()
    for a, b in P.get("no_captions", []):
        hide |= set(range(a, b + 1))
    head = json.loads((job / "head.json").read_text()) if (job / "head.json").exists() else None
    if head and P.get("head_card") is False:      # a source with no usable background (replica tests): cut-out over a neutral panel
        head = {k: v for k, v in head.items() if k != "card"}
    title = P.get("title")
    if title:
        # the title's icon tiles: only a logo that passes logo_ok (her rule: a wordmark at 96 px is "no go")
        cand = title.get("logo") or next((b["media"]["logo"] for b in beats if (b.get("media") or {}).get("logo")), None)
        cpath = (cand or "").replace("file://", "")
        if cand and not cpath.startswith("/"):
            cpath = str((job / cpath).resolve())
        ok, why = logo_ok(cpath) if cand else (False, "no logo given")
        title["logo"] = ("file://" + cpath) if ok else None
        title["logo_check"] = why
        print(f"      title logo: {'USED' if ok else 'not used'} ({why})")
        title["until"] = beats[1]["t0"] if title.get("beats", 1) == 1 and len(beats) > 1 else beats[min(title.get("beats", 1), len(beats) - 1)]["t0"]
    J = {"fps": FPS, "duration": total, "tool": P.get("tool"), "head": head, "title": title, "beats": beats, "captions": captions(W, beats, set(P.get("em", [])), hide),
         "music": P.get("music"), "cta_word": P.get("cta_word"), "theme": P.get("theme", "clean"), "stage": P.get("stage", "dots"),
         "free": [[round(w["start"], 3), round(max(0.2, w["end"] - w["start"]), 3)] for w in W if re.sub(r"[^a-z]", "", w["w"].lower()) == "free"]}   # her rule: coins on every "free" (captioned or not)
    # A RENDERER'S OWN FRAME RATE WINS (her note 2026-11-20 "something is off on the eyes": beats.json said 30 frames at 15 fps for the
    # stars card, so every count frame was held twice and the digits stuttered). A generator that writes <dir>.json ({count, fps}),
    # like engine/starscard.mjs, sets the frames item's count + fps here, whatever beats.json says. Anything still under FPS after that
    # goes through smooth_frames (her pick 2026-11-20 "Yes, 30 fps"): no moving picture reaches her with a frame held twice.
    for b in beats:
        for it in (b.get("media") or {}).get("items") or []:
            if it.get("k") == "frames" and it.get("dir"):
                d_ = Path(str(it["dir"]).replace("file://", "")); d_ = d_ if d_.is_absolute() else job / d_
                sc_ = Path(str(d_).rstrip("/") + ".json")
                if sc_.exists():
                    meta = json.loads(sc_.read_text())
                    if (it.get("count"), it.get("fps")) != (meta["count"], meta["fps"]):
                        print(f"      frames: beat {b['id']} {d_.name} -> {meta['count']} frames at {meta['fps']} fps (the renderer's own rate)")
                    it["count"], it["fps"] = meta["count"], meta["fps"]
                elif not it.get("count") and d_.is_dir():      # no <dir>.json and no count written (record.mjs): count the files, 15 fps
                    it["count"], it["fps"] = len(list(d_.glob("*.jpg"))), it.get("fps") or 15
            if it.get("k") == "frames" and it.get("dir") and (it.get("fps") or 15) < FPS and (it.get("count") or 0) > 1:
                d_ = Path(str(it["dir"]).replace("file://", "")); d_ = d_ if d_.is_absolute() else job / d_
                if d_.is_dir():
                    o_, m2 = smooth_frames(d_, it.get("fps") or 15)
                    it["dir"] = ("file://" + str(o_)) if str(it["dir"]).startswith("file://") else str(o_) if Path(str(it["dir"])).is_absolute() else os.path.relpath(o_, job)
                    it["count"], it["fps"] = m2["count"], FPS
                    print(f"      frames: beat {b['id']} {d_.name} {m2['src_fps']} fps -> {FPS} fps ({m2['count']} frames, safety net)")
    # REF TRANSITIONS (forensic 2026-11-19, research/forensic-ref/REPORT.md): the SAME layout with a NEW picture = glitch swap on the
    # picture card (3 frames + a glitch sound); every layout change = a hard cut (the new picture fades in over 3 frames)
    pic = lambda b: (b.get("media") or {}).get("type") == "stack" and any(it.get("k") in ("image", "frames") for it in (b.get("media") or {}).get("items", []))
    # REF RHYTHM (her picks 2026-11-19: "Dark, like the reference", then navy = the end sting's colour; all 12 of his reels checked:
    # research/forensic-ref/16-nick-recipe-all-12.jpg). His screens WITHOUT his camera card (36-76 % of every reel, dark in 11 of 12) =
    # layout D here: the real page as a window card on the navy stage (comp.js dBox / navyStage). Engine rule, every v2 reel:
    # a B photo -> D; an A screen right after another light split -> D, so two light splits never run back to back.
    # The hook (AT), the stars card (locked A), the CTA and "cont" beats stay as they are.
    if J["theme"] == "v2":
        light = False
        for b in beats:
            m_ = b.get("media") or {}
            it_ = (m_.get("items") or [{}])[0]
            can = pic(b) and it_.get("k") in ("frames", "image") and "stars-card" not in str(it_.get("dir", "")) and not b.get("cont")
            if can and (b["layout"] == "B" or (b["layout"] == "A" and light)):
                b["layout"] = "D"; print(f"      rhythm: beat {b['id']} -> D (navy screen, page card, no camera)")
            if b["layout"] == "D":
                m_.pop("bleed", None); m_.pop("bleedH", None)
            light = b["layout"] in HEAD_LAYOUTS
    for i in range(1, len(beats)):
        if beats[i]["layout"] == beats[i - 1]["layout"] and pic(beats[i]) and pic(beats[i - 1]) and not beats[i].get("cont"):
            beats[i]["swap"] = "glitch"
    if P.get("sting", P.get("theme") == "v2") and STING.exists():
        J["sting"] = {"file": str(STING), "len": round(dur(STING), 3)}
    (job / "job.json").write_text(json.dumps(J, indent=1))
    return J


# ------------------------------------------------------------------ build
def head_enable(J):
    spans = []
    for b in J["beats"]:
        if b["layout"] in HEAD_LAYOUTS and b.get("head", True):
            if spans and abs(spans[-1][1] - b["t0"]) < 1e-3:
                spans[-1][1] = b["t1"]
            else:
                spans.append([b["t0"], b["t1"]])
    # frame-safe: a beat that starts at 1.467 owns the frame at 1.46667 (one-frame empty card, caught 2026-11-19)
    return "+".join(f"between(t,{a - 0.012:.3f},{b - 0.013:.3f})" for a, b in spans) or "0"


PACK = CFG.SFX_PACK                 # the second SFX pack (not in git; REEL_SFX_PACK)
# motion -> (folder, file, peak dBFS). Pack pairings are the ones its author uses in his own templates ("his") or we measured in
# his videos; her approved kit keeps typing-rule and the stat pop. Nothing here is a guess from a file name.
SOUND = {
    # her approved pairs first (skill/SFX-PAIRS.md: "only use allowed list paired with approved motion"); the pack fills the motions the sheet has no pair for
    "type":   (SFX_DIR, "typing__modern-keyboard__1386.mp3", -11),          # class typing: ONLY a prompt, command or search box; stops with the last letter
    "slide":  (PACK, "subtle woosh.mp3", -19),                              # a layout cut (the reference recipe; she called the sounds "good enough" 2026-11-19)
    "card":   (SFX_DIR, "card-in__paper-slide__1530.mp3", -16, 0.3),        # class card: a picture, card, window or panel slides in (peak 0.36 s in: starts 0.3 s early)
    "point":  (SFX_DIR, "list-pop__hard-pop__2364.mp3", -17),               # class pop: a list row pops in
    "label":  (SFX_DIR, "symbol-pop__soap-bubble-sound__2925.mp3", -16),    # class symbol: a pill, tag, badge, icon or logo tile pops in
    "title":  (PACK, "simple high pop.mp3", -15),                           # a title or key word popping in (pack author's own use, 4x)
    "answer": (SFX_DIR, "message-pop__message-pop-alert__2354.mp3", -17),   # class message: a chat message appears
    "stat":   (SFX_DIR, "stat-land__pop__2358.mp3", -13),                   # class stat: a big number lands
    "strike": (SFX_DIR, "highlighter__marker-squeak__2998.mp3", -15),        # class strike: a highlight / underline on a real screen (her note: yellow highlight has its pair)
    "count":  (SFX_DIR, "count-blips.mp3", -14),   # the STARS count (her pick 2026-11-19, option 2 "digital blips", locked); cut at the count's end
    "cash":   (SFX_DIR, "coin-cash__clinking-coins__1993.mp3", -14),
    "glitch": (SFX_DIR, "glitch.mp3", -20),
    "intro":  (SFX_DIR, "intro-riser.mp3", -16.4),             # her pick 2026-11-19 (riser 3, heard over her voice + the bed, then "5 % lower"): frame 0 of EVERY reel             # the reference's glitch swap (same layout, new picture): a short digital burst, faint (+4-5 dB over the bed in his reels)        # her rule 2026-11-19: the word "free" ALWAYS gets the money sound (option 1 coins), cut to the word's length
}


INTRO = {"ss": 1.4, "len": 1.6, "fade": 0.3}    # riser 3 cut as she heard it: from 1.4 s into the file, peak ~0.6 s into the reel, 0.3 s fade


def sfx_cues(J):
    """one sound per action, each on the motion it was approved for; typing lasts exactly as long as the letters; nothing within
    0.22 s of another, whooshes at least 0.8 s apart, never more than 3 in 1.5 s"""
    raw = []
    def add(kind, t, why, length=None):
        raw.append({"kind": kind, "t": round(t, 3), "len": length, "why": why})
    prev_lay = None
    for b in J["beats"]:
        m, d = b.get("media") or {}, b["t1"] - b["t0"]
        ty = m.get("type")
        if prev_lay is not None and b.get("layout") != prev_lay:      # the reference: a whoosh on every layout cut
            add("slide", b["t0"], "layout cut")
        prev_lay = b.get("layout")
        if ty in ("signature", "cta", "cta2"):
            add("title", m.get("ts2", b["t0"] + 0.45 * d) + (0.1 if ty == "cta" else 0), "key word lands")
        if ty == "stack":
            for it in m.get("items", []):
                k, t = it["k"], it["ts"]
                if k == "text":
                    (add("title", t, "key word pops") if it.get("anim") == "pop" else None)   # plain text typing on stays silent: keyboard = prompts only (SFX-PAIRS.md)
                elif k == "input": add("type", t + 0.15, "question types", min(len(it["t"]) / it.get("cps", 24), b["t1"] - t - 0.15))
                elif k == "code": add("type", t + 0.15, "command types", min(sum(map(len, it.get("lines", [it.get("t", "")]))) / it.get("cps", 30), b["t1"] - t - 0.15))
                elif k in ("logo", "pill", "files"): add("label", t, f"{k} pops in")
                elif k == "row": add("point", t, "row appears")
                elif k == "rows":
                    for i in range(len(it.get("rows", []))): add("point", t + i * it.get("stagger", 0.16), "row appears")
                elif k == "stat": add("stat", t + 0.1 + it.get("dur", 1.1) * 0.92, "number lands")
                elif k == "source": add("label", t, "source tag lands")
                elif k == "bubble": add("answer", t + (0 if it.get("side") != "left" else 0.12 + it.get("dur", 0.9)), "message sent" if it.get("side") != "left" else "answer complete")
                elif k == "frames" and "stars-card" in str(it.get("dir", "")):     # her rule: the stars card ALWAYS ticks while it counts, then pops
                    cl = 0.7 * it.get("count", 60) / it.get("fps", 30)
                    add("count", t, "stars count up", min(cl, b["t1"] - t)); add("stat", t + cl, "stars land")
                elif k in ("image", "frames"):
                    for s_ in it.get("sfx") or [{"kind": "card", "at": 0, "why": "picture slides in"}]:   # a renderer may declare its approved sounds
                        add(s_["kind"], t + s_.get("at", 0), s_.get("why", "declared by the picture"), min(s_["len"], b["t1"] - t - s_.get("at", 0)) if s_.get("len") else None)
        elif ty in ("terminal", "comment"):
            a0, a1 = (0.06, 0.76) if ty == "terminal" else (0.18, 0.53)
            add("type", b["t0"] + a0 * d, "text types", (a1 - a0) * d)
        elif ty == "stat": add("stat", b["t0"] + 0.70 * d, "number lands")
        elif ty in ("frames", "phone", "image", "shot"): add("card", b["t0"], "picture slides in")
        elif ty in ("list", "logos", "folders", "message", "docs", "chat"): add("card", b["t0"], "card slides in")
    # her notes 2026-11-19: riser 3 ONLY with the song she picked it on (Banana Cake; "the riser doesn't fit with this song at all" on
    # Digital Clouds) and ONCE per reel. A song opts in with "intro": "riser3" in job music / music library; any other song: no intro sound
    mu_ = J.get("music") or {}
    if mu_.get("intro") == "riser3" or "banana" in str(mu_.get("file", "")).lower():
        raw[:] = [c for c in raw if c["t"] > 0.3]              # the reference: frame 0 = the intro sound alone (it covers the hook picture)
        add("intro", 0.0, "intro riser (her pick: riser 3, Banana Cake only)", INTRO["len"])
    for b in J["beats"]:                                      # the reference: the glitch swap carries its own sound instead of the card slide
        if b.get("swap") == "glitch":
            raw[:] = [c for c in raw if not (c["kind"] == "card" and abs(c["t"] - b["t0"]) < 0.35)]
            add("glitch", b["t0"], "glitch swap (same layout, new picture)")
    # her rule 2026-11-19: EVERY spoken "free" = the coins, on the word, exactly as long as the word (min 0.2 s); it wins over any pop near it
    free = J.get("free") or [(w["s"], max(0.2, w["e"] - w["s"])) for c in J.get("captions", []) for w in c["words"] if re.sub(r"[^a-z]", "", w["w"].lower()) == "free"]
    for fs, fl in free:
        raw[:] = [c for c in raw if c["kind"] in ("slide", "type", "count") or abs(c["t"] - fs) > 0.25]
        add("cash", fs, "the word free", fl)
    raw.sort(key=lambda c: c["t"])
    out, typing_until, last_slide = [], -1, -9
    for c in raw:
        if c["kind"] in ("type", "count"):                    # duration-synced sounds: they own the air while they run
            if c["len"] and c["len"] > 0.25:
                out.append(c); typing_until = c["t"] + c["len"]
            continue
        if c["kind"] in ("cash", "intro"):                     # the word "free" and the intro: always heard (her rules), nothing filters them out
            out.append(c); continue
        if c["t"] < typing_until - 0.05:                      # nothing pops over the keys
            continue
        if c["kind"] == "slide" and c["t"] - last_slide < 0.8:
            continue
        prev = [o for o in out if o["kind"] != "type"]
        if prev and c["t"] - prev[-1]["t"] < 0.22:
            continue
        if len([o for o in prev if c["t"] - o["t"] < 1.5]) >= 3:
            continue
        out.append(c)
        if c["kind"] == "slide": last_slide = c["t"]
    for c in out:
        d_, f_, pk, *lead = SOUND[c["kind"]]
        c.update(file=str(d_ / f_), peak=pk, lead=lead[0] if lead else 0)
        if c["kind"] == "intro": c.update(ss=INTRO["ss"], fade=INTRO["fade"])
    gone = sorted({c["file"] for c in out if not Path(c["file"]).exists()})
    if gone:        # a sound this Mac lacks (pack files are bring-your-own, README): that motion stays silent, the reel still builds
        print(f"  warning: {len(gone)} sound file(s) missing, those motions are silent: " + ", ".join(Path(g).name for g in gone))
    return [c for c in out if Path(c["file"]).exists()]


def music_plan(J, job):
    mu = J.get("music") or {}
    appr = json.loads(CFG.MUSIC_LIST.read_text())["tracks"] if CFG.MUSIC_LIST.exists() else []
    if mu.get("file") and not Path(mu["file"]).exists():
        print(f"  warning: music file missing ({mu['file']}): no music under this reel (python3 engine/fetch_sfx.py fetches the library)")
        mu = {k: v for k, v in mu.items() if k != "file"}
        appr = []
    if not mu.get("file") and not appr:      # no music on this Mac: a silent bed keeps the mix graph the same
        sil = job / "work/silence.wav"
        sil.parent.mkdir(parents=True, exist_ok=True)
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(J["duration"] + 5), str(sil)])
        J["music"] = {**mu, "none": True}
        return str(sil), 0.0, mu.get("under_voice_db", 15.6)
    t = next((x for x in appr if mu.get("title", "").lower() in x["title"].lower()), appr[0]) if mu.get("title") or not mu.get("file") else None
    f = mu.get("file") or t["file"]
    return f, mu.get("source_in", t["source_in"] if t else 0.0), mu.get("under_voice_db", 15.6)


def build(job, a):
    t0 = time.time()
    J = compile_job(job)
    print(f"  job.json: {len(J['beats'])} beats, {len(J['captions'])} captions, {J['duration']:.1f} s")
    for mode in (["--review", "--captions"], []) + ((["--captions"],) if "--final" in a else ()):
        r = subprocess.run(["node", str(HERE / "render.mjs"), str(job)] + mode, capture_output=True, text=True)
        if r.returncode:
            sys.exit("render failed:\n" + (r.stderr or r.stdout)[-1500:])
        print("  " + r.stdout.strip().splitlines()[-1])
    en = head_enable(J)
    has_head = (job / "head_a.mp4").exists()
    voice = job / "voice.wav"
    mfile, m_in, under = music_plan(J, job)
    # music level: `under` dB below the voice's own loudness, measured, never guessed
    lv = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", sh(["ffmpeg", "-hide_banner", "-i", str(voice), "-af", "ebur128", "-f", "null", "-"]).stderr)[-1])
    lm = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", sh(["ffmpeg", "-hide_banner", "-ss", str(m_in), "-t", str(J["duration"]), "-i", mfile, "-af", "ebur128", "-f", "null", "-"]).stderr)[-1])
    mgain = (lv - under) - lm
    if (J.get("music") or {}).get("none"):
        mgain = -90
    outs = []
    for tag, rdir, cdir, sfx in (("review", "render", "captions-review", False),) + ((("final", "render", "captions", True), ("final-nosfx", "render", "captions", False)) if "--final" in a else ()):
        lst = job / f"{rdir}/list.txt"
        lst.write_text("".join(f"file 'beat-{b['id']:02d}.mp4'\n" for b in J["beats"]))
        clst = job / f"{cdir}/list.txt"
        clst.write_text("".join(f"file 'beat-{b['id']:02d}.mov'\n" for b in J["beats"]))
        cues = sfx_cues(J) if sfx else []
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst)]
        if has_head:
            cmd += ["-i", str(job / "head_rgb.mp4"), "-i", str(job / "head_a.mp4")]
        cmd += ["-f", "concat", "-safe", "0", "-i", str(clst)]
        ci = 3 if has_head else 1
        n = ci + 1
        cmd += ["-i", str(voice), "-ss", str(m_in), "-i", mfile]
        for c in cues:
            cmd += ["-i", c["file"]]
        v2 = J.get("theme") == "v2"
        clean_card = has_head and J.get("theme", "clean") in ("clean", "paper", "v2") and (J.get("head") or {}).get("card")
        if clean_card:
            cmd += ["-loop", "1", "-i", str(job / "work/cardmask.png"), "-i", str(job / "work/cut.mp4"), "-loop", "1", "-i", str(job / "work/popmask.png")]
            if v2:
                cmd += ["-loop", "1", "-i", str(job / "work/ring.png"), "-loop", "1", "-i", str(job / "work/above.png"), "-loop", "1", "-i", str(job / "work/outcard.png")]
                # her NEON camera ring (engine/ring.py, skill/reports/camera-border.md): one 6.5 s loop of 3 layers, inputs fi+5..fi+7
                cmd += sum((["-stream_loop", "-1", "-i", str(job / f"work/ring_{k}.mov")] for k in ("norm", "mul", "scr")), [])
        # CAPTION SYNC (found 2026-11-19 with the navy screens): the concatenated caption .mov clips drift a hair LATE, so overlay showed
        # the PREVIOUS caption frame on every frame (one frame behind; invisible while captions sat at one height, visible once D moved them).
        # setpts=N/(FPS*TB) on BOTH concatenated layers (the picture clips drift too: by beat 10 a frame early) pins frame n to frame n.
        # Gate: captions in sync at cuts.
        if clean_card:
            # clean look: her real footage inside a rounded card, her cut-out head popping over its top edge
            from_card = J["head"]["card"]; mk = job / "work/cardmask.png"
            fspans = "+".join(f"between(t,{b['t0'] - 0.012:.3f},{b['t1'] - 0.013:.3f})" for b in J["beats"] if b["layout"] == "F")
            fi = ci + 4 + len(cues)        # the full cut, after the card mask
            # her full frame with a slow push-in (1.00 -> 1.06 over the span): the big-face opening
            FULL = (f"[{fi}:v]scale=1146:2038,crop=1080:1920[ff];[v0][ff]overlay=0:0:enable='{fspans}'[v1];" if fspans else "[v0]null[v1];")
            if v2:
                # look v2 (board2): radius 28 card, a 2 px purple edge at 60 % that passes BEHIND her head, and a soft shadow under the part
                # of her that breaks out (CSS drop-shadow(0 18px 24px rgba(18,21,37,.28))); masks drawn 4x and scaled down (smooth corners)
                c = from_card; ct = c[1] - 920
                sh([sys.executable, "-c", f"""
from PIL import Image, ImageDraw
S = 4; box = ({c[0]} * S, {ct} * S, {c[0] + c[2]} * S, {ct + c[3]} * S)
def big(mode, bg): return Image.new(mode, (1080 * S, 1000 * S), bg)
m = big('L', 0); ImageDraw.Draw(m).rounded_rectangle(box, radius=28 * S, fill=255); m = m.resize((1080, 1000), Image.LANCZOS); m.save(r'{mk}')
Image.eval(m, lambda v: 255 - v).save(r'{job / "work/outcard.png"}')
r = big('RGBA', (0, 0, 0, 0)); ImageDraw.Draw(r).rounded_rectangle(box, radius=28 * S, outline=(99, 31, 248, 153), width=2 * S); r.resize((1080, 1000), Image.LANCZOS).save(r'{job / "work/ring.png"}')
p = Image.new('L', (1080, 1000), 0); ImageDraw.Draw(p).rectangle((0, 0, 1080, {ct + 64}), fill=255); p.save(r'{mk}'.replace('cardmask', 'popmask'))
a = Image.new('L', (1080, 1000), 0); ImageDraw.Draw(a).rectangle((0, 0, 1080, {ct - 1}), fill=255); a.save(r'{job / "work/above.png"}')
"""])
                # NEON RING (her pick 2026-11-19, option 2): line -> multiply tint -> screen glow (inside only), in RGB, on the strip under
                # the card top; composited after her card footage [v00] and BEFORE the head shadow + head pop, so it passes behind her head
                sh([sys.executable, str(HERE / "ring.py"), str(job)]); ry = json.loads((job / "work/ring.json").read_text())["y0"]
                RING = (f"[v00]split[vm][vs];[vs]crop=1080:{1920 - ry}:0:{ry},format=gbrp[rs0];[{fi + 5}:v]format=rgba[rn];[rs0][rn]overlay=0:0:format=gbrp:shortest=1[rs1];"
                        f"[{fi + 6}:v]format=gbrp[rm];[rs1][rm]blend=all_mode=multiply:shortest=1[rs2];[{fi + 7}:v]format=gbrp[rsc];[rs2][rsc]blend=all_mode=screen:shortest=1[rs3];"
                        f"[vm][rs3]overlay=0:{ry}:enable='{en}'[v01];")
            else:
                sh([sys.executable, "-c", f"from PIL import Image, ImageDraw; im=Image.new('L',(1080,1000),0); ImageDraw.Draw(im).rounded_rectangle(({from_card[0]},{from_card[1] - 920},{from_card[0] + from_card[2]},1100),radius=64,fill=255); im.save(r'{mk}'); d=ImageDraw.Draw(im); d.rectangle((0,0,1080,{from_card[1] - 920 + 64}),fill=255); im.save(r'{mk}'.replace('cardmask','popmask'))"])
            mi = ci + 3 + len(cues)        # after voice, music and the cues
            if v2:
                # HER NOTE 2026-11-19 ("the blurriness", her crop of the hair edge): the reference's head cut-out is CRISP, no shadow on the stage.
                # The head shadow is off (alpha x0, graph kept) and the head matte is choked ~1 px with a steeper edge (no wall fringe)
                # REF INTRO FLASH (forensic 2026-11-19, measured on his camera, frames 0-6): her footage (card + head, never the picture or
                # title) strobes over-exposed for 7 frames (his +75/+32/+56/+73/+54/+29/+56 % light) and is normal from frame 7
                # HARD flash like his (skin clipped white, hair stays dark): contrast 1+1.6k, brightness 0.36k, saturation 1+0.3k, k = his
                # measured strength per frame (light over normal / frame 0's); a plain brightness lift looked foggy on her brighter footage
                KF = [1.0, 0.42, 0.74, 0.97, 0.72, 0.38, 0.75]
                def fexp(fn):
                    e_ = fn(0)
                    for n_, k_ in reversed(list(enumerate(KF))): e_ = f"if(eq(n,{n_}),{fn(k_):.3f},{e_})"
                    return e_
                FS = 0.35       # her notes 2026-11-19: "too strong, I look like a ghost" -> 50 %, then "30 % more discreet" -> 35 % of the measured strength
                FLASH = f"eq=contrast='{fexp(lambda k: 1 + 1.6 * FS * k)}':brightness='{fexp(lambda k: 0.36 * FS * k)}':saturation='{fexp(lambda k: 1 + 0.3 * FS * k)}':eval=frame,"
                fc = (f"[1:v]{FLASH}split[r1][r2];[2:v]format=gray,split[ha0][hs0];[{fi + 1}:v]format=gray[pm];[ha0][pm]blend=all_mode=multiply:shortest=1,lut=c0='clip((val-70)*1.45\,0\,255)'[ha];[r1][ha]alphamerge[h];[{mi}:v]format=gray[cm];[r2][cm]alphamerge[hc];"
                      f"[{fi + 3}:v]format=gray[ab];[{fi + 4}:v]format=gray[oc];[hs0][ab]blend=all_mode=multiply:shortest=1,gblur=sigma=12,pad=1080:1018:0:18:black,crop=1080:1000:0:0[hs1];"
                      f"[hs1][oc]blend=all_mode=multiply:shortest=1,lut=c0=val*0[hs2];color=c=0x121525:s=1080x1000:r={FPS}[sc];[sc][hs2]alphamerge[shd];"
                      f"[0:v]setpts=N/({FPS}*TB)[b0];[b0][hc]overlay=0:920:shortest=1:enable='{en}'[v00];" + RING + f"[v01][shd]overlay=0:920:enable='{en}'[v02];[v02][h]overlay=0:920:enable='{en}'[v0];" + FULL + f"[{ci}:v]setpts=N/({FPS}*TB)[cap];[v1][cap]overlay=0:0[v];")
            else:
                fc = (f"[1:v]split[r1][r2];[2:v]format=gray[ha0];[{fi + 1}:v]format=gray[pm];[ha0][pm]blend=all_mode=multiply:shortest=1[ha];[r1][ha]alphamerge[h];[{mi}:v]format=gray[cm];[r2][cm]alphamerge[hc];"
                      f"[0:v]setpts=N/({FPS}*TB)[b0];[b0][hc]overlay=0:920:shortest=1:enable='{en}'[v00];[v00][h]overlay=0:920:enable='{en}'[v0];" + FULL + f"[{ci}:v]setpts=N/({FPS}*TB)[cap];[v1][cap]overlay=0:0[v];")
            mask_last = True
        else:
            mask_last = False
            fc = (f"[1:v][2:v]alphamerge[h];[0:v]setpts=N/({FPS}*TB)[b0];[b0][h]overlay=0:920:enable='{en}'[v0];" if has_head else f"[0:v]setpts=N/({FPS}*TB)[v0];") + f"[{ci}:v]setpts=N/({FPS}*TB)[cap];[v0][cap]overlay=0:0[v];"
        fc += f"[{n}:a]aresample=48000[vo];[{n + 1}:a]aresample=48000,volume={mgain:.2f}dB,afade=t=in:d=0.3,afade=t=out:st={J['duration'] - 0.5:.2f}:d=0.5[mu];"
        names = "[vo][mu]"
        for i, c in enumerate(cues):
            ss_, fd_ = c.get("ss", 0), c.get("fade", 0.08)       # a cue may start inside its file (the intro riser: its last 1.6 s)
            trim = f"atrim={ss_:.2f}:{ss_ + c['len']:.2f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0, c['len'] - fd_):.2f}:d={fd_:.2f}," if c.get("len") else ""
            pk = re.findall(r"max_volume: (-?[\d.]+) dB", sh(["ffmpeg", "-hide_banner", "-ss", f"{ss_:.2f}", "-t", f"{c.get('len') or 1.0:.2f}", "-i", c["file"], "-af", "volumedetect", "-f", "null", "-"]).stderr)
            gain = c["peak"] - float(pk[-1] if pk else 0)          # the cue's PEAK lands at its approved level (typing -11 dBFS)
            fc += f"[{n + 2 + i}:a]aresample=48000,{trim}volume={gain:.1f}dB,adelay={int(max(0, c['t'] - c.get('lead', 0)) * 1000)}:all=1[s{i}];"
            names += f"[s{i}]"
        fc += f"{names}amix=inputs={2 + len(cues)}:normalize=0:duration=first,alimiter=limit=0.89[mix];[mix]loudnorm=I=-14.3:TP=-1.0:LRA=9[a]" if not (J.get("music") or {}).get("none") else f"{names}amix=inputs={2 + len(cues)}:normalize=0:duration=first[a]"
        out = job / f"{tag}.mp4"
        vl, al, D = "[v]", "[a]", J["duration"]
        if tag != "review" and J.get("sting"):
            # her end sting after the last word, in the SAME encode (a second AAC pass strips the quiet sfx under her voice): its own
            # picture and its own sound at its approved level (loudnorm stays on the body only); the reel stays MONO like before (a stereo upmix
            # drops each channel 3 dB and the sfx-audible gate, measured in mono, misses the quiet cues), the sting is folded to mono at its level
            si = cmd.count("-i"); cmd += ["-i", J["sting"]["file"]]
            fc += (f";[v]trim=duration={D:.3f},setpts=PTS-STARTPTS,format=yuv420p,setsar=1[vb];[{si}:v]scale=1080:1920,fps={FPS},format=yuv420p,setsar=1[sv];"
                   f"[a]atrim=duration={D:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=mono[ab];[{si}:a]pan=mono|c0=0.5*c0+0.5*c1,aformat=sample_rates=48000:channel_layouts=mono[sa];"
                   f"[vb][ab][sv][sa]concat=n=2:v=1:a=1[vs][as]")
            vl, al, D = "[vs]", "[as]", D + J["sting"]["len"]
        cmd += ["-filter_complex", fc, "-map", vl, "-map", al, "-t", f"{D:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "medium" if tag != "review" else "veryfast",
                "-crf", "17" if tag != "review" else "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
        sh(cmd)
        outs.append(out.name)
        if sfx:
            (job / "sfx-cues.json").write_text(json.dumps(cues, indent=1))
    review(job, J)
    print(f"build done in {time.time() - t0:.0f} s -> {', '.join(outs)} + review.html")


# ------------------------------------------------------------------ review page
def review(job, J=None):
    J = J or json.loads((job / "job.json").read_text())
    rows = "".join(f"""<div class=row data-t0={b['t0']} data-t1={b['t1']} onclick="play({b['t0']},{b['t1']},this)">
      <div class=n>{b['id']}</div><div class=mid><div class=say>{b['say']}</div><div class=meta>{b['t0']:.1f}–{b['t1']:.1f} s · {(b.get('media') or {}).get('type','—')} · layout {b['layout']}</div>
      <input placeholder="note for beat {b['id']} (leave empty = fine)" onclick="event.stopPropagation()" data-id={b['id']}></div></div>""" for b in J["beats"])
    html = f"""<!doctype html><meta charset=utf-8><title>{job.name} — review</title><style>
body{{margin:0;background:#0e0820;color:#f4efff;font:16px/1.4 Poppins,system-ui;display:flex;gap:28px;padding:24px;height:100vh;box-sizing:border-box}}
video{{height:calc(100vh - 48px);border-radius:22px;box-shadow:0 20px 60px #000a;flex:none}} .list{{overflow:auto;flex:1;max-width:760px}}
.row{{display:flex;gap:16px;padding:12px 14px;border-radius:16px;cursor:pointer;border:2px solid transparent;align-items:flex-start}} .row:hover{{background:#1c1338}} .row.on{{border-color:#6f00ff;background:#1c1338}}
.n{{width:52px;height:52px;border-radius:14px;background:#fff;color:#6f00ff;font:700 28px/52px Poppins;text-align:center;flex:none}} .mid{{flex:1}} .say{{font-weight:600}} .meta{{color:#a99fca;font-size:13px;margin:2px 0 6px}}
input{{width:100%;box-sizing:border-box;background:#120b26;border:1px solid #3a2d66;border-radius:10px;color:#fff;padding:8px 10px;font:14px Poppins}}
button{{background:#6f00ff;color:#fff;border:0;border-radius:12px;padding:12px 18px;font:600 16px Poppins;cursor:pointer;margin:6px 8px 14px 0}} h2{{margin:0 0 4px}} .hint{{color:#a99fca;margin-bottom:10px}}
</style><video id=v src="review.mp4" controls playsinline></video><div class=list><h2>{job.name}</h2>
<div class=hint>Click a number to play that beat. Write a note only where something is wrong, then press “Copy my notes” and paste it to Claude. No notes = approved.</div>
<button onclick="v.currentTime=0;stop=1e9;v.play()">▶ Play all</button><button onclick="copyNotes()">Copy my notes</button><span id=ok></span>{rows}</div>
<script>let stop=1e9;const v=document.getElementById('v');function play(a,b,el){{document.querySelectorAll('.row').forEach(r=>r.classList.remove('on'));el.classList.add('on');v.currentTime=a+0.001;stop=b;v.play()}}
v.addEventListener('timeupdate',()=>{{if(v.currentTime>=stop-0.03){{v.pause();stop=1e9}}document.querySelectorAll('.row').forEach(r=>{{if(stop===1e9)r.classList.toggle('on',v.currentTime>=+r.dataset.t0&&v.currentTime<+r.dataset.t1)}})}});
function copyNotes(){{const n=[...document.querySelectorAll('input')].filter(i=>i.value.trim()).map(i=>'beat '+i.dataset.id+': '+i.value.trim());const t=n.length?n.join('\\n'):'approved, no notes';navigator.clipboard.writeText(t);document.getElementById('ok').textContent=' copied: '+(n.length||'no')+' note(s)'}}</script>"""
    (job / "review.html").write_text(html)


# ------------------------------------------------------------------ qa (the reference's measured numbers)
FIRST_REFS = CFG.JUDGE_REFS      # (REEL_JUDGE_REFS; default research/judge-refs, not in git) 3 of the reference's openings at 1.2 s (Df2VzsYPb0R, Dfg5JcTvzKZ, Dfpcc9pvFM9): the judge's yardstick


def first_screen_time(J):
    """the first split screen while the hook title is up (the reference's opening frame), ~1 s into it"""
    b = next((b for b in J["beats"] if b["layout"] in HEAD_LAYOUTS and b["t0"] < (J.get("title") or {}).get("until", 0)), None)
    return None if not b else round(min(b["t1"] - 0.1, b["t0"] + 1.0), 3)


def first_screen_pixels(job, J, f):
    """INTRO-SOP pixel checks on the real frame: her forehead breaks out of the camera card; no dead band in the column above her"""
    import numpy as np
    t = first_screen_time(J); out = []
    if t is None:
        return out
    png = job / "work/first-screen.png"
    sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", str(f), "-frames:v", "1", str(png)])
    card_top = (J.get("head") or {}).get("card", [0, 1370])[1]
    r = subprocess.run(["uv", "run", str(HERE / "matte.py"), "--face", str(png)], capture_output=True, text=True)
    try:
        fb = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        fb = None
    if not fb:
        out.append({"beat": 0, "problem": "first screen: no face found on the opening split screen"})
    elif card_top - fb[0] < 30:
        out.append({"beat": 0, "problem": f"first screen: her camera card starts {int(fb[0] - card_top)} px above her face top: only the hair breaks out (the reference: card top crosses at the eyes, forehead + hair pop)"})
    g = np.frombuffer(subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout, np.uint8).reshape(1920, 1080).astype(np.int16)
    band = g[230:card_top - 8, 60:1020]
    content = (np.abs(band - np.median(band, axis=1, keepdims=True)) > 45).sum(axis=1) > 4
    run = best = 0
    for c in content:
        run = 0 if c else run + 1; best = max(best, run)
    if best > 110:
        out.append({"beat": 0, "problem": f"first screen: a {best} px empty band in the column above her (the reference: one tight column, no band over 110 px)"})
    return out


JUDGE_PROMPT = """You are a senior product designer from Apple's Human Interface team. Open the image at {img} with the Read tool.
It shows the FIRST SCREEN of two different vertical short-form videos (Instagram reels), LEFT and RIGHT. You do not know who made either; judge only what you see.
Score EACH screen from 1 to 10 on every criterion. Be strict and concrete: 9-10 = Apple-grade, 5 = amateur, 2 = broken.
focal: the speaker's face is the first thing the eye lands on; nothing near it out-shouts it.
hierarchy: one clear reading order (face, title, picture, caption), each element in its own size and weight class.
spacing: title, picture and caption form one tight column with small even gaps; no dead bands of empty background.
contrast: the important things pop against the background; nothing washed out or muddy.
appeal: overall visual appeal; would it stop a thumb mid-scroll?
broll_relevance: the picture clearly shows what the title promises.
broll_appeal: the picture is rich, real and crisp and fills its frame (no half-empty card, no filler).
icons: icons or logos are crisp and help recognition (no icon at all scores 5; a blurry or unreadable one scores lower).
title: two short lines, one in a strong accent highlight, readable in one second.
caption: 1-3 plain bold words, not boxed, quieter than the title.
camera: the head breaks out of the camera frame top; the frame border is bold and clean.
colour: one strong accent colour used consistently; a calm background with a visible texture.
clutter: few separate things, nothing tiny, decorative or competing.
polish: alignment, rhythm, crispness; would Apple ship it?
Answer with ONE JSON object only: {{"left": {{"focal": n, "hierarchy": n, "spacing": n, "contrast": n, "appeal": n, "broll_relevance": n, "broll_appeal": n, "icons": n, "title": n, "caption": n, "camera": n, "colour": n, "clutter": n, "polish": n}},
"right": {{...the same keys...}}, "better": "left" or "right", "weakest": "<the single weakest thing of the weaker screen>", "fixes": ["<fix for the weaker screen>", "<fix>", "<fix>"]}}"""


def _judge_one(test_png, ref_png, out_jpg, swap):
    """one BLIND judge: our screen and one of the reference's, unlabelled, sides alternated; returns scores mapped back to test/ref"""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(str(CFG.FONTS / "InterVariable.ttf"), 34)
    left, right = (ref_png, test_png) if swap else (test_png, ref_png)
    sheet = Image.new("RGB", (2 * 552 + 12, 1030), "#ffffff"); d = ImageDraw.Draw(sheet)
    for i, (lab, src) in enumerate((("LEFT", left), ("RIGHT", right))):
        x = 12 + i * 552; sheet.paste(Image.open(src).convert("RGB").resize((540, 960)), (x, 60)); d.text((x, 10), lab, fill="#000", font=font)
    sheet.save(out_jpg, quality=90)
    sys.path.insert(0, str(CFG.LANE_WORKFLOWS))
    from skool_common import claude_run, extract_json
    r = claude_run(["claude", "-p", JUDGE_PROMPT.format(img=out_jpg), "--model", "sonnet", "--output-format", "json", "--tools", "Read", "--allowedTools", "Read",
                    "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", "", "--max-budget-usd", "0.6"],
                   capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=str(Path(out_jpg).parent))
    try:
        jj = json.loads(r.stdout); obj = extract_json(jj.get("result") or "") or {}; cost = float(jj.get("total_cost_usd") or 0)
    except Exception:
        obj, cost = {}, 0.0
    if not obj.get("left") or not obj.get("right"):
        return None
    t, f_ = (obj["right"], obj["left"]) if swap else (obj["left"], obj["right"])
    win = "test" if (obj.get("better") == "right") == swap is False or (obj.get("better") == ("right" if swap is False else "left")) else "ref"
    win = "test" if sum(t.values()) > sum(f_.values()) else "ref"
    return {"ref": Path(ref_png).stem, "swap": swap, "test": t, "ref": f_, "ratio": round(sum(t.values()) / max(1, sum(f_.values())), 3), "better": win,
            "weakest": obj.get("weakest", ""), "fixes": obj.get("fixes", []), "cost": round(cost, 4)}


def judge(job, J=None, f=None, png=None, tag="first-screen"):
    """INDEPENDENT BLIND JUDGE PANEL (her rules 2026-11-19): three separate Claude calls, each sees our first screen and ONE of the reference's openings
    side by side, unlabelled (it does not know which is whose), sides alternated, and scores both on 14 criteria. PASS = all 3 judges give ours
    >= 90 % of the reference's total and no criterion averages under 6. ~$0.10 a panel, run in parallel, cached by the frame's hash."""
    import hashlib
    from concurrent.futures import ThreadPoolExecutor
    png = Path(png or job / "work/first-screen.png")
    if not png.exists():
        return {"pass": False, "value": "no first-screen frame"}
    refs = sorted(FIRST_REFS.glob("*.png"))[:3]
    if len(refs) < 3:
        return {"pass": False, "value": f"missing judge reference frames ({CFG.JUDGE_REFS}); set REEL_NO_JUDGE=1 or REEL_JUDGE_REFS"}
    key = hashlib.sha1(png.read_bytes() + JUDGE_PROMPT.encode() + "".join(r.name for r in refs).encode()).hexdigest()[:16]
    cache = job / "judge.json"
    allr = json.loads(cache.read_text()) if cache.exists() else {}
    allr = allr if isinstance(allr.get(tag, {}), dict) and "test" not in allr else {}
    res = allr.get(tag) if (allr.get(tag) or {}).get("key") == key else None
    if res is None:
        with ThreadPoolExecutor(3) as ex:
            runs = list(ex.map(lambda ir: _judge_one(png, ir[1], str(job / f"work/judge-{tag}-{ir[0]}.jpg"), ir[0] % 2 == 1), enumerate(refs)))
        runs = [r for r in runs if r]
        if len(runs) < 3:
            return {"pass": False, "value": f"only {len(runs)}/3 judges answered"}
        crit = runs[0]["test"].keys()
        avg = {c: round(sum(r["test"][c] for r in runs) / 3, 1) for c in crit}
        res = {"key": key, "png": str(png), "runs": runs, "avg_test": avg, "avg_ref": {c: round(sum(r["ref"][c] for r in runs) / 3, 1) for c in crit},
               "cost": round(sum(r["cost"] for r in runs), 4)}
        allr[tag] = res; cache.write_text(json.dumps(allr, indent=1))
    ok3 = sum(r["ratio"] >= 0.9 for r in res["runs"]); lo = min(res["avg_test"], key=res["avg_test"].get)
    res["pass"] = ok3 == 3 and res["avg_test"][lo] >= 6
    res["value"] = f"{ok3}/3 >= 90 %; " + " ".join(f"{r['ratio']:.0%}" for r in res["runs"]) + f"; low {lo} {res['avg_test'][lo]}"
    return res


DRAWN_UI = {"input", "bubble", "rows", "files", "code", "row", "source"}       # skill/BROLL-SOP.md rule 1: drawn UI = find the real one


def brand_names(J):
    """KEY MOMENT names (BROLL-SOP rule 0): every brand in her logo library (MARKS.json name + aliases) + the job's own tool"""
    out = {}
    try:
        for slug, m in json.loads((HERE.parent / "assets/logos/MARKS.json").read_text()).items():
            for n in [m.get("name", slug)] + list(m.get("aliases") or []):
                out[re.sub(r"[^a-z0-9]", "", n.lower())] = slug
    except Exception:
        pass
    for n in [J.get("tool")] if J.get("tool") else []:
        out[re.sub(r"[^a-z0-9]", "", n.lower())] = re.sub(r"[^a-z0-9]", "", n.lower())
    for n, slug in (('pdf', 'pdf'), ('pdfs', 'pdf'), ('excel', 'excel'), ('csv', 'csv'), ('csvs', 'csv')):      # file formats are key moments too (her note: PDF)
        out.setdefault(n, slug)
    return {k: v for k, v in out.items() if len(k) >= 3}


def broll_sop(job, J, video):
    """skill/BROLL-SOP.md as a gate, BEFORE she sees a storyboard: (1) every brand she names lands in a beat that shows THAT brand
    (media "brand"), the first time full-bleed and starting <= 1.6 s before the word; (2) no drawn UI (chat, input, folder rows,
    terminal) unless the beat says why ("drawn_ok"), at most 2; (3) no 3 pale picture beats in a row (dark/bright rhythm)."""
    P, beats = [], J["beats"]
    caps = [w for c in J.get("captions", []) for w in c.get("words", [])]
    names, seen = brand_names(J), set()
    at = lambda t: next((b for b in beats if b["t0"] - 0.01 <= t < b["t1"]), None)
    for w in caps:
        raw = re.sub(r"[^\w]", "", w["w"]); n = raw.lower()
        if not raw or not raw[0].isupper() or n not in names:
            continue
        slug, b = names[n], at(w["s"]); m = (b or {}).get("media") or {}; first = slug not in seen; seen.add(slug)
        if not b or m.get("brand") != slug:
            P.append(f"key moment '{raw}' ({w['s']:.1f} s) lands in beat {b and b['id']}, not a {slug} shot (rule 0)"); continue
        locked_frame = (b["id"] == 1 and J.get("title")) or (slug == "github" and "stars-card" in json.dumps(m))   # skill/LOOK-LOCK.md: the hook's split card and the stars card are framed by design
        navy = b["layout"] == "D"            # her pick 2026-11-19 "Dark, like the reference": the brand as the big window card on navy (the reference shows tool names this way)
        if first and not m.get("bleed") and not locked_frame and not navy:
            P.append(f"key moment '{raw}': beat {b['id']} is not full-bleed (rule 0)")
        if first and w["s"] - b["t0"] > 1.6:
            P.append(f"key moment '{raw}': beat {b['id']} starts {w['s'] - b['t0']:.1f} s before the word (<= 1.6)")
    ok = 0
    for b in beats:
        m = b.get("media") or {}
        kinds = {it.get("k") for it in m.get("items", [])} if m.get("type") == "stack" else set()
        if kinds & {"image", "frames"} or not kinds & DRAWN_UI:
            continue
        if m.get("drawn_ok"):
            ok += 1
        else:
            P.append(f"beat {b['id']}: drawn UI ({', '.join(sorted(kinds & DRAWN_UI))}): show the real one (rule 1)")
    if ok > 2:
        P.append(f"{ok} drawn-UI beats with a reason: at most 2 (rule 1)")
    for b in beats:                          # her rule: GitHub stars ALWAYS on the stars card (engine/starscard.mjs), never a drawn stat or a page crop
        for it in ((b.get('media') or {}).get('items') or []):
            if it.get('gh') or 'web-stars' in str(it.get('dir', '')):
                P.append(f"beat {b['id']}: GitHub stars without the stars card (engine/starscard.mjs)")
    try:                                    # rule 4: the picture area of each picture beat, pale = bright + grey
        import numpy as np
        from PIL import Image
        run, worst = 0, 0
        for b in beats:
            m = b.get("media") or {}
            if b.get("layout") in ("F", "S") or m.get("type") in ("cta2", "cta", "comment", "signature", None):
                run = 0; continue
            png = job / "work" / f"sop-b{b['id']:02d}.png"
            sh(["ffmpeg", "-v", "error", "-y", "-ss", f"{b['t1'] - 0.25:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "crop=1080:860:0:0,scale=108:86", str(png)])
            hsv = np.asarray(Image.open(png).convert("HSV"), dtype=np.float32) / 255
            pale = hsv[..., 2].mean() > 0.80 and hsv[..., 1].mean() < 0.15
            run = run + 1 if pale else 0; worst = max(worst, run)
            if run == 3:
                P.append(f"beats up to {b['id']}: 3 pale picture beats in a row (rule 4: alternate dark / bright)")
    except Exception as e:
        P.append(f"rhythm check did not run: {e}")
    # --- her notes 2026-11-19 after "24/24 passed" on screens she could see were bad: each one is now a gate
    for b in beats:                          # her note: "sometimes the change is too fast, the user does not get to see it / flickers"
        d_ = b['t1'] - b['t0']
        if d_ < (0.8 if b.get('layout') == 'F' else 1.0):
            P.append(f"beat {b['id']}: on screen {d_:.2f} s (flicker; min 1.0 s, a face punch 0.8 s)")
    cues = json.loads((job / "sfx-cues.json").read_text()) if (job / "sfx-cues.json").exists() else []
    for b in beats:                          # chat / search / prompt typing ALWAYS has the typing sound
        its = (b.get("media") or {}).get("items") or []
        types = any(it.get("k") in ("input", "code") for it in its) or any(s_.get("kind") == "type" for it in its for s_ in (it.get("sfx") or []))
        if types and not any(c["kind"] == "type" and b["t0"] - 0.05 <= c["t"] < b["t1"] for c in cues):
            P.append(f"beat {b['id']}: text types with no typing sound")
    try:
        import numpy as np
        from PIL import Image
        g = lambda t, png: (sh(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, t):.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=108:192,format=gray", str(png)]),
                            np.asarray(Image.open(png), dtype=np.float32))[1]
        stills = []
        for b in beats:
            m, lay = b.get("media") or {}, b.get("layout")
            end = g(b["t1"] - 0.25, job / "work" / f"sop-e{b['id']:02d}.png")
            if lay != "F":                   # no half-empty screen: the longest run of blank rows
                flat = (end.std(axis=1) < 3.0) & (end.mean(axis=1) > 150)
                run = best = 0
                for f_ in flat:
                    run = run + 1 if f_ else 0; best = max(best, run)
                if best * 10 > 300:
                    P.append(f"beat {b['id']}: {best * 10} px of empty screen (half-empty; max 300)")
            a0, a1 = g(b["t0"] + 0.04, job / "work" / "sop-a0.png"), g(min(b["t1"] - 0.05, b["t0"] + 0.6), job / "work" / "sop-a1.png")
            rows = slice(20, 56) if (b["id"] == 1 and J.get("title")) else slice(0, 86)
            if (lay != "F" or b["id"] == 1) and np.abs(a1[rows] - a0[rows]).mean() < 1.2:
                P.append(f"beat {b['id']}: nothing appears in its first 0.6 s (static entrance)")
            if lay not in ("F", "S") and m.get("type") not in ("cta2", "signature", None):
                png = job / "work" / f"sop-t{b['id']:02d}.png"
                sh(["ffmpeg", "-v", "error", "-y", "-ss", f"{b['t1'] - 0.25:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "crop=1080:860:0:0", str(png)])
                stills.append((b["id"], str(png)))
        cuts = [round(b["t0"] * 30) for b in beats[1:]]       # her note "flickering awkwardly": no blank / faded frame at a cut
        for c in cuts:
            fr = [g((c + k) / 30 + 0.001, job / "work" / f"sop-c{k + 2}.png") for k in (-2, -1, 0, 1)]
            busy = [float(x.std()) for x in fr]
            if min(busy[1], busy[2]) < 0.6 * min(busy[0], busy[3]):
                P.append(f"cut at {c / 30:.2f} s: a blank or faded frame between screens (flash)")
        if stills:                           # rule 3: text in a picture is RELEVANT + READABLE (>= 24 px) and never a wall (> 90 words)
            r = subprocess.run(["uv", "run", str(HERE / "qa_text.py")] + [p_ for _, p_ in stills], capture_output=True, text=True, timeout=300)
            T_ = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else {}
            for bid, p_ in stills:
                t_ = T_.get(p_) or {}
                if t_.get("words", 0) > 90:
                    P.append(f"beat {bid}: a wall of text ({t_['words']} words)")
                elif t_.get("words", 0) >= 6 and 0 < t_.get("line_px", 99) < 24:
                    P.append(f"beat {bid}: text {t_['line_px']:.0f} px tall (unreadable on a phone; >= 24)")
    except Exception as e:
        P.append(f"screen checks did not run: {e}")
    return P


def qa(job):
    J = json.loads((job / "job.json").read_text()); W = json.loads((job / "words.json").read_text())
    f = job / ("final.mp4" if (job / "final.mp4").exists() else "review.mp4")
    res = []
    def gate(name, ok, val, want): res.append((name, bool(ok), val, want))
    d = dur(f) - ((J.get("sting") or {}).get("len", 0) if f.name == "final.mp4" else 0)      # the body; the sting is checked on its own below
    gate("length", 20 <= d <= 62, f"{d:.1f} s", "20-62 s (the reference 26-52)")
    gate("first word", W[0]["start"] <= 0.25, f"{W[0]['start']:.2f} s", "<= 0.25 s (the reference 0.0)")
    gate("tail", d - W[-1]["end"] <= 0.7, f"{d - W[-1]['end']:.2f} s", "<= 0.7 s (the reference <= 0.4)")
    # --- the cut, by ear (her note 2026-11-19: retakes, pauses and mistakes shipped because plain ASR hid them)
    rs = find_restarts(W)
    gate("no false starts / retakes", not rs, "; ".join(r[2] for r in rs)[:38] or "none", "0 (verbatim transcript)")
    _sd, _vd = sh(["ffmpeg", "-hide_banner", "-i", str(job / "voice.wav"), "-af", "silencedetect=noise=-34dB:d=0.22", "-f", "null", "-"]).stderr, dur(job / "voice.wav")
    sil = [float(d) for e, d in re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", _sd) if float(e) < _vd - 0.05]   # a pause running to the file end is the tail (own gate)
    gate("no silence", max(sil or [0]) <= 0.5, f"longest {max(sil or [0]):.2f} s", "<= 0.5 s at -34 dB")
    bs = broll_sop(job, J, f); (job / "qa-broll.json").write_text(json.dumps(bs, indent=1))
    gate("b-roll = SOP (key moments, real, rhythm)", not bs, (bs[0] if bs else "0 problems")[:60], "0 (skill/BROLL-SOP.md)")
    ev = sorted({round(b["t0"], 2) for b in J["beats"]} | {round(it["ts"], 2) for b in J["beats"] for it in (b.get("media") or {}).get("items", [])})
    bl = [b_ - a_ for a_, b_ in zip(ev, ev[1:] + [d])]
    gate("picture change", max(bl) <= 3.5 and sum(bl) / len(bl) <= 2.6, f"avg {sum(bl) / len(bl):.1f} s, longest {max(bl):.1f} s", "avg <= 2.6 s, none > 3.5 s (the reference 2.0, the reference 3.4)")
    # --- layout: nothing overflowing, clipped, colliding or off-screen, on every beat
    r = subprocess.run(["node", str(HERE / "render.mjs"), str(job), "--qa"], capture_output=True, text=True)
    lp = json.loads((job / "qa-layout.json").read_text()) if (job / "qa-layout.json").exists() else [{"beat": 0, "problem": r.stderr[-200:]}]
    fs = [x for x in lp if x["problem"].startswith(("first screen", "screen SOP"))]; lp = [x for x in lp if not x["problem"].startswith(("first screen", "screen SOP"))]
    gate("layout (overflow, clipping, collisions)", not lp, f"{len(lp)} problem(s)" + (f": beat {lp[0]['beat']} {lp[0]['problem'][:60]}" if lp else ""), "0")
    # --- every picture by its PIXELS once settled (her note 2026-12-07: a blank card and a logo cut off at 23 s passed every gate above)
    import qa_pictures
    qp = qa_pictures.check(job, f)
    gate("every picture readable (not blank, not cut off)", not qp, f"{len(qp)} problem(s)" + (f": {qp[0]['problem'][:60]}" if qp else ""), "0 (engine/qa_pictures.py)")
    if J.get("theme") == "v2" and J.get("title"):
        fs += first_screen_pixels(job, J, f)
        gate("every screen = the reference SOP (code)", not fs, f"{len(fs)} problem(s)" + (f": b{fs[0]['beat']} {fs[0]['problem'][:70]}" if fs else ""), "0 (skill/INTRO-SOP.md)")
        if os.environ.get("REEL_NO_JUDGE") != "1" and len(list(FIRST_REFS.glob("*.png"))) < 3:
            print(f"  note: blind judge panel off on this Mac (no reference frames in {FIRST_REFS}; REEL_JUDGE_REFS)")
        elif os.environ.get("REEL_NO_JUDGE") != "1":
            jr = judge(job, J, f)
            gate("first screen vs the reference (blind 3-judge panel)", jr.get("pass"), jr.get("value", "not run")[:38], "3/3 judges: ours >= 90 % of his, no line < 6")
    if J.get("theme") == "v2":               # her rule 2026-11-19 ("critical bug"): every screen = reel 1's look, or no storyboard (engine/look.py)
        import look
        lk = look.gate(job, J, f)
        gate("her look = reel 1 (camera card, ring, full-bleed, CTA)", not lk, f"{len(lk)} problem(s)" + (f": {lk[0][:60]}" if lk else ""), "0 (skill/LOOK-LOCK.md, all in qa-look.json)")
    # --- her footage card is real picture edge to edge (no smear, no black)
    if (job / "head_rgb.mp4").exists() and (J.get("head") or {}).get("card"):
        import numpy as np
        c = J["head"]["card"]; x0, y0, x1, y1 = c[0], c[1] - 920, c[0] + c[2], min(1000, c[1] - 920 + c[3])
        raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(d / 2), "-i", str(job / "head_rgb.mp4"), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        g = np.frombuffer(raw, np.uint8).reshape(1000, 1080)[y0:y1, x0:x1].astype(np.float32)
        dark = float((g[:, :6].mean() < 6) or (g[:, -6:].mean() < 6) or (g[-6:, :].mean() < 6))
        stripes = float(np.abs(np.diff(g[:, :40], axis=1)).mean() < 0.15 or np.abs(np.diff(g[:, -40:], axis=1)).mean() < 0.15)
        gate("footage card is real picture", not dark and not stripes, "black edge" if dark else "smeared edge" if stripes else "ok", "no black, no smear")
    # --- no one-frame flash: the FIRST and LAST frame of every beat with her footage card must hold footage (not the flat grey panel)
    if (job / "head_rgb.mp4").exists() and (J.get("head") or {}).get("card") and f.name == "final.mp4":
        import numpy as np
        c = J["head"]["card"]; bad = []
        for b in J["beats"]:
            if b["layout"] in HEAD_LAYOUTS and b.get("head", True):
                for fr in (round(b["t0"] * FPS), round(b["t1"] * FPS) - 1):
                    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f), "-vf", f"select=eq(n\\,{fr}),crop={c[2] - 120}:{min(c[3], 1900 - c[1]) - 60}:{c[0] + 60}:{c[1] + 30},scale=64:36", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
                    if len(raw) == 64 * 36 and np.frombuffer(raw, np.uint8).std() < 4: bad.append(f"beat {b['id']} frame {fr}")
        gate("no one-frame flash at cuts", not bad, ", ".join(bad[:3]) or "ok", "footage on the first and last frame of every beat")
    # --- her pick 2026-11-19 ("Yes, the reference's style" border, engine/ring.py v2): on the first screen the card's left edge shows a SOLID purple band
    # 10-18 px wide with no neon haze outside it (<= 3 px), and the white light in the ring loop moves ~420 px/s (210 +- 50 px in 0.5 s)
    if (J.get("head") or {}).get("card") and f.name == "final.mp4" and J.get("theme") == "v2" and (job / "work/ring_norm.mov").exists():
        import numpy as np
        cx0, cy0 = J["head"]["card"][0], J["head"]["card"][1]; b1 = J["beats"][0]; tm = (b1["t0"] + b1["t1"]) / 2
        rb = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{tm:.2f}", "-i", str(f), "-frames:v", "1", "-vf", f"crop=60:200:{cx0 - 24}:{cy0 + 120},format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
        a_ = np.frombuffer(rb, np.uint8).reshape(200, 60, 3).astype(float) / 255; mx, mn = a_.max(2), a_.min(2)
        pur = (a_[..., 2] > 0.55) & (a_[..., 1] < 0.45) & ((mx - mn) / (mx + 1e-6) > 0.45)
        wcol = np.median(pur.sum(1)); haze = np.median(pur[:, :20].sum(1))     # columns 0-19 = 24..5 px outside the card edge
        rl = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(job / "work/ring_norm.mov"), "-vf", "select='eq(n,0)+eq(n,15)',format=rgba", "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True).stdout
        hh_ = 1920 - json.loads((job / "work/ring.json").read_text())["y0"]; fr2 = np.frombuffer(rl, np.uint8).reshape(-1, hh_, 1080, 4)
        def wpos(q):
            w_ = (q[..., :3].min(2) > 235) & (q[..., 3] > 200); ys_, xs_ = np.where(w_); return (xs_.mean(), ys_.mean()) if len(xs_) > 20 else None
        p0, p1 = (wpos(fr2[0]), wpos(fr2[1])) if len(fr2) == 2 else (None, None)
        mv = float(np.hypot(p1[0] - p0[0], p1[1] - p0[1])) if p0 and p1 else 0.0
        gate("camera border = the reference style", 10 <= wcol <= 18 and haze <= 3 and 140 <= mv <= 260, f"band {wcol:.0f} px, haze {haze:.0f} px, light moves {mv:.0f} px / 0.5 s", "band 10-18, haze <= 3, light 160-260 px / 0.5 s (the reference 420 px/s)")
    # --- her note 2026-11-19 ("the blurriness", hair edge): the reference's head cut-out sits CRISP on the stage, no shadow/haze around it. The stage
    # 3-14 px outside her hair (above the card): 90 % of it within 7 levels of the clean stage (the old shadow measured 14.7, now 3.0).
    if (job / "head_a.mp4").exists() and (J.get("head") or {}).get("card") and f.name == "final.mp4" and J.get("theme") == "v2":
        import numpy as np
        from PIL import Image as _I, ImageFilter as _F
        b1 = J["beats"][0]; tm = (b1["t0"] + b1["t1"]) / 2; ly = J["head"]["layer"]; ct = J["head"]["card"][1]
        fb = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{tm:.2f}", "-i", str(f), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        ab = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{tm:.2f}", "-i", str(job / "head_a.mp4"), "-frames:v", "1", "-vf", f"scale={ly[2]}:{ly[3]}", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
        if len(fb) == 1080 * 1920 and len(ab) == ly[2] * ly[3]:
            g = np.frombuffer(fb, np.uint8).reshape(1920, 1080).astype(float); A = np.zeros((1920, 1080), np.uint8)
            A[ly[1]:ly[1] + ly[3], ly[0]:ly[0] + ly[2]] = np.frombuffer(ab, np.uint8).reshape(ly[3], ly[2])
            hm = _I.fromarray(((A > 128) * 255).astype(np.uint8)); near = np.array(hm.filter(_F.MaxFilter(29))) > 0; core = np.array(hm.filter(_F.MaxFilter(7))) > 0
            band = near & ~core; band[ct - 10:] = False; band[:, :60] = False; band[:, -60:] = False
            rows_ = np.arange(1920)[:, None]; clean = (A < 10) & ~near & (rows_ > ly[1]) & (rows_ < ct - 10)
            if band.sum() > 200 and clean.sum() > 1000:
                halo = float(np.percentile(np.median(g[clean]) - g[band], 90))      # tested: now 3.0, the old blur-12 28 % shadow 14.7
                gate("head cut-out crisp (no haze)", halo <= 7, f"stage {halo:.1f} levels darker next to her hair (p90)", "<= 7 (the reference: crisp, no shadow; her note)")
    # --- MOVING PICTURES AT THE REEL'S FRAME RATE (her note 2026-11-20 "something is off on the eyes" = the stars count at 15 fps, every
    # frame held twice; then her pick "Yes, 30 fps" for ALL of them): every frames item that moves (count > 1) plays at FPS, from its
    # renderer (<dir>.json) or the planner's safety net (smooth_frames, <dir>@30). Checked on the plan AND on the files: the folder
    # really holds count frames. NEGATIVE TEST: the same rule on the old item (30 frames at 15 fps) must say no.
    def smooth(it):
        return it.get("fps", 15) >= FPS
    made = [(b["id"], it) for b in J.get("beats", []) for it in ((b.get("media") or {}).get("items") or []) if it.get("k") == "frames" and (it.get("count") or 0) > 1]
    if made:
        def nfiles(it):
            d_ = Path(str(it.get("dir", "")).replace("file://", "")); d_ = d_ if d_.is_absolute() else job / d_
            return len(list(d_.glob("*.jpg")))
        slow = [f"beat {i} {Path(str(it.get('dir'))).name} {it.get('fps', 15)} fps" for i, it in made if not smooth(it)]
        short = [f"beat {i} {Path(str(it.get('dir'))).name} {nfiles(it)}/{it.get('count')} files" for i, it in made if nfiles(it) < it.get("count", 0)]
        gate("moving pictures at the reel's frame rate", not slow and not short and not smooth({"count": 30, "fps": 15}),
             f"{len(made)} moving picture(s), {'all at ' + str(FPS) + ' fps' if not slow else 'slow: ' + ', '.join(slow)}{'; missing frames: ' + ', '.join(short) if short else ''}; negative test (15 fps) {'ok' if not smooth({'fps': 15}) else 'FAILED'}",
             f">= {FPS} fps (no frame held twice), every frame on disk; a 15 fps item must fail")
    # STARS COUNT CRISP (same note): while the count runs fast, the digit row (1320x882 frame, x 300-1250, y 190-490) must be whole white
    # digits, not a smear of half digits: mid-grey pixels / (mid + white) <= 0.10 on every fast frame (measured: new 0.06, the old blurred
    # roll 0.25). NEGATIVE TEST: the same measure on a blurred copy of a frame must be > 0.10.
    stc = [it for _, it in made if "stars-card" in str(it.get("dir", ""))]
    if stc:
        from PIL import Image as _Im, ImageFilter as _IF
        import numpy as np
        def smear(im):
            a_ = np.asarray(im.convert("L").crop((300, 190, 1250, 490)), dtype=float); mid_ = ((a_ > 130) & (a_ < 215)).sum()
            return mid_ / max(1, (a_ >= 215).sum() + mid_)
        sd = Path(str(stc[0]["dir"]).replace("file://", "")); sd = sd if sd.is_absolute() else job / sd
        fr_ = sorted(sd.glob("*.jpg")); fast_ = fr_[3:max(4, int(len(fr_) * 0.6))]
        sm = max((smear(_Im.open(x)) for x in fast_), default=1); smn = smear(_Im.open(fast_[0]).filter(_IF.GaussianBlur(5))) if fast_ else 0
        gate("stars count crisp (no half digits)", sm <= 0.10 and smn > 0.10, f"smear max {sm:.3f} on {len(fast_)} fast frames; negative test (blurred copy) {smn:.3f}",
             "<= 0.10 (whole digits while fast); blurred copy > 0.10")
    # --- her picks 2026-11-19 ("Dark, like the reference", then navy = the end sting's colour): REF RHYTHM. Plan: no light split right after
    # another one on a screen the planner could turn dark, and no-camera navy screens (D) >= 25 % of the reel (the reference 36-76 %). Pixels, on
    # every D screen: navy corners (blue over red, mean 8-60), a page card much brighter than the stage, NO camera card at the bottom, white
    # words under the card. NEGATIVE TEST: the same pixel check on a light split screen must say no, or the gate fails.
    if J.get("theme") == "v2" and f.name == "final.mp4":
        import numpy as np
        def grab(t_):
            r_ = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t_:.2f}", "-i", str(f), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            return np.frombuffer(r_, np.uint8).reshape(1920, 1080, 3).astype(float) if len(r_) == 1920 * 1080 * 3 else None
        def dbox(b):                          # = comp.js dBox
            it_ = ((b.get("media") or {}).get("items") or [{}])[0]; h_ = min(1025, round(887 * (it_.get("h") or 860) / (it_.get("wd") or 1080)))
            return 96, 250 + round((1025 - h_) / 2), 887, h_
        def dark_screen(a, box):
            x, y, w, h = box
            cor = np.concatenate([a[60:200, 10:60].reshape(-1, 3), a[60:200, -60:-10].reshape(-1, 3), a[1780:1900, 10:60].reshape(-1, 3), a[1780:1900, -60:-10].reshape(-1, 3)])
            navy = 8 <= cor.mean() <= 60 and cor[:, 2].mean() > cor[:, 0].mean() + 6
            e_ = a[y + 40:y + h - 40, x - 4:x + 6]                     # the card's 2 px purple border (a dark logo / PDF card is not brighter than navy)
            page = (((e_[..., 2] > 150) & (e_[..., 2] - e_[..., 1] > 80) & (e_[..., 0] > e_[..., 1] + 10)).any(1)).mean() > 0.8
            nocam = a[min(1880, y + h + 230):1900, 200:880].mean() < 60
            cy = y + h + 101; cap = (a[cy:cy + 95, 100:980].min(2) > 225).mean() > 0.01
            return navy and page and nocam, cap
        cand = lambda b: (b.get("media") or {}).get("type") == "stack" and ((b.get("media") or {}).get("items") or [{}])[0].get("k") in ("frames", "image") \
            and "stars-card" not in str(((b.get("media") or {}).get("items") or [{}])[0].get("dir", "")) and not b.get("cont")
        two = [b2["id"] for b1, b2 in zip(J["beats"], J["beats"][1:]) if b1["layout"] in HEAD_LAYOUTS and b2["layout"] == "A" and cand(b2)]
        Ds = [b for b in J["beats"] if b["layout"] == "D"]; share = sum(b["t1"] - b["t0"] for b in Ds) / max(1e-6, J["duration"])
        okn, why = 0, []
        for b in Ds:
            rs_ = [dark_screen(a_, dbox(b)) for a_ in (grab(b["t0"] + (b["t1"] - b["t0"]) * q) for q in (0.35, 0.6, 0.85)) if a_ is not None]
            if rs_ and all(r[0] for r in rs_) and any(r[1] for r in rs_): okn += 1
            else: why.append(f"beat {b['id']}")
        lb = next((b for b in J["beats"] if b["layout"] == "A" and cand(b) and b.get("head", True)), None)
        la = lb and grab((lb["t0"] + lb["t1"]) / 2)
        neg = la is not None and lb is not None and not dark_screen(la, dbox(lb))[0]
        # CAPTIONS IN SYNC (found 2026-11-19: the caption layer ran one frame late; D screens made it visible as the old caption over the
        # new card): on the FIRST frame of every D screen after a split, the old caption's line (y 918-1013) must equal the bare picture
        # layer (render/beat-XX.mp4 frame 0). NEGATIVE TEST: the frame before the cut must NOT match it (the measure tells them apart).
        def grabn(n_):                        # by FRAME NUMBER (a time seek on final.mp4 can land one frame off)
            r_ = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f), "-vf", f"select=eq(n\\,{n_})", "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            return np.frombuffer(r_, np.uint8).reshape(1920, 1080, 3).astype(float) if len(r_) == 1920 * 1080 * 3 else None
        def base0(b):
            r_ = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(job / f"render/beat-{b['id']:02d}.mp4"), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
            return np.frombuffer(r_, np.uint8).reshape(1920, 1080, 3).astype(float) if len(r_) == 1920 * 1080 * 3 else None
        sync, negs = [], []
        for b1, b2 in zip(J["beats"], J["beats"][1:]):
            if b2["layout"] == "D" and b1["layout"] in HEAD_LAYOUTS:
                f0_ = round(b2["t0"] * FPS); fin, pre, bas = grabn(f0_), grabn(f0_ - 1), base0(b2)
                if fin is not None and pre is not None and bas is not None:
                    sync.append(float(np.abs(fin[918:1013, 100:980] - bas[918:1013, 100:980]).mean())); negs.append(float(np.abs(pre[918:1013, 100:980] - bas[918:1013, 100:980]).mean()))
        # MOVING LIGHT on the navy card (her note 2026-11-20 + Nate Herk's reel): in a ring just outside every D card, two frames 0.3 s
        # apart must differ (the light travelled ~144 px). NEGATIVE TEST: the same frame against itself must show 0 changed pixels
        # (and the build before the light, ship-14, measured 0 on every D: a still border cannot pass)
        def ring_moves(p_, q_, box):
            x, y, w, h = box; m_ = np.zeros((1920, 1080), bool)
            m_[max(0, y - 22):y + h + 22, max(0, x - 22):x + w + 22] = True; m_[y - 1:y + h + 1, x - 1:x + w + 1] = False
            return int((np.abs(p_ - q_).max(2)[m_] > 30).sum())
        lights, lneg = [], None
        for b in Ds:
            fm = round((b["t0"] + b["t1"]) / 2 * FPS); p_, q_ = grabn(fm), grabn(fm + 9)
            if p_ is not None and q_ is not None:
                lights.append((b["id"], ring_moves(p_, q_, dbox(b))))
                if lneg is None: lneg = ring_moves(p_, p_, dbox(b))
        gate("moving light on navy cards", bool(lights) and min(v for _, v in lights) >= 300 and lneg == 0,
             f"changed pixels round each card in 0.3 s: {', '.join(f'beat {i} {v}' for i, v in lights)}; negative test (same frame) {lneg}",
             ">= 300 on every D (the light moves); negative test 0")
        # WORD FADE (REPORT #7 / #34, the reference): a new word lands light grey and turns ink in 2-3 frames. On words in the light caption line
        # (y 918-1013, head layouts, not a caption's first word, the next word >= 7 frames away: a new word re-centres the line): pixels mid-grey on the word's first frame
        # that are ink 3 frames later. NEGATIVE TESTS: 3 frames later vs 6 frames later (steady text) must read ~0, and the build before
        # the fade (ship-14, words popping in ink) read 0 on every word.
        def fade_px(p_, q_):
            b0, b3 = p_[918:1013, 60:1020].mean(2), q_[918:1013, 60:1020].mean(2)
            return int(((b0 > 100) & (b0 < 225) & (b3 < 90)).sum())
        fw = []
        for c_ in J.get("captions", []):
            bc = next((b for b in J["beats"] if b["t0"] <= c_["t0"] < b["t1"]), None)
            if not bc or bc["layout"] not in HEAD_LAYOUTS: continue
            for i_, (w1, w2) in enumerate(zip(c_["words"], c_["words"][1:] + [None])):
                n0 = math.ceil((w1["s"] - 0.02) * FPS - 1e-6)
                if i_ and (w2 is None or w2["s"] - w1["s"] >= 7 / FPS) and n0 + 6 < bc["t1"] * FPS and n0 / FPS < c_["t1"] - 0.25: fw.append(n0)
        fw = fw[:: max(1, len(fw) // 6)][:6]; fv, fs_ = [], []
        for n0 in fw:
            p_, q_, r_ = grabn(n0), grabn(n0 + 3), grabn(n0 + 6)
            if p_ is not None and q_ is not None and r_ is not None: fv.append(fade_px(p_, q_)); fs_.append(fade_px(q_, r_))
        gate("caption words fade grey -> ink", len(fv) >= 3 and sum(v >= 120 for v in fv) >= len(fv) - 1 and max(fs_) < 40,
             f"grey->ink pixels per new word: {fv}; steady text {fs_}", ">= 120 on all words but one (the reference 2-3 f fade); steady text < 40")
        # TITLE WIDTH (REPORT #5, the reference): line 1 of the hook as wide as the purple pill under it: ink width / pill width 0.88-1.12 at 1.2 s.
        # NEGATIVE TESTS: a drawn line 430 px over a 590 px pill must fail; the build before (ship-14) measured 0.73.
        def title_ratio(a):
            r = a[240:506]; dark = r.max(2) < 90; pur = (r[..., 2] > 200) & (r[..., 0] > 70) & (r[..., 0] < 150) & (r[..., 1] < 80)
            prow = pur.mean(1) > 0.25
            if not prow.any(): return 0.0
            p0 = int(np.argmax(prow)); xs = np.where(dark[:p0].any(0))[0]; px_ = np.where(pur[prow].any(0))[0]
            return float((xs[-1] - xs[0]) / max(1, px_[-1] - px_[0])) if len(xs) > 20 and len(px_) else 0.0
        syn = np.full((1920, 1080, 3), 245.0); syn[262:350, 325:755] = 20; syn[372:500, 245:835] = (99, 31, 248)
        tr, trn = (title_ratio(grab(1.2)) if J.get("title") else 1.0), title_ratio(syn)
        gate("title line 1 as wide as the pill", 0.88 <= tr <= 1.12 and not 0.88 <= trn <= 1.12, f"line 1 / pill = {tr:.2f}; negative test (430 over 590) {trn:.2f}",
             "0.88-1.12 (the reference: both lines the same width); a narrow line must fail")
        gate("captions in sync at cuts", sync and max(sync) <= 4 and min(negs) >= 15,
             f"first D frame vs bare picture: max {max(sync) if sync else 0:.1f} levels; frame before the cut: min {min(negs) if negs else 0:.1f}", "<= 4 (no old caption); negative test >= 15")
        gate("dark screens = the reference rhythm (navy)", Ds and okn == len(Ds) and share >= 0.25 and not two and neg,
             f"{len(Ds)} navy screens, {share:.0%} of the reel, pixels ok {okn}/{len(Ds)}{' (' + ', '.join(why) + ')' if why else ''}, light splits in a row: {two or 'none'}, negative test {'ok' if neg else 'FAILED'}",
             "navy + page card + no camera + white words on every D; >= 25 % (the reference 36-76 %); no 2 light splits in a row; a light split must fail the check")
    # --- the reference transitions (forensic 2026-11-19, research/forensic-ref/REPORT.md): a same-layout picture swap = glitch: frame 0 already
    # shows the new picture (not a fade from empty) but SCRAMBLED (12 bands vs 4 frames later: median match <= 0.6 or a band shifted >= 6 px),
    # and from frame 4 it is clean (frame 4 vs 5: no band shifted sideways)
    gls = [b for b in J["beats"] if b.get("swap") == "glitch"]
    if gls and f.name == "final.mp4":
        import numpy as np
        def gframe(n, y0, y1):
            raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f), "-vf", f"select=eq(n\\,{n}),crop=1080:{y1 - y0}:0:{y0}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
            return np.frombuffer(raw, np.uint8).reshape(y1 - y0, 1080).astype(np.float32)
        def gbands(A, B, nb=12):
            ga, gb = np.diff(A, axis=1), np.diff(B, axis=1); h = A.shape[0] // nb; n_ = ga.shape[1]; out = []
            for i in range(nb):
                a, b_ = ga[i * h:(i + 1) * h], gb[i * h:(i + 1) * h]
                if np.abs(b_).mean() < 1: continue
                sc = {s_: float((a[:, 48 + s_:n_ - 48 + s_] * b_[:, 48:n_ - 48]).mean()) for s_ in range(-48, 49, 2)}
                bs = max(sc, key=sc.get); out.append((bs, sc[bs] / (np.sqrt((a ** 2).mean() * (b_ ** 2).mean()) + 1e-6)))
            return out
        bad_g = []
        for b in gls:
            y0, y1 = (520, 900) if b["layout"] == "AT" else (40, 840); f0 = round(b["t0"] * FPS)
            A, B, C = gframe(f0, y0, y1), gframe(f0 + 4, y0, y1), gframe(f0 + 5, y0, y1)
            g0, g3 = gbands(A, B), gbands(B, C)
            there = bool(g0) and max(c for _, c in g0) >= 0.15
            scrambled = there and (float(np.median([c for _, c in g0])) <= 0.6 or any(abs(s_) >= 6 and c >= 0.15 for s_, c in g0))
            clean = not any(abs(s_) >= 6 and c >= 0.15 for s_, c in g3)     # typing / counting may change letters, never shift bands
            if not (there and scrambled and clean): bad_g.append(f"beat {b['id']} ({'no picture on frame 0' if not there else 'not scrambled' if not scrambled else 'not clean by frame 4'})")
        gate("glitch on same-layout swaps", not bad_g, ", ".join(bad_g[:3]) or f"{len(gls)} swaps ok", "frame 0 = new picture scrambled, clean from frame 4 (the reference: 2 f before + 4 f after the cut)")
    # --- sound effects exist, at the reference's density, and can be heard
    if (job / "final-nosfx.mp4").exists() and (job / "sfx-cues.json").exists():     # final.mp4 HAS the sounds (2026-12-07); the no-sound twin is the reference
        import numpy as np
        cues = json.loads((job / "sfx-cues.json").read_text())
        gate("sfx density", len(cues) >= max(6, 0.2 * d), f"{len(cues)} cues = {len(cues) / d:.2f} per s", ">= 0.2 per s (the reference 0.17-0.75)")
        fr_ = J.get("free", []); fok = sum(1 for fs, fl in fr_ if any(c["kind"] == "cash" and abs(c["t"] - fs) < 0.05 and (c.get("len") or 9) <= fl + 0.01 for c in cues))
        gate("intro sound at most once", sum(1 for c in cues if c["kind"] == "intro") <= 1 and all(c["t"] < 0.05 for c in cues if c["kind"] == "intro"), f"{sum(1 for c in cues if c['kind'] == 'intro')} intro cue(s)", "0 or 1, on frame 0 only (her rule)")
        gate("free = the coins", fok == len(fr_), f"{fok}/{len(fr_)} spoken 'free'", "every 'free' gets the coins, as long as the word (her rule 2026-11-19)")
        def pcm(f_): return np.frombuffer(subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(f_), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout, np.int16).astype(np.float32) / 32768
        a_, b_ = pcm(job / "final.mp4"), pcm(job / "final-nosfx.mp4"); n_ = min(len(a_), len(b_)); df = a_[:n_] - b_[:n_]
        heard = sum(1 for c in cues if 20 * np.log10(np.sqrt(np.mean(df[int(c["t"] * 16000):int((c["t"] + 0.3) * 16000)] ** 2)) + 1e-9) > -42)
        gate("sfx audible", heard >= 0.85 * len(cues), f"{heard}/{len(cues)} cues heard", ">= 85 % above -42 dBFS")
    gate("every beat has a picture", all((b.get("media") or {}).get("type") or b["layout"] == "F" for b in J["beats"]), "", "100 %")
    head = sum(b["t1"] - b["t0"] for b in J["beats"] if b["layout"] in FACE_LAYOUTS) / d
    gate("her face on screen", 0.45 <= head <= 0.9, f"{head:.0%}", "45-90 % (the reference ~65 %)")
    gate("hook shows her + title", J["beats"][0]["layout"] == "AT" and J.get("title"), J["beats"][0]["layout"], "AT split screen from frame 1 (the reference), 2-line title")
    cw = [len(c["words"]) for c in J["captions"]]
    gate("caption size", max(cw) <= 3 and max(len(" ".join(w["w"] for w in c["words"])) for c in J["captions"]) <= 19, f"max {max(cw)} words", "<= 3 words, <= 19 characters")
    emn = sum(w["em"] for c in J["captions"] for w in c["words"]) / max(1, len(W))
    gate("keyword accents", 0.06 <= emn <= 0.25, f"{emn:.0%} of words", "6-25 % (the reference ~12 %)")
    types = {(b.get("media") or {}).get("type") for b in J["beats"]} | {"item:" + it["k"] for b in J["beats"] for it in (b.get("media") or {}).get("items", [])}
    gate("b-roll variety", len(types) >= 3, ", ".join(sorted(map(str, types))), ">= 3 kinds of picture")
    lays = [b["layout"] for b in J["beats"]]
    gate("layout rhythm", all(len(set(lays[i:i + 6])) > 1 for i in range(max(1, len(lays) - 5))) and len(set(lays)) >= 3, " ".join(lays), "3+ layouts, never 6 alike in a row")
    lu = re.findall(r"I:\s+(-?[\d.]+) LUFS", sh(["ffmpeg", "-hide_banner", "-i", str(f), "-af", "ebur128", "-f", "null", "-"]).stderr)
    gate("loudness", lu and -15.3 <= float(lu[-1]) <= -13.3, f"{lu[-1] if lu else '?'} LUFS", "-14.3 ± 1 LUFS (the reference -14.3)")
    if J.get("sting") and f.name == "final.mp4":
        sd = dur(f) - d
        gate("end sting at the end", abs(sd - J["sting"]["len"]) < 0.1, f"{sd:.2f} s", f"{J['sting']['len']:.1f} s, after the last word")
    gate("CTA card", (J["beats"][-1].get("media") or {}).get("type") in ("comment", "cta", "cta2"), (J["beats"][-1].get("media") or {}).get("type"), "last beat = comment card")
    bad = [r for r in res if not r[1]]
    for n, ok, v, want in res:
        print(f"  {'PASS' if ok else 'FAIL'}  {n:28s} {v:38s} want {want}")
    (job / "qa.json").write_text(json.dumps([{"gate": n, "pass": ok, "value": v, "want": want} for n, ok, v, want in res], indent=1))
    print(f"qa: {len(res) - len(bad)}/{len(res)} pass")
    return 1 if bad else 0


def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    cmd, job = a[0], Path(a[1]).resolve()
    if cmd == "intake": intake(job, a)
    elif cmd == "words":
        W = load_words(job, (json.loads((job / "beats.json").read_text()).get("fix") if (job / "beats.json").exists() else None))
        line = ""
        for i, w in enumerate(W):
            line += f"{i}:{w['w']} "
            if re.search(r"[.!?]$", w["w"]):
                print(f"[{W[i]['end']:.1f}s] {line}"); line = ""
        if line: print(line)
    elif cmd == "frames":       # reel.py frames <job> <url|file> <name> [--fps 30] [--ss 0] [--t 8]  -> <job>/frames/<name>/0001.jpg ... (a GIF / mp4 as moving b-roll)
        # 30 fps = the reel's own rate (her pick 2026-11-20 "Yes, 30 fps"); <name>.json {count, fps} tells the planner
        out = job / "frames" / a[3]; out.mkdir(parents=True, exist_ok=True)
        for old_ in out.glob("*.jpg"): old_.unlink()          # a re-cut never keeps stale frames past its new count
        o = lambda n, d: a[a.index(n) + 1] if n in a else d
        fps_ = int(o("--fps", str(FPS)))
        sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", o("--ss", "0"), "-t", o("--t", "10"), "-i", a[2], "-vf", (f"crop={o('--crop', '')}," if "--crop" in a else "") + f"fps={fps_},scale='min(1400,iw)':-2", "-q:v", "3", str(out / "%04d.jpg")])
        n = len(list(out.glob("*.jpg"))); im = sh(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out / "0001.jpg")]).stdout.strip()
        (job / "frames" / f"{a[3]}.json").write_text(json.dumps({"count": n, "fps": fps_}))
        print(json.dumps({"type": "frames", "dir": f"frames/{a[3]}", "count": n, "fps": fps_, "size": im}))
        # a clip must be ONE shot with a picture in every frame (her note 2026-12-07: the «source» clip ran into the demo's next
        # scene: a blank card, then a logo cut off): a scene cut or a flat frame inside the clip stops here, with the times to use
        import numpy as np
        from PIL import Image
        G = [np.asarray(Image.open(f_).convert("L").resize((64, 36)), np.float32) for f_ in sorted(out.glob("*.jpg"))]
        cuts = [i for i in range(1, len(G)) if np.abs(G[i] - G[i - 1]).mean() > 28]
        flat = [i for i, g_ in enumerate(G) if g_.std() < 6]
        if cuts or flat:
            first = min(cuts + flat); ss_ = float(o("--ss", "0"))
            sys.exit(f"frames STOP: {a[3]} has {'a scene cut' if cuts and first == cuts[0] else 'a blank frame'} at +{first / fps_:.2f} s "
                     f"(source {ss_ + first / fps_:.2f} s). One shot only: use --t {max(0.5, first / fps_ - 0.1):.1f} or another --ss.")
    elif cmd == "build": build(job, a)
    elif cmd == "review": review(job)
    elif cmd == "qa": sys.exit(qa(job))
    elif cmd == "judge":        # reel.py judge <job> [--png first-screen.png] [--tag name]: the blind 3-judge panel on one frame (calibration: the old frame must lose 3/3)
        o = lambda n, d: a[a.index(n) + 1] if n in a else d
        r = judge(job, png=o("--png", None), tag=o("--tag", "first-screen"))
        for x in r.get("runs", []):
            print(f"  vs {x['ref']}: ours {sum(x['test'].values())} / the reference {sum(x['nick'].values())} = {x['ratio']:.0%}  (better: {x['better']})  weakest: {x['weakest'][:90]}")
        print(f"  {'PASS' if r.get('pass') else 'FAIL'}  {r.get('value')}  cost ${r.get('cost', 0)}")
    else: sys.exit(__doc__)


main()
