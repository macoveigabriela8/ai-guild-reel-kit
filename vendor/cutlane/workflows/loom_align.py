#!/usr/bin/env python3
"""loom_align.py — which words of Loom's transcript are wrong, decided from the job's OWN transcripts (no model, no network).

Three texts of the same audio: Loom's ASR (read from its transcript editor), the job's cut transcript (outputs/<job>.transcript.json,
WhisperX words remapped onto the cut, transcript-corrections.json applied) and the read-back (review/readback.json, a second ASR pass over
the delivered audio). Loom is aligned against each of the two references separately (difflib on normalised word tokens); an edit to a Loom
span is PROPOSED only where BOTH references say the same thing about it, so a mishear in one reference never rewrites her words, and a
brand or product name is cased the way transcript-corrections.json says. Phrasing is never touched: an edit is a word-level replace,
insert or delete bounded in size (REPLACE_MAX / INSERT_MAX / DELETE_MAX tokens).

    uv run workflows/loom_align.py projects/<job> --loom-text <file-with-loom-transcript>      # dry run: the edit list as JSON

Library use: `plan_edits(loom_text, job_words, readback_words, corrections)` -> list of edits; `apply_edits(tokens, edits)` -> the
expected Loom text after the pass (the proof compares the re-read transcript with it).
"""
import argparse, difflib, json, re, sys
from pathlib import Path

WORD = re.compile(r"\d+(?:\.\d+)+|[A-Za-z0-9][A-Za-z0-9'’]*")   # a decimal number is ONE word («0.573», not «0» «573»: 2026-10-19 the repaired Loom read «0 573»)          # a Loom word span: letters/digits (apostrophes inside); punctuation is its own span
REPLACE_MAX = 8        # tokens on either side of a replace
INSERT_MAX = 24        # a dropped clause (Loom skipped a line of speech) can be long; both references must carry it whole
DELETE_MAX = 3         # Loom heard an extra article / filler
TIMESTAMP = re.compile(r"^\d+:\d\d$")
# her phrasing is never rewritten: an edit whose old AND new words are all function words, fillers, contractions or numbers is a style
# difference between two ASRs («gonna» / «going to», «or» / «a», a dropped «the»), not a mishear
STOP = set("""a an the and or but to of in on at for with by from as is are am was were be been being it its this that these those there here
i you we they he she your our their my me us them him her gonna going wanna want got get uh um hmm oh so yeah yes no okay ok just like
really very then than now one two three four five six seven eight nine ten 1 2 3 4 5 6 7 8 9 10 do does did have has had can could will
would should not don't doesn't didn't can't won't it's i'm you're we're they're that's there's let's what which who how when where why
if because into onto up down out over about also too again""".split())


def _dictionary():
    try:
        return set(w.strip().lower() for w in open("/usr/share/dict/words", encoding="utf-8", errors="ignore"))
    except Exception:
        return None


def plausible(new, corrections, loom_low, words):
    """every new word is one we can vouch for: a digit, a product name from the corrections, a word Loom itself wrote elsewhere, or a
    dictionary word (plural / possessive allowed). Two Whisper passes can share a mishear («DAI» for «the AI»): this keeps it out."""
    vals = {v.lower() for v in corrections.values()}
    for t in new:
        tl = norm(t)
        if not tl or tl.isdigit() or re.fullmatch(r"\d+(?:\.\d+)+", tl) or tl in vals or tl in loom_low or tl in STOP:
            continue
        if words is None:
            continue
        base = tl.replace("'", "")
        if any(c in words for c in (tl, base, tl.rstrip("s"), base[:-2] if base.endswith("es") else base, tl[:-2] if tl.endswith("'s") else tl)):
            continue
        return False
    return True


def norm(w):
    """the comparison key of a word: lower, apostrophes unified, a trailing possessive kept"""
    return w.lower().replace("’", "'").strip("'")


