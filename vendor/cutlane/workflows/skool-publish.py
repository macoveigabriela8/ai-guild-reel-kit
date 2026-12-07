#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright==1.64.0", "pillow", "numpy", "python-docx"]
# ///
"""skool-publish.py — a finished Skool video goes from ~/Downloads to the lesson page with no clicks.

  uv run workflows/skool-publish.py <final.mp4> --title "<lesson title>" [--lesson "<Skool lesson name>"] [--job projects/<job>]
         [--thumb <jpg> | --auto-thumb [--thumb-style brand|frame]] [--login] [--loom-url <share url>] [--no-skool] [--fix-transcript] [--out <dir>]

Steps, each NAMED (a failure stops there, leaves the file in ~/Downloads untouched and prints one JSON line with "step"):
  login       the persistent browser profile ~/.cache/video-editor/publish-profile. The first run opens a visible window where she signs in
              to Loom and Skool ONCE (a notification says so); every later run is headless. `--login` does only this.
  loom        open her folder -> Upload -> the file -> wait until Loom has processed it (oEmbed answers with a duration) -> set the title ->
              custom thumbnail (--thumb, or --auto-thumb: her AI Guild brand card AS IS; --thumb-style brand-title adds the title, frame = her best frame + the title) -> the share link.
              GATE: Loom's duration within 1 s of the file's.
  transcript  (soft, --fix-transcript) Loom's transcript is aligned against the job's own transcript + read-back (workflows/loom_align.py) and
              every agreed mishear (brand names, numbers, misheard words, a dropped clause) is corrected in Loom's «Correct» editor, then
              re-read and diffed: <out>/transcript-fix/transcript-fix.{json,md}. Bounded (3 min), never a failure. Needs --job for the references.
              The product names she says (n8n, ChatGPT, Claude, Gmail, Google Sheets, OAuth, API, Skool: 'auto' + 'phrases' in
              transcript-corrections.json) are always corrected. Before it: the transcript language must read English (else English +
              Regenerate), and her own player speed is set to 1× (Loom has no per-video default: a viewer's speed is theirs).
  skool       the classroom -> module "(Draft) n8n accelerator" -> the lesson named --lesson (default: the title; created as a Draft when
              missing) -> Add video -> the Loom link -> save. GATE: the lesson page embeds that Loom id.
Nothing is made public: the module is a Draft, and no publish / un-draft control is ever touched (her rule: ask before anything public).

Diagnostics: every step writes `<out>/<step>-<moment>.png` + `.aria.txt` (the page as the accessibility tree) before it acts, so a changed
site is read from the files, not by watching. The result is also written to `<out>/publish.json`.
"""
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILE = Path.home() / ".cache/video-editor/publish-profile"
LOOM_FOLDER = os.environ.get("LOOM_FOLDER", "https://www.loom.com/looms/videos/AI-Guild-n8n-accelerator-813105ed85904396b334e24c26027dab")
# AI for media lessons (2026-10-24): LOOM_FOLDER=https://www.loom.com/looms/videos/AI-for-media-cdc06c87b73f4c8eba2f4dd78bc203b6 SKOOL_MODULE="(Draft) AI for media"
SKOOL_CLASSROOM = "https://www.skool.com/aiguild/classroom/44756b7a"
SKOOL_MODULE = os.environ.get("SKOOL_MODULE", "(Draft) n8n accelerator")     # another module: SKOOL_MODULE="(Draft) AI for media" (2026-10-24)
CHROME = Path("/Applications/Google Chrome.app")
LOOM_ID = re.compile(r"loom\.com/(?:share|embed)/([0-9a-f]{32})")
NET_ERR = re.compile(r"net::ERR_[A-Z_]+|ECONNRESET|ECONNREFUSED|ETIMEDOUT|socket hang up")   # a network blip, never a page or logic problem
LOGIN_WAIT_S = 15 * 60


class Step(Exception):
    """a named failure: which step, and why"""
    def __init__(self, step, why):
        super().__init__(why); self.step, self.why = step, why


def job_status(job, text, sound=False):
    """a line on the run's own STATUS.txt (+ /tmp/skool-status.txt, the latest job), the file the menu-bar item reads; the Loom finish pass writes
    its steps there and the final DONE / STOPPED (her 2026-10-23: «done only after all steps are complete»). sound = Hero: finished or stuck only."""
    try:
        line = time.strftime("%H:%M:%S") + "  " + text
        for f in (Path(job) / "STATUS.txt", Path("/tmp/skool-status.txt")):
            old = f.read_text().splitlines() if f.exists() and f.name == "STATUS.txt" else []
            f.write_text("\n".join((old + [line])[-40:]) + "\n")
    except Exception:
        pass
    if sound:
        subprocess.Popen(["afplay", "/System/Library/Sounds/Hero.aiff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def notify(title, text):
    """needs her (a sign-in): the one publish banner, with the hook sound (her 2026-10-16: sounds only when finished or blocked)"""
    subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title}"'], capture_output=True)
    subprocess.Popen(["afplay", "/System/Library/Sounds/Hero.aiff"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
    return float(out.strip() or 0)


def slug(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-") or "lesson"


# ------------------------------------------------------------------ browser
class Site:
    """one persistent-profile browser, snapshots, the small waits every step needs"""

    def __init__(self, out, headed=False):
        from playwright.sync_api import sync_playwright
        self.out = Path(out); self.out.mkdir(parents=True, exist_ok=True)
        self.pw = sync_playwright().start()
        self.headed = headed
        self.ctx = self._launch(headed)
        self.n = 0
        self.log_lines = []

    def _launch(self, headed):
        PROFILE.mkdir(parents=True, exist_ok=True)
        kw = dict(user_data_dir=str(PROFILE), headless=not headed, viewport={"width": 1440, "height": 900}, accept_downloads=False,
                  args=["--disable-blink-features=AutomationControlled"], ignore_default_args=["--enable-automation"])
        if CHROME.exists():
            kw["channel"] = "chrome"                 # her real Chrome: Google's login refuses a bare automated Chromium
        ctx = self.pw.chromium.launch_persistent_context(**kw)
        ctx.set_default_timeout(20_000)
        try:
            ctx.on("requestfinished", self._record_api)
        except Exception:
            pass
        return ctx

    def _record_api(self, req):
        """her idea 2026-10-17 («Loom shows its API calls in the network tab: use that endpoint instead of the slow browser»): PASSIVE recorder. Every
        write call (POST/PUT/PATCH/DELETE) and every GraphQL call to Loom or Skool the browser makes is logged to <out>/api-calls.jsonl (method, URL,
        GraphQL operation name, the body up to 4 KB, the status). No headers and no cookies are written. Its only use: find the endpoint behind
        each click (the transcript correction above all) so a later version can make that one call instead of clicking word by word."""
        try:
            url = req.url
            if not re.search(r"(loom\.com|skool\.com)", url) or re.search(r"\.(js|css|png|jpe?g|svg|woff2?|mp4|m3u8|ts)(\?|$)", url):
                return
            if req.method == "GET" and "graphql" not in url and not re.search(r"transcri|caption|\.vtt|\.srt", url, re.I):
                return                                   # a GET is logged only when it is GraphQL or fetches a transcript / captions (Loom serves the transcript text outside GraphQL)
            body = req.post_data or ""
            op = None
            try:
                j = json.loads(body) if body else None
                op = [x.get("operationName") for x in j] if isinstance(j, list) else (j or {}).get("operationName")
            except Exception:
                pass
            with open(self.out / "api-calls.jsonl", "a", encoding="utf-8") as f:            # no response() call here: a protocol round-trip inside a sync event handler can stall the step
                f.write(json.dumps({"t": round(time.time(), 2), "method": req.method, "url": url.split("#")[0][:300], "op": op,
                                    "body": body[:4000]}, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def relaunch(self, headed):
        self.ctx.close(); self.headed = headed; self.ctx = self._launch(headed)

    def page(self):
        """a new tab whose goto / reload RETRY a network error (2026-10-17 live run: one «net::ERR_CONNECTION_REFUSED» on skool.com ended the whole
        publish after Loom was done): up to 4 tries, 5 / 15 / 30 s apart; any other error is raised at once, as before"""
        pg = self.ctx.new_page()
        for name in ("goto", "reload"):
            orig = getattr(pg, name)

            def retrying(*a, _orig=orig, _name=name, **kw):
                for k, wait in enumerate((5, 15, 30, None)):
                    try:
                        return _orig(*a, **kw)
                    except Exception as e:
                        if wait is None or not NET_ERR.search(str(e)):
                            raise
                        self.log(f"network: {_name} failed ({NET_ERR.search(str(e)).group(0)}), retry {k + 1} in {wait} s")
                        time.sleep(wait)
            setattr(pg, name, retrying)
        return pg

    def close(self):
        try:
            self.ctx.close()
        finally:
            self.pw.stop()

    def log(self, s):
        self.log_lines.append(s); print(f"  {s}", flush=True)

    def snap(self, page, step, moment):
        self.n += 1
        base = self.out / f"{self.n:02d}-{step}-{moment}"
        try:
            page.screenshot(path=str(base.with_suffix(".png")), full_page=False)
            (base.with_suffix(".aria.txt")).write_text(page.locator("body").aria_snapshot(), encoding="utf-8")
        except Exception as e:            # a snapshot never fails a step
            (base.with_suffix(".err.txt")).write_text(str(e))
        return base


def settle(page, ms=1500):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=15_000)
    except Exception:
        pass
    page.wait_for_timeout(ms)


def first_visible(page, cands, timeout_ms=8000):
    """the first candidate locator (a selector string or a callable page -> locator) that is visible, else None"""
    end = time.time() + timeout_ms / 1000
    while True:
        for c in cands:
            try:
                loc = (c(page) if callable(c) else page.locator(c)).first
                if loc.is_visible():
                    return loc
            except Exception:
                pass
        if time.time() > end:
            return None
        page.wait_for_timeout(250)


# ------------------------------------------------------------------ login
def loom_signed_in(page):
    page.goto(LOOM_FOLDER, wait_until="domcontentloaded"); settle(page, 2000)
    return not re.search(r"loom\.com/(login|signup)", page.url)


def skool_signed_in(page):
    page.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(page, 2000)
    if "/classroom/" not in page.url:
        return False
    try:
        return not page.get_by_role("link", name=re.compile(r"^log ?in$", re.I)).first.is_visible()
    except Exception:
        return True


def ensure_login(site, need_loom=True, need_skool=True):
    """both sites signed in, in the persistent profile; the first time a visible window and a notification, then a wait for her"""
    p = site.page()
    ok_loom = (not need_loom) or loom_signed_in(p)
    ok_skool = (not need_skool) or skool_signed_in(p)
    p.close()
    if ok_loom and ok_skool:
        return False
    missing = [n for n, ok in (("Loom", ok_loom), ("Skool", ok_skool)) if not ok]
    if not site.headed:
        site.relaunch(headed=True)
    tabs = {}
    for name in missing:
        t = site.page()
        t.goto(LOOM_FOLDER if name == "Loom" else SKOOL_CLASSROOM, wait_until="domcontentloaded")
        tabs[name] = t
    try:
        tabs[missing[0]].bring_to_front()
    except Exception:
        pass
    msg = f"Sign in to {' and '.join(missing)} in the window that just opened (once; the next runs are silent)."
    notify("Edit for Skool: one sign-in needed", msg); print("⏳ " + msg, flush=True)
    end = time.time() + LOGIN_WAIT_S
    while time.time() < end and tabs:
        for name, t in list(tabs.items()):
            try:
                u = t.url
            except Exception:
                tabs.pop(name); continue
            done = ("/looms/videos/" in u) if name == "Loom" else ("skool.com/aiguild" in u and "/login" not in u and "/about" not in u)
            if done:
                site.log(f"login: {name} signed in"); tabs.pop(name)
                try:
                    t.close()
                except Exception:
                    pass
        time.sleep(2)
    if tabs:
        raise Step("login", f"not signed in to {', '.join(tabs)} after {LOGIN_WAIT_S // 60} min")
    # verify once more from scratch (a redirect is not a session)
    p = site.page()
    bad = [n for n, need, fn in (("Loom", need_loom, loom_signed_in), ("Skool", need_skool, skool_signed_in)) if need and not fn(p)]
    p.close()
    if bad:
        raise Step("login", f"{', '.join(bad)}: the page still asks for a login")
    return True


# ------------------------------------------------------------------ Loom
def oembed(page, share_url):
    try:
        r = page.request.get("https://www.loom.com/v1/oembed", params={"url": share_url, "format": "json"}, timeout=15_000)
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


LOOM_STATE = [None]                    # Path of this job's loom-state.json (set in main): survives publish.json being overwritten by every run


def file_fingerprint(video):
    """size + duration + sha1 of the first and last MB: the same finished file gives the same value, any re-cut or re-encode does not"""
    import hashlib
    p = Path(video); n = p.stat().st_size; h = hashlib.sha1()
    with open(p, "rb") as f:
        h.update(f.read(1 << 20)); f.seek(max(0, n - (1 << 20))); h.update(f.read(1 << 20))
    return f"{n}:{duration(p):.2f}:{h.hexdigest()[:16]}"


def loom_state_read():
    try:
        return json.loads(LOOM_STATE[0].read_text()) if LOOM_STATE[0] and LOOM_STATE[0].exists() else {}
    except Exception:
        return {}


def loom_state_write(vid, video):
    if LOOM_STATE[0]:
        LOOM_STATE[0].write_text(json.dumps({"loom_id": vid, "loom_url": f"https://www.loom.com/share/{vid}", "fingerprint": file_fingerprint(video), "t": time.strftime("%F %T")}, indent=1))


def loom_plan(video, out, exists=None):
    """-> (reuse_id | None, stale_url | None). Same file as an earlier upload of this job and that Loom still exists: REUSE it (no second upload).
    A different file (a re-cut) or a legacy publish.json without a fingerprint: Loom's UI has no «replace video» for an uploaded file (checked 2026-10-24: the
    share page's menu offers rename / thumbnail / delete only), so a new upload happens and the old Loom is NAMED as stale for her to delete; never deleted here"""
    exists = exists or loom_exists
    st = loom_state_read()
    if not st.get("loom_id"):
        try:
            old = json.loads((Path(out) / "publish.json").read_text()).get("loom_id")
        except Exception:
            old = None
        st = {"loom_id": old} if old else {}
    if not st.get("loom_id") or not exists(f"https://www.loom.com/share/{st['loom_id']}"):
        return None, None
    if st.get("fingerprint") and st["fingerprint"] == file_fingerprint(video):
        return st["loom_id"], None
    return None, f"https://www.loom.com/share/{st['loom_id']}"


def loom_upload(site, video, title, thumb, fix_transcript, warnings, job=None):
    """the folder page's «New video» listbox -> «Upload a video» -> the Uppy dashboard's hidden file input -> its «Upload 1 file» button
    (measured 2026-10-15: a 77 MB file was accepted in 36 s; Loom opens the new share page in a second tab). A hidden input alone
    adds the file but never starts the upload: the Uppy button must be pressed."""
    page = site.page(); page.set_default_timeout(20_000)
    page.goto(LOOM_FOLDER, wait_until="domcontentloaded"); settle(page, 3000)
    site.snap(page, "loom", "folder")
    known = set(LOOM_ID.findall(page.content()))
    size_mb = Path(video).stat().st_size / 1e6
    nv = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^new video$", re.I))], 10_000)
    if nv is None:
        raise Step("loom", "no «New video» button on the folder page (see loom-folder)")
    nv.click(); page.wait_for_timeout(1000)
    opt = first_visible(page, [lambda p: p.get_by_role("option", name=re.compile(r"upload a video", re.I)),
                               lambda p: p.get_by_role("menuitem", name=re.compile(r"upload a video", re.I)),
                               lambda p: p.get_by_text(re.compile(r"^upload a video$", re.I))], 5000)
    if opt is None:
        site.snap(page, "loom", "no-upload-option")
        raise Step("loom", "the «New video» menu has no «Upload a video» entry (see loom-no-upload-option)")
    try:
        with page.expect_file_chooser(timeout=4000) as fc:
            opt.click()
        fc.value.set_files(str(video)); site.log("loom: file handed to the Upload a video chooser")
    except Exception:
        inp = page.locator('input.uppy-Dashboard-input:not([webkitdirectory]), input[type="file"]:not([webkitdirectory])')
        if not inp.count():
            site.snap(page, "loom", "no-file-input")
            raise Step("loom", "no file input after «Upload a video» (see loom-no-file-input)")
        inp.first.set_input_files(str(video)); site.log("loom: file added to the uploader")
    page.wait_for_timeout(2500); site.snap(page, "loom", "added")
    go = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^upload \d+ files?$", re.I)), ".uppy-StatusBar-actionBtn--upload"], 8000)
    if go is None:
        site.snap(page, "loom", "no-upload-button")
        raise Step("loom", "the uploader shows no «Upload 1 file» button (see loom-no-upload-button)")
    go.click(); site.log("loom: upload started")
    budget = 300 + size_mb * 3                       # 5 min + 1 min per 20 MB
    end = time.time() + budget; vid = None; t0 = time.time(); last_snap = 0
    while time.time() < end and not vid:
        ids = set(LOOM_ID.findall(page.content())) - known
        for pg in site.ctx.pages:
            m = LOOM_ID.search(pg.url)
            if m and m.group(1) not in known:
                ids.add(m.group(1))
        if ids:
            vid = sorted(ids)[0]; break
        if time.time() - last_snap > 60:
            site.snap(page, "loom", f"uploading-{int(time.time() - t0)}s"); last_snap = time.time()
        page.wait_for_timeout(3000)
    if not vid:
        site.snap(page, "loom", "upload-timeout")
        raise Step("loom", f"no new video appeared within {budget / 60:.0f} min after the upload of {Path(video).name} started")
    site.log(f"loom: upload accepted -> https://www.loom.com/share/{vid} ({time.time() - t0:.0f} s)")
    loom_state_write(vid, video)                      # written at once: a later failure (Skool, transcript) must not make the next run upload the same file again
    for pg in list(site.ctx.pages):
        if pg is not page:
            try:
                pg.close()
            except Exception:
                pass
    res = loom_finish(site, page, vid, video, title, thumb, fix_transcript, warnings, job)
    page.close()
    return res


def loom_finish(site, page, vid, video, title, thumb, fix_transcript, warnings, job=None):
    """after the upload (or on an existing video): processing wait + duration gate, the title, the thumbnail, the transcript pass"""
    share = f"https://www.loom.com/share/{vid}"
    end = time.time() + 15 * 60; info = None
    while time.time() < end:
        info = oembed(page, share)
        if info and float(info.get("duration") or 0) > 0:
            break
        page.wait_for_timeout(10_000)
    if not info or not float(info.get("duration") or 0):
        raise Step("loom", f"{share}: Loom has not finished processing after 15 min (no duration from oEmbed)")
    loom_s = float(info["duration"]); file_s = duration(video)
    if abs(loom_s - file_s) > 1.0:
        raise Step("loom", f"{share}: Loom reports {loom_s:.1f} s, the file is {file_s:.1f} s (gate: within 1 s)")
    site.log(f"loom: processed, {loom_s:.1f} s (file {file_s:.1f} s) ✓")
    page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)
    site.snap(page, "loom", "share-page")
    set_ok = loom_set_title(site, page, title)
    if not set_ok:                                              # one retry: on 2026-10-16 the first attempt missed once and a second run set it at once
        page.goto(share, wait_until="domcontentloaded"); settle(page, 4000)
        set_ok = loom_set_title(site, page, title)
    if not set_ok:
        warnings.append(f"loom: the title could not be set to «{title}» (the video keeps its file name); see the loom snapshots")
    else:
        site.log(f"loom: title set to «{title}»")
    thumb_ok = None
    if thumb:
        thumb_ok = loom_thumbnail_robust(site, page, share, thumb, warnings)
    return {"loom_id": vid, "loom_url": share, "loom_s": loom_s, "file_s": file_s, "title_set": set_ok, "thumb_ok": thumb_ok}


def loom_thumb_is_custom(site, page):
    """True / False / None (not readable): the share page's Settings -> «Video thumbnail» row shows Remove when a custom thumbnail is set"""
    tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"settings", re.I))], 20_000)
    if tab is None:
        return None
    tab.click(); page.wait_for_timeout(2000)
    row = first_visible(page, [lambda p: p.get_by_text("Video thumbnail", exact=True)], 15_000)
    if row is None:
        return None
    cont = row.locator("xpath=ancestor::*[.//button][1]")
    return cont.get_by_role("button", name=re.compile(r"^remove$", re.I)).count() > 0


