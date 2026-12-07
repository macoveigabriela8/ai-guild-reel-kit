#!/usr/bin/env python3
"""THE JOIN GATE (her 2026-10-23: «cuts are the most important part», «i would recommend to start … ??» at 14:06 of n8n functions: the cut kept the
start of an abandoned take glued to the END of the next take; «2 AIs or? QA bulletproof solution pls»).

Every join where speech was cut out is read the way the VIEWER hears it (the last words before ‖ the first words after, plus what was dropped between)
by TWO independent judges on different models (opus + sonnet, `claude_json`, either subscription). A join either one calls bad goes to a REPAIR call
that sees the raw words around it with indices (kept words marked, takes she abandoned with «cut cut» marked untouchable) and returns word ranges to
drop / keep; the EDL is changed, and both judges read the repaired joins again. At most ROUNDS rounds; a join still bad after that is a BLOCKER
(she hears it only then). A deterministic check runs beside the judges: a kept sentence that stops without its full stop while the raw goes straight
on with a word that was cut (the 14:06 shape) is always sent to the judges' attention.

    uv run workflows/skool-joints.py <job> [--check]        # --check: judge only, change nothing
Called by skool-fast.py right before the chapter double check: check(J, log, apply=True)."""
import argparse, hashlib, json, re, sys, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import claude_json, session_kept  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CTX = 22                 # words shown each side of a join
DROP_SHOW = 60           # words of the dropped speech shown to the judges
WINDOW_S = 45.0          # the repair sees the raw this far either side of a join
ROUNDS = 3
JUDGES = (("A", "opus"), ("B", "sonnet"))

JUDGE_PROMPT = """You check the CUTS of an online lesson (a teacher talking about AI / n8n / automation, often over a screen recording). The speaker films in
takes: she restarts a sentence when she stumbles, and says «cut cut» to throw away the take she just said; the take AFTER the marker is the one meant
to stay. Below is every place where speech was cut out. Each join shows what the VIEWER hears: the words before ‖ the words after, then DROPPED: what
was removed between them.

A join is BAD when the viewer hears any of these:
- a sentence that stops part way and a different sentence carries on (e.g. «I would recommend to start ‖ whenever you want to transform…»);
- the words after the join begin in the middle of a sentence whose beginning was cut;
- a reference to something that was only said in the dropped part («as I said», «this one», «that step» with nothing before it);
- the same point said twice in a row (a retake that was not removed);
- a kept part that belongs to a take she abandoned with «cut cut» while the restart is (partly) dropped.
A join is FINE when the two sides read as natural speech one after the other, even if it is a jump to a new topic or a pause trim.
A join marked CHAPTER CARD shows a full-screen section title between the two sides: the words after it open a NEW section the viewer has just seen named,
so «second group…», «next…» or a new topic right after the card is natural, not a reference to dropped speech.
A side marked DEMO CLIP is a recording she PLAYS on screen (an AI character, an app's voice sample), not her own speech: her signpost announcing it
(«and clip number 3 ‖ …», «listen to this ‖ …») followed by the clip's own line is natural, and the clip's line never has to continue her sentence;
the note quotes the clip's own words, and every other word on either side is HERS and is judged as usual.
Judge only the joins; do not rewrite anything. Be strict: a viewer notices every broken sentence.

{rows}

Answer with ONE JSON object: {{"bad": [{{"j": <join number>, "why": "<one short sentence>"}}]}}. An empty list when every join is fine."""

REPAIR_PROMPT = """You repair the CUTS of an online lesson. The speaker films in takes and says «cut cut» to throw away the take she just said: the LAST
complete take of a line is the one to keep. Below, for each broken join, the raw speech around it, word by word as  <index>:<word>. Words the video
currently KEEPS are inside ⟦ ⟧. Words inside ⟪CUT-CUT TAKE …⟫ belong to a take she abandoned: they may NEVER be kept. Words inside ⟨HAND-KEPT …⟩ are a person's decision: they may NEVER be
dropped and their edges never move; repair the OTHER side of the join.

Make each join read as natural, whole speech with the SMALLEST change, using only these two moves on word indices of that window:
- "drop": [first, last]  remove kept words (e.g. the half sentence of an abandoned attempt);
- "keep": [first, last]  bring back cut words (e.g. the beginning of the last complete take, a sentence's missing end).
Keep every sentence whole (from its first word to its full stop). Never keep a «cut cut» marker or a word of a ⟪CUT-CUT TAKE⟫. Never drop a whole
explanation to make a join smooth: prefer bringing back the restart of the take that was kept.

{rows}

Answer with ONE JSON object: {{"fixes": [{{"j": <join number>, "drop": [[first, last], ...], "keep": [[first, last], ...], "why": "<one sentence>"}}]}}"""


