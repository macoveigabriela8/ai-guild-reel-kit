#!/usr/bin/env python3
# /// script
# dependencies = ["numpy>=1.24", "pillow>=10"]
# ///
"""playback (C2 PLAYBACK, plan 2026-11-04, approved Fable r3 + Sol r4): every demo sample she plays stays in the cut, in order.

Why (elevenlabs-voices-body scene 29, her «I showed 3 voices, the cut shows 2»): she played two VoiceStudio narrator voices
reading the same script (raw 468.47-474.58 and 477.66-484.76), then the Anchor. Root cause, verified on words.json 721-764: BOTH
readings are in the transcript (not a VAD drop, the plan's first guess); skool-cut's retake clustering read the second AI voice
reading the same text as HER retake («best of 2 takes») and dropped the first.

The rule: a span is class `playback` when evidence READ FROM THE RAW AT CUT TIME says something plays (Fable r3 build note):
 NOMINATE (code, $0): (a) every sentence >= SAMPLE_MIN s that starts within LISTEN_S after her own cue («let's listen», «here's
     how it sounds», «play it») and after a gap >= GAP_MIN (she clicks play), (b) both members of any two sentences within
     PAIR_S that read the same text (>= PAIR_SIM over >= 6 words: the very shape the take logic mistakes for a retake), (c) a
     pitched voiced run >= SAMPLE_MIN s after a cue that NO transcript word starts in (a sample the VAD dropped: C1's own
     nominator, «transcribed or not»). A line under SAMPLE_MIN s is her own word over the click, never a sample.
 READ (Sol on OpenRouter, <= BATCH spans a call, 768 px frames, ~$0.01-0.03 a job): two frames of the RAW per span (0.4 s in,
     the middle): «is audio from an app playing right now: a pause button on a sample, a moving player?» yes / no / unclear,
     plus the NAME on the card or track that plays.
 CONFIRM (code): both frames yes = confirmed; both no = not playback; else two more frames are read and the majority of four
     decides; a tie or an unclear read stays UNRESOLVED, and an unresolved span BLOCKS (exit 2): never a silent pass.
 GROW (code + one frame a side): a confirmed span takes in the neighbouring words its sentence split off (a gap < GAP_MIN, <=
     GROW_MAX s, never her pick words «choose», «I'm going», a voice name) when the frame at the far word still says playing
     (review r1: the Anchor's «This is... Good evening and welcome.» sat outside its span).
 A PERSON decides above all of it: a transcript/samples.json span `class: playback, by: hand, status: confirmed | rejected` settles every
     candidate it covers and is kept on every rewrite (the STOP says so). `--reread` reads a tie again with fresh frames.
 MIS-PLAY (code, $0): sample X is one she played by MISTAKE when her own words in the RECALL_S before it name another sample's
     voice (W, not X's), she SAYS W AGAIN between X and the next sample Y, and Y plays W (elevenlabs-voices-body: «choose
     Anchor», The Commentator plays, «I'm going choose anchor», The Anchor plays). Without W said again there is no mis-play
     («the Anchor was too formal, next one», X, then the Anchor replayed to compare: both stay).
Writes transcript/samples.json FIRST (its OWN file: transcript/voices.json is the second-voice file other tools lift) and
review/playback.json (every candidate, every read, $). Cached per span: a re-run reads only new spans.
Consumers: skool-cut.py (never a retake, never a fragment, never line-edited, a mis-play dropped), skool-takes.py (a left-out
sample is put back), segment-hear.py (`coverage`: a sample missing or out of order BLOCKS; two samples reading one script are
not a line said twice; VOICEDGAP skips them), kit/pauses.py (never trims inside a sample or between two samples).

    uv run workflows/playback.py projects/<job> [--dry] [--reread]   (--dry: list the candidates, read nothing)
"""
import argparse, base64, difflib, io, json, re, subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LISTEN = re.compile(r"\b(let'?s|lets|we'?ll|we will|i'?ll) (listen|hear|play)\b|\blisten to (this|it|that|some|the)\b|"
                    r"\b(let'?s|lets) try (it|this|that|them|another|a few|some|the next|the other)\b|"
                    r"\bhere'?s (how it|what it) sounds?\b|\b(play|hear) (it|this|that)\b|\bsounds? like this\b", re.I)
