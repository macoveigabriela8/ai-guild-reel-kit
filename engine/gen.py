#!/usr/bin/env python3
"""gen.py: generated b-roll for one-shot reels (kie.ai), style-locked, cost-logged, capped.

One job folder = one reel. Every call appends a line to <job>/gen/gen_log.jsonl
(model, credits, $, seconds, prompt, file) and refuses to run if the reel's total
would pass the cap (default $0.50 per reel, env REEL_GEN_CAP_USD).

  python3 engine/gen.py image  --job jobs/x --name b07 --kind photo --subject "a stressed office worker ..."
  python3 engine/gen.py image  --job jobs/x --name b07 --kind me --ref face.jpg --subject "at a desk buried in papers"
  python3 engine/gen.py video  --job jobs/x --name b07v --image jobs/x/gen/b07.png --prompt "slow push-in ..."
  python3 engine/gen.py motion jobs/x/gen/b07.png jobs/x/gen/b07_push.mp4 --kind push --secs 4    (free)
  python3 engine/gen.py spent  --job jobs/x
  add --dry-run to print the request and its price without spending anything.

Rules baked in (bake-off 2026-11-19, research/gen-test/):
  * never put a hex code in a prompt: Seedream painted "63FF" on a sticky note. Say "violet".
  * always "unbranded ... no brand marks": Flux 2 put an Apple logo on a monitor.
  * images go in the 4:3 dark frame; 9:16 only for a full-screen hook.
"""
import argparse, json, mimetypes, os, pathlib, subprocess, sys, time, urllib.request, uuid

KIE = "https://api.kie.ai/api/v1/jobs"
UPLOAD = "https://kieai.redpandaai.co/api/file-stream-upload"
UA = "Mozilla/5.0 (Macintosh) reel-gen/1.0"
USD_PER_CREDIT = 0.005          # kie: 1000 credits = $5 (measured spend matches creditsConsumed)
DEFAULT_CAP_USD = float(os.environ.get("REEL_GEN_CAP_USD", "0.50"))

# ---------------- style lock (her look v2: white, premium, purple only as a small accent) ----------------
STYLE = ("Clean premium editorial look, soft diffused light, neutral white and light-grey palette, high detail, "
         "realistic materials, calm and uncluttered. The only saturated colour in the whole image is one small "
         "violet accent. Unbranded objects, plain surfaces, no text, no writing, no letters, no numbers, no logos, "
         "no brand marks, no watermark, no glow, no neon, no lens flare.")
LEADS = {
    "photo":   "Cinematic editorial photograph, shallow depth of field, 35mm film look, muted natural colours.",
    "render":  "Minimal premium 3D render, white seamless studio background, soft contact shadow, Apple keynote aesthetic.",
    "product": ("Premium product hero photograph on a light grey seamless studio surface, soft top light, gentle floor "
                "reflection, centred with generous negative space, 100mm lens."),
    "me":      ("Use the woman in the reference photo as the person in the scene: keep her exact face, her long straight "
                "brown hair and her skin tone. Cinematic editorial photograph, shallow depth of field, 35mm film look."),
}

def build_prompt(subject: str, kind: str = "photo", accent: str = "") -> str:
    """kind: photo | render | product | me. accent: the ONE small violet thing, e.g. 'a violet sticky note'."""
    if "#" in subject or "#" in accent:
        raise ValueError("no hex codes in prompts (models paint them as text); write 'violet'")
    acc = f" One small {accent}." if accent else ""
    subj = subject.strip().rstrip(".")
    return f"{LEADS[kind]} {subj[:1].upper()}{subj[1:]}.{acc} {STYLE}"

# ---------------- models (credits measured on kie 2026-11-19) ----------------
SEEDREAM_SIZE = {"4:3": "landscape_4_3", "3:4": "portrait_4_3", "16:9": "landscape_16_9",
                 "9:16": "portrait_16_9", "1:1": "square_hd"}
