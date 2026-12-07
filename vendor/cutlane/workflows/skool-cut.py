#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.24", "pillow>=10"]
# ///
"""skool-cut.py — words.json -> an EDITORIAL cut (transcript/cuts.json) for a Skool video, in ~2-4 minutes (edit-skool-video, P1).

  uv run workflows/skool-cut.py <job> [--brief brief.md] [--model opus] [--lane screen|talk] [--target-min 5-9]

Stages (each writes a stamp, review/stamps/cut-*.json, so a re-run resumes):
  1 sentences   words.json -> sentences (gap > 0.55 s or end punctuation + 0.25 s), per clip, global ids S0..Sn
  2 retakes     DETERMINISTIC: sentences that repeat each other (fuzzy match, prefix = false start, restart inside a take) form a cluster;
                the LAST take that is whole (>= 80 % of the longest take's words, no trailing fragment) wins, the rest are dropped with their cluster id
  3 editorial   ONE Claude call (default opus): from the de-duplicated sentence list write the story, keep ONLY what serves it
                (relevant != necessary: good-to-know is fluff), keep the lines the brief demands (the gecko incident, the Bali line),
                chapters (title, spoken or silent). Then ONE fresh-eyes Claude call reads the KEPT transcript end to end and its drop/add fixes
                are applied once. Whatever it still flags is written into the report, never hidden.
  4 edl         kept sentences -> segments (adjacent sentences with a natural breath merge); every edge is clamped into the local gap; written as
                transcript/cuts.json with "sid" (sentence ids) and "title": true on a spoken chapter title (its own segment)
  5 vad         `cut-audit --coverage` windows (sound the transcript has no words for, where the aligner can invent text): a kept sentence near one is
                RE-HEARD by an independent slice ASR and dropped, and named, when it does not match

Output: transcript/cuts.json, review/cut-report.json (+ .md): story, per-block reasons, length, dropped lines, BLOCKERS. The picture/audio assembly,
refine-cuts and the edge gates are skool-edit.py's job; this file only decides WHAT is said.
"""
import argparse, difflib, json, re, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, run, claude_json, load_words, norm_word, stamp, Log, job_dir  # noqa: E402
import playback  # noqa: E402  C2: demo samples she plays (transcript/samples.json)

GAP_SENT = 0.95            # s of silence that ends a sentence (a screen lesson pauses mid-sentence while she works: 0.6 s split "the same | email" in half)
_WORDS = {}
STEP_RE = re.compile(r"\b(publish(ed|ing)?|unpublish(ed)?|activate[d]?|go(es)? live|make it live|deploy(ed)?)\b", re.I)
JOIN_GAP = 2.0             # s: E113, the longest pause after which the next sentence still CONTINUES a take (no . ? ! before, lower case after, not a restart)
GAP_PUNCT = 0.25           # s of silence that ends a sentence when the word carries . ? !
MERGE_GAP = 0.90           # kept neighbours closer than this (raw s) with nothing dropped between them share one segment (the breath stays)
SCREEN_MERGE_GAP = 8.0     # screen lane: the silence between two consecutive kept sentences is screen ACTION (typing, clicking, her reaction): it stays up to this long
PRE, POST = 0.08, 0.10     # asked margins around a segment; refine-cuts.py dials them to the real acoustic edge
RETAKE_WINDOW_S, RETAKE_WINDOW_N = 75.0, 8
COVER_MIN = 0.6            # a loser goes back to the editor when the winner says less than this share of its content words (Grok Bot, 2026-10-31: lines said once were lost in chains of alike openings)
NUMBER = {w: n for n, ws in enumerate(("one first 1", "two second 2", "three third 3", "four fourth 4", "five fifth 5", "six sixth 6", "seven seventh 7", "eight eighth 8", "nine ninth 9",
                                       "ten tenth 10", "eleven eleventh 11", "twelve twelfth 12"), 1) for w in ws.split()}      # «5», «five», «fifth» are one spoken number: Whisper writes them either way
NOT_CONTENT = set(NUMBER) | set("a an the and or but so if then than that this these those it its it's i i'm i'll i've you you're you'll you've your we we're we'll our they them their he she his her "
                             "is are was were be been being am do does did done have has had will would can could should may might must to of in on at for from with by as about into over out up "
                             "down off just very really also too not no yes now here there what when where which who how why all any some many much more most other another next let's let me my simply "
                             "like get got go going gonna want okay ok well say said says see after before because while until through during without again still even only same each every both".split())


# ------------------------------------------------------------------ 1 sentences
def abandoned_index(words_by_clip):
    """{clip: set(word index)}: the words of every take she abandoned with «cut, cut» (skool-takes.abandoned_spans: back to where she last began the
    line she restarts with), the marker itself included"""
    import importlib.util
    sp = importlib.util.spec_from_file_location("skool_takes", str(Path(__file__).resolve().parent / "skool-takes.py"))
    T = importlib.util.module_from_spec(sp); sp.loader.exec_module(T)
    out = {}
    for clip, ws in words_by_clip.items():
        spans = T.abandoned_spans(ws)
        out[clip] = {i for i, w in enumerate(ws) if any(a <= (w["start"] + w["end"]) / 2 <= b for a, b in spans)}
    return out


def sentences(words_by_clip, order, skip=None):
    """her 2026-10-17 («…the more explicit we are, the best the… cut, cut. The better the result.» was cut to «let's end it»): the words of an abandoned
    take are SKIPPED before sentences are made, and the speech on both sides of them joins into ONE sentence when the word before them did not end one
    («…explicit we are, | The better the result.»); the audio of the abandoned take is cut out of the kept segment later (skool-takes)."""
    skip = skip or {}
    sents = []
    for clip in order:
        ws = words_by_clip[clip]
        sk = skip.get(clip, set())
        bridged = False
        cur = []
        def flush():
            if not cur:
                return
            sents.append({"id": len(sents), "clip": clip, "i0": cur[0], "i1": cur[-1], "t0": ws[cur[0]]["start"], "t1": ws[cur[-1]]["end"],
                          "text": " ".join(ws[i]["w"] for i in cur)})
            cur.clear()
        for i, w in enumerate(ws):
            if i in sk:
                bridged = bool(cur); continue
            if cur:
                gap = w["start"] - ws[cur[-1]]["end"]
                end_p = ws[cur[-1]]["w"].rstrip().endswith((".", "?", "!"))
                if (gap > GAP_SENT and not bridged) or (end_p and gap > GAP_PUNCT):
                    flush()
            bridged = False
            cur.append(i)
        flush()
    for s in sents:
        s["tok"] = [t for t in (norm_word(x) for x in s["text"].split()) if t]
        s["dur"] = round(s["t1"] - s["t0"], 2)
    return sents


# ------------------------------------------------------------------ 2 retakes
def parallel(ta, tb):
    """«Update number one is…» / «Update number two is…»: the same frame with another number at the first word they differ on: two items of a list, never two takes. The same number
    spelled two ways is a take, and so is a number with 3+ identical words after it: no list repeats its item, that is her correcting the number («Number five, it's pages and files»)"""
    for k, (x, y) in enumerate(zip(ta, tb)):
        if x != y:
            if NUMBER.get(x) is None or NUMBER.get(y) is None or NUMBER[x] == NUMBER[y]:
                return False
            return not (len(ta) - k > 3 and ta[k + 1:] == tb[k + 1:])
    return False


def stem(t):
    """a crude stem: «calls» / «call», «confirms» / «confirm», «blemishes» / «blemish» are one word"""
    for suf in ("ing", "ed", "es", "s", "ly"):
        if len(t) > len(suf) + 2 and t.endswith(suf):
            t = t[:-len(suf)]; break
    return t[:5]


