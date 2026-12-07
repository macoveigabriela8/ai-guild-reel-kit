#!/usr/bin/env python3
# /// script
# dependencies = ["numpy>=1.24", "matplotlib>=3.7"]
# ///
"""two-transcripts: BEFORE any cut is decided, check WhisperX's words.json against an INDEPENDENT hearing of the raw and
re-align every span where they disagree, at the source (her rule 2026-10-24, ai-models: "use 2 different transcripts").

Why: where she restarted a line, WhisperX smeared take 1's words into the silence after it («use» 122.6-127.8 s) and glued three
false starts onto the clean take («length.» 265.4-268.0, «There» 269.0-270.8). The editorial cut, both cut judges, the read-back
and the stutter check all read THAT text, so every check saw a clean sentence and an abandoned take + the false starts shipped.
A hand fix of cuts.json was undone by the pipeline's own read-back (it trusts words.json's clock). The fix is the transcript.

Step 1, FLAG (words.json vs the whole-clip independent hearing, `cut-audit.py --say`, word-timed, cached in review/say-<clip>.txt;
every heard onset snapped to where the sound starts). Any one flags a window:
  SMEARED   a word (either ASR) longer than 1.0 s, or more than half of it at silence: a word stretched over a pause. This is the
            tell of a COLLAPSED REPEAT: Whisper (both of them) drops a line she said twice and stretches the one copy over both
  OFF       a word both heard, whose WhisperX edge is > 1.2 s from the hearing, or > 0.5 s next to a pause (where a cut can land)
  MISSING   2+ consecutive heard words that words.json has no sound-backed word for (a take WhisperX swallowed)
Step 2, HEAR BY ISLAND: inside each window the SOUND is split into islands (voiced runs between silences >= 0.35 s) and every
island is transcribed ON ITS OWN. A restart repeated four times with digital zero between the takes (ai-models 127-135 s) comes
back as four lines this way; any pass over the whole stretch hears one. The island's words keep WhisperX's spelling wherever a
WhisperX word sits on the same sound (brand fixes and punctuation survive).
Step 3, RE-ALIGN: `.claude/skills/rough-cut/scripts/realign-spans.py` force-aligns each island with wav2vec2 inside the WhisperX
venv (one island = one span, so the aligner can never drift across a gap); every word outside the windows stays as it was.
Numerals (wav2vec2 cannot align digits) take the island hearing's own times. Then step 1 runs again against the island hearing.

    uv run workflows/two-transcripts.py projects/<job>            # report only: review/two-transcripts.json + realign-spans.auto.json
    uv run workflows/two-transcripts.py projects/<job> --apply    # re-align, then check again and report what is left

Exit 0 = the two transcripts agree (or every disagreement was re-aligned); 1 = disagreements found, not applied (no --apply);
2 = applied, but a disagreement is left (listed; the post-cut gate `segment-hear.py` still stands between it and a delivery);
3 = could not run (no independent ASR, no WhisperX venv): a lane treats that as a stop, never as "agree".
"""
import argparse, bisect, difflib, importlib.util, json, os, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hear_lib import ROOT, HOP, SILENT_DB, room_line, norm, clip_path, say_words, energy, cells, silent_share, digital_share, snap_words, island_ok, island_filter  # noqa: E402

OFF_S, OFF_FAR_S, SMEAR_S, MERGE_S, PAUSE_S, BAND_S, ISLAND_GAP_S, ISLAND_MIN_S = 0.5, 1.2, 1.0, 0.4, 0.30, 8.0, 0.35, 0.12
_CA = None


def cut_audit():
    """cut-audit.py as a module (its slice ASR, the same engine as --say)"""
    global _CA
    if _CA is None:
        spec = importlib.util.spec_from_file_location("cut_audit", ROOT / "workflows/cut-audit.py")
        _CA = importlib.util.module_from_spec(spec); spec.loader.exec_module(_CA)
    return _CA


def venv_python():
    venv = os.environ.get("VIDEO_EDITOR_WHISPERX_VENV") or os.path.expanduser("~/.cache/video-editor/whisperx-venv")
    py = os.path.join(venv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv, "bin", "python")
    return py if os.path.exists(py) else None


def tokens(words):
    """[(tok, t0, t1, source index)] for words given as dicts {w,start,end} or tuples (t0, t1, w)"""
    out = []
    for i, w in enumerate(words):
        txt, t0, t1 = (w["w"], w["start"], w["end"]) if isinstance(w, dict) else (w[2], w[0], w[1])
        for t in norm(txt):
            out.append((t, float(t0), float(t1), i))
    return out


