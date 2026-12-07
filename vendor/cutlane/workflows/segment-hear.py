#!/usr/bin/env python3
# /// script
# dependencies = ["numpy>=1.24"]
# ///
"""segment-hear: re-hear every KEPT segment of a cut with an independent ASR and compare it with what the segment is supposed to say.

Why (2026-10-24, ai-models, her "the cuts are bad, never ever again"): WhisperX's words.json mis-timed the words where she restarted
a line, so an abandoned take ("instead we will use it to run a creative") and three false starts ("isn't there / isn't such / there
isn't such a thing") sat inside kept segments while their text said a clean sentence. The editorial cut, both cut judges, the stutter
check and the final listen (one pass over the whole file: the ASR collapses a repeat) all read or produced clean text and delivered.
This gate does not trust words.json: `cut-audit.py --say` hears the RAW in <= 30 s windows (cached per clip in review/say-<clip>.txt),
and each segment's heard words are diffed against its planned `transcript`.

BLOCKER  - 2+ heard words beyond the plan at a segment's start or end (a take left in, a false start), one straddling word is ASR fuzz;
         - 3+ extra heard words inside a segment (a restart inside it);
         - the same 4+ words heard twice within 10 s of kept speech (a line said twice across a joint);
         - a segment's own first / last two words not heard inside it (fuzzy), or a segment with almost nothing heard,
           CONFIRMED on the kept span heard ALONE first (the whole-clip pass collapses a line said twice; 2026-10-29): a span
           whose own hearing has those words is a WARN, never a blocker.
         - a kept span's last word ends on a t / k / p whose RELEASE the cut leaves out (her note 2026-11-04, «test», «what you
           make» heard cut: the burst after the silent closure; `cut-edge-audit.release_verdict`, two reviewers on 9 jobs); fix it at
           the source with `cut-edge-audit.py <job> --fix`, then re-splice.
         - VOICEDGAP (C1, 2026-11-04, elevenlabs-voices-body 1:43): a restart hidden under ONE smeared word or in a «pause» no
           transcript wrote: energy + pitch + syllable peaks nominate, the window heard ALONE decides (`voicedgap.py`).
WARN     - the same 3 words twice within 10 s (often rhetoric: "it can be ... it can be": read it);
         - the same 4+ words twice when BOTH copies are demo samples she plays (transcript/samples.json, C2) AND carry two different voice names:
           two voices reading one script is the demo, never a retake;
         - a short burst past a span's end that reaches the next word: release or onset, for the ear.
Every heard word's onset is snapped to where its SOUND starts (hear_lib: a 50 ms energy strip of the raw), and a heard word with
no sound under it at all is dropped before it can count as "extra" (ai-models: «there» heard 1.3 s early across a digital-zero gap
made S25 a false blocker). This is the AFTER-the-cut half of her two-transcripts rule; `two-transcripts.py` is the BEFORE half.
Writes review/segment-hear.{json,md}; prints BLOCKER:/WARN: lines; exit 2 on a blocker.

    uv run workflows/segment-hear.py projects/<job> [--cuts transcript/cuts.json]
"""
import argparse, difflib, importlib.util, json, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hear_lib import ROOT, norm, clip_path, say_words, island_words, energy, snap_words, voiced_at, silent_share, repeat_overlap  # noqa: E402
import voicedgap  # noqa: E402


def _abandoned(words):
    """the «cut cut» takes of a clip (skool-takes.abandoned_spans), or none when that module cannot load"""
    try:
        spec = importlib.util.spec_from_file_location("skool_takes", ROOT / "workflows/skool-takes.py")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        return m.abandoned_spans(words)
    except Exception:
        return []

DISTINCT_OVERLAP = 0.5            # two clean segments that share a 4-word run but under half of the shorter one's words are two sentences, not a retake (E98)
_CA = [None]


