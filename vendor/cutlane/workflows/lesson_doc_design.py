"""lesson_doc_design.py — the designed Skool lesson resource (her prompt doc) as a .docx that Google Docs converts as it is.

Her reference «Helpful AI Chat Prompts» (~/Movies/Helpful AI Chat Prompts (1) (1).pdf), copied decision for decision (2026-10-17: «make it
identical in terms of design decisions»). The SOP, with every measurement and why each decision works:
.claude/skills/edit-skool-video/LESSON-DOC-DESIGN.md. One typeface (Arial), ONE accent (a soft variation of her violet, #7B4FE0) where the
reference has its orange, the Loom thumbnail's AI Guild wordmark atop every page, on the cover and the closing page, no footer. Page 1 = the cover alone; then each prompt (accent
title, grey «Use this…» line, bold label, her lines); a closing page with her Skool link. Her prompt is ONE plain style (small italic, a
wrapped line hangs): every line its own paragraph, every character as she wrote it (markdown marks, capitals, leading spaces), nothing
else in those paragraphs (her notes 2026-10-17: «keep markdown only for copy paste», «no tag bookmark», «only 100% markdown in prompts
always»). No «join»: members are inside.

    from lesson_doc_design import source_lines, split_doc, build, copy_gate, verbatim_gaps
    uv run --with python-docx --with pillow python workflows/lesson_doc_design.py "<her doc>" --title "<lesson>" [--out dir]

workflows/lesson_doc.py builds with this and uploads; workflows/aiguild_wordmark.py draws the logo PNG.
"""
import argparse, re, subprocess, sys
from pathlib import Path
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / "assets/brand/aiguild-wordmark-on-light-tight.png"     # workflows/aiguild_wordmark.py: the Loom thumbnail's own wordmark (Poppins
# Black Italic, «Guild» #631FF8; «AI» in the thumbnail's navy because its white would vanish on paper). EVERY AI Guild mark in the Doc is this
# one (her «this to be identical as in loom thumbnail», 2026-10-17): the header, the cover, the closing page
ACCENT = "7B4FE0"     # her violet softened (#6F00FF at 70 % saturation, lighter): her «a variation of purple, easy on the eyes, still on
                      # brand» for the titles, 2026-10-17; it plays the reference's orange on the titles and the closing link, 5.2:1 on white
# her website gabrielamacovei.com (measured 2026-10-17): navy #131628, warm off-white #FAFAF7, stone #E4E0D6, charcoal #333 / #5A5A5A, violet #6F00FF as a small accent
HAIR_HDR = "E4E0D6"
NAVY, VIOLET, INK, GREY, LINE, STAGE, TINT = "131628", "6F00FF", "131628", "5A5A5A", "E4E0D6", "FAFAF7", "EFE9FF"
SANS, MONO = "Arial", "Roboto Mono"       # Arial = her reference «Helpful AI Chat Prompts», measured (her «original was more aesthetic», 2026-10-17); Poppins lives in the logo
SKOOL = "https://www.skool.com/aiguild/"


