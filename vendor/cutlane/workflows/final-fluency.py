#!/usr/bin/env python3
"""final-fluency.py — the FINISHED video's voice is measured like a viewer hears it: no long pause inside her speech, no stumble left in (E101).

    uv run workflows/final-fluency.py <job> [--file <mp4>] [--json out.json]
    uv run workflows/final-fluency.py <job> --pre --file audio/voice-pre.wav     the cut BEFORE any voice or picture: a partial check, it misses room-tone pauses (E104) and dropped false starts (E101)
    exit 0 = clean (minor pauses may be listed), 1 = a BLOCKER (a pause over 0.60 s or a stumble) (each with the final-clock time and the words around it), 3 = the file is not this cut

WHY (her 2026-10-26, ai-prompt-framework, after «cuts are bad»: «mistakes at 0:08, too long pause > 0.3, + stutter retakes», then «this still contains the bug at 0:08»): every cut gate read TEXT
(two judges, re-hear, read-back, final listen) and the pacing rules were written per case; nobody measured the delivered AUDIO against a limit. At 0:08 the video had «…video, and sound.» + 1.85 s of
digital zero + a false start «But how do you,» + «But how do you make the AI…»: the final ASR (Whisper) dropped the false start and stretched «sound.» over the silence, so it looked clean.
THE LIMITS (measured on the final audio; digital zero counts as silence; a word the aligner stretched over a silence does not hide it):
  a silence inside her speech over 0.35 s that continues a sentence, over 0.50 s at a sentence break, over 0.60 s anywhere = a PAUSE finding. Exempt ONLY: the chapter-card / transition windows
  (the whoosh pairs of the assemble stamp), the first 0.3 s and the last 4 s (the sting).
  a STUMBLE = an immediate repeat of 1-4 words (also with one filler between: «heavy or heavy», «the the») or a restart with one word added («the angle | the camera angle», camera-moves
  2026-10-27: no punctuation, 0.3 s apart) in the KEPT raw words (transcript/words.json inside cuts.json: the text of the raw decides, never how the final recogniser timed a dropped word), and speech-level sound in
  the final that no word explains (a false start the recogniser dropped): the `skool-stutter` check owns the repair, this only measures.
"""
import argparse, importlib.util, json, re, subprocess, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SR = 16000
MID_LIMIT, SENT_LIMIT, ANY_LIMIT = 0.35, 0.50, 0.60
ACTION_ROOM, HAND_ROOM = 1.6, 2.8      # --pre: a kept click wait: skool-edges ACTION_AFTER 1.2 s / a listed window 2.4 s, plus the joint's own 0.4 s. More is a pause, not a click (Grok Bot: 2.66 s after «select your profile.»)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", str(w).lower())


