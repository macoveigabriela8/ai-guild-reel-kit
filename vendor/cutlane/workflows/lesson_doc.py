#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.64.0", "python-docx", "pillow"]
# ///
"""lesson_doc.py — her lesson resource (the prompt she shares) as ONE designed Google Doc in her Drive folder «AI Guild», named after the
lesson. The design is her reference «Helpful AI Chat Prompts» copied decision for decision (2026-10-17; workflows/lesson_doc_design.py,
SOP .claude/skills/edit-skool-video/LESSON-DOC-DESIGN.md): the Loom thumbnail's AI Guild wordmark atop every page and on the cover, a cover page alone, each prompt with a
soft-violet title, a grey italic usage line, «Prompt:» and her lines in ONE plain style (no box, no bookmark tags), a closing page with
skool.com/aiguild, no footer, no «join» button). Her words are never changed: the box is her prompt character for character,
leading spaces included, so a member's copy pastes into n8n as the markdown she wrote (the HTML Doc of 2026-10-16 turned those spaces
into a paragraph indent, which a copy drops: nested lists arrived flat).

    uv run workflows/lesson_doc.py <prompts.docx|.txt|.md> --title "Your third AI Agent" [--out dir] [--test] [--docx-only]
        prints JSON {id, url, docx, updated, proof}
    --test        publish into the private My Drive folder «AI Guild lesson-doc tests (private)» instead of «AI Guild»
    --docx-only   build and gate the .docx, no Drive

How it gets to Drive: the designed .docx is uploaded through Drive's own API from her signed-in Drive tab (workflows/drive_web.py, the publish
browser profile) and Drive converts it to a Google Doc. No Claude connector (the terminal `claude` moved to an account without the Google
Drive connector on 2026-10-17) and no OAuth app.
  1. a CANDIDATE goes to the private test folder first and is proven there (below); nothing public is touched if it fails
  2. then the lesson's Doc in «AI Guild»: an existing Doc with the lesson's exact name is UPDATED in place (same link, the Skool lesson's
     resource link keeps working; Drive keeps the old revision), else a new one is made; the candidate goes to the trash
  3. the published Doc is read back and proven again
The proof (readback): Google's own .docx export of the Doc — the box equals her prompt char for char, the header holds the logo, the closing
page the link skool.com/aiguild, the lines under «Prompt:» equal her prompt and hold ONLY her text in one plain style (no
bookmark tag, link or field: her «only 100% markdown in prompts always») — and a real copy: Docs' Find lands on her first line under
«Prompt:», it is selected to the end and copied, and the clipboard must be her prompt and then only the closing skool.com/aiguild line.

The Drive folder is shared «Anyone with the link: Viewer» once (skool-publish.py --share-folder): every Doc made inside inherits it.
"""
import argparse, json, re, sys, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lesson_doc_design import make, all_blocks, block_paragraphs    # noqa: E402
from drive_web import Drive, GDOC                            # noqa: E402
import skool_names                                            # noqa: E402

FOLDER_ID = "1a_q_WtKxCBeQG6w3vu9n9svnOlZbS7wo"            # her Drive folder «AI Guild» (public: anyone with the link can view)
FOLDER_URL = f"https://drive.google.com/drive/folders/{FOLDER_ID}"
TEST_FOLDER = "AI Guild lesson-doc tests (private)"          # in her My Drive root, not shared
SKOOL = "https://www.skool.com/aiguild/"


def doc_url(doc_id):
    return f"https://docs.google.com/document/d/{doc_id}/edit?usp=sharing"


class ProofError(RuntimeError):
    pass


def _diff(got, want):
    i = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
    return f"at char {i}: Doc {got[max(0, i - 30):i + 30]!r} vs hers {want[max(0, i - 30):i + 30]!r}"


