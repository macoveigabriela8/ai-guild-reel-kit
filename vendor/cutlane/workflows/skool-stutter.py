#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "soundfile", "pillow>=10"]
# ///
"""skool-stutter.py — takes out the repeats she does not mark with «cut cut» (her 2026-10-16: «from one app, from one app to another» at 7:36).

    uv run workflows/skool-stutter.py <job> [--apply]

WHY THE TEXT CHECKS MISSED IT: the speech recogniser (Whisper) collapses a stutter («from one app ... from one app to another» becomes ONE «from one
app to another») and the aligner then slides the surviving words over the dead air, so words.json shows a 2.7 s hole between «data» and «from» and
no repeated words anywhere: the repeat detectors (which read words) have nothing to compare. The repeat is only in the AUDIO.

WHAT THIS DOES (audio first, text second):
  1. for every kept segment, every gap between two consecutive words of >= 0.7 s is a candidate;
  2. the gap's raw audio is measured: frames well above the clip's noise floor (>= 0.25 s of sound) mean speech or noise sits in the hole;
  3. those gap slices are packed into ONE wav (0.6 s of silence between them) and transcribed standalone, so Whisper has no neighbouring words to
     deduplicate against (one call for the whole job, ~10 s);
  4. the gap words are compared with the words right AFTER the gap (and BEFORE it): the gap saying what comes next («from one app» then «from one app to
     another») is a stutter / restart = the earlier attempt is cut and the later take wins (her rule); the gap holding words that are NOWHERE else is a
     real dropped phrase = a named warning, never touched; no words (breath, click, hum) = left alone.
  5. a stutter is cut by splitting the segment: [start .. end of the word before the gap + 0.05] and [start of the next word - 0.05 .. end]: ONE shared
     boundary never overlaps; pieces under 0.3 s are dropped instead of kept; hand-kept segments («keep»: true) are never touched.
Without --apply nothing is written. Output review/stutter-check.json + .md; backup transcript/cuts.pre-stutter.json. Soft: a failure leaves the cuts as
they are. Run before the chapter check (the chapters then see the clean text).
"""
import argparse, json, re, subprocess, sys, tempfile
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))
from skool_common import session_kept  # noqa: E402
MIN_GAP = 0.7          # s between two words that makes a candidate
MIN_SOUND = 0.25       # s of sound inside the gap before it is worth listening to
SR = 16000


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def raw_audio(J, clip, cache):
    if clip in cache:
        return cache[clip]
    import soundfile as sf
    src = Path(J) / "raw" / clip
    if not src.exists():
        raise FileNotFoundError(src)
    tmp = Path(tempfile.mkdtemp()) / "a.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(SR), str(tmp)], check=True)
    x, _ = sf.read(tmp); cache[clip] = x.astype(np.float32); return cache[clip]


def sound_seconds(x, t0, t1, floor_db):
    a, b = int(max(0, t0) * SR), int(t1 * SR)
    seg = x[a:b]
    if len(seg) < SR * 0.05:
        return 0.0
    step = int(SR * 0.02)
    n = len(seg) // step
    fr = seg[: n * step].reshape(n, step)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(axis=1)) + 1e-9)
    return float((db > floor_db + 12).sum() * 0.02)


def same(a, b):
    """word equality that forgives what Whisper does to a half-heard word («app» / «up», «apps»)"""
    import difflib
    if a == b:
        return True
    if len(a) < 2 or len(b) < 2:
        return False
    if abs(len(a) - len(b)) <= 1:                          # one letter off («up» / «app», «apps» / «app»)
        sm = difflib.SequenceMatcher(None, a, b)
        if sum(m.size for m in sm.get_matching_blocks()) >= max(len(a), len(b)) - 1:
            return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _drop_loops(g):
    """remove runs of 3 or more identical consecutive words (a recogniser loop)"""
    out, i = [], 0
    while i < len(g):
        j = i
        while j < len(g) and g[j] == g[i]:
            j += 1
        if j - i < 3:
            out += g[i:j]
        i = j
    return out


def is_prefix_repeat(g, nxt):
    """the gap words are the start (or, for a clipped first word, the start from the 2nd/3rd word on) of what comes next. E101: the standalone hearing of a gap slice often picks up
    garbage at its tail («how do you UNLIKELY» for a false start «but how do you», first word clipped): a run of 3+ words (or all but the last of 2+) matching the start of the next speech,
    at an offset of 0-2 words, is a repeat too"""
    for j in (0, 1, 2):
        part = nxt[j:j + len(g)]
        if len(part) == len(g) and all(same(a, b) for a, b in zip(g, part)) and (len(g) >= 2 or j == 0):
            return True
        lcp = 0
        for a, b in zip(g, nxt[j:]):
            if not same(a, b):
                break
            lcp += 1
        if lcp >= 3 or (lcp >= 2 and lcp >= len(g) - 1 and j == 0):    # three words in a row that the next speech starts with again = a false start; the tail of a gap hearing is often garbage
            return True
    return False