# ---------- her text ----------
def source_lines(path):
    """her lines in order. A .docx is read from its XML so a nested line keeps its nesting: the earlier lesson Doc turned her leading
    spaces into a paragraph indent (2 spaces = 12 pt = 240 twips), which a copy then LOSES, flattening her markdown list in n8n.
    Here the indent becomes her spaces again, so the paste is the markdown she wrote."""
    p = Path(path)
    if p.suffix.lower() == ".docx":
        body = Document(str(p)).element.body
        if body.find(".//" + qn("w:numPr")) is not None:       # Word's automatic list markers are not text in the XML: textutil writes them out
            return _textutil_lines(p)
        out = []
        for para_el in body.iter(qn("w:p")):                     # a real XML walk: an empty <w:p/> is her blank line (a regex once merged it away)
            text = ""
            for node in para_el.iter(qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr")):
                text += node.text or "" if node.tag == qn("w:t") else ("\t" if node.tag == qn("w:tab") else "\n")
            ind = para_el.find("./" + qn("w:pPr") + "/" + qn("w:ind"))
            left = (ind.get(qn("w:left")) or ind.get(qn("w:start"))) if ind is not None else None
            lead = " " * round(int(left) / 120) if (left and left.lstrip("-").isdigit() and int(left) > 0 and text.strip()) else ""
            out += [(lead + t).rstrip() for t in text.split("\n")]
        _cross_check(out, p)
        return out
    return _textutil_lines(p)


def source_links(path):
    """[(her line, stripped, [(link text, url), ...])] for every line of a .docx that holds a hyperlink (her 2026-10-23: «this doc removed the
    links I had in first rows … if I put links leave them there»: «Proposal template: link», «Tokenizer: link», «Meeting recorder tool: Fathom»)"""
    p = Path(path)
    if p.suffix.lower() != ".docx":
        return []
    d = Document(str(p)); rels = d.part.rels; out = []
    for para_el in d.element.body.iter(qn("w:p")):
        lines, cur = [], ["", []]
        for node in para_el.iter(qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr")):
            if node.tag in (qn("w:br"), qn("w:cr")):
                lines.append(cur); cur = ["", []]; continue
            t = node.text or "" if node.tag == qn("w:t") else "\t"
            h = next((a for a in node.iterancestors(qn("w:hyperlink"))), None)
            url = None
            if h is not None:
                rid = h.get(qn("r:id"))
                url = rels[rid].target_ref if rid in rels else None
            if url and cur[1] and cur[1][-1][1] == url and cur[0].endswith(cur[1][-1][0]):
                cur[1][-1] = (cur[1][-1][0] + t, url)
            elif url:
                cur[1].append((t, url))
            cur[0] += t
        lines.append(cur)
        out += [(x.strip(), [(a.strip(), u) for a, u in ls if a.strip()]) for x, ls in lines if ls]
    return out


def source_images(path):
    """[(the line it follows, that line's occurrence number, image bytes, width in pt)] for every picture in her .docx (her 2026-10-23: «you
    removed the print screens?! leave them if they are provided»): a screenshot stays where she put it, after the same line of hers"""
    p = Path(path)
    if p.suffix.lower() != ".docx":
        return []
    d = Document(str(p)); out, seen, last = [], {}, None
    for para_el in d.element.body.iter(qn("w:p")):
        for node in para_el.iter(qn("a:blip")):
            part = d.part.related_parts.get(node.get(qn("r:embed")))
            ext = next(node.iterancestors(qn("wp:inline"), qn("wp:anchor")), None)
            ext = ext.find(qn("wp:extent")) if ext is not None else None
            if part is not None:
                out.append((last, seen.get(last, 0), part.blob, int(ext.get("cx")) / 12700 if ext is not None else 480.0))
        txt = "".join((n.text or "") if n.tag == qn("w:t") else "\n" for n in para_el.iter(qn("w:t"), qn("w:br"), qn("w:cr")))
        for ln in txt.split("\n"):
            if ln.strip():
                last = ln.strip(); seen[last] = seen.get(last, 0) + 1
    return out


def _cross_check(lines, p):
    """macOS's own converter must see the same words in the same order, blank lines included (textutil has no indents: compared stripped)"""
    ref = [l.strip() for l in _textutil_lines(p)]
    while ref and not ref[-1]:
        ref.pop()
    mine = [l.strip() for l in lines]
    while mine and not mine[-1]:
        mine.pop()
    if ref != mine:
        import difflib
        d = [l for l in difflib.unified_diff(ref, mine, "textutil", "lesson_doc_design", lineterm="", n=0)][:8]
        raise SystemExit(f"lesson_doc_design: reading {p.name} disagrees with macOS's textutil, nothing made: {d}")


def _textutil_lines(p):
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, text=True, check=True)
    text = r.stdout
    for sep in ("\r\n", "\r", "\u2028", "\u2029", "\x0b", "\x0c"):
        text = text.replace(sep, "\n")
    return [l.rstrip() for l in text.split("\n")]


def split_doc(lines, title):
    """(subtitle, prompt lines): drops the old branding line, the title and the old footer; the prompt starts at its first «#» line.
    A document with no «#» line: no subtitle, the prompt is everything under the title (the box then holds all of it, verbatim)."""
    first = next((i for i, l in enumerate(lines) if l.lstrip().startswith("#")), None)
    if first is None:
        first = 0
        while first < len(lines) and (not lines[first].strip() or lines[first].strip() == title or lines[first].strip().startswith("AI Guild")):
            first += 1
    subtitle = " ".join(l.strip() for l in lines[:first] if l.strip() and l.strip() not in (title,) and not l.strip().startswith("AI Guild"))
    prompt = [l for l in lines[first:] if l.strip() != "skool.com/aiguild"]
    while prompt and not prompt[-1].strip():
        prompt.pop()
    return subtitle, prompt


def kind(line):
    s = line.strip()
    if re.match(r"^#{1,2}\s", s): return "h1"
    if re.match(r"^#{3,}\s", s): return "h3"
    if re.fullmatch(r"-{3,}", s): return "rule"
    if not s: return "blank"
    return "text"


# ---------- docx helpers ----------
def el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k), str(v))
    return e


