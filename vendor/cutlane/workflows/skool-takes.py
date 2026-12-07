#!/usr/bin/env python3
"""skool-takes.py — abandoned takes never reach the video, and the kept speech is READ end to end before it is built.

    uv run workflows/skool-takes.py <job> [--apply] [--no-llm]

WHY (her 2026-10-16, «the 3 videos were linked bad, at 22 s we say "next .."»): she says «cut, cut» when she fluffs a take and restarts. The editorial
call kept sentences from takes she had ABANDONED («Next, we are going to use the webhook…», «Next, after we created the account…» twice), so the plan of
the lesson came out as fragments from three different attempts, and the three parts did not join. Two layers, both cheap:

 1. DETERMINISTIC: every spoken «cut cut» marks the take before it as abandoned. The take starts where she last began the SAME line she restarts with
    after the marker («Here are the steps» ... cut cut ... «Here are the steps»); without a repeated opening, the speech right before the marker (pauses
    <= 10 s, at most 25 s). Those words are removed from every kept segment (a segment is split around them; «keep»: true segments are hand decisions and
    are never touched). A tutorial's long continuous speech is never swallowed: the span is bounded by the restart line, never by pauses alone.
 2. READ-THROUGH: ONE stripped Claude call reads the whole kept speech, part by part, as the viewer will hear it and lists what breaks the line: a
    sentence said twice, a fragment, a sentence that needs something that is not there («Next…» with nothing before it), a part that does not join the
    one before. They are REPORT WARNINGS (never silently edited): the run's report names the segment and the issue.
Output: review/takes-check.{json,md}; backup transcript/cuts.pre-takes.json when it changes anything.
"""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))
from skool_common import is_trial_reminder, session_kept  # noqa: E402
import playback as PB  # noqa: E402
MAX_PAUSE = 10.0
TAKE_GAP = 1.5          # a pause this long after a sentence end = where she began the take she abandons with «cut cut» (inside a take her pauses are < 0.8 s)
TAKE_MAX = 60.0         # an abandoned take reaches back at most this far (was a fixed 25 s: too short for a 36 s take, 2026-10-23)
NOT_AN_IDEA = re.compile(r"\bcut (this|that|it)\b|\bnotes? to (the )?editor\b", re.I)
TAKE_WINDOW = 150.0     # s: two left-out lines that open alike further apart than this are two lines, not two takes
IDEA_MIN = 0.6          # a left-out line is a lost idea when no kept sentence says this share of its content words (Grok Bot, 2026-10-31: «going after shopping and payments», said once, was gone and every gate passed)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", str(w).lower())


def abandoned_spans(words):
    """[(t0, t1)] per clip: the take before each spoken «cut cut»"""
    spans = []
    ws = []
    for w in words:                                    # the marker written as ONE word («cut-cut.», 2026-10-23 n8n functions 1:50) is the two words «cut» «cut»
        if norm(w["w"]) == "cutcut":
            mid = (w["start"] + w["end"]) / 2
            ws += [dict(w, w="cut", end=mid), dict(w, w="cut.", start=mid)]
        elif norm(w["w"]):
            ws.append(w)
    toks = [norm(w["w"]) for w in ws]
    marks = [i for i in range(len(ws) - 1) if toks[i] == "cut" and toks[i + 1] == "cut"]
    notes_end = [i + 2 for i in range(len(ws) - 2) if toks[i] == "end" and toks[i + 1] == "of" and toks[i + 2] in ("notes", "note")]
    stops = sorted(set([m + 2 for m in marks] + notes_end))
    for m in marks:
        lo = max([x for x in stops if x <= m] or [0])
        after = [t for t in toks[m + 2:m + 8] if t not in ("oh", "uh", "um", "okay", "ok", "so", "and")][:3]       # the line she restarts with
        j = None
        if len(after) == 3:
            for i in range(m - 1, lo - 1, -1):                                                              # the NEAREST earlier time she started the same line
                if toks[i:i + 3] == after and ws[m]["start"] - ws[i]["start"] <= 150:
                    j = i; break
        if j is None and after:                                                                               # 2026-10-17 («you cut the intro when I say here's the plan»): «Here is the plan» … cut cut … «Here ARE the STEPS» is the same
            head = [t for t in toks[m + 2:m + 10] if t not in ("oh", "uh", "um", "okay", "ok", "so", "and")][:4]   # take: a SENTENCE START with the same first word and >= 2 of the first 4 words shared
            for i in range(m - 1, lo - 1, -1):
                if ws[m]["start"] - ws[i]["start"] > 150:
                    break
                starts_sentence = i == 0 or str(ws[i - 1]["w"]).rstrip().endswith((".", "?", "!"))
                if starts_sentence and toks[i] == head[0] and len(set(toks[i:i + 4]) & set(head)) >= 2:
                    j = i; break
        if j is None:                                                                                         # no repeated opening (she REWORDS the restart): the take is the CONTINUOUS speech before the marker
            # 2026-10-23 n8n functions 14:06: «And that covers the most used ones … I would recommend to start | building the workflow … ask the AI. cut cut
            # Now those are the most popular ones …» — the old walk stopped at a fixed 25 s, half way into a 36 s take, and the video kept «…I would recommend
            # to start» glued to the end of the NEXT take. A take is speech without a real pause: walk back until the first pause >= TAKE_GAP after a
            # sentence end (her 5 s breath before the take), at most TAKE_MAX s; the gap right before the marker may be long (she thinks up to 15 s)
            j = m
            while j - 1 >= lo and ws[m]["start"] - ws[j - 1]["start"] <= TAKE_MAX:
                gap = ws[j]["start"] - ws[j - 1]["end"]
                if j == m:
                    if gap > 15.0:
                        break
                elif gap >= TAKE_GAP and str(ws[j - 1]["w"]).rstrip().endswith((".", "?", "!")) or gap > MAX_PAUSE:
                    break
                j -= 1
        spans.append((round(ws[j]["start"] - 0.02, 3), round(ws[m + 1]["end"] + 0.05, 3)))
    # a SINGLE spoken «cut» after a stumble inside a sentence («...the best, cut, the better the result», 10:13 of the Prompting lesson): the fragment since the last pause goes with it
    pair = set(marks) | {m + 1 for m in marks}
    for i in range(len(ws) - 1):
        if toks[i] != "cut" or i in pair or toks[i + 1] in ("it", "them", "off", "out", "down", "the", "this", "that", "one", "and", "a", "your", "my"):
            continue
        if ws[i + 1]["start"] - ws[i]["end"] < 0.5 and not str(ws[i]["w"]).rstrip().endswith((",", ".", "!")):
            continue
        j = i
        while j - 1 >= 0 and ws[j]["start"] - ws[j - 1]["end"] < 0.3 and i - j < 8:
            j -= 1
        spans.append((round(ws[j]["start"] - 0.02, 3), round(ws[i]["end"] + 0.05, 3)))
    return spans


