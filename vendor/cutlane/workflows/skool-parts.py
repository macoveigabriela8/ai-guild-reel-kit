#!/usr/bin/env python3
# /// script
# dependencies = ["pillow", "numpy", "playwright==1.64.0"]
# ///
"""skool-parts.py: PART CARDS by themselves (E102, her 2026-10-26: «make part cards happen from the right-click, no hand work, no chat phrase»).

    uv run workflows/skool-parts.py <job> [--doc <file>] [--storyboard] [--dry] [--force]

WHAT: when her kept speech walks through N named parts (the 6 prompt parts, 4 settings, 3 steps of a method), each part gets ONE white card (render_element, locked look: the part's
name, a violet k/N pill, 1-3 keyword rows that land on the word she says and stay) while she explains it. The look is locked (her «current aspect is ok»); this file decides the
three things that make a card right or wrong: WHEN it opens, stays and closes (her explanation of the part, in KEPT speech), WHERE it sits (measured on the real frames), WHAT it says.

TRIGGER (no button, no phrase): a source doc selected with the raw in Finder (`--resource`: .docx / .md / .txt, saved to review/parts-doc.txt) whose headings / numbered items are
the parts she then walks through; OR, with no doc selected, the Doc of her Drive «AI Guild» folder named like the lesson (read-only: a list and an export), else the plan list she announces in the intro (review/step-overlays.json `plan` with >= 3 items) that she then walks through
(every row is then her own words, `said:`). Neither = nothing happens, the lane is unchanged. A doc is never fetched or guessed.

HOW (every step is code except the two Claude calls):
  1. kept sentences (words.json x cuts.json); ONE sonnet call reads doc + kept speech and returns per part: the explanation window (sentence from/to), EMPHASISE or COMPLEMENT
     (her words vs the doc's key aspects, judged per part, stated in `why`) and 1-3 rows {label, src, land}; nothing here is trusted:
  2. validation: the name is a doc heading / announced item AND she says it; each row's `src` is a line of the doc or `said:` words found in her kept speech; the landing word is
     LOCATED in words.json (never guessed), in kept speech, rows >= 1.0 s apart, the last row stays >= 2.0 s, < 3 s of explanation = 1 row; a doc example that contradicts her is
     the model's to refuse and the reviewer's to catch;
  3. placement by measurement: the quietest free rectangle of the page (ink map of 4 real frames, her camera window + 48 px excluded, nothing under the 230 px app header), one
     position shared by every card when one fits, else one per card; the same gates as the hand version (`skool-steps.element_problems`, face overlap); a card that cannot pass is
     DROPPED, never forced, never a stop;
  4. `skool-storyboard.py` (real frames + real renders, holds, face-in-composite), then a headless designer reviewer agent (>= 7.5 per screen, 2 rounds, fixes at the source: re-plan
     the part / move the card / drop the row; what still scores under 7.5 is dropped). No stop for her; `--storyboard` or «storyboard» in her spoken notes stops before the render.
Result: element rows in `review/step-overlays.json` (`auto_parts: true`; a hand-made element row means the hand file wins and nothing is touched), `review/parts.json`.
"""
import argparse, hashlib, importlib.util, json, os, re, subprocess, sys, tempfile, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))

PARTS_VERSION = 1
MIN_PARTS, MAX_ROWS = 3, 3
HOLD_ROW, HOLD_LAST, THIN_S = 1.0, 2.0, 3.0     # = skool-storyboard's holds; a part explained < THIN_S s of kept speech gets one row
MAX_CARD_S = 150                                # skool-steps.load drops longer cards (a tour, not a part)
SCORE_MIN, ROUNDS, BUDGET_S = 7.5, 2, 14 * 60   # the designer reviewer: per-screen floor, rounds, wall-clock cap of the whole review loop
PRIOR = (288, 344)                              # where the hand version put the card (a tie-break, never a requirement)
DOC_SUFFIX = (".docx", ".md", ".txt", ".rtf", ".doc")
_SS = {}
DIRECTION = [""]           # her notes / brief of the job being planned (build_cards checks a `note:` source against it)


def ss():
    if "m" not in _SS:
        sp = importlib.util.spec_from_file_location("skool_steps", ROOT / "workflows" / "skool-steps.py")
        m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); _SS["m"] = m
    return _SS["m"]


def _n(t):
    return re.sub(r"[^a-z0-9]", "", str(t).lower())


def _stem(w):
    w = _n(w)
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def _norm_line(t):
    return " ".join(ss()._doc_norm(t))


# ---------------------------------------------------------------- the doc
def _docx_text(p):
    """.docx -> text, headings as «## », list items as «- » (zip + XML, no dependency)"""
    import xml.etree.ElementTree as ET
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    W = "{%s}" % ns["w"]
    with zipfile.ZipFile(p) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    out = []
    for para in root.iter(W + "p"):
        txt = ""
        for el in para.iter():
            if el.tag == W + "t":
                txt += el.text or ""
            elif el.tag == W + "tab":
                txt += " "
            elif el.tag == W + "br":
                txt += "\n"
        txt = txt.strip()
        if not txt:
            continue
        st = para.find("w:pPr/w:pStyle", ns)
        style = (st.get(W + "val") if st is not None else "") or ""
        if re.match(r"(?i)^(heading|title)", style):
            txt = "## " + txt
        elif para.find("w:pPr/w:numPr", ns) is not None or re.match(r"(?i)^list", style):
            txt = "- " + txt
        out.append(txt)
    return "\n".join(out)


def read_doc(path):
    p = Path(path).expanduser()
    suf = p.suffix.lower()
    if suf == ".docx":
        return _docx_text(p)
    if suf in (".md", ".txt"):
        return p.read_text(errors="ignore")
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    return r.stdout if r.returncode == 0 else ""


def pick_selected(texts, hint, note):
    """several docs selected in one edit (a framework doc for the cards, a prompts doc for the lesson resource...): the cards' doc is the one whose headings are the parts she announced (+ the one her
    note names by its file name); the others stay resources only. texts = [(name, text)] -> index | None"""
    best, idx = 0.0, None
    hs = {_stem(w) for h in hint for w in str(h).split()}
    nn = {_stem(w) for w in re.findall(r"[a-z0-9]+", note.lower())}
    for i, (name, text) in enumerate(texts):
        heads = doc_headings(text)
        if len(heads) < MIN_PARTS:
            continue
        sc = len([h for h in heads if any(_stem(w) in hs for w in h["name"].split())]) + 0.5
        stem_words = {_stem(w) for w in re.findall(r"[a-z0-9]+", Path(name).stem.lower()) if len(w) > 3}
        if stem_words and stem_words <= nn:
            sc += 5
        if sc > best:
            best, idx = sc, i
    return idx


def find_doc(J, docs=(), hint=(), note=""):
    """-> (text, source name): a doc given with this run (--doc / --resource; of several, the one for the cards: pick_selected), else the one saved by an earlier run of this job. Saved to
    review/parts-doc.txt so the gates read the same text."""
    J = Path(J)
    got = []
    for d in docs or ():
        p = Path(str(d)).expanduser()
        if p.is_file() and p.suffix.lower() in DOC_SUFFIX:
            try:
                t = read_doc(p)
            except Exception:
                continue
            if t.strip():
                got.append((p.name, t))
    if got:
        i = pick_selected(got, hint, note) if len(got) > 1 else 0
        if i is None:
            i = 0 if len(got) == 1 else None
        if i is not None:
            name, t = got[i]
            (J / "review").mkdir(exist_ok=True)
            (J / "review" / "parts-doc.txt").write_text(t)
            (J / "review" / "parts-doc-source.txt").write_text(name + "\n")
            return t, name
    f = J / "review" / "parts-doc.txt"
    if f.exists() and f.read_text().strip():
        s = J / "review" / "parts-doc-source.txt"
        return f.read_text(), (s.read_text().strip() if s.exists() else "parts-doc.txt")
    return "", ""


