---
name: ai-guild-reel-kit
description: AI Guild Reel Kit (Apple Silicon Macs only), a ONE-SHOT Instagram reel editor (split-screen look in purple, navy no-camera screens, fast pacing). Give it a raw vertical talking-head video, optionally with a tool link / GitHub repo / website, and it returns a finished reel in one pass - auto cut with no dead air, cleaned voice at 1.03x, your head popping out of a rounded footage card, real + drawn b-roll on every beat, word captions, music, an optional sound-effects version and the caption. Use whenever the user says "one shot reel", "edit this reel", "make a reel from this raw", drops a raw vertical video for a short, or asks to fix a beat of a reel made with this kit. Not for long-form or 16:9.
---

# AI Guild Reel Kit

**READ FIRST: `skill/AUTOPILOT.md` (every decision + budget) and `skill/BROLL-SOP.md` (every picture). They win over anything
older below. Read nothing else unless one of them points you to it. One fresh session per reel.**

**Who is who:** «she / her» in these files = the person making the reel (your user). Before you start, ask them only two things: the word they say in their "comment WORD" line (if any) and a link to the tool they talk about (optional; without one every picture is drawn or a logo). Then run the whole order below without stopping.

**The promise: she reviews zero or one time.** Everything below exists to keep that promise. Read `GOOD.md` (what good is, measured)
and `SCENES.md` (every picture type) before your first reel; this file is the run order.

Engine: `engine/reel.py` (`R` below) in THE REPO ROOT = the folder that holds this `skill/` folder (`~/.claude/skills/ai-guild-reel-kit` is a link to it). Jobs live in `jobs/<job>/` there. Run every command from the repo root. New Mac: `bash setup.sh` (README).

## THE RUN ORDER (the single run book; first run end to end: WeKnora v3, 2026-11-19, `skill/reports/weknora-v3.md`)
1. **Intake** (background, ~10-14 min): `python3 engine/reel.py intake jobs/<job> --raw <video> --v2` = her cut lane unchanged → reel pass →
   Auphonic preset "claude" → 1.03x → words → lift-subject head matte. Check: `voice.LOCAL-FALLBACK` must NOT exist (= Auphonic did not run: say so).
   While it runs, do step 2's grabs and generation (they do not need the cut).
2. **Picture plan per beat**: FIRST read `skill/BROLL-SOP.md` (her rule 2026-11-19: real, full-bleed, dark/bright rhythm; drawn only
   for numbers; classify each phrase NAME · DOES · OTHER-APP · THING · PERSON · NUMBER · CLAIM). The tools, cheapest real first:
   - **HER LOOK IS LOCKED** (`skill/LOOK-LOCK.md`, read it before planning): her camera card in the reference's purple border (one white light
     travelling) on every screen except `F`, `S` and the navy `D`; real pictures full-bleed 1080x860 on `A`; a `B` photo becomes a navy `D`
     screen automatically (the page as a card with the moving light, no camera); claims = her face `F`; the CTA in `A`, its word in a brand
     purple box; the hook = the product in motion (never a logo card). The engine forces it and the gate `her look = reel 1` fails anything else.
   - real web b-roll: `node engine/grab.mjs <url> "<her words>" --out jobs/<job>/web --name <n> [--dark]` → `node engine/webfx.mjs jobs/<job>/web/<n>.json zoom|ring|number|spotlight|highlight "<words>" jobs/<job>/frames/<n> --layout full`
     → `uv run engine/qa_effects.py jobs/<job>/frames/<n>.qa.png jobs/<job>/frames/<n>.qa.json "<words on the page>"` (exit 1 = drawn card instead).
     Beat item (layout `A`, full-bleed): `{"k":"frames","w":N,"dir":"frames/<n>","wd":1080,"h":860}` (count + fps come from the renderer's `<dir>.json`; every moving picture plays at 30 fps, the engine converts anything slower; rules `BROLL-REAL.md`).
     Prefer the tool's own docs site over its GitHub README (t4: both README grabs rang the wrong line; the docs site passed first time).
   - the tool's demo video only if it passes the one-second test (pale tiny UI = no: WeKnora's README demo failed it).
   - logos: `python3 engine/logo.py get <Tool> [--repo o/r]`; `ok:false` = no icon tile (rules `LOGOS.md`).
   - drawn card for numbers, lists, chats (`SCENES.md`).
   - generated ONLY for an idea with nothing real ("imagine…", a person, a feeling): `engine/gen.py image … --dry-run` first (price), then
     `gen.py image` → `gen.py motion … --kind push` ($0) → `reel.py frames jobs/<job> <mp4> <name> --t 4` (30 fps by default; rules `BROLL-GEN.md`).
   - write `beats.json` (sections 2-4b below), `bash engine/ship.sh jobs/<job>` (build + gates + one sheet). Type engine commands exactly as written here (`bash engine/ship.sh jobs/<job>`, `python3 engine/reel.py …`): no `VAR=` in front, no `| grep` or `cd … &&` around them, or the viewer gets a permission click each time (the kit allows only the plain forms).