def loom_thumbnail_robust(site, page, share, thumb, warnings, attempts=3):
    """her 2026-10-16: «thumbnail failed» twice (the page was not ready, the Settings tab / row not rendered yet). Each attempt reloads the share page and
    waits for the controls (20 s grace growing per try); the proof is the row reading Remove after a reload. False = still not set: the caller marks it PENDING
    and the background finisher keeps trying (3 tries, 5 min apart) before anything is reported."""
    last = ""
    for k in range(1, attempts + 1):
        try:
            page.goto(share, wait_until="domcontentloaded"); settle(page, 3000 + 2000 * k)
            if loom_set_thumbnail(site, page, thumb):
                site.log(f"loom: custom thumbnail set and proved ({Path(thumb).name}), attempt {k}")
                return True
            last = "control not found"
        except Exception as e:
            last = str(e)[:100]
        site.log(f"loom: thumbnail attempt {k} failed ({last})")
        page.wait_for_timeout(15_000 * k)
    warnings.append(f"loom: the custom thumbnail is not set yet ({last}); it is retried in the background")
    return False


def loom_set_title(site, page, title):
    """Loom's share page has a «Rename video: <old>» button; it focuses a text input holding the title (seen 2026-10-15)"""
    btn = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^rename video", re.I))], 30_000)
    if btn is None:                                                  # a just-processed video renders its title bar late (25-min file, 2026-10-15)
        page.reload(wait_until="domcontentloaded"); settle(page, 3000)
        btn = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^rename video", re.I))], 20_000)
    if btn is None:
        site.log("loom: no Rename button on the share page"); return False
    btn.click(); page.wait_for_timeout(800)
    box = first_visible(page, ['input:focus', 'textarea:focus', 'input[type="text"]'], 4000)
    if box is None:
        site.snap(page, "loom", "rename-no-input"); return False
    box.fill(title); page.keyboard.press("Enter"); page.wait_for_timeout(1500)
    site.snap(page, "loom", "title-typed")
    return loom_title_is(site, page, title)


def loom_title_is(site, page, title):
    page.reload(wait_until="domcontentloaded"); settle(page, 2500)
    try:
        if page.get_by_role("button", name=re.compile(r"^rename video", re.I)).first.get_attribute("aria-label").split(":", 1)[1].strip() == title:
            return True
    except Exception:
        pass
    try:
        if page.get_by_role("heading", level=1).first.inner_text().strip() == title:
            return True
    except Exception:
        pass
    info = oembed(page, page.url.split("?")[0])
    return bool(info and (info.get("title") or "").strip() == title)


def loom_set_thumbnail(site, page, thumb):
    """share page -> Settings tab -> «Video thumbnail» row -> Add -> a «Change Thumbnail» panel -> Browse (file chooser) -> Save
    (seen 2026-10-15; a video with a custom thumbnail shows Remove instead of Add). Proof: the row says Remove afterwards."""
    tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"settings", re.I))], 6000)
    if tab is None:
        site.log("loom: no Settings tab"); return False
    tab.click(); page.wait_for_timeout(2000)
    row = first_visible(page, [lambda p: p.get_by_text("Video thumbnail", exact=True)], 6000)
    if row is None:
        site.snap(page, "loom", "thumb-no-row"); return False
    cont = row.locator("xpath=ancestor::*[.//button][1]")
    if cont.get_by_role("button", name=re.compile(r"^remove$", re.I)).count():
        cont.get_by_role("button", name=re.compile(r"^remove$", re.I)).first.click(); page.wait_for_timeout(2000)
        cont = page.get_by_text("Video thumbnail", exact=True).first.locator("xpath=ancestor::*[.//button][1]")
    add = cont.get_by_role("button", name=re.compile(r"^(add|change|edit|upload)$", re.I))
    if not add.count():
        site.snap(page, "loom", "thumb-no-add"); return False
    add.first.click(); page.wait_for_timeout(1500); site.snap(page, "loom", "thumb-panel")
    zone = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^browse$", re.I)),
                                lambda p: p.get_by_text(re.compile(r"drag and drop to upload", re.I))], 5000)
    if zone is None:
        site.snap(page, "loom", "thumb-no-zone"); return False
    try:
        with page.expect_file_chooser(timeout=5000) as fc:
            zone.click()
        fc.value.set_files(str(thumb))
    except Exception:
        page.wait_for_timeout(1000); site.snap(page, "loom", "thumb-after-zone")
        # since 2026-10-23 the panel's Browse opens a modal «Upload thumbnail» over it: the panel's own Browse sits under the overlay
        # (a click on it timed out 3 times, her «thubnail failed»), so everything after this point is scoped to the modal when it is there
        dlg = page.get_by_role("dialog", name=re.compile(r"upload thumbnail", re.I))
        scope = dlg.first if dlg.count() else page
        browse = first_visible(scope, [lambda p: p.get_by_role("button", name=re.compile(r"^browse$", re.I))], 4000)
        if browse is None:
            inp = scope.locator('input[type="file"][accept*="image"], input[type="file"]:not([webkitdirectory])')
            if not inp.count():
                return False
            inp.last.set_input_files(str(thumb))
        else:
            with page.expect_file_chooser(timeout=6000) as fc:
                browse.click()
            fc.value.set_files(str(thumb))
    page.wait_for_timeout(3500); site.snap(page, "loom", "thumb-chosen")
    save = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^save$", re.I)),
                                lambda p: p.get_by_role("dialog").get_by_role("button", name=re.compile(r"^(upload|done|apply|set thumbnail)$", re.I))], 8000)
    if save is None:
        site.snap(page, "loom", "thumb-no-save"); return False
    save.click(); page.wait_for_timeout(4000); site.snap(page, "loom", "thumb-saved")
    page.reload(wait_until="domcontentloaded"); settle(page, 3000)
    page.get_by_role("tab", name=re.compile(r"settings", re.I)).first.click(); page.wait_for_timeout(2000)
    cont = page.get_by_text("Video thumbnail", exact=True).first.locator("xpath=ancestor::*[.//button][1]")
    ok = cont.get_by_role("button", name=re.compile(r"^remove$", re.I)).count() > 0
    site.snap(page, "loom", "thumb-proof")
    return ok


def load_corrections():
    p = Path(os.environ.get("TRANSCRIPT_CORRECTIONS", ROOT / "transcript-corrections.json"))
    try:
        return json.load(open(p))["auto"]
    except Exception:
        return {}


RECOMMEND_SPEED = os.environ.get("LOOM_SPEED", "1.2")    # the speed Loom suggests to every viewer of her lessons (her rule 2026-10-23); LOOM_SPEED=1 for a lesson
                                                         # she wants at 1x (her 2026-10-28: the AI-voiced CapCut + Sound effects lessons)
RECOMMEND_SPEED_RE = r"^" + re.escape(RECOMMEND_SPEED) + r"\s*[x×]$"


def loom_audience(site, page, warnings):
    """her rules 2026-10-15 («transcript on loom must be on», «playback speed 1x»): the share page's Settings -> Audience tab (seen
    2026-10-15) holds the per-video switches: checkbox «Transcript» (allow viewers to access the transcript), checkbox «Turn on captions»
    (closed captions for viewers), «Add stylized captions» and the menu «Recommend a playback speed» (None / 1× / ...). Transcript and stylized
    captions are turned ON, the plain captions OFF (two caption layers at once = her «2 x captions»), and the
    recommendation set to 1.2× (her rule 2026-10-23: «playback speed by default 1.2 from now on», replacing «1x» of 2026-10-15; Loom offers
    0.8 / 1 / 1.2 / 1.5 / 1.7 / 2 / 2.5, no 1.1); proven by a reload + readback. Soft."""
    res = {"status": "", "transcript": None, "captions": None, "stylized": None, "speed": None, "changed": []}
    def open_tab():
        t = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"^settings", re.I))], 8000)
        if t is None:
            return False
        t.click(); page.wait_for_timeout(1500)
        a = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"^audience", re.I))], 6000)
        if a is None:
            return False
        a.click(); page.wait_for_timeout(1500)
        return True
    def read():
        out = {}
        for key, name in (("transcript", "Transcript"), ("captions", "Turn on captions"), ("stylized", "Add stylized captions")):
            cb = page.get_by_role("checkbox", name=name, exact=True)
            out[key] = cb.first.is_checked() if cb.count() else None
        sp = page.get_by_role("button", name=re.compile(r"^recommend a playback speed", re.I))
        out["speed"] = sp.first.inner_text().strip() if sp.count() else None
        return out
    try:
        if not open_tab():
            res["status"] = "no Settings/Audience tab"; return res
        site.snap(page, "loom", "audience")
        st = read()
        WANT = {"transcript": True, "captions": False, "stylized": True}        # ONE caption on screen: the stylized one; the plain «Turn on captions» is OFF (her 2026-10-16: «sometimes I see 2 x captions»)
        for key, name in (("transcript", "Transcript"), ("captions", "Turn on captions"), ("stylized", "Add stylized captions")):
            if st.get(key) is not None and st.get(key) != WANT[key]:
                page.get_by_role("checkbox", name=name, exact=True).first.click(force=True); page.wait_for_timeout(1200)
                res["changed"].append(f"{name} {'on' if WANT[key] else 'off'}")
        if st.get("speed") is not None and not re.match(RECOMMEND_SPEED_RE, st["speed"]):
            sp = page.get_by_role("button", name=re.compile(r"^recommend a playback speed", re.I)).first
            sp.click(); page.wait_for_timeout(1000); site.snap(page, "loom", "audience-speed-menu")
            opt = first_visible(page, [lambda p: p.get_by_role("option", name=re.compile(RECOMMEND_SPEED_RE)),       # the menu says «1.2x» (2026-10-23)
                                       lambda p: p.get_by_role("menuitem", name=re.compile(RECOMMEND_SPEED_RE)),
                                       lambda p: p.get_by_role("menuitemradio", name=re.compile(RECOMMEND_SPEED_RE))], 4000)
            if opt is not None:
                opt.click(); page.wait_for_timeout(1200); res["changed"].append(f"Recommend a playback speed = {RECOMMEND_SPEED}×")
            else:
                page.keyboard.press("Escape"); res["speed_menu"] = f"no {RECOMMEND_SPEED}× entry"
        page.reload(wait_until="domcontentloaded"); settle(page, 3000)
        if open_tab():
            after = read(); res.update({k: after[k] for k in ("transcript", "captions", "stylized", "speed")})
            site.snap(page, "loom", "audience-proof")
        ok = res["transcript"] is True and res["captions"] is not True and res.get("stylized") is not False and (res["speed"] is None or bool(re.match(RECOMMEND_SPEED_RE, res["speed"])))
        res["status"] = "ok" if ok else "not as asked"
        site.log(f"loom: audience settings: transcript {'on' if res['transcript'] else 'OFF'}, captions {'on' if res['captions'] else 'OFF'}, stylized {'on' if res.get('stylized') else 'OFF'}, recommended speed {res['speed']}"
                 + (f" (changed: {', '.join(res['changed'])})" if res["changed"] else ""))
        if not ok:
            warnings.append(f"loom: audience settings not as asked after the pass: transcript {res['transcript']}, captions {res['captions']}, speed {res['speed']}")
    except Exception as e:
        res["status"] = f"failed: {str(e)[:120]}"; warnings.append(f"loom: audience-settings step failed: {str(e)[:120]}")
    return res


def loom_exists(share):
    """False only when Loom's public oEmbed answers 404 for the share link (a deleted video); True on any other answer (network trouble never blocks).
    2026-10-17: a deleted Loom made the transcript pass wait its full 900 s for a transcript that could never come."""
    import urllib.request, urllib.error, urllib.parse
    try:
        urllib.request.urlopen("https://www.loom.com/v1/oembed?url=" + urllib.parse.quote(share.split("?")[0], safe=""), timeout=15).read(1)
        return True
    except urllib.error.HTTPError as e:
        return e.code != 404
    except Exception:
        return True


def loom_transcript_pass(site, share, job, warnings, video_s=0):
    """her three Loom rules + the word corrections, on their own page AFTER the Skool step (a long transcript never delays the lesson):
    the player speed, the transcript wait, the language check, then the corrections with a budget that grows with the video
    (3 min + 15 s per minute of video, at most 15 min)."""
    page = site.page(); res = {"audience": None, "speed": None, "language": None, "transcript": None}
    if not loom_exists(share):
        warnings.append(f"loom: {share.split('?')[0]} no longer exists (deleted?): the transcript pass is skipped, nothing waited for")
        site.log("loom: video not found, transcript pass skipped")
        res["transcript"] = {"status": "video not found", "clean": True, "passes": []}
        try:
            page.close()
        except Exception:
            pass
        return res
    try:
        page.goto(share, wait_until="domcontentloaded"); settle(page, 4000)
        res["audience"] = loom_audience(site, page, warnings)        # transcript + captions on for viewers, recommended speed 1×
        page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)
        try:
            res["speed"] = loom_playback_speed(site, page, warnings)
        except Exception as e:
            warnings.append(f"loom: playback-speed check failed: {str(e)[:160]}")
        if loom_wait_transcript(site, page, warnings):
            try:
                res["language"] = loom_transcript_language(site, page, warnings)      # first: a regeneration would wipe the corrections
            except Exception as e:
                warnings.append(f"loom: transcript-language check failed: {str(e)[:160]}")
            if not (res["language"] and res["language"].get("status", "").startswith("regeneration requested")):
                api_ok = False
                if os.environ.get("LOOM_API", "1") != "0":       # her idea 2026-10-17: Loom's own API first (seconds), the browser editor only when it fails
                    try:
                        res["transcript"] = loom_fix_transcript_converge_api(site, share, warnings, job)
                        api_ok = True
                    except Exception as e:
                        site.log(f"transcript: API path failed ({str(e)[:160]}): the browser editor takes over")
                        res["api_error"] = str(e)[:200]
                if not api_ok:
                    try:
                        res["transcript"] = loom_fix_transcript_converge(site, page, warnings, job, budget_s=min(900, 180 + 15 * video_s / 60))
                    except Exception as e:
                        warnings.append(f"loom: transcript pass failed: {str(e)[:160]}")
            try:                                     # a transcript write puts Loom's audience switches and the recommended speed back to their defaults
                page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)   # (AI Ads 2026-10-28: 1.2× read back before the corrections, the
                res["audience"] = loom_audience(site, page, warnings)                  # Skool embed opened at 1× after them): set them again, last
                page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)
                res["speed"] = loom_playback_speed(site, page, warnings)
            except Exception as e:
                warnings.append(f"loom: audience re-check after the transcript failed: {str(e)[:160]}")
    finally:
        try:
            page.close()
        except Exception:
            pass
    return res


def loom_wait_transcript(site, page, warnings, budget_s=None):
    """Loom generates the transcript AFTER the video is processed, minutes later for a long file («Transcript in progress — The transcript
    is being generated», 25-min video, 2026-10-15). Poll the Transcript tab (a reload every 30 s) until phrases appear; budget
    LOOM_TRANSCRIPT_WAIT seconds (default 900). False = not ready, one warning, the transcript steps are skipped (soft)."""
    budget_s = budget_s or int(os.environ.get("LOOM_TRANSCRIPT_WAIT", "900"))
    end = time.time() + budget_s; t0 = time.time()
    while True:
        tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 8000)
        if tab is not None:
            tab.click(); page.wait_for_timeout(2500)
            if loom_rows(page):
                if time.time() - t0 > 5:
                    site.log(f"loom: transcript ready after {round(time.time() - t0)} s")
                return True
        if time.time() > end:
            warnings.append(f"loom: the transcript was still being generated after {budget_s} s: language check + corrections skipped "
                            f"(re-run later: skool-publish.py <file> --title ... --loom-url {page.url.split('?')[0]} --no-skool --fix-transcript --job <job>)")
            site.log("loom: transcript not ready, corrections skipped")
            return False
        page.wait_for_timeout(30_000)
        page.reload(wait_until="domcontentloaded"); settle(page, 3000)