DRIVE_FOLDER = "1a_q_WtKxCBeQG6w3vu9n9svnOlZbS7wo"         # her Drive folder «AI Guild» (lesson_doc.FOLDER_ID): the lesson's doc lives here, named exactly as the lesson
GDOC = "application/vnd.google-apps.document"
_STOP = {"the", "a", "an", "of", "and", "to", "for", "in", "on", "your", "my", "our", "doc", "document", "copy"}


def lesson_names(J):
    """the names the lesson goes by: her note's «the lesson is called X», the editorial title, the job's own name"""
    J = Path(J)
    out = []
    for f, k in (("review/editor-notes.json", "lesson"), ("review/cut-report.json", "title")):
        try:
            v = json.load(open(J / f)).get(k)
            if v:
                out.append(str(v))
        except Exception:
            pass
    out.append(J.name.replace("-", " ").replace("_", " "))
    return out


def pick_doc(files, names):
    """the one Google Doc of the folder named like the lesson: every content word of a lesson name is in the doc's name (>= 2 words, or the whole name); the best match wins, a tie between two
    different docs is no match (nothing is guessed). -> (file, name) | None"""
    def words(t):
        return {_stem(w) for w in re.findall(r"[a-z0-9]+", str(t).lower()) if w not in _STOP}
    best, tie = (0.0, None, ""), False
    for f in files:
        if f.get("mimeType") != GDOC or "(candidate)" in f.get("name", ""):
            continue
        fw = words(f["name"])
        for nm in names:
            nw = words(nm)
            if len(nw) < 2 and not (nw and nw == fw):
                continue
            sc = len(nw & fw) / len(nw) if nw else 0.0
            if sc >= 0.99 and nw == fw:
                sc += 1.0                                    # the exact name beats a longer one that merely contains it
            if sc > best[0] + 1e-9:
                best, tie = (sc, f, nm), False
            elif abs(sc - best[0]) < 1e-9 and best[1] is not None and f["id"] != best[1]["id"]:
                tie = True
    return (best[1], best[2]) if best[1] is not None and best[0] >= 0.99 and not tie else None


def drive_fetch(J):
    """--drive-fetch: list her «AI Guild» folder and export the matching Doc as .docx into review/parts-doc.docx. READ-ONLY (a list and an export, like her own tab). exit 0 found, 3 none"""
    sys.path.insert(0, str(ROOT / "workflows"))
    from drive_web import Drive
    with Drive() as d:
        hit = pick_doc(d.ls(DRIVE_FOLDER), lesson_names(J))
        if not hit:
            print("none"); return 3
        f, nm = hit
        (Path(J) / "review").mkdir(exist_ok=True)
        (Path(J) / "review" / "parts-doc.docx").write_bytes(d.export(f["id"], "docx"))
        (Path(J) / "review" / "parts-doc-source.txt").write_text(f"Drive: {f['name']} (matched «{nm}»)\n")
        print("found " + f["name"]); return 0