def _takes():
    import importlib.util
    sp = importlib.util.spec_from_file_location("skool_takes", str(Path(__file__).resolve().parent / "skool-takes.py"))
    T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
    return T


def _restart_starts(W):
    """{clip: [i, ...]}: where a restart with a word added («D C | D X C», camera-moves 2026-10-27: «the angle | the camera angle») starts in the raw words, by the same text rule the cut and
    the final audio check use (skool-stutter.added_word_restarts). Empty when the detector cannot load: the gate then behaves as before."""
    try:
        import importlib.util
        sp = importlib.util.spec_from_file_location("skool_stutter_j", str(Path(__file__).resolve().parent / "skool-stutter.py"))
        St = importlib.util.module_from_spec(sp); sp.loader.exec_module(St)
        return {clip: [i for i, _ in St.added_word_restarts(ws)] for clip, ws in W.items()}
    except Exception:
        return {}


def restart_words(W):
    """{clip: {word index}}: the words of every restart that the repair may NEVER bring back (D C D of «D C | D X C»): the abandoned attempt. The judges read «straighten ‖ the camera angle
    second group…» as unrelated, the repair then brought «the angle» back and the stumble came back with it, twice, after the repair agent had cut it twice."""
    return {clip: {k for i in idx for k in (i, i + 1, i + 2)} for clip, idx in _restart_starts(W).items()}


def restart_cuts(W):
    """{clip: [frozenset of word indices]}: the two cuts that remove a restart and leave «D X C» whole, «D C» out or «C D» out. A join that dropped exactly one of them is the intended cut,
    not a broken sentence (it is not judged); a join that dropped anything else, or only the second «D», still is."""
    return {clip: [fs for i in idx for fs in (frozenset((i, i + 1)), frozenset((i + 1, i + 2)))] for clip, idx in _restart_starts(W).items()}


def wend(w):
    """a word's real end: the aligner sometimes stretches one word over her pause («Another» 1490.1 -> 1494.8, 2026-10-23); such a word is its first second"""
    return min(w["end"], w["start"] + 1.0) if w["end"] - w["start"] > 1.2 else w["end"]


def mid(w):
    return (w["start"] + wend(w)) / 2


def load(J):
    W = {c["clip"]: sorted(c["words"], key=lambda w: w["start"]) for c in json.load(open(J / "transcript/words.json"))["clips"]}
    cd = json.load(open(J / "transcript/cuts.json"))
    return W, cd


def kept(W, sg):
    return [i for i, w in enumerate(W.get(sg["clip"], [])) if sg["start"] <= mid(w) <= sg["end"]]


def card_titles(J):
    """{segment index: chapter card title}: the cards review/cut-report.json lays before a segment (the viewer sees the title full screen at that join)"""
    try:
        return {int(c["before_seg"]): str(c.get("title", "")) for c in json.loads((Path(J) / "review/cut-report.json").read_text()).get("cards", [])
                if c.get("before_seg") is not None}
    except Exception:
        return {}


def demo_spans(J):
    """{clip: [(start, end, voice)]}: the confirmed demo samples she plays (transcript/samples.json, C2)"""
    try:
        import playback
        out = {}
        for s_ in playback.samples(J):
            v = s_.get("voice") or ""
            out.setdefault(s_["clip"], []).append((s_["start"], s_["end"], "a demo clip" if not v or re.fullmatch(r"hand\d+", v) else v))
        return out
    except Exception:
        return {}


