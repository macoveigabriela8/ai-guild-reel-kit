# INTRO-SOP: the first screen, always as strong as the reference's

> **SCOPE (her rule 2026-11-19): ONE standard for EVERY screen.** Each screen of a reel must pass this SOP's rules and BOTH gates
> (code gate + blind 3-judge panel vs the reference) before she sees anything. A reel with one failing screen is not shown. The rules below were
> measured on openings; they apply to every split screen (her camera card + picture card), full-card screens are judged on the same 14
> criteria. Engine status 2026-11-19: both gates still run on the first screen only. Extending them to every screen is the E2E session's task.

Measured 2026-11-19 on 13 of the reference openings (`research/ref/reels/`, frame at 1.2 s) + 6 others (the reference, Cooper, Justyn, the reference).
10 of the reference's 13 openings use ONE system. The engine builds it alone (`theme: "v2"`); two gates fail any first screen that drifts.

## Why his openings work (and why our first one failed)
| | the reference (measured) | our first v2 screen (failed) |
|---|---|---|
| Face | 33–36 % of the frame width, face top at 67–69 % | same size, but the camera card started ABOVE her face: only the bun broke out |
| Camera card | top crosses at his eyes (70–75 %), so forehead + hair break out; ~80 % wide; bleeds off the bottom; thick (~8 px) accent border with a light that travels round it | 2 px border at 60 %, rounded bottom: a box, not a window |
| Column | title → picture → caption stacked TIGHT (gaps ≤ 40 px) between 14 % and 60 % | four separate bands with ~100 px dead white between them |
| Title | top at 14–17 %; line 1 bold sans in ink; line 2 a SATURATED accent pill with a heavy serif italic in white, flanked by the tool's icon or mascot | thin serif on a pale lavender slab: low contrast, no identity |
| Picture | the real product (13/13), one subject that fills its frame, thin accent border, ~80 % wide | a half-empty white card with tiny folder rows |
| Caption | 1–2 plain bold words, never boxed, built word by word | a heavy grey pill with a purple box: the loudest thing on screen |
| Stage | light texture: graph paper with ruler ticks (6/10) or a soft gradient (4/10); a brand colour only when the topic has one | flat white |
| Colour | ONE accent (his blue) on the pill, both borders, the highlight | purple scattered in five places, all pale |

## The rules (engine values, 1080x1920 stage)
1. **Title** at y 262: line 1 Inter 800 ≤ 92 px ink; line 2 Playfair Display italic 800 ≤ 108 px white in a #631FF8 pill. Icon tiles on both sides only when the logo passes the logo rule (below).
2. **Picture card** right under the title (title screen: x 100, y 506, 880x400; later split screens: x 100, y 300, 880x588). White, 3 px #631FF8 border, one quiet shadow, the same travelling light as the camera border. The subject fills ≥ 55 % of the card. A real screenshot is used only when cropped to ONE readable thing (type ≥ 24 px at card size, nothing cut mid-word); otherwise a drawn scene.
3. **Caption** at y 918, Inter 800 78 px, ink, builds word by word, never boxed, no second colour.
4. **Her camera card** x 100, y 1370, 880 wide, bleeding off the bottom; her face ~40 % of the width, face top ~65 %, so forehead + hair break out; NOW the reference's border (her pick 2026-11-19 evening, `AUTOPILOT.md` §4: solid 14 px purple band, one white light 80x8 px clockwise at 420 px/s, `engine/ring.py` v2). OLD, replaced: a NEON RING (her pick 2026-11-19, from her reference EgX-hNcYTfY; recipe `skill/reports/camera-border.md`, built by `engine/ring.py`): a 7 px #631FF8 line with ONE hot arc of the same purple at 1.6x intensity (158,31,255), swelling to 9 px, travelling CLOCKWISE one turn every 6.5 s (~450 px/s); inside the card a purple tint + screen glow over her footage edge; outside only a multiply tint (never a light-adding glow on the light stage: it reads "faded"); no dark backing. The ring and glow pass BEHIND her head and the glow dims next to it. Her highest point stays below the caption (matte `lim`).
5. **Stage**: dots (default, her pick) or graph paper (`"stage": "grid"`); never flat white on the first screen.
6. **Purple** only on: the title pill, the two borders, the search lens. Nothing glowing next to her face.

### The logo rule (her words: "if the logo looks good and people recognise it in 1 second, yes, otherwise no"; "one logo has many versions, we always show the best one")
The library `assets/logos/` (MARKS.json: variants, `glyph_reads`, scores) is checked first; mascots count (Claude Code = the Clawd crab). A wide wordmark, a mark under 128 px, a busy background or a mark too thin to read at 80 px = no tile (`reel.py` `logo_ok`, printed at build: "title logo: not used (...)"). On-the-fly fetching: `engine/logo.py` (logo-fetcher session).

## The gates (both run inside `bash engine/ship.sh <job>`)
1. **first screen = the reference SOP (code)**, free, every build: title top 220–340; title→picture gap ≤ 45 px; picture→caption gap ≤ 70 px; caption not boxed; the subject fills ≥ 55 % of its card; her forehead breaks out (card top ≥ 30 px below her face top, Vision); no empty band over 110 px in the column.
2. **first screen vs the reference (blind 3-judge panel)**, ~$0.05–0.09 per NEW first screen (cached by the frame's hash):
   three separate Sonnet calls (`claude -p`, an Apple HI designer brief, Read tool only). Each sees OUR first screen and ONE of the reference's
   openings (`research/judge-refs/`) side by side as LEFT/RIGHT, unlabelled, sides alternated; it does not know who made either.
   14 criteria scored 1–10: focal, hierarchy, spacing, contrast, appeal, broll_relevance, broll_appeal, icons, title, caption, camera,
   colour, clutter, polish. **PASS = all 3 judges give ours ≥ 90 % of the reference's total and no criterion averages under 6.**
   `python3 engine/reel.py judge <job> [--png <frame>] [--tag <name>]` runs it on any frame; results + fixes in `<job>/judge.json`.
3. **Calibration** (her rule: the criteria are valid only if 3/3 judges call the bad screen clearly worse): the old first screen of
   2026-11-19 scored 73 % · 83 % · 70 % of the reference, so it fails 3/3. Re-run it whenever the prompt, the criteria or the references change:
   `python3 engine/reel.py judge jobs/weknora --png jobs/weknora/work/old-first-screen.png --tag calibration-old`.
   References are the reference's STRONG openings; a weak one (dark blurred window, Df2VzsYPb0R) let the bad screen reach 92 % and was replaced.

## Result on WeKnora (2026-11-19)
Before: blind panel 73 % · 83 % · 70 % of the reference (fail). Now: 92 % · 127 % · 96 % (pass 3/3); ours ≥ the reference on focal, hierarchy, contrast,
title, caption, camera, colour, clutter; still behind on b-roll appeal (6.0 vs 7.3) and icons (7.0 vs 7.7). The code gate still flags the
opening picture at 54 % fill (folder rows in a wide card): the next fix is a richer subject that fills a wide card.
Picture: `jobs/weknora/work/v2frames/intro-before-now-ref.jpg`.