3. **Storyboard (optional, only when the user asks to review before the final)**: `python3 engine/storyboard.py <job>` → notes per beat → `jobs/<job>/notes.json`.
   Otherwise go straight to step 4.
4. **Apply notes + final**: change only the beats named (`skill/STORYBOARD.md`), then music `python3 engine/music.py jobs/<job> --render jobs/<job>/work/bed.wav`
   → `"music": {"file": …, "source_in": 0}`; SFX pairs (`SFX-PAIRS.md`, built in), sting (built in), `ship.sh` → all gates →
   `final.mp4` (WITH the approved sound effects) + `final-nosfx.mp4`. The blind 3-judge "first screen vs the reference" gate runs ONCE, on this final build only.
Then hand it over: `open jobs/<job>/final.mp4` (the reel; `final.mp4` = the same with sound effects, the user picks) and write + open `jobs/<job>/caption.txt`.
Tell the user in one line where both are, and that AirDrop sends the video to their phone.
**Gates before she sees anything:** `ship.sh` must show every gate PASS, including `b-roll = SOP` (`reel.py broll_sop`: key moments on
their brand, full-bleed; no drawn UI without a reason, max 2; no 3 pale picture beats in a row), `every screen = the reference SOP (code)` and
`her look = reel 1` (`engine/look.py`; reel 1 passes it, t4 failed it 14 times). Gates that pass while a screen does not LOOK like reel 1 = say so before she sees it.
**Time vs quality (her rule 2026-11-19):** at most 3 fix rounds per phase (`ship.sh` counts them; `--new-phase` resets at storyboard →
notes → final). Rounds 4+ rarely improve anything: after round 3, ship what passes and tell her each gate that still fails and why.

## 0. Before anything
**Mac only:** if `uname -sm` is not `Darwin arm64`, stop at once and tell the user in one line: «This kit is made for Mac only (Apple Silicon, macOS 14+). It does not run on Windows, Linux or Intel Macs.» Do nothing else.
Run `bash setup.sh` once (README). Ask before publishing anything.

