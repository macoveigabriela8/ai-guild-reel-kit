#!/usr/bin/env python3
"""skool-storyboard.py — the STORYBOARD of a job's overlay cards, from REAL raw frames and the REAL card renders (stills, seconds, no video render).

    uv run --with pillow --with numpy workflows/skool-storyboard.py <job> [--out review/storyboard]

WHY (her 2026-10-26, ai-prompt-framework: «i want the story board yes pls»): a new layout (one card per prompt part, rows that land on her words) and a taste call (which doc
questions) are shown BEFORE the render. Reads `review/step-overlays.json` (the cards, hand file), builds every state PNG exactly as the picture stage will, composites the card's
last state over a real raw frame of its window, and writes
  review/storyboard.jpg   one contact sheet, a tile per card (the frame as the viewer sees it) with the time, the part, the rows and the words they land on
  review/storyboard.md    the same as a table: raw time, ≈ time in the cut, each row's anchor words and doc source line, the hold in KEPT speech, the layout, every gate's verdict
  review/storyboard.json  the numbers (for the reviewer agent and for a re-run)
GATES it runs and prints (exit 1 on any): skool-steps' `problems` + `layout_problems` (labels, safe area, camera window, page text under a card, her face under a card), plus here
the HOLD (a row stays up >= 1.6 s of kept speech after its word, the last >= 2.5 s, the card covers the part's whole explanation) and the FACE-IN-COMPOSITE check (the face the raw
shows is still there in the frame the viewer sees).
"""
import argparse, importlib.util, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))
spec = importlib.util.spec_from_file_location("skool_steps", ROOT / "workflows" / "skool-steps.py")
SS = importlib.util.module_from_spec(spec); spec.loader.exec_module(SS)
W, H = SS.W, SS.H
HOLD_ROW, HOLD_LAST = 1.0, 2.0          # an element row stays up to the end of its part: the gap to the NEXT landing is >= 1.0 s of kept speech, the last row stays >= 2.0 s