def tokens(text):
    """Loom's transcript text (one phrase per line or the editor's flat text) -> the word tokens Loom would make spans of, timestamps dropped"""
    out = []
    for raw in text.split():
        if TIMESTAMP.match(raw):
            continue
        out.extend(WORD.findall(raw))
    return out


def decimal_edits(loom, job, taken=()):
    """Loom wrote a decimal without its point («0 573») where the job's own transcript has the number whole («0.573»): the digits are IDENTICAL, only the
    point is missing, so the job transcript alone is enough (2026-10-19, the lesson's «number 0 573»). Edits: Loom's digit tokens -> the one decimal token."""
    want = {}
    for t in job:
        if re.fullmatch(r"\d+(?:\.\d+)+", t):
            want.setdefault(tuple(t.split(".")), t)
    free = lambda i, j: not any(i < b and a < j for a, b in taken)
    out, i = [], 0
    while i < len(loom):
        hit = next(((k, v) for k, v in want.items() if tuple(loom[i:i + len(k)]) == k and free(i, i + len(k))), None)
        if hit:
            out.append({"i1": i, "i2": i + len(hit[0]), "old": list(loom[i:i + len(hit[0])]), "new": [hit[1]], "kind": "replace", "src": "decimal"})
            i += len(hit[0]); continue
        i += 1
    return out


def apply_phrases(toks, phrases):
    """multi-word mishears («chat gpt», «n8 n») -> the product name (its own words: «Google Sheet» stays two tokens); matched on
    consecutive whole words, case-insensitive"""
    if not phrases:
        return list(toks)
    keys = sorted(((tuple(norm(x) for x in k.split()), v) for k, v in phrases.items()), key=lambda kv: -len(kv[0]))
    out, i, low = [], 0, [norm(t) for t in toks]
    while i < len(toks):
        for key, val in keys:
            if tuple(low[i:i + len(key)]) == key:
                out.extend(val.split()); i += len(key); break
        else:
            out.append(toks[i]); i += 1
    return out


def ref_tokens(words, corrections, phrases=None):
    """reference word list (strings) -> tokens, with the fixed corrections applied word by word (the job transcript already carries them;
    the read-back does not) and the multi-word phrases folded"""
    out = []
    for w in words:
        # «80%» is read as the words «80 percent»: WORD drops the sign, so Loom's bare «80» used to compare EQUAL and the lesson's
        # «we will go through 80 of the most usual ones» shipped without its percent (2026-10-23)
        for t in WORD.findall(re.sub(r"(\d)\s*%", r"\1 percent", w)):
            fix = corrections.get(t.lower())
            out.append(fix if fix else t)
    return apply_phrases(out, phrases)


def _ops(a, b):
    sm = difflib.SequenceMatcher(a=[norm(x) for x in a], b=[norm(x) for x in b], autojunk=False)
    return sm.get_opcodes()


def _proposals(loom, ref, corrections):
    """{(i1, i2): replacement tokens} for every non-equal span of Loom against one reference, plus the case-only fixes of brand and
    product names inside equal spans (a sentence-initial capital that differs only because Loom punctuates differently is NOT an edit)"""
    props = {}
    for tag, i1, i2, j1, j2 in _ops(loom, ref):
        if tag == "equal":
            for k in range(i2 - i1):
                lw, rw = loom[i1 + k], ref[j1 + k]
                if lw != rw and norm(lw) == norm(rw) and rw.lower() in corrections and corrections[rw.lower()] == rw:
                    props[(i1 + k, i1 + k + 1)] = [rw]            # same word, the brand's casing ("ai" -> "AI", "skool" -> "Skool")
            continue
        props[(i1, i2)] = list(ref[j1:j2])
    return props


