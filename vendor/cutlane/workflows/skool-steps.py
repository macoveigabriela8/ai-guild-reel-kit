#!/usr/bin/env python3
"""skool-steps.py — the plan list in the intro and the recap list in the outro, cheap, synced to the spoken sentences.

    uv run workflows/skool-steps.py <job> [--detect] [--preview]

WHY (her 2026-10-16, «in the intro I say "here are the steps": step 1 / 2 / 3, cheapest way to show these? ... and in the outro I recap: step 1, 2, 3.
The text to be synced with what I say»): a lesson that announces its steps and recaps them SHOWS them: ONE small white card (Apple elevation, Inter, her violet
once) that gains a row on the word that starts each spoken step. The row she is on is ink with a violet number, the rows already said turn green ticks.
Cost: a few PNGs per card + one ffmpeg overlay inside the picture segment encode (zero extra render time worth naming).

The spec is `projects/<job>/review/step-overlays.json` (a hand file always wins, `--detect` only writes it when absent):
  {"overlays": [{"clip": "<raw file name>", "title": "THE PLAN", "t0": 306.5, "t1": 331.8,
                 "pos": {"x": 330, "y": 570, "w": 780} | omitted = left column,
                 "items": [{"t": 306.88, "label": "Create a Unipile account"}, ...]}]}
All times are RAW clock seconds of that clip, so a re-cut never moves a row off its word.

SHOWN ON SCREEN vs ANNOUNCED (E97, her 2026-10-26: «I actually show the 3 things on screen, not overlay this, it is not a plan»): a plan or recap said over a SCREEN
RECORDING is first asked one question: are its steps READABLE ON THE SCREEN at the moment she says them (the tabs «Feed · Presets · Captions» she is pointing at)?
`screen_marks` reads a frame at each step's word with Apple Vision (the pii-scan shim, ~2 s once + 0.1 s a frame) and looks for the step's words in short text blocks.
  - 2 or more steps found, and at least 60 % of them  -> layout "mark": NO card, a rounded highlight border on each step's own words, appearing on its spoken word
    (the item's `box` = [x0, y0, x1, y1] in the 1920x1080 frame), the earlier ones dimmer. Her picture stays whole.
  - anything else (not on screen, the OCR failed, a doubt)  -> layout "full": the chapter-look card covers the screen, as before (a recap of what was done, a plan of
    things not yet shown). Nothing here can stop a run: any error falls back to the card. SKOOL_STEPS_MARK=0 turns the border off.
Word-by-word text sync was judged «only if easy»: it is not (a PNG state per word, +10x the states), so a row still appears whole on the word that starts it.
"""
import argparse, json, os, re, sys, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))
W, H = 1920, 1080
FONTS = ROOT / "assets" / "fonts"
INK, GREY, VIOLET, GREEN = (29, 29, 31), (134, 134, 139), (111, 0, 255), (52, 199, 89)
MARK_MIN_FOUND, MARK_MIN_SHARE = 2, 0.60                  # steps found on the screen, and their share of all steps, for «she is showing them» (E97)
MARK_STOP = {"the", "a", "an", "and", "or", "to", "your", "my", "of", "in", "with", "for", "from", "on", "it", "is", "our", "how"}
FADE = 0.22                      # a row / state fades in over 0.22 s and rises 18 px
RISE = 18

INTRO_MARK = ("here are the steps", "here is the plan", "here's the plan", "here are the steps", "the steps are", "this is the plan", "this is what we will do", "here is what we are going to do",
              "what you're going to learn", "what you are going to learn", "what you will learn", "what you'll learn", "what we're going to do", "what we are going to do", "what we will build",
              "we will cover", "we'll cover", "we are going to cover", "we're going to cover", "we are gonna cover", "we're gonna cover")
# her rules 2026-10-17 («only if I say we will cover this step 1/2/3 and my face is full screen, show the list with my full screen option», then «same rule in
# the outro: if I recap, show what we covered, the list, when I am full screen»): the announced plan AND the recap get a card, only when her face fills the frame
# for the whole announcement (never over a screen recording, where her face is the bubble); said several times, the kept full-screen take gets it
KINDS = ("plan", "recap")
RECAP_MARK = ("to sum up", "to recap", "let's recap", "to summarize", "to summarise", "in this lesson we covered", "in this lesson we did", "so to recap", "in summary")
END_MARK = ("keep up", "see you", "see you in", "bye", "thank you", "good luck", "that's it", "until next", "i will see you")
ORD = {"first", "second", "third", "fourth", "next", "then", "finally", "lastly", "last", "after", "now", "step"}


LEAD_ONLY = re.compile(r"^(a\s+)?(recap|to recap|the recap|summary|in summary|to sum up|what we covered|here'?s what we covered|what you learned)$", re.I)
COL_OH = 146                                             # a column card's width minus its label area (pads, number badge, gap)
MAX_LABEL = 34                                           # her 2026-10-26: «generally these must be concise, not long phrases» («HeyGen for video», «ElevenLabs for audio»)


def _meter():
    from PIL import Image, ImageDraw
    return ImageDraw.Draw(Image.new("RGB", (10, 10)))


def row_px(labels, tw, sizes=(34, 32, 30, 28, 26, 24, 22, 20)):
    """the biggest type size at which EVERY label stays on ONE row of width tw (her 2026-10-23 rule: an item never wraps); None when even the smallest wraps"""
    tmp = _meter()
    for px in sizes:
        f = font(px)
        if all(tmp.textlength(l, font=f) <= tw for l in labels):
            return px
    return None


def card_width(labels, room=820):
    """column-card width that fits the longest label on one row at 28 px (pad 44 + badge 52 + gap 28 each side as in render_state), clamped to the room beside her face"""
    tmp = _meter()
    need = COL_OH + max([tmp.textlength(l, font=font(28)) for l in labels] + [0]) + 6
    return int(max(420, min(room, need)))


def fit_label(label, tw):
    """deterministic fallback: drop trailing words until the label fits one row at 20 px (never wrap, never cut a word in half)"""
    ws = label.split()
    while len(ws) > 1 and row_px([" ".join(ws)], tw) is None:
        ws.pop()
    while len(ws) > 1 and ws[-1].lower() in ("with", "to", "of", "and", "for", "the", "a", "an", "in", "on", "via", "from", "your", "my", "our", "their", "its", "by", "at", "as", "into", "using", "+", "|", "&"):      # never end on a dangling word («Claude builds your», 2026-10-24)
        ws.pop()
    return " ".join(ws)


_FILLER = {"the", "a", "an", "your", "my", "our", "this", "that", "these", "those"}


def _brands():
    """product spellings from transcript-corrections.json -> [(regex, canonical)]: its own `phrases` («chat gpt» -> ChatGPT) and every camel-case canonical name in `auto`
    split into its parts («Eleven Labs» / «Hey Gen» -> ElevenLabs / HeyGen)"""
    try:
        d = json.load(open(ROOT / "transcript-corrections.json"))
    except Exception:
        return []
    out = []
    for k, v in (d.get("phrases") or {}).items():
        if isinstance(v, str) and re.search(r"[A-Za-z]{3}", k):
            out.append((re.compile(r"\b" + r"\s+".join(re.escape(x) for x in k.split()) + r"\b", re.I), v))
    for v in set(x for x in (d.get("auto") or {}).values() if isinstance(x, str)):
        parts = re.findall(r"[A-Z][a-z0-9]+|[a-z0-9]+", v)
        if len(parts) >= 2 and len(v) <= 24 and re.search(r"[a-z][A-Z]", v):
            out.append((re.compile(r"\b" + r"\s?".join(re.escape(x) for x in parts) + r"\b", re.I), v))
    return out


def concise(label):
    """E99 (her 2026-10-26: «1. HeyGen for video, ElevenLabs for audio, generally these must be concise, not long phrases»): a step label is a KEYWORD, not a sentence: product names spelled
    as the product spells them (Eleven Labs -> ElevenLabs), no leading «Use», no articles or possessives, never longer than MAX_LABEL (trailing words go, never a dangling one)"""
    l = " ".join(str(label).split()).rstrip(".")
    for rx, canon in _brands():
        l = rx.sub(canon, l)
    l = re.sub(r"^(use|using|to use)\s+", "", l, flags=re.I)
    ws = [w for w in l.split() if w.lower() not in _FILLER]
    l = " ".join(ws) or l
    while len(l) > MAX_LABEL and len(l.split()) > 1:
        l = " ".join(l.split()[:-1])
    ws = l.split()
    while len(ws) > 1 and ws[-1].lower() in ("with", "to", "of", "and", "for", "in", "on", "via", "from", "by", "at", "as", "into", "using", "then", "or", "but", "so", "because", "+", "|", "&"):
        ws.pop()
    l = " ".join(ws)
    return l[:1].upper() + l[1:] if l and l[0].islower() and not l.split()[0][0].isupper() and l.split()[0].lower() not in ("n8n",) else l


def problems(ovs):
    """the gate (her 2026-10-23 rule): no label that wraps onto a second row, no «Recap»-style item of its own, no empty or sentence-long label"""
    out = []
    for n, o in enumerate(ovs):
        labels = [it["label"] for it in o.get("items", []) if not it.get("plain")]
        for l in labels:
            if LEAD_ONLY.match(l.strip()):
                out.append(f"overlay {n} ({o.get('kind')}): item «{l}» is the heading's job, not an item")
            if not l.strip() or len(l) > MAX_LABEL:
                out.append(f"overlay {n} ({o.get('kind')}): label «{l[:30]}» is empty or longer than {MAX_LABEL} characters")
        lay = o.get("layout", "row")
        if lay == "column":
            tw = int((o.get("pos") or {}).get("w", 780)) - COL_OH
        elif lay == "element":
            tw = None                                                    # its own gate (element_problems) holds the labels
        elif lay == "full":
            lo_, hi_ = full_room(o, 36, len([it for it in o.get("items", []) if not it.get("plain")]))
            tw = int(min(W * 0.62, hi_ - lo_)) - int(_meter().textlength("1.  ", font=font(36)))      # render_full shrinks to 36 px at the smallest, inside the room left of her camera window
        else:
            tw = None
        if tw is not None and labels:
            if row_px(labels, tw, (20 if lay == 'column' else 36,)) is None:
                out.append(f"overlay {n} ({o.get('kind')}, {lay}): a label would wrap onto a second row in {tw} px: {[l for l in labels if row_px([l], tw, (20 if lay == 'column' else 36,)) is None]}")
    return out


def layout_problems(J, ovs):
    """the rendered-layout gate (2026-10-24, «Your fifth workflow»: the recap card ran off the right edge and nothing measured it): every state PNG's card
    (its opaque pixels) lies inside the frame with MARGIN - 16 px to spare, never touches a frame edge, and a label is never a cut-off phrase. -> [problem]"""
    import numpy as np
    from PIL import Image
    out = []
    for n, o in enumerate(ovs):
        for it in o.get("items", []):
            if it.get("cut_from"):
                out.append(f"overlay {n} ({o.get('kind')}): label «{it['label']}» was cut down from «{it['cut_from']}» to fit")
        if o.get("layout") == "full":
            fp = face_visible_problem(J, o)
            if fp:
                out.append(f"overlay {n}: " + fp)
            for k, png in enumerate(o.get("_png", [])):
                for ip in ink_problems(png, o.get("bubble")):
                    out.append(f"overlay {n} ({o.get('kind')}, full) state {k}: {ip}")
                    break
            continue
        if o.get("layout") == "mark":
            continue
        fo = face_overlap_problem(J, o)
        if fo:
            out.append(f"overlay {n}: " + fo)
        if o.get("layout") == "element":
            out += element_problems(J, o)
        if o.get("layout") == "image":
            continue
        for k, png in enumerate(o.get("_png", [])):
            a_ = np.asarray(Image.open(png).convert("RGBA"))[..., 3]
            ys, xs = np.where(a_ > 40)
            if not len(xs):
                continue
            x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
            if x0 < MARGIN - 16 or y0 < MARGIN - 16 or x1 > W - 1 - (MARGIN - 16) or y1 > H - 1 - (MARGIN - 16):
                out.append(f"overlay {n} ({o.get('kind')}) state {k}: the card spans x {x0}-{x1}, y {y0}-{y1}: outside the frame's safe area")
                break
    return out


