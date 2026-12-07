#!/bin/bash
# AI Guild Reel Kit: one-line install on a Mac (Apple Silicon, macOS 14+). Paste this in Terminal:
#   curl -fsSL https://raw.githubusercontent.com/macoveigabriela8/ai-guild-reel-kit/main/install.sh | bash
# It downloads the kit into ~/ai-guild-reel-kit (no Git needed) and runs setup.sh, which asks a few yes/no questions.
set -e
if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
  echo "This kit is made for Mac only: Apple Silicon (M1 or newer) with macOS 14 or newer. Nothing was installed."; exit 1
fi
DIR="$HOME/ai-guild-reel-kit"; TMP="$(mktemp -d)"
echo "Downloading the AI Guild Reel Kit into $DIR ..."
curl -fsSL "https://github.com/macoveigabriela8/ai-guild-reel-kit/archive/refs/heads/main.zip" -o "$TMP/kit.zip"
unzip -q "$TMP/kit.zip" -d "$TMP"
mkdir -p "$DIR" && rsync -a "$TMP/ai-guild-reel-kit-main/" "$DIR/"      # your .env and jobs/ stay as they are on an update
cd "$DIR" && exec bash setup.sh < /dev/tty