def silences(x, t0, t1, floor_db, min_len=0.04):
    """[(start, end)] runs of frames below floor + 6 dB inside [t0, t1], 10 ms frames"""
    a, b = int(max(0, t0) * SR), int(t1 * SR); step = int(SR * 0.01)
    seg = x[a:b]; n = len(seg) // step
    if n < 2:
        return []
    db = 20 * np.log10(np.sqrt((seg[: n * step].reshape(n, step) ** 2).mean(axis=1)) + 1e-9)
    quiet = db < floor_db + 6
    out, i = [], 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.01 >= min_len:
                out.append((max(0, t0) + i * 0.01, max(0, t0) + j * 0.01))
            i = j
        else:
            i += 1
    return out


def logmel(x, n_mels=40):
    """log-mel frames (25 ms / 10 ms) with the channel mean removed, so the same words in a different loudness still match"""
    n_fft, hop = 400, 160
    n = 1 + (len(x) - n_fft) // hop
    if n < 3:
        return None
    win = np.hanning(n_fft)
    fr = np.stack([x[i * hop:i * hop + n_fft] * win for i in range(n)])
    sp = np.abs(np.fft.rfft(fr, axis=1)) ** 2
    mel = lambda h: 2595 * np.log10(1 + h / 700); imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    hz = imel(np.linspace(mel(80), mel(7600), n_mels + 2)); bins = np.floor((n_fft + 1) * hz / SR).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        l, c, r = bins[m - 1], bins[m], bins[m + 1]
        for k in range(l, c):
            fb[m - 1, k] = (k - l) / max(1, c - l)
        for k in range(c, r):
            fb[m - 1, k] = (r - k) / max(1, r - c)
    m = np.log(sp @ fb.T + 1e-8)
    return m - m.mean(axis=0)


def dtw_cost(A, B):
    """cost per frame of the best match of the whole burst A inside the speech B (open begin / end on B, cosine distance)"""
    An = A / (np.linalg.norm(A, axis=1, keepdims=True) + 1e-9); Bn = B / (np.linalg.norm(B, axis=1, keepdims=True) + 1e-9)
    C = 1 - An @ Bn.T
    n, m = C.shape
    D = np.full((n + 1, m + 1), 1e9); D[0, :] = 0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = C[i - 1, j - 1] + min(D[i - 1, j], D[i, j - 1], D[i - 1, j - 1])
    return float(D[n, 1:].min() / n)


SIM_MAX = 0.19      # cost per frame at or under which the burst IS the speech that follows (measured on the JSON lesson: true repeats 0.11-0.16, the next 0.23+)


def _in_play(J):
    """C2 (review r1): a demo sample she plays is the app's voice: a repeat inside it is the sample's own text, never her stumble"""
    import playback as PB
    sp = PB.spans(J)
    return lambda clip, t: any(x - 0.05 <= float(t) <= y + 0.05 for x, y in sp.get(Path(clip).name, []))