def face_visible_problem(J, ov, k=None):
    """E99: the check that would have caught «her hands in the window, her face under the card» (clone-yourself 2026-10-26). Composite the card's rendered state over the RAW frames of its
    window, exactly what the viewer sees, and look for her face: wherever the raw shows her LIVE camera face (workflows/face_boxes.py --bubble), the composite must show a face there
    in at least half of the sampled frames (hands may hide it for a moment). -> "" (fine, or not measurable) or the problem"""
    from PIL import Image
    try:
        clip, t0, t1 = ov["clip"], float(ov["t0"]), float(ov["t1"])
        times = [t0 + 0.4 + i * max(0.1, (t1 - t0 - 0.8)) / 4 for i in range(5)]
        raws = _frames(J, clip, times, "qa")
        seed = _face_tool("--bubble", *raws)
        if not seed:
            return ""                                                          # no live camera face found in the raw: nothing to protect
        fx, fy, fw, fh = seed["face"]
        out = Path(J) / "build" / "steps-faces" / "qa-card.png"
        items = ov.get("items") or []
        render_full(ov, (len(items) - 1) if k is None else k, out)
        card = Image.open(out).convert("RGBA")
        comps = []
        for i, rp in enumerate(raws):
            im = Image.open(rp).convert("RGBA"); im.alpha_composite(card)
            cp = Path(J) / "build" / "steps-faces" / f"qa-comp-{i}.png"; im.convert("RGB").save(cp); comps.append(str(cp))
        seen = 0
        for boxes in _face_tool(*comps):
            if any(abs((b[0] + b[2] / 2) - (fx + fw / 2)) < 0.6 * fw + 30 and abs((b[1] + b[3] / 2) - (fy + fh / 2)) < 0.6 * fh + 30 for b in boxes):
                seen += 1
        if seen * 2 < len(comps):
            return (f"overlay ({ov.get('kind')}, full): her face is NOT visible through the card's window (seen in {seen} of {len(comps)} frames; "
                    f"the window {ov.get('bubble')} vs her live face at x {fx:.0f}-{fx + fw:.0f}, y {fy:.0f}-{fy + fh:.0f})")
    except Exception as e:
        print(f"[steps] face check skipped ({type(e).__name__}: {str(e)[:80]})")
    return ""


def face_overlap_problem(J, ov):
    """E99b: a card, a row or a picture never covers her face. Composite-free geometry on what the viewer sees: the card's rendered PNG (its opaque pixels) against every face
    detected in 5 raw frames of its window (workflows/face_boxes.py); more than 3 % of a face's box covered = a problem. A face printed on the page (a thumbnail) is not hers:
    only faces wider than 6 % of the frame count. -> "" or the problem"""
    import numpy as np
    from PIL import Image
    try:
        pngs = ov.get("_png") or []
        if not pngs:
            return ""
        a = np.asarray(Image.open(pngs[-1]).convert("RGBA"))[..., 3] > 40
        clip, t0, t1 = ov["clip"], float(ov["t0"]), float(ov["t1"])
        raws = _frames(J, clip, [t0 + 0.4 + i * max(0.1, (t1 - t0 - 0.8)) / 4 for i in range(5)], "ovl")
        for boxes in _face_tool(*raws):
            for x, y, w_, h_, _s in boxes:
                if w_ < 0.06 * W:
                    continue
                x0, y0, x1, y1 = max(0, int(x)), max(0, int(y)), min(W, int(x + w_)), min(H, int(y + h_))
                if x1 > x0 and y1 > y0 and a[y0:y1, x0:x1].mean() > 0.03:
                    return (f"overlay ({ov.get('kind')}, {ov.get('layout')}): the card covers her face ({a[y0:y1, x0:x1].mean():.0%} of its box, face at x {x0}-{x1}, y {y0}-{y1})")
    except Exception as e:
        print(f"[steps] face overlap check skipped ({type(e).__name__}: {str(e)[:80]})")
    return ""


def check_layout(J):
    """build the cards and run every gate: -> [problem] (empty = the cards are safe to render)"""
    ovs = build(J, load(J))
    return problems(ovs) + layout_problems(J, ovs)


def font(px, bold=True):
    from PIL import ImageFont
    return ImageFont.truetype(str(FONTS / ("Inter-Bold.otf" if bold else "Inter-Regular.otf")), px)


def wrap(draw, text, f, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=f) <= width or not cur:
            cur = t
        else:
            lines.append(cur); cur = w
    return lines + ([cur] if cur else [])


