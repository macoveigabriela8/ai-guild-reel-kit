#!/usr/bin/env python3
"""skool-chapters.py — the double check of every chapter card (her 2026-10-16: "chapter cards are not perfectly synced ... too early or too late;
and the chapter name must make sense with what I talk about").

    uv run workflows/skool-chapters.py <job> [--apply] [--model sonnet]

THE LOGIC (lesson E20): a title is a promise of one thing (what / why / how) and the card opens on the first sentence that fulfils it; her announced plan is
the agenda; sentences around each card are labelled prev / this / next and the boundary comes from the labels; a second look checks the result.

Reads the kept sentences (transcript/cuts.json) and the cards (review/cut-report.json), shows both to ONE stripped headless Claude call and asks, per
card: which kept sentence is the FIRST one about the topic the title names (the activity starts there), and does the title make sense for the
section (1-3 plain words, her own vocabulary)? Every answer is checked here against the data before anything changes:
  - the sentence must exist in a kept segment (its first words are found in the segment's raw-time words);
  - TOO EARLY (the card sits before sentences that still belong to the previous topic) or TOO LATE (the topic has already started) -> the card
    moves to the segment that opens the topic; when the topic opens in the MIDDLE of a segment (a merged segment) the segment is split in the
    silence before that sentence's first word, so the card lands exactly there (one shared boundary, never overlapping);
  - a title that does not fit (a fragment, > 3 words, not what the section is about) -> renamed to the answer's 1-3 word title.
Without --apply nothing is written. Output: review/chapter-check.json + review/chapter-check.md. Soft by design: any failure leaves the cards as
they were and says so (the run never stops on this check).
"""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))

sys.path.insert(0, str(ROOT / "workflows/chapter-map"))
from names import RULES, name_problem

PROMPT = """You check the CHAPTER CARDS of a short online-course lesson (a teacher films her screen and talks). A chapter card is a full-screen title
that interrupts the video right BEFORE a section. Below are the kept sentences of the finished video, numbered by segment, and where each card sits
(a card shown before segment k appears right before the first word of segment k).

THE LOGIC (follow it exactly):
A. A title is a PROMISE of one specific thing, and the card goes on the first sentence where that promise starts being fulfilled.
   "What is X" = the definition of X. "Why X" = the reason / the problem X solves / why we need it. "How X" / "Build X" = the doing, the steps.
   "X anatomy / parts" = looking at the pieces. A name that is only a noun names what is shown.
   So a section that opens with a definition ("what is JSON? JSON is a message type...") is NOT "Why JSON" until she turns to the reason ("...they have to talk
   the same language", "the problem it solves").
B. If she announces a plan or agenda anywhere ("Here's the plan: first what X is, then the problem it solves, then we build Y"), the chapters mirror
   that agenda, in that order, each card where she begins that item. Quote the agenda sentence in "agenda" (empty if none) and name the agenda item
   each card matches in "agenda_item".
C. For EVERY segment from 4 before each card to 8 after it (stay inside the lesson), label what it is about: "prev" = the previous chapter's topic or the
   lesson intro, "this" = the promise of THIS card's title, "next" = the next chapter's topic. Wrap-up or a signpost sentence that announces the new
   topic ("Now let's talk about why...") counts as "this". Label honestly sentence by sentence; do not label by where the card currently sits.
D. A card is too EARLY when sentences labelled "prev" come after it, too LATE when "this" sentences come before it. If the topic starts in the MIDDLE of a
   segment (its first sentences are "prev"), give the exact first 5 to 8 words of the sentence where "this" starts in "start_text" (copy them as written), else "".
E. TITLE: 1 to 3 plain words, a YouTube-style chapter name a viewer reads alone, in her vocabulary, naming what the section really is (by A). If the
   section is mostly something else than the title promises, "title_ok" is false and "better_title" names it (1 to 3 words); if instead the section
   contains the promised thing LATER, keep the title and move the card (D). Prefer moving the card when the title matches the agenda item.

{rules}

KEPT SENTENCES (segment number: text), with the cards marked:
{body}

Answer with ONE JSON object:
{{"agenda": "<the plan sentence or empty>",
  "cards": [{{"card": <card number>, "agenda_item": "<item or empty>",
             "labels": [{{"seg": <n>, "about": "prev|this|next"}}],
             "start_seg": <first segment about "this">, "start_text": "<exact words or empty>",
             "title_ok": true|false, "better_title": "<1-3 words or empty>", "why": "<fifteen words>"}}]}}"""


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def words_of(text):
    return [norm(w) for w in text.split() if norm(w)]