HER = re.compile(r"\b(choose|chose|choosing|pick|picked|select|click|going|gonna|let'?s|lets|i'?m|i'?ll|try)\b", re.I)
LISTEN_S = 45.0         # a demo follows her cue within this
GAP_MIN = 0.8           # s of silence before a sample (she clicks play)
PAIR_S, PAIR_SIM, PAIR_MIN = 60.0, 0.8, 6
SAMPLE_MIN = 1.0        # s: shorter is her own word over the click (the frame cannot tell her voice from the app's)
GROW_MAX = 3.0          # s a confirmed span may grow on each side
RECALL_S = 10.0         # s of her words before a sample read for the voice she asked for
KEPT_WHOLE = 0.95       # a sample is in the cut when this share of it is kept («whole», review r1: half a sample is not kept)
OFFS = [(None, 0.5), (0.25, 0.75), (1 / 3, 2 / 3), (1 / 6, 5 / 6), (0.4, 0.6), (0.1, 0.9)]   # frame times (share of the span) per read round
BATCH = 10              # spans (20 frames) a call at most
FRAME_SIDE = 768        # px: a pause button still reads, a third of the 1280 px price
MODEL = "openai/gpt-6.1-sol"
USD_IN, USD_OUT = 2.0, 10.0  # $ per million tokens (kit/sol.py)


def toks(s):
    return re.sub(r"[^a-z0-9 ]", " ", str(s).lower().replace("'", "")).split()


def sentence_words(words):
    """[[word, ...]] from words.json words: a sentence ends on . ? ! or a gap >= 0.7 s"""
    out, cur = [], []
    for w in words:
        if "start" not in w:
            continue
        if cur and float(w["start"]) - float(cur[-1]["end"]) >= 0.7:
            out.append(cur); cur = []
        cur.append(w)
        if re.search(r"[.?!][\"»]?$", str(w["w"]).strip()):
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


def sentences(words):
    """[(t0, t1, text)]"""
    return [(float(s[0]["start"]), float(s[-1]["end"]), " ".join(str(w["w"]) for w in s)) for s in sentence_words(words)]


def raw_of(J, clip, wdoc):
    for c in wdoc.get("clips", []):
        if Path(c["clip"]).name == clip and c.get("path") and Path(c["path"]).exists():
            return Path(c["path"])
    return Path(J) / "raw" / clip


def untimed_runs(J, clip, wdoc, words):
    """(c) pitched voiced runs >= SAMPLE_MIN s anywhere in the clip that no words.json word starts in (review r2: a sample after
    «check this out» has no LISTEN cue; measured 0-8 runs a job, ~$0.01)"""
    if J is None:
        return []
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import numpy as np
    import voicedgap as V
    from hear_lib import energy, room_line
    raw = raw_of(J, clip, wdoc)
    if not raw.exists():
        return []
    E = energy(raw); P = V.periodicity(raw); n = min(len(E), len(P)); E, P = E[:n], P[:n]; R = room_line(E)
    mask = V.speech_mask(E, R)
    onsets = [float(w["start"]) for w in words if "start" in w]
    out = []
    for c0, c1 in V.runs(mask, 0, len(mask)):
        a, b = c0 * V.HOP, c1 * V.HOP
        if b - a >= SAMPLE_MIN and float((P[c0:c1] >= V.PITCH_MIN).mean()) >= V.PITCH_SHARE \
                and not any(a - 0.05 <= o < b for o in onsets):
            out.append((round(a, 2), round(b, 2)))
    return sorted(set(out))


def nominate(wdoc, J=None):
    """[{clip, start, end, text, why}] candidate playback spans, every clip (J given: + the untimed runs after a cue)"""
    out = []
    for c in wdoc.get("clips", []):
        clip = Path(c["clip"]).name
        S = sentences(c["words"])
        cand, pair = {}, {}
        for i, (a, b, t) in enumerate(S):
            if LISTEN.search(t):
                for j in range(i + 1, len(S)):
                    a2, b2, t2 = S[j]
                    if a2 - b > LISTEN_S:
                        break
                    if a2 - S[j - 1][1] >= GAP_MIN and b2 - a2 >= SAMPLE_MIN:
                        cand.setdefault((a2, b2), (t2, f"after her cue «{t[:40]}»"))
            for j in range(i + 1, len(S)):
                a2, b2, t2 = S[j]
                if a2 - b > PAIR_S:
                    break
                x, y = toks(t), toks(t2)
                if min(len(x), len(y)) >= PAIR_MIN and difflib.SequenceMatcher(None, x, y).ratio() >= PAIR_SIM:
                    cand.setdefault((a, b), (t, f"reads the same text as {a2:.1f} s"))
                    cand.setdefault((a2, b2), (t2, f"reads the same text as {a:.1f} s"))
                    pair.setdefault((a, b), []).append(round(a2, 2)); pair.setdefault((a2, b2), []).append(round(a, 2))
        for a, b in untimed_runs(J, clip, wdoc, c["words"]):
            if not any(x < b and a < y for x, y in cand):
                cand[(a, b)] = ("(voice no transcript wrote)", "a voiced run after her cue that no word starts in")
        for (a, b), (t, why) in sorted(cand.items()):
            out.append(dict(clip=clip, start=round(a, 2), end=round(b, 2), text=t, why=why, pairs=pair.get((a, b), [])))
    return out


