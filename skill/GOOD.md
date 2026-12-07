# What "good" is — measured on the reference 12 latest reels (2026-11-09 → 11-18)

Every number here was measured (ffmpeg scene detection, mlx-whisper word clocks, EBU R128 loudness, frame sheets), not guessed.
`reel.py qa <job>` checks the ones marked ✔ on every build. A reel that fails a ✔ gate is not shown to her.

## 1. Pace and sound
| KPI | the reference (12 reels) | Our gate |
|---|---|---|
| Length | 26–52 s, median 37 s | ✔ 20–62 s |
| First word | at 0.00 s in 12 of 12 | ✔ ≤ 0.25 s |
| Dead air | longest pause 0.22–0.48 s | ✔ ≤ 0.6 s (two passes cut every pause down to ~0.16 s) |
| Tail after last word | 0.13–0.40 s | ✔ ≤ 0.7 s |
| Speaking rate | 222–290 words/min | hers: 1.03× only (her rule); pauses removed instead |
| Loudness | −14.1 to −14.3 LUFS, every reel | ✔ −14.3 ± 1 LUFS |
| Music | one bed under the voice, ~15–18 dB below it, whole reel | bed 16 dB under her measured voice level |
| Closing line | "…just comment WORD (down below) and I'll send you the link directly." 12 of 12 | ✔ last beat = comment card |

## 2. Picture rhythm
| KPI | the reference | Our gate |
|---|---|---|
| New picture | every 2.2–4.2 s by scene detection (avg 3.4 s); in practice one new picture per phrase | ✔ avg ≤ 3.8 s, none > 5.5 s |
| A picture on every beat | 100 % (never a bare talking head) | ✔ |
| His face on screen | ~65 % of the reel; gone during the 2–3 "full card" stretches | ✔ 45–90 % |
| Layouts | 3: split (card top / head bottom), full card (no head), full-bleed picture with head over a dark fade | ✔ 3+ layouts, never 4 alike in a row |
| Hook frame | 2-line title (line 2 in a box) + first picture + his face, all inside 0.3 s | ✔ layout AT with a 2-line title |

## 3. Captions
- 1–3 words at a time (avg 1.6), white bold sans, each word pops in as it is spoken. ✔ ≤ 3 words, ≤ 19 characters
- ~12 % of words are accent words: brand/tool names, numbers, the benefit word; accent = a second colour or a handwritten font. ✔ 6–25 %
- One line, between the card and the head; never under the hook title's own words twice.

## 4. What stunning b-roll is (the part that matters most)
Seen across his reels and the two references she gave (the stack Mesarich, the reference Ottley):
1. **The picture is what the sentence says, at that word.** New noun = new picture.
2. **Real first, when it is clean:** the tool's own demo video / GIF, its hero section, its logo, the star button, a pricing number, a one-line install command. Shown inside a framed card, with ONE thing highlighted (yellow box) when a detail is named.
3. **Never a wall of text.** Documentation, README paragraphs, feature lists, tables = not b-roll. The check: *can you read it in one second on a phone, and is one thing clearly the subject?* If not → **draw it**.
4. **Drawn concept scenes** for everything the page cannot show cleanly: folder tree being searched, files flying into the tool, a chat (question → answer → source chip), a team chat, a terminal typing the install line, a big stat card (stars, price, count-up), logo tiles, a short checklist, the comment-word card.
5. **Motion with a cause:** type-on, count-up, rows landing one by one, a highlight box drawing, a slow push-in. A card pops in (0.24 s) with the white frame and the cursor; nothing moves for decoration.
6. **Big.** Text inside a card ≥ 34 px on the 1080 stage; the hero element fills the card; no half-empty card.
7. **Variety:** ≥ 3 kinds of picture per reel ✔, never the same scene type twice in a row unless it continues (`cont`).

## 5. Her look (decided by her on 2026-11-19, after seeing purple, cream and clean versions on her own reel)
**Clean, like the stack Mesarich; purple only as a small accent.** Her words: the all-purple stage was "too much", glows "not classy", dark full-screen moments "heavy on the eyes".
- Stage: white to very light grey, no pattern, no glow, never dark.
- Cards: white, 44 px corners, a hairline grey edge and a soft neutral shadow. They rise in (0.28 s); no selection frame, no cursor.
- Inside scenes: black text, black / grey interface blocks, neutral greys. Yellow only for a highlight (star, marker, bar).
- Her purple #6f00ff appears ONLY as: the accent word in captions, line 2 of the hook title, the search lens, the typed comment word, and one thin 4 px line around her footage card.
- Her: the real footage inside a rounded card at the bottom, her cut-out head popping over its top edge (Apple Vision). Her hair never reaches the caption line.
- Captions: Poppins Bold, black, 1-3 words, on their own layer above everything.
- Claude Code = the orange crab (`assets/logos/clawd-1024.png`), never the starburst. Logos come from her library first.
- Sounds: ONLY her approved pairs, one sound per action (typing while text types · pop when a stat lands · double-click when a highlight draws). Two files every time: `final.mp4` (music only) and `final-sfx.mp4`.
- Other themes kept in the engine (`paper`, `midnight`, `violet`) are NOT her look; use only if she asks.

## 6. The supreme test (how we know the skill works)
Take one of the reference's reels **whose picture the editor has not seen**: only his audio, his head, and the tool's link. Build the reel with this skill in one pass. A judge who did not build it scores both versions on the same rubric (§2–§4, 10 points each: rhythm, hook, b-roll relevance, b-roll beauty, legibility, motion, brand consistency). **Pass = ours ≥ 85 % of his total and no single line under 6.**
The goal is met after 3 passes in a row on 3 different reels + 1 pass on her own raw video with at most one round of her notes.