def smeared(E, t0, t1):
    d = t1 - t0
    return d > SMEAR_S or (d > 0.25 and silent_share(E, t0, t1) > 0.5)


def align(A, B):
    """time-aware alignment of two token lists [(tok, t0, t1, src)]: a banded Needleman-Wunsch where the same word at the same
    time scores high, the same word seconds away scores low (a repeated line pairs with ITS copy, never the other take),
    a close spelling (claude / cloud) at the same time pairs too. -> [(i, j)] matched pairs."""
    n, m = len(A), len(B)
    if not n or not m:
        return []
    bt = [b[1] for b in B]
    lo = [bisect.bisect_left(bt, a[1] - BAND_S) for a in A]
    hi = [bisect.bisect_right(bt, a[1] + BAND_S) for a in A]
    NEG = -10 ** 9

    def sc(a, b):
        dt = abs(a[1] - b[1])
        if a[0] == b[0]:
            return 3 if dt <= 0.6 else 2 if dt <= 1.5 else 1 if dt <= 4.0 else -2
        if dt <= 1.0 and difflib.SequenceMatcher(None, a[0], b[0]).ratio() >= 0.6:
            return 1
        return -2
    prev = {j: -j for j in range(0, m + 1)}
    ptr = []
    for i in range(1, n + 1):
        a = A[i - 1]
        cur, pr = {}, {}
        j0, j1 = max(0, lo[i - 1] - 2), min(m, hi[i - 1] + 2)
        for j in range(j0, j1 + 1):
            best, p = prev.get(j, NEG) - 1, "u"
            if j > 0:
                d = prev.get(j - 1, NEG) + sc(a, B[j - 1])
                if d > best:
                    best, p = d, "d"
                l = cur.get(j - 1, NEG) - 1
                if l > best:
                    best, p = l, "l"
            cur[j], pr[j] = best, p
        prev, ptr = cur, ptr + [pr]
    i, j = n, max(prev, key=lambda k: (prev[k], k))
    pairs = []
    while i > 0 and j >= 0:
        p = ptr[i - 1].get(j)
        if p is None or p == "u":
            i -= 1
        elif p == "d":
            if sc(A[i - 1], B[j - 1]) > 0:
                pairs.append((i - 1, j - 1))
            i -= 1; j -= 1
        else:
            j -= 1
    return pairs[::-1]


def compare(wx, say, E):
    """the disagreements between WhisperX words `wx` [{w,start,end}] and the snapped independent words `say` [(t0,t1,w)]
    -> (flags, matched) where matched maps a say word index -> the WhisperX word index the two agree on"""
    flags, matched = [], {}
    wx_bad = {i for i, w in enumerate(wx) if smeared(E, w["start"], w["end"])}
    say_bad = {i for i, (t0, t1, _) in enumerate(say) if (t1 - t0) > SMEAR_S or ((t1 - t0) > 0.6 and silent_share(E, t0, t1) > 0.5)}   # the hearing: only a clear stretch
    for i in sorted(wx_bad):
        w = wx[i]; d = w["end"] - w["start"]
        flags.append({"kind": "SMEARED", "t": [w["start"], w["end"]], "what": f"words.json «{w['w']}» {d:.2f} s long"
                      + (f", {silent_share(E, w['start'], w['end']):.0%} silence" if d <= SMEAR_S else "")})
    for i in sorted(say_bad):
        t0, t1, w = say[i]
        flags.append({"kind": "SMEARED", "t": [t0, t1], "what": f"heard «{w}» {t1 - t0:.2f} s long (a collapsed repeat?)"})
    A, B = tokens(wx), tokens(say)
    pairs = align(A, B)
    for a, b in pairs:
        wi, si = A[a][3], B[b][3]
        matched.setdefault(si, wi)
        if si in say_bad or wi in wx_bad:
            continue
        w = wx[wi]; s0, s1 = say[si][0], say[si][1]
        ds, de = w["start"] - s0, w["end"] - s1
        before = silent_share(E, min(w["start"], s0) - 0.3, min(w["start"], s0)) > 0.6
        after = silent_share(E, max(w["end"], s1), max(w["end"], s1) + 0.3) > 0.6
        if abs(ds) > OFF_FAR_S or abs(de) > OFF_FAR_S or (before and abs(ds) > OFF_S) or (after and abs(de) > OFF_S):
            flags.append({"kind": "OFF", "t": [min(w["start"], s0), max(w["end"], s1)],
                          "what": f"«{w['w']}» words.json {w['start']:.2f}-{w['end']:.2f} s, heard {s0:.2f}-{s1:.2f} ({ds:+.2f}/{de:+.2f})"})
    gotA = {a_ for a_, _ in pairs}
    for a_ in range(len(A)):                             # GHOST: a word WhisperX wrote with prob < 0.15 that the hearing has no partner for («ultra» p0.03 in a take
        wi = A[a_][3]                                    # that says «some are better at realistic content»): the island hearing decides what is really there
        if a_ not in gotA and wi not in wx_bad and float(wx[wi].get("prob", 1.0)) < 0.15:
            flags.append({"kind": "GHOST", "t": [wx[wi]["start"], wx[wi]["end"]], "what": f"words.json «{wx[wi]['w']}» (prob {float(wx[wi].get('prob', 1.0)):.2f}) heard by nobody"})
    got = {b_ for _, b_ in pairs}
    unm = [b for b in range(len(B)) if b not in got]
    runs, cur = [], []
    for b in unm:
        if cur and b == cur[-1] + 1:
            cur.append(b)
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = [b]
    if len(cur) >= 2:
        runs.append(cur)
    for r in runs:
        ws_ = [B[b] for b in r if B[b][3] not in say_bad]
        if len(ws_) < 2:
            continue
        t0, t1 = ws_[0][1], ws_[-1][2]
        if any(i not in wx_bad and t0 <= (w["start"] + w["end"]) / 2 <= t1 for i, w in enumerate(wx)):
            continue                                     # words.json has real words under them: a spelling / segmentation difference, not a hole
        flags.append({"kind": "MISSING", "t": [t0, t1], "what": f"heard «{' '.join(x[0] for x in ws_)}», words.json has no sound-backed word there"})
    flags.sort(key=lambda f: f["t"][0])
    return flags, matched