def run(p, text, font=SANS, size=10.5, color=INK, bold=False, italic=False, spacing=None):
    r = p.add_run(text)
    r.font.name = font; r.font.size = Pt(size); r.font.bold = bold; r.font.italic = italic
    r.font.color.rgb = RGBColor.from_string(color)
    rpr = r._element.get_or_add_rPr()
    rpr.find(qn("w:rFonts")).set(qn("w:eastAsia"), font)
    if spacing is not None:
        rpr.append(el("w:spacing", **{"w:val": int(spacing * 20)}))      # letter spacing in pt
    return r


def para(container, before=0, after=0, line=None, align=None, indent=None):
    p = container.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(before); pf.space_after = Pt(after)
    if line: pf.line_spacing = line
    if align: p.alignment = align
    if indent: pf.left_indent = Pt(indent)
    return p


def tight(p, pt):
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY; p.paragraph_format.line_spacing = Pt(pt)
    return p


def shade_para(p, fill):
    p._p.get_or_add_pPr().append(el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill}))


def border_para(p, side="bottom", color=VIOLET, size=12, space=6):
    ppr = p._p.get_or_add_pPr()
    b = el("w:pBdr"); b.append(el(f"w:{side}", **{"w:val": "single", "w:sz": size, "w:space": space, "w:color": color})); ppr.append(b)


def one_cell(doc, fill=None, borders=None, pad=(14, 16, 14, 16), width=None):
    """a single-cell table used as a box; borders = {side: (color, eighths-of-pt)}; pad in pt (top, right, bottom, left)"""
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = t.cell(0, 0)
    tcpr = c._tc.get_or_add_tcPr()
    if fill:
        tcpr.append(el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill}))
    b = el("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        if borders and side in borders:
            col, sz = borders[side]; b.append(el(f"w:{side}", **{"w:val": "single", "w:sz": sz, "w:space": 0, "w:color": col}))
        else:
            b.append(el(f"w:{side}", **{"w:val": "nil"}))
    tcpr.append(b)
    m = el("w:tcMar")
    for side, v in zip(("top", "right", "bottom", "left"), pad):
        m.append(el(f"w:{side}", **{"w:w": int(v * 20), "w:type": "dxa"}))
    tcpr.append(m)
    if width:
        c.width = width
    c.paragraphs[0]._p.getparent().remove(c.paragraphs[0]._p)          # start empty: every paragraph we add is hers or ours on purpose
    return c


def page_field(p, size, color):
    """PAGE field, every run of it (begin, code, result, end) carrying the same size and colour"""
    for part in ("begin", "instr", "separate", "result", "end"):
        r = run(p, "1" if part == "result" else "", size=size, color=color)
        if part == "instr":
            it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = " PAGE "; r._element.append(it)
        elif part != "result":
            r._element.append(el("w:fldChar", **{"w:fldCharType": part}))


def link(p, text, url, size, color, bold=False):
    part = p.part
    rid = part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    h = el("w:hyperlink", **{"r:id": rid})
    r = run(p, text, size=size, color=color, bold=bold); r.font.underline = True
    h.append(r._element)
    p._p.append(h)


def setup_page(doc):
    s = doc.sections[0]
    s.page_width, s.page_height = Inches(8.5), Inches(11)
    s.left_margin = s.right_margin = Pt(55)                 # the reference's page, measured: 55 pt sides, the logo 38 pt from the top
    s.top_margin, s.bottom_margin = Pt(66), Pt(60)
    s.header_distance, s.footer_distance = Pt(38), Inches(0.4)
    st = doc.styles["Normal"]; st.font.name = SANS; st.font.size = Pt(10.5)
    st.element.get_or_add_rPr().find(qn("w:rFonts")).set(qn("w:eastAsia"), SANS)
    return s


def header_row(hdr, logo_path, logo_h):
    """the small AI Guild wordmark centred at the top of every page, nothing else (her reference 2026-10-17)"""
    p = hdr.paragraphs[0]; p.paragraph_format.space_after = Pt(0); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(logo_path), height=logo_h)


