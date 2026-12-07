# AUTOPILOT: every decision for a reel, made alone, right the first time (read this FIRST, then BROLL-SOP.md; nothing else unless pointed)

Built from reel 1 (WeKnora v3, 2026-11-19: 7/10 after ~20 notes, 2.5 h, ~500k tokens). Each of her notes below is now a rule the skill
follows AND a gate that fails a bad build before she sees anything. Target for every next reel: storyboard right on the first look,
≤ 40 min, ≤ 60k tokens, < $1.

## 0. Budget and habits (the cheap path)
| step | time | tokens | how |
|---|---|---|---|
| account check, read AUTOPILOT + BROLL-SOP | 2 min | 15k | nothing else; no reports, no old jobs |
| intake (background) | 8-14 min | 1k | `python3 engine/reel.py intake jobs/<job> --raw <video> --v2` (run in background) |
| assets while intake runs | 8 min | 10k | grabs, demo frames, logos, brand cards, gen (priced) |
| `beats.json` in ONE write | 5 min | 10k | after `reel.py words` (indexes come from the cut, never guessed) |
| ship + fix (≤ 3 rounds) | 6 min | 10k | `bash engine/ship.sh jobs/<job> --new-phase`, then `ship.sh` ; ONE sheet per round |
| final for her | 3 min | 5k | `ship.sh jobs/<job> --judge` (the only paid judge run), then the storyboard |
- Look at ONE sheet per build (`work/sheet.jpg`), zoom a frame only where a gate points. Never whole videos.
- Her report of a problem: MEASURE where it is first (a 4-frame strip / a frame diff), then fix once.
- Max 3 fix rounds per phase (`ship.sh` counts). After round 3: ship what passes, list what fails and why.
- The paid blind panel runs only with `ship.sh --judge` (about $0.07). One fresh session per reel; no helper agents.
- When she must choose a sound: play the options on the Mac (`say "option one"; afplay …`), then ask.

## 1. Intake decisions
- Her cut lane decides the cut, unchanged. It may drop a line ON PURPOSE (editorial: judged a false start). Keep it; name the dropped
  line in your message to her so she can ask for it back.
- After intake: `jobs/<job>/voice.LOCAL-FALLBACK` exists = Auphonic did NOT run: say so plainly.
- `reel.py words`: fix every brand / tool name and any word ASR got wrong in `"fix"` (WeKnora was heard "Winora", "signs" as "says").
- The reel pass ignores "false starts" under 0.3 s (they ate a real word once). Check `work/tight.done`: every line once, no word lost.

## 2. Beat decisions (segmentation + layout)
- One beat per phrase. **Every brand or file format she names gets its OWN beat**, starting ≤ 1.6 s before the word.
- **Nothing on screen under 1.0 s** (a face punch ≥ 0.8 s); merge shorter ones into a neighbour. Average 1.5-2.6 s, none over 3.5 s.
- **Open on the split screen** (the reference): beat 1 = `AT` with the 2-line title (`"beats": 2`) and a real picture from frame 1. No face opener.
  The hook picture is the product in motion (a brand said in the hook = its product WITH the mark in frame), never a logo card
  (gate `her look = reel 1`, `skill/LOOK-LOCK.md`).
- Then the signature beat (`S`, ≥ 1.0 s, locked purple) on the "free" / key claim if there is one.
- Layouts: `A` split (default; a real picture on it is full-bleed 1080x860: **engine default**) · `B` = a photo beat that the engine turns
  into a navy `D` screen (below; `B` is never a text card) (plan 2-3+ picture beats so the navy share reaches 25 % and her face is on
  screen ≤ 75 %) · `F` her face for a CLAIM / punch line · `AT` only for the opening. Never 4 alike in a row.