def loom_transcript_language(site, page, warnings):
    """her rule 2026-10-15 «loom check language transcript english»: Transcript tab -> the panel's own «More actions» (right of Copy /
    Correct / Download) -> «Language» opens «Wrong language transcribed?» with a menu button reading the detected language and a
    «Regenerate» button (seen 2026-10-15). English -> Close, nothing touched. Another language -> pick English, Regenerate, wait for the
    new transcript (up to 3 min). Soft: a result, a warning at worst. Runs BEFORE the correction pass (a regeneration wipes corrections)."""
    res = {"status": "", "language": None}
    tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
    if tab is None:
        res["status"] = "no transcript tab"; return res
    tab.click(); page.wait_for_timeout(2000)
    rows_before = loom_rows(page)
    more = page.get_by_role("button", name=re.compile(r"more actions", re.I))
    btn = None
    for i in range(more.count()):
        bb = more.nth(i).bounding_box()
        if bb and bb["x"] > 900 and bb["y"] > 90:                      # the panel's, not the page header's
            btn = more.nth(i); break
    if btn is None:
        res["status"] = "no transcript menu"; return res
    btn.click(); page.wait_for_timeout(1000)
    opt = first_visible(page, [lambda p: p.get_by_role("option", name=re.compile(r"^language$", re.I)),
                               lambda p: p.get_by_role("menuitem", name=re.compile(r"^language$", re.I))], 4000)
    if opt is None:
        page.keyboard.press("Escape"); res["status"] = "no Language entry in the transcript menu"; return res
    opt.click(); page.wait_for_timeout(1500); site.snap(page, "loom", "transcript-language")
    head = first_visible(page, [lambda p: p.get_by_role("heading", name=re.compile(r"wrong language", re.I))], 4000)
    if head is None:
        page.keyboard.press("Escape"); res["status"] = "the language dialog did not open"; return res
    box = head.locator("xpath=ancestor::*[.//button[@aria-label='open menu' or normalize-space()='Regenerate']][1]")
    menu = box.get_by_role("button", name=re.compile(r"open menu", re.I))
    lang = menu.first.inner_text().strip() if menu.count() else ""
    res["language"] = lang
    if re.match(r"^english", lang, re.I):
        res["status"] = "english"
        close = box.get_by_role("button", name=re.compile(r"^close$", re.I))
        (close.first.click() if close.count() else page.keyboard.press("Escape")); page.wait_for_timeout(500)
        site.log(f"loom: transcript language {lang} ✓")
        return res
    site.log(f"loom: transcript language is «{lang or '?'}», switching to English and regenerating")
    try:
        menu.first.click(); page.wait_for_timeout(800)
        en = first_visible(page, [lambda p: p.get_by_role("option", name=re.compile(r"^english", re.I)),
                                  lambda p: p.get_by_text(re.compile(r"^English", re.I))], 4000)
        if en is None:
            raise RuntimeError("no English entry in the language menu")
        en.click(); page.wait_for_timeout(600)
        box.get_by_role("button", name=re.compile(r"^regenerate$", re.I)).first.click(); page.wait_for_timeout(2000)
        site.snap(page, "loom", "transcript-regenerate")
        end = time.time() + 180
        while time.time() < end:
            page.wait_for_timeout(10_000)
            page.reload(wait_until="domcontentloaded"); settle(page, 2500)
            t = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
            if t is not None:
                t.click(); page.wait_for_timeout(2000)
            rows = loom_rows(page)
            if rows and rows != rows_before:
                res["status"] = "regenerated in English"; return res
        res["status"] = "regeneration requested, not finished within 3 min"
        warnings.append("loom: the transcript was regenerated in English but had not finished within 3 min (corrections skipped)")
    except Exception as e:
        res["status"] = f"could not switch: {str(e)[:120]}"
        warnings.append(f"loom: the transcript language is «{lang}», not English, and switching failed: {str(e)[:120]}")
    return res


_SPEED_JS = r"""() => { const items = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && /^\d(\.\d)?×$/.test(e.textContent.trim()))
        .map(e => { const r = e.getBoundingClientRect(); const c = getComputedStyle(e).color.match(/\d+/g) || [0, 0, 0];
                    return {t: e.textContent.trim(), x: r.x + r.width / 2, y: r.y + r.height / 2, vis: r.width > 0, lum: (+c[0] + +c[1] + +c[2]) / 3}; })
        .filter(i => i.vis);
    const cur = items.length ? items.reduce((a, b) => (b.lum > a.lum ? b : a)) : null;           // the chosen speed is the bright one
    const v = document.querySelector('video');
    return {items, current: cur ? cur.t : null, rate: v ? v.playbackRate : null}; }"""


def loom_playback_speed(site, page, warnings):
    """the player must open at the recommended speed (RECOMMEND_SPEED, her rule 2026-10-23 «1.2 by default»). Proven 2026-10-23: once the
    Audience tab's «Recommend a playback speed» is 1.2×, the share player itself opens at 1.2× (it overrides the account's own picker), so
    the recommendation IS the default viewers get. This reads the picker and the <video> rate back, and sets the picker if it disagrees. Soft."""
    res = {"status": "", "before": None, "after": None, "rate": None}
    try:
        st = {"items": [], "current": None, "rate": None}
        for _ in range(12):                                            # the overlay with the picker shows on hover, once the player is up
            page.mouse.move(480, 400); page.wait_for_timeout(500); page.mouse.move(520, 430); page.wait_for_timeout(500)
            st = page.evaluate(_SPEED_JS)
            if st["items"]:
                break
        res["before"] = st["current"]
        if not st["items"]:
            res["status"] = "no speed picker on the share page"; return res
        if st["current"] != f"{RECOMMEND_SPEED}×":
            one = next((i for i in st["items"] if i["t"] == f"{RECOMMEND_SPEED}×"), None)
            if one is None:
                res["status"] = f"no {RECOMMEND_SPEED}× in the picker"; return res
            page.mouse.click(one["x"], one["y"]); page.wait_for_timeout(900)
            page.mouse.move(500, 420); page.wait_for_timeout(500)
            st = page.evaluate(_SPEED_JS)
        res["after"] = st["current"]; res["rate"] = st["rate"]
        res["status"] = "ok" if st["current"] == f"{RECOMMEND_SPEED}×" and (st["rate"] in (None, float(RECOMMEND_SPEED))) else f"still {st['current']} (video rate {st['rate']})"
        site.snap(page, "loom", "playback-speed")
        if res["status"] == "ok":
            site.log(f"loom: player speed {RECOMMEND_SPEED}× ✓" + (f" (was {res['before']})" if res["before"] != f"{RECOMMEND_SPEED}×" else ""))
        else:
            warnings.append(f"loom: the player speed reads {res['after']} after setting {RECOMMEND_SPEED}× (video rate {res['rate']})")
    except Exception as e:
        res["status"] = f"failed: {str(e)[:120]}"
        warnings.append(f"loom: playback-speed check failed: {str(e)[:120]}")
    return res


def _plan_loom_edits(site, loom_text, job, spell, res):
    """the ONE plan both paths use (browser editor and API): edits only where the job's own transcript AND the read-back ASR agree, the meaning veto
    against shared mishears, then the spell check of Loom's text (first pass only). -> (edits, Loom's tokens)"""
    import loom_align as LA
    corrections = LA.load_corrections(); phrases = LA.load_phrases()
    LA.use_memory(job)                                              # edits applied by EARLIER runs are never reverted
    jw = rbw = None
    if job:
        try:
            jw = LA.job_words(job); rbw = LA.readback_words(job)
        except Exception as e:
            res["notes"].append(f"job transcript unreadable: {str(e)[:120]}")
    if jw and rbw:
        edits = LA.plan_edits(loom_text, jw, rbw, corrections, phrases)
        edits, veto_notes = LA.veto_edits(loom_text, edits)          # a shared mishear of the two references never rewrites a right Loom word
        res["notes"] += veto_notes
    else:
        res["notes"].append("no job transcript + read-back pair: the fixed product names of transcript-corrections.json only")
        edits = LA.brand_edits(LA.tokens(loom_text), corrections, phrases=phrases)
    if spell and os.environ.get("LOOM_SPELL", "1") != "0":          # her 2026-10-16: a spell check of Loom's own text, with the meaning (loom_align.llm_spell_edits)
        try:
            more, sp_notes = LA.llm_spell_edits(loom_text, jw, corrections, phrases)
            more, sp_veto = LA.veto_edits(loom_text, more)           # the same Opus meaning check judges the spell fixes
            sp_notes += sp_veto
            before_n = len(edits); edits = LA.merge_edits(edits, more)
            res["notes"] += sp_notes; res["spell_added"] = len(edits) - before_n
            site.log(f"transcript: spell check added {len(edits) - before_n} edit(s)")
        except Exception as e:
            res["notes"].append(f"spell check failed (soft): {str(e)[:140]}")
    LA.add_ctx(edits, LA.tokens(loom_text))
    edits, rev_notes = LA.drop_reversals(edits)                      # a pass never reverts an edit an earlier pass made (no flip-flop)
    hand = os.environ.get("LOOM_HAND_EDITS")                        # [{"before": [3 words], "old": [...], "new": [...]}]: an explicit repair, located by the words in front of it, never judged
    if hand:
        flat_ = LA.tokens(loom_text)
        for h in json.loads(hand):
            b_, o_ = [LA.norm(x) for x in h["before"]], [LA.norm(x) for x in h["old"]]
            for i_ in range(len(b_), len(flat_) - len(o_) + 1):
                if [LA.norm(x) for x in flat_[i_ - len(b_):i_]] == b_ and [LA.norm(x) for x in flat_[i_:i_ + len(o_)]] == o_:
                    edits = [e for e in edits if e["i2"] <= i_ or e["i1"] >= i_ + len(o_)] + [{"i1": i_, "i2": i_ + len(o_), "old": flat_[i_:i_ + len(o_)], "new": list(h["new"]), "kind": "replace", "src": "hand"}]
                    rev_notes = rev_notes + [f"hand edit «{' '.join(h['old'])}» -> «{' '.join(h['new'])}»"]
                    break
        edits.sort(key=lambda e: e["i1"])
    res["notes"] += rev_notes
    return edits, LA.tokens(loom_text)


def loom_fix_transcript(site, page, warnings, job=None, budget_s=180, spell=True):
    """phase 2 (soft, bounded): Loom's transcript is read from the Transcript tab, aligned against the job's own transcript (the cut's
    words, transcript-corrections.json applied) AND the read-back ASR of the delivered audio (workflows/loom_align.py: an edit only where
    both agree), then every agreed mishear is corrected in Loom's «Correct» editor and the result is re-read and diffed.

    Loom's editor (seen 2026-10-15): «Correct» turns the panel into «Correct transcript» (Undo all / Search / Done). The FIRST click on a
    phrase splits it into word spans (`.phrase-list-item_word_vF3`, data-is-word true for words, false for spaces and punctuation); a click
    on a word span, or a mouse DRAG from one word span to another, opens a popover holding a textarea with the selected text and the
    buttons Close / Delete words / Correct all / Correct. «Correct» saves at once (a reload shows it without Done). «Delete words» leaves
    both spaces behind, so a delete here is a range replace that re-types the previous word; an insert re-types the previous word plus the
    new ones; «Correct all» (every occurrence) is never used. Proof: the plain transcript after a reload equals the planned text.
    Never a failure: every problem is a note in the result and the pass stops at `budget_s` seconds."""
    import difflib
    sys.path.insert(0, str(ROOT / "workflows"))
    import loom_align as LA
    t0 = time.time(); deadline = t0 + budget_s
    res = {"status": "", "planned": 0, "applied": 0, "verified": False, "edits": [], "notes": [], "seconds": 0}
    out = site.out / "transcript-fix"; out.mkdir(exist_ok=True)

    def finish(status):
        res["status"] = status; res["seconds"] = round(time.time() - t0, 1)
        (out / "transcript-fix.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
        with open(out / "transcript-fix-runs.jsonl", "a", encoding="utf-8") as f:      # every run of the pass, so a re-run never hides an earlier one
            f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "status": status, "planned": res["planned"], "applied": res["applied"],
                                "verified": res.get("verified"), "edits": [{k: e[k] for k in ("kind", "old", "new", "applied") if k in e} | ({"note": e["note"]} if e.get("note") else {}) for e in res["edits"]],
                                "notes": res["notes"], "seconds": res["seconds"]}, ensure_ascii=False) + "\n")
        return res

    tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
    if tab is None:
        return finish("no transcript tab")
    tab.click(); page.wait_for_timeout(2500); site.snap(page, "loom", "transcript")
    rows = loom_rows(page)
    if not rows:
        return finish("no transcript rows")
    res["before"] = rows
    loom_text = "\n".join(r["text"] for r in rows)
    edits, toks = _plan_loom_edits(site, loom_text, job, spell, res)
    res["planned"] = len(edits); res["edits"] = [dict(e, applied=False) for e in edits]
    res["expected"] = " ".join(LA.apply_edits(toks, edits))
    if not edits:
        site.log("transcript: Loom's transcript agrees with the job's (0 edits)")
        (out / "transcript-fix.md").write_text("# Loom transcript correction (phase 2) — nothing to fix: Loom's transcript agrees with the job's own\n\n"
                                               + "\n".join(f"- {r['t']} {r['text']}" for r in rows) + "\n", encoding="utf-8")
        return finish("nothing to fix")
    # token index -> (row, ordinal inside the row)
    where, start = [], 0
    for r, row in enumerate(rows):
        n = len(LA.tokens(row["text"]))
        where.extend((r, k) for k in range(n)); row["n"] = n; row["start"] = start; start += n
    corr = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^correct$", re.I))], 4000)
    if corr is None:
        return finish("no Correct button")
    wait_end = time.time() + int(os.environ.get("LOOM_CORRECT_WAIT", "480")); n_wait = 0
    while not corr.is_enabled() and time.time() < wait_end:          # «locator resolved to <button disabled>» (2026-10-16): Loom enables Correct only once the transcript is final
        page.wait_for_timeout(15_000); n_wait += 1
        if n_wait % 4 == 0:
            page.reload(wait_until="domcontentloaded"); settle(page, 3000)
            tab2 = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
            if tab2 is not None:
                tab2.click(); page.wait_for_timeout(2500)
        corr = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^correct$", re.I))], 4000) or corr
    if not corr.is_enabled():
        return finish("Correct button still disabled")
    corr.click(); page.wait_for_timeout(2000); site.snap(page, "loom", "transcript-correct")
    cur = [LA.tokens(r["text"]) for r in rows]                       # the rows' tokens as the edits land, our own book-keeping
    frozen = set()
    for e in sorted(res["edits"], key=lambda e: -e["i1"]):           # back to front: an edit never moves the words before it
        if time.time() > deadline:
            left = [x for x in res["edits"] if not x["applied"] and not x.get("note")]
            for x in left:
                x["note"] = "time budget"
            res["notes"].append(f"stopped at {round(budget_s)} s: {len(left)} edits left (re-run the pass to continue, it plans only what is still wrong)"); break
        i1, i2 = e["i1"], e["i2"]
        touched = {where[k][0] for k in (i1 - 1, i1, i2 - 1) if 0 <= k < len(where)}
        if touched & frozen:
            e["note"] = "phrase frozen after a multi-word edit"; continue
        if e["kind"] == "insert":
            # the new words ride on a neighbour: the previous word, unless punctuation follows it (then the next word, so «say, X a»
            # keeps its comma on «say»); a drag across a punctuation span loses its anchor, so neighbours are chosen the same way below
            if i1 > 0 and not (i1 < len(toks) and where[i1][0] == where[i1 - 1][0] and gap_has_mark(rows[where[i1][0]]["text"], where[i1][1])):
                r, ka = where[i1 - 1]; kb = ka; text = [toks[i1 - 1]] + e["new"]
            elif i1 < len(toks):
                r, ka = where[i1]; kb = ka; text = e["new"] + [toks[i1]]
            else:
                r, ka = where[i1 - 1]; kb = ka; text = [toks[i1 - 1]] + e["new"]
        elif e["kind"] == "delete":
            r, ka = where[i1]; r2, kb = where[i2 - 1]
            if r2 != r:
                e["note"] = "spans two phrases"; continue
            prev_ok = ka > 0 and not gap_has_mark(rows[r]["text"], ka)
            next_ok = kb + 1 < rows[r]["n"] and not gap_has_mark(rows[r]["text"], kb + 1)
            if prev_ok:
                ka -= 1; text = [toks[i1 - 1]]
            elif next_ok:
                kb += 1; text = [toks[i2]]
            elif ka > 0:
                ka -= 1; text = [toks[i1 - 1]]                        # punctuation on both sides: try anyway, the drag may hold
            else:
                e["note"] = "would empty the phrase"; continue
        else:
            r, ka = where[i1]; r2, kb = where[i2 - 1]
            if r2 != r:
                e["note"] = "spans two phrases"; continue
            text = e["new"]
        expect_old = " ".join(cur[r][ka:kb + 1])
        new_row = cur[r][:ka] + list(text) + cur[r][kb + 1:]
        try:
            ok, why = loom_replace_range(page, r, ka, kb, expect_old, " ".join(text), shot=out / f"failed-{e['kind']}-{i1}.png", expect_row=new_row)
        except Exception as ex:                                      # ONE edit's failure never ends the pass (2026-10-17 live run: a disabled button raised and every later edit was lost)
            ok, why = False, f"edit crashed: {str(ex).splitlines()[0][:140]}"
            try:
                page.keyboard.press("Escape"); page.wait_for_timeout(300)
            except Exception:
                pass
        if not ok:
            e["note"] = why; continue
        got = loom_row_words(page, r)                                # the word spans as Loom re-split them
        if _squash(got) != _squash(new_row):
            e["note"] = f"phrase {r} reads differently after the edit: {' '.join(got)[:160]}"; cur[r] = LA.tokens(" ".join(got)); frozen.add(r); continue
        cur[r] = new_row
        e["applied"] = True; res["applied"] += 1; LA.note_applied(e)
        e["row"] = r; e["t"] = rows[r]["t"]
    # tidy: a word deleted by hand («Delete words») leaves two spaces; re-type the pair around each
    for r, row in enumerate(rows):
        for m in re.finditer(r"\S  +\S", row["text"]):
            if time.time() > deadline or r in frozen:
                break
            k = len(LA.tokens(row["text"][:m.start() + 1])) - 1
            if k < 0 or k + 1 >= len(cur[r]):
                continue
            ok, why = loom_replace_range(page, r, k, k + 1, " ".join(cur[r][k:k + 2]), " ".join(cur[r][k:k + 2]))
            res["notes"].append(f"phrase {r}: double space after «{cur[r][k]}» {'re-typed' if ok else 'left: ' + why}")
    done = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^done$", re.I))], 3000)
    if done is not None:
        try:
            done.click(timeout=5000)
        except Exception:
            done.click(force=True)
        page.wait_for_timeout(1500)
    site.snap(page, "loom", "transcript-done")
    # proof: reload, read the plain transcript, compare with the plan
    page.reload(wait_until="domcontentloaded"); settle(page, 3000)
    tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
    if tab is not None:
        tab.click(); page.wait_for_timeout(2500)
    after = loom_rows(page)
    res["after"] = after
    after_text = " ".join(" ".join(LA.tokens(r["text"])) for r in after)
    applied = [e for e in res["edits"] if e["applied"]]
    expected_applied = " ".join(LA.apply_edits(toks, sorted(applied, key=lambda e: e["i1"])))
    res["verified"] = _squash(after_text.split()) == _squash(res["expected"].split())                # the WHOLE plan landed
    res["verified_applied"] = _squash(after_text.split()) == _squash(expected_applied.split())
    res["double_spaces_left"] = sum(len(re.findall(r"\S  +\S", r["text"])) for r in after)
    diff = list(difflib.unified_diff([r["text"] for r in rows], [r["text"] for r in after], "loom transcript before", "loom transcript after", lineterm="", n=0))
    md = [f"# Loom transcript correction (phase 2) — {res['applied']} of {res['planned']} planned edits applied, "
          f"{'the re-read equals the plan' if res['verified'] else ('the re-read equals the applied edits (the rest is listed below)' if res['verified_applied'] else 'RE-READ DIFFERS FROM THE PLAN')}", "",
          "| phrase | kind | Loom had | now |", "|---|---|---|---|"]
    for e in sorted(res["edits"], key=lambda e: e["i1"]):
        md.append(f"| {e.get('t', '')} | {e['kind']}{'' if e['applied'] else ' (NOT applied: ' + e.get('note', '?') + ')'} | {' '.join(e['old']) or '—'} | {' '.join(e['new']) or '—'} |")
    md += ["", "```diff", *diff, "```", "", *[f"- note: {n}" for n in res["notes"]]]
    (out / "transcript-fix.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    site.log(f"transcript: {res['applied']}/{res['planned']} edits in Loom's editor, re-read {'matches the plan' if res['verified'] else ('matches the applied edits' if res['verified_applied'] else 'DIFFERS')} ({round(time.time() - t0, 1)} s): {out / 'transcript-fix.md'}")
    if not res["verified_applied"]:
        warnings.append("loom: the transcript re-read after the correction pass differs from what the pass believes it applied (see transcript-fix.md)")
    for e in res["edits"]:
        if not e["applied"]:
            warnings.append(f"loom transcript: «{' '.join(e['old']) or '∅'}» -> «{' '.join(e['new']) or '∅'}» not applied: {e.get('note', '?')}")
    return finish("edited" if res["applied"] else "no edit landed")


def loom_fix_transcript_converge(site, page, warnings, job=None, budget_s=180):
    """BULLET-PROOF transcript pass (her 2026-10-17 goal: «loom transcript fixed 100%»): one pass can leave edits behind (a popover that
    swallowed a click, a phrase frozen after a multi-word edit, the time budget), and the old lane just warned. This runs the pass up to
    LOOM_PASSES times (default 4), each time from a FRESH page load and a FRESH read of Loom's transcript, so a re-plan only holds what is
    still wrong (the spell check runs on the first pass only: one Claude call). It stops when a pass plans nothing, or the re-read equals
    the plan, or a pass made no progress. The result carries `passes` and `clean` (True only when the last re-read equals its plan and no
    edit is left); a not-clean transcript is a loud warning that names every word left, never a silent soft note."""
    passes, last, share = [], None, page.url.split("?")[0]
    n_max = max(1, int(os.environ.get("LOOM_PASSES", "4")))
    t0 = time.time(); total = max(budget_s, 60) * 2.0                    # the whole converge loop may use twice one pass's budget
    prev_planned = None; pass_w = []
    for n in range(1, n_max + 1):
        if n > 1:
            page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)       # fresh DOM: frozen phrases and stale popovers are gone
        left_s = total - (time.time() - t0)
        if left_s < 30:
            site.log(f"transcript: converge budget used after {n - 1} pass(es)"); break
        pass_w = []
        try:
            last = loom_fix_transcript(site, page, pass_w, job, budget_s=min(budget_s, left_s), spell=(n == 1 or bool(last and last.get("applied"))))
        except Exception as ex:                                                       # a crashed pass is a note and a fresh page, never the end of the loop
            site.log(f"transcript pass {n} crashed: {str(ex).splitlines()[0][:160]}")
            pass_w.append(f"loom: transcript pass {n} crashed: {str(ex).splitlines()[0][:160]}")
            passes.append({"pass": n, "status": "crashed", "planned": 0, "applied": 0, "left": 0, "verified": None})
            last = last or {"status": "crashed", "planned": 0, "applied": 0, "edits": []}
            last = dict(last, status="crashed")
            continue
        left = [e for e in last.get("edits", []) if not e.get("applied")]
        passes.append({"pass": n, "status": last["status"], "planned": last["planned"], "applied": last["applied"], "left": len(left), "verified": last.get("verified")})
        site.log(f"transcript pass {n}: {last['status']}, planned {last['planned']}, applied {last['applied']}, left {len(left)}")
        if last["status"] in ("nothing to fix", "no transcript tab", "no transcript rows", "no Correct button", "Correct button still disabled"):
            break
        if prev_planned is not None and last["applied"] == 0 and last["planned"] >= prev_planned:
            break                                                                     # no progress: another pass would do the same
        prev_planned = last["planned"]
    warnings.extend(pass_w if passes else [])                                         # only the LAST pass's notes: earlier ones were retried
    # the proof after the LAST pass: a final fresh read must plan nothing (the transcript really is clean)
    final_left = None
    try:
        if last is not None and last["status"] in ("edited", "no edit landed"):
            page.goto(share, wait_until="domcontentloaded"); settle(page, 3000)
            tab = first_visible(page, [lambda p: p.get_by_role("tab", name=re.compile(r"transcript", re.I))], 6000)
            if tab is not None:
                tab.click(); page.wait_for_timeout(2500)
            rows = loom_rows(page)
            if rows:
                import loom_align as LA
                corr, phr = LA.load_corrections(), LA.load_phrases()
                loom_text = "\n".join(r["text"] for r in rows)
                jw = rbw = None
                try:
                    jw = LA.job_words(job) if job else None; rbw = LA.readback_words(job) if job else None
                except Exception:
                    pass
                LA.use_memory(job)
                again = LA.plan_edits(loom_text, jw, rbw, corr, phr) if (jw and rbw) else LA.brand_edits(LA.tokens(loom_text), corr, phrases=phr)
                if jw and rbw:
                    again, _ = LA.veto_edits(loom_text, again)
                    LA.add_ctx(again, LA.tokens(loom_text))
                    again, _ = LA.drop_reversals(again)
                final_left = [{"old": " ".join(e["old"]) or "∅", "new": " ".join(e["new"]) or "∅"} for e in again]
    except Exception as e:
        warnings.append(f"loom: final transcript proof failed (soft): {str(e)[:140]}")
    if last is None:
        return {"status": "not run", "clean": False, "passes": passes}
    last["passes"] = passes; last["final_left"] = final_left
    last["clean"] = bool(last["status"] == "nothing to fix" or (final_left is not None and not final_left and last.get("verified_applied", False)))
    if final_left:
        warnings.append("loom: TRANSCRIPT NOT CLEAN after " + str(len(passes)) + " pass(es), still wrong: "
                        + "; ".join(f"«{x['old']}» -> «{x['new']}»" for x in final_left[:12]) + " (re-run: --no-skool --fix-transcript --loom-url <share> --job <job>)")
    elif last["clean"]:
        site.log(f"transcript: CLEAN after {len(passes)} pass(es) (a fresh read plans 0 edits)")
    return last


