# Sound effects: one approved sound per motion

The engine plays ONLY the pairs below (`SOUND` in `engine/reel.py`). A motion with no pair stays silent. A missing file = that motion is silent and the build prints one warning.
`setup.sh` downloads the free Mixkit files into `assets/sfx-approved/` (`config/sfx-approved.json`). The files marked "bring your own" are not shared (licences): add your own sound with that file name, or leave it silent.

| motion | file | folder | peak dBFS | when |
|---|---|---|---|---|
| `type` | `typing__modern-keyboard__1386.mp3` | assets/sfx-approved | -11 | class typing: ONLY a prompt, command or search box; stops with the last letter |
| `slide` | `subtle woosh.mp3` | your SFX pack (REEL_SFX_PACK) | -19 | a layout cut |
| `card` | `card-in__paper-slide__1530.mp3` | assets/sfx-approved | -16 | class card: a picture, card, window or panel slides in (peak 0.36 s in: starts 0.3 s early) |
| `point` | `list-pop__hard-pop__2364.mp3` | assets/sfx-approved | -17 | class pop: a list row pops in |
| `label` | `symbol-pop__soap-bubble-sound__2925.mp3` | assets/sfx-approved | -16 | class symbol: a pill, tag, badge, icon or logo tile pops in |
| `title` | `simple high pop.mp3` | your SFX pack (REEL_SFX_PACK) | -15 | a title or key word popping in |
| `answer` | `message-pop__message-pop-alert__2354.mp3` | assets/sfx-approved | -17 | class message: a chat message appears |
| `stat` | `stat-land__pop__2358.mp3` | assets/sfx-approved | -13 | class stat: a big number lands |
| `strike` | `highlighter__marker-squeak__2998.mp3` | assets/sfx-approved | -15 | class strike: a highlight / underline on a real screen |
| `count` | `count-blips.mp3` (bring your own) | assets/sfx-approved | -14 | the STARS count (her pick 2026-11-19, option 2 "digital blips", locked); cut at the count's end |
| `cash` | `coin-cash__clinking-coins__1993.mp3` | assets/sfx-approved | -14 |  |
| `glitch` | `glitch.mp3` (bring your own) | assets/sfx-approved | -20 |  |
| `intro` | `intro-riser.mp3` (bring your own) | assets/sfx-approved | -16.4 | her pick 2026-11-19 (riser 3, heard over her voice + the bed, then "5 % lower"): frame 0 of EVERY reel |

Rules: one motion = one sound; never louder than the voice; typing only while a prompt, command or search box types; a card arriving is silent; the word "free" gets the coins. `jobs/<job>/sfx-cues.json` lists what played and why.