## 1. Intake + THE CUT (her rule 2026-11-19: her cut lane, plug and play, never changed, never hand-cut)
`python3 engine/reel.py intake jobs/<job> --raw <video>` does all of it, alone (about 6 min + her lane's ~8 min):
1. **The cut lane** (`engine/hercut.py` runs `vendor/cutlane`'s `kit/cut.py`). It picks the LAST take, drops false starts, sets the edges, and proves the cut by re-hearing every kept segment. A lane blocker stops the intake: fix it at the source (its `review/cut-report.md`), never cut around it.
2. **Reel pass after her cut, outside her code** (the "second pass" in `reel.py`): the cut is re-heard in 4-second pieces, each alone (`asr_chunks.py`, `REEL_PIECE=400`). WHY: two takes said with no pause between them are heard as ONE line by any transcriber that hears the whole file, her lane's two included (WeKnora: "Setting it up, it's simple" stayed in twice with 0 blockers). A line still said twice loses its first take; pauses over 0.24 s are closed to reel pace. The log is `work/tight.done`.
3. Then Auphonic preset "claude", the words of the cut, her head cut-out.
Check once, in the intake's last lines: cut length, and `work/tight.done` (what the reel pass removed). Tested from scratch on her WeKnora raw 2026-11-19: 88 s raw -> 36.6 s, every line once, no hand edits.
`--no-cut` = the video is already cut (a replica test). Never write a keep list by hand.

## 2. Read the script
```bash
python3 .../reel.py words jobs/<job>
```
Prints `index:word` per sentence. Every beat, accent and fix points at these indexes. Fix ASR misses with `"fix": {"29": "WeKnora,"}` (brand names, numbers, the comment word in CAPS).

## 3. Pictures: HOW to fetch each source (WHICH picture per phrase = `skill/BROLL-SOP.md`, it wins on any conflict)
Sources, in this order (all free):
1. **The tool's own demo video / GIF** (README, landing page): `node engine/capture.mjs <url> jobs/<job>/cap <name>` lists every `video`/`img` with its `src`; then `reel.py frames <job> <src> <name> --ss --t --crop w:h:x:y` turns the clean part into moving b-roll. Phone footage → crop to the phone screen and use `"type":"phone"`.
   - The demo is animated in the page itself (no video/GIF file)? `node engine/record.mjs <url> jobs/<job>/frames/<name> --clip x,y,w,h --n 60 [--click "tab"] [--scroll-to "heading"]` screenshots that region into frames.
   - `frames` fills its card by cover-crop: crop the footage to the card's shape (A ≈ 1.36:1, AT ≈ 1.67:1, C ≈ 1.15:1) or give the beat a `"card"` box of the footage's shape.
2. **A clean piece of the real page** (hero, logo, star button, price, one command): `"type":"shot"` with `from`/`to` rects from the capture's `.json`, ONE highlight box.
3. **Her logo library** `assets/logos/` in the repo (also its `variants/` and `simple-icons/` folders; a logo it lacks: the brand's own site, then `https://cdn.simpleicons.org/<name>`) (`MARKS.json`; Claude Code = `clawd-1024.png`, the crab, never the starburst).
4. **Draw it** with a scene from `SCENES.md` whenever the real thing fails the one-second test: folders, docs, chat, message, terminal, stat, list, logos, comment.

**The stunning check, per beat, before it goes in the plan:** *Can she read it in one second on a phone, and is one thing clearly the subject?* Documentation, README paragraphs, tables, dark tiny recordings → **no → draw it**. A card is never half empty and never blank on its first frame (use a shorter `"card"` box instead of a big empty one).
No link given (just a raw video)? Every beat is a drawn scene or a logo; that is fine and often cleaner.
Given a reel to copy? Download it with `yt-dlp <url>` (only reels you may study), study its beats, then rebuild them in THIS look. Credit rule applies.

## 4. Write `beats.json` (the only creative step; aim for 10 minutes)
One beat per phrase: a new picture every 2-4 s, never over 5.5 s. Schema and every scene's fields: `SCENES.md`. Rules that the gates enforce:
- Beat 1 = layout `AT` with a 2-line `title` (line 2 is the punch, shown in purple) and a picture that is full on frame 1.
- 3+ layouts, never 4 alike in a row. `B` (no head, big card) only for content that fills it: a phone, 6+ rows, the docs scene.
- 3+ kinds of picture. The same scene twice in a row only as a continuation (`"cont": true`, `p0`/`p1`).
- `em`: 6-25 % of words: the tool name, numbers, the benefit word, the comment word.
- A chat answer or typed line must FINISH inside its beat (`p1: 1`).
- Last beat = `{"type":"comment","word":"<WORD>"}` on her "comment WORD" line.
- `"theme"`: `clean` (default: white stage, black text, purple only as accent). `paper`, `midnight`, `violet` exist; do not use them unless she asks.

### What two judges marked us down for, three tests in a row (do not repeat)
- **The hook is the product in motion, never a logo.** Frame 1 shows the tool doing its thing (a real clip, a phone being tapped, the result).
- **A number she says is the picture, huge.** "90 % fewer tokens" = a giant 90 % (`stat` with `suffix`), landing on the word. Never a small counter of something else.
- **Show the thing she names.** "A live dashboard" = the dashboard, not the command that starts it. "Tools you already use" = those tools' logos.
- **Real product footage filling the frame beats any drawn card** when it is bright and readable; grey wireframe-like footage does not: crop tighter, pick a brighter moment, or draw it bold.
- **No sparse card.** Two icons in a tall card, a terminal that is 85 % empty, a card in the top third: shrink the `"card"` box to the content.


## 4b. The editing recipe (from only the high-impact, low-risk rules are built in)
**HISTORY, superseded by `AUTOPILOT.md` §2/§4 (2026-11-19 evening + 2026-11-20): dots stage, the reference split, plain captions with the
grey→ink word fade, navy `D` screens, the CTA word in a brand purple box. The grey pill captions and the lavender slab below are OLD; the engine
no longer draws them.**
- **Look v2 is the default look** (her pick 2026-11-19, board `research/look-v2/board2.jpg`): `"theme": "v2"` in `beats.json`, and intake with `--v2`
  (or `uv run engine/matte.py work/cut.mp4 <job> --v2`). What the engine then does alone: white stage; every stack screen sits in ONE white drawn card
  (x 40, 1000 wide, radius 28, shadow `0 12px 40px rgba(0,0,0,.10)`); `image`/`frames` items get the dark frame (#15131C, 14 px bezel, radius 28);
  her footage card is fixed 880x640 at x 100, y 1240 with her head breaking out of its top (Vision foreground-instance matte, de-fringed, soft
  shadow, 2 px purple edge at 60 % passing behind her head); captions are the grey pill (Inter 700 64 px, y 878) word by word, spoken word on purple;
  a `text` item with `"anim":"pop"` gets its last word as the screen's ONE Instrument Serif italic accent; the hook's line 2 and the CTA word sit on
  the lavender highlighter slab (#E4D8FF, -2°); the signature beat becomes a drawn card (grey line 1, line 2 huge serif italic purple); `cta2` = tile 4b
  (Comment / “WORD” on the slab / and I'll send you the link / logo tile + GitHub tile); her AI Guild sting (2.4 s) is appended to `final.mp4` and
  `final.mp4`. Section labels are not drawn in v2 (the card owns the top). Older themes (`clean`, `paper`) still build unchanged.
- **Open on the split screen (the reference; her rule 2026-11-19, replaces the old face opener)**: beat 1 = `AT` with the 2-line `title` (`"beats": 2`), a real picture under it from frame 1; NO `F` face opener.
- **One signature screen per reel**, right after the hook, ≥ 1.0 s, hard cut: `{"w":N,"layout":"S","media":{"type":"signature","l1":"This tool is","l2":"FREE","w2":<index>}}`. In v2 it is LOCKED: full-screen her purple, the word huge in Playfair italic. Add `"no_captions"` for its words.
- **Section headline**: not drawn in v2 (the picture owns the top).
- **stack-style scenes**: `"type":"stack"` with `items` (`text, sub, logo, row, pill, stat, bar, input, bubble, source, files, rows, code, image, frames`), each arriving on its word (`"w"`). Item width is `wd`, never `w`.
- **Closing screen = the stack**: last beat `{"w":N,"layout":"A","media":{"type":"cta2","word":"WORD","w2":<index of the word>,"logo":"cap/<dark logo on transparent>.png"}}` (logo card, serif COMMENT, the word in purple quotes).
- Stack screens scale up to fill their area on their own (`"zoom": 1` on the media turns it off for a wide picture).
- Built in, nothing to write: a new layout on each clause, the card settles 106 % → 100 % in 8 frames, a whoosh on every layout cut, a hit when the yellow word lands, one sound per item on its motion.
- Not copied on purpose: glitch swaps, cursor-drag gags, selection handles, sounds on captions.
- `reel.py qa` now has 20 gates (the 20th: footage on the first and last frame of every beat, no one-frame flash), including layout (overflow, clipping, collisions), real picture in the footage card, false starts, silences and sound density; with the sting (look v2) a 21st checks it is there, and length/tail are measured on the body before it. **All pass before she sees a frame.**


## Token budget (her ask 2026-11-19: as token-efficient as possible)
- **One FRESH session per reel**, reading only THE RUN ORDER + `BROLL-SOP.md` (reel 1 in one long session re-read ~500k tokens of history on every call).
- `REEL_NO_JUDGE=1` on EVERY build; the blind panel once, on the build she gets. Notes from her in ONE storyboard pass, not a live chat loop.
- Before fixing what she reports, MEASURE where it is (one strip of frames / a diff), then fix once: guessing costs rounds.
Everything heavy is code and costs zero tokens: the cut lane, Auphonic, the head cut-out, rendering, the 19 gates. Tokens go only to these, in this order of size:
1. **Writing `beats.json`** (the one creative step). Read `reel.py words` ONCE; write the whole plan in ONE file write. Target ≤ 15 k tokens.
2. **Looking at the result.** `bash engine/ship.sh jobs/<job>` = build + gates + ONE small sheet (1 frame per second). Read that one picture. Zoom (one frame) only on a beat that looks wrong. Never read sheets at 2+ fps "to be sure": the gates measure layout, sound and cut already.
3. **A fix round.** Change only the beats named; `ship.sh` re-renders only those (5-10 s each). One picture again.
- Never print whole files, ffmpeg logs or transcripts into the chat: pipe through `tail -1` / `grep FAIL`.
- No sub-agents for a normal reel. Reviewers are for changes to the ENGINE, never for a job.
- Do not re-read `GOOD.md` / `SCENES.md` / the recipes when section 4 + 4b answer the question.
Target for a whole reel: ≤ 60 k tokens to her first view, ≤ 15 k per fix round.

## 5. Build (about 90 s)
```bash
bash engine/ship.sh jobs/<job>     # (from the repo root) build (changed beats only) + all gates + ONE small sheet; fix every FAIL before she sees anything
```
Then **look at it yourself**: `ffmpeg -i final.mp4 -vf "fps=1,scale=270:480,tile=10x5" -frames:v 1 sheet.jpg` and read the sheet. Fix what you see (empty cards, small text, a wrong picture for the words, a caption on her hair). Beats are cached: changing one beat in `beats.json` re-renders only that beat (5-10 s) and re-muxes.

## 6. Her review: zero or one round
Send her `final.mp4` and `review.html` (the player with one numbered row per beat; she clicks a number to play that beat, types a note only where something is wrong, presses **Copy my notes**, pastes it back). "approved, no notes" = done.
On notes: change only those beats in `beats.json`, `reel.py build --final`, `reel.py qa`, look at the changed beats, send the new `final.mp4`. No second round of questions: decide and ship.

## 7. Sound (her rules, not negotiable)
- Animated pictures declare their own approved sounds in `<frames dir>.sfx.json` (brand card typing → typing; stars → digital blips + pop; a highlight → marker squeak). Text typing ALWAYS has the typing sound (gate).
- Voice: 1.03x, Auphonic "claude", mix at -14.3 LUFS.
- Music: one bed, 16 dB under her measured voice. ONLY 2 tracks (her rule 2026-12-07): Digital Clouds = tools, launches, news, how-tos; Dreaming Big = stories, wins, thank-yous. `engine/music.py` picks by the topic, starts in HER part of the song with a downbeat on the first cut and a phrase end on the last frame (`assets/music/library.json`); pick with `"music": {"title": "digital"}` or a file `"music": {"file": "...", "source_in": 12.0}`.
- `final.mp4` uses ONLY approved pairs, one sound per action: **typing** while text types (terminal, comment card) · **pop** when a stat lands · **double-click** when a highlight box draws. A card arriving is silent. Never add another sound; `sfx-cues.json` lists what played and why.

## 8. Caption (after the video is approved)
- Line 1 `Comment "WORD" to get <the thing, with "Free" if true>.` then the script as one short sentence per paragraph (tidied), then your own call to action, then 5 lowercase hashtags (tool, topic, 2 broad). Write it to `jobs/<job>/caption.txt`.
- Publishing is public and cannot be edited: show the caption and the target account to the user and wait for their yes.

## 9. Time budget (40 min hard cap; measured on her WeKnora reel)
intake 2-3 min (parallel: captures 1-3 min) · words + plan 8-12 min · build + QA + your own look 3-5 min · fixes 2-5 min → **about 15-25 min to her first view**. One round of notes: 3-6 min.