READ_PROMPT = """You are the final editor reading a finished online-course lesson as the VIEWER will hear it: the kept speech, in order, one numbered line per segment.
Lines starting with === mark where a new part (a separately filmed recording) begins. The lesson must read as ONE coherent speech from the first word to the last.
List ONLY real problems, each with the segment number(s):
 - "duplicate": the same sentence / point said twice;
 - "fragment": a line that is not a whole thought and adds nothing (a stray few words);
 - "dangling": a line that needs something that is not there ("Next, ..." with no previous step, "as I said" with nothing said);
 - "order": a line that comes at the wrong moment;
 - "joint": a part boundary where the speech does not continue (an announced step that never comes, a repeated greeting, a recap that contradicts what follows).
NOT problems (a tutorial is like this, never flag them): a reference to another lesson or to the document / resource under the video; reading aloud
what is on screen or what the AI answered (even when it sounds odd); a part's FILE NAME (it says nothing about content); the plan announced in the intro
and then each step opened with «First step…» / «Step two…» (that is the structure); a short line said while she clicks («Let's search for webhook»,
«Select your account»); a step-complete line that closes a step («Step two is complete…»); a recap at the end that repeats the steps (it is meant to).
Do not comment on style. Answer ONE JSON object: {{"problems": [{{"segs": [n], "kind": "...", "what": "<twelve words>"}}]}}, an empty list when the line is clean.

THE KEPT SPEECH:
{body}"""


REPAIR_PROMPT = """You are the senior editor of an online-course lesson filmed in {nparts} part(s). Below is the KEPT speech as the viewer will hear it (one numbered
line per segment, === marks where a separately filmed part begins), the problems a first reader found, the creator's own spoken notes to the editor, and
the sentences that were LEFT OUT (each with an id D<n>, in recording order, placed between the kept lines they sit between).

Make the lesson ONE coherent speech from its first word to its last, as a real editor would:
 - drop a fragment, a stray label, a sentence said twice (keep the clearer one), a line that refers to something the viewer never saw or heard;
 - when a kept line NEEDS its setup («3rd attempt, it worked», «Next…» with no step before it, a part that starts mid-thought), RESTORE the left-out
   sentence(s) that give it, or drop the line when no left-out sentence can;
 - every step of the demo she actually performs stays; the opening (what we build and the plan of steps) and the closing stay whole;
 - follow her notes to the editor (e.g. «keep all the attempts, show the real stuff» = restore the attempts, do not hide them);
 - a line tagged [FACE] is said with her face FULL SCREEN, untagged lines over the screen recording (her bubble in the corner). She films the intro's plan
   («here's what we will cover», «here are the steps») and the outro's recap («to sum up, we covered») on FACE: when the plan or the recap is in the
   speech or the left-out list both on FACE and over the screen, the FACE version is the one that stays (restore it if it was left out) and the screen
   version is dropped; a FACE plan or recap is never dropped for a screen one;
 - a problem marked «lost idea» is a left-out sentence no kept line says: restore it, unless it is fluff, off-topic, or a take of a line that is kept in other words;
 - change as little as possible; never invent text; abandoned takes are already removed and are NOT in the left-out list;
 - NEVER drop: a step of the demo (signing up, creating an account, a click that does something), the line that hands one part over to the next («Now we
   are going to open n8n and …»), an instruction to the viewer, the plan, the closing; a line that is only clumsy stays; and whatever her notes to the
   editor ask to keep (when she says «keep all the attempts», every line about an attempt, a retry, what failed or what finally worked stays).
NOT problems (a tutorial is like this, never flag them): a reference to another lesson or to the document / resource under the video; reading aloud
what is on screen or what the AI answered (even when it sounds odd); a part's FILE NAME (it says nothing about content); the plan announced in the intro
and then each step opened with «First step…» / «Step two…» (that is the structure); a short line said while she clicks («Let's search for webhook»,
«Select your account»); a step-complete line that closes a step («Step two is complete…»); a recap at the end that repeats the steps (it is meant to).

Answer ONE JSON object: {{"drop": [segment numbers], "restore": ["D<n>", ...], "why": "<one sentence per change, joined by ; >"}}

HER NOTES TO THE EDITOR:
{notes}

PROBLEMS FOUND:
{problems}

THE KEPT SPEECH (with the left-out sentences between them):
{body}"""