def spoken_words(tok):
    """how many words a number written in digits takes to say («300» = «three hundred» = 2, «35» = 2, «18» = 1); 1 for any other token"""
    t = norm(tok)
    if not t.isdigit() or len(t) > 9:
        return 1
    n = int(t)
    if n < 20:
        return 1
    if n < 100:
        return 1 + (n % 10 > 0)
    if n < 1000:
        return 2 + (spoken_words(str(n % 100)) if n % 100 else 0)
    return spoken_words(str(n // 1000)) + 1 + (spoken_words(str(n % 1000)) if n % 1000 else 0)


def number_budget(w):
    """the seconds of speech a digits token may hide after its own timestamp: the recogniser times «300» as one short token while she says «three hundred»
    (ai-prompt-framework 3:18.7, 2026-10-26: «with 300 ‖ millimeters» 0.54 s of sound with no word, the raw fluent «with three hundred millimeters»)"""
    n = spoken_words(w["w"])
    return max(0.0, 0.35 * n - (float(w["end"]) - float(w["start"]))) if n > 1 else 0.0


def same_word(a, b):
    """two recognisers' spellings of ONE spoken word: equal once punctuation and case are gone. A plural «s» is NOT forgiven (camera-moves 1:52.1, 2026-10-27: the final transcript
    «the camera angles.», the re-hearing «the camera angle.»; a repair agent read that as spelling and let the timing proof pass. It was a real restart in the audio, «will straighten
    the angle | the camera angle»: 1.86 s of speech under three recognised words, the raw says «angle» twice. A difference between the two hearings is evidence, not noise)."""
    return norm(a) == norm(b)


def join_decimals(ws):
    """one spoken number a recogniser split at its decimal point back into one token: «$1» + «.75» = «$1.75» (ai-lipsync-test 0:18.1, 2026-10-27: the final transcript «$1.75 a clip.»,
    the re-hearing «$1 .75 a clip.»; the raw is fluent «that's about one seventy-five a clip», so the timing proof failed on the split alone and held the video)"""
    out = []
    for w in ws:
        if out and re.match(r"^[.,]\d", str(w["w"]).strip()) and re.search(r"\d$", str(out[-1]["w"]).strip()):
            out[-1] = {**out[-1], "w": str(out[-1]["w"]).strip() + str(w["w"]).strip(), "end": w["end"]}
        else:
            out.append(w)
    return out


def drift_explains(fl, i, R, g0, g1, loud_t):
    """True when a re-hearing R of the final around the hole (fl[i] ‖ fl[i+1], loud 10 ms frames at loud_t inside [g0, g1]) proves the hole is only the whole-file
    recogniser's TIMING: R hears fl[i] and fl[i+1] side by side, every R word over the hole is one fl already has next to them (same words, same order), and the
    loud frames sit inside R's words. Anything R hears that fl does not (a false start) leaves the stumble standing.
    (ai-prompt-framework 2:53.8, 2026-10-26: the final ASR put «300. So check this out.» 1.6 s early and left 1.84 s «with no word»; heard again, the hole is exactly those words.)"""
    R = join_decimals(R)
    return explains_as_heard(fl, i, R, g0, g1, loud_t) or (join_ranges(R) != R and explains_as_heard(fl, i, join_ranges(R), g0, g1, loud_t))


def explains_as_heard(fl, i, R, g0, g1, loud_t):
    """drift_explains for one reading of the re-hearing R"""
    a, b = norm(fl[i]["w"]), norm(fl[i + 1]["w"])
    toks = [norm(w["w"]) for w in R]
    ks = [k for k in range(len(R) - 1) if same_word(toks[k], a) and same_word(toks[k + 1], b)]
    if not ks:
        return False
    k = min(ks, key=lambda k: abs(float(R[k]["end"]) - g0))
    over = [j for j, w in enumerate(R) if float(w["end"]) > g0 and float(w["start"]) < g1]
    for j in over:
        src = i - (k - j) if j <= k else i + 1 + (j - k - 1)
        if not (0 <= src < len(fl)) or not same_word(fl[src]["w"], toks[j]):
            return False
    left = [t for t in loud_t if not any(float(R[j]["start"]) - 0.1 <= t <= float(R[j]["end"]) + 0.1 for j in over)]
    return len(left) * 0.01 < 0.25


def join_ranges(ws):
    """a range of two numbers one recogniser wrote as one token: «3» «to» «4» (or «3» «-» «4») = «3-4» (ai-filmmaking 3:44.8, 2026-10-28: the final transcript «about 3-4 times.»
    timed in 0.6 s, the re-hearing «about 3 to 4 times.»; the hole held «4 times», the raw is fluent). Only a SECOND reading in drift_explains: it matches nothing unless the
    final transcript itself wrote the range as one token («3-4» and «34» are the same word once punctuation is gone)"""
    out, k = [], 0
    while k < len(ws):
        t = [str(w["w"]).strip() for w in ws[k:k + 3]]
        if len(t) == 3 and re.fullmatch(r"\$?\d+", t[0]) and norm(t[1]) in ("to", "") and t[1].strip() in ("to", "-", "–") and re.fullmatch(r"\$?\d+[.,!?]?", t[2]):
            out.append({**ws[k], "w": f"{t[0]}-{t[2]}", "end": ws[k + 2]["end"]}); k += 3
        else:
            out.append(ws[k]); k += 1
    return out


def rehear(final, t0, t1, cache):
    """the slice-ASR words of the FINAL [t0, t1] on the final clock (asr_cli, the engine cut-audit --say uses), or None when no engine answers"""
    sys.path.insert(0, str(ROOT / "workflows"))
    import asr_cli
    eng = asr_cli.argv()
    if eng is None:
        return None
    cache.mkdir(parents=True, exist_ok=True)
    name = f"f{int(t0 * 1000)}_{int(t1 * 1000)}"
    wav, js = cache / f"{name}.wav", cache / f"{name}.json"
    if not js.exists() or js.stat().st_mtime < Path(final).stat().st_mtime:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(final), "-vn", "-ac", "1", "-ar", str(SR), "-y", str(wav)], capture_output=True)
        js.unlink(missing_ok=True)
        r = subprocess.run([*eng, "--model", "mlx-community/whisper-large-v3-turbo", "--word-timestamps", "True", "--condition-on-previous-text", "False",
                            "--output-format", "json", "--output-dir", str(cache), str(wav)], capture_output=True, text=True)
        if r.returncode or not js.exists():
            return None
    d = json.loads(js.read_text(encoding="utf-8"))
    return [{"w": w["word"].strip(), "start": w["start"] + t0, "end": w["end"] + t0} for s in d.get("segments", []) for w in s.get("words", []) if norm(w["word"])]


