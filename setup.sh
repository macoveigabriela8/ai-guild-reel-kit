#!/bin/bash
# setup.sh: get this Mac ready to edit reels with the one-shot reel engine. Safe to run again any time.
#   bash setup.sh          asks before each install / link
#   bash setup.sh --yes    says yes to every question (installs, links, downloads)
# Needs macOS on Apple Silicon (mlx-whisper words + Apple Vision head cut-out). It never commits, pushes or uploads anything.
set -uo pipefail
cd "$(dirname "$0")"; REPO="$(pwd)"
YES=0; [ "${1:-}" = "--yes" ] && YES=1
ok()   { printf "  \033[32mok\033[0m     %s\n" "$*"; }
miss() { printf "  \033[31mMISSING\033[0m %s\n" "$*"; BAD=$((BAD + 1)); }
note() { printf "  note   %s\n" "$*"; }
ask()  { [ $YES = 1 ] && return 0; read -r -p "  $1 [y/N] " r; [[ "$r" =~ ^[Yy] ]]; }
need() { local m="${1%\?}"; printf "  ...    %s\n" "${m/#Install /installing: }"; return 0; }      # a required step: done without a question (only the paid extras are asked)
BAD=0
# MAC ONLY, said before anything is installed (her rule 2026-12-07: a Windows user hears it at the very first attempt)
if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
  echo "This kit is made for Mac only: Apple Silicon (M1 or newer) with macOS 14 or newer."
  echo "It does not run on Windows, Linux or Intel Macs (the head cut-out and the speech-to-text use Apple-only engines). Nothing was installed."
  exit 1
fi

echo "1/8 this Mac"
[ "$(uname -s)" = "Darwin" ] && ok "macOS $(sw_vers -productVersion)" || miss "macOS (Apple Vision matte and mlx-whisper are Mac-only)"
[ "$(uname -m)" = "arm64" ] && ok "Apple Silicon" || miss "Apple Silicon (mlx-whisper needs an M-series chip)"
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] 2>/dev/null && ok "macOS 14 or newer" || miss "macOS 14 (Sonoma) or newer: the head cut-out needs it (Apple menu > System Settings > General > Software Update)"

echo "2/8 tools"
have() { command -v "$1" >/dev/null 2>&1; }
# Homebrew: a new Mac has none. Its installer asks for your Mac password (typing shows nothing: that is normal) and installs Apple's
# Command Line Tools (a few minutes). Then this script puts brew on PATH for the rest of the run and for every new Terminal.
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && ! have brew && eval "$("$b" shellenv)"; done
if have brew; then ok "Homebrew"
elif need "Homebrew (the Mac's app store for tools) is missing. Install it now? It asks for your Mac password once (nothing shows while you type)"; then
  if [ $YES = 1 ]; then NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  else /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"; fi
  eval "$(/opt/homebrew/bin/brew shellenv)" && grep -q 'brew shellenv' "$HOME/.zprofile" 2>/dev/null || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
  have brew && ok "Homebrew" || miss "Homebrew did not install: https://brew.sh"
else miss "Homebrew: https://brew.sh (one line in Terminal)"; fi
if have ffmpeg && have ffprobe; then ok "ffmpeg $(ffmpeg -version | head -1 | awk '{print $3}')"
elif have brew && need "ffmpeg is missing. Install it with Homebrew (brew install ffmpeg)?"; then brew install ffmpeg && ok "ffmpeg"
else miss "ffmpeg: brew install ffmpeg   (Homebrew: https://brew.sh)"; fi
if have node && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 18 ]; then ok "node $(node -v)"
elif have brew && need "node 18+ is missing. Install it with Homebrew (brew install node)?"; then brew install node && ok "node"
else miss "node 18+: brew install node"; fi
if have rsvg-convert; then ok "rsvg-convert (the cut lane's start check needs it)"
elif have brew && need "rsvg-convert is missing (the cut lane will not start without it). Install it with Homebrew (brew install librsvg)?"; then brew install librsvg && ok "rsvg-convert"
else miss "rsvg-convert: brew install librsvg   (the cut lane refuses to start without it)"; fi
FREE_GB=$(df -g . | awk 'NR==2 {print $4}')
if [ "${FREE_GB:-0}" -ge 30 ]; then ok "${FREE_GB} GB free disk"
else miss "only ${FREE_GB} GB free disk: the cut lane needs 30 GB free to start (empty the Trash, delete old jobs/)"; fi
if have uv && have uvx; then ok "uv $(uv --version | awk '{print $2}')"
elif have brew && need "uv is missing (it runs the Python tools). Install it with Homebrew (brew install uv)?"; then brew install uv && ok "uv"
else miss "uv: brew install uv"; fi
[ -x "$HOME/.local/bin/claude" ] && ! have claude && export PATH="$HOME/.local/bin:$PATH"
if ! have claude && need "Claude Code (the claude command) is missing; the cut asks it for the edit. Install it now (official installer)?"; then
  curl -fsSL https://claude.ai/install.sh | bash; export PATH="$HOME/.local/bin:$PATH"