def frame(raw, t, side=FRAME_SIDE):
    """a JPEG data URL of the raw frame at t, or None when ffmpeg returns no frame"""
    from PIL import Image
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.2f}", "-i", str(raw), "-frames:v", "1", "-f", "image2pipe",
                        "-vcodec", "png", "-"], capture_output=True)
    if not p.stdout:
        return None
    try:
        im = Image.open(io.BytesIO(p.stdout)).convert("RGB")
    except Exception:
        return None
    im.thumbnail((side, side))
    o = io.BytesIO(); im.save(o, "JPEG", quality=84)
    return "data:image/jpeg;base64," + base64.b64encode(o.getvalue()).decode()


ROUTES = [("https://openrouter.ai/api/v1/responses", MODEL, "OPENROUTER_API_KEY"),     # her order (night_queue SOL_DEFAULTS):
          ("https://api.openai.com/v1/responses", "gpt-6.1-sol", "OPENAI_API_KEY")]         # the same Sol, direct, when OpenRouter is rate-limited


def key(name="OPENROUTER_API_KEY"):
    for f in (ROOT / ".env", Path.home() / "Projects/claude-workspace-template/.env"):
        if f.exists():
            for l in open(f):
                if l.startswith(name + "="):
                    return l.split("=", 1)[1].strip().strip("\"'")
    return None


ASK = """Each picture below is one frame of a screen recording, labelled F<n>. For each frame answer ONE question: is audio from an app
or player PLAYING right now? Signs it plays: a PAUSE button (two bars) where a play button would be on a sample, voice card or track,
a moving progress bar or playhead, a «playing» / equaliser indicator, a video or audio player in its playing state. Signs it does not:
only play buttons (triangles), no player, a text editor or chat. Answer yes, no, or unclear (only when the frame cannot tell).
"voice" = the name written on the card, sample or track that plays (e.g. "The Anchor"), or "" when nothing plays or no name shows.
Reply with ONE JSON object only: {"frames": [{"f": 1, "playing": "yes", "voice": "The Documentary", "sign": "pause button on The Documentary card"}]}"""


def _call(shots, k, url="https://openrouter.ai/api/v1/responses", model=MODEL):
    c = [{"type": "input_text", "text": ASK}]
    for lab, img in shots:
        c += [{"type": "input_text", "text": f"F{lab}"}, {"type": "input_image", "image_url": img, "detail": "high"}]
    body = {"model": model, "input": [{"role": "user", "content": c}], "reasoning": {"effort": "low"}, "max_output_tokens": 4000,
            "text": {"format": {"type": "json_object"}}}
    r = urllib.request.Request(url, json.dumps(body).encode(),
                               {"Authorization": "Bearer " + k, "Content-Type": "application/json"})
    D = json.load(urllib.request.urlopen(r, timeout=300))
    if D.get("error"):
        raise RuntimeError(str(D["error"])[:160])
    txt = "".join((y or {}).get("text") or "" for o in (D.get("output") or []) if (o or {}).get("type") == "message"
                  for y in ((o or {}).get("content") or []))
    u = D.get("usage") or {}
    usd = (u.get("input_tokens") or 0) / 1e6 * USD_IN + (u.get("output_tokens") or 0) / 1e6 * USD_OUT
    if not u:                                             # no usage block: count it at the worst case (~1.6k tokens a 768 px frame + the answer)
        usd = len(shots) * 1600 / 1e6 * USD_IN + 1500 / 1e6 * USD_OUT
    return parse_frames(txt), usd


def parse_frames(txt):
    """{label: (answer, sign, voice)} from the model's JSON; «f» may come back as 1, "1" or "F1" """
    got = json.loads(re.search(r"\{.*\}", txt, re.S).group(0)).get("frames", [])
    out = {}
    for x in got:
        m = re.search(r"\d+", str(x.get("f", "")))        # "F1", 1, "1": all frame 1
        if m:
            out[int(m.group(0))] = (str(x.get("playing", "unclear")).lower().strip(), str(x.get("sign", ""))[:120],
                                    str(x.get("voice") or "")[:60])
    return out