def windows(flags, say):
    """flag windows merged, then out to the breath: heard words chaining within PAUSE_S on either side belong to it"""
    iv = []
    for f in flags:
        a, b = f["t"]
        if iv and a - iv[-1][1] <= MERGE_S:
            iv[-1][1] = max(iv[-1][1], b)
        else:
            iv.append([a, b])
    out = []
    for a, b in iv:
        idx = [i for i, (t0, t1, _) in enumerate(say) if t1 > a and t0 < b]
        if idx:
            lo, hi = idx[0], idx[-1]
            while lo > 0 and say[lo][0] - say[lo - 1][1] < PAUSE_S:
                lo -= 1
            while hi + 1 < len(say) and say[hi + 1][0] - say[hi][1] < PAUSE_S:
                hi += 1
            a, b = min(a, say[lo][0]), max(b, say[hi][1])
        a, b = round(a - 0.1, 3), round(b + 0.1, 3)
        if out and a <= out[-1][1] + MERGE_S:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def islands(E, a, b):
    """voiced runs inside [a, b], split at silences >= ISLAND_GAP_S, runs shorter than ISLAND_MIN_S dropped -> [(t0, t1)]"""
    c, i0 = cells(E, max(0.0, a), b)
    v = c >= room_line(E)[i0:i0 + len(c)]       # the room's own silence line (E106): a restart after a pause of room tone is its own island
    out, k, gap_n = [], 0, int(round(ISLAND_GAP_S / HOP))
    while k < len(v):
        if v[k]:
            j = k
            while j < len(v):
                if v[j]:
                    j += 1; continue
                q = j
                while q < len(v) and not v[q]:
                    q += 1
                if q - j >= gap_n:
                    break
                j = q
            out.append(((i0 + k) * HOP, (i0 + j) * HOP)); k = j
        else:
            k += 1
    return [(round(x, 3), round(y, 3)) for x, y in out if y - x >= ISLAND_MIN_S]