def render_state(ov, k, out):
    """PNG of the card with rows 0..k visible (row k active, the earlier ones ticked)"""
    from PIL import Image, ImageDraw, ImageFilter
    pos = ov.get("pos") or {}
    cw = int(pos.get("w", 780))
    pad, badge, gap = 36, 52, 22                         # COL_OH = 2*36 + 52 + 22: tight enough that «Google Slides template with dynamic values» fits one row in the narrow room beside her face
    ft = font(24)
    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    tw = cw - 2 * pad - badge - gap
    px = row_px([it["label"] for it in ov["items"] if not it.get("plain")], tw) or 24          # an item NEVER wraps (her 2026-10-23 rule): the type shrinks, `problems()` fails what still does not fit
    fl = font(px)
    rows = []
    for it in ov["items"][:k + 1]:
        ls = wrap(tmp, it["label"], fl, tw + (badge + gap if it.get("plain") else 0))
        rows.append((ls, (len(ls) * 46 + 30) if it.get("plain") else max(badge, len(ls) * 46) + 30))
    title_h = 64
    ch = pad + title_h + sum(h for _, h in rows) + pad - (30 if rows else 54) + 10
    x0 = int(pos.get("x", 72)); y0 = int(pos.get("y", (H - ch) // 2))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 12, x0 + cw, y0 + 12 + ch), radius=34, fill=(0, 0, 0, 70))      # Apple's one soft elevation: ~4 % / blur 40 / y 12
    layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(20)))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, x0 + cw, y0 + ch), radius=34, fill=(255, 255, 255, 250))
    d.text((x0 + pad, y0 + pad - 4), ov.get("title", "THE PLAN"), font=ft, fill=(VIOLET if ov.get("ticks") is False else GREY) + (255,), spacing=0)
    y = y0 + pad + title_h - 10
    numbered = [i for i, it in enumerate(ov["items"][:k + 1]) if not it.get("plain")]
    last_num = numbered[-1] if numbered else -1
    bwm = max([badge] + [int(d.textlength(str(it["count"]), font=font(30))) + 24 for it in ov["items"] if it.get("count")])    # the widest pill sets the label column
    for i, (ls, h) in enumerate(rows):
        it = ov["items"][i]
        if it.get("plain"):                                     # the goal line («we connect n8n to WhatsApp»): ink text, no number
            for j, ln in enumerate(ls):
                d.text((x0 + pad, y + 2 + j * 46), ln, font=fl, fill=INK + (255,))
            y += h
            continue
        active = i == last_num
        num = it.get("count") or numbered.index(i) + 1                  # E103: her own number (47 · 1 · 4) on a contents card
        cx, cy = x0 + pad + badge // 2, y + badge // 2
        bw = max(badge, int(d.textlength(str(num), font=font(30))) + 24)       # E103: a two-digit count gets a pill, never a crammed circle (Apple review)
        oval = (cx - badge // 2, cy - badge // 2, cx - badge // 2 + bw, cy + badge // 2)
        cx = cx - badge // 2 + bw // 2
        if active:
            d.rounded_rectangle(oval, radius=badge // 2, fill=VIOLET + (255,))
            fn = font(30)
            n = str(num)
            d.text((cx - d.textlength(n, font=fn) / 2, cy - 19), n, font=fn, fill=(255, 255, 255, 255))
        elif ov.get("ticks") is False:                          # a preview of what is coming is not «done»: a quiet numbered badge (her 2026-10-26 plan card: the six prompt parts)
            d.rounded_rectangle(oval, radius=badge // 2, fill=(236, 236, 241, 255))
            fn = font(30); n = str(num)
            d.text((cx - d.textlength(n, font=fn) / 2, cy - 19), n, font=fn, fill=(110, 110, 115, 255))
        else:
            d.ellipse((cx - badge // 2, cy - badge // 2, cx + badge // 2, cy + badge // 2), fill=GREEN + (255,))
            d.line([(cx - 11, cy + 1), (cx - 3, cy + 10), (cx + 12, cy - 9)], fill=(255, 255, 255, 255), width=6, joint="curve")
        col = INK if active else (110, 110, 115)
        for j, ln in enumerate(ls):
            d.text((x0 + pad + bwm + gap, y + 2 + j * 46), ln, font=fl, fill=col + (255,))
        y += h
    layer.save(out)
    return (x0, y0, cw, ch)


def render_row(ov, k, out):
    """her 2026-10-17 («show them in 1 row only», «n8n + whatsapp / unipile setup / scan QR code / webhook»): ONE white bar along the bottom, centred on
    the frame, a pill per step that appears on its word (number badge violet on the step she is on, green tick on the ones said), anchored so no pill ever
    moves when the next one arrives; the type shrinks until the whole row fits the frame"""
    from PIL import Image, ImageDraw, ImageFilter
    items = ov["items"]
    pad_x, pad_y, badge, gap_in, gap_it = 34, 22, 44, 14, 34
    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    for px in (32, 30, 28, 26, 24):
        fl = font(px)
        widths = [(0 if it.get("plain") else badge + gap_in) + tmp.textlength(it["label"], font=fl) for it in items]
        total = 2 * pad_x + sum(widths) + gap_it * (len(items) - 1)
        if total <= W - 160:
            break
    bh = badge + 2 * pad_y
    x0 = int((W - total) / 2); y0 = int((ov.get("pos") or {}).get("y_row", H - 64 - bh))
    if k < 0:
        Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(out)              # state 0 (the announcement before the first step): nothing yet
        return (x0, y0, 0, bh)
    xs, x = [], x0 + pad_x
    for wd in widths:
        xs.append(x); x += wd + gap_it
    right = int(xs[k] + widths[k] + pad_x)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 12, right, y0 + 12 + bh), radius=bh // 2, fill=(0, 0, 0, 70))       # Apple's one soft elevation
    layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(20)))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, right, y0 + bh), radius=bh // 2, fill=(255, 255, 255, 250))
    numbered = [i for i, it in enumerate(items[:k + 1]) if not it.get("plain")]
    last_num = numbered[-1] if numbered else -1
    ty = y0 + bh // 2 - int(fl.size * 0.62)
    for i in range(k + 1):
        it, xi = items[i], xs[i]
        if i > 0:                                                         # a thin separator between pills
            sx = xi - gap_it // 2
            d.line([(sx, y0 + bh * 0.3), (sx, y0 + bh * 0.7)], fill=(210, 210, 215, 255), width=2)
        if it.get("plain"):                                               # the goal («n8n + WhatsApp»): ink, no number
            d.text((xi, ty), it["label"], font=fl, fill=INK + (255,))
            continue
        active = i == last_num
        cx, cy = xi + badge // 2, y0 + bh // 2
        if active:
            d.ellipse((cx - badge // 2, cy - badge // 2, cx + badge // 2, cy + badge // 2), fill=VIOLET + (255,))
            fn = font(26); n = str(numbered.index(i) + 1)
            d.text((cx - d.textlength(n, font=fn) / 2, cy - 17), n, font=fn, fill=(255, 255, 255, 255))
        else:
            d.ellipse((cx - badge // 2, cy - badge // 2, cx + badge // 2, cy + badge // 2), fill=GREEN + (255,))
            d.line([(cx - 10, cy + 1), (cx - 3, cy + 9), (cx + 11, cy - 8)], fill=(255, 255, 255, 255), width=5, joint="curve")
        d.text((xi + badge + gap_in, ty), it["label"], font=fl, fill=(INK if active else (110, 110, 115)) + (255,))
    layer.save(out)
    return (x0, y0, right - x0, bh)


def _frames(J, clip, times, tag):
    """1920x1080 PNGs of the raw at these times -> [path]"""
    import subprocess
    d = Path(J) / "build" / "steps-faces"; d.mkdir(parents=True, exist_ok=True)
    out = []
    for i, t in enumerate(times):
        p = d / f"{tag}-{i}.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(0.0, t):.2f}", "-i", str(Path(J) / "raw" / clip), "-frames:v", "1", "-vf", f"scale={W}:{H}", str(p)], check=True)
        out.append(str(p))
    return out


def _face_tool(*args):
    import subprocess
    r = subprocess.run(["uv", "run", "--quiet", str(ROOT / "workflows/face_boxes.py"), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=180)
    return json.loads(r.stdout.strip().splitlines()[-1])


def bubble_rect(J, clip, t, span=None):
    """her camera bubble on a screen recording -> (x0, y0, x1, y1) in 1920x1080. E99 (clone-yourself 2026-10-26: the plan card covered her face, its window showed her hands):
    the LIVE face (a face that moves, in a corner column) seeds it, the pixels that change between 7 frames of the same stretch grow it, its true edges are the strongest straight
    edges just outside (workflows/face_boxes.py --bubble). The light-page measure below is only the fallback for a recording with no face to find."""
    t0, t1 = span if span else (t - 3.0, t + 3.0)
    try:
        times = [t0 + 0.3 + i * max(0.1, (t1 - t0 - 0.6)) / 6 for i in range(7)]
        res = _face_tool("--bubble", *_frames(J, clip, times, "bub"))
        if res and res.get("bubble"):
            return tuple(int(v) for v in res["bubble"])
    except Exception:
        pass
    return _bubble_rect_light(J, clip, t)


def _bubble_rect_light(J, clip, t):
    """the old measure: the dense non-white block in the lower-right of the frame (a LIGHT page only; it searches the lower 45 % and clips a taller bubble)"""
    import subprocess
    import numpy as np
    from PIL import Image
    tmp = Path(J) / "build" / "steps-bubble.png"
    tmp.parent.mkdir(exist_ok=True)
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(Path(J) / "raw" / clip), "-frames:v", "1", "-vf", f"scale={W}:{H}", str(tmp)], check=True)
        im = np.asarray(Image.open(tmp).convert("RGB")).astype(np.float32)
        x0r, y0r = int(W * 0.6), int(H * 0.55)
        sub = im[y0r:, x0r:]
        dark = ((sub.mean(axis=2) < 200) | (sub.max(axis=2) - sub.min(axis=2) > 40)) & (sub.max(axis=2) > 28)     # the recording's pure-black bottom strip is not the bubble
        cols = np.where(dark.mean(axis=0) > 0.25)[0]; rows = np.where(dark.mean(axis=1) > 0.25)[0]
        if len(cols) > 60 and len(rows) > 40:
            c0, c1, r0, r1 = int(cols.min()), int(cols.max()) + 1, int(rows.min()), int(rows.max()) + 1
            for _ in range(2):                                               # refine inside the box: the screen's own dark edges are not the bubble
                box = dark[r0:r1, c0:c1]
                cc = np.where(box.mean(axis=0) > 0.85)[0]; rr = np.where(box.mean(axis=1) > 0.85)[0]
                if len(cc) > 60 and len(rr) > 40:
                    c0, c1, r0, r1 = c0 + int(cc.min()), c0 + int(cc.max()) + 1, r0 + int(rr.min()), r0 + int(rr.max()) + 1
            def longest(ok):                                                    # the widest continuous run: the bubble, not a thin border line beside it
                best, cur, st = (0, 0), 0, 0
                for i_, v in enumerate(list(ok) + [False]):
                    if v:
                        st = i_ if cur == 0 else st; cur += 1
                    else:
                        if cur > best[1] - best[0]:
                            best = (st, st + cur)
                        cur = 0
                return best
            ca, cb = longest(dark[r0:r1, c0:c1].mean(axis=0) >= 0.6); c0, c1 = c0 + ca, c0 + cb
            ra, rb = longest(dark[r0:r1, c0:c1].mean(axis=1) >= 0.6); r0, r1 = r0 + ra, r0 + rb
            return (x0r + c0, y0r + r0, x0r + c1, y0r + r1)
    except Exception:
        pass
    return (1464, 804, 1888, 1060)


FULL_MARGIN, FULL_GAP = 120, 80                    # px: the card's text keeps this far from the frame edge, and this far from her camera window


def full_room(ov, px, n_steps):
    """E99b (clone-yourself, 2026-10-26: «text behind my camera, QA should have failed»): the horizontal room [x0, x1] the full card's text may use at type size px. Where her camera
    window shares the text block's rows, the room ends FULL_GAP before the window (a window on the right) or starts FULL_GAP after it (on the left); elsewhere the whole frame minus margins."""
    bx0, by0, bx1, by1 = ov.get("bubble") or (1464, 804, 1888, 1060)
    block_h = int(px * 0.42) + 40 + int(px * 1.28) * max(1, n_steps)
    top = int(H * 0.47 - block_h / 2); bot = top + block_h
    lo, hi = FULL_MARGIN, W - FULL_MARGIN
    if bot > by0 - 40 and top < by1 + 40:
        if (bx0 + bx1) / 2 >= W / 2:
            hi = min(hi, bx0 - FULL_GAP)
        else:
            lo = max(lo, bx1 + FULL_GAP)
    return lo, hi


def ink_problems(png, bubble=None):
    """E99b: the rendered card's TEXT (bright pixels on the dark violet stage) never touches her camera window (a band of 48 px round it) and never comes within 60 px of the frame edge.
    Measured on the real PNG, so a cut-off «ElevenLabs for aud|» fails whatever placed it. -> [problem]"""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGBA"))
    ink = (a[..., :3].max(axis=2) > 150) & (a[..., 3] > 200)
    out = []
    if bubble:
        x0, y0, x1, y1 = [int(v) for v in bubble]
        band = np.zeros_like(ink); band[max(0, y0 - 48):y1 + 48, max(0, x0 - 48):x1 + 48] = True; band[y0 - 3:y1 + 3, x0 - 3:x1 + 3] = False
        n = int((ink & band).sum())
        if n > 30:
            out.append(f"text touches or runs under her camera window ({n} text pixels within 48 px of it)")
    edge = np.ones_like(ink); edge[60:H - 60, 60:W - 60] = False
    if int((ink & edge).sum()) > 30:
        out.append("text comes within 60 px of the frame edge")
    return out


def render_full(ov, k, out):
    """her 2026-10-17 («in the intro show somehow full screen the 3 steps I mention, even though I am in the corner, aesthetic, maybe like the chapter cards,
    1. 2. 3.»): the chapter card's deep-violet radial stage over the whole screen, the goal as a small heading, the steps as huge white Inter Black lines
    «1. Unipile setup» on their words (the number in a light violet, the steps already said a touch dimmer), and her face bubble left visible through a
    window in the card (rounded, with a soft rim)"""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r_ = np.sqrt(((xx - W / 2) / W) ** 2 + ((yy - H * 0.47) / H) ** 2)
    tt = np.clip(1 - r_ / 0.72, 0, 1) ** 1.6
    vc, ve = np.array([37, 3, 89], np.float32), np.array([16, 4, 40], np.float32)
    base = np.clip(ve + (vc - ve) * tt[..., None], 0, 255).astype(np.uint8)
    card = Image.fromarray(base).convert("RGBA")
    items = ov["items"]
    head = next((it["label"] for it in items if it.get("plain")), ov.get("title", "THE PLAN"))
    steps = [it for it in items if not it.get("plain")]
    shown = [it for it in items[:k + 1] if not it.get("plain")] if k >= 0 else []
    d = ImageDraw.Draw(card)
    bx0, by0, bx1, by1 = ov.get("bubble") or (1464, 804, 1888, 1060)
    for px in (120, 110, 100, 92, 84, 76, 68, 60, 52, 46, 40, 36):          # one row per item, never wrapped: the type shrinks until the longest label fits the room LEFT of her camera window
        fs = font(px); fh = font(int(px * 0.42))
        lo_, hi_ = full_room(ov, px, len(steps))
        if max([d.textlength(f"{j + 1}.  {it['label']}", font=fs) for j, it in enumerate(steps)] + [d.textlength(head, font=fh)]) <= min(W * 0.62, hi_ - lo_):
            break
    lh = int(px * 1.28)
    block_h = int(px * 0.42) + 40 + lh * len(steps)
    y = int(H * 0.47 - block_h / 2)
    wmax = max([d.textlength(f"{j + 1}.  {it['label']}", font=fs) for j, it in enumerate(steps)] + [d.textlength(head, font=fh)])
    x = int(lo_ + (hi_ - lo_ - wmax) / 2)                                   # centred in the room between the frame margin and her camera window (the whole frame when the window is clear of the text)
    txt = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dt = ImageDraw.Draw(txt)
    shd = Image.new("RGBA", (W, H), (0, 0, 0, 0)); ds = ImageDraw.Draw(shd)
    dt.text((x, y), head, font=fh, fill=(200, 180, 255, 230))
    y += int(px * 0.42) + 40
    numw = max(d.textlength(f"{j + 1}.  ", font=fs) for j in range(max(1, len(steps))))       # one number column: every label starts on the same x
    for j, it in enumerate(shown):
        active = j == len(shown) - 1
        n = f"{j + 1}."
        al = 255 if active else 150
        ds.text((x, y + 7), n, font=fs, fill=(0, 0, 0, 110)); ds.text((x + numw, y + 7), it["label"], font=fs, fill=(0, 0, 0, 110))
        dt.text((x, y), n, font=fs, fill=(183, 148, 255, al))
        dt.text((x + numw, y), it["label"], font=fs, fill=(255, 255, 255, al))
        y += lh
    card = Image.alpha_composite(card, shd.filter(ImageFilter.GaussianBlur(8)))
    card = Image.alpha_composite(card, txt)
    hole = Image.new("L", (W, H), 255); ImageDraw.Draw(hole).rounded_rectangle((bx0, by0, bx1, by1), radius=18, fill=0)
    card.putalpha(Image.fromarray(np.minimum(np.asarray(card.getchannel("A")), np.asarray(hole))))
    rim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle((bx0 - 3, by0 - 3, bx1 + 3, by1 + 3), radius=21, outline=(255, 255, 255, 90), width=3)
    card = Image.alpha_composite(card, rim)
    card.save(out)
    return (0, 0, W, H)


def _wobbly_ellipse(cx, cy, rx, ry, seed, turns=1.12):
    """the points of a HAND-DRAWN circle: a little radius wobble and a start that does not meet its end (it overshoots past the first point, like a marker stroke)"""
    import math
    ph = [(seed >> (4 * i)) % 628 / 100.0 for i in range(4)]
    pts = []
    n = 140
    a0 = -2.3
    for i in range(int(n * turns) + 1):
        a = a0 + 2 * math.pi * turns * i / (n * turns)
        g = i / float(n)                                                   # the stroke drifts outward a touch as it goes round, so the end passes outside the start
        r = 1 + 0.03 * math.sin(2 * a + ph[0]) + 0.02 * math.sin(3 * a + ph[1]) + 0.045 * g
        pts.append((cx + rx * r * math.cos(a), cy + ry * r * math.sin(a)))
    return pts


def render_image(ov, k, out):
    """E99 (her 2026-10-26, «add this on screen on the side when I say turn off HDR, make it stay as long as I explain it», then «use the circle to show HDR on the print screen»):
    her own screenshot (cropped to the part that matters) on a rounded card beside her, with a soft shadow; state k >= 0 adds ONE hand-drawn circle (violet glow + a light-lilac
    line, the screenshot marker of render_mark_state) round the thing she names, on her spoken word."""
    from PIL import Image, ImageDraw, ImageFilter
    src = Image.open(ov["image"]).convert("RGB")
    c0, c1, c2, c3 = [int(v) for v in (ov.get("crop") or (0, 0, src.width, src.height))]
    crop = src.crop((c0, c1, c2, c3))
    pos = ov["pos"]; wpx = int(pos["w"]); sc = wpx / crop.width; hpx = int(crop.height * sc)
    img = crop.resize((wpx, hpx), Image.LANCZOS)
    x, y, rad = int(pos["x"]), int(pos["y"]), 22
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x, y + 14, x + wpx, y + hpx + 14), radius=rad, fill=(0, 0, 0, 120))
    layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(22)))
    m = Image.new("L", (wpx, hpx), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, wpx - 1, hpx - 1), radius=rad, fill=255)
    tile = Image.new("RGBA", (wpx, hpx), (0, 0, 0, 0)); tile.paste(img, (0, 0), m)
    layer.alpha_composite(tile, (x, y))
    ImageDraw.Draw(layer).rounded_rectangle((x, y, x + wpx - 1, y + hpx - 1), radius=rad, outline=(255, 255, 255, 60), width=2)
    if k >= 0 and ov.get("circle"):
        ccx, ccy, rx, ry = [float(v) for v in ov["circle"]]
        pts = [(x + (px - 0) * sc, y + py * sc) for px, py in _wobbly_ellipse(ccx, ccy, rx, ry, int(sig({"i": ov["image"], "c": ov["circle"]}), 16))]
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(glow).line(pts, fill=(111, 0, 255, 235), width=15, joint="curve")
        layer = Image.alpha_composite(layer, glow.filter(ImageFilter.GaussianBlur(7)))
        ImageDraw.Draw(layer).line(pts, fill=(214, 190, 255, 255), width=6, joint="curve")
    layer.save(out)
    return (0, 0, W, H)