def readback(d, fid, secs, out, tag):
    """Google's export of the Doc, checked against her blocks and the design; raises ProofError naming the first thing that broke.
    Returns the proof, with each block's Find skip count for copy_proof."""
    from docx import Document
    path = Path(out) / f"{tag}.readback.docx"
    path.write_bytes(d.export(fid, "docx"))
    doc = Document(str(path))
    try:
        found = block_paragraphs(doc, secs)
    except ValueError as e:
        raise ProofError(f"the converted Doc lost a block label: {e}")
    skips, chars = [], 0
    for b, (start, pps) in zip(all_blocks(secs), found):
        got, want = "\n".join(p.text for p in pps), "\n".join(b["lines"])
        if got != want:
            raise ProofError(f"«{b['label']}» != her lines {_diff(got, want)}")
        chars += len(got)
        for p in pps:                                        # her note 2026-10-17 «no tag bookmark», «only 100% markdown in prompts always»
            extra = [t for t in ("w:bookmarkStart", "w:hyperlink", "w:fldChar", "w:fldSimple", "w:drawing", "w:commentRangeStart", "w:ins ", "w:del ")
                     if "<" + t in p._p.xml]
            if extra:
                raise ProofError(f"a prompt line holds something besides her text ({', '.join(t.strip() for t in extra)}): {p.text[:40]!r}")
        looks = {(r.font.name, r.font.size, str(r.font.color.rgb) if r.font.color and r.font.color.type else None, r.font.bold, r.font.italic)
                 for p in pps for r in p.runs if r.text}
        if len(looks) > 1:
            raise ProofError(f"«{b['label']}» is not one plain style: {sorted(map(str, looks))[:3]}")
        key = _find_key(b["lines"])
        skips.append(sum(p.text.lower().count(key.lower()) for p in doc.paragraphs[:start]))
    z = zipfile.ZipFile(path)
    xml = {n: z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml") or n.endswith(".rels")}
    if "<w:drawing" not in "".join(v for n, v in xml.items() if re.match(r"word/header\d*\.xml$", n)):
        raise ProofError("the header lost the AI Guild logo")
    body = xml["word/document.xml"]
    if SKOOL not in xml.get("word/_rels/document.xml.rels", "") or "skool.com/aiguild" not in "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", body)):
        raise ProofError("the page lost its visible skool.com/aiguild link")
    want_links = (secs[0].get("links") if secs else None) or []
    if want_links:                                           # her links (2026-10-23 «if I put links leave them there») survive Drive's conversion
        from lesson_doc_design import source_links
        got = {(t, u) for _l, ls in source_links(path) for t, u in ls}
        miss = [f"{t} -> {u}" for t, u in want_links if (t, u) not in got]
        if miss:
            raise ProofError(f"the Doc lost her links: {miss[:3]}")
    n_img = (secs[0].get("n_images") if secs else 0) or 0
    if n_img and body.count("<w:drawing") - 2 < n_img:          # the cover and the closing page carry the wordmark; the rest are her screenshots
        raise ProofError(f"the Doc lost her screenshots: {max(0, body.count('<w:drawing') - 2)} of {n_img} are in it")
    if re.search(r'<w:hyperlink [^>]*w:anchor=', body):
        raise ProofError("an internal jump link in the page (it needs a bookmark tag in the prompt)")
    return {"prompt_chars": chars, "blocks": [b["label"] for b in all_blocks(secs)], "skips": skips, "readback": str(path)}


def _find_key(lines):
    """what Docs' Find types to land on a block: its first non-empty line, at most 60 characters"""
    return next(l.strip() for l in lines if l.strip())[:60]