def read_frames(shots, log=print):
    """({label: (answer, sign, voice)}, $, error or None) for [(label, data_url)], <= 2 * BATCH frames a call"""
    routes = [(u, m, key(n)) for u, m, n in ROUTES if key(n)]
    if not shots:
        return {}, 0.0, None
    if not routes:
        return {}, 0.0, "no OPENROUTER_API_KEY / OPENAI_API_KEY in .env or ~/Projects/claude-workspace-template/.env"
    out, usd, err = {}, 0.0, None
    for i in range(0, len(shots), 2 * BATCH):
        tries = [(r, w) for w in (0, 20) for r in routes]   # each route, then each again after 20 s (an upstream rate limit passes)
        for n, ((url, model, k), wait) in enumerate(tries):
            time.sleep(wait if n == len(routes) else 0)
            try:
                got, u = _call(shots[i:i + 2 * BATCH], k, url, model)
                out.update(got); usd += u; err = None
                break
            except Exception as e:
                err = f"the frame read failed ({type(e).__name__}: {str(e)[:100]})"
                log(f"playback: {err} [{url.split('/')[2]}]" + (", next try" if n < len(tries) - 1 else ""))
    return out, usd, err


def decide(answers):
    answers = [re.sub(r"[^a-z]", "", str(a).lower()) for a in answers]           # «Yes.», «YES!» = yes
    y = sum(1 for a in answers if a == "yes"); n = sum(1 for a in answers if a == "no")
    if len(answers) == 2 and y == 2:
        return "confirmed"
    if len(answers) == 2 and n == 2:
        return "rejected"
    if len(answers) < 4:
        return "more"
    return "confirmed" if y >= 3 else "rejected" if n >= 3 else "unresolved"


def overlap(a, b, x, y):
    return max(0.0, min(b, y) - max(a, x))


def voice_name(e):
    """the voice a sample plays: the reads' «voice» (majority), else the name in their «sign» («pause button on The Anchor card»)"""
    names = [r.get("voice", "") for r in e.get("reads", []) if r.get("playing") == "yes" and r.get("voice")]
    if not names:
        for r in e.get("reads", []):
            m = re.search(r"\bon (?:the )?([A-Z][\w'’-]*(?: [A-Z][\w'’-]*)*)", r.get("sign", ""))
            if r.get("playing") == "yes" and m:
                names.append(m.group(1))
    if not names:
        return ""
    best = max(set(names), key=names.count)
    return re.sub(r"^the\s+", "", best.strip(), flags=re.I)


def name_toks(name):
    return {t for t in toks(name) if len(t) >= 3 and t not in {"the", "card", "voice", "track", "sample"}}


SAMPLES = "transcript/samples.json"   # review r2: its OWN file. transcript/voices.json is the second-voice file (voice-gain, sfx-plan,
                                      # captions, audio-polish, finalcut replay read every span in it as a voice to lift)


def hand_spans(doc):
    return [s for s in doc.get("spans", []) if s.get("class") == "playback" and s.get("by") == "hand"]