def alone_words(J, raw, t0, t1, lang):
    """the KEPT span [t0, t1] heard ON ITS OWN (cut-audit's slice ASR, silence before it, the job's language): exactly the audio the
    viewer gets there, so no word outside the cut can count. None when the ASR cannot run.
    Why (2026-10-29, jev-for-images): the whole-clip pass collapses a line she said twice into ONE copy and times it on the earlier
    take, so a segment holding the clean LAST take read as «its first words are not heard» (S15 «think normal», S43, S46, S52, S105,
    S114, S132, S139, S143) or «almost nothing heard» (S59 «up to 16 megabytes each»: two takes 0.3 s apart, heard as one); each span
    heard alone says exactly its plan («up to 16 mb each», «number 6 empty shelves», «it looks at the picture»)."""
    if _CA[0] is None:
        spec = importlib.util.spec_from_file_location("cut_audit", ROOT / "workflows/cut-audit.py")
        _CA[0] = importlib.util.module_from_spec(spec); spec.loader.exec_module(_CA[0])
        _CA[0].ASR_LANG[0] = lang
    scratch = Path(tempfile.gettempdir()) / "video-editor" / Path(J).name / "segment-hear-asr"
    got = _CA[0].asr_words(str(raw), t0, t1, scratch, pad="pre")
    return None if got is None else [x for w, _, _ in got for x in norm(w)]


def heard_words(J, clip, doc=None):
    """[(onset, word)] of the independent hearing, onsets on the sound, wordless-sound words dropped; None when the ASR cannot run"""
    raw = clip_path(J, clip, doc)
    W = say_words(J, clip, raw)
    if W is None:
        return None
    E = energy(raw)
    isl = island_words(J, clip)                          # two-transcripts' hearing by island replaces the whole-clip words inside its windows
    if isl:
        wins, heard = isl
        W = sorted([x for x in W if not any(a - 0.1 <= x[0] <= b + 0.1 for a, b in wins)] + heard, key=lambda x: x[0])
    out = []
    for t0, t1, w in snap_words(W, E):
        if silent_share(E, t0, min(t1, t0 + 0.5)) >= 0.999 and not voiced_at(E, t0):
            continue                                     # the ASR heard a word where there is no sound: never a reason to block
        out += [(t0, x) for x in norm(w)]
    return out


def clipped_start(s, plan, heard, near):
    """E113 (google-flow-jessica 2026-11-09, part2 1999.04): the onset of the plan's first words when the hearing has NEITHER of the first two inside the
    cut (from 0.05 s before it) but has one of them in the 0.5 s before it, else None. The start check's pool reaches 0.3 s before the cut (ASR fuzz),
    and onsets sit on the sound (snap_words): «takes» was heard at 1998.70 and «you» at 1998.90, the cut started at 1999.04, the pool counted «you» as
    heard, and the shipped cut said «…right here. from zero to pro» with 0 blockers while the edge
    audit, the read-back and a hearing of the voice all named it. A word whose sound starts before the cut goes to the span heard ALONE (the
    audio the viewer gets), which decides as for any lost edge."""
    inside = [w for t, w in heard if s["start"] - 0.05 <= t < s["start"] + 2.5][:6]
    first = plan[:2]
    if not first or any(near(x, inside) for x in first):
        return None
    pre = [t for t, w in heard if s["start"] - 0.5 <= t < s["start"] - 0.05 and any(near(x, [w]) for x in first)]
    return pre[0] if pre else None


