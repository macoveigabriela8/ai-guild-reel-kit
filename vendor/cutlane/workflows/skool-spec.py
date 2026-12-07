#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""skool-spec.py — the graphics SPEC of a Skool video: ONE Claude call from the cut transcript + a validator that holds her rules (edit-skool-video, P2).

  uv run workflows/skool-spec.py <job> [--lane screen|talk] [--model sonnet] [--brief brief.md]
  uv run workflows/skool-spec.py <job> --validate            # re-validate review/spec.json (after a hand edit); exit 1 on errors

Reads outputs/<job>.transcript.json (the cut-clock words), transcript/cuts.json (segments, "sid", "title"), review/cut-report.json (chapter cards),
the brief. Writes review/spec.json: every item with its anchor RESOLVED to cut-clock seconds, so skool-finish.py needs nothing else.

THE MENU (a fixed one: the Claude call picks from it, it cannot invent a graphic):
  card      chapter card: FULL title, no icon, locked violet radial; decided by the cut (review/cut-report.json), copied here
  list      ONE list with ALL items on screen, each popping on its spoken word, staying until the last is said, leaving together
  number    a spoken number as huge clean white type with a soft shadow, NO blur, NO pill
  callout   a short big phrase/figure (like "80/20") popping on its word
  logo      official marks on frosted glass tiles, one per tool she NAMES, popping on the word, leaving together
  caption   an EMPHASIS caption: a key phrase (1-5 of her own words) where it makes a point land; the 3 allowed places; Jack Roberts type; scissors snip per word
  photos    her photos as two rim cards on their own blurred picture, a full cutaway (the approved Bali screen), voice continues
  cross     a crossed-out thing (one per video at most, only where she explicitly rejects it)
  hook / sting: always (not in the spec: the finisher does them)