# ------------------------------------------------------------------ Loom transcript through Loom's own API (her idea 2026-10-17, E47/E48)
LOOM_GQL = "https://www.loom.com/graphql"
Q_TRANSCRIPT = ("query GetVideoTranscriptDetailsSSR($videoId: ID!, $password: String = null, $captionsLanguageSelection: String = null) { fetchVideoTranscript(videoId: $videoId, "
                "password: $password, captionsLanguageSelection: $captionsLanguageSelection) { ... on VideoTranscriptDetails { video_id version source_url transcription_status language __typename } "
                "... on InvalidRequestWarning { message __typename } ... on GenericError { message __typename } __typename } }")
M_CORRECT = ("mutation CreateTranscriptCorrections($videoId: ID!, $transcriptCorrections: [CreateTranscriptCorrectionsNewCorrectionV2Input!]!) { createTranscriptCorrectionsV2("
             "input: {transcriptCorrections: $transcriptCorrections, videoId: $videoId}) { __typename ... on CreateTranscriptCorrectionsV2Payload { captionsUrl phrasesUrl version __typename } "
             "... on GenericError { message __typename } ... on Warning { message __typename } } }")


class LoomApiError(RuntimeError):
    pass


NEVER_SENT = re.compile(r"ECONNREFUSED|ENOTFOUND|EAI_AGAIN|ERR_NAME_NOT_RESOLVED|ERR_CONNECTION_REFUSED|ERR_INTERNET_DISCONNECTED")


def _api_net(site, what, fn, safe):
    """a network blip at the API is retried like the page loads (5/15/30 s; 2026-10-17 a CloudFront ECONNREFUSED sent a whole pass to the browser).
    `safe` = a read, retried on any network error; a write is retried only when the request never left the Mac (refused / no DNS)."""
    for wait in (5, 15, 30, None):
        try:
            return fn()
        except LoomApiError:
            raise
        except Exception as e:
            m = (NET_ERR if safe else NEVER_SENT).search(str(e))
            if wait is None or not m:
                raise
            site.log(f"network: loom api {what} failed ({m.group(0)}), retry in {wait} s")
            time.sleep(wait)


def loom_api_read(site, vid):
    """-> (version, phrases): the transcript as Loom stores it, through the SAME signed-in session as the browser (no key, no token of ours).
    phrases = [{"ts", "value", "ranges": [{"type": text|punct, "start", "length", "source": {"elementId", "clipId"}}]}]"""
    r = _api_net(site, "transcript details", lambda: site.ctx.request.post(LOOM_GQL, data=json.dumps({"operationName": "GetVideoTranscriptDetailsSSR", "variables": {"videoId": vid, "password": None, "captionsLanguageSelection": None},
                                                         "query": Q_TRANSCRIPT}), headers={"content-type": "application/json", "accept": "application/json"}, timeout=30_000), True)
    if not r.ok:
        raise LoomApiError(f"transcript details HTTP {r.status}")
    d = ((r.json().get("data") or {}).get("fetchVideoTranscript") or {})
    if d.get("__typename") != "VideoTranscriptDetails" or not d.get("source_url"):
        raise LoomApiError(f"no transcript yet ({d.get('__typename')}: {d.get('message') or d.get('transcription_status')})")
    g = _api_net(site, "transcript file", lambda: site.ctx.request.get(d["source_url"], timeout=30_000), True)
    if not g.ok:
        raise LoomApiError(f"transcript file HTTP {g.status}")
    return d.get("version"), g.json().get("phrases", [])


def loom_api_correct(site, vid, corrections):
    """ONE call for a whole batch of corrections (Loom's own «Correct» mutation, recorded 2026-10-17)"""
    r = _api_net(site, "corrections", lambda: site.ctx.request.post(LOOM_GQL, data=json.dumps({"operationName": "CreateTranscriptCorrections", "variables": {"videoId": vid, "transcriptCorrections": corrections},
                                                         "query": M_CORRECT}), headers={"content-type": "application/json", "accept": "application/json"}, timeout=60_000), False)
    if not r.ok:
        raise LoomApiError(f"corrections HTTP {r.status}")
    j = r.json()
    if j.get("errors"):
        raise LoomApiError(f"corrections rejected: {str(j['errors'])[:200]}")
    d = (j.get("data") or {}).get("createTranscriptCorrectionsV2") or {}
    if d.get("__typename") != "CreateTranscriptCorrectionsV2Payload":
        raise LoomApiError(f"corrections answer {d.get('__typename')}: {d.get('message')}")
    return d.get("version")


def _api_rows(phrases):
    """the phrases as the browser path's rows ({t, text}) + per row the char span and element ranges of every word token (same tokens as loom_align)"""
    import loom_align as LA
    rows, toks_at = [], []
    for ph in phrases:
        val = ph.get("value") or ""
        rows.append({"t": ph.get("ts"), "text": val})
        rng = [(int(x["start"]), int(x["start"]) + int(x["length"]), x["source"].get("elementId"), x["source"].get("clipId")) for x in ph.get("ranges", []) if x.get("source")]
        toks_at.append([(m.start(), m.end(), rng) for m in LA.WORD.finditer(val)])
    return rows, toks_at


def _api_correction(rows, toks_at, r, ka, kb, text):
    """one correction replacing word tokens ka..kb of row r by `text`: every element from the first to the last token (spaces and marks between included);
    a Loom element wider than the tokens («5.5» is ONE element, two tokens) keeps its outer characters in the new content"""
    val = rows[r]["text"]
    s0, e0, rng = toks_at[r][ka][0], toks_at[r][kb][1], toks_at[r][ka][2]
    cover = [x for x in rng if x[1] > s0 and x[0] < e0]
    if not cover or any(x[2] is None for x in cover):
        return None
    cs, ce = min(x[0] for x in cover), max(x[1] for x in cover)
    return {"position": "after", "elementIds": [x[2] for x in cover], "newContent": val[cs:s0] + " ".join(text) + val[e0:ce],
            "clipId": cover[0][3], "correctionType": "replace"}


def loom_fix_transcript_api(site, share, warnings, job=None, spell=True):
    """ONE pass through the API: read -> the SAME plan as the browser path (both references agree + the spell check + the meaning veto) -> every edit as a
    correction, sent in batches whose elements never overlap -> read again -> compare with the plan. Raises LoomApiError when the API itself fails
    (the caller then falls back to the browser editor)."""
    import loom_align as LA
    t0 = time.time(); vid = LOOM_ID.search(share).group(1)
    res = {"status": "", "planned": 0, "applied": 0, "verified": False, "edits": [], "notes": [], "seconds": 0, "via": "api"}
    out = site.out / "transcript-fix"; out.mkdir(exist_ok=True)
    ver, phrases = loom_api_read(site, vid)
    rows, toks_at = _api_rows(phrases)
    if not rows:
        raise LoomApiError("empty transcript")
    res["before"] = rows
    loom_text = "\n".join(r["text"] for r in rows)
    edits, toks = _plan_loom_edits(site, loom_text, job, spell, res)
    res["planned"] = len(edits); res["edits"] = [dict(e, applied=False) for e in edits]
    res["expected"] = " ".join(LA.apply_edits(toks, edits))
    if not edits:
        res["status"] = "nothing to fix"; res["seconds"] = round(time.time() - t0, 1)
        return _write_fix(out, res)
    where = []
    for r, row in enumerate(rows):
        where.extend((r, k) for k in range(len(toks_at[r])))
    if len(where) != len(toks):
        raise LoomApiError(f"token count differs ({len(where)} element words vs {len(toks)} planned tokens)")
    batch, used = [], set()
    for e in sorted(res["edits"], key=lambda e: e["i1"]):
        i1, i2 = e["i1"], e["i2"]
        if e["kind"] == "insert":
            if i1 > 0 and where[i1 - 1][0] == (where[i1][0] if i1 < len(where) else where[i1 - 1][0]):
                r, ka = where[i1 - 1]; kb = ka; text = [toks[i1 - 1]] + e["new"]
            elif i1 < len(where):
                r, ka = where[i1]; kb = ka; text = e["new"] + [toks[i1]]
            else:
                r, ka = where[i1 - 1]; kb = ka; text = [toks[i1 - 1]] + e["new"]
        elif e["kind"] == "delete":
            r, ka = where[i1]; r2, kb = where[i2 - 1]
            if r2 != r:
                e["note"] = "spans two phrases"; continue
            if ka > 0:
                ka -= 1; text = [toks[i1 - 1]]
            elif kb + 1 < len(toks_at[r]):
                kb += 1; text = [toks[i2]]
            else:
                e["note"] = "would empty the phrase"; continue
        else:
            r, ka = where[i1]; r2, kb = where[i2 - 1]
            if r2 != r:
                e["note"] = "spans two phrases"; continue
            text = e["new"]
        c = _api_correction(rows, toks_at, r, ka, kb, text)
        if c is None:
            e["note"] = "no element ids for these words"; continue
        if used & set(c["elementIds"]):
            e["note"] = "overlaps another edit (next pass)"; continue
        used |= set(c["elementIds"]); batch.append(c); e["applied"] = True; LA.note_applied(e); e["row"] = r; e["t"] = rows[r]["t"]
    if batch:
        for k in range(0, len(batch), 25):
            loom_api_correct(site, vid, batch[k:k + 25])
        res["applied"] = len(batch)
    time.sleep(2)
    ver2, ph2 = loom_api_read(site, vid)
    after = [{"t": p.get("ts"), "text": p.get("value") or ""} for p in ph2]
    res["after"] = after
    after_toks = LA.tokens("\n".join(r["text"] for r in after))
    applied = sorted([e for e in res["edits"] if e["applied"]], key=lambda e: e["i1"])
    res["verified"] = _squash(after_toks) == _squash(res["expected"].split())
    res["verified_applied"] = _squash(after_toks) == _squash(LA.apply_edits(toks, applied))
    res["version"] = [ver, ver2]
    site.log(f"transcript (API): {res['applied']}/{res['planned']} edits in {len(batch) and (len(batch) + 24) // 25} call(s), re-read "
             f"{'matches the plan' if res['verified'] else ('matches the applied edits' if res['verified_applied'] else 'DIFFERS')} ({time.time() - t0:.1f} s)")
    if not res["verified_applied"]:
        warnings.append("loom: the transcript re-read after the API pass differs from what it applied (see transcript-fix.md)")
    res["status"] = "edited" if res["applied"] else "no edit landed"; res["seconds"] = round(time.time() - t0, 1)
    return _write_fix(out, res)


def _write_fix(out, res):
    (out / "transcript-fix.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(out / "transcript-fix-runs.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "via": res.get("via", "browser"), "status": res["status"], "planned": res["planned"], "applied": res["applied"],
                            "verified": res.get("verified"), "edits": [{k: e[k] for k in ("kind", "old", "new", "applied") if k in e} | ({"note": e["note"]} if e.get("note") else {}) for e in res["edits"]],
                            "notes": res["notes"], "seconds": res["seconds"]}, ensure_ascii=False) + "\n")
    md = [f"# Loom transcript correction ({res.get('via', 'browser')}): {res['applied']} of {res['planned']} planned edits applied, "
          f"{'the re-read equals the plan' if res.get('verified') else 're-read: see json'}", "", "| phrase | kind | Loom had | now |", "|---|---|---|---|"]
    for e in sorted(res["edits"], key=lambda e: e["i1"]):
        md.append(f"| {e.get('t', '')} | {e['kind']}{'' if e['applied'] else ' (NOT applied: ' + e.get('note', '?') + ')'} | {' '.join(e['old']) or '—'} | {' '.join(e['new']) or '—'} |")
    (out / "transcript-fix.md").write_text("\n".join(md + ["", *[f"- note: {n}" for n in res["notes"]]]) + "\n", encoding="utf-8")
    return res


def loom_fix_transcript_converge_api(site, share, warnings, job=None):
    """the converge loop through the API (seconds a pass instead of minutes): up to LOOM_PASSES passes, then the SAME final proof as the browser path
    (a fresh read plans 0 edits). Raises LoomApiError on an API failure so the caller falls back to the browser editor."""
    import loom_align as LA
    passes, last = [], None
    n_max = max(1, int(os.environ.get("LOOM_PASSES", "4")))
    for n in range(1, n_max + 1):
        pw = []
        last = loom_fix_transcript_api(site, share, pw, job, spell=(n == 1 or bool(last and last.get("applied"))))      # the spell check keeps running while the pass before it still found something (one LLM call never catches everything)
        left = [e for e in last["edits"] if not e.get("applied")]
        passes.append({"pass": n, "via": "api", "status": last["status"], "planned": last["planned"], "applied": last["applied"], "left": len(left), "verified": last.get("verified")})
        site.log(f"transcript pass {n} (API): {last['status']}, planned {last['planned']}, applied {last['applied']}, left {len(left)}")
        if last["status"] == "nothing to fix" or (last["applied"] == 0):
            warnings.extend(pw); break
        if n == n_max:
            warnings.extend(pw)
    final_left = None
    if last["status"] != "nothing to fix":
        vid = LOOM_ID.search(share).group(1)
        _, ph = loom_api_read(site, vid)
        loom_text = "\n".join(p.get("value") or "" for p in ph)
        tmp = {"notes": []}
        again, _ = _plan_loom_edits(site, loom_text, job, False, tmp)
        final_left = [{"old": " ".join(e["old"]) or "∅", "new": " ".join(e["new"]) or "∅"} for e in again]
    last["passes"] = passes; last["final_left"] = final_left
    last["clean"] = bool(last["status"] == "nothing to fix" or (final_left is not None and not final_left))
    if final_left:
        warnings.append("loom: TRANSCRIPT NOT CLEAN after " + str(len(passes)) + " API pass(es), still wrong: " + "; ".join(f"«{x['old']}» -> «{x['new']}»" for x in final_left[:12]))
    elif last["clean"]:
        site.log(f"transcript: CLEAN after {len(passes)} API pass(es) (a fresh read plans 0 edits)")
    return last