# ---------------------------------------------------------------------------------------- ELEMENT CARDS (her 2026-10-26, ai-prompt-framework)
# «For EACH of the 6 prompt parts, while I explain it, show 2-3 of the most important questions / aspects from the doc, aesthetically, so the viewer thinks "I have to do this for each".»
# One card per part: a Phosphor glyph tile, «PART 2 OF 6» in her violet (the card's ONE violet thing), the part's name, the doc's own question under it, a six-segment progress rail,
# then 2-3 keyword rows that appear on the spoken word and STAY while she explains the part. The card has the same size in every state (rows fill reserved space: nothing jumps).
# Spec row (review/step-overlays.json): {"clip", "kind": "element", "layout": "element", "n": 2, "of": 6, "name": "Environment", "question": "<the doc's question>", "icon": "map-pin",
#   "t0", "t1" (raw s), "pos": {"x", "y", "w"}, "items": [{"t": raw s of the word it lands on, "label": "<2-4 words>", "src": "<the doc line it comes from>"}]}
ICONS = ROOT / "presets" / "youtube" / "body-nick-saraev" / "kit" / "icons" / "phosphor-duotone.json"
DOC = ROOT / "projects" / "ai-prompt-framework" / "framework-doc.md"


def phosphor(name, px, ink=INK, soft=0.22):
    """a Phosphor duotone glyph (MIT, the Nick kit's icon family) rendered by rsvg-convert -> RGBA at px x px (cached)"""
    import subprocess
    from PIL import Image
    d = ROOT / "build" / "icons"; d.mkdir(parents=True, exist_ok=True)
    png = d / f"{name}-{px}-{ink[0]}.png"
    if not png.exists():
        body = json.load(open(ICONS))[name]
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="{px}" height="{px}"><style>.ph2{{opacity:{soft}}}</style>'
               f'<g fill="rgb({ink[0]},{ink[1]},{ink[2]})">{body}</g></svg>')
        sv = d / f"{name}.svg"; sv.write_text(svg)
        subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px), "-o", str(png), str(sv)], check=True)
    return Image.open(png).convert("RGBA")


EL_PAD, EL_ROW, EL_W = 48, 60, 680
EL_VERSION = 7                                     # bump with every change of render_element (build caches the PNGs by spec hash)


def element_geometry(ov):
    """-> (card width, card height, row type px): the SAME width on every card (the right edge never jumps between parts) and the same size in every state of one card (rows fill reserved space)"""
    tmp = _meter()
    for px in (36, 34, 32, 30):
        fl = font(px)
        if max([int(tmp.textlength(it["label"], font=fl)) for it in ov["items"]] + [0]) <= EL_W - 2 * EL_PAD:
            break
    else:
        px = 28
    ch = EL_PAD - 6 + 80 + 26 + len(ov["items"]) * EL_ROW + EL_PAD - 14
    return EL_W, ch, px


def render_element(ov, k, out):
    """her 2026-10-26: «the first one was best but too cluttered visually» (the white card), then «blends with the background» (type on black), then the Apple-designer review: the white card, stripped
    to what is read in two seconds: «PART 2 OF 6» in her violet (the one violet thing, the progress cue), the part's name big, and 1-3 keyword rows that appear on their spoken word and stay (the newest ink,
    the earlier ones grey). No glyph tile, no question line, no rail, no bullets, no separators. The card sits in the screen's free black area, below the page's own title text, never on a camera window."""
    from PIL import Image, ImageDraw, ImageFilter
    cw, ch, px = element_geometry(ov)
    pos = ov.get("pos") or {}
    x0, y0 = int(pos.get("x", 288)), int(pos.get("y", 344))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((x0, y0 + 14, x0 + cw, y0 + 14 + ch), radius=24, fill=(0, 0, 0, 115))
    layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(22)))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((x0, y0, x0 + cw, y0 + ch), radius=24, fill=(255, 255, 255, 255))
    tx = x0 + EL_PAD
    ty = y0 + EL_PAD - 6
    lab = f"{ov.get('n', 1)}/{ov.get('of', 6)}"                                   # her 2026-10-26: «1/6, use the free space on the right, make it bigger, same row as the title, or in a pill»: a violet pill top-right on the title's row (her one violet thing)
    fz = font(40)
    base = ty + 66                                                                  # one baseline for the name; the pill is centred on the name's cap height
    pw = int(d.textlength(lab, font=fz)) + 48
    pcy = base - 32                                                                 # her 2026-10-26: «the pill looks too low»: centred on the name's x-height line, 8 px higher
    d.rounded_rectangle((x0 + cw - EL_PAD - pw, pcy - 34, x0 + cw - EL_PAD, pcy + 34), radius=34, fill=VIOLET + (255,))
    d.text((x0 + cw - EL_PAD - pw / 2, pcy + 1), lab, font=fz, fill=(255, 255, 255, 255), anchor="mm")
    d.text((tx, base), ov.get("name", ""), font=font(68), fill=INK + (255,), anchor="ls")
    ry = ty + 80 + 26
    fl = font(px)
    for i, it in enumerate(ov["items"][:k + 1]):
        d.text((tx, ry + (EL_ROW - px) // 2 - 4), it["label"], font=fl, fill=(INK if i == k else (110, 110, 115)) + (255,))
        ry += EL_ROW
    layer.save(out)
    return (x0, y0, cw, ch)


def _doc_norm(t):
    return re.sub(r"[^a-z0-9 ]+", " ", str(t).lower()).split()


def job_doc_text(J):
    """the source doc of THIS job's part cards: review/parts-doc.txt (saved by skool-parts.py from the doc selected with the raw), the hand job's framework-doc.md, else the legacy file"""
    for p in (Path(J) / "review" / "parts-doc.txt", Path(J) / "framework-doc.md", DOC):
        if p.exists():
            return p.read_text()
    return ""


def element_problems(J, ov, log=print):
    """the gates a doc-derived card must pass before she sees it (her 2026-10-26: «face visible, no text under the camera window or off-frame, concise keyword labels», and
    «pick ONLY from the doc, never invent»): -> [problem]
      - every item's `src` is a line of the doc (all its words in the doc, in order) and the label is 1-4 words, <= 30 characters, one row at >= 22 px
      - the opaque card (the last state) never touches the camera window (48 px round it) and never covers page TEXT of the screen under it (Apple Vision on 3 raw frames of its window)
      - the card stays inside the frame's safe area; her face is not under it (face_overlap_problem runs in layout_problems)
      - a row stays up long enough to read and the card stays while she explains it (the hold, in KEPT speech, is checked by the storyboard against cuts.json)"""
    import numpy as np
    from PIL import Image
    out = []
    doc = " ".join(_doc_norm(job_doc_text(J)))
    for it in ov["items"]:
        words = it["label"].replace(",", " ").split()
        if not 1 <= len(words) <= 5 or len(it["label"]) > 30:
            out.append(f"element {ov.get('n')}: label «{it['label']}» is not a 1-5 word keyword (<= 30 characters)")
        src = " ".join(_doc_norm(str(it.get("src", "")).replace("said:", "")))
        if str(it.get("src", "")).startswith("note:"):                    # E102: her own direction to the editor (the notes she speaks / the brief) is a source she gave
            notes = ""
            for nf in ("review/editor-notes.md", "review/launch-note.md", "brief.md", "BRIEF.md", "review/brief.md"):
                if (Path(J) / nf).exists():
                    notes += " " + " ".join(_doc_norm((Path(J) / nf).read_text(errors="ignore")))
            nsrc = " ".join(_doc_norm(str(it.get("src", ""))[5:]))
            if not nsrc or f" {nsrc} " not in f" {notes} ":
                out.append(f"element {ov.get('n')}: «{it['label']}» cites her notes but «{nsrc[:40]}» is not in them")
            continue
        if str(it.get("src", "")).startswith("said:"):                    # her own spoken words (her 2026-10-26: «text must complement my speech»): the line must be in her transcript
            try:
                said = " ".join(_doc_norm(" ".join(str(w["w"]) for c in json.load(open(Path(J) / "transcript" / "words.json"))["clips"] for w in c["words"])))
            except Exception:
                said = ""
            if not src or src not in said:
                out.append(f"element {ov.get('n')}: «{it['label']}» is marked as her words but «{src[:40]}» is not in her transcript")
            continue
        if not src or src not in doc:
            out.append(f"element {ov.get('n')}: «{it['label']}» has no source line in the doc (src «{str(it.get('src', ''))[:50]}»): nothing is invented")
    bw, bh, px = element_geometry(ov)
    _tm = _meter()                                                          # the part's name and the n/6 pill share a row: >= 24 px between them (a «t» ran under the pill on «Environment», round 3)
    if bw - 2 * EL_PAD - int(_tm.textlength(ov.get("name", ""), font=font(68))) - (int(_tm.textlength(f"{ov.get('n', 1)}/{ov.get('of', 6)}", font=font(40))) + 48) < 24:
        out.append(f"element {ov.get('n')}: the name «{ov.get('name')}» runs into the n/6 pill (needs 24 px between them)")
    if px < 30:
        out.append(f"element {ov.get('n')}: the rows need {px} px type to fit the card (30 px floor: it must read in 2 seconds)")
    clip, t0, t1 = ov["clip"], float(ov["t0"]), float(ov["t1"])
    png = (ov.get("_png") or [None])[-1]
    if png is None:
        return out
    a_ = np.asarray(Image.open(png).convert("RGBA"))[..., 3] > 40
    ys, xs = np.where(a_)
    card = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)       # the lane as drawn (last state)
    if card[0] < 60 or card[1] < 60 or card[2] > W - 60 or card[3] > H - 60:
        out.append(f"element {ov.get('n')}: the card {card} comes within 60 px of the frame edge")
    try:
        bub = bubble_rect(J, clip, (t0 + t1) / 2, span=(t0, t1))
    except Exception:
        bub = None
    if bub and (bub[2] - bub[0]) < 0.4 * W and (bub[3] - bub[1]) < 0.6 * H and bub[0] > W * 0.5:
        bx0, by0, bx1, by1 = bub
        if card[0] < bx1 + 48 and card[2] > bx0 - 48 and card[1] < by1 + 48 and card[3] > by0 - 48:
            out.append(f"element {ov.get('n')}: the card touches her camera window {tuple(bub)} (48 px clear needed)")
    else:
        bub = None
    try:                                                                   # page text under the lane, read from the real frames of its window; the app's own header strip (y < 230: title, promo banner) is chrome, nothing in a lesson needs it
        step = max(1.0, (t1 - t0) / 4)
        times_, by_, files = _ocr_sample(J, clip, t0 + 0.5, (t1 - t0) - 0.5, Path(J) / "build" / "steps-ocr-el", step=step)
        for f in files[:8]:
            for bx0_, by0_, bx1_, by1_, text in by_.get(f, []):
                ix = max(0, min(card[2], bx1_) - max(card[0], bx0_)); iy = max(0, min(card[3], by1_) - max(card[1], by0_))
                area = max(1, (bx1_ - bx0_) * (by1_ - by0_))
                if bub and bx0_ >= bub[0] - 10 and by1_ <= bub[3] + 10 and bx1_ <= bub[2] + 10:
                    continue
                if by1_ <= 230 and by0_ >= 60:
                    continue
                if ix * iy / area > 0.05 and len(str(text).strip()) >= 3:
                    out.append(f"element {ov.get('n')}: the card covers page text «{str(text)[:40]}» ({ix * iy / area:.0%} of it, frame {Path(f).name})")
    except Exception as e:
        log(f"[steps] element text check skipped ({type(e).__name__}: {str(e)[:80]})")
    return out



def place_image(J, ov, log=print):
    """the side of the frame with more room beside her face, 80 px off it, never off the frame: -> {"x", "y", "w"}. Measured on 3 raw frames of its window (workflows/face_boxes.py)."""
    clip, t0, t1 = ov["clip"], float(ov["t0"]), float(ov["t1"])
    boxes = []
    try:
        for fl in _face_tool(*_frames(J, clip, [t0 + (t1 - t0) * f for f in (0.15, 0.5, 0.85)], "img")):
            boxes += [b for b in fl if b[2] > 0.06 * W]                                  # her face, not a thumbnail on the page
    except Exception as e:
        log(f"steps: picture placement: no face measured ({str(e)[:60]})")
    wmax = int(ov.get("w", 680))
    if boxes:
        left = min(b[0] for b in boxes) - 80 - 60; right = W - max(b[0] + b[2] for b in boxes) - 80 - 60
        side = "left" if left >= right else "right"
        room = max(left, right)
    else:
        side, room = "right", 760
    w_ = max(360, min(wmax, int(room)))
    x = 72 if side == "left" else W - 72 - w_
    return {"x": int(x), "y": int(ov.get("y", 300)), "w": int(w_), "side": side}


MARK_STEP = 1.0                      # seconds between the frames that follow a step's text while the screen scrolls
MARK_JUMP = 24                       # px a box may move between two samples and still count as «the same place»
MARK_QA_NEAR = 36                    # px: the QA's fresh frame must show the step's words this close to the drawn border


def render_mark_state(boxes, out):
    """E97: a transparent full-frame PNG: for each (box, strong) a rounded highlight border (soft violet glow + a crisp light-lilac line); the earlier steps dimmer.
    An empty list = nothing drawn."""
    from PIL import Image, ImageDraw, ImageFilter
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for (x0, y0, x1, y1), strong in boxes:
        pad = 12
        box = (x0 - 62, y0 - pad, x1 + pad, y1 + pad)                      # a tab / menu item carries its icon just left of the text: the border takes it in
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(glow).rounded_rectangle(box, radius=16, outline=(111, 0, 255, 230 if strong else 110), width=10)
        lay = Image.alpha_composite(lay, glow.filter(ImageFilter.GaussianBlur(7)))
        ImageDraw.Draw(lay).rounded_rectangle(box, radius=16, outline=(205, 178, 255, 255 if strong else 120), width=4)
    lay.save(out)
    return (0, 0, W, H)


def _content_words(t):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", str(t).lower())} - MARK_STOP


def label_matches_block(label, block):
    """does an OCR text block READ as this step? The step's content words all inside a short block («The Feed» -> «Feed»), or the block is the step's head word
    («Captions and hashtags» -> «Captions»); a long block (a sentence that merely mentions it) never counts"""
    L, T = _content_words(label), _content_words(block)
    if not L or not T or len(str(block).split()) > 5:
        return False
    if L <= T or L == T:
        return True
    return len(T) == 1 and T <= L and len(next(iter(T))) >= 4 and len(L) <= 3


def _ocr_sample(J, clip, t_start, dur, work, step=MARK_STEP):
    """frames every `step` s from t_start for dur s (ONE ffmpeg pass), read by Vision in one batch -> ([time], {file: [(x0, y0, x1, y1, text)]}, [file])"""
    import importlib.util, subprocess
    work.mkdir(parents=True, exist_ok=True)
    for f in work.glob("t*.png"):
        f.unlink()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(0.0, t_start):.2f}", "-t", f"{max(1.0, dur):.2f}", "-i", str(Path(J) / "raw" / clip),
                    "-vf", f"fps=1/{step},scale={W}:{H}", str(work / "t%04d.png")], check=True, timeout=300)
    files = sorted(work.glob("t*.png"))
    sp = importlib.util.spec_from_file_location("pii_scan_ocr", ROOT / "workflows" / "pii-scan.py")
    pii = importlib.util.module_from_spec(sp); sp.loader.exec_module(pii)
    rows, _ = pii.ocr_rows(pii.compile_shim(work), files)
    by = {}
    for path, box in rows:
        if box is not None:
            by.setdefault(str(path), []).append(tuple(box[:4]) + (box[4],))
    return [t_start + i * step for i in range(len(files))], by, [str(f) for f in files]