The validator REJECTS (exit 1, named): a second cross, a list shown one item at a time, any "blur" key, a card shorter than its spoken title, an overlay in a forbidden zone,
a missing logo, an over-production limit (<=1 cross, <=1 callout, <=5 cards, <=1 list per 90 s, <=2 numbers per minute, <=3 captions per minute, no two on screen),
a graphic with an unresolvable anchor. Warnings (listed in the report, not blocking): a stretch over 12 s with only her face/screen and no graphic.
"""
import argparse, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, run, claude_json, norm_word, stamp, Log, job_dir, LOGOS, duration  # noqa: E402

ZONES = {"top-left", "top-right", "bottom", "left", "center", "auto"}
CAP_ZONES = {"top-left", "top-right", "bottom", "auto"}            # her rule 2026-10-14: captions ONLY in these 3 places ("auto" = the finisher picks the quietest of the three)
LIST_ZONES = {"left", "center"}
OFF_TYPES = {"number", "callout", "caption", "cross"}      # switched OFF unless --graphics (her rule 2026-10-15): not offered to the model, not accepted from a cached answer
SOFT_DROPS = []            # items dropped with a warning (not an error)
LIMITS = {"cross_max": 1, "callout_max": 1, "cards_max": 5, "list_per_s": 90, "numbers_per_min": 2, "captions_per_min": 3, "cap_hold_min": 1.5}
GAP_SENT, GAP_PUNCT = 0.55, 0.25

# ------------------------------------------------------------------ logos
def logo_slug(name):
    return re.sub(r"[^a-z0-9]+", "", name.lower().replace(".com", "").replace("+", "plus"))


def find_logo(name):
    slug = logo_slug(name)
    cands = [LOGOS / f"{slug}-1024.png", LOGOS / f"{slug}.png", LOGOS / f"{slug}-appicon-1024.png"]
    cands += sorted(LOGOS.glob(f"{slug}*1024.png")) + sorted(LOGOS.glob(f"{slug}*.png"))
    for c in cands:
        if c.exists():
            return c
    return None


def fetch_logo(name):
    """simple-icons 13.15.0 (jsdelivr), the official mark in its brand colour -> assets/logos/<slug>-1024.png. Returns the path or None."""
    slug = logo_slug(name)
    base = "https://cdn.jsdelivr.net/npm/simple-icons@13.15.0"
    svg = run("curl", "-sfL", "--max-time", "20", f"{base}/icons/{slug}.svg", check=False)
    if "<svg" not in svg:
        return None
    meta = run("curl", "-sfL", "--max-time", "30", f"{base}/_data/simple-icons.json", check=False)
    hexc = None
    try:
        for ic in json.loads(meta)["icons"]:
            if logo_slug(ic.get("title", "")) == slug:
                hexc = ic["hex"]; break
    except Exception:
        pass
    svg = svg.replace("<svg ", f'<svg fill="#{hexc or "1D1D1F"}" ', 1)
    tmp = LOGOS / f"{slug}.svg"
    tmp.write_text(svg)
    out = LOGOS / f"{slug}-1024.png"
    run("rsvg-convert", "-w", "1024", "-h", "1024", "--keep-aspect-ratio", "-o", out, tmp, check=False)
    return out if out.exists() else None


# ------------------------------------------------------------------ the cut-clock transcript
def cut_sentences(words):
    sents, cur = [], []
    def flush():
        if cur:
            sents.append({"id": len(sents), "t0": cur[0]["start"], "t1": cur[-1]["end"], "words": list(cur), "text": " ".join(w["text"] for w in cur)})
            cur.clear()
    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            if gap > GAP_SENT or (cur[-1]["text"].rstrip().endswith((".", "?", "!")) and gap > GAP_PUNCT):
                flush()
        cur.append(w)
    flush()
    return sents


def resolve_idx(anchor, sents):
    """{"c": sentence id, "word": text, "nth": 1} -> (sentence words, index of that word) or None"""
    if not isinstance(anchor, dict) or not isinstance(anchor.get("c"), int) or not (0 <= anchor["c"] < len(sents)):
        return None
    ws = sents[anchor["c"]]["words"]
    key, nth = norm_word(str(anchor.get("word", ""))), int(anchor.get("nth", 1) or 1)
    if not key:
        return ws, 0
    hits = [i for i, w in enumerate(ws) if norm_word(w["text"]) == key] or [i for i, w in enumerate(ws) if key in norm_word(w["text"]) or norm_word(w["text"]) in key and len(norm_word(w["text"])) > 2]
    if len(hits) < nth:
        return None
    return ws, hits[nth - 1]


def resolve(anchor, sents):
    """-> (start, end) of the anchored word on the cut clock, or None"""
    r = resolve_idx(anchor, sents)
    return (r[0][r[1]]["start"], r[0][r[1]]["end"]) if r else None


def phrase_times(anchor, phrase, sents):
    """one time per phrase word: the spoken words from the anchor on that match the phrase words in order (a missed word borrows the previous time + 0.14 s)"""
    r = resolve_idx(anchor, sents)
    ws, i0 = r
    out, j = [], i0
    for pw in phrase.split():
        key = norm_word(pw)
        k = next((m for m in range(j, min(len(ws), j + 4)) if norm_word(ws[m]["text"]) == key), None)
        if k is None:
            out.append(round((out[-1] + 0.14) if out else ws[i0]["start"], 3))
        else:
            out.append(ws[k]["start"]); j = k + 1
    return out


# ------------------------------------------------------------------ the call
PROMPT = """You plan the on-screen graphics of a Skool lesson video for Gabriela Macovei (AI Guild; the "n8n accelerator" series). The video is already cut; below is its transcript on the FINAL clock,
one sentence per line: `C<id> [<t0>-<t1>s] text`. Lane: {lane}. {lane_note}

