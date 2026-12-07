#!/usr/bin/env python3
"""music.py: the reel's music bed, picked and fitted by the skill alone (rules: skill/MUSIC.md).

    python3 engine/music.py <job dir | voice.wav> [--kind launch|tutorial|drama|story|news|happy] [--dur S] [--first-cut S]
                            [--render out.wav] [--json]

1. KIND   from job.json (`"kind"`, else keywords in the spoken words); ENERGY from her speaking rate (words / s).
2. PICK   the licensed track for that kind whose energy is closest to hers (assets/music/library.json; only
          tracks with licence "ok-all" are ever picked: free for YouTube + Instagram + TikTok, business use).
3. FIT    the start so a DOWNBEAT lands on the first cut, and the end of the reel on a PHRASE ending (4-bar group)
          of the song; when both cannot line up exactly, a tempo nudge within ±4 % (inaudible) closes the gap.
4. LEVEL  stays the engine's: 16 dB under her measured voice (reel.py measures both, never guessed).
Prints the pick and the job.json snippet. `--render` writes a fitted bed (offset + tempo nudge, already cut) that the
engine plays as-is: `"music": {"file": <out.wav>, "source_in": 0}`. Without it, reel.py uses `source_in` directly.
Beat grid per track is measured once with librosa and cached next to the file (grid.json).
"""
import hashlib, json, re, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "assets/music"
UNDER_VOICE_DB = 15.6          # the engine's bed level (reel.py music_plan default)   # her note 2026-11-19: music 5 % louder (was 16)
BARS_PER_PHRASE = 4
MAX_NUDGE = 0.04             # ±4 % tempo: below what a listener notices on a bed under speech

KIND_WORDS = {   # keyword → kind; the kind with most hits wins (ties: order of this dict)
    "drama":    r"\b(lawsuit|sued|fired|leak\w*|scandal|banned|war|dead|died|crazy|insane|shock\w*|warning|danger\w*|secret\w*|exposed|caught|lied|hack\w*)\b",
    "news":     r"\b(today|yesterday|this week|announc\w*|just (dropped|released|launched)|report\w*|billion|million|breaking|news|update)\b",
    "launch":   r"\b(free|tool|open[- ]source|called|launch\w*|new|github|app|install|built|lets you|turns)\b",
    "tutorial": r"\b(how to|step|first|then|next|click|type|paste|prompt|set ?up|guide|here's how|copy)\b",
    "story":    r"\b(when i|i was|years ago|my (dad|mum|mom|life|first|story)|remember|felt|lost|quit|journey|changed my)\b",
    "happy":    r"\b(thank\w*|love|amazing|grateful|testimonial|student|result\w*|won|celebrat\w*)\b",
}


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def load_job(arg):
    p = Path(arg)
    job = p if p.is_dir() else p.parent
    J = json.loads((job / "job.json").read_text()) if (job / "job.json").exists() else {}
    voice = p if p.is_file() else job / "voice.wav"
    return job, J, voice


def words_of(J):
    return " ".join(b.get("say", "") for b in J.get("beats", [])) or " ".join(c.get("text", "") for c in J.get("captions", []))


def kind_of(J, text):
    if J.get("kind"):
        return J["kind"], "job.json kind"
    t = text.lower()
    hits = {k: len(re.findall(rx, t)) for k, rx in KIND_WORDS.items()}
    k = max(hits, key=lambda x: hits[x])
    return (k if hits[k] else "tutorial"), "keywords " + json.dumps({a: b for a, b in hits.items() if b})


def energy_of(text, dur):
    """her speaking rate → 0..1 (2.0 w/s calm = 0, 3.6 w/s fast = 1)"""
    wps = len(text.split()) / max(dur, 1)
    return max(0.0, min(1.0, (wps - 2.0) / 1.6)), wps


def grid(track):
    """beats, downbeats and phrase starts of a track (librosa), cached in grid.json next to the file"""
    f = LIB / track["file"]
    cache = f.parent / "grid.json"
    if cache.exists() and json.loads(cache.read_text()).get("md5") == track.get("md5"):
        return json.loads(cache.read_text())
    import numpy as np, librosa
    y, sr = librosa.load(str(f), sr=22050, mono=True)
    tempo, bf = librosa.beat.beat_track(y=y, sr=sr, units="frames")
    beats = librosa.frames_to_time(bf, sr=sr)
    # downbeat phase = the beat-of-4 where the kick (energy below ~150 Hz) is strongest
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=512))
    low = S[: int(150 / (sr / 2048)) + 1].sum(0)
    kick = np.array([low[max(0, b - 1): b + 2].max() for b in bf])
    ph = int(np.argmax([kick[i::4].mean() for i in range(4)]))
    down = beats[ph::4]
    # phrase phase = the bar-of-4 where the music changes most (RMS jump across the downbeat)
    rms = librosa.feature.rms(y=y, hop_length=512)[0]
    t2f = lambda t: int(t * sr / 512)
    jump = np.array([abs(rms[t2f(d): t2f(d) + 40].mean() - rms[max(0, t2f(d) - 40): t2f(d)].mean()) for d in down])
    pp = int(np.argmax([jump[i::BARS_PER_PHRASE].mean() for i in range(BARS_PER_PHRASE)])) if len(down) >= 8 else 0
    # loud enough to carry a reel: frames above -12 dB of the track's 90th-percentile level
    ref = np.percentile(rms, 90)
    loud = [round(float(t), 3) for t in down if rms[t2f(t): t2f(t) + 40].mean() > ref * 10 ** (-12 / 20)]
    g = {"md5": track.get("md5"), "bpm": round(float(np.atleast_1d(tempo)[0]), 1), "len": round(len(y) / sr, 3),
         "beats": [round(float(b), 3) for b in beats], "downbeats": [round(float(d), 3) for d in down],
         "phrases": [round(float(d), 3) for d in down[pp::BARS_PER_PHRASE]], "loud_downbeats": loud}
    cache.write_text(json.dumps(g))
    return g