# ---------- the prompt box ----------
BODY, MUTE, HAIR, SOFT, RULE, PAPER, EDGE = "333333", "C9C3B5", "E4E0D6", "B9A4FC", "B5AFA2", "F5F3EE", "DDD8CC"
KEEP = {"AI": "AI", "API": "API", "FAQ": "FAQ", "(FAQ)": "(FAQ)", "UAE": "UAE", "N8N": "n8n", "CRM": "CRM", "LLM": "LLM", "ID": "ID"}


def nice_case(label):
    """«ROLE & IDENTITY» -> «Role & identity» for the contents list (the box keeps her capitals)"""
    words = [KEEP.get(w, w.lower()) for w in label.split()]
    if words and words[0] not in KEEP.values():
        words[0] = words[0][:1].upper() + words[0][1:]
    return " ".join(words)


# the title colour: her brand has ONE non-purple colour that reads as text, the thumbnail's navy (her «sub chapters other colour than
# purple, from my brand colours, 2 versions», 2026-10-17): A = navy titles, B = navy titles on a band of her stone #E4E0D6.
# HER PICK 2026-10-17: A («ok this is good enough»), the default everywhere; B stays only as an option
# 2026-10-17 later: «still not amazing ... make it identical in terms of design decisions», then «chapter titles a variation of purple, easy
# on the eyes, still on brand» -> A = the soft violet ACCENT everywhere the reference has its orange; N = the earlier navy titles
VARIANTS = {"A": {"title": ACCENT, "band": None}, "N": {"title": NAVY, "band": None}}
# the reference, measured in pt, then opened up past it (her «more space between title», «original has more spacing, ours feels crowded»,
# 2026-10-17: her prompts are long lines that wrap into blocks, so they need more air than the reference's short lines): wrapped lines
# 13 -> 15 pt, line to line 17 -> 21 pt, the title and the usage line with room around them
REF = {"title": 18, "use": 12, "label": 11, "line": 9.5, "line_pitch": 15, "line_after": 6, "hang": 24, "blank": 9,
       "title_before": 14, "title_after": 8, "use_pitch": 19, "use_after": 7, "label_after": 3, "cover_gap": 30,
       "cover_brand_top": 187, "cover_brand_w": 230, "cover_title": 20, "cover_sub": 11, "close_brand_w": 160, "close_title": 14, "close_link": 11,
       "grey": "808080", "body": "404040", "rule": "C8C8C8"}


def plain_line(doc, line):
    """one line of her prompt as she wrote it, nothing else in the paragraph (no bookmark, link or field: her «no tag bookmark», «only
    100% markdown in prompts always»): ONE face, size and colour for every line, the reference's measured Arial italic 9.5 pt #404040,
    13 pt between wrapped lines, 4 pt after each line, a wrapped line hanging 24 pt. Her leading spaces stay spaces. An empty line of hers
    stays an empty paragraph (it pastes as her blank line) but only 6 pt tall, so the page keeps the reference's even rhythm."""
    p = para(doc, after=REF["line_after"] if line.strip() else 0)
    tight(p, REF["line_pitch"] if line.strip() else REF["blank"])
    p.paragraph_format.keep_together = True
    p.paragraph_format.left_indent = Pt(REF["hang"]); p.paragraph_format.first_line_indent = Pt(-REF["hang"])
    run(p, line, size=REF["line"], color=REF["body"], italic=True)


# ---------- her document's structure ----------
# n8n's own field names: a line holding only one of these starts a block that goes into that field (her «Second Flow» doc, 2026-10-15)
FIELDS = {"SYSTEM PROMPT": "System prompt", "SYSTEM": "System prompt", "SYSTEM MESSAGE": "System message",
          "USER PROMPT": "User prompt", "USER": "User prompt", "USER MESSAGE": "User message"}
USE_ONE = "Use this in n8n: copy everything under Prompt, from its first line to its last."          # the reference's «Use this when…» voice
USE_MANY = "Use this in n8n: copy each part into the n8n field of the same name."