def hear_islands(J, raw, E, wins, wx, log, cache_name):
    """every island inside the windows transcribed on its own -> ([(t0, t1, text)] spans for realign, [(t0, t1, word)] heard words);
    the hearing is cached in review/<cache_name> keyed by the island's times"""
    cache_f = J / "review" / cache_name
    cache = json.load(open(cache_f)) if cache_f.exists() else {}
    CA = cut_audit()
    scratch = Path(tempfile.gettempdir()) / "video-editor" / J.name / "two-transcripts-asr"; scratch.mkdir(parents=True, exist_ok=True)
    spans, heard = [], []
    for a, b in wins:
        isl = islands(E, a, b)
        for t0, t1 in isl:
            key = f"{t0:.2f}-{t1:.2f}"
            if key not in cache:
                got = CA.asr_words(str(raw), max(0.0, t0 - 0.05), t1 + 0.05, scratch)
                if got is None:
                    return None, None
                cache[key] = [[round(w0, 3), round(w1, 3), w] for w, w0, w1 in got if w]
                json.dump(cache, open(cache_f, "w"), indent=0)
            ws_ = cache[key]
            if not ws_:
                log(f"  island {t0:8.2f}-{t1:7.2f}: nothing heard (left wordless)")
                continue
            if not island_ok(key, ws_):                      # invented on a sliver of sound (hear_lib.island_ok): never force-aligned into words.json
                log(f"  island {t0:8.2f}-{t1:7.2f}: «{' '.join(w for _, _, w in ws_)[:60]}» dropped: heard at an impossible rate (left wordless)")
                continue
            words = []
            for w0, w1, w in ws_:
                best = None
                for x in wx:                                 # WhisperX's spelling when it has a word on the same sound (a close token)
                    if x["end"] > w0 - 0.3 and x["start"] < w1 + 0.3 and norm(x["w"]):
                        r = difflib.SequenceMatcher(None, norm(x["w"])[0], w).ratio()
                        if r >= 0.6 and (best is None or r > best[0]):
                            best = (r, x["w"])
                words.append(best[1] if best else w)
                heard.append((w0, w1, w))
            text = " ".join(words)
            spans.append((round(t0 - 0.08, 3), round(t1 + 0.08, 3), text))
            log(f"  island {t0:8.2f}-{t1:7.2f}: «{text[:100]}»")
    return spans, heard


def fix_numerals(doc, clip_name, spans, heard):
    """wav2vec2 squeezes a digit string into a few hundred ms: such a word takes the island hearing's own times"""
    n = 0
    for c in doc["clips"]:
        if Path(c["clip"]).name != clip_name:
            continue
        for w in c["words"]:
            if not any(w["start"] >= a and w["end"] <= b for a, b, _ in spans) or not any(ch.isdigit() for ch in w["w"]):
                continue
            tok = norm(w["w"])
            hit = [s for s in heard if norm(s[2]) == tok and abs(s[0] - w["start"]) < 3.0]
            if hit:
                w["start"], w["end"] = round(hit[0][0], 3), round(max(hit[0][1], hit[0][0] + 0.2), 3); n += 1
    return n


def drop_window_leftovers(doc, clip_name, wins, spans, E):
    """a WhisperX word inside a repaired window that no island span touched sits on silence (the fiction being repaired): dropped"""
    n = 0
    for c in doc["clips"]:
        if Path(c["clip"]).name != clip_name:
            continue
        keep = []
        for w in c["words"]:
            inwin = any(a <= w["start"] and w["end"] <= b for a, b in wins)
            onspan = any(w["end"] > a and w["start"] < b for a, b, _ in spans)
            if inwin and not onspan and silent_share(E, w["start"], w["end"]) > 0.5:
                n += 1; continue
            keep.append(w)
        c["words"] = keep
    return n