MODELS = {
    # images
    "zimage":     dict(kie="z-image", kind="image", credits=0.8,
                       inp=lambda p, a, r: {"prompt": p, "aspect_ratio": a}),
    "nanobanana": dict(kie="google/nano-banana", kind="image", credits=4,
                       inp=lambda p, a, r: {"prompt": p, "output_format": "png", "image_size": a}),
    "seedream4":  dict(kie="bytedance/seedream-v4-text-to-image", kind="image", credits=5,
                       inp=lambda p, a, r: {"prompt": p, "image_size": SEEDREAM_SIZE[a], "image_resolution": "1K", "max_images": 1}),
    "flux2pro":   dict(kie="flux-2/pro-text-to-image", kind="image", credits=5,
                       inp=lambda p, a, r: {"prompt": p, "aspect_ratio": a, "resolution": "1K"}),
    # images WITH a reference photo (her face, a product)
    "nanobanana-edit": dict(kie="google/nano-banana-edit", kind="image", credits=4, needs_ref=True,
                       inp=lambda p, a, r: {"prompt": p, "image_urls": r, "output_format": "png", "image_size": a}),
    "seedream4-edit":  dict(kie="bytedance/seedream-v4-edit", kind="image", credits=5, needs_ref=True,
                       inp=lambda p, a, r: {"prompt": p, "image_urls": r, "image_size": SEEDREAM_SIZE[a], "image_resolution": "1K", "max_images": 1}),
    # image -> video (hook / hero beats only)
    "hailuo-512":  dict(kie="hailuo/02-image-to-video-standard", kind="video", credits=12, needs_ref=True,
                       inp=lambda p, a, r: {"prompt": p, "image_url": r[0], "duration": "6", "resolution": "512P", "prompt_optimizer": False}),
    "seedance-lite-720": dict(kie="bytedance/v1-lite-image-to-video", kind="video", credits=22.5, needs_ref=True,
                       inp=lambda p, a, r: {"prompt": p, "image_url": r[0], "resolution": "720p", "duration": "5"}),
    "wan-turbo-720": dict(kie="wan/2-2-a14b-image-to-video-turbo", kind="video", credits=80, needs_ref=True,
                       inp=lambda p, a, r: {"prompt": p, "image_url": r[0], "resolution": "720p"}),
}

# ---------------- key + http ----------------
def kie_key() -> str:
    try:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import paths  # noqa: F401  loads the repo .env (KIE_API_KEY) into os.environ
    except Exception:
        pass
    k = os.environ.get("KIE_API_KEY", "").strip()
    if k:
        return k
    for p in (pathlib.Path.cwd() / "kie.config.json", pathlib.Path.home() / "kie.config.json"):
        if p.is_file():
            try:
                k = json.loads(p.read_text()).get("api_key", "").strip()
                if k:
                    return k
            except Exception:
                pass
    sys.exit("gen.py: no kie key. Set KIE_API_KEY or save it once with the kie_set_key tool (~/kie.config.json).")