def copy_proof(d, fid, secs, skips):
    """a member's copy, for real, block by block: Docs' own Find puts the cursor on the block's first line (skip = earlier matches), select
    to the end of the document, copy: the clipboard must START with her lines for that field, followed by a line break or the end."""
    ctx = d.page.context
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://docs.google.com")
    mod = "Meta" if sys.platform == "darwin" else "Control"
    copied = []
    for b, skip in zip(all_blocks(secs), skips):
        page = ctx.new_page()
        try:
            page.goto(f"https://docs.google.com/document/d/{fid}/edit", wait_until="domcontentloaded", timeout=60_000)
            page.wait_for_timeout(8000)
            page.keyboard.press(f"{mod}+f"); page.wait_for_timeout(1200)
            page.keyboard.type(_find_key(b["lines"]), delay=15); page.wait_for_timeout(1500)
            for _ in range(skip):
                page.keyboard.press("Enter"); page.wait_for_timeout(500)
            page.keyboard.press("Escape"); page.wait_for_timeout(800)
            page.keyboard.press("Home"); page.keyboard.press(f"{mod}+Shift+ArrowDown"); page.wait_for_timeout(800)
            page.evaluate("navigator.clipboard.writeText('')")
            page.keyboard.press(f"{mod}+c"); page.wait_for_timeout(1500)
            clip = page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n")
        finally:
            page.close()
        want = "\n".join(b["lines"])
        if not (clip.startswith(want) and (len(clip) == len(want) or clip[len(want)] == "\n")):
            raise ProofError(f"a copy of «{b['label']}» from the Doc != her lines {_diff(clip[:len(want) + 40], want)}")
        copied.append(len(want))
    return copied


def prove(d, fid, secs, out, tag):
    p = readback(d, fid, secs, out, tag)
    p["copied_chars"] = sum(copy_proof(d, fid, secs, p.pop("skips")))
    return p


def publish(source, title, out=".", parent=FOLDER_ID, test=False, page=None, variant="A", name=None, doc_id=None):
    """her document -> the designed, proven Google Doc, named «<lesson> – Prompt(s)» (skool_names). page = an open page of the publish
    profile (skool-publish.py's browser), else this opens the profile itself. doc_id = update THAT Doc in place (same link) and give it the
    new name. Returns {id, url, name, what, docx, updated, proof}; raises SystemExit / ProofError and leaves nothing public broken."""
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    docx, secs = make(source, title, out, variant)           # the local gates: copy_gate + verbatim, nothing kept if a line of hers changed
    what = skool_names.prompt_what(len(all_blocks(secs)))
    name = name or skool_names.full_name(title, what)
    d = Drive(page=page)
    try:
        test_folder = d.folder(TEST_FOLDER)
        cand = d.upload(docx, f"{name} (candidate)", parent=test_folder, convert_to=GDOC)
        try:
            proof = prove(d, cand, secs, out, "candidate")
        except ProofError as e:
            raise ProofError(f"{e} (candidate kept for a look: {doc_url(cand)})") from None
        target = test_folder if test else parent
        if doc_id:
            fid, updated = d.replace(doc_id, docx), True
        else:
            hit = [f for f in d.find(name, target) if f["mimeType"] == GDOC]
            if hit:
                fid, updated = d.replace(hit[0]["id"], docx), True
            else:
                fid, updated = d.upload(docx, name, parent=target, convert_to=GDOC), False
        if d.meta(fid, "name")["name"] != name:
            d.rename(fid, name)
        proof = prove(d, fid, secs, out, "published")
        d.trash(cand)
    finally:
        d.close()
    return {"id": fid, "url": doc_url(fid), "name": name, "what": what, "docx": str(docx), "updated": updated,
            "folder": "test" if test else target, "proof": proof}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("source"); ap.add_argument("--title", required=True)
    ap.add_argument("--module", default=None, help="ignored (the 2026-10-16 header line; the header is the logo only now)")
    ap.add_argument("--out", default="."); ap.add_argument("--test", action="store_true"); ap.add_argument("--docx-only", action="store_true")
    ap.add_argument("--variant", default="A", help="A = soft violet accent (default), N = the earlier navy titles (lesson_doc_design.VARIANTS)")
    ap.add_argument("--name", default=None, help="the Drive file name (default: «<lesson> – Prompt(s)», skool_names)")
    ap.add_argument("--doc-id", default=None, help="update THIS Doc in place (same link) and rename it")
    a = ap.parse_args()
    if a.docx_only:
        docx, secs = make(a.source, a.title, a.out, a.variant)
        print(json.dumps({"docx": str(docx), "blocks": [b["label"] for b in all_blocks(secs)]})); return
    print(json.dumps(publish(a.source, a.title, a.out, test=a.test, variant=a.variant, name=a.name, doc_id=a.doc_id)))


if __name__ == "__main__":
    main()
