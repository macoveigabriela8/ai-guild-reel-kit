# LOOK LOCK: her look on every reel, never opt-out (her rule 2026-11-19)

Why: reel 2 (`jobs/t4-agent-browser`, a replica of the reference's reel) reached her storyboard with NONE of her design (no camera card,
no neon ring, 10 of 17 screens without a head, real screens framed small, the CTA without her card) while the screen gates passed.
Her words: "critical bug, how to make the skill consistent every reel". Reel 1 (`jobs/weknora-v3`, approved) got its look from hand
settings in its beats.json that no skill file taught. Those settings are now ENGINE DEFAULTS (`engine/look.py`).

## What the engine forces (theme v2), whatever beats.json says
| thing | locked as (reel 1) | you write |
|---|---|---|
| her camera card + the reference's purple border (one white light; was the neon ring) | on, on every screen with her head (every screen except `F`, `S`, navy `D`) | nothing (`"head_card": false` is ignored) |
| real picture on `A` / `C` | full-bleed, top 1080 x 860 | the frames at 1080x860: `webfx.mjs … --layout full`, `brandcard.mjs`, `reel.py frames --crop` to 1.256:1 |
| the stars card | framed 880 x 575 in layout `A` (the locked GitHub key moment) | `starscard.mjs` as is |
| a picture on `B` | becomes navy `D` (2026-11-19 "Dark, like the reference" + navy): the picture as an 887-wide card with the moving light on the navy stage, no camera | a photo (gen or real) or a page |
| the hook (beat 1, `AT`) | the product in motion in the the reference-split card, with the brand's mark in it | NEVER a logo card (`brandcard`) |
| the CTA (`cta2`) | layout `A`, her camera card under it; the comment word in a brand purple #631FF8 box, white letters (2026-11-20) | `{"type":"cta2",…}` |
| stage | dots | nothing |
`B` is ONLY a picture (shown as navy `D`). A claim / opinion = her face (`F`). A number = a stat card in `A`. There is no text-only `B` screen.

## The gate: `her look = reel 1 (camera card, ring, full-bleed, CTA)` (in `reel.py qa`, so in `ship.sh`)
Per screen, from the plan AND the pixels: camera card present; the neon ring around it (ring-purple share at the card's sides ≥ 8 %:
reel 1 = 14-33 %, t4 = 0 %); real pictures full-bleed; a real PAGE render at the shape it is shown (a cover-crop would cut its ring
and words); `B` = full-screen picture; CTA in `A`; beat 1 not a logo card. All problems: `<job>/qa-look.json`.
Proof (2026-11-19): reel 1 PASS 0 problems (full `ship.sh` rebuild: 24/24 gates, sheet pixel-identical to before the lock); t4 FAIL 14 problems. `python3 engine/look.py <job>` prints the lock notes + the gate alone.

## Replica tests (the reference's or anyone's footage)
Their camera crop carries THEIR card border and burned-in captions, so her card cannot be drawn over it. A replica sets
`"replica": true` (keeps `"head_card": false`), and the look gate FAILS by design: a replica is a b-roll benchmark, judged on the
pictures only, never shown to her as a reel. Proofs of the skill run on HER raw videos.