def drive_doc(J, log):
    """no doc was selected but she announced a list of parts: her lesson doc is usually already in her Drive folder. -> (text, source) or ("", "")"""
    try:
        r = subprocess.run(["uv", "run", "--quiet", str(Path(__file__).resolve()), "--drive-fetch", str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=180)
    except Exception as e:
        log(f"parts: Drive lookup skipped ({type(e).__name__})"); return "", ""
    if r.returncode != 0:
        log("parts: no doc named like the lesson in her AI Guild Drive folder" if r.returncode == 3 else f"parts: Drive lookup failed ({(r.stderr or r.stdout)[-120:].strip()}): her own words only")
        return "", ""
    try:
        text = read_doc(Path(J) / "review" / "parts-doc.docx")
    except Exception:
        return "", ""
    if not text.strip():
        return "", ""
    (Path(J) / "review" / "parts-doc.txt").write_text(text)
    src = (Path(J) / "review" / "parts-doc-source.txt").read_text().strip()
    log(f"parts: the lesson's doc found in her Drive folder: {src}")
    return text, src


def doc_headings(text):
    """the doc's part headings: numbered items («## 1 Subject: Who or what…», «2. Environment») when there are 3 or more, else its markdown headings (never the document's title)
    -> [{"raw": line, "name": «Subject»}]"""
    cand = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or len(s) > 140:
            continue
        md = re.match(r"^(#{1,4})\s+(.*)$", s)
        body = (md.group(2) if md else s).replace("**", "").strip()
        numbered = bool(re.match(r"^\d+[.)]?\s+\S", body))
        if not md and not numbered:
            continue
        nm = re.sub(r"^\d+[.)]?\s*", "", body)
        nm = re.split(r"[:?–—]| - ", nm)[0].strip(" .")
        if not nm or len(nm.split()) > 4:
            continue
        cand.append({"raw": body, "name": nm, "numbered": numbered, "level": len(md.group(1)) if md else 9})
    num = [c for c in cand if c["numbered"]]
    if len(num) >= MIN_PARTS:
        use = num
    else:
        lv = sorted({c["level"] for c in cand})
        use = [c for c in cand if c["level"] != 1 or len(lv) == 1]
    seen, out = set(), []
    for c in use:
        k = _n(c["name"])
        if k and k not in seen:
            seen.add(k); out.append({"raw": c["raw"], "name": c["name"]})
    return out


def doc_lines(text):
    return [re.sub(r"^(#{1,4}\s+|[-*•]\s+|\d+[.)]\s+)", "", l.strip()).replace("**", "").strip() for l in text.splitlines() if l.strip()]


def snap_src(src, doc_norm, lines):
    """a row's `src` must be a line (or part of one) of the doc: exact, else the doc line sharing >= 75 % of its words (the model paraphrased a little) -> the doc's own words or None"""
    if not src:
        return None
    n = _norm_line(src)
    if n and f" {n} " in f" {doc_norm} ":
        return src
    want = set(n.split())
    best, score = None, 0.0
    for l in lines:
        have = set(_norm_line(l).split())
        if want and have:
            j = len(want & have) / len(want | have)
            if j > score:
                best, score = l, j
    return best if best and score >= 0.75 else None


# ---------------------------------------------------------------- her kept speech
def kept_len(segs, clip, a, b):
    return sum(max(0.0, min(b, float(q["end"])) - max(a, float(q["start"]))) for q in segs if q.get("clip", clip) == clip)


def kept_sentences(J):
    S = ss()
    wj = json.load(open(Path(J) / "transcript" / "words.json"))["clips"]
    segs = json.load(open(Path(J) / "transcript" / "cuts.json"))["segments"]
    out = []
    for c in wj:
        ws = [w for w in c["words"] if str(w["w"]).strip() and w.get("start") is not None and w.get("end") is not None]
        ws = [w for w in ws if kept_len(segs, c["clip"], (float(w["start"]) + float(w["end"])) / 2 - 0.01, (float(w["start"]) + float(w["end"])) / 2 + 0.01) > 0.0]
        for s in S.sentences(ws):
            for u in split_run(s):
                out.append({"clip": c["clip"], "t0": float(u[0]["start"]), "t1": float(u[-1]["end"]), "words": u, "text": S.txt(u)})
    return out, segs


GAP_SPLIT, LONG_RUN = 1.2, 28


def split_run(s):
    """a kept «sentence» may run over stretches she dropped (313-519 s in one sentence on ai-prompt-framework: Lighting, Mood and Style inside it): split it where the raw has a gap of
    GAP_SPLIT s or more between two kept words, and after a comma once it is LONG_RUN words long, so the planner can place a part's window exactly"""
    out, cur = [], []
    for w in s:
        if cur and (float(w["start"]) - float(cur[-1]["end"]) >= GAP_SPLIT or (len(cur) >= LONG_RUN and str(cur[-1]["w"]).rstrip().endswith(","))):
            out.append(cur); cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def trim_window(sents, a, b, jump=6.0, frag=3.0):
    """a window must not start (end) with a short kept fragment that is followed (preceded) by a jump in the raw: «Subject.» at 112 s, the explanation at 156 s: the card would open on a
    word of the announcement. -> (a, b)"""
    while a < b and sents[a]["clip"] == sents[a + 1]["clip"] and sents[a + 1]["t0"] - sents[a]["t1"] >= jump and sents[a]["t1"] - sents[a]["t0"] < frag:
        a += 1
    while b > a and sents[b]["clip"] == sents[b - 1]["clip"] and sents[b]["t0"] - sents[b - 1]["t1"] >= jump and sents[b]["t1"] - sents[b]["t0"] < frag:
        b -= 1
    return a, b


def direction(J):
    """HER DIRECTION: what she told the editor, in the notes she speaks on camera (review/editor-notes.md), in the optional note box at the right-click (--brief, kept as review/launch-note.md) and in a brief file (brief.md / BRIEF.md). It wins over every rule below."""
    out = []
    for f in ("review/editor-notes.md", "review/launch-note.md", "brief.md", "BRIEF.md", "review/brief.md"):
        p = Path(J) / f
        if p.exists():
            try:
                out.append(p.read_text(errors="ignore").strip())
            except Exception:
                pass
    return "\n".join(x for x in out if x)[:4000]


NO_CARDS = re.compile(r"\b(no|without|skip|don'?t (?:add|make|want))\s+(?:the\s+)?(?:part\s+|element\s+)?cards?\b", re.I)


def plan_hint(J):
    """the announced list in the intro, as the lane detected it: [labels] (a hint for the planner; with no doc it is the trigger)"""
    f = Path(J) / "review" / "step-overlays.json"
    try:
        for o in json.load(open(f)).get("overlays", []):
            if o.get("kind") == "plan" and len(o.get("items", [])) >= MIN_PARTS:
                return [it["label"] for it in o["items"] if it.get("label")]
    except Exception:
        pass
    return []


# ---------------------------------------------------------------- the planner (ONE sonnet call)
def planner_prompt(doc, heads, sents, hint, feedback=None, direct=""):
    speech = "\n".join(f"[{i}] ({int(s['t0'] // 60)}:{s['t0'] % 60:04.1f}) {s['text'][:320]}" for i, s in enumerate(sents))
    head = ("DOC (her source for the lesson; the part names are its headings):\n" + doc[:14000] + "\n\nDOC HEADINGS (the only part names allowed): " + " | ".join(h["name"] for h in heads) + "\n\n") if doc else \
           ("There is NO doc: the parts are the list she announces in the intro: " + " | ".join(hint) + ". Every row is her own words (`said:`).\n\n")
    if doc and hint:
        head += "The list she announced in the intro (a hint of the parts and their order): " + " | ".join(hint) + "\n\n"
    if direct:
        head = ("HER DIRECTION (the teacher's own notes to the editor: they WIN over every rule below that they contradict; follow them exactly: which parts get a card, what a part's card should show, "
                "what to leave out; a row may cite them with `src: \"note: <her words>\"`):\n" + direct + "\n\n") + head
    p = ("You decide the PART CARDS of a tutorial lesson video. A teacher walks through N NAMED PARTS in turn (the parts of a framework, the settings of a tool, the steps of a method) and explains each one. "
         "While she explains part k the video shows ONE card: the part's name and 1 to 3 short KEYWORD rows that appear on the word she says and stay. You decide WHEN (her explanation of the part), "
         "WHAT the rows say, and which word each row lands on. The code measures where the card sits and checks everything you return; nothing is trusted.\n\n"
         + head + "HER KEPT SPEECH, one numbered sentence per line (raw seconds in brackets):\n" + speech + "\n\n"
         "RULES\n"
         "1. First decide whether she really walks through the parts: at least 3 named parts, each explained in turn, in order. If not, answer {\"parts\": []}. Nothing else is a card.\n"
         "2. `name` = exactly one of the allowed names (the doc heading's name, e.g. «Subject»; with no doc one item of the announced list). Only parts she explains (says the name or clearly explains that part); skip a part she skips.\n"
         "3. `from` / `to` = the first and the last KEPT sentence index of her explanation of THAT part (where she introduces it, to the last sentence about it before the next part or before she moves on). "
         "Windows never overlap and follow her order. The card is on screen for exactly this window, so a card opens when she starts the part and closes when she is done.\n"
         "4. Rows: 1 to 3 per part, in the order she gets to them. `label` = a KEYWORD of 1 to 5 words, at most 30 characters, sentence case, no full stop (never a sentence). "
         "`src` = where the words come from: EITHER an exact line or fragment of the DOC copied character for character, OR `said: ` + the exact words she says (a run of her words copied from the speech above). "
         "`land` = 2 to 4 consecutive words EXACTLY as she says them, copied from the speech, on which the row appears (the row is on screen while she says it, so the word is what the row is about); "
         "`at` = the sentence index where she says `land`.\n"
         "5. EMPHASISE or COMPLEMENT, decided PER PART from her kept words (`mode`, and say which and why in `why`: how many of the doc's aspects of this part she actually names, e.g. «names 2 of 3 aspects»): "
         "if her explanation of the part is THIN or vague, the rows COMPLEMENT it with the doc's most important aspects, each landing on the nearest word she says that is about it; "
         "if she explains the part WELL, the rows EMPHASISE what she says: her own key words and values (`said:` rows) at the moment she says them, the doc only to fix a gap.\n"
         "6. The rows must COMPLEMENT what she says at the landing word, never contradict it: if the doc's example or aspect disagrees with what she says there (she says «medium shot», the doc line says «wide shot first»), do not show it; "
         "show what she says, or another aspect. A row must make sense to a viewer who hears her say `land` at that moment.\n"
         "6b. The first row of a part states WHAT THE PART IS (from the doc: «Main person or object») when she never says in a sentence what it decides; it lands on her introduction of the part. "
         "A part may mix: that row from the doc, the rest her own key words (`said:`).\n"
         "7. A part she explains for less than about 3 seconds of kept speech gets exactly 1 row: the most important thing she SAYS there (her own value). The first row of every part lands within about 3 seconds of the part's first sentence "
         "(a card never shows its name alone for long). Rows land at least 1 second apart, and never in the first or last half second of the window.\n"
         "8. `list_title` = what the list IS in 1 to 3 words, upper case («PROMPT FRAMEWORK», «THE FIVE SETTINGS»), never «THE PLAN».\n"
         "Answer ONE JSON object: {\"list_title\": \"...\", \"parts\": [{\"name\": \"...\", \"from\": <int>, \"to\": <int>, \"mode\": \"emphasise\"|\"complement\", \"why\": \"...\", "
         "\"rows\": [{\"label\": \"...\", \"src\": \"...\", \"land\": \"...\", \"at\": <int>}]}]}")
    if feedback:
        p += ("\n\nA DESIGNER REVIEWED YOUR PREVIOUS ANSWER and found defects in some parts (WHEN / WHERE / WHAT). Fix exactly these, keep every other part as it was, and answer the full JSON again.\n"
              "Your previous answer:\n" + json.dumps(feedback["previous"], ensure_ascii=False) + "\nDefects:\n" + "\n".join(f"- part «{k}»: " + "; ".join(v) for k, v in feedback["defects"].items()))
    return p


# ---------------------------------------------------------------- validation: what the model returned -> cards the gates will accept
def locate(words, land, lo, hi):
    """time of the word(s) `land` in the kept words between [lo, hi]: the whole run, else its first two words, else its longest word; None when she never says it (nothing is guessed)"""
    toks = [_n(x) for x in str(land).split() if _n(x)]
    seq = [(float(w["start"]), _n(w["w"])) for w in words if lo - 0.01 <= float(w["start"]) <= hi + 0.01]
    for k in (len(toks), 2, 1):
        if k < 1 or k > len(toks):
            continue
        sub = toks[:k] if k < len(toks) else toks
        if k == 1:
            sub = [max(toks, key=len)] if toks else []
            if not sub or len(sub[0]) < 4:
                continue
        for i in range(len(seq) - len(sub) + 1):
            if [x[1] for x in seq[i:i + len(sub)]] == sub:
                return seq[i][0]
    return None


def _said_name(word, spoken):
    """she says the part's name: the word itself, or its stem / a longer form of it («light» for «Lighting», «styles» for «Style»)"""
    w = _stem(word)
    return any(w == x or (min(len(w), len(x)) >= 4 and (w.startswith(x) or x.startswith(w))) for x in spoken)


def name_fits(name, n, of):
    S = ss()
    tm = S._meter()
    return S.EL_W - 2 * S.EL_PAD - int(tm.textlength(name, font=S.font(68))) - (int(tm.textlength(f"{n}/{of}", font=S.font(40))) + 48) >= 24


def build_cards(J, obj, sents, segs, doc, heads, hint, log=print):
    """-> (cards, dropped [(name, why)]). A card = the element overlay without its position."""
    doc_norm = _norm_line(doc) if doc else ""
    lines = doc_lines(doc) if doc else []
    allowed = {_n(h["name"]): h["name"] for h in heads} if doc else {_n(l): l for l in hint}
    parts = [p for p in (obj.get("parts") or []) if isinstance(p, dict)]
    parts.sort(key=lambda p: int(p.get("from", 0)) if str(p.get("from", "")).lstrip("-").isdigit() else 10 ** 6)
    dropped, ok = [], []
    for p in parts:
        name0 = str(p.get("name", "")).strip()
        nm = allowed.get(_n(name0)) or next((v for k, v in allowed.items() if k and (k in _n(name0) or _n(name0) in k) and len(_n(name0)) >= 4), None)
        if not nm:
            dropped.append((name0, "its name is not one of the doc's headings / the announced list")); continue
        try:
            a, b = int(p["from"]), int(p["to"])
            assert 0 <= a <= b < len(sents)
            if all(sents[i]["clip"] == sents[a]["clip"] for i in range(a, b + 1)):
                a, b = trim_window(sents, a, b)
        except Exception:
            dropped.append((nm, "no usable explanation window")); continue
        clip = sents[a]["clip"]
        if any(sents[i]["clip"] != clip for i in range(a, b + 1)):
            dropped.append((nm, "its explanation spans two recordings")); continue
        ok.append((nm, p, a, b, clip))
    cards, prev_t1 = [], -1.0
    of = len(ok)
    for idx, (nm, p, a, b, clip) in enumerate(ok):
        t0 = max(sents[a]["t0"] - 0.05, prev_t1 + 0.02)
        t1 = sents[b]["t1"] + 0.3
        nxt = sents[ok[idx + 1][2]]["t0"] - 0.1 if idx + 1 < len(ok) and ok[idx + 1][4] == clip else None
        if nxt is not None:
            t1 = min(t1, nxt)
        if t1 - t0 > MAX_CARD_S or t1 - t0 < 3.0:
            dropped.append((nm, f"its window {t1 - t0:.0f} s is not a part's explanation")); continue
        words = [w for i in range(a, b + 1) for w in sents[i]["words"]]
        said_norm = " ".join(_n(w["w"]) for w in words)
        spoken = {_stem(w["w"]) for w in (w for s in sents if s["clip"] == clip and t0 - 6 <= s["t0"] <= t1 for w in s["words"])}
        if not any(_said_name(x, spoken) for x in nm.split() if len(_n(x)) >= 3):
            dropped.append((nm, "she never says the part's name around its window")); continue
        if not name_fits(nm, len(cards) + 1, of):
            first = nm.split()[0]
            if name_fits(first, len(cards) + 1, of):
                nm = first
            else:
                dropped.append((nm, "its name does not fit beside the n/N pill")); continue
        rows = []
        for r in (p.get("rows") or [])[:MAX_ROWS + 2]:
            lab = re.sub(r"\s+", " ", str(r.get("label", ""))).strip(" .")
            if not 1 <= len(lab.replace(",", " ").split()) <= 5 or len(lab) > 30:
                log(f"parts: «{nm}»: label «{lab}» is not a 1-5 word keyword: row left out"); continue
            src = str(r.get("src", "")).strip()
            if src.lower().startswith("note:"):                # her own direction to the editor is a source she gave
                nn = _norm_line(src[5:])
                if not nn or f" {nn} " not in f" {_norm_line(DIRECTION[0])} ":
                    log(f"parts: «{nm}»: «{lab}» cites her notes but those words are not in them: row left out"); continue
                src = "note: " + src[5:].strip()
            elif src.lower().startswith("said:"):
                said = _norm_line(src[5:])
                if not said or f" {said} " not in f" {' '.join(ss()._doc_norm(' '.join(str(w['w']) for w in words)))} ":
                    log(f"parts: «{nm}»: «{lab}» is marked as her words but is not in her kept speech: row left out"); continue
                src = "said: " + src[5:].strip()
            elif doc:
                src = snap_src(src, doc_norm, lines)
                if not src:
                    log(f"parts: «{nm}»: «{lab}» has no source line in the doc: row left out"); continue
            else:
                log(f"parts: «{nm}»: with no doc every row must be her own words: «{lab}» left out"); continue
            at = r.get("at")
            lo, hi = (sents[int(at)]["t0"], sents[int(at)]["t1"]) if str(at).lstrip("-").isdigit() and 0 <= int(at) < len(sents) and a <= int(at) <= b else (t0, t1)
            tt = locate(words, r.get("land", ""), lo, hi)
            if tt is None:
                tt = locate(words, r.get("land", ""), t0, t1)
            if tt is None:
                log(f"parts: «{nm}»: she never says «{r.get('land')}»: row «{lab}» left out (the landing word is never guessed)"); continue
            rows.append({"t": round(tt - 0.05, 3), "label": lab, "src": src})
        rows.sort(key=lambda r: r["t"])
        keep = []
        for r in rows:                                     # rows >= HOLD_ROW s of KEPT speech apart, never before the card opens, never a repeated label
            if r["t"] < t0 + 0.2 or r["t"] > t1 - 0.5 or any(_n(r["label"]) == _n(k["label"]) for k in keep):
                continue
            if keep and kept_len(segs, clip, keep[-1]["t"], r["t"]) < HOLD_ROW:
                continue
            keep.append(r)
        rows = keep[:MAX_ROWS]
        if kept_len(segs, clip, t0, t1) < THIN_S:
            rows = rows[:1]
        t1_end = t1
        lim = min(t1 + 8.0, nxt if nxt is not None else t1 + 8.0)

        def hold_end(rt):                                  # the card runs on (up to `lim`) until the row has had its 2 s of KEPT speech; None when it cannot
            te = t1
            while kept_len(segs, clip, rt, te) < HOLD_LAST and te < lim:
                te += 0.25
            return te if kept_len(segs, clip, rt, te) >= HOLD_LAST else None
        while rows:
            te = hold_end(rows[-1]["t"])
            if te is None:                                 # the sentence ends too soon after the landing word: the row lands on the nearest earlier word that gives it its hold
                for tc in sorted({float(w["start"]) - 0.05 for w in words if rows[-1]["t"] - 1.6 <= float(w["start"]) - 0.05 < rows[-1]["t"]}, reverse=True):
                    if tc >= t0 + 0.2 and (len(rows) == 1 or kept_len(segs, clip, rows[-2]["t"], tc) >= HOLD_ROW):
                        te = hold_end(tc)
                        if te is not None:
                            rows[-1]["t"] = round(tc, 3); break
            if te is not None:
                t1_end = te; break
            rows.pop()
        if rows and rows[0]["t"] - t0 > 4.0:                # the name alone never stays more than ~3 s: the card opens just before its first row
            t0 = max(t0, rows[0]["t"] - 3.0)
        if not rows:
            dropped.append((nm, "no row survived (a row needs a doc / spoken source, a located landing word and a 2 s hold)")); continue
        cards.append({"clip": clip, "kind": "element", "layout": "element", "n": len(cards) + 1, "of": of, "name": nm, "title": nm, "t0": round(t0, 3), "t1": round(t1_end, 3),
                      "explain": [round(t0, 3), round(t1, 3)], "items": rows, "auto_parts": True, "mode": str(p.get("mode", ""))[:12], "why": str(p.get("why", ""))[:240]})
        prev_t1 = t1_end
    return cards, dropped


# ---------------------------------------------------------------- placement by measurement
def _ink_map(J, clip, t0, t1, segs, tag):
    """union of the ink (text, edges, icons) of 4 real frames of the card's window, on a 4x smaller grid -> bool array [270, 480]"""
    import numpy as np
    from PIL import Image
    times = []
    for i in range(4):
        t = t0 + 0.4 + i * max(0.1, (t1 - t0 - 0.8)) / 3
        for _ in range(40):
            if kept_len(segs, clip, t - 0.05, t + 0.05) > 0.05 or t >= t1:
                break
            t += 0.25
        times.append(min(t, t1 - 0.1))
    ink = None
    for p in ss()._frames(J, clip, times, tag):
        g = np.asarray(Image.open(p).convert("L").resize((480, 270), Image.BOX)).astype(np.int16)
        e = np.zeros_like(g, dtype=bool)
        e[:, 1:] |= np.abs(np.diff(g, axis=1)) > 14
        e[1:, :] |= np.abs(np.diff(g, axis=0)) > 14
        ink = e if ink is None else (ink | e)
    k = 3                                                   # 12 px of air round every mark
    pad = np.pad(ink, k)
    out = np.zeros_like(ink)
    for dy in range(2 * k + 1):
        for dx in range(2 * k + 1):
            out |= pad[dy:dy + ink.shape[0], dx:dx + ink.shape[1]]
    return out


def cost_grid(J, card, segs, avoid=(), log=print):
    """-> (xs, ys, cost[len(ys), len(xs)]): the ink share of the card's rectangle at each position (24 px steps), + the bubble / avoid rectangles as blocked (cost 9), + a small pull to the prior position"""
    import numpy as np
    S = ss()
    cw, ch, _px = S.element_geometry(card)
    ink = _ink_map(J, card["clip"], card["t0"], card["t1"], segs, f"pp{card['n']}")
    ii = np.pad(ink.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    xs = list(range(60, S.W - 60 - cw + 1, 24)); ys = list(range(236, S.H - 60 - ch + 1, 24))
    bub = None
    try:
        bub = S.bubble_rect(J, card["clip"], (card["t0"] + card["t1"]) / 2, span=(card["t0"], card["t1"]))
        if not ((bub[2] - bub[0]) < 0.4 * S.W and (bub[3] - bub[1]) < 0.6 * S.H and bub[0] > S.W * 0.5):
            bub = None
    except Exception:
        bub = None
    cost = np.zeros((len(ys), len(xs)))
    for yi, y in enumerate(ys):
        for xi, x in enumerate(xs):
            a, b, c, d = x // 4, y // 4, (x + cw) // 4, (y + ch) // 4
            area = max(1, (c - a) * (d - b))
            v = (ii[d, c] - ii[b, c] - ii[d, a] + ii[b, a]) / area
            bad = False
            for r in ([bub] if bub else []) + [tuple(q) for q in avoid]:
                m = 48 if r is bub else 0
                if x < r[2] + m and x + cw > r[0] - m and y < r[3] + m and y + ch > r[1] - m:
                    bad = True
            cost[yi, xi] = (9.0 if bad else 0.0) + v * 100 + (abs(x - PRIOR[0]) + abs(y - PRIOR[1])) / 4000.0
    return xs, ys, cost, (cw, ch), bub


def shrink_to(card, segs, t_new):
    """the page changes under a long explanation: the card closes earlier, at t_new, keeping the rows that still hold HOLD_LAST s of kept speech. -> the shrunk copy or None"""
    items = [r for r in card["items"] if r["t"] <= t_new - HOLD_LAST]
    if not items or kept_len(segs, card["clip"], items[-1]["t"], t_new) < HOLD_LAST:
        return None
    return dict(card, items=items, t1=round(t_new, 3), explain=[card["t0"], round(t_new, 3)])


_GRIDS = {}
TOL = 0.9                  # ink share (%) in the card's rectangle: below = page margin; above = page content (9 = camera window / an avoided rectangle)


def card_sig(c):
    return hashlib.sha1(json.dumps({k: v for k, v in c.items() if not k.startswith("_")}, sort_keys=True, default=str).encode()).hexdigest()[:10]


def _grid(J, c, segs, avoid):
    key = (str(J), c["clip"], round(c["t0"], 2), round(c["t1"], 2), tuple(tuple(q) for q in avoid))
    if key not in _GRIDS:
        _GRIDS[key] = cost_grid(J, c, segs, avoid)
    return _GRIDS[key]


def place(J, cards, segs, avoid=None, log=print):
    """gives every card that has no `pos` yet its place: a face-full frame uses the column card's side (auto_pos); a screen recording the quietest free rectangle, ONE position shared by
    the cards placed together when one fits them all, else the position the placed cards already share, else its own best; a window with no quiet place all the way closes earlier
    (shrink). -> [dropped (name, why)]"""
    import numpy as np
    S = ss()
    avoid = avoid or {}
    dropped, live = [], []
    placed = [(c["pos"]["x"], c["pos"]["y"]) for c in cards if c.get("pos") and not c.get("_face_full")]
    anchor = max(set(placed), key=placed.count) if placed else None
    for c in [c for c in cards if not c.get("pos")]:
        mid = (c["t0"] + c["t1"]) / 2
        try:
            full = S.face_full(J, c["clip"], mid)
        except Exception:
            full = False
        if full:                                           # her face fills the frame: the card goes where the lane's column card goes
            cw, ch, _ = S.element_geometry(c)
            pos = S.auto_pos(J, c["clip"], mid, w=cw, labels=[r["label"] for r in c["items"]], n_rows=len(c["items"]))
            if int(pos.get("w", 0)) < cw:
                dropped.append((c["name"], "no room for the card beside her face")); continue
            c["pos"] = {"x": int(pos["x"]), "y": int(pos["y"])}; c["_face_full"] = True
            continue
        while True:
            try:
                g = _grid(J, c, segs, avoid.get(c["n"], ()))
            except Exception as e:
                dropped.append((c["name"], f"placement could not be measured ({type(e).__name__}: {str(e)[:60]})")); g = None; break
            if g[2].min() <= TOL * 3:
                break
            fit = None
            closes = {round(c["t0"] + (c["t1"] - c["t0"]) * f, 2) for f in (0.8, 0.62, 0.45, 0.32)} | {round(r["t"] + HOLD_LAST + 1.0, 2) for r in c["items"]}      # by share of the window, and just after each row
            for t_new in sorted((x for x in closes if x < c["t1"] - 0.5), reverse=True):                                                    # the longest earlier close that has a quiet place
                cand = shrink_to(c, segs, t_new)
                if cand is None:
                    continue
                try:
                    g2 = _grid(J, cand, segs, avoid.get(c["n"], ()))
                except Exception:
                    continue
                if g2[2].min() <= TOL * 3:
                    fit = (cand, g2); break
            if not fit:
                dropped.append((c["name"], f"no quiet place on the page (best ink {g[2].min():.1f} %)")); g = None; break
            c.update({k: fit[0][k] for k in ("items", "t1", "explain")}); g = fit[1]
            log(f"parts: «{c['name']}»: the page changes under its explanation: the card closes at {c['t1']:.1f} s with {len(c['items'])} row(s)")
            break
        if g is not None:
            live.append((c, g))
    common = None
    if live and anchor is None:
        xs, ys = live[0][1][0], live[0][1][1]
        if all(g[0] == xs and g[1] == ys for _c, g in live):
            worst = np.max([g[2] for _c, g in live], axis=0)
            tot = np.where(worst > TOL, 1e9, sum(g[2] for _c, g in live))
            yi, xi = np.unravel_index(int(np.argmin(tot)), tot.shape)
            if tot[yi, xi] < 1e8:
                anchor = (int(xs[xi]), int(ys[yi]))
    for c, (xs, ys, cost, _g, _b) in live:
        ax = None
        if anchor and anchor[0] in xs and anchor[1] in ys and cost[ys.index(anchor[1]), xs.index(anchor[0])] <= TOL:
            ax = anchor
        if ax:
            c["pos"] = {"x": ax[0], "y": ax[1]}
        else:
            yi, xi = np.unravel_index(int(np.argmin(cost)), cost.shape)
            c["pos"] = {"x": int(xs[xi]), "y": int(ys[yi])}
        c["_cands"] = [(int(xs[x]), int(ys[y])) for y, x in zip(*np.unravel_index(np.argsort(cost, axis=None)[:40], cost.shape))]
    dn = {n for n, _ in dropped}
    cards[:] = [c for c in cards if c["name"] not in dn]
    return dropped


# ---------------------------------------------------------------- the gates (the same ones the picture stage will run) and the storyboard
def gate_cards(J, cards, log=print):
    """build every card and run skool-steps' element gates + the face-overlap gate; a card that fails with its position tries its next-best positions, else it is dropped
    -> [dropped (name, why)]"""
    S = ss()
    dropped = []
    for c in list(cards):
        tried = 0
        if c.get("_gate") == card_sig(c):                  # unchanged since it passed
            continue
        while True:
            ov = {k: v for k, v in c.items() if not k.startswith("_")}
            try:
                bad = S.layout_problems(J, S.build(J, [ov]))
            except Exception as e:
                bad = [f"the gates could not run ({type(e).__name__}: {str(e)[:60]})"]
            if not bad:
                c["_gate"] = card_sig(c)
                break
            cands = [q for q in c.get("_cands", []) if q != (c["pos"]["x"], c["pos"]["y"])]
            if tried < 3 and cands:
                tried += 1
                pick = cands[min(len(cands) - 1, tried * 3)]
                log(f"parts: «{c['name']}» at {c['pos']['x']},{c['pos']['y']}: {bad[0][:110]}: trying {pick}")
                c["pos"] = {"x": pick[0], "y": pick[1]}
                continue
            dropped.append((c["name"], "; ".join(bad)[:200])); cards.remove(c); break
    return dropped


def write_overlays(J, cards, list_title, log=print):
    """element rows into review/step-overlays.json next to the lane's plan / recap cards; the plan card is retitled when its list IS the parts"""
    f = Path(J) / "review" / "step-overlays.json"
    doc = json.load(open(f)) if f.exists() else {"overlays": [], "auto": True}
    ovs = [o for o in doc.get("overlays", []) if not (o.get("kind") == "element" and o.get("auto_parts"))]
    names = {_stem(c["name"]) for c in cards}
    for o in ovs:
        if o.get("kind") == "plan" and cards:
            labs = {_stem(it.get("label", "")) for it in o.get("items", [])}
            if len(labs & names) >= max(2, int(0.6 * len(names))) and list_title:
                o["title"] = list_title.upper()[:24]; o["ticks"] = False
    for c in cards:
        ovs.append({k: v for k, v in c.items() if not k.startswith("_")})
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"overlays": ovs, "auto": True}, indent=1, ensure_ascii=False))
    return len(cards)