def transcript_pending(tr):
    """True when Loom's transcript still needs a pass: none ran, the editor was unreachable, or the converge loop could not prove it clean
    (her 2026-10-17 goal: the transcript is either proven clean or the run says exactly that it is not)"""
    if tr is None:
        return True
    if not isinstance(tr, dict):
        return False
    if tr.get("status") in ("no transcript tab", "no transcript rows", "no Correct button", "Correct button still disabled"):
        return True
    return tr.get("clean") is False


def _squash(ws):
    """words -> their letters and digits only, lower-case: Loom splits «you'll» and «n8n» differently from loom_align, the letters agree"""
    return re.sub(r"[^a-z0-9]", "", " ".join(ws).lower())


def gap_has_mark(row_text, k):
    """is there punctuation (anything but spaces) between word k-1 and word k of a phrase?"""
    import loom_align as LA
    ms = list(LA.WORD.finditer(row_text))
    if k <= 0 or k >= len(ms):
        return False
    return bool(row_text[ms[k - 1].end():ms[k].start()].strip())


_ROWS_JS = r"""() => [...document.querySelectorAll('[data-testid^=transcript-row]')].map(e => {
    const t = e.querySelector('.phrase-list-item_transcript_V5m'); if (!t) return null;
    const ws = [...t.querySelectorAll('.phrase-list-item_word_vF3')];
    const ts = e.querySelector('.phrase-list-item_timestampContainer_rtj span');
    return {t: ts ? ts.textContent.trim() : '', text: (ws.length ? ws.map(w => w.textContent).join('') : t.textContent).trim()}; }).filter(Boolean)"""


def loom_rows(page):
    """Loom's transcript phrases, top to bottom: [{t: '0:35', text: '...'}] (word spans joined when the phrase was split, so the
    correction popover's own text never leaks in)"""
    try:
        return page.evaluate(_ROWS_JS)
    except Exception:
        return []


def loom_row_words(page, r):
    """phrase r's word spans (data-is-word) in Correct mode, else its tokens"""
    import loom_align as LA
    ws = page.evaluate(r"""(r) => { const row = [...document.querySelectorAll('[data-testid^=transcript-row]')][r]; if (!row) return null;
        return [...row.querySelectorAll('.phrase-list-item_word_vF3[data-is-word="true"]')].map(w => w.textContent.trim()); }""", r)
    if ws:
        return ws
    rows = loom_rows(page)
    return LA.tokens(rows[r]["text"]) if r < len(rows) else []


def loom_replace_range(page, r, ka, kb, expect_old, text, tries=3, shot=None, expect_row=None):
    """in Correct mode: select the word spans ka..kb of phrase r (a click, or a drag), check the popover holds `expect_old`, type `text`,
    press the popover's «Correct»; (ok, why)"""
    scroll = r"""(r) => { const row = [...document.querySelectorAll('[data-testid^=transcript-row]')][r]; if (!row) return false;
        row.querySelector('.phrase-list-item_transcript_V5m').scrollIntoView({block: 'center', behavior: 'instant'}); return true; }"""
    sel = r"""([r, ka, kb, target]) => { const row = [...document.querySelectorAll('[data-testid^=transcript-row]')][r]; if (!row) return {err: 'no phrase ' + r};
        const t = row.querySelector('.phrase-list-item_transcript_V5m');
        const ws = [...t.querySelectorAll('.phrase-list-item_word_vF3[data-is-word="true"]')];
        if (!ws.length) { const b = t.getBoundingClientRect(); return {split: false, x: b.x + 12, y: b.y + 10}; }
        if (kb >= ws.length) return {err: 'phrase ' + r + ' has ' + ws.length + ' words, wanted ' + kb};
        const sq = (x) => x.toLowerCase().replace(/[^a-z0-9]/g, '');       // Loom may split one planned word into two spans («delivery» «from» for «deliveryfrom»): grow the selection until it covers the planned letters
        if (target) {                                                        // find the planned letters among the spans, nearest to the planned index first: «5.5» is two plan tokens but ONE Loom span, so every later index drifts (2026-10-17: «all other» selected «methods»)
            let hit = null;
            for (const off of [0, -1, 1, -2, 2, -3, 3, -4, 4]) {
                const st = ka + off; if (st < 0 || st >= ws.length) continue;
                let acc2 = '', j = st;
                while (j < ws.length && acc2.length < target.length) { acc2 += sq(ws[j].textContent); j += 1; }
                if (acc2 === target) { hit = [st, j - 1]; break; }
            }
            if (hit) { ka = hit[0]; kb = hit[1]; }
            else { let acc = ws.slice(ka, kb + 1).map(w => sq(w.textContent)).join('');
                   while (acc.length < target.length && kb + 1 < ws.length) { kb += 1; acc += sq(ws[kb].textContent); } }
        }
        const a = ws[ka].getBoundingClientRect(), b = ws[kb].getBoundingClientRect();
        return {split: true, ka: ka, kb: kb, ax: a.x + a.width * 0.35, ay: a.y + a.height / 2, bx: b.x + b.width * 0.9, by: b.y + b.height / 2, words: ws.slice(ka, kb + 1).map(w => w.textContent)}; }"""
    state = r"""() => { const ta = [...document.querySelectorAll('textarea')].find(t => t === document.activeElement);
        return ta ? ta.value : null; }"""
    for attempt in range(tries):
        stale = page.get_by_role("button", name="Close", exact=True)   # a popover left open by an earlier edit swallows the next click
        if stale.count() > 1:
            try:
                stale.last.click(timeout=2000); page.wait_for_timeout(300)
            except Exception:
                page.keyboard.press("Escape"); page.wait_for_timeout(300)
        if not page.evaluate(scroll, r):
            return False, f"no phrase {r}"
        page.wait_for_timeout(250)                                     # the rects are measured only once the list has scrolled
        s = page.evaluate(sel, [r, ka, kb, re.sub(r"[^a-z0-9]", "", expect_old.lower())])
        if "err" in s:
            return False, s["err"]
        if not s["split"]:
            page.mouse.click(s["x"], s["y"]); page.wait_for_timeout(700); continue     # the first click splits the phrase into words
        if s.get("ka", ka) == s.get("kb", kb):
            page.mouse.click(s["ax"], s["ay"])
        else:
            page.mouse.move(s["ax"], s["ay"]); page.mouse.down()
            if attempt % 2:
                page.mouse.move(s["bx"] - 12, s["by"], steps=6)
            page.mouse.move(s["bx"], s["by"], steps=8); page.mouse.up()
        val = None
        for _ in range(14):                                            # the popover takes a moment to mount and focus its textarea
            page.wait_for_timeout(150)
            val = page.evaluate(state)
            if val is not None:
                break
        if val is None or _squash(val.split()) != _squash(expect_old.split()):     # Loom's popover shows «s***» for a word its filter masked
            close = page.get_by_role("button", name="Close", exact=True)
            if close.count() > 1:
                close.last.click(); page.wait_for_timeout(400)
            if attempt == tries - 1:
                if shot:
                    try:
                        page.screenshot(path=str(shot))
                    except Exception:
                        pass
                return False, f"the popover held «{val}», expected «{expect_old}»"
            continue
        before = loom_row_words(page, r)
        page.locator("textarea:focus").first.fill(text)
        page.wait_for_timeout(200)
        btn = page.get_by_role("button", name="Correct", exact=True)
        if not btn.count():
            return False, "no Correct button in the popover"
        pick = None
        for bi in range(btn.count()):                                   # the toolbar's own «Correct» can sit first in the tree and be DISABLED while the editor is open
            try:
                if btn.nth(bi).is_visible() and btn.nth(bi).is_enabled():
                    pick = btn.nth(bi); break
            except Exception:
                continue
        if pick is None:                                                # nothing to save (the typed text equals the selection): close the popover, never wait 20 s
            close = page.get_by_role("button", name="Close", exact=True)
            if close.count():
                try:
                    close.last.click(timeout=2000)
                except Exception:
                    page.keyboard.press("Escape")
            return False, "the popover's Correct button is disabled (nothing to change?)"
        pick.click(timeout=8000)
        for _ in range(30):                                            # Loom re-renders the phrase after its save round-trip: wait for the NEW words
            page.wait_for_timeout(150)
            now = loom_row_words(page, r)
            if expect_row is not None and _squash(now) == _squash(expect_row):
                break
            if expect_row is None and now != before:
                break
        page.wait_for_timeout(200)
        return True, ""
    return False, "the phrase never split into words"


# ------------------------------------------------------------------ Skool
def _plain(name):
    """Skool prefixes an unpublished lesson's name with «(Draft) »: compare the plain name, case-insensitively"""
    return re.sub(r"^\(draft\)\s*", "", (name or "").strip(), flags=re.I).lower()