def _matches(label, blocks, bubble):
    """the boxes of the blocks that read as `label`: short, not the face bubble, not a sentence"""
    bx0, by0, bx1, by1 = bubble
    return [[x0, y0, x1, y1] for x0, y0, x1, y1, text in blocks
            if label_matches_block(label, text) and (x1 - x0) <= W * 0.4 and (y1 - y0) <= 120 and not (x0 < bx1 and x1 > bx0 and y0 < by1 and y1 > by0)]


def _near(b, c):
    return max(abs(b[0] - c[0]), abs(b[1] - c[1]), abs(b[2] - c[2]), abs(b[3] - c[3]))


def screen_marks(J, ov, log=print):
    """E97: -> the TRACKED highlight marks [{"step": j, "t0", "t1", "box"}] when the steps are READABLE ON THE SCREEN as she says them (see the module docstring), else
    None. The border FOLLOWS the words: a frame every MARK_STEP s from the first step to the end of the card is read, a step's box is where its words are in each
    frame, and it is drawn only while its words stand still (scrolling or gone = no border; her 2026-10-26 footage: the tabs sat at y 616, scrolled to 356 at 77 s, left
    the screen at 86 s and came back at 91 s: one fixed border would have floated over empty space for half the plan). Never raises."""
    if os.environ.get("SKOOL_STEPS_MARK") == "0":
        return None
    try:
        J = Path(J); clip = ov["clip"]
        items = [it for it in ov["items"] if not it.get("plain")]
        if len(items) < MARK_MIN_FOUND:
            return None
        t_start, t_end = float(items[0]["t"]) - 0.2, float(ov["t1"])
        times, by, files = _ocr_sample(J, clip, t_start, t_end - t_start, J / "build" / "steps-ocr")
        try:
            bubble = bubble_rect(J, clip, t_start + 1.0)
        except Exception:
            bubble = (1464, 804, 1888, 1060)
        marks, found = [], 0
        for j, it in enumerate(items):
            t_j = float(it["t"]); seq, last = [], None
            for t, f in zip(times, files):
                if t < t_j - MARK_STEP * 0.5 or t > t_end:
                    continue
                c = _matches(it["label"], by.get(f, []), bubble)
                if c:
                    last = min(c, key=lambda b: _near(b, last)) if last else min(c, key=lambda b: (b[2] - b[0]))
                seq.append((t, last if c else None))
            if any(b for t, b in seq[:2]):                                    # the step is readable when she says it (the first two samples after its word)
                found += 1
            for i, (t, b) in enumerate(seq):
                if not b:
                    continue
                nt, nb = (seq[i + 1] if i + 1 < len(seq) else (min(t + MARK_STEP, t_end), b))
                if nb is None or _near(b, nb) > MARK_JUMP:
                    continue                                                  # moving or gone: no border until it stands still
                a0 = max(t, t_j) if not marks or marks[-1]["step"] != j else t
                if marks and marks[-1]["step"] == j and abs(marks[-1]["t1"] - a0) < 0.05 and _near(marks[-1]["box"], b) <= 6:
                    marks[-1]["t1"] = round(nt, 3)                            # the same place, the next second: one mark
                else:
                    marks.append({"step": j, "t0": round(a0, 3), "t1": round(nt, 3), "box": [int(v) for v in b]})
        ok = found >= MARK_MIN_FOUND and found / len(items) >= MARK_MIN_SHARE
        log(f"steps: {ov.get('kind')} on-screen check: {found} of {len(items)} step(s) readable on the screen as she says them, {len(marks)} tracked mark(s)"
            + (" -> highlight border, no card" if ok and marks else " -> the card covers the screen"))
        return marks if ok and marks else None
    except Exception as e:
        log(f"steps: on-screen check failed ({str(e)[:80]}): the card covers the screen as before")
        return None


def mark_states(ov):
    """the marks -> [(t0, t1, [(box, strong)], fade_in)] : one state per stretch in which the set of visible borders is the same. `strong` = the step she is on now.
    A border fades in only the first time its step appears (a move or a re-appearance is a hard switch: no flicker)."""
    marks = ov.get("marks") or []
    items = [it for it in ov["items"] if not it.get("plain")]
    cuts = sorted({round(float(m["t0"]), 3) for m in marks} | {round(float(m["t1"]), 3) for m in marks} | {round(float(it["t"]), 3) for it in items})
    out, seen = [], set()
    for a, b in zip(cuts, cuts[1:]):
        if b - a < 0.04:
            continue
        act = [m for m in marks if float(m["t0"]) <= a + 0.02 and float(m["t1"]) >= b - 0.02]
        if not act:
            continue
        cur = max([j for j, it in enumerate(items) if float(it["t"]) <= a + 0.02] or [-1])
        first = any(m["step"] not in seen for m in act)
        seen |= {m["step"] for m in act}
        out.append((a, b, [(tuple(m["box"]), m["step"] == cur) for m in sorted(act, key=lambda m: m["step"])], first))
    return out


def mark_qa(J, ov, log=print):
    """E97 QA on the BUILT result (her 2026-10-26 «qa in place?»): a FRESH frame at the middle of every state (not one of the frames the marks were measured on) is read
    and every drawn border must have its step's words inside it (within MARK_QA_NEAR px). A border over nothing is DROPPED here, at the source, never shipped.
    -> (marks that stay, number dropped)"""
    marks = list(ov.get("marks") or [])
    if not marks:
        return marks, 0
    items = [it for it in ov["items"] if not it.get("plain")]
    sts = mark_states(ov)[:60]
    try:
        import subprocess
        work = Path(J) / "build" / "steps-qa"; work.mkdir(parents=True, exist_ok=True)
        for f in work.glob("q*.png"):
            f.unlink()
        files = []
        for n, (a, b, _, _) in enumerate(sts):
            f = work / f"q{n:03d}.png"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{(a + b) / 2:.2f}", "-i", str(Path(J) / "raw" / ov["clip"]), "-frames:v", "1", "-vf", f"scale={W}:{H}", str(f)], check=True, timeout=60)
            files.append(f)
        import importlib.util
        sp = importlib.util.spec_from_file_location("pii_scan_ocr", ROOT / "workflows" / "pii-scan.py")
        pii = importlib.util.module_from_spec(sp); sp.loader.exec_module(pii)
        rows, _ = pii.ocr_rows(pii.compile_shim(work), files)
    except Exception as e:
        log(f"steps: border QA could not read the frames ({str(e)[:70]}): the card covers the screen")
        return [], len(marks)
    by = {}
    for path, box in rows:
        if box is not None:
            by.setdefault(str(path), []).append(tuple(box[:4]) + (box[4],))
    bad = []
    for n, (a, b, boxes, _) in enumerate(sts):
        blocks = by.get(str(files[n]), [])
        for m in marks:
            if float(m["t0"]) <= a + 0.02 and float(m["t1"]) >= b - 0.02:
                lab = items[m["step"]]["label"]
                if not any(_near(m["box"], c) <= MARK_QA_NEAR for c in _matches(lab, blocks, (0, 0, 0, 0))):
                    bad.append(m)
    drop = {id(m) for m in bad}
    kept = [m for m in marks if id(m) not in drop]
    if drop:
        log(f"steps: border QA dropped {len(drop)} of {len(marks)} mark(s): the step's words were not under the border in a fresh frame")
    return kept, len(drop)


def sig(ov):
    return hashlib.sha1(json.dumps(ov, sort_keys=True).encode()).hexdigest()[:10]