def sentences_of(words):
    out, cur = [], []
    for w in words:
        if not norm(w["w"]):
            continue
        cur.append(w)
        if str(w["w"]).rstrip().endswith((".", "?", "!")):
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


def tidy(segs, order):
    """after a drop / restore: each part's segments in TIME order (parts in their own order; a lesson never plays a part's lines out of order), and two
    segments of one part that touch or overlap become ONE (a restored sentence padded 0.12 s each side overlapped its neighbour: 2026-10-17 the splice
    aborted on «seg27 ends 408.64 but seg28 starts 405.48»)"""
    pos = {c: i for i, c in enumerate(order)}
    segs = sorted(segs, key=lambda q: (pos.get(q["clip"], 99), float(q["start"])))
    out = []
    for q in segs:
        if out and out[-1]["clip"] == q["clip"] and float(q["start"]) <= float(out[-1]["end"]) + 0.02:
            p_ = out[-1]
            if float(q["end"]) > float(p_["end"]):
                p_["end"] = q["end"]; p_["transcript"] = (p_.get("transcript", "") + " " + q.get("transcript", "")).strip()
                p_["sid"] = list(dict.fromkeys((p_.get("sid") or []) + (q.get("sid") or [])))
                hand = session_kept(p_) or session_kept(q)
                for k in ("keep", "keep_by", "restored", "title"):
                    if q.get(k):
                        p_[k] = q[k]
                if hand:                              # a person's keep merged with the agent's stays a person's
                    p_.pop("keep_by", None)
            continue
        out.append(dict(q))
    return out


def read_notes(J):
    try:
        return json.load(open(Path(J) / "review/editor-notes.json")).get("notes", [])
    except Exception:
        return []


def left_out(wj, segs, spans, notes):
    """{D<n>: {clip, start, end, text}}: every sentence of the raw the cut does not hold; never inside a take she abandoned with «cut cut» or a note to the editor"""
    note_spans = [(n.get("clip", ""), float(n["t0"]), float(n["t1"])) for n in notes]
    def blocked(clip, a, b):
        if any(not (b <= x or a >= y) for x, y in spans.get(clip, [])):
            return True
        return any(Path(c).name == Path(clip).name and not (b <= x or a >= y) for c, x, y in note_spans)
    cands, Dn = {}, 0
    kept_by_clip = {c["clip"]: [s_ for s_ in segs if s_["clip"] == c["clip"]] for c in wj["clips"]}
    def kept_frac(clip, a, b):
        return sum(max(0.0, min(b, float(q["end"])) - max(a, float(q["start"]))) for q in kept_by_clip.get(clip, [])) / max(0.01, b - a)
    for c in wj["clips"]:
        for sent in sentences_of(c["words"]):
            a, b = float(sent[0]["start"]), float(sent[-1]["end"])
            if not (0.5 <= b - a <= 25.0) or kept_frac(c["clip"], a, b) >= 0.5 or blocked(c["clip"], a, b):
                continue
            Dn += 1
            cands[f"D{Dn}"] = {"clip": c["clip"], "start": a, "end": b, "text": " ".join(str(w["w"]) for w in sent)}
    return cands


def _cut():
    import importlib.util
    sp = importlib.util.spec_from_file_location("skool_cut_t", str(ROOT / "workflows/skool-cut.py"))
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    return m


def lost_ideas(cands, segs, wj):
    """[D<n>]: left-out sentences no kept sentence says (under IDEA_MIN of their content words, 3 content words at least). Never one whose first 3 words open a later kept line or a later
    listable left-out line within TAKE_WINDOW: that is an earlier take, with another ending (E106: «Each one will be… ‖ Each one will have its own move»), so only the last take is listed; the recogniser may put noise in
    front («mm mm So today I», «thank you Now let's move»), so the 3 words are looked for at the first three places. Never a line she trails off on («…share it with the...»), her order to the
    editor («Please cut this part.»), or a free-trial reminder (E66: the edge stage would cut it back out and leave a scrap)"""
    stop = _cut().NOT_CONTENT
    def tokens(text):
        return [t for t in (norm(x) for x in str(text).split()) if t]
    def content(text):
        return {t for t in tokens(text) if t not in stop and len(t) > 1}
    order = {c["clip"]: i for i, c in enumerate(wj["clips"])}
    kept = []
    for c in wj["clips"]:
        ws = [w for w in c["words"] if any(float(q["start"]) <= (float(w["start"]) + float(w["end"])) / 2 <= float(q["end"]) for q in segs if q["clip"] == c["clip"])]
        for sent in sentences_of(ws):
            kept.append(((order[c["clip"]], float(sent[0]["start"])), [t for t in (norm(w["w"]) for w in sent) if t]))
    said = {}
    for d, v in cands.items():
        c = content(v["text"]); text = v["text"].rstrip()
        if len(c) >= 3 and not text.endswith(("...", "…", "-", "—")) and not NOT_AN_IDEA.search(text) and not is_trial_reminder(text) \
                and max((len(c & set(k)) / len(c) for _, k in kept), default=0.0) < IDEA_MIN:
            said[d] = v
    out = []
    for d, v in said.items():
        tok = tokens(v["text"]); at_d = (order.get(v["clip"], 99), v["start"])
        heads = [tok[n:n + 3] for n in range(3) if len(tok) >= n + 3]
        if any(k[:3] in heads and at > at_d for at, k in kept):
            continue
        if any(u is not v and u["clip"] == v["clip"] and 0 < u["start"] - v["start"] <= TAKE_WINDOW and tokens(u["text"])[:3] in heads for u in said.values()):
            continue
        out.append(d)
    return out