def _is_section(lines, i):
    """her prompt title: a short ALL-CAPS line with «PROMPT» in it, a blank line before and after («WORKFLOW PROMPT», «AI AGENT PROMPT»)"""
    s = lines[i].strip()
    blank = lambda j: j < 0 or j >= len(lines) or not lines[j].strip()
    return (s not in FIELDS and "PROMPT" in s and s == s.upper() and len(s.split()) <= 5 and re.fullmatch(r"[A-Z0-9 &/()-]+", s) is not None
            and blank(i - 1) and blank(i + 1))


def _trim(block):
    while block and not block[0].strip():
        block.pop(0)
    while block and not block[-1].strip():
        block.pop()
    return block


def _numbered_heads(lines):
    """the line numbers of her numbered section headings («1. SYSTEM MESSAGE», «2. USER MESSAGE», «3. How to configure the AI node»,
    2026-10-23): numbered 1, 2, 3 in order, each an n8n field name, a «How to» line, an ALL-CAPS title after a blank line, or a line after a
    run of blank lines. Two at least, else none (a numbered list inside a prompt is not a heading: it restarts the count or is plain text)."""
    heads, want = [], 1
    for i, l in enumerate(lines):
        m = re.match(r"^\s*(\d+)\.\s+(\S.{1,70})$", l)
        if not m or int(m.group(1)) != want:
            continue
        rest = m.group(2).strip().rstrip(":")
        blanks, j = 0, i - 1
        while j >= 0 and not lines[j].strip():
            blanks += 1; j -= 1
        caps = rest == rest.upper() and re.search(r"[A-Z]", rest) and len(rest.split()) <= 5
        if rest.upper() in FIELDS or re.match(r"(?i)how to\b", rest) or blanks >= 2 or (caps and (blanks >= 1 or j < 0 or lines[j].strip().endswith(":"))):
            heads.append(i); want += 1
    return heads if len(heads) >= 2 else []


def parse_doc(lines, title):
    """(subtitle, sections). sections = [{"title", "intro": [her lines], "blocks": [{"label", "lines"}]}]: every block is what ONE n8n
    field receives, her lines exactly. A document with n8n field names (SYSTEM / USER …) is split at them, under her «… PROMPT» titles; any
    other document is ONE block «Prompt» under her subtitle (the «#» markdown prompt of «Your third workflow»)."""
    lines = [l for l in lines if l.strip() != "skool.com/aiguild"]
    heads = _numbered_heads(lines)
    if heads:                                    # HER STRUCTURE, KEPT (2026-10-23 «leave text closer to original, coloured bold System prompt /
        secs = []                                # user prompt / how to, the 3 things, plus the links in my intro»): her intro as she wrote it,
        for k, h in enumerate(heads):            # then each numbered heading in her words with her lines under it; nothing added
            body = _trim(list(lines[h + 1:heads[k + 1] if k + 1 < len(heads) else len(lines)]))
            head = lines[h].strip()
            secs.append({"title": head, "intro": [], "verbatim": True, "blocks": [{"label": head, "anchor": head, "lines": body}]})
        secs = [x for x in secs if x["blocks"][0]["lines"]]
        if secs:
            secs[0]["pre"] = _trim([l.rstrip() for l in lines[:heads[0]]])
        return "", secs
    if not any(l.strip() in FIELDS for l in lines):
        subtitle, prompt = split_doc(lines, title)
        return subtitle, [{"title": subtitle or title, "intro": [], "blocks": [{"label": "Prompt", "lines": prompt}]}]
    secs, cur, block = [], None, None
    for i, l in enumerate(lines):
        st = l.strip()
        if block is None and cur is None and st in ("", title) or (block is None and st.startswith("AI Guild")):
            continue
        if st in FIELDS:
            if cur is None:
                cur = {"title": title, "intro": [], "blocks": []}; secs.append(cur)
            block = {"label": FIELDS[st], "lines": []}; cur["blocks"].append(block); continue
        if _is_section(lines, i):
            cur = {"title": nice_case(st), "intro": [], "blocks": []}; secs.append(cur); block = None; continue
        if block is None:
            if st:
                if cur is None:
                    cur = {"title": title, "intro": [], "blocks": []}; secs.append(cur)
                cur["intro"].append(st)
            continue
        block["lines"].append(l)
    for sec in secs:
        for b in sec["blocks"]:
            _trim(b["lines"])
        sec["blocks"] = [b for b in sec["blocks"] if b["lines"]]
    secs = [x for x in secs if x["blocks"]]
    if len(secs) > 1:
        for n, x in enumerate(secs, 1):
            x["title"] = f"{n}. {x['title']}"
    return "", secs


