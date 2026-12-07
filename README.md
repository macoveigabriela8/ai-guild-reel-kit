# AI Guild Reel Kit

Give it a raw vertical video of you talking. Get back a finished Instagram reel: cut, cleaned voice, captions, pictures, music. One pass, no editing.

**Mac only:** Apple Silicon (M1 or newer) with macOS 14 or newer, 30 GB free, and a Claude Pro or Max plan. It does not run on Windows, Linux or Intel Macs.
On Windows? Rent a cloud Mac for a day (for example a Scaleway Mac mini M4, about €5 for 24 h) and run the kit there: the reel comes out the same.

## Start here (3 steps)

**1. Install (once, 20-40 minutes, mostly downloading).** Open **Terminal** (press ⌘ + Space, type `Terminal`, press Enter), paste this line, press Enter:

```bash
curl -fsSL https://raw.githubusercontent.com/macoveigabriela8/ai-guild-reel-kit/main/install.sh | bash
```

Answer each question with `y` or `n`. Your Mac password is asked once (nothing shows while you type: that is normal).
It asks two optional extras: **Auphonic** (studio voice, free 2 h a month) and **kie.ai** (paid AI pictures). Say `n` and the kit still works.

**2. Open the kit in Claude.** When you see ✅ All set, type:

```bash
cd ~/ai-guild-reel-kit && claude
```

Sign in to Claude if asked, and say **Yes** when it asks whether you trust this folder (that lets the kit run its own steps without asking you each time).

**3. Make a reel.** Type `edit this reel:` then drag your video file into the window and press Enter. Add a link to the tool you talk about if you have one.
**About 30-45 minutes per reel** (the first one a little longer). You can do other things meanwhile. The finished video opens by itself, with the caption next to it.
Want to see the plan before the final video? Say `show me the storyboard first`.

## Before you film (30 seconds)

- Vertical (9:16), you facing the camera, in English. End with "comment WORD" (the reel's last card shows that word).
- iPhone: Settings > Camera > Formats > turn **HDR Video** off (HDR colours come out wrong).
- Retakes are fine: the cut keeps your LAST take of each line and drops false starts and pauses.

---

# Details (you do not need these to make a reel)

## What you need

- A Mac with Apple Silicon (M1 or newer). The words (mlx-whisper) and the head cut-out (Apple Vision) only run there.
- [Claude Code](https://claude.com/claude-code), signed in. The skill runs in it, and the cut lane asks it for the editorial cut.
- Homebrew, `ffmpeg`, `librsvg` (`rsvg-convert`), `node` 18+, [`uv`](https://docs.astral.sh/uv/), `python3` with numpy + pillow + scipy. `setup.sh` checks each one and offers to install it.
- 30 GB free disk (the cut lane will not start with less) and about 6 GB for the first run's downloads (WhisperX + Whisper models).
- Optional keys in `.env`: Auphonic (voice cleanup; without it a local ffmpeg cleanup runs), kie.ai (generated b-roll).

## Install

```bash
git clone https://github.com/macoveigabriela8/ai-guild-reel-kit.git && cd ai-guild-reel-kit
```

```bash
bash setup.sh
```

`setup.sh` checks the tools, installs Playwright + Chromium, creates `.env` from `.env.example`, downloads the 8 approved sound effects
and the 9 licensed music beds from Mixkit (by id, hash-checked, about 35 MB), asks for your music folder, and links the skill into
`~/.claude/skills/ai-guild-reel-kit`. `python3 engine/paths.py` shows every outside path and key at any time.

### Bring your own

These cannot be shared in git or downloaded for you. Each one is optional: without it the reel still builds, and the build prints one warning.

| What | Where it goes | Without it |
|---|---|---|
| `count-blips.mp3` (the GitHub stars count sound, from a paid SFX pack) | `assets/sfx-approved/` | the stars count is silent |
| `clock-ticking.mp3` (a running clock, from a bundled editor library) | `assets/sfx-approved/` | not played by the engine today |
| the second SFX pack (`subtle woosh.mp3`, `simple high pop.mp3`, ...) | `assets/sfx-pack/` or `REEL_SFX_PACK` | layout-cut whooshes and title pops are silent |
| your own end sting (the AI Guild sting ships with the kit) | `REEL_STING` in `.env`, or delete `assets/brand/sting-9x16.mp4` for none | - |
| Auphonic key + your own preset id | `.env`: `AUPHONIC_API_KEY`, `AUPHONIC_PRESET` | a local ffmpeg voice cleanup runs (flagged) |
| kie.ai key | `.env`: `KIE_API_KEY` | no generated b-roll |
| 3 reference opening frames for the blind judge | `REEL_JUDGE_REFS` | the paid judge panel is off; every other gate runs |

The first reel takes longer: the cut lane builds its WhisperX environment (~3 GB) and mlx-whisper downloads its model once.

## Your first reel

The easy way: open Claude Code in this folder and say `edit this reel: ~/Movies/my-take.mov` (add a tool link or a reel to copy if you
have one). The skill runs every step below and shows you one review page.

By hand, the engine is five commands:

```bash
python3 engine/reel.py intake jobs/my-first-reel --raw ~/Movies/my-take.mov --v2
```

```bash
python3 engine/reel.py words jobs/my-first-reel
```

Then write `jobs/my-first-reel/beats.json`: which screen shows on which numbered words (`skill/SCENES.md`, `skill/SKILL.md`; this is the step Claude does for you).

```bash
bash engine/ship.sh jobs/my-first-reel
```

```bash
python3 engine/reel.py review jobs/my-first-reel
```

Open `jobs/my-first-reel/review.html`: the player, one row per beat, a note box per beat. `final.mp4` is the reel.

## What is in the repo, and what is not

| In git | Not in git (each person's own) |
|---|---|
| `engine/`, `skill/`, `config/` | `.env` (keys) |
| `vendor/cutlane/`: the cut lane (`vendor/cutlane/CHANGES.md`) | `jobs/`: raw videos and renders |
| `assets/fonts/`: OFL fonts with their licences | sound files: `assets/sfx-approved/` (setup downloads them), `assets/sfx-pack/` |
| `assets/music/library.json` + licences (logos are fetched on first use into `assets/logos/`) | music files (setup downloads the library's 9 tracks), and `config/music-approved.json` |
| | `research/`: other creators' reels and reference frames |

Every outside path can be moved in `.env` (`REEL_SFX_DIR`, `REEL_SFX_PACK`, `REEL_MUSIC_LIST`, `REEL_STING`, `REEL_JUDGE_REFS`).
Without reference frames the blind QA judge is off (`REEL_NO_JUDGE=1`); every other gate runs.

## Licences

Code: Gabriela (AI Guild), free to use for your own reels. Fonts: SIL Open Font License 1.1 (`assets/fonts/OFL-*.txt`).
Sound effects and music are downloaded from Mixkit under its free licence and never redistributed here. Logos are fetched from public sources on first use and stay their owners' trademarks.