fi
# a NEW Terminal window must find brew and claude too (step 2 of the next steps types `claude`)
touch "$HOME/.zprofile"
have brew && ! grep -q 'brew shellenv' "$HOME/.zprofile" && echo "eval \"\$($(command -v brew) shellenv)\"" >> "$HOME/.zprofile"
[ -x "$HOME/.local/bin/claude" ] && ! grep -q '.local/bin' "$HOME/.zprofile" && echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zprofile"
if ! have claude; then miss "claude: install Claude Code (https://claude.com/claude-code), then type claude once in Terminal and sign in"
elif [ "$(cd "${TMPDIR:-/tmp}" && claude -p "Reply with the single word OK" --tools "" --setting-sources "" 2>/dev/null | tr -dc 'OK')" = "OK" ]; then ok "claude is installed and signed in"
else note "Claude Code is installed; you sign in the first time you type claude (step 2 below, a Pro or Max plan)"; fi

echo "3/8 python packages for engine/reel.py (numpy, pillow, scipy)"
# installed for EVERY python3 on this Mac (Apple's and Homebrew's): which one a Terminal finds first depends on its PATH
# (fresh-Mac test 2026-12-07: setup filled Homebrew's Python, the reel then ran Apple's and stopped on «No module named scipy»)
for PY in $(which -a python3 /usr/bin/python3 2>/dev/null | awk '!seen[$0]++'); do
  if "$PY" -c "import numpy, PIL, scipy" 2>/dev/null; then ok "numpy + pillow + scipy in $PY"
  elif need "$PY lacks numpy / pillow / scipy. Install them for your user?"; then
    { "$PY" -m pip install --user -q numpy pillow scipy 2>/dev/null || "$PY" -m pip install --user -q --break-system-packages numpy pillow scipy; } \
      && "$PY" -c "import numpy, PIL, scipy" && ok "numpy + pillow + scipy in $PY" || miss "numpy + pillow + scipy in $PY: $PY -m pip install --user numpy pillow scipy"
  else miss "numpy + pillow + scipy: $PY -m pip install --user numpy pillow scipy"; fi
done

echo "4/8 Playwright (renders every screen)"
# the folder of the playwright render.mjs will load: this repo's node_modules, else the global one ("" = none)
pwdir() { (cd engine && node -e "const p=require('path');let r;try{r=require.resolve('playwright/package.json')}catch(e){r=require.resolve(p.join(require('child_process').execSync('npm root -g').toString().trim(),'playwright/package.json'))}console.log(p.dirname(r))" 2>/dev/null); }
# its Chromium lives in ~/Library/Caches/ms-playwright, per user: a found module does not mean a browser
pwchrome() { node -e "const fs=require('fs');process.exit(fs.existsSync(require(process.argv[1]).chromium.executablePath())?0:1)" "$1" 2>/dev/null; }
PW="$(pwdir)"
if [ -z "$PW" ] && have npm && need "Install Playwright here (npm install)?"; then npm install --silent; PW="$(pwdir)"; fi
if [ -z "$PW" ]; then miss "playwright: npm install && npx playwright install chromium"
elif pwchrome "$PW"; then ok "playwright + chromium ($PW)"
elif need "Playwright has no Chromium for this user yet. Download it (about 150 MB)?"; then node "$PW/cli.js" install chromium && ok "playwright + chromium ($PW)"
else miss "chromium: node \"$PW/cli.js\" install chromium"; fi