def check(J, log=print, apply=True, model="sonnet", _second=False):
    from skool_common import claude_json
    J = Path(J)
    cuts_p, rep_p = J / "transcript/cuts.json", J / "review/cut-report.json"
    if not cuts_p.exists() or not rep_p.exists():
        return {"status": "no cuts or no cut-report", "cards": []}
    cd = json.load(open(cuts_p)); segs = cd["segments"]
    rd = json.load(open(rep_p)); cards = rd.get("cards") or []
    if not cards:
        return {"status": "no chapter cards", "cards": []}
    marks = {}
    for n, c in enumerate(cards):
        marks.setdefault(int(c["before_seg"]), []).append(f"[CARD {n}: «{c['title']}» is shown before segment {c['before_seg']}]")
    body = "\n".join(("\n".join(marks.get(i, [])) + "\n" if i in marks else "") + f"{i}: {s.get('transcript', '')}" for i, s in enumerate(segs))
    obj, cost = claude_json(PROMPT.format(body=body[:60000], rules=RULES), model=model, budget=1.0, log=J / "review/claude-chapters.txt")
    rec_agenda = str(obj.get("agenda") or "").strip()
    ans = {int(a["card"]): a for a in obj.get("cards", []) if isinstance(a, dict) and "card" in a}
    wj = json.load(open(J / "transcript/words.json"))
    allw = {c["clip"]: c["words"] for c in wj["clips"]}
    out, splits = [], []
    for n, c in enumerate(cards):
        a = ans.get(n)
        rec = {"card": n, "title": c["title"], "before_seg": c["before_seg"], "actions": []}
        out.append(rec)
        if a is None:
            rec["actions"].append("no answer: left as it was"); continue
        try:
            ss = int(a["start_seg"])
        except Exception:
            rec["actions"].append("unreadable start_seg: left as it was"); continue
        lab = sorted(((int(x["seg"]), str(x.get("about", "")).lower()) for x in (a.get("labels") or []) if isinstance(x, dict) and "seg" in x), key=lambda x: x[0])
        if lab:                                                # the boundary the labels show wins over a free answer: first segment from which no «prev» follows
            last_prev = max((k for k, v in lab if v == "prev"), default=None)
            nxt = next((k for k, v in lab if v == "this" and (last_prev is None or k > last_prev)), None)
            if nxt is not None and nxt != ss:
                rec["actions"].append(f"labels put the topic's start at segment {nxt}, not {ss}: the labels win")
                ss = nxt
            rec["labels"] = lab
        if not (0 < ss < len(segs)):
            rec["actions"].append(f"start_seg {ss} out of range (a card cannot open the video): left as it was"); continue
        rec["start_seg"] = ss; rec["why"] = str(a.get("why", ""))[:100]
        st = str(a.get("start_text") or "").strip()
        target = ss                                            # the segment that should open with the card
        if st:
            seg = segs[ss]; ws = allw.get(seg["clip"], [])
            want = words_of(st)[:4]
            hit = None
            inside = [(i, w) for i, w in enumerate(ws) if seg["start"] - 0.02 <= w["start"] and w["end"] <= seg["end"] + 0.05]
            toks = [norm(w["w"]) for _, w in inside]
            for k in range(len(toks) - len(want) + 1):
                if toks[k:k + len(want)] == want:
                    hit = k; break
            if hit is None:
                rec["actions"].append(f"start_text «{st[:50]}» not found in segment {ss}: card moved to the segment start only")
            elif hit == 0 or inside[hit][1]["start"] - seg["start"] < 0.6:
                pass                                           # it opens the segment (within 0.6 s): no split
            else:
                w0 = inside[hit][1]; prev = inside[hit - 1][1]
                T = min((prev["end"] + w0["start"]) / 2, w0["start"] - 0.08)
                if T - seg["start"] >= 0.8 and seg["end"] - T >= 0.8:
                    splits.append((ss, T, w0["start"], st))
                    rec["actions"].append(f"segment {ss} split at {T:.2f} s (raw) so the card opens on «{st[:50]}»")
                else:
                    rec["actions"].append("split would leave a piece under 0.8 s: card moved to the segment start only")
        old = c["before_seg"]
        if ss != old:
            rec["actions"].append(f"{'too EARLY' if ss > old else 'too LATE'}: card moves from segment {old} to {ss}")
        rec["target_seg"] = target
        better = str(a.get("better_title") or "").strip()
        if a.get("title_ok") is False and not name_problem(better) and better.lower() != c["title"].lower():
            rec["rename"] = better; rec["actions"].append(f"title «{c['title']}» -> «{better}»")
        elif a.get("title_ok") is False:
            rec["actions"].append(f"title «{c['title']}» judged not fitting, no usable replacement: left as it was")
    changed = any(r["actions"] and any(("moves" in x or "split" in x or "->" in x) for x in r["actions"]) for r in out)
    if apply and changed:
        import shutil
        shutil.copy(cuts_p, J / "transcript/cuts.pre-chapters.json"); shutil.copy(rep_p, J / "review/cut-report.pre-chapters.json")
        split_at = {}                                                      # old segment index -> (word start, T)
        for ss, T, wstart, st in sorted(splits, key=lambda x: -x[0]):      # back to front: an earlier split never moves a later index
            s0 = segs[ss]; t = s0.get("transcript", "")
            pos = t.lower().find(" ".join(st.split()[:4]).lower())
            a_txt, b_txt = (t[:pos].strip(), t[pos:].strip()) if pos > 0 else (t, t)
            segs[ss:ss + 1] = [dict(s0, end=round(T, 3), transcript=a_txt), dict(s0, start=round(T, 3), transcript=b_txt)]
            split_at[ss] = wstart
        new_cards = [dict(c) for c in cards]
        for r in out:
            tgt = r.get("target_seg")
            if tgt is None:
                continue
            c = new_cards[r["card"]]
            shift = sum(1 for k in split_at if k < tgt)
            if tgt in split_at:
                g = segs[tgt + shift + 1]; c["first_t"] = round(split_at[tgt], 3)          # the second half opens on the topic's first word
            else:
                g = segs[tgt + shift]; c["first_t"] = round(g["start"] + 0.06, 3)
            c["first_clip"] = g["clip"]
            if r.get("rename"):
                c["title"] = r["rename"]
        for c in new_cards:                                                # before_seg exactly as skool-fast.SE_reindex_cards computes it
            hit = next((i for i, g in enumerate(segs) if g["clip"] == c.get("first_clip", g["clip"]) and g["end"] > c["first_t"] - 0.05), None)
            if hit is not None:
                c["before_seg"] = hit
        cd["segments"] = segs
        json.dump(cd, open(cuts_p, "w"), indent=1)
        rd["cards"] = new_cards
        json.dump(rd, open(rep_p, "w"), indent=1)
    res = {"agenda": rec_agenda, "status": ("applied" if apply and changed else "changed (dry run)" if changed else "all cards in place"), "cost_usd": round(cost, 3), "cards": out}
    (J / "review/chapter-check.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    md = ["# Chapter card double check", ""] + [f"- «{r['title']}» (card {r['card']}, before segment {r['before_seg']}): " + ("; ".join(r["actions"]) or "in place, title fits") + (f"  [{r.get('why', '')}]" if r.get("why") else "") for r in out]
    (J / "review/chapter-check.md").write_text("\n".join(md) + "\n")
    if apply and changed and not _second:                  # a second, independent look at the corrected cards: if it still wants to move one, say so (never loop)
        try:
            again = check(J, log=lambda *_: None, apply=False, model=model, _second=True)
            res["second_opinion"] = again["status"]
            if again["status"] != "all cards in place":
                res["second_opinion_actions"] = [f"«{r['title']}»: " + "; ".join(r["actions"]) for r in again["cards"] if r["actions"]]
        except Exception as e:
            res["second_opinion"] = f"not run ({str(e)[:80]})"
    log("chapters: " + res["status"] + " - " + "; ".join(f"«{r['title']}»: " + (", ".join(r["actions"]) or "ok") for r in out)[:300])
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job"); ap.add_argument("--apply", action="store_true"); ap.add_argument("--model", default="sonnet")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    r = check(J.resolve(), apply=a.apply, model=a.model)
    print(json.dumps({k: v for k, v in r.items() if k != "cards"}))
    for c in r["cards"]:
        print(f"  «{c['title']}»", "; ".join(c["actions"]) or "ok")


if __name__ == "__main__":
    main()