def lost_report(J, log=print):
    """a hand-built EDL gets the report only: nothing is restored behind her back (E92), she or the session reads the list"""
    J = Path(J)
    segs = json.load(open(J / "transcript/cuts.json"))["segments"]
    wj = json.load(open(J / "transcript/words.json"))
    spans = {c["clip"]: abandoned_spans(c["words"]) for c in wj["clips"]}
    cands = left_out(wj, segs, spans, read_notes(J))
    lost = [cands[d]["text"] for d in lost_ideas(cands, segs, wj)]
    (J / "review").mkdir(exist_ok=True)
    (J / "review/lost-ideas.json").write_text(json.dumps(lost, indent=1, ensure_ascii=False))
    log(f"lost ideas: {len(lost)} left-out line(s) no kept sentence says")
    return lost


def remember_restored(J, restored, order):
    """a lost idea survives a re-run from the editor's cut: the line also goes into review/cuts.authored.json"""
    au = Path(J) / "review/cuts.authored.json"
    if not restored or not au.exists():
        return
    cd = json.load(open(au))
    cd["segments"] = tidy(cd["segments"] + [dict(q) for q in restored], order)
    json.dump(cd, open(au, "w"), indent=1)


SIGNPOST_RE = re.compile(r"^\W*(step\s*(\d+|one|two|three|four|five)\b|(first|second|third|next|final|last)\s+step\b|step\s*\w+\s+is\s+(now\s+)?complete)", re.I)


def put_back(new, r):
    """the left-out sentence r goes into the list new, after the last kept line of its clip that ends before it"""
    seg = {"clip": r["clip"], "start": round(r["start"] - 0.12, 3), "end": round(r["end"] + 0.12, 3), "transcript": r["text"], "beat": True, "sid": [], "restored": True}
    after = [i for i, q in enumerate(new) if q["clip"] == r["clip"] and float(q["end"]) <= r["start"] + 0.05]
    before_any = [i for i, q in enumerate(new) if q["clip"] == r["clip"]]
    new.insert((after[-1] + 1) if after else (before_any[0] if before_any else len(new)), seg)
    return seg


IDEA_PROMPT = """You check one thing in a lesson's cut: did a real point get lost? Below is the KEPT speech, numbered, then lines she filmed that are LEFT OUT, each with the kept line it follows.

For EVERY left-out line give one verdict:
 - "new": it gives the viewer a fact, a step, a rule, a limit or a warning the kept speech does not give. The lesson says less without it. What a tool cannot do, a safety limit, a price, a number or a name she lists is never fluff.
 - "same": a kept line already gives this same information, in other words. Name that line's number in "kept". Sharing a topic or a few words is not enough: the viewer must learn the same thing from it.
 - "fluff": no information: a filler, a hype remark, a stumble, a fragment that says nothing alone, or the tail of a sentence she began just before it and never finished (each line shows what she said right before it).

Judge the information, not the wording. When you are unsure, say "new".

KEPT:
{kept}

LEFT OUT:
{left}

Answer ONE JSON object: {{"lines": {{"D<n>": {{"v": "new" | "same" | "fluff", "kept": <kept line number or null>, "why": "<a few words>"}}, ...}}}}"""


def stays_out(a, b):
    """her 2026-10-31 («Yes, tighten it», the Grok Bot replay left out «So it cannot do any purchase without your final approval»): a lost idea comes back when a judge says «new», or declines it as «same» with
    no kept line to show: a doubled line still meets the read-back, the join judges and the re-hearing, a lost line meets nothing. A line a judge did not answer is no vote"""
    def back(x):
        return x.get("v") == "new" or (x.get("v") == "same" and not str(x.get("kept")).lstrip("-").isdigit())
    return not (back(a) or back(b))