def load_stutter():
    sp = importlib.util.spec_from_file_location("skool_stutter", ROOT / "workflows" / "skool-stutter.py")
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m


def decode(path):
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def silences(x, min_len=0.30):
    """[(t0, t1)] runs of 10 ms frames under (speech level - 33 dB, floor -52 dB): digital zero is silence, mic hiss between words is silence, a breath at speech level is not"""
    step = int(SR * 0.01)
    n = len(x) // step
    db = 20 * np.log10(np.sqrt((x[: n * step].reshape(n, step) ** 2).mean(axis=1)) + 1e-9)
    speech = float(np.percentile(db[db > -50], 75)) if (db > -50).any() else -20.0
    thr = max(-52.0, speech - 33.0)
    quiet = db < thr
    out, i = [], 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.01 >= min_len:
                out.append((i * 0.01, j * 0.01))
            i = j
        else:
            i += 1
    return out


def designed_windows(J, dur):
    """chapter-card / transition windows (whoosh pairs of the assemble stamp) + the sting at the end"""
    win = [(0.0, 0.3), (max(0.0, dur - 4.0), dur + 1)]
    try:
        cues = json.load(open(Path(J) / "review/stamps/fast-assemble.json"))["result"]["cues"]
        ws = [c[1] for c in cues if c[0] == "whoosh"]
        for a, b in zip(ws[0::2], ws[1::2]):
            win.append((a - 0.6, b + 1.2))
    except Exception:
        pass
    return win


def kept_words(J):
    cd = json.load(open(Path(J) / "transcript/cuts.json"))["segments"]
    wj = json.load(open(Path(J) / "transcript/words.json"))["clips"]
    out = []
    for s in cd:
        ws = [w for c in wj if c["clip"] == s["clip"] for w in c["words"] if w.get("start") is not None and norm(w["w"]) and s["start"] - 0.02 <= (w["start"] + w["end"]) / 2 <= s["end"] + 0.02]
        out += [dict(w, _raw=True, _clip=s["clip"]) for w in ws]
    return out


def pre_spans(J):
    """--pre: audio/voice-pre.wav is the kept segments end to end -> [(t0, t1, segment)] on its clock"""
    out, t = [], 0.0
    for s in json.load(open(Path(J) / "transcript/cuts.json"))["segments"]:
        d = float(s["end"]) - float(s["start"])
        out.append((t, t + d, s)); t += d
    return out


def pre_words(spans, kw):
    """the kept raw words on the voice-pre clock (no final-listen exists for this file)"""
    out = []
    for t0, t1, s in spans:
        out += [dict(w, start=t0 + float(w["start"]) - float(s["start"]), end=t0 + float(w["end"]) - float(s["start"])) for w in kw
                if w["_clip"] == s["clip"] and float(s["start"]) - 0.02 <= (float(w["start"]) + float(w["end"])) / 2 <= float(s["end"]) + 0.02]
    return out