def check(J, log=print, apply=True):
    import soundfile as sf
    J = Path(J)
    inpl = _in_play(J)
    cd = json.load(open(J / "transcript/cuts.json")); segs = cd["segments"]
    wj = json.load(open(J / "transcript/words.json"))
    words = {c["clip"]: sorted(c["words"], key=lambda w: w["start"]) for c in wj["clips"]}
    cache, cands = {}, []
    for si, s in enumerate(segs):
        if s.get("keep"):
            continue
        ws = [w for w in words.get(s["clip"], []) if w["start"] >= s["start"] - 0.02 and w["end"] <= s["end"] + 0.05]
        try:
            x = raw_audio(J, s["clip"], cache)
        except Exception as e:
            return {"status": f"raw audio unreadable ({str(e)[:60]})", "findings": []}
        fl = cache.get(("floor", s["clip"]))
        if fl is None:
            step = int(SR * 0.05); n = len(x) // step
            db = 20 * np.log10(np.sqrt((x[: n * step].reshape(n, step) ** 2).mean(axis=1)) + 1e-9)
            live = db[db > -90]                           # E101: a hard-gated mic is DIGITAL ZERO between words (-100 dB): a 10th-percentile floor of -180 dB made every real noise floor look like speech
            fl = float(np.percentile(live if len(live) > 20 else db, 10)); cache[("floor", s["clip"])] = fl
        for k in range(len(ws) - 1):
            g0, g1 = ws[k]["end"], ws[k + 1]["start"]
            if g1 - g0 < MIN_GAP or inpl(s["clip"], g0):
                continue
            snd = sound_seconds(x, g0 + 0.06, g1 - 0.06, fl)
            if snd >= MIN_SOUND:
                back = [r for r in silences(x, ws[k]["end"] - 0.9, ws[k]["end"] + 0.1, fl, 0.02) if r[0] > ws[k]["start"] + 0.08]
                b0 = (back[-1][0] + back[-1][1]) / 2 if back else g0 + 0.05
                quiet = [r for r in silences(x, b0 + 0.2, ws[k + 1]["start"] + 0.05, fl, 0.2)]
                b1 = quiet[0][0] if quiet else g1 - 0.05
                cost = None
                if b1 - b0 >= 0.25:
                    A = logmel(x[int(b0 * SR):int(b1 * SR)]); t0 = ws[k + 1]["start"] - 0.05
                    B = logmel(x[int(t0 * SR):int((t0 + (b1 - b0) * 1.5 + 0.3) * SR)])
                    if A is not None and B is not None:
                        cost = round(dtw_cost(A, B), 3)
                cands.append({"seg": si, "k": k, "g0": g0, "g1": g1, "b0": b0, "b1": b1, "cost": cost, "sound": round(snd, 2), "prev": [w["w"] for w in ws[max(0, k - 3):k + 1]],
                              "next": [w["w"] for w in ws[k + 1:k + 8]], "_w": ws})
    findings = []
    if not cands:
        res = {"status": "no gap holds sound", "findings": []}
    else:
        # one wav: the gap slices with 0.6 s of silence between, transcribed standalone
        parts, offs, t = [], [], 0.0
        for c in cands:
            x = cache[segs[c["seg"]]["clip"]]
            sl = x[int((c["g0"] + 0.02) * SR):int((c["g1"] - 0.02) * SR)]
            offs.append((t, t + len(sl) / SR)); parts += [sl, np.zeros(int(SR * 0.6), np.float32)]; t += len(sl) / SR + 0.6
        tmpd = Path(tempfile.mkdtemp()); wav = tmpd / "gaps.wav"; sf.write(wav, np.concatenate(parts), SR)
        subprocess.run([sys.executable, str(ROOT / "workflows/transcribe-fast.py"), "--file", str(wav), "--out", str(tmpd / "gaps.json")], check=True, capture_output=True)
        gw = [w for c in json.load(open(tmpd / "gaps.json"))["clips"] for w in c["words"]]
        for c, (o0, o1) in zip(cands, offs):
            g = [norm(w["w"]) for w in gw if o0 - 0.05 <= (w["start"] + w["end"]) / 2 <= o1 + 0.3 and norm(w["w"])]
            g = _drop_loops(g)                                          # E101: Whisper loops («the the the the …» x14) on a packed silence-heavy wav: a run of 3+ identical words is a hallucination, not speech
            nxt = [norm(w) for w in c["next"] if norm(w)]
            prv = [norm(w) for w in c["prev"] if norm(w)]
            f = {"seg": c["seg"], "gap": [round(c["g0"], 2), round(c["g1"], 2)], "sound_s": c["sound"], "gap_words": g, "before": c["prev"][-3:], "after": c["next"][:5]}
            f["cost"] = c["cost"]
            asr_repeat = bool(g) and (is_prefix_repeat(g, nxt) or (len(g) <= len(prv) and all(same(a, b) for a, b in zip(g, prv[-len(g):]))))
            confirmed = asr_repeat and len(g) >= 2                         # E101: «But how do you,» heard standalone in the gap AND again right after it = a false start; the sound-similarity cost (tuned on one lesson, 0.19)
            if (c["cost"] is None or c["cost"] > SIM_MAX) and not confirmed:   # was a veto: on her hard-gated mic the window it compared was mic hiss (cost 0.66) and the false start stayed in the video
                f["verdict"] = ("no words in the gap (breath / noise): left alone" if not g else
                                "words in the gap, but the sound is not a copy of what follows: left alone" if not asr_repeat else
                                "the transcript hints at a repeat but the sound does not match: left alone")
            elif confirmed or asr_repeat or len(g) <= 2:
                f["verdict"] = f"STUTTER: the gap {'was heard standalone as a copy of what follows' if confirmed else 'sound is a copy of what follows'} (cost {c['cost']}): the earlier attempt is cut, the later take stays"
            else:
                f["verdict"] = f"sounds like a repeat (cost {c['cost']}) but {len(g)} words in the gap do not match: flagged only"
            f["_c"] = c
            findings.append(f)
        res = {"status": "checked", "findings": findings}
    changed = [f for f in findings if f["verdict"].startswith("STUTTER")]
    if apply and changed:
        import shutil
        shutil.copy(J / "transcript/cuts.json", J / "transcript/cuts.pre-stutter.json")
        for f in sorted(changed, key=lambda f: (-f["seg"], -f["gap"][0])):
            si = f["seg"]; s = segs[si]; c = f["_c"]; ws = c["_w"]; k = c["k"]
            x = cache[s["clip"]]; fl = cache[("floor", s["clip"])]
            prev_w, next_w = ws[k], ws[k + 1]
            g0 = round(c["b0"], 3)                                          # the pause just before the burst (the recogniser's word ends are stretched over a swallowed repeat)
            fwd = [r for r in silences(x, c["g0"], next_w["start"] + 0.05, fl) if r[1] <= next_w["start"] + 0.06]
            g1 = round(max(g0 + 0.2, (fwd[-1][1] - 0.12) if fwd else next_w["start"] - 0.05), 3)   # the last pause before the next word, 0.12 s of lead-in kept
            if g1 >= next_w["start"]:
                g1 = round(next_w["start"] - 0.05, 3)
            text = lambda lo, hi: " ".join(w["w"] for w in ws if w["start"] >= lo - 0.02 and w["end"] <= hi + 0.05)
            pieces = []
            if g0 - s["start"] >= 0.3:
                pieces.append(dict(s, end=g0, transcript=text(s["start"], g0)))
            if s["end"] - g1 >= 0.3:
                pieces.append(dict(s, start=g1, transcript=text(g1, s["end"])))
            if not pieces:
                continue
            segs[si:si + 1] = pieces
            f["applied"] = f"segment {si} cut at {g0}-{g1} s (raw): {g1 - g0:.1f} s with the repeated speech out"
        cd["segments"] = segs
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
    for f in findings:
        f.pop("_c", None)
    res["changed"] = sum(1 for f in findings if f.get("applied"))
    (J / "review/stutter-check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    keep = [f for f in findings if f["verdict"].startswith("STUTTER") or "flagged only" in f["verdict"]]
    md = ["# Stutter / repeat check (audio inside gaps)", ""] + [f"- raw {f['gap'][0]}-{f['gap'][1]} s ({f['sound_s']} s of sound) «{' '.join(f['before'])} [{' '.join(f['gap_words']) or '…'}] {' '.join(f['after'])}»: {f['verdict']}" + (f"  -> {f['applied']}" if f.get("applied") else "") for f in keep]
    (J / "review/stutter-check.md").write_text("\n".join(md) + "\n")
    log(f"stutter: {len(cands)} gap(s) with sound, {len(changed)} repeat(s)" + (f", {res['changed']} cut" if apply else " (dry run)"))
    return res


# ---------------------------------------------------------------------------------------------------------- word repeats (E101)
# her 2026-10-26, ai-prompt-framework: «holding on heavy or heavy barbell» stayed in the video. words.json HAD the repeated words; the acoustic check above only looks INSIDE gaps,
# and the editor model reads the words as content. This is the deterministic text check on the KEPT words: the same 1-4 words twice in a row, or with ONE filler between
# («heavy or heavy», «the the», «I I think I»): the FIRST copy goes (the last take stays, her rule). An emphasis she means («really really blurred») stays.
FILLERS = {"or", "uh", "um", "er", "erm", "like", "and", "so", "a", "an", "the", "i"}
ARTICLES = {"a", "an", "the"}
SAFE_REPEAT = {"very", "really", "so", "no", "yes", "that", "had", "bye", "ha", "more", "many", "now", "well", "okay", "ok"}


# A RESTART WITH ONE WORD ADDED (camera-moves 2026-10-27, raw 349.3 s: «will straighten the angle | the camera angle», 0.04 s apart): she starts the noun phrase, stops, and says it again
# with a modifier. No run of words repeats back to back, so the exact-repeat check above cannot see it; the finished-audio check sees it only when Whisper happens to drop the false start
# AND leave a hole (it dropped it twice and stretched «the» over it once: the same video was flagged, then not); the join repair brought the cut copy back as «a broken join».
# The text of the raw words (WhisperX, aligned) is the evidence, and the pattern is narrow on purpose: determiner + content word, the SAME determiner + ONE new word + the SAME content word,
# no punctuation after the first copy (a comma or a full stop is a pause she meant: «a workflow, a simple workflow.»), the second copy within RESTART_GAP s.
DETERMINERS = {"the", "a", "an", "this", "that", "these", "those", "your", "my", "our", "his", "her", "its", "their"}
NOT_CONTENT = FILLERS | DETERMINERS | {"to", "of", "in", "on", "at", "for", "with", "is", "are", "was", "it", "we", "you", "be", "by", "as", "from"}
RESTART_GAP = 0.3       # s between the end of the first copy and the start of the second


def _added_word_restart(ws, t, i):
    """True when ws[i:i+5] is «D C | D X C»: D a determiner, C the same content word (4+ letters), X one new content word, nothing pausing between"""
    if i + 5 > len(t):
        return False
    d, c, d2, x, c2 = t[i:i + 5]
    if not (d in DETERMINERS and d2 == d and c and c == c2 and len(c) >= 4 and c not in NOT_CONTENT and x and x != c and x not in NOT_CONTENT):
        return False
    if str(ws[i + 1]["w"]).rstrip()[-1:] in ",.;:?!…-—":              # a pause or a stop she meant
        return False
    try:                                                               # -0.1: the aligner overlaps neighbours a little; far below that the two copies are not neighbours in the raw (kept words of two segments)
        return -0.1 <= float(ws[i + 2]["start"]) - float(ws[i + 1]["end"]) <= RESTART_GAP
    except (KeyError, TypeError, ValueError):
        return False


# A WORD SAID AGAIN ON PURPOSE (seedance-2-0 2026-10-27, raw 444.0 s: «do that again and again and again and you will have multiple videos», heard by WhisperX AND the independent
# cut-audit ASR as three «again», 0.04-0.12 s apart, one breath): «X and X (and X)» is emphasis, not a stumble. «again and | again and» matched the 2-word exact repeat and held the publish.
# Narrow on purpose: joined by «and» only (never «or»: «heavy or heavy» stays a stumble), the same word each time, no pause in the chain (RESTART_GAP), and either an idiom
# that is said in pairs («again and again», «over and over», «more and more») or THREE copies of a content word (a stumble is not repeated twice with «and» in one breath).
REDUP_IDIOMS = {"again", "over", "round", "around", "through", "on", "more", "less", "better", "worse", "bigger", "smaller", "faster", "slower", "longer", "harder", "easier", "closer"}


def _reduplication_end(ws, t, i):
    """index of the last copy when ws[i:] opens «X and X (and X)…» said as emphasis (see above), else None"""
    x, j = t[i], i
    if not x or (x not in REDUP_IDIOMS and (len(x) < 3 or x in NOT_CONTENT)):
        return None
    try:
        while j + 2 < len(t) and t[j + 1] == "and" and t[j + 2] == x and all(-0.1 <= float(ws[k + 1]["start"]) - float(ws[k]["end"]) <= RESTART_GAP for k in (j, j + 1)):
            j += 2
    except (KeyError, TypeError, ValueError):
        return None
    copies = (j - i) // 2 + 1
    return j if copies >= 3 or (copies == 2 and x in REDUP_IDIOMS) else None


def added_word_restarts(ws):
    """ws: words in order -> [(i, 2)]: the restarts with one word added only (run 1 = ws[i:i+2], run 2 = ws[i+2:i+5]); the first copy is the abandoned attempt"""
    t = [norm(str(w["w"])) for w in ws]
    out, i = [], 0
    while i + 5 <= len(t):
        if _added_word_restart(ws, t, i):
            out.append((i, 2)); i += 5
        else:
            i += 1
    return out


def word_repeats(ws):
    """ws: the segment's words in order -> [(i, n, f)]: run 1 = ws[i:i+n], f = 0 or 1 filler word, run 2 follows (same words); a restart with one word added is (i, 2, 0)
    (run 2 = ws[i+2:i+5]: the cut removes run 1 either way, the last take stays)"""
    return [(i, n, f) for i, n, f, _ in word_restarts(ws)]


CHANGED_MIN, CHANGED_PAUSE, CHANGED_SIM = 3, 0.25, 0.6


def _changed_word_restart(ws, t, i):
    """n when ws[i:] is «P X | P Y»: the same n >= 3 words P, she stops on X (a pause >= 0.25 s), restarts P and corrects X to a word
    spelled close to it (elevenlabs-voices-body 1:43, C1 2026-11-04: «if you compare these, | if you compare this to 11 labs»; words.json
    held it only after the VOICEDGAP re-alignment). The pause and the close spelling keep «the more you know, the more you grow» whole."""
    import difflib
    for n in (4, 3):
        if n < CHANGED_MIN or i + 2 * n + 2 > len(t) or not all(t[i:i + n]):
            continue
        x, y = t[i + n], t[i + 2 * n + 1]
        if t[i:i + n] != t[i + n + 1:i + 2 * n + 1] or not x or not y or x == y or x in FILLERS:
            continue
        try:
            gap = float(ws[i + n + 1]["start"]) - float(ws[i + n]["end"])
        except (KeyError, TypeError, ValueError):
            continue
        # review r2: a PARALLEL line ends on Y («the more you learn, | the more you earn.», «it can be fast, | it can be faster.»), a
        # correction carries on past it («…this | to 11 labs»): Y must be followed by a word within CHANGED_PAUSE, with no punctuation on
        # Y; and X / Y sharing their last two letters is a rhyme («I want to make, I want to take it»), never a correction
        j = i + 2 * n + 1
        if str(ws[j]["w"]).rstrip()[-1:] in ".,;:?!" or j + 1 >= len(ws) or x[-2:] == y[-2:] \
                or not (x[0] == y[0] or x in y or y in x) \
                or any(y == x + e or x == y + e for e in ("er", "est", "r", "st")):   # «fast, | faster than ever»: a comparison, not a correction      # a correction keeps the word's start or its stem (these/this, website/site); inputs/outputs, fast/vast do not
            continue
        try:
            after = float(ws[j + 1]["start"]) - float(ws[j]["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if gap >= CHANGED_PAUSE and after < CHANGED_PAUSE and difflib.SequenceMatcher(None, x, y).ratio() >= CHANGED_SIM:
            return n
    return None


# «like» AS A VERB (grok-bot-all-features raw 287.5 s, 2026-11-07: «what things you like, you don't like», heard fluent by cut-audit, each phrase once): «you like | you» matched
# «X filler X». The verb closes its clause (a comma or stop on «like», none before it) and the second copy goes on with a negation: a contrast she meant, not a stumble.
NEGATIONS = {"dont", "don't", "do", "not", "never", "doesnt", "doesn't", "didnt", "didn't", "wont", "won't", "cant", "can't"}


def _like_contrast(ws, t, i, n):
    """True when ws[i:] is «X like, | X <negation>…» (see above)"""
    j = i + 2 * n + 1
    return (t[i + n] == "like" and str(ws[i + n]["w"]).rstrip()[-1:] in ",.;:?!" and str(ws[i + n - 1]["w"]).rstrip()[-1:] not in ",.;:?!…-—"
            and j < len(t) and t[j] in NEGATIONS)


def word_restarts(ws):
    """word_repeats with the length of each restart: [(i, n, f, span)], span = the words from i the restart covers (2n + f; 5 for a restart with a word added)"""
    t = [norm(str(w["w"])) for w in ws]
    out, i = [], 0
    while i < len(t) - 1:
        hit = None
        e = _reduplication_end(ws, t, i)
        if e is not None:                                              # «again and again and again»: emphasis, the chain is skipped whole
            i = e; continue
        for n in (4, 3, 2, 1):
            if not all(t[i:i + n]) or (n == 1 and t[i] in SAFE_REPEAT):
                continue
            # a sentence that ends on the word the next one begins with is two sentences, not a stumble (camera-moves 2026-10-27: «…proactive about it. | It also works best», heard
            # 1029.6 + 1031.3 s); a function word never ends a sentence, so «the. The» / «or. Or» stay a repeat
            if n == 1 and i + 1 < len(t) and t[i] not in FILLERS and str(ws[i]["w"]).rstrip().endswith((".", "?", "!")) and str(ws[i + 1]["w"]).lstrip()[:1].isupper():
                continue
            if i + 2 * n <= len(t) and t[i:i + n] == t[i + n:i + 2 * n]:
                hit = (n, 0); break
            if i + 2 * n + 1 <= len(t) and t[i:i + n] == t[i + n + 1:i + 2 * n + 1] and t[i + n] in FILLERS:
                if _like_contrast(ws, t, i, n):
                    continue
                hit = (n, 1); break
        cw = None if hit else _changed_word_restart(ws, t, i)
        if hit:
            out.append((i, hit[0], hit[1], 2 * hit[0] + hit[1])); i += 2 * hit[0] + hit[1]
        elif cw:                                                       # «P X | P Y»: the first copy and its wrong word go, the corrected take stays
            out.append((i, cw, 1, 2 * cw + 1)); i += 2 * cw + 1
        elif _added_word_restart(ws, t, i):
            out.append((i, 2, 0, 5)); i += 5
        else:
            i += 1
    return out


# THE EDGES OF A STUMBLE CUT (Grok Bot, 2026-10-31: «Op… five five»): word times are the aligner's, so a cut set from them can land in a word. Three answers, in this order: one number the recogniser
# doubled is no stumble; an edge in sound moves to the nearest quiet point of THIS room, else to the deepest joint between two words; neither = no cut. What was left is written for final-fluency: a
# stumble the cut refused is a warning there, never a stop that nothing can repair. Fluent words rarely reach room silence (E105 «straighten | the» -42 dB, E101 «on | heavy» -40 dB in a room at -90), but a
# joint always dips against the speech around it (20 and 11 dB there). So does a plosive inside a word («O-pus»: both edges of the 676.15-676.40 cut sat on real dips), which is why one_number comes first.
EDGE_PAD = 0.015        # s of quiet each side of a cut point
DIP_DB, DIP_WIN, DIP_AROUND = 8.0, 0.010, 0.100     # a joint: the 20 ms around the cut at least 8 dB under the loudest frame of the 200 ms around it (skool-edges.soft_spot's «8+ dB under speech»)


def _load(name, mod):
    import importlib.util
    sp = importlib.util.spec_from_file_location(mod, str(ROOT / "workflows" / name))
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m


def nearest_quiet(E, e, want, lo, hi):
    """the cut point nearest `want` inside [lo, hi] with EDGE_PAD of quiet in this room (skool-edges.room_floor), else the deepest joint between two words there, else None"""
    if hi < lo:
        return None
    n = int((hi - lo) / 0.005) + 1
    for d in range(n + 1):
        for t in (want - d * 0.005, want + d * 0.005):
            if lo <= t <= hi and E.quiet(e, t - EDGE_PAD, t + EDGE_PAD):
                return round(t, 3)
    fr = lambda t: max(0, int(t * E.SR / E.HOP))
    best = None
    for k in range(n):
        t = lo + k * 0.005
        lvl = float(np.max(e[fr(t - DIP_WIN):fr(t + DIP_WIN) + 1]))
        if float(np.max(e[fr(t - DIP_AROUND):fr(t + DIP_AROUND) + 1])) - lvl >= DIP_DB and (best is None or lvl < best[0]):
            best = (lvl, t)
    return round(best[1], 3) if best else None


def one_number(E, e, run1, next_start):
    """«opus 5.5, 5.5,»: the recogniser wrote the two spoken words of ONE number as two tokens. A number of N spoken words needs N x 0.15 s of sound; the first copy's stretch does not hold it"""
    ff = _load("final-fluency.py", "final_fluency_s")
    def said(tok):                                     # a decimal is said digit by digit after its point («5.5» five five, «3.0» three oh): norm() would read it as 55 and 30
        m = re.search(r"(\d+)\.(\d+)", str(tok))
        return ff.spoken_words(m.group(1)) + len(m.group(2)) if m else ff.spoken_words(tok)
    need = sum(0.15 * said(w["w"]) for w in run1 if said(w["w"]) > 1)
    if not need:
        return False
    a, b = float(run1[0]["start"]) - 0.05, float(next_start)
    i = max(0, int(a * E.SR / E.HOP))
    return sum(q - p for p, q in E.sound_runs(e, a, b, float(E.room_floor(e)[i]), 3)) < need


def write_left(J, left):
    """review/stumble-left.json: the repeats the cut left in on purpose, read by final-fluency"""
    p = Path(J) / "review/stumble-left.json"
    try:
        old = json.loads(p.read_text())
    except Exception:
        old = []
    keys = {(x["clip"], x["t"]) for x in left}
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps([x for x in old if (x["clip"], x["t"]) not in keys] + left, indent=1, ensure_ascii=False))


def cut_word_repeats(J, log=print, apply=True):
    """splits each segment around a repeated run in its kept words (cuts.json), the first copy (and a non-article filler) removed; the cut sits in the quiet before the first copy and just before
    the second copy's first word (the article filler, a real lead-in, stays). -> {"findings": [...], "changed": n}"""
    J = Path(J)
    cd = json.load(open(J / "transcript/cuts.json")); segs = cd["segments"]
    wj = json.load(open(J / "transcript/words.json"))
    words = {c["clip"]: sorted([w for w in c["words"] if w.get("start") is not None and norm(str(w["w"]))], key=lambda w: w["start"]) for c in wj["clips"]}
    cache, findings, out, left = {}, [], [], []
    env = {}
    inpl = _in_play(J)
    for si, s in enumerate(segs):
        ws = [w for w in words.get(s["clip"], []) if s["start"] - 0.02 <= (w["start"] + w["end"]) / 2 <= s["end"] + 0.02]
        hits = [h for h in word_restarts(ws) if not inpl(s["clip"], ws[h[0]]["start"])]
        if not hits:
            out.append(s); continue
        if session_kept(s):                                               # a person's segment: reported, never cut
            left += [{"clip": s["clip"], "t": round(float(ws[i]["start"]), 2), "words": " ".join(str(w["w"]) for w in ws[i:i + span]), "why": "a hand-kept segment"} for i, _, _, span in hits]
            out.append(s); continue
        try:
            E = _load("skool-edges.py", "skool_edges_s")
            e = E.envelope(J, s["clip"], env)
        except Exception:
            E, e = None, None
        try:
            x = raw_audio(J, s["clip"], cache)
            step = int(SR * 0.05); n = len(x) // step
            db = 20 * np.log10(np.sqrt((x[: n * step].reshape(n, step) ** 2).mean(axis=1)) + 1e-9)
            live = db[db > -90]; fl = float(np.percentile(live if len(live) > 20 else db, 10))
        except Exception:
            x, fl = None, -60.0
        pieces, cur_start = [], s["start"]
        for (i, n_, f, span) in hits:
            r1, filler = ws[i], (ws[i + n_] if f else None)
            r2 = ws[i + n_ + f]
            art = filler is not None and norm(str(filler["w"])) in ARTICLES
            restart = filler if art else r2                               # the article before the second copy is a real lead-in: it stays
            prev_end = ws[i - 1]["end"] if i > 0 else s["start"]
            c0 = max(cur_start, prev_end + 0.04, r1["start"] - 0.12)
            if x is not None:
                q = [r for r in silences(x, prev_end - 0.05, r1["start"] + 0.02, fl, 0.03) if r[1] > prev_end]
                if q:
                    c0 = max(cur_start, min(r1["start"] - 0.03, (q[-1][0] + q[-1][1]) / 2 if q[-1][1] - q[-1][0] < 0.3 else q[-1][1] - 0.12))
            c1 = max(c0 + 0.05, float(restart["start"]) - 0.05)
            if E is not None:
                why = None
                if one_number(E, e, ws[i:i + n_], restart["start"]):
                    why = "one number, not a repeat: the sound there cannot hold two copies"
                else:
                    # the first copy opens the segment: nothing is kept before it, so there is no first edge to test
                    q0 = c0 if c0 - cur_start < 0.15 else nearest_quiet(E, e, c0, max(cur_start, prev_end - 0.05), float(r1["start"]) + 0.02)
                    gone = ws[i + n_ + f - 1 if not art else i + n_ - 1]             # the last word this cut removes: a filler that goes, goes with it («on [pause] or heavy» kept «or»)
                    q1 = nearest_quiet(E, e, c1, float(gone["end"]) - 0.05, float(restart["start"]) + 0.02) if q0 is not None else None
                    if q0 is None or q1 is None or q1 - q0 < 0.05:
                        why = "no clean edge: a cut here would land in a word"
                    else:
                        c0, c1 = q0, q1
                if why:
                    left.append({"clip": s["clip"], "t": round(float(r1["start"]), 2), "words": " ".join(str(w["w"]) for w in ws[i:i + span]), "why": why})
                    continue
            f_ = {"seg": si, "words": " ".join(str(w["w"]) for w in ws[i:i + span]), "cut_raw": [round(c0, 3), round(c1, 3)], "kept": "article filler kept" if art else ""}
            findings.append(f_)
            if c0 - cur_start >= 0.15:
                pieces.append(dict(s, start=round(cur_start, 3), end=round(c0, 3)))
            cur_start = c1
        if s["end"] - cur_start >= 0.15:
            pieces.append(dict(s, start=round(cur_start, 3), end=s["end"]))
        for pc in pieces:
            for k in ("edges_done", "edges_msgs", "tight_start", "tight_end"):
                pc.pop(k, None)
            pc["transcript"] = " ".join(str(w["w"]).strip() for w in ws if pc["start"] - 0.02 <= (w["start"] + w["end"]) / 2 <= pc["end"] + 0.02)
        out.extend(pieces or [])
    if apply and findings:
        import shutil
        shutil.copy(J / "transcript/cuts.json", J / "transcript/cuts.pre-repeats.json")
        cd["segments"] = out
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1, ensure_ascii=False)
    for f_ in findings:
        log(f"stumble cut: «{f_['words']}» raw {f_['cut_raw'][0]}-{f_['cut_raw'][1]} s" + (f" ({f_['kept']})" if f_["kept"] else ""))
    for x_ in left:
        log(f"stumble left in: «{x_['words']}» raw {x_['t']} s: {x_['why']}")
    if apply:
        (J / "review").mkdir(exist_ok=True)
        (J / "review/stumble-left.json").write_text("[]")                          # this pass decides afresh: an old verdict never speaks for a new cut
        write_left(J, left)
    return {"findings": findings, "changed": len(findings) if apply else 0, "left": left}


def cut_boundary_repeats(J, log=print, apply=True):
    """a repeat that straddles a JOIN: the first copy ends segment A, the second copy opens the next kept segment («using the | the guidelines»: the editor split at her pause and the joint
    judges brought both back). The per-segment pass cannot see it; here the kept words of consecutive segments of one clip are read as one line and A is trimmed back to before its first copy
    (A dropped when the copy was all of it). -> {"findings": [...], "changed": n}"""
    J = Path(J)
    cd = json.load(open(J / "transcript/cuts.json")); segs = cd["segments"]
    wj = json.load(open(J / "transcript/words.json"))
    words = {c["clip"]: sorted([w for w in c["words"] if w.get("start") is not None and norm(str(w["w"]))], key=lambda w: w["start"]) for c in wj["clips"]}
    flat = []
    for si, s in enumerate(segs):
        for w in words.get(s["clip"], []):
            if s["start"] - 0.02 <= (w["start"] + w["end"]) / 2 <= s["end"] + 0.02:
                flat.append(dict(w, _si=si, _clip=s["clip"]))
    findings, trim, drop, left, env, head = [], {}, set(), [], {}, {}
    inpl = _in_play(J)
    for i, n, f, span in word_restarts(flat):
        if inpl(flat[i]["_clip"], flat[i]["start"]) and inpl(flat[i + n + f]["_clip"], flat[i + n + f]["start"]):
            continue
        a = flat[i]["_si"]
        run1 = flat[i:i + n]
        if any(w["_si"] != a for w in run1) or flat[i + n + f]["_si"] == a or flat[i + n + f]["_clip"] != flat[i]["_clip"]:
            continue
        before = [w for w in flat[:i] if w["_si"] == a]
        f_ = {"seg": a, "words": " ".join(str(w["w"]) for w in flat[i:i + span]), "join": True}
        edge = round(float(before[-1]["end"]) + 0.06, 3) if before else None
        try:
            E = _load("skool-edges.py", "skool_edges_s")
            e = E.envelope(J, flat[i]["_clip"], env)
        except Exception:
            E, e = None, None
        why = None
        if E is not None and one_number(E, e, run1, min(float(flat[i + n + f]["start"]), float(run1[-1]["end"]) + 0.3)):
            why = "one number, not a repeat: the sound there cannot hold two copies"
        elif session_kept(segs[a]):                                        # the first copy is a person's: the later copy gives way when it is not (the other side of the join), on a clean edge
            b_ = flat[i + n + f]["_si"]
            after = [w for w in flat[i + span:] if w["_si"] == b_]
            hd = None
            if after and not session_kept(segs[b_]):
                hd = round(float(after[0]["start"]) - 0.06, 3)
                if E is not None:
                    hd = nearest_quiet(E, e, hd, float(flat[i + span - 1]["end"]) - 0.02, float(after[0]["start"]) + 0.02)
            if hd is None:
                why = "a hand-kept segment"
            else:
                head[b_] = hd; findings.append(f_)
                continue
        elif E is not None and before:
            edge = nearest_quiet(E, e, edge, float(before[-1]["end"]) - 0.02, float(flat[i]["start"]) + 0.02)
            why = None if edge is not None else "no clean edge: a cut here would land in a word"
        if why:
            left.append({"clip": flat[i]["_clip"], "t": round(float(flat[i]["start"]), 2), "words": f_["words"], "why": why})
            continue
        if before:
            trim[a] = edge
        else:
            drop.add(a)
        findings.append(f_)
    if apply and findings:
        import shutil
        shutil.copy(J / "transcript/cuts.json", J / "transcript/cuts.pre-boundary-repeats.json")
        out = []
        for si, s in enumerate(segs):
            if si in drop:
                continue
            if si in trim and trim[si] < s["end"]:
                s = dict(s, end=trim[si])
                for k in ("edges_done", "edges_msgs", "tight_start", "tight_end"):
                    s.pop(k, None)
            if si in head and head[si] > s["start"]:
                s = dict(s, start=head[si])
                for k in ("edges_done", "edges_msgs", "tight_start", "tight_end"):
                    s.pop(k, None)
            out.append(s)
        cd["segments"] = out
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1, ensure_ascii=False)
    for f_ in findings:
        log(f"stumble cut (across a join): «{f_['words']}» in segment {f_['seg']}: the first copy goes, the later take stays")
    for x_ in left:
        log(f"stumble left in (across a join): «{x_['words']}» raw {x_['t']} s: {x_['why']}")
    if apply and left:
        write_left(J, left)
    return {"findings": findings, "changed": len(findings) if apply else 0, "left": left}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job"); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    rw = cut_word_repeats(J.resolve(), apply=a.apply)
    cut_boundary_repeats(J.resolve(), apply=a.apply)
    r = check(J.resolve(), apply=a.apply)
    print(r["status"], "-", len(r["findings"]), "gap(s)")
    for f in r["findings"]:
        print(f"  raw {f['gap'][0]}-{f['gap'][1]}s «{' '.join(f['before'])} [{' '.join(f['gap_words']) or '...'}] {' '.join(f['after'])}»: {f['verdict']}")


if __name__ == "__main__":
    main()
