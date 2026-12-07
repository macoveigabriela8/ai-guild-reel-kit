# B-ROLL SOP: the skill picks every picture alone, for ANY topic (her rules 2026-11-19)

Goal: she gives zero picture feedback. Every rule below is either DONE BY CODE (a renderer that always looks the same) or
CHECKED BY A GATE (`reel.py qa`, inside `ship.sh`) that fails a bad choice before she sees a storyboard.
Learnt from the reference's WeKnora reel (`research/ref-weknora/Dfm-2Y4ElOF.mp4`), 3 of the reference reels (`research/ref/reels/`),
the stars screen in `research/stars-ref/lqjHs9IOjNI.mp4`, and her notes on our WeKnora v3 ("boring", "Slack and WeKnora were key
moments and the b-roll was bad", "searchable inside PDFs = the PDF icon and a search", "stars need a stunning design, always").
Side by side, ours vs the reference vs the reference: `jobs/weknora-v3/compare-ours-refs.jpg`. HOW to fetch each source: `BROLL-REAL.md`, `BROLL-GEN.md`, `LOGOS.md`.

## Step 1: read her words and mark every phrase with ONE class
| class | how to spot it (any topic) | the picture | made by |
|---|---|---|---|
| **KEY: a name** | a brand, app, site or tool she names (capitalised word in the transcript that is in the logo library `assets/logos/MARKS.json`, or the job's `"tool"`) | that brand FULL-BLEED: its logo big on its own colour, or its own title card / hero; then its real UI if the sentence goes on | `brandcard.mjs --logo <logo.py file> --bg <brand colour>`; the tool's demo-video title frame (`reel.py frames --crop`) |
| **KEY: a file format** | PDF, Excel, CSV, Docs, slides… | the format's famous icon + the action she says (search, open, export) | `brandcard.mjs --logo pdf-file --search --type "<query>"` |
| **DOES** | what the tool does ("finds the document", "gives the answer", "shows the source") | the tool's REAL screen doing exactly that, cropped to it, readable on a phone | README demo video / GIF (`reel.py frames --ss --t --crop`), README screenshots, site (`grab.mjs` + `webfx.mjs`) |
| **STARS** | the repo's GitHub stars, said or shown | THE STARS SCREEN, locked: always the same (below) | `starscard.mjs --owner --repo --stars` |
| **NUMBER** (other) | a price, %, "5x", a count | the number HUGE over the real page it comes from, or a dark/purple number card | `webfx.mjs … number`; drawn `stat` only when no page shows it |
| **THING** | a generic object: documents, folders, emails, a desk of paper | a real-looking close-up of that thing, dense, photographic | `gen.py image --kind photo/render` ($0.004-0.025, price with `--dry-run` first) → `gen.py motion` ($0) |
| **PERSON / STORY** | "imagine someone…", a new hire, a team, a customer | a real-looking photo of people doing it | `gen.py image --model nanobanana --kind photo` ($0.02) |
| **CLAIM / PUNCH** | "it's simple", "just ask", "you only pay for…", an opinion | her face, full screen (layout `F`): no picture is better than a weak one | layout `F` |

## Step 2: the rules every picture must pass
0. **Key moments land on the brand.** Every KEY (name or format) gets its OWN beat, starting at most 1.6 s before the word, and
   the beat says which brand it shows (`"brand": "<slug>"`); the first time, full-bleed (`"bleed": true`). Never a small logo inside
   another scene. *Gate: `b-roll = SOP` (rule 0).* Three framed exceptions (locked, `LOOK-LOCK.md`): the hook (beat 1, title over a
   split card), the stars card, and a navy no-camera screen `D` (the brand as the big 887-wide window card on navy, the reference's way; her pick
   2026-11-19 "Dark, like the reference"). A brand said in the hook = the product in motion WITH that brand's mark in frame (e.g. the tool's
   site hero recorded with its nav logo), never a logo card (t4: Vercel logo on frame 1, judges 0/3). *Gate: `her look = reel 1`.*
1. **Real, never a drawn UI.** No drawn chat bubbles, input boxes, folder rows or terminals as the picture: find the real screen,
   or use her face. A drawn UI needs a written reason (`"drawn_ok"`), at most 2 per reel. *Gate (rule 1).*
2. **Fill the area.** Full-bleed (edge to edge, top 860 px) for brands, photos, documents and app screens; a framed card only for
   a window that keeps its chrome. A drawn card's content fills ≥ 55 % of it. *Gates: `every screen = the reference SOP (code)`, `layout`.*
   LOCKED by the engine (`LOOK-LOCK.md`): a real picture on `A` is full-bleed 1080x860 (render pages with `webfx --layout full`),
   a picture on `B` is full screen 1080x1920, `B` is never a text card. *Gate: `her look = reel 1`.*
3. **Readable in 1 s on a phone.** Crop to the ONE part she says; type ≥ 24 px at final size. Pale tiny UI → crop tighter or start
   the clip where the content is on screen (never on an empty "How can I help?" frame).
4. **Dark / bright rhythm.** Never 3 pale picture beats in a row. Use dark mode (`grab.mjs --dark`), brand colours, photos.
   *Gate (rule 4, measured on the frames).*
5. **A new picture every 1.2-2.5 s, never under 1.0 s** (a face punch 0.8 s), and **HARD cuts**: never a fade to white between
   screens (her note: "flickering awkwardly"). *Gates: `picture change`, flicker (< 1 s), flash at a cut (a blank/faded frame).*
   The first frame is already the split screen (title + picture + caption + her card), like the reference: no face opener.
6. **ONE emphasis, never two** (her note: "only 1, not yellow and purple both"): a box/ring on the exact line, a zoom, OR the text
   typing. If the real page already highlights the line (a yellow citation, a selection), add NO ring: crop tight to it instead.
   Text in a picture is fine when it is RELEVANT (the lines she says) and READABLE (≥ 24 px tall on the phone frame); a whole small page is not.
7. **Her brand on her own screens.** Screens that are hers (stars, numbers, CTA) use her purple #631FF8, Inter + her Playfair
   italic, her 28 px corners. Third-party KEY moments keep THEIR brand colour (that is what makes them read in 1 s) but use her type.

## LOCKED SCREENS (same visual, same sound, every reel; never re-designed per reel)
| screen | visual | sound (approved pairs, `SFX-PAIRS.md`) |
|---|---|---|
| GitHub stars | `starscard.mjs`: her purple card, octocat + owner / repo, white star, the count rolling up like an odometer (30 fps; a digit too fast to read shows whole numbers and rolls only as it lands; her note 2026-11-20), "stars on GitHub" in Playfair italic, a bar filling to the exact count; in the purple-bordered picture card | `count` = "digital blips" (`count-blips.mp3`, her pick, exactly while the number rolls) then `stat` (pop as it lands): added by `reel.py` automatically for every `frames/stars-card` item. *Gate: stars any other way = FAIL.* |
| CTA | `cta2` tile 4b (Comment / “WORD” in a brand purple #631FF8 box, white letters (2026-11-20) / GitHub tile; the tool's logo tile only when `logo.py` says it reads) | built in |
| Sting | AI Guild sting 2.4 s | built in |

## Step 3: check, then stop (time vs quality)
- `bash engine/ship.sh jobs/<job>` = build + every gate + one sheet. Look at the ONE sheet: would each frame stop the scroll next to the reference's?
- **At most 3 fix rounds per phase** (`ship.sh` counts; `--new-phase` at storyboard → her notes → final). Rounds 4+ rarely improve
  anything: after round 3, ship what passes and tell her each gate that still fails and why.
- Write in the reel's report which picture each beat got and what it cost (minutes, $), so the next reel starts from what worked.

## What the gates cannot see yet (honest limits)
- The gate trusts the beat's `"brand"` tag; it does not yet read the picture to confirm the brand is really in it (next: OCR / logo match).
- "Stunning" itself is judged by the blind 3-judge panel on the FIRST screen only (cost rule: once per reel). A per-screen panel costs ~$1 per reel: her call.
- `logo.py` can return the wrong product of a family (asked for Adobe Acrobat, got Acrobat **Sign**): look at the brand card in the sheet.
