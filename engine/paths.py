#!/usr/bin/env python3
"""paths.py: every path and key that lives OUTSIDE this repo, in ONE place.

Each value comes from (first wins): the shell environment, then the repo's `.env` (copy `.env.example`), then a default.
The defaults are the repo's own folders (vendor/cutlane, assets/, config/).
Importing this module also loads `.env` into os.environ, so every child tool (hercut -> the cut lane, auphonic.py, gen.py)
sees the same keys.

  python3 engine/paths.py          the table: each setting, its value, found or MISSING (setup.sh runs this)
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME = Path.home()


def read_env(p):
    """KEY=value lines of a .env file ({} when it is missing)"""
    out = {}
    try:
        for line in Path(p).read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


for _k, _v in read_env(REPO / ".env").items():
    if _v:
        os.environ.setdefault(_k, _v)


def get(k, default=""):
    return os.environ.get(k) or default


def _path(k, default):
    v = get(k)
    return Path(v).expanduser() if v else Path(default)


# ---- the cut lane (the CUT of every reel; vendor/cutlane)
VENDOR_LANE = REPO / "vendor/cutlane"                        # the cut lane shipped with this kit
_lane = get("CUT_LANE_ROOT")
if _lane == "vendor":
    CUT_LANE = VENDOR_LANE
elif _lane:
    CUT_LANE = Path(_lane).expanduser()
else:
    CUT_LANE = VENDOR_LANE
KIT = CUT_LANE / ".claude/skills/explainer-video-gabriela/kit"                     # kit/cut.py + kit/pauses.py
AUPHONIC_PY = CUT_LANE / ".claude/skills/edit-vertical-short-real-broll/scripts/auphonic.py"
LANE_WORKFLOWS = CUT_LANE / "workflows"                                               # skool_common (claude_run) for the QA judge

# ---- brand, fonts, sounds, music
FONTS = REPO / "assets/fonts"                                                         # OFL fonts, vendored (licences next to them)
LOGOS = REPO / "assets/logos"
STING = _path("REEL_STING", REPO / "assets/brand/sting-9x16.mp4")             # end sting; missing = the reel simply ends without it
SFX_DIR = _path("REEL_SFX_DIR", REPO / "assets/sfx-approved")                        # approved SFX files (NOT in git: licences)
SFX_PACK = _path("REEL_SFX_PACK", REPO / "assets/sfx-pack")                          # the second SFX pack (NOT in git)
MUSIC_LIST = _path("REEL_MUSIC_LIST", REPO / "config/music-approved.json")
JUDGE_REFS = _path("REEL_JUDGE_REFS", REPO / "research/judge-refs")             # 3 reference opening frames for the QA judge (NOT in git)

# ---- keys
AUPHONIC_API_KEY = get("AUPHONIC_API_KEY")
AUPHONIC_PRESET = get("AUPHONIC_PRESET")                                             # your own Auphonic preset id; empty = auphonic.py picks one
KIE_API_KEY = get("KIE_API_KEY")                                                      # generated b-roll (gen.py also reads ~/kie.config.json)

# name, value, required?, what it is for
TABLE = [
    ("CUT_LANE_ROOT", CUT_LANE, True, "the cut lane (kit/cut.py) in vendor/cutlane"),
    ("KIT", KIT / "cut.py", True, "the lane's cut.py"),
    ("AUPHONIC_PY", AUPHONIC_PY, False, "Auphonic voice step (no key = local cleanup, flagged)"),
    ("FONTS", FONTS / "InterVariable.ttf", True, "OFL fonts"),
    ("REEL_STING", STING, False, "end sting (missing = no sting)"),
    ("REEL_SFX_DIR", SFX_DIR, False, "approved SFX files (missing = silent motions)"),
    ("REEL_SFX_PACK", SFX_PACK, False, "second SFX pack (missing = silent motions)"),
    ("REEL_MUSIC_LIST", MUSIC_LIST, False, "approved music list (missing = set beats.json music.file or music.none)"),
    ("REEL_JUDGE_REFS", JUDGE_REFS, False, "QA judge reference frames (missing = set REEL_NO_JUDGE=1)"),
]


def report():
    bad = 0
    for name, val, req, why in TABLE:
        ok = Path(val).exists()
        bad += (req and not ok)
        print(f"{'ok     ' if ok else ('MISSING' if req else 'absent ')} {name:16} {val}   ({why})")
    for name, val in (("AUPHONIC_API_KEY", AUPHONIC_API_KEY), ("AUPHONIC_PRESET", AUPHONIC_PRESET), ("KIE_API_KEY", KIE_API_KEY)):
        print(f"{'set    ' if val else 'absent '} {name:16} {'(hidden)' if val else '-'}")
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if report() else 0)