def demo_of(sg, demos, W=None):
    """«<voice>'s own line: «<the sample's words in this segment>»» for the confirmed demo sample segment sg plays (overlapping it by half the shorter of
    the two), else ''. The clip's own words are quoted (reviewer A): a piece grown over her signpost holds HER words too, and those stay hers to judge"""
    for a, b, v in (demos or {}).get(Path(sg["clip"]).name, []):
        ov = min(b, sg["end"]) - max(a, sg["start"])
        if ov > 0 and ov >= 0.5 * min(b - a, sg["end"] - sg["start"]):
            ws = [w["w"] for w in (W or {}).get(sg["clip"], []) if max(a, sg["start"]) - 0.05 <= mid(w) <= min(b, sg["end"]) + 0.05]
            return f"{v}'s own line" + (f": «{' '.join(ws)}»" if ws else "")
    return ""


def join_row(x):
    """one join as the judges read it: the words each side, what was dropped, the timing check's note, the chapter card the viewer sees there and a
    demo clip she plays on either side (E113: «and clip number 3 ‖ Want one like me? I'll show you how.» was judged a broken sentence on every run)"""
    note = f"\n  NOTE (a timing check, not a verdict): {x['flag']}" if x["flag"] else ""
    card = f"\n  CHAPTER CARD «{x['card']}» is shown full screen between the two sides: a new section starts here" if x.get("card") else ""
    demo = "".join(f"\n  DEMO CLIP plays {side}: {x[k]} (a recording she plays, not her speech; any other words on that side are hers)"
                   for side, k in (("before the join", "demo_left"), ("after the join", "demo_right")) if x.get(k))
    return f"JOIN {x['j']}:\n  …{x['left']} ‖ {x['right']}…\n  DROPPED: {x['dropped'] or '(nothing)'}{note}{card}{demo}"


def joins(W, segs, skip=None, cards=None, demos=None):
    """[{j, left, right, dropped, flag, card, clip, t0, t1}] for every join where speech was cut out (a pause trim has nothing to judge). `skip` = restart_cuts(W): a join that dropped exactly
    the words of one of those cuts is the intended removal of a restart and is not judged. `cards` = card_titles(J): a join a chapter card sits on says so (camera-moves
    2026-10-27, E104: «…straighten the camera angle ‖ second group, in and out» was judged «mid-thought, implies a first group» with the group map playing right there)."""
    seq = [(k, sg["clip"], i) for k, sg in enumerate(segs) for i in kept(W, sg)]
    first = {}
    for n, (k, _, _) in enumerate(seq):
        first.setdefault(k, n)
    out = []
    for k in range(1, len(segs)):
        a, b = segs[k - 1], segs[k]
        pos = first.get(k)
        if pos is None or pos == 0:
            continue
        same = a["clip"] == b["clip"] and b["start"] >= a["end"]
        ws = W.get(a["clip"], [])
        dropped = [i for i, w in enumerate(ws) if a["end"] < mid(w) < b["start"]] if same else []
        if same and not dropped:
            continue
        if same and skip and frozenset(dropped) in skip.get(a["clip"], ()):
            continue
        txt = lambda xs: " ".join(W[c][i]["w"] for _, c, i in xs)
        left, right = seq[max(0, pos - CTX):pos], seq[pos:pos + CTX]
        last = W[left[-1][1]][left[-1][2]] if left else None
        flag = ""
        if same and last is not None and not str(last["w"]).rstrip().endswith((".", "?", "!")) and ws[dropped[0]]["start"] - last["end"] < 0.6:
            flag = f"the kept sentence stops at «{last['w']}» while the raw goes straight on with «{ws[dropped[0]]['w']}» (cut)"
        d = " ".join(ws[i]["w"] for i in dropped[:DROP_SHOW]) + (" …" if len(dropped) > DROP_SHOW else "") if same else "(a separately filmed part begins here)"
        out.append({"j": k, "left": txt(left), "right": txt(right), "dropped": d, "flag": flag, "card": (cards or {}).get(k, ""), "clip": a["clip"], "same": same,
                    "t0": a["end"], "t1": b["start"], "demo_left": demo_of(a, demos, W), "demo_right": demo_of(b, demos, W)})
    return out


_FINE = {}               # join-text hash -> True: BOTH judges read exactly this join (words each side + what was dropped + the timing note) and found it fine (E98b)


def _key(x):
    return hashlib.sha1("\x1f".join([x["left"], x["right"], x["dropped"], x["flag"]] + ([x["card"]] if x.get("card") else [])
                                     + ([f"demo:{x.get('demo_left', '')}|{x.get('demo_right', '')}"] if x.get("demo_left") or x.get("demo_right") else [])).encode()).hexdigest()[:20]


