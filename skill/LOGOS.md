# Logos: how the engine gets the best mark of any tool

Her rule: «if the logo looks good and people recognize it in 1 second, yes, otherwise no»; «one logo has many versions, we always show the best one».
One tool does it, alone, at $0: `engine/logo.py`. The first screen's icon tiles (beside the accent pill) only appear when it says `ok: true`.

## Call it

```bash
python3 engine/logo.py get "Slack"
python3 engine/logo.py get "WeKnora" --repo Tencent/WeKnora
python3 engine/logo.py get "Raycast" --domain raycast.com --bg "#ffffff"
```

It prints ONE JSON line and exits 0 (ok) or 1 (nothing passes):

```json
{"ok": true, "file": "/abs/path/assets/logos/slack-1024.png", "kind": "glyph", "px": [1024, 1024], "reads_1s": true,
 "why": "library: glyph, aspect 1.0, fills 53%, colourful, 1024 px", "brand": "Slack", "slug": "slack", "source": "library", "others": [...], "secs": 0.1}
```

From Python (the engine): `sys.path.insert(0, 'engine'); import logo; r = logo.get("Slack", domain=None, repo=None, bg="#ffffff")`; same dict.

- `ok: true` → draw `file` in the white 96 px tile (it is cropped to its ink and centred on a transparent square; draw it at about 62 % of the tile, `object-fit: contain`).
- `ok: false` → **no icon tile**: the title pill stands alone. `file` then points at the brand's wordmark when one exists (kind `wordmark`), usable on a wide name card, never in a square tile.
- Pass `--repo owner/name` for a GitHub project and `--domain` when you know the vendor's site: both make the search faster and surer. `--bg` = the tile colour (default white).
- `--refresh` searches again a brand whose last search found nothing (otherwise that answer is instant, from MARKS.json).
- `--plain` returns the plain logo, never the mascot (below).

## Mascots count as logos (her scope addition, 2026-11-19)

the reference flanks his titles with a tool's mascot when it has one. A MARKS.json variant with `"kind": "mascot"` (plus a `mascot` field naming the character) **wins over the plain logo whenever it passes the rule**, and `get` then returns `"kind": "mascot"`. If both a bare character and the same character on its app plate pass, the bare one wins: the tile is already the box.

| tool | white tile | dark tile | `--plain` |
|---|---|---|---|
| Claude Code | Clawd, the pixel crab `clawd-1024.png` (never the Claude starburst) | the crab | the Simple Icons crab glyph in #D97757 |
| Grok | Grok Bot on its app plate `grok-bot-appicon-1024.png` (the white sphere alone vanishes on white) | the bare sphere `variants/grok-bot/character-sphere.png` | Grok's own App Store icon `grok-1024.png` |

To add a mascot: add a variant `{"file": ..., "kind": "mascot", "mascot": "<character>", "source": ...}` to the brand in MARKS.json. Online, a GitHub file whose name says `mascot` is fetched as kind `mascot`. Vendor sites and the App Store can't tell a mascot from a logo, so other mascots are curated by hand.

Other commands: `check <file>` judges one file with the same rule (no library, no network) · `sheet "<Tool>" ... --out x.png` = a contact sheet, each result on a white 96 px tile + a 2x zoom, verdict under it · `scan` = the rule over the whole library (QA, writes nothing, ~45 s).

## The rule (judge(), the same for every source)

| test | pass when | why |
|---|---|---|
| shape | ink aspect between 1/1.75 and 1.75 | a wide wordmark is a no-go in a square tile (WeKnora's 4.3 : 1 wordmark fails) |
| sharpness | vector, or the source is >= 512 px | never a 32 px favicon blown up (favicons under 64 px are skipped outright) |
| background | transparent, or ONE flat colour (white is removed; another colour is the icon's plate, rounded like a phone icon); store icons may have a gradient plate | a photo or screenshot crop is not a mark |
| stands out | on the tile, >= 12 % of the mark's box differs from the tile by Lab dE > 20, and the ink reads >= 3 : 1 **or** is colourful | colour counts as contrast, not only luminance (Slack, Claude orange) |
| small size | detail survives a 64 px render (blur index <= 30) | thin lines and tiny letters vanish at tile size |
| known | a library brand with `glyph_reads: false` passes a lone glyph only in its own colours | a flat black / white glyph of a brand people may not know needs its app icon |
| own mark | a GitHub org avatar counts only when the org IS the product; files in folders of other brands' icons (providers/, brands/, partners/, an icon set of 6+ images) are skipped | WeKnora's repo holds a green «WK» provider tile and Tencent's avatar: neither is WeKnora's logo |

Ranking among the passing versions: reads → no faint box → mascot (a bare character before the same one on its plate) → colourful → source (the App Store icon, then the vendor's site, then the rest; the library's main file first) → the Apple-style score (square, fills, sharp, legible64, both_tiles, from `logo_fetch.py`) → fill.

**Faint box fix**: an app icon whose own plate is almost the tile colour (dE < 12: Slack's, Notion's, Anthropic's off-white plates) draws a grey box inside the white tile. The tool then keeps only its glyph (the pixels that differ from the plate, inside the plate minus its rim) and saves it as `variants/<slug>/<file>-glyph.png`. That glyph counts as known: it is what people see on their phone.

## Sources, cheapest first

1. **Library**: `assets/logos/MARKS.json` (141 brands). Every variant of the brand plus its main file is judged; the best passing one is returned in 0.1–0.4 s with no network. 118/141 brands pass on a white tile today (`scan`).
2. **Online**: only when the library has nothing that passes. All of these run in parallel, all free, within ~20 s:
   - **Simple Icons** (CC0 SVG, pinned `simple-icons@16.36.0` on jsDelivr), coloured in the brand's own hex (plus a black version when that hex is too pale for white). Its data file is cached once at `assets/logos/simple-icons/simple-icons-16.36.0.json`.
   - **The vendor's site**: the svg favicon, apple-touch-icon, mask-icon, web-manifest icons and the usual paths. The domain is `--domain`, or it is learnt from the GitHub repo's homepage or from Simple Icons.
   - **The vendor's App Store icon**: iTunes search, matched by the seller's domain, or by the app name equal to the tool's name when no domain is known. 1024 px master.
   - **GitHub** (`--repo`): logo files in the repo tree (name says logo / favicon / app-icon or carries the product name), README images (same test, or the README's first picture), then the org avatar. Three API calls per repo; set `GITHUB_TOKEN` if you hit the 60 / hour anonymous limit.

## What it saves (so the next reel never searches again)

- Every fetched candidate goes to `assets/logos/variants/<slug>/<source>.png` (1024 px, ink-cropped, transparent), plus `.svg` when it came as a vector.
- The winner goes to `assets/logos/<slug>-1024.png`.
- The brand goes into `MARKS.json` in the library's format: `name, aliases, file, source, fetched, px, score, score_parts, domain, repo, variants[{file, svg, kind, colours, tone, aspect, score, score_parts, reads_1s, why, tier, src_px, vector, licence}]`, plus `search: {date, result: found | none passes, bg, why}`.
- A brand where nothing passed keeps its variants, its `wordmark` and the reason. The next call answers `ok: false` at once.
- Writes are merged into the current MARKS.json, and saved atomically.

Ported from `video-editor-YT-and-IG`: `workflows/logo_pick.py` (ink, describe, plate, rounding) and `logo_fetch.py` (site, manifest, App Store probes, Apple score). Self-contained: Python 3.9+, Pillow, numpy, `rsvg-convert` (Homebrew `librsvg`); all paths are relative to the project.