def all_blocks(secs):
    return [b for x in secs for b in x["blocks"]]


def block_paragraphs(doc, secs):
    """[(index of its first paragraph, [its paragraphs])] per block, in order: the paragraphs right under each block's label"""
    ps, out, k = doc.paragraphs, [], 0
    for b in all_blocks(secs):
        lab = b.get("anchor") or b["label"] + ":"
        while k < len(ps) and ps[k].text.strip() != lab:
            k += 1
        if k >= len(ps):
            raise ValueError(f"no «{lab}» label for block {len(out) + 1}")
        start, got, k = k + 1, [], k + 1
        while k < len(ps) and len(got) < len(b["lines"]):
            if not ps[k].text and ps[k]._p.find(".//" + qn("w:drawing")) is not None:
                k += 1; continue                               # her screenshot between her lines: not part of what a member pastes
            got.append(ps[k]); k += 1
        out.append((start, got))
    return out


# ---------- the page ----------
def _title(doc, text, v, first):
    p = para(doc, before=REF["title_before"] if first else REF["title_before"] + 22, after=REF["title_after"], line=1.1)
    p.paragraph_format.page_break_before = first; p.paragraph_format.keep_with_next = True
    if v["band"]:                                            # a soft stone band: the shading, padded by a border in the same colour
        ppr = p._p.get_or_add_pPr(); bdr = el("w:pBdr")
        for side in ("top", "left", "bottom", "right"):
            bdr.append(el(f"w:{side}", **{"w:val": "single", "w:sz": 4, "w:space": 7, "w:color": v["band"]}))
        ppr.append(bdr)                                      # pBdr before shd: Word's schema order
        ppr.append(el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": v["band"]}))
        p.paragraph_format.left_indent = Pt(8); p.paragraph_format.right_indent = Pt(8)
    run(p, text, size=REF["title"], color=v["title"], bold=True)


def _grey(doc, text):
    p = para(doc, after=REF["use_after"], line=1.45); p.paragraph_format.keep_with_next = True
    run(p, text, size=REF["use"], color=REF["grey"], italic=True)


def _cover_block(doc, title, v, brand_w, title_size, after_title, rule_first=False):
    """the reference's brand block, used twice like it does: the cover (brand, title, grey line, thin rule) and the closing page
    (thin rule, brand, title, her Skool link). The brand is the Loom thumbnail's wordmark, as wide as the reference's caps line"""
    def rule():
        p = tight(para(doc, before=0, after=0, align=WD_ALIGN_PARAGRAPH.CENTER), 4)
        p.paragraph_format.left_indent = Inches(1.75); p.paragraph_format.right_indent = Inches(1.75)
        border_para(p, "bottom", REF["rule"], 4, 1)
    if rule_first:
        rule(); para(doc, after=11)
    p = para(doc, after=14 if rule_first else 18, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.0)
    p.add_run().add_picture(str(LOGO), width=Pt(brand_w))                 # the Loom thumbnail's wordmark where the reference sets its caps
    p = para(doc, after=after_title, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.0)
    run(p, title, size=title_size, color="000000", bold=True)
    return rule


def _rich(doc, line, links, v, first):
    """one line of her intro as she wrote it: her title line in the accent, a short «…:» line as a bold label, the rest body text; every
    link of hers stays a link on its own words"""
    s = line.strip()
    if first:                                                 # her hand edits of 2026-10-23: a blank line under the header, the title centred
        q = para(doc, after=REF["title_after"]); q.paragraph_format.page_break_before = True; tight(q, REF["blank"] * 2)
        p = para(doc, before=REF["title_before"], after=REF["title_after"], line=1.1, align=WD_ALIGN_PARAGRAPH.CENTER)
        run(p, s, size=REF["title"], color=v["title"], bold=True); return
    if not s:
        tight(para(doc, after=0), REF["blank"]); return
    p = para(doc, after=REF["line_after"], line=1.3)
    if s.endswith(":") and len(s.split()) <= 4 and not links:
        run(p, s, size=REF["label"], color="000000", bold=True); return
    k = 0
    for t, url in links:
        i = s.find(t, k)
        if i < 0:
            continue
        if i > k:
            run(p, s[k:i], size=REF["use"] - 1, color=REF["body"])
        link(p, t, url, REF["use"] - 1, v["title"]); k = i + len(t)
    if k < len(s):
        run(p, s[k:], size=REF["use"] - 1, color=REF["body"])


def build(title, subtitle, secs, out, variant="A", links=(), images=()):
    """her reference «Helpful AI Chat Prompts», copied decision for decision (2026-10-17: «make it identical in terms of design decisions»;
    the SOP with every measurement: .claude/skills/edit-skool-video/LESSON-DOC-DESIGN.md):
    one typeface (Arial) for every word, ONE accent colour (the soft violet) for the titles and the closing link, black for
    the lesson title and the «Prompt:» label, three greys (#808080 usage line and cover line, #404040 her prompt, #C8C8C8 rule); the small
    Loom thumbnail's AI Guild wordmark small at the top of every prompt page (the cover and the closing page carry only the big one); no footer, no page numbers. Page 1 = the cover alone:
    the same wordmark big where the reference has its brand caps, the lesson title in bold black, one grey line on what is inside, a thin rule. Then each prompt: its accent title
    (numbered when there are several), a grey italic «Use this…» line, a bold label, her lines. Last page = the closing block: a thin rule,
    the wordmark, the lesson title, her Skool link in the accent."""
    v = VARIANTS[variant]
    doc = Document(); s = setup_page(doc)
    from io import BytesIO
    text_w = (s.page_width - s.left_margin - s.right_margin) / 12700
    seen, pending = {}, list(images)
    def emit(line):                                           # after each line of hers, the screenshots she put right after it
        t = line.strip()
        if not t:
            return
        seen[t] = seen.get(t, 0) + 1
        for img in [x for x in pending if x[0] == t and x[1] == seen[t]]:
            q = para(doc, before=6, after=10, align=WD_ALIGN_PARAGRAPH.CENTER)
            q.add_run().add_picture(BytesIO(img[2]), width=Pt(min(img[3], text_w))); pending.remove(img)
    header_row(s.header, LOGO, Pt(14))
    s.different_first_page_header_footer = True              # the cover: the big wordmark only, no small one above it (her «page 1 and
    s.first_page_header.paragraphs[0].text = ""              # 3 leave only the big text AI GUILD, not duplicate», 2026-10-17)
    n = len(all_blocks(secs))
    p = para(doc, before=REF["cover_brand_top"] - 66 - 20)             # the title lands where the reference's does (the wordmark is taller than its caps)
    tight(p, 1)
    rule = _cover_block(doc, title, v, REF["cover_brand_w"], REF["cover_title"], 14)
    p = para(doc, after=34, align=WD_ALIGN_PARAGRAPH.CENTER)
    verbatim = bool(secs and secs[0].get("verbatim"))
    if not verbatim:                                         # her own structure carries no line of ours (2026-10-23)
        run(p, f"{n} plug-and-play prompt{'s' if n > 1 else ''} for n8n, ready to paste", size=REF["cover_sub"], color=REF["grey"])
    rule()
    many = n > 1
    if verbatim:
        lk = {}
        for line, ls in links:
            lk.setdefault(line, ls)
        pre = secs[0].get("pre") or []
        lab = next((k for k, l in enumerate(pre) if k and l.strip().endswith(":") and len(l.split()) <= 4 and not lk.get(l.strip())), len(pre))
        for k, line in enumerate(pre):
            if k == lab:                                     # her own edit (2026-10-23): two blank lines between her intro and «Prompts:»
                for _ in range(2):
                    tight(para(doc, after=REF["line_after"]), REF["blank"])
            _rich(doc, line, lk.get(line.strip(), []), v, k == 0); emit(line)
        if lab == len(pre) and pre:
            for _ in range(2):
                tight(para(doc, after=REF["line_after"]), REF["blank"])
        if not pre:
            para(doc).paragraph_format.page_break_before = True
    for k_sec, sec in enumerate(secs):
        _title(doc, sec["title"], v, k_sec == 0 and not verbatim); emit(sec["title"])
        if sec.get("verbatim"):
            for line in sec["blocks"][0]["lines"]:
                plain_line(doc, line); emit(line)
            continue
        for line in (sec["intro"] or [USE_MANY if many else USE_ONE]):
            _grey(doc, line)
        for k, b in enumerate(sec["blocks"]):
            p = para(doc, before=0 if k == 0 else 14, after=REF["label_after"]); p.paragraph_format.keep_with_next = True
            run(p, b["label"] + ":", size=REF["label"], color="000000", bold=True)
            for line in b["lines"]:
                plain_line(doc, line); emit(line)
    if pending:
        raise SystemExit(f"lesson_doc_design: {len(pending)} screenshot(s) of hers could not be placed (after «{pending[0][0]}»), nothing kept")
    # the closing page, alone like the reference's: her Skool in the page itself (her «and link to skool, my skool»; no footer exists)
    end = doc.add_section(WD_SECTION.NEW_PAGE)               # the closing page is its own section with an empty header: the big
    for h in (end.header, end.first_page_header):            # wordmark only, like the cover (her note above)
        h.is_linked_to_previous = False
        h.paragraphs[0].text = ""
    p = para(doc, after=0); tight(p, 1)
    _cover_block(doc, title, v, REF["close_brand_w"], REF["close_title"], 12, rule_first=True)
    p = para(doc, align=WD_ALIGN_PARAGRAPH.CENTER); link(p, "skool.com/aiguild", SKOOL, REF["close_link"], v["title"], bold=True)
    doc.save(out)


def copy_gate(secs, docx_path):
    """what a member copies out of each block (its paragraphs, one per line) == her lines for that field, character for character"""
    d = Document(str(docx_path))
    for b, (_i, ps) in zip(all_blocks(secs), block_paragraphs(d, secs)):
        got, want = "\n".join(p.text for p in ps), "\n".join(b["lines"])
        if got != want:
            i = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
            return f"«{b['label']}»: first difference at char {i}: doc {got[max(0, i - 30):i + 30]!r} vs hers {want[max(0, i - 30):i + 30]!r}"
    return None


def verbatim_gaps(lines, docx_path):
    """her lines (stripped, non-empty) missing from the built doc's text (case-blind only for her ALL-CAPS prompt titles)"""
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(docx_path)], capture_output=True, text=True, check=True)
    have = {l.strip() for l in r.stdout.replace("\u2028", "\n").replace("\u2029", "\n").split("\n")}
    low = {h.lower().split(". ", 1)[-1] for h in have}
    return [l.strip() for l in lines if l.strip() and l.strip() not in have and l.strip().lower() not in low]


