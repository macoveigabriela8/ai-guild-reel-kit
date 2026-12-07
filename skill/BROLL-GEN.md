# BROLL-GEN: when and how the skill generates b-roll

From the bake-off on 2026-11-19: sheet `research/gen-test/sheet.jpg`, prices `research/gen-test/prices.md`, motion side by side
`research/gen-test/motion_compare.mp4`. Tool: `engine/gen.py` (kie.ai, style-locked prompt, cost log, cap per reel).

## 0. THE decision, every beat (if → then; first YES wins, stop there)
Read the beat's words (one phrase, 2–4 s) and ask, in this order:
| # | IF the beat… | THEN the picture is | cost | how |
|---|---|---|---|---|
| 1 | names a tool, site, app or repo | the real screen, cropped to what she names, + one zoom / ring / box | $0 | `BROLL-REAL.md` |
| 2 | says a number, price, list, steps, comparison or a set of tools | a drawn card (giant number, 3-row list, before/after, logos) | $0 | `SCENES.md` |
| 3 | is HER feeling or reaction ("I was so frustrated", "I couldn't believe it") | her real pose for that feeling, cut out on the white stage | $0 | section 2 |
| 4 | puts her or the viewer in a situation ("imagine you at 2 am…") | her real pose placed into a generated scene | $0.025 | `--kind me --model seedream4-edit --ref <pose>` |
| 5 | is a person, story or place that is not her ("companies spend weeks…") | a generated cinematic photo | $0.020 | `--kind photo --model nanobanana` |
| 6 | is an idea or metaphor ("all your knowledge in one brain") | a generated minimal 3D render on white | $0.025 | `--kind render --model seedream4` |
| 7 | is a generic object with no real one to show ("a tiny box runs it all") | a generated product shot on light grey | $0.025 | `--kind product --model seedream4` |
| 8 | none of these, or the beat is under 2 s | no new picture: keep her face or the previous picture | $0 | |
Then: every generated still moves with the free push-in (`gen.py motion`). Only beat 1 (hook) or the ONE hero beat, when the movement
itself is the point and the beat is 3 s or longer, gets a real video (Hailuo, $0.06). Max 1 per reel. Max 4 generated stills per reel.
Every generated picture uses the same locked style (section 6), so the skill never chooses a style: it only chooses the `--kind`.
In `beats.json` each beat records the row it took, e.g. `"src": "gen:render"` or `"src": "pose:frustrated"`, so a gate can check the
ladder was followed (no `gen` beat whose words name a tool, at most 4 `gen` and 1 video).

Worked example (an invented WeKnora reel):
| her words | row | picture | $ |
|---|---|---|---|
| "I used to lose hours digging through our docs" | 3 | pose `frustrated-hands-on-head`, cut out | 0 |
| "imagine every file your company has, in one AI brain" | 6 | glass brain render, documents flowing in, push-in | 0.025 |
| "it's called WeKnora" | 1 | the WeKnora app, zoom on the answer | 0 |
| "and it's free" | 2 | drawn "$0 free forever" card | 0 |
| "picture your new hire asking it on day one" | 5 | cinematic photo, new hire at a laptop, push-in (or Hailuo if this is the hero beat) | 0.02 (+0.06) |
| "it runs on one small box under your desk" | 7 | matte black mini computer, product shot, push-in | 0.025 |
| "comment KNOWLEDGE" | – | CTA 4b (locked) | 0 |
Total about $0.07 (about $0.13 with the one Hailuo clip), about 1 minute of generation.

## 1. Generate only when nothing real works and it is not data
Per beat, in this order (cheapest and most real first):
1. **Real**: the tool, site, repo or demo she names (`BROLL-REAL.md`).
2. **Her real poses** (free, section 2): when the beat is HER feeling or reaction.
3. **Drawn**: a number, price, list, steps, comparison or logos (`SCENES.md`).
4. **Generated**: only for a story, a feeling, "imagine…", a person or place, a metaphor, or a generic object with no real one to show.

Never generate a real tool's screen, a logo, a number, text, a real person other than her, or anything she names that exists (show the real thing).