def page_text_of(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def skool_lessons(page):
    """every lesson link on the classroom page: (plain name, href)"""
    rows = page.evaluate("""() => [...document.querySelectorAll('a[href*="/classroom/"][href*="md="]')].map(a => [
        (a.querySelector('[title]')?.getAttribute('title') || a.innerText || '').trim(), a.getAttribute('href')])""")
    return [(_plain(n), h) for n, h in rows if n]


def skool_open_module(page, site=None):
    """her 2026-10-16 night: Skool remembers WHICH module was open; with «AI for media» open the lessons of «n8n accelerator» are not in the page, the lesson looked missing and a SECOND
    «Your third workflow» page was made. The module is opened (clicked once, re-clicked if that collapsed it) before any lesson is looked up."""
    try:
        before = skool_lessons(page)
        if "n8n accelerator" in SKOOL_MODULE and any("what you're going to learn" in n or "your first workflow" in n for n, _ in before) and len(before) >= 6:
            return                                                      # already open (these names are the n8n module's: another module is always clicked open,
                                                                        # 2026-10-24: with n8n open, «AI for media» stayed shut and «The tools» looked missing)
        hdr = page.get_by_text(SKOOL_MODULE, exact=True).first
        hdr.click(force=True); settle(page, 1500)
        after = skool_lessons(page)
        if len(after) < len(before):
            hdr.click(force=True); settle(page, 1500)
    except Exception as e:
        if site:
            site.log(f"skool: could not open the module list ({str(e)[:60]})")


def pick_lesson(page, job, site=None):
    """her rule 2026-10-15 («from now on I film from lesson Your second workflow further ... one shot, no manual work»): the video lands in
    the lesson it belongs to by itself. The lesson is the one whose name she SAYS in the opening of the cut («Your second workflow. Today is
    a big day...»): the classroom's lesson names are matched against the first 150 words of the job's transcript (a one-word name only
    against the first 25), longest name first. None when no lesson name is said (the caller falls back to the title)."""
    try:
        sys.path.insert(0, str(ROOT / "workflows")); import loom_align as LA
        words = LA.job_words(job)
    except Exception:
        return None
    # a name counts only where she SAYS IT AS A TITLE: at the start of a sentence, or after «welcome to / this is» (2026-10-23: «Here's what you're
    # going to learn.» in the opening picked the course's welcome page «What you're going to learn» for «Welcome to build number four»)
    sents, cur = [], []
    for w in words[:150]:
        cur += [LA.norm(t) for t in LA.WORD.findall(w)]
        if str(w).rstrip().endswith((".", "?", "!")):
            sents.append(" ".join(cur)); cur = []
    if cur:
        sents.append(" ".join(cur))
    heads = [re.sub(r"^(?:(?:so|okay|ok|hi|hello|hey)\s+)*(?:welcome (?:back )?to |this is |in this (?:lesson|video),? |today,? (?:we'?re|we are|i'?m|i am) (?:going to|gonna) (?:talk about|build|cover|learn|look at|learn about) )?"
                    r"(?:(?:another|a new|the next|our next) topic,? )?(?:the |lesson )?", "", x) for x in sents]
    opening = " ".join(sents)
    raw = page.evaluate("""() => [...document.querySelectorAll('a[href*="/classroom/"][href*="md="]')].map(a =>
        (a.querySelector('[title]')?.getAttribute('title') || a.innerText || '').trim())""")
    names = sorted({re.sub(r"^\(draft\)\s*", "", n, flags=re.I).strip() for n in raw if n}, key=lambda n: -len(n))   # the lesson's own spelling
    keys = [(n, " ".join(LA.norm(t) for t in LA.WORD.findall(n))) for n in names]
    for n, key in keys:
        if key and len(key) >= 4 and any(f"{h} ".startswith(f"{key} ") for h in heads[:6]):
            if site:
                site.log(f"lesson: «{n}» (she says it as the opening's title)")
            return n
    # «build number four» / «the fourth build» / «workflow 4» (the ASR hears «build» as «bill»): the lesson «Your fourth workflow»
    ORD = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"]
    NUM = {w: i for i, w in enumerate(["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"])}
    head = " ".join(opening.split()[:40])
    m = re.search(r"\b(?:build|bill|workflow|lesson)s? (?:number )?(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b", head) or \
        re.search(r"\b(first|second|third|fourth|forth|fifth|sixth|seventh|eighth|ninth|tenth) (?:build|bill|workflow|lesson)\b", head)
    if m:
        g = m.group(1).replace("forth", "fourth")
        i = ORD.index(g) if g in ORD else (int(g) - 1 if g.isdigit() else NUM.get(g, -1))
        if 0 <= i < len(ORD):
            hit = [n for n, key in keys if ORD[i] in key.split() and ("workflow" in key.split() or "build" in key.split())]
            if len(hit) == 1:
                if site:
                    site.log(f"lesson: «{hit[0]}» (she says «{m.group(0)}» in the opening)")
                return hit[0]
    return None


def _module_alias(page, site=None):
    """her 2026-10-26: she published the n8n module, «(Draft) n8n accelerator» became «n8n accelerator» and every publish stopped. The same module with or without its prefix is the same module."""
    global SKOOL_MODULE
    if page.get_by_text(SKOOL_MODULE, exact=True).count():
        return
    alt = re.sub(r"^\(draft\)\s*", "", SKOOL_MODULE, flags=re.I) if SKOOL_MODULE.lower().startswith("(draft)") else f"(Draft) {SKOOL_MODULE}"
    if page.get_by_text(alt, exact=True).count():
        if site:
            site.log(f"skool: module «{SKOOL_MODULE}» is now called «{alt}»")
        SKOOL_MODULE = alt
        return
    # 2026-10-27: she renamed «AI for media» to «AI for media (Work in progress)» and the Seedance publish stopped: a status she adds in
    # brackets after the name (or takes off) is the same module too
    base = re.sub(r"\s*\([^)]{1,30}\)\s*$", "", re.sub(r"^\(draft\)\s*", "", SKOOL_MODULE, flags=re.I)).strip()
    loc = page.get_by_text(re.compile(r"^\s*(\(draft\)\s*)?" + re.escape(base) + r"(\s*\([^)]{1,30}\))?\s*$", re.I))
    if base and loc.count():
        alt = loc.first.inner_text().strip()
        if site:
            site.log(f"skool: module «{SKOOL_MODULE}» is now called «{alt}»")
        SKOOL_MODULE = alt


def _ask_claude(site, out):
    """the small decisions (which module, which page): ONE cheap Claude call each, None when it cannot answer (the deterministic fallback decides)"""
    def ask(prompt):
        try:
            sys.path.insert(0, str(ROOT / "workflows")); from skool_common import claude_json
            obj, _ = claude_json(prompt, model="sonnet", budget=0.5, log=str(Path(out) / "target-claude.txt"))
            return obj
        except BaseException as e:                               # SystemExit included: a usage-limit stop must not end a publish that has a fallback
            site.log(f"target: Claude did not answer ({str(e)[:90]}): the fallback decides")
            return None
    return ask


def opening_of(job, n=220):
    try:
        sys.path.insert(0, str(ROOT / "workflows")); import loom_align as LA
        return " ".join(w for w in LA.job_words(job)[:n] if w)
    except BaseException:
        return ""


def resolve_target(page, a, site, warnings, result, out):
    """E96 (her 2026-10-26, «claude must decide these autonomously»): the module, its Loom folder and (below, in the lesson pick) the page. A SKOOL_MODULE in the environment
    wins; otherwise workflows/skool-targets.json lists the modules and workflows/skool_target.py decides (Claude, then keywords, then the first). The module name is found on
    the page WITH or WITHOUT its «(Draft) » prefix (she publishes a module and its name changes: the n8n one did, and the lane stopped)."""
    global SKOOL_MODULE, LOOM_FOLDER
    sys.path.insert(0, str(ROOT / "workflows")); import skool_target as ST
    if os.environ.get("SKOOL_MODULE"):
        result["target"] = {"module": SKOOL_MODULE, "how": "set in the environment"}; return
    present = []
    for m in ST.load()["modules"]:
        for nm in (f"(Draft) {m['module']}", m["module"]):
            try:
                if page.get_by_text(nm, exact=True).count():
                    present.append((m, nm)); break
            except Exception:
                pass
    if not present:
        warnings.append("target: none of the modules in workflows/skool-targets.json is on the classroom page; the default module is tried")
        return
    opening = opening_of(a.job) if a.job else ""
    name, how = ST.choose_module([m for m, _ in present], a.title or "", opening, _ask_claude(site, out))
    m, nm = next((m, nm) for m, nm in present if m["module"] == name)
    SKOOL_MODULE = nm
    if m.get("loom_folder") and not os.environ.get("LOOM_FOLDER"):
        LOOM_FOLDER = m["loom_folder"]
    result["target"] = {"module": nm, "loom_folder": LOOM_FOLDER, "how": how}
    site.log(f"target: module «{nm}» ({how})")


def pick_existing_page(page, a, site, warnings, out):
    """a page she did not name: an EXISTING one named like the job / the title (her rule 2026-10-16), used only when it is empty or holds a video this job made
    (E96: never another lesson's video). -> the page's plain name or None"""
    sys.path.insert(0, str(ROOT / "workflows")); import skool_target as ST
    rows = skool_lessons(page)
    hit = ST.choose_page(rows, Path(a.job).name if a.job else "", a.title or "", opening_of(a.job) if a.job else "", _ask_claude(site, out))
    if not hit:
        return None
    name, href, how = hit
    page.goto("https://www.skool.com" + href if href.startswith("/") else href, wait_until="domcontentloaded"); settle(page, 3000)
    ok, foreign = ST.page_is_usable(page.content(), ST.own_loom_ids(a.job) if a.job else set())
    if not ok:
        warnings.append(f"lesson: the page «{name}» ({how}) already holds another video ({foreign[0]}): not touched; a new Draft page «{a.title}» is made instead (say the lesson's name in the first sentence, or pass --lesson)")
        return None
    site.log(f"lesson: existing page «{name}» ({how}); it is empty or holds this job's own video")
    try:                                                          # the lesson's OWN spelling (capitals, emoji): it becomes Loom's title, as in pick_lesson
        raw = page.evaluate("""() => [...document.querySelectorAll('a[href*="/classroom/"][href*="md="]')].map(a =>
            (a.querySelector('[title]')?.getAttribute('title') || a.innerText || '').trim())""")
        own = next((re.sub(r"^\(draft\)\s*", "", n, flags=re.I).strip() for n in raw if _plain(n) == name), None)
    except Exception:
        own = None
    return own or name


def skool_row_button(page, text):
    """the round «...» button that appears right of a module header when it is hovered"""
    el = page.get_by_text(text, exact=True).first
    bb = el.bounding_box()
    if not bb:
        return None
    cy = bb["y"] + bb["height"] / 2
    page.mouse.move(bb["x"] + 30, cy); page.wait_for_timeout(700)
    pts = page.evaluate("""([x, y]) => [...document.querySelectorAll('button')].map(b => {const r = b.getBoundingClientRect();
        return [r.x + r.width / 2, r.y + r.height / 2, r.width]}).filter(v => v[2] > 0 && v[0] > x && v[0] < x + 320 && Math.abs(v[1] - y) < 20)""",
        [bb["x"] + bb["width"], cy])
    return pts[0][:2] if pts else None


def skool_open_editor(site, page, lesson_plain):
    """the lesson page's pencil (the only button inside the title card, right of the lesson list)"""
    h = page.evaluate_handle("""([name]) => {
        const leaf = [...document.querySelectorAll('*')].find(e => e.children.length === 0 && e.textContent.trim().toLowerCase() === name
            && !e.closest('a[href*="md="]') && e.getBoundingClientRect().x > 600);
        if (!leaf) return null;
        let n = leaf;
        while (n && !n.querySelector('button')) n = n.parentElement;
        const bs = n ? n.querySelectorAll('button') : []; return bs.length ? bs[bs.length - 1] : null; }""", [lesson_plain])
    el = h.as_element()
    if el is None:
        site.snap(page, "skool", "no-pencil"); return False
    el.click(force=True); page.wait_for_timeout(2000)
    if page.locator('input[placeholder="Title"]').count() == 0:
        site.snap(page, "skool", "pencil-no-editor"); return False
    return True


def skool_ensure_draft(site, page):
    """the editor's state control is a button whose label IS the state: «Draft» or «Published» (read 2026-10-15). A page Skool creates
    is Published: set it to Draft here, before SAVE. Never the other direction."""
    btn = page.get_by_role("button", name=re.compile(r"^(Draft|Published)$")).first
    if not btn.count():
        return "no Draft control"
    before = btn.inner_text().strip()
    if before == "Draft":
        return "already a draft"
    btn.click(force=True); page.wait_for_timeout(800)
    after = page.get_by_role("button", name=re.compile(r"^(Draft|Published)$")).first.inner_text().strip()
    site.snap(page, "skool", "draft-toggled")
    if after != "Draft":
        raise Step("skool", f"the Draft toggle did not switch to draft (label {before!r} -> {after!r}); nothing saved")
    site.log("skool: Draft toggle set (the page was created as Published)")
    return "set to draft"


def skool_remove_video(site, page, old_id):
    """in the open editor: the video block (iframe / preview holding the old id, or the first media block) -> its remove button, clicked through the DOM"""
    site.snap(page, "skool", "remove-before")
    for attempt in range(2):
        hit = page.evaluate("""([oid]) => {
            const root = document.querySelector('input[placeholder="Title"]')?.closest('form, [class]')?.parentElement || document.body;
            let blk = [...document.querySelectorAll('iframe, video, img, div')].find(e => (e.src || e.getAttribute('src') || '').includes(oid)
                      || (e.style && e.style.backgroundImage || '').includes(oid));
            if (!blk) blk = document.querySelector('iframe[src*="loom.com"]');
            if (!blk) return 'no block';
            let n = blk;
            for (let d = 0; d < 6 && n; d++) {
                const bs = [...n.querySelectorAll('button')].filter(b => !b.closest('[role=toolbar]'));
                if (bs.length) { bs[bs.length - 1].click(); return 'clicked ' + (bs[bs.length - 1].getAttribute('aria-label') || bs.length); }
                n = n.parentElement;
            }
            return 'no button near the block'; }""", [old_id])
        page.wait_for_timeout(1200); site.snap(page, "skool", f"remove-after-{attempt}")
        site.log(f"skool: remove attempt {attempt}: {hit}")
        if "clicked" in hit:
            conf = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^(remove|delete|yes|confirm)$", re.I))], 2000)
            if conf is not None:
                conf.click(force=True); page.wait_for_timeout(1000)
        gone = old_id not in page.content() or not page.locator(f'iframe[src*="{old_id}"]').count()
        av = page.get_by_role("button", name=re.compile(r"^add video$", re.I)).first
        if gone and av.count() and av.is_enabled():
            return True
    return False


def skool_add_video(site, page, share):
    """the editor toolbar's «Add video» button (the ADD dropdown holds resources, not the video) -> the link field -> confirm"""
    av = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^add video$", re.I))], 8000)
    if av is None:
        raise Step("skool", "no «Add video» button in the editor toolbar (see skool-editor)")
    av.click(force=True); page.wait_for_timeout(1500); site.snap(page, "skool", "add-video")
    box = first_visible(page, ['input[placeholder*="link" i]', 'input[placeholder*="loom" i]', 'input[placeholder*="youtube" i]', 'input[placeholder*="url" i]',
                               'input[placeholder*="paste" i]', 'input[type="url"]', 'input:focus', 'textarea:focus'], 6000)
    if box is None:
        raise Step("skool", "no link field after «Add video» (see skool-add-video)")
    box.click(); box.fill(share); page.wait_for_timeout(3000); site.snap(page, "skool", "link-pasted")
    # the dialog's «Add» (exact case: the editor's own «ADD» resources dropdown sits earlier in the DOM and a case-insensitive match hit it, 2026-10-15)
    ok = first_visible(page, [lambda p: p.get_by_role("button", name="Add", exact=True)], 4000)
    if ok is None or not ok.is_enabled():
        site.snap(page, "skool", "add-disabled")
        raise Step("skool", "the video dialog's «Add» button is missing or stayed disabled after the link (see skool-add-disabled)")
    ok.click(force=True); page.wait_for_timeout(2500)
    site.snap(page, "skool", "video-added")
    if page.get_by_role("textbox", name=re.compile(r"loom, vimeo", re.I)).count():
        raise Step("skool", "the video dialog is still open after «Add»: the link was not accepted (see skool-video-added)")


def skool_save(site, page):
    save = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^save$", re.I))], 6000)
    if save is None:
        raise Step("skool", "no SAVE button in the lesson editor (see the last skool snapshot)")
    if not save.is_enabled():
        site.snap(page, "skool", "save-disabled")
        raise Step("skool", "SAVE stayed disabled: nothing was changed in the editor (see skool-save-disabled)")
    save.click(force=True); settle(page, 3500); site.snap(page, "skool", "saved")


def skool_lesson(site, lesson, share, loom_id, warnings, resources=(), description=None, files=(), remove=()):
    """the Draft lesson: the video (one per lesson), then the extras: resources = [(label, url)] each added as a resource link unless the
    page already links that url; description = HTML pasted under the video only while the body is empty. A lesson that already embeds this
    video still gets the extras."""
    page = site.page(); page.set_default_timeout(20_000)
    page.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(page, 3500)
    site.snap(page, "skool", "classroom")
    _module_alias(page, site)
    if not page.get_by_text(SKOOL_MODULE, exact=True).count():
        raise Step("skool", f"module «{SKOOL_MODULE}» not on the classroom page, with or without «(Draft) » (see skool-classroom; workflows/skool-targets.json lists the modules the lane knows)")
    want = _plain(lesson)
    skool_open_module(page, site)
    rows = skool_lessons(page)
    found = [h for n, h in rows if n == want]
    if not found:                                                  # her 2026-10-16: an existing page is UPDATED, never a second one made
        bag = lambda t: set(re.findall(r"[a-z0-9]+", t)) - {"the", "a", "an", "of", "and", "to", "in", "lesson", "page"}
        wb = bag(want)
        scored = sorted(((len(wb & bag(n)) / max(1, len(wb | bag(n))), n, h) for n, h in rows if n != "new page"), reverse=True)
        if scored and scored[0][0] >= 0.6:
            found = [scored[0][2]]; site.log(f"skool: lesson «{lesson}» matched the existing page «{scored[0][1]}» ({scored[0][0]:.0%} of the words)")
            want = scored[0][1]
    created = False; already = False; page_html = ""
    if found:
        href = found[0]
        page.goto("https://www.skool.com" + href if href.startswith("/") else href, wait_until="domcontentloaded"); settle(page, 3000)
        lesson_url = page.url; site.snap(page, "skool", "lesson")
        page_html = page.content()
        already = loom_id in page_html
        if already:
            site.log("skool: the lesson already embeds this Loom video")
        other = [] if already else re.findall(r"loom\.com/embed/([0-9a-f]{32})", page_html)
        if not skool_open_editor(site, page, want):
            site.snap(page, "skool", "no-editor")
            raise Step("skool", "the lesson's pencil did not open the editor (is she an admin in this browser profile? see skool-no-editor)")
        site.snap(page, "skool", "editor")
        if other:                                                      # one video per lesson: Skool greys «Add video» out (2026-10-15, LESSONS D16)
            # a re-cut of the same lesson (her notes 2026-10-16): take the old video out of the editor through the DOM (the hover X is a button
            # inside the video block; a DOM click needs no hover), then the toolbar's Add video is enabled again
            removed = skool_remove_video(site, page, other[0])
            if not removed:
                raise Step("skool", f"lesson «{lesson}» already holds Loom video {other[0]} and its remove control was not reachable (see skool-remove-*): "
                                    f"replace it by hand in the editor (hover the video -> X, then Add video), or --lesson; the new video is {share}")
            site.log(f"skool: old video {other[0]} removed from the editor (re-cut)")
    else:
        # a new page: the module's hover «...» menu -> «Add page in folder» creates «New page» at once (toast «Page added»); adopt it
        # through its pencil (a leftover «New page» from an earlier run is adopted the same way, never a second one made)
        leftover = [h for n, h in skool_lessons(page) if n == "new page"]
        if not leftover:
            pt = skool_row_button(page, SKOOL_MODULE)
            if pt is None:
                raise Step("skool", f"no «...» button beside the module «{SKOOL_MODULE}» (see skool-classroom)")
            page.mouse.click(*pt); page.wait_for_timeout(1000); site.snap(page, "skool", "module-menu")
            item = first_visible(page, [lambda p: p.get_by_text(re.compile(r"add page in folder", re.I))], 4000)
            if item is None:
                raise Step("skool", "the module menu has no «Add page in folder» (see skool-module-menu)")
            item.click(force=True); settle(page, 2500); site.snap(page, "skool", "new-page")
            page.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(page, 3000)
            leftover = [h for n, h in skool_lessons(page) if n == "new page"]
            if not leftover:
                raise Step("skool", "«Add page in folder» did not list a «New page» (see skool-new-page)")
        href = leftover[0]
        page.goto("https://www.skool.com" + href if href.startswith("/") else href, wait_until="domcontentloaded"); settle(page, 3000)
        if not skool_open_editor(site, page, "new page"):
            raise Step("skool", "the new page's pencil did not open the editor (see skool-pencil-no-editor)")
        box = first_visible(page, ['input[placeholder="Title"]'], 6000)
        box.click(); box.fill(lesson); page.wait_for_timeout(500); created = True
        site.log(f"skool: new page in «{SKOOL_MODULE}» renamed to «{lesson}»")
    # a page the lane just made is set to Draft; a page that already existed keeps HER state (2026-10-28: re-publishing «🎬 Sound effects»,
    # which she had published herself, would have taken it off the classroom)
    draft = skool_ensure_draft(site, page) if created else "kept (an existing page keeps her Draft / Published state)"
    site.snap(page, "skool", "editor")
    if not already:
        skool_add_video(site, page, share)
    extras = {}
    for label, url in resources:                                    # 2026-10-28: every resource (AI Filmmaking: the guide + the Hooks PDF)
        key = "resource" if len(resources) == 1 else "resource:" + label
        if url in page_html:
            site.log(f"skool: the lesson already links {url}: resource left alone"); extras[key] = "already"
        else:
            skool_resource_link(site, page, label, url); extras[key] = "added"
    for label, path in files:
        if page.get_by_text(label[:RESOURCE_LABEL_MAX], exact=True).count():
            site.log(f"skool: the lesson already lists a resource «{label[:RESOURCE_LABEL_MAX]}»: file left alone"); extras["file:" + label] = "already"
        else:
            skool_resource_file(site, page, path, label); extras["file:" + label] = "added"
    for label in remove:
        extras["remove:" + label] = "removed" if skool_remove_resource(site, page, label) else "not listed"
    if description:
        extras["description"] = "pasted" if skool_description(site, page, description) else "the body already holds text: left alone"
        if extras["description"] != "pasted":
            warnings.append("skool: the lesson body already holds text, the generated description was not pasted (review/publish/description.html)")
    if already and not any(v in ("added", "pasted", "removed") for v in extras.values()):
        page.close()
        return {"lesson_url": lesson_url, "created": False, "already": True, "extras": extras}
    skool_save(site, page)
    # read back: find the lesson again by name, open it, the embed must carry the id
    page.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(page, 3000)
    found = [h for n, h in skool_lessons(page) if n == want]
    if not found:
        site.snap(page, "skool", "readback-missing")
        raise Step("skool", f"after saving, no lesson named «{lesson}» is listed under the classroom (see skool-readback-missing)")
    href = found[0]
    raw_name = page.evaluate("""([h]) => { const a = document.querySelector('a[href="' + h + '"]'); return a ? a.innerText.trim() : '' }""", [href])
    is_draft = raw_name.lower().startswith("(draft)")
    page.goto("https://www.skool.com" + href if href.startswith("/") else href, wait_until="domcontentloaded"); settle(page, 3500)
    lesson_url = page.url
    html = page.content()
    ok = loom_id in html or page.locator(f'iframe[src*="{loom_id}"]').count() > 0
    site.snap(page, "skool", "readback")
    page.close()
    if not ok:
        raise Step("skool", f"the lesson page {lesson_url} does not embed Loom {loom_id} after saving (see skool-readback)")
    for _label, url in resources:
        if url not in html:
            raise Step("skool", f"the lesson page {lesson_url} does not link the resource {url} after saving (see skool-readback)")
    for label, _p in files:
        if label[:RESOURCE_LABEL_MAX] not in page_text_of(html):
            raise Step("skool", f"the lesson page {lesson_url} does not list the resource file «{label}» after saving (see skool-readback)")
    for label in remove:
        if extras.get("remove:" + label) == "removed" and label in page_text_of(html):
            raise Step("skool", f"the lesson page {lesson_url} still lists «{label}» after the removal was saved (see skool-readback)")
    if extras.get("description") == "pasted":
        probe = paste_probe(description)
        if probe and probe not in __import__("html").unescape(re.sub(r"\s+", " ", page_text_of(html))):
            raise Step("skool", f"the lesson page {lesson_url} does not show the pasted text after saving (see skool-readback)")
    if created and not is_draft:
        raise Step("skool", f"the lesson «{lesson}» is listed WITHOUT the (Draft) prefix after saving ({lesson_url}): check its Draft toggle")
    site.log(f"skool: lesson «{lesson}» embeds {loom_id} ✓, listed as {'a Draft' if is_draft else 'Published (her state, kept)'} ✓ ({lesson_url})")
    return {"lesson_url": lesson_url, "created": created, "already": already, "draft": draft, "extras": extras}


# ------------------------------------------------------------------ the lesson's extras: the resource Doc, the text under the video
DRIVE_FOLDER = "1a_q_WtKxCBeQG6w3vu9n9svnOlZbS7wo"   # her Drive folder «AI Guild» (lesson_doc.FOLDER_ID)
RESOURCE_LABEL_MAX = 34                                                        # Skool's resource-link label limit (read 2026-10-15)


def drive_share_folder(site, folder_id, warnings):
    """ONCE: the Drive folder's general access -> «Anyone with the link», Viewer, so every lesson Doc made inside opens for every member
    (her ask 2026-10-16: «share it anyone can view publicly in my drive»). Drive's share dialog lives in an iframe (drivesharing/driveshare);
    its General access control is a button «<state> change general access», the two states are plain text options. Idempotent."""
    page = site.page(); page.set_default_timeout(20_000)
    page.goto(f"https://drive.google.com/drive/folders/{folder_id}", wait_until="domcontentloaded"); settle(page, 6000)
    site.snap(page, "drive", "folder")
    # the folder name in the breadcrumb is a button that opens the folder menu; its label is the folder's name
    title = page.title().split(" - ")[0].strip()
    btn = page.get_by_role("button", name=re.compile("^" + re.escape(title), re.I))
    if not btn.count():
        raise Step("drive", f"no folder-name button «{title}» on the Drive page (signed out? see drive-folder)")
    btn.first.click(); page.wait_for_timeout(1500)
    page.get_by_role("menuitem", name=re.compile(r"^share", re.I)).first.hover(); page.wait_for_timeout(1200)
    items = page.get_by_role("menuitem", name=re.compile(r"^share", re.I)); bb = items.nth(items.count() - 1).bounding_box()
    page.mouse.click(bb["x"] + 30, bb["y"] + bb["height"] / 2); page.wait_for_timeout(6000)
    fr = next((f for f in page.frames if "drivesharing/driveshare" in f.url), None)
    if fr is None:
        site.snap(page, "drive", "no-share-dialog"); raise Step("drive", "the Share dialog did not open (see drive-no-share-dialog)")
    dlg = fr.get_by_role("dialog").first
    state = dlg.get_by_role("button", name=re.compile(r"change general access", re.I)).first
    before = (state.get_attribute("aria-label") or state.inner_text()).strip()
    changed = False
    if not re.match(r"anyone with the link", before, re.I):
        state.click(); page.wait_for_timeout(1500)
        fr.get_by_text("Anyone with the link", exact=True).last.click(); page.wait_for_timeout(2500); changed = True
    role = dlg.get_by_role("button", name=re.compile(r"change link permission", re.I))
    if role.count() and not re.match(r"viewer", (role.first.get_attribute("aria-label") or role.first.inner_text()).strip(), re.I):
        role.first.click(); page.wait_for_timeout(1000)
        fr.get_by_text("Viewer", exact=True).last.click(); page.wait_for_timeout(1500); changed = True
    site.snap(page, "drive", "share-dialog")
    after = (dlg.get_by_role("button", name=re.compile(r"change general access", re.I)).first.get_attribute("aria-label") or "").strip()
    dlg.get_by_role("button", name=re.compile(r"^done$", re.I)).first.click(); page.wait_for_timeout(3000)
    page.close()
    if not re.match(r"anyone with the link", after, re.I):
        raise Step("drive", f"general access reads «{after}» after the change (see drive-share-dialog)")
    site.log(f"drive: folder {folder_id} general access: {after} ({'changed' if changed else 'already so'})")
    return {"folder": folder_id, "access": after, "changed": changed}


def make_resource(site, path_or_url, lesson, out, warnings):
    """--resource: a URL is used as is; a document (.docx/.txt/.md) becomes the designed lesson Doc in her AI Guild folder, named after the
    lesson (workflows/lesson_doc.py, her 10/10 design of 2026-10-17): built, proven in a private test folder, then made (or, when a Doc of that
    name is already there, updated in place: same link), read back and copied out for real. It runs IN this browser: the publish profile is
    the one signed in to Drive, and a second browser cannot open the same profile. Returns (label, url)."""
    label = lesson[:RESOURCE_LABEL_MAX]
    if re.match(r"https?://", path_or_url):
        return label, path_or_url
    src = Path(path_or_url).expanduser()
    if not src.exists():
        raise Step("resource", f"{src} does not exist")
    import importlib.util
    spec = importlib.util.spec_from_file_location("lesson_doc", ROOT / "workflows/lesson_doc.py")
    ld = importlib.util.module_from_spec(spec); spec.loader.exec_module(ld)
    page = site.page()
    try:
        d = ld.publish(src, lesson, out / "lesson-doc", parent=DRIVE_FOLDER, page=page)
    except (SystemExit, Exception) as e:                    # ProofError included: nothing public is linked when the proof fails
        raise Step("resource", f"lesson_doc: {e}")
    finally:
        page.close()
    site.log(f"resource: Google Doc «{lesson}» {d['url']} ({'updated in place' if d['updated'] else 'new'}, from {src.name}; "
             f"proof: prompt {d['proof']['prompt_chars']} chars = hers, copied out identical: {d['proof']['copied_chars']})")
    return label, d["url"]


DESCRIPTION_PROMPT = """You write the text that sits under the video of a lesson in a Skool classroom: Gabriela Macovei's «n8n accelerator» in her
community AI Guild. Register: the Maker School classroom. Plain, direct, second person, confident; a teacher talking to a member who has just
watched the video; short paragraphs; concrete nouns; no hype, no emojis, no «in this lesson we will».

Write it as HTML for a simple editor, using ONLY <p>, <strong>, <h3>, <ul>, <li>:
1. Two or three short opening paragraphs: what this lesson builds and why it matters. At most one <strong> phrase per paragraph, on the key idea.
2. <h3>The flow in a nutshell</h3> then a <ul>: one <li> per node or step she actually builds, in order, starting with the <strong>node name</strong>
   as she names it in the video, then one sentence of what it does.
3. <h3>Why this matters for business</h3>: one or two paragraphs.
4. A closing paragraph of one or two sentences: what the member can do now, or what comes next.

Hard rules:
- No em dashes and no en dashes anywhere. Use commas, full stops or brackets.
- Never quote, paste or paraphrase the prompts themselves{prompt_note}.
- Only what the video shows (the transcript is below). Do not invent nodes, numbers or results.
- 150 to 260 words in total. Spelling consistent with the transcript.

Lesson: «{lesson}»

Transcript of the finished video:
{transcript}

Answer with ONE JSON object and nothing else: {{"html": "<the HTML>"}}"""


def lesson_description(job, lesson, out, has_resource, model="sonnet"):
    """the text under the video, written from the cut transcript in the Maker School register (her ask 2026-10-16); checked: no dashes, no
    prompt text, only the allowed tags, 120-320 words. Writes <out>/description.html. Returns the HTML."""
    sys.path.insert(0, str(ROOT / "workflows"))
    from skool_common import claude_json
    import loom_align
    words = loom_align.job_words(job)
    transcript = " ".join(w for w in words if w)
    note = " (they are in the resource attached to the lesson: say so in one short sentence where it fits)" if has_resource else ""
    prompt = DESCRIPTION_PROMPT.format(prompt_note=note, lesson=lesson, transcript=transcript[:24000])
    Path(out).mkdir(parents=True, exist_ok=True)
    last = ""
    for attempt in range(3):
        obj, cost = claude_json(prompt if attempt == 0 else prompt + f"\n\n(Your previous answer broke a rule: {last}. Answer again.)", model=model, budget=1.0,
                                log=str(Path(out) / "description-claude.txt"))
        html = (obj.get("html") or "").strip()
        why = description_problem(html)
        if not why:
            Path(out).mkdir(parents=True, exist_ok=True)
            (Path(out) / "description.html").write_text(html, encoding="utf-8")
            return html
        last = why
    raise Step("description", f"the lesson text broke a rule three times: {last}")


def description_problem(html):
    """'' when the text passes, else the broken rule"""
    if not html:
        return "empty"
    if "—" in html or "–" in html:
        return "an em or en dash"
    tags = set(re.findall(r"</?([a-zA-Z0-9]+)", html))
    bad = tags - {"p", "strong", "h3", "ul", "li", "br", "em", "b"}
    if bad:
        return f"tags not allowed: {sorted(bad)}"
    n = len(re.sub(r"<[^>]+>", " ", html).split())
    if not 120 <= n <= 320:
        return f"{n} words (120 to 320 expected)"
    if "{{" in html:
        return "an n8n expression (prompt text?)"
    return ""


def skool_body_text(page):
    ed = page.locator('.tiptap[contenteditable="true"], [contenteditable="true"].skool-editor2').first
    return (ed.inner_text() if ed.count() else "").strip()


def skool_resource_link(site, page, label, url):
    """the editor's ADD dropdown -> «Add resource link» -> Label + URL -> Add. The dropdown's entries sit in intercepting divs: clicked by
    their centre (2026-10-15)."""
    add = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^add$", re.I))], 8000)
    if add is None:
        raise Step("skool", "no ADD dropdown in the lesson editor (see skool-editor)")
    add.click(force=True); page.wait_for_timeout(1000); site.snap(page, "skool", "add-menu")
    entry = page.get_by_text("Add resource link", exact=True).last
    if not entry.count():
        raise Step("skool", "the ADD dropdown has no «Add resource link» (see skool-add-menu)")
    bb = entry.bounding_box(); page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); page.wait_for_timeout(1200)
    lab = first_visible(page, [lambda p: p.get_by_role("textbox", name="Label", exact=True)], 6000)
    if lab is None:
        site.snap(page, "skool", "no-link-dialog"); raise Step("skool", "no «Label» field after «Add resource link» (see skool-no-link-dialog)")
    lab.click(); lab.fill(label[:RESOURCE_LABEL_MAX])
    ub = page.get_by_role("textbox", name="URL", exact=True).first; ub.click(); ub.fill(url); page.wait_for_timeout(800)
    site.snap(page, "skool", "link-dialog")
    ok = page.get_by_role("button", name="Add", exact=True).first
    if not ok.is_enabled():
        raise Step("skool", "the resource dialog's «Add» stayed disabled (see skool-link-dialog)")
    ok.click(force=True); page.wait_for_timeout(1500)
    if page.get_by_role("textbox", name="URL", exact=True).count():
        raise Step("skool", "the resource dialog is still open after «Add» (see skool-link-dialog)")
    site.snap(page, "skool", "link-added")
    site.log(f"skool: resource link «{label[:RESOURCE_LABEL_MAX]}» -> {url}")