You may ONLY use this menu (anything else is rejected by a validator):
 - list:    ONE list with ALL items on screen: she says "the six buckets ..." and names N things. items = [{{"label": "Leads", "emoji": "🎯", "anchor": {{"c": id, "word": "leads"}}}}, ...] (each item pops on ITS spoken word),
            "out": {{"c": id, "word": "hiring"}} (leaves together a little after the last item is said), zone "left" or "center". Use ONLY when she literally enumerates things.
 - number:  a spoken number/amount as huge clean type: {{"text": "90%", "label": "of the way", "anchor": {{"c": id, "word": "90%"}}, "hold": 2.6, "zone": "top-left"|"top-right"|"auto"}}.
 - callout: a short big phrase or ratio she says (like "80/20"): {{"text": "...", "anchor": ..., "hold": 2.6, "zone": "top-left"|"top-right"}}. At most ONE in the whole video.
 - logo:    official marks of tools she NAMES: {{"tools": [{{"name": "n8n", "anchor": {{"c": id, "word": "n8n"}}}}, ...], "zone": "left"|"top-left"|"top-right"}}. Only a tool she says aloud, and (screen lane) only when it is NOT already on screen.
 - caption: an EMPHASIS caption, NOT subtitles: {{"phrase": "left behind", "anchor": {{"c": id, "word": "left"}}, "payoff": ["behind"], "hold": 2.0, "zone": "top-left"|"top-right"|"bottom"}}: 1-5 of her own words, only where it makes a point land
            (a rule, a number, a punchline, the takeaway). At most 3 per minute, never two on screen at once.
 - photos:  her photos on screen (cutaway, her voice continues): {{"images": ["<path>", "<path>"], "anchor": {{"c": id, "word": "beautiful"}}, "hold": 3.0}}. ONLY the photos named in the brief below.
 - cross:   {{"text": "...", "anchor": ..., "zone": ...}} a thing she explicitly REJECTS. At most ONE in the whole video, and only if she really rejects something.
Her rules: as little as possible: every graphic must earn its place (a viewer should not notice "an effect", they should notice a point landing). No graphic on her face or on the working area of the screen.
Fewer is better: an empty list is a valid answer. Anchors name the sentence id and the exact spoken word (add "nth": 2 for the second occurrence of the word in that sentence).
{brief}
Answer with ONE JSON object only: {{"items": [{{"type": "...", ...}}], "notes": "one line on what you left out and why"}}

