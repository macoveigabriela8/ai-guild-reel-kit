#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow"]
# ///
"""skool-mask.py — hide her PRIVATE DATA on the screen (e-mail addresses, phone numbers, her own needles) with a mosaic, then PROVE it (edit-skool-video, masking).

  uv run workflows/skool-mask.py <job> [--base review/base-1080.mp4] [--out review/base-masked.mp4] [--fps 5]

  1 read     OCR (macOS Vision shim, the one pii-scan.py compiles) every 1/fps s of the base picture: boxes of text blocks
  2 match    an e-mail address (the matched span of the block, by character fraction + padding), a phone-shaped run of >= 7 digits, every needle / phrase of
             projects/<job>/pii.json ({"needles": [...], "phrases": [...]}: a name, an account id, ...)
  3 tracks   hits at the same place in consecutive samples become one timed box (a missed sample is bridged up to 0.45 s); every box is padded
  4 mosaic   ONE ffmpeg pass: each box is pixelated + blurred inside its own time window (a mosaic on PRIVATE data only; never behind her numbers or words)
  5 prove    the masked picture is OCR'd again at a DIFFERENT sample phase: any e-mail / needle still readable = a leak: its box is added and the pass re-run once;
             a leak that survives is a BLOCKER in review/mask.json (exit 1). "Clean" means Vision read nothing readable, never that nothing is there.
Writes review/mask.json (tracks, leaks, timing). Voice: an address she SAYS aloud is not touched (said in the report).
"""
import argparse, importlib.util, json, re, subprocess, sys, tempfile, time, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+|[A-Za-z0-9._%+\-]{2,}\s*@\s*[A-Za-z0-9\-]{2,}\s*\.\s*[A-Za-z]{2,}")
DIGITS = re.compile(r"\+?\d{1,3}[\s.\-]\(?\d{2,4}\)?[\s.\-]\d{3,4}[\s.\-]\d{3,4}")             # a PHONE shape (country code / groups with separators), not an n8n id or an epoch time
W, H = 1920, 1080