def ensure(J, log=print, dry=False, reread=False):
    """reads, confirms, grows and writes; -> (confirmed {clip: [(a, b)]}, [unresolved candidates, each with its 'cause'], $ spent)"""
    J = Path(J)
    wdoc = json.load(open(J / "transcript/words.json"))
    cands = nominate(wdoc, J)
    vp = J / SAMPLES
    doc = json.load(open(vp)) if vp.exists() else {}
    old = J / "transcript/voices.json"                 # spans an earlier build wrote into the second-voice file move here
    if old.exists():
        od = json.load(open(old))
        moved = [x for x in od.get("spans", []) if x.get("class") == "playback"]
        if moved:
            doc.setdefault("spans", [])
            doc["spans"] += [x for x in moved if x.get("by") == "hand" and x not in doc["spans"]]
            od["spans"] = [x for x in od.get("spans", []) if x.get("class") != "playback"]
            if not od["spans"] and set(od) <= {"spans"}:
                old.unlink()
            else:
                json.dump(od, open(old, "w"), indent=1)
            log(f"playback: {len(moved)} span(s) moved out of transcript/voices.json (the second-voice file) into {SAMPLES}")
    hand = hand_spans(doc)
    cache_p = J / "review/playback.json"
    cache = json.load(open(cache_p)) if cache_p.exists() else {}
    seen = cache.get("spans", {})
    K = lambda c: f"{c['clip']}@{c['start']}-{c['end']}"
    if dry:
        for c in cands:
            log(f"  candidate {c['clip']} {c['start']:.2f}-{c['end']:.2f} ({c['why']}): «{c['text'][:70]}»")
        return {}, [], 0.0
    if reread:                                            # a tie or an unclear read is read again with fresh frames
        for k, e in seen.items():
            if decide(e.get("answers", [])) in ("unresolved", "more"):
                e["answers"], e["reads"] = [], []
    def by_hand(c):
        h = [s for s in hand if Path(s.get("clip") or "").name == c["clip"]
             and overlap(c["start"], c["end"], float(s["start"]), float(s["end"])) >= 0.5 * (c["end"] - c["start"])]
        return h[0].get("status", "confirmed") if h else None
    spent, err = 0.0, None
    for rnd in (0, 1):
        rnd_id = f"{time.time():.3f}-{rnd}"
        todo = [c for c in cands if not by_hand(c) and decide(seen.get(K(c), {}).get("answers", [])) == "more"]
        if not todo:
            break
        shots, where = [], {}
        for c in todo:
            raw = raw_of(J, c["clip"], wdoc); d = c["end"] - c["start"]
            nr = seen.get(K(c), {}).get("nread", len(seen.get(K(c), {}).get("answers", [])) // 2)   # rounds read so far, kept across --reread
            f0, f1 = OFFS[nr % len(OFFS)]
            ts = [c["start"] + (min(0.4, d / 4) if f0 is None else f0 * d), c["start"] + f1 * d]
            for t in ts:
                url = frame(raw, t)
                if url is None:
                    continue
                lab = len(shots) + 1
                shots.append((lab, url)); where[lab] = (c, round(t, 2))
        got, usd, err = read_frames(shots, log)
        if not shots:
            err = "no frame could be read from the raw (missing or unreadable)"
        spent += usd
        for lab, (c, t) in where.items():
            if lab not in got:                            # a failed or missing read is never cached as an answer: the next run reads again
                continue
            e = seen.setdefault(K(c), dict(c, answers=[], reads=[]))
            a, sign, voice = got[lab]
            e["answers"].append(a); e["reads"].append(dict(t=t, playing=a, sign=sign, voice=voice))
            e["read_round"] = rnd_id
        for c in todo:                                    # one round = one new pair of frame times, whatever came back
            e = seen.get(K(c))
            if e is not None and e.get("read_round") == rnd_id:
                e["nread"] = e.get("nread", (len(e["answers"]) - 2) // 2) + 1
            else:
                c["_noread"] = True
        if err and not got:
            break
    conf, unres, rows = {}, [], []
    for c in cands:
        e = seen.get(K(c), dict(c, answers=[], reads=[]))
        h = by_hand(c)
        v = h if h in ("confirmed", "rejected") else decide(e.get("answers", []))
        if v == "more" or v == "unresolved":
            v = "unresolved"
            e["cause"] = ("no frame of the raw could be read there" if c.get("_noread") and not err else
                          err if (err and len(e.get("answers", [])) < 4) else
                          "the frames do not say whether a sample plays (a tie or unclear reads)")
        e["verdict"] = v; e["by"] = "hand" if h else "vision"; rows.append(e)
        if v == "unresolved":
            unres.append(e)
    # a SAME-TEXT pair is two samples only when both play and their reads name two DIFFERENT voices (review r2: a retake she films
    # while a generated video autoplays reads «playing» on both copies; Documentary vs Librarian is the demo)
    at = {(e["clip"], round(e["start"], 2)): e for e in rows}
    was = {k: q["verdict"] for k, q in at.items()}       # judged on the reads, before this rule rejects either copy
    for e in rows:
        if e["by"] != "vision" or e["verdict"] != "confirmed" or not e.get("pairs"):
            continue
        mine = voice_name(e)
        for p0 in e["pairs"]:
            q = at.get((e["clip"], p0))
            if q is None or was[(e["clip"], p0)] != "confirmed":
                if not mine:                              # review r3: an UNNAMED «playing» copy of a line she also says plainly is her retake
                    e["verdict"] = "rejected"; e["note"] = (f"same text as {p0:.1f} s (not playing there) and no voice name read: "
                                                             "her retake while something played on screen, not a sample")
                    break
                continue                                  # a NAMED card reading a script she also read herself: a sample on its own
            theirs = voice_name(q)
            if mine and theirs and name_toks(mine) == name_toks(theirs):
                e["verdict"] = "rejected"; e["note"] = (f"same text as {p0:.1f} s, both read «playing» under ONE voice name «{mine}»: "
                                                         "her retake (or one sample replayed), not two samples")
                break
            if not mine or not theirs:                    # review r3: no names to tell them apart is unclear evidence: a stop, never a guess
                e["verdict"] = "unresolved"; e["cause"] = (f"same text as {p0:.1f} s, both read «playing», but the frames name no two voices "
                                                            f"(«{mine}» / «{theirs}»): a person decides with a hand span (with its voice)")
                break
    # GROW each vision-confirmed span over the words its sentence split off, when the far word's frame still says playing
    names = {voice_name(e) for e in rows if e["verdict"] == "confirmed"} - {""}
    stop_t = set().union(*[name_toks(n) for n in names]) if names else set()
    grow_todo = []
    for e in rows:
        if e["verdict"] != "confirmed" or e["by"] == "hand":
            continue
        e.setdefault("grow", {})
        W = [w for c in wdoc["clips"] if Path(c["clip"]).name == e["clip"] for w in c["words"] if "start" in w]
        for side in ("before", "after"):
            if side in e["grow"]:
                continue
            seq = [w for w in W if float(w["end"]) <= e["start"] + 0.02][::-1] if side == "before" else \
                  [w for w in W if float(w["start"]) >= e["end"] - 0.02]
            edge, far, run = (e["start"] if side == "before" else e["end"]), None, []
            for w in seq:
                gap = (edge - float(w["end"])) if side == "before" else (float(w["start"]) - edge)
                if gap >= GAP_MIN or HER.search(str(w["w"])) or (set(toks(w["w"])) & stop_t) \
                        or abs(float(w["start" if side == "before" else "end"]) - (e["start"] if side == "before" else e["end"])) > GROW_MAX:
                    break
                far = w; run.append(w); edge = float(w["start"]) if side == "before" else float(w["end"])
            if far is None:
                e["grow"][side] = None
            else:                                         # the far word, and the word half way in: the farthest that still plays wins
                grow_todo.append((e, side, far))
                if len(run) >= 3:
                    grow_todo.append((e, side, run[len(run) // 2 - 1]))
    if grow_todo:
        shots, where = [], {}
        for e, side, w in grow_todo:
            url = frame(raw_of(J, e["clip"], wdoc), (float(w["start"]) + float(w["end"])) / 2)
            if url is not None:
                lab = len(shots) + 1; shots.append((lab, url)); where[lab] = (e, side, w)
        got, usd, err2 = read_frames(shots, log)
        spent += usd
        for lab, (e, side, w) in where.items():
            if lab in got:
                a, sign, voice = got[lab]
                to = float(w["start"] if side == "before" else w["end"])
                g = e["grow"].get(side)
                reach = lambda x: -x["to"] if side == "before" else x["to"]
                if g is None or (a == "yes" and (g.get("playing") != "yes" or reach(dict(to=to)) > reach(g))):
                    e["grow"][side] = dict(to=to, playing=a, sign=sign, voice=voice)
    for e in rows:
        g = e.get("grow") or {}
        e["a"], e["b"] = e["start"], e["end"]
        if (g.get("before") or {}).get("playing") == "yes":
            e["a"] = round(g["before"]["to"], 2)
        if (g.get("after") or {}).get("playing") == "yes":
            e["b"] = round(g["after"]["to"], 2)
        e["voice_name"] = voice_name(e)
        if e["verdict"] == "confirmed":
            conf.setdefault(e["clip"], []).append((e["a"], e["b"]))
    unres = [e for e in rows if e["verdict"] == "unresolved"]
    cache = dict(spans=seen, usd=round(cache.get("usd", 0) + spent, 4), at=time.strftime("%Y-%m-%d %H:%M"), model=MODEL)
    (J / "review").mkdir(exist_ok=True)
    json.dump(cache, open(cache_p, "w"), indent=1)
    other = [s for s in doc.get("spans", []) if s.get("class") != "playback"]          # written FIRST: the cut, the hearing and the board read it
    doc["note"] = "demo samples she plays (workflows/playback.py, C2); a person adds {class: playback, by: hand, status, clip, start, end}"
    auto = [dict(clip=e["clip"], start=e["a"], end=e["b"], voice=e["voice_name"] or "demo sample", **{"class": "playback"},
                 status="confirmed", by="vision", text=e["text"][:120], evidence=e.get("reads", []), grow=e.get("grow"))
            for e in rows if e["verdict"] == "confirmed" and e["by"] == "vision"]
    for h in hand:
        if h.get("status", "confirmed") == "confirmed" and float(h["end"]) - float(h["start"]) >= SAMPLE_MIN:
            conf.setdefault(Path(h.get("clip") or "").name, []).append((float(h["start"]), float(h["end"])))
    doc["spans"] = other + hand + auto
    json.dump(doc, open(vp, "w"), indent=1)
    for e in rows:
        log(f"  playback {e['verdict']:10s} {e['clip']} {e['a']:.2f}-{e['b']:.2f} «{e['text'][:60]}» ({e['by']}"
            f"{', ' + e['voice_name'] if e['voice_name'] else ''}) [{', '.join(r['playing'] + ': ' + r['sign'][:40] for r in e.get('reads', []))}]")
    log(f"playback: {len(cands)} candidate(s), {sum(len(v) for v in conf.values())} confirmed, {len(unres)} unresolved, ${spent:.3f} this run")
    return conf, unres, spent


def samples(J):
    """[{clip, start, end, text, voice}] confirmed playback spans >= SAMPLE_MIN s in transcript/samples.json, in time order"""
    p = Path(J) / SAMPLES
    out = []
    if p.exists():
        for s in json.load(open(p)).get("spans", []):
            if s.get("class") == "playback" and s.get("status", "confirmed") == "confirmed" \
                    and float(s["end"]) - float(s["start"]) >= SAMPLE_MIN:
                v = s.get("voice", "")
                if s.get("by") == "hand" and not v:      # review r3: a person's span is its own sample: never merged with another by a missing name
                    v = f"hand{int(round(float(s['start']) * 100))}"
                out.append(dict(clip=Path(s.get("clip") or "").name, start=float(s["start"]), end=float(s["end"]),
                                text=s.get("text", ""), voice=v))
    return sorted(out, key=lambda s: (s["clip"], s["start"]))


def spans(J):
    """{clip: [(a, b)]} of the confirmed playback spans >= SAMPLE_MIN s"""
    out = {}
    for s in samples(J):
        out.setdefault(s["clip"], []).append((s["start"], s["end"]))
    return out


def inside(play, clip, a, b, share=0.5):
    """True when [a, b] of `clip` is at least `share` inside a confirmed playback span"""
    d = max(0.01, b - a)
    return any(overlap(a, b, x, y) / d >= share for x, y in play.get(Path(clip).name, []))


def words_inside(play, clip, words, share=0.5):
    """True when at least `share` of these words (their midpoints) are inside a playback span: a sentence joined across a pause
    (skool-cut GAP_SENT 0.95 s) can hold her words AND a sample, so the words decide, never the sentence's whole span"""
    ws = [w for w in words if "start" in w]
    if not ws:
        return False
    sp = play.get(Path(clip).name, [])
    n = sum(1 for w in ws if any(x - 0.05 <= (float(w["start"]) + float(w["end"])) / 2 <= y + 0.05 for x, y in sp))
    return n / len(ws) >= share


def mistakes(J, wdoc):
    """{(clip, start): why} samples she played by MISTAKE: her words in the RECALL_S before X (outside every sample) name another
    sample's voice W, never X's; she says W AGAIN between X and the next sample Y (within RECALL_S before Y); Y plays W.
    No voice name said again = no mis-play."""
    S = samples(J)
    out = {}
    def her(W, t0, t1, clip):
        got = set()
        for w in W:
            t = float(w["start"])
            if t0 <= t < t1 and not any(x["clip"] == clip and x["start"] - 0.05 <= t <= x["end"] + 0.05 for x in S):
                got |= set(toks(w["w"]))
        return got
    for i, s in enumerate(S):
        mine = name_toks(s["voice"])
        if not mine:
            continue
        W = [w for c in wdoc.get("clips", []) if Path(c["clip"]).name == s["clip"] for w in c["words"] if "start" in w]
        said = her(W, s["start"] - RECALL_S, s["start"] - 0.02, s["clip"])
        if said & mine:
            continue                                          # she named this very voice: she meant to play it
        for y in S[i + 1:i + 2]:                              # the NEXT sample only: she corrects herself at once
            if y["clip"] != s["clip"] or y["start"] - s["end"] > PAIR_S:
                break
            again = her(W, max(s["end"], y["start"] - RECALL_S), y["start"] - 0.02, s["clip"])
            hit = said & again & name_toks(y["voice"])
            if hit and not (name_toks(y["voice"]) & mine):
                out[(s["clip"], round(s["start"], 2))] = (f"she asked for «{' '.join(sorted(hit))}» right before it, {s['voice'] or 'another voice'} "
                                                           f"played, and {y['voice']} plays at {y['start']:.1f} s (a mis-play)")
                break
    return out


def voice_at(J, clip, t):
    """the voice name of the confirmed sample holding raw time t of `clip`, '' for one with no name, None outside every sample"""
    for s in samples(J):
        if s["clip"] == Path(clip).name and s["start"] - 0.05 <= t <= s["end"] + 0.05:
            return s["voice"] if s["voice"] != "demo sample" else ""
    return None


def two_voices(J, clip1, t1, clip2, t2):
    """True when both times sit in samples whose voices carry two DIFFERENT names: the same text read twice is the demo. The same
    name, or no name, is a line said twice (review r2: never downgrade a retake on the screen alone)"""
    a, b = voice_at(J, clip1, t1), voice_at(J, clip2, t2)
    return bool(a) and bool(b) and name_toks(a) != name_toks(b)


def coverage(J, segs, wdoc, abandoned=None):
    """(problems, stay_out) for a cut: every confirmed sample >= SAMPLE_MIN is kept whole (>= KEPT_WHOLE) and in time order, unless
    it is a mis-play or sits in a take she abandoned with «cut cut» (then it is a stay-out with its reason)"""
    S = samples(J)
    bad = mistakes(J, wdoc)
    problems, stay = [], []
    first_pos = {}
    for s in S:
        why = bad.get((s["clip"], round(s["start"], 2)))
        if why:
            stay.append(dict(s, why=why)); continue
        if any(overlap(s["start"], s["end"], x, y) > 0 for x, y in (abandoned or {}).get(s["clip"], [])):
            stay.append(dict(s, why="inside a take she abandoned with «cut cut»")); continue
        ks = [(k, q) for k, q in enumerate(segs) if Path(q.get("clip") or "").name == s["clip"]
              and overlap(s["start"], s["end"], float(q["start"]), float(q["end"])) > 0]
        frac = sum(overlap(s["start"], s["end"], float(q["start"]), float(q["end"])) for _, q in ks) / max(0.01, s["end"] - s["start"])
        dup = max((overlap(float(p["start"]), float(p["end"]), float(q["start"]), float(q["end"]))
                   for i, (_, p) in enumerate(ks) for _, q in ks[i + 1:]), default=0.0)
        if dup > 0.1:                                     # review r5 (A): the same raw seconds kept twice = the sample plays twice
            problems.append(f"PLAYBACK a demo sample she plays is in the cut TWICE ({dup:.2f} s of raw used twice): "
                            f"raw {s['start']:.2f}-{s['end']:.2f} ({s['clip']}) «{s['text'][:60]}»")
            continue
        if frac < KEPT_WHOLE:
            problems.append(f"PLAYBACK a demo sample she plays is {'missing from' if frac < 0.05 else f'only {frac:.0%} in'} the cut: "
                            f"raw {s['start']:.2f}-{s['end']:.2f} ({s['clip']}) {s['voice'] or ''} «{s['text'][:60]}» "
                            "(put it back: workflows/skool-takes.py <job> --playback --apply)")
        elif ks:
            first_pos[(s["clip"], s["start"])] = ks[0][0]
    bad_order = False                                     # within ONE clip only: a multi-clip cut may reorder whole clips
    for cl in {k[0] for k in first_pos}:
        pos = [first_pos[k] for k in sorted(k for k in first_pos if k[0] == cl)]
        bad_order |= pos != sorted(pos)
    if bad_order:
        problems.append("PLAYBACK the demo samples she plays are out of their recorded order in the cut")
    return problems, stay


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--reread", action="store_true", help="read a tie / unclear span again with fresh frames")
    a = ap.parse_args()
    _, unres, _ = ensure(a.job, dry=a.dry, reread=a.reread)
    for e in unres:
        print(f"BLOCKER: PLAYBACK unresolved {e['clip']} {e['start']:.2f}-{e['end']:.2f} «{e['text'][:60]}»: {e.get('cause')}. "
              "Fix: re-run with --reread, or a person who read the raw there adds a span to transcript/samples.json "
              '{"class": "playback", "by": "hand", "status": "confirmed" | "rejected", "clip", "start", "end"} (kept on every re-run)')
    sys.exit(2 if unres else 0)


if __name__ == "__main__":
    main()