def brand_edits(loom, corrections, taken=(), phrases=None):
    """transcript-corrections.json alone, no reference needed: the casing of its single words ("ai" -> "AI", "skool" -> "Skool") and its
    multi-word phrases («chat gpt» -> ChatGPT, «n8 n» -> n8n); her rule 2026-10-15: the product names she says are always caught"""
    edits = []
    free = lambda i, j: not any(i1 < j and i < i2 for i1, i2 in taken)
    keys = sorted(((tuple(norm(x) for x in k.split()), v) for k, v in (phrases or {}).items()), key=lambda kv: -len(kv[0]))
    low = [norm(t) for t in loom]
    i = 0
    while i < len(loom):
        hit = next(((key, val) for key, val in keys if tuple(low[i:i + len(key)]) == key), None)
        if hit and free(i, i + len(hit[0])):
            if [norm(x) for x in loom[i:i + len(hit[0])]] != [norm(x) for x in hit[1].split()] or loom[i:i + len(hit[0])] != hit[1].split():
                edits.append({"i1": i, "i2": i + len(hit[0]), "old": loom[i:i + len(hit[0])], "new": hit[1].split(), "kind": "replace", "src": "brand"})
            i += len(hit[0]); continue
        fix = corrections.get(loom[i].lower())
        if fix and fix != loom[i] and free(i, i + 1):
            edits.append({"i1": i, "i2": i + 1, "old": [loom[i]], "new": [fix], "kind": "replace", "src": "brand"})
        i += 1
    return edits


def plan_edits(loom_text, job_words, readback_words, corrections, phrases=None):
    """the edits both references agree on: [{i1, i2, old: [...], new: [...], kind}], Loom token indices, ascending; plus the fixed
    product-name corrections (single words and phrases), which need no agreement"""
    loom = tokens(loom_text)
    job = ref_tokens(job_words, corrections, phrases)
    rb = ref_tokens(readback_words, corrections, phrases)
    pj, pr = _proposals(loom, job, corrections), _proposals(loom, rb, corrections)
    words = _dictionary(); loom_low = {norm(t) for t in loom}
    edits = []
    for span, new in pj.items():
        other = pr.get(span)
        if other is None or [norm(x) for x in other] != [norm(x) for x in new]:
            continue                                     # the two references disagree (or only one sees a problem): leave her words alone
        i1, i2 = span
        old = loom[i1:i2]
        if all(norm(x) in STOP for x in old) and all(norm(x) in STOP for x in new):
            continue                                     # phrasing / fillers / articles: hers, never rewritten
        if not plausible(new, corrections, loom_low, words):
            continue                                     # a word nobody can vouch for (a shared mishear of the two references)
        n_old, n_new = len(old), len(new)
        if n_old and n_new:
            kind = "replace"
            if n_old > REPLACE_MAX or n_new > REPLACE_MAX:
                continue
        elif n_new:
            kind = "insert"
            if n_new > INSERT_MAX:
                continue
        else:
            kind = "delete"
            if n_old > DELETE_MAX:
                continue
        # keep a sentence-initial capital where the Loom word had one and the reference word is a plain lower-case word
        if kind == "replace" and old[0][:1].isupper() and new[0][:1].islower() and new[0].lower() not in corrections:
            new = [new[0][:1].upper() + new[0][1:]] + list(new[1:])
        edits.append({"i1": i1, "i2": i2, "old": old, "new": list(new), "kind": kind, "src": "agree"})
    edits += decimal_edits(loom, job, [(e["i1"], e["i2"]) for e in edits])
    edits += brand_edits(loom, corrections, [(e["i1"], e["i2"]) for e in edits], phrases)
    edits.sort(key=lambda e: e["i1"])
    return edits


def apply_edits(toks, edits):
    """the token list after the edits (for the expected text the proof compares against)"""
    out, pos = [], 0
    for e in edits:
        out.extend(toks[pos:e["i1"]]); out.extend(e["new"]); pos = e["i2"]
    out.extend(toks[pos:])
    return out