def restore_ideas(J, segs, wj, spans, log=print):
    """after the repair, two judges on different models give every lost idea a verdict, so no line is declined in silence. Never behind a hand-built cut (the caller checks), and never after her closing:
    a line with nothing kept after it stays listed. -> (segments, report); a judge that fails restores nothing: the lines stay listed"""
    from skool_common import claude_json
    notes = read_notes(J)
    order = [c["clip"] for c in wj["clips"]]
    cands = left_out(wj, segs, spans, notes)
    lost = lost_ideas(cands, segs, wj)
    if not lost:
        return segs, None
    def at(clip, t): return (order.index(clip) if clip in order else 99, float(t))
    end = max(at(q["clip"], q["end"]) for q in segs)
    kept = "\n".join(f"{i}: {q.get('transcript', '')}" for i, q in enumerate(segs))
    def follows(v):
        n = [i for i, q in enumerate(segs) if at(q["clip"], q["end"]) <= at(v["clip"], v["start"])]
        return n[-1] if n else "start"
    def just_before(v):
        return " ".join(str(w["w"]) for w in next((c["words"] for c in wj["clips"] if c["clip"] == v["clip"]), []) if w.get("end") is not None and float(w["end"]) <= v["start"] + 0.02)[-70:]
    left = "\n".join(f"{d} (after kept line {follows(cands[d])}; right before it she said «…{just_before(cands[d])}»): {cands[d]['text']}" for d in lost)
    prompt = IDEA_PROMPT.format(kept=kept[:70000], left=left)
    votes, cost = [], 0.0
    for name, model in (("a", "opus"), ("b", "sonnet")):
        obj, c_ = claude_json(prompt, model=model, budget=1.0, log=Path(J) / f"review/claude-ideas-{name}.txt")
        got = obj.get("lines") if isinstance(obj, dict) and isinstance(obj.get("lines"), dict) else {}
        votes.append({d: x for d, x in got.items() if d in lost and isinstance(x, dict)}); cost += c_
    if not all(votes):
        raise ValueError("a judge gave no verdicts")
    new, back, stay = list(segs), [], []
    for d in lost:
        v = cands[d]; a_, b_ = votes[0].get(d, {}), votes[1].get(d, {})
        if at(v["clip"], v["start"]) > end:
            real = "new" in (a_.get("v"), b_.get("v"))
            stay.append({"text": v["text"], "why": "real content, but after her closing: no place for it" if real else "after her closing"})
        elif stays_out(a_, b_):
            stay.append({"text": v["text"], "why": f"{a_.get('v')} / {b_.get('v')}: {str(a_.get('why') or b_.get('why'))[:60]}"})
        else:
            back.append(put_back(new, v))
    if back:
        new = tidy(new, order)
        remember_restored(J, [dict(q) for q in back], order)
    log(f"lost ideas: two judges read {len(lost)}: {len(back)} restored, {len(stay)} stay out")
    return new, {"restored": [q["transcript"][:90] for q in back], "stay_out": stay, "cost_usd": round(cost, 3)}


