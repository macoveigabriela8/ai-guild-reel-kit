#!/usr/bin/env python3
"""(Project copy of ~/.claude/skills/edit-shorts/gabriela/auphonic.py, 2026-10-01: her editor uses THIS folder's tools only.)
Auphonic studio voice cleanup — OPTIONAL, paid, one API key and nothing else.

  auphonic.py in.wav out.wav      clean a take
  auphonic.py --presets           list the account's presets (usually empty)

THE USER IS NEVER ASKED FOR A PRESET. Presets are built by hand in Auphonic's
web UI, so a new account has none, and asking for a UUID would put a web errand
between someone and their first edit. Instead: use whatever preset the account
already has, or create "aiGuild by Gabriela" (a copy of her own "smooth"
settings) and remember it in .env, so the user ends up owning a real preset
they can tweak later. Verified live: -16.5 LUFS in -> exactly -14.0 out,
duration unchanged to the sample, on both paths.

Flow (three calls, the JSON API — the one-shot "simple" API always returns a
131 kbps mp3, and re-encoding that to AAC for the final would be lossy twice):

    POST /api/productions.json          create, with output_files = wav
    POST /api/production/<id>/upload.json
    POST /api/production/<id>/start.json     then poll until Done

FREE ACCOUNTS GET A JINGLE at the start and the end ("Productions of free
users come with a jingle" — auphonic.com/pricing). It is stripped here by
correlating the result against what was sent, so it never reaches the video.

DURATION MUST COME BACK UNCHANGED — the picture is already cut to this audio,
so a shift of even a few frames desyncs the whole video. Asserted below, after
the jingle is removed; if the two cannot be lined up the file is refused.
"""
import json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ENVF = os.path.join(HERE, "..", "..", "..", "..", ".env")   # the project root .env (copied into this project 2026-10-01: no global skill)
API  = "https://auphonic.com/api"

# Gabriela's own "smooth" preset, copied setting for setting off her account
# (2026-08-01). This is the aiGuild sound, not a generic guess — note how gentle
# it is: denoise 9, not 100. Heavy denoise is what makes a voice sound
# underwater, and she had already tuned that out. It targets -14 LUFS, which is
# the same number every other stage of this pipeline uses.
ALGORITHMS = {
    "filtering":             True,
    "filtermethod":          "autoeq",     # auto EQ, not just a high-pass
    "leveler":               True,
    "levelermode":           "default",
    "compressor_speech":     "soft",
    "compressor_music":      "same",
    "levelerstrength_speech": 70,
    "levelerstrength_music": -1,
    "msclassifier":          "on",
    "normloudness":          True,
    "loudnesstarget":        -14,
    "maxpeak":               -1.0,
    "loudnessmethod":        "program",
    "denoise":               True,
    "denoisemethod":         "dynamic",
    "denoiseamount":         9,            # gentle on purpose
    "deverbamount":          3,
    "dualmono":              False,
}


def _env(name):
    v = os.environ.get(name)
    if v:
        return v.strip()
    if os.path.exists(ENVF):
        for line in open(ENVF):
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip()
    return ""


def _key():
    k = _env("AUPHONIC_API_KEY")
    if not k:
        sys.exit("No Auphonic key. Add AUPHONIC_API_KEY to .env "
                 "(https://auphonic.com/engine/account/ -> API), or skip cleanup.")
    return k


def _curl(args):
    out = subprocess.run(["curl", "-s"] + args, capture_output=True, text=True).stdout
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        sys.exit(f"Auphonic returned something unexpected: {out[:300]}")


def _dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                 "format=duration", "-of", "csv=p=0", p], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True).stdout or 0)