def release_cuts(J, spans, segs, wdoc):
    """([blockers], [warnings]) for the kept spans whose last word loses its t / k / p release at the cut (cut-edge-audit.release_verdict)"""
    spec = importlib.util.spec_from_file_location("cut_edge_audit", Path(__file__).resolve().parent / "cut-edge-audit.py")
    E = importlib.util.module_from_spec(spec); spec.loader.exec_module(E)
    xs, ws, bl, wa = {}, {}, [], []
    for i, s in enumerate(spans):
        clip = s.get("clip") or next((J / "raw").glob("*.mp4")).name
        if clip not in xs:
            xs[clip] = E.load_pcm(clip_path(J, clip, wdoc))
            ws[clip] = E.words_of(J, clip)
        rv = E.release_verdict(xs[clip], dict(s, clip=s.get("clip") or clip), [dict(t, clip=t.get("clip") or clip) for t in segs], ws[clip])
        if rv is None:
            continue
        kind, r, bound = rv
        last = (norm(s.get("transcript") or s.get("text") or "") or ["?"])[-1]
        if kind == "cut":
            bl.append(f"S{i} (raw {s['start']:.2f}-{s['end']:.2f}): the last word «{last}» loses its final t / k / p: its release runs to "
                      f"{r:.2f}, the cut is at {s['end']:.2f} (fix: cut-edge-audit.py <job> --fix, then re-splice)")
        else:
            wa.append(f"S{i} (raw {s['end']:.2f}): a short burst after «{last}» runs to {r:.2f}, past the next word / segment at {bound:.2f}: "
                      f"its release or the next word's onset, listen")
    return bl, wa


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--cuts", default="transcript/cuts.json")
    a = ap.parse_args()
    J = Path(a.job)
    wdoc = json.load(open(J / "transcript/words.json")) if (J / "transcript/words.json").exists() else None
    c = json.load(open(J / a.cuts))
    segs = c["segments"] if isinstance(c, dict) else c
    merged = []                                          # contiguous pieces of one clip (next.start == prev.end) are ONE kept span: the body engine splits a
    for s in segs:                                       # sentence on its grid and both pieces carry the whole sentence's text (ai-models-body S29/S30)
        if merged and s.get("clip") == merged[-1].get("clip") and abs(float(s["start"]) - float(merged[-1]["end"])) < 0.05:
            prev = merged[-1]; tp, ts = prev.get("transcript") or prev.get("text") or "", s.get("transcript") or s.get("text") or ""
            merged[-1] = dict(prev, end=s["end"], transcript=(tp if ts == tp or ts in tp else (ts if tp in ts else tp + " " + ts)))
        else:
            merged.append(dict(s))
    segs = merged
    cache, rows, blockers, warns, stream, t_out = {}, [], [], [], [], 0.0
    for i, s in enumerate(segs):
        clip = s.get("clip") or next((J / "raw").glob("*.mp4")).name
        if clip not in cache:
            cache[clip] = heard_words(J, clip, wdoc)
            if cache[clip] is None:
                print(f"BLOCKER: the independent ASR could not hear {clip} (review/say-*.err): the cut was NOT re-heard")
                sys.exit(2)
        heard = [(t, w) for t, w in cache[clip] if s["start"] - 0.05 <= t < s["end"] - 0.08]
        hw = [w for _, w in heard]
        plan = norm(s.get("transcript") or s.get("text") or "")
        row = {"seg": i, "raw": [s["start"], s["end"]], "out": round(t_out, 1), "plan": " ".join(plan), "heard": " ".join(hw), "extra": []}
        if plan:
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, plan, hw, autojunk=False).get_opcodes():
                n = (j2 - j1) - ((i2 - i1) if op == "replace" else 0)
                if op in ("insert", "replace") and n > 0:
                    edge = j1 == 0 or j2 == len(hw)
                    row["extra"].append({"words": " ".join(hw[j1:j2]), "n": n, "edge": edge})
                    if (edge and n >= 2) or n >= 3:
                        msg = (f"S{i} (out ~{t_out:.0f} s, raw {s['start']:.2f}-{s['end']:.2f}): heard «{' '.join(hw[j1:j2])}» "
                               f"beyond the plan «{' '.join(plan)[:80]}» (a take or false start left in)")
                        # the whole-clip pass can invent a tail («thank you» on a pause, kimi-vs-opus S10 2026-10-30): the kept span heard ALONE decides, as for a lost edge below
                        ha = alone_words(J, clip_path(J, clip, wdoc), s["start"], s["end"], (wdoc or {}).get("language"))
                        if ha is not None and len(ha) >= 2 and not set(hw[j1:j2]) & set(ha):
                            warns.append(f"{msg}; CLEARED: the kept span heard alone says «{' '.join(ha)}»")
                        else:
                            blockers.append(msg + (f"; heard alone: «{' '.join(ha)}»" if ha is not None else ""))
            # EDGE: the plan's own first / last two words must be heard at the segment's edges (fuzzy: «length» / «land», «strength» / «strengths»
            # are the same word to this check, a missing word is not). The lanes' read-back asks the same question of the spliced audio with an
            # exact match and mis-fires on ASR spelling; this, on the raw with the independent hearing, is the one that blocks (2026-10-24).
            def near(x, pool):
                return any(x == y or difflib.SequenceMatcher(None, x, y).ratio() >= 0.6 for y in pool)
            pending = []
            if len(plan) >= 2 and len(hw) >= 2:          # one unheard word of the two is ASR fuzz («type» for «step»); both unheard is a lost edge
                head = [w for t, w in cache[clip] if s["start"] - 0.3 <= t < s["start"] + 2.5][:6] + hw[:6]
                tail = [w for t, w in cache[clip] if s["end"] - 2.5 <= t < s["end"] - 0.02][-6:] + hw[-6:]
                # + the segment's own first / last heard words (clone-yourself 2026-10-25): a segment that ends on a kept silent screen action
                # (a login, copying a key: 4 s of digital zero) has its last words > 2.5 s before the cut, which the time window alone called lost
                if not any(near(x, tail) for x in plan[-2:]):
                    pending.append(("end", f"S{i} (out ~{t_out:.0f} s, raw {s['start']:.2f}-{s['end']:.2f}): its last words «{' '.join(plan[-2:])}» are not heard inside it (heard ends «{' '.join(hw[-4:])}»)"))
                if not any(near(x, head) for x in plan[:2]):
                    pending.append(("start", f"S{i} (out ~{t_out:.0f} s, raw {s['start']:.2f}-{s['end']:.2f}): its first words «{' '.join(plan[:2])}» are not heard inside it (heard opens «{' '.join(hw[:4])}»)"))
                else:
                    pre = clipped_start(s, plan, cache[clip], near)
                    if pre is not None:
                        pending.append(("start", f"S{i} (out ~{t_out:.0f} s, raw {s['start']:.2f}-{s['end']:.2f}): its first words «{' '.join(plan[:2])}» are heard only "
                                                 f"from {pre:.2f}, before the cut: the cut may clip them"))
            elif len(plan) >= 2 and len(hw) < 2:
                pending.append(("none", f"S{i} (out ~{t_out:.0f} s, raw {s['start']:.2f}-{s['end']:.2f}): planned «{' '.join(plan)[:60]}», almost nothing heard inside it («{' '.join(hw)}»)"))
            if pending:                                  # an edge the whole-clip pass lost is confirmed on the kept span heard ALONE before it blocks
                ha = alone_words(J, clip_path(J, clip, wdoc), s["start"], s["end"], (wdoc or {}).get("language"))
                for kind, msg in pending:                # stricter than the whole-clip check: the plan's OWN first / last word, at the span's edge
                    hd_ok = ha is not None and len(ha) >= 2 and near(plan[0], ha[:3])
                    tl_ok = ha is not None and len(ha) >= 2 and near(plan[-1], ha[-3:])
                    if (kind == "start" and hd_ok) or (kind == "end" and tl_ok) or (kind == "none" and hd_ok and tl_ok):
                        warns.append(f"{msg}; CLEARED: the kept span heard alone says «{' '.join(ha)}»")
                    else:
                        blockers.append(msg + (f"; heard alone: «{' '.join(ha)}»" if ha is not None else ""))
                        if kind != "none":
                            row["extra"].append({"words": " ".join(plan[-2:] if kind == "end" else plan[:2]), "n": 2, "edge": True,
                                                 ("unheard_end" if kind == "end" else "unheard_start"): True})
        stream += [(t_out + (t - s["start"]), w, i, t, Path(clip).name) for t, w in heard]
        rows.append(row)
        t_out += s["end"] - s["start"]
    import playback as PB
    play = PB.spans(J)                                  # C2: demo samples she plays (transcript/samples.json, confirmed from the raw)
    seen = {}
    for k in (4, 3):
        for p in range(len(stream) - k + 1):
            g = tuple(w for _, w, _, _, _ in stream[p:p + k]); t = stream[p][0]
            q = seen.get((k, g))
            if q is not None and t - stream[q][0] <= 10 and p >= q + k:
                msg = f"«{' '.join(g)}» heard twice: out ~{stream[q][0]:.0f} s (S{stream[q][2]}) and ~{t:.0f} s (S{stream[p][2]})"
                ra, rb = rows[stream[q][2]], rows[stream[p][2]]
                ov, run = repeat_overlap(ra["heard"].split(), rb["heard"].split())
                clean = not any(x["n"] >= 2 for r_ in (ra, rb) for x in r_["extra"])    # both segments heard exactly as planned (a filler «uh» is not a take)
                if k == 4 and stream[q][2] != stream[p][2] and PB.two_voices(J, stream[q][4], stream[q][3], stream[p][4], stream[p][3]):
                    warns.append(msg + " (two demo samples, two different voices reading one script: transcript/samples.json, kept by design)")
                elif k == 4 and stream[q][2] != stream[p][2] and ov < DISTINCT_OVERLAP and clean:
                    # E98 (2026-10-26, creating-ai-avatars-images): she ANNOUNCES a prompt and then DICTATES it, and the two sentences share «a prompt to create»: not a retake
                    warns.append(msg + f" (two different sentences: they share a {run}-word run, {ov:.0%} of the shorter one; both heard as planned)")
                elif k == 4 and stream[q][2] != stream[p][2]:   # across a joint only; inside ONE kept segment it is her own sentence
                    blockers.append(msg + f" (a line said twice across a joint; {ov:.0%} of the shorter segment repeated)")    # («we are gonna do two things. We are gonna use HeyGen», 2026-10-25)
                elif not any(" ".join(g) in b for b in blockers):
                    warns.append(msg + " (rhetoric or a repeat: read it)")
            seen[(k, g)] = p
    rb, rw = release_cuts(J, segs, c["segments"] if isinstance(c, dict) else c, wdoc)
    blockers += rb; warns += rw
                                                        # C2 coverage: every demo sample she plays is in the cut, whole and in order
    pb_bad, pb_stay = PB.coverage(J, c["segments"] if isinstance(c, dict) else c, wdoc,
                                  {cc["clip"]: _abandoned(cc["words"]) for cc in wdoc.get("clips", [])})
    blockers += pb_bad
    warns += [f"PLAYBACK raw {x['start']:.2f}-{x['end']:.2f} {x['voice']} «{x['text'][:50]}» stays out of the cut: {x['why']}" for x in pb_stay]
    voicedgap._CA = _CA                                 # one slice-ASR server for both (review r1 nit: never load the model twice)
    vb, vw, vrows = voicedgap.check(J, c["segments"] if isinstance(c, dict) else c, wdoc, playback=play)
    blockers += vb; warns += vw
    blockers = list(dict.fromkeys(blockers)); warns = list(dict.fromkeys(warns))
    # review/segment-hear-ack.json: [{"match": "<text of the blocker>", "why": "<what the raw really says>"}], written only by whoever LISTENED to
    # the raw there (an app playing her title back, an ASR hallucination the raw slice disproves); an acked blocker stays in the report as a warning
    ackp = J / "review/segment-hear-ack.json"
    if ackp.exists():
        acks = json.load(open(ackp))
        for b in list(blockers):
            k = next((x for x in acks if x.get("match") and x["match"] in b), None)
            if k:
                blockers.remove(b); warns.append(f"ACKED ({k.get('why', '')}): {b}")
    (J / "review").mkdir(exist_ok=True)
    json.dump({"blockers": blockers, "warnings": warns, "segments": rows, "voicedgap": vrows}, open(J / "review/segment-hear.json", "w"), indent=1)
    (J / "review/segment-hear.md").write_text("\n".join([f"# segment-hear: {len(blockers)} blocker(s), {len(warns)} warning(s)", ""]
                                                      + [f"- BLOCKER {b}" for b in blockers] + [f"- WARN {w}" for w in warns]) + "\n")
    for b in blockers:
        print("BLOCKER:", b)
    for w in warns:
        print("WARN:", w)
    print(f"[segment-hear] {len(segs)} segments re-heard: {len(blockers)} blocker(s), {len(warns)} warning(s)")
    sys.exit(2 if blockers else 0)


if __name__ == "__main__":
    main()