def restore_playback(J, segs, wj, spans, log=print):
    """C2 PLAYBACK, the completeness half (deterministic, $0): every demo sample she plays (transcript/samples.json,
    >= PB.SAMPLE_MIN s) stays in the cut WHOLE (>= PB.KEPT_WHOLE of it) and in order. A sample the cut left out or cut short is
    PUT BACK whole, unless (a) it sits in a take she abandoned with «cut cut», or (b) it is a MIS-PLAY (`playback.mistakes`: her
    words right before it name another sample's voice, and that voice plays next: elevenlabs-voices-body «choose Anchor», The
    Commentator plays, «I'm going choose anchor», The Anchor plays). Every stay-out is a WARN in the report, never a log line only.
    Two narrators reading one script with no voice name said between them are a comparison: both stay.
    -> (segments, {"restored": [...], "stay_out": [...]})"""
    rep_ = {"restored": [], "stay_out": []}
    if not PB.samples(J):
        return segs, rep_
    order = [c["clip"] for c in wj["clips"]]
    problems, stay = PB.coverage(J, segs, wj, spans)
    rep_["stay_out"] = [{"text": s_["text"][:90], "why": s_["why"], "raw": [round(s_["start"], 2), round(s_["end"], 2)]} for s_ in stay]
    skip = {(s_["clip"], s_["start"]) for s_ in stay}
    new = [dict(q) for q in segs]                    # review r6 (A): never edit the caller's entries (skool-fast re-indexes cards off the old list)
    for s_ in PB.samples(J):
        if (s_["clip"], s_["start"]) in skip:
            continue
        ks = [q for q in new if Path(q.get("clip") or "").name == s_["clip"]]
        frac = sum(PB.overlap(s_["start"], s_["end"], float(q["start"]), float(q["end"])) for q in ks) / max(0.01, s_["end"] - s_["start"])
        if frac >= PB.KEPT_WHOLE:
            continue
        clip = next((c for c in order if Path(c).name == s_["clip"]), s_["clip"])
        hit = [i for i, q in enumerate(new) if Path(q.get("clip") or "").name == s_["clip"]
               and PB.overlap(s_["start"] - 0.12, s_["end"] + 0.12, float(q["start"]), float(q["end"])) > 0]
        if hit and any(Path(new[k].get("clip") or "").name != s_["clip"] for k in range(hit[0], hit[-1])):
            # review r5 (B): the sample spans ANOTHER clip's insert (a refilm, a b-roll): any put-back would play seconds twice or reorder
            # the cut, so the EDL is left as it is and coverage blocks the run («only N% in the cut») for a person to decide
            rep_.setdefault("blocked", []).append(s_["text"][:90])
            log(f"BLOCKER playback: «{s_['text'][:60]}» raw {s_['start']:.2f}-{s_['end']:.2f} spans another clip's insert: not put back")
            continue
        if hit and (hit != list(range(hit[0], hit[-1] + 1))
                    or [float(new[i]["start"]) for i in hit] != sorted(float(new[i]["start"]) for i in hit)):
            # review r6 (B): the overlapped pieces are not one run in raw order (a hook lifted from inside the sample to the front):
            # folding would move speech or drop it, so the EDL is left as it is and coverage blocks the run for a person
            rep_.setdefault("blocked", []).append(s_["text"][:90])
            log(f"BLOCKER playback: «{s_['text'][:60]}» raw {s_['start']:.2f}-{s_['end']:.2f} overlaps pieces that play out of raw order: not put back")
            continue
        if hit:
            i0 = hit[0]; q = new[i0]                  # review r5 (A): grow the FIRST overlapped piece in place, fold the following ones in
            fold = []
            for i in hit[1:]:                         # review r6 (B): a later piece that opens a chapter (`title`) is never folded:
                if new[i].get("title"):               # the grown piece stops at its start and the chapter keeps its card
                    break
                fold.append(i)
            stop = float(new[hit[len(fold) + 1]]["start"]) if len(fold) + 1 < len(hit) else None
            q["start"] = round(min(float(q["start"]), s_["start"] - 0.12), 3)
            end = max([float(q["end"])] + [float(new[i]["end"]) for i in fold] + [s_["end"] + 0.12])
            q["end"] = round(min(end, stop) if stop is not None else end, 3)
            # E113: the grown piece's transcript = the words inside its NEW span (it was the first piece + the sample's text, and a hand span has no
            # text: google-flow-jessica's merged clip-2 piece read «»); the old join stays only when words.json has nothing there
            wds = [w["w"] for c_ in wj["clips"] if Path(c_["clip"]).name == s_["clip"] for w in c_["words"]
                   if float(q["start"]) <= (float(w["start"]) + float(w["end"])) / 2 <= float(q["end"])]
            q["transcript"] = " ".join(wds) if wds else " ".join(x for x in [q.get("transcript", ""), s_["text"]] if x).strip()
            q["restored"] = True
            for i in reversed(fold):
                del new[i]
        else:
            q = put_back(new, {"clip": clip, "start": s_["start"], "end": s_["end"], "text": s_["text"]})
            if not q["transcript"].strip():          # E113: a hand span carries no text: its words from words.json
                q["transcript"] = " ".join(w["w"] for c_ in wj["clips"] if Path(c_["clip"]).name == s_["clip"] for w in c_["words"]
                                           if float(q["start"]) <= (float(w["start"]) + float(w["end"])) / 2 <= float(q["end"]))
        q["playback"] = True
        rep_["restored"].append(q["transcript"][:90])
    if rep_["restored"]:                              # review r3: merge ONLY with the restored pieces (tidy would undo the chapter splits)
        out = []                                      # review r4 (B): never re-sort: the list order IS the run order (body, refilm, body)
        for q in new:                                 # put_back already placed each sample; merge only LIST NEIGHBOURS of one clip that touch
            p_ = out[-1] if out else None
            if p_ is not None and p_["clip"] == q["clip"] and (p_.get("playback") or q.get("playback")) and not q.get("title") \
                    and float(q["start"]) >= float(p_["start"]) \
                    and float(q["start"]) <= float(p_["end"]) + 0.02 and float(q["end"]) >= float(p_["start"]) - 0.02:
                p_["start"] = min(float(p_["start"]), float(q["start"]))     # a kept piece that began before the sample keeps its head
                if float(q["end"]) > float(p_["end"]):
                    p_["end"] = q["end"]; p_["transcript"] = (p_.get("transcript", "") + " " + q.get("transcript", "")).strip()
                if q.get("title") and not p_.get("title"):
                    p_["title"] = q["title"]
                continue
            out.append(dict(q))
        new = out
    for x in rep_["restored"]:
        log(f"playback: a demo sample she plays was left out or cut short, put back whole: «{x[:70]}»")
    for x in rep_["stay_out"]:
        log(f"WARN playback: «{x['text'][:60]}» stays out ({x['why']})")
    return new, rep_


