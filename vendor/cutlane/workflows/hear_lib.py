"""hear_lib: the shared pieces of her TWO-TRANSCRIPTS rule (2026-10-24, ai-models: "I do not want to ever see cut bugs again").

Two tools share this: `two-transcripts.py` (BEFORE the cut: words.json vs an independent hearing of the raw, disagreeing spans
re-aligned at the source) and `segment-hear.py` (AFTER the cut: every kept segment re-heard and diffed against its plan).
Both read the same independent ASR (`cut-audit.py --say`, mlx-whisper turbo in <= 30 s windows, word-timed, cached per clip
in review/say-<clip>.txt) and the same 50 ms energy strip of the raw, so a word's onset is where the SOUND starts, never where
an ASR smeared it across a silence (the ai-models false positive: «there» heard 1.3 s early across a digital-zero gap).
"""
import difflib, json, re, subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
HOP = 0.05                 # energy cell (s)
SILENT_DB = -55.0          # under this a cell is silence (room tone of her shoots sits around -50; hard-gated audio is -inf)
GAP_S = 0.30               # a silent gap this long inside a heard word = the word starts AFTER it
_E = {}


NUM = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
       "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15", "sixteen": "16", "seventeen": "17",
       "eighteen": "18", "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
       "eighty": "80", "ninety": "90", "hundred": "100", "thousand": "1000"}


def norm(s):
    """lower-case tokens, no punctuation; a number word is its digits («type two» = «type 2»: the two ASRs spell numbers differently)"""
    return [NUM.get(t, t) for t in re.sub(r"[^a-z0-9 ]", " ", str(s).lower().replace("'", "")).split()]


def clip_path(J, clip, doc=None):
    """the raw file of `clip`: words.json's own path first, then raw/<clip>"""
    J = Path(J)
    for c in (doc or {}).get("clips", []) if doc else []:
        if Path(c["clip"]).name == Path(clip).name and c.get("path") and Path(c["path"]).exists():
            return Path(c["path"])
    return J / "raw" / Path(clip).name


ISLAND_MAX_WPS = 7.0      # fast speech is 4-5 words a second
ISLAND_ZERO_S = 0.020     # a word this short or shorter was not heard, it was invented


def island_ok(key, words):
    """False for an island the ASR invented on a sliver of sound: «ill see you next time», five words of zero length in the 0.3 s tail
    of «decide» (elevenlabs-voices-intro 2026-11-04), made a false BLOCKER. Invented = over ISLAND_MAX_WPS words per second of island
    (+0.2 s), or 3+ words of which two thirds are ISLAND_ZERO_S long or shorter. The whole-clip hearing stands in its place."""
    a, b = map(float, key.split("-"))
    if len(words) > ISLAND_MAX_WPS * (b - a + 0.2):
        return False
    zero = sum(1 for w0, w1, _ in words if w1 - w0 <= ISLAND_ZERO_S)   # an island that starts mid-word gives 1-2 short words of real speech
    return not (len(words) >= 3 and zero * 3 >= 2 * len(words))        # («mm hmm», «thank you»: reviewer B, 6 real islands), never 3+ mostly zero


def island_filter(isl, log=None):
    """the island cache {"t0-t1": [[w0, w1, w], ...]} without the invented islands; each one dropped is logged"""
    out = {}
    for k, v in isl.items():
        if island_ok(k, v):
            out[k] = v
        elif log:
            log(f"  island {k}: «{' '.join(w for _, _, w in v)[:60]}» dropped: heard at an impossible rate, the whole-clip hearing stands")
    return out


def island_words(J, clip):
    """the hearing by island `two-transcripts.py` made for this clip (review/say-islands-<clip>.json): ([(a, b)] windows, [(t0, t1, w)] words),
    or None. Inside its windows it is the better reference: the whole-clip pass collapses a repeated line and smears the one copy."""
    cf = Path(J) / "review" / f"say-islands-{Path(clip).stem}.json"
    if not cf.exists():
        return None
    try:
        isl = json.load(open(cf))
        isl = island_filter(isl)                         # an invented island is dropped, window and words (island_ok)
        wins = [tuple(map(float, k.split("-"))) for k in isl]
        heard, kept = [], []
        for w0, w1, w in sorted(((float(w0), float(w1), w) for k in isl for w0, w1, w in isl[k]), key=lambda x: x[0]):
            if any(abs(w0 - k0) < 0.2 and w == kw for k0, kw in kept):
                continue                                 # two runs cut an island at slightly different edges: the same word twice in the cache
            kept.append((w0, w)); heard.append((w0, w1, w))
        return wins, heard
    except Exception:
        return None