## 2. Her real poses first ($0)
`~/Downloads/my-real-poses/purple/` (10 studio PNGs, 1696x2528, light grey background, purple top; a `yellow/` set also exists).
| she says / feels | pose |
|---|---|
| stuck, overwhelmed, "I hated this" | `frustrated-hands-on-head` |
| wow, "I couldn't believe it" | `shocked-hands-on-cheeks` |
| "nobody tells you", secret, hack | `secret-shhh` |
| doubt, "is it worth it?" | `skeptical-hand-on-chin` |
| "listen", "here's the thing" | `announcing-hand-to-mouth` |
| "this app", "on your phone" | `presenting-phone` (an app screen can go on the phone) |
| "it works", yes | `approving-thumbs-up` |
| "tip number one", "the best part" | `excited-pointing-up` |
| calm explaining | `calm-seated` |
| CTA, confident close | `confident-standing` |
- **As it is**: cut out with the engine matte (`research/look-v2/cutout.py` / `engine/matte.py`) and stand her on the white stage.
- **Her inside a scene** ("imagine you at 2 am buried in tickets"): `gen.py image --kind me --model seedream4-edit --ref <pose>`.
  Seedream 4 edit keeps her face, the pose and the purple top. nano-banana edit does NOT: it gave a different face and changed her top.

## 3. Image + motion by default; video only for the hook or one hero beat
- Every generated still gets the free camera move: `gen.py motion <still> <out.mp4> --kind push` (ease in-out, 8 %, 4 s), or
  `--kind drift` for wide compositions. $0, under 1 s, no jitter.
- Pay for a video model only when ALL of these are true: the beat is beat 1 (hook) or the reel's ONE hero beat, the motion IS the
  point (a person reacts, something flows or transforms), and the beat is at least 3 s long. **Max 1 per reel.**
  - Model: **Hailuo 02 512P** (`--model hailuo-512`, $0.06, about 3.5 min: start it first, while everything else renders).
  - Wan 2.2 turbo 720p ($0.40) only if she asks for it. Objects, renders and landscapes never get a paid video: a push-in reads the same.

## 4. Which model for which case
| case | `gen.py` model | $ / image | `--kind` |
|---|---|---|---|
| abstract idea, metaphor ("company knowledge into one AI brain") | `seedream4` | $0.025 | `render` |
| object / product hero | `seedream4` | $0.025 | `product` |
| a person or a drama scene (not her) | `nanobanana` (most cinematic people) | $0.020 | `photo` |
| HER in a scene | `seedream4-edit` + a pose from section 2 | $0.025 | `me` |
| drafts, storyboard previews, or more than 8 stills | `zimage` | $0.004 | any |
| a model fails twice | swap `seedream4` ↔ `nanobanana` | | |
Avoid Flux 2 Pro: 22–57 s, it painted a real Apple logo, and it failed 1 of 5 times.

## 5. Cost and time per reel
- A reel has 10–14 beats, of which 0–4 are generated. **Target ≤ $0.15 per reel** (4 stills × $0.025 + at most one Hailuo $0.06).
- **Hard cap $0.50 per reel**, enforced by `gen.py` from `<job>/gen/gen_log.jsonl` (`REEL_GEN_CAP_USD`). Raising it = ask her first.
- At most 1 regeneration per beat (her one feedback round). Stills take 8–10 s each (Seedream edit 42 s): run them all in parallel,
  so under 1 minute per reel.

## 6. Keep it premium (baked into `gen.build_prompt`)
- Always build prompts with `build_prompt(subject, kind, accent)`. The subject is one concrete scene with one subject and generous empty space.
- Exactly one small violet accent, named: "a blank violet sticky note", "a small violet sphere". **Never a hex code** (Seedream
  painted "63FF" on a sticky note; `build_prompt` refuses "#"). Never "glow" or "neon".
- "Unbranded, no text, no logos" is always in the suffix (Flux painted an Apple logo before it was added).
- Aspect: **4:3** for the dark rounded frame (the look v2 picture slot). **9:16** only for a full-screen hook beat.
- Renders and products sit in a white / light-grey world, matching the white stage. Photos may be night-cinematic but muted.
- One reel = one kind of look for all its generated beats. If the same character comes back, pass the first image as `--ref` for the next.
- **Check every image before use**: letters, a logo, extra fingers or faces, purple over about 5 % of the picture, a glow? Regenerate
  once with the fix added to the subject; if it fails again, draw the beat instead.

## 7. Engine hookup
`gen.py image --job jobs/<job> --name b07 ...` → `jobs/<job>/gen/b07.png` → `gen.py motion jobs/<job>/gen/b07.png jobs/<job>/gen/b07.mp4`
→ `reel.py frames jobs/<job> jobs/<job>/gen/b07.mp4 b07 --fps 30 --t 4` → beat `{"type":"frames", ...}` in the dark frame.
Spend so far: `gen.py spent --job jobs/<job>`. Add `--dry-run` to see the request and price without spending anything.
Key: `KIE_API_KEY` or `~/kie.config.json` (the same key the kie plugin uses).