def repair(J, segs, wj, spans, problems, log=print, model=None):
    """her 2026-10-17 («speech the cuts are bad, not coherent end to end», «use logic, decide which parts are best to keep»): the read-through no longer
    only WARNS. One call sees the kept speech, the problems, her notes and the left-out sentences, and returns segments to drop and sentences to restore;
    applied deterministically (a «keep»: true segment is never dropped; a restore is never inside an abandoned take or a note to the editor). Dropped
    spans are written to cuts.json «forbid», so no later helper brings them back."""
    from skool_common import claude_json
    import os
    model = model or os.environ.get("SKOOL_CUT_MODEL", "opus")
    notes = read_notes(J)
    order = [c["clip"] for c in wj["clips"]]
    cands = left_out(wj, segs, spans, notes)
    lost = [] if any(s_.get("keep") for s_ in segs) else lost_ideas(cands, segs, wj)     # a kept segment means a person or the repair agent decided this cut: the list is a report there, never a restore
    # the body: kept lines with the left-out sentences placed between them (by clip order, then time)
    try:
        from skool_track import face_spans, face_frac
        fsp = {c: face_spans(J, c) for c in order}
    except Exception:
        fsp, face_frac = {}, (lambda *_: 0.0)
    def ftag(clip, a, b):
        return "[FACE] " if face_frac(fsp.get(clip), a, b) >= 0.6 else ""
    for v in cands.values():
        v["text_t"] = ftag(v["clip"], v["start"], v["end"]) + v["text"]
    lines, last = [], None
    def key_c(clip, t): return (order.index(clip) if clip in order else 99, t)
    items = [("K", i, s_["clip"], float(s_["start"]), ftag(s_["clip"], float(s_["start"]), float(s_["end"])) + s_.get("transcript", "")) for i, s_ in enumerate(segs)] + \
            [("D", d, v["clip"], v["start"], v["text_t"]) for d, v in cands.items()]
    items.sort(key=lambda x: (key_c(x[2], x[3]), 0 if x[0] == "K" else 1))
    for kind, ident, clip, t, text in items:
        if clip != last:
            lines.append(f"=== part: {clip}"); last = clip
        lines.append(f"{ident}: {text}" if kind == "K" else f"   [left out {ident}] {text}")
    prompt = REPAIR_PROMPT.format(nparts=len(order), notes="\n".join("- " + n.get("text", "") for n in notes) or "(none)",
                                  problems="\n".join([f"- {p.get('kind')} at {p.get('segs')}: {p.get('what')}" for p in problems] + [f"- lost idea: {d} is said by no kept line: «{cands[d]['text'][:120]}»" for d in lost]) or "(none listed)",
                                  body="\n".join(lines)[:90000])
    obj, cost = claude_json(prompt, model=model, budget=3.0, log=J / "review/claude-coherence.txt")
    drop = {int(x) for x in obj.get("drop", []) if str(x).lstrip("-").isdigit() and 0 <= int(x) < len(segs) and not segs[int(x)].get("keep")}
    guarded = {i for i in drop if SIGNPOST_RE.search(str(segs[i].get("transcript", "")))}      # 2026-10-17: the repair dropped «Step 2.» once: a step signpost is never dropped
    if guarded:
        log(f"coherence: kept {len(guarded)} step signpost(s) the repair wanted to drop: " + "; ".join(segs[i].get("transcript", "")[:40] for i in sorted(guarded)))
        drop -= guarded
    rest = [cands[x] for x in obj.get("restore", []) if x in cands]
    ideas, kept_ideas = [cands[d] for d in lost], []
    new = [s_ for i, s_ in enumerate(segs) if i not in drop]
    for r in rest:
        seg = put_back(new, r)
        if r in ideas:
            kept_ideas.append(dict(seg))
    new = tidy(new, order)
    remember_restored(J, kept_ideas, order)
    forbid = [[segs[i]["clip"], float(segs[i]["start"]), float(segs[i]["end"])] for i in sorted(drop)]
    log(f"coherence: {len(drop)} line(s) dropped, {len(rest)} restored ({obj.get('why', '')[:200]})")
    return new, forbid, {"dropped": [segs[i].get("transcript", "")[:90] for i in sorted(drop)], "restored": [r["text"][:90] for r in rest],
                         "why": obj.get("why", ""), "cost_usd": round(cost, 3)}