def say_words(J, clip, raw=None, log=None):
    """[(t0, t1, word)] the independent ASR hears in the whole clip (cached; re-heard when the raw is newer than the cache).
    None when the ASR could not run."""
    J = Path(J)
    out = J / "review" / f"say-{Path(clip).stem}.txt"
    raw = Path(raw) if raw else clip_path(J, clip)
    if not out.exists() or (raw.exists() and raw.stat().st_mtime > out.stat().st_mtime) or "words heard" not in out.read_text()[-400:]:
        out.parent.mkdir(exist_ok=True)
        if log:
            log(f"hearing {Path(clip).name} with the independent ASR (cut-audit --say, whole clip)")
        r = subprocess.run(["uv", "run", str(ROOT / "workflows/cut-audit.py"), str(J), "--say", "--clip", Path(clip).name],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if "words heard" not in r.stdout:
            (J / "review" / f"say-{Path(clip).stem}.err").write_text(r.stdout + r.stderr)
            return None
        out.write_text(r.stdout)
    W = []
    for l in out.read_text().splitlines():
        m = re.match(r"\s*([\d.]+)-\s*([\d.]+)\s+(.+)", l)
        if m:
            W.append((float(m[1]), float(m[2]), m[3].strip()))
    return W


def energy(path):
    """dB per HOP of the file's mono mix (cached per path for the process)"""
    path = str(path)
    if path in _E:
        return _E[path]
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                       capture_output=True)
    x = np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    n = int(16000 * HOP)
    m = len(x) // n
    if m == 0:
        _E[path] = np.zeros(0)
        return _E[path]
    cells = x[:m * n].reshape(m, n)
    rms = np.sqrt((cells ** 2).mean(axis=1))
    with np.errstate(divide="ignore"):
        db = 20 * np.log10(np.maximum(rms, 1e-7))
    _E[path] = db
    return db


def cells(E, t0, t1):
    i0, i1 = max(0, int(t0 / HOP)), min(len(E), int(np.ceil(t1 / HOP)))
    return E[i0:i1], i0


ROOM_MARGIN, ROOM_CAP, ROOM_WIN = 9.0, -42.0, 20.0
_ROOM = {}


def room_line(E):
    """the silence line per cell: SILENT_DB (-55) in a gated or quiet room; where the room's OWN tone is louder, that tone (the 5th percentile over the
    20 s around the cell) + 9 dB, never above -42 dB (E106, camera-moves 2026-10-27: her outro was filmed with no noise gate, the 1 s pause between
    «then the six…» and her restart «then the six camera decisions» sat at -42..-46 dB, so the island split saw ONE island 2469.9-2480.4, both hearings
    merged the two takes, the cut kept the unfinished one and «camera decisions» was lost; skool-edges.room_floor is the same rule for the edges)"""
    hit = _ROOM.get(id(E))
    if hit is None or hit[0] is not E:
        blk, win = max(1, int(round(1.0 / HOP))), int(round(ROOM_WIN / HOP))
        thr = np.full(len(E), SILENT_DB)
        for b0 in range(0, len(E), blk):
            c = b0 + blk // 2
            seg = E[max(0, c - win // 2):min(len(E), c + win // 2)]
            if len(seg):
                thr[b0:b0 + blk] = max(SILENT_DB, min(ROOM_CAP, float(np.percentile(seg, 5)) + ROOM_MARGIN))
        hit = _ROOM[id(E)] = (E, thr)
    return hit[1]


def silent_share(E, t0, t1):
    c, _ = cells(E, t0, t1)
    return float((c < SILENT_DB).mean()) if len(c) else 0.0


def digital_share(E):
    """share of the clip at digital zero (hard-gated audio: no room tone between words, which throws WhisperX's VAD + aligner)"""
    return float((E < -100).mean()) if len(E) else 0.0


def voiced_at(E, t):
    i = int(t / HOP)
    return 0 <= i < len(E) and E[i] >= SILENT_DB


def snap_onset(E, t0, t1):
    """where the word's SOUND starts: the first voiced cell at/after t0, and after the LAST silent gap >= GAP_S inside the word
    (an ASR smears a word's start across a silence; the voiced bit before the gap is the previous word's tail).
    Returns t0 unchanged when the span holds no voiced cell."""
    c, i0 = cells(E, t0, t1)
    if not len(c) or not (c >= SILENT_DB).any():
        return t0
    v = c >= SILENT_DB
    start = int(np.argmax(v))                     # first voiced cell
    run0, k = None, start
    gap_n = int(round(GAP_S / HOP))
    while k < len(v):
        if not v[k]:
            j = k
            while j < len(v) and not v[j]:
                j += 1
            if j - k >= gap_n and j < len(v):
                start = j
            k = j
        else:
            k += 1
    return round((i0 + start) * HOP, 3)


def snap_words(words, E):
    """[(t0, t1, w)] with every onset snapped to its sound; a word with no sound at all is kept as heard (its time is a guess)"""
    out = []
    for t0, t1, w in words:
        s = snap_onset(E, t0, min(t1, t0 + 4.0))
        out.append((s, max(t1, s + 0.05), w))
    return out


def repeat_overlap(a, b, min_run=3):
    """how much of the SHORTER of two heard word lists is repeated in the other, counting only shared runs of >= min_run words (2026-10-26: «hey write me a prompt to
    create my influencer» dictated right after «ask it to help me out with a prompt to create my very first image» shares a 5-word run of 20: 0.25 = two sentences;
    a restart repeats most of the shorter take: 0.8-1.0). -> (ratio, longest shared run in words)"""
    if not a or not b:
        return 1.0, 0
    blocks = [m for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size >= min_run]
    return sum(m.size for m in blocks) / min(len(a), len(b)), max((m.size for m in blocks), default=0)