def make(source, title, out_dir, variant="A"):
    """her document -> the designed .docx, gated: returns (path, sections). Nothing is kept when a line of hers would change."""
    lines = source_lines(source)
    subtitle, secs = parse_doc(lines, title)
    if not secs:
        raise SystemExit(f"lesson_doc_design: no prompt found in {Path(source).name}")
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    path = out / (re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower() + f"-{variant}.docx")
    links = source_links(source); images = source_images(source)
    if secs:
        secs[0]["links"] = [(t, u) for _l, ls in links for t, u in ls]       # lesson_doc.readback proves them again on Google's own export
        secs[0]["n_images"] = len(images)
    build(title, subtitle, secs, path, variant, links, images)
    bad = copy_gate(secs, path)
    if not bad and links:                                     # every link of hers is in the doc, on its own words (her rule 2026-10-23)
        got = {(t, u) for _l, ls in source_links(path) for t, u in ls}
        miss = [(t, u) for _l, ls in links for t, u in ls if (t, u) not in got]
        if miss:
            bad = f"her links are not in the doc: {miss[:3]}"
    if bad:
        path.unlink(); raise SystemExit(f"lesson_doc_design: a block would not paste exactly as she wrote it, nothing kept: {bad}")
    dropped = [l.strip() for l in lines if l.strip() and l.strip() not in (title, "skool.com/aiguild") and not l.strip().startswith("AI Guild")
               and l.strip() not in FIELDS]
    gaps = verbatim_gaps(dropped, path)
    if gaps:
        path.unlink(); raise SystemExit(f"lesson_doc_design: {len(gaps)} of her lines are not in the doc, nothing kept: {gaps[:3]}")
    return path, secs


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("source"); ap.add_argument("--title", required=True); ap.add_argument("--out", default=".")
    ap.add_argument("--variant", default="A", choices=sorted(VARIANTS))
    a = ap.parse_args()
    path, secs = make(a.source, a.title, a.out, a.variant)
    bl = all_blocks(secs)
    print(f"{path}  ({len(bl)} block(s): {', '.join(b['label'] for b in bl)}; each copies out identical to hers)")


if __name__ == "__main__":
    main()