def job_words(job):
    """the cut transcript's words (strings), in order"""
    job = Path(job)
    cands = sorted((job / "outputs").glob("*.transcript.json"))
    if not cands:
        raise SystemExit(f"{job}: no outputs/*.transcript.json")
    d = json.load(open(cands[0]))
    words = d.get("words") or [w for s in d.get("segments", []) for w in s.get("words", [])]
    return [w.get("text") or w.get("word") or w.get("w") or "" for w in words]


def readback_words(job):
    p = Path(job) / "review/readback.json"
    if not p.exists():
        return None
    d = json.load(open(p))
    return [w["w"] for c in d.get("clips", []) for w in c.get("words", [])]


def load_corrections(path=None):
    """the fixed single-word corrections ('auto') of transcript-corrections.json"""
    return _corrections(path).get("auto", {})


def load_phrases(path=None):
    """the fixed multi-word corrections ('phrases') of transcript-corrections.json"""
    return _corrections(path).get("phrases", {})


def _corrections(path=None):
    import os
    p = Path(path or os.environ.get("TRANSCRIPT_CORRECTIONS") or Path(__file__).resolve().parents[1] / "transcript-corrections.json")
    try:
        return json.load(open(p))
    except Exception:
        return {}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job")
    ap.add_argument("--loom-text", required=True, help="a file holding Loom's transcript (the editor's text, timestamps allowed)")
    a = ap.parse_args()
    loom_text = Path(a.loom_text).read_text(encoding="utf-8")
    rb = readback_words(a.job)
    if rb is None:
        raise SystemExit(f"{a.job}: no review/readback.json (the second reference)")
    edits = plan_edits(loom_text, job_words(a.job), rb, load_corrections(), load_phrases())
    print(json.dumps({"edits": edits, "n": len(edits), "after": " ".join(apply_edits(tokens(loom_text), edits))}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()


# ------------------------------------------------------------------ the SPELL CHECK that reads Loom's text on its own (her 2026-10-16: "no spell check done in place")
# plan_edits only fixes what two ASR passes of the SAME audio disagree on, so a mishear both share ("chargeBT", "flood code", "prompt Kishing",
# "a bad front", "many shot printing") stayed in Loom. This pass reads Loom's transcript like an editor: one stripped headless Claude call per
# video, given the transcript as numbered phrases, the job's cut transcript (what she said) and the product dictionary, and answering only
# word-level fixes. Every answer is re-checked here: the old words must be exactly the words in that phrase, the change small, no filler or
# phrasing rewrite, the new word one we can vouch for. Soft: any failure is a note and the other edits still run.
SPELL_PROMPT = """You proof-read a SPEECH-TO-TEXT transcript of a short online-course lesson (an AI / n8n / automation teacher speaking English).
Fix ONLY words the speech recogniser got wrong. Fix: (1) misspelled or non-words ("chargeBT" -> "ChatGPT", "Kishing" -> "caching"),
(2) product and tool names mangled ("flood code" -> "Claude Code", "NAN" -> "n8n"), (3) a real word that is wrong in context because it sounds like
the right one ("a bad front when prompting" -> "prompt", "shot printing" -> "shot prompting", "energy" -> "allergy" when the sentence is about food).
Never change her wording, grammar, filler words, repeats, contractions or punctuation, and never add or remove a whole idea. Each fix is
1 to 3 words replaced by 1 to 3 words. If the reference (what she said, from a second recogniser) or the sentence makes the right word clear, fix it; if you
are not sure, leave it.

Product dictionary (spell and case exactly like this): {dictionary}

REFERENCE (a second recogniser's text of the same audio; it may share some mistakes, use it with the sentence's meaning):
{reference}

TRANSCRIPT TO PROOF-READ, one numbered phrase per line:
{rows}

Answer with ONE JSON object: {{"fixes": [{{"row": <phrase number>, "before": "<the 2 or 3 words written right BEFORE the old words in that phrase, exactly as written; empty only when the old words start the phrase>", "old": "<the exact words as written in that phrase>", "new": "<the corrected words>", "why": "<five words>"}}]}}
An empty list when nothing is wrong."""


AI_TOOLS = {"chatgpt", "claude", "gemini", "deepseek", "grok", "openai", "anthropic", "perplexity", "copilot", "llama", "mistral", "n8n", "zapier", "make", "codex", "grokbot", "webhook", "webhooks", "oauth", "api", "json", "ai", "llm"}


def llm_spell_edits(loom_text, job_words, corrections, phrases=None, model="opus", log=None):
    """-> (edits in plan_edits' format, notes). Needs workflows/skool_common.claude_json (the lane's one headless Claude call)."""
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    from skool_common import claude_json
    lines = [l for l in loom_text.split("\n")]
    toks_by_line, start = [], 0
    for l in lines:
        tk = tokens(l); toks_by_line.append((start, tk)); start += len(tk)
    flat = tokens(loom_text)
    vals = sorted({v for v in corrections.values() if isinstance(v, str) and v and len(v) < 40})
    dictionary = ", ".join(vals[:80])
    rows = "\n".join(f"{i}. {l.strip()}" for i, l in enumerate(lines) if l.strip())
    ref = " ".join(ref_tokens(job_words, corrections, phrases)) if job_words else "(none)"
    obj, cost = claude_json(SPELL_PROMPT.format(dictionary=dictionary, reference=ref[:30000], rows=rows[:60000]), model=model, budget=1.5, log=log)
    words = _dictionary(); loom_low = {norm(t) for t in flat}
    notes, edits, taken = [f"spell check: {len(obj.get('fixes') or [])} proposed (${cost:.2f})"], [], []
    for f in obj.get("fixes") or []:
        try:
            row = int(f["row"]); old = tokens(str(f["old"])); new = tokens(str(f["new"]))
        except Exception:
            continue
        if not (0 <= row < len(lines)) or not old or not new or len(old) > 3 or len(new) > 3:
            continue
        s0, tk = toks_by_line[row]
        n = len(old); hits = []
        for k in range(len(tk) - n + 1):
            if [norm(x) for x in tk[k:k + n]] == [norm(x) for x in old]:
                hits.append(k)
        if not hits:
            notes.append(f"skipped «{f.get('old')}»: not in phrase {row}"); continue
        hit = None
        before = [norm(x) for x in tokens(str(f.get("before") or ""))]
        if len(hits) == 1:
            hit = hits[0]
        elif before:                                                  # the same words twice in one phrase: the words BEFORE decide which (2026-10-19: «read» -> «red» hit the wrong «read»)
            good = [k for k in hits if [norm(x) for x in tk[max(0, k - len(before)):k]] == before]
            hit = good[0] if len(good) == 1 else None
        if hit is None:
            notes.append(f"skipped «{f.get('old')}»: it occurs {len(hits)} times in phrase {row} and «{f.get('before', '')}» does not single one out"); continue
        if [x for x in new] == [x for x in tk[hit:hit + n]]:
            continue
        if all(norm(x) in STOP for x in old) and all(norm(x) in STOP for x in new):
            continue                                                  # fillers / articles are hers
        vals_low = {v.lower() for v in vals} | AI_TOOLS
        def vouched(x):
            xl = norm(x)
            if xl in vals_low or xl.isdigit() or re.fullmatch(r"\d+(?:\.\d+)+", xl):
                return True
            if words is None:
                return True
            for c in (xl, xl[:-3], xl[:-3] + "e", xl[:-2], xl[:-1]):          # caching -> cach+e, tested -> test
                if c and c in words:
                    return True
            return False
        if not all(vouched(x) or plausible([x], corrections, loom_low, words) for x in new):
            notes.append(f"skipped «{' '.join(old)}» -> «{' '.join(new)}»: a word nobody can vouch for"); continue
        i1 = s0 + hit; i2 = i1 + n
        if any(not (i2 <= a or i1 >= b) for a, b in taken):
            continue
        taken.append((i1, i2))
        edits.append({"i1": i1, "i2": i2, "old": list(tk[hit:hit + n]), "new": list(new), "kind": "replace", "why": str(f.get("why", ""))[:60], "src": "spell"})
    edits.sort(key=lambda e: e["i1"])
    return edits, notes


def merge_edits(base, extra):
    """the plan_edits list plus the spell-check edits that do not overlap any of them, ascending"""
    out = list(base)
    for e in extra:
        if all(e["i2"] <= b["i1"] or e["i1"] >= b["i2"] for b in out):
            out.append(e)
    out.sort(key=lambda e: e["i1"])
    return out


# ------------------------------------------------------------------ the MEANING CHECK of the agreement edits (2026-10-17, live: «share link» -> «Sherry link», «n8n» -> «an item»)
# plan_edits trusts two references because they agree, but the job's WhisperX text and the read-back are the SAME kind of recogniser and share
# mishears, so «both agree» can turn a RIGHT Loom word into a wrong one. A stripped headless Claude call reads each proposal in its sentence and
# keeps only those a teacher would really say there. Decisions are cached for the process, so the final proof plans exactly what the passes did.
VETO_PROMPT = """You check word corrections to the SPEECH-TO-TEXT transcript of an online lesson (an AI / n8n / automation teacher, English).
A tool proposes replacing words in Loom's transcript with what two other recognisers heard. ALL of them are machines of the same kind and can share a
mishear, so decide from MEANING. Each row shows the sentence context with the change as  «Loom's words» -> «proposed words».
KEEP a change only when the proposed words are clearly what a teacher would say there (a misspelling, a mangled product name, a word that is wrong in
context, a term written the way it is spelt: JSON, API, URL, n8n, LLC). A spelling fix is not a rewording: keep it. REJECT it when Loom's words already make sense (e.g. «share link» is right, «Sherry link» is a mishear; «n8n» is the tool, «an item» is a
mishear of it; names of tools: n8n, Make, Zapier, Claude, ChatGPT, Unipile, WhatsApp, Gmail, OAuth, API, webhook), when it only rewords, or when you are not sure.

{rows}

Answer with ONE JSON object: {{"keep": [<row numbers to keep>]}}. An empty list when none should be kept."""
_VETO = {}


def veto_edits(loom_text, edits, model="opus", log=None):
    """-> (kept edits, notes). The `agree` and `spell` edits are judged; brand and decimal edits pass. Failure of the call: keep an agree edit only when its
    OLD words are not all real dictionary words (an evident mishear), drop the rest."""
    flat = tokens(loom_text)
    # a fix that only changes capitals («json» -> «JSON», «instantly» -> «Instantly») cannot change the meaning, so it is never judged: the meaning
    # check vetoed every one as «Loom's words make sense there» (2026-10-23, her «transcript spell check on loom not done»)
    case_only = lambda e: bool(e["old"]) and [w.lower() for w in e["old"]] == [w.lower() for w in e["new"]]
    judged = [e for e in edits if e.get("src") in ("agree", "spell") and not case_only(e)]      # the spell check is a second opinion too (2026-10-19: it turned a right «we'll» into «will»)
    notes = []
    if not judged:
        return list(edits), notes
    def key(e):
        return (tuple(e["old"]), tuple(e["new"]), " ".join(flat[max(0, e["i1"] - 6):e["i1"]]), " ".join(flat[e["i2"]:e["i2"] + 6]))
    todo = [e for e in judged if key(e) not in _VETO]
    if todo:
        rows = []
        for n, e in enumerate(todo):
            before = " ".join(flat[max(0, e["i1"] - 14):e["i1"]]); after = " ".join(flat[e["i2"]:e["i2"] + 14])
            rows.append(f"{n}. {before} «{' '.join(e['old']) or '(nothing)'}» -> «{' '.join(e['new']) or '(delete)'}» {after}")
        try:
            import sys as _s
            _s.path.insert(0, str(Path(__file__).resolve().parent))
            from skool_common import claude_json
            obj, cost = claude_json(VETO_PROMPT.format(rows="\n".join(rows)), model=model, budget=1.0, log=log)
            keep = {int(x) for x in (obj.get("keep") or []) if str(x).lstrip("-").isdigit()}
            for n, e in enumerate(todo):
                _VETO[key(e)] = n in keep
            notes.append(f"meaning check: kept {len(keep)} of {len(todo)} agreement edits (${cost:.2f})")
        except Exception as ex:
            words = _dictionary()
            for e in todo:
                evident = words is not None and any(norm(w) not in words and norm(w).rstrip("s") not in words and not norm(w).isdigit() for w in e["old"])
                _VETO[key(e)] = bool(evident)
            notes.append(f"meaning check failed ({str(ex)[:100]}): kept only evident mishears")
    out = []
    for e in edits:
        if e.get("src") in ("agree", "spell") and not case_only(e) and not _VETO.get(key(e), False):
            notes.append(f"vetoed «{' '.join(e['old'])}» -> «{' '.join(e['new'])}» (Loom's words make sense there)")
            continue
        out.append(e)
    return out, notes


# ------------------------------------------------------------------ NEVER UNDO AN EDIT MADE EARLIER IN THE SAME RUN (2026-10-19, live repeat: «read» -> «red», then «red» -> «read» in the next pass)
# the spell check (meaning) and the two references (a shared recogniser) can disagree about one word; whichever edit landed first stands, the reverse is dropped,
# so the passes converge instead of flip-flopping. Process-wide, like the veto cache.
_APPLIED = set()
_MEMORY = [None]          # review/loom-edits-applied.json of the job in hand: the memory outlives the process (2026-10-19: a second RUN flipped «red» back to «read»)


def use_memory(job):
    """load (and from now on append to) the job's list of edits already applied to its Loom, so a LATER run never reverts one either"""
    if not job:
        return
    p = Path(job) / "review/loom-edits-applied.json"
    _MEMORY[0] = p
    try:
        for c, o, n in json.load(open(p)):
            _APPLIED.add((tuple(c), tuple(o), tuple(n)))
    except Exception:
        pass


def add_ctx(edits, flat):
    """each edit gets `ctx`: the 3 Loom words right before it (its LOCATION, so the revert guard protects only that spot)"""
    for e in edits:
        e["ctx"] = [norm(x) for x in flat[max(0, e["i1"] - 3):e["i1"]]]
    return edits


def _pair(e):
    return (tuple(e.get("ctx") or ()), tuple(norm(x) for x in e["old"]), tuple(norm(x) for x in e["new"]))


def note_applied(e):
    pair = _pair(e)
    _APPLIED.add(pair)
    if _MEMORY[0] is not None:
        try:
            have = {(tuple(c), tuple(o), tuple(n)) for c, o, n in json.load(open(_MEMORY[0]))} if _MEMORY[0].exists() else set()
            have.add(pair)
            _MEMORY[0].write_text(json.dumps(sorted([list(c), list(a), list(b)] for c, a, b in have), ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass


def drop_reversals(edits):
    """-> (edits without any that reverses an applied edit, notes)"""
    kept, notes = [], []
    for e in edits:
        if (tuple(e.get("ctx") or ()), tuple(norm(x) for x in e["new"]), tuple(norm(x) for x in e["old"])) in _APPLIED:
            notes.append(f"kept «{' '.join(e['old'])}»: not reverting «{' '.join(e['new'])}» -> «{' '.join(e['old'])}» done earlier in this run")
            continue
        kept.append(e)
    return kept, notes