def storyboard(J, log=print):
    """real frames + real renders of every card (skool-storyboard.py) -> its json (gate + per-card problems)"""
    r = subprocess.run([sys.executable, str(ROOT / "workflows" / "skool-storyboard.py"), str(J)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)
    try:
        return json.load(open(Path(J) / "review" / "storyboard.json"))
    except Exception:
        log(f"parts: the storyboard could not be made ({(r.stderr or r.stdout)[-160:]})")
        return None


# ---------------------------------------------------------------- the designer reviewer (headless agent)
def review_prompt(J, dirty, cards, sents, last_defects):
    rows = []
    for c in dirty:
        fr = sorted((Path(J) / "review" / "storyboard-frames").glob(f"*-{c['name'].lower().replace(' ', '-')}.jpg"))
        sp = [s["text"] for s in sents if s["clip"] == c["clip"] and c["t0"] - 0.1 <= s["t0"] <= c["t1"]]
        prev = [f"[{d.get('kind')}] {d.get('row') or ''} {d.get('fix', '')}" for d in last_defects.get(c["name"], [])]
        rows.append(f"### {c['n']}/{c['of']} «{c['name']}» (frame: {fr[0] if fr else '?'})\nopen {c['t0']:.1f}-{c['t1']:.1f} s raw, mode {c['mode']}: {c['why']}\n"
                    + "\n".join(f"- row «{it['label']}» lands at {it['t']:.1f} s; source: «{it['src'][:140]}»" for it in c["items"])
                    + "\nwhat she says in this window (kept speech): " + " ".join(sp)[:1400]
                    + ("\nDEFECTS RAISED LAST ROUND (check whether they are fixed; do not repeat one that is): " + " || ".join(prev) if prev else ""))
    return ("You are a senior product designer (Apple Human Interface level) reviewing the PART CARDS of a tutorial video, from the real storyboard frames. Open every frame below with the Read tool and look at it.\n"
            "Each frame is the viewer's picture at the moment of the card's last row: the page, her camera window, and the white card. The other cards of the lesson (not listed) are already approved.\n"
            "THE CARD'S OWN LOOK IS LOCKED AND APPROVED (white card, name, violet n/N pill, keyword rows): do NOT critique fonts, colours, the pill, radius or shadow. "
            "Judge only the three decisions that make a card right or wrong, per screen:\n"
            "  WHEN: the card is up while she explains this part (not before, not after); each row lands on the moment she says what it is about and stays long enough to read.\n"
            "  WHERE: it sits in free space: not over page text or controls, not touching her camera window, not near her face, and the composition (page + card + camera) is calm and balanced.\n"
            "  WHAT: every row complements what she says right there (read her words below): concise keywords, true to the doc, never contradicting her words (she says «medium shot», the row must not say "
            "«wide shot first»), the right job (emphasise what she says well, complement what she explains thinly), no filler and no row that only repeats her question.\n"
            "THE PLANNER'S RULES (do not ask for what they forbid): at most 3 rows; a part she explains for under 3 s of kept speech has exactly 1 row; rows land at least 1 s apart and the last one stays 2 s; "
            "rows are 1-5 word keywords of 30 characters at most; every row's words come from the doc or from her own words; every card sits in the same place unless the page forces otherwise.\n"
            "Score each screen 1-10 (10 = nothing a top editor would change; below 7.5 = a defect that must be fixed). A defect names the row label (or empty), a kind (when | where | what | contradiction) and the fix in one sentence. "
            "Raise only defects a viewer would feel; at most 3 per screen.\n\n"
            + "\n\n".join(rows)
            + "\n\nAnswer with ONE JSON object only: {\"screens\": [{\"name\": \"<part name>\", \"score\": <number>, \"defects\": [{\"kind\": \"when|where|what|contradiction\", \"row\": \"<row label or empty>\", \"fix\": \"...\"}]}]}")


def run_reviewer(prompt, add_dir, log, model=None, budget=2.0, timeout=600):
    """one headless `claude -p` that may only Read (the frames) -> (obj | None, cost). Tries every signed-in login."""
    from skool_common import claude_accounts, _claude_env, LIMIT_RE, AUTH_RE
    model = model or os.environ.get("SKOOL_PARTS_REVIEW_MODEL", "opus")
    last = ""
    for cfg in claude_accounts():
        cmd = ["claude", "-p", prompt, "--model", model, "--output-format", "json", "--tools", "Read", "--allowedTools", "Read", "--add-dir", str(add_dir), "--strict-mcp-config",
               "--disable-slash-commands", "--setting-sources", "", "--max-budget-usd", str(budget)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir(), env=_claude_env(cfg), timeout=timeout)
            j = json.loads(r.stdout)
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:100]}"; continue
        txt = j.get("result") or ""
        if j.get("is_error") or LIMIT_RE.search(txt[:300]) or AUTH_RE.search(txt[:300]):
            last = txt[:200]; continue
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            return json.loads(m.group(0)), float(j.get("total_cost_usd") or 0)
        except Exception:
            last = "no JSON in the reviewer's answer: " + txt[:120]
    log(f"parts: the designer reviewer could not run ({last})")
    return None, 0.0