def _req(url, payload=None, key=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                               headers={"Authorization": f"Bearer {key or kie_key()}",
                                        "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        j = json.loads(resp.read())
    if j.get("code") != 200:
        raise RuntimeError(f"kie: {j.get('msg') or j}")
    return j.get("data") or {}

def upload(path: str) -> str:
    """Local file -> kie temporary URL (kie deletes uploads after ~3 days). Stays with the same vendor
    that processes it; never use a public file host for her face."""
    p = pathlib.Path(path)
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"uploadPath\"\r\n\r\nreel-gen\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{p.name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n").encode() + p.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    r = urllib.request.Request(UPLOAD, data=body, method="POST",
                               headers={"Authorization": f"Bearer {kie_key()}", "User-Agent": UA,
                                        "Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(r, timeout=120) as resp:
        j = json.loads(resp.read())
    d = j.get("data") or {}
    url = d.get("downloadUrl") or d.get("fileUrl") or d.get("url")
    if not url:
        raise RuntimeError(f"kie upload failed: {j}")
    return url

def _download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(r, timeout=300) as resp:
        dest.write_bytes(resp.read())
    return dest

# ---------------- cost log + cap ----------------
def _log_path(job):
    return pathlib.Path(job) / "gen" / "gen_log.jsonl"

def spent(job) -> float:
    lp = _log_path(job)
    if not lp.exists():
        return 0.0
    return round(sum(json.loads(l).get("usd", 0) for l in lp.read_text().splitlines() if l.strip()), 4)

def _log(job, row):
    lp = _log_path(job)
    lp.parent.mkdir(parents=True, exist_ok=True)
    with lp.open("a") as f:
        f.write(json.dumps(row) + "\n")

# ---------------- generate ----------------
def generate(prompt, model, job, name, aspect="4:3", refs=None, cap_usd=None, dry_run=False, timeout=600, retries=1):
    """prompt + model -> <job>/gen/<name>.<ext>. refs: local paths or URLs (face, product, start frame).
    kie answers 'Internal Error' now and then (Flux 2, Seedance Lite on 2026-11-19; a failed task costs 0 credits),
    so a failure is retried `retries` times before it raises."""
    for attempt in range(retries + 1):
        try:
            return _generate_once(prompt, model, job, name, aspect, refs, cap_usd, dry_run, timeout)
        except RuntimeError as e:
            if attempt == retries:
                raise
            print(f"{e}; retrying ({attempt + 1}/{retries})", file=sys.stderr)

def _generate_once(prompt, model, job, name, aspect, refs, cap_usd, dry_run, timeout):
    m = MODELS[model]
    est = m["credits"] * USD_PER_CREDIT
    cap = DEFAULT_CAP_USD if cap_usd is None else cap_usd
    already = spent(job)
    if already + est > cap + 1e-9:
        raise SystemExit(f"gen.py: cap ${cap:.2f} for this reel: spent ${already:.3f} + ${est:.3f} would pass it. "
                         "Use image+motion, or ask her before raising REEL_GEN_CAP_USD.")
    if m.get("needs_ref") and not refs:
        raise SystemExit(f"gen.py: {model} needs --ref/--image")
    if dry_run:
        print(json.dumps({"model": m["kie"], "est_usd": est, "spent_usd": already, "cap_usd": cap,
                          "input": m["inp"](prompt, aspect, list(refs or []))}, indent=1))
        return None
    urls = [r if str(r).startswith("http") else upload(r) for r in (refs or [])]
    t0 = time.time()
    tid = _req(KIE + "/createTask", {"model": m["kie"], "input": m["inp"](prompt, aspect, urls)})["taskId"]
    delay, rec = 3, {}
    while time.time() - t0 < timeout:
        time.sleep(delay)
        rec = _req(KIE + "/recordInfo?taskId=" + tid)
        if rec.get("state") in ("success", "fail"):
            break
        delay = min(delay + 2, 10)
    secs = round(time.time() - t0, 1)
    credits = float(rec.get("creditsConsumed") or 0)
    row = dict(ts=time.strftime("%Y-%m-%d %H:%M:%S"), name=name, model=model, kie=m["kie"], task=tid,
               state=rec.get("state", "timeout"), credits=credits, usd=round(credits * USD_PER_CREDIT, 4),
               seconds=secs, aspect=aspect, prompt=prompt)
    if rec.get("state") != "success":
        row["fail"] = rec.get("failMsg") or "timeout"
        _log(job, row)
        raise RuntimeError(f"gen.py: {model} failed: {row['fail']}")
    res = rec.get("resultJson") or {}
    res = json.loads(res) if isinstance(res, str) else res
    url = (res.get("resultUrls") or res.get("result_urls") or [None])[0]
    ext = pathlib.Path(url.split("?")[0]).suffix or (".mp4" if m["kind"] == "video" else ".png")
    out = _download(url, pathlib.Path(job) / "gen" / f"{name}{ext}")
    row["file"] = str(out)
    _log(job, row)
    print(f"{out}  {model}  {credits} cr = ${row['usd']:.3f}  {secs}s  (reel total ${spent(job):.3f} / cap ${cap:.2f})")
    return out

# ---------------- free motion (the default for stills) ----------------
def motion(still, out, kind="push", secs=4.0, size=(1176, 882), fps=30, amount=0.08):
    """Engine-style camera move on a still, $0. kind: push (slow push-in, ease in-out) | drift (slow pan right).
    Upscales 4x before zoompan so the move has no 1-px stair-step jitter."""
    W, H = size
    N = int(round(secs * fps))
    e = f"(0.5-0.5*cos(PI*on/{N - 1}))"                       # ease in-out 0->1
    if kind == "push":
        z, x, y = f"1+{amount}*{e}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif kind == "drift":
        z, x, y = f"{1 + amount}", f"(iw-iw/zoom)*{e}", "ih/2-(ih/zoom/2)"
    else:
        raise ValueError("kind: push | drift")
    vf = (f"scale={W * 4}:{H * 4}:force_original_aspect_ratio=increase,crop={W * 4}:{H * 4},"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={N}:s={W}x{H}:fps={fps},format=yuv420p")
    pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-vf", vf, "-frames:v", str(N),
                    "-c:v", "libx264", "-crf", "16", "-preset", "medium", str(out)], check=True)
    return out

# ---------------- cli ----------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("image"); v = sub.add_parser("video"); mo = sub.add_parser("motion"); s = sub.add_parser("spent")
    for p in (g, v):
        p.add_argument("--job", required=True); p.add_argument("--name", required=True)
        p.add_argument("--aspect", default="4:3"); p.add_argument("--cap", type=float)
        p.add_argument("--dry-run", action="store_true")
    g.add_argument("--model", default="zimage", choices=[k for k, m in MODELS.items() if m["kind"] == "image"])
    g.add_argument("--kind", default="photo", choices=list(LEADS)); g.add_argument("--subject")
    g.add_argument("--accent", default=""); g.add_argument("--prompt", help="raw prompt (skips the style lock)")
    g.add_argument("--ref", action="append", default=[])
    v.add_argument("--model", default="hailuo-512", choices=[k for k, m in MODELS.items() if m["kind"] == "video"])
    v.add_argument("--image", required=True); v.add_argument("--prompt", required=True)
    mo.add_argument("still"); mo.add_argument("out"); mo.add_argument("--kind", default="push")
    mo.add_argument("--secs", type=float, default=4.0)
    s.add_argument("--job", required=True)
    a = ap.parse_args()
    if a.cmd == "spent":
        print(f"${spent(a.job):.3f}"); return
    if a.cmd == "motion":
        print(motion(a.still, a.out, a.kind, a.secs)); return
    if a.cmd == "image":
        model = a.model
        if a.kind == "me" and not MODELS[model].get("needs_ref"):
            model = "nanobanana-edit"
        prompt = a.prompt or build_prompt(a.subject, a.kind, a.accent)
        generate(prompt, model, a.job, a.name, a.aspect, a.ref, a.cap, a.dry_run)
    else:
        generate(a.prompt, a.model, a.job, a.name, a.aspect, [a.image], a.cap, a.dry_run)

if __name__ == "__main__":
    main()