def pre_exempt(s0, s1, spans, hand, card_t):
    """a silence the viewer never hears as a pause: a chapter card covers it, or she is waiting on a click the lane kept on purpose (act_end / act_start, review/keep-actions.json), up to what that wait may be"""
    L = s1 - s0
    if any(s0 - 0.1 <= t <= s1 + 0.1 for t in card_t):
        return True
    for t0, t1, s in spans:
        if not (s0 < t1 and s1 > t0):
            continue
        r0, r1 = float(s["start"]) + max(s0, t0) - t0, float(s["start"]) + min(s1, t1) - t0
        if L <= HAND_ROOM and any(c == s["clip"] and r0 >= float(a) - 0.1 and r1 <= float(b) + 0.1 for c, a, b in hand):
            return True
        if (L <= ACTION_ROOM and s.get("act_end") and s1 >= t1 - 0.1) or (L <= HAND_ROOM and s.get("act_start") and s0 <= t0 + 0.1):
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job"); ap.add_argument("--file"); ap.add_argument("--json"); ap.add_argument("--pre", action="store_true")
    a = ap.parse_args()
    J = (Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job).resolve()
    final = Path(a.file) if a.file else None
    if final is None:
        cand = sorted(Path.home().glob("Downloads/*SKOOL-1080p.mp4"), key=lambda p: -p.stat().st_mtime)
        final = cand[0] if cand else next(iter((J / "final").glob("*.mp4")))
    x = decode(final)
    dur = len(x) / SR
    spans, hand, card_t = [], [], []
    if a.pre:                                                        # nothing of the finished video speaks for this file: no final-listen, no whoosh windows, the sting is not on it
        spans = pre_spans(J)
        if abs(spans[-1][1] - dur) > 0.5:
            print(f"final-fluency: {final.name} ({dur:.1f} s) is not this cut ({spans[-1][1]:.1f} s): not measured"); sys.exit(3)
        try:
            hand = json.load(open(J / "review/keep-actions.json"))
        except Exception:
            hand = []
        try:
            card_t = [spans[int(c["before_seg"])][0] for c in json.load(open(J / "review/cut-report.json")).get("cards", []) if c.get("before_seg") is not None and 0 <= int(c["before_seg"]) < len(spans)]
        except Exception:
            card_t = []
        fl = pre_words(spans, kept_words(J))
        wins = [(0.0, 0.3), (max(0.0, dur - 0.7), dur + 1)]
    else:
        fl = json.load(open(J / "review" / "final-listen.json"))["clips"][0]["words"] if (J / "review" / "final-listen.json").exists() else []
        fl = [w for w in fl if norm(w["w"])]
        wins = designed_windows(J, dur)
    findings = []
    for s0, s1 in silences(x):
        if any(s0 >= w0 - 0.05 and s1 <= w1 + 0.05 or (s0 < w1 and s1 > w0 and (min(s1, w1) - max(s0, w0)) > 0.8 * (s1 - s0)) for w0, w1 in wins):
            continue
        if a.pre and pre_exempt(s0, s1, spans, hand, card_t):
            continue
        before = [w for w in fl if float(w["end"]) <= s0 + 0.35][-4:]
        after = [w for w in fl if float(w["start"]) >= s1 - 0.35][:4]
        sent = bool(before) and str(before[-1]["w"]).rstrip().endswith((".", "?", "!"))
        L = s1 - s0
        limit = SENT_LIMIT if sent else MID_LIMIT
        if L <= limit and L <= ANY_LIMIT:
            continue
        where = next((f" {sg['clip']} raw {float(sg['start']):.2f}-{float(sg['end']):.2f}" for t0, t1, sg in spans if t0 <= s0 < t1), "")     # the segment's exact span: a person's segment may then be repaired (skool_heal.settle_keeps)
        findings.append({"kind": "pause" if L > ANY_LIMIT else "pause_minor", "t": round(s0, 2), "len": round(L, 2), "limit": limit, "sentence_break": sent,
                         "text": f"«{' '.join(norm(w['w']) for w in before)} ‖ {' '.join(norm(w['w']) for w in after)}»{where}"})
    St = load_stutter()
    kw = kept_words(J)
    try:                                                             # the repeats the cut left in on purpose (skool-stutter: one number, or no quiet edge): a warning here, or the two stages deadlock
        left = json.load(open(J / "review/stumble-left.json"))
    except Exception:
        left = []
    for i, n, f, span in St.word_restarts(kw):                       # an exact repeat, or a restart with one word added («the angle | the camera angle»): text evidence, not the recogniser's timing
        said = " ".join(str(w["w"]) for w in kw[i:i + span])
        why = next((x["why"] for x in left if x["clip"] == kw[i]["_clip"] and abs(float(x["t"]) - float(kw[i]["start"])) < 0.3 and x["words"].split() == said.split()), None)
        where = next((f" {sg['clip']} raw {float(sg['start']):.2f}-{float(sg['end']):.2f}" for _, _, sg in spans if sg["clip"] == kw[i]["_clip"] and float(sg["start"]) - 0.02 <= float(kw[i]["start"]) <= float(sg["end"]) + 0.02), "")
        findings.append({"kind": "stumble_left" if why else "stumble", "t": round(float(kw[i]["start"]), 2), "len": 0, "raw": True, "text": f"«{' '.join(norm(w['w']) for w in kw[i:i + span])}» (raw {float(kw[i]['start']):.1f} s)" + (f": {why}" if why else "") + where})
    # speech-level sound the final transcript does not explain: a false start the recogniser dropped (needs the final words; a hole between two words that holds speech-level sound)
    step = int(SR * 0.01); nfr = len(x) // step
    db = 20 * np.log10(np.sqrt((x[: nfr * step].reshape(nfr, step) ** 2).mean(axis=1)) + 1e-9)
    speech = float(np.percentile(db[db > -50], 75)) if (db > -50).any() else -20.0
    for i, (w0, w1) in enumerate(zip(fl, fl[1:]) if not a.pre else ()):
        g0, g1 = float(w0["end"]) + 0.15, float(w1["start"]) - 0.15
        if g1 - g0 < 0.4 or any(g0 >= c0 and g1 <= c1 for c0, c1 in wins):
            continue
        seg = db[int(g0 / 0.01):int(g1 / 0.01)]
        loud = (seg > speech - 12).sum() * 0.01 if len(seg) else 0.0
        if loud >= 0.25 and loud > number_budget(w0) + number_budget(w1):
            R = rehear(final, max(0.0, float(w0["start"]) - 2.5), min(dur, float(w1["end"]) + 2.5), J / "review" / "fluency-rehear")
            if R is not None and drift_explains(fl, i, R, g0, g1, [g0 + k * 0.01 for k in np.nonzero(seg > speech - 12)[0]]):
                print(f"(timing only at {int(g0 // 60)}:{g0 % 60:04.1f}: heard again, the hole between «{norm(w0['w'])}» and «{norm(w1['w'])}» holds the words the final transcript already has)")
                continue
            findings.append({"kind": "stumble", "t": round(g0, 2), "len": round(g1 - g0, 2), "raw": False, "text": f"speech-level sound with no word in it, between «{norm(w0['w'])}» and «{norm(w1['w'])}»"})
    findings.sort(key=lambda f: f["t"])
    for f in findings:
        mm = int(f["t"] // 60)
        if f["kind"] in ("pause", "pause_minor"):
            print(f"{'PAUSE' if f['kind'] == 'pause' else 'pause (minor)'} at {mm}:{f['t'] % 60:04.1f} ({f['len']:.2f} s, limit {f['limit']}{', sentence break' if f['sentence_break'] else ''}) {f['text']}")
        elif f["kind"] == "stumble_left":
            print(f"stumble left in (warning) {f['text']}")
        else:
            print(f"STUMBLE at {mm}:{f['t'] % 60:04.1f} {f['text']}")
    if a.json:
        json.dump({"final": str(final), "findings": findings}, open(a.json, "w"), indent=1, ensure_ascii=False)
    npz = len([f for f in findings if f["kind"] == "pause"]); nmin = len([f for f in findings if f["kind"] == "pause_minor"]); nst = len([f for f in findings if f["kind"] == "stumble"])
    print(f"final-fluency: {npz} pause(s) over {ANY_LIMIT} s (BLOCKER), {nmin} over the sentence/hesitation limit (warning), {nst} stumble(s) (BLOCKER) in {final.name}")
    sys.exit(1 if (npz or nst) else 0)


if __name__ == "__main__":
    main()