def judge(js, log, only=None):
    """-> {j: [why, ...]} from both judges (parallel); the timing check's flag is shown to them as a note.
    A join both judges already found fine, word for word (same words each side, same dropped speech), is not read again: the final pass over the finished cut re-read
    all 42 joins of a run whose first pass had judged 40 of them unchanged (creating-ai-avatars-images). A repair that touches a neighbour changes the join's words, so its key."""
    pick = [x for x in js if (only is None or x["j"] in only) and _key(x) not in _FINE]
    if not pick:
        return {}, 0.0
    rows = "\n\n".join(join_row(x) for x in pick)
    res, cost, errs = {}, [0.0], []

    def one(name, model):
        try:
            obj, c = claude_json(JUDGE_PROMPT.format(rows=rows), model=model, budget=2.0)
            cost[0] += c
            for b in obj.get("bad") or []:
                if isinstance(b, dict) and str(b.get("j", "")).isdigit():
                    res.setdefault(int(b["j"]), []).append(f"judge {name}: {str(b.get('why', ''))[:160]}")
        except Exception as e:
            errs.append(f"judge {name} ({model}) failed: {str(e)[:120]}")
    th = [threading.Thread(target=one, args=jm) for jm in JUDGES]
    [t.start() for t in th]; [t.join() for t in th]
    for e in errs:
        log("joints: " + e)
    if len(errs) == len(JUDGES):
        raise RuntimeError("both join judges failed: " + " | ".join(errs))
    if not errs:                                       # only a pass BOTH judges completed counts as «fine»
        for x in pick:
            if x["j"] not in res:
                _FINE[_key(x)] = True
    # the timing check (the 14:06 shape) is a NOTE the judges read, never a vote: alone it flagged a fine join (a cut stutter: «application, ‖ the standardized
    # way…»), and on the 14:06 join both judges said broken by themselves (2026-10-23 test)
    return res, cost[0]


def repair_rows(W, segs, js, bad, banned):
    rows, idx = [], {}
    for x in js:
        if x["j"] not in bad or not x["same"]:
            continue
        ws = W[x["clip"]]
        keep = set(i for sg in segs if sg["clip"] == x["clip"] for i in kept(W, sg))
        hand = set(i for sg in segs if sg["clip"] == x["clip"] and session_kept(sg) for i in kept(W, sg))
        lo = next((i for i, w in enumerate(ws) if w["start"] >= x["t0"] - WINDOW_S), 0)
        hi = max([i for i, w in enumerate(ws) if w["start"] <= x["t1"] + WINDOW_S] or [lo])
        parts, in_k, in_b, in_h = [], False, False, False
        for i in range(lo, hi + 1):
            b, k, h = i in banned[x["clip"]], i in keep, i in hand
            if in_h and not h: parts.append("⟩"); in_h = False
            if in_k and not k: parts.append("⟧"); in_k = False
            if in_b and not b: parts.append("⟫"); in_b = False
            if b and not in_b: parts.append("⟪CUT-CUT TAKE"); in_b = True
            if k and not in_k: parts.append("⟦"); in_k = True
            if h and not in_h: parts.append("⟨HAND-KEPT"); in_h = True
            parts.append(f"{i}:{ws[i]['w']}")
        parts += (["⟩"] if in_h else []) + (["⟧"] if in_k else []) + (["⟫"] if in_b else [])
        rows.append(f"JOIN {x['j']} (why it is broken: {' / '.join(bad[x['j']])}):\n" + " ".join(parts))
        idx[x["j"]] = (x["clip"], lo, hi)
    return "\n\n".join(rows), idx