def paste_probe(html):
    """the words the paste check looks for in the editor: the first sentence of the first block, whitespace collapsed. Blocks are split
    BEFORE the tags go (2026-10-28, AI Filmmaking: «<p>The 6 steps</p><ul><li>1. Story» read as «The 6 steps1» and failed a paste that
    had landed, the editor shows the two blocks on two lines)"""
    blocks = re.sub(r"<[^>]+>", "", re.sub(r"</(p|li|h[1-6]|div|ul|ol)>|<br\s*/?>", "\n", html, flags=re.I))
    line = next((re.sub(r"\s+", " ", b).strip() for b in blocks.split("\n") if b.strip()), "")
    return __import__("html").unescape(line).split(". ")[0][:40].strip()


def skool_description(site, page, html):
    """the text under the video: HTML on the clipboard (text/html keeps <h3>/<strong>/<ul>, 2026-10-15), pasted into the EMPTY editor
    body; a body that already holds her words is never touched (returns False)."""
    if skool_body_text(page):
        return False
    site.ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://www.skool.com")
    plain = re.sub(r"<[^>]+>", "", html)
    ok = page.evaluate("""async ([html, plain]) => { try { const item = new ClipboardItem({'text/html': new Blob([html], {type: 'text/html'}),
        'text/plain': new Blob([plain], {type: 'text/plain'})}); await navigator.clipboard.write([item]); return 'ok'; } catch (e) { return 'failed: ' + e; } }""", [html, plain])
    if ok != "ok":
        raise Step("skool", f"clipboard write for the lesson text {ok}")
    ed = page.locator('.tiptap[contenteditable="true"], [contenteditable="true"].skool-editor2').first
    ed.click(); page.wait_for_timeout(400); page.keyboard.press("Meta+v"); page.wait_for_timeout(1500)
    got = re.sub(r"\s+", " ", skool_body_text(page))
    first = paste_probe(html)
    if first and first not in got:
        site.snap(page, "skool", "paste-missing"); raise Step("skool", "the lesson text did not land in the editor (see skool-paste-missing)")
    site.snap(page, "skool", "description-pasted")
    site.log(f"skool: lesson text pasted ({len(plain.split())} words)")
    return True



# ------------------------------------------------------------------ the n8n workflow: a resource FILE on the lesson (her ask 2026-10-16, «friction free»)
def env_value(key, default=""):
    """a key of the project's .env (never printed); a worktree under .claude/worktrees/ reads the main checkout's .env"""
    cands = [ROOT / ".env"] + [p / ".env" for p in ROOT.parents if (p / ".git").is_dir() and p != ROOT]
    for f in cands:
        try:
            for l in f.read_text().splitlines():
                if l.startswith(key + "=") and l.split("=", 1)[1].strip():
                    return l.split("=", 1)[1].strip().strip('"\'')
        except Exception:
            pass
    return os.environ.get(key, default)