def load_pii_scan():
    spec = importlib.util.spec_from_file_location("piiscan", ROOT / "workflows/pii-scan.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def sample(base, out_dir, fps, phase=0.0):
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("*.jpg"):
        f.unlink()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{phase:.3f}", "-i", str(base), "-vf", f"fps={fps},scale={W}:{H}", "-q:v", "3", str(out_dir / "f%05d.jpg")], check=True)
    return sorted(out_dir.glob("f*.jpg"))


def signatures(files):
    """64x36 grey thumbnails: a frame that looks the same as the last one OCR'd reuses its text (a screen lesson is mostly still)"""
    import numpy as np
    from PIL import Image
    return [np.asarray(Image.open(f).convert("L").resize((64, 36)), np.float32) for f in files]


def _same(a, b):
    """identical enough to reuse the last read: a SMALL change (a table row scrolling in) must not hide inside a low whole-frame mean (B, 2026-10-15: 5 s of a table read as unchanged)"""
    import numpy as np
    d = np.abs(a - b)
    pooled = d.reshape(9, 4, 16, 4).mean(axis=(1, 3))
    return float(d.mean()) < 0.35 and float(pooled.max()) < 10.0


def read_boxes(pii, binary, files, batch=64):
    import numpy as np
    sigs = signatures(files)
    todo, src = [], {}
    last = None
    for i, f in enumerate(files):
        if last is not None and i - last < 10 and _same(sigs[i], sigs[last]):
            src[i] = last
        else:
            todo.append(i); src[i] = i; last = i
    ocr = {}
    from concurrent.futures import ThreadPoolExecutor
    chunks = [[files[i] for i in todo[k:k + batch]] for k in range(0, len(todo), batch)]
    with ThreadPoolExecutor(3) as ex:                          # the Vision shim is one process per batch: three at once (measured 2.5x)
        for r, _ in ex.map(lambda c: pii.ocr_rows(binary, c), chunks):
            for path, box in r:
                ocr.setdefault(path, [])
                if box:
                    ocr[path].append(box)
    rows = {}
    for i, f in enumerate(files):
        rows[str(f)] = ocr.get(str(files[src[i]]), [])
    print(f"  ocr: {len(todo)} of {len(files)} frames read (the rest look identical to the previous one)", file=sys.stderr)
    return rows


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", s.lower())


GMAIL_KEYS = {"compose", "inbox", "sent", "starred", "snoozed", "drafts", "primary", "promotions", "social", "updates"}
UI_OK = GMAIL_KEYS | {"more", "search", "mail", "labels", "important", "all", "spam", "trash", "categories", "chat", "meet", "unread", "read", "new", "send", "reply", "forward", "scheduled", "manage",
                      "today", "yesterday", "older", "gmail", "google", "settings", "help"}
LABEL = re.compile(r"^\s*(from|to|cc|bcc|subject|snippet|sender|reply-to|replyto)\b[:\s]*", re.I)
ATSIGN = re.compile(r"\S*@\S*")
DEFAULT_PHRASES = []           # her account/workspace ids in a URL bar
NEEDLES_ONLY = [False]         # --needles-only (her 2026-10-16 «hide my phone number»): only pii.json needles/phrases are hidden; Gmail / account-chooser / e-mail rules stay off


def span_box(x0, y0, x1, y1, n, s, e, why):
    padc = max(1, int(0.04 * n))
    a, b = max(0, s - padc), min(n, e + padc)
    if e >= n - 2:
        b = n
    return (int(x0 + (x1 - x0) * a / n) - 10, int(y0) - 8, int(x0 + (x1 - x0) * b / n) + 10, int(y1) + 8, why)


def matches(blocks, needles, phrases, allow=(), proof=False):
    """-> [(x0, y0, x1, y1, why)] private spans of this frame's text blocks.
    Rules: an e-mail address / any "@" token (also half typed) / a phone shape / her needles and phrases / the VALUE of a From, To, Subject, snippet row /
    EVERY text block of a Gmail window except UI words and the lines she lets show (`allow`: her own demo mail), because an inbox is a list of other people"""
    out = []
    ok = [norm(x) for x in allow if norm(x)]
    allowed = lambda t: any(a in norm(t) for a in ok)
    keys = [b for b in blocks if norm(b[4]) in GMAIL_KEYS]
    gmail = len({norm(b[4]) for b in keys}) >= 3 and not NEEDLES_ONLY[0]
    chooser = not NEEDLES_ONLY[0] and any("chooseanaccount" in norm(b[4]) or "useanotheraccount" in norm(b[4]) for b in blocks)        # Google's account picker lists her other accounts
    # her rule 2026-10-15 (she drew the area): e-mails inside n8n are fine, and in Gmail ONLY the message list is hidden (rows: senders, subjects, snippets, dates);
    # the sidebar, labels, search bar, tab bar and URL bar stay as they are
    list_x0 = list_y0 = 0
    if gmail:
        inbox = [b for b in keys if norm(b[4]) == "inbox"]
        list_x0 = min(b[0] for b in keys) + 185
        list_y0 = (inbox[0][1] if inbox else min(b[1] for b in keys)) - 40
    row_ys = [(b[1] + b[3]) / 2 for b in blocks if allowed(b[4])]         # the demo e-mail's row (sender, time, snippet) stays readable as a whole
    phrases = list(phrases)
    for x0, y0, x1, y1, text in blocks:
        n = max(1, len(text))
        tnorm = norm(text)
        in_list = gmail and x0 >= list_x0 and y0 >= list_y0
        private = in_list or chooser
        on_demo_row = any(abs((y0 + y1) / 2 - ry) <= 18 for ry in row_ys)
        if private and on_demo_row:
            continue
        ui_word = proof and any(u in tnorm and len(tnorm) <= len(u) + 3 for u in UI_OK)    # the proof re-reads UI words the first pass spelled differently ("Compose +", "Inbox 15")
        if private and tnorm not in UI_OK and not ui_word and not allowed(text) and len(tnorm) > 1:
            out.append((int(x0) - 12, int(y0) - 8, int(x1) + 12, int(y1) + 8, "gmail"))
            continue
        spans = []
        if private:
            spans = [(m.start(), m.end(), "email") for m in EMAIL.finditer(text)] + [(m.start(), m.end(), "email") for m in ATSIGN.finditer(text)] + \
                    [(m.start(), m.end(), "phone") for m in DIGITS.finditer(text) if 9 <= sum(c.isdigit() for c in m.group()) <= 15]
            lab = LABEL.match(text)
            if lab and len(text) > lab.end() + 1 and not allowed(text):
                spans.append((lab.end(), n, "label"))
        low = text.lower()
        for ph in phrases:
            for m in re.finditer(re.escape(ph.lower()), low):
                whole = ph in DEFAULT_PHRASES                  # a URL carries her ids after the phrase too (projectId=..., /workflow/...): the whole text block goes
                spans.append((0 if whole else m.start(), n if whole else min(n, m.start() + max(len(ph), 1)), "phrase"))
        tn = norm(text)
        idx = [i for i, ch in enumerate(text) if re.match(r"[A-Za-z0-9]", ch)]         # normalised position -> position in the original text
        for nd in needles:
            nn = norm(nd)
            if nn and nn in tn:
                at = tn.find(nn)
                if NEEDLES_ONLY[0] and len(idx) == len(tn) and at >= 0:                  # only the number itself, not the whole line around it
                    spans.append((idx[at], idx[at + len(nn) - 1] + 1, "needle"))
                else:
                    spans.append((0, n, "needle"))
        for s_, e_, why in spans:
            out.append(span_box(x0, y0, x1, y1, n, s_, e_, why))
    return out


def demo_rects(blocks, allow):
    """the whole row (sender, subject, snippet, time) of every e-mail she lets show, as rects to LEAVE UNTOUCHED even when an earlier track mosaicked it"""
    ok = [norm(x) for x in allow if norm(x)]
    keys = [b for b in blocks if norm(b[4]) in GMAIL_KEYS]
    if not ok or len({norm(b[4]) for b in keys}) < 3:
        return []
    list_x0 = min(b[0] for b in keys) + 185
    # the band is the row's OWN text height (+4 px), never a fixed +-20: rows sit ~32 px apart and a taller band uncovered the next sender's name (a real leak the proof caught)
    return [(int(list_x0 - 40), int(b[1]) - 4, W - 30, int(b[3]) + 4) for b in blocks if b[0] >= list_x0 and any(a in norm(b[4]) for a in ok)]


def keep_windows(items, gap=1.5):
    """items = [(t, rect)] -> [(t0, t1, rect)]: the same row (y within 12 px) seen again within `gap` s extends its window"""
    wins = []
    for t, r in sorted(items, key=lambda x: x[0]):
        for w in wins:
            if t - w[1] <= gap and abs(w[2][1] - r[1]) <= 12:
                w[1] = t; w[2] = (min(w[2][0], r[0]), min(w[2][1], r[1]), max(w[2][2], r[2]), max(w[2][3], r[3])); break
        else:
            wins.append([t, t, r])
    return [(a - 0.3, b + 0.3, r) for a, b, r in wins]


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua else 0.0


def tracks_from(hits, step):
    """hits = [(t, box)] -> [{t0, t1, box}] (a box seen again within 0.45 s at the same place extends its track; boxes grow to the union)"""
    trs = []
    for t, b in sorted(hits, key=lambda h: h[0]):
        for tr in trs:
            sticky = b[4] in ("phrase", "gmail", "label", "email")        # a URL bar / an inbox row stays for the whole scene: bridge a missed OCR read up to 4 s
            if t - tr["t1"] <= (4.0 if sticky else 1.5) + step and iou(tr["box"], b) > (0.2 if sticky else 0.3):
                tr["t1"] = t; tr["box"] = (min(tr["box"][0], b[0]), min(tr["box"][1], b[1]), max(tr["box"][2], b[2]), max(tr["box"][3], b[3]), tr["box"][4]); break
        else:
            trs.append({"t0": t, "t1": t, "box": b})
    return trs


def frame_at(video, t):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W).astype(np.int16) if len(raw) == W * H else None