def _runs(ids):
    """[3, 4, 7] -> [[3, 4], [7]]"""
    out = []
    for i in ids:
        if out and i == out[-1][-1] + 1:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def apply_fixes(W, cd, fixes, idx, banned, log, lock=False):
    segs, changed = cd["segments"], []
    for f in fixes:
        try:
            j = int(f.get("j"))
        except Exception:
            continue
        if j not in idx:
            continue
        clip, lo, hi = idx[j]
        ws = W[clip]
        for a, b in f.get("drop") or []:
            a, b = max(int(a), lo), min(int(b), hi)
            if a > b:
                continue
            t0, t1 = ws[a]["start"] - 0.02, wend(ws[b]) + 0.02
            new, held, cut = [], False, False
            for sg in segs:
                if sg["clip"] != clip or sg["end"] <= t0 or sg["start"] >= t1:
                    new.append(sg); continue
                if session_kept(sg):                   # a person's segment is never trimmed: the repair's other moves, or the join's other side, must do it
                    new.append(sg); held = True; continue
                cut = True
                for s_, e_ in ((sg["start"], t0), (t1, sg["end"])):
                    if e_ - s_ > 0.15 and any(s_ <= mid(w) <= e_ for w in ws):
                        g = {k: v for k, v in sg.items() if k not in ("edges_done", "edges_msgs", "lock_end", "tight_end", "tight_start", "act_end")}
                        g.update(start=round(s_, 3), end=round(e_, 3), joints="trimmed")
                        g["transcript"] = " ".join(w["w"] for w in ws if s_ <= mid(w) <= e_)
                        new.append(g)
            segs[:] = new
            if held:
                log(f"joints: join {j}: the repair asked to drop words of a hand-kept segment: those stay")
            if cut:
                changed.append(f"join {j}: dropped «{' '.join(w['w'] for w in ws[a:b + 1])[:90]}»")
        for a, b in f.get("keep") or []:
            a, b = max(int(a), lo), min(int(b), hi)
            hand = [sg for sg in segs if sg["clip"] == clip and session_kept(sg)]
            inside = {i for i in range(len(ws)) if any(sg["start"] <= mid(ws[i]) <= sg["end"] for sg in hand)}
            ids = [i for i in range(a, b + 1) if i not in banned[clip] and i not in inside]
            if not ids:
                continue
            if any(i in banned[clip] for i in range(a, b + 1)):
                log(f"joints: join {j}: the repair asked to keep words of an abandoned take: those stay out")
            for run in [list(g) for g in _runs(ids)]:
                t0, t1 = ws[run[0]]["start"] - 0.05, wend(ws[run[-1]]) + 0.05
                before = [sg for sg in segs if sg["clip"] == clip and sg["end"] <= mid(ws[run[0]])]
                after = [sg for sg in segs if sg["clip"] == clip and sg["start"] >= mid(ws[run[-1]])]
                prv, nxt = (max(before, key=lambda q: q["end"]) if before else None), (min(after, key=lambda q: q["start"]) if after else None)
                if (prv and nxt and session_kept(prv) and session_kept(nxt)) or run[0] - 1 in inside or run[-1] + 1 in inside:
                    log(f"joints: join {j}: the repair asked to bring back words beside a hand-kept segment: a person's cut stays")           # E92: never behind a hand cut, never a hand edge moved
                    continue
                pos = max([n for n, sg in enumerate(segs) if sg["clip"] == clip and sg["start"] < t0] or [-1]) + 1
                segs.insert(pos, {"clip": clip, "start": round(t0, 3), "end": round(t1, 3), "beat": True, "joints": "restored",
                                  "transcript": " ".join(ws[i]["w"] for i in run)})
                cd["forbid"] = [fb for fb in cd.get("forbid", []) if not (fb[0] == clip and fb[1] < t1 and fb[2] > t0)]
                changed.append(f"join {j}: brought back «{' '.join(ws[i]['w'] for i in run)[:90]}»")
    merged = []                                        # overlapping / touching segments of one clip become one (never two copies of a word)
    def said(q):
        return " ".join(w["w"] for w in W[q["clip"]] if q["start"] <= mid(w) <= q["end"])
    for sg in segs:
        if merged and merged[-1]["clip"] == sg["clip"] and sg["start"] <= merged[-1]["end"] + 0.02 and sg["end"] >= merged[-1]["start"]:
            p = merged[-1]
            if session_kept(p) and session_kept(sg):
                merged.append(sg); continue
            if session_kept(p) or session_kept(sg):    # a hand-kept edge never moves: the other segment gives way, around it when it reaches past it
                hand_, plain = (p, sg) if session_kept(p) else (sg, p)
                pieces = [dict(plain, end=hand_["start"]), hand_, dict(plain, start=hand_["end"])]
                merged.pop()
                for q in pieces:
                    if q is hand_ or q["end"] - q["start"] >= 0.15:
                        if q is not hand_:
                            q["transcript"] = said(q)
                        merged.append(q)
                continue
            p["end"] = round(max(p["end"], sg["end"]), 3); p["start"] = round(min(p["start"], sg["start"]), 3)
            p["transcript"] = said(p)
            for k in ("edges_done", "edges_msgs", "lock_end", "tight_end", "act_end"):
                p.pop(k, None)
            continue
        merged.append(sg)
    segs[:] = merged
    if lock:                                           # the second repair of a join the edge polish broke again: the polish leaves these segments as they are
        for sg in segs:
            if sg.get("joints"):
                sg["edges_done"] = [round(float(sg["start"]), 3), round(float(sg["end"]), 3)]
    return changed


