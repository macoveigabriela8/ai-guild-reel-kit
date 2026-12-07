# beats.json and every picture type

```json
{
 "theme": "clean",
 "title": {"l1": "Talk To Your", "l2": "Company Docs"},          // hook title, shown during beat 1 only ("beats": 2 to hold it longer)
 "fix": {"29": "WeKnora,"},                                       // word index -> corrected word
 "em":  [4, 7, 15],                                               // word indexes shown as accent words
 "no_captions": [[119, 126]],                                     // optional: word ranges without captions
 "music": {"title": "digital"},                                   // or {"file": "...", "source_in": 10.6} or {"none": true}
 "beats": [ {"w": 0, "layout": "AT", "media": {...}}, ... ]       // "w" = index of the beat's first word
}
```
Per beat: `layout` `AT` (hook: title + card + her) · `A` (card + her) · `B` (big card, no her) · `C` (tall picture + her).
Optional: `"card": [x, y, w, h]` to size the card to its content · `"cont": true` when the same scene continues (no entrance) · `"head": false`.
Paths are relative to the job folder. Stage is 1080x1920.

## Look v2 stack screens (what reel 1 used; the engine locks the look, `LOOK-LOCK.md`)
```json
{"w": 18, "layout": "A", "media": {"type": "stack", "bleed": true, "brand": "weknora", "items": [
  {"k": "frames", "w": 18, "dir": "frames/demo-ask", "wd": 1080, "h": 860}]}}
```
- The FIRST item `frames`/`image` is pinned as the picture; `"bleed": true` = edge to edge 1080 x 860 (`"bleedH": 1920` on `B` = full screen).
  `"brand": "<slug>"` names the key moment it shows (rule 0). Hook (`AT`): picture `wd 880, h 350`, `"zoom": 1`. Stars card: `A`, `wd 880, h 575`.
- Items under it, each on its word `"w"`: `{"k":"text","t":"…","anim":"pop","size":64,"wd":900}` (last word = the serif accent; give `wd` or it
  scales off the screen) · `{"k":"sub","t":"…"}` · `{"k":"stat","value":90,"suffix":"%","label":"…","icon":"↓"}` (default icon is a STAR: only for
  GitHub stars) · `logo`, `pill`, `bar`, `row`. Stat fill vs width: `"zoom"` ≈ 1.7 with one `sub` under it.
- Renderer shapes: `webfx --layout full` 1080x860 · `brandcard` 1080x860 · `starscard` 1320x882 (shown 880x575) · `record.mjs --clip` any (crop to 1.256:1 for `A`).

| type | what it shows | fields |
|---|---|---|
| `frames` | real moving footage (demo video / GIF), made by `reel.py frames` | `dir`, `count`, `fps`, `speed` |
| `phone` | real phone footage inside a phone body, as tall as the layout | `dir`,`count`,`fps`,`speed` or `src`; `taps: [{x,y,at}]` (0-1), `pos` |
| `shot` | a clean piece of a real page, slow push-in, one highlight | `src`, `url`, `from:[x,y,w,h]`, `to:[...]` (image px from the capture .json), `hl:[{rect, at}]`, `chrome:false` |
| `image` | one clean picture (logo plate, product still) with a push-in | `src`, `z0`, `z1`, `pos`, `fit`, `bg` |
| `stat` | proof card: name, big number counting up, bar | `name`, `sub`, `value`, `from`, `format:"k"`, `prefix`, `suffix`, `label`, `logo`, `icon` |
| `logos` | logo tiles popping in | `logos:[{src, name}]`, `title`, `cols`, `stagger` |
| `list` | 2-5 rows landing one by one, the current one filled | `title`, `rows:[{text, icon, tag}]` (icon = 1 character, no emoji) |
| `folders` | a Finder window, tree opening, a lens searching | `title`, `rows:[{t, d, file:"pdf|doc|xls|ppt|txt", q:"?"}]`, `pre` (rows on frame 1), `lens` |
| `docs` | files flying into one box with a count-up | `title`, `name` or `logo`, `count`, `files:[...]`, `label` |
| `chat` | question typed (big input) → sent → answer writes → source chip | `app`, `ask`, `q`, `a`, `bold:[words]`, `source`, `kind`, `placeholder`, `p0`, `p1` |
| `message` | a team chat, messages arriving / typing | `channel`, `logo`, `dark`, `msgs:[{who, color, time, text, typing:false}]` |
| `terminal` | commands typing in a dark terminal | `title`, `size`, `lines:[{text, out:true}]` |
| `comment` | the CTA: the comment word typing into a comment box | `word`, `line`, `sub` |

`chat` phases on its 0-1 clock: typing 0-0.29 · sent 0.30 · thinking 0.34-0.42 · answer 0.42-0.72 · source chip 0.78+. Split one chat over
several beats with `p0`/`p1` (and `"cont": true` on the later ones when the layout is the same).

Sound cues come from the scene type alone (terminal/comment = typing, stat = pop, shot with `hl` = double-click); nothing to write.

Adding a scene: one `paintX(m, w, h, u, dur, tl)` in `engine/comp/comp.js` returning HTML for a `w x h` box as a pure function of `u`
(0-1 through the beat); register it in `PAINT`; first frame never empty; text ≥ 34 px; colours from `T` (`T.block` for dark blocks,
`T.accent` for the single accent).