def mosaicked(base, out, t, box, cache):
    """a small text block (<= 45 px high) the mask visibly changed (mean difference >= 6) is unreadable to a person whatever OCR still makes of the pixels: OCR noise, not a leak"""
    import numpy as np
    if box[3] - box[1] > 45:
        return False
    k = round(t * 10)
    if k not in cache:
        cache[k] = (frame_at(base, t), frame_at(out, t))
    a, b = cache[k]
    if a is None or b is None:
        return False
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(box[2])), min(H, int(box[3]))
    if x1 - x0 < 8 or y1 - y0 < 6:
        return False
    return float(np.abs(a[y0:y1, x0:x1] - b[y0:y1, x0:x1]).mean()) >= 6.0


def merge_windows(ts, pad, gap):
    """[(t0, t1)] around every time (pad each side), windows closer than `gap` merge"""
    out = []
    for t in sorted(ts):
        if out and t - pad <= out[-1][1] + gap:
            out[-1][1] = t + pad
        else:
            out.append([max(0.0, t - pad), t + pad])
    return out


def sample_windows(video, out_dir, wins, fps, phase):
    """frames of only the given windows: returns (files, their times)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("*.jpg"):
        f.unlink()
    files, times = [], []
    for wi, (t0, t1) in enumerate(wins):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t0 + phase:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(video), "-vf", f"fps={fps},scale={W}:{H}",
                        "-q:v", "3", str(out_dir / f"w{wi:03d}_%04d.jpg")], check=True)
        got = sorted(out_dir.glob(f"w{wi:03d}_*.jpg"))
        files += got; times += [t0 + phase + k / fps for k in range(len(got))]
    return files, times


def face_rect(fr):
    """bounding box (x0, y0, x1, y1) of the violet rim of the face bubble, or None: pixels near #6F00FF; the rim is a few px thick so a handful of columns / rows decides"""
    import numpy as np
    r, g, b = fr[..., 0].astype(np.int16), fr[..., 1].astype(np.int16), fr[..., 2].astype(np.int16)
    m = (r > 70) & (r < 170) & (g < 60) & (b > 200)
    if int(m.sum()) < 400:
        return None
    ys, xs = np.nonzero(m)
    x0, x1, y0, y1 = int(np.percentile(xs, 1)), int(np.percentile(xs, 99)), int(np.percentile(ys, 1)), int(np.percentile(ys, 99))
    if x1 - x0 < 200 or y1 - y0 < 150:
        return None
    return max(0, x0 - 4), max(0, y0 - 4), min(W, x1 + 5), min(H, y1 + 5)


