#!/usr/bin/env python3
"""storyboard.py                 every reel still waiting for her feedback (her inbox: has review.mp4, no notes.json sent yet)
   storyboard.py <job> [<job> ...]   just these reels        storyboard.py --all   every reel, reviewed or not
   [--port 8765] [--no-open] [--lang en]
Several reels = one batch: a queue on top (prev / next, list of all), each reel keeps its own notes.json; Send = next reel.
Her ONE feedback pass, right after the cut: play the cut, cleaned voice (voice.wav, already 1.03x), see each numbered
beat's picture in sync, hold the mic on any beat and talk (or type). "Send notes" writes jobs/<job>/notes.json:
  {"notes":[{"beat":3,"t0":..,"t1":..,"say":"..","text":".."}], "approved":[beats with no note]}
so the editing session changes and re-renders ONLY those beats (contract: skill/STORYBOARD.md).
Local only: the page is served on localhost (so the browser allows the mic); voice notes are heard by mlx-whisper on
this Mac (the same model as asr_chunks.py, run through uvx, HF offline). Nothing leaves the Mac.
Stills: one jpg per beat from review.mp4 at the beat's middle (ffmpeg), rebuilt only when review.mp4 is newer."""
from concurrent.futures import ThreadPoolExecutor
import argparse, json, mimetypes, os, re, subprocess, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
STATIC = ENGINE / "storyboard"


def job_dir(arg):
    p = Path(arg)
    if p.is_dir(): return p.resolve()
    p = ROOT / "jobs" / arg
    if p.is_dir(): return p
    sys.exit(f"storyboard: no job folder {arg!r}")


# ---------- stills ----------
def build_stills(job, beats):
    src = job / "review.mp4"
    out = job / "storyboard" / "stills"; out.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        print("storyboard: no review.mp4 yet, the page shows numbers only"); return
    todo = [b for b in beats if not ((out / f"b{b['id']:02d}.jpg").exists() and (out / f"b{b['id']:02d}.jpg").stat().st_mtime >= src.stat().st_mtime)]
    def grab(b):                                    # one fast seek per beat; 6 at once so a 10-reel inbox opens in seconds
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{(b['t0'] + b['t1']) / 2:.3f}", "-i", str(src), "-frames:v", "1",
                        "-vf", "scale=720:-2", "-q:v", "3", str(out / f"b{b['id']:02d}.jpg")], check=True)
    with ThreadPoolExecutor(6) as ex: list(ex.map(grab, todo))
    print(f"storyboard: {job.name}: stills {len(todo)} new, {len(beats) - len(todo)} cached")


# ---------- the page's data ----------
def page_data(job, j):
    caps = [w for c in j.get("captions", []) for w in c.get("words", [])]
    beats = []
    for b in j["beats"]:
        ws = [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in caps if b["t0"] - 0.01 <= w["s"] < b["t1"] - 0.01]
        beats.append({"id": b["id"], "t0": round(b["t0"], 3), "t1": round(b["t1"], 3), "say": b.get("say", ""),
                      "label": b.get("label", ""), "words": ws,
                      "still": f"/j/{job.name}/stills/b{b['id']:02d}.jpg" if (job / "storyboard/stills" / f"b{b['id']:02d}.jpg").exists() else ""})
    t = j.get("title") or {}
    name = " ".join(x for x in (t.get("l1"), t.get("l2")) if x) or job.name
    return {"job": job.name, "name": name, "duration": j.get("duration"), "beats": beats, "reviewed": reviewed(job)}


def reviewed(job):                                  # she already sent notes for this reel (once per reel is the goal)
    return (job / "notes.json").exists() or any((job / "storyboard").glob("notes.applied-*.json"))