NUMW = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                                    "eighteen nineteen twenty".split())} | {"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORDS = {}


def contents_counts(J, ov):
    """E103 (her 2026-10-27, camera-moves: «47 camera tricks, prompt guideline, 4 camera lock tricks ... the 1/2/3 in the circle does not make
    sense»): a «plan» whose every row OPENS ON A NUMBER she says («you get 47 camera moves, one prompt template ... and four tricks») is what the
    lesson CONTAINS, not steps: each badge shows HER number (47 · 1 · 4) instead of an ordinal, nothing is ticked as done, the title reads
    IN THIS LESSON. Read from the raw words at each row's time, so a cached step-overlays.json gets it too."""
    if ov.get("kind") != "plan" or "counts" in ov:
        return ov
    if not _WORDS:
        try:
            for c in json.load(open(Path(J) / "transcript" / "words.json"))["clips"]:
                _WORDS[c["clip"]] = c["words"]
        except Exception:
            return ov
    ws = _WORDS.get(ov.get("clip"), [])
    rows = [it for it in ov.get("items", []) if not it.get("plain")]
    found = []
    for it in rows:
        nxt = [re.sub(r"[^\w]", "", str(w["w"])).lower() for w in ws if float(w["start"]) >= float(it["t"]) + 0.02][:3]
        while nxt and nxt[0] in ("and", "then", "plus", "also"):
            nxt = nxt[1:]
        n = nxt[0] if nxt else ""
        found.append(n if n.isdigit() else str(NUMW[n]) if n in NUMW else None)
    ov["counts"] = len(rows) >= 2 and all(found)
    if ov["counts"]:
        for it, n in zip(rows, found):
            it["count"] = n
        ov["title"], ov["ticks"] = "IN THIS LESSON", False
    return ov


def load(J):
    f = Path(J) / "review" / "step-overlays.json"
    if not f.exists() or os.environ.get("SKOOL_STEPS_OFF"):        # AI for media (2026-10-24): the navy layer draws her half-screen card A from the same
        return []                                                   # detected file, so the lane draws none (unset = unchanged)
    try:
        ovs = json.load(open(f)).get("overlays", [])
    except Exception:
        return []
    # E92 (2026-10-24, «The tools»): a «plan» read out of a screen tour («here's a quick overview. Studio… Next we have Wise…») ran 466 s and its full-screen
    # card hid her whole Promptwise demo. A plan is ANNOUNCED (past cards: 32-107 s); a card longer than 150 s is a tour, never shown
    keep = [contents_counts(J, o) for o in ovs if o.get("items") and float(o.get("t1", 0)) - float(o.get("t0", 0)) <= 150]
    for o in ovs:
        if o.get("items") and o not in keep:
            print(f"[steps] {o.get('kind')} card {o.get('t0')}-{o.get('t1')} s dropped: {float(o['t1']) - float(o['t0']):.0f} s is a tour, not an announced plan (E92)")
    return keep + side_images(J)


def side_images(J):
    """E99: review/side-images.json = her own screenshots shown beside her while she explains them:
    {"images": [{"clip": "<raw>.mp4", "t0": raw s, "t1": raw s, "image": "<path>", "crop": [x0, y0, x1, y1], "circle": [cx, cy, rx, ry] (in crop pixels), "circle_at": raw s of the word,
    "w": 680}]}; the picture is copied into the job (assets/) so the job stays whole, and its place is measured once and written back"""
    f = Path(J) / "review" / "side-images.json"
    if not f.exists():
        return []
    import shutil
    try:
        doc = json.load(open(f))
    except Exception:
        return []
    out, dirty = [], False
    for e in doc.get("images", []):
        try:
            src = Path(e["image"]).expanduser()
            dst = Path(J) / "assets" / src.name
            if src.exists() and not dst.exists():
                dst.parent.mkdir(exist_ok=True); shutil.copy2(src, dst)
            ov = {"clip": e["clip"], "kind": "image", "title": "", "t0": float(e["t0"]), "t1": float(e["t1"]), "layout": "image", "image": str(dst if dst.exists() else src),
                  "crop": e.get("crop"), "circle": e.get("circle"),
                  "items": [{"t": float(e["circle_at"]), "label": "circle"}] if e.get("circle") and e.get("circle_at") is not None else []}
            if not e.get("pos"):
                e["pos"] = place_image(J, dict(ov, w=e.get("w", 680), y=e.get("y", 300))); dirty = True
            ov["pos"] = e["pos"]
            out.append(ov)
        except Exception as ex:
            print(f"[steps] side picture skipped ({type(ex).__name__}: {str(ex)[:80]})")
    if dirty:
        json.dump(doc, open(f, "w"), indent=1)
    return out


def build(J, ovs):
    """render every state PNG (cached by spec hash) -> ovs with `_png` list"""
    d = Path(J) / "build" / "steps"
    d.mkdir(parents=True, exist_ok=True)
    for o in ovs:
        s = sig({**{k: v for k, v in o.items() if not k.startswith("_")}, **({"_rv": EL_VERSION} if o.get("layout") == "element" else {})})      # a changed element renderer never reuses an older picture
        o["_png"] = []
        for k in range(-1, len(o["items"])):
            if o.get("layout") == "mark":
                break
            p = d / f"{s}-{k + 1}.png"
            if not p.exists():
                {"row": render_row, "full": render_full, "image": render_image, "element": render_element}.get(o.get("layout", "row"), render_state)(o, k, p)
            o["_png"].append(str(p))
        if o.get("layout") == "mark":
            o["_states"] = []
            for n, (a, b, boxes, first) in enumerate(mark_states(o)):
                p = d / f"{s}-m{n}.png"
                if not p.exists():
                    render_mark_state(boxes, p)
                o["_states"].append((a, b, str(p), first))
    return ovs


def for_segment(ovs, clip, ss, dur):
    """-> [(png, S, E, fade_in, y_rise)] in the segment's own clock (0..dur) for the card states that overlap the segment starting at raw time `ss`; [] when none"""
    out = []
    for o in ovs:
        if o["clip"] != clip:
            continue
        if o.get("layout") == "mark":
            for a_, b_, png, first in o.get("_states", []):
                a, b = a_ - ss, b_ - ss
                if b <= 0.04 or a >= dur - 0.04:
                    continue
                out.append((png, a, min(b, dur), first and a >= 0.0, abs(b_ - float(o["t1"])) < 0.05 and b < dur, False))
            continue
        items = o["items"]
        starts = [float(o["t0"])] + [float(it["t"]) for it in items]                 # state 0 = the title alone, on «here are the steps» / «to sum up»
        for k, t_k in enumerate(starts):
            a = t_k - ss
            b = (starts[k + 1] + FADE + 0.05 - ss) if k + 1 < len(starts) else float(o["t1"]) - ss
            if b <= 0.04 or a >= dur - 0.04:
                continue
            out.append((o["_png"][k], a, min(b, dur), a >= 0.0, k + 1 == len(starts) and float(o["t1"]) - ss < dur,
                        o.get("layout") not in ("full", "mark") and not (o.get("layout") in ("image", "element") and k > 0)))
    return out


def chain(fc, vlabel, layers, dur, first_input=1):
    """extend a filter_complex that ends in [vlabel] with the overlay chain; -> (fc2, last_label, extra_ffmpeg_args)"""
    extra, cur = [], vlabel
    for n, lay in enumerate(layers):
        png, a, b, fade_in, fade_out = lay[:5]
        rise = lay[5] if len(lay) > 5 else True
        idx = first_input + n
        extra += ["-loop", "1", "-framerate", "25", "-t", f"{dur:.3f}", "-i", png]
        src = f"[{idx}:v]format=rgba"
        if fade_in:
            src += f",fade=t=in:st={a:.3f}:d={FADE}:alpha=1"
        if fade_out:
            src += f",fade=t=out:st={max(0.0, b - FADE):.3f}:d={FADE}:alpha=1"
        src += f"[s{n}]"
        y = f"y='if(gte(t,{a:.3f}),{RISE}*pow(max(0,1-(t-{a:.3f})/0.28),2),0)'" if fade_in and rise else "y=0"
        nxt = f"o{n}"
        fc += f";{src};[{cur}][s{n}]overlay=x=0:{y}:enable='between(t,{max(0.0, a):.3f},{b:.3f})':format=auto[{nxt}]"
        cur = nxt
    return fc, cur, extra


# ---------- detection (new videos): marker phrase -> sentences -> short labels ----------

def sentences(words):
    out, cur = [], []
    for w in words:
        cur.append(w)
        if str(w["w"]).rstrip().endswith((".", "?", "!")):
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


def txt(s):
    t = " ".join(str(w["w"]) for w in s)
    t = re.sub(r"\b(NA10|NA 10|NAN|N8N|N 8 N|na10|n810)\b", "n8n", t)                      # the aligner's usual mishears of n8n (transcript-corrections.json has the full list)
    return re.sub(r"\b[Uu]ni[Pp]ile\b", "Unipile", t)


def low(s):
    return re.sub(r"\s+", " ", txt(s).lower())


def label_with_claude(J, groups, log=print):
    """ONE sonnet call: every sentence -> a 1-3 word label in the viewer's words (her examples: «n8n + WhatsApp», «Sign up to Fathom»; one per row, never wrapped), the chapter's own name when the step IS a chapter; falls back to the sentence's first words"""
    flat = [t for g in groups for t in g]
    try:
        chapters = [c["title"] for c in json.load(open(Path(J) / "review" / "cut-report.json")).get("cards", [])]
    except Exception:
        chapters = []
    fallback = [" ".join(re.sub(r"^(so|and|okay|ok|now|then|next|first|finally)[, ]+", "", t.strip(), flags=re.I).split()[:3]).rstrip(".,") for t in flat]
    try:
        from skool_common import claude_json
        prompt = ("Each numbered line is ONE sentence a teacher said when announcing or recapping the steps of a tutorial. The labels are listed ONE PER ROW on screen and a label never wraps onto a second row, "
                  "so each is a KEYWORD LABEL of 2 to 4 plain words, at most 26 characters (never a long phrase: 'HeyGen for video', 'ElevenLabs for audio'), for a viewer who is not technical: the thing, not the sentence. Her own examples: 'We are going to connect n8n to WhatsApp "
                  "using a third party tool' -> 'n8n + WhatsApp'; 'register and create an account with Unipile' -> 'Unipile setup'; 'we scan a QR code' -> 'Scan QR code'; 'First, we are going to record our meeting "
                  "using a meeting tool called Fathom' -> 'Sign up to Fathom'; 'Then I will show you how to connect any app to n8n' -> 'Connect Fathom to n8n'; 'how to use a tokenizer and keep your costs down' -> "
                  "ONE line holding two steps joined with ' | ': 'Tokenizer | Keep AI bills down'; 'a proposal template you fill dynamically' -> 'Google Slides template with dynamic values'. "
                  "When a step is the same topic as one of the lesson's chapters, use the chapter's name: " + (", ".join(chapters) or "(none)") + ". "
                  "Keep product names exactly as written (n8n, Unipile, WhatsApp, Fathom). No past-tense verbs, no full stop. A line that only introduces the list and names no step "
                  "('To recap, we covered the following.') gets the label \"\" (empty): never 'Recap', 'Summary' or 'What we covered', the heading already says that. "
                  "A line that announces two or three separate steps gets one label per step joined with ' | '. Answer ONE JSON object {\"labels\": [\"...\"]} with exactly one label per line, in order.\n\n"
                  + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(flat)))
        obj, _ = claude_json(prompt, model="sonnet", budget=0.3, log=Path(J) / "review" / "claude-steps.txt")
        labs = [" | ".join(concise(y) for y in str(x).split("|")).strip() if str(x).strip() else "" for x in obj.get("labels", [])]
        if len(labs) == len(flat):                       # judged ONE BY ONE (2026-10-17: one 31-char label sent all five rows back to «The best practice», «You gave your»)
            bad = [i for i, l in enumerate(labs) if l and any(not 2 <= len(x.strip()) <= MAX_LABEL for x in l.split("|"))]
            if bad:
                log(f"steps: {len(bad)} label(s) too long, those fall back to the first words")
            return [fallback[i] if i in bad else l for i, l in enumerate(labs)]
    except Exception as e:
        log(f"steps: labels fell back to the first words ({str(e)[:60]})")
    return fallback


def card_height(n_rows):
    """render_state's card height for n numbered rows (pad 36, title 64, a row 82)"""
    return 116 + 82 * n_rows