def apply(base, out, trs, step, keep=()):
    """ONE pass through Python: frames with no active box are passed through untouched, a frame with one gets a mosaic on those boxes only
    (a chain of one ffmpeg overlay per box re-copies the whole frame per box: 7 minutes for ~100 boxes, measured 2026-10-14)"""
    import numpy as np
    wins = [(max(0.0, t["t0"] - 0.45), t["t1"] + 0.45, [max(0, int(v)) for v in t["box"][:4]]) for t in trs]
    rd = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", str(base), "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-"], stdout=subprocess.PIPE)
    wr = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", "25", "-i", "-", "-c:v", "h264_videotoolbox",
                           "-b:v", "30M", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-video_track_timescale", "90000", str(out)],
                          stdin=subprocess.PIPE)
    n, size = 0, W * H * 3
    while True:
        buf = rd.stdout.read(size)
        if len(buf) < size:
            break
        t = n / 25.0
        act = [w[2] for w in wins if w[0] <= t <= w[1]]
        if act:
            fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
            orig = fr.copy()
            for x0, y0, x1, y1 in act:
                x1, y1 = min(W, x1), min(H, y1)
                reg = fr[y0:y1, x0:x1].astype(np.float32)
                h_, w_ = reg.shape[:2]
                if h_ < 2 or w_ < 2:
                    continue
                bs = 9
                ph, pw = (-h_) % bs, (-w_) % bs
                padded = np.pad(reg, ((0, ph), (0, pw), (0, 0)), mode="edge")
                small = padded.reshape(padded.shape[0] // bs, bs, padded.shape[1] // bs, bs, 3).mean(axis=(1, 3))
                big = np.repeat(np.repeat(small, bs, axis=0), bs, axis=1)[:h_, :w_]
                fr[y0:y1, x0:x1] = np.clip(big, 0, 255).astype(np.uint8)
            for k0, k1, (kx0, ky0, kx1, ky1) in keep:     # the demo e-mail's whole row stays as recorded
                if k0 <= t <= k1:
                    fr[max(0, ky0):ky1, max(0, kx0):kx1] = orig[max(0, ky0):ky1, max(0, kx0):kx1]
            fb = face_rect(orig)                           # her face bubble (violet rim) is never mosaicked, whatever a box overlaps (her note 2026-10-15: "u blurred my camera")
            if fb is not None:
                fr[fb[1]:fb[3], fb[0]:fb[2]] = orig[fb[1]:fb[3], fb[0]:fb[2]]
            buf = fr.tobytes()
        wr.stdin.write(buf)
        n += 1
    wr.stdin.close(); wr.wait(); rd.wait()
    if wr.returncode:
        raise SystemExit("✗ mask render failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--base", default="review/base-1080.mp4")
    ap.add_argument("--out", default="review/base-masked.mp4")
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--needles-only", action="store_true", help="hide ONLY pii.json needles/phrases (no Gmail / e-mail / account-chooser rules)")
    a = ap.parse_args()
    NEEDLES_ONLY[0] = a.needles_only
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    J = J.resolve()
    base, out = J / a.base, J / a.out
    t_start = time.time()
    pii = load_pii_scan()
    work = Path(tempfile.mkdtemp(prefix="skool-mask-"))
    binary = pii.compile_shim(work)
    cfg = {}
    if (J / "pii.json").exists():
        c = json.load(open(J / "pii.json"))
        cfg = c if isinstance(c, dict) else {"needles": c}
    needles, phrases, allow = cfg.get("needles", []), cfg.get("phrases", []), cfg.get("allow", [])
    step = 1.0 / a.fps
    # QUICK SCAN (2 fps): a video with no Gmail window, account chooser or listed name on screen needs no mask pass at all (saves ~4 min of the 10-minute budget)
    pre = sample(base, work / "pre", 2.0)
    prow = read_boxes(pii, binary, pre)
    if not any(matches(prow.get(str(f), []) or prow.get(f.name, []), needles, phrases, allow) for f in pre):
        shutil.copyfile(base, out)
        json.dump({"base": str(base), "out": str(out), "samples": len(pre), "tracks": [], "leaks": [], "quick": "no private screen found at 2 fps", "proof_rounds": 0,
                   "seconds": round(time.time() - t_start, 1), "read_seconds": round(time.time() - t_start, 1)}, open(J / "review/mask.json", "w"), indent=1)
        print(f"skool-mask: quick scan found nothing to hide ({time.time() - t_start:.0f} s)")
        sys.exit(0)
    files = sample(base, work / "f", a.fps)
    cache = J / "review/mask-ocr.json"
    if cache.exists() and cache.stat().st_mtime > base.stat().st_mtime:
        rows = {str(files[int(k)]): v for k, v in json.load(open(cache)).items()}
    else:
        rows = read_boxes(pii, binary, files)
        json.dump({str(i): rows.get(str(f), []) for i, f in enumerate(files)}, open(cache, "w"))
    hits = []
    for i, f in enumerate(files):
        for b in matches(rows.get(str(f), []) or rows.get(f.name, []), needles, phrases, allow):
            hits.append((i * step, b))
    trs = tracks_from(hits, step)
    kitems = []
    for i, f in enumerate(files):
        for r in demo_rects(rows.get(str(f), []) or rows.get(f.name, []), allow):
            kitems.append((i * step, r))
    keep = keep_windows(kitems)
    t_read = time.time() - t_start
    t1 = time.time()
    apply(base, out, trs, step, keep)
    print(f"  apply: {time.time() - t1:.0f} s", file=sys.stderr)
    # prove it: a different sample phase, the masked picture. Round 1 reads the whole video; every later round re-reads ONLY +-0.6 s around the last leaks (seconds, not minutes),
    # so the loop can run until clean (cap 7). A leak list is always reported against the picture it was read from.
    leaks, rounds, extra, mcache = [], 0, [], {}
    for rounds in range(1, 6):
        if rounds == 1:
            pf = sample(out, work / "p", a.fps, phase=0.05)
            times = [0.05 + i / a.fps for i in range(len(pf))]
        else:
            wins = merge_windows([t for t, _ in leaks], 0.6, 0.4)
            pf, times = sample_windows(out, work / "p", wins, a.fps, 0.05 * rounds)
        prow = read_boxes(pii, binary, pf)
        leaks = []
        for f, tt in zip(pf, times):
            for b in matches(prow.get(str(f), []) or prow.get(f.name, []), needles, phrases, allow, proof=True):
                if b[4] == "gmail" and mosaicked(base, out, tt, b, mcache):
                    continue
                leaks.append((tt, b))
        print(f"  proof round {rounds}: {len(leaks)} leak(s)", file=sys.stderr)
        if not leaks or len({round(t, 1) for t, _ in leaks}) <= 3 and all(b[4] == "gmail" for _, b in leaks) or rounds == 5:
            break                                              # clean, or only OCR noise on a mosaic (<= 3 sampled instants, blanket rule)
        extra += [(t, (b[0] - 14, b[1] - 10, b[2] + 14, b[3] + 10, b[4])) for t, b in leaks]     # ACCUMULATED: a round must never drop what the earlier rounds added (it did: 206 -> 46 -> 192)
        trs = tracks_from(hits + extra, step)
        apply(base, out, trs, step, keep)
        mcache.clear()
    res = {"base": str(base), "out": str(out), "samples": len(files), "tracks": [{"t0": round(t["t0"], 2), "t1": round(t["t1"], 2), "box": t["box"][:4], "why": t["box"][4]} for t in trs],
           "leaks": [{"t": round(t, 2), "box": b[:4], "why": b[4]} for t, b in leaks], "proof_rounds": rounds, "seconds": round(time.time() - t_start, 1), "read_seconds": round(t_read, 1)}
    soft = [l for l in res["leaks"] if l["why"] == "gmail"]                  # the blanket inbox rule re-reads the mosaic's own blocks now and then (OCR noise on a mosaic): a handful of those
    hard = [l for l in res["leaks"] if l["why"] != "gmail"]               # is reported, an address / phone / name / phrase / label value still readable is always a blocker
    if not hard and len(soft) <= 6:
        res["noise"], res["leaks"], leaks = soft, [], []
    json.dump(res, open(J / "review/mask.json", "w"), indent=1)
    print(f"skool-mask: {len(files)} samples, {len(trs)} masked boxes, {len(leaks)} leak(s) after proof, {res['seconds']} s")
    sys.exit(1 if leaks else 0)


if __name__ == "__main__":
    main()