def list_items(ta, tb, a_done=True, b_done=True):
    """E113 (google-flow-jessica 2026-11-09, part2 351.8 / 354.9): «She has some blemish.» / «She has some redness also.» shared their first three words,
    so they clustered as retakes and the blemish line vanished. Two COMPLETE lines (each ends with . ? !) that open on the same frame and then each say content
    the other never says (no content word of one tail, by its stem, in the other) MAY be two items she lists: `covered` then returns 0, so the line stays
    in its cluster but goes back to the editor with a hint (reviewer A: «really powerful / really useful» is the same shape and may be a reworded take)"""
    if not (a_done and b_done):                    # both lines complete: a cut-off false start («then tell it what lay») is a take, never an item
        return False
    k = 0
    while k < min(len(ta), len(tb)) and ta[k] == tb[k]:
        k += 1
    if k < 2 or k >= min(len(ta), len(tb)):
        return False
    ra = {stem(t) for t in ta[k:] if t not in NOT_CONTENT and len(t) > 1}
    rb = {stem(t) for t in tb[k:] if t not in NOT_CONTENT and len(t) > 1}
    return bool(ra) and bool(rb) and not (ra & rb) and ta[k] not in NOT_CONTENT and tb[k] not in NOT_CONTENT


def relation(a, b):
    """how sentence b (later) relates to a (earlier): 'retake' | 'fragment' | 'restart' | None"""
    ta, tb = a["tok"], b["tok"]
    if not ta or not tb or parallel(ta, tb):
        return None
    if len(ta) >= 2 and tb[:len(ta)] == ta and len(tb) > len(ta):
        return "fragment"                                  # a is a false start of b
    if len(tb) >= 2 and ta[:len(tb)] == tb and len(ta) > len(tb) + 0:
        return "retake"                                    # b repeats the beginning of a: b is a (cut-short) retake of a
    r = difflib.SequenceMatcher(None, ta, tb).ratio()
    if min(len(ta), len(tb)) >= 3 and r >= 0.62:
        return "retake"
    if min(len(ta), len(tb)) >= 4 and ta[:3] == tb[:3]:
        return "retake"
    if len(ta) >= 3 and len(tb) >= len(ta) + 2:            # a restarts inside b ("so if you are ... so if you are a beginner")
        for k in range(1, len(tb) - len(ta) + 1):
            if tb[k:k + len(ta)] == ta:
                return "fragment"
    return None


def content_words(s):
    return {t for t in s["tok"] if t not in NOT_CONTENT and len(t) > 1}


def must_keep_step(x):
    """a live demo's key step stays whatever the editor thought; a line that opens like a kept one is the editor's call: it may be a reworded take of that step"""
    return x.get("retake_of") is None and x.get("similar_to") is None and not x.get("dropped") and bool(STEP_RE.search(x["text"]))


def covered(loser, winner):
    """the share of the loser's content words the winner also says; under 3 content words there is no idea to lose (a false start, a label): 1.0.
    E113: two complete lines on one frame whose tails share no content word («She has some blemish.» / «She has some redness also.») are 0.0: the
    winner never speaks for the other, which goes back to the editor with the «opens like» hint (a reworded take, «really powerful / really useful»,
    is then the editor's call, never hidden and never invented)"""
    done = lambda x: x.get("text", "").rstrip().endswith((".", "?", "!"))
    if list_items(loser["tok"], winner["tok"], done(loser), done(winner)) or list_items(winner["tok"], loser["tok"], done(winner), done(loser)):
        return 0.0
    c = content_words(loser)
    return 1.0 if len(c) < 3 else len(c & content_words(winner)) / len(c)


def continuation(sents, i):
    """E113 (google-flow-jessica 2026-11-09, part2 196.0-200.6): her LAST take «The agent confirms the price, 15 credits | out of 50.» has a 1.1 s pause, so
    the builder made two sentences and each was under 0.8 x the first take: the FIRST take won as «whole». The id of the sentence that finishes sentence i
    after a pause (same clip, i ends with no . ? !, the next starts in lower case within JOIN_GAP, is no restart of i and no demo sample), else None.
    Joining the two in the sentence builder was measured and rejected: on grok-bot-all-features her restarts are lower case too («you will forget which
    one | you will forget the task…») and the join hid 16 retake clusters inside single sentences."""
    j = i + 1
    if j >= len(sents):
        return None
    a, b = sents[i], sents[j]
    if b["clip"] != a["clip"] or a["text"].rstrip().endswith((".", "?", "!")) or not b["text"][:1].islower() or b["t0"] - a["t1"] > JOIN_GAP:
        return None
    if a.get("playback") or b.get("playback") or relation(a, b) or not b["tok"] or b["tok"][0] == (a["tok"] or [None])[0]:
        return None
    if b["tok"][0] in ("and", "so", "but", "then", "because", "or") or not b["text"].rstrip().endswith((".", "?", "!")) or b["text"].rstrip().endswith("..."):
        return None                                        # a new clause, or a piece she abandoned, never the end of the take
    return j


def take_of(sents, i):
    """sentence i with its continuation's words added (the whole take, for the coverage test)"""
    j = sents[i].get("cont")
    return dict(sents[i], tok=sents[i]["tok"] + sents[j]["tok"]) if j is not None else sents[i]


def take_len(sents, i, idxs=()):
    """the words of the TAKE sentence i opens: its own, plus its continuation's when that piece is not itself one of the takes being compared"""
    j = sents[i].get("cont")
    return len(sents[i]["tok"]) + (len(sents[j]["tok"]) if j is not None and j not in idxs else 0)


def pick_winner(sents, idxs):
    longest = max(take_len(sents, i, idxs) for i in idxs)
    whole = [i for i in idxs if take_len(sents, i, idxs) >= 0.8 * longest]
    on_face = [i for i in whole if sents[i].get("face")]
    # her 2026-10-17 «when I was full screen I said here's the plan, that part should have stayed, not when I am small in the corner»: a whole take
    # said with her face FULL SCREEN beats a later take over the screen recording; among takes of the same kind the LAST whole one still wins
    return on_face[-1] if on_face and len(on_face) < len(whole) else (whole[-1] if whole else idxs[-1])