def min_width(labels):
    """the narrowest column card in which every label still fits ONE row at 22 px"""
    tmp = _meter()
    return int(COL_OH + max([tmp.textlength(l, font=font(22)) for l in labels] + [0]) + 6)


MARGIN = 40                                   # px kept clear of the frame edge (a card never runs off the picture: «Your fifth workflow», 2026-10-24)
CLEAR = 80                                    # px kept clear of her skin in the card's own rows


PRE_LABELS = {}                                # (kind, clip, mark start) -> the labels Claude gave with its detection


def _norm(w):
    return re.sub(r"[^a-z0-9']", "", str(w).lower().replace("na10", "n8n"))


def detect_claude(J, wj, kept_fn, log=print):
    """her rule 2026-10-24 («as long as in the intro I say "here are the steps / the plan" etc, ALWAYS show them on screen», after «there are a few easy
    steps. Step 1. Install Claude …» matched no phrase of INTRO_MARK): ONE sonnet call reads the KEPT sentences of the intro (the first clip, its first
    10 min) and of the outro (the last clip's last 5 min) and returns the announced plan and the recap, however she words them, with each step's first
    spoken words (to time its row) and its label. -> [found tuples] (the phrase detection stays as the fallback)"""
    clips = wj["clips"]
    if not clips:
        return []
    def kept_sents(c, a, b):
        """the sentences of the KEPT words (a word is kept when its middle lies in a kept segment): judged per word, never per sentence span (a pause
        inside «Install Claude … Step 2.» made the whole sentence look 28 % kept and dropped step 1 from the reading, 2026-10-24)"""
        ws = [w for w in c["words"] if str(w["w"]).strip() and w.get("start") is not None and a <= float(w["start"]) < b]
        ws = [w for w in ws if kept_fn(c["clip"], (float(w["start"]) + float(w["end"])) / 2 - 0.01, (float(w["start"]) + float(w["end"])) / 2 + 0.01) > 0.0]
        return sentences(ws)
    last = clips[-1]; dur = max([float(w["end"]) for w in last["words"] if w.get("end") is not None] + [0.0])
    A = kept_sents(clips[0], 0.0, 600.0)
    B = kept_sents(last, max(0.0, dur - 300.0), dur + 1) if (len(clips) > 1 or dur > 900) else [q for q in kept_sents(last, max(0.0, dur - 300.0), dur + 1) if float(q[0]["start"]) > 600]
    if not A and not B:
        return []
    try:
        chapters = [c["title"] for c in json.load(open(Path(J) / "review" / "cut-report.json")).get("cards", [])]
    except Exception:
        chapters = []
    from skool_common import claude_json
    prompt = ("A teacher filmed a tutorial lesson. Below are the sentences she KEEPS in the INTRO (list A) and in the OUTRO (list B).\n"
              "Find (1) the PLAN: in the intro she announces what the lesson will do as a LIST of steps, in any wording ('here are the steps', 'there are a few "
              "easy steps', 'step 1 … step 2', 'first … then … finally', 'we will cover', 'here's what we'll build: …'); a single goal sentence alone is not a plan. "
              "(2) the RECAP: in the outro she sums up what was covered as a list, in any wording ('to recap', 'we covered', 'today we did', 'so we …'). "
              "For each one give the index of the sentence where the list is ANNOUNCED (the sentence before the first step, or the first step's own sentence) and every step in spoken order: "
              "'first_words' = the first 3 to 6 words of that step EXACTLY as written in the list (after any 'Step 2.' / 'First,' marker), and 'label' = the step's essence "
              "as a KEYWORD LABEL of 2 to 4 plain words, at most 26 characters, never a sentence or a long phrase (her rule: concise): when a tool is named write '<Tool> for <one word>' ('HeyGen for video', 'ElevenLabs for audio'); otherwise 'Connect Claude to n8n', 'Test it out'. Never start with 'Use', no 'the' / 'your' / 'my', product names spelled as the product spells them (ElevenLabs, HeyGen, n8n), sentence case, never ending on a dangling word ('your', 'with', 'to'), no full stop; when the step is "
              "exactly one of the lesson's chapters and the chapter name says it as well, you may use the chapter's name: " + (", ".join(chapters) or "(none)") + ". Keep product names as she says them (n8n, Claude, Apify). "
              "Never a step called 'Recap' or 'What we covered'. Answer ONE JSON object: {\"plan\": null | {\"announce\": <A index>, \"steps\": [{\"first_words\": \"...\", \"label\": \"...\"}]}, "
              "\"recap\": null | {\"announce\": <B index>, \"steps\": [...]}}.\n\nA (intro):\n" + "\n".join(f"{i}. {txt(q)}" for i, q in enumerate(A))
              + "\n\nB (outro):\n" + "\n".join(f"{i}. {txt(q)}" for i, q in enumerate(B)))
    try:
        obj, _ = claude_json(prompt, model="sonnet", budget=0.4, log=Path(J) / "review" / "claude-steps-detect.txt")
    except Exception as e:
        log(f"steps: the plan / recap reading failed ({str(e)[:60]}): phrase detection only"); return []
    out = []
    for kind, S, clip in (("plan", A, clips[0]), ("recap", B, last)):
        d = obj.get(kind) if isinstance(obj, dict) else None
        if not d or not isinstance(d.get("steps"), list) or not S:
            continue
        try:
            mark = S[max(0, min(len(S) - 1, int(d.get("announce", 0))))]
        except Exception:
            continue
        flat = [w for q in S for w in q if float(w["start"]) >= float(mark[0]["start"]) - 0.01]
        toks = [_norm(w["w"]) for w in flat]
        starts, labels, k = [], [], 0
        for st in d["steps"]:
            want = [x for x in (_norm(t) for t in str(st.get("first_words", "")).split()) if x][:3]
            if not want:
                continue
            hit = next((i for i in range(k, len(toks)) if toks[i:i + len(want)] == want), None)
            if hit is None:
                hit = next((i for i in range(k, len(toks)) if toks[i] == want[0] and (len(want) < 2 or want[1] in toks[i + 1:i + 3])), None)
            if hit is None:
                log(f"steps: {kind} step «{st.get('label')}» not found in her words ({' '.join(want)}): left out"); continue
            starts.append(hit); labels.append(concise(str(st.get("label", "")))); k = hit + 1
        if len(starts) < 2:
            continue
        items = []
        for j, i0 in enumerate(starts):
            if j + 1 < len(starts):
                i1 = starts[j + 1]
            else:                                         # the last step runs on through what she says about it («The first one was MCP and the second one was via API»,
                i1 = i0                                   # 2026-10-24: the card had vanished 0.5 s after the step's first sentence) up to her sign-off, at most 15 s
                while i1 < len(flat) and float(flat[i1]["start"]) - float(flat[i0]["start"]) < 15.0:
                    if i1 > i0 and str(flat[i1 - 1]["w"]).rstrip().endswith((".", "?", "!")):
                        nxt = low(flat[i1:i1 + 6])
                        if any(m in nxt for m in END_MARK + ("let's start", "let's build", "let's get", "let's go", "let's dive", "congrat")) or float(flat[i1]["start"]) - float(flat[i1 - 1]["end"]) > 2.0:
                            break
                    i1 += 1
            items.append(flat[i0:i1])
        if kind == "recap":
            items = [mark] + items; labels = [""] + labels          # the announcement is the title moment, never a row of its own
        PRE_LABELS[(kind, clip["clip"], round(float(mark[0]["start"]), 2))] = labels
        out.append((kind, clip["clip"], items, mark, []))
        log(f"steps: {kind} read from her words: {len(starts)} step(s): " + " · ".join(labels if kind == "plan" else labels[1:]))
    return out


def auto_pos(J, clip, t, w=640, labels=(), n_rows=4):
    """where the card goes on THIS screen (her 2026-10-16: «do not cover my face, choose the best placement»). A bright, mostly white frame is a screen recording
    (her face is the small bubble bottom right): the card takes the blank lower-left area. A camera frame: her skin is measured ONLY in the rows the card will
    occupy (her hands below it do not count; 2026-10-24 they took the whole room and the card was pushed off the frame at x 1669 w 420), the card goes on the side
    with more room, and it is ALWAYS inside the frame: x >= 40, x + w <= 1880 (a card narrower than its labels shrinks its type; problems() fails what still wraps)"""
    import subprocess
    import numpy as np
    from PIL import Image
    tmp = Path(J) / "build" / "steps-frame.png"
    tmp.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(Path(J) / "raw" / clip), "-frames:v", "1", "-vf", f"scale={W}:{H}", str(tmp)], check=True)
    im = np.asarray(Image.open(tmp).convert("RGB")).astype(np.float32)
    if im.mean() > 170:
        return {"x": 330, "y": 540, "w": 700}
    need = max(420, min_width(labels)) if labels else 420
    ch = card_height(n_rows)
    y0 = int(max(MARGIN + 20, min(200, H - MARGIN - 20 - ch)))
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    skin = (r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & ((r - np.minimum(g, b)) > 15) & (np.abs(r - g) > 12) & (r < 250)
    band = skin[y0:min(H, y0 + ch)]
    cols = np.where(band.sum(axis=0) > max(6, 0.02 * band.shape[0]))[0]
    if len(cols) < 30:
        return {"x": MARGIN + 20, "y": y0, "w": int(min(w, W - 2 * MARGIN))}
    x0, x1 = int(np.percentile(cols, 2)), int(np.percentile(cols, 98))
    rooms = {"left": x0 - CLEAR - MARGIN, "right": W - x1 - CLEAR - MARGIN}
    side = max(rooms, key=rooms.get)
    ww = int(min(w, max(need, rooms[side])))                    # at least what the labels need: a card that touches her a little beats one cut off by the frame
    ww = int(min(ww, W - 2 * MARGIN))
    x = MARGIN if side == "left" else W - MARGIN - ww
    if side == "left" and rooms["left"] >= ww:
        x = max(MARGIN, x0 - CLEAR - ww)                           # beside her, not glued to the frame edge
    return {"x": int(x), "y": y0, "w": ww, "side": side, "room": int(rooms[side])}


def face_full(J, clip, t):
    """True when her face fills THIS frame (the camera, not a screen recording with her bubble bottom right). Measured 2026-10-17 on her lessons: a camera
    frame has 22-25 % skin-coloured pixels outside the bubble corner and a mean below 70; a screen recording has 0 % outside it and a mean of 222"""
    import subprocess
    import numpy as np
    from PIL import Image
    tmp = Path(J) / "build" / "steps-face.png"
    tmp.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(0.0, t):.2f}", "-i", str(Path(J) / "raw" / clip), "-frames:v", "1", "-vf", "scale=480:270", str(tmp)], check=True)
    im = np.asarray(Image.open(tmp).convert("RGB")).astype(np.float32)
    if im.mean() > 170:
        return False
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    skin = (r > 95) & (g > 40) & (b > 20) & (r > g) & (r > b) & ((r - np.minimum(g, b)) > 15) & (np.abs(r - g) > 12) & (r < 250)
    skin[int(270 * 0.62):, int(480 * 0.70):] = False                            # the face bubble's corner does not count
    return skin.mean() >= 0.05