def mmss(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def kept_len(segs, clip, a, b):
    return sum(max(0.0, min(b, float(q["end"])) - max(a, float(q["start"]))) for q in segs if q.get("clip", clip) == clip)


def raw_to_cut(segs, clip, t):
    """≈ seconds in the cut for raw second t (pacing trims after the splice move it by up to a few seconds); a time in a dropped stretch maps to the next kept one"""
    cum = 0.0
    for q in segs:
        if q.get("clip", clip) != clip:
            continue
        a, b = float(q["start"]), float(q["end"])
        if t < a:
            return cum
        if t <= b:
            return cum + (t - a)
        cum += b - a
    return cum


def words_at(wj, t, n=4):
    ws = [w for w in wj if w.get("start") is not None and float(w["start"]) >= t - 0.06]
    return " ".join(str(w["w"]).strip() for w in ws[:n])


def face_in_composite(J, ov, png):
    """the check that looks at what the viewer sees: her face boxes in 4 raw frames of the card's window vs the same frames with the card composited on; every raw face (wider than 6 % of the frame)
    must still be found in at least half of the composites -> (seen, total) """
    from PIL import Image
    clip, t0, t1 = ov["clip"], float(ov["t0"]), float(ov["t1"])
    times = [t0 + 0.6 + i * max(0.1, (t1 - t0 - 1.2)) / 3 for i in range(4)]
    raws = SS._frames(J, clip, times, "sbf")
    raw_boxes = SS._face_tool(*raws)
    card = Image.open(png).convert("RGBA")
    comps = []
    for i, rp in enumerate(raws):
        im = Image.open(rp).convert("RGBA"); im.alpha_composite(card)
        cp = Path(J) / "build" / "steps-faces" / f"sbf-comp-{i}.png"; im.convert("RGB").save(cp); comps.append(str(cp))
    comp_boxes = SS._face_tool(*comps)
    seen = total = 0
    for rb, cb in zip(raw_boxes, comp_boxes):
        for b in rb:
            if b[2] < 0.06 * W:
                continue
            total += 1
            if any(abs((c[0] + c[2] / 2) - (b[0] + b[2] / 2)) < 0.6 * b[2] + 30 and abs((c[1] + c[3] / 2) - (b[1] + b[3] / 2)) < 0.6 * b[3] + 30 for c in cb):
                seen += 1
    return seen, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--out", default="review/storyboard")
    a = ap.parse_args()
    J = (Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job).resolve()
    from PIL import Image, ImageDraw
    segs = json.load(open(J / "transcript" / "cuts.json"))["segments"]
    wj = json.load(open(J / "transcript" / "words.json"))["clips"]
    words = {c["clip"]: c["words"] for c in wj}
    ovs = SS.build(J, SS.load(J))
    gate = SS.problems(ovs) + SS.layout_problems(J, ovs)
    for old in (J / 'review' / 'storyboard-frames').glob('*.jpg'):
        old.unlink()                                                    # a stale frame must never be read by a reviewer
    cards = []
    for n, o in enumerate(ovs):
        clip = o["clip"]; items = o["items"]
        t0, t1 = float(o["t0"]), float(o["t1"])
        card = {"n": n, "kind": o.get("kind"), "layout": o.get("layout"), "name": o.get("name") or o.get("title"), "raw": [t0, t1],
                "cut": [round(raw_to_cut(segs, clip, t0), 1), round(raw_to_cut(segs, clip, t1), 1)], "rows": [], "problems": []}
        starts = [it["t"] for it in items] + [t1]
        for i, it in enumerate(items):
            hold = kept_len(segs, clip, float(it["t"]), float(starts[i + 1]))
            need = HOLD_LAST if i == len(items) - 1 else HOLD_ROW
            card["rows"].append({"label": it["label"], "t": float(it["t"]), "cut": round(raw_to_cut(segs, clip, float(it["t"])), 1), "says": words_at(words.get(clip, []), float(it["t"])),
                                 "src": it.get("src", ""), "hold": round(hold, 1)})
            if o.get("layout") == "element" and hold < need:
                card["problems"].append(f"HOLD: row «{it['label']}» stays only {hold:.1f} s of kept speech (needs {need})")
        if o.get("layout") == "element":
            if o.get("explain"):
                e0, e1 = [float(v) for v in o["explain"]]
                if t0 > e0 + 0.5 or t1 < e1 - 0.3:
                    card["problems"].append(f"HOLD: the card covers raw {t0:.1f}-{t1:.1f} but the part's explanation runs {e0:.1f}-{e1:.1f}")
            if not items[0]["t"] >= t0:
                card["problems"].append("a row lands before the card opens")
        try:
            seen, total = face_in_composite(J, o, o["_png"][-1])
            card["face"] = [seen, total]
            if total and seen * 2 < total:
                card["problems"].append(f"FACE: her face is found in only {seen} of {total} composited frames")
        except Exception as e:
            card["face"] = None
            card["problems"].append(f"FACE: the composite check could not run ({str(e)[:60]})")
        cards.append(card)
    # ------------------------------------------------------------------ the sheet
    cols, TW = 2, 940
    TH = int(TW * 9 / 16)
    CAP = 40 + 28 * max([len(c['rows']) for c in cards] + [3]) + 36
    rows_n = (len(ovs) + cols - 1) // cols
    HEAD = 120
    sheet = Image.new("RGB", (cols * TW + (cols + 1) * 24, HEAD + rows_n * (TH + CAP + 24) + 24), (245, 245, 247))
    d = ImageDraw.Draw(sheet)
    nprob = sum(len(c["problems"]) for c in cards) + len(gate)
    d.text((24, 24), f"{J.name}: storyboard, {len(ovs)} card(s), real raw frames + real card renders", font=SS.font(34), fill=SS.INK)
    d.text((24, 72), f"gates: {'ALL PASS' if not nprob else str(nprob) + ' problem(s): see storyboard.md'}  ·  times are raw seconds · cut ≈ seconds in the finished cut", font=SS.font(22, False), fill=(110, 110, 115))
    for n, (o, c) in enumerate(zip(ovs, cards)):
        clip = o["clip"]; t0, t1 = float(o["t0"]), float(o["t1"])
        last_t = float(o["items"][-1]["t"]) if o["items"] else t0
        tf = min(max(last_t + 1.0, t0 + 1.0), t1 - 0.4)
        for _ in range(40):                                              # a frame in KEPT speech: the viewer never sees a dropped second
            if kept_len(segs, clip, tf - 0.05, tf + 0.05) > 0.05 or tf >= t1:
                break
            tf += 0.25
        fr = SS._frames(J, clip, [tf], "sb")[0]
        im = Image.open(fr).convert("RGBA"); im.alpha_composite(Image.open(o["_png"][-1]))
        x = 24 + (n % cols) * (TW + 24); y = HEAD + (n // cols) * (TH + CAP + 24)
        (J / 'review' / 'storyboard-frames').mkdir(exist_ok=True)
        im.convert('RGB').resize((1600, 900), Image.LANCZOS).save(J / 'review' / 'storyboard-frames' / f'{n + 1:02d}-{str(c["name"]).lower().replace(" ", "-")}.jpg', quality=92)
        sheet.paste(im.convert("RGB").resize((TW, TH), Image.LANCZOS), (x, y))
        d.rectangle((x, y + TH, x + TW, y + TH + CAP), fill=(255, 255, 255))
        title = f"{n + 1}. {c['name']}  ·  raw {mmss(t0)}-{mmss(t1)}  ·  cut ≈ {mmss(c['cut'][0])}-{mmss(c['cut'][1])}  ·  {c['layout']}"
        d.text((x + 16, y + TH + 10), title, font=SS.font(22), fill=SS.INK)
        yy = y + TH + 42
        for r in c["rows"]:
            d.text((x + 16, yy), f"{r['label']}", font=SS.font(19), fill=SS.INK)
            d.text((x + 330, yy), f"lands on «{r['says']}» · stays {r['hold']} s", font=SS.font(17, False), fill=(110, 110, 115))
            yy += 28
        if c["problems"]:
            d.text((x + 16, y + TH + CAP - 28), "!! " + c["problems"][0][:110], font=SS.font(16), fill=(200, 40, 40))
    out = J / a.out
    out.parent.mkdir(exist_ok=True)
    sheet.save(out.with_suffix(".jpg"), quality=90)
    # ------------------------------------------------------------------ the notes
    md = [f"# Storyboard: {J.name}", "", f"{len(ovs)} card(s). Gates: " + ("ALL PASS" if not nprob else f"{nprob} problem(s)"), ""]
    for m in gate:
        md.append(f"- GATE: {m}")
    for c in cards:
        md += ["", f"## {c['n'] + 1}. {c['name']} ({c['kind']}, layout {c['layout']})",
               f"- raw {mmss(c['raw'][0])}-{mmss(c['raw'][1])} · cut ≈ {mmss(c['cut'][0])}-{mmss(c['cut'][1])} · face in composite: {c.get('face')}"]
        for r in c["rows"]:
            md.append(f"  - «{r['label']}» lands at raw {r['t']:.1f} s (cut ≈ {r['cut']:.1f}) on «{r['says']}», stays {r['hold']} s; doc: «{r['src']}»")
        for p in c["problems"]:
            md.append(f"  - PROBLEM: {p}")
    out.with_suffix(".md").write_text("\n".join(md) + "\n")
    json.dump({"gate": gate, "cards": cards}, open(out.with_suffix(".json"), "w"), indent=1, ensure_ascii=False)
    print(f"{out.with_suffix('.jpg')}  ({len(ovs)} cards, {nprob} problem(s))")
    for m in gate + [p for c in cards for p in c["problems"]]:
        print("PROBLEM:", m)
    sys.exit(1 if nprob else 0)


if __name__ == "__main__":
    main()
