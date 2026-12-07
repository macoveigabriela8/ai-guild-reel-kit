#!/usr/bin/env python3
"""fetch_sfx.py: the approved SFX files and the licensed music beds, downloaded from Mixkit by id and checked by hash.
Sound and music files are never in git (Mixkit licence: use in your videos, no redistribution), so each Mac fetches its own, byte-identical.
  SFX:   config/sfx-approved.json  -> REEL_SFX_DIR (default assets/sfx-approved)
  music: assets/music/library.json -> assets/music/<folder>/<file>.mp3 (engine/music.py picks from it)
  python3 engine/fetch_sfx.py            download what is missing
  python3 engine/fetch_sfx.py --missing  print how many are missing, download nothing
Pack sounds (a mixkit_id that is not a number, e.g. "bundled") cannot be downloaded: bring your own (README), or that motion stays silent."""
import hashlib, json, sys, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths

M = json.loads((paths.REPO / "config/sfx-approved.json").read_text())
LIB = paths.REPO / "assets/music"
MU = json.loads((LIB / "library.json").read_text()) if (LIB / "library.json").exists() else {"tracks": []}


def good(p, algo, h):
    return p.exists() and hashlib.new(algo, p.read_bytes()).hexdigest()[:len(h)] == h


# (destination, url, hash algorithm, hash)
want = [(paths.SFX_DIR / r["file"], M["url"].format(id=r["mixkit_id"]), "sha256", r["sha256_16"]) for r in M["files"] if str(r["mixkit_id"]).isdigit()]
want += [(LIB / t["file"], t["source"], "md5", t["md5"]) for t in MU["tracks"] if t.get("source") and t.get("licence") == "ok-all"]
need = [w for w in want if not good(*w[:1], *w[2:])]
if "--missing" in sys.argv:
    print(len(need)); sys.exit(0)
bad = 0
for p, url, algo, h in need:
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "reel-setup"})
        p.write_bytes(urllib.request.urlopen(req, timeout=60).read())
    except Exception as e:
        print(f"  MISSING {p.name}: {e}"); bad += 1; continue
    if not good(p, algo, h):
        print(f"  note   {p.name}: downloaded, but not the approved bytes (Mixkit changed the file?)")
print(f"  ok     {len(want) - bad} of {len(want)} approved sounds + music beds (SFX in {paths.SFX_DIR}, music in {LIB})")
sys.exit(1 if bad else 0)
