#!/bin/bash
# ship.sh <job>  — ONE command, ~10 lines of output, ONE small picture to look at. Zero model tokens are spent inside it.
# build (only changed beats re-render) -> every gate -> one contact sheet (1 frame per second, small) at <job>/work/sheet.jpg
set -e; E="$(cd "$(dirname "$0")" && pwd)"; J="$1"
# ROUND LIMIT (her rule 2026-11-19): fixes stop improving after 2-3 rounds. 3 rounds per phase, then ship what passes and list what fails.
# A new phase (storyboard -> after her notes -> final) starts with: ship.sh <job> --new-phase
RF="$J/work/ship-rounds"; mkdir -p "$J/work"; [ "$2" = "--new-phase" ] && rm -f "$RF"; N=$(( $(cat "$RF" 2>/dev/null || echo 0) + 1 )); echo $N > "$RF"
# the paid blind 3-judge panel runs ONLY when asked: ship.sh <job> --judge (the build she gets). Every other build skips it.
case " $* " in *" --judge "*) unset REEL_NO_JUDGE ;; *) export REEL_NO_JUDGE=1 ;; esac
echo "fix round $N of 3 (this phase)"; [ $N -gt 3 ] && echo "ROUND LIMIT: rounds 4+ rarely improve the result. STOP fixing: ship what passes, tell her each gate that still fails and why."
BR=0; BO=$(python3 "$E/reel.py" build "$J" --final 2>&1) || BR=$?
echo "$BO" | awk '/^  warning:/{print} {last=$0} END{print last}'     # last line + any missing sound/music file
[ $BR = 0 ] || { echo "  FAIL  build stopped (exit $BR), its last lines:"; echo "$BO" | grep -v '^[[:space:]]*$' | tail -12 | sed 's/^/    /'; }
QO=$(python3 "$E/reel.py" qa "$J" 2>&1 || true); echo "$QO" | grep -E "FAIL|qa:|^  note:" || true
echo "$QO" | grep -q "^qa:" || { echo "  FAIL  qa CRASHED (no result line): last lines:"; echo "$QO" | tail -3; }     # a crash once looked like a pass (2026-11-19)
ffmpeg -hide_banner -loglevel error -y -i "$J/final.mp4" -vf "fps=1,scale=180:320,tile=10x5" -frames:v 1 -q:v 4 "$J/work/sheet.jpg"
echo "sheet: $J/work/sheet.jpg (read it ONCE; zoom only on a beat that looks wrong: ffmpeg -ss <t> -i final.mp4 -frames:v 1)"