def detect(J, log=print):
    J = Path(J)
    f = J / "review" / "step-overlays.json"
    if f.exists():
        return json.load(open(f))
    wj = json.load(open(J / "transcript" / "words.json"))
    found = []
    for ci, c in enumerate(wj["clips"]):
        ss = sentences([w for w in c["words"] if str(w["w"]).strip()])
        for i, s in enumerate(ss):
            t = low(s)
            if any(m in t for m in INTRO_MARK) and ci == 0 and float(s[0]["start"]) < 600:                       # the plan: the ordinal sentences after the marker
                items, last_end, goal = [], float(s[-1]["end"]), []
                for q in ss[i + 1:i + 14]:
                    first = re.sub(r"[^a-z']", "", str(q[0]["w"]).lower()); second = re.sub(r"[^a-z']", "", str(q[1]["w"]).lower()) if len(q) > 1 else ""
                    ordinal = first in ORD or (first in ("so", "and", "okay") and second in ORD)
                    if float(q[0]["start"]) - last_end > (20 if ordinal else 8) and items:       # «And finally» came 10.9 s after «Next» on 2026-10-23 (a long aside between): an ordinal opener is a step wherever it comes
                        break
                    if ordinal:
                        items.append(q); last_end = float(q[-1]["end"])
                    elif not items and float(q[0]["start"]) - last_end <= 2.0 and len(goal) < 2:                  # «We are gonna connect n8n to WhatsApp using a third party tool. The name of the tool is Unipile.»
                        goal.append(q); last_end = float(q[-1]["end"])
                    elif items and any(m in low(q) for m in ("that's all", "that's it", "let's build", "let's start", "let's get", "let's go", "without further ado", "let's dive")):
                        break
                    elif items and float(q[0]["start"]) - last_end <= 1.5 and not any(m in low(q) for m in ("after this", "at the end")):
                        items[-1] = items[-1] + q; last_end = float(q[-1]["end"])                               # a second sentence of the same step ("It will be a 7 day free trial.")
                    elif items:
                        break
                if len(items) >= 2:
                    found.append(("plan", c["clip"], items, s, goal))
            elif any(m in t for m in RECAP_MARK) and ci == len(wj["clips"]) - 1 and i > 0:                         # the recap: the marker sentence + every sentence up to the sign-off
                items, last_end = [s], float(s[-1]["end"])
                for q in ss[i + 1:i + 9]:
                    if any(m in low(q) for m in END_MARK) or float(q[0]["start"]) - last_end > 20:
                        break
                    if "congrat" in low(q):
                        break
                    items.append(q); last_end = float(q[-1]["end"])
                if len(items) >= 2:
                    found.append(("recap", c["clip"], items, s, []))
    try:                                                                         # a retaken announcement: only the take that is KEPT (the last one that overlaps the cut) gets a card
        segs = json.load(open(J / "transcript" / "cuts.json"))["segments"]
        def kept(clip, a, b):
            return sum(max(0.0, min(b, float(q["end"])) - max(a, float(q["start"]))) for q in segs if q["clip"] == clip)
        def span(it):
            return float(it[0][0]["start"]), float(it[-1][-1]["end"])
        found = [f_ for f_ in found if kept(f_[1], *span(f_[2])) >= 0.3 * sum(float(q[-1]["end"]) - float(q[0]["start"]) for q in f_[2])]      # kept speech vs the sentences' own talking time (pauses are cut)
    except Exception:
        pass
    try:
        segs_ = json.load(open(J / "transcript" / "cuts.json"))["segments"]
        kf = lambda clip, a, b: sum(max(0.0, min(b, float(q["end"])) - max(a, float(q["start"]))) for q in segs_ if q["clip"] == clip)
    except Exception:
        kf = lambda clip, a, b: b - a
    ai = detect_claude(J, wj, kf, log)
    for kind in {x[0] for x in ai}:
        found = [x for x in found if x[0] != kind] + [x for x in ai if x[0] == kind]
    keep, LAYOUT = [], {}
    for kind in ("plan", "recap"):                                               # her rules 2026-10-17: on her full-screen face only; of several kept takes, the LAST full-screen one
        if kind not in KINDS:
            continue
        pick, corner = None, None
        for f_ in [x for x in found if x[0] == kind]:
            _, clip, items, mark, goal = f_
            moments = [float(mark[0]["start"]) + 0.3] + [float(q[0]["start"]) + 0.3 for q in items] + [float(items[-1][-1]["end"]) - 0.2]
            try:
                full = all(face_full(J, clip, t) for t in moments)
            except Exception as e:
                log(f"steps: face check failed ({str(e)[:60]})"); full = False
            if full:
                pick = f_
            else:
                corner = f_
        # her 2026-10-17: on her full face the plan and the recap are ONE ITEM PER ROW beside her (her 2026-10-23 note supersedes the one-row bar: an item never wraps) (with a success tone each); said only
        # over a screen recording (her bubble in the corner) the steps get the FULL-SCREEN card in the chapter cards' look, her bubble left visible
        if pick:
            keep.append(pick); LAYOUT[kind] = "column"
        elif corner:
            keep.append(corner); LAYOUT[kind] = "full"
            log(f"steps: the {kind} was said over the screen recording: a full-screen card in the chapter look, her bubble visible")
    # the editor can keep the OPENING of one take and the items of another (2026-10-17: «To sum up, we covered how you can connect a third-party tool to
    # n8n» from the 1319 s take + «We used webhooks…» from the 1346 s take): the card follows what is KEPT: its first row / title moment is the kept
    # announcement before the kept items, its rows are the kept sentences only (else the card popped in at row 2 with row 1 already ticked)
    def kept_ok(clip, sent):
        """half of its WORDS are kept (a pause inside a step is cut, the step is not: «Install Claude … Step 2.», 2026-10-24)"""
        try:
            mids = [(float(w["start"]) + float(w["end"])) / 2 for w in sent]
            return sum(1 for m in mids if kept(clip, m - 0.01, m + 0.01) > 0) >= 0.5 * len(mids)
        except NameError:
            return True
    fixed = []
    for f_ in keep:
        kind, clip, items, mark, goal = f_
        body = [q for q in (items[1:] if kind == "recap" else items) if kept_ok(clip, q)] or (items[1:] if kind == "recap" else items)
        if not kept_ok(clip, mark) and body:
            alts = [x[3] for x in found if x[0] == kind and x[1] == clip and kept_ok(clip, x[3]) and float(x[3][-1]["end"]) <= float(body[0][0]["start"]) + 0.05
                    and float(body[0][0]["start"]) - float(x[3][0]["start"]) < 90]
            if alts:
                mark = alts[-1]
                log(f"steps: the {kind}'s kept announcement is the take at raw {float(mark[0]['start']):.0f} s: the card opens there")
        fixed.append((kind, clip, ([mark] + body) if kind == "recap" else body, mark, goal))
    found = fixed
    if not found:
        log("steps: no announced plan or recap found")
        return {"overlays": []}
    groups = [([sum(goal, [])] if goal else []) + it for _, _, it, _, goal in found]
    pre = [PRE_LABELS.get((k_, c_, round(float(m_[0]["start"]), 2))) for k_, c_, _, m_, _ in found]
    pre = [p_ if p_ is not None and len(p_) == len(g) else None for p_, g in zip(pre, groups)]
    labs = [] if all(p_ is not None for p_ in pre) else label_with_claude(J, [[txt(s) for s in g] for g in groups], log)
    if all(p_ is not None for p_ in pre):
        labs = [l for p_ in pre for l in p_]
    else:
        n_ = 0
        for p_, g in zip(pre, groups):
            if p_ is not None:
                labs[n_:n_ + len(g)] = p_
            n_ += len(g)
    ovs, n = [], 0
    for (kind, clip, items, mark, goal), g in zip(found, groups):
        rows = []
        for j, sent in enumerate(g):
            parts = [x.strip() for x in labs[n + j].split("|")]                  # one sentence can announce two steps («a tokenizer and how to keep your costs down»): «Tokenizer | Keep AI bills down»
            if len(parts) == 1 and (not parts[0] or LEAD_ONLY.match(parts[0])):   # «To recap, we covered the following.»: the heading says it, no item of its own (2026-10-23)
                continue
            parts = [x for x in parts if x and not LEAD_ONLY.match(x)]
            for pi, lab in enumerate(parts):
                t = float(sent[0]["start"]) - 0.05
                if kind == "recap" and j == 0:                                   # «To sum up, we covered ...»: the row starts after the marker words, the title on «To sum up»
                    t = float(sent[min(3, len(sent) - 1)]["start"]) - 0.05
                if pi:                                                           # the 2nd/3rd step of one sentence starts on the «and» nearest its share of the words
                    want = int(len(sent) * pi / len(parts))
                    cand = [i_ for i_ in range(1, len(sent) - 1) if str(sent[i_]["w"]).lower().strip(",.") in ("and", "then", "plus")] or [want]
                    t = float(sent[min(cand, key=lambda i_: abs(i_ - want))]["start"]) - 0.05
                row = {"t": round(t, 3), "label": lab}
                if goal and j == 0:
                    row["plain"] = True
                rows.append(row)
        n += len(g)
        if not rows:
            continue
        cw = card_width([r["label"] for r in rows if not r.get("plain")]) if LAYOUT.get(kind, "column") == "column" else None
        ovs.append({"clip": clip, "kind": kind, "title": "THE PLAN" if kind == "plan" else "WHAT WE COVERED", "t0": round(float(mark[0]["start"]) - 0.05, 3),
                    "t1": round(max(float(g[-1][-1]["end"]) + 0.5, rows[-1]["t"] + 3.0), 3), "items": rows})      # the full list stays readable >= 3 s
        ovs[-1]["layout"] = LAYOUT.get(kind, "column")
        if ovs[-1]["layout"] == "full":
            marks = screen_marks(J, ovs[-1], log)
            if marks:                                                            # E97: she SHOWS the steps on the screen: a border that follows them, no card over them
                ovs[-1]["marks"] = marks
                ovs[-1]["marks"], dropped = mark_qa(J, ovs[-1], log)             # the QA reads fresh frames; a border over nothing never ships
                shown = {m["step"] for m in ovs[-1]["marks"]}
                if len(shown) >= MARK_MIN_FOUND:
                    ovs[-1]["layout"] = "mark"
                    log(f"steps: the {kind} is SHOWN on the screen: a border that follows each step ({len(ovs[-1]['marks'])} mark(s), {dropped} dropped by the QA), no card over her screen")
                else:
                    ovs[-1].pop("marks", None)
                    log(f"steps: the {kind}: after the border QA fewer than {MARK_MIN_FOUND} steps keep a border: the card covers the screen")
        if ovs[-1]["layout"] == "full":
            ovs[-1]["bubble"] = list(bubble_rect(J, clip, (ovs[-1]["t0"] + ovs[-1]["t1"]) / 2, span=(float(ovs[-1]["t0"]), float(ovs[-1]["t1"]))))
            fp = face_visible_problem(J, ovs[-1])
            if fp:                                                               # E99: never ship a card that hides her face: the column card sits beside it
                log("steps: " + fp + " -> the column card instead")
                ovs[-1]["layout"] = "column"; ovs[-1].pop("bubble", None)
        if ovs[-1]["layout"] == "full":
            pass
        else:
            try:
                labs_ = [r["label"] for r in rows if not r.get("plain")]
                ovs[-1]["pos"] = auto_pos(J, clip, (ovs[-1]["t0"] + ovs[-1]["t1"]) / 2, w=cw or 640, labels=labs_, n_rows=len(rows))
                tw = int(ovs[-1]["pos"]["w"]) - COL_OH
                for r in ovs[-1]["items"]:                                       # never wrap: a label that still does not fit at 20 px loses trailing words (and the gate names it)
                    if not r.get("plain") and row_px([r["label"]], tw, (20,)) is None:
                        r["cut_from"] = r["label"]; r["label"] = fit_label(r["label"], tw)
            except Exception as e:
                log(f"steps: placement fell back to the left column ({str(e)[:60]})")
    for msg in problems(ovs):
        log("steps: GATE " + msg)
    (J / "review").mkdir(exist_ok=True)
    f.write_text(json.dumps({"overlays": ovs, "auto": True}, indent=1, ensure_ascii=False))
    log(f"steps: {len(ovs)} card(s) planned: " + "; ".join(f"{o['kind']} {len(o['items'])} rows" for o in ovs))
    return {"overlays": ovs}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job"); ap.add_argument("--detect", action="store_true"); ap.add_argument("--check", action="store_true", help="exit 1 when a label wraps or an item is a «Recap»"); ap.add_argument("--preview", action="store_true")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    J = J.resolve()
    if a.detect:
        print(json.dumps(detect(J), indent=1, ensure_ascii=False))
    ovs = load(J)
    bad = problems(ovs)
    for m in bad:
        print("STEPS GATE:", m)
    if a.check:
        sys.exit(1 if bad else 0)
    ovs = build(J, ovs)
    if a.preview:
        from PIL import Image
        for n, o in enumerate(ovs):
            for k, p in enumerate(o["_png"]):
                bg = Image.new("RGB", (W, H), (200, 200, 205)); im = Image.open(p)
                bg.paste(im, (0, 0), im); bg.resize((960, 540)).save(J / "review" / f"steps-preview-{n}-{k}.jpg")
        print("previews in review/steps-preview-*.jpg")


if __name__ == "__main__":
    main()