def check_clip(J, doc, c, log, heard_override=None):
    name = Path(c["clip"]).name
    raw = clip_path(J, name, doc)
    say = say_words(J, name, raw, log)
    if say is None:
        return None
    E = energy(raw)
    say = snap_words(say, E)
    if heard_override is None:                           # a hearing by island already made (an earlier run) is the better reference inside its islands:
        cf = J / "review" / f"say-islands-{Path(name).stem}.json"    # the whole-clip pass stays smeared there forever, the repair is not
        if cf.exists():
            try:
                isl = island_filter(json.load(open(cf)), log)
                wins = [tuple(map(float, k.split("-"))) for k in isl]
                heard = [(w0, w1, w) for k in isl for w0, w1, w in isl[k]]
                heard_override = (wins, heard)
            except Exception:
                heard_override = None
    if heard_override:                                   # after a repair: inside the repaired windows the island hearing is the reference
        wins, heard = heard_override
        say = sorted([s for s in say if not any(a - 0.1 <= s[0] <= b + 0.1 for a, b in wins)] + list(heard), key=lambda s: s[0])
    wx = [w for w in c["words"] if w.get("start") is not None and w.get("end") is not None]
    flags, matched = compare(wx, say, E)
    return {"clip": name, "raw": str(raw), "digital_silence_share": round(digital_share(E), 4), "flags": flags,
            "windows": windows(flags, say), "_E": E, "_wx": wx}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("job")
    ap.add_argument("--apply", action="store_true", help="re-align the disagreeing islands in transcript/words.json (backup: words.whisperx-vad.json)")
    ap.add_argument("--clip", default=None, help="only this clip")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    J = Path(a.job)
    log = (lambda m: None) if a.quiet else (lambda m: print(f"[two-transcripts] {m}", flush=True))
    wp = J / "transcript/words.json"
    if not wp.exists():
        sys.exit(f"[two-transcripts] no {wp}")
    doc = json.load(open(wp))
    cut_audit().ASR_LANG[0] = doc.get("language") or None    # islands heard in the job's language, never a per-slice guess (asr_cli.job_language, 2026-10-29)
    report = {"clips": [], "applied": False, "residual": 0}
    exit_code = 0
    clips = [c for c in doc["clips"] if not a.clip or Path(c["clip"]).name == Path(a.clip).name]
    (J / "review").mkdir(exist_ok=True)
    for c in clips:
        r = check_clip(J, doc, c, log)
        if r is None:
            print(f"[two-transcripts] the independent ASR could not hear {Path(c['clip']).name} (review/say-*.err): NOT checked", file=sys.stderr)
            sys.exit(3)
        E, wx = r.pop("_E"), r.pop("_wx")
        ds = r["digital_silence_share"]
        log(f"{r['clip']}: {len(r['flags'])} disagreement(s) -> {len(r['windows'])} window(s) to hear by island; digital silence {ds:.1%} of the clip"
            + (" (HARD-GATED audio: no room tone between words, WhisperX's aligner is least reliable here)" if ds > 0.02 else ""))
        for f in r["flags"]:
            log(f"  {f['kind']:8s} {f['t'][0]:8.2f}-{f['t'][1]:7.2f}  {f['what']}")
        if r["windows"]:
            stem = Path(r["clip"]).stem
            spans, heard = hear_islands(J, Path(r["raw"]), E, r["windows"], wx, log, f"say-islands-{stem}.json")
            if spans is None:
                print("[two-transcripts] the island hearing failed (the slice ASR is unavailable)", file=sys.stderr)
                sys.exit(3)
            r["spans"] = spans
            sp = J / "review" / f"realign-spans.auto{'' if len(clips) == 1 else '-' + stem}.json"
            sp.write_text(json.dumps({"clip": r["clip"], "spans": [list(x) for x in spans]}, indent=1))
            r["spans_file"] = str(sp)
            if a.apply and spans:
                py = venv_python()
                if not py:
                    print("[two-transcripts] the WhisperX venv is missing (transcribe.sh builds it): cannot re-align", file=sys.stderr)
                    sys.exit(3)
                log(f"re-aligning {len(spans)} island(s) with realign-spans.py (wav2vec2, the WhisperX venv)")
                pr = subprocess.run([py, str(ROOT / ".claude/skills/rough-cut/scripts/realign-spans.py"), str(J), str(sp)],
                                    capture_output=True, text=True, stdin=subprocess.DEVNULL)
                (J / "review" / f"realign-{stem}.log").write_text(pr.stdout + pr.stderr)
                if pr.returncode != 0:
                    print(f"[two-transcripts] realign-spans failed: {(pr.stderr or pr.stdout)[-400:]}", file=sys.stderr)
                    sys.exit(3)
                r["realign"] = [l for l in pr.stdout.splitlines() if l.startswith("[realign]")][:6]
                doc = json.load(open(wp))
                nfix = fix_numerals(doc, r["clip"], spans, heard)
                ndrop = drop_window_leftovers(doc, r["clip"], r["windows"], spans, E)
                if nfix or ndrop:
                    json.dump(doc, open(wp, "w"), indent=2)
                    log(f"{nfix} numeral(s) timed from the island hearing, {ndrop} silent leftover word(s) dropped")
                report["applied"] = True
                c2 = next(x for x in doc["clips"] if Path(x["clip"]).name == r["clip"])
                r2 = check_clip(J, doc, c2, lambda m: None, heard_override=(r["windows"], heard))
                left = [f for f in r2["flags"] if not (f["kind"] == "SMEARED" and "heard" in f["what"])]
                r["residual"] = left
                report["residual"] += len(left)
                log(f"after the re-alignment: {len(left)} disagreement(s) left")
                for f in left:
                    log(f"  LEFT {f['kind']:8s} {f['t'][0]:8.2f}-{f['t'][1]:7.2f}  {f['what']}")
            elif spans:
                exit_code = 1
        report["clips"].append(r)
    (J / "review/two-transcripts.json").write_text(json.dumps(report, indent=1))
    if report["applied"] and report["residual"]:
        exit_code = 2
    n_sp = sum(len(r.get("spans", [])) for r in report["clips"])
    print(f"[two-transcripts] {len(clips)} clip(s): {n_sp} island(s) {'re-aligned' if report['applied'] else 'disagree'}"
          + (f", {report['residual']} disagreement(s) left" if report["applied"] else "") + f" -> review/two-transcripts.json (exit {exit_code})")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