TRANSCRIPT:
{lines}
"""


def card_times(J):
    rep = json.load(open(J / "review/cut-report.json")); cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    clock, t = [], 0.0
    for sg in cuts:
        clock.append(t); t += sg["end"] - sg["start"]
    return [round(clock[c["before_seg"]], 1) for c in rep.get("cards", []) if c["before_seg"] < len(clock)]


def build(J, lane, model, brief_txt, log):
    tr = json.load(open(J / f"outputs/{J.name}.transcript.json"))
    words = [w for w in tr["words"] if w.get("type", "word") == "word"]
    sents = cut_sentences(words)
    lines = "\n".join(f"C{s['id']} [{s['t0']:.1f}-{s['t1']:.1f}s] {s['text']}" for s in sents)
    note = ("A SCREEN lesson: her screen with a small face bubble bottom-right. The screen IS the visual: graphics only where they add something the screen cannot (the photos in the brief" + ("" if OFF_TYPES else ", a key phrase, a number") + ")."
            if lane == "screen" else "A talking head: she sits right of centre, the left third of the frame is free for graphics.")
    note += f" Chapter cards (full-screen, graphics must not touch them) cut in at {card_times(J)} s: keep every graphic's whole life (anchor to ~3 s later) clear of those times."
    if lane == "screen":
        note += (" Every graphic is placed by the finisher on the quietest readable spot of the real picture with colours that contrast there (zone: always \"auto\"); still, fewer is better: "
                 "no logo of a tool already on screen, no list unless she literally enumerates.")
    prompt = PROMPT
    if OFF_TYPES:                                    # the model is only offered what will be kept: no wasted tokens, no item that can fail the validator and be thrown away anyway
        keep_, skip = [], False
        for ln in prompt.splitlines():
            m_ = re.match(r" - (\w+):", ln)
            if m_:
                skip = m_.group(1) in OFF_TYPES
            elif not ln.startswith(" ") :
                skip = False
            if not skip:
                keep_.append(ln)
        prompt = "\n".join(keep_).replace("Her rules:", "In THIS video only list, logo and photos are available (numbers, callouts, captions and crosses are switched off).\nHer rules:", 1) + "\n"
    p = prompt.format(lane=lane, lane_note=note, brief=("BRIEF FOR THIS VIDEO:\n" + brief_txt) if brief_txt else "", lines=lines)
    log(f"spec call: {len(sents)} sentences, model {model}")
    obj, cost = claude_json(p, model=model, budget=2.0, log=J / "review/claude-spec.txt")
    return obj, sents, cost


# ------------------------------------------------------------------ validate
def validate(spec, sents, cards, segs_clock, total):
    errs, warns = [], []
    items = spec["items"]
    typ = lambda t: [i for i in items if i["type"] == t]
    if len(typ("cross")) > LIMITS["cross_max"]:
        errs.append(f"{len(typ('cross'))} crosses (at most {LIMITS['cross_max']} per video, her rule 2026-10-14)")
    if len(typ("callout")) > LIMITS["callout_max"]:
        errs.append(f"{len(typ('callout'))} callouts (at most {LIMITS['callout_max']})")
    if len(cards) > LIMITS["cards_max"]:
        errs.append(f"{len(cards)} chapter cards (at most {LIMITS['cards_max']})")
    for it in items:
        for c in cards:
            if it["type"] != "photos" and it["t"] - 0.3 < c["t_cut"] < it["t_end"] + 0.3:
                errs.append(f"{it['type']} at {it['t']:.1f}s straddles the chapter card at {c['t_cut']:.1f}s")
            if it["type"] == "photos" and it["t"] - 0.3 < c["t_cut"] < it["t_end"] + 0.3:
                errs.append(f"photos at {it['t']:.1f}s straddles the chapter card at {c['t_cut']:.1f}s")
        if "blur" in json.dumps(it).lower():
            errs.append(f"{it['type']} at {it.get('t', 0):.1f}s mentions blur: no blurred backdrop behind numbers/words (her note 2026-10-14)")
        z = it.get("zone")
        if it["type"] == "caption" and z not in CAP_ZONES:
            errs.append(f"caption at {it['t']:.1f}s is in zone {z!r}: captions only in {sorted(CAP_ZONES)} (her rule 2026-10-14)")
        elif it["type"] == "list" and z not in LIST_ZONES:
            errs.append(f"list at {it['t']:.1f}s zone {z!r} not in {sorted(LIST_ZONES)}")
        elif it["type"] in ("number", "callout", "logo", "cross") and z not in ZONES:
            errs.append(f"{it['type']} at {it['t']:.1f}s has no valid zone ({z!r})")
        if it["type"] == "caption" and it["t_end"] - it["t"] < LIMITS["cap_hold_min"] - 1e-6:
            errs.append(f"caption at {it['t']:.1f}s held {it['t_end'] - it['t']:.1f}s (< {LIMITS['cap_hold_min']} s)")
        if it["type"] == "list" and len(it["items"]) < 2:
            errs.append(f"list at {it['t']:.1f}s has {len(it['items'])} item: a list shows ALL its items (>= 2)")
        if it["type"] == "list":
            ts = [x["t"] for x in it["items"]]
            if any(b < a for a, b in zip(ts, ts[1:])):
                errs.append(f"list at {it['t']:.1f}s: items not in spoken order")
            if it["t_end"] < max(ts) + 0.8:
                errs.append(f"list at {it['t']:.1f}s leaves before its last item has been on screen 0.8 s (all items stay until the last is said)")
        if it["type"] == "logo":
            for tl in it["tools"]:
                if not tl.get("file"):
                    errs.append(f"logo {tl['name']!r}: no official mark found or fetched")
        if it["type"] == "photos":
            for im in it["images"]:
                if not Path(im).exists():
                    errs.append(f"photos: {im} does not exist")
        if it["t"] < 0.4:
            errs.append(f"{it['type']} at {it['t']:.1f}s starts inside the hook")
    # per-minute limits
    for t, key, lim in (("number", "numbers_per_min", LIMITS["numbers_per_min"]), ("caption", "captions_per_min", LIMITS["captions_per_min"])):
        ts = sorted(i["t"] for i in typ(t))
        for k, a in enumerate(ts):
            if sum(1 for b in ts if a <= b < a + 60) > lim:
                errs.append(f"more than {lim} {t}s within 60 s from {a:.1f}s"); break
    ls = sorted(i["t"] for i in typ("list"))
    for a, b in zip(ls, ls[1:]):
        if b - a < LIMITS["list_per_s"]:
            errs.append(f"two lists {b - a:.0f} s apart (one list per {LIMITS['list_per_s']} s)")
    # two things on screen in the same zone at the same time (or two captions at all)
    occ = sorted(((i["t"], i["t_end"], i) for i in items), key=lambda x: x[0])
    for k, (a0, a1, A) in enumerate(occ):
        for b0, b1, B in occ[k + 1:]:
            if b0 >= a1:
                break
            if A["type"] == "photos" or B["type"] == "photos":
                errs.append(f"{A['type']} {a0:.1f}s overlaps {B['type']} {b0:.1f}s (a photos cutaway is alone)")
            elif A["type"] == "caption" and B["type"] == "caption":
                errs.append(f"two captions at once at {b0:.1f}s")
            elif A.get("zone") and A.get("zone") == B.get("zone"):
                errs.append(f"{A['type']} {a0:.1f}s and {B['type']} {b0:.1f}s share zone {A['zone']!r}")
    # chapter titles: SHORT and punchy (her note 2026-10-14: "few words, like YouTube chapters")
    for c in cards:
        if len(c["title"].split()) > 3 or len(c["title"]) > 24:
            errs.append(f"card {c['title']!r} is too long: chapter titles are 1-3 short punchy words")
    # silent stretch warning
    marks = sorted([(0, 0)] + [(i["t"], i["t_end"]) for i in items] + [(c["t_cut"], c["t_cut"]) for c in cards])
    last = 0.0
    for a, b in marks:
        if a - last > 12:
            warns.append(f"{last:.0f}-{a:.0f} s: 12 s+ with only her face/screen (fine for a screen lesson, check)")
        last = max(last, b)
    if total - last > 12:
        warns.append(f"{last:.0f}-{total:.0f} s: 12 s+ with only her face/screen")
    return errs, warns


def finalize(raw, sents, J, lane, log):
    """raw model output -> spec.json (anchors resolved, files found, times)"""
    rep = json.load(open(J / "review/cut-report.json"))
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    tcur, clock = 0.0, []                                        # cut-clock start of every segment
    for s in cuts:
        clock.append(round(tcur, 3)); tcur += s["end"] - s["start"]
    total = tcur
    cards = []
    for c in rep.get("cards", []):
        k = c["before_seg"]
        t_cut = clock[k] if k < len(clock) else total
        sp = c.get("spoken_seg")
        cards.append({"title": c["title"], "before_seg": k, "spoken_seg": sp, "t_cut": t_cut,
                      "spoken_text": cuts[sp]["transcript"] if sp is not None else None})
    items, bad = [], []
    for it in raw.get("items", []):
        t = it.get("type")
        if t in OFF_TYPES:                           # a cached answer from before the switch-off, or a model that ignored the menu
            continue
        try:
            if t == "list":
                its = []
                for x in it["items"]:
                    r = resolve(x["anchor"], sents)
                    if not r: raise ValueError(f"list item {x.get('label')!r}: anchor not found")
                    its.append({"label": x["label"], "emoji": x.get("emoji") or "", "t": r[0]})
                ro = resolve(it["out"], sents)
                if not ro: raise ValueError("list: 'out' anchor not found")
                items.append({"type": "list", "items": its, "zone": it.get("zone", "left"), "t": its[0]["t"], "t_end": round(max(ro[1], its[-1]["t"]) + 0.9, 2)})
            elif t in ("number", "callout", "cross"):
                r = resolve(it["anchor"], sents)
                if not r: raise ValueError(f"{t} {it.get('text')!r}: anchor not found")
                hold = float(it.get("hold", 2.6))
                items.append({"type": t, "text": it["text"], "label": it.get("label", ""), "zone": "auto" if lane == "screen" else it.get("zone", "top-left"), "t": r[0], "t_end": round(r[0] + max(hold, 2.0), 2)})
            elif t == "logo":
                tools = []
                for x in it["tools"]:
                    r = resolve(x["anchor"], sents)
                    if not r: raise ValueError(f"logo {x.get('name')!r}: anchor not found")
                    f = find_logo(x["name"]) or fetch_logo(x["name"])
                    if not f:                      # no official mark (e.g. a small CRM): never a redraw, never reject the whole spec (2026-10-15: "Semble" killed every card and graphic)
                        SOFT_DROPS.append(f"logo {x['name']!r} dropped: no official mark found or fetched (named aloud, shown by no logo)")
                        continue
                    tools.append({"name": x["name"], "t": r[0], "file": str(f)})
                if not tools:
                    continue
                items.append({"type": "logo", "tools": tools, "zone": it.get("zone", "left"), "t": tools[0]["t"], "t_end": round(tools[-1]["t"] + 2.6, 2)})
            elif t == "caption":
                r = resolve(it["anchor"], sents)
                if not r: raise ValueError(f"caption {it.get('phrase')!r}: anchor not found")
                hold = max(float(it.get("hold", 2.0)), 1.5)
                wt = phrase_times(it["anchor"], it["phrase"], sents)
                items.append({"type": "caption", "phrase": it["phrase"], "payoff": it.get("payoff", []), "zone": "auto" if lane == "screen" else it.get("zone", "top-left"), "t": wt[0], "word_t": wt,
                              "t_end": round(max(wt[-1] + 1.2, wt[0] + hold), 2)})
            elif t == "photos":
                r = resolve(it["anchor"], sents)
                if not r: raise ValueError("photos: anchor not found")
                hold = max(float(it.get("hold", 3.0)), 2.5)
                imgs = [str(Path(p).expanduser()) for p in it["images"]]
                # the second card lands ON the second spoken marker if given, else 0.9 s after the first
                r2 = resolve(it["anchor2"], sents) if it.get("anchor2") else None
                items.append({"type": "photos", "images": imgs, "t": r[0], "t2": round((r2[0] if r2 else r[0] + 0.9) + 0.05, 2), "t_end": round((r2[0] if r2 else r[0] + 0.9) + hold, 2)})
            else:
                raise ValueError(f"unknown menu item {t!r}")
        except (KeyError, ValueError, TypeError) as e:
            bad.append(f"{t}: {e}")
    return {"job": J.name, "lane": lane, "total_s": round(total, 2), "cards": cards, "segments_t": clock, "items": sorted(items, key=lambda i: i["t"]),
            "dropped_by_resolver": bad, "limits": LIMITS}, cuts, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--lane", default="screen", choices=["screen", "talk"])
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--brief", default=None)
    ap.add_argument("--graphics", action="store_true", help="also offer number / callout / caption / cross (off by default, as skool-edit.py)")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.graphics:
        OFF_TYPES.clear()
    J = job_dir(a.job)
    log = Log(J)
    brief = Path(a.brief).read_text().strip() if a.brief else (J / "brief.md").read_text().strip() if (J / "brief.md").exists() else ""
    tr = json.load(open(J / f"outputs/{J.name}.transcript.json"))
    sents = cut_sentences([w for w in tr["words"] if w.get("type", "word") == "word"])
    out_p = J / "review/spec.json"
    if a.validate:
        spec = json.load(open(out_p))
    else:
        st = None if a.force else stamp(J, "spec-raw")
        if st:
            raw, cost = st["raw"], st["cost"]
        else:
            raw, sents, cost = build(J, a.lane, a.model, brief, log)
            stamp(J, "spec-raw", {"raw": raw, "cost": cost})
        spec, cuts, total = finalize(raw, sents, J, a.lane, log)
        spec["cost_usd"] = round(cost, 3); spec["notes"] = raw.get("notes", "")
    rep = json.load(open(J / "review/cut-report.json"))
    cuts = json.load(open(J / "transcript/cuts.json"))["segments"]
    segs_clock = spec["segments_t"]
    errs, warns = validate(spec, sents, spec["cards"], segs_clock, spec["total_s"])
    errs += [f"resolver dropped: {b}" for b in spec.get("dropped_by_resolver", [])]
    warns += SOFT_DROPS
    spec["errors"], spec["warnings"] = errs, warns
    json.dump(spec, open(out_p, "w"), indent=1, ensure_ascii=False)
    log(f"spec: {len(spec['items'])} items {[i['type'] for i in spec['items']]}, {len(spec['cards'])} cards, errors {len(errs)}, warnings {len(warns)}")
    for e in errs:
        print("✗", e)
    for w in warns:
        print("·", w)
    if errs:
        sys.exit(1)
    print(f"✓ {out_p}")


if __name__ == "__main__":
    main()