- **Navy no-camera screens `D` (her picks 2026-11-19: "Dark, like the reference", then navy = the AI Guild sting's #111727)**: the real page as a
  window card (887 wide, top 250, max 1025 tall, 2 px purple border + glow, radius 16, the MOVING LIGHT running round it like every picture
  card; her note 2026-11-20 + Nate Herk's reel) on the navy stage, white caption 101 px under the card,
  no camera card. **Engine rule, automatic** (`reel.py` REF RHYTHM): every `B` photo → `D`; an `A` screen right after another light split → `D`,
  so two light splits never run back to back (hook `AT`, the stars card, the CTA and `cont` beats stay). the reference: no-camera screens in 12/12 reels,
  36-76 % of each, dark in 11/12 (`research/forensic-ref/16-ref-recipe-all-12.jpg`). Gate `dark screens = the reference rhythm (navy)`.
- Last beat = `cta2` on "comment WORD" (tool logo tile only if `logo.py` says it reads; else GitHub tile only); layout `A` with her camera
  card under it is the **engine default**. The WORD sits in her brand purple box #631FF8 (radius 10), white letters, the same purple as the
  title pill (her note 2026-11-20; `look.py` checks the pixels).
- Her camera card + its border (the reference style, below) on every screen with her head (every screen except `F`, `S` and the navy `D`): **engine default**; `"head_card": false` is ignored (replicas only, with `"replica": true`).

## 3. Picture decisions: `skill/BROLL-SOP.md` (classes → picture → tool). The pitfalls reel 1 hit:
- **Real clips** (README demo, `reel.py frames --ss --t --crop`): check the FIRST and LAST frame of the clip have the content on screen
  (WeKnora's clips opened on an empty "How can I help?" and ended after the citation card had gone). Crop until text is ≥ 24 px.
- **Text** is fine when relevant + readable: crop tight to the lines she says. If the page already highlights them, add NO ring.
- **Brand cards** (`engine/brandcard.mjs`): her dark stage (#15131C), the mark in its ORIGINAL colours (`--tile <brand colour>` for a
  white glyph). A full screen in the brand colour looked off-brand next to her screens (designer). Typing line = what she says she does there.
- **Logos**: `python3 engine/logo.py get "<Brand>" --domain <site>`, then LOOK at the brand card: it can return a sibling product
  (Adobe Acrobat gave Acrobat Sign). Simple Icons glyphs: `curl -L https://cdn.jsdelivr.net/npm/simple-icons@13.21.0/icons/<slug>.svg`
  (simpleicons.org is blocked here), recolour the path `fill="#ffffff"`, save under `assets/logos/variants/<brand>/`.
- **The tool's own name**: its title card / hero from its demo video or site, full-bleed (WeKnora's end card: logo on navy).
- **Stars**: `engine/starscard.mjs --owner --repo --stars` only (locked design + sound). Never a page crop or a drawn stat.
- **Generated** (`gen.py`, price with `--dry-run`): people (nano-banana $0.02) and generic things (Seedream $0.025), then
  `gen.py motion --kind push` ($0) → `reel.py frames … --t 4` (30 fps by default). Never for something real that exists.
- **Web pages**: `grab.mjs <url> "<words>" --dark` → `webfx.mjs <grab.json> zoom|number "<words>" <out> --layout full` (1080x860: the
  locked full-bleed shape; a 972x692 `frame` render on `A` fails `her look = reel 1`). Prefer the tool's docs site over its GitHub README.

## 4. Look decisions (locked, never redesigned per reel)
- Her screens (stars, numbers, signature, CTA) = her purple #631FF8 + Inter + Playfair italic. Third-party brands = their mark's colours on her dark stage.
- Captions plain words, no pill (the reference rule). Title line 2 in the purple pill; the title drops in from above.
- HARD cuts between screens (a fade to white flickered). Camera border = **the reference's style in her purple** (her pick 2026-11-19, replaced the
  neon ring): solid 14 px #631FF8 band, 2 px darker edge lines, lighter top edge, soft inner shadow, no haze; ONE white light 80x8 px
  travelling clockwise at 420 px/s (`engine/ring.py` v2, automatic). Gate `camera border = the reference style`.
- **The whole look is LOCKED in code** (`engine/look.py`, `skill/LOOK-LOCK.md`): the engine forces reel 1's settings and prints each one it
  changes; the gate `her look = reel 1` fails any screen without her camera card + ring, a framed real picture, a text `B`, a CTA without her card.
- ONE emphasis per picture (a ring, a zoom, a highlight or typing, never two).

- **the reference forensic (2026-11-19, `research/forensic-ref/`)**: captions Inter 700 80 px; ONE payoff word per ~2.5 s in her purple
  (`beats.json` `"em"`: brand names, numbers, "free", the payoff noun; never filler like "just", "ask"); a NAME (capital letter) in the
  bold Playfair italic, a number / plain word in the same sans (engine: comp.js caption). Every caption word lands LIGHT GREY and turns ink
  (white on navy) in 2-3 frames (the reference #7). Hook title: line 1 Inter 700, sized AS WIDE AS THE PILL (60-140 px, measured in the page fonts),
  its words land one by one 0.1 s apart from a light ghost; the purple pill (flat #631FF8, radius 10) wipes open from 0.13 s, its words
  landing one by one. Picture cards: 2 px purple border + soft purple glow (the reference #16).
- **Transitions (the reference, measured on 3 reels, `research/forensic-ref/REPORT.md` §5), engine defaults, nothing to set per reel:**
  layout change = HARD cut, the new picture fades in over 3 frames, no settle scale · SAME layout + NEW picture = GLITCH swap on the
  picture card only (3 frames: RGB split, slices, scanlines; `glitch.mp3` at -20; `reel.py` marks `"swap": "glitch"`) ·
  frame 0 of every reel = intro FLASH on her footage (7 frames over-exposed strobe, `reel.py` FLASH) · the hook picture is on at frame 0.
  Not built yet (only when the words call for it): grid zoom-out on "dozens / every", dissolve into dark, in-card scroll.

## 5. Sound decisions (approved pairs only, `skill/SFX-PAIRS.md`)
- **Intro = the riser, ONLY with a bouncy bed, once** (tested 2026-11-19: it did not fit a calm bed and should only play once): `intro-riser.mp3` from 1.4 s in, 1.6 s, 0.3 s fade, peak
  -16.4 dBFS on frame 0; a song opts in with `"intro": "riser3"`. Gate `intro sound at most once`.
- **Intro flash** on her footage at 35 % of the reference's measured strength (her notes: "like a ghost" → 50 %, then "30 % more discreet").
- **Head cut-out crisp, no shadow** (her note "the blurriness" on the hair edge; the reference has none): head shadow off, matte choked ~1 px with
  a steeper edge. Gate `head cut-out crisp (no haze)` (p90 darkening next to her hair <= 7; the old shadow measured 14.7).
- **"free" = the coins, ALWAYS** (her pick 2026-11-19, option 1 `coin-cash__clinking-coins__1993.mp3`), on the word, cut to the word's
  length (min 0.2 s, 0.08 s fade). Engine: `reel.py` SOUND `cash` + `J["free"]`; gate `free = the coins`.
- Renderers declare their sounds in `<frames dir>.sfx.json`: brand card typing → typing; stars → digital blips then pop; add
  `"sfx": [{"kind": "strike", "at": 0.15}]` on a beat that shows a highlight (marker squeak). Text that types ALWAYS has typing.
- Music: `python3 engine/music.py jobs/<job> --render jobs/<job>/work/bed.wav` → `"music": {"file": …, "source_in": 0}`; NAME the track in your message to her.

## 6. Gates (`ship.sh` = build + all of these; a FAIL never reaches her)
cut (false starts, silences, tail) · layout (overflow, caption line, title overlap) · every screen = the reference SOP (fill, caption) ·
b-roll = SOP: key moments on their brand + full-bleed, no drawn UI (max 2 with `"drawn_ok"`), no 3 pale beats in a row, stars only
via the stars card, typing has its sound, no half-empty screen (> 300 px blank), something appears in each screen's first 0.6 s,
text ≥ 24 px and not a wall, nothing < 1.0 s, no blank/faded frame at a cut · picture change (avg ≤ 2.6 s, ≤ 3.5 s) · face 45-90 % ·
sfx audible · free = the coins · intro sound at most once · glitch on same-layout swaps (frame 0 scrambled, clean from frame 4) · camera border = the reference style · head cut-out crisp · dark screens = the reference rhythm (navy: pixels on every D + a light-split negative test) · captions in sync at cuts (caption frame n = picture frame n; the old caption never shows on a new screen) · moving light on navy cards · caption words fade grey -> ink · title line 1 as wide as the pill · moving pictures at the reel's frame rate (30 fps, all of them) · stars count crisp (no half digits) · loudness · sting · CTA · her look = reel 1 (camera card, ring, full-bleed, CTA; `engine/look.py`) · first screen vs the reference (blind panel, only with `--judge`).
Known limit: the panel's "icons" line stays low when the tool has no mark that reads (WeKnora): report it, do not loop on it.

## 7. Hand-off to her (ONE short message)
The storyboard command (`python3 engine/storyboard.py <job>`, restart it after a rebuild), the music track, any line the cut lane
dropped, minutes / tokens / $ so far, and each gate that still fails with why. Her notes come back in `notes.json` (ONE pass):
change only the beats named, `ship.sh --new-phase`, then `--judge` for the final, `final-sfx.mp4`.

## 8. Every note from reel 1 → where it now lives
| her note | rule | enforced by |
|---|---|---|
| boring, b-roll not stunning | BROLL-SOP classes, real first | gate: drawn UI, key moments |
| Slack / WeKnora were key moments | rule 0 | gate: key moment on its brand, full-bleed |
| searchable PDFs = PDF icon + search | formats are key moments | gate (pdf, csv, excel) + brandcard `--search` |
| stars need a stunning design, always; on brand; that sound (option 2) | locked stars card | gate + sidecar sound |
| no bad sounds for this motion | play options, she picks, lock in SFX-PAIRS | SOUND table |
| chat typing always has its sound | sidecars | gate: typing sound |
| yellow highlight has its sound | `strike` on the beat | declared `sfx` |
| walls of text / ok if relevant + readable / only 1 emphasis | crop tight, no ring on a highlight | gate: text ≥ 24 px, ≤ 90 words |
| free screen unappealing | locked full-screen purple | code (signatureV2) |
| half-empty screens | full-bleed or face | gate: blank band |
| red screen off-brand / brands in original colours | mark in its colours on her stage | brandcard default |
| hook already on screen, no appearing | title entrance | gate: first 0.6 s moves |
| start like the reference | AT split screen from frame 1 | gate: hook = AT |
| changes too fast / flickers | ≥ 1.0 s, hard cuts | gates: < 1 s, flash at cut |
| qa passed but screens bad | gates read frames, not the plan | all frame gates above |
| fixes stop improving after 2-3 rounds | 3-round limit | `ship.sh` |
| the border (option 2), then "his is better" | the reference's band + white light | `engine/ring.py` v2, gate: camera border = the reference style |
| pill on captions? | no pill (the reference) | look v2 |
| "nothing is as good as the reference" (forensic) | every difference measured + ranked | `research/forensic-ref/REPORT.md` |
| "free" = always the money sound, as short as the word | coins on every "free" | gate: free = the coins |
| transitions: which and when | hard cut on layout change, glitch on same-layout swap, intro flash | gate: glitch on same-layout swaps |
| music 5 % louder | bed 15.6 dB under the voice | engine default (music.py, reel.py) |
| "Dark, like the reference" + "maybe navy so it bridges with the sting" | navy no-camera screens `D`, automatic rhythm | `reel.py` REF RHYTHM, `comp.js` dBox/navyStage, gate: dark screens = the reference rhythm (navy) |
| (found building D) captions ran one frame behind the pictures | both layers pinned to frame numbers in the mix (`setpts=N/(FPS*TB)`) | gate: captions in sync at cuts |
| "these screens have the moving border as well right?" (+ Nate Herk's reel) | the moving light on every navy D card, fading in with its picture | `comp.js` pbeam, gate: moving light on navy cards |
| "something is off on the eyes on this animation" (stars card) | 30 fps (was 15: every frame held twice); a digit moving too fast to read shows whole numbers, rolls only as it lands; no leading 0 | `starscard.mjs`, `<dir>.json` sets count + fps, gates: moving pictures at the reel's frame rate, stars count crisp |
| "Yes, 30 fps" (every moving picture, not only the stars) | `webfx.mjs`, `brandcard.mjs`, `reel.py frames` make 30 fps and write `<dir>.json`; anything slower (record.mjs, old jobs) goes through `reel.py smooth_frames` (motion in-betweens, a soft blend on a jump), cached in `<dir>@30` | gate: moving pictures at the reel's frame rate (plan + files on disk) |
| "knowledge to have same purple as cta?" | the comment word in her brand purple box, white letters | `comp.js` ctaV2, `look.py` gate |
| block 1 (the reference #7, #5, #16) | words fade grey → ink; title line 1 as wide as the pill; card border 2 px + glow | `comp.js`, gates: caption words fade grey -> ink, title line 1 as wide as the pill |