def _envelope(path, sr=4000):
    """Loudness envelope of a file — survives denoise/levelling, which change
    the waveform but not the shape of where sound is."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1",
                          "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    if not len(x):
        return None
    w = max(1, sr // 50)                       # 20 ms windows
    n = len(x) // w
    e = np.abs(x[:n * w]).reshape(n, w).mean(1)
    return e - e.mean()


def strip_jingle(src, dst, sr=4000):
    """Auphonic's FREE plan adds a jingle to the start and the end of every
    production ("Productions of free users come with a jingle", their pricing
    page). It has to come off, and it cannot be removed by trimming a fixed
    number of seconds because the jingle length is not guaranteed.

    So: find where the original recording sits inside the returned file by
    correlating the two loudness envelopes, then cut exactly the original
    length from that offset. On a paid account nothing is added, the offset
    comes back 0, and this is a no-op.

    Returns the offset in seconds that was removed from the front.
    """
    import numpy as np
    a, b = _envelope(src, sr), _envelope(dst, sr)
    if a is None or b is None or len(b) <= len(a):
        return 0.0
    step = sr // (sr // 50)                    # envelope frames per second = 50
    n = 1 << int(np.ceil(np.log2(len(b) + len(a))))
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    lag = int(np.argmax(corr[:len(b) - len(a) + 1]))
    off = lag / 50.0                           # envelope frames -> seconds
    if off <= 0.02 and abs(_dur(dst) - _dur(src)) <= 0.05:
        return 0.0
    tmp = dst + ".trim.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{off:.3f}",
                    "-i", dst, "-t", f"{_dur(src):.3f}",
                    "-c:a", "pcm_s16le", tmp], check=True)
    os.replace(tmp, dst)
    return off


def presets():
    k = _key()
    d = _curl([f"{API}/presets.json", "-H", f"Authorization: bearer {k}"])
    ps = d.get("data", [])
    if not ps:
        print("No presets on this account — none are needed; "
              "the built-in settings are used.")
    for p in ps:
        print(f"  {p.get('uuid')}  {p.get('preset_name')}")
    return ps


PRESET_NAME = "aiGuild by Gabriela"


def _remember_preset(uuid):
    """Save the preset id into .env so later runs reuse it."""
    try:
        lines = open(ENVF).read().splitlines() if os.path.exists(ENVF) else []
        out, done = [], False
        for ln in lines:
            if ln.strip().startswith("AUPHONIC_PRESET="):
                out.append(f"AUPHONIC_PRESET={uuid}"); done = True
            else:
                out.append(ln)
        if not done:
            out.append(f"AUPHONIC_PRESET={uuid}")
        open(ENVF, "w").write("\n".join(out) + "\n")
    except OSError:
        pass                                   # not fatal — it still ran


def pick_preset(auth):
    """Never asks the user anything. In order:

    1. AUPHONIC_PRESET in .env — they chose one deliberately.
    2. A preset already on the account (a fresh account's default counts).
    3. Nothing there -> CREATE "aiGuild by Gabriela", a copy of her own
       "smooth" preset, and save its id to .env. The account then holds a
       real, named preset they can open in Auphonic and tweak by hand later.

    Whatever comes back, run() still forces WAV output and the -14 LUFS
    target, so an unfamiliar preset cannot return the wrong format or level.
    """
    chosen = _env("AUPHONIC_PRESET")
    if chosen:
        return chosen, "your preset"
    ps = _curl([f"{API}/presets.json"] + auth).get("data", []) or []
    mine = [p for p in ps if p.get("preset_name") == PRESET_NAME]
    if mine:
        return mine[0]["uuid"], f'preset "{PRESET_NAME}"'
    if ps:
        return ps[0].get("uuid"), f'preset "{ps[0].get("preset_name")}"'
    d = _curl([f"{API}/presets.json"] + auth +
              ["-H", "Content-Type: application/json",
               "-d", json.dumps({"preset_name": PRESET_NAME,
                                 "output_files": [{"format": "wav"}],
                                 "algorithms": ALGORITHMS})])
    uuid = d.get("data", {}).get("uuid")
    if not uuid:
        return None, "built-in settings"
    _remember_preset(uuid)
    return uuid, f'new preset "{PRESET_NAME}" — copied into your account, edit it anytime'


def run(src, dst):
    k = _key()
    auth = ["-H", f"Authorization: bearer {k}"]
    preset, how = pick_preset(auth)
    body = {"metadata": {"title": f"aiGuild {os.path.basename(src)}"},
            # forced regardless of preset: lossless back, and OUR loudness law
            "output_files": [{"format": "wav"}],
            "algorithms": {"loudnesstarget": -14, "normloudness": True}}
    if preset:
        body["preset"] = preset
    else:
        body["algorithms"] = ALGORITHMS

    d = _curl([f"{API}/productions.json"] + auth +
              ["-H", "Content-Type: application/json", "-d", json.dumps(body)])
    if d.get("status_code") not in (200, 201):
        sys.exit(f"Auphonic refused the job: {json.dumps(d)[:300]}")
    uuid = d["data"]["uuid"]
    print(f"  auphonic {uuid} ({how})")

    _curl([f"{API}/production/{uuid}/upload.json", "-X", "POST"] + auth +
          ["-F", f"input_file=@{src}"])
    _curl([f"{API}/production/{uuid}/start.json", "-X", "POST"] + auth)

    for _ in range(150):
        time.sleep(5)
        s = _curl([f"{API}/production/{uuid}.json"] + auth)["data"]
        st = s.get("status_string")
        if st == "Done":
            url = next((f["download_url"] for f in s["output_files"]
                        if f.get("format") == "wav"), s["output_files"][0]["download_url"])
            subprocess.run(["curl", "-sL"] + auth + [url, "-o", dst], check=True)
            lvl = s.get("statistics", {}).get("levels", {})
            print(f"  cleaned -> {dst}  "
                  f"in {lvl.get('input', {}).get('loudness', ['?'])[0]} LUFS -> "
                  f"out {lvl.get('output', {}).get('loudness', ['?'])[0]} LUFS")

            grew = _dur(dst) - _dur(src)
            off = strip_jingle(src, dst)
            if grew > 0.05 or off > 0.02:
                print(f"  free-plan jingle removed ({grew:.2f}s of branding, "
                      f"{off:.2f}s of it before your voice)")

            a, b = _dur(src), _dur(dst)
            if abs(a - b) > 0.02:
                sys.exit(f"LENGTH CHANGED {a:.3f}s -> {b:.3f}s — the picture is cut "
                         f"to this audio; do not use this file.")
            # her blind pick 2026-10-31: the step after her preset, here so every lane gets it (Auphonic has no setting for it). A failure stops the run.
            if os.environ.get("VOICE_SOFTEN", "1") != "0":
                subprocess.run(["uv", "run", "--quiet", "--no-project", "--with", "numpy", "--with", "scipy", "--with", "soundfile", "python",
                                os.path.join(HERE, "..", "..", "..", "..", "workflows", "voice-soften.py"), dst], check=True)
            return uuid
        if st in ("Error", "Incomplete"):
            sys.exit(f"Auphonic failed: {st} {s.get('error_message', '')}")
    sys.exit("Auphonic timed out")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--presets":
        presets()
    else:
        run(sys.argv[1], sys.argv[2])