def n8n_workflows(host, key):
    """every workflow of her n8n (public API, X-N8N-API-KEY): [{id, name, updatedAt, ...}]"""
    import urllib.request
    out, cursor = [], None
    while True:
        url = host.rstrip("/") + "/api/v1/workflows?limit=250" + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(url, headers={"X-N8N-API-KEY": key, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.load(r)
        out += d.get("data", [])
        cursor = d.get("nextCursor")
        if not cursor:
            return out


def n8n_pull(selector, lesson, out, before_ts=None, warnings=None):
    """`--workflow auto` or `--workflow <name>`: the workflow straight from her n8n (N8N_HOST + N8N_API_KEY in .env), written as an import
    file (name, nodes, connections, settings, pinData, meta: what n8n's own Download writes) to <out>/<slug>.json. `auto` = the workflow
    whose name shares the most words with the lesson's name, else the one last updated before the recording ended (before_ts, +1 h slack):
    she films right after building. Returns (path, name, how)."""
    host, key = env_value("N8N_HOST"), env_value("N8N_API_KEY")
    if not host or not key:
        raise Step("workflow", "no N8N_HOST / N8N_API_KEY in .env (n8n -> Settings -> n8n API -> Create an API key; paste both lines into .env once)")
    wfs = n8n_workflows(host, key)
    if not wfs:
        raise Step("workflow", f"{host} lists no workflows")
    norm = lambda t: set(re.findall(r"[a-z0-9]+", (t or "").lower())) - {"the", "a", "an", "of", "and", "my", "your", "workflow", "flow", "n8n", "v", "copy"}
    pick, how = None, ""
    if selector.lower() != "auto":
        exact = [w for w in wfs if (w.get("name") or "").strip().lower() == selector.strip().lower()]
        pick = exact[0] if exact else None
        if pick is None:
            scored = sorted(((len(norm(selector) & norm(w.get("name"))), w) for w in wfs), key=lambda x: -x[0])
            if scored and scored[0][0] > 0:
                pick = scored[0][1]
        how = f"named «{selector}»"
        if pick is None:
            raise Step("workflow", f"no n8n workflow named «{selector}» (names: {', '.join((w.get('name') or '?')[:30] for w in wfs[:12])}{'…' if len(wfs) > 12 else ''})")
    else:
        scored = sorted(((len(norm(lesson) & norm(w.get("name"))), w.get("updatedAt") or "", w) for w in wfs), key=lambda x: (-x[0], x[1]), reverse=False)
        best = max(scored, key=lambda x: (x[0], x[1]))
        if best[0] > 0:
            pick, how = best[2], f"its name matches the lesson «{lesson}»"
        else:
            from datetime import datetime, timezone
            limit = (before_ts or time.time()) + 3600
            dated = [w for w in wfs if w.get("updatedAt")]
            stamp = lambda w: datetime.fromisoformat(w["updatedAt"].replace("Z", "+00:00")).timestamp()
            # her 2026-10-16 lesson «Prompting Fundamentals» got «Second Flow» (touched a day earlier) attached: by time means the workflow she built
            # right before filming, so only one updated in the 6 h before the recording ended qualifies; none = no workflow for this lesson
            cands = [w for w in dated if limit - 7 * 3600 <= stamp(w) <= limit]
            if not cands:
                raise Step("workflow", f"no n8n workflow matches «{lesson}» by name and none was updated in the 6 h before the recording: nothing attached "
                                       f"(a lesson without a workflow; pass --workflow \"<name>\" to force one)")
            pick = max(cands, key=stamp); how = "the workflow last updated before the recording ended (no name matched the lesson)"
            if warnings is not None:
                warnings.append(f"workflow: n8n workflow picked by time, not by name: «{pick.get('name')}» (updated {pick.get('updatedAt')}); pass --workflow \"<name>\" if that is wrong")
    import urllib.request
    req = urllib.request.Request(host.rstrip("/") + f"/api/v1/workflows/{pick['id']}", headers={"X-N8N-API-KEY": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        full = json.load(r)
    doc = {k: full[k] for k in ("name", "nodes", "connections", "settings", "pinData", "meta") if k in full}
    name = full.get("name") or lesson
    path = Path(out) / (re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip() or slug(lesson)) 
    path = path.with_suffix(".json"); Path(out).mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return path, name, how


def workflow_label(path, fallback, name=None):
    """the resource file's label (what members see): «<workflow name> (n8n JSON)» within Skool's 34 chars; a long name is cut at its
    colon / dash, else at a word boundary («Your Second Workflow: Workflow vs AI Agent» -> «Your Second Workflow (n8n JSON)»)"""
    if name is None:
        try:
            name = json.load(open(path)).get("name") or ""
        except Exception:
            name = ""
    base = (name or Path(path).stem or fallback).strip()
    tag = " (n8n JSON)"
    room = RESOURCE_LABEL_MAX - len(tag)
    if len(base) > room:
        head = re.split(r"\s*[:\-–—|]\s*", base, maxsplit=1)[0].strip()
        if 0 < len(head) <= room:
            base = head
        else:
            cut = base[:room]
            base = (cut[:cut.rfind(" ")] if " " in cut else cut).rstrip(" :-–—|,.")
    return (base + tag)[:RESOURCE_LABEL_MAX]


def skool_resource_file(site, page, path, label):
    """ADD -> «Add resource file» opens the file chooser at once; the file set, a dialog shows the file name + textbox «Label» + Add
    (disabled until the label); Add lists the file under Resources; SAVE later. Read 2026-10-16."""
    add = first_visible(page, [lambda p: p.get_by_role("button", name=re.compile(r"^add$", re.I))], 8000)
    if add is None:
        raise Step("skool", "no ADD dropdown in the lesson editor (see skool-editor)")
    add.click(force=True); page.wait_for_timeout(1000)
    entry = page.get_by_text("Add resource file", exact=True).last
    if not entry.count():
        raise Step("skool", "the ADD dropdown has no «Add resource file» (see skool-add-menu)")
    bb = entry.bounding_box()
    try:
        with page.expect_file_chooser(timeout=6000) as fc:
            page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
        fc.value.set_files(str(path))
    except Exception as e:
        site.snap(page, "skool", "no-file-chooser"); raise Step("skool", f"«Add resource file» opened no file chooser ({str(e)[:80]}; see skool-no-file-chooser)")
    lab = first_visible(page, [lambda p: p.get_by_role("textbox", name="Label", exact=True)], 15000)
    if lab is None:
        site.snap(page, "skool", "no-file-dialog"); raise Step("skool", "no «Label» field after the file was set (see skool-no-file-dialog)")
    page.wait_for_timeout(500)
    lab.click(); lab.fill(label[:RESOURCE_LABEL_MAX]); page.wait_for_timeout(800)
    site.snap(page, "skool", "file-dialog")
    ok = page.get_by_role("button", name="Add", exact=True).first
    end = time.time() + 60                                   # the upload itself may still be running: Add enables when it is done
    while not ok.is_enabled() and time.time() < end:
        page.wait_for_timeout(1000)
    if not ok.is_enabled():
        raise Step("skool", "the file dialog's «Add» stayed disabled for 60 s (upload not finished? see skool-file-dialog)")
    ok.click(force=True); page.wait_for_timeout(2000)
    if page.get_by_role("textbox", name="Label", exact=True).count():
        raise Step("skool", "the file dialog is still open after «Add» (see skool-file-dialog)")
    if not page.get_by_text(label[:RESOURCE_LABEL_MAX], exact=True).count():
        site.snap(page, "skool", "file-missing"); raise Step("skool", f"«{label}» is not listed under Resources after Add (see skool-file-missing)")
    site.snap(page, "skool", "file-added")
    site.log(f"skool: resource file «{label[:RESOURCE_LABEL_MAX]}» <- {Path(path).name}")


def skool_remove_resource(site, page, label):
    """a resource row's controls show on hover: «...» ~20 px right of the label -> Edit / Move up / Move down / Delete -> confirm «Remove».
    Only ever on her explicit ask (LESSONS D26). Returns True when the row is gone."""
    row = page.get_by_text(label, exact=True).first
    if not row.count():
        return False
    row.scroll_into_view_if_needed(); page.wait_for_timeout(500)
    bb = row.bounding_box()
    page.mouse.move(bb["x"] + 10, bb["y"] + bb["height"] / 2); page.wait_for_timeout(800)
    page.mouse.click(bb["x"] + bb["width"] + 20, bb["y"] + bb["height"] / 2); page.wait_for_timeout(1000)
    d = page.get_by_text("Delete", exact=True)
    if not d.count():
        site.snap(page, "skool", "no-delete-entry"); raise Step("skool", f"no Delete entry in the «...» menu of «{label}» (see skool-no-delete-entry)")
    d.last.scroll_into_view_if_needed(); d.last.click(); page.wait_for_timeout(1200)
    for name in ("Remove", "Delete", "Confirm", "Yes"):
        b = page.get_by_role("button", name=re.compile("^" + name, re.I))
        if b.count() and b.first.is_visible():
            b.first.click(force=True); page.wait_for_timeout(1200); break
    gone = page.get_by_text(label, exact=True).count() == 0
    site.snap(page, "skool", "resource-removed")
    if gone:
        site.log(f"skool: resource «{label}» removed")
    return gone

# ------------------------------------------------------------------ thumbnail
BRAND_CARD = ROOT / "assets/brand/aiguild-loom-thumbnail.png"   # her AI Guild card (1920x1080, the lockup at y 415-664), her pick 2026-10-15


def make_brand_thumb(title, out):
    """her AI Guild brand card + the lesson title centred UNDER the lockup, Inter Black white, soft shadow; the mark itself untouched.
    Opt-in (--thumb-style brand-title): her rule 2026-10-15 is the plain card, nothing on it."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(BRAND_CARD).convert("RGBA"); W, H = im.size
    font_path = ROOT / "assets/fonts/Inter-Black.otf"
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    words = title.split(); maxw = W * 0.72

    def wrap(f):
        lines, cur = [], []
        for w in words:
            if cur and d0.textlength(" ".join(cur + [w]), font=f) > maxw:
                lines.append(" ".join(cur)); cur = [w]
            else:
                cur.append(w)
        return lines + [" ".join(cur)]
    for size in range(84, 44, -4):
        f = ImageFont.truetype(str(font_path), size)
        lines = wrap(f)
        if len(lines) <= 2 and all(d0.textlength(l, font=f) <= maxw for l in lines):
            break
    lh = int(size * 1.2)
    y0 = 760                                                     # under the lockup (its ink ends at y 664), centred block
    txt = Image.new("RGBA", im.size, (0, 0, 0, 0)); sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    for i, line in enumerate(lines):
        x = (W - d0.textlength(line, font=f)) / 2
        ImageDraw.Draw(sh).text((x, y0 + i * lh + 8), line, font=f, fill=(0, 0, 0, 140))
        ImageDraw.Draw(txt).text((x, y0 + i * lh), line, font=f, fill=(255, 255, 255, 255))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(12)))
    im = Image.alpha_composite(im, txt)
    im.convert("RGB").save(out, quality=94)
    return {"thumb": str(out), "style": "brand"}


def make_thumb(video, title, job, out):
    """her best frame (hero-frame.py: eyes open, mouth closed, looking at the lens) + the title in the chapter-card type (Inter Black, white,
    soft blurred shadow) on a dark gradient; 1920x1080 JPEG"""
    from PIL import Image, ImageDraw, ImageFilter
    import numpy as np
    out = Path(out); out.parent.mkdir(parents=True, exist_ok=True)
    t = None
    if job and Path(job).is_dir():
        try:
            # the scorer reads every frame at 1080p and the Mac is often busy: 90 s, then the plain 25 % frame (measured 2026-10-15: fps 2 on a
            # 78 s file did not finish in 10 min on a loaded Mac)
            r = subprocess.run(["uv", "run", str(ROOT / "workflows/hero-frame.py"), str(job), "--raw", str(video), "--all", "--id", "publish-thumb", "--fps", "0.5", "--top", "6"],
                               capture_output=True, text=True, timeout=90)
            cj = Path(job) / "review/hero-frames/publish-thumb.candidates.json"
            if cj.exists():
                cands = json.load(open(cj))["candidates"]
                good = [c for c in cands if not c.get("fails")] or cands
                t = float(good[0]["t"]) if good else None
        except Exception:
            t = None
    d = duration(video)
    if t is None:
        t = min(max(3.0, d * 0.25), max(0.0, d - 3.0))
    tmp = out.with_suffix(".frame.png")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080", str(tmp)], check=True)
    im = Image.open(tmp).convert("RGBA")
    W, H = im.size
    # TOP-LEFT, at most 58 % wide: a screen lesson carries her facecam bottom-right and a talking head sits centre-right, so the
    # top-left corner is the one place the title never covers her (first test 2026-10-15: a bottom title ran over her face bubble)
    from PIL import ImageFont
    font_path = ROOT / "assets/fonts/Inter-Black.otf"
    d0 = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    words = title.split()
    maxw = W * 0.58
    lines, size = [title], 120

    def wrap(f):
        out, cur = [], []
        for w in words:
            if cur and d0.textlength(" ".join(cur + [w]), font=f) > maxw:
                out.append(" ".join(cur)); cur = [w]
            else:
                cur.append(w)
        return out + [" ".join(cur)]
    for size in range(120, 60, -4):
        f = ImageFont.truetype(str(font_path), size)
        lines = wrap(f)
        if len(lines) <= 3 and all(d0.textlength(l, font=f) <= maxw for l in lines):
            break
    f = ImageFont.truetype(str(font_path), size)
    lh = int(size * 1.15)
    x0, y0 = 96, 96
    tw = max(int(d0.textlength(l, font=f)) for l in lines)
    # a soft dark panel behind the text only (never the whole picture): readable on a white app or a bright wall
    panel = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle((x0 - 56, y0 - 40, x0 + tw + 56, y0 + lh * len(lines) + 36), 28, fill=(10, 4, 28, 168))
    im = Image.alpha_composite(im, panel.filter(ImageFilter.GaussianBlur(10)))
    txt = Image.new("RGBA", im.size, (0, 0, 0, 0)); sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    for i, line in enumerate(lines):
        ImageDraw.Draw(sh).text((x0, y0 + i * lh + 10), line, font=f, fill=(0, 0, 0, 150))
        ImageDraw.Draw(txt).text((x0, y0 + i * lh), line, font=f, fill=(255, 255, 255, 255))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(14)))
    im = Image.alpha_composite(im, txt)
    # her violet as the one accent: a short bar under the title
    yb = y0 + lh * len(lines) + 8
    ImageDraw.Draw(im).rounded_rectangle((x0, yb, x0 + 140, yb + 12), 6, fill=(111, 0, 255, 255))
    im.convert("RGB").save(out, quality=92)
    tmp.unlink(missing_ok=True)
    return {"thumb": str(out), "t": round(t, 3)}


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video", nargs="?")
    ap.add_argument("--title", help="the lesson title (Loom title, Skool lesson name unless --lesson)")
    ap.add_argument("--lesson", help="the Skool lesson name (default: the title); «auto» = the lesson whose name she says in the opening of the cut (needs --job)")
    ap.add_argument("--job", help="projects/<job>: the thumbnail's face scoring and the snapshot folder (review/publish)")
    ap.add_argument("--thumb", help="a JPEG for Loom's custom thumbnail")
    ap.add_argument("--auto-thumb", action="store_true", help="make the thumbnail: the AI Guild brand card + the title (her pick 2026-10-15)")
    ap.add_argument("--thumb-style", choices=["brand", "brand-title", "frame"], default="brand",
                    help="brand = her AI Guild card as is (her rule 2026-10-15: 'just AI Guild'); brand-title = the card + the title; frame = her best frame + title")
    ap.add_argument("--login", action="store_true", help="only make sure both sites are signed in (a visible window the first time)")
    ap.add_argument("--loom-url", help="skip the Loom upload: this video is already there")
    ap.add_argument("--no-skool", action="store_true", help="stop after Loom")
    ap.add_argument("--finish-loom", action="store_true", help="with --loom-url + --job [--auto-thumb]: make sure the Loom has its thumbnail and its corrected transcript, retrying (--attempts, --every s apart); notifies only if still missing")
    ap.add_argument("--attempts", type=int, default=3); ap.add_argument("--every", type=int, default=300)
    ap.add_argument("--transcript-only", action="store_true", help="with --loom-url + --job: only the Loom transcript pass (corrections + spell check) on a video already there; touches nothing else")
    ap.add_argument("--fix-transcript", action="store_true", help="correct Loom's transcript from the job's own transcripts in Loom's editor (soft, 3 min cap; needs --job)")
    ap.add_argument("--resource", action="append", default=[], help="a document (.docx/.txt/.md): made into the designed lesson Doc in her AI Guild Drive folder (lesson_doc.py, updated in place when it exists) and linked under the lesson, named after the lesson; a URL is linked as is. Repeatable.")
    ap.add_argument("--resource-label", action="append", default=[], help="the resource link's label (default: the lesson name, 34 chars max); repeatable, one per --resource in order")
    ap.add_argument("--description", help="an HTML file pasted under the video (only while the lesson body is empty)")
    ap.add_argument("--auto-description", action="store_true", help="write the lesson text from the job's transcript, Maker School register (needs --job)")
    ap.add_argument("--workflow", action="append", default=[], help="the n8n workflow as a resource FILE on the lesson: a .json she exported (n8n -> ... -> Download), or «auto» / a workflow name pulled straight from her n8n (N8N_HOST + N8N_API_KEY in .env). Repeatable.")
    ap.add_argument("--remove-resource", action="append", default=[], help="remove the resource with this label from the lesson (only on her explicit ask)")
    ap.add_argument("--no-loom", action="store_true", help="with --loom-url: touch nothing on Loom (title, thumbnail, transcript); only Skool")
    ap.add_argument("--share-folder", nargs="?", const=DRIVE_FOLDER, help="only: set the Drive folder's general access to Anyone with the link, Viewer (default: her AI Guild folder)")
    ap.add_argument("--headed", action="store_true", help="watch the browser")
    ap.add_argument("--out", help="snapshot + result folder (default: <job>/review/publish or ~/.cache/video-editor/publish-logs/<slug>)")
    a = ap.parse_args()

    result = {"ok": False, "step": None, "warnings": []}
    warnings = result["warnings"]
    if not a.login and not a.share_folder and not a.transcript_only and not a.finish_loom:
        if not a.video or not a.title:
            ap.error("<final.mp4> and --title are required (or --login)")
        video = Path(a.video).expanduser().resolve()
        if not video.exists():
            ap.error(f"{video} does not exist")
    out = Path(a.out) if a.out else (Path(a.job) / "review/publish" if a.job else Path.home() / ".cache/video-editor/publish-logs" / slug(a.title or "login"))
    out.mkdir(parents=True, exist_ok=True)
    lesson = a.lesson or a.title
    site = None
    try:
        site = Site(out, headed=a.headed)
        if a.share_folder:
            result["step"] = "drive"
            result.update(drive_share_folder(site, a.share_folder, warnings)); result["ok"] = True
            return finish(result, out, site)
        result["step"] = "login"
        need_loom = (not a.loom_url) or a.transcript_only or a.finish_loom
        ensure_login(site, need_loom=need_loom or a.login, need_skool=(not a.no_skool) or a.login)
        site.log("login: both sessions present")
        if a.login:
            result.update(ok=True, step="login"); return finish(result, out, site)
        if not (a.no_skool or a.finish_loom or a.transcript_only):
            result["step"] = "target"
            pg = site.page(); pg.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(pg, 3500)
            try:
                resolve_target(pg, a, site, warnings, result, out)
            except Exception as e:                                                          # never the reason a publish stops: the default module is tried
                warnings.append(f"target: could not decide the module ({str(e)[:80]}); the default is tried")
            pg.close()
        if (a.lesson or "").lower() == "auto":
            result["step"] = "lesson"
            pg = site.page(); pg.goto(SKOOL_CLASSROOM, wait_until="domcontentloaded"); settle(pg, 3500)
            skool_open_module(pg, site)
            picked = pick_lesson(pg, a.job, site) if a.job else None
            if not picked:
                try:
                    picked = pick_existing_page(pg, a, site, warnings, out)
                    if picked:
                        result["lesson_pick"] = "an existing page named like the job"
                except Exception as e:
                    warnings.append(f"lesson: could not look for an existing page ({str(e)[:80]})")
            pg.close()
            if picked:
                lesson = picked; a.title = picked                                             # Loom's title = the lesson's name
                result.setdefault("lesson_pick", "said in the opening")
            else:
                lesson = a.title; result["lesson_pick"] = "no lesson name in the opening: the title names a new Draft page"
                warnings.append(f"lesson: no classroom lesson name in the opening of the cut; a Draft page «{a.title}» is used (say the lesson's name in the first sentence, or pass --lesson)")
        if a.finish_loom:
            m = LOOM_ID.search(a.loom_url or "")
            if not m or not a.job:
                raise Step("loom", "--finish-loom needs --loom-url <share link> and --job projects/<job>")
            share = a.loom_url; result.update({"loom_id": m.group(1), "loom_url": share, "step": "loom-finish"})
            pend = ["thumbnail", "transcript"]; tries = []
            for k in range(1, a.attempts + 1):
                pg = site.page(); pend = []
                try:
                    pg.goto(share, wait_until="domcontentloaded"); settle(pg, 4000)
                    job_status(a.job, "stage: Loom thumbnail" + (f" (try {k})" if k > 1 else ""))
                    if a.auto_thumb and BRAND_CARD.exists():
                        have = loom_thumb_is_custom(site, pg)
                        if have is not True and not loom_thumbnail_robust(site, pg, share, str(BRAND_CARD), warnings, attempts=2):
                            pend.append("thumbnail")
                    job_status(a.job, "stage: Loom speed + transcript spell check")
                    tr = loom_transcript_pass(site, share, a.job, warnings, 1500).get("transcript")
                    if transcript_pending(tr):
                        pend.append("transcript")
                except Exception as e:
                    pend = pend or ["loom page"]; warnings.append(f"loom finish attempt {k}: {str(e)[:120]}")
                finally:
                    try:
                        pg.close()
                    except Exception:
                        pass
                tries.append({"attempt": k, "pending": list(pend)})
                if not pend:
                    break
                if k < a.attempts:
                    time.sleep(a.every)
            result.update(ok=not pend, loom_pending=pend, tries=tries)
            (out / "loom-finish.json").write_text(json.dumps(result, indent=1, default=str))
            if pend:
                job_status(a.job, f"STOPPED: Loom still lacks {', '.join(pend)} after {len(tries)} tries. Tell Claude: Loom finish failed for {Path(a.job).name}", sound=True)
                subprocess.run(["osascript", "-e", f'display notification "Loom still lacks: {", ".join(pend)}. Tell Claude: Loom finish failed for {a.job}" with title "Edit for Skool"'], capture_output=True)
            else:
                job_status(a.job, "DONE: everything finished: video in Downloads, Loom (thumbnail, 1.2× speed, transcript checked), Skool lesson (Draft)", sound=True)
            return finish(result, out, site)
        if a.transcript_only:
            m = LOOM_ID.search(a.loom_url or "")
            if not m or not a.job:
                raise Step("loom", "--transcript-only needs --loom-url <share link> and --job projects/<job>")
            result["step"] = "transcript"
            result.update({"loom_id": m.group(1), "loom_url": a.loom_url})
            result.update(loom_transcript_pass(site, a.loom_url, a.job, warnings, 1500))
            result["ok"] = True
            return finish(result, out, site)
        thumb = a.thumb
        if a.auto_thumb and not thumb:
            result["step"] = "thumb"
            if a.thumb_style == "brand" and BRAND_CARD.exists():
                th = {"thumb": str(BRAND_CARD), "style": "brand"}            # the card itself, nothing on it
            elif a.thumb_style == "brand-title" and BRAND_CARD.exists():
                th = make_brand_thumb(a.title, out / f"{slug(a.title)}-thumb.jpg")
            else:
                th = make_thumb(video, a.title, a.job, out / f"{slug(a.title)}-thumb.jpg")
            thumb = th["thumb"]; result["thumb"] = th; site.log(f"thumb: {th['thumb']} ({th.get('style', 'frame')}" + (f", frame at {th['t']} s" if 't' in th else "") + ")")
        resources = []
        for r in a.resource:
            result["step"] = "resource"
            label, url = make_resource(site, r, lesson, out, warnings)
            k = len(resources)
            resources.append((a.resource_label[k] if k < len(a.resource_label) else label, url))
        result["resources"] = [{"label": l, "url": u} for l, u in resources]
        files = []
        for w in a.workflow:
            result["step"] = "workflow"
            wp = Path(w).expanduser()
            if wp.suffix.lower() == ".json" and wp.exists():
                files.append((workflow_label(wp, lesson), wp)); site.log(f"workflow: {wp.name} (her n8n export)")
            else:                                           # her rule 2026-10-16: a resource is ONLY a file she gives; nothing is pulled from n8n or guessed by name
                warnings.append(f"workflow: «{w}» is not an existing .json file: nothing attached (only a file she selects with the raw is ever attached)")
                site.log(f"workflow: none attached ({w!r} is not a file she gave)")
        result["workflows"] = [{"label": l, "file": str(p)} for l, p in files]
        description = None
        if a.description:
            description = Path(a.description).read_text(encoding="utf-8")
        elif a.auto_description:
            result["step"] = "description"
            if not a.job:
                raise Step("description", "--auto-description needs --job")
            description = lesson_description(a.job, lesson, out, bool(resources))
            site.log(f"description: {len(re.sub(r'<[^>]+>', ' ', description).split())} words written from the transcript")
        if a.loom_url:
            m = LOOM_ID.search(a.loom_url)
            if not m:
                raise Step("loom", f"--loom-url {a.loom_url} is not a Loom share link")
            result["step"] = "loom"
            if a.no_loom:
                result.update({"loom_id": m.group(1), "loom_url": a.loom_url})
            else:
                pg = site.page()
                result.update(loom_finish(site, pg, m.group(1), video, a.title, thumb, a.fix_transcript, warnings, a.job))
                pg.close()
        else:
            result["step"] = "loom"
            LOOM_STATE[0] = out / "loom-state.json"
            reuse, stale = loom_plan(video, out)
            if reuse:
                site.log(f"loom: this exact file is already uploaded (https://www.loom.com/share/{reuse}): reused, no second upload")
                pg = site.page()
                result.update(loom_finish(site, pg, reuse, video, a.title, thumb, a.fix_transcript, warnings, a.job))
                pg.close()
                result["loom_reused"] = True
            else:
                result.update(loom_upload(site, video, a.title, thumb, a.fix_transcript, warnings, a.job))
                if stale:
                    result["stale_looms"] = [stale]
                    warnings.append(f"loom: STALE earlier upload of this job, no longer used: {stale}. Delete it in Loom (Loom cannot swap the video of an uploaded Loom; nothing was deleted here)")
        if not a.no_skool:
            result["step"] = "skool"
            for k in range(3):                       # the Skool step is idempotent (it finds the lesson, swaps the video, saves, reads back): a network blip retries the WHOLE step
                try:
                    result.update(skool_lesson(site, lesson, result["loom_url"], result["loom_id"], warnings, resources=resources,
                                               description=description, files=files, remove=a.remove_resource))
                    break
                except Step:
                    raise
                except Exception as e:
                    if k == 2 or not (NET_ERR.search(str(e)) or "Timeout" in str(e)):
                        raise
                    site.log(f"skool: step failed on the network ({str(e).splitlines()[0][:100]}), retry {k + 1} in {30 * (k + 1)} s")
                    time.sleep(30 * (k + 1))
            result["lesson"] = lesson
        if a.fix_transcript and not a.no_loom:
            result["step"] = "transcript"
            result.update(loom_transcript_pass(site, result["loom_url"], a.job, warnings, result.get("loom_s") or 0))
        pend = []
        if result.get("thumb_ok") is False:
            pend.append("thumbnail")
        tr = result.get("transcript")
        if a.fix_transcript and not a.no_loom and transcript_pending(tr):
            pend.append("transcript")
        result["loom_pending"] = pend
        result["ok"] = True
        return finish(result, out, site)
    except Step as e:
        result.update(ok=False, step=e.step, error=e.why)
        return finish(result, out, site)
    except Exception as e:
        result.update(ok=False, error=f"{type(e).__name__}: {str(e)[:400]}")
        return finish(result, out, site)


def finish(result, out, site):
    if site is not None:
        result["log"] = site.log_lines
        try:
            site.close()
        except Exception:
            pass
    result["out"] = str(out)
    (out / "publish.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    if result["ok"]:
        print("✓ " + (f"Loom {result.get('loom_url')}" if result.get("loom_url") else "signed in") + (f" -> Skool lesson «{result.get('lesson')}» {result.get('lesson_url')}" if result.get("lesson_url") else ""))
    else:
        print(f"✗ step {result['step']}: {result.get('error')}  (snapshots in {out})")
    print(json.dumps({k: v for k, v in result.items() if k != "log"}))
    sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