def cluster_retakes(sents):
    for i in range(len(sents)):
        sents[i]["cont"] = continuation(sents, i)
    parent = list(range(len(sents)))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    for i, a in enumerate(sents):
        for j in range(i + 1, min(len(sents), i + 1 + RETAKE_WINDOW_N)):
            b = sents[j]
            if b["clip"] != a["clip"] or b["t0"] - a["t1"] > RETAKE_WINDOW_S:
                break
            if bool(a.get("playback")) != bool(b.get("playback")):     # C2 (elevenlabs-voices-body scene 29): an app voice is never a take of hers
                continue
            if a.get("playback") and b.get("playback") and a.get("voice") and b.get("voice") and a["voice"] != b["voice"]:
                continue                                    # two DIFFERENT voices reading one script are the demo; the same name (or none) is a retake
            if relation(a, b):
                parent[find(j)] = find(i)
    groups = {}
    for i in range(len(sents)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for gi, (root, idxs) in enumerate(sorted(groups.items(), key=lambda kv: kv[1][0])):
        rest, first = list(idxs), None
        while rest:                                        # the chain is transitive, so a winner does not speak for every link: what it leaves out settles among itself and returns to the editor
            win = pick_winner(sents, rest)
            first = win if first is None else first
            took = [i for i in rest if i == win or covered(sents[i], take_of(sents, win)) >= COVER_MIN]
            rest = [i for i in rest if i not in took]
            if len(took) == 1:
                sents[win]["cluster"] = None
            else:
                cid = f"c{len(out)}"
                for i in took:
                    sents[i]["cluster"] = cid
                    sents[i]["retake_of"] = None if i == win else win
                out.append({"id": cid, "ids": took, "winner": win})
            if win != first:
                sents[win]["similar_to"] = first
    winners = {c["winner"] for c in out}
    for i, x in enumerate(sents):                          # E113: a take's continuation piece goes with its take: a loser's leaves with it, the end of any
        j = x.get("cont")                                  # other sentence (a winner, or a line said once) is kept with it (`cont_of`: editorial ties them)
        if j is None or sents[j].get("cluster") or sents[j].get("retake_of") is not None:
            continue
        if x.get("retake_of") is None:
            sents[j]["cont_of"] = i
    for c in out:
        for i in c["ids"]:
            j = sents[i].get("cont")
            if j is None or i in winners or sents[j].get("cluster") or sents[j].get("retake_of") is not None:
                continue
            else:
                if covered(sents[j], take_of(sents, c["winner"])) >= COVER_MIN:     # only what the winning take also says leaves; a new idea goes back to the editor
                    sents[j]["retake_of"] = c["winner"]
    return out


# ------------------------------------------------------------------ 3 editorial (two Claude calls)
EDIT_PROMPT = """You are the story editor of a Skool lesson video for Gabriela Macovei (AI Guild, a community that teaches people to build and sell AI agents and automations; this series is the "n8n accelerator").
This is a SCREEN lesson: her screen with a small face bubble, she talks us through it. Below is the transcript of ALL her raw footage in order, already de-duplicated
(for every line she said several times only the best LAST take is listed). Each line is one sentence: `S<id> [<clip> <t0>-<t1>s] text`; `FACE` after the
times means her face fills the screen while she says it (no FACE = she is the small bubble in the corner of a screen recording).
FACE FIRST FOR THE PLAN AND THE RECAP (her rule 2026-10-17): she films the intro's plan («here's what we will cover», «here are the steps») and the
outro's recap («to sum up, we covered») with her face full screen. When the plan or the recap exists in several versions (said again with other words),
keep the FACE version, whole, and drop the versions said over the screen recording, even when those come later; with no FACE version, keep the last
complete one. Never drop a FACE plan or recap for a SCREEN one.
PLAYS after the times means a DEMO SAMPLE she plays from an app (read from her screen: the sample's pause button shows): its words are the app's
voice, not hers. Keep every sample she plays to show it, whole and in order, even when two samples read the same script (she compares voices);
drop a sample only when she played it by mistake and then corrected herself (she names one voice, plays another, says the name again and plays it).

YOUR JOB: the EDITORIAL cut. She wants "a cohesive speech that makes sense end to end: cut a lot, cut the fluff and the useless parts".
- First write the STORY in 3-6 sentences: what is the point of this video, in what order does it make its case.
- Then choose the sentences to KEEP, in the original order (never reorder, never invent, never split a sentence). The #1 filter: relevant is not the same as necessary;
  good-to-know is fluff, only what the viewer needs RIGHT NOW to follow the lesson survives. Cut: filler, tangents, throat-clearing, meta talk ("let me restart", "sorry",
  "can you see this", "where was I"), re-explanations of something already said, dead-end attempts that lead nowhere, anything a viewer would skip.
  Keep: the setup of what we are building, every step that is actually performed, the result, the one takeaway, and any line a later line refers back to.
  THIS IS A LIVE DEMO of a workflow (her rule 2026-10-15): EVERY step she performs or shows on screen is a step of the lesson, and the sentence that says what she is doing stays
  (connecting the account, renaming it, testing the trigger, adding the next node, saving, PUBLISHING / making the flow live, sending the test, reading the result, unpublishing).
  Never drop a sentence that names an on-screen step or makes the flow go live; cut only fluff, retakes, repeats and off-topic talk.
  WORKED EXAMPLES STAY (her note 2026-10-16, "you cut off me saying jelly has this number"): when she sets up an example (peanut butter and
  jelly, the number 0777) and later walks through it with those names and numbers, that walk-through is NOT a repeat of the general statement:
  it is the lesson. Keep every sentence that uses the example's own words; drop only a verbatim second take of the same sentence.
  SIGNPOSTS STAY (her note 2026-10-15, "you cut 'we covered OAuth for Gmail and Sheets'"): a sentence that says what was just covered, what comes next or
  why we are doing the next thing ("we covered OAuth for Gmail and Sheets", "next, the API key", "now that this works, let's...") is the lesson's
  structure, not fluff: keep it, even when it repeats a fact.
- {brief}
- For every item of the brief that demands a moment "whole" (an incident, an interruption, a reaction), list under `required` EVERY sentence from its first reaction to its last,
  short reactions and laughs included: they will all be kept, exactly as said.
- Chapters: only where a clearly NEW section starts (a screen lesson wants few: a 3-6 minute lesson wants 2-3 cards, never more than {max_cards}). For each give a SHORT PUNCHY title in YouTube-chapter style: 1-3 words, never a sentence (e.g. "The Problem", "The Trigger", "Live Test", "Why Speed"), and the first KEPT sentence of the
  section: the sentence where she STARTS DOING that section's activity ("Let's send a test email" opens "Live Test"), never the sentence that wraps up the previous step ("...connect it to the trigger"). If she herself SAYS the title as its own short sentence right before the section ("Step one: the trigger"), give that sentence id as `spoken` (it stays audible over the card); else null.
- Length: as long as the story needs and no longer (her raw is mostly screen work with sparse speech: do not pad). If the footage has NO clean take for something the story NEEDS to make sense,
  list it in `missing` (be honest and strict: this means she must re-record; a nice-to-have is NOT missing). Optional smoothing pickups go in `optional_pickups`.
Also give "title": the lesson's title as it would appear in the Skool classroom (2-6 words, title case, e.g. "Authentication Methods", "Your First AI Agent").
Answer with ONE JSON object only:
{{"title": "...", "story": "...", "keep": [ids in order], "blocks": [{{"ids": [first_id, last_id], "kept": false, "why": "short reason for every run of cut or kept-by-brief sentences"}}],
 "required": {{"<brief item>": [ids that satisfy it]}}, "chapters": [{{"title": "...", "first": id, "spoken": id_or_null}}], "missing": ["..."], "optional_pickups": ["..."]}}

TRANSCRIPT:
{lines}
"""

REVIEW_PROMPT = """You are a fresh-eyed viewer who has never seen the raw footage. Below is the KEPT transcript of a screen lesson video (Skool, by Gabriela Macovei), sentence ids in brackets.
Read it end to end as a viewer would hear it. Does it make sense? Look ONLY for objective problems:
- a line that refers back to something that was cut ("this one", "as I said", "the second step" with no first step),
- an abrupt jump where a needed bridge sentence is missing,
- a point made twice,
- a line that is pure fluff or a fragment that does not stand alone.
The creator's own brief for this video (lines she asked for ON PURPOSE: never suggest dropping those, even if they feel off-topic to you):
{brief}
PROTECTED ids (kept on purpose, do not drop): {protected}
Fixes available: drop an id that is in the kept list, or add an id from the CANDIDATES list below (a line that was cut but would repair a gap). Do not suggest rewording.
Also check, as a top editor would:
- LISTS: when she names or writes several items one after another (channels, tools, steps: 'Gmail, Instagram, TikTok, WhatsApp, Facebook, the website'), keep EVERY item; never keep only the first. The CLOSING line she records several times (separated by 'cut cut') is the LAST complete take, ending on its own last word, never a take that stops mid-sentence.
- the ENDING: exactly ONE closing statement. An instruction the viewer must follow to stay safe (e.g. 'unpublish / deactivate this test workflow so it stops replying to your inbox') is NOT filler: keep it once, BEFORE the closing tease; the video must never end cold on a half sentence. A tease / "next up" / "this is the foundation" said twice, or an operational line ("I will unpublish this workflow") wedged between two closing lines, is a problem: drop the weaker or the operational one.
- the OPENING: within the first ~15 s a beginner must hear WHAT is being built and with WHICH tool; if a candidate line says it, add it (action add).
- CHAPTER CARDS are marked `=== CARD «title» ===` where they will appear: each must sit exactly where its section really starts. If one is misplaced (e.g. a "Live Test" card while she is still building), answer action "move_card" with "card": the title and "id": the sentence id where that section truly begins.
If the text of a sentence reads broken (words missing in the middle, a clause that no longer joins), use action "undo_edit" with that sentence id (its original words come back).
Answer with ONE JSON object only: {{"verdict": "ok" or "fix", "problems": [{{"at": id, "issue": "...", "action": "drop" or "add" or "undo_edit" or "move_card" or "none", "id": id_or_null, "card": title_or_null}}]}}
Be strict but not picky: a casual spoken style, short asides and repetitions of a catchphrase are fine; only report what a viewer would notice.

KEPT TRANSCRIPT:
{kept}

CANDIDATES (cut lines you may add back):
{cands}
"""


def protected_ids(ed):
    return {i for v in ed.get("required", {}).values() for i in (v if isinstance(v, list) else []) if isinstance(i, int)} | {c["spoken"] for c in ed.get("chapters", []) if c.get("spoken") is not None}


def like_hint(s):
    if s.get("cont_of") is not None:                       # E113: the end of a winning take, said after a pause
        return f" (the end of S{s['cont_of']}'s sentence, said after a pause: keep it with S{s['cont_of']})"
    return f" (opens like S{s['similar_to']}: keep it only for what S{s['similar_to']} does not say)" if s.get("similar_to") is not None else ""


def fmt_line(s):
    extra = f" (best of {s['n_takes']} takes)" if s.get("n_takes") else ""
    extra += like_hint(s)
    face = (" FACE" if s.get("face") else "") + (" PLAYS" if s.get("playback") else "")
    return f"S{s['id']} [{s['clip'].replace('.mp4','')} {s['t0']:.0f}-{s['t1']:.0f}s{face}] {extra}{s['text']}"


def editorial(sents, brief, model, target, max_cards, log, J):
    cands = [s for s in sents if s.get("retake_of") is None and not s.get("dropped")]
    lines = "\n".join(fmt_line(s) for s in cands)
    p = EDIT_PROMPT.format(brief=brief or "(no extra brief)", max_cards=max_cards, lines=lines)
    log(f"editorial call: {len(cands)} sentences, ~{len(p)//4} tokens, model {model}")
    obj, cost = claude_json(p, model=model, budget=4.0, log=J / "review/claude-editorial.txt")
    keep = [i for i in obj["keep"] if isinstance(i, int) and 0 <= i < len(sents) and sents[i].get("retake_of") is None]
    obj["keep"] = sorted(set(keep))
    return obj, cost


def fresh_eyes(sents, keep, model, log, J, brief="", protected=()):
    kept = "\n".join(f"[{i}] {sents[i]['text']}" for i in keep)
    cset = set(keep)
    cands = "\n".join(f"[{s['id']}] {s['text']}{like_hint(s)}" for s in sents if s["id"] not in cset and s.get("retake_of") is None and not s.get("dropped"))
    p = REVIEW_PROMPT.format(kept=kept, cands=cands[:60000], brief=brief or "(none)", protected=sorted(protected) or "none")
    log(f"fresh-eyes read: {len(keep)} kept sentences")
    obj, cost = claude_json(p, model=model, budget=3.0, log=J / "review/claude-fresh-eyes.txt")
    return obj, cost


# ------------------------------------------------------------------ 4 edl
TIGHT_PROMPT = """You are the line editor of a Skool lesson video (Gabriela Macovei, screen lesson). The story is already chosen; below are the KEPT sentences, every word numbered `<index>:<word>`,
with pause marks right after a word: `|` = a pause of 0.25-0.5 s, `‖` = a pause of 0.5 s or more (no mark = she runs straight on or pauses less than 0.25 s: NEVER cut there; a cut closer than that to a word leaves a clipped edge: measured 2026-10-15, two blockers at 0.16 / 0.20 s).
She watched the first cut and found "repeats and phrases that should have been cut". Tighten it to what a top editor would publish. Delete, INSIDE the sentences:
- stutters and restarts ("our purpose our purpose is...", "i'm gonna say i'm gonna do i'm gonna do a simple reply"): keep only the LAST clean run,
- false starts and self-corrections, a statement that was already made (the same point said twice anywhere in the video: keep the better one, cut the other),
- throat-clearing and filler that adds nothing ("right so", "okay so", "um", "you know"), asides, repeated "so", dead sentence endings that trail off,
- a clause that only restates what the previous clause said ("it's unread ... as you can see I didn't even read the email yet", "regardless of the channel, it gets inquiries from different channels"), "got it", "as of now" tics,
- anything a viewer would skip. But NEVER delete the only statement of a point, and keep every remaining stretch grammatical and natural when joined: RE-READ each sentence as it will sound AFTER your deletions (e.g. deleting 'regardless of the channel, it gets inquiries from' out of 'Whenever a business gets leads, regardless of the channel, it gets inquiries from different channels' leaves a broken sentence: do not).
HARD RULE: a deleted range must start right AFTER a pause mark (or at the sentence's first word) and must END at a word that carries a pause mark (or at the sentence's last word): the cut has to land in silence.
A whole sentence may be deleted (from its first index to its last). {brief}
Answer with ONE JSON object only: {{"cuts": [{{"s": sentence_id, "from": first_word_index, "to": last_word_index, "why": "short reason"}}]}} (inclusive indices; [] if nothing to cut).

KEPT SENTENCES:
{lines}
"""


def tighten(sents, keep, W, brief, model, log, J):
    lines = []
    for i in keep:
        s = sents[i]; ws = W[s["clip"]]
        toks = []
        for k in range(s["i0"], s["i1"] + 1):
            gap = ws[k + 1]["start"] - ws[k]["end"] if k < s["i1"] else 9.0
            toks.append(f"{k}:{ws[k]['w']}{'‖' if gap >= 0.5 else '|' if gap >= 0.25 else ''}")
        lines.append(f"S{i}: " + " ".join(toks))
    p = TIGHT_PROMPT.format(lines="\n".join(lines), brief=("The brief for this video: " + brief) if brief else "")
    log(f"tighten call: {len(keep)} kept sentences, model {model}")
    obj, cost = claude_json(p, model=model, budget=3.0, log=J / "review/claude-tighten.txt")
    dels, rejected = {}, []
    for c in obj.get("cuts", []):
        try:
            sid, a, b = int(c["s"]), int(c["from"]), int(c["to"])
        except Exception:
            continue
        if sid not in keep or not (sents[sid]["i0"] <= a <= b <= sents[sid]["i1"]):
            rejected.append(f"S{sid} {a}-{b}: outside the sentence"); continue
        ws = W[sents[sid]["clip"]]
        before_ok = a == sents[sid]["i0"] or ws[a]["start"] - ws[a - 1]["end"] >= 0.25
        after_ok = b == sents[sid]["i1"] or ws[b + 1]["start"] - ws[b]["end"] >= 0.25
        if not (before_ok and after_ok):
            rejected.append(f"S{sid} {a}-{b} ({c.get('why')}): the cut would land inside continuous speech"); continue
        dels.setdefault(sid, []).append((a, b, c.get("why", "")))
    return dels, rejected, cost


def words_by_clip_(sents, sid, k):
    return _WORDS[sents[sid]["clip"]][k]


def kept_words(sents, sid, dels):
    s = sents[sid]
    gone = set()
    for a, b, _ in dels.get(sid, []):
        gone.update(range(a, b + 1))
    return [k for k in range(s["i0"], s["i1"] + 1) if k not in gone]


def text_of(sents, sid, dels, W):
    return " ".join(W[sents[sid]["clip"]][k]["w"] for k in kept_words(sents, sid, dels))


def build_edl(sents, keep, words_by_clip, chapters, merge_gap=MERGE_GAP, dels=None):
    keep = sorted(keep)
    dels = dels or {}
    spoken = {c["spoken"] for c in chapters if c.get("spoken") is not None}
    segs = []
    for i in keep:
        s = sents[i]
        idx = kept_words(sents, i, dels)
        runs, cur = [], []
        for k in idx:
            if cur and k != cur[-1] + 1:
                runs.append(cur); cur = []
            cur.append(k)
        if cur:
            runs.append(cur)
        ws = words_by_clip[s["clip"]]
        for r in runs:
            prev = segs[-1] if segs else None
            gap = ws[r[0]]["start"] - ws[prev["end_w"]]["end"] if prev is not None and prev["_clip"] == s["clip"] else 9.0
            mergeable = (prev is not None and s["clip"] == prev["_clip"] and r[0] == prev["end_w"] + 1 and not prev.get("title") and i not in spoken and gap < merge_gap)
            text = " ".join(ws[k]["w"] for k in r)
            if mergeable:
                prev["end_w"] = r[-1]; prev["transcript"] += " " + text
                prev["tight_end"] = r[-1] < s["i1"]
                if i not in prev["sid"]:
                    prev["sid"].append(i)
                continue
            # tight_start / tight_end: words of THIS sentence were deleted by the line edit before / after the run (2026-10-17: «we have six items | the first one was
            # pinned…» is a deliberate trim, not a sentence cut in half: the edge audit reads these flags and notes it instead of blocking)
            segs.append({"_clip": s["clip"], "sid": [i], "start_w": r[0], "end_w": r[-1], "transcript": text, "title": i in spoken,
                         "tight_start": r[0] > s["i0"], "tight_end": r[-1] < s["i1"]})
    out = []
    for g in segs:
        ws = words_by_clip[g["_clip"]]
        a, b = ws[g["start_w"]]["start"], ws[g["end_w"]]["end"]
        lo = ws[g["start_w"] - 1]["end"] if g["start_w"] > 0 else 0.0     # the previous word of the raw, kept or not
        hi = ws[g["end_w"] + 1]["start"] if g["end_w"] + 1 < len(ws) else b + 1.0
        st = max(a - PRE, lo + (a - lo) * 0.25) if lo < a else a - 0.02
        en = min(b + POST, b + (hi - b) * 0.75) if hi > b else b + 0.02
        seg = {"clip": g["_clip"], "start": round(max(0.0, st), 3), "end": round(en, 3), "transcript": g["transcript"], "beat": True, "sid": g["sid"]}
        if g["title"]:
            seg["title"] = True
        if g.get("tight_start"):
            seg["tight_start"] = True
        if g.get("tight_end"):
            seg["tight_end"] = True
        out.append(seg)
    return out


# ------------------------------------------------------------------ 5 vad windows
def vad_windows(J, log):
    """windows the VAD dropped: sound in words.json gaps. Parsed from `cut-audit --coverage`."""
    out = run("uv", "run", ROOT / "workflows/cut-audit.py", J, "--coverage", check=False)
    (J / "review/coverage.txt").write_text(out)
    wins = []
    for line in out.splitlines():                          # only the flagged lines ("⚠ VAD DROP ..."): plain "· sound in the gap" lines are screen clicks / typing
        if "⚠" not in line or "VAD" not in line.upper():
            continue
        m = re.search(r"(\S+\.(?:mp4|mov))\s+(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)", line)
        if m:
            wins.append((m.group(1), float(m.group(2)), float(m.group(3))))
    log(f"coverage: {len(wins)} flagged VAD-drop window(s)")
    return wins, out


def reheard(J, clip, t0, t1):
    out = run("uv", "run", ROOT / "workflows/cut-audit.py", J, "--say", f"{t0:.2f}", f"{t1:.2f}", "--clip", clip, "--boost", check=False)
    return out


def similar(a, b):
    ta = [t for t in (norm_word(x) for x in a.split()) if t]; tb = [t for t in (norm_word(x) for x in b.split()) if t]
    return difflib.SequenceMatcher(None, ta, tb).ratio() if ta and tb else 0.0


def keep_tails(sents, keep, has_words=lambda j: True):
    """E113 (reviewer A): the end of a kept sentence said after a pause (`cont_of`) that the editor left out, with words still to keep"""
    ks = set(keep)
    return [x["id"] for x in sents if x.get("cont_of") in ks and x["id"] not in ks and not x.get("dropped") and has_words(x["id"])]   # reviewer B: a «cut cut» / dropped piece never comes back


CARRY_KEYS = ("forbid",)


def write_edl(J, segs):
    """transcript/cuts.json + review/cuts.authored.json from the authored segments. E113 (google-flow-jessica 2026-11-09): a re-cut (`--from cut`)
    wrote {"segments"} only and lost «forbid», so skool-edges brought back the off-mic run a repair had forbidden (part2 1270-1285 «thank you ×4»).
    The keys in CARRY_KEYS (only «forbid»: reviewer A, stale notes like «source» or «_d5_tail_hold» never ride into a fresh cut) go back into the new one."""
    keys = {}
    try:
        keys = {k: v for k, v in json.load(open(J / "transcript/cuts.json")).items() if k in CARRY_KEYS}
    except Exception:
        pass
    (J / "review").mkdir(exist_ok=True)
    json.dump(dict(keys, segments=segs), open(J / "transcript/cuts.json", "w"), indent=1)
    json.dump(dict(keys, segments=segs), open(J / "review/cuts.authored.json", "w"), indent=1)
    # reviewer B: a carried «forbid» span that the NEW cut keeps speech in is cut back out by skool-edges (non-`keep` segments): said, never silent
    return [f"forbid {c} {a:.2f}-{b:.2f} overlaps kept S{k} «{g.get('transcript', '')[:50]}»: skool-edges will cut it back out; remove that forbid span if the new cut means to keep it"
            for c, a, b in keys.get("forbid", []) for k, g in enumerate(segs)
            if Path(g["clip"]).name == Path(c).name and float(g["start"]) < float(b) and float(g["end"]) > float(a)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--brief", default=None, help="a text file with her notes for THIS video (what must stay, what to show)")
    ap.add_argument("--model", default="opus")
    ap.add_argument("--review-model", default=None)
    ap.add_argument("--lane", default="screen", choices=["screen", "talk"])
    ap.add_argument("--target-min", default="5-9")
    ap.add_argument("--max-cards", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    J = job_dir(a.job)
    log = Log(J)
    brief = Path(a.brief).read_text().strip() if a.brief else (J / "brief.md").read_text().strip() if (J / "brief.md").exists() else ""

    rn = J / "review/reviewer-notes.md"
    if rn.exists() and rn.read_text().strip():                    # the two-reviewer loop writes the editors' BLOCKING FIXES here: they are her notes for the next cut
        brief = (brief + "\n\nEDITOR NOTES FROM THE LAST REVIEW ROUND (apply them: they are blocking):\n" + rn.read_text().strip()).strip()
    words, order, _ = load_words(J)
    global _WORDS
    _WORDS = words
    skip = abandoned_index(words)
    sents = sentences(words, order, skip)
    try:                                                   # FACE / SCREEN per sentence from the screen track (skool_track.py, measured beside the transcription)
        from skool_track import face_spans, face_frac
        fsp = {c: face_spans(J, c) for c in order}
        for x in sents:
            x["face"] = face_frac(fsp.get(x["clip"]), x["t0"], x["t1"]) >= 0.6
        log(f"screen track: {sum(1 for x in sents if x['face'])} of {len(sents)} sentences on her full-screen face")
    except Exception as e:
        log(f"screen track not read ({str(e)[:80]}): no FACE tags")
    forced = {}                                            # her "cut cut" marker (said right after a mistake, then a pause, then the line again): the bad take is deleted deterministically
    for x in sents:
        ws_ = words[x["clip"]]
        mk = [k for k in range(x["i0"], x["i1"]) if k not in skip.get(x["clip"], set()) and norm_word(ws_[k]["w"]) == "cut" and norm_word(ws_[k + 1]["w"]) == "cut" and ws_[k + 1]["start"] - ws_[k]["end"] < 0.7]
        if not mk:
            continue
        last = mk[-1] + 1
        if last >= x["i1"]:                                # nothing after the marker in this sentence: the whole sentence is the bad take (and the marker)
            x["dropped"] = "cut cut"
            if last - x["i0"] <= 1 and x["id"] > 0 and sents[x["id"] - 1]["clip"] == x["clip"] and x["t0"] - sents[x["id"] - 1]["t1"] < 6:
                sents[x["id"] - 1]["dropped"] = "cut cut (bad take before the marker)"       # the marker stands alone after a pause: the sentence before it is the mistake
        else:
            forced[x["id"]] = [(x["i0"], last, "cut cut marker")]
    play, unres, _usd = playback.ensure(J, log)            # C2: read from the RAW before any take is decided, transcript/samples.json written first
    if unres:
        for e in unres:
            log(f"BLOCKER PLAYBACK unresolved {e['clip']} {e['start']:.2f}-{e['end']:.2f} «{e['text'][:60]}»: {e.get('cause')} (review/playback.json)")
        print(f"[skool-cut] STOP: {len(unres)} playback span(s) unresolved: {unres[0].get('cause')}. Fix: "
              "`uv run workflows/playback.py <job> --reread`, or a person who read the raw adds a transcript/samples.json span "
              '{"class": "playback", "by": "hand", "status": "confirmed" | "rejected", "clip", "start", "end"} (kept on every re-run)')
        sys.exit(2)
    misplay = playback.mistakes(J, json.load(open(J / "transcript/words.json")))
    for x in sents:                                        # the WORDS decide (a sentence joined across a pause can hold her words and a sample)
        x["playback"] = playback.words_inside(play, x["clip"], words[x["clip"]][x["i0"]:x["i1"] + 1])
        x["voice"] = playback.voice_at(J, x["clip"], (x["t0"] + x["t1"]) / 2) if x["playback"] else None
        for (mc, ms), why in misplay.items():
            sp = {mc: [(a_, b_) for a_, b_ in play.get(mc, []) if abs(a_ - ms) < 0.05]}
            if x["playback"] and playback.words_inside(sp, x["clip"], words[x["clip"]][x["i0"]:x["i1"] + 1]):
                x["dropped"] = f"a demo sample she played by mistake: {why}"
                log(f"playback: S{x['id']} dropped, {why}")
    if any(x["playback"] for x in sents):
        log(f"playback: {sum(1 for x in sents if x['playback'])} sentence(s) are demo samples she plays: never a retake, never line-edited")
    clusters = cluster_retakes(sents)
    for c in clusters:
        sents[c["winner"]]["n_takes"] = len(c["ids"])
    log(f"{len(sents)} sentences, {len(clusters)} retake clusters ({sum(len(c['ids']) - 1 for c in clusters)} takes dropped)")
    for s in sents:                                        # a stranded fragment (1-2 words, no end punctuation, not in a cluster) is noise
        prev = sents[s["id"] - 1] if s["id"] > 0 else None
        isolated = prev is None or prev["clip"] != s["clip"] or s["t0"] - prev["t1"] > 1.5
        if not s.get("cluster") and not s.get("playback") and isolated and len(s["tok"]) <= 2 and not s["text"].rstrip().endswith((".", "?", "!")) and s["dur"] < 1.2:
            s["dropped"] = "fragment"

    st = None if a.force else stamp(J, "cut-editorial")
    tighten_future = None
    if st:
        log("editorial: resumed from stamp")
        ed, review, cost = st["editorial"], st["review"], st["cost"]
    else:
        ed, c1 = editorial(sents, brief, a.model, a.target_min, a.max_cards, log, J)
        keep = list(ed["keep"])
        protected = {i for v in ed.get("required", {}).values() for i in (v if isinstance(v, list) else [])
                     if isinstance(i, int)} | {c["spoken"] for c in ed.get("chapters", []) if c.get("spoken") is not None}
        # the LINE EDIT (tighten) runs BESIDE the fresh-eyes read, both from the editorial keep list (2026-10-15, the 10-minute lane: ~30 s saved per job).
        # A sentence fresh-eyes adds afterwards is simply untightened (the read-back's restart detector covers it); one it drops just loses its deletions.
        if not (None if a.force else stamp(J, "cut-tighten")):
            from concurrent.futures import ThreadPoolExecutor
            tighten_future = ThreadPoolExecutor(1).submit(tighten, sents, list(keep), words, brief, a.model, log, J)
        rv, c2 = fresh_eyes(sents, keep, a.review_model or a.model, log, J, brief, protected)
        applied = []
        for p in rv.get("problems", []):
            act, tid = p.get("action"), p.get("id")
            if act == "drop" and isinstance(tid, int) and tid in keep and tid not in protected:
                keep.remove(tid); applied.append(f"drop S{tid}: {p.get('issue')}")
            elif act == "add" and isinstance(tid, int) and 0 <= tid < len(sents) and tid not in keep and sents[tid].get("retake_of") is None:
                keep.append(tid); applied.append(f"add S{tid}: {p.get('issue')}")
        keep = sorted(set(keep))
        review = {"verdict": rv.get("verdict"), "problems": rv.get("problems", []), "applied": applied}
        ed["keep"] = keep
        cost = round(c1 + c2, 3)
        stamp(J, "cut-editorial", {"editorial": ed, "review": review, "cost": cost})
    keep = ed["keep"]
    # a moment the brief demands whole: every sentence between its first and last id stays (retake losers inside it too: a laugh is not a retake)
    for k, v in ed.get("required", {}).items():
        ids = sorted(i for i in (v if isinstance(v, list) else []) if isinstance(i, int) and 0 <= i < len(sents))
        if len(ids) >= 2 and ids[-1] - ids[0] <= 14 and sents[ids[-1]]["t1"] - sents[ids[0]]["t0"] <= 45 and sents[ids[0]]["clip"] == sents[ids[-1]]["clip"]:
            hi = ids[-1]
            while hi + 1 < len(sents) and sents[hi + 1]["clip"] == sents[hi]["clip"] and len(sents[hi + 1]["tok"]) <= 6 and sents[hi + 1]["t0"] - sents[hi]["t1"] < 5.0:
                hi += 1                                    # the REACTION TAIL: short sentences right after the incident (her laugh, "oh dude", the restart) belong to it
            span = set(range(ids[0], hi + 1))
            for i in sorted(span):
                if i not in ids and sents[i].get("retake_of") in span:
                    continue                               # a false start whose clean retake is also inside the span: the retake stays, the stumble goes
                sents[i].pop("retake_of", None)
                if i not in keep:
                    keep.append(i)
    keep = sorted(set(keep))
    ed["keep"] = keep
    # LINE EDIT: stutters, restarts, repeated statements, filler INSIDE the kept sentences (her note 2026-10-14: "repeats and phrases that should have been cut"),
    # then a second fresh-eyes read of the tightened text (drops only)
    tt = None if a.force else stamp(J, "cut-tighten")
    if tt:
        log("tighten: resumed from stamp")
        dels_raw, rej, review2, c3 = tt["dels"], tt["rejected"], tt["review2"], tt["cost"]
    else:
        dl, rej, c3 = tighten_future.result() if tighten_future else tighten(sents, keep, words, brief, a.model, log, J)
        dl = {k: v for k, v in dl.items() if k in set(keep)}
        dels_raw = {str(k): v for k, v in dl.items()}
        W_ = words
        card_at = {}
        for c in ed.get("chapters", []):
            if isinstance(c.get("first"), int):
                nx = next((i for i in keep if i >= c["first"]), None)
                if nx is not None:
                    card_at.setdefault(nx, c["title"])
        kept_ids = [i for i in keep if kept_words(sents, i, dl)]
        kept_txt = "\n".join((f"=== CARD «{card_at[i]}» ===\n" if i in card_at else "") + f"[{i}] {text_of(sents, i, dl, W_)}" for i in kept_ids)
        kset = set(kept_ids)
        cands2 = "\n".join(f"[{x['id']}] {x['text']}{like_hint(x)}" for x in sents if x["id"] not in kset and x.get("retake_of") is None and not x.get("dropped"))[:40000]
        rp = REVIEW_PROMPT.format(kept=kept_txt, cands=cands2 or "(none)", brief=brief or "(none)", protected=sorted(protected_ids(ed)) or "none")
        rv2, c4 = claude_json(rp, model=a.review_model or a.model, budget=3.0, log=J / "review/claude-fresh-eyes2.txt")
        review2 = {"verdict": rv2.get("verdict"), "problems": rv2.get("problems", []), "applied": [], "added": [], "moves": {}}
        for pr in rv2.get("problems", []):
            act, tid = pr.get("action"), pr.get("id")
            if act == "undo_edit" and isinstance(tid, int) and str(tid) in dels_raw:
                dels_raw.pop(str(tid)); review2.setdefault("undone", []).append(tid)
            elif act == "drop" and isinstance(tid, int) and tid in keep and tid not in protected_ids(ed):
                review2["applied"].append(tid)
            elif act == "add" and isinstance(tid, int) and 0 <= tid < len(sents) and tid not in keep and sents[tid].get("retake_of") is None:
                review2["added"].append(tid)
            elif act == "move_card" and isinstance(tid, int) and tid in kset and pr.get("card"):
                review2["moves"][str(pr["card"])] = tid
        c3 = round(c3 + c4, 3)
        stamp(J, "cut-tighten", {"dels": dels_raw, "rejected": rej, "review2": review2, "cost": c3})
    dels = {int(k): [tuple(x) for x in v] for k, v in dels_raw.items()}
    for sid_, v_ in forced.items():
        dels.setdefault(sid_, []).extend(v_)
    if rn.exists():                                        # `keep: <words>` lines: the sentence holding those words stays, and no line edit may delete any of them
        for line in rn.read_text().splitlines():
            if not line.lower().startswith("keep:"):
                continue
            P = [norm_word(x) for x in line[5:].split() if norm_word(x)]
            found = False
            sid_of = {}
            for x in sents:
                for k in range(x["i0"], x["i1"] + 1):
                    sid_of[(x["clip"], k)] = x["id"]
            for clip, ws_ in words.items():                    # over the raw word stream: a phrase can span two sentences (a 1 s pause splits them)
                toks = [norm_word(w_["w"]) for w_ in ws_]
                for j in range(len(toks) - len(P) + 1):
                    if toks[j:j + len(P)] != P:
                        continue
                    found = True
                    for k in range(j, j + len(P)):
                        sid = sid_of.get((clip, k))
                        if sid is None:
                            continue
                        if sid not in keep and sents[sid].get("retake_of") is None:
                            keep.append(sid); log(f"note keep «{' '.join(P)}»: S{sid} added to the cut")
                        if sid in dels:
                            dels[sid] = [d for d in dels[sid] if d[1] < j or d[0] > j + len(P) - 1]
                            if not dels[sid]:
                                dels.pop(sid)
            if not found:
                log(f"note keep «{' '.join(P)}»: not found")
        keep = sorted(set(keep))
    for x in sents:                                        # a LIVE DEMO keeps its key steps whatever the editor thought (her 2026-10-15 "you cut ... when I show how to make the flow live")
        if x["id"] not in keep and must_keep_step(x):
            keep.append(x["id"]); log(f"step kept: S{x['id']} «{x['text'][:60]}»")
    keep = sorted(set(keep))
    if rn.exists():                                        # `cut: <words> >> <the words that follow them>` lines of the reviewers' notes: deterministic word deletions at a real pause
        for line in rn.read_text().splitlines():
            if not line.lower().startswith("cut:"):
                continue
            ph, _, ctx = line[4:].partition(">>")
            P = [norm_word(x) for x in ph.split() if norm_word(x)]; C = [norm_word(x) for x in ctx.split() if norm_word(x)]
            flat = [(i, k) for i in keep for k in kept_words(sents, i, dels)]
            hit = None
            for j in range(len(flat) - len(P) - len(C) + 1):
                seq = [norm_word(W_k["w"]) for W_k in (words_by_clip_(sents, i, k) for i, k in flat[j:j + len(P) + len(C)])]
                if seq == P + C and all(flat[j + q][0] == flat[j][0] or True for q in range(len(P))):
                    hit = flat[j:j + len(P)]; break
            if not hit:
                log(f"note cut «{ph.strip()}»: not found in the kept text"); continue
            for sid in sorted({i for i, _ in hit}):
                ks = [k for i, k in hit if i == sid]
                a_, b_ = min(ks), max(ks)
                ws_ = words[sents[sid]["clip"]]
                ok_a = a_ == sents[sid]["i0"] or ws_[a_]["start"] - ws_[a_ - 1]["end"] >= 0.25
                ok_b = b_ == sents[sid]["i1"] or ws_[b_ + 1]["start"] - ws_[b_]["end"] >= 0.25
                if ok_a and ok_b:
                    dels.setdefault(sid, []).append((a_, b_, "reviewers' note: " + ph.strip())); log(f"note cut «{ph.strip()}» applied in S{sid}")
                else:
                    log(f"note cut «{ph.strip()}» skipped in S{sid}: no pause at its edge")
    keep = sorted(set([i for i in keep if i not in set(review2.get("applied", []))] + list(review2.get("added", []))))
    keep = [i for i in keep if kept_words(sents, i, dels)]
    tails = keep_tails(sents, keep, lambda j: kept_words(sents, j, dels))
    if tails:                                              # E113 (reviewer A): the end of a kept sentence, said after a pause, is kept with it in code, never on a hint
        log("cut: kept the end of a sentence said after a pause: " + "; ".join(f"S{j} «{sents[j]['text'][:40]}» with S{sents[j]['cont_of']}" for j in tails))
        keep = sorted(set(keep) | set(tails))
    for c in ed.get("chapters", []):                       # a card the reviewer found misplaced moves to where its section really begins
        mv = review2.get("moves", {}).get(c.get("title"))
        if isinstance(mv, int):
            c["first"] = mv
    if rn.exists():                                        # `card: <title> = <words the section starts with>` lines of the reviewers' notes pin a card to its sentence
        for line in rn.read_text().splitlines():
            if line.lower().startswith("card:") and "=" in line:
                ttl, _, ph = line[5:].partition("=")
                key = " ".join(norm_word(x) for x in ph.split())
                hit = next((x["id"] for x in sents if key and key in " ".join(norm_word(y) for y in x["text"].split()) and x["id"] in set(keep)), None)
                for c in ed.get("chapters", []):
                    if hit is not None and c.get("title", "").strip().lower() == ttl.strip().lower():
                        c["first"] = hit
                        log(f"card «{c['title']}» pinned to S{hit} by the reviewers' notes")
    ed["keep"] = keep
    cost = round(cost + c3, 3)
    review = dict(review)
    review["problems"] = list(review.get("problems", [])) + list(review2.get("problems", []))
    review["applied"] = list(review.get("applied", [])) + [f"line edit: delete words {a_}-{b_} of S{k}: {why}" for k, v in dels.items() for a_, b_, why in v] + \
        [f"drop S{i} (second read)" for i in review2.get("applied", [])] + [f"add S{i} (second read)" for i in review2.get("added", [])] + \
        [f"move card «{k}» to S{v}" for k, v in review2.get("moves", {}).items()]
    chapters = []
    for c in ed.get("chapters", []):
        if isinstance(c.get("first"), int):
            nxt = next((i for i in keep if i >= c["first"]), None)
            if nxt is not None:
                c["first"] = nxt; chapters.append(c)
    chapters = [c for c in chapters if keep and c["first"] != keep[0]]        # a card BEFORE the first sentence is the opening, not a chapter (it crashed the finish with a negative trim on a fresh job)
    chapters = chapters[: a.max_cards]
    long_t = [c for c in chapters if len(c["title"].split()) > 3 or len(c["title"]) > 24]
    if long_t:                                             # her note 2026-10-14: chapters are SHORT and punchy: one cheap call shortens what the editor wrote long
        short, _ = claude_json("Shorten each chapter title of a video to 1-3 punchy words, YouTube-chapter style (keep the meaning, no sentence, title case). "
                               "Answer ONE JSON object: {\"titles\": [\"...\"]} in the same order.\n" + json.dumps([c["title"] for c in long_t]), model="sonnet", budget=0.5)
        for c, t in zip(long_t, short.get("titles", [])):
            if isinstance(t, str) and 0 < len(t.split()) <= 3:
                c["title"] = t.strip()
    for c in chapters:
        if c.get("spoken") is not None and c["spoken"] not in keep:
            keep = sorted(set(keep) | {c["spoken"]})
    if len(chapters) == 0:
        pass

    # VAD windows: re-hear the kept sentences beside them
    blockers = []
    dropped_vad = []
    wins, _ = vad_windows(J, log)
    for sid in list(keep):
        s = sents[sid]
        near = [w for w in wins if (w[0] in (None, s["clip"])) and w[2] > s["t0"] - 4 and w[1] < s["t1"] + 4]
        if not near:
            continue
        txt = reheard(J, s["clip"], max(0, s["t0"] - 0.2), s["t1"] + 0.2)
        sim = similar(s["text"], txt)
        log(f"VAD check S{sid} ({s['t0']:.1f}-{s['t1']:.1f}): similarity {sim:.2f}")
        if sim < 0.7:
            keep.remove(sid); dropped_vad.append(sid)
            blockers.append(f"a kept line beside a VAD-dropped window did not match what the slice ASR hears, DROPPED: S{sid} {s['clip']} {s['t0']:.1f}-{s['t1']:.1f}s «{s['text'][:70]}»")
    ed["keep"] = keep

    for x in sents:                                        # C2: a demo sample is never line-edited (its pauses and words are the app's)
        if x.get("playback") and dels.pop(x["id"], None):
            log(f"playback: line edits inside S{x['id']} undone (a demo sample)")
    segs = build_edl(sents, keep, words, chapters, SCREEN_MERGE_GAP if a.lane == "screen" else MERGE_GAP, dels)
    # chapter markers: which segment each card comes before
    sid2seg = {}
    for k, g in enumerate(segs):
        for sid in g["sid"]:
            sid2seg.setdefault(sid, k)                     # a sentence split by the line edit: the card goes before its FIRST piece
    cards = []
    for c in chapters:
        k = sid2seg.get(c["first"])
        if k is None:
            continue
        # a card goes where ITS sentence starts, never at the start of a merged segment that holds earlier sentences (Live Test landed 14 s early, 2026-10-15)
        fs = sents[c["first"]]; fclip = fs["clip"]; ft = words[fclip][fs["i0"]]["start"] if isinstance(words, dict) else None
        if ft is not None:
            k = next((i for i, g in enumerate(segs) if g["clip"] == fclip and g["end"] > ft - 0.05), k)
        sp = sid2seg.get(c["spoken"]) if c.get("spoken") is not None else None
        if sp is not None and (sp != k - 1 or not segs[sp].get("title")):
            sp = None
            for g in segs:
                if g.get("title") and g["sid"][0] == c.get("spoken"):
                    g.pop("title")
        cards.append({"title": c["title"], "before_seg": k, "spoken_seg": sp, "first_sid": c["first"], "first_t": ft, "first_clip": fclip, "spoken_sid": c.get("spoken")})
    (J / "transcript").mkdir(exist_ok=True)
    for x in write_edl(J, segs):
        log("WARN " + x)
    total = sum(s["end"] - s["start"] for s in segs)
    raw_total = sum(c["words"][-1]["end"] for c in json.load(open(J / "transcript/words.json"))["clips"])
    for m in ed.get("missing", []):
        blockers.append(f"NEEDS A RE-RECORD / no clean take: {m}")
    pickups = ed.get("optional_pickups", [])
    report = {"lane": a.lane, "title": (ed.get("title") or "").strip()[:60] or None, "story": ed.get("story"), "segments": len(segs), "cut_length_s": round(total, 1), "raw_speech_s": round(raw_total, 1),
              "cards": cards, "blocks": ed.get("blocks", []), "required": ed.get("required", {}), "review": review, "dropped_vad": dropped_vad,
              "clusters": clusters, "blockers": blockers, "optional_pickups": pickups, "cost_usd": cost}
    json.dump(report, open(J / "review/cut-report.json", "w"), indent=1)
    md = [f"# Cut report: {J.name}", "", f"**Cut length ~{total / 60:.1f} min** from {raw_total / 60:.1f} min of raw speech; {len(segs)} segments; claude cost ${cost}",
          "", "## Story", ed.get("story", ""), "", "## Chapters", *[f"- {c['title']} (before segment {c['before_seg']}{', spoken' if c['spoken_seg'] is not None else ', silent card'})" for c in cards], "",
          "## Required by the brief", *[f"- {k}: S{v}" for k, v in ed.get("required", {}).items()], "",
          "## Cut blocks (why)", *[f"- S{b['ids'][0]}-S{b['ids'][-1]}: {'KEPT' if b.get('kept') else 'cut'}: {b.get('why')}" for b in ed.get("blocks", [])], "",
          f"## Fresh-eyes read: {review.get('verdict')}", *[f"- S{p.get('at')}: {p.get('issue')} → {p.get('action')} {p.get('id') or ''}" for p in review.get("problems", [])],
          "", "## Applied after the read", *[f"- {x}" for x in review.get("applied", [])], "", "## Blockers", *([f"- {b}" for b in blockers] or ["- none"]), "", "## Optional pickups (nice to have, not blockers)", *([f"- {x}" for x in pickups] or ["- none"])]
    (J / "review/cut-report.md").write_text("\n".join(md) + "\n")
    log(f"cut: {len(segs)} segments, {total / 60:.1f} min from {raw_total / 60:.1f} min; cards {[c['title'] for c in cards]}; blockers {len(blockers)}")
    print(f"✓ {J / 'transcript/cuts.json'}  ({len(segs)} segments, {total:.0f} s)")


if __name__ == "__main__":
    main()
