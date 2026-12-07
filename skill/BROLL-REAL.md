# BROLL-REAL: a tool's site or repo → b-roll that lands on exactly what she says

Written 2026-11-19 (session `web-broll-grab`). Proof: `research/web-test/sheet.jpg` (3 real pages × effects, all pass `qa_effects.py`).
Cost $0, zero tokens per beat. About 13 s per beat (grab 8–16 s, render 0.2 s, QA 0.3 s); pages grab in parallel (5 grabs = 16 s wall).

## The pipeline (3 commands, no screen recording)
```bash
node engine/grab.mjs <url> "<her words>" --out <job>/web --name b07     # 1 screenshot + box of her words + README demo (free)
#  → coordinator renders the effect into the look v2 frame (spec below; prototype research/web-test/fx.html)
uv run engine/qa_effects.py <job>/web/stills                            # Apple Vision OCR, exit 1 = look only at the failures
```
- `grab.mjs` opens the page at 1280×920 CSS px (2× = 2560×1840, the same aspect as the frame's 972×692 window). It removes cookie and consent walls, then finds the visible text block that best matches her words. Matching drops stop words and normalises numbers ("almost 38,000 stars" finds "37.8k stars"; a port "8080" does not match). It puts a DOM Range on the smallest window holding her words, stretched to whole tokens and to spoken stop words next to it ("Or speak 150.", never "@playwright/" cut in half). It scrolls that to 40 % of the viewport and takes ONE screenshot.
  JSON: `box` (tight, image px), `rects` (one per line, for the highlighter), `lines` (every text line, icon and button on screen, so the crop can avoid slicing them), `bg`, `number {spoken, page}`, `demo`, `needs_motion`, `secs`.
- **README demo first** when she says what the tool DOES: on GitHub the first README `<video>` / GIF / animated-image is downloaded at grab time (signed URLs expire in 5 min). WeKnora: 1920×1080, 165 s, 23 MB, +15 s. A README YouTube link goes to `workflows/yt_video.py`, never bare yt-dlp. `--no-demo` skips it.
- `--full` also writes the whole page (for a scroll beat). `--dark` uses the site's dark theme.

## When real web b-roll is used
She names a tool, site or repo, or a fact you can SEE on its page: stars, a price, a feature line, an install command, a button, a setting.
Real wins when the words are on the page and read in 1 s on a phone. If `grab.mjs` finds nothing (exit 1) or `recall` < 0.5 with no
number hit, the words are not on the page → a drawn card (it is data) or generated (it is an idea). Never ring the wrong thing.

## Cost per beat type (her question 2026-11-19: "some might be cheaper in code?")
Real screens and drawn cards are BOTH code templates, so both are $0 and cost almost no tokens at run time. The only things that cost:
generated pictures ($0.004–0.025 image, $0.06 motion, `BROLL-GEN.md`) and **Claude writing NEW custom code for one beat** (a bespoke scene:
thousands of tokens, plus reading `comp.js` ≈ 16k tokens). So never hand-write a one-off scene; always fill a template.
| number beat | pick | cost |
|---|---|---|
| the number is on the tool's page (stars, price on the pricing page, users) | real screen + number pill (`fx: number`) | $0 · 0 tokens · ~13 s grab |
| the number is NOT on any page (her price, "3 steps", time saved, %) | drawn card (`comp.js` `stat` template) | $0 · ~30 tokens of JSON · 0.2 s |
| never | generated image for a number (image models garble digits) | — |
Side by side: `research/web-test/number-options.jpg`.

## Which effect (the skill decides alone, from the grab JSON)
| her words / the match | effect | why |
|---|---|---|
| a number, and the page shows it (`number.page` set) | **number**: zoom + ring on the number, then a dark pill `#15131C`, number Inter 800 150 px white, label Inter 600 40 px (her words after the number) | the reference's "49.6k stars on GitHub" beat |
| a feature / claim, ≤ 1 line | **zoom + ring** (default): her words ≥ 46 px line height, ring 4 px `#631FF8`, r 16, 12 % purple fill | board2 tile 2 |
| ≥ 2 lines of body text (README, docs, article paragraph) | **FULL-BLEED + highlighter** (lavender `#D9C6FF` multiply behind each line, wipes left→right) | OpenWhispr README frames; a 2-line ring in the frame drops to 22 px text |
| a command, button, setting, field ("install it with npm", "click Deploy") | **spotlight**: ring + the rest dimmed `rgba(18,21,37,.42)` + 3 px blur | the eye goes to the one control |
| a big hero headline (line ≥ 100 image px) | ring at context zoom (≥ 1.5× fit), or spotlight | already big: a bigger zoom loses the page |

## FULL-SCREEN vs in the frame (studied: the reference `research/ref/an/Dfpcc9pvFM9`, OpenWhispr `eaRqe8mhixA`, the reference `Dfu0x1vNSV0`, the stack `DeUUFJQu8cw`)
- **In the dark rounded frame (default, look v2):** anything that is "a screen of a thing": product homepage, app UI, dashboard,
  the repo page's chrome (stars, header, About), the README demo video. the reference and OpenWhispr frame app screens; the stack floats them as cards.
- **Full-bleed (no frame, page fills x 0–1080, y 0–860, caption pill at 878, her card below as always):** text documents where the
  reading IS the picture: README body, docs paragraph, pricing table, changelog, article. OpenWhispr shows the README and pricing full width
  with a selection highlight; the stack goes full-screen only for a dark app window (his storyboard). Effect = highlighter, never a frame.
- **Never full 1080×1920 without her card** for web b-roll in look v2 (her card + head pop is on every screen, locked).
- **Screen recording only when the page only makes sense moving** (`needs_motion` true, or her words are about motion): a live
  demo typing or streaming, an animated hero, "hundreds of integrations" (scroll). Use `engine/record.mjs` then. Otherwise one still + the zoom move.
- **Logos** (tiles, CTA): her library first, always: `assets/logos/` in the repo (+ `variants/`,
  `simple-icons/`, `MARKS.json` aliases). Never a screenshot crop of a logo.

## Crop rules (the part that makes it look premium)
1. **Readable first.** Her line ≥ 46 stage px on zoom and full-bleed, ≥ 32 px with context. A match too wide for one ring may drop
   to 22 px; below that, switch to full-bleed highlighter.
2. **Never slice a word.** The crop search (scale × offset, about 10k positions, < 0.3 s) treats a line within 8 px of a window edge as
   sliced. Cost: a text line cut at the top or bottom 22, at the left or right 6, an icon or button 3. If a slice can't be avoided, that side
   fades into the page's own `bg` over 64 px (no hard chop). Icons and buttons count too: a half-cut bell icon read as "3 Notifications".
3. **Ring 24 px clear** of the window on every side (board2). Padding ≈ 0.45 / 0.28 of the line height, shrunk so it never touches the
   next text line. The ring hugs whole words.
4. Window never shows an empty edge (cover scale is the floor).

## Animation (one beat, the end state = the still)
0–0.35 s zoom from the fit view (centred on her words) to the target, ease-out cubic · 0.35–0.60 s ring scales 1.08→1 and fades in
(spotlight dim / blur and highlighter wipe on the same curve) · 0.60–0.80 s number pill scales 0.86→1. Sounds only from `SFX-PAIRS.md`.

## Wiring spec for the coordinator (`comp.js` / `reel.py`, not done here)
- beat media `{type: 'web', grab: 'web/b07.json', fx: 'zoom'|'ring'|'spotlight'|'number'|'highlight', layout: 'frame'|'full', label?}`.
- Port `research/web-test/fx.html` as is: `place(s)` (the crop search), `pads()`, the fade, ring, spotlight, highlighter and number blocks.
  `p` = (t − t0) / beat length clamped 0–1 drives the animation; `window.FXOUT` is the QA sidecar (ring, frame, fx).
- `reel.py`: for each beat that names a tool, run `grab.mjs` (all beats in parallel), pick the effect from the table above, render, run
  `qa_effects.py <stills dir>`. On a fail: words → drop to a drawn card; clipped → re-render one zoom step out; ring → re-render.
