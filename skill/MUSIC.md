# MUSIC: the reel's song, picked and fitted by the skill alone

**ONLY 2 tracks (her rule 2026-12-07): Digital Clouds (tools, launches, news, how-tos) and Dreaming Big (stories, wins, thank-yous).** Each starts in her approved part of the song (`her_in` in library.json, at most 1 s before / 8 s after it), still beat-synced (downbeat on the first cut, phrase end on the last frame) and measured 15.6 dB under her voice. The other 7 Mixkit tracks in the table below are OUT of the library: never pick them.

`python3 engine/music.py <job>`: picks the song, fits it to the beat, prints the `job.json` `"music"` value. No reel.py change is needed:
`music_plan()` already takes `{"file", "source_in", "under_voice_db"}`. `--render <wav>` writes a bed that fits exactly (see FIT).

## Do her references bake the song in, or add it in Instagram's Edits app?
**They bake it in.** Instagram's own sound label on all 11 reels checked (6 Cooper Simson, 5 the reference creator) says *"Original audio"* by the
creator (`uses_original_audio: true`). A song added from Instagram's library shows its title and artist there instead. So both
creators mix the song into the video file in their editor, then post that file.
For her this means: one file goes to YouTube + Instagram + TikTok, so **the song inside it must be licensed for all three**.
Instagram's in-app music is licensed only inside Instagram and cannot be baked into a file for YouTube or TikTok.

## Reference songs: licence verdict (source pages read 2026-11-19)
| reel(s) | song | how it was identified | licence | may she bake it in (YT + IG + TikTok)? |
|---|---|---|---|---|
| Cooper Simson `Df1JrhZsYes`, `Df3dd1rhUWo`, `DfyRIVTBj5P`, `Df3Oo0wBAi3`, `Dfu0x1vNSV0` | **"Every Living Breathing Moment"** by Clavier (written by Grant Steller) | Shazam on the separated music (demucs), 1-4 hits each | commercial release, Clavier Records, 2026 ([Apple Music](https://music.apple.com/us/song/every-living-breathing-moment/1870246663), [Spotify](https://open.spotify.com/track/3njV287B6EcqoNrBsNSID6)) | **No.** No free or creator licence is offered. |
| Cooper `Df6L2kHPRmX` | same Clavier piano song (very likely) | chord-pattern match against an identified reel 0.96 (a known same-song pair scores 0.93) | as above | **No** |
| Cooper `Df6L2kHPRmX` at ~30 s, `Df3dd1rhUWo` at ~16 s | one stray Shazam hit each: "Elise (Alle Farben Remix)" by Drauf & Dran, "I'm Lady X Bam Bam" by Nanda Lia | 1 hit in 3 windows: maybe a short second clip, maybe a false match | commercial releases | **No** |
| YouTube short `_06v0i3uNbU` | **unknown** | Shazam: no match on the full mix, timed out on the separated music; dark, low, 123 bpm | unknown | **No** (unknown licence counts as no) |
| her approved list: "Blade Runner 2049" by Synthwave Goose | | file name | commercial single, exclusive licence to Amuseio AB ([Shazam](https://www.shazam.com/track/420248694/blade-runner-2049)) | **No.** No free licence. The picker never chooses it (open issue: it is still in `music-approved.json`) |
| her approved list: "Digital Clouds", "Dreaming Big" | | Mixkit #175 / #31 | Mixkit Stock Music Free License | **Yes** (both are in the library below) |

## The library: `assets/music/` (9 tracks, all Mixkit Stock Music Free License)
Free, no account, no attribution, no subscription. Mixkit's own FAQ allows YouTube and social media platforms; CDs, DVDs, games
and broadcast are not allowed. Each track's folder holds `LICENSE.txt` (licence quote, download URL, md5 for a Content ID dispute)
and `source.json`. The index with energy and kinds is `assets/music/library.json`; BPMs measured with librosa.
| track | artist | BPM | energy | mood | best for (in order) | why it is here |
|---|---|---|---|---|---|---|
| Digital Clouds | Alejandro Magaña | 129 | 0.85 | bright, driving | launch, news | her approved intro song |
| House 02 | Lily J | 123 | 0.75 | driving house, urgent | news, drama, launch | "this just dropped" pace |
| Brainiac | Alejandro Magaña | 118 | 0.70 | bright, playful electronica | tutorial, launch | tech explainer |
| Deep Techno Ambience | Alejandro Magaña | 123 | 0.65 | dark, tense pulse | drama, news | closest free match to the YouTube short |
| Dreaming Big | Mixkit #31 | 136 | 0.60 | uplifting | happy | her approved testimonial song |
| Pop 08 | Grigoriy Nuzhny | 118 | 0.45 | light chill pop | tutorial, happy, launch | calm tutorials (same tempo and brightness as Cooper's beds) |
| Staring at the Night Sky | Alejandro Magaña | 118 | 0.35 | emotional cinematic piano | story, drama | Cooper's piano-story feel |
| Rebecca on the Shore | Eugenio Mininni | 118 | 0.25 | soft, sparse piano | story, happy | closest free match to Cooper's Clavier piano |

## The auto rule (engine/music.py)
1. **KIND**: `job.json` `"kind"` if set; otherwise keywords in her words decide: drama (lawsuit, leaked, banned…), news (today,
   announced, billion…), launch (free, tool, open source, called…), tutorial (step, click, prompt…), story (I was, years ago…),
   happy (thank, students, results…). No hit = tutorial.
2. **ENERGY**: her speaking rate, 2.0 words/s → 0, 3.6 words/s → 1.
3. **PICK**: only tracks marked `ok-all`. Each track scores its energy gap to her energy + 0.15 per place down its "best for" list;
   the lowest score wins. A small per-reel jitter (≤ 0.08) breaks near-ties, so back-to-back reels do not all get the same song.
4. **FIT**: the song starts so that a **downbeat lands on the first cut** (`beats[1].t0`), on a loud bar (never a quiet intro).
   The **reel's end lands on a phrase ending** (a 4-bar group, found where the song changes most). The picker takes the start that
   needs the smallest tempo nudge (at most ±4 %):
   - without `--render`, reel.py plays the song as-is: the downbeat is exact and the end is within half a bar (`end_error_s`);
   - with `--render`, the bed is cut and nudged, so both line up exactly (WeKnora test: first cut +1 ms, end −14 ms).
   Beat grids are measured once per track and cached in `grid.json`.
5. **LEVEL**: unchanged, 16 dB under her measured voice (reel.py measures both). The engine's 0.3 s fade in and 0.5 s fade out stay.

## Adding a song later
A song goes into `library.json` only with its licence page read and `LICENSE.txt` written. `licence: "ok-all"` = free on YouTube +
Instagram + TikTok for business. Anything else (bought-licence, unknown, Instagram-only) is never auto-picked.