# ---------- local Whisper (one warm process) ----------
class Ear:
    def __init__(self, lang):
        self.lang, self.p, self.lock, self.ready = lang, None, threading.Lock(), threading.Event()
        threading.Thread(target=self.start, daemon=True).start()        # load the model while she opens the page

    def start(self):
        env = {**os.environ, "HF_HUB_OFFLINE": "1"}                       # model is on disk: no network at all
        self.p = subprocess.Popen(["uvx", "--from", "mlx-whisper", "python", str(STATIC / "asr_worker.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, bufsize=1)
        line = self.p.stdout.readline()
        print("storyboard: whisper", "ready" if '"ready"' in line else f"failed: {line!r}")
        self.ready.set()

    def hear(self, wav, prompt):
        self.ready.wait(180)
        with self.lock:
            if not self.p or self.p.poll() is not None: return {"text": "", "error": "whisper not running"}
            self.p.stdin.write(json.dumps({"wav": str(wav), "prompt": prompt, "lang": self.lang}) + "\n"); self.p.stdin.flush()
            return json.loads(self.p.stdout.readline() or '{"text":"","error":"whisper died"}')


# ---------- draft (survives a reload) + notes.json ----------
class Notes:
    def __init__(self, job, beats):
        self.job, self.beats, self.lock = job, {b["id"]: b for b in beats}, threading.Lock()
        self.f = job / "storyboard" / "draft.json"
        self.d = json.loads(self.f.read_text()) if self.f.exists() else {}

    def save(self): self.f.write_text(json.dumps(self.d, indent=1, ensure_ascii=False))

    def set_text(self, beat, text):
        with self.lock: self.d.setdefault(str(beat), {})["text"] = text.strip(); self.save()

    def add_voice(self, beat, clip, heard):
        with self.lock:
            e = self.d.setdefault(str(beat), {}); e.setdefault("clips", []).append({"file": clip, "heard": heard})
            if heard: e["text"] = (e.get("text", "").rstrip() + " " + heard).strip()
            self.save(); return e.get("text", "")

    def send(self):
        with self.lock:
            notes, approved = [], []
            for i, b in sorted(self.beats.items()):
                txt = self.d.get(str(i), {}).get("text", "").strip()
                if txt: notes.append({"beat": i, "t0": round(b["t0"], 2), "t1": round(b["t1"], 2), "say": b.get("say", ""), "text": txt})
                else: approved.append(i)
            out = {"job": self.job.name, "sent": time.strftime("%Y-%m-%dT%H:%M:%S"), "notes": notes, "approved": approved}
            (self.job / "notes.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
            return out


def make_handler(jobs, ear):
    data = {"jobs": [j["data"] for j in jobs.values()]}
    html = (STATIC / "index.html").read_text().replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False))

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def send_bytes(self, body, ctype, code=200):
            self.send_response(code); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body))); self.send_header("Cache-Control", "no-store")
            self.end_headers(); self.wfile.write(body)

        def send_json(self, o, code=200): self.send_bytes(json.dumps(o, ensure_ascii=False).encode(), "application/json", code)

        def send_file(self, f):                     # with Range: <audio> needs 206 answers to seek (click a beat = jump)
            if not f.is_file(): return self.send_json({"error": "not found"}, 404)
            size, ctype = f.stat().st_size, mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            a, b = 0, size - 1
            if m and (m[1] or m[2]):
                a, b = (int(m[1]), int(m[2] or size - 1)) if m[1] else (size - int(m[2]), size - 1)
                b = min(b, size - 1)
            with open(f, "rb") as fh: fh.seek(a); body = fh.read(b - a + 1)
            self.send_response(206 if m else 200); self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes"); self.send_header("Content-Length", str(len(body)))
            if m: self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.end_headers(); self.wfile.write(body)

        def route(self):                            # /j/<job>/<rest>  ->  (job entry, rest)
            p = urlparse(self.path).path.split("/", 3)
            if len(p) == 4 and p[1] == "j" and p[2] in jobs: return jobs[p[2]], p[3]
            return None, urlparse(self.path).path

        def do_GET(self):
            jb, rest = self.route()
            if jb is None:
                if rest in ("/", "/index.html"): return self.send_bytes(html.encode(), "text/html; charset=utf-8")
                if rest.startswith("/static/"): return self.send_file(STATIC / Path(rest).name)
                return self.send_json({"error": "not found"}, 404)
            if rest == "voice.wav": return self.send_file(jb["dir"] / "voice.wav")
            if rest == "draft": return self.send_json(jb["notes"].d)
            if rest.startswith("stills/"): return self.send_file(jb["dir"] / "storyboard/stills" / Path(rest).name)
            self.send_json({"error": "not found"}, 404)

        def do_POST(self):
            jb, rest = self.route(); q = parse_qs(urlparse(self.path).query)
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if jb is None: return self.send_json({"error": "not found"}, 404)
            job, notes = jb["dir"], jb["notes"]
            if rest == "note":                      # a voice note: save it, hear it, put the words on that beat
                beat = int(q["beat"][0])
                if beat not in notes.beats: return self.send_json({"error": f"no beat {beat}"}, 400)
                ext = "wav" if body[:4] == b"RIFF" else "aiff" if body[:4] == b"FORM" else "webm"
                clips = job / "storyboard" / "notes"; clips.mkdir(parents=True, exist_ok=True)
                stem = clips / f"b{beat:02d}-{time.strftime('%H%M%S')}"
                raw, wav = stem.with_suffix("." + ext), stem.with_suffix(".16k.wav")
                raw.write_bytes(body)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-ac", "1", "-ar", "16000", str(wav)], check=True)
                t = time.time(); r = ear.hear(wav, "Notes on a video edit. " + notes.beats[beat].get("say", ""))
                wav.unlink(missing_ok=True)
                heard = r.get("text", "")
                text = notes.add_voice(beat, raw.name, heard)
                print(f"storyboard: {job.name} beat {beat} heard in {time.time() - t:.1f}s: {heard!r}")
                return self.send_json({"beat": beat, "heard": heard, "text": text, "error": r.get("error")})
            if rest == "text":                      # typed text (or an edited transcript) for one beat
                o = json.loads(body); notes.set_text(int(o["beat"]), o.get("text", "")); return self.send_json({"ok": True})
            if rest == "send":
                o = json.loads(body or b"{}")
                for k, v in (o.get("texts") or {}).items(): notes.set_text(int(k), v)
                out = notes.send(); print(f"storyboard: {job.name}/notes.json written: {len(out['notes'])} notes, {len(out['approved'])} approved")
                p = job / "notes.json"
                return self.send_json({**out, "path": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)})
            self.send_json({"error": "not found"}, 404)

    return H


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("job", nargs="*"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--port", type=int, default=8765); ap.add_argument("--no-open", action="store_true"); ap.add_argument("--lang", default="en")
    a = ap.parse_args()
    ready = [d for d in sorted((ROOT / "jobs").iterdir()) if all((d / f).exists() for f in ("job.json", "voice.wav", "review.mp4"))]
    names = a.job or [d.name for d in ready if a.all or not reviewed(d)]
    if not names: sys.exit("storyboard: no reel is waiting for feedback (every reel with a review.mp4 already has notes). --all shows them anyway.")
    jobs = {}
    for n in names:
        job = job_dir(n); j = json.loads((job / "job.json").read_text())
        build_stills(job, j["beats"])
        d = page_data(job, j); jobs[job.name] = {"dir": job, "data": d, "notes": Notes(job, d["beats"])}
    ear = Ear(a.lang)
    H = make_handler(jobs, ear)
    for port in range(a.port, a.port + 20):                              # busy (page already open)? take the next port
        try: srv = ThreadingHTTPServer(("127.0.0.1", port), H); break
        except OSError: continue
    else: sys.exit("storyboard: no free port")
    url = f"http://localhost:{port}/"
    print(f"storyboard: {len(jobs)} reel(s): " + ", ".join(f"{v['data']['name']} ({len(v['data']['beats'])} beats)" for v in jobs.values()) + f" · {url}   (Ctrl+C to stop)")
    if not a.no_open: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == "__main__":
    main()
