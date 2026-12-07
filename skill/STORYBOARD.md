# Storyboard: her one feedback pass, per beat, right after the cut

Start: `python3 engine/storyboard.py` = her inbox: every reel with a `review.mp4` and no notes sent yet (or name reels, or `--all`).
A batch shows `‹ 3 / 10 › name ▾` on top (the name opens every reel with its status and the minutes left at her speed). Opens
http://localhost:8765/; `#weknora/7` opens that reel on beat 7. She plays the cut, cleaned voice (`voice.wav`) at 1×, 1.75× or 2×, and sees each beat's
picture in sync (stills from `review.mp4`): **Play** view (the big picture) or **All beats** view (every beat's picture + words, top to
bottom). She holds the mic on a beat and talks (local mlx-whisper, nothing leaves the Mac) or types, then clicks **Send**: that reel's
file is written and the next reel of the batch opens. Out comes one `jobs/<job>/notes.json` per reel:
`{"notes":[{"beat":3,"t0":5.1,"t1":6.23,"say":"…","text":"…"}],"approved":[1,2,4,…]}`. Drafts and voice clips: `jobs/<job>/storyboard/`.

## Contract: how the editor applies notes.json (read ONLY this file, not the page or the clips)
1. Read `jobs/<job>/notes.json`; change only the beats in `notes` (edit those beats' entries in `job.json`); never touch a beat in `approved`.
2. Each `text` is her own words about that beat (the beat number she says is already the `beat`); do what it asks, no more.
3. Rebuild: `engine/ship.sh jobs/<job>`; render.mjs's per-beat hash cache re-renders ONLY the beats whose entry changed (all others: "cached"), and writes a fresh `review.mp4`.
4. Move the file to `jobs/<job>/storyboard/notes.applied-<HHMM>.json` so a note is never applied twice.
5. Tell her which beats changed; she re-opens the storyboard (stills rebuild by themselves from the new `review.mp4`) only if she wants to check them.