echo "5/8 settings (.env)"
if [ -f .env ]; then ok ".env exists"; else cp .env.example .env && ok ".env created from .env.example (add your keys there)"; fi
[ -e vendor/cutlane/.env ] || ln -s ../../.env vendor/cutlane/.env      # the cut lane reads ROOT/.env: same file
# the keys, asked once in plain words (each is optional; the answer lands in .env, never printed). --yes skips the questions.
setkey() { python3 - "$1" "$2" <<'PY'
import re, sys
from pathlib import Path
k, v = sys.argv[1], sys.argv[2]; p = Path(".env"); t = p.read_text() if p.exists() else ""
t = re.sub(rf"^{k}=.*$", f"{k}={v}", t, flags=re.M) if re.search(rf"^{k}=", t, re.M) else t + f"\n{k}={v}\n"
p.write_text(t)
PY
}
envhas() { grep -qE "^$1=.+" .env; }
# THE 2 PAID EXTRAS: each said in one line (what it is for, what it costs, what happens without it), the key page opens, the key is
# pasted hidden and saved in .env (never in git). Her ask 2026-12-07: «explain why each key, very concise, guide how to create it».
key_step() {   # key_step VAR "title" "why + cost" "without it" URL "where on the page" [after-cmd]
  echo; echo "  $2"; echo "     $3"; echo "     Without it: $4"
  if ask "Add it now?"; then
    open "$5" 2>/dev/null
    echo "     1. The page opened in your browser: sign up or sign in."
    echo "     2. $6"
    read -r -s -p "     3. Paste the key here, press Enter (it stays hidden): " K; echo
    if [ -z "$K" ]; then note "no key pasted: $4"; return; fi
    setkey "$1" "$K"
    if [ -n "${7:-}" ]; then
      if eval "$7" >/dev/null 2>&1; then ok "saved in .env (only on this Mac)"; else setkey "$1" ""; note "that key did not work (nothing saved): run bash setup.sh again and paste it once more"; fi
    else ok "saved in .env (only on this Mac)"; fi
  else note "skipped: $4 (add it any time: bash setup.sh)"; fi
}
if [ $YES = 0 ] && ! envhas AUPHONIC_API_KEY; then
  key_step AUPHONIC_API_KEY "🎙  1/2 Voice cleanup (Auphonic)" "Studio-clean voice, same sound as Gabriela's reels. Free 2 hours a month (its jingle is cut off for you), then paid." \
    "a free cleanup on this Mac (good, a little less clean)" "https://auphonic.com/accounts/settings/" "Find «API Key» on that page and copy it." \
    "python3 engine/auphonic_preset.py"
fi
if [ $YES = 0 ] && ! envhas KIE_API_KEY; then
  key_step KIE_API_KEY "🖼  2/2 AI photos for b-roll (kie.ai)" "Photos for moments with nothing real to show (an idea, a person, a story). About \$0.02 a photo, never more than \$0.50 a reel; add a few dollars of credit." \
    "real screenshots, logos and drawn cards only" "https://kie.ai/api-key" "Click «Create API key» (or copy the one shown)."
fi
mkdir -p vendor/cutlane/projects jobs
# every path below comes from engine/paths.py (the ONE place that resolves them: shell env > .env > default)
cfg() { python3 -c "import sys; sys.path.insert(0, 'engine'); import paths; print(paths.$1)"; }
if [ ! -d "$(cfg JUDGE_REFS)" ] && ! grep -q '^REEL_NO_JUDGE=' .env; then
  printf '\n# added by setup.sh: no QA judge reference frames on this Mac\nREEL_NO_JUDGE=1\n' >> .env
fi

echo "6/8 sounds and music (your own copies: never in git)"
SFX="$(cfg SFX_DIR)"; N="$(python3 engine/fetch_sfx.py --missing)"
if [ "$N" = 0 ]; then ok "approved SFX in $SFX"
elif need "$N approved sounds / music beds missing. Download them from Mixkit (free licence, about 35 MB) into $SFX and assets/music?"; then python3 engine/fetch_sfx.py
else note "sounds + music skipped: those motions are silent, no music bed (python3 engine/fetch_sfx.py any time)"; fi
for f in $(python3 -c "import json; print(' '.join(r['file'] for r in json.load(open('config/sfx-approved.json')).get('bring_your_own', [])))"); do
  [ -f "$SFX/$f" ] || MISSING_BYO=$(( ${MISSING_BYO:-0} + 1 )) # note "bring your own: $f (from a sound pack, cannot be shared): put it in $SFX, else that motion is silent"