def fit(g, dur, first_cut, near=None):
    """source_in so a downbeat lands on the first cut and the reel's end lands on a phrase end.
    Returns the best start (least tempo nudge, then earliest loud start) as a dict."""
    best = None
    loud = set(g["loud_downbeats"])
    for d in g["downbeats"]:
        s = d - first_cut                         # source time at reel 0
        if s < 0 or d not in loud or s + dur > g["len"] - 0.5:
            continue
        if near is not None and not (near - 1.0 <= s <= near + 8.0):     # stay in her approved part of the song
            continue
        for p in g["phrases"]:
            if p <= d:
                continue
            # the music from the first-cut downbeat d to phrase end p must fill reel time first_cut..dur
            r = (p - d) / (dur - first_cut)       # atempo ratio (>1 = play faster)
            if abs(r - 1) > MAX_NUDGE:
                continue
            key = (round(abs(r - 1), 3), abs(s - near) if near is not None else s)
            if best is None or key < best[0]:
                # source_in: played as-is by reel.py (downbeat exact on the first cut, end off by end_error_s)
                # render_in: with the tempo nudge, so BOTH the first-cut downbeat and the phrase end land exactly
                best = (key, {"source_in": round(s, 3), "render_in": round(d - first_cut * r, 3), "downbeat": d, "phrase_end": p,
                              "atempo": round(r, 4), "end_error_s": round(abs((p - d) - (dur - first_cut)), 3)})
    return best[1] if best else None


def first_cut_of(J):
    b = J.get("beats") or []
    return float(b[1]["t0"]) if len(b) > 1 else 0.0


def pick(kind, energy, job_name, tracks):
    pool = [t for t in tracks if t["licence"] == "ok-all" and kind in t["kinds"]] or [t for t in tracks if t["licence"] == "ok-all"]
    # closest energy first; a stable per-reel jitter (≤ 0.08) breaks near-ties so back-to-back reels do not all get the same song
    jit = lambda t: int(hashlib.md5((job_name + t["title"]).encode()).hexdigest(), 16) % 80 / 1000
    return sorted(pool, key=lambda t: abs(t["energy"] - energy) + 0.15 * (t["kinds"].index(kind) if kind in t["kinds"] else 3) + jit(t))


def main(a):
    if not a or a[0].startswith("-"):
        sys.exit(__doc__)
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    job, J, voice = load_job(a[0])
    dur = float(opt("--dur", J.get("duration") or float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(voice)]).stdout)))
    first_cut = float(opt("--first-cut", first_cut_of(J)))
    text = words_of(J)
    kind, why = (opt("--kind"), "--kind") if opt("--kind") else kind_of(J, text)
    energy, wps = energy_of(text, dur) if text else (0.5, 0)
    lib = json.loads((LIB / "library.json").read_text())
    order = pick(kind, energy, job.name, lib["tracks"])
    for t in order:                               # first track that fits wins
        g = grid(t)
        # her approved section (her_in, her rule 2026-12-07) AND the beat sync: the start may move at most 1 s before / 8 s after
        # her point, so a downbeat still lands on the first cut and the reel end on a phrase end; nothing fits -> her exact point
        f = fit(g, dur, first_cut, near=t.get("her_in"))
        if not f and "her_in" in t and t["her_in"] + dur <= g["len"] - 0.5:
            f = {"source_in": t["her_in"], "render_in": t["her_in"], "downbeat": None, "phrase_end": None, "atempo": 1.0, "end_error_s": 0.0}
        if f:
            break
    else:
        sys.exit("no licensed track fits this reel length; add a longer track to assets/music/library.json")
    out = {"job": job.name, "kind": kind, "kind_from": why, "energy": round(energy, 2), "words_per_s": round(wps, 2),
           "reel_s": dur, "first_cut_s": first_cut, "track": t["title"], "artist": t["artist"], "licence": t["licence_note"],
           "file": str(LIB / t["file"]), "bpm": g["bpm"], **f, "under_voice_db": UNDER_VOICE_DB,
           "job_music": {"file": str(LIB / t["file"]), "source_in": f["source_in"], "under_voice_db": UNDER_VOICE_DB}}
    if opt("--render"):
        o = Path(opt("--render"))
        o.parent.mkdir(parents=True, exist_ok=True)
        span = dur * f["atempo"] + 1.0            # source seconds needed (plus 1 s for the engine's fade)
        r = sh(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(f["render_in"]), "-t", f"{span:.3f}", "-i", out["file"],
                "-af", f"atempo={f['atempo']}", "-ar", "48000", "-ac", "2", str(o)])
        if r.returncode:
            sys.exit(r.stderr)
        out["job_music"] = {"file": str(o.resolve()), "source_in": 0, "under_voice_db": UNDER_VOICE_DB}
        out["rendered"] = str(o)
    if "--json" in a:
        print(json.dumps(out, indent=1))
    else:
        print(f"  music: {out['track']} ({out['artist']}) · {kind} [{why}] · energy {out['energy']} ({out['words_per_s']} w/s)")
        print(f"  start {f['source_in']} s into the song → downbeat {f['downbeat']} s on the first cut ({first_cut:.2f} s);"
              f" phrase end {f['phrase_end']} s on the reel end ({dur} s) · tempo ×{f['atempo']} · {g['bpm']} bpm · bed {UNDER_VOICE_DB} dB under her voice")
        print("  job.json: \"music\": " + json.dumps(out["job_music"]))
    return out


if __name__ == "__main__":
    main(sys.argv[1:])