# ---------------------------------------------------------------- the whole thing
def wants_storyboard(J):
    """her spoken note («notes to editor … storyboard first») saved by the lane in review/editor-notes.md; a run that already showed it goes on"""
    try:
        if json.load(open(Path(J) / "review" / "parts.json")).get("storyboard_shown"):
            return False
    except Exception:
        pass
    return bool(re.search(r"story\s?-?board", direction(J), re.I))


def mark_shown(J):
    """the storyboard-first stop has happened for this job: the next run (her «go») renders"""
    f = Path(J) / "review" / "parts.json"
    try:
        d = json.load(open(f))
    except Exception:
        d = {"cards": []}
    d["storyboard_shown"] = True
    f.write_text(json.dumps(d, indent=1, ensure_ascii=False))


def _call_planner(J, doc, heads, sents, hint, feedback, log):
    from skool_common import claude_json
    obj, cost = claude_json(planner_prompt(doc, heads, sents, hint, feedback, direction(J)), model=os.environ.get("SKOOL_PARTS_MODEL", "sonnet"), budget=1.0, log=Path(J) / "review" / "claude-parts.txt")
    return obj, cost


def run(J, log=print, docs=(), storyboard_stop=False, dry=False, force=False):
    """-> {"status": "none" | "unchanged" | "planned" | "dry", "cards": n, "dropped": [...], ...}; never raises into the lane's caller (it logs and returns)"""
    J = Path(J)
    t_start = time.time()
    try:
        S = ss()
        f = J / "review" / "step-overlays.json"
        if f.exists() and any(o.get("kind") == "element" and not o.get("auto_parts") for o in json.load(open(f)).get("overlays", [])):
            log("parts: review/step-overlays.json holds hand-made part cards: the hand file wins, nothing touched"); return {"status": "hand", "cards": 0}
        hint = plan_hint(J)
        doc, src_name = find_doc(J, docs, hint, direction(J))
        if not doc and len(hint) >= MIN_PARTS and not dry:
            doc, src_name = drive_doc(J, log)                  # her lesson doc, already in her Drive folder: read-only, for the cards only
        heads = doc_headings(doc) if doc else []
        DIRECTION[0] = direction(J)
        if NO_CARDS.search(DIRECTION[0]):
            log("parts: her notes say no cards: no part cards"); return {"status": "none", "cards": 0}
        if doc and len(heads) < MIN_PARTS:
            log(f"parts: the doc «{src_name}» has {len(heads)} heading(s): not a list of parts"); doc, heads = "", []
        if not doc and len(hint) < MIN_PARTS:
            log("parts: no doc with parts and no announced list of 3 or more: no part cards"); return {"status": "none", "cards": 0}
        sents, segs = kept_sentences(J)
        key = hashlib.sha1(json.dumps([PARTS_VERSION, doc, hint, DIRECTION[0], [(s["clip"], round(s["t0"], 2), s["text"]) for s in sents]], ensure_ascii=False).encode()).hexdigest()[:12]
        pj = J / "review" / "parts.json"
        if not force and not dry and pj.exists():
            try:
                old = json.load(open(pj))
                if old.get("key") == key and (old.get("cards") == [] or any(o.get("auto_parts") for o in json.load(open(f)).get("overlays", []))):
                    log(f"parts: unchanged since the last run ({len(old.get('cards', []))} card(s)): nothing re-planned"); return {"status": "unchanged", "cards": len(old.get("cards", []))}
            except Exception:
                pass
        log(f"parts: planning from {'the doc «' + src_name + '»' if doc else 'her announced list: ' + ' · '.join(hint)} ({len(heads)} heading(s), {len(sents)} kept sentences)")
        obj, cost = _call_planner(J, doc, heads, sents, hint, None, log)
        cards, dropped = build_cards(J, obj, sents, segs, doc, heads, hint, log)
        title = str(obj.get("list_title") or "").strip()
        for nm, why in dropped:
            log(f"parts: part «{nm}» dropped: {why}")
        if len(cards) < MIN_PARTS:
            log(f"parts: {len(cards)} part(s) survived validation (needs {MIN_PARTS}): no part cards")
            if not dry:
                pj.write_text(json.dumps({"key": key, "cards": [], "dropped": dropped, "cost": cost, "version": PARTS_VERSION}, indent=1, ensure_ascii=False))
            return {"status": "none", "cards": 0, "dropped": dropped}
        if dry:
            for c in cards:
                log(f"parts: [dry] {c['n']}/{c['of']} «{c['name']}» raw {c['t0']:.1f}-{c['t1']:.1f} ({c['mode']}): " + " | ".join(f"{r['label']} @{r['t']:.1f}" for r in c["items"]))
            return {"status": "dry", "cards": len(cards), "dropped": dropped, "plan": cards}
        log(f"parts: {len(cards)} card(s) validated; measuring where each goes")
        avoid, review_log, cost_rev, scores, reviewed = {}, [], 0.0, {}, {}
        for rnd in range(1, ROUNDS + 1):
            t_r = time.time()
            dropped += place(J, cards, segs, avoid, log)
            dropped += gate_cards(J, cards, log)
            if len(cards) < 2:
                log("parts: fewer than 2 cards pass the gates: no part cards"); cards.clear(); break
            write_overlays(J, cards, title, log)
            sb = storyboard(J, log)
            if sb:                                          # what the storyboard measures that the build did not (holds, face in the composite): the offending card goes, never a stop
                bad = {c["name"] for c in sb.get("cards", []) if c.get("problems") and c.get("kind") == "element"}
                for nm in bad:
                    why = next(p for c in sb["cards"] if c["name"] == nm for p in c["problems"])
                    log(f"parts: «{nm}» dropped by the storyboard: {why[:120]}"); dropped.append((nm, why[:200]))
                if bad:
                    cards[:] = [c for c in cards if c["name"] not in bad]
                    write_overlays(J, cards, title, log)
                    if len(cards) >= 2:
                        sb = storyboard(J, log)
            log(f"parts: round {rnd}: placed, gated and storyboarded in {int(time.time() - t_r)} s")
            dirty = [c for c in cards if scores.get(c["name"], 0) < SCORE_MIN or reviewed.get(c["name"]) != card_sig(c)]   # only what changed or still fails is looked at again
            if len(cards) < 2 or not dirty or time.time() - t_start > BUDGET_S or os.environ.get("SKOOL_PARTS_REVIEW") == "0":
                if dirty:
                    log("parts: the designer review was skipped (" + ("time budget" if time.time() - t_start > BUDGET_S else "switched off") + "): the gates stand")
                break
            rv, c_ = run_reviewer(review_prompt(J, dirty, cards, sents, review_log[-1]["defects"] if review_log else {}), J, log)
            cost_rev += c_
            if not rv:
                break
            by = {_n(x.get("name", "")): x for x in rv.get("screens", []) if isinstance(x, dict)}
            for c in dirty:
                x = by.get(_n(c["name"]))
                if x:
                    scores[c["name"]] = float(x.get("score", 0) or 0); reviewed[c["name"]] = card_sig(c)
            review_log.append({"round": rnd, "scores": {c["name"]: scores.get(c["name"]) for c in dirty}, "defects": {c["name"]: (by.get(_n(c["name"])) or {}).get("defects", []) for c in dirty}})
            low = [c for c in cards if scores.get(c["name"], 0) < SCORE_MIN]
            log(f"parts: designer review round {rnd} ({len(dirty)} screen(s), {int(time.time() - t_r)} s so far): " + " · ".join(f"{c['name']} {scores.get(c['name'], 0):g}" for c in cards))
            if not low:
                break
            if rnd == ROUNDS:                               # the last round: what still scores under the floor is dropped
                for c in low:
                    log(f"parts: «{c['name']}» scored {scores.get(c['name'], 0):g} after {ROUNDS} rounds: dropped"); dropped.append((c["name"], f"designer score {scores.get(c['name'], 0):g}"))
                cards[:] = [c for c in cards if c not in low]
                break
            defects = {c["name"]: [f"[{d.get('kind', '?')}] {d.get('row') or ''} {d.get('fix', '')}".strip() for d in review_log[-1]["defects"].get(c["name"], [])] for c in low}
            replan = {n: v for n, v in defects.items() if any(re.match(r"\[(when|what|contradiction)", x) for x in v)}
            for c in low:                                   # WHERE: that card's rectangle is avoided and it is placed again; anything else without a re-plan: one row fewer
                dfs = defects.get(c["name"], [])
                if any(x.startswith("[where") for x in dfs) and c.get("pos"):
                    cw, ch, _ = S.element_geometry(c)
                    avoid.setdefault(c["n"], []).append((c["pos"]["x"], c["pos"]["y"], c["pos"]["x"] + cw, c["pos"]["y"] + ch)); c.pop("pos", None)
                elif c["name"] not in replan and len(c["items"]) > 1:
                    c["items"] = c["items"][:-1]
            if replan:
                prev = {"list_title": title, "parts": list(obj.get("parts", []))}
                obj2, c2 = _call_planner(J, doc, heads, sents, hint, {"previous": prev, "defects": replan}, log); cost += c2
                new, _d2 = build_cards(J, obj2, sents, segs, doc, heads, hint, log)
                new_by = {c["name"]: c for c in new}
                for i, c in enumerate(cards):               # only the parts the designer found wrong are replaced; the others keep their placed, gated, scored cards
                    if c["name"] in replan and c["name"] in new_by:
                        nc = new_by[c["name"]]; nc["n"], nc["of"] = c["n"], c["of"]
                        cards[i] = nc                       # a new window / new rows: placed (and, if the page changes under it, shortened) again, never on the old position
                obj = obj2
        res = {"key": key, "version": PARTS_VERSION, "mode": "doc" if doc else "said", "doc": src_name, "list_title": title, "storyboard_shown": bool(storyboard_stop),
               "cards": [{"n": c["n"], "of": c["of"], "name": c["name"], "t0": c["t0"], "t1": c["t1"], "mode": c["mode"], "why": c["why"], "pos": c.get("pos"), "rows": c["items"],
                          "score": scores.get(c["name"])} for c in cards],
               "dropped": dropped, "review": review_log, "cost_usd": round(cost + cost_rev, 3), "seconds": int(time.time() - t_start)}
        pj.write_text(json.dumps(res, indent=1, ensure_ascii=False))
        log(f"parts: {len(cards)} part card(s) in review/step-overlays.json ({len(dropped)} dropped, ${res['cost_usd']}, {res['seconds']} s)")
        if not cards:
            return {"status": "none", "cards": 0, "dropped": dropped}
        if storyboard_stop:
            log("parts: storyboard first: review/storyboard.jpg / .md are ready")
        return {"status": "planned", "cards": len(cards), "dropped": dropped}
    except Exception as e:                                  # the lane never stops for a card
        log(f"parts: not made ({type(e).__name__}: {str(e)[:160]})")
        return {"status": "error", "cards": 0, "error": str(e)[:160]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job")
    ap.add_argument("--doc", action="append", default=[], help="the source doc (.docx/.md/.txt); a doc saved by an earlier run of the job is used when omitted")
    ap.add_argument("--storyboard", action="store_true", help="plan, place, gate, build the storyboard and stop there (the lane's `--storyboard` does the same before the render)")
    ap.add_argument("--dry", action="store_true", help="plan + validate only: print the cards, write nothing but review/parts-doc.txt")
    ap.add_argument("--drive-fetch", action="store_true", help="internal: export the lesson's Doc from her Drive «AI Guild» folder into review/parts-doc.docx (read-only)")
    ap.add_argument("--force", action="store_true", help="plan again even when nothing changed since the last run")
    a = ap.parse_args()
    J = (Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job).resolve()
    if a.drive_fetch:
        sys.exit(drive_fetch(J))
    r = run(J, log=lambda m: print(m, flush=True), docs=a.doc, storyboard_stop=a.storyboard, dry=a.dry, force=a.force)
    print(json.dumps({k: v for k, v in r.items() if k != "plan"}, ensure_ascii=False, default=str))
    sys.exit(0 if r["status"] != "error" else 1)


if __name__ == "__main__":
    main()