def check(J, log=print, apply=True, lock=False):
    J = Path(J)
    W, cd = load(J)
    T = _takes()
    for sg in cd["segments"]:                          # a gate pass starts clean: a «joints» mark is this pass's own
        sg.pop("joints", None)
    banned = {}
    for clip, ws in W.items():
        sp = T.abandoned_spans(ws)
        banned[clip] = {i for i, w in enumerate(ws) if any(a <= mid(w) <= b for a, b in sp)}
    for clip, idx in restart_words(W).items():
        banned.setdefault(clip, set()).update(idx)
    restarts = restart_cuts(W)
    report = {"rounds": [], "changes": [], "unresolved": [], "cost": 0.0}
    fine_p = J / "review/join-fine.json"
    try:
        _FINE.update({k: True for k in json.loads(fine_p.read_text())})
    except Exception:
        pass
    js = joins(W, cd["segments"], skip=restarts, cards=card_titles(J), demos=demo_spans(J))
    bad, c = judge(js, log)
    report["cost"] += c
    log(f"joints: {len(js)} joins with speech cut out, {len(bad)} judged broken")
    for rnd in range(1, ROUNDS + 1):
        report["rounds"].append({"round": rnd, "bad": {str(k): v for k, v in bad.items()}})
        if not bad or not apply:
            break
        rows, idx = repair_rows(W, cd["segments"], js, bad, banned)
        if not idx:
            break
        obj, c = claude_json(REPAIR_PROMPT.format(rows=rows), model="opus", budget=2.0)
        report["cost"] += c
        changed = apply_fixes(W, cd, obj.get("fixes") or [], idx, banned, log, lock=lock)
        if not changed:
            log("joints: the repair proposed no change"); break
        for x in changed:
            log("joints: " + x)
        report["changes"] += changed
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
        try:
            _load_edges().reindex_cards(J, cd["segments"])
        except Exception as e:
            log(f"joints: chapter cards not re-indexed ({str(e)[:80]})")
        js = joins(W, cd["segments"], skip=restarts, cards=card_titles(J), demos=demo_spans(J))
        bad, c = judge(js, log)                       # both judges read EVERY join again: a repair can break a neighbour
        report["cost"] += c
        log(f"joints: round {rnd}: {len(bad)} still broken")
    for k, v in (bad or {}).items():
        x = next((y for y in js if y["j"] == k), None)
        row = {"j": k, "why": v, "heard": f"…{x['left'][-90:]} ‖ {x['right'][:90]}…" if x else ""}
        hand_both = 0 < k < len(cd["segments"]) and session_kept(cd["segments"][k - 1]) and session_kept(cd["segments"][k])
        report.setdefault("hand_joins", []).append(row) if hand_both else report["unresolved"].append(row)     # both sides are a person's decision: nothing here may change them, so it is their warning, not a stop
    report["cost"] = round(report["cost"], 2)
    (J / "review").mkdir(exist_ok=True)
    try:
        fine_p.write_text(json.dumps(sorted(_FINE)))
    except Exception:
        pass
    json.dump(report, open(J / "review/joints.json", "w"), indent=1, ensure_ascii=False)
    return report


def _load_edges():
    import importlib.util
    sp = importlib.util.spec_from_file_location("skool_edges", str(Path(__file__).resolve().parent / "skool-edges.py"))
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--check", action="store_true", help="judge only, change nothing")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    r = check(J.resolve(), apply=not a.check)
    print(json.dumps({k: r[k] for k in ("changes", "unresolved", "cost")}, indent=1, ensure_ascii=False))
    sys.exit(2 if r["unresolved"] else 0)


if __name__ == "__main__":
    main()