def check(J, log=print, apply=True, llm=True):
    J = Path(J)
    cd = json.load(open(J / "transcript/cuts.json")); segs = cd["segments"]
    wj = json.load(open(J / "transcript/words.json"))
    spans = {c["clip"]: abandoned_spans(c["words"]) for c in wj["clips"]}
    removed, out = [], []
    for s in segs:
        parts = [s]
        if not s.get("keep"):
            for a, b in spans.get(s["clip"], []):
                nxt = []
                for q in parts:
                    qa, qb = float(q["start"]), float(q["end"])
                    if b <= qa or a >= qb:
                        nxt.append(q); continue
                    removed.append({"clip": s["clip"], "t": [round(max(a, qa), 1), round(min(b, qb), 1)], "text": q.get("transcript", "")[:90]})
                    if a - qa >= 0.3:
                        nxt.append(dict(q, end=round(a, 3)))
                    if qb - b >= 0.3:
                        nxt.append(dict(q, start=round(b, 3)))
                parts = nxt
        WS = {c["clip"]: c["words"] for c in wj["clips"]}
        for q in parts:                                   # a split part says only its OWN words (a stale text made the editor think «Keep up the good work» was still kept)
            if q is not s:
                q["transcript"] = " ".join(str(w["w"]) for w in WS.get(q["clip"], []) if float(q["start"]) <= (w["start"] + w["end"]) / 2 <= float(q["end"]))
        out += parts
    res = {"removed": removed, "problems": [], "cost_usd": 0}
    def lost_lines():
        try:
            c_ = left_out(wj, segs, spans, read_notes(J))
            return [c_[d]["text"] for d in lost_ideas(c_, segs, wj)]
        except Exception as e:                        # a word with no time, a clip the cut does not know: this list never takes the takes check down
            log(f"lost ideas: not listed ({str(e)[:100]})")
            return []
    if removed and apply:
        import shutil
        shutil.copy(J / "transcript/cuts.json", J / "transcript/cuts.pre-takes.json")
        cd["segments"] = out
        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
        segs = out
    if llm:
        try:
            from skool_common import claude_json
            lines, last = [], None
            for i, s in enumerate(segs):
                if s["clip"] != last:
                    lines.append(f"=== part: {s['clip']}"); last = s["clip"]
                lines.append(f"{i}: {s.get('transcript', '')}")
            obj, cost = claude_json(READ_PROMPT.format(body="\n".join(lines)[:70000]), model="sonnet", budget=1.0, log=J / "review/claude-takes.txt")
            res["problems"] = [p for p in obj.get("problems", []) if isinstance(p, dict) and p.get("kind") != "order"][:12]
            res["cost_usd"] = round(cost, 3)
        except Exception as e:
            res["problems"] = []; res["llm_error"] = str(e)[:100]
        rounds = 0
        while (res["problems"] or (lost_lines() and not any(s_.get("keep") for s_ in segs))) and apply and rounds < 2:   # REPAIR, then read again; at most 2 rounds (2026-10-17: the problems used to be delivered as warnings)
            rounds += 1
            try:
                segs2, forbid, rep = repair(J, segs, wj, spans, res["problems"], log)
                if rounds == 1:
                    res["repair"] = rep
                else:
                    for k_ in ("dropped", "restored"):
                        res["repair"][k_] += rep[k_]
                    res["repair"]["why"] += " | round 2: " + rep["why"]
                res["cost_usd"] = round(res["cost_usd"] + rep["cost_usd"], 3)
                if not rep["dropped"] and not rep["restored"]:
                    break
                cd["segments"] = segs2; cd["forbid"] = cd.get("forbid", []) + forbid
                for c_, a_, b_ in forbid:                 # a line dropped in round 1 is never offered back in round 2
                    spans.setdefault(c_, []).append((a_, b_))
                json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
                segs = segs2
                lines, last = [], None
                for i, s in enumerate(segs):
                    if s["clip"] != last:
                        lines.append(f"=== part: {s['clip']}"); last = s["clip"]
                    lines.append(f"{i}: {s.get('transcript', '')}")
                obj, cost = claude_json(READ_PROMPT.format(body="\n".join(lines)[:70000]), model="sonnet", budget=1.0, log=J / f"review/claude-takes{rounds + 1}.txt")
                res.setdefault("problems_before_repair", res["problems"])
                res["problems"] = [p for p in obj.get("problems", []) if isinstance(p, dict) and p.get("kind") != "order"][:12]
                res["cost_usd"] = round(res["cost_usd"] + cost, 3)
            except Exception as e:
                res["repair_error"] = str(e)[:160]; log(f"coherence: repair skipped ({str(e)[:120]})"); break
        if apply and not any(s_.get("keep") for s_ in segs):
            try:
                segs2, rep = restore_ideas(J, segs, wj, spans, log)
                if rep:
                    res["ideas"] = rep; res["cost_usd"] = round(res["cost_usd"] + rep["cost_usd"], 3)
                    if rep["restored"]:
                        cd["segments"] = segs2; segs = segs2
                        json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
            except Exception as e:
                res["ideas_error"] = str(e)[:160]; log(f"lost ideas: the two judges did not run ({str(e)[:120]}): the lines stay listed")
    if apply:                                         # C2: last, after every repair and judge: a demo sample she plays is never lost
        segs2, pb = restore_playback(J, segs, wj, spans, log)
        res["playback"] = pb
        if pb["restored"]:
            cd["segments"] = segs2; segs = segs2
            json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
    (J / "review").mkdir(exist_ok=True)
    res["lost_ideas"] = lost_lines()                  # what the editor read and left out, or could not read: a warning, never a stop
    (J / "review/takes-check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    md = ["# Abandoned takes + read-through", ""] + [f"- removed ({r['clip'][:2]} {r['t'][0]}-{r['t'][1]} s): «{r['text']}»" for r in removed] \
        + [f"- coherence: dropped «{x}»" for x in (res.get("repair") or {}).get("dropped", [])] + [f"- coherence: restored «{x}»" for x in (res.get("repair") or {}).get("restored", [])] \
        + [f"- two judges restored «{x}»" for x in (res.get("ideas") or {}).get("restored", [])] + [f"- two judges left out «{x['text'][:100]}» ({x['why']})" for x in (res.get("ideas") or {}).get("stay_out", [])] \
        + [f"- playback put back «{x}»" for x in (res.get("playback") or {}).get("restored", [])] + [f"- playback stays out «{x['text']}» ({x['why']})" for x in (res.get("playback") or {}).get("stay_out", [])] \
        + [f"- {p.get('kind')}: segments {p.get('segs')}: {p.get('what')}" for p in res["problems"]] + [f"- left out, said by no kept line: «{x[:120]}»" for x in res["lost_ideas"]]
    (J / "review/takes-check.md").write_text("\n".join(md) + "\n")
    log(f"takes: {len(removed)} abandoned-take piece(s) removed, {len(res['problems'])} read-through problem(s), {len(res['lost_ideas'])} lost idea(s) left out")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job"); ap.add_argument("--apply", action="store_true"); ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--playback", action="store_true", help="C2 only: put back the demo samples the cut left out (deterministic, $0; works on a hand-built EDL)")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    if a.playback:
        J = J.resolve(); cd = json.load(open(J / "transcript/cuts.json")); wj = json.load(open(J / "transcript/words.json"))
        new, rp = restore_playback(J, cd["segments"], wj, {c["clip"]: abandoned_spans(c["words"]) for c in wj["clips"]})
        if rp["restored"] and a.apply:
            import shutil
            shutil.copy(J / "transcript/cuts.json", J / "transcript/cuts.pre-playback.json")
            cd["segments"] = new; json.dump(cd, open(J / "transcript/cuts.json", "w"), indent=1)
        print(json.dumps(rp, indent=1, ensure_ascii=False)); return
    r = check(J.resolve(), apply=a.apply, llm=not a.no_llm)
    for x in r["removed"]:
        print("removed", x["clip"][:2], x["t"], x["text"])
    for p in r["problems"]:
        print("problem", p)


if __name__ == "__main__":
    main()
