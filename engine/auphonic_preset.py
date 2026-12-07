"""auphonic_preset.py: this Auphonic account gets Gabriela's voice preset, once (her "claude" settings, config/auphonic-preset.json).

    python3 engine/auphonic_preset.py          # prints the preset id; saves it as AUPHONIC_PRESET in .env

Without it a new account got an older copy of her sound (vendor auphonic.py "smooth": denoise 9, leveler 70), not what her own
reels use. Run by setup.sh right after the key is typed, and by reel.py before the first voice step when .env has a key but no
preset. Reuses a preset of the same name if the account already has one. Exit 1 (and no change) when the key is wrong."""
import json, re, sys, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths

API = "https://auphonic.com/api"
CFG = json.loads((paths.REPO / "config/auphonic-preset.json").read_text())


def call(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"bearer {paths.AUPHONIC_API_KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def save(uuid):
    p = paths.REPO / ".env"; t = p.read_text() if p.exists() else ""
    t = re.sub(r"^AUPHONIC_PRESET=.*$", f"AUPHONIC_PRESET={uuid}", t, flags=re.M) if re.search(r"^AUPHONIC_PRESET=", t, re.M) else t.rstrip("\n") + f"\nAUPHONIC_PRESET={uuid}\n"
    p.write_text(t)


def ensure():
    if not paths.AUPHONIC_API_KEY:
        sys.exit("no AUPHONIC_API_KEY in .env")
    try:
        if paths.AUPHONIC_PRESET:
            call("GET", f"{API}/preset/{paths.AUPHONIC_PRESET}.json")
            return paths.AUPHONIC_PRESET
        # an account that already holds these exact settings (Gabriela's own "claude") reuses it: her rule, ONE preset, never a second
        have = [p for p in call("GET", f"{API}/presets.json").get("data", [])
                if p.get("preset_name") == CFG["preset_name"] or all((p.get("algorithms") or {}).get(k) == v for k, v in CFG["algorithms"].items())]
        uuid = have[0]["uuid"] if have else call("POST", f"{API}/presets.json", {"preset_name": CFG["preset_name"], "algorithms": CFG["algorithms"],
                                                                                    "output_files": CFG["output_files"]})["data"]["uuid"]
    except Exception as e:
        sys.exit(f"Auphonic said no ({e}): check the key at https://auphonic.com/accounts/settings/")
    save(uuid)
    return uuid


if __name__ == "__main__":
    print(ensure())
