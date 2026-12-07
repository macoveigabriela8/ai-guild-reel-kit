"""hercut.py <raw video> <reel job dir> [--speed 1.03]
THE CUT of a reel = her cut lane, PLUG AND PLAY, not one line of it changed (her rule 2026-11-19: "the cutting engine is very
important, use it plug and play"): video-editor's `kit/cut.py` (skool-fast.py --stop-after rehear + her pause rule). It picks the
last take, drops false starts and proves the cut by re-hearing every kept segment.
This file only: makes the lane's job folder (ROOT/projects/<job>-reelcut, raw name lowercase, build/kit link), runs the lane,
and turns its transcript/cuts.json (raw time) into <reel job>/cuts.json (time of work/raw103.mp4 = raw / speed).
A lane blocker stops the reel here (exit 1): fix at the source, never cut around it by hand."""
import json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths                                                   # CUT_LANE_ROOT: her video-editor checkout, else vendor/cutlane (engine/paths.py)
VE = paths.CUT_LANE
KIT = paths.KIT
a = sys.argv[1:]; raw, job = Path(a[0]).resolve(), Path(a[1]).resolve()
speed = float(a[a.index("--speed") + 1]) if "--speed" in a else 1.03
J = VE / "projects" / f"{job.name}-reelcut"
(J / "raw").mkdir(parents=True, exist_ok=True); (J / "build").mkdir(exist_ok=True)
if not (J / "build/kit").exists(): os.symlink(KIT, J / "build/kit")
# LEAD PAD (fresh-Mac test 2026-12-07): a take whose first word starts at 0.0 s made the lane's re-align window start at -0.08 s
# (two-transcripts.py pads islands by 0.08 s with no floor at 0) -> WhisperX aligned an EMPTY slice ("backtrack failed") -> every word
# lost -> PLAYBACK blocker. The lane gets a copy with 0.5 s of held first frame + silence in front; every lane time is shifted back below.
# The same 0.5 s goes at the END: a take that stops right on its last word had that word's release run past the clip (agentbrowser
# raw: «directly» lost its final t, re-hear blocker). A lane job made before this (a raw already there, no .lead-pad file) keeps pad 0.
PADF = J / "raw/.lead-pad"
old = [p for p in (J / "raw").iterdir() if p.suffix.lower() in (".mp4", ".mov", ".m4v")]
r = old[0] if old else J / "raw" / (raw.stem.lower() + ".mp4")     # the lane's raw glob is case-sensitive (.MOV is not seen): always .mp4
if not old:
    PAD = 0.5
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-vf", f"tpad=start_duration={PAD}:start_mode=clone:stop_duration={PAD}:stop_mode=clone",
                    "-af", f"adelay={int(PAD * 1000)}:all=1,apad=pad_dur={PAD}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "256k", str(r)], check=True)
    PADF.write_text(str(PAD))
pad = float(PADF.read_text()) if PADF.exists() else 0.0
cj = J / "transcript/cuts.json"
if not cj.exists() or "--again" in a:
    # no Auphonic key (a friend's Mac): the lane only CUTS here (--stop-after rehear, no voice step), so its «Auphonic credits first»
    # stop does not apply; reel.py cleans the voice later (Auphonic when keyed, else the local chain, flagged). Fresh-Mac test 2026-12-07.
    keyless = [] if paths.AUPHONIC_API_KEY else ["--allow-static"]
    rc = subprocess.run([sys.executable, "build/kit/cut.py", "--raw", f"raw/{r.name}", *keyless], cwd=J).returncode
    if rc:
        sys.exit(f"hercut: her cut lane stopped with a blocker (exit {rc}). Read {J}/review/cut-report.md and review/FAILURE.json; nothing was cut")
segs = json.loads(cj.read_text())["segments"]
rawlen = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(raw)], capture_output=True, text=True).stdout.strip() or 1e9)
out = [{"clip": "raw103.mp4", "start": round(max(0.0, s["start"] - pad) / speed, 3), "end": round(min(rawlen, s["end"] - pad) / speed, 3), "transcript": s.get("transcript", "")}
       for s in segs if s["end"] - pad > 0.05]
(job / "cuts.json").write_text(json.dumps({"segments": out, "by": "her cut lane (kit/cut.py), unchanged", "lane_job": str(J)}, indent=1))
print(f"hercut: {len(out)} segments, {sum(s['end'] - s['start'] for s in out):.1f} s at {speed}x  <- {cj}")