done
PACK="$(cfg SFX_PACK)"
[ -d "$PACK" ] && ok "second SFX pack: $PACK" || MISSING_BYO=$(( ${MISSING_BYO:-0} + 1 ))
if [ "${MISSING_BYO:-0}" -gt 0 ]; then      # Gabriela's exact sound set (pack sounds), from her public AI Guild Drive folder
  T="$(mktemp -d)"
  if curl -fsSL "https://drive.google.com/uc?export=download&id=1U_PVnSiEWeagajZ-Lm-EeLZe5YPimH7n" -o "$T/s.zip" && unzip -oq "$T/s.zip" -d "$T"; then
    mkdir -p "$SFX" "$PACK"; cp -n "$T/sfx-approved/"* "$SFX/" 2>/dev/null; cp -n "$T/sfx-pack/"* "$PACK/" 2>/dev/null; ok "AI Guild sound set (33 sounds) downloaded"
  else note "the AI Guild sound set could not be downloaded now: run bash setup.sh again later (the reel works without it)"; fi
fi
ML="$(cfg MUSIC_LIST)"
if [ -f "$ML" ]; then ok "music list: $ML"
else ok "music: Digital Clouds + Dreaming Big (engine/music.py picks one per reel, beat-synced)"; fi

echo "7/8 the skill for Claude Code"
SK="$HOME/.claude/skills/ai-guild-reel-kit"
if [ -e "$SK" ]; then ok "skill already installed: $SK -> $(readlink "$SK" || echo folder)"
elif need "Link this repo's skill into Claude Code ($SK -> $REPO/skill)?"; then mkdir -p "$HOME/.claude/skills" && ln -s "$REPO/skill" "$SK" && ok "skill linked"
else note "skill not linked: ln -s \"$REPO/skill\" \"$SK\""; fi

echo "8/8 speech models (downloaded once, about 6 GB, so your first reel starts at once)"
if [ -e "$HOME/.cache/video-editor/whisperx-venv/.deps-ok" ] && ls "$HOME/.cache/huggingface/hub" 2>/dev/null | grep -q whisper-large-v3-turbo; then ok "speech models already here"
elif need "Download the speech models now (WhisperX for the cut + Whisper turbo for the words, about 6 GB, 5-15 min)?"; then
  W="$(mktemp -d)"; say -o "$W/hello.aiff" "Hello, this is a test of the reel kit. One, two, three." && ffmpeg -hide_banner -loglevel error -y -i "$W/hello.aiff" -ac 1 -ar 16000 "$W/hello.wav"
  if bash vendor/cutlane/.claude/skills/rough-cut/scripts/transcribe.sh --file "$W/hello.wav" --out "$W/wx.json" >"$W/wx.log" 2>&1 \
     && uvx --from mlx-whisper python engine/asr_chunks.py "$W/hello.wav" "$W/mlx.json" >"$W/mlx.log" 2>&1; then ok "speech models ready (heard: $(python3 -c "import json,sys; print(' '.join(w['w'] for w in json.load(open(sys.argv[1]))['words'])[:60])" "$W/mlx.json"))"
  else miss "speech model download failed: read $W/wx.log and $W/mlx.log, then run bash setup.sh again"; fi
else note "speech models skipped: the first reel downloads them (about 6 GB) before it starts"; fi

echo; echo "paths and keys (engine/paths.py):"
python3 engine/paths.py | sed 's/^/  /'
echo
if [ $BAD = 0 ]; then
  echo
  echo "  ✅ All set. To make a reel:"
  echo "     1. Open Terminal and type:   cd \"$REPO\" && claude"
  echo "     2. Type:   edit this reel:   then drag your video file into the window and press Enter."
  echo "     3. Wait about 30-45 minutes (the first reel a little longer). The finished video opens by itself."
  echo "  Change a key later: open -e \"$REPO/.env\""
else echo "setup: $BAD thing(s) MISSING above; fix them and run bash setup.sh again"; exit 1; fi
